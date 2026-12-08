"""field_check.py - the Earth Engine reads and the orchestration of the Field check (see field_check_math.py for what it does and, above all, does not do).

All Earth Engine access is in `_gather`; everything that decides anything is in field_check_math.py and is tested offline. The Earth Engine calls themselves have NOT been run live
(EE is not reachable from the development sandbox); the dataset ids (COPERNICUS/S2_SR_HARMONIZED, ESA/WorldCover/v200) and the helpers (_mask_s2_clouds, _index_image) are the ones
the rest of Vayu already uses.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any, Dict, Optional

import ee

from .. import gee_remote_sensing as rs
from ..gee_sampling import reduce_stats
from ..gee_client import _mask_s2_clouds
from . import engine_config as cfg
from . import field_check_math as fm

logger = logging.getLogger(__name__)

INDICES = ("ndre", "ndvi")
CROPLAND_CLASS = 40          # ESA WorldCover v200 class "Cropland" (see rs.WORLDCOVER_CLASSES)


def window_bounds(as_of: date) -> Dict[str, Dict[str, str]]:
    """The current window ends on `as_of` (inclusive) and the previous one is the same length immediately before it. Dates are 'YYYY-MM-DD', end exclusive."""
    n = cfg.FIELD_CHECK_WINDOW_DAYS
    cur_end = as_of + timedelta(days=1)
    cur_start = cur_end - timedelta(days=n)
    prev_start = cur_start - timedelta(days=n)
    f = lambda d: d.strftime("%Y-%m-%d")
    return {"current": {"start": f(cur_start), "end_excl": f(cur_end)}, "previous": {"start": f(prev_start), "end_excl": f(cur_start)}}


def _composite(wide, field, start: str, end_excl: str):
    """(index image with bands NDRE and NDVI, number of Sentinel-2 scenes over the field) for one window; (None, 0) when there is no scene. Cloud, shadow and cirrus are masked per pixel."""
    col = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterDate(start, end_excl)
    scenes = int(col.filterBounds(field).size().getInfo() or 0)
    if scenes == 0:
        return None, 0
    comp = col.filterBounds(wide).map(_mask_s2_clouds).median()
    return rs._index_image(comp, "ndre").addBands(rs._index_image(comp, "ndvi")), scenes


def _get(stats: Dict[str, Any], key: str):
    return stats.get(key)


def _gather(field, windows: Dict[str, Dict[str, str]]) -> Dict[str, Any]:
    """Every number the verdict needs, as plain Python. Neighbours = cropland (WorldCover class 40) within the buffer, excluding the field itself. Missing stays None."""
    wide = field.buffer(cfg.FIELD_CHECK_PEER_BUFFER_M)
    ring = wide.difference(field)
    crop = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map").eq(CROPLAND_CLASS)
    scale = cfg.FIELD_CHECK_SCALE_M
    pcts = list(cfg.FIELD_CHECK_PERCENTILES)
    cur_img, cur_scenes = _composite(wide, field, windows["current"]["start"], windows["current"]["end_excl"])
    prev_img, prev_scenes = _composite(wide, field, windows["previous"]["start"], windows["previous"]["end_excl"])
    out: Dict[str, Any] = {
        "windows": {"current": {**windows["current"], "scenes": cur_scenes}, "previous": {**windows["previous"], "scenes": prev_scenes}},
        "field_pixels": 0, "peer_pixels": 0, "indices": {k: {"field_cur": None, "field_prev": None, "peer_cur_median": None, "peer_prev_median": None,
                                                              "peer_percentiles": {}, "patch_share": None} for k in INDICES},
    }
    if cur_img is None:
        return out
    median_count = ee.Reducer.median().combine(ee.Reducer.count(), sharedInputs=True)
    pct_count = ee.Reducer.percentile(pcts).combine(ee.Reducer.count(), sharedInputs=True)
    f_cur, _ = reduce_stats(cur_img, field, median_count, scale)
    p_cur, _ = reduce_stats(cur_img.updateMask(crop), ring, pct_count, scale)
    f_prev = p_prev = {}
    if prev_img is not None:
        f_prev, _ = reduce_stats(prev_img, field, median_count, scale)
        p_prev, _ = reduce_stats(prev_img.updateMask(crop), ring, median_count, scale)
    for k in INDICES:
        K = k.upper()
        d = out["indices"][k]
        d["field_cur"], d["field_prev"] = _get(f_cur, f"{K}_median"), _get(f_prev, f"{K}_median")
        d["peer_percentiles"] = {p: _get(p_cur, f"{K}_p{p}") for p in pcts}
        d["peer_cur_median"] = d["peer_percentiles"].get(50)
        d["peer_prev_median"] = _get(p_prev, f"{K}_median")
        low = d["peer_percentiles"].get(cfg.FIELD_CHECK_LOW_PERCENTILE)
        if low is not None and d["field_cur"] is not None:
            share, _ = reduce_stats(cur_img.select(K).lt(ee.Number(low)), field, ee.Reducer.mean(), scale)
            d["patch_share"] = _get(share, K)
    # Conservative counts: a pixel must have both indices to count (red-edge B5 is the limiting band).
    out["field_pixels"] = min(int(f_cur.get(f"{k.upper()}_count") or 0) for k in INDICES)
    out["peer_pixels"] = min(int(p_cur.get(f"{k.upper()}_count") or 0) for k in INDICES)
    return out


def compute_field_check(aoi_geojson: Dict[str, Any], as_of: Optional[str] = None) -> Dict[str, Any]:
    """One field against the cropland around it. Returns the verdict from field_check_math.assess plus the date, the field's area and the method. Never says why a field stands out."""
    today = date.today()
    as_of_d = datetime.strptime(as_of, "%Y-%m-%d").date() if as_of else today
    if as_of_d > today:
        raise ValueError(f"as_of {as_of} is in the future.")
    field = rs._polygon_geometry(aoi_geojson)
    area_ha = rs._region_area_km2(field) * 100.0
    if area_ha > cfg.FIELD_CHECK_MAX_FIELD_HA:
        raise ValueError(f"The area is {area_ha:.0f} ha; the field check compares ONE field (at most {cfg.FIELD_CHECK_MAX_FIELD_HA:.0f} ha) with the fields around it. Draw a single field.")
    windows = window_bounds(as_of_d)
    logger.info(f"agri field_check as_of={as_of_d} area_ha={area_ha:.2f}")
    result = fm.assess(_gather(field, windows))
    result.update({
        "as_of": as_of_d.strftime("%Y-%m-%d"), "field_area_ha": round(area_ha, 2),
        "method": (
            f"Sentinel-2 SR (COPERNICUS/S2_SR_HARMONIZED), cloud, shadow and cirrus masked with the scene classification layer; per-pixel median over two consecutive "
            f"{cfg.FIELD_CHECK_WINDOW_DAYS}-day windows ending {as_of_d}. NDRE (red-edge) and NDVI at {cfg.FIELD_CHECK_SCALE_M} m. The field's median is compared with the pixel "
            f"distribution (percentiles {', '.join(str(p) for p in cfg.FIELD_CHECK_PERCENTILES)}) of {cfg.FIELD_CHECK_LANDCOVER} within {cfg.FIELD_CHECK_PEER_BUFFER_M} m, excluding the field. "
            "A field 'stands out' only if BOTH indices show it in the lowest tenth of its neighbours, patchy, or falling faster than they are. Design thresholds are labelled ESTIMATE in engine_config.py."
        ),
    })
    return result
