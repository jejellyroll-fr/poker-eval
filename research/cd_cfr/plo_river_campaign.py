"""Bounded certificate-driven allocation experiment on five PLO4 rivers."""

import argparse
import ctypes as C
from fractions import Fraction as F
import hashlib
import json
import random
from pathlib import Path
import struct
import time

from research.cd_cfr.kuhn_campaign import (
    Best, Candidate, Snapshot, Work, certificate, load_scheduler,
)
from research.sequence_form.plo_reference import DECK, omaha_high_rank

ROOT = Path(__file__).resolve().parents[2]
SPOTS = ROOT / "benchmarks/baseline/pe_plo4_time_to_target_spots.json"


def digest64(data):
    return int.from_bytes(hashlib.sha256(data).digest()[:8], "big")


def fixture(spot, hands=8):
    """Reproducible weighted private ranges, conditioned on card compatibility."""
    board = tuple(spot["board"][i:i + 2] for i in range(0, 10, 2))
    deck = [card for card in DECK if card not in board]
    # Deterministic research sampling, not security-sensitive randomness.
    rng = random.Random(284 + int.from_bytes(hashlib.sha256(spot["id"].encode()).digest()[:4], "big"))  # nosec B311 # nosemgrep
    ranges = []
    for _ in range(2):
        seen = set()
        while len(seen) < hands:
            seen.add(tuple(sorted(rng.sample(deck, 4))))
        ranges.append(sorted(seen))
    weights = [[rng.randint(1, 3) for _ in side] for side in ranges]
    ranks = [[omaha_high_rank(hand, board) for hand in side] for side in ranges]
    pairs = []
    for i, a in enumerate(ranges[0]):
        for j, b in enumerate(ranges[1]):
            if set(a).isdisjoint(b):
                sign = (ranks[0][i] > ranks[1][j]) - (ranks[0][i] < ranks[1][j])
                pairs.append((i, j, weights[0][i] * weights[1][j], sign))
    mass = sum(w for _, _, w, _ in pairs)
    if not mass:
        raise ValueError("no compatible private deals")
    # Half-chip units keep all terminal values integral.
    pot, bet = F(str(spot["pot"])), F(str(spot["bet_size"]))
    identity = dict(board=board, ranges=ranges, weights=weights, pot=str(pot),
                    bet=str(bet), tree="check-bet-fold-call-v1")
    game_hash = digest64(json.dumps(identity, sort_keys=True).encode())
    return dict(identity=identity, game_hash=game_hash, pairs=pairs, mass=mass,
                hands=hands, half=pot / 2, bet=bet)


def snapshot(game, policy, version):
    raw = b"".join(struct.pack("!d", float(p)) for p in policy)
    return Snapshot(game["game_hash"], digest64(raw), version)


def traversal(game, policy, exact=False):
    """Full traversal. Rows x,y,z,w are bet, bet, call, call probabilities."""
    n = game["hands"]
    delta = [F(0) if exact else 0.] * (4 * n)
    half, bet = (game["half"], game["bet"]) if exact else (float(game["half"]), float(game["bet"]))
    for i, j, weight, sign in game["pairs"]:
        q = F(weight, game["mass"]) if exact else weight / game["mass"]
        x, y, z, w = policy[i], policy[n + j], policy[2 * n + i], policy[3 * n + j]
        show, called = sign * half, sign * (half + bet)
        root_bet = (1 - w) * half + w * called
        after_bet = (1 - z) * -half + z * called
        check = (1 - y) * show + y * after_bet
        delta[i] += q * (root_bet - check)
        delta[n + j] += q * (1 - x) * (show - after_bet)
        delta[2 * n + i] += q * y * (called + half)
        delta[3 * n + j] += q * x * (half - called)
    return delta


def pair_incidence(game):
    """Index compatible deals by the four information sets they visit."""
    n = game["hands"]
    rows = [[] for _ in range(4 * n)]
    for pair in game["pairs"]:
        i, j, _, _ = pair
        for k in (i, n + j, 2 * n + i, 3 * n + j):
            rows[k].append(pair)
    return rows


