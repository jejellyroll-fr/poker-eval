#include <poker_eval/solver/pe_multiboard_cards.h>
#include <poker_eval/core/eval.h>
#include <poker_eval/core/handval_low.h>
#include <poker_eval/core/low_eval.h>
#include <poker_eval/core/low_qualifier.h>
#include <string.h>
#include <stdlib.h>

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
        cards->variant > PE_MB_CARDS_PLO4_HILO8 || cards->players < 2 ||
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

static pe_mb_multi_context_t *create_cards_internal(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    pe_mb_multi_deal_t *derived, pe_mb_multi_policy_fn policy, void *policy_user,
    int streets, pe_mb_multi_street_policy_fn street_policy, void *street_user,
    unsigned restrictions, const pe_mb_board_weights_t *board_weights, size_t pot_rows,
    int generalized, pe_mb_multi_boards_policy_fn boards_policy)
{
    pe_mb_multi_ranks_t *ranks=NULL;
    pe_mb_multi_deal_t *deals=NULL;
    pe_mb_multi_runout_t *runouts=NULL;
    pe_mb_multi_boards_runout_t *boards_runouts=NULL;
    uint64_t (*private_sets)[PE_MB_MULTI_MAX_PLAYERS]=NULL;
    pe_mb_multi_context_t *ctx=NULL;
    unsigned types[PE_MB_MULTI_MAX_PLAYERS] = {0};
    uint32_t total = 0;
    if (!rules || !cards || !weights || !count || count > PE_MB_MULTI_EXT_MAX_DEALS ||
        rules->players < (streets ? 2 : 3) || rules->players > PE_MB_MULTI_MAX_PLAYERS) return NULL;
    if (board_weights && (!pot_rows || !pe_mb_board_weights_valid(board_weights, pot_rows,
        (size_t)rules->players - 1u, cards[0].boards))) return NULL;
    ranks=calloc(count,sizeof(*ranks));
    deals=calloc(count,sizeof(*deals));
    private_sets=calloc(count,sizeof(*private_sets));
    if (streets && !generalized) runouts=calloc(count,sizeof(*runouts));
    if (generalized) boards_runouts=calloc(count,sizeof(*boards_runouts));
    if (!ranks || !deals || !private_sets || (streets && !generalized && !runouts) ||
        (generalized && !boards_runouts)) goto done;
    for (size_t d = 0; d < count; ++d) {
        const pe_mb_cards_t *c = &cards[d];
        if (c->players != rules->players || (streets && !generalized && c->boards != 2) ||
            !weights[d] || weights[d] > PE_MB_MULTI_MAX_WEIGHT - total ||
            pe_mb_multi_rank_cards(c, &ranks[d])) goto done;
        if (generalized) for (int b = 0; b < c->boards; ++b) {
            boards_runouts[d].turn[b] = c->board_cards[b][3];
            boards_runouts[d].river[b] = c->board_cards[b][4];
        }
        else if (streets) for (int b = 0; b < 2; ++b) {
            runouts[d].turn[b] = c->board_cards[b][3];
            runouts[d].river[b] = c->board_cards[b][4];
        }
        total += weights[d];
        if (d) {
            if (c->variant != cards[0].variant || c->boards != cards[0].boards ||
                card_set(c->dead, c->dead_count) != card_set(cards[0].dead, cards[0].dead_count)) goto done;
            for (int b = 0; b < c->boards; ++b)
                if (card_set(c->board_cards[b], 3) != card_set(cards[0].board_cards[b], 3)) goto done;
        }
        int holes = c->variant == PE_MB_CARDS_NLHE ? 2 : 4;
        deals[d].weight = weights[d];
        for (int p = 0; p < c->players; ++p) {
            private_sets[d][p] = card_set(c->private_cards[p], holes);
            size_t prior = 0;
            while (prior < d && private_sets[prior][p] != private_sets[d][p]) ++prior;
            if (prior == d && types[p] >= PE_MB_MULTI_MAX_TYPES) goto done;
            deals[d].type[p] = prior < d ? deals[prior].type[p] : (uint8_t)types[p]++;
        }
    }
    if (generalized)
        ctx = pe_mb_multi_create_streets_ranked_boards_restricted(rules, deals, boards_runouts,
            ranks, count, cards[0].boards, cards[0].variant == PE_MB_CARDS_PLO4_HILO8,
            board_weights, pot_rows, boards_policy, street_user, restrictions);
    else if (streets && board_weights)
        ctx = pe_mb_multi_create_streets_ranked_weighted_restricted(rules, deals, runouts, ranks,
            count, cards[0].variant == PE_MB_CARDS_PLO4_HILO8, board_weights, pot_rows,
            street_policy, street_user, restrictions);
    else if (streets)
        ctx = pe_mb_multi_create_streets_ranked_restricted(rules, deals, runouts, ranks, count,
            cards[0].variant == PE_MB_CARDS_PLO4_HILO8, street_policy, street_user, restrictions);
    else if (board_weights)
        ctx = pe_mb_multi_create_ranked_weighted_restricted(rules, deals, ranks, count, cards[0].boards,
            cards[0].variant == PE_MB_CARDS_PLO4_HILO8, board_weights, pot_rows, policy, policy_user, restrictions);
    else
        ctx = pe_mb_multi_create_ranked(rules, deals, ranks, count,
            cards[0].boards, cards[0].variant == PE_MB_CARDS_PLO4_HILO8, policy, policy_user);
    if (ctx && derived)
        for (size_t d = 0; d < count; ++d) derived[d] = deals[d];
done:
    free(boards_runouts); free(runouts); free(private_sets); free(deals); free(ranks);
    return ctx;
}

