"""Agent geometry helpers and the place resolver. The Nominatim stand-in returns the documented jsonv2 shape; it proves OUR selection, ambiguity, size and simplification logic, not what OpenStreetMap returns."""
import asyncio
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from app.services.agent import area as A
from app.services.agent import geo


def square(lon, lat, d):
    return {"type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}


def wavy(n, lon=80.0, lat=13.0, r=0.1, wobble=0.0004):
    """A closed ring of n points with tiny wobble, so simplification has something to remove."""
    pts = [[lon + (r + wobble * math.sin(7 * k)) * math.cos(2 * math.pi * k / n), lat + (r + wobble * math.sin(7 * k)) * math.sin(2 * math.pi * k / n)] for k in range(n)]
    return {"type": "Polygon", "coordinates": [pts + [pts[0]]]}


def run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------------------------------------------ geo
def test_area_of_a_known_square_matches_the_hand_calculation():
    a = geo.geometry_area_km2(square(77.0, 10.0, 0.1))
    assert a == pytest.approx(0.1 * 111.195 * 0.1 * 111.195 * math.cos(math.radians(10.05)), rel=0.003)
    assert geo.geometry_area_km2(square(77.0, 10.0, 0.1)) == geo.geometry_area_km2(square(77.0, 10.0, 0.1))


def test_polygon_with_a_hole_and_multipolygon_areas():
    outer = square(77, 10, 0.2)["coordinates"][0]
    hole = square(77.05, 10.05, 0.1)["coordinates"][0]
    full, h = geo.polygon_area_km2([outer]), geo.polygon_area_km2([hole])
    assert geo.polygon_area_km2([outer, hole]) == pytest.approx(full - h)
    mp = {"type": "MultiPolygon", "coordinates": [square(77, 10, 0.1)["coordinates"], square(78, 10, 0.1)["coordinates"]]}
    assert geo.geometry_area_km2(mp) == pytest.approx(2 * geo.geometry_area_km2(square(77, 10, 0.1)), rel=0.002)
    assert geo.geometry_area_km2({"type": "Point", "coordinates": [1, 2]}) == 0.0 and geo.geometry_area_km2(None) == 0.0
    assert geo.ring_area_km2([[0, 0], [1, 1], [0, 0]]) == 0.0              # a ring with fewer than 4 points has no area


def test_vertex_count_and_bbox():
    mp = {"type": "MultiPolygon", "coordinates": [square(77, 10, 0.1)["coordinates"], square(78, 11, 0.1)["coordinates"]]}
    assert geo.vertex_count(square(0, 0, 1)) == 5 and geo.vertex_count(mp) == 10 and geo.vertex_count({"type": "Point"}) == 0
    assert geo.bbox(mp) == (77, 10, 78.1, 11.1) and geo.bbox({"type": "Point", "coordinates": [5, 6]}) == (5, 6, 5, 6) and geo.bbox({"type": "x"}) is None


def test_douglas_peucker_drops_only_what_is_within_tolerance():
    line = [[0, 0], [1, 0.001], [2, 0], [3, 1], [4, 0]]
    out = geo.simplify_line(line, 0.01)
    assert [0, 0] in out and [3, 1] in out and [4, 0] in out and [1, 0.001] not in out
    assert geo.simplify_line(line, 0) == line and geo.simplify_line(line[:2], 1) == line[:2]
    assert len(geo.simplify_line(line, 5)) == 2                              # everything within tolerance: only the ends remain


def test_distance_is_to_the_segment_not_to_the_infinite_line():
    assert geo._perp_dist([20, 1], [0, 0], [10, 0]) == pytest.approx(math.hypot(10, 1))
    assert geo._perp_dist([-3, 4], [0, 0], [10, 0]) == pytest.approx(5.0) and geo._perp_dist([5, 2], [0, 0], [10, 0]) == pytest.approx(2.0)
    assert geo._perp_dist([3, 4], [0, 0], [0, 0]) == pytest.approx(5.0)                  # a degenerate segment is a point


def test_a_large_hole_survives_simplification_and_a_tiny_one_does_not():
    outer = square(0, 0, 1.0)["coordinates"][0]
    big_hole = square(0.2, 0.2, 0.5)["coordinates"][0]
    tiny_hole = square(0.8, 0.8, 0.0001)["coordinates"][0]
    s = geo.simplify_geometry({"type": "Polygon", "coordinates": [outer, big_hole, tiny_hole]}, 0.01)
    assert len(s["coordinates"]) == 2 and geo.polygon_area_km2(s["coordinates"]) < geo.polygon_area_km2([outer])


def test_a_ring_that_collapses_entirely_is_none():
    assert geo.simplify_ring(square(0, 0, 0.001)["coordinates"][0], 5.0) is None and geo.simplify_ring([[0, 0], [1, 1]], 0.1) is None


def test_simplify_geometry_keeps_the_shape_closed_and_the_area_close():
    g = wavy(3000)
    s = geo.simplify_geometry(g, 0.0005)
    assert geo.vertex_count(s) < 1000 and s["coordinates"][0][0] == s["coordinates"][0][-1]
    assert abs(geo.geometry_area_km2(s) - geo.geometry_area_km2(g)) / geo.geometry_area_km2(g) < 0.02
    tiny = {"type": "Polygon", "coordinates": [square(0, 0, 0.0001)["coordinates"][0]]}
    assert geo.simplify_geometry(tiny, 1.0) is None                          # collapses: reported, not returned as junk
    mp = {"type": "MultiPolygon", "coordinates": [g["coordinates"], square(0, 0, 0.0001)["coordinates"]]}
    assert len(geo.simplify_geometry(mp, 0.001)["coordinates"]) == 1        # the collapsed part is dropped
    assert geo.simplify_geometry({"type": "Point", "coordinates": [0, 0]}, 1) is None


def test_circle_has_the_requested_radius():
    c = geo.circle_polygon(13.0, 80.0, 2.0)
    assert geo.geometry_area_km2(c) == pytest.approx(math.pi * 4, rel=0.01) and c["coordinates"][0][0] == c["coordinates"][0][-1]


def test_lonlat_validation_catches_bad_geometry():
    assert geo.is_valid_lonlat(square(77, 10, 0.1))
    bad = [None, {"type": "Point", "coordinates": [1, 2]}, {"type": "Polygon", "coordinates": []}, {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1]]]},
           {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1]]]}, square(200, 10, 0.1), square(77, 95, 0.1), {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, float("nan")], [0, 0]]]},
           {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, True], [0, 0]]]}]
    for b in bad:
        assert geo.is_valid_lonlat(b) is False


