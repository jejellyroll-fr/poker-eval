# Shared-deck multi-board reference

This bounded reference covers ordered joint dealing and integer high-only
pot allocation. Private cards include folded seats. Dead cards and already
exposed boards are removed from the same deck. Draw slots preserve order and
are enumerated without replacement. The maximum supported enumeration budget
is one million joint deals.

The caller supplies pot slices, eligibility and winner sets for each board.
Board shares are equal, with extra chips assigned in board index order. Tied
winners receive odd chips clockwise starting left of the button. A sole
eligible seat receives its uncontested slice. Callers must derive side pots,
refund uncalled bets and evaluate hands under the applicable game rules.
The settlement primitive does not implement a betting tree, Hi/Lo, or solver ports.

Run the reduced-deck example and tests from the repository root.

```sh
python3 research/multiboard/settlement.py research/multiboard/fixture-v1.json
python3 research/multiboard/test_settlement.py
```

The native `pe_mb_joint_enumerate` port enumerates ordered board draws from a
single standard or reduced deck. Include private cards from every dealt seat,
including folded seats, plus dead cards and each board's public prefix.
Card IDs follow `StdDeck_MAKE_CARD`. Draw slots are grouped by board and
preserve reveal order. The visitor can cancel traversal, and a NULL visitor
counts legal outcomes without enumerating them. Invalid inputs and budget
refusals occur before any callback. The native limit is 1,000,000 deals.
Run `ctest --test-dir build -R '^test_multiboard_joint$' --output-on-failure`
after building the test target.

The Python `joint_boards` reference also accepts an explicit `schedule`, such
as `[0, 1, 0, 1]` for two draws per board. Each entry appends the next card
to that board. The schedule must match `draw_counts` exactly. The default
groups draws by board. Both schedules enumerate the same joint outcomes in
different traversal orders. The reference CLI accepts `schedule` in its
fixture as well. This permits comparison with the native scheduled port.

`pe_mb_settle` builds side pots from integer contributions and a folded-seat
mask, using caller-supplied high ranks and optional qualifying low ranks per
board. It pays uncalled refunds, merges pot layers with identical eligibility,
and applies board order, high/low and clockwise odd-chip rules. The result
includes refunds in awards and reports them separately. Invalid input leaves
the result unchanged. Check the 80 seeded high-only and HiLo oracle cases with
`ctest --test-dir build -R '^test_multiboard_settlement$' --output-on-failure`.
Regenerate or verify their table with
`python3 research/multiboard/native_settlement_fixture.py [--check]`.

The fixture's winner sets are supplied explicitly. Its output verifies
allocation arithmetic and joint deal counts, with no poker hand-strength or
equilibrium claim. Simultaneous boards share the deck and remain distinct
from sequential run-it-twice equity.

## Weighted board allocations

The Python reference accepts optional integer `board_weights` on each pot.
Weights must be nonnegative and have positive total. Each pot is allocated
independently using largest remainders, with board index breaking ties.
Equal weights preserve the existing odd-chip convention. High/low splitting
and clockwise tie allocation then apply within each board.

```sh
python3 research/multiboard/settlement.py research/multiboard/weighted-boards-v1.json
python3 -m unittest discover -s research/multiboard -p 'test_board_allocations.py'
```

The fixed-deal showdown and replay references accept a single `board_weights`
vector for all pots. The native `pe_mb_settle_weighted` API accepts one
weight vector per settled pot, in ascending contribution-level order after
merging identical eligibility. Refunds remain unweighted. It uses the same
largest-remainder rule and supports high/low settlement. The ranked multiway
constructors `pe_mb_multi_create_ranked_weighted` and
`pe_mb_multi_create_streets_ranked_weighted_restricted` accept the same rows.
For complete card inputs, use `pe_mb_multi_create_cards_weighted` or
`pe_mb_multi_create_street_cards_weighted_restricted`. These validate card
compatibility and derive ranks before passing the allocation rows to the
corresponding ranked constructor. Rows are copied into terminal payouts during
construction and may be released after it returns.
Each terminal uses the prefix corresponding to its settled pots. Supply enough
rows for every reachable terminal. Construction fails for invalid rows or an
insufficient row count. The original constructors and `pe_mb_settle` retain
equal allocation. The HU port accepts precomputed conditional net chips, so
callers include the desired allocation when computing those values.