static pe_mb_multi_context_t *create_cards(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    pe_mb_multi_deal_t *derived, pe_mb_multi_policy_fn policy, void *policy_user,
    int streets, pe_mb_multi_street_policy_fn street_policy, void *street_user,
    unsigned restrictions, const pe_mb_board_weights_t *board_weights, size_t pot_rows)
{
    return create_cards_internal(rules, cards, weights, count, derived, policy, policy_user,
        streets, street_policy, street_user, restrictions, board_weights, pot_rows, 0, NULL);
}

pe_mb_multi_context_t *pe_mb_multi_create_street_cards_boards_restricted(
    const pe_mb_multi_rules_t *rules, const pe_mb_cards_t *cards, const uint32_t *weights,
    size_t count, const pe_mb_board_weights_t *board_weights, size_t pot_rows,
    pe_mb_multi_deal_t *derived, pe_mb_multi_boards_policy_fn policy,
    void *policy_user, unsigned restrictions)
{
    if (!board_weights && pot_rows) return NULL;
    return create_cards_internal(rules, cards, weights, count, derived, NULL, NULL, 1, NULL,
        policy_user, restrictions, board_weights, pot_rows, 1, policy);
}

pe_mb_multi_context_t *pe_mb_multi_create_cards(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    pe_mb_multi_deal_t *derived, pe_mb_multi_policy_fn policy, void *policy_user)
{
    return create_cards(rules, cards, weights, count, derived, policy, policy_user, 0, NULL, NULL, 0u, NULL, 0);
}

pe_mb_multi_context_t *pe_mb_multi_create_cards_weighted(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    const pe_mb_board_weights_t *board_weights, size_t pot_rows, pe_mb_multi_deal_t *derived,
    pe_mb_multi_policy_fn policy, void *policy_user)
{
    return pe_mb_multi_create_cards_weighted_restricted(rules, cards, weights, count,
        board_weights, pot_rows, derived, policy, policy_user, 0u);
}

pe_mb_multi_context_t *pe_mb_multi_create_cards_weighted_restricted(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    const pe_mb_board_weights_t *board_weights, size_t pot_rows, pe_mb_multi_deal_t *derived,
    pe_mb_multi_policy_fn policy, void *policy_user, unsigned restrictions)
{
    if (!board_weights) return NULL;
    return create_cards(rules, cards, weights, count, derived, policy, policy_user, 0, NULL, NULL,
                        restrictions, board_weights, pot_rows);
}

pe_mb_multi_context_t *pe_mb_multi_create_street_cards(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    pe_mb_multi_deal_t *derived, pe_mb_multi_street_policy_fn policy, void *policy_user)
{
    return pe_mb_multi_create_street_cards_restricted(rules, cards, weights, count, derived,
                                                       policy, policy_user, 0u);
}

pe_mb_multi_context_t *pe_mb_multi_create_street_cards_restricted(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    pe_mb_multi_deal_t *derived, pe_mb_multi_street_policy_fn policy,
    void *policy_user, unsigned restrictions)
{
    return create_cards(rules, cards, weights, count, derived, NULL, NULL, 1,
                        policy, policy_user, restrictions, NULL, 0);
}