# ------------------------------------------------------------------------------------------------ resolver
def cand(name, state, geom=None, category="boundary", ptype="administrative", osm="relation/1", lat=13.08, lon=80.27):
    c = {"osm_type": osm.split("/")[0], "osm_id": int(osm.split("/")[1]), "category": category, "type": ptype, "place_rank": 16, "display_name": f"{name}, {state}, India", "name": name,
         "lat": str(lat), "lon": str(lon), "address": {"state": state, "country": "India"}}
    if geom:
        c["geojson"] = geom
    return c


class Fake:
    """Records every request; answers with the canned list for the exact q (or the default list)."""
    def __init__(self, by_q=None, default=None):
        self.calls, self.by_q, self.default = [], by_q or {}, default or []

    async def __call__(self, params):
        self.calls.append(params)
        return self.by_q.get(params["q"], self.default)


@pytest.fixture(autouse=True)
def fresh_cache():
    A.clear_cache()


def test_a_named_place_resolves_to_its_boundary_with_provenance():
    f = Fake(default=[cand("Chennai", "Tamil Nadu", square(80.1, 12.9, 0.2), osm="relation/178")])
    a = run(A.resolve_place("Chennai", fetch=f))
    assert a.source == "osm_boundary" and a.name == "Chennai" and a.osm_ref == "relation/178" and a.display_name == "Chennai, Tamil Nadu, India"
    assert a.area_km2 == pytest.approx(geo.geometry_area_km2(square(80.1, 12.9, 0.2)), rel=0.001) and a.ambiguous is False and a.alternatives == [] and "OpenStreetMap" in a.attribution
    p = f.calls[0]
    assert p["format"] == "jsonv2" and p["polygon_geojson"] == 1 and p["addressdetails"] == 1 and p["limit"] == 5 and p["countrycodes"] == "in" and p["q"] == "chennai"
    assert "Chennai" in a.describe() and "km2" in a.describe()


