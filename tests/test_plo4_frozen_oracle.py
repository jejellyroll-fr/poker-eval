"""Tests for the independent single-size river best-response oracle."""
import copy
import itertools
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.plo4_frozen_oracle import evaluate, parse_range, range_hash
from tools import bench_cuda_frozen_plo4 as bench

BOARD = "2c7dThJsQc"
RANGES = ["AsKsQd3c:2,AhAdKdKh:1", "9c8d5c6c:3,AcJdTd9d:0.5"]


def fixture(first):
    ranges = [parse_range(r, ()) for r in RANGES]
    spec = {
        "r": (first, ["check", "bet:1"]),
        "r/check": (1 - first, ["check", "bet:1"]),
        "r/check/bet:1": (first, ["fold", "call"]),
        "r/bet:1": (1 - first, ["fold", "call"]),
    }
    terminals = ["r/check/check", "r/check/bet:1/fold", "r/check/bet:1/call",
                 "r/bet:1/fold", "r/bet:1/call"]
    paths = list(spec) + terminals
    nodes, rows = [], []
    for path in paths:
        if path in spec:
            player, names = spec[path]
            actions = []
            for name in names:
                kind = "bet" if name == "bet:1" else name
                amount = 2 if kind in ("bet", "call") else 0
                actions.append(dict(id=name, kind=kind, amount=amount, to=amount, all_in=False,
                                    child=paths.index(path + "/" + name)))
            nodes.append(dict(id=paths.index(path), path=path, terminal=False,
                              player=player, actions=actions))
            rows.append(dict(node=paths.index(path), path=path, player=player, action_ids=names,
                             probabilities=[[0.2, 0.8], [0.8, 0.2]]))
        else:
            kind = "fold" if path.endswith("/fold") else "showdown"
            winner = (first if path.startswith("r/bet:1/") else 1 - first) if kind == "fold" else None
            nodes.append(dict(id=paths.index(path), path=path, terminal=True,
                              terminal_kind=kind, winner=winner))
    tree = dict(schema="pe-plo4-river-tree/v1", seats=2, board=BOARD, pot=2, stacks=[4, 4],
                invested=[0, 0], bet_fractions=[1], raise_fractions=[], all_in_action=False,
                rake=dict(fraction=0, cap=0), pot_limit=True, min_raise=2, first_to_act=first,
                tree_hash="tree", nodes=nodes)
    profile = dict(schema="pe-plo4-frozen-strategy/v1", board=[BOARD[i:i+2] for i in range(0, 10, 2)],
                   tree_hash="tree", range_hashes=[range_hash(r) for r in ranges],
                   combo_width=2, decisions=rows)
    return tree, profile, spec


def brute_response(first, spec, profile):
    # Enumerate complete pure strategies for each player, then average over deals.
    # Both hands in each range are disjoint from both opposing hands here.
    from research.sequence_form.plo_reference import omaha_high_rank
    board = [BOARD[i:i+2] for i in range(0, 10, 2)]
    ranges = [parse_range(r, board) for r in RANGES]
    ranks = [[omaha_high_rank(hand, board) for _, hand, _ in r] for r in ranges]
    rows = {r["path"]: r for r in profile["decisions"]}
    deals = [(i, j, a[2] * b[2]) for i, a in enumerate(ranges[0])
             for j, b in enumerate(ranges[1]) if not a[0] & b[0]]
    total = sum(w for _, _, w in deals)

    def visit(path, i, j, choices):
        if path == "r/check/check" or path.endswith("/call"):
            sign = (ranks[0][i] > ranks[1][j]) - (ranks[0][i] < ranks[1][j])
            return 1 if sign == 0 else (
                (2 if path == "r/check/check" else 4) if sign > 0 else
                (0 if path == "r/check/check" else -2))
        if path.endswith("/fold"):
            bettor = first if path.startswith("r/bet:1/") else 1 - first
            return 2 if bettor == 0 else 0
        player, actions = spec[path]
        index = (i, j)[player]
        if (path, index) in choices:
            action = choices[path, index]
            return visit(path + "/" + actions[action], i, j, choices)
        return sum(rows[path]["probabilities"][a][index] * visit(path + "/" + name, i, j, choices)
                   for a, name in enumerate(actions))

    def value(choices):
        return sum(w * visit("r", i, j, choices) for i, j, w in deals) / total

    baseline = value({})
    best = []
    for hero in (0, 1):
        keys = [(path, i) for path, (player, _) in spec.items() if player == hero for i in range(2)]
        values = [value(dict(zip(keys, actions))) for actions in itertools.product(range(2), repeat=len(keys))]
        best.append(max(values) if hero == 0 else 2 - min(values))
    return [best[0] - baseline, best[1] - (2 - baseline)]


