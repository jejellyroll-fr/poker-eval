# Population action calibration primitives (#460)

`pe_population_calibrate_frequencies_v1` turns observed counts for one declared
decision context into a smoothed aggregate action distribution. The caller
supplies counts in the same canonical legal-action order as the context and a
symmetric Dirichlet prior per action. The function also returns marginal
Wilson score intervals and the fraction of declared opportunities that were
observed.

For action `a`, the reported point estimate is

```text
(observed[a] + prior_per_action) /
(sum(observed) + action_count * prior_per_action)
```

The interval is calculated from observed counts only; it is not narrowed by
the prior. With no observed actions, every action has interval `[0, 1]`. The
intervals are marginal and are not a simultaneous confidence region for the
whole distribution.

The API deliberately marks `hand_conditional_policy_identified` and
`selection_bias_corrected` false. Aggregate frequencies cannot identify a
unique hand-conditional policy, and this calculation does not correct
showdown selection, opportunity censoring, or sampling-window bias. Callers
must keep source provenance, context hashes, opportunity definitions, and
held-out split boundaries with the observations; this value-only domain
primitive does not load external files.

`pe_population_robust_evaluate_v1` compares action EV vectors for a finite set
of fully specified opponent scenarios. It requires the same context and legal
action hashes in every scenario. The nominal EV is the normalized weighted
mean across scenarios. The robust action maximizes the minimum EV after
subtracting the configured standard-error multiplier where a scenario supplies
standard errors. Scenarios with point estimates and no standard errors use
those point estimates as their lower values, so the caller must label their
uncertainty status separately.

This is a finite-set maximin primitive. It does not imply robustness to models
outside the supplied set, an exact best response, or a full-game exploitability
bound. It does not translate aggregate observations into node locks or apply
them automatically.

## Lock contracts by solver lane

The legacy multiway-postflop tree adapter accepts partial node action
frequencies: explicit frequencies stay fixed and the residual is distributed
over the remaining actions using the adapter's documented base weights. An
infeasible total is rejected. This is a node-level constraint and does not
identify a hand-conditional policy.

The v3 full-vector traversal enforces `PE_INFOSET_LOCKED` when the storage port
reports it. `PE_VALUES_LOCKED` must contain one complete distribution per
private combo in `[action][combo]` order. Every probability must be finite and
in `[0, 1]`, with each combo's action probabilities summing to one within
`1e-9`; missing or infeasible arrays stop traversal. Locked policies override
the game's strategy callback and regret matching. The traversal emits average
strategy weights for the fixed policy but does not accumulate regret deltas at
that infoset.

The v3 `ram` adapter exposes the required values and flags. Other storage and
traversal combinations have not been certified by this increment and must not
be described as supporting locks without their own enforcement tests. The
schema and held-out split runner are tracked in the separate #460 research
increments.
