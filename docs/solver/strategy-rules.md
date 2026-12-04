# Context scoped strategy rules

`pe_strategy_rules.h` exposes an opt-in post-solve rule extractor. The domain
API reads a frozen decision through a caller supplied batch callback, maps each
concrete hand to the existing typed hand features, and writes candidates to a
caller supplied buffer. It does not read files, serialize JSON, or run in the
CFR update path.

Every source must carry a complete `pe_strategy_context_v1_t` and the action
count from that same legal vocabulary. Applying a result requires an exact
context match. A BTN first-in rule therefore cannot be applied after a limp.
Only concrete hand masks are accepted in this initial API; abstract hand keys
need a separately validated mapping.

## Candidate metrics

Each candidate is a conjunction of at most `max_criteria` selected feature
dimensions and one deterministic `pe_hf_key`. The extractor enumerates all
observed conjunctions up to that bound. Candidates are retained even when a
configured threshold rejects them.

- `support_combos` counts rows, including zero reach rows.
- `support_weight` and `weighted_action_mass` use the supplied reach weights.
- `mean_action_probability` is weighted action mass divided by support weight.
- `dominant_combo_fraction` is the unweighted share of rows with a unique
  dominant action. Tied rows count toward support but not toward a dominant
  action.
- `dominant_probability_margin` is the gap between the largest and second
  largest weighted mean action probabilities.
- Conditional action EV is aggregated only when the source declares that EV
  kind and a row carries its full EV vector. Candidate EV weight/count and
  source provenance remain separate from probability/reach coverage; missing
  EV rows contribute no EV evidence. Raw counterfactual and best-response
  values are never relabeled as conditional action EV.

The weighted mean and per-combo dominant fraction remain separate. Mixed mode
returns the measured distribution. Dominant mode requires support,
probability, per-combo dominance, and margin thresholds. `source_action_mass`
is reported independently of rule thresholds, so hiding every fold rule does
not remove folds from the source strategy.

Candidate storage, maximum returned rule count, and batch size are explicit
resource limits. Candidate storage and batch size bound memory; `max_rules`
selects the highest support candidates using a deterministic tie break.
Exhausting the
candidate buffer returns `PE_STRATEGY_RULE_ERR_BUDGET`, sets
`budget_exhausted`, and leaves the result incomplete; callers must not present
that partial search as proof that no rule exists. Raw candidates are ordered
by qualification, support weight, support count, then predicate key.
Overlapping
rules are not summed: application picks the most specific qualifying rule
and reports the overlap count and distribution conflict flag.

## Source-row evaluation

`pe_strategy_rules_evaluate_source_v1` performs a separate bounded streaming
pass over the frozen source rows after extraction. It applies the resolved
rules row by row and reports source and predicted action mass, matched and
omitted mass, and action-wise precision/recall. Matched mass is defined as
`reach * min(source_probability, predicted_probability)` per row and action.
A zero source or prediction denominator is marked undefined instead of being
reported as a zero rate. Overlaps are resolved by the normal application
ordering before a row counts as covered; uncovered rows count as abstentions.
Weights keep the source provider's meaning for this one frozen decision
context; these summaries do not infer root reach across other nodes.

The weighted total-variation distance is reported only over covered reach,
with abstained reach reported separately. Zero-reach rows are still validated
and counted but contribute no weighted evidence. An incomplete read or
unsupported context cannot produce a complete evaluation. Frequency-only
input never implies economic evidence, policy value, best-response gaps, or
exploitability.

When a row supplies provenance-backed conditional action EVs, the evaluator
also reports local loss to the row's best action and signed value change versus
the frozen source distribution, both weighted by reach and only on rows where
a rule actually applies. Missing EVs and abstentions contribute no economic
evidence; zero-reach rows do not make those metrics defined. These row-local
quantities are not global policy value or exploitability certificates.

## Explicit fallback when materializing a policy

`pe_strategy_rules_summarize_fallback_v1` derives a second view from a complete
row evaluation. With `PE_STRATEGY_RULE_FALLBACK_ABSTAIN`, unmatched rows remain
unresolved and the profile is incomplete. With
`PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY`, unmatched rows use the frozen source
distribution; this is reported separately from heuristic coverage, and the
fallback contributes zero total variation by construction. The JSON reference
report includes this second view under `source_policy_fallback_profile` while
preserving the rule-only coverage and EV metrics above.

This fallback is defined only for the already enumerated rows of that frozen
decision context. It does not materialize policies for newly reachable
histories, map the result into a different game tree, or establish whole-game
quality. Those require a complete profile adapter and the independent
original-game evaluator.

`pe_strategy_rules_resolve_policy_v1` provides the row-level primitive for
such an adapter: given one hand's features and the exact context, it returns
the matching rule distribution or applies the explicitly selected source
policy fallback. With abstention selected, an unmatched row returns
`PE_STRATEGY_RULE_ERR_UNRESOLVED`. It validates normalized source and rule
distributions and leaves all caller outputs untouched on failure.

The `pe_strategy_rules_vector_adapter_v1_t` bridge wraps one rule result and a
`pe_vector_game_t`, forwards its chance, payoff, blocker and prior ports, and
replaces only its strategy callback. Version 2 accepts multiple complete rule
results, one for each exact decision context in a full profile. The caller
provides them sorted by context hash; initialization checks strict ordering and
rejects duplicate or malformed results. Context lookup uses binary search, so
the number of rule contexts does not add a linear scan to each combo query.
The game adapter supplies exact context/features and, when requested, the
frozen source policy for every reachable combo. Each row is routed only to a
rule result with an exact context match. With source-policy fallback selected,
contexts not covered by a rule set (including newly reachable histories or
contexts with a different legal action count) use the supplied source policy
after validating its full action distribution; with abstention selected, they
abort evaluation. An action-count mismatch inside a context that was matched
is always an error.
Invalid rules, source policies or rows abort the strategy callback, so the
independent exploitability API refuses to publish a certificate for an
incomplete profile. The v1 adapter remains available for existing callers.

