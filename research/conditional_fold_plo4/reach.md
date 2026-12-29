# Conditional fold constraints with changing reach

Run `python3 -m research.conditional_fold_plo4.reach` and
`python3 -m unittest tests.test_conditional_fold_reach` from the repository root.

The fixture uses the same two ordered boards and private hands as the
conditional-fold oracle. The pot is 10 BB, each seat contributed 5 BB,
and rake is zero. On the flop OOP can pot bet with the opponent folding
half the time, or continue through checked flop and turn. On the river
OOP can lead pot with the opponent calling, or check. The fixed opponent
bets with probabilities 3/4 and 1/4 on the respective boards, and calls
a pot raise. Showdown uses the independent Omaha ranker.

The reference policy uses the supplied 1:4 board weights multiplied by
opponent bet probability. The on-path LP also accounts for the actor's
flop and river choices. Its denominator is the probability of facing
the bet from the root. The fold interval is imposed on the numerator
and denominator together using exact rational sequence flows. A direct
behavioral tree evaluation checks each returned witness.

Without a positive mass floor the maximizing LP chooses a zero-mass
solution and the report abstains. The separate positive-mass experiment
requires at least 1/20 root exposure. It reports attainable minimum and
maximum utility under that additional restriction. Changing the first
board's check frequency to one quarter changes the reference policy's
fold rate from 4/5 to 88/95. The constraint cannot be treated as invariant
under a change in upstream play.

This is a single optimized actor against a fixed opponent. Both actors
changing reach would couple the constraints and is unsupported. Aggregate
constraints cannot be exported as fixed per-combo policies.
