"""Bounded predictive CFR+ reference with a learned averaging exponent.

This research implementation is separate from the published DDCFR model and
from native solver configuration. OpenSpiel supplies game rules and exact BR.
"""
import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
import platform
import resource
import sys
import time

import pyspiel
from open_spiel.python import policy
from open_spiel.python.algorithms import exploitability

from .provider import Replay

REFERENCE_ID = "project-predictive-reference/v1"


def normalize(values):
    positive = [max(0.0, x) for x in values]
    total = sum(positive)
    return [x / total for x in positive] if total > 0 else [1.0 / len(values)] * len(values)


class AveragePolicy(policy.Policy):
    def __init__(self, game, keys, probabilities):
        super().__init__(game, [0, 1])
        self.rows = {key: dict(zip(actions, probs))
                     for (key, actions), probs in zip(keys, probabilities)}

    def action_probabilities(self, state, player_id=None):
        player = state.current_player() if player_id is None else player_id
        return self.rows[player, state.information_state_string(player)]


class PredictiveReference:
    """Alternating predictive RM+ with an exponent on historical averages."""
    def __init__(self, game, max_nodes=200000, discounted=False):
        self.game = game
        self.discounted = discounted
        if game.num_players() != 2 or game.get_type().utility != pyspiel.GameType.Utility.ZERO_SUM:
            raise ValueError("two-player zero-sum games only")
        self.keys, self.index, self.nodes = [], {}, 0

        def build(state):
            self.nodes += 1
            if self.nodes > max_nodes:
                raise ValueError("tree exceeds node budget")
            if state.is_terminal():
                return ("terminal", float(state.returns()[0]))
            if state.is_chance_node():
                return ("chance", [(float(p), build(state.child(a)))
                                   for a, p in state.chance_outcomes() if p > 0])
            player = state.current_player()
            key = (player, state.information_state_string(player))
            actions = tuple(state.legal_actions())
            if key not in self.index:
                self.index[key] = len(self.keys)
                self.keys.append((key, actions))
            idx = self.index[key]
            if self.keys[idx][1] != actions:
                raise ValueError("inconsistent legal actions")
            return ("player", player, idx, [build(state.child(a)) for a in actions])

        self.tree = build(game.new_initial_state())
        self.regrets = [[0.] * len(a) for _, a in self.keys]
        self.predictions = [[0.] * len(a) for _, a in self.keys]
        self.previous = [normalize(row) for row in self.regrets]
        self.averages = [[0.] * len(a) for _, a in self.keys]
        self.iteration = 0

    def step(self, gamma):
        if not math.isfinite(gamma) or not 0 <= gamma <= 30:
            raise ValueError("gamma outside research bounds")
        self.iteration += 1
        t = self.iteration
        decay = ((t - 1.0) / t) ** gamma
        for updating in (0, 1):
            probabilities = []
            for r, m, prev in zip(self.regrets, self.predictions, self.previous):
                inner = sum(x * y for x, y in zip(m, prev))
                probabilities.append(normalize(r if self.discounted else [x + inner - y for x, y in zip(r, m)]))
            delta = [[0.] * len(a) for _, a in self.keys]
            average = [[0.] * len(a) for _, a in self.keys]

            def walk(node, reach0, reach1, chance):
                if node[0] == "terminal":
                    return node[1]
                if node[0] == "chance":
                    return sum(p * walk(child, reach0, reach1, chance * p)
                               for p, child in node[1])
                _, player, idx, children = node
                probs = probabilities[idx]
                values = [walk(child, reach0 * p if player == 0 else reach0,
                               reach1 * p if player == 1 else reach1, chance)
                          for p, child in zip(probs, children)]
                value = sum(p * v for p, v in zip(probs, values))
                if player == updating:
                    opponent = reach1 if player == 0 else reach0
                    own = reach0 if player == 0 else reach1
                    sign = 1.0 if player == 0 else -1.0
                    for a, child_value in enumerate(values):
                        delta[idx][a] += chance * opponent * sign * (child_value - value)
                        average[idx][a] += chance * own * probs[a]
                return value

            walk(self.tree, 1., 1., 1.)
            for idx, ((player, _), _) in enumerate(self.keys):
                if player != updating:
                    continue
                self.previous[idx] = probabilities[idx]
                for a in range(len(self.regrets[idx])):
                    old = self.regrets[idx][a]
                    if self.discounted:
                        factor = t**1.5 / (t**1.5 + 1) if old > 0 else 0.5
                        self.regrets[idx][a] = factor * old + delta[idx][a]
                    else:
                        self.regrets[idx][a] = max(0., old + delta[idx][a])
                    self.predictions[idx][a] = -delta[idx][a]
                    self.averages[idx][a] = decay * self.averages[idx][a] + average[idx][a]

    def gap(self):
        profile = AveragePolicy(self.game, self.keys, [normalize(row) for row in self.averages])
        return float(exploitability.exploitability(self.game, profile))


