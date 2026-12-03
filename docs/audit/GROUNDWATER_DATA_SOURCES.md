# Groundwater data sources, access and InSAR feasibility (for VAYU Groundwater Intelligence Engine)

Checked 2026-12-03 from search results and page fetches. Nothing was downloaded: the development sandbox cannot reach these portals. Tags: **[seen]** found in a page or document, **[reported]** stated by a third party (forum, plugin page), **[not verified]** could not be established. Do not treat [reported] and [not verified] items as facts about the services.

## 1. What exists

| Source | What was seen | Access | Terms |
|---|---|---|---|
| **CGWB** (cgwb.gov.in) | Water levels are measured as depth below ground level on a regional scale through a network of monitoring wells, about 25,000 "National Hydrograph Network Stations" **[seen: CGWB page]**; a Lok Sabha answer gives measurement four times a year and about 17,000 stations in another passage **[seen]** (two different figures; confirm which applies). Digital Water Level Recorders with telemetry are being installed **[seen]**. Data are stored in WIMS, run by NWIC, and published through India-WRIS **[seen]**. Year books by state are downloadable; recent four-measurement extracts are posted on the CGWB page **[seen]**. | Downloads via CGWB pages and India-WRIS. No documented public API found **[not verified]** | The CGWB page links a "data dissemination policy" **[seen link, not read]**. Read it before any use or redistribution |
| **India-WRIS** (indiawris.gov.in) | A groundwater module with station-level data. CWC states that unclassified CWC HO and CGWB groundwater data are free to download **[seen: cwc.gov.in]**. The India Data Portal lists a "Groundwater Level" resource, station-level, 1965–2025, retrieved 2025-05-19, with fields including station name/code/type/status, acquisition mode, agency, well type **[seen]** | Portal "Data/Report Download"; the data portal lists the extraction page `indiawris.gov.in/wris/#/groundWater`. A QGIS plugin claims to download WRIS groundwater data directly **[reported]**, implying a programmatic endpoint that is **[not verified]** and unofficial | **Inconsistent** across copies: one India Data Portal resource says "No License Provided", another says "Open Data Commons Attribution License" **[seen]**. A 2020 forum post reports the station download had no coordinates while the map showed locations **[reported, possibly outdated]** |
| **Punjab and Haryana well compilation** (Densmore, Durham; BGS NGDC, doi:10.5285/5c35d22b-2078-4b5f-b02f-d7b03ef49af9) | Well locations and levels collected by the Punjab and Haryana state boards and CGWB, **1974–2010**, pre-monsoon (May–June) and post-monsoon (Oct–Nov), irregular availability, **metres below the top of the well casing** **[seen]** | Download via BGS accession page | Open Government Licence with the acknowledgement "Contains data supplied by permission of the Natural Environment Research Council [year]" **[seen]** |
| **State networks** (Rajasthan, Haryana) | **Not investigated** in this pass | — | — |

### Consequences for the engine

* A long historical baseline for Haryana is available (1974–2010) but ends 16 years before the assessment date; it cannot be current evidence on its own. It is a datum trap: casing-referenced, not ground-referenced. The engine records a `datum` per well and does not compare absolute depths across datums.
* The engine takes well records the caller supplies. `groundwater_intel.load_observations_csv(path, mapping)` maps the caller's column names to the engine's fields, counts and skips bad rows, never zero-fills, never converts units. Real CGWB/WRIS column names are **not** hard-coded because they were not verified from a live download.
* Monitoring frequency (about four readings a year) means each well gives roughly one same-season value per year, so trend tests use annual same-season medians and are typically short: this is why the engine reports a slope as "provisional" below 8 years and refuses a slope below 4 (both ESTIMATE settings).
* Data freshness, nearest-well distance, number of wells, aquifer screening and "wells surround the area" are computed and returned with every result.

## 2. Tier policy (implemented, `groundwater_intel.assess_groundwater`)

