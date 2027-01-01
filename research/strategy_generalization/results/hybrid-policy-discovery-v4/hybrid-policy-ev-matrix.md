# Hybrid policy EV matrix

Schema: `pe-hybrid-policy-ev-matrix/v4`; evaluation: `retrospective_in_sample_fixed_policy_root_ev`.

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

- `A` weakly dominates `AB`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `A` weakly dominates `ABC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `A` weakly dominates `AC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `A` weakly dominates `B`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0, check_call_passive_seat0.
- `A` weakly dominates `BC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0, check_call_passive_seat0.
- `A` weakly dominates `certified_transfer`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `A` weakly dominates `target_solver`; strict on target_solver_seat0, target_mixed_fit_seat0, target_category_argmax_seat0, certified_transfer_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0, check_call_passive_seat0.
- `AB` weakly dominates `ABC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `AB` weakly dominates `certified_transfer`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `AB` weakly dominates `target_solver`; strict on target_solver_seat0, target_mixed_fit_seat0, target_category_argmax_seat0, certified_transfer_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0, check_call_passive_seat0.
- `ABC` weakly dominates `certified_transfer`; strict on none.
- `ABC` weakly dominates `target_solver`; strict on target_solver_seat0, target_mixed_fit_seat0, target_category_argmax_seat0, certified_transfer_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0, check_call_passive_seat0.
- `AC` weakly dominates `ABC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `AC` weakly dominates `BC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0, check_call_passive_seat0.
- `AC` weakly dominates `certified_transfer`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `AC` weakly dominates `target_solver`; strict on target_solver_seat0, target_mixed_fit_seat0, target_category_argmax_seat0, certified_transfer_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0, check_call_passive_seat0.
- `B` weakly dominates `BC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `C` weakly dominates `BC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `certified_transfer` weakly dominates `ABC`; strict on none.
- `certified_transfer` weakly dominates `target_solver`; strict on target_solver_seat0, target_mixed_fit_seat0, target_category_argmax_seat0, certified_transfer_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0, check_call_passive_seat0.
- `none` weakly dominates `B`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `none` weakly dominates `BC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `none` weakly dominates `C`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `none` weakly dominates `target_category_argmax`; strict on none.
- `target_category_argmax` weakly dominates `B`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `target_category_argmax` weakly dominates `BC`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `target_category_argmax` weakly dominates `C`; strict on target_solver_seat0, target_mixed_fit_seat0, overfold_stress_seat0, underfold_stress_seat0, same_aggregate_different_combo_seat0.
- `target_category_argmax` weakly dominates `none`; strict on none.

## Signed EV delta vs target category argmax

Delta is candidate root EV minus target category argmax root EV, in chips.
Negative values indicate lower EV than the reference.

| Candidate | target_solver_seat0 | target_mixed_fit_seat0 | target_category_argmax_seat0 | certified_transfer_seat0 | overfold_stress_seat0 | underfold_stress_seat0 | same_aggregate_different_combo_seat0 | check_call_passive_seat0 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A | -0.433197606908 | 0.855806142897 | 0 | 0 | -0.815634668736 | 0.8977784717 | -0.510809547206 | 1.55223880597 |
| AB | -1.36154388424 | -0.0827190718006 | 0 | 0 | -1.74398094607 | -0.0305678056351 | -1.43915582454 | 1.55223880597 |
| ABC | -2.11468518667 | -1.16385580978 | 0 | 0 | -2.4971222485 | -0.78370910806 | -2.19229712697 | 1.55223880597 |
| AC | -1.18633890933 | -0.22533059508 | 0 | 0 | -1.56877597116 | 0.144637169275 | -1.26395084963 | 1.55223880597 |
| B | -0.928346277335 | -0.938525214698 | 0 | 0 | -0.928346277335 | -0.928346277335 | -0.928346277335 | 0 |
| BC | -1.68148757976 | -2.01966195267 | 0 | 0 | -1.68148757976 | -1.68148757976 | -1.68148757976 | 0 |
| C | -0.753141302425 | -1.08113673798 | 0 | 0 | -0.753141302425 | -0.753141302425 | -0.753141302425 | 0 |
| certified_transfer | -2.11468518667 | -1.16385580978 | 0 | 0 | -2.4971222485 | -0.78370910806 | -2.19229712697 | 1.55223880597 |
| none | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| target_category_argmax | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| target_solver | -8.71189791923 | -8.43729858447 | -15.6844223935 | -15.6844223935 | -9.15497266779 | -7.24810524979 | -8.74020290752 | 0.379968622692 |

## Intervention reach and marginal EV attribution

Reach is the compatible-joint-prior probability of reaching the declared hero combo at the intervention node under the complete candidate policy and opponent model. Each marginal delta compares the candidate with that one intervention reverted while holding other intervention cells fixed. These deltas are not additive when interventions interact.

| Candidate | Opponent | Intervention | Node | Hero combo | Reach | Zero reach | Marginal EV delta (chips) |
|---|---|---|---:|---|---:|---|---:|
| A | certified_transfer_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0 |
| A | check_call_passive_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 1.55223880597 |
| A | overfold_stress_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | -0.815634668736 |
| A | same_aggregate_different_combo_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | -0.510809547206 |
| A | target_category_argmax_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0 |
| A | target_mixed_fit_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0.855806142897 |
| A | target_solver_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | -0.433197606908 |
| A | underfold_stress_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0.8977784717 |
| AB | certified_transfer_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0 |
| AB | certified_transfer_seat0 | B | 3 | 5c5d4h2c | 0 | true | 0 |
| AB | check_call_passive_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 1.55223880597 |
| AB | check_call_passive_seat0 | B | 3 | 5c5d4h2c | 0 | true | 0 |
| AB | overfold_stress_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | -0.815634668736 |
| AB | overfold_stress_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| AB | same_aggregate_different_combo_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | -0.510809547206 |
| AB | same_aggregate_different_combo_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| AB | target_category_argmax_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0 |
| AB | target_category_argmax_seat0 | B | 3 | 5c5d4h2c | 0 | true | 0 |
| AB | target_mixed_fit_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0.855806142897 |
| AB | target_mixed_fit_seat0 | B | 3 | 5c5d4h2c | 0.0360971236422 | false | -0.938525214698 |
| AB | target_solver_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | -0.433197606908 |
| AB | target_solver_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| AB | underfold_stress_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0.8977784717 |
| AB | underfold_stress_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| ABC | certified_transfer_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0 |
| ABC | certified_transfer_seat0 | B | 3 | 5c5d4h2c | 0 | true | 0 |
| ABC | certified_transfer_seat0 | C | 3 | 9h9d7s7h | 0 | true | 0 |
| ABC | check_call_passive_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 1.55223880597 |
| ABC | check_call_passive_seat0 | B | 3 | 5c5d4h2c | 0 | true | 0 |
| ABC | check_call_passive_seat0 | C | 3 | 9h9d7s7h | 0 | true | 0 |
| ABC | overfold_stress_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | -0.815634668736 |
| ABC | overfold_stress_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| ABC | overfold_stress_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| ABC | same_aggregate_different_combo_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | -0.510809547206 |
| ABC | same_aggregate_different_combo_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| ABC | same_aggregate_different_combo_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| ABC | target_category_argmax_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0 |
| ABC | target_category_argmax_seat0 | B | 3 | 5c5d4h2c | 0 | true | 0 |
| ABC | target_category_argmax_seat0 | C | 3 | 9h9d7s7h | 0 | true | 0 |
| ABC | target_mixed_fit_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0.855806142897 |
| ABC | target_mixed_fit_seat0 | B | 3 | 5c5d4h2c | 0.0360971236422 | false | -0.938525214698 |
| ABC | target_mixed_fit_seat0 | C | 3 | 9h9d7s7h | 0.0721942472844 | false | -1.08113673798 |
| ABC | target_solver_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | -0.433197606908 |
| ABC | target_solver_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| ABC | target_solver_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| ABC | underfold_stress_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0.8977784717 |
| ABC | underfold_stress_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| ABC | underfold_stress_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| AC | certified_transfer_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0 |
| AC | certified_transfer_seat0 | C | 3 | 9h9d7s7h | 0 | true | 0 |
| AC | check_call_passive_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 1.55223880597 |
| AC | check_call_passive_seat0 | C | 3 | 9h9d7s7h | 0 | true | 0 |
| AC | overfold_stress_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | -0.815634668736 |
| AC | overfold_stress_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| AC | same_aggregate_different_combo_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | -0.510809547206 |
| AC | same_aggregate_different_combo_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| AC | target_category_argmax_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0 |
| AC | target_category_argmax_seat0 | C | 3 | 9h9d7s7h | 0 | true | 0 |
| AC | target_mixed_fit_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0.855806142897 |
| AC | target_mixed_fit_seat0 | C | 3 | 9h9d7s7h | 0.0721942472844 | false | -1.08113673798 |
| AC | target_solver_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | -0.433197606908 |
| AC | target_solver_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| AC | underfold_stress_seat0 | A | 0 | AcAhKcKh | 0.0597014925373 | false | 0.8977784717 |
| AC | underfold_stress_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| B | certified_transfer_seat0 | B | 3 | 5c5d4h2c | 0 | true | 0 |
| B | check_call_passive_seat0 | B | 3 | 5c5d4h2c | 0 | true | 0 |
| B | overfold_stress_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| B | same_aggregate_different_combo_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| B | target_category_argmax_seat0 | B | 3 | 5c5d4h2c | 0 | true | 0 |
| B | target_mixed_fit_seat0 | B | 3 | 5c5d4h2c | 0.0360971236422 | false | -0.938525214698 |
| B | target_solver_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| B | underfold_stress_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| BC | certified_transfer_seat0 | B | 3 | 5c5d4h2c | 0 | true | 0 |
| BC | certified_transfer_seat0 | C | 3 | 9h9d7s7h | 0 | true | 0 |
| BC | check_call_passive_seat0 | B | 3 | 5c5d4h2c | 0 | true | 0 |
| BC | check_call_passive_seat0 | C | 3 | 9h9d7s7h | 0 | true | 0 |
| BC | overfold_stress_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| BC | overfold_stress_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| BC | same_aggregate_different_combo_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| BC | same_aggregate_different_combo_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| BC | target_category_argmax_seat0 | B | 3 | 5c5d4h2c | 0 | true | 0 |
| BC | target_category_argmax_seat0 | C | 3 | 9h9d7s7h | 0 | true | 0 |
| BC | target_mixed_fit_seat0 | B | 3 | 5c5d4h2c | 0.0360971236422 | false | -0.938525214698 |
| BC | target_mixed_fit_seat0 | C | 3 | 9h9d7s7h | 0.0721942472844 | false | -1.08113673798 |
| BC | target_solver_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| BC | target_solver_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| BC | underfold_stress_seat0 | B | 3 | 5c5d4h2c | 0.0357056260513 | false | -0.928346277335 |
| BC | underfold_stress_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| C | certified_transfer_seat0 | C | 3 | 9h9d7s7h | 0 | true | 0 |
| C | check_call_passive_seat0 | C | 3 | 9h9d7s7h | 0 | true | 0 |
| C | overfold_stress_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| C | same_aggregate_different_combo_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| C | target_category_argmax_seat0 | C | 3 | 9h9d7s7h | 0 | true | 0 |
| C | target_mixed_fit_seat0 | C | 3 | 9h9d7s7h | 0.0721942472844 | false | -1.08113673798 |
| C | target_solver_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |
| C | underfold_stress_seat0 | C | 3 | 9h9d7s7h | 0.0714112521027 | false | -0.753141302425 |

## Native verification

Certified pairs: 64; maximum absolute native/Python EV difference: 7.1054273576010019e-15 chips.

Interaction terms and full policy identities are recorded in the JSON report.
