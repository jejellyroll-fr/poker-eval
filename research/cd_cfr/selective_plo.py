"""Selective counterfactual updates on bounded PLO4 river games.

CD-CFR priority uses the last observed local gain as a heuristic. The scheduler
receives a conservative current local interval, and global quality is measured
by an independent rational best-response oracle.
"""
import argparse
import ctypes as C
from fractions import Fraction as F
import gzip
import hashlib
import json
import math
from pathlib import Path
import platform
import statistics
import time

from . import plo_river_campaign as river
from .kuhn_campaign import Best, Candidate, Certificate, ScheduleConfig, Work, certificate, load_scheduler
from .response_oracle import best_response_gap
from .uncertainty_priority import GapPriority


def index_pairs(game):
    n = game["hands"]
    index = [[] for _ in range(4 * n)]
    for pair in game["pairs"]:
        i, j, _, _ = pair
        for key in (i, n + j, 2 * n + i, 3 * n + j):
            index[key].append(pair)
    return index


def selected_delta(game, policy, index, keys):
    """Compute only requested counterfactual action differences."""
    n = game["hands"]
    if len(set(keys)) != len(keys) or any(type(k) is not int or not 0 <= k < 4 * n for k in keys):
        raise ValueError("invalid information sets")
    half, bet = float(game["half"]), float(game["bet"])
    result = {}
    for key in keys:
        total = 0.
        block, hand = divmod(key, n)
        for i, j, weight, sign in index[key]:
            q = weight / game["mass"]
            x, y, z, w = policy[i], policy[n + j], policy[2 * n + i], policy[3 * n + j]
            show, called = sign * half, sign * (half + bet)
            if block == 0:
                value = ((1 - w) * half + w * called) - ((1 - y) * show + y * ((1 - z) * -half + z * called))
            elif block == 1:
                value = (1 - x) * (show - ((1 - z) * -half + z * called))
            elif block == 2:
                value = y * (called + half)
            else:
                value = x * (half - called)
            total += q * value
        result[key] = total
    return result


def service_wait_bound(count, batch, minimum_visits, overdue_threshold):
    """Conservative round bound for current local certificates and fixed capacity.

    Initial coverage can consume up to ceil(count * minimum_visits / batch)
    rounds. Thereafter overdue items are served oldest first, at most count
    items ahead of any one item. The threshold alone is not a service bound.
    """
    if any(type(x) is not int or x < 1 for x in (count, batch, minimum_visits, overdue_threshold)) or batch > count:
        raise ValueError("invalid service bound configuration")
    coverage_rounds = (count * minimum_visits + batch - 1) // batch
    overdue_rounds = (count + batch - 1) // batch
    return coverage_rounds + overdue_threshold + overdue_rounds


