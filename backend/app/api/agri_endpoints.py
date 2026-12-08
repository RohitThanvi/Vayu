import asyncio
import logging
from datetime import date, datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..services.agri import db, mandi, groundwater
from ..services.agri.risk_scoring import compute_risk_score, compute_drought_trend
from ..services.agri.baseline import compute_seasonal_baseline
from ..services.agri.rollup import get_rollup
from ..services.agri.whatsapp import build_twiml_reply, handle_inbound_message
from ..services.agri.phenology import compute_phenology
from ..services.agri.crop_stages import supported_crops
from ..services.agri.irrigation_advisory import compute_irrigation_advisory
from ..services.agri.field_check import compute_field_check
from ..services.agri import crop_pathways, crop_suitability, pathway_pdf, pathway_plan, risk_assessment, risk_pdf
from ..services.satellite_imagery import (get_groundwater_thumbnail, get_lst_thumbnail, get_ndvi_thumbnail, get_nddi_thumbnail, get_optical_thumbnail, get_precipitation_thumbnail,
                                          get_soil_moisture_thumbnail)
from ..services import gee_remote_sensing as rs
from ..services.gee_cache import cached_compute, DEFAULT_TTL_SECONDS
from ..services.agri import cache_policy

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/agri", tags=["Agriculture"])

# Cache TTL policy for the GEE-backed endpoints below (crop-suitability's own
# profile cache already followed this same idea; this extends it project-wide
# so a repeat search for the same place/tab hits cache instead of recomputing
# from Earth Engine every time).
#
# The key always carries a RESOLVED as_of date (never the raw None) via
# _effective_as_of() -- a request with as_of=None means "as of today", and
# resolving that into an actual date string before it goes into the cache key
# means a new calendar day naturally produces a new key and a fresh compute,
# with no separate short-TTL logic needed to avoid serving a stale "today"
# days later. So the standard TTL is the full DEFAULT_TTL_SECONDS (30 days)
# almost everywhere: once a date is pinned, that result is deterministic (see
# gee_cache.py's own accuracy-guarantee docstring).
#
# ONE exception: /risk-score and /drought-dashboard's current-score leg mix in
# a live, frequently-changing DB read (feedback_accuracy_rate, via region_id
# -- see risk_scoring.py's _confidence()) that has nothing to do with the
# as_of date and can change the moment someone submits feedback. Caching that
# for 30 days would mean a fresh piece of feedback doesn't show up in the
# confidence figure for a month, so those two get a much shorter TTL instead.
FEEDBACK_MIXED_TTL_SECONDS = 30 * 60  # 30 min


def _effective_as_of(as_of: Optional[str]) -> str:
    return as_of or date.today().isoformat()


# ── Schemas ──────────────────────────────────────────────────────────────────

class RiskScoreRequest(BaseModel):
    aoi_geojson: Dict[str, Any]
    as_of: Optional[str] = None
    region_id: Optional[str] = None


class PathwayReportRequest(BaseModel):
    crop_id: str
    lat: Optional[float] = None
    lon: Optional[float] = None
    aoi_geojson: Optional[Dict[str, Any]] = None
    irrigation_available: bool = False
    ph_override: Optional[float] = None       # farmer's own soil-test pH, replaces the modelled value
    area_acres: Optional[float] = None        # plot size, sizes the planting plan (default 1 acre)


class IrrigationAdvisoryRequest(RiskScoreRequest):
    crop_id: Optional[str] = None        # optional: one of GET /agri/crop-stages; enables the FAO-56 stage-aware read
    sowing_date: Optional[str] = None    # YYYY-MM-DD, needed together with crop_id


class BaselineRequest(BaseModel):
    aoi_geojson: Dict[str, Any]
    as_of: Optional[str] = None
    years_back: int = 5


class CreateRegionRequest(BaseModel):
    name: str
    aoi_geojson: Dict[str, Any]
    crop: Optional[str] = None
    risk_threshold: float = Field(default=60.0, ge=0, le=100)
    owner_role: str = "farmer"
    phone: Optional[str] = None


