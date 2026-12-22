# Prospective economic held-out v1 eligibility audit

The v1 fixture is preserved as historical protocol evidence and is not eligible
for outcome execution. Its frozen selector is “quads or better,” but all four
boards have five distinct ranks and at most two cards of any suit.

In PLO4 a made hand uses exactly two private cards and three board cards. On a
board with distinct ranks, a selected three-card board subset contributes at
most one card of each rank; adding two private cards can therefore produce at
most three of a rank. The quads condition is impossible. A board subset has at
most two cards of any suit, so adding two private cards gives at most four
suited cards; the five-card straight-flush condition is also impossible.

The protocol builder now enumerates the declared four-card hero combos and
rejects the fixture when selector coverage is zero. Regression tests confirm
zero eligible combos on every v1 context. The checked-in v1 fixture and frozen
protocol output remain unchanged. The result is a structural rejection, not an
economic outcome. A separately versioned fixture must provide positive
selector coverage and independent development, validation, and final-test
contexts before any solver or candidate evaluation.
