# Registry-bound native root EV matrices

This experiment reconstructs immutable opponent policies from registry
parameters, composes each candidate/opponent pair into a complete profile, and
compares independent Python enumeration with the native exact certifier.
Outputs are separate from the historical #707 report and from mixed-minimax
artifacts.

## Supported matrix families

- **v1:** 3 historical hero-seat candidates × 8 registered seat-0 policies =
  24 exact pairs. All hero EVs match the preserved #707 source matrix
  (`c29a958c…`) exactly.
- **v2:** 4 hero-seat candidates × 9 seat-0 policies = 36 exact pairs. The
  candidate set adds registered
  `same_aggregate_different_combo_seat1@v2`; the opponent set adds registered
  `same_aggregate_different_combo_seat0@v2`.

Each pair records both seats’ root EV in chips per hand under the declared
weighted legal private-hand pair distribution. The report binds the full
candidate and opponent policy hashes, seat behavior hashes, registry references
where registered for that seat, tree hash, ordered range hashes, combined
policy hash, native certificate hash, and independent Python values.

## Verification scope

All 60 native certificates passed exact fixed-policy best-response checks.
The maximum absolute difference between native and independent Python root EV
for either seat was `1.4210854715202004e-14` chips. The 24 v1 hero EVs matched
the preserved historical source matrix with maximum delta `0` chips.

The certificate convergence flag describes its exact best-response measurement
only. This experiment makes no claim that the historical solver runs that
produced the candidate profiles converged. These are deterministic fixed-policy
values for the declared tree, board and ordered ranges. Missing or unsupported
cross-generation pairs are not encoded as zero; the v2 matrix contains only
the 36 role-compatible registered combinations described above.

## Reproduction

```sh
cmake --preset release -B build-economic
cmake --build build-economic --target pe-plo4-certify -j 8
python3 research/strategy_generalization/run_registry_ev_matrix.py \
  --certifier build-economic/tools/pe-plo4-certify \
  --output-root build-economic/registry-reproduction
pytest -q tests/test_registry_ev_matrix.py
```

Machine-readable reports and dependency manifests are in
`results/registry-ev-matrix-v1/` and `results/registry-ev-matrix-v2/`.
Those directories remain unchanged. The new
`results/registry-ev-matrix-validated-20261226/` generation validates each
native certificate against the shared certificate contract, the composed
profile, board, ordered ranges and the independently enumerated root EVs.
It additionally records the shared validator's SHA-256. All 60 root EV pairs
match the preserved generation, with maximum Python/native difference
`1.4210854715202004e-14` chips. The original generator's SHA-256 is
`3ecd99eddc0fe33364a42ef75ae29d1c9bcf51017828e659f89099a4995f609b`;
its source is recoverable from commit
`b3cea30d391dd110698a85742073a7c5502655ce` at
`research/strategy_generalization/run_registry_ev_matrix.py`.
The original generation is not evidence that the shared validator ran.
The generator refuses to write into the historical results root.
The separate `registry-ev-matrix-validated-20261226-r2/` generation uses
the updated shared certificate contract. The first validated generation
remains unchanged. The reports bind the contract SHA, so the two generations
have different producer identities even though their root EVs agree. Tests
validate both generations against the independent oracle and current contract.
Generation requires a fresh output directory.

The earlier generated evidence, produced with matrix generator SHA-256
`ed9b4829672ee0fbcd51024077048dbaf264fba21468634d687da1d7e62c8d0d`, is
preserved under `results/registry-ev-matrix-v1-prior-generator-20261222/` and
`results/registry-ev-matrix-v2-prior-generator-20261222/`.
The exact historical source copy used for v1 comparisons is stored as
`results/opponent-robustness-v1-historical-c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8.json`.

`--output-root` may point outside the checkout. Reports then record the
resolved absolute output-root and artifact paths; in-checkout outputs remain
checkout-relative. The source inputs and certifier must still be under the
checkout's permitted build roots. Native certifier arguments use paths
relative to the certifier working directory so the native certificate does not
embed the checkout root. For byte-for-byte regeneration comparisons across
isolated checkouts, use the same external output-root path and the same build
directory layout; otherwise the manifest accurately records the different
output path.

## Reference profile caveat

`target_solver`, and the opponent models built from it (`target_solver_seat*`,
`solver_passive_p_*`), are the frozen output of the native PLO4 river solver for
`plo4-solver-two-raise-1`. Its certified NashConv is 11.98 chips in a 52-chip
pot: it is not an equilibrium. The native certificates measure exact best
responses; their `guarantee: nash` and `converged` fields do not mean that this
profile converged. Comparisons with it describe that frozen profile only and
support no equilibrium, GTO or solver-quality claim.
