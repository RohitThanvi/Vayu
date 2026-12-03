import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import math
import pytest
from app.services.agri import assessment_v2_0 as a2, risk_assessment as ra


def square(lon, lat, d):
    return {"type": "Polygon", "coordinates": [[[lon - d, lat - d], [lon + d, lat - d], [lon + d, lat + d], [lon - d, lat + d], [lon - d, lat - d]]]}


def test_square_area_and_centroid():
    g = a2.aoi_centroid_and_area_km2(square(76.488, 29.961, 0.1))               # 0.2 deg x 0.2 deg
    want = (0.2 * 111.195) * (0.2 * 111.195 * math.cos(math.radians(29.961)))      # 22.239 km x 19.27 km
    assert g["area_km2"] == pytest.approx(want, rel=0.005) and g["lat"] == pytest.approx(29.961, abs=1e-6) and g["lon"] == pytest.approx(76.488, abs=1e-6)


def test_hole_is_subtracted_and_multipolygon_is_summed():
    outer = square(76.0, 30.0, 0.1)["coordinates"][0]
    hole = square(76.0, 30.0, 0.05)["coordinates"][0]
    full = a2.aoi_centroid_and_area_km2(square(76.0, 30.0, 0.1))["area_km2"]
    holed = a2.aoi_centroid_and_area_km2({"type": "Polygon", "coordinates": [outer, hole]})["area_km2"]
    assert holed == pytest.approx(full * 0.75, rel=1e-6)
    multi = a2.aoi_centroid_and_area_km2({"type": "MultiPolygon", "coordinates": [square(76.0, 30.0, 0.1)["coordinates"], square(77.0, 30.0, 0.1)["coordinates"]]})
    assert multi["area_km2"] == pytest.approx(2 * full, rel=1e-3) and multi["lon"] == pytest.approx(76.5, abs=1e-3)


def test_feature_wrappers_and_bad_input():
    f = {"type": "Feature", "geometry": square(76.0, 30.0, 0.1)}
    assert a2.aoi_centroid_and_area_km2({"type": "FeatureCollection", "features": [f]})["area_km2"] == pytest.approx(a2.aoi_centroid_and_area_km2(f)["area_km2"])
    with pytest.raises(ValueError):
        a2.aoi_centroid_and_area_km2({"type": "Point", "coordinates": [76, 30]})


def test_compute_original_is_unchanged_by_the_gather_split(monkeypatch):
    calls = {}
    monkeypatch.setattr(ra, "gather_risk_inputs", lambda aoi, as_of, profile: calls.setdefault("x", {"as_of": as_of, "errors": {}, "profile": {}}))
    monkeypatch.setattr(ra, "assemble_assessment", lambda x: {"assembled_from": x})
    assert ra.compute_risk_assessment({"a": 1}, "2026-12-03", {}) == {"assembled_from": {"as_of": "2026-12-03", "errors": {}, "profile": {}}}


def test_v2_0_entry_adds_geometry_and_keeps_original(monkeypatch):
    monkeypatch.setattr(ra, "gather_risk_inputs", lambda aoi, as_of, profile: {"as_of": "2026-12-03", "errors": {}, "profile": {}})
    seen = {}
    monkeypatch.setattr(a2, "assemble_v2_0", lambda x: seen.setdefault("x", x) and {"original": {}, "v2_0": {}})
    a2.compute_risk_assessment_v2_0(square(76.488, 29.961, 0.1), "2026-12-03", wells=[{"id": "w"}], aquifer="alluvium")
    x = seen["x"]
    assert x["wells"] == [{"id": "w"}] and x["aquifer"] == "alluvium" and x["lat"] == pytest.approx(29.961, abs=1e-6) and x["aoi_km2"] == pytest.approx(428.5, rel=0.01)
