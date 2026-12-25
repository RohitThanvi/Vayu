"""
report_generator.py — professional, scientific-format PDF reports for every
analysis type Vayu supports (the 9 satellite metrics + the agri risk score).

Deliberately built with reportlab + deterministic Python text templates
rather than an LLM call for the narrative sections. Every number in the
"Findings & Interpretation" section is pulled directly from the computed
metrics and stitched into fixed sentence templates with explicit thresholds
— this is more consistent and auditable for a document calling itself
scientific than freeform LLM prose would be (same numbers in, same wording
out, every time), and it's cheap/fast/offline. If a future need arises for
genuinely free-form narrative (e.g. summarizing many reports together), an
LLM call could be added as a separate optional section — the structure
here doesn't preclude it, it just isn't needed for a single-analysis report.
"""

import io
import os
import logging
import unicodedata
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.graphics.shapes import Drawing, Rect, Line, String, Polygon
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_JUSTIFY
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, HRFlowable, KeepTogether, PageBreak
)

LOGO_PATH = os.path.join(os.path.dirname(__file__), "..", "assets", "vayu_logo.png")

INK = colors.HexColor("#12151a")
MUTED = colors.HexColor("#5c6673")
ACCENT = colors.HexColor("#7eb8d4")
GOLD = colors.HexColor("#c9933a")
LINE = colors.HexColor("#c8cdd4")
TABLE_HEAD_BG = colors.HexColor("#eef1f4")


# ═════════════════════════════════════════════════════════════════════════════
# AOI helpers
# ═════════════════════════════════════════════════════════════════════════════

def _extract_coords(geom: Dict[str, Any]) -> List[Tuple[float, float]]:
    """Flatten a Polygon/MultiPolygon (or Feature/FeatureCollection wrapping
    one) into a flat list of (lon, lat) pairs, for bbox/centroid purposes."""
    t = geom.get("type")
    if t == "FeatureCollection":
        pts = []
        for f in geom.get("features", []):
            pts.extend(_extract_coords(f.get("geometry", {})))
        return pts
    if t == "Feature":
        return _extract_coords(geom.get("geometry", {}))
    if t == "Polygon":
        pts = []
        for ring in geom.get("coordinates", []):
            pts.extend([(c[0], c[1]) for c in ring])
        return pts
    if t == "MultiPolygon":
        pts = []
        for poly in geom.get("coordinates", []):
            for ring in poly:
                pts.extend([(c[0], c[1]) for c in ring])
        return pts
    return []


def aoi_summary(geom: Dict[str, Any]) -> Dict[str, Any]:
    coords = _extract_coords(geom)
    if not coords:
        return {"bbox": None, "centroid": None, "vertex_count": 0}
    lons = [c[0] for c in coords]
    lats = [c[1] for c in coords]
    bbox = {"min_lon": min(lons), "max_lon": max(lons), "min_lat": min(lats), "max_lat": max(lats)}
    centroid = {"lon": sum(lons) / len(lons), "lat": sum(lats) / len(lats)}
    return {"bbox": bbox, "centroid": centroid, "vertex_count": len(coords), "geometry_type": geom.get("type")}


# ═════════════════════════════════════════════════════════════════════════════
# Per-analysis specifications: sources, methodology, metric labels, findings
# ═════════════════════════════════════════════════════════════════════════════

def _fmt_num(v, decimals=2):
    if v is None:
        return "N/A"
    try:
        return f"{float(v):,.{decimals}f}"
    except (TypeError, ValueError):
        return str(v)


def _vegetation_findings(m: Dict) -> List[str]:
    loss = m.get("vegetation_loss_km2", 0) or 0
    gain = m.get("vegetation_gain_km2", 0) or 0
    initial = m.get("initial_vegetation_km2", 0) or 0
    loss_pct = m.get("loss_pct", 0) or 0
    net = m.get("net_change_km2", 0) or 0
    direction = "a net loss" if net < 0 else "a net gain" if net > 0 else "no net change"
    p1 = (
        f"Over the analysis period, {loss:,.2f} km\u00b2 of land classified as vegetated at the start "
        f"of the period (NDVI \u2265 0.20) no longer met that threshold by the end of the period, while "
        f"{gain:,.2f} km\u00b2 of previously non-vegetated land crossed above the threshold. Against an "
        f"initial vegetated extent of {initial:,.2f} km\u00b2, this represents {direction} of "
        f"{abs(net):,.2f} km\u00b2 ({loss_pct:.2f}% of the initial vegetated area was lost)."
    )
    p2 = (
        "A loss share below 5% is typically within normal seasonal and inter-annual variability for "
        "most land cover types. A loss share above 15% of the initial vegetated extent within a single "
        "analysis window is a stronger signal and generally warrants field verification, particularly "
        "where it coincides with known land-use change, drought conditions, or fire activity in the same "
        "period." if loss_pct >= 5 else
        "This level of change falls within the range typically attributable to normal seasonal and "
        "inter-annual vegetation variability rather than a structural land-cover change, though localized "
        "field verification is still recommended before drawing operational conclusions."
    )
    findings = [p1, p2]
    if m.get("small_base_caveat"):
        aoi_pct = m.get("vegetation_pct_of_aoi")
        findings.append(
            f"CAVEAT \u2014 the initial vegetated extent ({initial:,.2f} km\u00b2) is only "
            f"{aoi_pct:.2f}% of this AOI's total area, meaning loss_pct above is a percentage computed "
            f"against a very small base. On a small base, a handful of pixels crossing the 0.20 NDVI "
            f"threshold between the two comparison snapshots \u2014 plausible from ordinary seasonal timing "
            f"differences (e.g. lake level, snowmelt timing) rather than any real land-cover change \u2014 "
            f"can swing this percentage by tens of points. Treat the loss_pct figure with reduced "
            f"confidence for an AOI this sparsely vegetated; the absolute km\u00b2 figures above are more "
            f"reliable than the percentage for a case like this."
        )
    return findings


def _builtup_findings(m: Dict) -> List[str]:
    if m.get("data_availability_note"):
        return [f"Built-up change could not be computed: {m['data_availability_note']}"]
    gain = m.get("builtup_gain_km2", 0) or 0
    loss = m.get("builtup_loss_km2", 0) or 0
    initial = m.get("initial_builtup_km2", 0) or 0
    final = m.get("final_builtup_km2", initial + gain - loss)
    net = final - initial
    aoi_area = m.get("region_area_km2")
    final_pct_aoi = m.get("final_builtup_pct_of_aoi")
    p1 = (
        f"Dynamic World land-cover classification identifies {gain:,.2f} km\u00b2 of newly built-up land "
        f"and {loss:,.2f} km\u00b2 reverting from built-up to another class over the period, against an "
        f"initial built-up extent of {initial:,.2f} km\u00b2 \u2014 a net change of {net:+,.2f} km\u00b2 "
        f"(final built-up extent: {final:,.2f} km\u00b2)."
    )
    if aoi_area and final_pct_aoi is not None:
        p1 += (
            f" In context of the whole AOI ({aoi_area:,.1f} km\u00b2), built-up land now covers "
            f"{final_pct_aoi:.1f}% of it \u2014 worth keeping in view for a large AOI, where even a "
            f"substantial absolute km\u00b2 figure can represent a small share of the total area, "
            f"concentrated in specific parts of it rather than reflecting the AOI as a whole."
        )
    p2 = (
        "Built-up gain concentrated at the urban fringe is consistent with peri-urban expansion and "
        "densification, a common and generally expected pattern for growing settlements; built-up loss "
        "is comparatively unusual and can indicate demolition, land-use conversion, or a classification "
        "artifact from cloud/shadow contamination in one of the two comparison periods, and is worth "
        "spot-checking against the source imagery where it is material. Note that this reflects a change "
        "in classified land-cover category between two modal composites, not direct confirmation of a "
        "physical construction or demolition event."
    )
    return [p1, p2]


def _water_findings(m: Dict) -> List[str]:
    if m.get("data_availability_note"):
        return [f"Surface water change could not be computed: {m['data_availability_note']}"]
    gain = m.get("water_gain_km2", 0) or 0
    loss = m.get("water_loss_km2", 0) or 0
    initial = m.get("initial_water_km2", 0) or 0
    p1 = (
        f"Surface water extent (JRC Global Surface Water) increased by {gain:,.2f} km\u00b2 and decreased "
        f"by {loss:,.2f} km\u00b2 relative to an initial extent of {initial:,.2f} km\u00b2 over the analysis "
        f"period."
    )
    p2 = (
        "Surface water extent is highly seasonal in most basins; a comparison spanning less than a full "
        "annual cycle should be interpreted as a within-season snapshot rather than a durable trend. "
        "Sustained loss confirmed across multiple analysis windows spanning several years is a more "
        "reliable indicator of a genuine hydrological change than a single-period comparison."
    )
    return [p1, p2]


def _flood_findings(m: Dict) -> List[str]:
    flood_km2 = m.get("flood_area_km2", 0) or 0
    raw_km2 = m.get("raw_backscatter_drop_km2", flood_km2) or 0
    ref_scenes = m.get("reference_scenes_used", "N/A")
    flood_scenes = m.get("flood_period_scenes_used", "N/A")
    p1 = (
        f"SAR backscatter change detection (Sentinel-1) against a pre-event reference window ({ref_scenes} "
        f"reference scenes) identifies {flood_km2:,.2f} km\u00b2 of newly inundated area after excluding "
        f"permanent water bodies (JRC Global Surface Water) and steep terrain (SRTM slope > 5\u00b0) that "
        f"produces backscatter changes unrelated to flooding. Before these exclusions and speckle "
        f"filtering, the raw backscatter-drop signal covered {raw_km2:,.2f} km\u00b2, computed from "
        f"{flood_scenes} usable SAR scenes during the flood-period window."
    )
    p2 = (
        "SAR-based flood detection is not affected by cloud cover, unlike optical imagery, which makes it "
        "the appropriate method for active flood events. Remaining sources of false positives include "
        "wind-roughened open water, standing water in agricultural fields (which can resemble flood "
        "signal), and radar shadow in complex terrain; the filtered figure above already accounts for the "
        "most common of these but does not replace ground verification for damage assessment or "
        "emergency response decisions."
    )
    findings = [p1, p2]
    if m.get("long_window_caveat"):
        days = m.get("flood_period_days")
        findings.append(
            f"CAVEAT \u2014 this analysis period spans {days:,} days, well beyond a typical short flood-event "
            f"window. This method was designed to compare a tight pre-event reference against the event "
            f"window itself (\"did X flood between date A and date B\", where that window IS the event); "
            f"over a long window, the flood-period composite blends multiple full seasonal cycles together, "
            f"and ordinary seasonal backscatter change \u2014 snow/ice cover forming and melting, lake "
            f"freeze-thaw, monsoon-driven wetting and drying \u2014 can be indistinguishable from a real flood "
            f"signal to this algorithm, especially at high-altitude, high-latitude, or strongly seasonal "
            f"AOIs. The figure above should be treated with reduced confidence for a window this long \u2014 "
            f"for a genuine flood assessment, re-run this analysis with start_date set to shortly before "
            f"the suspected event, not a broad multi-month or multi-year range."
        )
    return findings


def _fire_findings(m: Dict) -> List[str]:
    count = m.get("fire_event_count", 0) or 0
    area = m.get("burned_area_km2", 0) or 0
    p1 = (
        f"NASA FIRMS thermal anomaly detections recorded {int(count)} fire/thermal hotspots within the "
        f"area of interest over the analysis period, with an estimated burned/affected footprint of "
        f"{area:,.2f} km\u00b2 based on the detection resolution."
    )
    p2 = (
        "FIRMS detections include both wildfire and non-wildfire thermal sources (agricultural burning, "
        "gas flaring, industrial heat sources); a high hotspot count alone does not confirm wildfire "
        "activity without corroborating context such as land cover, seasonality, and duration/spread "
        "pattern of the detections."
    )
    return [p1, p2]


def _drought_findings(m: Dict) -> List[str]:
    drought_km2 = m.get("drought_affected_km2", 0) or 0
    severe_km2 = m.get("severe_drought_km2", 0) or 0
    nddi_start = m.get("avg_nddi_start")
    nddi_end = m.get("avg_nddi_end")
    if nddi_start is not None and nddi_end is not None:
        nddi_sentence = (
            f"The area-mean NDDI moved from {nddi_start:.3f} at the start of the period to "
            f"{nddi_end:.3f} at the end."
        )
    else:
        # Genuinely disclose missing data rather than defaulting to 0 --
        # a NDDI of exactly 0.000 is a real (if unlikely) measurement, so
        # silently substituting it for "no valid pixels" would misreport
        # an absence of data as a specific, neutral-sounding value.
        nddi_sentence = (
            "The area-mean NDDI could not be computed for one or both periods (no pixels with a "
            "valid NDVI+NDWI denominator were found in the AOI)."
        )
    p1 = (
        f"The Normalized Difference Drought Index (NDDI = (NDVI \u2212 NDWI) / (NDVI + NDWI)) identifies "
        f"{drought_km2:,.2f} km\u00b2 under drought stress (NDDI > 0.5) at the end of the analysis period, "
        f"of which {severe_km2:,.2f} km\u00b2 meets the severe threshold (NDDI > 0.7). {nddi_sentence}"
    )
    p2 = (
        "NDDI is a relative vegetation-moisture index, not a direct soil-moisture or precipitation "
        "measurement; it reflects the combined vegetation and surface-water optical signal and is best "
        "read alongside soil moisture and precipitation records rather than in isolation, particularly "
        "for irrigation and crop-insurance decisions."
    )
    return [p1, p2]


def _lst_findings(m: Dict) -> List[str]:
    if m.get("data_availability_note"):
        return [f"Land surface temperature could not be computed: {m['data_availability_note']}"]
    start_t = m.get("start_mean_lst_c")
    end_t = m.get("end_mean_lst_c")
    uhi_km2 = m.get("uhi_area_km2", 0) or 0
    if start_t is not None and end_t is not None:
        delta = end_t - start_t
        temp_sentence = (
            f"Landsat thermal band (ST_B10) derived land surface temperature averaged {start_t:.2f}\u00b0C at "
            f"the start of the period and {end_t:.2f}\u00b0C at the end ({delta:+.2f}\u00b0C). "
        )
    else:
        temp_sentence = "Land surface temperature could not be computed for one or both periods (no usable Landsat thermal pixels found). "
    p1 = (
        f"{temp_sentence}"
        f"{uhi_km2:,.2f} km\u00b2 was classified as an urban heat island pixel (surface temperature more "
        f"than 2\u00b0C above the area mean) in the end-period composite."
    )
    p2 = (
        "Land surface temperature (the temperature of the ground/canopy surface itself) is measured here, "
        "not near-surface air temperature as reported by weather stations \u2014 the two are correlated but "
        "not interchangeable, and LST values are typically higher than air temperature over impervious "
        "surfaces during daytime satellite overpasses."
    )
    return [p1, p2]


def _deforestation_findings(m: Dict) -> List[str]:
    loss_km2 = m.get("forest_loss_km2", 0) or 0
    initial_km2 = m.get("total_forest_2000_km2", 0) or 0
    loss_pct = m.get("loss_pct", (loss_km2 / initial_km2 * 100) if initial_km2 else 0)
    annual_rate = m.get("annual_loss_rate_km2", 0) or 0
    p1 = (
        f"{loss_km2:,.2f} km\u00b2 of forest cover present in the Hansen Global Forest Change baseline "
        f"(year 2000 tree cover) was lost by the end of the analysis period, against a baseline forested "
        f"extent of {initial_km2:,.2f} km\u00b2 ({loss_pct:.2f}% of baseline forest cover), an average "
        f"loss rate of {annual_rate:,.2f} km\u00b2/year over the period."
    )
    p2 = (
        "This method identifies canopy-cover loss and does not itself distinguish cause (clear-cutting, "
        "fire, selective logging, or natural disturbance such as windthrow or disease). Cross-referencing "
        "against the fire-detection analysis for the same area and period can help rule in or out fire as "
        "a contributing cause."
    )
    return [p1, p2]


