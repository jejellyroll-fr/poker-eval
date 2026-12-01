# Sparse disjoint-set algebra prototype

Issue #358, first operator tranche: `pe_dsas.h` computes weighted legal
three-player compatible mass for each hero hand against two opponent ranges.
It accepts only private-card masks over the 52-card deck, a fixed private-hand
size from 2 through 6, and board/dead cards that are disjoint from all ranges.
The output for hero `h` includes its range weight and sums the product of both
opponent weights over legal triples. A zero mass is a valid result.

The derivation uses subset moments `G_R(U) = sum_{x superset U} w(x)` for
each opponent range `R`. For fixed hero hand `H`, inclusion-exclusion gives

```text
F_R(U; H) = sum_{T subset H} (-1)^|T| G_R(U union T)
M(H)     = sum_U (-1)^|U| F_B(U; H) F_C(U; H)
```

The first identity removes hands blocked by `H`; the second removes cards
shared by the two opponents. Summing only subset masks present in both sparse
moment tables avoids a dense transform over the 52-card universe and avoids
enumerating opponent hand pairs. Work over all hero hands depends on the
distinct subset support of one opponent table, then the masks shared by both
tables. Hash lookups are expected constant time at the configured load factor;
worst-case collision behavior is not claimed away.

Both insertion expansion and hero moment lookups have caller-supplied hard
caps. The report returns insertion count, common moment count, actual hero
lookups, and table bytes. Moment accumulation and inclusion-exclusion use
`long double`, then convert to `double`. For each hero, `sum_abs_terms` is the
sum of the absolute products of its two disjoint opponent moments over common
subset masks. The scale-aware roundoff threshold is not a payoff certificate;
a negative residue no larger than
`64 * LDBL_EPSILON * (1 + sum_abs_terms) * (1 + 2^k)` is clamped to zero;
larger negative or non-finite masses fail closed and leave outputs untouched.
The formula is exact over real arithmetic; the implementation is finite
precision and no performance claim is implied.

`test_pe_dsas` is an independent O(H*B*C) oracle: it enumerates every hero,
opponent-B and opponent-C triple directly, and compares each hero's weighted
mass for hand sizes 2 through 6. The fixtures include non-dyadic reaches,
at least one legal positive-weight triple at every width, opponent-seat
permutation, zero-weight heroes, and a case where the opponents collide and no
legal triple exists. This validates compatible mass only.

`pe_dsas_three_player_high_payoff` adds rank-conditioned high-only accounting
on top of the same mass operator. For each hero it computes compatible deal
mass, sole-win mass, mass where the hero ties for best, gross pot-share mass,
and net payoff mass after subtracting the hero's committed investment. Opponent
ranges are partitioned by rank into weaker and equal hands; four sparse-mass
queries recover sole wins and two-way/three-way tie shares, alongside one
compatible-mass query per hero. Its insertion
and lookup caps are cumulative across hero hands and rank partitions. The
operator does not include low hands, side pots, rake, or more than three
players, and is not wired into traversal.

`test_pe_dsas` now compares the rank-conditioned outputs against an independent
direct triple oracle for 2- through 6-card hands, including opponent collisions,
sole wins, two-way and three-way ties, non-dyadic weights, seat permutation and
transactional cap refusal. This establishes small-input correctness only.
Measured crossover/memory behavior and the proposed scaling advantage remain
unverified before production integration or any speedup claim.

## Payoff crossover probe

The focused probe compares the rank-conditioned API with both a double
precision direct triple walk (timed baseline) and an independent long-double
triple oracle (correctness reference). It generates deterministic, unique
weighted ranges with blockers across seats, ties, and non-dyadic weights. The
matrix covers PLO4/5/6 at 16, 32, 64, 128 and 256 hands per seat for both
random sparse ranges and dense, high-overlap supports drawn from a small card
pool. The dense cases use equal ordered supports across seats, positive
non-dyadic weights and repeated strength values. Each row reports subset
insertions, common subset moments, hero queries, peak moment-table bytes and
scale-normalized oracle error. A least-squares log-log exponent for DSAS
runtime over the five range sizes follows each series.

Rank grouping is retained as an explicit benchmark experiment. It sorts
positive-weight hero indices by strength in `O(H log H)` and reuses moment
passes within equal-strength groups. It is disabled by default; enable it only
for a measurement build with `-DPE_DSAS_EXPERIMENTAL_RANK_GROUPING=ON`. The
normal solver build uses one independent pass per hero. Example measurement
build:

```sh
cmake -S . -B build-dsas-bench \
  -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_TESTS=ON \
  -DBUILD_EXAMPLES=OFF \
  -DBUILD_BINDINGS=OFF \
  -DBUILD_GPU=OFF \
  -DENABLE_OPENMP=OFF \
  -DPE_DSAS_EXPERIMENTAL_RANK_GROUPING=ON \
  -DPE_BUILD_DSAS_MICROBENCHMARK=ON
cmake --build build-dsas-bench --target pe_dsas_microbenchmark test_pe_dsas -j 4
ctest --test-dir build-dsas-bench -R '^test_pe_dsas$' --output-on-failure
build-dsas-bench/tests/pe_dsas_microbenchmark
```

To run one larger random sparse case, pass the private-card count and range
size, for example `build-dsas-bench/tests/pe_dsas_microbenchmark 4 1024`. Each
timing is the median of five process CPU measurements and includes DSAS table
construction and rank filtering. The normalized error uses `1 + |oracle
field|` except net payoff, which uses `1 + |gross share| + |invested cost|`.
The probe gates at `1e-12` for random sparse supports and `5e-12` for dense
overlap supports, and always prints the measured error.
`peak_table_bytes` is the maximum moment-table allocation in one partition,
excluding caller ranges and outputs.

The machine-specific run in
`benchmarks/baseline/pe_dsas_payoff_microbenchmark_macos_arm64.csv` used an
Apple Silicon MacBook Pro (Mac17,2, 10 cores), AppleClang 17, Release, with no
other benchmark process running. The sparse candidate measurements at 512
hands were 1.36x for PLO4, 0.24x for PLO5 and 0.03x for PLO6; at 1,024 hands,
PLO4 measured 3.68x. The dense overlap probe at 256 hands measured:

| Hand size | Direct triple | DSAS | Speedup | DSAS scaling exponent |
| --- | ---: | ---: | ---: | ---: |
| PLO4 | 0.000231 s | 0.020573 s | 0.0112x | 1.68 |
| PLO5 | 0.000016 s | 0.071296 s | 0.00023x | 1.59 |
| PLO6 | 0.000017 s | 0.262577 s | 0.000063x | 1.58 |

The dense fixture concentrates hands in a 13–15-card pool, so the direct walk
quickly rejects overlapping triples. DSAS still performs the measured moment
queries, which makes these intentionally adversarial counterexamples for this
workload. The sparse results also miss the PLO5/PLO6 speedup gate. Rank
grouping stays opt-in, disabled in normal builds; these results are a negative
go/no-go for promoting it. The tests verify payoff accounting, while this
report does not establish full-range memory behavior. Keep #358 open and do
not route traversal through this operator on this evidence.
