"""Replay complete native #789 A/B/C policies in the independent PLO4 tree."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess  # nosec B404

from .plo4_full_modes import FullGame, specification
from .plo4_frozen_response import _drift, _street_summary
from .plo4_modes import TURNS, RIVERS, is_lock
from .plo4_vector_control import HANDS

HANDS_SWAPPED = (HANDS[1], HANDS[0])
ACTION = {"C": "check", "B": "bet_pot", "F": "fold", "K": "call"}
TOL = 1e-8


def load_profile(path, game):
    profile = ({}, {})
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != ["player", "street", "turn", "river", "history", "hand", "p0"]:
            raise ValueError("unexpected native profile columns")
        for row in reader:
            p, street, t, r, h = (int(row[k]) for k in ("player", "street", "turn", "river", "hand"))
            if p not in (0, 1) or street not in (0, 1, 2) or t not in (0, 1) or r not in (0, 1) or h not in (0, 1):
                raise ValueError("invalid native profile index")
            try:
                history = tuple(ACTION[c] for c in row["history"])
            except KeyError as error:
                raise ValueError("invalid native action") from error
            key = (p, HANDS_SWAPPED[p][h], history, TURNS[t] if street >= 1 else "",
                   RIVERS[r] if street >= 2 else "")
            prob = float(row["p0"])
            if key not in game.infos[p] or key in profile[p] or not math.isfinite(prob) or not 0 <= prob <= 1:
                raise ValueError("unknown, duplicate or invalid native policy row")
            profile[p][key] = (prob, 1 - prob)
    if any(set(profile[p]) != set(game.infos[p]) for p in (0, 1)):
        raise ValueError("native profile does not cover every information set")
    return profile


def realization(game, player, policy):
    plan = [0.] * game.n[player]
    plan[0] = 1.
    for key, (parent, actions, ids) in game.infos[player].items():
        if len(actions) != 2:
            raise ValueError("expected binary action tree")
        for index, probability in zip(ids, policy[key]):
            plan[index] = plan[parent] * probability
    return plan


def response_value(game, player, opponent, locked=False):
    """Backward sequence response after summing hidden opponent/chance mass."""
    plan = realization(game, 1 - player, opponent)
    values = [0.] * game.n[player]
    for a, b, weight in game.entries:
        if player == 0:
            values[a] += weight * plan[b]
        else:
            values[b] -= weight * plan[a]
    for key, (parent, _, ids) in reversed(list(game.infos[player].items())):
        if locked and is_lock(key):
            fold = (.8, .2)[HANDS_SWAPPED[0].index(key[1])]
            value = fold * values[ids[0]] + (1 - fold) * values[ids[1]]
        else:
            value = max(values[i] for i in ids)
        values[parent] += value
    return values[0]


def make_report(paths):
    game = FullGame(TURNS, RIVERS, HANDS_SWAPPED)
    policies = [load_profile(path, game) for path in paths]
    for key, probs in policies[1][0].items():
        if is_lock(key):
            expected = (.8, .2)[HANDS_SWAPPED[0].index(key[1])]
            if abs(probs[0] - expected) > TOL:
                raise ValueError("B lock does not match the declared policy")
    if policies[1][1] != policies[2][1]:
        raise ValueError("C opponent is not frozen to B at every information set")
    modes, infos = {}, []
    for mode, policy in zip("ABC", policies):
        root, rows, _ = game.evaluate(policy)
        x, y = [realization(game, p, policy[p]) for p in (0, 1)]
        sequence_ev = sum(w * x[a] * y[b] for a, b, w in game.entries)
        if abs(root - sequence_ev) > TOL:
            raise ValueError("independent sequence and tree valuation disagree")
        free = [max(0., response_value(game, 0, policy[1]) - root),
                max(0., response_value(game, 1, policy[0]) + root)]
        legal0 = max(0., response_value(game, 0, policy[1], locked=(mode == "B")) - root)
        if legal0 > .050001 or (mode != "C" and free[1] > .050001):
            raise ValueError(f"{mode} exceeds native convergence tolerance")
        target = sum(row["reach"] for row in rows if is_lock(
            (row["player"], row["hand"], row["history"], row["turn"], row["river"])))
        modes[mode] = {"root_oop_ev_bb": root, "root_ip_ev_bb": -root,
                       "target_path_probability": target,
                       "admissible_oop_gain_bb": legal0,
                       "unrestricted_gain_bb": free, "street_decisions": _street_summary(rows)}
        infos.append(rows)
    spec = specification(TURNS, RIVERS, HANDS_SWAPPED)
    return {"schema": "plo4-native-abc-report/v1", "specification": spec,
            "fixture_sha256": hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
            "profile_sha256": {m: hashlib.sha256(p.read_bytes()).hexdigest() for m, p in zip("ABC", paths)},
            "ordered_deals": len(game.deals), "tolerance_bb": .05, "modes": modes,
            "range_drift_a_b": _drift(infos[0], infos[1]), "range_drift_b_c": _drift(infos[1], infos[2]),
            "root_change_b_minus_a_bb": modes["B"]["root_oop_ev_bb"] - modes["A"]["root_oop_ev_bb"],
            "scope": "restricted swapped 2x2 PLO4, no raises; C freezes B opponent"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, required=True, help="built test_plo4_multistreet_abc")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    if any(args.output_dir.iterdir()):
        parser.error("output directory must be empty")
    prefix = args.output_dir.resolve() / "profile-"
    env = os.environ.copy()
    env["PE_WAVE1_PROFILE_PREFIX"] = str(prefix)
    # The caller explicitly supplies the trusted native test executable.
    native_command = [str(args.native.resolve())]
    proc = subprocess.run(native_command, cwd=args.output_dir.resolve(), env=env, capture_output=True, text=True, timeout=180, check=True)  # nosec B603  # nosemgrep
    result = make_report([Path(str(prefix) + m + ".csv") for m in "ABC"])
    for m in "ABC":
        match = re.search(rf"ABC {m} iterations \d+ root ([-\d.]+) gaps ([-\d.]+) ([-\d.]+)", proc.stdout)
        row = result["modes"][m]
        if not match or abs(float(match[1]) - row["root_oop_ev_bb"]) > TOL:
            raise ValueError(f"{m} native root does not match independent replay")
        expected = (row["admissible_oop_gain_bb"], row["unrestricted_gain_bb"][1])
        if any(abs(float(measured) - independent) > TOL
               for measured, independent in zip(match.groups()[1:], expected)):
            raise ValueError(f"{m} native deviation gains do not match independent replay")
        reach = re.search(rf"ABC {m} target reach ([-\d.]+)", proc.stdout)
        if not reach or abs(float(reach[1]) - row["target_path_probability"]) > TOL:
            raise ValueError(f"{m} native target reach does not match independent replay")
    (args.output_dir / "report.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(args.output_dir / "report.json")


if __name__ == "__main__":
    main()
