"""Export and independently verify frozen PLO4/5/6 turn policies."""
import argparse
import gzip
import json
import math
from pathlib import Path

from . import independent_turn_br as oracle
from . import independent_plo_rank as ranks
from . import matched_turn_quality as matched


def encode_policy(policy):
    return [{"player": p, "public": list(public), "history": history, "hand": hand,
             "probability": probability}
            for (p, public, history, hand), probability in sorted(policy.items())]


def decode_policy(records):
    policy = {}
    for row in records:
        key = (row["player"], tuple(row["public"]), row["history"], row["hand"])
        if key in policy:
            raise ValueError("duplicate policy information set")
        policy[key] = row["probability"]
    return policy


def verified_deals(spec):
    """Cross-check legal deals, chance weights and showdown outcomes."""
    original = matched.multi.make_deals(spec["hands"])
    independent = ranks.deals(spec)
    if len(original) != len(independent):
        raise ValueError("independent legal deal count differs")
    for a, b in zip(original, independent):
        if a[:5] != b[:5] or not math.isclose(a[5], b[5], rel_tol=1e-12, abs_tol=1e-15):
            raise ValueError("independent showdown or chance weight differs")
    return original


def run(sizes=(4, 5, 6), checkpoints=(10, 100, 500)):
    if not sizes or len(set(sizes)) != len(sizes) or not set(sizes) <= {4, 5, 6}:
        raise ValueError("invalid PLO sizes")
    runs = []
    for size in sizes:
        spec = matched.specification(size)
        deals = verified_deals(spec)
        for mode in matched.game.MODES:
            policies = {}
            def observe(iteration, policy):
                policies[iteration] = encode_policy(policy)
            records = matched.game.train(deals, mode, checkpoints, policy_observer=observe)
            frozen = []
            for record in records:
                policy = policies[record["iteration"]]
                result = oracle.verify(deals, decode_policy(policy), mode, record)
                frozen.append({"checkpoint": record, "policy": policy,
                               "policy_sha256": matched.digest(policy), "independent": result})
            runs.append({"size": size, "mode": mode, "specification": spec,
                         "fixture_sha256": matched.digest(spec), "legal_deals": len(deals),
                         "checkpoints": frozen})
    return {"schema": "pe-frozen-turn-audit/v1", "sizes": list(sizes),
            "checkpoints": list(checkpoints), "runs": runs}


def audit(report):
    if report.get("schema") != "pe-frozen-turn-audit/v1":
        raise ValueError("unsupported frozen audit")
    sizes, checkpoints = report["sizes"], report["checkpoints"]
    if (not sizes or len(set(sizes)) != len(sizes) or not set(sizes) <= {4, 5, 6}
            or not checkpoints or any(type(c) is not int or c < 1 for c in checkpoints)
            or checkpoints != sorted(set(checkpoints))):
        raise ValueError("invalid campaign configuration")
    runs = report["runs"]
    keys = [(r["size"], r["mode"]) for r in runs]
    if len(set(keys)) != len(keys) or set(keys) != {(s, m) for s in sizes for m in matched.game.MODES}:
        raise ValueError("incomplete campaign")
    deals_by_size = {}
    for run in runs:
        size = run["size"]
        spec = matched.specification(size)
        if matched.digest(spec) != run["fixture_sha256"] or matched.digest(run["specification"]) != matched.digest(spec):
            raise ValueError("fixture or evaluator source changed")
        if size not in deals_by_size:
            deals_by_size[size] = verified_deals(spec)
        deals = deals_by_size[size]
        if run["legal_deals"] != len(deals) or [c["checkpoint"]["iteration"] for c in run["checkpoints"]] != checkpoints:
            raise ValueError("incomplete deal or checkpoint coverage")
        for row in run["checkpoints"]:
            if matched.digest(row["policy"]) != row["policy_sha256"]:
                raise ValueError("frozen policy digest differs")
            result = oracle.verify(deals, decode_policy(row["policy"]), run["mode"], row["checkpoint"])
            recorded = row["independent"]
            values = [result["value_bb"], *result["deviation_gains_bb"], result["nashconv_bb"]]
            expected = [recorded["value_bb"], *recorded["deviation_gains_bb"], recorded["nashconv_bb"]]
            if len(expected) != 4 or any(not math.isclose(a, b, rel_tol=0, abs_tol=1e-8)
                                         for a, b in zip(values, expected)):
                raise ValueError("independent result differs")
            if "abstract_nashconv_bb" in recorded or "abstract_deviation_gains_bb" in recorded:
                gains = recorded.get("abstract_deviation_gains_bb", [])
                if (len(gains) != 2 or not math.isclose(result["abstract_nashconv_bb"],
                        recorded.get("abstract_nashconv_bb", math.nan), rel_tol=0, abs_tol=1e-8)
                        or any(not math.isclose(a, b, rel_tol=0, abs_tol=1e-8)
                               for a, b in zip(result["abstract_deviation_gains_bb"], gains))):
                    raise ValueError("independent abstract result differs")
    return {"runs": len(runs), "verified_checkpoints": len(runs) * len(checkpoints)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--sizes", type=int, nargs="+", default=(4, 5, 6))
    parser.add_argument("--checkpoints", type=int, nargs="+", default=(10, 100, 500))
    args = parser.parse_args()
    if args.audit:
        opener = gzip.open if args.output.suffix == ".gz" else open
        with opener(args.output, "rt", encoding="utf-8") as source:
            print(json.dumps(audit(json.load(source)), indent=2))
    else:
        if args.output.exists():
            parser.error("output must be a new path")
        report = run(args.sizes, args.checkpoints)
        opener = gzip.open if args.output.suffix == ".gz" else open
        with opener(args.output, "xt", encoding="utf-8") as output:
            json.dump(report, output, allow_nan=False, separators=(",", ":"))
            output.write("\n")


if __name__ == "__main__":
    main()
