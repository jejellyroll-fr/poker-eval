/*
 * Explicit Badacey and Badeucey component ranking and equity.
 * Copyright (C) 2026 Poker-eval contributors
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#ifndef POKER_EVAL_GAMES_SPLIT_DRAW_H
#define POKER_EVAL_GAMES_SPLIT_DRAW_H

#include <stdint.h>
#include <poker_eval/deck/deck_std.h>
#include <poker_eval/games/badugi_eval.h>
#include <poker_eval/core/handval_low.h>

#ifdef __cplusplus
extern "C" {
#endif

/* These IDs are independent of the historical enum_game_t. */
typedef enum {
    PE_SPLIT_BADACEY_A5 = 1,
    PE_SPLIT_BADEUCEY_27 = 2
} pe_split_draw_rule_t;

typedef enum {
    PE_SPLIT_OK = 0,
    PE_SPLIT_INVALID_RULE = 1,
    PE_SPLIT_INVALID_INPUT = 2,
    PE_SPLIT_INSUFFICIENT = 3,
    PE_SPLIT_LIMIT = 4
} pe_split_draw_status_t;

#define PE_SPLIT_MAX_PLAYERS 10
#define PE_SPLIT_MAX_EXACT_DEALS 1000000u
#define PE_SPLIT_MAX_SAMPLES 10000000u
/* LCM(1..10) units per half, permitting exact ties for every player count. */
#define PE_SPLIT_HALF_UNITS 2520u

typedef struct {
    BadugiHandVal badugi_value;  /* Higher is better; ace low for Badacey, ace high for Badeucey. */
    StdDeck_CardMask badugi_cards;
    LowHandVal low_value;       /* Lower is better, rule-specific. */
    StdDeck_CardMask low_cards;
} pe_split_draw_rank_t;

typedef struct {
    uint64_t deals;
    uint64_t denominator;      /* 2 * PE_SPLIT_HALF_UNITS * deals */
    uint64_t share_units[PE_SPLIT_MAX_PLAYERS];
    uint64_t badugi_units[PE_SPLIT_MAX_PLAYERS]; /* Half-denominator units. */
    uint64_t low_units[PE_SPLIT_MAX_PLAYERS];
} pe_split_draw_equity_t;

/*
 * Rank one complete five-card holding. The Badugi half uses the best legal
 * subset: ace low for Badacey (4-3-2-A best) and ace high for Badeucey
 * (5-4-3-2 best, as in the WSOP rules). The other half uses all five cards,
 * unrestricted A-5 for Badacey and ace-high 2-7 for Badeucey. The two
 * values use different encodings and must never be compared to each other,
 * nor Badugi values across the two rules.
 * Outputs are defined only on success. A zero-to-four-card holding returns
 * INSUFFICIENT. More than five cards or bits outside the deck are invalid.
 */
POKEREVAL_EXPORT pe_split_draw_status_t pe_split_draw_rank(
    pe_split_draw_rule_t rule, StdDeck_CardMask cards,
    pe_split_draw_rank_t *out);

/*
 * Draw missing cards without replacement to complete each five-card
 * holding. Known pockets and dead cards must be disjoint. No board is used.
 * samples=0 exhaustively enumerates unordered draws per seat, subject to
 * PE_SPLIT_MAX_EXACT_DEALS. Otherwise samples deals are drawn using a local
 * seeded PRNG. Each half is shared equally by its winners. The exact share
 * of seat i is share_units[i]/denominator. The separate half awards use
 * denominator/2. Outputs are defined only on success.
 */
POKEREVAL_EXPORT pe_split_draw_status_t pe_split_draw_equity(
    pe_split_draw_rule_t rule, const StdDeck_CardMask *pockets, int npockets,
    StdDeck_CardMask dead, uint32_t samples, uint64_t seed,
    pe_split_draw_equity_t *out);

#ifdef __cplusplus
}
#endif
#endif
