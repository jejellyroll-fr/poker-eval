"""Analyze exported v3 profiles in the same restricted public game.

AI-assisted original analysis. Street statistics weight decision visits,
including multiple decisions on a street. Hand distributions condition on a
player visiting a decision on that street. Policy drift uses mean A/B visit
mass as a common weight. Zero-reach policies use the exported uniform fallback.
"""
import csv
import json
import sys
from collections import defaultdict
from .plo4_vector_modes import Control
from .plo4_vector_control import HANDS
from .plo4_modes import TURNS, RIVERS


def load_profile(path, game):
    result = ({}, {})
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != ["player", "street", "turn", "river", "history", "hand", "p0"]:
            raise ValueError("invalid profile header")
        for row in reader:
            p, s, t, r, h = (int(row[k]) for k in ("player", "street", "turn", "river", "hand"))
            prob = float(row["p0"])
            if p not in range(2) or s not in range(3) or t not in range(2) or r not in range(2) or h not in range(2) or not 0 <= prob <= 1:
                raise ValueError("invalid profile row")
            key = (p, HANDS[p][h], tuple({"C":"check","B":"bet_pot","F":"fold","K":"call"}[a]
                   for a in row["history"]), TURNS[t] if s >= 1 else "", RIVERS[r] if s == 2 else "")
            if key in result[p] or key not in game.infos[p]:
                raise ValueError("duplicate or unknown profile key")
            result[p][key] = (prob, 1-prob)
    if any(set(result[p]) != set(game.infos[p]) for p in range(2)):
        raise ValueError("incomplete profile")
    return result


def summarize(game, policy):
    root, infos, _ = game.evaluate(policy)
    streets = {}
    mass = {}
    public = defaultdict(lambda: defaultdict(float))
    for p in range(2):
        for s in range(3):
            selected = [r for r in infos if r["player"] == p and r["street"] == s]
            total = sum(r["reach"] for r in selected)
            hands = defaultdict(float)
            ev = 0.
            for row in selected:
                hands[" ".join(row["hand"])] += row["reach"]
                ev += row["reach"] * sum(a*b for a,b in zip(row["policy"], row["conditional_action_ev"]))
                mass[(p,row["hand"],row["history"],row["turn"],row["river"])] = row["reach"]
                public[(p,s,row["history"],row["turn"],row["river"])][row["hand"]] += row["reach"]
            streets[f"{p}/{s}"] = {"decision_visit_mass":total,
                "conditional_actor_ev_bb":ev/total if total else None,
                "hand_distribution":{h:m/total for h,m in hands.items()} if total else {}}
    return root, streets, mass, public


def run(paths):
    game = Control()
    policies = {name:load_profile(path,game) for name,path in zip("ABC",paths)}
    summaries = {name:summarize(game,p) for name,p in policies.items()}
    drift = {}
    for other in "BC":
        rows = {}
        for p in range(2):
            for street in range(3):
                a = summaries["A"][1][f"{p}/{street}"]["hand_distribution"]
                b = summaries[other][1][f"{p}/{street}"]["hand_distribution"]
                tv = .5*sum(abs(a.get(h,0)-b.get(h,0)) for h in set(a)|set(b))
                weighted = weight = 0.
                for key in game.infos[p]:
                    _, hand, history, turn, river = key
                    s = 2 if river else 1 if turn else 0
                    if s != street:
                        continue
                    mk = (p,hand,history,turn,river)
                    w = .5*(summaries["A"][2].get(mk,0)+summaries[other][2].get(mk,0))
                    weighted += w*abs(policies["A"][p][key][0]-policies[other][p][key][0])
                    weight += w
                rows[f"{p}/{street}"] = {"hand_distribution_tv":tv,
                    "common_reach_weighted_action_tv":weighted/weight if weight else None}
        public_rows = []
        pa, pb = summaries["A"][3], summaries[other][3]
        for key in sorted(set(pa)|set(pb)):
            a, b = pa.get(key, {}), pb.get(key, {})
            ma, mb = sum(a.values()), sum(b.values())
            tv = .5*sum(abs(a.get(h,0)/ma-b.get(h,0)/mb) for h in set(a)|set(b)) if ma and mb else None
            p, street, history, turn, river = key
            public_rows.append({"player":p,"street":street,"history":history,"turn":turn,"river":river,
                "reach_A":ma,"reach_other":mb,"conditional_hand_tv":tv})
        drift[f"A_vs_{other}"] = {"street_summary":rows,"public_histories":public_rows}
    return {"scope":"restricted v3 game; street EV weights decision visits, not distinct hands",
            "modes":{n:{"root_oop_ev_bb":v[0],"street_by_player":v[1]} for n,v in summaries.items()},
            "drift":drift}

if __name__ == "__main__":
    print(json.dumps(run(sys.argv[1:4]),indent=2))
