"""Image Lab — Earth Engine side. The user picks bands / an index / a stretch; we build the image, return map tiles, the histogram behind the
stretch, a spectral signature, the scenes available and the export links.

TESTED WITH A STAND-IN ONLY: Earth Engine is not reachable from the development sandbox, so every `ee` call here is mock-tested (see
tests/test_image_lab.py: a small numpy-backed fake that applies the same arithmetic and masks). Nothing here has run against live Earth Engine yet.

Sentinel-2 SR Harmonized only (COPERNICUS/S2_SR_HARMONIZED, bands B1-B12 without B10, reflectance = DN/10000). No Landsat yet: its band centres
have not been checked against the catalogue. Cloud/shadow/cirrus are masked with the Scene Classification Layer (same rule as the rest of VAYU),
and the user can switch that off. A median composite of the chosen window is the default; a single scene can be chosen instead.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import ee

from . import image_lab_math as lm
from . import gee_remote_sensing as rs
from .gee_client import _cap_end_date, _mask_s2_clouds, _polygon_geometry, _validate_date_range
from .gee_sampling import has_values, num, reduce_stats, sampling_note  # noqa: F401  (num kept for callers/tests)

logger = logging.getLogger(__name__)

COLLECTION = "COPERNICUS/S2_SR_HARMONIZED"
ANALYSIS_SCALE_M = 20            # the area-mean spectrum is computed at the 20 m grid (the coarser of the 10/20 m bands)
STATS_SCALE_M = 30               # ESTIMATE (a speed / precision trade-off, not measured): statistics only choose a stretch and draw a histogram, so a coarser grid is enough
SCENE_COUNT_TTL_S = 600          # the "how many scenes" answer is reused for this long (a new scene arriving in 10 minutes does not matter for a preview)
SCENE_COUNT_MAX = 256
POINT_SCALE_M = 10
MAX_WINDOW_DAYS = 366
MAX_SCENES_LISTED = 120
THUMB_PIXELS = 1024
_SCENE_ID = re.compile(r"^[0-9A-Za-z_]{8,80}$")

# ── scene-count cache: stats, render, spectrum and export for the same area and window each used to ask Earth Engine "how many scenes?" again
_now = time.monotonic
_count_cache: Dict[str, Tuple[float, int]] = {}


def _count_key(aoi: Any, start: Optional[str], end: Optional[str]) -> str:
    return hashlib.sha1(json.dumps([aoi, start, end], sort_keys=True, default=str).encode()).hexdigest()


def _scene_count(col: Any, key: Optional[str]) -> int:
    """Number of scenes in the filtered collection. A non-zero answer is remembered for SCENE_COUNT_TTL_S; ZERO is never remembered (so a retry sees new imagery)."""
    now = _now()
    if key:
        hit = _count_cache.get(key)
        if hit and now - hit[0] < SCENE_COUNT_TTL_S:
            return hit[1]
    count = col.size().getInfo()
    if key and count:
        if len(_count_cache) >= SCENE_COUNT_MAX:
            _count_cache.pop(min(_count_cache, key=lambda k: _count_cache[k][0]))
        _count_cache[key] = (now, count)
    return count


# ──────────────────────────────────────────────────────────────────────────────────────────────── expression backend
class EEOps:
    """Band-math operations on Earth Engine images, mirroring image_lab_math.compile_expression's contract. A pixel with no defined value is masked."""

    def __init__(self, image: Any):
        self.image = image

    @staticmethod
    def _img(x: Any) -> Any:
        return ee.Image.constant(x) if isinstance(x, (int, float)) else x

    def var(self, name: str) -> Any:
        return self.image.select(name)

    def neg(self, a: Any) -> Any:
        return a.multiply(-1)

    def add(self, a: Any, b: Any) -> Any:
        return self._img(a).add(b)

    def sub(self, a: Any, b: Any) -> Any:
        return self._img(a).subtract(b)

    def mul(self, a: Any, b: Any) -> Any:
        return self._img(a).multiply(b)

    def div(self, a: Any, b: Any) -> Any:
        if isinstance(b, (int, float)):                      # a non-zero constant (compile_expression refuses a constant zero)
            return self._img(a).divide(b)
        return self._img(a).divide(b.updateMask(b.neq(0)))   # a zero denominator is masked, not infinity

    def pow(self, a: Any, b: Any) -> Any:
        a = self._img(a)
        if isinstance(b, (int, float)):
            integral = float(b) == int(b)
            if b < 0:
                base = a.updateMask(a.neq(0)) if integral else a.updateMask(a.gt(0))      # 1/0 has no value; neither has a fractional negative power of 0
            elif integral:
                base = a
            else:
                base = a.updateMask(a.gte(0))                                              # no real value for a negative base to a fractional power
        else:
            base = a.updateMask(a.gt(0))                                                   # a per-pixel exponent: only a positive base is safe
        return base.pow(b)

    def fn_sqrt(self, a: Any) -> Any:
        return a.updateMask(a.gte(0)).sqrt()

    def fn_abs(self, a: Any) -> Any:
        return a.abs()

    def fn_log(self, a: Any) -> Any:
        return a.updateMask(a.gt(0)).log()

    def fn_exp(self, a: Any) -> Any:
        return a.exp()

    def fn_min(self, a: Any, b: Any) -> Any:
        return self._img(a).min(self._img(b))

    def fn_max(self, a: Any, b: Any) -> Any:
        return self._img(a).max(self._img(b))