def selected_traversal(game, policy, chosen, incidence):
    """Compute only the selected counterfactual regret differences."""
    n = game["hands"]
    if len(set(chosen)) != len(chosen) or any(type(k) is not int or not 0 <= k < 4*n for k in chosen):
        raise ValueError("invalid selected information sets")
    half, bet = float(game["half"]), float(game["bet"])
    result = {}
    for k in chosen:
        value = 0.
        for i, j, weight, sign in incidence[k]:
            q = weight / game["mass"]
            x, y, z, w = policy[i], policy[n+j], policy[2*n+i], policy[3*n+j]
            show, called = sign * half, sign * (half + bet)
            if k < n:
                action = (1-w)*half + w*called - ((1-y)*show + y*((1-z)*-half + z*called))
            elif k < 2*n:
                action = (1-x) * (show - ((1-z)*-half + z*called))
            elif k < 3*n:
                action = y * (called + half)
            else:
                action = x * (half - called)
            value += q * action
        result[k] = value
    return result


def exact_gap(game, policy):
    """Independent rational best responses, maximizing at each information set."""
    n = game["hands"]
    half, bet = game["half"], game["bet"]
    p = [F(v) for v in policy]
    # Aggregate action values across indistinguishable opponent hands.
    root = [[F(0), F(0)] for _ in range(n)]
    second = [[F(0), F(0)] for _ in range(n)]
    response = [[F(0), F(0)] for _ in range(n)]
    value = F(0)
    for i, j, weight, sign in game["pairs"]:
        q = F(weight, game["mass"])
        x, y, z, w = p[i], p[n + j], p[2 * n + i], p[3 * n + j]
        show, called = sign * half, sign * (half + bet)
        bet_value = (1 - w) * half + w * called
        bet_after_check = (1 - z) * -half + z * called
        check_value = (1 - y) * show + y * bet_after_check
        value += q * ((1 - x) * check_value + x * bet_value)
        root[i][0] += q * check_value
        root[i][1] += q * bet_value
        second[j][0] -= q * ((1 - x) * show)
        second[j][1] -= q * ((1 - x) * bet_after_check)
        response[j][0] -= q * x * half
        response[j][1] -= q * x * called
    # Player 0 can change both root and the later decision. Recompute the
    # root's check value with the best later action before taking the max.
    best_later = [[F(0), F(0)] for _ in range(n)]
    for i, j, weight, sign in game["pairs"]:
        q = F(weight, game["mass"])
        y = p[n + j]
        best_later[i][0] += q * y * -half
        best_later[i][1] += q * y * sign * (half + bet)
    # The check branch must use one consistent later action per private hand.
    check_best = [F(0)] * n
    for i, j, weight, sign in game["pairs"]:
        check_best[i] += F(weight, game["mass"]) * (1 - p[n + j]) * sign * half
    br0 = sum(max(check_best[i] + max(best_later[i]), root[i][1]) for i in range(n))
    br1 = sum(max(second[j]) + max(response[j]) for j in range(n))
    return max(F(0), br0 - value) + max(F(0), br1 + value)


class Config(C.Structure):
    _fields_ = [("cost_epsilon", C.c_double), ("minimum_visits", C.c_uint64),
                ("max_wait_epochs", C.c_uint64)]


MODES = ("uniform", "scheduled", "stale", "unit_cost", "long_wait", "sparse_cert",
         "misleading")
TARGET_POT_FRACTIONS = (0.05, 0.02, 0.01)
MINIMUM_TIME_IMPROVEMENT = 0.20


