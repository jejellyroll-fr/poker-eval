# Weighted full-vector training

The full-vector solver starts each player's root reach at one by default.
For a game with a deterministic `combo_prior` callback, call
`pe_solver_set_weighted_priors(solver, 1)` before running or loading a
checkpoint to use the declared weights during training. The callback must
return finite, nonnegative weights with positive mass for each player.
Compatibility rules still exclude blocked private pairs. The weights represent
independent seat priors before conditioning on compatibility.

Direct traversal callers can call `pe_traversal_set_root_priors` after
`begin_iteration` on each pass. A rejected prior leaves the existing root
reaches unchanged. Checkpoints distinguish weighted and unit-reach solves.
The caller must include the actual ranges and weights in the checkpoint game
hash and keep the callback stable throughout the solve.

The regression checks one-step regrets and averages against an analytic
two-hand game, invalid inputs, and checkpoint continuation against a clean
weighted solve. A restricted PLO4 three-street test also compares weighted
root regrets with an independent uniform-policy replay over each private pair.
This mechanism does not certify full-deck public chance or
automatically enable weighted training for existing adapters.