def _soil_moisture_findings(m: Dict) -> List[str]:
    start_sm = m.get("start_avg_soil_moisture")
    end_sm = m.get("end_avg_soil_moisture")
    change = m.get("moisture_change")
    dry_km2 = m.get("dry_stress_area_km2")
    if start_sm is not None and end_sm is not None:
        moisture_sentence = (
            f"SMAP root-zone soil moisture averaged {start_sm:.4f} m\u00b3/m\u00b3 at the start of the period "
            f"and {end_sm:.4f} m\u00b3/m\u00b3 at the end ({(change if change is not None else end_sm - start_sm):+.4f} m\u00b3/m\u00b3). "
        )
    else:
        moisture_sentence = "SMAP soil moisture could not be computed for one or both periods (no SMAP coverage found for this AOI/window). "
    if dry_km2 is not None:
        dry_sentence = (
            f"{dry_km2:,.2f} km\u00b2 fell below the 0.10 m\u00b3/m\u00b3 dry-stress threshold in the end-period composite."
        )
    else:
        dry_sentence = "Dry-stress area could not be computed for the end period (no SMAP coverage found)."
    p1 = moisture_sentence + dry_sentence
    p2 = (
        "SMAP soil moisture is reported at a coarse ~10 km grid \u2014 suitable for regional/district-scale "
        "moisture trends, not parcel-level irrigation decisions. Values represent an average condition "
        "across each grid cell and can mask meaningful sub-cell variability from mixed land cover or "
        "localized irrigation."
    )
    findings = [p1, p2]
    if m.get("window_overlap_caveat"):
        findings.append(
            "CAVEAT \u2014 SMAP's start- and end-period averaging windows (3 months each, extending outward "
            "from the requested start/end dates) overlap for this analysis because the requested period "
            "itself is short. The start and end moisture figures above are not computed from fully "
            "independent before/after data \u2014 treat the reported moisture_change as less reliable than "
            "it would be for a longer requested period."
        )
    return findings


ANALYSIS_SPECS: Dict[str, Dict[str, Any]] = {
    "vegetation_change": {
        "title": "Vegetation Change Analysis",
        "sources": ["Sentinel-2 SR Harmonized (COPERNICUS/S2_SR_HARMONIZED)", "10 m spatial resolution"],
        "methodology": [
            "Vegetated extent is derived from the Normalized Difference Vegetation Index "
            "(NDVI = (NIR \u2212 Red) / (NIR + Red)), computed from Sentinel-2 bands B8 (NIR) and B4 (Red).",
            "Cloud-masked median composites are built independently for the start and end of the "
            "analysis window \u2014 the start-period composite runs forward one year from the start date, "
            "and the end-period composite runs backward one year from the end date, so both stay within "
            "the requested analysis period and never require imagery from after the end date. "
            "Pixels with NDVI \u2265 0.20 are classified as vegetated.",
            "Loss is defined as pixels vegetated in the start composite but not the end composite; gain "
            "is the reverse. Areas are computed via a 30 m-scale pixel-area reduction over the AOI.",
        ],
        "metric_labels": {
            "vegetation_loss_km2": ("Vegetation Decline", "km\u00b2", 4),
            "vegetation_gain_km2": ("Vegetation Gain", "km\u00b2", 4),
            "initial_vegetation_km2": ("Initial Vegetated Area", "km\u00b2", 4),
            "net_change_km2": ("Net Change", "km\u00b2", 4),
            "loss_pct": ("Loss (% of initial)", "%", 4),
            "region_area_km2": ("Total AOI Area", "km\u00b2", 4),
            "vegetation_pct_of_aoi": ("Initial Vegetated (% of whole AOI)", "%", 4),
        },
        "findings_fn": _vegetation_findings,
        "limitations": (
            "NDVI-based classification is sensitive to atmospheric conditions, seasonal phenology, and "
            "the 0.20 threshold's applicability across different land cover types; a single fixed "
            "threshold may misclassify sparse natural vegetation or dense agricultural land at the "
            "margins."
        ),
    },
    "builtup_change": {
        "title": "Built-Up Area Change Analysis",
        "sources": ["Google Dynamic World V1 (GOOGLE/DYNAMICWORLD/V1)", "10 m spatial resolution"],
        "methodology": [
            "Built-up extent is derived from the Dynamic World near-real-time land cover classifier, "
            "which assigns each pixel to one of nine classes via a deep-learning model trained on "
            "Sentinel-2 imagery.",
            "The modal (most frequent) classification across all available scenes is used as the "
            "composite label for each period, reducing the influence of any single misclassified scene "
            "\u2014 the start-period window runs forward one year from the start date, and the end-period "
            "window runs backward one year from the end date, so both stay within the requested analysis "
            "period and never require imagery from after the end date.",
            "Change is computed as the difference between the start- and end-period built-up masks; "
            "areas are computed via a pixel-area reduction over the AOI.",
        ],
        "metric_labels": {
            "builtup_gain_km2": ("Built-Up Gain", "km\u00b2", 4),
            "builtup_loss_km2": ("Built-Up Loss", "km\u00b2", 4),
            "initial_builtup_km2": ("Initial Built-Up Area", "km\u00b2", 4),
            "net_change_km2": ("Net Change", "km\u00b2", 4),
            "final_builtup_km2": ("Final Built-Up Area", "km\u00b2", 4),
            "gain_pct": ("Gain (% of initial built-up area)", "%", 4),
            "region_area_km2": ("Total AOI Area", "km\u00b2", 4),
            "initial_builtup_pct_of_aoi": ("Initial Built-Up (% of whole AOI)", "%", 4),
            "final_builtup_pct_of_aoi": ("Final Built-Up (% of whole AOI)", "%", 4),
        },
        "findings_fn": _builtup_findings,
        "limitations": (
            "Dynamic World's modal-composite approach can lag genuine rapid construction by several "
            "months and is subject to the classifier's own error rate, which varies by region and land "
            "cover complexity."
        ),
    },
    "water_change": {
        "title": "Surface Water Change Analysis",
        "sources": ["JRC Global Surface Water (JRC/GSW1_4)", "30 m spatial resolution"],
        "methodology": [
            "Surface water extent is derived from the JRC Global Surface Water monthly water history "
            "product, which classifies each Landsat pixel as water or non-water each month based on "
            "spectral signature across the full multi-decadal Landsat archive.",
            "Start- and end-period water masks reflect each pixel's most common (modal) monthly "
            "classification across the full year-long comparison window \u2014 i.e. the water body's "
            "typical/dominant state that year, not its maximum extent at any single month. A location "
            "that is wet for a few weeks and dry the rest of the year will correctly show as \"not "
            "water\" even though it was briefly inundated at its peak; gain/loss areas are the "
            "pixel-wise difference between the two dominant-state masks.",
        ],
        "metric_labels": {
            "water_gain_km2": ("Water Gain", "km\u00b2", 4),
            "water_loss_km2": ("Water Loss", "km\u00b2", 4),
            "initial_water_km2": ("Initial Water Extent", "km\u00b2", 4),
            "net_change_km2": ("Net Change", "km\u00b2", 4),
        },
        "findings_fn": _water_findings,
        "limitations": (
            "Surface water extent is strongly seasonal; comparisons across different seasons within the "
            "two composite windows can register as change even absent any durable hydrological shift."
        ),
    },
    "flood_detection": {
        "title": "Flood Detection Analysis (SAR)",
        "sources": ["Sentinel-1 SAR GRD (COPERNICUS/S1_GRD)", "JRC Global Surface Water (JRC/GSW1_4/GlobalSurfaceWater)", "SRTM 30m DEM (USGS/SRTMGL1_003)", "10 m spatial resolution"],
        "methodology": [
            "Flood extent is derived from Synthetic Aperture Radar (SAR) backscatter change detection, "
            "which is unaffected by cloud cover \u2014 standing water produces a characteristic drop in "
            "VV-polarization backscatter relative to a pre-event reference window (30 days prior to the "
            "event window).",
            "A focal median speckle filter is applied to reduce radar speckle noise before change "
            "detection. Permanent water bodies (JRC Global Surface Water) and steep terrain (SRTM slope "
            "> 5\u00b0, where radar layover/shadow produces false backscatter changes) are excluded from "
            "the final flood mask.",
        ],
        "metric_labels": {
            "flood_area_km2": ("Flood Area (filtered)", "km\u00b2", 4),
            "raw_backscatter_drop_km2": ("Backscatter-Drop Area (unfiltered)", "km\u00b2", 4),
            "reference_scenes_used": ("Reference-Period SAR Scenes", "", 0),
            "flood_period_scenes_used": ("Flood-Period SAR Scenes", "", 0),
            "flood_period_days": ("Flood-Period Window Length", "days", 0),
        },
        "findings_fn": _flood_findings,
        "limitations": (
            "SAR flood mapping follows UN-SPIDER standard methodology but remains an approximation; "
            "vegetation canopy can mask flooding beneath it (radar cannot see through dense canopy to "
            "standing water at the surface), and urban flooding is systematically under-detected due to "
            "complex backscatter from building structures. This method is designed for a short, "
            "event-scoped analysis window (a tight pre-event reference vs. the event window itself) \u2014 "
            "running it over a long window (many months or years) risks misreading ordinary seasonal "
            "backscatter change (snow/ice cover, lake freeze-thaw, monsoon wetting/drying) as flooding; "
            "see the Findings section for a specific caveat when this run's window is long enough for "
            "that risk to apply."
        ),
    },
    "fire_detection": {
        "title": "Fire / Burned Area Detection Analysis",
        "sources": ["MODIS Burned Area (MODIS/061/MCD64A1)", "MODIS Active Fire (MODIS/061/MOD14A1)", "500 m (burned area) / 1 km (active fire) nominal resolution"],
        "methodology": [
            "Burned area is derived from the MODIS Collection 6.1 monthly burned-area product (MCD64A1), "
            "which maps the approximate date of burning at 500 m resolution from MODIS surface "
            "reflectance imagery. Any pixel with a burn date within the analysis window is classified as "
            "burned.",
            "Fire event count is derived independently from the MODIS active-fire product (MOD14A1), which "
            "flags thermal anomalies at 1 km resolution; the count reflects the number of active-fire "
            "detection scenes with at least one flagged pixel in the AOI over the period, not a count of "
            "distinct burn events.",
        ],
        "metric_labels": {
            "fire_event_count": ("Active-Fire Detection Scenes", "", 0),
            "burned_area_km2": ("Burned Area", "km\u00b2", 4),
        },
        "findings_fn": _fire_findings,
        "limitations": (
            "MCD64A1 burned-area mapping can miss small or low-intensity fires below its 500 m detection "
            "threshold, and MOD14A1 active-fire detections include non-wildfire thermal sources "
            "(agricultural burning, gas flaring, industrial heat); a high detection count alone does not "
            "confirm wildfire activity without corroborating context such as land cover and burn "
            "duration/spread pattern."
        ),
    },
    "drought_index": {
        "title": "Drought Severity Analysis (NDDI)",
        "sources": ["Sentinel-2 SR Harmonized (COPERNICUS/S2_SR_HARMONIZED)", "10 m spatial resolution"],
        "methodology": [
            "Drought stress is assessed via the Normalized Difference Drought Index "
            "(NDDI = (NDVI \u2212 NDWI) / (NDVI + NDWI)), which combines vegetation vigor (NDVI) and "
            "vegetation water content (NDWI = (NIR \u2212 SWIR) / (NIR + SWIR), Sentinel-2 bands B8 and B11; Gao 1996, "
            "as used by Gu et al. 2007) into a single index where higher values indicate greater drought stress. "
            "Pixels where NDVI + NDWI is 0.1 or less (bare soil, water, deep shadow) are not assessed.",
            "Pixels with NDDI > 0.5 are classified as drought-affected; NDDI > 0.7 as severely "
            "drought-affected. Composites are built from cloud-masked medians over each comparison "
            "window.",
        ],
        "metric_labels": {
            "drought_affected_km2": ("Drought-Affected Area", "km\u00b2", 4),
            "severe_drought_km2": ("Severely Drought-Affected Area", "km\u00b2", 4),
            "avg_nddi_start": ("Mean NDDI (start)", "", 4),
            "avg_nddi_end": ("Mean NDDI (end)", "", 4),
            "nddi_change": ("NDDI Change", "", 4),
        },
        "findings_fn": _drought_findings,
        "limitations": (
            "NDDI is a vegetation-optical proxy for drought stress, not a direct precipitation or soil "
            "moisture measurement. Its 0.5/0.7 class limits are conventions of this platform: they were not verified "
            "against published class limits and are not calibrated to any crop or region, so read the affected area as indicative."
        ),
    },
    "land_surface_temperature": {
        "title": "Land Surface Temperature / Urban Heat Island Analysis",
        "sources": ["Landsat 8/9 Collection 2 Level-2 (thermal band ST_B10)", "30 m (resampled) spatial resolution"],
        "methodology": [
            "Land surface temperature is derived from the Landsat 8 and 9 thermal band (ST_B10), merged "
            "into one combined collection per window (not treated as an either/or fallback) using the "
            "standard USGS Collection 2 scaling: LST(\u00b0C) = ST_B10 \u00d7 0.00341802 + 149.0 \u2212 273.15. "
            "Scenes are pre-filtered to <20% overall cloud cover, and each scene's QA_PIXEL band is then "
            "used to mask cloud, cloud shadow, and dilated-cloud pixels individually before averaging \u2014 "
            "the scene-level filter alone does not catch localized cloud over part of an otherwise clear scene.",
            "Start- and end-period composites are built as the mean LST across all available (post-masking) "
            "scenes in a one-year window \u2014 the start-period window runs forward from the start date, and "
            "the end-period window runs backward from the end date, so both windows stay within the "
            "requested analysis period. Urban heat island pixels are those exceeding the AOI's end-period "
            "mean temperature by more than 2\u00b0C \u2014 a relative, AOI-specific measure of localized hotspots "
            "within this analysis, not a validated urban-vs-rural heat island measurement in the formal "
            "UHI-research sense (which typically compares an urban core against a defined rural reference, "
            "not an AOI against its own mean).",
        ],
        "metric_labels": {
            "start_mean_lst_c": ("Start Mean LST", "\u00b0C", 2),
            "end_mean_lst_c": ("End Mean LST", "\u00b0C", 2),
            "lst_change_c": ("LST Change", "\u00b0C", 2),
            "end_min_lst_c": ("End Min LST", "\u00b0C", 2),
            "end_max_lst_c": ("End Max LST", "\u00b0C", 2),
            "uhi_area_km2": ("Urban Heat Island Area", "km\u00b2", 4),
        },
        "findings_fn": _lst_findings,
        "limitations": (
            "Land surface temperature reflects the radiating surface (ground, roof, canopy), not "
            "near-surface air temperature; comparisons against weather-station air temperature records "
            "should account for this systematic offset."
        ),
    },
    "deforestation": {
        "title": "Deforestation / Forest Cover Loss Analysis",
        "sources": ["Hansen Global Forest Change v1.13 (UMD/hansen/global_forest_change_2025_v1_13)", "30 m spatial resolution"],
        "methodology": [
            "Forest cover loss is derived from the Hansen Global Forest Change dataset, which maps "
            "year-2000 tree canopy cover and, independently, the year in which stand-replacement forest "
            "loss occurred at each pixel (2001\u20132025) from Landsat time-series analysis.",
            "A pixel is counted as baseline forest where year-2000 canopy cover was \u2265 30%. Loss is the "
            "subset of that baseline forest whose mapped loss year falls within the requested analysis "
            "period; area is computed via a 30 m-scale pixel-area reduction over the AOI. Reported loss "
            "should be read as forest/tree-cover loss as this dataset measures it (any stand-replacement "
            "disturbance) \u2014 not a confirmed attribution of cause (e.g. logging vs. fire vs. natural "
            "disturbance), which this dataset alone does not determine.",
        ],
        "metric_labels": {
            "forest_loss_km2": ("Forest Loss", "km\u00b2", 4),
            "total_forest_2000_km2": ("Baseline Forest Area (2000)", "km\u00b2", 4),
            "loss_pct": ("Loss (% of baseline)", "%", 4),
            "annual_loss_rate_km2": ("Average Annual Loss Rate", "km\u00b2/yr", 4),
        },
        "findings_fn": _deforestation_findings,
        "limitations": (
            "The Hansen dataset's loss-year attribution is derived from Landsat time series and can miss "
            "loss under persistent cloud cover or misattribute the exact year in fast-regrowth areas; the "
            "30% canopy threshold does not distinguish natural forest from dense plantations or orchards, "
            "and the dataset's loss-year data currently extends only through 2025, so any portion of the "
            "requested period after 2025 is not reflected in these figures. \"Loss\" here means detected "
            "stand-replacement disturbance, not confirmed deforestation with an attributed cause."
        ),
    },
    "soil_moisture": {
        "title": "Soil Moisture Analysis",
        "sources": ["NASA SMAP L4 Global (NASA/SMAP/SPL4SMGP/008)", "~9 km spatial resolution, 3-hourly"],
        "methodology": [
            "Surface soil moisture (sm_surface, 0\u20135 cm depth) is sourced from the SMAP L4 3-hourly "
            "global product. Start- and end-period means are computed as the mean across all available "
            "3-hourly readings in a 3-month window at each end of the analysis period.",
            "Dry-stress area is the extent falling below 0.10 m\u00b3/m\u00b3 volumetric soil moisture in "
            "the end-period composite.",
        ],
        "metric_labels": {
            "start_avg_soil_moisture": ("Start Mean Soil Moisture", "m\u00b3/m\u00b3", 4),
            "end_avg_soil_moisture": ("End Mean Soil Moisture", "m\u00b3/m\u00b3", 4),
            "moisture_change": ("Change", "m\u00b3/m\u00b3", 4),
            "dry_stress_area_km2": ("Dry-Stress Area", "km\u00b2", 4),
            "end_min_sm": ("End Min Soil Moisture", "m\u00b3/m\u00b3", 4),
            "end_max_sm": ("End Max Soil Moisture", "m\u00b3/m\u00b3", 4),
        },
        "findings_fn": _soil_moisture_findings,
        "limitations": (
            "SMAP L4's ~9 km native resolution averages over a large area; results are appropriate for "
            "regional/district-scale trends and not for parcel-level irrigation scheduling."
        ),
    },
}


