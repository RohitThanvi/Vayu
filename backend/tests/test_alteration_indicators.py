"""Mineral indicators. The rules and wording (alteration_math) are tested directly. The Earth Engine functions run against a RECORDING FAKE of `ee` that logs the chain of
operations: it proves our wiring (which bands, which source dataset, which masks, which exponents, what is never turned into 0), NOT what Earth Engine returns. MOCK-TESTED ONLY."""
import asyncio
import io
import re
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from app.services import alteration_math as M

CLAIM = re.compile(r"\b(because|due to|caused by|contains? (gold|copper|ore|metal|chromite|nickel)|deposit (found|detected)|ore (found|detected)|metal (found|detected)|there is (gold|copper|chromite|nickel))\b", re.I)
ALL = list(M.INDICATORS)
LENS_IDS = list(M.LENSES)


def mk_stats(ground=16.0, std=0.1, flagged=None, lens_flag=0.2, lens_valid=16.0, valid=16.0, drop=(), nostd=()):
    ind = {k: {"mean": 1.0, "std": (0.0 if k in nostd else std), "p10": 0.9, "p50": 1.0, "p90": 1.1, "valid_area_km2": (None if k in drop else valid)} for k in ALL}
    fl = flagged if flagged is not None else {k: 0.5 for k in ALL}
    return {"ground_area_km2": ground, "indicators": ind, "anomaly_area_km2": fl, "lenses": {l: {"valid_area_km2": lens_valid, "flag_area_km2": lens_flag} for l in LENS_IDS}}


# ------------------------------------------------------------------------------------------------ the registry
def test_every_formula_is_the_documented_one_and_the_thermal_ones_are_scale_free():
    f = {k: d["formula"] for k, d in M.INDICATORS.items()}
    assert f == {"iron_oxide": "B4 / B2", "clay": "B11 / B12", "ferrous": "B8A / B11", "quartz": "E11\u00b2 / (E10 \u00d7 E12)", "carbonate": "E13 / E14", "mafic": "E12 \u00d7 E14\u00b3 / E13\u2074"}
    assert M.INDICATORS["quartz"]["num"] == {"emissivity_band11": 2} and M.INDICATORS["quartz"]["den"] == {"emissivity_band10": 1, "emissivity_band12": 1}
    assert M.INDICATORS["mafic"]["num"] == {"emissivity_band12": 1, "emissivity_band14": 3} and M.INDICATORS["mafic"]["den"] == {"emissivity_band13": 4}
    for k, d in M.INDICATORS.items():
        assert sum(d["num"].values()) == sum(d["den"].values()), f"{k}: GED values are stored as integers x 0.001, so the ratio must not depend on that scale"
    assert {d["source"] for k, d in M.INDICATORS.items() if k in ("quartz", "carbonate", "mafic")} == {M.GED} and {d["source"] for k, d in M.INDICATORS.items() if k in ("iron_oxide", "clay", "ferrous")} == {M.S2}
    assert M.SOURCES[M.GED]["resolution_m"] == 100 and "2000-2008" in M.SOURCES[M.GED]["temporal"] and "does not depend on the date window" in M.SOURCES[M.GED]["temporal"]


def test_the_views_name_their_indicators_commodities_basis_and_false_alarms_and_the_experimental_ratio_is_in_none():
    assert LENS_IDS == ["alteration_system", "iron_rich", "silica_rich", "mafic_ultramafic", "carbonate_rock"]
    for lid, l in M.LENSES.items():
        assert l["requires"] and all(k in M.PRIMARY for k in l["requires"]), lid
        assert len(l["label"]) > 8, lid
        for field in ("commodities", "basis", "false_alarms"):
            assert len(l[field]) > 20, (lid, field)
    assert M.LENSES["alteration_system"]["requires"] == ("iron_oxide", "clay") and "ferrous" not in {k for l in M.LENSES.values() for k in l["requires"]}
    c = {lid: l["commodities"] for lid, l in M.LENSES.items()}
    assert "Copper, gold, silver" in c["alteration_system"] and "Chromite, nickel, platinum-group" in c["mafic_ultramafic"] and "lead-zinc" in c["carbonate_rock"] and "Iron ore" in c["iron_rich"] and "Quartz veins" in c["silica_rich"]


