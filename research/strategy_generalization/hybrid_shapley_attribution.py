"""Attribute frozen hybrid EV changes across all intervention orders."""
import argparse
import hashlib
import json
from fractions import Fraction as F
from itertools import combinations
from pathlib import Path

from expanded_minimax_analysis import load_matrix

SOURCE_SHA256 = "8256dcb6cb42f7f68cac6308742b6f98ae93763e7d0720ec94161a1523ce2417"
PLAYERS = "ABC"
SUBSETS = ["".join(s) for n in range(4) for s in combinations(PLAYERS, n)]


def attribution(values):
    """Exact Möbius dividends and their Shapley allocation for one model."""
    if set(values) != set(SUBSETS):
        raise ValueError("all eight intervention subsets are required")
    values = {s: F(v) for s, v in values.items()}
    dividends = {}
    for subset in SUBSETS[1:]:
        dividends[subset] = values[subset] - values[""] - sum(
            value for smaller, value in dividends.items() if set(smaller) < set(subset))
    allocation = {p: sum(v / len(s) for s, v in dividends.items() if p in s) for p in PLAYERS}
    marginal = {}
    for p in PLAYERS:
        others = [s for s in SUBSETS if p not in s]
        changes = [values["".join(sorted(s + p))] - values[s] for s in others]
        marginal[p] = {"minimum": min(changes), "maximum": max(changes),
                       "full_coalition": values["ABC"] - values[PLAYERS.replace(p, "")]}
    total = values["ABC"] - values[""]
    if sum(allocation.values()) != total or sum(dividends.values()) != total:
        raise ValueError("attribution does not reconcile")
    return {"total_delta": total, "dividends": dividends, "shapley": allocation, "marginals": marginal}


def strings(value):
    if isinstance(value, dict):
        return {k: strings(v) for k, v in value.items()}
    return str(value)


def build_report(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        raise ValueError("unexpected frozen matrix digest")
    matrix, provenance = load_matrix(path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError("matrix changed during validation")
    source = json.loads(raw)
    models = sorted(next(iter(matrix.values())))
    rows = {}
    for model in models:
        values = {s: matrix[s or "none"][model] for s in SUBSETS}
        result = attribution(values)
        # Archived interactions use floating-point subtraction.
        for subset in ("AB", "AC", "BC", "ABC"):
            archived = F(source["pair_and_three_way_interactions_chips"][model][subset])
            if abs(result["dividends"][subset] - archived) > F(1, 10**10):
                raise ValueError("archived interaction differs")
        rows[model] = strings(result)
    return {"schema": "pe-hybrid-shapley-attribution/v1", "source_sha256": SOURCE_SHA256,
            "semantic_sha256": provenance["semantic_sha256"], "models": rows,
            "interventions": {
                p: {k: source["intervention_attribution_by_candidate_model"][p][models[0]]["interventions"][p][k]
                    for k in ("intervention_node", "ordered_hero_combo_index", "hero_hand")}
                for p in PLAYERS},
            "scope": "Exact arithmetic on archived binary64 root EVs. Shapley values average "
                     "marginals over all intervention orders. Dividends expose interactions. "
                     "Finite fixed opponents and one retrospective tree only; tiny values may "
                     "reflect floating-point rounding in the source."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(args.source)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
