#!/usr/bin/env python3
"""Audit finite-model hybrid interventions and select under hard per-policy budgets."""
import argparse
import hashlib
import itertools
import json
import math
import sys
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from expanded_minimax_analysis import load_matrix
from minimax_json import decode_json_object
from safety_constrained_selection import prepare, solve, solve_square


def subsets(letters):
    return ["".join(s) or "none" for n in range(len(letters) + 1)
            for s in itertools.combinations(letters, n)]


def minimax_with_oracle(matrix, oracle, prior):
    candidates, models, ev, _, _, nominal, _ = prepare(matrix, prior, [])
    regrets = {c: {m: oracle[m] - ev[c][m] for m in models} for c in candidates}
    work = sum(math.comb(len(candidates), k) * math.comb(len(models), k)
               for k in range(1, min(len(candidates), len(models)) + 1))
    if work > 200_000:
        raise ValueError("minimax enumeration exceeds budget")
    best = None
    for size in range(1, min(len(candidates), len(models)) + 1):
        for support in itertools.combinations(candidates, size):
            for tight in itertools.combinations(models, size):
                solution = solve_square([[1] * size + [0]] +
                    [[regrets[c][m] for c in support] + [-1] for m in tight], [1] + [0] * size)
                if solution is None or min(solution[:-1]) < 0:
                    continue
                q, risk = solution[:-1], solution[-1]
                if any(sum(w * regrets[c][m] for c, w in zip(support, q)) > risk for m in models):
                    continue
                value = sum(w * nominal[c] for c, w in zip(support, q))
                mix = dict(zip(support, q))
                key = (risk, -value, tuple(mix.get(c, 0) for c in candidates))
                if best is None or key < best[0]:
                    best = key, mix
    if best is None:
        raise ValueError("no minimax vertex")
    key, mix = best
    return {"max_regret_chips": str(key[0]), "nominal_ev_chips": str(-key[1]),
            "weights": {c: str(w) for c, w in mix.items() if w}, "systems": work}


def audit_attribution(report, matrix):
    names = subsets("ABC")
    models = sorted(report["model_set"])
    if set(report["intervention_count"]) != set(names):
        raise ValueError("unexpected intervention subsets")
    if set(report["intervention_provenance"]) != set(names):
        raise ValueError("unexpected provenance subsets")
    ledger, identities = {}, {}
    for c in names:
        letters = "" if c == "none" else c
        if report["intervention_count"][c] != len(letters):
            raise ValueError("intervention budget differs")
        records = report["intervention_provenance"][c]["attribution_by_model"]
        if set(records) != set(models):
            raise ValueError("attribution models differ")
        ledger[c] = {}
        for m in models:
            record = records[m]
            if record["hero_seat"] != report["hero_seat"]:
                raise ValueError("hero seat differs")
            if not math.isclose(record["root_ev_chips"], matrix[c][m], abs_tol=1e-9, rel_tol=1e-12):
                raise ValueError("attribution root EV differs")
            interventions = record.get("interventions", {})
            if set(interventions) != set(letters):
                raise ValueError("intervention identities differ")
            reach = {}
            for letter, item in interventions.items():
                identity = (item["intervention_node"], item["ordered_hero_combo_index"], item["hero_hand"])
                if identities.setdefault(letter, identity) != identity:
                    raise ValueError("intervention identity differs across models or subsets")
                reverted = letters.replace(letter, "") or "none"
                delta = matrix[c][m] - matrix[reverted][m]
                probability = item["reach_probability"]
                if (not math.isfinite(probability) or not 0 <= probability <= 1
                        or item["zero_reach"] != (probability == 0)
                        or not math.isclose(item["marginal_root_ev_delta_chips"], delta,
                                            abs_tol=1e-9, rel_tol=1e-12)):
                    raise ValueError("intervention reach or marginal differs")
                reach[letter] = {"reach_probability": probability, "marginal_delta_chips": delta,
                                 "node": item["intervention_node"], "hero_hand": item["hero_hand"]}
            ledger[c][m] = reach
    interactions = {}
    for m in models:
        interactions[m] = {}
        for c in ("AB", "AC", "BC", "ABC"):
            value = sum((-1) ** (len(c) - len(s)) * Fraction(matrix[s or "none"][m])
                        for n in range(len(c) + 1) for s in itertools.combinations(c, n)
                        for s in ["".join(s)])
            declared = report["pair_and_three_way_interactions_chips"][m][c]
            if not math.isclose(float(value), declared, abs_tol=1e-9, rel_tol=1e-12):
                raise ValueError("interaction differs")
            interactions[m][c] = str(value)
    return ledger, interactions, identities


