"""Run and validate the native cross-board texture projection experiment."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def validate(report):
    boards = report.get("boards", [])
    if (report.get("schema") != "pe-cross-board-texture/v1" or len(boards) != 4
            or report.get("exact_board_groups") != len(boards)
            or report.get("combos_per_seat") != 32):
        raise ValueError("unexpected texture experiment")
    masks = [b["board_mask"] for b in boards]
    if (len(set(masks)) != len(masks) or any(not isinstance(m, str) or len(m) != 16
            or any(c not in "0123456789abcdef" for c in m) for m in masks)):
        raise ValueError("invalid boards")
    ids = [b["texture_id"] for b in boards]
    if (any(type(i) is not int or i < 0 for i in ids) or
            not 1 < len(set(ids)) < len(boards) or report.get("texture_groups") != len(set(ids))):
        raise ValueError("expected both merged and separate texture groups")
    if (report.get("exact_probability_rows") != len(boards) * 4 * 32 or
            report.get("texture_probability_rows") != len(set(ids)) * 4 * 32):
        raise ValueError("inconsistent probability table sizes")
    for b in boards:
        for field in ("projection_max_error", "reference_exploitability", "projected_exploitability", "joint_mass"):
            v = b[field]
            if type(v) not in (int, float) or not math.isfinite(v) or v < 0:
                raise ValueError(f"invalid {field}")
        if b["joint_mass"] <= 0 or b["projection_max_error"] > 1:
            raise ValueError("invalid mass or projection error")
        if ids.count(b["texture_id"]) == 1 and (b["projection_max_error"] != 0 or not math.isclose(
                b["reference_exploitability"], b["projected_exploitability"], abs_tol=1e-10)):
            raise ValueError("unmerged board changed")
    if len({b["joint_mass"] for b in boards}) != 1:
        raise ValueError("range compatibility differs across boards")


def run(binary):
    result = subprocess.run([str(binary), "--cross-board-texture"], check=True,
                            capture_output=True, text=True, timeout=120)
    report = json.loads(result.stdout)
    validate(report)
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    return {"experiment": report, "binary_sha256": digest(binary),
            "source_sha256": digest(ROOT / "tools/pe_abstraction_policy_tradeoff.c"),
            "runner_sha256": digest(Path(__file__)), "platform": platform.platform(),
            "scope": "Equal board priors, exact private identities, native medium texture IDs. "
                     "Synthetic board-dependent policy; exact PLO4 river BR per board. "
                     "Exploitability is in chips per hand."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.binary.resolve(strict=True))
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main()
