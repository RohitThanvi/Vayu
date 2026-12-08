"""
engine_config.py - every tunable constant of the suitability engine, in one place.

Values marked ESTIMATE are documented defaults, not measurements. They may be tuned ONLY on the
development split of the validation data (never on the final test set) and every change should be
justified in the commit message.
"""

# ---- rainfall / seasonality evidence
DRY_MONTH_MM = 50.0              # ESTIMATE: a month with less rain than this counts as "dry" (rule of thumb; Koppen uses 60)

# A crop may declare a rain-sensitive 'dry window' (e.g. flowering). Window rain is judged against n_months * DRY_MONTH_MM (all months dry = full score),
# falling linearly to zero at DRY_WINDOW_ZERO_FACTOR times that.
DRY_WINDOW_ZERO_FACTOR = 3.0     # ESTIMATE

# ---- constraint system
HARD_FACTORS = ("temperature",)  # absolute survival limits. Everything else is a SOFT limitation.
SOFT_FLOOR = 0.10                # ESTIMATE: lowest score a soft (amendable / mitigable) limitation can impose

# ---- excess-water (waterlogging / disease) model
# Rainfall AMOUNT above a crop's ceiling is only a proxy for waterlogging risk; how much of the
# raw penalty applies depends on drainage evidence. strength 1.0 = full penalty (can reach the floor),
# strength 0.5 = at most half the penalty.
EXCESS_STRENGTH_BY_DRAINAGE = {   # ESTIMATE
    "good": 0.50, "moderate": 0.75, "unknown": 0.75, "poor": 1.00,
}
EXCESS_SENSITIVITY_ADJUST = {     # ESTIMATE: added to the strength above (clamped to [floor, 1.0])
    "tolerant": -0.50,            # crops grown under standing water (paddy): excess rain is not a hazard until it floods the field
    "low": -0.25, "medium": 0.0, "high": +0.25,
}
EXCESS_STRENGTH_FLOOR = {"tolerant": 0.0, "low": 0.25, "medium": 0.25, "high": 0.25}

# ---- drainage inference (no direct drainage layer is sampled yet; slope + texture are proxies)
DRAINAGE_SLOPE_GOOD_PCT = 3.0     # ESTIMATE: >= this slope sheds water
DRAINAGE_SLOPE_POOR_PCT = 1.0     # ESTIMATE: below this, water stands (if soil is also fine-textured)
FREE_DRAINING_TEXTURES = (9, 11, 12)     # USDA: sandy loam, loamy sand, sand
POOR_DRAINING_TEXTURES = (1, 2, 5)       # USDA: clay, silty clay, silty clay loam

# ---- categories (applied to the CALIBRATED score)
CATEGORY_HIGH = 0.75
CATEGORY_MODERATE = 0.50
CATEGORY_LOW = 0.25              # below this (without a hard constraint) -> "very_low", never "unsuitable"

# ---- confidence = completeness/quality of evidence, a heuristic index, NOT a statistical interval
CONF_PENALTY_UNKNOWN_FACTOR = 0.15
CONF_PENALTY_INFERRED_DRAINAGE = 0.10
CONF_PENALTY_UNVERIFIED_CROP = 0.10
CONF_MIN = 0.20

# ---- slope / terracing
TERRACE_SCORE_AT_LIMIT = 0.5      # ESTIMATE: score at a crop's terraceable-slope limit (terracing cost and yield penalty)

# ---- unscored risk caveats
HUMID_SITE_RAIN_MM = 1500.0       # ESTIMATE: annual rain at/above which disease-pressure caveats are shown
CONF_PENALTY_UNMODELLED_RISK = 0.15

