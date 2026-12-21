# Exact certification of fitted solver-profile policies (#555)

`research/strategy_generalization/solver_policy_certification.py` is an
offline research adapter for issue #555. It builds complete frozen PLO4 river
policies from the scorecards and mixed-distribution rules fitted by
`solver_profile_rows.py`, then certifies each fitted policy with the existing
exact `pe-plo4-certify` tool on the same tree and ranges. It adds no solver
engine, runtime dependency or population claim.

## Contract

For every declared profile the adapter:

1. solves and certifies the source profile with `pe-plo4-lane-a` and
   `pe-plo4-certify`, checking the manifest, profile hash and certificate;
2. exports every decision node and runs `pe-strategy-rules` with the same
   made-feature settings as `solver_profile_rows.py`;
3. applies each fitted artifact to every acting-player combo:
   - two-action nodes apply the validated integer scorecard points and
     threshold with the report's low/high/tie action mapping;
   - nodes with three or more actions select the first matching qualifying
     rule with the most predicate dimensions and use its measured
     `mean_action_probability` vector;
   - any uncovered row is rejected, with no hidden source-policy fallback;
4. writes one complete `pe-plo4-frozen-strategy/v1` profile with
   `averaging` `declared`, validates every probability vector and recomputes
   the canonical `strategy_hash`;
5. certifies the fitted policy with `pe-plo4-certify` and reports paired
   NashConv, exploitability, per-player best-response gaps and their
   fitted-minus-source deltas.

## Reproduction

```sh
for family in v1 v2 v3; do
  fixture=research/strategy_generalization/fixtures/solver-plo4-profiles-v1.json
  if [ "$family" = v2 ]; then
    fixture=research/strategy_generalization/fixtures/solver-plo4-profile-rows-v2.json
  fi
  if [ "$family" = v3 ]; then
    fixture=research/strategy_generalization/fixtures/solver-plo4-profile-rows-v3.json
  fi
  python3 research/strategy_generalization/solver_policy_certification.py \
    "$fixture" \
    --lane-a build/macos/tools/pe-plo4-lane-a \
    --certify build/macos/tools/pe-plo4-certify \
    --strategy-rules build/macos/tools/pe-strategy-rules \
    --output "research/strategy_generalization/results/solver-policy-certification-plo4-$family.json"
done
python3 tests/test_strategy_solver_policy_certification.py
```

The CTest entry `pe_strategy_generalization_solver_policy_certification`
injects the tool paths through `PE_PLO4_LANE_A`, `PE_PLO4_CERTIFY` and
`PE_STRATEGY_RULES`. The Python test also covers scorecard thresholds and
actions, mixed-rule matching order, profile reconstruction, malformed input
rejection and summary validation without tools. Integration assertions run
all three fixtures only when all three tool paths are configured.

## Recorded results

The checked-in reports are
`research/strategy_generalization/results/solver-policy-certification-plo4-v1.json`,
`research/strategy_generalization/results/solver-policy-certification-plo4-v2.json`
and `research/strategy_generalization/results/solver-policy-certification-plo4-v3.json`.
All 7 fitted profiles are certified and converged on the exact same trees as
their source profiles. All fit nodes are complete and all rows are covered.

| Profile | Board | Source NashConv chips | Fitted NashConv chips | Paired delta | Changed combos |
|---------|-------|-----------------------|-----------------------|--------------|----------------|
| `plo4-solver-multi-size-0` | `Ks9d4c2hTs` | `5.935536083849741` | `5.957627057444592` | `+0.02209097359485046` | `24/48` |
| `plo4-solver-multi-size-1` | `AhQd8s6c4h` | `3.6579170150384224` | `30.99233211881237` | `+27.33441510377395` | `36/48` |
| `plo4-solver-mixed-sizes-0` | `Qd7h5c3sJd` | `2.4426515706058787` | `4.378710564120143` | `+1.9360589935142647` | `46/64` |
| `plo4-solver-mixed-sizes-1` | `Tc6s6h4d2c` | `5.00599120613921` | `7.731277356639429` | `+2.725286150500219` | `46/64` |
| `plo4-solver-mixed-sizes-2` | `Jh8d4s3cKd` | `2.9429182460906986` | `15.577765892772142` | `+12.634847646681443` | `58/64` |
| `plo4-solver-two-raise-0` | `Ah9d7s5c2h` | `1.790377442865366` | `1.8080883924281237` | `+0.01771094956275765` | `44/80` |
| `plo4-solver-two-raise-1` | `KdKsTd8h3d` | `11.978816418136029` | `22.159473296976564` | `+10.180656878840535` | `62/80` |

The fitted policy is worse than its source in all 7 profiles, better in 0 and
tied in 0. Paired NashConv increase ranges from `0.01771094956275765` to
`27.33441510377395` chips (mean over the seven profiles `7.835866670924003`;
within the v2 fixture mean `5.765397596898642`; within the v3 fixture mean
`5.099183914201647`). The exploitability change is half the NashConv change in
each profile, and the per-player BR-gap deltas sum to the NashConv delta. The v1
fitted profiles change 60 of 96 exported combo columns; the v2 fitted profiles
change 150 of 192; the v3 fitted profiles change 106 of 160.

## Limits

The result is exact only for the seven declared finite profiles, boards and
weighted ranges in the three fixtures. The fitted policies use only the `made`
hand-feature dimension and are built from same-row fits; certification proves
exploitability on the declared tree, not strategic quality or transfer to
other boards, ranges, tree families or opponent models. It does not establish
population validity, confidence intervals or broad tree-family coverage. A
separate adapter transfers source made-category rules to complete target v3
policies and certifies supported cases; see
`solver_complete_policy_transfer.md`. Real LLM candidate-generation evidence
remains open for #555.
