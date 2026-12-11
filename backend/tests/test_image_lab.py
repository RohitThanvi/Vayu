"""Image Lab service and HTTP routes with a stand-in for Earth Engine (NOT reachable from the dev sandbox: everything here is mock-tested only).
The fake applies real arithmetic with real masks, so these tests check OUR logic: which bands land in which channel, that cloudy pixels are masked,
that an undefined pixel is masked and never an unmasked NaN/inf, that a missing statistic is None, and what the routes accept and refuse.
pytest tests/test_image_lab.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import image_lab_endpoints as ep
from app.core.rate_limit import limiter
from app.services import image_lab as lab
from app.services import image_lab_math as lm
from app.services.cache_store import reset_default_store
from image_lab_fakes import FakeEE, FakeGeom, FakeImage, NumpyOps, SHAPE, make_scene

AOI = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}
START, END = "2024-03-01", "2024-03-31"
SCENE_ID = "20240305T050000_20240305T050500_T43RGP"
ASSET = f"{lab.COLLECTION}/{SCENE_ID}"


@pytest.fixture
def fake(monkeypatch):
    FakeEE.reset()
    monkeypatch.setattr(lab, "ee", FakeEE)
    monkeypatch.setattr(lab, "_polygon_geometry", lambda aoi: FakeGeom())
    monkeypatch.setattr(lab, "_cap_end_date", lambda d: d)
    lab._count_cache.clear()
    return FakeEE


def rgb(bands=("B4", "B3", "B2"), lo=0.0, hi=0.3, gamma=1.0):
    return lm.validate_layer("rgb", list(bands), None, [lo] * 3, [hi] * 3, gamma, None)


def single(band="B8", palette="viridis", lo=0.0, hi=0.5):
    return lm.validate_layer("single", [band], None, [lo], [hi], 1.0, palette)


def expr(text="(B8-B4)/(B8+B4)", lo=-0.2, hi=0.8):
    return lm.validate_layer("expression", None, text, [lo], [hi], 1.0, "rdylgn")


def last_call(name):
    return [c for c in FakeImage.calls if c[0] == name][-1]


def refl(img, band):
    """Reflectance of a fake scene's band, NaN where the scene's cloud mask would hide it."""
    return img.data[band] / 10000.0


# ------------------------------------------------------------------------------------------------ band math on the fake: same numbers and same masks as the reference
def base_image():
    vals = np.array([-0.3, -0.1, 0.0, 0.05, 0.1, 0.2, 0.3, 0.4, 0.0, -0.2, 0.15, 0.25, 0.35, 0.45, 0.5, 0.6])
    idx = np.arange(16)
    data = {b: vals * 0.5 + 0.1 for b in lm.BAND_IDS}
    data["B4"] = vals.copy()
    data["B8"] = np.where(idx % 4 == 0, -vals, vals * 0.5 + 0.2)            # B8 + B4 == 0 at every 4th pixel
    data["B3"] = np.roll(vals, 3)
    mask = {b: np.ones(16, bool) for b in lm.BAND_IDS}
    mask["B3"][[5, 9]] = False
    shaped = {b: v.reshape(SHAPE) for b, v in data.items()}
    return FakeImage(shaped, {b: m.reshape(SHAPE) for b, m in mask.items()}), shaped, mask


EXPRESSIONS = ["(B8-B4)/(B8+B4)", "B8/B4", "sqrt(B4)", "log(B4)", "B4^0.5", "B4^-1", "B4^-0.5", "B4^B8", "2^B4", "(B4-B8)^2", "B8/(B4-B4)",
               "min(B4,B8)*abs(B3)", "exp(B4)-1", "-B4^2", "1.5*(B8-B4)/(B8+B4+0.5)", "(2*B8+1-sqrt((2*B8+1)^2-8*(B8-B4)))/2", "B3+B4"]


@pytest.mark.parametrize("text", EXPRESSIONS)
def test_band_math_on_images_matches_the_reference_values_and_masks(fake, text):
    base, data, mask = base_image()
    out = lab.expression_image(base, lm.parse_expression(text))
    d, m = out.data["expr"], out.mask_["expr"]
    env = {b: np.where(mask[b].reshape(SHAPE), data[b], np.nan) for b in lm.BAND_IDS}
    ref = lm.compile_expression(lm.parse_expression(text), NumpyOps(env))
    want = ~np.isnan(ref)
    assert (m == want).all(), f"masked pixels differ for {text}"
    assert np.isfinite(d[m]).all(), f"{text} left an unmasked NaN/inf"
    assert np.allclose(d[m], ref[want], rtol=1e-9, atol=1e-12)
    assert list(out.data) == ["expr"]


# ------------------------------------------------------------------------------------------------ the source image: composite, single scene, cloud mask
def three_scenes(fake):
    a, b, c = make_scene(1), make_scene(2, cloudy=[0, 1, 2, 3]), make_scene(3, cloudy=[0, 5])
    fake.collection_images = [a, b, c]
    return a, b, c


def expected_composite(scenes, band, cloud=True):
    stack = []
    for s in scenes:
        v = s.data[band] / 10000.0
        if cloud:
            v = np.where(np.isin(s.data["SCL"], [3, 8, 9, 10]), np.nan, v)
        stack.append(v)
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return np.nanmedian(np.stack(stack), axis=0)


def test_render_rgb_puts_the_chosen_bands_in_the_chosen_channels_of_a_cloud_masked_median(fake):
    scenes = three_scenes(fake)
    r = lab.render_layer(AOI, START, END, None, True, rgb(("B8", "B4", "B3"), 0.0, 0.5, 1.3))
    _, img, vis = last_call("getMapId")
    assert vis == {"bands": ["ch0", "ch1", "ch2"], "min": 0, "max": 1}, "gamma 1.3 is applied to the image; Earth Engine only maps 0..1"
    for ch, band in zip(("ch0", "ch1", "ch2"), ("B8", "B4", "B3")):
        want = expected_composite(scenes, band)
        assert (img.mask_[ch] == ~np.isnan(want)).all()
        stretched = np.clip(want / 0.5, 0, 1) ** (1 / 1.3)
        assert np.allclose(img.data[ch][img.mask_[ch]], stretched[~np.isnan(want)])
    assert r["tile_url"].startswith("https://tiles.example/") and r["vis_params"] == vis and r["gamma"] == 1.3
    assert r["source"]["mode"] == "median_composite" and r["source"]["scene_count"] == 3 and r["source"]["cloud_mask"] is True
    assert r["layer"] == {"kind": "rgb", "bands": ["B8", "B4", "B3"]}


def test_a_pixel_cloudy_in_every_scene_stays_masked_and_switching_the_mask_off_uses_the_cloud(fake):
    scenes = three_scenes(fake)
    lab.render_layer(AOI, START, END, None, True, single("B4"))
    masked = last_call("getMapId")[1].mask_["ch0"]
    assert masked.all()                                                   # pixel 0 is cloudy in two of three scenes: the median of the one clear scene remains
    fake.collection_images = [make_scene(4, cloudy=[7]), make_scene(5, cloudy=[7])]
    lab.render_layer(AOI, START, END, None, True, single("B4"))
    assert not last_call("getMapId")[1].mask_["ch0"].flat[7]              # cloudy in every scene -> masked
    lab.render_layer(AOI, START, END, None, False, single("B4"))
    img = last_call("getMapId")[1]
    assert img.mask_["ch0"].all()
    assert np.allclose(img.data["ch0"], expected_composite(fake.collection_images, "B4", cloud=False))


def test_single_scene_uses_that_asset_not_the_collection_and_needs_no_dates(fake):
    fake.scenes[ASSET] = make_scene(9, cloudy=[3])
    r = lab.render_layer(AOI, None, None, SCENE_ID, True, single("B11"))
    assert fake.created == [ASSET]
    img = last_call("getMapId")[1]
    assert r["source"]["mode"] == "single_scene" and r["source"]["scene_id"] == SCENE_ID
    assert not img.mask_["ch0"].flat[3] and img.mask_["ch0"].sum() == 15
    assert np.allclose(img.data["ch0"][img.mask_["ch0"]], refl(fake.scenes[ASSET], "B11")[img.mask_["ch0"]])


@pytest.mark.parametrize("sid", ["../x", "a b", "", "short", "x" * 81, "id;drop", "id/with/slash0"])
def test_bad_scene_ids_are_refused_before_any_earth_engine_call(fake, sid):
    with pytest.raises(ValueError):
        lab.render_layer(AOI, None, None, sid, True, single())
    assert fake.created == [] and FakeImage.calls == []


@pytest.mark.parametrize("start,end,msg", [
    (None, END, "start"), (START, None, "start"), ("2024-13-01", END, "YYYY-MM-DD"), ("2024-04-01", "2024-03-01", "after"),
    ("2024-01-01", "2025-01-02", "366"), ("2099-01-01", "2099-02-01", "future")])
def test_bad_windows_are_refused_before_any_earth_engine_call(fake, start, end, msg):
    with pytest.raises(ValueError, match=msg):
        lab.render_layer(AOI, start, end, None, True, single())
    assert fake.created == []


def test_a_366_day_window_is_allowed_and_no_area_is_refused(fake):
    three_scenes(fake)
    lab.render_layer(AOI, "2024-01-01", "2025-01-01", None, True, single())          # exactly 366 days
    with pytest.raises(ValueError, match="area"):
        lab.render_layer({}, START, END, None, True, single())


def test_no_imagery_is_an_error_not_an_empty_picture(fake):
    fake.collection_images = []
    with pytest.raises(ValueError, match="No Sentinel-2 imagery"):
        lab.render_layer(AOI, START, END, None, True, single())
    assert not [c for c in FakeImage.calls if c[0] == "getMapId"]


def test_render_single_and_expression_layers(fake):
    scenes = three_scenes(fake)
    r = lab.render_layer(AOI, START, END, None, True, single("B8", "magma", 0.1, 0.4))
    assert last_call("getMapId")[2] == {"min": 0.1, "max": 0.4, "palette": lm.PALETTES["magma"]["colors"]}, "gamma 1: the image is untouched, no gamma is sent"
    r = lab.render_layer(AOI, START, END, None, True, expr())
    img = last_call("getMapId")[1]
    b8, b4 = expected_composite(scenes, "B8"), expected_composite(scenes, "B4")
    want = (b8 - b4) / (b8 + b4)
    assert np.allclose(img.data["ch0"][img.mask_["ch0"]], want[~np.isnan(want)])
    assert r["layer"]["expression"] == "((B8-B4)/(B8+B4))" and r["layer"]["bands"] == ["B4", "B8"]


# ------------------------------------------------------------------------------------------------ gamma: applied by us, never sent to Earth Engine
def one_scene_with(fake, values):
    fake.collection_images = [make_scene(77, bands={"B8": values})]


def test_a_palette_layer_with_gamma_renders_instead_of_failing_the_way_it_did_live(fake):
    """Seen live: 'Image.visualize: Cannot provide both a gamma function and a fixed color palette.' The fake now refuses that combination too."""
    one_scene_with(fake, [0, 500, 1000, 2000, 3000, 4000, 5000, 6000, 800, 1200, 1500, 2500, 3500, 4500, 100, 5500])
    for g in (0.1, 0.5, 1.0, 1.3, 2.0, 5.0):
        spec_ = lm.validate_layer("single", ["B8"], None, [0.1], [0.5], g, "rdylgn")
        lab.render_layer(AOI, START, END, None, False, spec_)
        vis = last_call("getMapId")[2]
        assert "gamma" not in vis and set(vis) == {"min", "max", "palette"}, f"gamma {g}: {vis}"
    for g in (0.5, 1.7):
        lab.render_layer(AOI, START, END, None, False, lm.validate_layer("expression", None, "B8*2", [0.0], [1.0], g, "viridis"))
        assert "gamma" not in last_call("getMapId")[2]
        lab.render_layer(AOI, START, END, None, False, lm.validate_layer("rgb", ["B8", "B4", "B3"], None, [0] * 3, [0.5] * 3, g, None))
        assert "gamma" not in last_call("getMapId")[2]


def test_gamma_brightens_above_one_darkens_below_one_clips_to_the_range_and_keeps_masks(fake):
    vals = [0, 1000, 1500, 2500, 5000, 9000, 1750, 1750, 1750, 1750, 1750, 1750, 1750, 1750, 1750, 1750]       # reflectance 0, .1, .15, .25, .5, .9, .175
    scene = make_scene(78, cloudy=[15], bands={"B8": vals})
    fake.collection_images = [scene]
    norm = np.clip((np.array(vals, float).reshape(SHAPE) / 10000 - 0.1) / 0.4, 0, 1)                            # stretched 0..1 with min 0.1, max 0.5
    for g in (0.5, 1.0, 2.0, 3.0):
        lab.render_layer(AOI, START, END, None, True, lm.validate_layer("single", ["B8"], None, [0.1], [0.5], g, "gray"))
        img = last_call("getMapId")[1]
        got, mask = img.data["ch0"], img.mask_["ch0"]
        assert mask.sum() == 15 and not mask.flat[15], "the cloudy pixel stays masked"
        if g == 1.0:
            assert np.allclose(got[mask], (np.array(vals, float).reshape(SHAPE) / 10000)[mask]), "gamma 1: raw values, Earth Engine stretches"
        else:
            assert np.allclose(got[mask], (norm ** (1 / g))[mask]), f"gamma {g}"
            assert got[mask].min() >= 0 and got[mask].max() <= 1
    lab.render_layer(AOI, START, END, None, True, lm.validate_layer("single", ["B8"], None, [0.1], [0.5], 2.0, "gray"))
    got = last_call("getMapId")[1].data["ch0"]
    assert got.flat[0] == 0 and got.flat[5] == 1, "below min -> 0, above max -> 1"
    assert got.flat[2] == pytest.approx(np.sqrt(0.125)) and got.flat[3] > 0.125, "gamma 2 brightens: 0.125 -> 0.354"
    lab.render_layer(AOI, START, END, None, True, lm.validate_layer("single", ["B8"], None, [0.1], [0.5], 0.5, "gray"))
    assert last_call("getMapId")[1].data["ch0"].flat[2] == pytest.approx(0.125 ** 2) and 0.125 ** 2 < 0.125, "gamma 0.5 darkens: 0.125 -> 0.0156"


def test_gamma_is_applied_to_each_colour_channel_with_its_own_range(fake):
    fake.collection_images = [make_scene(79)]
    spec_ = lm.validate_layer("rgb", ["B4", "B3", "B2"], None, [0.0, 0.05, 0.1], [0.3, 0.4, 0.5], 2.0, None)
    lab.render_layer(AOI, START, END, None, False, spec_)
    img = last_call("getMapId")[1]
    for ch, band, lo, hi in (("ch0", "B4", 0.0, 0.3), ("ch1", "B3", 0.05, 0.4), ("ch2", "B2", 0.1, 0.5)):
        raw = fake.collection_images[0].data[band] / 10000
        assert np.allclose(img.data[ch], np.clip((raw - lo) / (hi - lo), 0, 1) ** 0.5), ch


def test_gamma_one_leaves_the_image_alone(fake):
    one_scene_with(fake, list(range(1000, 17000, 1000)))
    lab.render_layer(AOI, START, END, None, False, rgb(("B8", "B8", "B8"), 0.0, 0.5, 1.0))
    _, img, vis = last_call("getMapId")
    assert vis == {"bands": ["ch0", "ch1", "ch2"], "min": [0.0] * 3, "max": [0.5] * 3}
    assert np.allclose(img.data["ch0"], fake.collection_images[0].data["B8"] / 10000)


def test_the_export_png_uses_the_same_gamma_and_never_sends_one(fake):
    fake.collection_images = [make_scene(80)]
    lab.export_links(AOI, START, END, None, True, lm.validate_layer("single", ["B8"], None, [0.0], [0.5], 1.5, "viridis"), 20)
    _, image, vis, _ = last_call("getThumbURL")
    assert vis == {"min": 0, "max": 1, "palette": lm.PALETTES["viridis"]["colors"]}
    raw = fake.collection_images[0].data["B8"] / 10000
    assert np.allclose(image.data["ch0"], np.clip(raw / 0.5, 0, 1) ** (1 / 1.5)), "the PNG is drawn from the gamma-adjusted image, like the map"


# ------------------------------------------------------------------------------------------------ statistics and histogram
def test_stats_equal_numpy_over_the_unmasked_pixels_and_the_histogram_counts_them(fake):
    scene = make_scene(11, cloudy=[0, 1, 2, 3])
    fake.collection_images = [scene]
    out = lab.compute_stats(AOI, START, END, None, True, rgb(("B4", "B4", "B3")))
    valid = scene.data["SCL"] != 9
    b4 = (scene.data["B4"] / 10000.0)[valid]
    c0, c1, c2 = out["channels"]
    assert out["valid_pixel_fraction"] == 0.75 and out["has_data"] is True and out["scale_m"] == lab.STATS_SCALE_M
    assert c0["label"] == "R (B4)" and c1["label"] == "G (B4)" and c2["label"] == "B (B3)"
    assert c0["mean"] == pytest.approx(b4.mean(), abs=1e-5) and c0["std"] == pytest.approx(b4.std(), abs=1e-5)
    assert c0["min"] == pytest.approx(b4.min(), abs=1e-5) and c0["max"] == pytest.approx(b4.max(), abs=1e-5)
    assert c0["p2"] == pytest.approx(np.percentile(b4, 2), abs=1e-5) and c0["p98"] == pytest.approx(np.percentile(b4, 98), abs=1e-5)
    assert {k: c0[k] for k in ("mean", "p2", "p98")} == {k: c1[k] for k in ("mean", "p2", "p98")} and c2["mean"] != c0["mean"]
    h = c0["histogram"]
    rng = lm.histogram_range(c0)
    assert h["bins"] == 64 and h["lo"] == pytest.approx(rng[0], abs=1e-5) and h["hi"] == pytest.approx(rng[1], abs=1e-5)
    inside = ((b4 >= rng[0]) & (b4 <= rng[1])).sum()
    assert sum(h["counts"]) == inside and c0["histogram_note"] is None
    assert c0["suggested"]["p2_p98"] == [c0["p2"], c0["p98"]]


def test_a_fully_masked_area_reports_no_data_not_zeros(fake):
    fake.collection_images = [make_scene(12, cloudy=list(range(16)))]
    out = lab.compute_stats(AOI, START, END, None, True, single("B8"))
    c = out["channels"][0]
    assert out["has_data"] is False and out["valid_pixel_fraction"] in (0.0, None)
    assert all(c[k] is None for k in ("mean", "std", "min", "max", "p2", "p98")) and c["has_data"] is False
    assert c["histogram"] is None and "No histogram" in c["histogram_note"]
    assert set(c["suggested"].values()) == {None}


def test_stats_of_an_expression_leave_out_the_pixels_it_cannot_compute(fake):
    fake.collection_images = [make_scene(13, bands={"B8": [0.0] * 4 + [3000.0] * 12, "B4": [0.0] * 4 + [1000.0] * 12})]
    out = lab.compute_stats(AOI, START, END, None, False, expr())
    c = out["channels"][0]
    assert out["valid_pixel_fraction"] == 0.75                         # 0/0 in four pixels is masked, not 0
    assert c["mean"] == pytest.approx(0.5) and c["min"] == pytest.approx(0.5) and c["max"] == pytest.approx(0.5)
    assert c["histogram"] is None and "no spread" in c["histogram_note"]
    assert c["label"] == "((B8-B4)/(B8+B4))"


# ------------------------------------------------------------------------------------------------ speed: how many Earth Engine round trips
def test_the_scene_count_is_asked_once_per_area_and_window_and_zero_is_never_remembered(fake, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(lab, "_now", lambda: clock[0])
    three_scenes(fake)
    lab.render_layer(AOI, START, END, None, True, single("B4"))
    assert fake.getinfo_calls == 1, "one scene-count request for the first draw"
    lab.render_layer(AOI, START, END, None, True, single("B8", lo=0.0, hi=0.4))
    lab.render_layer(AOI, START, END, None, False, rgb())                         # a different mask, same scenes: the count is reused
    assert fake.getinfo_calls == 1, "a stretch / band / mask change must not ask again"
    lab.render_layer(AOI, START, "2024-03-30", None, True, single("B4"))
    assert fake.getinfo_calls == 2, "another window is another question"
    other = {"type": "Polygon", "coordinates": [[[5, 5], [6, 5], [6, 6], [5, 5]]]}
    lab.render_layer(other, START, END, None, True, single("B4"))
    assert fake.getinfo_calls == 3, "another area is another question"
    clock[0] += lab.SCENE_COUNT_TTL_S - 1
    lab.render_layer(AOI, START, END, None, True, single("B4"))
    assert fake.getinfo_calls == 3, "still fresh just before the limit"
    clock[0] += 2
    lab.render_layer(AOI, START, END, None, True, single("B4"))
    assert fake.getinfo_calls == 4, "asked again once the answer is older than the limit"
    # an empty answer is not kept: new imagery is seen on the next try
    fake.collection_images = []
    empty = {"type": "Polygon", "coordinates": [[[8, 8], [9, 8], [9, 9], [8, 8]]]}
    before = fake.getinfo_calls
    for _ in range(2):
        with pytest.raises(ValueError, match="No Sentinel-2 imagery"):
            lab.render_layer(empty, START, END, None, True, single())
    assert fake.getinfo_calls == before + 2
    three_scenes(fake)
    lab.render_layer(empty, START, END, None, True, single())
    assert fake.getinfo_calls == before + 3


def test_the_cache_is_bounded(fake, monkeypatch):
    monkeypatch.setattr(lab, "SCENE_COUNT_MAX", 5)
    three_scenes(fake)
    for i in range(12):
        lab.render_layer({"type": "Polygon", "coordinates": [[[i, 0], [i + 1, 0], [i + 1, 1], [i, 0]]]}, START, END, None, True, single())
    assert len(lab._count_cache) == 5


def test_statistics_take_three_requests_the_first_time_and_two_after_that(fake):
    fake.collection_images = [make_scene(41)]
    lab.compute_stats(AOI, START, END, None, True, rgb(("B4", "B3", "B2")))
    assert fake.getinfo_calls == 3, "scene count + statistics + ONE request for all three histograms"
    lab.compute_stats(AOI, START, END, None, True, rgb(("B8", "B4", "B3")))
    assert fake.getinfo_calls == 5, "scene count reused: statistics + histograms"
    hist_calls = [c for c in FakeImage.calls if c[0] == "reduceRegion" and any(p[0] == "fixedHistogram" for p in c[1].parts)]
    assert len(hist_calls) == 6, "three channels each time, evaluated together"
    assert all(c[2] == lab.STATS_SCALE_M for c in FakeImage.calls if c[0] == "reduceRegion")


def test_a_failed_histogram_request_keeps_the_statistics(fake, monkeypatch):
    fake.collection_images = [make_scene(42)]
    monkeypatch.setattr(FakeEE.Dictionary, "__new__", staticmethod(lambda cls, d: (_ for _ in ()).throw(RuntimeError("EE busy"))))
    out = lab.compute_stats(AOI, START, END, None, True, rgb())
    assert out["has_data"] is True and all(c["mean"] is not None for c in out["channels"])
    assert all(c["histogram"] is None and "could not be read back" in c["histogram_note"] for c in out["channels"])


def test_an_area_smaller_than_a_pixel_gets_statistics_of_the_centre_pixel_and_no_histogram_request(fake):
    fake.collection_images = [make_scene(43)]
    fake.polygon_empty = True
    out = lab.compute_stats(AOI, START, END, None, True, single("B8"))
    assert out["sampling"] == "pixel_at_centroid" and "smaller than one" in out["sampling_note"] and out["has_data"] is True
    c = out["channels"][0]
    assert c["histogram"] is None and "No histogram" in c["histogram_note"] and c["mean"] is not None
    assert fake.getinfo_calls == 3, "scene count + polygon attempt + centre pixel; no histogram request"
    assert not [x for x in FakeImage.calls if x[0] == "reduceRegion" and any(p[0] == "fixedHistogram" for p in x[1].parts)]


# ------------------------------------------------------------------------------------------------ spectrum
def test_point_spectrum_reads_the_pixel_at_lat_lon_in_the_right_order(fake):
    scene = make_scene(21)
    fake.collection_images = [scene]
    out = lab.compute_spectrum(AOI, START, END, None, True, {"lat": 1, "lon": 3})
    for row in out["bands"]:
        assert row["reflectance"] == pytest.approx(round(refl(scene, row["band"])[1, 3], 4), abs=1e-9), row["band"]   # row = lat, column = lon
    assert out["mode"] == "point" and out["point"] == {"lat": 1, "lon": 3} and out["has_data"] and len(out["bands"]) == 12
    assert out["expression_value"] is None


def test_point_spectrum_on_a_cloudy_pixel_is_none_not_zero_and_a_real_zero_stays_zero(fake):
    fake.collection_images = [make_scene(22, cloudy=[1 * 4 + 3], bands={"B2": [0.0] * 16})]
    cloudy = lab.compute_spectrum(AOI, START, END, None, True, {"lat": 1, "lon": 3})
    assert cloudy["has_data"] is False and all(r["reflectance"] is None for r in cloudy["bands"])
    clear = lab.compute_spectrum(AOI, START, END, None, True, {"lat": 0, "lon": 0})
    assert {r["band"]: r["reflectance"] for r in clear["bands"]}["B2"] == 0.0


def test_point_spectrum_can_carry_an_expression_value(fake):
    scene = make_scene(23)
    fake.collection_images = [scene]
    ast = lm.parse_expression("(B8-B4)/(B8+B4)")
    out = lab.compute_spectrum(AOI, START, END, None, True, {"lat": 2, "lon": 1}, ast)
    b8, b4 = refl(scene, "B8")[2, 1], refl(scene, "B4")[2, 1]
    assert out["expression_value"] == pytest.approx(round((b8 - b4) / (b8 + b4), 5), abs=1e-9)
    assert [r["band"] for r in out["bands"]] == list(lm.BAND_IDS)               # the expression channel is not a band row


def test_area_spectrum_is_mean_and_std_over_unmasked_pixels(fake):
    scene = make_scene(24, cloudy=[0, 5, 10])
    fake.collection_images = [scene]
    out = lab.compute_spectrum(AOI, START, END, None, True)
    valid = scene.data["SCL"] != 9
    for row in out["bands"]:
        v = refl(scene, row["band"])[valid]
        assert row["reflectance"] == pytest.approx(round(v.mean(), 4), abs=1e-9) and row["std"] == pytest.approx(round(v.std(), 4), abs=1e-9)
    assert out["mode"] == "aoi" and out["sampling"] == "aoi" and out["has_data"]


# ------------------------------------------------------------------------------------------------ scenes and export
def test_scene_list_is_cleaned_and_capped(fake, monkeypatch):
    rows = [{"id": f"id{i:03d}_aaaaaaaa", "date": f"2024-03-{(i % 28) + 1:02d}", "cloud_pct": 12.3456} for i in range(150)] + [{"id": None, "date": "x", "cloud_pct": 1}]
    monkeypatch.setattr(lab.rs, "_scene_provenance", lambda region, s, e: rows)
    out = lab.list_scenes(AOI, START, END)
    assert len(out["scenes"]) == 120 and out["total"] == 150 and out["truncated"] is True and out["scenes"][0]["cloud_pct"] == 12.3
    monkeypatch.setattr(lab.rs, "_scene_provenance", lambda region, s, e: rows[:3])
    out = lab.list_scenes(AOI, START, END)
    assert out["total"] == 3 and out["truncated"] is False
    with pytest.raises(ValueError):
        lab.list_scenes(AOI, END, START)


def test_export_gives_raw_values_as_geotiff_and_the_displayed_picture_as_png(fake):
    scene = make_scene(31)
    fake.collection_images = [scene]
    out = lab.export_links(AOI, START, END, None, True, rgb(("B8", "B4", "B3"), 0.0, 0.5, 1.3), 30)
    assert out["geotiff_url"] and out["png_url"] and out["scale_m"] == 30 and out["channels"] == ["R (B8)", "G (B4)", "B (B3)"]
    _, img, params = last_call("getDownloadURL")
    assert params["scale"] == 30 and params["format"] == "GEO_TIFF"
    assert np.allclose(img.data["ch0"], refl(scene, "B8"))              # unstretched reflectance, not the 0-0.5 display range
    _, _, vis, tparams = last_call("getThumbURL")
    assert vis == {"bands": ["ch0", "ch1", "ch2"], "min": 0, "max": 1}
    assert tparams["format"] == "png" and any("not georeferenced" in n for n in out["notes"])


def test_export_degrades_honestly_and_refuses_odd_scales(fake):
    fake.collection_images = [make_scene(32)]
    fake.download_too_large = True
    out = lab.export_links(AOI, START, END, None, True, single(), 20)
    assert out["geotiff_url"] is None and out["png_url"] and any("GeoTIFF is unavailable" in n for n in out["notes"])
    fake.download_too_large, fake.thumb_fails = False, True
    out = lab.export_links(AOI, START, END, None, True, single(), 20)
    assert out["png_url"] is None and out["geotiff_url"]
    for bad in (9, 101, 0, -5):
        with pytest.raises(ValueError):
            lab.export_links(AOI, START, END, None, True, single(), bad)


# ------------------------------------------------------------------------------------------------ HTTP routes
@pytest.fixture
def client(monkeypatch):
    reset_default_store()
    app = FastAPI()
    app.state.limiter = limiter
    app.include_router(ep.router, prefix="/api/v1")
    limiter.reset()
    return TestClient(app)


BODY = {"aoi_geojson": AOI, "start_date": START, "end_date": END, "layer": {"kind": "rgb", "bands": ["B4", "B3", "B2"], "min": [0, 0, 0], "max": [0.3, 0.3, 0.3], "gamma": 1.0}}


def test_catalog_has_everything_the_panel_needs(client):
    c = client.get("/api/v1/image-lab/catalog").json()
    assert [b["id"] for b in c["bands"]] == list(lm.BAND_IDS)
    assert len(c["composites"]) >= 6 and all(len(x["bands"]) == 3 for x in c["composites"])
    assert {i["id"] for i in c["indices"]} == {"ndvi", "ndwi", "mndwi", "ndbi", "savi", "evi", "ndsi", "ndmi", "ndre", "msavi2", "nbr"}
    pal = {p["id"] for p in c["palettes"]}
    for i in c["indices"]:
        assert lm.check_expression(i["expression"])["ok"] and i["default_min"] < i["default_max"] and i["default_palette"] in pal
    assert c["limits"]["max_window_days"] == 366 and c["limits"]["histogram_bins"] == 64 and set(c["functions"]) == set(lm.FUNCTIONS)


def test_expression_check_route(client):
    ok = client.post("/api/v1/image-lab/expression/check", json={"expression": "(B8-B4)/(B8+B4)"}).json()
    bad = client.post("/api/v1/image-lab/expression/check", json={"expression": "B8+"}).json()
    assert ok["ok"] and ok["bands"] == ["B4", "B8"] and bad["ok"] is False and bad["position"] == 3


def test_render_route_validates_before_touching_earth_engine(client, monkeypatch):
    calls = []
    monkeypatch.setattr(ep.lab, "render_layer", lambda *a: calls.append(a) or {"tile_url": "u"})
    r = client.post("/api/v1/image-lab/render", json=BODY)
    assert r.status_code == 200 and r.json() == {"tile_url": "u"} and len(calls) == 1
    for patch in ({"min": [0.3, 0, 0]}, {"gamma": 9}, {"bands": ["B4", "B3"]}, {"kind": "xyz"}, {"palette": "nope", "kind": "single", "bands": ["B8"], "min": [0], "max": [1]}):
        bad = {**BODY, "layer": {**BODY["layer"], **patch}}
        assert client.post("/api/v1/image-lab/render", json=bad).status_code == 422
    assert len(calls) == 1


def test_route_errors_distinguish_the_users_mistake_from_an_earth_engine_failure(client, monkeypatch):
    def boom(*a): raise RuntimeError("EE quota")
    monkeypatch.setattr(ep.lab, "render_layer", boom)
    r = client.post("/api/v1/image-lab/render", json=BODY)
    assert r.status_code == 502 and "EE quota" in r.json()["detail"]

    def nope(*a): raise ValueError("No Sentinel-2 imagery found")
    monkeypatch.setattr(ep.lab, "render_layer", nope)
    r = client.post("/api/v1/image-lab/render", json=BODY)
    assert r.status_code == 422 and "No Sentinel-2" in r.json()["detail"]


def test_stats_are_cached_for_identical_requests_and_not_for_different_ones(client, monkeypatch):
    calls = []
    monkeypatch.setattr(ep.lab, "compute_stats", lambda *a: calls.append(a) or {"channels": []})
    for _ in range(2):
        assert client.post("/api/v1/image-lab/stats", json=BODY).status_code == 200
    assert len(calls) == 1
    other = {**BODY, "end_date": "2024-03-30"}
    client.post("/api/v1/image-lab/stats", json=other)
    other_bands = {**BODY, "layer": {**BODY["layer"], "bands": ["B8", "B4", "B3"]}}
    client.post("/api/v1/image-lab/stats", json=other_bands)
    nomask = {**BODY, "cloud_mask": False}
    client.post("/api/v1/image-lab/stats", json=nomask)
    assert len(calls) == 4
    seen = {(c[4]) for c in calls}
    assert seen == {True, False}                                       # cloud_mask reaches the service


def test_stats_does_not_need_a_display_range(client, monkeypatch):
    monkeypatch.setattr(ep.lab, "compute_stats", lambda *a: {"channels": []})
    body = {**BODY, "layer": {"kind": "expression", "expression": "B8-B4"}}
    assert client.post("/api/v1/image-lab/stats", json=body).status_code == 200


def test_spectrum_route_checks_the_point_and_the_expression(client, monkeypatch):
    seen = []
    monkeypatch.setattr(ep.lab, "compute_spectrum", lambda *a: seen.append(a) or {"bands": []})
    base = {"aoi_geojson": AOI, "start_date": START, "end_date": END}
    assert client.post("/api/v1/image-lab/spectrum", json={**base, "point": {"lat": 26.9, "lon": 75.8}}).status_code == 200
    assert seen[0][5] == {"lat": 26.9, "lon": 75.8} and seen[0][6] is None
    for pt in ({"lat": 91, "lon": 0}, {"lat": 0, "lon": 181}, {"lat": 0}, {"lon": 5}, {}):
        assert client.post("/api/v1/image-lab/spectrum", json={**base, "point": pt}).status_code == 422, pt
    assert client.post("/api/v1/image-lab/spectrum", json={**base, "expression": "B8+"}).status_code == 422
    assert client.post("/api/v1/image-lab/spectrum", json={**base, "expression": "B8-B4"}).status_code == 200
    assert seen[-1][6] == lm.parse_expression("B8-B4")
    assert len(seen) == 2


def test_scenes_and_export_routes(client, monkeypatch):
    monkeypatch.setattr(ep.lab, "list_scenes", lambda a, s, e: {"scenes": [], "total": 0})
    assert client.post("/api/v1/image-lab/scenes", json={"aoi_geojson": AOI, "start_date": START, "end_date": END}).status_code == 200
    got = []
    monkeypatch.setattr(ep.lab, "export_links", lambda *a: got.append(a) or {"geotiff_url": "g"})
    assert client.post("/api/v1/image-lab/export", json={**BODY, "scale": 30}).json() == {"geotiff_url": "g"}
    assert got[0][-1] == 30
    assert client.post("/api/v1/image-lab/export", json={**BODY, "layer": {**BODY["layer"], "min": [1, 1, 1]}}).status_code == 422