The sampled CLI accepts the same rows with `--board-weights`. Separate boards
with commas and pots with semicolons. The report records the rows in
`pot_board_weights`. The option works with both flop-only and three-street
games, including the fold-or-all-in restriction.

```sh
pe-multiboard-sample --fixture research/multiboard/five-player-fold-or-allin-v1.json \
  --samples 3 --seed 123 --fold-or-allin 1 --board-weights '3,1;1,3;2,1;1,2'
```

The CLI regression compares flop results with the rational multiway oracle
and a single-deal three-street game with an independent recursive best
response. The latter check assumes one supplied deal and does not establish
best-response correctness for hidden multiple-deal beliefs.

The shared-library CTest `test_multiboard_weighted_python_oracle` compares
native settlement against Python integer allocation on 700 seeded cases and
448 exhaustive three-seat contribution/fold combinations. It covers tied
ranks, qualifying lows, refunds, merged side pots and large weight products.
Run it with `ctest --test-dir build -R '^test_multiboard_weighted_python_oracle$' --output-on-failure`.
This verifies settlement from supplied ranks, not hand evaluation.

## High-only showdown and restricted actions

The showdown reference evaluates two complete boards for NLHE or PLO4,
including exactly two private cards and three board cards in PLO4. It derives
side pots from integer contributions, excludes folded seats from eligibility,
refunds uncalled excess and checks conservation. All private cards remain
blocked. The six-player fixture demonstrates PLO4 settlement.

The restricted-action reference lists check or fold and an all-in when legal
under the supplied NL, PL or FL limit and raise rights. Pot includes committed
bets, and the PL maximum payment is pot plus twice the amount to call. The
five-player fixture contains independent decisions. Raise reopening and
fixed-limit caps must be supplied by the caller through `can_raise`.

`bomb_pot_start` initializes a postflop-only hand with a capped ante, no blinds,
and clockwise action from the seat left of the button. All-in seats remain
eligible for showdown. Betting is skipped when fewer than two seats retain
chips. This initializer does not advance later betting rounds.

```sh
python3 research/multiboard/showdown.py research/multiboard/six-player-plo4-v1.json
python3 research/multiboard/restricted_actions.py research/multiboard/five-player-restricted-v1.json
python3 -m unittest discover -s research/multiboard -p 'test_*.py'
```

These are bounded reference operations.

## Bounded betting transitions

`betting.py` advances a bomb pot from the flop through the river using an
explicit check/jam, fold/call action abstraction. Only an opening all-in is
available as aggression on each street. Pot-limit and fixed-limit caps are
enforced for that opening action. Calls may be short and unmatched chips are
refunded at street close. The state reports an uncontested result, showdown or
runout when betting ends. The caller supplies public deals through the shared
deck port. General bet sizing, re-raises and reopening rules remain outside
this abstraction.

```sh
python3 research/multiboard/betting.py research/multiboard/bomb-betting-v1.json
```

## PLO4 eight-or-better high/low

Use `plo4_hilo8` as the showdown fixture variant. Each board independently
evaluates high and the best qualifying ace-to-five low of five distinct ranks
eight or below. Both use exactly two private and three board cards. A board
without a qualifying low awards its entire share to high. Otherwise high gets
the odd chip, with tied shares distributed clockwise from the button. Side
pots use their own eligible seats. The tests cover split winners, quartering,
no-low boards, odd chips and separate side-pot eligibility. This lane covers
fully revealed showdowns, not Hi/Lo betting or solver integration.

## HU flop best-response oracle

