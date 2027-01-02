#!/usr/bin/env python3
"""Compare CPU/CUDA solves and separately certify their frozen PLO4 policies."""
import argparse
import hashlib
import json
import math
import subprocess  # nosec B404
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.plo4_frozen_oracle import cards, evaluate, parse_range


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot_ranges(ranges, folder):
    """Freeze file inputs before any solve or certification process starts."""
    arguments, identities = [], []
    for seat, value in enumerate(ranges):
        data = Path(value[1:]).read_bytes() if value.startswith("@") else value.encode()
        identities.append(hashlib.sha256(data).hexdigest())
        if value.startswith("@"):
            path = folder / f"range{seat}.txt"
            path.write_bytes(data)
            arguments.append("@" + str(path))
        else:
            arguments.append(value)
    return arguments, identities


def binary_identity_errors(paths, identities):
    errors = {}
    for name, path in paths.items():
        try:
            if sha(path) != identities[name]:
                errors[name] = "binary changed during campaign"
        except OSError as error:
            errors[name] = str(error)
    return errors


def policy_distance(left, right):
    """Maximum action-probability difference on identical information sets."""
    for key in ("tree_hash", "range_hashes", "combo_width", "averaging"):
        if left[key] != right[key]:
            raise ValueError("policy context differs")
    if len(left["decisions"]) != len(right["decisions"]):
        raise ValueError("policy decision coverage differs")
    distance = 0.0
    for a, b in zip(left["decisions"], right["decisions"]):
        if any(a[k] != b[k] for k in ("node", "path", "player", "action_ids")):
            raise ValueError("policy decision identity differs")
        x, y = a["probabilities"], b["probabilities"]
        if len(x) != len(y):
            raise ValueError("policy action width differs")
        for xr, yr in zip(x, y):
            if len(xr) != len(yr) or len(xr) != left["combo_width"]:
                raise ValueError("policy combo width differs")
            for p, q in zip(xr, yr):
                if not all(type(v) in (float, int) and math.isfinite(v) and 0 <= v <= 1
                           for v in (p, q)):
                    raise ValueError("invalid policy probability")
                distance = max(distance, abs(p - q))
    return distance


def invoke(command, timeout):
    started = time.perf_counter()
    try:
        # Commands use explicit binary paths and separate arguments without a shell.
        process = subprocess.run(command, capture_output=True, text=True, timeout=timeout,  # nosec B603  # nosemgrep
                                 check=False)
    except subprocess.TimeoutExpired:
        return None, time.perf_counter() - started, "timeout"
    except OSError as error:
        return None, time.perf_counter() - started, str(error)
    elapsed = time.perf_counter() - started
    if process.returncode:
        return None, elapsed, process.stderr.strip() or f"exit {process.returncode}"
    return process.stdout, elapsed, None


