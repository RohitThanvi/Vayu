"""Train and evaluate the prospectivity model on a features CSV from collect_ee.py (columns lon, lat, label + the model features).

  python train_cli.py features.csv --commodity gold --out out/gold

Writes out/gold.card.json (metrics, baselines, verdict, caveats) and out/gold.joblib. READ THE CARD FIRST: the verdict and the leakage gap say whether the model is worth anything.
"""
import argparse
import json
import os
import sys

import pandas as pd

import prospectivity as P


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("features_csv"); ap.add_argument("--commodity", default="unspecified"); ap.add_argument("--out", required=True)
    ap.add_argument("--block-km", type=float, default=P.BLOCK_KM); ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--buffer-km", type=float, default=P.BUFFER_KM, help="drop training points this close to a test point (ESTIMATE default)")
    ap.add_argument("--models", nargs="+", default=["rf", "xgboost"], choices=["rf", "xgboost"])
    a = ap.parse_args(argv)
    res = P.train(pd.read_csv(a.features_csv), models=a.models, block_km=a.block_km, seed=a.seed, commodity=a.commodity, buffer_km=a.buffer_km)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    paths = P.save(res, a.out)
    c = res.card
    print(f"status: {c['status']}\nreason: {c['reason']}\ndeposits: {c['n_positive']} in {c['positive_blocks']} blocks; background: {c['n_background']}")
    for k, m in (c.get("models") or {}).items():
        print(f"  {k}: spatial AUC {m['spatial_cv']['auc_mean']} (sd {m['spatial_cv']['auc_sd']}), random-split AUC {m['random_cv']['auc_mean']}, leakage gap {m['leakage_gap']}  -> {m['status']}")
    print("single-feature AUCs:", json.dumps(c.get("baselines_single_feature_auc", {})))
    print("wrote", paths)
    return 0


if __name__ == "__main__":
    sys.exit(main())
