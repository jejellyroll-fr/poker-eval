"""Ablate witness coverage and reach filtering on bounded PLO4 rivers."""
import argparse
import json
import platform

from .plo4 import NAMES, load_game, run


def experiment(rounds=200):
    if type(rounds) is not int or rounds < 1:
        raise ValueError("positive rounds required")
    cases = []
    for name in NAMES:
        game = load_game(name)
        target = float(game["half"]) * .02
        variants = []
        for selection in ("all", "policy", "uniform", "best_response"):
            for floor in (1e-12, .001, .01):
                result = run(game, "advantage", rounds=rounds, witness_set=selection, min_reach=floor)
                snapshots = [{k: row[k] for k in ("stage", "mapping", "original_nashconv_chips",
                             "abstract_nashconv_chips", "bucket_count", "policy_sha256", "seconds")}
                             for row in result["snapshots"]]
                best = snapshots[result["best_stage"]]
                variants.append({"witness_set": selection, "min_reach": floor,
                                 "best_stage": result["best_stage"], "snapshots": snapshots,
                                 "target_reached": best["original_nashconv_chips"] <= target,
                                 "seconds": result["seconds"]})
        cases.append({"board": name, "target_nashconv_chips": target,
                      "split": "development" if name == NAMES[0] else "held_out",
                      "variants": variants})
    return {"schema": "cgar-witness-stress/v1", "platform": platform.platform(),
            "rounds_per_candidate": rounds, "score": "centered action advantage",
            "evaluation": "independent original-game exact rational BR", "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=200)
    args = parser.parse_args()
    print(json.dumps(experiment(args.rounds), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
