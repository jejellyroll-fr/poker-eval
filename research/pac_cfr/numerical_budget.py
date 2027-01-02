"""Conservative interval budgets for specified IEEE round-to-nearest operations.

Inputs and interval endpoints are exact rationals. Bounds assume gradual
underflow, no overflow and the stated operation order. They do not model
flush-to-zero or an unspecified parallel reduction.
"""
from dataclasses import dataclass
from fractions import Fraction
from math import isfinite

from .local_regret_bound import number


def power_of_two(exponent):
    return Fraction(2) ** exponent


def exact_number(value):
    if isinstance(value, Fraction):
        return value
    if isinstance(value, float):
        if not isfinite(value):
            raise ValueError("non-finite input")
        return Fraction.from_float(value)
    return number(value)


@dataclass(frozen=True)
class BinaryFormat:
    precision: int
    min_exponent: int
    max_exponent: int

    @property
    def max_finite(self):
        return (2 - power_of_two(1 - self.precision)) * power_of_two(self.max_exponent)


F16 = BinaryFormat(11, -14, 15)
F32 = BinaryFormat(24, -126, 127)
F64 = BinaryFormat(53, -1022, 1023)


@dataclass(frozen=True)
class Interval:
    low: Fraction
    high: Fraction

    def __post_init__(self):
        object.__setattr__(self, "low", exact_number(self.low))
        object.__setattr__(self, "high", exact_number(self.high))
        if self.low > self.high:
            raise ValueError("inverted interval")

    @classmethod
    def point(cls, value):
        value = exact_number(value)
        return cls(value, value)

    def contains(self, value):
        return self.low <= exact_number(value) <= self.high

    def add(self, other):
        return Interval(self.low + other.low, self.high + other.high)

    def multiply(self, other):
        products = (self.low * other.low, self.low * other.high,
                    self.high * other.low, self.high * other.high)
        return Interval(min(products), max(products))

    def divide_positive(self, other):
        if other.low <= 0:
            raise ValueError("normalization mass is not proven positive")
        return self.multiply(Interval(1 / other.high, 1 / other.low))

    def clip_nonnegative(self):
        return Interval(max(Fraction(0), self.low), max(Fraction(0), self.high))

    def ordering(self, other):
        """Return a proven ordering, or None when intervals overlap."""
        if self.high < other.low:
            return -1
        if self.low > other.high:
            return 1
        if self.low == self.high == other.low == other.high:
            return 0
        return None

    def rounded(self, fmt):
        magnitude = max(abs(self.low), abs(self.high))
        if magnitude == 0:
            return self
        # Relative roundoff plus half the smallest subnormal covers both
        # normal and subnormal results under round-to-nearest.
        error = power_of_two(-fmt.precision) * magnitude + power_of_two(
            fmt.min_exponent - fmt.precision)
        if magnitude + error > fmt.max_finite:
            raise ValueError("finite result cannot be guaranteed")
        return Interval(self.low - error, self.high + error)


def sum_budget(values, fmt, *, order):
    """Bound a declared sequential or balanced pairwise reduction."""
    if order not in ("sequential", "pairwise"):
        raise ValueError("reduction order must be declared")
    values = list(values)
    if not values:
        return Interval.point(0)
    if order == "sequential":
        total = values[0]
        for value in values[1:]:
            total = total.add(value).rounded(fmt)
        return total
    if order == "pairwise":
        while len(values) > 1:
            values = [values[i].add(values[i + 1]).rounded(fmt)
                      if i + 1 < len(values) else values[i]
                      for i in range(0, len(values), 2)]
        return values[0]
    raise AssertionError("unreachable")


def dot_budget(left, right, fmt, *, fused=False):
    """Sequential multiply/add or fused multiply-add with one rounding."""
    left, right = list(left), list(right)
    if len(left) != len(right):
        raise ValueError("dot product lengths differ")
    total = Interval.point(0)
    for a, b in zip(left, right):
        product = a.multiply(b)
        if not fused:
            product = product.rounded(fmt)
        total = total.add(product).rounded(fmt)
    return total


