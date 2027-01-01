import ctypes as C
import math
import os
from pathlib import Path
import random
import shutil
import subprocess  # nosec B404: local test execution
import tempfile
import unittest

from . import native_precision_oracle as oracle

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == "posix" and shutil.which("cc"), "requires a C compiler")
class NativePrecisionOracleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        library = Path(cls.temp.name) / "adaptive.so"
        subprocess.run([shutil.which("cc"), "-std=c99", "-O2", "-shared", "-fPIC", "-I", str(ROOT / "include"),  # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit
                        str(ROOT / "src/solver/domain/adaptive_precision.c"), "-lm", "-o", str(library)],
                       check=True, capture_output=True)
        cls.lib = oracle.bind(library)

    def plan(self, block, values, actions, combos):
        result = oracle.Result()
        buf = (C.c_double * len(values))(*values)
        code = self.lib.pe_adaptive_precision_block_plan(C.byref(block), None, buf,
                                                          actions, combos, C.byref(result))
        return code, result

    def test_selected_tiers_and_independent_bounds(self):
        rng = random.Random(355)  # nosec B311: deterministic test data
        tiers = set()
        cases = [([1., -1., 2., -2.], 2, 2, .01),
                 ([1., 1.00001, 2., 2.00001], 2, 2, 1e-6),
                 ([1., 1.], 2, 1, .01),
                 ([1e200, -1e200], 2, 1, 1e190),
                 ([1e-310, -1e-310], 2, 1, 1e-315)]
        for _ in range(250):
            scale = 10. ** rng.randint(-200, 200)
            values = [rng.uniform(-1, 1) * scale for _ in range(9)]
            cases.append((values, 3, 3, scale * 10. ** -rng.randint(2, 12)))
        for values, actions, combos, budget in cases:
            block = oracle.Block()
            self.assertEqual(self.lib.pe_adaptive_precision_block_init(C.byref(block), budget), 0)
            for _ in range(3):
                previous = oracle.Block.from_buffer_copy(block)
                status, result = self.plan(block, values, actions, combos)
                self.assertEqual(status, 0)
                oracle.audit(values, actions, combos, previous, result)
                tiers.add(result.precision)
                self.assertEqual(self.lib.pe_adaptive_precision_block_commit(C.byref(block), C.byref(result)), 0)
                self.assertNotEqual(self.lib.pe_adaptive_precision_block_commit(C.byref(block), C.byref(result)), 0)
                self.assertGreaterEqual(block.bound, previous.bound)
        self.assertEqual(tiers, {oracle.F64, oracle.F32, oracle.FIXED16})

    def test_rejects_nonfinite_and_detects_understatement(self):
        block = oracle.Block()
        self.assertEqual(self.lib.pe_adaptive_precision_block_init(C.byref(block), .01), 0)
        for value in (math.nan, math.inf, -math.inf):
            self.assertNotEqual(self.plan(block, [value, 1.], 2, 1)[0], 0)
        forged = oracle.Result(oracle.F32, 0., 0., 1, oracle.F64, 0)
        with self.assertRaisesRegex(ValueError, "underestimates"):
            oracle.audit([1.00000001, 2.], 2, 1, block, forged)
        forged = oracle.Result(oracle.F64, 0., 0., 1, oracle.F64, 0)
        block.bound = .001
        with self.assertRaisesRegex(ValueError, "accumulated"):
            oracle.audit([1., 2.], 2, 1, block, forged)

    def test_promotion_preserves_history_and_budget(self):
        block = oracle.Block()
        self.assertEqual(self.lib.pe_adaptive_precision_block_init(C.byref(block), .01), 0)
        tiers = []
        for values in ([1., 2.], [1., 1.], [1., 2.], [0., 0.], [1., 2.]):
            previous = oracle.Block.from_buffer_copy(block)
            status, result = self.plan(block, values, 2, 1)
            self.assertEqual(status, 0)
            oracle.audit(values, 2, 1, previous, result)
            self.assertEqual(self.lib.pe_adaptive_precision_block_commit(C.byref(block), C.byref(result)), 0)
            tiers.append(block.precision)
        self.assertEqual(tiers, [oracle.FIXED16, oracle.F64, oracle.FIXED16, oracle.F64, oracle.FIXED16])
        self.assertGreater(block.bound, 0.)
        self.assertEqual(block.promotions, 2)
        self.assertEqual(block.demotions, 3)


if __name__ == "__main__":
    unittest.main()
