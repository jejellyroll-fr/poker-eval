# Solver-profile rows for rule/scorecard fitting (#555)

`research/strategy_generalization/solver_profile_rows.py` is an offline
research adapter for issue #555. It drives the existing `pe-plo4-lane-a`,
`pe-plo4-certify` and `pe-strategy-rules` tools, exports the solver-resolved
PLO4 river profiles from three declared tree families and nine boards in four
fixtures as versioned strategy-analysis CSV files, and runs the C rule/scorecard fitting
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
for family in v1 v2 v3 v4; do
  fixture=research/strategy_generalization/fixtures/solver-plo4-profiles-v1.json
  if [ "$family" = v2 ]; then
    fixture=research/strategy_generalization/fixtures/solver-plo4-profile-rows-v2.json
  fi
  if [ "$family" = v3 ]; then
    fixture=research/strategy_generalization/fixtures/solver-plo4-profile-rows-v3.json
  fi
  if [ "$family" = v4 ]; then
    fixture=research/strategy_generalization/fixtures/solver-plo4-profile-rows-v4.json
  fi
  python3 research/strategy_generalization/solver_profile_rows.py \
    "$fixture" \
    --lane-a build/macos/tools/pe-plo4-lane-a \
    --certify build/macos/tools/pe-plo4-certify \
    --strategy-rules build/macos/tools/pe-strategy-rules \
    --output "research/strategy_generalization/results/solver-profile-rows-plo4-$family.json"
