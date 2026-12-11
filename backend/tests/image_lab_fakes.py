"""Stand-ins for the Image Lab tests. Earth Engine is NOT reachable from the dev sandbox, so FakeEE is a small numpy-backed imitation that applies
the same arithmetic and keeps a real MASK per band (masked is not the same as NaN: an unmasked NaN/inf is a defect the tests can catch).
These fakes prove OUR logic (which bands go where, what is masked, what is reported); they say nothing about Earth Engine's own behaviour."""
from types import SimpleNamespace
from typing import Any, Dict, List

import numpy as np

SHAPE = (4, 4)


class NumpyOps:
    """Reference semantics for compile_expression: a pixel with no defined value is NaN (= masked)."""

    def __init__(self, env): self.env = env
    def var(self, n): return self.env[n]
    def neg(self, a): return -a
    def add(self, a, b): return a + b
    def sub(self, a, b): return a - b
    def mul(self, a, b): return a * b

    def div(self, a, b):
        a = np.asarray(a, dtype=float)
        b = np.asarray(b, dtype=float) * np.ones_like(a)
        return np.where(b == 0, np.nan, a / np.where(b == 0, 1, b))

    def pow(self, a, b):
        a = np.asarray(a, dtype=float) * np.ones(1)
        if isinstance(b, float):                                        # a constant exponent
            integral = b == round(b)
            if b < 0:
                ok = (a != 0) if integral else (a > 0)
            else:
                ok = np.ones_like(a, dtype=bool) if integral else (a >= 0)
        else:                                                           # a per-pixel exponent
            ok = a > 0
        with np.errstate(all="ignore"):
            return np.where(ok, np.power(np.where(ok, a, 1.0), b), np.nan)

    def fn_sqrt(self, a):
        with np.errstate(all="ignore"):
            return np.where(a >= 0, np.sqrt(np.where(a >= 0, a, 0)), np.nan)

    def fn_abs(self, a): return np.abs(a)

    def fn_log(self, a):
        with np.errstate(all="ignore"):
            return np.where(a > 0, np.log(np.where(a > 0, a, 1)), np.nan)

    def fn_exp(self, a): return np.exp(a)
    def fn_min(self, a, b): return np.minimum(a, b)
    def fn_max(self, a, b): return np.maximum(a, b)


class FakeGeom:
    def centroid(self, maxError=None): return FakePoint(0, 0)


class FakePoint:
    def __init__(self, lon, lat): self.lon, self.lat = lon, lat


class FakeInfo:
    """An Earth Engine result that is read with getInfo(). Each getInfo() is one network round trip; FakeEE.getinfo_calls counts them."""
    def __init__(self, v): self.v = v

    def _value(self):
        return {k: (x._value() if isinstance(x, FakeInfo) else x) for k, x in self.v.items()} if isinstance(self.v, dict) else self.v

    def getInfo(self):
        FakeEE.getinfo_calls += 1
        return self._value()


class FakeReducer:
    def __init__(self, *parts): self.parts = list(parts)
    def combine(self, other, sharedInputs=False): return FakeReducer(*self.parts, *other.parts)