class FeedbackRequest(BaseModel):
    alert_id: str
    accurate: bool
    comment: Optional[str] = None


class PhenologyRequest(BaseModel):
    aoi_geojson: Dict[str, Any]
    as_of: Optional[str] = None
    months_back: int = 12


class FieldCheckRequest(BaseModel):
    aoi_geojson: Dict[str, Any]
    as_of: Optional[str] = None


class CropExtentRequest(BaseModel):
    aoi_geojson: Dict[str, Any]
    start_date: str
    end_date: str
    training_samples: list  # [{lat, lon, class_id, class_label}, ...] — same shape as Spectra's ML Classify
    num_trees: Optional[int] = None


class SoilOverrides(BaseModel):
    ph: Optional[float] = None
    organic_carbon_gkg: Optional[float] = None
    texture: Optional[str] = None  # e.g. "Sandy loam"


class CropSuitabilityRequest(BaseModel):
    lat: Optional[float] = None
    lon: Optional[float] = None
    aoi_geojson: Optional[Dict[str, Any]] = None
    irrigation_available: Optional[bool] = False  # true / false, or null = infer from the area's irrigated-cropland share (GFSAD1000)
    season: Optional[str] = "best"  # best | kharif | rabi | zaid  (best = each crop in its best season)
    state: Optional[str] = None  # Agmarknet state name, narrows mandi prices
    soil_overrides: Optional[SoilOverrides] = None
    include_revenue: bool = True


# ── Core intelligence ────────────────────────────────────────────────────────

@router.post("/risk-score", summary="Composite 0-100 agricultural risk score for an AOI")
async def risk_score(req: RiskScoreRequest):
    try:
        key = {"aoi": req.aoi_geojson, "as_of": _effective_as_of(req.as_of), "region_id": req.region_id}
        return await asyncio.to_thread(
            cached_compute, "agri_risk_score", key,
            lambda: compute_risk_score(aoi=req.aoi_geojson, as_of=req.as_of, region_id=req.region_id),
            FEEDBACK_MIXED_TTL_SECONDS, degraded=cache_policy.risk_score_degraded,
        )
    except Exception as e:
        logger.error(f"risk_score endpoint failed: {e}", exc_info=True)
        raise HTTPException(status_code=422, detail=f"Risk scoring failed: {e}")


