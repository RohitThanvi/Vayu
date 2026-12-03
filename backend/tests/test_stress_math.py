"""Seasonal-normal arithmetic (finding F3). Pure maths with hand-computed expectations, plus the baseline wrapper driven through a stand-in for ee
(Earth Engine is NOT reachable from the dev sandbox, so the wrapper is MOCK-TESTED only: it checks our wiring, not Earth Engine)."""
import math
import sys
from datetime import datetime
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from app.services.agri import stress_math as sm, baseline, engine_config as cfg

HIST = {2021: 0.40, 2022: 0.45, 2023: 0.50, 2024: 0.55, 2025: 0.60}
# mean 0.50; squared deviations 0.01, 0.0025, 0, 0.0025, 0.01 -> sum 0.025; sample var 0.00625 (std 0.0790569), population var 0.005 (std 0.0707107)


def test_sample_std_matches_hand_value():
    assert sm.sample_std(list(HIST.values())) == pytest.approx(math.sqrt(0.00625))


def test_sample_std_needs_two_values():
    assert sm.sample_std([0.4]) is None and sm.sample_std([]) is None


def test_z_uses_sample_std_not_population():
    r = sm.seasonal_anomaly(0.39, HIST)
    assert r["z_score"] == pytest.approx(-0.11 / math.sqrt(0.00625))          # -1.3914
    assert r["z_score"] != pytest.approx(-0.11 / math.sqrt(0.005), abs=0.05)  # the old population value, -1.5556
    assert r["status"] == "below_normal"                                       # the old formula said well_below_normal here


def test_inflation_factor_is_sqrt_n_over_n_minus_1():
    r = sm.seasonal_anomaly(0.39, HIST)
    pop_z = -0.11 / math.sqrt(0.005)
    assert pop_z / r["z_score"] == pytest.approx(math.sqrt(5 / 4))            # ~1.118, the 12% in the brief


def test_missing_years_are_reported_and_not_used():
    r = sm.seasonal_anomaly(0.5, {2020: None, 2021: 0.4, 2022: 0.5, 2023: 0.6})
    assert r["years_used"] == 3 and r["years_missing"] == [2020] and r["years_with_data"] == [2021, 2022, 2023]


def test_too_few_years_gives_no_z_and_a_reason():
    r = sm.seasonal_anomaly(0.5, {2024: 0.4, 2025: 0.6, 2023: None})
    assert r["z_score"] is None and r["status"] == "insufficient_data" and "2 prior year" in r["reason"]


def test_min_years_boundary():
    h = {2023: 0.4, 2024: 0.5, 2025: 0.6}
    assert sm.seasonal_anomaly(0.5, h)["z_score"] is not None                 # exactly BASELINE_MIN_YEARS (3)
    assert sm.seasonal_anomaly(0.5, h, min_years=4)["z_score"] is None


def test_zero_spread_gives_no_z():
    r = sm.seasonal_anomaly(0.3, {2023: 0.5, 2024: 0.5, 2025: 0.5})
    assert r["z_score"] is None and "spread" in r["reason"]


def test_no_current_value_is_not_a_number():
    r = sm.seasonal_anomaly(None, HIST)
    assert r["z_score"] is None and r["status"] == "insufficient_data"


@pytest.mark.parametrize("z,want", [(-1.5, "well_below_normal"), (-1.4999, "below_normal"), (-0.5, "below_normal"), (-0.4999, "normal"), (0.4999, "normal"), (0.5, "above_normal"), (1.5, "well_above_normal"), (None, "insufficient_data")])
def test_status_boundaries(z, want):
    assert sm.status_from_z(z) == want


# ---- baseline wrapper through a stand-in ee
class _Date(str):
    pass


class FakeEE:
    """ImageCollection(...).filterBounds().filterDate(start, end).map(f) -> .size().getInfo(), .map(f).median().reduceRegion(...).getInfo() -> {'nd': value of that window's YEAR}."""
    def __init__(self, by_year):
        self.by_year = by_year
        self.windows = []
        outer = self

        class Col:
            def __init__(s, year=None): s.year = year
            def filterBounds(s, _): return s
            def filterDate(s, start, end):
                outer.windows.append((str(start), str(end)))
                return Col(int(str(start)[:4]))
            def map(s, f): return s
            def size(s): return Info(0 if outer.by_year.get(s.year) is None else 5)
            def median(s): return Img(s.year)
        class Img:
            def __init__(s, y): s.y = y
            def reduceRegion(s, **kw): return Info({"nd": outer.by_year.get(s.y)})
        class Info:
            def __init__(s, v): s.v = v
            def getInfo(s): return s.v
        self.ImageCollection = lambda _id: Col()
        self.Date = _Date
        self.Reducer = type("R", (), {"mean": staticmethod(lambda: "mean")})
        self.Geometry = object


