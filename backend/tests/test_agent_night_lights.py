"""Night lights in the agent: the interpretation of the monthly series, the routing of the question that first failed, the planner fixes found on the way, and the Spectra-tool adapter.
Earth Engine is replaced by plain functions (MOCK-TESTED ONLY)."""
import asyncio
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from app.services.agent import area as A
from app.services.agent import executor as ex
from app.services.agent import planner as P
from app.services.agent import registry as R

TODAY = dt.date(2026, 12, 12)
W = {"start": "2024-01-01", "end": "2025-12-31"}
CAUSE = re.compile(r"\b(because|due to|caused by|as a result of|owing to|driven by|resulted from)\b", re.I)
TOOL_CAVEATS = ["Night lights are a proxy for lit activity, not a direct measure of economic output.", "This product version is unfiltered: fires, boats, aurora and other temporary lights are included.",
                "Months with zero cloud-free observations over the AOI are shown as gaps, not as darkness.", "The monthly series has a seasonal cycle and serial correlation; Mann-Kendall here ignores both, so treat p-values as indicative."]


def series(y0_vals, y1_vals, gaps=()):
    """Monthly points for two years: dict month->value (None = a gap)."""
    pts = []
    for y, vals in ((2024, y0_vals), (2025, y1_vals)):
        for mo in range(1, 13):
            v = vals.get(mo) if isinstance(vals, dict) else vals[mo - 1]
            pts.append({"date": f"{y}-{mo:02d}-01", "value": v, "std_dev": 1.0 if v is not None else None, "sum_of_lights": 10.0 if v is not None else None, "mean_cf_cvg": 5.0})
    return {"points": pts, "caveats": list(TOOL_CAVEATS), "units": "nW/sr/cm2", "months_in_window": len(pts)}


FULL = series([10.0] * 12, [11.0] * 12)


# ------------------------------------------------------------------------------------------------ interpretation
def test_two_full_years_are_compared_with_both_numbers_and_the_change():
    v = R.interpret_night_lights(FULL, W)
    assert v["status"] == R.OK and v["headline"] == "Average night-light radiance rose from 10.00 in 2024 to 11.00 in 2025 nW/sr/cm2 (+10.0 %)."
    nums = {(n["label"], n["unit"]): n["value"] for n in v["numbers"]}
    assert nums[("Average radiance 2024", "nW/sr/cm2")] == 10.0 and nums[("Average radiance 2025", "nW/sr/cm2")] == 11.0 and nums[("Change", "nW/sr/cm2")] == 1.0 and nums[("Change", "%")] == 10.0 and nums[("Months compared", "")] == 12
    assert not any("Compared on the" in c for c in v["caveats"])


def test_a_fall_and_no_change_are_worded_correctly():
    assert "fell from 10.00 in 2024 to 8.00 in 2025" in R.interpret_night_lights(series([10.0] * 12, [8.0] * 12), W)["headline"] and "(-20.0 %)" in R.interpret_night_lights(series([10.0] * 12, [8.0] * 12), W)["headline"]
    same = R.interpret_night_lights(series([10.0] * 12, [10.0] * 12), W)
    assert same["headline"] == "Average night-light radiance did not change between 2024 and 2025 (10.00 nW/sr/cm2)." and "rose" not in same["headline"] and "fell" not in same["headline"]


def test_a_year_missing_months_is_compared_only_on_the_months_both_years_have():
    y1 = {mo: 20.0 for mo in range(1, 9)}                                    # 2025 only has Jan-Aug (the product lags real time); Sep-Dec are absent
    y1.update({mo: None for mo in range(9, 13)})
    y0 = [10.0] * 8 + [100.0] * 4                                            # 2024's Sep-Dec are very bright: a naive full-year average would be inflated
    v = R.interpret_night_lights(series(y0, y1), W)
    assert v["status"] == R.OK and "from 10.00 in 2024 to 20.00 in 2025" in v["headline"] and "(+100.0 %)" in v["headline"]
    assert {n["label"]: n["value"] for n in v["numbers"]}["Months compared"] == 8 and any("Compared on the 8 calendar month(s) usable in both years" in c for c in v["caveats"])


