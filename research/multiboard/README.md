# Shared-deck multi-board reference

This bounded reference covers ordered joint dealing and integer high-only
pot allocation. Private cards include folded seats. Dead cards and already
exposed boards are removed from the same deck. Draw slots preserve order and
are enumerated without replacement. The maximum supported enumeration budget
is one million joint deals.

The caller supplies pot slices, eligibility and winner sets for each board.
Board shares are equal, with extra chips assigned in board index order. Tied
winners receive odd chips clockwise starting left of the button. A sole
eligible seat receives its uncontested slice. Callers must derive side pots,
refund uncalled bets and evaluate hands under the applicable game rules.
The reference does not implement a betting tree, Hi/Lo, or solver ports.

Run the reduced-deck example and tests from the repository root.

```sh
python3 research/multiboard/settlement.py research/multiboard/fixture-v1.json
python3 research/multiboard/test_settlement.py
```

The fixture's winner sets are supplied explicitly. Its output verifies
allocation arithmetic and joint deal counts, with no poker hand-strength or
equilibrium claim. Simultaneous boards share the deck and remain distinct
from sequential run-it-twice equity.
