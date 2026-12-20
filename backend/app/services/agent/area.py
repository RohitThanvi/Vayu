"""area.py - "Chennai" -> the polygon the agent will analyse, plus an honest account of what that polygon is.

AREA RULE (decided by the product owner): a place name means the place as generally known ("Chennai" is the city only, not the surrounding districts). The answer always says which boundary was used
(name, OpenStreetMap object, area in km2) so it can be corrected, and when the name matches more than one place the choice AND the alternatives are stated; nothing is guessed silently.

Source: Nominatim (OpenStreetMap). Facts checked against the Nominatim docs (read 2026-12-10), not memory:
  search parameters q, format=jsonv2, limit (max 40), addressdetails=1, polygon_geojson=1, polygon_threshold (simplification tolerance in degrees, topology preserved), countrycodes (ISO 3166-1 alpha-2);
  jsonv2 result fields osm_type, osm_id, category, type, display_name, place_rank, importance, boundingbox, lat, lon, address, and geojson (with polygon_geojson);
  usage policy: at most 1 request per second in total, a User-Agent that identifies the application, cache results, show "(c) OpenStreetMap contributors", no type-ahead, and the base URL must be switchable
  without a software update (here: the NOMINATIM_BASE_URL environment variable).
NOT RUN AGAINST THE LIVE SERVICE: the dev sandbox cannot reach it. The tests drive a stand-in that returns documented shapes, so they prove our selection/limit/ambiguity logic, not what OpenStreetMap actually returns for a name.
Nothing is invented: a boundary polygon is only ever what OpenStreetMap returned (simplified), or a clearly labelled circle when OpenStreetMap has only a point.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from dataclasses import dataclass, field, asdict
from typing import Any, Awaitable, Callable, Dict, List, Optional

import httpx

from . import geo

logger = logging.getLogger(__name__)

NOMINATIM_BASE_URL = os.getenv("NOMINATIM_BASE_URL", "https://nominatim.openstreetmap.org").rstrip("/")
USER_AGENT = "VAYU-Agent/1.0 (+https://github.com/RohitThanvi/Vayu)"
ATTRIBUTION = "Boundary data (c) OpenStreetMap contributors (ODbL)"
MIN_REQUEST_INTERVAL_S = 1.1            # policy: absolute maximum 1 request per second for the whole application; the margin is ours
CACHE_TTL_S = 30 * 24 * 3600            # ESTIMATE: administrative boundaries change rarely
MAX_AREA_KM2 = 5000.0                   # ESTIMATE: keeps one run inside what the existing Earth Engine tools handle (they sample at 100 m and let Earth Engine coarsen it further for large areas)
LARGE_AREA_KM2 = 1000.0                 # ESTIMATE: above this a coarser Earth Engine sampling becomes likely; the result says so
FALLBACK_RADIUS_KM = 2.0                # same default as the existing geocode_util
MAX_VERTICES = 2000                     # ESTIMATE: simplify before sending to Earth Engine
SIMPLIFY_TOLERANCES_DEG = [0.0001, 0.0002, 0.0005, 0.001, 0.002]      # ~11 m ... ~220 m
MAX_AREA_DRIFT_PCT = 2.0                # ESTIMATE: simplification may not change the area by more than this
BOUNDARY_CATEGORIES = {"boundary", "place"}
GENERIC_SUFFIXES = ("city", "town", "municipality", "district", "taluk", "tehsil", "metropolitan area", "metro")


class AreaError(Exception):
    """Base class; the message is written for the person asking."""


class PlaceNotFound(AreaError):
    pass


class GeocoderUnavailable(AreaError):
    pass


class AreaTooLarge(AreaError):
    pass


@dataclass
class Area:
    query: str
    name: str
    display_name: str
    osm_ref: Optional[str]
    category: Optional[str]
    place_type: Optional[str]
    source: str                              # "osm_boundary" | "osm_point_circle"
    geometry: Dict[str, Any]
    area_km2: float
    vertices_before: int
    vertices_after: int
    simplify_tolerance_deg: float
    simplification_area_change_pct: float
    ambiguous: bool = False
    alternatives: List[Dict[str, Any]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    attribution: str = ATTRIBUTION
    large: bool = False
    substituted_for: Optional[str] = None     # set when the first match was over the size limit and another boundary with the same name was used

    def public(self, with_geometry: bool = True) -> Dict[str, Any]:
        d = asdict(self)
        if not with_geometry:
            d.pop("geometry")
        return d

    def describe(self) -> str:
        what = "the OpenStreetMap boundary" if self.source == "osm_boundary" else f"a {FALLBACK_RADIUS_KM:g} km circle around the point (OpenStreetMap has no boundary polygon for this place)"
        return f"{self.name}: {what} {self.display_name!r}, about {self.area_km2:,.0f} km2"


FetchFn = Callable[[Dict[str, Any]], Awaitable[List[Dict[str, Any]]]]
_CACHE: Dict[str, Any] = {}
_throttle_lock: Optional[asyncio.Lock] = None
_last_request = 0.0


def normalise_query(q: str) -> str:
    return " ".join(re.sub(r"[^\w\s,.\-']", " ", (q or "").lower()).split())


def _strip_generic(q: str) -> str:
    for suf in GENERIC_SUFFIXES:
        if q.endswith(" " + suf):
            return q[: -len(suf) - 1].strip()
    return q


async def nominatim_fetch(params: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The one place that talks to Nominatim: serialised and spaced to stay under 1 request/second for the whole process."""
    global _throttle_lock, _last_request
    if _throttle_lock is None:
        _throttle_lock = asyncio.Lock()
    async with _throttle_lock:
        wait = MIN_REQUEST_INTERVAL_S - (time.monotonic() - _last_request)
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            async with httpx.AsyncClient(timeout=12, headers={"User-Agent": USER_AGENT}) as client:
                resp = await client.get(f"{NOMINATIM_BASE_URL}/search", params=params)
        except Exception as e:
            logger.warning("place-name service unreachable (%s): %s", NOMINATIM_BASE_URL, type(e).__name__)
            raise GeocoderUnavailable("The place-name service could not be reached.") from e
        finally:
            _last_request = time.monotonic()
    if resp.status_code >= 400:
        logger.warning("place-name service answered HTTP %s (%s): %s", resp.status_code, NOMINATIM_BASE_URL, str(getattr(resp, "text", "") or "")[:160].replace("\n", " "))
    if resp.status_code in (403, 429):
        raise GeocoderUnavailable("The place-name service is busy (too many requests). Try again in a minute.")
    if resp.status_code >= 400:
        raise GeocoderUnavailable(f"The place-name service returned an error (HTTP {resp.status_code}).")
    try:
        data = resp.json()
    except ValueError as e:
        raise GeocoderUnavailable("The place-name service returned something unreadable.") from e
    return data if isinstance(data, list) else []


