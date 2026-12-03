"""assessment_v2_0.py - VAYU Agricultural Risk Assessment v2.0: independent alerts, evidence quality and honest groundwater handling, built ON TOP of the
original assessment (risk_assessment.assemble_assessment), which is never modified and is returned unchanged under "original".

Everything here is pure: it takes the original assessment dict plus a few raw extras, so it runs live (assemble_v2_0) and on values transcribed from a report.
Earth Engine paths that feed it remain MOCK-TESTED ONLY from the dev sandbox.
"""
import math
from typing import Any, Dict, List, Optional

from ..vdi_contract import vdi_index_key
from . import engine_config as cfg
from .groundwater_intel import assess_groundwater
from .percentiles import predictive_from_summary
from .risk_assessment import (FAMILIES, FAMILY_LABEL, RELIABILITY_POINTS, _ind, assemble_assessment, combine, family_scores, risk_class, sensitivity, stress_level, usdm_class,
                              usdm_stress, vhi_class, vuln_class)

VHI_ALPHA = 0.5     # VHI = 0.5 VCI + 0.5 TCI; FAO GIEWS ASIS also uses equal weights (FAO Earth Observation FAQ)
NOT_EXCLUDED = [
    "crop phenology or sowing date: the window may fall before crop emergence or before peak growth (for example the rice-harvest to wheat-emergence gap)",
    "harvested or fallow land inside the area",
    "irrigation or land-use change since the earlier years in the baseline",
    "crop-residue management",
    "baseline limits: few prior years, and Sentinel-2 surface-reflectance coverage before 2019 is partial (EE catalog: starts 2017-03-28, not global in 2017-2018)",
]


# ------------------------------------------------------------------------------------------------------------------------ VCI / TCI / VHI kept separate
def vdi_components(vci: Optional[float], tci: Optional[float], alpha: float = VHI_ALPHA) -> Dict[str, Any]:
    """VCI, TCI and VHI each with their own Kogan class. An index outside 0-100 means the current value lies beyond EVERY prior year of the record; the raw value is
    kept, the value used is clipped to [0, 100] and the excursion is flagged. Applied to the AOI MEAN: the per-pixel clamp needs an Earth Engine change (not made)."""
    out: Dict[str, Any] = {}
    for name, v in (("VCI", vci), ("TCI", tci)):
        if v is None:
            out[name] = None
            continue
        c = min(max(v, 0.0), 100.0)
        code, label = vhi_class(c)
        beyond = None if 0 <= v <= 100 else ("favourable_beyond_record" if v > 100 else "unfavourable_beyond_record")
        out[name] = {"raw": v, "value": c, "beyond_record": beyond, "class_code": code, "class": label}
    if out["VCI"] and out["TCI"]:
        vh = alpha * out["VCI"]["value"] + (1 - alpha) * out["TCI"]["value"]
        code, label = vhi_class(vh)
        out["VHI"] = {"raw_from_unclipped": alpha * out["VCI"]["raw"] + (1 - alpha) * out["TCI"]["raw"], "value": vh, "class_code": code, "class": label}
        out["masking"] = (out["VCI"]["class_code"] > code) or (out["TCI"]["class_code"] > code)
        out["masking_note"] = ("A component is in a worse class than the combined VHI: the average hides it. Read VCI and TCI separately." if out["masking"] else None)
    else:
        out["VHI"], out["masking"], out["masking_note"] = None, False, None
    return out


# ------------------------------------------------------------------------------------------------------------------------ independent alerts
def _level(scheme: str, code: int) -> Optional[str]:
    if code in cfg.ALERT_CRITICAL_CODES[scheme]:
        return "critical"
    if code in cfg.ALERT_ELEVATED_CODES[scheme]:
        return "elevated"
    return None


