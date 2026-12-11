"""Image Lab maths — pure Python, no Earth Engine, so every rule here can be tested (and can fail) offline.

What lives here: the Sentinel-2 band table, the band-math expression parser (our own grammar; nothing the user types is ever eval'd or handed to
Earth Engine as text), display-parameter validation, the contrast-stretch suggestions, and the parsing of an Earth Engine histogram.
What does NOT live here: any claim about what a colour or an index value means for a field, a flood or a fire. This is an image-handling tool.

Honesty rules: a stretch changes how pixels are DISPLAYED, never the data. A pixel that cannot be computed (zero denominator, sqrt of a negative,
a log of zero) is MASKED, never given a made-up number. A missing statistic is None, never 0.
"""
from __future__ import annotations

import math
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

# ── Sentinel-2 SR bands. Wavelengths and pixel sizes are the Earth Engine catalogue's (COPERNICUS/S2_SR_HARMONIZED): centre wavelength for S2A and S2B.
# B10 does not exist in the SR product. Reflectance = DN / 10000 (scale 0.0001 in the catalogue).
S2_BANDS: List[Dict[str, Any]] = [
    {"id": "B1", "name": "Aerosols", "wavelength_nm": 443.9, "wavelength_nm_s2b": 442.3, "resolution_m": 60},
    {"id": "B2", "name": "Blue", "wavelength_nm": 496.6, "wavelength_nm_s2b": 492.1, "resolution_m": 10},
    {"id": "B3", "name": "Green", "wavelength_nm": 560.0, "wavelength_nm_s2b": 559.0, "resolution_m": 10},
    {"id": "B4", "name": "Red", "wavelength_nm": 664.5, "wavelength_nm_s2b": 665.0, "resolution_m": 10},
    {"id": "B5", "name": "Red Edge 1", "wavelength_nm": 703.9, "wavelength_nm_s2b": 703.8, "resolution_m": 20},
    {"id": "B6", "name": "Red Edge 2", "wavelength_nm": 740.2, "wavelength_nm_s2b": 739.1, "resolution_m": 20},
    {"id": "B7", "name": "Red Edge 3", "wavelength_nm": 782.5, "wavelength_nm_s2b": 779.7, "resolution_m": 20},
    {"id": "B8", "name": "NIR", "wavelength_nm": 835.1, "wavelength_nm_s2b": 833.0, "resolution_m": 10},
    {"id": "B8A", "name": "Red Edge 4 (narrow NIR)", "wavelength_nm": 864.8, "wavelength_nm_s2b": 864.0, "resolution_m": 20},
    {"id": "B9", "name": "Water vapour", "wavelength_nm": 945.0, "wavelength_nm_s2b": 943.2, "resolution_m": 60},
    {"id": "B11", "name": "SWIR 1", "wavelength_nm": 1613.7, "wavelength_nm_s2b": 1610.4, "resolution_m": 20},
    {"id": "B12", "name": "SWIR 2", "wavelength_nm": 2202.4, "wavelength_nm_s2b": 2185.7, "resolution_m": 20},
]
BAND_IDS: Tuple[str, ...] = tuple(b["id"] for b in S2_BANDS)
REFLECTANCE_DIVISOR = 10000.0

# ── Colour ramps for single-band / index display. Display choices only (ColorBrewer-style 5-class ramps), not measurements.
PALETTES: Dict[str, Dict[str, Any]] = {
    "gray": {"label": "Grayscale", "colors": ["#000000", "#ffffff"]},
    "viridis": {"label": "Viridis", "colors": ["#440154", "#3b528b", "#21918c", "#5ec962", "#fde725"]},
    "magma": {"label": "Magma", "colors": ["#000004", "#51127c", "#b73779", "#fc8961", "#fcfdbf"]},
    "rdylgn": {"label": "Red-Yellow-Green", "colors": ["#d73027", "#fc8d59", "#ffffbf", "#91cf60", "#1a9850"]},
    "blues": {"label": "Blues", "colors": ["#eff3ff", "#bdd7e7", "#6baed6", "#3182bd", "#08519c"]},
    "brbg": {"label": "Brown-Teal", "colors": ["#8c510a", "#f6e8c3", "#c7eae5", "#01665e"]},
    "ylorrd": {"label": "Yellow-Orange-Red", "colors": ["#ffffcc", "#fed976", "#fd8d3c", "#e31a1c"]},
    "snow": {"label": "Deep blue to white", "colors": ["#08306b", "#4292c6", "#c6dbef", "#ffffff"]},
}

