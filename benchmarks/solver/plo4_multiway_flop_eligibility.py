"""Finite three-player PLO4 flop comparison eligibility and exact BR replay."""
import argparse
from fractions import Fraction as F
from functools import lru_cache
import hashlib
import itertools
import json
import math
import os
import platform
import random
import statistics
import sys
import time

from research.sequence_form.plo_reference import omaha_high_rank

SCHEMA = "pe-plo4-multiway-flop/v1"
FIXTURE = {
    "flop": ["Ks", "9d", "6d"],
    "runouts": [["2d", "3s"], ["Th", "Qh"]],
    "ranges": [
        [["Ac Ad Qc Jh", 2], ["Ah Kh Qd Jc", 1]],
        [["As Kd Tc 8c", 1], ["Qc Td 8h 7c", 2]],
        [["2c 3c 4h 5h", 3], ["As 3d 7d 8s", 1]],
    ],
    "rules": "one pot bet on flop; calls or folds; forced runout; no rake",
    "ante": 1, "bet": 3, "initial_pot": 3, "stack_behind": 3,
    "runout_weight": "uniform over the listed legal ordered runouts per joint deal",
    "payoff": "net BB including ante; split ties equally",
}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def peak_rss_bytes():
    try:
        import resource
    except ImportError:
        return None
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(rss if sys.platform == "darwin" else rss * 1024)


def tree(pending=(0, 1, 2), bettor=None, active=(0, 1, 2), history=()):
    if not pending or len(active) == 1:
        return ("leaf", active, bettor, history)
    actor = pending[0]
    actions = ("check", "bet") if bettor is None else ("fold", "call")
    children = []
    for action in actions:
        rest, b, live = pending[1:], bettor, active
        if action == "bet":
            b = actor
            rest = tuple((actor + i) % 3 for i in (1, 2))
        if action == "fold":
            live = tuple(p for p in active if p != actor)
        children.append(tree(pending=rest, bettor=b, active=live,
                             history=history + ((actor, action),)))
    return ("node", actor, history, actions, tuple(children))


def nodes(node):
    if node[0] == "node":
        yield node
        for child in node[4]:
            yield from nodes(child)


