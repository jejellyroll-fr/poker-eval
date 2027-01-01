"""Past-only allocation of randomized multilevel corrections (#360).

The probability vector is fixed for an entire block. Selection must be
independent of the current deal. The allocator never inspects unselected
corrections.
"""
import math
from .estimator import probabilities


class Allocator:
    def __init__(self, costs=(1., 4.), budget=.6, floor=.01, block=64):
        if len(costs) != 2 or any(not math.isfinite(c) or c <= 0 for c in costs) or \
                not math.isfinite(budget) or not math.isfinite(floor) or \
                floor <= 0 or not 2*floor < budget <= 1 or type(block) is not int or block < 1:
            raise ValueError("invalid allocation settings")
        self.costs, self.budget, self.floor, self.block = tuple(costs), budget, floor, block
        self.squares = [1., 1.]  # one unit pseudo-observation per level
        self.count = 1
        self.pending = [0., 0.]
        self.position = 0

    def probabilities(self):
        scores = [math.sqrt(max(0., s/self.count)/c) for s,c in zip(self.squares, self.costs)]
        total = sum(scores)
        p = [self.floor + (self.budget-2*self.floor)*(s/total if total else .5) for s in scores]
        # Round toward the budget when the two additions round upward.
        while sum(p) > self.budget:
            i = max(range(2), key=p.__getitem__)
            p[i] = math.nextafter(p[i], 0.)
        return tuple(probabilities(p, self.floor))

    def sample(self, level, index, rng):
        p = self.probabilities()
        base = level(index, 0)
        if not base or any(not math.isfinite(v) for v in base):
            raise ValueError("invalid base values")
        z = rng.random()
        pending = self.pending[:]
        selected = 0 if z < p[0] else 1 if z < sum(p) else None
        if selected is None:
            result = list(base)
        else:
            low = base if selected == 0 else level(index, 1)
            high = level(index, selected+1)
            if len(base) != len(low) or len(base) != len(high) or not base:
                raise ValueError("action shape changed")
            delta = [h-l for h,l in zip(high, low)]
            if any(not math.isfinite(d) for d in delta):
                raise ValueError("nonfinite correction")
            result = [b+d/p[selected] for b,d in zip(base, delta)]
            if any(not math.isfinite(v) for v in result):
                raise ValueError("nonfinite estimate")
            # Inverse-propensity estimate of the mean squared residual.
            increment = sum(d*d for d in delta)/len(delta)/p[selected]
            if not math.isfinite(increment) or not math.isfinite(pending[selected] + increment):
                raise ValueError("correction variance overflow")
            pending[selected] += increment
        position = self.position + 1
        squares = [a+b for a,b in zip(self.squares, pending)]
        if any(not math.isfinite(s) for s in squares):
            raise ValueError("correction variance overflow")
        if position == self.block:
            self.squares = squares
            self.count += self.block
            self.pending = [0., 0.]
            self.position = 0
        else:
            self.pending = pending
            self.position = position
        return result, selected, p

    def state(self):
        return {"schema": "mr-allocation/v1", "costs": list(self.costs), "budget": self.budget,
                "floor": self.floor, "block": self.block, "squares": self.squares[:],
                "count": self.count, "pending": self.pending[:], "position": self.position}

    @classmethod
    def restore(cls, state):
        if state.get("schema") != "mr-allocation/v1":
            raise ValueError("invalid allocation schema")
        obj = cls(state["costs"], state["budget"], state["floor"], state["block"])
        count, position = state["count"], state["position"]
        squares, pending = state["squares"], state["pending"]
        if type(count) is not int or count < 1 or (count-1) % obj.block or \
                type(position) is not int or not 0 <= position < obj.block or \
                len(squares) != 2 or len(pending) != 2 or \
                any(not math.isfinite(x) or x < 0 for x in squares+pending) or \
                any(not math.isfinite(a+b) for a,b in zip(squares, pending)):
            raise ValueError("invalid allocation state")
        obj.squares, obj.pending, obj.count, obj.position = squares[:], pending[:], count, position
        return obj
