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
bound. It does not apply node locks to a solver; callers that want constrained
solving must pass a separately validated aggregate lock through the existing
tree adapter.

The external aggregate-input contract is versioned as
`pe-population-observations/v1` under `research/population_calibration/`.
Its validator checks context hashes, source/window/selection metadata, legal
action vocabulary, opportunity denominators and observed counts. A synthetic
witness shows two different hand-conditional policies with the same aggregate
frequency, and the fixture keeps private-card and selection-bias limitations
explicit. The validator does not perform calibration. The offline
`pe-population-calibrate` adapter now consumes the validator's normalized TSV
and reports the domain's smoothed means, marginal Wilson intervals and
opportunity coverage. On the synthetic fixture, the C adapter returned the
known 50/50 fold/limp frequencies and 0.90476 coverage for the context with
100 unobserved opportunities. The domain remains independent of JSON, files
and sampling metadata.

The initial issue increment did not include a chronological/group split
runner, per-lane lock audit, or poker benchmark.

## Held-out campaign splits

`research/population_calibration/split_observations.py` assigns complete,
independently validated corpus manifests to train and validation sets. Its
campaign contract requires each declared UTC window to match the corpus's own
sampling window, records each source manifest's SHA-256 digest, and supports
two deterministic modes: chronological holdout of the latest non-overlapping
windows, or seeded whole-group holdout. Chronological mode rejects a group
that crosses the boundary; both modes keep every source manifest intact.

This adapter stays in the offline research layer. It does not change domain
calibration, solver behavior or strategy guarantees. A split report contains
assignments only; it is not evidence that an adapted policy improves EV. Real
population data, independent scenario evaluation and the supported solver
lane/lock audit remain outstanding acceptance work for #460.

## Held-out predictive evaluation

`research/population_calibration/evaluate_campaign.py` consumes the same
campaign manifest and deterministic split contract, aggregates counts by exact
context identity, and invokes `pe-population-calibrate --evaluate` through the
offline adapter:

```bash
python3 research/population_calibration/evaluate_campaign.py campaign.json \
  --calibrator build/tools/pe-population-calibrate \
  --output build/population-calibration-evaluation.json
```

The domain scores the train-smoothed distribution and a uniform baseline on
the held-out observed outcomes using multiclass Brier score and log loss. Scores
are averaged over observed outcomes only; unobserved opportunities contribute
to the reported coverage and are never imputed. Each context includes train
prediction intervals, held-out marginal Wilson intervals, action counts and
exact context hashes. Contexts absent from one side of the split are counted as
unmatched and excluded from predictive scoring; their held-out counts are
reported separately. Execution is bounded by the dataset, context and
action-row limits. The artifact contract is
`research/population_calibration/evaluation-report.schema.json`.

This evaluates aggregate frequency prediction only. It does not show that a
population-calibrated poker policy gains EV, infer a hand-conditional policy,
correct selection bias or change equilibrium / exploitability guarantees.
