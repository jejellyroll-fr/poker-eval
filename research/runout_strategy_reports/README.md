# Offline reach reports

Run the synthetic example from the repository root with

```sh
python3 -m research.runout_strategy_reports research/runout_strategy_reports/example.json
python3 -m unittest discover -s tests -p test_runout_strategy_reports.py -v
```

The input schema is `pe-reach-input/v1` and the output schema is
`pe-reach-report/v1`. The example compares two independent flop jobs with
weights 1 and 3. Their 20% and 80% bet frequencies yield 65%. Each row retains
its tree and policy generation. The caller must supply the same game, tree
family, ordered action prefix, actor, street, legal action IDs, utility units
and averaging convention for comparable decisions.

For `next_card`, provide `board`, `dead`, a child decision template whose
`board` is the parent board, and rows keyed by integer next card. Turn and river
order is preserved. The default chance distribution is uniform given the
declared dead cards. Supply `chance_weights` for a nonuniform conditional
distribution, including every legal card and summing to one. For `flop_jobs`,
provide targets keyed by job ID with a flop and nonnegative target weight.
Identical retries are counted once and conflicting retries are refused.

For `ordered_runout`, provide a flop, dead cards and a river decision
template with the flop as its board. Row IDs are ordered `[turn, river]`
pairs. Optional `turn_weights` maps cards to probabilities and
`river_weights` maps each turn to a distribution over its legal rivers.
Each distribution must cover its legal cards and sum to one. The report
multiplies turn chance, conditional river chance and board-conditional reach
once each. The reach must already account for any intervening actions.

`reach` is conditional on the board and excludes the chance or target weight.
The report multiplies them once and normalizes frequencies by total exposure.
Chance and exposure products that cannot be represented as nonzero finite
floats are rejected. Weighted policy and EV means use exact arithmetic on the
supplied numeric values before rounding the final ratio. An unrepresentable
ratio or overflowing mass raises an error instead of silently reporting zero
or a non-finite value. The same rules apply to paired reports.
Missing policies, reach, mismatched identities and missing jobs are recorded
separately. Missing EVs produce a null aggregate when they have positive
exposure. Textures and quality flags come from the caller. No suit reduction is
performed. A report remains descriptive even with complete target coverage.

This offline interface does not infer reach, reconstruct missing policies or
certify a root solve.

## Next-card chance from private deals

`joint_chance.next_card_joint_report` accepts explicit weighted joint private
deals and a conditional reach for every next card legal in each deal. The
weights describe the parent-board distribution before the actions included
in the reach. Cards are dealt uniformly from the remaining deck for each
deal. The marginal card probability and the conditional reach are computed
separately, so their product equals the joint exposure. Policy rows must
leave `reach` unset to prevent double counting.

The calculation uses rational arithmetic until values enter the existing
report. Cards with zero chance have zero exposure and a conventional zero
reach. Missing reach for a legal card is rejected. This interface requires
the joint range and action reach as input and makes no suit-symmetry assumption.

```sh
python3 -m unittest discover -s tests -p test_runout_joint_chance.py -v
```

For ordered turn/river decisions, `ordered_runout_joint_report` accepts
`OrderedJointDeal` records with reach keyed by every legal ordered pair in
each private deal. The adapter derives turn chance and conditional river
chance from the joint range, with both cards dealt without replacement.
It multiplies chance and conditional reach once. Policy rows must leave
`reach` unset. A zero-probability turn uses a uniform conditional river
distribution by convention and contributes zero exposure. The adapter requires
explicit evidence and does not infer a policy or certify a solve.

Both adapters are available through the existing CLI. Add `joint_deals` to a
`next_card` or `ordered_runout` manifest and leave each decision's `reach` null.
All deals must use the same private-card width (2, 4, 5 or 6). Set
`joint_hand_card_count` to bind that width explicitly. The report records it.
Native policy rows may supply their own projected reach. The CLI checks its
width and compares its reach with the joint-derived value before using the
joint value once. A disagreement rejects the report.
Each deal contains `pockets`, an unnormalized `weight`, and a `reach` list.
For `next_card`, entries are `[card, reach]`. For `ordered_runout`, entries
are `[turn, river, reach]`. Supply exactly one entry for every legal outcome
of each deal, excluding its private cards, the board and dead cards. Rational
strings such as `"1/2"` are accepted. Do not also supply public chance weights.
The CLI rejects duplicate entries and incomplete reach evidence before writing
the report. The joint input does not establish policy coverage on its own.

