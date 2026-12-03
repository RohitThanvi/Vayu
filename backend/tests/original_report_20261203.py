"""VALUES TRANSCRIBED BY HAND from the supplied report 'Vayu_risk_assessment_2026-12-03.pdf' (area centre 29.961N 76.488E, conditions as of 2026-12-03).
These are the ORIGINAL measurements as printed; nothing here was recomputed or re-fetched. Earth Engine was not reachable when this fixture was made, so the
v2.0 re-analysis built on it recalculates only what can be recalculated from the printed numbers, and cannot re-measure anything."""
from app.services.agri.risk_assessment import _ind, _missing, confidence, combine, family_scores, risk_class, sensitivity, stress_level

LAT, LON, AS_OF = 29.961, 76.488, "2026-12-03"
AOI_KM2 = 404.5     # derived from the report's own figures: 189.64 km2 = 46.9% of the area; 397.30 km2 = 98.2%


def original_assessment():
    inds = [
        _ind("vhi", "Vegetation Health Index (VHI)", "vegetation", 65.4, "0-100", "per-pixel record 2001-2025; 25 years with data", None, "no drought signal (Kogan)", 0.0, "high",
             "MODIS NDVI 250 m + LST 1 km (Spectra drought index)", "1 km", "10-04 to 12-03 each year", "VCI 27.79 (vegetation condition), TCI 103.16 (temperature condition). Valid pixels 0.9744."),
        _ind("ndvi_z", "NDVI anomaly vs seasonal normal", "vegetation", -2.28, "z-score", "normal 0.4163 +/- 0.0499 over 8 years", 1.13, "D4 exceptional", 100.0, "medium", "Sentinel-2 SR (10 m)", "10 m",
             "15-day window to 2026-12-03", "current NDVI 0.3024; status well_below_normal"),
        _ind("rain_pct", "Rainfall percentile (SPI-like)", "rainfall", 123.8, "mm", "mean 117.0 mm over 30 same-window years", 66.67, "no drought signal", 0.0, "high", "CHIRPS daily (5.5 km)", "5.5 km", "last 90 days",
             "SPI-like z = 0.43"),
        _missing("rz_pct", "Root-zone soil moisture percentile", "soil_moisture", "SMAP root-zone data not available", "SMAP L4 (modelled, ~10 km)"),
        _ind("gw_pct", "Groundwater-storage percentile (GRACE)", "groundwater", -59.71, "cm water equivalent", "percentile within its own 34-month record", 80.88, "no drought signal", 0.0, "low",
             "NASA GRACE/GRACE-FO mascons (~300 km)", "~300 km", "to 2024-09-30", "trend rising (1.518 cm/yr)"),
    ]
    fam = family_scores(inds)
    stress = combine(fam)
    factors = [{"id": "awc", "name": "Soil water-holding capacity", "points": 0, "class": "high capacity"}, {"id": "oc", "name": "Soil organic carbon", "points": 10, "class": "high"},
               {"id": "slope", "name": "Slope", "points": 10, "class": "very gently sloping"}, {"id": "aridity", "name": "Climatic aridity (P/PET)", "points": 0, "class": "humid"},
               {"id": "gw_trend", "name": "Groundwater-storage trend", "points": 0, "class": "rising"}]
    vuln = {"score": 4.0, "class": "Low", "factors": factors, "factors_used": 5, "of": 5}
    return {"as_of": AS_OF, "stress": {"score": stress, "class": stress_level(stress), "families": fam}, "vulnerability": vuln, "risk": risk_class(stress, vuln["score"]), "confidence": confidence(inds),
            "sensitivity": sensitivity(fam), "indicators": inds}


EXTRAS = {"vci": 27.79, "tci": 103.16, "baseline": {"current_ndvi": 0.3024, "seasonal_normal_ndvi": 0.4163, "seasonal_std_ndvi": 0.0499, "years_used": 8},       # std printed WITHOUT a method flag: population (pre-fix) std
          "wells": None, "grace": {"latest_date": "2024-09-30", "latest_anomaly_cm": -59.71, "slope_cm_per_year": 1.518}, "aoi_km2": AOI_KM2,
          "years": {"vhi": 25, "ndvi_z": 8, "rain_pct": 30, "gw_pct": 34}, "lat": LAT, "lon": LON, "as_of": AS_OF}