def run(lib, game, mode, rounds=80, batch=8, interval=20, time_budget=None):
    if mode not in MODES or rounds < 1 or interval < 1:
        raise ValueError("invalid mode or horizon")
    if time_budget is not None and (not 0 < time_budget < float("inf")):
        raise ValueError("invalid time budget")
    n = game["hands"]
    count = 4 * n
    if not 1 <= batch <= count:
        raise ValueError("invalid batch")
    started = time.perf_counter()
    regrets = [[0., 0.] for _ in range(count)]
    averages = [[0., 0.] for _ in range(count)]
    visits, last = [0] * count, [0] * count
    costs = [1.] * count
    for i, j, _, _ in game["pairs"]:
        costs[i] += 1
        costs[n + j] += 1
        costs[2 * n + i] += 1
        costs[3 * n + j] += 1
    if mode == "unit_cost":
        costs = [1.] * count
    incidence = pair_incidence(game) if mode != "uniform" else None
    config = Config(1e-12, 1, 2**63 if mode == "long_wait" else 8)
    best = Best()
    best_policy = best_gap = best_id = None
    previous = None
    checkpoints = []
    times = dict(preprocessing=time.perf_counter() - started, traversal=0., averaging=0.,
                 scheduling=0., certification=0.)
    updates = recertifications = 0
    update_pair_terms = local_certificate_pair_terms = 0
    timed_out = False
    for iteration in range(1, rounds + 1):
        policy = []
        for row in regrets:
            a, b = (max(0., v) for v in row)
            policy.append(b / (a + b) if a + b else 0.5)
        sid = snapshot(game, policy, iteration)
        tick = time.perf_counter()
        # Average every iteration with own reach, including unscheduled infosets.
        for k, p in enumerate(policy):
            reach = 1 - policy[k - 2 * n] if 2 * n <= k < 3 * n else 1.
            averages[k][0] += reach * (1 - p)
            averages[k][1] += reach * p
        times["averaging"] += time.perf_counter() - tick
        chosen = list(range(count))
        if mode != "uniform":
            tick = time.perf_counter()
            rational_policy = list(map(F, policy))
            exact_delta = traversal(game, rational_policy, exact=True)
            local_certificate_pair_terms += 4 * len(game["pairs"])
            gains = [max(F(0), (1 - p) * d, -p * d)
                     for p, d in zip(rational_policy, exact_delta)]
            local = list(map(float, gains))
            fresh = [certificate(sid, v, 0) for v in gains]
            evidence = previous if mode == "stale" and previous is not None else fresh

            def schedule(certs):
                estimates = ([1. / (1. + v) for v in local]
                             if mode == "misleading" else local)
                candidates = (Candidate * count)(*[
                    Candidate(k + 1, certs[k], estimates[k], costs[k], visits[k], last[k])
                    for k in range(count)])
                work = (Work * count)()
                size = lib.pe_cd_cfr_schedule(candidates, count, C.byref(sid), iteration,
                                              C.byref(config), work, count, None)
                if size != count:
                    raise RuntimeError("scheduler rejected candidates")
                return list(work)

            work = schedule(evidence)
            if any(item.action == 1 for item in work):
                recertifications += sum(item.action == 1 for item in work)
                work = schedule(fresh)
            if any(item.action != 0 for item in work):
                raise RuntimeError("fresh evidence rejected")
            chosen = [item.candidate_index for item in work[:batch]]
            previous = fresh
            times["scheduling"] += time.perf_counter() - tick
        tick = time.perf_counter()
        if mode == "uniform":
            delta = traversal(game, policy)
            update_pair_terms += 4 * len(game["pairs"])
        else:
            delta = selected_traversal(game, policy, chosen, incidence)
            update_pair_terms += sum(len(incidence[k]) for k in chosen)
        times["traversal"] += time.perf_counter() - tick
        for k in chosen:
            p, d = policy[k], delta[k]
            regrets[k][0] -= p * d
            regrets[k][1] += (1 - p) * d
            visits[k] += 1
            last[k] = iteration
        updates += len(chosen)
        timed_out = time_budget is not None and time.perf_counter() - started >= time_budget
        cert_interval = interval * 2 if mode == "sparse_cert" else interval
        if iteration % cert_interval == 0 or iteration == rounds or timed_out:
            tick = time.perf_counter()
            frozen = [row[1] / sum(row) if sum(row) else 0.5 for row in averages]
            gap = exact_gap(game, frozen)
            fid = snapshot(game, frozen, iteration)
            cert = certificate(fid, gap, 1)
            accepted = lib.pe_cd_cfr_best_snapshot_observe(C.byref(best), C.byref(fid),
                                                          C.byref(cert))
            if accepted < 0:
                raise RuntimeError("best snapshot rejected")
            if accepted:
                best_policy, best_gap = frozen[:], gap
                best_id = dict(game_hash=fid.game_hash, strategy_hash=fid.strategy_hash,
                               policy_version=fid.policy_version)
            times["certification"] += time.perf_counter() - tick
            checkpoints.append(dict(iteration=iteration, updates=updates, nashconv=str(gap),
                                    seconds=time.perf_counter() - started))
        if timed_out:
            break
    targets = {}
    pot = 2 * game["half"]
    for fraction in TARGET_POT_FRACTIONS:
        hit = next((point for point in checkpoints
                    if F(point["nashconv"]) <= F(str(fraction)) * pot), None)
        targets[str(fraction)] = dict(first_checkpoint=hit, censored=hit is None)
    return dict(mode=mode, iterations=iteration, updates=updates, visits=visits,
                update_pair_terms=update_pair_terms,
                local_certificate_pair_terms=local_certificate_pair_terms,
                recertifications=recertifications, seconds=times,
                total_seconds=time.perf_counter() - started,
                termination="time_budget" if timed_out else "iteration_budget",
                checkpoints=checkpoints, targets=targets, best_nashconv=str(best_gap),
                best_policy=best_policy, best_snapshot=best_id)


