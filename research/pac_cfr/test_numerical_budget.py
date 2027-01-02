from fractions import Fraction
import random
import struct
import unittest

from .numerical_budget import (
    F16, F32, F64, Interval, choose_dot_precision, convert_format, dot_budget, fixture_report,
    mixed_dot_budget, mixed_fixture_report, normalized_mass,
    power_of_two, regret_matching_bounds, regret_update_budget, sum_budget, within_tolerance,
)


def f32(value):
    return struct.unpack("f", struct.pack("f", float(value)))[0]


class NumericalBudgetTests(unittest.TestCase):
    def test_exact_format_conversion_boundaries(self):
        for value, expected in ((1 + power_of_two(-11), 1),
                                (1 + 3 * power_of_two(-11), 1 + power_of_two(-9)),
                                (power_of_two(-25), 0), (3 * power_of_two(-25), power_of_two(-23)),
                                (-3 * power_of_two(-25), -power_of_two(-23)), (65519, 65504)):
            with self.subTest(value=value):
                self.assertEqual(convert_format(Interval.point(value), F16), Interval.point(expected))
        with self.assertRaisesRegex(ValueError, "finite"):
            convert_format(Interval.point(65520), F16)

    def test_mixed_storage_and_accumulation(self):
        paths = mixed_fixture_report()["paths"]
        self.assertEqual([p["budget_pass"] for p in paths], [False, True, True, True])
        self.assertTrue(all(not p["backend_verified"] for p in paths))
        left = [Interval.point(v) for v in (2048, 1, -2048)]
        right = [Interval.point(1)] * 3
        for accumulator, fmt in ((F16, "e"), (F32, "f")):
            def rounded(x):
                return struct.unpack(fmt, struct.pack(fmt, x))[0]
            for order in ("sequential", "pairwise"):
                terms = [rounded(float(x.low)) for x in left]
                if order == "sequential":
                    result = 0.
                    for term in terms:
                        result = rounded(result + term)
                else:
                    result = rounded(rounded(terms[0] + terms[1]) + terms[2])
                bound = mixed_dot_budget(left, right, storage=F16, accumulator=accumulator, order=order)
                self.assertTrue(bound.contains(result))
        with self.assertRaises(ValueError):
            mixed_dot_budget(left, right, storage=F16, accumulator=F32, order="pairwise", fused=True)
        with self.assertRaises(ValueError):
            mixed_dot_budget(left, right[:1], storage=F16, accumulator=F32, order="sequential")

    def test_mixed_fused_cancellation(self):
        a, b = 1 + power_of_two(-23), 1 - power_of_two(-23)
        left, right = list(map(Interval.point, (-1, a))), list(map(Interval.point, (1, b)))
        fused = mixed_dot_budget(left, right, storage=F32, accumulator=F32, order="sequential", fused=True)
        separate = mixed_dot_budget(left, right, storage=F32, accumulator=F32, order="sequential")
        self.assertTrue(fused.contains(-power_of_two(-46)))
        self.assertTrue(separate.contains(0))

    def test_precision_escalation_and_refusal(self):
        result = choose_dot_precision([2048, 1, -2048], [1, 1, 1],
                                      absolute="0.001", relative=0)
        self.assertEqual(result["selected_precision"], "f32")
        self.assertFalse(result["attempts"][0]["passed"])
        self.assertFalse(result["backend_verified"])
        refused = choose_dot_precision([65536], [1], absolute=0, relative=0,
                                       formats=("f16",))
        self.assertIsNone(refused["selected_precision"])
        self.assertIn("reason", refused["attempts"][0])
        with self.assertRaises(ValueError):
            choose_dot_precision([1], [], absolute=1, relative=0)
        with self.assertRaises(ValueError):
            choose_dot_precision([1], [1], absolute=1, relative=0, formats=("unknown",))

    def test_binary16_subnormal_and_fused_bounds(self):
        smallest = power_of_two(-24)
        self.assertTrue(Interval.point(smallest).rounded(F16).contains(smallest))
        with self.assertRaises(ValueError):
            Interval.point(power_of_two(16)).rounded(F16)
        # Exact representable FP16 inputs with a cancellation after multiplication.
        a, b = 1 + power_of_two(-10), 1 - power_of_two(-10)
        bound = dot_budget([Interval.point(-1), Interval.point(a)],
                           [Interval.point(1), Interval.point(b)], F16, fused=True)
        self.assertTrue(bound.contains(-power_of_two(-20)))

    def test_float_inputs_preserve_binary_values(self):
        a, b = 0.1, -0.10000000000000002
        self.assertEqual(Interval.point(a).low, Fraction.from_float(a))
        self.assertNotEqual(Interval.point(a).low, Fraction("0.1"))
        bound = sum_budget([Interval.point(a), Interval.point(b)], F64, order="sequential")
        self.assertTrue(bound.contains(a + b))
        self.assertEqual(Interval.point("0.1").low, Fraction(1, 10))
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Interval.point(value)

    def test_binary64_subnormal_input_is_exact(self):
        smallest = float.fromhex("0x0.0000000000001p-1022")
        point = Interval.point(smallest)
        self.assertEqual(point.low, power_of_two(-1074))
        self.assertEqual(point.high, point.low)
        self.assertTrue(point.rounded(F64).contains(smallest))

    def test_predeclared_budgets_and_cancellation(self):
        positive, cancellation = fixture_report()["cases"]
        self.assertTrue(positive["observation_in_bound"])
        self.assertTrue(positive["budget_pass"])
        self.assertTrue(cancellation["observation_in_bound"])
        self.assertFalse(cancellation["budget_pass"])
        self.assertEqual(cancellation["observed_f32"], 0)
        self.assertEqual(cancellation["reference"], "1")

    def test_reduction_orders_cover_observed_float32(self):
        rng = random.Random(355)  # nosec B311
        values = [Fraction(rng.randrange(-1000, 1001), 32) for _ in range(257)]
        for order in ("sequential", "pairwise"):
            numbers = list(map(f32, values))
            if order == "sequential":
                total = numbers[0]
                for value in numbers[1:]:
                    total = f32(total + value)
            else:
                while len(numbers) > 1:
                    numbers = [f32(numbers[i] + numbers[i + 1])
                               if i + 1 < len(numbers) else numbers[i]
                               for i in range(0, len(numbers), 2)]
                total = numbers[0]
            bound = sum_budget(map(Interval.point, values), F32, order=order)
            self.assertTrue(bound.contains(Fraction.from_float(total)))

    def test_fma_and_separate_rounding(self):
        a = 1 + power_of_two(-23)
        b = 1 - power_of_two(-23)
        left = [Interval.point(-1), Interval.point(a)]
        right = [Interval.point(1), Interval.point(b)]
        fused = dot_budget(left, right, F32, fused=True)
        separate = dot_budget(left, right, F32)
        self.assertTrue(fused.contains(-power_of_two(-46)))
        self.assertTrue(separate.contains(0))
        self.assertTrue(dot_budget(left, right, F64).contains(-power_of_two(-46)))
        with self.assertRaises(ValueError):
            dot_budget(left, right[:1], F32)

    def test_support_and_thin_mass(self):
        zero = Interval.point(0)
        self.assertEqual(normalized_mass(zero, zero, legal=False, fmt=F32), zero)
        with self.assertRaisesRegex(ValueError, "positive"):
            normalized_mass(zero, zero, legal=True, fmt=F32)
        with self.assertRaisesRegex(ValueError, "positive"):
            normalized_mass(Interval.point(1), Interval(-1, 1), legal=True, fmt=F32)
        with self.assertRaisesRegex(ValueError, "illegal"):
            normalized_mass(Interval.point(1), Interval.point(1), legal=False, fmt=F32)
        tiny = normalized_mass(Interval.point(power_of_two(-130)),
                               Interval.point(power_of_two(-129)), legal=True, fmt=F32)
        self.assertTrue(tiny.contains(Fraction(1, 2)))

    def test_regret_policy_support_and_rounding(self):
        for order in ("sequential", "pairwise"):
            result = regret_matching_bounds([Interval.point(-2), Interval.point(0)], F32, order=order)
            self.assertEqual(result["status"], "uniform_zero_support")
            self.assertTrue(all(p.contains(Fraction(1, 2)) for p in result["policy"]))
            result = regret_matching_bounds([Interval.point(1), Interval.point(3),
                                             Interval.point(-2)], F32, order=order)
            self.assertEqual(result["status"], "bounded")
            for bound, expected in zip(result["policy"], (Fraction(1, 4), Fraction(3, 4), 0)):
                self.assertTrue(bound.contains(expected))
            uncertain = regret_matching_bounds([Interval(-1, 1)], F32, order=order)
            self.assertEqual(uncertain["status"], "unverified_thin_mass")
            self.assertIsNone(uncertain["policy"])
        with self.assertRaises(ValueError):
            regret_matching_bounds([], F32, order="sequential")

    def test_gpu_threshold_and_preupdate_clipping(self):
        tiny = [Interval.point("1e-12"), Interval.point("2e-12")]
        result = regret_matching_bounds(tiny, F32, order="sequential")
        self.assertEqual(result["status"], "uniform_threshold")
        self.assertTrue(all(p.contains(Fraction(1, 2)) for p in result["policy"]))
        updated = regret_update_budget(Interval.point(-4), Interval.point(3), F32,
                                       discount=Interval.point("0.5"), clip=True)
        self.assertTrue(updated.contains(3))

    def test_regret_update_clipping_and_discount(self):
        r, delta, discount = Interval.point(2), Interval.point(-2), Interval.point("0.5")
        self.assertTrue(regret_update_budget(r, delta, F32, discount=discount,
                                             clip=True).contains(-1))
        self.assertTrue(regret_update_budget(r, delta, F32, discount=discount,
                                             clip=False).contains(-1))
        with self.assertRaises(ValueError):
            regret_update_budget(r, delta, F32, discount=Interval(0, 2), clip=True)

    def test_clipping_overflow_and_budget_boundaries(self):
        self.assertEqual(Interval(-2, 1).clip_nonnegative(), Interval(0, 1))
        self.assertIsNone(Interval(0, 2).ordering(Interval(1, 3)))
        self.assertEqual(Interval(0, 1).ordering(Interval(2, 3)), -1)
        self.assertEqual(Interval.point(1).ordering(Interval.point(1)), 0)
        with self.assertRaisesRegex(ValueError, "finite"):
            Interval.point(power_of_two(128)).rounded(F32)
        self.assertTrue(within_tolerance(Interval(0, 2), 1, absolute=1, relative=0))
        self.assertFalse(within_tolerance(Interval(0, 2), 1, absolute="0.99", relative=0))
        with self.assertRaises(ValueError):
            sum_budget([], F32, order="unspecified")
        with self.assertRaises(ValueError):
            within_tolerance(Interval.point(0), 0, absolute=-1, relative=0)


if __name__ == "__main__":
    unittest.main()
