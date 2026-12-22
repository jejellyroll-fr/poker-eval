# Conditional blocker mechanism demonstration

## Classification

This is a **synthetic mechanism demonstration** from the development context
`dev-board-range-v1` in
`fixtures/river-blocker-ablation-v1.json`. It is not a native solver result,
population estimate, or held-out evaluation. The report's other synthetic
context marked `held_out` must not be interpreted as prospective held-out
evidence for issue #555.

The campaign's independently recomputed existing solver-derived four-arm
fixture remains a separate **regression fixture**. Its candidate decisions
are identical across the blocker-blind proxy, nuts-only heuristic, and full
conditional policy on that specific context; this zero-difference result is
preserved.

## Demonstration

On board `2c7d9hKs3d`, the synthetic `nominal-balanced` opponent model and hero
combo `AsQsJsTs` produce different choices:

| Policy | Choice | Candidate EV (chips) |
|---|---|---:|
| Aggregate blocker-blind proxy | `bet:10chips` | -2.75 |
| Nuts-blocker-only heuristic | `bet:10chips` | -2.75 |
| Per-combo conditional feature policy | `check` | 0.00 |

The synthetic aggregate-only arms do not use per-combo response policies or
fold-conditioned removal. The conditional policy evaluates the declared
per-combo response distributions. The fixture therefore shows a mechanism by
which blocker conditioning can change the preferred action; it does not
establish that a solver-derived policy or a real opponent population behaves
this way.

## Reproduction

```sh
rtk pytest -q tests/test_strategy_river_blocker_ablation.py
rtk python3 research/strategy_generalization/river_blocker_ablation.py \
  research/strategy_generalization/fixtures/river-blocker-ablation-v1.json \
  --output /tmp/river-blocker-ablation-v1.json
```

The test verifies this development mechanism example alongside an independent
aggregate oracle. Prospective held-out evidence remains **UNSUPPORTED** until
contexts, checkpoints, and candidate provenance are frozen before fitting.