# Which ramp each Spectra index uses by default: the same colours the Spectra toolkit already draws it with (gee_remote_sensing.INDEX_PALETTES).
INDEX_DEFAULT_PALETTE: Dict[str, str] = {
    "ndvi": "rdylgn", "savi": "rdylgn", "evi": "rdylgn", "ndre": "rdylgn", "msavi2": "rdylgn", "nbr": "rdylgn",
    "ndwi": "brbg", "mndwi": "brbg", "ndmi": "brbg", "ndbi": "ylorrd", "ndsi": "snow",
}
DEFAULT_PALETTE = "gray"

# ── Limits
MAX_EXPR_LEN = 200
MAX_EXPR_NODES = 60
MAX_EXPR_DEPTH = 16
GAMMA_MIN, GAMMA_MAX = 0.1, 5.0
STRETCH_ABS_LIMIT = 1.0e4
HIST_BINS = 64
HIST_PAD = 0.10
PERCENTILES = (1, 2, 5, 50, 95, 98, 99)          # integer percentiles only: the Earth Engine output key is "<band>_p<N>"
FIXED_REFLECTANCE_STRETCH = (0.0, 0.3)            # the display range the app has always used for natural colour (gamma 1.3 there)
LAYER_KINDS = ("rgb", "single", "expression")


class ExpressionError(ValueError):
    """A band-math expression we refuse, with the character position it was refused at (None when not tied to one spot)."""

    def __init__(self, message: str, position: Optional[int] = None):
        super().__init__(message)
        self.message, self.position = message, position

    def as_dict(self) -> Dict[str, Any]:
        return {"error": self.message, "position": self.position}


# ──────────────────────────────────────────────────────────────────────────────────────────────── band-math parser
_TOKEN = re.compile(r"\s*(?:(?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)|(?P<name>[A-Za-z_][A-Za-z_0-9]*)|(?P<op>\*\*|[-+*/^(),]))")
FUNCTIONS: Dict[str, int] = {"sqrt": 1, "abs": 1, "log": 1, "exp": 1, "min": 2, "max": 2}   # log = natural logarithm


def _tokenize(text: str) -> List[Tuple[str, Any, int]]:
    out, i, n = [], 0, len(text)
    while i < n:
        if text[i].isspace():
            i += 1
            continue
        m = _TOKEN.match(text, i)
        if not m:
            raise ExpressionError(f"Unexpected character {text[i]!r}.", i)
        start = i                                    # whitespace was skipped above, so the token starts exactly here
        if m.group("num") is not None:
            value = float(m.group("num"))
            if not math.isfinite(value):
                raise ExpressionError("That number is too large.", start)
            out.append(("num", value, start))
        elif m.group("name") is not None:
            out.append(("name", m.group("name"), start))
        else:
            op = m.group("op")
            out.append(("op", "^" if op == "**" else op, start))
        i = m.end()
    return out


