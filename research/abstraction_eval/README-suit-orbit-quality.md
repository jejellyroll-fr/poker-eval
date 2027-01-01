# Suit-orbit quality on a bounded PLO river

The [recorded cases](suit_orbit_quality_results.json) use a board fixed by
the diamond/heart swap and weighted private ranges closed under that same
swap. Each seat's four hands form two orbits. The experiment checks the
joint deal probabilities and showdown outcomes under the global swap,
solves the quotient game by linear programming, and enumerates original
pure responses against the lifted policy. A non-equilibrium symmetric
profile also checks both players' deviation gains.

For a symmetric opponent, averaging an original best response over the
two suit permutations gives a symmetric response with the same value.
The check applies to this declared finite game and invariant policies.
It does not certify arbitrary asymmetric ranges or boards. A missing orbit
member or unequal weight is rejected.

Run with NumPy and SciPy installed, using a fresh output path.

```sh
OPENBLAS_NUM_THREADS=1 python3 -m research.abstraction_eval.suit_orbit_quality \
  --output /tmp/suit-orbit-quality.json
OPENBLAS_NUM_THREADS=1 python3 -m unittest research.abstraction_eval.test_suit_orbit_quality
```

All three PLO4/5/6 lifted equilibria have original NashConv below 1e-8 BB.
The experiment uses a single pot-sized bet, no raises and zero rake.
