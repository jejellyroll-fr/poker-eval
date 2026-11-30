# Multilevel Residual MCCFR

Issue #360. Public domain API: `include/poker_eval/solver/pe_mr_mccfr.h`;
implementation: `src/solver/domain/mr_mccfr.c`.

This is an estimator primitive for a caller that can evaluate a hierarchy of
increasingly accurate value estimators. It does not own a game tree, deal
sampler, evaluator, or storage adapter. Those remain outside the domain and
are supplied by the application through values passed to the API.

## Estimator

Let `V0, V1, ..., VL` be vector-valued estimates under the same target measure.
At each update, the caller draws the base value `V0` and chooses one residual
level `l` with probability `p_l`, then evaluates the adjacent pair on the
same coupled sample. The returned vector is

```text
V0 + (Vl - V(l-1)) / p_l
```

Conditioned on prior history, if every level has the same target expectation,
the selected level is drawn with its predictable probability, and adjacent
values use the same coupling, then

```text
E[estimate | history]
  = E[V0 | history] + sum_l E[Vl - V(l-1) | history]
  = E[VL | history].
```

`pe_mr_mccfr_choose_level()` takes a caller-owned uniform variate and returns
a ticket containing the selected level and its probability. The caller owns
all random-number generation and all level evaluations. The probabilities
are recomputed from earlier successful observations only, so adaptation is
predictable. A ticket is single-use; a successful update makes other tickets
from that generation stale.

## Adaptive allocation

For each residual level, the estimator tracks the empirical mean of the
squared L2 residual and the observed cost of evaluating the adjacent pair.
After observations, it allocates probability in proportion to

```text
sqrt(empirical mean(||Vl - V(l-1)||^2) / empirical mean(pair cost)).
```

The configured positive probability floor is applied to every level before
normalization. Unobserved levels use their initial cost and a unit residual
prior, preventing an unseen level from losing support. If all observed
residuals are zero, allocation falls back to uniform scores. This is a
variance/cost heuristic, not a variance-reduction guarantee.

## Caller obligations and limits

- Every level must target the same distribution, including card-removal and
  opponent-range conditioning. Reweighting or incompatible conditional EVs
  invalidates the identity above.
- The adjacent level values must be evaluated on a common coupled sample;
  the API checks equal sample IDs, while the caller is responsible for the
  meaning and integrity of those IDs.
- The selected level must be drawn with the probability in its ticket. Do not
  change the selection distribution after receiving the ticket.
- `base_values` may use an independent fresh draw, but that draw must follow
  the same target measure. The base evaluation is required for every returned
  update by this primitive.
- The profile is not checkpointed, the estimator is not wired into the
  existing traversal, and no default sampling policy changes. The API does
  not establish a CFR convergence result or certify that a chosen hierarchy
  reduces wall-clock time or variance.

The proposed cheap proxy, approximate blocker aggregation, exact high-only
heads-up sweep, and independent pairwise reference can be evaluated by an
adapter without coupling the domain to those implementations. Independent
unbiasedness verification, frozen-policy confidence coverage, variance/cost
benchmarks, and traversal integration remain necessary before enabling this
as a solver policy.
