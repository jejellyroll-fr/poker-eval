"""Archive and independently audit bounded paper-parameter comparisons."""
import argparse
import gzip
import hashlib
import json
import math
import sys
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def pack(directory):
    summary = json.loads((directory / "summary.json").read_text())
    games = list(dict.fromkeys(r["game"] for r in summary["runs"]))
    policies = []
    for row in summary["runs"]:
        index = games.index(row["game"])
        folder = directory / f'game-{index}-{row["variant"]}-{row["baseline"]}-{row["seed"]}'
        report = json.loads((folder / "report.json").read_text())
        policies.append({"game": row["game"], "variant": row["variant"], "baseline": row["baseline"],
                         "seed": row["seed"], "config": report["config"],
                         "policy_text": (folder / "policy.json").read_bytes().decode("utf-8")})
    return {"schema": "neural-cfr-comparison-archive/v1", "summary": summary, "policies": policies}


def validate(archive, independent=False, tolerance=2e-6):
    if archive["schema"] != "neural-cfr-comparison-archive/v1" or not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("invalid archive or tolerance")
    summary = archive["summary"]
    keys = ("game", "variant", "baseline", "seed")
    rows = {tuple(r[k] for k in keys): r for r in summary["runs"]}
    games = list(dict.fromkeys(r["game"] for r in summary["runs"]))
    expected = set(product(games, summary["variants"], ("learned", "zero"), summary["seeds"]))
    if not expected or len(rows) != len(summary["runs"]) or set(rows) != expected:
        raise ValueError("summary coverage differs")
    evaluators, seen, max_error = {}, set(), 0.0
    for policy in archive["policies"]:
        key = tuple(policy[k] for k in keys)
        if key not in rows or key in seen:
            raise ValueError("unexpected or duplicate policy")
        seen.add(key)
        row, cfg = rows[key], policy["config"]
        if (cfg["variant"], cfg["baseline"], cfg["seed"]) != key[1:]:
            raise ValueError("policy configuration identity differs")
        if cfg["alpha"] != summary["alpha_by_variant"][key[1]]:
            raise ValueError("policy alpha differs from comparison")
        for field in ("iterations", "traversals", "epsilon", "hidden_layers", "hidden_size",
                      "train_steps", "value_steps", "average_steps", "batch_size", "capacity",
                      "regret_fallback"):
            if cfg[field] != summary[field]:
                raise ValueError(f"policy {field} differs from comparison")
        if cfg["reset_instant"] != (summary["reset_instant"] and key[1] == "predictive"):
            raise ValueError("policy reset setting differs from comparison")
        raw = policy["policy_text"].encode()
        if hashlib.sha256(raw).hexdigest() != row["policy_sha256"]:
            raise ValueError("policy hash differs")
        if independent:
            from research.common.fixture import load_game
            from research.discounted_deep_cfr.audit_exports import ProfileEvaluator
            if key[0] not in evaluators:
                game, _ = load_game(key[0])
                evaluators[key[0]] = ProfileEvaluator(game)
            quality = evaluators[key[0]].evaluate(json.loads(raw))
            error = abs(quality - row["exploitability"])
            if not math.isfinite(error) or error > tolerance:
                raise ValueError("independent exploitability differs")
            max_error = max(max_error, error)
    if seen != expected:
        raise ValueError("policy coverage differs")
    return {"policies": len(seen), "independent": independent,
            "max_absolute_exploitability_error": max_error if independent else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--pack", type=Path, help="comparison output directory")
    group.add_argument("--audit", type=Path, help="compressed archive")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.pack:
        if not args.output:
            parser.error("--pack requires --output")
        archive = pack(args.pack)
        validate(archive)
        with args.output.open("xb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as compressed:
            compressed.write(json.dumps(archive, sort_keys=True, allow_nan=False).encode())
    else:
        with gzip.open(args.audit, "rt") as source:
            archive = json.load(source)
        print(json.dumps(validate(archive, independent=True), sort_keys=True))


if __name__ == "__main__":
    main()
