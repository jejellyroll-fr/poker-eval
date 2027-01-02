"""Compare every reachable native betting branch with the Python reference."""

from research.cd_cfr.native_library import load_library

import ctypes as C
import os
import unittest

from betting import actions, start_betting, step


class Rules(C.Structure):
    _fields_ = [("players", C.c_int), ("button", C.c_int), ("ante", C.c_int64),
                ("stacks", C.c_int64 * 6), ("fixed_raise", C.c_int64), ("limit", C.c_int)]


class Deal(C.Structure):
    _fields_ = [("types", C.c_uint8 * 6), ("weight", C.c_uint32)]


class Runout(C.Structure):
    _fields_ = [("turn", C.c_uint8 * 2), ("river", C.c_uint8 * 2)]


Settle = C.CFUNCTYPE(C.c_int, C.c_size_t, C.POINTER(C.c_int64), C.c_uint32,
                     C.POINTER(C.c_double), C.c_void_p)
Terminal = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)
Count = C.CFUNCTYPE(C.c_uint16, C.c_void_p, C.c_void_p)
Player = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)
Action = C.CFUNCTYPE(C.c_void_p, C.c_void_p, C.c_uint16, C.c_void_p)
Value = C.CFUNCTYPE(C.c_double, C.c_void_p, C.c_int, C.c_void_p)
Chance = C.CFUNCTYPE(C.c_void_p, C.c_void_p, C.c_int, C.c_void_p)
Street = C.CFUNCTYPE(C.c_int8, C.c_void_p, C.c_void_p)


class Game(C.Structure):
    _fields_ = [("root", C.c_void_p), ("user", C.c_void_p), ("players", C.c_uint8),
                ("terminal", Terminal), ("player", Player), ("count", Count),
                ("key", C.c_void_p), ("action", Action), ("probability", C.c_void_p),
                ("value", Value), ("sample", C.c_void_p), ("sample_user", C.c_void_p),
                ("sample_child", C.c_void_p), ("chance", Chance),
                ("footprint", C.c_void_p), ("street", Street)]


@unittest.skipUnless(os.environ.get("PE_MULTIBOARD_SOLVER_LIB"), "native solver library required")
class BettingParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = load_library(os.environ["PE_MULTIBOARD_SOLVER_LIB"])
        cls.lib.pe_mb_multi_create_streets_restricted.argtypes = [
            C.POINTER(Rules), C.POINTER(Deal), C.POINTER(Runout), C.c_size_t,
            Settle, C.c_void_p, C.c_void_p, C.c_void_p, C.c_uint]
        cls.lib.pe_mb_multi_create_streets_restricted.restype = C.c_void_p
        cls.lib.pe_mb_multi_game.argtypes = [C.c_void_p]
        cls.lib.pe_mb_multi_game.restype = C.POINTER(Game)
        cls.lib.pe_mb_multi_destroy.argtypes = [C.c_void_p]

    def compare_tree(self, stacks, button, ante, limit, fixed, restricted):
        n = len(stacks)
        rules = Rules(players=n, button=button, ante=ante, fixed_raise=fixed or 0,
                      limit=("nl", "pl", "fl").index(limit))
        rules.stacks[:n] = stacks

        @Settle
        def settle(_deal, contributions, folded, awards, _user):
            winner = next(p for p in range(n) if not folded & (1 << p))
            awards[winner] = sum(contributions[p] for p in range(n))
            return 0

        deal = Deal(weight=1)
        runout = Runout((C.c_uint8 * 2)(0, 1), (C.c_uint8 * 2)(2, 3))
        ctx = self.lib.pe_mb_multi_create_streets_restricted(
            C.byref(rules), C.byref(deal), C.byref(runout), 1, settle, None, None, None,
            int(restricted))
        self.assertTrue(ctx, "native tree construction failed")
        try:
            game = self.lib.pe_mb_multi_game(ctx).contents
            native = game.chance(game.root, 0, game.user)
            initial = start_betting(stacks, button, ante, limit, fixed, restricted)
            visited = 0

            def visit(state, node, history):
                nonlocal visited
                visited += 1
                if state.status != "betting":
                    self.assertTrue(game.terminal(node, game.user), history)
                    winner = next(p for p in range(n) if p not in state.folded)
                    for p in range(n):
                        expected = (sum(state.contributions) if p == winner else 0) - state.contributions[p]
                        self.assertEqual(game.value(node, p, game.user), expected, history)
                    return
                legal = actions(state)
                self.assertFalse(game.terminal(node, game.user), history)
                self.assertEqual(game.player(node, game.user), state.pending[0], history)
                self.assertEqual(game.street(node, game.user), state.street + 1, history)
                self.assertEqual(game.count(node, game.user), len(legal), history)
                for index, action in enumerate(legal):
                    visit(step(state, action), game.action(node, index, game.user), history + (action,))

            visit(initial, native, ())
            self.assertGreater(visited, 0)
        finally:
            self.lib.pe_mb_multi_destroy(ctx)

    def test_all_limits_and_restrictions(self):
        for stacks in ([20, 20], [35, 60], [35, 60, 80], [10, 25, 50], [5, 10, 20]):
            for limit, fixed in (("nl", None), ("pl", None), ("fl", 15)):
                for restricted in (False, True):
                    for button in range(len(stacks)):
                        with self.subTest(stacks=stacks, limit=limit, restricted=restricted, button=button):
                            self.compare_tree(stacks, button, 10, limit, fixed, restricted)

    def test_opening_cap_boundaries(self):
        # Two antes make a 20-chip pot. A 15-chip fixed bet is legal
        # exactly at the cap; a larger all-in is outside this game.
        cases = ((30, "pl", None, True), (31, "pl", None, False),
                 (25, "fl", 15, True), (26, "fl", 15, False),
                 (100, "nl", None, True))
        for stack, limit, fixed, jam in cases:
            with self.subTest(stack=stack, limit=limit):
                state = start_betting([stack, stack], 0, 10, limit, fixed)
                self.assertEqual(actions(state), ("check", "all-in") if jam else ("check",))
                self.compare_tree([stack, stack], 0, 10, limit, fixed, False)


if __name__ == "__main__":
    unittest.main()
