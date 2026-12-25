"""Mineral indicators - the decisions and the wording, with no Earth Engine in sight so every rule can be tested.

What this is: band-ratio INDICATORS of surface minerals and rock types, from Sentinel-2 (reflective: iron oxides, clays) and the ASTER Global Emissivity
Dataset (thermal: silica, carbonate, mafic-ultramafic), each flagged where it is unusually strong compared with the rest of the same area's bare ground, and
grouped into "views" (lenses) that name the deposit styles and commodities the literature associates with them. What it is not: a detector of metals or ore.
Satellites see the top of the surface; ore is not visible, only (sometimes) the rock and alteration around it. A flagged pixel means "spectrally unusual here".
The commodity lists are general geological associations; this tool has not tested them against any deposit.

Formulas and where they come from (secondary sources retrieved by search; primary papers mostly not read):
  iron_oxide  B4 / B2     red/blue, Landsat TM 3/1 heritage          - ISPRS Archives XLVIII-M-10 (2025), Sci. Rep. 13:15058 (2023), Edinburgh MSc thesis (2023)
  clay        B11 / B12   SWIR1/SWIR2, hydroxyl-bearing minerals      - same sources; ISPRS Annals X-5/W4 (2025) following van der Meer et al. 2014 (RSE 148)
  ferrous     B8A / B11   EXPERIMENTAL: sources disagree (B8A/B11 vs B8A/B12), never used in a view
  quartz      E11^2 / (E10 x E12)   Ninomiya & Fu 2002 Quartz Index, ASTER TIR emissivity bands 10-12 (quartz is higher in band 11 than in 10 and 12)
  carbonate   E13 / E14               Ninomiya & Fu 2002 Carbonate Index (calcite and dolomite absorb in band 14)
  mafic       E12 x E14^3 / E13^4     Ninomiya et al. 2005 Mafic Index with carbonate separation n = 3: MI(n) = B12 x B14^n / B13^(n+1); MI rises as silica falls
  (E10..E14 = ASTER emissivity bands 10-14 from NASA/ASTER_GED/AG100_003: the 2000-2008 mean of clear-sky observations at 100 m. It is a fixed climatology, so it does not
   depend on the date window; Sentinel-2 layers do. The thermal ratios are scale-free: numerator and denominator exponents sum to the same number.)
Sources also report site-specific absolute cut-offs (for example one study's >2.2 for B11/B12 at one porphyry district). They do not transfer between places, so this tool
flags pixels relative to each area's own distribution: more than ANOMALY_SIGMA standard deviations above the mean of the valid pixels in the AOI.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# ESTIMATE constants - nothing here was calibrated against known deposits; change them only with evidence.
ANOMALY_SIGMA = 2.0          # a pixel is flagged when its ratio is more than this many AOI standard deviations above the AOI mean
NDVI_MASK_MAX = 0.3          # pixels greener than this are dropped (vegetation hides the rock; the ratios mean nothing there)
MIN_VALID_FRACTION = 0.10    # below this share of the AOI, say plainly that the numbers rest on little ground
MIN_VALID_PIXELS = 100       # below this many pixels the statistics are unstable
SCALE_M = 20                 # analysis grid: the coarsest Sentinel-2 input is 20 m (the thermal layers are 100 m and are resampled onto it)
# ESA WorldCover classes that are not ground to look at: built-up, snow/ice, permanent water, herbaceous wetland, mangroves
EXCLUDED_WORLDCOVER = (50, 70, 80, 90, 95)

S2, GED = "sentinel2", "aster_ged"
SOURCES = {
    S2: {"label": "Sentinel-2 SR Harmonized", "resolution_m": 20, "temporal": "the chosen date window (cloud-masked median)"},
    GED: {"label": "ASTER Global Emissivity Dataset v3 (NASA/ASTER_GED/AG100_003)", "resolution_m": 100, "temporal": "fixed 2000-2008 clear-sky mean (does not depend on the date window)"},
}
GED_BAND = {n: f"emissivity_band{n}" for n in (10, 11, 12, 13, 14)}

INDICATORS: Dict[str, Dict[str, Any]] = {
    "iron_oxide": {
        "label": "Iron oxide ratio", "formula": "B4 / B2", "source": S2, "num": {"B4": 1}, "den": {"B2": 1}, "group": "Iron oxides", "role": "primary",
        "interpretation": "Higher = redder surface relative to blue: more iron oxide (hematite, goethite) or iron-stained soil and rock. Iron oxide is also common in ordinary red soils and laterite.",
    },
    "clay": {
        "label": "Clay / hydroxyl ratio", "formula": "B11 / B12", "source": S2, "num": {"B11": 1}, "den": {"B12": 1}, "group": "Clays and hydroxyl minerals", "role": "primary",
        "interpretation": "Higher = stronger absorption near 2.2 micrometres: more clay or other hydroxyl-bearing minerals (clays, micas, alunite). Also high on some dry soils and spectrally similar surfaces.",
    },
    "ferrous": {
        "label": "Ferrous iron ratio (experimental)", "formula": "B8A / B11", "source": S2, "num": {"B8A": 1}, "den": {"B11": 1}, "group": "Iron oxides", "role": "experimental",
        "interpretation": "Experimental: sources disagree on this ratio, so it is shown for comparison only and is not part of any view.",
    },
    "quartz": {
        "label": "Silica (quartz) index", "formula": "E11\u00b2 / (E10 \u00d7 E12)", "source": GED, "num": {GED_BAND[11]: 2}, "den": {GED_BAND[10]: 1, GED_BAND[12]: 1}, "group": "Silica", "role": "primary",
        "interpretation": "Higher = more quartz-like thermal emissivity (quartzite, quartz veins, silicified rock). Also high on quartz sand, dunes and granite, so it flags silica, not ore.",
    },
    "carbonate": {
        "label": "Carbonate index", "formula": "E13 / E14", "source": GED, "num": {GED_BAND[13]: 1}, "den": {GED_BAND[14]: 1}, "group": "Carbonates", "role": "primary",
        "interpretation": "Higher = stronger calcite or dolomite signature (limestone, dolomite, marble, carbonate crusts such as caliche).",
    },
    "mafic": {
        "label": "Mafic\u2013ultramafic index (carbonate-corrected)", "formula": "E12 \u00d7 E14\u00b3 / E13\u2074", "source": GED, "num": {GED_BAND[12]: 1, GED_BAND[14]: 3}, "den": {GED_BAND[13]: 4}, "group": "Mafic and ultramafic rock", "role": "primary",
        "interpretation": "Higher = lower silica content, i.e. more mafic or ultramafic rock (basalt, gabbro, peridotite, serpentinite). It falls as silica rises; the carbonate correction reduces, but does not remove, the effect of carbonates.",
    },
}
PRIMARY = tuple(k for k, d in INDICATORS.items() if d["role"] == "primary")

NOT_COVERED = ("Not covered by any layer here: lithium, rare earths, uranium, coal, diamonds and most other commodities have no reliable proxy in multispectral or thermal imagery; "
               "they need geophysics, geochemistry, radiometrics or hyperspectral data.")

LENSES: Dict[str, Dict[str, Any]] = {
    "alteration_system": {
        "label": "Alteration system (iron oxide + clay)", "requires": ("iron_oxide", "clay"),
        "commodities": "Copper, gold, silver, molybdenum, lead-zinc: porphyry, epithermal and volcanic-hosted systems",
        "basis": "Iron-oxide and clay/hydroxyl alteration together are the classic surface expression of hydrothermal alteration around these deposit types (Sentinel-2 case studies: ISPRS Annals X-5/W4 2025, Sci. Rep. 13:15058).",
        "false_alarms": "Red soil and laterite, bright dry soil, mine tailings and quarries.",
    },
    "iron_rich": {
        "label": "Iron-rich surface", "requires": ("iron_oxide",),
        "commodities": "Iron ore; gossans over sulphide deposits (copper, lead, zinc, gold); laterite (bauxite, nickel laterite)",
        "basis": "Iron oxides form caps over many deposits and make up iron ore and laterite (general geology). A single iron ratio cannot tell ore-related iron from ordinary iron-stained ground.",
        "false_alarms": "Ordinary red soils, iron-stained sandstone, brick and roof material.",
    },
    "silica_rich": {
        "label": "Silica-rich rock", "requires": ("quartz",),
        "commodities": "Quartz veins and silicified rock (gold, tungsten and tin in veins); also quartzite and sand",
        "basis": "Ninomiya & Fu's Quartz Index highlights quartz-rich surfaces in thermal emissivity; silicification accompanies several gold systems (general geology).",
        "false_alarms": "Quartz sand and dunes, quartzite and granite that carry no mineralisation.",
    },
    "mafic_ultramafic": {
        "label": "Mafic\u2013ultramafic rock", "requires": ("mafic",),
        "commodities": "Chromite, nickel, platinum-group metals (hosted in mafic and ultramafic rock); source rock for nickel laterite",
        "basis": "Ninomiya's Mafic Index maps mafic and ultramafic rock from thermal emissivity (applied to ultramafic belts on the Tibetan Plateau, Geosciences 6:39). These rocks host chromite, nickel and PGE (general geology).",
        "false_alarms": "Carbonate-bearing surfaces (only partly corrected), basalt flows without mineralisation.",
    },
    "carbonate_rock": {
        "label": "Carbonate rock", "requires": ("carbonate",),
        "commodities": "Limestone and dolomite (cement, lime); host rock for carbonate-hosted lead-zinc",
        "basis": "Ninomiya & Fu's Carbonate Index responds to calcite and dolomite absorption in ASTER band 14.",
        "false_alarms": "Caliche and carbonate-rich soil crusts.",
    },
}

STAT_KEYS = ("mean", "std", "p10", "p50", "p90")

BASE_CAVEATS = [
    "INDICATORS ONLY: each layer flags surface that is spectrally unusual compared with the rest of this area. None of them detects metals or ore; satellites see only the top of the surface.",
    "The commodity lists are general geological associations for each type of rock or alteration. They have not been tested by Vayu against any deposit, and one rock type hosts many commodities (and many barren areas).",
    "Iron oxide is everywhere in weathered rock and soil (red soils, laterite). A high iron-oxide ratio alone says little; it matters as an anomaly, alongside clay, rock type and structure.",
    "Soil, vegetation, laterite or sediment cover hides what is below. No flag does not mean nothing is there; a flag does not mean something is.",
    "Thermal layers (silica, carbonate, mafic) come from a fixed 2000-2008 average at 100 m, so they cannot show recent changes and are blocky next to the 20 m Sentinel-2 layers. They respond to surface cover, weathering and dust as well as rock.",
    "Anomalies are relative to this AOI only: they are z-scores against its own bare-ground pixels, so drawing a bigger or different area changes which pixels are flagged. The 2-sigma threshold is an ESTIMATE, not calibrated on known deposits.",
    NOT_COVERED,
    "Nothing here is checked against deposits. Confirming anything needs geology maps, structure and ground sampling.",
]


def _num(x: Any, nd: int = 4) -> Optional[float]:
    if x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, nd) if v == v and v not in (float("inf"), float("-inf")) else None


def _r(km2: Any) -> Optional[float]:
    v = _num(km2, 3)
    return v


def _share(part: Optional[float], whole: Optional[float]) -> Optional[float]:
    if part is None or whole is None or whole <= 0:
        return None
    return round(min(part / whole, 1.0), 4)


def build_result(stats: Dict[str, Any], *, scale_m: int = SCALE_M, aoi_area_km2: Optional[float] = None, scene_count: Optional[int] = None) -> Dict[str, Any]:
    """Turn the numbers collected from Earth Engine into the tool's result.

    stats = {"ground_area_km2": float,                                         # bare ground left after the masks
             "indicators": {id: {mean, std, p10, p50, p90, valid_area_km2}},   # valid_area_km2 of that layer (it can be smaller than the ground: a data gap)
             "anomaly_area_km2": {id: float|None},                             # area more than ANOMALY_SIGMA above that layer's own AOI mean
             "lenses": {id: {valid_area_km2: float|None, flag_area_km2: float|None}}}
    Areas come from Earth Engine's pixelArea. A missing number stays None; it is never turned into 0, because 0 would read as "measured, and none".
    """
    ground = float(stats.get("ground_area_km2") or 0.0)
    n_ground = int(round(ground * 1e6 / (scale_m ** 2)))
    if ground <= 0 or n_ground <= 0:
        raise ValueError(
            "No usable bare-ground pixels were found in this AOI for the window: everything was cloud, vegetation (NDVI above "
            f"{NDVI_MASK_MAX}), water, built-up land or snow. Try a drier-season date range, a wider window, or an area with exposed ground."
        )
    ground_fraction = _share(ground, aoi_area_km2)
    flagged = stats.get("anomaly_area_km2") or {}
    caveats: List[str] = list(BASE_CAVEATS)
    early: List[str] = []

    indicators: Dict[str, Any] = {}
    for key, d in INDICATORS.items():
        s = (stats.get("indicators") or {}).get(key) or {}
        src = SOURCES[d["source"]]
        row = {"label": d["label"], "formula": d["formula"], "role": d["role"], "group": d["group"], "interpretation": d["interpretation"],
               "source": src["label"], "resolution_m": src["resolution_m"], "temporal_basis": src["temporal"]}
        for k in STAT_KEYS:
            row[k] = _num(s.get(k))
        vk = _num(s.get("valid_area_km2"))
        row["valid_area_km2"] = _r(vk) if (vk is not None and vk > 0) else None
        row["valid_fraction_of_aoi"] = _share(vk, aoi_area_km2) if row["valid_area_km2"] is not None else None
        std = row["std"]
        varies = std is not None and std > 0 and row["valid_area_km2"] is not None
        ap = flagged.get(key)
        row["anomaly_defined"] = bool(varies)
        row["anomalous_area_km2"] = _r(ap) if (ap is not None and varies) else None
        row["anomalous_share_of_valid"] = _share(row["anomalous_area_km2"], row["valid_area_km2"])
        indicators[key] = row
        if row["valid_area_km2"] is None:
            early.append(f"{d['label']}: no usable data in this AOI (for the thermal layers this can be a gap in the ASTER archive), so it and any view that needs it are not computed.")
        elif not varies:
            early.append(f"{d['label']} shows no variation across its valid pixels, so no anomaly is defined for it and any view that needs it is not reported.")

    lenses: Dict[str, Any] = {}
    for lid, lens in LENSES.items():
        s = (stats.get("lenses") or {}).get(lid) or {}
        need = lens["requires"]
        defined = all(indicators[k]["anomaly_defined"] for k in need)
        fa = _num(s.get("flag_area_km2")) if defined else None
        va = _num(s.get("valid_area_km2")) if defined else None
        lenses[lid] = {
            "label": lens["label"], "requires": list(need), "requires_labels": [INDICATORS[k]["label"] for k in need], "commodities": lens["commodities"], "basis": lens["basis"], "false_alarms": lens["false_alarms"],
            "defined": bool(defined and fa is not None and va is not None and va > 0), "area_km2": _r(fa) if (defined and va and va > 0) else None,
            "valid_area_km2": _r(va) if (defined and va and va > 0) else None,
            "share_of_valid": _share(fa, va) if (defined and va and va > 0) else None,
            "definition": ("both " if len(need) > 1 else "") + " and ".join(INDICATORS[k]["label"].replace(" (experimental)", "") for k in need) +
                          f" more than {ANOMALY_SIGMA:g} standard deviations above this AOI's own mean (bare-ground pixels only)",
        }

    for msg in reversed(early):
        caveats.insert(0, msg)
    if ground_fraction is not None and ground_fraction < MIN_VALID_FRACTION:
        caveats.insert(0, f"Only {ground_fraction * 100:.1f}% of this AOI is bare enough to analyse (the rest is vegetation, water, built-up, snow or cloud), so these numbers describe a small part of it.")
    if n_ground < MIN_VALID_PIXELS:
        caveats.insert(0, f"Only about {n_ground} bare-ground pixels were analysed, too few for stable statistics.")
    if scene_count is not None and scene_count < 3:
        caveats.append(f"Only {scene_count} cloud-free Sentinel-2 scene(s) fed the composite, so one date's soil moisture or haze can colour the reflective layers.")

    done = [(lid, l) for lid, l in lenses.items() if l["defined"]]
    flagged_views = [(lid, l) for lid, l in done if l["area_km2"] and l["area_km2"] > 0]
    if not done:
        headline = "No view could be computed for this area (see the notes)."
    elif not flagged_views:
        headline = f"None of the {len(done)} views that could be computed flagged any ground relative to the rest of this area's bare ground. Indicators only; no metal or ore is detected."
    else:
        top = max(flagged_views, key=lambda x: x[1]["share_of_valid"] or 0)[1]
        headline = (f"{len(flagged_views)} of {len(done)} views flagged ground relative to the rest of this area; the largest share is {top['label']} "
                    f"({top['area_km2']:,.2f} km2, {top['share_of_valid'] * 100:.1f}% of its valid ground). Indicators only: this is not evidence of any metal.")
    return {
        "indicative_only": True, "headline": headline, "indicators": indicators, "lenses": lenses,
        "anomaly_sigma": ANOMALY_SIGMA, "anomaly_sigma_note": "ESTIMATE, not calibrated on known deposits",
        "ground_pixels_equivalent": n_ground, "ground_area_km2": _r(ground), "ground_fraction_of_aoi": ground_fraction,
        "scale_m": scale_m, "scene_count": scene_count, "not_covered": NOT_COVERED, "caveats": caveats,
    }
