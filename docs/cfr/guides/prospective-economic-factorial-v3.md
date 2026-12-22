# Prospective economic factorial v3: matched quads side-card blockers

## Scope

This is a bounded, synthetic PLO4 river design for comparing two side-card
blocker compositions while holding the quads board, made-hand category, pot,
stack, position, action history, opponent range, and legal bet sizes constant.
It does not test transfer across made-hand categories, population behavior,
or real-world profitability. The original v2 artifacts remain unchanged.

The fixture contains six matched positive board families: two each in
development, validation, and final test. Each family contributes a high-removal
hero holding whose two side cards include two remaining tens, and a
low-removal holding whose side cards are 4c5c. Both holdings make quads using
the same two private cards of the board's paired rank. The opponent range
includes every legal two-ten pair with a fixed side-card support plus three
neutral controls. A separate non-quads negative control is included in each
split.

Each positive pair holds the following fields fixed: board, opponent weighted
range, pot (100 chips), effective stack (150 chips), position, unopened river
history, and available bet sizes (50% and 100% pot). Only the two hero side
cards vary. All range entries have unit weight. The independent sampling unit
is the board family; correlated private-hand combinations are not counted as
independent observations.

## Frozen preflight

The generator is
`research/strategy_generalization/generate_prospective_economic_v3_factorial.py`.
It enumerates the exact Omaha constraint of two hole cards and three board
cards using the repository's exact five-card ranker, checks card uniqueness and
board/range disjointness, and rejects suit-isomorphic board overlap. Every
positive hand must rank as quads or better and retain at least one compatible
positive-weight opponent hand. Every negative control must have zero eligible
hero hands. Preflight reports structural, positive-weight, compatible-pair,
joint-mass, and normalized-mass fields separately. Realized intervention
coverage remains `NOT EXECUTED`.

The preregistration is
`research/strategy_generalization/results/prospective-economic-factorial-protocol-v3.json`;
its SHA-256 is
`1cbec8a727b67a6feacff66468ecd99d57a753248288415511b8e34643d04f7b`. The
fixture SHA-256 is
`d3ad3828039a94f3427409e7023a334adeee9954c03fa642ec609972dd45de30`.
Across all six matched pairs, preflight eligible joint mass is lower in the
high-removal holding than in its low-removal mate. These are exact fixture
counts under the declared unit-weight ranges, not economic outcomes.

Each context also exposes seat-ordered `range0` and `range1`, explicit hero
and opponent seats, and frozen `action_mapping` names so the independent
evaluator can consume the same weighted ranges and action identities.

Regenerate both files with:

```sh
python3 research/strategy_generalization/generate_prospective_economic_v3_factorial.py
```

## Execution gate and limitations

No native solver, candidate policy, fixed-opponent EV, validation, or final-test
outcome has been executed; protocol `execution_status` is `NOT EXECUTED`. The
protocol declares strength-only and blocker-aware candidate procedures and two
bet sizes, but it does not yet bind tree-bound opponent response profiles or an
independent fixed-opponent root-EV oracle. Those are required before any
economic execution. The final-test split must remain unopened until these exact
components and their hashes are frozen and independently reviewed.

This design can support a narrow descriptive test of T-pair removal for quads
under the declared ranges after the execution gate is met. It cannot answer
whether blocker effects generalize to full houses, flushes, straights,
showdown-strength strata, or other opponent behaviors.
