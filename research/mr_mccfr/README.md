# Multilevel residual estimates for frozen HU river actions

Issue #360 tests a three-level estimator before any sampled CFR integration.
The experiment uses synthetic PLO4 river ranges and a frozen opponent
response. It is an offline reference, with no production solver changes.

## Estimator

Draw a deal index J uniformly from the declared range. Each level returns
the same two importance-weighted action utilities.
The fixture weights legal hands by their reach and normalizes by the total
legal opponent mass. For an unnormalized counterfactual update, multiply
by the corresponding legal reach and chance factor. Blocked hands return
zero at every level. Level zero
uses private-card ranks, level one scores one five-card selection, and
level two evaluates exact Omaha high. The same index couples all levels.

Choose at most one correction independently of J with probabilities p1
and p2 fixed before the draw. Return

    V0(J) + 1[L=1] (V1(J)-V0(J))/p1 + 1[L=2] (V2(J)-V1(J))/p2.

Conditional on the past, averaging over L yields V2(J). Averaging over J
then yields the exact target. Probabilities may depend on past observations
provided they are fixed before the current draw, remain positive and
independent of J, and are recorded. The implementation uses fixed
probabilities with an explicit positive floor. It does not implement an
adaptive controller. For a fixed policy, subtracting its weighted value
from each estimated action value preserves unbiasedness of regret by
linearity. The caller must supply correct chance and opponent reach factors.

For one action write d1=V1-V0 and d2=V2-V1. Conditional second moment is
V0² + 2 V0(d1+d2) + d1²/p1 + d2²/p2. The finite-distribution oracle averages
this over J and subtracts the squared target mean for the variance.
This calculation assumes fixed finite levels and independent correction
selection. Fixed sample counts avoid optional-stopping claims. Small
probabilities can produce very high variance.

## Measurements

Run from the repository root

```bash
python3 -m unittest research.mr_mccfr.test_estimator
python3 -m research.mr_mccfr.benchmark > frozen_results.json
```

[Recorded results](frozen_results.json) use 2,000 draws, three alternating
runs, fixed correction probabilities 0.35 and 0.25, and 32, 128 and 512
opponent combinations. The exact action moments are computed by enumerating
the finite fixture. Timings include sampling, correction and lazy evaluation.
Evaluator caches are cleared before each run and the hero's ranks are
prepared before timing. Memory is the peak traced Python allocation in a
separate run, including evaluator cache growth. These costs depend heavily
on cache behavior and the Python implementation.

The ratio of plain variance times runtime to multilevel variance times
runtime is below 0.08 for both actions on all three cases. Higher is better.
The proposed 2x gate fails. The frozen estimator is unbiased on these
fixtures but has much larger variance. Stop before production integration.
The tests also check exact rational moments, a deliberately wrong correction,
lazy level evaluation, linear regret feedback and fixed-seed confidence
interval coverage on a bounded fixture. Normal intervals have no general
finite-sample coverage guarantee.

## Scope and prior work

[Multilevel Monte Carlo](https://doi.org/10.1287/opre.1070.0496) supplies the
telescoping idea. [VR-MCCFR](https://arxiv.org/abs/1809.03057) uses baseline
corrections in sampled CFR. This experiment uses a randomized level correction
and does not reproduce the full VR-MCCFR algorithm. No claim is made about
solver time-to-target, drift, multiway play or native traversal. A matched
MCCFR/VR-MCCFR solve and independent BR certificate would be required before
any solver-level performance claim.

## Past-only allocation pilot

`adaptive.py` freezes correction probabilities for blocks of 64 draws.
It estimates each residual's mean squared magnitude using inverse selection
probability weights from completed blocks. A square-root allocation using
declared cost proxies distributes a correction probability budget of 0.6,
with a floor of 0.01 per level. One unit of prior squared magnitude
initializes each level. The rule is a heuristic and does not guarantee
variance reduction. The unselected residual is never evaluated.

Conditional on the past, the probabilities are fixed before the independent
deal and correction draws. The same telescoping expectation therefore holds
at each draw. The checkpoint stores the completed and pending moments and
block position. Replaying a run also requires restoring the caller's random
streams. No optional-stopping or policy-drift guarantee is implied.

Run from the repository root

```sh
python3 -m unittest research.mr_mccfr.test_adaptive research.mr_mccfr.test_estimator -v
python3 -m research.mr_mccfr.adaptive_benchmark
```

[Adaptive results](adaptive_results.json) compare plain, fixed and adaptive
sampling on the same frozen PLO4 fixtures. Timing includes allocation and
recording, while exact conditional variance is evaluated separately.
The cost proxies are declared inputs, not measured per-level costs.
The adaptive variance-cost ratio remains below 1 for both actions on all
three fixtures. The 2x gate fails. No solver traversal is enabled, and
matched MCCFR/VR-MCCFR time-to-target remains unmeasured.

## Measured correction costs

`python3 -m research.mr_mccfr.measured_costs` profiles the incremental
level-1 and level-1-plus-level-2 evaluations on the same sampled indices,
clearing evaluator caches before each repeat. The median costs replace the
declared proxies in a separate past-only allocation run. The profile is
performed once per fixture and is excluded from the sampling-time ratios.
The benchmark rotates plain, fixed, proxy-adaptive and measured-adaptive
execution order. It records per-action exact conditional variance, sampling
wall time, probability vectors and separately traced peak Python memory.
The traced memory includes evaluator caches and sample storage.

In [the recorded run](measured_costs_results.json), the measured-cost
allocator's plain-to-multilevel variance-cost ratios range from 0.015 to
0.069 across the six action/fixture combinations. All miss the 2x gate.
The profiling overhead and a full solver time-to-target evaluation are
excluded, so the result supplies no evidence for production integration.
