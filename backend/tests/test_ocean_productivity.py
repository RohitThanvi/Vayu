"""Ocean productivity (Spectra tool): the arithmetic, the wording and the Earth Engine glue.
Earth Engine is NOT reachable from the dev sandbox: `ee` is replaced by small stand-ins, so these tests exercise OUR logic (window planning, log-scale anomaly,
null handling, honesty flags, what is left out when there is no honest stretch) - not Earth Engine's behaviour. The dataset id, bands and pixel size were read from the
Earth Engine catalogue page; nothing here proves they work live.
pytest tests/test_ocean_productivity.py"""
import math
import statistics
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from app.services import gee_remote_sensing as g
from app.services import ocean_math as om
from app.services import report_generator as rg
from app.api import remote_sensing_endpoints as ep

START, END = "2025-03-01", "2025-03-30"
FIRST, LAST = "2002-07-03", "2025-11-30"


# ------------------------------------------------------------------------------------------------ pure math
def test_plan_windows_gives_every_year_the_same_length_ending_on_the_same_day():
    p = om.plan_windows(START, END, FIRST, LAST)
    assert p["days"] == 30 and p["effective_end"] == END and p["truncated"] is False
    assert p["current"] == ("2025-03-01", "2025-03-31")
    assert sorted(p["history"]) == list(range(2015, 2025))
    assert p["history"][2020] == ("2020-03-01", "2020-03-31")       # same calendar days, end exclusive
    assert all(w is not None for w in p["history"].values())


def test_plan_windows_a_year_the_product_cannot_cover_is_none_not_a_guess():
    p = om.plan_windows("2005-03-01", "2005-03-30", FIRST, LAST)      # product starts 2002-07-03: a March window exists from 2003 on
    assert p["history"][2004] == ("2004-03-01", "2004-03-31") and p["history"][2003] == ("2003-03-01", "2003-03-31")
    assert p["history"][2002] is None and p["history"][1995] is None   # a March 2002 window would start before the product does
    p2 = om.plan_windows("2003-03-01", "2003-03-30", FIRST, LAST)
    assert p2["history"][2002] is None and all(w is None for w in p2["history"].values())


def test_plan_windows_cuts_at_the_last_day_and_shortens_every_year_to_match():
    p = om.plan_windows("2025-11-01", "2025-12-15", FIRST, LAST)
    assert p["truncated"] is True and p["effective_end"] == LAST and p["days"] == 30
    assert p["current"] == ("2025-11-01", "2025-12-01")
    assert p["history"][2024] == ("2024-11-01", "2024-12-01")           # same shortened window in earlier years


def test_plan_windows_errors_say_what_is_wrong():
    with pytest.raises(ValueError, match="no data after 2025-11-30"):
        om.plan_windows("2026-01-01", "2026-02-01", FIRST, LAST)
    with pytest.raises(ValueError, match="at most 92"):
        om.plan_windows("2025-01-01", "2025-06-30", FIRST, LAST)
    with pytest.raises(ValueError, match="after end_date"):
        om.plan_windows("2025-03-10", "2025-03-01", FIRST, LAST)
    assert om.plan_windows(START, END, None, None)["history"][2020] is not None   # unknown product limits: no invented cut-offs


CHL_HIST = {2015: 0.20, 2016: 0.25, 2017: 0.30, 2018: 0.22, 2019: 0.28, 2020: 0.24, 2021: 0.26, 2022: 0.23, 2023: 0.27, 2024: 0.25}
SST_HIST = {2015: 27.8, 2016: 28.1, 2017: 28.3, 2018: 27.9, 2019: 28.2, 2020: 28.0, 2021: 28.4, 2022: 27.7, 2023: 28.1, 2024: 28.0}