# ---- dry-window water balance (see water_balance.py)
CONF_PENALTY_ASSUMED_SOIL_DEPTH = 0.10     # rainfed rabi/zaid estimates lean on stored soil water, and soil depth is not measured
STORED_SHARE_FOR_DEPTH_CAVEAT = 0.25       # show the soil-depth caveat when stored water is at least this share of supply
RAINFED_OK_MAI = 0.80
SUPPLEMENTAL_MAI = 0.55                    # ESTIMATE: below this a rainfed dry-window crop needs irrigation

# ---- heterogeneous (mountain) AOIs
MOUNTAIN_AOI_SLOPE_DEG = 10.0              # ESTIMATE: AOI-mean slope at/above which climate (11 km grid) is averaged over a wide elevation range
CONF_PENALTY_HETEROGENEOUS_TERRAIN = 0.10

# ---- slope floor (separate from SOFT_FLOOR so it can be studied on its own): terracing / contour farming mitigate steep land, so slope may deserve a higher floor than other soft limits.
SLOPE_MIN_SCORE = 0.5             # ESTIMATE (tune split, 2 values tried): farmers cultivate steep land by terracing / contour farming (Himalayan and Konkan terraces; WOCAT, FAO), so steepness lowers
                                 # a score at most to this level. Effect on the tune split: AUC unchanged, recall +3 pts (hill states +13 pts), false-positive rate +6 pts.

# ---- observed vegetation (NDVI) as SUPPORTING evidence. NOT part of the min() score: NDVI says what the land looks like now (a fallow or
# differently-cropped field is low-NDVI whatever it could grow), and no ground truth exists yet to calibrate a threshold. It is reported next to
# every crop, adds a caveat when the season looks bare, and is exposed to the validation harness (ablation_inputs) so it can earn a weight later.
NDVI_BARE = 0.15                  # ESTIMATE: season-mean MODIS NDVI at/below this reads as essentially bare ground
NDVI_VIGOROUS = 0.45              # ESTIMATE: season-mean MODIS NDVI at/above this reads as actively growing vegetation
NDVI_MIN_MONTHS = 2               # fewer valid months than this in the season window -> no NDVI statement
CONF_PENALTY_NDVI_BARE = 0.05     # ESTIMATE: small, because bare in a season is also what an unirrigated fallow looks like

# ---- irrigation context
IRRIGATED_SHARE_AUTO = 0.5        # ESTIMATE: irrigation_available=null resolves to True when >= this share of the area's cropland is irrigated (GFSAD1000)

# ---- seasonal-normal anomaly (baseline.py / stress_math.py)
# The z-score divides by the SAMPLE standard deviation of the prior years (n-1), not the population one (n): with only a handful of years the n divisor
# understates the spread and inflates |z| by sqrt(n/(n-1)) (about 12% at n=5). That factor is arithmetic, not an estimate.
BASELINE_MIN_YEARS = 3            # ESTIMATE: fewer prior years with data than this -> no z-score (a standard deviation from 2 points is not usable). The archive limits the choice: Sentinel-2 SR starts 2017-03-28 and its 2017-2018 coverage is not global (EE catalog).

# ---- groundwater intelligence (groundwater_intel.py). Everything below is a VAYU convention or an ESTIMATE unless a source is named.
GW_PRE_MONSOON_MONTHS = (5, 6)      # May-June; GW_POST_MONSOON_MONTHS Oct-Nov: the windows used by the Punjab/Haryana well compilation of Densmore (2019), BGS, doi:10.5285/5c35d22b-2078-4b5f-b02f-d7b03ef49af9. CGWB's own measurement months must be confirmed from a real download.
GW_POST_MONSOON_MONTHS = (10, 11)
GW_MK_ALPHA = 0.05                  # conventional significance level for the Mann-Kendall test
GW_MIN_YEARS_TREND = 8              # ESTIMATE: years of same-season observations before a trend is called "sufficient" (below it the slope is reported as provisional, with no significance claim)
GW_MIN_YEARS_PROVISIONAL = 4        # ESTIMATE: below this no slope is reported at all
GW_MAX_OBS_AGE_DAYS = 400           # ESTIMATE: a well whose latest reading is older than this (more than one missed annual cycle) does not count as current evidence
GW_IDW_POWER = 2.0                  # ESTIMATE (inverse-distance weighting exponent; a common default, not fitted)
GW_MIN_WELLS = 3                    # ESTIMATE: fewer wells cannot surround a point, so no area-wide value is produced
GW_MAX_RADIUS_KM = 25.0             # ESTIMATE: wells farther than this from the AOI centre are not used; set from the real CGWB network density once a download is available
GRACE_STALE_DAYS = 180              # ESTIMATE: a GRACE record whose last month is older than this before the assessment date is called stale

