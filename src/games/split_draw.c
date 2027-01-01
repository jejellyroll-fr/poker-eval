/*
 * Explicit Badacey and Badeucey component ranking and equity.
 * Copyright (C) 2026 Poker-eval contributors
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include <poker_eval/games/split_draw.h>
#include <poker_eval/core/low_eval.h>
#include <poker_eval/core/pcg_rng.h>
#include <string.h>

static int valid_rule(pe_split_draw_rule_t rule)
{
    return rule == PE_SPLIT_BADACEY_A5 || rule == PE_SPLIT_BADEUCEY_27;
}

static int valid_mask(StdDeck_CardMask cards)
{
    StdDeck_CardMask full, outside, invalid;
    int i;
    StdDeck_CardMask_RESET(full);
    for (i = 0; i < StdDeck_N_CARDS; ++i) StdDeck_CardMask_SET(full, i);
    StdDeck_CardMask_NOT(outside, full);
    StdDeck_CardMask_AND(invalid, cards, outside);
    return !StdDeck_CardMask_ANY_SET(invalid, invalid);
}

static void rank_complete(pe_split_draw_rule_t rule, StdDeck_CardMask cards,
                          pe_split_draw_rank_t *out)
{
    int size;
    if (rule == PE_SPLIT_BADACEY_A5) {
        /* Badacey: ace-low Badugi and unrestricted A-5. */
        BadugiEval_GetBestBadugi(cards, 5, &out->badugi_cards, &size);
        out->badugi_value = StdDeck_BadugiRules_EVAL_N(cards, 5);
        out->low_value = pe_eval_low_a5(cards);
    } else {
        /* Badeucey: aces high in both halves. */
        out->badugi_value = BadugiEval_RankAceHigh(cards, &out->badugi_cards, &size);
        out->low_value = pe_eval_low_27(cards);
    }
    out->low_cards = cards;
}

pe_split_draw_status_t pe_split_draw_rank(
    pe_split_draw_rule_t rule, StdDeck_CardMask cards,
    pe_split_draw_rank_t *out)
{
    int n;
    if (!valid_rule(rule)) return PE_SPLIT_INVALID_RULE;
    if (!out || !valid_mask(cards)) return PE_SPLIT_INVALID_INPUT;
    n = StdDeck_numCards(cards);
    if (n < 5) return PE_SPLIT_INSUFFICIENT;
    if (n != 5) return PE_SPLIT_INVALID_INPUT;
    rank_complete(rule, cards, out);
    return PE_SPLIT_OK;
}

typedef struct {
    pe_split_draw_rule_t rule;
    int players;
    int available[StdDeck_N_CARDS];
    int navailable;
    int used[StdDeck_N_CARDS];
    int missing[PE_SPLIT_MAX_PLAYERS];
    StdDeck_CardMask hands[PE_SPLIT_MAX_PLAYERS];
    pe_split_draw_equity_t *result;
} split_context_t;

static void score_deal(split_context_t *ctx)
{
    pe_split_draw_rank_t ranks[PE_SPLIT_MAX_PLAYERS];
    BadugiHandVal best_badugi = 0;
    LowHandVal best_low = 0;
    int nb = 0, nl = 0, i;
    for (i = 0; i < ctx->players; ++i) {
        rank_complete(ctx->rule, ctx->hands[i], &ranks[i]);
        if (i == 0 || ranks[i].badugi_value > best_badugi) {
            best_badugi = ranks[i].badugi_value;
            nb = 1;
        } else if (ranks[i].badugi_value == best_badugi) ++nb;
        if (i == 0 || ranks[i].low_value < best_low) {
            best_low = ranks[i].low_value;
            nl = 1;
        } else if (ranks[i].low_value == best_low) ++nl;
    }
    for (i = 0; i < ctx->players; ++i) {
        if (ranks[i].badugi_value == best_badugi) {
            unsigned units = PE_SPLIT_HALF_UNITS / (unsigned)nb;
            ctx->result->badugi_units[i] += units;
            ctx->result->share_units[i] += units;
        }
        if (ranks[i].low_value == best_low) {
            unsigned units = PE_SPLIT_HALF_UNITS / (unsigned)nl;
            ctx->result->low_units[i] += units;
            ctx->result->share_units[i] += units;
        }
    }
    ++ctx->result->deals;
}

/* Number of unordered draws for one seat. n <= 52 and k <= 5. */
static uint64_t choose_count(int n, int k)
{
    uint64_t result = 1;
    int i;
    for (i = 1; i <= k; ++i)
        result = result * (uint64_t)(n - k + i) / (uint64_t)i;
    return result;
}

