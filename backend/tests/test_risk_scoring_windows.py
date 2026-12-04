"""Findings (Jodhpur / Haryana reports): (1) NDDI start, end and change were identical in every report because the score and the trend passed a start date exactly
365 days before the end date, so both internal one-year composites were the SAME window; (2) 'declining soil moisture' was printed whenever the soil sub-score
exceeded 40, even when moisture had risen. Earth Engine calls are replaced by recorders; this tests OUR date handling and wording, not Earth Engine."""
import sys
from datetime import datetime, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from app.services.agri import risk_scoring as rs

END = "2026-12-03"
D = lambda t: datetime.strptime(t, "%Y-%m-%d")


def install(monkeypatch, drought=None, veg=None, moist=None):
    calls = {"drought": [], "veg": [], "moist": []}

    def rec(name, metrics):
        def f(aoi, start_date, end_date):
            calls[name].append((start_date, end_date))
            return {"metrics": dict(metrics)}
        return f
    monkeypatch.setattr(rs, "compute_drought_index", rec("drought", drought or {"drought_pct_of_assessed": 98.5, "assessed_area_pct": 65.4, "drought_affected_pct": 64.4}))
    monkeypatch.setattr(rs, "compute_vegetation_change", rec("veg", veg or {"loss_pct": 10.0}))
    monkeypatch.setattr(rs, "compute_soil_moisture", rec("moist", moist or {"data_available": True, "moisture_change": 0.013, "dry_stress_pct": 100.0}))
    return calls


def test_two_year_start_hand_value():
    assert rs.two_year_start(D(END)) == "2024-12-03" and rs.two_year_start(D("2025-03-01")) == "2023-03-01"


def test_two_year_start_leap_day_and_exact_adjacency():
    assert rs.two_year_start(D("2024-02-29")) == "2022-02-28"
    for end in ("2026-12-03", "2025-03-01", "2028-02-29", "2024-03-01"):
        e = D(end)
        s = D(rs.two_year_start(e))
        plus_one_year = s.replace(year=s.year + 1)
        minus_one_year = e.replace(year=e.year - 1) if not (e.month == 2 and e.day == 29) else e.replace(year=e.year - 1, day=28)
        assert plus_one_year == minus_one_year, end         # the two internal composites meet exactly: no overlap, no gap


def test_score_gives_the_drought_index_two_distinct_years(monkeypatch):
    calls = install(monkeypatch)
    rs.compute_risk_score({}, as_of=END)
    (s, e), = calls["drought"]
    assert e == END and (D(e) - D(s)).days >= 730          # start composite [s, s+1y] and end composite [e-1y, e] cannot overlap
    assert calls["veg"] == calls["drought"]                # same convention as the vegetation call, which was already right


def test_trend_gives_every_checkpoint_two_distinct_years(monkeypatch):
    calls = install(monkeypatch)
    out = rs.compute_drought_trend({}, as_of=END, checkpoints=5, interval_days=30)
    assert len(calls["drought"]) == 5
    for s, e in calls["drought"]:
        assert (D(e) - D(s)).days >= 730
    assert sorted(D(e) for _, e in calls["drought"]) == sorted(D(END) - timedelta(days=30 * i) for i in range(5))
    assert len(out) == 5


def test_score_numbers_are_unchanged_by_the_window_fix(monkeypatch):
    """Jodhpur report: 0.40 x 98.5 + 0.35 x 10 + 0.25 x 50 = 55.4, High. The fix changes only the displayed NDDI start/end/change, not the score."""
    install(monkeypatch)
    r = rs.compute_risk_score({}, as_of=END)
    assert r["risk_score"] == 55.4 and r["band"] == "high" and r["sub_scores"]["moisture_deficit"] == 50.0 and r["sub_scores"]["drought"] == 98.5


# ---------------------------------------------------------------- wording
def explain(moist_sub, **moist):
    return rs._explain(55.4, "high", {"drought": 98.5, "vegetation_loss": 10, "moisture_deficit": moist_sub}, {}, {}, moist)


def test_rising_moisture_is_not_called_declining():
    r = explain(50.0, moisture_change=0.013, dry_stress_pct=100.0)
    assert "declining" not in r and "persistently low soil moisture (100% of the area in dry stress, no fall over the period)" in r


def test_a_real_fall_is_still_called_declining():
    assert "declining soil moisture" in explain(60.0, moisture_change=-0.02, dry_stress_pct=40.0)


def test_unknown_change_is_not_called_declining():
    r = explain(55.0, moisture_change=None, dry_stress_pct=None)
    assert "declining" not in r and "persistently low soil moisture (no fall over the period)" in r


def test_zero_change_is_not_a_decline():
    assert "declining" not in explain(50.0, moisture_change=0.0, dry_stress_pct=100.0)


def test_low_moisture_subscore_adds_no_moisture_phrase():
    r = explain(30.0, moisture_change=-0.05, dry_stress_pct=10.0)
    assert "declining" not in r and "persistently" not in r


def test_full_report_reason_for_the_jodhpur_inputs(monkeypatch):
    install(monkeypatch)
    r = rs.compute_risk_score({}, as_of=END)["reason"]
    assert "elevated drought stress" in r and "persistently low soil moisture" in r and "declining" not in r
