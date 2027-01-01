# Stud and Draw solver capability matrix

Issue: #534. Generated from the variant metadata, the per-street
gates and the game parameter table. Do not edit by hand.

- Source data: `docs/cfr/research/stud_draw_variant_metadata.json`
- Per-street gates: `docs/cfr/research/stud_draw_street_gates.json` and
  `docs/cfr/research/stud_draw_street_gates.md`
- Regenerate: `python3 scripts/research/generate_stud_draw_capability_matrix.py`
- Stale check: `python3 scripts/research/generate_stud_draw_capability_matrix.py --check`

## Status vocabulary

| Status | Meaning |
| --- | --- |
| `tested` | A test in this repository checks this row against an independent reference, and the test runs in CI. |
| `supported_not_certified` | The code path exists, but no independent reference checks it. |
| `unsupported` | The repository has no code for this row, so a solver cannot rely on it. |
| `failed` | A test checks this row and it disagrees with the reference. |

A `tested` row has an independent reference in the repository and runs in
CI. `supported_not_certified` means code exists but no independent reference
checks it. `unsupported` means no code path exists. `failed` means a test
checks the row and disagrees; that test fails CI.

## Summary

- Variants: 20 (draw 13, stud 7)
- Variant lane statuses: tested 38, supported_not_certified 4, unsupported 23, failed 0
- Street gate statuses: tested 73, supported_not_certified 0, unsupported 9, failed 0
- Exact best-response statuses: tested 9, supported_not_certified 0, unsupported 11, failed 0
- Top-level lane statuses: tested 6, supported_not_certified 0, unsupported 1, failed 0

## Lanes

| Lane | Status | Scope | Variants | Limits |
| --- | --- | --- | --- | --- |
| Stud street and betting engine (`stud_street_engine`) | tested | 7-card Stud high, Stud Hi/Lo 8-or-better, Stud Hi/Lo no qualifier and Razz streets, bring-in, street order, fixed-limit betting, stacks and the whole-hand driver | 7stud_high, razz, 7stud_hilo8, 7stud_hilo_noqual | no deck reshuffle; showdown places come from the caller; split-pot payout is not part of the whole-hand driver |
| Draw street and betting engine (`draw_street_engine`) | tested | Badugi, 2-7 triple draw, A-5 triple draw, 2-7 single draw and 5-card draw high steps, draw legality, fixed-limit betting, stacks and the whole-hand driver | badugi, 27_triple_draw, 27_single_draw, 5draw_high_std, a5_triple_draw | no ante; the single draw games (2-7 single draw and 5-card draw high) have one draw round and two betting rounds (small, big); the street engine does not sample replacements (pe_draw_chance and the multi-seat chance test cover that separately); showdown places come from the caller |
| Multi-seat Draw replacement chance (`draw_multiplayer_chance`) | tested | one draw round at a time: sequential three-seat replacement from one deck with blocked hands, stand pat and multi-card replacements, returned discards | badugi, 27_triple_draw, 27_single_draw, 5draw_high_std, a5_triple_draw | chance only; the test walks three seats over three draw rounds (one draw round for the single draw games); no betting and no multi-round CFR solver |
| Heads-up Stud river CFR adapters (`stud_river_cfr_adapter`) | tested | 7-card Stud high, Stud Hi/Lo 8-or-better, Stud Hi/Lo no qualifier and Razz river games with known hands | 7stud_high, 7stud_hilo8, 7stud_hilo_noqual, razz | river only, known hands; the exact oracle uses one bet size, a raise cap of one and fixed hands; no full-street solver |
| Two-player one-draw CFR adapter (`draw_one_round_cfr_adapter`) | tested | one draw round with caller-supplied discard menus for Badugi, 2-7 draw games, A-5 triple draw and 5-card draw high | badugi, 27_triple_draw, 27_single_draw, 5draw_high_std, a5_triple_draw | one draw round only, no betting; the exact oracle covers several fixed starting hands, tied showdowns and discard sizes 0..hand size (exact walk 0..4 and the five-card discard by exact count plus deterministic sample, one seat drawing at a time); no multi-round solver; 5-card draw high is on the standard 52-card deck only |
| Full-street Stud/Draw CFR solver (`full_street_cfr_solver`) | unsupported | Stud or Draw street engines wired into a CFR traversal and best-response measurement | - | no adapter or CFR lane walks the Stud streets or the multi-round draw steps |
| Independent exact heads-up Stud/Draw oracle (`exact_hu_oracle`) | tested | exact best response and exact LP value comparison in finite heads-up Stud river (high, Hi/Lo 8-or-better, Hi/Lo no qualifier and Razz) and one-draw games | 7stud_high, 7stud_hilo8, 7stud_hilo_noqual, razz, badugi, 27_triple_draw, 27_single_draw, 5draw_high_std, a5_triple_draw | Stud river with fixed known hands; one-draw game with fixed hands, several starting hands, tied showdowns and 0..hand-size discards without betting (exact walk 0..4, five-card discard exact count plus sample); not a full-street Stud or Draw solver |

## Variants

| Variant | Enum | Family | Players | Cards | Street engine | Showdown | Solver | Exact BR | Empirical BR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 7-card Stud High (`7stud_high`) | `game_7stud` | stud | 2-8 | 7 | tested | tested | tested | tested | unsupported |
| Razz (`razz`) | `game_razz` | stud | 2-8 | 7 | tested | tested | tested | tested | unsupported |
| 7-card Stud Hi/Lo 8-or-better (`7stud_hilo8`) | `game_7stud8` | stud | 2-8 | 7 | tested | tested | tested | tested | unsupported |
| 7-card Stud Hi/Lo no qualifier (`7stud_hilo_noqual`) | `game_7studnsq` | stud | 2-8 | 7 | tested | tested | tested | tested | unsupported |
| Sökö (Canadian Stud) (`five_card_stud_soko`) | `game_soko` | stud | 2-8 | 5 | unsupported | supported_not_certified | unsupported | unsupported | unsupported |
| Asian / Spanish Stud (`asian_stud`) | `game_astud` | stud | 2-8 | 7 | unsupported | supported_not_certified | unsupported | unsupported | unsupported |
| Five-card Stud High (classic) (`five_card_stud_high`) | none | stud | 2-8 | 5 | unsupported | unsupported | unsupported | unsupported | unsupported |
| Badugi (`badugi`) | `game_badugi` | draw | 2-6 | 4 | tested | tested | tested | tested | unsupported |
| 2-7 Triple Draw (`27_triple_draw`) | `game_27_triple_draw` | draw | 2-6 | 5 | tested | tested | tested | tested | unsupported |
| A-5 Triple Draw (`a5_triple_draw`) | `game_a5_triple_draw` | draw | 2-6 | 5 | tested | tested | tested | tested | unsupported |
| 2-7 Single Draw (`27_single_draw`) | `game_lowball27` | draw | 2-6 | 5 | tested | tested | tested | tested | unsupported |
| 5-card Draw A-5 Lowball (`a5_single_draw`) | `game_lowball` | draw | 2-6 | 5 | unsupported | tested | unsupported | unsupported | unsupported |
| 5-card Draw High with joker (`5draw_high_joker`) | `game_5draw` | draw | 2-6 | 5 | unsupported | tested | unsupported | unsupported | unsupported |
| 5-card Draw Hi/Lo 8-or-better with joker (`5draw_hilo8_joker`) | `game_5draw8` | draw | 2-6 | 5 | unsupported | tested | unsupported | unsupported | unsupported |
| 5-card Draw Hi/Lo no qualifier with joker (`5draw_hilonq_joker`) | `game_5drawnsq` | draw | 2-6 | 5 | unsupported | tested | unsupported | unsupported | unsupported |
| 5-card Draw High (`5draw_high_std`) | `game_5draw_std` | draw | 2-6 | 5 | tested | tested | tested | tested | unsupported |
| 5-card Draw Hi/Lo 8-or-better (`5draw_hilo8_std`) | `game_5draw8_std` | draw | 2-6 | 5 | unsupported | tested | unsupported | unsupported | unsupported |
| 5-card Draw Hi/Lo no qualifier (`5draw_hilonq_std`) | `game_5drawnsq_std` | draw | 2-6 | 5 | unsupported | tested | unsupported | unsupported | unsupported |
| Badugi Hi/Lo (`badugi_hilo`) | `game_badugi_hilo` | draw | 2-6 | 4 | unsupported | supported_not_certified | unsupported | unsupported | unsupported |
| Archie Triple Draw Hi/Lo (`archie_triple_draw_hilo`) | `game_archie` | draw | 2-6 | 5 | unsupported | supported_not_certified | unsupported | unsupported | unsupported |

