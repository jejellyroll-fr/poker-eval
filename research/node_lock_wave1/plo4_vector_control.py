"""Independent fixed-policy reference for the two-by-two vector control.
AI-assisted original experiment. Uniform disjoint private hands and restricted
ordered public cards. Reuses only the independent Python Omaha ranker.
"""
from functools import lru_cache
from fractions import Fraction as F
from .plo4 import FLOP, RANGES, shares
from .plo4_modes import TURNS, RIVERS

HANDS = ((RANGES[0][0][0], RANGES[0][1][0]),
         (RANGES[1][1][0], RANGES[1][3][0]))

@lru_cache(None)
def share(i, j, t, r):
    return F(shares(HANDS[0][i], HANDS[1][j], (*FLOP, t, r)))

def evaluate(lock, forced=None, hero=None):
    locks = tuple(F(str(x)) for x in lock) if isinstance(lock, (tuple, list)) else (F(str(lock)),) * 2
    if len(locks) != 2 or any(x < 0 or x > 1 for x in locks):
        raise ValueError("two probabilities in [0, 1] required")
    def visit(street, actor, checks, owed, pot, spent, history, t, r, i, j):
        if street == 3:
            return share(i, j, t, r) * pot - spent[0] - 5
        if owed:
            fold = (pot - spent[0] - 5) if actor == 1 else (-spent[0] - 5)
            ss = list(spent); ss[actor] += owed
            call = close(street, pot + owed, tuple(ss), history + ('call',), t, r, i, j)
            q = [fold, call]
        else:
            ss = list(spent); ss[actor] += pot
            if checks:
                check = close(street, pot, spent, history + ('check',), t, r, i, j)
            else:
                check = visit(street, 1-actor, 1, 0, pot, spent, history+('check',), t,r,i,j)
            bet = visit(street, 1-actor, 0, pot, 2*pot, tuple(ss),
                        history+('bet',),t,r,i,j)
            q = [check, bet]
        if actor == 0 and street == 2 and history == ('check',)*5+('bet',) and t == '2d':
            p = locks[i]
        else:
            combo = i if actor == 0 else j
            p = ((F(1,4),F(3,4)) if not owed else (F(2,5),F(3,5)))[combo]
        if street == 0 and not history and forced is not None and i == forced[0]:
            return q[forced[1]]
        return p*q[0]+(1-p)*q[1]
    def close(street,pot,spent,history,t,r,i,j):
        if street == 0:
            return sum(visit(1,0,0,0,pot,spent,history,x,'',i,j) for x in TURNS)/len(TURNS)
        if street == 1:
            return sum(visit(2,0,0,0,pot,spent,history,t,x,i,j) for x in RIVERS)/len(RIVERS)
        return share(i,j,t,r)*pot-spent[0]-5
    return sum(visit(0,0,0,0,10,(0,0),(),'','',i,j)
               for i in range(2) for j in range(2) if hero is None or i == hero)/(4 if hero is None else 2)

if __name__ == '__main__':
    if evaluate(F(1,2)) != F(162161,10240):
        raise ArithmeticError("reference value at 1/2")
    if evaluate(F(4,5)) != F(161531,10240):
        raise ArithmeticError("reference value at 4/5")
    for lock in (.5,.8):
        print(lock, evaluate(lock), 'root Q by combo',
              [[evaluate(lock,(i,a),i) for a in range(2)] for i in range(2)])
