# Physical-hand exchange v1

The Python module `poker_range_exchange` ships in the existing
`pypoker-eval` wheel. It exchanges explicit physical hands for offline
preflop, flop, turn and river studies. It does not evaluate hands or expand solver
abstractions. Synthetic examples are in
`tests/fixtures/range_exchange/`. The machine-readable
`poker_range_exchange_v1.schema.json` is installed beside the module. Its
`header` and `row` definitions describe individual records. The reader also
checks relationships across fields and records.

## Wire format

UTF-8 JSON Lines contains one header followed by one object per hand. Blank
lines, duplicate JSON keys, nonfinite numbers and unknown fields are errors.
A line may contain at most 65,536 characters. The header has these fields.

| Field | Meaning |
| --- | --- |
| `schema` | `poker-range-exchange/v1` |
| `card_encoding` | `rank-suit-cdhs/v1`, two characters per card |
| `overlap_policy` | `reject_v1` or `manual_max_v1` |
| `variant` | One of the variants below |
| `short_deck_profile` | Explicit profile for Short Deck, otherwise null |
| `private_width` | Number of private cards for the variant |
| `split_rule` | `high_only_v1` or `hi_lo_8_v1`, fixed by variant |
| `source` | `kind` (manual or strategy), opaque `id`, `generation`, `sha256` |
| `context` | `id`, `node`, `action`, `street`, `board`, `public_dead`, `conditional_exclusions`, `active_conditions` |
| `coverage` | `kind` (complete, partial or unknown) and `expected_rows` |
| `weights` | `kind`, `unit`, `applied_factors`, `multiply_by`, `evidence` |
| `decision` | Optional decision context; see below |

Cards use ranks `23456789TJQKA` and suits `cdhs`. A hand's physical
identity is independent of card order. The board remains in street order.
Board length must agree with the street: 0 for `preflop`, then 3, 4 or 5 for
`flop`, `turn` and `river`. Public dead cards
cannot overlap the board. Conditional exclusions are objects containing
`when` and `cards`. Only conditions named in `active_conditions` block
hands. Conditions are supplied by the caller and never inferred from
private cards.

Identifiers are opaque tokens without filesystem paths. Strategy sources
require a generation, source SHA-256, context SHA-256, node and action.
Digests use `sha256:` followed by 64 lowercase hexadecimal digits. Producers
must use opaque IDs and omit player names and local paths. A digest describes
an artifact and does not prove its contents.

Each row contains `cards`, `state` (known or unknown), `weight`, `factors`
and `generation`. The row generation must match the source generation.
Unknown rows have null weight and an empty factors object. A known zero
weight is distinct from an unknown weight. Blocked rows retain their input
weight for diagnosis and have no effective weight. Invalid rows raise an
error and are never converted to zero. A coverage count is the number of
unique physical rows expected in the stream. Complete coverage requires a
count and is a producer assertion about its declared population, including
zero, blocked and unknown rows. It does not establish a complete poker range
or complete positive mass.

## Decision context

The optional header field `decision` records the spot a range belongs to. An
absent field or `null` means the whole context is unknown. When present it has
exactly these members, and each member may be `null`, meaning unknown. Unknown
is never replaced by a default.

| Member | Value |
| --- | --- |
| `positions` | At least two distinct opaque position identifiers, such as `BTN` and `BB` |
| `actor` | The position whose range this is; it must be one of `positions` when both are known |
| `action_line` | Opaque action tokens before the decision, at most 256; an empty list means no prior action |
| `effective_stack` | `{"amount": a, "unit": "big_blinds"}` with a positive finite amount |
| `rake` | `{"fraction": f, "cap": c}` with 0 ≤ f < 1; `cap` is null (none or unknown) or an amount in big blinds |

Identifiers follow the same rule as elsewhere: no paths and no player names.
The decision context describes the spot. It does not bind the rows, and the
reader does not derive any weight from it. Strategy imports still identify the
node and action through `context`, and their evidence through `weights`.

## Weights and evidence

