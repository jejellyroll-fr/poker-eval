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

The joint prior normalizes the supplied board and private-hand row weights
once across all rows. The reference policy uses the resulting 1:4 board weights
multiplied by opponent bet probability. The on-path LP also accounts for the actor's
flop and river choices. Its denominator is the probability of facing
the bet from the root. The fold interval is imposed on the numerator
and denominator together using exact rational sequence flows. A direct
behavioral tree evaluation checks each returned witness.

The v2 report corrects an earlier implementation that normalized separately
within each hand and assigned equal board probabilities. For example, when
the actor always reaches and checks, the facing masses are 3/20 and 1/5.
Folding only on the first board gives a conditional fold rate of 3/7.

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
## Independent pure-policy envelope

Run `python3 -m research.conditional_fold_plo4.pure_reach_oracle` and
`python3 -m unittest tests.test_conditional_fold_pure_reach`.

The v2 audit enumerates deterministic policies per private hand and combines
their value, facing mass and fold mass. The convex hull of these outcomes
contains all behavioral realization plans for this one-actor perfect-recall
fixture. A fold interval imposes linear inequalities on the two masses.
An optimum of the closed relaxation occurs at a pure outcome or at the
intersection of a segment between two outcomes and a binding boundary.
The independent envelope checks the sequence LP's objective for both
maximization and minimization.

For a positive minimum facing mass the v3 envelope also checks intersections
of the mass floor with each fold boundary. These vertices can mix three pure
outcomes. At identical facing and fold masses, only the best utility for the
requested direction is needed. The audit compares both extrema and reports
infeasible floors explicitly.

Zero facing mass satisfies the linear inequalities but has no defined fold
rate. The solver reports abstention and the closed-relaxation value in that
case. The bound does not certify an attainable positive-mass optimum.
