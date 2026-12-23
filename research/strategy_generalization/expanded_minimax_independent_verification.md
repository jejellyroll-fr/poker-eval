# Independent expanded minimax verification

`verify_hybrid_minimax_oracle.py` checks the expanded candidate relative regret
from persisted matrix and solution JSON only. It does not import the mixed
minimax optimizer, the hybrid-policy evaluator, or the native traversal. It
recomputes each per-model best candidate, every pure-candidate regret, the
primal mixture constraints, a dual witness, complementary slackness, and the
primal-dual gap. Two distinct EV row groups and two binding models can
construct their dual witness automatically, even when the primal mixture
spreads weight across duplicate candidate IDs. Other support sizes require a
supplied dual witness.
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

## Current solver generation

`pe-mixed-minimax-regret/v2` groups candidates with identical EV rows and
records each `equivalent_candidate_groups` set. The optimizer enumerates one
stable representative per equal row, while the independent oracle aggregates
primal weight across an equivalent row group before deriving a two-row dual
witness. Historical solver outputs remain unchanged.

Enumeration is bounded by the combined number of candidate-support and active
model systems, not by each dimension alone. The maximum is 250,000 systems;
the 12-by-12 worst case exceeds that budget and is rejected before vertex
solves begin. The historical 11-by-9 campaign fits under the budget. A larger
family requires a separate LP backend rather than a longer unchecked search.

New generated reports use `results/expanded-minimax-v3/{v1,v2}/`; the existing
`expanded-minimax-v1` and `expanded-minimax-v2` directories are preserved.
The legacy reports record source matrix digests from an earlier artifact
generation. The current dependent hybrid matrix files have different byte
digests (their numeric EV cells currently match), so the legacy reports remain
historical and are not certified against the current source bytes until the
v3 reports are regenerated.
Matrix paths inside the repository are stored relative to the repository root.
External inputs are labeled `path_scope: external` and do not record a
checkout-specific absolute path.

## Reproduction

After the source matrices from the dependent hybrid-discovery PR are present,
regenerate the new immutable output generation, then run the independent
oracle:

```sh
python3 research/strategy_generalization/expanded_minimax_analysis.py --generation v3
```

```sh
python3 research/strategy_generalization/verify_hybrid_minimax_oracle.py \
  --matrix research/strategy_generalization/results/hybrid-policy-discovery-v1/hybrid-policy-ev-matrix-v1.json \
  --solution research/strategy_generalization/results/expanded-minimax-v3/v1/mixed-minimax-v1.json \
  --output research/strategy_generalization/results/expanded-minimax-v3/v1/independent-primal-dual-v3.json
python3 research/strategy_generalization/verify_hybrid_minimax_oracle.py \
  --matrix research/strategy_generalization/results/hybrid-policy-discovery-v2/hybrid-policy-ev-matrix-v2.json \
  --solution research/strategy_generalization/results/expanded-minimax-v3/v2/mixed-minimax-v2.json \
  --output research/strategy_generalization/results/expanded-minimax-v3/v2/independent-primal-dual-v3.json
python3 -m pytest -q tests/test_verify_hybrid_minimax_oracle.py
```

For both historical and registry-v2 matrices, the binding opponent constraints
are `check_call_passive_seat0` and `overfold_stress_seat0`. The independent
lower bound matches the primal objective within `1.2e-16` chips. The weights
are 0.6555412789 on hybrid A and 0.3444587211 on target category argmax.