def _head(display_name: str) -> str:
    return normalise_query((display_name or "").split(",")[0])


def _osm_ref(c: Dict[str, Any]) -> Optional[str]:
    t, i = c.get("osm_type"), c.get("osm_id")
    return f"{t}/{i}" if t and i is not None else None


def _qualifier(c: Dict[str, Any]) -> str:
    """What distinguishes two places of the same name: the state (or country) from the address breakdown, else the tail of the display name."""
    a = c.get("address") or {}
    return str(a.get("state") or a.get("country") or ", ".join((c.get("display_name") or "").split(",")[1:3]).strip() or "").strip().lower()


def pick_candidates(candidates: List[Dict[str, Any]], query: str) -> Dict[str, Any]:
    """Choose the place from Nominatim's list (already in Nominatim's own ranking order) and say whether the name is ambiguous.
    Only boundary/place objects count (not shops, roads, ...). A candidate with a polygon beats a point-only candidate of the same name. Ambiguous = two or more
    candidates carry the same name but different state/country qualifiers."""
    usable = [c for c in candidates if isinstance(c, dict) and c.get("category") in BOUNDARY_CATEGORIES]
    if not usable:
        return {"chosen": None, "alternatives": [], "ambiguous": False}
    first = usable[0]
    same = [c for c in usable if _head(c.get("display_name", "")) == _head(first.get("display_name", ""))]
    polys = [c for c in same if (c.get("geojson") or {}).get("type") in ("Polygon", "MultiPolygon")]
    chosen = polys[0] if polys else first
    quals = {_qualifier(c) for c in same}
    ambiguous = len(same) >= 2 and len(quals) >= 2
    alts = []
    if ambiguous:
        seen = {_osm_ref(chosen)}
        for c in same:
            if _osm_ref(c) in seen:
                continue
            seen.add(_osm_ref(c))
            alts.append({"display_name": c.get("display_name"), "osm_ref": _osm_ref(c), "qualifier": _qualifier(c)})
    return {"chosen": chosen, "alternatives": alts, "ambiguous": ambiguous}


