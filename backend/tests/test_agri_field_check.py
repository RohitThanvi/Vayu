"""Field check: one field against the cropland around it. Earth Engine is NOT reachable from the dev sandbox, so `ee` is replaced by a small recording stand-in; these tests exercise
OUR logic (what the field is compared with, when it "stands out", when the evidence is too thin to say, what the wording promises) - not Earth Engine's behaviour.
Nothing here validates the method against field scouting reports, and the tool never claims to.
pytest tests/test_agri_field_check.py"""
import sys
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from app.services import gee_remote_sensing as rs
from app.services.agri import cache_policy, engine_config as cfg, field_check as fc, field_check_math as fm
from app.api import agri_endpoints as ep


# ------------------------------------------------------------------------------------------------ building blocks
def pct(p10=0.30, med=0.40):
    return {5: p10 - 0.05, 10: p10, 25: med - 0.05, 50: med, 75: med + 0.05, 90: med + 0.10}


def index(field_cur=0.42, field_prev=0.44, peer_med=0.40, peer_prev=0.42, p10=0.30, share=0.08):
    return {"field_cur": field_cur, "field_prev": field_prev, "peer_cur_median": peer_med, "peer_prev_median": peer_prev, "peer_percentiles": pct(p10, peer_med), "patch_share": share}


STANDS_OUT = dict(field_cur=0.20, field_prev=0.40, share=0.5)           # lowest tenth, patchy and falling faster than the neighbours


def gathered(ndre=None, ndvi=None, cur_scenes=3, prev_scenes=3, field_pixels=60, peer_pixels=900):
    return {"windows": {"current": {"start": "2026-11-23", "end_excl": "2026-12-08", "scenes": cur_scenes}, "previous": {"start": "2026-11-08", "end_excl": "2026-11-23", "scenes": prev_scenes}},
            "field_pixels": field_pixels, "peer_pixels": peer_pixels, "indices": {"ndre": ndre or index(), "ndvi": ndvi or index()}}


# ------------------------------------------------------------------------------------------------ where the field sits among its neighbours
def test_position_among_interpolates_between_known_percentiles_and_admits_what_it_cannot_say():
    p = {5: 0.20, 10: 0.30, 25: 0.35, 50: 0.40, 75: 0.45, 90: 0.50}
    assert fm.position_among(0.25, p) == {"band": "p5_p10", "approx_percentile": 7.5}
    assert fm.position_among(0.40, p) == {"band": "p25_p50", "approx_percentile": 50.0}              # a value equal to a percentile is that percentile
    assert fm.position_among(0.10, p) == {"band": "below_p5", "approx_percentile": None}          # no number below the lowest known percentile
    assert fm.position_among(0.60, p) == {"band": "above_p90", "approx_percentile": None}
    assert fm.position_among(0.50, p)["approx_percentile"] == 90.0
    flat = {5: 0.4, 10: 0.4, 25: 0.4, 50: 0.4, 75: 0.4, 90: 0.4}
    assert fm.position_among(0.4, flat)["approx_percentile"] is not None                           # identical neighbours must not divide by zero
    assert fm.position_among(None, p) is None and fm.position_among(0.3, None) is None and fm.position_among(0.3, {**p, 25: None}) is None


# ------------------------------------------------------------------------------------------------ one index
def test_a_field_like_its_neighbours_raises_no_flag():
    a = fm.index_assessment("NDRE", index())
    assert a["flags"] == {"in_lowest_tenth_of_neighbours": False, "patchy": False, "relative_drop": False, "neighbours_declining": False} and a["signal"] is False
    assert a["field_change"] == -0.02 and a["neighbour_change"] == -0.02 and a["change_vs_neighbours"] == 0.0


