"""image_lab_endpoints.py — the Image Lab (right-hand panel of the Spectra tab): band composites, band math, contrast stretch, histogram, spectral
signature, scene list and export. Synchronous request/response (not the job-polling pattern of /remote-sensing/analyze): every call is one or two
Earth Engine requests and the panel needs the answer while the user drags a slider.

EARTH ENGINE IS NOT REACHABLE FROM THE DEV SANDBOX: everything behind these endpoints is mock-tested only (see services/image_lab.py).
Tile URLs from /render are never cached (they are short-lived tokens); statistics, scenes and spectra are (exact-match cache, same as Spectra)."""
import asyncio
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ..core.rate_limit import limiter
from ..services import gee_remote_sensing as rs
from ..services import image_lab as lab
from ..services import image_lab_math as lm
from ..services.gee_cache import cached_compute

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/image-lab", tags=["Image Lab"])


class LabSource(BaseModel):
    aoi_geojson: Dict[str, Any]
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    scene_id: Optional[str] = None            # one scene instead of the median composite of the window
    cloud_mask: bool = True


class LabLayer(BaseModel):
    kind: str                                  # rgb | single | expression
    bands: Optional[List[str]] = None          # rgb: 3 bands; single: 1
    expression: Optional[str] = None           # expression: band-math text
    min: Optional[List[float]] = None          # display range (one value per channel); not needed for /stats
    max: Optional[List[float]] = None
    gamma: Optional[float] = 1.0
    palette: Optional[str] = None


class RenderRequest(LabSource):
    layer: LabLayer


class StatsRequest(LabSource):
    layer: LabLayer


class ExportRequest(LabSource):
    layer: LabLayer
    scale: int = 20


class SpectrumRequest(LabSource):
    point: Optional[Dict[str, float]] = None   # {lat, lon}; omitted = the area mean
    expression: Optional[str] = None


class ScenesRequest(BaseModel):
    aoi_geojson: Dict[str, Any]
    start_date: str
    end_date: str


class ExpressionCheck(BaseModel):
    expression: str


def _spec(layer: LabLayer, need_range: bool = True) -> Dict[str, Any]:
    n = 3 if layer.kind == "rgb" else 1
    mins = layer.min if layer.min is not None else ([0.0] * n if not need_range else None)
    maxs = layer.max if layer.max is not None else ([1.0] * n if not need_range else None)
    return lm.validate_layer(layer.kind, layer.bands, layer.expression, mins, maxs, layer.gamma, layer.palette)


def _src(s: LabSource) -> Dict[str, Any]:
    return {"aoi": s.aoi_geojson, "start": s.start_date, "end": s.end_date, "scene_id": s.scene_id, "cloud_mask": s.cloud_mask}


def _fail(e: Exception, what: str) -> HTTPException:
    if isinstance(e, ValueError):
        return HTTPException(status_code=422, detail=str(e))
    logger.error(f"image lab {what} failed: {e}", exc_info=True)
    return HTTPException(status_code=502, detail=f"{what} failed at Earth Engine: {type(e).__name__}: {e}")


@router.get("/catalog", summary="Bands, presets, colour ramps and limits for the Image Lab controls")
async def catalog():
    composites = [{"id": k, "label": v["label"], "bands": v["bands"], "reveals": v["reveals"], "citation": v["citation"], "notes": v["notes"]}
                  for k, v in rs.SPECTRAL_COMPOSITES.items() if v.get("sensor") == "S2"]
    indices = []
    for p in lm.index_expression_presets(rs.INDEX_DEFINITIONS):
        vis = rs.INDEX_PALETTES.get(p["id"], {})
        indices.append({**p, "default_min": vis.get("min", -1), "default_max": vis.get("max", 1), "default_palette": lm.INDEX_DEFAULT_PALETTE.get(p["id"], "viridis")})
    return {
        "sensor": "Sentinel-2 SR Harmonized (COPERNICUS/S2_SR_HARMONIZED)", "bands": lm.S2_BANDS, "composites": composites, "indices": indices,
        "palettes": [{"id": k, "label": v["label"], "colors": v["colors"]} for k, v in lm.PALETTES.items()],
        "functions": sorted(lm.FUNCTIONS), "limits": {
            "max_window_days": lab.MAX_WINDOW_DAYS, "gamma_min": lm.GAMMA_MIN, "gamma_max": lm.GAMMA_MAX, "histogram_bins": lm.HIST_BINS,
            "max_expression_chars": lm.MAX_EXPR_LEN, "analysis_scale_m": lab.ANALYSIS_SCALE_M, "fixed_reflectance_stretch": list(lm.FIXED_REFLECTANCE_STRETCH),
            "max_scenes_listed": lab.MAX_SCENES_LISTED, "gamma_formula": lm.GAMMA_FORMULA},
    }