def run(lib, game, mode, rounds=80, batch=8, interval=20, seconds=None, *,
        priority_model="observed", cost_model="pairs", minimum_visits=1,
        max_wait_epochs=8, stale_evidence=False):
    if mode not in ("uniform", "selective", "uncertainty") or min(rounds, batch, interval) < 1:
        raise ValueError("invalid run configuration")
    if seconds is not None and (not math.isfinite(seconds) or seconds <= 0):
        raise ValueError("invalid time budget")
    if (priority_model not in ("observed", "flat", "inverted") or cost_model not in ("pairs", "unit")
            or type(minimum_visits) is not int or not 1 <= minimum_visits < 2**64
            or type(max_wait_epochs) is not int or not 1 <= max_wait_epochs < 2**64
            or type(stale_evidence) is not bool):
        raise ValueError("invalid scheduling configuration")
    if mode != "selective" and (priority_model != "observed" or cost_model != "pairs" or
                              minimum_visits != 1 or max_wait_epochs != 8 or stale_evidence):
        raise ValueError("CD-CFR scheduling ablations require selective mode")
    n = game["hands"]
    count = 4 * n
    if batch > count:
        raise ValueError("batch exceeds information sets")
    start = time.perf_counter()
    index = index_pairs(game) if mode != "uniform" else None
    costs = None
    if index is not None:
        costs = [1. + len(pairs) for pairs in index] if cost_model == "pairs" else [1.] * count
    # Every action payoff lies in [-(half+bet), half+bet]. A local
    # counterfactual gain cannot exceed their difference, since total reach
    # excluding the acting player is at most one.
    bound = 2 * (game["half"] + game["bet"])
    if bound <= 0:
        raise ValueError("invalid payoff range")
    upper = float(bound)
    if F.from_float(upper) < bound:
        upper = math.nextafter(upper, math.inf)
    config = ScheduleConfig(1e-12, minimum_visits, max_wait_epochs)
    regrets = [[0., 0.] for _ in range(count)]
    averages = [[0., 0.] for _ in range(count)]
    visits, last, priority = [0] * count, [0] * count, [1.] * count
    gap_priority = GapPriority(lib) if mode == "uncertainty" else None
    best, best_policy, best_gap, best_id = Best(), None, None, None
    checkpoints = []
    timing = dict(setup=0., traversal=0., scheduling=0., certification=0., averaging=0.)
    pair_visits = updates = recertifications = max_observed_wait = 0
    first_full_coverage = None
    wait_bound = service_wait_bound(count, batch, minimum_visits, max_wait_epochs) if mode == "selective" else None
    previous_cert = None
    timing["setup"] = time.perf_counter() - start
    for iteration in range(1, rounds + 1):
        policy = [b / (a + b) if a + b else 0.5
                  for a, b in ((max(0., row[0]), max(0., row[1])) for row in regrets)]
        chosen = list(range(count))
        current_delta = None
        if mode == "uncertainty":
            # The gap scheduler requires observations for the current policy.
            # Measure every local gap before ordering and reuse selected values.
            tick = time.perf_counter()
            current_delta = selected_delta(game, policy, index, range(count))
            pair_visits += sum(len(pairs) for pairs in index)
            timing["traversal"] += time.perf_counter() - tick
            tick = time.perf_counter()
            chosen = gap_priority.order([abs(current_delta[k]) for k in range(count)],
                                        visits, last, iteration)[:batch]
            timing["scheduling"] += time.perf_counter() - tick
        elif mode == "selective":
            tick = time.perf_counter()
            sid = river.snapshot(game, policy, iteration)
            cert = Certificate(sid, 1, 0, 0., upper, 0., 0)
            estimates = (priority if priority_model == "observed" else [1.] * count
                         if priority_model == "flat" else [1. / (1. + p) for p in priority])

            def schedule(evidence):
                candidates = (Candidate * count)(*[
                    Candidate(k + 1, evidence, estimates[k], costs[k], visits[k], last[k])
                    for k in range(count)])
                work = (Work * count)()
                size = lib.pe_cd_cfr_schedule(candidates, count, C.byref(sid), iteration,
                                              C.byref(config), work, count, None)
                if size != count:
                    raise RuntimeError("scheduler rejected candidates")
                return work

            work = schedule(previous_cert if stale_evidence and previous_cert is not None else cert)
            stale = sum(item.action == 1 for item in work)
            if stale:
                recertifications += stale
                # The payoff-range bound applies to every snapshot. Reissue it
                # for the current snapshot before any solve action is used.
                work = schedule(cert)
            if any(item.action != 0 for item in work):
                raise RuntimeError("scheduler rejected current bounded evidence")
            previous_cert = cert
            max_observed_wait = max(max_observed_wait, max(item.waited_epochs for item in work))
            if max_observed_wait > wait_bound:
                raise RuntimeError("selective scheduler exceeded conservative service bound")
            chosen = [item.candidate_index for item in work[:batch]]
            timing["scheduling"] += time.perf_counter() - tick
        tick = time.perf_counter()
        if mode == "uniform":
            values = river.traversal(game, policy)
            delta = dict(enumerate(values))
            pair_visits += len(game["pairs"])
        elif mode == "uncertainty":
            delta = {k: current_delta[k] for k in chosen}
        else:
            delta = selected_delta(game, policy, index, chosen)
            pair_visits += sum(len(index[k]) for k in chosen)
        timing["traversal"] += time.perf_counter() - tick
        tick = time.perf_counter()
        for k, p in enumerate(policy):
            own_reach = 1 - policy[k - 2 * n] if 2 * n <= k < 3 * n else 1.
            averages[k][0] += own_reach * (1 - p)
            averages[k][1] += own_reach * p
        timing["averaging"] += time.perf_counter() - tick
        for k in chosen:
            p, d = policy[k], delta[k]
            regrets[k][0] -= p * d
            regrets[k][1] += (1 - p) * d
            priority[k] = max(0., (1 - p) * d, -p * d)
            visits[k] += 1
            last[k] = iteration
        updates += len(chosen)
        if mode == "selective" and first_full_coverage is None and min(visits) >= minimum_visits:
            first_full_coverage = iteration
        timeout = seconds is not None and time.perf_counter() - start >= seconds
        if iteration % interval == 0 or iteration == rounds or timeout:
            tick = time.perf_counter()
            frozen = [row[1] / sum(row) if sum(row) else 0.5 for row in averages]
            gap = best_response_gap(game, frozen)
            fid = river.snapshot(game, frozen, iteration)
            cert = certificate(fid, gap, 1)
            accepted = lib.pe_cd_cfr_best_snapshot_observe(C.byref(best), C.byref(fid), C.byref(cert))
            if accepted < 0:
                raise RuntimeError("global certificate rejected")
            if accepted:
                best_policy, best_gap = frozen[:], gap
                best_id = dict(game_hash=fid.game_hash, strategy_hash=fid.strategy_hash,
                               policy_version=fid.policy_version)
            timing["certification"] += time.perf_counter() - tick
            checkpoints.append(dict(iteration=iteration, nashconv=str(gap),
                                    seconds=time.perf_counter() - start))
            # Certification can itself exhaust the budget.
            timeout = seconds is not None and time.perf_counter() - start >= seconds
        if timeout:
            break
    targets = {}
    for fraction in river.TARGET_POT_FRACTIONS:
        threshold = F(str(fraction)) * 2 * game["half"]
        hit = next((p for p in checkpoints if F(p["nashconv"]) <= threshold), None)
        targets[str(fraction)] = dict(first_checkpoint=hit, censored=hit is None)
    tick = time.perf_counter()
    if best_policy is None or best_response_gap(game, best_policy) != best_gap:
        raise RuntimeError("best policy failed independent replay")
    timing["certification"] += time.perf_counter() - tick
    return dict(mode=mode, iterations=iteration, termination="time_budget" if timeout else "iteration_budget",
                scheduling=dict(priority_model=priority_model, cost_model=cost_model,
                                minimum_visits=minimum_visits, max_wait_epochs=max_wait_epochs,
                                stale_evidence=stale_evidence),
                recertifications=recertifications, max_observed_wait_epochs=max_observed_wait,
                fairness={"service_wait_bound_epochs": wait_bound,
                          "first_full_coverage_epoch": first_full_coverage,
                          "minimum_observed_visits": min(visits)} if mode == "selective" else None,
                updates=updates, visits=visits, pair_visits=pair_visits, seconds=timing,
                total_seconds=time.perf_counter() - start, checkpoints=checkpoints, targets=targets,
                best_policy=best_policy, best_nashconv=str(best_gap), best_snapshot=best_id)


