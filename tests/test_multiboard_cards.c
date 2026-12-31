#include <poker_eval/solver/pe_multiboard_cards.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed %d: %s\n", __LINE__, #x); return 1; } } while (0)
typedef struct {
    pe_mb_cards_t cards;
    uint64_t high[PE_MB_SETTLE_BOARDS][PE_MB_MULTI_MAX_PLAYERS];
    uint64_t low[PE_MB_SETTLE_BOARDS][PE_MB_MULTI_MAX_PLAYERS];
    uint32_t qualified[PE_MB_SETTLE_BOARDS];
} card_case_t;
#include "multiboard_cards_fixture.h"

static int order(uint64_t a, uint64_t b) { return (a > b) - (a < b); }

static int check_card_solver(void)
{
    pe_mb_cards_t cards[3] = {card_cases[0].cards, card_cases[0].cards, card_cases[0].cards};
    pe_mb_multi_rules_t rules = {3, 0, 2, {12, 12, 12}, 0, PE_MB_MULTI_NL};
    pe_mb_multi_deal_t derived[3] = {0}, saved[3];
    uint32_t weights[3] = {2, 1, 3};
    uint8_t tmp = cards[1].private_cards[0][0];
    cards[1].private_cards[0][0] = cards[1].private_cards[0][1];
    cards[1].private_cards[0][1] = tmp;
    tmp = cards[1].board_cards[0][0];
    cards[1].board_cards[0][0] = cards[1].board_cards[0][1];
    cards[1].board_cards[0][1] = tmp;
    tmp = cards[1].board_cards[1][3];
    cards[1].board_cards[1][3] = cards[1].board_cards[1][4];
    cards[1].board_cards[1][4] = tmp;
    tmp = cards[2].private_cards[0][0];
    cards[2].private_cards[0][0] = cards[2].private_cards[1][0];
    cards[2].private_cards[1][0] = tmp;
    pe_mb_multi_context_t *ctx = pe_mb_multi_create_cards(&rules, cards, weights, 3, derived, NULL, NULL);
    CHECK(ctx);
    CHECK(derived[0].type[0] == derived[1].type[0] && derived[0].type[1] == derived[1].type[1]);
    CHECK(derived[0].type[0] != derived[2].type[0] && derived[0].type[1] != derived[2].type[1]);
    CHECK(derived[0].type[2] == derived[2].type[2] && derived[2].weight == 3);
    const pe_external_game_t *g = pe_mb_multi_game(ctx);
    const void *a = g->apply_chance(g->root, 0, g->user);
    const void *b = g->apply_chance(g->root, 2, g->user);
    const void *c = g->apply_chance(g->root, 3, g->user);
    CHECK(g->infoset_key(a, g->user) == g->infoset_key(b, g->user));
    CHECK(g->infoset_key(a, g->user) != g->infoset_key(c, g->user));
    pe_mb_multi_destroy(ctx);
    memcpy(saved, derived, sizeof(saved));
    cards[1].dead_count = 1; cards[1].dead[0] = 0;
    CHECK(!pe_mb_multi_create_cards(&rules, cards, weights, 3, derived, NULL, NULL));
    CHECK(!memcmp(saved, derived, sizeof(saved)));
    cards[1].dead_count = 0;
    tmp = cards[1].board_cards[0][0];
    cards[1].board_cards[0][0] = cards[1].board_cards[0][3];
    cards[1].board_cards[0][3] = tmp;
    CHECK(!pe_mb_multi_create_cards(&rules, cards, weights, 3, derived, NULL, NULL));
    CHECK(!memcmp(saved, derived, sizeof(saved)));
    return 0;
}

int main(void)
{
    CHECK(!check_card_solver());
    for (size_t i = 0; i < sizeof(card_cases) / sizeof(card_cases[0]); ++i) {
        const card_case_t *c = &card_cases[i];
        pe_mb_multi_ranks_t ranks, unchanged;
        CHECK(!pe_mb_multi_rank_cards(&c->cards, &ranks));
        for (int b = 0; b < c->cards.boards; ++b) {
            CHECK(ranks.low_qualified[b] == c->qualified[b]);
            for (int p = 0; p < c->cards.players; ++p)
                for (int q = 0; q < c->cards.players; ++q) {
                    CHECK(order(ranks.high[b][p], ranks.high[b][q]) == order(c->high[b][p], c->high[b][q]));
                    if ((c->qualified[b] & (1u << p)) && (c->qualified[b] & (1u << q)))
                        CHECK(order(ranks.low[b][p], ranks.low[b][q]) == order(c->low[b][p], c->low[b][q]));
                }
        }
        pe_mb_cards_t bad = c->cards;
        bad.dead_count = 1; bad.dead[0] = bad.private_cards[0][0];
        unchanged = ranks;
        CHECK(pe_mb_multi_rank_cards(&bad, &ranks) == -1);
        CHECK(!memcmp(&ranks, &unchanged, sizeof(ranks)));
        bad.dead[0] = 52;
        CHECK(pe_mb_multi_rank_cards(&bad, &ranks) == -1);
        bad = c->cards; bad.board_cards[1][0] = bad.board_cards[0][0];
        CHECK(pe_mb_multi_rank_cards(&bad, &ranks) == -1);
        bad = c->cards; bad.variant = (pe_mb_cards_variant_t)99;
        CHECK(pe_mb_multi_rank_cards(&bad, &ranks) == -1);
    }
    /* Connect actual evaluated cards to the native betting and payout tree. */
    pe_mb_multi_ranks_t ranks;
    CHECK(!pe_mb_multi_rank_cards(&card_cases[0].cards, &ranks));
    pe_mb_multi_rules_t rules = {3, 0, 2, {12, 12, 12}, 0, PE_MB_MULTI_NL};
    pe_mb_multi_deal_t deal = {{0, 0, 0}, 1};
    pe_mb_multi_context_t *ctx = pe_mb_multi_create_ranked(&rules, &deal, &ranks, 1, 2, 0, NULL, NULL);
    CHECK(ctx);
    const pe_external_game_t *g = pe_mb_multi_game(ctx);
    const void *s = g->apply_chance(g->root, 0, g->user);
    for (int p = 0; p < 3; ++p) s = g->apply_action(s, 0, g->user);
    CHECK(g->is_terminal(s, g->user));
    CHECK(fabs(g->terminal_value(s, 0, g->user) - 1) < 1e-12);
    CHECK(fabs(g->terminal_value(s, 1, g->user) - 1) < 1e-12);
    CHECK(fabs(g->terminal_value(s, 2, g->user) + 2) < 1e-12);
    pe_mb_multi_destroy(ctx);
    return 0;
}