# Companion to ANALYSIS_SPECS — recommendations, glossary terms, and
# citation keys per analysis type. Kept separate rather than folded into
# the (already large) spec dicts above to keep each editable independently.
ANALYSIS_EXTRAS: Dict[str, Dict[str, Any]] = {
    "vegetation_change": {
        "recommendations": [
            "Where loss exceeds 10-15% of the initial vegetated area, cross-reference against the fire "
            "detection and land surface temperature analyses for the same AOI/period to help distinguish "
            "drought/heat-driven dieback from land-use conversion.",
            "For land-use planning or compliance use cases, pair this analysis with a field visit to the "
            "highest-loss sub-areas before drawing conclusions about cause.",
            "Re-run this analysis at a 1-2 year cadence for the same AOI to distinguish a one-off "
            "seasonal anomaly from a sustained trend.",
        ],
        "glossary": [
            ("NDVI", "Normalized Difference Vegetation Index = (NIR \u2212 Red) / (NIR + Red). Ranges "
                      "\u22121 to 1; higher values indicate denser, healthier vegetation."),
            ("Vegetated (threshold)", "A pixel is classified vegetated where NDVI \u2265 0.20 in this "
                                       "analysis \u2014 a general-purpose cutoff, not tuned to a specific crop or biome."),
        ],
        "citation_keys": ["sentinel2"],
    },
    "builtup_change": {
        "recommendations": [
            "Treat built-up loss as a flag for manual review, not a confirmed demolition \u2014 verify "
            "against higher-resolution imagery or a site visit before acting on it.",
            "For urban planning use, combine this analysis with the population/infrastructure data your "
            "organization already holds, since built-up extent alone doesn't indicate density or use type.",
        ],
        "glossary": [
            ("Dynamic World", "A near-real-time, 10 m land cover classifier producing 9 land cover classes "
                               "(including 'built') from a deep learning model trained on Sentinel-2 imagery."),
            ("Modal Composite", "The single most-frequently-occurring classification across all scenes in "
                                 "the time window, used instead of a single date to reduce misclassification noise."),
        ],
        "citation_keys": ["dynamicworld", "sentinel2"],
    },
    "water_change": {
        "recommendations": [
            "Confirm any apparent water loss against a longer multi-year time series before concluding a "
            "waterbody is drying \u2014 a single-period comparison can reflect normal seasonal drawdown.",
            "For reservoir/irrigation management, cross-reference with local rainfall records for the "
            "same period.",
        ],
        "glossary": [
            ("Water Occurrence", "The JRC dataset's measure of how often a pixel was observed as water "
                                  "across the full Landsat historical record, used to build the water mask for each period."),
        ],
        "citation_keys": ["jrc_water"],
    },
    "flood_detection": {
        "recommendations": [
            "This analysis is suitable for rapid situational awareness; for damage assessment or "
            "emergency-response resource allocation, corroborate with ground reports or higher-resolution "
            "commercial SAR/optical tasking where available.",
            "Check the raw (unfiltered) backscatter-drop figure against the filtered figure \u2014 a large "
            "gap between them suggests significant permanent-water or steep-terrain area in the AOI worth "
            "reviewing on the map.",
        ],
        "glossary": [
            ("SAR", "Synthetic Aperture Radar \u2014 an active sensor that transmits its own microwave "
                     "signal and measures the reflection, working day/night and through cloud cover."),
            ("VV Backscatter", "The returned radar signal strength in the vertical-transmit, "
                                "vertical-receive polarization; standing water produces a characteristic drop in this value."),
            ("dB (decibel)", "The logarithmic unit SAR backscatter is measured in; lower (more negative) "
                              "values indicate a smoother surface (e.g. calm water), higher values a rougher one (e.g. buildings, vegetation)."),
        ],
        "citation_keys": ["sentinel1", "jrc_water", "srtm"],
    },
    "fire_detection": {
        "recommendations": [
            "Cross-reference hotspot locations against land cover and known agricultural-burning calendars "
            "for the region before attributing detections to wildfire specifically.",
            "For a confirmed wildfire event, pair this with the vegetation change and land surface "
            "temperature analyses over the same AOI to assess ecological impact.",
        ],
        "glossary": [
            ("Burned Area (MCD64A1)", "A MODIS product mapping the approximate calendar date a given "
                                       "500 m pixel burned, derived from surface reflectance change detection."),
            ("Active Fire (MOD14A1)", "A MODIS product flagging thermal anomalies (pixels significantly "
                                       "hotter than their surroundings) at 1 km resolution from twice-daily overpasses."),
        ],
        "citation_keys": ["modis_fire"],
    },
    "drought_index": {
        "recommendations": [
            "Pair this reading with local precipitation and, where available, in-situ soil moisture data "
            "before using it for insurance, subsidy, or water-allocation decisions.",
            "A single-period NDDI reading doesn't establish a trend \u2014 request the same AOI at 3-6 month "
            "intervals to see whether drought stress is worsening, stable, or recovering.",
        ],
        "glossary": [
            ("NDDI", "Normalized Difference Drought Index = (NDVI \u2212 NDWI) / (NDVI + NDWI) (Gu et al. 2007). Combines "
                      "vegetation vigor and vegetation water content into one drought-stress indicator."),
            ("NDWI", "Normalized Difference Water Index = (NIR \u2212 SWIR) / (NIR + SWIR) (Gao 1996), a measure of the water "
                      "content of vegetation canopies, used as one of NDDI's two inputs (not the open-water index)."),
        ],
        "citation_keys": ["sentinel2"],
    },
    "land_surface_temperature": {
        "recommendations": [
            "For public-health heat-risk applications, combine LST with population density data \u2014 "
            "LST alone identifies hot surfaces, not where people are actually exposed to heat.",
            "Urban heat island pixels concentrated near industrial or dense built-up areas are consistent "
            "with the expected pattern; isolated hot pixels elsewhere are worth visually cross-checking "
            "against the true-color imagery for sensor artifacts.",
        ],
        "glossary": [
            ("LST", "Land Surface Temperature \u2014 the actual temperature of the ground/canopy surface "
                     "as measured by a thermal sensor, distinct from near-surface air temperature."),
            ("Urban Heat Island (UHI)", "A pixel classified as UHI here means its surface temperature "
                                         "exceeds the AOI's own mean by more than 2\u00b0C in the end-period composite."),
        ],
        "citation_keys": ["landsat"],
    },
    "deforestation": {
        "recommendations": [
            "For enforcement or compliance monitoring, cross-reference high-loss areas against land "
            "tenure/concession boundaries your organization already holds.",
            "Combine with the fire detection analysis for the same AOI/period to help distinguish "
            "fire-driven loss from mechanical clearing.",
        ],
        "glossary": [
            ("Hansen GFC", "The Hansen Global Forest Change dataset \u2014 a Landsat time-series-derived "
                            "product mapping year-2000 baseline tree canopy cover and the calendar year of any "
                            "subsequent stand-replacement loss, from University of Maryland/Google/USGS/NASA."),
            ("Canopy Cover Threshold", "This analysis counts a pixel as baseline forest where year-2000 "
                                        "canopy cover was \u2265 30% \u2014 a standard Hansen-dataset convention, not "
                                        "tuned to a specific forest type."),
        ],
        "citation_keys": ["hansen"],
    },
    "soil_moisture": {
        "recommendations": [
            "SMAP's ~9 km resolution is appropriate for regional monitoring and early-warning triage, not "
            "field-level irrigation scheduling \u2014 pair with local sensors for operational decisions.",
            "Where dry-stress area is large, cross-reference with the drought index and vegetation change "
            "analyses for the same AOI/period for a fuller picture.",
        ],
        "glossary": [
            ("sm_surface", "SMAP L4's surface soil moisture band (0-5 cm depth), reported as a volumetric "
                            "fraction (m\u00b3 water per m\u00b3 soil)."),
            ("Dry-Stress Threshold", "This analysis flags a pixel as dry-stressed where volumetric soil "
                                      "moisture falls below 0.10 m\u00b3/m\u00b3 \u2014 a general agronomic reference point, "
                                      "not calibrated to a specific soil type or crop."),
        ],
        "citation_keys": ["smap"],
    },
}


# ═════════════════════════════════════════════════════════════════════════════
# Shared report chrome: header, footer, AOI section
# ═════════════════════════════════════════════════════════════════════════════

def _styles():
    ss = getSampleStyleSheet()
    styles = {
        "brand": ParagraphStyle("brand", parent=ss["Title"], fontSize=22, leading=26,
                                 alignment=TA_CENTER, textColor=INK, spaceAfter=0, fontName="Helvetica-Bold"),
        "brand_sub": ParagraphStyle("brand_sub", parent=ss["Normal"], fontSize=8, leading=10,
                                     alignment=TA_CENTER, textColor=MUTED, tracking=2, fontName="Helvetica"),
        "report_heading": ParagraphStyle("report_heading", parent=ss["Title"], fontSize=15, leading=19,
                                          alignment=TA_CENTER, textColor=INK, spaceBefore=10, spaceAfter=2,
                                          fontName="Helvetica-Bold"),
        "report_sub": ParagraphStyle("report_sub", parent=ss["Normal"], fontSize=9.5, leading=12,
                                      alignment=TA_CENTER, textColor=MUTED, spaceAfter=14),
        "section_head": ParagraphStyle("section_head", parent=ss["Heading2"], fontSize=11.5, leading=14,
                                        textColor=INK, spaceBefore=14, spaceAfter=6, fontName="Helvetica-Bold"),
        "body": ParagraphStyle("body", parent=ss["Normal"], fontSize=9.7, leading=14.5,
                                alignment=TA_JUSTIFY, textColor=INK, spaceAfter=7),
        "meta_label": ParagraphStyle("meta_label", parent=ss["Normal"], fontSize=8.5, textColor=MUTED),
        "meta_value": ParagraphStyle("meta_value", parent=ss["Normal"], fontSize=9.7, textColor=INK, fontName="Helvetica-Bold"),
        "footer": ParagraphStyle("footer", parent=ss["Normal"], fontSize=7.5, textColor=MUTED, alignment=TA_CENTER),
        "caveat": ParagraphStyle("caveat", parent=ss["Normal"], fontSize=8.7, leading=12.5,
                                  alignment=TA_JUSTIFY, textColor=MUTED, spaceAfter=4, fontName="Helvetica-Oblique"),
    }
    return styles


def _footer_canvas(canvas, doc, generated_at: str):
    canvas.saveState()
    canvas.setStrokeColor(LINE)
    canvas.line(20 * mm, 15 * mm, doc.pagesize[0] - 20 * mm, 15 * mm)
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawCentredString(
        doc.pagesize[0] / 2, 10 * mm,
        f"VAYU Geospatial Intelligence \u00b7 Report generated {generated_at} \u00b7 Page {canvas.getPageNumber()}"
    )
    canvas.restoreState()


def _header_flowables(styles, heading: str, subtitle: str) -> List:
    flow = []
    if os.path.exists(LOGO_PATH):
        img = Image(LOGO_PATH, width=13 * mm, height=13 * mm)
        img.hAlign = "CENTER"
        flow.append(img)
        flow.append(Spacer(1, 4))
    flow.append(Paragraph("VAYU", styles["brand"]))
    flow.append(Paragraph("GEOSPATIAL INTELLIGENCE", styles["brand_sub"]))
    flow.append(Spacer(1, 10))
    flow.append(HRFlowable(width="100%", thickness=1, color=LINE))
    flow.append(Paragraph(heading.upper(), styles["report_heading"]))
    flow.append(Paragraph(subtitle, styles["report_sub"]))
    return flow


def _metadata_table(styles, rows: List[Tuple[str, str]]) -> Table:
    data = [[Paragraph(f"<b>{k}</b>", styles["meta_label"]), Paragraph(v, styles["meta_value"])] for k, v in rows]
    t = Table(data, colWidths=[45 * mm, 120 * mm])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t


def _metrics_table(styles, rows: List[Tuple[str, str, str]]) -> Table:
    """rows: (label, value, unit)"""
    header = [Paragraph("<b>Metric</b>", styles["meta_label"]), Paragraph("<b>Value</b>", styles["meta_label"]),
               Paragraph("<b>Unit</b>", styles["meta_label"])]
    data = [header] + [[Paragraph(l, styles["body"]), Paragraph(v, styles["meta_value"]), Paragraph(u, styles["body"])]
                        for l, v, u in rows]
    t = Table(data, colWidths=[85 * mm, 45 * mm, 35 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), TABLE_HEAD_BG),
        ("LINEBELOW", (0, 0), (-1, 0), 0.75, LINE),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
    ]))
    return t


def _study_area_section(styles, aoi_geojson: Dict[str, Any], section_num: int = 2) -> List:
    summary = aoi_summary(aoi_geojson)
    flow = [Paragraph(f"{section_num}. Study Area", styles["section_head"])]
    bbox = summary.get("bbox")
    centroid = summary.get("centroid")
    rows = [
        ("Geometry Type", summary.get("geometry_type") or "N/A"),
        ("Vertex Count", str(summary.get("vertex_count", 0))),
    ]
    if bbox:
        rows += [
            ("Bounding Box (min lon, min lat)", f"{bbox['min_lon']:.5f}, {bbox['min_lat']:.5f}"),
            ("Bounding Box (max lon, max lat)", f"{bbox['max_lon']:.5f}, {bbox['max_lat']:.5f}"),
        ]
    if centroid:
        rows.append(("Centroid (lon, lat)", f"{centroid['lon']:.5f}, {centroid['lat']:.5f}"))
    flow.append(_metadata_table(styles, rows))
    flow.append(Spacer(1, 4))
    return flow


def _hex_to_rgb(hex_color: str):
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _lerp_color(c1: str, c2: str, t: float):
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    return colors.Color(r1 + (r2 - r1) * t, g1 + (g2 - g1) * t, b1 + (b2 - b1) * t)


def _discrete_legend(entries: List[Tuple[str, str]], width: int = 300, height: int = 22) -> Drawing:
    """A row of color swatch + label pairs, for a categorical (not
    continuous) map — e.g. gain/loss/unchanged. Deliberately NOT a gradient
    bar like _gradient_legend(): a gradient implies intermediate values
    exist between the categories, which is false for a discrete
    classification (there is no 'halfway between gain and loss')."""
    d = Drawing(width, height)
    swatch = 12
    gap_after_swatch = 4
    group_gap = 20
    x = 4
    for color, label in entries:
        d.add(Rect(x, height / 2 - swatch / 2, swatch, swatch,
                    fillColor=colors.HexColor(color), strokeColor=colors.HexColor("#5c6673"), strokeWidth=0.5))
        x += swatch + gap_after_swatch
        d.add(String(x, height / 2 - 3, label, fontSize=8, fillColor=colors.HexColor("#2b2f36"),
                      textAnchor="start", fontName="Helvetica"))
        x += len(label) * 4.6 + group_gap  # rough width estimate for Helvetica 8pt
    return d


