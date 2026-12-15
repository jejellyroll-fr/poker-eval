# Per-street gates for Stud high, Razz, Badugi and 2-7 triple draw

Issue: #534. This file covers the first acceptance item: per-street gates and
independent reference fixtures for the four games.

- Source of truth: `docs/cfr/research/stud_draw_street_gates.json`.
- Generated C fixture: `tests/fixtures/stud_draw_street_gates.h`.
- Check: `tests/test_stud_draw_street_gates.c`,
  `tests/test_stud_street_state_machine.c`,
  `tests/test_stud_hand.c` and
  `tests/test_draw_street_state_machine.c`.
- Code under test: `include/poker_eval/engine/stud_streets.h`,
  `src/engine/stud_streets.c` (Stud streets, bring-in, action order),
  `include/poker_eval/engine/stud_betting.h`, `src/engine/stud_betting.c`
  (fixed-limit betting and the whole-hand Stud driver), and
  `include/poker_eval/engine/draw_streets.h`, `src/engine/draw_streets.c`
  (draw streets and their betting rounds).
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

The test also reads two street columns. The `bet` column is compared with
`PeStud_AllowedBets`, and the third-street `action` column with
`PeStud_BringInSeat`: the row says `lowest_up_card_brings_in` or
`highest_up_card_brings_in`, and the test builds a hand where the lowest and
the highest up card sit on different seats. The fixture and the engine must pick
the same seat, for Stud high and for Razz. A rule that moves on one side alone
fails the build. The Razz mismatch came from this gap: the table said highest,
the code took the lowest, and nothing compared them.

## Streets

Rows read left to right: cards dealt on the street, how many are hidden and
visible to the other players, how many cards a player may replace, and the bet
size. Stud streets deal one card to each player in seat order. Draw streets deal
nothing; they only let a player replace cards.

### 7-card Stud High

| Street | Dealt | Hidden | Visible | Draws | Bet | Action |
| --- | --- | --- | --- | --- | --- | --- |
| third | 3 | 2 | 1 | 0 | small | lowest up card brings in |
| fourth | 1 | 0 | 1 | 0 | small, or big with an open pair | highest up hand |
| fifth | 1 | 0 | 1 | 0 | big | highest up hand |
| sixth | 1 | 0 | 1 | 0 | big | highest up hand |
| seventh | 1 | 1 | 0 | 0 | big | highest up hand |

Showdown: best 5 of 7 cards, standard high rules.

### Razz

| Street | Dealt | Hidden | Visible | Draws | Bet | Action |
| --- | --- | --- | --- | --- | --- | --- |
| third | 3 | 2 | 1 | 0 | small | highest up card brings in |
| fourth | 1 | 0 | 1 | 0 | small, or big with an open pair | best low board |
| fifth | 1 | 0 | 1 | 0 | big | best low board |
| sixth | 1 | 0 | 1 | 0 | big | best low board |
| seventh | 1 | 1 | 0 | 0 | big | best low board |

Showdown: A-5 low, best 5 of 7 cards, aces low, straights and flushes ignored.

### Badugi

| Street | Dealt | Hidden | Visible | Draws | Bet | Action |
| --- | --- | --- | --- | --- | --- | --- |
| deal | 4 | 4 | 0 | 0 | none | none |
| bet1 | 0 | 0 | 0 | 0 | small | left of the big blind |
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
| bet1 | 0 | 0 | 0 | 0 | small | left of the big blind |
| draw1 | 0 | 0 | 0 | up to 5 | none | none |
| bet2 | 0 | 0 | 0 | 0 | small | left of the button |
| draw2 | 0 | 0 | 0 | up to 5 | none | none |
| bet3 | 0 | 0 | 0 | 0 | big | left of the button |
| draw3 | 0 | 0 | 0 | up to 5 | none | none |
| bet4 | 0 | 0 | 0 | 0 | big | left of the button |

Showdown: 2-7 low, ace high, straights and flushes count against the hand. A
hand bigger than five cards plays its best five cards, as in the Stud games.

## Gate matrix

