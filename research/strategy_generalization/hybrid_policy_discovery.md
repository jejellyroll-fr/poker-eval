# Hybrid policy discovery on the bounded PLO4 river fixture

This offline experiment enumerates all eight subsets of three previously
identified decision changes on the `KdKsTd8h3d` river fixture. It evaluates
the complete policies against the historical eight-model set and the
canonical registry-v2 nine-model set. The stored JSON records policy hashes,
source hashes, ordered range hashes, exact fixed-policy EVs, discrete
interaction terms, weak dominance, and native certificate digests. CSV and
Markdown files expose the matrices for review; a signed-delta SVG heatmap is
also generated.

## Signed delta correction

The first serialized reports defaulted control-candidate deltas to zero when
those candidates did not have intervention-delta rows. An independent audit
found 14 incorrect values in the historical eight-model matrix and 16 in the
registry-v2 nine-model matrix. The affected root EVs and native certificates
were valid; only the derived delta report fields were wrong.

The corrected definition is, for every candidate `c` and opponent model `m`:

```text
delta_vs_argmax_chips[c, m] = root_ev_chips[c, m]
                              - root_ev_chips[target_category_argmax, m]
```

The corrected outputs compute all 88 historical and 99 registry-v2 deltas,
including `target_solver` and `certified_transfer` controls. They record the
semantics explicitly. The legacy JSON field
`absolute_delta_vs_argmax_chips` remains as an alias for compatibility, but
its values are signed differences. The earlier serialized JSON digests were
`ddb5a27556ab7b2e5c1493e1bd9c9cbf57c9b7df1c5910f24c171bd2eca2663b` (v1) and
`8fd9337cd72067373babdeddf9e24cd0896fbcdf661a035ef47945257653efbc` (v2);
Git history retains those superseded files. The correction does not change
root EVs, policy hashes, or native certificate bytes.

The correction also recomputes weak dominance across all 11 candidates (the
eight intervention subsets and three controls), not only the eight subsets.
It records finite-model EV-equivalence classes separately; these do not imply
behavioral-policy equivalence. Both generations currently contain 28 weak
dominance relations and two finite-model EV-equivalence classes.

The experiment is retrospective and in-sample. It does not estimate
population opponent frequencies, profitability, or transfer to another tree.
The three decision labels are tied to the declared fixture and do not define a
prospective semantic transfer rule.

## Reproduction

From a clean checkout with the canonical registry matrix files present:

```sh
cmake --preset release
cmake --build --preset release --target pe-plo4-certify -j 8
python3 research/strategy_generalization/run_hybrid_policy_discovery.py \
  --registry-v2-dir research/strategy_generalization/results/registry-ev-matrix-v2 \
  --output-root research/strategy_generalization/results \
  --native-executable build/release/tools/pe-plo4-certify
python3 -m pytest -q tests/test_hybrid_policy_discovery.py
```

The runner regenerates complete hero policies and combined policy documents,
recomputes the matrix using compatible-hand traversal, certifies each
hybrid/model pair with `pe-plo4-certify`, and checks native root EV against
the Python value. It writes 64 certificates for historical v1 and 72 for
registry v2. The exact registry-v2 report digest is included as a source
dependency. Existing target solver, argmax, and transfer candidates are
included as controls and retain their prior native certificate lineage.

To regenerate only the derived JSON/CSV/Markdown/SVG delta reports from
existing EV matrices and certificates, without rerunning native certificates:

```sh
python3 research/strategy_generalization/certify_hybrid_policy_discovery.py \
  --artifact-dir research/strategy_generalization/results/hybrid-policy-discovery-v1 \
  --report-only
python3 research/strategy_generalization/certify_hybrid_policy_discovery.py \
  --artifact-dir research/strategy_generalization/results/hybrid-policy-discovery-v2 \
  --report-only
```

## Decision map

| ID | Seat | Node | Ordered combo | Change |
| --- | ---: | ---: | --- | --- |
| A | 1 | 0 | `AcAhKcKh` | check to bet 50% pot |
| B | 1 | 3 | `5c5d4h2c` | fold to call |
| C | 1 | 3 | `9h9d7s7h` | fold to call |

The generated policy documents preserve every other action probability from
the category argmax policy and include a canonical full strategy hash. The
donor policy is the certified transfer profile from the same tree and ordered
ranges.