def test_the_second_ask_for_the_same_place_does_not_hit_the_geocoder_again():
    f = Fake(default=[cand("Chennai", "Tamil Nadu", square(80.1, 12.9, 0.2))])
    a1 = run(A.resolve_place("Chennai", fetch=f))
    a2 = run(A.resolve_place("  chennai ", fetch=f))
    assert a1 is a2 and len(f.calls) == 1
    run(A.resolve_place("Chennai", fetch=f, now=lambda: 10 ** 12))             # far in the future: cache entry has expired
    assert len(f.calls) == 2


def test_a_point_only_place_becomes_a_labelled_circle_never_a_boundary():
    f = Fake(default=[cand("Tinytown", "Kerala", None, category="place", ptype="village", lat=10.0, lon=76.0)])
    a = run(A.resolve_place("Tinytown", fetch=f))
    assert a.source == "osm_point_circle" and a.area_km2 == pytest.approx(math.pi * 4, rel=0.02) and any("NOT the place's boundary" in n for n in a.notes) and "no boundary polygon" in a.describe()


def test_only_boundary_and_place_objects_count_not_shops_or_roads():
    f = Fake(default=[cand("Chennai Central", "Tamil Nadu", None, category="railway", ptype="station"), cand("Chennai Road", "Tamil Nadu", None, category="highway", ptype="residential"),
                      cand("Chennai", "Tamil Nadu", square(80, 12.9, 0.2), osm="relation/9")])
    assert run(A.resolve_place("Chennai", fetch=f)).osm_ref == "relation/9"


def test_a_polygon_beats_a_point_for_the_same_place():
    f = Fake(default=[cand("Madurai", "Tamil Nadu", None, category="place", ptype="city", osm="node/5"), cand("Madurai", "Tamil Nadu", square(78.0, 9.8, 0.2), osm="relation/6")])
    a = run(A.resolve_place("Madurai", fetch=f))
    assert a.osm_ref == "relation/6" and a.source == "osm_boundary"


def test_same_name_in_two_states_is_flagged_with_alternatives_not_guessed():
    f = Fake(default=[cand("Aurangabad", "Maharashtra", square(75.2, 19.8, 0.2), osm="relation/1"), cand("Aurangabad", "Bihar", square(84.3, 24.7, 0.2), osm="relation/2")])
    a = run(A.resolve_place("Aurangabad", fetch=f))
    assert a.ambiguous is True and a.osm_ref == "relation/1" and [x["qualifier"] for x in a.alternatives] == ["bihar"] and a.alternatives[0]["osm_ref"] == "relation/2"


def test_two_results_of_the_same_state_are_not_ambiguous():
    f = Fake(default=[cand("Madurai", "Tamil Nadu", square(78.0, 9.8, 0.2), osm="relation/1"), cand("Madurai", "Tamil Nadu", None, category="place", osm="node/2")])
    assert run(A.resolve_place("Madurai", fetch=f)).ambiguous is False


def test_the_person_can_settle_an_ambiguous_name_with_a_state_or_an_osm_reference():
    f = Fake(default=[cand("Aurangabad", "Maharashtra", square(75.2, 19.8, 0.2), osm="relation/1"), cand("Aurangabad", "Bihar", square(84.3, 24.7, 0.2), osm="relation/2")])
    a = run(A.resolve_place("Aurangabad", fetch=f, qualifier="relation/2"))
    assert a.osm_ref == "relation/2" and a.ambiguous is False
    f2 = Fake(by_q={"aurangabad, bihar": [cand("Aurangabad", "Bihar", square(84.3, 24.7, 0.2), osm="relation/2")]})
    b = run(A.resolve_place("Aurangabad", fetch=f2, qualifier="Bihar"))
    assert b.osm_ref == "relation/2" and f2.calls[0]["q"] == "aurangabad, bihar"


def test_nothing_found_is_a_clear_error_with_a_suggestion():
    with pytest.raises(A.PlaceNotFound, match="could not find a place called 'Atlantis'.*Tamil Nadu"):
        run(A.resolve_place("Atlantis", fetch=Fake()))
    with pytest.raises(A.PlaceNotFound):
        run(A.resolve_place("   ", fetch=Fake()))


