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
            spec["total_weight"], spec.get("policy", "source"))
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
        if data["mode"] == "next_card":
            weights = data.get("chance_weights")
            if weights is not None:
                weights = {int(card): weight for card, weight in weights.items()}
            report = next_card_report(data["board"], data["dead"], template, rows, weights)
        elif data["mode"] == "ordered_runout":
            turns = data.get("turn_weights")
            rivers = data.get("river_weights")
            if turns is not None:
                turns = {int(card): weight for card, weight in turns.items()}
            if rivers is not None:
                rivers = {int(turn): {int(card): weight for card, weight in weights.items()}
                          for turn, weights in rivers.items()}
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
        print(report_json(report))
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as error:
        print(f"report failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
