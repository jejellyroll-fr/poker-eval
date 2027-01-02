"""Enumerate combinations of the frozen semantic rules on the training tree."""

import argparse
import itertools
import json
import math
from pathlib import Path

from combo_attribution import intervene_combos
from hybrid_policy_discovery import _policy_node_combo_reach_probability, summarize_candidate_economics
from hybrid_semantic_transfer import (apply_rule, candidate_rules, evaluate, joint_policy,
                                      load_heldout, rule_coverage)
from hybrid_oracle_independent import RANGES, load_inputs


def analyze(root, max_changed_cells=4, export_dir=None):
    if type(max_changed_cells) is not int or max_changed_cells < 0:
        raise ValueError("changed-cell budget must be a nonnegative integer")
    manifest, reference, _, donor, report = load_inputs(root)
    board = manifest["board"].split(",")
    opponents = report["opponent_model_policy_documents"]
    rules = candidate_rules(reference, donor, board, RANGES)
    if len(rules) > 8:
        raise ValueError("exact subset audit is limited to eight rules")
    cells = []
    for rule in rules:
        _, changed = apply_rule(reference, donor, board, RANGES, rule)
        cells.append({(int(c["node"]), int(c["combo"])) for c in changed})
    if sum(map(len, cells)) != len(set().union(*cells)):
        raise ValueError("semantic rules overlap")
    if export_dir:
        export_dir.mkdir(parents=True, exist_ok=False)
    matrix, records, policies, joint_hashes = {}, {}, {}, {}
    for size in range(len(rules) + 1):
        for selected in itertools.combinations(range(len(rules)), size):
            name = "-".join(map(str, selected)) or "none"
            chosen = set().union(*(cells[i] for i in selected))
            by_node = {}
            for node, combo in sorted(chosen):
                by_node.setdefault(node, []).append(combo)
            hero = intervene_combos(reference, donor, 1, by_node) if chosen else reference
            policies[name] = hero
            values = evaluate(manifest, reference, hero, opponents, RANGES)
            if not all(math.isfinite(v) for v in values.values()):
                raise ValueError("non-finite training EV")
            matrix[name] = values
            records[name] = {"rules": list(selected), "changed_cells": sorted(map(list, chosen)),
                             "policy_hash": hero["strategy_hash"], "within_budget": len(chosen) <= max_changed_cells}
            if size <= 1:
                joint_hashes[name] = {}
                for model, opponent in opponents.items():
                    joint = joint_policy(reference, hero, opponent)
                    joint_hashes[name][model] = joint["strategy_hash"]
                    if export_dir:
                        (export_dir / f"{name}--{model}.json").write_text(json.dumps(joint, sort_keys=True) + "\n")
    baseline = matrix["none"]
    for name in matrix:
        records[name]["delta_vs_none_chips"] = {m: matrix[name][m] - baseline[m] for m in opponents}
    interactions = {}
    for a, b in itertools.combinations(range(len(rules)), 2):
        interactions[f"{a}-{b}"] = {m: matrix[f"{a}-{b}"][m] - matrix[str(a)][m]
            - matrix[str(b)][m] + baseline[m] for m in opponents}
    attribution, cell_coverage = {}, {}
    for index, changed in enumerate(cells):
        name = str(index)
        hero = policies[name]
        attribution[name] = {}
        cell_coverage[name] = {}
        reaches = {}
        for model, opponent in opponents.items():
            joint = joint_policy(reference, hero, opponent)
            reaches[model] = _policy_node_combo_reach_probability(manifest, joint, RANGES, hero_seat=1)
            cell_coverage[name][model] = {
                f"{row['node']}/{combo}": {"changed": (int(row['node']), combo) in changed,
                    "reach_probability": reaches[model][str(row['node'])][str(combo)],
                    "zero_reach": reaches[model][str(row['node'])][str(combo)] == 0}
                for row in hero["decisions"] if row["player"] == 1
                for combo in range(hero["combo_width"])}
        for node, combo in sorted(changed):
            reverted = intervene_combos(hero, reference, 1, {node: [combo]})
            values = evaluate(manifest, reference, reverted, opponents, RANGES)
            per_model = {}
            for model in opponents:
                probability = reaches[model][str(node)][str(combo)]
                per_model[model] = {"reach_probability": probability, "zero_reach": probability == 0,
                                    "marginal_ev_chips": matrix[name][model] - values[model]}
            attribution[name][f"{node}/{combo}"] = per_model
    dominance, equivalence = summarize_candidate_economics(matrix, tuple(opponents))
    eligible = [name for name in matrix if records[name]["within_budget"]]
    best = max(eligible, key=lambda n: (min(records[n]["delta_vs_none_chips"].values()),
        sum(records[n]["delta_vs_none_chips"].values()) / len(opponents),
        -len(records[n]["changed_cells"]), -len(records[n]["rules"]), n == "none", n))
    held_manifest, held_reference, held_donor = load_heldout(root)
    frozen_report = json.loads((root / "research/strategy_generalization/results/"
                                "hybrid-semantic-transfer-v1/report.json").read_text())
    held_ranges = tuple(frozen_report["heldout_ranges"])
    coverage = {str(i): rule_coverage(held_reference, held_donor, held_manifest["board"].split(","),
                                     held_ranges, rule) for i, rule in enumerate(rules)}
    return {"schema": "pe-hybrid-semantic-audit/v1", "issue": 724, "scope": "retrospective training only",
            "tree_hash": manifest["tree_hash"], "board": board, "ranges": list(RANGES),
            "range_hashes": reference["range_hashes"], "native_joint_policy_hashes": joint_hashes,
            "rules": rules, "max_changed_cells": max_changed_cells,
            "candidates": records, "ev_by_model_chips": matrix, "pair_interactions_chips": interactions,
            "single_rule_cell_attribution": attribution, "single_rule_cell_coverage": cell_coverage,
            "dominance": dominance,
            "heldout_rule_coverage": coverage, "heldout_tree": held_manifest["tree_hash"],
            "ev_equivalence_classes": equivalence, "selected_with_budget": best,
            "selection": "max worst delta, then mean delta, then fewer changed cells and rules",
            "attribution_semantics": "each cell reverted alone within its single-rule policy; deltas are not additive",
            "native_export_scope": "baseline and single-rule joint policies for each training opponent"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-changed-cells", type=int, default=4)
    parser.add_argument("--export-native-dir", type=Path)
    args = parser.parse_args()
    result = analyze(Path(__file__).resolve().parents[2], args.max_changed_cells, args.export_native_dir)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
