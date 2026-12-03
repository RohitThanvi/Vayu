# VAYU 2.0 scientific audit — agricultural risk assessment of 2026-12-03

Subject: `Vayu_risk_assessment_2026-12-03.pdf` (12 pages; area centre 29.961°N 76.488°E, about 405 km², Haryana). Code audited: `Vayu` main at `21d936b`, then the commits listed at the end.

**How to read this document.** Every statement carries one of these tags.
`[code]` verified by reading the source. `[pdf]` verified from the printed report. `[arith]` reproduced by calculation (the original report's numbers were reproduced exactly through the real functions, see `tests/test_assessment_v2_0.py`). `[ext]` checked against an external source named in the text. `[inferred]` follows from the above but was not observed directly. `[unverified]` could not be checked from this sandbox.

**What could not be done.** Earth Engine, CGWB, India-WRIS, ASF HyP3 and state portals are not reachable from the development sandbox. Nothing here was re-measured. No satellite value in the report was re-fetched, and every Earth Engine code path is mock-tested only. The v2.0 re-analysis therefore recalculates only what the report's own printed numbers allow, and says so in each row.

---

## 1. Headline findings

1. **The arithmetic in the report is correct; the interpretation is not always.** Stress 16.7 = (50 + 0 + 0)/3, confidence 0.58 = 3/4 × 0.78, VHI 65.4 = (27.79 + 103.16)/2 (65.475) all reproduce `[arith]`.
2. **A D4 "exceptional" vegetation anomaly is averaged away.** NDVI anomaly = 100 stress points, but it shares the vegetation family with a VHI of 0 points (50), then the family is averaged with two zero families: the composite says Low. The sensitivity table shows the same fragility: 0 to 25 depending on weighting `[pdf]`.
3. **TCI = 103.16 is not a typo; it is structural.** TCI is scaled between the minimum and maximum of the PRIOR years' window means, and nothing clips it `[code: gee_remote_sensing.py `_build_vhi_stack`]`. A current window colder than every prior year gives TCI > 100, and the unclipped value is averaged into VHI. That favourable thermal value lifted VHI into "no drought" while VCI alone (27.79) is in the Kogan *moderate* band `[ext: same class limits for VCI and VHI in UN-SPIDER-affiliated material citing Kogan 1998]`.
4. **The NDVI baseline compared unlike windows** `[code]`: prior years used `as_of ± 15 days` (30 days, centred) while the current year's end was clipped to today (15 days, trailing). In early December NDVI is rising in a rice→wheat belt (the report's own monthly chart goes 0.32 in November to 0.62 in December `[pdf p5]`, year not stated), so the normal was biased high. **Magnitude on this area is unknown until a live run.** Fixed in `156036b`.
5. **The 1.13 percentile is distribution-derived, not empirical** `[arith]`: Φ(−2.28) = 1.13 %. An empirical rank over 8 prior years cannot go below 100/9 = 11.1 %, so a D4 class (≤ 2nd percentile) is unreachable empirically. The deviation was also computed with divisor n (population) `[code at 21d936b]`.
6. **Groundwater evidence is not local.** GRACE is a ~300 km product and the area is about 0.0045 of one pixel `[arith]`; the record ended 2024-09-30, 794 days before the assessment date `[pdf, arith]`; the "80.9th percentile, no drought signal" is a rank inside a 34-month record, whereas the absolute anomaly is −59.71 cm. It was scored in the composite (0 points) and in "static" vulnerability ("rising", 0 points).
7. **"Confidence" is data completeness × a reliability convention**, not a probability. The original composite separately reports "100 %" `[pdf p1, p7]`.
8. **Two engines disagree and one is still crude.** The original three-indicator score (19.3) rests on an annual-median NDDI where 46.9 % of a humid, largely irrigated area is "under drought" while the start-to-end NDDI change is exactly 0 `[pdf p7]`. This is finding F1 of the earlier code review `[code]`. Not changed here.
9. **Root-zone soil moisture is "not available" on page 1 while the original score on page 7 reports a SMAP surface reading** (0.117 m³/m³) `[pdf]`. The two code paths disagree; the cause cannot be diagnosed without a live run.

