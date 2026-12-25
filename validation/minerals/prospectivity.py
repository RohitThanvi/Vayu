"""Mineral prospectivity model: presence-vs-background, evaluated with SPATIAL cross-validation. No Earth Engine in this file.

What the model is, and is not
  * It learns to separate the satellite features at KNOWN deposit locations from the features at random BACKGROUND locations. Background points are not
    "no deposit" points (nobody has proven there is nothing there), so this is a presence-vs-background problem. The output is a RELATIVE RANKING of places
    to look first, never a probability that a deposit exists.
  * Known deposits are biased toward places that were easy to reach and well explored. The model can learn that bias as if it were geology.
  * Neighbouring places look alike and deposits cluster, so an ordinary random train/test split leaks and gives inflated scores. Here the data is split by
    geographic BLOCKS: a block is either wholly in training or wholly in testing, and training points within BUFFER_KM of a test point are removed. The script also
    reports the random-split score next to it, so the size of the leak is visible (`leakage_gap`).
  * Nothing here is tuned on the test folds. Hyper-parameters below are fixed ESTIMATES (reasonable defaults, not optimised).
  * The verdict can say "promising_exploratory" at best. It never says "validated": that needs deposits the model has never seen, in a region it was not trained on.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

# ESTIMATE constants: defaults, not tuned or calibrated.
INDICATOR_FEATURES = ["iron_oxide", "clay", "ferrous", "quartz", "carbonate", "mafic"]       # the same six layers as the Spectra "Mineral Indicators" tool
FEATURES = INDICATOR_FEATURES + ["valid_fraction", "elevation_m", "slope_deg"]               # order is part of the model's contract
BLOCK_KM = 25.0              # geographic block size for spatial CV
BUFFER_KM = 25.0             # training points this close to any test point are removed. Blocks alone still leak when a deposit cluster straddles a block edge: on synthetic
                             # location-only data the block split scored 0.82 with no buffer and 0.40 with 25 km, while a real synthetic signal barely moved (0.85 -> 0.84). Not tested on real data.
N_SPLITS = 5
MIN_POSITIVES = 30           # below this, say "insufficient_data"
MIN_POSITIVE_BLOCKS = 10     # deposits in fewer blocks than this make spatial CV meaningless
BASELINE_MARGIN = 0.02       # the model must beat the best single index by this much AUC to be called more than that index
LEAKAGE_WARN = 0.10          # random-split AUC this far above spatial AUC = the data leaks across neighbours
RF_PARAMS = dict(n_estimators=500, min_samples_leaf=3, max_features="sqrt", class_weight="balanced_subsample", n_jobs=-1)
XGB_PARAMS = dict(n_estimators=300, max_depth=3, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8, eval_metric="logloss")
KM_PER_DEG = 111.32


# ───────────────────────────────────────────────────────────────────────────── geography
def haversine_km(lon1, lat1, lon2, lat2) -> np.ndarray:
    lon1, lat1, lon2, lat2 = map(np.radians, (np.asarray(lon1, float), np.asarray(lat1, float), np.asarray(lon2, float), np.asarray(lat2, float)))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 6371.0088 * 2 * np.arcsin(np.sqrt(a))


def assign_blocks(lon: Sequence[float], lat: Sequence[float], block_km: float = BLOCK_KM) -> np.ndarray:
    """Grid-block id per point. A degree of longitude is shorter away from the equator, so the longitude step is widened by 1/cos(mean latitude)."""
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    step_lat = block_km / KM_PER_DEG
    step_lon = block_km / (KM_PER_DEG * max(math.cos(math.radians(float(np.nanmean(lat)))), 0.05))
    ix, iy = np.floor((lon - np.nanmin(lon)) / step_lon).astype(np.int64), np.floor((lat - np.nanmin(lat)) / step_lat).astype(np.int64)
    return ix * 1_000_003 + iy                     # unique per (ix, iy) cell


def sample_background(deposits: pd.DataFrame, bbox: Tuple[float, float, float, float], n: int, exclusion_km: float = 5.0, seed: int = 0,
                      max_tries: int = 200) -> pd.DataFrame:
    """Random points inside bbox=(west, south, east, north), none within exclusion_km of a known deposit. These are UNLABELLED places, not proven barren ones."""
    w, s, e, nth = bbox
    if not (w < e and s < nth):
        raise ValueError("bbox must be (west, south, east, north) with west < east and south < north")
    rng = np.random.default_rng(seed)
    dlon, dlat = deposits["lon"].to_numpy(float), deposits["lat"].to_numpy(float)
    got_lon: List[float] = []; got_lat: List[float] = []
    for _ in range(max_tries):
        k = max(n * 2, 100)
        lo, la = rng.uniform(w, e, k), rng.uniform(s, nth, k)
        d = np.min(haversine_km(lo[:, None], la[:, None], dlon[None, :], dlat[None, :]), axis=1) if len(dlon) else np.full(k, np.inf)
        keep = d >= exclusion_km
        got_lon += list(lo[keep]); got_lat += list(la[keep])
        if len(got_lon) >= n:
            break
    if len(got_lon) < n:
        raise ValueError(f"Could only place {len(got_lon)} of {n} background points at least {exclusion_km} km from every deposit; widen the bbox or lower the exclusion distance.")
    return pd.DataFrame({"lon": got_lon[:n], "lat": got_lat[:n], "label": 0})


# ───────────────────────────────────────────────────────────────────────────── data
def clean(df: pd.DataFrame, features: Sequence[str] = FEATURES) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Drop rows with a missing or non-finite feature, and say how many of each class went. Vegetated or masked ground returns no features, and if that hits
    deposits and background differently the model would learn the mask, so the counts are reported rather than hidden."""
    missing = [c for c in ["lon", "lat", "label", *features] if c not in df.columns]
    if missing:
        raise ValueError(f"Missing columns: {missing}")
    d = df.copy()
    d["label"] = d["label"].astype(int)
    if not set(d["label"].unique()) <= {0, 1}:
        raise ValueError("label must be 1 (known deposit) or 0 (background)")
    ok = np.isfinite(d[list(features)].to_numpy(float)).all(axis=1) & np.isfinite(d[["lon", "lat"]].to_numpy(float)).all(axis=1)
    info = {"rows_in": int(len(d)), "rows_kept": int(ok.sum()),
            "dropped_positive": int(((~ok) & (d.label == 1)).sum()), "dropped_background": int(((~ok) & (d.label == 0)).sum()),
            "kept_positive": int((ok & (d.label == 1)).sum()), "kept_background": int((ok & (d.label == 0)).sum())}
    d = d[ok].reset_index(drop=True)
    if info["kept_positive"] == 0 or info["kept_background"] == 0:
        raise ValueError(f"After dropping rows with missing features, one class is empty ({info}).")
    pos_drop = info["dropped_positive"] / max(info["dropped_positive"] + info["kept_positive"], 1)
    bg_drop = info["dropped_background"] / max(info["dropped_background"] + info["kept_background"], 1)
    info["dropped_share_positive"], info["dropped_share_background"] = round(pos_drop, 4), round(bg_drop, 4)
    info["mask_differs_between_classes"] = abs(pos_drop - bg_drop) > 0.15
    return d, info


