"""Independent best responses for the bounded PLO turn/river game.

The public betting tree is enumerated here independently of the training
traversal. Rows contain already evaluated showdown shares and chance masses.
Only the acting player's private hand and revealed cards enter a decision.
"""
from collections import defaultdict
import math


def evaluate(rows, policy, mode="identity", responder=None, *, abstract_response=False):
    if mode not in ("identity", "card", "action", "combined") or responder not in (None, 0, 1):
        raise ValueError("invalid mode or responder")
    if not rows or any(not math.isfinite(r[5]) or r[5] < 0 or r[4] not in (0., .5, 1.) for r in rows):
        raise ValueError("invalid deal rows")
    mass = math.fsum(r[5] for r in rows)
    if mass <= 0:
        raise ValueError("empty chance mass")
    used = set()

    def probability(i, street, history, player):
        row = rows[i]
        public = (row[2], row[3] if street else "")
        hand = 0 if mode in ("card", "combined") else row[player]
        key = (player, public, history, hand)
        used.add(key)
        if key not in policy:
            raise ValueError("missing policy information set")
        p = policy[key]
        if type(p) not in (int, float) or not math.isfinite(p) or not 0 <= p <= 1:
            raise ValueError("invalid policy probability")
        if mode in ("action", "combined") and street == 0 and not history and p != 0:
            raise ValueError("restricted opening action has positive probability")
        return p

    def visit(street, prefix, segment, pot, paid, entries):
        # A public chance observation partitions the belief before actions.
        public_groups = defaultdict(list)
        for i, weight in entries:
            public_groups[rows[i][2], rows[i][3] if street else ""].append((i, weight))
        if len(public_groups) > 1:
            return math.fsum(visit(street, prefix, segment, pot, paid, group)
                             for group in public_groups.values())
        player = 0 if segment in ("", "xb") else 1
        history = prefix + segment

        def branch(action, group):
            next_paid = list(paid)
            next_pot = pot
            if action == "f":
                return math.fsum(w * ((pot if player == 1 else 0.) - 5. - paid[0]) for _, w in group)
            if action in ("b", "c"):
                amount = pot if action == "b" else paid[1-player] - paid[player]
                next_paid[player] += amount
                next_pot += amount
            end = segment + action
            if end in ("xx", "bc", "xbc"):
                if street == 1:
                    return math.fsum(w * (rows[i][4] * next_pot - 5. - next_paid[0])
                                     for i, w in group)
                return visit(1, prefix + end + "/", "", next_pot, next_paid, group)
            return visit(street, prefix, end, next_pot, next_paid, group)

        legal = ("f", "c") if segment in ("b", "xb") else ("x", "b")
        if player == responder:
            if abstract_response and mode in ("action", "combined") and street == 0 and not prefix and not segment:
                return branch(legal[0], entries)
            private_groups = defaultdict(list)
            for i, weight in entries:
                hand = 0 if abstract_response and mode in ("card", "combined") else rows[i][player]
                private_groups[hand].append((i, weight))
            choose = max if player == 0 else min
            return math.fsum(choose(branch(a, group) for a in legal)
                             for group in private_groups.values())
        left, right = [], []
        for i, weight in entries:
            p = probability(i, street, history, player)
            left.append((i, weight * (1-p)))
            right.append((i, weight * p))
        return branch(legal[0], left) + branch(legal[1], right)

    result = visit(0, "", "", 10., (0., 0.), [(i, r[5] / mass) for i, r in enumerate(rows)])
    if responder is None and set(policy) != used:
        raise ValueError("unexpected policy information sets")
    return result


def verify(rows, policy, mode, checkpoint, tolerance=1e-8):
    """Check the frozen profile and both unrestricted deviation gains."""
    value = evaluate(rows, policy, mode)
    gains = (evaluate(rows, policy, mode, 0) - value, value - evaluate(rows, policy, mode, 1))
    abstract_br0 = evaluate(rows, policy, mode, 0, abstract_response=True)
    abstract_br1 = evaluate(rows, policy, mode, 1, abstract_response=True)
    abstract_gains = [abstract_br0 - value, value - abstract_br1]
    abstract_nashconv = max(0., abstract_br0 - abstract_br1)
    if (not math.isclose(value, checkpoint["value_bb"], rel_tol=0, abs_tol=tolerance)
            or any(not math.isclose(a, b, rel_tol=0, abs_tol=tolerance)
                   for a, b in zip(gains, checkpoint["original_deviation_gains_bb"]))
            or len(checkpoint["original_deviation_gains_bb"]) != 2
            or not math.isclose(abstract_nashconv, checkpoint["abstract_nashconv_bb"],
                                rel_tol=0, abs_tol=2*tolerance)
            or not math.isclose(math.fsum(gains), checkpoint["original_nashconv_bb"],
                                rel_tol=0, abs_tol=2*tolerance)):
        raise ValueError("independent frozen-policy values differ")
    return {"value_bb": value, "deviation_gains_bb": list(gains), "nashconv_bb": math.fsum(gains),
            "abstract_nashconv_bb": abstract_nashconv, "abstract_deviation_gains_bb": abstract_gains}
