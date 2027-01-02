"""Offline grouped calibration for paired CARS observations. No solver integration."""
import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
import time

FEATURES = ("players", "information_sets", "traversal_seconds", "memory_budget_bytes")
SPLITS = ("train", "calibration", "test")
SCHEMA = "pe-cars-calibration-data/v1"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def write(path, obj):
    Path(path).write_text(json.dumps(obj, sort_keys=True, indent=2, allow_nan=False) + "\n")


def vector(features):
    if set(features) != set(FEATURES):
        raise ValueError("feature schema mismatch")
    values = [features[k] for k in FEATURES]
    if any(type(x) not in (int, float) or not math.isfinite(x) or x <= 0 for x in values):
        raise ValueError("invalid feature")
    return values


def plo_board_group(board):
    """Group all river boards equivalent under a global suit permutation."""
    ranks, suits = "23456789TJQKA", "cdhs"
    if (not isinstance(board, list) or len(board) != 5 or
            any(not isinstance(c, str) or len(c) != 2 or c[0] not in ranks or c[1] not in suits
                for c in board) or len(set(board)) != 5):
        raise ValueError("invalid PLO4 board")
    canonical = min(tuple(sorted(c[0] + permutation[suits.index(c[1])] for c in board))
                    for permutation in itertools.permutations(suits))
    raw = json.dumps(canonical, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def prepare(manifest, diagnostics=None):
    """Load verified pairs and retain unusable pairs as diagnostic records."""
    from .collect import MANIFEST, canonical_hash, EXPLORATORY_IMPROVEMENT
    from .fixture_registry import DIRECTORY, PLO_FIXTURES, validate_manifest
    manifest = Path(manifest)
    spec = read(manifest)
    if spec.get("schema") != "pe-cars-corpus-list/v1":
        raise ValueError("invalid corpus list")
    rows = []
    unknown = diagnostics if diagnostics is not None else []
    for source in spec["sources"]:
        path = (manifest.parent / source["path"]).resolve()
        if sha(path) != source["sha256"]:
            raise ValueError("corpus digest mismatch")
        corpus = read(path)
        if corpus.get("schema") not in ("pe-rlcd-kuhn-corpus/v1", "pe-cars-fixture-corpus/v1") or not corpus.get("source_tree_clean"):
            raise ValueError("unverified corpus provenance")
        kuhn = corpus["schema"] == "pe-rlcd-kuhn-corpus/v1"
        expected_schema = "pe-rlcd-kuhn-features/v1" if kuhn else "pe-cars-numeric/v1"
        observation = dict(corpus["observation"])
        snapshot = observation.pop("snapshot_sha256")
        if observation.get("feature_schema") != expected_schema:
            raise ValueError("incompatible feature schema")
        game_manifest = MANIFEST if kuhn else Path(__file__).parent / "fixtures" / (corpus["fixture"] + "-game.json")
        if not kuhn:
            validate_manifest(game_manifest, corpus["fixture"])
            if corpus["environment"].get("fixture_sha256") != sha(DIRECTORY / (corpus["fixture"] + ".json")):
                raise ValueError("fixture identity mismatch")
        env_hash = canonical_hash(corpus["environment"])
        identity = {"observation": observation, "environment": env_hash,
                    "game_sha256" if kuhn else "manifest": sha(game_manifest)}
        if canonical_hash(identity) != snapshot or corpus.get("environment_sha256") != env_hash:
            raise ValueError("observation identity mismatch")
        game_hash = canonical_hash(read(game_manifest))
        board_group = None
        if not kuhn and corpus["fixture"] in PLO_FIXTURES:
            board_group = plo_board_group(read(game_manifest)["state"]["board"])
        features = observation["features"]
        vector(features)
        records = {}
        for record in corpus["records"]:
            key = record["repeat"], record["action"]
            if key in records or key[1] not in ("cfr", "cfr_plus"):
                raise ValueError("invalid paired record")
            records[key] = record
        for repeat in sorted({key[0] for key in records}):
            pair, conditions, definitions, times = [], [], [], []
            reason = None
            for action in ("cfr", "cfr_plus"):
                row = records.get((repeat, action))
                directory = path.parent / f"repeat-{repeat:03d}-{action}"
                if not row or row.get("status") != "verified" or row.get("replay_matches") is not True:
                    reason = "unverified_or_unmatched"
                    break
                if not (directory / "replay/strategy.json").is_file():
                    reason = "missing_replay"
                    break
                for name, field in (("benchmark.json", "report_sha256"), ("strategy.json", "strategy_sha256"),
                                    ("verification.json", "verification_sha256")):
                    if sha(directory / name) != row[field]:
                        raise ValueError("evidence digest mismatch")
                report = read(directory / "benchmark.json")
                verification = read(directory / "verification.json")
                if (report["verification"]["status"] != "verified" or report["solver"]["algorithm"] != action or
                    report["game_sha256"] != game_hash or report["conditions"].get("environment_sha256") != env_hash or
                    report["strategy_artifact_sha256"] != row["strategy_sha256"] or
                    report["verification"]["report_sha256"] != row["verification_sha256"]):
                    raise ValueError("benchmark evidence identity mismatch")
                if sha(directory / "replay/strategy.json") != row["strategy_sha256"]:
                    reason = "replay_mismatch"
                    break
                value = report["quality"]["estimate"]
                if (verification.get("status") != "verified" or not math.isclose(verification["exploitability"], value,
                        rel_tol=1e-10, abs_tol=1e-10) or not math.isfinite(value) or value < 0 or value != row["exploitability"]):
                    raise ValueError("verification quality mismatch")
                if report["solver"]["parameters"]["traversal_seconds"] != features["traversal_seconds"]:
                    raise ValueError("incomparable horizon")
                if report["resources"]["peak_memory_bytes"] > features["memory_budget_bytes"]:
                    reason = "budget_exceeded"
                    break
                conditions.append(report["conditions"])
                definitions.append({k: v for k, v in report["quality"].items() if k != "estimate"})
                times.append(report["resources"].get("solve_seconds"))
                pair.append(value)
            if reason is None and (conditions[0] != conditions[1] or definitions[0] != definitions[1]):
                reason = "unmatched_conditions"
            horizon = features["traversal_seconds"]
            if reason is None and (any(type(t) not in (int, float) or not math.isfinite(t) or
                    abs(t-horizon) > .05*horizon for t in times) or abs(times[0]-times[1]) > .05*horizon):
                reason = "unmatched_solve_time"
            if reason:
                unknown.append({"source_sha256": source["sha256"], "repeat": repeat, "reason": reason})
                continue
            row = {"family": source["family"], "split": source["split"],
                         "game_sha256": game_hash, "trajectory": f"{source['sha256']}:{repeat}",
                         "features": features, "success": int(pair[0] > 0 and pair[1] <= (1-EXPLORATORY_IMPROVEMENT) * pair[0]),
                         "baseline": pair[0], "candidate": pair[1], "source_sha256": source["sha256"]}
            if board_group is not None:
                row["board_group_sha256"] = board_group
            rows.append(row)
    validate(rows)
    return rows


def validate(rows):
    if not rows:
        raise ValueError("empty dataset")
    seen = {}
    counts = dict.fromkeys(SPLITS, 0)
    trajectories = set()
    for row in rows:
        split = row["split"]
        if split not in SPLITS or type(row["success"]) is not int or row["success"] not in (0, 1):
            raise ValueError("invalid split or label")
        vector(row["features"])
        kinds = ("family", "game_sha256") + (("board_group_sha256",) if "board_group_sha256" in row else ())
        for kind in kinds:
            value = row[kind]
            if not isinstance(value, str) or not value:
                raise ValueError("missing grouping identity")
            key = kind, value
            if key in seen and seen[key] != split:
                raise ValueError("group leakage across splits")
            seen[key] = split
        if row["trajectory"] in trajectories:
            raise ValueError("duplicate trajectory")
        trajectories.add(row["trajectory"])
        counts[split] += 1
    if not all(counts.values()):
        raise ValueError("train, calibration and test groups are required")
    for split in ("train", "calibration"):
        if len({r["success"] for r in rows if r["split"] == split}) != 2:
            raise ValueError(f"{split} requires both outcomes")


def metrics(labels, probabilities):
    import numpy as np
    raw_y = np.asarray(labels, dtype=object)
    raw_p = np.asarray(probabilities, dtype=object)
    numeric = (int, float, np.integer, np.floating)
    if (raw_y.ndim != 1 or raw_p.ndim != 1 or
            any(isinstance(v, (bool, np.bool_)) or not isinstance(v, (int, np.integer)) for v in raw_y) or
            any(isinstance(v, (bool, np.bool_)) or not isinstance(v, numeric) for v in raw_p)):
        raise ValueError("invalid metric input")
    y = np.asarray(raw_y, dtype=float)
    p = np.asarray(raw_p, dtype=float)
    if (y.ndim != 1 or p.ndim != 1 or not y.size or y.shape != p.shape or
            not np.isfinite(y).all() or not np.isfinite(p).all() or
            not np.isin(y, (0, 1)).all() or (p < 0).any() or (p > 1).any()):
        raise ValueError("invalid metric input")
    # Clip only valid probabilities for numerical stability of log loss.
    p = np.clip(p, 1e-12, 1-1e-12)
    bins = []
    for i in range(10):
        mask = (p >= i / 10) & (p < (i+1) / 10)
        bins.append({"lower": i/10, "count": int(mask.sum()),
                     "mean_probability": float(p[mask].mean()) if mask.any() else None,
                     "success_rate": float(y[mask].mean()) if mask.any() else None})
    ece = sum(b["count"] * abs(b["mean_probability"]-b["success_rate"])
              for b in bins if b["count"]) / len(y)
    coverage = []
    for threshold in (.5, .6, .7, .8, .9, .95):
        mask = p >= threshold
        coverage.append({"threshold": threshold, "count": int(mask.sum()),
                         "coverage": float(mask.mean()),
                         "failure_rate": float(1-y[mask].mean()) if mask.any() else None})
    return {"count": len(y), "brier": float(np.mean((p-y)**2)),
            "log_loss": float(-np.mean(y*np.log(p)+(1-y)*np.log(1-p))),
            "ece_10_equal_width": float(ece), "reliability": bins, "risk_coverage": coverage}


def fit(rows, output, diagnostics=None):
    import numpy as np
    import lightgbm as lgb
    import sklearn
    from sklearn.linear_model import LogisticRegression
    from sklearn.neural_network import MLPClassifier
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    validate(rows)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    parts = {s: [r for r in rows if r["split"] == s] for s in SPLITS}
    x = {s: np.asarray([vector(r["features"]) for r in part], dtype=float) for s, part in parts.items()}
    y = {s: np.asarray([r["success"] for r in part]) for s, part in parts.items()}
    models = {
        "logistic": make_pipeline(StandardScaler(), LogisticRegression(random_state=7, max_iter=1000)),
        "mlp": make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(64, 64),
                    solver="lbfgs", alpha=1., max_iter=300, random_state=7)),
        "lightgbm": lgb.LGBMClassifier(n_estimators=100, num_leaves=7, max_depth=3,
                    min_child_samples=5, learning_rate=.05, random_state=7,
                    n_jobs=1, verbosity=-1, deterministic=True, force_col_wise=True)}
    report = {"schema": "pe-cars-calibration-report/v1", "models": {},
              "split_counts": {s: len(parts[s]) for s in SPLITS}, "unknown_pairs": diagnostics or [],
              "limitations": "Offline fixed-horizon binary candidate success; no safety or deployment claim."}
    for name, model in models.items():
        start = time.perf_counter()
        model.fit(x["train"], y["train"])
        train_seconds = time.perf_counter() - start
        # Platt scaling on disjoint data, using log-odds of the raw prediction.
        def logits(a):
            raw = model.booster_.predict(a, num_threads=1) if name == "lightgbm" else model.predict_proba(a)[:, 1]
            p = np.clip(raw, 1e-8, 1-1e-8)
            return np.log(p/(1-p)).reshape(-1, 1)
        calibrator = LogisticRegression(random_state=7).fit(logits(x["calibration"]), y["calibration"])
        start = time.perf_counter()
        raw_logits = logits(x["test"])
        calibrated = calibrator.predict_proba(raw_logits)[:, 1]
        inference_seconds = time.perf_counter() - start
        raw = 1/(1+np.exp(-raw_logits[:, 0]))
        subgroup = {}
        for family in sorted({r["family"] for r in parts["test"]}):
            ix = [i for i, r in enumerate(parts["test"]) if r["family"] == family]
            subgroup[family] = metrics(y["test"][ix], calibrated[ix])
        report["models"][name] = {"raw": metrics(y["test"], raw),
                 "calibrated": metrics(y["test"], calibrated), "test_by_family": subgroup,
                 "train_seconds": train_seconds, "test_batch_inference_seconds": inference_seconds}
        if name == "lightgbm":
            model.booster_.save_model(str(output / "lightgbm.txt"))
            meta = {"schema": "pe-cars-lightgbm/v1", "features": list(FEATURES),
                    "action": "cfr_plus", "model_sha256": sha(output / "lightgbm.txt"),
                    "dataset_sha256": hashlib.sha256(json.dumps(rows, sort_keys=True,
                        separators=(",", ":"), allow_nan=False).encode()).hexdigest(),
                    "calibration": {"kind": "sigmoid_logit", "coefficient": float(calibrator.coef_[0, 0]),
                                    "intercept": float(calibrator.intercept_[0])},
                    "feature_min": x["train"].min(axis=0).tolist(),
                    "feature_max": x["train"].max(axis=0).tolist(),
                    "versions": {"lightgbm": lgb.__version__, "sklearn": sklearn.__version__, "numpy": np.__version__}}
            write(output / "model.json", meta)
    write(output / "report.json", report)
    return report


