"""Export portable rational economics and witnesses for the weighted PLO4 fixture."""
import argparse
from fractions import Fraction as F
import hashlib
import json
from pathlib import Path

from . import weighted
from .oracle import ACTIONS, evaluate, solve_group

OUTPUT = Path(__file__).with_name("weighted_economics_v1.json")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def key_data(key):
    board, hand = key
    return {"board": list(board), "oop_hand_index": hand}


def encode_policy(rows, policy):
    return [{**key_data(row.key), "probabilities": list(map(str, policy[row.key]))} for row in rows]


def dual_value(rows, target, multiplier, maximize):
    """Lagrange bound for the weighted fold equality."""
    total = sum(row.weight for row in rows)
    choose = max if maximize else min
    return sum(row.weight * choose(value + multiplier * (target - int(action == "fold"))
                                  for action, value in zip(row.actions, row.values))
               for row in rows) / total


def dual_certificate(rows, target, maximize):
    # The piecewise-linear bound changes slope only at action intersections.
    candidates = {F(0)}
    for row in rows:
        for action, value in zip(row.actions[1:], row.values[1:]):
            candidates.add(row.values[0] - value)
    choose = min if maximize else max
    multiplier = choose(sorted(candidates), key=lambda x: dual_value(rows, target, x, maximize))
    return {"multiplier": str(multiplier), "bound_bb": str(dual_value(rows, target, multiplier, maximize))}


def export():
    rows = weighted.fixture()
    spec = weighted.specification()
    target = F(4, 5)
    fixed = {row.key: (target, 1 - target, F(0)) for row in rows}
    pooled = solve_group(rows, target)
    minimum = solve_group(rows, target, maximize=False)
    by_board = {board: solve_group([row for row in rows if row.key[0] == board], target)
                for board in weighted.BOARDS}
    board_policy = {key: p for result in by_board.values() for key, p in result["policy"].items()}
    economics = {"game": spec, "actions": ACTIONS,
                 "history": "check/check, check/check, check/bet_pot",
                 "denominator": "weighted facing-bet mass",
                 "fold_target": str(target),
                 "rows": [{**key_data(row.key), "facing_weight": str(row.weight),
                           "action_value_bb": dict(zip(ACTIONS, map(str, row.values)))} for row in rows]}
    # Round-trip tuples to portable JSON arrays before hashing.
    economics = json.loads(canonical(economics))
    witnesses = {}
    for name, policy in (("fixed", fixed), ("per_board", board_policy),
                         ("pooled_max", pooled["policy"]), ("pooled_min", minimum["policy"])):
        value, rate = evaluate(rows, policy)
        witnesses[name] = {"value_bb": str(value), "fold_rate": str(rate),
                           "policy": encode_policy(rows, policy)}
    certificates = {
        "pooled_max": dual_certificate(rows, target, True),
        "pooled_min": dual_certificate(rows, target, False),
        "per_board": [{"board": list(board), **dual_certificate(
            [row for row in rows if row.key[0] == board], target, True)} for board in weighted.BOARDS]}
    return {"schema": "conditional-fold-portable/v1", "economics": economics,
            "economics_sha256": digest(economics), "witnesses": witnesses, "optimality": certificates}


def verify(document):
    """Check witness arithmetic using only the exported rows and rational numbers."""
    if document["schema"] != "conditional-fold-portable/v1":
        raise ValueError("unsupported schema")
    e = document["economics"]
    if digest(e) != document["economics_sha256"] or e["actions"] != list(ACTIONS):
        raise ValueError("economics identity mismatch")
    def key(row):
        return tuple(row["board"]), row["oop_hand_index"]
    rows = {key(row): row for row in e["rows"]}
    if len(rows) != len(e["rows"]):
        raise ValueError("duplicate economics row")
    target = F(e["fold_target"])
    total = sum(F(row["facing_weight"]) for row in rows.values())
    if total <= 0 or not 0 <= target <= 1:
        raise ValueError("invalid exposure or target")
    if set(document["witnesses"]) != {"fixed", "per_board", "pooled_max", "pooled_min"}:
        raise ValueError("incomplete witnesses")
    witness_values = {}
    board_values = {}
    for name, witness in document["witnesses"].items():
        policy = {key(row): tuple(map(F, row["probabilities"])) for row in witness["policy"]}
        if len(policy) != len(witness["policy"]) or set(policy) != set(rows):
            raise ValueError("incomplete policy")
        value = fold = F(0)
        boards = {}
        for k, row in rows.items():
            p = policy[k]
            weight = F(row["facing_weight"])
            if len(p) != len(ACTIONS) or min(p) < 0 or sum(p) != 1 or weight < 0:
                raise ValueError("invalid policy or weight")
            value += weight * sum(prob * F(row["action_value_bb"][action])
                                  for action, prob in zip(ACTIONS, p))
            fold += weight * p[0]
            mass, folded = boards.get(k[0], (F(0), F(0)))
            boards[k[0]] = mass + weight, folded + weight * p[0]
            old_value = board_values.get((name, k[0]), F(0))
            board_values[name, k[0]] = old_value + weight * sum(
                prob * F(row["action_value_bb"][action]) for action, prob in zip(ACTIONS, p))
            if name == "fixed" and p != (target, 1 - target, F(0)):
                raise ValueError("fixed policy mismatch")
        if value / total != F(witness["value_bb"]) or fold / total != F(witness["fold_rate"]):
            raise ValueError("witness value mismatch")
        if fold / total != target or (name == "per_board" and any(
                mass <= 0 or folded / mass != target for mass, folded in boards.values())):
            raise ValueError("fold constraint violated")
        witness_values[name] = value / total
    def bound(subset, proof, maximize):
        multiplier = F(proof["multiplier"])
        mass = sum(F(row["facing_weight"]) for row in subset)
        if mass <= 0:
            raise ValueError("zero certificate mass")
        choose = max if maximize else min
        value = sum(F(row["facing_weight"]) * choose(
            F(row["action_value_bb"][action]) + multiplier * (target - int(action == "fold"))
            for action in ACTIONS) for row in subset) / mass
        if value != F(proof["bound_bb"]):
            raise ValueError("invalid dual bound")
        return value

    proofs = document["optimality"]
    if set(proofs) != {"pooled_max", "pooled_min", "per_board"}:
        raise ValueError("incomplete optimality proof")
    for name in ("pooled_max", "pooled_min"):
        if bound(list(rows.values()), proofs[name], name == "pooled_max") != witness_values[name]:
            raise ValueError("pooled optimality gap")
    board_proofs = {tuple(p["board"]): p for p in proofs["per_board"]}
    boards = {k[0] for k in rows}
    if len(board_proofs) != len(proofs["per_board"]) or set(board_proofs) != boards:
        raise ValueError("incomplete board proofs")
    for board in boards:
        subset = [row for k, row in rows.items() if k[0] == board]
        mass = sum(F(row["facing_weight"]) for row in subset)
        if bound(subset, board_proofs[board], True) * mass != board_values["per_board", board]:
            raise ValueError("per-board optimality gap")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.verify:
        verify(json.loads(args.verify.read_text()))
        print("Portable witness arithmetic verified")
    else:
        document = export()
        verify(document)
        text = json.dumps(document, indent=2, allow_nan=False) + "\n"
        if args.output:
            with args.output.open("x") as stream:
                stream.write(text)
        else:
            print(text, end="")


if __name__ == "__main__":
    main()
