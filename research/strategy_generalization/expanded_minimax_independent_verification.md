# Independent expanded minimax verification

`verify_hybrid_minimax_oracle.py` checks the expanded candidate relative regret
from persisted matrix and solution JSON only. It does not import the mixed
minimax optimizer, the hybrid-policy evaluator, or the native traversal. It
recomputes each per-model best candidate, every pure-candidate regret, the
primal mixture constraints, a dual witness, complementary slackness, and the
primal-dual gap. Two-policy/two-model solutions can construct their dual
witness automatically. Other support sizes require a supplied dual witness.
The source matrix's full byte digest is required and must match the matrix
digest recorded by the minimax report.

Hybrid native certificate counts are checked against the declared hybrid
policy hashes and model set. The three source-policy rows are tracked
separately by their source policy hashes; they are not counted as hybrid
native certificate rows.

The oracle verifies optimization over the persisted finite matrix. It shares
the numeric matrix and solution documents with the primary analysis and does
not independently recreate EVs; the separate hybrid oracle checks EV
reconstruction and decision reach.

## Reproduction

After the hybrid matrix and expanded minimax reports are present:

```sh
python3 research/strategy_generalization/verify_hybrid_minimax_oracle.py \
  --matrix research/strategy_generalization/results/hybrid-policy-discovery-v1/hybrid-policy-ev-matrix-v1.json \
  --solution research/strategy_generalization/results/expanded-minimax-v1/mixed-minimax-v1.json \
  --output research/strategy_generalization/results/expanded-minimax-v1/independent-primal-dual-v1.json
python3 research/strategy_generalization/verify_hybrid_minimax_oracle.py \
  --matrix research/strategy_generalization/results/hybrid-policy-discovery-v2/hybrid-policy-ev-matrix-v2.json \
  --solution research/strategy_generalization/results/expanded-minimax-v2/mixed-minimax-v2.json \
  --output research/strategy_generalization/results/expanded-minimax-v2/independent-primal-dual-v2.json
python3 -m pytest -q tests/test_verify_hybrid_minimax_oracle.py
```

For both historical and registry-v2 matrices, the binding opponent constraints
are `check_call_passive_seat0` and `overfold_stress_seat0`. The independent
lower bound matches the primal objective within `1.2e-16` chips. The weights
are 0.6555412789 on hybrid A and 0.3444587211 on target category argmax.
