#!/usr/bin/env python3
"""Audit a saved PLO4 time-to-target campaign and optionally recertify every policy."""

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.discounted_deep_cfr.time_to_target_plo4 import first_targets


def audit(folder, fixture_path=None):
    summary = json.loads((folder / "summary.json").read_text())
    if summary["schema"] != "neural-plo4-time-to-target-campaign/v1":
        raise ValueError("unexpected campaign schema")
    game = None
    if fixture_path is not None:
        from research.sequence_form.plo_neural_game import PloNeuralGame
        from plo_game import WeightedPloSubgame
        from plo_reference import load_weighted_plo_fixture

        fixture = load_weighted_plo_fixture(fixture_path)
        scenario = next(s for s in fixture["scenarios"] if s["street"] == "river")
        game = PloNeuralGame(WeightedPloSubgame(scenario["board_cards"], scenario["outcomes"]))
    count = 0
    bundle = {}
    for line in (folder / "policies.jsonl").read_text().splitlines():
        entry = json.loads(line)
        key = (entry["variant"], entry["baseline"], entry["seed"], entry["iteration"])
        if key in bundle:
            raise ValueError(f"duplicate policy: {key}")
        bundle[key] = (json.dumps(entry["policy"], sort_keys=True, indent=2) + "\n").encode()
    for run in summary["runs"]:
        variant, baseline, seed = run["variant"], run["baseline"], run["seed"]
        if variant not in ("discounted", "predictive") or baseline not in ("learned", "zero") or type(seed) is not int:
            raise ValueError("invalid run identity")
        if fixture_path is not None and run["fixture_sha256"] != fixture["fixture_sha256"]:
            raise ValueError("fixture hash mismatch")
        points = run["checkpoints"]
        iterations = [p["iteration"] for p in points]
        if not iterations or iterations != sorted(set(iterations)):
            raise ValueError("checkpoints must be nonempty and ordered")
        if run["targets"] != first_targets(points, run["config"]["targets"]):
            raise ValueError("target results do not match checkpoints")
        for point in points:
            key = (variant, baseline, seed, point["iteration"])
            raw = bundle.pop(key)
            if hashlib.sha256(raw).hexdigest() != point["policy_sha256"]:
                raise ValueError(f"policy hash mismatch: {key}")
            quality = point["independent_check"]["sequence_form_exploitability"]
            normalized = point["pot_normalized_exploitability"]
            if not math.isfinite(quality) or not math.isfinite(normalized) or abs(
                    quality / run["initial_pot_units"] - normalized) > 1e-12:
                raise ValueError("invalid normalized exploitability")
            if game is not None:
                from research.strategy_interop.verify_neural_policies import verify

                actual = verify(game, json.loads(raw))["sequence_form_exploitability"]
                if abs(actual - quality) > 1e-6:
                    raise ValueError(f"certificate mismatch: {key}")
            count += 1
    if bundle:
        raise ValueError("unexpected policies in bundle")
    return count


def archive(source, destination):
    """Bundle the exact worker exports without changing their canonical hashes."""
    summary_bytes = (source / "summary.json").read_bytes()
    summary = json.loads(summary_bytes)
    lines = []
    for run in summary["runs"]:
        variant, baseline, seed = run["variant"], run["baseline"], run["seed"]
        for point in run["checkpoints"]:
            iteration = point["iteration"]
            raw = (source / f"{variant}-{baseline}-{seed}" / f"policy-{iteration}.json").read_bytes()
            if hashlib.sha256(raw).hexdigest() != point["policy_sha256"]:
                raise ValueError("worker policy hash mismatch")
            lines.append(json.dumps({"variant": variant, "baseline": baseline, "seed": seed,
                                     "iteration": iteration, "policy": json.loads(raw)}, sort_keys=True))
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "summary.json").write_bytes(summary_bytes)
    (destination / "policies.jsonl").write_text("\n".join(lines) + "\n")
    audit(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--certify-fixture", type=Path, help="recompute sequence-form and OpenSpiel checks")
    parser.add_argument("--archive-from", type=Path, help="archive a campaign output into the given folder")
    args = parser.parse_args()
    if args.archive_from is not None:
        archive(args.archive_from, args.folder)
    print(f"Verified {audit(args.folder, args.certify_fixture)} policies")


if __name__ == "__main__":
    main()
