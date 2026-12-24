"""Mineral alteration indicators. The rules and wording (alteration_math) are tested directly. The Earth Engine function is run against a RECORDING FAKE of `ee`
that logs the chain of operations: it proves our wiring (which bands, which masks, which units, what is never turned into 0), NOT what Earth Engine returns. MOCK-TESTED ONLY."""
import re
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from app.services import alteration_math as M

CAUSE_OR_CLAIM = re.compile(r"\b(because|due to|caused by|contains? (gold|copper|ore|metal)|deposit (found|detected)|ore (found|detected)|metal (found|detected))\b", re.I)


def stats(valid=16.0, std=0.1, flagged=None, **over):
    ind = {k: {"mean": 1.0, "std": std, "p10": 0.9, "p50": 1.0, "p90": 1.1} for k in M.INDICATORS}
    s = {"valid_area_km2": valid, "indicators": ind, "anomaly_area_km2": flagged if flagged is not None else {"iron_oxide": 0.9, "clay": 1.2, "ferrous": 0.7, "co_anomaly": 0.4}}
    s.update(over)
    return s


# ------------------------------------------------------------------------------------------------ the rules
def test_a_normal_result_reports_each_flag_the_shares_and_the_combined_area():
    r = M.build_result(stats(), aoi_area_km2=100, scene_count=12)
    assert r["indicative_only"] is True and r["scale_m"] == 20 and r["valid_area_km2"] == 16.0 and r["valid_fraction_of_aoi"] == 0.16
    assert r["indicators"]["iron_oxide"]["anomalous_area_km2"] == 0.9 and r["indicators"]["iron_oxide"]["anomalous_share_of_valid"] == pytest.approx(0.9 / 16, abs=1e-4)
    assert r["co_anomaly"]["area_km2"] == 0.4 and r["co_anomaly"]["share_of_valid"] == pytest.approx(0.025)
    assert r["headline"].startswith("0.40 km2 (2.5% of the bare ground analysed)") and "indicator only" in r["headline"] and "not evidence of any metal" in r["headline"]
    assert r["anomaly_sigma"] == 2.0 and "ESTIMATE" in r["anomaly_sigma_note"]


def test_the_formulas_are_the_documented_ones_and_ferrous_is_experimental():
    assert M.INDICATORS["iron_oxide"]["bands"] == ("B4", "B2") and M.INDICATORS["clay"]["bands"] == ("B11", "B12") and M.INDICATORS["ferrous"]["bands"] == ("B8A", "B11")
    assert M.PRIMARY == ("iron_oxide", "clay") and M.INDICATORS["ferrous"]["role"] == "experimental" and "sources disagree" in M.INDICATORS["ferrous"]["interpretation"]


def test_no_usable_ground_is_an_error_that_says_why_not_an_empty_result():
    for v in (0, 0.0, None):
        with pytest.raises(ValueError, match=r"No usable bare-ground pixels.*vegetation \(NDVI above 0.3\).*water, built-up land or snow"):
            M.build_result(stats(valid=v))


def test_a_number_that_could_not_be_computed_stays_unknown_never_zero():
    s = stats(); s["indicators"]["clay"] = {"mean": None, "std": None, "p10": None, "p50": None, "p90": None}; s["anomaly_area_km2"]["clay"] = None
    r = M.build_result(s, aoi_area_km2=100)
    c = r["indicators"]["clay"]
    assert c["mean"] is None and c["std"] is None and c["p90"] is None and c["anomalous_area_km2"] is None and c["anomalous_share_of_valid"] is None and c["anomaly_defined"] is False
    assert r["co_anomaly"]["area_km2"] is None and r["co_anomaly"]["share_of_valid"] is None and "could not be computed" in r["headline"]
    assert any("Clay / hydroxyl ratio shows no variation" in x for x in r["caveats"]) and r["indicators"]["iron_oxide"]["anomalous_area_km2"] == 0.9


def test_a_ratio_with_no_spread_has_no_anomaly_so_the_combined_flag_is_not_reported():
    r = M.build_result(stats(std=0.0), aoi_area_km2=100)
    assert all(r["indicators"][k]["anomalous_area_km2"] is None and r["indicators"][k]["anomaly_defined"] is False for k in M.INDICATORS) and r["co_anomaly"]["area_km2"] is None


def test_zero_flagged_area_is_a_real_zero_with_its_own_wording():
    r = M.build_result(stats(flagged={"iron_oxide": 0.0, "clay": 0.0, "ferrous": 0.0, "co_anomaly": 0.0}), aoi_area_km2=100)
    assert r["co_anomaly"]["area_km2"] == 0.0 and r["headline"] == "No pixels were flagged in both iron oxide and clay relative to the rest of this area's bare ground."