def convert_format(value, fmt):
    """Round a point exactly to nearest, ties to even, or bound an interval."""
    if fmt not in (F16, F32, F64):
        raise ValueError("unsupported binary format")
    if value.low != value.high:
        return value.rounded(fmt)
    x = abs(value.low)
    if not x:
        return value
    exponent = x.numerator.bit_length() - x.denominator.bit_length()
    if x < power_of_two(exponent):
        exponent -= 1
    quantum = power_of_two(max(exponent, fmt.min_exponent) - fmt.precision + 1)
    rounded = round(x / quantum) * quantum
    if rounded > fmt.max_finite:
        raise ValueError("finite result cannot be guaranteed")
    return Interval.point(-rounded if value.low < 0 else rounded)


def mixed_dot_budget(left, right, *, storage, accumulator, order, fused=False):
    """Bound input storage conversion and declared accumulator arithmetic.

    Products and sums use the accumulator format. Fused operations are
    supported for sequential accumulation only. Wider binary formats can
    represent every value of a narrower format without another rounding.
    """
    formats = (F16, F32, F64)
    left, right = list(left), list(right)
    if (storage not in formats or accumulator not in formats or len(left) != len(right)
            or order not in ("sequential", "pairwise") or type(fused) is not bool
            or (fused and order != "sequential")):
        raise ValueError("invalid mixed dot contract")

    def convert(value):
        stored = convert_format(value, storage)
        if formats.index(accumulator) < formats.index(storage):
            return convert_format(stored, accumulator)
        return stored

    left, right = list(map(convert, left)), list(map(convert, right))
    if order == "sequential":
        return dot_budget(left, right, accumulator, fused=fused)
    products = [a.multiply(b).rounded(accumulator) for a, b in zip(left, right)]
    return sum_budget(products, accumulator, order="pairwise")


def assess_mixed_dot(left, right, *, storage, accumulator, order, fused=False,
                     absolute, relative):
    """Compare a declared mixed path with the exact reference and budget."""
    left, right = list(map(exact_number, left)), list(map(exact_number, right))
    if len(left) != len(right):
        raise ValueError("dot product lengths differ")
    reference = sum((a * b for a, b in zip(left, right)), Fraction(0))
    bound = mixed_dot_budget(map(Interval.point, left), map(Interval.point, right),
                             storage=storage, accumulator=accumulator, order=order, fused=fused)
    return {"reference": str(reference), "interval": [str(bound.low), str(bound.high)],
            "budget_pass": within_tolerance(bound, reference, absolute=absolute, relative=relative),
            "backend_verified": False}


def within_tolerance(interval, reference, *, absolute, relative):
    """Check the entire interval against a predeclared abs+rel budget."""
    reference, absolute, relative = map(exact_number, (reference, absolute, relative))
    if absolute < 0 or relative < 0:
        raise ValueError("negative tolerance")
    tolerance = absolute + relative * abs(reference)
    return max(abs(interval.low - reference), abs(interval.high - reference)) <= tolerance


def choose_dot_precision(left, right, *, absolute, relative, formats=("f16", "f32", "f64"),
                         fused=False):
    """Assess declared sequential dot products, including input conversion.

    This is an analytical budget under gradual underflow. It does not check
    the arithmetic mode or output of a backend.
    """
    supported = {"f16": F16, "f32": F32, "f64": F64}
    left, right = list(map(exact_number, left)), list(map(exact_number, right))
    if (len(left) != len(right) or not formats or len(set(formats)) != len(formats)
            or any(name not in supported for name in formats)):
        raise ValueError("invalid dot product or precision sequence")
    absolute, relative = map(exact_number, (absolute, relative))
    if absolute < 0 or relative < 0:
        raise ValueError("negative tolerance")
    reference = sum((a * b for a, b in zip(left, right)), Fraction(0))
    attempts = []
    selected = None
    for name in formats:
        fmt = supported[name]
        try:
            a = [Interval.point(v).rounded(fmt) for v in left]
            b = [Interval.point(v).rounded(fmt) for v in right]
            bound = dot_budget(a, b, fmt, fused=fused)
            passed = within_tolerance(bound, reference, absolute=absolute, relative=relative)
            attempts.append({"precision": name, "passed": passed,
                             "interval": [str(bound.low), str(bound.high)]})
        except ValueError as exc:
            passed = False
            attempts.append({"precision": name, "passed": False, "reason": str(exc)})
        if passed:
            selected = name
            break
    return {"reference": str(reference), "selected_precision": selected,
            "attempts": attempts, "backend_verified": False}


