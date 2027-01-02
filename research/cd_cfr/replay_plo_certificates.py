"""Replay frozen CD-CFR PLO river policies from a recorded campaign."""
import argparse
from fractions import Fraction
import gzip
import hashlib
import json
import math
from pathlib import Path

from research.cd_cfr import plo_river_campaign as campaign
from research.cd_cfr.response_oracle import best_response_gap

MAX_REPORT_BYTES = 64 * 1024 * 1024


def verify_checkpoint_metadata(game, run, gap, version):
    """Check internal consistency of claims without certifying historical policies."""
    iterations = run["iterations"]
    if type(iterations) is not int or iterations < 1:
        raise ValueError("invalid iteration budget")
    checkpoints = run["checkpoints"]
    if not isinstance(checkpoints, list) or not checkpoints:
        raise ValueError("missing checkpoints")
    previous, previous_time, previous_updates = 0, 0., 0
    values = []
    for point in checkpoints:
        iteration, elapsed, updates = point["iteration"], point["seconds"], point["updates"]
        if (type(iteration) is not int or not previous < iteration <= iterations
                or type(updates) is not int or updates < previous_updates
                or type(elapsed) not in (int, float) or not math.isfinite(elapsed)
                or elapsed < previous_time):
            raise ValueError("invalid checkpoint ordering or counters")
        try:
            value = Fraction(point["nashconv"])
        except (ValueError, TypeError, ZeroDivisionError, OverflowError) as error:
            raise ValueError("invalid checkpoint gap") from error
        if value < 0:
            raise ValueError("negative checkpoint gap")
        values.append(value)
        previous, previous_time, previous_updates = iteration, elapsed, updates
    if previous != iterations or min(values) != gap or not any(
            point["iteration"] == version and value == gap
            for point, value in zip(checkpoints, values)):
        raise ValueError("best checkpoint mismatch")
    total_updates, total_seconds = run["updates"], run["total_seconds"]
    if (type(total_updates) is not int or total_updates != previous_updates
            or type(total_seconds) not in (int, float) or not math.isfinite(total_seconds)
            or total_seconds < previous_time or run["termination"] not in ("time_budget", "iteration_budget")):
        raise ValueError("checkpoint totals or termination mismatch")
    targets = run["targets"]
    if set(targets) != set(map(str, campaign.TARGET_POT_FRACTIONS)):
        raise ValueError("target coverage mismatch")
    for fraction in campaign.TARGET_POT_FRACTIONS:
        threshold = Fraction(str(fraction)) * 2 * game["half"]
        first = next((point for point, value in zip(checkpoints, values)
                      if value <= threshold), None)
        target = targets[str(fraction)]
        if (not isinstance(target, dict) or type(target.get("censored")) is not bool or
                target["censored"] != (first is None) or
                target.get("first_checkpoint") != first):
            raise ValueError("target checkpoint mismatch")


def verify_policy(game, run):
    policy = run["best_policy"]
    if (len(policy) != 4 * game["hands"] or
            any(type(p) not in (int, float) or not math.isfinite(p) or not 0 <= p <= 1
                for p in policy)):
        raise ValueError("invalid or incomplete policy")
    saved = run["best_snapshot"]
    version = saved["policy_version"]
    if type(version) is not int or not 1 <= version <= run["iterations"]:
        raise ValueError("invalid policy version")
    actual = campaign.snapshot(game, policy, version)
    if (saved["game_hash"] != actual.game_hash or
            saved["strategy_hash"] != actual.strategy_hash):
        raise ValueError("snapshot identity mismatch")
    gap = best_response_gap(game, policy)
    if gap != Fraction(run["best_nashconv"]):
        raise ValueError("frozen policy certificate mismatch")
    return gap


def verify_run(game, run):
    gap = verify_policy(game, run)
    verify_checkpoint_metadata(game, run, gap, run["best_snapshot"]["policy_version"])
    return gap


def verify(report, spots_bytes):
    if report["schema"] not in ("pe-cd-cfr-plo-river/v1", "pe-cd-cfr-plo-river/v2"):
        raise ValueError("unsupported campaign schema")
    if hashlib.sha256(spots_bytes).hexdigest() != report["source_spots_sha256"]:
        raise ValueError("source spot hash mismatch")
    source = json.loads(spots_bytes)["spots"]
    hands = report["parameters"]["hands"]
    if type(hands) is not int or not 1 <= hands <= 128:
        raise ValueError("unsupported replay size")
    repeats = report["parameters"]["repeats"]
    if type(repeats) is not int or not 1 <= repeats <= 100:
        raise ValueError("unsupported repeat count")
    records = report["spots"]
    if len(records) != len(source):
        raise ValueError("spot coverage mismatch")
    checked = 0
    for spot, record in zip(source, records):
        game = campaign.fixture(spot, hands)
        if (record["spot"] != spot["id"] or record["game_hash"] != game["game_hash"]
                or json.dumps(record["identity"], sort_keys=True) != json.dumps(game["identity"], sort_keys=True)
                or record["compatible_pairs"] != len(game["pairs"])):
            raise ValueError("game identity mismatch")
        seen = set()
        for run in record["runs"]:
            key = (run["mode"], run["repeat"])
            if key in seen:
                raise ValueError("duplicate run")
            seen.add(key)
            rounds = report["parameters"]["rounds"]
            if (type(rounds) is not int or rounds < 1 or run["iterations"] > rounds
                    or (run["termination"] == "iteration_budget" and run["iterations"] != rounds)):
                raise ValueError("run exceeds or contradicts campaign round limit")
            verify_run(game, run)
            checked += 1
        expected = {(mode, repeat) for mode in campaign.MODES
                    for repeat in range(repeats)}
        if seen != expected:
            raise ValueError("run coverage mismatch")
    return {"verified_frozen_policies": checked, "spots": len(records),
            "scope": "exact rational BR of saved best policies only",
            "historical_checkpoints_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    opener = gzip.open if args.report.suffix == ".gz" else open
    with opener(args.report, "rb") as stream:
        raw = stream.read(MAX_REPORT_BYTES + 1)
    if len(raw) > MAX_REPORT_BYTES:
        parser.error("report exceeds replay byte limit")
    result = verify(json.loads(raw), campaign.SPOTS.read_bytes())
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