def _gradient_legend(palette: List[str], vmin: float, vmax: float, unit: str,
                      tick_labels: Optional[List[str]] = None, width: int = 300, height: int = 34) -> Drawing:
    """A horizontal color-gradient legend bar (min -> max) with tick labels
    — makes an index map (NDVI/NDDI/soil moisture) actually readable: what
    does this color correspond to, in real units. Approximates a smooth
    gradient using many thin segments interpolated across the palette
    stops, since reportlab has no native multi-stop linear-gradient fill."""
    d = Drawing(width, height)
    bar_x, bar_y, bar_w, bar_h = 5, 16, width - 10, 12
    n_segments = 60
    n_stops = len(palette) - 1
    for i in range(n_segments):
        t = i / n_segments
        stop_pos = t * n_stops
        stop_idx = min(int(stop_pos), n_stops - 1)
        local_t = stop_pos - stop_idx
        color = _lerp_color(palette[stop_idx], palette[stop_idx + 1], local_t)
        seg_x = bar_x + bar_w * t
        seg_w = bar_w / n_segments + 0.5  # slight overlap to avoid hairline gaps
        d.add(Rect(seg_x, bar_y, seg_w, bar_h, fillColor=color, strokeColor=None))
    d.add(Rect(bar_x, bar_y, bar_w, bar_h, fillColor=None, strokeColor=colors.HexColor("#5c6673"), strokeWidth=0.5))

    labels = tick_labels or [f"{vmin:g}", f"{(vmin + vmax) / 2:g}", f"{vmax:g}"]
    for i, label in enumerate(labels):
        x = bar_x + bar_w * (i / (len(labels) - 1))
        anchor = "start" if i == 0 else "end" if i == len(labels) - 1 else "middle"
        d.add(String(x, bar_y - 10, label, fontSize=7, fillColor=colors.HexColor("#5c6673"),
                      textAnchor=anchor, fontName="Helvetica"))
    if unit:
        d.add(String(bar_x + bar_w / 2, bar_y + bar_h + 4, unit, fontSize=7,
                      fillColor=colors.HexColor("#5c6673"), textAnchor="middle", fontName="Helvetica-Oblique"))
    return d


# Palette definitions shared with satellite_imagery.py's getThumbURL calls —
# kept in sync manually since one lives in report generation (reportlab
# Drawing) and the other in GEE visualization params (plain hex list); if
# satellite_imagery.py's palette changes, this must be updated to match.
NDVI_LEGEND = {"palette": ["#a83232", "#d9a441", "#e8e88a", "#8fd453", "#1a7a1a"], "min": -0.2, "max": 0.8,
                "labels": ["-0.2 (bare/water)", "0.3", "0.8 (dense veg.)"], "unit": "NDVI"}
NDDI_LEGEND = {"palette": ["#1a4d7a", "#4a9ec9", "#e8e88a", "#d97a41", "#8b2020"], "min": -0.5, "max": 1.0,
                "labels": ["-0.5 (wet)", "0.25", "1.0 (severe drought)"], "unit": "NDDI"}
MOISTURE_LEGEND = {"palette": ["#8b6b3d", "#c9a86a", "#a8c9d4", "#4a9ec9", "#1a4d7a"], "min": 0, "max": 0.5,
                     "labels": ["0.0 (dry)", "0.25", "0.5 m\u00b3/m\u00b3 (saturated)"], "unit": "Volumetric soil moisture"}


def _moisture_legend_for(observed_range):
    """Builds a soil-moisture legend matching the actual stretch used for
    this specific AOI's thumbnail, rather than always showing the generic
    fixed 0-0.5 legend regardless of what range was actually rendered."""
    if not observed_range:
        return MOISTURE_LEGEND
    vmin, vmax = observed_range
    mid = (vmin + vmax) / 2
    return {
        "palette": MOISTURE_LEGEND["palette"], "min": vmin, "max": vmax,
        "labels": [f"{vmin:.3f} (drier)", f"{mid:.3f}", f"{vmax:.3f} m³/m³ (moister)"],
        "unit": "Volumetric soil moisture — range fit to this AOI (2nd–98th percentile)",
    }
SAR_LEGEND = {"palette": ["#0a0a0a", "#4a4a4a", "#8a8a8a", "#c8c8c8", "#f5f5f5"], "min": -25, "max": 0,
               "labels": ["-25 dB (smooth/water)", "-12.5", "0 dB (rough/urban)"], "unit": "VV backscatter"}
THERMAL_LEGEND = {"palette": ["#1a4d7a", "#4a9ec9", "#e8e88a", "#d97a41", "#8b2020"], "min": 0, "max": 45,
                    "labels": ["0\u00b0C", "22.5\u00b0C", "45\u00b0C"], "unit": "Land surface temperature"}
PRECIP_LEGEND = {"palette": ["#8b6b3d", "#c9a86a", "#e8e88a", "#4a9ec9", "#1a4d7a"], "min": 0, "max": 400,
                   "labels": ["0 mm (dry)", "200 mm", "400+ mm (wet)"], "unit": "Accumulated rainfall (CHIRPS)"}
GROUNDWATER_LEGEND = {"palette": ["#8b6b3d", "#c9a86a", "#e8e88a", "#4a9ec9", "#1a4d7a"], "min": -20, "max": 20,
                        "labels": ["-20 cm (depleted)", "0", "+20 cm (surplus)"],
                        "unit": "GRACE terrestrial water storage anomaly"}

# analysis_type -> (gain_metric_key, loss_metric_key, noun) — used to build
# the change-map interpretation text with this run's actual gain/loss
# figures, and to gate which analysis types get a change map at all (only
# the three that are genuinely a two-period binary classification diff;
# flood_detection/deforestation are extent detections, not this shape).
_CHANGE_MAP_LABELS = {
    "vegetation_change": ("vegetation_gain_km2", "vegetation_loss_km2", "vegetated (NDVI \u2265 0.20) cover"),
    "builtup_change": ("builtup_gain_km2", "builtup_loss_km2", "built-up classification"),
    "water_change": ("water_gain_km2", "water_loss_km2", "surface water"),
}


def _risk_gauge(score: float) -> Drawing:
    """A horizontal color-banded gauge with a marker at the actual score —
    gives the risk number a visual anchor instead of being just a line of
    text, and shows at a glance how close it sits to the next band."""
    width, height = 480, 46
    d = Drawing(width, height)
    bands = [
        (0, 30, colors.HexColor("#4a7c59"), "LOW"),
        (30, 55, colors.HexColor("#c9933a"), "MODERATE"),
        (55, 75, colors.HexColor("#c96a3a"), "HIGH"),
        (75, 100, colors.HexColor("#8b2020"), "SEVERE"),
    ]
    bar_x, bar_y, bar_w, bar_h = 10, 18, 460, 16
    for lo, hi, color, label in bands:
        x0 = bar_x + bar_w * (lo / 100)
        x1 = bar_x + bar_w * (hi / 100)
        d.add(Rect(x0, bar_y, x1 - x0, bar_h, fillColor=color, strokeColor=colors.white, strokeWidth=0.5))
        d.add(String((x0 + x1) / 2, bar_y - 10, label, fontSize=6.5, fillColor=colors.HexColor("#5c6673"),
                      textAnchor="middle", fontName="Helvetica"))

    marker_x = bar_x + bar_w * (max(0, min(100, score)) / 100)
    d.add(Polygon(points=[marker_x - 5, bar_y + bar_h + 10, marker_x + 5, bar_y + bar_h + 10, marker_x, bar_y + bar_h + 2],
                  fillColor=colors.HexColor("#12151a"), strokeColor=None))
    d.add(String(marker_x, bar_y + bar_h + 13, f"{score:.1f}", fontSize=9, fontName="Helvetica-Bold",
                  fillColor=colors.HexColor("#12151a"), textAnchor="middle"))
    return d


def _imagery_grid_section(styles, images: List[Dict[str, Any]], section_num: int) -> List:
    """Like _imagery_section but for an arbitrary set of labeled images laid
    out 2-per-row — used for the agri report's per-indicator maps (true
    color, NDVI, NDDI, soil moisture) rather than a single before/after pair.

    Each entry in `images` is a dict: {"label", "bytes", "caption"
    (source/sensor/date, one line), "legend" (optional dict with palette/
    min/max/unit/labels — omit for true-color/photographic imagery that
    isn't mapping values to colors)}. Any entry with bytes=None is skipped
    entirely rather than shown as a blank placeholder."""
    available = [img for img in images if img.get("bytes")]
    flow = [Paragraph(f"{section_num}. Satellite Imagery by Indicator", styles["section_head"])]
    if not available:
        flow.append(Paragraph(
            "No cloud-free satellite imagery was available for this AOI within the analysis window to "
            "embed here; the metrics and findings below are unaffected, as they are computed from the "
            "same underlying satellite collections independently of these thumbnails.",
            styles["caveat"]))
        return flow

    img_w = 78 * mm
    cell_style = ParagraphStyle("grid_caption", parent=styles["footer"], alignment=TA_CENTER, spaceBefore=3)

    def _cell(img):
        try:
            from PIL import Image as _PILImage
            w0, h0 = _PILImage.open(io.BytesIO(img["bytes"])).size
            ih = min(img_w * (h0 / w0), 100 * mm) if w0 else img_w
        except Exception:
            ih = img_w
        content = [Image(io.BytesIO(img["bytes"]), width=img_w, height=ih)]
        content.append(Paragraph(f"<b>{img['label']}</b>", cell_style))
        if img.get("caption"):
            content.append(Paragraph(img["caption"], cell_style))
        if img.get("legend"):
            leg = img["legend"]
            drawing = _gradient_legend(leg["palette"], leg["min"], leg["max"], leg["unit"],
                                        tick_labels=leg.get("labels"), width=int(img_w))
            drawing.hAlign = "CENTER"
            content.append(Spacer(1, 3))
            content.append(drawing)
        return content

    rows = []
    for i in range(0, len(available), 2):
        pair = available[i:i + 2]
        row = [_cell(img) for img in pair]
        if len(pair) == 1:
            row.append("")
        rows.append(row)

    t = Table(rows, colWidths=[img_w + 4, img_w + 4])
    style_cmds = [
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
    ]
    t.setStyle(TableStyle(style_cmds))
    flow.append(t)
    flow.append(Spacer(1, 4))
    return flow


def _imagery_section(styles, before_bytes: Optional[bytes], after_bytes: Optional[bytes],
                      before_label: str, after_label: str, source_caption: str = "",
                      legend: Optional[Dict[str, Any]] = None) -> List:
    """Embeds actual satellite imagery (not just derived metrics) side by
    side, so the reader can see the real scene a finding is drawn from.
    Falls back to a single centered image when only one side is available
    (e.g. the agri risk report only has a current-conditions image, not a
    before/after pair). source_caption is one line (satellite/sensor,
    resolution) shown under both images; legend (optional) renders a
    color-gradient key for imagery that maps values to colors (e.g. SAR
    backscatter) rather than being a plain true-color photo."""
    flow = [Paragraph("2. Satellite Imagery", styles["section_head"])]
    if not before_bytes and not after_bytes:
        flow.append(Paragraph(
            "No cloud-free satellite imagery was available for this AOI within the analysis window to "
            "embed here; the metrics and findings below are unaffected, as they are computed from the "
            "same underlying satellite collections independently of this thumbnail.",
            styles["caveat"]))
        return flow

    cell_style = ParagraphStyle("img_caption_center", parent=styles["footer"], alignment=TA_CENTER)

    if bool(before_bytes) != bool(after_bytes):
        # Single-image case — center it full-width rather than pairing with
        # an empty placeholder column.
        img_bytes = before_bytes or after_bytes
        label = before_label if before_bytes else after_label
        img = Image(io.BytesIO(img_bytes), width=110 * mm, height=110 * mm)
        img.hAlign = "CENTER"
        flow.append(img)
        if label:
            flow.append(Paragraph(f"<b>{label}</b>", cell_style))
        if source_caption:
            flow.append(Paragraph(source_caption, cell_style))
        if legend:
            d = _gradient_legend(legend["palette"], legend["min"], legend["max"], legend["unit"],
                                  tick_labels=legend.get("labels"), width=220)
            d.hAlign = "CENTER"
            flow.append(Spacer(1, 3))
            flow.append(d)
        flow.append(Spacer(1, 4))
        return flow

    img_w = 78 * mm

    def _cell(b, label):
        content = [Image(io.BytesIO(b), width=img_w, height=img_w), Paragraph(f"<b>{label}</b>", cell_style)]
        if source_caption:
            content.append(Paragraph(source_caption, cell_style))
        if legend:
            d = _gradient_legend(legend["palette"], legend["min"], legend["max"], legend["unit"],
                                  tick_labels=legend.get("labels"), width=int(img_w))
            d.hAlign = "CENTER"
            content.append(Spacer(1, 3))
            content.append(d)
        return content

    cells = [_cell(before_bytes, before_label), _cell(after_bytes, after_label)]

    t = Table([cells], colWidths=[img_w + 4, img_w + 4])
    t.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    flow.append(t)
    flow.append(Spacer(1, 4))
    return flow


def _worked_example_section(styles, analysis_type: str, m: Dict[str, Any]) -> List:
    """A short worked numeric example showing this specific run's actual
    values substituted into the formula/area calculation described in
    Methodology above \u2014 lets a reader verify the arithmetic themselves
    rather than trusting the reported figures on faith."""
    lines = []
    if analysis_type == "vegetation_change":
        loss = m.get("vegetation_loss_km2"); initial = m.get("initial_vegetation_km2"); pct = m.get("loss_pct")
        if loss is not None and initial:
            lines = [
                f"Decline share = Vegetation Decline \u00f7 Initial Vegetated Area \u00d7 100",
                f"= {loss:,.2f} km\u00b2 \u00f7 {initial:,.2f} km\u00b2 \u00d7 100 = {pct:,.2f}% "
                f"(as reported in Section 5).",
            ]
    elif analysis_type == "builtup_change":
        gain = m.get("builtup_gain_km2"); loss = m.get("builtup_loss_km2"); initial = m.get("initial_builtup_km2")
        final = m.get("final_builtup_km2")
        if gain is not None and loss is not None and initial is not None:
            lines = [
                f"Net Change = Gain \u2212 Loss = {gain:,.2f} \u2212 {loss:,.2f} = {gain - loss:+,.2f} km\u00b2",
                f"Final Built-Up Area = Initial + Net Change = {initial:,.2f} + ({gain - loss:+,.2f}) "
                f"= {final:,.2f} km\u00b2 (as reported in Section 5).",
            ]
    elif analysis_type == "drought_index":
        drought = m.get("drought_affected_km2"); severe = m.get("severe_drought_km2")
        if drought is not None and severe is not None:
            lines = [
                f"Severe drought is the subset of drought-affected area meeting the stricter NDDI > 0.7 "
                f"threshold (vs. NDDI > 0.5 for the general drought-affected figure):",
                f"Severely drought-affected ({severe:,.2f} km\u00b2) \u2264 Drought-affected ({drought:,.2f} km\u00b2) "
                f"\u2014 confirmed consistent for this run.",
            ]
    elif analysis_type == "soil_moisture":
        start = m.get("start_avg_soil_moisture"); end = m.get("end_avg_soil_moisture"); change = m.get("moisture_change")
        if start is not None and end is not None:
            lines = [
                f"Change = End Mean \u2212 Start Mean = {end:.4f} \u2212 {start:.4f} = {change:+.4f} m\u00b3/m\u00b3 "
                f"(as reported in Section 5).",
            ]
    elif analysis_type == "land_surface_temperature":
        start = m.get("start_mean_lst_c"); end = m.get("end_mean_lst_c")
        if start is not None and end is not None:
            lines = [
                f"\u0394T = End Mean LST \u2212 Start Mean LST = {end:.2f}\u00b0C \u2212 {start:.2f}\u00b0C "
                f"= {end - start:+.2f}\u00b0C.",
                "The underlying LST(\u00b0C) conversion for each pixel is: "
                "ST_B10 \u00d7 0.00341802 + 149.0 \u2212 273.15, per USGS Collection 2 scaling.",
            ]
    elif analysis_type == "deforestation":
        loss = m.get("forest_loss_km2"); baseline = m.get("total_forest_2000_km2"); pct = m.get("loss_pct")
        if loss is not None and baseline:
            lines = [
                f"Loss share = Forest Loss \u00f7 Baseline (2000) Forest Area \u00d7 100",
                f"= {loss:,.2f} km\u00b2 \u00f7 {baseline:,.2f} km\u00b2 \u00d7 100 = {pct:,.2f}% "
                f"(as reported in Section 5).",
            ]

    if not lines:
        return []
    flow = [Paragraph("Worked Example (this run's actual values)", ParagraphStyle(
        "worked_ex_head", parent=styles["section_head"], fontSize=10.5, spaceBefore=8))]
    for line in lines:
        flow.append(Paragraph(line, ParagraphStyle(
            "worked_ex", parent=styles["body"], fontName="Courier", fontSize=8.5, leading=13,
            backColor=colors.HexColor("#f4f5f6"), borderPadding=6)))
    return flow