done
python3 tests/test_strategy_solver_profile_rows.py
```

The CTest entry `pe_strategy_generalization_solver_plo4_profile_rows` injects
the tool paths through `PE_PLO4_LANE_A`, `PE_PLO4_CERTIFY` and
`PE_STRATEGY_RULES`. The Python test also covers range parsing, the Omaha
evaluator, exact row EV computation on a tiny tree, CSV layout, summary
validation, third- and fourth-fixture declarations and malformed input
rejection without tools; integration assertions run all four fixtures only
when all three tool paths are configured.

## Recorded result

The first checked-in report is
`research/strategy_generalization/results/solver-profile-rows-plo4-v1.json`
for tree family `plo4-river-multi-size-raise-v1` (bet sizes `0.5` and `1`,
raise size `1`). Each profile has 12 decision nodes (8 with three actions and
4 with two actions), 4 rows per node and 48 exported rows in total. All 24
exported decision contexts have distinct context hashes.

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

## Second tree family and boards

The versioned fixture
`research/strategy_generalization/fixtures/solver-plo4-profile-rows-v2.json`
declares tree family `plo4-river-mixed-sizes-v1` with bet sizes `0.25` and
`0.75` and raise size `0.5`, distinct from the first family and from the legacy
fold/call family. Its three profiles use boards `Qd7h5c3sJd`, `Tc6s6h4d2c`
and `Jh8d4s3cKd`, pots `36`, `48` and `40`, stacks `120`, `160` and `140`,
and weighted four-combo ranges.
Both trees have 45 nodes, 16 decision nodes (12 with three actions and 4 with
two actions), 29 terminal nodes and at most 3 legal actions. The recorded
report is
`research/strategy_generalization/results/solver-profile-rows-plo4-v2.json`.

| Profile | Board | Certified policy value chips (P0, P1) | Max recompute difference | Scorecard models | Rule fits / qualifying rules |
|---------|-------|----------------------------------------|--------------------------|------------------|------------------------------|
| `plo4-solver-mixed-sizes-0` | `Qd7h5c3sJd` | `29.02524490339683`, `6.974755096603169` | `2.6645352591003757e-15` | `4/4` complete | `12/12` complete, `30` |
| `plo4-solver-mixed-sizes-1` | `Tc6s6h4d2c` | `5.794766181321208`, `42.20523381867879` | `7.105427357601002e-15` | `4/4` complete | `12/12` complete, `30` |
| `plo4-solver-mixed-sizes-2` | `Jh8d4s3cKd` | `17.6104489506256`, `22.3895510493744` | `3.552713678800501e-15` | `4/4` complete | `12/12` complete, `24` |

Across the three new profiles, 192 rows and 48 decision contexts are exported
with 48 distinct context hashes. All 12 scorecard searches are complete with
validated models and `ev_coverage` `1.0` over 4 rows with EV each. All 36
mixed rule extractions are complete, cover all 4 rows each, and produce 84
qualifying rules in total. The maximum absolute policy-value recomputation
difference from `pe-plo4-certify` is `7.105427357601002e-15` chips. Scorecard
mean local EV loss per two-action node is `0`, `1.5281997067330675`,
`0.5299794438033688`, `1.172356501208884` for `plo4-solver-mixed-sizes-0`,
`0`, `0`, `0`, `0` for `plo4-solver-mixed-sizes-1`, and `0`, `0`, `0`, `0`
for `plo4-solver-mixed-sizes-2`; the fits remain descriptive.

## Third tree family and held-out target profiles

The versioned fixture
`research/strategy_generalization/fixtures/solver-plo4-profile-rows-v3.json`
declares tree family `plo4-river-two-raise-sizes-v1` with bet sizes `0.5` and
`1.0` and raise sizes `0.5` and `1.0`, distinct from the v1/v2 families and the
legacy fold/call family. Its two independent target profiles use boards
`Ah9d7s5c2h` and `KdKsTd8h3d`, pots `44` and `52`, stacks `150` and `170`, and
new weighted four-combo range pairs disjoint from all v1/v2 profiles. Both
trees have 57 nodes, 20 decision nodes (8 with two, 8 with three and 4 with
four actions), 37 terminal nodes and at most 4 legal actions. The recorded
report is
`research/strategy_generalization/results/solver-profile-rows-plo4-v3.json`.

| Profile | Board | Certified policy value chips (P0, P1) | Max recompute difference | Scorecard models | Rule fits / qualifying rules |
|---------|-------|----------------------------------------|--------------------------|------------------|------------------------------|
| `plo4-solver-two-raise-0` | `Ah9d7s5c2h` | `44.80068972427431`, `-0.8006897242742986` | `1.4210854715202004e-14` | `8/8` complete | `12/12` complete, `30` |
| `plo4-solver-two-raise-1` | `KdKsTd8h3d` | `42.686160611022295`, `9.313839388977707` | `3.552713678800501e-15` | `8/8` complete | `12/12` complete, `30` |

Across the two target profiles, 160 rows and 40 decision contexts are exported
with 40 distinct context hashes. All 16 scorecard searches are complete with
validated models and `ev_coverage` `1.0` over 4 rows with EV each. All 24
mixed rule extractions are complete, cover all 4 rows each, and produce 60
qualifying rules in total. The maximum absolute policy-value recomputation
difference from `pe-plo4-certify` is `1.4210854715202004e-14` chips. Scorecard
mean local EV loss per two-action node is `1.5503958200902697`,
`3.1410992819065715`, `2.569578217301742`, `5.979227827607461`,
`9.116500500705165`, `0.3794116729537735`, `2.0598931953889137` and
`0.691788445321467` for `plo4-solver-two-raise-0`, and `0` for all eight
nodes of `plo4-solver-two-raise-1`; the fits remain descriptive. These profiles
serve as independent targets in four cross-fixture transfer pairs in the
v1/v2/v3 transfer plan.

## Fourth fixture: bounded source covering categories 5 and 7

The versioned fixture
`research/strategy_generalization/fixtures/solver-plo4-profile-rows-v4.json`
reuses tree family `plo4-river-two-raise-sizes-v1` with bet sizes `0.5` and
`1.0` and raise sizes `0.5` and `1.0`. Its two source profiles use boards
`9h7h4h9s2c` and `8h6h3h8s4c`, pots `56` and `60`, stacks `180` and `190`, and
weighted four-combo range pairs whose made categories include `2`, `5` and `7`
in both acting seats. Both trees have 57 nodes, 20 decision nodes (8 with two,
8 with three and 4 with four actions), 37 terminal nodes and at most 4 legal
actions. The recorded report is
`research/strategy_generalization/results/solver-profile-rows-plo4-v4.json`.

| Profile | Board | Certified policy value chips (P0, P1) | Max recompute difference | Scorecard models | Rule fits / qualifying rules |
|---------|-------|----------------------------------------|--------------------------|------------------|------------------------------|
| `plo4-solver-flush-quads-0` | `9h7h4h9s2c` | `28.600824856962394`, `27.3991751430376` | `7.105427357601002e-15` | `8/8` complete | `12/12` complete, `42` |
| `plo4-solver-flush-quads-1` | `8h6h3h8s4c` | `25.540974127783418`, `34.459025872216586` | `3.552713678800501e-15` | `8/8` complete | `12/12` complete, `42` |

Across the two profiles, 160 rows and 40 decision contexts are exported with
40 distinct context hashes. All 16 scorecard searches are complete, all 24
mixed rule extractions are complete with 84 qualifying rules, and the maximum
policy-value recomputation difference is `7.105427357601002e-15` chips. The
certified source NashConv values are `6.318258853713996` and `4.939045172792341`
chips. These profiles supply the complete-policy transfer experiments that
cover target made categories `5` and `7`.

## Limits

The export is exact only for the nine declared finite trees, boards and
weighted ranges in the four fixtures. The fits use only the `made` hand-feature
dimension and are trained and evaluated on the same four rows per node. The
separate adapter `solver_policy_certification.py` builds complete fitted
policies from these artifacts and certifies them exactly with
`pe-plo4-certify`; see `solver_policy_certification.md`. The fits and their
certification do not establish population validity, held-out scorecard
transfer, confidence intervals or broad tree-family coverage. Real LLM
candidate-generation evidence remains open for #555.