class _Parser:
    def __init__(self, tokens: List[Tuple[str, Any, int]], text_len: int):
        self.t, self.i, self.end, self.nodes = tokens, 0, text_len, 0

    def peek(self) -> Optional[Tuple[str, Any, int]]:
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self) -> Tuple[str, Any, int]:
        tok = self.peek()
        if tok is None:
            raise ExpressionError("The expression ends too early.", self.end)
        self.i += 1
        return tok

    def accept(self, op: str) -> bool:
        tok = self.peek()
        if tok and tok[0] == "op" and tok[1] == op:
            self.i += 1
            return True
        return False

    def need(self, op: str) -> None:
        tok = self.peek()
        if not (tok and tok[0] == "op" and tok[1] == op):
            raise ExpressionError(f"Expected {op!r}.", tok[2] if tok else self.end)
        self.i += 1

    def count(self, depth: int) -> None:
        self.nodes += 1
        if self.nodes > MAX_EXPR_NODES:
            raise ExpressionError(f"The expression is too long (more than {MAX_EXPR_NODES} terms).", None)
        if depth > MAX_EXPR_DEPTH:
            raise ExpressionError(f"The expression is nested too deeply (more than {MAX_EXPR_DEPTH} levels).", None)

    def expr(self, d: int) -> tuple:
        node = self.term(d)
        while True:
            tok = self.peek()
            if tok and tok[0] == "op" and tok[1] in "+-":
                self.i += 1
                node = ("bin", tok[1], node, self.term(d))
                self.count(d)
            else:
                return node

    def term(self, d: int) -> tuple:
        node = self.unary(d)
        while True:
            tok = self.peek()
            if tok and tok[0] == "op" and tok[1] in "*/":
                self.i += 1
                node = ("bin", tok[1], node, self.unary(d))
                self.count(d)
            else:
                return node

    def unary(self, d: int) -> tuple:
        tok = self.peek()
        if tok and tok[0] == "op" and tok[1] in "+-":
            self.i += 1
            inner = self.unary(d + 1)
            self.count(d)
            return ("neg", inner) if tok[1] == "-" else inner
        return self.power(d)

    def power(self, d: int) -> tuple:
        base = self.atom(d)
        if self.accept("^"):
            exp = self.unary(d + 1)                  # right-associative; "2^-1" allowed; "-B8^2" is -(B8^2)
            self.count(d)
            return ("bin", "^", base, exp)
        return base

    def atom(self, d: int) -> tuple:
        kind, val, pos = self.take()
        self.count(d)
        if kind == "num":
            return ("num", val)
        if kind == "name":
            nxt = self.peek()
            low = val.lower()
            if nxt and nxt[0] == "op" and nxt[1] == "(":
                if low not in FUNCTIONS:
                    raise ExpressionError(f"Unknown function {val!r}. Available: {', '.join(sorted(FUNCTIONS))}.", pos)
                self.i += 1
                args = [self.expr(d + 1)]
                while self.accept(","):
                    args.append(self.expr(d + 1))
                self.need(")")
                if len(args) != FUNCTIONS[low]:
                    raise ExpressionError(f"{low}() takes {FUNCTIONS[low]} argument(s), not {len(args)}.", pos)
                return ("fn", low, args)
            up = val.upper()
            if up in BAND_IDS:
                return ("var", up)
            if up == "B10":
                raise ExpressionError("B10 (cirrus) is not in the surface-reflectance product.", pos)
            raise ExpressionError(f"Unknown name {val!r}. Bands: {', '.join(BAND_IDS)}.", pos)
        if kind == "op" and val == "(":
            node = self.expr(d + 1)
            self.need(")")
            return node
        raise ExpressionError(f"Unexpected {val!r}.", pos)


def parse_expression(text: Any) -> tuple:
    """Parse a band-math string into an AST, or raise ExpressionError. Needs at least one band; constants alone are refused."""
    if not isinstance(text, str) or not text.strip():
        raise ExpressionError("Type an expression, for example (B8-B4)/(B8+B4).", None)
    if len(text) > MAX_EXPR_LEN:
        raise ExpressionError(f"The expression is longer than {MAX_EXPR_LEN} characters.", None)
    parser = _Parser(_tokenize(text), len(text))
    ast = parser.expr(0)
    if parser.peek() is not None:
        tok = parser.peek()
        raise ExpressionError(f"Unexpected {tok[1]!r}.", tok[2])
    if not expression_bands(ast):
        raise ExpressionError("The expression uses no band, so there is no image to compute.", None)
    return ast


def expression_bands(ast: tuple) -> List[str]:
    """Distinct bands the expression reads, in catalogue order."""
    found: set = set()

    def walk(n: tuple) -> None:
        if n[0] == "var":
            found.add(n[1])
        elif n[0] == "neg":
            walk(n[1])
        elif n[0] == "bin":
            walk(n[2]); walk(n[3])
        elif n[0] == "fn":
            for a in n[2]:
                walk(a)
    walk(ast)
    return [b for b in BAND_IDS if b in found]