def prepare_geometry(geom: Dict[str, Any]) -> Dict[str, Any]:
    """Simplify for Earth Engine: smallest tolerance that gets under MAX_VERTICES; refuse if the area would drift by more than MAX_AREA_DRIFT_PCT."""
    before_v, before_a = geo.vertex_count(geom), geo.geometry_area_km2(geom)
    if before_v <= MAX_VERTICES:
        return {"geometry": geom, "vertices_before": before_v, "vertices_after": before_v, "tolerance": 0.0, "area_change_pct": 0.0}
    for tol in SIMPLIFY_TOLERANCES_DEG:
        simp = geo.simplify_geometry(geom, tol)
        if simp is None:
            continue
        n = geo.vertex_count(simp)
        if n <= MAX_VERTICES:
            drift = abs(geo.geometry_area_km2(simp) - before_a) / before_a * 100 if before_a else 0.0
            if drift > MAX_AREA_DRIFT_PCT:
                raise AreaError(f"The boundary is too detailed to simplify without changing its area by more than {MAX_AREA_DRIFT_PCT:g} %. Name a smaller area.")
            return {"geometry": simp, "vertices_before": before_v, "vertices_after": n, "tolerance": tol, "area_change_pct": round(drift, 3)}
    raise AreaError("The boundary is too detailed to simplify safely. Name a smaller area.")


def _polygon_km2(c: Dict[str, Any]) -> Optional[float]:
    gj = c.get("geojson") or {}
    if gj.get("type") in ("Polygon", "MultiPolygon") and geo.is_valid_lonlat(gj):
        return geo.geometry_area_km2(gj)
    return None


def _smaller_matches(cands: List[Dict[str, Any]], chosen: Dict[str, Any]) -> List[Any]:
    """Other boundary/place matches in the SAME Nominatim reply that have a real polygon and fit the size limit, in Nominatim's own order. Nothing is searched for or invented."""
    out, seen = [], {_osm_ref(chosen)}
    for c in cands:
        if not isinstance(c, dict) or c.get("category") not in BOUNDARY_CATEGORIES:
            continue
        ref = _osm_ref(c)
        if ref in seen:
            continue
        seen.add(ref)
        a = _polygon_km2(c)
        if a is not None and 0 < a <= MAX_AREA_KM2:
            out.append((c, a))
    return out


def _too_large_message(big: "AreaTooLarge", chosen: Dict[str, Any], smaller: List[Any]) -> str:
    msg = f"{big} The match was '{chosen.get('display_name')}'."
    names, seen = [], set()
    for c, a in smaller:
        n = (c.get("display_name") or "").split(",")[0].strip()
        if n and n.lower() not in seen:
            seen.add(n.lower())
            names.append(f"{n} (about {a:,.0f} km2)")
    if names:
        msg += " Smaller matches in the same results: " + "; ".join(names[:3]) + "."
    return msg


