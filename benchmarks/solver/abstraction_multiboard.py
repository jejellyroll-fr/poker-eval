"""Compare native abstraction projections on separately certified river boards."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import statistics
import subprocess

ROOT = Path(__file__).resolve().parents[2]
BOARDS = ("monotone", "mixed", "paired")
SEEDS = (0x3492026, 0x3492027, 0x3492028)
BUCKETS = (2, 4, 8, 16)
POLICY_METADATA = {"none_identity": (1, False), "lossless_suit": (3, False),
                   "strength_ehs_ehs2": (2, True), "strength_texture_medium": (0, True)}
# The v4 native fixture sets spec.pot to 100 chips.
REFERENCE_POT_CHIPS = 100.0
STRENGTH_FIELDS = ("hole_cards", "max_samples", "opp_samples", "max_iterations")


def strength_signature(rows):
    """Return the common training settings for the swept strength policies."""
    signatures = set()
    for row in rows:
        if row["policy"] not in POLICY_METADATA:
            raise ValueError("unsupported policy")
        options = row["strength_options"]
        if set(options) != {"buckets", *STRENGTH_FIELDS}:
            raise ValueError("unsupported strength options")
        if any(type(value) is not int or value < 0 for value in options.values()):
            raise ValueError("invalid strength options")
        signature = tuple(options[field] for field in STRENGTH_FIELDS)
        if row["policy"].startswith("strength_"):
            if not all(signature) or options["hole_cards"] != 4:
                raise ValueError("invalid PLO4 strength settings")
            signatures.add(signature)
        elif any(options.values()) or type(row["seed"]) is not int or row["seed"] != 0:
            raise ValueError("unexpected strength settings for reference policy")
    if len(signatures) != 1:
        raise ValueError("inconsistent strength training settings")
    return next(iter(signatures))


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
    strength_signature(rows)
    mass = rows[0]["joint_mass"]
    for row in rows:
        if (type(row["policy_id"]) is not int or type(row["lossy"]) is not bool or
                row["policy"] not in POLICY_METADATA or
                (row["policy_id"], row["lossy"]) != POLICY_METADATA[row["policy"]]):
            raise ValueError("inconsistent policy metadata")
        if (type(row["texture_filter"]) is not int or
                row["texture_filter"] != (2 if row["policy"] == "strength_texture_medium" else 0)):
            raise ValueError("inconsistent texture filter")
        fingerprint = row["fingerprint_fnv1a64"]
        if (not isinstance(fingerprint, str) or len(fingerprint) != 16 or
                any(c not in "0123456789abcdef" for c in fingerprint)):
            raise ValueError("invalid model fingerprint")
        for field in ("joint_mass", "projection_max_error", "original_exploitability_chips_per_hand",
                      "original_exploitability_pct_pot", "abstract_exploitability_chips_per_hand"):
            value = row[field]
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError(f"invalid measurement: {field}")
        for field in ("model_resident_bytes", "policy_table_bytes", "total_abstraction_bytes"):
            if type(row[field]) is not int or row[field] < 0:
                raise ValueError(f"invalid byte count: {field}")
        if row["projection_max_error"] > 1:
            raise ValueError("invalid projection error")
        if (type(row["projection_lossless"]) is not bool or
                row["projection_lossless"] != (row["projection_max_error"] <= 1e-12)):
            raise ValueError("projection losslessness differs from measured error")
        expected_pct = row["original_exploitability_chips_per_hand"] / REFERENCE_POT_CHIPS * 100
        if not math.isclose(row["original_exploitability_pct_pot"], expected_pct,
                            rel_tol=1e-12, abs_tol=1e-12):
            raise ValueError("inconsistent exploitability units")
        if type(row["bucket_count"]) is not int or row["bucket_count"] != len(row["bucket_distribution"]):
            raise ValueError("inconsistent bucket count")
        if any(type(count) is not int or count < 0 for count in row["bucket_distribution"]):
            raise ValueError("invalid bucket distribution")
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
    if len({strength_signature(b["rows"]) for b in boards}) != 1:
        raise ValueError("strength training settings differ across boards")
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
