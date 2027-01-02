"""Measure where a frozen hybrid rule can change cells on each declared context."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from hybrid_oracle_independent import RANGES, load_inputs
from hybrid_semantic_transfer import _argmax, _rows, apply_rule
from policy_interventions import validate_evaluation_context
from solver_profile_rows import omaha_best_value, parse_weighted_range

ROOT = Path(__file__).resolve().parents[2]
HELD_RANGES = ("AcAdKsQd:2,AsKhJdJh:1,KcKdTs9h:0.5,8c8d6h6s:1",
               "AsAdQcQs:1,KhKcJcJd:2,TdTs8s8h:1,6c6d4h4s:0.5")
FOLDER = ROOT / "research/strategy_generalization/results/fixed-opponent-plo4-v1/canonical-transfer-v2"


def support(reference, donor, board, ranges, rule, seat=1):
    # Validate the same identities and decision semantics used by the application.
    _, changed = apply_rule(reference, donor, board, ranges, rule, seat)
    hands = parse_weighted_range(ranges[seat], f"range{seat}")
    categories = [omaha_best_value(hand["cards"], board)[0] for hand in hands]
    donors = _rows(donor)
    counts = Counter({key: 0 for key in ("no_rule", "action_signature", "category", "from_action",
                                         "to_action", "unchanged", "changed")})
    nodes = []
    for row in reference["decisions"]:
        if row["player"] != seat:
            continue
        node_counts = Counter()
        actions = row["action_ids"]
        other = donors[int(row["node"])]
        for combo, category in enumerate(categories):
            before = [v[combo] for v in row["probabilities"]]
            after = [v[combo] for v in other["probabilities"]]
            if rule is None:
                reason = "no_rule"
            elif actions != rule["actions"]:
                reason = "action_signature"
            elif category != rule["category"]:
                reason = "category"
            elif before == after:
                reason = "unchanged"
            elif actions[_argmax(before)] != rule["from"]:
                reason = "from_action"
            elif actions[_argmax(after)] != rule["to"]:
                reason = "to_action"
            else:
                reason = "changed"
            node_counts[reason] += 1
        counts.update(node_counts)
        nodes.append({"node": row["node"], "counts": dict(node_counts)})
    if counts["changed"] != len(changed):
        raise ValueError("support counts disagree with applied rule")
    return {"counts": dict(counts), "nodes": nodes, "changed_cells": changed}


def load_heldout():
    index = json.loads((FOLDER / "artifact-dc8a034d4bde9ffc7f44ae5e-artifact-index.json").read_text())
    documents = []
    for name in ("tree_manifest", "target_solver", "certified_transfer"):
        path = index["logical_names"][name]
        raw = (FOLDER / path).read_bytes()
        expected = next(row["sha256"] for row in index["files"] if row["path"] == path)
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("held-out artifact digest differs")
        documents.append(json.loads(raw))
    return documents


def report():
    source = ROOT / "research/strategy_generalization/results/hybrid-semantic-transfer-v1/report.json"
    raw = source.read_bytes()
    frozen = json.loads(raw)
    manifest, reference, _, donor, _ = load_inputs(ROOT)
    held_manifest, held_reference, held_donor = load_heldout()
    if (frozen["training_reference"] != reference["strategy_hash"]
            or frozen["training_donor"] != donor["strategy_hash"]
            or frozen["heldout_reference"] != held_reference["strategy_hash"]
            or frozen["heldout_donor"] != held_donor["strategy_hash"]
            or frozen["training_tree"] != manifest["tree_hash"]
            or frozen["heldout_tree"] != held_manifest["tree_hash"]
            or frozen["heldout_ranges"] != list(HELD_RANGES)):
        raise ValueError("frozen context identity differs")
    rule = frozen["selected_rule"]
    validate_evaluation_context(manifest, reference, RANGES)
    validate_evaluation_context(manifest, donor, RANGES)
    validate_evaluation_context(held_manifest, held_reference, HELD_RANGES)
    validate_evaluation_context(held_manifest, held_donor, HELD_RANGES)
    training = support(reference, donor, manifest["board"].split(","), RANGES, rule)
    heldout = support(held_reference, held_donor, held_manifest["board"].split(","), HELD_RANGES, rule)
    if heldout["changed_cells"] != frozen["heldout_changed_cells"]:
        raise ValueError("held-out changes differ from frozen report")
    selected = [entry for entry in frozen["training_rules"] if entry["rule"] == rule]
    if len(selected) != 1 or selected[0]["changed_cells"] != training["changed_cells"]:
        raise ValueError("training changes differ from frozen report")
    return {"schema": "hybrid-rule-support/v2", "source_report_sha256": hashlib.sha256(raw).hexdigest(),
            "rule": rule, "training": training, "heldout": heldout,
            "semantics": "Exclusive first failed predicate per seat-1 decision cell. Counts are unweighted "
                         "and do not measure reach or EV. No rule is refitted on held-out data."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = report()
    with args.output.open("x") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