def _build_area(query: str, chosen: Dict[str, Any], alternatives: List[Dict[str, Any]], ambiguous: bool) -> Area:
    gj = chosen.get("geojson") or {}
    name = (chosen.get("name") or (chosen.get("display_name") or query).split(",")[0]).strip()
    notes: List[str] = []
    if gj.get("type") in ("Polygon", "MultiPolygon") and geo.is_valid_lonlat(gj):
        source, geom = "osm_boundary", gj
    else:
        try:
            lat, lon = float(chosen["lat"]), float(chosen["lon"])
        except (KeyError, TypeError, ValueError):
            raise PlaceNotFound(f"I found '{query}' but OpenStreetMap gave no usable location for it.")
        source, geom = "osm_point_circle", geo.circle_polygon(lat, lon, FALLBACK_RADIUS_KM)
        notes.append(f"OpenStreetMap has only a point for this place, so a {FALLBACK_RADIUS_KM:g} km circle around it is used. That is NOT the place's boundary.")
    area_km2 = geo.geometry_area_km2(geom)
    if area_km2 > MAX_AREA_KM2:
        raise AreaTooLarge(f"{name} covers about {area_km2:,.0f} km2, more than the {MAX_AREA_KM2:,.0f} km2 limit for one analysis. Name a smaller area (a city, town or taluk).")
    prep = prepare_geometry(geom)
    if prep["vertices_after"] < prep["vertices_before"]:
        notes.append(f"Boundary simplified from {prep['vertices_before']:,} to {prep['vertices_after']:,} points (area changed by {prep['area_change_pct']:g} %).")
    large = area_km2 > LARGE_AREA_KM2
    if large:
        notes.append(f"Large area: Earth Engine may sample it more coarsely than usual, so small features can be missed.")
    return Area(query=query, name=name, display_name=chosen.get("display_name") or name, osm_ref=_osm_ref(chosen), category=chosen.get("category"), place_type=chosen.get("type"),
                source=source, geometry=prep["geometry"], area_km2=round(area_km2, 2), vertices_before=prep["vertices_before"], vertices_after=prep["vertices_after"],
                simplify_tolerance_deg=prep["tolerance"], simplification_area_change_pct=prep["area_change_pct"], ambiguous=ambiguous, alternatives=alternatives, notes=notes, large=large)


def _params(q: str, country: Optional[str]) -> Dict[str, Any]:
    p: Dict[str, Any] = {"q": q, "format": "jsonv2", "polygon_geojson": 1, "polygon_threshold": 0.0001, "addressdetails": 1, "limit": 5}
    if country:
        p["countrycodes"] = country
    return p


async def resolve_place(query: str, *, fetch: Optional[FetchFn] = None, country: Optional[str] = "in", now: Callable[[], float] = time.time, qualifier: Optional[str] = None) -> Area:
    """Resolve a place name. `qualifier` (a state name or an OSM reference such as 'relation/1234') is how a person settles an ambiguous name."""
    q = normalise_query(query)
    if not q:
        raise PlaceNotFound("No place name was given.")
    fetch = fetch or nominatim_fetch
    qualifier = qualifier.strip().lower() if qualifier else None
    key = f"{q}|{country}|{qualifier or ''}"
    hit = _CACHE.get(key)
    if hit and now() - hit[0] < CACHE_TTL_S:
        return hit[1]
    searches = [(q, country)]
    stripped = _strip_generic(q)
    if stripped != q:
        searches.append((stripped, country))
    if country:
        searches += [(s, None) for s, _ in list(searches)]               # a place outside the home country: retry without the filter, and say so
    picked: Dict[str, Any] = {"chosen": None, "alternatives": [], "ambiguous": False}
    used_country: Optional[str] = country
    for s, c in searches:
        text = f"{s}, {qualifier}" if qualifier and not re.match(r"^(node|way|relation)/\d+$", qualifier) else s
        cands = await fetch(_params(text, c))
        if qualifier and re.match(r"^(node|way|relation)/\d+$", qualifier):
            cands = [x for x in cands if _osm_ref(x) == qualifier] or cands
        picked = pick_candidates(cands, s)
        if picked["chosen"]:
            used_country = c
            break
    if not picked["chosen"]:
        raise PlaceNotFound(f"I could not find a place called '{query}'. Try adding the state, for example '{query}, Tamil Nadu'.")
    chosen = picked["chosen"]
    try:
        area = _build_area(query, chosen, picked["alternatives"], picked["ambiguous"] and not qualifier)
    except AreaTooLarge as big:
        smaller = _smaller_matches(cands, chosen)
        head = _head(chosen.get("display_name", ""))
        same = [c for c, _ in smaller if _head(c.get("display_name", "")) == head]       # only a boundary with the SAME name is swapped in automatically; others are suggested, not used
        if not same:
            raise AreaTooLarge(_too_large_message(big, chosen, smaller)) from big
        first = f"{chosen.get('display_name')} (about {_polygon_km2(chosen):,.0f} km2)"
        area = _build_area(query, same[0], [], False)
        area.substituted_for = first
        area.notes.append(f"The first match, {first}, is above the {MAX_AREA_KM2:,.0f} km2 limit, so another boundary with the same name was used. Check it is the place you meant.")
    if country and used_country is None:
        area.notes.append("Found outside the default country; check it is the place you meant.")
    _CACHE[key] = (now(), area)
    return area


def clear_cache() -> None:
    _CACHE.clear()