def expression_image(base: Any, ast: tuple) -> Any:
    out = lm.compile_expression(ast, EEOps(base))
    if isinstance(out, float):                               # cannot happen (parse_expression needs a band) but never fail silently
        raise ValueError("The expression has no per-pixel value.")
    return out.rename("expr")


# ──────────────────────────────────────────────────────────────────────────────────────────────── the image under the controls
def _check_source(aoi: Any, start: Optional[str], end: Optional[str], scene_id: Optional[str]) -> None:
    if not aoi:
        raise ValueError("Draw an area first.")
    if scene_id:
        if not _SCENE_ID.match(scene_id):
            raise ValueError("That scene id is not valid.")
        return
    if not start or not end:
        raise ValueError("Choose a start and an end date (or one scene).")
    _validate_date_range(start, end)
    days = (datetime.date.fromisoformat(end) - datetime.date.fromisoformat(start)).days
    if days > MAX_WINDOW_DAYS:
        raise ValueError(f"Choose a window of at most {MAX_WINDOW_DAYS} days (a median of a longer window mixes seasons).")


def _prepare(img: Any, cloud_mask: bool) -> Any:
    out = _mask_s2_clouds(img) if cloud_mask else img.divide(lm.REFLECTANCE_DIVISOR)
    return out.select(list(lm.BAND_IDS))


def source_image(region: Any, start: Optional[str], end: Optional[str], scene_id: Optional[str], cloud_mask: bool, count_key: Optional[str] = None) -> Tuple[Any, Dict[str, Any]]:
    """(12-band reflectance image, what it is made of). Raises ValueError when there is no imagery (never returns an empty image)."""
    info: Dict[str, Any] = {"collection": COLLECTION, "cloud_mask": bool(cloud_mask), "reflectance_scale": "DN / 10000"}
    if scene_id:
        info.update(mode="single_scene", scene_id=scene_id)
        return _prepare(ee.Image(f"{COLLECTION}/{scene_id}"), cloud_mask), info
    col = ee.ImageCollection(COLLECTION).filterBounds(region).filterDate(ee.Date(start), _cap_end_date(end))
    count = _scene_count(col, count_key)
    if not count:
        raise ValueError(f"No Sentinel-2 imagery found for {start} to {end} over this area. Try a wider window.")
    info.update(mode="median_composite", scene_count=count, start=start, end=end)
    return col.map(lambda i: _prepare(i, cloud_mask)).median(), info


def display_image(base: Any, spec: Dict[str, Any]) -> Tuple[Any, List[str]]:
    """(the image the stretch applies to, channel labels). rgb: 3 channels; single: 1; expression: 1."""
    if spec["kind"] == "rgb":
        names = [f"ch{i}" for i in range(3)]
        sel = [base.select(b).rename(n) for b, n in zip(spec["bands"], names)]
        return ee.Image.cat(sel), [f"{c} ({b})" for c, b in zip("RGB", spec["bands"])]
    if spec["kind"] == "single":
        return base.select(spec["bands"][0]).rename("ch0"), [spec["bands"][0]]
    return expression_image(base, spec["ast"]).rename("ch0"), [spec["expression"]]


# ──────────────────────────────────────────────────────────────────────────────────────────────── operations
def render_layer(aoi: Dict[str, Any], start: Optional[str], end: Optional[str], scene_id: Optional[str], cloud_mask: bool, spec: Dict[str, Any]) -> Dict[str, Any]:
    _check_source(aoi, start, end, scene_id)
    region = _polygon_geometry(aoi)
    base, info = source_image(region, start, end, scene_id, cloud_mask, _count_key(aoi, start, end))
    img, _ = display_image(base, spec)
    styled, vis = _styled(img, spec)
    mapid = styled.getMapId(vis)
    return {"tile_url": mapid["tile_fetcher"].url_format, "vis_params": vis, "gamma": spec["gamma"], "source": info, "layer": _layer_summary(spec),
            "note": "Display only: the stretch, gamma and colours change how the numbers are drawn, not the numbers."}