| Gate | 7-Stud | Razz | Badugi | 2-7 TD |
| --- | --- | --- | --- | --- |
| game parameters | tested | tested | tested | tested |
| showdown | tested | tested | tested | tested (5 and 7 cards) |
| street card counts | tested | tested | n/a | n/a |
| bring-in | tested | tested | n/a | n/a |
| street order | tested | tested | tested | tested |
| fixed-limit betting | tested | tested | tested | tested |
| stacks and all-ins | tested | tested | tested | tested |
| whole-hand Stud driver and side-pot payout | tested | tested | n/a | n/a |
| player cap | engine does not cap | engine does not cap | tested | tested |
| deck exhaustion and reshuffle | unsupported | unsupported | unsupported | unsupported |

## The Stud street machine

`src/engine/stud_streets.c` holds the rules of the Stud high and Razz streets.
It does not bet and it does not evaluate the showdown.

- `PeStud_StreetDealt`, `PeStud_StreetHidden` and `PeStud_StreetVisible` give
the shape of each street: third deals three cards, two of them hidden; fourth
to sixth deal one up card; seventh deals one down card.
- `PeStud_DealUp` and `PeStud_DealDown` refuse a repeated card, a card outside
the deck, a folded seat, and any card past the shape of the current street.
- `PeStud_StreetComplete` is true when every live seat holds four up and three
down cards, as far as the street goes. `PeStud_AdvanceStreet` moves on only
when that holds, and the seventh street moves the hand to `SHOWDOWN`.
- `PeStud_BringInSeat` returns the seat that brings in. Stud high brings in the
  lowest up card and Razz the highest, because Razz is an ace-low game; the ace
  counts low in both. A tie goes to the suit: the lower suit brings in Stud high
  (clubs, diamonds, hearts, spades) and the higher suit Razz (spades first).
- `PeStud_FirstToAct` returns the first live seat clockwise after the bring-in
on third street. From fourth street on it returns the best board: the highest
board for Stud high, the best A-5 low board for Razz. A tie goes to the first
live seat clockwise from the dealer.

A board holds at most four cards, so a straight or a flush cannot appear in
it. Only the pairs change the order.

## The Stud betting rules

`src/engine/stud_betting.c` holds the fixed-limit rules that go with the
street machine. The rule helpers price bets and raises; the betting round
driver below moves chips and tracks stacks.

- `PeStud_DefaultBettingRules` gives $10/$20, a $2 ante, a $3 bring-in and a
  cap of three raises. `PeStud_BettingRulesValid` refuses a small bet that is
  not positive, a big bet below the small bet, a negative ante, a bring-in that
  is not positive or that reaches the small bet, and a negative cap.
- `PeStud_BetRoundPostBringIn` makes every seat owe the bring-in, and
  `PeStud_BetRoundComplete` lifts it to the unit of the street. A completion is
  not a raise: it does not change `raises`, so the cap still offers its full
  number of raises. No raise is possible over a bring-in, because the bring-in
  is not a bet, and `PeStud_BetRoundOpen` refuses third street, so a bet cannot
  stand in for the bring-in either.
- `PeStud_StreetBet` gives the unit of the street: the small bet on third and
  fourth street, the big bet on fifth to seventh.
- `PeStud_OpenPair` is true on fourth street when a live seat shows two up
  cards of one rank. A hidden pair does not count, and neither does a pair
  held by a folded seat. Third street shows one card per seat, so no pair can
  show there.
- `PeStud_AllowedBets` returns the sizes a bet or a raise may use: the small
  bet alone, or the small and the big bet when an open pair shows on fourth
  street.
- `PeStud_BetRoundInit`, `PeStud_BetRoundOpen` and `PeStud_BetRoundRaise`
  track one round. Init copies the rules, so a later change to the caller's
  copy cannot change the cap or the sizes. Once a player uses the big amount,
  every later bet and raise in that round uses the big amount. A round holds
  one bet and at most `raise_cap` raises. A round copies the bring-in on third
  street only, so a round on another street cannot post one.
- `PeStud_BetRoundCall` gives the amount a seat still owes, and
  `PeStud_BetRoundCanRaise` says whether the cap leaves room for one more
  raise.

`tests/test_stud_betting.c` checks this against its own reference: the default
rules and their refusals, the unit of every street, seven anchor boards for the
open pair, the cap with three different caps, the big amount inside a round,
the call amounts, the ante and the bring-in, a completion that uses no raise of
the cap, and 500 random fourth-street boards.

## The betting round driver