def regret_matching_bounds(regrets, fmt, *, order):
    """Bound clipped regret normalization for a declared reduction order.

    A uniform policy is established for zero support or mass below the GPU cutoff.
    If positive mass is uncertain, no probability interval is certified.
    """
    regrets = list(regrets)
    if not regrets or order not in ("sequential", "pairwise"):
        raise ValueError("nonempty regrets and a declared order required")
    positive = [r.clip_nonnegative() for r in regrets]
    if all(r.high == 0 for r in positive):
        uniform = Fraction(1, len(positive))
        return {"status": "uniform_zero_support",
                "policy": [Interval.point(uniform).rounded(fmt) for _ in positive]}
    mass = sum_budget(positive, fmt, order=order)
    # CUDA and OpenCL regret matching use the binary32 1e-9f cutoff.
    import struct
    threshold = Fraction.from_float(struct.unpack("f", struct.pack("f", 1e-9))[0])
    if mass.high <= threshold:
        uniform = Fraction(1, len(positive))
        return {"status": "uniform_threshold",
                "policy": [Interval.point(uniform).rounded(fmt) for _ in positive]}
    if mass.low <= threshold:
        return {"status": "unverified_thin_mass", "policy": None}
    bounds = []
    for value in positive:
        q = value.divide_positive(mass).rounded(fmt)
        bounds.append(Interval(max(Fraction(0), q.low), min(Fraction(1), q.high)))
    return {"status": "bounded", "policy": bounds}


def regret_update_budget(regret, delta, fmt, *, discount, clip):
    """Bound a rounded multiply/add with optional clipping of the previous regret."""
    if type(clip) is not bool or discount.low < 0 or discount.high > 1:
        raise ValueError("invalid discount or clipping mode")
    prior = regret.clip_nonnegative() if clip else regret
    return prior.multiply(discount).rounded(fmt).add(delta).rounded(fmt)


def normalized_mass(weight, mass, *, legal, fmt):
    """Keep structural support separate from numerical mass."""
    if type(legal) is not bool:
        raise ValueError("structural legality must be explicit")
    if not legal:
        if weight.low != 0 or weight.high != 0:
            raise ValueError("illegal support has nonzero weight")
        return Interval.point(0)
    if weight.low < 0:
        raise ValueError("nonnegative weight is not established")
    return weight.divide_positive(mass).rounded(fmt)


def fixture_report():
    """Run small FP32 reductions against exact dyadic reference values."""
    import struct

    def f32(value):
        return struct.unpack("f", struct.pack("f", float(value)))[0]

    rows = []
    for name, values in (("positive", [Fraction(1, 4), Fraction(1, 2), Fraction(3, 4)]),
                         ("cancellation", [2**24, 1, -(2**24)])):
        observed = f32(values[0])
        for value in values[1:]:
            observed = f32(observed + f32(value))
        reference = sum(values)
        bound = sum_budget(map(Interval.point, values), F32, order="sequential")
        rows.append({
            "case": name, "reference": str(reference), "observed_f32": observed,
            "interval": [str(bound.low), str(bound.high)],
            "observation_in_bound": bound.contains(Fraction.from_float(observed)),
            "budget": {"absolute": "0.00001", "relative": "0.00001"},
            "budget_pass": within_tolerance(bound, reference, absolute="0.00001",
                                            relative="0.00001"),
        })
    return {"schema": "pac-numerical-budget-fixture/v1",
            "scope": "sequential FP32 sums of exactly representable inputs",
            "cases": rows}


def mixed_fixture_report():
    paths = (("f16", F16, "f16", F16), ("f16", F16, "f32", F32),
             ("f32", F32, "f32", F32), ("f64", F64, "f64", F64))
    rows = []
    for storage_name, storage, acc_name, accumulator in paths:
        result = assess_mixed_dot([2048, 1, -2048], [1, 1, 1], storage=storage,
                                  accumulator=accumulator, order="sequential",
                                  absolute="0.01", relative=0)
        rows.append({"storage": storage_name, "accumulator": acc_name, **result})
    return {"schema": "pac-mixed-dot-fixture/v1", "order": "sequential",
            "fused": False, "absolute_budget": "0.01", "relative_budget": "0", "paths": rows}


if __name__ == "__main__":
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mixed", action="store_true", help="report mixed dot-product budgets")
    args = parser.parse_args()
    print(json.dumps(mixed_fixture_report() if args.mixed else fixture_report(), indent=2))
