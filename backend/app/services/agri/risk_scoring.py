"""
risk_scoring.py — composite agricultural risk score for any AOI.

This is the Tier-1 differentiator: instead of raw NDVI/soil-moisture/drought
numbers (a "condition snapshot"), this turns them into one 0-100 risk score
+ a confidence value + a plain-language reason — something a farmer or
officer can act on without interpreting satellite indices themselves.

Deliberately generalized:
- Works on ANY polygon (a hand-drawn AOI, a searched place boundary, a
  saved watchlist region) — no hardcoded district or crop.
- Crop is an optional label for display only; the scoring itself is
  crop-agnostic (vegetation stress / drought / moisture deficit apply to
  any planted land). A future version could add crop-specific thresholds,
  but a generalized baseline is more broadly useful today.

Built entirely on gee_client functions that already exist in this codebase
(compute_vegetation_change, compute_drought_index, compute_soil_moisture)
rather than reimplementing satellite analysis.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from ..gee_client import compute_vegetation_change, compute_drought_index, compute_soil_moisture
from . import db

logger = logging.getLogger(__name__)

# Weights for the composite score. Drought stress and vegetation loss matter
# most for "is this land in trouble right now"; moisture deficit compounds it.
WEIGHTS = {
    "drought": 0.40,
    "vegetation_loss": 0.35,
    "moisture_deficit": 0.25,
}


def two_year_start(end_dt: datetime) -> str:
    """Start date to pass to compute_vegetation_change / compute_drought_index so their TWO internal one-year composites are distinct.

    Both functions build start composite = [start, start + 1 year] and end composite = [end - 1 year, end]. With start = end - 365 days those two windows are the
    SAME window, so the 'start', 'end' and 'change' they report are identical by construction (change is exactly 0 every time). Starting 730 days back makes them
    adjacent, different years. The vegetation call was fixed this way earlier (with 730 days; now two calendar years); the drought call (score and trend) was not, so NDDI start/end/change never compared anything.
    """
    try:
        start = end_dt.replace(year=end_dt.year - 2)
    except ValueError:       # 29 February
        start = end_dt.replace(year=end_dt.year - 2, day=28)
    return start.strftime("%Y-%m-%d")      # two CALENDAR years back, so [start, start+1y] and [end-1y, end] are exactly adjacent (730 days back would overlap by a day across a leap day)


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


# Below this share of the AOI where NDDI could be computed at all (the rest is bare soil, water, cloud), a drought share is not representative of the AOI: report "not assessed" instead of a diluted number.
# A convention of this platform, not a published limit.
MIN_ASSESSED_PCT = 20.0


def _drought_subscore(drought_metrics: Dict[str, Any]) -> Optional[float]:
    """0-100: share of the ASSESSABLE area under drought stress (NDDI > 0.5). None when too little of the AOI could be assessed (see MIN_ASSESSED_PCT), so a mostly-barren or cloud-covered AOI is "not assessed"
    rather than "no drought". Falls back to the share of the whole AOI when the assessed-area figures are absent (older results), and to a raw km2 estimate only if the AOI-area computation itself failed."""
    assessed = drought_metrics.get("assessed_area_pct")
    if assessed is not None and assessed < MIN_ASSESSED_PCT:
        return None
    of_assessed = drought_metrics.get("drought_pct_of_assessed")
    if of_assessed is not None:
        return _clamp(of_assessed)
    affected = drought_metrics.get("drought_affected_pct")
    if affected is not None:
        return _clamp(affected)
    affected_km2 = drought_metrics.get("drought_affected_km2", 0) or 0
    logger.warning("risk_scoring: drought_affected_pct missing, falling back to un-normalized km² estimate")
    return _clamp(min(affected_km2, 50) * 2) if affected_km2 else 0.0


def _vegetation_subscore(veg_metrics: Dict[str, Any]) -> float:
    """0-100: vegetation loss as a share of the initial vegetated area."""
    loss_pct = veg_metrics.get("loss_pct", 0) or 0
    return _clamp(loss_pct)


def _moisture_subscore(moisture_metrics: Dict[str, Any]) -> Optional[float]:
    """0-100: how far soil moisture has dropped, and how dry the end state is.
    Uses dry_stress_pct (area-normalized against the AOI's own total area)
    whenever available; only falls back to a raw, non-normalized km²-based
    estimate if the AOI-area computation itself failed. Returns None (not 0)
    when SMAP had no real coverage for this AOI/window — a missing reading
    must never look identical to a verified low-risk one."""
    if not moisture_metrics.get("data_available", True):
        return None
    change = moisture_metrics.get("moisture_change", 0) or 0
    dry_pct = moisture_metrics.get("dry_stress_pct")
    dry_km2 = moisture_metrics.get("dry_stress_area_km2")
    if dry_pct is None and dry_km2 is None:
        return None
    drop_component = _clamp(max(0, -change) * 500)  # moisture is a small fraction (m3/m3)
    if dry_pct is not None:
        dry_component = _clamp(dry_pct)
    else:
        logger.warning("risk_scoring: dry_stress_pct missing, falling back to un-normalized km² estimate")
        dry_component = _clamp(min(dry_km2, 50) * 2)
    return _clamp((drop_component + dry_component) / 2)


def compute_risk_score(aoi: Dict[str, Any], as_of: Optional[str] = None,
                        region_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Compute a composite 0-100 risk score for an AOI, comparing the last 3
    months against the prior period (matches the existing gee_client
    start/end-period convention used elsewhere in this codebase).

    Returns: score, band (low/moderate/high/severe), confidence, plain-
    language reason, and the underlying sub-metrics for transparency
    (explainability + audit trail, per the ground-truth/trust requirements).
    """
    end_date = as_of or datetime.utcnow().strftime("%Y-%m-%d")
    end_dt = datetime.strptime(end_date, "%Y-%m-%d")
    start_date = (end_dt - timedelta(days=365)).strftime("%Y-%m-%d")

    # compute_vegetation_change expands whatever start_date/end_date it's
    # given into two full-year composite windows internally:
    #   start composite = [start_date, start_date + 1yr]
    #   end composite   = [end_date - 1yr, end_date]
    # Passing a start_date exactly 365 days before end_date (as above) makes
    # start_date + 1yr == end_date and end_date - 1yr == start_date — BOTH
    # internal windows collapse to the identical [start_date, end_date]
    # range. Since median() composites are deterministic, start/end
    # vegetation masks come out pixel-for-pixel identical, so loss and gain
    # are mathematically guaranteed to compute to exactly zero every time,
    # for every region — this was the real cause of "vegetation loss is
    # always 0.0", not a data-availability issue. Using a start_date 2
    # years back (only for this call) makes the two internal windows land
    # on genuinely distinct, adjacent 1-year periods instead.
    veg_start_date = two_year_start(end_dt)

    # These three GEE calls are fully independent — each builds its own
    # ee.Image/ee.Geometry locally and shares no mutable state with the
    # others — so they're run concurrently rather than one after another.
    # Each is a network-bound round trip to Earth Engine's servers
    # (reduceRegion + area calcs), and Python releases the GIL during
    # that socket wait, so a thread pool gives a real wall-clock speedup
    # here, not just a code-organization change: this was the direct
    # cause of the drought dashboard taking several minutes even for a
    # small AOI — 3 (here) + up to 5 more (compute_drought_trend) GEE
    # calls were all running strictly sequentially.
    errors = []
    error_details = {}
    veg_metrics, drought_metrics, moisture_metrics = {}, {}, {}

    def _run_veg():
        return compute_vegetation_change(aoi=aoi, start_date=veg_start_date, end_date=end_date)["metrics"]

    def _run_drought():
        return compute_drought_index(aoi=aoi, start_date=veg_start_date, end_date=end_date)["metrics"]      # two distinct years, see two_year_start

    def _run_moisture():
        return compute_soil_moisture(aoi=aoi, start_date=start_date, end_date=end_date)["metrics"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {
            "vegetation": pool.submit(_run_veg),
            "drought": pool.submit(_run_drought),
            "moisture": pool.submit(_run_moisture),
        }
        for name, future in futures.items():
            try:
                result = future.result()
                if name == "vegetation": veg_metrics = result
                elif name == "drought": drought_metrics = result
                else: moisture_metrics = result
            except Exception as e:
                logger.warning(f"risk_scoring: {name} failed: {e}", exc_info=True)
                errors.append(name)
                error_details[name] = str(e)

    sub_scores = {
        "drought": _drought_subscore(drought_metrics) if "drought" not in errors else None,
        "vegetation_loss": _vegetation_subscore(veg_metrics) if "vegetation" not in errors else None,
        "moisture_deficit": _moisture_subscore(moisture_metrics) if "moisture" not in errors else None,
    }

    available = {k: v for k, v in sub_scores.items() if v is not None}
    if not available:
        raise RuntimeError(f"All risk sub-scores failed to compute: {error_details}")

    # Renormalize weights over whatever actually computed successfully —
    # this is also why confidence drops when inputs are missing (below).
    used_weight = sum(WEIGHTS[k] for k in available)
    composite = sum(available[k] * WEIGHTS[k] for k in available) / used_weight
    composite = round(_clamp(composite), 1)

    band = (
        "severe" if composite >= 75 else
        "high" if composite >= 55 else
        "moderate" if composite >= 30 else
        "low"
    )

    confidence_info = _confidence(available, errors, region_id)
    confidence = confidence_info["value"]

    reason = _explain(composite, band, sub_scores, drought_metrics, veg_metrics, moisture_metrics)

    inputs_failed = [k for k, v in sub_scores.items() if v is None]

    return {
        "risk_score": composite,
        "band": band,
        "confidence": confidence,
        "confidence_basis": {
            "completeness_pct": confidence_info["completeness"],
            "track_record_used": confidence_info["track_record_used"],
            "feedback_count": confidence_info["feedback_count"],
        },
        "reason": reason,
        "sub_scores": sub_scores,
        "weights": dict(WEIGHTS),
        "min_assessed_pct": MIN_ASSESSED_PCT,
        "inputs_used": list(available.keys()),
        "inputs_failed": inputs_failed,
        "period": {"start_date": start_date, "end_date": end_date},
        "raw_metrics": {
            "vegetation": veg_metrics,
            "drought": drought_metrics,
            "soil_moisture": moisture_metrics,
        },
        "provenance": {
            "vegetation_source": "Sentinel-2 (COPERNICUS/S2_SR_HARMONIZED)",
            "drought_source": "Sentinel-2 NDDI",
            "moisture_source": "NASA_SMAP_SPL4SMGP_008",
            "computed_at": datetime.utcnow().isoformat() + "Z",
        },
    }


def _confidence(available: Dict[str, float], errors: list, region_id: Optional[str]) -> Dict[str, Any]:
    """
    Confidence score per the ground-truth/trust requirement: never claim
    false precision. Starts from data completeness (fewer failed inputs =
    higher confidence), then folds in the region's actual track record from
    farmer/officer feedback if there's enough history to matter — this is
    the compounding trust loop, not a static number.

    Returns a dict (not just the number) so callers — like the report
    text — can accurately state WHY confidence is what it is, instead of
    assuming "all 3 indicators available" implies feedback history was
    used, which is only true when it actually was.
    """
    completeness = len(available) / 3.0
    base = 0.55 + 0.45 * completeness  # 0.55-1.0 depending on data completeness
    track_record_used = False
    feedback_count = 0

    if region_id:
        track_record = db.feedback_accuracy_rate(region_id=region_id)
        feedback_count = track_record["total_feedback"]
        if track_record["total_feedback"] >= 5:
            # blend in real accuracy once there's enough feedback to be meaningful
            base = round((base + track_record["accuracy_rate"]) / 2, 4)
            track_record_used = True

    return {
        "value": round(_clamp(base, 0.0, 1.0) * 100, 1),  # 0-100 for consistency with score
        "completeness": round(completeness * 100, 1),
        "track_record_used": track_record_used,
        "feedback_count": feedback_count,
    }


def _explain(score: float, band: str, sub_scores: Dict, drought_m: Dict, veg_m: Dict, moist_m: Dict) -> str:
    """Plain-language reasoning for why the score fired — the explainability
    layer the ground-truth/trust requirement calls for, not just a number."""
    parts = []
    if sub_scores.get("drought") and sub_scores["drought"] > 40:
        parts.append("elevated drought stress")
    if sub_scores.get("vegetation_loss") and sub_scores["vegetation_loss"] > 20:
        loss_pct = veg_m.get("loss_pct")
        parts.append(f"vegetation loss of {loss_pct:.1f}% over the period" if loss_pct else "notable vegetation loss")
    if sub_scores.get("moisture_deficit") and sub_scores["moisture_deficit"] > 40:
        # The sub-score is (fall in moisture + share of the area in dry stress) / 2, so it can exceed 40 with NO fall at all (an arid area that is always dry). Say which it is.
        change = moist_m.get("moisture_change")
        dry_pct = moist_m.get("dry_stress_pct")
        if change is not None and change < 0:
            parts.append("declining soil moisture")
        else:
            parts.append(f"persistently low soil moisture ({dry_pct:.0f}% of the area in dry stress, no fall over the period)" if dry_pct is not None else "persistently low soil moisture (no fall over the period)")

    missing = [k.replace("_", " ") for k, v in sub_scores.items() if v is None]
    missing_note = ""
    if missing:
        missing_note = (
            f" Note: {', '.join(missing)} could not be assessed (no satellite coverage for this AOI/"
            f"period) and is excluded from this score rather than assumed low-risk."
        )

    if not parts:
        base = f"Risk is {band} — no single indicator stands out; conditions look broadly stable for the period analyzed."
        return base + missing_note

    return f"Risk is {band} ({score}/100), driven mainly by: " + ", ".join(parts) + "." + missing_note


def compute_drought_trend(aoi: Dict[str, Any], as_of: Optional[str] = None,
                           checkpoints: int = 5, interval_days: int = 30) -> list:
    """
    Lightweight drought-stress trend for the Drought Dashboard's trend
    chart — a series of {date, drought_affected_pct} points going back
    `checkpoints` * `interval_days` days from `as_of` (default: today).

    Deliberately NOT calling the full 3-source compute_risk_score() at
    every checkpoint — that's 3 GEE calls per point (veg + drought +
    moisture), which for a 5-point trend would mean 15 sequential GEE
    calls on top of the "current" composite score's own 3. This calls
    ONLY compute_drought_index per checkpoint (1 GEE call each), using
    the same drought_affected_pct field risk_scoring's own
    _drought_subscore already treats as the reliable one. That's a
    deliberate accuracy/cost tradeoff: the single "right now" headline
    score stays full-precision (all 3 sources), while the trend — which
    is about shape/direction over time, not a precise point-in-time
    value — uses the cheaper single-source series. Total GEE calls for
    the whole dashboard: 3 (current) + `checkpoints` (trend, one of
    which duplicates the current drought reading, is cheap to just
    recompute rather than thread through as a special case).

    A checkpoint that fails (no cloud-free imagery for that window, etc.)
    is included with drought_affected_pct: None rather than dropped —
    the frontend renders a gap, which is honest; silently skipping it
    would compress the x-axis and make the timeline read as denser data
    than it actually has.
    """
    end_dt = datetime.strptime(as_of, "%Y-%m-%d") if as_of else datetime.utcnow()

    # Same reasoning as compute_risk_score's parallelization above — these
    # `checkpoints` calls are fully independent (different date windows,
    # no shared state), so they run concurrently rather than adding
    # `checkpoints` more sequential round-trips on top of the 3 the
    # current score already makes.
    def _run_checkpoint(i):
        checkpoint_end = end_dt - timedelta(days=interval_days * i)
        checkpoint_start_str = two_year_start(checkpoint_end)
        date_str = checkpoint_end.strftime("%Y-%m-%d")
        try:
            result = compute_drought_index(
                aoi=aoi,
                start_date=checkpoint_start_str,
                end_date=date_str,
            )
            pct = result["metrics"].get("drought_affected_pct")
        except Exception as e:
            logger.warning(f"compute_drought_trend: checkpoint {date_str} failed: {e}")
            pct = None
        return {"date": date_str, "drought_affected_pct": pct}

    with ThreadPoolExecutor(max_workers=checkpoints) as pool:
        points = list(pool.map(_run_checkpoint, range(checkpoints)))

    points.reverse()   # oldest first, for a left-to-right chart
    return points