The CLI and API are checked against the same reduced-deck fixtures with
`python3 -m unittest discover -s tests -p test_runout_joint_chance.py -v`.

## Parallel policy loading

Pass `--workers 4` to load independent policy exports concurrently. The default
is one worker and the supported range is 1–32. Results are collected in input
order and reported in canonical target order. A failed reader aborts the report
before output. Parallel loading does not execute or modify campaign jobs.

## Native policy and campaign inputs

Each input row may supply `identity` and `native_policy` in place of `decision`.
The latter names a `pe-strategy-policy-rows/v1` JSONL export, its decision
context hash, the ordered action IDs, and a board-conditional `total_weight`.
Set `policy` to `source` (the default) or `candidate`. The board and semantic
action order must be bound to the source context by the caller. The adapter
checks row identities, blockers, completeness and weights, and records the
export digest. The denominator must describe all hands before the decision in
the same units as native reach weights. A missing denominator cannot be
replaced by the sum of observed rows. Zero reach leaves the policy unavailable.
An optional `export_sha256` pins the exact JSONL bytes to a previously recorded
digest. A mismatch fails the report. Bindings record whether the digest was
pinned. Known zero reach retains its target mass without contributing a policy
or EV to the aggregate.

Native bindings default to four private cards. For Hold'em set
`hand_card_count` to `2` in `native_policy`; for other supported Omaha widths
declare `4`, `5` or `6` explicitly. Hold'em requires a compatible producer
of the same JSONL schema. The current `pe-strategy-rules` producer supports
four to six cards. The declared count must match the export manifest and every
hand mask. Bind the game and action semantics independently when creating the
input manifest. The binding records the count used.
For card reports, native hands must also exclude the manifest's `dead` cards.
The adapter rejects blocked rows and records the declared dead cards in the
binding. The caller must supply a denominator consistent with those blockers.

For `flop_jobs`, `campaign` may replace `targets`. Its `path` names a #536
campaign manifest and `board_bindings` maps every derived job ID to `board`
and `game_sha256`. The adapter validates the campaign and takes the target
weights from it. Board bindings remain explicit because the benchmark game
manifest does not establish ordered poker boards. Rows use the derived job IDs.
No campaign jobs are executed or modified.

To attach native #149 texture IDs to each reported board, pass
`--texture-library /path/to/libpoker_core.so` or the corresponding built
`.dylib` or `.dll`. The report records the provider identity and leaves board
identities and weights unchanged. Texture IDs use the LARGE filter and are
comparable only under the same provider version. Native integration tests run
when `POKER_TEXTURE_LIBRARY` names the built library.

The report also includes `texture_groups`. Each group retains links to its
local, excluded and censored rows and reports target mass, observed exposure,
reach-weighted action frequencies and conditional EVs. Group EV is unavailable
if any positive-exposure row lacks EV. Missing jobs are counted as censored
mass, and rejected decisions are counted by reason. Zero exposure produces
null frequencies and EV. Coverage warnings apply to the observed group and
no group is certified. These are descriptive conditional summaries.

## Paired river lock reports

```sh
python3 -m research.runout_strategy_reports.paired research/runout_strategy_reports/paired-example.json
python3 -m unittest discover -s tests -p test_runout_paired_reports.py -v
```

The `pe-paired-input/v1` example supplies immutable tree and generation
identities, an explicit selection of river decisions, and separate baseline and
scenario evidence. Keys retain the ordered action prefix, seat, ordered board
and response actions including sizes. Both studies must share the same tree,
game, utility and averaging convention. Chance weights must agree for paired
decisions. An exact bet's exposure is the product of board chance, conditional
reach before the bet and the conditional probability of that bet. Each study
uses its own reach and bet probability.

