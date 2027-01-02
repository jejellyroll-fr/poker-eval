"""Independent, bounded Python BR for the single-size PLO4 river CUDA benchmark.

The default game contract is pot=2, stack=4, bet=pot, no raises, no rake.
An explicit game can specify other equal stacks greater than the pot.
No native evaluator, traversal, or best response is called.
"""
import hashlib
import math
import struct
from pathlib import Path

from research.sequence_form.plo_reference import RANKS, SUITS, omaha_high_rank

MAX_COMBOS = 128


def cards(text, count):
    if not isinstance(text, str) or len(text) != 2 * count:
        raise ValueError("invalid card count")
    result = tuple(text[i:i + 2] for i in range(0, len(text), 2))
    if len(set(result)) != count or any(c[0] not in RANKS or c[1] not in SUITS for c in result):
        raise ValueError("invalid cards")
    return result


def card_mask(hand):
    return sum(1 << (RANKS.index(c[0]) + 13 * SUITS.index(c[1])) for c in hand)


def parse_range(value, board):
    text = Path(value[1:]).read_text() if value.startswith("@") else value
    entries = []
    for token in text.split(","):
        parts = token.strip().split(":")
        if len(parts) not in (1, 2):
            raise ValueError("invalid range entry")
        hand = cards(parts[0], 4)
        weight = float(parts[1]) if len(parts) == 2 else 1.0
        if set(hand).intersection(board) or not math.isfinite(weight) or weight < 0:
            raise ValueError("invalid range cards or weight")
        entries.append((card_mask(hand), hand, weight))
    entries.sort()
    if (not 1 <= len(entries) <= MAX_COMBOS or len({e[0] for e in entries}) != len(entries)
            or not any(e[2] > 0 for e in entries)):
        raise ValueError("unsupported or duplicate range")
    return entries


def range_hash(entries):
    text = f"pe-plo4-weighted-range/v1|{len(entries)}|"
    for mask, _, weight in entries:
        indices = ",".join(str(i) for i in range(52) if mask & (1 << i))
        bits = struct.unpack(">Q", struct.pack(">d", weight))[0]
        text += f"[{indices}]:{bits:016x};"
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def validate_tree(tree, profile, board, ranges, game=None):
    pot, stack = (2, 4) if game is None else (game["pot"], game["stack"])
    if (type(pot) not in (int, float) or type(stack) not in (int, float) or
            not math.isfinite(pot) or not math.isfinite(stack) or not 0 < pot < stack):
        raise ValueError("unsupported pot or stack")
    if (tree["schema"] != "pe-plo4-river-tree/v1" or tree["seats"] != 2
            or set(cards(tree["board"].replace(",", ""), 5)) != set(board)
            or set(profile["board"]) != set(board)
            or tree["pot"] != pot or tree["stacks"] != [stack, stack]
            or tree["invested"] != [0, 0] or tree["bet_fractions"] != [1]
            or tree["raise_fractions"] != [] or tree["all_in_action"]
            or tree["rake"]["fraction"] != 0 or tree["rake"]["cap"] != 0
            or tree["pot_limit"] is not True or not 0 < tree["min_raise"] <= pot
            or (game is None and tree["min_raise"] != 2)
            or tree.get("rounding_chip", 0) != 0
            or type(tree["first_to_act"]) is not int or tree["first_to_act"] not in (0, 1)
            or profile["schema"] != "pe-plo4-frozen-strategy/v1"
            or profile["tree_hash"] != tree["tree_hash"]
            or profile["range_hashes"] != [range_hash(r) for r in ranges]
            or profile["combo_width"] != max(map(len, ranges))):
        raise ValueError("unsupported tree or policy identity")
    first = tree["first_to_act"]
    # Reconstruct the public tree from the benchmark contract.
    spec = {
        "r": (first, ["check", "bet:1"]),
        "r/check": (1 - first, ["check", "bet:1"]),
        "r/check/bet:1": (first, ["fold", "call"]),
        "r/bet:1": (1 - first, ["fold", "call"]),
    }
    terminals = {"r/check/check", "r/check/bet:1/fold", "r/check/bet:1/call",
                 "r/bet:1/fold", "r/bet:1/call"}
    nodes = {n["path"]: n for n in tree["nodes"]}
    if len(nodes) != len(tree["nodes"]) or set(nodes) != set(spec) | terminals:
        raise ValueError("unexpected tree paths")
    if len({n["id"] for n in nodes.values()}) != len(nodes):
        raise ValueError("duplicate node id")
    rows = {r["path"]: r for r in profile["decisions"]}
    if len(rows) != len(profile["decisions"]) or set(rows) != set(spec):
        raise ValueError("unexpected policy coverage")
    for path in terminals:
        if nodes[path]["terminal"] is not True:
            raise ValueError("invalid terminal")
        kind = "fold" if path.endswith("/fold") else "showdown"
        bettor = first if path.startswith("r/bet:1/") else 1 - first
        winner = bettor if kind == "fold" else None
        if nodes[path]["terminal_kind"] != kind or nodes[path]["winner"] != winner:
            raise ValueError("invalid terminal outcome")
    for path, (player, actions) in spec.items():
        node, row = nodes[path], rows[path]
        if (node["terminal"] is not False or node["player"] != player
                or [a["id"] for a in node["actions"]] != actions
                or [a["child"] for a in node["actions"]] != [nodes[path + "/" + a]["id"] for a in actions]
                or row["node"] != node["id"] or row["player"] != player
                or row["action_ids"] != actions):
            raise ValueError("invalid decision identity")
        for action in node["actions"]:
            kind = "bet" if action["id"] == "bet:1" else action["id"]
            amount = pot if kind in ("bet", "call") else 0
            if (action["kind"] != kind or action["amount"] != amount
                    or action["to"] != amount or action["all_in"] is not False):
                raise ValueError("invalid action amount")
        probabilities = row["probabilities"]
        if len(probabilities) != len(actions) or any(
                len(p) != profile["combo_width"] for p in probabilities):
            raise ValueError("invalid policy shape")
        for i in range(len(ranges[player])):
            values = [p[i] for p in probabilities]
            if (any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1
                    for v in values) or abs(math.fsum(values) - 1) > 1e-8):
                raise ValueError("invalid policy probability")
    return first, spec, rows


