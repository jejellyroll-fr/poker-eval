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
bound. Aggregate observations do not automatically become node locks or
identify a hand-conditional policy.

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
be described as supporting locks without their own enforcement tests.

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

## Robust exploitation under model misspecification (#558)

`research/population_calibration/robust_exploitation.py` consumes a bounded
finite set of zero-sum payoff matrices and compares four policies with an
exact rational simplex oracle: the reference model equilibrium, the nominal
best response to weighted opponent profiles, the robust maximin policy over
all declared models and opponent actions, and a safety-constrained exploit
under a preregistered worst-case security floor. The campaign contract is
`robust_exploitation.schema.json`; reports include paired nominal and
worst-case EV, per-model security regret, coverage, feasibility, bound
violations, leave-one-model-out sensitivity and source digests.

Stress models for calibration uncertainty, chronological drift, hidden-card
identification, incorrect range composition, action-size mismatch and adverse
outside-set models are reported separately. Safety holds only against the
declared finite model set. An outside-set model can violate the floor, and an
infeasible floor returns no policy. The matrices remain caller-supplied finite
fixtures; this tool does not infer population validity, certify a poker-tree
equilibrium or replace the production solver.

## Fold-conditioned pre-stack-off reconstruction (#558)

`research/population_calibration/prestack_fold_reconstruction.py` consumes a
bounded scenario with real Hold'em hole cards, a declared board, folded-player
ranges with per-combo fold probabilities for baseline and candidate policies,
continuing-player ranges, commitments and hero decision policies. It enumerates
compatible joint deals exactly, conditions on the fold event, and reports the
resulting continuing ranges, blocker-aware pair masses, per-hand root reach,
main/side-pot settlements, ties and row action EVs. Baseline and candidate
policies must have equal declared aggregate fold frequency; unequal frequency,
overlapping cards, invalid probabilities and inconsistent commitments fail
closed. The contract is `prestack_fold_reconstruction.schema.json`.

The fixture `fixtures/prestack-fold-reconstruction-v1.json` uses board
`2c 3d 4h 5s 9c`, folder range `AsAh`/`ThTd`, hero combos
`AsKc`/`6hTh`/`6c7c` and opponent combos `KhKd`/`6s7s`. Baseline fold
probabilities 25%/100% and candidate 75%/0% both give aggregate fold frequency
0.5, but hero root reach changes from 1, 1/4, 1/2 to 0, 3/4, 1/2 and the
conditional hero range changes from 1/3, 1/6, 1/2 to 0, 1/2, 1/2. Fold and
call EVs are -5 and +5/+5/+35/2; `6c7c` ties `6s7s` for a 7-high straight and
splits the main and side pots, yielding +5 net. With opportunity mass 300,
paired root EV changes from -875 to 1250 (delta 2125) and root opportunity
mass from 175 to 125.

The optional `--root-policy-evaluator build/tools/pe-population-root-rows`
passes generated row evidence through `root_policy_rows.py` and
`pe_population_compare_root_policy_rows_v1`, requiring exact agreement with the
rational reconstruction and rejecting conditional action EVs that differ
across upstream fold policies. The board is a fixed declared runout, not full
preflop equity over future boards. Digests bind fixture bytes but do not
authenticate an external population source; tied pot shares are exact
rationals rather than an odd-chip rule. No population validity, global
strategy improvement or production solver change follows.

## PLO4 river blocker-sensitivity benchmark (#558)

`research/population_calibration/plo4_blocker_sensitivity.py` evaluates a
bounded heads-up PLO4 river family with a fixed board, legal actions, pot,
stack, simple initial-pot rake deduction, hero reach and declared weighted
opponent range. Compatible opponent models declare equal aggregate fold
frequency within tolerance but different per-combo fold/call/raise policies.
For each hero combo the report gives exact compatible fold/call/raise masses,
check and bet EVs for each size, per-combo fold dispersion and tails, decision
flips with a tie tolerance, and signed weighted policy loss against the named
full-information-feature policy. That policy uses declared per-combo model
features and compatible showdown EVs, not clairvoyant hidden opponent cards;
the feature-limited arm is aggregate-only and blocker-blind, and fixed-model
evaluations are kept separate from bounded aggregate adaptation. Equal
policies imply zero policy loss and zero relative loss.

The fixture `fixtures/plo4-blocker-sensitivity-v1.json` has four models with
weighted aggregate fold frequency 1/2: nominal and three compatible variants.
Nominal hero-weighted loss is 0.95 with 2/3 decision flip rate;
`compatible-call-heavy` is the worst case at 1.583333 loss and 0.252660 signed
relative loss. `compatible-no-raise` matches full information on all hero
combos (zero loss and relative loss), while the fixed nominal policy has 1/3
flip rate and 1/3 loss on it. The exact pairwise oracle covers 2-card and
3-card private-card overlaps, blocked folds/continues, ties between hero
`H2-AcKcQcJc` and `O1`/`O2`, and zero-compatible-mass fail-closed behavior.
The test also cross-checks the action-mass operator against the #455
conditional-mass fixture and validates rejection of malformed contracts.

Contracts: `plo4_blocker_sensitivity.schema.json` and
`plo4_blocker_sensitivity_report.schema.json`. The fixture is a declared
synthetic family; the simple rake/stack/hero-fold branches, fixed board and
local policy metrics do not establish population validity, identify unique
per-combo policies from aggregate frequencies, certify a game equilibrium or
change production solver behavior. No new CFR engine or live assistance is
added.