Mark attempted locks as `enforced` or `excluded`, with a reason for exclusions.
Rows outside the selection are listed separately as excluded from the report.
Missing pairs and policies are flagged. Zero exposure produces no pooled
frequency. Conditional action EVs remain unavailable when required evidence is
missing. Optional root EVs require an independent source and are never derived
from conditional EVs. The example is synthetic and the report is descriptive.
The interface consumes explicit evidence and does not infer solver lock status.
Each paired input row may declare `sampled` as `true` for sampled coverage or
`false` for exhaustive coverage. Omission or `null` leaves coverage unknown.
Each study reports exposure by coverage class and warnings for sampled or
unknown coverage, missing policies or EVs, and missing decisions. Pooled
frequencies describe only observed policy exposure. Zero-exposure rows do not
trigger missing-EV or coverage warnings. These declarations do not certify a
policy or a solve.

Pass `--reference baseline` or `--reference scenario` to additionally pool
both policies under the same study's exposure. The ordinary summaries retain
each study's own reach. The common-reference result reports reference and
matched exposure separately. When evidence is incomplete, its frequencies and
conditional EVs describe only the matched subset, and `complete` is false.
Missing reference rows have unknown weight. Zero matched exposure produces
null aggregates. This comparison does not establish a root EV.

```sh
python3 -m research.runout_strategy_reports.paired research/runout_strategy_reports/paired-example.json --reference baseline
```

### Reconcile with ordered-river selection

The `reconcile_paired` Python function in `lock_reconciliation` binds a
paired report to baseline and scenario #790 snapshots and a baseline selection.
Study tree, game and generation identities must match their respective
snapshots. The scenario snapshot must link to the baseline generation and
preserve the selected occurrences. Supply an explicit
seat mapping and declare the snapshot weight convention as
`joint_exact_bet_exposure_probability/v1`. Each combo weight then already
includes the board chance, decision reach and exact-bet probability.

Reconciliation expects clubs-first card indices by default. Pass
`board_encoding="stddeck"` for indices from the standard deck (hearts,
diamonds, clubs, spades). Both study rows and selection keys use the declared
encoding. `board_to_modern` also exposes the conversion directly.

For port-bound snapshots, the v2 projection digest binds the tree structure
and holdings. The strategy object must include an
`ordered_river_exposure_digests` map keyed by port node when a weight
definition is supplied. Compute each value with `exposure_digest` for that
study's decision and definition. The strategy digest binds these weights to
the generation. Existing v1 projection digests must be regenerated.

Pass `complete_keys` only for decisions whose contributing holdings are fully
represented in the snapshot. Their summed weights must match the scenario
exposure in each study. Other decisions remain unverified and cannot exceed the paired
exposure. Zero must match zero. Positive masses use relative tolerance 1e-9.
Missing projections are reported as null. The result
distinguishes proposed mass inside and outside the report selection for each
study and includes the baseline selector audit.
An optional detached transaction receipt is checked against the resolution.
Detached writes do not establish live CFR enforcement, and the result always
marks live enforcement unverified. Root EV remains available only from its
independently supplied source.

```sh
PYTHONPATH=. python3 -m unittest discover -s tests -p test_runout_lock_reconciliation.py -v
```

## Reach from conditional action paths

A joint deal may supply `action_paths` instead of `reach`. Each entry
contains `cards` (one next card or an ordered turn/river pair) and
`actions`, a list of objects with `seat`, `action` and `probability`.
The actions must match the template's ordered prefix exactly. For example,
a check with probability 1/2 followed by a bet with conditional probability
2/3 gives reach 1/3. Rational strings and finite numbers are accepted.

Supply paths for every legal runout of each deal. All deals must use the same
evidence mode. The report multiplies action probabilities before combining
private-deal weights and public-card chance. The caller must supply probabilities
conditional on preceding actions and the appropriate information available to
each actor. These declarations do not establish that the probabilities came
from a particular solver or policy. Native row reach, when supplied, is checked
against the derived conditional reach.

```sh
python3 -m unittest tests.test_runout_path_reach
```