def test_gaps_are_left_out_never_counted_as_darkness():
    y0 = [10.0] * 12
    y1 = [None, None, None, None] + [20.0] * 8
    v = R.interpret_night_lights(series(y0, y1), W)
    assert "from 10.00 in 2024 to 20.00 in 2025" in v["headline"]                # a zero-filled gap would give 13.3
    assert {n["label"]: n["value"] for n in v["numbers"]}["Months compared"] == 8


def test_too_few_shared_months_gives_no_comparison():
    y1 = [20.0, 20.0, 20.0] + [None] * 9
    v = R.interpret_night_lights(series([10.0] * 12, y1), W)
    assert v["status"] == R.INSUFFICIENT and "Only 3 calendar month(s)" in v["headline"] and "%" not in v["headline"]
    four = R.interpret_night_lights(series([10.0] * 12, [20.0] * 4 + [None] * 8), W)
    assert four["status"] == R.OK                                              # the edge (4 shared months) is allowed


def test_no_usable_month_at_all_is_insufficient_not_zero_light():
    v = R.interpret_night_lights(series([None] * 12, [None] * 12), W)
    assert v["status"] == R.INSUFFICIENT and "neither compared nor ruled out" in v["headline"] and [n["value"] for n in v["numbers"]] == [24, 0] and "dark" not in v["headline"]


def test_a_single_year_is_summarised_without_inventing_a_change():
    pts = [p for p in FULL["points"] if p["date"].startswith("2025")]
    v = R.interpret_night_lights({**FULL, "points": pts}, {"start": "2025-01-01", "end": "2025-12-31"})
    assert v["status"] == R.OK and "in 2025 was 11.00" in v["headline"] and "12 of 12 months usable" in v["headline"] and "no change is calculated" in v["headline"] and "%" not in v["headline"]


@pytest.mark.parametrize("base", [0.0, -0.4])
def test_a_starting_level_that_is_not_above_zero_gives_no_percentage(base):
    v = R.interpret_night_lights(series([base] * 12, [1.0] * 12), W)                  # VIIRS radiance can be slightly negative in very dark places
    assert v["status"] == R.OK and "not above zero" in v["headline"] and all(n["unit"] != "%" for n in v["numbers"]) and "rose" in v["headline"]


def test_each_year_is_averaged_over_the_shared_months_only_not_over_all_its_own_months():
    y0 = [None] * 4 + [10.0] * 8                                              # 2024: no reading Jan-Apr
    y1 = [50.0] * 4 + [20.0] * 8                                              # 2025: very bright Jan-Apr, which 2024 cannot be compared on
    v = R.interpret_night_lights(series(y0, y1), W)
    assert "from 10.00 in 2024 to 20.00 in 2025" in v["headline"] and "(+100.0 %)" in v["headline"]


def test_wording_never_claims_a_cause_significance_or_economic_meaning_and_keeps_the_tools_own_limits():
    v = R.interpret_night_lights(FULL, W)
    text = v["headline"] + " ".join(v["caveats"])
    assert not CAUSE.search(text) and "significant" not in v["headline"].lower() and "growth" not in v["headline"].lower()
    assert any("not a direct measure of economic output" in c for c in v["caveats"]) and any("unfiltered" in c for c in v["caveats"]) and any("not as darkness" in c for c in v["caveats"])
    assert not any("Mann-Kendall" in c for c in v["caveats"]) and any("No significance test" in c for c in v["caveats"])


@pytest.mark.parametrize("bad", [{}, {"points": "x"}, {"points": None}])
def test_unreadable_statistics_are_insufficient(bad):
    assert R.interpret_night_lights(bad, W)["status"] == R.INSUFFICIENT


def test_malformed_points_are_skipped_not_fatal():
    pts = [{"date": None, "value": 5}, {"date": "bad", "value": 5}, "x", {"date": "2024-01-01", "value": float("nan")}, {"date": "2024-02-01", "value": True}] + FULL["points"]
    assert R.interpret_night_lights({"points": pts}, W)["status"] == R.OK


