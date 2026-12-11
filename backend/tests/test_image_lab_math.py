"""Image Lab maths (no Earth Engine): the band-math parser and its masking rules, layer validation, stretch suggestions, histogram parsing, presets.
The expression tests evaluate the parsed AST with numpy and compare with the same formula written independently in Python, so a wrong precedence,
associativity or mask shows up as a different number. pytest tests/test_image_lab_math.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import pytest

from app.services import gee_remote_sensing as rs
from app.services import image_lab_math as lm
from image_lab_fakes import NumpyOps


RNG = np.random.default_rng(7)
ENV = {b: RNG.uniform(0.02, 0.6, 50) for b in lm.BAND_IDS}


def ev(text, env=ENV):
    return lm.compile_expression(lm.parse_expression(text), NumpyOps(env))


# ------------------------------------------------------------------------------------------------ precedence and associativity
CASES = {
    "(B8-B4)/(B8+B4)": lambda e: (e["B8"] - e["B4"]) / (e["B8"] + e["B4"]),
    "B8-B4-B3": lambda e: (e["B8"] - e["B4"]) - e["B3"],                          # left-associative
    "B8/B4/B3": lambda e: (e["B8"] / e["B4"]) / e["B3"],
    "2*B4+B3*3": lambda e: 2 * e["B4"] + e["B3"] * 3,                              # * binds tighter than +
    "B8+B4*B3": lambda e: e["B8"] + e["B4"] * e["B3"],
    "-B8^2": lambda e: -(e["B8"] ** 2),                                            # unary minus applies after the power
    "2^B4^2": lambda e: 2 ** (e["B4"] ** 2),                                       # power is right-associative
    "B8**2": lambda e: e["B8"] ** 2,
    "2^-1*B4": lambda e: 0.5 * e["B4"],
    "min(B3,B4)+max(B3,B4)": lambda e: np.minimum(e["B3"], e["B4"]) + np.maximum(e["B3"], e["B4"]),
    "abs(B3-B8)": lambda e: np.abs(e["B3"] - e["B8"]),
    "sqrt(B8)": lambda e: np.sqrt(e["B8"]),
    "log(B8)+exp(B4)": lambda e: np.log(e["B8"]) + np.exp(e["B4"]),
    "b8a - B11": lambda e: e["B8A"] - e["B11"],                                    # band names are case-insensitive
    "2e-1*B4": lambda e: 0.2 * e["B4"],
    "+B4": lambda e: e["B4"],
    "B4 * (1 + 2) / 3": lambda e: e["B4"],                                         # constants fold
}


@pytest.mark.parametrize("text", list(CASES))
def test_expression_equals_the_formula_written_out(text):
    assert np.allclose(ev(text), CASES[text](ENV), rtol=1e-12, atol=1e-12)


def test_the_printed_form_is_unambiguous_and_stable():
    assert lm.check_expression("B8 - B4 - B3")["normalized"] == "((B8-B4)-B3)"
    assert lm.check_expression("2^3^2*B4")["normalized"] == "((2^(3^2))*B4)"
    assert lm.check_expression("b8**2")["normalized"] == "(B8^2)"
    assert lm.check_expression("(B8-B4)/(B8+B4)")["bands"] == ["B4", "B8"]
    assert lm.check_expression("B8A+B11+B2")["bands"] == ["B2", "B8A", "B11"]      # catalogue order, no duplicates
    assert lm.check_expression("B4+B4*B4")["bands"] == ["B4"]


# ------------------------------------------------------------------------------------------------ a pixel with no value is masked, never invented
def test_a_pixel_without_a_defined_value_is_masked():
    env = {"B4": np.array([0.0, 0.1, -0.2, 0.3]), "B8": np.array([0.0, 0.1, 0.4, 0.3])}
    nd = ev("(B8-B4)/(B8+B4)", env)
    assert np.isnan(nd[0]) and nd[1] == 0.0 and nd[3] == 0.0                      # 0/0 is masked, 0/0.2 is a real 0
    assert nd[2] == pytest.approx(3.0)                                             # (0.4+0.2)/(0.4-0.2): defined, even though B4 is negative
    s = ev("sqrt(B4)", env)
    assert np.isnan(s[2]) and s[0] == 0.0 and s[1] == pytest.approx(np.sqrt(0.1))   # sqrt(-0.2) masked; sqrt(0) is a real 0
    lg = ev("log(B4)", env)
    assert np.isnan(lg[0]) and np.isnan(lg[2]) and lg[1] == pytest.approx(np.log(0.1))
    p = ev("B4^0.5", env)
    assert np.isnan(p[2]) and p[3] == pytest.approx(np.sqrt(0.3))                  # negative base to a fractional power
    q = ev("B4^2", env)
    assert not np.isnan(q).any() and q[2] == pytest.approx(0.04)                   # integer power of a negative is fine


@pytest.mark.parametrize("text", ["B4/0", "B4/(2-2)", "B4/0.0"])
def test_division_by_a_constant_zero_is_refused(text):
    with pytest.raises(lm.ExpressionError):
        ev(text)


@pytest.mark.parametrize("text", ["sqrt(0-1)+B4", "log(0)+B4", "(0-8)^0.5+B4", "1/0+B4"])
def test_a_constant_part_with_no_real_value_is_refused(text):
    with pytest.raises(lm.ExpressionError):
        ev(text)


# ------------------------------------------------------------------------------------------------ what is refused, and where
@pytest.mark.parametrize("text,pos", [
    ("B8+", 3), ("(B8", 3), ("B8 B4", 3), ("B8 $ B4", 3), ("foo(B4)", 0), ("B10+1", 0), ("B13", 0), ("B8)", 2), ("*B8", 0), ("sqrt(B8,B4)", 0), ("min(B8)", 0),
])
def test_bad_expressions_are_refused_at_the_right_place(text, pos):
    with pytest.raises(lm.ExpressionError) as e:
        lm.parse_expression(text)
    assert e.value.position == pos, e.value.message


@pytest.mark.parametrize("text", ["", "   ", None, 5, "1+2", "(3)", "exp(1)", "2^3"])
def test_empty_and_band_free_expressions_are_refused(text):
    with pytest.raises(lm.ExpressionError):
        lm.parse_expression(text)


@pytest.mark.parametrize("text", ["__import__('os')", "B4; B8", "B4.real", "B4[0]", "lambda: 1", "B4 if B8 else B3", "B4 // B8", "B4 % 2", "B4 & B8", "'B4'"])
def test_nothing_outside_the_grammar_gets_through(text):
    assert lm.check_expression(text)["ok"] is False


def test_size_limits():
    long_ok = "+".join(["B4"] * 25)                                                # 49 nodes
    assert lm.check_expression(long_ok)["ok"]
    assert not lm.check_expression("+".join(["B4"] * 40))["ok"]                    # > 60 nodes
    assert not lm.check_expression("B4+" * 100 + "B8")["ok"]                         # > 200 characters
    assert lm.check_expression("(" * 15 + "B4" + ")" * 15)["ok"]
    assert not lm.check_expression("(" * 17 + "B4" + ")" * 17)["ok"]
    assert not lm.check_expression("-" * 20 + "B4")["ok"]


def test_check_expression_shape():
    ok, bad = lm.check_expression("B8-B4"), lm.check_expression("B8-")
    assert ok == {"ok": True, "bands": ["B4", "B8"], "normalized": "(B8-B4)"}
    assert bad["ok"] is False and isinstance(bad["error"], str) and bad["position"] == 3


# ------------------------------------------------------------------------------------------------ layer validation
def layer(**kw):
    base = dict(kind="rgb", bands=["B4", "B3", "B2"], expression=None, mins=[0, 0, 0], maxs=[0.3, 0.3, 0.3], gamma=1.0, palette=None)
    base.update(kw)
    return lm.validate_layer(base["kind"], base["bands"], base["expression"], base["mins"], base["maxs"], base["gamma"], base["palette"])


def test_a_valid_layer_is_normalised():
    s = layer(bands=["b4", "B3", "b2"])
    assert s["bands"] == ["B4", "B3", "B2"] and s["min"] == [0.0] * 3 and s["max"] == [0.3] * 3 and s["gamma"] == 1.0 and "palette" not in s
    s1 = layer(kind="single", bands=["B8"], mins=[0], maxs=[0.5])
    assert s1["palette"] == "gray" and s1["bands"] == ["B8"]
    se = layer(kind="expression", bands=None, expression="(b8-b4)/(b8+b4)", mins=[-0.2], maxs=[0.8], palette="rdylgn")
    assert se["expression"] == "((B8-B4)/(B8+B4))" and se["bands"] == ["B4", "B8"] and se["palette"] == "rdylgn"
    assert layer(bands=["B4", "B4", "B4"])["bands"] == ["B4", "B4", "B4"]            # a grayscale-from-one-band rgb is allowed


@pytest.mark.parametrize("kw", [
    dict(kind="hsv"), dict(kind=None), dict(bands=["B4", "B3"]), dict(bands=["B4", "B3", "B2", "B8"]), dict(bands=["B4", "B3", "B10"]), dict(bands="B4B3B2"),
    dict(kind="single", bands=["B8", "B4"], mins=[0], maxs=[1]), dict(kind="single", bands=[], mins=[0], maxs=[1]),
    dict(mins=[0, 0], maxs=[1, 1]), dict(mins=[0, 0, 0], maxs=[1]), dict(mins=None), dict(maxs="0.3"),
    dict(mins=[0, 0, 0.3], maxs=[0.3, 0.3, 0.3]), dict(mins=[0.5, 0, 0], maxs=[0.3, 0.3, 0.3]),             # min >= max
    dict(mins=[float("nan"), 0, 0]), dict(maxs=[float("inf"), 1, 1]), dict(mins=[True, 0, 0]), dict(mins=["0", 0, 0]), dict(mins=[-2e4, 0, 0]), dict(maxs=[2e4, 1, 1]),
    dict(gamma=0.09), dict(gamma=5.01), dict(gamma=float("nan")), dict(gamma="1"), dict(gamma=0.0), dict(gamma=-1),
    dict(kind="single", bands=["B8"], mins=[0], maxs=[1], palette="rainbow"),
    dict(kind="expression", bands=None, expression="1+2", mins=[0], maxs=[1]),
])
def test_invalid_layers_are_refused(kw):
    with pytest.raises(ValueError):
        layer(**kw)


def test_gamma_limits_are_inclusive():
    assert layer(gamma=0.1)["gamma"] == 0.1 and layer(gamma=5.0)["gamma"] == 5.0 and layer(gamma=None)["gamma"] == 1.0


def test_build_vis_never_carries_a_gamma_and_gamma_has_one_defined_direction():
    rgb = lm.build_vis(layer(bands=["B8", "B4", "B3"], mins=[0, 0.01, 0.02], maxs=[0.5, 0.3, 0.2], gamma=1.3))
    assert rgb == {"bands": ["B8", "B4", "B3"], "min": [0.0, 0.01, 0.02], "max": [0.5, 0.3, 0.2]}
    single = lm.build_vis(layer(kind="single", bands=["B11"], mins=[0.05], maxs=[0.4], gamma=0.8, palette="magma"))
    assert single == {"min": 0.05, "max": 0.4, "palette": lm.PALETTES["magma"]["colors"]}
    assert lm.gamma_exponent(2.0) == 0.5 and lm.gamma_exponent(0.5) == 2.0 and lm.gamma_exponent(1.0) == 1.0
    assert 0.25 ** lm.gamma_exponent(2.0) > 0.25 > 0.25 ** lm.gamma_exponent(0.5), "gamma > 1 brightens, gamma < 1 darkens"
    assert "1 / gamma" in lm.GAMMA_FORMULA


# ------------------------------------------------------------------------------------------------ statistics, stretch, histogram
RAW = {"ch0_mean": 0.20, "ch0_stdDev": 0.05, "ch0_min": 0.01, "ch0_max": 0.90, "ch0_p1": 0.03, "ch0_p2": 0.05, "ch0_p5": 0.08, "ch0_p50": 0.19,
       "ch0_p95": 0.31, "ch0_p98": 0.36, "ch0_p99": 0.40}


def test_channel_stats_reads_the_reducer_keys_and_never_turns_missing_into_zero():
    st = lm.channel_stats("ch0", RAW)
    assert st["mean"] == 0.2 and st["std"] == 0.05 and st["p98"] == 0.36 and st["min"] == 0.01 and st["has_data"] is True
    empty = lm.channel_stats("ch1", RAW)
    assert empty["mean"] is None and empty["p2"] is None and empty["has_data"] is False
    partial = lm.channel_stats("ch0", {**RAW, "ch0_p98": None})
    assert partial["p98"] is None and partial["has_data"] is False
    zero = lm.channel_stats("ch0", {**RAW, "ch0_min": 0.0})
    assert zero["min"] == 0.0 and zero["has_data"] is True                          # a real zero is not "missing"
    assert lm.channel_stats("ch0", {**RAW, "ch0_mean": float("nan")})["mean"] is None


def test_suggested_stretches():
    sug = lm.suggest_stretches(lm.channel_stats("ch0", RAW))
    assert sug["p2_p98"] == [0.05, 0.36] and sug["p1_p99"] == [0.03, 0.4] and sug["p5_p95"] == [0.08, 0.31] and sug["minmax"] == [0.01, 0.9]
    assert sug["mean_2sd"] == [0.1, 0.3]
    # mean +- 2 sd is kept inside the real range
    wide = lm.suggest_stretches(lm.channel_stats("ch0", {**RAW, "ch0_std": 0.5, "ch0_stdDev": 0.5}))
    assert wide["mean_2sd"] == [0.01, 0.9]
    # no data -> nothing is invented
    assert set(lm.suggest_stretches(lm.channel_stats("ch9", RAW)).values()) == {None}
    # a flat channel has no stretch
    flat = lm.channel_stats("ch0", {**RAW, "ch0_p2": 0.2, "ch0_p98": 0.2, "ch0_stdDev": 0.0})
    s = lm.suggest_stretches(flat)
    assert s["p2_p98"] is None and s["mean_2sd"] is None and s["p1_p99"] == [0.03, 0.4]


def test_histogram_range_pads_and_stays_inside_the_data():
    roomy = lm.channel_stats("ch0", {**RAW, "ch0_min": -0.5, "ch0_max": 2.0})
    lo, hi = lm.histogram_range(roomy)
    assert lo == pytest.approx(0.03 - 0.1 * 0.37) and hi == pytest.approx(0.40 + 0.1 * 0.37)     # 10% of the p1-p99 span on each side
    lo, hi = lm.histogram_range(lm.channel_stats("ch0", RAW))
    assert lo == 0.01 and hi == pytest.approx(0.437)                                              # low side clamped to the real minimum
    tight = lm.channel_stats("ch0", {**RAW, "ch0_min": 0.035, "ch0_max": 0.41})
    lo, hi = lm.histogram_range(tight)
    assert lo == 0.035 and hi == 0.41                                               # never beyond the real min/max
    assert lm.histogram_range(lm.channel_stats("ch0", {**RAW, "ch0_p1": 0.2, "ch0_p99": 0.2})) is None
    assert lm.histogram_range(lm.channel_stats("ch5", RAW)) is None


def _hist(n=lm.HIST_BINS, c=3):
    return [[i * 0.01, c] for i in range(n)]


def test_histogram_parsing_accepts_only_the_expected_shape():
    h = lm.parse_fixed_histogram(_hist(), 0.0, 0.64)
    assert h["bins"] == 64 and h["lo"] == 0.0 and h["hi"] == 0.64 and sum(h["counts"]) == 192 and len(h["counts"]) == 64
    bad = [None, [], "x", _hist(10), _hist(65), [[0, 1]] * 63 + [[0]], [[0, 1]] * 63 + [[0, -1]], [[0, 1]] * 63 + [[0, "a"]], [[0, 1]] * 63 + [[0, None]],
           [[0, 1]] * 63 + [[0, float("nan")]], [[0, 1]] * 63 + [[0, True]], _hist(c=0), [[0, 1]] * 63 + [5]]
    for b in bad:
        assert lm.parse_fixed_histogram(b, 0.0, 1.0) is None, b


def test_spectrum_rows_keep_order_wavelengths_and_distinguish_zero_from_missing():
    rows = lm.spectrum_rows({"B2": 0.0, "B4": 0.05, "B8": None, "B12": float("nan")})
    assert [r["band"] for r in rows] == list(lm.BAND_IDS) and len(rows) == 12
    by = {r["band"]: r for r in rows}
    assert by["B2"]["reflectance"] == 0.0 and by["B4"]["reflectance"] == 0.05
    assert by["B8"]["reflectance"] is None and by["B12"]["reflectance"] is None and by["B1"]["reflectance"] is None
    assert by["B8A"]["wavelength_nm"] == 864.8 and by["B11"]["resolution_m"] == 20


# ------------------------------------------------------------------------------------------------ catalogue
def test_band_table():
    assert len(lm.S2_BANDS) == 12 and "B10" not in lm.BAND_IDS
    wl = [b["wavelength_nm"] for b in lm.S2_BANDS]
    assert wl == sorted(wl), "listed from short to long wavelength"
    assert max(abs(b["wavelength_nm"] - b["wavelength_nm_s2b"]) for b in lm.S2_BANDS) < 17
    assert {b["id"]: b["resolution_m"] for b in lm.S2_BANDS} == {"B1": 60, "B2": 10, "B3": 10, "B4": 10, "B5": 20, "B6": 20, "B7": 20, "B8": 10, "B8A": 20, "B9": 60, "B11": 20, "B12": 20}


def test_every_s2_composite_recipe_uses_real_bands_and_every_palette_has_colours():
    recipes = {k: v for k, v in rs.SPECTRAL_COMPOSITES.items() if v.get("sensor") == "S2"}
    assert len(recipes) >= 6
    for k, v in recipes.items():
        assert len(v["bands"]) == 3 and all(b in lm.BAND_IDS for b in v["bands"]), k
    for pid, p in lm.PALETTES.items():
        assert len(p["colors"]) >= 2 and all(c.startswith("#") and len(c) == 7 for c in p["colors"]), pid
    assert lm.DEFAULT_PALETTE in lm.PALETTES and set(lm.INDEX_DEFAULT_PALETTE.values()) <= set(lm.PALETTES)


def published(r):
    nd = lambda a, b: (a - b) / (a + b)
    return {"ndvi": nd(r["B8"], r["B4"]), "ndwi": nd(r["B3"], r["B8"]), "mndwi": nd(r["B3"], r["B11"]), "ndbi": nd(r["B11"], r["B8"]),
            "savi": 1.5 * (r["B8"] - r["B4"]) / (r["B8"] + r["B4"] + 0.5),
            "evi": 2.5 * (r["B8"] - r["B4"]) / (r["B8"] + 6 * r["B4"] - 7.5 * r["B2"] + 1),
            "ndsi": nd(r["B3"], r["B11"]), "ndmi": nd(r["B8"], r["B11"]), "ndre": nd(r["B8"], r["B5"]),
            "msavi2": (2 * r["B8"] + 1 - np.sqrt((2 * r["B8"] + 1) ** 2 - 8 * (r["B8"] - r["B4"]))) / 2, "nbr": nd(r["B8"], r["B12"])}


def test_every_index_preset_equals_its_published_formula():
    presets = {p["id"]: p for p in lm.index_expression_presets(rs.INDEX_DEFINITIONS)}
    want = published(ENV)
    assert set(presets) == set(want) == set(rs.INDEX_DEFINITIONS)
    for iid, p in presets.items():
        assert lm.check_expression(p["expression"])["ok"], iid
        assert np.allclose(ev(p["expression"]), want[iid], rtol=1e-12, atol=1e-12), iid
        assert p["citation"] and p["label"]
