"""Independent rational enumeration of the matched-blind future-game model."""
from fractions import Fraction as F


def evaluate(scenario, horizon, max_nodes=1000000):
    """Return prize and bounty EV separately, counting both path and ICM nodes."""
    if type(horizon) is not int or not 0 <= horizon <= 8 or type(max_nodes) is not int or max_nodes < 1:
        raise ValueError("invalid horizon or node budget")

    def number(x):
        if isinstance(x, bool):
            raise ValueError("invalid numeric input")
        try:
            return F(str(x))
        except (ValueError, ZeroDivisionError) as error:
            raise ValueError("invalid numeric input") from error

    stacks = tuple(map(number, scenario["stacks"]))
    prizes = tuple(map(number, scenario["payouts"]))
    n = len(stacks)
    if not 2 <= n <= 6 or min(stacks) <= 0 or not 1 <= len(prizes) <= n:
        raise ValueError("unsupported player or payout count")
    if min(prizes) < 0 or any(a < b for a, b in zip(prizes, prizes[1:])):
        raise ValueError("invalid payouts")
    prizes += (F(0),) * (n - len(prizes))
    button = scenario["button"]
    if type(button) is not int or not 0 <= button < n:
        raise ValueError("invalid button")
    mode, policy = scenario["mode"], scenario["policy"]
    if mode not in ("none", "fixed", "progressive") or policy not in ("relative", "stack"):
        raise ValueError("unsupported bounty mode or policy")
    heads = tuple(map(number, scenario.get("bounties", [0] * n)))
    fraction = F(0) if mode == "none" else F(1) if mode == "fixed" else number(scenario["cash_fraction"])
    if (len(heads) != n or min(heads) < 0 or not 0 <= fraction <= 1 or
            (mode == "none" and any(heads))):
        raise ValueError("invalid bounty state")
    weights = tuple(map(number, scenario["weights"])) if policy == "relative" else ()
    if policy == "relative" and (len(weights) != n or min(weights) <= 0):
        raise ValueError("invalid relative weights")
    small, big, antes = (tuple(map(number, scenario[k])) for k in ("small_blinds", "big_blinds", "antes"))
    if min(len(small), len(big), len(antes)) < horizon or any(
            not 0 <= small[h] <= big[h] or big[h] <= 0 or antes[h] < 0 for h in range(horizon)):
        raise ValueError("invalid blind schedule")
    prize_ev, bounty_ev = [F(0)] * n, [F(0)] * n
    nodes = 0

    def tick():
        nonlocal nodes
        nodes += 1
        if nodes > max_nodes:
            raise ValueError("oracle node budget exceeded")

    def icm(s, active, rank, mass):
        tick()
        if not active:
            return
        total = sum(s[p] for p in active)
        for p in active:
            probability = mass * s[p] / total
            prize_ev[p] += probability * prizes[rank]
            if len(active) > 1:
                icm(s, tuple(q for q in active if q != p), rank + 1, probability)

    def visit(s, bounty, btn, hand, mass):
        tick()
        active = tuple(p for p in range(n) if s[p] > 0)
        if hand == horizon or len(active) == 1:
            icm(s, active, 0, mass)
            return
        clockwise = sorted(active, key=lambda p: (p - btn) % n)
        raw = {p: s[p] for p in active} if policy == "stack" else dict(zip(clockwise, weights))
        total = sum(raw.values())
        stake = min(big[hand] + antes[hand], *(s[p] for p in active))
        for winner in active:
            branch = mass * raw[winner] / total
            new = [s[p] - stake if p in active else s[p] for p in range(n)]
            new[winner] += len(active) * stake
            out = [p for p in active if new[p] == 0]
            next_bounty = list(bounty)
            if out:
                award = sum(prizes[len(active) - len(out):len(active)]) / len(out)
                for p in out:
                    prize_ev[p] += branch * award
                    if mode != "none":
                        bounty_ev[winner] += branch * bounty[p] * fraction
                        next_bounty[winner] += bounty[p] * (1 - fraction)
                        next_bounty[p] = F(0)
            next_button = min((p for p in range(n) if new[p] > 0), key=lambda p: (p - btn - 1) % n)
            visit(new, next_bounty, next_button, hand + 1, branch)

    visit(stacks, heads, button, 0, F(1))
    return {"prize_ev": prize_ev, "bounty_ev": bounty_ev, "nodes": nodes}
