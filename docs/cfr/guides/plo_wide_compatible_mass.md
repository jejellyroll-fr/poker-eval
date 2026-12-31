# Wide Omaha compatible reach

Issue #285, with the execution decision recorded for #627.

The opt-in HU operator `pe_blockers_compatible_sum_wide` sums each action's
opponent reach over hands compatible with a hero and the board. It reuses the
terminal sweep's subset index, with a separate allocation limit and a caller
budget. Four to six hole cards are supported. Near cancellation, it recomputes
the affected row with compensated direct legal-pair enumeration. The caller
can explicitly select `pe_blockers_compatible_sum_pairwise` if the table
exceeds its budget. Invalid widths, masks and nonfinite or negative reaches
are rejected. This operator is not selected by the production solver.

## Measurements

Apple M5 arm64, 16 GiB RAM, Release build, one run per row. The deterministic
fixture draws hands from the 47 cards outside a fixed five-card board, with
zero and skewed action weights. Ranges may contain duplicate hands. CPU seconds
include allocation and index construction for the wide call. Query time
includes any fallback. Pairwise time uses the independent compensated oracle.
RSS is the process high-water mark from macOS `time -l`, including fixture
arrays and both algorithms. Compatible pairs count legal pairs regardless of
weight. Results are illustrative, not end-to-end solve timings.

| Variant | Hands per side | Compatible pairs | Index MiB | Build s | Query s | Wide total s | Pairwise s | Peak RSS MiB | Max abs error |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| PLO5 | 512 | 145,252 | 0.5 | 0.000313 | 0.000326 | 0.000650 | 0.000836 | 6.9 | 6.25e-13 |
| PLO5 | 2,000 | 2,218,412 | 2.0 | 0.000968 | 0.000678 | 0.001681 | 0.012855 | 8.5 | 4.21e-12 |
| PLO5 | 10,000 | 55,461,873 | 16.0 | 0.008891 | 0.007860 | 0.016921 | 0.305090 | 22.8 | 3e-11 |
| PLO5 | 25,000 | 346,609,150 | 32.0 | 0.018236 | 0.020122 | 0.038709 | 1.895743 | 39.2 | 1.33e-10 |
| PLO5 | 40,000 | 887,301,263 | 64.0 | 0.026263 | 0.024807 | 0.051386 | 4.846064 | 71.6 | 3.78e-10 |
| PLO6 | 512 | 109,345 | 1.0 | 0.000386 | 0.000742 | 0.001182 | 0.000778 | 7.4 | 3.98e-13 |
| PLO6 | 2,000 | 1,674,547 | 4.0 | 0.001525 | 0.001452 | 0.003002 | 0.009856 | 10.5 | 2.96e-12 |
| PLO6 | 10,000 | 41,880,469 | 32.0 | 0.014689 | 0.014826 | 0.029691 | 0.278324 | 38.8 | 2.91e-11 |
| PLO6 | 25,000 | 261,740,948 | 64.0 | 0.043709 | 0.041581 | 0.085610 | 1.742196 | 71.2 | 3.13e-10 |
| PLO6 | 40,000 | 670,000,642 | 128.0 | 0.049378 | 0.052515 | 0.102438 | 4.450236 | 135.7 | 1.46e-10 |

No benchmark row required a pairwise fallback. The unit test separately checks
a near-cancellation fallback, asymmetric ranges, duplicates, dead cards,
zero mass, action partitioning and budget rejection.

## Decision and limits

For PLO5 and PLO6, the measured sparse reach operator is a candidate for
further integration at 2,000–40,000 hands per side on this host. At 512,
PLO6 was slower than direct enumeration. Choose direct enumeration for small
ranges or when the budget rejects the table. These are single-run results and
do not establish a universal crossover.

The conservative table bound is the next power of two above twice
`opponent_hands * (2^holes - 1)` slots, each 16 bytes on the measured host.
At 40,000 hands the table is 64 MiB for PLO5 and 128 MiB for PLO6.
For a hypothetical two-player, three-action dense strategy plus one reach and
one BR value per hand, the numeric vectors alone require
`2 * hands * (3 + 1 + 1) * sizeof(double)` bytes, or about 3.05 MiB at
40,000. Masks, tree nodes, allocator overhead and solver-specific buffers are
additional. This is a storage model, not measured solve memory.

No full-range PLO5/6 or multiway solve is authorized by these measurements.
The maximum supported table capacity is 2^24 slots and larger requests return
a budget error. A full-range request exceeds that bound. Independent
frozen-policy BR certification, regret integration, and end-to-end solve and
verify measurements remain required before a solver can claim exact wide-hand
certification. The GPU decision remains governed by the existing phase C gate.

## Reproduce

Build the Release test target `test_wide_blockers`, then run

```sh
ctest --test-dir BUILD -R '^(test_wide_blockers|test_wide_sweep|test_plo4_certification)$' --output-on-failure
for holes in 5 6; do
  for size in 512 2000 10000 25000 40000; do
    /usr/bin/time -l BUILD/tests/test_wide_blockers --bench "$holes" "$size"
  done
done
```

The benchmark prints JSON to stdout and fails if the oracle tolerance is
exceeded. The `time -l` option is specific to macOS.