def evaluate(board_text, range_texts, tree, profile, game=None):
    board = cards(board_text, 5)
    ranges = [parse_range(value, board) for value in range_texts]
    first, spec, rows = validate_tree(tree, profile, board, ranges, game)
    pot = 2 if game is None else game["pot"]
    ranks = [[omaha_high_rank(hand, board) for _, hand, _ in r] for r in ranges]
    # Scale each range before multiplying to avoid overflow.
    scale = [max(e[2] for e in r) for r in ranges]
    pairs = []
    for i, (mask0, _, w0) in enumerate(ranges[0]):
        for j, (mask1, _, w1) in enumerate(ranges[1]):
            if mask0 & mask1 or not w0 or not w1:
                continue
            sign = (ranks[0][i] > ranks[1][j]) - (ranks[0][i] < ranks[1][j])
            weight = (w0 / scale[0]) * (w1 / scale[1])
            pairs.append((i, j, sign, weight))
    mass = math.fsum(p[3] for p in pairs)
    if not mass > 0:
        raise ValueError("no compatible positive range mass")
    pairs = [(i, j, sign, w / mass) for i, j, sign, w in pairs if w > 0]

    def payoff(path, sign):
        # Utilities sum to the initial pot. Betting contributions are netted out.
        if path == "r/check/check":
            return pot if sign > 0 else 0 if sign < 0 else pot / 2
        if path.endswith("/call"):
            return 2 * pot if sign > 0 else -pot if sign < 0 else pot / 2
        if path.endswith("/fold"):
            bettor = first if path == "r/bet:1/fold" else 1 - first
            return pot if bettor == 0 else 0
        raise ValueError("unknown terminal")

    def probability(path, action, i, j):
        player = spec[path][0]
        return rows[path]["probabilities"][action][(i, j)[player]]

    def policy_value(path, i, j, sign):
        if path not in spec:
            return payoff(path, sign)
        return math.fsum(probability(path, a, i, j) * policy_value(path + "/" + name, i, j, sign)
                         for a, name in enumerate(spec[path][1]))

    value0 = math.fsum(w * policy_value("r", i, j, sign) for i, j, sign, w in pairs)

    def best_response(hero, path, reach):
        # Values are weighted by chance and opponent reach, grouped by the hero's hand.
        if path not in spec:
            values = [0.0] * len(ranges[hero])
            for i, j, sign, w in reach:
                u0 = payoff(path, sign)
                values[(i, j)[hero]] += w * (u0 if hero == 0 else pot - u0)
            return values
        player, actions = spec[path]
        children = []
        for a, name in enumerate(actions):
            child_reach = reach if player == hero else [
                    (i, j, sign, w * probability(path, a, i, j)) for i, j, sign, w in reach]
            children.append(best_response(hero, path + "/" + name, child_reach))
        combine = max if player == hero else sum
        return [combine(values) for values in zip(*children)]

    br = [math.fsum(best_response(hero, "r", pairs)) for hero in (0, 1)]
    gaps = [br[0] - value0, br[1] - (pot - value0)]
    return {"policy_value_chips": [value0, pot - value0], "br_gap_chips": gaps,
            "exploitability_chips": math.fsum(gaps) / 2}
