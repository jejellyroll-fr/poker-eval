"""Exact best-response smoke for a bounded multiway flop check/jam game."""

import argparse
from dataclasses import dataclass
from fractions import Fraction
from itertools import product
import json
from pathlib import Path

from betting import actions, start_betting, step
from settlement import ModelError, integer
from showdown import showdown


@dataclass(frozen=True)
class Decision:
    player: int
    key: tuple
    children: tuple


def evaluate(node, policy):
    if not isinstance(node, Decision):
        return node
    if len(node.children) == 1:
        return evaluate(node.children[0], policy)
    probability = policy.get(node.key, Fraction(1, 2))
    a, b = (evaluate(child, policy) for child in node.children)
    return tuple((1 - probability) * x + probability * y for x, y in zip(a, b))


def solve(data, max_policies=4096, *, fold_or_allin=False, pot_board_weights=None):
    if not isinstance(data, dict) or set(data) != {"schema", "variant", "button", "ante", "stacks", "deals"}:
        raise ModelError("invalid smoke fixture fields")
    if data["schema"] != "pe-multiboard-multiway-smoke/v1" or data["variant"] not in ("nlhe", "plo4"):
        raise ModelError("unsupported smoke schema or variant")
    stacks, deals = data["stacks"], data["deals"]
    if not isinstance(stacks, list) or not 3 <= len(stacks) <= 6 or not isinstance(deals, list) or not 1 <= len(deals) <= 8:
        raise ModelError("three to six seats and one to eight deals required")
    integer(max_policies, "max_policies", 1, 4096)
    n = len(stacks)
    deck = [r + s for r in "23456789TJQKA" for s in "cdhs"]
    infos = [set() for _ in stacks]
    roots, weights = [], []
    flops = None
    nodes = 0

    def build(state, private, boards, history):
        nonlocal nodes
        nodes += 1
        if nodes > 20000:
            raise ModelError("tree exceeds 20000 nodes")
        if state.status == "uncontested":
            winner = next(p for p in range(n) if p not in state.folded)
            return tuple((sum(state.contributions) if p == winner else 0) - state.contributions[p]
                         for p in range(n))
        if state.status != "betting" or state.street != 0:
            result = showdown(deck, private, [], boards, list(state.contributions), list(state.folded),
                              data["button"], data["variant"], pot_board_weights=pot_board_weights)
            return tuple(result["awards"][p] - state.contributions[p] for p in range(n))
        player = state.pending[0]
        legal = actions(state)
        key = (player, tuple(sorted(private[player])), history)
        if len(legal) == 2:
            infos[player].add(key)
        return Decision(player, key, tuple(build(step(state, action), private, boards, history + (action,))
                                           for action in legal))

    for deal in deals:
        if not isinstance(deal, dict) or set(deal) != {"private", "boards", "weight"}:
            raise ModelError("invalid deal fields")
        private, boards = deal["private"], deal["boards"]
        weight = integer(deal["weight"], "weight", 1, 10**6)
        if not isinstance(private, list) or len(private) != n:
            raise ModelError("one private hand per seat required")
        # Validate even deals whose actions end uncontested.
        showdown(deck, private, [], boards, [1] * n, [], data["button"], data["variant"])
        public = [board[:3] for board in boards]
        if flops is not None and public != flops:
            raise ModelError("all deals must share the public flops")
        flops = public
        state = start_betting(stacks, data["button"], data["ante"],
                              "pl" if data["variant"] == "plo4" else "nl",
                              fold_or_allin=fold_or_allin)
        roots.append(build(state, private, boards, ()))
        weights.append(weight)

    def weighted(policy):
        values = [evaluate(root, policy) for root in roots]
        return tuple(sum(Fraction(w, sum(weights)) * v[p] for w, v in zip(weights, values))
                     for p in range(n))

    keys_by_player, counts = [], []
    for p in range(n):
        keys = sorted(infos[p])
        if len(keys) >= max_policies.bit_length():
            raise ModelError(f"player {p} exceeds the pure-policy budget")
        keys_by_player.append(keys)
        counts.append(2 ** len(keys))
    if nodes * sum(counts) > 20_000_000:
        raise ModelError("policy evaluation exceeds 20000000 node visits")
    baseline = weighted({})
    gaps = []
    for p, keys in enumerate(keys_by_player):
        best = baseline[p]
        for choices in product((Fraction(0), Fraction(1)), repeat=len(keys)):
            best = max(best, weighted(dict(zip(keys, choices)))[p])
        gaps.append(best - baseline[p])
    return {"schema": "pe-multiboard-multiway-smoke-result/v1", "deals": len(deals),
            "nodes": nodes, "pure_policies": counts, "profile_ev": list(map(str, baseline)),
            "unilateral_gaps": list(map(str, gaps)), "units": "net chips",
            "scope": "supplied joint deals, uniform actions, flop check/jam only"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--max-policies", type=int, default=4096)
    args = parser.parse_args()
    try:
        print(json.dumps(solve(json.loads(args.fixture.read_text()), args.max_policies), sort_keys=True))
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(2, f"multiway smoke: {error}\\n")


if __name__ == "__main__":
    main()
