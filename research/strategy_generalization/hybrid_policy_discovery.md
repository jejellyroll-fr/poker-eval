# Hybrid policy discovery on the bounded PLO4 river fixture

This offline experiment enumerates all eight subsets of three previously
identified decision changes on the `KdKsTd8h3d` river fixture. It evaluates
the complete policies against the historical eight-model set and the
canonical registry-v2 nine-model set. The stored JSON records policy hashes,
source hashes, ordered range hashes, exact fixed-policy EVs, discrete
interaction terms, weak dominance, and native certificate digests. CSV and
Markdown files expose the matrices for review; a signed-delta SVG heatmap is
also generated.

## Solver reference caveat

`target_solver` and the other profiles called "solver" here are frozen outputs of the native PLO4
river lane, not equilibria: the certified NashConv of the `two-raise-1` source profile used by this
family is 11.98 chips. Independent checks indicate that the lane mis-solves games with non-unit range
weights, which this context uses; the cause is not diagnosed or fixed. Every value against these
profiles is a fixed-policy value against that particular strategy. None supports an equilibrium, GTO
or solver-quality claim. The best-response and NashConv measurements themselves are unaffected.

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
its values are signed differences. The original serialized matrices stay frozen
in `hybrid-policy-discovery-v1/` and `hybrid-policy-discovery-v2/`, with SHA-256
`ddb5a27556ab7b2e5c1493e1bd9c9cbf57c9b7df1c5910f24c171bd2eca2663b` (v1) and
`8fd9337cd72067373babdeddf9e24cd0896fbcdf661a035ef47945257653efbc` (v2).
The corrected reports supersede them for reading signed deltas and dominance, in
`hybrid-policy-discovery-v1-corrected/`
(`8d205d7776b13cea...`) and `hybrid-policy-discovery-v2-corrected/`
(`bddd2b9795b02c4e...`). Artefacts that bound a frozen digest remain valid
against the frozen files. The correction does not change
root EVs, policy hashes, or native certificate bytes.

The correction also recomputes weak dominance across all 11 candidates (the
eight intervention subsets and three controls), not only the eight subsets.
It records finite-model EV-equivalence classes separately; these do not imply
behavioral-policy equivalence. Both generations currently contain 28 weak
dominance relations and two finite-model EV-equivalence classes.

## Reproducible v3 attribution generation

The immutable v3 output directories add policy-dependent per-node/per-combo
reach and intervention-level EV attribution while preserving the original v1
and registry-v2 result directories:

- `results/hybrid-policy-discovery-v3/` — historical eight-model family,
  64 native certificates.
- `results/hybrid-policy-discovery-v3-registry-v2/` — registry-v2 nine-model
  family, 72 native certificates.

Every certificate is certified. The maximum absolute Python/native root-EV
difference is `7.105427357601002e-15` chips in each family. Candidate root-EV
matrices in v3 are exactly equal to their corresponding v1/v2 matrices; v3 is
an evidence-format and provenance correction, not a new experiment. The v3
matrix SHA-256 values are `f3a30be31fa269f15d42d85141e8c00e123b8ac6640dfa1359fc6f697f71cb2e`
and `7b1b2b13d6cd2bf9d2f10a59968a5feb8090a9ba7a40e1da6a049ecc9d488126`,
respectively.

For each active intervention, the JSON provenance records its hero seat, node,
ordered combo index and hand, normalized compatible-joint-prior reach under
each candidate/opponent pair, and an exact zero-reach flag. The marginal root
EV delta compares that candidate with the same subset after reverting only
that intervention and leaving other edits fixed. Marginal deltas are not
additive when interventions interact. The dedicated
`hybrid-policy-intervention-attribution.csv` and Markdown table expose the same
measurements. The legacy `candidate_coverage` field remains the number of
serialized decision rows and is explicitly labeled as distinct from realized
reach or eligible-hand mass.

Native certificates retain the native payload and receive root-relative paths.
Profiles are staged under the stable
`build/hybrid-certification-inputs-v1/` path after their bytes are checked
against the source matrix, so certificate bytes do not depend on the selected
artifact output directory. Certificate file hashes therefore cover the exact
native JSON bytes, including those stable input references.
The certifier rejects missing, stale, extra or hash-mismatched combined
profiles, and verifies policy, tree, ordered-range and EV identities against
the source matrix. Its canonical source-matrix digest excludes its own native
certificate ledger and derived delta/dominance fields; repeated certification
produces the same digest and certificate rows.

The experiment is retrospective and in-sample. It does not estimate
population opponent frequencies, profitability, or transfer to another tree.
The three decision labels are tied to the declared fixture and do not define a
prospective semantic transfer rule.

## Reproduction

From a clean checkout with the canonical registry matrix files present, add a
new v3 generation without rewriting the preserved v1/v2 directories:

```sh
cmake --preset release
cmake --build --preset release --target pe-plo4-certify -j 8
python3 research/strategy_generalization/run_hybrid_policy_discovery.py \
  --registry-v2-dir research/strategy_generalization/results/registry-ev-matrix-v2 \
  --output-root research/strategy_generalization/results \
  --native-executable build/release/tools/pe-plo4-certify \
  --generation v3
python3 -m pytest -q tests/test_hybrid_policy_discovery.py \
  tests/test_certify_hybrid_policy_discovery.py
```

The runner writes into `hybrid-policy-discovery-v3` and
`hybrid-policy-discovery-v3-registry-v2`. It regenerates complete hero policies
and combined profiles, recomputes fixed-policy EVs with compatible-hand
traversal, certifies each hybrid/model pair natively, and checks root EVs,
policy hashes, tree identity, ordered ranges and source-matrix lineage. V1/v2
are frozen: no runner mode rewrites them.

The derived delta reports of v1 and v2 are published as separate generations,
`hybrid-policy-discovery-v1-corrected` and `hybrid-policy-discovery-v2-corrected`.
To regenerate them from their EV matrices and certificates, without rerunning
native certificates:

```sh
python3 research/strategy_generalization/certify_hybrid_policy_discovery.py \
  --artifact-dir research/strategy_generalization/results/hybrid-policy-discovery-v1-corrected \
  --report-only
python3 research/strategy_generalization/certify_hybrid_policy_discovery.py \
  --artifact-dir research/strategy_generalization/results/hybrid-policy-discovery-v2-corrected \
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

## Registry-synchronized v4 generation

After synchronizing this branch with the current registry-matrix source, v4
records the exact `registry-ev-matrix-v2/matrix-report.json` digest and writes
new immutable directories `hybrid-policy-discovery-v4/` and
`hybrid-policy-discovery-v4-registry-v2/`. The v1, v2, and v3 directories stay
unchanged. Reproduce v4 with:

```sh
python3 research/strategy_generalization/run_hybrid_policy_discovery.py \
  --registry-v2-dir research/strategy_generalization/results/registry-ev-matrix-v2 \
  --output-root research/strategy_generalization/results \
  --native-executable build/release/tools/pe-plo4-certify \
  --generation v4
```

The certifier accepts only the release or economic build at the documented
repository-relative path. It checks the executable SHA-256 before and after each
invocation, uses separate arguments with shell execution disabled, and rejects
failed invocations. The digest detects changes during the run and does not
authenticate the build's provenance. Native results must also match the
declared tree, ordered ranges, policy and hero EV. For this rake-free fixture,
the two seat values must sum to the root pot.