def test_each_sign_of_standing_out_is_found_on_its_own():
    assert fm.index_assessment("N", index(field_cur=0.25, field_prev=0.27))["flags"]["in_lowest_tenth_of_neighbours"] is True
    assert fm.index_assessment("N", index(share=0.25))["flags"]["patchy"] is True and fm.index_assessment("N", index(share=0.249))["flags"]["patchy"] is False
    drop = fm.index_assessment("N", index(field_cur=0.37, field_prev=0.42))                         # -0.05 vs the neighbours' -0.02 = -0.03: not enough
    assert drop["flags"]["relative_drop"] is False
    drop2 = fm.index_assessment("N", index(field_cur=0.34, field_prev=0.42))                        # -0.08 vs -0.02 = -0.06
    assert drop2["flags"]["relative_drop"] is True and drop2["signal"] is True and drop2["change_vs_neighbours"] == -0.06
    edge = fm.index_assessment("N", index(field_cur=0.35, field_prev=0.42, peer_med=0.40, peer_prev=0.42))   # exactly the threshold counts
    assert edge["change_vs_neighbours"] == -0.05 and edge["flags"]["relative_drop"] is True


def test_unknown_is_none_never_false_and_without_a_neighbour_comparison_there_is_no_signal():
    nope = fm.index_assessment("N", {"field_cur": None, "field_prev": 0.4, "peer_cur_median": 0.4, "peer_prev_median": 0.4, "peer_percentiles": pct(), "patch_share": None})
    assert nope["flags"]["in_lowest_tenth_of_neighbours"] is None and nope["flags"]["patchy"] is None and nope["signal"] is None and nope["field_value"] is None
    nopeers = fm.index_assessment("N", {"field_cur": 0.2, "field_prev": 0.4, "peer_cur_median": None, "peer_prev_median": None, "peer_percentiles": {}, "patch_share": 0.9})
    assert nopeers["signal"] is None and nopeers["position"] is None and nopeers["flags"]["relative_drop"] is None      # patchy alone, with nothing to compare against, is not a verdict
    noprev = fm.index_assessment("N", index(field_prev=None, peer_prev=None))
    assert noprev["flags"]["relative_drop"] is None and noprev["flags"]["neighbours_declining"] is None and noprev["signal"] is False and noprev["field_change"] is None


def test_the_lowest_tenth_and_regional_thresholds_are_boundaries_not_open_intervals():
    at_p10 = fm.index_assessment("N", index(field_cur=0.30, p10=0.30))
    assert at_p10["flags"]["in_lowest_tenth_of_neighbours"] is False                                 # equal to the 10th percentile is not below it
    assert fm.index_assessment("N", index(field_cur=0.2999, p10=0.30))["flags"]["in_lowest_tenth_of_neighbours"] is True
    edge = fm.index_assessment("N", index(peer_med=0.37, peer_prev=0.42))                            # neighbours' change exactly -0.05
    assert edge["neighbour_change"] == -0.05 and edge["flags"]["neighbours_declining"] is True
    assert fm.index_assessment("N", index(peer_med=0.371, peer_prev=0.42))["flags"]["neighbours_declining"] is False


def test_neighbours_falling_is_recognised_as_regional():
    a = fm.index_assessment("N", index(field_cur=0.31, field_prev=0.42, peer_med=0.30, peer_prev=0.42, p10=0.20))
    assert a["flags"]["neighbours_declining"] is True and a["neighbour_change"] == -0.12 and a["flags"]["relative_drop"] is False and a["signal"] is False


# ------------------------------------------------------------------------------------------------ the verdict
def test_standing_out_on_both_indices_is_the_strongest_thing_said_and_it_never_says_why():
    r = fm.assess(gathered(index(**STANDS_OUT), index(**STANDS_OUT)))
    assert r["status"] == "field_stands_out" and r["cannot_diagnose"] is True and r["validated"] is False
    assert r["scout_advice"] and r["possible_causes_not_distinguished"] and "pests or disease" in r["possible_causes_not_distinguished"]
    assert "cannot say why" in r["summary"] and r["evidence"]["quality"] == "ok" and r["evidence"]["notes"] == []
    assert r["indices"]["ndre"]["signal"] is True and r["neighbours"]["radius_m"] == 2000 and "WorldCover" in r["neighbours"]["land_cover"]


