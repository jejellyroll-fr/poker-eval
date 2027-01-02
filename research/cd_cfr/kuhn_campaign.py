"""Bounded Kuhn experiment using the native CD-CFR scheduling contract."""
import argparse
import ctypes as C
from fractions import Fraction as F
import hashlib
import itertools
import json
import math
from pathlib import Path
import platform
import shutil
import struct
import subprocess  # nosec B404
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.cd_cfr.native_library import load_library

KEYS = tuple((p, card, history) for p, histories in ((0, ("", "pb")), (1, ("p", "b")))
             for card in range(3) for history in histories)
DEALS = tuple(itertools.permutations(range(3), 2))
GAME_HASH = 0x4B55484E


class Snapshot(C.Structure):
    _fields_ = [(name, C.c_uint64) for name in ("game_hash", "strategy_hash", "policy_version")]


class Certificate(C.Structure):
    _fields_ = [("snapshot", Snapshot), ("kind", C.c_int), ("scope", C.c_int),
                ("gain_lower", C.c_double), ("gain_upper", C.c_double),
                ("confidence", C.c_double), ("simultaneous_valid", C.c_int)]


class Candidate(C.Structure):
    _fields_ = [("key", C.c_uint64), ("local_certificate", Certificate),
                ("predicted_gap_reduction", C.c_double), ("predicted_cost", C.c_double),
                ("visits", C.c_uint64), ("last_served_epoch", C.c_uint64)]


class Work(C.Structure):
    _fields_ = [("candidate_index", C.c_size_t), ("action", C.c_int),
                ("heuristic_priority", C.c_double), ("waited_epochs", C.c_uint64)]


class ScheduleConfig(C.Structure):
    _fields_ = [("cost_epsilon", C.c_double), ("minimum_visits", C.c_uint64),
                ("max_wait_epochs", C.c_uint64)]


class Best(C.Structure):
    _fields_ = [("initialized", C.c_int), ("snapshot", Snapshot), ("certificate", Certificate)]


def load_scheduler(path):
    lib = load_library(path)
    lib.pe_cd_cfr_schedule.argtypes = [C.POINTER(Candidate), C.c_size_t, C.POINTER(Snapshot),
                                       C.c_uint64, C.c_void_p, C.POINTER(Work), C.c_size_t, C.c_void_p]
    lib.pe_cd_cfr_best_snapshot_observe.argtypes = [C.POINTER(Best), C.POINTER(Snapshot),
                                                    C.POINTER(Certificate)]
    return lib


def snapshot_for(policy, version):
    raw = b"".join(struct.pack("!d", float(policy[key])) for key in KEYS)
    digest = int.from_bytes(hashlib.sha256(raw).digest()[:8], "big")
    return Snapshot(GAME_HASH, digest, version)


def certificate(snapshot, gain, scope):
    value = float(gain)
    lower = math.nextafter(value, -math.inf) if F.from_float(value) > gain else value
    upper = math.nextafter(value, math.inf) if F.from_float(value) < gain else value
    return Certificate(snapshot, 1, scope, lower, upper, 0, 0)


def payoff(cards, history):
    if history == "bp":
        return F(1)
    if history == "pbp":
        return F(-1)
    if history in ("pp", "bb", "pbb"):
        stake = 1 if history == "pp" else 2
        return F(stake if cards[0] > cards[1] else -stake)
    return None


def counterfactual(policy):
    """Full exact traversal for local regret and own-reach averaging weights."""
    regrets = {key: [F(0), F(0)] for key in KEYS}
    average = {key: F(0) for key in KEYS}

    def walk(cards, history, reach):
        terminal = payoff(cards, history)
        if terminal is not None:
            return terminal
        player = len(history) % 2
        key = (player, cards[player], history)
        bet = policy[key]
        probs = (1 - bet, bet)
        children = []
        for action, probability in zip("pb", probs):
            next_reach = list(reach)
            next_reach[player] *= probability
            children.append(walk(cards, history + action, next_reach))
        value = sum(p * v for p, v in zip(probs, children))
        sign = 1 if player == 0 else -1
        for i in range(2):
            regrets[key][i] += sign * reach[1 - player] * (children[i] - value) / 6
        average[key] += reach[player] / 6
        return value

    for cards in DEALS:
        walk(cards, "", (F(1), F(1)))
    return regrets, average


