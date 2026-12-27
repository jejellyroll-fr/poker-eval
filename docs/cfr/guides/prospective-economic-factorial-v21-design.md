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
writes the abstract design manifest. The separate
`generate_prospective_economic_v21_fixture.py` command writes physical
outcome-blind contexts. The materializer proposes boards from declared
stratum-specific shapes, orders cards with SHA-256 domain-separated keys derived
from the abstract family seed, rejects duplicate boards, and stops after 10,000
board proposals per family. It then verifies exact PLO4 ranks and matched
same-core blocker pairs. Full-house strata are classified against the frozen
positive-weight opponent range after excluding the board and all four hero
cards. The constructive `nut_full_house` witness has board `Ah As Kd 7c 2h`,
hero `Kc Ks Ac Qc`, and rank A-full-of-K `(6, 12, 11)`. Exhaustive compatible
two-private-pair enumeration gives the same maximum; the independent audit also
found 820 tied four-card holdings among 123,410 legal opponent holdings.

The current artifact is generation 6,
`research/strategy_generalization/fixtures/prospective-economic-factorial-v21-physical-generation-6.json`,
with 72 board families, 144 positive contexts, and six controls. Its detached
SHA-256 and progress checkpoint sit beside it. Generations 1 to 5 are
superseded and must not be executed. Generation 2 used an incorrect board-only
nuts test, generation 3's repeated rank templates caused canonical-board
duplicates, generation 4 misclassified full-house strata, and generation 5 used
PRNG sampling. The compact generation-history manifest records every
generation's ID, SHA-256, and supersession reason; the raw exports of
generations 1 to 3 are not included.

No native trees, policy profiles, candidate outcomes, or validation/final
results were generated. Raw blocker mass in these fixtures measures card
collisions only; call-class removal still requires the frozen per-combo
opponent policy. Native action IDs and tree hashes must pass preflight before
any candidate EV execution. The minimax mixture is
generated from development outcomes only, independently certified, and frozen
before validation. The manifest binds the parent v2 reference-generation
plan, r1 run manifest, runner, native lane, and donor/fallback identities; its
own canonical self-hash and generator source hashes are also recorded.

## Limitation of physical generation 6: one-combo hero ranges

All 150 contexts give the hero a single-combo range, so any native opponent
solve plays against a publicly known hand. In 78 of the 144 positive contexts
the hero wins every compatible showdown, and in 84 it is never beaten (wins or
ties). The 24 matched quads call-removal contexts all belong to the first group:
card removal cannot change their showdown value, so their high-minus-low
contrast is expected to be zero by construction and is evidence neither for nor
against a blocker effect. Generation 6 and its descendants therefore stay NOT
EXECUTABLE. A blocker test needs a new protocol generation with multi-combo
hero ranges, opponent holdings that beat some of them, and fresh test contexts.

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