def test_no_text_in_the_registry_claims_a_find_a_cause_or_that_the_associations_were_tested():
    texts = [d["interpretation"] for d in M.INDICATORS.values()] + [x for l in M.LENSES.values() for x in (l["commodities"], l["basis"], l["false_alarms"])] + M.BASE_CAVEATS
    for t in texts:
        assert not CLAIM.search(t), t
    joined = " ".join(M.BASE_CAVEATS)
    for must in ("INDICATORS ONLY", "general geological associations", "have not been tested by Vayu", "red soils, laterite", "No flag does not mean nothing is there", "fixed 2000-2008 average at 100 m",
                 "relative to this AOI only", "2-sigma threshold is an ESTIMATE", "lithium, rare earths, uranium, coal, diamonds", "Nothing here is checked against deposits"):
        assert must in joined, must


# ------------------------------------------------------------------------------------------------ the rules
def test_a_normal_result_reports_each_layer_each_view_and_a_headline_that_stays_modest():
    r = M.build_result(mk_stats(), aoi_area_km2=100, scene_count=12)
    assert r["indicative_only"] is True and r["ground_area_km2"] == 16.0 and r["ground_fraction_of_aoi"] == 0.16 and r["scale_m"] == 20 and list(r["indicators"]) == ALL and list(r["lenses"]) == LENS_IDS
    q = r["indicators"]["quartz"]
    assert q["anomalous_area_km2"] == 0.5 and q["anomalous_share_of_valid"] == pytest.approx(0.5 / 16, abs=1e-4) and q["resolution_m"] == 100 and "2000-2008" in q["temporal_basis"] and q["group"] == "Silica"
    assert r["indicators"]["iron_oxide"]["resolution_m"] == 20 and "date window" in r["indicators"]["iron_oxide"]["temporal_basis"]
    v = r["lenses"]["mafic_ultramafic"]
    assert v["defined"] and v["area_km2"] == 0.2 and v["share_of_valid"] == pytest.approx(0.0125) and v["requires"] == ["mafic"] and "Chromite" in v["commodities"]
    assert r["lenses"]["alteration_system"]["definition"].startswith("both Iron oxide ratio and Clay / hydroxyl ratio more than 2 standard deviations above this AOI's own mean")
    assert r["headline"].startswith("5 of 5 views flagged ground") and "Indicators only" in r["headline"] and "not evidence of any metal" in r["headline"] and not CLAIM.search(r["headline"])
    assert r["anomaly_sigma"] == 2.0 and "ESTIMATE" in r["anomaly_sigma_note"] and r["not_covered"].startswith("Not covered by any layer here")


def test_no_usable_ground_is_an_error_that_says_why_not_an_empty_result():
    for g in (0, 0.0, None):
        with pytest.raises(ValueError, match=r"No usable bare-ground pixels.*vegetation \(NDVI above 0.3\).*water, built-up land or snow"):
            M.build_result(mk_stats(ground=g))


def test_a_layer_with_no_data_stays_unknown_never_zero_and_takes_its_views_with_it():
    r = M.build_result(mk_stats(drop=("quartz",)), aoi_area_km2=100)
    q = r["indicators"]["quartz"]
    assert q["valid_area_km2"] is None and q["valid_fraction_of_aoi"] is None and q["anomalous_area_km2"] is None and q["anomalous_share_of_valid"] is None and q["anomaly_defined"] is False
    s = r["lenses"]["silica_rich"]
    assert s["defined"] is False and s["area_km2"] is None and s["share_of_valid"] is None and s["valid_area_km2"] is None
    assert r["lenses"]["mafic_ultramafic"]["area_km2"] == 0.2 and r["headline"].startswith("4 of 4 views")
    assert r["caveats"][0].startswith("Silica (quartz) index: no usable data in this AOI") and "gap in the ASTER archive" in r["caveats"][0]


def test_a_ratio_with_no_spread_has_no_anomaly_and_its_views_are_not_reported():
    r = M.build_result(mk_stats(nostd=("clay",)), aoi_area_km2=100)
    assert r["indicators"]["clay"]["anomaly_defined"] is False and r["indicators"]["clay"]["anomalous_area_km2"] is None and r["indicators"]["iron_oxide"]["anomalous_area_km2"] == 0.5
    assert r["lenses"]["alteration_system"]["defined"] is False and r["lenses"]["alteration_system"]["area_km2"] is None and r["lenses"]["iron_rich"]["area_km2"] == 0.2
    assert any(c.startswith("Clay / hydroxyl ratio shows no variation") for c in r["caveats"][:2])


def test_the_experimental_ratio_cannot_switch_off_any_view():
    r = M.build_result(mk_stats(nostd=("ferrous",)), aoi_area_km2=100)
    assert r["indicators"]["ferrous"]["anomaly_defined"] is False and all(r["lenses"][l]["defined"] for l in LENS_IDS)