pe_mb_multi_context_t *pe_mb_multi_create_street_cards_weighted_restricted(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    const pe_mb_board_weights_t *board_weights, size_t pot_rows, pe_mb_multi_deal_t *derived,
    pe_mb_multi_street_policy_fn policy, void *policy_user, unsigned restrictions)
{
    if (!board_weights) return NULL;
    return create_cards(rules, cards, weights, count, derived, NULL, NULL, 1,
                        policy, policy_user, restrictions, board_weights, pot_rows);
}

typedef struct {
    pe_mb_scheduled_deal_t *deals;
    size_t count, capacity;
    int ordered;
    pe_mb_cards_t base;
} scheduled_collection_t;

static int collect_scheduled(const pe_mb_joint_boards_t *boards, void *user)
{
    scheduled_collection_t *collection = user;
    pe_mb_cards_t cards = collection->base;
    for (int b = 0; b < cards.boards; ++b) {
        for (int i = 0; i < 3; ++i) cards.board_cards[b][i] = boards->cards[b][i];
        /* Only the flop-only game can marginalize turn/river order. */
        uint8_t a = boards->cards[b][3], c = boards->cards[b][4];
        cards.board_cards[b][3] = collection->ordered || a < c ? a : c;
        cards.board_cards[b][4] = collection->ordered || a < c ? c : a;
    }
    for (size_t d = 0; d < collection->count; ++d) {
        int same = 1;
        for (int b = 0; b < cards.boards; ++b)
            if (memcmp(cards.board_cards[b], collection->deals[d].cards.board_cards[b], 5))
                same = 0;
        if (same) {
            ++collection->deals[d].weight;
            return 0;
        }
    }
    if (collection->count == collection->capacity) return 1;
    collection->deals[collection->count].cards = cards;
    collection->deals[collection->count++].weight = 1;
    return 0;
}