def check_expression(text: Any) -> Dict[str, Any]:
    """What the UI shows live: ok + the bands used, or the error and where."""
    try:
        ast = parse_expression(text)
    except ExpressionError as e:
        return {"ok": False, **e.as_dict()}
    return {"ok": True, "bands": expression_bands(ast), "normalized": to_string(ast)}


def to_string(ast: tuple) -> str:
    """Canonical text of an AST (fully parenthesised binaries), so two spellings of the same expression compare equal."""
    k = ast[0]
    if k == "num":
        return "%.10g" % ast[1]
    if k == "var":
        return ast[1]
    if k == "neg":
        return f"(-{to_string(ast[1])})"
    if k == "bin":
        return f"({to_string(ast[2])}{ast[1]}{to_string(ast[3])})"
    return f"{ast[1]}({','.join(to_string(a) for a in ast[2])})"


def compile_expression(ast: tuple, ops: Any) -> Any:
    """Evaluate the AST against a backend (`ops`): numpy arrays in the tests, Earth Engine images in production. The SAME walk serves both, so the
    tests exercise the production semantics. Constant-only sub-expressions are folded here in Python. A cell that has no defined value is masked:
    a zero denominator, sqrt of a negative, log of a non-positive, and for powers: an integer exponent >= 0 is plain; an integer exponent < 0 masks a zero
    base; a non-integer constant exponent masks a negative base (and a zero base too when the exponent is negative); a per-pixel exponent masks any base <= 0."""
    k = ast[0]
    if k == "num":
        return float(ast[1])
    if k == "var":
        return ops.var(ast[1])
    if k == "neg":
        a = compile_expression(ast[1], ops)
        return -a if isinstance(a, float) else ops.neg(a)
    if k == "bin":
        op = ast[1]
        a, b = compile_expression(ast[2], ops), compile_expression(ast[3], ops)
        if isinstance(a, float) and isinstance(b, float):
            return _fold(op, a, b)
        if op == "/" and isinstance(b, float) and b == 0:
            raise ExpressionError("Division by a constant zero.", None)
        return {"+": ops.add, "-": ops.sub, "*": ops.mul, "/": ops.div, "^": ops.pow}[op](a, b)
    name, args = ast[1], [compile_expression(a, ops) for a in ast[2]]
    if all(isinstance(a, float) for a in args):
        return _fold_fn(name, args)
    return getattr(ops, f"fn_{name}")(*args)


def _fold(op: str, a: float, b: float) -> float:
    if op == "+": return a + b
    if op == "-": return a - b
    if op == "*": return a * b
    if op == "/":
        if b == 0:
            raise ExpressionError("Division by a constant zero.", None)
        return a / b
    try:
        r = a ** b
    except (ZeroDivisionError, OverflowError):
        raise ExpressionError("That constant power cannot be computed.", None)
    if isinstance(r, complex) or not math.isfinite(r):
        raise ExpressionError("That constant power has no real value.", None)
    return float(r)


def _fold_fn(name: str, args: List[float]) -> float:
    a = args[0]
    try:
        if name == "sqrt": return math.sqrt(a)
        if name == "abs": return abs(a)
        if name == "log": return math.log(a)
        if name == "exp": return math.exp(a)
    except (ValueError, OverflowError):
        raise ExpressionError(f"{name}({a:g}) has no real value.", None)
    return min(args) if name == "min" else max(args)


# ──────────────────────────────────────────────────────────────────────────────────────────────── display parameters
def _finite(v: Any, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"{what} must be a finite number.")
    return float(v)


