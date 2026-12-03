"""v2.0 assessment layer. Part 1 reproduces the ORIGINAL report's printed numbers through the real original pipeline functions (validating the hand
transcription in original_report_20261203.py). Part 2 checks the v2.0 recalculation against hand calculations and the scipy oracle values."""
import copy
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(0, str(Path(__file__).resolve().parent))
import pytest
from app.services.agri import assessment_v2_0 as a2
from app.services.agri.risk_assessment import _ind
import original_report_20261203 as rep


@pytest.fixture
def orig():
    return rep.original_assessment()


# ------------------------------------------------------------------------------------------------ original reproduced
def test_original_report_numbers_are_reproduced(orig):
    assert orig["stress"]["score"] == 16.7 and orig["stress"]["class"] == "Low" and orig["risk"]["class"] == "Low"
    assert orig["stress"]["families"]["vegetation"] == 50.0                                     # (0 + 100) / 2 as printed
    c = orig["confidence"]
    assert (c["score"], c["label"], c["mean_reliability"], c["coverage"]) == (0.58, "medium", 0.78, "3 of 4 indicator families")
    v = orig["sensitivity"]["variants"]
    assert v == {"equal weights (headline)": 16.7, "vegetation-heavy": 25.0, "rainfall-heavy": 12.5, "moisture-heavy": 16.7, "groundwater-down-weighted": 21.4,
                 "without vegetation health": 0.0, "without rainfall": 25.0, "without groundwater": 25.0}


def test_revise_never_modifies_the_original(orig):
    before = copy.deepcopy(orig)
    a2.revise(orig, rep.EXTRAS)
    assert orig == before


# ------------------------------------------------------------------------------------------------ VCI / TCI / VHI independent
def test_tci_above_100_is_flagged_clipped_and_does_not_hide_vci():
    c = a2.vdi_components(27.79, 103.16)
    assert c["TCI"]["raw"] == 103.16 and c["TCI"]["value"] == 100.0 and c["TCI"]["beyond_record"] == "favourable_beyond_record"
    assert c["VCI"]["class"] == "moderate" and c["VCI"]["class_code"] == 2                       # 20 <= 27.79 < 30 (Kogan; same limits as VHI per UN-SPIDER material)
    assert c["VHI"]["value"] == pytest.approx((27.79 + 100.0) / 2) and c["VHI"]["raw_from_unclipped"] == pytest.approx(65.475)
    assert c["VHI"]["class"] == "no drought signal" and c["masking"] is True and "hides it" in c["masking_note"]


def test_vci_below_zero_is_clipped_and_extreme():
    c = a2.vdi_components(-5.0, 40.0)
    assert c["VCI"]["value"] == 0.0 and c["VCI"]["beyond_record"] == "unfavourable_beyond_record" and c["VCI"]["class"] == "extreme"


def test_in_range_values_are_untouched_and_not_flagged():
    c = a2.vdi_components(55.0, 45.0)
    assert c["VCI"]["beyond_record"] is None and c["VHI"]["value"] == 50.0 and c["masking"] is False


def test_missing_component_never_becomes_zero():
    c = a2.vdi_components(None, 50.0)
    assert c["VCI"] is None and c["VHI"] is None and c["masking"] is False


# ------------------------------------------------------------------------------------------------ revised numbers for the report case
def test_revised_numbers_for_the_report_case(orig):
    r = a2.revise(orig, rep.EXTRAS)
    p = r["ndvi_predictive"]
    assert p["percentile_normal"] == pytest.approx(1.63746178, abs=1e-5) and p["percentile_predictive"] == pytest.approx(4.19945621, abs=1e-5)     # scipy oracle
    ndvi = next(i for i in r["indicators"] if i["id"] == "ndvi_z")
    assert ndvi["class"] == "D3 extreme" and ndvi["stress"] == 80.0 and ndvi["original_class"] == "D4 exceptional" and ndvi["original_stress"] == 100.0
    assert r["composite"]["families"]["vegetation"] == 40.0 and r["composite"]["score"] == 20.0 and r["composite"]["class"] == "Low"      # (40 + 0) / 2
    assert r["vulnerability"]["score"] == 5.0 and r["vulnerability"]["of"] == 4 and "gw_trend" not in [f["id"] for f in r["vulnerability"]["factors"]]   # (0+10+10+0)/4
    vhi = next(i for i in r["indicators"] if i["id"] == "vhi")
    assert vhi["value"] == 63.9 and vhi["original_value"] == 65.4


def test_critical_alert_survives_a_low_composite(orig):
    r = a2.revise(orig, rep.EXTRAS)
    assert r["composite"]["class"] == "Low"
    crit = [x for x in r["alerts"] if x["level"] == "critical"]
    assert [x["id"] for x in crit] == ["ndvi_z"] and crit[0]["hidden_by_composite"] is True and "NOT reflected in the composite" in r["headline"]
    assert [x["id"] for x in r["alerts"] if x["level"] == "elevated"] == ["vci"]
    assert not any(x["id"] in ("tci", "vhi", "rain_pct") for x in r["alerts"])


def test_vegetation_anomaly_without_independent_support_is_unresolved(orig):
    c = a2.revise(orig, rep.EXTRAS)["concordance"]
    assert c["status"] == "not_corroborated" and "neither confirmed as drought nor dismissed" in c["statement"]
    assert "Root-zone soil moisture percentile" in c["independent_unavailable"] and any("phenology" in e for e in c["explanations_not_excluded"])


