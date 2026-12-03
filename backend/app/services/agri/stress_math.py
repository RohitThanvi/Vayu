"""stress_math.py - the pure arithmetic of the seasonal-normal anomaly (no Earth Engine, no network), so it can be tested offline.

Earth Engine code elsewhere only produces the per-year window values; everything that turns them into a z-score and a status lives here.
"""
import math
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence

from . import engine_config as cfg

Z_WELL_BELOW, Z_BELOW = -1.5, -0.5     # class limits kept from the earlier baseline.py (conventions; not fitted)


def sample_std(values: Sequence[float]) -> Optional[float]:
    """Sample standard deviation (divisor n-1). None for fewer than 2 values."""
    vals = [float(v) for v in values if v is not None and not math.isnan(v)]
    n = len(vals)
    if n < 2:
        return None
    m = sum(vals) / n
    return math.sqrt(sum((x - m) ** 2 for x in vals) / (n - 1))


def status_from_z(z: Optional[float]) -> str:
    if z is None:
        return "insufficient_data"
    if z <= Z_WELL_BELOW:
        return "well_below_normal"
    if z <= Z_BELOW:
        return "below_normal"
    if z >= -Z_WELL_BELOW:
        return "well_above_normal"
    if z >= -Z_BELOW:
        return "above_normal"
    return "normal"


def seasonal_anomaly(current: Optional[float], history_by_year: Dict[int, Optional[float]], min_years: Optional[int] = None) -> Dict[str, Any]:
    """Compare `current` with the same-window values of earlier years.

    history_by_year maps year -> window value, or None where that year had no usable imagery. Returns the normal, sample std, z-score,
    years used AND the years that had no data, so the output says how thin the baseline is. Fewer than `min_years` usable years, a missing
    current value, or zero spread -> z_score None with a `reason`; never a guessed number.
    """
    need = cfg.BASELINE_MIN_YEARS if min_years is None else min_years
    used = {y: float(v) for y, v in history_by_year.items() if v is not None}
    missing = sorted(y for y, v in history_by_year.items() if v is None)
    out: Dict[str, Any] = {"years_used": len(used), "years_with_data": sorted(used), "years_missing": missing, "min_years_required": need, "std_method": "sample (n-1)"}
    if current is None:
        return {**out, "z_score": None, "status": "insufficient_data", "reason": "no usable imagery in the current window"}
    if len(used) < need:
        return {**out, "z_score": None, "status": "insufficient_data", "reason": f"only {len(used)} prior year(s) with data; at least {need} needed for a seasonal normal"}
    vals: List[float] = list(used.values())
    mean = sum(vals) / len(vals)
    std = sample_std(vals)
    anomaly = current - mean
    out.update({"seasonal_normal": mean, "seasonal_std": std, "anomaly": anomaly, "anomaly_pct": (anomaly / mean * 100) if mean else None})
    if not std:      # None or exactly 0: identical years carry no spread to scale against
        return {**out, "z_score": None, "status": "insufficient_data", "reason": "no year-to-year spread in the baseline, so a z-score is undefined"}
    z = anomaly / std
    return {**out, "z_score": z, "status": status_from_z(z)}


def same_window_bounds(as_of: datetime, year: int, window_days: int) -> tuple:
    """(start, end_exclusive) as 'YYYY-MM-DD' for the SAME trailing window in `year`: the `window_days` days up to and including that year's as_of calendar day.

    Every year, including the current one, gets a window of identical length ending on the same calendar day, so the anomaly compares like with like.
    The earlier code used as_of +- window_days for prior years but the current year's end was cut at today, giving a 15-day trailing window against
    30-day centred windows: in a season where NDVI is rising (rice -> wheat in NW India in early December) that made the normal too high.
    """
    try:
        day = as_of.replace(year=year)
    except ValueError:      # 29 February in a non-leap year
        day = as_of.replace(year=year, day=28)
    return (day - timedelta(days=window_days - 1)).strftime("%Y-%m-%d"), (day + timedelta(days=1)).strftime("%Y-%m-%d")
