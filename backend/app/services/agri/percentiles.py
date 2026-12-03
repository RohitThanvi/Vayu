"""percentiles.py - pure small-sample percentile maths for anomaly indicators (no Earth Engine, no scipy).

Why this exists: the v2 NDVI indicator turned a z-score into a percentile with the NORMAL cdf and then into a US Drought Monitor class. With n = 8 prior
years that is overconfident for two reasons: the mean and the standard deviation are themselves estimated from 8 points, and a *new* year's value has the
spread of the population PLUS the uncertainty of the estimated mean. The textbook answer for "where does a new observation fall, given n normal
observations" is the Student-t predictive distribution: t = (x - mean) / (s * sqrt(1 + 1/n)) with n - 1 degrees of freedom (e.g. Hahn & Meeker 1991,
Statistical Intervals, ch. 4). Both numbers are reported; neither replaces the other silently.
"""
import math
from typing import Any, Dict, Optional, Sequence


def normal_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def _betacf(a: float, b: float, x: float, max_iter: int = 400, eps: float = 3e-15) -> float:
    """Continued fraction for the incomplete beta function (modified Lentz; Numerical Recipes 6.4)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d; d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c; c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d; d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c; c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def regularized_incomplete_beta(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def student_t_cdf(t: float, df: float) -> float:
    if df <= 0:
        raise ValueError("degrees of freedom must be positive")
    if t == 0.0:
        return 0.5
    tail = 0.5 * regularized_incomplete_beta(df / 2.0, 0.5, df / (df + t * t))      # P(T > |t|)
    return 1.0 - tail if t > 0 else tail


def sample_mean_std(values: Sequence[float]) -> Optional[tuple]:
    vals = [float(v) for v in values if v is not None and math.isfinite(v)]
    if len(vals) < 2:
        return None
    m = sum(vals) / len(vals)
    return m, math.sqrt(sum((v - m) ** 2 for v in vals) / (len(vals) - 1)), len(vals)


def predictive_from_summary(current: Optional[float], mean: Optional[float], std: Optional[float], n: int, std_is_sample: bool = True) -> Dict[str, Any]:
    """Percentile of `current` against a normal history summarised by mean, std and n.

    std_is_sample=False means `std` was computed with divisor n (the pre-fix behaviour of baseline.py); it is converted with sqrt(n/(n-1)).
    Returns the original normal-cdf percentile AND the Student-t predictive one, the z used by each, and the smallest percentile an EMPIRICAL
    rank over n years could ever produce (100/(n+1)), so a reader can see which classes a record this short cannot resolve.
    """
    out: Dict[str, Any] = {"n": n, "basis_normal": "normal cdf of the sample z-score (what v2 reported)",
                           "basis_predictive": "Student-t predictive, n-1 dof, scale s*sqrt(1+1/n)",
                           "min_empirical_percentile": round(100.0 / (n + 1), 2) if n >= 1 else None}
    if current is None or mean is None or std is None or n < 3:
        return {**out, "percentile_normal": None, "percentile_predictive": None, "z_sample": None, "z_predictive": None, "reason": "need a current value and at least 3 prior years"}
    s = std if std_is_sample else std * math.sqrt(n / (n - 1.0))
    if not s or s <= 0:
        return {**out, "percentile_normal": None, "percentile_predictive": None, "z_sample": None, "z_predictive": None, "reason": "no year-to-year spread"}
    z = (current - mean) / s
    zp = (current - mean) / (s * math.sqrt(1.0 + 1.0 / n))
    return {**out, "sample_std": s, "z_sample": z, "z_predictive": zp, "df": n - 1,
            "percentile_normal": 100.0 * normal_cdf(z), "percentile_predictive": 100.0 * student_t_cdf(zp, n - 1), "reason": None}


def predictive_percentile(current: Optional[float], history: Sequence[float]) -> Dict[str, Any]:
    ms = sample_mean_std(history)
    if ms is None:
        return predictive_from_summary(current, None, None, len([h for h in history if h is not None]))
    return predictive_from_summary(current, ms[0], ms[1], ms[2], std_is_sample=True)
