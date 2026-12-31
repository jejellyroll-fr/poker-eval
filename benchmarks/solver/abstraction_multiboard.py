"""Compare native abstraction projections on separately certified river boards."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import statistics
import subprocess

ROOT = Path(__file__).resolve().parents[2]
BOARDS = ("monotone", "mixed", "paired")
SEEDS = (0x3492026, 0x3492027, 0x3492028)
BUCKETS = (2, 4, 8, 16)


def validate_board(header, rows):
    if header["schema"] != "pe-abstraction-policy-tradeoff/v4" or header["board_id"] not in BOARDS:
        raise ValueError("invalid board header")
    if len(rows) != 26 or [r["policy"] for r in rows[:2]] != ["none_identity", "lossless_suit"]:
        raise ValueError("missing reference policies")
    expected = {(policy, buckets, seed)
                for policy in ("strength_ehs_ehs2", "strength_texture_medium")
                for buckets in BUCKETS for seed in SEEDS}
    actual = {(r["policy"], r["strength_options"]["buckets"], r["seed"]) for r in rows[2:]}
    if actual != expected:
        raise ValueError("incomplete strength sweep")
    mass = rows[0]["joint_mass"]
    for row in rows:
        if (row["board_mask"] != header["board_mask"] or row["joint_mass"] != mass or mass <= 0 or
                sum(row["bucket_distribution"]) != 64 or
                row["total_abstraction_bytes"] != row["model_resident_bytes"] + row["policy_table_bytes"]):
            raise ValueError("inconsistent game or memory accounting")
    return mass


def summarize(rows):
    groups = {}
    for row in rows:
        key = (row["policy"], row["strength_options"]["buckets"])
        groups.setdefault(key, []).append(row)
    return [{"policy": policy, "requested_buckets": buckets, "runs": len(group),
             "original_exploitability_pct_pot_min_median_max": [
                 min(values), statistics.median(values), max(values)],
             "abstraction_bytes_min_median_max": [
                 min(memory), statistics.median(memory), max(memory)]}
            for (policy, buckets), group in groups.items()
            for values in [[r["original_exploitability_pct_pot"] for r in group]]
            for memory in [[r["total_abstraction_bytes"] for r in group]]]


def campaign(binary):
    boards = []
    for board in BOARDS:
        result = subprocess.run([str(binary), "--sweep", "--board", board], check=True,
                                capture_output=True, text=True, timeout=600)
        header, *rows = [json.loads(line) for line in result.stdout.splitlines()]
        if header["board_id"] != board:
            raise ValueError("unexpected board")
        validate_board(header, rows)
        boards.append({"header": header, "rows": rows, "summary": summarize(rows)})
    if len({b["header"]["board_mask"] for b in boards}) != len(boards):
        raise ValueError("board fixtures must differ")
    if len({b["rows"][0]["joint_mass"] for b in boards}) != 1:
        raise ValueError("private range compatibility differs across boards")
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    return {"schema": "pe-abstraction-multiboard/v1", "platform": platform.platform(),
            "binary_sha256": digest(binary),
            "source_sha256": digest(ROOT / "tools/pe_abstraction_policy_tradeoff.c"),
            "scope": "Separate exact-board projections of synthetic policies. "
                     "Each board uses the same weighted private ranges. Cross-board "
                     "texture merging and trained strategy quality are unmeasured.",
            "boards": boards}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = campaign(args.binary.resolve(strict=True))
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