def test_chl_anomaly_is_computed_on_a_log_scale_and_matches_an_independent_calculation():
    a = om.chl_anomaly(0.40, CHL_HIST)
    logs = [math.log10(v) for v in CHL_HIST.values()]
    mean, sd = sum(logs) / len(logs), statistics.stdev(logs)
    z = (math.log10(0.40) - mean) / sd
    assert a["z_score"] == round(z, 2) and a["scale"] == "log10" and a["years_used"] == 10
    assert a["normal_median_mg_m3"] == round(10 ** mean, 4)
    assert a["ratio_to_normal"] == round(0.40 / 10 ** mean, 3) and a["pct_vs_normal"] == round((0.40 / 10 ** mean - 1) * 100, 1)
    assert a["status"] == "well_above_normal"


def test_chl_anomaly_without_enough_years_or_values_is_missing_never_zero():
    two = {2023: 0.2, 2024: 0.25, 2022: None, 2021: None}
    a = om.chl_anomaly(0.3, two)
    assert a["status"] == "insufficient_data" and a["z_score"] is None and "ratio_to_normal" not in a and "normal_median_mg_m3" not in a
    assert a["years_used"] == 2 and a["years_missing"] == [2021, 2022] and "at least" in a["reason"]
    assert om.chl_anomaly(None, CHL_HIST)["status"] == "insufficient_data"
    assert om.chl_anomaly(0.0, CHL_HIST)["status"] == "insufficient_data"          # log of zero is no value, not minus infinity
    assert om.chl_anomaly(-1.0, CHL_HIST)["z_score"] is None
    bad = dict(CHL_HIST); bad[2020] = 0.0
    assert om.chl_anomaly(0.3, bad)["years_used"] == 9                              # a non-positive year is dropped, not averaged in


def test_sst_anomaly_is_a_plain_difference_in_degrees():
    a = om.sst_anomaly(28.9, SST_HIST)
    mean, sd = statistics.mean(SST_HIST.values()), statistics.stdev(SST_HIST.values())
    assert a["normal_c"] == round(mean, 2) and a["anomaly_c"] == round(28.9 - mean, 2) and a["z_score"] == round((28.9 - mean) / sd, 2) and a["status"] == "well_above_normal"
    assert om.sst_anomaly(28.9, {2024: 28.0})["status"] == "insufficient_data"


def test_coverage_assessment_levels():
    assert om.coverage_assessment(3, 10, 20)["level"] == "insufficient"
    assert "at least 4" in om.coverage_assessment(0, None, 5)["notes"][0]
    assert om.coverage_assessment(100, 2, 20)["level"] == "thin" and om.coverage_assessment(100, 2, 20)["notes"]
    assert om.coverage_assessment(100, 3, 20)["level"] == "ok"
    assert om.coverage_assessment(100, None, 20)["level"] == "ok"                   # unknown days per pixel does not downgrade the window


def test_caveats_state_the_limits_and_react_to_the_result():
    ok = {"status": "normal"}; bad = {"status": "insufficient_data", "reason": "only 1 prior year(s) with data"}
    c = om.build_caveats({"level": "ok"}, False, LAST, ok, ok)
    assert "NOT A FISH LOCATOR" in c[0] and any("INCOIS" in x and om.INCOIS_PFZ_URL in x for x in c)
    assert any("top layer" in x for x in c) and any("4.6 km" in x for x in c) and any("Cloud" in x for x in c) and any("no absolute front threshold" in x for x in c)
    assert not any("thin on clear-sky" in x for x in c) and not any("cut at" in x for x in c) and not any("anomaly not computed" in x for x in c)
    c2 = om.build_caveats({"level": "thin"}, True, LAST, bad, ok)
    assert any("thin on clear-sky" in x for x in c2) and any(f"cut at {LAST}" in x for x in c2) and any("Chlorophyll anomaly not computed: only 1 prior" in x for x in c2)


def test_iso_from_ms():
    assert om.iso_from_ms(1764460800000) == "2025-11-30" and om.iso_from_ms(None) is None


