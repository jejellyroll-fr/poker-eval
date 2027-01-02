#!/usr/bin/env python3
"""Compare frozen PLO4 transfer policies with native CFR on each declared split."""

import argparse
import hashlib
import json
import math
import re
import resource
import statistics
import subprocess  # nosec B404
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from research.discounted_deep_cfr.native_plo4_comparison import build_identity, card_mask, native_export, native_ranges
from research.discounted_deep_cfr.transfer_plo4 import audit as audit_transfer, load_manifest
from research.sequence_form.plo_game import WeightedPloSubgame
from research.sequence_form.plo_reference import enumerate_weighted_plo_showdowns
from research.strategy_interop.verify_neural_policies import verify


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def game_for(manifest, spec):
    board = manifest["boards"][spec["board"]]
    ranges = manifest["range_sets"][spec["ranges"]]
    if len(board) != 5:
        raise ValueError("requires river boards")
    result = enumerate_weighted_plo_showdowns(board, ranges)
    if result["hole_card_count"] != 4:
        raise ValueError("requires PLO4")
    return WeightedPloSubgame(board, result["outcomes"]), {"board_cards": board, "weighted_ranges": ranges}


def distribution(values):
    return {"mean": statistics.mean(values), "sample_stdev": statistics.stdev(values) if len(values) > 1 else None,
            "min": min(values), "max": max(values)}


def summarize(splits, transfer):
    rows = []
    for split in splits:
        name = split["name"]
        groups = []
        identities = sorted({(r["variant"], r["baseline"]) for r in transfer["runs"]})
        for variant, baseline in identities:
            runs = [r for r in transfer["runs"] if (r["variant"], r["baseline"]) == (variant, baseline)]
            values = [next(e["pot_normalized_exploitability"] for e in r["evaluations"] if e["name"] == name)
                      for r in runs]
            groups.append({"variant": variant, "baseline": baseline, "seeds": sorted(r["seed"] for r in runs),
                           "pot_fraction": distribution(values)})
        rows.append({"name": name, "native": [{"iteration": p["iteration"],
                     "pot_fraction": p["pot_fraction"]} for p in split["checkpoints"]], "neural": groups})
    return rows


def check_certificate(game, policy, recorded):
    checked = verify(game, policy)
    for field in ("nodes", "information_states", "lp_agreement_tolerance"):
        if checked[field] != recorded[field]:
            raise ValueError("independent certificate metadata mismatch")
    for field in ("sequence_form_exploitability", "openspiel_exploitability", "profile_value_player_0"):
        a, b = checked[field], recorded[field]
        if not math.isfinite(a) or not math.isfinite(b) or abs(a - b) > 1e-6:
            raise ValueError("independent certificate mismatch")
    return checked


def run(args):
    manifest, fixture_hash = load_manifest(args.fixture)
    source = args.transfer.read_bytes()
    transfer = json.loads(source)
    audit_transfer(transfer, manifest, fixture_hash)
    binary_hash = sha(args.binary.read_bytes())
    build = build_identity(args.binary)
    splits = []
    for spec in manifest["evaluation"]:
        game, scenario = game_for(manifest, spec)
        ranges = native_ranges(scenario)
        encoded = [",".join(f"{mask}:{weight:.17g}" for mask, weight in r) for r in ranges]
        points = []
        for iteration in sorted(args.checkpoints):
            command = [str(args.binary.resolve()), str(card_mask(scenario["board_cards"])), *encoded,
                       "2", "1", "1", "2", str(iteration), "4", "-"]
            started = time.perf_counter()
            proc = subprocess.run(command, check=True, capture_output=True, text=True)  # nosec B603  # nosemgrep
            native_seconds = time.perf_counter() - started
            result = json.loads(proc.stdout)
            if result["iterations"] != iteration:
                raise ValueError("native solver stopped early")
            policy = native_export(game, ranges, result)
            started = time.perf_counter()
            cert = verify(game, policy)
            verification_seconds = time.perf_counter() - started
            quality = cert["sequence_form_exploitability"]
            if (abs(quality - result["unrestricted_exploitability_chips"]) > 1e-6
                    or abs(cert["profile_value_player_0"] - result["policy_value_chips"][0]) > 1e-6):
                raise ValueError("native and independent certificates disagree")
            points.append({"iteration": iteration, "pot_fraction": quality / 2, "policy": policy,
                           "policy_sha256": sha(json.dumps(policy, sort_keys=True, allow_nan=False).encode()),
                           "certificate": cert, "native_process_seconds": native_seconds,
                           "verification_seconds": verification_seconds})
        splits.append({"name": spec["name"], "checkpoints": points})
    if sha(args.binary.read_bytes()) != binary_hash or build_identity(args.binary) != build:
        raise ValueError("native build changed during execution")
    report = {"schema": "native-plo4-transfer-comparison/v1", "fixture_sha256": fixture_hash,
              "transfer_sha256": sha(source), "binary_sha256": binary_hash, "build_identity": build,
              "native_algorithm": "default vanilla CFR", "splits": splits,
              "native_child_peak_rss": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
              "rss_unit": "bytes" if sys.platform == "darwin" else "KiB",
              "summary": summarize(splits, transfer)}
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