```sh
python3 research/multiboard/hu_oracle.py research/multiboard/hu-oracle-v1.json
```

The oracle enumerates joint ordered turn/river cards on both boards and
computes exact rational payoffs for equal stacks, a common ante and no rake.
Seat 0 can check or jam, seat 1 can check or jam after a check, and a player
facing a jam can fold or call all-in. Both seats observe both flops and their
own private cards. No player observes future cards or the other private type.
Best responses enumerate pure policies over each seat's own information sets.
The reported gains are unilateral deviations against the supplied profile.
The synthetic fixture has four compatible private pairs and 6,720 ordered
joint deals. The default budget is 10,000 deals. This is an exact oracle for
the declared finite game only. It does not certify a production solver.
No equilibrium or full bomb-pot game-tree claim is made.

## Native HU solver port

`pe_multiboard_hu_init` exposes the same flop-only check/jam game through the
existing external traversal port. Supply compatible private-type pairs, integer
joint weights, conditional checked/called net chip values and declared NL, PL
or FL rules with equal starting stacks and antes. The port validates payoff
bounds and offers a jam only when the declared limit permits it. The native
test uses NLHE and PLO4 HiLo8 fixtures generated from the independent board
showdown oracle by `native_hu_fixture.py`. The HiLo payoffs are also checked
against the separate chip-by-chip oracle. Regenerate or check the HiLo header
with `python3 research/multiboard/native_hu_fixture.py --hilo [--check]`.
The adapter does not generate boards or infer blockers.
Its information sets contain only the actor's type and public action history.
The context must remain at its original address while the game is in use.

`test_multiboard_hu_port` compares native exact best responses for both seats
with independent pure-policy enumeration and exercises sampled traversal.
This port covers the bounded HU flop game. The multiway port below covers
three to six seats. Multi-street solver integration remains open.

## Native multiway flop port

`pe_mb_multi_create` builds a bounded check/jam, fold/call tree from explicit
joint private types and weights. It supports NL, PL and FL restrictions,
unequal stacks and capped antes. The caller supplies board settlement awards,
including side pots and refunds. Public histories and the acting seat's private
type define information sets. Future cards are never exposed to the policy.
The context is immutable after creation and reports its memory footprint.

The port allows at most six seats, 1,024 supplied deals, sixteen types per
seat, 4,096 elementary chance outcomes and 1,024 public tree nodes. It stops
after the flop betting round and settles the supplied boards. The caller must
validate card compatibility and public flop consistency before supplying deals.

`test_multiboard_multiway_port` compares native exact per-seat best responses
with the Python smoke oracle for three, five and six seats and exercises
sampled traversal. Regenerate or check the oracle tables with
`python3 research/multiboard/native_multiway_fixture.py [--check]`.
The native test also checks betting limits and short calls. These bounded
checks do not certify a multi-street equilibrium.

For integer-chip payouts, `pe_mb_multi_create_ranked` connects the multiway
tree directly to `pe_mb_settle`. Supply evaluated high and optional qualifying
low ranks for each board of each joint deal. The adapter computes side pots,
refunds and odd chips at each terminal during creation. Rank data need not
remain alive afterward. The caller remains responsible for card compatibility
and evaluating the correct game variant. The native test includes a short call
with different high and low winners in the main and side pots.

`pe_mb_multi_rank_cards` evaluates complete NLHE, PLO4 and PLO4 HiLo8
boards into ranks for the ranked constructor. Supply every dealt seat,
including folded seats, and any dead cards using `StdDeck_MAKE_CARD` IDs.
Duplicates across private cards, boards and dead cards are rejected. Omaha
uses exactly two private and three board cards. The high and qualifying low
are evaluated independently. The caller still supplies the joint deal
weights and private information types.

The native card test compares relative ranks and low qualification against
the independent Python showdown evaluator, including ties and no-low boards.
Check the generated fixture with
`python3 research/multiboard/native_cards_fixture.py --check`.