# ------------------------------------------------------------------------------------------------ the tool, with its three Earth Engine functions replaced
CUR = {"images": 28, "sampling": "aoi", "chl_median": 0.40, "chl_pixels": 120, "sst_median": 28.9, "sst_pixels": 118, "chl_p10": 0.2, "chl_p90": 0.9,
       "sst_p10": 28.2, "sst_p90": 29.4, "median_valid_days": 12}
LEG_CHL = {"title": "Chlorophyll-a", "unit": "mg/m\u00b3", "min": 0.2, "max": 0.9, "palette": ["#440154", "#fde725"], "note": "n"}
LEG_SST = {"title": "Sea-surface temperature", "unit": "\u00b0C", "min": 28.2, "max": 29.4, "palette": ["#313695", "#a50026"], "note": "n"}
LEG_CON = {"title": "Local SST contrast (3 x 3 pixels)", "unit": "\u00b0C", "min": 0, "max": 1.1, "palette": ["#0b0b2b", "#ffffff"], "note": "n"}
LAYERS = {"chl_layer": {"tile_url": "c"}, "sst_layer": {"tile_url": "s"}, "contrast_layer": {"tile_url": "k"}, "strongest_layer": {"tile_url": "t"},
          "chl_legend": LEG_CHL, "sst_legend": LEG_SST, "contrast_legend": LEG_CON, "contrast": {"p50": 0.4, "p90": 1.1}, "download_url": "u"}


@pytest.fixture
def tool(monkeypatch):
    def run(cur=None, chl=None, sst=None, coverage=(FIRST, LAST), layers=None, fail=None, start=START, end=END):
        calls = []
        chl = CHL_HIST if chl is None else chl
        sst = SST_HIST if sst is None else sst
        attempts = {}

        def stats(region, s, e, detail=False):
            calls.append((s, e, detail))
            if detail:
                return dict(CUR if cur is None else cur)
            y = int(s[:4]); attempts[y] = attempts.get(y, 0) + 1
            if fail and fail(y, attempts[y]):
                raise RuntimeError("Earth Engine timeout")
            if y not in chl:
                return {"images": 0, "sampling": None}
            return {"images": 20, "sampling": "aoi", "chl_median": chl[y], "chl_pixels": 90, "sst_median": sst.get(y), "sst_pixels": 90}

        monkeypatch.setattr(g, "_polygon_geometry", lambda aoi: "REGION")
        monkeypatch.setattr(g, "_region_area_km2", lambda r: 1234.5)
        monkeypatch.setattr(g, "_ocean_product_coverage", lambda: coverage)
        monkeypatch.setattr(g, "_ocean_window_stats", stats)
        monkeypatch.setattr(g, "_ocean_layers", lambda region, s, e, c: dict(LAYERS if layers is None else layers))
        r = g.compute_ocean_productivity({"type": "Polygon"}, start, end)
        return r, calls
    return run


def test_the_result_is_marked_indicative_and_points_to_the_official_advisory(tool):
    r, _ = tool()
    assert r["indicative_only"] is True and r["not_a_fish_locator"] is True
    assert r["official_advisory"]["url"] == "https://incois.gov.in/MarineFisheries/PfzAdvisory" and "not a substitute" in r["official_advisory"]["note"]
    assert "NOT A FISH LOCATOR" in r["caveats"][0] and "no fish presence or catch is estimated" in r["method"]
    assert om.OCEAN_COLLECTION in r["method"] and r["aoi_area_km2"] == 1234.5


