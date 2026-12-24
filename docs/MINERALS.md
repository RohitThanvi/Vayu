# Mineral indicators and the prospectivity model

## What satellites can and cannot do here
Satellites see the top of the surface. They cannot see a metal, and they cannot see ore. What they can sometimes see is the **altered rock around** certain deposit types (iron oxides, clays, alunite, silica), the **structures** that guided the fluids, and the **rock type**. From those you can say where is worth sampling first. You cannot say what is there, how much, or how deep.

## 1. The Spectra tool: Mineral Alteration Indicators
`compute_alteration_indicators` (Sentinel-2) with all decisions in `backend/app/services/alteration_math.py` (no Earth Engine, unit-tested).

| Layer | Ratio | Meaning |
|---|---|---|
| Iron oxide | B4 / B2 | redder surface: iron oxides or iron-stained ground |
| Clay / hydroxyl | B11 / B12 | absorption near 2.2 micrometres: clays, micas, alunite |
| Ferrous (experimental) | B8A / B11 | shown only; sources disagree on this ratio, so it is not in the combined flag |

Formulas were checked against secondary sources found by search (ISPRS Archives XLVIII-M-10 2025, ISPRS Annals X-5/W4 2025, Sci. Rep. 13:15058 2023, a University of Edinburgh MSc thesis); the primary papers were not read.

* **Bare ground only**: NDVI < 0.3 and not WorldCover built-up, snow/ice, water, wetland or mangrove (ratios mean nothing under vegetation or water). The share of the AOI left after masking is reported.
* **Relative, not absolute**: a pixel is flagged when it is more than 2 AOI standard deviations above the AOI's own mean, in both iron oxide and clay. Published absolute cut-offs are site-specific and do not transfer. Because it is relative, a different or larger AOI flags different pixels.
* **ESTIMATES** (not calibrated on any deposit): 2 sigma, NDVI 0.3, the 10 % bare-ground warning, the 100-pixel minimum.
* **Known false alarms**: red soils and laterite (iron oxide is everywhere), bright dry soil, salt and carbonate crusts, mine tailings and quarries, small roofs and roads.
* **Honest gaps**: a number that could not be computed is "not computed", never 0; a ratio with no variation has no anomaly; areas come from `pixelArea`, not pixel counts.
* **Status**: mock-tested only (a recording fake of `ee` checks bands, masks, units and thresholds). It has not been run on live Earth Engine, and not checked against any deposit.

## 2. The model pipeline (`validation/minerals/`)
`make_background.py` -> `collect_ee.py` -> `train_cli.py`; the logic is in `prospectivity.py`.

* **What is learned**: known-deposit locations (label 1) versus random background places (label 0, at least 5 km from any deposit, an ESTIMATE). Background is *unlabelled*, not proven barren. The output is a **relative ranking**, never a probability that a deposit exists.
* **Spatial cross-validation**: points are grouped into 25 km blocks (an ESTIMATE); a block is wholly in training or wholly in testing. The ordinary random-split score is reported beside it; the difference (`leakage_gap`) shows how much a naive split would have flattered the model.
* **Baselines**: each feature alone, direction not flipped. The model has to beat the best single index by 0.02 AUC (an ESTIMATE) or the verdict is `no_better_than_single_index`.
* **Verdicts**: `insufficient_data`, `not_better_than_chance`, `no_better_than_single_index`, `promising_exploratory`. Never "validated": that needs deposits the model has never seen, in a region it was not trained on.
* **Nothing is tuned** on the test folds; the Random Forest and XGBoost settings are fixed defaults (ESTIMATES).
* **Model card** (`*.card.json`): data hash, counts, dropped-row counts per class (a mask that hits deposits and background differently is flagged), metrics, baselines, verdict and the standing caveats.

### What was and was not done
* Done: the pipeline, its tests (synthetic data with known answers, including cases that must come out "no"), and a mock-tested Earth Engine collection script.
* **Not done: no real model exists.** It needs (a) a deposits table for a region and commodity, (b) Earth Engine access to compute features at those points and at background points, and (c) enough deposits (30 or more, in 10 or more blocks). Neither was available where this was built, so no real accuracy number exists and none should be quoted.
* Not in the model: geological maps, structure/lineaments, geophysics. For gold these usually matter more than a band ratio.

## 3. How to produce a first real model
1. Get deposit coordinates for one region and one commodity (for example from the USGS Mineral Resources Data System, or Geological Survey of India / state records; check each source's licence, currency and positional accuracy). Save as `deposits.csv` with `lon,lat`.
2. `python make_background.py --deposits deposits.csv --bbox W S E N --ratio 10 --out points.csv`
3. On Colab or Kaggle with Earth Engine authenticated: `python collect_ee.py --points points.csv --start 2024-10-01 --end 2025-04-30 --out features.csv --project YOUR_PROJECT` (try 50 points first and inspect the output; use a dry-season window for both classes).
4. `python train_cli.py features.csv --commodity gold --out out/gold`, then **read the card first**.
5. Only a `promising_exploratory` card is worth a second look, and then the next step is a different region the model has never seen.