# ------------------------------------------------------------------------------------------------ the tool contract and routing
def test_night_lights_is_a_registered_tool_without_a_map_and_with_its_limits():
    t = R.tool("night_lights")
    assert t.source == "spectra" and t.metric_fn == "compute_night_lights" and t.layer == {} and t.public()["has_map"] is False and t.min_start == "2014-01-01" and t.compares_two_years is False
    assert "economic output or GDP" in t.cannot_claim and "that a month without a reading was dark" in t.cannot_claim
    assert R.check_window("night_lights", "2013-12-01", "2020-01-01", TODAY) and R.check_window("night_lights", "2024-01-01", "2025-12-31", TODAY) is None
    assert R.check_window("night_lights", "2025-01-01", "2025-06-01", TODAY) is None                # a short window is allowed: it just yields no year-on-year change


@pytest.mark.parametrize("q", ["night lights in Jaipur since 2020", "nightlights in Jaipur since 2020", "night-time lights in Jaipur since 2020", "nighttime lights in Jaipur since 2020", "VIIRS in Jaipur since 2020",
                               "lights at night in Jaipur since 2020", "light radiance in Jaipur since 2020"])
def test_the_keywords_find_the_tool(q):
    p = P.plan(q, TODAY)
    assert p.ok and p.steps[0].tool == "night_lights" and p.steps[0].place.lower().startswith("jaipur")


def test_the_question_that_first_failed_now_plans_correctly():
    p = P.plan("how much night lights increased in jaipur on an average between 2024 And 2025", TODAY)
    assert p.ok and p.confidence == "high" and [(s.tool, s.place, s.start, s.end, s.dates_from) for s in p.steps] == [("night_lights", "jaipur", "2024-01-01", "2025-12-31", "query")]


# ------------------------------------------------------------------------------------------------ planner fixes found on the way
@pytest.mark.parametrize("q, place, start, end", [
    ("forest loss in Pune between 2019 and 2023", "Pune", "2019-01-01", "2023-12-31"), ("forest loss in Pune BETWEEN 2019 AND 2023", "Pune", "2019-01-01", "2023-12-31"),
    ("built-up change in Jaipur on an average between 2021 And 2025", "Jaipur", "2021-01-01", "2025-12-31"), ("vegetation change in Pune from 2019 to 2023 on average", "Pune", "2019-01-01", "2023-12-31"),
    ("vegetation change in Pune, on an average, since 2019", "Pune", "2019-01-01", "2026-12-12"), ("fires in Goa overall, please", "Goa", "2025-12-12", "2026-12-12"),
])
def test_between_x_and_y_is_one_period_and_trailing_filler_is_not_part_of_the_place(q, place, start, end):
    p = P.plan(q, TODAY)
    assert p.ok and len(p.steps) == 1 and (p.steps[0].place, p.steps[0].start, p.steps[0].end) == (place, start, end)


def test_and_still_separates_two_requests_next_to_a_between_period():
    p = P.plan("built-up change in Chennai and Madurai between 2019 and 2024", TODAY)
    assert [(s.tool, s.place, s.start, s.end) for s in p.steps] == [("builtup_change", "Chennai", "2019-01-01", "2024-12-31"), ("builtup_change", "Madurai", "2019-01-01", "2024-12-31")]
    q = P.plan("deforestation in Chennai and night lights in Madurai", TODAY)
    assert [(s.tool, s.place) for s in q.steps] == [("deforestation", "Chennai"), ("night_lights", "Madurai")]


def test_a_place_that_really_ends_in_a_filler_looking_word_is_left_alone():
    assert P.clean_place("Overall Hill") == "Overall Hill" and P.clean_place("Jaipur, on an average") == "Jaipur" and P.clean_place("Jaipur on average, in total") == "Jaipur"


# ------------------------------------------------------------------------------------------------ adapter and executor
SQ = {"type": "Polygon", "coordinates": [[[75.7, 26.8], [75.9, 26.8], [75.9, 27.0], [75.7, 27.0], [75.7, 26.8]]]}