`pe_mb_multi_create_cards` builds the same bounded game directly from weighted
complete joint deals. It derives each seat's private types in first-seen
order, ignoring card order, and checks that every deal shares the visible
flops and exposed dead cards. Future board cards remain hidden in the
information sets. The optional derived-deal output is written only on success
and lets callers map policy type IDs back to their supplied deals. The
constructor accepts up to 1,024 deals and 4,096 weighted outcomes.

`pe_mb_multi_create_joint_weighted` combines joint dealing with per-pot board
allocations. Set `sampled` to zero for bounded enumeration or one for seeded
sampling. Set `streets` to one for the two-board, three-street game, with
optional response restrictions. The capacity bounds each optional output
array and the number of distinct deals. `ordered_count` reports the number of
ordered outcomes or samples. The flop-only game marginalizes turn/river order
within each board. Three-street games preserve it. Allocation rows follow the
same contract as the card constructors above. Failed construction leaves all
outputs unchanged. Sampling remains empirical and retains the total-weight
limit.

## Multiway smoke

```sh
python3 research/multiboard/multiway_smoke.py research/multiboard/multiway-smoke-v1.json
```

The smoke evaluates a uniform check/jam, fold/call profile on the supplied
joint deals. It enumerates each player's pure deviations while keeping other
players' policies fixed. Information sets use the acting seat's private cards
and public action history. Results are net chips and per-player unilateral
gains. The fixture fixes the future boards as hidden chance outcomes and
forces check-through after the flop. The work is capped by policy and node
budgets. This finite smoke gives no full-game equilibrium guarantee.

The following fixtures exercise five-player NLHE and six-player PLO4 with
two simultaneous boards. Short stacks are all-in from the ante. The remaining
players use the bounded flop action abstraction. PLO4 enforces pot-limit
legality for opening jams. Later streets are checked through.

```sh
python3 research/multiboard/multiway_smoke.py research/multiboard/five-player-bomb-smoke-v1.json
python3 research/multiboard/multiway_smoke.py research/multiboard/six-player-plo4-smoke-v1.json
```

The six-player fixture reuses the showdown cards from `six-player-plo4-v1.json`.
Both fixtures contain one supplied joint deal and report per-player deviations
in that finite game. They do not measure a full six-player strategy space.
## Shared-deck dealing order

`pe_mb_joint_enumerate` visits ordered cards grouped by board. Use
`pe_mb_joint_enumerate_scheduled` when the dealing order interleaves boards.
For example, with two draws on board 0 and one on board 1, the schedule
`{0, 1, 0}` deals to board 0, board 1, then board 0. Each board must appear
exactly as often as its declared draw count. Invalid schedules are rejected
before any callback or output-count write. A zero-draw schedule may be NULL.

The schedule controls traversal order and placement within each board. Both
APIs enumerate the same joint legal deals from the shared deck. Neither API
exposes intermediate draws to a solver policy. A multi-street solver must
model public observations and decision timing separately.

## Scheduled deals in the bounded flop game

`pe_mb_multi_create_scheduled` connects the scheduled enumerator to the
native flop check/jam game for one fixed private deal. Supply the visible
flops, dead cards, complete reduced deck and one board index per remaining
draw. Turn and river order within a board can be combined because later
streets are forced check-through in this game. The returned optional deal
records retain the integer multiplicity of each distinct board assignment.
The solver sees the corresponding weighted chance outcomes and never sees
future cards in its information sets.

Both the ordered-deal budget (at most 4,096) and the existing eight distinct
deal limit apply. A two-board fixture with four remaining cards has 24
ordered outcomes and six distinct assignments, each of weight four. A full
52-card deck will generally exceed these bounds. The constructor rejects
such requests without publishing partial outputs. It does not model betting
or observations between the turn and river.

The `test_multiboard_cards` test compares scheduled payoffs against an
independent enumeration of those six assignments, checks grouped and
interleaved schedules, and checks budget and invalid-schedule rejection.

## Seeded joint sampling

