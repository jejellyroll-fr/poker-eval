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
refusal. For full chance, use the iterative reference instead

```sh
python -m research.node_lock_wave1.plo4_full_cfr --full-deck --iterations 1000 --tolerance 0.01 --output-dir /tmp/plo4-cfr-full
python -m unittest tests.test_plo4_full_cfr -v
```

CFR+ averages realization plans with linear iteration weights. Each
best response is computed by backward traversal of own sequences, with
hidden chance and opponent reach already aggregated in the payoff
gradient. Locked rows use their declared probabilities and receive no
regret updates. The A/B gap is the sum of legal unilateral gains, using
the lock for B. C freezes the B opponent and computes an unrestricted
OOP response. The CLI returns an unsuccessful status if the requested
gap is not reached. Restricted tests compare the backward response and
the iterative result with the LP, and the LP with the separate tree
evaluator. Full chance retains the same bounded hands and betting rules.

The full-chance command above enumerated 6,560 ordered deals and stopped
after 300 iterations in each mode. The A and B legal gaps were approximately
0.007896 and 0.007903 BB. B reached the locked decision with probability
approximately 3.98e-9, so this run does not establish a material upstream
effect. The reported difference in root values is below the gap tolerance.

To exercise a reachable lock, swap the two private ranges in the restricted
turn/river fixture

```sh
python -m research.node_lock_wave1.plo4_full_cfr --swap-seats --iterations 500 --tolerance 0.01 --output-dir /tmp/plo4-cfr-swapped
```

In this fixture B reaches the locked decision with probability about 0.50
and its OOP root value is about 2.50 BB lower than A. The test compares A/B/C
against the independent sequence-form LP. The swapped ranges and restricted
public cards define a different game. `--full-deck` can also be combined with
`--swap-seats`, with its own convergence and reach checks.

The native full-vector traversal also runs A/B/C on this swapped restricted
fixture. Build and run `test_plo4_multistreet_abc` through CTest. A and B
require both admissible unilateral gains to be at most 0.05 BB. C freezes
the B opponent at every decision and requires the OOP gain to be at most
0.05 BB. The independent evaluator checks root values against the LP,
the B path reach, unlocked root updates and the absence of locked regret
updates. This test covers the restricted public cards and no-raise tree.
It also clones a baseline checkpoint, runs a river-only solve without
changing the ancestor, resets the accumulated history, compares a clean
flop re-solve, saves and reloads the result, and checks cancellation without
committing partial updates. The baseline remains unchanged.

## Independent report for native A/B/C

After building `test_plo4_multistreet_abc`, run

```sh
python3 -m research.node_lock_wave1.native_report \
  --native /path/to/build/tests/test_plo4_multistreet_abc \
  --output-dir /tmp/plo4-native-abc-report
```

The output directory must be empty. The native test exports all behavioral
rows, including zero-reach rows. The independent Python game replays these
policies, sums hidden-hand and chance weights before choosing each best
response, and checks root EV, deviation gains and lock-path mass against the
native output. The report includes per-street action frequencies and
conditional EVs, range total variation by street, profile hashes and a fixture
digest. B's OOP admissible gain respects the lock. C freezes B's IP policy
at every information set and reports unrestricted OOP response gains.

The fixture uses the swapped two-by-two private ranges and two turn and river
cards, with no raises. The 0.05 BB tolerance is checked against the independent
best response. The report does not certify full-deck or general PLO4 play.
CTest runs the round trip when a Python interpreter is available.