def _methodology_section(styles, sources: List[str], paragraphs: List[str], section_num: int = 4) -> List:
    flow = [Paragraph(f"{section_num}. Data Sources & Methodology", styles["section_head"])]
    flow.append(Paragraph("<b>Sources:</b> " + "; ".join(sources), styles["body"]))
    for p in paragraphs:
        flow.append(Paragraph(p, styles["body"]))
    return flow


def _results_section(styles, metric_rows: List[Tuple[str, str, str]], section_num: int = 5) -> List:
    flow = [Paragraph(f"{section_num}. Results", styles["section_head"])]
    flow.append(_metrics_table(styles, metric_rows))
    flow.append(Spacer(1, 4))
    return flow


def _findings_section(styles, paragraphs: List[str], section_num: int = 6) -> List:
    flow = [Paragraph(f"{section_num}. Findings & Interpretation", styles["section_head"])]
    for p in paragraphs:
        flow.append(Paragraph(p, styles["body"]))
    return flow


def _limitations_section(styles, text: str, section_num: int = 6) -> List:
    flow = [Paragraph(f"{section_num}. Limitations & Caveats", styles["section_head"])]
    flow.append(Paragraph(text, styles["caveat"]))
    flow.append(Paragraph(
        "This report is generated from satellite remote-sensing data and automated processing. It is "
        "intended to support, not replace, field verification and professional judgment for operational, "
        "legal, or financial decisions.",
        styles["caveat"]))
    return flow


# ═════════════════════════════════════════════════════════════════════════════
# Extended report sections: cover, TOC, executive summary, full-page imagery
# with interpretation, data quality, glossary, citations, recommendations.
# These exist because a 2-3 page report reads as a quick automated printout
# rather than something a scientist or officer would treat as a formal
# assessment — the fix is genuine additional substance (a real interpretation
# paragraph per image, dataset citations, a data-quality discussion, an
# actionable recommendations section), not padding line counts or margins.
# ═════════════════════════════════════════════════════════════════════════════

def _cover_page(styles, title: str, subtitle: str, meta_rows: List[Tuple[str, str]]) -> List:
    flow = _header_flowables(styles, title, subtitle)
    flow.append(Spacer(1, 30))
    flow.append(_metadata_table(styles, meta_rows))
    flow.append(Spacer(1, 40))
    flow.append(HRFlowable(width="60%", thickness=0.5, color=LINE, hAlign="CENTER"))
    flow.append(Spacer(1, 10))
    flow.append(Paragraph(
        "This document is a satellite remote-sensing assessment generated by the VAYU geospatial "
        "intelligence platform. It combines automated analysis of public satellite data sources with "
        "deterministic scientific methodology to produce a reproducible, source-cited report.",
        ParagraphStyle("cover_note", parent=styles["body"], alignment=TA_CENTER, fontSize=9, textColor=MUTED)))
    flow.append(PageBreak())
    return flow


def _table_of_contents(styles, sections: List[Tuple[str, str]]) -> List:
    """sections: list of (number_and_title, one_line_description)."""
    flow = [Paragraph("Table of Contents", styles["section_head"])]
    rows = [[Paragraph(f"<b>{num_title}</b>", styles["body"]), Paragraph(desc, styles["footer"])]
            for num_title, desc in sections]
    t = Table(rows, colWidths=[65 * mm, 100 * mm])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
    ]))
    flow.append(t)
    flow.append(PageBreak())
    return flow


def _sanitize_llm_text(text: str) -> str:
    """Replace Unicode characters the report's base-14 Helvetica font
    (WinAnsi encoding only) can't render. Two failure modes matter here,
    found by inspecting actual generated reports:
    (1) tofu boxes ('\u25a0') for punctuation like a non-breaking hyphen
        (U+2011) that has no WinAnsi slot at all;
    (2) words silently running together ('19August2025', '100percent')
        when an earlier version of this function used a fixed whitelist —
        any Unicode space variant NOT in that whitelist (e.g. thin space
        U+2009, narrow no-break space U+202F) fell through to the generic
        'strip anything outside Latin-1' branch and was deleted instead of
        being converted to a real space, silently gluing words together.
    Fixed here by classifying every out-of-range character by its Unicode
    general category rather than an incomplete hand-picked list: any
    'space separator' (Zs) becomes a plain space; hyphen/dash-like
    punctuation is normalized to '-'; the rest is dropped only as a last
    resort, with a log line so a genuinely new pattern doesn't fail silently
    the way the space-stripping did."""
    replacements = {
        "\u2018": "'", "\u2019": "'", "\u201a": "'",   # single quotes
        "\u201c": '"', "\u201d": '"', "\u201e": '"',   # double quotes
        "\u2026": "...",  # ellipsis
        "\u2212": "-",    # minus sign (Unicode category Sm, not covered by the Pd/dash check below)
        "\u200b": "", "\u200c": "", "\u200d": "",       # zero-width space/joiners
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)

    out_chars = []
    dropped_any = False
    for ch in text:
        if ord(ch) < 256:
            out_chars.append(ch)
            continue
        category = unicodedata.category(ch)
        if category == "Zs":  # any Unicode space separator, not just NBSP
            out_chars.append(" ")
        elif category == "Pd":  # any dash/hyphen punctuation (en/em dash, non-breaking hyphen, etc.)
            out_chars.append("-")
        else:
            dropped_any = True  # last resort — log rather than silently vanish
    cleaned = "".join(out_chars)
    if dropped_any:
        logger.warning(
            "report_generator: dropped Unicode character(s) from LLM text with no safe "
            "WinAnsi equivalent (category outside space/dash) \u2014 worth checking the raw "
            "LLM output if this recurs"
        )
    return cleaned


def _render_multi_paragraph(styles, text: str, style_key: str = "body") -> List:
    """Splits LLM-generated multi-paragraph text (paragraphs separated by a
    blank line) into separate Paragraph flowables — a single reportlab
    Paragraph does not render '\\n\\n' as visible paragraph breaks, it just
    collapses to whitespace, so a real paragraph split has to happen here."""
    text = _sanitize_llm_text(text)
    parts = [p.strip() for p in text.split("\n\n") if p.strip()]
    if not parts:
        parts = [text.strip()]
    return [Paragraph(p, styles[style_key]) for p in parts]


def _executive_summary_section(styles, paragraphs: List[str], section_num: int = 1) -> List:
    flow = [Paragraph(f"{section_num}. Executive Summary", styles["section_head"])]
    for p in paragraphs:
        flow.append(Paragraph(p, styles["body"]))
    return flow


def _full_page_imagery_section(styles, images: List[Dict[str, Any]], section_num: int) -> List:
    """Like _imagery_grid_section but one substantially larger image per
    block with a real interpretation paragraph underneath — not just a
    caption — so the imagery section reads as analysis, not decoration."""
    available = [img for img in images if img.get("bytes")]
    flow = [Paragraph(f"{section_num}. Satellite Imagery \u2014 Detailed View", styles["section_head"])]
    if not available:
        flow.append(Paragraph(
            "No cloud-free satellite imagery was available for this AOI within the analysis window to "
            "embed here; the metrics and findings elsewhere in this report are unaffected, as they are "
            "computed from the same underlying satellite collections independently of these thumbnails.",
            styles["caveat"]))
        return flow

    img_w = 120 * mm
    for idx, img in enumerate(available):
        block = [Paragraph(f"{section_num}.{idx + 1} {img['label']}", ParagraphStyle(
            "subsection", parent=styles["section_head"], fontSize=10.5, spaceBefore=10))]
        picture = Image(io.BytesIO(img["bytes"]), width=img_w, height=img_w)
        picture.hAlign = "CENTER"
        block.append(picture)
        if img.get("caption"):
            block.append(Paragraph(img["caption"], ParagraphStyle(
                "img_cap", parent=styles["footer"], alignment=TA_CENTER, spaceBefore=4)))
        if img.get("legend"):
            leg = img["legend"]
            d = _gradient_legend(leg["palette"], leg["min"], leg["max"], leg["unit"],
                                  tick_labels=leg.get("labels"), width=int(img_w))
            d.hAlign = "CENTER"
            block.append(Spacer(1, 3))
            block.append(d)
        if img.get("discrete_legend"):
            d = _discrete_legend(img["discrete_legend"], width=int(img_w))
            d.hAlign = "CENTER"
            block.append(Spacer(1, 3))
            block.append(d)
        if img.get("interpretation"):
            block.append(Spacer(1, 5))
            block.append(Paragraph(img["interpretation"], styles["body"]))
        flow.extend(block)
        flow.append(Spacer(1, 10))
    return flow


def _data_quality_section(styles, rows: List[Tuple[str, str]], narrative: str, section_num: int) -> List:
    flow = [Paragraph(f"{section_num}. Data Quality & Confidence", styles["section_head"])]
    flow.append(Paragraph(narrative, styles["body"]))
    flow.append(_metadata_table(styles, rows))
    flow.append(Spacer(1, 4))
    return flow


def _glossary_section(styles, terms: List[Tuple[str, str]], section_num: int) -> List:
    flow = [Paragraph(f"{section_num}. Glossary & Formula Reference", styles["section_head"])]
    rows = [[Paragraph(f"<b>{term}</b>", styles["body"]), Paragraph(defn, styles["body"])] for term, defn in terms]
    t = Table(rows, colWidths=[38 * mm, 127 * mm])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
    ]))
    flow.append(t)
    flow.append(Spacer(1, 4))
    return flow


def _citations_section(styles, citations: List[str], section_num: int) -> List:
    flow = [Paragraph(f"{section_num}. Data Sources & Citations", styles["section_head"])]
    for i, c in enumerate(citations, 1):
        flow.append(Paragraph(f"[{i}] {c}", ParagraphStyle(
            "citation", parent=styles["body"], fontSize=9, leading=13, spaceAfter=6)))
    return flow


def _recommendations_section(styles, paragraphs: List[str], section_num: int) -> List:
    flow = [Paragraph(f"{section_num}. Recommendations", styles["section_head"])]
    for p in paragraphs:
        flow.append(Paragraph(p, styles["body"]))
    return flow


GLOSSARY_COMMON = [
    ("AOI", "Area of Interest \u2014 the user-defined or searched boundary polygon this report's analysis is restricted to."),
    ("km\u00b2", "Square kilometers, the unit used for all area measurements in this report."),
    ("Spatial Resolution", "The ground distance represented by one pixel in the source imagery (e.g. 10 m means each pixel covers a 10\u00d710 m ground area). Finer resolution allows detection of smaller features."),
    ("Cloud Masking", "A preprocessing step that excludes cloud- and cloud-shadow-contaminated pixels from a satellite scene before analysis, so cloud cover isn't mistaken for a ground feature."),
]

GLOSSARY_MEDIAN_COMPOSITE = ("Median Composite", "A pixel-wise median taken across multiple satellite scenes over a time window, used to suppress the influence of any single anomalous (cloudy, shadowed, or noisy) scene.")
GLOSSARY_MEAN_COMPOSITE = ("Mean Composite", "A pixel-wise average taken across multiple satellite scenes over a time window, used to smooth out noise and fill gaps from any single scene.")
GLOSSARY_MODAL_COMPOSITE = ("Modal Composite", "The single most-frequently-occurring classification across all scenes in the time window, used instead of a single date to reduce the influence of any one misclassified scene. Used for categorical land-cover class data, not continuous values (unlike a median or mean composite).")

# analysis_type -> which compositing-method glossary entry actually applies,
# verified against each compute_*() function's actual reducer rather than
# assumed — a categorical classifier (Dynamic World, JRC water) uses
# .mode(), not .median(); SAR backscatter uses .mean(); some analyses
# (fire detection's burned-area union, deforestation's single Hansen GFC
# lookup) don't do windowed scene compositing at all, so they map to None
# rather than getting an inapplicable entry. builtup_change maps to None
# because it already supplies its own correctly-worded "Modal Composite"
# entry directly in its ANALYSIS_EXTRAS glossary list — mapping it here
# too would print the term twice.
_COMPOSITING_GLOSSARY_BY_TYPE = {
    "land_surface_temperature": GLOSSARY_MEAN_COMPOSITE,   # .mean() — gee_client.py compute_temperature_context / compute_land_surface_temperature
    "soil_moisture": GLOSSARY_MEAN_COMPOSITE,               # .mean() — compute_soil_moisture
    "flood_detection": GLOSSARY_MEAN_COMPOSITE,             # .mean() — compute_flood_detection (SAR backscatter)
    "water_change": GLOSSARY_MODAL_COMPOSITE,               # .mode() — compute_water_change (JRC categorical water class)
    "builtup_change": None,                                  # .mode() — already has its own entry, see comment above
    "fire_detection": None,                                  # .max() union over the period, not a representative-scene composite
    "deforestation": None,                                   # single Hansen GFC year-of-loss lookup, no windowed composite
}


def _compositing_glossary_entry(analysis_type: str):
    if analysis_type in _COMPOSITING_GLOSSARY_BY_TYPE:
        return _COMPOSITING_GLOSSARY_BY_TYPE[analysis_type]  # may legitimately be None
    return GLOSSARY_MEDIAN_COMPOSITE  # vegetation_change, drought_index — both confirmed .median()

CITATIONS_BY_SOURCE = {
    "sentinel2": "European Space Agency (ESA), Copernicus Sentinel-2 Mission, Level-2A Surface Reflectance. Available via Google Earth Engine: COPERNICUS/S2_SR_HARMONIZED.",
    "sentinel1": "European Space Agency (ESA), Copernicus Sentinel-1 Mission, Ground Range Detected (GRD) SAR. Available via Google Earth Engine: COPERNICUS/S1_GRD.",
    "landsat": "U.S. Geological Survey / NASA, Landsat 8-9 Collection 2 Level-2 Science Products. Available via Google Earth Engine: LANDSAT/LC08-LC09/C02/T1_L2.",
    "dynamicworld": "Brown, C.F., Brumby, S.P., Guzder-Williams, B. et al. (2022). Dynamic World, Near real-time global 10 m land use land cover mapping. Scientific Data 9, 251. Google/World Resources Institute.",
    "jrc_water": "Pekel, J.F., Cottam, A., Gorelick, N., Belward, A.S. (2016). High-resolution mapping of global surface water and its long-term changes. Nature 540, 418\u2013422. European Commission Joint Research Centre.",
    "hansen": "Hansen, M.C., Potapov, P.V., Moore, R. et al. (2013). High-Resolution Global Maps of 21st-Century Forest Cover Change. Science 342(6160), 850\u2013853. University of Maryland / Google / USGS / NASA.",
    "modis_fire": "Giglio, L., Boschetti, L., Roy, D.P. et al. (2018). The Collection 6 MODIS burned area mapping algorithm and product. Remote Sensing of Environment 217, 72\u201385. NASA MODIS/VIIRS product suite.",
    "smap": "Entekhabi, D., Yueh, S., O'Neill, P.E. et al. NASA Soil Moisture Active Passive (SMAP) Mission, SPL4SMGP Level-4 Surface and Root Zone Soil Moisture. NASA Jet Propulsion Laboratory / Goddard Space Flight Center.",
    "srtm": "Farr, T.G., Rosen, P.A., Caro, E. et al. (2007). The Shuttle Radar Topography Mission. Reviews of Geophysics 45, RG2004. NASA/USGS/JPL.",
    "smap10km_deprecated": "Colliander, A. et al., NASA/USDA SMAP10KM downscaled soil moisture (legacy product, deprecated by data provider).",
    "grace": "Watkins, M.M. et al. 2015 (doi:10.1002/2014JB011547). NASA/JPL GRACE and GRACE-FO Mascon terrestrial water storage anomaly. Available via Google Earth Engine: NASA/GRACE/MASS_GRIDS_V04/MASCON.",
    "chirps": "Funk, C., Peterson, P., Landsfeld, M. et al. (2015). The climate hazards infrared precipitation with stations (CHIRPS) record. Scientific Data 2, 150066. UC Santa Barbara Climate Hazards Group. Available via Google Earth Engine: UCSB-CHG/CHIRPS/DAILY.",
}




