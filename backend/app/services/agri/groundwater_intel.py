"""groundwater_intel.py - VAYU Groundwater Intelligence Engine (pure Python; no Earth Engine, no network).

Observed water levels from monitoring wells (CGWB / India-WRIS / state networks) are the primary groundwater evidence. GRACE is only regional context.
What is NOT done here: fetching the data (no verified public API was found; see docs/GROUNDWATER_DATA_SOURCES.md) and Sentinel-1 InSAR processing (needs
ASF HyP3 + MintPy outside this sandbox). A caller supplies well records, and optionally an InSAR result computed elsewhere.

Sign convention: observations are DEPTH TO WATER in metres below ground level. A larger depth means the water table is DEEPER. Everything reported as
`level_change` is the change in the water-table ELEVATION: level_change = -(depth_end - depth_start). 12 m -> 16 m is a level change of -4 m (a 4 m fall).
"""
import csv
import math
from datetime import date, datetime
from statistics import median
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from . import engine_config as cfg
from .percentiles import normal_cdf


# ------------------------------------------------------------------------------------------------------------------------ trend statistics
def depth_change_to_level_change(depth_start_m: float, depth_end_m: float) -> float:
    """Change in water-table elevation (m, + = rose) from two depths below ground level."""
    return -(depth_end_m - depth_start_m)


def theil_sen(xs: Sequence[float], ys: Sequence[float]) -> Optional[Dict[str, float]]:
    """Theil-Sen slope (median of pairwise slopes, Theil 1950 / Sen 1968); intercept = median(y) - slope*median(x). None for fewer than 2 distinct x."""
    slopes = [(ys[j] - ys[i]) / (xs[j] - xs[i]) for i in range(len(xs)) for j in range(i + 1, len(xs)) if xs[j] != xs[i]]
    if not slopes:
        return None
    sl = median(slopes)
    return {"slope": sl, "intercept": median(ys) - sl * median(xs), "n_pairs": len(slopes)}


def _mk_s_var(ys: Sequence[float]) -> Tuple[float, float]:
    n = len(ys)
    s = 0.0
    for i in range(n - 1):
        for j in range(i + 1, n):
            d = ys[j] - ys[i]
            s += (d > 0) - (d < 0)
    ties: Dict[float, int] = {}
    for v in ys:
        ties[v] = ties.get(v, 0) + 1
    var = (n * (n - 1) * (2 * n + 5) - sum(t * (t - 1) * (2 * t + 5) for t in ties.values() if t > 1)) / 18.0
    return s, var


def _mk_z(s: float, var: float) -> float:
    if var <= 0 or s == 0:
        return 0.0
    return (s - 1) / math.sqrt(var) if s > 0 else (s + 1) / math.sqrt(var)


