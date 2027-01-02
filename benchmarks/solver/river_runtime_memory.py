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


# Independently enumerated decision histories for these two betting fixtures.
TREE_COUNTS = {
    "half_pot": {"nodes": 9, "decisions": 4, "actions": 8, "terminals": 5},
    "multi_size_raise": {"nodes": 27, "decisions": 10, "actions": 26, "terminals": 17},
}


def account_storage(pre, metrics):
    """Keep live storage attribution separate from the process RSS high-water mark."""
    memory = metrics["storage_memory"]
    # Metadata is a subset of retained_strategy_bytes, so do not sum it twice.
    parts = {key: memory[key] for key in ("staging_bytes", "retained_strategy_bytes",
                                         "allocator_overhead_bytes")}
    if any(not isinstance(value, int) or value < 0 for value in parts.values()):
        raise ValueError("invalid storage attribution")
    other = metrics["storage_bytes"] - sum(parts.values())
    if other < 0:
        raise ValueError("storage attribution exceeds reported total")
    parts["other_storage_bytes"] = other
    estimated = pre["storage_bytes"] + pre["span_peak_bytes"]
    headroom = estimated - metrics["storage_bytes"]
    if headroom < 0:
        raise ValueError("live storage exceeds storage and span allowance")
    if not 0 <= memory["metadata_bytes"] <= memory["retained_strategy_bytes"]:
        raise ValueError("metadata exceeds retained storage")
    return {"measured_components": parts, "metadata_within_retained_bytes": memory["metadata_bytes"],
            "storage_and_span_allowance_bytes": estimated,
            "storage_allowance_headroom_bytes": headroom}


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
    counts = TREE_COUNTS[tree]
    for field in ("nodes", "decisions", "actions"):
        if pre[field] != counts[field]:
            raise ValueError(f"independent tree count differs: {tree}/{field}")
    if pre["nodes"] - pre["decisions"] != counts["terminals"] or pre["slots"] != counts["actions"] * width:
        raise ValueError("independent terminal or slot count differs")
    metrics = solve["metrics"]
    staging = metrics["storage_memory"]["staging_bytes"]
    storage = metrics["storage_bytes"]
    allowance = pre["storage_bytes"] + pre["span_peak_bytes"]
    rss = solve["peak_rss_bytes"]
    if not isinstance(rss, int) or rss <= 0 or staging < 0 or storage < staging:
        raise ValueError("missing or invalid live memory measurement")
    accounting = account_storage(pre, metrics)
    if metrics["infosets"] != counts["decisions"]:
        raise ValueError("live infoset count differs from independent tree count")
    components = {key: pre[key] for key in ("tree_bytes", "storage_bytes", "span_peak_bytes", "scratch_bytes",
                                            "thread_scratch_bytes", "profile_bytes", "terminal_bytes")}
    if sum(components.values()) != pre["host_peak_bytes"]:
        raise ValueError("host estimate components do not sum to the reported total")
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
            "estimated_tree_bytes": pre["tree_bytes"], "estimated_storage_bytes": pre["storage_bytes"],
            "estimated_span_peak_bytes": pre["span_peak_bytes"],
            "estimated_scratch_bytes": pre["scratch_bytes"],
            "estimated_thread_bytes": pre["thread_scratch_bytes"],
            "estimated_terminal_bytes": pre["terminal_bytes"],
            "estimated_host_peak_bytes": pre["host_peak_bytes"],
            "measured_storage_bytes": storage, "measured_staging_bytes": staging,
            "storage_allowance_headroom_bytes": allowance - storage,
            "tree_counts": counts, "exact_slots": pre["slots"],
            "estimated_host_components": components, "storage_accounting": accounting,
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
    report = {"schema": "river-runtime-memory/v3", "source_revision": args.source_revision,
              "lane_source_sha256": sha256((ROOT / "tools/pe_plo4_lane_a.c").read_bytes()).hexdigest(),
              "binary_sha256": sha256(binary.read_bytes()).hexdigest(),
              "platform": platform.platform(), "machine": platform.machine(),
              "scope": "one iteration; synthetic PLO4 river; one OpenMP thread; process RSS is not a solver bound",
              "accounting": "Host components are estimates. Live storage components are measured "
                            "at the final checkpoint; metadata is part of retained storage, "
                            "and other storage includes the storage object. "
                            "RSS includes process allocations and allocator effects and is not additive.",
              "trees": {k: {"bets": v[0], "raises": v[1]} for k, v in TREES.items()},
              "rows": rows}
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, sort_keys=True)
        output.write("\n")


if __name__ == "__main__":
    main()
