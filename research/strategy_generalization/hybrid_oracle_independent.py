"""Independent compatible-hand oracle for the historical hybrid experiment.

This module intentionally does not import the production fixed-opponent
traversal or the hybrid discovery implementation. It shares the range parser,
default ranker and policy hash utilities. Callers may supply an independent
ranker for cross-checks.
"""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from typing import Any

from solver_profile_rows import omaha_best_value, parse_weighted_range
from solver_profiles import canonical_profile_hash

RANGES = (
    "AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1",
    "AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5",
)
CELLS = {"A": (0, 2), "B": (3, 0), "C": (3, 3)}
SUBSETS = ("none", "A", "B", "C", "AB", "AC", "BC", "ABC")


def load_inputs(root: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    path = root / "research/strategy_generalization/results/fixed-opponent-plo4-v1"
    report = json.loads((root / "research/strategy_generalization/results/opponent-robustness-v1.json").read_text())
    manifest = json.loads((path / "plo4-solver-two-raise-1-tree-manifest.json").read_text())
    reference = json.loads((path / "plo4-solver-two-raise-1-source-profile.json").read_text())
    argmax = json.loads((path / "target-fit-made-category-argmax-profile.json").read_text())
    transfer = json.loads((path / "v4-profile0-to-v3-profile1-certified_transfer-profile.json").read_text())
    return manifest, reference, argmax, transfer, report


def candidate(subset: str, reference: dict[str, Any], argmax: dict[str, Any],
              transfer: dict[str, Any]) -> dict[str, Any]:
    # Construct seat-1 full policy directly; no production composition helper.
    result = copy.deepcopy(reference)
    a_rows = {int(row["node"]): row for row in argmax["decisions"]}
    t_rows = {int(row["node"]): row for row in transfer["decisions"]}
    for row in result["decisions"]:
        source = a_rows[int(row["node"])]
        if int(row["player"]) == 1:
            row["probabilities"] = copy.deepcopy(source["probabilities"])
    selected = set() if subset == "none" else set(subset)
    rows = {int(row["node"]): row for row in result["decisions"]}
    for label in selected:
        node, combo = CELLS[label]
        target_row, donor_row = rows[node], t_rows[node]
        for action in range(len(target_row["action_ids"])):
            target_row["probabilities"][action][combo] = donor_row["probabilities"][action][combo]
    result["strategy_hash"] = canonical_profile_hash(result)
    return result


def traverse(manifest: dict[str, Any], profile: dict[str, Any], ranges: tuple[str, str],
             rank_hand=omaha_best_value) -> tuple[float,float,dict[str,Any]]:
    nodes = {int(row["id"]): row for row in manifest["nodes"]}
    policy = {int(row["node"]): row["probabilities"] for row in profile["decisions"]}
    hands = [parse_weighted_range(ranges[s], f"range{s}") for s in (0,1)]
    board_text = manifest["board"].replace(",", "")
    board = [board_text[i:i+2] for i in range(0,len(board_text),2)]
    ranks = [[rank_hand(h["cards"], board) for h in hands[s]] for s in (0,1)]
    pairs = [(i,j,float(a["weight"])*float(b["weight"]))
             for i,a in enumerate(hands[0]) for j,b in enumerate(hands[1])
             if not (a["mask"] & b["mask"])]
    mass=sum(row[2] for row in pairs)
    ev=[0.0,0.0]
    reach={str(node):{"seat0_combo": [0.0]*len(hands[0]),"seat1_combo":[0.0]*len(hands[1])} for node in nodes}
    for i,j,w in pairs:
        scale=w/mass
        def visit(nid:int, p:float, combo0: int = i, combo1: int = j,
                  pair_scale: float = scale)->tuple[float,float]:
            if p==0.0: return (0.0,0.0)
            node=nodes[nid]
            if node.get("terminal") is True:
                if node.get("terminal_kind")=="fold": return tuple(float(x) for x in node["payoff"])
                vals=[]
                for seat in (0,1):
                    my,op=(ranks[seat][combo0 if seat==0 else combo1],
                           ranks[1-seat][combo1 if seat==0 else combo0])
                    pot=float(node["pot"])-float(node.get("rake",0.0)); invested=float(node["invested"][seat])
                    vals.append(pot-invested if my>op else (-invested if my<op else pot/2-invested))
                return vals[0],vals[1]
            seat=int(node["player"]); combo=combo0 if seat==0 else combo1
            reach[str(nid)][f"seat{seat}_combo"][combo]+=pair_scale*p
            vals=[0.0,0.0]
            for action,edge in enumerate(node["actions"]):
                chance=float(policy[nid][action][combo])
                child=visit(int(edge["child"]),p*chance,combo0,combo1,pair_scale)
                vals[0]+=chance*child[0]; vals[1]+=chance*child[1]
            return vals[0],vals[1]
        val=visit(0,1.0)
        ev[0]+=scale*val[0]; ev[1]+=scale*val[1]
    return ev[0],ev[1],reach


def matrix(root: Path) -> dict[str, Any]:
    manifest, target, argmax, transfer, report=load_inputs(root)
    models=report["opponent_model_policy_documents"]
    candidates={key:candidate(key,target,argmax,transfer) for key in SUBSETS}
    ev={}; reaches={}
    for cid,hero in candidates.items():
        ev[cid]={}; reaches[cid]={}
        for mid,opponent in models.items():
            joint=copy.deepcopy(target)
            jrows={int(row["node"]):row for row in joint["decisions"]}
            for source,seat in ((hero,1),(opponent,0)):
                srows={int(row["node"]):row for row in source["decisions"]}
                for nid,row in jrows.items():
                    if int(row["player"])==seat:
                        row["probabilities"]=copy.deepcopy(srows[nid]["probabilities"])
            joint["strategy_hash"]=canonical_profile_hash(joint)
            _v0,v1,r=traverse(manifest,joint,RANGES)
            ev[cid][mid]=v1; reaches[cid][mid]=r
    return {"ev":ev,"reach":reaches}


def build_report(root: Path) -> dict[str, Any]:
    raw=matrix(root); ev=raw["ev"]
    model_ids=list(next(iter(ev.values())))
    interactions={}
    for model in model_ids:
        value={key: ev[key][model] for key in ev}
        interactions[model]={
            "AB": value["AB"]-value["A"]-value["B"]+value["none"],
            "AC": value["AC"]-value["A"]-value["C"]+value["none"],
            "BC": value["BC"]-value["B"]-value["C"]+value["none"],
            "ABC": value["ABC"]-value["AB"]-value["AC"]-value["BC"]+
                   value["A"]+value["B"]+value["C"]-value["none"],
        }
    dominance=[]
    for left in ev:
        for right in ev:
            if left!=right and all(ev[left][model]>=ev[right][model]-1e-10 for model in model_ids):
                dominance.append({"dominant":left,"dominated":right,
                                  "strict_models":[m for m in model_ids if ev[left][m]>ev[right][m]+1e-10]})
    return {
        "schema":"pe-hybrid-independent-oracle/v1",
        "oracle_kind":"separate compatible-private-hand policy traversal",
        "source_dependencies_shared":["solver_profile_rows.parse_weighted_range",
            "solver_profile_rows.omaha_best_value","solver_profiles.canonical_profile_hash"],
        "source_dependencies_not_shared":["fixed_opponent_profile_eval.exhaustive_pair_policy_values",
            "hybrid_policy_discovery"],
        "root_ev_by_subset_and_model_chips":ev,
        "reach_by_subset_and_model":raw["reach"],
        "pair_and_three_way_interactions_chips":interactions,
        "weak_dominance":dominance,
        "root_reach_mass_check":"Root compatible-pair prior is normalized to one; each stored node vector is unconditional weighted reach mass per acting-seat combo.",
        "limitations":["Uses the repository's shared Omaha hand evaluator and weighted-range parser.",
            "Historical bounded PLO4 river fixture only; no prospective generalization claim.",
            "The intervention cells are literal fixture identities, not portable semantic rules."],
    }


def serialize(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=2, sort_keys=True) + "\n"


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=root /
                        "research/strategy_generalization/results/hybrid-policy-oracle-v1.json")
    args = parser.parse_args()
    args.output.write_text(serialize(build_report(root)), encoding="utf-8")


if __name__ == "__main__":
    main()