def test_nothing_computable_and_nothing_flagged_have_their_own_sentences():
    allno = M.build_result(mk_stats(nostd=tuple(ALL)), aoi_area_km2=100)
    assert allno["headline"] == "No view could be computed for this area (see the notes)." and not any(l["defined"] for l in allno["lenses"].values())
    zero = M.build_result(mk_stats(lens_flag=0.0, flagged={k: 0.0 for k in ALL}), aoi_area_km2=100)
    assert zero["headline"].startswith("None of the 5 views that could be computed flagged any ground") and zero["lenses"]["iron_rich"]["area_km2"] == 0.0 and zero["indicators"]["clay"]["anomalous_area_km2"] == 0.0


def test_the_headline_names_the_view_with_the_largest_share_of_its_own_valid_ground():
    s = mk_stats()
    s["lenses"]["alteration_system"] = {"valid_area_km2": 16.0, "flag_area_km2": 5.0}      # the biggest AREA (5 km2) but only 31% of its ground
    s["lenses"]["carbonate_rock"] = {"valid_area_km2": 1.0, "flag_area_km2": 0.9}          # a small area but 90% of its ground
    r = M.build_result(s, aoi_area_km2=100)
    assert "the largest share is Carbonate rock (0.90 km2, 90.0% of its valid ground)" in r["headline"], r["headline"]


def test_little_ground_few_pixels_and_few_scenes_each_add_their_own_warning_first():
    low = M.build_result(mk_stats(ground=4.0, valid=4.0, lens_valid=4.0), aoi_area_km2=100, scene_count=12)
    assert low["caveats"][0].startswith("Only 4.0% of this AOI is bare enough to analyse")
    few = M.build_result(mk_stats(ground=0.02, valid=0.02, lens_valid=0.02, lens_flag=0.01, flagged={k: 0.01 for k in ALL}), aoi_area_km2=None, scene_count=12)
    assert few["caveats"][0] == "Only about 50 bare-ground pixels were analysed, too few for stable statistics." and few["ground_fraction_of_aoi"] is None
    assert M.build_result(mk_stats(), aoi_area_km2=100, scene_count=2)["caveats"][-1].startswith("Only 2 cloud-free Sentinel-2 scene(s)")
    assert not any(c.startswith("Only") for c in M.build_result(mk_stats(), aoi_area_km2=100, scene_count=12)["caveats"])


def test_fractions_never_exceed_one_even_if_the_summary_scale_differs():
    r = M.build_result(mk_stats(ground=120.0, valid=120.0, lens_valid=120.0), aoi_area_km2=100)
    assert r["ground_fraction_of_aoi"] == 1.0 and r["indicators"]["clay"]["valid_fraction_of_aoi"] == 1.0
    assert M.build_result(mk_stats(flagged={k: 99.0 for k in ALL}), aoi_area_km2=100)["indicators"]["clay"]["anomalous_share_of_valid"] == 1.0


def test_every_result_carries_the_limits_and_never_claims_a_cause_or_a_find():
    r = M.build_result(mk_stats(), aoi_area_km2=100, scene_count=12)
    text = " ".join([r["headline"]] + r["caveats"] + [d["interpretation"] for d in r["indicators"].values()] + [l["basis"] for l in r["lenses"].values()])
    assert not CLAIM.search(text), CLAIM.search(text)
    assert r["caveats"][0].startswith("INDICATORS ONLY") and "None of them detects metals or ore" in r["caveats"][0]


# ------------------------------------------------------------------------------------------------ the Earth Engine functions, against a recording fake
class Img:
    def __init__(self, desc, log):
        self.desc, self.log = desc, log

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def call(*a, **k):
            args = [_s(x) for x in a] + [f"{kk}={_s(v)}" for kk, v in k.items()]
            return Img(f"{self.desc}.{name}({', '.join(args)})", self.log)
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
        def __call__(self, *a): return Img(f"Image({a[0]})", log)
        @staticmethod
        def pixelArea(): return Img("pixelArea", log)
        @staticmethod
        def cat(imgs): return Img(f"cat({', '.join(map(_s, imgs))})", log)
    ns.Image = _Image()
    class _Coll:
        def __init__(self, a): self.a = a if isinstance(a, str) else [x.desc for x in a]
        def first(self): return Img(f"first({self.a})", log)
        def mosaic(self): return Img(f"mosaic({self.a})", log)
    ns.ImageCollection = _Coll
    return ns


