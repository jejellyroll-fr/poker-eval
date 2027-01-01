# Abstraction projections across river boards

The [recorded sweep](../../../benchmarks/baseline/pe_abstraction_multiboard_macos_arm64.json)
uses the native abstraction port and original-game best-response evaluator on
three separate PLO4 river boards

| Board | Cards |
|---|---|
| Monotone | 2c 7c Tc Jc Qc |
| Mixed | 2c 5s 8c Ks Ac |
| Paired | 7c 7s 8c Js Ac |

The 32 weighted hands per seat are generated once from fixed seeds, excluding
the union of board cards. The range includes diamond/heart swaps with
asymmetric weights. Each board has its own trained model and original-game
certificate. The sweep compares identity, suit orbits, and strength policies
with and without the texture filter at four bucket counts and three seeds.

The source policy is a synthetic per-hand action distribution projected into
each seat's buckets. The report measures projection error, original-game
exploitability, model and policy-table bytes, preprocessing, reload and
certificate time. Lower exploitability of a projection does not establish
fidelity to the source policy. Suit-orbit mappings can change asymmetric
policies even when the mapping is labeled lossless.

This sweep does not measure texture merging across boards or the quality of
a trained CFR strategy. It also does not certify PLO5/6. Compare the rows
within each board and retain the original-game scope.

The report validator checks policy IDs and lossiness, model fingerprint format,
finite nonnegative quality measurements, and bucket counts before summarizing.
It rejects invalid records instead of treating them as successful comparisons.

Reproduce after building `pe-abstraction-policy-tradeoff`

```bash
python3 benchmarks/solver/abstraction_multiboard.py \
  --binary /path/to/pe-abstraction-policy-tradeoff --output /path/to/new.json
```