def test_vegetation_anomaly_with_dry_rainfall_is_corroborated(orig):
    o = copy.deepcopy(orig)
    for i, ind in enumerate(o["indicators"]):
        if ind["id"] == "rain_pct":
            o["indicators"][i] = _ind("rain_pct", "Rainfall percentile (SPI-like)", "rainfall", 40.0, "mm", "x", 8.0, "D2 severe", 60.0, "high", "CHIRPS", "5.5 km", "last 90 days")
    c = a2.revise(o, rep.EXTRAS)["concordance"]
    assert c["status"] == "corroborated" and "Rainfall percentile (SPI-like)" in c["statement"] and c["explanations_not_excluded"] == []


def test_groundwater_is_reported_separately_not_scored(orig):
    r = a2.revise(orig, rep.EXTRAS)
    g = r["groundwater"]
    assert g["tier"] == 3 and g["scored"] is False and g["grace"]["age_days"] == 794 and g["grace"]["stale"] is True and g["area_estimate"] is None
    assert r["composite"]["families"]["groundwater"] is None and "gw_pct" not in [i["id"] for i in r["alerts"]]


def test_gw_percentile_never_raises_an_alert_even_if_grace_is_extreme(orig):
    o = copy.deepcopy(orig)
    for i, ind in enumerate(o["indicators"]):
        if ind["id"] == "gw_pct":
            o["indicators"][i] = dict(ind, percentile=1.0, class_="x")
    assert not any(x["id"] == "gw_pct" for x in a2.revise(o, rep.EXTRAS)["alerts"])


def test_sample_std_flag_prevents_double_conversion(orig):
    ex = copy.deepcopy(rep.EXTRAS)
    ex["baseline"]["std_method"] = "sample (n-1)"
    p = a2.revise(orig, ex)["ndvi_predictive"]
    assert p["z_sample"] == pytest.approx((0.3024 - 0.4163) / 0.0499, abs=1e-9) and p["percentile_normal"] < 1.2


# ------------------------------------------------------------------------------------------------ evidence quality
def test_evidence_quality_separates_the_dimensions(orig):
    e = a2.revise(orig, rep.EXTRAS)["evidence_quality"]
    assert e["data_availability"]["families_with_data"] == 2 and e["data_availability"]["of"] == 3 and e["data_availability"]["groundwater_tier"] == 3
    assert "probability" in e["note"]
    assert e["classification_uncertainty"]["stable"] is False and e["classification_uncertainty"]["class_under_normal_cdf"] == "D4 exceptional" and e["classification_uncertainty"]["class_under_predictive_t"] == "D3 extreme"
    assert e["classification_uncertainty"]["smallest_empirical_percentile_for_this_n"] == pytest.approx(11.11, abs=0.01)
    assert any("Root-zone" in l for l in e["limiting_factors"]) and any("classification" in l.lower() or "not stable" in l for l in e["limiting_factors"])


def test_sub_pixel_flag_uses_area_over_pixel_area():
    inds = [_ind("gw_pct", "GRACE", "groundwater", 1.0, "cm", "x", 50.0, "none", 0.0, "low", "GRACE", "~300 km", "w"), _ind("rain_pct", "Rain", "rainfall", 1.0, "mm", "x", 50.0, "none", 0.0, "high", "CHIRPS", "5.5 km", "w")]
    sp = {s["indicator"]: s for s in a2.evidence_quality(inds, 404.5, {}, None)["spatial_representativeness"]}
    assert sp["GRACE"]["sub_pixel"] is True and sp["Rain"]["sub_pixel"] is False and sp["Rain"]["approx_pixels_across_area"] == pytest.approx(404.5 / 5.5 ** 2, abs=0.01)


def test_resolution_parser():
    assert a2._res_km("10 m") == 0.01 and a2._res_km("~10 km") == 10.0 and a2._res_km("5.5 km") == 5.5 and a2._res_km("250 m") == 0.25 and a2._res_km("n/a") is None


# ------------------------------------------------------------------------------------------------ well data lifts groundwater out of tier 3
def test_wells_in_extras_give_a_tier1_block_without_changing_the_composite(orig):
    from test_groundwater_intel import ring
    ex = dict(rep.EXTRAS, wells=ring())
    r = a2.revise(orig, ex)
    assert r["groundwater"]["tier"] == 1 and r["composite"]["score"] == 20.0


def test_vegetation_anomaly_with_no_independent_indicator_cannot_be_assessed(orig):
    o = copy.deepcopy(orig)
    o["indicators"] = [i for i in o["indicators"] if i["id"] in ("ndvi_z", "vhi")]                    # rainfall and soil moisture absent
    ex = dict(rep.EXTRAS, tci=None, vci=None)                                                         # and no thermal component either
    c = a2.revise(o, ex)["concordance"]
    assert c["status"] == "cannot_assess" and "No independent indicator was available" in c["statement"]


@pytest.mark.parametrize("pct,level", [(1.0, "critical"), (2.0, "critical"), (4.0, "critical"), (5.0, "critical"), (6.0, "elevated"), (10.0, "elevated"), (11.0, "elevated"), (20.0, "elevated"), (21.0, None), (25.0, None), (31.0, None)])
def test_usdm_alert_levels_follow_the_published_bands(pct, level):
    ind = _ind("rain_pct", "Rainfall percentile (SPI-like)", "rainfall", 10.0, "mm", "x", pct, "x", 0.0, "high", "CHIRPS", "5.5 km", "w")
    got = [a["level"] for a in a2.build_alerts([ind], None, "Low")]
    assert got == ([level] if level else [])


@pytest.mark.parametrize("vci,level", [(5.0, "critical"), (15.0, "critical"), (25.0, "elevated"), (35.0, "elevated"), (45.0, None)])
def test_kogan_alert_levels_for_vci(vci, level):
    got = [a["level"] for a in a2.build_alerts([], a2.vdi_components(vci, 60.0), "Low") if a["id"] == "vci"]
    assert got == ([level] if level else [])