async def _risk_assessment_inputs(req: RiskScoreRequest) -> Dict[str, Any]:
    """Shared by the JSON assessment and its PDF: validate, sample the land profile (cached, same key shape as the pathway guide), compute the assessment (cached)."""
    aoi = req.aoi_geojson
    if not isinstance(aoi, dict) or not aoi.get("type"):
        raise HTTPException(status_code=422, detail="aoi_geojson must be a GeoJSON geometry, Feature or FeatureCollection.")
    if req.as_of:
        try:
            when = datetime.strptime(req.as_of, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(status_code=422, detail="as_of must be a date in YYYY-MM-DD form.")
        if when > date.today():
            raise HTTPException(status_code=422, detail="as_of cannot be in the future.")
    as_of = _effective_as_of(req.as_of)
    profile, profile_error = None, None
    try:
        profile = await asyncio.to_thread(
            cached_compute, "agri_crop_profile", {"lat": None, "lon": None, "aoi": aoi},
            lambda: crop_suitability.sample_location_profile(lat=None, lon=None, aoi=aoi), 86400 * 7,
            degraded=cache_policy.crop_profile_degraded)
    except Exception as e:
        logger.warning(f"risk assessment: land profile unavailable: {e}")
        profile_error = str(e)[:200]
    try:
        result = await asyncio.to_thread(
            cached_compute, "agri_risk_assessment_v2", {"aoi": aoi, "as_of": as_of, "profile": cache_policy.fingerprint(profile)},
            lambda: risk_assessment.json_safe(risk_assessment.compute_risk_assessment(aoi=aoi, as_of=as_of, profile=profile or {})), DEFAULT_TTL_SECONDS,
            degraded=lambda r: cache_policy.risk_assessment_degraded(r) or profile is None or cache_policy.crop_profile_degraded(profile))
    except Exception as e:
        logger.error(f"risk_assessment endpoint failed: {e}", exc_info=True)
        raise HTTPException(status_code=422, detail=f"Risk assessment failed: {e}")
    if profile_error:
        result = {**result, "errors": {**(result.get("errors") or {}), "profile": profile_error}}
    return result


@router.post("/risk-assessment", summary="Detailed risk assessment (v2): stress indicators, land vulnerability, soil condition, sensitivity and confidence, each with its source")
async def risk_assessment_endpoint(req: RiskScoreRequest):
    return await _risk_assessment_inputs(req)


class RiskAssessmentPdfRequest(RiskScoreRequest):
    region_name: Optional[str] = None        # shown on the cover next to the coordinates
    include_imagery: bool = True             # the maps need Earth Engine thumbnails and take longest; the report works without them


IMAGERY_TIMEOUT_S = 120.0
_MAP_FETCHERS = {"optical": get_optical_thumbnail, "ndvi": get_ndvi_thumbnail, "nddi": get_nddi_thumbnail, "moisture": get_soil_moisture_thumbnail,
                 "precipitation": get_precipitation_thumbnail, "groundwater": get_groundwater_thumbnail, "temperature": get_lst_thumbnail}


async def _risk_map_images(aoi: Dict[str, Any], as_of: Optional[str]) -> Dict[str, Any]:
    """The report's map thumbnails, fetched concurrently. A map that fails, or is slower than IMAGERY_TIMEOUT_S, is simply absent (the report lists it as not available); it never fails the report."""
    if not as_of: return {}

    async def one(key, fn):
        try: return key, await asyncio.to_thread(fn, aoi, as_of)
        except Exception as e:
            logger.warning(f"risk assessment pdf: {key} map failed, continuing without it: {e}")
            return key, None
    try:
        pairs = await asyncio.wait_for(asyncio.gather(*[one(k, f) for k, f in _MAP_FETCHERS.items()]), timeout=IMAGERY_TIMEOUT_S)
    except asyncio.TimeoutError:
        logger.warning("risk assessment pdf: map thumbnails timed out, continuing without maps")
        return {}
    out: Dict[str, Any] = {}
    for key, val in pairs:
        if not val: continue
        if key == "moisture":                                  # {bytes, min, max}: the colour stretch fitted to this area
            if val.get("bytes"): out[key] = {"bytes": val["bytes"], "range": (val.get("min"), val.get("max")) if val.get("min") is not None and val.get("max") is not None else None}
        else: out[key] = {"bytes": val}
    return out


@router.post("/risk-assessment/pdf", summary="THE risk assessment report: every metric, the original three indicators in full, maps, methodology and sources, as one PDF")
async def risk_assessment_pdf(req: RiskAssessmentPdfRequest):
    result = await _risk_assessment_inputs(req)
    centre = _aoi_centre(req.aoi_geojson)
    name = " ".join((req.region_name or "").split())[:100]
    if name and centre: label = f"{name} ({abs(centre[0]):.3f}{'N' if centre[0] >= 0 else 'S'}, {abs(centre[1]):.3f}{'E' if centre[1] >= 0 else 'W'})"
    else: label = name or pathway_pdf._loc_label(None, None, centre)
    images = await _risk_map_images(req.aoi_geojson, result.get("as_of")) if req.include_imagery else None
    try:
        pdf = await asyncio.to_thread(risk_pdf.make_risk_pdf, result, location_label=label, images=images)
    except Exception as e:
        logger.error(f"risk assessment pdf failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Could not build the PDF report.")
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="Vayu_risk_assessment_{result.get("as_of") or "latest"}.pdf"'})


@router.post("/baseline", summary="Multi-year seasonal-normal NDVI comparison for an AOI")
async def baseline(req: BaselineRequest):
    try:
        key = {"aoi": req.aoi_geojson, "as_of": _effective_as_of(req.as_of), "years_back": req.years_back}
        return await asyncio.to_thread(
            cached_compute, "agri_baseline", key,
            lambda: compute_seasonal_baseline(aoi=req.aoi_geojson, as_of=req.as_of, years_back=req.years_back),
            DEFAULT_TTL_SECONDS,
        )
    except Exception as e:
        logger.error(f"baseline endpoint failed: {e}", exc_info=True)
        raise HTTPException(status_code=422, detail=f"Baseline computation failed: {e}")


@router.post("/drought-dashboard", summary="Composite drought dashboard: current score + historical trend, for the Agri sidebar panel")
async def drought_dashboard(req: RiskScoreRequest):
    """
    Everything the Drought Monitoring panel needs in one call: the full
    3-source composite risk score (unchanged, reuses compute_risk_score
    exactly as /risk-score does) plus a drought-stress trend series (see
    compute_drought_trend's docstring for why the trend uses a cheaper
    single-source computation than the headline score).

    current and trend are also fully independent of EACH OTHER (not just
    internally parallelized — see risk_scoring.py), so they're kicked off
    concurrently here too via asyncio.to_thread, rather than run one
    after the other. Combined with the internal parallelization, this
    took the dashboard from ~8 sequential GEE round-trips (several
    minutes, even for a small AOI) down to roughly the duration of the
    single slowest call across the whole request.

    A trend failure never blocks the headline score — this is a genuine
    "these two things degrade independently" case, not a single atomic
    operation, so trend errors are captured and returned alongside a
    working current score rather than failing the whole request.
    """
    eff = _effective_as_of(req.as_of)
    current_key = {"aoi": req.aoi_geojson, "as_of": eff, "region_id": req.region_id}
    trend_key = {"aoi": req.aoi_geojson, "as_of": eff}
    # Same cache tool name ("agri_risk_score") as the standalone /risk-score endpoint
    # above -- a call to /risk-score followed by /drought-dashboard for the same
    # AOI+as_of shares one cache entry instead of computing the current score twice.
    current_task = asyncio.to_thread(
        cached_compute, "agri_risk_score", current_key,
        lambda: compute_risk_score(aoi=req.aoi_geojson, as_of=req.as_of, region_id=req.region_id),
        FEEDBACK_MIXED_TTL_SECONDS, degraded=cache_policy.risk_score_degraded,
    )
    trend_task = asyncio.to_thread(
        cached_compute, "agri_drought_trend", trend_key,
        lambda: compute_drought_trend(aoi=req.aoi_geojson, as_of=req.as_of),
        DEFAULT_TTL_SECONDS, degraded=cache_policy.drought_trend_degraded,
    )

    current_result, trend_result = await asyncio.gather(current_task, trend_task, return_exceptions=True)

    if isinstance(current_result, Exception):
        logger.error(f"drought_dashboard endpoint failed (current score): {current_result}", exc_info=True)
        raise HTTPException(status_code=422, detail=f"Drought dashboard failed: {current_result}")

    trend = []
    trend_error = None
    if isinstance(trend_result, Exception):
        logger.warning(f"drought_dashboard: trend computation failed: {trend_result}", exc_info=True)
        trend_error = str(trend_result)
    else:
        trend = trend_result

    return {
        "current": current_result,
        "trend": trend,
        "trend_error": trend_error,
    }


# ── Watchlist / alerting ─────────────────────────────────────────────────────

@router.post("/regions", summary="Register a region to watch for alerts (any AOI, generalized)")
async def create_region(req: CreateRegionRequest):
    return db.create_region(
        name=req.name, aoi_geojson=req.aoi_geojson, crop=req.crop,
        risk_threshold=req.risk_threshold, owner_role=req.owner_role, phone=req.phone,
    )


@router.get("/regions", summary="List watched regions")
async def list_regions(owner_role: Optional[str] = None):
    return {"regions": db.list_regions(owner_role=owner_role)}


@router.delete("/regions/{region_id}", summary="Remove a watched region")
async def delete_region(region_id: str):
    ok = db.delete_region(region_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Region not found")
    return {"deleted": True}


@router.get("/regions/{region_id}/alerts", summary="Alert history for a region")
async def region_alerts(region_id: str, limit: int = 50):
    return {"alerts": db.list_alerts(region_id=region_id, limit=limit)}


@router.get("/alerts", summary="All recent alerts across watched regions")
async def all_alerts(limit: int = 100):
    return {"alerts": db.list_alerts(limit=limit)}


# ── Ground truth / trust ─────────────────────────────────────────────────────

@router.post("/feedback", summary="Report whether an alert was accurate (feeds future confidence scores)")
async def submit_feedback(req: FeedbackRequest):
    alert = db.get_alert(req.alert_id)
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    return db.create_feedback(alert_id=req.alert_id, accurate=req.accurate, comment=req.comment)


@router.get("/feedback/accuracy", summary="Rolling alert accuracy rate from farmer/officer feedback")
async def feedback_accuracy(region_id: Optional[str] = None):
    return db.feedback_accuracy_rate(region_id=region_id)


# ── Role-based views ─────────────────────────────────────────────────────────

@router.get("/rollup", summary="Role-based view: 'officer' (per-region detail) or 'district' (aggregate)")
async def rollup(role: str = "officer"):
    if role not in ("officer", "district"):
        raise HTTPException(status_code=400, detail="role must be 'officer' or 'district'")
    return get_rollup(role=role)


# ── Coverage breadth ─────────────────────────────────────────────────────────

@router.get("/mandi-price", summary="Mandi (market) price overlay for a commodity")
async def mandi_price(commodity: Optional[str] = None, state: Optional[str] = None,
                       district: Optional[str] = None, limit: int = 20):
    return await mandi.get_mandi_prices(commodity=commodity, state=state, district=district, limit=limit)


@router.post("/groundwater-trend", summary="Groundwater depletion/rising trend for an AOI (GRACE, regional-scale)")
async def groundwater_trend(req: BaselineRequest):
    try:
        # No as_of in the key: compute_groundwater_trend doesn't take one (GRACE
        # trend always ends "now"), and GRACE data itself only updates monthly,
        # so the 30-day TTL already matches how often this could actually change.
        key = {"aoi": req.aoi_geojson, "years_back": req.years_back}
        return await asyncio.to_thread(
            cached_compute, "agri_groundwater_trend", key,
            lambda: groundwater.compute_groundwater_trend(aoi=req.aoi_geojson, years_back=req.years_back),
            DEFAULT_TTL_SECONDS,
        )
    except Exception as e:
        logger.error(f"groundwater_trend endpoint failed: {e}", exc_info=True)
        raise HTTPException(status_code=422, detail=f"Groundwater trend failed: {e}")


@router.post("/phenology", summary="Crop-stage (green-up/peak/senescence) read from an AOI's own NDVI seasonal curve")
async def phenology(req: PhenologyRequest):
    try:
        key = {"aoi": req.aoi_geojson, "as_of": _effective_as_of(req.as_of), "months_back": req.months_back}
        return await asyncio.to_thread(
            cached_compute, "agri_phenology", key,
            lambda: compute_phenology(aoi=req.aoi_geojson, as_of=req.as_of, months_back=req.months_back),
            DEFAULT_TTL_SECONDS,
        )
    except Exception as e:
        logger.error(f"phenology endpoint failed: {e}", exc_info=True)
        raise HTTPException(status_code=422, detail=f"Phenology computation failed: {e}")


@router.post("/ndvi-trend", summary="Monthly NDVI trend for an AOI, for the Agri Analysis tab — direct call, not Spectra's async job queue")
async def ndvi_trend(req: PhenologyRequest):
    """Thin sync wrapper around gee_remote_sensing.compute_index_time_series
    — reused rather than reimplemented, same as phenology.py above. A
    separate endpoint from Spectra's /remote-sensing/analyze because that
    one is async-job-polling (built for potentially slow/large-tile Spectra
    jobs), while every other Agri endpoint is a direct synchronous call —
    matching that existing pattern is simpler for the Agri Analysis tab
    than adding job-polling to a dashboard that doesn't need it elsewhere."""
    end_date = req.as_of or None
    from datetime import datetime, timedelta
    end_dt = datetime.strptime(end_date, "%Y-%m-%d") if end_date else datetime.utcnow()
    start_date = (end_dt - timedelta(days=30 * req.months_back)).strftime("%Y-%m-%d")
    end_date_str = end_dt.strftime("%Y-%m-%d")
    try:
        key = {"aoi": req.aoi_geojson, "index": "ndvi", "start": start_date, "end": end_date_str, "interval": "month"}
        return await asyncio.to_thread(
            cached_compute, "agri_ndvi_trend", key,
            lambda: rs.compute_index_time_series(req.aoi_geojson, "ndvi", start_date, end_date_str, "month"),
            DEFAULT_TTL_SECONDS,
        )
    except Exception as e:
        logger.error(f"ndvi_trend endpoint failed: {e}", exc_info=True)
        raise HTTPException(status_code=422, detail=f"NDVI trend failed: {e}")


@router.get("/pathway-crops", summary="High-value crops covered by the pathway guide (sourced, organic-only)")
async def pathway_crops():
    return {"crops": crop_pathways.list_crops(), "chemical_policy": crop_pathways.CHEMICAL_POLICY}


@router.get("/pathway-manual/{crop_id}", summary="The general (not location-specific) grow-it guide for one crop, as a PDF")
async def pathway_manual(crop_id: str):
    from fastapi.responses import Response
    if crop_id not in crop_pathways.BY_ID:
        raise HTTPException(status_code=404, detail=f"Unknown crop '{crop_id}'. See GET /agri/pathway-crops.")
    pdf = await asyncio.to_thread(pathway_pdf.make_pathway_pdf, crop_pathways.build_report(crop_id), None, location_label="General guide (no location chosen)")
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="Vayu_{crop_id}_guide.pdf"'})


def _aoi_centre(aoi):
    """Rough centre (lat, lon) of a Polygon, MultiPolygon, Feature or FeatureCollection: mean of the first outer ring's vertices. Used only for the label on a PDF."""
    try:
        g = aoi
        if g.get("type") == "FeatureCollection": g = g["features"][0]
        if g.get("type") == "Feature": g = g["geometry"]
        ring = g["coordinates"][0][0] if g.get("type") == "MultiPolygon" else g["coordinates"][0]
        if len(ring) > 1 and ring[0] == ring[-1]: ring = ring[:-1]          # GeoJSON rings repeat the first vertex; do not count it twice
        return sum(p[1] for p in ring) / len(ring), sum(p[0] for p in ring) / len(ring)
    except Exception:
        return None


async def _pathway_inputs(req):
    """Shared by the JSON report and the PDF: validate, sample the location (cached), apply the farmer's pH, build the report."""
    from ..services.gee_cache import cached_compute
    if req.crop_id not in crop_pathways.BY_ID:
        raise HTTPException(status_code=404, detail=f"Unknown crop '{req.crop_id}'. See GET /agri/pathway-crops.")
    if not req.aoi_geojson and (req.lat is None or req.lon is None):
        raise HTTPException(status_code=422, detail="Provide lat+lon or aoi_geojson.")
    try:
        area = pathway_plan.clean_area(req.area_acres)
        key = {"lat": req.lat, "lon": req.lon, "aoi": req.aoi_geojson}
        profile = await asyncio.to_thread(
            cached_compute, "agri_crop_profile", key,
            lambda: crop_suitability.sample_location_profile(lat=req.lat, lon=req.lon, aoi=req.aoi_geojson), 86400 * 7,
            degraded=cache_policy.crop_profile_degraded)
        climate = crop_pathways.climate_from_profile(profile)
        if req.ph_override is not None:
            climate["ph"] = req.ph_override
        report = crop_pathways.build_report(req.crop_id, climate, irrigated=bool(req.irrigation_available))
        label = pathway_pdf._loc_label(req.lat, req.lon, _aoi_centre(req.aoi_geojson) if req.aoi_geojson else None)
        return profile, climate, report, area, label
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.error(f"pathway inputs failed: {e}", exc_info=True)
        raise HTTPException(status_code=422, detail=f"Pathway report failed: {e}")


@router.post("/pathway-report", summary="Can this crop grow at this location, what is missing, what to do, and how to grow it (JSON)")
async def pathway_report(req: PathwayReportRequest):
    profile, climate, report, area, label = await _pathway_inputs(req)
    report["location_climate"] = {k: (round(v, 1) if isinstance(v, (int, float)) else v) for k, v in climate.items()}
    report["location_label"] = label
    report["plan"] = pathway_plan.compute_plan(req.crop_id, area)
    report["planting_window"] = pathway_plan.planting_window(req.crop_id, profile.get("monthly_rain_mm"), profile.get("monthly_temp_c"))
    return report


@router.post("/pathway-report/pdf", summary="The same personalised guide as a PDF with diagrams, sized to the farmer's plot")
async def pathway_report_pdf(req: PathwayReportRequest):
    from fastapi.responses import Response
    profile, climate, report, area, label = await _pathway_inputs(req)
    try:
        pdf = await asyncio.to_thread(pathway_pdf.make_pathway_pdf, report, profile, location_label=label, area_acres=area)
    except Exception as e:
        logger.error(f"pathway pdf failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Could not build the PDF guide.")
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="Vayu_{req.crop_id}_guide.pdf"'})


@router.get("/crop-stages", summary="Crops with FAO-56 stage data for the stage-aware irrigation advisory")
async def crop_stages():
    return {"crops": supported_crops(), "source": "FAO-56 Tables 11 and 12; indicative stage lengths, not local calendars",
            "not_covered": "chickpea, mustard (no FAO-56 stage row), rice (flooded paddy), sugarcane and tree crops"}


@router.post("/irrigation-advisory", summary="Irrigate now / monitor / hold off, from root-zone + surface soil moisture, rainfall and (optionally) crop stage")
async def irrigation_advisory(req: IrrigationAdvisoryRequest):
    try:
        if bool(req.crop_id) != bool(req.sowing_date):
            raise HTTPException(status_code=422, detail="Send crop_id and sowing_date together (or neither).")
        key = {"aoi": req.aoi_geojson, "as_of": _effective_as_of(req.as_of), "crop": req.crop_id, "sow": req.sowing_date}
        return await asyncio.to_thread(
            cached_compute, "agri_irrigation_advisory_v2", key,
            lambda: compute_irrigation_advisory(aoi=req.aoi_geojson, as_of=req.as_of, crop_id=req.crop_id, sowing_date=req.sowing_date),
            DEFAULT_TTL_SECONDS, degraded=cache_policy.irrigation_degraded,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"irrigation_advisory endpoint failed: {e}", exc_info=True)
        raise HTTPException(status_code=422, detail=f"Irrigation advisory failed: {e}")


@router.post("/field-check", summary="One field against the cropland around it: does it stand out? Never says why (no pest or disease diagnosis)")
async def field_check(req: FieldCheckRequest):
    """Sentinel-2 NDRE and NDVI for the field against the neighbouring cropland (see services/agri/field_check_math.py for exactly what this does and does not claim).
    A result of "insufficient_evidence" (no scene, cloud, or too few pixels) is cached only briefly by cache_policy.field_check_degraded: the next clear pass changes it."""
    try:
        key = {"aoi": req.aoi_geojson, "as_of": _effective_as_of(req.as_of)}
        return await asyncio.to_thread(
            cached_compute, "agri_field_check", key,
            lambda: compute_field_check(req.aoi_geojson, req.as_of),
            DEFAULT_TTL_SECONDS, degraded=cache_policy.field_check_degraded,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.error(f"field_check endpoint failed: {e}", exc_info=True)
        raise HTTPException(status_code=422, detail=f"Field check failed: {e}")


@router.post("/crop-extent", summary="ML crop-extent classification (Random Forest) for an AOI — thin Agri wrapper around Spectra's supervised_classification")
async def crop_extent(req: CropExtentRequest):
    """Reuses gee_remote_sensing.compute_supervised_classification directly
    rather than reimplementing RF classification here — same tool, same
    class_id/class_label/lat/lon training-sample shape as Spectra's ML
    Classify, just under an Agri-domain endpoint name and with the
    dashboard's own AOI-drawing flow rather than Spectra's job-polling
    flow (this is a small, synchronous-enough call for that, same as
    every other Agri endpoint)."""
    try:
        num_trees = req.num_trees or rs.DEFAULT_NUM_TREES
        key = {"aoi": req.aoi_geojson, "start_date": req.start_date, "end_date": req.end_date,
               "training_samples": req.training_samples, "num_trees": num_trees}
        return await asyncio.to_thread(
            cached_compute, "agri_crop_extent", key,
            lambda: rs.compute_supervised_classification(req.aoi_geojson, req.start_date, req.end_date, req.training_samples, num_trees),
            DEFAULT_TTL_SECONDS,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.error(f"crop_extent endpoint failed: {e}", exc_info=True)
        raise HTTPException(status_code=422, detail=f"Crop-extent classification failed: {e}")


# ── WhatsApp bot (last-mile delivery) ────────────────────────────────────────

@router.get("/whatsapp/info", summary="WhatsApp bot number, if configured")
async def whatsapp_info():
    """The bot's inbound Q&A (text a place name, get its risk score) only
    needs the webhook wired in Twilio's console — it works even without
    outbound send credentials (see whatsapp.py's docstring). This just
    tells the frontend what number to show, read from config rather than
    hardcoded in the UI, so it can never go stale if the number changes.
    A Twilio WhatsApp Sandbox number (the free tier) requires each user
    to first send a one-time join code to it before it'll reply — that
    code lives in the Twilio console, not here, since it's sandbox-only
    and disappears once a real WhatsApp Business number is provisioned."""
    from ..services.agri.whatsapp import TWILIO_WHATSAPP_FROM
    number = TWILIO_WHATSAPP_FROM.replace("whatsapp:", "") if TWILIO_WHATSAPP_FROM else None
    return {"configured": bool(number), "number": number}


@router.post("/whatsapp/webhook", summary="Twilio WhatsApp inbound webhook", include_in_schema=False)
async def whatsapp_webhook(request: Request):
    form = await request.form()
    body_text = form.get("Body", "")
    reply_text = await handle_inbound_message(body_text)
    return Response(content=build_twiml_reply(reply_text), media_type="application/xml")


@router.post("/crop-suitability", summary="Ranked crop suitability for a point/AOI from modeled soil + climate, with optional farmer soil-test overrides and mandi-based revenue estimate")
async def crop_suitability_endpoint(req: CropSuitabilityRequest):
    """Sampling (GEE) is cached by exact location/AOI — the override and
    irrigation inputs are applied AFTER the cache, so a farmer changing their
    soil-test values re-scores instantly without a new Earth Engine call."""
    from ..services.gee_cache import cached_compute
    if not req.aoi_geojson and (req.lat is None or req.lon is None):
        raise HTTPException(status_code=422, detail="Provide lat+lon or aoi_geojson.")
    try:
        key = {"lat": req.lat, "lon": req.lon, "aoi": req.aoi_geojson}
        profile = await asyncio.to_thread(
            cached_compute, "agri_crop_profile", key,
            lambda: crop_suitability.sample_location_profile(lat=req.lat, lon=req.lon, aoi=req.aoi_geojson),
            86400 * 7, degraded=cache_policy.crop_profile_degraded,
        )
        overrides = req.soil_overrides.model_dump(exclude_none=True) if req.soil_overrides else None
        result = crop_suitability.score_crops(profile, irrigation_available=req.irrigation_available, overrides=overrides, season=req.season)
        if req.include_revenue:
            await crop_suitability.add_profit_estimates(result, state=req.state)
        return result
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.error(f"crop_suitability endpoint failed: {e}", exc_info=True)
        raise HTTPException(status_code=422, detail=f"Crop suitability failed: {e}")
