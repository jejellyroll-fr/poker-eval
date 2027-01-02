# Numerical budgets for kernel experiments

This reference propagates conservative rational intervals for declared
operations under IEEE binary32 or binary64 round-to-nearest with gradual
underflow. Inputs must be exact representations of the values entering the
operation. Include an explicit rounding step when converting inputs. The
reference does not cover flush-to-zero, approximate reciprocals, unknown
reduction order or device-specific fast-math transformations.

For precision `p` and minimum normal exponent `emin`, the absolute
rounding error of a finite result `x` is bounded by
`2^-p |x| + 2^(emin-p)`. The second term is half the smallest subnormal.
Interval arithmetic uses exact rational endpoints, then expands by this bound.
Potential overflow is rejected conservatively. This bound can be loose,
especially for cancellation and long reductions.

## Operation contracts

* Sequential and balanced pairwise sums declare their actual reduction
  order. A different parallel order needs its own bound.
* Dot products distinguish separately rounded multiplication and addition
  from a fused multiply-add with one rounding.
* Clipping is applied to both interval endpoints. An action ordering is
  established only when the relevant intervals do not overlap.
* Normalization requires a proven positive denominator. Structural
  impossibility must be supplied separately from numerical mass. A legal
  zero or unresolved mass cannot be reclassified as impossible.
* Compare the entire output interval with a predeclared absolute plus
  relative budget around the reference. Record failures and any precision
  escalation before timing or ranking a kernel.

The included FP32 fixture uses an absolute and relative budget of 0.00001.
The positive sum passes. The cancellation sum `[2^24, 1, -2^24]` produces
zero under sequential FP32 rounding while its exact value is one, and fails
the budget. These thresholds apply to the fixture only.

```sh
python3 -m research.pac_cfr.numerical_budget
python3 -m unittest research.pac_cfr.test_numerical_budget
```

The tests also cover fused operations, clipping, thin legal mass, overflow,
and budget boundaries. The reference supplies a method for #355 and #627
experiments. Actual backend certification still requires the kernel's operation
trace, its arithmetic mode, measured outputs and an independent FP64 or exact
reference. No production default or backend capability is changed.

Python float inputs are interpreted as their exact binary values. Decimal strings and Fraction inputs retain their exact declared rational values. Non-finite floats are rejected.

## Precision escalation for declared dot products

`choose_dot_precision` evaluates binary16, binary32 and binary64 in the
specified order. It includes input conversion and each declared arithmetic
rounding, and selects the first interval inside the absolute/relative budget.
It reports failure when no format passes. Fused and separate operations are
distinct contracts. The result is an analytical budget under gradual
underflow, with `backend_verified` set to false. A real kernel still needs
its arithmetic mode and observed output checked against the contract.

## Regret matching and clipping

`regret_update_budget` models a separately rounded discount multiply and
delta addition, clipping the previous regret first when requested. `regret_matching_bounds` clips
regret intervals, bounds the declared sequential or pairwise positive sum,
and bounds each rounded division. It reports an unverified result when
positive mass cannot be established. Uniform fallback is certified only
when every regret is nonpositive or the positive sum is at most the GPU binary32 cutoff of 1e-9f. These are analytical operation bounds
under the stated arithmetic assumptions, with no backend certification.

## Mixed storage and accumulation

`mixed_dot_budget` rounds inputs to the declared storage format, then uses
the declared accumulator format for arithmetic. Widening between the supported
binary formats is exact. Point conversions use round-to-nearest, ties-to-even,
including subnormals. Overflow is rejected. Sequential accumulation supports
separate operations or FMA. Pairwise accumulation uses separately rounded
products and sums. Unspecified reduction orders and pairwise FMA are rejected.
`assess_mixed_dot` compares the resulting interval with an exact rational dot
product and a declared absolute/relative budget.

Run `python3 -m research.pac_cfr.numerical_budget --mixed` for the cancellation
fixture. Its FP16-storage/FP32-accumulation path passes the declared budget,
while FP16 accumulation fails. These are analytical bounds and do not verify
the arithmetic mode or performance of a CPU or GPU backend.