def validate_layer(kind: Any, bands: Any, expression: Any, mins: Any, maxs: Any, gamma: Any, palette: Any) -> Dict[str, Any]:
    """Check what the user chose and return a normalised layer spec; raises ValueError (message safe to show) when something is wrong."""
    if kind not in LAYER_KINDS:
        raise ValueError(f"layer kind must be one of {list(LAYER_KINDS)}.")
    n = 3 if kind == "rgb" else 1
    spec: Dict[str, Any] = {"kind": kind}
    if kind == "expression":
        ast = parse_expression(expression)
        spec["expression"], spec["ast"], spec["bands"] = to_string(ast), ast, expression_bands(ast)
    else:
        if not isinstance(bands, (list, tuple)) or len(bands) != n:
            raise ValueError(f"{'an rgb layer needs exactly 3 bands' if n == 3 else 'a single-band layer needs exactly 1 band'}.")
        norm = [str(b).upper() for b in bands]
        bad = [b for b in norm if b not in BAND_IDS]
        if bad:
            raise ValueError(f"unknown band(s) {bad}; valid bands: {list(BAND_IDS)}.")
        spec["bands"] = norm
    if not isinstance(mins, (list, tuple)) or not isinstance(maxs, (list, tuple)) or len(mins) != n or len(maxs) != n:
        raise ValueError(f"min and max need {n} value(s) each.")
    lo = [_finite(v, "min") for v in mins]
    hi = [_finite(v, "max") for v in maxs]
    for a, b in zip(lo, hi):
        if abs(a) > STRETCH_ABS_LIMIT or abs(b) > STRETCH_ABS_LIMIT:
            raise ValueError(f"min/max must be within +-{STRETCH_ABS_LIMIT:g}.")
        if not a < b:
            raise ValueError("each min must be smaller than its max.")
    g = _finite(1.0 if gamma is None else gamma, "gamma")
    if not GAMMA_MIN <= g <= GAMMA_MAX:
        raise ValueError(f"gamma must be between {GAMMA_MIN:g} and {GAMMA_MAX:g}.")
    spec.update(min=lo, max=hi, gamma=g)
    if kind != "rgb":
        pid = palette or DEFAULT_PALETTE
        if pid not in PALETTES:
            raise ValueError(f"unknown palette {pid!r}; valid: {list(PALETTES)}.")
        spec["palette"] = pid
    return spec


GAMMA_FORMULA = "display = ((value - min) / (max - min)) ^ (1 / gamma), after clipping the value to min..max"


def gamma_exponent(gamma: float) -> float:
    """The power applied to the 0..1 stretched value. gamma > 1 brightens the dark values, gamma < 1 darkens them (the usual image-editor convention).
    Earth Engine's own `gamma` option is NEVER used: its direction is not documented, and it is refused together with a colour palette
    ("Cannot provide both a gamma function and a fixed color palette"), so the one formula above serves colour composites and palette layers alike."""
    return 1.0 / gamma