def audit_report(report, manifest, fixture_hash, source, binary=None):
    transfer = json.loads(source)
    audit_transfer(transfer, manifest, fixture_hash)
    if (report["schema"] != "native-plo4-transfer-comparison/v1" or report["fixture_sha256"] != fixture_hash
            or report["transfer_sha256"] != sha(source)):
        raise ValueError("comparison identity mismatch")
    if not isinstance(report["binary_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", report["binary_sha256"]):
        raise ValueError("invalid native binary hash")
    build = report["build_identity"]
    if build is not None:
        hashes = [build["cmake_cache_sha256"], *build["project_libraries"].values()]
        if any(not isinstance(h, str) or not re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes):
            raise ValueError("invalid native build identity")
    if binary is not None:
        if sha(binary.read_bytes()) != report["binary_sha256"] or build_identity(binary) != build:
            raise ValueError("native binary or build identity mismatch")
    if [s["name"] for s in report["splits"]] != [s["name"] for s in manifest["evaluation"]]:
        raise ValueError("split mismatch")
    schedule = None
    count = 0
    for split, spec in zip(report["splits"], manifest["evaluation"], strict=True):
        game, _ = game_for(manifest, spec)
        iterations = [p["iteration"] for p in split["checkpoints"]]
        if not iterations or iterations != sorted(set(iterations)) or (schedule is not None and iterations != schedule):
            raise ValueError("invalid checkpoint schedule")
        schedule = iterations
        for point in split["checkpoints"]:
            if sha(json.dumps(point["policy"], sort_keys=True, allow_nan=False).encode()) != point["policy_sha256"]:
                raise ValueError("policy hash mismatch")
            cert = check_certificate(game, point["policy"], point["certificate"])
            if not math.isfinite(point["pot_fraction"]) or abs(cert["sequence_form_exploitability"] / 2 - point["pot_fraction"]) > 1e-6:
                raise ValueError("normalization mismatch")
            count += 1
    if report["summary"] != summarize(report["splits"], transfer):
        raise ValueError("summary mismatch")
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--transfer", type=Path, required=True)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--checkpoints", type=int, nargs="+", default=[1, 5, 10, 20])
    args = parser.parse_args()
    if args.audit:
        manifest, fixture_hash = load_manifest(args.fixture)
        count = audit_report(json.loads(args.audit.read_text()), manifest, fixture_hash,
                             args.transfer.read_bytes(), args.binary)
        print(f"Verified {count} native policies and the transferred policies")
        print("Native binary and build hashes compared." if args.binary else
              "Native binary and build claims were not checked against local files.")
        return
    if not args.binary or not args.output or len(set(args.checkpoints)) != len(args.checkpoints) or any(
            i < 1 or i > 10000 for i in args.checkpoints):
        parser.error("requires binary, new output and unique checkpoints in 1..10000")
    run(args)


if __name__ == "__main__":
    main()
