"""Read an explicit synthetic or exported manifest and write a report to stdout."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

from .report import (Decision, Identity, flop_jobs_report, next_card_report,
                     ordered_runout_report, report_json)


def identity(data):
    data = dict(data)
    data["board"] = tuple(data["board"])
    data["prefix"] = tuple(tuple(action) for action in data["prefix"])
    data["actions"] = tuple(data["actions"])
    return Identity(**data)


def decision(data):
    data = dict(data)
    data["identity"] = identity(data["identity"])
    for field in ("frequencies", "ev", "textures", "quality"):
        if field in data and data[field] is not None:
            data[field] = tuple(data[field])
    return Decision(**data)


def joint_deals(rows, ordered, template=None):
    """Decode explicit private deals without silently merging duplicate reach keys."""
    from .joint_chance import JointDeal, OrderedJointDeal
    result = []
    for row in rows:
        pockets = tuple(tuple(pocket) for pocket in row["pockets"])
        if ("reach" in row) == ("action_paths" in row):
            raise ValueError("each joint deal requires reach or action_paths exclusively")
        if "action_paths" in row:
            if template is None:
                raise ValueError("action paths require a decision template")
            from .path_reach import path_reach
            paths = path_reach(row["action_paths"], template.prefix, ordered)
            entries = [[*(key if ordered else (key,)), value] for key, value in paths.items()]
        else:
            entries = row["reach"]
        reach = {}
        for entry in entries:
            if not isinstance(entry, list) or len(entry) != (3 if ordered else 2):
                raise ValueError("invalid joint reach entry")
            cards = entry[:-1]
            if any(type(card) is not int or not 0 <= card < 52 for card in cards):
                raise ValueError("invalid joint reach card")
            key = tuple(cards) if ordered else cards[0]
            if key in reach:
                raise ValueError("duplicate joint reach entry")
            reach[key] = entry[-1]
        cls = OrderedJointDeal if ordered else JointDeal
        result.append(cls(pockets, row["weight"], reach))
    return result


def resolve_rows(data, manifest_path, workers):
    """Load independent policy exports in input order, optionally in parallel."""
    if not 1 <= workers <= 32:
        raise ValueError("workers must be between 1 and 32")

    def resolve(row):
        key = tuple(row["id"]) if data["mode"] == "ordered_runout" else row["id"]
        if "native_policy" not in row:
            return (key, decision(row["decision"])), None
        from .native_policy import load_policy_decision
        if "decision" in row:
            raise ValueError("row cannot contain both decision and native_policy")
        spec = row["native_policy"]
        path = Path(manifest_path).resolve().parent / spec["path"]
        projected, binding = load_policy_decision(
            path, identity(row["identity"]), spec["context_hash"], spec["action_ids"],
            spec["total_weight"], spec.get("policy", "source"),
            hand_card_count=spec.get("hand_card_count", 4), export_sha256=spec.get("export_sha256"),
            dead_cards=data["dead"] if data["mode"] in ("next_card", "ordered_runout") else ())
        return (key, projected), {"id": key, **binding}

    if workers == 1:
        resolved = list(map(resolve, data["rows"]))
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            resolved = list(pool.map(resolve, data["rows"]))
    return [row for row, _ in resolved], [binding for _, binding in resolved if binding is not None]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", help="JSON manifest path")
    parser.add_argument("--texture-library", help="built poker-eval shared library for #149 texture IDs")
    parser.add_argument("--workers", type=int, default=1, help="parallel policy readers (1..32)")
    args = parser.parse_args()
    try:
        with open(args.manifest, encoding="utf-8") as source:
            data = json.load(source)
        if data["schema"] != "pe-reach-input/v1":
            raise ValueError("unsupported input schema")
        template = identity(data["template"])
        rows, bindings = resolve_rows(data, args.manifest, args.workers)
        joint = data.get("joint_deals")
        if "joint_deals" in data and (not isinstance(joint, list) or
                data["mode"] not in ("next_card", "ordered_runout") or
                any(key in data for key in ("chance_weights", "turn_weights", "river_weights"))):
            raise ValueError("joint deals require a card mode without separate chance weights")
        if "joint_hand_card_count" in data and joint is None:
            raise ValueError("joint_hand_card_count requires joint deals")
        if joint is not None:
            path_modes = {"action_paths" in row for row in joint}
            if len(path_modes) > 1:
                raise ValueError("joint deals must use a consistent reach evidence mode")
            deals = joint_deals(joint, data["mode"] == "ordered_runout", template)
            if deals and deals[0].pockets and any(
                    b["hand_card_count"] != len(deals[0].pockets[0]) for b in bindings):
                raise ValueError("native policy and joint deals use different private-card widths")
            native_keys = {b["id"] for b in bindings}
        if data["mode"] == "next_card":
            weights = data.get("chance_weights")
            if weights is not None:
                weights = {int(card): weight for card, weight in weights.items()}
            if joint is not None:
                from .joint_chance import next_card_joint_report
                report = next_card_joint_report(data["board"], data["dead"], template, rows,
                                                deals, hand_card_count=data.get("joint_hand_card_count"),
                                                native_keys=native_keys)
            else:
                report = next_card_report(data["board"], data["dead"], template, rows, weights)
        elif data["mode"] == "ordered_runout":
            turns = data.get("turn_weights")
            rivers = data.get("river_weights")
            if turns is not None:
                turns = {int(card): weight for card, weight in turns.items()}
            if rivers is not None:
                rivers = {int(turn): {int(card): weight for card, weight in weights.items()}
                          for turn, weights in rivers.items()}
            if joint is not None:
                from .joint_chance import ordered_runout_joint_report
                report = ordered_runout_joint_report(data["board"], data["dead"], template, rows,
                                                     deals, hand_card_count=data.get("joint_hand_card_count"),
                                                     native_keys=native_keys)
            else:
                report = ordered_runout_report(data["board"], data["dead"], template, rows, turns, rivers)
        elif data["mode"] == "flop_jobs":
            campaign = None
            if "campaign" in data:
                from .campaign import campaign_targets
                if "targets" in data:
                    raise ValueError("choose campaign or explicit targets")
                spec = data["campaign"]
                path = Path(args.manifest).resolve().parent / spec["path"]
                targets, campaign = campaign_targets(path, spec["board_bindings"])
            else:
                targets = {key: (entry["board"], entry["weight"])
                           for key, entry in data["targets"].items()}
            report = flop_jobs_report(targets, template, rows)
            if campaign:
                report["campaign"] = campaign
        else:
            raise ValueError("unsupported report mode")
        if args.texture_library:
            from .textures import NativeTextureIds, with_textures
            report = with_textures(report, NativeTextureIds(args.texture_library))
        if bindings:
            report["native_policy_bindings"] = sorted(bindings, key=lambda b: b["id"])
        if joint is not None and path_modes == {True}:
            report["reach_evidence"] = "product_of_declared_conditional_action_probabilities/v1"
        print(report_json(report))
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as error:
        print(f"report failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
