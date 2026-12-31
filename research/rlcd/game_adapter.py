"""Bounded Leduc and weighted PLO4 adapters for the CARS benchmark protocol."""
import argparse
import hashlib
import json
from pathlib import Path
import math
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))


def fixture_spec(name):
    if name not in ("leduc", "plo4"):
        raise ValueError("unsupported fixture")
    return json.loads((HERE / "fixtures" / (name + ".json")).read_text())


def validate_manifest(path, fixture):
    expected = {"leduc": "12386bea14227932b79a626897b4e0339873c5c77b31ac90e7f3669c19240e71",
                "plo4": "4b7dfcaa26531ee0b8e5ce41ba0232a9857cfe44d85d3384c8ee6820d766eade"}
    if fixture not in expected or hashlib.sha256(path.read_bytes()).hexdigest() != expected[fixture]:
        raise ValueError("fixture manifest identity mismatch")


def leduc_game():
    from importlib.metadata import version
    import pyspiel
    from open_spiel.python import policy
    if version("open_spiel") != fixture_spec("leduc")["open_spiel"]:
        raise ValueError("OpenSpiel version differs from the declared fixture")
    game = pyspiel.load_game("leduc_poker")
    tabular = policy.TabularPolicy(game)
    keys = sorted(tabular.state_lookup, key=tabular.state_lookup.get)
    identity = hashlib.sha256(json.dumps(keys).encode()).hexdigest()
    return game, tabular, identity


def solve(name, action, seconds, replay=None):
    if action not in ("cfr", "cfr_plus") or not math.isfinite(seconds) or seconds <= 0 or (replay is not None and replay < 1):
        raise ValueError("invalid action or horizon")
    if name == "leduc":
        from open_spiel.python.algorithms import cfr
        game, _, identity = leduc_game()
        solver = (cfr.CFRSolver if action == "cfr" else cfr.CFRPlusSolver)(game)
        tick, iteration = time.perf_counter(), 0
        while True:
            solver.evaluate_and_update_policy()
            iteration += 1
            if (replay is not None and iteration >= replay) or (replay is None and time.perf_counter()-tick >= seconds):
                break
        elapsed = time.perf_counter()-tick
        artifact = {"fixture": name, "infosets_sha256": identity,
                    "probabilities": solver.average_policy().action_probability_array.tolist()}
    elif name == "plo4":
        from research.cd_cfr.plo_river_campaign import fixture, traversal
        spec = fixture_spec(name)
        game = fixture(spec["spot"], hands=spec["hands"])
        if json.dumps(game["identity"], sort_keys=True) != json.dumps(spec["identity"], sort_keys=True):
            raise ValueError("PLO4 fixture identity mismatch")
        count = 4 * game["hands"]
        regrets = [[0., 0.] for _ in range(count)]
        averages = [[0., 0.] for _ in range(count)]
        tick, iteration = time.perf_counter(), 0
        while True:
            iteration += 1
            probabilities = []
            for a, b in regrets:
                a, b = max(0., a), max(0., b)
                probabilities.append(b/(a+b) if a+b else .5)
            delta = traversal(game, probabilities)
            n = game["hands"]
            for k, p in enumerate(probabilities):
                reach = 1-probabilities[k-2*n] if 2*n <= k < 3*n else 1.
                weight = reach * (iteration if action == "cfr_plus" else 1)
                averages[k][0] += weight*(1-p)
                averages[k][1] += weight*p
                regrets[k][0] -= p*delta[k]
                regrets[k][1] += (1-p)*delta[k]
                if action == "cfr_plus":
                    regrets[k] = [max(0., v) for v in regrets[k]]
            if (replay is not None and iteration >= replay) or (replay is None and time.perf_counter()-tick >= seconds):
                break
        elapsed = time.perf_counter()-tick
        artifact = {"fixture": name, "probabilities": [b/(a+b) if a+b else .5 for a,b in averages]}
    else:
        raise ValueError("unsupported fixture")
    return artifact, iteration, elapsed


def verify(artifact):
    name = artifact["fixture"]
    if name == "leduc":
        import numpy as np
        from open_spiel.python.algorithms import exploitability
        game, policy, identity = leduc_game()
        matrix = np.asarray(artifact["probabilities"], dtype=float)
        if artifact["infosets_sha256"] != identity or matrix.shape != policy.action_probability_array.shape:
            raise ValueError("Leduc policy identity mismatch")
        if not np.isfinite(matrix).all() or (matrix < 0).any() or not np.allclose(matrix.sum(axis=1), 1):
            raise ValueError("invalid Leduc probabilities")
        if (matrix[policy.legal_actions_mask == 0] > 1e-12).any():
            raise ValueError("illegal Leduc action")
        policy.action_probability_array[:] = matrix
        return float(exploitability.exploitability(game, policy))
    if name == "plo4":
        from research.cd_cfr.plo_river_campaign import fixture, exact_gap
        spec = fixture_spec(name)
        game = fixture(spec["spot"], hands=spec["hands"])
        if json.dumps(game["identity"], sort_keys=True) != json.dumps(spec["identity"], sort_keys=True):
            raise ValueError("PLO4 fixture identity mismatch")
        p = artifact["probabilities"]
        if len(p) != 4*game["hands"] or any(not math.isfinite(v) or not 0 <= v <= 1 for v in p):
            raise ValueError("invalid PLO4 probabilities")
        return float(exact_gap(game, p))/2
    raise ValueError("unsupported fixture")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("solve", "verify"))
    parser.add_argument("--game-manifest", type=Path, required=True)
    parser.add_argument("--fixture", choices=("leduc", "plo4"))
    parser.add_argument("--algorithm", choices=("cfr", "cfr_plus"))
    parser.add_argument("--seconds", type=float)
    parser.add_argument("--replay-iterations", type=int)
    parser.add_argument("--solver-output", type=Path, required=True)
    parser.add_argument("--strategy-artifact", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.mode == "solve":
        validate_manifest(args.game_manifest, args.fixture)
        artifact, iterations, elapsed = solve(args.fixture, args.algorithm, args.seconds, args.replay_iterations)
        args.strategy_artifact.write_text(json.dumps(artifact, sort_keys=True, allow_nan=False) + "\n")
        args.solver_output.write_text(json.dumps({"algorithm": args.algorithm, "iterations": iterations,
            "solve_seconds": elapsed, "quality_estimate_source": "verifier", "quality": {"metric": "exploitability", "direction": "lower_is_better",
            "estimate": None, "method": "independent best response", "target": .05}},
            sort_keys=True, allow_nan=False) + "\n")
    else:
        if not args.output:
            parser.error("verify requires --output")
        artifact = json.loads(args.strategy_artifact.read_text())
        validate_manifest(args.game_manifest, artifact["fixture"])
        quality = verify(artifact)
        declared = json.loads(args.solver_output.read_text())["quality"]["estimate"]
        if declared is not None and not math.isclose(quality, declared, rel_tol=1e-10, abs_tol=1e-10):
            raise ValueError("frozen policy quality mismatch")
        args.output.write_text(json.dumps({"status": "verified", "exploitability": quality,
            "verifier": "OpenSpiel BR" if json.loads(args.strategy_artifact.read_text())["fixture"] == "leduc"
                        else "exact rational weighted PLO4 BR",
            "limitations": ["bounded fixture only"]}, sort_keys=True, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
