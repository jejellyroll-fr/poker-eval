"""Verify saved selective PLO policies and campaign accounting without training."""
import argparse
from fractions import Fraction
import gzip
import hashlib
import json
import math
from pathlib import Path

from research.cd_cfr import plo_river_campaign as river
from research.cd_cfr import selective_plo as selective
from research.cd_cfr.replay_plo_certificates import MAX_REPORT_BYTES, verify_policy


def verify_run(game, run, params, *, allow_uncertainty=False):
    gap = verify_policy(game, run)
    rounds, iterations = params["rounds"], run["iterations"]
    if (type(rounds) is not int or rounds < 1 or type(iterations) is not int
            or not 1 <= iterations <= rounds or run["termination"] not in
            ("iteration_budget", "time_budget") or
            (run["termination"] == "iteration_budget" and iterations != rounds)):
        raise ValueError("invalid iteration budget")
    if run["termination"] == "time_budget" and params["seconds"] is None:
        raise ValueError("unexpected time termination")
    count = 4 * game["hands"]
    visits = run["visits"]
    if (len(visits) != count or any(type(v) is not int or not 0 <= v <= iterations
                                    for v in visits)):
        raise ValueError("invalid visitation counts")
    mode = run["mode"]
    batch = count if mode == "uniform" else params["batch"]
    modes = ("uniform", "selective", "uncertainty") if allow_uncertainty else ("uniform", "selective")
    if mode not in modes or type(batch) is not int or not 1 <= batch <= count:
        raise ValueError("invalid update mode or batch")
    if (sum(visits) != iterations * batch or type(run["updates"]) is not int
            or run["updates"] != sum(visits)):
        raise ValueError("update count mismatch")
    if mode == "uniform" and any(v != iterations for v in visits):
        raise ValueError("uniform coverage mismatch")
    expected_pairs = (len(game["pairs"]) * iterations if mode == "uniform" else
                      sum(len(pairs) for pairs in selective.index_pairs(game)) * iterations
                      if mode == "uncertainty" else
                      sum(v * len(pairs) for v, pairs in zip(visits, selective.index_pairs(game))))
    if type(run["pair_visits"]) is not int or run["pair_visits"] != expected_pairs:
        raise ValueError("pair visit count mismatch")
    points = run["checkpoints"]
    if not isinstance(points, list) or not points:
        raise ValueError("missing checkpoints")
    previous, seconds, values = 0, 0., []
    for point in points:
        iteration, elapsed = point["iteration"], point["seconds"]
        value = Fraction(point["nashconv"])
        if (type(iteration) is not int or not previous < iteration <= iterations
                or type(elapsed) not in (int, float) or not math.isfinite(elapsed)
                or elapsed < seconds or value < 0):
            raise ValueError("invalid checkpoint")
        previous, seconds = iteration, elapsed
        values.append(value)
    version = run["best_snapshot"]["policy_version"]
    if previous != iterations or min(values) != gap or not any(
            p["iteration"] == version and v == gap for p, v in zip(points, values)):
        raise ValueError("best checkpoint mismatch")
    total = run["total_seconds"]
    if type(total) not in (int, float) or not math.isfinite(total) or total < seconds:
        raise ValueError("invalid total time")
    targets = run["targets"]
    if set(targets) != set(map(str, river.TARGET_POT_FRACTIONS)):
        raise ValueError("target coverage mismatch")
    for fraction in river.TARGET_POT_FRACTIONS:
        threshold = Fraction(str(fraction)) * 2 * game["half"]
        first = next((p for p, v in zip(points, values) if v <= threshold), None)
        target = targets[str(fraction)]
        if (type(target.get("censored")) is not bool or target["censored"] != (first is None)
                or target.get("first_checkpoint") != first):
            raise ValueError("target checkpoint mismatch")
    return gap


def verify(report, spots_bytes):
    if report["schema"] != "cd-cfr-selective-plo/v1":
        raise ValueError("unsupported campaign schema")
    if hashlib.sha256(spots_bytes).hexdigest() != report["spots_sha256"]:
        raise ValueError("source spot hash mismatch")
    source, params = json.loads(spots_bytes)["spots"], report["parameters"]
    hands, repeats = params["hands"], params["repeats"]
    if type(hands) is not int or not 1 <= hands <= 128 or type(repeats) is not int or not 1 <= repeats <= 100:
        raise ValueError("unsupported replay dimensions")
    if len(report["spots"]) != len(source):
        raise ValueError("spot coverage mismatch")
    checked = 0
    for spot, record in zip(source, report["spots"]):
        game = river.fixture(spot, hands)
        if (record["spot"] != spot["id"] or record["game_hash"] != game["game_hash"] or
                json.dumps(record["identity"], sort_keys=True) != json.dumps(game["identity"], sort_keys=True)):
            raise ValueError("game identity mismatch")
        seen = set()
        for run in record["runs"]:
            key = (run["mode"], run["repeat"])
            if key in seen:
                raise ValueError("duplicate run")
            seen.add(key)
            verify_run(game, run, params)
            checked += 1
        if seen != {(mode, repeat) for mode in ("uniform", "selective") for repeat in range(repeats)}:
            raise ValueError("run coverage mismatch")
    if selective.summarize(report["spots"], repeats) != report["target_summary"]:
        raise ValueError("target summary mismatch")
    return {"verified_frozen_policies": checked, "spots": len(source),
            "scope": "saved policies and accounting; historical policies are not replayed"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    opener = gzip.open if args.report.suffix == ".gz" else open
    with opener(args.report, "rb") as stream:
        raw = stream.read(MAX_REPORT_BYTES + 1)
    if len(raw) > MAX_REPORT_BYTES:
        parser.error("report exceeds replay byte limit")
    print(json.dumps(verify(json.loads(raw), river.SPOTS.read_bytes()), indent=2))


if __name__ == "__main__":
    main()
