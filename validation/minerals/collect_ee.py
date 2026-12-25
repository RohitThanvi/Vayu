"""Collect the model's features at points from Earth Engine. Needs `pip install earthengine-api` and `earthengine authenticate` (e.g. on Colab or Kaggle).

MOCK-TESTED ONLY: this file has not been run against live Earth Engine. Run it on ONE small points file first and look at the output before a big run.

Features (the same six layers, bands and exponents as the Spectra "Mineral Indicators" tool; test_minerals.py checks they match its registry):
  iron_oxide B4/B2, clay B11/B12, ferrous B8A/B11 (experimental)      Sentinel-2, median of the date window
  quartz E11^2/(E10 x E12), carbonate E13/E14, mafic E12 x E14^3/E13^4  ASTER Global Emissivity Dataset v3, a fixed 2000-2008 mean (does NOT depend on the date window)
    each = mean of the valid bare-ground pixels inside a BUFFER_M circle around the point
  valid_fraction                                                       share of the circle that is valid bare ground (0..1). Low = the ratios rest on little ground.
  elevation_m, slope_deg                                               Copernicus GLO-30 DEM, mean in the circle (the DEM mosaic gets its projection restored first, or slope comes out ~25x too small)
One date window for ALL points (deposits and background alike) so the two classes see the same season. The thermal layers are 100 m data, so a 500 m circle holds only a few of their pixels.
"""
from __future__ import annotations

import argparse
import sys
from typing import Any, Dict, List

import pandas as pd

BUFFER_M = 500          # ESTIMATE: radius of the circle around each point
SCALE_M = 20
NDVI_MASK_MAX = 0.3     # same as the Spectra tool
EXCLUDED_WORLDCOVER = (50, 70, 80, 90, 95)
S2, GED = "sentinel2", "aster_ged"
SPECS = {   # id: (source, numerator {band: exponent}, denominator {band: exponent})  - mirrors backend/app/services/alteration_math.INDICATORS
    "iron_oxide": (S2, {"B4": 1}, {"B2": 1}),
    "clay": (S2, {"B11": 1}, {"B12": 1}),
    "ferrous": (S2, {"B8A": 1}, {"B11": 1}),
    "quartz": (GED, {"emissivity_band11": 2}, {"emissivity_band10": 1, "emissivity_band12": 1}),
    "carbonate": (GED, {"emissivity_band13": 1}, {"emissivity_band14": 1}),
    "mafic": (GED, {"emissivity_band12": 1, "emissivity_band14": 3}, {"emissivity_band13": 4}),
}
S2_COLLECTION = "COPERNICUS/S2_SR_HARMONIZED"
GED_ID = "NASA/ASTER_GED/AG100_003"
DEM = "COPERNICUS/DEM/GLO30_2024_1"
WORLDCOVER = "ESA/WorldCover/v200"


def _mask_clouds(img, ee):
    scl = img.select("SCL")
    return img.updateMask(scl.neq(3).And(scl.neq(8)).And(scl.neq(9)).And(scl.neq(10))).divide(10000)


def _product(image, spec: Dict[str, int]):
    out = None
    for band, e in spec.items():
        b = image.select(band)
        term = b.pow(e) if e != 1 else b
        out = term if out is None else out.multiply(term)
    return out


def build_feature_image(ee, start: str, end: str, region=None):
    """One image with the six indicator bands (masked to valid bare ground), valid (1/0, unmasked), elevation_m, slope_deg."""
    col = ee.ImageCollection(S2_COLLECTION).filterDate(start, end).map(lambda i: _mask_clouds(i, ee))
    if region is not None:
        col = col.filterBounds(region)
    comp = col.median()
    ground = comp.normalizedDifference(["B8", "B4"]).lt(NDVI_MASK_MAX)
    wc = ee.ImageCollection(WORLDCOVER).first().select("Map")
    for c in EXCLUDED_WORLDCOVER:
        ground = ground.And(wc.neq(c))
    sources = {S2: comp, GED: ee.Image(GED_ID)}
    bands = []
    for k, (src, num, den) in SPECS.items():
        d = _product(sources[src], den)
        bands.append(_product(sources[src], num).divide(d).updateMask(d.gt(0)).updateMask(ground).rename(k))      # a zero denominator or a data gap is masked, never a value
    coll = ee.ImageCollection(DEM).select("DEM")
    dem = coll.mosaic().setDefaultProjection(coll.first().projection())          # restore the projection before any neighbourhood operation
    slope = ee.Terrain.slope(dem)
    return ee.Image.cat(bands + [ground.unmask(0).rename("valid"), dem.rename("elevation_m"), slope.rename("slope_deg")])


def sample_points(ee, points: pd.DataFrame, start: str, end: str, buffer_m: int = BUFFER_M, chunk: int = 200) -> pd.DataFrame:
    img = build_feature_image(ee, start, end)
    rows: List[Dict[str, Any]] = []
    for i in range(0, len(points), chunk):
        part = points.iloc[i:i + chunk]
        feats = [ee.Feature(ee.Geometry.Point([float(r.lon), float(r.lat)]).buffer(buffer_m), {"row": int(idx)}) for idx, r in part.iterrows()]
        out = img.reduceRegions(collection=ee.FeatureCollection(feats), reducer=ee.Reducer.mean(), scale=SCALE_M).getInfo()
        for f in out["features"]:
            p = f["properties"]
            rows.append({"row": p["row"], **{k: p.get(k) for k in SPECS}, "valid_fraction": p.get("valid"), "elevation_m": p.get("elevation_m"), "slope_deg": p.get("slope_deg")})
    feats_df = pd.DataFrame(rows).set_index("row")
    res = points.join(feats_df)
    for c in SPECS:
        res.loc[res["valid_fraction"].fillna(0) <= 0, c] = None          # no valid ground in the circle: unknown, never 0
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--points", required=True, help="CSV with lon, lat, label (1 = known deposit, 0 = background)")
    ap.add_argument("--start", required=True); ap.add_argument("--end", required=True)
    ap.add_argument("--out", required=True); ap.add_argument("--project", default=None, help="Google Cloud project for Earth Engine")
    ap.add_argument("--buffer-m", type=int, default=BUFFER_M)
    a = ap.parse_args(argv)
    import ee
    ee.Initialize(project=a.project) if a.project else ee.Initialize()
    pts = pd.read_csv(a.points)
    if not {"lon", "lat", "label"} <= set(pts.columns):
        print("points CSV needs lon, lat, label", file=sys.stderr); return 2
    sample_points(ee, pts, a.start, a.end, a.buffer_m).to_csv(a.out, index=False)
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