def stats_reply(std_over=None):
    out = {}
    for i, k in enumerate(ALL):
        K = k.upper(); out.update({f"{K}_mean": 1.0 + i, f"{K}_stdDev": 0.1 * (i + 1), f"{K}_p10": 0.8 + i, f"{K}_p50": 1.0 + i, f"{K}_p90": 1.2 + i})
        if std_over and k in std_over:
            out[f"{K}_stdDev"] = std_over[k]
    return out


def areas_reply(drop=()):
    out = {"ground": 16e6}
    for k in ALL:
        out[f"valid__{k}"] = None if k in drop else 16e6
        out[f"flag__{k}"] = 0.5e6
    for l in LENS_IDS:
        out[f"lensvalid__{l}"] = 16e6; out[f"lensflag__{l}"] = 0.2e6
    return out


def run_fn(monkeypatch, stats=None, areas=None):
    from app.services import gee_remote_sensing as rs
    log = Log()
    log.responder = lambda desc, kw: (stats or stats_reply()) if "pct" in kw["reducer"].tag else (areas or areas_reply())
    comp = Img("composite", log)
    monkeypatch.setattr(rs, "ee", fake_ee(log))
    monkeypatch.setattr(rs, "_validate_date_range", lambda a, b: None)
    monkeypatch.setattr(rs, "_polygon_geometry", lambda aoi: "REGION")
    monkeypatch.setattr(rs, "_s2_composite", lambda region, s, e: (comp, 9))
    monkeypatch.setattr(rs, "_region_area_km2", lambda region: 100.0)
    monkeypatch.setattr(rs, "_scene_provenance", lambda *a, **k: [{"id": "s1"}])
    monkeypatch.setattr(rs, "_tile_layer", lambda image, vis: {"tile_url": "T", "image": image.desc, "vis": vis})
    monkeypatch.setattr(rs, "_download_url", lambda image, region, scale: f"URL:{scale}:{image.desc}")
    monkeypatch.setattr(rs, "_fetch_thumb_bytes", lambda image, region, vis: ("PNG:" + image.desc).encode())
    return rs, log


def layer_desc(rs, log, key):
    """The description of one indicator's masked ratio image, as built by the function."""
    comp = Img("composite", log)
    _c, _n, _g, ratios = rs._alteration_layers("REGION", "2025-01-01", "2025-12-31")
    return ratios[key].desc


def test_each_layer_uses_its_own_source_bands_exponents_and_masks(monkeypatch):
    rs, log = run_fn(monkeypatch)
    for key, d in M.INDICATORS.items():
        desc = layer_desc(rs, log, key)
        src = "composite" if d["source"] == M.S2 else "Image(NASA/ASTER_GED/AG100_003)"
        assert desc.startswith(src), (key, desc[:80])
        for band, e in list(d["num"].items()) + list(d["den"].items()):
            assert f"select({band})" in desc and (f".pow({e})" in desc if e != 1 else True), (key, band, e)
        assert ".divide(" in desc and f".updateMask(" in desc and ".gt(0))" in desc, f"{key}: a zero denominator is masked, not turned into a value"
        assert desc.endswith(f".rename({key.upper()})")
        for cls in M.EXCLUDED_WORLDCOVER:
            assert f"neq({cls})" in desc, f"{key}: WorldCover class {cls} is masked out"
        assert "lt(0.3)" in desc and "normalizedDifference([B8, B4])" in desc and "first(ESA/WorldCover/v200).select(Map)" in desc
    assert "select(emissivity_band11).pow(2)" in layer_desc(rs, log, "quartz") and "select(emissivity_band13).pow(4)" in layer_desc(rs, log, "mafic")
    assert "select(emissivity_band14).pow(3)" in layer_desc(rs, log, "mafic")


def test_the_function_collects_stats_then_areas_and_builds_the_result_from_them(monkeypatch):
    rs, log = run_fn(monkeypatch)
    r = rs.compute_alteration_indicators({"type": "Polygon"}, "2025-01-01", "2025-12-31")
    calls = [c for c in log if c[0] == "reduceRegion"]
    assert len(calls) == 2 and "pct" in calls[0][2]["reducer"].tag and calls[1][2]["reducer"].tag == "sum"
    assert all(c[2]["scale"] == 20 and c[2]["geometry"] == "REGION" for c in calls)
    stat_stack = calls[0][1]
    assert stat_stack.startswith("cat(") and all(f".rename({k.upper()})" in stat_stack for k in ALL)
    areas = calls[1][1]
    for name in ["ground"] + [f"valid__{k}" for k in ALL] + [f"flag__{k}" for k in ALL] + [f"lensvalid__{l}" for l in LENS_IDS] + [f"lensflag__{l}" for l in LENS_IDS]:
        assert f".rename({name})" in areas, name
    assert areas.count("pixelArea") == 1 + 6 + 6 + 5 + 5, "every area comes from pixelArea, never from a pixel count"
    for k in ALL:
        assert f".rename({k.upper()}).mask()).rename(valid__{k})" in areas, f"{k}: its valid area is where ITS OWN ratio has data, not simply the bare ground"
    assert ".rename(ground)" in areas and "lt(0.3)" in areas.split(".rename(ground)")[0]
    assert r["ground_area_km2"] == 16.0 and r["indicators"]["mafic"]["anomalous_area_km2"] == 0.5 and r["lenses"]["carbonate_rock"]["area_km2"] == 0.2 and r["scene_count"] == 9 and r["aoi_area_km2"] == 100.0
    assert r["indicators"]["quartz"]["mean"] == 1.0 + 3 and r["indicators"]["quartz"]["std"] == pytest.approx(0.4)