## Pairwise matched tradeoff (#458)

`pe_strategy_rules_compare_v1` compares two complete row evaluations only when
they refer to the exact same frozen context, source provenance, action order,
and row/reach denominator. It reports covered-reach fractions, qualifying-rule
counts, whether coverage and rule count are within caller-declared tolerances,
and mean conditional-EV rule loss when both evaluations have the same positive
EV reach denominator. The signed loss delta tells whether the simpler or more
complex set loses less EV; an EV tolerance marks near-equivalent pairs.

This is a pairwise building block for a predeclared coverage/complexity sweep.
It rejects incomplete evaluations and incompatible contexts, and it does not
claim comparability when EV evidence or a common denominator is unavailable.
It neither chooses sweep points nor computes whole-game exploitability. The
reference CLI also emits a bounded deterministic sweep over the per-combo
dominance threshold. It reruns extraction and the independent source-row
evaluator for each listed threshold, using the same source, feature set,
support constraints, candidate budget and rule limit. A separately configured
baseline is evaluated once; each point is compared against it after ordering
the pair by qualifying rule count. Results retain the input threshold order:

```sh
pe-strategy-rules --context-csv context.csv --rows-csv rows.csv \
  --mode dominant --sweep-baseline-dominance-fraction 0.70 \
  --sweep-dominance-fractions 0.50,0.70,0.85,0.95 \
  --sweep-coverage-tolerance 0.02 --sweep-ev-loss-tolerance 0.01 \
  --sweep-weight-ev-loss 1 --sweep-weight-uncovered 1 \
  --sweep-weight-frequency-tv 1 --sweep-weight-complexity 0.01 \
  --sweep-min-coverage 0.90 --sweep-max-total-variation 0.25 \
  --sweep-max-ev-loss 0.02 --sweep-max-rules 12 \
  --sweep-max-rule-complexity 48 \
  --heldout-rows-csv heldout.csv --heldout-split-id board-fold-1
```

When a held-out file and split ID are supplied, extraction uses only
`--rows-csv`, while the independent evaluator scores each rule set on the
held-out rows. Both streams must share the exact frozen decision context and
legal action order; their row counts may differ. The report hashes both input
files and records the evaluation split ID. Without a hold-out, the report
explicitly marks its results `in_sample`.

The machine-readable `pe-strategy-rule-sweep/v2` artifact includes the frozen
decision-context hash, training and evaluation data hashes, split identity,
threshold, rule and predicate complexity, covered-reach fraction,
reach-weighted distribution distance, local conditional-EV rule loss, signed
source-policy value delta, feasibility and objective score for each complete
point. Pairwise comparison fields still report matched coverage and complexity.

The objective minimizes the configured weighted sum of local conditional-EV
loss, uncovered reach, reach-weighted frequency total variation, and rule
complexity (qualifying rule count plus predicate dimensions). A point must also
satisfy the serialized coverage, total-variation, EV-loss, rule-count, and
predicate-dimension limits. The selected point is the lowest-scoring feasible
point, with ties resolved by the lower dominance threshold. Economic scoring or
an EV-loss constraint requires conditional-action EVs for every evaluation
row and refuses abstentions; without it, the objective is explicitly
frequency-only. An undefined total-variation value makes a point infeasible.
The report includes a constrained feasible Pareto set alongside the existing
domain Pareto front over baseline and sweep points. The frontiers cover only
these evaluated rows; neither is a certificate of global optimality or a
full-game EV/BR/NashConv result. Sweep mode requires `--mode dominant` and caps
each of the two simultaneously retained candidate buffers at 20,000 entries.

CI also compares a source mix and its resolved deterministic simplification in
a manually enumerated one-decision zero-sum game, then checks the exact BR
gaps through the independent vector BR evaluator. The fixture detects the
larger deviation gain caused by simplification; it demonstrates the oracle
path only and does not certify a complete poker profile.

## Reference reader and report

The `pe-strategy-rules` executable is an adapter around the domain API. It
reads one complete decision context in the `pe-strategy-context/v1` CSV
sidecar format emitted by `pe-solution-report`, plus a bounded streaming
source file:

```csv
schema,pe-strategy-rule-rows/v1
hand_mask,reach_weight,action_probabilities,conditional_action_ev
0x0000008004002001,1.0,0.8|0.2,
```

The probability and optional EV vectors use the legal action order identified
by the context's legal-actions hash. Each vector has one value per legal
action. EV vectors are accepted only with
`--conditional-ev-provenance sha256:...`; missing rows stay unavailable.
The reader has a five-million-row cap, reads batches of 256, and bounds
candidate memory with `--max-candidates`. Candidate-budget exhaustion writes
an incomplete JSON report and exits with status 3; that report must not be used
as evidence that no further rule exists.

The JSON report includes source action mass, each action's no-rule reasons,
raw candidates, support and dominance metrics, exact context identity, rule
limits and completion status. For a complete extraction it also applies the
resolved rules back to the same rows and reports covered/abstained rows,
overlaps, conflicts, covered/omitted action mass and reach-weighted
distribution distance. Reusing the rules against another decision context is
still rejected by the C API unless a separate validated mapping is supplied.

The reference fixture is a small synthetic PLO4 preflop input suitable for
CI. The initial limits are 4–6 private cards, at most 16 legal actions, 256
rows per batch and at most 100,000 retained candidates. PLO5/6 and other
streets need separate feature validity and time/memory measurements before
being treated as supported scaling targets. Rule extraction and application
remain descriptive; extracted candidates are not certified strategies.
