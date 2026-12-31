# Persistent side-game research

This offline prototype implements one synthetic last-unmarked-player rule.
The versioned state contains stable player IDs, ordered seats, public marks and
the hand number. A winner receives a mark. Tied winners all receive marks.
When a new mark leaves exactly one active player unmarked, that player pays
the declared penalty equally to the other active players and all marks reset.
A tie that marks everyone resets without payment. With fewer than two active
players no transfer occurs. Positions rotate left after each hand.

Membership changes take effect before a hand. Departing players lose their
marks and entrants begin unmarked. A membership change alone never triggers
a payment. The model exposes only public session state to the fixed future
policy. Private cards and hidden policy state are outside this prototype.
Other named formats require their own rule configuration and validation.

## Accounting and solver integration

The utility for each player is the chip payoff multiplied by the declared
chip-to-utility conversion plus the side-game transfer in the same utility
unit. Transfers sum to zero. The model uses rational arithmetic until values
are passed to the existing solver v3 callback port. It does not represent
side-game payments as rake.

The adapter builds a current-hand decision and chance tree using the existing
strategic-constraint solver bridge. It enumerates up to eight future hands
under a declared fixed public-state policy and folds their expected utilities
into the current terminal values. It includes the #455 context hash roles,
with synthetic references for artifacts that do not exist in this fixture.
It does not solve a multi-hand equilibrium. Marks remaining at the horizon
have no terminal value. Model uncertainty is unquantified, and exact
enumeration removes sampling error only under the stated assumptions.

## Reproduce

From the repository root

```bash
python3 -m research.persistent_side_games \
  research/persistent_side_games/fixtures/three_player_v1.json
python3 -m unittest tests.test_persistent_side_games
```

With the Python binding built, run the CTest
`test_python_persistent_side_games` for the native solver v3 integration.

The fixture uses three players, a penalty of 10 utility units, and a fixed
future policy that awards the next mark to player 1. Player 0 can take one
chip or mark themselves. The one-hand values are 1 and 0 respectively.
With one future hand the values are 1 and 5 respectively, because marking
player 0 first makes player 2 pay 10 split between players 0 and 1.
The preferred action changes under these assumptions. The result is a
synthetic counterexample, not evidence for live play.

Evaluation limits are eight players, eight future hands, 16 outcomes per
policy call and 100,000 enumerated edges. A budget violation raises an error
without returning a partial value. Memory grows with the bounded recursion
depth and the adapter retains the current-hand tree. Tests cover independent
hand calculations, all three-player mark and winner subsets, entry and exit,
ties, conservation, zero penalties, resource limits and the changed optimum.
Context roles can also be supplied through the fixture's `context_parts` or
the adapter's `context_parts` argument. These declarations are included
alongside the model-derived values. Compatibility is exact, incompatible or
unknown unless an explicit caller-declared mapping binds both identities and
lists every changed role. The built-in winner policy fingerprints its
specification. Other callbacks retain caller-declared provenance.

Reports include action names, exact outcome probabilities and terminal values.
Native conversion rejects values outside the finite double range, including
nonzero values that underflow to zero.
