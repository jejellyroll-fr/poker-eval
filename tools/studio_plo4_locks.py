"""Bounded offline PLO4 Studio study using the existing sequence-form game."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from research.node_lock_wave1.plo4 import Betting, FLOP, RANGES
from research.node_lock_wave1.plo4_modes import (
    Game, LOCK_HISTORY, RIVERS, TURNS, maximin, maximize_response)
from research.runout_locks.selector import (
    Action, Combo, Decision, NativeTextures, Selection, Snapshot, resolve)
from research.strategic_constraints.analysis_contract import canonical_digest


def digest(obj):
    return canonical_digest(obj)


def action_descriptor(state, name):
    seat = ("BB", "BTN")[state.actor]
    street = ("flop", "turn", "river")[state.street]
    if name in ("check", "fold", "call"):
        return Action(seat, street, name, name)
    amount = state.actions()[name]
    owed = state.committed[1 - state.actor] - state.committed[state.actor]
    if amount.denominator != 1 or state.pot.denominator != 1 or owed.denominator != 1:
        raise ValueError("fixture requires integer chip amounts")
    if name == "bet_pot":
        return Action(seat, street, "bet:1pot", "bet", int(amount), int(state.pot))
    if name == "raise_pot":
        return Action(seat, street, f"raise_to:{int(amount)}chips", "raise",
                      int(amount), int(state.pot), int(owed))
    raise ValueError("unsupported action")


def history_descriptors(history):
    state = Betting()
    actions = []
    for name in history:
        actions.append(action_descriptor(state, name))
        state = state.apply(name)
    return tuple(actions), state


def policy_rows(policy):
    return [{"key": key, "mix": probs} for key, probs in sorted(policy.items())]


def realization(game, player, policy):
    values = [0.] * game.n[player]
    values[0] = 1.
    for key, (parent, actions, ids) in game.infos[player].items():
        for index, probability in zip(ids, policy[key]):
            values[index] = values[parent] * probability
    import numpy as np
    return np.asarray(values)


def solve_pair(game, payoff, flows):
    x, lower = maximin(payoff, flows[0], flows[1])
    y, neg_upper = maximin(-payoff.T, flows[1], flows[0])
    if abs(lower + neg_upper) > 1e-8:
        raise ArithmeticError("LP saddle gap")
    return game.policy(0, x), game.policy(1, y)


def evaluate(game, payoff, flows, policies, fixed):
    root, infos, _ = game.evaluate(policies)
    x, y = (realization(game, p, policies[p]) for p in (0, 1))
    if abs(root - float(x @ (payoff @ y))) > 1e-8:
        raise ArithmeticError("policy valuation mismatch")
    _, br0 = maximize_response(payoff, flows[0], y)
    _, neg_br1 = maximize_response(-payoff.T, flows[1], x)
    constrained_flow = game.constrain(flows, 0, fixed)
    _, allowed0 = maximize_response(payoff, constrained_flow, y)
    streets = {}
    for row in infos:
        key = f"P{row['player']}/" + ("flop", "turn", "river")[row["street"]]
        item = streets.setdefault(key, {"reach": 0., "weighted_ev": 0.})
        item["reach"] += row["reach"]
        item["weighted_ev"] += row["reach"] * sum(p * v for p, v in
                                      zip(row["policy"], row["conditional_action_ev"]))
    for item in streets.values():
        item["conditional_decision_ev_bb"] = item.pop("weighted_ev") / item["reach"]
    locked_gap = max(0., allowed0 + neg_br1)
    return {"root_oop_ev_bb": root, "root_ip_ev_bb": -root,
            "unrestricted_nashconv_bb": max(0., br0 + neg_br1),
            "oop_locked_nashconv_bb": locked_gap,
            "quality_status": "within_lp_tolerance" if locked_gap <= 1e-8 else "above_lp_tolerance",
            "street_decision_values": streets, "information_sets": infos}


class Study:
    def __init__(self):
        self.game = game = Game()
        self.payoff, self.flows = game.matrices()
        self.baseline = solve_pair(game, self.payoff, self.flows)
        self.base_eval = evaluate(game, self.payoff, self.flows, self.baseline, {})
        self.tree_digest = digest({"schema": "pe-studio-plo4-tree/v1", "flop": FLOP,
                                   "turns": TURNS, "rivers": RIVERS, "ranges": RANGES,
                                   "pot": 10, "stack": 100, "rake": 0,
                                   "menu": "river_raise", "chance": "restricted conditional uniform"})
        self.baseline_digest = digest(policy_rows(self.baseline[0]) + policy_rows(self.baseline[1]))
        self.keys = {}
        self.reach = {}
        self.snapshot = self.project()

    def project(self):
        grouped = {}
        reach = {(r["player"], r["hand"], r["history"], r["turn"], r["river"]): r["reach"]
                 for r in self.base_eval["information_sets"]}
        for key, (_, actions, _) in self.game.infos[0].items():
            player, hand, history, turn, river = key
            if history != LOCK_HISTORY or not river:
                continue
            desc, state = history_descriptors(history)
            action_rows = tuple(action_descriptor(state, a) for a in actions)
            board = (turn, river)
            info = "sha256:" + digest([self.tree_digest, "BB", history, board]).split(":")[-1]
            combo_id = "".join(sorted(hand))
            self.keys[info, combo_id] = (key, actions)
            self.reach[key] = reach.get(key, 0.)
            group = grouped.setdefault(board, {"history": desc, "actions": action_rows,
                                               "infoset": info, "combos": []})
            if group["actions"] != action_rows:
                raise ValueError("inconsistent action menu")
            group["combos"].append(Combo(combo_id, hand, reach.get(key, 0.)))
        decisions = tuple(Decision(t, r, row["history"], "BB", row["infoset"],
                                   row["actions"], tuple(row["combos"]))
                          for (t, r), row in sorted(grouped.items()))
        return Snapshot(FLOP, decisions, self.tree_digest, self.baseline_digest, 1,
                        self.baseline_digest, weight_definition="baseline joint decision reach",
                        projection_bound=False)

    def selection(self, mode, runouts=(), textures=()):
        runouts = tuple(tuple(r) for r in runouts)
        if any(len(r) != 2 or r[0] not in TURNS or r[1] not in RIVERS for r in runouts):
            raise ValueError("runout outside the declared restricted game")
        d = self.snapshot.decisions[0]
        return Selection("BB", d.history, self.tree_digest, self.baseline_digest, 1,
                         self.baseline_digest, mode=mode, runouts=tuple(runouts),
                         textures=tuple(textures))

    def preview(self, selection, texture=None):
        resolution = resolve(self.snapshot, selection, texture)
        if not resolution["rows"]:
            raise ValueError("selection contains no represented decisions")
        rows = []
        for row in resolution["rows"]:
            key, actions = self.keys[row["infoset"], row["combo"]]
            rows.append({"infoset": row["infoset"], "combo": row["combo"],
                         "turn": row["turn"], "river": row["river"], "hand": key[1],
                         "actions": actions, "baseline": self.baseline[0][key],
                         "reach": self.reach[key]})
        request = {"mode": selection.mode, "runouts": [list(r) for r in selection.runouts],
                   "textures": list(selection.textures)}
        return {"resolution": resolution, "rows": rows, "selection": request}

    def scenario(self, preview, mixes):
        if not mixes:
            raise ValueError("explicit hand mixes required")
        available = {(r["infoset"], r["combo"]): r for r in preview["rows"]}
        locks = []
        for identity, mix in sorted(mixes.items()):
            if identity not in available:
                raise ValueError("lock outside preview")
            row = available[identity]
            if len(mix) != len(row["actions"]) or any(type(p) not in (int, float) or
                    not 0 <= p <= 1 for p in mix) or abs(sum(mix) - 1) > 1e-10:
                raise ValueError("invalid action mix")
            locks.append({"infoset": identity[0], "combo": identity[1],
                          "actions": list(row["actions"]), "mix": list(mix)})
        body = {"schema": "pe-studio-plo4-lock/v1", "tree": self.tree_digest,
                "baseline": self.baseline_digest, "generation": 1,
                "selection": preview["selection"],
                "request": preview["resolution"]["request_digest"],
                "resolved": preview["resolution"]["resolved_digest"], "locks": locks}
        return {"body": body, "digest": digest(body)}

    def reopen(self, preview, document):
        body = document["body"]
        if digest(body) != document["digest"]:
            raise ValueError("scenario digest mismatch")
        mixes = {(r["infoset"], r["combo"]): r["mix"] for r in body["locks"]}
        if len(mixes) != len(body["locks"]) or self.scenario(preview, mixes) != document:
            raise ValueError("stale or changed scenario")
        return mixes

    def solve(self, preview, document):
        mixes = self.reopen(preview, document)
        fixed = {self.keys[identity][0]: tuple(mix) for identity, mix in mixes.items()}
        locked_flow = self.game.constrain(self.flows, 0, fixed)
        restricted = solve_pair(self.game, self.payoff, (locked_flow, self.flows[1]))
        restricted[0].update(fixed)
        matrix, rhs = locked_flow
        import numpy as np
        if np.max(np.abs(matrix @ realization(self.game, 0, restricted[0]) - rhs)) > 1e-8:
            raise ArithmeticError("locked policy violates sequence flow")
        frozen = dict(self.baseline[0])
        frozen.update(fixed)
        response, _ = maximize_response(-self.payoff.T, self.flows[1],
                                         realization(self.game, 0, frozen))
        frozen_pair = (frozen, self.game.policy(1, response))
        result = {}
        for name, pair, constraints in (("baseline", self.baseline, {}),
                                        ("flop_resolve", restricted, fixed),
                                        ("frozen_oop_response", frozen_pair, frozen)):
            metrics = evaluate(self.game, self.payoff, self.flows, pair, constraints)
            rows = metrics.pop("information_sets")
            metrics["selected_rows"] = [r for r in rows if
                (r["player"], r["hand"], r["history"], r["turn"], r["river"])
                in fixed]
            result[name] = metrics
        audit = [{"infoset": identity[0], "combo": identity[1],
                  "hand": self.keys[identity][0][1], "turn": self.keys[identity][0][3],
                  "river": self.keys[identity][0][4],
                  "actions": list(self.keys[identity][1]), "requested": list(mix),
                  "baseline": self.baseline[0][self.keys[identity][0]],
                  "flop_resolve": restricted[0][self.keys[identity][0]],
                  "frozen_oop_response": frozen[self.keys[identity][0]]}
                 for identity, mix in sorted(mixes.items())]
        return {"schema": "pe-studio-plo4-result/v1", "scenario_digest": document["digest"],
                "scope": "restricted synthetic PLO4 high, offline sequence-form LP",
                "lock_audit": audit, "modes": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", help="native library for texture selection")
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--worker", type=Path, help="execute a saved scenario")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    import os
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["OMP_NUM_THREADS"] = "1"
    if args.gui:
        from studio_plo4_editor import launch
        launch(args.library)
        return
    if args.worker:
        if not args.output:
            parser.error("--worker requires --output")
        document = json.loads(args.worker.read_text())
        selection = document["body"]["selection"]
        study = Study()
        texture = NativeTextures(args.library) if selection["mode"] == "texture" and args.library else None
        preview = study.preview(study.selection(**selection), texture)
        result = study.solve(preview, document)
        with args.output.open("x") as stream:
            json.dump(result, stream, sort_keys=True, allow_nan=False)
        return
    study = Study()
    preview = study.preview(study.selection("single", ((TURNS[0], RIVERS[0]),)))
    mixes = {(r["infoset"], r["combo"]): (0.8, 0.2, 0.) for r in preview["rows"]}
    scenario = study.scenario(preview, mixes)
    print(json.dumps({"scenario": scenario, "result": study.solve(preview, scenario)},
                     indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
