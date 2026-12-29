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
