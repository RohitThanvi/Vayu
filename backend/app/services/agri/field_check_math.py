"""field_check_math.py - the pure logic and wording of the Field check (no Earth Engine, no network), so it can be unit-tested offline.

WHAT IT DOES: compares ONE field with the cropland around it (same weather, mostly the same crop calendar) using two Sentinel-2 vegetation indices, NDRE and NDVI, over the
latest 15-day window and the one before it, and says whether the field STANDS OUT from its neighbours.

WHAT IT DOES NOT DO: diagnose. A satellite sees how green a field is, not why. Water stress, nutrient shortage, waterlogging, pests and disease can all look the same, and a
field harvested, ploughed, sown or irrigated at a different time from its neighbours looks the same too. So the strongest thing this ever says is "this field stands out
from its neighbours - go and look", never "disease detected".

HONESTY RULES (same as the rest of the Agri engine): unknown evidence is never shown as "fine" (too few clear scenes or pixels gives `insufficient_evidence`, a distinct state),
a missing number is None, never 0, and nothing here has been validated against field scouting reports, so no accuracy is claimed.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import engine_config as cfg

STATUS_TEXT = {
    "insufficient_evidence": "Not enough clear satellite evidence for this field. This is NOT a sign that the field is fine.",
    "no_field_specific_signal": ("In this satellite data the field does not stand out from its neighbours. That does not rule out pests, disease or other problems: early or small "
                                 "symptoms are often invisible at 20 m, and a field that looks like its neighbours can be stressed in the same way."),
    "weak_signal": "One of the two vegetation indices puts the field apart from its neighbours and the other does not: a weak, unconfirmed signal. Worth a look if you were already concerned.",
    "field_stands_out": "The field stands out from the fields around it on both vegetation indices. A satellite cannot say why. Go and look at it.",
    "regional_decline_only": "The field is not unusual, but the fields around it are declining too: more likely a regional effect (weather, season or harvest timing) than something specific to this field.",
}

SCOUT_ADVICE = [
    "Walk the field and start with the lowest-looking patches (the share of the field below its neighbours is shown below).",
    "Compare those patches with a healthy part of the same field, and look at roots, leaves and soil moisture.",
    "Check irrigation, drainage, nutrition and for signs of pests or disease; if unsure, ask your local agriculture extension office (for example the Krishi Vigyan Kendra).",
]

POSSIBLE_CAUSES = [
    "water stress or an irrigation problem", "nutrient deficiency", "waterlogging", "pests or disease",
    "a different crop, variety, sowing date, harvest or ploughing time from the neighbouring fields",
]


def position_among(value: Optional[float], percentiles: Optional[Dict[int, Optional[float]]]) -> Optional[Dict[str, Any]]:
    """Where `value` sits among the neighbours, from their known percentiles (a dict like {5: v5, 10: v10, ...}). Below the lowest or above the highest known percentile there is no
    number to interpolate, so `approx_percentile` is None and the band says so. Returns None if the value or any percentile is missing."""
    if value is None or not percentiles or any(v is None for v in percentiles.values()):
        return None
    ps = sorted(percentiles)
    vs = [percentiles[p] for p in ps]
    if value < vs[0]:
        return {"band": f"below_p{ps[0]}", "approx_percentile": None}
    if value > vs[-1]:
        return {"band": f"above_p{ps[-1]}", "approx_percentile": None}
    for i in range(len(ps) - 1):
        lo, hi = vs[i], vs[i + 1]
        if lo <= value <= hi:
            frac = 0.5 if hi == lo else (value - lo) / (hi - lo)
            return {"band": f"p{ps[i]}_p{ps[i + 1]}", "approx_percentile": round(ps[i] + frac * (ps[i + 1] - ps[i]), 1)}
    return {"band": f"p{ps[-1]}", "approx_percentile": float(ps[-1])}   # value equals the highest percentile exactly


def index_assessment(name: str, d: Dict[str, Any]) -> Dict[str, Any]:
    """One index (NDRE or NDVI): the field's value against the neighbours', and the three signs of a field standing out. A sign is True, False, or None when it cannot be worked out
    (never False just because a number is missing). `signal` is None when the neighbour comparison itself is not possible."""
    low = cfg.FIELD_CHECK_LOW_PERCENTILE
    pcts = d.get("peer_percentiles") or {}
    fc, fp = d.get("field_cur"), d.get("field_prev")
    pc, pp = d.get("peer_cur_median"), d.get("peer_prev_median")
    low_v = pcts.get(low)
    lowest_tenth = None if (fc is None or low_v is None) else fc < low_v
    share = d.get("patch_share")
    patchy = None if share is None else share >= cfg.FIELD_CHECK_PATCH_SHARE
    # Differences are rounded to 6 places before they meet a threshold: 0.37 - 0.42 is -0.04999999999999999 in floating point, which must not decide a boundary case.
    field_change = None if (fc is None or fp is None) else round(fc - fp, 6)
    peer_change = None if (pc is None or pp is None) else round(pc - pp, 6)
    relative = None if (field_change is None or peer_change is None) else round(field_change - peer_change, 6)
    relative_drop = None if relative is None else relative <= -cfg.FIELD_CHECK_REL_DROP
    peers_declining = None if peer_change is None else peer_change <= -cfg.FIELD_CHECK_REGIONAL_DROP
    signal = None if lowest_tenth is None else any(f is True for f in (lowest_tenth, patchy, relative_drop))
    r = lambda v, nd=3: None if v is None else round(v, nd)
    return {
        "index": name, "field_value": r(fc), "neighbour_median": r(pc), "position": position_among(fc, {p: pcts.get(p) for p in cfg.FIELD_CHECK_PERCENTILES} if pcts else None),
        "field_change": r(field_change), "neighbour_change": r(peer_change), "change_vs_neighbours": r(relative), "share_of_field_below_neighbours_low": r(share, 3),
        "flags": {"in_lowest_tenth_of_neighbours": lowest_tenth, "patchy": patchy, "relative_drop": relative_drop, "neighbours_declining": peers_declining},
        "signal": signal,
    }


def assess(g: Dict[str, Any]) -> Dict[str, Any]:
    """Turn the numbers gathered from Earth Engine (see field_check._gather) into the verdict. `g` has: windows{current,previous}{start,end_excl,scenes}, field_pixels, peer_pixels,
    indices{ndre,ndvi}{field_cur, field_prev, peer_cur_median, peer_prev_median, peer_percentiles{5..90}, patch_share}."""
    cur, prev = g["windows"]["current"], g["windows"]["previous"]
    reasons: List[str] = []
    if not cur.get("scenes"):
        reasons.append(f"No Sentinel-2 scene over the field between {cur.get('start')} and {cur.get('end_excl')}: there is nothing recent to compare.")
    if g["field_pixels"] < cfg.FIELD_CHECK_MIN_FIELD_PIXELS:
        reasons.append(f"Only {g['field_pixels']} valid 20 m pixel(s) fall inside the field; at least {cfg.FIELD_CHECK_MIN_FIELD_PIXELS} (about 0.16 ha) are needed for a field-level statement.")
    if g["peer_pixels"] < cfg.FIELD_CHECK_MIN_PEER_PIXELS:
        reasons.append(f"Only {g['peer_pixels']} valid neighbouring cropland pixels within {cfg.FIELD_CHECK_PEER_BUFFER_M} m ({cfg.FIELD_CHECK_LANDCOVER}); at least {cfg.FIELD_CHECK_MIN_PEER_PIXELS} are needed to say what the neighbours look like.")
    idx = {name: index_assessment(name.upper(), d) for name, d in g["indices"].items()}
    if not reasons:
        for name, a in idx.items():
            if a["signal"] is None:
                reasons.append(f"{a['index']}: no usable value for the field or its neighbours in this window.")
    signals = [a["signal"] for a in idx.values()]
    if reasons:
        status = "insufficient_evidence"
    elif all(s is True for s in signals):
        status = "field_stands_out"
    elif any(s is True for s in signals):
        status = "weak_signal"
    elif all(a["flags"]["neighbours_declining"] is True for a in idx.values()):
        status = "regional_decline_only"
    else:
        status = "no_field_specific_signal"
    limited = (not prev.get("scenes")) or (cur.get("scenes") or 0) < 2
    quality = "insufficient" if reasons else ("limited" if limited else "ok")
    notes: List[str] = list(reasons)
    if not reasons and not prev.get("scenes"):
        notes.append(f"No Sentinel-2 scene in the previous window ({prev.get('start')} to {prev.get('end_excl')}), so 'change since the previous window' could not be compared; the verdict rests on the neighbour comparison only.")
    if not reasons and (cur.get("scenes") or 0) < 2:
        notes.append("Only one Sentinel-2 scene in the current window; the picture is a single snapshot.")
    out = {
        "status": status, "summary": STATUS_TEXT[status], "cannot_diagnose": True, "validated": False,
        "scout_advice": SCOUT_ADVICE if status in ("field_stands_out", "weak_signal") else [],
        "possible_causes_not_distinguished": POSSIBLE_CAUSES if status in ("field_stands_out", "weak_signal") else [],
        "evidence": {"quality": quality, "notes": notes, "scenes_current": cur.get("scenes"), "scenes_previous": prev.get("scenes"),
                     "field_pixels": g["field_pixels"], "neighbour_pixels": g["peer_pixels"], "windows": g["windows"]},
        "indices": idx,
        "neighbours": {"radius_m": cfg.FIELD_CHECK_PEER_BUFFER_M, "land_cover": cfg.FIELD_CHECK_LANDCOVER, "pixels": g["peer_pixels"]},
    }
    out["caveats"] = build_caveats(out)
    return out


def build_caveats(r: Dict[str, Any]) -> List[str]:
    c = [
        "A SATELLITE CANNOT DIAGNOSE: it sees how green the field is, not why. Water stress, nutrient shortage, waterlogging, pests and disease can look the same. This tool never says 'disease' or 'pest'.",
        "The neighbours are cropland, not necessarily the same crop. A field sown, harvested, ploughed or irrigated at a different time, or growing a different crop or variety, looks like a stressed one.",
        f"Neighbouring cropland is taken from {cfg.FIELD_CHECK_LANDCOVER}; land use may have changed since 2021.",
        "Pixels are 20 m: early or small symptoms, and fields of a few tenths of a hectare, are mostly invisible or mixed with their surroundings. Looking like the neighbours is not proof of health.",
        "The thresholds (neighbourhood size, 'lowest tenth', patchy share, relative drop) are design choices, not published or tuned values, and this tool has not been validated against field scouting reports, so no accuracy is claimed.",
    ]
    if r["evidence"]["quality"] == "limited":
        c.append("Evidence is limited for this window (see evidence notes).")
    if r["status"] == "insufficient_evidence":
        c.append("Not enough evidence is different from 'fine': try again after the next clear Sentinel-2 pass.")
    return c