## 2. Problem register (prioritised)

| # | Sev. | Issue | Evidence | Status |
|---|------|-------|----------|--------|
| P1 | High | NDVI baseline windows differ in length and position between current and prior years | `[code]` | **Fixed** (`same_window_bounds`, test fails on old logic). Effect size unknown, needs live run |
| P2 | High | TCI/VCI outside 0–100 unflagged and unclipped; averaged into VHI | `[code][pdf]` | **Fixed at AOI-mean level**; raw kept, clipped value used, excursion flagged. Per-pixel clamp needs an EE change (not made) |
| P3 | High | Composite hides a severe single indicator | `[arith]` | **Fixed**: independent alert channel, composite kept for comparison |
| P4 | High | Percentile from normal cdf with n = 8; class unstable | `[arith]` | **Fixed**: Student-t predictive beside the old value; both reported |
| P5 | High | Population std in the seasonal z-score | `[code]` | **Fixed** earlier (`fe4d353`); the printed ±0.0499 predates it `[inferred]` |
| P6 | High | GRACE used as a local indicator, stale, short record, in composite and vulnerability | `[pdf][arith]` | **Fixed**: tiered policy; GRACE is regional context only; removed from composite and vulnerability |
| P7 | Med-High | "Confidence" conflates completeness with reliability | `[pdf][code]` | **Fixed**: separate measures, explicitly not a probability |
| P8 | Med | Indicators use different windows (VHI 60 d, NDVI 15 d, rain 90 d) and different resolutions in one headline | `[pdf]` | Disclosed; no redesign |
| P9 | Med | v1 drought extent: annual median, fixed 0.5/0.7 NDDI limits, no cropland mask, not anomaly-based | `[code][pdf]` | **Not changed** (earlier-brief item 1). Score tab still uses v1 |
| P10 | Med | v2 reliability grades need ≥ 10 years for "high" NDVI; Sentinel-2 SR cannot provide that (starts 2017-03-28, not global before 2019 `[ext: EE catalog]`) | `[code][ext]` | **Not changed**: a convention to be decided by the owner |
| P11 | Med | v2 root-zone path failed while v1 SMAP path worked | `[pdf]` | Unresolved, needs live debugging |
| P12 | Med | "Climate normals" are a 10-year (2016–2025) mean; aridity class "humid" rests on it | `[pdf]` | **Not changed**. Should be labelled as a recent decade, and a WMO 1991–2020 normal used. Do not describe 10 years as a normal |
| P13 | Med | No spatial severity distribution; AOI means over a visibly heterogeneous area (NDVI map shows a green patch inside orange fields `[pdf p9]`) | `[pdf]` | **Not implemented** (needs per-pixel class areas from EE; design below) |
| P14 | Med | Not crop-aware: no crop, sowing date, stage, irrigation | `[pdf]` | Architecture only (section 6) |
| P15 | Low | AWC 177 mm/m is a texture-class lookup value, so it cannot reflect organic carbon or structure | `[code]` | Disclose only |
| P16 | Low | `_calc_area_km2` returned 0 for a failed reduction | `[code]` | **Fixed** earlier (`900f418`) |
| P17 | — | No validation against yield, loss, drought declarations or groundwater | `[pdf]` | Plan in section 7; nothing claimed |

For each fixed item the original number is preserved (`original` block of `assemble_v2_0`, and the transcribed fixture `tests/original_report_20261203.py`).

## 3. Original versus revised methodology

| Element | Original | v2.0 |
|---|---|---|
| NDVI normal | different windows, population std, mean of images | same trailing window every year, sample std, median of per-image NDVI, years used/missing reported, ≥ 3 years or no z |
| NDVI percentile | normal cdf of z | Student-t predictive (n−1 dof, scale s√(1+1/n)) and normal cdf both reported; smallest resolvable empirical percentile shown |
| VCI/TCI/VHI | VHI only classed; TCI unclipped | each with its own Kogan class; raw kept, value used clipped to [0,100], beyond-record flag, masking flag |
| Aggregation | mean of indicators within family, mean of families | unchanged composite (for comparison) **plus** independent alerts, concordance and evidence quality |
| Groundwater | GRACE percentile scored | tiers 1–4; GRACE only tier 3, with age/stale flag; trend never scored |
| Vulnerability | 5 factors incl. GRACE trend | 4 static factors; groundwater trend moved out (dynamic) |
| Confidence | coverage × mean reliability | availability, reliability, spatial (pixels across area), temporal (record length), modelled vs observed, class stability; not a probability |

