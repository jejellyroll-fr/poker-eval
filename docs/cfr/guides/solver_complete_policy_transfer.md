# Complete transferred policy certification (#555)

`research/strategy_generalization/solver_complete_policy_transfer.py` is an
offline research adapter for issue #555. It builds complete frozen PLO4 river
policies on target trees from source-profile made-category rules and
hash-bound node-type action mappings, then certifies each supported policy
independently with `pe-plo4-certify`. It adds no solver engine, runtime
dependency or population claim.

## Contract

For each declared experiment in the versioned plan
`research/strategy_generalization/fixtures/solver-complete-policy-transfer-v1.json`:

1. solve and certify the source and target solver profiles with
   `pe-plo4-lane-a` and `pe-plo4-certify`;
2. select a source decision node per target node type and acting seat from the
   declared mapping, and derive deterministic lowest-index argmax actions per
   made category from source-row reach-weighted conditional action EVs;
3. map every source action through the explicit hash-bound node-type
   `action_mapping` to a legal target action;
4. reject the experiment as unsupported when any target made category has no
   source rule, with no hidden source-policy or default-action fallback;
5. otherwise write one complete `pe-plo4-frozen-strategy/v1` target policy
   with `averaging` `declared`, validate its canonical `strategy_hash`, and
   certify it with `pe-plo4-certify` on the exact target tree and ranges;
6. report paired NashConv, exploitability and per-player best-response gaps
   versus the target solver profile, including changed combo columns.

## Reproduction

```sh
python3 research/strategy_generalization/solver_complete_policy_transfer.py \
  research/strategy_generalization/fixtures/solver-complete-policy-transfer-v1.json \
  --lane-a build/macos/tools/pe-plo4-lane-a \
  --certify build/macos/tools/pe-plo4-certify \
  --output research/strategy_generalization/results/solver-complete-policy-transfer-plo4-v1.json
python3 tests/test_strategy_solver_complete_policy_transfer.py
```

Reproduce the bounded v4 source rows separately with
`solver_profile_rows.py`; see `solver_profile_rows.md`. The CTest entry
`pe_strategy_generalization_solver_complete_policy_transfer` injects
`PE_PLO4_LANE_A` and `PE_PLO4_CERTIFY`. The Python unit tests cover plan
validation, mapping hash checks, category action selection, v4 fixture category
coverage and unsupported summaries without tools; integration assertions run
all four declared experiments when both tool paths are configured.

## Recorded result

The recorded report is
`research/strategy_generalization/results/solver-complete-policy-transfer-plo4-v1.json`.
It contains four experiments targeting the independent v3 profiles:

| Experiment | Source profile | Target profile | Status | Target source NashConv | Transferred NashConv | Paired delta | Changed combos |
|------------|----------------|----------------|--------|------------------------|----------------------|--------------|----------------|
| `v1-profile0-to-v3-profile0` | `plo4-solver-multi-size-0` | `plo4-solver-two-raise-0` (`Ah9d7s5c2h`) | supported, certified | `1.790377442865366` | `33.30909090909091` | `+31.518713466225545` | `80/80` |
| `v2-profile1-to-v3-profile1` | `plo4-solver-mixed-sizes-1` | `plo4-solver-two-raise-1` (`KdKsTd8h3d`) | unsupported | `11.978816418136029` | none | none | `0/80` |
| `v4-profile0-to-v3-profile1` | `plo4-solver-flush-quads-0` | `plo4-solver-two-raise-1` (`KdKsTd8h3d`) | supported, certified | `11.978816418136029` | `74.14925373134328` | `+62.17043731320725` | `80/80` |
| `v4-profile1-to-v3-profile1` | `plo4-solver-flush-quads-1` | `plo4-solver-two-raise-1` (`KdKsTd8h3d`) | supported, certified | `11.978816418136029` | `99.31343283582089` | `+87.33461641768486` | `80/80` |

The bounded v4 source fixture
`research/strategy_generalization/fixtures/solver-plo4-profile-rows-v4.json`
declares two profiles with boards `9h7h4h9s2c` and `8h6h3h8s4c`, pots `56` and
`60`, stacks `180` and `190`, and weighted ranges that cover made categories
`2`, `5` and `7` in both acting seats. Both source profiles use the same
declared tree family and action sizes as the v3 target, with identity
node-type mappings for all five target action signatures. Their certified
source NashConv values are `6.318258853713996` and `4.939045172792341` chips.
The v4 source rows report is
`research/strategy_generalization/results/solver-profile-rows-plo4-v4.json`.

The two v4 experiments close the category `5` and `7` coverage gap for
`plo4-solver-two-raise-1`. Both transferred policies are certified and
converged on the exact target tree and change all 80 combo columns across 20
nodes. For `v4-profile0-to-v3-profile1`, exploitability is
`37.07462686567164` chips, BR gaps are `7.7611940298507465` and
`66.38805970149254`, and paired deltas are `31.085218656603626` exploitability
and `4.4942755309464015`, `57.676161782260856` BR gaps. For
`v4-profile1-to-v3-profile1`, exploitability is `49.656716417910445`, BR gaps
are `32.92537313432836` and `66.38805970149254`, and paired deltas are
`43.66730820884243` exploitability and `29.658454635424015`,
`57.676161782260856` BR gaps. Both transferred policies are worse than the
target solver profile.

The existing v2 profile-1 experiment remains in the plan and report as an
unsupported negative result: target made categories `5` and `7` have no source
rule in `plo4-solver-mixed-sizes-1`, leaving 30 of 80 target rows uncovered,
with no hidden fallback and no transferred certificate. The target solver
profile is still certified separately at `11.978816418136029` NashConv chips.

Across the four experiments, the summary reports 3 supported, 1 unsupported,
3 certified transferred policies, 3 source fixtures and 1 target fixture.
Transferred NashConv ranges from `33.30909090909091` to `99.31343283582089`
(mean `68.92392582541835`), paired delta ranges from `31.518713466225545` to
`87.33461641768486` (mean `60.34125573237255`), and all three supported
transfers are worse, none better or tied. `changed_combo_columns` is `240` of
`240`; `all_supported_rows_covered` is true while
`all_experiment_rows_covered` is false because of the preserved unsupported
experiment.

## Limits

The result is exact only for the declared source/target trees, boards and
weighted ranges. The v4 source shares the target tree family and action sizes,
so it isolates made-category coverage rather than cross-tree mapping. The
transferred policies use made-category argmax rules from selected source nodes
and explicit mappings; semantic equivalence of action labels and node types is
a declared assumption, not a proof. Uncovered made categories remain
unsupported, and covered targets can still produce policies worse than their
source. Exact certification proves exploitability on the declared target tree,
not strategic quality or transfer to other boards, range families, tree
families or opponent models.
