# Solver-resolved PLO4 profiles on a multi-size raise tree (#555)

`research/strategy_generalization/solver_profiles.py` is an offline research
adapter for issue #555. It drives the existing `pe-plo4-lane-a` solver and
`pe-plo4-certify` exact best-response tool on two declared PLO4 river profiles
from the multi-size raise tree family `plo4-river-multi-size-raise-v1`,
distinct from the legacy `plo4-river-fold-call-v1` family. It adds no solver
engine, runtime dependency or live assistance.

## Profile contract

The versioned fixture is
`research/strategy_generalization/fixtures/solver-plo4-profiles-v1.json`. Each
profile declares board, pot, stack, invested amount, big blind, bet fractions,
raise fractions, minimum raise, two weighted ranges, solver algorithm, seed,
iteration count, exploitability interval and certification iteration limit.
The fixture requires at least two profiles with unique profile IDs, distinct
boards and distinct range pairs.

Each declared tree has pot-limit actions with at least two distinct bet sizes
and at least one raise size. The manifest validator checks node counts, action
kinds, range hashes, range combos and declared pot/stack/raise parameters. It
rejects trees without multiple bet actions or raise actions.

For every profile the adapter:

1. runs `pe-plo4-lane-a --tree-manifest ... --frozen-strategy ...` to solve the
   declared game and emit the tree manifest plus frozen average profile;
2. validates the manifest, lane-a report, profile rows and normalization, and
   independently recomputes the canonical `pe-plo4-frozen-strategy/v1` hash
   from the profile content;
3. certifies the solver profile with `pe-plo4-certify` on the identical tree,
   board and ranges and requires `certified` plus `converged`;
4. derives a deterministic per-combo argmax profile (highest probability,
   ties to the lowest action index), rewrites its canonical hash, and
   certifies it on the same tree and ranges;
5. reports exact NashConv, exploitability and per-player best-response gaps
   for both policies, the paired simplified-minus-source delta, and
   descriptive min/max/mean across the declared profiles.

## Reproduction

```sh
python3 research/strategy_generalization/solver_profiles.py \
  research/strategy_generalization/fixtures/solver-plo4-profiles-v1.json \
  --lane-a build/macos/tools/pe-plo4-lane-a \
  --certify build/macos/tools/pe-plo4-certify \
  --output research/strategy_generalization/results/solver-profiles-plo4-v1.json
python3 tests/test_strategy_solver_profiles.py
```

The CTest entry `pe_strategy_generalization_solver_plo4_profiles` injects the
built tool paths through `PE_PLO4_LANE_A` and `PE_PLO4_CERTIFY`. The Python
test also covers fixture rejection, canonical hashing, argmax tie handling and
summary validation without tools; integration assertions run only when both
tool paths are configured.

## Recorded fixture result

The checked-in report is
`research/strategy_generalization/results/solver-profiles-plo4-v1.json`. Both
trees have 33 nodes, 12 decision nodes, 21 terminal nodes and a maximum of 3
actions, with bet sizes `0.5` and `1` and raise size `1`. Both source profiles
and both simplified profiles are certified and converged.

| Profile | Board | Source NashConv (chips) | Argmax NashConv (chips) | Paired delta (chips) |
|---------|-------|-------------------------|-------------------------|----------------------|
| `plo4-solver-multi-size-0` | `Ks9d4c2hTs` | `5.935536083849741` | `7.0588235294117645` | `+1.1232874455620232` |
| `plo4-solver-multi-size-1` | `AhQd8s6c4h` | `3.6579170150384224` | `11.538461538461538` | `+7.880544523423116` |

Descriptive summary: source NashConv minimum `3.6579170150384224`, maximum
`5.935536083849741`, mean `4.796726549444082`; argmax NashConv minimum
`7.0588235294117645`, maximum `11.538461538461538`, mean `9.29864253393665`;
paired delta minimum `1.1232874455620232`, maximum `7.880544523423116`, mean
`4.50191598449257`. The argmax policy is worse in 2 profiles, better in 0 and
tied in 0. The maximum absolute solve-versus-certificate NashConv difference
is `8.88e-16` chips.

## Limits

The result is exact only for the two declared finite trees, boards and
weighted ranges. The profiles use one declared multi-size raise tree family;
they do not establish population validity, global exploitability, confidence
intervals, broad tree-family coverage or transfer to other games. The argmax
conversion is not a compact scorecard rule. The separate adapter
`research/strategy_generalization/solver_profile_rows.py` exports the solver
profiles as strategy-analysis CSV rows and runs the rule/scorecard fitting
pipeline; see `solver_profile_rows.md`. The adapter
`research/strategy_generalization/solver_policy_certification.py` certifies
complete fitted policies on the same trees; see `solver_policy_certification.md`.
Real LLM candidate-generation evidence remains outstanding for #555.
