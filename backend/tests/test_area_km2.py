"""_calc_area_km2 must never report a failed or missing reduction as 0 km2 (finding F4).  Earth Engine is NOT reachable from the dev sandbox:
`ee` is replaced by a recording stand-in, so these tests check OUR logic (unmask, null handling), not Earth Engine itself."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from app.services import gee_client as gc


class FakeEE:
    """Minimal chain: records the calls the helper makes and returns `value` from .get('area').getInfo()."""
    def __init__(self, value):
        self.value, self.calls = value, []
        outer = self
        class Img:
            def __init__(s, tag): s.tag = tag
            def updateMask(s, m): outer.calls.append(("updateMask", m.tag)); return Img("masked")
            def unmask(s, v): outer.calls.append(("unmask", v)); return Img("unmasked")
            def gt(s, t): outer.calls.append(("gt", t)); return Img("gt")
            def reduceRegion(s, **kw): outer.calls.append(("reduceRegion", kw)); return Res()
        class Res:
            def get(s, k): outer.calls.append(("get", k)); return s
            def getInfo(s): return outer.value
        class ImageNS:
            @staticmethod
            def pixelArea(): return Img("area")
        class ReducerNS:
            @staticmethod
            def sum(): return "sum"
        self.Image, self.Reducer, self._Img = ImageNS, ReducerNS, Img


def run(monkeypatch, value, **kw):
    fake = FakeEE(value)
    monkeypatch.setattr(gc, "ee", fake)
    return gc._calc_area_km2(fake._Img("mask"), "region", **kw), fake


def test_value_converted_to_km2(monkeypatch):
    km2, _ = run(monkeypatch, 2_500_000.0)
    assert km2 == pytest.approx(2.5)


def test_real_zero_is_a_zero(monkeypatch):
    km2, _ = run(monkeypatch, 0.0)
    assert km2 == 0.0


def test_missing_value_raises_not_zero(monkeypatch):
    with pytest.raises(gc.AreaUnavailableError):
        run(monkeypatch, None)


def test_masked_pixels_are_unmasked_to_zero_before_summing(monkeypatch):
    _, fake = run(monkeypatch, 1.0)
    assert ("unmask", 0) in fake.calls, "an all-masked mask must give a defined 0, not a missing key"


def test_scale_and_tilescale_are_passed_through(monkeypatch):
    _, fake = run(monkeypatch, 1.0, scale=20)
    kw = next(c[1] for c in fake.calls if c[0] == "reduceRegion")
    assert kw["scale"] == 20 and kw["tileScale"] == 4 and kw["bestEffort"] is True
