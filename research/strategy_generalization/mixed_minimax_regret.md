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

The solver computes payoff differences with decimal intermediates so finite
float inputs cannot silently produce infinite or NaN regret values. It scales
the regret matrix before vertex enumeration; positive rescaling of all EVs
preserves the candidate weights and scales reported regret in chips. Linear
systems are row-normalized and use a pivot threshold derived from machine
precision.

Strictly dominated candidates are excluded from the vertex search and receive
zero weight. EV-equivalent candidates remain eligible; the report lists their
finite-model equivalence classes and applies a deterministic representative
tie break. `support` contains exactly candidates with positive returned
weights. Enumeration cost is bounded at 200,000 vertex systems rather than by
a fixed candidate or model count. Larger inputs fail explicitly with the
estimated system count.

The absolute and relative tolerances apply in normalized regret units. The
JSON report also records the regret scale and equivalent absolute tolerance
in chips. If a valid finite input matrix implies a reported chip regret outside
the finite float range, the solver raises a clear `ValueError` instead of
emitting infinity or NaN.

## Reproduction

From a clean checkout:

```sh
python3 research/strategy_generalization/mixed_minimax_regret.py \
  --artifact research/strategy_generalization/results/opponent-robustness-v1.json \
  --output-dir research/strategy_generalization/results/mixed-minimax-regret-v2
python3 -m pytest -q tests/test_mixed_minimax_regret.py
```

All conclusions apply only to the exact source matrix and its declared finite
opponent-model family. The solver does not imply a population or adaptive
opponent guarantee.
