# Bounded full-chance A/B/C reference

Run the restricted regression with

```sh
python -m unittest tests.test_plo4_full_modes -v
python -m research.node_lock_wave1.plo4_full_modes --output-dir /tmp/plo4-restricted
```

For all legal ordered turn/river cards, run

```sh
python -m research.node_lock_wave1.plo4_full_modes --full-deck --output-dir /tmp/plo4-full
```

The LP requires NumPy and SciPy with HiGHS. The output directory must not
contain a report. `--details` includes reachable information sets and can
produce a large file. The default CLI uses the restricted turn and river
subsets from `plo4_modes`. Full chance enumerates 4 disjoint hand pairs with
41 × 40 ordered runouts per pair. Chance is uniform over pairs and then over
legal cards at each street. Positions, hands, flop, and the fixture digest
are recorded in the report.

The tree permits check, pot bet capped by effective stack, fold and call.
There are no raises. Each player starts with 130 BB behind, the pot is
10 BB, rake is zero, and utilities are net BB after equal 5 BB sunk
contributions. Showdown uses exactly two hole cards and three board cards.
The lock applies to OOP facing an IP pot bet after five checks with turn
2d. Its fold probability is 0.8 or 0.2 by OOP hand.

A solves the unrestricted abstract game. B fixes the specified OOP rows
and re-solves both seats. C computes an unrestricted legal OOP response to
the B opponent, frozen throughout the tree. The report separates admissible
and unrestricted deviation gains, path probability, street decisions and
range drift. A/B LP gaps and flow and valuation residuals are checked at
1e-8. C has no equilibrium gap. The LP uses float64 arithmetic and HiGHS
interior point with a 180-second limit per solve. A failed or timed-out
solve is refused. This is a
bounded research reference and does not certify the production traversal,
general PLO4, raise rights or a native full-deck solve.

The initial full-deck run reached the HiGHS time limit and returned a
refusal. The full-deck equilibrium remains unverified. The restricted tests
exercise the same LP and compare fixed-profile values and legal responses
against the separate tree evaluator.