def mann_kendall(ys: Sequence[float], alpha: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Mann-Kendall trend test (Mann 1945; Kendall 1975) with the tie correction and continuity correction. Needs at least 3 values. Two-sided p from the normal approximation."""
    a = cfg.GW_MK_ALPHA if alpha is None else alpha
    if len(ys) < 3:
        return None
    s, var = _mk_s_var(ys)
    z = _mk_z(s, var)
    p = 2.0 * (1.0 - normal_cdf(abs(z)))
    return {"S": s, "var_S": var, "z": z, "p": p, "n": len(ys), "trend": ("increasing" if z > 0 else "decreasing") if p < a else "no significant trend"}


def seasonal_mann_kendall(by_season: Dict[str, Dict[int, float]], alpha: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Seasonal Mann-Kendall (Hirsch, Slack & Smith 1982): S and Var(S) are summed over seasons, each season compared only with itself across years.
    Assumes the seasons are independent (no cross-season covariance term). Seasons with fewer than 3 years are skipped."""
    a = cfg.GW_MK_ALPHA if alpha is None else alpha
    s_tot = v_tot = 0.0
    used = []
    for name, series in by_season.items():
        ys = [series[y] for y in sorted(series)]
        if len(ys) < 3:
            continue
        s, v = _mk_s_var(ys); s_tot += s; v_tot += v; used.append(name)
    if not used:
        return None
    z = _mk_z(s_tot, v_tot); p = 2.0 * (1.0 - normal_cdf(abs(z)))
    return {"S": s_tot, "var_S": v_tot, "z": z, "p": p, "seasons_used": used, "trend": ("increasing" if z > 0 else "decreasing") if p < a else "no significant trend"}


# ------------------------------------------------------------------------------------------------------------------------ seasonal windows
def _to_date(d: Any) -> date:
    return d if isinstance(d, date) and not isinstance(d, datetime) else (d.date() if isinstance(d, datetime) else datetime.strptime(str(d)[:10], "%Y-%m-%d").date())


def seasonal_series(obs: Iterable[Dict[str, Any]], months: Tuple[int, ...]) -> Dict[int, float]:
    """year -> MEDIAN depth of the readings that fall in `months` of that year. One value per year, so repeated readings do not inflate the sample size,
    and every year is compared in the same part of the hydrological cycle."""
    bucket: Dict[int, List[float]] = {}
    for o in obs:
        d = _to_date(o["date"])
        v = o.get("depth_m")
        if v is None or not math.isfinite(v) or d.month not in months:
            continue
        bucket.setdefault(d.year, []).append(float(v))
    return {y: median(v) for y, v in bucket.items()}


def _trend_block(series: Dict[int, float]) -> Dict[str, Any]:
    """Theil-Sen + Mann-Kendall on one same-season annual series of DEPTHS. Positive depth slope = water table deepening."""
    years = sorted(series)
    ys = [series[y] for y in years]
    n = len(years)
    base = {"n_years": n, "first_year": years[0] if years else None, "last_year": years[-1] if years else None}
    if n < cfg.GW_MIN_YEARS_PROVISIONAL:
        return {**base, "status": "insufficient", "reason": f"{n} year(s) of readings in this season; at least {cfg.GW_MIN_YEARS_PROVISIONAL} needed for even a provisional slope"}
    ts = theil_sen([float(y) for y in years], ys)
    mk_ = mann_kendall(ys)
    out = {**base, "depth_slope_m_per_yr": ts["slope"], "level_change_m_per_yr": -ts["slope"], "mann_kendall_p": mk_["p"], "mann_kendall_z": mk_["z"], "mann_kendall_S": mk_["S"], "method": "Theil-Sen slope + Mann-Kendall test on annual same-season medians"}
    if n < cfg.GW_MIN_YEARS_TREND:
        return {**out, "status": "provisional", "direction": None, "reason": f"{n} years; {cfg.GW_MIN_YEARS_TREND} needed before a significance statement is made. Slope is indicative only."}
    significant = mk_["p"] < cfg.GW_MK_ALPHA
    direction = ("deepening" if ts["slope"] > 0 else "shallowing") if significant else "no significant trend"
    return {**out, "status": "sufficient", "direction": direction, "reason": None}


def well_summary(well: Dict[str, Any], as_of: Any) -> Dict[str, Any]:
    """Everything the engine can say about one well. Pure function of the well's records."""
    as_of_d = _to_date(as_of)
    obs = [o for o in well.get("obs", []) if o.get("depth_m") is not None and math.isfinite(o["depth_m"])]
    dates = sorted(_to_date(o["date"]) for o in obs)
    pre, post = seasonal_series(obs, tuple(cfg.GW_PRE_MONSOON_MONTHS)), seasonal_series(obs, tuple(cfg.GW_POST_MONSOON_MONTHS))
    out: Dict[str, Any] = {"well_id": well.get("id"), "lat": well.get("lat"), "lon": well.get("lon"), "aquifer": well.get("aquifer"), "datum": well.get("datum", "bgl"),
                           "n_obs": len(obs), "first_date": dates[0].isoformat() if dates else None, "last_date": dates[-1].isoformat() if dates else None,
                           "last_obs_age_days": (as_of_d - dates[-1]).days if dates else None, "pre_monsoon_depth_m": pre, "post_monsoon_depth_m": post}
    out["current"] = out["last_obs_age_days"] is not None and 0 <= out["last_obs_age_days"] <= cfg.GW_MAX_OBS_AGE_DAYS
    out["trend_post_monsoon"] = _trend_block(post)
    out["trend_pre_monsoon"] = _trend_block(pre)
    smk = seasonal_mann_kendall({"pre": pre, "post": post})
    out["seasonal_mann_kendall"] = smk
    rec = [{"year": y, "pre_m": pre[y], "post_m": post[y], "recovery_m": pre[y] - post[y]} for y in sorted(set(pre) & set(post))]
    out["recovery"] = rec        # recovery_m > 0: the post-monsoon water table is SHALLOWER than the pre-monsoon one (the aquifer recovered); <= 0 means no net recovery that year
    out["mean_recovery_m"] = (sum(r["recovery_m"] for r in rec) / len(rec)) if rec else None
    ys = sorted(post)
    out["year_on_year_post_monsoon"] = ({"from_year": ys[-2], "to_year": ys[-1], "level_change_m": depth_change_to_level_change(post[ys[-2]], post[ys[-1]])} if len(ys) >= 2 and ys[-1] - ys[-2] == 1 else None)
    vals = list(post.values())
    out["post_monsoon_variability_sd_m"] = (math.sqrt(sum((v - sum(vals) / len(vals)) ** 2 for v in vals) / (len(vals) - 1)) if len(vals) >= 2 else None)
    return out


# ------------------------------------------------------------------------------------------------------------------------ spatial representation
def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def _bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    return math.degrees(math.atan2(math.sin(dl) * math.cos(p2), math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl))) % 360.0