`PeStud_BetDriverInit` starts a round with `PeStud_FirstToAct` as the first
seat to act, and refuses third street. `PeStud_BetDriverInitThirdStreet` starts
the third street round: every seat posts the ante, the bring-in seat posts the
bring-in, and the action starts on that seat. The driver keeps the ante apart
from `committed`, because the ante is dead money: a seat matches the bring-in
and the calls, not the ante.
`PeStud_BetDriverInitStacks` and `PeStud_BetDriverInitThirdStreetStacks` do
the same with one stack per seat. A NULL stack list gives every seat
`PE_STUD_STACK_UNLIMITED`, the round without chips, so the older calls keep
their behavior. A negative stack is refused. The driver fields `stack[]`,
`put_in[]` and `pot` then track the chips of the round: `stack[]` is what a
seat has left and 0 means all-in, `put_in[]` is what a seat paid this round
including its ante, and `pot` is the ante plus every chip paid this round.
The driver conserves chips: every stack plus the pot equals the chips the
seats started with.
`PeStud_BetDriverCheck`, `Call`, `Bet`, `Complete`, `Raise` and `Fold` take an
action for the seat whose turn it is and move the action clockwise to the next
live seat with chips. A bet or a raise makes every other live seat act again.
The round closes, and `PeStud_BetDriverToAct` returns -1, when fewer than two
live seats remain or every live seat with chips has acted and put in the same
amount. An all-in seat keeps its hand, but it never acts and does not block
the close. On the later streets, when fewer than two live seats have chips
left, no seat acts and the round starts closed. On third street, a bring-in
seat that is all-in for less leaves the next live seat to call the bring-in.

A call takes no more than the stack, so a seat that cannot cover goes all-in
for less; `PeStud_BetDriverOwed` never returns more than the stack. A bet, a
completion and a raise are full bets: a short seat can check, call or fold,
and a refused action changes nothing. On third street a short stack posts what
it holds for the ante or the bring-in and goes all-in; a short bring-in does
not lower the 3 chips the other seats must call.

A fold that leaves one live seat closes the round, even when that seat has not
matched the bring-in of the seat that folded. A seat must still call or fold a
bet from an all-in seat, because that seat is live and its committed amount is
below the bet.

`tests/test_stud_bet_driver.c` checks this against its own reference: three
checks close a street with no bet, a bet and two calls close it, a raise sends
the action back to the bettor, a fold to one live seat closes the round, the
raise cap holds, fifth street runs the big bet, third street starts at the
bring-in and a completion uses no raise of the cap, actions that do not fit
are refused, and 300 random rounds close as the rules say. It also checks the
stacks: the ante leaves the stack but never enters `committed`, a short
bring-in and a short ante go all-in, a short call takes the whole stack and
skips the seat, a short stack cannot open a bet or raise but can call all-in,
a short all-in call does not reopen the action, and 300 random rounds conserve
every chip and close.

## The whole-hand Stud driver

`pe_stud_hand_t` in `stud_betting.h` walks one Stud high or Razz hand from third
street to the showdown on the same stacks. The hand owns `state`, which holds
the cards, the folded seats, the dealer and the game. The fields `stack[]`,
`put_in[]` and `pot` are the totals of the whole hand, while the embedded
`driver` runs the current street's betting round.

- `PeStud_HandInit` starts on third street with a copy of the rules. It refuses
  an invalid game or rules, a seat count outside two to eight, and a negative
  stack. The dealer wraps, and a NULL stack list gives every seat no chip limit.
- `PeStud_HandDealUp` and `PeStud_HandDealDown` deal the cards of the current
  street to the live seats. They refuse a call while a street is betting or at
  the showdown, and they pass the existing card checks: no repeat, no card
  outside the deck, and no card to a folded seat. When the last card of a street
  is in, the betting round starts by itself. Third street posts the ante for
  every live seat and the bring-in for its seat; the other streets start at
  `PeStud_FirstToAct` and keep the open-pair option on fourth street.
- `PeStud_HandToAct`, `PeStud_HandOwed` and `PeStud_HandRoundClosed` read the
  active round. `PeStud_HandCheck`, `Call`, `Bet`, `Complete`, `Raise` and
  `Fold` take an action with the same rules as the round driver. A fold also
  marks the seat folded in `state.folded`, so it gets no later card and cannot
  win. An all-in seat stays live, gets every later card and is skipped by the
  action. The stacks and the pot pass from street to street, and the hand
  conserves every chip.
