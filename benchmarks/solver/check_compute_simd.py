#!/usr/bin/env python3
"""Deterministic checks for issue #628 selectable solver SIMD kernels.

Runs lane A on the published PLO4 multi-size fixture with the scalar oracle
and with the automatic kernel, independently certifies both frozen profiles
with `pe-plo4-certify`, checks their metrics agree within tolerance, checks
that an unsupported forced ISA is refused before solving, and checks the
`mpf_run_with_metrics` runtime metadata when supplied.
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import tempfile
from pathlib import Path

RANGES = [
    "AsAhKdQd:2,AsKhQcJc:0.5,QcQdJcJd:0,KcKd7h6h:1.5",
    "AhAcQdJd:1,KhQhJhTh:2,AcAd7c6c:1,9s9h8s7s:1",
]


def run(command: list[str], cwd: Path, expect_ok: bool = True):
    result = subprocess.run(
        command, cwd=cwd, text=True, capture_output=True, check=False
    )
    if expect_ok and result.returncode != 0:
        raise AssertionError(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"{result.stderr}"
        )
    return result


def solve_args(manifest: Path, profile: Path, kernel: str) -> list[str]:
    return [
        "--pot", "20", "--stack", "80", "--invested", "0", "--big-blind", "2",
        "--bet-fractions", "0.5,1", "--min-raise", "2", "--combos", "8",
        "--iterations", "64", "--exploitability-interval", "64",
        "--range0", RANGES[0], "--range1", RANGES[1],
        "--tree-manifest", str(manifest),
        "--frozen-strategy", str(profile),
        "--simd-kernel", kernel,
    ]


def certify(certify_bin: Path, manifest: Path, profile: Path, cwd: Path):
    result = run(
        [
            str(certify_bin),
            "--tree-manifest", str(manifest),
            "--frozen-strategy", str(profile),
            "--range0", RANGES[0],
            "--range1", RANGES[1],
            "--max-iterations", "64",
        ],
        cwd,
    )
    return json.loads(result.stdout)


def assert_close(actual: float, expected: float, label: str) -> None:
    tolerance = 1e-6 + 1e-6 * max(abs(actual), abs(expected))
    if abs(actual - expected) > tolerance:
        raise AssertionError(f"{label}: {actual!r} != {expected!r}")


def unavailable_kernel() -> str:
    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        return "avx512"
    return "neon"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lane-a", required=True, type=Path)
    parser.add_argument("--certify", required=True, type=Path)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--mpf", type=Path)
    args = parser.parse_args()
    repo = args.repo.resolve()
    lane_bin = args.lane_a.resolve()
    certify_bin = args.certify.resolve()

    with tempfile.TemporaryDirectory(prefix="pe628-") as raw_tmp:
        tmp = Path(raw_tmp)
        reports = {}
        profiles = {}
        manifests = {}
        for kernel in ("scalar", "auto"):
            manifest = tmp / f"{kernel}-manifest.json"
            profile = tmp / f"{kernel}-profile.json"
            result = run(
                [str(lane_bin), *solve_args(manifest, profile, kernel)],
                repo,
            )
            report = json.loads(result.stdout)
            reports[kernel] = report
            profiles[kernel] = profile
            manifests[kernel] = manifest
            if report.get("solver_precision") != "f32-strategy+f64-updates":
                raise AssertionError(
                    f"missing precision record for {kernel}: {report}"
                )
            if report.get("cpu_threads") != 1:
                raise AssertionError(f"unexpected thread record for {kernel}")
            recorded = report.get("solver_kernel")
            if kernel == "scalar" and recorded != "scalar":
                raise AssertionError(
                    f"scalar run recorded kernel {recorded!r}"
                )
            if recorded not in ("scalar", "neon", "avx2", "avx512"):
                raise AssertionError(
                    f"unknown recorded solver kernel: {recorded!r}"
                )

        scalar_report = reports["scalar"]
        auto_report = reports["auto"]
        if scalar_report["solver_kernel"] != "scalar":
            raise AssertionError("scalar run did not record scalar kernel")
        tree_scalar = json.loads(manifests["scalar"].read_text("utf-8"))
        tree_auto = json.loads(manifests["auto"].read_text("utf-8"))
        if tree_scalar["tree_hash"] != tree_auto["tree_hash"]:
            raise AssertionError("tree hash changed with SIMD kernel")
        if tree_scalar["ranges"] != tree_auto["ranges"]:
            raise AssertionError("range hashes changed with SIMD kernel")
        for key in ("nash_conv", "exploitability_chips"):
            assert_close(auto_report["metrics"][key],
                         scalar_report["metrics"][key],
                         f"lane A {key}")

        certificates = {}
        for kernel in ("scalar", "auto"):
            certificate = certify(certify_bin, manifests[kernel],
                                  profiles[kernel], repo)
            certificates[kernel] = certificate
            if (certificate.get("verdict") != "certified" or
                    certificate.get("tree_hash") != tree_scalar["tree_hash"]):
                raise AssertionError(
                    f"{kernel} profile was not independently certified"
                )
            assert_close(certificate["nashconv"]["chips"],
                         reports[kernel]["metrics"]["nash_conv"],
                         f"{kernel} certificate nash_conv")
            assert_close(certificate["exploitability"]["chips"],
                         reports[kernel]["metrics"]["exploitability_chips"],
                         f"{kernel} certificate exploitability")
        for key in ("nashconv", "exploitability"):
            assert_close(certificates["auto"][key]["chips"],
                         certificates["scalar"][key]["chips"],
                         f"certificate {key}")

        bad_kernel = unavailable_kernel()
        rejected = run(
            [str(lane_bin), "--simd-kernel", bad_kernel,
             "--board", "Ks9d4c2hTs", "--combos", "2", "--iterations", "1"],
            repo,
            expect_ok=False,
        )
        if rejected.returncode == 0 or "unavailable" not in rejected.stderr:
            raise AssertionError(
                f"unavailable kernel {bad_kernel} was not refused: "
                f"{rejected.stderr}"
            )
        invalid = run(
            [str(lane_bin), "--simd-kernel", "bogus",
             "--board", "Ks9d4c2hTs", "--combos", "2", "--iterations", "1"],
            repo,
            expect_ok=False,
        )
        if invalid.returncode == 0:
            raise AssertionError("invalid SIMD kernel name was accepted")

        if args.mpf is not None and args.mpf.exists():
            tree = repo / "examples/heads_up_river/tree.json"
            for backend in ("cpu_ref", "cpu_par"):
                result = run(
                    [
                        str(args.mpf.resolve()),
                        "--tree", str(tree),
                        "--lane-b",
                        "--iterations", "1",
                        "--backend", backend,
                        "--threads", "1",
                        "--simd-kernel", "scalar",
                    ],
                    repo,
                    expect_ok=False,
                )
                if result.returncode == 0:
                    if ("simd_kernel=scalar" not in result.stdout or
                            "threads=1" not in result.stdout or
                            "simd_precision=f32-strategy+f64-updates"
                            not in result.stdout):
                        raise AssertionError(
                            f"mpf runtime metadata missing for {backend}: "
                            f"{result.stdout}"
                        )

    print(
        "compute_simd check: ok "
        f"selected={auto_report['solver_kernel']} "
        f"precision={auto_report['solver_precision']} threads=1"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
