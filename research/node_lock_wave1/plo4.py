"""Independent, bounded PLO4-high reference for issue 789.

AI-assisted original implementation. No production evaluator or solver imports.
All chance and range weights are exact rational numbers.
"""
from collections import Counter
from dataclasses import dataclass, replace
from fractions import Fraction as F
from functools import lru_cache
from itertools import combinations, permutations, product

RANKS = "23456789TJQKA"
SUITS = "cdhs"
DECK = tuple(r + s for r in RANKS for s in SUITS)
FLOP = ("Ks", "9d", "6d")
# Unnormalised weights. Deliberate overlaps test card removal.
RANGES = (
    ((("Kc", "Kh", "9c", "9h"), 3),
     (("Kd", "Ad", "Qd", "Jc"), 2),
     (("Qs", "Js", "Tc", "8c"), 2),
     (("2c", "3h", "5s", "7c"), 1)),
    ((("Kd", "Kc", "Ac", "2d"), 2),
     (("Ah", "Qc", "Jd", "Tc"), 3),
     (("As", "Ad", "Qd", "Td"), 2),
     (("3c", "4h", "7s", "8h"), 1)),
)


@lru_cache(maxsize=400000)
def rank5(cards):
    """Comparable high-hand tuple. Input must contain five distinct cards."""
    if len(cards) != 5 or len(set(cards)) != 5 or any(c not in DECK for c in cards):
        raise ValueError("invalid five-card hand")
    ranks = sorted((RANKS.index(c[0]) + 2 for c in cards), reverse=True)
    counts = Counter(ranks)
    groups = sorted(((n, r) for r, n in counts.items()), reverse=True)
    flush = len({c[1] for c in cards}) == 1
    straight = (ranks[0] if len(counts) == 5 and ranks[0] - ranks[-1] == 4
                else 5 if ranks == [14, 5, 4, 3, 2] else 0)
    if flush and straight:
        return (8, straight)
    if groups[0][0] == 4:
        return (7, groups[0][1], groups[1][1])
    if [g[0] for g in groups] == [3, 2]:
        return (6, groups[0][1], groups[1][1])
    if flush:
        return (5, *ranks)
    if straight:
        return (4, straight)
    if groups[0][0] == 3:
        return (3, groups[0][1], *sorted((r for n, r in groups[1:]), reverse=True))
    if [g[0] for g in groups] == [2, 2, 1]:
        pairs = sorted((r for n, r in groups if n == 2), reverse=True)
        return (2, *pairs, next(r for n, r in groups if n == 1))
    if groups[0][0] == 2:
        return (1, groups[0][1], *sorted((r for n, r in groups[1:]), reverse=True))
    return (0, *ranks)


@lru_cache(maxsize=50000)
def _omaha_sorted(hole, board):
    return max(rank5(tuple(sorted(h + b)))
               for h in combinations(hole, 2)
               for b in combinations(board, 3))


def omaha(hole, board):
    if (len(hole) != 4 or len(board) != 5 or
        len(set(hole) | set(board)) != 9 or any(c not in DECK for c in (*hole, *board))):
        raise ValueError("invalid PLO4 cards")
    return _omaha_sorted(tuple(sorted(hole)), tuple(sorted(board)))


def compatible_pairs(ranges=RANGES, flop=FLOP):
    if len(set(flop)) != 3 or any(c not in DECK for c in flop):
        raise ValueError("invalid flop")
    for hand_range in ranges:
        for hand, weight in hand_range:
            if len(hand) != 4 or len(set(hand)) != 4 or any(c not in DECK for c in hand) or weight <= 0:
                raise ValueError("invalid weighted hand")
    return [(a, b, F(wa) * F(wb))
            for (a, wa), (b, wb) in product(*ranges)
            if len(set((*flop, *a, *b))) == 11]


