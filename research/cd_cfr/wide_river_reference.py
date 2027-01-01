"""Bounded weighted PLO5/6 river solve and independent BR reference (#285)."""
import argparse
from fractions import Fraction
import hashlib
import json
import math
import platform
import random
import resource
import subprocess  # nosec B404
import sys
import time

from research.cd_cfr.plo_river_campaign import SPOTS, exact_gap, traversal
from research.sequence_form.plo_reference import DECK, omaha_high_rank


def fixture(spot, holes, hands):
    if holes not in (4, 5, 6) or type(hands) is not int or not 1 <= hands <= 64:
        raise ValueError("unsupported bounded fixture")
    if len(spot["board"]) != 10:
        raise ValueError("invalid board")
    board = tuple(spot["board"][i:i+2] for i in range(0, 10, 2))
    if len(set(board)) != 5 or any(c not in DECK for c in board):
        raise ValueError("invalid board")
    deck = [c for c in DECK if c not in board]
    seed = int.from_bytes(hashlib.sha256((spot["id"] + str(holes)).encode()).digest()[:8], "big")
    rng = random.Random(seed)  # nosec B311
    ranges, weights, ranks = [], [], []
    for seat in (0, 1):
        seen = set()
        while len(seen) < hands:
            seen.add(tuple(sorted(rng.sample(deck, holes))))
        side = sorted(seen)
        ranges.append(side)
        weights.append([rng.randint(1, 7) for _ in side])
        ranks.append([omaha_high_rank(hand, board) for hand in side])
    pairs = []
    for i, a in enumerate(ranges[0]):
        for j, b in enumerate(ranges[1]):
            if set(a).isdisjoint(b):
                sign = (ranks[0][i] > ranks[1][j]) - (ranks[0][i] < ranks[1][j])
                pairs.append((i, j, weights[0][i]*weights[1][j], sign))
    if not pairs:
        raise ValueError("empty legal support")
    identity = {"board": board, "holes": holes, "ranges": ranges, "weights": weights,
                "pot": str(spot["pot"]), "bet": str(spot["bet_size"]), "tree": "check-bet-fold-call-v1"}
    return {"identity": identity, "game_hash": hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest(),
            "hands": hands, "pairs": pairs, "mass": sum(p[2] for p in pairs),
            "half": Fraction(str(spot["pot"]))/2, "bet": Fraction(str(spot["bet_size"]))}


def solve(game, rounds):
    if type(rounds) is not int or not 1 <= rounds <= 1000:
        raise ValueError("invalid rounds")
    n = game["hands"]
    signed = [[0., 0.] for _ in range(4*n)]
    average = [[0., 0.] for _ in signed]
    for _ in range(rounds):
        p = [.5] * len(signed)
        for k, (a, b) in enumerate(signed):
            a, b = max(0., a), max(0., b)
            p[k] = b/(a+b) if a+b else .5
        delta = traversal(game, p)
        for k, prob in enumerate(p):
            reach = 1-p[k-2*n] if 2*n <= k < 3*n else 1.
            average[k][0] += reach*(1-prob)
            average[k][1] += reach*prob
            signed[k][0] -= prob*delta[k]
            signed[k][1] += (1-prob)*delta[k]
    return [b/(a+b) if a+b else .5 for a, b in average]


def policy_artifact(game, policy):
    body = {"game_sha256": game["game_hash"], "probabilities": policy}
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return {"body": body, "sha256": hashlib.sha256(encoded).hexdigest()}


def verify(game, artifact):
    body = artifact["body"]
    expected = policy_artifact(game, body["probabilities"])
    p = body["probabilities"]
    if (artifact != expected or len(p) != 4*game["hands"] or
            any(type(x) not in (int, float) or not math.isfinite(x) or not 0 <= x <= 1 for x in p)):
        raise ValueError("invalid frozen policy identity or probabilities")
    return exact_gap(game, p)


