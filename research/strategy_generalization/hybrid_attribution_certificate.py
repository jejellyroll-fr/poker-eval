"""Verify hybrid attribution using permutations and inclusion-exclusion."""
import argparse
import hashlib
import json
from fractions import Fraction as F
from itertools import combinations, permutations
from pathlib import Path

from expanded_minimax_analysis import load_matrix

SOURCE_SHA256 = "8256dcb6cb42f7f68cac6308742b6f98ae93763e7d0720ec94161a1523ce2417"
PLAYERS = "ABC"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(source_path, report):
    raw = source_path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == SOURCE_SHA256, "source digest mismatch")
    matrix, provenance = load_matrix(source_path)
    require(source_path.read_bytes() == raw, "source changed during verification")
    source = json.loads(raw)
    require(report["schema"] == "pe-hybrid-shapley-attribution/v2"
            and report["source_sha256"] == SOURCE_SHA256
            and report["semantic_sha256"] == provenance["semantic_sha256"], "report identity mismatch")
    models = sorted(next(iter(matrix.values())))
    require(set(report["models"]) == set(models), "model set mismatch")
    subsets = ["".join(s) for n in range(4) for s in combinations(PLAYERS, n)]
    allocations = {}
    totals = {}
    for model in models:
        v = {s: F(matrix[s or "none"][model]) for s in subsets}
        row = report["models"][model]
        dividends = {s: sum((-1) ** (len(s) - len(t)) * v[t]
                             for t in subsets if set(t) <= set(s)) for s in subsets[1:]}
        require({s: F(x) for s, x in row["dividends"].items()} == dividends, "dividend mismatch")
        allocation = dict.fromkeys(PLAYERS, F(0))
        for order in permutations(PLAYERS):
            previous = ""
            for player in order:
                current = "".join(sorted(previous + player))
                allocation[player] += (v[current] - v[previous]) / 6
                previous = current
        require({p: F(x) for p, x in row["shapley"].items()} == allocation, "allocation mismatch")
        total = v["ABC"] - v[""]
        require(F(row["total_delta"]) == total == sum(allocation.values()), "total mismatch")
        require(set(row["marginals"]) == set(PLAYERS), "marginal IDs mismatch")
        for p in PLAYERS:
            changes = [v["".join(sorted(s + p))] - v[s] for s in subsets if p not in s]
            expected = {"minimum": min(changes), "maximum": max(changes),
                        "full_coalition": v["ABC"] - v[PLAYERS.replace(p, "")]}
            require({k: F(x) for k, x in row["marginals"][p].items()} == expected, "marginal mismatch")
        allocations[model], totals[model] = allocation, total

    def check_bounds(actual, values):
        low, high = min(values.values()), max(values.values())
        require((F(actual["minimum"]), F(actual["maximum"]), F(actual["uniform"])) ==
                (low, high, sum(values.values()) / len(values)), "prior bound mismatch")
        require(actual["minimizing_models"] == [m for m in models if values[m] == low]
                and actual["maximizing_models"] == [m for m in models if values[m] == high],
                "prior witness mismatch")

    sensitivity = report["prior_sensitivity"]
    check_bounds(sensitivity["total_delta"], totals)
    require(set(sensitivity["shapley"]) == set(PLAYERS), "prior allocation IDs mismatch")
    for p in PLAYERS:
        check_bounds(sensitivity["shapley"][p], {m: allocations[m][p] for m in models})
    pairs = [a + "-" + b for a, b in combinations(PLAYERS, 2)]
    require(set(sensitivity["pairwise_shapley_differences"]) == set(pairs), "pair IDs mismatch")
    for pair in pairs:
        a, b = pair.split("-")
        check_bounds(sensitivity["pairwise_shapley_differences"][pair],
                     {m: allocations[m][a] - allocations[m][b] for m in models})
    require(set(report["interventions"]) == set(PLAYERS), "intervention IDs mismatch")
    for p in PLAYERS:
        for m in models:
            original = source["intervention_attribution_by_candidate_model"][p][m]["interventions"][p]
            require(report["interventions"][p] ==
                    {k: original[k] for k in ("intervention_node", "ordered_hero_combo_index", "hero_hand")},
                    "intervention identity mismatch")
    return {"status": "verified", "models": len(models), "orders_per_model": 6}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.source, json.loads(args.report.read_bytes())), sort_keys=True))


if __name__ == "__main__":
    main()