def test_numbers_and_anomalies_flow_through_to_the_result(tool):
    r, calls = tool()
    assert r["window"] == {"start": START, "end_requested": END, "end_used": END, "days": 30, "truncated_at_product_end": False}
    c = r["chlorophyll"]
    assert c["median"] == 0.4 and c["unit"] == "mg/m^3" and c["p10"] == 0.2 and c["p90"] == 0.9 and c["valid_pixels"] == 120 and c["map_layer"] == {"tile_url": "c"}
    assert c["map_legend"] == LEG_CHL and r["sst"]["map_legend"] == LEG_SST and r["thermal_contrast"]["map_legend"] == LEG_CON
    assert c["anomaly"] == om.chl_anomaly(0.40, CHL_HIST) and r["sst"]["anomaly"] == om.sst_anomaly(28.9, SST_HIST)
    assert r["sst"]["median"] == 28.9 and r["sst"]["unit"] == "degrees C" and r["sst"]["valid_pixels"] == 118
    t = r["thermal_contrast"]
    assert t["p50"] == 0.4 and t["p90"] == 1.1 and t["map_layer"] == {"tile_url": "k"} and t["strongest_layer"] == {"tile_url": "t"} and "THIS AOI" in t["strongest_note"]
    assert r["coverage"]["level"] == "ok" and r["coverage"]["images_in_window"] == 28 and r["coverage"]["median_valid_days_per_pixel"] == 12 and r["coverage"]["product_last_day"] == LAST
    assert r["download_url"] == "u" and "chlor_a" in r["download_note"]
    detail = [c for c in calls if c[2]]
    assert detail == [("2025-03-01", "2025-03-31", True)]                    # the current window, with percentiles, exactly once
    assert sorted(int(c[0][:4]) for c in calls if not c[2]) == list(range(2015, 2025))


def test_a_window_past_the_end_of_the_product_is_cut_and_said_so(tool):
    r, calls = tool(start="2025-11-01", end="2025-12-15")
    assert r["window"]["end_used"] == LAST and r["window"]["truncated_at_product_end"] is True and r["window"]["days"] == 30
    assert any("cut at 2025-11-30" in c for c in r["caveats"])
    assert any(c[0] == "2024-11-01" and c[1] == "2024-12-01" for c in calls if not c[2])


def test_missing_earlier_years_are_reported_and_a_thin_baseline_gives_no_score(tool):
    thin = {2023: 0.2, 2024: 0.25}                                         # the other eight windows have no images
    r, _ = tool(chl=thin, sst={2023: 28.0, 2024: 28.1})
    a = r["chlorophyll"]["anomaly"]
    assert a["status"] == "insufficient_data" and a["z_score"] is None and "ratio_to_normal" not in a and a["years_used"] == 2 and len(a["years_missing"]) == 8
    assert any("Chlorophyll anomaly not computed" in c for c in r["caveats"]) and any("Sea-surface temperature anomaly not computed" in c for c in r["caveats"])


def test_a_missing_sst_value_is_none_not_zero(tool):
    r, _ = tool(cur={**CUR, "sst_median": None, "sst_pixels": 0, "sst_p10": None, "sst_p90": None})
    assert r["sst"]["median"] is None and r["sst"]["p10"] is None and r["sst"]["anomaly"]["status"] == "insufficient_data" and r["sst"]["valid_pixels"] == 0


def test_no_images_or_too_few_valid_pixels_is_an_error_with_advice_not_an_empty_result(tool):
    with pytest.raises(ValueError, match="no images for 2025-03-01 to 2025-03-30"):
        tool(cur={"images": 0, "sampling": None})
    with pytest.raises(ValueError, match="Only 2 valid ocean pixel.*larger sea area.*off the coast"):
        tool(cur={**CUR, "chl_pixels": 2})
    with pytest.raises(ValueError, match="no data after"):
        tool(start="2026-02-01", end="2026-02-20")


def test_a_thin_clear_sky_window_is_flagged_but_still_answered(tool):
    r, _ = tool(cur={**CUR, "median_valid_days": 1})
    assert r["coverage"]["level"] == "thin" and r["coverage"]["notes"] and any("thin on clear-sky" in c for c in r["caveats"])


