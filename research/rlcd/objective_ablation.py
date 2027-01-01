"""RLCD-inspired proper-score policy-gradient ablation on grouped observations.

This is a contextual probability-reporting experiment, not sequential control.
"""
import argparse
import hashlib
import json
from pathlib import Path
import time

import numpy as np
from sklearn.linear_model import LogisticRegression
from .calibration import FEATURES, metrics, prepare, validate, vector, write


def sigmoid(z):
    return 1. / (1. + np.exp(-np.clip(z, -60., 60.)))


def objective_gradient(mu, labels, noise, sigma, mode):
    """Return d(loss)/d(mu), averaged over exploration draws per example.

    Gaussian logits z=mu+sigma*noise report sigmoid(z). Both stochastic
    estimators optimize E[(sigmoid(z)-y)^2]. The score estimator subtracts
    a sample-independent baseline for variance reduction.
    """
    if not np.isfinite(sigma) or sigma <= 0:
        raise ValueError("positive finite exploration scale required")
    mu, labels, noise = np.asarray(mu), np.asarray(labels), np.asarray(noise)
    if mode == "supervised":
        p = sigmoid(mu)
        return 2 * (p-labels) * p * (1-p)
    z = mu[:, None] + sigma * noise
    p = sigmoid(z)
    if mode == "pathwise":
        return np.mean(2 * (p-labels[:, None]) * p * (1-p), axis=1)
    if mode == "policy_gradient":
        baseline = (sigmoid(mu)-labels)**2
        losses = (p-labels[:, None])**2
        return np.mean((losses-baseline[:, None]) * noise / sigma, axis=1)
    raise ValueError("unknown objective")


def forward(x, weights, biases):
    hidden = [x]
    for w, b in zip(weights[:-1], biases[:-1]):
        hidden.append(np.tanh(hidden[-1] @ w + b))
    return (hidden[-1] @ weights[-1] + biases[-1]).reshape(-1), hidden


def fit_mlp(x, y, mode, seed, steps=500, batch=32, draws=4, sigma=.7):
    if steps < 1 or batch < 1 or draws < 1:
        raise ValueError("invalid training budget")
    rng = np.random.default_rng(seed)
    sizes = (x.shape[1], 64, 64, 1)
    weights = [rng.normal(0., np.sqrt(2/(a+b)), (a, b)) for a, b in zip(sizes, sizes[1:])]
    biases = [np.zeros(b) for b in sizes[1:]]
    params = weights + biases
    first, second = [np.zeros_like(p) for p in params], [np.zeros_like(p) for p in params]
    # Separate streams keep minibatch order identical across objectives.
    order_rng = np.random.default_rng(seed + 1000)
    noise_rng = np.random.default_rng(seed + 2000)
    for step in range(1, steps + 1):
        ix = order_rng.integers(0, len(y), size=min(batch, len(y)))
        noise = noise_rng.normal(size=(len(ix), draws))
        mu, hidden = forward(x[ix], weights, biases)
        d = objective_gradient(mu, y[ix], noise, sigma, mode)[:, None] / len(ix)
        dw, db = [None] * 3, [None] * 3
        for layer in (2, 1, 0):
            dw[layer] = hidden[layer].T @ d
            db[layer] = d.sum(axis=0)
            if layer:
                d = (d @ weights[layer].T) * (1 - hidden[layer]**2)
        for i, (p, g) in enumerate(zip(params, dw + db)):
            first[i] = .9 * first[i] + .1 * g
            second[i] = .999 * second[i] + .001 * g**2
            p -= .001 * (first[i] / (1-.9**step)) / (np.sqrt(second[i] / (1-.999**step)) + 1e-8)
    return weights, biases


def evaluate(rows, seeds=(7, 17, 27), steps=500):
    validate(rows)
    if not seeds or steps < 1:
        raise ValueError("invalid experiment budget")
    parts = {s: [r for r in rows if r["split"] == s] for s in ("train", "calibration", "test")}
    x = {s: np.asarray([vector(r["features"]) for r in v], dtype=float) for s, v in parts.items()}
    y = {s: np.asarray([r["success"] for r in v]) for s, v in parts.items()}
    mean, scale = x["train"].mean(axis=0), x["train"].std(axis=0)
    scale[scale == 0] = 1.
    x = {s: (v-mean)/scale for s, v in x.items()}
    results = []
    for seed in seeds:
        for mode in ("supervised", "pathwise", "policy_gradient"):
            start = time.perf_counter()
            weights, biases = fit_mlp(x["train"], y["train"], mode, seed, steps)
            train_s = time.perf_counter() - start
            cal_logits = forward(x["calibration"], weights, biases)[0]
            calibrator = LogisticRegression(random_state=7).fit(cal_logits[:, None], y["calibration"])
            start = time.perf_counter()
            logits = forward(x["test"], weights, biases)[0]
            calibrated = calibrator.predict_proba(logits[:, None])[:, 1]
            inference_s = time.perf_counter() - start
            by_family = {}
            for family in sorted({r["family"] for r in parts["test"]}):
                ix = [i for i, r in enumerate(parts["test"]) if r["family"] == family]
                by_family[family] = metrics(y["test"][ix], calibrated[ix])
            results.append({"seed": seed, "mode": mode, "train_seconds": train_s,
                            "test_inference_seconds": inference_s,
                            "raw": metrics(y["test"], sigmoid(logits)),
                            "calibrated": metrics(y["test"], calibrated), "by_family": by_family})
    identity = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":"),
                                        allow_nan=False).encode()).hexdigest()
    return {"schema": "pe-cars-objective-ablation/v1", "dataset_sha256": identity,
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "features": list(FEATURES), "split_counts": {s: len(v) for s, v in parts.items()},
            "architecture": [len(FEATURES), 64, 64, 1], "steps": steps, "batch": 32,
            "draws": 4, "sigma": .7, "optimizer": "Adam lr=0.001", "results": results,
            "scope": "offline RLCD-inspired probability reporting; no sequential policy"}


def synthetic_rows():
    """Artificial data for testing the experiment only, not solver evidence."""
    rng = np.random.default_rng(413)
    rows = []
    for split in ("train", "calibration", "test"):
        for group in range(4):
            family = f"synthetic-{split}-{group}"
            game = hashlib.sha256(family.encode()).hexdigest()
            for i in range(30):
                z = rng.normal(size=3)
                features = dict(zip(FEATURES, (2., float(np.exp(4+z[0])),
                    float(np.exp(z[1])), float(np.exp(10+z[2])))))
                probability = float(sigmoid(1.3*z[0] - .8*z[1] + .4*z[2]))
                rows.append({"family": family, "game_sha256": game, "split": split,
                             "trajectory": f"{family}-{i}", "features": features,
                             "success": int(rng.random() < probability)})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--manifest", type=Path)
    source.add_argument("--synthetic", action="store_true", help="mechanics demonstration only")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=500)
    args = parser.parse_args()
    rows = synthetic_rows() if args.synthetic else prepare(args.manifest)
    report = evaluate(rows, steps=args.steps)
    report["data_source"] = "synthetic demonstration" if args.synthetic else "verified solver corpus"
    write(args.output, report)


if __name__ == "__main__":
    main()
