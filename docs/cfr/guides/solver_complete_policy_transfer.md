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

The CTest entry `pe_strategy_generalization_solver_complete_policy_transfer`
injects `PE_PLO4_LANE_A` and `PE_PLO4_CERTIFY`. The Python unit tests cover
plan validation, mapping hash checks, category action selection and
unsupported summaries without tools; integration assertions run the two
declared experiments when both tool paths are configured.

## Recorded result

The recorded report is
`research/strategy_generalization/results/solver-complete-policy-transfer-plo4-v1.json`.
It contains two experiments targeting the independent v3 profiles:

| Experiment | Source profile | Target profile | Status | Target source NashConv | Transferred NashConv | Paired delta | Changed combos |
|------------|----------------|----------------|--------|------------------------|----------------------|--------------|----------------|
| `v1-profile0-to-v3-profile0` | `plo4-solver-multi-size-0` | `plo4-solver-two-raise-0` (`Ah9d7s5c2h`) | supported, certified | `1.790377442865366` | `33.30909090909091` | `+31.518713466225545` | `80/80` |
| `v2-profile1-to-v3-profile1` | `plo4-solver-mixed-sizes-1` | `plo4-solver-two-raise-1` (`KdKsTd8h3d`) | unsupported | `11.978816418136029` | none | none | `0/80` |

The supported transferred policy is certified and converged on the exact
target tree with exploitability `16.654545454545456` chips, BR gaps
`9.309090909090909` and `24.0` chips, and paired BR-gap deltas
`9.118733734284763` and `22.39997973194078`. It is worse than the target solver
profile by `31.518713466225545` NashConv chips and changes all 80 combo
columns across the 20 target decision nodes.

The v3 profile-1 experiment is unsupported because target made categories `5`
and `7` have no source rule. It leaves 30 of 80 target rows uncovered and
produces no transferred policy or certificate; the target solver profile is
still certified separately on its own tree. No fallback action is added.

Across the two experiments, the summary reports 1 supported and 1 unsupported,
1 certified transferred policy, 2 source fixtures, 1 target fixture, and
`all_supported_rows_covered` true while `all_experiment_rows_covered` is false.

## Limits

The result is exact only for the declared source/target trees, boards and
weighted ranges. The transferred policy uses made-category argmax rules from
selected source nodes and explicit mappings; semantic equivalence of action
labels and node types is a declared assumption, not a proof. Uncovered made
categories remain unsupported. Exact certification proves exploitability on
the declared target tree, not strategic quality or transfer to other boards,
range families, tree families or opponent models.
