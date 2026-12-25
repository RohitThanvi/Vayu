# Mineral indicators and the prospectivity model

## What satellites can and cannot do here
Satellites see the top of the surface. They cannot see a metal, and they cannot see ore. What they can sometimes see is the **altered rock around** certain deposit types (iron oxides, clays, alunite, silica), the **structures** that guided the fluids, and the **rock type**. From those you can say where is worth sampling first. You cannot say what is there, how much, or how deep.

## 1. The Spectra tool: Mineral Indicators
`compute_alteration_indicators` with the registry, thresholds, wording and caveats in `backend/app/services/alteration_math.py` (no Earth Engine, unit-tested).

**Six layers** (bare ground only):

| Layer | Formula | Data | Responds to |
|---|---|---|---|
| Iron oxide | B4 / B2 | Sentinel-2, 20 m | hematite, goethite, iron-stained ground |
| Clay / hydroxyl | B11 / B12 | Sentinel-2, 20 m | clays, micas, alunite |
| Ferrous (experimental) | B8A / B11 | Sentinel-2, 20 m | shown only: sources disagree, not used in any view |
| Silica (quartz) | E11² / (E10 × E12) | ASTER GED, 100 m | quartz-rich surfaces, silicification, also sand |
| Carbonate | E13 / E14 | ASTER GED, 100 m | calcite, dolomite, caliche |
| Mafic–ultramafic | E12 × E14³ / E13⁴ | ASTER GED, 100 m | low-silica rock (basalt, gabbro, peridotite) |

**Five views** (flagged where all the layers they need are flagged), each with the commodities the literature generally associates with it:

| View | Needs | Generally associated with |
|---|---|---|
| Alteration system | iron oxide + clay | copper, gold, silver, molybdenum, lead-zinc |
| Iron-rich surface | iron oxide | iron ore, gossans, bauxite and nickel laterite |
| Silica-rich rock | silica | quartz-vein gold, tungsten, tin; also plain quartzite and sand |
| Mafic–ultramafic rock | mafic | chromite, nickel, platinum-group metals |
| Carbonate rock | carbonate | limestone, dolomite, carbonate-hosted lead-zinc |

These are **general geology associations, not tested by Vayu**. **Not covered at all:** lithium, rare earths, uranium, coal, diamonds and most other commodities (they need geophysics, geochemistry or hyperspectral data).

* **Sources** (secondary, retrieved by search; primary papers mostly not read): Ninomiya & Fu 2002 (quartz, carbonate), Ninomiya et al. 2005 (mafic index with carbonate separation n = 3), ISPRS Annals X-5/W4 2025 following van der Meer et al. 2014, ISPRS Archives XLVIII-M-10 2025, Sci. Rep. 13:15058. Laterite and gossan ratios are not included because their formulas could not be retrieved.
* **ASTER GED** (`NASA/ASTER_GED/AG100_003`) is a fixed 2000-2008 clear-sky mean: the thermal layers do not depend on the date window, cannot show recent change and are blocky beside the 20 m layers. Its values are integers scaled by 0.001; the ratios are built to be scale-free.
* **Relative, not absolute**: a pixel is flagged when it is more than 2 AOI standard deviations above that layer's own AOI mean. Published absolute cut-offs are site-specific. A different or larger AOI flags different pixels.
* **ESTIMATES** (not calibrated on any deposit): 2 sigma, NDVI 0.3, the 10 % bare-ground warning, the 100-pixel minimum.
* **Known false alarms**: red soils and laterite, bright dry soil, salt and carbonate crusts, quartz sand, mine tailings and quarries, small roofs and roads.
* **Honest gaps**: a number that could not be computed is "not computed", never 0; a layer with no data or no variation takes its views with it; areas come from `pixelArea`.
* **PDF report**: every picture is embedded (natural colour, six layers, five views), each over the natural-colour scene so masked ground is visible; any that could not be produced are named.
* **Status**: mock-tested only (a recording fake of `ee` checks datasets, bands, exponents, masks and thresholds). It has not been run on live Earth Engine, and not checked against any deposit.

## 2. The model pipeline (`validation/minerals/`)
`make_background.py` -> `collect_ee.py` -> `train_cli.py`; the logic is in `prospectivity.py`.

* **What is learned**: known-deposit locations (label 1) versus random background places (label 0, at least 5 km from any deposit, an ESTIMATE). Background is *unlabelled*, not proven barren. The output is a **relative ranking**, never a probability that a deposit exists.
* **Spatial cross-validation with a buffer**: points are grouped into 25 km blocks (an ESTIMATE); a block is wholly in training or wholly in testing, and training points within 25 km of any test point are removed (also an ESTIMATE). Blocks alone were not enough: on synthetic data that knew nothing about deposits, the block split scored 0.81 and said `promising_exploratory`, because tight deposit clusters straddle block edges. With the buffer it scores 0.40 and says `not_better_than_chance`, while a real synthetic signal barely changes. The ordinary random-split score is reported beside it (`leakage_gap`). The buffer has not been tested on real data, and features that vary very smoothly can still leak over longer distances.
* **Features**: the six layers above plus bare-ground share, elevation and slope.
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