## Per-variant record

### 7-card Stud High

- id: `7stud_high`, enum: `game_7stud`, family: stud
- players: 2-8; deck: 52 cards, joker no; final hand: 7 cards, best 5
- betting rules: fixed-limit: small bet on third and fourth street, big bet on fifth to seventh; fourth street may use the big bet when an open pair shows; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; third street adds the bring-in and its completion; no draw action
- exposed cards: third street deals two down and one up; fourth to sixth deal one up; seventh deals one down; every up card is public
- hidden cards: two down on third street and one down on seventh street; hidden cards are private and still block the deck
- discard visibility: not applicable: Stud has no draw round
- replacement rules: none: a later street deals one new card to every live seat in seat order
- dead-card rules: every dealt card blocks the deck, including hidden cards and cards of folded seats; a repeated card is refused; no reshuffle or short-deck rule is modelled
- chance distribution: uniform deal without replacement from the remaining deck; the street engine takes supplied cards and does not sample a full-street chance tree
- payoff rules: showdown uses the best 5 of 7 cards; the whole-hand driver pays caller-supplied places in layers with side pots and the odd chip to the first tied seat clockwise from the dealer
- abstraction: none in the street or betting engines; river adapters expose their own bucket settings
- solver algorithm: no full-street CFR lane; only the heads-up river adapters stud_river_adapter, stud8_river_adapter (8-or-better and no qualifier) and razz_river_adapter exist
- exact best-response support: tested (tests/test_stud_exact_hu_oracle.c compares the river adapter with an independent exact best response and DCFR value on fixed hands)
- empirical best-response support: unsupported (no bounded Stud sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to eight seats; a 52-card deck cannot finish seventh street with eight seats (56 cards needed) and no reshuffle is modelled
- limits: no deck reshuffle or short-deck rule; the whole-hand driver takes the showdown places from the caller
- per-street gates: `7stud.params` tested, `7stud.showdown` tested, `7stud.bring_in` tested, `7stud.street_cards` tested, `7stud.street_order` tested, `7stud.betting` tested, `7stud.stacks_all_in` tested, `7stud.whole_hand` tested, `7stud.deck_exhaustion` unsupported
- lane evidence: street_engine tested (tests/test_stud_street_state_machine.c, tests/test_stud_betting.c, tests/test_stud_bet_driver.c, tests/test_stud_hand.c); showdown tested (tests/test_stud_draw_street_gates.c, tests/unity_tests/test_stud_draw_games.c); solver tested (src/engine/solvers/cfr/stud_river_adapter.c, src/benchmarks/bench_cfr_stud_river.c, tests/test_stud_exact_hu_oracle.c)

### Razz

- id: `razz`, enum: `game_razz`, family: stud
- players: 2-8; deck: 52 cards, joker no; final hand: 7 cards, best 5
- betting rules: fixed-limit: small bet on third and fourth street, big bet on fifth to seventh; fourth street may use the big bet when an open pair shows; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; third street adds the bring-in and its completion; no draw action
- exposed cards: third street deals two down and one up; fourth to sixth deal one up; seventh deals one down; every up card is public
- hidden cards: two down on third street and one down on seventh street; hidden cards are private and still block the deck
- discard visibility: not applicable: Stud has no draw round
- replacement rules: none: a later street deals one new card to every live seat in seat order
- dead-card rules: every dealt card blocks the deck, including hidden cards and cards of folded seats; a repeated card is refused; no reshuffle or short-deck rule is modelled
- chance distribution: uniform deal without replacement from the remaining deck; the street engine takes supplied cards and does not sample a full-street chance tree
- payoff rules: showdown uses A-5 low, best 5 of 7 cards, aces low, straights and flushes ignored; the whole-hand driver pays caller-supplied places in layers with side pots and the odd chip to the first tied seat clockwise from the dealer
- abstraction: none in the street or betting engines; river adapters expose their own bucket settings
- solver algorithm: no full-street CFR lane; only the heads-up river adapters stud_river_adapter, stud8_river_adapter (8-or-better and no qualifier) and razz_river_adapter exist
- exact best-response support: tested (tests/test_stud_exact_hu_oracle.c compares the Razz river adapter with an independent A-5 low reference, exact best response and DCFR value on fixed hands, including hands with no 8-or-better low)
- empirical best-response support: unsupported (no bounded Stud sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to eight seats; a 52-card deck cannot finish seventh street with eight seats (56 cards needed) and no reshuffle is modelled
- limits: no deck reshuffle or short-deck rule; the whole-hand driver takes the showdown places from the caller
- per-street gates: `razz.params` tested, `razz.showdown` tested, `razz.bring_in` tested, `razz.street_cards` tested, `razz.street_order` tested, `razz.betting` tested, `razz.stacks_all_in` tested, `razz.whole_hand` tested, `razz.deck_exhaustion` unsupported
- lane evidence: street_engine tested (tests/test_stud_street_state_machine.c, tests/test_stud_betting.c, tests/test_stud_bet_driver.c, tests/test_stud_hand.c); showdown tested (tests/test_stud_draw_street_gates.c, tests/unity_tests/test_stud_draw_games.c); solver tested (src/engine/solvers/cfr/razz_river_adapter.c, src/benchmarks/bench_cfr_razz_river.c, tests/test_stud_exact_hu_oracle.c)

### 7-card Stud Hi/Lo 8-or-better

- id: `7stud_hilo8`, enum: `game_7stud8`, family: stud
- players: 2-8; deck: 52 cards, joker no; final hand: 7 cards, best 5
- betting rules: fixed-limit: small bet on third and fourth street, big bet on fifth to seventh; fourth street may use the big bet when an open pair shows; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; third street adds the bring-in and its completion; no draw action
- exposed cards: third street deals two down and one up; fourth to sixth deal one up; seventh deals one down; every up card is public
- hidden cards: two down on third street and one down on seventh street; hidden cards are private and still block the deck
- discard visibility: not applicable: Stud has no draw round
- replacement rules: none: a later street deals one new card to every live seat in seat order
- dead-card rules: every dealt card blocks the deck, including hidden cards and cards of folded seats; a repeated card is refused; no reshuffle or short-deck rule is modelled
- chance distribution: uniform deal without replacement from the remaining deck; the street engine takes supplied cards and does not sample a full-street chance tree
- payoff rules: high hand takes the high side and a qualifying 8-or-better low takes the low side; the river split-pot payout is checked by an independent oracle, while the whole-hand split-pot driver is not independently gated
- abstraction: none in the street or betting engines; river adapters expose their own bucket settings
- solver algorithm: no full-street CFR lane; only the heads-up river adapters stud_river_adapter, stud8_river_adapter (8-or-better and no qualifier) and razz_river_adapter exist
- exact best-response support: tested (tests/test_stud_exact_hu_oracle.c compares the Stud8 river adapter with an independent exact best response and DCFR value on sweep and split hands)
- empirical best-response support: unsupported (no bounded Stud sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to eight seats; a 52-card deck cannot finish seventh street with eight seats (56 cards needed) and no reshuffle is modelled
- limits: the whole-hand split-pot payout has no independent gate; no deck reshuffle
- per-street gates: `7stud_hilo8.params` tested, `7stud_hilo8.showdown` tested, `7stud_hilo8.bring_in` tested, `7stud_hilo8.street_cards` tested, `7stud_hilo8.street_order` tested, `7stud_hilo8.betting` tested, `7stud_hilo8.stacks_all_in` tested, `7stud_hilo8.whole_hand` tested, `7stud_hilo8.deck_exhaustion` unsupported
- lane evidence: street_engine tested (include/poker_eval/engine/stud_streets.h, src/engine/stud_streets.c, src/engine/stud_betting.c, tests/test_stud_draw_street_gates.c, tests/test_stud_street_state_machine.c, tests/test_stud_betting.c, tests/test_stud_bet_driver.c, tests/test_stud_hand.c); showdown tested (tests/test_stud_draw_street_gates.c, tests/unity_tests/test_stud_draw_games.c); solver tested (src/engine/solvers/cfr/stud8_river_adapter.c, src/benchmarks/bench_cfr_stud8_river.c, tests/test_stud_exact_hu_oracle.c)

### 7-card Stud Hi/Lo no qualifier

- id: `7stud_hilo_noqual`, enum: `game_7studnsq`, family: stud
- players: 2-8; deck: 52 cards, joker no; final hand: 7 cards, best 5
- betting rules: fixed-limit: small bet on third and fourth street, big bet on fifth to seventh; fourth street may use the big bet when an open pair shows; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; third street adds the bring-in and its completion; no draw action
- exposed cards: third street deals two down and one up; fourth to sixth deal one up; seventh deals one down; every up card is public
- hidden cards: two down on third street and one down on seventh street; hidden cards are private and still block the deck
- discard visibility: not applicable: Stud has no draw round
- replacement rules: none: a later street deals one new card to every live seat in seat order
- dead-card rules: every dealt card blocks the deck, including hidden cards and cards of folded seats; a repeated card is refused; no reshuffle or short-deck rule is modelled
- chance distribution: uniform deal without replacement from the remaining deck; the street engine takes supplied cards and does not sample a full-street chance tree
- payoff rules: high and low split without a qualifier; the river split-pot payout is checked by an independent oracle, while the whole-hand split-pot driver is not independently gated
- abstraction: none in the street or betting engines; river adapters expose their own bucket settings
- solver algorithm: no full-street CFR lane; only the heads-up river adapters stud_river_adapter, stud8_river_adapter (8-or-better and no qualifier) and razz_river_adapter exist
- exact best-response support: tested (tests/test_stud_exact_hu_oracle.c compares the Stud Hi/Lo no-qualifier river adapter with an independent exact best response and DCFR value on sweep, split and tied hands)
- empirical best-response support: unsupported (no bounded Stud sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to eight seats; a 52-card deck cannot finish seventh street with eight seats (56 cards needed) and no reshuffle is modelled
- limits: the whole-hand split-pot payout has no independent gate; no deck reshuffle
- per-street gates: `7stud_hilo_noqual.params` tested, `7stud_hilo_noqual.showdown` tested, `7stud_hilo_noqual.bring_in` tested, `7stud_hilo_noqual.street_cards` tested, `7stud_hilo_noqual.street_order` tested, `7stud_hilo_noqual.betting` tested, `7stud_hilo_noqual.stacks_all_in` tested, `7stud_hilo_noqual.whole_hand` tested, `7stud_hilo_noqual.deck_exhaustion` unsupported
- lane evidence: street_engine tested (include/poker_eval/engine/stud_streets.h, src/engine/stud_streets.c, src/engine/stud_betting.c, tests/test_stud_draw_street_gates.c, tests/test_stud_street_state_machine.c, tests/test_stud_betting.c, tests/test_stud_bet_driver.c, tests/test_stud_hand.c); showdown tested (tests/test_stud_draw_street_gates.c, tests/unity_tests/test_stud_draw_games.c); solver tested (src/engine/solvers/cfr/stud8_river_adapter.c, src/benchmarks/bench_cfr_stud8_river.c, tests/test_stud_exact_hu_oracle.c)

### Sökö (Canadian Stud)

- id: `five_card_stud_soko`, enum: `game_soko`, family: stud
- players: 2-8; deck: 52 cards, joker no; final hand: 5 cards, best 5
- betting rules: fixed-limit: small bet on third and fourth street, big bet on fifth to seventh; fourth street may use the big bet when an open pair shows; one bet plus a raise cap, default three raises
- legal actions: five-card stud: one down card and four up cards; check, bet, call, raise and fold; no draw action
- exposed cards: one down card and four up cards are dealt; every up card is public
- hidden cards: one down card is private and still blocks the deck
- discard visibility: not applicable: Stud has no draw round
- replacement rules: none: a later street deals one new card to every live seat in seat order
- dead-card rules: every dealt card blocks the deck, including hidden cards and cards of folded seats; a repeated card is refused; no reshuffle or short-deck rule is modelled
- chance distribution: uniform deal without replacement from the remaining deck; the street engine takes supplied cards and does not sample a full-street chance tree
- payoff rules: showdown uses the official Sökö order (four-card straight and four-card flush above one pair); no split pot
- abstraction: none in the street or betting engines; river adapters expose their own bucket settings
- solver algorithm: no full-street CFR lane; only the heads-up river adapters stud_river_adapter, stud8_river_adapter (8-or-better and no qualifier) and razz_river_adapter exist
- exact best-response support: unsupported (no independent exact best-response oracle for this Stud variant yet)
- empirical best-response support: unsupported (no bounded Stud sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to eight seats; a 52-card deck cannot finish seventh street with eight seats (56 cards needed) and no reshuffle is modelled
- limits: no independent street gate; the street engine does not support this variant
- lane evidence: street_engine unsupported (no code); showdown supported_not_certified (tests/test_equity_no_board_games.c, tests/test_game_names.c); solver unsupported (no code)

### Asian / Spanish Stud

- id: `asian_stud`, enum: `game_astud`, family: stud
- players: 2-8; deck: 52 cards, joker no; final hand: 7 cards, best 5
- betting rules: fixed-limit: small bet on third and fourth street, big bet on fifth to seventh; fourth street may use the big bet when an open pair shows; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; third street adds the bring-in and its completion; no draw action
- exposed cards: third street deals two down and one up; fourth to sixth deal one up; seventh deals one down; every up card is public
- hidden cards: two down on third street and one down on seventh street; hidden cards are private and still block the deck
- discard visibility: not applicable: Stud has no draw round
- replacement rules: none: a later street deals one new card to every live seat in seat order
- dead-card rules: every dealt card blocks the deck, including hidden cards and cards of folded seats; a repeated card is refused; no reshuffle or short-deck rule is modelled
- chance distribution: uniform deal without replacement from the remaining deck; the street engine takes supplied cards and does not sample a full-street chance tree
- payoff rules: showdown uses the best 5 of 7 cards; the whole-hand driver pays caller-supplied places in layers with side pots and the odd chip to the first tied seat clockwise from the dealer
- abstraction: none in the street or betting engines; river adapters expose their own bucket settings
- solver algorithm: no full-street CFR lane; only the heads-up river adapters stud_river_adapter, stud8_river_adapter (8-or-better and no qualifier) and razz_river_adapter exist
- exact best-response support: unsupported (no independent exact best-response oracle for this Stud variant yet)
- empirical best-response support: unsupported (no bounded Stud sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to eight seats; a 52-card deck cannot finish seventh street with eight seats (56 cards needed) and no reshuffle is modelled
- limits: no independent street gate; the street engine does not support this variant
- lane evidence: street_engine unsupported (no code); showdown supported_not_certified (src/core/deck_astud.c); solver unsupported (no code)

### Five-card Stud High (classic)

- id: `five_card_stud_high`, enum: none, family: stud
- players: 2-8; deck: 52 cards, joker no; final hand: 5 cards, best 5
- betting rules: fixed-limit: small bet on third and fourth street, big bet on fifth to seventh; fourth street may use the big bet when an open pair shows; one bet plus a raise cap, default three raises
- legal actions: five-card stud: one down card and four up cards; check, bet, call, raise and fold; no draw action
- exposed cards: one down card and four up cards are dealt; every up card is public
- hidden cards: one down card is private and still blocks the deck
- discard visibility: not applicable: Stud has no draw round
- replacement rules: none: a later street deals one new card to every live seat in seat order
- dead-card rules: every dealt card blocks the deck, including hidden cards and cards of folded seats; a repeated card is refused; no reshuffle or short-deck rule is modelled
- chance distribution: uniform deal without replacement from the remaining deck; the street engine takes supplied cards and does not sample a full-street chance tree
- payoff rules: five-card stud high ranking
- abstraction: none in the street or betting engines; river adapters expose their own bucket settings
- solver algorithm: no full-street CFR lane; only the heads-up river adapters stud_river_adapter, stud8_river_adapter (8-or-better and no qualifier) and razz_river_adapter exist
- exact best-response support: unsupported (no independent exact best-response oracle for this Stud variant yet)
- empirical best-response support: unsupported (no bounded Stud sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: no enum, evaluator or street engine exists for this variant; the registry exposes Sökö/Canadian Stud instead
- limits: unsupported: no enum or evaluator for classic five-card Stud High
- lane evidence: street_engine unsupported (no code); showdown unsupported (no code); solver unsupported (no code)

### Badugi

- id: `badugi`, enum: `game_badugi`, family: draw
- players: 2-6; deck: 52 cards, joker no; final hand: 4 cards, best 4
- betting rules: fixed-limit: four rounds (small, small, big, big); blinds from the seat left of the button; no ante; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; discard zero to the hand size cards on each of the three draw rounds
- exposed cards: none: every dealt card is private
- hidden cards: all cards are private on every street; only the number of cards replaced is public
- discard visibility: the number of cards a seat replaces is public; the discarded and replacement cards are hidden
- replacement rules: a seat replaces up to its hand size from cards no seat holds; a discarded card can return to the deck
- dead-card rules: held cards block the deck; discarded cards return and do not block; no reshuffle is modelled
- chance distribution: pe_draw_chance enumerates C(52 - |kept union blocked|, discarded) equally likely subsets for one seat and one round; pe_draw_chance_init_blocked takes the other seats' cards; tests/test_draw_multiplayer_chance.c checks three seats over three draw rounds (one draw round for the single draw games: 2-7 single draw and 5-card draw high) against an independent reference, but no multi-round CFR solver samples full-hand chance trees
- payoff rules: showdown uses the largest set of cards with distinct ranks and distinct suits; four-card badugi beats a three-card badugi; ties compare the highest card, then the next, ace low; the whole-hand driver pays caller-supplied places in layers with side pots and the odd chip to the first tied seat left of the button
- abstraction: draw_abstraction key for the one-draw CFR adapter; no full-hand abstraction
- solver algorithm: no full-street CFR lane; pe_draw_cfr_build_game builds a two-player one-draw game with caller-supplied discard menus
- exact best-response support: tested (tests/test_draw_exact_hu_oracle.c compares the one-draw adapter with an independent exact best response and a matrix-game LP on several hands, tied showdowns and discard sizes 0..hand size; exact walk 0..4, and the 2-7 five-card discard by exact count and deterministic sample)
- empirical best-response support: unsupported (no bounded draw sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to six seats; no ante; no reshuffle; the whole-hand driver takes the showdown places from the caller
- limits: the chance sampler draws one seat and one round at a time; no multi-round CFR solver; no split-pot gate for Hi/Lo draw variants; the whole-hand driver takes the showdown places from the caller
- per-street gates: `badugi.params` tested, `badugi.showdown` tested, `badugi.draw_chance` tested, `badugi.draw_legality` tested, `badugi.street_order` tested, `badugi.betting` tested, `badugi.stacks_all_in` tested, `badugi.player_cap` tested, `badugi.deck_exhaustion` unsupported
- lane evidence: street_engine tested (tests/test_draw_street_state_machine.c); showdown tested (tests/test_stud_draw_street_gates.c, tests/test_python_draw_oracles.py); draw_chance tested (tests/test_draw_chance.c, tests/test_draw_multiplayer_chance.c, tests/test_stud_draw_street_gates.c); solver tested (src/engine/solvers/cfr/draw_game_adapter.c, tests/test_draw_game_adapter.c, tests/test_draw_exact_hu_oracle.c)

### 2-7 Triple Draw

- id: `27_triple_draw`, enum: `game_27_triple_draw`, family: draw
- players: 2-6; deck: 52 cards, joker no; final hand: 5 cards, best 5
- betting rules: fixed-limit: four rounds (small, small, big, big); blinds from the seat left of the button; no ante; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; discard zero to the hand size cards on each of the three draw rounds
- exposed cards: none: every dealt card is private
- hidden cards: all cards are private on every street; only the number of cards replaced is public
- discard visibility: the number of cards a seat replaces is public; the discarded and replacement cards are hidden
- replacement rules: a seat replaces up to its hand size from cards no seat holds; a discarded card can return to the deck
- dead-card rules: held cards block the deck; discarded cards return and do not block; no reshuffle is modelled
- chance distribution: pe_draw_chance enumerates C(52 - |kept union blocked|, discarded) equally likely subsets for one seat and one round; pe_draw_chance_init_blocked takes the other seats' cards; tests/test_draw_multiplayer_chance.c checks three seats over three draw rounds (one draw round for the single draw games: 2-7 single draw and 5-card draw high) against an independent reference, but no multi-round CFR solver samples full-hand chance trees
- payoff rules: showdown uses 2-7 low, ace high, straights and flushes count against the hand; a hand bigger than five cards plays its best five cards; the whole-hand driver pays caller-supplied places in layers with side pots and the odd chip to the first tied seat left of the button
- abstraction: draw_abstraction key for the one-draw CFR adapter; no full-hand abstraction
- solver algorithm: no full-street CFR lane; pe_draw_cfr_build_game builds a two-player one-draw game with caller-supplied discard menus
- exact best-response support: tested (tests/test_draw_exact_hu_oracle.c compares the one-draw adapter with an independent exact best response and a matrix-game LP on several hands, tied showdowns and discard sizes 0..hand size; exact walk 0..4, and the 2-7 five-card discard by exact count and deterministic sample)
- empirical best-response support: unsupported (no bounded draw sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to six seats; no ante; no reshuffle; the whole-hand driver takes the showdown places from the caller
- limits: the chance sampler draws one seat and one round at a time; no multi-round CFR solver; no split-pot gate for Hi/Lo draw variants; the whole-hand driver takes the showdown places from the caller
- per-street gates: `27_triple_draw.params` tested, `27_triple_draw.showdown_5` tested, `27_triple_draw.showdown_7` tested, `27_triple_draw.draw_chance` tested, `27_triple_draw.draw_legality` tested, `27_triple_draw.street_order` tested, `27_triple_draw.betting` tested, `27_triple_draw.stacks_all_in` tested, `27_triple_draw.player_cap` tested, `27_triple_draw.deck_exhaustion` unsupported
- lane evidence: street_engine tested (tests/test_draw_street_state_machine.c); showdown tested (tests/test_stud_draw_street_gates.c, tests/test_python_draw_oracles.py); draw_chance tested (tests/test_draw_chance.c, tests/test_draw_multiplayer_chance.c, tests/test_stud_draw_street_gates.c); solver tested (src/engine/solvers/cfr/draw_game_adapter.c, tests/test_draw_game_adapter.c, tests/test_draw_exact_hu_oracle.c)

### A-5 Triple Draw

- id: `a5_triple_draw`, enum: `game_a5_triple_draw`, family: draw
- players: 2-6; deck: 52 cards, joker no; final hand: 5 cards, best 5
- betting rules: fixed-limit: four rounds (small, small, big, big); blinds from the seat left of the button; no ante; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; discard zero to the hand size cards on each of the three draw rounds
- exposed cards: none: every dealt card is private
- hidden cards: all cards are private on every street; only the number of cards replaced is public
- discard visibility: the number of cards a seat replaces is public; the discarded and replacement cards are hidden
- replacement rules: a seat replaces up to its hand size from cards no seat holds; a discarded card can return to the deck
- dead-card rules: held cards block the deck; discarded cards return and do not block; no reshuffle is modelled
- chance distribution: pe_draw_chance enumerates C(52 - |kept union blocked|, discarded) equally likely subsets for one seat and one round; pe_draw_chance_init_blocked takes the other seats' cards; tests/test_draw_multiplayer_chance.c checks three seats over three draw rounds (one draw round for the single draw games: 2-7 single draw and 5-card draw high) against an independent reference, but no multi-round CFR solver samples full-hand chance trees
- payoff rules: showdown uses A-5 low, aces low, straights and flushes ignored; exactly five cards; the whole-hand driver pays caller-supplied places in layers with side pots and the odd chip to the first tied seat left of the button
- abstraction: draw_abstraction key for the one-draw CFR adapter; no full-hand abstraction
- solver algorithm: no full-street CFR lane; pe_draw_cfr_build_game builds a two-player one-draw game with caller-supplied discard menus
- exact best-response support: tested (tests/test_draw_exact_hu_oracle.c compares the one-draw adapter with an independent A-5 low evaluator, exact best response and matrix-game LP on fixed hands, a tied showdown and discard sizes 0..hand size; exact walk 0..4, and the five-card discard by exact count and deterministic sample)
- empirical best-response support: unsupported (no bounded draw sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to six seats; no ante; no reshuffle; the whole-hand driver takes the showdown places from the caller
- limits: no ante; the one-draw CFR adapter covers one draw round without betting; no multi-round Draw solver
- per-street gates: `a5_triple_draw.params` tested, `a5_triple_draw.showdown_5` tested, `a5_triple_draw.draw_chance` tested, `a5_triple_draw.draw_legality` tested, `a5_triple_draw.street_order` tested, `a5_triple_draw.betting` tested, `a5_triple_draw.stacks_all_in` tested, `a5_triple_draw.player_cap` tested, `a5_triple_draw.deck_exhaustion` unsupported
- lane evidence: street_engine tested (tests/test_draw_street_state_machine.c); showdown tested (tests/test_stud_draw_street_gates.c, tests/test_a5_triple_draw.c, tests/test_python_draw_games.py); draw_chance tested (tests/test_draw_chance.c, tests/test_draw_abstraction.c, tests/test_draw_multiplayer_chance.c, tests/test_stud_draw_street_gates.c); solver tested (src/engine/solvers/cfr/draw_game_adapter.c, src/engine/solvers/cfr/draw_chance.c, src/engine/solvers/cfr/draw_abstraction.c, tests/test_draw_game_adapter.c, tests/test_draw_chance.c, tests/test_draw_abstraction.c, tests/test_draw_exact_hu_oracle.c)

### 2-7 Single Draw

- id: `27_single_draw`, enum: `game_lowball27`, family: draw
- players: 2-6; deck: 52 cards, joker no; final hand: 5 cards, best 5
- betting rules: fixed-limit: two rounds (small before the draw, big after the draw); blinds from the seat left of the button; no ante; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; discard zero to the hand size cards on the single draw round
- exposed cards: none: every dealt card is private
- hidden cards: all cards are private on every street; only the number of cards replaced is public
- discard visibility: the number of cards a seat replaces is public; the discarded and replacement cards are hidden
- replacement rules: a seat replaces up to its hand size from cards no seat holds; a discarded card can return to the deck
- dead-card rules: held cards block the deck; discarded cards return and do not block; no reshuffle is modelled
- chance distribution: pe_draw_chance enumerates C(52 - |kept union blocked|, discarded) equally likely subsets for one seat and one round; pe_draw_chance_init_blocked takes the other seats' cards; tests/test_draw_multiplayer_chance.c checks three seats over three draw rounds (one draw round for the single draw games: 2-7 single draw and 5-card draw high) against an independent reference, but no multi-round CFR solver samples full-hand chance trees
- payoff rules: showdown uses 2-7 low, ace high, straights and flushes count against the hand
- abstraction: draw_abstraction key for the one-draw CFR adapter; no full-hand abstraction
- solver algorithm: no full-street CFR lane; pe_draw_cfr_build_game builds a two-player one-draw game with caller-supplied discard menus
- exact best-response support: tested (tests/test_draw_exact_hu_oracle.c compares the one-draw adapter with an independent exact best response and a matrix-game LP on fixed 2-7 hands, a tied showdown and discard sizes 0..hand size; exact walk 0..4, and the five-card discard by exact count and deterministic sample)
- empirical best-response support: unsupported (no bounded draw sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to six seats; no ante; no reshuffle; the whole-hand driver takes the showdown places from the caller
- limits: the one-draw CFR adapter covers one draw round without betting
- per-street gates: `27_single_draw.params` tested, `27_single_draw.showdown_5` tested, `27_single_draw.draw_chance` tested, `27_single_draw.draw_legality` tested, `27_single_draw.street_order` tested, `27_single_draw.betting` tested, `27_single_draw.stacks_all_in` tested, `27_single_draw.player_cap` tested, `27_single_draw.deck_exhaustion` unsupported
- lane evidence: street_engine tested (tests/test_draw_street_state_machine.c); showdown tested (tests/test_python_draw_oracles.py, tests/unity_tests/test_stud_draw_games.c); draw_chance tested (tests/test_draw_chance.c, tests/test_draw_multiplayer_chance.c, tests/test_stud_draw_street_gates.c); solver tested (src/engine/solvers/cfr/draw_game_adapter.c, src/engine/solvers/cfr/draw_chance.c, src/engine/solvers/cfr/draw_abstraction.c, tests/test_draw_game_adapter.c, tests/test_draw_chance.c, tests/test_draw_abstraction.c, tests/test_draw_exact_hu_oracle.c)

### 5-card Draw A-5 Lowball

- id: `a5_single_draw`, enum: `game_lowball`, family: draw
- players: 2-6; deck: 53 cards, joker yes; final hand: 5 cards, best 5
- betting rules: fixed-limit: four rounds (small, small, big, big); blinds from the seat left of the button; no ante; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; discard zero to the hand size cards on each of the three draw rounds
- exposed cards: none: every dealt card is private
- hidden cards: all cards are private on every street; only the number of cards replaced is public
- discard visibility: the number of cards a seat replaces is public; the discarded and replacement cards are hidden
- replacement rules: a seat replaces up to its hand size from cards no seat holds; a discarded card can return to the deck
- dead-card rules: held cards block the deck; discarded cards return and do not block; no reshuffle is modelled
- chance distribution: pe_draw_chance enumerates C(52 - |kept union blocked|, discarded) equally likely subsets for one seat and one round; pe_draw_chance_init_blocked takes the other seats' cards; tests/test_draw_multiplayer_chance.c checks three seats over three draw rounds (one draw round for the single draw games: 2-7 single draw and 5-card draw high) against an independent reference, but no multi-round CFR solver samples full-hand chance trees
- payoff rules: showdown uses A-5 low, aces low, straights and flushes ignored; the joker is in the deck
- abstraction: draw_abstraction key for the one-draw CFR adapter; no full-hand abstraction
- solver algorithm: no full-street CFR lane; pe_draw_cfr_build_game builds a two-player one-draw game with caller-supplied discard menus
- exact best-response support: unsupported (no independent exact best-response oracle for this Draw variant yet)
- empirical best-response support: unsupported (no bounded draw sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to six seats; no ante; no reshuffle; the whole-hand driver takes the showdown places from the caller
- limits: the draw street engine does not support A-5 single draw; no independent per-street gate
- lane evidence: street_engine unsupported (no code); showdown tested (tests/test_python_draw_oracles.py, tests/unity_tests/test_stud_draw_games.c); solver unsupported (no code)

### 5-card Draw High with joker

- id: `5draw_high_joker`, enum: `game_5draw`, family: draw
- players: 2-6; deck: 53 cards, joker yes; final hand: 5 cards, best 5
- betting rules: fixed-limit: four rounds (small, small, big, big); blinds from the seat left of the button; no ante; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; discard zero to the hand size cards on each of the three draw rounds
- exposed cards: none: every dealt card is private
- hidden cards: all cards are private on every street; only the number of cards replaced is public
- discard visibility: the number of cards a seat replaces is public; the discarded and replacement cards are hidden
- replacement rules: a seat replaces up to its hand size from cards no seat holds; a discarded card can return to the deck
- dead-card rules: held cards block the deck; discarded cards return and do not block; no reshuffle is modelled
- chance distribution: pe_draw_chance enumerates C(52 - |kept union blocked|, discarded) equally likely subsets for one seat and one round; pe_draw_chance_init_blocked takes the other seats' cards; tests/test_draw_multiplayer_chance.c checks three seats over three draw rounds (one draw round for the single draw games: 2-7 single draw and 5-card draw high) against an independent reference, but no multi-round CFR solver samples full-hand chance trees
- payoff rules: standard high showdown; the joker is in the deck
- abstraction: draw_abstraction key for the one-draw CFR adapter; no full-hand abstraction
- solver algorithm: no full-street CFR lane; pe_draw_cfr_build_game builds a two-player one-draw game with caller-supplied discard menus
- exact best-response support: unsupported (no independent exact best-response oracle for this Draw variant yet)
- empirical best-response support: unsupported (no bounded draw sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to six seats; no ante; no reshuffle; the whole-hand driver takes the showdown places from the caller
- limits: the chance sampler draws one seat and one round at a time; no multi-round CFR solver; no split-pot gate for Hi/Lo draw variants; the whole-hand driver takes the showdown places from the caller
- lane evidence: street_engine unsupported (no code); showdown tested (tests/test_python_draw_games.py, tests/test_5draw_exhaustive_multi.c); solver unsupported (no code)

### 5-card Draw Hi/Lo 8-or-better with joker

- id: `5draw_hilo8_joker`, enum: `game_5draw8`, family: draw
- players: 2-6; deck: 53 cards, joker yes; final hand: 5 cards, best 5
- betting rules: fixed-limit: four rounds (small, small, big, big); blinds from the seat left of the button; no ante; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; discard zero to the hand size cards on each of the three draw rounds
- exposed cards: none: every dealt card is private
- hidden cards: all cards are private on every street; only the number of cards replaced is public
- discard visibility: the number of cards a seat replaces is public; the discarded and replacement cards are hidden
- replacement rules: a seat replaces up to its hand size from cards no seat holds; a discarded card can return to the deck
- dead-card rules: held cards block the deck; discarded cards return and do not block; no reshuffle is modelled
- chance distribution: pe_draw_chance enumerates C(52 - |kept union blocked|, discarded) equally likely subsets for one seat and one round; pe_draw_chance_init_blocked takes the other seats' cards; tests/test_draw_multiplayer_chance.c checks three seats over three draw rounds (one draw round for the single draw games: 2-7 single draw and 5-card draw high) against an independent reference, but no multi-round CFR solver samples full-hand chance trees
- payoff rules: high and an 8-or-better low split the pot; the joker is in the deck
- abstraction: draw_abstraction key for the one-draw CFR adapter; no full-hand abstraction
- solver algorithm: no full-street CFR lane; pe_draw_cfr_build_game builds a two-player one-draw game with caller-supplied discard menus
- exact best-response support: unsupported (no independent exact best-response oracle for this Draw variant yet)
- empirical best-response support: unsupported (no bounded draw sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to six seats; no ante; no reshuffle; the whole-hand driver takes the showdown places from the caller
- limits: split-pot payout has no independent gate
- lane evidence: street_engine unsupported (no code); showdown tested (tests/test_python_draw_games.py, tests/test_5draw8_exhaustive_multi.c); solver unsupported (no code)

### 5-card Draw Hi/Lo no qualifier with joker

- id: `5draw_hilonq_joker`, enum: `game_5drawnsq`, family: draw
- players: 2-6; deck: 53 cards, joker yes; final hand: 5 cards, best 5
- betting rules: fixed-limit: four rounds (small, small, big, big); blinds from the seat left of the button; no ante; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; discard zero to the hand size cards on each of the three draw rounds
- exposed cards: none: every dealt card is private
- hidden cards: all cards are private on every street; only the number of cards replaced is public
- discard visibility: the number of cards a seat replaces is public; the discarded and replacement cards are hidden
- replacement rules: a seat replaces up to its hand size from cards no seat holds; a discarded card can return to the deck
- dead-card rules: held cards block the deck; discarded cards return and do not block; no reshuffle is modelled
- chance distribution: pe_draw_chance enumerates C(52 - |kept union blocked|, discarded) equally likely subsets for one seat and one round; pe_draw_chance_init_blocked takes the other seats' cards; tests/test_draw_multiplayer_chance.c checks three seats over three draw rounds (one draw round for the single draw games: 2-7 single draw and 5-card draw high) against an independent reference, but no multi-round CFR solver samples full-hand chance trees
- payoff rules: high and low split without a qualifier; the joker is in the deck
- abstraction: draw_abstraction key for the one-draw CFR adapter; no full-hand abstraction
- solver algorithm: no full-street CFR lane; pe_draw_cfr_build_game builds a two-player one-draw game with caller-supplied discard menus
- exact best-response support: unsupported (no independent exact best-response oracle for this Draw variant yet)
- empirical best-response support: unsupported (no bounded draw sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to six seats; no ante; no reshuffle; the whole-hand driver takes the showdown places from the caller
- limits: split-pot payout has no independent gate
- lane evidence: street_engine unsupported (no code); showdown tested (tests/test_python_draw_games.py, tests/test_5drawnsq_exhaustive_multi.c); solver unsupported (no code)

### 5-card Draw High

- id: `5draw_high_std`, enum: `game_5draw_std`, family: draw
- players: 2-6; deck: 52 cards, joker no; final hand: 5 cards, best 5
- betting rules: fixed-limit: four rounds (small, small, big, big); blinds from the seat left of the button; no ante; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; discard zero to the hand size cards on each of the three draw rounds
- exposed cards: none: every dealt card is private
- hidden cards: all cards are private on every street; only the number of cards replaced is public
- discard visibility: the number of cards a seat replaces is public; the discarded and replacement cards are hidden
- replacement rules: a seat replaces up to its hand size from cards no seat holds; a discarded card can return to the deck
- dead-card rules: held cards block the deck; discarded cards return and do not block; no reshuffle is modelled
- chance distribution: pe_draw_chance enumerates C(52 - |kept union blocked|, discarded) equally likely subsets for one seat and one round; pe_draw_chance_init_blocked takes the other seats' cards; tests/test_draw_multiplayer_chance.c checks three seats over three draw rounds (one draw round for the single draw games: 2-7 single draw and 5-card draw high) against an independent reference, but no multi-round CFR solver samples full-hand chance trees
- payoff rules: standard high showdown on the standard 52-card deck
- abstraction: draw_abstraction key for the one-draw CFR adapter; no full-hand abstraction
- solver algorithm: no full-street CFR lane; pe_draw_cfr_build_game builds a two-player one-draw game with caller-supplied discard menus
- exact best-response support: tested (tests/test_draw_exact_hu_oracle.c compares the one-draw adapter with an independent standard high reference, exact best response and matrix-game LP on fixed 5-card high hands, a tied showdown and discard sizes 0..hand size; exact walk 0..4, and the five-card discard by exact count and deterministic sample)
- empirical best-response support: unsupported (no bounded draw sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to six seats; no ante; no reshuffle; the whole-hand driver takes the showdown places from the caller
- limits: the one-draw CFR adapter covers one draw round without betting
- per-street gates: `5draw_high_std.params` tested, `5draw_high_std.showdown_5` tested, `5draw_high_std.draw_chance` tested, `5draw_high_std.draw_legality` tested, `5draw_high_std.street_order` tested, `5draw_high_std.betting` tested, `5draw_high_std.stacks_all_in` tested, `5draw_high_std.player_cap` tested, `5draw_high_std.deck_exhaustion` unsupported
- lane evidence: street_engine tested (tests/test_draw_street_state_machine.c); showdown tested (tests/test_python_draw_games.py); draw_chance tested (tests/test_draw_chance.c, tests/test_draw_multiplayer_chance.c, tests/test_stud_draw_street_gates.c); solver tested (src/engine/solvers/cfr/draw_game_adapter.c, src/engine/solvers/cfr/draw_chance.c, src/engine/solvers/cfr/draw_abstraction.c, tests/test_draw_game_adapter.c, tests/test_draw_chance.c, tests/test_draw_abstraction.c, tests/test_draw_exact_hu_oracle.c)

### 5-card Draw Hi/Lo 8-or-better

- id: `5draw_hilo8_std`, enum: `game_5draw8_std`, family: draw
- players: 2-6; deck: 52 cards, joker no; final hand: 5 cards, best 5
- betting rules: fixed-limit: four rounds (small, small, big, big); blinds from the seat left of the button; no ante; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; discard zero to the hand size cards on each of the three draw rounds
- exposed cards: none: every dealt card is private
- hidden cards: all cards are private on every street; only the number of cards replaced is public
- discard visibility: the number of cards a seat replaces is public; the discarded and replacement cards are hidden
- replacement rules: a seat replaces up to its hand size from cards no seat holds; a discarded card can return to the deck
- dead-card rules: held cards block the deck; discarded cards return and do not block; no reshuffle is modelled
- chance distribution: pe_draw_chance enumerates C(52 - |kept union blocked|, discarded) equally likely subsets for one seat and one round; pe_draw_chance_init_blocked takes the other seats' cards; tests/test_draw_multiplayer_chance.c checks three seats over three draw rounds (one draw round for the single draw games: 2-7 single draw and 5-card draw high) against an independent reference, but no multi-round CFR solver samples full-hand chance trees
- payoff rules: high and an 8-or-better low split the pot on the standard 52-card deck
- abstraction: draw_abstraction key for the one-draw CFR adapter; no full-hand abstraction
- solver algorithm: no full-street CFR lane; pe_draw_cfr_build_game builds a two-player one-draw game with caller-supplied discard menus
- exact best-response support: unsupported (no independent exact best-response oracle for this Draw variant yet)
- empirical best-response support: unsupported (no bounded draw sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to six seats; no ante; no reshuffle; the whole-hand driver takes the showdown places from the caller
- limits: split-pot payout has no independent gate
- lane evidence: street_engine unsupported (no code); showdown tested (tests/test_python_draw_games.py); solver unsupported (no code)

### 5-card Draw Hi/Lo no qualifier

- id: `5draw_hilonq_std`, enum: `game_5drawnsq_std`, family: draw
- players: 2-6; deck: 52 cards, joker no; final hand: 5 cards, best 5
- betting rules: fixed-limit: four rounds (small, small, big, big); blinds from the seat left of the button; no ante; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; discard zero to the hand size cards on each of the three draw rounds
- exposed cards: none: every dealt card is private
- hidden cards: all cards are private on every street; only the number of cards replaced is public
- discard visibility: the number of cards a seat replaces is public; the discarded and replacement cards are hidden
- replacement rules: a seat replaces up to its hand size from cards no seat holds; a discarded card can return to the deck
- dead-card rules: held cards block the deck; discarded cards return and do not block; no reshuffle is modelled
- chance distribution: pe_draw_chance enumerates C(52 - |kept union blocked|, discarded) equally likely subsets for one seat and one round; pe_draw_chance_init_blocked takes the other seats' cards; tests/test_draw_multiplayer_chance.c checks three seats over three draw rounds (one draw round for the single draw games: 2-7 single draw and 5-card draw high) against an independent reference, but no multi-round CFR solver samples full-hand chance trees
- payoff rules: high and low split without a qualifier on the standard 52-card deck
- abstraction: draw_abstraction key for the one-draw CFR adapter; no full-hand abstraction
- solver algorithm: no full-street CFR lane; pe_draw_cfr_build_game builds a two-player one-draw game with caller-supplied discard menus
- exact best-response support: unsupported (no independent exact best-response oracle for this Draw variant yet)
- empirical best-response support: unsupported (no bounded draw sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to six seats; no ante; no reshuffle; the whole-hand driver takes the showdown places from the caller
- limits: split-pot payout has no independent gate
- lane evidence: street_engine unsupported (no code); showdown tested (tests/test_python_draw_games.py); solver unsupported (no code)

### Badugi Hi/Lo

- id: `badugi_hilo`, enum: `game_badugi_hilo`, family: draw
- players: 2-6; deck: 52 cards, joker no; final hand: 4 cards, best 4
- betting rules: fixed-limit: four rounds (small, small, big, big); blinds from the seat left of the button; no ante; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; discard zero to the hand size cards on each of the three draw rounds
- exposed cards: none: every dealt card is private
- hidden cards: all cards are private on every street; only the number of cards replaced is public
- discard visibility: the number of cards a seat replaces is public; the discarded and replacement cards are hidden
- replacement rules: a seat replaces up to its hand size from cards no seat holds; a discarded card can return to the deck
- dead-card rules: held cards block the deck; discarded cards return and do not block; no reshuffle is modelled
- chance distribution: pe_draw_chance enumerates C(52 - |kept union blocked|, discarded) equally likely subsets for one seat and one round; pe_draw_chance_init_blocked takes the other seats' cards; tests/test_draw_multiplayer_chance.c checks three seats over three draw rounds (one draw round for the single draw games: 2-7 single draw and 5-card draw high) against an independent reference, but no multi-round CFR solver samples full-hand chance trees
- payoff rules: badugi ranking for both high and low halves; split-pot payout is not independently gated
- abstraction: draw_abstraction key for the one-draw CFR adapter; no full-hand abstraction
- solver algorithm: no full-street CFR lane; pe_draw_cfr_build_game builds a two-player one-draw game with caller-supplied discard menus
- exact best-response support: unsupported (no independent exact best-response oracle for this Draw variant yet)
- empirical best-response support: unsupported (no bounded draw sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to six seats; no ante; no reshuffle; the whole-hand driver takes the showdown places from the caller
- limits: split-pot payout has no independent gate; the draw street engine supports Badugi high only
- lane evidence: street_engine unsupported (no code); showdown supported_not_certified (tests/test_python_draw_games.py); solver unsupported (no code)

### Archie Triple Draw Hi/Lo

- id: `archie_triple_draw_hilo`, enum: `game_archie`, family: draw
- players: 2-6; deck: 52 cards, joker no; final hand: 5 cards, best 5
- betting rules: fixed-limit: four rounds (small, small, big, big); blinds from the seat left of the button; no ante; one bet plus a raise cap, default three raises
- legal actions: fold, check, bet, call, raise; discard zero to the hand size cards on each of the three draw rounds
- exposed cards: none: every dealt card is private
- hidden cards: all cards are private on every street; only the number of cards replaced is public
- discard visibility: the number of cards a seat replaces is public; the discarded and replacement cards are hidden
- replacement rules: a seat replaces up to its hand size from cards no seat holds; a discarded card can return to the deck
- dead-card rules: held cards block the deck; discarded cards return and do not block; no reshuffle is modelled
- chance distribution: pe_draw_chance enumerates C(52 - |kept union blocked|, discarded) equally likely subsets for one seat and one round; pe_draw_chance_init_blocked takes the other seats' cards; tests/test_draw_multiplayer_chance.c checks three seats over three draw rounds (one draw round for the single draw games: 2-7 single draw and 5-card draw high) against an independent reference, but no multi-round CFR solver samples full-hand chance trees
- payoff rules: high and 8-or-better low split the pot; split-pot payout is not independently gated
- abstraction: draw_abstraction key for the one-draw CFR adapter; no full-hand abstraction
- solver algorithm: no full-street CFR lane; pe_draw_cfr_build_game builds a two-player one-draw game with caller-supplied discard menus
- exact best-response support: unsupported (no independent exact best-response oracle for this Draw variant yet)
- empirical best-response support: unsupported (no bounded draw sample with seeds, sample size, uncertainty, game hash and units runs in CI)
- resource limits: two to six seats; no ante; no reshuffle; the whole-hand driver takes the showdown places from the caller
- limits: split-pot payout has no independent gate; the draw street engine supports Badugi and 2-7 triple draw only
- lane evidence: street_engine unsupported (no code); showdown supported_not_certified (tests/test_python_draw_games.py); solver unsupported (no code)

## Reading the table

Only the nine gated variants have per-street gates today: 7-card Stud
High, Stud Hi/Lo 8-or-better, Stud Hi/Lo no qualifier, Razz, Badugi,
2-7 Triple Draw, A-5 Triple Draw, 2-7 Single Draw and 5-card Draw High.
Their gates are listed in
`stud_draw_street_gates.md`, with the unsupported rows explicit. The other
variants list the evaluator or adapter they have, or none. An independent
exact heads-up oracle covers the finite Stud river games (7-card Stud
high, Stud Hi/Lo 8-or-better, Stud Hi/Lo no qualifier and Razz, with
known hands) and the one-draw
games (Badugi, 2-7 triple draw, 2-7 single draw, 5-card draw high
and A-5 triple draw)
without betting, including several starting hands, tied showdowns
and discard sizes from zero to the hand size (exact walk up to four cards;
the five-card discard checks the exact count and a deterministic sample);
it does not certify a full-street Stud/Draw solver or a multi-round draw
equilibrium. A separate
independent chance test walks three seats over three draw rounds (one
round for single draw games) with blocked hands; it does not solve a
multi-round game.