def model_hash(model):
    return hashlib.sha256(json.dumps(model, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def validate_model(model):
    if not isinstance(model, dict) or model.get("schema") != "pe-dpcfr-gamma-tree/v1" or model.get("algorithm") != "pcfr_plus":
        raise ValueError("incompatible DPCFR model")
    if model.get("block") != 10 or model.get("feature") not in ("progress", "log_ratio"):
        raise ValueError("unsupported model features")
    for field in ("threshold", "left", "right"):
        if type(model.get(field)) not in (int, float) or not math.isfinite(model[field]):
            raise ValueError("invalid model parameter")
    if not 0 <= model["left"] <= 30 or not 0 <= model["right"] <= 30:
        raise ValueError("invalid gamma")
    return model


def action(model, iteration, horizon, gap, initial):
    validate_model(model)
    if not 1 <= iteration <= horizon or not math.isfinite(gap) or not math.isfinite(initial) or gap < 0 or initial <= 0:
        raise ValueError("invalid observation")
    feature = ((iteration - 1) / horizon if model["feature"] == "progress"
               else math.log10(max(gap, 1e-15) / initial))
    return model["left"] if feature <= model["threshold"] else model["right"]


def run(game_name, horizon, mode, model=None, target=0.001):
    if not 1 <= horizon <= 1000:
        raise ValueError("invalid horizon")
    if not math.isfinite(target) or target <= 0:
        raise ValueError("invalid target")
    start = time.perf_counter()
    solver = PredictiveReference(pyspiel.load_game(game_name), discounted=mode in ("hs15", "hs30"))
    setup = time.perf_counter() - start
    stamp = time.perf_counter()
    initial = current = solver.gap()
    initial_br = time.perf_counter() - stamp
    if initial <= 0:
        raise ValueError("initial exploitability must be positive")
    curve, schedule = [], []
    solve_s = br_s = inference_s = 0.
    first_target = target_seconds = None
    gamma = 2.
    for t in range(1, horizon + 1):
        if (t - 1) % 10 == 0:
            stamp = time.perf_counter()
            if mode == "learned":
                gamma = action(model, t, horizon, current, initial)
            elif mode == "pcfr_plus":
                gamma = 2.
            elif mode in ("hs15", "hs30"):
                gamma = 0.  # Resolved per iteration below.
            else:
                raise ValueError("unknown mode")
            inference_s += time.perf_counter() - stamp
        if mode in ("hs15", "hs30"):
            gamma = (15. if mode == "hs15" else 30.) - 5. * min(t / horizon, 1.)
        schedule.append((gamma,))
        stamp = time.perf_counter()
        solver.step(gamma)
        solve_s += time.perf_counter() - stamp
        if t % 10 == 0 or t == horizon:
            stamp = time.perf_counter()
            current = solver.gap()
            br_s += time.perf_counter() - stamp
            curve.append({"iteration": t, "exploitability": current})
            if first_target is None and current <= target:
                first_target = t
                target_seconds = time.perf_counter() - started
    replay = Replay("pcfr_plus", schedule,
                    policy_id=model_hash(model) if mode == "learned" else f"project-{mode}/v1",
                    upstream_commit=REFERENCE_ID)
    return {"game": game_name, "mode": mode, "horizon": horizon, "initial": initial,
            "curve": curve, "schedule": schedule, "replay_sha256": replay.identity,
            "target": target, "first_target_iteration": first_target,
            "time_to_target_seconds": target_seconds, "censored": first_target is None,
            "timing_seconds": {"setup": setup, "initial_br": initial_br, "solve": solve_s, "br": br_s,
                               "inference": inference_s, "total": time.perf_counter() - start}}


def verify_replay(result, model):
    """Reconstruct the prefix, resume at a cursor and compare every BR checkpoint."""
    mode = result["mode"]
    identity = model_hash(model) if mode == "learned" else f"project-{mode}/v1"
    replay = Replay("pcfr_plus", result["schedule"], policy_id=identity,
                    upstream_commit=REFERENCE_ID)
    if replay.identity != result["replay_sha256"] or len(replay.entries) != result["horizon"]:
        raise ValueError("schedule identity mismatch")
    split = max(1, result["horizon"] // 2)
    cursor = replay.resume(replay.checkpoint(split + 1))
    solver = PredictiveReference(pyspiel.load_game(result["game"]))
    expected = {p["iteration"]: p["exploitability"] for p in result["curve"]}
    required = set(range(10, result["horizon"] + 1, 10)) | {result["horizon"]}
    if len(expected) != len(result["curve"]) or set(expected) != required:
        raise ValueError("missing or duplicate replay checkpoints")
    for t in range(1, cursor):
        solver.step(replay.at(t)[0])
        if t in expected and not math.isclose(solver.gap(), expected[t], rel_tol=1e-10, abs_tol=1e-13):
            raise ValueError(f"replay differs at iteration {t}")
    for t in range(cursor, result["horizon"] + 1):
        if t == cursor and solver.iteration != cursor - 1:
            raise ValueError("invalid replay cursor")
        solver.step(replay.at(t)[0])
        if t in expected and not math.isclose(solver.gap(), expected[t], rel_tol=1e-10, abs_tol=1e-13):
            raise ValueError(f"replay differs at iteration {t}")
    return {"cursor": cursor, "identity": identity, "checkpoints": len(expected),
            "resume_method": "rebuild recorded prefix"}


def train(horizon):
    """Select a two-leaf policy by mean log exploitability on Kuhn only."""
    candidates = []
    for gamma in (0., 2., 10., 20., 30.):
        candidates.append(("progress", 0., gamma, gamma))
    for feature, thresholds in (("progress", (0.2, 0.5, 0.8)),
                                ("log_ratio", (-0.5, -1., -2.))):
        for threshold, left, right in itertools.product(thresholds, (2., 10., 20.), (0., 2., 10.)):
            if left != right:
                candidates.append((feature, threshold, left, right))
    best = None
    scores = []
    for feature, threshold, left, right in candidates:
        model = {"schema": "pe-dpcfr-gamma-tree/v1", "algorithm": "pcfr_plus",
                 "block": 10, "feature": feature, "threshold": threshold, "left": left, "right": right}
        result = run("kuhn_poker", horizon, "learned", model)
        score = sum(math.log(max(p["exploitability"], 1e-15)) for p in result["curve"]) / len(result["curve"])
        scores.append({"model": model, "score": score})
        if best is None or score < best[0]:
            best = (score, model)
    return best[1], scores


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train-iterations", type=int, default=100)
    parser.add_argument("--test-iterations", type=int, default=100)
    parser.add_argument("--verify-replay", action="store_true")
    parser.add_argument("--model", type=Path, help="load a frozen model instead of training")
    parser.add_argument("--model-sha256", help="required canonical hash when loading a model")
    parser.add_argument("--export-model", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 10 <= args.train_iterations <= 1000 or not 10 <= args.test_iterations <= 1000:
        parser.error("iterations must be in [10,1000]")
    if bool(args.model) != bool(args.model_sha256):
        parser.error("--model and --model-sha256 must be supplied together")
    if args.model:
        model = validate_model(json.loads(args.model.read_text()))
        if model_hash(model) != args.model_sha256:
            parser.error("frozen model hash mismatch")
        scores, training_seconds = None, None
    else:
        start = time.perf_counter()
        model, scores = train(args.train_iterations)
        training_seconds = time.perf_counter() - start
    if args.export_model:
        args.export_model.write_text(json.dumps(model, sort_keys=True, indent=2, allow_nan=False) + "\n")
    results = [run(game, args.test_iterations, mode, model)
               for game in ("kuhn_poker", "leduc_poker")
               for mode in ("learned", "pcfr_plus", "hs15", "hs30")]
    for result in results:
        elapsed = result["time_to_target_seconds"]
        cost = training_seconds if result["mode"] == "learned" else 0.
        result["amortized_time_to_target_seconds"] = (None if elapsed is None or cost is None
                                                       else elapsed + cost / 2)
    replay_checks = [verify_replay(r, model) for r in results if r["mode"] == "learned"] if args.verify_replay else None
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report = {"schema": "pe-dpcfr-pilot/v1", "model": model, "model_sha256": model_hash(model),
              "training_game": None if args.model else "kuhn_poker",
              "training_iterations": None if args.model else args.train_iterations,
              "training_seconds": training_seconds, "candidate_scores": scores,
              "held_out_game": "leduc_poker", "results": results,
              "replay_checks": replay_checks,
              "source_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                for p in (Path(__file__), Path(__file__).with_name("provider.py"))},
              "peak_process_rss_bytes": int(rss if sys.platform == "darwin" else rss * 1024),
              "python": platform.python_version(), "open_spiel": pyspiel.__version__,
              "scope": "research reference, no native or PLO4 integration"}
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
