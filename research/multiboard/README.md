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
The settlement primitive does not implement a betting tree, Hi/Lo, or solver ports.

Run the reduced-deck example and tests from the repository root.

```sh
python3 research/multiboard/settlement.py research/multiboard/fixture-v1.json
python3 research/multiboard/test_settlement.py
```

The fixture's winner sets are supplied explicitly. Its output verifies
allocation arithmetic and joint deal counts, with no poker hand-strength or
equilibrium claim. Simultaneous boards share the deck and remain distinct
from sequential run-it-twice equity.

## High-only showdown and restricted actions

The showdown reference evaluates two complete boards for NLHE or PLO4,
including exactly two private cards and three board cards in PLO4. It derives
side pots from integer contributions, excludes folded seats from eligibility,
refunds uncalled excess and checks conservation. All private cards remain
blocked. The six-player fixture demonstrates PLO4 settlement.

The restricted-action reference lists check or fold and an all-in when legal
under the supplied NL, PL or FL limit and raise rights. Pot includes committed
bets, and the PL maximum payment is pot plus twice the amount to call. The
five-player fixture contains independent decisions. Raise reopening and
fixed-limit caps must be supplied by the caller through `can_raise`.

`bomb_pot_start` initializes a postflop-only hand with a capped ante, no blinds,
and clockwise action from the seat left of the button. All-in seats remain
eligible for showdown. Betting is skipped when fewer than two seats retain
chips. This initializer does not advance later betting rounds.

```sh
python3 research/multiboard/showdown.py research/multiboard/six-player-plo4-v1.json
python3 research/multiboard/restricted_actions.py research/multiboard/five-player-restricted-v1.json
python3 -m unittest discover -s research/multiboard -p 'test_*.py'
```

These are bounded reference operations. Betting transitions, Hi/Lo, and
integration with solver ports remain unsupported.
No equilibrium or full bomb-pot game-tree claim is made.