def test_flags_use_each_layers_own_mean_and_spread_at_two_sigma_and_views_are_the_and_of_their_layers(monkeypatch):
    rs, log = run_fn(monkeypatch)
    rs.compute_alteration_indicators({"type": "Polygon"}, "2025-01-01", "2025-12-31")
    areas = [c for c in log if c[0] == "reduceRegion"][1][1]
    assert ".subtract(1.0).divide(0.1).gt(2.0)" in areas, "iron oxide: AOI mean 1.0, sigma 0.1"
    assert ".subtract(4.0).divide(0.4).gt(2.0)" in areas, "quartz: its own mean and sigma, not the Sentinel-2 ones"
    assert re.search(r"lensflag__alteration_system|\.And\(", areas)
    alt = areas.split(".rename(lensflag__alteration_system)")[0].split("pixelArea.updateMask(")[-1]
    assert alt.count(".And(") >= 1 and "subtract(1.0)" in alt and "subtract(2.0)" in alt, "alteration system = iron-oxide flag AND clay flag"
    single = areas.split(".rename(lensflag__silica_rich)")[0].split("pixelArea.updateMask(")[-1]
    assert "subtract(4.0)" in single and "subtract(1.0)" not in single and "subtract(2.0)" not in single, "silica view uses only the quartz layer"
    assert ".Or(" not in areas


def test_a_ratio_with_no_spread_gets_no_flag_image_and_its_views_vanish_from_the_request_and_the_result(monkeypatch):
    rs, log = run_fn(monkeypatch, stats=stats_reply(std_over={"clay": 0.0}), areas=None)
    areas_resp = areas_reply(); [areas_resp.pop(k) for k in ("flag__clay", "lensvalid__alteration_system", "lensflag__alteration_system")]
    rs, log = run_fn(monkeypatch, stats=stats_reply(std_over={"clay": 0.0}), areas=areas_resp)
    r = rs.compute_alteration_indicators({"type": "Polygon"}, "2025-01-01", "2025-12-31")
    areas = [c for c in log if c[0] == "reduceRegion"][1][1]
    assert "flag__clay" not in areas and "lensflag__alteration_system" not in areas and "lensflag__iron_rich" in areas
    assert r["lenses"]["alteration_system"]["defined"] is False and r["lenses"]["alteration_system"]["map_layer"] is None and r["lenses"]["iron_rich"]["map_layer"] is not None
    assert r["indicators"]["clay"]["anomaly_defined"] is False and "VIEW_ALTERATION_SYSTEM" not in r["download_url"] and "VIEW_IRON_RICH" in r["download_url"]


def test_layers_and_download_keep_no_data_as_no_data_and_say_what_each_band_is(monkeypatch):
    rs, log = run_fn(monkeypatch)
    r = rs.compute_alteration_indicators({"type": "Polygon"}, "2025-01-01", "2025-12-31")
    assert "unmask" not in r["download_url"] and r["download_url"].startswith("URL:20:") and all(f"VIEW_{l.upper()}" in r["download_url"] for l in LENS_IDS)
    assert "no-data (never 0)" in r["download_note"] and "100 m data resampled to 20 m" in r["download_note"]
    ox = r["indicators"]["iron_oxide"]["map_layer"]["vis"]; assert ox["min"] == 0.8 and ox["max"] == 1.2 and "display only" in r["indicators"]["clay"]["display_stretch"]
    assert all(r["lenses"][l]["map_layer"]["image"].endswith(".selfMask()") for l in LENS_IDS) and r["scene_provenance"] == [{"id": "s1"}]
    for must in ("Indicators only; no metal or ore is detected", "not calibrated against known deposits", "NASA/ASTER_GED/AG100_003", "not date-dependent", "general geology and were not tested here"):
        assert must in r["method"], must