def test_the_experimental_ratio_cannot_switch_off_the_combined_flag():
    s = stats(); s["indicators"]["ferrous"]["std"] = 0.0
    r = M.build_result(s, aoi_area_km2=100)
    assert r["indicators"]["ferrous"]["anomaly_defined"] is False and r["indicators"]["ferrous"]["anomalous_area_km2"] is None and r["co_anomaly"]["area_km2"] == 0.4


def test_little_ground_few_pixels_and_few_scenes_each_add_their_own_warning_first():
    low = M.build_result(stats(valid=4.0), aoi_area_km2=100, scene_count=12)                 # 4% of the AOI
    assert low["caveats"][0].startswith("Only 4.0% of this AOI is bare enough to analyse")
    few = M.build_result(stats(valid=0.02), aoi_area_km2=None, scene_count=12)               # 0.02 km2 = 50 pixels of 20 m
    assert few["caveats"][0] == "Only 50 valid pixels were analysed, too few for stable statistics." and few["valid_fraction_of_aoi"] is None
    sc = M.build_result(stats(), aoi_area_km2=100, scene_count=2)
    assert sc["caveats"][-1].startswith("Only 2 cloud-free scene(s)")
    assert not any(c.startswith("Only") for c in M.build_result(stats(), aoi_area_km2=100, scene_count=12)["caveats"])


def test_the_valid_fraction_never_exceeds_one_even_if_the_summary_scale_differs():
    assert M.build_result(stats(valid=120.0), aoi_area_km2=100)["valid_fraction_of_aoi"] == 1.0


def test_every_result_carries_the_limits_and_nothing_claims_a_cause_or_a_find():
    r = M.build_result(stats(), aoi_area_km2=100, scene_count=12)
    text = " ".join([r["headline"]] + r["caveats"] + [d["interpretation"] for d in r["indicators"].values()])
    assert not CAUSE_OR_CLAIM.search(text), CAUSE_OR_CLAIM.search(text)
    first = r["caveats"][0] if not r["caveats"][0].startswith("Only") else r["caveats"][1]
    assert first.startswith("INDICATOR ONLY") and "does not detect metals or ore" in first
    joined = " ".join(r["caveats"])
    for must in ("red soils, laterite", "No flag does not mean nothing is there", "mine tailings", "relative to this AOI only", "2-sigma threshold is an ESTIMATE", "Nothing here is checked against deposits"):
        assert must in joined, must
    assert r["co_anomaly"]["definition"].startswith("iron oxide and clay ratios both more than 2 standard deviations")


# ------------------------------------------------------------------------------------------------ the Earth Engine function, against a recording fake
class Img:
    def __init__(self, desc, log):
        self.desc, self.log = desc, log

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def call(*a, **k):
            return Img(f"{self.desc}.{name}({', '.join(map(_s, a))})", self.log)
        return call

    def reduceRegion(self, **kw):
        self.log.append(("reduceRegion", self.desc, kw))
        return SimpleNamespace(getInfo=lambda: self.log.responder(self.desc, kw))


def _s(x):
    return x.desc if isinstance(x, Img) else (f"[{', '.join(map(_s, x))}]" if isinstance(x, (list, tuple)) else str(x))


class Log(list):
    responder = None


def fake_ee(log):
    class Reducer:
        def __init__(self, tag): self.tag = tag
        def combine(self, other, **k): return Reducer(self.tag + "+" + other.tag)
    def reducer(tag): return lambda *a: Reducer(tag if not a else f"{tag}{list(a[0])}")
    ns = SimpleNamespace()
    ns.Reducer = SimpleNamespace(mean=reducer("mean"), stdDev=reducer("std"), percentile=reducer("pct"), sum=reducer("sum"))
    class _Image:
        def __call__(self, *a): return Img("Image", log)
        @staticmethod
        def pixelArea(): return Img("pixelArea", log)
        @staticmethod
        def cat(imgs): return Img(f"cat({', '.join(map(_s, imgs))})", log)
    ns.Image = _Image()
    class _Coll:
        def __init__(self, name): self.name = name
        def first(self): return Img(f"first({self.name})", log)
    ns.ImageCollection = _Coll
    return ns


