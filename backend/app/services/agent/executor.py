"""executor.py - runs a validated plan ONE STEP AT A TIME through a single Earth Engine queue and streams what happens.

Why serial: parallel Earth Engine calls make Earth Engine stop responding in restricted mode. One process-wide queue (concurrency AGENT_EE_CONCURRENCY, default 1) serves every user of the agent;
non-Earth-Engine work (place lookup, planning) never waits behind it. NOTE: the other endpoints (/query, Crops, Spectra) do not go through this queue yet, so it bounds the agent's own load only.

Per step: refuse a window the tool cannot run (never silently changed) -> reuse an identical result from earlier in the plan -> serve from the shared cache (metrics only; Earth Engine image objects are
not cacheable) -> else queue for Earth Engine -> interpret the metrics into a verdict. A failed step is reported and the plan carries on. Cancel takes effect between steps (a call already inside Earth Engine cannot
be interrupted). Nothing here writes prose from a model: the summary is assembled from the verdicts, so it cannot contain a number or a cause the tools did not return.
MOCK-TESTED ONLY: the compute functions are Earth Engine calls; the tests substitute them.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Dict, List, Optional

from . import registry as R
from .area import Area
from .planner import Step

logger = logging.getLogger(__name__)

STEP_TIMEOUT_S = 150.0                 # ESTIMATE: one step that takes longer is reported as failed (the Earth Engine call itself cannot be cancelled and may finish in the background)
CONFIRM_OVER_SECONDS = 30              # a plan estimated above this asks for a go-ahead first (the estimates are guesses, see registry.py)
MAX_ACTIVE_RUNS_PER_CLIENT = 1
MAX_STEPS_PER_HOUR_PER_CLIENT = 30     # ESTIMATE
RUN_TTL_S = 30 * 60                    # how long a finished run's Earth Engine image is kept for the "open the map" button
MAX_RUNS_KEPT = 50
CACHE_VERSION = 1
FOOTER = "These are satellite-derived estimates from the products named above. They have not been checked against field data, and they describe what the imagery shows, not why."


class BudgetExceeded(Exception):
    pass


# ------------------------------------------------------------------------------------------------ the Earth Engine queue
class EEQueue:
    """First come, first served; at most `concurrency` Earth Engine calls at a time across the whole process."""
    def __init__(self, concurrency: int = 1):
        self.concurrency = max(1, int(concurrency))
        self._sem: Optional[asyncio.Semaphore] = None
        self.waiting = 0
        self.running = 0

    async def run(self, fn: Callable[[], Any], timeout: float = STEP_TIMEOUT_S) -> Any:
        if self._sem is None:
            self._sem = asyncio.Semaphore(self.concurrency)
        self.waiting += 1
        acquired = False
        try:
            async with self._sem:
                self.waiting -= 1
                acquired = True
                self.running += 1
                try:
                    return await asyncio.wait_for(asyncio.to_thread(fn), timeout)
                finally:
                    self.running -= 1
        finally:
            if not acquired:                      # cancelled or failed while still waiting in line
                self.waiting -= 1

    def depth(self) -> int:
        return self.waiting + self.running


EE_QUEUE = EEQueue(int(os.getenv("AGENT_EE_CONCURRENCY", "1") or 1))


class Budget:
    """Per-client limits: one active run at a time and a number of steps per hour."""
    def __init__(self, max_active: int = MAX_ACTIVE_RUNS_PER_CLIENT, max_steps_hour: int = MAX_STEPS_PER_HOUR_PER_CLIENT):
        self.max_active, self.max_steps_hour = max_active, max_steps_hour
        self.active: Dict[str, int] = {}
        self.history: Dict[str, List[float]] = {}

    def acquire(self, client: str, n_steps: int, now: float) -> None:
        if self.active.get(client, 0) >= self.max_active:
            raise BudgetExceeded("You already have an analysis running. Wait for it to finish, or stop it first.")
        recent = [t for t in self.history.get(client, []) if now - t < 3600]
        if len(recent) + n_steps > self.max_steps_hour:
            raise BudgetExceeded(f"Hourly limit reached ({self.max_steps_hour} analyses per hour). Try again later.")
        self.history[client] = recent + [now] * n_steps
        self.active[client] = self.active.get(client, 0) + 1

    def release(self, client: str) -> None:
        self.active[client] = max(0, self.active.get(client, 0) - 1)


BUDGET = Budget()


# ------------------------------------------------------------------------------------------------ run records (for cancel and for opening the map)
@dataclass
class RunRecord:
    run_id: str
    client: str
    created: float
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    layers: Dict[int, Dict[str, Any]] = field(default_factory=dict)       # step index -> {"image": ee image or None, "tool", "geometry", "start", "end"}


class RunStore:
    def __init__(self):
        self.runs: Dict[str, RunRecord] = {}

    def create(self, client: str, now: float) -> RunRecord:
        self.prune(now)
        rec = RunRecord(uuid.uuid4().hex[:16], client, now)
        self.runs[rec.run_id] = rec
        return rec

    def get(self, run_id: str) -> Optional[RunRecord]:
        return self.runs.get(run_id)

    def prune(self, now: float) -> None:
        for rid in [r for r, rec in self.runs.items() if now - rec.created > RUN_TTL_S]:
            self.runs.pop(rid, None)
        while len(self.runs) >= MAX_RUNS_KEPT:
            self.runs.pop(next(iter(self.runs)))


RUNS = RunStore()


# ------------------------------------------------------------------------------------------------ plan preview
def estimate(steps: List[Step], cached: Optional[List[bool]] = None) -> Dict[str, Any]:
    cached = cached or [False] * len(steps)
    secs = sum(0 if c else R.tool(s.tool).typical_seconds for s, c in zip(steps, cached))
    return {"seconds_estimate": secs, "needs_confirmation": secs > CONFIRM_OVER_SECONDS,
            "note": "Estimated, not measured: nothing has been timed against live Earth Engine yet."}


def geometry_hash(geometry: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(geometry, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:20]


def cache_params(step: Step, area: Area, today: dt.date) -> Dict[str, Any]:
    p = {"tool": step.tool, "geom": geometry_hash(area.geometry), "start": step.start, "end": step.end, "as_of": today.isoformat(), "engine": CACHE_VERSION}
    if step.params:                                              # an NDWI answer must never be served for an NDVI question
        p["params"] = dict(sorted(step.params.items()))
    return p


def _strip(value: Any) -> Any:
    """Drop the Earth Engine URLs that expire (at any depth), so the rest can be cached and shown."""
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k not in R.TRANSIENT_KEYS}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def spectra_kwargs(t: R.Tool, geometry: Dict[str, Any], start: str, end: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """The arguments a Spectra function takes for this tool: nothing but the area for the static ones, the named index for the index tools, the first and last year for the change tool."""
    if t.static:
        return {"aoi": geometry}
    idx = params.get("index") or "ndvi"
    if t.id == "index_values":
        return {"aoi": geometry, "start_date": start, "end_date": end, "indices": [idx]}
    if t.id == "index_series":
        return {"aoi": geometry, "index_id": idx, "start_date": start, "end_date": end, "interval": params.get("interval") or "month"}
    if t.id == "index_change":
        s, e = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
        return {"aoi": geometry, "index_id": idx, "period1_start": start, "period1_end": (s + dt.timedelta(days=365)).isoformat(), "period2_start": (e - dt.timedelta(days=365)).isoformat(), "period2_end": end}
    return {"aoi": geometry, "start_date": start, "end_date": end}


def default_compute(tool_id: str, geometry: Dict[str, Any], start: str, end: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    t = R.tool(tool_id)
    if t.source == "spectra":                       # the Spectra tools return one flat result, with expiring Earth Engine URLs inside
        from .. import gee_remote_sensing
        res = getattr(gee_remote_sensing, t.metric_fn)(**spectra_kwargs(t, geometry, start, end, params or {}))
        return {"metrics": json.loads(json.dumps(_strip(res), default=str)), "ee_image": None}      # JSON-safe, so it can be cached
    from .. import gee_client                       # imported late: needs the Earth Engine client library
    fn = getattr(gee_client, t.metric_fn)
    return fn(aoi=geometry, start_date=start, end_date=end)


def default_store():
    from ..cache_store import default_store as ds
    return ds()


# ------------------------------------------------------------------------------------------------ one step
def _card(index: int, step: Step, area: Area, status: str, headline: str, **kw) -> Dict[str, Any]:
    t = R.tool(step.tool)
    return {"index": index, "tool": step.tool, "label": t.label, "place": step.place, "area": area.public(with_geometry=False), "start": step.start, "end": step.end, "status": status, "headline": headline,
            "numbers": kw.get("numbers", []), "caveats": kw.get("caveats", []), "from_cache": kw.get("from_cache", False), "seconds": kw.get("seconds"), "measures": t.measures,
            "cannot_claim": t.cannot_claim, "layer": {"available": bool(kw.get("layer")), **({"title": t.layer.get("title"), "meaning": t.layer.get("meaning")} if kw.get("layer") else {})},
            "note": kw.get("note")}


def friendly_error(e: BaseException) -> str:
    if isinstance(e, asyncio.TimeoutError):
        return f"This took longer than {int(STEP_TIMEOUT_S)} seconds and was stopped. Try a smaller area or a shorter period."
    if isinstance(e, ValueError):
        return str(e)
    return f"Earth Engine could not complete this analysis ({type(e).__name__}). Nothing was assumed; try again in a minute."


async def run_step(index: int, step: Step, area: Area, *, rec: RunRecord, today: dt.date, compute: Callable[..., Dict[str, Any]], queue: EEQueue, store: Any,
                   earlier: Dict[str, Dict[str, Any]], timeout: float) -> Dict[str, Any]:
    why = R.check_window(step.tool, step.start, step.end, today)
    if why:
        return _card(index, step, area, "not_runnable", why)
    params = cache_params(step, area, today)
    dedupe_key = json.dumps(params, sort_keys=True)
    if dedupe_key in earlier:                                  # same tool, same shape, same dates earlier in this plan
        prev = earlier[dedupe_key]
        rec.layers[index] = rec.layers.get(prev["index"]) or {}
        return {**prev, "index": index, "place": step.place, "area": area.public(with_geometry=False), "note": f"Same analysis as step {prev['index'] + 1}; not run again."}
    window = {"start": step.start, "end": step.end}
    key = store.key("agent_step", params) if store is not None else None
    hit = store.get(key) if store is not None else None
    t0 = time.monotonic()
    metrics: Optional[Dict[str, Any]] = hit.value if hit is not None and isinstance(hit.value, dict) else None
    from_cache = metrics is not None
    image = None
    if metrics is None:
        call = (lambda: compute(step.tool, area.geometry, step.start, step.end, params=dict(step.params))) if step.params else (lambda: compute(step.tool, area.geometry, step.start, step.end))
        out = await queue.run(call, timeout)
        metrics, image = out.get("metrics") or {}, out.get("ee_image")
    v = R.tool(step.tool).interpret(metrics, window)
    if store is not None and not from_cache and v["status"] in (R.OK, R.NOT_APPLICABLE):         # an "insufficient" answer may just be a bad pass: do not remember it
        store.set(key, metrics, 7 * 24 * 3600)
    layer = v["status"] == R.OK and bool(R.tool(step.tool).layer)          # a tool with no map layer offers no "Open map"
    if layer:
        rec.layers[index] = {"image": image, "tool": step.tool, "geometry": area.geometry, "start": step.start, "end": step.end}
    caveats = list(v["caveats"]) + list(area.notes if area.large else [])
    card = _card(index, step, area, v["status"], v["headline"], numbers=v["numbers"], caveats=caveats, from_cache=from_cache, seconds=round(time.monotonic() - t0, 1), layer=layer)
    earlier[dedupe_key] = card
    return card


def summarise(cards: List[Dict[str, Any]], cancelled: bool = False) -> Dict[str, Any]:
    counts: Dict[str, int] = {}
    for c in cards:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    parts = []
    if counts.get(R.OK):
        parts.append(f"{counts[R.OK]} returned a result")
    if counts.get(R.NOT_APPLICABLE):
        parts.append(f"{counts[R.NOT_APPLICABLE]} did not apply to the area")
    if counts.get(R.INSUFFICIENT):
        parts.append(f"{counts[R.INSUFFICIENT]} had too little data to say")
    if counts.get("not_runnable"):
        parts.append(f"{counts['not_runnable']} could not be run as asked")
    if counts.get("error"):
        parts.append(f"{counts['error']} failed")
    if counts.get("cancelled"):
        parts.append(f"{counts['cancelled']} stopped before running")
    lines = [f"{c['label']} - {c['place']}: {c['headline']}" for c in cards]
    head = f"{len(cards)} {'analysis' if len(cards) == 1 else 'analyses'}: " + ("; ".join(parts) if parts else "nothing ran") + "."
    return {"text": head + "\n" + "\n".join(lines), "counts": counts, "cancelled": cancelled, "footer": FOOTER}


# ------------------------------------------------------------------------------------------------ the plan
def order_steps(steps: List[Step], areas: Dict[str, Area], store: Any, today: dt.date) -> List[int]:
    """Cached steps first (instant), then the rest cheapest first; ties keep the order asked."""
    def cached(i: int) -> bool:
        if store is None:
            return False
        s = steps[i]
        a = areas.get(s.place)
        return bool(a) and store.get(store.key("agent_step", cache_params(s, a, today)), count_miss=False) is not None
    idx = list(range(len(steps)))
    return sorted(idx, key=lambda i: (0 if cached(i) else 1, R.tool(steps[i].tool).typical_seconds if not cached(i) else 0, i))


async def run_plan(steps: List[Step], areas: Dict[str, Area], *, rec: RunRecord, today: Optional[dt.date] = None, compute: Optional[Callable[..., Dict[str, Any]]] = None,
                   queue: Optional[EEQueue] = None, store: Any = "default", budget: Optional[Budget] = None, timeout: float = STEP_TIMEOUT_S,
                   now: Callable[[], float] = time.time) -> AsyncIterator[Dict[str, Any]]:
    today = today or dt.date.today()
    compute = compute or default_compute
    queue = queue or EE_QUEUE
    budget = budget or BUDGET
    store = default_store() if store == "default" else store
    budget.acquire(rec.client, len(steps), now())
    cards: Dict[int, Dict[str, Any]] = {}
    earlier: Dict[str, Dict[str, Any]] = {}
    cancelled = False
    try:
        order = order_steps(steps, areas, store, today)
        yield {"type": "start", "run_id": rec.run_id, "order": order, "total": len(steps)}
        for n, i in enumerate(order):
            step = steps[i]
            if rec.cancel.is_set():
                cancelled = True
                cards[i] = _card(i, step, areas[step.place], "cancelled", "Stopped before this ran.")
                yield {"type": "step_result", "result": cards[i]}
                continue
            yield {"type": "step_start", "index": i, "tool": step.tool, "place": step.place, "position": n + 1, "ee_queue_depth": queue.depth()}
            try:
                cards[i] = await run_step(i, step, areas[step.place], rec=rec, today=today, compute=compute, queue=queue, store=store, earlier=earlier, timeout=timeout)
                yield {"type": "step_result", "result": cards[i]}
            except Exception as e:                           # a failed step never kills the plan
                logger.warning(f"agent step {i} ({step.tool}, {step.place}) failed: {type(e).__name__}: {e}")
                cards[i] = _card(i, step, areas[step.place], "error", friendly_error(e))
                yield {"type": "step_error", "result": cards[i]}
        ordered = [cards[i] for i in sorted(cards)]
        yield {"type": "done", "summary": summarise(ordered, cancelled), "results": ordered}
    finally:
        budget.release(rec.client)


# ------------------------------------------------------------------------------------------------ map layer on demand
def default_tile(image: Any, color: str) -> str:
    masked = image.selfMask()
    return masked.getMapId({"palette": [color]})["tile_fetcher"].url_format


async def make_layer(rec: RunRecord, index: int, *, compute: Optional[Callable[..., Dict[str, Any]]] = None, queue: Optional[EEQueue] = None, tile: Optional[Callable[[Any, str], str]] = None) -> Dict[str, Any]:
    """A fresh tile URL for one finished step (map ids expire, so none is stored). Uses the kept Earth Engine image when this run still has it, otherwise recomputes through the queue."""
    ref = rec.layers.get(index)
    if not ref or not ref.get("geometry"):
        raise ValueError("That result has no map layer.")
    t = R.tool(ref["tool"])
    image = ref.get("image")
    if image is None:
        compute, queue = compute or default_compute, queue or EE_QUEUE
        out = await queue.run(lambda: compute(ref["tool"], ref["geometry"], ref["start"], ref["end"]))
        image = out.get("ee_image")
        ref["image"] = image
    if image is None:
        raise ValueError("The map layer could not be rebuilt.")
    url = await asyncio.to_thread(tile or default_tile, image, t.layer["color"])
    return {"tile_url": url, "title": t.layer["title"], "color": t.layer["color"], "meaning": t.layer["meaning"], "start": ref["start"], "end": ref["end"], "geometry": ref["geometry"],
            "legend": {"title": t.layer["title"], "items": [{"color": t.layer["color"], "label": t.layer["meaning"]}]}}