static void enumerate_seat(split_context_t *ctx, int seat);

static void enumerate_cards(split_context_t *ctx, int seat, int start, int left)
{
    int i;
    if (left == 0) {
        enumerate_seat(ctx, seat + 1);
        return;
    }
    for (i = start; i < ctx->navailable; ++i) {
        int card = ctx->available[i];
        if (ctx->used[i]) continue;
        ctx->used[i] = 1;
        StdDeck_CardMask_SET(ctx->hands[seat], card);
        enumerate_cards(ctx, seat, i + 1, left - 1);
        StdDeck_CardMask_UNSET(ctx->hands[seat], card);
        ctx->used[i] = 0;
    }
}

static void enumerate_seat(split_context_t *ctx, int seat)
{
    if (seat == ctx->players) {
        score_deal(ctx);
        return;
    }
    enumerate_cards(ctx, seat, 0, ctx->missing[seat]);
}

pe_split_draw_status_t pe_split_draw_equity(
    pe_split_draw_rule_t rule, const StdDeck_CardMask *pockets, int npockets,
    StdDeck_CardMask dead, uint32_t samples, uint64_t seed,
    pe_split_draw_equity_t *out)
{
    split_context_t ctx;
    StdDeck_CardMask occupied, overlap, merged;
    int i, j, need = 0;
    uint64_t deals = 1;
    pe_rng_t rng;
    if (!valid_rule(rule)) return PE_SPLIT_INVALID_RULE;
    if (!out || !pockets || npockets < 2 || npockets > PE_SPLIT_MAX_PLAYERS ||
        !valid_mask(dead)) return PE_SPLIT_INVALID_INPUT;
    if (samples > PE_SPLIT_MAX_SAMPLES) return PE_SPLIT_LIMIT;
    memset(&ctx, 0, sizeof(ctx));
    memset(out, 0, sizeof(*out));
    ctx.rule = rule;
    ctx.players = npockets;
    ctx.result = out;
    occupied = dead;
    for (i = 0; i < npockets; ++i) {
        int n;
        if (!valid_mask(pockets[i])) return PE_SPLIT_INVALID_INPUT;
        StdDeck_CardMask_AND(overlap, occupied, pockets[i]);
        if (StdDeck_CardMask_ANY_SET(overlap, overlap)) return PE_SPLIT_INVALID_INPUT;
        merged = pockets[i];
        n = StdDeck_numCards(merged);
        if (n > 5) return PE_SPLIT_INVALID_INPUT;
        ctx.missing[i] = 5 - n;
        need += ctx.missing[i];
        ctx.hands[i] = pockets[i];
        StdDeck_CardMask_OR(merged, occupied, pockets[i]);
        occupied = merged;
    }
    for (i = 0; i < StdDeck_N_CARDS; ++i)
        if (!StdDeck_CardMask_CARD_IS_SET(occupied, i))
            ctx.available[ctx.navailable++] = i;
    if (need > ctx.navailable) return PE_SPLIT_INSUFFICIENT;
    if (samples == 0) {
        int remaining = ctx.navailable;
        for (i = 0; i < npockets; ++i) {
            uint64_t ways = choose_count(remaining, ctx.missing[i]);
            if (ways > PE_SPLIT_MAX_EXACT_DEALS / deals) return PE_SPLIT_LIMIT;
            deals *= ways;
            remaining -= ctx.missing[i];
        }
        enumerate_seat(&ctx, 0);
    } else {
        pe_rng_seed(&rng, seed);
        for (i = 0; (uint32_t)i < samples; ++i) {
            int deck[StdDeck_N_CARDS], pos = 0;
            memcpy(deck, ctx.available, (size_t)ctx.navailable * sizeof(deck[0]));
            for (j = 0; j < npockets; ++j) {
                int k;
                ctx.hands[j] = pockets[j];
                for (k = 0; k < ctx.missing[j]; ++k) {
                    int pick = pos + (int)pe_rng_below(&rng, (uint32_t)(ctx.navailable - pos));
                    int tmp = deck[pick];
                    deck[pick] = deck[pos];
                    deck[pos] = tmp;
                    StdDeck_CardMask_SET(ctx.hands[j], deck[pos]);
                    ++pos;
                }
            }
            score_deal(&ctx);
        }
    }
    out->denominator = out->deals * (uint64_t)(2u * PE_SPLIT_HALF_UNITS);
    return PE_SPLIT_OK;
}
