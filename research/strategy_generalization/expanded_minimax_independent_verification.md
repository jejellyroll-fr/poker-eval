# Independent expanded minimax verification

`verify_hybrid_minimax_oracle.py` checks the expanded candidate relative regret
from persisted matrix and solution JSON only. It does not import the mixed
minimax optimizer, the hybrid-policy evaluator, or the native traversal. It
recomputes each per-model best candidate, every pure-candidate regret, the
primal mixture constraints, a dual witness, complementary slackness, and the
primal-dual gap. Two distinct EV row groups and two binding models can
construct their dual witness automatically, even when the primal mixture
spreads weight across duplicate candidate IDs. Other support sizes require a
supplied dual witness (`--dual-witness file.json`, a `{model: weight}` object).
The values are recombined in exact rational arithmetic and chip comparisons are
relative to the quantity compared, so the verdict does not depend on the chip
unit. A model is binding when its slack is at most
`1e-10 * min(1, objective) + 1e-12 * objective` chips.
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

`pe-mixed-minimax-regret/v2` solves the declared binary64 values in exact
rational arithmetic. It groups candidates with identical EV rows and
rejects integer inputs that cannot be represented exactly as binary64 rather
than silently rounding distinct EVs to the same value. The independent
verifier applies the same input requirement and checks the full candidate and
model identities of both reported EV and regret tables. It
records each `equivalent_candidate_groups` set. The optimizer enumerates one
stable representative per equal row, while the independent oracle aggregates
primal weight across an equivalent row group before deriving a two-row dual
witness. Historical solver outputs remain unchanged.

A matrix is limited to 12 candidates and 12 models, and enumeration to a
combined number of candidate-support and active model systems of 250,000;
the 12-by-12 worst case exceeds that budget and is rejected before vertex
solves begin. The historical 11-by-9 campaign fits under the budget. A larger
family requires a separate LP backend rather than a longer unchecked search.

The current reports are generated only from the two immutable v4 source
matrices. `expanded-minimax-v4/canonical/` uses the 8-model matrix with byte
SHA-256 `fce8086aefa9e4984c66aa3012683402833c5ce388d3be64601a92dc74cc447b`
and numeric semantic SHA-256
`d4681f9e2b0313e6060fa5adf28cf03c5c0455da092c4f3ac3e6c671e4e75b5b`.
`expanded-minimax-v4/registry-v2/` uses the 9-model matrix with byte SHA-256
`8256dcb6cb42f7f68cac6308742b6f98ae93763e7d0720ec94161a1523ce2417` and
numeric semantic SHA-256
`014c3efe1a1d41d2161b76d306fe40da82c6cc4bc7f77e68ddcd595f3d1c1a70`.
The semantic digest is over sorted model IDs, candidate IDs, and exact parsed
EV values; the byte digest binds the complete source artifact. The existing
`expanded-minimax-v1` and `expanded-minimax-v2` directories remain
byte-for-byte unchanged and are labeled historical because their recorded
source byte digests came from earlier artifact generations. The matrices they
bind are the frozen `hybrid-policy-ev-matrix-v{1,2}.json` files; identical
digest-named copies (`*-historical-<sha256>.json`) are kept beside them, so a
historical solution stays verifiable whichever parent revision is checked out. Matrix paths
inside the repository are stored relative to the repository root. External
inputs are labeled `path_scope: external` and do not record a checkout-specific
absolute path.

## Reproduction

After the dependent hybrid-discovery v4 matrices are present, regenerate both
immutable v4 report variants, then run the independent oracle for each input:

```sh
python3 research/strategy_generalization/expanded_minimax_analysis.py --generation v4
```

```sh
python3 research/strategy_generalization/verify_hybrid_minimax_oracle.py \
  --matrix research/strategy_generalization/results/hybrid-policy-discovery-v4/hybrid-policy-ev-matrix-v4.json \
  --solution research/strategy_generalization/results/expanded-minimax-v4/canonical/mixed-minimax-v4.json \
  --output research/strategy_generalization/results/expanded-minimax-v4/canonical/independent-primal-dual-v4.json
python3 research/strategy_generalization/verify_hybrid_minimax_oracle.py \
  --matrix research/strategy_generalization/results/hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json \
  --solution research/strategy_generalization/results/expanded-minimax-v4/registry-v2/mixed-minimax-v4-registry-v2.json \
  --output research/strategy_generalization/results/expanded-minimax-v4/registry-v2/independent-primal-dual-v4-registry-v2.json
python3 -m pytest -q tests/test_mixed_minimax_regret.py tests/test_verify_hybrid_minimax_oracle.py
```

Both v4 reports have worst-case regret `0.5346821938886245` chips. The binding
opponent constraints are `check_call_passive_seat0` and
`overfold_stress_seat0`. The independent lower bound matches the primal
objective with a gap of `1.43e-17` chips. The weights are 0.6555412789 on
hybrid A and 0.3444587211 on target category argmax.

## Reference profile caveat

`target_solver`, and the opponent models built from it (`target_solver_seat*`,
`solver_passive_p_*`), are the frozen output of the native PLO4 river solver for
`plo4-solver-two-raise-1`. Its certified NashConv is 11.98 chips in a 52-chip
pot: it is not an equilibrium. The native certificates measure exact best
responses; their `guarantee: nash` and `converged` fields do not mean that this
profile converged. Comparisons with it describe that frozen profile only and
support no equilibrium, GTO or solver-quality claim.
