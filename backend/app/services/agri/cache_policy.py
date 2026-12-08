"""Which agriculture results are PARTIAL, so the shared cache (services/cache_store.py) reuses them only briefly.

Several agriculture computations run independent Earth Engine sub-jobs in parallel and, when one fails, report the
gap INSIDE a normal-looking result instead of raising (so the rest of the report can still be shown). That is right for
the user, but a result like that must not be remembered for the full TTL (7-30 days): the failure was probably transient,
and the next request should get a chance at a complete answer. Exceptions are never cached at all.

Every check below reads a field that the compute code really sets (cited next to it). Results that are legitimately
"no data" outcomes (a groundwater series with too few points, a phenology curve that is flat) are deterministic and are
cached normally; they are NOT listed here.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Optional


def risk_score_degraded(result: Any) -> bool:
    """risk_scoring.compute_risk_score lists every sub-score that came back None in `inputs_failed`."""
    return isinstance(result, dict) and bool(result.get("inputs_failed"))


def risk_assessment_degraded(result: Any) -> bool:
    """risk_assessment.compute_risk_assessment records each failed fetch under `errors`."""
    return isinstance(result, dict) and bool(result.get("errors"))


def drought_trend_degraded(points: Any) -> bool:
    """risk_scoring.compute_drought_trend swallows a failed checkpoint into {"date": ..., "drought_affected_pct": None}."""
    return isinstance(points, list) and any(isinstance(p, dict) and p.get("drought_affected_pct") is None for p in points)


def irrigation_degraded(result: Any) -> bool:
    """irrigation_advisory returns recommendation "insufficient_data" when soil moisture could not be read, and an
    unavailable root zone when that fetch failed."""
    if not isinstance(result, dict):
        return False
    rz = result.get("root_zone")
    return result.get("recommendation") == "insufficient_data" or (isinstance(rz, dict) and rz.get("available") is False)


def field_check_degraded(result: Any) -> bool:
    """field_check_math.assess returns status "insufficient_evidence" when there is no Sentinel-2 scene, cloud leaves too few valid pixels, or the field/neighbourhood is too small.
    Cloud and passes change within days, so such a result is reused only briefly; a real verdict (any other status) is cached normally."""
    return isinstance(result, dict) and result.get("status") == "insufficient_evidence"


def crop_profile_degraded(profile: Any) -> bool:
    """crop_suitability.sample_location_profile: any missing month of rain or temperature, or a missing cropland fraction
    (the optional cropland job swallows its failure), means the profile is incomplete. `irrigated_cropland_share` may be
    legitimately None where there is no cropland, so it is not checked."""
    if not isinstance(profile, dict):
        return False
    return (profile.get("cropland_fraction") is None
            or any(v is None for v in (profile.get("monthly_rain_mm") or []))
            or any(v is None for v in (profile.get("monthly_temp_c") or [])))


def fingerprint(value: Optional[dict]) -> str:
    """Stable short id of an input dict (None -> "none"). A cache key must contain every input of the computation; a
    bare `bool(profile)` hid whether the land profile was complete or partial."""
    if value is None:
        return "none"
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]