## 4. Revised formulations

**Condition indices** (Kogan 1995): VCI = 100·(NDVI − NDVImin)/(NDVImax − NDVImin); TCI = 100·(LSTmax − LST)/(LSTmax − LSTmin); VHI = α·VCI + (1−α)·TCI with α = 0.5 (FAO GIEWS ASIS also weights equally `[ext]`). Min/max are over the same window in prior years, so a value beyond the record falls outside 0–100. v2.0 keeps the raw value, uses min(max(x,0),100), and labels it `favourable_beyond_record` (>100) or `unfavourable_beyond_record` (<0).

**Seasonal anomaly.** z = (x − x̄)/s, s with divisor n−1. Predictive z_p = (x − x̄)/(s·√(1 + 1/n)); percentile = F_t(z_p; n−1). For the report's inputs (x = 0.3024, x̄ = 0.4163, population std 0.0499 → s = 0.0534, n = 8): z = −2.135, normal percentile 1.64 % (D4), predictive percentile 4.20 % (D3). The t cdf is implemented from the incomplete beta function and checked against scipy to 1e-10 `[test]`.

**Groundwater.** Depth below ground level d (m). Level change = −(d_end − d_start): 12 m → 16 m is −4 m. Per well: annual same-season medians (pre-monsoon May–June, post-monsoon Oct–Nov), Theil–Sen slope, Mann–Kendall (tie and continuity corrected), seasonal Mann–Kendall (sum of S and Var(S) over seasons), recovery = pre − post depth, year-on-year change only between consecutive years. Area value by IDW with weights d^−p (p = 2, a convention), reported with wells used, nearest distance, whether the wells surround the area (largest bearing gap < 180°), weighted spread and leave-one-out RMSE. IDW has **no** kriging variance; none is claimed.

**Alerts.** One alert per indicator whose own published class is in the top two classes (USDM D3–D4, Kogan severe–extreme → critical) or the next two (USDM D1–D2, Kogan mild–moderate → elevated). The class limits are published; the grouping into two alert levels is a VAYU convention. GRACE never raises an alert.

**Concordance.** A vegetation alert is tested only against indicators that do not derive from greenness: rainfall, soil moisture, TCI (and local groundwater at tiers 1–2, not scored). Result: corroborated / not corroborated / cannot assess. "Not corroborated" is *unresolved*, never "safe" and never "drought".

## 5. Threshold provenance

| Value | Origin |
|---|---|
| USDM percentile bands (D0 21–30 … D4 0–2) | published (droughtmonitor.unl.edu) |
| Kogan classes for VCI/VHI (>40, 30–40, 20–30, 10–20, <10) | published, as used by UN-SPIDER-affiliated material; other sources use other limits (one Kenyan product uses 20–35, 35–50) `[ext]` |
| FAO ASIS critical VHI 35 % and "no stress" 42 % | published (FAO GIEWS) `[ext]`; not used by VAYU yet |
| 20 points per USDM class, 25 per VHI class | VAYU convention (stated in the report) |
| Alert grouping into critical/elevated | VAYU convention (`engine_config.ALERT_*`) |
| `BASELINE_MIN_YEARS = 3` | ESTIMATE |
| `GW_MIN_YEARS_TREND = 8`, `GW_MIN_YEARS_PROVISIONAL = 4`, `GW_MAX_OBS_AGE_DAYS = 400`, `GW_MIN_WELLS = 3`, `GW_MAX_RADIUS_KM = 25`, `GW_IDW_POWER = 2`, `GRACE_STALE_DAYS = 180` | ESTIMATE, each labelled in `engine_config.py`; to be set from the real CGWB network |
| Pre/post-monsoon months | from the BGS Punjab–Haryana compilation (May–June, Oct–Nov); CGWB's own months must be confirmed from a download |
| Mann–Kendall α = 0.05 | conventional |

