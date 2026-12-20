"""Agent executor and HTTP surface. The Earth Engine compute functions are replaced by stand-ins that return the documented {"metrics", "ee_image"} shape; these tests prove OUR logic
(serial queue, cache, dedupe, cancel, partial failure, budget, honest summary), not Earth Engine's behaviour."""
import asyncio
import datetime as dt
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from app.services.agent import executor as ex
from app.services.agent import registry as R
from app.services.agent.area import Area
from app.services.agent.planner import Step
from app.services.agent import planner as P

TODAY = dt.date(2026, 12, 10)


def sq(lon, lat=10.0, d=0.1):
    return {"type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}


def area(name, lon=77.0, **kw):
    base = dict(query=name, name=name, display_name=f"{name}, India", osm_ref="relation/1", category="boundary", place_type="administrative", source="osm_boundary", geometry=sq(lon),
                area_km2=120.0, vertices_before=5, vertices_after=5, simplify_tolerance_deg=0.0, simplification_area_change_pct=0.0)
    base.update(kw)
    return Area(**base)


def step(tool, place, start="2020-01-01", end="2025-12-31"):
    return Step(tool, place, start, end, dates_from="query")


METRICS = {
    "deforestation": {"forest_loss_km2": 2.0, "total_forest_2000_km2": 20.0, "loss_pct": 10.0, "annual_loss_rate_km2": 0.4, "analysis_years": 5},
    "builtup_change": {"builtup_gain_km2": 3.0, "builtup_loss_km2": 0.5, "net_change_km2": 2.5, "initial_builtup_km2": 40.0, "final_builtup_km2": 42.5, "initial_builtup_pct_of_aoi": 33.0, "final_builtup_pct_of_aoi": 35.0},
    "vegetation_change": {"vegetation_loss_km2": 1.0, "vegetation_gain_km2": 0.5, "net_change_km2": -0.5, "initial_vegetation_km2": 10.0, "loss_pct": 10.0},
    "fire_detection": {"burned_area_km2": 0.0, "fire_event_count": 0},
}


class Img:
    def __init__(self, tag):
        self.tag = tag

    def selfMask(self):
        return self


class Compute:
    """Stand-in for the Earth Engine metric functions. Records calls and the highest number running at once."""
    def __init__(self, delay=0.0, fail=None, metrics=None):
        self.calls, self.delay, self.fail, self.metrics = [], delay, fail or {}, metrics or METRICS
        self.running = self.peak = 0
        self.lock = threading.Lock()

    def __call__(self, tool, geometry, start, end):
        with self.lock:
            self.running += 1
            self.peak = max(self.peak, self.running)
            self.calls.append((tool, geometry, start, end))
        try:
            time.sleep(self.delay)
            if tool in self.fail:
                raise self.fail[tool]
            return {"metrics": dict(self.metrics[tool]), "ee_image": Img(tool)}
        finally:
            with self.lock:
                self.running -= 1


class Hit:
    def __init__(self, v):
        self.value = v


class Store:
    def __init__(self):
        self.d, self.sets = {}, []

    def key(self, tool, params):
        return tool + json.dumps(params, sort_keys=True)

    def get(self, key, allow_stale=False, count_miss=True):
        return Hit(self.d[key]) if key in self.d else None

    def set(self, key, value, ttl, stale_ttl=0):
        self.d[key] = value
        self.sets.append((key, ttl))
        return True


def collect(steps, areas, *, compute=None, store="fresh", queue=None, budget=None, client="c1", timeout=5.0, rec=None, cancel_after=None):
    store = Store() if store == "fresh" else store
    rec = rec or ex.RunStore().create(client, time.time())
    compute = compute or Compute()
    queue = queue or ex.EEQueue(1)
    budget = budget or ex.Budget()

    async def go():
        evs = []
        async for ev in ex.run_plan(steps, areas, rec=rec, today=TODAY, compute=compute, queue=queue, store=store, budget=budget, timeout=timeout):
            evs.append(ev)
            if cancel_after and ev["type"] == "step_result" and len([e for e in evs if e["type"] == "step_result"]) == cancel_after:
                rec.cancel.set()
        return evs
    return asyncio.run(go()), rec, compute, store, budget


AREAS = {"Chennai": area("Chennai", 80.0), "Madurai": area("Madurai", 78.0)}


# ------------------------------------------------------------------------------------------------ the happy path
def test_two_places_two_tools_run_in_order_and_stream_progress():
    evs, rec, comp, store, _ = collect([step("deforestation", "Chennai"), step("builtup_change", "Madurai")], AREAS)
    assert [e["type"] for e in evs] == ["start", "step_start", "step_result", "step_start", "step_result", "done"]
    assert evs[0]["total"] == 2 and evs[0]["run_id"] == rec.run_id and evs[1]["tool"] == "deforestation" and evs[1]["position"] == 1 and evs[1]["ee_queue_depth"] == 0
    r0, r1 = evs[2]["result"], evs[4]["result"]
    assert (r0["index"], r0["status"], r0["place"], r0["label"]) == (0, "ok", "Chennai", "Forest (tree cover) loss") and r0["numbers"][0] == {"label": "Tree cover loss", "value": 2.0, "unit": "km2"}
    assert r1["status"] == "ok" and "Built-up area: 3.00 km2 gained" in r1["headline"] and r1["area"]["name"] == "Madurai" and "geometry" not in r1["area"]
    assert r0["layer"] == {"available": True, "title": "Tree cover loss", "meaning": "pixels that lost canopy in the period"} and r0["from_cache"] is False and r0["cannot_claim"] and r0["measures"]
    done = evs[-1]
    assert done["summary"]["counts"] == {"ok": 2} and done["summary"]["cancelled"] is False and done["summary"]["footer"] == ex.FOOTER and [r["index"] for r in done["results"]] == [0, 1]
    assert [c[0] for c in comp.calls] == ["deforestation", "builtup_change"] and comp.calls[0][1] == AREAS["Chennai"].geometry and comp.calls[0][2:] == ("2020-01-01", "2025-12-31")
    assert set(rec.layers) == {0, 1} and rec.layers[0]["image"].tag == "deforestation"


def test_the_summary_contains_only_what_the_tools_returned():
    evs, *_ = collect([step("deforestation", "Chennai"), step("builtup_change", "Madurai")], AREAS)
    text = evs[-1]["summary"]["text"]
    assert text.startswith("2 analyses: 2 returned a result.") and "2.00 km2 (10.0 % of the year-2000 tree cover)" in text and "Madurai: Built-up area" in text
    import re
    nums = set(re.findall(r"\d+(?:\.\d+)?", text))
    allowed = set(re.findall(r"\d+(?:\.\d+)?", " ".join(r["headline"] for r in evs[-1]["results"]))) | {"2"}
    assert nums <= allowed | {"1", "2000"}, nums - allowed
    assert not any(w in text.lower() for w in ("caused by", "due to", "because", "safe"))


# ------------------------------------------------------------------------------------------------ one queue, strictly serial
def test_steps_never_overlap_inside_earth_engine():
    steps = [step("deforestation", "Chennai"), step("builtup_change", "Madurai"), step("vegetation_change", "Chennai"), step("fire_detection", "Madurai", "2025-01-01", "2025-12-31")]
    comp = Compute(delay=0.03)
    collect(steps, AREAS, compute=comp)
    assert comp.peak == 1 and len(comp.calls) == 4


def test_two_users_share_one_queue_and_still_never_overlap():
    comp, queue, budget = Compute(delay=0.05), ex.EEQueue(1), ex.Budget()

    async def both():
        async def one(client, place):
            rec = ex.RunStore().create(client, time.time())
            return [e async for e in ex.run_plan([step("deforestation", place), step("builtup_change", place)], AREAS, rec=rec, today=TODAY, compute=comp, queue=queue, store=Store(), budget=budget)]
        return await asyncio.gather(one("a", "Chennai"), one("b", "Madurai"))
    r = asyncio.run(both())
    assert comp.peak == 1 and len(comp.calls) == 4 and all(e[-1]["type"] == "done" for e in r)
    assert queue.waiting == 0 and queue.running == 0


def test_step_start_reports_how_busy_the_shared_queue_is():
    class Busy(ex.EEQueue):
        def depth(self):
            return 7
    evs, *_ = collect([step("deforestation", "Chennai")], AREAS, queue=Busy(1))
    assert [e for e in evs if e["type"] == "step_start"][0]["ee_queue_depth"] == 7


def test_the_default_tile_builder_masks_empty_pixels_and_returns_the_url_template():
    calls = []

    class I:
        def selfMask(self):
            calls.append("mask")
            return self

        def getMapId(self, vis):
            calls.append(vis)
            return {"tile_fetcher": SimpleNamespace(url_format="https://t/{z}/{x}/{y}")}
    assert ex.default_tile(I(), "#FF4136") == "https://t/{z}/{x}/{y}" and calls == ["mask", {"palette": ["#FF4136"]}]


def test_the_queue_may_be_widened_only_by_configuration():
    comp = Compute(delay=0.05)

    async def three():
        q = ex.EEQueue(2)
        await asyncio.gather(*[q.run(lambda: comp("deforestation", None, "a", "b")) for _ in range(4)])
    asyncio.run(three())
    assert comp.peak == 2
    assert ex.EEQueue(0).concurrency == 1 and ex.EE_QUEUE.concurrency >= 1


def test_the_queue_counts_return_to_zero_after_a_cancelled_or_timed_out_wait():
    q = ex.EEQueue(1)

    async def go():
        slow = asyncio.ensure_future(q.run(lambda: time.sleep(0.2)))
        await asyncio.sleep(0.02)
        waiter = asyncio.ensure_future(q.run(lambda: None))
        await asyncio.sleep(0.02)
        assert q.depth() == 2
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        await slow
        with pytest.raises(asyncio.TimeoutError):
            await q.run(lambda: time.sleep(0.3), timeout=0.05)
    asyncio.run(go())
    assert q.waiting == 0 and q.running == 0


# ------------------------------------------------------------------------------------------------ cache, order, dedupe
def test_the_second_ask_is_served_from_the_cache_without_earth_engine():
    store = Store()
    steps = [step("deforestation", "Chennai"), step("builtup_change", "Madurai")]
    collect(steps, AREAS, store=store)
    evs, rec, comp, *_ = collect(steps, AREAS, store=store)
    assert comp.calls == [] and all(e["result"]["from_cache"] for e in evs if e["type"] == "step_result") and all(e["result"]["status"] == "ok" for e in evs if e["type"] == "step_result")
    assert rec.layers[0]["image"] is None                       # the image is not cached; the map rebuilds it on demand
    n = len(store.sets)
    collect(steps, AREAS, store=store)
    assert len(store.sets) == n                                  # a cache hit is not written back


def test_a_different_area_period_or_day_is_a_different_cache_entry():
    a, b = AREAS["Chennai"], AREAS["Madurai"]
    base = ex.cache_params(step("deforestation", "x"), a, TODAY)
    assert ex.cache_params(step("deforestation", "x", "2020-01-01", "2024-12-31"), a, TODAY) != base
    assert ex.cache_params(step("deforestation", "x"), a, TODAY) == base
    assert ex.cache_params(step("deforestation", "x"), b, TODAY) != base
    assert ex.cache_params(step("deforestation", "x", "2019-01-01"), a, TODAY) != base and ex.cache_params(step("deforestation", "x"), a, TODAY + dt.timedelta(days=1)) != base
    assert ex.cache_params(step("builtup_change", "x"), a, TODAY) != base


def test_only_answers_worth_remembering_are_cached():
    store = Store()
    comp = Compute(metrics={**METRICS, "deforestation": {"forest_loss_km2": 0.0, "total_forest_2000_km2": 0.0}, "fire_detection": {}})
    evs, *_ = collect([step("deforestation", "Chennai"), step("fire_detection", "Madurai", "2025-01-01", "2025-12-31"), step("builtup_change", "Madurai")], AREAS, compute=comp, store=store)
    statuses = {e["result"]["tool"]: e["result"]["status"] for e in evs if e["type"] == "step_result"}
    assert statuses == {"deforestation": "not_applicable", "fire_detection": "insufficient", "builtup_change": "ok"}
    cached_tools = {k.split("{")[0] for k, _ in store.sets}
    assert cached_tools == {"agent_step"} and len(store.sets) == 2            # not_applicable and ok are remembered; insufficient (maybe a bad pass) is not


def test_cached_steps_go_first_then_cheapest_first_and_ties_keep_the_asked_order():
    store = Store()
    steps = [step("flood_detection", "Chennai", "2025-08-01", "2025-08-31"), step("builtup_change", "Madurai"), step("deforestation", "Chennai"), step("fire_detection", "Madurai", "2025-01-01", "2025-12-31")]
    store.d[store.key("agent_step", ex.cache_params(steps[1], AREAS["Madurai"], TODAY))] = METRICS["builtup_change"]
    order = ex.order_steps(steps, AREAS, store, TODAY)
    assert order == [1, 3, 2, 0]                                  # cached builtup; then fire (20 s), deforestation (25 s), flood (40 s)
    assert ex.order_steps(steps[:1], AREAS, None, TODAY) == [0]
    evs, *_ = collect(steps, AREAS, compute=Compute(metrics={**METRICS, "flood_detection": {"flood_area_km2": 1.0, "reference_scenes_used": 3, "flood_period_scenes_used": 2}}), store=store)
    assert evs[0]["order"] == [1, 3, 2, 0] and [e["result"]["index"] for e in evs if e["type"] == "step_result"] == [1, 3, 2, 0] and [r["index"] for r in evs[-1]["results"]] == [0, 1, 2, 3]


def test_the_same_analysis_asked_twice_runs_once():
    twin = {"Chennai": AREAS["Chennai"], "Chennai city": area("Chennai city", 80.0)}
    twin["Chennai city"].geometry = AREAS["Chennai"].geometry
    evs, rec, comp, *_ = collect([step("deforestation", "Chennai"), step("deforestation", "Chennai city")], twin)
    res = [e["result"] for e in evs if e["type"] == "step_result"]
    assert len(comp.calls) == 1 and res[1]["note"] == "Same analysis as step 1; not run again." and res[1]["headline"] == res[0]["headline"] and res[1]["place"] == "Chennai city" and set(rec.layers) == {0, 1} and rec.layers[1] is rec.layers[0]


# ------------------------------------------------------------------------------------------------ refusals and failures
def test_a_window_the_tool_cannot_run_is_not_run_and_not_silently_changed():
    evs, _, comp, *_ = collect([step("builtup_change", "Chennai", "2025-06-01", "2026-06-01"), step("deforestation", "Madurai")], AREAS)
    res = {e["result"]["index"]: e["result"] for e in evs if e["type"] == "step_result"}
    assert res[0]["status"] == "not_runnable" and "needs at least 2 years" in res[0]["headline"] and res[0]["numbers"] == [] and res[0]["layer"]["available"] is False
    assert [c[0] for c in comp.calls] == ["deforestation"] and evs[-1]["summary"]["counts"] == {"not_runnable": 1, "ok": 1}


def test_a_failed_step_is_reported_and_the_rest_still_run():
    comp = Compute(fail={"builtup_change": ValueError("No cloud-free Dynamic World imagery found for 2020-01-01 - 2025-12-31.")})
    evs, *_ = collect([step("builtup_change", "Madurai"), step("deforestation", "Chennai"), step("vegetation_change", "Chennai")], AREAS, compute=comp)
    kinds = [(e["type"], e["result"]["tool"]) for e in evs if "result" in e]
    assert ("step_error", "builtup_change") in kinds and ("step_result", "deforestation") in kinds and ("step_result", "vegetation_change") in kinds and evs[-1]["type"] == "done"
    err = [e for e in evs if e["type"] == "step_error"][0]["result"]
    assert err["status"] == "error" and err["headline"].startswith("No cloud-free Dynamic World imagery") and err["numbers"] == []
    assert evs[-1]["summary"]["counts"] == {"error": 1, "ok": 2} and "1 failed" in evs[-1]["summary"]["text"]


def test_unexpected_errors_are_summarised_without_internals_and_never_become_numbers():
    comp = Compute(fail={"deforestation": RuntimeError("EEException: Computation timed out. /srv/secret/path")})
    evs, *_ = collect([step("deforestation", "Chennai")], AREAS, compute=comp)
    e = [x for x in evs if x["type"] == "step_error"][0]["result"]
    assert "RuntimeError" in e["headline"] and "secret" not in e["headline"] and "Nothing was assumed" in e["headline"] and e["numbers"] == []


def test_a_step_that_takes_too_long_is_stopped_and_reported():
    evs, *_ = collect([step("deforestation", "Chennai"), step("fire_detection", "Madurai", "2025-01-01", "2025-12-31")], AREAS, compute=Compute(delay=0.3), timeout=0.05)
    errs = [e["result"] for e in evs if e["type"] == "step_error"]
    assert len(errs) == 2 and "took longer than" in errs[0]["headline"] and evs[-1]["type"] == "done"


def test_cancel_stops_the_remaining_steps_between_steps():
    steps = [step("deforestation", "Chennai"), step("builtup_change", "Madurai"), step("vegetation_change", "Chennai")]
    evs, rec, comp, *_ = collect(steps, AREAS, cancel_after=1)
    res = [e["result"] for e in evs if e["type"] == "step_result"]
    assert [r["status"] for r in res] == ["ok", "cancelled", "cancelled"] and len(comp.calls) == 1 and evs[-1]["summary"]["cancelled"] is True and "2 stopped before running" in evs[-1]["summary"]["text"]


# ------------------------------------------------------------------------------------------------ budget
def test_one_active_run_per_client_and_the_slot_is_released():
    b = ex.Budget(max_active=1, max_steps_hour=10)
    b.acquire("a", 2, 100.0)
    with pytest.raises(ex.BudgetExceeded, match="already have an analysis running"):
        b.acquire("a", 1, 101.0)
    b.acquire("other", 1, 101.0)
    b.release("a")
    b.acquire("a", 1, 102.0)
    b.release("a"); b.release("a"); b.release("a")
    assert b.active["a"] == 0                                    # never goes negative


def test_hourly_step_limit_rolls_over_after_an_hour():
    b = ex.Budget(max_active=5, max_steps_hour=4)
    b.acquire("a", 3, 0.0); b.release("a")
    with pytest.raises(ex.BudgetExceeded, match="Hourly limit reached \\(4"):
        b.acquire("a", 2, 100.0)
    b.acquire("a", 2, 3601.0)                                    # the first three steps are now more than an hour old


def test_the_slot_is_released_when_the_run_finishes_and_when_the_reader_walks_away():
    b = ex.Budget()
    collect([step("deforestation", "Chennai")], AREAS, budget=b)
    assert b.active["c1"] == 0

    async def walk_away():
        rec = ex.RunStore().create("c1", time.time())
        g = ex.run_plan([step("deforestation", "Chennai"), step("builtup_change", "Madurai")], AREAS, rec=rec, today=TODAY, compute=Compute(), queue=ex.EEQueue(1), store=Store(), budget=b)
        await g.__anext__()
        assert b.active["c1"] == 1
        await g.aclose()
    asyncio.run(walk_away())
    assert b.active["c1"] == 0


def test_a_second_run_while_one_is_active_is_refused_at_the_start():
    b = ex.Budget()
    b.acquire("c1", 1, time.time())
    with pytest.raises(ex.BudgetExceeded):
        collect([step("deforestation", "Chennai")], AREAS, budget=b)


# ------------------------------------------------------------------------------------------------ estimate, summary, runs
def test_the_estimate_asks_for_a_go_ahead_only_when_long_and_says_it_is_a_guess():
    one = ex.estimate([step("fire_detection", "Chennai")])
    assert one == {"seconds_estimate": 20, "needs_confirmation": False, "note": one["note"]} and "not measured" in one["note"]
    two = ex.estimate([step("deforestation", "Chennai"), step("builtup_change", "Madurai")])
    assert two["seconds_estimate"] == 55 and two["needs_confirmation"] is True
    assert ex.estimate([step("deforestation", "a"), step("builtup_change", "b")], cached=[True, True])["seconds_estimate"] == 0
    assert ex.estimate([step("fire_detection", "a"), step("deforestation", "b")], cached=[False, True])["needs_confirmation"] is False
    assert ex.estimate([step("builtup_change", "a")])["seconds_estimate"] == 30 and ex.estimate([step("builtup_change", "a")])["needs_confirmation"] is False   # exactly 30 does not ask


def test_run_records_expire_and_the_store_is_bounded():
    s = ex.RunStore()
    old = s.create("a", 0.0)
    fresh = s.create("a", ex.RUN_TTL_S + 10)
    assert s.get(old.run_id) is None and s.get(fresh.run_id) is fresh
    for i in range(ex.MAX_RUNS_KEPT + 20):
        s.create("a", ex.RUN_TTL_S + 10)
    assert len(s.runs) <= ex.MAX_RUNS_KEPT


def test_the_footer_says_what_the_results_are_and_are_not():
    assert ex.FOOTER.startswith("These are satellite-derived estimates") and "not been checked against field data" in ex.FOOTER and "not why" in ex.FOOTER


def test_summarise_wording():
    cards = [{"status": "ok", "label": "A", "place": "X", "headline": "h1"}, {"status": "not_applicable", "label": "B", "place": "Y", "headline": "h2"}, {"status": "insufficient", "label": "C", "place": "Z", "headline": "h3"}]
    s = ex.summarise(cards)
    assert s["text"].splitlines()[0] == "3 analyses: 1 returned a result; 1 did not apply to the area; 1 had too little data to say." and s["counts"] == {"ok": 1, "not_applicable": 1, "insufficient": 1}
    assert ex.summarise(cards[:1])["text"].startswith("1 analysis: 1 returned") and ex.summarise([])["text"].startswith("0 analyses: nothing ran.")


# ------------------------------------------------------------------------------------------------ the map layer
def test_a_layer_is_a_fresh_url_from_the_kept_image_and_never_stored():
    evs, rec, comp, *_ = collect([step("deforestation", "Chennai")], AREAS)
    seen = []
    out = asyncio.run(ex.make_layer(rec, 0, tile=lambda img, color: seen.append((img.tag, color)) or "https://tiles/{z}/{x}/{y}"))
    assert out["legend"]["title"] == "Tree cover loss" and out["title"] == "Tree cover loss" and out["color"] == "#FF4136"
    assert out["tile_url"].startswith("https://tiles/") and seen == [("deforestation", "#FF4136")] and out["geometry"] == AREAS["Chennai"].geometry and out["legend"]["items"][0]["label"] == "pixels that lost canopy in the period"
    assert (out["start"], out["end"]) == ("2020-01-01", "2025-12-31") and len(comp.calls) == 1                         # no recompute while the image is kept
    assert "tile_url" not in json.dumps([e for e in evs if e["type"] == "done"][0]["results"])                     # results never carry a URL (they expire)


def test_a_layer_for_a_cached_result_is_rebuilt_through_the_queue():
    store = Store()
    steps = [step("deforestation", "Chennai")]
    collect(steps, AREAS, store=store)
    _, rec, _, *_ = collect(steps, AREAS, store=store)
    comp = Compute()
    out = asyncio.run(ex.make_layer(rec, 0, compute=comp, queue=ex.EEQueue(1), tile=lambda img, color: "https://tiles/x"))
    assert out["tile_url"] == "https://tiles/x" and len(comp.calls) == 1 and rec.layers[0]["image"].tag == "deforestation"


def test_layer_errors_are_plain():
    rec = ex.RunStore().create("c1", time.time())
    with pytest.raises(ValueError, match="no map layer"):
        asyncio.run(ex.make_layer(rec, 3))
    rec.layers[0] = {"image": None, "tool": "deforestation", "geometry": sq(77), "start": "2020-01-01", "end": "2025-12-31"}
    with pytest.raises(ValueError, match="could not be rebuilt"):
        asyncio.run(ex.make_layer(rec, 0, compute=lambda *a: {"metrics": {}}, queue=ex.EEQueue(1), tile=lambda *a: "x"))


def test_only_ok_results_get_a_map_layer():
    comp = Compute(metrics={**METRICS, "deforestation": {"forest_loss_km2": 0.0, "total_forest_2000_km2": 0.0}})
    evs, rec, *_ = collect([step("deforestation", "Chennai"), step("builtup_change", "Madurai")], AREAS, compute=comp)
    res = {e["result"]["tool"]: e["result"] for e in evs if e["type"] == "step_result"}
    assert res["deforestation"]["layer"]["available"] is False and res["builtup_change"]["layer"]["available"] is True and set(rec.layers) == {1}


def test_a_large_area_note_travels_with_its_result():
    big = {"Chennai": area("Chennai", 80.0, large=True, notes=["Large area: Earth Engine may sample it more coarsely than usual, so small features can be missed."], area_km2=2500.0)}
    evs, *_ = collect([step("deforestation", "Chennai")], big)
    assert any("Large area" in c for c in [e for e in evs if e["type"] == "step_result"][0]["result"]["caveats"])


# ------------------------------------------------------------------------------------------------ HTTP surface
@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.api import agent_endpoints as ae
    monkeypatch.setattr(ex, "default_store", lambda: Store())
    monkeypatch.setattr(ex, "BUDGET", ex.Budget())
    ae.PLANS.plans.clear()
    ex.RUNS.runs.clear()
    return TestClient(app)


def sse_events(resp):
    out = []
    for line in resp.iter_lines():
        if line.startswith("data: "):
            out.append(json.loads(line[6:]))
    return out


def test_tools_endpoint_lists_contracts(client):
    j = client.get("/api/v1/agent/tools").json()
    assert {t["id"] for t in j["tools"]} == set(R.REGISTRY) and j["max_steps"] == 6 and all(t["cannot_claim"] for t in j["tools"]) and j["examples"]


def make_resolver(areas, errors=None):
    async def resolve(place, qualifier=None):
        if errors and place in errors:
            raise errors[place]
        return areas[place]
    return resolve


def test_preview_resolves_places_and_remembers_what_it_showed():
    from app.api import agent_endpoints as ae
    out = asyncio.run(ae.build_preview("deforestation in Chennai and built-up change in Madurai", {}, "c1", today=TODAY, resolve=make_resolver(AREAS), llm=None))
    assert out["ok"] and out["plan"]["source"] == "router" and set(out["areas"]) == {"Chennai", "Madurai"} and out["areas"]["Chennai"]["geometry"]["type"] == "Polygon"
    assert out["estimate"]["seconds_estimate"] == 55 and out["needs_confirmation"] is True and any("about 55 seconds" in r for r in out["confirmation_reasons"]) and "OpenStreetMap" in out["attribution"]
    sp = ae.PLANS.get(out["plan_id"], "c1")
    assert [s.place for s in sp.steps] == ["Chennai", "Madurai"] and sp.areas["Madurai"].name == "Madurai"
    assert ae.PLANS.get(out["plan_id"], "someone-else") is None                                     # a plan belongs to the client that made it


def test_a_quick_single_step_plan_needs_no_go_ahead_but_ambiguity_and_circles_do():
    from app.api import agent_endpoints as ae
    one = {"Chennai": AREAS["Chennai"]}
    out = asyncio.run(ae.build_preview("fire in Chennai", {}, "c1", today=TODAY, resolve=make_resolver(one), llm=None))
    assert out["ok"] and out["needs_confirmation"] is False and out["confirmation_reasons"] == []
    amb = {"Chennai": area("Chennai", ambiguous=True, alternatives=[{"display_name": "Chennai, Elsewhere", "osm_ref": "relation/2", "qualifier": "elsewhere"}])}
    out = asyncio.run(ae.build_preview("fire in Chennai", {}, "c1", today=TODAY, resolve=make_resolver(amb), llm=None))
    assert out["needs_confirmation"] and any("matches more than one place" in r for r in out["confirmation_reasons"]) and out["areas"]["Chennai"]["alternatives"][0]["osm_ref"] == "relation/2"
    circ = {"Chennai": area("Chennai", source="osm_point_circle")}
    assert any("no boundary" in r for r in asyncio.run(ae.build_preview("fire in Chennai", {}, "c1", today=TODAY, resolve=make_resolver(circ), llm=None))["confirmation_reasons"])
    big = {"Chennai": area("Chennai", large=True, area_km2=2500.0)}
    assert any("large area" in r for r in asyncio.run(ae.build_preview("fire in Chennai", {}, "c1", today=TODAY, resolve=make_resolver(big), llm=None))["confirmation_reasons"])


def test_a_place_that_cannot_be_used_is_reported_and_the_rest_still_planned():
    from app.api import agent_endpoints as ae
    from app.services.agent import area as am
    out = asyncio.run(ae.build_preview("deforestation in Chennai and built-up change in Atlantis", {}, "c1", today=TODAY, resolve=make_resolver(AREAS, {"Atlantis": am.PlaceNotFound("I could not find a place called 'Atlantis'.")}), llm=None))
    assert out["ok"] and list(out["areas"]) == ["Chennai"] and "Atlantis" in out["area_errors"] and any("could not be used" in r for r in out["confirmation_reasons"])
    assert [s.tool for s in ae.PLANS.get(out["plan_id"], "c1").steps] == ["deforestation"]
    none = asyncio.run(ae.build_preview("deforestation in Atlantis", {}, "c1", today=TODAY, resolve=make_resolver({}, {"Atlantis": am.AreaTooLarge("too big")}), llm=None))
    assert none["ok"] is False and none["plan_id"] is None and none["message"] == "None of the places could be used.\nAtlantis: too big"


def test_each_place_is_looked_up_once_however_many_steps_use_it():
    from app.api import agent_endpoints as ae
    seen = []

    async def resolve(place, qualifier=None):
        seen.append(place)
        return AREAS["Chennai"]
    out = asyncio.run(ae.build_preview("deforestation and vegetation change in Chennai", {}, "c1", today=TODAY, resolve=resolve, llm=None))
    assert seen == ["Chennai"] and len(ae.PLANS.get(out["plan_id"], "c1").steps) == 2


def test_an_interpreted_request_always_asks_for_a_go_ahead():
    from app.api import agent_endpoints as ae
    one = {"Chennai": AREAS["Chennai"]}
    llm = lambda system, user: json.dumps({"steps": [{"tool": "fire_detection", "place": "Chennai", "start": None, "end": None}]})
    out = asyncio.run(ae.build_preview("anything burning around Chennai lately", {}, "c1", today=TODAY, resolve=make_resolver(one), llm=llm))
    assert out["plan"]["source"] == "llm" and out["needs_confirmation"] and any("interpreted your request" in r for r in out["confirmation_reasons"])
    two = {"Chennai": AREAS["Chennai"], "Madurai": AREAS["Madurai"]}
    out = asyncio.run(ae.build_preview("fire in Chennai and Madurai", {}, "c1", today=TODAY, resolve=make_resolver(two), llm=None))
    assert out["plan"]["confidence"] == "medium" and any("interpreted your request" in r for r in out["confirmation_reasons"])


def test_the_plan_endpoint_is_wired_to_the_real_model_client():
    import inspect
    from app.api import agent_endpoints as ae
    assert inspect.signature(ae.build_preview).parameters["llm"].default is ae.groq_json and inspect.signature(ae.build_preview).parameters["resolve"].default is ae.area_mod.resolve_place


def test_an_unplannable_request_returns_the_reason_and_examples():
    from app.api import agent_endpoints as ae
    out = asyncio.run(ae.build_preview("drought in Rajasthan", {}, "c1", today=TODAY, resolve=make_resolver({}), llm=None))
    assert out["ok"] is False and "drought index" in out["message"] and out["examples"] and "plan_id" not in out


def test_the_choice_that_settles_an_ambiguous_name_is_passed_to_the_resolver():
    from app.api import agent_endpoints as ae
    seen = {}

    async def resolve(place, qualifier=None):
        seen[place] = qualifier
        return AREAS["Chennai"]
    asyncio.run(ae.build_preview("fire in Chennai", {"Chennai": "relation/2"}, "c1", today=TODAY, resolve=resolve, llm=None))
    assert seen == {"Chennai": "relation/2"}


def test_run_streams_events_and_refuses_an_unknown_or_foreign_plan(client, monkeypatch):
    from app.api import agent_endpoints as ae
    comp = Compute()
    monkeypatch.setattr(ex, "default_compute", comp)
    sp = ae.PLANS.put("testclient", [step("deforestation", "Chennai"), step("fire_detection", "Madurai", "2025-01-01", "2025-12-31")], AREAS)
    with client.stream("POST", "/api/v1/agent/run", json={"plan_id": sp.plan_id}) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream") and r.headers["x-accel-buffering"] == "no" and r.headers["cache-control"] == "no-cache"
        evs = sse_events(r)
    assert [e["type"] for e in evs] == ["start", "step_start", "step_result", "step_start", "step_result", "done"] and evs[-1]["summary"]["counts"] == {"ok": 2}
    assert client.post("/api/v1/agent/run", json={"plan_id": "nope"}).status_code == 404
    other = ae.PLANS.put("someone-else", [step("deforestation", "Chennai")], AREAS)
    assert client.post("/api/v1/agent/run", json={"plan_id": other.plan_id}).status_code == 404


def test_run_while_another_is_active_is_refused_with_a_message(client, monkeypatch):
    from app.api import agent_endpoints as ae
    ex.BUDGET.acquire("testclient", 1, time.time())
    monkeypatch.setattr(ex, "default_compute", Compute())
    sp = ae.PLANS.put("testclient", [step("deforestation", "Chennai")], AREAS)
    with client.stream("POST", "/api/v1/agent/run", json={"plan_id": sp.plan_id}) as r:
        evs = sse_events(r)
    assert evs == [{"type": "refused", "message": "You already have an analysis running. Wait for it to finish, or stop it first."}]


def test_cancel_and_layer_endpoints(client, monkeypatch):
    rec = ex.RUNS.create("testclient", time.time())
    rec.layers[0] = {"image": Img("deforestation"), "tool": "deforestation", "geometry": sq(77), "start": "2020-01-01", "end": "2025-12-31"}
    monkeypatch.setattr(ex, "default_tile", lambda img, color: "https://tiles/ok")
    r = client.post("/api/v1/agent/layer", json={"run_id": rec.run_id, "index": 0})
    assert r.status_code == 200 and r.json()["tile_url"] == "https://tiles/ok"
    assert client.post("/api/v1/agent/layer", json={"run_id": rec.run_id, "index": 5}).status_code == 422
    assert client.post("/api/v1/agent/layer", json={"run_id": "nope", "index": 0}).status_code == 404
    c = client.post("/api/v1/agent/cancel", json={"run_id": rec.run_id})
    assert c.status_code == 200 and rec.cancel.is_set() and "cannot be interrupted" in c.json()["note"]
    assert client.post("/api/v1/agent/cancel", json={"run_id": "nope"}).status_code == 404
    foreign = ex.RUNS.create("someone-else", time.time())
    assert client.post("/api/v1/agent/cancel", json={"run_id": foreign.run_id}).status_code == 404 and not foreign.cancel.is_set()
    assert client.post("/api/v1/agent/layer", json={"run_id": foreign.run_id, "index": 0}).status_code == 404


def test_plan_endpoint_validates_input_and_maps_failures(client, monkeypatch):
    from app.api import agent_endpoints as ae
    assert client.post("/api/v1/agent/plan", json={"text": "x" * 601}).status_code == 422
    assert client.post("/api/v1/agent/plan", json={}).status_code == 422

    async def boom(*a, **k):
        raise RuntimeError("secret internals")
    monkeypatch.setattr(ae, "build_preview", boom)
    r = client.post("/api/v1/agent/plan", json={"text": "fire in Chennai"})
    assert r.status_code == 502 and "secret" not in r.text and "RuntimeError" in r.json()["detail"]

    async def fine(text, choices, who, **k):
        return {"ok": True, "echo": [text, choices]}
    monkeypatch.setattr(ae, "build_preview", fine)
    assert client.post("/api/v1/agent/plan", json={"text": "fire in Chennai", "choices": {"Chennai": "Bihar"}}).json() == {"ok": True, "echo": ["fire in Chennai", {"Chennai": "Bihar"}]}


def test_the_event_stream_sends_keepalives_while_a_slow_step_runs(monkeypatch):
    from app.api import agent_endpoints as ae
    monkeypatch.setattr(ae, "KEEPALIVE_S", 0.05)

    async def slow():
        await asyncio.sleep(0.2)
        yield {"type": "done"}

    async def collect_sse():
        return [x async for x in ae._sse(slow())]
    out = asyncio.run(collect_sse())
    assert out[-1] == 'data: {"type": "done"}\n\n' and out.count(": keepalive\n\n") >= 2


def test_when_no_place_can_be_used_the_message_gives_each_places_own_reason(caplog):
    from app.api import agent_endpoints as ae
    from app.services.agent import area as am
    resolver = make_resolver({}, {"Chennai": am.GeocoderUnavailable("The place-name service is busy (too many requests). Try again in a minute."), "Madurai": am.AreaTooLarge("Madurai covers about 9,000 km2, more than the 5,000 km2 limit.")})
    with caplog.at_level("WARNING", logger=ae.logger.name):
        out = asyncio.run(ae.build_preview("deforestation in Chennai and built-up change in Madurai", {}, "c1", today=TODAY, resolve=resolver, llm=None))
    assert out["ok"] is False
    lines = out["message"].split("\n")
    assert lines[0] == "None of the places could be used." and "Chennai: The place-name service is busy" in lines[1] and "Madurai: Madurai covers about 9,000 km2" in lines[2] and len(lines) == 3
    assert "GeocoderUnavailable" in caplog.text and "AreaTooLarge" in caplog.text and "Chennai" in caplog.text


def test_a_planned_run_still_has_no_message_when_a_place_works():
    from app.api import agent_endpoints as ae
    out = asyncio.run(ae.build_preview("deforestation in Chennai", {}, "c1", today=TODAY, resolve=make_resolver(AREAS), llm=None))
    assert out["ok"] is True and out["message"] is None


def test_a_substituted_boundary_needs_the_person_to_confirm_and_the_reason_names_both():
    from app.api import agent_endpoints as ae
    a = area("Chennai")
    a.substituted_for = "Chennai, Tamil Nadu, India (about 15,698 km2)"
    out = asyncio.run(ae.build_preview("deforestation in Chennai", {}, "c1", today=TODAY, resolve=make_resolver({"Chennai": a}), llm=None))
    assert out["ok"] and out["needs_confirmation"] and any("first matched Chennai, Tamil Nadu, India (about 15,698 km2)" in r and "over the size limit" in r for r in out["confirmation_reasons"])
    plain = asyncio.run(ae.build_preview("deforestation in Chennai", {}, "c1", today=TODAY, resolve=make_resolver(AREAS), llm=None))
    assert not any("first matched" in r for r in plain["confirmation_reasons"])
