"""Small-sample percentile maths. Expected values come from scipy.stats and the report's own numbers, computed independently and hard-coded here
(scipy is NOT a dependency of the app)."""
import math
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from app.services.agri import percentiles as pc
from app.services.agri.risk_assessment import usdm_class


@pytest.mark.parametrize("t,df,want", [(-2.0, 7, 0.042809664281488025), (-0.5, 7, 0.3162035678446422), (1.3, 4, 0.868274201764388), (-2.5, 29, 0.009162672169213043)])
def test_student_t_cdf_matches_scipy(t, df, want):
    assert pc.student_t_cdf(t, df) == pytest.approx(want, abs=1e-10)


def test_t_cdf_symmetry_and_median():
    assert pc.student_t_cdf(0, 5) == 0.5
    assert pc.student_t_cdf(-1.7, 9) + pc.student_t_cdf(1.7, 9) == pytest.approx(1.0, abs=1e-12)


def test_t_approaches_normal_for_large_df():
    assert pc.student_t_cdf(-1.96, 100000) == pytest.approx(pc.normal_cdf(-1.96), abs=1e-5)


def test_normal_cdf_known_value():
    assert pc.normal_cdf(-1.6448536269514722) == pytest.approx(0.05, abs=1e-9)


def test_report_case_changes_usdm_class():
    """The PDF: current 0.3024, normal 0.4163 +/- 0.0499 over 8 years. The 0.0499 was a population std (divisor n), so the sample std is 0.0499*sqrt(8/7)."""
    r = pc.predictive_from_summary(0.3024, 0.4163, 0.0499, 8, std_is_sample=False)
    assert r["z_sample"] == pytest.approx(-2.1351441701, abs=1e-6)
    assert r["percentile_normal"] == pytest.approx(1.63746178, abs=1e-5)         # what the report's method gives with the corrected std: D4
    assert r["percentile_predictive"] == pytest.approx(4.19945621, abs=1e-5)     # the predictive distribution for n = 8: D3
    assert usdm_class(r["percentile_normal"])[1] == "D4 exceptional"
    assert usdm_class(r["percentile_predictive"])[1] == "D3 extreme"
    assert r["min_empirical_percentile"] == pytest.approx(11.11, abs=0.01)


def test_history_list_matches_scipy_numbers():
    r = pc.predictive_percentile(0.30, [0.40, 0.45, 0.50, 0.55, 0.60, 0.42, 0.52, 0.47])
    assert r["sample_std"] == pytest.approx(0.06728139203587954, abs=1e-12)
    assert r["percentile_normal"] == pytest.approx(0.25128496697, abs=1e-8)
    assert r["percentile_predictive"] == pytest.approx(1.65922976, abs=1e-6)


def test_predictive_is_always_less_extreme_than_normal_for_a_low_value():
    for cur in (0.2, 0.3, 0.35):
        r = pc.predictive_percentile(cur, [0.40, 0.45, 0.50, 0.55, 0.60, 0.42])
        assert r["percentile_predictive"] > r["percentile_normal"]


def test_population_flag_changes_the_result():
    a = pc.predictive_from_summary(0.3, 0.5, 0.05, 6, std_is_sample=True)
    b = pc.predictive_from_summary(0.3, 0.5, 0.05, 6, std_is_sample=False)
    assert b["sample_std"] == pytest.approx(0.05 * math.sqrt(6 / 5)) and a["sample_std"] == 0.05 and a["z_sample"] != b["z_sample"]


def test_too_few_years_or_no_spread_gives_none_with_reason():
    assert pc.predictive_percentile(0.3, [0.4, 0.5])["percentile_predictive"] is None
    assert pc.predictive_percentile(0.3, [0.5, 0.5, 0.5])["reason"] == "no year-to-year spread"
    assert pc.predictive_percentile(None, [0.4, 0.5, 0.6])["percentile_predictive"] is None


@pytest.mark.parametrize("t,df,want", [(-60, 7, 4.688800329164507e-11), (-300, 1, 0.0010610290242204857), (-8, 3, 0.002038288793892733), (25, 2, 0.9992019148942949)])
def test_t_cdf_extreme_tails_match_scipy(t, df, want):
    """Extreme tails need the branch switch in the incomplete beta; without it the value is wrong or even negative."""
    got = pc.student_t_cdf(t, df)
    assert got >= 0.0 and got == pytest.approx(want, rel=1e-6)