def test_a_window_that_fails_once_is_retried_but_a_window_that_keeps_failing_raises(tool):
    r, calls = tool(fail=lambda y, n: y == 2019 and n == 1)
    assert r["chlorophyll"]["anomaly"]["years_used"] == 10 and sum(1 for c in calls if c[0].startswith("2019")) == 2
    with pytest.raises(RuntimeError, match="timeout"):
        tool(fail=lambda y, n: y == 2019)                                  # never silently dropped: a partial result must not be cached as complete


def test_layers_the_helper_could_not_draw_are_passed_through_as_none(tool):
    r, _ = tool(layers={**LAYERS, "chl_layer": None, "chl_legend": None, "strongest_layer": None, "contrast": {"p50": None, "p90": None}, "contrast_layer": None, "contrast_legend": None})
    assert r["chlorophyll"]["map_layer"] is None and r["thermal_contrast"]["strongest_layer"] is None and r["thermal_contrast"]["p90"] is None
    assert r["chlorophyll"]["map_legend"] is None and r["thermal_contrast"]["map_legend"] is None and r["sst"]["map_legend"] == LEG_SST      # no layer, no legend


# ------------------------------------------------------------------------------------------------ the three Earth Engine functions, against stand-ins
class Res:
    def __init__(self, v): self.v = v
    def getInfo(self): return self.v


class Reducer:
    def __getattr__(self, name): return lambda *a, **k: self
    def combine(self, *a, **k): return self


class Node:
    """Image/collection stand-in: chained methods return self (calls are recorded); size() and reduceRegion() answer from the script."""
    def __init__(self, log, script): self.log, self.script = log, script
    def size(self): return Res(self.script["images"])
    def count(self): return Node(self.log, {**self.script, "stats": self.script["days_stats"]})
    def reduceRegion(self, **kw):
        self.log.append(("reduceRegion", kw["geometry"] if not hasattr(kw["geometry"], "centroid") else "poly"))
        return Res(self.script["stats"])
    def focalMax(self, *a): self.log.append(("focalMax", a)); return self
    def focalMin(self, *a): self.log.append(("focalMin", a)); return self
    def __getattr__(self, name): return lambda *a, **k: self


class Poly:
    def centroid(self, maxError=None): return "POINT"


def fake_ee(log, script):
    node = Node(log, script)
    return SimpleNamespace(ImageCollection=lambda name: (log.append(("collection", name)) or node), Reducer=Reducer(), Image=lambda v: node)


FULL = {"chlor_a_median": 0.4, "chlor_a_count": 120, "sst_median": 28.9, "sst_count": 118, "chlor_a_p10": 0.2, "chlor_a_p90": 0.9, "sst_p10": 28.2, "sst_p90": 29.4}


def test_window_stats_reads_the_catalogue_collection_and_returns_missing_as_none(monkeypatch):
    log = []
    monkeypatch.setattr(g, "ee", fake_ee(log, {"images": 7, "stats": {**FULL, "sst_median": None, "sst_count": None}, "days_stats": {"chlor_a": 9}}))
    s = g._ocean_window_stats(Poly(), "2025-03-01", "2025-03-31", detail=True)
    assert ("collection", "NASA/OCEANDATA/MODIS-Aqua/L3SMI") in log
    assert s["images"] == 7 and s["chl_median"] == 0.4 and s["chl_pixels"] == 120 and s["sst_median"] is None and s["sst_pixels"] == 0
    assert s["chl_p10"] == 0.2 and s["chl_p90"] == 0.9 and s["median_valid_days"] == 9
    plain = g._ocean_window_stats(Poly(), "2024-03-01", "2024-03-31")
    assert "chl_p10" not in plain and "median_valid_days" not in plain and plain["chl_median"] == 0.4
    log2 = []
    monkeypatch.setattr(g, "ee", fake_ee(log2, {"images": 7, "stats": {**FULL, "chlor_a_median": None, "chlor_a_count": None}, "days_stats": {}}))
    none = g._ocean_window_stats(Poly(), "2025-03-01", "2025-03-31")
    assert none["chl_median"] is None and none["chl_pixels"] == 0           # a missing count is no pixels, never one