def build_alerts(indicators: List[Dict[str, Any]], comps: Optional[Dict[str, Any]], composite_class: str) -> List[Dict[str, Any]]:
    """One alert per indicator whose OWN published class is severe, regardless of the composite. `hidden_by_composite` is True when the composite class is lower."""
    alerts: List[Dict[str, Any]] = []
    order = ["Low", "Moderate", "High", "Very high"]

    def add(iid, name, family, value, cls, level, scheme):
        if level:
            alerts.append({"id": iid, "indicator": name, "family": family, "value": value, "class": cls, "level": level,
                           "basis": f"published {'US Drought Monitor percentile' if scheme == 'usdm' else 'Kogan'} class; the two alert levels are a VAYU convention",
                           "hidden_by_composite": composite_class in order and order.index(composite_class) < (2 if level == "critical" else 1)})
    for i in indicators:
        if i.get("status") == "ok" and i.get("percentile") is not None and i["id"] in ("ndvi_z", "rain_pct", "rz_pct", "gw_pct"):
            code, label = usdm_class(i["percentile"])
            add(i["id"], i["name"], i["family"], i["value"], label, _level("usdm", code), "usdm")
    for k in ("VCI", "TCI", "VHI"):
        c = (comps or {}).get(k)
        if c:
            add(k.lower(), {"VCI": "Vegetation Condition Index (VCI)", "TCI": "Temperature Condition Index (TCI)", "VHI": "Vegetation Health Index (VHI)"}[k], "vegetation", round(c["value"], 1), c["class"], _level("kogan", c["class_code"]), "kogan")
    alerts.sort(key=lambda a: (a["level"] != "critical", a["id"]))
    return alerts