For decks too large to enumerate, `pe_mb_joint_sample_scheduled` samples
uniformly from the remaining shared deck without replacement within a deal
and with replacement between deals. The seed, deck order and schedule
determine the stream. SplitMix64 and rejection of biased bounded integers
make the stream reproducible across platforms. The visitor sees complete
joint boards, including all blockers. Invalid inputs never invoke it.

`pe_mb_multi_create_sampled` feeds the same draws into the bounded flop game.
Identical terminal board assignments are combined using their observed
frequencies. At most eight distinct assignments and 4,096 total samples
are accepted. A full deck with eight samples is supported; larger samples
usually exceed the distinct-deal limit and are rejected. The result is a
finite empirical game, not a certificate for the full-deck game. Record the
seed, sample count, deck and schedule with any reported result. Repeat with
independent seeds to assess sampling sensitivity.

For larger empirical games, use `pe_mb_multi_create_sampled_extended`.
The caller supplies the capacity of the optional output arrays. Up to 1,024
distinct assignments and 4,096 total weighted outcomes are supported.
Exceeding capacity rejects the entire construction. The ranked and card
constructors also accept up to 1,024 supplied deals. The game allocates
per-deal cursor and terminal-value storage and includes it in
`footprint_bytes`; memory grows with the number of distinct deals.
The original sampled constructor retains its eight-entry output contract.

The joint test checks deterministic replay, different seeds and all 24
outcomes of a reduced-deck distribution. The card-game test checks full-deck
sampling, legal cards, frequency weights and refusal above the deal limit.

## Native sampled game reports

Build `pe-multiboard-sample` and run the versioned single-deal smoke
fixtures. The CLI keeps the private cards and visible flops from the fixture,
then resamples turn and river cards from the full shared deck. The original
fixture's turn and river cards are not held dead. The native policy chooses
uniformly among legal flop actions. PLO4 uses pot-limit restrictions and
NLHE uses no-limit restrictions. Later streets are forced check-through.

```sh
cmake --build build --target pe-multiboard-sample
build/tools/pe-multiboard-sample \
  --fixture research/multiboard/five-player-bomb-smoke-v1.json --samples 64 --seed 123
build/tools/pe-multiboard-sample \
  --fixture research/multiboard/six-player-plo4-smoke-v1.json --samples 64 --seed 123
```

The JSON report includes the sampled boards and weights, policy EV,
per-seat exact best-response values and gains within the empirical game,
memory and node counts. `--capacity` limits distinct deals and
`--max-br-nodes` limits each exact traversal. The command fails without
emitting a report if either budget is exceeded. These values do not certify
the full-deck game. Repeat with independent seeds to assess sensitivity.

With Python available, CTest includes `test_native_multiboard_sample_cli`.
It compares small sampled reports to the independent rational smoke oracle,
checks deterministic replay and checks invalid inputs and budget refusal.

The recorded `sampled-study-v1.json` contains three 256-sample runs per
fixture, including per-seat gap ranges and hashes of the sampled deals.
Regenerate it on the current platform with

```sh
python3 research/multiboard/sample_study.py \
  --binary build/tools/pe-multiboard-sample --samples 256 --seeds 123 456 789
```

Footprints can vary by platform. The ranges describe variation across the
three empirical games and carry no full-deck confidence guarantee.

## Fixed-deal multi-street replay

`hand_replay.py` connects the bounded betting transitions to the shared-deck
showdown and side-pot settlement reference. Supply two complete ordered
boards, all private and dead cards, stacks and a legal action sequence.
The trace reveals each street only after betting on the previous street ends.
An uncontested hand leaves future cards unrevealed. All-in runouts reveal the
remaining boards for settlement. The input deal is validated in full before
play, including folded players' cards.

```sh
python3 research/multiboard/hand_replay.py research/multiboard/three-street-replay-v1.json
python3 -m unittest discover -s research/multiboard -p 'test_*.py'
```

