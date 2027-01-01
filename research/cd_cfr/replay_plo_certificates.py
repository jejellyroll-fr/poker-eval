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


def verify_run(game, run):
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
    checkpoints = run["checkpoints"]
    if not checkpoints or min(Fraction(c["nashconv"]) for c in checkpoints) != gap:
        raise ValueError("best checkpoint mismatch")
    if not any(c["iteration"] == version and Fraction(c["nashconv"]) == gap
               for c in checkpoints):
        raise ValueError("snapshot version missing from checkpoints")
    return gap


def verify(report, spots_bytes):
    if report["schema"] != "pe-cd-cfr-plo-river/v1":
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
