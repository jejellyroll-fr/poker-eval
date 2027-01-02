"""Explore one frozen semantic intervention on a distinct PLO4 river context."""

from __future__ import annotations

import argparse
import copy
import json
import math
from pathlib import Path
from typing import Any

from fixed_opponent_profile_eval import exhaustive_pair_policy_values
from hybrid_oracle_independent import RANGES, load_inputs, traverse
from independent_omaha_rank import omaha_rank
from policy_interventions import _validate_policy_probabilities, validate_evaluation_context
from solver_profile_rows import omaha_best_value, parse_weighted_range
from solver_profiles import canonical_profile_hash
from policy_interventions import _weighted_range_hash
from fixed_opponent_profile_eval import compose_one_seat_policy


def _rows(profile: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {int(row["node"]): row for row in profile["decisions"]}


def _argmax(values: list[float]) -> int:
    return max(range(len(values)), key=lambda index: (values[index], -index))


def apply_rule(reference, donor, board, ranges, rule, seat=1):
    """Apply a category and action-transition rule to compatible policy cells."""
    for label, profile in (("reference", reference), ("donor", donor)):
        _validate_policy_probabilities(profile, label)
        if profile["strategy_hash"] != canonical_profile_hash(profile):
            raise ValueError("stale policy hash")
        if profile["board"] != board:
            raise ValueError("board differs from policy")
    for field in ("tree_hash", "range_hashes", "board", "combo_width"):
        if reference[field] != donor[field]:
            raise ValueError(f"incompatible {field}")
    if len(ranges) != 2:
        raise ValueError("two ordered ranges required")
    if [_weighted_range_hash(text, f"range{i}") for i, text in enumerate(ranges)] != reference["range_hashes"]:
        raise ValueError("ordered ranges differ from policy")
    hands = parse_weighted_range(ranges[seat], f"range{seat}")
    if len(hands) > reference["combo_width"]:
        raise ValueError("range width differs from policy")
    categories = [omaha_best_value(hand["cards"], board)[0] for hand in hands]
    source = _rows(donor)
    if len(source) != len(reference["decisions"]) or set(source) != set(_rows(reference)):
        raise ValueError("decision coverage differs")
    result = copy.deepcopy(reference)
    changed = []
    for row in result["decisions"]:
        node = int(row["node"])
        other = source[node]
        if any(row[key] != other[key] for key in ("player", "path", "action_ids")):
            raise ValueError("decision semantics differ")
        if row["player"] != seat or rule is None:
            continue
        actions = row["action_ids"]
        if actions != rule["actions"]:
            continue
        for combo, category in enumerate(categories):
            before = [vector[combo] for vector in row["probabilities"]]
            after = [vector[combo] for vector in other["probabilities"]]
            if (category != rule["category"] or before == after
                    or actions[_argmax(before)] != rule["from"]
                    or actions[_argmax(after)] != rule["to"]):
                continue
            for index, value in enumerate(after):
                row["probabilities"][index][combo] = value
            changed.append({"node": node, "combo": combo, "category": category})
    result["averaging"] = "declared"
    result["strategy_hash"] = canonical_profile_hash(result)
    return result, changed


def candidate_rules(reference, donor, board, ranges):
    hands = parse_weighted_range(ranges[1], "range1")
    categories = [omaha_best_value(hand["cards"], board)[0] for hand in hands]
    source = _rows(donor)
    rules = set()
    for row in reference["decisions"]:
        if row["player"] != 1:
            continue
        other = source[int(row["node"])]
        actions = row["action_ids"]
        for combo, category in enumerate(categories):
            before = [vector[combo] for vector in row["probabilities"]]
            after = [vector[combo] for vector in other["probabilities"]]
            old, new = actions[_argmax(before)], actions[_argmax(after)]
            if old != new:
                rules.add((tuple(actions), category, old, new))
    return [dict(actions=list(actions), category=category, **{"from": old, "to": new})
            for actions, category, old, new in sorted(rules)]


def joint_policy(reference, hero, opponent):
    for profile in (reference, hero, opponent):
        if profile.get("strategy_hash") != canonical_profile_hash(profile):
            raise ValueError("stale joint policy source hash")
    result = compose_one_seat_policy(reference, hero, 1)
    return compose_one_seat_policy(result, opponent, 0)


def evaluate(manifest, reference, hero, opponents, ranges):
    validate_evaluation_context(manifest, reference, ranges)
    values = {}
    for name, opponent in opponents.items():
        joint = joint_policy(reference, hero, opponent)
        validate_evaluation_context(manifest, joint, ranges)
        value = exhaustive_pair_policy_values(manifest, joint, ranges)[1]
        independent = traverse(manifest, joint, ranges, rank_hand=omaha_rank)[1]
        if not math.isfinite(value) or not math.isfinite(independent) or abs(value - independent) > 1e-8:
            raise ValueError("independent traversal disagrees")
        values[name] = value
    return values


def compare_rebuilt(expected, actual):
    """Compare discrete identities exactly and finite numerical results tolerantly."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(expected) != set(actual):
            raise ValueError("report keys differ")
        for key in expected:
            compare_rebuilt(expected[key], actual[key])
    elif isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            raise ValueError("report lengths differ")
        for a, b in zip(expected, actual):
            compare_rebuilt(a, b)
    elif type(expected) is float and type(actual) is float:
        if not math.isfinite(expected) or not math.isfinite(actual) or not math.isclose(
                expected, actual, rel_tol=1e-12, abs_tol=1e-8):
            raise ValueError("report EV differs")
    elif type(expected) is not type(actual) or expected != actual:
        raise ValueError("report identity differs")


def load_heldout(root):
    import hashlib
    folder = root / "research/strategy_generalization/results/fixed-opponent-plo4-v1/canonical-transfer-v2"
    index = json.loads((folder / "artifact-dc8a034d4bde9ffc7f44ae5e-artifact-index.json").read_text())
    def checked(name):
        path = index["logical_names"][name]
        raw = (folder / path).read_bytes()
        expected = next(row["sha256"] for row in index["files"] if row["path"] == path)
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("held-out artifact digest differs")
        return json.loads(raw)
    return checked("tree_manifest"), checked("target_solver"), checked("certified_transfer")


def rule_coverage(reference, donor, board, ranges, rule):
    """Count the gates separately for the acting seat's ordered hands."""
    apply_rule(reference, donor, board, ranges, None)
    hands = parse_weighted_range(ranges[1], "range1")
    categories = [omaha_best_value(hand["cards"], board)[0] for hand in hands]
    source = _rows(donor)
    counts = {"category_eligible_hands": sum(c == rule["category"] for c in categories),
              "signature_cells": 0, "category_signature_cells": 0, "transition_cells": 0}
    for row in reference["decisions"]:
        if row["player"] != 1 or row["action_ids"] != rule["actions"]:
            continue
        other = source[int(row["node"])]
        actions = row["action_ids"]
        for combo, category in enumerate(categories):
            counts["signature_cells"] += 1
            if category != rule["category"]:
                continue
            counts["category_signature_cells"] += 1
            before = [v[combo] for v in row["probabilities"]]
            after = [v[combo] for v in other["probabilities"]]
            if before != after and actions[_argmax(before)] == rule["from"] and actions[_argmax(after)] == rule["to"]:
                counts["transition_cells"] += 1
    counts["board_max_suit_count"] = max(sum(card[1] == suit for card in board) for suit in "cdhs")
    return counts


def run(root: Path, heldout_ranges: tuple[str, str]) -> dict[str, Any]:
    manifest, target, _argmax, donor, report = load_inputs(root)
    # Use the solver and transferred policies on both contexts. The held-out
    # transfer has a different source profile, which limits interpretation.
    reference = target
    board = manifest["board"].split(",")
    opponents = report["opponent_model_policy_documents"]
    baseline = evaluate(manifest, reference, reference, opponents, RANGES)
    rules = [None, *candidate_rules(reference, donor, board, RANGES)]
    scored = []
    for rule in rules:
        hero, changed = apply_rule(reference, donor, board, RANGES, rule)
        values = evaluate(manifest, reference, hero, opponents, RANGES)
        deltas = [values[name] - baseline[name] for name in baseline]
        scored.append({"rule": rule, "changed_cells": changed,
                       "ev": values, "worst_delta": min(deltas),
                       "mean_delta": sum(deltas) / len(deltas)})
    # Stable ties prefer the no-intervention control, then canonical rule order.
    best = max(range(len(scored)), key=lambda i: (
        scored[i]["worst_delta"], scored[i]["mean_delta"], -i))
    rule = scored[best]["rule"]
    held_manifest, held_reference, held_donor = load_heldout(root)
    if held_manifest["tree_hash"] == manifest["tree_hash"]:
        raise ValueError("held-out tree must differ")
    held_board = held_manifest["board"].split(",")
    held_policy, changed = apply_rule(
        held_reference, held_donor, held_board, heldout_ranges, rule)
    held_opponents = {"target_solver": held_reference, "certified_transfer": held_donor}
    held_base = evaluate(held_manifest, held_reference, held_reference, held_opponents, heldout_ranges)
    held_ev = evaluate(held_manifest, held_reference, held_policy, held_opponents, heldout_ranges)
    joint_policies = {
        f"{label}-{name}": joint_policy(held_reference, hero, opponent)
        for label, hero in (("baseline", held_reference), ("selected", held_policy))
        for name, opponent in held_opponents.items()
    }
    return {
        "schema": "pe-hybrid-semantic-transfer/v1", "issue": 724,
        "selection": "maximum worst root EV delta on training opponents; mean breaks ties",
        "training_tree": manifest["tree_hash"], "training_reference": reference["strategy_hash"],
        "training_donor": donor["strategy_hash"], "training_baseline": baseline,
        "training_rules": scored, "selected_rule": rule,
        "heldout_tree": held_manifest["tree_hash"],
        "heldout_ranges": list(heldout_ranges),
        "heldout_reference": held_reference["strategy_hash"],
        "heldout_donor": held_donor["strategy_hash"],
        "heldout_policy": held_policy, "heldout_changed_cells": changed,
        "heldout_joint_policies": joint_policies,
        "heldout_baseline_ev": held_base, "heldout_ev": held_ev,
        "heldout_delta": {name: held_ev[name] - held_base[name] for name in held_base},
        "limitations": [
            "Exploratory retrospective selection on one training context.",
            "Held-out donor uses a different source profile; only two opponent policies are available.",
            "Python traversals agree but share the hand evaluator; native certification is pending.",
            "No prospective, population profitability, or general transfer claim.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--range0", required=True)
    parser.add_argument("--range1", required=True)
    parser.add_argument("--policies-dir", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    result = run(root, (args.range0, args.range1))
    if args.policies_dir:
        args.policies_dir.mkdir(parents=True, exist_ok=False)
        for name, policy in result["heldout_joint_policies"].items():
            (args.policies_dir / f"{name}.json").write_text(
                json.dumps(policy, indent=2, sort_keys=True) + "\n")
    result["heldout_joint_policy_hashes"] = {
        name: policy["strategy_hash"]
        for name, policy in result.pop("heldout_joint_policies").items()
    }
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
