# Full-deck response control

Run the bounded PLO4 control from the repository root.

```sh
python3 -m research.node_lock_wave1.plo4_full_response --output-dir /tmp/plo4-response
python3 -m unittest discover -s tests -p test_plo4_full_response.py -v
```

The fixture uses the same flop and two disjoint hands per player as the
fixed-profile full-chance oracle. All 6,560 legal ordered private-hand,
turn and river combinations are enumerated. Public cards are revealed
only at their street. The betting tree permits check or pot bet, then
fold or call, without raises. Pot and sunk contributions are 10 and 5 BB
respectively, with 130 BB behind per player and no rake. The lock applies to OOP after five checks and
an IP pot bet on turn 2d, with fold probabilities 0.8 and 0.2 by hand.

The response calculation aggregates values over hidden hands and future
cards before selecting an action for each information set. Counterfactual
weights include chance and the frozen opponent's actions. The responder's
own free actions do not reduce these weights. Locked actions retain their
declared probabilities. Selected responses are replayed as frozen policies
and checked against their computed values.

The report gives fixed-profile values, unilateral gains, the admissible
OOP gain with the lock, target reach, root action values and information-set
counts. The arithmetic uses floating point with a 1e-8 BB tolerance.
Restricted-card controls are checked against independent rational
best-response values. The full-deck fixed profile and target reach are
checked against the separate rational oracle.

This is a best response within the declared finite betting and private-hand
game against a fixed opponent. It is not a full-range equilibrium, a
production solver certificate or a replacement for the A/B/C equilibrium
experiment. The report explicitly leaves equilibrium certification false.
