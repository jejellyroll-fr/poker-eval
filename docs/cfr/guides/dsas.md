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

This module returns compatible mass only. It does not aggregate showdown
ranks, wins, ties, fold masks, side pots, or terminal utility and is not wired
into traversal. Independent win/tie and payoff accounting, measured
crossover/memory behavior, and PLO4/5/6
benchmarks remain required before payoff integration or any speedup claim.