def data_sha256(df: pd.DataFrame, features: Sequence[str] = FEATURES) -> str:
    cols = ["lon", "lat", "label", *features]
    return hashlib.sha256(df[cols].round(6).to_csv(index=False).encode()).hexdigest()


# ───────────────────────────────────────────────────────────────────────────── cross-validation
def spatial_folds(y: np.ndarray, groups: np.ndarray, n_splits: int = N_SPLITS, seed: int = 0, lon: Optional[np.ndarray] = None, lat: Optional[np.ndarray] = None,
                  buffer_km: float = 0.0) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Folds in which a whole geographic block is either in training or in testing, never both. With buffer_km > 0 (needs lon, lat) training points closer than
    that to ANY test point are also removed; the test points are never touched, so every row is still tested exactly once."""
    from sklearn.model_selection import StratifiedGroupKFold
    folds = list(StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=seed).split(np.zeros(len(y)), y, groups))
    for tr, te in folds:
        if set(groups[tr]) & set(groups[te]):
            raise AssertionError("a block appears in both training and testing")
    if buffer_km > 0:
        if lon is None or lat is None:
            raise ValueError("a buffer needs lon and lat")
        lon, lat = np.asarray(lon, float), np.asarray(lat, float)
        folds = [(tr[haversine_km(lon[tr][:, None], lat[tr][:, None], lon[te][None, :], lat[te][None, :]).min(axis=1) >= buffer_km], te) for tr, te in folds]
    return folds


def random_folds(y: np.ndarray, n_splits: int = N_SPLITS, seed: int = 0) -> List[Tuple[np.ndarray, np.ndarray]]:
    from sklearn.model_selection import StratifiedKFold
    return list(StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=seed).split(np.zeros(len(y)), y))


def make_rf(seed: int = 0):
    from sklearn.ensemble import RandomForestClassifier
    return RandomForestClassifier(random_state=seed, **RF_PARAMS)


def make_xgb(seed: int = 0, y: Optional[np.ndarray] = None):
    from xgboost import XGBClassifier                       # optional dependency
    spw = float((y == 0).sum() / max((y == 1).sum(), 1)) if y is not None else 1.0
    return XGBClassifier(random_state=seed, scale_pos_weight=spw, n_jobs=1, **XGB_PARAMS)


def _auc_ap(y_true: np.ndarray, score: np.ndarray) -> Optional[Tuple[float, float]]:
    from sklearn.metrics import average_precision_score, roc_auc_score
    if len(set(y_true.tolist())) < 2:
        return None                                          # a fold with one class has no AUC; it is skipped, never scored as 0.5
    return float(roc_auc_score(y_true, score)), float(average_precision_score(y_true, score))


def evaluate(X: np.ndarray, y: np.ndarray, folds: List[Tuple[np.ndarray, np.ndarray]], build: Callable[[], Any]) -> Dict[str, Any]:
    aucs, aps, skipped = [], [], 0
    oof = np.full(len(y), np.nan)
    for tr, te in folds:
        if len(set(y[tr].tolist())) < 2:                       # nothing to learn from (the buffer can remove every deposit): skipped and counted, never scored
            skipped += 1
            continue
        m = build(); m.fit(X[tr], y[tr])
        s = m.predict_proba(X[te])[:, 1]
        oof[te] = s
        r = _auc_ap(y[te], s)
        if r is None:
            skipped += 1
        else:
            aucs.append(r[0]); aps.append(r[1])
    if not aucs:
        raise ValueError("No fold had both classes in both its training and test parts; use more data, a smaller buffer or fewer folds.")
    return {"auc_mean": round(float(np.mean(aucs)), 4), "auc_sd": round(float(np.std(aucs, ddof=1)) if len(aucs) > 1 else float("nan"), 4), "auc_folds": [round(a, 4) for a in aucs],
            "average_precision_mean": round(float(np.mean(aps)), 4), "folds_scored": len(aucs), "folds_skipped": skipped, "oof_score": oof}


def single_feature_baselines(X: np.ndarray, y: np.ndarray, folds, features: Sequence[str]) -> Dict[str, float]:
    """Mean test-fold AUC of each raw feature used alone, 'higher = more prospective'. Sign is not flipped to flatter a feature, so a feature that points the
    wrong way scores below 0.5, which is itself informative. No model, no tuning."""
    out = {}
    for j, f in enumerate(features):
        a = [r[0] for _, te in folds if (r := _auc_ap(y[te], X[te, j])) is not None]
        out[f] = round(float(np.mean(a)), 4) if a else float("nan")
    return out


# ───────────────────────────────────────────────────────────────────────────── the verdict
def verdict(n_pos: int, n_pos_blocks: int, model_auc_mean: float, model_auc_sd: float, best_baseline_auc: float, leakage_gap: float) -> Tuple[str, str]:
    """(status, one-sentence reason). 'promising_exploratory' is the best it can say."""
    if n_pos < MIN_POSITIVES:
        return "insufficient_data", f"Only {n_pos} known deposits (need at least {MIN_POSITIVES}); the scores below are not reliable."
    if n_pos_blocks < MIN_POSITIVE_BLOCKS:
        return "insufficient_data", f"The deposits fall in only {n_pos_blocks} geographic blocks (need at least {MIN_POSITIVE_BLOCKS}); spatial testing is not meaningful."
    if model_auc_sd != model_auc_sd:                                  # NaN: fewer than two folds could be scored, so the spread is unknown
        return "insufficient_data", "Fewer than two test folds could be scored, so the spread of the AUC is unknown."
    sd = model_auc_sd
    if model_auc_mean - sd <= 0.5:
        return "not_better_than_chance", f"Spatial-CV AUC {model_auc_mean:.3f} (sd {sd:.3f}) is not clearly above 0.5."
    if model_auc_mean < best_baseline_auc + BASELINE_MARGIN:
        return "no_better_than_single_index", f"Spatial-CV AUC {model_auc_mean:.3f} is no better than the best single index ({best_baseline_auc:.3f}) by {BASELINE_MARGIN}."
    return "promising_exploratory", f"Spatial-CV AUC {model_auc_mean:.3f} (sd {sd:.3f}) beats the best single index ({best_baseline_auc:.3f}). Exploratory only: not tested on an independent region."


CARD_CAVEATS = [
    "Scores are a RELATIVE RANKING for choosing where to look first, not the probability that a deposit exists.",
    "Background points are unlabelled places, not proven barren ones; AUC here measures separation of known deposits from background.",
    "Known deposits are biased to places that were reachable and explored; the model may be learning exploration effort.",
    "Evaluated by geographic blocks inside the training region only. It has not been tested on a different region, which is what would be needed before relying on it.",
    "Hyper-parameters are fixed defaults (ESTIMATES), not tuned. Features cover surface properties only; geology, structure and depth are not in the model.",
    "A satellite-derived score does not detect metals or ore.",
]


# ───────────────────────────────────────────────────────────────────────────── the whole run
@dataclass
class TrainResult:
    card: Dict[str, Any]
    model: Any
    model_name: str


def train(df: pd.DataFrame, *, features: Sequence[str] = FEATURES, models: Sequence[str] = ("rf", "xgboost"), block_km: float = BLOCK_KM,
          n_splits: int = N_SPLITS, seed: int = 0, commodity: str = "unspecified", note: str = "", buffer_km: float = BUFFER_KM) -> TrainResult:
    d, info = clean(df, features)
    X, y = d[list(features)].to_numpy(float), d["label"].to_numpy(int)
    groups = assign_blocks(d["lon"], d["lat"], block_km)
    n_pos, n_pos_blocks = int(y.sum()), int(len(set(groups[y == 1].tolist())))
    card: Dict[str, Any] = {
        "commodity": commodity, "note": note, "features": list(features), "seed": seed, "block_km": block_km, "buffer_km": buffer_km, "n_splits": n_splits, "data_sha256": data_sha256(d, features),
        "rows": info, "n_positive": n_pos, "n_background": int((y == 0).sum()), "positive_blocks": n_pos_blocks, "total_blocks": int(len(set(groups.tolist()))),
        "score_meaning": "relative ranking, not a probability", "caveats": list(CARD_CAVEATS),
    }
    if info["mask_differs_between_classes"]:
        card["caveats"].insert(0, f"Rows with missing features were dropped at different rates ({info['dropped_share_positive']:.0%} of deposits vs {info['dropped_share_background']:.0%} of background), so the model may partly learn the data mask.")
    if n_pos < n_splits or n_pos_blocks < n_splits:
        card["status"], card["reason"] = "insufficient_data", f"Only {n_pos} deposits in {n_pos_blocks} blocks: cannot form {n_splits} spatial folds with deposits in each."
        card["models"] = {}
        return TrainResult(card, None, "none")

    sp = spatial_folds(y, groups, n_splits, seed, d["lon"].to_numpy(), d["lat"].to_numpy(), buffer_km)
    rd = random_folds(y, n_splits, seed)
    if buffer_km > 0:
        unbuffered = spatial_folds(y, groups, n_splits, seed)
        card["mean_training_rows_removed_by_buffer"] = round(float(np.mean([len(a[0]) - len(b[0]) for a, b in zip(unbuffered, sp)])), 1)
    card["baselines_single_feature_auc"] = single_feature_baselines(X, y, sp, features)
    best_base = max((v for v in card["baselines_single_feature_auc"].values() if v == v), default=0.5)
    builders = {"rf": lambda: make_rf(seed)}
    if "xgboost" in models:
        try:
            import xgboost  # noqa: F401
            builders["xgboost"] = lambda: make_xgb(seed, y)
        except ImportError:
            card["caveats"].append("xgboost is not installed, so only the Random Forest was run.")
    builders = {k: v for k, v in builders.items() if k in models}
    results: Dict[str, Any] = {}
    for name, b in builders.items():
        s_res, r_res = evaluate(X, y, sp, b), evaluate(X, y, rd, b)
        gap = round(r_res["auc_mean"] - s_res["auc_mean"], 4)
        v, why = verdict(n_pos, n_pos_blocks, s_res["auc_mean"], s_res["auc_sd"], best_base, gap)
        s_res.pop("oof_score"); r_res.pop("oof_score")
        results[name] = {"spatial_cv": s_res, "random_cv": r_res, "leakage_gap": gap, "leakage_warning": gap > LEAKAGE_WARN, "status": v, "reason": why}
    card["models"] = results
    order = {"promising_exploratory": 3, "no_better_than_single_index": 2, "not_better_than_chance": 1, "insufficient_data": 0}
    best = max(results, key=lambda k: (order[results[k]["status"]], results[k]["spatial_cv"]["auc_mean"]))
    card["best_model"], card["status"], card["reason"] = best, results[best]["status"], results[best]["reason"]
    final = builders[best](); final.fit(X, y)
    return TrainResult(card, final, best)


def score(model: Any, df: pd.DataFrame, features: Sequence[str] = FEATURES) -> pd.DataFrame:
    """Relative ranking for new places: rank_percentile 100 = highest-scoring in this batch. Refuses a table with missing feature columns; rows with missing values get no score (None)."""
    missing = [c for c in features if c not in df.columns]
    if missing:
        raise ValueError(f"Missing feature columns: {missing}")
    X = df[list(features)].to_numpy(float)
    ok = np.isfinite(X).all(axis=1)
    out = df.copy(); out["score"] = np.nan
    if ok.any():
        out.loc[ok, "score"] = model.predict_proba(X[ok])[:, 1]
    out["rank_percentile"] = out["score"].rank(pct=True) * 100
    return out


def save(result: TrainResult, prefix: str) -> Dict[str, str]:
    import joblib
    paths = {"card": f"{prefix}.card.json"}
    with open(paths["card"], "w", encoding="utf-8") as f:
        json.dump(result.card, f, indent=2, default=lambda o: None if (isinstance(o, float) and o != o) else str(o))
    if result.model is not None:
        paths["model"] = f"{prefix}.joblib"
        joblib.dump(result.model, paths["model"])
    return paths