def measure(args, backend, folder):
    folder.mkdir()
    manifest, profile, report = (folder / name for name in ("tree.json", "policy.json", "solve.json"))
    try:
        board = cards(args.board, 5)
        for value in (args.range0, args.range1):
            parse_range(value, board)
    except (OSError, ValueError) as error:
        return {"backend": backend, "status": "failed", "stage": "oracle_input", "error": str(error)}
    command = [str(args.lane), "--board", args.board, "--range0", args.range0,
               "--range1", args.range1, "--pot", "2", "--stack", "4", "--bet-size", "1",
               "--big-blind", "2", "--bet-fractions", "1", "--raise-fractions", "none",
               "--iterations", str(args.iterations), "--exploitability-interval",
               str(args.iterations), "--algorithm", "cfr+", "--update-backend", backend,
               "--tree-manifest", str(manifest), "--frozen-strategy", str(profile),
               "--output", str(report)]
    _, solve_seconds, error = invoke(command, args.timeout)
    result = {"backend": backend, "solve_process_seconds": solve_seconds}
    if error:
        return dict(result, status="failed", stage="solve", error=error)
    try:
        solved = json.loads(report.read_text())
        tree = json.loads(manifest.read_text())
        if (solved["update_backend"] != {"cpu": "cpu_ref", "cuda": "cuda"}[backend]
                or solved["progress"]["iteration"] != args.iterations
                or solved["progress"]["complete"] is not True):
            raise ValueError("solver backend or workload mismatch")
        if not profile.is_file():
            raise ValueError("missing frozen policy")
        command = [str(args.certifier), "--tree-manifest", str(manifest),
                   "--frozen-strategy", str(profile), "--range0", args.range0,
                   "--range1", args.range1]
        output, cert_seconds, error = invoke(command, args.timeout)
        result["certification_process_seconds"] = cert_seconds
        if error:
            return dict(result, status="failed", stage="certification", error=error)
        cert = json.loads(output)
        (folder / "certificate.json").write_text(json.dumps(cert, indent=2, sort_keys=True) + "\n")
        frozen = json.loads(profile.read_text())
        if (cert["schema"] != "pe-plo4-tree-certification/v1" or cert["verdict"] != "certified"
                or cert["tree_hash"] != tree["tree_hash"]
                or cert["range_hashes"] != solved["range_hashes"]
                or cert["strategy_hash"] != frozen["strategy_hash"]
                or frozen["tree_hash"] != tree["tree_hash"]
                or frozen["range_hashes"] != solved["range_hashes"]):
            raise ValueError("certificate identity or verdict mismatch")
        quality = cert["exploitability"]["chips"]
        internal = solved["metrics"]["exploitability_chips"]
        gaps = cert["br_gap"]["chips"]
        if (not isinstance(gaps, list) or len(gaps) != 2 or
                any(type(g) not in (int, float) or not math.isfinite(g) for g in gaps)):
            raise ValueError("invalid certified BR gaps")
        if (not math.isfinite(quality) or not math.isfinite(internal) or quality < 0
                or abs(quality - internal) > args.tolerance):
            raise ValueError("frozen and solve exploitability disagree")
        started = time.perf_counter()
        oracle = evaluate(args.board, [args.range0, args.range1], tree, frozen)
        result["independent_oracle_seconds"] = time.perf_counter() - started
        native_values = cert["policy_value"]["chips"]
        if (len(native_values) != 2 or any(type(v) not in (int, float) or not math.isfinite(v)
                                          for v in native_values)):
            raise ValueError("invalid certified policy value")
        oracle_error = max(abs(a - b) for a, b in zip(
            oracle["br_gap_chips"] + oracle["policy_value_chips"],
            gaps + native_values))
        result["independent_oracle_max_error_chips"] = oracle_error
        if oracle_error > args.tolerance or abs(oracle["exploitability_chips"] - quality) > args.tolerance:
            raise ValueError("independent Python best response disagrees")
        profile_metrics = solved.get("cuda_update_profile")
        if backend == "cuda":
            if (solved.get("update_precision") != "float32" or not isinstance(profile_metrics, dict)
                    or not profile_metrics.get("updates")
                    or any(type(profile_metrics.get(k)) not in (int, float)
                           or not math.isfinite(profile_metrics[k]) or profile_metrics[k] < 0
                           for k in ("updates", "host_to_device_bytes", "device_to_host_bytes",
                                     "peak_device_bytes", "host_to_device_ms", "kernel_ms",
                                     "device_to_host_ms"))):
                raise ValueError("missing or invalid CUDA update profile")
        return dict(result, status="certified", exploitability_chips=quality,
                    internal_exploitability_chips=internal, tree_hash=cert["tree_hash"],
                    strategy_hash=cert["strategy_hash"], range_hashes=cert["range_hashes"],
                    br_gap_chips=gaps,
                    iterations_per_solve_process_second=args.iterations / solve_seconds,
                    peak_host_rss_bytes=solved.get("peak_rss_bytes"),
                    update_precision=solved.get("update_precision"),
                    cuda_update_profile=profile_metrics,
                    certified_process_seconds=solve_seconds + cert_seconds + result["independent_oracle_seconds"])
    except (OSError, KeyError, TypeError, ValueError) as error:
        return dict(result, status="failed", stage="validation", error=str(error))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lane", type=Path, required=True)
    parser.add_argument("--certifier", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="new directory")
    parser.add_argument("--board", default="2c7dThJsQc")
    parser.add_argument("--range0", required=True, help="explicit weighted PLO4 range")
    parser.add_argument("--range1", required=True, help="explicit weighted PLO4 range")
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--backends", choices=["cpu", "cuda"], nargs="+", default=["cpu", "cuda"])
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--tolerance", type=float, default=1e-5, help="absolute chips")
    parser.add_argument("--policy-tolerance", type=float, default=1e-4)
    args = parser.parse_args()
    if (args.iterations < 1 or args.repeats < 1 or len(set(args.backends)) != len(args.backends)
            or not math.isfinite(args.timeout) or args.timeout <= 0
            or not math.isfinite(args.tolerance) or args.tolerance < 0
            or not math.isfinite(args.policy_tolerance) or args.policy_tolerance < 0):
        parser.error("invalid workload or tolerance")
    args.lane, args.certifier = args.lane.resolve(), args.certifier.resolve()
    identities = {"lane": sha(args.lane), "certifier": sha(args.certifier)}
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    original_ranges = [args.range0, args.range1]
    range_arguments, range_sha256 = snapshot_ranges(original_ranges, args.output)
    args.range0, args.range1 = range_arguments
    runs = []
    for repeat in range(args.repeats):
        order = args.backends if repeat % 2 == 0 else list(reversed(args.backends))
        rows = {backend: measure(args, backend, args.output / f"{repeat}-{backend}") for backend in order}
        parity = None
        comparison = None
        if set(rows) == {"cpu", "cuda"} and all(r["status"] == "certified" for r in rows.values()):
            cpu, cuda = rows["cpu"], rows["cuda"]
            try:
                profiles = [json.loads((args.output / f"{repeat}-{b}" / "policy.json").read_text())
                            for b in ("cpu", "cuda")]
                distance = policy_distance(*profiles)
                gap_error = max(abs(a - b) for a, b in zip(cpu["br_gap_chips"], cuda["br_gap_chips"]))
                comparison = {"max_policy_probability_error": distance, "max_br_gap_error_chips": gap_error}
                parity = (cpu["tree_hash"] == cuda["tree_hash"] and cpu["range_hashes"] == cuda["range_hashes"]
                          and abs(cpu["exploitability_chips"] - cuda["exploitability_chips"]) <= args.tolerance
                          and gap_error <= args.tolerance and distance <= args.policy_tolerance)
            except (OSError, KeyError, TypeError, ValueError) as error:
                comparison, parity = {"error": str(error)}, False
        runs.append({"repeat": repeat, "backends": rows, "parity_passed": parity, "comparison": comparison})
    integrity_errors = binary_identity_errors({"lane": args.lane, "certifier": args.certifier}, identities)
    complete = all(r["status"] == "certified" for run in runs for r in run["backends"].values())
    range_hashes = {tuple(r["range_hashes"]) for run in runs for r in run["backends"].values()
                    if r["status"] == "certified"}
    if len(range_hashes) > 1:
        integrity_errors["ranges"] = "native range hashes differ across the campaign"
    if integrity_errors:
        complete = False
    parity = all(r["parity_passed"] is True for r in runs) if len(args.backends) == 2 else None
    if integrity_errors and parity is not None:
        parity = False
    report = {"schema": "pe-plo4-cuda-frozen-comparison/v2", "binary_sha256": identities,
              "board": args.board, "ranges": original_ranges, "range_input_sha256": range_sha256,
              "integrity_errors": integrity_errors, "iterations": args.iterations,
              "tolerance_chips": args.tolerance, "policy_tolerance": args.policy_tolerance,
              "complete": complete, "parity_passed": parity,
              "runs": runs, "timing_scope": "fresh solve and native certification processes plus independent Python oracle"}
    (args.output / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return 0 if complete and parity is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
