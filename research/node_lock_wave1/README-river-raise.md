# PLO4 river raise reference

Run the bounded sequence-form experiment with

```sh
python3 -m unittest tests.test_plo4_river_raise -v
python3 -m research.node_lock_wave1.plo4_river_raise --output-dir /tmp/plo4-river-raise
```

NumPy and SciPy with HiGHS are required. The report includes a fixture
digest, both unilateral gains, the locked path mass, street decisions and
range drift. A failed LP or a residual above 1e-8 is refused. The output
directory must not already contain report.json.

The fixture uses the swapped two-hand ranges from the native control,
flop Ks 9d 6d, turns 2d/2s and rivers 3d/3s. The 16 ordered deals have
equal probability. OOP acts first on each street. The pot is 10 BB,
each stack has 100 BB behind, each player has contributed 5 BB, and rake
is zero. Values are net BB from that common baseline. Omaha showdowns
use exactly two hole cards and three board cards.

Check and pot bet are available when legal, with fold and call facing a
bet. The river also permits one legal pot raise. Earlier raises, other
bet sizes, and all-in sizes that the pot-bet abstraction does not offer
are excluded. A raise costs the call plus the pot after calling, must
meet the minimum raise and fit the remaining stack. The locked row is
OOP facing an IP pot bet after five checks on turn 2d. Its fold
probabilities are 0.8 and 0.2 by hand, with zero raise probability.

A is unrestricted within this tree. B fixes the row and solves both
players. C allows OOP to respond freely to the B IP strategy frozen at
every decision. The measured A/B root values are -5 and -7.5 BB and C
is -5 BB. The B locked path has mass 0.5. These values apply to the
restricted game and its float64 LP tolerance. This experiment does not
certify native raise traversal, full-deck play, or other backends.

The LP values and unilateral responses are checked by a separate traversal
of betting states and hidden deals. It uses the PLO4 showdown oracle and
does not use the sequence matrices or LP response routines. With details
enabled, the report also evaluates the turn after two checks, conditional
on each public turn card. Tests cover uniform 55% and 80% folds, the
hand-dependent lock, a tied showdown, an unreachable lock with unchanged
value, and deliberately corrupted payoff and replay results.

Each invocation constructs a fresh game and solves a static LP. Flop
re-solving with persistent regrets or averages, checkpoint save and reload,
cancellation, and changes to a saved ancestor are outside this experiment.
No native lock lifecycle or native raise traversal is certified here.

To allow one legal pot raise on each street, use a separate output directory.

```sh
python3 -m research.node_lock_wave1.plo4_river_raise --all-street-raises --output-dir /tmp/plo4-all-street-raises
```

This variant has a separate schema and fixture digest. It still excludes
other bet sizes and short all-ins. The restricted A/B/C root values are
-5, -7.5 and -5 BB, with B path mass 0.5.