def test_one_index_alone_is_only_a_weak_signal():
    r = fm.assess(gathered(index(**STANDS_OUT), index()))
    assert r["status"] == "weak_signal" and "unconfirmed" in r["summary"] and r["scout_advice"]


def test_no_signal_is_not_a_clean_bill_of_health():
    r = fm.assess(gathered())
    assert r["status"] == "no_field_specific_signal" and r["scout_advice"] == [] and r["possible_causes_not_distinguished"] == []
    assert "does not rule out pests, disease" in r["summary"] and "not proof of health" in " ".join(r["caveats"])


def test_neighbours_falling_with_the_field_following_is_called_regional_not_field_specific():
    falling = index(field_cur=0.31, field_prev=0.42, peer_med=0.30, peer_prev=0.42, p10=0.20)
    r = fm.assess(gathered(falling, falling))
    assert r["status"] == "regional_decline_only" and "regional" in r["summary"] and r["scout_advice"] == []
    one = fm.assess(gathered(falling, index()))                                                     # only one index sees the neighbours falling: no regional claim
    assert one["status"] == "no_field_specific_signal"


def test_a_field_that_stands_out_while_everyone_falls_still_stands_out():
    low_and_falling = dict(field_cur=0.12, field_prev=0.42, peer_med=0.30, peer_prev=0.42, p10=0.20, share=0.6)
    r = fm.assess(gathered(index(**low_and_falling), index(**low_and_falling)))
    assert r["status"] == "field_stands_out" and r["indices"]["ndre"]["flags"]["neighbours_declining"] is True


@pytest.mark.parametrize("kw,needle", [
    (dict(cur_scenes=0), "No Sentinel-2 scene over the field"),
    (dict(field_pixels=3), "Only 3 valid 20 m pixel"),
    (dict(peer_pixels=199), "Only 199 valid neighbouring cropland pixels"),
])
def test_too_little_evidence_is_its_own_state_and_is_never_called_fine(kw, needle):
    r = fm.assess(gathered(**kw))
    assert r["status"] == "insufficient_evidence" and "NOT a sign that the field is fine" in r["summary"]
    assert any(needle in n for n in r["evidence"]["notes"]) and r["evidence"]["quality"] == "insufficient"
    assert r["scout_advice"] == [] and r["cannot_diagnose"] is True
    assert any("different from 'fine'" in c for c in r["caveats"])


def test_exactly_the_minimum_pixels_is_enough():
    r = fm.assess(gathered(field_pixels=cfg.FIELD_CHECK_MIN_FIELD_PIXELS, peer_pixels=cfg.FIELD_CHECK_MIN_PEER_PIXELS))
    assert r["status"] == "no_field_specific_signal"


def test_a_missing_index_value_makes_the_evidence_insufficient_not_clear():
    broken = index(); broken["field_cur"] = None
    r = fm.assess(gathered(broken, index()))
    assert r["status"] == "insufficient_evidence" and any("NDRE: no usable value" in n for n in r["evidence"]["notes"])
    nopeers = index(); nopeers["peer_percentiles"] = {}
    assert fm.assess(gathered(index(), nopeers))["status"] == "insufficient_evidence"


def test_a_missing_previous_window_still_gives_a_neighbour_comparison_but_says_the_evidence_is_limited():
    ndre = index(field_prev=None, peer_prev=None, **{k: v for k, v in dict(field_cur=0.20, share=0.5).items()})
    r = fm.assess(gathered(ndre, index(field_prev=None, peer_prev=None, field_cur=0.20, share=0.5), prev_scenes=0))
    assert r["status"] == "field_stands_out" and r["evidence"]["quality"] == "limited"
    assert any("previous window" in n for n in r["evidence"]["notes"]) and any("limited" in c for c in r["caveats"])
    assert r["indices"]["ndre"]["flags"]["relative_drop"] is None and r["indices"]["ndre"]["field_change"] is None


