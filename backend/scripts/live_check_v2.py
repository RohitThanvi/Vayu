"""live_check_v2.py - run the OLD and the NEW agri risk engines side by side at a few named places and print both. REQUIRES Earth Engine credentials.

The development sandbox cannot reach Earth Engine, so this script has NEVER been run against it. `--selftest` runs only the pure parts on the values transcribed from
the 2026-12-03 report (no network) to show the output format. Usage:
    python scripts/live_check_v2.py --selftest
    python scripts/live_check_v2.py --as-of 2026-12-03 [--place report_area] [--half-km 10]
Needs: earthengine authenticate (or GOOGLE_APPLICATION_CREDENTIALS_JSON) and GCP_PROJECT_ID, as for the backend.
What to read: (1) the NDVI window block: the legacy centred-window normal versus the new same-window normal at the SAME place, the size of the bias fixed in 156036b;
(2) the old v2 numbers (original) versus v2.0 (alerts, VHI components, groundwater tier). Wells are not supplied here, so groundwater will be tier 3 or 4 by design.
"""
import argparse
import json
import math
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PLACES = {"report_area": (29.961, 76.488), "jaipur": (26.9124, 75.7873), "ludhiana": (30.9010, 75.8573), "bikaner": (28.0229, 73.3119)}     # centres only: named so the output is comparable between runs


def square(lat, lon, half_km):
    dlat = half_km / 111.195
    dlon = half_km / (111.195 * math.cos(math.radians(lat)))
    return {"type": "Polygon", "coordinates": [[[lon - dlon, lat - dlat], [lon + dlon, lat - dlat], [lon + dlon, lat + dlat], [lon - dlon, lat + dlat], [lon - dlon, lat - dlat]]]}


def legacy_window_ndvi(aoi, as_of, years_back=8, window_days=15):
    """The OLD baseline windows (centred +-window for prior years, end clipped to today for the current year), reproduced here only to show the bias. Earth Engine."""
    import ee
    from app.services.gee_client import _cap_end_date, _mask_s2_clouds, _polygon_geometry
    region, as_of_dt = _polygon_geometry(aoi), datetime.strptime(as_of, "%Y-%m-%d")

    def one(c):
        s = ee.Date((c - timedelta(days=window_days)).strftime("%Y-%m-%d")); e = _cap_end_date((c + timedelta(days=window_days)).strftime("%Y-%m-%d"))
        col = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterBounds(region).filterDate(s, e).map(_mask_s2_clouds)
        if col.size().getInfo() == 0:
            return None
        return col.map(lambda i: i.normalizedDifference(["B8", "B4"])).median().reduceRegion(ee.Reducer.mean(), region, 30, maxPixels=1e9).getInfo().get("nd")
    cur = one(as_of_dt)
    hist = [one(as_of_dt.replace(year=as_of_dt.year - y)) for y in range(1, years_back + 1)]
    return cur, [h for h in hist if h is not None]


def fmt(title, d):
    print(f"\n=== {title} ===")
    print(json.dumps(d, indent=2, default=str))


def selftest():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
    import original_report_20261203 as rep
    from app.services.agri import assessment_v2_0 as a2
    o = rep.original_assessment()
    r = a2.revise(o, rep.EXTRAS)
    print("SELFTEST on values transcribed from the 2026-12-03 report (no Earth Engine)")
    print("original stress:", o["stress"]["score"], o["stress"]["class"], "| confidence:", o["confidence"]["score"])
    print("v2.0:", r["headline"])
    for a in r["alerts"]:
        print(" alert", a["level"], a["id"], a["class"], "hidden_by_composite=" + str(a["hidden_by_composite"]))
    print(" groundwater tier:", r["groundwater"]["tier"], r["groundwater"]["label"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--as-of", default=datetime.utcnow().strftime("%Y-%m-%d"))
    ap.add_argument("--place", choices=sorted(PLACES), action="append")
    ap.add_argument("--half-km", type=float, default=10.0)
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    from app.services.agri import assessment_v2_0 as a2
    from app.services.agri.percentiles import predictive_percentile
    for name in (a.place or ["report_area"]):
        lat, lon = PLACES[name]
        aoi = square(lat, lon, a.half_km)
        print(f"\n######## {name}  ({lat}, {lon})  +-{a.half_km} km  as of {a.as_of}")
        cur, hist = legacy_window_ndvi(aoi, a.as_of)
        fmt("NDVI, LEGACY windows (centred prior years, current clipped to today)", {"current": cur, "history": hist, "predictive": predictive_percentile(cur, hist) if cur is not None else None})
        out = a2.compute_risk_assessment_v2_0(aoi, as_of=a.as_of)
        base_ndvi = next((i for i in out["original"]["indicators"] if i["id"] == "ndvi_z"), None)
        fmt("ORIGINAL (v2 as shipped, new baseline windows) NDVI indicator", base_ndvi)
        v = out["v2_0"]
        fmt("v2.0 headline / composite / alerts", {"headline": v["headline"], "composite": v["composite"], "alerts": v["alerts"], "concordance": v["concordance"]})
        fmt("v2.0 VCI/TCI/VHI", v["vdi_components"])
        fmt("v2.0 groundwater (no wells supplied)", {k: v["groundwater"].get(k) for k in ("tier", "label", "statement", "grace", "limits")})
        fmt("v2.0 evidence quality", v["evidence_quality"])


if __name__ == "__main__":
    main()