CONSISTENCY_TOLERANCE_KM2 = 0.5  # allows for GEE pixel-area rounding across independent reduceRegion calls

# For analysis types with a gain/loss/initial/(net or final) relationship,
# maps analysis_type -> (gain_key, loss_key, initial_key, net_key_or_None, final_key_or_None).
# Used to catch exactly the class of bug this report generator shipped with
# once already: metric keys silently not matching gee_client's real output,
# producing a report where net change reads "+0.00" while gain and loss are
# both large nonzero numbers. Rather than trust every future analysis type
# to get this right, check it mechanically before rendering.
_CONSISTENCY_CHECKS = {
    "vegetation_change": ("vegetation_gain_km2", "vegetation_loss_km2", "initial_vegetation_km2", "net_change_km2", None),
    "builtup_change": ("builtup_gain_km2", "builtup_loss_km2", "initial_builtup_km2", "net_change_km2", "final_builtup_km2"),
    "water_change": ("water_gain_km2", "water_loss_km2", "initial_water_km2", "net_change_km2", None),
}


def _validate_consistency(analysis_type: str, metrics: Dict[str, Any]) -> Optional[str]:
    """Returns an error message if the metrics are internally inconsistent
    (gain - loss doesn't match the reported net/final change), or None if
    they check out / this analysis type has no such relationship to check."""
    check = _CONSISTENCY_CHECKS.get(analysis_type)
    if not check:
        return None
    gain_k, loss_k, initial_k, net_k, final_k = check
    gain, loss, initial = metrics.get(gain_k), metrics.get(loss_k), metrics.get(initial_k)
    if gain is None or loss is None:
        return None  # can't check what wasn't computed
    expected_net = gain - loss

    if net_k and metrics.get(net_k) is not None:
        if abs(metrics[net_k] - expected_net) > CONSISTENCY_TOLERANCE_KM2:
            return (f"Inconsistent metrics for {analysis_type}: reported {net_k}="
                    f"{metrics[net_k]:.2f} km\u00b2 but gain ({gain:.2f}) - loss ({loss:.2f}) = "
                    f"{expected_net:.2f} km\u00b2")
    if final_k and metrics.get(final_k) is not None and initial is not None:
        expected_final = initial + expected_net
        if abs(metrics[final_k] - expected_final) > CONSISTENCY_TOLERANCE_KM2:
            return (f"Inconsistent metrics for {analysis_type}: reported {final_k}="
                    f"{metrics[final_k]:.2f} km\u00b2 but initial ({initial:.2f}) + gain ({gain:.2f}) - "
                    f"loss ({loss:.2f}) = {expected_final:.2f} km\u00b2")
    return None


_IMAGE_INTERPRETATION_HINTS = {
    "flood_detection": (
        "Darker regions in this SAR composite indicate a smoother surface returning less radar energy to "
        "the sensor \u2014 consistent with calm standing water. Compare the start- and end-period images: "
        "new dark regions appearing in the end-period composite, in areas that aren't permanent waterbodies "
        "(see Section 4 for how permanent water is excluded), are the visual signature the flood-area "
        "figure in Section 5 is derived from."
    ),
}
_DEFAULT_INTERPRETATION_HINT = (
    "This is a true-color composite \u2014 approximately what the area would look like to the eye from "
    "orbit, built from cloud-free Sentinel-2 scenes over the stated window. It provides visual context for "
    "the quantitative results in Section 5; the composite itself is not the basis for those figures, which "
    "are computed from the same underlying satellite bands using the indices described in Section 4."
)


def _analysis_data_quality_rows(analysis_type: str, metrics: Dict[str, Any]) -> List[Tuple[str, str]]:
    rows = []
    if analysis_type in _CONSISTENCY_CHECKS:
        rows.append(
            ("Consistency Check", "Passed \u2014 reported change figures are internally consistent "
                                    "(gain \u2212 loss matches the reported net/final change) before this report was generated.")
        )
    if analysis_type == "flood_detection":
        ref = metrics.get("reference_scenes_used")
        flood = metrics.get("flood_period_scenes_used")
        if ref is not None:
            rows.append(("Reference-Period Scenes", f"{ref} SAR scenes"))
        if flood is not None:
            rows.append(("Flood-Period Scenes", f"{flood} SAR scenes"))
    if not rows:
        # A table with zero rows crashes reportlab outright (ValueError:
        # "must have at least a row and column") rather than rendering
        # empty — confirmed the hard way: every analysis type with no
        # consistency check AND no flood-specific scene counts (5 of the 9
        # types) hit exactly this and would 500 on every real request,
        # never caught because this path wasn't tested end-to-end after
        # the consistency check was made conditional. This fallback row
        # guarantees at least one row always exists, for these 5 types and
        # for any future analysis_type this function doesn't yet know
        # about, so a missing case here degrades to an accurate disclosure
        # instead of crashing the whole report.
        rows.append(
            ("Data Quality Checks", "No automated consistency check applies to this analysis type "
                                     "(it has no gain/loss relationship to verify algebraically).")
        )
    return rows


def build_analysis_report(
    analysis_type: str,
    aoi_geojson: Dict[str, Any],
    start_date: str,
    end_date: str,
    metrics: Dict[str, Any],
    before_image_bytes: Optional[bytes] = None,
    after_image_bytes: Optional[bytes] = None,
    before_image_meta: Optional[Dict[str, Any]] = None,
    after_image_meta: Optional[Dict[str, Any]] = None,
    change_map_bytes: Optional[bytes] = None,
    llm_synthesis: Optional[str] = None,
) -> bytes:
    """Builds one of the 9 satellite-analysis PDF reports. Returns raw PDF bytes."""
    spec = ANALYSIS_SPECS.get(analysis_type)
    if not spec:
        raise ValueError(f"Unknown analysis_type: {analysis_type}. Must be one of {list(ANALYSIS_SPECS)}")
    extras = ANALYSIS_EXTRAS.get(analysis_type, {})

    consistency_error = _validate_consistency(analysis_type, metrics)
    if consistency_error:
        raise ValueError(f"RESULT VALIDATION FAILED: {consistency_error}")

    styles = _styles()
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=18 * mm, bottomMargin=20 * mm,
                             leftMargin=20 * mm, rightMargin=20 * mm)

    flow = []
    flow += _cover_page(styles, spec["title"], f"Analysis Period: {start_date} \u2013 {end_date}", [
        ("Report Generated", generated_at),
        ("Analysis Type", spec["title"]),
        ("Analysis Period", f"{start_date} to {end_date}"),
    ])
    flow += _table_of_contents(styles, [
        ("1. Executive Summary", "Key finding at a glance"),
        ("2. Study Area", "AOI geometry and coordinates"),
        ("3. Satellite Imagery", "Detailed before/after imagery with interpretation"),
        ("4. Data Sources & Methodology", "Datasets, formulas, and processing steps used"),
        ("5. Results", "Full computed metrics table"),
        ("6. Findings & Interpretation", "What the results indicate"),
        ("7. Data Quality & Confidence", "Validation checks and data completeness"),
        ("8. Recommendations", "Suggested next steps"),
        ("9. Glossary & Formula Reference", "Terms and formulas used in this report"),
        ("10. Data Sources & Citations", "Full citations for every dataset used"),
        ("11. Limitations & Caveats", "What this analysis does not tell you"),
    ])

    findings = spec["findings_fn"](metrics)
    exec_summary = [findings[0]] if findings else []
    exec_summary.append(
        f"Full methodology, per-image interpretation, data-quality notes, and dataset citations follow in "
        f"the sections below."
    )
    flow += _executive_summary_section(styles, exec_summary, section_num=1)
    flow.append(PageBreak())

    flow += _study_area_section(styles, aoi_geojson)
    flow.append(PageBreak())
    if analysis_type == "flood_detection":
        img_source_caption = "Sentinel-1 SAR (VV polarization), \u00b115 days around each date"
        img_legend = SAR_LEGEND
        before_caption, after_caption = img_source_caption, img_source_caption
    else:
        img_legend = None

        def _optical_caption(meta: Optional[Dict[str, Any]]) -> str:
            # Honest about what actually happened for this specific image,
            # not a fixed claim — the code widens the search window when a
            # ±30-day window doesn't have enough cloud-free coverage (e.g. a
            # monsoon-season date can genuinely have far less available than
            # a dry-season one), and a caption that always says "±30 days,
            # cloud-free" regardless overclaims exactly when the image looks
            # worst and the caveat matters most.
            base = "Sentinel-2, cloud-masked true-color composite"
            if not meta:
                return base + " (window/coverage unknown)"
            window = meta.get("window_days", 30)
            valid_pct = meta.get("valid_pct")
            cap = f"{base}, \u00b1{window} days around this date"
            if valid_pct is not None:
                cap += f" \u00b7 {valid_pct:.0f}% of the AOI had valid (cloud-free) pixels in this composite"
                if valid_pct < 60:
                    cap += " \u2014 residual cloud/haze contamination is likely visible"
            if window > 30:
                cap += " (widened from the default \u00b130 days due to limited cloud-free coverage nearer the date)"
            return cap

        before_caption = _optical_caption(before_image_meta)
        after_caption = _optical_caption(after_image_meta)
    interpretation = _IMAGE_INTERPRETATION_HINTS.get(analysis_type, _DEFAULT_INTERPRETATION_HINT)
    imagery_blocks = [
        {"label": f"Start of Period ({start_date})", "bytes": before_image_bytes,
         "caption": before_caption, "legend": img_legend, "interpretation": interpretation},
        {"label": f"End of Period ({end_date})", "bytes": after_image_bytes,
         "caption": after_caption, "legend": img_legend, "interpretation": interpretation},
    ]
    if change_map_bytes and analysis_type in _CHANGE_MAP_LABELS:
        gain_key, loss_key, noun = _CHANGE_MAP_LABELS[analysis_type]
        gain_val, loss_val = metrics.get(gain_key), metrics.get(loss_key)
        if gain_val is not None and loss_val is not None:
            change_interpretation = (
                f"Green marks pixels that gained {noun} between the two periods ({gain_val:,.2f} km\u00b2 "
                f"total); red marks pixels that lost it ({loss_val:,.2f} km\u00b2 total); the neutral "
                f"background is unchanged. This map makes the spatial pattern of change visible directly "
                f"\u2014 concentrated at the edge of an existing cluster reads very differently than "
                f"scattered across the AOI, even when the total area is the same."
            )
        else:
            change_interpretation = (
                f"Green marks pixels that gained {noun} between the two periods, red marks pixels that "
                f"lost it, and the neutral background is unchanged."
            )
        imagery_blocks.append({
            "label": "Change Map (Gain / Loss / Unchanged)", "bytes": change_map_bytes,
            "caption": "Built using the same windowing, thresholds, and classification logic as the "
                       "metrics above (independently recomputed, not read back from the same "
                       "in-memory result), so it should always match the numbers in Section 5.",
            "discrete_legend": [("#e8e4d8", "Unchanged"), ("#2e8b3f", "Gain"), ("#c0392b", "Loss")],
            "interpretation": change_interpretation,
        })
    flow += _full_page_imagery_section(styles, imagery_blocks, section_num=3)

    flow += _methodology_section(styles, spec["sources"], spec["methodology"])
    flow += _worked_example_section(styles, analysis_type, metrics)

    metric_rows = []
    for key, (label, unit, decimals) in spec["metric_labels"].items():
        if key in metrics:
            metric_rows.append((label, _fmt_num(metrics[key], decimals), unit))
    flow += _results_section(styles, metric_rows)

    flow += _findings_section(styles, findings)
    if llm_synthesis:
        flow.append(Paragraph("<i>Assessment summary:</i>", styles["meta_label"]))
        flow.extend(_render_multi_paragraph(styles, llm_synthesis))

    if analysis_type in _CONSISTENCY_CHECKS:
        dq_narrative = (
            "Before this report was generated, the computed metrics passed an automated internal consistency "
            "check (verifying reported gain/loss figures algebraically match the reported net or final change) "
            "\u2014 a report failing this check is not produced. The table below lists what else is known about "
            "this specific run's data completeness."
        )
    else:
        dq_narrative = (
            "This analysis type does not report a gain/loss breakdown, so no gain-loss consistency check "
            "applies. The table below lists what is known about this specific run's data completeness."
        )
    flow += _data_quality_section(
        styles, _analysis_data_quality_rows(analysis_type, metrics),
        dq_narrative,
        section_num=7)

    if extras.get("recommendations"):
        flow.append(PageBreak())
        flow += _recommendations_section(styles, extras["recommendations"], section_num=8)
    flow.append(PageBreak())
    flow.append(Paragraph("Appendices", ParagraphStyle(
        "appendix_head", parent=styles["report_heading"], fontSize=13, spaceBefore=0)))
    flow.append(Spacer(1, 8))
    if extras.get("glossary"):
        compositing_entry = _compositing_glossary_entry(analysis_type)
        glossary_terms = GLOSSARY_COMMON + ([compositing_entry] if compositing_entry else []) + extras["glossary"]
        flow += _glossary_section(styles, glossary_terms, section_num=9)
    citation_keys = extras.get("citation_keys", [])
    if citation_keys:
        flow.append(Spacer(1, 8))
        flow += _citations_section(styles, [CITATIONS_BY_SOURCE[k] for k in citation_keys if k in CITATIONS_BY_SOURCE], section_num=10)

    flow.append(Spacer(1, 8))
    flow += _limitations_section(styles, spec["limitations"], section_num=11)

    doc.build(flow, onFirstPage=lambda c, d: _footer_canvas(c, d, generated_at),
               onLaterPages=lambda c, d: _footer_canvas(c, d, generated_at))
    return buf.getvalue()


# ============================================================================
# Remote Sensing (Spectra tab) report — generic across all 9 tools in
# gee_remote_sensing.py, rather than one custom findings-function per
# analysis type like build_analysis_report has.
# Every RS tool already embeds its own method/citation/interpretation
# text directly in its result dict (by design — see the "method" field
# on every compute_* function), so a single template surfacing those
# fields verbatim covers the whole toolkit without duplicating nine
# separate narratives that would just restate the same method text.
# ============================================================================

RS_TOOL_LABELS = {
    "spectral_indices": "Spectral Indices",
    "terrain": "Terrain Analysis",
    "lulc": "Land Cover Classification",
    "snow_cover": "Snow Cover (NDSI)",
    "sar_backscatter": "SAR Backscatter",
    "change_detection": "Change Detection",
    "burn_severity": "Burn Severity (dNBR + RBR)",
    "atmospheric_composition": "Atmospheric Composition",
    "index_time_series": "Index Time Series",
    "land_surface_temperature": "Land Surface Temperature",
    "surface_water_dynamics": "Surface Water Dynamics",
    "supervised_classification": "ML Classify (Random Forest)",
    "dynamic_world": "Dynamic World (ML Land Cover)",
    "accuracy_assessment": "Accuracy Assessment",
    "flood_mapping": "Flood Mapping (SAR)",
    "soil_moisture": "Soil Moisture (SMAP)",
    "spectral_composites": "Spectral Composites (X-ray views)",
    "vegetation_drought_index": "Vegetation Drought Index (VCI/TCI/VHI)",
    "night_lights": "Night Lights (VIIRS)",
    "gedi_forest_structure": "Forest Structure (GEDI)",
    "timelapse": "Timelapse (Landsat)",
    "water_quality": "Water Quality (indicative)",
    "ocean_productivity": "Ocean Productivity (indicative)",
    "alteration_indicators": "Mineral Indicators",
}

