"""Independent sequence-form LP for the reduced vector control.
AI-assisted. Optional CSV supplies the exact selected A policy for mode C.
"""
import csv
import json
import math
import sys
from .plo4_vector_control import HANDS, FLOP, share
from .plo4_modes import Game, maximin, maximize_response, TURNS, RIVERS, LOCK_HISTORY


class Control(Game):
    def __init__(self):
        self.infos = ({}, {})
        self.n = [1, 1]
        self.entries, self.roots = [], []
        for i in range(2):
            for j in range(2):
                for ti, t in enumerate(TURNS):
                    for ri, r in enumerate(RIVERS):
                        node = self.build(0, 0, False, 0, 10, (0, 0), (),
                                          (0, 0), i, j, ti, ri)
                        self.roots.append((1 / 16, node))

    def build(self, street, actor, checked, owed, pot, spent, hist, seq, i, j, ti, ri):
        hand = HANDS[actor][i if actor == 0 else j]
        key = (actor, hand, hist, TURNS[ti] if street >= 1 else "",
               RIVERS[ri] if street >= 2 else "")
        actions = ("fold", "call") if owed else ("check", "bet_pot")
        infos = self.infos[actor]
        if key not in infos:
            ids = tuple(range(self.n[actor], self.n[actor] + 2))
            self.n[actor] += 2
            infos[key] = (seq[actor], actions, ids)
        parent, old, ids = infos[key]
        if parent != seq[actor] or old != actions:
            raise ValueError("imperfect recall")
        children = []
        for a, action in enumerate(actions):
            ns = list(seq); ns[actor] = ids[a]
            nh = hist + (action,)
            sp = list(spent)
            if action == "fold":
                v = (pot if actor == 1 else 0) - spent[0] - 5
            elif action == "bet_pot":
                sp[actor] += pot
                children.append(self.build(street, 1-actor, False, pot, 2*pot,
                                           tuple(sp), nh, tuple(ns), i,j,ti,ri))
                continue
            elif action == "check" and not checked:
                children.append(self.build(street, 1-actor, True, 0, pot, spent,
                                           nh, tuple(ns), i,j,ti,ri))
                continue
            else:
                if action == "call":
                    sp[actor] += owed
                    pot_next = pot + owed
                else:
                    pot_next = pot
                if street < 2:
                    children.append(self.build(street+1, 0, False, 0, pot_next,
                                               tuple(sp), nh, tuple(ns), i,j,ti,ri))
                    continue
                v = float(share(i,j,TURNS[ti],RIVERS[ri]))*pot_next-sp[0]-5
            self.entries.append((ns[0], ns[1], v / 16))
            children.append(float(v))
        return key, tuple(children)


def run(policy_csv=None):
    import scipy
    game = Control()
    A, flows = game.matrices()
    lock = {k: (.8,.2) for k in game.infos[0]
            if k[2] == LOCK_HISTORY and k[3] == "2d"}
    fixed = dict(lock)
    if policy_csv:
        exported = {}
        with open(policy_csv, newline="") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames != ["street", "turn", "river", "history", "hand", "p0"]:
                raise ValueError("invalid policy CSV header")
            for row in reader:
                hand, street, turn, river = (int(row[k]) for k in ("hand", "street", "turn", "river"))
                prob = float(row["p0"])
                if hand not in range(2) or street not in range(3) or turn not in range(2) or river not in range(2) or not math.isfinite(prob) or not 0 <= prob <= 1:
                    raise ValueError("invalid policy CSV value")
                key = (0, HANDS[0][hand],
                       tuple({"C":"check","B":"bet_pot","F":"fold","K":"call"}[a]
                             for a in row["history"]),
                       TURNS[turn] if street >= 1 else "",
                       RIVERS[river] if street == 2 else "")
                if key in exported or key not in game.infos[0]:
                    raise ValueError("duplicate or unknown policy key")
                exported[key] = (prob, 1-prob)
        if set(exported) != set(game.infos[0]):
            raise ValueError("incomplete frozen opponent policy")
        fixed.update(exported)
        fixed.update(lock)
    out = {}
    for name in "ABC":
        if name == "C" and not policy_csv:
            continue
        f0 = flows[0] if name == "A" else game.constrain(flows,0,lock if name=="B" else fixed)
        x, lo = maximin(A,f0,flows[1])
        y, neg_hi = maximin(-A.T,flows[1],f0)
        root = float(x @ (A @ y))
        _, br0 = maximize_response(A,f0,y)
        _, br1 = maximize_response(-A.T,flows[1],x)
        out[name] = {"root_oop_ev_bb":root, "admissible_gaps_bb":[br0-root,br1+root],
                     "lp_gap_bb":-neg_hi-lo}
    return {"scipy":scipy.__version__, "scenarios":16, "infosets":[len(x) for x in game.infos],
            "modes":out}


if __name__ == "__main__":
    print(json.dumps(run(sys.argv[1] if len(sys.argv)>1 else None),indent=2))