def measure(spot, holes, hands, rounds):
    tick = time.perf_counter()
    game = fixture(spot, holes, hands)
    setup = time.perf_counter()-tick
    tick = time.perf_counter()
    artifact = policy_artifact(game, solve(game, rounds))
    solve_seconds = time.perf_counter()-tick
    tick = time.perf_counter()
    gap = verify(game, json.loads(json.dumps(artifact, allow_nan=False)))
    verify_seconds = time.perf_counter()-tick
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {"spot": spot["id"], "holes": holes, "hands_per_seat": hands, "rounds": rounds,
            "game_sha256": game["game_hash"], "compatible_pairs": len(game["pairs"]),
            "policy_sha256": artifact["sha256"], "policy_artifact": artifact,
            "pair_density": len(game["pairs"])/(hands*hands), "nashconv": float(gap),
            "target": float(game["half"]*2)*.01, "target_reached": gap <= game["half"]*2/100,
            "seconds": {"setup_and_ranks": setup, "solve": solve_seconds, "verify": verify_seconds},
            "process_peak_rss_bytes": rss if sys.platform == "darwin" else rss*1024}


def verify_report(report, spots, expected_cases=None):
    if report.get("schema") != "wide-river-reference/v1":
        raise ValueError("invalid report schema")
    rows = report.get("cases")
    if not isinstance(rows, list) or not rows:
        raise ValueError("empty report cases")
    if expected_cases is None:
        expected_cases = {(spot["id"], holes, hands) for spot in (spots[0], spots[2])
                          for holes in (5, 6) for hands in (4, 8, 16, 32)}
    seen = set()
    for row in rows:
        key = (row["spot"], row["holes"], row["hands_per_seat"])
        if (type(row["holes"]) is not int or type(row["hands_per_seat"]) is not int or
                key not in expected_cases or key in seen):
            raise ValueError("unexpected or duplicate report case")
        seen.add(key)
        spot = next((s for s in spots if s["id"] == row["spot"]), None)
        if spot is None:
            raise ValueError("unknown report spot")
        game = fixture(spot, row["holes"], row["hands_per_seat"])
        gap = verify(game, row["policy_artifact"])
        target = game["half"] * 2 / 100
        if (game["game_hash"] != row["game_sha256"] or
                row["policy_artifact"]["sha256"] != row["policy_sha256"] or
                row["compatible_pairs"] != len(game["pairs"]) or
                not math.isclose(float(gap), row["nashconv"], rel_tol=1e-12, abs_tol=1e-12) or
                not math.isclose(float(target), row["target"], rel_tol=1e-12, abs_tol=1e-12) or
                type(row["target_reached"]) is not bool or row["target_reached"] != (gap <= target)):
            raise ValueError("report certificate mismatch")
    if seen != set(expected_cases):
        raise ValueError("incomplete report cases")
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=50)
    parser.add_argument("--verify-report", help="rebuild fixtures and verify frozen policies in a report")
    parser.add_argument("--worker", nargs=3, metavar=("SPOT", "HOLES", "HANDS"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    spots = json.loads(SPOTS.read_text())["spots"]
    if args.verify_report:
        with open(args.verify_report) as file:
            report = json.load(file)
        print(json.dumps({"verified_cases": verify_report(report, spots)}))
        return
    if args.worker:
        name, holes, hands = args.worker
        spot = next(s for s in spots if s["id"] == name)
        print(json.dumps(measure(spot, int(holes), int(hands), args.rounds), allow_nan=False))
        return
    rows = []
    for spot in (spots[0], spots[2]):
        for holes in (5, 6):
            for hands in (4, 8, 16, 32):
                # nosemgrep
                p = subprocess.run([sys.executable, "-m", "research.cd_cfr.wide_river_reference",
                    "--worker", spot["id"], str(holes), str(hands), "--rounds", str(args.rounds)],
                    capture_output=True, text=True, check=True)  # nosec B603
                rows.append(json.loads(p.stdout))
    print(json.dumps({"schema": "wide-river-reference/v1", "platform": platform.platform(),
                      "python": platform.python_version(),
                      "scope": "bounded weighted high-only river; Python reference", "cases": rows},
                     indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