| Tier | Condition | Output |
|---|---|---|
| 1 Strong local evidence | ≥ 3 current wells with sufficient same-season history, inside the radius, in the same aquifer (if known), **surrounding** the area | area-wide level-change trend with weighted spread and leave-one-out error |
| 2 Limited local evidence | wells exist inside the radius but too few, too short, stale, or not surrounding the area | well-level findings only, no area value; "a nearby well is NOT representative" |
| 3 Regional context only | no usable wells; GRACE exists | regional storage context with age and stale flag; says nothing about local groundwater |
| 4 No reliable evidence | nothing | "unavailable"; rainfall and soil moisture stay separate |

Groundwater is **never scored** into the composite: no published class limit turning a water-level trend into stress points was verified. Wells in a different or unknown aquifer are excluded when the area's aquifer is supplied; when it is not, the result carries a note that wells were not screened.

For the report area today the result is **Tier 3, stale** (GRACE last month 2024-09-30, 794 days old), because no well data were ingested. That is an honest statement of what VAYU currently holds, not a finding about the aquifer.

## 3. Interpolation

Implemented: inverse-distance weighting with leave-one-out error and weighted spread. Not implemented: ordinary kriging (needs a fitted variogram and enough wells per aquifer; PyKrige is a candidate **[not evaluated]**), spatial regression, aquifer-boundary-aware interpolation beyond a same-aquifer filter. IDW across aquifer boundaries is avoided by the filter, not by geology; real aquifer polygons (CGWB NAQUIM) are needed for more.

## 4. Sentinel-1 InSAR: feasibility

**Verified.** ASF offers on-demand Sentinel-1 interferogram processing (HyP3, GAMMA) and there are published workflows that load HyP3 stacks into MintPy for SBAS time-series analysis **[seen: ASF OpenSARLab MintPy recipe book; NASA Earthdata webinar page, last updated 2025-02-04; open-source InSARHub package wrapping HyP3 + MintPy]**. MintPy is a separate environment from the usual geospatial stack **[seen]**. An Earthdata login is required **[seen in workflow descriptions]**.

**Not verified.** HyP3 job quotas and cost; coherence over rice–wheat fields; any existing deformation product for northern Haryana; whether the area subsides at all.

**Expected limitations (physics, not measured here).** InSAR measures line-of-sight surface displacement, not groundwater depth. Not all depletion compacts the aquifer system; subsidence can have other causes; C-band coherence collapses over growing crops, so usable pixels are likely limited to built-up land, bare fields between crops, and embankments. Seasonal elastic deformation (water-level driven) must be separated from long-term inelastic compaction.

**Role in VAYU.** Corroborating evidence only, supplied through `assess_groundwater(..., insar={...})` and displayed beside the tier. It never changes the tier on its own and never becomes a groundwater depth.

**Pilot plan.** (1) Pick a frame covering the area and a known groundwater-stressed reference site. (2) Request 6–12-day pairs with short temporal baselines for post-harvest windows. (3) Run MintPy SBAS, inspect coherence maps first. (4) Report the share of coherent pixels in the area; if low, state that InSAR cannot corroborate here. (5) Compare any deformation rate with CGWB well trends from the same period before drawing any link.

**Blocker in this session.** `asf.alaska.edu` and Earthdata are not on the sandbox allow-list, and no credentials are available. Nothing was run.

## 5. Other satellite roles (unchanged intent)

SMAP: surface and modelled root-zone soil moisture, not groundwater. GRACE/GRACE-FO: optional regional context, stale-flagged. CHIRPS: rainfall anomaly context; recharge is never inferred from rainfall alone.

## 6. Open questions for the owner

Which state networks matter (Haryana, Rajasthan)? Does the owner have a CGWB or India-WRIS download for Haryana already? Is the data-dissemination policy acceptable for storing and redistributing readings inside VAYU? Which aquifer layer should be used for screening?
