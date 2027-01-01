#!/usr/bin/env python3
"""CPU-only CLI contract check for issue #627 cross-backend matrix.

Runs the real lane A and independent certifier on the tiny deterministic
fixture, checks that an unsupported GPU backend is recorded with a reason,
and verifies that only the valid measured reference is ranked.  Timings are
recorded but never asserted; noisy benchmark publications stay outside
blocking CI.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def run(command: list[str], cwd: Path):
    result = subprocess.run(
        command, cwd=cwd, text=True, capture_output=True, check=False
    )
    if result.returncode != 0:
        raise AssertionError(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"{result.stdout}\n{result.stderr}"
        )
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lane-a", required=True, type=Path)
    parser.add_argument("--certify", required=True, type=Path)
    parser.add_argument("--repo", required=True, type=Path)
    args = parser.parse_args()
    repo = args.repo.resolve()
    script = repo / "benchmarks/solver/plo4_time_to_target.py"
    with tempfile.TemporaryDirectory(prefix="pe627-check-") as raw_tmp:
        output = Path(raw_tmp) / "matrix.json"
        run([
            sys.executable, str(script), "--matrix",
            "--solver", str(args.lane_a.resolve()),
            "--certify", str(args.certify.resolve()),
            "--repo", str(repo),
            "--spot", "k9_certified",
            "--methods", "cfr_plus",
            "--backends", "cpu_ref,metal",
            "--simd-kernels", "scalar",
            "--precision", "f64",
            "--widths", "8",
            "--targets", "3000",
            "--iterations", "128",
            "--interval", "16",
            "--seeds", "11",
            "--warmups", "0",
            "--repeats", "1",
            "--output", str(output),
        ], repo)
        document = json.loads(output.read_text(encoding="utf-8"))
    if document.get("schema") != "pe-plo4-cross-backend-matrix/v1":
        raise AssertionError("wrong matrix schema")
    if document.get("issue") != 627:
        raise AssertionError("wrong issue number")
    cells = document.get("cells", [])
    if len(cells) != 2:
        raise AssertionError(f"expected reference and metal cells, got {len(cells)}")
    reference = next(
        cell for cell in cells if cell.get("backend") == "cpu_ref"
    )
    metal = next(cell for cell in cells if cell.get("backend") == "metal")
    if not reference.get("valid") or not reference.get("target_reached"):
        raise AssertionError(
            f"reference not valid/reached: {reference.get('invalid_reasons')}"
        )
    if reference.get("metrics", {}).get("certificate_all_certified") is not True:
        raise AssertionError("reference was not independently certified")
    if metal.get("status") != "unsupported" or metal.get("reason") == "":
        raise AssertionError("metal cell was not recorded unsupported with a reason")
    if metal.get("valid"):
        raise AssertionError("unsupported metal cell must not be valid")
    rankings = document["ranking"]["groups"]
    if len(rankings) != 1 or rankings[0]["winner"] is None:
        raise AssertionError("missing reference ranking winner")
    ranked_ids = [row["cell_id"] for row in rankings[0]["ranking"]]
    if ranked_ids != [reference["cell_id"]]:
        raise AssertionError(f"unexpected ranked cells: {ranked_ids}")
    if reference["commands"]["range_generator"]["kind"] != (
        "deterministic-plo4-river-ranges/v1"
    ):
        raise AssertionError("missing deterministic range generator metadata")
    if "@<range0.txt>" not in reference["commands"]["solve"]:
        raise AssertionError("solve command did not retain a reproducible range placeholder")
    if document["tolerances"]["absolute"] != 1.0e-6:
        raise AssertionError("predeclared #355 tolerance changed")
    print("plo4 cross-backend matrix CPU-only contract passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