def global_gap(policy):
    """Independent exhaustive pure best responses over each player's six infosets."""
    def value(candidate):
        def walk(cards, history):
            terminal = payoff(cards, history)
            if terminal is not None:
                return terminal
            player = len(history) % 2
            bet = candidate[(player, cards[player], history)]
            return (1 - bet) * walk(cards, history + "p") + bet * walk(cards, history + "b")
        return sum((walk(cards, "") for cards in DEALS), F(0)) / 6

    gains = []
    for player in (0, 1):
        keys = [key for key in KEYS if key[0] == player]
        best = None
        for actions in itertools.product((F(0), F(1)), repeat=len(keys)):
            candidate = dict(policy)
            candidate.update(zip(keys, actions))
            result = value(candidate) * (1 if player == 0 else -1)
            best = result if best is None else max(best, result)
        gains.append(best)
    return sum(gains)


def run(lib, mode, rounds=200, batch=4, interval=10, time_budget=None, *,
        priority_model="local", minimum_visits=1, max_wait_epochs=32):
    if mode not in ("uniform", "scheduled", "stale") or not 1 <= batch <= len(KEYS):
        raise ValueError("invalid mode or batch")
    if rounds < 1 or interval < 1:
        raise ValueError("positive rounds and interval required")
    if priority_model not in ("local", "flat", "inverted"):
        raise ValueError("invalid priority model")
    if not (1 <= minimum_visits < 2**64 and 1 <= max_wait_epochs < 2**64):
        raise ValueError("invalid coverage configuration")
    config = ScheduleConfig(1e-12, minimum_visits, max_wait_epochs)
    if time_budget is not None and (not math.isfinite(time_budget) or time_budget <= 0):
        raise ValueError("time budget must be positive and finite")
    regrets = [[0., 0.] for _ in KEYS]
    averages = [[0., 0.] for _ in KEYS]
    visits, last = [0] * len(KEYS), [0] * len(KEYS)
    best_native = Best()
    best_policy, best_gap, best_snapshot = None, None, None
    previous = None
    checkpoints = []
    times = dict(traversal=0., scheduling=0., certification=0.)
    updates = recertifications = 0
    started = time.perf_counter()
    for iteration in range(1, rounds + 1):
        policy = {}
        for key, row in zip(KEYS, regrets):
            positive = [max(0., value) for value in row]
            total = sum(positive)
            policy[key] = F.from_float(positive[1] / total) if total else F(1, 2)
        snapshot = snapshot_for(policy, iteration)
        tick = time.perf_counter()
        delta, reach = counterfactual(policy)
        times["traversal"] += time.perf_counter() - tick
        for i, key in enumerate(KEYS):
            weight, bet = float(reach[key]), float(policy[key])
            averages[i][0] += weight * (1 - bet)
            averages[i][1] += weight * bet
        chosen = list(range(len(KEYS)))
        if mode != "uniform":
            tick = time.perf_counter()
            local = [max(delta[key]) for key in KEYS]
            fresh = [certificate(snapshot, gain, 0) for gain in local]
            evidence = previous if mode == "stale" and previous is not None else fresh

            def schedule(certs):
                scores = [float(local[i]) for i in range(len(KEYS))]
                if priority_model == "flat":
                    scores = [1.] * len(KEYS)
                elif priority_model == "inverted":
                    scores = [1. / (score + 1e-12) for score in scores]
                candidates = (Candidate * len(KEYS))(*[
                    Candidate(i + 1, certs[i], scores[i], 1., visits[i], last[i])
                    for i in range(len(KEYS))])
                work = (Work * len(KEYS))()
                count = lib.pe_cd_cfr_schedule(candidates, len(KEYS), C.byref(snapshot),
                                               iteration, C.byref(config), work, len(KEYS), None)
                if count != len(KEYS):
                    raise RuntimeError("native scheduler rejected candidates")
                return list(work)

            work = schedule(evidence)
            if any(item.action == 1 for item in work):
                recertifications += sum(item.action == 1 for item in work)
                work = schedule(fresh)
            if any(item.action != 0 for item in work):
                raise RuntimeError("fresh local evidence was rejected")
            chosen = [item.candidate_index for item in work[:batch]]
            previous = fresh
            times["scheduling"] += time.perf_counter() - tick
        for i in chosen:
            for a in range(2):
                regrets[i][a] += float(delta[KEYS[i]][a])
            visits[i] += 1
            last[i] = iteration
        updates += len(chosen)
        timed_out = time_budget is not None and time.perf_counter() - started >= time_budget
        if iteration % interval == 0 or iteration == rounds or timed_out:
            tick = time.perf_counter()
            frozen = {key: F.from_float(row[1] / sum(row)) if sum(row) else F(1, 2)
                      for key, row in zip(KEYS, averages)}
            gap = global_gap(frozen)
            frozen_id = snapshot_for(frozen, iteration)
            cert = certificate(frozen_id, gap, 1)
            accepted = lib.pe_cd_cfr_best_snapshot_observe(C.byref(best_native), C.byref(frozen_id),
                                                           C.byref(cert))
            if accepted < 0:
                raise RuntimeError("native best-snapshot tracker rejected certificate")
            if accepted:
                best_gap = gap
                best_policy = [{"player": p, "card": card, "history": history,
                                "bet_probability": str(frozen[(p, card, history)])}
                               for p, card, history in KEYS]
                best_snapshot = {"game_hash": frozen_id.game_hash,
                                 "strategy_hash": frozen_id.strategy_hash,
                                 "policy_version": frozen_id.policy_version}
            times["certification"] += time.perf_counter() - tick
            checkpoints.append({"iteration": iteration, "updates": updates,
                                "nashconv": str(gap), "seconds": time.perf_counter() - started})
        if timed_out:
            break
    targets = {}
    for target in (F(1, 10), F(1, 20), F(1, 50)):
        hit = next((p for p in checkpoints if F(p["nashconv"]) <= target), None)
        targets[str(target)] = {"first_checkpoint": hit, "censored": hit is None}
    return {"mode": mode, "rounds": rounds, "batch": batch, "updates": updates,
            "interval": interval, "priority_model": priority_model,
            "minimum_visits": minimum_visits, "max_wait_epochs": max_wait_epochs,
            "iterations_completed": iteration,
            "termination": "time_budget" if timed_out else "iteration_budget",
            "visits": visits, "recertifications": recertifications, "seconds": times,
            "total_seconds": time.perf_counter() - started,
            "checkpoints": checkpoints, "targets": targets,
            "best_nashconv": str(best_gap), "best_policy": best_policy,
            "best_snapshot": best_snapshot}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=200)
    parser.add_argument("--batch", type=int, default=4)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seconds", type=float, default=None,
                        help="cooperative per-run time limit before final certification")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    lib = load_scheduler(args.library)
    runs = [run(lib, mode, args.rounds, args.batch, time_budget=args.seconds)
            for _ in range(args.repeats) for mode in ("uniform", "scheduled", "stale")]
    try:
        import resource
        peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        peak_rss *= 1 if sys.platform == "darwin" else 1024
    except ImportError:
        peak_rss = None
    try:
        git = shutil.which("git")
        if not git:
            raise OSError("git unavailable")
        executable = str(Path(git).resolve(strict=True))
        revision = subprocess.check_output(  # nosec B603  # nosemgrep
            [executable, "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[2],
            text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        revision = None
    report = {"schema": "cd-cfr-kuhn-campaign/v1", "platform": platform.platform(),
              "python": sys.version, "source_revision": revision,
              "process_peak_rss_bytes": peak_rss,
              "library_sha256": hashlib.sha256(args.library.read_bytes()).hexdigest(),
              "scope": "exact Kuhn NashConv of average policy; heuristic selective updates",
              "runs": runs}
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