def budget_analysis(matrix, prior, cap):
    candidates = subsets("ABC")
    models = sorted(prior)
    oracle = {m: max(Fraction(matrix[c][m]) for c in candidates) for m in models}
    results = {}
    def select_with_full_oracle(restricted, constraints):
        result = solve(restricted, prior, constraints)
        if result["status"] == "optimal":
            result["regret_by_model_chips"] = {
                m: str(oracle[m] - Fraction(result["ev_by_model_chips"][m])) for m in models}
        return result

    for budget in range(4):
        allowed = [c for c in candidates if (0 if c == "none" else len(c)) <= budget]
        restricted = {c: matrix[c] for c in allowed}
        nominal = select_with_full_oracle(restricted, [])
        # Keep the same full-family regret oracle at every budget.
        constraints = [{"type": "min_ev", "model": m, "value": oracle[m] - Fraction(cap)} for m in models]
        constrained = select_with_full_oracle(restricted, constraints)
        pure = min(allowed, key=lambda c: (max(oracle[m] - Fraction(matrix[c][m]) for m in models), c))
        results[str(budget)] = {"allowed": allowed, "nominal": nominal,
                                "pure_minimax": {"candidate": pure,
                                    "max_regret_chips": str(max(oracle[m] - Fraction(matrix[pure][m]) for m in models))},
                                "mixed_minimax": minimax_with_oracle(restricted, oracle, prior),
                                "regret_capped_nominal": constrained}
    return results


def build_report(paths, config_path):
    raw = config_path.read_bytes()
    config = decode_json_object(raw)
    if set(config) != {"schema", "sources", "regret_cap_chips"} or config["schema"] != "pe-hybrid-complexity-config/v1":
        raise ValueError("unsupported configuration")
    if set(paths) != set(config["sources"]):
        raise ValueError("source labels differ")
    cap = config["regret_cap_chips"]
    if type(cap) not in (int, float) or not math.isfinite(cap) or cap < 0:
        raise ValueError("invalid regret cap")
    outputs = {}
    for label, path in sorted(paths.items()):
        matrix, provenance = load_matrix(path)
        if provenance["sha256"] != config["sources"][label]:
            raise ValueError("source digest differs")
        report = decode_json_object(path.read_bytes())
        if report.get("schema") != "pe-hybrid-policy-ev-matrix/v4":
            raise ValueError("v4 source required")
        ledger, interactions, identities = audit_attribution(report, matrix)
        models = report["model_set"]
        hashes = {m: report.get("opponent_registry_records", {}).get(m, {}).get(
            "behavioral_policy_hash", report["model_policy_hashes"][m]) for m in models}
        groups = {}
        for m in sorted(models):
            groups.setdefault(hashes[m], []).append(m)
        priors = {"uniform_ids": {m: 1 / len(models) for m in models},
                  "equal_behavior_groups": {m: 1 / len(groups) / len(groups[hashes[m]]) for m in models}}
        if hashlib.sha256(path.read_bytes()).hexdigest() != provenance["sha256"]:
            raise ValueError("source changed during analysis")
        outputs[label] = {"source": provenance, "identity_groups": list(groups.values()),
                          "group_identity_basis": ("behavioral_policy_hash" if "opponent_registry_records" in report
                                                   else "full_policy_artifact_hash"),
                          "intervention_identities": {k: list(v) for k, v in identities.items()},
                          "attribution": ledger, "interactions_chips": interactions,
                          "budgets_by_prior": {name: budget_analysis(matrix, prior, cap)
                                               for name, prior in priors.items()}}
    return {"schema": "pe-hybrid-complexity-frontier/v1", "config_sha256": hashlib.sha256(raw).hexdigest(),
            "configuration": config, "results": outputs,
            "scope": "Hard intervention count per complete policy; regret against all eight subsets on the same fixture.",
            "limitations": ["The two source families share a fixture and models; neither is a held-out test.",
                            "Reach is per intervention and cannot be summed as unique coverage.",
                            "Control policies have no declared intervention cost and are excluded.",
                            "No semantic transfer or population guarantee is established."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--historical", type=Path, required=True)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build_report({"historical": args.historical, "registry": args.registry}, args.config)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
