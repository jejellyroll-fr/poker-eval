# Solver-profile rows for rule/scorecard fitting (#555)

`research/strategy_generalization/solver_profile_rows.py` is an offline
research adapter for issue #555. It drives the existing `pe-plo4-lane-a`,
`pe-plo4-certify` and `pe-strategy-rules` tools, exports the two
solver-resolved PLO4 river profiles from the multi-size raise tree family as
versioned strategy-analysis CSV files, and runs the C rule/scorecard fitting
pipeline on those rows. It adds no solver engine, runtime dependency or live
assistance.

## Export contract

For every declared profile the adapter:

1. solves the declared tree with `pe-plo4-lane-a` and validates the manifest,
   lane-a report, profile rows, normalization and canonical strategy hash;
2. certifies the solver profile with `pe-plo4-certify` and requires
   `certified` plus `converged`;
3. recomputes both players' exact policy values from the profile tree and
   rejects any difference above `1e-8 * (1 + |value|)` from the certificate;
4. computes, for every decision node, exact joint reach weights and exact
   conditional action EVs with an independent Python PLO4 showdown evaluator
   and forward-reach pass:
   - compatible joint range mass `Z` is the sum of `prior0 * prior1` over
     disjoint hand masks;
   - reach weight is `prior_p * reach_p * compatible_opponent_mass / Z`;
   - conditional action EV is the opponent-reach-weighted child value over the
     compatible opponent combos, or an empty vector when no opponent combo is
     compatible;
5. writes one `pe-strategy-context/v1` CSV sidecar and one
   `pe-strategy-rule-rows/v1` CSV row file per decision node:
   - context rows carry all 23 columns in the exact sidecar order, with
     `variant_id` `4`, `street_id` `3`, `deck_card_count` `52`, `seat_count`
     `2`, and `sha256:` hashes of canonical JSON serializations of the context,
     game, tree, frozen policy, history, seat state, commitments, rules,
     payoff, rake, antes, legal actions, range and chance provenance;
   - row files contain `hand_mask`, `reach_weight`,
     `action_probabilities` and `conditional_action_ev` using `|` separators;
   - the conditional EV provenance is the SHA-256 of the exported rows CSV
     bytes, also recorded as `training_rows_sha256` in fit artifacts;
6. runs `pe-strategy-rules` on every exported node:
   - two-action nodes use `--scorecard` with the `made` hand-feature
     dimension (`PE_HF_DIM_MADE`) and the distinct `made` keys of the acting
     player's combos as predicate candidates;
   - nodes with three or more actions use mixed distribution rule extraction
     (`--mode mixed`) over the same feature dimension.

## Reproduction

```sh
python3 research/strategy_generalization/solver_profile_rows.py \
  research/strategy_generalization/fixtures/solver-plo4-profiles-v1.json \
  --lane-a build/macos/tools/pe-plo4-lane-a \
  --certify build/macos/tools/pe-plo4-certify \
  --strategy-rules build/macos/tools/pe-strategy-rules \
  --output research/strategy_generalization/results/solver-profile-rows-plo4-v1.json
python3 tests/test_strategy_solver_profile_rows.py
```

The CTest entry `pe_strategy_generalization_solver_plo4_profile_rows` injects
the tool paths through `PE_PLO4_LANE_A`, `PE_PLO4_CERTIFY` and
`PE_STRATEGY_RULES`. The Python test also covers range parsing, the Omaha
evaluator, exact row EV computation on a tiny tree, CSV layout, summary
validation and malformed input rejection without tools; integration assertions
run only when all three tool paths are configured.

## Recorded result

The checked-in report is
`research/strategy_generalization/results/solver-profile-rows-plo4-v1.json`.
Each profile has 12 decision nodes (8 with three actions and 4 with two
actions), 4 rows per node and 48 exported rows in total. All 24 exported
decision contexts have distinct context hashes.

| Profile | Board | Certified policy value chips (P0, P1) | Max recompute difference | Scorecard models | Rule fits / qualifying rules |
|---------|-------|----------------------------------------|--------------------------|------------------|------------------------------|
| `plo4-solver-multi-size-0` | `Ks9d4c2hTs` | `3.277522931340207`, `16.722477068659792` | `8.881784197001252e-16` | `4/4` complete | `8/8` complete, `24` |
| `plo4-solver-multi-size-1` | `AhQd8s6c4h` | `10.977439717911867`, `19.022560282088133` | `0.0` | `4/4` complete | `8/8` complete, `20` |

Across the two profiles, 96 rows and 24 decision contexts are exported. All 8
scorecard searches are complete with validated models and `ev_coverage` `1.0`
over 4 rows with EV each. All 16 mixed rule extractions are complete, cover
all 4 rows each, and produce 44 qualifying rules in total. The maximum
absolute policy-value recomputation difference from `pe-plo4-certify` is
`8.881784197001252e-16` chips. Scorecard mean local EV loss per two-action
node is `0`, `0`, `0`, `8.1680166003061` for profile 0 and `0`,
`4.77802288363074`, `10.335807803803313`, `3.4419787873266743` for profile 1;
the fits are descriptive and are not certified as a replacement strategy.

## Limits

The export is exact only for the two declared finite trees, boards and
weighted ranges. The fits use only the `made` hand-feature dimension, are
trained and evaluated on the same four rows per node, and are not certified by
an independent best-response tool. They do not establish population validity,
global exploitability, held-out scorecard transfer, confidence intervals or
broad tree-family coverage. Real LLM candidate-generation evidence and
fitted-policy certification remain open for #555.
