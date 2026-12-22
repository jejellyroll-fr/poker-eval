# Safety-constrained finite-model selection

Status: **FEASIBLE**.
Source matrix SHA-256: `8fd9337cd72067373babdeddf9e24cd0896fbcdf661a035ef47945257653efbc`.
Mixture weights select a complete policy before a hand. They are not opponent-model prior weights.

Nominal expected EV: 19.454237530784 chips.
Worst-case candidate-relative regret: 0.815634668736 chips.
Expected changed-decision count: 1.000000000000.

| Complete policy | Mixture weight |
|---|---:|
| A | 1.000000000000 |

## Constraint slack

| Constraint | Observed | Limit | Slack |
|---|---:|---:|---:|
| max_regret/certified_transfer_seat0 | 0 | 2 | 2 |
| max_regret/check_call_passive_seat0 | 0 | 2 | 2 |
| max_regret/overfold_stress_seat0 | 0.815634668736 | 2 | 1.18436533126 |
| max_regret/same_aggregate_different_combo_seat0 | 0.510809547206 | 2 | 1.48919045279 |
| max_regret/same_aggregate_different_combo_seat0@v2 | 0.491894750025 | 2 | 1.50810524997 |
| max_regret/target_category_argmax_seat0 | 0 | 2 | 2 |
| max_regret/target_mixed_fit_seat0 | 0 | 2 | 2 |
| max_regret/target_solver_seat0 | 0.433197606908 | 2 | 1.56680239309 |
| max_regret/underfold_stress_seat0 | 0 | 2 | 2 |
| min_frozen_solver_ev | -17.5925397013 | -9.31383938898 | 8.27870031232 |
| max_downside/certified_transfer_seat0 | -21.7313432836 | -6.04692089007 | 15.6844223935 |
| max_downside/check_call_passive_seat0 | -23.2835820896 | -22.1113119063 | 1.17227018328 |
| max_downside/overfold_stress_seat0 | -16.8620467319 | -8.52270873289 | 8.33933799906 |
| max_downside/same_aggregate_different_combo_seat0 | -17.514927761 | -9.28553440068 | 8.22939336032 |
| max_downside/same_aggregate_different_combo_seat0@v2 | -17.5338425582 | -9.29243260618 | 8.24140995201 |
| max_downside/target_category_argmax_seat0 | -21.7313432836 | -6.04692089007 | 15.6844223935 |
| max_downside/target_mixed_fit_seat0 | -18.8877624378 | -9.5946577104 | 9.29310472736 |
| max_downside/target_solver_seat0 | -17.5925397013 | -9.31383938898 | 8.27870031232 |
| max_downside/underfold_stress_seat0 | -19.9507499301 | -11.8048662087 | 8.14588372149 |
| minimum_coverage | -1 | -1 | 0 |
| max_interventions | 1 | 1 | 0 |

The search covers pure and two-policy mixtures only. It does not claim optimality over mixtures with larger support.
Opponent models are constructed finite scenarios and do not estimate real-world frequencies or profitability.