@router.post("/expression/check", summary="Is this band-math expression valid? (no Earth Engine call)")
@limiter.limit("120/minute")
async def check_expression(req: ExpressionCheck, request: Request):
    return lm.check_expression(req.expression)


@router.post("/scenes", summary="Sentinel-2 scenes over the area and window (to pick one instead of a composite)")
@limiter.limit("20/minute")
async def scenes(req: ScenesRequest, request: Request):
    try:
        return await asyncio.to_thread(cached_compute, "image_lab_scenes", {"aoi": req.aoi_geojson, "s": req.start_date, "e": req.end_date},
                                       lambda: lab.list_scenes(req.aoi_geojson, req.start_date, req.end_date))
    except Exception as e:
        raise _fail(e, "Scene list")


@router.post("/render", summary="Map tiles for the chosen bands/index and display stretch")
@limiter.limit("60/minute")
async def render(req: RenderRequest, request: Request):
    try:
        spec = _spec(req.layer)
        return await asyncio.to_thread(lab.render_layer, req.aoi_geojson, req.start_date, req.end_date, req.scene_id, req.cloud_mask, spec)
    except Exception as e:
        raise _fail(e, "Render")


@router.post("/stats", summary="Statistics, suggested stretches and histogram for the chosen layer over the area")
@limiter.limit("20/minute")
async def stats(req: StatsRequest, request: Request):
    try:
        spec = _spec(req.layer, need_range=False)
        key = {**_src(req), "kind": spec["kind"], "bands": spec["bands"], "expr": spec.get("expression")}
        return await asyncio.to_thread(cached_compute, "image_lab_stats", key,
                                       lambda: lab.compute_stats(req.aoi_geojson, req.start_date, req.end_date, req.scene_id, req.cloud_mask, spec))
    except Exception as e:
        raise _fail(e, "Statistics")


@router.post("/spectrum", summary="Reflectance in all 12 Sentinel-2 bands at a pixel or averaged over the area")
@limiter.limit("60/minute")
async def spectrum(req: SpectrumRequest, request: Request):
    try:
        ast = None
        if req.expression:
            ast = lm.parse_expression(req.expression)
        if req.point is not None and not (isinstance(req.point.get("lat"), (int, float)) and isinstance(req.point.get("lon"), (int, float))
                                          and -90 <= req.point["lat"] <= 90 and -180 <= req.point["lon"] <= 180):
            raise ValueError("point needs a latitude (-90..90) and a longitude (-180..180).")
        key = {**_src(req), "point": req.point, "expr": req.expression and lm.to_string(ast)}
        return await asyncio.to_thread(cached_compute, "image_lab_spectrum", key,
                                       lambda: lab.compute_spectrum(req.aoi_geojson, req.start_date, req.end_date, req.scene_id, req.cloud_mask, req.point, ast))
    except Exception as e:
        raise _fail(e, "Spectrum")


@router.post("/export", summary="GeoTIFF of the raw values and a PNG of the picture as displayed")
@limiter.limit("10/minute")
async def export(req: ExportRequest, request: Request):
    try:
        spec = _spec(req.layer)
        return await asyncio.to_thread(lab.export_links, req.aoi_geojson, req.start_date, req.end_date, req.scene_id, req.cloud_mask, spec, req.scale)
    except Exception as e:
        raise _fail(e, "Export")
