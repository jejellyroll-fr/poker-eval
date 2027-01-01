# Swapped private ranges in native multi-size lock test

The native test now repeats A/B/C with the two private ranges exchanged
between positions. The public tree retains half-pot and pot bets and at most
one legal pot raise per street. The two turn and two river cards are the same
restricted ordered runouts as in the original fixture. Three private pairs
are compatible, producing 12 ordered deals. The lock remains on OOP after
five checks and an IP pot bet on turn 2d, with fold probabilities 0.8 and 0.2
in the new OOP hand order.

The independent sequence-form LP and state-tree evaluator give 5 BB for
both A and B. The native run checks both values within 0.021 BB and checks
the admissible gains. Its selected B profile reaches the lock with probability
about 0.000101, versus about 0.16635 in the original multi-size fixture.
The low reach is specific to the selected profile. C freezes the B opponent
at every decision and checks the legal Hero response. The opponent's
unrestricted deviation gain in C is not a convergence criterion.

The fixture digest is `92098952bf8c6441`. Run

```sh
OPENBLAS_NUM_THREADS=1 python3 -m unittest tests.test_plo4_native_blockers_reference
ctest --test-dir /path/to/build -R '^test_plo4_river_raise_native$' --output-on-failure
```

This test covers the full-vector RAM backend and restricted public cards.
It does not certify full-deck native traversal or other backends.
