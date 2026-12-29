"""Generate the pinned synthetic producer-neutral examples without tracker data."""
import argparse
import json
from pathlib import Path

from .prefix_adapter import MODEL, digest, project_prefix


def synthetic_hand(bb_action="fold", hero_action="fold", river="2h"):
    actions = [
        {"index": 0, "seat": "s0", "kind": "bet", "added": "10.5", "to": "10.5"},
        {"index": 1, "seat": "s1", "kind": "raise", "added": "26.3", "to": "26.3"},
        {"index": 2, "seat": "s2", "kind": "call", "added": "26.3", "to": "26.3"},
        {"index": 3, "seat": "s0", "kind": "raise", "added": "36", "to": "46.5"},
    ]
    if bb_action is not None:
        actions.append({"index": 4, "seat": "s1", "kind": bb_action,
                        "added": "20.2" if bb_action == "call" else "0",
                        "to": "46.5" if bb_action == "call" else "26.3"})
        actions.append({"index": 5, "seat": "s2", "kind": hero_action,
                        "added": "20.2" if hero_action == "call" else "0",
                        "to": "46.5" if hero_action == "call" else "26.3"})
    return {
        "decision_key": "local-synthetic-plo4-" + (bb_action or "pending"),
        "game": "plo4_high_cash", "units": "BB", "flop": "Ks9d6d",
        "hero_cards": "6c6s7s8c",
        "starting_seats": [{"seat": s, "prior": "3.5", "starting_stack": "50"}
                           for s in ("s0", "s1", "s2")],
        "preflop_actions": [
            {"index": i, "seat": seat, "kind": kind, "added": added, "to": to}
            for i, (seat, kind, added, to) in enumerate([
                ("s0", "post", "0.5", "0.5"), ("s1", "post", "1", "1"),
                ("s2", "raise", "3.5", "3.5"), ("s0", "call", "3", "3.5"),
                ("s1", "call", "2.5", "3.5")])],
        "actions": actions, "pending_at_decision": ["s2"] if bb_action else ["s1", "s2"],
        "eligible_pots": 1, "future": {"river": river, "showdown": "private",
                                        "payout": "ignored"},
    }


def fixtures():
    folded = project_prefix(synthetic_hand(), 5)
    three = project_prefix(synthetic_hand("call"), 5)
    pending = project_prefix(synthetic_hand("call"), 4)
    pending["decision_key"] = "local-synthetic-plo4-pending"
    pending["pending"] = ["s1", "s2"]
    hero, sb = "6c6s7s8c", "KdKhQcJd"

    def model(prefix, revision, deals):
        return {"schema": MODEL, "prefix_sha256": digest(prefix), "revision": revision,
                "units": "BB", "conditioning": "at_node_posterior", "payoff": "high_only",
                "rake": {"fraction": "1/20", "cap": "1"}, "joint_deals": deals}

    def folded_deals(hands):
        return [{"live": [hero, sb], "folded": [hand], "weight": "1/2"} for hand in hands]

    return {
        "prefix_folded.json": folded, "prefix_three_live.json": three,
        "prefix_pending.json": pending,
        "model_row1.json": model(folded, "synthetic-659-row1/v1",
                                 folded_deals(["7cJc8sAs", "QdAd5c9c"])),
        "model_row2.json": model(folded, "synthetic-659-row2/v1",
                                 folded_deals(["QdAd9cJc", "5c7c8sAs"])),
        "model_three_live.json": model(three, "synthetic-659-three-live/v1",
                                       [{"live": [hero, sb, "7cJc8sAs"],
                                         "folded": [], "weight": "1"}]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for name, value in fixtures().items():
        (args.output_dir / name).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
