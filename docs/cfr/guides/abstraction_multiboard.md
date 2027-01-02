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

## Shared texture keys

The [cross-board experiment](../../../benchmarks/baseline/pe_abstraction_cross_board_texture_macos_arm64.json)
uses four boards with equal prior weight, including two distinct boards that
share a native medium texture ID. A synthetic reference policy depends on the
board. The projection averages action probabilities across boards sharing that
ID, with private cards and information set kept exact. Each projected policy
is evaluated by the exact original-game PLO4 river best response on its own
board. The report includes projection error and both exploitabilities in chips
per hand. A lower projected exploitability does not imply a faithful projection.

```bash
cmake --build build --target pe-abstraction-policy-tradeoff
python3 -m benchmarks.solver.abstraction_cross_board_texture \
  --binary build/tools/pe-abstraction-policy-tradeoff --output /tmp/texture.json
PE_TEXTURE_BINARY=build/tools/pe-abstraction-policy-tradeoff \
  python3 -m unittest benchmarks.solver.test_abstraction_cross_board_texture
```

The recorded fixture reduces 512 probability rows to 384, excluding key and
model overhead. Its merged boards each have a maximum probability error of
0.35. This isolates board texture merging with exact private identities. It
does not measure strength bucketing across boards, trained strategy quality,
or full-range memory. Independently trained per-board bucket numbers are not
assumed to identify the same strength class.
