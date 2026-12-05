# Retained strategic value metrics

Issue #553 adds a solver-domain contract for reporting how much of a named
reference policy's improvement over a simple baseline a candidate retains. It
reuses the existing strategy context and analysis row contracts. The new
`pe_strategy_retained_value_compute_v1()` function validates paired aggregate
evidence and computes the declared metrics; it does not read rows, evaluate a
game, or replace the independent evaluator.

`pe_strategy_retained_value_stream_v1()` reuses the bounded strategy-analysis
row stream. It obtains baseline, reference and candidate action distributions
from policy callbacks (the reference defaults to the source distribution in
each row), evaluates each against that row's conditional action EVs, and
reduces the shared support with constant memory. A callback can mark a policy
missing for a row; that row is excluded from all policy values and remains in
the coverage diagnostics. The caller still supplies a digest for the support
contract. When estimated action-EV errors are provided, the stream sums their
policy-weighted absolute bounds across rows; without complete uncertainty
coverage the ratio stays inconclusive.

## Value and recovery

For a frozen continuation policy `sigma`, one exact decision context, legal
action vocabulary, and a declared hand/reach measure `w`, the input supplies
weighted action values from the same complete-EV row support:

```text
V(policy) = sum_h w(h) * sum_a policy(a | h) * Q_sigma(h, a)
            / sum_h w(h)
```

The contract reports separately:

- Candidate value, frozen-source value, and signed candidate minus source
  value.
- Local best-action regret, `V(best legal action) - V(candidate)`. This is a
  frozen-continuation, per-decision quantity, not counterfactual regret or a
  global best response.
- Baseline-relative recovery,
  `(V(candidate) - V(baseline)) / (V(reference) - V(baseline))`, with the raw
  numerator and denominator, plus residual `V(reference) - V(candidate)`.
- Row counts, common-support reach, total reach, and coverage for the declared
  root-weighted or decision-conditional scope.

The caller supplies a common-support digest and the weighted sums. The domain
checks that the context, frozen policy, weight/EV provenance and denominator
agree in shape, and that support is complete for the declared row counts. The
digest remains caller-declared until a row-producing adapter verifies it. Run
the calculation once for root weighting and once for decision-conditional
weighting when both measures are available; never scale a subset loss to the
root or to bb/100 without its matching denominator.

The baseline and reference names, EV units, weight measure, context and hashes
are preserved in the result. The contract rejects unit fallback weights,
missing common support, incomplete input rows, mismatched source-policy hashes,
and negative local regret. Baseline, reference, candidate, source, weight, EV,
uncertainty and common-support identities are retained; when the reference
defaults to the source row policy, their hashes must match. It also retains
uncertainty provenance when supplied.
It distinguishes missing EV and missing policy coverage instead of filling
either with zero.

## Denominator uncertainty

A ratio is defined only when the reference improvement over baseline is
positive and exceeds the declared denominator tolerance and uncertainty bound.
Exact EV input uses the numerical tolerance. For estimated EVs, the caller
supplies standard errors and a multiplier. If paired covariance is available,
the contract uses it; otherwise it sums the standard errors as a conservative
bound. If the denominator interval overlaps the tolerance, the result is
`RATIO_INCONCLUSIVE`. Unknown uncertainty also leaves the ratio undefined.
Negative or greater-than-100% observed recovery values are retained without
clamping when the denominator is resolved.

For example, a 0.032 BB improvement from baseline and a 0.02336 BB candidate
gain produce 73% recovery and 0.00864 BB residual loss. These values describe
only the supplied context, frozen continuation, measure and support. They do
not establish whole-game value preservation, NashConv, exploitability, or
transfer to another context.

## Bounded PLO4 cross-check

`test_plo4_certification` also sends the existing bounded PLO4 river fixture
through `pe_plo4_cert_evaluate_profile_rows_v1` and the PLO4-to-analysis
adapter. For each of its four decision contexts, the retained-value stream
compares the frozen source policy with a check/fold baseline and a
bet/call candidate using the exact frozen-continuation action EVs. The same
call returns the existing independent exact best-response certificate for
that fixed profile. The regression checks both the per-context local metrics
and the certificate's unilateral gaps/NashConv, and requires at least one
local-regret aggregate to differ from its global BR gap. This keeps local
frozen-continuation regret distinct from game-level BR or exploitability.
The fixture is a bounded two-combo-per-player PLO4 river game; it makes no
claim about a larger game or an external solve.

The native `pe-solution-report` CLI can opt in to a versioned retained-value
section with constant baseline and candidate actions. It requires a complete
decision context, explicit non-fallback weights, and conditional action-EV
evidence. The report binds the measurements to source, context, EV, weight and
common-support hashes. Reports without the option keep their prior schema
version. The section labels its scope as decision-conditional and explicitly
leaves independent global BR, NashConv, and exploitability unevaluated.

Fitted strategy representations can be measured by the offline scorecard
research lane described in `strategy_scorecards.md`. That lane remains
experimental until held-out evaluation and independent PLO4 best-response
certification are integrated.