The replay supports NLHE, PLO4 high and PLO4 HiLo8 settlement. Betting is
limited to the existing check/jam, fold/call abstraction with one aggression
per street. The supplied deal is fixed, so the trace provides no chance
probabilities, strategy optimization or multi-street best-response certificate.

For the five-seat restricted-action example, run

```sh
python3 research/multiboard/hand_replay.py research/multiboard/five-player-restricted-replay-v1.json
```

Set `fold_or_allin` to `true` to require a fold when calling would leave
chips behind. A short call that exhausts the stack remains legal. The trace
shows the legal actions at each decision and the refund of unmatched chips
in the resulting contributions. The example uses a fixed NLHE deal and
returns 16 chips in awards. The default retains ordinary fold/call responses.

## Native three-street game

`pe_mb_multi_create_street_cards` connects complete, weighted joint deals to
the external solver port for two boards. It validates each deal's private,
dead and public cards, requires identical visible flops and derives private
types per seat. Turn and river order is preserved. The lower-level
`pe_mb_multi_create_streets_ranked` accepts derived types, ordered runout
cards and ranks, and `pe_mb_multi_create_streets` accepts a settlement
callback. Callers of the lower-level APIs must validate card compatibility.

The root selects a complete joint deal. Information keys include the public
betting history, the acting seat's private type, and only the revealed board
cards. The optional policy callback receives 255 for unrevealed cards.
Betting advances through flop, turn and river, with one opening jam per
street and fold/call responses. Unmatched chips are refunded at each street
close. A fold to one player or an all-in runout ends betting early. The
existing flop-only constructors retain their original behavior.

The constructor accepts two to six players, at most 1,024 distinct supplied
deals and total weight 4,096. It refuses trees above 16,384 nodes or
256 MiB of adapter storage. These are construction limits, not guarantees
that a particular game fits. Exact best responses apply to the supplied
finite distribution. A sampled deal set does not certify the full deck.

Build the matching target and run
`ctest --test-dir build -R '^test_multiboard_streets$' --output-on-failure`.
The test compares exact best responses against an independent belief-tree
recursion over multiple deals, checks that hidden runouts share information
keys, and compares card-based check-through settlement with the flop-only port.

The three-street test also exercises a three-player PLO4 HiLo8 deal with a
qualifying low on both boards. Check-through, a short all-in with a side pot,
and a fold are checked against awards from the independent Python showdown
reference. Reproduce the reference values with
`python3 -m unittest discover -s research/multiboard -p test_street_hilo_payoff.py`.
This verifies the supplied deal and betting paths, not full-deck play.

For three or four simultaneous boards, use
`pe_mb_multi_create_street_cards_boards_restricted` with complete card-validated
deals. It preserves ordered turn and river observations and accepts optional
per-pot board weights and the same betting restrictions. The ranked equivalent
is `pe_mb_multi_create_streets_ranked_boards_restricted`; callers of that lower
level API must validate card compatibility themselves. The generalized policy
callback receives turns in slots 0–3 and rivers in slots 4–7. Hidden and unused
slots contain 255. The existing two-board callback layout is unchanged.

`pe_mb_multi_create_joint_street_boards` also generates joint deals for two to
four boards, by bounded enumeration or seeded sampling. It accepts optional
per-pot weights and preserves the dealing schedule. Three boards with exactly
six remaining cards have 720 ordered runouts and fit the deal limit. Four
boards require at least 40,320 ordered runouts, exceeding the current 4,096
outcome budget; use sampling or supply a declared finite set of deals. Failed
construction leaves outputs unchanged. The older joint APIs retain their
two-board street contract. Run `test_multiboard_streets` for two-board parity,
three- and four-board settlement, observation visibility and invalid-card tests.

