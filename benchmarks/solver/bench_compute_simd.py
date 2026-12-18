#!/usr/bin/env python3
"""Same-host scalar-vs-SIMD benchmark for issue #628.

Measures two things separately:

* single-thread dense compute throughput with `bench_pe_compute` on one
  thread (CPU_REF), comparing the scalar oracle with the automatic kernel;
* time to a certified PLO4 frozen-profile target with lane A, independently
  certified by `pe-plo4-certify` for each kernel.

Parallel scaling is recorded in its own section with CPU_PAR; if OpenMP is
not available on the host that section says so instead of mixing it into the
single-thread comparison.  The script is intentionally not a blocking CTest:
timings are noisy and belong in a published report.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import platform
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

def benchmark_ranges() -> list[str]:
    """Deterministic 32-combo ranges that keep the timed solve measurable."""
    board = {"Ks", "9d", "4c", "2h", "Ts"}
    deck = [r + s for r in "AKQJT98765432" for s in "shdc"
            if r + s not in board]
    ranges = []
    for player in range(2):
        items = []
        for index in range(32):
            base = (player * 32 * 4 + index * 4) % len(deck)
            cards = [deck[(base + j) % len(deck)] for j in range(4)]
            items.append(f"{''.join(cards)}:{(index % 3) + 1}")
        ranges.append(",".join(items))
    return ranges


RANGES = benchmark_ranges()
TARGET_MBB = 700.0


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


def run_bench(bench: Path, repo: Path, backend: str, threads: int,
              kernel: str, quick: bool):
    command = [
        str(bench), "--backend", backend, "--threads", str(threads),
        "--simd-kernel", kernel, "--csv",
    ]
    if backend == "cpu_par":
        command.append("--no-terminal")
    if quick:
        command.append("--quick")
    result = run(command, repo, expect_ok=False)
    if result.returncode != 0:
        return None, result.stderr.strip()
    meta_line = next(
        (line for line in result.stderr.splitlines()
         if line.startswith("solver_simd=")), ""
    )
    meta = {}
    if meta_line.startswith("solver_simd="):
        for item in meta_line.split("=", 1)[1].split():
            if ":" in item:
                key, value = item.split(":", 1)
                meta[key] = value
    rows = {}
    for row in csv.DictReader(io.StringIO(result.stdout)):
        key = (row["kernel"], int(row["batch"]), int(row["actions"]),
               int(row["combos"]))
        rows[key] = {
            "ns_per_element": float(row["ns_per_element"]),
            "elements_per_s": float(row["elements_per_s"]),
        }
    return {"meta": meta, "rows": rows}, ""


def median_rows(runs):
    merged = {"meta": runs[0]["meta"], "rows": {}}
    for key in runs[0]["rows"]:
        samples = [run["rows"][key] for run in runs if key in run["rows"]]
        merged["rows"][key] = {
            "ns_per_element": statistics.median(
                sample["ns_per_element"] for sample in samples
            ),
            "elements_per_s": statistics.median(
                sample["elements_per_s"] for sample in samples
            ),
        }
    return merged


def run_bench_pair(bench: Path, repo: Path, backend: str, threads: int,
                   requested: str, quick: bool, repeats: int):
    scalar_runs = []
    simd_runs = []
    for _ in range(max(1, repeats)):
        scalar_run, scalar_err = run_bench(
            bench, repo, backend, threads, "scalar", quick
        )
        if scalar_run is None:
            return None, None, scalar_err
        simd_run, simd_err = run_bench(
            bench, repo, backend, threads, requested, quick
        )
        if simd_run is None:
            return None, None, simd_err
        scalar_runs.append(scalar_run)
        simd_runs.append(simd_run)
    return median_rows(scalar_runs), median_rows(simd_runs), ""


def summarize_speedup(scalar, simd):
    if scalar is None or simd is None:
        return None
    entries = []
    ratios = []
    for key in sorted(scalar["rows"]):
        if key not in simd["rows"] or key[0] not in (
                "strategy_batch", "apply_update_batch"):
            continue
        s = scalar["rows"][key]
        t = simd["rows"][key]
        speedup = (s["ns_per_element"] / t["ns_per_element"]
                   if t["ns_per_element"] > 0 else 0.0)
        ratios.append(speedup)
        entries.append({
            "operation": key[0],
            "batch": key[1],
            "actions": key[2],
            "combos": key[3],
            "scalar_ns_per_element": s["ns_per_element"],
            "simd_ns_per_element": t["ns_per_element"],
            "scalar_elements_per_s": s["elements_per_s"],
            "simd_elements_per_s": t["elements_per_s"],
            "speedup": speedup,
        })
    if not ratios:
        return {"geomean_speedup": None, "entries": entries}
    geomean = math.exp(sum(math.log(max(r, 1e-12)) for r in ratios)
                       / len(ratios))
    return {"geomean_speedup": geomean, "entries": entries}


def certify(certify_bin: Path, manifest: Path, profile: Path,
            iterations: int, cwd: Path):
    result = run(
        [
            str(certify_bin),
            "--tree-manifest", str(manifest),
            "--frozen-strategy", str(profile),
            "--range0", RANGES[0],
            "--range1", RANGES[1],
            "--max-iterations", str(iterations),
        ],
        cwd,
    )
    return json.loads(result.stdout)


def run_lane_once(lane_bin: Path, repo: Path, kernel: str, tmp: Path,
                  tag: str):
    manifest = tmp / f"{tag}-manifest.json"
    profile = tmp / f"{tag}-profile.json"
    command = [
        str(lane_bin),
        "--pot", "20", "--stack", "80", "--invested", "0",
        "--big-blind", "2", "--bet-fractions", "0.5,1",
        "--min-raise", "2",
        "--iterations", "128", "--exploitability-interval", "16",
        "--target-mbb", str(int(TARGET_MBB)),
        "--range0", RANGES[0], "--range1", RANGES[1],
        "--tree-manifest", str(manifest),
        "--frozen-strategy", str(profile),
        "--simd-kernel", kernel,
    ]
    start = time.perf_counter()
    result = run(command, repo)
    wall = time.perf_counter() - start
    return {
        "wall": wall,
        "report": json.loads(result.stdout),
        "manifest": manifest,
        "profile": profile,
    }


def measure_time_to_target(lane_bin: Path, certify_bin: Path, repo: Path,
                           kernel: str, repeats: int, tmp: Path):
    runs = [run_lane_once(lane_bin, repo, kernel, tmp, f"{kernel}-{i}")
            for i in range(repeats)]
    runs.sort(key=lambda item: item["wall"])
    chosen = runs[len(runs) // 2]
    report = chosen["report"]
    certificate = certify(certify_bin, chosen["manifest"], chosen["profile"],
                          128, repo)
    if certificate.get("verdict") != "certified":
        raise AssertionError(
            f"{kernel} profile not certified: {certificate.get('reason')}"
        )
    metrics = report["metrics"]
    if abs(certificate["exploitability"]["chips"]
           - metrics["exploitability_chips"]) > 1e-6:
        raise AssertionError(f"{kernel} certificate disagrees with lane A")
    if not report["progress"]["target_reached"]:
        raise AssertionError(f"{kernel} did not reach target {TARGET_MBB}")
    return {
        "kernel": report["solver_kernel"],
        "precision": report["solver_precision"],
        "threads": report["cpu_threads"],
        "wall_seconds_median": statistics.median(
            item["wall"] for item in runs
        ),
        "solve_seconds_median": statistics.median(
            item["report"]["timing"]["solve_seconds"] for item in runs
        ),
        "iterations": report["progress"]["iteration"],
        "target_reached": report["progress"]["target_reached"],
        "exploitability_mbb_per_game":
            metrics["exploitability_mbb_per_game"],
        "nash_conv_chips": metrics["nash_conv"],
        "certified": True,
        "certificate_nash_conv_chips": certificate["nashconv"]["chips"],
        "strategy_hash": certificate["strategy_hash"],
    }, certificate


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bench", required=True, type=Path)
    parser.add_argument("--lane-a", required=True, type=Path)
    parser.add_argument("--certify", required=True, type=Path)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--parallel-threads", type=int, default=4)
    parser.add_argument("--full-benchmark", action="store_true")
    args = parser.parse_args()
    repo = args.repo.resolve()
    bench = args.bench.resolve()
    lane_bin = args.lane_a.resolve()
    certify_bin = args.certify.resolve()

    probe = json.loads(run(
        [str(lane_bin), "--list-simd-kernels"], repo
    ).stdout)
    requested = "auto"
    selected = probe["selected"]
    bench_repeats = 1 if args.full_benchmark else max(1, args.repeats)
    scalar_bench, auto_bench, bench_err = run_bench_pair(
        bench, repo, "cpu_ref", 1, requested, not args.full_benchmark,
        bench_repeats
    )
    if scalar_bench is None or auto_bench is None:
        raise AssertionError(f"CPU_REF benchmark failed: {bench_err}")
    single_speedup = (None if selected == "scalar"
                      else summarize_speedup(scalar_bench, auto_bench))

    parallel = {"measured": False, "reason": "not requested"}
    if args.parallel_threads > 0:
        p_scalar, p_simd, p_err = run_bench_pair(
            bench, repo, "cpu_par", args.parallel_threads, requested,
            not args.full_benchmark, bench_repeats
        )
        if p_scalar is None or p_simd is None:
            parallel = {
                "measured": False,
                "reason": p_err or "cpu_par unavailable",
                "threads": args.parallel_threads,
            }
        else:
            parallel = {
                "measured": True,
                "backend": "cpu_par",
                "threads": args.parallel_threads,
                "scalar": p_scalar["meta"],
                "simd": p_simd["meta"],
                "speedup": (None if selected == "scalar"
                            else summarize_speedup(p_scalar, p_simd)),
                "note": ("compare single_thread and parallel geomeans "
                         "separately; this section never feeds the "
                         "single-thread speedup"),
            }

    with tempfile.TemporaryDirectory(prefix="pe628-bench-") as raw_tmp:
        tmp = Path(raw_tmp)
        scalar_target, scalar_cert = measure_time_to_target(
            lane_bin, certify_bin, repo, "scalar", max(1, args.repeats), tmp
        )
        auto_target, auto_cert = measure_time_to_target(
            lane_bin, certify_bin, repo, "auto", max(1, args.repeats), tmp
        )
        if abs(scalar_target["nash_conv_chips"]
               - auto_target["nash_conv_chips"]) > 1e-6:
            raise AssertionError("scalar and SIMD certified targets differ")
        if scalar_target["iterations"] != auto_target["iterations"]:
            raise AssertionError("scalar and SIMD target iterations differ")

    report = {
        "schema": "pe-solver-simd-benchmark/v1",
        "issue": 628,
        "host": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "logical_cpus": os.cpu_count(),
        },
        "kernel": {
            "requested": requested,
            "selected": selected,
            "precision": probe["precision"],
            "kernels": probe["kernels"],
        },
        "single_thread": {
            "backend": "cpu_ref",
            "threads": 1,
            "scalar": scalar_bench["meta"],
            "simd": auto_bench["meta"],
            "speedup": single_speedup,
            "note": ("CPU_REF is single-threaded by contract; these gains "
                     "contain no parallel-scaling contribution"),
        },
        "parallel_scaling": parallel,
        "time_to_target": {
            "fixture": ("generated deterministic 32-combo PLO4 river ranges "
                        "on Ks9d4c2hTs with 0.5/1 multi-size tree"),
            "target_mbb_per_game": TARGET_MBB,
            "iterations_cap": 128,
            "scalar": scalar_target,
            "simd": auto_target,
            "wall_speedup": (scalar_target["wall_seconds_median"]
                             / auto_target["wall_seconds_median"]
                             if auto_target["wall_seconds_median"] > 0
                             else None),
            "solve_speedup": (
                scalar_target["solve_seconds_median"]
                / auto_target["solve_seconds_median"]
                if auto_target["solve_seconds_median"] > 0 else None
            ),
            "strategies_identical": (
                scalar_target["strategy_hash"]
                == auto_target["strategy_hash"]
            ),
            "certificate_nash_conv_equal":
                scalar_cert["nashconv"]["chips"]
                == auto_cert["nashconv"]["chips"],
        },
        "verification": {
            "differential_test": "test_pe_compute_simd",
            "frozen_policy": ("both profiles independently certified by "
                              "pe-plo4-certify; verdict=certified"),
            "per_isa": {
                name: probe["kernels"][name]
                for name in ("scalar", "neon", "avx2", "avx512")
            },
        },
    }
    text = json.dumps(report, indent=2, sort_keys=False) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
