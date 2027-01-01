# Mixed minimax-regret analysis

Matrix revision: `historical-opponent-robustness-v1`.
Source SHA-256: `c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8`.
The complete policy is sampled once before a hand and held fixed.

Worst-case expected regret: **0.957220165164 chips**.
Best pure-candidate regret: 1.552238805970 chips.
Improvement versus best pure candidate: 38.33293167%.

| Candidate | Mixture weight | Pure worst-case regret (chips) |
|---|---:|---:|
| certified_transfer | 0.383329316673 | 2.497122248495 |
| target_category_argmax | 0.616670683327 | 1.552238805970 |
| target_solver | 0.000000000000 | 15.684422393509 |

## Expected regret by opponent model

| Model | Regret (chips) |
|---|---:|
| certified_transfer_seat0 | 0.000000000000 |
| check_call_passive_seat0 | 0.957220165164 |
| overfold_stress_seat0 | 0.957220165164 |
| same_aggregate_different_combo_seat0 | 0.840371759624 |
| target_category_argmax_seat0 | 0.000000000000 |
| target_mixed_fit_seat0 | 0.446140052268 |
| target_solver_seat0 | 0.810620827584 |
| underfold_stress_seat0 | 0.300418676863 |

See the SVG for per-model regret. All conclusions apply only to this finite declared model set.
