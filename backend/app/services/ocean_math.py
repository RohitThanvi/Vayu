"""ocean_math.py - the pure arithmetic and wording of the Ocean productivity tool (no Earth Engine, no network), so it can be tested offline.

Earth Engine code in gee_remote_sensing.compute_ocean_productivity only produces per-window numbers and map layers; the plan of which windows to compare,
the seasonal-normal anomaly, the coverage judgement and the caveats all live here.

WHAT THE TOOL IS: indicators of ocean productivity (chlorophyll-a) and thermal contrast (sea-surface temperature) from MODIS-Aqua, with how unusual the
current window is for the same season in earlier years. It is NOT a fish locator and has not been validated against catch data. India's operational,
validated product is the INCOIS Potential Fishing Zone advisory (https://incois.gov.in/MarineFisheries/PfzAdvisory), which the tool points to.

Dataset facts below were read from the Earth Engine catalogue page for NASA/OCEANDATA/MODIS-Aqua/L3SMI (daily, 4616 m pixel, bands chlor_a in mg/m^3
and sst in degrees C, scale and offset already applied). The catalogue showed the series ending on 2025-11-30, so the end of the data is DISCOVERED AT RUN
TIME (not assumed) and reported.

Values marked ESTIMATE are design choices, not measurements or published thresholds.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from .agri import stress_math

OCEAN_COLLECTION = "NASA/OCEANDATA/MODIS-Aqua/L3SMI"
CHL_BAND = "chlor_a"          # mg/m^3
SST_BAND = "sst"              # degrees C
PIXEL_M = 4616                # catalogue: pixel size 4616 m, all bands

BASELINE_YEARS = 10           # ESTIMATE: how many earlier years the same-season normal looks back (the series starts in July 2002)
MAX_WINDOW_DAYS = 92          # ESTIMATE: longest window accepted; a longer one averages over more than a season and loses the meaning of "same season"
MIN_VALID_PIXELS = 4          # ESTIMATE: fewer valid 4.6 km pixels than this (about 85 km2) is not an area summary
LOW_COVERAGE_DAYS = 3         # ESTIMATE: median clear-sky days per pixel below this makes the window "thin" (cloud gaps dominate the composite)
FRONT_RADIUS_PIXELS = 1       # contrast = max - min of SST over a (2r+1) x (2r+1) pixel neighbourhood: 3 x 3 pixels, about 14 km
FRONT_TOP_SHARE = 0.10        # the "strongest contrast" overlay marks the top 10% of THIS AOI (relative; there is no absolute front threshold)

INCOIS_PFZ_URL = "https://incois.gov.in/MarineFisheries/PfzAdvisory"
OFFICIAL_ADVISORY = {
    "name": "INCOIS Potential Fishing Zone (PFZ) advisory",
    "url": INCOIS_PFZ_URL,
    "note": ("INCOIS issues the operational, validated fishing-zone advisories for the Indian coast. This tool is not a substitute: it shows ocean indicators "
             "and has not been validated against catch data."),
}


def _d(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d")


def iso_from_ms(ms: Any) -> Optional[str]:
    """Earth Engine times are milliseconds since the epoch; None stays None."""
    if ms is None:
        return None
    return datetime.utcfromtimestamp(float(ms) / 1000.0).strftime("%Y-%m-%d")


def plan_windows(start: str, end: str, first_date: Optional[str], last_date: Optional[str], years_back: int = BASELINE_YEARS) -> Dict[str, Any]:
    """Which windows to compare. `start`/`end` are inclusive 'YYYY-MM-DD'; first/last_date are the first and last day the product has data (or None if unknown).

    If the window runs past the end of the product it is cut there (`truncated`), and the earlier years are given a window of the SAME shortened length ending on the same
    calendar day, so the comparison stays like for like. An earlier year whose window starts before the product does gets None (not comparable).
    Raises ValueError if the window is longer than MAX_WINDOW_DAYS or lies entirely after the end of the product."""
    s, e = _d(start), _d(end)
    if e < s:
        raise ValueError(f"start_date {start} is after end_date {end}.")
    last = _d(last_date) if last_date else None
    first = _d(first_date) if first_date else None
    if last is not None and s > last:
        raise ValueError(f"The MODIS-Aqua ocean-colour product in Earth Engine has no data after {last_date}; the window starts on {start}. Pick a window on or before {last_date}.")
    effective_end = min(e, last) if last is not None else e
    days = (effective_end - s).days + 1
    if (e - s).days + 1 > MAX_WINDOW_DAYS:
        raise ValueError(f"Window is {(e - s).days + 1} days; at most {MAX_WINDOW_DAYS} are accepted so that 'the same season in earlier years' stays meaningful.")
    cur_start, cur_end_excl = stress_math.same_window_bounds(effective_end, effective_end.year, days)
    history: Dict[int, Optional[Tuple[str, str]]] = {}
    for y in range(effective_end.year - years_back, effective_end.year):
        ws, we = stress_math.same_window_bounds(effective_end, y, days)
        history[y] = None if (first is not None and _d(ws) < first) else (ws, we)
    return {
        "days": days, "effective_end": effective_end.strftime("%Y-%m-%d"), "truncated": effective_end < e,
        "current": (cur_start, cur_end_excl), "history": history,
    }


def _log10(v: Optional[float]) -> Optional[float]:
    return math.log10(v) if v is not None and v > 0 else None


def _rnd(v: Optional[float], nd: int) -> Optional[float]:
    return None if v is None else round(v, nd)


def chl_anomaly(current: Optional[float], history_by_year: Dict[int, Optional[float]]) -> Dict[str, Any]:
    """How unusual the window's chlorophyll-a (mg/m^3, AOI median) is against the same window in earlier years. Chlorophyll is close to log-normal, so the normal, spread and z-score
    are computed on log10 and reported as a ratio to normal. Missing or non-positive values count as no data, never as zero."""
    r = stress_math.seasonal_anomaly(_log10(current), {y: _log10(v) for y, v in history_by_year.items()})
    out = {"scale": "log10", "status": r["status"], "z_score": _rnd(r.get("z_score"), 2), "years_used": r["years_used"], "years_with_data": r["years_with_data"],
           "years_missing": r["years_missing"], "min_years_required": r["min_years_required"], "reason": r.get("reason")}
    if r.get("seasonal_normal") is not None:
        out["normal_median_mg_m3"] = _rnd(10 ** r["seasonal_normal"], 4)
        out["ratio_to_normal"] = _rnd(10 ** r["anomaly"], 3)
        out["pct_vs_normal"] = _rnd((10 ** r["anomaly"] - 1) * 100, 1)
    return out


def sst_anomaly(current: Optional[float], history_by_year: Dict[int, Optional[float]]) -> Dict[str, Any]:
    """Same, for sea-surface temperature (degrees C, AOI median): the anomaly is a plain difference in degrees C."""
    r = stress_math.seasonal_anomaly(current, history_by_year)
    out = {"status": r["status"], "z_score": _rnd(r.get("z_score"), 2), "years_used": r["years_used"], "years_with_data": r["years_with_data"],
           "years_missing": r["years_missing"], "min_years_required": r["min_years_required"], "reason": r.get("reason")}
    if r.get("seasonal_normal") is not None:
        out["normal_c"] = _rnd(r["seasonal_normal"], 2)
        out["anomaly_c"] = _rnd(r["anomaly"], 2)
    return out


def coverage_assessment(valid_pixels: int, median_valid_days: Optional[float], images: int) -> Dict[str, Any]:
    """'insufficient' (too few valid pixels to summarise), 'thin' (cloud gaps dominate) or 'ok', with the reason in words."""
    notes: List[str] = []
    if valid_pixels < MIN_VALID_PIXELS:
        notes.append(f"Only {valid_pixels} valid ocean pixel(s) (4.6 km each); at least {MIN_VALID_PIXELS} are needed for an area summary.")
        return {"level": "insufficient", "notes": notes}
    if median_valid_days is not None and median_valid_days < LOW_COVERAGE_DAYS:
        notes.append(f"A typical pixel has only {median_valid_days:g} clear-sky day(s) in this window (fewer than {LOW_COVERAGE_DAYS}): cloud gaps dominate, so treat the composite as rough.")
        return {"level": "thin", "notes": notes}
    return {"level": "ok", "notes": notes}


def build_caveats(coverage: Dict[str, Any], truncated: bool, last_date: Optional[str], chl: Dict[str, Any], sst: Dict[str, Any]) -> List[str]:
    """The fixed limits of the method plus whatever applies to this particular result."""
    c = [
        "INDICATORS ONLY, NOT A FISH LOCATOR: chlorophyll and temperature describe the ocean surface. Where fish are depends on species, depth, season, currents, oxygen and food-chain lags that this tool does not model, and it has not been validated against catch data.",
        f"For validated fishing-zone advisories use INCOIS ({INCOIS_PFZ_URL}); this tool does not replace them.",
        "Satellites see only the top layer of the water. Chlorophyll and temperature at depth, where many species live, are not measured.",
        "Resolution is 4.6 km: narrow fronts, small eddies and inshore features are blurred or missed, and pixels touching the coast can be contaminated by land and shallow-bottom effects.",
        "Cloud cover leaves gaps, especially in the monsoon; a composite is built only from clear-sky days and a missing pixel is not zero.",
        "The thermal-contrast layer is the largest SST difference within a 3 x 3 pixel neighbourhood (about 14 km). Strong contrast is where a temperature front may be; it is not proof of one, and no absolute front threshold is applied (the 'strongest contrast' overlay is relative to this AOI).",
        "Anomalies compare the same calendar window in earlier years (chlorophyll on a log scale). With few earlier years, or a series that has changed, 'normal' is only as good as that baseline.",
    ]
    if coverage.get("level") == "thin":
        c.append("This window is thin on clear-sky observations (see coverage); widen the window or the area.")
    if truncated and last_date:
        c.append(f"The window was cut at {last_date}, the last day the Earth Engine product has data; earlier years use the same shortened window.")
    for label, a in (("Chlorophyll", chl), ("Sea-surface temperature", sst)):
        if a.get("status") == "insufficient_data":
            c.append(f"{label} anomaly not computed: {a.get('reason')}.")
    return c
