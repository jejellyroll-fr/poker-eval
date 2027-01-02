"""Fit safety-constrained mixtures on one context and score a frozen second one."""

import argparse
import hashlib
import json
import math
from fractions import Fraction
from pathlib import Path

from hybrid_oracle_independent import RANGES, load_inputs
from hybrid_semantic_transfer import _argmax, _rows, apply_rule, evaluate, joint_policy
from hybrid_complexity_frontier import minimax_with_oracle
from safety_constrained_selection import solve, verify_certificate
from solver_profile_rows import omaha_best_value, parse_weighted_range
from solver_profiles import canonical_profile_hash
from verify_hybrid_semantic_native import verify as verify_native
from verify_hybrid_semantic_native import validate_joint_certificate

HELD_RANGES = (
    "AcAdKsQd:2,AsKhJdJh:1,KcKdTs9h:0.5,8c8d6h6s:1",
    "AsAdQcQs:1,KhKcJcJd:2,TdTs8s8h:1,6c6d4h4s:0.5",
)


def action_family(action):
    if action == "call-all-in":
        return "call"
    return action.split(":", 1)[0]


def category_band(category):
    if not 0 <= category <= 8:
        raise ValueError("invalid made-hand category")
    return "high" if category >= 5 else "middle" if category >= 2 else "low"


def semantic_rules(reference, donor, board):
    hands = parse_weighted_range(RANGES[1], "range1")
    bands = [category_band(omaha_best_value(hand["cards"], board)[0]) for hand in hands]
    rules = set()
    source = _rows(donor)
    for row in reference["decisions"]:
        if row["player"] != 1:
            continue
        other = source[row["node"]]
        actions = row["action_ids"]
        for combo, band in enumerate(bands):
            old = actions[_argmax([v[combo] for v in row["probabilities"]])]
            new = actions[_argmax([v[combo] for v in other["probabilities"]])]
            if action_family(old) != action_family(new):
                rules.add((band, action_family(old), action_family(new)))
    return [{"band": band, "from": old, "to": new} for band, old, new in sorted(rules)]


def apply_semantic(reference, donor, board, ranges, rule):
    # Validate the policy identities and decision semantics using the shared helper.
    result, _ = apply_rule(reference, donor, board, ranges, None)
    if rule is None:
        return result, []
    hands = parse_weighted_range(ranges[1], "range1")
    bands = [category_band(omaha_best_value(hand["cards"], board)[0]) for hand in hands]
    source = _rows(donor)
    changed = []
    for row in result["decisions"]:
        if row["player"] != 1:
            continue
        other = source[row["node"]]
        actions = row["action_ids"]
        for combo, band in enumerate(bands):
            old = actions[_argmax([v[combo] for v in row["probabilities"]])]
            new = actions[_argmax([v[combo] for v in other["probabilities"]])]
            if (band != rule["band"] or action_family(old) != rule["from"]
                    or action_family(new) != rule["to"]):
                continue
            for index, vector in enumerate(row["probabilities"]):
                vector[combo] = other["probabilities"][index][combo]
            changed.append({"node": row["node"], "combo": combo, "band": band})
    result["strategy_hash"] = canonical_profile_hash(result)
    return result, changed


def load_heldout(root):
    folder = root / "research/strategy_generalization/results/fixed-opponent-plo4-v1/canonical-transfer-v2"
    index = json.loads((folder / "artifact-dc8a034d4bde9ffc7f44ae5e-artifact-index.json").read_text())

    def checked(name):
        path = index["logical_names"][name]
        raw = (folder / path).read_bytes()
        digest = next(row["sha256"] for row in index["files"] if row["path"] == path)
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("held-out artifact digest differs")
        return json.loads(raw)

    return checked("tree_manifest"), checked("target_solver"), checked("certified_transfer")


def fit(matrix):
    models = sorted(next(iter(matrix.values())))
    prior = {model: Fraction(1, len(models)) for model in models}
    constraints = {
        "regret_0.6": [{"type": "max_regret", "value": Fraction(3, 5)}],
        "regret_0.1": [{"type": "max_regret", "value": Fraction(1, 10)}],
        "regret_1.5": [{"type": "max_regret", "value": Fraction(3, 2)}],
        "joint": [
            {"type": "max_regret", "value": Fraction(3, 5)},
            *[{"type": "max_downside", "model": model, "reference": "r0",
               "value": Fraction(1, 2)}
              for model in ("overfold_stress_seat0", "underfold_stress_seat0")],
        ],
        "joint_1.5": [
            {"type": "max_regret", "value": Fraction(3, 2)},
            *[{"type": "max_downside", "model": model, "reference": "r0",
               "value": Fraction(1, 2)}
              for model in ("overfold_stress_seat0", "underfold_stress_seat0")],
        ],
    }
    results = {}
    for name, limits in constraints.items():
        solution = solve(matrix, prior, limits)
        if solution["status"] == "optimal":
            verify_certificate(matrix, prior, limits, solution)
        results[name] = solution
    nominal = {c: sum(prior[m] * Fraction(matrix[c][m]) for m in models) for c in matrix}
    pure = min(nominal, key=lambda c: (-nominal[c], c))
    return results, pure, constraints