- `PeStud_HandAdvance` moves to the next street only when the current street is
  complete and its betting round is closed. When fewer than two live seats
  remain it goes straight to `SHOWDOWN`; the seventh street also moves to
  `SHOWDOWN`.
- `PeStud_HandShowdown` pays the pot out at the showdown. It takes the place of
  each seat, 1 for the best hand, because the driver does not rank the hands.
  A folded seat is out whatever place it has, and a live seat needs a place.
  The pot is paid in layers: a seat wins at most what it put in, so a short
  all-in seat takes the main pot it covered and cannot reach the side pot above
  it. Each layer goes to the live seat with the best place that reached it,
  and tied seats share the layer. When a layer does not divide, every chip left
  over goes to the first tied seat clockwise from the dealer, with folded seats
  passed over. Folded chips stay in the layers their contributions reached,
  and a layer that no live seat reached goes to the best live seat. The
  winnings go back on the stacks, a pile with no limit stays at the top of the
  stack, and the pot falls to zero. A call outside the showdown, an empty pot,
  a NULL place list and a live seat with a place below 1 are refused and pay
  nothing.

`tests/test_stud_hand.c` checks this against its own reference: a full
three-handed Stud high hand with the bring-in completed and small and big bets
on every street, a full Razz hand with the highest up card bringing in, a
fourth-street open pair that bets the big amount, short all-in seats in both
games that take the main pot but not the side pot, a heads-up bring-in fold
that ends the hand without a call, a heads-up bring-in that is all-in for the
ante and still gets every later card, a tied pot where the odd chip goes clockwise
from the dealer, a three-way tie with a folded seat passed over, a folded seat
whose ante is dead money and whose place wins nothing, a pile with no limit
that stays at the top of the stack, the refusals, and 200 random whole hands
whose chips and side-pot payouts match the reference. The test also reads the
fixture and checks that the `whole_hand` gate of both Stud games is marked
`tested`.

## The draw street machine

`src/engine/draw_streets.c` holds the street order of Badugi and 2-7 triple
draw, the fixed-limit betting between the draws, and the payout at the
showdown. It does not evaluate the showdown: the caller gives the place of each
seat, and the module pays the pot out.

A hand has nine steps, in this order: `deal`, `bet1`, `draw1`, `bet2`, `draw2`,
`bet3`, `draw3`, `bet4`, `showdown`. The deal gives four cards in Badugi and
five in 2-7, one card at a time clockwise from the seat left of the button.
The first two betting rounds use the small bet, the last two the big bet. The
default rules are $5/$10 blinds, $10/$20 limits and a cap of three raises.

The deal posts the blinds before `bet1`: the seat left of the button posts the
small blind and the seat after it the big blind. With two seats the button
posts the small blind, because the button acts first before the draw. The big
blind is the opening bet of `bet1`, so that round starts with a call, a fold or
a raise, and it starts on the first live seat after the big blind. The other
rounds start on the first live seat after the button.

- `PeDraw_HandInit` starts the hand. It refuses an unknown variant, invalid
  rules, a seat count outside two to six, and a negative stack. It takes one
  stack per seat, and a NULL stack list gives every seat no chip limit. The
  six-seat cap of both games is now a refusal, not only a rule in this
  document.
- `PeDraw_HandDeal` deals one card to `PeDraw_HandDealSeat`. It refuses a card
  outside the deck, a card a seat already holds, and a call outside the deal.
  The last card of the deal posts the blinds and opens `bet1`.
- `PeDraw_HandToAct`, `PeDraw_HandOwed`, `PeDraw_HandCheck`, `Call`, `Bet`,
  `Raise` and `Fold` run one betting round. A plain bet is refused in `bet1`,
  where the big blind already is the bet. The big blind may check when every
  other seat called. A round closes as soon as every live seat with chips left
  has acted and matched. One live seat with chips left closes it, and the next
  advance goes straight to the showdown.
- A seat plays a stack. A blind above the stack posts the whole stack, and the
  opening bet of `bet1` stays the big blind, so a short blind does not lower
  it. A call that costs more than the stack puts the whole stack in and leaves
  the seat all-in with an empty `stack[]`: the seat never acts again, but it
  still draws and keeps its hand to the showdown. A bet and a raise must be a
  full bet, so a short seat can only check, call or fold. A seat owes no more
  than it holds. When fewer than two seats have chips left, no seat acts and
  the round is closed as it starts.
