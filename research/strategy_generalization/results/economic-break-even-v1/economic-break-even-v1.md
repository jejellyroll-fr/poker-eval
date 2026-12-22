# Two-model fixed-policy break-even analysis

Source: `research/strategy_generalization/results/opponent-robustness-v1.json` (SHA-256 `c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8`).

Fixture: `plo4-solver-two-raise-1`, board `3dTdKd8hKs`, hero seat `1`.
Tree: `sha256:b6493f512bb6bee0774ad4304619287f7ca90d21f77e836f64bdb7abf47f5c79`; compatible private-hand pairs: `13`; joint weighted mass: `16.75`.

Model type is sampled once before the hand and remains fixed. This is not a population frequency estimate.

## Candidate endpoint values

| Candidate | target_solver_seat0 (chips) | check_call_passive_seat0 (chips) | Worst endpoint (chips) | Maximum regret (chips) |
|---|---:|---:|---:|---:|
| certified_transfer | 15.911052121542 | 23.283582089552 | 15.911052121542 | 2.114685186667 |
| target_category_argmax | 18.025737308209 | 21.731343283582 | 18.025737308209 | 1.552238805970 |
| target_solver | 9.313839388978 | 22.111311906274 | 9.313839388978 | 8.711897919232 |

## Pairwise results

| Candidate A | Candidate B | Status | Model B weight at crossing | Δ at model A | Δ at model B |
|---|---|---|---:|---:|---:|
| certified_transfer | target_category_argmax | UNIQUE_CROSSING | 57.669185151185% | -2.114685186667 | 1.552238805970 |
| certified_transfer | target_solver | ALWAYS_A_BETTER | — | 6.597212732564 | 1.172270183278 |
| target_category_argmax | target_solver | UNIQUE_CROSSING | 95.820785303659% | 8.711897919232 | -0.379968622692 |

## Optimal candidate regions

- p ∈ [0, 0.576691851512]: target_category_argmax
- p ∈ [0.576691851512, 1]: certified_transfer

See `economic-break-even-v1.svg` for the EV plot.

Reproduce the checked-in fixture from the repository root:

```sh
rtk python3 research/strategy_generalization/economic_break_even.py \
  --input-json research/strategy_generalization/results/opponent-robustness-v1.json \
  --model-a target_solver_seat0 \
  --model-b check_call_passive_seat0 \
  --output-dir research/strategy_generalization/results/economic-break-even-v1
```