| Kind | Unit | Meaning |
| --- | --- | --- |
| `relative_mass` | relative | Nonnegative mass in a common arbitrary scale |
| `physical_multiplicity` | combos | Nonnegative integer count of disjoint occurrences |
| `verified_reach` | probability | Realization reach in [0, 1] under the bound policy |
| `action_frequency` | fraction | Selected action probability in [0, 1] |

The factors are `multiplicity`, `reach` and `action_frequency`.
`applied_factors` names factors already included in the weight.
`multiply_by` names the factors supplied in each known row's `factors`
object. The lists cannot overlap. Typed weights include their corresponding
factor and no others. Relative mass may already include declared factors.
An action frequency by itself has no effective mass. A caller must supply
reach or multiplicity to obtain a mass. The reader never normalizes weights
or silently multiplies by a factor twice.

Evidence for reach and action frequency is mandatory whenever either factor
is used. The caller supplies `verify_evidence(kind, digest, source, context)`
and must return True after checking the referenced artifact, generation,
context and action as applicable. Missing or unverified evidence fails
before rows are read. The reader cannot verify external artifacts itself.
Strategy imports require evidence for reach or frequency and always reject
duplicate physical hands. Manual max overlap is available only for plain
relative mass with no factors. It takes the maximum for each physical hand
and rejects duplicates involving unknown weights.

## Reading

`open_exchange(lines, expected_generation=..., verify_evidence=...)` returns
a validated header and an iterator of immutable `HandRow` values. Rows carry
canonical cards, status, input weight and effective weight. Consume the
entire iterator to validate the final coverage count. A streaming consumer
must discard its partial result on any error. Duplicate detection uses one
bit per possible physical hand. Manual max requires
`read_exchange`, which returns a header and a sorted tuple after validating
the entire stream. This function also supports the reject policy.
`encode_exchange` streams canonical JSONL from row dictionaries under the
reject policy. Exhaust it and discard partial output on error.

`ExchangeError` has a stable `code` and `location`. Codes include
`version`, `variant`, `width`, `split_rule`, `profile`, `cards`,
`duplicate_card`, `duplicate_hand`, `generation`, `evidence`,
`double_weight`, `weight`, `coverage` and `overlap_policy`.
Malformed JSON, unsupported fields and invalid identifiers are rejected.

## Strategy exports

`adapt_strategy_rows(header, rows, native_binding=...)` converts concrete
`pe-strategy-analysis-row/v1` records to exchange lines. The trusted binding
manifest supplies variant, profile, generation, source digest and the complete
native decision context. Its variant mapping must be verified by the caller.
The adapter checks the board, deck, source, full context, reach provenance,
selected action and frozen policy. It accepts verified realization reach
only. Abstract keys, unit fallback, counterfactual reach and incomplete
contexts are refused. Pass the resulting lines to `open_exchange` or
`read_exchange` with an independent evidence verifier. A source digest and
a context hash alone cannot establish that an artifact is authentic.

## Capability matrix

| Variant | Private cards | Split | Profile | Exchange v1 |
| --- | --- | --- | --- | --- |
| Hold’em | 2 | High | none | supported |
| Short Deck | 2 | High | trips-first or straight-first, explicit | supported |
| PLO4 | 4 | High | none | supported |
| PLO4 Hi-Lo 8 | 4 | High and qualified Low | none | supported |
| PLO5 | 5 | High | none | supported |
| PLO5 Hi-Lo 8 | 5 | High and qualified Low | none | supported |
| PLO6 | 6 | High | none | supported |

The Short Deck profile identifiers are
`short_deck_trips_first_v1` and `short_deck_straight_first_v1`.
Every variant can be exchanged on every street, preflop included. Exchange
support describes validation and transport. Distribution evaluation needs a
board, so a preflop stream is transported but not classified; distribution
evaluation and installed-wheel certification are tracked separately.

## Verification

Run the following checks from the repository root.

```sh
python -m pytest -q tests/test_python_range_exchange.py
python tools/check_range_exchange_mutations.py
```

The mutation runner checks a baseline and six isolated source mutations.
It reports survivors and failed runs separately from detected mutations.