def runouts(a, b, flop=FLOP):
    if len(set((*flop, *a, *b))) != 11:
        raise ValueError("card collision")
    dead = set((*flop, *a, *b))
    return permutations((c for c in DECK if c not in dead), 2)


def shares(a, b, board):
    x, y = omaha(a, board), omaha(b, board)
    return F(1) if x > y else F(0) if x < y else F(1, 2)


def enumerate_fixture():
    pairs = compatible_pairs()
    total = sum((w for _, _, w in pairs), F(0))
    if not total:
        raise ValueError("no compatible deals")
    outcomes = Counter()
    masses = {k: F(0) for k in ("win", "tie", "loss")}
    turns = Counter()
    for a, b, w in pairs:
        for turn, river in runouts(a, b):
            share = shares(a, b, (*FLOP, turn, river))
            key = "win" if share == 1 else "loss" if share == 0 else "tie"
            outcomes[key] += 1
            masses[key] += w / total / (41 * 40)
            turns[turn] += w / total / (41 * 40)
    return {
        "flop": list(FLOP), "ranges": RANGES, "compatible_pairs": len(pairs),
        "excluded_pairs": len(RANGES[0]) * len(RANGES[1]) - len(pairs),
        "joint_weight": str(total), "ordered_runouts_per_pair": 1640,
        "public_only_ordered": 49 * 48, "hero_known_ordered": 45 * 44,
        "both_known_unordered": 820, "terminal_evaluations": sum(outcomes.values()),
        "outcome_counts": dict(outcomes), "probability": {k: str(v) for k, v in masses.items()},
        "mass": str(sum(masses.values())), "oop_equity": str(masses["win"] + masses["tie"] / 2),
        "turn_mass": {k: str(v) for k, v in sorted(turns.items())},
    }

@dataclass(frozen=True)
class Betting:
    """Heads-up pot-limit state. One raise per street in the declared abstraction.

    Initial pot 10, equal sunk contributions 5, stacks 100 behind. P0 is OOP.
    A street closes on two checks or a call. No all-in under-raise needed
    for this bounded fixture; actions exceeding remaining stacks are omitted.
    """
    street: int = 0
    actor: int = 0
    pot: F = F(10)
    spent: tuple = (F(0), F(0))
    committed: tuple = (F(0), F(0))
    checks: int = 0
    raises: int = 0
    last_raise: F = F(1)
    terminal: str = ""

    def actions(self):
        if self.terminal:
            return {}
        p, q = self.actor, 1 - self.actor
        owed = self.committed[q] - self.committed[p]
        left = F(100) - self.spent[p]
        if owed < 0:
            raise ValueError("invalid betting state")
        if owed:
            out = {"fold": F(0)}
            if owed <= left:
                out["call"] = owed
            # Maximum additional chips = call + pot after calling.
            amount = owed + self.pot + owed
            if (self.raises == 0 and amount <= left and
                    amount - owed >= self.last_raise):
                out["raise_pot"] = amount
            return out
        out = {"check": F(0)}
        for name, amount in (("bet_half", self.pot / 2), ("bet_pot", self.pot)):
            if F(1) <= amount <= left:
                out[name] = amount
        return out

    def apply(self, action):
        choices = self.actions()
        if action not in choices:
            raise ValueError(f"illegal action {action}: {sorted(choices)}")
        p, q = self.actor, 1 - self.actor
        if action == "fold":
            return replace(self, terminal=f"fold:{q}")
        amount = choices[action]
        spent, committed = list(self.spent), list(self.committed)
        owed = committed[q] - committed[p]
        spent[p] += amount
        committed[p] += amount
        close = action == "call" or (action == "check" and self.checks == 1)
        if close:
            if self.street == 2:
                return replace(self, pot=self.pot + amount, spent=tuple(spent),
                               committed=tuple(committed), terminal="showdown")
            return Betting(street=self.street + 1, pot=self.pot + amount,
                           spent=tuple(spent))
        if action == "check":
            return replace(self, actor=q, checks=self.checks + 1)
        return replace(self, actor=q, pot=self.pot + amount, spent=tuple(spent),
                       committed=tuple(committed),
                       raises=self.raises + int(action == "raise_pot"),
                       last_raise=amount - owed)

    def payoff(self, oop_share):
        if not self.terminal:
            raise ValueError("nonterminal")
        share = (F(int(self.terminal[-1]) == 0)
                 if self.terminal.startswith("fold:") else F(oop_share))
        # Equal initial sunk contributions of 5 BB give zero-sum net payoffs.
        return (share * self.pot - self.spent[0] - 5,
                (1 - share) * self.pot - self.spent[1] - 5)


