"""Archive and independently audit bounded paper-parameter comparisons."""
import argparse
from contextlib import ExitStack
import gzip
import hashlib
import json
import math
import os
import stat
import sys
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

GAMES = ("kuhn_poker", "leduc_poker", "liars_dice(numdice=1,dice_sides=3,players=2)")
VARIANTS = ("discounted", "predictive")
BASELINES = ("learned", "zero")


def read_inside(directory, *parts):
    """Read a regular run file without following links inside the supplied directory."""
    if not parts or any(not part or part in (".", "..") or Path(part).name != part for part in parts):
        raise ValueError("invalid archive path")
    root = directory.resolve(strict=True)
    if os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW"):
        with ExitStack() as stack:
            parent = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            stack.callback(os.close, parent)
            for part in parts[:-1]:
                parent = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                stack.callback(os.close, parent)
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(fd, "rb") as source:
                if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                    raise ValueError("archive input must be a regular file")
                return source.read()
    path = root.joinpath(*parts)
    if any(p.is_symlink() for p in (path, *path.parents) if p != root and root in p.parents):
        raise ValueError("symbolic links are not allowed in run archives")
    if not path.resolve(strict=True).is_relative_to(root) or not path.is_file():
        raise ValueError("archive path escapes run directory")
    return path.read_bytes()


def expected_keys(summary):
    variants, seeds = summary["variants"], summary["seeds"]
    if (not variants or len(set(variants)) != len(variants) or not set(variants) <= set(VARIANTS)
            or not seeds or any(type(seed) is not int or seed < 0 for seed in seeds)
            or len(set(seeds)) != len(seeds)):
        raise ValueError("invalid comparison identity")
    return set(product(GAMES, variants, BASELINES, seeds))


def pack(directory):
    summary = json.loads(read_inside(directory, "summary.json"))
    expected = expected_keys(summary)
    keys = [(r["game"], r["variant"], r["baseline"], r["seed"]) for r in summary["runs"]]
    if len(keys) != len(expected) or set(keys) != expected:
        raise ValueError("summary coverage differs")
    policies = []
    for row in summary["runs"]:
        index = GAMES.index(row["game"])
        folder = f'game-{index}-{row["variant"]}-{row["baseline"]}-{row["seed"]}'
        report = json.loads(read_inside(directory, folder, "report.json"))
        policies.append({"game": row["game"], "variant": row["variant"], "baseline": row["baseline"],
                         "seed": row["seed"], "config": report["config"],
                         "policy_text": read_inside(directory, folder, "policy.json").decode("utf-8")})
    return {"schema": "neural-cfr-comparison-archive/v1", "summary": summary, "policies": policies}


def validate(archive, independent=False, tolerance=2e-6):
    if archive["schema"] != "neural-cfr-comparison-archive/v1" or not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("invalid archive or tolerance")
    summary = archive["summary"]
    keys = ("game", "variant", "baseline", "seed")
    rows = {tuple(r[k] for k in keys): r for r in summary["runs"]}
    expected = expected_keys(summary)
    if not expected or len(rows) != len(summary["runs"]) or set(rows) != expected:
        raise ValueError("summary coverage differs")
    evaluators, seen, max_error = {}, set(), 0.0
    for policy in archive["policies"]:
        key = tuple(policy[k] for k in keys)
        if key not in rows or key in seen:
            raise ValueError("unexpected or duplicate policy")
        seen.add(key)
        row, cfg = rows[key], policy["config"]
        if (cfg["game"], cfg["variant"], cfg["baseline"], cfg["seed"]) != key or cfg["fixture"] is not None:
            raise ValueError("policy configuration identity differs")
        quality, scale, normalized = (row[k] for k in ("exploitability", "utility_scale", "normalized_exploitability"))
        if (any(type(v) not in (int, float) or not math.isfinite(v) for v in (quality, scale, normalized))
                or quality < 0 or scale <= 0 or not math.isclose(quality / scale, normalized, rel_tol=1e-12, abs_tol=1e-12)):
            raise ValueError("invalid normalized exploitability")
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
