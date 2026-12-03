"""Groundwater Intelligence Engine. The well records below are SYNTHETIC UNIT-TEST FIXTURES that exercise the mechanics (signs, windows, tiers); they are
not data and not validation. Expected statistics come from scipy / pymannkendall, computed independently and hard-coded."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import math
import pytest
from app.services.agri import groundwater_intel as gi, engine_config as cfg

LAT, LON = 29.961, 76.488
AS_OF = "2026-12-03"


def well(wid, lat, lon, slope=0.5, base=10.0, years=range(2010, 2026), aquifer=None, recovery=2.0, last_post_day=15):
    """Linear post-monsoon deepening of `slope` m/yr; the pre-monsoon reading is `recovery` m deeper than the post-monsoon one of the same year."""
    obs = []
    for y in years:
        post = base + slope * (y - 2010)
        obs += [{"date": f"{y}-05-20", "depth_m": post + recovery}, {"date": f"{y}-11-{last_post_day:02d}", "depth_m": post}]
    return {"id": wid, "lat": lat, "lon": lon, "obs": obs, "aquifer": aquifer, "datum": "bgl"}


def ring(**kw):
    d = 0.1
    return [well("N", LAT + d, LON, slope=0.4, **kw), well("E", LAT, LON + d, slope=0.5, **kw), well("S", LAT - d, LON, slope=0.6, **kw), well("W", LAT, LON - d, slope=0.5, **kw)]


# ---------------------------------------------------------------- sign convention
def test_depth_increase_is_a_level_fall():
    assert gi.depth_change_to_level_change(12.0, 16.0) == -4.0      # the example in the brief: 12 m -> 16 m below ground = 4 m decline
    assert gi.depth_change_to_level_change(16.0, 12.0) == 4.0


# ---------------------------------------------------------------- trend statistics vs the independent oracle
XS = [2005, 2006, 2008, 2010, 2011, 2015, 2016, 2019]
YS = [8.1, 8.4, 9.0, 9.9, 9.7, 11.2, 11.0, 12.6]


def test_theil_sen_matches_scipy():
    r = gi.theil_sen([float(x) for x in XS], YS)
    assert r["slope"] == pytest.approx(0.3, abs=1e-9) and r["intercept"] == pytest.approx(-593.35, abs=1e-6)


def test_mann_kendall_matches_oracle():
    r = gi.mann_kendall(YS)
    assert (r["S"], r["z"], r["p"]) == (24.0, pytest.approx(2.8455120410, abs=1e-8), pytest.approx(0.0044340083, abs=1e-8)) and r["trend"] == "increasing"


def test_mann_kendall_with_ties_matches_oracle():
    r = gi.mann_kendall([5, 5, 6, 7, 7, 8, 9, 9, 10, 12, 11, 13])
    assert r["S"] == 61.0 and r["z"] == pytest.approx(4.1436832990, abs=1e-8) and r["p"] == pytest.approx(3.4177165e-05, rel=1e-5)


def test_mann_kendall_no_trend_case():
    r = gi.mann_kendall([3.0, 2.0, 3.5, 2.5, 2.0, 1.0, 1.5])
    assert r["S"] == -12.0 and r["z"] == pytest.approx(-1.6710199556, abs=1e-8) and r["p"] == pytest.approx(0.0947177363, abs=1e-8) and r["trend"] == "no significant trend"


def test_seasonal_mann_kendall_matches_oracle():
    pre = {2000 + i: v for i, v in enumerate([5.0, 5.4, 5.9, 6.3, 6.9, 7.2])}
    post = {2000 + i: v for i, v in enumerate([4.2, 4.6, 5.1, 5.2, 5.8, 6.0])}
    r = gi.seasonal_mann_kendall({"pre": pre, "post": post})
    assert r["S"] == 30.0 and r["z"] == pytest.approx(3.8524247521, abs=1e-8) and r["p"] == pytest.approx(1.16953953e-04, rel=1e-5)


def test_mann_kendall_needs_three_values():
    assert gi.mann_kendall([1.0, 2.0]) is None and gi.theil_sen([2000.0], [1.0]) is None


# ---------------------------------------------------------------- seasonal windows
def test_seasonal_series_uses_median_and_only_window_months():
    obs = [{"date": "2020-10-05", "depth_m": 10.0}, {"date": "2020-10-25", "depth_m": 14.0}, {"date": "2020-11-10", "depth_m": 11.0},
           {"date": "2020-08-01", "depth_m": 99.0}, {"date": "2021-10-01", "depth_m": 12.0}, {"date": "2021-11-01", "depth_m": float("nan")}]
    assert gi.seasonal_series(obs, (10, 11)) == {2020: 11.0, 2021: 12.0}


# ---------------------------------------------------------------- per-well summary
def test_well_summary_linear_deepening_is_sufficient():
    s = gi.well_summary(well("A", LAT, LON, slope=0.5), AS_OF)
    t = s["trend_post_monsoon"]
    assert t["status"] == "sufficient" and t["n_years"] == 16
    assert t["depth_slope_m_per_yr"] == pytest.approx(0.5) and t["level_change_m_per_yr"] == pytest.approx(-0.5)
    assert t["direction"] == "deepening" and t["mann_kendall_p"] < 1e-6
    assert s["mean_recovery_m"] == pytest.approx(2.0) and s["current"] is True
    assert s["year_on_year_post_monsoon"] == {"from_year": 2024, "to_year": 2025, "level_change_m": pytest.approx(-0.5)}


def test_well_summary_provisional_and_insufficient_never_claim_significance():
    prov = gi.well_summary(well("A", LAT, LON, years=range(2021, 2026)), AS_OF)["trend_post_monsoon"]
    assert prov["status"] == "provisional" and prov["direction"] is None and "indicative" in prov["reason"]
    ins = gi.well_summary(well("A", LAT, LON, years=range(2023, 2026)), AS_OF)["trend_post_monsoon"]
    assert ins["status"] == "insufficient" and "depth_slope_m_per_yr" not in ins


def test_flat_series_is_no_significant_trend_not_a_slope_claim():
    s = gi.well_summary(well("A", LAT, LON, slope=0.0), AS_OF)["trend_post_monsoon"]
    assert s["status"] == "sufficient" and s["direction"] == "no significant trend"


def test_stale_well_is_not_current():
    s = gi.well_summary(well("A", LAT, LON, years=range(2010, 2024)), AS_OF)          # last reading 2023-11-15
    assert s["current"] is False and s["last_obs_age_days"] > cfg.GW_MAX_OBS_AGE_DAYS


def test_year_on_year_requires_consecutive_years():
    w = well("A", LAT, LON, years=[2010, 2011, 2012, 2013, 2014, 2015, 2016, 2017, 2020, 2023])
    assert gi.well_summary(w, AS_OF)["year_on_year_post_monsoon"] is None


def test_recovery_sign_pre_deeper_than_post_is_positive():
    s = gi.well_summary(well("A", LAT, LON, recovery=-1.0), AS_OF)       # post-monsoon DEEPER than pre-monsoon: no recovery
    assert s["mean_recovery_m"] == pytest.approx(-1.0)


# ---------------------------------------------------------------- spatial
def test_haversine_one_degree_of_latitude():
    assert gi.haversine_km(29.0, 76.0, 30.0, 76.0) == pytest.approx(111.195, abs=0.01)
    assert gi.haversine_km(LAT, LON, LAT, LON) == 0.0


def test_surrounds():
    d = 0.1
    assert gi.surrounds(LAT, LON, [(LAT + d, LON), (LAT, LON + d), (LAT - d, LON), (LAT, LON - d)]) is True
    assert gi.surrounds(LAT, LON, [(LAT + d, LON), (LAT + d, LON + d), (LAT + 2 * d, LON - d)]) is False      # all to the north
    assert gi.surrounds(LAT, LON, [(LAT + d, LON), (LAT - d, LON)]) is False                                   # fewer than three


def test_idw_hand_value_and_exact_hit():
    assert gi.idw(0.0, 0.0, [(0.0, 0.1, 10.0), (0.0, 0.2, 20.0)], power=2) == pytest.approx(12.0)     # (4*10+20)/5: distances 1:2
    assert gi.idw(0.0, 0.0, [(0.0, 0.0, 7.0), (0.0, 0.2, 20.0)]) == 7.0


def test_interpolation_reports_its_evidence():
    ip = gi.interpolate_trend(LAT, LON, [gi.well_summary(w, AS_OF) for w in ring()])
    assert ip["n_wells"] == 4 and ip["surrounded"] is True and ip["loo_rmse"] is not None and ip["value"] == pytest.approx(-0.5, abs=0.02)
    assert ip["nearest_km"] == pytest.approx(11.1195 * math.cos(math.radians(29.961)), abs=0.02)   # 0.1 deg of longitude at 29.96N (east/west wells are nearer than north/south) and "no kriging" in gi.interpolate_trend.__doc__.lower()
    three = gi.interpolate_trend(LAT, LON, [gi.well_summary(w, AS_OF) for w in ring()[:3]])
    assert three["loo_rmse"] is None


# ---------------------------------------------------------------- tier policy
def test_tier1_needs_enough_wells_that_surround_the_area():
    r = gi.assess_groundwater(ring(), LAT, LON, AS_OF, target_aquifer=None)
    assert r["tier"] == 1 and r["scored"] is False and r["area_estimate"]["level_change_m_per_yr"] == pytest.approx(-0.5, abs=0.02)
    assert r["interpolation"]["n_wells"] == 4 and r["nearest_well_km"] == pytest.approx(11.1195 * math.cos(math.radians(29.961)), abs=0.02)   # 0.1 deg of longitude at 29.96N (east/west wells are nearer than north/south)
    assert any("NOT screened by aquifer" in n for n in r["notes"])


def test_single_nearby_well_is_never_representative():
    r = gi.assess_groundwater([well("A", LAT + 0.02, LON)], LAT, LON, AS_OF)
    assert r["tier"] == 2 and r["area_estimate"] is None and any("NOT representative" in l for l in r["limits"])


def test_enough_wells_but_not_surrounding_gives_no_area_value():
    d = 0.05
    ws = [well("A", LAT + d, LON), well("B", LAT + d, LON + d), well("C", LAT + 2 * d, LON - d)]
    r = gi.assess_groundwater(ws, LAT, LON, AS_OF)
    assert r["tier"] == 2 and r["area_estimate"] is None and any("do not surround" in n for n in r["notes"])


def test_wells_in_another_aquifer_are_excluded():
    ws = [dict(w, aquifer="alluvium-A") for w in ring()[:2]] + [dict(w, aquifer="hard-rock-B") for w in ring()[2:]]
    r = gi.assess_groundwater(ws, LAT, LON, AS_OF, target_aquifer="alluvium-A")
    assert r["wells_excluded_aquifer"] == 2 and r["wells_within_radius"] == 2 and r["tier"] == 2
    unknown = gi.assess_groundwater([dict(w, aquifer=None) for w in ring()], LAT, LON, AS_OF, target_aquifer="alluvium-A")
    assert unknown["wells_within_radius"] == 0 and unknown["tier"] == 4


def test_far_wells_are_not_used():
    far = [dict(w, lat=w["lat"] + 3.0) for w in ring()]       # about 330 km away
    r = gi.assess_groundwater(far, LAT, LON, AS_OF)
    assert r["wells_excluded_too_far"] == 4 and r["tier"] == 4


def test_tier3_is_regional_context_and_flags_stale_grace():
    r = gi.assess_groundwater([], LAT, LON, AS_OF, grace={"latest_date": "2024-09-30", "latest_anomaly_cm": -59.71, "slope_cm_per_year": 1.518})
    assert r["tier"] == 3 and r["grace"]["age_days"] == 794 and r["grace"]["stale"] is True and r["area_estimate"] is None
    fresh = gi.assess_groundwater(None, LAT, LON, AS_OF, grace={"latest_date": "2026-10-31"})
    assert fresh["tier"] == 3 and fresh["grace"]["stale"] is False


def test_tier4_when_nothing_exists():
    r = gi.assess_groundwater(None, LAT, LON, AS_OF)
    assert r["tier"] == 4 and r["area_estimate"] is None and "unavailable" in r["statement"]


def test_insufficient_wells_nearby_are_tier2_not_tier1():
    r = gi.assess_groundwater([dict(w, obs=w["obs"][-6:]) for w in ring()], LAT, LON, AS_OF)       # only 3 years each
    assert r["tier"] == 2 and r["wells_sufficient_and_current"] == 0


# ---------------------------------------------------------------- CSV ingest
def test_csv_loader_counts_bad_rows_and_never_zero_fills(tmp_path):
    p = tmp_path / "w.csv"
    p.write_text("code,la,lo,when,dtw,aq\nW1,29.9,76.4,2020-05-20,12.5,A\nW1,29.9,76.4,2020-11-12,,A\nW1,29.9,76.4,not-a-date,11.0,A\nW2,999,76.4,2020-05-20,9.0,B\nW2,29.8,76.5,2020-05-20,abc,B\nW2,29.8,76.5,2021-05-20,9.5,B\n", encoding="utf-8")
    wells, st = gi.load_observations_csv(str(p), {"well_id": "code", "lat": "la", "lon": "lo", "date": "when", "depth_m": "dtw", "aquifer": "aq"})
    assert st == {"rows": 6, "skipped_bad_depth": 2, "skipped_bad_date": 1, "skipped_bad_location": 1}
    by = {w["id"]: w for w in wells}
    assert [o["depth_m"] for o in by["W1"]["obs"]] == [12.5] and by["W2"]["obs"] == [{"date": "2021-05-20", "depth_m": 9.5}] and by["W1"]["aquifer"] == "A"


def test_minimum_wells_setting_is_enforced(monkeypatch):
    monkeypatch.setattr(cfg, "GW_MIN_WELLS", 5)
    r = gi.assess_groundwater(ring(), LAT, LON, AS_OF)       # four sufficient wells that surround the area, but five are required
    assert r["tier"] == 2 and r["interpolation"] is None and r["area_estimate"] is None