def surrounds(lat: float, lon: float, pts: Sequence[Tuple[float, float]]) -> bool:
    """True when the points lie around (lat, lon) in every direction: the largest gap between their bearings is under 180 degrees (the point is inside their hull)."""
    if len(pts) < 3:
        return False
    b = sorted(_bearing(lat, lon, a, c) for a, c in pts)
    gaps = [(b[(i + 1) % len(b)] - b[i]) % 360.0 for i in range(len(b))]
    return max(gaps) < 180.0


def idw(lat: float, lon: float, points: Sequence[Tuple[float, float, float]], power: Optional[float] = None) -> Optional[float]:
    """Inverse-distance-weighted value at (lat, lon) from (lat, lon, value) points. A point at distance ~0 returns its own value."""
    p = cfg.GW_IDW_POWER if power is None else power
    num = den = 0.0
    for a, c, v in points:
        d = haversine_km(lat, lon, a, c)
        if d < 1e-6:
            return v
        w = 1.0 / d ** p
        num += w * v; den += w
    return num / den if den else None


def interpolate_trend(lat: float, lon: float, wells: Sequence[Dict[str, Any]], value_key: str = "level_change_m_per_yr") -> Dict[str, Any]:
    """Area value from per-well trend values by IDW, with the evidence needed to judge it: wells used, nearest distance, whether the wells surround the point,
    the weighted spread of the well values and a leave-one-out error (4+ wells). IDW is a deterministic interpolator: there is NO kriging variance here."""
    pts = [(w["lat"], w["lon"], w["trend_post_monsoon"][value_key], w["well_id"]) for w in wells]
    n = len(pts)
    dists = sorted(haversine_km(lat, lon, a, c) for a, c, _, _ in pts)
    out: Dict[str, Any] = {"method": f"inverse-distance weighting, power {cfg.GW_IDW_POWER} (convention, not fitted)", "n_wells": n, "nearest_km": dists[0] if dists else None,
                           "farthest_km": dists[-1] if dists else None, "surrounded": surrounds(lat, lon, [(a, c) for a, c, _, _ in pts]), "value": None, "weighted_sd": None, "loo_rmse": None}
    if n == 0:
        return out
    val = idw(lat, lon, [(a, c, v) for a, c, v, _ in pts])
    out["value"] = val
    ws = [1.0 / max(haversine_km(lat, lon, a, c), 1e-6) ** cfg.GW_IDW_POWER for a, c, _, _ in pts]
    out["weighted_sd"] = math.sqrt(sum(w * (v - val) ** 2 for w, (_, _, v, _) in zip(ws, pts)) / sum(ws)) if n >= 2 else None
    if n >= 4:
        err = []
        for i, (a, c, v, _) in enumerate(pts):
            rest = [(x, y, z) for j, (x, y, z, _) in enumerate(pts) if j != i]
            est = idw(a, c, rest)
            if est is not None:
                err.append((est - v) ** 2)
        out["loo_rmse"] = math.sqrt(sum(err) / len(err)) if err else None
    return out


