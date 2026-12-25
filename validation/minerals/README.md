# Mineral prospectivity model (exploratory)

Ranks places by how much their satellite features resemble known deposits. **Read `docs/MINERALS.md` first.** No real model has been trained yet; everything here is tested on synthetic data only.

`pip install -r requirements.txt` (training needs no Earth Engine; only `collect_ee.py` does)

| step | script | what it does |
|---|---|---|
| 1 | `make_background.py` | deposits (label 1) + random background (label 0, away from deposits) -> `points.csv` |
| 2 | `collect_ee.py` | features at those points from Earth Engine (**mock-tested only**; run on 50 points first) |
| 3 | `train_cli.py` | spatial-block CV, random-split CV beside it, single-feature baselines, Random Forest and XGBoost, verdict, model card, saved model |
| - | `prospectivity.py` | all the logic (no Earth Engine) |
| - | `test_minerals.py` | `python -m pytest validation/minerals -q` (about 25 s) |

## What the output looks like (SYNTHETIC data, not real deposits)
Two made-up tables with a known truth, to show how the harness answers:

```
synthetic table A: deposits sit where a smooth field is high; iron_oxide and clay both follow it
  status: no_better_than_single_index
  rf: spatial AUC 0.843 (sd 0.039), random-split AUC 0.855, leakage gap 0.012
  single-feature AUCs: iron_oxide 0.819, clay 0.850, the others about 0.5
synthetic table B: deposits in a few tight clusters; every layer only encodes place, nothing about deposits
  status: not_better_than_chance
  rf: spatial AUC 0.405 (sd 0.152), random-split AUC 0.974, leakage gap 0.569
synthetic table B with --buffer-km 0 (blocks only, NOT recommended)
  status: promising_exploratory          <- wrong: there is nothing to find
  rf: spatial AUC 0.807 (sd 0.227)
```
In B a random split reports 0.97 for a model that knows nothing. Blocks alone still report 0.81. The buffer is what brings it down to chance. In A the forest finds nothing a single index does not already give, and says so.

## Rules this pipeline keeps
* Test blocks are never in training, and nor are points within 25 km of a test point. Nothing is tuned on the test folds.
* Rows with missing features are dropped and **counted per class**; unequal dropping is flagged.
* A test fold with one class is skipped and counted, never scored; one scorable fold gives `insufficient_data`.
* The model card never says "validated" and never calls the score a probability.
* Constants (block size, buffer, exclusion distance, margins, forest settings) are ESTIMATES and labelled so in `prospectivity.py`.
