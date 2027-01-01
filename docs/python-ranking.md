# Explicit Python showdown rankings

`PokerEval.rank(rule, hand, board=None, *, version=1)` ranks known cards.
The API is additive. Existing `best("hi", ...)` and `best("low", ...)`
retain their historical behavior. In particular, `best("low", ...)` is
Eight-or-Better, not unrestricted A-5.

```python
from pokereval import PokerEval

pe = PokerEval()
a = pe.rank("low_27", ["As", "2d", "3c", "4h", "5s"])
b = pe.rank("low_27", ["Kc", "Kd", "3h", "4s", "6s"])
assert a["value"] < b["value"]
assert pe.rank("low_8", ["9c", "8h", "6d", "3s", "2c"])["status"] == "unqualified"
capabilities = pe.ranking_capabilities(version=1)
```

## Rules

Rule names and aliases are case-insensitive. A hand without a board contains
5–7 distinct cards, except for Badugi. Supplying a nonempty board for high or
Eight-or-Better selects Omaha semantics, exactly two hole cards and three board
cards. Omaha accepts 4–6 hole cards and 3–5 board cards. No other rule accepts
a board. An empty board is equivalent to no board.

| Canonical rule | Aliases | Ace and qualifier | Order |
| --- | --- | --- | --- |
| `high` | `hi`, `standard_high` | Ace high, A-2-3-4-5 straight allowed | Higher wins |
| `low_8` | `eight_or_better`, `a5_8` | Ace low, five distinct ranks eight or lower | Lower wins |
| `a5` | `a5_low`, `ace_to_five` | Ace low, no qualifier, straights and flushes ignored | Lower wins |
| `razz` | `a5_razz` | Same A-5 ranking, best five of 5–7 cards | Lower wins |
| `low_27` | `27`, `27_lowball`, `lowball27` | Ace high, straights and flushes penalized, no qualifier | Lower wins |
| `razz_27` | `27_razz` | Same 2-7 ranking, best five of 5–7 cards | Lower wins |
| `badugi` | `classic_badugi` | Ace low, exactly four dealt cards, best subset with distinct ranks and suits | Lower wins |

For 2-7, A-2-3-4-5 is ace-high, and a suited A-2-3-4-5 is an ace-high
flush. A real straight or straight flush remains penalized. For A-5, the
wheel is the best unpaired low. Badugi first prefers more cards, then
compares ranks from highest to lowest.

## Results and errors

A result is a dictionary with `version`, canonical `rule`, `status`,
`value`, `direction` and `cards`. Status is `evaluated`, `unqualified`
or `insufficient_cards`. A successful result contains an integer value and
the selected card IDs. Selected cards are not guaranteed to be in rank
order. Equally ranked hands have equal values, regardless of suits. Compare
values only within the same canonical rule and API version. The numeric
encoding is opaque and must not be used as a persistent cross-release format.

Unqualified and insufficient results have `value=None` and `cards=[]`.
A valid short hand or short Omaha board is insufficient. Too many cards,
duplicates, unknown placeholders (`__` or 255), and a board for a rule that
does not accept one raise `ValueError`. Invalid types raise `TypeError`.
Unknown rules and unsupported versions raise `NotImplementedError`.
Cards may be standard two-character strings or integer card IDs as described
in the `PokerEval` class documentation.

## Capability discovery

`PokerEval.ranking_capabilities(version=1)` returns a new dictionary with
`version` and `rules`. Each canonical rule describes its aliases,
direction, hand-card bounds, Omaha-board support and bounds, operation flags and
`legacy_games`. The latter lists the historical game names for which
`winners` and `poker_eval` provide exact and sampled equity. Those APIs
retain their own dealing rules, board sizes and argument validation.
A ranking capability alone does not imply an equity game. For example,
`razz_27` supports known-card ranking and has no corresponding equity game.
Short Deck and Badacey/Badeucey profiles are exposed as separate explicit
profiles: see [python-split-draw.md](python-split-draw.md) for the split draw
components. Badeucey ranks its Badugi half with the ace high (5-4-3-2 best),
unlike classic Badugi and Badacey (4-3-2-A best).

The legacy `winners` and `poker_eval` accept game names, not canonical
rule IDs. Their return formats and behavior remain unchanged. A listed
game can use a different number of dealt cards than the generic rank rule.
The `omaha_cards` field gives separate hand and board bounds when supported,
and is `None` otherwise.
For example, Hold'em accepts two hole cards with a board, whereas
`rank("high", hand, board)` uses Omaha rules. For Hold'em ranking, pass
the combined 5–7 cards as the hand.

## Consumer migration and regression vectors

The versioned [Wave 1 vectors](../tests/fixtures/wave1-ranking-v1.json)
contain rule-specific reference keys and exact seat shares. Low keys sort
ascending. A `null` key denotes an unqualified low. Badugi keys start with
the negative number of selected cards, followed by descending ace-low ranks.
Short Deck counts are wins, ties and losses for the hero over 406 runouts.
These keys are reference data, independent of the opaque API values.

For HandsStove (#1581), query the installed API version and capabilities
before ranking complete known cards. Map A-5 draw to `a5`, 2-7 draw to
`low_27`, 2-7 Razz to `razz_27`, and ordinary Razz to `razz`. Preserve the
distinction between insufficient evidence, unsupported rules and an
unqualified low. Retain the room's original description and provenance.
Verify fresh import, duplicate import and SQL reload against the same vectors
before enabling the new display. Keep payout allocation under #1505.

Short Deck profiles (#764) and simultaneous Badacey/Badeucey components
(#765, corrected for the ace-high Badeucey Badugi half in #985) have their own
explicit profiles. Room and date selection (#1594) and
fpdb-new profile selection (#397) require independently evidenced rules.
Use the Short Deck vectors for #396 parity checks and keep unknown profiles
unavailable. No consumer dependency pin is changed here.
