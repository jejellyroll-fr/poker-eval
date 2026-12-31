"""Matched offline PLO4 comparisons for learned and fixed discount schedules."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import resource
import statistics
import sys
import time

from research.cd_cfr.plo_river_campaign import SPOTS, fixture
from .dpcfr import action, model_hash, normalize, validate_model
from .plo4_transfer import MODEL, MODEL_SHA256, RiverReference
from .provider import LearnedDCFR, MODEL_SHA256 as DDCFR_SHA256, UPSTREAM_COMMIT, load_model

MODES = ("learned", "learned_dcfr", "pcfr_plus", "hs_pcfr15", "hs_pcfr30", "cfr_plus", "dcfr", "hs_dcfr15", "hs_dcfr30")


class MatchedRiver(RiverReference):
    def __init__(self, game, mode):
        if mode not in MODES:
            raise ValueError("unsupported mode")
        super().__init__(game)
        self.mode = mode

    def step_schedule(self, parameters):
        predictive = self.mode in ("learned", "pcfr_plus", "hs_pcfr15", "hs_pcfr30")
        discounted = self.mode in ("learned_dcfr", "dcfr", "hs_dcfr15", "hs_dcfr30")
        alpha, beta, gamma = parameters
        if not all(math.isfinite(x) for x in parameters) or alpha < 0 or gamma < 0:
            raise ValueError("invalid schedule")
        self.iteration += 1
        t = self.iteration
        decay = ((t - 1.) / t) ** gamma
        for updating in (0, 1):
            probabilities = []
            for r, m, prev in zip(self.regrets, self.predictions, self.previous):
                inner = sum(x*y for x, y in zip(m, prev))
                probabilities.append(normalize([x + inner - y for x, y in zip(r, m)] if predictive else r))
            delta = [[0.] * len(a) for _, a in self.keys]
            average = [[0.] * len(a) for _, a in self.keys]

            def walk(node, reach0, reach1, chance):
                if node[0] == "terminal":
                    return node[1]
                if node[0] == "chance":
                    return sum(p * walk(child, reach0, reach1, chance*p) for p, child in node[1])
                _, player, idx, children = node
                probs = probabilities[idx]
                values = [walk(child, reach0*p if player == 0 else reach0,
                               reach1*p if player == 1 else reach1, chance)
                          for p, child in zip(probs, children)]
                value = sum(p*v for p, v in zip(probs, values))
                if player == updating:
                    opponent, own = (reach1, reach0) if player == 0 else (reach0, reach1)
                    sign = 1. if player == 0 else -1.
                    for a, v in enumerate(values):
                        delta[idx][a] += chance * opponent * sign * (v-value)
                        average[idx][a] += chance * own * probs[a]
                return value

            walk(self.tree, 1., 1., 1.)
            del walk
            for idx, ((player, _), _) in enumerate(self.keys):
                if player != updating:
                    continue
                self.previous[idx] = probabilities[idx]
                for a, old in enumerate(self.regrets[idx]):
                    if discounted:
                        power = t ** (alpha if old >= 0 else beta)
                        self.regrets[idx][a] = (power / (power + 1.)) * old + delta[idx][a]
                    else:
                        self.regrets[idx][a] = max(0., old + delta[idx][a])
                    self.predictions[idx][a] = -delta[idx][a]
                    self.averages[idx][a] = decay * self.averages[idx][a] + average[idx][a]


def schedule(mode, t, horizon, current, initial, model):
    progress = min(1., t / horizon)
    if mode == "learned":
        raise ValueError("learned gamma must be held for its ten-iteration block")
    if mode == "cfr_plus":
        return (0., 0., 1.)
    if mode == "dcfr":
        return (1.5, 0., 2.)
    if mode == "pcfr_plus":
        return (0., 0., 2.)
    if mode.startswith("hs_pcfr"):
        return (0., 0., (15. if mode.endswith("15") else 30.) - 5.*progress)
    if mode.startswith("hs_dcfr"):
        return (1. + 3.*progress, -1. - 2.*progress,
                (15. if mode.endswith("15") else 30.) - 5.*progress)
    raise ValueError("unsupported schedule")


def run(game, mode, model, horizon=100, dcfr_model=None):
    if mode not in MODES or type(horizon) is not int or not 10 <= horizon <= 1000:
        raise ValueError("invalid experiment")
    start = time.perf_counter()
    solver = MatchedRiver(game, mode)
    setup = time.perf_counter() - start
    tick = time.perf_counter()
    initial = current = solver.gap()
    initial_br = time.perf_counter() - tick
    if initial <= 0:
        raise ValueError("positive initial exploitability required")
    target = float(game["half"] * 2) * .005
    curve, entries, gamma = [], [], 2.
    remaining = last_gap_iteration = 0
    solve_seconds = br_seconds = inference_seconds = 0.
    first = elapsed = None
    for t in range(1, horizon + 1):
        tick = time.perf_counter()
        if mode == "learned_dcfr":
            if dcfr_model is None:
                raise ValueError("pinned DDCFR model required")
            if remaining == 0:
                if last_gap_iteration != t - 1:
                    br_start = time.perf_counter()
                    current = solver.gap()
                    br_seconds += time.perf_counter() - br_start
                    last_gap_iteration = t - 1
                # Boundary best responses are charged to br_seconds above.
                tick = time.perf_counter()
                parameters, remaining = dcfr_model.action(t, horizon, math.log10(max(current, 1e-15)),
                                                         math.log10(initial))
            remaining -= 1
        elif mode == "learned":
            if (t-1) % model["block"] == 0:
                gamma = action(model, t, horizon, current, initial)
            parameters = (0., 0., gamma)
        else:
            parameters = schedule(mode, t, horizon, current, initial, model)
        inference_seconds += time.perf_counter() - tick
        entries.append(parameters)
        tick = time.perf_counter()
        solver.step_schedule(parameters)
        solve_seconds += time.perf_counter() - tick
        if t % 10 == 0 or t == horizon:
            tick = time.perf_counter()
            current = solver.gap()
            last_gap_iteration = t
            br_seconds += time.perf_counter() - tick
            curve.append({"iteration": t, "exploitability": current})
            if first is None and current <= target:
                first, elapsed = t, time.perf_counter() - start
    identity = (DDCFR_SHA256 if mode == "learned_dcfr" else model_hash(model)
                if mode == "learned" else "project-" + mode + "/v1")
    raw = json.dumps([game["game_hash"], mode, identity, entries], separators=(",", ":"), allow_nan=False)
    return {"mode": mode, "schedule_sha256": hashlib.sha256(raw.encode()).hexdigest(),
            "schedule": entries, "target": target, "first_target_iteration": first,
            "time_to_target_seconds": elapsed, "censored": first is None, "curve": curve,
            "seconds": {"setup": setup, "initial_br": initial_br, "solve": solve_seconds,
                        "br": br_seconds, "inference": inference_seconds, "total": time.perf_counter()-start}}


def verify(game, result, model, dcfr_model=None):
    mode, entries = result["mode"], result["schedule"]
    identity = (DDCFR_SHA256 if mode == "learned_dcfr" else model_hash(model)
                if mode == "learned" else "project-" + mode + "/v1")
    raw = json.dumps([game["game_hash"], mode, identity, entries], separators=(",", ":"), allow_nan=False)
    if hashlib.sha256(raw.encode()).hexdigest() != result["schedule_sha256"]:
        raise ValueError("schedule identity mismatch")
    expected = {p["iteration"]: p["exploitability"] for p in result["curve"]}
    solver = MatchedRiver(game, mode)
    initial = current = solver.gap()
    horizon, remaining, gamma = len(entries), 0, 2.
    last_gap_iteration = 0
    for t, parameters in enumerate(entries, 1):
        if mode == "learned_dcfr":
            if dcfr_model is None:
                raise ValueError("pinned DDCFR model required")
            if remaining == 0:
                if last_gap_iteration != t - 1:
                    current = solver.gap()
                    last_gap_iteration = t - 1
                proposed, remaining = dcfr_model.action(t, horizon, math.log10(max(current, 1e-15)),
                                                       math.log10(initial))
            remaining -= 1
        elif mode == "learned":
            if (t-1) % model["block"] == 0:
                gamma = action(model, t, horizon, current, initial)
            proposed = (0., 0., gamma)
        else:
            proposed = schedule(mode, t, horizon, current, initial, model)
        if tuple(parameters) != tuple(proposed):
            raise ValueError("schedule differs from policy")
        solver.step_schedule(parameters)
        if t in expected:
            current = solver.gap()
            last_gap_iteration = t
            if not math.isclose(current, expected[t], rel_tol=1e-10, abs_tol=1e-13):
                raise ValueError("replayed quality differs")
    return len(expected)


def benchmark(hands=8, horizon=100, repeats=3, upstream=None):
    if not 2 <= hands <= 32 or not 1 <= repeats <= 20:
        raise ValueError("invalid benchmark size")
    tick = time.perf_counter()
    model = validate_model(json.loads(MODEL.read_text()))
    if model_hash(model) != MODEL_SHA256:
        raise ValueError("frozen model identity mismatch")
    dpcfr_load_seconds = time.perf_counter() - tick
    pilot = json.loads(MODEL.with_name("dpcfr-pilot-v1.json").read_text())
    if pilot["model_sha256"] != MODEL_SHA256:
        raise ValueError("training report identity mismatch")
    training = pilot["training_seconds"]
    if upstream is None:
        raise ValueError("pinned DDCFR checkout required")
    tick = time.perf_counter()
    weights = load_model(Path(upstream) / "models/model.pkl")
    dcfr_model = LearnedDCFR(weights)
    load_seconds = time.perf_counter() - tick
    cases = []
    for spot in json.loads(SPOTS.read_text())["spots"]:
        game = fixture(spot, hands)
        samples = {mode: [] for mode in MODES}
        for repeat in range(repeats):
            shift = repeat % len(MODES)
            for mode in MODES[shift:] + MODES[:shift]:
                result = run(game, mode, model, horizon, dcfr_model)
                if samples[mode] and result["schedule_sha256"] != samples[mode][0]["schedule_sha256"]:
                    raise ArithmeticError("non-deterministic schedule")
                samples[mode].append(result)
        for mode, rows in samples.items():
            rows[0]["replay_checkpoints"] = verify(game, rows[0], model, dcfr_model)
            for row in rows[1:]:
                row.pop("schedule")
        cases.append({"spot": spot["id"], "game_sha256": game["game_hash"], "modes": {
            mode: {"median_total_seconds": statistics.median(r["seconds"]["total"] for r in rows),
                   "samples": rows} for mode, rows in samples.items()}})
    for case in cases:
        for mode, result in case["modes"].items():
            targets = [r["time_to_target_seconds"] for r in result["samples"]]
            median = statistics.median(targets) if all(t is not None for t in targets) else None
            load = dpcfr_load_seconds if mode == "learned" else load_seconds if mode == "learned_dcfr" else 0.
            known_training = training if mode == "learned" else None if mode == "learned_dcfr" else 0.
            result["target_cost_seconds"] = {
                "median_solver": median,
                "with_model_load": None if median is None else median + load,
                "with_full_training": None if median is None or known_training is None else median + load + known_training,
                "with_training_amortized_over_boards": None if median is None or known_training is None else
                    median + (load + known_training) / len(cases)}
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {"schema": "pe-plo4-matched-schedules/v1", "model_sha256": MODEL_SHA256,
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "python": platform.python_version(), "platform": platform.platform(),
            "peak_process_rss_bytes": int(rss if sys.platform == "darwin" else rss * 1024),
            "ddcfr_model_sha256": DDCFR_SHA256, "ddcfr_upstream_commit": UPSTREAM_COMMIT,
            "ddcfr_model_load_seconds": load_seconds, "ddcfr_parameters": sum(v.size for v in weights.values()),
            "dpcfr_model_load_seconds": dpcfr_load_seconds,
            "dpcfr_training_seconds": training, "ddcfr_training_seconds": None,
            "training_cost_note": "DPCFR uses the recorded pilot cost; upstream DDCFR training cost unavailable",
            "hands": hands, "horizon": horizon, "repeats": repeats,
            "scope": "restricted weighted river; exploitability is NashConv/2; target 0.5% pot",
            "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hands", type=int, default=8)
    parser.add_argument("--horizon", type=int, default=100)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--ddcfr-upstream", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(benchmark(args.hands, args.horizon, args.repeats, args.ddcfr_upstream),
                                      indent=2, allow_nan=False) + "\n")