class Game:
    def __init__(self, spec=FIXTURE):
        self.spec = spec
        if (spec["ante"], spec["bet"], spec["initial_pot"], spec["stack_behind"]) != (1, 3, 3, 3):
            raise ValueError("unsupported betting economics")
        self.root = tree()
        flop = tuple(spec["flop"])
        runouts = [tuple(r) for r in spec["runouts"]]
        ranges = [[(tuple(cards.split()), F(weight)) for cards, weight in rows]
                  for rows in spec["ranges"]]
        if len(flop) != 3 or len(set(flop)) != 3 or len(ranges) != 3 or not runouts:
            raise ValueError("invalid fixture")
        for rows in ranges:
            if not rows or any(len(h) != 4 or len(set(h)) != 4 or w <= 0 or set(h) & set(flop)
                               for h, w in rows):
                raise ValueError("invalid private range")
            if len({frozenset(h) for h, _ in rows}) != len(rows):
                raise ValueError("duplicate private hand")
        if any(len(r) != 2 or len(set(flop + r)) != 5 for r in runouts) or len(set(runouts)) != len(runouts):
            raise ValueError("invalid ordered runouts")
        deals = []
        for indices in itertools.product(*(range(len(r)) for r in ranges)):
            hands = [ranges[p][i][0] for p, i in enumerate(indices)]
            if len(set(sum(hands, ()))) != 12:
                continue
            legal = [r for r in runouts if not set(r) & set(sum(hands, ()))]
            if not legal:
                raise ValueError("joint deal has no declared legal runout")
            weight = F(1)
            for p, i in enumerate(indices):
                weight *= ranges[p][i][1]
            ranks = [tuple(omaha_high_rank(h, flop + r) for h in hands) for r in legal]
            deals.append((indices, weight, ranks))
        if not deals:
            raise ValueError("no compatible deals")
        total = sum(d[1] for d in deals)
        self.deals = [(i, w / total, ranks) for i, w, ranks in deals]
        self.keys = [(p, h, n[2]) for n in nodes(self.root) for p in (n[1],)
                     for h in range(len(ranges[p]))]
        self.leaves = {}
        for n in self._leaves(self.root):
            active, bettor, history = n[1:]
            paid = [F(1) for _ in range(3)]
            if bettor is not None:
                paid[bettor] += 3
                for p, action in history:
                    if action == "call":
                        paid[p] += 3
            pot = sum(paid)
            values = []
            for _, _, ranks in self.deals:
                utility = [F(0)] * 3
                for runout in ranks:
                    best = max(runout[p] for p in active)
                    winners = [p for p in active if runout[p] == best]
                    for p in winners:
                        utility[p] += pot / len(winners) / len(ranks)
                values.append(tuple(utility[p] - paid[p] for p in range(3)))
            self.leaves[history] = values
        self.identity = digest({"schema": SCHEMA, "spec": spec})

    @staticmethod
    def _leaves(node):
        if node[0] == "leaf":
            yield node
        else:
            for child in node[4]:
                yield from Game._leaves(child)

    def policy(self, probability):
        return {key: F(probability(*key)) for key in self.keys}

    def validate_policy(self, policy):
        if set(policy) != set(self.keys) or any(not 0 <= F(x) <= 1 for x in policy.values()):
            raise ValueError("complete legal policy required")

    def evaluate(self, policy, best_response=None):
        self.validate_policy(policy)
        if best_response is not None and best_response not in range(3):
            raise ValueError("invalid responding seat")
        weights = [d[1] for d in self.deals]

        def walk(node, reach):
            if node[0] == "leaf":
                return self.leaves[node[3]]
            _, p, history, _, children = node
            probabilities = [F(policy[p, d[0][p], history]) for d in self.deals]
            if p == best_response:
                branches = [walk(child, reach) for child in children]
                choices = {}
                for hand in {d[0][p] for d in self.deals}:
                    scores = [sum(reach[i] * branch[i][p] for i, d in enumerate(self.deals)
                                  if d[0][p] == hand) for branch in branches]
                    choices[hand] = 0 if scores[0] >= scores[1] else 1
                return [branches[choices[d[0][p]]][i] for i, d in enumerate(self.deals)]
            branches = [walk(children[a], [r * (probabilities[i] if a == 0 else 1-probabilities[i])
                                           for i, r in enumerate(reach)]) for a in range(2)]
            return [tuple(probabilities[i] * branches[0][i][p] +
                          (1-probabilities[i]) * branches[1][i][p] for p in range(3))
                    for i in range(len(self.deals))]

        values = walk(self.root, weights)
        return tuple(sum(w * v[p] for w, v in zip(weights, values)) for p in range(3))

    def quality(self, policy):
        baseline = self.evaluate(policy)
        gains = [self.evaluate(policy, p)[p] - baseline[p] for p in range(3)]
        if any(g < 0 for g in gains) or sum(baseline) != 0:
            raise ArithmeticError("invalid zero-sum or best-response result")
        return {"policy_value_bb": baseline, "unilateral_gains_bb": tuple(gains),
                "nash_conv_bb": sum(gains), "guarantee": "exact finite-game BR; three-player NashConv"}


def target_bracket(points, target):
    """First observed crossing. No interpolation or inferred crossing."""
    if target <= 0:
        raise ValueError("positive target required")
    last_time = -1
    for point in points:
        t = point["seconds"]
        if isinstance(t, bool) or not math.isfinite(t) or t < 0 or t <= last_time:
            raise ValueError("strictly increasing nonnegative times required")
        last_time = t
    previous = None
    for point in points:
        if point["nash_conv_bb"] <= target:
            return {"lower_seconds": previous, "upper_seconds": point["seconds"], "censored": False}
        previous = point["seconds"]
    return {"lower_seconds": previous, "upper_seconds": None, "censored": True}


def compare_traces(game, traces, target):
    """Only matched complete policies receive exact time-to-quality results."""
    if not traces or target <= 0:
        raise ValueError("nonempty traces and positive target required")
    results, seen = [], set()
    for trace in traces:
        key = (trace["method"], trace["seed"])
        if key in seen:
            raise ValueError("duplicate method and seed")
        seen.add(key)
        if trace["game_digest"] != game.identity:
            raise ValueError("different game semantics")
        if trace["evidence"] != "complete-policy":
            results.append({"method": trace["method"], "seed": trace["seed"],
                            "eligible": False, "reason": "no complete frozen policy",
                            "target": None})
            continue
        points, previous, volatility = [], None, []
        for seconds, policy in trace["checkpoints"]:
            start = time.perf_counter()
            quality = game.quality(policy)
            certification_seconds = time.perf_counter() - start
            policy = {k: F(v) for k, v in policy.items()}
            if previous is not None:
                volatility.append(sum(abs(policy[k] - previous[k]) for k in game.keys) / len(game.keys))
            previous = policy
            points.append({"seconds": seconds, "certification_seconds": certification_seconds,
                           "policy_digest": digest(encode_policy(policy)), **quality})
        if not points:
            raise ValueError("complete policy trace has no checkpoints")
        results.append({"method": trace["method"], "seed": trace["seed"], "eligible": True,
                        "checkpoints": points, "mean_policy_change":
                            sum(volatility) / len(volatility) if volatility else None,
                        "target": target_bracket(points, target)})
    return results