# ------------------------------------------------------------------------------------------------------------------------ tier policy
TIER_LABELS = {1: "Strong local evidence", 2: "Limited local evidence", 3: "Regional context only", 4: "No reliable groundwater evidence"}


def assess_groundwater(wells: Optional[Sequence[Dict[str, Any]]], lat: float, lon: float, as_of: Any, target_aquifer: Optional[str] = None,
                       grace: Optional[Dict[str, Any]] = None, insar: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Apply the tiered groundwater-data policy. Never produces a number the evidence does not support. `scored` is always False: no published class
    limits that turn a water-level trend into stress points were verified, so groundwater is reported next to the composite, not inside it."""
    as_of_d = _to_date(as_of)
    notes: List[str] = []
    summaries = [well_summary(w, as_of_d) for w in (wells or []) if w.get("lat") is not None and w.get("lon") is not None]
    for s in summaries:
        s["distance_km"] = haversine_km(lat, lon, s["lat"], s["lon"])
    in_radius = [s for s in summaries if s["distance_km"] <= cfg.GW_MAX_RADIUS_KM]
    excluded_far = len(summaries) - len(in_radius)
    excluded_aq = 0
    if target_aquifer:
        keep = [s for s in in_radius if s.get("aquifer") == target_aquifer]
        excluded_aq = len(in_radius) - len(keep)
        in_radius = keep
        if excluded_aq:
            notes.append(f"{excluded_aq} well(s) within {cfg.GW_MAX_RADIUS_KM:g} km excluded: not in aquifer '{target_aquifer}' or aquifer unknown.")
    else:
        notes.append("Aquifer of the area not supplied: wells were NOT screened by aquifer, so they may belong to different aquifer systems.")
    if any(s["datum"] != "bgl" for s in in_radius):
        notes.append("Some wells are referenced to the top of the well casing, not ground level; within-well changes and trends are unaffected, absolute depths are not comparable across wells.")
    sufficient = [s for s in in_radius if s["trend_post_monsoon"]["status"] == "sufficient" and s["current"]]
    base: Dict[str, Any] = {"scored": False, "wells_considered": len(summaries), "wells_within_radius": len(in_radius), "radius_km": cfg.GW_MAX_RADIUS_KM, "wells_excluded_too_far": excluded_far,
                            "wells_excluded_aquifer": excluded_aq, "wells_sufficient_and_current": len(sufficient), "nearest_well_km": min((s["distance_km"] for s in in_radius), default=None),
                            "wells": sorted(in_radius, key=lambda s: s["distance_km"]), "insar": insar or {"status": "not run"}, "notes": notes, "interpolation": None, "area_estimate": None}
    if len(sufficient) >= cfg.GW_MIN_WELLS:
        ip = interpolate_trend(lat, lon, sufficient)
        base["interpolation"] = ip
        rep = ip["surrounded"] and ip["nearest_km"] <= cfg.GW_MAX_RADIUS_KM
        if rep:
            base["area_estimate"] = {"level_change_m_per_yr": ip["value"], "uncertainty_weighted_sd_m_per_yr": ip["weighted_sd"], "loo_rmse_m_per_yr": ip["loo_rmse"], "basis": "post-monsoon, annual medians, Theil-Sen per well, IDW across wells"}
            return {**base, "tier": 1, "label": TIER_LABELS[1], "statement": f"Local groundwater-level trend estimated from {ip['n_wells']} monitoring wells (nearest {ip['nearest_km']:.1f} km) that surround the area.",
                    "limits": ["IDW gives no geostatistical variance; the spread and leave-one-out error shown are the only uncertainty measures.", "Well values describe the aquifer at the wells, not individual fields."]}
        notes.append("Wells have enough readings but do not surround the area: the value would be an extrapolation, so no area-wide estimate is given.")
    if in_radius:
        return {**base, "tier": 2, "label": TIER_LABELS[2], "statement": f"{len(in_radius)} monitoring well(s) within {cfg.GW_MAX_RADIUS_KM:g} km, of which {len(sufficient)} have a sufficient, current record. Well-level findings only; no area-wide value.",
                "limits": ["Sparse well coverage: a nearby well is NOT representative of the whole area.", "Provisional: read the per-well records, not an area average."]
                + ([] if insar else ["No InSAR corroboration was run."])}
    if grace and grace.get("latest_date"):
        age = (as_of_d - _to_date(grace["latest_date"])).days
        stale = age > cfg.GRACE_STALE_DAYS
        return {**base, "tier": 3, "label": TIER_LABELS[3], "statement": "No usable monitoring wells for this area. Only GRACE regional water-storage context (about 300 km) is available; it says nothing about local groundwater.",
                "grace": {"latest_date": grace["latest_date"], "age_days": age, "stale": stale, "latest_anomaly_cm": grace.get("latest_anomaly_cm"), "slope_cm_per_year": grace.get("slope_cm_per_year")},
                "limits": ["Regional (~300 km) signal: not a local groundwater measurement.", "Record is " + (f"STALE ({age} days before the assessment date)" if stale else f"{age} days old")]}
    return {**base, "tier": 4, "label": TIER_LABELS[4], "statement": "Groundwater trend unavailable: no monitoring wells and no regional storage record for this area and date.", "limits": ["Rainfall and soil moisture remain available as separate indicators and are not groundwater evidence."]}


# ------------------------------------------------------------------------------------------------------------------------ ingest
def load_observations_csv(path: str, mapping: Dict[str, str]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Read a long-format CSV of well readings into the well records assess_groundwater expects.

    `mapping` names the CSV columns: required well_id, lat, lon, date, depth_m; optional aquifer, datum. The real column names of the CGWB / India-WRIS exports
    have NOT been verified from a live download (no verified API), so nothing is assumed: the caller maps them. Rows with a blank or non-numeric value are
    counted in the returned stats and skipped, never zero-filled. Units are NOT converted: depth must already be metres below ground level.
    """
    wells: Dict[str, Dict[str, Any]] = {}
    stats = {"rows": 0, "skipped_bad_depth": 0, "skipped_bad_date": 0, "skipped_bad_location": 0}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            stats["rows"] += 1
            try:
                depth = float(row[mapping["depth_m"]])
                if not math.isfinite(depth):
                    raise ValueError
            except (ValueError, TypeError, KeyError):
                stats["skipped_bad_depth"] += 1; continue
            try:
                d = _to_date(row[mapping["date"]])
            except (ValueError, TypeError, KeyError):
                stats["skipped_bad_date"] += 1; continue
            try:
                lat, lon = float(row[mapping["lat"]]), float(row[mapping["lon"]])
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    raise ValueError
            except (ValueError, TypeError, KeyError):
                stats["skipped_bad_location"] += 1; continue
            wid = str(row[mapping["well_id"]])
            w = wells.setdefault(wid, {"id": wid, "lat": lat, "lon": lon, "aquifer": (row.get(mapping["aquifer"]) or None) if "aquifer" in mapping else None,
                                       "datum": (row.get(mapping["datum"]) or "bgl") if "datum" in mapping else "bgl", "obs": []})
            w["obs"].append({"date": d.isoformat(), "depth_m": depth})
    return list(wells.values()), stats
