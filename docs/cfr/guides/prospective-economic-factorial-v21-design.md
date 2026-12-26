# Prospective economic factorial v2.1 design

This is a new, outcome-blind design generation. It preserves the bytes of
prospective economic v2 and binds its protocol and fixture hashes as parents.
It does not supersede v2 and is not executable yet.

The generated manifest contains 12 semantic strata and two independent board
families per stratum in each of development, validation, and final test. Each
family is a matched high-blocker/low-blocker pair. This yields 72 independent
board-family units, 144 positive-context slots, and six negative-control
slots. These are sample-design slots, not materialized or verified positive
contexts. The current generator does not assign real boards or weighted ranges.

For a materialized context, positive coverage is determined separately for
each arm: the arm's named stratum selector must select a hero holding with
positive weight, and that holding must have at least one legal, positive-weight
compatible opponent holding. The A-only arm remains limited to the two quads
strata and abstains on every other stratum. Known deviation: this includes `straight_flush`,
although the arm is described as "v2 quads-or-better" and the v2 selector also
accepts straight flushes. Whether to rename the restricted arm or supersede the
design to include that stratum is an open protocol decision, and execution stays
blocked until it is made. Negative controls require zero
eligible mass and no policy change for A-only, strength-only, blocker-blind,
blocker-aware, scorecard, and selective arms. Constant-action and full-transfer
arms are reported on controls but are not required to abstain.

The new assumed heuristic family uses normalized features and a deterministic
64-configuration grid. Transfer-selector arms use
`w1*x1 + w2*x2 >= tau`, with eight coefficient vectors and eight thresholds
from 0/8 through 7/8. The scorecard has its own eight three-feature coefficient
vectors crossed with the same thresholds. Exact transforms and candidate-arm
rules are stored in the JSON design manifest. These choices are new
preregistration assumptions, not facts inherited from v2.

Each sizing and action must pass a per-stratum, per-arm coverage gate before
candidate EV evaluation. Support is recorded per action and size; supported
actions bind the exact native action ID, complete tree action-ID list, and
valid tree SHA-256. Unsupported actions require a reason. Measured arm
eligibility remains pending until coverage is calculated after materialization.
Matched variants share board and range seeds while all non-blocker context
fields are frozen equal. Blocker masses use pre-removal joint mass as the
denominator. Opponent action classes come from the frozen per-combo opponent
policy; stronger/weaker/tie classes come from an independent legal Omaha
showdown oracle. Matched blocker variants are paired descriptively and do not
increase the count of independent board families. Minimax averages the matched
high/low blocker variants within each board family, then weights board families
equally; blocker variants are not independent units. It uses a uniform prior
over distinct opponent behaviors, a simplex
minimax-regret certificate with primal/dual checks, and the frozen tie-break
rules in the manifest.

Semantic action labels are check and bets of 25%, 33%, 50%, 75%, and 100% pot.
The manifest does not substitute a nearby size. Each supported action mapping
must be bound to the exact native action ID and tree hash. Missing sizes remain
unsupported unless a separately identified tree is generated.

The `generate_prospective_economic_v21_design.py` command deterministically
writes the abstract design manifest. It does not generate native trees, policy
profiles, candidate outcomes, or validation/final results. A separate
stratified board/range materializer and independent legality/coverage oracle
must produce the physical contexts. Native action IDs and tree hashes must
then pass preflight before any candidate EV execution. The minimax mixture is
generated from development outcomes only, independently certified, and frozen
before validation. The manifest binds the parent v2 reference-generation
plan, r1 run manifest, runner, native lane, and donor/fallback identities; its
own canonical self-hash and generator source hashes are also recorded.

## Design generation 2

The current design is generation 1 plus
`fixtures/prospective-economic-factorial-v21-design-generation-2.json`, which
supersedes only `minimax_procedure.matrix_rows`. Generation 1 named the whole
candidate identity index, including the minimax mixture and the development
ranking, both of which depend on the matrix. The minimax input rows are now the
330 candidate IDs whose policies are fixed before the development EV matrix is
computed. `selective` resolves afterwards to one of those rows, and
`frozen_minimax` is the output. Contexts, seeds, grids and candidate identities
are unchanged, so artifacts bound to the generation 1 `design_sha256` remain
valid. Anything that solves the minimax mixture must bind the generation 2
`design_sha256`. The design is still not executable.
