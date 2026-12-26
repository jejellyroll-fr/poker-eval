# Finite-model mixed minimax regret

Numerical stabilization, the scale-aware tolerance contract, support reporting,
and the larger matrix budget are recorded in output schema v2. The earlier
v1 output directory remains unchanged as historical evidence.

`mixed_minimax_regret.py` solves a finite candidate-policy by opponent-model
EV matrix. For each model it forms regret relative to the best candidate in
that model, then finds a distribution over complete policies that minimizes
maximum expected regret. The selected complete policy is sampled once before
the hand and remains fixed for the hand.

## Numerical contract

Every declared EV is a binary64 value, hence an exact rational. Regrets, linear
systems (fraction-free integer elimination), feasibility and objective
comparisons are all exact; floats appear only in the report. Scaling or shifting
by exactly representable amounts therefore cannot change the selected mixture,
and no payoff can degrade the treatment of the others. A normalization by the
largest regret would not have this property: one very large regret, on a
dominated or a non-dominated candidate, pushes the competitive coefficients below
any fixed pivot or feasibility threshold. Exactness is relative to the declared
floats; it says nothing about the rounding of the EVs themselves.

Strictly dominated candidates are excluded from the vertex search and receive
zero weight. EV-equivalent candidates remain eligible; the report lists their
finite-model equivalence classes, and exact objective ties take the
lexicographically smallest weight vector. `support` contains exactly candidates
with positive returned weights. Enumeration cost is bounded at 200,000 vertex
systems rather than by a fixed candidate or model count. Larger inputs fail
explicitly with the estimated system count.

The only tolerances decide which models are listed in
`active_worst_case_models`: a model is listed when its expected regret is within
`abs_tol * min(1, objective) + rel_tol * objective` chips of the objective. They
never affect the mixture. If a valid finite input matrix implies a reported chip
regret outside the finite float range, the solver raises a clear `ValueError`
instead of emitting infinity or NaN.

## Reproduction

The source matrix is the byte-exact historical snapshot: the live
`opponent-robustness-v1.json` has since gained registry metadata (same EVs, new
bytes), and the loader accepts only the pinned SHA-256. From a clean checkout:

```sh
python3 research/strategy_generalization/mixed_minimax_regret.py \
  --artifact research/strategy_generalization/results/opponent-robustness-v1-historical-c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8.json \
  --output-dir research/strategy_generalization/results/mixed-minimax-regret-v2
python3 -m pytest -q tests/test_mixed_minimax_regret.py
```

All conclusions apply only to the exact source matrix and its declared finite
opponent-model family. The solver does not imply a population or adaptive
opponent guarantee.

## Reference profile caveat

`target_solver`, and the opponent models built from it (`target_solver_seat*`,
`solver_passive_p_*`), are the frozen output of the native PLO4 river solver for
`plo4-solver-two-raise-1`. Its certified NashConv is 11.98 chips in a 52-chip
pot: it is not an equilibrium. The native certificates measure exact best
responses; their `guarantee: nash` and `converged` fields do not mean that this
profile converged. Comparisons with it describe that frozen profile only and
support no equilibrium, GTO or solver-quality claim.
