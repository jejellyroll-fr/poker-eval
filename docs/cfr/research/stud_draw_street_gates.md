# Per-street gates for Stud high, Razz, Badugi and 2-7 triple draw

Issue: #534. This file covers the first acceptance item: per-street gates and
independent reference fixtures for the four games.

- Source of truth: `docs/cfr/research/stud_draw_street_gates.json`.
- Generated C fixture: `tests/fixtures/stud_draw_street_gates.h`.
- Check: `tests/test_stud_draw_street_gates.c`.
- Regenerate: `python3 scripts/research/generate_stud_draw_street_gates.py`.
- Stale check: `python3 scripts/research/generate_stud_draw_street_gates.py --check`.

## How to read a status

| Status | Meaning |
| --- | --- |
| `tested` | A test in this repository checks the row against an independent reference, and the test runs in CI. |
| `supported_not_certified` | The code path exists, but no independent reference checks it. |
| `unsupported` | The repository has no code for this row, so a solver cannot rely on it. |
| `failed` | A test checks the row and it disagrees with the reference. |

The fixture is the machine-readable matrix. `tests/test_stud_draw_street_gates.c`
asserts that every row carries a known status and that the engine's own game
parameters agree with the fixture, so a change in the engine or in the document
that the other side does not see fails the build.

## Streets

Rows read left to right: cards dealt on the street, how many are hidden and
visible to the other players, how many cards a player may replace, and the bet
size. Stud streets deal one card to each player in seat order. Draw streets deal
nothing; they only let a player replace cards.

### 7-card Stud High

| Street | Dealt | Hidden | Visible | Draws | Bet | Action |
| --- | --- | --- | --- | --- | --- | --- |
| third | 3 | 2 | 1 | 0 | small, or big with an open pair | lowest up card brings in |
| fourth | 1 | 0 | 1 | 0 | small, or big with an open pair | highest up hand |
| fifth | 1 | 0 | 1 | 0 | big | highest up hand |
| sixth | 1 | 0 | 1 | 0 | big | highest up hand |
| seventh | 1 | 1 | 0 | 0 | big | highest up hand |

Showdown: best 5 of 7 cards, standard high rules.

### Razz

| Street | Dealt | Hidden | Visible | Draws | Bet | Action |
| --- | --- | --- | --- | --- | --- | --- |
| third | 3 | 2 | 1 | 0 | small, or big with an open pair | highest up card brings in |
| fourth | 1 | 0 | 1 | 0 | small, or big with an open pair | best low board |
| fifth | 1 | 0 | 1 | 0 | big | best low board |
| sixth | 1 | 0 | 1 | 0 | big | best low board |
| seventh | 1 | 1 | 0 | 0 | big | best low board |

Showdown: A-5 low, best 5 of 7 cards, aces low, straights and flushes ignored.

### Badugi

| Street | Dealt | Hidden | Visible | Draws | Bet | Action |
| --- | --- | --- | --- | --- | --- | --- |
| deal | 4 | 4 | 0 | 0 | none | none |
| bet1 | 0 | 0 | 0 | 0 | small | left of the button |
| draw1 | 0 | 0 | 0 | up to 4 | none | none |
| bet2 | 0 | 0 | 0 | 0 | small | left of the button |
| draw2 | 0 | 0 | 0 | up to 4 | none | none |
| bet3 | 0 | 0 | 0 | 0 | big | left of the button |
| draw3 | 0 | 0 | 0 | up to 4 | none | none |
| bet4 | 0 | 0 | 0 | 0 | big | left of the button |

Showdown: the largest set of cards with distinct ranks and distinct suits. A
four-card badugi beats a three-card badugi. Ties compare the highest card, then
the next, ace low.

### 2-7 Triple Draw