def test_a_single_scene_is_flagged_as_a_snapshot():
    r = fm.assess(gathered(cur_scenes=1))
    assert r["evidence"]["quality"] == "limited" and any("single snapshot" in n for n in r["evidence"]["notes"])


def test_the_wording_never_claims_a_diagnosis_or_good_health():
    for status, text in fm.STATUS_TEXT.items():
        low = text.lower()
        assert "detected" not in low and "healthy" not in low and "no problem" not in low and "all clear" not in low, status
    r = fm.assess(gathered(index(**STANDS_OUT), index(**STANDS_OUT)))
    assert r["caveats"][0].startswith("A SATELLITE CANNOT DIAGNOSE") and "never says 'disease' or 'pest'" in r["caveats"][0] and "not been validated" in " ".join(r["caveats"]) and "no accuracy is claimed" in " ".join(r["caveats"])
    assert "different time" in r["caveats"][1] and "2021" in " ".join(r["caveats"])
    assert not any("accuracy of" in c or "% accurate" in c for c in r["caveats"])


# ------------------------------------------------------------------------------------------------ windows and orchestration
def test_windows_are_two_consecutive_equal_blocks_ending_on_the_chosen_day():
    w = fc.window_bounds(date(2026, 12, 7))
    assert w == {"current": {"start": "2026-11-23", "end_excl": "2026-12-08"}, "previous": {"start": "2026-11-08", "end_excl": "2026-11-23"}}
    assert (date(2026, 12, 8) - date(2026, 11, 23)).days == cfg.FIELD_CHECK_WINDOW_DAYS == (date(2026, 11, 23) - date(2026, 11, 8)).days


@pytest.fixture
def orchestrate(monkeypatch):
    def run(area_km2=0.02, g=None, as_of=None):
        seen = {}
        monkeypatch.setattr(rs, "_polygon_geometry", lambda aoi: "FIELD")
        monkeypatch.setattr(rs, "_region_area_km2", lambda r: area_km2)
        monkeypatch.setattr(fc, "_gather", lambda field, windows: seen.update(field=field, windows=windows) or (g or gathered()))
        r = fc.compute_field_check({"type": "Polygon"}, as_of)
        return r, seen
    return run


def test_the_result_carries_the_date_area_method_and_the_honest_flags(orchestrate):
    r, seen = orchestrate(as_of="2026-12-07")
    assert r["as_of"] == "2026-12-07" and r["field_area_ha"] == 2.0 and seen["windows"]["current"]["end_excl"] == "2026-12-08" and seen["field"] == "FIELD"
    assert r["cannot_diagnose"] is True and r["validated"] is False and "ESTIMATE" in r["method"] and "BOTH indices" in r["method"] and "NDRE" in r["method"]


def test_the_default_day_is_today_and_the_future_is_refused(orchestrate):
    r, seen = orchestrate()
    assert r["as_of"] == date.today().strftime("%Y-%m-%d")
    with pytest.raises(ValueError, match="in the future"):
        orchestrate(as_of=(date.today() + timedelta(days=1)).strftime("%Y-%m-%d"))


def test_an_area_that_is_not_one_field_is_refused_with_advice(orchestrate):
    orchestrate(area_km2=1.0)                                                                        # 100 ha: exactly the limit is allowed
    with pytest.raises(ValueError, match="compares ONE field.*Draw a single field"):
        orchestrate(area_km2=1.01)


# ------------------------------------------------------------------------------------------------ the Earth Engine reads, against a recording stand-in
class Res:
    def __init__(self, v): self.v = v
    def getInfo(self): return self.v


class Reducer:
    def __init__(self, log): self.log = log
    def median(self): return self
    def count(self): return self
    def mean(self): self.log.append(("reducer", "mean")); return self
    def percentile(self, ps): self.log.append(("percentiles", list(ps))); return self
    def combine(self, *a, **k): return self


