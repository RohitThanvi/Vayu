"""Tests for the mineral prospectivity pipeline. All data here is SYNTHETIC, built so the right answer is known, including cases where the pipeline must say "no".
Passing these shows the harness measures what it claims to (spatial blocks, leakage gap, baselines, verdicts). It shows NOTHING about real deposits: no real model has been trained.
Earth Engine is replaced by a recording fake (collect_ee.py is MOCK-TESTED ONLY).   Run:  python -m pytest validation/minerals -q"""
import importlib.util
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
pytest.importorskip("sklearn")
import collect_ee as C  # noqa: E402
import make_background as MB  # noqa: E402
import prospectivity as P  # noqa: E402
import train_cli as TC  # noqa: E402


# ───────────────────────────────────────────────────────────────────────────── synthetic data
def _field(lon, lat):
    return (np.sin(lon * 1.7) + np.cos(lat * 1.3) + 0.6 * np.sin((lon + lat) * 0.9))


def make_table(kind: str, seed: int = 0, n_pos: int = 120, n_bg: int = 1200) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    W, S, E, N = 75.0, 24.0, 80.0, 29.0
    bg = pd.DataFrame({"lon": rng.uniform(W, E, n_bg), "lat": rng.uniform(S, N, n_bg), "label": 0})
    if kind == "clustered_noise":                                           # deposits in a few tight clusters, features are only smooth functions of place
        centres = [(rng.uniform(W + 0.5, E - 0.5), rng.uniform(S + 0.5, N - 0.5)) for _ in range(8)]
        pos = pd.concat([pd.DataFrame({"lon": c[0] + rng.normal(0, 0.05, n_pos // 8), "lat": c[1] + rng.normal(0, 0.05, n_pos // 8), "label": 1}) for c in centres], ignore_index=True)
    else:                                                                   # deposits where a smooth latent field is high
        cand = pd.DataFrame({"lon": rng.uniform(W, E, 20000), "lat": rng.uniform(S, N, 20000)})
        p = np.exp(2.5 * _field(cand.lon.to_numpy(), cand.lat.to_numpy())); p /= p.sum()
        pick = rng.choice(len(cand), n_pos, replace=False, p=p)
        pos = cand.iloc[pick].assign(label=1).reset_index(drop=True)
    df = pd.concat([pos, bg], ignore_index=True)
    f = _field(df.lon.to_numpy(), df.lat.to_numpy()); n = len(df)
    noise = lambda: rng.normal(size=n)  # noqa: E731
    if kind == "signal":                                                    # iron oxide and clay both carry the latent field
        df["iron_oxide"], df["clay"] = 1.0 * f + noise(), 0.9 * f + noise()
    elif kind == "one_feature":                                             # only iron oxide carries it, strongly
        df["iron_oxide"], df["clay"] = 1.6 * f + 0.4 * noise(), noise()
    elif kind == "clustered_noise":                                         # features encode LOCATION (smooth in space) but know nothing about deposits
        df["iron_oxide"] = np.sin(df.lon * 3.1) + np.cos(df.lat * 2.7) + 0.05 * noise()
        df["clay"] = np.cos(df.lon * 2.3 + df.lat * 1.9) + 0.05 * noise()
        # real satellite layers are ALL smooth in space, so every indicator here encodes place (and still knows nothing about deposits)
        for j, c in enumerate(("ferrous", "quartz", "carbonate", "mafic")):
            df[c] = np.sin(df.lon * (1.9 + 0.6 * j)) * np.cos(df.lat * (2.1 + 0.4 * j)) + 0.05 * noise()
    elif kind == "pure_noise":
        df["iron_oxide"], df["clay"] = noise(), noise()
    for c in P.FEATURES:                                                    # every other feature is pure noise
        if c not in df.columns:
            df[c] = noise()
    return df


@pytest.fixture(autouse=True)
def _fast_models(monkeypatch):
    """Fewer trees so the suite runs in seconds. The thresholds below are about the harness, not about forest size."""
    monkeypatch.setattr(P, "RF_PARAMS", dict(P.RF_PARAMS, n_estimators=60))
    monkeypatch.setattr(P, "XGB_PARAMS", dict(P.XGB_PARAMS, n_estimators=60))


@pytest.fixture(scope="module")
def signal():
    return P.train(make_table("signal", 0), models=("rf",), commodity="synthetic")


# ───────────────────────────────────────────────────────────────────────────── geography
def test_blocks_group_nearby_points_and_split_far_ones_at_about_the_block_size():
    lon = np.array([75.00, 75.01, 75.02, 75.60, 76.50]); lat = np.array([25.00, 25.01, 25.02, 25.00, 25.00])
    b = P.assign_blocks(lon, lat, block_km=25.0)
    assert b[0] == b[1] == b[2], "three points within ~3 km share a block"
    assert len({b[0], b[3], b[4]}) == 3, "~60 km and ~140 km away are other blocks"


def test_a_degree_of_longitude_is_shorter_at_high_latitude_so_blocks_are_wider_in_degrees_there():
    lat_lo, lat_hi = np.array([0.0, 0.0, 0.0]), np.array([60.0, 60.0, 60.0])
    lon = np.array([10.0, 10.20, 10.40])                                    # 0.2 deg = 22 km at the equator, 11 km at 60 N
    assert len(set(P.assign_blocks(lon, lat_lo, 25.0).tolist())) >= 2 and len(set(P.assign_blocks(lon, lat_hi, 25.0).tolist())) == 1


def test_haversine_matches_known_distances():
    assert P.haversine_km(0, 0, 0, 1) == pytest.approx(111.19, abs=0.1) and P.haversine_km(75, 26, 75, 26) == 0
    assert P.haversine_km(72.8777, 19.076, 77.2090, 28.6139) == pytest.approx(1153, abs=15)        # Mumbai to Delhi, roughly


def test_background_points_stay_in_the_box_away_from_deposits_and_are_reproducible():
    dep = pd.DataFrame({"lon": [76.0, 77.0], "lat": [26.0, 27.0]})
    a = P.sample_background(dep, (75, 25, 78, 28), 300, exclusion_km=5.0, seed=3); b = P.sample_background(dep, (75, 25, 78, 28), 300, exclusion_km=5.0, seed=3)
    assert len(a) == 300 and (a.label == 0).all() and a.equals(b)
    assert a.lon.between(75, 78).all() and a.lat.between(25, 28).all()
    d = P.haversine_km(a.lon.to_numpy()[:, None], a.lat.to_numpy()[:, None], dep.lon.to_numpy()[None, :], dep.lat.to_numpy()[None, :]).min(axis=1)
    assert d.min() >= 5.0, f"closest background to a deposit: {d.min():.2f} km"
    assert not a.equals(P.sample_background(dep, (75, 25, 78, 28), 300, 5.0, seed=4))


def test_background_that_cannot_be_placed_is_an_error_not_a_short_table():
    dep = pd.DataFrame({"lon": [76.5], "lat": [26.5]})
    with pytest.raises(ValueError, match="Could only place"):
        P.sample_background(dep, (76.45, 26.45, 76.55, 26.55), 50, exclusion_km=50.0)
    with pytest.raises(ValueError, match="west < east"):
        P.sample_background(dep, (78, 25, 75, 28), 10)


# ───────────────────────────────────────────────────────────────────────────── cleaning
def test_rows_with_missing_features_are_dropped_and_counted_per_class():
    df = make_table("signal", 1, 60, 300)
    df.loc[df.index[:5], "clay"] = np.nan; df.loc[df.index[-20:], "slope_deg"] = np.inf
    d, info = P.clean(df)
    assert len(d) == len(df) - 25 and info["dropped_positive"] == 5 and info["dropped_background"] == 20 and info["kept_positive"] == 55 and info["kept_background"] == 280
    assert np.isfinite(d[P.FEATURES].to_numpy()).all()


def test_masking_that_hits_the_two_classes_differently_is_flagged_not_hidden():
    df = make_table("signal", 1, 100, 300)
    df.loc[df.label == 1, "iron_oxide"] = np.where(np.arange((df.label == 1).sum()) % 2 == 0, np.nan, df.loc[df.label == 1, "iron_oxide"])    # half the deposits lose their features
    d, info = P.clean(df)
    assert info["mask_differs_between_classes"] is True and info["dropped_share_positive"] == pytest.approx(0.5)
    r = P.train(df, models=("rf",))
    assert "may partly learn the data mask" in r.card["caveats"][0]


def test_bad_tables_are_refused_with_the_reason():
    df = make_table("signal", 1, 60, 300)
    with pytest.raises(ValueError, match="Missing columns"):
        P.clean(df.drop(columns=["clay"]))
    with pytest.raises(ValueError, match="label must be 1"):
        P.clean(df.assign(label=df.label * 2))
    with pytest.raises(ValueError, match="one class is empty"):
        P.clean(df.assign(iron_oxide=np.where(df.label == 1, np.nan, df.iron_oxide)))


# ───────────────────────────────────────────────────────────────────────────── spatial validation
def test_no_block_is_ever_in_both_training_and_testing_and_every_test_fold_has_deposits():
    df = make_table("signal", 2); d, _ = P.clean(df)
    y = d.label.to_numpy(); g = P.assign_blocks(d.lon, d.lat, 25.0)
    folds = P.spatial_folds(y, g, 5, seed=0)
    assert len(folds) == 5
    for tr, te in folds:
        assert not (set(g[tr]) & set(g[te])) and y[te].sum() > 0 and y[tr].sum() > 0
    assert sorted(np.concatenate([te for _, te in folds]).tolist()) == list(range(len(y))), "every row is tested exactly once"


def test_the_buffer_removes_training_points_close_to_any_test_point_and_leaves_the_test_points_alone():
    df = make_table("signal", 2); d, _ = P.clean(df)
    y = d.label.to_numpy(); lon, lat = d.lon.to_numpy(), d.lat.to_numpy(); g = P.assign_blocks(lon, lat, 25.0)
    plain, buf = P.spatial_folds(y, g, 5, 0), P.spatial_folds(y, g, 5, 0, lon, lat, 25.0)
    removed = 0
    for (ptr, pte), (btr, bte) in zip(plain, buf):
        assert np.array_equal(pte, bte) and set(btr) <= set(ptr)
        dist = P.haversine_km(lon[btr][:, None], lat[btr][:, None], lon[bte][None, :], lat[bte][None, :]).min(axis=1)
        assert dist.min() >= 25.0
        gone = np.array(sorted(set(ptr) - set(btr)))
        assert P.haversine_km(lon[gone][:, None], lat[gone][:, None], lon[bte][None, :], lat[bte][None, :]).min(axis=1).max() < 25.0, "only points inside the buffer are removed"
        removed += len(gone)
    assert removed > 0
    with pytest.raises(ValueError, match="needs lon and lat"):
        P.spatial_folds(y, g, 5, 0, buffer_km=25.0)


def test_a_random_split_does_share_blocks_between_train_and_test_which_is_the_leak():
    df = make_table("signal", 2); d, _ = P.clean(df)
    g = P.assign_blocks(d.lon, d.lat, 25.0)
    shared = [len(set(g[tr]) & set(g[te])) for tr, te in P.random_folds(d.label.to_numpy(), 5, 0)]
    assert min(shared) > 5


# ───────────────────────────────────────────────────────────────────────────── the verdicts, on data where the answer is known
def test_real_signal_is_found_under_spatial_cv_and_beats_chance_clearly(signal):
    m = signal.card["models"]["rf"]
    assert m["spatial_cv"]["auc_mean"] > 0.72, m["spatial_cv"]
    assert m["spatial_cv"]["folds_scored"] == 5 and m["spatial_cv"]["average_precision_mean"] > 0.15      # base rate is 1/11 = 0.09
    assert signal.card["baselines_single_feature_auc"]["iron_oxide"] > 0.65 and signal.card["baselines_single_feature_auc"]["slope_deg"] < 0.6


def test_a_feature_pointing_the_wrong_way_scores_below_half_it_is_not_flipped_to_look_good():
    df = make_table("signal", 0); df["iron_oxide"] = -df["iron_oxide"]
    d, _ = P.clean(df); y = d.label.to_numpy(); X = d[P.FEATURES].to_numpy(float)
    base = P.single_feature_baselines(X, y, P.spatial_folds(y, P.assign_blocks(d.lon, d.lat, 25.0), 5, 0), P.FEATURES)
    assert base["iron_oxide"] < 0.40 and base["clay"] > 0.60


def test_a_dataset_with_no_signal_is_not_called_promising():
    r = P.train(make_table("pure_noise", 3), models=("rf",))
    m = r.card["models"]["rf"]
    assert 0.35 < m["spatial_cv"]["auc_mean"] < 0.65 and r.card["status"] in ("not_better_than_chance", "no_better_than_single_index") and r.card["status"] != "promising_exploratory"


def test_clustered_deposits_with_location_only_features_show_a_big_leakage_gap_and_no_promise():
    r = P.train(make_table("clustered_noise", 4), models=("rf",))
    m = r.card["models"]["rf"]
    assert m["random_cv"]["auc_mean"] - m["spatial_cv"]["auc_mean"] > 0.20, (m["random_cv"]["auc_mean"], m["spatial_cv"]["auc_mean"])
    assert m["leakage_gap"] == round(m["random_cv"]["auc_mean"] - m["spatial_cv"]["auc_mean"], 4) and m["leakage_warning"] is True
    assert m["spatial_cv"]["auc_mean"] < 0.62, "data that knows nothing about deposits must not look informative"
    assert r.card["status"] != "promising_exploratory" and r.card["buffer_km"] == P.BUFFER_KM and r.card["mean_training_rows_removed_by_buffer"] > 0


def test_without_the_buffer_the_block_split_alone_still_leaks_on_that_data_which_is_why_it_is_there():
    r = P.train(make_table("clustered_noise", 4), models=("rf",), buffer_km=0)
    assert r.card["models"]["rf"]["spatial_cv"]["auc_mean"] > 0.70 and "mean_training_rows_removed_by_buffer" not in r.card


def test_when_one_index_does_all_the_work_the_model_is_not_credited_with_more():
    r = P.train(make_table("one_feature", 5), models=("rf",))
    assert r.card["baselines_single_feature_auc"]["iron_oxide"] > 0.7
    assert r.card["status"] == "no_better_than_single_index", (r.card["status"], r.card["reason"])


def test_too_few_deposits_or_too_few_blocks_is_insufficient_data_with_the_number():
    few = P.train(make_table("signal", 6, n_pos=20, n_bg=200), models=("rf",))
    assert few.card["status"] == "insufficient_data" and "Only 20 known deposits (need at least 30)" in few.card["reason"]
    tiny = P.train(make_table("signal", 6, n_pos=3, n_bg=60), models=("rf",))
    assert tiny.card["status"] == "insufficient_data" and tiny.model is None and tiny.card["models"] == {}
    # many deposits but all in one place: only a handful of blocks
    df = make_table("signal", 6, n_pos=80, n_bg=400); pos = df.label == 1
    df.loc[pos, "lon"] = 76.0 + np.random.default_rng(0).normal(0, 0.02, pos.sum()); df.loc[pos, "lat"] = 26.0 + np.random.default_rng(1).normal(0, 0.02, pos.sum())
    one_place = P.train(df, models=("rf",))
    assert one_place.card["status"] == "insufficient_data" and one_place.card["models"] == {} and one_place.model is None and "spatial folds" in one_place.card["reason"]


def test_a_test_fold_with_one_class_is_skipped_and_counted_never_scored_as_a_number():
    assert P._auc_ap(np.array([0, 0, 0]), np.array([.1, .2, .3])) is None
    d, _ = P.clean(make_table("signal", 0, 60, 300)); X, y = d[P.FEATURES].to_numpy(float), d.label.to_numpy()
    idx = np.arange(len(y)); pos, neg = idx[y == 1], idx[y == 0]
    folds = [(np.concatenate([pos[:40], neg[:200]]), np.concatenate([pos[40:], neg[200:]])), (np.concatenate([pos, neg[:100]]), neg[100:200])]       # the second test fold has no deposits
    r = P.evaluate(X, y, folds, lambda: P.make_rf(0))
    assert r["folds_scored"] == 1 and r["folds_skipped"] == 1 and len(r["auc_folds"]) == 1 and r["auc_sd"] != r["auc_sd"], "one scored fold: the spread is unknown (NaN), not 0"
    with pytest.raises(ValueError, match="No fold had both classes"):
        P.evaluate(X, y, [(np.concatenate([pos, neg[:100]]), neg[100:150])], lambda: P.make_rf(0))
    # a training part with one class (the buffer can do this) is skipped and counted, not fitted
    one_sided = [(pos, np.concatenate([pos[:5], neg[:50]])), (np.concatenate([pos[:40], neg[:200]]), np.concatenate([pos[40:], neg[200:]]))]
    r2 = P.evaluate(X, y, one_sided, lambda: P.make_rf(0))
    assert r2["folds_skipped"] == 1 and r2["folds_scored"] == 1
    with pytest.raises(ValueError, match="No fold had both classes"):
        P.evaluate(X, y, [(pos, neg[:50])], lambda: P.make_rf(0))


def test_the_verdict_function_rules_one_by_one():
    v = P.verdict
    assert v(10, 20, .9, .02, .5, 0)[0] == "insufficient_data" and v(100, 4, .9, .02, .5, 0)[0] == "insufficient_data"
    assert v(100, 20, .52, .05, .5, 0)[0] == "not_better_than_chance" and v(100, 20, .45, .01, .5, 0)[0] == "not_better_than_chance"
    assert v(100, 20, .80, .03, .79, 0)[0] == "no_better_than_single_index" and v(100, 20, .80, .03, .70, 0)[0] == "promising_exploratory"
    nan = float("nan")
    assert v(100, 20, .99, nan, .5, 0)[0] == "insufficient_data" and "spread of the AUC is unknown" in v(100, 20, .99, nan, .5, 0)[1], "one scorable fold cannot support a verdict, however good it looks"
    assert "validated" not in " ".join(v(100, 20, .99, .0, .5, 0)).lower().replace("not validated", "")


# ───────────────────────────────────────────────────────────────────────────── the card, the model and scoring
def test_the_card_states_the_limits_and_never_claims_validation_or_probability(signal):
    c = signal.card
    text = json.dumps(c).lower()
    assert "validated" not in text.replace("not been tested on a different region", "") and "probability that a deposit exists" in text
    assert c["score_meaning"] == "relative ranking, not a probability" and len(c["data_sha256"]) == 64 and c["features"] == P.FEATURES
    assert any("unlabelled places" in x for x in c["caveats"]) and any("does not detect metals or ore" in x for x in c["caveats"]) and any("exploration" in x for x in c["caveats"])
    assert c["rows"]["rows_in"] == 1320 and c["n_positive"] == 120 and c["n_background"] == 1200


def test_same_seed_same_numbers_and_a_changed_row_changes_the_data_hash():
    df = make_table("signal", 7)
    a, b = P.train(df, models=("rf",), seed=1), P.train(df, models=("rf",), seed=1)
    assert a.card["models"]["rf"]["spatial_cv"]["auc_folds"] == b.card["models"]["rf"]["spatial_cv"]["auc_folds"] and a.card["data_sha256"] == b.card["data_sha256"]
    df2 = df.copy(); df2.loc[0, "iron_oxide"] += 0.01
    assert P.train(df2, models=("rf",), seed=1).card["data_sha256"] != a.card["data_sha256"]


def test_scoring_ranks_new_places_refuses_missing_columns_and_leaves_unknowns_unscored(signal):
    new = make_table("signal", 9, 20, 80).drop(columns=["label"])
    new.loc[3, "clay"] = np.nan
    s = P.score(signal.model, new)
    assert s.score.notna().sum() == len(new) - 1 and np.isnan(s.loc[3, "score"]) and np.isnan(s.loc[3, "rank_percentile"])
    assert s.rank_percentile.max() == 100 and s.score.dropna().between(0, 1).all()
    with pytest.raises(ValueError, match="Missing feature columns"):
        P.score(signal.model, new.drop(columns=["slope_deg"]))
    hi = s.sort_values("score").tail(15).index; lo = s.sort_values("score").head(15).index
    truth = make_table("signal", 9, 20, 80)
    assert truth.loc[hi, "label"].mean() >= truth.loc[lo, "label"].mean()


def test_xgboost_runs_when_installed_and_is_reported_alongside_the_forest():
    pytest.importorskip("xgboost")
    r = P.train(make_table("signal", 0), models=("rf", "xgboost"))
    assert set(r.card["models"]) == {"rf", "xgboost"} and r.card["models"]["xgboost"]["spatial_cv"]["auc_mean"] > 0.7 and r.card["best_model"] in ("rf", "xgboost")


def test_save_and_reload_keeps_the_scores_and_writes_a_readable_card(tmp_path, signal):
    import joblib
    paths = P.save(signal, str(tmp_path / "m"))
    card = json.loads(Path(paths["card"]).read_text())
    assert card["status"] == signal.card["status"] and card["features"] == P.FEATURES
    m2 = joblib.load(paths["model"]); X = make_table("signal", 8, 10, 40)[P.FEATURES].to_numpy()
    assert np.allclose(m2.predict_proba(X), signal.model.predict_proba(X))
    nomodel = P.save(P.train(make_table("signal", 6, n_pos=3, n_bg=60), models=("rf",)), str(tmp_path / "none"))
    assert "model" not in nomodel and Path(nomodel["card"]).exists()


# ───────────────────────────────────────────────────────────────────────────── command-line scripts
def test_make_background_writes_deposits_plus_ratio_background_inside_the_box(tmp_path):
    dep = pd.DataFrame({"lon": [75.5, 76.5, 77.5, 90.0], "lat": [25.5, 26.5, 27.5, 10.0]}); dep.to_csv(tmp_path / "d.csv", index=False)
    assert MB.main(["--deposits", str(tmp_path / "d.csv"), "--bbox", "75", "25", "78", "28", "--ratio", "10", "--out", str(tmp_path / "p.csv")]) == 0
    p = pd.read_csv(tmp_path / "p.csv")
    assert (p.label == 1).sum() == 3 and (p.label == 0).sum() == 30, "the deposit outside the box is left out"
    pd.DataFrame({"x": [1]}).to_csv(tmp_path / "bad.csv", index=False)
    assert MB.main(["--deposits", str(tmp_path / "bad.csv"), "--bbox", "75", "25", "78", "28", "--out", str(tmp_path / "q.csv")]) == 2


def test_train_cli_prints_the_verdict_and_writes_both_files(tmp_path, capsys):
    make_table("signal", 0).to_csv(tmp_path / "f.csv", index=False)
    assert TC.main([str(tmp_path / "f.csv"), "--out", str(tmp_path / "out" / "gold"), "--commodity", "gold", "--models", "rf"]) == 0
    out = capsys.readouterr().out
    assert "status:" in out and "leakage gap" in out and "single-feature AUCs" in out
    assert (tmp_path / "out" / "gold.card.json").exists() and (tmp_path / "out" / "gold.joblib").exists()


# ───────────────────────────────────────────────────────────────────────────── collect_ee.py against a recording fake (MOCK-TESTED ONLY)
class N:
    def __init__(self, desc, **extra):
        self.desc = desc; self.__dict__.update(extra)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: N(f"{self.desc}.{name}({', '.join(map(_s, a))})", **({"members": self.members} if "members" in self.__dict__ else {}))

    def reduceRegions(self, collection=None, reducer=None, scale=None):
        RECORD.append((self.desc, scale, [m.props["row"] for m in collection.members]))
        return SimpleNamespace(getInfo=lambda: {"features": [{"properties": RESPOND(m.props["row"])} for m in collection.members]})


def _s(x):
    return x.desc if isinstance(x, N) else (f"[{', '.join(map(_s, x))}]" if isinstance(x, (list, tuple)) else str(x))


RECORD: list = []
RESPOND = lambda row: {"row": row, "iron_oxide": 1.1, "clay": 1.4, "ferrous": 0.9, "quartz": 1.02, "carbonate": 1.01, "mafic": 0.99, "valid": 0.8, "elevation_m": 410.0, "slope_deg": 3.5}  # noqa: E731


def fake_ee():
    ee = SimpleNamespace()
    ee.ImageCollection = lambda name: N(f"IC({name})")
    class _Image:
        def __call__(self, name): return N(f"Image({name})")
        @staticmethod
        def cat(imgs): return N(f"cat({', '.join(map(_s, imgs))})")
    ee.Image = _Image()
    ee.Terrain = SimpleNamespace(slope=lambda dem: N(f"slope({dem.desc})"))
    ee.Geometry = SimpleNamespace(Point=lambda xy: N(f"Point({xy[0]:.4f},{xy[1]:.4f})"))
    ee.Feature = lambda geom, props: N(f"Feature({geom.desc})", props=props)
    ee.FeatureCollection = lambda feats: N("FC", members=feats)
    ee.Reducer = SimpleNamespace(mean=lambda: N("mean"))
    return ee


def test_collect_uses_the_same_bands_masks_and_constants_as_the_spectra_tool():
    spec = importlib.util.spec_from_file_location("alteration_math", HERE.parents[1] / "backend" / "app" / "services" / "alteration_math.py")
    AM = importlib.util.module_from_spec(spec); spec.loader.exec_module(AM)
    assert C.SPECS == {k: (d["source"], d["num"], d["den"]) for k, d in AM.INDICATORS.items()}, "same sources, bands and exponents as the tool"
    assert C.NDVI_MASK_MAX == AM.NDVI_MASK_MAX and C.EXCLUDED_WORLDCOVER == AM.EXCLUDED_WORLDCOVER and C.SCALE_M == AM.SCALE_M and (C.S2, C.GED) == (AM.S2, AM.GED)
    assert P.INDICATOR_FEATURES == list(AM.INDICATORS) and P.FEATURES[:6] == list(AM.INDICATORS) and P.FEATURES[6:] == ["valid_fraction", "elevation_m", "slope_deg"]
    tool_source = (HERE.parents[1] / "backend" / "app" / "services" / "gee_remote_sensing.py").read_text()
    assert f'GED_ID = "{C.GED_ID}"' in tool_source, "the same thermal dataset id as the tool"


def test_collect_builds_the_documented_image_and_restores_the_dem_projection_before_slope():
    img = C.build_feature_image(fake_ee(), "2024-10-01", "2025-04-30")
    d = img.desc
    for key, (src, num, den) in C.SPECS.items():
        assert f".rename({key})" in d, key
        for band, e in list(num.items()) + list(den.items()):
            assert f"select({band})" in d and (f".pow({e})" in d if e != 1 else True), (key, band, e)
    assert "Image(NASA/ASTER_GED/AG100_003)" in d and "select(emissivity_band11).pow(2)" in d and "select(emissivity_band13).pow(4)" in d, "the thermal layers come from the emissivity dataset"
    assert d.count(".updateMask(") >= 12 and ".gt(0)" in d, "each ratio masks a zero denominator and applies the bare-ground mask"
    for cls in C.EXCLUDED_WORLDCOVER:
        assert f"neq({cls})" in d
    assert "lt(0.3)" in d and "normalizedDifference([B8, B4])" in d and "filterDate(2024-10-01, 2025-04-30)" in d and "IC(COPERNICUS/S2_SR_HARMONIZED)" in d
    assert "setDefaultProjection(" in d and "slope(" in d and d.index("setDefaultProjection(") < d.index("slope("), "projection restored before the slope"
    assert d.count("unmask(0)") == 1 and "unmask(0).rename(valid)" in d, "only the valid-share band is filled with 0 (a share of 0 is a real number); ratios never are"
    assert set(C.SPECS) == {"iron_oxide", "clay", "ferrous", "quartz", "carbonate", "mafic"}


def test_collect_chunks_points_keeps_rows_aligned_and_turns_no_valid_ground_into_missing_not_zero():
    global RESPOND
    RECORD.clear()
    pts = pd.DataFrame({"lon": np.linspace(75, 76, 401), "lat": np.linspace(25, 26, 401), "label": [1] * 50 + [0] * 351})
    RESPOND = lambda row: {"row": row, "iron_oxide": 1.1, "clay": 1.4, "ferrous": 0.9, "quartz": 1.02, "carbonate": 1.01, "mafic": 0.99, "valid": 0.0 if row == 7 else 0.8, "elevation_m": 410.0, "slope_deg": 3.5}
    try:
        out = C.sample_points(fake_ee(), pts, "2024-10-01", "2025-04-30", buffer_m=500, chunk=200)
    finally:
        RESPOND = lambda row: {"row": row, "iron_oxide": 1.1, "clay": 1.4, "ferrous": 0.9, "quartz": 1.02, "carbonate": 1.01, "mafic": 0.99, "valid": 0.8, "elevation_m": 410.0, "slope_deg": 3.5}  # noqa: E731
    assert [len(r[2]) for r in RECORD] == [200, 200, 1] and all(r[1] == 20 for r in RECORD), "the last point is not lost to chunking"
    assert len(out) == 401 and out.iloc[400].valid_fraction == 0.8 and out.label.tolist() == pts.label.tolist() and out.valid_fraction.iloc[0] == 0.8 and out.elevation_m.iloc[100] == 410.0
    assert out.loc[7, list(C.SPECS)].isna().all() and out.loc[7, "valid_fraction"] == 0.0 and out.loc[8, "iron_oxide"] == 1.1 and out.loc[8, "mafic"] == 0.99
    d, info = P.clean(out)
    assert info["dropped_positive"] == 1 and len(d) == 400


def test_the_cli_chain_collect_output_trains_without_reshaping():
    out = C.sample_points(fake_ee(), pd.DataFrame({"lon": [75.0, 75.1], "lat": [25.0, 25.1], "label": [1, 0]}), "a", "b")
    assert set(["lon", "lat", "label", *P.FEATURES]) <= set(out.columns)
