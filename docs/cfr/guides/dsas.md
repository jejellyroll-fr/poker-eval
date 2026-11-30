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
`long double`, then convert to `double`; a non-finite or negative final mass
fails closed and leaves outputs untouched. The formula is exact over real
arithmetic; the implementation is finite precision and no tolerance or
performance claim is implied.

This module returns compatible mass only. It does not aggregate showdown
ranks, wins, ties, fold masks, side pots, or terminal utility and is not wired
into traversal. Exhaustive triple-oracle and metamorphic comparisons, tie and
payoff accounting, measured crossover/memory behavior, and PLO4/5/6
benchmarks remain required before payoff integration or any speedup claim.