def _styled(img: Any, spec: Dict[str, Any]) -> Tuple[Any, Dict[str, Any]]:
    """(image, visualisation parameters) to hand to Earth Engine. Gamma is applied HERE, to the stretched 0..1 value of each channel, and Earth Engine's own
    gamma option is never sent (it is refused with a palette, and its direction is undocumented). With gamma 1 the image is untouched and Earth Engine
    does the stretch; otherwise each channel becomes clip((v - min) / (max - min), 0, 1) ^ (1 / gamma) and Earth Engine maps 0..1. Masked pixels stay masked."""
    rgb = spec["kind"] == "rgb"
    vis = lm.build_vis(spec)
    if rgb:
        vis["bands"] = ["ch0", "ch1", "ch2"]
    if spec["gamma"] == 1.0:
        return img, vis
    exponent = lm.gamma_exponent(spec["gamma"])
    chans = []
    for i in range(3 if rgb else 1):
        name = f"ch{i}"
        lo, hi = spec["min"][i], spec["max"][i]
        chans.append(img.select(name).subtract(lo).divide(hi - lo).clamp(0, 1).pow(exponent).rename(name))
    vis["min"], vis["max"] = 0, 1
    return ee.Image.cat(chans), vis


def _layer_summary(spec: Dict[str, Any]) -> Dict[str, Any]:
    return {"kind": spec["kind"], "bands": spec["bands"], **({"expression": spec["expression"]} if spec["kind"] == "expression" else {})}


def _histograms(img: Any, region: Any, ranges: Dict[str, Tuple[float, float]]) -> Dict[str, Any]:
    """Fixed-range histograms of several channels in a single Earth Engine request. A failure leaves the statistics intact: the histograms are None."""
    if not ranges:
        return {}
    try:
        parts = {name: img.select(name).reduceRegion(reducer=ee.Reducer.fixedHistogram(lo, hi, lm.HIST_BINS), geometry=region, bestEffort=True,
                                                     scale=STATS_SCALE_M, maxPixels=1e9, tileScale=4) for name, (lo, hi) in ranges.items()}
        out = ee.Dictionary(parts).getInfo() or {}
    except Exception as e:
        logger.warning(f"image lab histogram request failed: {type(e).__name__}: {e}")
        return {}
    return {name: (out.get(name) or {}).get(name) for name in ranges}


def compute_stats(aoi: Dict[str, Any], start: Optional[str], end: Optional[str], scene_id: Optional[str], cloud_mask: bool, spec: Dict[str, Any]) -> Dict[str, Any]:
    """Per-channel statistics and histogram over the AOI for the layer as chosen (min/max/gamma of the spec are not used here)."""
    _check_source(aoi, start, end, scene_id)
    region = _polygon_geometry(aoi)
    base, info = source_image(region, start, end, scene_id, cloud_mask, _count_key(aoi, start, end))
    img, labels = display_image(base, spec)
    names = [f"ch{i}" for i in range(len(labels))]
    valid = img.select("ch0").mask().rename("valid")
    reducer = (ee.Reducer.mean().combine(ee.Reducer.stdDev(), sharedInputs=True).combine(ee.Reducer.minMax(), sharedInputs=True)
               .combine(ee.Reducer.percentile(list(lm.PERCENTILES)), sharedInputs=True))
    raw, sampling = reduce_stats(ee.Image.cat([img, valid]), region, reducer, STATS_SCALE_M)
    channels, ranges = [], {}
    for name, label in zip(names, labels):
        st = lm.channel_stats(name, raw)
        st["label"] = label
        st["suggested"] = lm.suggest_stretches(st)
        rng = lm.histogram_range(st) if sampling == "aoi" else None       # one pixel under the centre has no histogram worth drawing
        if rng is not None:
            ranges[name] = rng
        st["histogram"], st["histogram_note"] = None, "No histogram: this channel has no data, or no spread, over the area."
        channels.append((name, st))
    hists = _histograms(img, region, ranges)                              # ALL channels in ONE Earth Engine request
    out_channels = []
    for name, st in channels:
        if name in ranges:
            lo, hi = ranges[name]
            hist = lm.parse_fixed_histogram(hists.get(name), lo, hi, lm.HIST_BINS)
            st["histogram"] = hist
            st["histogram_note"] = None if hist else "The histogram could not be read back from Earth Engine."
        out_channels.append(st)
    channels = out_channels
    return {
        "layer": _layer_summary(spec), "source": info, "channels": channels,
        "valid_pixel_fraction": lm._r(raw.get("valid_mean"), 4), "scale_m": STATS_SCALE_M,
        "sampling": sampling, "sampling_note": sampling_note(sampling, STATS_SCALE_M / 1000.0, "Sentinel-2"),
        "has_data": any(c["has_data"] for c in channels),
        "note": "Statistics are over the pixels that are not masked. The histogram covers the 1st to 99th percentile range plus a 10% margin; values outside it are left out of the bars.",
    }


