"""Card strings passed to the Python binding must not leak memory.

PyList2CardMask used to strdup() every card name and never free the copies,
so each string card cost two small allocations (about 32 bytes) for the life
of the process. Integer cards were not affected.

The copies came from the C allocator, which tracemalloc does not see, so the
test watches the peak resident size of the process instead.
"""
import os
import sys
import unittest

try:
    import resource
except ImportError:  # Windows
    resource = None

try:
    # An installed wheel ships pokereval.py next to the extension.
    import pokereval
except ImportError:
    # A CMake build only has pypokereval on PYTHONPATH; take the wrapper
    # from the source tree.
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bindings", "python"))
    import pokereval
import pypokereval  # noqa: E402

HOLE = ["As", "Ks", "Qd", "Jc", "9h"]
BOARD = ["Ts", "2d", "3c"]
WARMUP_CALLS = 5_000
CALLS = 200_000
# The leak grew the process by about 32 MB (evaln) and 51 MB
# (best_hand_value) over CALLS calls. The margin absorbs allocator noise.
MAX_GROWTH_BYTES = 8 * 1024 * 1024


def peak_rss_bytes():
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # Bytes on macOS, KiB on the other platforms.
    return peak if sys.platform == "darwin" else peak * 1024


@unittest.skipIf(resource is None, "needs getrusage()")
class TestCardStringMemory(unittest.TestCase):
    def setUp(self):
        self.pe = pokereval.PokerEval()

    def assert_no_growth(self, call):
        for _ in range(WARMUP_CALLS):
            call()
        before = peak_rss_bytes()
        for _ in range(CALLS):
            call()
        growth = peak_rss_bytes() - before
        self.assertLess(
            growth, MAX_GROWTH_BYTES,
            "%.0f bytes leaked per call" % (growth / CALLS))

    def test_evaln(self):
        self.assert_no_growth(lambda: self.pe.evaln(HOLE))

    def test_best_hand_value(self):
        self.assert_no_growth(lambda: self.pe.best_hand_value("hi", HOLE, BOARD))

    def test_rejected_card(self):
        cards = HOLE[:4] + ["Zz"]

        def call():
            try:
                self.pe.evaln(cards)
            except RuntimeError:
                pass

        self.assert_no_growth(call)


class TestCardStringParsing(unittest.TestCase):
    def setUp(self):
        self.pe = pokereval.PokerEval()

    def test_strings_match_integers(self):
        self.assertEqual(self.pe.evaln(HOLE),
                         self.pe.evaln(self.pe.string2card(HOLE)))
        self.assertEqual(
            self.pe.best_hand_value("hi", HOLE, BOARD),
            self.pe.best_hand_value("hi", self.pe.string2card(HOLE),
                                    self.pe.string2card(BOARD)))

    def test_case_is_ignored(self):
        self.assertEqual(self.pe.evaln(["aS", "kS", "qD", "Jc", "9H"]),
                         self.pe.evaln(HOLE))

    def test_invalid_names_are_reported_in_full(self):
        for name in ("", "A", "Zz", "Ax", "Zebra"):
            with self.subTest(name=name):
                with self.assertRaisesRegex(
                        RuntimeError, "^card %s is not a valid card name$" % name):
                    self.pe.evaln(HOLE[:4] + [name])

    def test_string_without_utf8_form_raises(self):
        # A lone surrogate has no UTF-8 encoding; this used to crash.
        with self.assertRaises(UnicodeEncodeError):
            self.pe.evaln(HOLE[:4] + ["\ud800"])


if __name__ == "__main__":
    print("testing", pypokereval.__file__)
    unittest.main()
