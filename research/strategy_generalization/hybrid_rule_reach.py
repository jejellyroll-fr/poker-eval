"""Measure reach-weighted coverage of a frozen hybrid intervention."""

import argparse
import hashlib
import json
from pathlib import Path

from hybrid_oracle_independent import RANGES, load_inputs, traverse
from hybrid_rule_support import ROOT, HELD_RANGES, load_heldout, report as support_report
from hybrid_semantic_transfer import _rows, apply_rule, joint_policy


def coverage(manifest, reference, donor, opponents, ranges, rule):
    seat = 1  # joint_policy assigns the transferred hero to seat 1.
    board = manifest["board"].split(",")
    selected, changed = apply_rule(reference, donor, board, ranges, rule, seat)
    before, after = _rows(reference), _rows(selected)
    result = {}
    for model, opponent in sorted(opponents.items()):
        phases = {}
        for label, hero in (("reference", reference), ("selected", selected)):
            joint = joint_policy(reference, hero, opponent)
            _, _, reach = traverse(manifest, joint, ranges)
            field = f"seat{seat}_combo"
            total = sum(sum(reach[str(node)][field]) for node, row in before.items()
                        if row["player"] == seat)
            changed_reach = weighted_tv = 0.0
            for cell in changed:
                node, combo = cell["node"], cell["combo"]
                mass = reach[str(node)][field][combo]
                tv = sum(abs(a[combo] - b[combo]) for a, b in zip(
                    before[node]["probabilities"], after[node]["probabilities"])) / 2
                changed_reach += mass
                weighted_tv += mass * tv
            if changed_reach > total + 1e-12 or weighted_tv > changed_reach + 1e-12:
                raise ValueError("inconsistent reach accounting")
            phases[label] = {"seat_decision_reach": total, "changed_cell_reach": changed_reach,
                             "changed_reach_fraction": changed_reach / total if total else None,
                             "reach_weighted_action_tv": weighted_tv}
        result[model] = phases
    return result


def report():
    support = support_report()
    manifest, reference, _, donor, source = load_inputs(ROOT)
    held_manifest, held_reference, held_donor = load_heldout()
    rule = support["rule"]
    raw = (ROOT / "research/strategy_generalization/results/hybrid-semantic-transfer-v1/report.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != support["source_report_sha256"]:
        raise ValueError("frozen source changed during analysis")
    return {"schema": "hybrid-rule-reach/v1", "source_report_sha256": support["source_report_sha256"],
            "rule": rule,
            "training": coverage(manifest, reference, donor, source["opponent_model_policy_documents"], RANGES, rule),
            "heldout": coverage(held_manifest, held_reference, held_donor,
                                {"target_solver": held_reference, "certified_transfer": held_donor},
                                HELD_RANGES, rule),
            "scope": "Unconditional expected seat decisions under each joint policy. A path can visit multiple "
                     "decision nodes, so summed reach is not a probability of at least one intervention. "
                     "Action TV is the per-cell total variation between reference and selected policies."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = report()
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
