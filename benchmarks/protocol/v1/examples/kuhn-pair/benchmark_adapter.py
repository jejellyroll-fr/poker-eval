#!/usr/bin/env python3
"""Adapt the LP and EGT research commands to the neutral run contract."""

from __future__ import annotations

import argparse
import json
import runpy
from pathlib import Path
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--algorithm", choices=("sequence-lp", "egt"), required=True)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=500)
    parser.add_argument("--solver-output", type=Path, required=True)
    parser.add_argument("--strategy-artifact", type=Path, required=True)
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[5]
    script = repo_root / "research" / "sequence_form" / (
        "solve.py" if args.algorithm == "sequence-lp" else "egt.py"
    )
    sys.path.insert(0, str(script.parent))
    raw_path = args.solver_output.with_suffix(".raw.json")
    command_args = [str(script), "--fixture", str(args.fixture), "--output", str(raw_path)]
    if args.algorithm == "egt":
        command_args.extend(("--iterations", str(args.iterations)))
    module = runpy.run_path(str(script))
    original_argv = sys.argv
    try:
        sys.argv = command_args
        module["main"]()
    finally:
        sys.argv = original_argv

    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    policy = raw.get("policy")
    if not isinstance(policy, list) or not policy:
        raise ValueError("reference algorithm did not emit a behavioral policy")
    artifact = json.dumps(policy, sort_keys=True, separators=(",", ":"),
                          allow_nan=False).encode("utf-8")
    args.strategy_artifact.parent.mkdir(parents=True, exist_ok=True)
    args.strategy_artifact.write_bytes(artifact)
    result = {
        "algorithm": raw.get("algorithm"),
        "quality": {
            "metric": "exploitability",
            "direction": "lower_is_better",
            "estimate": float(raw["br_exploitability"]),
            "method": "OpenSpiel v1.2 exact best response",
            "target": 0.05,
        },
        "solve_seconds": float(raw["elapsed_seconds"]),
    }
    args.solver_output.parent.mkdir(parents=True, exist_ok=True)
    args.solver_output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                                  encoding="utf-8")
    print(json.dumps({"algorithm": result["algorithm"], **result["quality"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
