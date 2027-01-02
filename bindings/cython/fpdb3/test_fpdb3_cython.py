import os
import unittest

# Keep directory handles alive while the extension is loaded.
_dll_directories = []
if os.name == "nt":
    for directory in filter(None, os.environ.get("PE_FPDB_DLL_DIRS", "").split("|")):
        _dll_directories.append(os.add_dll_directory(directory))

from fpdb3_cython import exact_equity


def cards(text):
    return [text[i:i + 2] for i in range(0, len(text), 2)]


class ExactEquityTests(unittest.TestCase):
    def test_holdem_and_omaha(self):
        self.assertEqual(exact_equity("holdem", list(map(cards, ("AsAd", "KsKh"))),
                                      cards("2c4d7h9sJc")), [1.0, 0.0])
        self.assertEqual(exact_equity("omaha", list(map(cards, ("AsAd2c3d", "KsKhQcJd"))),
                                      cards("Ac7c8d9hTs")), [0.0, 1.0])
        self.assertEqual(exact_equity("holdem", list(map(cards, ("2c3d", "4c5d"))),
                                      cards("AsKsQsJsTs")), [0.5, 0.5])

    def test_extended_omaha_routes(self):
        for game, hero, villain, expected in (
                ("omaha5", "As5s9c9d7c", "KcKhQcQhJc", [0.0, 1.0]),
                ("omaha6", "As5s9c9d7c6c", "KcKhQcQhJcJh", [0.0, 1.0]),
                ("omaha5_8", "As5s9c9d7c", "KcKhQcQhJc", [0.5, 0.5])):
            with self.subTest(game=game):
                self.assertEqual(exact_equity(game, list(map(cards, (hero, villain))),
                                              cards("2c3d4hKsKd")), expected)

    def test_invalid_inputs(self):
        for game, pockets, board, dead in (
                ("unknown", ["AsAd", "KsKh"], "2c4d7h9sJc", ""),
                ("holdem", ["AsAd", "AsKh"], "2c4d7h9sJc", ""),
                ("holdem", ["AsAd", "KsKh"], "2c4d7h9s", ""),
                ("holdem", ["AsAd", "KsKh"], "2c4d7h9sJc", "As"),
                ("omaha", ["AsAd", "KsKh"], "2c4d7h9sJc", "")):
            with self.subTest(game=game, pockets=pockets), self.assertRaises(ValueError):
                exact_equity(game, list(map(cards, pockets)), cards(board), cards(dead))


if __name__ == "__main__":
    unittest.main()
