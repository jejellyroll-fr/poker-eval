"""Independent state-tree evaluation for the bounded river-raise experiment.

This evaluator uses betting states and showdown ranks directly. It does not
use sequence matrices, the compiled tree, or the LP response routines.
"""
from collections import defaultdict
from itertools import product

from .plo4 import Betting, FLOP, shares


def evaluate(hands, turns, rivers, policies, responder=None, locks=None,
             prefix=(), turn=None, all_street_raises=False, include_half=False):
    """Enumerate chance and actions, optimizing at responder information sets."""
    worlds = []
    for a, b in product(*hands):
        dead = set((*FLOP, *a, *b))
        if len(dead) != 11:
            continue
        legal_turns = [t for t in turns if t not in dead]
        for dealt_turn in legal_turns:
            legal_rivers = [r for r in rivers if r not in dead and r != dealt_turn]
            for river in legal_rivers:
                share = shares(a, b, (*FLOP, dealt_turn, river))
                worlds.append(((a, b), (dealt_turn, river), share,
                               1 / len(legal_turns) / len(legal_rivers)))
    # Uniform compatible private deals, followed by uniform legal runouts.
    compatible = sum(1 for a, b in product(*hands)
                     if len(set((*FLOP, *a, *b))) == 11)
    if not compatible:
        raise ValueError("no compatible deals")
    worlds = [(h, b, s, w / compatible) for h, b, s, w in worlds]
    if turn is not None:
        worlds = [(h, b, s, w) for h, b, s, w in worlds if b[0] == turn]
        mass = sum(w for _, _, _, w in worlds)
        if not mass:
            raise ValueError("unreachable turn")
        worlds = [(h, b, s, w / mass) for h, b, s, w in worlds]
    locks = locks or {}

    def visit(state, history, cases):
        if not cases:
            return 0.
        if state.terminal:
            return sum(w * float(state.payoff(s)[0]) for _, _, s, w in cases)
        # Public cards become observable only on the corresponding street.
        groups = defaultdict(list)
        for h, board, share, weight in cases:
            groups[board[:state.street]].append((h, board, share, weight))
        if len(groups) > 1:
            return sum(visit(state, history, group) for group in groups.values())
        player = state.actor
        actions = tuple(a for a in state.actions()
                        if a in ("check", "bet_pot", "fold", "call")
                        or (include_half and a == "bet_half")
                        or (a == "raise_pot" and (state.street == 2 or all_street_raises)))
        if not actions:
            raise ValueError("no legal actions")
        def key_for(hand, board):
            return (player, hand, history, board[0] if state.street >= 1 else "",
                    board[1] if state.street >= 2 else "")

        if player == responder:
            by_hand = defaultdict(list)
            for case in cases:
                by_hand[case[0][player]].append(case)
            total = 0.
            for hand, group in by_hand.items():
                key = key_for(hand, group[0][1])
                if key not in locks:
                    values = [visit(state.apply(a), history + (a,), group) for a in actions]
                    total += max(values) if player == 0 else min(values)
                else:
                    probs = locks[key]
                    for action, probability in zip(actions, probs):
                        if probability:
                            weighted = [(h, b, s, w * probability) for h, b, s, w in group]
                            total += visit(state.apply(action), history + (action,), weighted)
            return total

        # Keep hidden hands together when following a fixed policy. Splitting
        # them here would disclose the opponent's cards to a later responder.
        branches = [[] for _ in actions]
        for hand_pair, board, share, weight in cases:
            hand = hand_pair[player]
            key = key_for(hand, board)
            probs = policies[player][key]
            if len(probs) != len(actions) or abs(sum(probs) - 1) > 1e-8:
                raise ValueError("invalid behavioral policy")
            for i, probability in enumerate(probs):
                if probability:
                    branches[i].append((hand_pair, board, share, weight * probability))
        return sum(visit(state.apply(action), history + (action,), branch)
                   for action, branch in zip(actions, branches) if branch)

    state = Betting()
    for action in prefix:
        state = state.apply(action)
    return visit(state, tuple(prefix), worlds)
