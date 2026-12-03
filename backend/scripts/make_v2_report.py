"""make_v2_report.py - render "VAYU - Agricultural Risk Assessment v2.0" for the 2026-12-03 area from the values TRANSCRIBED from the original report
(tests/original_report_20261203.py) and the v2.0 layer. This is a RE-ANALYSIS of printed numbers: no Earth Engine call, no new satellite measurement, no maps.
Every value carries its basis: Original / Recalculated / Modelled estimate / New observation / Unavailable.  Usage: python scripts/make_v2_report.py out.pdf"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

import original_report_20261203 as rep
from app.services.agri import assessment_v2_0 as a2

GREEN, RED, AMBER, GREY = colors.HexColor("#1b4d2e"), colors.HexColor("#a4161a"), colors.HexColor("#b26a00"), colors.HexColor("#555555")
ss = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=ss["Heading1"], textColor=GREEN, fontSize=19, spaceAfter=4)
H2 = ParagraphStyle("h2", parent=ss["Heading2"], textColor=GREEN, fontSize=12.5, spaceBefore=10, spaceAfter=4)
B = ParagraphStyle("b", parent=ss["BodyText"], fontSize=8.6, leading=11.2)
S = ParagraphStyle("s", parent=B, fontSize=7.6, leading=9.6, textColor=GREY)
C = ParagraphStyle("c", parent=B, fontSize=7.8, leading=9.8)
CB = ParagraphStyle("cb", parent=C, fontName="Helvetica-Bold")
BASIS_COL = {"Original": "#1b4d2e", "Recalculated": "#0b5394", "Modelled estimate": "#7a4f01", "New observation": "#6a1b9a", "Unavailable": "#a4161a"}


def p(t, st=C):
    return Paragraph(t, st)


def basis(b):
    return p(f'<font color="{BASIS_COL[b]}"><b>{b}</b></font>')


def table(rows, widths, head=True, zebra=True):
    t = Table([[c if not isinstance(c, str) else p(c, CB if (head and i == 0) else C) for c in r] for i, r in enumerate(rows)], colWidths=[w * mm for w in widths], repeatRows=1 if head else 0)
    st = [("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#c9c9c9")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
    if head:
        st.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6efe8")))
    t.setStyle(TableStyle(st))
    return t


def footer(c, d):
    c.saveState(); c.setFont("Helvetica", 7); c.setFillColor(GREY)
    c.drawString(15 * mm, 9 * mm, "VAYU - Agricultural Risk Assessment v2.0 | re-analysis of the 2026-12-03 report values | Indicative. Not validated against yield or loss data.")
    c.drawRightString(195 * mm, 9 * mm, f"Page {d.page}"); c.restoreState()


def build(path):
    o = rep.original_assessment()
    r = a2.revise(o, rep.EXTRAS)
    comps, pred, gw, ev = r["vdi_components"], r["ndvi_predictive"], r["groundwater"], r["evidence_quality"]
    crit = [a for a in r["alerts"] if a["level"] == "critical"]
    el = []
    el += [p("VAYU — Agricultural Risk Assessment v2.0", H1), p("Re-analysis of the assessment generated on 2026-12-03 for the area centred at 29.961°N, 76.488°E (about 405 km²). Conditions as of 2026-12-03.", B), Spacer(1, 3)]
    el += [table([[p("<b>What this report is</b>", C), p("A scientific re-audit and recalculation built on the <b>values printed in the original report</b>. Earth Engine, CGWB, India-WRIS and ASF were not reachable when it was made, so <b>no satellite value was re-measured, no map was redrawn, and no well or InSAR data were ingested</b>. Where a number could be recalculated from the printed values it was, and is marked Recalculated. Everything that needs a live run is marked Unavailable and listed on the last page.", C)]], [32, 148], head=False)]
    el += [Spacer(1, 5), table([["Basis label", "Meaning"], [basis("Original"), "A value as printed in the original report (hand-transcribed, reproduced exactly by the original code path)."], [basis("Recalculated"), "Computed here from original printed values with a corrected or added method."],
                                [basis("Modelled estimate"), "Model output (SMAP assimilation, OpenLandMap soil, ERA5-Land climate), not a measurement."], [basis("New observation"), "Data from a source not used originally. None in this run."], [basis("Unavailable"), "Could not be produced; never replaced by a substitute."]], [32, 148])]
    el += [p("Headline", H2), table([[p(f"<b>Composite environmental stress</b><br/>{r['composite']['class']} ({r['composite']['score']}/100)", C), p(f"<b>Critical alerts</b><br/><font color='#a4161a'>{len(crit)}</font>: " + ("; ".join(f"{a['indicator']} - {a['class']}" for a in crit) or "none"), C),
                                     p(f"<b>Land vulnerability (static)</b><br/>{r['vulnerability']['class']} ({r['vulnerability']['score']}/100, {r['vulnerability']['of']} factors)", C), p(f"<b>Local groundwater evidence</b><br/>Tier {gw['tier']}: {gw['label']}", C)]], [45, 50, 40, 45], head=False)]
    el += [Spacer(1, 4), p(f"<b>{r['headline']}</b> The composite is kept for comparison with the original; it is no longer the only channel. A severe individual indicator now appears as an alert whether or not the average hides it.", B)]
    el += [p("1. Original versus revised", H2), table([
        ["Item", "Original (printed)", "Revised v2.0", "Basis", "Why it changed"],
        ["NDVI anomaly z", "-2.28 (std 0.0499 over 8 years)", f"{pred['z_sample']:.2f} (sample std {pred['sample_std']:.4f}); predictive z {pred['z_predictive']:.2f}", basis("Recalculated"), "The printed std was computed with divisor n (code before fix fe4d353); sample std divides by n-1."],
        ["NDVI percentile / class", "1.13 (normal cdf) - D4 exceptional - 100 pts", f"{pred['percentile_predictive']:.2f} (Student-t predictive) - D3 extreme - 80 pts. Normal cdf with sample std: {pred['percentile_normal']:.2f} (D4)", basis("Recalculated"), f"With n = 8 the class is not stable. An empirical rank over 8 years cannot go below {pred['min_empirical_percentile']:.1f}%."],
        ["VCI", "27.79 (shown only in a note)", f"27.79 - Kogan <b>moderate</b> - elevated alert", basis("Original"), "Vegetation condition kept visible by itself."],
        ["TCI", "103.16", f"{comps['TCI']['raw']} raw; {comps['TCI']['value']:.0f} used (clipped)", basis("Recalculated"), "Above 100 means colder than every prior year in the same window. Flagged, not hidden. Applied to the AOI mean; per-pixel clamp needs an Earth Engine change."],
        ["VHI", "65.4 - no drought", f"{comps['VHI']['value']:.1f} - no drought (unclipped would be {comps['VHI']['raw_from_unclipped']:.1f})", basis("Recalculated"), "VHI is an average that masks the VCI class."],
        ["Composite stress", "16.7 Low", f"{r['composite']['score']} Low + {len(crit)} critical + {len([a for a in r['alerts'] if a['level']=='elevated'])} elevated alert", basis("Recalculated"), "NDVI row now 80 pts (family 40); GRACE removed from the composite; (40 + 0)/2."],
        ["Land vulnerability", "4 of 100 (5 factors)", f"{r['vulnerability']['score']} of 100 (4 factors)", basis("Recalculated"), "Groundwater-storage trend removed: dynamic and regional, not a static property of the land."],
        ["Groundwater", "GRACE 80.9th percentile 'no drought signal', 0 pts", f"Tier {gw['tier']} - {gw['label']}; GRACE last month {gw['grace']['latest_date']} ({gw['grace']['age_days']} days old, stale); not scored", basis("Recalculated"), "~300 km product, area is about 0.0045 of one pixel, 34-month record, ends 2024-09."],
        ["Confidence", "0.58 medium (coverage 3/4 x reliability 0.78)", "Separate measures (section 4); no single number", basis("Recalculated"), "0.58 is data completeness weighted by a reliability convention, not a probability."],
        ["Risk class", "Low", f"{r['risk']['class']} (composite) with alerts", basis("Recalculated"), "Class rule unchanged; alerts are a separate channel."]], [26, 32, 46, 21, 55])]
    el += [PageBreak(), p("2. Vegetation indicators kept separate", H2), table([["Index", "Raw (AOI mean)", "Used", "Kogan class", "Beyond record?", "Basis"],
        ["VCI", f"{comps['VCI']['raw']}", f"{comps['VCI']['value']:.2f}", comps["VCI"]["class"], "no", basis("Original")], ["TCI", f"{comps['TCI']['raw']}", f"{comps['TCI']['value']:.2f}", comps["TCI"]["class"], "yes - favourable (colder than every prior year)", basis("Recalculated")],
        ["VHI = 0.5 VCI + 0.5 TCI", f"{comps['VHI']['raw_from_unclipped']:.2f}", f"{comps['VHI']['value']:.2f}", comps["VHI"]["class"], "-", basis("Recalculated")]], [34, 22, 18, 30, 52, 24])]
    el += [Spacer(1, 3), p(f"<b>Masking.</b> {comps['masking_note']} A favourable thermal reading must not obscure a vegetation anomaly. VCI, TCI and VHI use the same class limits in the UN-SPIDER-affiliated material that cites Kogan; other products use other limits, so these classes are a convention of this source. The class of VCI alone is <b>moderate</b>.", B),
           p("<b>Why TCI exceeds 100.</b> TCI = 100 (LSTmax - LST)/(LSTmax - LSTmin), where max and min are taken over the same window in the PRIOR years. When the current window is colder than all of them the result exceeds 100. This is a property of the definition, not a data error, and the original code did not clip or flag it. Clipping to [0, 100] is justified only for the combined index (VHI is defined on 0-100); the raw excursion is kept because it carries information. Whether the cold reading is real, a fog or cloud artefact, or a different composite window cannot be settled without the pixel data.", B)]
    el += [p("3. Independent alerts and what they do and do not mean", H2), table([["Alert", "Indicator", "Value / class", "Level", "Hidden by composite?"]] + [[a["id"], a["indicator"], (f"z {a['value']} as printed; class from the revised percentile: {a['class']}" if a["id"] == "ndvi_z" else f"{a['value']} - {a['class']}"), a["level"], "yes" if a["hidden_by_composite"] else "no"] for a in r["alerts"]], [20, 62, 48, 20, 30])]
    c = r["concordance"]
    el += [Spacer(1, 3), p(f"<b>Independent corroboration: {c['status'].replace('_', ' ')}.</b> {c['statement']} Checked against rainfall (original percentile 66.7, no signal) and thermal condition (favourable). Not available: " + ", ".join(c["independent_unavailable"]) + ".", B),
           p("<b>Explanations this engine cannot exclude</b> (the anomaly must not be read as drought automatically):", B)] + [p("&bull; " + e, B) for e in c["explanations_not_excluded"]]
    el += [p("<b>Important caveat on the NDVI alert itself.</b> The anomaly was computed with prior-year windows of 30 days centred on 3 December and a current window of 15 days ending on 3 December (finding P1, fixed in code at commit 156036b). Early December is when NDVI rises in a rice-wheat system, so the normal was probably biased high and the anomaly low. <b>The size of the effect is unknown</b> until the baseline is re-run with Earth Engine; this report uses the printed NDVI value and therefore may overstate the alert.", B)]
    el += [PageBreak(), p("4. Hydrological and groundwater intelligence", H2), table([["Indicator", "Value", "Resolution / record", "Basis", "Role in v2.0"],
        ["Rainfall percentile (CHIRPS, last 90 days)", "123.8 mm; percentile 66.67; no drought signal", "5.5 km; 30 same-window years (empirical rank)", basis("Original"), "Scored; independent evidence for concordance"],
        ["Root-zone soil moisture (SMAP L4)", "not available (SMAP root-zone data not available)", "~10 km, modelled", basis("Unavailable"), "Not scored. The original score page reported a SMAP surface reading (0.117 m3/m3); the two code paths disagree, cause not diagnosed"],
        ["GRACE/GRACE-FO storage anomaly", f"-59.71 cm w.e.; trend +1.518 cm/yr; latest month {gw['grace']['latest_date']}", "~300 km; 34 months", basis("Modelled estimate"), "Tier 3 regional context only; stale; never scored, never an alert"],
        ["Monitoring-well groundwater levels (CGWB / India-WRIS / state)", "none ingested", "-", basis("Unavailable"), "Would give Tier 1 or 2; see data-source report"],
        ["Sentinel-1 InSAR deformation", "not run", "-", basis("Unavailable"), "Corroborating evidence only; never a groundwater depth"]], [42, 44, 36, 22, 36])]
    el += [Spacer(1, 3), p(f"<b>Groundwater tier {gw['tier']} - {gw['label']}.</b> {gw['statement']} " + ". ".join(l.rstrip(".") for l in gw["limits"]) + ". This is a statement of what VAYU currently holds, not a finding about the aquifer. Groundwater is not scored because no published class limits turning a water-level trend into stress points were verified.", B),
           p("<b>What would raise the tier.</b> Tier 2 needs well records within the search radius; Tier 1 needs at least three current wells with a sufficient same-season history that surround the area (and share its aquifer, if known). Depth is metres below ground level: 12 m to 16 m is a 4 m decline in the water level. Trends use Theil-Sen and Mann-Kendall on annual same-season medians; a slope with fewer than 8 years is reported as provisional with no significance claim. See the groundwater data-source report.", B)]
    el += [p("5. Evidence quality (separate measures, not a probability)", H2), table([["Dimension", "Finding"],
        ["Data availability", f"{ev['data_availability']['families_with_data']} of {ev['data_availability']['of']} scored families have data; groundwater is tier {ev['data_availability']['groundwater_tier']}; soil moisture unavailable."],
        ["Source reliability", f"mean {ev['source_reliability']['mean']} over the scored indicators (the original 0.78 included GRACE), on a convention of high 1.0 / medium 0.7 / low 0.4 (not measured)."],
        ["Spatial representativeness", "; ".join(f"{s['indicator']}: {s['approx_pixels_across_area']:,.0f} pixels" if s['approx_pixels_across_area'] >= 100 else f"{s['indicator']}: {s['approx_pixels_across_area']:.1f} pixels" for s in ev["spatial_representativeness"]) + ". GRACE (not scored): the whole area is about 0.0045 of one 300 km pixel (SUB-PIXEL, regional context only). SMAP (~10 km, unavailable here) would cover about 4 pixels."],
        ["Temporal representativeness", "; ".join(f"{t['indicator']}: {t['years_or_months_in_record']}" for t in ev["temporal_representativeness"]) + " (years; GRACE in months). Ten years of climate are not a WMO 30-year normal."],
        ["Model uncertainty", "SMAP is a model but is unavailable here; soil (250 m), climate and GRACE are modelled/regional estimates."],
        ["Classification uncertainty", f"NDVI anomaly class: {ev['classification_uncertainty']['class_under_normal_cdf']} under the normal cdf, {ev['classification_uncertainty']['class_under_predictive_t']} under the small-sample predictive distribution (stable: {ev['classification_uncertainty']['stable']})."]], [40, 140])]
    el += [PageBreak(), p("6. What was not recalculated, and why", H2), table([["Item", "Status", "Blocker"],
        ["NDVI anomaly value with aligned windows", "Unavailable", "Needs Earth Engine; run scripts/live_check_v2.py"],
        ["Per-pixel VCI/TCI and the share of pixels beyond record", "Unavailable", "Needs Earth Engine (clamp per pixel, report share)"],
        ["Spatial severity distribution (low / moderate / high / severe area, valid and missing coverage)", "Unavailable", "Needs per-pixel class areas from Earth Engine; AOI means hide a visibly heterogeneous area"],
        ["Maps (true colour, NDVI, NDDI, rainfall, GRACE, LST)", "Unavailable", "Not regenerated: no imagery access"],
        ["Soil and climate panel (pH 7.4, OC 0.8 %, clay loam, 177 mm/m, slope 1 %; 2016-2025 climate)", "Original, modelled", "Not re-sampled. Modelled 250 m estimates, not field values. 2016-2025 is a decade, not a normal; salinity, NPK, micronutrients and soil biology need a soil test"],
        ["Original three-indicator score (19.3)", "Original", "Unchanged. It rests on an annual-median NDDI with fixed 0.5/0.7 limits where 46.9 % of the area reads 'drought' while the start-to-end change is 0; not cropland-masked; to be replaced by the single stress engine"],
        ["Crop-aware interpretation", "Not implemented", "Crop, sowing date and stage unknown; caveats listed in section 3"],
        ["Validation", "Not done", "No yield, loss, drought-declaration or well data in the repo for this area; nothing here is a performance claim"]], [70, 28, 82])]
    el += [p("Original results are preserved unchanged (the <i>original</i> block of the assessment object and the transcribed fixture). Full audit, problem register, formulas and threshold provenance: docs/audit/VAYU_V2_AUDIT.md. This is a documented, standardised stress read, not a forecast of yield or loss.", S)]
    SimpleDocTemplate(path, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=16 * mm, title="VAYU - Agricultural Risk Assessment v2.0", author="VAYU").build(el, onFirstPage=footer, onLaterPages=footer)


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "VAYU_Agricultural_Risk_Assessment_v2.0_2026-12-03.pdf")