def test_window_stats_with_no_images_does_no_reduction(monkeypatch):
    log = []
    monkeypatch.setattr(g, "ee", fake_ee(log, {"images": 0, "stats": FULL, "days_stats": {}}))
    assert g._ocean_window_stats(Poly(), "2025-03-01", "2025-03-31", detail=True) == {"images": 0, "sampling": None}
    assert not any(c[0] == "reduceRegion" for c in log)


def test_window_stats_for_an_area_smaller_than_a_pixel_uses_the_centre_pixel(monkeypatch):
    log = []
    calls = {"n": 0}

    class Flip(Node):
        def reduceRegion(self, **kw):
            calls["n"] += 1
            return Res({k: None for k in FULL} if calls["n"] == 1 else FULL)
    node = Flip(log, {"images": 3, "stats": FULL, "days_stats": {"chlor_a": 4}})
    monkeypatch.setattr(g, "ee", SimpleNamespace(ImageCollection=lambda n: node, Reducer=Reducer()))
    s = g._ocean_window_stats(Poly(), "2025-03-01", "2025-03-31")
    assert s["sampling"] == "pixel_at_centroid" and s["chl_median"] == 0.4


def test_layers_use_a_metres_kernel_of_one_pixel_and_leave_out_what_has_no_honest_stretch(monkeypatch):
    log = []
    monkeypatch.setattr(g, "ee", fake_ee(log, {"images": 7, "stats": {"sst_contrast_p50": 0.4, "sst_contrast_p90": 1.1}, "days_stats": {}}))
    tiles = []
    monkeypatch.setattr(g, "_tile_layer", lambda img, vis: tiles.append(vis) or {"tile_url": "x", "vis_params": vis})
    monkeypatch.setattr(g, "_download_url", lambda *a, **k: "dl")
    out = g._ocean_layers(Poly(), "2025-03-01", "2025-03-31", {"chl_p10": 0.2, "chl_p90": 0.9, "sst_p10": 28.2, "sst_p90": 29.4})
    assert ("focalMax", (4616, "square", "meters")) in log and ("focalMin", (4616, "square", "meters")) in log      # 3 x 3 pixels, in metres
    assert out["contrast"] == {"p50": 0.4, "p90": 1.1} and out["download_url"] == "dl"
    assert [t["min"] for t in tiles] == [0.2, 28.2, 0, 0] and [t["max"] for t in tiles] == [0.9, 29.4, 1.1, 1]
    assert all(out[k] for k in ("chl_layer", "sst_layer", "contrast_layer", "strongest_layer"))
    # the colour bar drawn on the map is built from the very numbers the tiles use, so it cannot disagree with the colours
    for key, tile in (("chl_legend", tiles[0]), ("sst_legend", tiles[1]), ("contrast_legend", tiles[2])):
        assert out[key]["min"] == tile["min"] and out[key]["max"] == tile["max"] and out[key]["palette"] == tile["palette"], key
    assert out["chl_legend"]["title"] == "Chlorophyll-a" and out["chl_legend"]["unit"] == "mg/m\u00b3" and "10th and 90th percentile" in out["chl_legend"]["note"] and "Display only" in out["chl_legend"]["note"]
    assert out["sst_legend"]["title"] == "Sea-surface temperature" and out["contrast_legend"]["title"] == "Local SST contrast (3 x 3 pixels)"
    assert out["sst_legend"]["unit"] == "\u00b0C" and out["contrast_legend"]["min"] == 0 and "0 to the area's 90th percentile" in out["contrast_legend"]["note"]
    tiles.clear()
    out2 = g._ocean_layers(Poly(), "2025-03-01", "2025-03-31", {"chl_p10": None, "chl_p90": 0.9, "sst_p10": 28.0, "sst_p90": 28.0})
    assert out2["chl_layer"] is None and out2["sst_layer"] is None                  # no stretch, or a flat one: no layer rather than an invented range
    assert out2["chl_legend"] is None and out2["sst_legend"] is None                # ...and no legend for a layer that is not drawn