static pe_mb_multi_context_t *create_joint_game_internal(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *flops, const uint8_t *deck, size_t deck_count,
    const uint8_t *schedule, size_t schedule_count, uint64_t budget, int sampled, uint64_t seed,
    int streets, pe_mb_multi_street_policy_fn street_policy,
    size_t capacity,
    pe_mb_scheduled_deal_t *deals_out, pe_mb_multi_deal_t *derived,
    size_t *count_out, uint64_t *ordered_count, pe_mb_multi_policy_fn policy, void *policy_user,
    const pe_mb_board_weights_t *board_weights, size_t pot_rows, unsigned restrictions,
    int generalized, pe_mb_multi_boards_policy_fn boards_policy)
{
    pe_mb_joint_config_t joint = {0};
    scheduled_collection_t collection = {0};
    pe_mb_cards_t *cards=NULL;
    pe_mb_multi_deal_t *local_derived=NULL;
    uint32_t *weights=NULL;
    pe_mb_multi_context_t *ctx=NULL;
    uint64_t total;
    int holes, status;
    if (!rules || !flops || !deck || !count_out || !deck_count ||
        deck_count > PE_MB_JOINT_CARDS || !budget || budget > PE_MB_MULTI_MAX_WEIGHT ||
        !capacity || capacity > PE_MB_MULTI_EXT_MAX_DEALS || (streets && !generalized && flops->boards != 2) ||
        flops->variant < PE_MB_CARDS_NLHE || flops->variant > PE_MB_CARDS_PLO4_HILO8 ||
        flops->players < (generalized ? 2 : 3) || flops->players > PE_MB_MULTI_MAX_PLAYERS ||
        flops->players != rules->players || flops->boards < 2 || flops->boards > PE_MB_SETTLE_BOARDS ||
        flops->dead_count < 0 || flops->dead_count > PE_MB_JOINT_CARDS ||
        schedule_count != (size_t)(2 * flops->boards)) return NULL;
    if (board_weights && (!pot_rows || !pe_mb_board_weights_valid(board_weights, pot_rows,
        (size_t)rules->players - 1u, flops->boards))) return NULL;
    collection.capacity=capacity;
    collection.ordered=streets;
    collection.deals=calloc(capacity,sizeof(*collection.deals));
    cards=calloc(capacity,sizeof(*cards));
    local_derived=calloc(capacity,sizeof(*local_derived));
    weights=calloc(capacity,sizeof(*weights));
    if (!collection.deals || !cards || !local_derived || !weights) goto done;
    joint.deck_count = (uint8_t)deck_count;
    for (size_t i = 0; i < deck_count; ++i) joint.deck[i] = deck[i];
    joint.board_count = (uint8_t)flops->boards;
    holes = flops->variant == PE_MB_CARDS_NLHE ? 2 : 4;
    for (int p = 0; p < flops->players; ++p)
        for (int h = 0; h < holes; ++h)
            joint.private_cards[joint.private_count++] = flops->private_cards[p][h];
    joint.dead_count = (uint8_t)flops->dead_count;
    for (size_t i = 0; i < joint.dead_count; ++i) joint.dead[i] = flops->dead[i];
    for (int b = 0; b < flops->boards; ++b) {
        joint.prefix_count[b] = 3;
        joint.draw_count[b] = 2;
        for (int i = 0; i < 3; ++i) joint.prefix[b][i] = flops->board_cards[b][i];
    }
    collection.base.variant = flops->variant;
    collection.base.players = flops->players;
    collection.base.boards = flops->boards;
    collection.base.dead_count = flops->dead_count;
    for (size_t i = 0; i < joint.dead_count; ++i) collection.base.dead[i] = flops->dead[i];
    for (int p = 0; p < flops->players; ++p)
        for (int i = 0; i < holes; ++i) collection.base.private_cards[p][i] = flops->private_cards[p][i];
    status = sampled
        ? pe_mb_joint_sample_scheduled(&joint, schedule, schedule_count, budget, seed,
                                       collect_scheduled, &collection, &total)
        : pe_mb_joint_enumerate_scheduled(&joint, schedule, schedule_count, budget,
                                          collect_scheduled, &collection, &total);
    if (status != PE_MB_JOINT_OK) goto done;
    for (size_t d = 0; d < collection.count; ++d) {
        cards[d] = collection.deals[d].cards;
        weights[d] = collection.deals[d].weight;
    }
    if (generalized)
        ctx = pe_mb_multi_create_street_cards_boards_restricted(rules, cards, weights,
            collection.count, board_weights, pot_rows, local_derived, boards_policy, policy_user, restrictions);
    else if (board_weights && streets)
        ctx = pe_mb_multi_create_street_cards_weighted_restricted(rules, cards, weights,
            collection.count, board_weights, pot_rows, local_derived, street_policy, policy_user, restrictions);
    else if (board_weights)
        ctx = pe_mb_multi_create_cards_weighted_restricted(rules, cards, weights, collection.count,
            board_weights, pot_rows, local_derived, policy, policy_user, restrictions);
    else ctx = streets ? pe_mb_multi_create_street_cards(rules, cards, weights,
        collection.count, local_derived, street_policy, policy_user) :
        pe_mb_multi_create_cards(rules, cards, weights,
        collection.count, local_derived, policy, policy_user);
    if (!ctx) goto done;
    for (size_t d = 0; d < collection.count; ++d) {
        if (deals_out) deals_out[d] = collection.deals[d];
        if (derived) derived[d] = local_derived[d];
    }
    *count_out = collection.count;
    if (ordered_count) *ordered_count = total;
done:
    free(weights); free(local_derived); free(cards); free(collection.deals);
    return ctx;
}

static pe_mb_multi_context_t *create_joint_game(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *flops, const uint8_t *deck, size_t deck_count,
    const uint8_t *schedule, size_t schedule_count, uint64_t budget, int sampled, uint64_t seed,
    int streets, pe_mb_multi_street_policy_fn street_policy, size_t capacity,
    pe_mb_scheduled_deal_t *deals_out, pe_mb_multi_deal_t *derived,
    size_t *count_out, uint64_t *ordered_count, pe_mb_multi_policy_fn policy, void *policy_user,
    const pe_mb_board_weights_t *board_weights, size_t pot_rows, unsigned restrictions)
{
    return create_joint_game_internal(rules, flops, deck, deck_count, schedule, schedule_count,
        budget, sampled, seed, streets, street_policy, capacity, deals_out, derived, count_out,
        ordered_count, policy, policy_user, board_weights, pot_rows, restrictions, 0, NULL);
}

