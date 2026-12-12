"""make_agent_fixture.py - writes frontend/ui-tests/fixtures/agent.json from the REAL agent backend code (planner, registry, executor, summary), with Earth Engine and the geocoder replaced by
stand-ins, so the shapes the chat UI is tested against cannot drift from what the server sends. Run from backend/:  python scripts/make_agent_fixture.py
The numbers inside are made up by this script (they are test data, not measurements)."""
import asyncio
import datetime as dt
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.api import agent_endpoints as ae
from app.services.agent import executor as ex
from app.services.agent.area import Area
from app.services.agent.planner import plan

TODAY = dt.date(2026, 12, 10)


def sq(lon, lat, d):
    return {"type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}


def area(name, lon, lat, **kw):
    g = sq(lon, lat, 0.2)
    base = dict(query=name, name=name, display_name=f"{name}, India", osm_ref="relation/1", category="boundary", place_type="administrative", source="osm_boundary", geometry=g,
                area_km2=480.0, vertices_before=5, vertices_after=5, simplify_tolerance_deg=0.0, simplification_area_change_pct=0.0)
    base.update(kw)
    return Area(**base)


AREAS = {"Chennai": area("Chennai", 80.1, 12.9), "Madurai": area("Madurai", 78.0, 9.8, osm_ref="relation/2"),
         "Aurangabad": area("Aurangabad", 75.2, 19.8, ambiguous=True, alternatives=[{"display_name": "Aurangabad, Bihar, India", "osm_ref": "relation/9", "qualifier": "bihar"}])}
METRICS = {
    "deforestation": {"forest_loss_km2": 2.0, "total_forest_2000_km2": 0.0, "loss_pct": 0.0, "annual_loss_rate_km2": 0.0, "analysis_years": 5},
    "builtup_change": {"builtup_gain_km2": 3.0, "builtup_loss_km2": 0.5, "net_change_km2": 2.5, "initial_builtup_km2": 40.0, "final_builtup_km2": 42.5, "initial_builtup_pct_of_aoi": 33.0, "final_builtup_pct_of_aoi": 35.0},
    "fire_detection": {"burned_area_km2": 1.25, "fire_event_count": 4},
}


class Img:
    def selfMask(self):
        return self


def compute(tool, geometry, start, end):
    return {"metrics": dict(METRICS[tool]), "ee_image": Img()}


async def resolve(place, qualifier=None):
    return AREAS[place]


async def main():
    out = {}
    out["preview_two"] = await ae.build_preview("deforestation in Chennai and built-up change in Madurai", {}, "fx", today=TODAY, resolve=resolve, llm=None)
    out["preview_quick"] = await ae.build_preview("fire in Chennai", {}, "fx", today=TODAY, resolve=resolve, llm=None)
    out["preview_ambiguous"] = await ae.build_preview("fire in Aurangabad", {}, "fx", today=TODAY, resolve=resolve, llm=None)
    out["unplannable"] = await ae.build_preview("drought in Rajasthan", {}, "fx", today=TODAY, resolve=resolve, llm=None)
    for key, text in (("events_two", "deforestation in Chennai and built-up change in Madurai"), ("events_quick", "fire in Chennai")):
        pv = out["preview_two" if key == "events_two" else "preview_quick"]
        sp = ae.PLANS.get(pv["plan_id"], "fx")
        rec = ex.RunStore().create("fx", time.time())
        evs = [e async for e in ex.run_plan(sp.steps, sp.areas, rec=rec, today=TODAY, compute=compute, queue=ex.EEQueue(1), store=None, budget=ex.Budget())]
        out[key] = evs
        if key == "events_two":
            out["layer"] = await ex.make_layer(rec, 1, tile=lambda img, color: "https://earthengine.example/tiles/{z}/{x}/{y}")
    for pv in ("preview_two", "preview_quick", "preview_ambiguous"):
        out[pv].pop("plan_id", None)
        out[pv]["plan_id"] = "plan-" + pv
    path = Path(__file__).resolve().parents[2] / "frontend" / "ui-tests" / "fixtures" / "agent.json"
    path.write_text(json.dumps(out, indent=1, sort_keys=True, default=str) + "\n")
    print("wrote", path)


asyncio.run(main())