def predict(directory, features):
    directory = Path(directory)
    meta = read(directory / "model.json")
    if meta["schema"] != "pe-cars-lightgbm/v1" or meta["features"] != list(FEATURES) or \
            sha(directory / "lightgbm.txt") != meta["model_sha256"]:
        raise ValueError("model identity mismatch")
    c = meta.get("calibration", {})
    bounds = (meta.get("feature_min"), meta.get("feature_max"))
    if (meta.get("action") != "cfr_plus" or c.get("kind") != "sigmoid_logit" or
        any(type(c.get(k)) not in (int, float) or not math.isfinite(c[k]) for k in ("coefficient", "intercept")) or
        any(not isinstance(b, list) or len(b) != len(FEATURES) or
            any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in b) for b in bounds) or
        any(lo > hi for lo, hi in zip(*bounds))):
        raise ValueError("invalid model metadata")
    x = vector(features)
    if any(v < lo or v > hi for v, lo, hi in zip(x, meta["feature_min"], meta["feature_max"])):
        return {"applicable": False, "reason": "outside_training_bounds"}
    import lightgbm as lgb
    p = float(lgb.Booster(model_file=str(directory / "lightgbm.txt")).predict([x], num_threads=1)[0])
    if not math.isfinite(p) or not 0 <= p <= 1:
        return {"applicable": False, "reason": "invalid_model_probability"}
    p = min(1-1e-8, max(1e-8, p))
    c = meta["calibration"]
    z = c["coefficient"] * math.log(p/(1-p)) + c["intercept"]
    calibrated = 1/(1+math.exp(-max(-700, min(700, z))))
    return {"applicable": True, "action": meta["action"], "success_probability": calibrated,
            "model_sha256": meta["model_sha256"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    diagnostics = []
    rows = prepare(args.manifest, diagnostics)
    fit(rows, args.output, diagnostics)


if __name__ == "__main__":
    main()