| Street | Dealt | Hidden | Visible | Draws | Bet | Action |
| --- | --- | --- | --- | --- | --- | --- |
| deal | 5 | 5 | 0 | 0 | none | none |
| bet1 | 0 | 0 | 0 | 0 | small | left of the button |
| draw1 | 0 | 0 | 0 | up to 5 | none | none |
| bet2 | 0 | 0 | 0 | 0 | small | left of the button |
| draw2 | 0 | 0 | 0 | up to 5 | none | none |
| bet3 | 0 | 0 | 0 | 0 | big | left of the button |
| draw3 | 0 | 0 | 0 | up to 5 | none | none |
| bet4 | 0 | 0 | 0 | 0 | big | left of the button |

Showdown: 2-7 low, ace high, straights and flushes count against the hand.

## Gate matrix

| Gate | 7-Stud | Razz | Badugi | 2-7 TD |
| --- | --- | --- | --- | --- |
| game parameters | tested | tested | tested | tested |
| showdown | tested | tested | tested | tested (5 cards) |
| draw chance outcomes | n/a | n/a | tested | tested |
| draw legality | n/a | n/a | tested | tested |
| bring-in | unsupported | unsupported | n/a | n/a |
| street order and betting | unsupported | unsupported | unsupported | unsupported |
| player cap | engine does not cap | engine does not cap | unsupported | unsupported |
| deck exhaustion and reshuffle | unsupported | unsupported | unsupported | unsupported |

## What the test checks

`tests/test_stud_draw_street_gates.c` writes its reference from the rules and
does not call the code it checks:

- **Stud high.** For 400 random seven-card hands, the evaluator on seven cards
  equals the best of the 21 five-card evaluations.
- **Razz.** For 500 random pairs of five-card hands, the A-5 evaluator orders
  the pair the same way as a reference written from the rules. For 300 random
  seven-card hands, the value on seven cards equals the best of its 21
  five-card subsets, so the seven-card path really returns a five-card hand.
- **2-7 triple draw.** For 500 random pairs of five-card hands, the order
  matches a reference that applies the 2-7 rules (ace high, straight and flush
  count against the hand). The test also asserts that the evaluator returns
  `LowHandVal_NOTHING` for seven cards, which is why the 7-card row is
  unsupported.
- **Badugi.** For 500 random four-card and five-card hands, the size of the
  best badugi equals the size found by a reference that tries every subset with
  distinct ranks and suits. The #595 case `6d 6s 9h 7s` must give a three-card
  badugi, and a hand that is already a four-card badugi must keep four cards.
- **Draw chance.** For Badugi and 2-7, every discard count from 0 to the hand
  size must give `C(52 - kept, discarded)` outcomes, because the discarded cards
  return to the deck. Each outcome replaces exactly the discarded cards, never a
  kept card, and keeps the hand size.
- **Draw legality.** A discard outside the hand, an oversized hand and an empty
  hand are rejected.

## Holes

These are the rows a solver cannot use today. Each one needs code before it can
get a gate:

1. **No street state machine.** `pe_draw_chance` models one draw round. Nothing
   models the three draw rounds, the betting between them, or the Stud street
   order. The only Stud solver code is a river adapter that starts from seven
   known cards.
2. **No bring-in.** No code picks the lowest or highest up card, applies the
   suit order for ties, or forces the bring-in bet.
3. **No betting rules for these games.** Fixed-limit small and big bets, the
   open-pair big bet on third and fourth street, and the raise cap are absent
   from `src/`.
4. **No player cap.** The six-player cap of the draw games is a rule only. The
   engine parameters record the hand size, not the seat count.
5. **No deck accounting.** Nothing checks that the deck has enough cards for the
   remaining players and draws, and nothing reshuffles. With six players the
   draw games can run out of cards.
6. **No 7-card 2-7 evaluator.** `TripleDraw_27_EVAL_N` returns
   `LowHandVal_NOTHING` unless the hand has exactly five cards, so the best 5 of
   7 path exists for A-5 (`StdDeck_Lowball_EVAL`) but not for 2-7.
7. **No split-pot gate.** Badugi Hi/Lo and the Stud Hi/Lo games have no gate in
   this file. Splitting the pot is untested here.
8. **Draw replacement sampling is one round only.** The test checks the outcome
   set of one round. It does not check that several players drawing from one
   deck see the same remaining cards.
