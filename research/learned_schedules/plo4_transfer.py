"""Frozen DPCFR+ transfer to bounded weighted PLO4 river games."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import resource
import sys
import time

from research.cd_cfr.plo_river_campaign import SPOTS, exact_gap, fixture
from .dpcfr import PredictiveReference, action, model_hash, normalize, validate_model
from .provider import Replay

MODEL = Path(__file__).with_name("results") / "dpcfr-gamma-v1.json"
MODEL_SHA256 = "3aa08d713bd814c57a6099fa43cb77982bb5bed0118a93c49f6374b8cf23c7dc"
IDENTITY = "weighted-plo4-predictive-reference/v1"


class RiverReference(PredictiveReference):
    """Use the same predictive update on an explicit weighted river tree."""

    def __init__(self, game):
        self.river = game
        self.discounted = False
        n = game["hands"]
        self.keys = [((player, f"{kind}:{i}"), (0, 1))
                     for kind, player in (("root", 0), ("bet", 1),
                                          ("call", 0), ("response", 1))
                     for i in range(n)]
        half, bet = float(game["half"]), float(game["bet"])

        def terminal(value):
            return ("terminal", value)

        def node(player, index, left, right):
            return ("player", player, index, [left, right])

        outcomes = []
        for i, j, weight, sign in game["pairs"]:
            show, called = sign * half, sign * (half + bet)
            after_bet = node(0, 2 * n + i, terminal(-half), terminal(called))
            check = node(1, n + j, terminal(show), after_bet)
            raise_bet = node(1, 3 * n + j, terminal(half), terminal(called))
            outcomes.append((weight / game["mass"], node(0, i, check, raise_bet)))
        self.tree = ("chance", outcomes)
        self.regrets = [[0., 0.] for _ in self.keys]
        self.predictions = [[0., 0.] for _ in self.keys]
        self.previous = [normalize(row) for row in self.regrets]
        self.averages = [[0., 0.] for _ in self.keys]
        self.iteration = 0

    def gap(self):
        # The independent rational BR oracle returns NashConv. Exploitability
        # for a two-player zero-sum game is NashConv / 2.
        flat = [normalize(row)[1] for row in self.averages]
        return float(exact_gap(self.river, flat)) / 2


def run(game, mode, model, horizon=50, target=0.001):
    if not 10 <= horizon <= 1000 or not math.isfinite(target) or target <= 0:
        raise ValueError("invalid evaluation budget")
    start = time.perf_counter()
    solver = RiverReference(game)
    setup = time.perf_counter() - start
    stamp = time.perf_counter()
    initial = current = solver.gap()
    initial_br = time.perf_counter() - stamp
    if initial <= 0:
        raise ValueError("positive initial gap required")
    schedule, curve = [], []
    solve_s = br_s = inference_s = 0.
    first_target = target_seconds = None
    started = time.perf_counter()
    for t in range(1, horizon + 1):
        stamp = time.perf_counter()
        if mode == "learned":
            if (t - 1) % 10 == 0:
                gamma = action(model, t, horizon, current, initial)
        elif mode == "pcfr_plus":
            gamma = 2.
        elif mode in ("hs15", "hs30"):
            gamma = (15. if mode == "hs15" else 30.) - 5. * t / horizon
        else:
            raise ValueError("unknown mode")
        inference_s += time.perf_counter() - stamp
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
                first_target, target_seconds = t, time.perf_counter() - started
    identity = model_hash(model) if mode == "learned" else f"project-{mode}/v1"
    replay = Replay("pcfr_plus", schedule, policy_id=identity, upstream_commit=IDENTITY)
    return {"mode": mode, "game_hash": game["game_hash"], "initial": initial,
            "curve": curve, "schedule": schedule, "replay_sha256": replay.identity,
            "target": target, "first_target_iteration": first_target,
            "time_to_target_seconds": target_seconds, "censored": first_target is None,
            "timing_seconds": {"setup": setup, "initial_br": initial_br, "solve": solve_s,
                               "br": br_s, "inference": inference_s,
                               "total": time.perf_counter() - started,
                               "end_to_end": time.perf_counter() - start}}


def verify(game, result, model):
    identity = model_hash(model) if result["mode"] == "learned" else f'project-{result["mode"]}/v1'
    replay = Replay("pcfr_plus", result["schedule"], policy_id=identity, upstream_commit=IDENTITY)
    if replay.identity != result["replay_sha256"] or game["game_hash"] != result["game_hash"]:
        raise ValueError("replay identity mismatch")
    solver = RiverReference(game)
    expected = {p["iteration"]: p["exploitability"] for p in result["curve"]}
    for t in range(1, len(replay.entries) + 1):
        solver.step(replay.at(t)[0])
        if t in expected and not math.isclose(solver.gap(), expected[t], rel_tol=1e-10, abs_tol=1e-13):
            raise ValueError(f"replay differs at {t}")
    return len(expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--horizon", type=int, default=50)
    parser.add_argument("--hands", type=int, default=8)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 2 <= args.hands <= 32:
        parser.error("hands must be in [2,32]")
    model = validate_model(json.loads(MODEL.read_text()))
    if model_hash(model) != MODEL_SHA256:
        parser.error("frozen model identity mismatch")
    spots = json.loads(SPOTS.read_text())["spots"]
    results = []
    for spot in spots:
        game = fixture(spot, args.hands)
        for mode in ("learned", "pcfr_plus", "hs15", "hs30"):
            result = run(game, mode, model, args.horizon)
            result["spot"] = spot["id"]
            if mode == "learned":
                result["replay_checkpoints"] = verify(game, result, model)
            results.append(result)
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report = {"schema": "pe-dpcfr-plo4-transfer/v1", "model_sha256": model_hash(model),
              "model": model, "hands_per_player": args.hands, "horizon": args.horizon,
              "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "peak_process_rss_bytes": int(rss if sys.platform == "darwin" else rss * 1024),
              "results": results, "scope": "bounded weighted river fixtures; no native integration"}
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
