"""Build the points file for collect_ee.py: your known deposits (label 1) plus random background places (label 0).

  python make_background.py --deposits deposits.csv --bbox 74 24 78 28 --ratio 10 --out points.csv

deposits.csv needs columns lon, lat. Public sources include the USGS Mineral Resources Data System (MRDS) and, for India, Geological Survey of India records;
check each source's licence and its own accuracy statements. Background points are UNLABELLED places, not proven barren ones.
"""
import argparse
import sys

import pandas as pd

import prospectivity as P


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--deposits", required=True); ap.add_argument("--bbox", required=True, nargs=4, type=float, metavar=("W", "S", "E", "N"))
    ap.add_argument("--ratio", type=float, default=10.0, help="background points per deposit (ESTIMATE default 10)")
    ap.add_argument("--exclusion-km", type=float, default=5.0, help="no background this close to a deposit (ESTIMATE default 5)")
    ap.add_argument("--seed", type=int, default=0); ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    dep = pd.read_csv(a.deposits)
    if not {"lon", "lat"} <= set(dep.columns):
        print("deposits CSV needs lon, lat", file=sys.stderr); return 2
    w, s, e, n = a.bbox
    dep = dep[(dep.lon >= w) & (dep.lon <= e) & (dep.lat >= s) & (dep.lat <= n)][["lon", "lat"]].drop_duplicates().assign(label=1)
    bg = P.sample_background(dep, (w, s, e, n), int(round(len(dep) * a.ratio)), a.exclusion_km, a.seed)
    pd.concat([dep, bg], ignore_index=True).to_csv(a.out, index=False)
    print(f"{len(dep)} deposits inside the box + {len(bg)} background points -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