def test_a_layer_whose_data_is_missing_gets_no_map_layer_and_is_reported_as_unknown(monkeypatch):
    rs, log = run_fn(monkeypatch, areas=areas_reply(drop=("carbonate",)))
    r = rs.compute_alteration_indicators({"type": "Polygon"}, "2025-01-01", "2025-12-31")
    c = r["indicators"]["carbonate"]
    assert c["valid_area_km2"] is None and c["map_layer"] is None and c["anomalous_area_km2"] is None and r["indicators"]["quartz"]["map_layer"] is not None


def test_no_ground_in_the_window_raises_instead_of_returning_zeros(monkeypatch):
    rs, _ = run_fn(monkeypatch, areas={"ground": None})
    with pytest.raises(ValueError, match="No usable bare-ground pixels"):
        rs.compute_alteration_indicators({"type": "Polygon"}, "2025-01-01", "2025-12-31")


# ------------------------------------------------------------------------------------------------ every image for the report
def test_the_report_gets_every_layer_and_every_view_over_the_natural_colour_scene(monkeypatch):
    rs, log = run_fn(monkeypatch)
    result = rs.compute_alteration_indicators({"type": "Polygon"}, "2025-01-01", "2025-12-31")
    imgs = rs.get_alteration_report_images({"type": "Polygon"}, result, "2025-01-01", "2025-12-31")
    labels = [i["label"] for i in imgs]
    assert labels == ["Natural colour (reference)"] + [d["label"] for d in M.INDICATORS.values()] + [f"View: {l['label']}" for l in M.LENSES.values()] and len(imgs) == 1 + 6 + 5
    assert all(i["bytes"] for i in imgs) and imgs[0]["bytes"].startswith(b"PNG:composite.select([B4, B3, B2]).visualize(min=0, max=0.3)")
    for i in imgs[1:]:
        assert b"mosaic(" in i["bytes"] and b"visualize(min=0, max=0.3)" in i["bytes"], "drawn over the natural-colour scene, so masked ground shows through"
    ox = imgs[1]
    assert b"visualize(min=0.8, max=1.2" in ox["bytes"] and ox["legend"]["min"] == 0.8 and ox["legend"]["max"] == 1.2 and ox["legend"]["palette"] == rs.ALT_PALETTE and "B4 / B2" in ox["caption"] and "Flagged (above 2 sigma): 0.50 km2" in ox["caption"]
    q = imgs[4]
    assert q["label"] == "Silica (quartz) index" and "ASTER Global Emissivity Dataset" in q["caption"] and "100 m" in q["caption"] and b"visualize(min=3.8, max=4.2" in q["bytes"], "each layer is stretched by ITS OWN percentiles from the result"
    v = {i["label"]: i for i in imgs}["View: Mafic\u2013ultramafic rock"]
    assert v["label"] == "View: Mafic\u2013ultramafic rock" and "Red = flagged (0.20 km2, 1.2% of valid ground)" in v["caption"] and "Chromite, nickel" in v["caption"] and "Indicator only." in v["caption"] and b"selfMask().visualize(palette=[#e31a1c])" in v["bytes"]
    assert [c for c in log if c[0] == "reduceRegion"].__len__() == 2, "no statistics are recomputed for the report (only the compute call ran them)"


def test_a_layer_or_view_that_was_not_computed_is_listed_with_no_picture_not_dropped(monkeypatch):
    rs, log = run_fn(monkeypatch, areas=areas_reply(drop=("carbonate",)), stats=stats_reply(std_over={"clay": 0.0}))
    a = areas_reply(drop=("carbonate",)); [a.pop(k) for k in ("flag__clay", "lensvalid__alteration_system", "lensflag__alteration_system")]
    rs, log = run_fn(monkeypatch, areas=a, stats=stats_reply(std_over={"clay": 0.0}))
    result = rs.compute_alteration_indicators({"type": "Polygon"}, "2025-01-01", "2025-12-31")
    result["indicators"]["carbonate"].update(valid_area_km2=None)
    imgs = rs.get_alteration_report_images({"type": "Polygon"}, result, "2025-01-01", "2025-12-31")
    by = {i["label"]: i for i in imgs}
    assert len(imgs) == 12 and by["Carbonate index"]["bytes"] is None and by["Carbonate index"]["caption"] == "not computed for this AOI"
    assert by["View: Alteration system (iron oxide + clay)"]["bytes"] is None and by["View: Iron-rich surface"]["bytes"] is not None


