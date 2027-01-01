"""Validate selector projections against a manifest emitted by the C tree."""
from dataclasses import replace
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import struct
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research.runout_locks.native_projection import (
    NativeRiverBinding, map_native_cards, verify_native_ranges, verify_native_river_projection,
)
from research.runout_locks.selector import (
    Action, Combo, Decision, GAME, RoundedAction, StackAction, projection_digest, snapshot_from_port,
)
from research.strategic_constraints.analysis_contract import canonical_digest
from research.strategic_constraints.solver_bridge import CampaignSolverV3Port


def main(executable):
    manifest = json.loads(subprocess.check_output([executable, "--selector-manifest"], text=True))
    flop = ("Ks", "9d", "4c")
    history = (Action("BB", "flop", "check", "check"),
               Action("BB", "river", "check", "check"),
               Action("BTN", "river", "bet:1pot", "bet", 20, 20))
    actions = (Action("BB", "river", "fold", "fold", to_call=20),
               Action("BB", "river", "call", "call", to_call=20),
               Action("BB", "river", "raise_by:30chips", "raise", 50, 40, to_call=20),
               Action("BB", "river", "raise_by:60chips", "raise", 80, 40, to_call=20))
    decision = Decision("2h", "Ts", history, "BB", "test", actions,
                        (Combo("hand", ("Kh", "Qh", "Jh", "Th")),))
    seats = ("BTN", "BB")
    ranges = (((('As', 'Ah', 'Kd', 'Qd'), 2),),
              ((('Kh', 'Qh', 'Jh', 'Th'), 1), (('Ac', 'Ad', '7c', '6c'), .5),
               (('2c', '3c', '5c', '7c'), 0)))

    class ProjectionTests(unittest.TestCase):
        def verify(self, d=decision, m=manifest, digest=None):
            return verify_native_river_projection(m, flop, d, seats,
                                                  manifest_digest=digest or canonical_digest(m))

        def test_native_path_and_order(self):
            result = self.verify()
            self.assertEqual(result["path"], "r/check/bet:1")
            self.assertEqual(result["action_ids"], ("fold", "call", "raise:0.5", "raise:1"))
            with self.assertRaisesRegex(ValueError, "order or amounts"):
                self.verify(replace(decision, actions=actions[::-1]))
            with self.assertRaisesRegex(ValueError, "history"):
                self.verify(replace(decision, history=history[:-1] + (
                    replace(history[-1], seat="BB"),)))

        def test_explicit_suit_permutation_binds_board_and_holdings(self):
            # A four-cycle detects accidentally applying the inverse mapping.
            port_to_native, native_to_port = tuple("dhsc"), tuple("scdh")
            port_flop = map_native_cards(flop, native_to_port)
            port_board = map_native_cards((decision.turn, decision.river), native_to_port)
            port_combo = replace(decision.combos[0],
                                 cards=map_native_cards(decision.combos[0].cards, native_to_port))
            projected = replace(decision, turn=port_board[0], river=port_board[1], combos=(port_combo,))
            receipt = verify_native_river_projection(manifest, port_flop, projected, seats,
                manifest_digest=canonical_digest(manifest), suit_map=port_to_native)
            self.assertEqual(receipt["port_to_native_suits_cdhs"], port_to_native)
            self.assertEqual(verify_native_ranges(manifest, projected, seats, ranges, {"hand": 2},
                                                  suit_map=port_to_native)["combo_indices"], {"hand": 2})
            with self.assertRaisesRegex(ValueError, "board"):
                verify_native_river_projection(manifest, port_flop, projected, seats,
                                               manifest_digest=canonical_digest(manifest))
            with self.assertRaisesRegex(ValueError, "combo slot"):
                verify_native_ranges(manifest, projected, seats, ranges, {"hand": 2})
            with self.assertRaisesRegex(ValueError, "bijection"):
                verify_native_ranges(manifest, projected, seats, ranges, {"hand": 2}, suit_map=tuple("ddsc"))

        def test_short_all_in_bound_to_native_stack_and_reopening(self):
            native = json.loads(subprocess.check_output(
                [executable, "--selector-all-in-manifest"], text=True))
            all_in = StackAction("BB", "river", "all_in_raise_by:5chips:no_reopen",
                                 "all_in", 15, 30, to_call=10,
                                 stack_before=15, min_raise_before=10)
            short = replace(decision, history=history[:-1] + (
                Action("BTN", "river", "bet:0.5pot", "bet", 10, 20),),
                actions=(Action("BB", "river", "fold", "fold", to_call=10),
                         Action("BB", "river", "call", "call", to_call=10), all_in))
            result = self.verify(short, native)
            self.assertEqual(result["action_ids"][-1], "all-in")
            for change in ({"stack_before": 14}, {"min_raise_before": 9},
                           {"id": "all_in_raise_by:5chips:reopens"},
                           {"id": "all_in_raise_by:6chips:no_reopen"},
                           {"amount": 14}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    self.verify(replace(short, actions=short.actions[:-1] + (
                        replace(all_in, **change),)), native)

        def test_native_all_in_bet_and_short_call(self):
            native = json.loads(subprocess.check_output(
                [executable, "--selector-all-in-manifest"], text=True))
            root = replace(decision, history=history[:1], actions=(
                Action("BB", "river", "check", "check"),
                Action("BB", "river", "bet:0.5pot", "bet", 10, 20),
                StackAction("BB", "river", "all_in_bet:15chips:reopens", "all_in",
                            15, 20, stack_before=15, min_raise_before=2)))
            self.assertEqual(self.verify(root, native)["path"], "r")
            facing = replace(decision, history=history[:-1] + (
                Action("BTN", "river", "bet:1pot", "bet", 20, 20),), actions=(
                Action("BB", "river", "fold", "fold", to_call=20),
                StackAction("BB", "river", "all_in_call", "all_in", 15, 40,
                            to_call=20, stack_before=15, min_raise_before=20)))
            self.assertEqual(self.verify(facing, native)["path"], "r/check/bet:1")

        def test_short_all_in_in_history(self):
            native = json.loads(subprocess.check_output(
                [executable, "--selector-all-in-manifest"], text=True))
            jam = StackAction("BB", "river", "all_in_raise_by:5chips:no_reopen", "all_in",
                              15, 30, to_call=10, stack_before=15, min_raise_before=10)
            target = replace(decision, actor="BTN", history=history[:-1] + (
                Action("BTN", "river", "bet:0.5pot", "bet", 10, 20), jam), actions=(
                Action("BTN", "river", "fold", "fold", to_call=5, committed=10),
                Action("BTN", "river", "call", "call", to_call=5, committed=10)))
            self.assertEqual(self.verify(target, native)["path"], "r/check/bet:0.5/all-in")
            with self.assertRaisesRegex(ValueError, "history"):
                self.verify(replace(target, history=target.history[:-1] + (
                    replace(jam, min_raise_before=9),)), native)

        def test_rounded_size_must_match_native_chip_step(self):
            native = deepcopy(manifest)
            native["rounding_chip"] = 4
            bet = history[-1]
            rounded = RoundedAction(bet.seat, bet.street, bet.id, bet.kind, bet.amount,
                                    bet.pot_before, rounding_chip=4)
            projected = replace(decision, history=history[:-1] + (rounded,))
            self.assertEqual(self.verify(projected, native)["path"], "r/check/bet:1")
            with self.assertRaisesRegex(ValueError, "history"):
                self.verify(replace(projected, history=history[:-1] + (
                    replace(rounded, rounding_chip=5),)), native)

        def test_all_in_contract_sizes_and_limits(self):
            from research.runout_locks.selector import _port_action
            bet = StackAction("BB", "river", "all_in_bet:20chips:reopens", "all_in",
                              20, 20, stack_before=20, min_raise_before=2)
            call = StackAction("BB", "river", "all_in_call", "all_in", 7, 20,
                               to_call=10, stack_before=7, min_raise_before=10)
            _port_action(bet)
            _port_action(call)
            _port_action(StackAction("BB", "river", "all_in_raise_to:18chips:reopens",
                                    "all_in", 15, 30, to_call=10, committed=3,
                                    stack_before=15, min_raise_before=5))
            for invalid in (replace(bet, pot_before=19), replace(call, to_call=6),
                            replace(bet, stack_before=None)):
                with self.assertRaises(ValueError):
                    _port_action(invalid)

        def test_identity_board_and_amount(self):
            with self.assertRaisesRegex(ValueError, "digest"):
                self.verify(digest="sha256:wrong")
            with self.assertRaisesRegex(ValueError, "board"):
                self.verify(replace(decision, river="Jh"))
            with self.assertRaisesRegex(ValueError, "actor"):
                self.verify(replace(decision, actor="BTN"))
            with self.assertRaisesRegex(ValueError, "order or amounts"):
                self.verify(replace(decision, actions=actions[:2] + (
                    replace(actions[2], amount=51, id="raise_by:31chips"), actions[3])))
            for index in (0, 1):
                for change in ({"to_call": 0}, {"committed": 1}, {"amount": 1},
                               {"pot_before": 99}):
                    changed = list(actions)
                    changed[index] = replace(changed[index], **change)
                    with self.assertRaises(ValueError):
                        self.verify(replace(decision, actions=tuple(changed)))

        def test_port_binding_pins_native_manifest(self):
            nodes = {"target": {"kind": "decision", "player": "BB", "street": "river",
                                "ordered_board": [*flop, "2h", "Ts"], "infoset": "test",
                                "ordered_river_projection_digest": projection_digest(flop, decision),
                                "actions": [{"id": a.id, "child": "end"} for a in actions]},
                     "end": {"kind": "terminal", "payoffs": {"BB": 0, "BTN": 0}}}
            for i, action in enumerate(history):
                nodes[f"step{i}"] = {"kind": "decision", "player": action.seat,
                                      "street": action.street, "infoset": f"prior{i}",
                                      "actions": [{"id": action.id, "child":
                                                   f"step{i+1}" if i+1 < len(history) else "target"}]}
            game = {"players": ["BB", "BTN"], "root": "step0", "nodes": nodes,
                    "ordered_river_rules": {"schema": "pe-ordered-river-rules/v1", "game": GAME,
                                            "root_street": "flop", "flop": list(flop),
                                            "units": "integer_chips_added"}}
            port = CampaignSolverV3Port({"game": game, "optimizer": {}})
            binding = NativeRiverBinding(manifest, seats, canonical_digest(manifest),
                                         ranges, {"hand": 2})
            plain = snapshot_from_port(port, flop, {"target": decision}, {}, {}, 1)
            bound = snapshot_from_port(port, flop, {"target": decision}, {}, {}, 1,
                                       native_bindings={"target": binding})
            self.assertNotEqual(plain.tree_digest, bound.tree_digest)
            self.assertTrue(bound.projection_bound)
            suits, inverse = tuple("dhsc"), tuple("scdh")
            translated_flop = map_native_cards(flop, inverse)
            board = map_native_cards((decision.turn, decision.river), inverse)
            translated = replace(decision, turn=board[0], river=board[1], combos=(
                replace(decision.combos[0], cards=map_native_cards(decision.combos[0].cards, inverse)),))
            translated_game = deepcopy(game)
            translated_game["ordered_river_rules"]["flop"] = list(translated_flop)
            translated_game["nodes"]["target"]["ordered_board"] = [*translated_flop, *board]
            translated_game["nodes"]["target"]["ordered_river_projection_digest"] = projection_digest(
                translated_flop, translated)
            translated_port = CampaignSolverV3Port({"game": translated_game, "optimizer": {}})
            translated_binding = replace(binding, suit_map=suits)
            translated_snapshot = snapshot_from_port(translated_port, translated_flop, {"target": translated}, {}, {}, 1,
                native_bindings={"target": translated_binding})
            self.assertTrue(translated_snapshot.projection_bound)
            self.assertNotEqual(translated_snapshot.tree_digest, bound.tree_digest)
            with self.assertRaisesRegex(ValueError, "board"):
                snapshot_from_port(translated_port, translated_flop, {"target": translated}, {}, {}, 1,
                                   native_bindings={"target": binding})
            reweighted = json.loads(json.dumps(manifest))
            entry = reweighted["ranges"][0]
            entry["positive_weight_sum"] = entry["declared_weight_sum"] = 3
            indices = sorted("23456789TJQKA".index(c[0]) + 13 * "cdhs".index(c[1])
                             for c in ranges[0][0][0])
            encoded = ("pe-plo4-weighted-range/v1|1|[" + ",".join(map(str, indices)) +
                       "]:" + struct.pack(">d", 3.).hex() + ";")
            entry["hash"] = "sha256:" + hashlib.sha256(encoded.encode("ascii")).hexdigest()
            other = NativeRiverBinding(reweighted, seats, canonical_digest(reweighted),
                                       (((ranges[0][0][0], 3),), ranges[1]), {"hand": 2})
            rebound = snapshot_from_port(port, flop, {"target": decision}, {}, {}, 1,
                                         native_bindings={"target": other})
            self.assertEqual(bound.tree_digest, rebound.tree_digest)
            self.assertNotEqual(bound.strategy_digest, rebound.strategy_digest)
            scenario = snapshot_from_port(port, flop, {"target": decision}, {}, {"version": 2}, 2,
                                          native_bindings={"target": other}, baseline_snapshot=bound)
            self.assertEqual(scenario.baseline_digest, bound.strategy_digest)
            self.assertNotEqual(scenario.baseline_digest, rebound.strategy_digest)
            with self.assertRaisesRegex(ValueError, "baseline snapshot"):
                snapshot_from_port(port, flop, {"target": decision}, {}, {"version": 2}, 2,
                                   native_bindings={"target": other})
            with self.assertRaisesRegex(ValueError, "declared baseline"):
                snapshot_from_port(port, flop, {"target": decision}, {"wrong": 1}, {"version": 2}, 2,
                                   native_bindings={"target": other}, baseline_snapshot=bound)
            self.assertEqual(bound.strategy_digest, snapshot_from_port(
                port, flop, {"target": decision}, {}, {}, 1,
                native_bindings={"target": binding}).strategy_digest)
            from research.runout_locks.native_projection import prepare_native_river_projection
            with patch("research.runout_locks.native_projection.prepare_native_river_projection",
                       wraps=prepare_native_river_projection) as prepare:
                # The second port state is unreachable, but both native projections
                # are checked before port reachability is evaluated.
                with self.assertRaisesRegex(ValueError, "decision node"):
                    snapshot_from_port(port, flop, {"target": decision, "absent": decision}, {}, {}, 1,
                                       native_bindings={"target": binding, "absent": binding})
                self.assertEqual(prepare.call_count, 1)
            with self.assertRaisesRegex(ValueError, "exactly"):
                snapshot_from_port(port, flop, {"target": decision}, {}, {}, 1, native_bindings={})
            with self.assertRaisesRegex(ValueError, "digest"):
                snapshot_from_port(port, flop, {"target": decision}, {}, {}, 1,
                                   native_bindings={"target": replace(binding, manifest_digest="bad")})
            with self.assertRaisesRegex(ValueError, "range hash"):
                snapshot_from_port(port, flop, {"target": decision}, {}, {}, 1,
                                   native_bindings={"target": replace(binding, ranges=(
                                       ranges[0], ranges[1][:-1]))})
            with self.assertRaisesRegex(ValueError, "combo slot"):
                snapshot_from_port(port, flop, {"target": decision}, {}, {}, 1,
                                   native_bindings={"target": replace(binding, combo_indices={"hand": 0})})
            with self.assertRaisesRegex(ValueError, "supplied together"):
                snapshot_from_port(port, flop, {"target": decision}, {}, {}, 1,
                                   native_bindings={"target": replace(binding, ranges=None)})

    return not unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(ProjectionTests)).wasSuccessful()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
