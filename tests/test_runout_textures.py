import os
import unittest
from dataclasses import replace

from research.runout_strategy_reports.report import Decision, Identity, flop_jobs_report
from research.runout_strategy_reports.textures import NativeTextureIds, with_textures


class TextureTests(unittest.TestCase):
    def test_texture_groups_preserve_mass_and_conditional_reach(self):
        class Provider:
            identity = "test-texture/v1"

            def __call__(self, board):
                return 1 if board[0] == 0 else 2

        a = Identity("a", "family", "gen", "nlhe", (), 0, "flop", (0, 1, 2),
                     ("check", "bet:pot"), "bb", "reach")
        b, c, d = (replace(a, tree=tree, board=board) for tree, board in
                   (("b", (0, 3, 4)), ("c", (0, 5, 6)), ("d", (7, 8, 9))))
        targets = {"a": (a.board, 1), "b": (b.board, 3), "c": (c.board, 2), "d": (d.board, 4)}
        report = flop_jobs_report(targets, a, [
            ("a", Decision(a, (.8, .2), 1, (1, 2), sampled=False)),
            ("b", Decision(b, (.2, .8), 1, (3, 4), sampled=True)),
            ("d", Decision(replace(d, actions=("check", "bet:half")), (.5, .5), 1)),
        ])
        grouped = with_textures(report, Provider())["texture_groups"]
        self.assertEqual(len(grouped), 2)
        first, second = grouped
        self.assertEqual((first["expected_mass"], first["completed_mass"], first["censored_mass"]), (6, 4, 2))
        self.assertAlmostEqual(first["frequencies"][1], .65)
        self.assertAlmostEqual(first["ev"][1], 3.5)
        self.assertIn("sampled_policy_coverage", first["warnings"])
        self.assertIn("incomplete_target_coverage", first["warnings"])
        self.assertEqual(second["excluded_mass"], {"decision_mismatch": 4})
        self.assertIsNone(second["frequencies"])
        self.assertIsNone(second["ev"])
        self.assertIn("zero_exposure", second["warnings"])
        self.assertFalse(first["certified"])

    def test_texture_groups_do_not_impute_missing_ev_or_zero_reach(self):
        class Provider:
            identity = "constant/v1"

            def __call__(self, board):
                return 0

        a = Identity("a", "family", "gen", "nlhe", (), 0, "flop", (0, 1, 2),
                     ("check", "bet"), "bb", "reach")
        b = replace(a, board=(3, 4, 5))
        report = flop_jobs_report({"a": (a.board, 1), "b": (b.board, 3)}, a,
            [("a", Decision(a, (.2, .8), .5)), ("b", Decision(b, None, 0))])
        group = with_textures(report, Provider())["texture_groups"][0]
        self.assertEqual(group["exposure"], .5)
        self.assertEqual(group["frequencies"], (.2, .8))
        self.assertIsNone(group["ev"])
        self.assertIn("missing_ev", group["warnings"])

    def test_tagging_preserves_identity_and_weights(self):
        class Provider:
            identity = "test-texture/v1"

            def __call__(self, board):
                return sum(board)

        a = Identity("tree", "family", "gen", "nlhe", (), 0, "flop", (0, 1, 2),
                     ("check", "bet:pot"), "bb", "own-reach")
        report = flop_jobs_report({"a": (a.board, 3)}, a, [("a", Decision(a, (.2, .8), .5))])
        tagged = with_textures(report, Provider())
        self.assertEqual(tagged["rows"][0]["texture_id"], 3)
        self.assertEqual(tagged["exposure"], report["exposure"])
        self.assertNotIn("texture_id", report["rows"][0])
        with self.assertRaises(ValueError):
            with_textures(report, lambda board: 0)

    @unittest.skipUnless(os.environ.get("POKER_TEXTURE_LIBRARY"), "native library not supplied")
    def test_native_texture_ids(self):
        provider = NativeTextureIds(os.environ["POKER_TEXTURE_LIBRARY"])
        for board in ((0, 1, 2), (0, 1, 2, 13), (0, 1, 2, 13, 26)):
            self.assertEqual(provider(board), provider(board[::-1]))
        self.assertNotEqual(provider((0, 1, 2)), provider((0, 13, 26)))
        with self.assertRaises(ValueError):
            provider((0, 0, 1))


if __name__ == "__main__":
    unittest.main()
