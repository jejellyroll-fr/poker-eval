# Bounded integer strategy scorecards

`pe_strategy_scorecard_learn_v1()` is an offline analysis function in the
solver domain. It learns one additive integer scorecard for a single frozen
four-card Omaha decision context with exactly two legal actions. It consumes the same
bounded `pe_strategy_rule_source_v1_t` row stream as strategy-rule analysis
and reuses the Omaha hand-feature keys. It does not change CFR abstractions or
modify a solved strategy.

Each predicate is one typed `pe_hf_key` dimension and an exact feature value.
Matching predicates contribute signed integer points. The resulting integer
score is compared with a searched threshold. Scores above or below the
threshold select the declared action; an exact tie selects the configured
action or abstains. V1 has one priority level and no exception clauses.

## Reproducible report

The existing `pe-strategy-rules` adapter accepts the same context sidecar and
`pe-strategy-rule-rows/v1` CSV used by rule extraction. For example, a PLO4
flop report using a one-predicate pair-count search is:

```sh
pe-strategy-rules \
  --context-csv context.csv \
  --rows-csv rows.csv \
  --conditional-ev-provenance sha256:0000000000000000000000000000000000000000000000000000000000000000 \
  --feature-dimensions 0x400 \
  --scorecard \
  --scorecard-predicates 0x0400000400000000 \
  --scorecard-max-predicates 1 \
  --scorecard-max-abs-points 2 \
  --scorecard-max-total-point-magnitude 2 \
  --scorecard-threshold-min -4 \
  --scorecard-threshold-max 4 \
  --scorecard-min-ev-support-combos 100 \
  --scorecard-min-ev-support-weight 1 \
  --scorecard-min-ev-coverage 0.95 \
  --scorecard-max-states 1000 \
  --scorecard-tie-action abstain \
  --json scorecard.json
```

The example key is a single-dimension feature key; callers should obtain keys
from `pe_hf_key()` for their declared feature and context. Action IDs use the
two positions in the source row's canonical legal-action order. The context's
legal-action hash is carried into the JSON artifact.

The search exhaustively visits the declared predicate-point and threshold
space. `max_search_states` counts complete scorecards evaluated. When the
budget is exhausted, the API returns `PE_STRATEGY_RULE_ERR_BUDGET` and the
artifact marks the best-so-far result incomplete and unvalidated. It must not
be treated as an optimum. `max_predicates`, `max_abs_points`,
`max_total_point_magnitude`, minimum EV support, and minimum EV reach coverage
are explicit constraints.

## Held-out validation

To evaluate a learned model on a separate row group, provide its own context
sidecar and row file together with a split label:

```sh
pe-strategy-rules \
  --context-csv train-context.csv \
  --rows-csv train-rows.csv \
  --heldout-context-csv heldout-context.csv \
  --heldout-rows-csv heldout-rows.csv \
  --heldout-split-id disjoint-combo-split-v1 \
  --conditional-ev-provenance sha256:0000000000000000000000000000000000000000000000000000000000000000 \
  --feature-dimensions 0x400 \
  --scorecard --scorecard-predicates 0x0400000400000000 \
  --scorecard-max-predicates 1 --scorecard-max-abs-points 2 \
  --scorecard-max-total-point-magnitude 2 \
  --scorecard-threshold-min -4 --scorecard-threshold-max 4 \
  --scorecard-min-ev-support-combos 100 \
  --scorecard-min-ev-support-weight 1 \
  --scorecard-min-ev-coverage 0.95 --scorecard-max-states 1000 \
  --scorecard-tie-action abstain --json scorecard.json
```

The held-out context must exactly match training context, and the row files
must have different content hashes. `heldout-split-id` is caller-declared; the
tool records the split label and both file hashes but does not infer a disjoint
split from those labels. The held-out EV provenance must match the training
provenance.
The report separates policy coverage and frequency total variation from
conditional-EV coverage and regret. It reports economic loss and signed delta
only over resolved, positive-reach rows with EV; rows without EV still
contribute to frequency fidelity and never receive an invented value.

The solver adapter
`pe_plo4_cert_strategy_scorecard_adapter_init_v1()` accepts one complete
scorecard per information set in the existing bounded PLO4 turn/river game.
It resolves each concrete four-card combo with the standard Omaha feature
extractor and sends the resulting policy to the existing independent exact
best-response certifier. Any incompatible context, unsupported feature, or
reachable abstention fails closed. This certifies only that declared game and
profile, not the held-out group or other boards.

## Metric limits

The local loss is the reach-weighted regret against the best of the two
conditional action EVs, divided by the reach carrying conditional EV. The
signed delta is scorecard EV minus frozen-source EV on that same support. Rows
without EV are counted and excluded; action frequencies are never used to
fill missing EV. The artifact identifies missing uncertainty as
`not_provided_by_source`.

The JSON artifact is consumer-neutral and records its schema, feature revision,
context and frozen-policy hashes, EV provenance, action indices, search
constraints, point rules, training metrics, and optional held-out metrics. Its
CLI `game_certificate` remains `not_evaluated` because it does not accept a
complete PLO4 game specification. The separate solver adapter and bounded
fixture exercise the independent PLO4 best-response path. Neither a held-out
score nor a bounded certificate implies global exploitability, NashConv for an
unmodeled game, or transferability to other contexts.