# ---- v2.0 evidence handling (assessment_v2_0.py)
ALERT_CRITICAL_CODES = {"usdm": (4, 5), "kogan": (3, 4)}     # VAYU convention on published classes: the top TWO classes of the US Drought Monitor (D3 extreme, D4 exceptional) or Kogan (severe, extreme) raise a CRITICAL alert
ALERT_ELEVATED_CODES = {"usdm": (2, 3), "kogan": (1, 2)}     # the next two classes down (USDM D1 moderate, D2 severe; Kogan mild, moderate) raise an ELEVATED alert. USDM D0 'abnormally dry' raises none. The class limits are published; the grouping into two alert levels is VAYU's.
STALE_INDICATOR_DAYS = GRACE_STALE_DAYS

# ---- field check (field_check.py / field_check_math.py): one field against the cropland around it
# These are design choices, NOT measurements and NOT published thresholds; nothing here has been tuned on, or validated against, field scouting reports.
FIELD_CHECK_WINDOW_DAYS = 15        # ESTIMATE: length of each Sentinel-2 composite window (current and the one before it). Sentinel-2 revisits about every 5 days, so a window holds a few scenes before cloud masking
FIELD_CHECK_PEER_BUFFER_M = 2000    # ESTIMATE: radius of the neighbourhood the field is compared with. Wide enough to hold many fields, narrow enough to share weather and (mostly) the same crop calendar
FIELD_CHECK_MAX_FIELD_HA = 100.0    # ESTIMATE: larger areas are not "a field"; the comparison would mix many fields (the tool asks for a single field)
FIELD_CHECK_SCALE_M = 20            # Sentinel-2 red-edge band B5 is 20 m, so NDRE (and NDVI, for a like-for-like pair) are reduced at 20 m
FIELD_CHECK_MIN_FIELD_PIXELS = 4    # ESTIMATE: fewer valid 20 m pixels (about 0.16 ha) than this is too small for a field-level statement
FIELD_CHECK_MIN_PEER_PIXELS = 200   # ESTIMATE: fewer valid neighbouring cropland pixels than this (about 8 ha) is too few to say what the neighbours look like
FIELD_CHECK_LOW_PERCENTILE = 10     # ESTIMATE: "lowest tenth of the neighbours" (the percentile the field's pixels are counted against; must be one of the percentiles reduced, see FIELD_CHECK_PERCENTILES)
FIELD_CHECK_PERCENTILES = (5, 10, 25, 50, 75, 90)
FIELD_CHECK_PATCH_SHARE = 0.25      # ESTIMATE: if at least this share of the field's own pixels fall below the neighbours' low percentile (10% would be expected if it looked like them) it is called patchy
FIELD_CHECK_REL_DROP = 0.05         # ESTIMATE: index units (NDRE/NDVI) by which the field's change since the previous window must be worse than the neighbours' median change to count as a relative drop
FIELD_CHECK_REGIONAL_DROP = 0.05    # ESTIMATE: index units by which the neighbours' own median must have fallen for the change to be called regional (weather, season or harvest affecting everyone)
FIELD_CHECK_LANDCOVER = "ESA WorldCover v200 (2021), cropland class 40"   # the peers are cropland as mapped in 2021, not necessarily cropland today
