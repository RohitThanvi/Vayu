"""agent_endpoints.py - HTTP surface of the Vayu agent (see docs/AGENT.md).

GET  /agent/tools             what the agent can do and what each tool can NOT claim
POST /agent/plan              request text -> plan preview (tools, places, boundaries, estimate, whether a go-ahead is needed). Place lookup only: no Earth Engine
POST /agent/run               run a previewed plan; server-sent events: start, step_start, step_result | step_error, done
POST /agent/cancel            stop a run between steps
POST /agent/layer             a fresh map tile URL for one finished step (tile URLs expire, so none is stored)
Earth Engine work is serial through one queue; everything here is mock-tested only (see services/agent/executor.py).
"""
import asyncio
import datetime as dt
import json
import logging
import time
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from slowapi.util import get_remote_address

from ..core.rate_limit import limiter
from ..services.agent import area as area_mod
from ..services.agent import executor as ex
from ..services.agent import planner as pl
from ..services.agent import registry as R
from ..services.agent.llm import groq_json
from ..services.agent.session import PLANS

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/agent", tags=["Agent"])
KEEPALIVE_S = 15.0


class PlanRequest(BaseModel):
    text: str = Field(..., max_length=600)
    choices: Dict[str, str] = Field(default_factory=dict)       # place -> state name or OSM reference, to settle an ambiguous name


class RunRequest(BaseModel):
    plan_id: str


class CancelRequest(BaseModel):
    run_id: str


class LayerRequest(BaseModel):
    run_id: str
    index: int


def _client(request: Request) -> str:
    return get_remote_address(request) or "unknown"


def confirmation_reasons(plan: pl.Plan, areas: Dict[str, area_mod.Area], area_errors: Dict[str, str], est: Dict[str, Any]) -> List[str]:
    why: List[str] = []
    if est["needs_confirmation"]:
        why.append(f"This may take about {est['seconds_estimate']} seconds (an estimate).")
    if plan.source == "llm" or plan.confidence != "high":
        why.append("I interpreted your request; please check what I understood.")
    for place, a in areas.items():
        if a.ambiguous:
            why.append(f"“{place}” matches more than one place; I chose {a.display_name}.")
        if a.source != "osm_boundary":
            why.append(f"OpenStreetMap has no boundary for “{place}”; a small circle would be used instead.")
        if a.substituted_for:
            why.append(f"“{place}” first matched {a.substituted_for}, which is over the size limit; I used {a.display_name} instead.")
        if a.large:
            why.append(f"{place} is a large area ({a.area_km2:,.0f} km2), so results may be coarser.")
    if area_errors:
        why.append("Some places could not be used (see below).")
    return why


async def build_preview(text: str, choices: Dict[str, str], client: str, *, today: Optional[dt.date] = None, resolve=area_mod.resolve_place, llm=groq_json) -> Dict[str, Any]:
    today = today or dt.date.today()
    plan = await asyncio.to_thread(pl.plan, text, today, llm)
    if not plan.ok:
        return {"ok": False, "plan": plan.public(), "message": plan.message, "examples": plan.examples}
    areas: Dict[str, area_mod.Area] = {}
    errors: Dict[str, str] = {}
    for step in plan.steps:                                   # one place at a time: the geocoder allows 1 request per second in total
        if step.place in areas or step.place in errors:
            continue
        try:
            areas[step.place] = await resolve(step.place, qualifier=choices.get(step.place))
        except area_mod.AreaError as e:
            errors[step.place] = str(e)
            logger.warning("agent could not use place %r: %s: %s", step.place, type(e).__name__, e)
    runnable = [s for s in plan.steps if s.place in areas]
    est = ex.estimate(runnable)
    reasons = confirmation_reasons(plan, areas, errors, est)
    stored = PLANS.put(client, runnable, areas) if runnable else None
    return {"ok": bool(runnable), "plan_id": stored.plan_id if stored else None, "plan": plan.public(), "areas": {p: a.public(with_geometry=True) for p, a in areas.items()}, "area_errors": errors,
            "estimate": est, "needs_confirmation": bool(reasons), "confirmation_reasons": reasons,
            "message": None if runnable else "\n".join(["None of the places could be used."] + [f"{p}: {why}" for p, why in errors.items()]), "attribution": area_mod.ATTRIBUTION}


@router.get("/tools", summary="What the agent can do")
async def tools():
    return {"tools": [t.public() for t in R.REGISTRY.values()], "max_steps": pl.MAX_STEPS, "examples": pl.EXAMPLES}


@router.post("/plan", summary="Request text -> plan preview")
@limiter.limit("20/minute")
async def plan(request: Request, req: PlanRequest):
    try:
        return await build_preview(req.text, req.choices, _client(request))
    except Exception as e:
        logger.error(f"agent plan failed: {e}", exc_info=True)
        raise HTTPException(status_code=502, detail=f"Planning failed: {type(e).__name__}")


async def _sse(events: AsyncIterator[Dict[str, Any]]) -> AsyncIterator[str]:
    it = events.__aiter__()
    nxt = asyncio.ensure_future(it.__anext__())
    try:
        while True:
            done, _ = await asyncio.wait({nxt}, timeout=KEEPALIVE_S)
            if not done:
                yield ": keepalive\n\n"
                continue
            try:
                item = nxt.result()
            except StopAsyncIteration:
                return
            yield f"data: {json.dumps(item, default=str)}\n\n"
            nxt = asyncio.ensure_future(it.__anext__())
    finally:
        if not nxt.done():
            nxt.cancel()
        await it.aclose()


@router.post("/run", summary="Run a previewed plan (server-sent events)")
@limiter.limit("6/minute")
async def run(request: Request, req: RunRequest):
    client = _client(request)
    sp = PLANS.get(req.plan_id, client)
    if sp is None:
        raise HTTPException(status_code=404, detail="That plan has expired. Ask again.")
    rec = ex.RUNS.create(client, time.time())

    async def gen():
        try:
            async for ev in ex.run_plan(sp.steps, sp.areas, rec=rec):
                yield ev
        except ex.BudgetExceeded as e:
            yield {"type": "refused", "message": str(e)}
    return StreamingResponse(_sse(gen()), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/cancel", summary="Stop a run between steps")
@limiter.limit("30/minute")
async def cancel(request: Request, req: CancelRequest):
    rec = ex.RUNS.get(req.run_id)
    if rec is None or rec.client != _client(request):
        raise HTTPException(status_code=404, detail="No such run.")
    rec.cancel.set()
    return {"cancelled": True, "note": "Takes effect after the step that is running now; an Earth Engine call already in progress cannot be interrupted."}


@router.post("/layer", summary="Fresh map tile URL for one finished step")
@limiter.limit("20/minute")
async def layer(request: Request, req: LayerRequest):
    rec = ex.RUNS.get(req.run_id)
    if rec is None or rec.client != _client(request):
        raise HTTPException(status_code=404, detail="That run has expired. Run the analysis again to open its map.")
    try:
        return await ex.make_layer(rec, req.index)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.error(f"agent layer failed: {e}", exc_info=True)
        raise HTTPException(status_code=502, detail=f"The map layer could not be built ({type(e).__name__}).")
