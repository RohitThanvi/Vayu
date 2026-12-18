"""spectra_tools.py - the Spectra-tab tools that fit a chat question (a place, and a period or none), as agent tools.

Each tool wraps a function in services/gee_remote_sensing.py. What each result may say is decided here, from the fields that function really returns (read in the code, not guessed).
Several of those functions turn a missing statistic into 0 (`x or 0`); wherever that could make "no data" look like a measurement, the interpreter checks the data-coverage fields first
(valid_pixel_fraction, scene_count, valid pixel counts) and answers "insufficient" instead. An answer is never "fine", "safe" or "none" because nothing was seen.

Not included, and why: supervised classification and accuracy assessment (they need the person's own sample points), soil moisture (data coarser than a city), spectral composites (pictures:
that is the Image Lab), time-lapse (frames and video), burn severity and flood mapping (both need a before and an after period, which a plain question does not give; the fire and flood tools answer
"was there one"), GEDI forest structure and the vegetation drought index (added once their outputs have been checked the same way). `typical_seconds` values are ESTIMATES (nothing timed live).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from . import registry as R
from .registry import INSUFFICIENT, NOT_APPLICABLE, OK, Tool, _n, _num, verdict

MIN_CLEAR_VIEW = 0.6                       # ESTIMATE: below this share of clear-view pixels the result carries a coverage warning
GENTLE_SLOPE_DEG = 2.0                     # ESTIMATE: below this the dominant aspect is not meaningful
MIN_USABLE_PERIODS = 3                     # ESTIMATE: fewer usable periods than this is not a series
LAND_COVER_TOP = 3


def _insufficient(what: str, why: str = "No clear satellite view of this area in the period") -> Dict[str, Any]:
    return verdict(INSUFFICIENT, f"{why}, so {what} can be neither measured nor ruled out.", [])


def _clear(m: Dict[str, Any]) -> Optional[float]:
    v = _num(m.get("valid_pixel_fraction"))
    return v if v and v > 0 else None


def _coverage_caveat(vf: float) -> List[str]:
    return [f"Only {vf * 100:.0f} % of the area had a clear satellite view in the period; the rest is not counted either way."] if vf < MIN_CLEAR_VIEW else []


# ------------------------------------------------------------------------------------------------ interpreters
def interpret_snow(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    vf, scenes = _clear(m), _num(m.get("scene_count"))
    pct, km2, thr = _num(m.get("snow_cover_pct")), _num(m.get("snow_covered_km2")), _num(m.get("threshold_used"))
    if vf is None or not scenes or pct is None or km2 is None:
        return _insufficient("snow cover")
    cav = [f"Snow is where the snow index (NDSI) is above {thr:g} in a cloud-masked median of {int(scenes)} scene(s), so it describes the period as a whole, not one day." if thr is not None else
           f"A cloud-masked median of {int(scenes)} scene(s): it describes the period as a whole, not one day.",
           "Cloud and snow can look alike: thin cloud may be counted as snow, and snow under cloud is missed."] + _coverage_caveat(vf)
    head = f"Snow covered {pct:.1f} % of the area ({km2:.2f} km2)." if pct > 0 else "No snow was detected in the parts of the area that had a clear view."
    return verdict(OK, head, [_n("Snow-covered area", km2, "km2"), _n("Share of the area", pct, "%", 1), _n("Area with a clear view", vf * 100, "%", 0)], cav)


def interpret_sar(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    vv, vh = _num((m.get("vv_db") or {}).get("mean")), _num((m.get("vh_db") or {}).get("mean"))
    rvi, vf, scenes = _num(m.get("radar_vegetation_index")), _clear(m), _num(m.get("scene_count"))
    if vv is None or vh is None or rvi is None or vf is None or not scenes or (vv == 0 and vh == 0 and rvi == 0):
        return _insufficient("radar backscatter", "No usable radar reading for this area in the period")
    cav = [f"Median of {int(scenes)} Sentinel-1 scene(s). Radar sees through cloud and at night.",
           "Backscatter depends on surface roughness and moisture as well as on what is growing or built there, so the numbers alone do not say what is on the ground.",
           "The radar vegetation index is a rough proxy for vegetation structure, not a measure of biomass."] + _coverage_caveat(vf)
    return verdict(OK, f"Radar backscatter over the area averaged {vv:.1f} dB (VV) and {vh:.1f} dB (VH); the radar vegetation index is {rvi:.2f}.",
                   [_n("VV backscatter", vv, "dB", 1), _n("VH backscatter", vh, "dB", 1), _n("Radar vegetation index", rvi, "", 2)], cav)


def interpret_air(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    spec = [("no2", "NO2", 8), ("so2", "SO2", 8), ("co", "CO", 5), ("aerosol_index", "Aerosol index", 3)]
    found = [(label, g, d) for key, label, d in spec for g in [m.get(key)] if isinstance(g, dict) and _num(g.get("mean")) is not None]
    if not found:
        return _insufficient("the air-column amounts", "No usable satellite air measurement for this area in the period")
    nums = [_n(f"{label} (period mean)", g["mean"], str(g.get("unit") or ""), d) for label, g, d in found]
    text = "; ".join(f"{label} {float(g['mean']):.3g}" for label, g, d in found)
    cav = ["These are totals through a column of air seen from space (the troposphere for NO2), not the air at street level, and not comparable with a ground monitor's air-quality index.",
           "One average for the whole period over the whole area: it says nothing about hotspots or about change over time.",
           "Satellite air products depend on clear conditions; days without a good retrieval are missing from the average."]
    return verdict(OK, f"Satellite measurements of the air above the area (period average): {text}. Column totals, not what you breathe at street level.", nums, cav)


def interpret_terrain(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    e, sl, asp = m.get("elevation_m") or {}, m.get("slope_degrees") or {}, (m.get("dominant_aspect") or {})
    mean, lo, hi, smean, smax = (_num(e.get("mean")), _num(e.get("min")), _num(e.get("max")), _num(sl.get("mean")), _num(sl.get("max")))
    if None in (mean, lo, hi, smean) or (mean == lo == hi == 0 and smean == 0):
        return _insufficient("the terrain", "The elevation data for this area could not be read")
    compass = asp.get("compass") if isinstance(asp.get("compass"), str) else None
    cav = ["A surface model: it includes buildings and tree canopy, not only bare ground. Cells are 30 m, so small features are smoothed away.",
           str(m.get("vertical_datum") or "Heights are above the EGM2008 geoid, not above mean sea level.")]
    face = f", facing mostly {compass}" if compass and smean >= GENTLE_SLOPE_DEG else ""
    if smean < GENTLE_SLOPE_DEG:
        cav.append(f"The ground is nearly flat (average slope under {GENTLE_SLOPE_DEG:g} degrees), so no slope direction is given.")
    return verdict(OK, f"Elevation averages {mean:.0f} m (from {lo:.0f} to {hi:.0f} m); the average slope is {smean:.1f} degrees{face}.",
                   [_n("Average elevation", mean, "m", 0), _n("Lowest point", lo, "m", 0), _n("Highest point", hi, "m", 0), _n("Average slope", smean, "degrees", 1), _n("Steepest slope", smax, "degrees", 1)], cav)


def _land_cover(m: Dict[str, Any], intro: str, caveats: List[str]) -> Dict[str, Any]:
    classes = [c for c in (m.get("classes") or []) if isinstance(c, dict) and _num(c.get("pct_of_aoi")) is not None and isinstance(c.get("label"), str)]
    if not classes:
        return _insufficient("the land cover", "No land-cover classification could be read for this area")
    classes.sort(key=lambda c: -float(c["pct_of_aoi"]))
    top = ", ".join(f"{c['label']} ({float(c['pct_of_aoi']):.1f} %)" for c in classes[:LAND_COVER_TOP])
    total, area = _num(m.get("total_classified_km2")), _num(m.get("aoi_area_km2"))
    cav = list(caveats)
    if total is not None and area and total / area < 0.9:
        cav.insert(0, f"Only {total / area * 100:.0f} % of the area could be classified; the shares are of the classified part.")
    nums = [_n(c["label"], c["pct_of_aoi"], "%", 1) for c in classes[:8]]
    return verdict(OK, f"{intro} {top}.", nums, cav)


def interpret_lulc(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    return _land_cover(m, "ESA WorldCover 2021 shows mostly:", ["A single 2021 map at 10 m, not today's land cover and not a change over time.",
                                                                  "WorldCover's own validation reports 76.7 % overall accuracy worldwide, so individual classes can be wrong locally (built-up and bare ground, crops and grass are often confused)."])


def interpret_dynamic_world(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    n = _num(m.get("scenes_used"))
    return _land_cover(m, f"In the period, the most common land cover (per pixel, across {int(n)} scene(s)) was:" if n else "In the period, the most common land cover was:",
                       ["A machine-learning classification of each satellite scene, not a survey: labels can be wrong, especially for crops, grass and bare ground.",
                        "Each pixel takes its most frequent label across the scenes of the period, so seasonal crops can switch label depending on the dates chosen."])


def interpret_water_dynamics(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    perm, seas, mx = _num(m.get("permanent_water_km2")), _num(m.get("seasonal_water_km2")), _num(m.get("max_ever_water_km2"))
    if perm is None or seas is None or mx is None:
        return _insufficient("the water history", "The water-history statistics for this area could not be read")
    occ = _num((m.get("occurrence_pct") or {}).get("mean"))
    cav = ["A fixed historical record (JRC Global Surface Water, 1984-2021, 30 m), not imagery of today: new reservoirs and recent drying are not in it.",
           f"Permanent water here means present in at least 90 % of valid observations, the tool's own choice. Small ponds and tanks under 30 m can be missed."]
    head = (f"The JRC water record (1984-2021) shows {perm:.2f} km2 of permanent water and {seas:.2f} km2 that is wet only part of the time; at most {mx:.2f} km2 has ever held water."
            if mx > 0 else "The JRC water record (1984-2021) shows no surface water here. That says only what a 30 m record can see; small ponds and tanks would be missed.")
    return verdict(OK, head, [_n("Permanent water", perm, "km2"), _n("Seasonal water", seas, "km2"), _n("Largest extent ever seen", mx, "km2"), _n("Average share of time wet", occ, "%", 1)], cav)


def interpret_water_quality(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    n = m.get("valid_water_pixels")
    cav = [c for c in (m.get("caveats") or []) if isinstance(c, str)] or ["INDICATIVE ONLY: relative indices, not measurements of turbidity or chlorophyll."]
    if not isinstance(n, int) or isinstance(n, bool):
        return _insufficient("water quality", "The water statistics for this area could not be read")
    if n <= 0:
        return verdict(NOT_APPLICABLE, "No permanent water (in the JRC record to 2021) with a clear view lies inside this area, so there is no water to assess.", [_n("Water pixels with a clear view", 0, "", 0)], cav)
    idx = m.get("indices") if isinstance(m.get("indices"), dict) else {}
    parts, nums = [], []
    for key, d in idx.items():
        if not isinstance(d, dict) or _num(d.get("mean")) is None:
            continue
        short = str(d.get("label") or key).split(" - ")[0].split(" — ")[0]
        parts.append(f"{short} {float(d['mean']):.3f}")
        nums += [_n(f"{short}, average", d["mean"], "", 3), _n(f"{short}, middle value", d.get("p50"), "", 3), _n(f"{short}, 10th to 90th percentile low", d.get("p10"), "", 3), _n(f"{short}, 10th to 90th percentile high", d.get("p90"), "", 3)]
    if not parts:
        return _insufficient("water quality", "The water-colour statistics could not be read")
    area = _num(m.get("valid_water_area_km2"))
    nums.append(_n("Water area analysed", area, "km2"))
    return verdict(OK, f"Indicative water-colour indices over {area:.2f} km2 of permanent water: {'; '.join(parts)}. They are relative indices, not measured turbidity or chlorophyll." if area is not None else
                   f"Indicative water-colour indices over the permanent water: {'; '.join(parts)}. They are relative indices, not measured turbidity or chlorophyll.", nums, cav)


def interpret_ocean(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    chl, sst, tc, cov = m.get("chlorophyll") or {}, m.get("sst") or {}, m.get("thermal_contrast") or {}, m.get("coverage") or {}
    c, t = _num(chl.get("median")), _num(sst.get("median"))
    cav = [x for x in (m.get("caveats") or []) if isinstance(x, str)]
    if isinstance(m.get("official_advisory"), str):
        cav.append(str(m["official_advisory"]))
    cav.append("Indicative only. This is not a fish locator and not a catch forecast.")
    notes = [x for x in (cov.get("notes") or []) if isinstance(x, str)]
    if c is None and t is None:
        return verdict(INSUFFICIENT, "The ocean-colour product had too few clear pixels over this area in the period to give a chlorophyll or temperature summary.", [], cav + notes)
    bits = []
    if c is not None:
        bits.append(f"chlorophyll {c:.2f} mg/m3")
    if t is not None:
        bits.append(f"sea surface temperature {t:.1f} C")
    nums = [_n("Chlorophyll (median)", c, "mg/m3"), _n("Sea surface temperature (median)", t, "C", 1), _n("Temperature contrast, typical", tc.get("p50"), "C", 2), _n("Temperature contrast, strongest 10 %", tc.get("p90"), "C", 2)]
    return verdict(OK, f"MODIS-Aqua ocean colour over the area (median of clear pixels): {', '.join(bits)}.", nums, cav + notes)


def interpret_index_values(m: Dict[str, Any], window: Dict[str, str], index: Optional[str] = None) -> Dict[str, Any]:
    idxs = m.get("indices") if isinstance(m.get("indices"), dict) else {}
    key = index if index in idxs else (next(iter(idxs), None))
    d = idxs.get(key) if key else None
    vf = _num(m.get("valid_pixel_fraction"))
    if not isinstance(d, dict) or _num(d.get("mean")) is None or not vf:
        return _insufficient("this index")
    label = str(d.get("label") or key.upper())
    cav = [f"Average over the area from a cloud-masked median of {int(_num(m.get('scene_count')) or 0)} Sentinel-2 scene(s) in the period; it is not a change over time."]
    if isinstance(d.get("interpretation"), str) and d["interpretation"]:
        cav.append(f"How to read it: {d['interpretation']}")
    cav += _coverage_caveat(vf)
    return verdict(OK, f"{label} averaged {float(d['mean']):.2f} over the area (lowest {float(d['min']):.2f}, highest {float(d['max']):.2f})." if _num(d.get("min")) is not None and _num(d.get("max")) is not None else
                   f"{label} averaged {float(d['mean']):.2f} over the area.", [_n("Average", d["mean"], "", 3), _n("Lowest pixel", d.get("min"), "", 3), _n("Highest pixel", d.get("max"), "", 3), _n("Spread (std dev)", d.get("std_dev"), "", 3),
                                                                                  _n("Area with a clear view", vf * 100, "%", 0)], cav)


def interpret_index_series(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    pts = m.get("points") if isinstance(m.get("points"), list) else []
    good, zero = [], 0
    for p in pts:
        v = _num(p.get("value")) if isinstance(p, dict) else None
        if v is None or not isinstance(p.get("date"), str):
            continue
        if v == 0.0:                                   # the series function turns a missing statistic into 0.0: an exact zero is treated as missing
            zero += 1
            continue
        good.append((p["date"], v))
    label, interval = str(m.get("label") or "The index"), m.get("interval") or "month"
    if len(good) < MIN_USABLE_PERIODS:
        return verdict(INSUFFICIENT, f"Only {len(good)} of {len(pts)} {interval}s had a usable clear-sky reading, too few to describe a series.", [_n(f"Usable {interval}s", len(good), f"of {len(pts)}", 0)])
    lo, hi = min(good, key=lambda x: x[1]), max(good, key=lambda x: x[1])
    first, last = good[0], good[-1]
    cav = [f"Each {interval} is the area average from the cloud-free scenes of that {interval}; {interval}s with none are gaps, not zeros.",
           "A seasonal cycle can make the first and last values differ without any lasting change, and no significance test is applied here."]
    if zero:
        cav.append(f"{zero} reading(s) that came back as exactly zero were treated as missing.")
    return verdict(OK, f"{label} by {interval}: {first[1]:.2f} in {first[0][:7]} and {last[1]:.2f} in {last[0][:7]} (lowest {lo[1]:.2f} in {lo[0][:7]}, highest {hi[1]:.2f} in {hi[0][:7]}); {len(good)} of {len(pts)} {interval}s were usable.",
                   [_n("First reading", first[1], "", 3), _n("Last reading", last[1], "", 3), _n("Lowest", lo[1], "", 3), _n("Highest", hi[1], "", 3), _n(f"Usable {interval}s", len(good), f"of {len(pts)}", 0)], cav)


def interpret_index_change(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    p1, p2 = m.get("period1") or {}, m.get("period2") or {}
    a, b, delta, pct = _num(p1.get("mean")), _num(p2.get("mean")), _num(m.get("delta")), _num(m.get("pct_change"))
    if a is None or b is None or delta is None or not p1.get("scene_count") or not p2.get("scene_count"):
        return _insufficient("this index change", "There were not enough clear Sentinel-2 views in one of the two periods")
    label = str(m.get("label") or "The index")
    word = "rose" if delta > 0 else "fell" if delta < 0 else "did not change"
    pct_txt = f" ({pct:+.1f} %)" if pct is not None else ""
    cav = [f"Compares the first and the last year of the window ({p1.get('start')} to {p1.get('end')} against {p2.get('start')} to {p2.get('end')}), each as a cloud-masked median.",
           "A positive change means the index rose; what that means depends on the index. Differences in season or weather between the two years also move it, and no cause is implied."]
    head = f"{label} {word} from {a:.2f} to {b:.2f} ({delta:+.2f}){pct_txt}." if delta != 0 else f"{label} did not change ({a:.2f})."
    return verdict(OK, head, [_n("First period", a, "", 3), _n("Last period", b, "", 3), _n("Change", delta, "", 3), _n("Change", pct, "%", 1)], cav)


# ------------------------------------------------------------------------------------------------ contracts
_IDX = r"(?:ndvi|ndwi|mndwi|ndbi|savi|evi|ndsi|ndmi|ndre|msavi2|nbr)"

TOOLS: Dict[str, Tool] = {t.id: t for t in [
    Tool(id="snow_cover", label="Snow cover", metric_fn="compute_snow_cover", keywords=[r"\bsnow", r"\bglaciers?\b", r"\bice cover"],
         measures="Share of the area where the Sentinel-2 snow index (NDSI) is above its threshold in a cloud-masked median of the period.", cannot_claim=["snow depth or water content", "that cloud-covered parts have no snow", "melt rate"],
         typical_seconds=25, ee_heavy=True, min_start="2017-03-28", compares_two_years=False, default_days=60, interpret=interpret_snow, layer={}, source="spectra"),
    Tool(id="sar_backscatter", label="Radar backscatter", metric_fn="compute_sar_backscatter", keywords=[r"\bradar\b", r"backscatter", r"\bsar\b", r"sentinel-1"],
         measures="Sentinel-1 VV and VH backscatter (dB) and the radar vegetation index over the area, through cloud and at night.", cannot_claim=["what is on the ground from the numbers alone", "biomass", "soil moisture"],
         typical_seconds=25, ee_heavy=True, min_start="2014-04-01", compares_two_years=False, default_days=90, interpret=interpret_sar, layer={}, source="spectra"),
    Tool(id="atmospheric_composition", label="Air column (NO2, SO2, CO, aerosol)", metric_fn="compute_atmospheric_composition",
         keywords=[r"air quality", r"\bthe air\b", r"\bpollut", r"\bno2\b", r"nitrogen dioxide", r"\bso2\b", r"s[ou]lphur dioxide", r"carbon monoxide", r"aerosols?", r"\bsmog\b", r"\bhaze\b"],
         measures="Sentinel-5P/TROPOMI column amounts of NO2, SO2, CO and the UV aerosol index, averaged over the area and period.", cannot_claim=["street-level air quality or an AQI", "health effects", "the source of the pollution", "change over time"],
         typical_seconds=25, ee_heavy=True, min_start="2018-06-28", compares_two_years=False, default_days=90, interpret=interpret_air, layer={}, source="spectra"),
    Tool(id="terrain", label="Terrain (elevation and slope)", metric_fn="compute_terrain_analysis",
         keywords=[r"\belevation", r"\baltitude", r"\bslope\b", r"\bterrain", r"\bhilly\b", r"how (?:high|steep)"],
         measures="Elevation, slope and slope direction from the Copernicus 30 m surface model.", cannot_claim=["bare-ground height under buildings or trees", "flood or landslide risk"],
         typical_seconds=15, ee_heavy=True, min_start="2000-01-01", compares_two_years=False, default_days=0, interpret=interpret_terrain, layer={}, source="spectra", static=True),
    Tool(id="lulc", label="Land cover (ESA WorldCover 2021)", metric_fn="compute_lulc_classification",
         keywords=[r"land[\s-]?cover", r"land[\s-]?use", r"\blulc\b", r"world ?cover", r"what is (?:the )?land (?:used|made)"],
         measures="Area of each land-cover class (trees, crops, built-up, water...) from the ESA WorldCover 2021 map.", cannot_claim=["today's land cover", "change over time", "the exact use of a plot"],
         typical_seconds=20, ee_heavy=True, min_start="2021-01-01", compares_two_years=False, default_days=0, interpret=interpret_lulc, layer={}, source="spectra", static=True),
    Tool(id="dynamic_world", label="Land cover in a period (Dynamic World)", metric_fn="compute_dynamic_world_classification", keywords=[r"dynamic world"],
         measures="Most common land-cover class per pixel across the period's Sentinel-2 scenes, from the Dynamic World model, summed by class.", cannot_claim=["a survey of what is on the ground", "reliable crop type"],
         typical_seconds=30, ee_heavy=True, min_start="2015-06-27", compares_two_years=False, default_days=365, interpret=interpret_dynamic_world, layer={}, source="spectra"),
    Tool(id="water_dynamics", label="Water permanence (JRC history)", metric_fn="compute_surface_water_dynamics",
         keywords=[r"permanent water", r"seasonal water", r"water permanen", r"water occurrence", r"water history", r"how (?:often|much) (?:is |does )?.{0,25}water"],
         measures="Permanent and seasonal surface water and the largest extent ever seen, from the JRC 1984-2021 record.", cannot_claim=["current water levels", "water after 2021", "small ponds"],
         typical_seconds=20, ee_heavy=True, min_start="1984-01-01", compares_two_years=False, default_days=0, interpret=interpret_water_dynamics, layer={}, source="spectra", static=True),
    Tool(id="water_quality", label="Water colour (turbidity and chlorophyll proxies)", metric_fn="compute_water_quality_indicators",
         keywords=[r"water quality", r"\bturbid", r"algal?\b", r"algae", r"water colou?r", r"\beutroph"],
         measures="Two uncalibrated water-colour indices (NDTI, NDCI) over the permanent water inside the area.", cannot_claim=["turbidity in NTU", "chlorophyll concentration", "that water is safe or unsafe", "cause of a colour change"],
         typical_seconds=30, ee_heavy=True, min_start="2017-03-28", compares_two_years=False, default_days=90, interpret=interpret_water_quality, layer={}, source="spectra"),
    Tool(id="ocean_productivity", label="Ocean colour and temperature (MODIS-Aqua)", metric_fn="compute_ocean_productivity",
         keywords=[r"\bocean", r"sea surface", r"plankton", r"fishing (?:zones?|grounds?)", r"marine productivity"],
         measures="Chlorophyll and sea surface temperature (medians of clear pixels) and local temperature contrast over the sea area.", cannot_claim=["where fish are", "a catch forecast", "anything on land or within the first kilometres of coast"],
         typical_seconds=30, ee_heavy=True, min_start="2002-01-01", compares_two_years=False, default_days=30, interpret=interpret_ocean, layer={}, source="spectra"),
    Tool(id="index_values", label="Spectral index value (NDVI, NDWI...)", metric_fn="compute_spectral_indices", keywords=[rf"\b{_IDX}\b", r"spectral index", r"index values?", r"how green"],
         measures="The area average of one named satellite index (NDVI when none is named) from a cloud-masked Sentinel-2 median of the period.", cannot_claim=["a change over time", "why the value is what it is"],
         typical_seconds=30, ee_heavy=True, min_start="2017-03-28", compares_two_years=False, default_days=365, interpret=interpret_index_values, layer={}, source="spectra", needs_index=True),
    Tool(id="index_series", label="Index month by month", metric_fn="compute_index_time_series",
         keywords=[rf"{_IDX}\s+(?:\w+\s+)?(?:time series|trend)", r"month[\s-]by[\s-]month", r"monthly (?:ndvi|greenness|vegetation|trend)", r"(?:time series|trend) of {0}".format(_IDX)],
         measures="One satellite index (NDVI when none is named) for each month (or quarter for long windows), with gaps where no clear view exists.", cannot_claim=["a lasting trend (seasons change it)", "cause"],
         typical_seconds=60, ee_heavy=True, min_start="2017-03-28", compares_two_years=False, default_days=365, interpret=interpret_index_series, layer={}, source="spectra", needs_index=True),
    Tool(id="index_change", label="Change in an index between two years", metric_fn="compute_change_detection",
         keywords=[rf"(?:ndwi|mndwi|ndbi|savi|evi|ndsi|ndmi|ndre|msavi2|nbr)\s+(?:change|difference)", r"change in (?:ndwi|mndwi|ndbi|savi|evi|ndsi|ndmi|ndre|msavi2|nbr)"],
         measures="The area average of one named index in the first year of the window against the last year.", cannot_claim=["cause of the change", "a lasting trend"],
         typical_seconds=40, ee_heavy=True, min_start="2017-03-28", compares_two_years=True, default_days=3 * 365, interpret=interpret_index_change, layer={}, source="spectra", needs_index=True),
]}
