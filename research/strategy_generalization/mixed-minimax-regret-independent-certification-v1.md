# Independent mixed minimax-regret certification

## Scope and method

This check independently certifies the finite historical matrix in
`results/opponent-robustness-v1.json`. It does not import or call
`mixed_minimax_regret.py`. The oracle enumerates active constraint sets for
both the primal candidate-mixture LP and the dual opponent-distribution LP,
solves each vertex by Gaussian elimination, and rejects infeasible vertices.

The primal chooses a fixed mixture of candidate policies to minimize maximum
per-model regret. For each model, regret is the best pure candidate EV under
that model minus the EV of the fixed candidate mixture. The dual chooses an
opponent-model distribution and is bounded by the best candidate's expected
EV under that distribution.

## Independently reproduced solution

Source matrix SHA-256: `c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8`.

Candidate mixture:

| Candidate | Weight |
|---|---:|
| certified_transfer | 0.3833293166729088 |
| target_category_argmax | 0.6166706833270912 |
| target_solver | 0 |

Primal worst-case expected regret: **0.9572201651644399 chips**.

Dual opponent distribution:

| Model | Weight |
|---|---:|
| check_call_passive_seat0 | 0.6166706833270913 |
| overfold_stress_seat0 | 0.3833293166729087 |
| All other six models | 0 |

Both active model regret constraints bind at `0.9572201651644399` chips.
The dual expected-payoff constraints bind on `certified_transfer` and
`target_category_argmax` at `20.17745584398633` chips; the dual value is
`0.9572201651644363` chips. Strong-duality gap is `3.55e-15` chips.

Best pure-candidate worst-case regret is `1.5522388059701484` chips for
`target_category_argmax`; the mixed policy reduces worst-case regret by
`0.5950186408057085` chips (about 38.33%). This mixture is fixed before a hand and is
evaluated only against the declared eight-model finite set.

## Reproduction

```sh
rtk pytest -q tests/test_minimax_regret_independent_oracle.py
rtk ruff check research/strategy_generalization/minimax_regret_independent_oracle.py tests/test_minimax_regret_independent_oracle.py
rtk git diff --check
```

The tests cover the original matrix, primal/dual feasibility and equality,
passive/overfold support, candidate/model ordering, positive scale, per-model
column shifts, non-finite EVs, and malformed model columns.

## Limits

The oracle certifies a finite fixed-candidate/fixed-model matrix. It does not
establish population robustness, optimize a new policy, model opponent types
that change during a hand, or provide statistical uncertainty intervals.