def encode_policy(policy):
    return [{"seat": p, "hand": h, "history": history, "first_probability": str(policy[p, h, history])}
            for p, h, history in sorted(policy)]


def decode_policy(rows):
    result = {}
    for row in rows:
        key = (row["seat"], row["hand"], tuple(tuple(a) for a in row["history"]))
        if key in result:
            raise ValueError("duplicate policy row")
        result[key] = F(row["first_probability"])
    return result


def summarize(results):
    groups = {}
    for row in results:
        groups.setdefault(row["method"], []).append(row)
    summary = {}
    for method, rows in groups.items():
        eligible = [r for r in rows if r["eligible"]]
        residuals = [r["checkpoints"][-1]["nash_conv_bb"] for r in eligible]
        crossings = [r["target"]["upper_seconds"] for r in eligible if not r["target"]["censored"]]
        # A median of successful runs alone hides censored or ineligible seeds.
        # Keep individual crossings in the trace and publish an aggregate only
        # when the entire method has at least three eligible, observed hits.
        complete_crossings = len(rows) >= 3 and len(crossings) == len(rows)
        crossing_status = ("complete" if complete_crossings else
                           "ineligible_runs" if len(eligible) != len(rows) else
                           "censored_runs" if len(crossings) != len(eligible) else
                           "insufficient_seeds")
        summary[method] = {"seeds": sorted(r["seed"] for r in rows), "eligible_runs": len(eligible),
                           "three_seed_coverage": len(eligible) >= 3,
                           "censored_runs": sum(r["target"]["censored"] for r in eligible),
                           "observed_crossings": len(crossings), "crossing_status": crossing_status,
                           "final_nash_conv_median_bb": statistics.median(residuals) if residuals else None,
                           "final_nash_conv_range_bb": (min(residuals), max(residuals)) if residuals else None,
                           "crossing_seconds_median": statistics.median(crossings) if complete_crossings else None,
                           "crossing_seconds_range": (min(crossings), max(crossings)) if complete_crossings else None}
    return summary


def demo():
    game = Game()
    # Synthetic timestamps and policies exercise reporting, not solver speed.
    traces = []
    for name, probabilities, evidence in (
        ("volatile", [F(1, 10), F(9, 10), F(1, 2)], "complete-policy"),
        ("steady", [F(4, 5), F(4, 5), F(4, 5)], "complete-policy"),
        ("partial", [], "local-ev-only"),
    ):
        for seed in (11, 23, 37):
            jitter = F(random.Random(seed).randint(-2, 2), 100)
            traces.append({"method": name, "seed": seed, "game_digest": game.identity,
                           "evidence": evidence, "checkpoints": [
                               (i + 1, game.policy(lambda *args, v=v: v + jitter))
                               for i, v in enumerate(probabilities)]})
    target = F(3)
    results = compare_traces(game, traces, target)
    return {"schema": SCHEMA, "fixture_digest": game.identity, "fixture": FIXTURE,
            "joint_deals": len(game.deals), "target_nash_conv_bb": target,
            "environment": {"platform": platform.platform(), "python": platform.python_version(),
                            "logical_cpus": os.cpu_count(), "workers": 1, "precision": "rational"},
            "timing_source": "synthetic seconds; no measured solver speed",
            "results": results, "summary": summarize(results), "peak_process_rss_bytes": peak_rss_bytes()}


def replay_traces(document):
    """Replay caller-supplied policies on the pinned fixture, without trusting EVs."""
    if document.get("schema") != "pe-plo4-multiway-flop-traces/v1":
        raise ValueError("unsupported trace schema")
    if not document.get("timing_source") or not document.get("environment"):
        raise ValueError("timing source and environment required")
    game = Game()
    traces = []
    for row in document["traces"]:
        trace = dict(row)
        if row.get("evidence") == "complete-policy":
            trace["checkpoints"] = [(p["seconds"], decode_policy(p["policy"]))
                                    for p in row.get("checkpoints", [])]
        traces.append(trace)
    target = F(document["target_nash_conv_bb"])
    results = compare_traces(game, traces, target)
    return {"schema": SCHEMA, "fixture_digest": game.identity, "fixture": FIXTURE,
            "target_nash_conv_bb": target, "timing_source": document["timing_source"],
            "environment": document["environment"], "results": results, "summary": summarize(results),
            "peak_process_rss_bytes": peak_rss_bytes()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", help="JSON trace document; default runs the synthetic control")
    args = parser.parse_args()
    if args.input:
        with open(args.input, encoding="utf-8") as source:
            report = replay_traces(json.load(source))
    else:
        report = demo()
    print(json.dumps(report, default=str, indent=2))
