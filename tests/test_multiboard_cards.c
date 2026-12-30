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

int main(void)
{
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
