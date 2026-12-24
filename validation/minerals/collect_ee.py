"""Collect the model's features at points from Earth Engine. Needs `pip install earthengine-api` and `earthengine authenticate` (e.g. on Colab or Kaggle).

MOCK-TESTED ONLY: this file has not been run against live Earth Engine. Run it on ONE small points file first and look at the output before a big run.

Features (the same bands and ratios as the Spectra "Mineral Alteration Indicators" tool; test_minerals.py checks they match):
  iron_oxide B4/B2, clay B11/B12, ferrous B8A/B11 (experimental)  - mean of the valid bare-ground pixels inside a BUFFER_M circle around the point
  valid_fraction                                                  - share of the circle that is valid bare ground (0..1). Low = the ratios rest on little ground.
  elevation_m, slope_deg                                          - Copernicus GLO-30 DEM, mean in the circle (the DEM mosaic gets its projection restored first, or slope comes out ~25x too small)
One date window for ALL points (deposits and background alike) so the two classes see the same season.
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
BANDS = {"iron_oxide": ("B4", "B2"), "clay": ("B11", "B12"), "ferrous": ("B8A", "B11")}
S2 = "COPERNICUS/S2_SR_HARMONIZED"
DEM = "COPERNICUS/DEM/GLO30_2024_1"
WORLDCOVER = "ESA/WorldCover/v200"


def _mask_clouds(img, ee):
    scl = img.select("SCL")
    return img.updateMask(scl.neq(3).And(scl.neq(8)).And(scl.neq(9)).And(scl.neq(10))).divide(10000)


def build_feature_image(ee, start: str, end: str, region=None):
    """One image with bands iron_oxide, clay, ferrous (masked to valid bare ground), valid (1/0, unmasked), elevation_m, slope_deg."""
    col = ee.ImageCollection(S2).filterDate(start, end).map(lambda i: _mask_clouds(i, ee))
    if region is not None:
        col = col.filterBounds(region)
    comp = col.median()
    ground = comp.normalizedDifference(["B8", "B4"]).lt(NDVI_MASK_MAX)
    wc = ee.ImageCollection(WORLDCOVER).first().select("Map")
    for c in EXCLUDED_WORLDCOVER:
        ground = ground.And(wc.neq(c))
    ratios = {}
    for k, (num, den) in BANDS.items():
        d = comp.select(den)
        ratios[k] = comp.select(num).divide(d).updateMask(d.gt(0))
    valid = ground
    for r in ratios.values():
        valid = valid.And(r.mask())
    bands = [ratios[k].updateMask(valid).rename(k) for k in BANDS]
    coll = ee.ImageCollection(DEM).select("DEM")
    dem = coll.mosaic().setDefaultProjection(coll.first().projection())          # restore the projection before any neighbourhood operation
    slope = ee.Terrain.slope(dem)
    return ee.Image.cat(bands + [valid.unmask(0).rename("valid"), dem.rename("elevation_m"), slope.rename("slope_deg")])


def sample_points(ee, points: pd.DataFrame, start: str, end: str, buffer_m: int = BUFFER_M, chunk: int = 200) -> pd.DataFrame:
    img = build_feature_image(ee, start, end)
    rows: List[Dict[str, Any]] = []
    for i in range(0, len(points), chunk):
        part = points.iloc[i:i + chunk]
        feats = [ee.Feature(ee.Geometry.Point([float(r.lon), float(r.lat)]).buffer(buffer_m), {"row": int(idx)}) for idx, r in part.iterrows()]
        out = img.reduceRegions(collection=ee.FeatureCollection(feats), reducer=ee.Reducer.mean(), scale=SCALE_M).getInfo()
        for f in out["features"]:
            p = f["properties"]
            rows.append({"row": p["row"], "iron_oxide": p.get("iron_oxide"), "clay": p.get("clay"), "ferrous": p.get("ferrous"),
                         "valid_fraction": p.get("valid"), "elevation_m": p.get("elevation_m"), "slope_deg": p.get("slope_deg")})
    feats_df = pd.DataFrame(rows).set_index("row")
    res = points.join(feats_df)
    for c in ("iron_oxide", "clay", "ferrous"):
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