def summarize(spots, repeats):
    summary = {}
    for fraction in map(str, river.TARGET_POT_FRACTIONS):
        ratios, censored = [], 0
        for spot in spots:
            by_key = {(r["repeat"], r["mode"]): r for r in spot["runs"]}
            if len(by_key) != len(spot["runs"]) or set(by_key) != {
                    (repeat, mode) for repeat in range(repeats) for mode in ("uniform", "selective")}:
                raise ValueError("incomplete or duplicate paired runs")
            for repeat in range(repeats):
                hits = [by_key[repeat, mode]["targets"][fraction]["first_checkpoint"]
                        for mode in ("uniform", "selective")]
                if any(hit is None for hit in hits):
                    censored += 1
                else:
                    ratios.append(hits[0]["seconds"] / hits[1]["seconds"])
        median = statistics.median(ratios) if ratios else None
        summary[fraction] = dict(paired_hits=len(ratios), censored_pairs=censored,
                                 median_speedup=median,
                                 gate_passed=bool(ratios and not censored and median >= 1.25))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=80)
    parser.add_argument("--hands", type=int, default=8)
    parser.add_argument("--batch", type=int, default=8)
    parser.add_argument("--interval", type=int, default=20)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seconds", type=float)
    args = parser.parse_args()
    if args.repeats < 1 or args.hands < 1:
        parser.error("hands and repeats must be positive")
    library = args.library.resolve(strict=True)
    lib = load_scheduler(library)
    spots = []
    for spot in json.loads(river.SPOTS.read_text())["spots"]:
        game = river.fixture(spot, args.hands)
        runs = []
        for repeat in range(args.repeats):
            modes = ("uniform", "selective") if repeat % 2 == 0 else ("selective", "uniform")
            for mode in modes:
                result = run(lib, game, mode, args.rounds, args.batch, args.interval, args.seconds)
                result["repeat"] = repeat
                runs.append(result)
        spots.append(dict(spot=spot["id"], identity=game["identity"], game_hash=game["game_hash"], runs=runs))
    root = Path(__file__).resolve().parents[2]
    sources = [Path(__file__), Path(river.__file__), Path(__file__).with_name("response_oracle.py"),
               Path(__file__).with_name("kuhn_campaign.py"), root / "src/solver/domain/cd_cfr_scheduler.c",
               root / "include/poker_eval/solver/pe_cd_cfr_scheduler.h",
               root / "research/sequence_form/plo_reference.py"]
    try:
        import resource
        import sys
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        rss = int(rss if sys.platform == "darwin" else rss * 1024) if (
            sys.platform == "darwin" or sys.platform.startswith("linux")) else None
    except (ImportError, OSError):
        rss = None
    report = dict(schema="cd-cfr-selective-plo/v1", platform=platform.platform(),
                  library_sha256=hashlib.sha256(library.read_bytes()).hexdigest(),
                  source_sha256={str(p.resolve().relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in sources},
                  spots_sha256=hashlib.sha256(river.SPOTS.read_bytes()).hexdigest(),
                  parameters={k: v for k, v in vars(args).items() if k not in ("library", "output")},
                  scope="bounded synthetic river games; independent rational BR; target times include certification",
                  process_peak_rss_bytes=rss, target_summary=summarize(spots, args.repeats), spots=spots)
    with args.output.open("xb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as compressed:
            compressed.write(json.dumps(report, separators=(",", ":"), allow_nan=False).encode() + b"\n")


if __name__ == "__main__":
    main()