def jaipur():
    return A.Area(query="Jaipur", name="Jaipur", display_name="Jaipur, Rajasthan, India", osm_ref="relation/1", category="boundary", place_type="administrative", source="osm_boundary", geometry=SQ, area_km2=480.0,
                  vertices_before=5, vertices_after=5, simplify_tolerance_deg=0.0, simplification_area_change_pct=0.0)


def test_the_spectra_adapter_calls_the_named_function_and_drops_expiring_urls(monkeypatch):
    from app.services import gee_remote_sensing as rs
    seen = {}

    def fake(aoi, start_date, end_date):
        seen.update(a=aoi, s=start_date, e=end_date)
        return {**FULL, "map_layer": {"tile_url": "https://ee/expiring"}, "download_url": "https://ee/dl", "download_note": "x", "weird": float("inf"), "when": dt.date(2025, 1, 1)}
    monkeypatch.setattr(rs, "compute_night_lights", fake)
    out = ex.default_compute("night_lights", SQ, "2024-01-01", "2025-12-31")
    assert seen == {"a": SQ, "s": "2024-01-01", "e": "2025-12-31"} and out["ee_image"] is None
    assert not {"map_layer", "download_url", "download_note"} & set(out["metrics"]) and out["metrics"]["points"] == FULL["points"]
    json.dumps(out["metrics"])                                                                         # safe to cache
    assert out["metrics"]["when"] == "2025-01-01"


def test_a_metrics_tool_still_goes_to_the_gee_client(monkeypatch):
    from app.services import gee_client
    monkeypatch.setattr(gee_client, "compute_deforestation", lambda aoi, start_date, end_date: {"metrics": {"x": 1}, "ee_image": "img"})
    assert ex.default_compute("deforestation", SQ, "2021-01-01", "2025-12-31") == {"metrics": {"x": 1}, "ee_image": "img"}


class Store:
    def __init__(self):
        self.d = {}

    def key(self, tool, params):
        return tool + repr(sorted(params.items()))

    def get(self, key, count_miss=True):
        from types import SimpleNamespace
        return SimpleNamespace(value=self.d[key]) if key in self.d else None

    def set(self, key, value, ttl):
        self.d[key] = value


def run_one(compute, store=None):
    rec = ex.RunRecord("r", "c", time.time())
    step = P.Step("night_lights", "Jaipur", "2024-01-01", "2025-12-31", dates_from="query")

    async def go():
        return [e async for e in ex.run_plan([step], {"Jaipur": jaipur()}, rec=rec, compute=compute, queue=ex.EEQueue(1), store=store, budget=ex.Budget(), today=TODAY)]
    return rec, asyncio.run(go())


def test_a_night_lights_step_runs_streams_a_card_and_offers_no_map():
    rec, ev = run_one(lambda tool, g, s, e: {"metrics": FULL, "ee_image": None})
    card = [e for e in ev if e["type"] == "step_result"][0]["result"]
    assert card["status"] == "ok" and card["tool"] == "night_lights" and card["layer"] == {"available": False} and rec.layers == {} and "rose from 10.00" in card["headline"]
    assert ev[-1]["summary"]["counts"] == {"ok": 1}
    assert card["cannot_claim"] and card["area"]["name"] == "Jaipur"


def test_a_night_lights_result_is_cached_and_the_second_ask_needs_no_earth_engine():
    store, calls = Store(), []

    def compute(tool, g, s, e):
        calls.append(tool)
        return {"metrics": FULL, "ee_image": None}
    run_one(compute, store)
    _, ev = run_one(compute, store)
    assert calls == ["night_lights"] and [e for e in ev if e["type"] == "step_result"][0]["result"]["from_cache"] is True


def test_the_tools_endpoint_lists_night_lights_with_its_limits(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    j = TestClient(app).get("/api/v1/agent/tools").json()
    nl = [t for t in j["tools"] if t["id"] == "night_lights"][0]
    assert nl["has_map"] is False and nl["cannot_claim"] and nl["min_start"] == "2014-01-01"