def score(matrix, solution, pure, cap):
    if solution["status"] != "optimal":
        return None
    weights = {c: Fraction(w) for c, w in solution["weights"].items()}
    if set(weights) != set(matrix) or min(weights.values()) < 0 or sum(weights.values()) != 1:
        raise ValueError("invalid frozen policy distribution")
    models = sorted(next(iter(matrix.values())))
    scores = {}
    for model in models:
        value = sum(weights[c] * Fraction(matrix[c][model]) for c in weights)
        regret = max(Fraction(matrix[c][model]) for c in weights) - value
        scores[model] = {
            "ev_chips": str(value), "regret_chips": str(regret),
            "cap_exceeded": regret > cap if cap is not None else None,
            "delta_vs_training_nominal_pure_chips": str(value - Fraction(matrix[pure][model])),
            "downside_vs_reference_chips": str(max(Fraction(0), Fraction(matrix["r0"][model]) - value)),
        }
    return scores


def validate_frozen_report(frozen, rebuilt):
    """Compare identities exactly and independently check frozen derived fields."""
    identities = ("schema", "issue", "semantics", "prior", "training_tree", "heldout_tree",
                  "training_policy_hashes", "heldout_policies", "rules", "training_constraints")
    if any(frozen[k] != rebuilt[k] for k in identities):
        raise ValueError("frozen policy identities differ")
    for key in ("training_ev", "heldout_ev"):
        a, b = frozen[key], rebuilt[key]
        if set(a) != set(b) or any(set(a[c]) != set(b[c]) for c in a):
            raise ValueError("frozen matrix shape differs")
        for c in a:
            for m in a[c]:
                x, y = a[c][m], b[c][m]
                if (type(x) not in (int, float) or type(y) not in (int, float)
                        or not math.isfinite(x) or not math.isfinite(y)
                        or not math.isclose(x, y, rel_tol=1e-12, abs_tol=1e-8)):
                    raise ValueError("frozen EV differs")
    digest = hashlib.sha256(json.dumps(frozen["training_ev"], sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    if digest != frozen["training_matrix_sha256"]:
        raise ValueError("frozen training digest differs")
    solutions, pure, constraints = fit(frozen["training_ev"])
    encoded = {k: [{a: str(v) if isinstance(v, Fraction) else v for a, v in row.items()}
                   for row in rows] for k, rows in constraints.items()}
    if (solutions != frozen["training_solutions"] or pure != frozen["training_nominal_pure"]
            or encoded != frozen["training_constraints"]):
        raise ValueError("frozen training solutions differ")
    caps = {"regret_0.6": Fraction(3, 5), "regret_0.1": Fraction(1, 10),
            "regret_1.5": Fraction(3, 2), "joint": Fraction(3, 5), "joint_1.5": Fraction(3, 2)}
    if ({k: score(frozen["heldout_ev"], v, pure, caps[k]) for k, v in solutions.items()}
            != frozen["heldout_scores"] or
            {k: score(frozen["heldout_ev"], v, pure, None) for k, v in frozen["training_baselines"].items()}
            != frozen["heldout_baseline_scores"]):
        raise ValueError("frozen heldout scores differ")


def run(root, export_dir=None):
    manifest, reference, _, donor, report = load_inputs(root)
    board = manifest["board"].split(",")
    rules = [None, *semantic_rules(reference, donor, board)]
    opponents = report["opponent_model_policy_documents"]
    training = {}
    training_hashes = {}
    for index, rule in enumerate(rules):
        hero, _ = apply_semantic(reference, donor, board, RANGES, rule)
        training[f"r{index}"] = evaluate(manifest, reference, hero, opponents, RANGES)
        training_hashes[f"r{index}"] = hero["strategy_hash"]
    # Freeze all training solutions before loading any held-out policy or EV.
    solutions, pure, constraints = fit(training)
    models = sorted(next(iter(training.values())))
    prior = {m: Fraction(1, len(models)) for m in models}
    oracle = {m: max(Fraction(row[m]) for row in training.values()) for m in models}
    mixed = minimax_with_oracle(training, oracle, prior)
    pure_minimax = min(training, key=lambda c: (
        max(oracle[m] - Fraction(training[c][m]) for m in models), c))
    baselines = {
        "nominal_pure": {"status": "optimal", "weights": {c: str(int(c == pure)) for c in training}},
        "pure_minimax": {"status": "optimal", "weights": {c: str(int(c == pure_minimax)) for c in training}},
        "mixed_minimax": {"status": "optimal", "weights": {
            c: mixed["weights"].get(c, "0") for c in training}},
    }
    held_manifest, held_reference, held_donor = load_heldout(root)
    if held_manifest["tree_hash"] == manifest["tree_hash"]:
        raise ValueError("held-out context must differ")
    held_board = held_manifest["board"].split(",")
    held_opponents = {"target_solver": held_reference, "certified_transfer": held_donor}
    held = {}
    changes = {}
    native_dir = root / "research/strategy_generalization/results/hybrid-semantic-transfer-v1"
    native_report = json.loads((native_dir / "report.json").read_text())
    native_check = verify_native(native_report, native_dir)
    certified = {}
    for label, evidence in native_check["cases"].items():
        cert = json.loads((native_dir / "certificates" / f"{label}.json").read_text())
        certified[cert["strategy_hash"]] = (evidence["certificate_sha256"], cert)
    evidence_dir = root / "research/strategy_generalization/results/safety-semantic-holdout-v1"
    if export_dir:
        export_dir.mkdir(parents=True, exist_ok=False)
    for index, rule in enumerate(rules):
        hero, changed = apply_semantic(held_reference, held_donor, held_board, HELD_RANGES, rule)
        held[f"r{index}"] = evaluate(held_manifest, held_reference, hero, held_opponents, HELD_RANGES)
        joint_certificates = {}
        for name, opponent in held_opponents.items():
            joint = joint_policy(held_reference, hero, opponent)
            identity = joint["strategy_hash"]
            digest = identity.removeprefix("sha256:")
            cert_path = evidence_dir / "certificates" / f"{digest}.json"
            policy_path = evidence_dir / "policies" / f"{digest}.json"
            if identity not in certified and cert_path.exists():
                raw = cert_path.read_bytes()
                cert = json.loads(raw)
                saved = json.loads(policy_path.read_text())
                validate_joint_certificate(saved, cert, held_manifest["tree_hash"], HELD_RANGES,
                                           held_board, held[f"r{index}"][name])
                if saved["strategy_hash"] != identity:
                    raise ValueError("native certificate policy differs")
                certified[identity] = (hashlib.sha256(raw).hexdigest(), cert)
            if export_dir and identity not in certified:
                path = export_dir / f"{digest}.json"
                if not path.exists():
                    path.write_text(json.dumps(joint, indent=2, sort_keys=True) + "\n")
            if identity in certified:
                digest, cert = certified[identity]
                validate_joint_certificate(joint, cert, held_manifest["tree_hash"], HELD_RANGES,
                                           held_board, held[f"r{index}"][name])
                joint_certificates[name] = digest
            else:
                joint_certificates[name] = None
        changes[f"r{index}"] = {"policy_hash": hero["strategy_hash"], "changed_cells": changed,
                                "native_certificate_sha256": joint_certificates}
    caps = {"regret_0.6": Fraction(3, 5), "regret_0.1": Fraction(1, 10),
            "regret_1.5": Fraction(3, 2), "joint": Fraction(3, 5),
            "joint_1.5": Fraction(3, 2)}
    return {
        "schema": "pe-safety-semantic-holdout/v1", "issue": 721,
        "semantics": "sample_complete_policy_once_before_hand_then_keep_fixed",
        "prior": "uniform_training_model_ids",
        "training_tree": manifest["tree_hash"], "heldout_tree": held_manifest["tree_hash"],
        "training_policy_hashes": training_hashes,
        "training_matrix_sha256": hashlib.sha256(
            json.dumps(training, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest(),
        "rules": {f"r{i}": rule for i, rule in enumerate(rules)},
        "training_ev": training, "training_nominal_pure": pure,
        "training_solutions": solutions, "heldout_ev": held, "heldout_policies": changes,
        "training_constraints": {
            name: [{key: str(value) if isinstance(value, Fraction) else value
                    for key, value in item.items()} for item in limits]
            for name, limits in constraints.items()
        },
        "training_baselines": baselines,
        "heldout_baseline_scores": {name: score(held, solution, pure, None)
                                    for name, solution in baselines.items()},
        "heldout_scores": {name: score(held, solution, pure, caps[name])
                           for name, solution in solutions.items()},
        "limitations": [
            "Exploratory retrospective contexts and illustrative caps; category bands were chosen after inspecting both contexts.",
            "Held-out donor source and opponent family differ from training.",
            "Held-out regret uses the same declared rule set on the second context.",
            "Python traversals are cross-checked. Native certificate hashes are provided where joint policies match existing evidence.",
            "Held-out downside is reported relative to r0; training stress models have no held-out counterparts.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--export-dir", type=Path)
    args = parser.parse_args()
    result = run(Path(__file__).resolve().parents[2], args.export_dir)
    # Create a new artifact without replacing a frozen report or following a symlink.
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
