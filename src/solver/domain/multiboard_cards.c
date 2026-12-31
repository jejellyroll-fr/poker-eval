#include <poker_eval/solver/pe_multiboard_cards.h>
#include <poker_eval/core/eval.h>
#include <poker_eval/core/handval_low.h>
#include <poker_eval/core/low_eval.h>
#include <poker_eval/core/low_qualifier.h>

static int take_card(uint64_t *used, unsigned card)
{
    if (card >= PE_MB_JOINT_CARDS || (*used & (UINT64_C(1) << card))) return -1;
    *used |= UINT64_C(1) << card;
    return 0;
}

int pe_mb_multi_rank_cards(const pe_mb_cards_t *cards, pe_mb_multi_ranks_t *ranks)
{
    pe_mb_multi_ranks_t result = {0};
    uint64_t used = 0;
    if (!cards || !ranks || cards->variant < PE_MB_CARDS_NLHE ||
        cards->variant > PE_MB_CARDS_PLO4_HILO8 || cards->players < 3 ||
        cards->players > PE_MB_MULTI_MAX_PLAYERS || cards->boards < 2 ||
        cards->boards > PE_MB_SETTLE_BOARDS || cards->dead_count < 0 ||
        cards->dead_count > PE_MB_JOINT_CARDS) return -1;
    int holes = cards->variant == PE_MB_CARDS_NLHE ? 2 : 4;
    for (int p = 0; p < cards->players; ++p)
        for (int i = 0; i < holes; ++i)
            if (take_card(&used, cards->private_cards[p][i])) return -1;
    for (int b = 0; b < cards->boards; ++b)
        for (int i = 0; i < PE_MB_JOINT_BOARD_SIZE; ++i)
            if (take_card(&used, cards->board_cards[b][i])) return -1;
    for (int i = 0; i < cards->dead_count; ++i)
        if (take_card(&used, cards->dead[i])) return -1;

    for (int b = 0; b < cards->boards; ++b) for (int p = 0; p < cards->players; ++p) {
        StdDeck_CardMask board;
        StdDeck_CardMask_RESET(board);
        for (int i = 0; i < PE_MB_JOINT_BOARD_SIZE; ++i)
            StdDeck_CardMask_SET(board, cards->board_cards[b][i]);
        if (holes == 2) {
            for (int i = 0; i < holes; ++i) StdDeck_CardMask_SET(board, cards->private_cards[p][i]);
            result.high[b][p] = StdDeck_StdRules_EVAL_N(board, 7);
        } else {
            HandVal high = 0;
            LowHandVal low = UINT32_MAX;
            for (int h = 0; h < 4; ++h) for (int j = h + 1; j < 4; ++j)
                for (int x = 0; x < 5; ++x) for (int y = x + 1; y < 5; ++y)
                    for (int z = y + 1; z < 5; ++z) {
                        StdDeck_CardMask hand;
                        StdDeck_CardMask_RESET(hand);
                        StdDeck_CardMask_SET(hand, cards->private_cards[p][h]);
                        StdDeck_CardMask_SET(hand, cards->private_cards[p][j]);
                        StdDeck_CardMask_SET(hand, cards->board_cards[b][x]);
                        StdDeck_CardMask_SET(hand, cards->board_cards[b][y]);
                        StdDeck_CardMask_SET(hand, cards->board_cards[b][z]);
                        HandVal v = StdDeck_StdRules_EVAL_N(hand, 5);
                        if (v > high) high = v;
                        if (cards->variant == PE_MB_CARDS_PLO4_HILO8) {
                            LowHandVal l = pe_eval_low_a5(hand);
                            if (pe_low_qualify5(l, LOW_QUALIFIER_8) && l < low) low = l;
                        }
                    }
            result.high[b][p] = high;
            if (low != UINT32_MAX) {
                result.low[b][p] = low;
                result.low_qualified[b] |= 1u << p;
            }
        }
    }
    *ranks = result;
    return 0;
}

static uint64_t card_set(const uint8_t *cards, int count)
{
    uint64_t mask = 0;
    for (int i = 0; i < count; ++i) mask |= UINT64_C(1) << cards[i];
    return mask;
}

pe_mb_multi_context_t *pe_mb_multi_create_cards(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    pe_mb_multi_deal_t *derived, pe_mb_multi_policy_fn policy, void *policy_user)
{
    pe_mb_multi_ranks_t ranks[PE_MB_MULTI_MAX_DEALS];
    pe_mb_multi_deal_t deals[PE_MB_MULTI_MAX_DEALS] = {0};
    uint64_t private_sets[PE_MB_MULTI_MAX_DEALS][PE_MB_MULTI_MAX_PLAYERS];
    unsigned types[PE_MB_MULTI_MAX_PLAYERS] = {0};
    uint32_t total = 0;
    if (!rules || !cards || !weights || !count || count > PE_MB_MULTI_MAX_DEALS ||
        rules->players < 3 || rules->players > PE_MB_MULTI_MAX_PLAYERS) return NULL;
    for (size_t d = 0; d < count; ++d) {
        const pe_mb_cards_t *c = &cards[d];
        if (c->players != rules->players || !weights[d] || weights[d] > PE_MB_MULTI_MAX_WEIGHT - total ||
            pe_mb_multi_rank_cards(c, &ranks[d])) return NULL;
        total += weights[d];
        if (d) {
            if (c->variant != cards[0].variant || c->boards != cards[0].boards ||
                card_set(c->dead, c->dead_count) != card_set(cards[0].dead, cards[0].dead_count)) return NULL;
            for (int b = 0; b < c->boards; ++b)
                if (card_set(c->board_cards[b], 3) != card_set(cards[0].board_cards[b], 3)) return NULL;
        }
        int holes = c->variant == PE_MB_CARDS_NLHE ? 2 : 4;
        deals[d].weight = weights[d];
        for (int p = 0; p < c->players; ++p) {
            private_sets[d][p] = card_set(c->private_cards[p], holes);
            size_t prior = 0;
            while (prior < d && private_sets[prior][p] != private_sets[d][p]) ++prior;
            deals[d].type[p] = prior < d ? deals[prior].type[p] : (uint8_t)types[p]++;
        }
    }
    pe_mb_multi_context_t *ctx = pe_mb_multi_create_ranked(rules, deals, ranks, count,
        cards[0].boards, cards[0].variant == PE_MB_CARDS_PLO4_HILO8, policy, policy_user);
    if (ctx && derived)
        for (size_t d = 0; d < count; ++d) derived[d] = deals[d];
    return ctx;
}
