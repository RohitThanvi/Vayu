"""registry.py - the agent's tools as machine-readable contracts, plus what each tool's numbers may and may not be taken to mean.

v1 tools wrap the existing nine-metric functions in services/gee_client.py (the same ones the /query endpoint runs). Left out on purpose:
  drought_index  - still the v1 NDDI the audit (docs/audit/VAYU_V2_AUDIT.md) plans to replace;
  soil_moisture  - SMAP/Sentinel-1 at a pixel size larger than most cities, so the answer would not describe the place.

`typical_seconds` is an ESTIMATE (nothing has been timed against live Earth Engine). It only decides whether the plan preview asks for a go-ahead.
Every `interpret` function is pure: it turns the metrics the tool returned into a verdict, the numbers that may be quoted, and caveats. It never states a cause and never turns a missing value into zero.
Facts about datasets are taken from the existing code (collection ids, scales, windows), not from memory.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

OK, NOT_APPLICABLE, INSUFFICIENT = "ok", "not_applicable", "insufficient"
SAMPLING_NOTE = "Areas are measured on a 100 m sampling grid (Earth Engine may use a coarser grid for large areas), so very small features are not resolved."
FOREST_MIN_KM2 = 0.1                      # ESTIMATE: below this the percentage of forest lost is not meaningful
MIN_COMPARE_DAYS = 730                    # ESTIMATE: the change tools compare the first and the last year of the window; a shorter window would compare overlapping periods


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _n(label: str, value: Any, unit: str = "", digits: int = 2) -> Optional[Dict[str, Any]]:
    v = _num(value)
    return None if v is None else {"label": label, "value": round(v, digits), "unit": unit}


def _clean(items: List[Optional[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    return [i for i in items if i]


def verdict(status: str, headline: str, numbers: List[Optional[Dict[str, Any]]], caveats: Optional[List[str]] = None) -> Dict[str, Any]:
    return {"status": status, "headline": headline, "numbers": _clean(numbers), "caveats": caveats or []}


# ------------------------------------------------------------------------------------------------ interpretation of each tool's metrics
def interpret_deforestation(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    forest, loss = _num(m.get("total_forest_2000_km2")), _num(m.get("forest_loss_km2"))
    if forest is None or loss is None:
        return verdict(INSUFFICIENT, "The tree-cover statistics could not be read for this area.", [])
    ys, ye = max(2001, int(window["start"][:4])), min(2025, int(window["end"][:4]))
    if forest <= 0:
        return verdict(NOT_APPLICABLE, "No tree cover above 30 % was present here in 2000, so there is no forest to lose in this area.", [_n("Tree cover (2000)", 0, "km2")])
    nums = [_n("Tree cover loss", loss, "km2"), _n("Tree cover in 2000", forest, "km2"), _n("Loss as share of the year-2000 tree cover", m.get("loss_pct"), "%"), _n("Average loss per year", m.get("annual_loss_rate_km2"), "km2/yr")]
    cav = ["Counts pixels that lost canopy, for any reason (felling, fire, storm, plantation harvest); it does not say why and does not separate permanent deforestation from regrowth.",
           "Forest means more than 30 % canopy cover in the year 2000; trees planted since are not in the baseline. Dataset covers loss years 2001-2025.", SAMPLING_NOTE]
    if forest < FOREST_MIN_KM2:
        return verdict(INSUFFICIENT, f"Very little forest here ({forest:.2f} km2), so a percentage of loss would not be meaningful. Loss recorded: {loss:.2f} km2.", [nums[0], nums[1]], cav)
    return verdict(OK, f"Tree cover loss of {loss:.2f} km2 ({_num(m.get('loss_pct')) or 0:.1f} % of the year-2000 tree cover) between {ys} and {ye}.", nums, cav)


def interpret_vegetation(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    if m.get("no_baseline_vegetation"):
        return verdict(NOT_APPLICABLE, "No vegetation (NDVI of 0.2 or more) was detected at the start, so a loss percentage is undefined.", [_n("Vegetation gain", m.get("vegetation_gain_km2"), "km2")],
                       ["Compares the first year of the window with its last year using Sentinel-2 NDVI; pixels with no clear view in either year are left out.", SAMPLING_NOTE])
    loss, gain, base = _num(m.get("vegetation_loss_km2")), _num(m.get("vegetation_gain_km2")), _num(m.get("initial_vegetation_km2"))
    if loss is None or gain is None or base is None:
        return verdict(INSUFFICIENT, "The vegetation statistics could not be read for this area.", [])
    cav = ["Compares the first year of the window with its last year using Sentinel-2 NDVI (0.2 or more counts as vegetation); pixels with no clear view in either year are left out.",
           "NDVI change can reflect season, crop cycle or irrigation, not only permanent change.", SAMPLING_NOTE]
    if m.get("small_base_caveat"):
        cav.insert(0, str(m["small_base_caveat"]))
    nums = [_n("Vegetation lost", loss, "km2"), _n("Vegetation gained", gain, "km2"), _n("Net change", m.get("net_change_km2"), "km2"), _n("Vegetation at the start", base, "km2"),
            _n("Loss as share of starting vegetation", m.get("loss_pct"), "%")]
    return verdict(OK, f"Vegetation: {loss:.2f} km2 lost and {gain:.2f} km2 gained (net {_num(m.get('net_change_km2')) or 0:+.2f} km2).", nums, cav)


def interpret_builtup(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    gain, loss, net = _num(m.get("builtup_gain_km2")), _num(m.get("builtup_loss_km2")), _num(m.get("net_change_km2"))
    if gain is None or loss is None or net is None:
        return verdict(INSUFFICIENT, "The built-up statistics could not be read for this area.", [])
    nums = [_n("Built-up gained", gain, "km2"), _n("Built-up lost", loss, "km2"), _n("Net change", net, "km2"), _n("Built-up at the start", m.get("initial_builtup_km2"), "km2"), _n("Built-up at the end", m.get("final_builtup_km2"), "km2"),
            _n("Built-up share of the area, start", m.get("initial_builtup_pct_of_aoi"), "%", 1), _n("Built-up share of the area, end", m.get("final_builtup_pct_of_aoi"), "%", 1)]
    cav = ["Based on the Dynamic World land-cover model (a classification, so some mislabelling of bare ground, roofs and dry vegetation is expected); compares the first and last year of the window.", SAMPLING_NOTE]
    return verdict(OK, f"Built-up area: {gain:.2f} km2 gained and {loss:.2f} km2 lost (net {net:+.2f} km2).", nums, cav)


def interpret_water(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    gain, loss, base = _num(m.get("water_gain_km2")), _num(m.get("water_loss_km2")), _num(m.get("initial_water_km2"))
    if gain is None or loss is None or base is None:
        return verdict(INSUFFICIENT, "The water statistics could not be read for this area.", [])
    cav = ["Uses the JRC monthly surface-water history; small or seasonal water bodies, and months with no clear view, are under-counted.", SAMPLING_NOTE]
    nums = [_n("Water gained", gain, "km2"), _n("Water lost", loss, "km2"), _n("Net change", m.get("net_change_km2"), "km2"), _n("Water at the start", base, "km2")]
    if base <= 0 and gain <= 0 and loss <= 0:
        return verdict(OK, "This dataset shows no surface water in this area in the period. That says only what the dataset can see; it does not rule out small ponds or tanks.", nums, cav)
    return verdict(OK, f"Surface water: {gain:.2f} km2 gained and {loss:.2f} km2 lost (net {_num(m.get('net_change_km2')) or 0:+.2f} km2).", nums, cav)


def interpret_flood(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    area, ref, per = _num(m.get("flood_area_km2")), _num(m.get("reference_scenes_used")), _num(m.get("flood_period_scenes_used"))
    if area is None or not ref or not per:
        return verdict(INSUFFICIENT, "There were not enough Sentinel-1 radar passes before and during the period to compare, so flooding can be neither confirmed nor ruled out.",
                       [_n("Reference scenes", ref, "", 0), _n("Scenes in the period", per, "", 0)])
    cav = ["Radar backscatter drop compared with the 30 days before the period; permanent water and steep ground are removed. Flooded vegetation, built-up areas and wind-roughened water can be missed or mislabelled.",
           "Not a verified flood map: no field or news confirmation is used."]
    if m.get("long_window_caveat"):
        cav.insert(0, str(m["long_window_caveat"]))
    nums = [_n("Flood-like area", area, "km2"), _n("Before filtering", m.get("raw_backscatter_drop_km2"), "km2"), _n("Reference scenes", ref, "", 0), _n("Scenes in the period", per, "", 0)]
    head = f"Radar change consistent with flooding over {area:.2f} km2." if area > 0 else "No radar change consistent with flooding was found. That is not a guarantee the area stayed dry."
    return verdict(OK, head, nums, cav)


def interpret_fire(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    burned, events = _num(m.get("burned_area_km2")), _num(m.get("fire_event_count"))
    if burned is None:
        return verdict(INSUFFICIENT, "The burned-area statistics could not be read for this area.", [])
    cav = ["MODIS burned-area product with a coarse (500 m) grid: small fires and fires under cloud or smoke can be missed.", "Says nothing about the cause of a fire."]
    nums = [_n("Burned area", burned, "km2"), _n("Fire detections", events, "", 0)]
    head = f"MODIS recorded {burned:.2f} km2 of burned area." if burned > 0 else "MODIS recorded no burned area in this period (small fires may not be visible at its resolution)."
    return verdict(OK, head, nums, cav)


def interpret_lst(m: Dict[str, Any], window: Dict[str, str]) -> Dict[str, Any]:
    s, e, ch = _num(m.get("start_mean_lst_c")), _num(m.get("end_mean_lst_c")), _num(m.get("lst_change_c"))
    if s is None or e is None or ch is None:
        return verdict(INSUFFICIENT, "There were not enough clear Landsat views to compare surface temperature between the two years.", [_n("Mean at the start", s, "C"), _n("Mean at the end", e, "C")])
    nums = [_n("Mean surface temperature, start", s, "C"), _n("Mean surface temperature, end", e, "C"), _n("Change", ch, "C"), _n("Hottest pixel, end", m.get("end_max_lst_c"), "C"), _n("Coolest pixel, end", m.get("end_min_lst_c"), "C"),
            _n("Area flagged as hotspot", m.get("uhi_area_km2"), "km2")]
    cav = ["Land SURFACE temperature seen by a satellite at its overpass, not air temperature; clear-sky scenes only.", "Compares the first and last year of the window; differences in season or weather between those years affect the change.", SAMPLING_NOTE]
    return verdict(OK, f"Mean land surface temperature went from {s:.1f} C to {e:.1f} C ({ch:+.1f} C).", nums, cav)


# ------------------------------------------------------------------------------------------------ tool contracts
@dataclass(frozen=True)
class Tool:
    id: str
    label: str
    metric_fn: str                          # name in services/gee_client.py
    keywords: List[str]                     # regular expressions the deterministic router looks for (lower-case text)
    measures: str
    cannot_claim: List[str]
    typical_seconds: int                    # ESTIMATE
    ee_heavy: bool
    min_start: str                          # earliest start date the underlying dataset supports (from the existing code)
    compares_two_years: bool                # first-year vs last-year design: needs a window of at least MIN_COMPARE_DAYS
    default_days: int                       # default window length when the request names none (ESTIMATE)
    interpret: Callable[[Dict[str, Any], Dict[str, str]], Dict[str, Any]]
    layer: Dict[str, Any] = field(default_factory=dict)      # how to draw the result on a map: {"title", "color", "meaning"}

    def public(self) -> Dict[str, Any]:
        return {"id": self.id, "label": self.label, "measures": self.measures, "cannot_claim": self.cannot_claim, "typical_seconds_estimate": self.typical_seconds, "min_start": self.min_start,
                "needs_two_years": self.compares_two_years, "default_days": self.default_days}


REGISTRY: Dict[str, Tool] = {t.id: t for t in [
    Tool("deforestation", "Forest (tree cover) loss", "compute_deforestation", [r"deforest", r"forest (?:cover )?loss", r"tree (?:cover )?loss", r"loss of (?:forest|tree)", r"forest cover", r"tree cover"],
         "Tree-cover loss pixels (Hansen Global Forest Watch, 30 m) inside the area, as km2 and as a share of the year-2000 tree cover.", ["why trees were lost", "permanent deforestation vs regrowth", "tree gain"],
         25, True, "2001-01-01", False, 5 * 365, interpret_deforestation, {"title": "Tree cover loss", "color": "#FF4136", "meaning": "pixels that lost canopy in the period"}),
    Tool("builtup_change", "Built-up area change", "compute_builtup_change", [r"built[\s-]?up", r"urban (?:expansion|growth|sprawl)", r"urbani[sz]ation", r"sprawl", r"construction", r"concretis|concretiz"],
         "Built-up land (Dynamic World classification) gained and lost between the first and last year of the window.", ["what was built", "legal or illegal construction", "population change"],
         30, True, "2015-06-27", True, 5 * 365, interpret_builtup, {"title": "New built-up area", "color": "#FF4136", "meaning": "pixels that became built-up"}),
    Tool("vegetation_change", "Vegetation change", "compute_vegetation_change", [r"vegetation", r"green cover", r"greenery", r"greening", r"ndvi"],
         "Vegetation (Sentinel-2 NDVI of 0.2 or more) lost and gained between the first and last year of the window.", ["why vegetation changed", "crop health", "tree vs crop vs grass"],
         30, True, "2015-06-23", True, 3 * 365, interpret_vegetation, {"title": "Vegetation loss", "color": "#FF4136", "meaning": "pixels vegetated at the start and not at the end"}),
    Tool("water_change", "Surface water change", "compute_water_change", [r"water bod", r"surface water", r"water change", r"water extent", r"\blakes?\b", r"reservoir", r"\btanks?\b"],
         "Surface water (JRC monthly history) gained and lost between the first and last year of the window.", ["water quality", "water volume or depth", "small ponds"],
         25, True, "1984-01-01", True, 5 * 365, interpret_water, {"title": "New surface water", "color": "#FF4136", "meaning": "pixels that gained water"}),
    Tool("flood_detection", "Flood extent (radar)", "compute_flood_detection", [r"flood"],
         "Sentinel-1 radar change consistent with floodwater between a pre-period reference and the period.", ["that a flood happened", "depth", "damage", "flooded vegetation or buildings"],
         40, True, "2014-04-01", False, 60, interpret_flood, {"title": "Flood-like change", "color": "#FF4136", "meaning": "pixels whose radar signal changed like floodwater"}),
    Tool("fire_detection", "Burned area (fire)", "compute_fire_detection", [r"\bfires?\b", r"wild\s?fire", r"burn(?:t|ed)? (?:area|scar)", r"burn scar", r"burnt"],
         "Burned area and fire detections from MODIS in the period.", ["the cause of a fire", "small fires", "fire intensity"],
         20, True, "2000-11-01", False, 365, interpret_fire, {"title": "Burned area", "color": "#FF4136", "meaning": "pixels MODIS recorded as burned"}),
    Tool("land_surface_temperature", "Land surface temperature", "compute_land_surface_temperature", [r"land surface temp", r"surface temperature", r"\blst\b", r"heat island", r"\buhi\b", r"heat ?wave", r"\bheat\b"],
         "Landsat land surface temperature, compared between the first and last year of the window, with hotspot area.", ["air temperature", "how hot people feel", "why it changed"],
         30, True, "2013-03-18", True, 3 * 365, interpret_lst, {"title": "Hotspots", "color": "#FF4136", "meaning": "pixels flagged as thermal hotspots"}),
]}

OUT_OF_SCOPE_HINTS = {
    "drought": "Drought and soil moisture are not in the chat yet (the drought index is being rebuilt, and soil-moisture data are too coarse for a city). The Crops tab has the drought tools.",
    "soil moisture": "Soil moisture is not in the chat yet: the data are coarser than most cities.",
    "crop": "Crop questions live in the Crops tab (suitability, field check).",
    "pollution": "Air quality is not one of the chat's tools yet.",
    "air quality": "Air quality is not one of the chat's tools yet.",
}


def tool(tool_id: str) -> Tool:
    if tool_id not in REGISTRY:
        raise ValueError(f"Unknown tool '{tool_id}'. Valid: {sorted(REGISTRY)}.")
    return REGISTRY[tool_id]


def check_window(tool_id: str, start: str, end: str, today: Optional[dt.date] = None) -> Optional[str]:
    """None if the window can be run by this tool, else why not (never silently changed)."""
    t = tool(tool_id)
    today = today or dt.date.today()
    try:
        s, e = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    except (TypeError, ValueError):
        return f"Dates must be YYYY-MM-DD (got {start!r} to {end!r})."
    if s > e:
        return f"The start date {start} is after the end date {end}."
    if s > today:
        return f"The start date {start} is in the future."
    if s < dt.date.fromisoformat(t.min_start):
        return f"{t.label} data only start on {t.min_start}; you asked for {start}."
    if t.compares_two_years and (e - s).days < MIN_COMPARE_DAYS:
        return f"{t.label} compares the first and last year of the window, so it needs at least 2 years; {start} to {end} is {(e - s).days} days."
    return None
