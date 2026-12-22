# Hybrid policy discovery on the bounded PLO4 river fixture

This offline experiment enumerates all eight subsets of three previously
identified decision changes on the `KdKsTd8h3d` river fixture. It evaluates
the complete policies against the historical eight-model set and the
canonical registry-v2 nine-model set. The stored JSON records policy hashes,
source hashes, ordered range hashes, exact fixed-policy EVs, discrete
interaction terms, weak dominance, and native certificate digests. CSV and
Markdown files expose the matrices for review.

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