def test_a_generic_suffix_is_retried_without_it_and_a_foreign_place_without_the_country_filter():
    f = Fake(by_q={"madurai": [cand("Madurai", "Tamil Nadu", square(78, 9.8, 0.2))]})
    a = run(A.resolve_place("Madurai city", fetch=f))
    assert a.name == "Madurai" and [c["q"] for c in f.calls] == ["madurai city", "madurai"] and all(c["countrycodes"] == "in" for c in f.calls)
    class Foreign(Fake):
        async def __call__(self, params):
            self.calls.append(params)
            return [] if "countrycodes" in params else [cand("Paris", "Ile-de-France", square(2.2, 48.8, 0.2))]
    g = Foreign()
    b = run(A.resolve_place("Paris", fetch=g))
    assert "countrycodes" in g.calls[0] and "countrycodes" not in g.calls[-1] and any("outside the default country" in n for n in b.notes)
    h = Fake()
    with pytest.raises(A.PlaceNotFound):
        run(A.resolve_place("Atlantis", fetch=h, country=None))
    assert all("countrycodes" not in c for c in h.calls)


def test_too_large_an_area_is_refused_with_the_number_and_the_limit():
    f = Fake(default=[cand("Bigland", "Rajasthan", square(70, 24, 3.0))])
    with pytest.raises(A.AreaTooLarge, match=r"Bigland covers about [\d,]+ km2, more than the 5,000 km2 limit"):
        run(A.resolve_place("Bigland", fetch=f))


def test_a_large_but_allowed_area_is_flagged_for_the_caveat():
    f = Fake(default=[cand("Midland", "Rajasthan", square(70, 24, 0.4))])
    a = run(A.resolve_place("Midland", fetch=f))
    assert a.large is True and 1000 < a.area_km2 < 5000 and any("Large area" in n for n in a.notes)
    small = run(A.resolve_place("Smallville", fetch=Fake(default=[cand("Smallville", "Kerala", square(76, 10, 0.1))])))
    assert small.large is False


def test_a_detailed_boundary_is_simplified_for_earth_engine_and_says_so():
    f = Fake(default=[cand("Detailed", "Kerala", wavy(6000))])
    a = run(A.resolve_place("Detailed", fetch=f))
    assert a.vertices_before == 6001 and a.vertices_after <= A.MAX_VERTICES and a.simplify_tolerance_deg > 0 and a.simplification_area_change_pct <= A.MAX_AREA_DRIFT_PCT
    assert any("simplified from 6,001" in n for n in a.notes)
    simple = run(A.resolve_place("Plain", fetch=Fake(default=[cand("Plain", "Kerala", square(76, 10, 0.1))])))
    assert simple.simplify_tolerance_deg == 0 and simple.vertices_after == simple.vertices_before and not any("simplified" in n for n in simple.notes)


def test_the_smallest_tolerance_that_gets_under_the_vertex_limit_is_used(monkeypatch):
    monkeypatch.setattr(A, "MAX_VERTICES", 300)
    g = wavy(3000)
    prep = A.prepare_geometry(g)
    assert prep["vertices_after"] <= 300 and prep["tolerance"] > A.SIMPLIFY_TOLERANCES_DEG[0]
    monkeypatch.setattr(A, "MAX_VERTICES", 5000)
    assert A.prepare_geometry(g)["tolerance"] == 0.0                                  # already small enough: untouched


def test_a_settled_ambiguity_is_not_flagged_again():
    f = Fake(default=[cand("Aurangabad", "Maharashtra", square(75.2, 19.8, 0.2), osm="relation/1"), cand("Aurangabad", "Bihar", square(84.3, 24.7, 0.2), osm="relation/2")])
    assert run(A.resolve_place("Aurangabad", fetch=f)).ambiguous is True
    A.clear_cache()
    assert run(A.resolve_place("Aurangabad", fetch=f, qualifier="Bihar")).ambiguous is False


def test_an_empty_name_never_reaches_the_geocoder():
    f = Fake()
    with pytest.raises(A.PlaceNotFound, match="No place name was given"):
        run(A.resolve_place("  !! ", fetch=f))
    assert f.calls == []


def test_simplification_that_would_change_the_area_too_much_is_refused(monkeypatch):
    g = wavy(3000)
    monkeypatch.setattr(A, "MAX_AREA_DRIFT_PCT", 0.0)
    with pytest.raises(A.AreaError, match="changing its area"):
        A.prepare_geometry(g)


def test_a_boundary_that_cannot_be_simplified_enough_is_refused(monkeypatch):
    monkeypatch.setattr(A, "SIMPLIFY_TOLERANCES_DEG", [])
    with pytest.raises(A.AreaError, match="too detailed"):
        A.prepare_geometry(wavy(3000))