# ------------------------------------------------------------------------------------------------ endpoint and report
def test_the_endpoint_lists_the_tool_with_its_limit_and_requires_dates(monkeypatch):
    from app.api import remote_sensing_endpoints as ep
    t = ep.TOOLS["alteration_indicators"]
    assert t["label"] == "Mineral Indicators" and t["needs_dates"] is True and t["description"].startswith("INDICATORS ONLY") and "Does not detect metals or ore" in t["description"] and "silica, carbonate and mafic-ultramafic" in t["description"]
    called = {}
    monkeypatch.setattr(ep.rs, "compute_alteration_indicators", lambda aoi, s, e: called.update(a=(s, e)) or {"ok": 1})
    req = lambda **k: SimpleNamespace(tool="alteration_indicators", aoi_geojson={"type": "Polygon"}, start_date=k.get("s"), end_date=k.get("e"))
    with pytest.raises(ValueError, match="requires start_date and end_date"):
        ep._dispatch_tool(req())
    assert ep._dispatch_tool(req(s="2025-01-01", e="2025-12-31")) == {"ok": 1} and called["a"] == ("2025-01-01", "2025-12-31")


def _png(w=120, h=80, color=(200, 80, 60)):
    from PIL import Image as PI
    b = io.BytesIO(); PI.new("RGB", (w, h), color).save(b, "PNG"); return b.getvalue()


def _flatten(flow):
    """All paragraph text and every Image flowable in a built document, descending into tables."""
    from reportlab.platypus import Image, Paragraph, Table
    texts, images = [], []
    def walk(x):
        if isinstance(x, Paragraph):
            texts.append(x.getPlainText())
        elif isinstance(x, Image):
            images.append(x)
        elif isinstance(x, Table):
            for row in x._cellvalues:
                for cell in row:
                    for y in (cell if isinstance(cell, (list, tuple)) else [cell]):
                        walk(y)
        elif isinstance(x, (list, tuple)):
            for y in x:
                walk(y)
    walk(flow)
    return texts, images


def build_pdf(monkeypatch, imagery, result):
    from app.services import report_generator as rg
    captured = {}
    orig = rg.SimpleDocTemplate.build
    monkeypatch.setattr(rg.SimpleDocTemplate, "build", lambda self, flow, *a, **k: (captured.update(flow=list(flow)), orig(self, flow, *a, **k))[1])
    pdf = rg.build_remote_sensing_report(tool="alteration_indicators", aoi_geojson={"type": "Polygon", "coordinates": [[[75, 25], [75.1, 25], [75.1, 25.1], [75, 25.1], [75, 25]]]}, result=result, imagery=imagery, region_name="Test")
    return pdf, captured["flow"]


def sample_result():
    r = M.build_result(mk_stats(), aoi_area_km2=100, scene_count=12)
    r["method"] = "method text"; r["aoi_area_km2"] = 100.0
    return r


def test_the_pdf_embeds_every_picture_it_is_given_with_its_caption_and_a_legend_for_the_ratio_layers(monkeypatch):
    from reportlab.platypus import Image
    result = sample_result()
    names = ["Natural colour (reference)"] + [d["label"] for d in M.INDICATORS.values()] + [f"View: {l['label']}" for l in M.LENSES.values()]
    imagery = [{"label": n, "bytes": _png(160, 90), "caption": f"caption for {n}", **({"legend": {"palette": ["#2c7bb6", "#d7191c"], "min": 0.8, "max": 1.2, "unit": "ratio"}} if n in [d["label"] for d in M.INDICATORS.values()] else {})} for n in names]
    _, base_flow = build_pdf(monkeypatch, None, result)
    base_images = len(_flatten(base_flow)[1])                                   # the study-area map is always there
    pdf, flow = build_pdf(monkeypatch, imagery, result)
    texts, images = _flatten(flow)
    assert pdf[:5] == b"%PDF-" and len(images) - base_images == 12, f"{len(images) - base_images} pictures added to the report"
    joined = "\n".join(texts)
    for n in names:
        assert n in joined and f"caption for {n}" in joined, n
    assert "12 of 12 pictures are shown. Every layer and view this tool produced is shown." in joined
    assert "3. Satellite Imagery by Indicator" in joined