def run_baseline(monkeypatch, by_year, **kw):
    fake = FakeEE(by_year)
    run_baseline.last_fake = fake
    monkeypatch.setattr(baseline, "ee", fake)
    monkeypatch.setattr(baseline, "_polygon_geometry", lambda aoi: "region")
    monkeypatch.setattr(baseline, "_cap_end_date", lambda d: _Date(d))
    monkeypatch.setattr(baseline, "_mask_s2_clouds", lambda i: i)
    return baseline.compute_seasonal_baseline({}, as_of="2026-11-01", **kw)


def test_baseline_wrapper_uses_sample_std_and_reports_years(monkeypatch):
    by_year = {2026: 0.39, 2025: 0.40, 2024: 0.45, 2023: 0.50, 2022: 0.55, 2021: 0.60}
    r = run_baseline(monkeypatch, by_year, years_back=5)
    assert r["z_score"] == pytest.approx(-1.39, abs=0.01) and r["status"] == "below_normal"
    assert r["years_used"] == 5 and r["years_missing"] == [] and r["std_method"] == "sample (n-1)"
    assert r["seasonal_std_ndvi"] == pytest.approx(0.0791, abs=1e-4)


def test_baseline_wrapper_year_without_imagery_is_missing_not_zero(monkeypatch):
    by_year = {2026: 0.39, 2025: 0.40, 2024: 0.45, 2023: 0.50, 2022: None, 2021: None}
    r = run_baseline(monkeypatch, by_year, years_back=5)
    assert r["years_used"] == 3 and r["years_missing"] == [2021, 2022]


def test_baseline_wrapper_insufficient_history_has_no_z(monkeypatch):
    r = run_baseline(monkeypatch, {2026: 0.39, 2025: 0.4, 2024: 0.5}, years_back=5)
    assert r["z_score"] is None and r["status"] == "insufficient_data" and r["reason"]


def test_baseline_wrapper_leap_day_does_not_crash(monkeypatch):
    monkeypatch.setattr(baseline, "ee", FakeEE({y: 0.4 + 0.01 * (y % 5) for y in range(2015, 2030)}))
    monkeypatch.setattr(baseline, "_polygon_geometry", lambda aoi: "region")
    monkeypatch.setattr(baseline, "_cap_end_date", lambda d: _Date(d))
    monkeypatch.setattr(baseline, "_mask_s2_clouds", lambda i: i)
    r = baseline.compute_seasonal_baseline({}, as_of="2024-02-29", years_back=3)
    assert r["years_used"] == 3


def test_every_year_uses_the_same_length_and_calendar_window(monkeypatch):
    """Finding: prior years used a 30-day centred window while the current year's was cut at today to 15 days; a rising-NDVI season then biased the anomaly."""
    run_baseline(monkeypatch, {y: 0.4 for y in range(2018, 2027)}, years_back=5, window_days=15)
    wins = run_baseline.last_fake.windows
    assert len(wins) == 6                                                   # current year + 5 prior years, one window each
    d = lambda t: datetime.strptime(t, "%Y-%m-%d")
    assert {(d(e) - d(s)).days for s, e in wins} == {15}                    # identical length in every year
    assert {(d(s).month, d(s).day, d(e).month, d(e).day) for s, e in wins} == {(10, 18, 11, 2)}   # identical calendar days: 18 Oct .. 1 Nov inclusive (as_of 2026-11-01)
    assert sorted(int(s[:4]) for s, _ in wins) == [2021, 2022, 2023, 2024, 2025, 2026]


def test_same_window_bounds_hand_values():
    assert sm.same_window_bounds(datetime(2026, 12, 3), 2026, 15) == ("2026-11-19", "2026-12-04")      # 15 days: 19 Nov .. 3 Dec inclusive
    assert sm.same_window_bounds(datetime(2026, 12, 3), 2023, 15) == ("2023-11-19", "2023-12-04")


def test_same_window_bounds_leap_day():
    assert sm.same_window_bounds(datetime(2024, 2, 29), 2023, 10) == ("2023-02-19", "2023-03-01")
