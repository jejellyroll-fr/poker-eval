"""Compare bounded PLO4 river preflight estimates with isolated native solves."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess  # nosec B404
import tempfile

ROOT = Path(__file__).resolve().parents[2]
TREES = {
    "half_pot": ("0.5", "none"),
    "multi_size_raise": ("0.5,1", "0.5"),
}


def run_case(binary, tree, width, precision, cwd):
    bets, raises = TREES[tree]
    common = [str(binary), "--bet-fractions", bets, "--raise-fractions", raises,
              "--combos", str(width), "--precision", precision, "--seed", "1"]
    env = dict(os.environ, OMP_NUM_THREADS="1")
    def invoke(extra, check=True):
        return subprocess.run(common + extra, cwd=cwd, env=env, text=True,
                              capture_output=True, timeout=120, check=check)  # nosec B603  # nosemgrep
    pre = json.loads(invoke(["--preflight-only"]).stdout)
    solve = json.loads(invoke(["--iterations", "1", "--exploitability-interval", "1"]).stdout)
    if (pre["schema"] != "pe-plo4-lane-a-preflight/v1" or pre["verdict"] != "fits"
            or solve["schema"] != "pe-plo4-lane-a/v6"
            or solve["tree"]["hash"] != pre["tree_hash"]
            or solve["precision"] != precision or solve["combos"] != width):
        raise ValueError("preflight and solve identity mismatch")
    metrics = solve["metrics"]
    staging = metrics["storage_memory"]["staging_bytes"]
    storage = metrics["storage_bytes"]
    allowance = pre["storage_bytes"] + pre["span_peak_bytes"]
    rss = solve["peak_rss_bytes"]
    if not isinstance(rss, int) or rss <= 0 or staging < 0 or storage < staging:
        raise ValueError("missing or invalid live memory measurement")
    if allowance < storage:
        raise ValueError(f"storage plus peak spans exceeded: {tree}/{width}/{precision}")
    budget = pre["host_peak_bytes"]
    for limit, verdict, code in ((budget, "fits", 0), (budget - 1, "exceeds", 2)):
        boundary = invoke(["--preflight-host-bytes", str(limit), "--preflight-only"], check=False)
        if boundary.returncode != code or json.loads(boundary.stdout)["verdict"] != verdict:
            raise ValueError("preflight budget boundary mismatch")
    guard = invoke(["--preflight-host-bytes", "1"], check=False)
    if guard.returncode != 2 or guard.stdout or "preflight refused" not in guard.stderr:
        raise ValueError("under-budget guard did not refuse before solving")
    return {"tree": tree, "combos_per_seat": width, "precision": precision,
            "tree_hash": pre["tree_hash"], "range_hashes": solve["range_hashes"],
            "estimated_storage_bytes": pre["storage_bytes"],
            "estimated_span_peak_bytes": pre["span_peak_bytes"],
            "estimated_scratch_bytes": pre["scratch_bytes"],
            "estimated_thread_bytes": pre["thread_scratch_bytes"],
            "estimated_terminal_bytes": pre["terminal_bytes"],
            "estimated_host_peak_bytes": pre["host_peak_bytes"],
            "measured_storage_bytes": storage, "measured_staging_bytes": staging,
            "storage_allowance_headroom_bytes": allowance - storage,
            "process_peak_rss_bytes": rss,
            "rss_minus_host_estimate_bytes": rss - pre["host_peak_bytes"],
            "budget_boundary_verified": True, "guard_refused": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-revision", required=True)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="river-memory-") as cwd:
        rows = [run_case(binary, tree, width, precision, cwd)
                for tree in TREES for width in (32, 128, 256)
                for precision in ("f64", "f32", "fixed16", "adaptive")]
        if list(Path(cwd).iterdir()):
            raise ValueError("unexpected solve artifacts")
    report = {"schema": "river-runtime-memory/v1", "source_revision": args.source_revision,
              "lane_source_sha256": sha256((ROOT / "tools/pe_plo4_lane_a.c").read_bytes()).hexdigest(),
              "binary_sha256": sha256(binary.read_bytes()).hexdigest(),
              "platform": platform.platform(), "machine": platform.machine(),
              "scope": "one iteration; synthetic PLO4 river; one OpenMP thread; process RSS is not a solver bound",
              "trees": {k: {"bets": v[0], "raises": v[1]} for k, v in TREES.items()},
              "rows": rows}
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, sort_keys=True)
        output.write("\n")


if __name__ == "__main__":
    main()
