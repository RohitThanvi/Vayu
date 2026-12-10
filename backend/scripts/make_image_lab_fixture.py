"""Regenerates frontend/ui-tests/fixtures/image_lab.json from the REAL backend code (catalogue endpoint, stats / render / spectrum / scenes / export
services), run against the numpy-backed fake Earth Engine used by the tests - so the response SHAPES the UI tests use cannot drift from the backend.
The numbers are synthetic scene values, not real imagery. Run:  python backend/scripts/make_image_lab_fixture.py"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "backend" / "tests")]

from fastapi import FastAPI                                  # noqa: E402
from fastapi.testclient import TestClient                    # noqa: E402

from app.api import image_lab_endpoints as ep                # noqa: E402
from app.core.rate_limit import limiter                      # noqa: E402
from app.services import image_lab as lab                    # noqa: E402
from app.services import image_lab_math as lm                # noqa: E402
from image_lab_fakes import FakeEE, FakeGeom, make_scene     # noqa: E402

lab.ee, lab._polygon_geometry, lab._cap_end_date = FakeEE, (lambda aoi: FakeGeom()), (lambda d: d)
AOI = {"type": "Polygon", "coordinates": [[[75, 26], [75.001, 26], [75.001, 26.001], [75, 26]]]}
S, E = "2026-10-01", "2026-11-30"


def spec(kind, bands=None, expression=None, lo=0.0, hi=0.3, palette=None):
    n = 3 if kind == "rgb" else 1
    return lm.validate_layer(kind, bands, expression, [lo] * n, [hi] * n, 1.0, palette)


FakeEE.reset()
FakeEE.collection_images = [make_scene(101), make_scene(102, cloudy=[0, 1])]
app = FastAPI(); app.state.limiter = limiter; app.include_router(ep.router, prefix="/api/v1")
client = TestClient(app)
fx = {"catalog": client.get("/api/v1/image-lab/catalog").json()}
fx["expr_ok"] = lm.check_expression("(B8-B4)/(B8+B4)")
fx["expr_bad"] = lm.check_expression("(B8-B4")
fx["stats_rgb"] = lab.compute_stats(AOI, S, E, None, True, spec("rgb", ["B4", "B3", "B2"]))
fx["stats_ndvi"] = lab.compute_stats(AOI, S, E, None, True, spec("expression", expression="(B8-B4)/(B8+B4)", lo=-0.2, hi=0.8, palette="rdylgn"))
fx["stats_single"] = lab.compute_stats(AOI, S, E, None, True, spec("single", ["B8"], palette="viridis", hi=0.5))
FakeEE.collection_images = [make_scene(103, cloudy=list(range(16)))]
fx["stats_nodata"] = lab.compute_stats(AOI, S, E, None, True, spec("single", ["B8"]))
FakeEE.collection_images = [make_scene(101), make_scene(102, cloudy=[0, 1])]
fx["render"] = lab.render_layer(AOI, S, E, None, True, spec("rgb", ["B4", "B3", "B2"]))
fx["spectrum_point"] = lab.compute_spectrum(AOI, S, E, None, True, {"lat": 1, "lon": 2})
fx["spectrum_point_expr"] = lab.compute_spectrum(AOI, S, E, None, True, {"lat": 1, "lon": 2}, lm.parse_expression("(B8-B4)/(B8+B4)"))
fx["spectrum_area"] = lab.compute_spectrum(AOI, S, E, None, True)
FakeEE.collection_images = [make_scene(104, cloudy=[5])]
fx["spectrum_masked"] = lab.compute_spectrum(AOI, S, E, None, True, {"lat": 1, "lon": 1})
lab.rs._scene_provenance = lambda region, s, e: [{"id": "20261005T050000_20261005T050500_T43RGP", "date": "2026-10-05", "cloud_pct": 3.2}, {"id": "20261010T050000_20261010T050500_T43RGP", "date": "2026-10-10", "cloud_pct": 41.7}]
fx["scenes"] = lab.list_scenes(AOI, S, E)
FakeEE.collection_images = [make_scene(101)]
fx["export"] = lab.export_links(AOI, S, E, None, True, spec("rgb", ["B4", "B3", "B2"]), 20)
FakeEE.download_too_large = True
fx["export_no_tif"] = lab.export_links(AOI, S, E, None, True, spec("rgb", ["B4", "B3", "B2"]), 20)

out = ROOT / "frontend" / "ui-tests" / "fixtures" / "image_lab.json"
out.write_text(json.dumps(fx, indent=1, sort_keys=True) + "\n")
print("wrote", out, len(out.read_text()), "bytes;", "stats_rgb channels:", [c["label"] for c in fx["stats_rgb"]["channels"]])