def concordance(alerts: List[Dict[str, Any]], indicators: List[Dict[str, Any]], comps: Optional[Dict[str, Any]], gw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Is a vegetation alert supported by evidence that does NOT come from the same observable? Rainfall, soil moisture, thermal condition (TCI) and local groundwater
    (tiers 1-2) are independent of NDVI greenness. A vegetation anomaly with no such support is reported as unresolved: not as drought, and not as safe."""
    veg_alerts = [a for a in alerts if a["family"] == "vegetation" and a["id"] in ("ndvi_z", "vci", "vhi")]
    if not veg_alerts:
        return {"applies": False}
    indep, unavailable = [], []
    for i in indicators:
        if i["family"] in ("rainfall", "soil_moisture"):
            if i.get("status") == "ok" and i.get("percentile") is not None:
                indep.append({"name": i["name"], "class": i["class"], "level": _level("usdm", usdm_class(i["percentile"])[0])})
            else:
                unavailable.append(i["name"])
    tci = (comps or {}).get("TCI")
    if tci:
        indep.append({"name": "Temperature Condition Index (TCI)", "class": tci["class"] + (" (beyond record, clipped)" if tci["beyond_record"] else ""), "level": _level("kogan", tci["class_code"])})
    if gw and gw.get("tier") in (1, 2):
        unavailable.append("Local groundwater trend (reported separately, not scored)")
    corroborating = [x["name"] for x in indep if x["level"]]
    status = "corroborated" if corroborating else ("not_corroborated" if indep else "cannot_assess")
    text = {"corroborated": "Supported by independent evidence: " + ", ".join(corroborating) + ".",
            "not_corroborated": "No independent indicator (rainfall, soil moisture, thermal condition) shows stress. The vegetation anomaly is unresolved: it is neither confirmed as drought nor dismissed.",
            "cannot_assess": "No independent indicator was available to test the vegetation anomaly."}[status]
    return {"applies": True, "status": status, "statement": text, "independent_checked": indep, "independent_unavailable": unavailable,
            "explanations_not_excluded": NOT_EXCLUDED if status != "corroborated" else [], "alerts": [a["id"] for a in veg_alerts]}


# ------------------------------------------------------------------------------------------------------------------------ evidence quality (separate measures, not one probability)
def _res_km(text: Optional[str]) -> Optional[float]:
    if not text:
        return None
    t = text.replace("~", "").strip().split()
    try:
        v = float(t[0])
    except (ValueError, IndexError):
        return None
    return v / 1000.0 if len(t) > 1 and t[1].lower().startswith("m") and not t[1].lower().startswith("mm") else v


SOURCE_TYPE = {"vhi": "satellite-derived", "ndvi_z": "satellite-derived", "rain_pct": "satellite-and-gauge blended product", "rz_pct": "model output (SMAP L4 data assimilation)", "gw_pct": "satellite gravimetry, regional"}


def evidence_quality(indicators: List[Dict[str, Any]], aoi_km2: Optional[float], years: Dict[str, Optional[int]], ndvi_pred: Optional[Dict[str, Any]], gw: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    ok = [i for i in indicators if i.get("status") == "ok"]
    fams = {i["family"] for i in ok}
    scored_families = [f for f in FAMILIES if f != "groundwater"]
    spatial, temporal, limiting = [], [], []
    for i in indicators:
        if i.get("status") != "ok":
            limiting.append(f"{i['name']}: unavailable ({i.get('reason')})")
            continue
        r = _res_km(i.get("resolution"))
        n_pix = (aoi_km2 / (r * r)) if (aoi_km2 and r) else None
        sub = n_pix is not None and n_pix < 1
        spatial.append({"indicator": i["name"], "resolution_km": r, "approx_pixels_across_area": None if n_pix is None else round(n_pix, 2), "sub_pixel": sub})
        if sub:
            limiting.append(f"{i['name']}: the whole area is a fraction of one {r:g} km pixel (regional context only)")
        temporal.append({"indicator": i["name"], "years_or_months_in_record": years.get(i["id"]), "window": i.get("window")})
    mods = [i for i in ok if SOURCE_TYPE.get(i["id"], "").startswith("model")]
    classes_unstable = None
    if ndvi_pred and ndvi_pred.get("percentile_normal") is not None:
        cn, cp = usdm_class(ndvi_pred["percentile_normal"])[1], usdm_class(ndvi_pred["percentile_predictive"])[1]
        classes_unstable = {"indicator": "NDVI anomaly vs seasonal normal", "class_under_normal_cdf": cn, "class_under_predictive_t": cp, "stable": cn == cp,
                            "smallest_empirical_percentile_for_this_n": ndvi_pred.get("min_empirical_percentile")}
        if cn != cp:
            limiting.append(f"NDVI anomaly class is not stable: {cn} (normal cdf) vs {cp} (small-sample predictive)")
    return {"note": "Separate measures. None of them is the probability that the assessment is correct; the legacy 'confidence' is data completeness weighted by source reliability.",
            "data_availability": {"families_with_data": len(fams), "of": len(scored_families), "indicators_ok": len(ok), "indicators_total": len(indicators),
                                  "groundwater_tier": (gw or {}).get("tier"), "groundwater_tier_label": (gw or {}).get("label")},
            "source_reliability": {"mean": round(sum(RELIABILITY_POINTS[i["reliability"]] for i in ok) / len(ok), 2) if ok else None, "convention": "high 1.0 / medium 0.7 / low 0.4 (VAYU convention, not measured)"},
            "spatial_representativeness": spatial, "temporal_representativeness": temporal,
            "model_uncertainty": {"modelled_indicators": [i["name"] for i in mods], "observed_or_derived": [i["name"] for i in ok if i not in mods]},
            "classification_uncertainty": classes_unstable, "limiting_factors": limiting}


# ------------------------------------------------------------------------------------------------------------------------ revision
def _revised_vulnerability(orig_vuln: Dict[str, Any]) -> Dict[str, Any]:
    facs = [f for f in orig_vuln.get("factors", []) if f["id"] != "gw_trend"]
    pts = [f["points"] for f in facs]
    score = round(sum(pts) / len(pts), 1) if pts else None
    return {"score": score, "class": vuln_class(score), "factors": facs, "factors_used": len(facs), "of": 4,
            "removed": "Groundwater-storage trend: a changing quantity belongs with dynamic stress, not with static land properties, and a ~300 km short-record GRACE trend is not a property of this land."}


def revise(original: Dict[str, Any], extras: Dict[str, Any]) -> Dict[str, Any]:
    """Build the v2.0 block from an original assessment dict (unchanged) and extras: vci, tci (AOI means), baseline (summary), wells, grace, aoi_km2, years, lat, lon, as_of."""
    inds = [dict(i) for i in original["indicators"]]
    comps = vdi_components(extras.get("vci"), extras.get("tci"))
    # NDVI: add the small-sample predictive percentile next to the original; the revised class uses it, the original value is kept in the row.
    pred = None
    b = extras.get("baseline")
    if b and b.get("current_ndvi") is not None and b.get("seasonal_normal_ndvi") is not None:
        pred = predictive_from_summary(b["current_ndvi"], b["seasonal_normal_ndvi"], b["seasonal_std_ndvi"], b.get("years_used") or 0, std_is_sample=str(b.get("std_method", "")).startswith("sample"))
    revised = []
    for i in inds:
        r = dict(i)
        if i["id"] == "ndvi_z" and pred and pred.get("percentile_predictive") is not None:
            p = pred["percentile_predictive"]
            r.update({"percentile": round(p, 2), "class": usdm_class(p)[1], "stress": usdm_stress(p), "original_percentile": i.get("percentile"), "original_class": i.get("class"), "original_stress": i.get("stress"),
                      "note": (i.get("note") or "") + f" Percentile from the Student-t predictive distribution (n={pred['n']}); the normal-cdf value was {i.get('percentile')}."})
        if i["id"] == "vhi" and comps.get("VHI"):
            r.update({"value": round(comps["VHI"]["value"], 1), "original_value": i.get("value"), "class": comps["VHI"]["class"] + " (Kogan)", "stress": comps["VHI"]["class_code"] * 25.0})
        revised.append(r)
    scored = [r for r in revised if r["id"] != "gw_pct"]            # GRACE is regional context, never a local groundwater score
    fam = family_scores(scored)
    comp = combine(fam)
    gw = assess_groundwater(extras.get("wells"), extras.get("lat"), extras.get("lon"), extras["as_of"], target_aquifer=extras.get("aquifer"), grace=extras.get("grace"), insar=extras.get("insar")) if extras.get("lat") is not None else None
    vuln = _revised_vulnerability(original["vulnerability"])
    rk = risk_class(comp, vuln["score"])
    alerts = build_alerts(scored, comps, stress_level(comp))
    conc = concordance(alerts, scored, comps, gw)
    ev = evidence_quality(scored, extras.get("aoi_km2"), extras.get("years") or {}, pred, gw)
    crit = [a for a in alerts if a["level"] == "critical"]
    elev = [a for a in alerts if a["level"] == "elevated"]
    headline = f"Composite stress: {stress_level(comp)} ({comp}/100). Critical alerts: {len(crit)}. Elevated alerts: {len(elev)}."
    if crit and stress_level(comp) in ("Low", "Moderate"):
        headline += " A critical indicator is NOT reflected in the composite: read the alerts."
    return {"methodology_version": "2.0", "headline": headline, "composite": {"score": comp, "class": stress_level(comp), "families": {f: fam[f] for f in FAMILIES}, "groundwater_excluded": "Groundwater is reported separately (see groundwater block), not inside the composite."},
            "risk": rk, "vulnerability": vuln, "vdi_components": comps, "indicators": revised, "alerts": alerts, "concordance": conc, "groundwater": gw, "evidence_quality": ev,
            "sensitivity": sensitivity(fam), "ndvi_predictive": pred}


def assemble_v2_0(x: Dict[str, Any]) -> Dict[str, Any]:
    """Live entry: original assessment (unchanged) + v2.0 block. Needs the same inputs dict as assemble_assessment, plus optional wells / aquifer / lat / lon / aoi_km2 / insar."""
    original = assemble_assessment(x)
    vdi = x.get("vdi") or {}
    idx = vdi.get("indices") or {}
    g = lambda k: (idx.get(vdi_index_key(k)) or {}).get("mean")
    base = x.get("baseline") or {}
    prec = x.get("prec") or {}
    gw = x.get("gw") or {}
    years = {"vhi": min((vdi.get("baseline") or {}).get("ndvi_years_with_data") or 0, (vdi.get("baseline") or {}).get("lst_years_with_data") or 0) or None, "ndvi_z": base.get("years_used"),
             "rain_pct": len(prec.get("historical_totals_mm") or []) or None, "gw_pct": len(gw.get("series") or []) or None}
    extras = {"vci": g("VCI"), "tci": g("TCI"), "baseline": base, "wells": x.get("wells"), "aquifer": x.get("aquifer"), "grace": gw if gw.get("latest_date") else None, "aoi_km2": x.get("aoi_km2"),
              "years": years, "lat": x.get("lat"), "lon": x.get("lon"), "as_of": x.get("as_of"), "insar": x.get("insar")}
    return {"original": original, "v2_0": revise(original, extras)}


# ------------------------------------------------------------------------------------------------------------------------ live entry (Earth Engine paths MOCK-TESTED ONLY)
def _rings(aoi: Dict[str, Any]) -> List[List[List[List[float]]]]:
    t = (aoi or {}).get("type")
    if t == "Polygon":
        return [aoi["coordinates"]]
    if t == "MultiPolygon":
        return list(aoi["coordinates"])
    if t == "Feature":
        return _rings(aoi.get("geometry") or {})
    if t == "FeatureCollection":
        return [r for f in aoi.get("features", []) for r in _rings(f)]
    raise ValueError("AOI must be a Polygon, MultiPolygon, Feature or FeatureCollection")


def aoi_centroid_and_area_km2(aoi: Dict[str, Any]) -> Dict[str, float]:
    """Area-weighted centroid and area of a GeoJSON AOI without Earth Engine. Planar shoelace on an equirectangular projection about the AOI's mean latitude: fine for areas up to a few
    thousand km2 (error well under 1%), NOT for continental polygons. Holes are subtracted from the area; the centroid uses exterior rings only."""
    r_earth = 6371.0088
    polys = _rings(aoi)
    lats = [pt[1] for poly in polys for pt in poly[0]]
    if not lats:
        raise ValueError("AOI has no coordinates")
    lat0 = math.radians(sum(lats) / len(lats))

    def ring_area_centroid(ring):
        pts = [(math.radians(c[0]) * r_earth * math.cos(lat0), math.radians(c[1]) * r_earth) for c in ring]
        a = cx = cy = 0.0
        for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
            cr = x1 * y2 - x2 * y1
            a += cr; cx += (x1 + x2) * cr; cy += (y1 + y2) * cr
        a *= 0.5
        return a, (cx / (6 * a), cy / (6 * a)) if a else (0.0, (pts[0][0], pts[0][1]))

    tot = wx = wy = 0.0
    for poly in polys:
        a, (cx, cy) = ring_area_centroid(poly[0])
        a_abs = abs(a)
        holes = sum(abs(ring_area_centroid(h)[0]) for h in poly[1:])
        net = a_abs - holes
        tot += net; wx += cx * a_abs; wy += cy * a_abs
    base = sum(abs(ring_area_centroid(p[0])[0]) for p in polys)
    cx, cy = wx / base, wy / base
    return {"area_km2": tot, "lon": math.degrees(cx / (r_earth * math.cos(lat0))), "lat": math.degrees(cy / r_earth)}


def compute_risk_assessment_v2_0(aoi: Dict[str, Any], as_of: Optional[str] = None, profile: Optional[Dict[str, Any]] = None, wells: Optional[List[Dict[str, Any]]] = None,
                                 aquifer: Optional[str] = None, insar: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Fetch every source (Earth Engine: mock-tested only here), then assemble original + v2.0. `wells` are well records you obtained yourself (see groundwater_intel.load_observations_csv)."""
    from .risk_assessment import gather_risk_inputs
    x = gather_risk_inputs(aoi, as_of, profile)
    g = aoi_centroid_and_area_km2(aoi)
    x.update({"wells": wells, "aquifer": aquifer, "insar": insar, "lat": g["lat"], "lon": g["lon"], "aoi_km2": g["area_km2"]})
    return assemble_v2_0(x)