def test_the_pdf_keeps_each_pictures_aspect_ratio_instead_of_stretching_it_square(monkeypatch):
    imagery = [{"label": "wide", "bytes": _png(300, 100), "caption": "c"}, {"label": "tall", "bytes": _png(100, 300), "caption": "c"}, {"label": "square", "bytes": _png(100, 100), "caption": "c"}]
    _, base_flow = build_pdf(monkeypatch, None, sample_result())
    base = [round(i.drawHeight / i.drawWidth, 2) for i in _flatten(base_flow)[1]]
    _, flow = build_pdf(monkeypatch, imagery, sample_result())
    got = [round(i.drawHeight / i.drawWidth, 2) for i in _flatten(flow)[1]]
    for b in base:
        got.remove(b)                                                              # leave only the three pictures we passed in
    ratios = sorted(got)
    assert len(ratios) == 3 and ratios[0] == pytest.approx(0.33, abs=0.01) and ratios[1] == pytest.approx(1.0, abs=0.01) and ratios[2] == pytest.approx(100 / 78, abs=0.02), ratios        # wide stays wide, square stays square, tall is capped


def test_the_pdf_says_which_pictures_are_missing_instead_of_silently_dropping_them(monkeypatch):
    imagery = [{"label": "ok one", "bytes": _png(), "caption": "c"}, {"label": "Carbonate index", "bytes": None, "caption": "not computed for this AOI"}, {"label": "View: Silica-rich rock", "bytes": None, "caption": "x"}]
    _, base_flow = build_pdf(monkeypatch, None, sample_result()); base_images = len(_flatten(base_flow)[1])
    _, flow = build_pdf(monkeypatch, imagery, sample_result())
    texts, images = _flatten(flow)
    j = "\n".join(texts)
    assert len(images) - base_images == 1 and "1 of 3 pictures are shown." in j and "Not shown: Carbonate index, View: Silica-rich rock" in j and "numbers in the results section are unaffected" in j


def test_the_pdf_results_lead_with_the_limit_list_every_view_and_say_not_computed_instead_of_zero(monkeypatch):
    from app.services import report_generator as rg
    r = sample_result()
    rows = rg._rs_metric_rows("alteration_indicators", r)
    assert rows[0][0] == "Important" and "NOT a detection of metals or ore" in rows[0][1] and "not tested by Vayu" in rows[0][1]
    for l in M.LENSES.values():
        assert (f"View: {l['label']}", "0.20", "km\u00b2 flagged") in rows
    assert [x for x in rows if "mean / \u03c3" in x[0]].__len__() == 6 and any(x[0] == "Share of AOI analysed" and x[1] == "16.0" for x in rows)
    r2 = M.build_result(mk_stats(nostd=("clay",)), aoi_area_km2=100)
    assert ("View: Alteration system (iron oxide + clay)", "not computed", "km\u00b2 flagged") in rg._rs_metric_rows("alteration_indicators", r2)
    assert rg.RS_TOOL_LABELS["alteration_indicators"] == "Mineral Indicators" and any(g[0] == "Mineral indicators" and "do not detect metals or ore" in g[1] for g in rg.RS_GLOSSARY) and any(g[0] == "View (mineral indicators)" for g in rg.RS_GLOSSARY)


def test_the_report_endpoint_passes_every_image_for_this_tool_and_still_builds_if_they_cannot_be_made(monkeypatch):
    from app.api import report_endpoints as re_
    seen = {}
    monkeypatch.setattr(re_, "build_remote_sensing_report", lambda **kw: seen.update(kw) or b"%PDF-fake")
    def req(tool="alteration_indicators"):
        return re_.RemoteSensingReportRequest(tool=tool, aoi_geojson={"type": "Polygon"}, result={"x": 1}, start_date="2025-01-01", end_date="2025-12-31")
    pics = [{"label": f"p{i}", "bytes": b"x"} for i in range(12)]
    monkeypatch.setattr(re_.rs, "get_alteration_report_images", lambda aoi, result, s, e: pics if (s, e) == ("2025-01-01", "2025-12-31") else [])
    monkeypatch.setattr(re_.rs, "get_report_thumbnail", lambda *a, **k: b"THUMB")
    asyncio.run(re_.remote_sensing_report(req())); assert seen["imagery"] == pics and seen["thumbnail_bytes"] is None
    def boom(*a, **k): raise RuntimeError("EE down")
    monkeypatch.setattr(re_.rs, "get_alteration_report_images", boom); seen.clear()
    resp = asyncio.run(re_.remote_sensing_report(req())); assert seen["imagery"] is None and resp.body == b"%PDF-fake", "a failed image fetch does not block the PDF"
    seen.clear(); asyncio.run(re_.remote_sensing_report(req("terrain"))); assert seen["imagery"] is None and seen["thumbnail_bytes"] == b"THUMB", "other tools keep their single thumbnail"
    seen.clear(); r2 = req(); r2.include_imagery = False; asyncio.run(re_.remote_sensing_report(r2)); assert seen["imagery"] is None and seen["thumbnail_bytes"] is None