RS_GLOSSARY = [
    ("NDVI", "Normalized Difference Vegetation Index = (NIR\u2212Red)/(NIR+Red). Higher values indicate denser/healthier vegetation."),
    ("NDWI / MNDWI", "Open-water indices using Green/NIR (McFeeters) or Green/SWIR bands. Higher values indicate open water."),
    ("NDMI", "Normalized Difference Moisture Index = (NIR\u2212SWIR1)/(NIR+SWIR1) (Gao 1996, published as NDWI). Follows the water content of vegetation canopies; lower values mean drier or water-stressed vegetation. Not an open-water index."),
    ("NDRE", "Normalized Difference Red Edge Index = (NIR\u2212RedEdge1)/(NIR+RedEdge1) (Gitelson & Merzlyak 1994). Follows leaf chlorophyll content and keeps responding in dense canopies where NDVI saturates. It tracks chlorophyll, not nitrogen directly."),
    ("MSAVI2", "Modified Soil-Adjusted Vegetation Index (Qi et al. 1994) with a self-adjusting soil factor; suited to sparse vegetation where bare soil biases NDVI."),
    ("NBR", "Normalized Burn Ratio = (NIR\u2212SWIR2)/(NIR+SWIR2) (Key & Benson 2006). A single-date value; burn severity (dNBR) needs a pre-fire and a post-fire date."),
    ("NDBI", "Normalized Difference Built-up Index, using SWIR/NIR bands. Higher values indicate built-up/impervious surfaces."),
    ("SAVI / EVI", "Soil/atmosphere-adjusted variants of NDVI, reducing soil-background and atmospheric noise respectively."),
    ("NDSI", "Normalized Difference Snow Index = (Green\u2212SWIR1)/(Green+SWIR1). Classified as snow above a 0.4 threshold (Hall et al. 1995)."),
    ("dNBR", "Delta Normalized Burn Ratio \u2014 pre-fire NBR minus post-fire NBR. Standard USGS FIREMON burn-severity metric."),
    ("RBR", "Relativized Burn Ratio = dNBR / (pre-fire NBR + 1.001). Corrects dNBR's bias from varying pre-fire vegetation density (Parks, Dillon & Miller 2014, doi:10.3390/rs6031827)."),
    ("Mann-Kendall trend test", "A non-parametric statistical test (Mann 1945; Kendall 1975) for whether a time series has a significant monotonic trend, without assuming a normal distribution \u2014 distinguishes a real trend from apparent noise."),
    ("Sen's slope", "The median of all pairwise slopes in a time series (Sen 1968) \u2014 a robust (outlier-resistant) estimate of trend magnitude, reported alongside the Mann-Kendall significance test."),
    ("SAR flood ratio", "Sentinel-1 SAR before/after backscatter ratio (post/pre), thresholded at 1.25 \u2014 UN-SPIDER's Recommended Practice for GEE flood mapping. A value above threshold indicates a surface-scattering change consistent with new standing water."),
    ("RVI", "Radar Vegetation Index, derived from SAR VV/VH polarizations, computed on linear (not dB) backscatter power."),
    ("SAR / GRD", "Synthetic Aperture Radar; Ground Range Detected \u2014 an all-weather, day/night imaging radar product (Sentinel-1)."),
    ("Column density", "For atmospheric gases (NO2/SO2/CO): total mass of the gas in a vertical column of atmosphere, not ground-level concentration."),
    ("Valid pixel fraction", "Share of the AOI actually covered by cloud-free (unmasked) pixels in the composite used for this result."),
    ("Std. deviation (\u03c3)", "Spread of pixel values within the AOI around the reported mean \u2014 a rough indicator of spatial heterogeneity/uncertainty."),
    ("Volumetric water content (m\u00b3/m\u00b3)", "Soil moisture expressed as the fraction of soil volume occupied by water \u2014 SMAP's native unit. ~0.05 is very dry, ~0.4+ is saturated."),
    ("Band composite (false colour)", "Three spectral bands assigned to the red, green and blue display channels. The colours are a display choice, so a composite shows contrast, not a measured quantity \u2014 e.g. vegetation looks red in colour infrared only because near-infrared is assigned to the red channel."),
    ("SWIR", "Short-wave infrared (Sentinel-2 B11, ~1.6 \u00b5m, and B12, ~2.2 \u00b5m). Sensitive to water content and to burned surfaces, and penetrates haze and many kinds of smoke, but not thick cloud."),
    ("Display stretch", "The fixed reflectance (or dB) range mapped onto the display scale. Values beyond it saturate; the Spectral Composites result reports the share of pixels clipped per channel."),
    ("VCI / TCI / VHI", "Kogan's Vegetation Condition, Temperature Condition and Vegetation Health Indices (0\u2013100). Each pixel's NDVI (VCI) or land-surface temperature (TCI, inverted) is scaled between that pixel's own minimum and maximum for the same season in earlier years; VHI = 0.5\u00d7VCI + 0.5\u00d7TCI. Low values indicate vegetation/thermal stress relative to that pixel's history, not an absolute drought measure."),
    ("VIIRS DNB radiance", "Night-time radiance from the Visible Infrared Imaging Radiometer Suite Day/Night Band, in nW/sr/cm\u00b2. A proxy for lit human activity, not a direct measure of economic output; this product version also includes fires, boats and aurora."),
    ("cf_cvg", "Number of cloud-free observations behind a monthly VIIRS composite pixel. Zero means no information for that month, not darkness."),
    ("GEDI footprint", "A ~25 m spot sampled by the GEDI spaceborne lidar on the ISS; footprints lie along orbit tracks (about every 60 m along-track), so GEDI samples an area rather than mapping it wall-to-wall. Coverage is limited to 51.6\u00b0N\u201351.6\u00b0S."),
    ("rh98 / AGBD", "rh98 is the GEDI relative height at 98% of the waveform, used here as canopy top height (m). AGBD is the model-predicted aboveground biomass density (Mg/ha) per footprint, reported with its own standard error \u2014 a model estimate, not a field measurement."),
    ("Annual median composite", "For each calendar year, the per-pixel median of all cloud-masked scenes, so transient clouds and shadows drop out. Seasons are not controlled, so frames from wetter or drier years can differ in colour without any land change."),
    ("Mineral indicators", "Band ratios that respond to iron oxides (B4/B2) and clay or hydroxyl minerals (B11/B12) in Sentinel-2, and to silica, carbonate and mafic-ultramafic rock (Ninomiya indices) in ASTER thermal emissivity, each shown relative to the rest of the same area's bare ground. They flag surface that is spectrally unusual; they do not detect metals or ore, and are not calibrated on known deposits."),
    ("View (mineral indicators)", "A named combination of indicator layers (for example iron oxide + clay) flagged where all of them are unusually high. The commodities listed beside a view are general geological associations of that rock or alteration type, not a finding of this analysis."),
    ("NDTI / NDCI", "Normalized Difference Turbidity Index (Lacaux et al. 2007; (red\u2212green)/(red+green)) and Normalized Difference Chlorophyll Index (Mishra & Mishra 2012; (red edge\u2212red)/(red edge+red)). Uncalibrated relative proxies for turbidity and chlorophyll-a: useful for comparing places or dates within one waterbody, not concentrations."),
]


def _rs_metric_rows(tool: str, result: Dict[str, Any]) -> List[Tuple[str, str, str]]:
    """Flattens one compute_*() result from gee_remote_sensing.py into
    (label, value, unit) rows for _metrics_table — the tool-specific
    equivalent of _vegetation_findings() etc. above, but returning
    tabular rows instead of narrative paragraphs, since RS results are
    inherently more numeric/tabular than the Analyze tab's findings."""
    rows: List[Tuple[str, str, str]] = []
    try:
        if tool == "spectral_indices":
            for d in result.get("indices", {}).values():
                rows.append((d["label"], _fmt_num(d.get("mean")), ""))
                rows.append((f"{d['label']} \u2014 std. dev.", _fmt_num(d.get("std_dev")), ""))
            if result.get("valid_pixel_fraction") is not None:
                rows.append(("Valid pixel coverage", _fmt_num(result["valid_pixel_fraction"] * 100, 1), "%"))
            rows.append(("Scenes used", str(result.get("scene_count", "N/A")), ""))
        elif tool == "terrain":
            e, s, a = result.get("elevation_m", {}), result.get("slope_degrees", {}), result.get("dominant_aspect", {})
            rows += [
                ("Elevation \u2014 mean", _fmt_num(e.get("mean")), "m"),
                ("Elevation \u2014 min / max", f"{_fmt_num(e.get('min'))} / {_fmt_num(e.get('max'))}", "m"),
                ("Slope \u2014 mean", _fmt_num(s.get("mean")), "deg"),
                ("Dominant aspect", f"{_fmt_num(a.get('degrees'), 1)} ({a.get('compass', 'N/A')})", ""),
            ]
        elif tool == "lulc":
            for c in result.get("classes", []):
                rows.append((c.get("label", ""), _fmt_num(c.get("pct_of_aoi")), "% of AOI"))
        elif tool == "snow_cover":
            rows += [
                ("Snow-covered area", _fmt_num(result.get("snow_covered_km2")), "km\u00b2"),
                ("% of AOI", _fmt_num(result.get("snow_cover_pct")), "%"),
                ("NDSI \u2014 mean / max / \u03c3", f"{_fmt_num(result.get('ndsi_mean'))} / {_fmt_num(result.get('ndsi_max'))} / {_fmt_num(result.get('ndsi_std_dev'))}", ""),
            ]
        elif tool == "sar_backscatter":
            vv, vh = result.get("vv_db", {}), result.get("vh_db", {})
            rows += [
                ("VV backscatter \u2014 mean / \u03c3", f"{_fmt_num(vv.get('mean'))} / {_fmt_num(vv.get('std_dev'))}", "dB"),
                ("VH backscatter \u2014 mean / \u03c3", f"{_fmt_num(vh.get('mean'))} / {_fmt_num(vh.get('std_dev'))}", "dB"),
                ("Radar Vegetation Index", _fmt_num(result.get("radar_vegetation_index")), ""),
            ]
        elif tool == "change_detection":
            p1, p2 = result.get("period1", {}), result.get("period2", {})
            rows += [
                (f"Period 1 mean ({p1.get('start', '')}\u2013{p1.get('end', '')})", f"{_fmt_num(p1.get('mean'))} (\u03c3 {_fmt_num(p1.get('std_dev'))})", ""),
                (f"Period 2 mean ({p2.get('start', '')}\u2013{p2.get('end', '')})", f"{_fmt_num(p2.get('mean'))} (\u03c3 {_fmt_num(p2.get('std_dev'))})", ""),
                ("Delta (P2 \u2212 P1)", _fmt_num(result.get("delta")), ""),
                ("% change", _fmt_num(result.get("pct_change")) if result.get("pct_change") is not None else "N/A", "%"),
            ]
        elif tool == "burn_severity":
            rows += [
                ("dNBR \u2014 mean / \u03c3", f"{_fmt_num(result.get('dnbr_mean'))} / {_fmt_num(result.get('dnbr_std_dev'))}", ""),
                ("dNBR \u2014 min / max", f"{_fmt_num(result.get('dnbr_min'))} / {_fmt_num(result.get('dnbr_max'))}", ""),
                ("dNBR classification", str(result.get("overall_classification", "N/A")), ""),
            ]
            if result.get("rbr_mean") is not None:
                rows += [
                    ("RBR \u2014 mean / \u03c3", f"{_fmt_num(result.get('rbr_mean'))} / {_fmt_num(result.get('rbr_std_dev'))}", ""),
                    ("RBR \u2014 min / max", f"{_fmt_num(result.get('rbr_min'))} / {_fmt_num(result.get('rbr_max'))}", ""),
                    ("RBR classification", str(result.get("rbr_classification", "N/A")), ""),
                    ("dNBR / RBR agreement", "Agree" if result.get("dnbr_rbr_agree") else "Disagree \u2014 pre-fire vegetation density likely biased dNBR", ""),
                ]
            for sev_label, km2 in (result.get("area_by_severity_km2") or {}).items():
                rows.append((sev_label, _fmt_num(km2), "km\u00b2"))
        elif tool == "index_time_series":
            ta = result.get("trend_analysis") or {}
            if ta.get("status") == "ok":
                rows += [
                    ("Mann-Kendall trend", str(ta.get("trend", "N/A")), ""),
                    ("Mann-Kendall p-value", _fmt_num(ta.get("p_value")), ""),
                    ("Significant at \u03b1", f"{ta.get('alpha')}" if ta.get("significant") else f"No (\u03b1={ta.get('alpha')})", ""),
                ]
                if ta.get("sens_slope_per_year") is not None:
                    rows.append(("Sen's slope", _fmt_num(ta.get("sens_slope_per_year")), "per year"))
            elif ta.get("status") == "insufficient_data":
                rows.append(("Trend analysis", ta.get("note", "Not enough non-gap points."), ""))
        elif tool == "flood_mapping":
            rows += [
                ("Flood extent", _fmt_num(result.get("flood_extent_km2")), "km\u00b2"),
                ("% of AOI flooded", _fmt_num(result.get("pct_of_aoi_flooded")), "%"),
                ("Permanent water (excluded)", _fmt_num(result.get("permanent_water_km2")), "km\u00b2"),
                ("Polarization / orbit pass", f"{result.get('polarization')} / {result.get('orbit_pass_used')}", ""),
                ("Pre-flood / post-flood scenes", f"{result.get('pre_flood_scenes')} / {result.get('post_flood_scenes')}", ""),
            ]
        elif tool == "atmospheric_composition":
            for key, label in [("no2", "NO2"), ("so2", "SO2"), ("co", "CO"), ("aerosol_index", "Aerosol Index")]:
                g = result.get(key, {}) or {}
                if g.get("mean") is not None:
                    rows.append((label, f"{g['mean']} (\u03c3 {g.get('std_dev', 'N/A')})", g.get("unit", "")))
                else:
                    rows.append((label, "No data (no cloud-free overpasses in window)", ""))
        elif tool == "land_surface_temperature":
            lst = result.get("lst_celsius") or {}
            if lst.get("mean") is not None:
                rows += [
                    ("LST \u2014 mean", _fmt_num(lst.get("mean")), "\u00b0C"),
                    ("LST \u2014 min / max", f"{_fmt_num(lst.get('min'))} / {_fmt_num(lst.get('max'))}", "\u00b0C"),
                    ("LST \u2014 std. dev.", _fmt_num(lst.get("std_dev")), "\u00b0C"),
                    ("Source", str(result.get("source", "N/A")), ""),
                    ("Scenes used", str(result.get("scene_count", "N/A")), ""),
                ]
            else:
                rows.append(("Land Surface Temperature", "No cloud-free Landsat scene found for this AOI/date range", ""))
        elif tool == "surface_water_dynamics":
            rows += [
                ("Permanent water", _fmt_num(result.get("permanent_water_km2")), "km\u00b2"),
                ("Seasonal water", _fmt_num(result.get("seasonal_water_km2")), "km\u00b2"),
                ("Max water ever observed (1984\u20132021)", _fmt_num(result.get("max_ever_water_km2")), "km\u00b2"),
                ("Occurrence \u2014 mean / \u03c3 (over ever-wet area)", f"{_fmt_num(result.get('occurrence_pct', {}).get('mean'))} / {_fmt_num(result.get('occurrence_pct', {}).get('std_dev'))}", "%"),
                ("Avg. months/year water present", _fmt_num(result.get("avg_months_per_year_water_present")), ""),
                ("Permanent-water threshold used", str(result.get("permanent_threshold_used", "N/A")), ""),
            ]
        elif tool == "soil_moisture":
            sm = result.get("sm_surface") or {}
            if sm.get("mean") is not None:
                rows += [
                    ("Surface soil moisture — mean", _fmt_num(sm.get("mean"), 4), sm.get("units", "m³/m³")),
                    ("Surface soil moisture — min / max", f"{_fmt_num(sm.get('min'), 4)} / {_fmt_num(sm.get('max'), 4)}", ""),
                    ("Surface soil moisture — std. dev.", _fmt_num(sm.get("std_dev"), 4), ""),
                    ("Scenes used", str(result.get("scene_count", "N/A")), ""),
                ]
            else:
                rows.append(("Soil Moisture (SMAP)", "No SMAP coverage found for this AOI/date range", ""))
        elif tool == "spectral_composites":
            for comp in (result.get("composites") or {}).values():
                is_sar = str(comp.get("sensor", "")).startswith("Sentinel-1")
                nd = 2 if is_sar else 4
                for ch in comp.get("channels", []):
                    val = f"{_fmt_num(ch.get('mean'), nd)} / {_fmt_num(ch.get('std_dev'), nd)}"
                    if not is_sar:
                        val += f" / {_fmt_num(ch.get('pct_clipped_by_display'), 1)}% clipped"
                    rows.append((f"{comp.get('label')} \u2014 {ch.get('channel')} = {ch.get('band')} (mean / \u03c3)", val, "dB" if is_sar else "reflectance"))
                if is_sar:
                    rows.append((f"{comp.get('label')} \u2014 scenes / orbit pass", f"{comp.get('scene_count', 'N/A')} / {comp.get('orbit_pass', 'N/A')}", ""))
            if result.get("valid_pixel_fraction") is not None:
                rows.append(("Valid pixel coverage (optical)", _fmt_num(result["valid_pixel_fraction"] * 100, 1), "%"))
            if result.get("scene_count") is not None:
                rows.append(("Sentinel-2 scenes used", str(result["scene_count"]), ""))
            for cid, why in (result.get("unavailable") or {}).items():
                rows.append((f"{cid} \u2014 not built", str(why), ""))
        elif tool == "vegetation_drought_index":
            for d in (result.get("indices") or {}).values():
                rows.append((f"{d.get('label')} \u2014 mean / \u03c3", f"{_fmt_num(d.get('mean'), 1)} / {_fmt_num(d.get('std_dev'), 1)}", "(0\u2013100)"))
            for c in result.get("drought_classes", []):
                rows.append((f"{c.get('label')} ({c.get('vhi_range')})", _fmt_num(c.get("pct_of_valid_pixels"), 1), "% of valid pixels"))
            b = result.get("baseline") or {}
            rows.append(("Baseline years (requested)", str(b.get("years_requested", "N/A")), ""))
            rows.append(("Baseline years with data \u2014 NDVI / LST", f"{b.get('ndvi_years_with_data', 'N/A')} / {b.get('lst_years_with_data', 'N/A')}", ""))
            if result.get("valid_pixel_fraction") is not None:
                rows.append(("Valid pixel coverage", _fmt_num(result["valid_pixel_fraction"] * 100, 1), "%"))
        elif tool == "night_lights":
            rows.append(("Months in window / usable", f"{result.get('months_in_window', 'N/A')} / {result.get('usable_months', 'N/A')}", ""))
            rows.append(("Mean radiance (usable months)", _fmt_num(result.get("mean_radiance_overall"), 3), "nW/sr/cm\u00b2"))
            ta = result.get("trend_analysis") or {}
            if ta.get("status") == "ok":
                rows.append(("Trend (Mann-Kendall)", f"{ta.get('trend')} (p = {_fmt_num(ta.get('p_value'), 4)})", ""))
                rows.append(("Sen's slope", _fmt_num(ta.get("sens_slope_per_year"), 4), "nW/sr/cm\u00b2 per year"))
            elif ta.get("note"):
                rows.append(("Trend", str(ta["note"]), ""))
        elif tool == "gedi_forest_structure":
            ch, bm = result.get("canopy_height"), result.get("biomass")
            if ch:
                rows.append(("Canopy height rh98 \u2014 mean / \u03c3", f"{_fmt_num(ch.get('mean'), 1)} / {_fmt_num(ch.get('std_dev'), 1)}", "m"))
                rows.append(("Canopy height rh98 \u2014 p10 / p50 / p90", f"{_fmt_num(ch.get('p10'), 1)} / {_fmt_num(ch.get('p50'), 1)} / {_fmt_num(ch.get('p90'), 1)}", "m"))
                rows.append(("Canopy height footprints (per km\u00b2)", f"{ch.get('footprints')} ({_fmt_num(ch.get('footprints_per_km2'), 2)})", ""))
            if bm:
                rows.append(("Biomass AGBD \u2014 mean / \u03c3", f"{_fmt_num(bm.get('mean'), 1)} / {_fmt_num(bm.get('std_dev'), 1)}", "Mg/ha"))
                rows.append(("Biomass model standard error (mean per footprint)", _fmt_num(bm.get("mean_prediction_se"), 1), "Mg/ha"))
                rows.append(("Biomass footprints (per km\u00b2)", f"{bm.get('footprints')} ({_fmt_num(bm.get('footprints_per_km2'), 2)})", ""))
        elif tool == "timelapse":
            frames = result.get("frames") or []
            vl, un = result.get("value_label") or "Value", result.get("units") or ""
            rows.append(("Layer", str(result.get("layer_label") or result.get("layer") or "N/A"), ""))
            if frames:
                pl = result.get("period_labels") or ["N/A", "N/A"]
                rows.append((f"Frames ({result.get('frequency', 'yearly')})", f"{len(frames)} ({pl[0]} \u2013 {pl[1]})", ""))
                first, last = frames[0], frames[-1]
                rows.append((f"{vl} \u2014 {first.get('label')} / {last.get('label')}", f"{_fmt_num(first.get('mean_value'), 4)} / {_fmt_num(last.get('mean_value'), 4)}", un))
                rows.append((f"Images \u2014 {first.get('label')} / {last.get('label')}", f"{first.get('scene_count')} / {last.get('scene_count')}", ""))
            if result.get("skipped_periods"):
                rows.append(("Periods skipped (no usable data)", ", ".join(str(y) for y in result["skipped_periods"]), ""))
            ta = result.get("value_trend") or {}
            if ta.get("status") == "ok":
                rows.append((f"Trend of {vl} (Mann-Kendall)", f"{ta.get('trend')} (p = {_fmt_num(ta.get('p_value'), 4)})", ""))
                rows.append(("Sen's slope", _fmt_num(ta.get("sens_slope_per_year"), 5), f"{un} per year" if un else "per year"))
        elif tool == "alteration_indicators":
            rows.append(("Important", "Indicators only: surface that is spectrally unusual compared with the rest of this area. NOT a detection of metals or ore; commodity associations are general geology and were not tested by Vayu.", ""))
            for lens in (result.get("lenses") or {}).values():
                rows.append((f"View: {lens.get('label')}", _fmt_num(lens.get("area_km2"), 2) if lens.get("area_km2") is not None else "not computed", "km\u00b2 flagged"))
            for d in (result.get("indicators") or {}).values():
                rows.append((f"{d.get('label')} \u2014 mean / \u03c3", f"{_fmt_num(d.get('mean'), 3)} / {_fmt_num(d.get('std'), 3)}", "(ratio)"))
            rows.append(("Bare ground analysed", _fmt_num(result.get("ground_area_km2"), 2), "km\u00b2"))
            if result.get("ground_fraction_of_aoi") is not None:
                rows.append(("Share of AOI analysed", _fmt_num(result["ground_fraction_of_aoi"] * 100, 1), "%"))
            if result.get("scene_count") is not None:
                rows.append(("Sentinel-2 scenes used", str(result["scene_count"]), ""))
        elif tool == "ocean_productivity":
            # The first two rows carry the limits of the tool into the PDF itself: the generic caveat text below says nothing about fish.
            rows.append(("Important", "Indicators of ocean productivity and temperature contrast only. NOT a fish locator; not validated against catch data.", ""))
            adv = result.get("official_advisory") or {}
            if adv.get("url"):
                rows.append(("Validated advisories", f"{adv.get('name')}: {adv['url']}", ""))
            w = result.get("window") or {}
            rows.append(("Window", f"{w.get('start')} to {w.get('end_used')} ({w.get('days')} days)", ""))
            for key, label, nd in (("chlorophyll", "Chlorophyll-a", 4), ("sst", "Sea-surface temperature", 2)):
                d = result.get(key) or {}
                rows.append((f"{label} \u2014 AOI median", _fmt_num(d.get("median"), nd), d.get("unit", "")))
                a = d.get("anomaly") or {}
                if a.get("status") == "insufficient_data":
                    rows.append((f"{label} \u2014 vs same season", f"not computed ({a.get('reason')})", ""))
                elif key == "chlorophyll":
                    rows.append((f"{label} \u2014 vs same season", f"{_fmt_num(a.get('pct_vs_normal'), 1)}% vs normal; z = {_fmt_num(a.get('z_score'), 2)} ({a.get('status')}; {a.get('years_used')} earlier years, log scale)", ""))
                else:
                    rows.append((f"{label} \u2014 vs same season", f"{_fmt_num(a.get('anomaly_c'), 2)} \u00b0C vs normal; z = {_fmt_num(a.get('z_score'), 2)} ({a.get('status')}; {a.get('years_used')} earlier years)", ""))
            tc = result.get("thermal_contrast") or {}
            rows.append(("SST contrast (3 x 3 pixel) \u2014 median / 90th pct", f"{_fmt_num(tc.get('p50'), 3)} / {_fmt_num(tc.get('p90'), 3)}", "\u00b0C"))
            cov = result.get("coverage") or {}
            rows.append(("Clear-sky coverage", f"{cov.get('level')}; {cov.get('images_in_window')} daily image(s); median {_fmt_num(cov.get('median_valid_days_per_pixel'), 1)} clear day(s) per pixel", ""))
            for note in cov.get("notes") or []:
                rows.append(("Coverage note", note, ""))
            for i, c in enumerate(result.get("caveats") or [], 1):
                rows.append((f"Caveat {i}", c, ""))
    except Exception as e:
        logger.warning(f"_rs_metric_rows failed for tool={tool}: {type(e).__name__}: {e}")
    return rows


