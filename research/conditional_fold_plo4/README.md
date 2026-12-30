# Conditional fold oracle

Run `python3 -m research.conditional_fold_plo4.oracle` from the repository root.
The output contains the fixture digest, exact rational values and strategy
witnesses. Run `python3 -m unittest tests.test_conditional_fold_plo4` for the
independent grid checks and constraint tests.

The synthetic HU PLO4-high game starts with 10 BB in the pot, 100 BB behind
per player and no rake. Both streets check through, then OOP checks and IP
bets pot. The two ordered boards share turn 2d and have rivers 3d and 3s.
The private hands and flop come from the restricted vector control. Compatible
private pairs have equal weight. IP always calls a pot raise and cannot
re-raise in this abstraction. Showdowns use exactly two hole cards and three
board cards through the independent Omaha ranker.

The reference facing-bet exposure is 1:4 across boards. A row is one OOP
hand on one board, weighted by the declared exposure and compatible pair
count. Values are net BB after the equal initial 5 BB contributions.
Fold returns -5 BB, call returns 30 times equity minus 15 BB, and a pot
raise followed by a call returns 90 times equity minus 45 BB.

The oracle enumerates pure policies and vertices with one mixed row.
It supports a single weighted fold interval over at most eight rows, with
up to three legal actions per row. Per-board targets solve each board
independently. The output also gives the minimum attainable value under the
pooled target. Fixed per-hand policies can be evaluated directly with
`evaluate`. A descriptive percentage alone never creates a policy.

Exposure is owned by the caller and must be recomputed if upstream play
changes. Zero total exposure abstains. The oracle does not optimize upstream
play or solve a two-player equilibrium. Passing an aggregate constraint to
a fixed-strategy backend is unsupported.

## Fixed profile and finite-model impact

Run the comparison and its exact tests from the repository root.

```sh
python3 -m research.conditional_fold_plo4.profile_comparison
python3 -m unittest tests.test_conditional_fold_profile_comparison
```

The #789 vector control's explicit 80% fold / 20% call lock on turn 2d
is projected onto the four rows of this fixture, with zero raise probability.
The comparison uses the same fixed opponent and economics for the fixed
policy, per-board constraints and pooled constraints. It does not evaluate
the complete #789 equilibrium or transfer an aggregate target to a lock.
There are two boards and two private hands per board, with eight compatible
pair-board combinations. In this control all four rows have the same
showdown equity, so the attainable range of -1 to 5 BB comes from the
unrestricted call/raise choice. The per-board and pooled maxima coincide.

To replay the fixed policy and the pooled maximum witness using the #558
native root-impact evaluator, build that executable and run

```sh
python3 -m research.conditional_fold_plo4.impact --evaluator /absolute/path/to/pe-population-robust
PE_POPULATION_ROBUST=/absolute/path/to/pe-population-robust \
  python3 -m unittest tests.test_conditional_fold_profile_comparison
```

The impact report uses two synthetic reach models. The second scales the
first board's exposure by 1/4 and replays the same witness. The nominal
paired gain is 6 BB and the shifted gain is -18/17 BB. The shifted witness
folds 16/17 of facing mass and therefore fails the original 4/5 target.
The separate shifted solve in the comparison restores feasibility.
The native test is skipped when the executable is not supplied. No observed
population counts or two-player equilibrium are inferred.

## Unequal-equity control

Run `python3 -m research.conditional_fold_plo4.weighted` for the
versioned fixture and exact witnesses. Run
`python3 -m unittest tests.test_conditional_fold_weighted` for the
independent bounds.

The second fixture uses two weighted hands per player. One private pair is
blocked by Tc. The three compatible pair weights are 9, 6 and 4 on each
board. The first OOP hand has equity 3/5 on 2d–3d and 1 on 2d–2c.
The second OOP hand loses on both boards. The opponent calls raises.
The supplied board exposure is 1:4. At a fold target of 4/5, the pooled
maximum is 5 BB and the per-board maximum is 89/25 BB. The tests verify
both witnesses with independent upper bounds using fold bonuses of 50 BB
for the pooled problem and 14 and 50 BB for the individual boards.

These are restricted fixed-opponent values. The control does not certify
upstream sensitivity or a two-player equilibrium.
