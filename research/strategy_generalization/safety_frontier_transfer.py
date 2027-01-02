"""Transfer the frozen training frontier segment to the second PLO4 context."""
import argparse
import hashlib
import json
from fractions import Fraction as F
from itertools import combinations
from pathlib import Path

from audit_safety_frozen_scores import audit
from safety_constrained_selection import evaluate, frontier

SOURCE_SHA256 = "1ee359a532ca09a3baf8fa79a44c6b7afc8ded4f2e3acf50522021c11eb40fa2"
ADVERSE = ("overfold_stress_seat0", "underfold_stress_seat0")


def mix(left, right, t, candidates):
    return {c: (1 - t) * F(left.get(c, 0)) + t * F(right.get(c, 0)) for c in candidates}


def risk_lines(matrix, left, right, adverse):
    models = sorted(next(iter(matrix.values())))
    a = {m: sum(F(left.get(c, 0)) * F(matrix[c][m]) for c in matrix) for m in models}
    b = {m: sum(F(right.get(c, 0)) * F(matrix[c][m]) for c in matrix) for m in models}
    regret = {m: (max(F(matrix[c][m]) for c in matrix) - a[m], a[m] - b[m]) for m in models}
    downside = {"zero": (F(0), F(0))}
    for m in adverse:
        downside[m] = (F(matrix["r0"][m]) - a[m], a[m] - b[m])
    return regret, downside


def envelope_segments(envelopes):
    """Partition [0,1] at changes in the active affine risk constraints."""
    cuts = {F(0), F(1)}
    for lines in envelopes:
        for (a, b), (c, d) in combinations(lines.values(), 2):
            if b != d:
                t = (c - a) / (b - d)
                if 0 < t < 1:
                    cuts.add(t)
    cuts = sorted(cuts)
    segments = []
    for lo, hi in zip(cuts, cuts[1:]):
        mid = (lo + hi) / 2
        active = []
        for lines in envelopes:
            values = {k: a + b * mid for k, (a, b) in lines.items()}
            active.append(sorted(k for k, v in values.items() if v == max(values.values())))
        if segments and segments[-1][2] == active:
            segments[-1] = (segments[-1][0], hi, active)
        else:
            segments.append((lo, hi, active))
    return segments


def active_at(envelopes, t):
    active = []
    for lines in envelopes:
        values = {k: a + b * t for k, (a, b) in lines.items()}
        active.append(sorted(k for k, v in values.items() if v == max(values.values())))
    return active


def prior_ev_envelope(matrix, left, right):
    """Exact nominal EV range over every model prior along a frozen segment."""
    models = sorted(next(iter(matrix.values())))
    lines = {}
    for model in models:
        a = sum(F(left.get(c, 0)) * F(matrix[c][model]) for c in matrix)
        b = sum(F(right.get(c, 0)) * F(matrix[c][model]) for c in matrix)
        lines[model] = (a, b - a)
    lower = {m: (-a, -b) for m, (a, b) in lines.items()}
    segments = envelope_segments([lines, lower])
    cuts = sorted({t for lo, hi, _ in segments for t in (lo, hi)})
    knots = {}
    for t in cuts:
        values = {m: a + b * t for m, (a, b) in lines.items()}
        knots[str(t)] = {"minimum": str(min(values.values())), "maximum": str(max(values.values())),
                         "minimizing_models": sorted(m for m, v in values.items() if v == min(values.values())),
                         "maximizing_models": sorted(m for m, v in values.items() if v == max(values.values()))}
    return {"model_ev_lines": {m: {"intercept": str(a), "slope": str(b)} for m, (a, b) in lines.items()},
            "uniform_ev_line": {"intercept": str(sum(a for a, _ in lines.values()) / len(models)),
                                "slope": str(sum(b for _, b in lines.values()) / len(models))},
            "segments": [{"from": str(lo), "to": str(hi), "maximizing_models": active[0],
                          "minimizing_models": active[1]} for lo, hi, active in segments],
            "knots": knots}


def build_report(raw):
    raw = raw.replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        raise ValueError("unexpected frozen source digest")
    source = json.loads(raw)
    audit(source)
    training = source["training_ev"]
    models = sorted(next(iter(training.values())))
    prior = {m: F(1, len(models)) for m in models}
    front = frontier(training, prior, "r0", list(ADVERSE))
    generators = front["generators"]
    if len(generators) != 2:
        raise ValueError("this segment audit requires exactly two frontier generators")
    keys = ("nominal_ev_chips", "max_regret_chips", "max_downside_chips")
    for g in generators:
        actual = evaluate(training, prior, g["weights"], "r0", list(ADVERSE))
        if any(actual[k] != g[k] for k in keys):
            raise ValueError("frontier generator does not realize its reported coordinates")
    left, right = (g["weights"] for g in generators)
    heldout = source["heldout_ev"]
    held_models = sorted(next(iter(heldout.values())))
    envelopes = [*risk_lines(training, left, right, ADVERSE),
                 *risk_lines(heldout, left, right, held_models)]
    segments = envelope_segments(envelopes)

    def score(matrix, weights, adverse):
        ms = sorted(next(iter(matrix.values())))
        uniform = {m: F(1, len(ms)) for m in ms}
        return {k: v for k, v in evaluate(matrix, uniform, weights, "r0", list(adverse)).items()
                if k in keys}

    knots = {}
    for t in sorted({v for lo, hi, _ in segments for v in (lo, hi)}):
        weights = mix(left, right, t, training)
        knots[str(t)] = {"weights": {c: str(v) for c, v in weights.items()},
                         "training": score(training, weights, ADVERSE),
                         "heldout": score(heldout, weights, held_models),
                         "active": active_at(envelopes, t)}
    sensitivity = {}
    priors = {"uniform": prior}
    priors.update({f"point:{m}": {n: F(n == m) for n in models} for m in models})
    for name, weights in priors.items():
        surface = front if name == "uniform" else frontier(training, weights, "r0", list(ADVERSE))
        sensitivity[name] = {
            "prior": {m: str(v) for m, v in weights.items()},
            "training_frontier": surface,
            "heldout_at_generators": [
                {"weights": g["weights"], "scores": score(heldout, g["weights"], held_models)}
                for g in surface["generators"]]}
    return {"schema": "pe-safety-frontier-transfer/v3", "source_sha256": SOURCE_SHA256,
            "training_frontier": front, "knots": knots,
            "prior_sensitivity": sensitivity,
            "all_prior_nominal_ev": {"training": prior_ev_envelope(training, left, right),
                                     "heldout": prior_ev_envelope(heldout, left, right)},
            "segments": [{"from": str(lo), "to": str(hi), "active": active}
                         for lo, hi, active in segments],
            "active_order": ["training_regret", "training_downside", "heldout_regret", "heldout_downside"],
            "scope": "Frozen training frontier segment, scored without held-out refitting. "
                     "Training downside uses named stress models; held-out downside uses all "
                     "available held-out models relative to r0. Each split uses a uniform "
                     "model-ID prior for nominal EV. This is retrospective."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build_report(args.source.read_bytes())
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
