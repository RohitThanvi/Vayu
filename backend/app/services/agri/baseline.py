"""
baseline.py — multi-year historical NDVI baseline and seasonal-normal
comparison for any AOI.

Answers "is this year's vegetation condition normal for this time of year
here" rather than just "what does it look like right now" — a condition
snapshot alone can't tell you if what you're seeing is a real anomaly.

Generalized: works for any polygon and any date range; "years_back" and
"window_days" are parameters, not hardcoded to a crop calendar.
"""

import logging
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

import ee

from ..gee_client import _polygon_geometry, _mask_s2_clouds, _cap_end_date
from . import stress_math

logger = logging.getLogger(__name__)


def compute_seasonal_baseline(aoi: Dict[str, Any], as_of: str = None,
                               years_back: int = 5, window_days: int = 15) -> Dict[str, Any]:
    """
    Compares the current NDVI (median composite over the `window_days` days up to
    `as_of`) with the same trailing window, same length and same calendar days, in each
    of the previous `years_back` years: a seasonal-normal comparison, not a rolling
    year-over-year diff. Windows are built by stress_math.same_window_bounds.
    """
    as_of = as_of or datetime.utcnow().strftime("%Y-%m-%d")
    as_of_dt = datetime.strptime(as_of, "%Y-%m-%d")
    region = _polygon_geometry(aoi)

    def ndvi_for_window(year: int) -> Optional[float]:
        w0, w1 = stress_math.same_window_bounds(as_of_dt, year, window_days)
        start = ee.Date(w0)
        end = _cap_end_date(w1)      # only ever bites for the current year (no imagery after today); the window length is already identical
        col = (
            ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
            .filterBounds(region)
            .filterDate(start, end)
            .map(_mask_s2_clouds)
        )
        if col.size().getInfo() == 0:
            return None
        # MEDIAN of the per-image NDVI (robust to residual cloud/shadow outliers), where this used to be the mean.
        ndvi = col.map(lambda img: img.normalizedDifference(["B8", "B4"])).median()
        stats = ndvi.reduceRegion(reducer=ee.Reducer.mean(), geometry=region, scale=30, maxPixels=1e9).getInfo()
        return stats.get("nd")

    current = ndvi_for_window(as_of_dt.year)
    history = {as_of_dt.year - y: ndvi_for_window(as_of_dt.year - y) for y in range(1, years_back + 1)}

    r = stress_math.seasonal_anomaly(current, history)
    rnd = lambda v, k: round(v, k) if v is not None else None
    return {
        "current_ndvi": rnd(current, 4),
        "seasonal_normal_ndvi": rnd(r.get("seasonal_normal"), 4),
        "seasonal_std_ndvi": rnd(r.get("seasonal_std"), 4),
        "anomaly": rnd(r.get("anomaly"), 4),
        "anomaly_pct": rnd(r.get("anomaly_pct"), 2),
        "z_score": rnd(r["z_score"], 2),
        "years_used": r["years_used"],
        "years_with_data": r["years_with_data"],
        "years_missing": r["years_missing"],
        "min_years_required": r["min_years_required"],
        "std_method": r["std_method"],
        "status": r["status"],
        "reason": r.get("reason"),
        "as_of": as_of,
        "window_days": window_days,
    }