pe_mb_multi_context_t *pe_mb_multi_create_joint_street_boards(
    const pe_mb_multi_rules_t *rules, const pe_mb_cards_t *flops,
    const uint8_t *deck, size_t deck_count, const uint8_t *schedule, size_t schedule_count,
    const pe_mb_joint_game_options_t *options, pe_mb_scheduled_deal_t *deals_out,
    pe_mb_multi_deal_t *derived, size_t *count_out, uint64_t *ordered_count,
    pe_mb_multi_boards_policy_fn policy, void *policy_user)
{
    if (!options || options->streets != 1 || (options->sampled != 0 && options->sampled != 1) ||
        (!options->board_weights && options->pot_rows) ||
        (options->restrictions & ~PE_MB_RESTRICT_FOLD_OR_ALLIN)) return NULL;
    return create_joint_game_internal(rules, flops, deck, deck_count, schedule, schedule_count,
        options->budget, options->sampled, options->seed, 1, NULL, options->capacity,
        deals_out, derived, count_out, ordered_count, NULL, policy_user, options->board_weights,
        options->pot_rows, options->restrictions, 1, policy);
}

pe_mb_multi_context_t *pe_mb_multi_create_joint_weighted(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *flops, const uint8_t *deck, size_t deck_count,
    const uint8_t *schedule, size_t schedule_count, const pe_mb_joint_game_options_t *options,
    pe_mb_scheduled_deal_t *deals_out, pe_mb_multi_deal_t *derived, size_t *count_out,
    uint64_t *ordered_count, pe_mb_multi_policy_fn policy,
    pe_mb_multi_street_policy_fn street_policy, void *policy_user)
{
    if (!options || !options->board_weights || (options->sampled != 0 && options->sampled != 1) ||
        (options->streets != 0 && options->streets != 1) ||
        (options->streets ? policy != NULL : street_policy != NULL) ||
        (options->restrictions & ~PE_MB_RESTRICT_FOLD_OR_ALLIN)) return NULL;
    return create_joint_game(rules, flops, deck, deck_count, schedule, schedule_count,
        options->budget, options->sampled, options->seed, options->streets, street_policy,
        options->capacity, deals_out, derived, count_out, ordered_count, policy, policy_user,
        options->board_weights, options->pot_rows, options->restrictions);
}

pe_mb_multi_context_t *pe_mb_multi_create_scheduled(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *flops, const uint8_t *deck, size_t deck_count,
    const uint8_t *schedule, size_t schedule_count, uint64_t max_ordered,
    pe_mb_scheduled_deal_t *deals_out, pe_mb_multi_deal_t *derived,
    size_t *count_out, uint64_t *ordered_count, pe_mb_multi_policy_fn policy, void *policy_user)
{
    return create_joint_game(rules,flops,deck,deck_count,schedule,schedule_count,max_ordered,0,0,0,NULL,PE_MB_MULTI_MAX_DEALS,
                             deals_out,derived,count_out,ordered_count,policy,policy_user,NULL,0,0);
}

pe_mb_multi_context_t *pe_mb_multi_create_sampled(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *flops, const uint8_t *deck, size_t deck_count,
    const uint8_t *schedule, size_t schedule_count, uint64_t samples, uint64_t seed,
    pe_mb_scheduled_deal_t *deals_out, pe_mb_multi_deal_t *derived,
    size_t *count_out, pe_mb_multi_policy_fn policy, void *policy_user)
{
    return create_joint_game(rules,flops,deck,deck_count,schedule,schedule_count,samples,1,seed,0,NULL,PE_MB_MULTI_MAX_DEALS,
                             deals_out,derived,count_out,NULL,policy,policy_user,NULL,0,0);
}

pe_mb_multi_context_t *pe_mb_multi_create_sampled_extended(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *flops, const uint8_t *deck, size_t deck_count,
    const uint8_t *schedule, size_t schedule_count, uint64_t samples, uint64_t seed,
    size_t capacity, pe_mb_scheduled_deal_t *deals_out, pe_mb_multi_deal_t *derived,
    size_t *count_out, pe_mb_multi_policy_fn policy, void *policy_user)
{
    return create_joint_game(rules,flops,deck,deck_count,schedule,schedule_count,samples,1,seed,0,NULL,capacity,
                             deals_out,derived,count_out,NULL,policy,policy_user,NULL,0,0);
}

pe_mb_multi_context_t *pe_mb_multi_create_sampled_streets(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *flops, const uint8_t *deck, size_t deck_count,
    const uint8_t *schedule, size_t schedule_count, uint64_t samples, uint64_t seed,
    size_t capacity, pe_mb_scheduled_deal_t *deals_out, pe_mb_multi_deal_t *derived,
    size_t *count_out, pe_mb_multi_street_policy_fn policy, void *policy_user)
{
    return create_joint_game(rules,flops,deck,deck_count,schedule,schedule_count,samples,1,seed,1,policy,capacity,
                             deals_out,derived,count_out,NULL,NULL,policy_user,NULL,0,0);
}