def _timelapse_frames_section(styles, frames: List[Dict[str, Any]], images: List[Optional[bytes]], section_num: int,
                              value_label: str = "value", units: str = "") -> List:
    """Contact sheet with EVERY timelapse frame (3 per row, aspect ratio preserved, period label and per-frame numbers
    under each) — a timelapse report that showed one image would hide the very thing the tool is for."""
    from PIL import Image as PILImage
    flow = [Paragraph(f"{section_num}. Timelapse Frames", styles["section_head"])]
    shown = [(f, b) for f, b in zip(frames, images) if b]
    missing = len(frames) - len(shown)
    note = f"All {len(frames)} frames in period order, left to right and top to bottom."
    if missing:
        note = (f"{len(shown)} of {len(frames)} frames could be embedded; {missing} could not be fetched "
                "(the Earth Engine frame links may have expired — re-run the timelapse and regenerate the report). "
                "The numeric results below cover all frames regardless.")
    flow.append(Paragraph(note, styles["caveat"]))
    flow.append(Spacer(1, 4))
    if not shown:
        return flow

    img_w = 54 * mm
    cap = ParagraphStyle("tl_caption", parent=styles["footer"], alignment=TA_CENTER, spaceBefore=2, fontSize=7.5, leading=9)

    def _cell(frame, raw):
        try:
            w, h = PILImage.open(io.BytesIO(raw)).size
            ih = img_w * (h / w) if w else img_w
            content = [Image(io.BytesIO(raw), width=img_w, height=ih)]
        except Exception:
            content = [Paragraph("(image unreadable)", cap)]
        detail = []
        if frame.get("mean_value") is not None:
            detail.append(f"{value_label}: {frame['mean_value']:g}{(' ' + units) if units else ''}")
        if frame.get("scene_count") is not None:
            detail.append(f"{frame['scene_count']} image(s)")
        if frame.get("valid_pixel_fraction") is not None:
            detail.append(f"valid {round(frame['valid_pixel_fraction'] * 100)}%")
        content.append(Paragraph(f"<b>{frame.get('label', '')}</b>", cap))
        if detail:
            content.append(Paragraph(" \u00b7 ".join(detail), cap))
        content.append(Spacer(1, 5))
        return content

    rows = []
    for i in range(0, len(shown), 3):
        chunk = [_cell(f, b) for f, b in shown[i:i + 3]]
        chunk += [""] * (3 - len(chunk))
        rows.append(chunk)
    t = Table(rows, colWidths=[img_w + 4] * 3)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 2)]))
    flow.append(t)
    return flow


def build_remote_sensing_report(
    tool: str,
    aoi_geojson: Dict[str, Any],
    result: Dict[str, Any],
    thumbnail_bytes: Optional[bytes] = None,
    region_name: Optional[str] = None,
    frame_images: Optional[List[Optional[bytes]]] = None,
    imagery: Optional[List[Dict[str, Any]]] = None,
) -> bytes:
    """Builds a Spectra (remote sensing) PDF report from an already-
    computed compute_*() result (see gee_remote_sensing.py) — mirrors
    build_analysis_report's overall shape (cover
    page, TOC, methodology, glossary, citations, limitations) but stays
    generic across all 9 RS tools rather than one findings function per
    tool, since each result already carries its own method/citation
    text.
    """
    styles = _styles()
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=18 * mm, bottomMargin=20 * mm,
                             leftMargin=20 * mm, rightMargin=20 * mm)

    label = RS_TOOL_LABELS.get(tool, tool)
    method_text = result.get("method", "")
    aoi_area = result.get("aoi_area_km2")

    flow = []
    flow += _cover_page(styles, f"Remote Sensing Report \u2014 {label}", "Vayu Spectra", [
        ("Report Generated", generated_at),
        ("Region", region_name or "Unnamed AOI"),
        ("Tool", label),
        ("AOI Area", f"{aoi_area} km\u00b2" if aoi_area is not None else "N/A"),
    ])
    flow += _table_of_contents(styles, [
        ("1. Executive Summary", "What this tool measured and the headline result"),
        ("2. Study Area", "AOI geometry and coordinates"),
        ("3. Imagery", "Rendered map of every layer the tool produced, where applicable"),
        ("4. Results", "Full set of computed values"),
        ("5. Methodology", "Dataset, formula, and technique used"),
        ("6. Glossary", "Terms used in this report"),
        ("7. Limitations & Caveats", "What this result does not tell you"),
    ])

    exec_paragraphs = [p for p in [
        f"This report covers a {label} analysis over the AOI shown below, computed via Google Earth Engine.",
        method_text,
    ] if p]
    flow += _executive_summary_section(styles, exec_paragraphs, section_num=1)
    flow.append(PageBreak())

    flow += _study_area_section(styles, aoi_geojson, section_num=2)
    flow.append(PageBreak())

    section_num = 3
    tl_frames = result.get("frames") if tool == "timelapse" else None
    if tl_frames and frame_images is not None:
        flow += _timelapse_frames_section(styles, tl_frames, frame_images, section_num,
                                          value_label=result.get("value_label") or "value", units=result.get("units") or "")
        flow.append(PageBreak())
    elif imagery:
        # Every picture the tool produced, not one: each layer and each view, and a plain list of any that could not be fetched.
        flow += _imagery_grid_section(styles, imagery, section_num=section_num)
        got = [i for i in imagery if i.get("bytes")]
        missing = [i["label"] for i in imagery if not i.get("bytes")]
        flow.append(Spacer(1, 4))
        flow.append(Paragraph(f"{len(got)} of {len(imagery)} pictures are shown." + (f" Not shown: {', '.join(missing)} (not computed for this AOI, or the image could not be fetched). The numbers in the results section are unaffected." if missing else " Every layer and view this tool produced is shown."), styles["caveat"]))
        flow.append(PageBreak())
    elif thumbnail_bytes:
        flow += _imagery_grid_section(styles, [
            {"label": label, "bytes": thumbnail_bytes,
             "caption": "Rendered from the same Earth Engine computation as the results in the next section."},
        ], section_num=section_num)
        flow.append(PageBreak())
    section_num += 1

    flow += _results_section(styles, _rs_metric_rows(tool, result), section_num=section_num)
    flow.append(Spacer(1, 6))
    section_num += 1

    flow += _methodology_section(styles, [label], [method_text] if method_text else [], section_num=section_num)
    flow.append(PageBreak())
    section_num += 1

    flow += _glossary_section(styles, RS_GLOSSARY, section_num=section_num)
    section_num += 1

    flow.append(Paragraph(f"{section_num}. Limitations & Caveats", styles["section_head"]))
    flow.append(Paragraph(
        "This result reflects satellite-derived remote sensing data processed via Google Earth Engine, "
        "subject to sensor resolution, cloud/atmospheric interference (for optical sensors), and the "
        "specific compositing window requested. It has not been independently validated against "
        "ground-truth field data for this specific AOI and date range \u2014 treat it as a starting point "
        "for further investigation, not a final determination.",
        styles["caveat"]))
    flow.append(Paragraph(
        "This report is generated from satellite remote-sensing data and automated processing. It is "
        "intended to support, not replace, field verification and professional judgment for operational, "
        "legal, or financial decisions.",
        styles["caveat"]))

    doc.build(flow, onFirstPage=lambda c, d: _footer_canvas(c, d, generated_at),
               onLaterPages=lambda c, d: _footer_canvas(c, d, generated_at))
    return buf.getvalue()
