"""geo.py - small pure-Python geometry helpers for the agent (no shapely: it is not in requirements.txt and the Render free tier is install-light).

Coordinates are GeoJSON order [lon, lat] in degrees. Area uses the spherical-excess formula on a sphere of radius 6371.0088 km, which is within about 0.5 % of the true area at city to district scale
(the ellipsoid is not used); the figure is reported as approximate. Rings that cross the antimeridian are not supported (not needed for the regions this product serves).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

EARTH_RADIUS_KM = 6371.0088
Ring = List[List[float]]


def ring_area_km2(ring: Sequence[Sequence[float]]) -> float:
    """Unsigned area of one closed ring in km2 (Chamberlain-Duquette spherical excess)."""
    if len(ring) < 4:
        return 0.0
    total = 0.0
    for (lon1, lat1), (lon2, lat2) in zip(ring, ring[1:]):
        total += math.radians(lon2 - lon1) * (2 + math.sin(math.radians(lat1)) + math.sin(math.radians(lat2)))
    return abs(total) * EARTH_RADIUS_KM ** 2 / 2


def polygon_area_km2(rings: Sequence[Ring]) -> float:
    """Outer ring minus holes."""
    if not rings:
        return 0.0
    return max(ring_area_km2(rings[0]) - sum(ring_area_km2(h) for h in rings[1:]), 0.0)


def geometry_area_km2(geom: Dict[str, Any]) -> float:
    t = (geom or {}).get("type")
    if t == "Polygon":
        return polygon_area_km2(geom["coordinates"])
    if t == "MultiPolygon":
        return sum(polygon_area_km2(p) for p in geom["coordinates"])
    return 0.0


def vertex_count(geom: Dict[str, Any]) -> int:
    t = (geom or {}).get("type")
    if t == "Polygon":
        return sum(len(r) for r in geom["coordinates"])
    if t == "MultiPolygon":
        return sum(len(r) for p in geom["coordinates"] for r in p)
    return 0


def bbox(geom: Dict[str, Any]) -> Optional[Tuple[float, float, float, float]]:
    """(west, south, east, north) or None."""
    pts: List[Sequence[float]] = []
    t = (geom or {}).get("type")
    if t == "Polygon":
        pts = [p for r in geom["coordinates"] for p in r]
    elif t == "MultiPolygon":
        pts = [p for poly in geom["coordinates"] for r in poly for p in r]
    elif t == "Point":
        pts = [geom["coordinates"]]
    if not pts:
        return None
    lons, lats = [p[0] for p in pts], [p[1] for p in pts]
    return (min(lons), min(lats), max(lons), max(lats))


def _perp_dist(p, a, b) -> float:
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def simplify_line(points: Sequence[Sequence[float]], tol: float) -> List[List[float]]:
    """Douglas-Peucker, iterative (no recursion limit), tolerance in degrees. End points are always kept."""
    n = len(points)
    if n < 3 or tol <= 0:
        return [list(p) for p in points]
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        i, j = stack.pop()
        far, idx = -1.0, -1
        for k in range(i + 1, j):
            d = _perp_dist(points[k], points[i], points[j])
            if d > far:
                far, idx = d, k
        if far > tol:
            keep[idx] = True
            stack.append((i, idx))
            stack.append((idx, j))
    return [list(p) for p, k in zip(points, keep) if k]


def simplify_ring(ring: Sequence[Sequence[float]], tol: float) -> Optional[Ring]:
    """A simplified closed ring, or None when it collapses (fewer than 4 points)."""
    pts = [list(p) for p in ring]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    if len(pts) < 3:
        return None
    # Douglas-Peucker on a closed ring: split at the two farthest-apart vertices so the closing edge is simplified too.
    far, a, b = -1.0, 0, 1
    step = max(1, len(pts) // 64)
    for i in range(0, len(pts), step):
        for j in range(i + 1, len(pts), step):
            d = math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
            if d > far:
                far, a, b = d, i, j
    first = simplify_line(pts[a:b + 1], tol)
    second = simplify_line(pts[b:] + pts[:a + 1], tol)
    out = first[:-1] + second[:-1]
    out.append(list(out[0]))
    return out if len(out) >= 4 else None


def simplify_geometry(geom: Dict[str, Any], tol: float) -> Optional[Dict[str, Any]]:
    """Polygon / MultiPolygon simplified at `tol` degrees; holes and parts that collapse are dropped; None if the outer shape collapses."""
    t = (geom or {}).get("type")

    def poly(rings):
        outer = simplify_ring(rings[0], tol)
        if outer is None:
            return None
        holes = [h for h in (simplify_ring(r, tol) for r in rings[1:]) if h is not None]
        return [outer] + holes

    if t == "Polygon":
        p = poly(geom["coordinates"])
        return {"type": "Polygon", "coordinates": p} if p else None
    if t == "MultiPolygon":
        parts = [p for p in (poly(r) for r in geom["coordinates"]) if p]
        return {"type": "MultiPolygon", "coordinates": parts} if parts else None
    return None


def circle_polygon(lat: float, lon: float, radius_km: float, n: int = 32) -> Dict[str, Any]:
    """A circle of the given radius around a point (plain trigonometry), for places OpenStreetMap only has as a point."""
    coords = []
    for i in range(n + 1):
        ang = 2 * math.pi * (i % n) / n
        d_lat = (radius_km / 111.0) * math.cos(ang)
        d_lon = (radius_km / (111.0 * max(math.cos(math.radians(lat)), 0.01))) * math.sin(ang)
        coords.append([lon + d_lon, lat + d_lat])
    return {"type": "Polygon", "coordinates": [coords]}


def is_valid_lonlat(geom: Dict[str, Any]) -> bool:
    t = (geom or {}).get("type")
    rings: List[Ring] = []
    if t == "Polygon":
        rings = list(geom.get("coordinates") or [])
    elif t == "MultiPolygon":
        rings = [r for p in geom.get("coordinates") or [] for r in p]
    else:
        return False
    if not rings:
        return False
    for r in rings:
        if len(r) < 4 or r[0] != r[-1]:
            return False
        for p in r:
            if len(p) < 2 or not (-180 <= p[0] <= 180 and -90 <= p[1] <= 90) or any(isinstance(v, bool) or not isinstance(v, (int, float)) or v != v for v in p[:2]):
                return False
    return True
