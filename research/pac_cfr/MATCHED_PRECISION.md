# Matched-quality CPU experiment

The later [checkpoint-sampled storage experiment](SAMPLED_STORAGE.md)
adds a sampled high-water measurement with its limitations.

The [matrix](../../benchmarks/baseline/pe_plo4_pac_cfr_matched_matrix.json.gz)
compares F64, fixed16 and adaptive storage on three PLO4 river boards,
two algorithms, three solver seed labels and targets of 500 and 250 mbb/game.
The range generator uses one fixed range pair per board. Seeds 11, 23 and
37 therefore repeat the same game and do not provide independent range
samples. Full-vector solves may also be deterministic across those labels.
The [summary](matched_summary.json) includes only valid paired cells.
The independent CPU FP64 best response and the matrix parity gate
exclude failed or unreached targets from ranking.
The summary also checks the underlying per-run exact certificates, game
identities, target attainment and reference parity. It rejects contradictory
eligibility flags or certificate summaries rather than ranking those cells.

Adaptive storage passed 24 matched cells across eight groups. The
median end-to-end speed ratios by group ranged from 0.819x to 0.937x.
Final solver-managed storage was about 88% larger than F64, and peak RSS
was about 1.9% to 4.0% larger. The 25% memory reduction or 20% time
improvement target was not demonstrated. Managed storage is measured
at the final checkpoint and does not establish peak managed memory.
Fixed16 had no valid paired cells under the declared parity tolerance
or target horizon. Its raw results and rejection reasons remain in the
matrix. Each cell has one timing repetition. The solver seed labels provide
repeated timings on fixed ranges, with no independent range coverage.

```sh
python3 benchmarks/solver/plo4_time_to_target.py --matrix \
  --solver build/local/tools/pe-plo4-lane-a \
  --certify build/local/tools/pe-plo4-certify \
  --spot k9_certified,a7_dry,qj_wet --methods cfr_plus,dcfr \
  --combos 512 --seeds 11,23,37 --precisions f64,fixed16,adaptive \
  --backends cpu_ref --simd-kernels scalar --threads 1 \
  --traversals full-vector --targets 500,250 --iterations 200 \
  --interval 20 --warmups 0 --repeats 1 --omit-checkpoints \
  --output build/pac-cfr-matrix.json
python3 research/pac_cfr/summarize_matrix.py build/pac-cfr-matrix.json
python3 -m unittest research.pac_cfr.test_summarize_matrix
```

The native tool sources were unchanged between commits 12b83a6c and
dd373ba9. This experiment evaluates the existing storage policy on
these finite sampled ranges. It does not certify the local error
controller as a global regret or exploitability bound.