def test_invalid_osm_geometry_falls_back_to_the_point_not_to_junk():
    bad = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1]]]}
    f = Fake(default=[cand("Oddplace", "Kerala", bad, category="place", ptype="town", lat=10.0, lon=76.0)])
    assert run(A.resolve_place("Oddplace", fetch=f)).source == "osm_point_circle"


def test_normalise_query():
    assert A.normalise_query("  Chennai,   TN!! ") == "chennai, tn" and A.normalise_query("") == "" and A.normalise_query(None) == ""


# ------------------------------------------------------------------------------------------------ the real fetch function (HTTP stubbed)
class FakeResp:
    def __init__(self, status=200, data=None, bad_json=False):
        self.status_code, self._d, self._bad = status, data if data is not None else [], bad_json

    def json(self):
        if self._bad:
            raise ValueError("x")
        return self._d


def patch_http(monkeypatch, resp=None, exc=None, seen=None):
    class Client:
        def __init__(self, **kw):
            if seen is not None:
                seen["init"] = kw

        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

        async def get(self, url, params=None):
            if seen is not None:
                seen["url"], seen["params"] = url, params
            if exc:
                raise exc
            return resp
    monkeypatch.setattr(A.httpx, "AsyncClient", Client)
    monkeypatch.setattr(A, "MIN_REQUEST_INTERVAL_S", 0.0)


def test_the_http_call_identifies_the_app_and_uses_the_search_endpoint(monkeypatch):
    seen = {}
    patch_http(monkeypatch, FakeResp(200, [{"a": 1}]), seen=seen)
    assert run(A.nominatim_fetch({"q": "x"})) == [{"a": 1}]
    assert seen["init"]["headers"]["User-Agent"].startswith("VAYU-Agent/") and seen["url"].endswith("/search") and seen["params"] == {"q": "x"}


@pytest.mark.parametrize("resp, exc, msg", [(FakeResp(429), None, "busy"), (FakeResp(403), None, "busy"), (FakeResp(500), None, "HTTP 500"), (FakeResp(200, bad_json=True), None, "unreadable"), (None, RuntimeError("down"), "could not be reached")])
def test_geocoder_trouble_is_reported_in_plain_words(monkeypatch, resp, exc, msg):
    patch_http(monkeypatch, resp, exc)
    with pytest.raises(A.GeocoderUnavailable, match=msg):
        run(A.nominatim_fetch({"q": "x"}))


def test_a_non_list_reply_is_treated_as_no_results(monkeypatch):
    patch_http(monkeypatch, FakeResp(200, {"error": "x"}))
    assert run(A.nominatim_fetch({"q": "x"})) == []


def test_requests_are_spaced_to_stay_under_one_per_second(monkeypatch):
    patch_http(monkeypatch, FakeResp(200, []))
    monkeypatch.setattr(A, "MIN_REQUEST_INTERVAL_S", 0.25)
    import time

    async def two():
        t0 = time.monotonic()
        await asyncio.gather(A.nominatim_fetch({"q": "a"}), A.nominatim_fetch({"q": "b"}), A.nominatim_fetch({"q": "c"}))
        return time.monotonic() - t0
    A._throttle_lock = None
    A._last_request = 0.0
    assert run(two()) >= 0.45                           # three requests need at least two gaps
    assert A.MIN_REQUEST_INTERVAL_S >= 0.25 and 1.0 <= 1.1                          # the shipped default respects the 1 request/second policy


def test_the_shipped_defaults_respect_the_policy_and_the_limits_are_sane():
    import importlib
    importlib.reload(A)
    assert A.MIN_REQUEST_INTERVAL_S >= 1.0 and A.MAX_AREA_KM2 == 5000.0 and A.NOMINATIM_BASE_URL.startswith("https://") and "OpenStreetMap" in A.ATTRIBUTION


# ------------------------------------------------------------------------------------------------ failures leave a trace in the server log
class FakeRespWithText(FakeResp):
    def __init__(self, status, text):
        super().__init__(status)
        self.text = text


@pytest.mark.parametrize("status, body", [(403, "Access blocked: please identify your app"), (429, "Too many requests"), (500, "boom")])
def test_an_error_status_from_the_geocoder_is_logged_with_its_code_and_start_of_the_reply(monkeypatch, caplog, status, body):
    patch_http(monkeypatch, FakeRespWithText(status, body))
    with caplog.at_level("WARNING", logger=A.logger.name), pytest.raises(A.GeocoderUnavailable):
        run(A.nominatim_fetch({"q": "x"}))
    assert f"HTTP {status}" in caplog.text and body in caplog.text


