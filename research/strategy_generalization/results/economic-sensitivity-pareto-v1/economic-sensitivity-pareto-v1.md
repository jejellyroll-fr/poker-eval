# Historical economic sensitivity and Pareto report

Historical matrix SHA-256: `c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8`.
#717 mixed-minimax report SHA-256: `9fa72621119c92ff46c6e4dde0209fbcef22ae7603f0e5f6957fe35b37c908a7`.
#713 break-even report SHA-256 (scenario declaration; not verified against a report artifact): `f40b05635e4e9bf5020b554b1244125a5ac87904eff5a1fbf501859b577ec3ca`.

Hero mixture weights select a complete policy before the hand. Opponent prior weights select a fixed opponent model before the hand. They are separate quantities.

Pareto frontier: certified_transfer, historical_mixed_minimax_regret, target_category_argmax.
The historical solver/passive crossing recomputes to p=0.576691851512.

## Prior sensitivity

| Opponent prior | Best policy mixture | Best EV (chips) |
|---|---|---:|
| uniform_declared_model_ids | target_category_argmax | 19.501014202644 |
| uniform_distinct_behaviors | target_category_argmax | 19.182395762510 |
| solver_passive_p_0 | target_category_argmax | 18.025737308209 |
| solver_passive_p_0.25 | target_category_argmax | 18.952138802053 |
| solver_passive_p_0.5 | target_category_argmax | 19.878540295896 |
| solver_passive_p_0.576691851512 | certified_transfer, historical_mixed_minimax_regret, target_category_argmax | 20.162730079120 |
| solver_passive_p_0.75 | certified_transfer | 21.440449597550 |
| solver_passive_p_1 | certified_transfer | 23.283582089552 |

See the SVG for EV across the explicit solver/passive model-weight scenarios.
