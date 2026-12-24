"""Mineral alteration indicators - the decisions and the wording, with no Earth Engine in sight so every rule can be tested.

What this is: band-ratio INDICATORS of hydrothermal-alteration-type surface minerals (iron oxides, clays) from Sentinel-2, flagged where they are unusually
strong compared with the rest of the same area's bare ground. What it is not: a detector of metals or ore. Satellites see the top of the surface; ore is
not visible, only (sometimes) the altered rock around it. A flagged pixel means "spectrally unusual here", never "mineral found".

Formulas (verified against secondary sources retrieved by search - ISPRS Archives XLVIII-M-10 (2025), ISPRS Annals X-5/W4 (2025), Sci. Rep. 13:15058 (2023),
and a University of Edinburgh MSc thesis on Sentinel-2 mine-site mapping; the primary papers were not read):
  iron oxide  = B4 / B2    (red / blue; Landsat TM 3/1 heritage)
  clay        = B11 / B12  (SWIR1 / SWIR2; hydroxyl-bearing minerals; Landsat TM 5/7 heritage)
  ferrous     = B8A / B11  EXPERIMENTAL: the sources disagree on the ferrous ratio (B8A/B11 in one, B8A/B12 in another), so it is reported but never used in the combined flag.
Sources also report site-specific absolute cut-offs (for example one study's >2.2 for B11/B12 at one porphyry district). Those do not transfer between places, so
this tool uses each area's own distribution instead: a pixel is "anomalous" when it is more than ANOMALY_SIGMA standard deviations above the mean of the valid pixels in the AOI.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# ESTIMATE constants - nothing here was calibrated against known deposits; change them only with evidence.
ANOMALY_SIGMA = 2.0          # a pixel is flagged when its ratio is more than this many AOI standard deviations above the AOI mean
NDVI_MASK_MAX = 0.3          # pixels greener than this are dropped (vegetation hides the rock; the ratios mean nothing there)
MIN_VALID_FRACTION = 0.10    # below this share of the AOI, say plainly that the numbers rest on little ground
MIN_VALID_PIXELS = 100       # below this many pixels the statistics are unstable
SCALE_M = 20                 # B11, B12 and B8A are 20 m, the coarsest inputs
# ESA WorldCover classes that are not ground to look at: built-up, snow/ice, permanent water, herbaceous wetland, mangroves
EXCLUDED_WORLDCOVER = (50, 70, 80, 90, 95)

INDICATORS: Dict[str, Dict[str, Any]] = {
    "iron_oxide": {
        "label": "Iron oxide ratio", "formula": "B4 / B2", "bands": ("B4", "B2"), "role": "primary",
        "interpretation": "Higher = redder surface relative to blue: more iron oxide (hematite, goethite) or iron-stained soil and rock. Iron oxide is also common in ordinary red soils and laterite.",
    },
    "clay": {
        "label": "Clay / hydroxyl ratio", "formula": "B11 / B12", "bands": ("B11", "B12"), "role": "primary",
        "interpretation": "Higher = stronger absorption near 2.2 micrometres: more clay or other hydroxyl-bearing minerals (clays, micas, alunite). Also high on some dry soils and spectrally similar surfaces.",
    },
    "ferrous": {
        "label": "Ferrous iron ratio (experimental)", "formula": "B8A / B11", "bands": ("B8A", "B11"), "role": "experimental",
        "interpretation": "Experimental: sources disagree on this ratio, so it is shown for comparison only and is not part of the combined flag.",
    },
}
PRIMARY = tuple(k for k, d in INDICATORS.items() if d["role"] == "primary")
STAT_KEYS = ("mean", "std", "p10", "p50", "p90")

BASE_CAVEATS = [
    "INDICATOR ONLY: this flags surface that is spectrally unusual compared with the rest of this area. It does not detect metals or ore; satellites see only the top of the surface.",
    "Iron oxide is everywhere in weathered rock and soil (red soils, laterite). A high iron-oxide ratio alone says little; it matters only as an anomaly, alongside clay, structure and the right rock.",
    "Soil, vegetation, laterite or sediment cover hides what is below. No flag does not mean nothing is there; a flag does not mean something is.",
    "Known false alarms: bright dry soils, salt and carbonate crusts, mine tailings and quarries, and some roofs and roads (built-up land is masked, but small structures remain).",
    "Anomalies are relative to this AOI only: they are z-scores against its own bare-ground pixels, so drawing a bigger or different area changes which pixels are flagged. The 2-sigma threshold is an ESTIMATE, not calibrated on known deposits.",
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


def _r(km2: Optional[float]) -> Optional[float]:
    return None if km2 is None else round(float(km2), 3)


def build_result(stats: Dict[str, Any], *, scale_m: int = SCALE_M, aoi_area_km2: Optional[float] = None, scene_count: Optional[int] = None) -> Dict[str, Any]:
    """Turn the numbers collected from Earth Engine into the tool's result.

    stats = {"valid_area_km2": float, "indicators": {id: {mean, std, p10, p50, p90}}, "anomaly_area_km2": {id|"co_anomaly": float|None}}
    Areas come from Earth Engine's pixelArea (so they stay right even if a large AOI is summarised at a coarser scale than scale_m).
    A missing number stays None. It is never turned into 0, because 0 would read as "measured, and none".
    """
    valid_km2 = float(stats.get("valid_area_km2") or 0.0)
    n_valid = int(round(valid_km2 * 1e6 / (scale_m ** 2)))        # equivalent 20 m pixels, used only for the "too few" check and for shares
    if valid_km2 <= 0 or n_valid <= 0:
        raise ValueError(
            "No usable bare-ground pixels were found in this AOI for the window: everything was cloud, vegetation (NDVI above "
            f"{NDVI_MASK_MAX}), water, built-up land or snow. Try a drier-season date range, a wider window, or an area with exposed ground."
        )
    valid_area = _r(valid_km2)
    valid_fraction = None
    if aoi_area_km2 and aoi_area_km2 > 0:
        valid_fraction = round(min(valid_km2 / aoi_area_km2, 1.0), 4)
    flagged = stats.get("anomaly_area_km2") or {}

    indicators: Dict[str, Any] = {}
    for key, d in INDICATORS.items():
        s = (stats.get("indicators") or {}).get(key) or {}
        row = {"label": d["label"], "formula": d["formula"], "role": d["role"], "interpretation": d["interpretation"]}
        for k in STAT_KEYS:
            row[k] = _num(s.get(k))
        std = row["std"]
        ap = flagged.get(key)
        varies = std is not None and std > 0
        row["anomalous_area_km2"] = _r(ap) if (ap is not None and varies) else None
        row["anomalous_share_of_valid"] = round(min(row["anomalous_area_km2"] / valid_km2, 1.0), 4) if row["anomalous_area_km2"] is not None else None
        row["anomaly_defined"] = bool(varies)
        indicators[key] = row

    both_defined = all(indicators[k]["anomaly_defined"] for k in PRIMARY)
    co_km2 = flagged.get("co_anomaly")
    co_km2 = float(co_km2) if (co_km2 is not None and both_defined) else None
    co = {
        "area_km2": _r(co_km2),
        "share_of_valid": round(min(co_km2 / valid_km2, 1.0), 4) if co_km2 is not None else None,
        "definition": f"iron oxide and clay ratios both more than {ANOMALY_SIGMA:g} standard deviations above this AOI's mean (bare-ground pixels only)",
    }

    caveats: List[str] = list(BASE_CAVEATS)
    if valid_fraction is not None and valid_fraction < MIN_VALID_FRACTION:
        caveats.insert(0, f"Only {valid_fraction * 100:.1f}% of this AOI is bare enough to analyse (the rest is vegetation, water, built-up, snow or cloud), so these numbers describe a small part of it.")
    if n_valid < MIN_VALID_PIXELS:
        caveats.insert(0, f"Only {n_valid} valid pixels were analysed, too few for stable statistics.")
    for k in PRIMARY:
        if not indicators[k]["anomaly_defined"]:
            caveats.insert(0, f"{INDICATORS[k]['label']} shows no variation (or could not be summarised) across the valid pixels, so no anomaly is defined for it and the combined flag is not reported.")
    if scene_count is not None and scene_count < 3:
        caveats.append(f"Only {scene_count} cloud-free scene(s) fed the composite, so one date's soil moisture or haze can colour the ratios.")

    if co_km2 is None:
        headline = "The combined iron-oxide and clay flag could not be computed for this area (see the notes)."
    elif co_km2 == 0:
        headline = "No pixels were flagged in both iron oxide and clay relative to the rest of this area's bare ground."
    else:
        headline = (f"{co['area_km2']:,.2f} km2 ({co['share_of_valid'] * 100:.1f}% of the bare ground analysed) is unusually strong in both iron oxide and clay "
                    "relative to the rest of this area. This is an indicator only, not evidence of any metal.")
    return {
        "indicative_only": True, "headline": headline, "indicators": indicators, "co_anomaly": co,
        "anomaly_sigma": ANOMALY_SIGMA, "anomaly_sigma_note": "ESTIMATE, not calibrated on known deposits",
        "valid_pixels_equivalent": n_valid, "valid_area_km2": valid_area, "valid_fraction_of_aoi": valid_fraction,
        "scale_m": scale_m, "scene_count": scene_count, "caveats": caveats,
    }