def play(actions):
    state = Betting()
    for action in actions:
        state = state.apply(action)
    return state


# Public, prescribed lines, not optimised strategies. All unspecified decisions
# in earlier-bet lines are explicitly checkdowns.
LINES = {
    "checkdown": ("check",) * 6,
    "river_half_call": ("check",) * 5 + ("bet_half", "call"),
    "river_pot_fold": ("check",) * 5 + ("bet_pot", "fold"),
    "river_pot_call": ("check",) * 5 + ("bet_pot", "call"),
    "river_pot_raise_fold": ("check",) * 5 + ("bet_pot", "raise_pot", "fold"),
    "river_pot_raise_call": ("check",) * 5 + ("bet_pot", "raise_pot", "call"),
    "flop_pot_call": ("bet_pot", "call") + ("check",) * 4,
    "turn_pot_call": ("check",) * 2 + ("bet_pot", "call") + ("check",) * 2,
}


def line_values():
    """Exact EV of prescribed lines under the same root joint chance law."""
    pairs = compatible_pairs()
    total = sum((w for _, _, w in pairs), F(0))
    states = {name: play(line) for name, line in LINES.items()}
    result = {name: [F(0), F(0)] for name in states}
    for a, b, weight in pairs:
        for turn, river in runouts(a, b):
            share = shares(a, b, (*FLOP, turn, river))
            w = weight / total / 1640
            for name, state in states.items():
                values = state.payoff(share)
                result[name][0] += w * values[0]
                result[name][1] += w * values[1]
    return {name: {"actions": LINES[name], "pot": str(states[name].pot),
                   "spent": list(map(str, states[name].spent)),
                   "ev_bb": list(map(str, value))}
            for name, value in result.items()}

def conditional_ranges():
    """Joint chance and marginal hand distributions conditional on each turn."""
    pairs = compatible_pairs()
    total = sum((w for _, _, w in pairs), F(0))
    turns = {}
    for a, b, weight in pairs:
        for turn in DECK:
            if turn in (*FLOP, *a, *b):
                continue
            row = turns.setdefault(turn, [F(0), Counter(), Counter()])
            mass = weight / total / 41
            row[0] += mass
            row[1][" ".join(a)] += mass
            row[2][" ".join(b)] += mass
    if sum(row[0] for row in turns.values()) != 1:
        raise ArithmeticError("turn probability mass differs from one")
    return {turn: {"probability": str(mass),
                   "oop_range": {h: str(w / mass) for h, w in sorted(oop.items())},
                   "ip_range": {h: str(w / mass) for h, w in sorted(ip.items())}}
            for turn, (mass, oop, ip) in sorted(turns.items())}


def result_document():
    import hashlib
    import json
    spec = {"flop": FLOP, "ranges": RANGES, "lines": LINES,
            "pot": 10, "stacks": [100, 100], "rake": 0,
            "rules": "PLO4 high; one pot-sized raise per street; ordered uniform runouts"}
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"schema": 1, "fixture_sha256": digest, "specification": spec,
            "fixture": enumerate_fixture(), "lines": line_values(),
            "conditional_ranges_by_turn": conditional_ranges()}


if __name__ == "__main__":
    import json
    print(json.dumps(result_document(), default=str, sort_keys=True, indent=2))