GOOD = {"IRON_OXIDE_mean": 1.2, "IRON_OXIDE_stdDev": 0.1, "IRON_OXIDE_p10": 1.1, "IRON_OXIDE_p50": 1.2, "IRON_OXIDE_p90": 1.3,
        "CLAY_mean": 1.5, "CLAY_stdDev": 0.2, "CLAY_p10": 1.2, "CLAY_p50": 1.5, "CLAY_p90": 1.8,
        "FERROUS_mean": 1.0, "FERROUS_stdDev": 0.1, "FERROUS_p10": 0.9, "FERROUS_p50": 1.0, "FERROUS_p90": 1.1}


def run_fn(monkeypatch, responder=None):
    from app.services import gee_remote_sensing as rs
    log = Log(); log.responder = responder or default_responder
    comp = Img("composite", log)
    monkeypatch.setattr(rs, "ee", fake_ee(log))
    monkeypatch.setattr(rs, "_validate_date_range", lambda a, b: None)
    monkeypatch.setattr(rs, "_polygon_geometry", lambda aoi: "REGION")
    monkeypatch.setattr(rs, "_s2_composite", lambda region, s, e: (comp, 9))
    monkeypatch.setattr(rs, "_region_area_km2", lambda region: 100.0)
    monkeypatch.setattr(rs, "_scene_provenance", lambda *a, **k: [{"id": "s1"}])
    monkeypatch.setattr(rs, "_tile_layer", lambda image, vis: {"tile_url": "T", "image": image.desc, "vis": vis})
    monkeypatch.setattr(rs, "_download_url", lambda image, region, scale: f"URL:{scale}:{image.desc}")
    return rs, log


def default_responder(desc, kw):
    if "pct" in str(kw["reducer"].tag):
        return dict(GOOD)
    if desc.startswith("cat("):
        return {"iron_oxide": 0.9e6, "clay": 1.2e6, "ferrous": 0.7e6, "co_anomaly": 0.4e6}     # flagged areas, m2
    return {"area": 16e6}                                                          # valid ground: 16 km2


def test_the_function_uses_the_documented_bands_masks_and_units(monkeypatch):
    rs, log = run_fn(monkeypatch)
    r = rs.compute_alteration_indicators({"type": "Polygon"}, "2025-01-01", "2025-12-31")
    stat_call = next(c for c in log if c[0] == "reduceRegion" and "pct" in c[2]["reducer"].tag)
    stack = stat_call[1]
    assert "select(B4).divide(composite.select(B2))" in stack and "select(B11).divide(composite.select(B12))" in stack and "select(B8A).divide(composite.select(B11))" in stack
    for num, den in (("B4", "B2"), ("B11", "B12"), ("B8A", "B11")):
        assert f"select({num}).divide(composite.select({den})).updateMask(composite.select({den}).gt(0))" in stack, f"{num}/{den}: a zero denominator is masked, not turned into a value"
    for cls in M.EXCLUDED_WORLDCOVER:
        assert f"neq({cls})" in stack, f"WorldCover class {cls} is masked out"
    assert "first(ESA/WorldCover/v200).select(Map)" in stack and f"lt({M.NDVI_MASK_MAX})" in stack and "normalizedDifference([B8, B4])" in stack
    assert stat_call[2]["scale"] == 20 and stat_call[2]["geometry"] == "REGION"
    assert r["valid_area_km2"] == 16.0 and r["co_anomaly"]["area_km2"] == 0.4 and r["indicators"]["clay"]["anomalous_area_km2"] == 1.2 and r["scene_count"] == 9 and r["aoi_area_km2"] == 100.0 and r["valid_fraction_of_aoi"] == 0.16


def test_the_flags_use_each_aoi_s_own_mean_and_spread_at_two_sigma_and_the_combined_flag_needs_both(monkeypatch):
    rs, log = run_fn(monkeypatch)
    rs.compute_alteration_indicators({"type": "Polygon"}, "2025-01-01", "2025-12-31")
    cat = next(c for c in log if c[0] == "reduceRegion" and c[1].startswith("cat("))[1]
    assert ".subtract(1.2).divide(0.1).gt(2.0)" in cat, "iron oxide: AOI mean 1.2, sigma 0.1, threshold 2"
    assert ".subtract(1.5).divide(0.2).gt(2.0)" in cat, "clay: AOI mean 1.5, sigma 0.2, threshold 2"
    assert re.search(r"subtract\(1\.2\)\.divide\(0\.1\)\.gt\(2\.0\)\.And\(.*subtract\(1\.5\)\.divide\(0\.2\)\.gt\(2\.0\)\)", cat), "the combined flag is the iron-oxide flag AND the clay flag"
    assert ".Or(" not in cat
    assert [c for c in log if c[0] == "reduceRegion" and c[1].startswith("pixelArea")], "areas come from pixelArea, not pixel counts"


