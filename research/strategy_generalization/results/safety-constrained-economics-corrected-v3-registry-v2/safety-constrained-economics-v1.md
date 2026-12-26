# Safety-constrained finite-model selection

Status: **FEASIBLE**.
Source matrix SHA-256: `8fd9337cd72067373babdeddf9e24cd0896fbcdf661a035ef47945257653efbc`.
Mixture weights select a complete policy before a hand. They are not opponent-model prior weights.

Coverage: **UNKNOWN**; the source matrix does not provide explicit coverage metadata, so no coverage constraint was evaluated.

Correction: The source matrix lacks explicit coverage metadata for every candidate. This corrected generation omits the former minimum_coverage constraint and reports coverage UNKNOWN; the historical v1/v2 report files are preserved unchanged.

Nominal expected EV: 19.454237530776 chips.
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
| max_downside/check_call_passive_seat0 | -23.2835820895 | -22.1113119063 | 1.17227018327 |
| max_downside/overfold_stress_seat0 | -16.8620467319 | -8.52270873289 | 8.33933799905 |
| max_downside/same_aggregate_different_combo_seat0 | -17.514927761 | -9.28553440068 | 8.22939336031 |
| max_downside/same_aggregate_different_combo_seat0@v2 | -17.5338425582 | -9.29243260618 | 8.241409952 |
| max_downside/target_category_argmax_seat0 | -21.7313432836 | -6.04692089007 | 15.6844223935 |
| max_downside/target_mixed_fit_seat0 | -18.8877624378 | -9.5946577104 | 9.29310472736 |
| max_downside/target_solver_seat0 | -17.5925397013 | -9.31383938898 | 8.27870031232 |
| max_downside/underfold_stress_seat0 | -19.9507499301 | -11.8048662087 | 8.14588372148 |
| max_interventions | 1 | 1 | 3.8502534494e-13 |

The primary result is globally optimal over the full finite candidate simplex, and every safety constraint is recomputed after optimization.
The two-policy-only result remains in JSON as a restricted comparison.
Opponent models are constructed finite scenarios and do not estimate real-world frequencies or profitability.