- `PeDraw_HandDrawSeat`, `PeDraw_HandDiscard` and `PeDraw_HandReplace` run one
  draw round. Seats draw clockwise from the seat left of the button. A seat
  may throw only cards of its own hand, and may take back only cards that no
  seat holds. A card it threw away can come back, as in `draw_chance.h`. An
  empty discard is a stand pat.
- `PeDraw_HandRoundDraws` gives the number of cards a seat replaced on the
  current draw round. This count is public: a solver reads it to know how many
  cards the other seats took. It goes back to zero at the start of each draw
  round, so during the betting round that follows a draw it still holds that
  draw round's counts. `draws[]` keeps the total over the whole hand. The
  function returns -1 when the count means nothing: for an unknown seat, in
  the deal and in bet1, before the first draw round starts, and during a draw
  round for a seat that has not drawn yet. A stand pat is a real count of 0.
- `PeDraw_HandAdvance` moves on only when the current step is complete. The
  last dealt card opens `bet1` by itself, so the call does nothing during the
  deal.
- `PeDraw_HandShowdown` pays the pot out. It takes the place of each seat, 1
  for the best hand, because the module does not evaluate hands. A folded seat
  is out, whatever place it has, and a live seat needs a place. The pot is paid
  in layers: a seat wins from the others at most what it put in, so a short
  all-in seat takes the main pot it covered and cannot reach the side pot above
  it. A layer goes to the live seats with the best place that put in enough to
  reach it. Seats that tie share their layers. When a layer does not divide,
  every chip left over goes to one seat: the first tied seat left of the button,
  with the folded seats passed over. The chips of the folded
  seats are dead money: they join the lowest layer. No layer is ever left without
  a live seat, because the seat with the highest total is always live: a seat
  folds only to a bigger bet, so the last raise cannot fold. The winnings go back
  on the stacks, a pile with no limit stays at the top of the stack instead of
  going over it, the pot falls to zero, and `put_in[]` keeps what each seat put
  in over the whole hand.

The module has no ante and no payout, so a pot stays in the hand and no seat
collects it. The blinds, the street order and the all-in follow the house game.

`tests/test_draw_street_state_machine.c` checks this against its own
reference, written from the rules:

- the nine steps and their bet sizes;
- the blinds on four seats: $5 and $10 posted before `bet1`, the big blind as
  the opening bet, `bet1` starting on the seat after the big blind and not on
  the seat after the button, the big blind checking its option, and no blind on
  `bet2`; heads-up, the button posts the small blind and acts first;
- a short stack: a small blind of $3 against a $5 blind, the all-in seat
  skipped in the action, a short big blind that does not lower the opening
  bet, a heads-up seat that calls all in for less because a raise needs a full
  bet, a seat that can check but not bet with 2 chips left, the pot after each
  short call, and a negative stack that `PeDraw_HandInit` refuses;
- the payout of a $26 pot where one seat is all in for $6: the main pot of $18
  goes to that seat, the $8 side pot to the best seat that reached it, and the
  stacks keep every chip; a $15 pot where the other two seats folded goes to the
  last seat in two layers and its dead chips come back; a $25 pot that two seats
  tie goes 7 and 8 then 5 each, so the chip left over by the first split goes to
  the first tied seat left of the button, not to the button; a $35 pot where
  three seats tie goes in 20 and 15, so the first layer pays 8, 6 and 6 and both
  chips left over go to the first tied seat left of the button, past the folded
  seat; a pile with no limit
  stays at the top of the stack; a second payout, a NULL hand, a NULL places
  array, a wrong step and a live seat with no place all pay nothing; a folded
  seat with the best place still wins nothing;
- a full three-handed Badugi hand: twelve cards dealt in order, the blinds and
  four betting rounds closed, one card drawn by each seat, a stand-pat round, a
  two-card draw, and the showdown, with a pot of $180 and four cards per seat;
- a two-handed 2-7 hand with a raise, a re-raise and a call, plus a cap of one
  raise that refuses the second raise;
- folds that leave one live seat and end the hand;
- the public draw count of each round: -1 before the first draw and for a
  seat that has not drawn yet, then a two-card draw, a stand-pat round that
  brings the count back to zero, and a five-card draw, with the totals over
  the hand kept apart from the round counts;