def test_layers_and_download_keep_no_data_as_no_data(monkeypatch):
    rs, log = run_fn(monkeypatch)
    r = rs.compute_alteration_indicators({"type": "Polygon"}, "2025-01-01", "2025-12-31")
    assert "unmask" not in r["download_url"] and r["download_url"].startswith("URL:20:") and "CO_ANOMALY" in r["download_url"] and "no-data (never 0)" in r["download_note"]
    assert r["indicators"]["iron_oxide"]["map_layer"]["vis"]["min"] == 1.1 and r["indicators"]["iron_oxide"]["map_layer"]["vis"]["max"] == 1.3 and "display only" in r["indicators"]["clay"]["display_stretch"]
    assert r["co_anomaly"]["map_layer"]["image"].endswith(".selfMask()") and r["scene_provenance"] == [{"id": "s1"}]
    assert "Indicator only; no metal or ore is detected" in r["method"] and "not calibrated against known deposits" in r["method"]


def test_no_ground_in_the_window_raises_instead_of_returning_zeros(monkeypatch):
    def resp(desc, kw):
        return {} if "pct" in kw["reducer"].tag else {"area": None}
    rs, _ = run_fn(monkeypatch, resp)
    with pytest.raises(ValueError, match="No usable bare-ground pixels"):
        rs.compute_alteration_indicators({"type": "Polygon"}, "2025-01-01", "2025-12-31")


def test_a_ratio_with_no_spread_is_never_turned_into_a_flag_image(monkeypatch):
    def resp(desc, kw):
        if "pct" in kw["reducer"].tag:
            d = dict(GOOD); d["CLAY_stdDev"] = 0.0
            return d
        return {"area": 16e6} if not desc.startswith("cat(") else {"iron_oxide": 1e6, "ferrous": 1e6}
    rs, log = run_fn(monkeypatch, resp)
    r = rs.compute_alteration_indicators({"type": "Polygon"}, "2025-01-01", "2025-12-31")
    cat = next(c for c in log if c[0] == "reduceRegion" and c[1].startswith("cat("))[1]
    assert "subtract(1.5)" not in cat, "no flag image is built from a zero spread"
    assert r["co_anomaly"]["area_km2"] is None and r["co_anomaly"]["map_layer"] is None and "CO_ANOMALY" not in r["download_url"]


# ------------------------------------------------------------------------------------------------ endpoint and report
def test_the_endpoint_lists_the_tool_with_its_limit_and_requires_dates(monkeypatch):
    from app.api import remote_sensing_endpoints as ep
    t = ep.TOOLS["alteration_indicators"]
    assert t["needs_dates"] is True and t["description"].startswith("INDICATOR ONLY") and "Does not detect metals or ore" in t["description"]
    called = {}
    monkeypatch.setattr(ep.rs, "compute_alteration_indicators", lambda aoi, s, e: called.update(a=(s, e)) or {"ok": 1})
    req = lambda **k: SimpleNamespace(tool="alteration_indicators", aoi_geojson={"type": "Polygon"}, start_date=k.get("s"), end_date=k.get("e"))
    with pytest.raises(ValueError, match="requires start_date and end_date"):
        ep._dispatch_tool(req())
    assert ep._dispatch_tool(req(s="2025-01-01", e="2025-12-31")) == {"ok": 1} and called["a"] == ("2025-01-01", "2025-12-31")


def test_the_pdf_rows_lead_with_the_limit_and_say_not_computed_instead_of_zero():
    from app.services import report_generator as rg
    r = M.build_result(stats(), aoi_area_km2=100, scene_count=12)
    rows = rg._rs_metric_rows("alteration_indicators", r)
    assert rows[0][0] == "Important" and "NOT a detection of metals or ore" in rows[0][1]
    assert ("Flagged in both iron oxide and clay", "0.40", "km\u00b2") in rows and any(x[0] == "Share of AOI analysed" and x[1] == "16.0" for x in rows)
    s = stats(); s["indicators"]["clay"]["std"] = 0.0
    rows2 = rg._rs_metric_rows("alteration_indicators", M.build_result(s, aoi_area_km2=100))
    assert ("Flagged in both iron oxide and clay", "not computed", "km\u00b2") in rows2
    assert rg.RS_TOOL_LABELS["alteration_indicators"] == "Mineral Alteration Indicators" and any(g[0] == "Alteration indicators" and "do not detect metals or ore" in g[1] for g in rg.RS_GLOSSARY)
