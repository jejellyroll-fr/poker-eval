"""Compare bounded PLO4 strategic games with expanded action and chance coverage."""
import argparse
from collections import defaultdict
import hashlib
import json

from .plo4_modes import Game, RIVERS, TURNS, solve_modes
from .plo4 import FLOP, RANGES


def street_values(rows):
    """Decision-visit weighted values and action frequencies, by player and street."""
    groups = defaultdict(lambda: {"reach": 0., "ev": 0., "actions": defaultdict(float)})
    for row in rows:
        group = groups[row["player"], row["street"]]
        mass = row["reach"]
        group["reach"] += mass
        group["ev"] += mass * sum(p * v for p, v in zip(row["policy"], row["conditional_action_ev"]))
        for action, probability in zip(row["actions"], row["policy"]):
            group["actions"][action] += mass * probability
    return [{"player": p, "street": s, "decision_visit_mass": g["reach"],
             "conditional_ev_bb": g["ev"] / g["reach"],
             "action_frequencies": {a: v / g["reach"] for a, v in g["actions"].items()}}
            for (p, s), g in sorted(groups.items())]


def range_drift(reference, candidate):
    """Total variation of acting-player hands at each common public decision."""
    def distributions(rows):
        groups = defaultdict(dict)
        for row in rows:
            key = (row["player"], row["history"], row["turn"], row["river"])
            groups[key][row["hand"]] = row["reach"]
        return groups

    a, b = distributions(reference), distributions(candidate)
    result = []
    for key in sorted(a.keys() | b.keys()):
        x, y = a.get(key, {}), b.get(key, {})
        sx, sy = sum(x.values()), sum(y.values())
        tv = (sum(abs(x.get(h, 0.) / sx - y.get(h, 0.) / sy)
                  for h in sorted(x.keys() | y.keys())) / 2 if sx and sy else None)
        result.append({"player": key[0], "history": key[1], "turn": key[2], "river": key[3],
                       "reference_reach": sx, "candidate_reach": sy, "total_variation": tv})
    return result


def summarize(result, full=False):
    modes = result["modes"]
    reference = modes["A"]["information_sets"]
    out = {}
    for name, mode in modes.items():
        rows = mode["information_sets"]
        drift = range_drift(reference, rows)
        encoded = json.dumps(drift, sort_keys=True, separators=(",", ":")).encode()
        out[name] = {k: v for k, v in mode.items()
                     if k not in ("information_sets", "public_reach")}
        ranked = sorted((r for r in drift if r["total_variation"] is not None),
                        key=lambda r: -r["total_variation"])
        out[name].update(streets=street_values(rows),
                         range_drift=drift if full else ranked[:5],
                         range_drift_count=len(drift),
                         undefined_drift_count=len(drift) - len(ranked),
                         range_drift_sha256=hashlib.sha256(encoded).hexdigest())
    return {**{k: v for k, v in result.items() if k != "modes"}, "modes": out}


def run(full=False):
    cases = (
        ("original", TURNS, RIVERS, "river_raise"),
        ("earlier_raises", TURNS, RIVERS, "pot_raises"),
        ("more_cards", (*TURNS, "4c"), (*RIVERS, "5c"), "pot_raises"),
        ("half_pot", (*TURNS, "4c"), (*RIVERS, "5c"), "half_pot_raises"),
    )
    fixture = json.dumps({"flop": FLOP, "ranges": RANGES}, sort_keys=True).encode()
    return {"schema": "issue-789-coverage/v1",
            "fixture_sha256": hashlib.sha256(fixture).hexdigest(),
            "flop": FLOP, "ranges": RANGES, "cases": {
        name: summarize(solve_modes(Game(turns, rivers, menu)), full)
        for name, turns, rivers, menu in cases}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="include all public range drift rows")
    args = parser.parse_args()
    print(json.dumps(run(args.full), indent=2, allow_nan=False))