class FakeImage:
    """data: band -> float array; mask: band -> bool array (True = valid)."""
    calls: List[Any] = []

    def __init__(self, data: Dict[str, Any], mask: Dict[str, Any] = None):
        self.data = {k: np.array(v, dtype=float) for k, v in data.items()}
        self.mask_ = {k: (np.ones_like(self.data[k], dtype=bool) if mask is None else np.array(mask[k], dtype=bool)) for k in self.data}

    # -- structure
    def _one(self):
        assert len(self.data) == 1, f"single-band image expected, got {list(self.data)}"
        k = next(iter(self.data))
        return k, self.data[k], self.mask_[k]

    def select(self, sel):
        names = [sel] if isinstance(sel, str) else list(sel)
        return FakeImage({n: self.data[n] for n in names}, {n: self.mask_[n] for n in names})

    def rename(self, new):
        names = [new] if isinstance(new, str) else list(new)
        assert len(names) == len(self.data)
        return FakeImage(dict(zip(names, self.data.values())), dict(zip(names, self.mask_.values())))

    def mask(self):
        k, d, m = self._one()
        return FakeImage({k: m.astype(float)})

    # -- arithmetic (single-band operands)
    def _bin(self, other, f, mask_fn=None):
        k, a, ma = self._one()
        if isinstance(other, FakeImage):
            _, b, mb = other._one()
        else:
            b, mb = float(other), np.ones_like(a, dtype=bool)
        with np.errstate(all="ignore"):
            return FakeImage({k: f(a, b)}, {k: ma & mb})

    def add(self, o): return self._bin(o, np.add)
    def subtract(self, o): return self._bin(o, np.subtract)
    def multiply(self, o): return self._bin(o, np.multiply)
    def pow(self, o): return self._bin(o, np.power)
    def min(self, o): return self._bin(o, np.minimum)
    def max(self, o): return self._bin(o, np.maximum)

    def divide(self, o):
        if isinstance(o, (int, float)):                                 # whole image by a number (reflectance scaling)
            return FakeImage({k: v / o for k, v in self.data.items()}, dict(self.mask_))
        return self._bin(o, np.divide)                                  # x/0 -> inf, 0/0 -> nan, UNMASKED: only an explicit updateMask hides them

    def clamp(self, lo, hi): return self._un(lambda a: np.clip(a, lo, hi))
    def neq(self, v): return self._bin(v, lambda a, b: (a != b).astype(float))
    def gt(self, v): return self._bin(v, lambda a, b: (a > b).astype(float))
    def gte(self, v): return self._bin(v, lambda a, b: (a >= b).astype(float))
    def And(self, o): return self._bin(o, lambda a, b: ((a != 0) & (b != 0)).astype(float))

    def _un(self, f):
        k, a, m = self._one()
        with np.errstate(all="ignore"):
            return FakeImage({k: f(a)}, {k: m})

    def sqrt(self): return self._un(np.sqrt)
    def abs(self): return self._un(np.abs)
    def log(self): return self._un(np.log)
    def exp(self): return self._un(np.exp)

    def updateMask(self, m):
        _, md, mm = m._one()
        valid = mm & (md != 0)
        return FakeImage(dict(self.data), {k: self.mask_[k] & valid for k in self.data})

    # -- output
    def getMapId(self, vis):
        _check_vis(vis)
        FakeImage.calls.append(("getMapId", self, vis))
        return {"tile_fetcher": SimpleNamespace(url_format=f"https://tiles.example/{len(FakeImage.calls)}/{{z}}/{{x}}/{{y}}")}

    def visualize(self, **vis):
        _check_vis(vis)
        return FakeVisualized(self, vis)

    def getDownloadURL(self, params):
        FakeImage.calls.append(("getDownloadURL", self, params))
        if FakeEE.download_too_large:
            raise RuntimeError("Total request size is too large")
        return "https://download.example/geotiff"

    def reduceRegion(self, reducer=None, geometry=None, scale=None, maxPixels=None, bestEffort=False, tileScale=None):
        FakeImage.calls.append(("reduceRegion", reducer, scale, bestEffort))
        out: Dict[str, Any] = {}
        for band in self.data:
            d, m = self.data[band], self.mask_[band]
            if isinstance(geometry, FakePoint):
                idx = (int(geometry.lat), int(geometry.lon))
                v = d[idx] if m[idx] else None
                vals = np.array([v]) if v is not None else np.array([])
            elif FakeEE.polygon_empty:                                  # an area smaller than a pixel: no pixel centre inside it
                vals = np.array([])
            else:
                vals = d[m]
            for part in reducer.parts:
                name, arg = part
                key = band if len(reducer.parts) == 1 else f"{band}_{name}"
                if name == "mean": out[key] = float(vals.mean()) if vals.size else None
                elif name == "stdDev": out[key] = float(vals.std()) if vals.size else None
                elif name == "minMax":
                    out[f"{band}_min"], out[f"{band}_max"] = (float(vals.min()), float(vals.max())) if vals.size else (None, None)
                elif name == "percentile":
                    for p in arg:
                        out[f"{band}_p{p}"] = float(np.percentile(vals, p)) if vals.size else None
                elif name == "first": out[key] = float(vals[0]) if vals.size else None
                elif name == "fixedHistogram":
                    lo, hi, n = arg
                    if not vals.size:
                        out[key] = None
                    else:
                        counts, edges = np.histogram(vals, bins=n, range=(lo, hi))
                        out[key] = [[float(edges[i]), float(counts[i])] for i in range(n)]
        return FakeInfo(out)


