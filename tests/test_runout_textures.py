import os
import unittest

from research.runout_strategy_reports.report import Decision, Identity, flop_jobs_report
from research.runout_strategy_reports.textures import NativeTextureIds, with_textures


class TextureTests(unittest.TestCase):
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
