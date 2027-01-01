# Hybrid policy EV matrix

Schema: `pe-hybrid-policy-ev-matrix/v1`; evaluation: `retrospective_in_sample_fixed_policy_root_ev`.

All values are chips per hand under the fixture's ordered weighted ranges.
This is a retrospective in-sample finite-model experiment.

| Candidate | Interventions | target_solver_seat0 | target_mixed_fit_seat0 | target_category_argmax_seat0 | certified_transfer_seat0 | overfold_stress_seat0 | underfold_stress_seat0 | same_aggregate_different_combo_seat0 | check_call_passive_seat0 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A | 1 | 17.5925397013 | 18.8877624378 | 21.7313432836 | 21.7313432836 | 16.8620467319 | 19.9507499301 | 17.514927761 | 23.2835820896 |
| AB | 2 | 16.664193424 | 17.9492372231 | 21.7313432836 | 21.7313432836 | 15.9337004546 | 19.0224036528 | 16.5865814837 | 23.2835820896 |
| ABC | 3 | 15.9110521215 | 16.8681004851 | 21.7313432836 | 21.7313432836 | 15.1805591522 | 18.2692623504 | 15.8334401812 | 23.2835820896 |
| AC | 2 | 16.8393983989 | 17.8066256998 | 21.7313432836 | 21.7313432836 | 16.1089054295 | 19.1976086277 | 16.7617864586 | 23.2835820896 |
| B | 1 | 17.0973910309 | 17.0934310802 | 21.7313432836 | 21.7313432836 | 16.7493351233 | 18.1246251811 | 17.0973910309 | 21.7313432836 |
| BC | 2 | 16.3442497284 | 16.0122943422 | 21.7313432836 | 21.7313432836 | 15.9961938209 | 17.3714838787 | 16.3442497284 | 21.7313432836 |
| C | 1 | 17.2725960058 | 16.9508195569 | 21.7313432836 | 21.7313432836 | 16.9245400983 | 18.299830156 | 17.2725960058 | 21.7313432836 |
| certified_transfer | 0 | 15.9110521215 | 16.8681004851 | 21.7313432836 | 21.7313432836 | 15.1805591522 | 18.2692623504 | 15.8334401812 | 23.2835820896 |
| none | 0 | 18.0257373082 | 18.0319562949 | 21.7313432836 | 21.7313432836 | 17.6776814007 | 19.0529714584 | 18.0257373082 | 21.7313432836 |
| target_category_argmax | 0 | 18.0257373082 | 18.0319562949 | 21.7313432836 | 21.7313432836 | 17.6776814007 | 19.0529714584 | 18.0257373082 | 21.7313432836 |
| target_solver | 0 | 9.31383938898 | 9.5946577104 | 6.04692089007 | 6.04692089007 | 8.52270873289 | 11.8048662087 | 9.28553440068 | 22.1113119063 |

## Weak dominance

- `none` weakly dominates `B`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `none` weakly dominates `C`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `none` weakly dominates `BC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `A` weakly dominates `B`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0, check_call_passive_seat0.
- `A` weakly dominates `AB`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `A` weakly dominates `AC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `A` weakly dominates `BC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0, check_call_passive_seat0.
- `A` weakly dominates `ABC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `B` weakly dominates `BC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `C` weakly dominates `BC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `AB` weakly dominates `ABC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `AC` weakly dominates `BC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0, check_call_passive_seat0.
- `AC` weakly dominates `ABC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.

## Native verification

Certified pairs: 64; maximum absolute native/Python EV difference: 7.1054273576010019e-15 chips.

Interaction terms and full policy identities are recorded in the JSON report.