def build_vis(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Earth Engine visualisation parameters for a validated layer spec, WITHOUT a gamma (a gamma other than 1 is applied to the image itself by
    image_lab._styled, which then maps 0..1). Band selection for rgb; a single-band image with a palette for the others."""
    if spec["kind"] == "rgb":
        return {"bands": list(spec["bands"]), "min": list(spec["min"]), "max": list(spec["max"])}
    return {"min": spec["min"][0], "max": spec["max"][0], "palette": list(PALETTES[spec["palette"]]["colors"])}


# ──────────────────────────────────────────────────────────────────────────────────────────────── statistics, stretch, histogram
def _r(v: Any, nd: int = 5) -> Optional[float]:
    return None if v is None or not isinstance(v, (int, float)) or not math.isfinite(v) else round(float(v), nd)


def reducer_keys(name: str) -> Dict[str, str]:
    """The Earth Engine output keys for one band of the combined reducer (mean, stdDev, minMax, percentile list)."""
    keys = {"mean": f"{name}_mean", "std": f"{name}_stdDev", "min": f"{name}_min", "max": f"{name}_max"}
    keys.update({f"p{p}": f"{name}_p{p}" for p in PERCENTILES})
    return keys


def channel_stats(name: str, raw: Dict[str, Any]) -> Dict[str, Any]:
    """One channel's statistics from the raw reducer dict. Anything Earth Engine did not return is None (never 0)."""
    out: Dict[str, Any] = {"name": name}
    for short, key in reducer_keys(name).items():
        out[short] = _r(raw.get(key))
    out["has_data"] = out["p2"] is not None and out["p98"] is not None and out["min"] is not None and out["max"] is not None
    return out


def histogram_range(st: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    """The value range the histogram is drawn over: 1st to 99th percentile padded by 10%, kept inside the real min/max. None when there is no spread."""
    if not st.get("has_data") or st.get("p1") is None or st.get("p99") is None:
        return None
    span = st["p99"] - st["p1"]
    if not span > 0:
        return None
    lo, hi = max(st["min"], st["p1"] - HIST_PAD * span), min(st["max"], st["p99"] + HIST_PAD * span)
    return (lo, hi) if hi > lo else None


def parse_fixed_histogram(raw: Any, lo: float, hi: float, bins: int = HIST_BINS) -> Optional[Dict[str, Any]]:
    """Earth Engine's fixedHistogram gives [[bucket_start, count], ...]. Anything else (None, wrong shape, negative or non-numeric counts) -> None,
    and the UI says the histogram is unavailable rather than drawing a guess."""
    if not isinstance(raw, (list, tuple)) or len(raw) != bins:
        return None
    counts: List[float] = []
    for row in raw:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            return None
        c = row[1]
        if isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(c) or c < 0:
            return None
        counts.append(float(c))
    if sum(counts) <= 0:
        return None
    return {"lo": _r(lo), "hi": _r(hi), "bins": bins, "counts": [int(c) if c == int(c) else round(c, 3) for c in counts]}


def suggest_stretches(st: Dict[str, Any]) -> Dict[str, Optional[List[float]]]:
    """Min/max pairs for the stretch menu, all computed from the same stats: percentile clips, full range, mean +- 2 sd (kept inside the real range)
    and, for reflectance bands, the fixed 0-0.3 range the app always used. None for any that cannot be computed."""
    out: Dict[str, Optional[List[float]]] = {k: None for k in ("p1_p99", "p2_p98", "p5_p95", "minmax", "mean_2sd")}
    if not st.get("has_data"):
        return out
    for key, (a, b) in {"p1_p99": ("p1", "p99"), "p2_p98": ("p2", "p98"), "p5_p95": ("p5", "p95"), "minmax": ("min", "max")}.items():
        if st.get(a) is not None and st.get(b) is not None and st[b] > st[a]:
            out[key] = [st[a], st[b]]
    if st.get("mean") is not None and st.get("std") is not None and st["std"] > 0:
        lo, hi = max(st["min"], st["mean"] - 2 * st["std"]), min(st["max"], st["mean"] + 2 * st["std"])
        if hi > lo:
            out["mean_2sd"] = [_r(lo), _r(hi)]
    return out


# ──────────────────────────────────────────────────────────────────────────────────────────────── spectrum
def spectrum_rows(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One row per Sentinel-2 band: reflectance (None where masked/missing) with its wavelength and native pixel size."""
    rows = []
    for b in S2_BANDS:
        v = raw.get(b["id"])
        rows.append({"band": b["id"], "name": b["name"], "wavelength_nm": b["wavelength_nm"], "resolution_m": b["resolution_m"], "reflectance": _r(v, 4)})
    return rows


# ──────────────────────────────────────────────────────────────────────────────────────────────── catalogue for the UI
def index_expression_presets(index_definitions: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Every index the Spectra toolkit defines, written as a band-math expression. Normalised differences come from each index's band pair; the
    three that are not simple differences carry the exact formula the toolkit computes (gee_remote_sensing._index_image)."""
    special = {
        "savi": "1.5*(B8-B4)/(B8+B4+0.5)",
        "evi": "2.5*(B8-B4)/(B8+6*B4-7.5*B2+1)",
        "msavi2": "(2*B8+1-sqrt((2*B8+1)^2-8*(B8-B4)))/2",
    }
    out = []
    for iid, d in index_definitions.items():
        expr = special.get(iid) or f"({d['bands'][0]}-{d['bands'][1]})/({d['bands'][0]}+{d['bands'][1]})"
        out.append({"id": iid, "label": d["label"], "expression": expr, "citation": d["citation"]})
    return out