- draw legality: a card the seat does not hold, a second discard, a
  replacement count that does not match, a replacement in the seat's kept
  cards, and a replacement in another seat's hand are all refused;
- the seat count, the button wrap, a repeated card and a card outside the deck.

The test also reads the two draw games from the generated fixture. It checks
that the rows, the street names, the bet sizes and the action agree with the
machine: `left_of_big_blind` on `bet1`, `left_of_button` on the other rounds.
It also checks that the `street_order`, `betting` and `player_cap` gates are
`tested`. A change on one side alone fails the build.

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
  count against the hand). For 300 random pairs of seven-card hands, the order
  matches the same reference run over the 21 five-card subsets of each hand, so
  the evaluator really plays the best 5 of 7. Three anchor hands check the
  rules a seven-card path can get wrong: a hand that holds the 7-5-4-3-2 plus a
  king and a pair of kings keeps the value of the 7-5-4-3-2; 2-3-4-5-6-7 plays
  the 7-5-4-3-2 and not the 3-4-5-6-7 straight; and five clubs plus the nine of
  diamonds play the 9-5-4-3-2, because every five-card hand of clubs is a
  flush. A hand of four cards still returns `LowHandVal_NOTHING`.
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

- **Stud street machine.** `tests/test_stud_street_state_machine.c` checks the
  street shape and the action seat against its own reference:
  - the deal shape of every street agrees with the fixture, for Stud high and
    Razz;
  - the bring-in matches on every assignment of two and three distinct up
    cards from a 16-card reduced deck, and on 2,000 random deals from four to
    eight seats, folds included;
  - the action seat matches on 1,500 random hands across third to seventh
    street, both games, two to seven seats and every dealer seat;
  - a fifth up card, a repeated card, a card outside the deck, a folded seat
    and a seat outside the table are all refused;
  - the hand reaches `SHOWDOWN` only after seven cards per seat.

- **Whole-hand Stud driver.** `tests/test_stud_hand.c` checks the driver from
  street to showdown against its own reference:
  - a full Stud high hand and a full Razz hand on three stacks, with the ante,
    bring-in, completion and every street's bet size;
  - a short bring-in that goes all-in in both games: the main pot goes to the
    short seat when its place is best, the side pot goes only to a seat that
    reached it, and the all-in seat still gets every later card;
  - a tied pot of 15 that splits 8 and 7, with the odd chip to the first tied
    seat clockwise from the dealer;
  - a folded seat with the best place on paper that wins nothing, while its
    ante stays in the pot;
  - invalid hands, repeated cards, cards outside a round, showdown refusals
    and an empty pot;
  - 200 random two-to-seven-seat hands in both games whose stacks and layer
    payouts match an independent reference written in the test.

## Holes

These are the rows a solver cannot use today. Each one needs code before it can
get a gate:

1. **No showdown ranking inside either hand driver.** `src/engine/stud_betting.c`
   now walks a whole Stud hand over every street on one stack, puts seats all-in
   and pays the pot out in layers with a side pot for each level. The hand
   driver does not rank the hands: the caller gives the place of each seat.
   `src/engine/draw_streets.c` plays stacks, puts a seat all-in and pays the pot
   out the same way, with the odd chips to the first tied seat left of the
   button, and also takes the places from the caller.
2. **No deck accounting or reshuffle.** Eight seats need 56 cards from a 52-card
   deck on seventh street. Nothing models the short-deck rule for the last
   card, and nothing reshuffles. The state machine and the whole-hand Stud
   driver refuse a repeated card but cannot deal a legal eighth hand, so the
   driver's two-to-eight seat range cannot finish a three-card seventh street
   with eight seats.
3. **No ante.** The draw machine posts the blinds but no ante, so a hand is
   close to the house game and not equal to it.
4. **No split-pot gate.** Badugi Hi/Lo and the Stud Hi/Lo games have no gate in
   this file. Splitting the pot is untested here. Stud Hi/Lo also has no street
   gate: only Stud high and Razz use the street machine.
5. **Draw replacement sampling is one round only.** The machine refuses a
   replacement card that a seat already holds, but nothing samples several
   players drawing from one deck at once, and nothing checks the chance
   probabilities of a full hand.
6. **The street machines are not wired into a solver.** No adapter or CFR lane
   walks the Stud streets or the draw steps. The river adapters still start
   from known cards.