class Geom:
    def __init__(self, log, name): self.log, self.name = log, name
    def buffer(self, m): self.log.append(("buffer", self.name, m)); return Geom(self.log, f"buffer({self.name},{m})")
    def difference(self, other): self.log.append(("difference", self.name, getattr(other, "name", other))); return Geom(self.log, f"ring({self.name})")
    def centroid(self, maxError=None): return Geom(self.log, "centroid")


class Node:
    def __init__(self, log, script, name="node"): self.log, self.script, self.name = log, script, name
    def size(self): return Res(self.script["scenes"].pop(0))
    def eq(self, v): self.log.append(("eq", v)); return Node(self.log, self.script, "crop")
    def lt(self, v): self.log.append(("lt", v)); return Node(self.log, self.script, "share")
    def updateMask(self, m): self.log.append(("updateMask", getattr(m, "name", m))); return self
    def reduceRegion(self, **kw): self.log.append(("reduceRegion", getattr(kw["geometry"], "name", "?"), kw["scale"])); return Res(self.script["reductions"].pop(0))
    def __getattr__(self, name): return lambda *a, **k: self


def fake_ee(log, script):
    node = Node(log, script)
    return SimpleNamespace(ImageCollection=lambda name: (log.append(("collection", name)) or node), Reducer=Reducer(log), Number=lambda v: v)


def stats(prefix_values, count):
    d = {}
    for k in ("NDRE", "NDVI"):
        d.update({f"{k}_{key}": v for key, v in prefix_values.items()})
        d[f"{k}_count"] = count
    return d


def percentile_stats(p10=0.30):
    return stats({"p5": p10 - 0.05, "p10": p10, "p25": 0.35, "p50": 0.40, "p75": 0.45, "p90": 0.50}, 900)


def run_gather(monkeypatch, scenes, reductions):
    log = []
    script = {"scenes": list(scenes), "reductions": list(reductions)}
    monkeypatch.setattr(fc, "ee", fake_ee(log, script))
    monkeypatch.setattr(rs, "_index_image", lambda comp, name: Node(log, script, name))
    monkeypatch.setattr(fc, "_mask_s2_clouds", lambda img: img)
    field = Geom(log, "field")
    out = fc._gather(field, fc.window_bounds(date(2026, 12, 7)))
    return out, log


def test_gather_compares_with_cropland_in_a_ring_that_excludes_the_field(monkeypatch):
    reductions = [stats({"median": 0.20}, 60), percentile_stats(), stats({"median": 0.40}, 60), stats({"median": 0.42}, 900), {"NDRE": 0.5}, {"NDVI": 0.4}]
    out, log = run_gather(monkeypatch, [3, 2], reductions)
    assert ("collection", "ESA/WorldCover/v200") in log and ("eq", 40) in log                       # cropland class
    assert ("buffer", "field", 2000) in log and ("difference", "buffer(field,2000)", "field") in log    # the neighbourhood minus the field itself
    assert ("percentiles", [5, 10, 25, 50, 75, 90]) in log
    assert [c for c in log if c[0] == "reduceRegion"] == [("reduceRegion", "field", 20), ("reduceRegion", "ring(buffer(field,2000))", 20), ("reduceRegion", "field", 20),
                                                          ("reduceRegion", "ring(buffer(field,2000))", 20), ("reduceRegion", "field", 20), ("reduceRegion", "field", 20)]
    ndre = out["indices"]["ndre"]
    assert ndre["field_cur"] == 0.20 and ndre["field_prev"] == 0.40 and ndre["peer_cur_median"] == 0.40 and ndre["peer_prev_median"] == 0.42
    assert ndre["peer_percentiles"] == {5: 0.25, 10: 0.30, 25: 0.35, 50: 0.40, 75: 0.45, 90: 0.50} and ndre["patch_share"] == 0.5 and out["indices"]["ndvi"]["patch_share"] == 0.4
    assert ("lt", 0.30) in log                                                                      # patchy share is counted against the neighbours' 10th percentile
    assert [c for c in log if c[0] == "updateMask"] == [("updateMask", "crop")] * 2                 # the neighbours of BOTH windows are cropland only
    assert out["field_pixels"] == 60 and out["peer_pixels"] == 900
    assert out["windows"]["current"]["scenes"] == 3 and out["windows"]["previous"]["scenes"] == 2


