# Paired fixed-model policy comparison (#460)

`pe_population_compare_policies_v1` compares two complete action distributions
on the same declared decision context and finite opponent-model scenarios. The
caller supplies action EVs already calculated for each fully specified model;
the C solver domain validates scenario identity and computes the paired
strategy-level metrics. JSON loading, held-out split assignment and report
serialization remain outside the domain.

For policy `p` and model `m`, the point value is
`sum_a p[a] * action_ev[m][a]`. If the model provides per-action standard
errors, the conservative lower value subtracts
`uncertainty_multiplier * sum_a p[a] * standard_error[m][a]`. This linear
penalty does not assume the action estimates are independent. Policies must
sum to one within the documented tolerance; the API rejects them instead of
normalizing them.

The comparison reports weighted nominal EV, worst uncertainty-adjusted EV,
the empirical weighted lower decile, and the exact fixed-opponent response gap
for this one decision context. It also reports paired candidate-minus-baseline
EV deltas, so a held-out model can show both gain and loss against the same
baseline. Weighted summaries use scenario weights; worst-case values include
every declared model, including models with zero nominal weight.

## Misspecification fixture

The test uses the payoff matrix `[[3, -1], [1, 2]]`. Against the aggressive
opponent mix `[0.25, 0.75]`, the action EVs are `[0.5, 1.75]`. A candidate
adapted to that model chooses action 1 and gains `1.25` EV over the baseline
action 0. Against the held-out loose mix `[0.75, 0.25]`, action EVs are
`[2, 1.25]`; the same candidate loses `0.75` EV. The paired test checks both
outcomes and the finite-set aggregate, including a negative worst-case delta.

This matrix is an exact contract fixture, not a measured poker strategy or
real-population result. The response gap is a one-decision fixed-profile gap;
it is not a full-game best response, exploitability certificate or guarantee
outside the supplied scenarios. A research adapter may evaluate train and
validation partitions separately using the split artifact, but those results
must keep their source model hashes and selection-bias limitations attached.

## Root impact when reach changes (#558)

`pe_population_compare_root_policies_v1` extends the paired comparison for a
single decision context where an intervention changes how often that context
is reached. For each fixed opponent scenario, the caller provides baseline
and candidate root reach plus one shared opportunity mass. The domain computes
root contribution as `reach * opportunity_mass * conditional_policy_ev`, then
reports paired nominal, worst-case, and weighted lower-decile deltas. A
candidate can improve conditional EV and still reduce expected root value when
it makes the decision less likely to occur.

The API reuses the same finite scenario and policy validation as the local
comparison. It rejects non-finite or out-of-range reach and negative
opportunity mass. The caller remains responsible for binding these values to
verified observation denominators and reach/range provenance. This result is
one context over one declared finite model set; it must not be added across
overlapping decisions or described as a global strategy improvement.
