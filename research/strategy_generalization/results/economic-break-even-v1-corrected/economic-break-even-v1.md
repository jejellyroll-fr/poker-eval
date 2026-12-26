# Two-model fixed-policy break-even analysis

Source: `research/strategy_generalization/results/opponent-robustness-v1-historical-c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8.json` (SHA-256 `c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8`).

Fixture: `plo4-solver-two-raise-1`, board `3dTdKd8hKs`, hero seat `1`.
Tree: `sha256:b6493f512bb6bee0774ad4304619287f7ca90d21f77e836f64bdb7abf47f5c79`; compatible private-hand pairs: `13`; joint weighted mass: `16.75`.

Model type is sampled once before the hand and remains fixed. This is not a population frequency estimate.

## Candidate endpoint values

| Candidate | target_solver_seat0 (chips) | check_call_passive_seat0 (chips) | Worst endpoint (chips) | Maximum regret (chips) |
|---|---:|---:|---:|---:|
| certified_transfer | 15.911052121542 | 23.283582089552 | 15.911052121542 | 2.114685186667 |
| target_category_argmax | 18.025737308209 | 21.731343283582 | 18.025737308209 | 1.552238805970 |
| target_solver | 9.313839388978 | 22.111311906274 | 9.313839388978 | 8.711897919232 |

## Sampled EV curve

| Model B weight p | Candidate | EV (chips) |
|---:|---|---:|
| 0.000000000000% | certified_transfer | 15.911052121542 |
| 0.000000000000% | target_category_argmax | 18.025737308209 |
| 0.000000000000% | target_solver | 9.313839388978 |
| 25.000000000000% | certified_transfer | 17.754184613545 |
| 25.000000000000% | target_category_argmax | 18.952138802053 |
| 25.000000000000% | target_solver | 12.513207518302 |
| 50.000000000000% | certified_transfer | 19.597317105547 |
| 50.000000000000% | target_category_argmax | 19.878540295896 |
| 50.000000000000% | target_solver | 15.712575647626 |
| 57.669185151185% | certified_transfer | 20.162730079120 |
| 57.669185151185% | target_category_argmax | 20.162730079120 |
| 57.669185151185% | target_solver | 16.694037509649 |
| 75.000000000000% | certified_transfer | 21.440449597550 |
| 75.000000000000% | target_category_argmax | 20.804941789739 |
| 75.000000000000% | target_solver | 18.911943776950 |
| 95.820785303659% | certified_transfer | 22.975468233637 |
| 95.820785303659% | target_category_argmax | 21.576478054071 |
| 95.820785303659% | target_solver | 21.576478054071 |
| 100.000000000000% | certified_transfer | 23.283582089552 |
| 100.000000000000% | target_category_argmax | 21.731343283582 |
| 100.000000000000% | target_solver | 22.111311906274 |

## Sampled pairwise differences

| Model B weight p | Candidate A − Candidate B | Δ (chips) |
|---:|---|---:|
| 0.000000000000% | certified_transfer − target_category_argmax | -2.114685186667 |
| 0.000000000000% | certified_transfer − target_solver | 6.597212732564 |
| 0.000000000000% | target_category_argmax − target_solver | 8.711897919232 |
| 25.000000000000% | certified_transfer − target_category_argmax | -1.197954188508 |
| 25.000000000000% | certified_transfer − target_solver | 5.240977095243 |
| 25.000000000000% | target_category_argmax − target_solver | 6.438931283751 |
| 50.000000000000% | certified_transfer − target_category_argmax | -0.281223190349 |
| 50.000000000000% | certified_transfer − target_solver | 3.884741457921 |
| 50.000000000000% | target_category_argmax − target_solver | 4.165964648270 |
| 57.669185151185% | certified_transfer − target_category_argmax | 0.000000000000 |
| 57.669185151185% | certified_transfer − target_solver | 3.468692569471 |
| 57.669185151185% | target_category_argmax − target_solver | 3.468692569471 |
| 75.000000000000% | certified_transfer − target_category_argmax | 0.635507807811 |
| 75.000000000000% | certified_transfer − target_solver | 2.528505820600 |
| 75.000000000000% | target_category_argmax − target_solver | 1.892998012789 |
| 95.820785303659% | certified_transfer − target_category_argmax | 1.398990179566 |
| 95.820785303659% | certified_transfer − target_solver | 1.398990179566 |
| 95.820785303659% | target_category_argmax − target_solver | 0.000000000000 |
| 100.000000000000% | certified_transfer − target_category_argmax | 1.552238805970 |
| 100.000000000000% | certified_transfer − target_solver | 1.172270183278 |
| 100.000000000000% | target_category_argmax − target_solver | -0.379968622692 |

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

Reproduce this report from the repository root:

```sh
python3 research/strategy_generalization/economic_break_even.py \
  --input-json research/strategy_generalization/results/opponent-robustness-v1-historical-c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8.json \
  --model-a target_solver_seat0 \
  --model-b check_call_passive_seat0 \
  --p-min 0.0 --p-max 1.0 \
  --output-dir research/strategy_generalization/results/economic-break-even-v1-corrected
```