class OracleTests(unittest.TestCase):
    def test_explicit_pot_scales_payoffs_and_checks_contract(self):
        tree, profile, _ = fixture(1)
        baseline = evaluate(BOARD, RANGES, tree, profile)
        scaled = copy.deepcopy(tree)
        scaled.update(pot=63, stacks=[68.5, 68.5])
        for node in scaled["nodes"]:
            for action in node.get("actions", []):
                if action["kind"] in ("bet", "call"):
                    action.update(amount=63, to=63)
        result = evaluate(BOARD, RANGES, scaled, profile, {"pot": 63, "stack": 68.5})
        for actual, expected in zip(result["br_gap_chips"], baseline["br_gap_chips"]):
            self.assertAlmostEqual(actual, expected * 63 / 2, places=11)
        self.assertAlmostEqual(result["exploitability_chips"], baseline["exploitability_chips"] * 63 / 2)
        for change in ({"raise_fractions": [1]}, {"rounding_chip": 1}, {"all_in_action": True},
                       {"stacks": [63, 63]}, {"rake": {"fraction": .05, "cap": 0}}):
            invalid = dict(scaled, **change)
            with self.assertRaises(ValueError):
                evaluate(BOARD, RANGES, invalid, profile, {"pot": 63, "stack": 68.5})
        with self.assertRaises(ValueError):
            evaluate(BOARD, RANGES, scaled, profile)

    def test_best_response_matches_complete_pure_strategy_enumeration(self):
        for first in (0, 1):
            with self.subTest(first=first):
                tree, profile, spec = fixture(first)
                result = evaluate(BOARD, RANGES, tree, profile)
                expected = brute_response(first, spec, profile)
                for actual, want in zip(result["br_gap_chips"], expected):
                    self.assertAlmostEqual(actual, want, places=12)
                self.assertAlmostEqual(result["exploitability_chips"], sum(expected) / 2, places=12)

    def test_rejects_tampered_contract_and_policy(self):
        tree, profile, _ = fixture(1)
        for mutate in (
                lambda t, p: t["nodes"][0]["actions"][1].update(amount=3),
                lambda t, p: t["nodes"][-1].update(terminal_kind="fold"),
                lambda t, p: p["decisions"][0]["probabilities"][0].__setitem__(0, math.nan),
                lambda t, p: p["decisions"].pop(),
                lambda t, p: p["range_hashes"].reverse()):
            t, p = copy.deepcopy(tree), copy.deepcopy(profile)
            mutate(t, p)
            with self.assertRaises(ValueError):
                evaluate(BOARD, RANGES, t, p)

    def test_range_sorting_weights_and_blockers(self):
        self.assertEqual(parse_range("AhAdKdKh:1,AsKsQd3c:2", ()),
                         parse_range("AsKsQd3c:2,AhAdKdKh:1", ()))
        for text in ("AsAsQd3c", "AsKsQd3c:-1", "AsKsQd3c:nan", "AsKsQd3c,AsKsQd3c"):
            with self.assertRaises(ValueError):
                parse_range(text, ())
        with self.assertRaises(ValueError):
            parse_range("AsKsQd3c", ["As"])

    def test_rejects_empty_compatible_mass(self):
        tree, profile, _ = fixture(1)
        ranges = ["AsKsQd3c,AsAhAdKd"] * 2
        profile["range_hashes"] = [range_hash(parse_range(r, ())) for r in ranges]
        with self.assertRaisesRegex(ValueError, "compatible"):
            evaluate(BOARD, ranges, tree, profile)

    def test_campaign_rejects_native_certificate_disagreement(self):
        tree, profile, _ = fixture(1)
        profile["strategy_hash"] = "policy"
        oracle = evaluate(BOARD, RANGES, tree, profile)
        for error in (0, 0.1):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as temp:
                folder = Path(temp) / "run"
                args = SimpleNamespace(lane="lane", certifier="cert", board=BOARD,
                    range0=RANGES[0], range1=RANGES[1], iterations=5, timeout=1,
                    tolerance=1e-8, policy_tolerance=1e-4)

                def invoke(command, _timeout):
                    if command[0] == "lane":
                        (folder / "tree.json").write_text(json.dumps(tree))
                        (folder / "policy.json").write_text(json.dumps(profile))
                        solved = dict(update_backend="cpu_ref", progress=dict(iteration=5, complete=True),
                                      range_hashes=profile["range_hashes"],
                                      metrics=dict(exploitability_chips=oracle["exploitability_chips"]))
                        (folder / "solve.json").write_text(json.dumps(solved))
                        return "", 1, None
                    cert = dict(schema="pe-plo4-tree-certification/v1", verdict="certified",
                        tree_hash="tree", range_hashes=profile["range_hashes"], strategy_hash="policy",
                        exploitability=dict(chips=oracle["exploitability_chips"]),
                        policy_value=dict(chips=oracle["policy_value_chips"]),
                        br_gap=dict(chips=[oracle["br_gap_chips"][0] + error, oracle["br_gap_chips"][1]]))
                    return json.dumps(cert), 1, None

                with patch.object(bench, "invoke", side_effect=invoke):
                    result = bench.measure(args, "cpu", folder)
                self.assertEqual(result["status"], "failed" if error else "certified")


if __name__ == "__main__":
    unittest.main()
