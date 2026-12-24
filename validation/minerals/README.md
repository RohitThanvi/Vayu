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
  rf: spatial AUC 0.854 (sd 0.024), random-split AUC 0.856, leakage gap 0.001
  single-feature AUCs: iron_oxide 0.819, clay 0.850, the other four about 0.5
synthetic table B: deposits in a few tight clusters; features only encode place, nothing about deposits
  status: not_better_than_chance
  rf: spatial AUC 0.559 (sd 0.141), random-split AUC 0.776, leakage gap 0.217
```
In B a random split would have reported 0.78 for a model that knows nothing; the block split shows 0.56. In A the forest finds nothing a single index does not already give, and says so.

## Rules this pipeline keeps
* Test blocks are never in training. Nothing is tuned on them.
* Rows with missing features are dropped and **counted per class**; unequal dropping is flagged.
* A test fold with one class is skipped and counted, never scored; one scorable fold gives `insufficient_data`.
* The model card never says "validated" and never calls the score a probability.
* Constants (block size, exclusion distance, margins, forest settings) are ESTIMATES and labelled so in `prospectivity.py`.