def test_gather_with_no_scene_in_the_current_window_does_no_reduction_and_returns_unknowns(monkeypatch):
    out, log = run_gather(monkeypatch, [0, 5], [])
    assert out["windows"]["current"]["scenes"] == 0 and out["field_pixels"] == 0 and out["peer_pixels"] == 0
    assert out["indices"]["ndre"]["field_cur"] is None and out["indices"]["ndre"]["peer_percentiles"] == {} and not any(c[0] == "reduceRegion" for c in log)
    assert fm.assess(out)["status"] == "insufficient_evidence"                                      # and that is what the user is told


def test_gather_without_a_previous_scene_leaves_the_change_unknown_not_zero(monkeypatch):
    out, log = run_gather(monkeypatch, [3, 0], [stats({"median": 0.20}, 60), percentile_stats(), {"NDRE": 0.5}, {"NDVI": 0.4}])
    assert [c for c in log if c[0] == "updateMask"] == [("updateMask", "crop")]                      # only the current window had neighbours to mask
    ndre = out["indices"]["ndre"]
    assert ndre["field_prev"] is None and ndre["peer_prev_median"] is None and ndre["field_cur"] == 0.20
    assert fm.index_assessment("NDRE", ndre)["field_change"] is None


def test_gather_counts_the_scarcer_index_and_leaves_missing_values_as_none(monkeypatch):
    f = stats({"median": 0.20}, 60); f["NDVI_count"] = 12
    p = percentile_stats(); p["NDRE_count"] = 150; p["NDVI_p10"] = None
    out, log = run_gather(monkeypatch, [3, 0], [f, p, {"NDRE": 0.5}])
    assert out["field_pixels"] == 12 and out["peer_pixels"] == 150
    assert out["indices"]["ndvi"]["peer_percentiles"][10] is None and out["indices"]["ndvi"]["patch_share"] is None      # no neighbour 10th percentile: no patch share, not a made-up one
    assert sum(1 for c in log if c[0] == "lt") == 1


# ------------------------------------------------------------------------------------------------ endpoint and cache policy
def test_the_cache_keeps_a_not_enough_evidence_result_only_briefly():
    assert cache_policy.field_check_degraded({"status": "insufficient_evidence"}) is True
    for s in ("field_stands_out", "weak_signal", "no_field_specific_signal", "regional_decline_only"):
        assert cache_policy.field_check_degraded({"status": s}) is False
    assert cache_policy.field_check_degraded(None) is False and cache_policy.field_check_degraded([]) is False


def test_the_endpoint_maps_a_bad_request_to_422_and_passes_the_date_through(monkeypatch):
    import asyncio
    calls = {}
    monkeypatch.setattr(ep, "compute_field_check", lambda aoi, as_of: calls.update(a=(aoi, as_of)) or {"status": "no_field_specific_signal"})
    monkeypatch.setattr(ep, "cached_compute", lambda tool, key, fn, ttl, degraded=None: calls.update(tool=tool, key=key, degraded=degraded) or fn())
    out = asyncio.run(ep.field_check(ep.FieldCheckRequest(aoi_geojson={"type": "Polygon"}, as_of="2026-12-01")))
    assert out["status"] == "no_field_specific_signal" and calls["tool"] == "agri_field_check" and calls["a"][1] == "2026-12-01"
    assert calls["key"]["as_of"] == "2026-12-01" and calls["degraded"] is cache_policy.field_check_degraded

    def boom(aoi, as_of): raise ValueError("Draw a single field.")
    monkeypatch.setattr(ep, "compute_field_check", boom)
    with pytest.raises(ep.HTTPException) as e:
        asyncio.run(ep.field_check(ep.FieldCheckRequest(aoi_geojson={"type": "Polygon"})))
    assert e.value.status_code == 422 and "single field" in e.value.detail