No threshold was fitted to the test states. None was tuned.

## 6. Crop-aware architecture (design, not implemented)

A vegetation anomaly must be read against the expected growth stage. The repository already holds the pieces: DES-derived `crop_seasons.py`, FAO-56 stage/Kc `crop_stages.py` for 10 crops, and a Sentinel-2 phenology module. Proposed flow: (1) optional crop/sowing-date input or a classified crop layer; (2) expected NDVI envelope for that crop and stage from the same-window history **of the same crop mask**; (3) anomaly = deviation from that envelope; (4) without crop information, the concordance block lists phenology, harvest/fallow, irrigation/land-use change and residue management as explanations not excluded (implemented). No crop-specific yield-loss statement is made anywhere.

## 7. Confidence, uncertainty and validation

**Evidence quality** is a set of separate measures (`assessment_v2_0.evidence_quality`): data availability (families scored, groundwater tier), source reliability (convention 1.0 / 0.7 / 0.4), pixels across the area per indicator and a sub-pixel flag, record length per indicator, modelled versus observed indicators, and whether the class changes under the alternative percentile method. It is not a probability of correctness and is not propagated into the score. Uncertainty propagation is done where it is mathematically justified (the predictive t for the seasonal percentile; IDW spread and leave-one-out error for wells). Full propagation through the composite would need a fitted error model, which does not exist.

**Validation.** Only `crop_ranking` has ground truth in the repo (DES 2005–2014 district statistics). For the stress engine the proposed test is a hindcast: does the score separate known drought years from normal years against district yield anomalies for the TUNE states, with drought years taken from IMD records, not assumed; precision, recall, false-positive and false-negative rates; held-out states used once at the end; every run recorded with the git hash. For groundwater: leave-one-well-out and leave-one-year-out against CGWB readings. Nothing in this document is a validated performance claim. **Question to the owner:** do any local validation results exist for the risk-score, phenology or irrigation categories?

## 8. Groundwater-depletion early warning: feasibility

Not recommended as a machine-learning model yet. Reasons: no well series are in the repo; the target (persistent depletion) is undefined until well data are in hand; CGWB measures a few times a year, so a time-series model has very few points per well; InSAR over growing crops will be intermittent; and a hindcast with Theil–Sen on well data plus a persistence baseline has not been run. Sequence: (1) ingest CGWB series for one state; (2) hindcast the trend engine; (3) test whether rainfall anomaly, SMAP and InSAR add skill over the well trend alone; (4) only then consider a model, with spatial and temporal hold-out.

## 9. Outstanding limitations

Not live-tested (Earth Engine). No new groundwater observations ingested. No InSAR run. No kriging. No per-pixel class areas, so no spatial severity distribution yet. No crop awareness beyond the concordance caveats. P8–P14 above open. The maps, true-colour image and per-pixel VCI/TCI of the original report were not regenerated. The v2.0 NDVI row uses the report's own printed NDVI; the window fix may change that value.

## 10. Future research roadmap

1. Run `backend/scripts/live_check_v2.py` with credentials; read the old/new NDVI window values.
2. One stress engine (anomaly-based, cropland-masked, Cloud Score+ masked, per-pixel class areas) feeding the Score tab, dashboard and v2.
3. Obtain a CGWB or India-WRIS well download for Haryana (check the data-dissemination policy first), map its columns, run `load_observations_csv`.
4. Identify the aquifer system of the area from CGWB NAQUIM maps so wells can be screened.
5. HyP3 + MintPy pilot on one subsidence-prone area, then on this area in post-harvest windows.
6. Replace GRACE in the vulnerability and composite permanently (done) and revisit reliability grades (P10).
7. Hindcast validation (section 7), test states once at the end.
8. WMO 1991–2020 climate normals (P12).

## Commits

`900f418` area fix · `fe4d353` seasonal std/min-years · `156036b` same windows + predictive percentile · `ccbe939` groundwater engine · `d948202` v2.0 layer.
