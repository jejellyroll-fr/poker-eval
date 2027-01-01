# Reading `results/opponent-robustness-v1.json`

## The `target_solver` reference is not an equilibrium

`target_solver` is the frozen production-solver profile
`plo4-solver-two-raise-1-source-profile.json`. Its native exact certificate
reports a NashConv of 11.978816418136029 chips against a 52-chip initial pot, so
it has not converged: the production CFR lane starts from unit reach and ignores
the declared combo weights. `delta_vs_target_solver_*` and
`maximum_downside_vs_target_solver_chips` compare candidates with that frozen
profile. They are not regret against optimal play.

## Ties in `ranking_by_model`

`ranking_by_model` is a plain sort and lists tied candidates in insertion order.
`certified_transfer` and `target_category_argmax` have the same EV
(21.731343283582092 chips) against `certified_transfer_seat0` and
`target_category_argmax_seat0`, so their order there carries no meaning.
`ranking_tie_transitions` records these ties.

## Scope

The worst case is taken over the declared finite model set only. Every model in
this report acts for seat 0 against a seat-1 hero.
