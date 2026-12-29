"""Sequence-form projection of the native restricted PLO4 vector control.

The public tree matches test_plo4_multistreet_vector.c. The projection uses
independent Python Omaha ranks and sequence-form flow constraints.
"""
from fractions import Fraction as F
from itertools import product

from .plo4_modes import Game, TURNS, RIVERS
from .plo4_vector_control import HANDS, share


class VectorGame(Game):
    """Uniform disjoint 2x2 hands, two turns and rivers, no raises."""

    def __init__(self):
        self.infos = ({}, {})
        self.n = [1, 1]
        self.entries = []
        self.roots = []
        for i, j, turn, river in product(range(2), range(2), TURNS, RIVERS):
            weight = F(1, 16)
            node = self._visit((i, j), turn, river, 0, 0, 0, 0, F(10),
                               (F(0), F(0)), (), (0, 0), weight)
            self.roots.append((float(weight), node))

    def _visit(self, hands, turn, river, street, actor, checks, owed, pot,
               spent, history, sequences, weight):
        def close(next_pot, next_spent, next_history, next_sequences):
            if street == 2:
                equity = share(*hands, turn, river)
                value = equity * next_pot - next_spent[0] - 5
                self.entries.append((*next_sequences, float(weight * value)))
                return float(value)
            return self._visit(hands, turn, river, street + 1, 0, 0, 0, next_pot,
                               next_spent, next_history, next_sequences, weight)

        p = actor
        key = (p, HANDS[p][hands[p]], history, turn if street >= 1 else "",
               river if street >= 2 else "")
        actions = ("fold", "call") if owed else ("check", "bet_pot")
        if key not in self.infos[p]:
            ids = tuple(range(self.n[p], self.n[p] + 2))
            self.n[p] += 2
            self.infos[p][key] = (sequences[p], actions, ids)
        parent, old_actions, ids = self.infos[p][key]
        if parent != sequences[p] or old_actions != actions:
            raise ValueError("inconsistent information set")
        children = []
        for action, index in zip(actions, ids):
            seq = list(sequences)
            seq[p] = index
            seq = tuple(seq)
            hist = history + (action,)
            if action == "fold":
                value = pot - spent[0] - 5 if p == 1 else -spent[0] - 5
                self.entries.append((*seq, float(weight * value)))
                child = float(value)
            elif action == "call":
                paid = list(spent)
                paid[p] += owed
                child = close(pot + owed, tuple(paid), hist, seq)
            elif action == "check":
                child = (close(pot, spent, hist, seq) if checks else
                         self._visit(hands, turn, river, street, 1-p, 1, 0, pot,
                                     spent, hist, seq, weight))
            else:
                paid = list(spent)
                paid[p] += pot
                child = self._visit(hands, turn, river, street, 1-p, 0, pot, 2*pot,
                                    tuple(paid), hist, seq, weight)
            children.append(child)
        return key, tuple(children)

    def reference_policy(self, locks):
        """The explicit fixed profile used by the native vector regression."""
        from .plo4_modes import is_lock
        result = ({}, {})
        for p in (0, 1):
            for key, (_, actions, _) in self.infos[p].items():
                _, hand, history, _, _ = key
                combo = HANDS[p].index(hand)
                if is_lock(key):
                    probability = F(locks[combo])
                elif actions[0] == "fold":
                    probability = (F(2, 5), F(3, 5))[combo]
                else:
                    probability = (F(1, 4), F(3, 4))[combo]
                result[p][key] = (float(probability), float(1 - probability))
        return result