def summarize(results):
    """Compare only complete paired target observations, without interpolation."""
    import statistics
    summary = {}
    for target in map(str, TARGET_POT_FRACTIONS):
        pairs = []
        censored = 0
        for spot in results:
            runs = {(r["repeat"], r["mode"]): r for r in spot["runs"]}
            for repeat in sorted({r["repeat"] for r in spot["runs"]}):
                a = runs[repeat, "uniform"]["targets"][target]["first_checkpoint"]
                b = runs[repeat, "scheduled"]["targets"][target]["first_checkpoint"]
                if a is None or b is None:
                    censored += 1
                else:
                    pairs.append(a["seconds"] / b["seconds"])
        speedup = statistics.median(pairs) if pairs else None
        summary[target] = dict(paired_observations=len(pairs), censored_pairs=censored,
                               median_paired_speedup=speedup,
                               provisional_time_gate_passed=bool(
                                   pairs and not censored and
                                   speedup >= 1 / (1 - MINIMUM_TIME_IMPROVEMENT)))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--hands", type=int, default=8)
    parser.add_argument("--rounds", type=int, default=80)
    parser.add_argument("--batch", type=int, default=8)
    parser.add_argument("--interval", type=int, default=20)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--seconds", type=float)
    args = parser.parse_args()
    if args.hands < 1 or args.repeats < 1:
        parser.error("hands and repeats must be positive")
    lib = load_scheduler(args.library)
    spots = json.loads(SPOTS.read_text())["spots"]
    results = []
    for spot in spots:
        game = fixture(spot, args.hands)
        runs = []
        for repeat in range(args.repeats):
            # Rotate order to reduce systematic warm-up effects.
            order = MODES[repeat % len(MODES):] + MODES[:repeat % len(MODES)]
            for mode in order:
                result = run(lib, game, mode, args.rounds, args.batch, args.interval, args.seconds)
                result["repeat"] = repeat
                runs.append(result)
        results.append(dict(spot=spot["id"], identity=game["identity"],
                            game_hash=game["game_hash"], compatible_pairs=len(game["pairs"]),
                            runs=runs))
    import platform
    import sys
    try:
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        rss *= 1 if sys.platform == "darwin" else 1024
    except ImportError:
        rss = None
    report = dict(schema="pe-cd-cfr-plo-river/v2", parameters={
        k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()
        if k not in ("output", "library")}, platform=platform.platform(),
        python=platform.python_version(), peak_process_rss_bytes=rss,
        library_sha256=hashlib.sha256(args.library.read_bytes()).hexdigest(),
        runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        source_spots_sha256=hashlib.sha256(SPOTS.read_bytes()).hexdigest(),
        traversal_scope="selected update rows; local certificate computation still traverses all pairs",
        provisional_minimum_time_improvement=MINIMUM_TIME_IMPROVEMENT,
        target_summary=summarize(results), spots=results)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