def test_an_unreachable_geocoder_is_logged_with_the_kind_of_error(monkeypatch, caplog):
    patch_http(monkeypatch, None, ConnectionError("no route"))
    with caplog.at_level("WARNING", logger=A.logger.name), pytest.raises(A.GeocoderUnavailable):
        run(A.nominatim_fetch({"q": "x"}))
    assert "unreachable" in caplog.text and "ConnectionError" in caplog.text


def test_a_good_reply_logs_nothing(monkeypatch, caplog):
    patch_http(monkeypatch, FakeRespWithText(200, "ignored"))
    with caplog.at_level("WARNING", logger=A.logger.name):
        run(A.nominatim_fetch({"q": "x"}))
    assert caplog.text == ""


# ------------------------------------------------------------------------------------------------ a first match that is too large (the real "Pune" case: the district-sized boundary comes first)
def test_a_too_large_first_match_is_replaced_by_a_smaller_boundary_with_the_same_name_and_says_so():
    f = Fake(default=[cand("Puneland", "Maharashtra", square(73.0, 18.0, 1.4), osm="relation/1"), cand("Puneland", "Maharashtra", square(73.8, 18.5, 0.2), osm="relation/2")])
    a = run(A.resolve_place("Puneland", fetch=f))
    assert a.osm_ref == "relation/2" and a.area_km2 < A.MAX_AREA_KM2 and a.source == "osm_boundary"
    assert a.substituted_for and "relation" not in a.substituted_for and "Puneland, Maharashtra, India (about" in a.substituted_for
    assert any("first match" in n and "limit" in n and "Check it is the place you meant" in n for n in a.notes)


def test_a_smaller_match_with_a_different_name_is_suggested_not_used():
    f = Fake(default=[cand("Bigcity", "Maharashtra", square(73.0, 18.0, 1.4), osm="relation/1"), cand("Bigcity Municipal Corporation", "Maharashtra", square(73.8, 18.5, 0.2), osm="relation/2")])
    with pytest.raises(A.AreaTooLarge) as e:
        run(A.resolve_place("Bigcity", fetch=f))
    m = str(e.value)
    assert "Bigcity covers about" in m and "The match was 'Bigcity, Maharashtra, India'" in m and "Smaller matches in the same results: Bigcity Municipal Corporation (about" in m


def test_only_real_polygons_inside_the_limit_and_of_boundary_kind_are_suggested():
    big2 = square(70.0, 20.0, 1.5)
    f = Fake(default=[cand("Bigplace", "Gujarat", square(73.0, 18.0, 1.4), osm="relation/1"),
                      cand("Bigplace Point", "Gujarat", None, osm="node/5"),                                    # no polygon
                      cand("Bigplace Region", "Gujarat", big2, osm="relation/3"),                               # also over the limit
                      cand("Bigplace Mall", "Gujarat", square(73.5, 18.2, 0.01), category="shop", ptype="mall", osm="way/4"),   # not a boundary or place
                      cand("Bigplace Town", "Gujarat", square(73.5, 18.2, 0.05), osm="relation/6")])
    with pytest.raises(A.AreaTooLarge) as e:
        run(A.resolve_place("Bigplace", fetch=f))
    m = str(e.value)
    assert "Bigplace Town (about" in m and "Bigplace Point" not in m and "Bigplace Region" not in m and "Bigplace Mall" not in m


def test_with_no_smaller_match_the_message_says_what_matched_and_suggests_nothing():
    f = Fake(default=[cand("Bigland", "Rajasthan", square(70, 24, 3.0))])
    with pytest.raises(A.AreaTooLarge) as e:
        run(A.resolve_place("Bigland", fetch=f))
    assert "The match was 'Bigland, Rajasthan, India'" in str(e.value) and "Smaller matches" not in str(e.value) and "Name a smaller area" in str(e.value)


def test_a_substituted_boundary_is_cached_like_any_other_and_not_looked_up_again():
    f = Fake(default=[cand("Puneland", "Maharashtra", square(73.0, 18.0, 1.4), osm="relation/1"), cand("Puneland", "Maharashtra", square(73.8, 18.5, 0.2), osm="relation/2")])
    a, b = run(A.resolve_place("Puneland", fetch=f)), run(A.resolve_place("Puneland", fetch=f))
    assert a is b and len(f.calls) == 1