def test_layers_without_contrast_statistics_draw_no_contrast_overlays(monkeypatch):
    log = []
    monkeypatch.setattr(g, "ee", fake_ee(log, {"images": 7, "stats": {"sst_contrast_p50": None, "sst_contrast_p90": None}, "days_stats": {}}))
    monkeypatch.setattr(g, "_tile_layer", lambda img, vis: {"tile_url": "x"})
    monkeypatch.setattr(g, "_download_url", lambda *a, **k: None)
    out = g._ocean_layers(Poly(), "2025-03-01", "2025-03-31", {"chl_p10": 0.2, "chl_p90": 0.9, "sst_p10": 28.2, "sst_p90": 29.4})
    assert out["contrast_layer"] is None and out["strongest_layer"] is None and out["contrast"] == {"p50": None, "p90": None} and out["download_url"] is None
    assert out["contrast_legend"] is None and out["chl_legend"] is not None
    out0 = g._ocean_layers(Poly(), "2025-03-01", "2025-03-31", {})
    assert out0["chl_layer"] is None and out0["sst_layer"] is None


def test_product_coverage_is_discovered_from_the_collection_not_assumed(monkeypatch):
    class Col:
        def aggregate_min(self, p): assert p == "system:time_start"; return Res(1025654405000)
        def aggregate_max(self, p): assert p == "system:time_start"; return Res(1764460800000)
    monkeypatch.setattr(g, "ee", SimpleNamespace(ImageCollection=lambda name: Col()))
    assert g._ocean_product_coverage() == ("2002-07-03", "2025-11-30")


# ------------------------------------------------------------------------------------------------ endpoint and report
def test_the_tool_is_registered_and_dispatched_with_its_date_requirement(monkeypatch):
    t = ep.TOOLS["ocean_productivity"]
    assert t["needs_dates"] is True and "Not a fish locator" in t["description"] and "INCOIS" in t["description"]
    called = {}
    monkeypatch.setattr(ep.rs, "compute_ocean_productivity", lambda aoi, s, e: called.update(a=(aoi, s, e)) or {"ok": 1})
    assert ep._dispatch_tool(ep.RemoteSensingRequest(tool="ocean_productivity", aoi_geojson={"type": "Polygon"}, start_date=START, end_date=END)) == {"ok": 1} and called["a"][1:] == (START, END)
    with pytest.raises(ValueError, match="requires start_date and end_date"):
        ep._dispatch_tool(ep.RemoteSensingRequest(tool="ocean_productivity", aoi_geojson={"type": "Polygon"}))


def test_the_pdf_rows_carry_the_limits_and_the_advisory_link(tool):
    r, _ = tool()
    rows = rg._rs_metric_rows("ocean_productivity", r)
    labels = [x[0] for x in rows]
    assert rows[0][0] == "Important" and "NOT a fish locator" in rows[0][1] and om.INCOIS_PFZ_URL in rows[1][1]
    assert "Chlorophyll-a \u2014 AOI median" in labels and "Sea-surface temperature \u2014 vs same season" in labels and "Clear-sky coverage" in labels
    assert sum(1 for x in labels if x.startswith("Caveat ")) == len(r["caveats"])
    assert rg.RS_TOOL_LABELS["ocean_productivity"] == "Ocean Productivity (indicative)"
    r["chlorophyll"]["anomaly"] = om.chl_anomaly(0.4, {2024: 0.2})
    assert any("not computed" in x[1] for x in rg._rs_metric_rows("ocean_productivity", r) if x[0] == "Chlorophyll-a \u2014 vs same season")
