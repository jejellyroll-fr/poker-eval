"""Independent sequence-form reference for the native blocked river-raise fixture."""
import json
from itertools import product

from .plo4 import Betting, FLOP, shares
from .plo4_full_modes import maximin
from .plo4_modes import Game, RIVERS, TURNS, is_lock
from .plo4_river_verify import evaluate

HANDS = ((("Ah", "Qc", "Jd", "Tc"), ("3c", "4h", "7s", "8h")),
         (("Kc", "Kh", "9c", "9h"), ("Ah", "As", "8d", "4c")))


def solve(all_street_raises=False, include_half=False, swap_seats=False):
    hands = HANDS[::-1] if swap_seats else HANDS
    deals = []
    pairs = [(a, b) for a, b in product(*hands) if len(set((*FLOP, *a, *b))) == 11]
    if len(pairs) != 3:
        raise ArithmeticError("unexpected private support")
    for pair in pairs:
        dead = set((*FLOP, *pair[0], *pair[1]))
        turns = [t for t in TURNS if t not in dead]
        for t in turns:
            rivers = [r for r in RIVERS if r not in dead and r != t]
            for r in rivers:
                w = 1 / len(pairs) / len(turns) / len(rivers)
                share = shares(*pair, (*FLOP, t, r))
                deals.append((hands[0].index(pair[0]), hands[1].index(pair[1]),
                              t, r, share, w))
    if all_street_raises or include_half:
        from .plo4_full_modes import FullGame
        from .plo4_river_raise import betting_tree
        game = FullGame(hands=hands, deals=deals,
                        betting_tree=betting_tree(all_street_raises=all_street_raises,
                                                  include_half=include_half))
    else:
        game = Game.__new__(Game)
        game.infos, game.n, game.entries, game.roots = ({}, {}), [1, 1], [], []
        for i, j, t, r, share, w in deals:
            game.roots.append((w, game._build(Betting(), (hands[0][i], hands[1][j]),
                                               (t, r), share, (), (0, 0), w)))
    payoff, flows = game.matrices()
    locks = {}
    for key, (_, actions, _) in game.infos[0].items():
        if is_lock(key):
            fold = (0.8, 0.2)[hands[0].index(key[1])]
            locks[key] = tuple({"fold": fold, "call": 1 - fold,
                                "raise_pot": 0.}[a] for a in actions)
    if not locks:
        raise ArithmeticError("missing lock")
    results = {}
    for label, flow in (("A", flows[0]), ("B", game.constrain(flows, 0, locks))):
        x, lower = maximin(payoff, flow, flows[1])
        y, negative_upper = maximin(-payoff.T, flows[1], flow)
        if abs(lower + negative_upper) > 1e-8:
            raise ArithmeticError("LP gap exceeds tolerance")
        policies = (game.policy(0, x), game.policy(1, y))
        if label == "B":
            policies[0].update(locks)
        options = dict(all_street_raises=all_street_raises, include_half=include_half)
        root = evaluate(hands, TURNS, RIVERS, policies, **options)
        legal = evaluate(hands, TURNS, RIVERS, policies, 0,
                         locks if label == "B" else None, **options)
        opponent = evaluate(hands, TURNS, RIVERS, policies, 1, **options)
        if max(abs(root - lower), abs(legal - root), abs(opponent - root)) > 1e-8:
            raise ArithmeticError("independent state-tree mismatch")
        results[label] = root
    raise_streets = sorted({2 if key[4] else 1 if key[3] else 0
                            for infos in game.infos for key, (_, actions, _) in infos.items()
                            if "raise_pot" in actions})
    half_bet_streets = sorted({2 if key[4] else 1 if key[3] else 0
                               for infos in game.infos for key, (_, actions, _) in infos.items()
                               if "bet_half" in actions})
    return {"compatible_pairs": len(pairs), "ordered_deals": len(deals),
            "all_street_raises": all_street_raises, "include_half": include_half,
            "raise_streets": raise_streets,
            "half_bet_streets": half_bet_streets,
            "root_oop_ev_bb": results, "tolerance_bb": 1e-8}


if __name__ == "__main__":
    print(json.dumps(solve(), sort_keys=True))