For games that explicitly prohibit a non-all-in call, use
`pe_mb_multi_create_streets_restricted` or
`pe_mb_multi_create_street_cards_restricted` with
`PE_MB_RESTRICT_FOLD_OR_ALLIN`. A player facing a wager may fold or call
only if calling exhausts the stack. When the call would leave chips behind,
folding is forced. Opening checks and legal jams retain their existing rules.
The original constructors keep ordinary fold/call responses. This restriction
is a declared game variant and changes the legal tree. The Python reference
accepts `fold_or_allin=True` in `start_betting` for the same rule.

The sampled CLI also accepts `--fold-or-allin 1` for the flop or
three-street game. The report includes `fold_or_allin: true` when enabled.
This example uses unequal stacks so that ordinary calls can be prohibited.

```sh
build/tools/pe-multiboard-sample \
  --fixture research/multiboard/five-player-fold-or-allin-v1.json \
  --samples 3 --seed 123 --fold-or-allin 1
```

The default is `--fold-or-allin 0`. The CLI certifies best responses only
within the sampled finite game. `multiway_smoke.solve` also accepts the
`fold_or_allin` keyword for the independent flop-only oracle.

The native betting parity test walks every branch of small two- and
three-player games under NL, PL and FL, with and without the response
restriction. It compares actors, streets, legal action counts and terminal
chip accounting against the Python transition model. It also checks the
pot-limit and fixed-limit opening boundaries. Run the CTest target
`test_multiboard_native_betting_parity` in a shared-library build. The
test uses a deterministic settlement callback to isolate betting rules.

For flop-only weighted games, use `pe_mb_multi_create_cards_weighted_restricted`
or `pe_mb_multi_create_ranked_weighted_restricted`. The `restrictions` field of
`pe_mb_joint_game_options_t` also applies to flop-only joint games.

Run the same sampled CLI with `--streets 3` to allow betting on the flop,
turn and river of two boards. The default `--streets 1` retains the flop-only
game. For example, from the repository root after building the CLI

```sh
build/tools/pe-multiboard-sample --fixture research/multiboard/five-player-bomb-smoke-v1.json \
  --samples 1 --seed 123 --streets 3
build/tools/pe-multiboard-sample --fixture research/multiboard/six-player-plo4-smoke-v1.json \
  --samples 1 --seed 123 --streets 3
```

These commands report per-seat best responses for the sampled finite game.
The three-street constructor has separate node and memory limits, so larger
sample sets can be refused even within `--capacity`. A refusal emits no report.
The three-street sampler preserves turn and river order when combining deals.
The flop-only sampler can combine reversed suffixes because later betting is
forced to check through.
The CLI uses uniform legal actions and fixed private holdings. These examples
do not certify full-deck play. Run the CLI checks with
`PE_MULTIBOARD_SAMPLE_BIN=/absolute/path/to/pe-multiboard-sample python3 research/multiboard/test_native_sample_cli.py`.

For repeated three-street studies, start with small samples because the
three-street tree has separate construction limits.

```sh
python3 research/multiboard/sample_study.py --binary build/tools/pe-multiboard-sample \
  --streets 3 --samples 2 --seeds 123 456 --capacity 2 --max-br-nodes 10000000
```

The v2 study includes the ordered sampled deals, private cards, schedule,
binary and fixture hashes, resource limits and per-seat gap ranges. Each
run certifies only its empirical game. If any seed exceeds a limit or fails
validation, the study exits without emitting a partial report. The default
flop-only study retains its v1 output format.

Compare ordinary and fold-or-all-in rules on matched draws using

```sh
python3 research/multiboard/sample_study.py --binary build/tools/pe-multiboard-sample \
  --samples 3 --seeds 123 456 --compare-restriction
```

The comparison uses the unequal-stack five-player fixture and the six-player
PLO4 fixture. It checks the sampled deals, private cards and schedule before
reporting restricted-minus-ordinary policy EV, best-response EV and gap for
each seat. The six-player fixture provides a nonbinding control. Seed ranges
are descriptive and do not estimate full-deck equilibrium quality. The
recorded [comparison](restriction-comparison-v1.json) uses flop-only play.
Add `--streets 3` for the bounded three-street study.