def compute_spectrum(aoi: Dict[str, Any], start: Optional[str], end: Optional[str], scene_id: Optional[str], cloud_mask: bool,
                     point: Optional[Dict[str, float]] = None, expression_ast: Optional[tuple] = None) -> Dict[str, Any]:
    """Reflectance in the 12 bands: at one pixel (point) or the AOI mean +- standard deviation. Optionally the value of a band-math expression too."""
    _check_source(aoi, start, end, scene_id)
    region = _polygon_geometry(aoi)
    base, info = source_image(region, start, end, scene_id, cloud_mask, _count_key(aoi, start, end))
    out: Dict[str, Any] = {"source": info, "bands": [], "expression_value": None}
    if point is not None:
        geom = ee.Geometry.Point([point["lon"], point["lat"]])
        stack = base if expression_ast is None else ee.Image.cat([base, expression_image(base, expression_ast)])
        raw = stack.reduceRegion(reducer=ee.Reducer.first(), geometry=geom, scale=POINT_SCALE_M, maxPixels=1e6).getInfo() or {}
        out["mode"], out["point"] = "point", {"lat": point["lat"], "lon": point["lon"]}
        out["bands"] = lm.spectrum_rows(raw)
        out["expression_value"] = lm._r(raw.get("expr"))
        out["note"] = ("One pixel on the 10 m grid (20 m and 60 m bands are resampled to it). A single pixel is noisy: compare several points or use the area mean.")
    else:
        reducer = ee.Reducer.mean().combine(ee.Reducer.stdDev(), sharedInputs=True)
        stack = base if expression_ast is None else ee.Image.cat([base, expression_image(base, expression_ast)])
        raw, sampling = reduce_stats(stack, region, reducer, ANALYSIS_SCALE_M)
        out["mode"], out["sampling"] = "aoi", sampling
        out["bands"] = lm.spectrum_rows({b: raw.get(f"{b}_mean") for b in lm.BAND_IDS})
        for row in out["bands"]:
            row["std"] = lm._r(raw.get(f"{row['band']}_stdDev"), 4)
        out["expression_value"] = lm._r(raw.get("expr_mean"))
        out["sampling_note"] = sampling_note(sampling, ANALYSIS_SCALE_M / 1000.0, "Sentinel-2")
        out["note"] = "Mean and standard deviation over the unmasked pixels of the area."
    out["has_data"] = any(r["reflectance"] is not None for r in out["bands"])
    out["wavelength_note"] = "Centre wavelengths are Sentinel-2A's (Sentinel-2B differs by up to about 17 nm)."
    return out


def list_scenes(aoi: Dict[str, Any], start: str, end: str) -> Dict[str, Any]:
    _check_source(aoi, start, end, None)
    region = _polygon_geometry(aoi)
    rows = rs._scene_provenance(region, start, end)
    clean = [{"id": r.get("id"), "date": r.get("date"), "cloud_pct": lm._r(r.get("cloud_pct"), 1)} for r in rows if r.get("id")]
    return {"scenes": clean[:MAX_SCENES_LISTED], "total": len(clean), "truncated": len(clean) > MAX_SCENES_LISTED,
            "note": "Cloud % is the granule's own metadata figure, not a measure over your area."}


def export_links(aoi: Dict[str, Any], start: Optional[str], end: Optional[str], scene_id: Optional[str], cloud_mask: bool, spec: Dict[str, Any], scale: int) -> Dict[str, Any]:
    """GeoTIFF of the raw values (georeferenced) and a PNG of the picture as displayed (not georeferenced). Either may be None when too large."""
    _check_source(aoi, start, end, scene_id)
    if not 10 <= scale <= 100:
        raise ValueError("Export scale must be between 10 and 100 metres per pixel.")
    region = _polygon_geometry(aoi)
    base, info = source_image(region, start, end, scene_id, cloud_mask, _count_key(aoi, start, end))
    img, labels = display_image(base, spec)
    tif = rs._download_url(img, region, scale)
    styled, vis = _styled(img, spec)
    png = None
    try:
        png = styled.visualize(**vis).getThumbURL({"region": region, "dimensions": THUMB_PIXELS, "format": "png"})
    except Exception as e:                                   # too large / not renderable: say so, do not fail the request
        logger.warning(f"image lab png export failed: {type(e).__name__}: {e}")
    return {
        "geotiff_url": tif, "png_url": png, "scale_m": scale, "channels": labels, "source": info,
        "notes": ["GeoTIFF: raw (unstretched) values of the channels listed, georeferenced, "
                  + ("reflectance 0-1." if spec["kind"] != "expression" else "values of your expression."),
                  "PNG: the picture exactly as displayed with your stretch; it is not georeferenced and is not for measurement."]
                 + ([] if tif else ["The GeoTIFF is unavailable: the area is probably too large at this scale. Choose a coarser scale or a smaller area."]),
    }