def _check_vis(vis):
    """Earth Engine refuses these (seen live: "Image.visualize: Cannot provide both a gamma function and a fixed color palette."). Our code must never send gamma at all."""
    if "palette" in vis and "gamma" in vis:
        raise RuntimeError("EEException: Image.visualize: Cannot provide both a gamma function and a fixed color palette.")
    if "gamma" in vis:
        raise AssertionError("Image Lab must apply gamma itself and never send Earth Engine a gamma (its direction is undocumented)")


class FakeVisualized:
    def __init__(self, image, vis): self.image, self.vis = image, vis

    def getThumbURL(self, params):
        FakeImage.calls.append(("getThumbURL", self.image, self.vis, params))
        if FakeEE.thumb_fails:
            raise RuntimeError("Image too large to render")
        return "https://thumb.example/preview.png"


class FakeCollection:
    def __init__(self, images): self.images, self.filters = list(images), []
    def filterBounds(self, g): self.filters.append(("bounds", g)); return self
    def filterDate(self, a, b): self.filters.append(("date", a, b)); return self
    def size(self): return FakeInfo(len(self.images))
    def map(self, fn): return FakeCollection([fn(i) for i in self.images])

    def median(self):
        bands = self.images[0].data.keys()
        data, mask = {}, {}
        for b in bands:
            stack = np.stack([np.where(i.mask_[b], i.data[b], np.nan) for i in self.images])
            with np.errstate(all="ignore"):
                import warnings
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    med = np.nanmedian(stack, axis=0)
            mask[b] = ~np.isnan(med)
            data[b] = np.where(mask[b], med, 0.0)
        return FakeImage(data, mask)


class FakeEE:
    """Stands in for the `ee` module inside services.image_lab."""
    scenes: Dict[str, FakeImage] = {}
    collection_images: List[FakeImage] = []
    download_too_large = False
    thumb_fails = False
    created: List[Any] = []
    getinfo_calls = 0
    polygon_empty = False

    class Image:
        def __new__(cls, ident):
            if ident not in FakeEE.scenes:
                raise KeyError(f"no such asset {ident}")
            FakeEE.created.append(ident)
            return FakeEE.scenes[ident]

        @staticmethod
        def constant(v): return FakeImage({"constant": np.full(SHAPE, float(v))})

        @staticmethod
        def cat(images):
            data, mask = {}, {}
            for im in images:
                for k in im.data:
                    assert k not in data, f"duplicate band name {k} in Image.cat"
                    data[k], mask[k] = im.data[k], im.mask_[k]
            return FakeImage(data, mask)

    class ImageCollection:
        def __new__(cls, ident):
            FakeEE.created.append(ident)
            return FakeCollection(FakeEE.collection_images)

    class Dictionary:
        def __new__(cls, d): return FakeInfo(dict(d))

    class Date:
        def __new__(cls, d): return d

    class Geometry:
        @staticmethod
        def Point(coords): return FakePoint(coords[0], coords[1])

    class Reducer:
        mean = staticmethod(lambda: FakeReducer(("mean", None)))
        stdDev = staticmethod(lambda: FakeReducer(("stdDev", None)))
        minMax = staticmethod(lambda: FakeReducer(("minMax", None)))
        percentile = staticmethod(lambda ps: FakeReducer(("percentile", list(ps))))
        first = staticmethod(lambda: FakeReducer(("first", None)))
        fixedHistogram = staticmethod(lambda lo, hi, n: FakeReducer(("fixedHistogram", (lo, hi, n))))

    @classmethod
    def reset(cls):
        cls.scenes, cls.collection_images, cls.created = {}, [], []
        cls.download_too_large = cls.thumb_fails = False
        cls.getinfo_calls = 0
        cls.polygon_empty = False
        FakeImage.calls = []


def make_scene(seed: int, cloudy=(), bands=None):
    """A Sentinel-2 style scene: 12 reflectance bands as DN (x10000) plus SCL. `cloudy` = pixel indices flagged as cloud (SCL 9)."""
    from app.services import image_lab_math as lm
    rng = np.random.default_rng(seed)
    data = {b: rng.uniform(300, 4000, SHAPE).round() for b in lm.BAND_IDS}
    for b, v in (bands or {}).items():
        data[b] = np.array(v, dtype=float).reshape(SHAPE)
    scl = np.full(SHAPE, 4.0)
    for i in cloudy:
        scl.flat[i] = 9.0
    data["SCL"] = scl
    return FakeImage(data)
