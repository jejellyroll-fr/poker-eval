/*
 * plo4_flop_call_ev.c - exact PLO4 closing flop call EV reference (issue 659)
 *
 * Independent bounded enumeration: for each legal complete joint deal the
 * folded cards stay out of the deck, two unseen board cards are enumerated
 * over the remaining deck, every live hand is ranked with exactly two hole
 * cards and three board cards, and ties split the pot. Joint weights are
 * normalised once over the legal support. No strategy is solved and no
 * approximation is substituted for missing data.
 */

#include <poker_eval/solver/pe_plo4_flop_call_ev.h>

#include <poker_eval/deck/deck_std.h>
#include <poker_eval/games/eval_omaha.h>

#include <math.h>
#include <string.h>

#define PLO4_HOLE_CARDS 4
#define PLO4_FLOP_CARDS 3
#define PLO4_MAX_LIVE PE_PLO4_FLOP_CALL_EV_MAX_LIVE_SEATS
#define PLO4_MAX_SEATS PE_PLO4_FLOP_CALL_EV_MAX_SEATS
#define PLO4_MAX_JOINT PE_PLO4_FLOP_CALL_EV_MAX_JOINT_DEALS

static int finite_value(double value)
{
    return isfinite(value) != 0;
}

static uint8_t popcount_mask(mask_t mask)
{
    uint8_t count = 0u;
    while (mask != 0u)
    {
        count = (uint8_t)(count + (mask & 1u));
        mask >>= 1u;
    }
    return count;
}

static StdDeck_CardMask to_std_mask(mask_t cards)
{
    StdDeck_CardMask result;
    int card;

    StdDeck_CardMask_RESET(result);
    for (card = 0; card < MODERN_DECK_SIZE; ++card)
        if (mask_is_set(cards, card))
            StdDeck_CardMask_SET(result, card);
    return result;
}

static int combo_cards_valid(mask_t cards)
{
    return mask_is_valid(cards) && mask_popcount(cards) == PLO4_HOLE_CARDS;
}

static pe_plo4_flop_call_ev_status_t validate_weight(double weight)
{
    if (!finite_value(weight))
        return PE_PLO4_FLOP_CALL_EV_ERR_NON_FINITE_WEIGHT;
    if (weight < 0.0)
        return PE_PLO4_FLOP_CALL_EV_ERR_NEGATIVE_WEIGHT;
    return PE_PLO4_FLOP_CALL_EV_OK;
}

static int action_is_call(const char *descriptor)
{
    return strcmp(descriptor, "call") == 0 ||
           strcmp(descriptor, "all_in_call") == 0;
}

static int action_is_fold(const char *descriptor)
{
    return strcmp(descriptor, "fold") == 0;
}

/* Canonicalize and validate the complete legal-action list. Only a closing
 * fold/call pair is supported; any additional legal action means further
 * action is possible and is rejected. */
static pe_plo4_flop_call_ev_status_t validate_actions(
    const pe_plo4_flop_call_ev_request_t *request, int *out_call_index,
    int *out_fold_index)
{
    pe_strategy_action_vocabulary_t actions;
    int call_index = -1;
    int fold_index = -1;
    size_t i;

    if (request->legal_actions == NULL || request->legal_action_count == 0u)
        return PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;
    if (pe_strategy_action_vocabulary_canonicalize(
            request->legal_actions, request->legal_action_count,
            &actions) != PE_STRATEGY_ACTION_OK)
        return PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;

    for (i = 0u; i < actions.count; ++i)
    {
        if (action_is_call(actions.descriptors[i]))
            call_index = (int)i;
        else if (action_is_fold(actions.descriptors[i]))
            fold_index = (int)i;
        else
            return PE_PLO4_FLOP_CALL_EV_ERR_FURTHER_ACTION;
    }
    if (call_index < 0 || fold_index < 0 || actions.count != 2u)
        return PE_PLO4_FLOP_CALL_EV_ERR_FURTHER_ACTION;
    *out_call_index = call_index;
    *out_fold_index = fold_index;
    return PE_PLO4_FLOP_CALL_EV_OK;
}

typedef struct
{
    mask_t live[PLO4_MAX_LIVE];
    mask_t folded;
    double weight;
} legal_deal_t;

static pe_plo4_flop_call_ev_status_t validate_known_cards(
    const pe_plo4_flop_call_ev_request_t *request)
{
    if (!mask_is_valid(request->board) ||
        mask_popcount(request->board) != PLO4_FLOP_CARDS)
        return PE_PLO4_FLOP_CALL_EV_ERR_INVALID_BOARD;
    if (!mask_is_valid(request->dead))
        return PE_PLO4_FLOP_CALL_EV_ERR_KNOWN_CONFLICT;
    if (mask_intersects(request->board, request->dead))
        return PE_PLO4_FLOP_CALL_EV_ERR_KNOWN_CONFLICT;
    return PE_PLO4_FLOP_CALL_EV_OK;
}

static pe_plo4_flop_call_ev_status_t validate_state(
    const pe_plo4_flop_call_ev_request_t *request, double *out_call_price,
    double *out_gross, double *out_rake, double *out_net)
{
    uint32_t seat_count;
    uint32_t seat;
    double max_live = 0.0;
    double sum_contributions = 0.0;
    double call_price;
    double gross;
    double rake;

    if (!finite_value(request->big_blind) || !(request->big_blind > 0.0) ||
        !finite_value(request->pot) || request->pot < 0.0 ||
        !finite_value(request->rake_fraction) ||
        request->rake_fraction < 0.0 || request->rake_fraction > 1.0 ||
        !finite_value(request->rake_cap) || request->rake_cap < 0.0)
        return PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE;
    seat_count = (uint32_t)request->live_seat_count +
                 (request->has_folded_seat ? 1u : 0u);
    if (seat_count > PLO4_MAX_SEATS)
        return PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;

    for (seat = 0u; seat < seat_count; ++seat)
    {
        double value = request->contributions[seat];
        if (!finite_value(value) || value < 0.0)
            return PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE;
        sum_contributions += value;
        if (seat < request->live_seat_count && value > max_live)
            max_live = value;
    }
    if (!finite_value(sum_contributions) ||
        sum_contributions > request->pot + 1e-9)
        return PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE;

    /* After a closing call every live seat has the same amount invested. */
    for (seat = 0u; seat < request->live_seat_count; ++seat)
    {
        if (seat == request->actor)
            continue;
        if (fabs(request->contributions[seat] - max_live) > 1e-9)
            return PE_PLO4_FLOP_CALL_EV_ERR_SIDE_POT;
    }
    if (request->has_folded_seat &&
        request->contributions[request->live_seat_count] > max_live + 1e-9)
        return PE_PLO4_FLOP_CALL_EV_ERR_SIDE_POT;

    call_price = max_live - request->contributions[request->actor];
    if (!finite_value(call_price) || !(call_price > 0.0))
        return PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE;

    gross = request->pot + call_price;
    if (!finite_value(gross) || gross <= 0.0)
        return PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE;
    rake = request->rake_fraction * gross;
    if (request->rake_cap > 0.0 && rake > request->rake_cap)
        rake = request->rake_cap;
    if (!finite_value(rake) || rake < 0.0 || rake > gross)
        return PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE;
    *out_call_price = call_price;
    *out_gross = gross;
    *out_rake = rake;
    *out_net = gross - rake;
    return PE_PLO4_FLOP_CALL_EV_OK;
}

static pe_plo4_flop_call_ev_status_t collect_factorised_deals(
    const pe_plo4_flop_call_ev_request_t *request, legal_deal_t *out_deals,
    size_t *out_count, double *out_mass)
{
    uint32_t seat_count = (uint32_t)request->live_seat_count +
                          (request->has_folded_seat ? 1u : 0u);
    uint32_t total_combos = 0u;
    uint32_t seat;
    size_t combo_count[PLO4_MAX_SEATS];
    size_t i;
    const pe_plo4_flop_call_ev_combo_t *combos[PLO4_MAX_SEATS];
    double weight[PLO4_MAX_SEATS];
    mask_t cards[PLO4_MAX_SEATS];
    size_t legal_count = 0u;
    double mass = 0.0;

    if (request->ranges == NULL)
        return PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;
    for (seat = 0u; seat < seat_count; ++seat)
    {
        const pe_plo4_flop_call_ev_range_t *range = &request->ranges[seat];
        if (range->combos == NULL || range->count == 0u ||
            range->count > PE_PLO4_FLOP_CALL_EV_MAX_RANGE_COMBOS)
            return PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;
        combo_count[seat] = range->count;
        combos[seat] = range->combos;
        total_combos += (uint32_t)range->count;
    }
    if (total_combos == 0u)
        return PE_PLO4_FLOP_CALL_EV_ERR_ZERO_MASS;
    /* Reject an oversized cartesian product before walking it. */
    {
        uint64_t product = 1u;
        for (seat = 0u; seat < seat_count; ++seat)
        {
            if (combo_count[seat] == 0u ||
                product > UINT64_C(1000000) /
                              (uint64_t)combo_count[seat])
                return PE_PLO4_FLOP_CALL_EV_ERR_BUDGET;
            product *= (uint64_t)combo_count[seat];
        }
    }

    /* Validate every combo once. */
    for (seat = 0u; seat < seat_count; ++seat)
        for (i = 0u; i < combo_count[seat]; ++i)
        {
            pe_plo4_flop_call_ev_status_t status =
                validate_weight(combos[seat][i].weight);
            if (status != PE_PLO4_FLOP_CALL_EV_OK)
                return status;
            if (!combo_cards_valid(combos[seat][i].cards))
                return PE_PLO4_FLOP_CALL_EV_ERR_RANGE_CONFLICT;
            if (mask_intersects(combos[seat][i].cards, request->board) ||
                mask_intersects(combos[seat][i].cards, request->dead))
                return PE_PLO4_FLOP_CALL_EV_ERR_RANGE_CONFLICT;
        }

    /* Recursive cartesian walk with collision rejection. */
    {
        size_t index[PLO4_MAX_SEATS];
        memset(index, 0, sizeof(index));
        for (;;)
        {
            mask_t used = MASK_EMPTY;
            double joint_weight = 1.0;
            int legal = 1;
            uint32_t live;
            size_t cursor;

            for (seat = 0u; seat < seat_count; ++seat)
            {
                const pe_plo4_flop_call_ev_combo_t *combo =
                    &combos[seat][index[seat]];
                weight[seat] = combo->weight;
                cards[seat] = combo->cards;
                if (!(weight[seat] > 0.0))
                {
                    legal = 0;
                    break;
                }
                if (mask_intersects(used, cards[seat]))
                {
                    legal = 0;
                    break;
                }
                used |= cards[seat];
                joint_weight *= weight[seat];
                if (!finite_value(joint_weight))
                    return PE_PLO4_FLOP_CALL_EV_ERR_NON_FINITE_WEIGHT;
            }
            if (legal)
            {
                if (legal_count >= PLO4_MAX_JOINT)
                    return PE_PLO4_FLOP_CALL_EV_ERR_BUDGET;
                for (live = 0u; live < request->live_seat_count; ++live)
                    out_deals[legal_count].live[live] = cards[live];
                out_deals[legal_count].folded =
                    request->has_folded_seat
                        ? cards[request->live_seat_count]
                        : MASK_EMPTY;
                out_deals[legal_count].weight = joint_weight;
                ++legal_count;
                mass += joint_weight;
            }
            /* Advance the mixed-radix counter. */
            cursor = 0u;
            while (cursor < seat_count)
            {
                ++index[cursor];
                if (index[cursor] < combo_count[cursor])
                    break;
                index[cursor] = 0u;
                ++cursor;
            }
            if (cursor == seat_count)
                break;
        }
    }
    if (legal_count == 0u || !(mass > 0.0) || !finite_value(mass))
        return PE_PLO4_FLOP_CALL_EV_ERR_ZERO_MASS;
    *out_count = legal_count;
    *out_mass = mass;
    return PE_PLO4_FLOP_CALL_EV_OK;
}

static pe_plo4_flop_call_ev_status_t collect_joint_deals(
    const pe_plo4_flop_call_ev_request_t *request, legal_deal_t *out_deals,
    size_t *out_count, double *out_mass)
{
    size_t deal;
    double mass = 0.0;

    if (request->joint_deals == NULL || request->joint_deal_count == 0u ||
        request->joint_deal_count > PLO4_MAX_JOINT)
        return PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;
    for (deal = 0u; deal < request->joint_deal_count; ++deal)
    {
        const pe_plo4_flop_call_ev_joint_deal_t *joint =
            &request->joint_deals[deal];
        mask_t used = request->board | request->dead;
        uint32_t live;
        pe_plo4_flop_call_ev_status_t status =
            validate_weight(joint->weight);

        if (status != PE_PLO4_FLOP_CALL_EV_OK)
            return status;
        for (live = 0u; live < request->live_seat_count; ++live)
        {
            if (!combo_cards_valid(joint->live_cards[live]))
                return PE_PLO4_FLOP_CALL_EV_ERR_RANGE_CONFLICT;
            if (mask_intersects(used, joint->live_cards[live]))
                return PE_PLO4_FLOP_CALL_EV_ERR_RANGE_CONFLICT;
            used |= joint->live_cards[live];
        }
        if (request->has_folded_seat)
        {
            if (!combo_cards_valid(joint->folded_cards))
                return PE_PLO4_FLOP_CALL_EV_ERR_RANGE_CONFLICT;
            if (mask_intersects(used, joint->folded_cards))
                return PE_PLO4_FLOP_CALL_EV_ERR_RANGE_CONFLICT;
        }
        if (!(joint->weight > 0.0))
            continue;
        for (live = 0u; live < request->live_seat_count; ++live)
            out_deals[*out_count].live[live] = joint->live_cards[live];
        out_deals[*out_count].folded =
            request->has_folded_seat ? joint->folded_cards : MASK_EMPTY;
        out_deals[*out_count].weight = joint->weight;
        ++(*out_count);
        mass += joint->weight;
    }
    if (*out_count == 0u || !(mass > 0.0) || !finite_value(mass))
        return PE_PLO4_FLOP_CALL_EV_ERR_ZERO_MASS;
    *out_mass = mass;
    return PE_PLO4_FLOP_CALL_EV_OK;
}

static pe_plo4_flop_call_ev_status_t evaluate_deals(
    const pe_plo4_flop_call_ev_request_t *request,
    pe_plo4_flop_call_ev_result_t *result, const legal_deal_t *deals,
    size_t deal_count, double mass, int call_index, int fold_index,
    double call_price, double gross, double rake, double net)
{
    size_t deal;
    uint64_t boards_per_deal = 0u;
    uint64_t boards_enumerated = 0u;
    uint64_t expected_boards;
    double normalized_counts[PE_PLO4_FLOP_CALL_EV_MAX_OUTCOME_MASKS];

    memset(normalized_counts, 0, sizeof(normalized_counts));
    for (deal = 0u; deal < deal_count; ++deal)
    {
        mask_t used = request->board | request->dead;
        int remaining[MODERN_DECK_SIZE];
        int remaining_count = 0;
        int card;
        size_t b1;
        size_t b2;
        uint32_t live;
        uint32_t outcome[PE_PLO4_FLOP_CALL_EV_MAX_OUTCOME_MASKS];
        double weight = deals[deal].weight / mass;
        pe_plo4_flop_call_ev_deal_result_t *deal_result =
            &result->deal_results[deal];

        memset(outcome, 0, sizeof(outcome));
        for (live = 0u; live < request->live_seat_count; ++live)
            used |= deals[deal].live[live];
        if (request->has_folded_seat)
            used |= deals[deal].folded;
        for (card = 0; card < MODERN_DECK_SIZE; ++card)
            if (!mask_is_set(used, card))
                remaining[remaining_count++] = card;
        if (remaining_count < 2)
            return PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE;
        if (boards_per_deal == 0u)
            boards_per_deal =
                (uint64_t)remaining_count * (uint64_t)(remaining_count - 1) / 2u;
        else if ((uint64_t)remaining_count * (uint64_t)(remaining_count - 1) /
                     2u !=
                 boards_per_deal)
            return PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE;

        deal_result->folded_cards = deals[deal].folded;
        deal_result->weight = deals[deal].weight;
        deal_result->boards = 0u;
        for (live = 0u; live < request->live_seat_count; ++live)
            deal_result->live_cards[live] = deals[deal].live[live];
        memset(deal_result->outcome_counts, 0,
               sizeof(deal_result->outcome_counts));

        for (b1 = 0u; b1 + 1u < (size_t)remaining_count; ++b1)
            for (b2 = b1 + 1u; b2 < (size_t)remaining_count; ++b2)
            {
                mask_t board =
                    request->board |
                    mask_set(MASK_EMPTY, remaining[b1]) |
                    mask_set(MASK_EMPTY, remaining[b2]);
                StdDeck_CardMask std_board = to_std_mask(board);
                HandVal strength[PLO4_MAX_LIVE];
                HandVal best = HandVal_NOTHING;
                uint32_t winners = 0u;
                uint32_t winners_count = 0u;

                for (live = 0u; live < request->live_seat_count; ++live)
                {
                    HandVal value = HandVal_NOTHING;
                    if (StdDeck_OmahaHi_EVAL(
                            to_std_mask(deals[deal].live[live]), std_board,
                            &value) != 0)
                        return PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE;
                    strength[live] = value;
                }
                for (live = 0u; live < request->live_seat_count; ++live)
                {
                    if (winners_count == 0u || strength[live] > best)
                    {
                        best = strength[live];
                        winners = (1u << live);
                        winners_count = 1u;
                    }
                    else if (strength[live] == best)
                    {
                        winners |= (1u << live);
                        ++winners_count;
                    }
                }
                if (winners == 0u || winners_count == 0u)
                    return PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE;
                ++outcome[winners];
                ++deal_result->boards;
                ++boards_enumerated;
            }
        if (deal_result->boards != (uint32_t)boards_per_deal)
            return PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE;
        for (live = 0u; live < PE_PLO4_FLOP_CALL_EV_MAX_OUTCOME_MASKS; ++live)
        {
            deal_result->outcome_counts[live] = outcome[live];
            normalized_counts[live] += weight * (double)outcome[live];
        }
    }

    expected_boards = (uint64_t)deal_count * boards_per_deal;
    result->legal_joint_deals = (uint64_t)deal_count;
    result->boards_per_deal = boards_per_deal;
    result->boards_enumerated = boards_enumerated;
    result->coverage_complete =
        (uint8_t)(boards_per_deal > 0u &&
                  boards_enumerated == expected_boards);
    result->deal_result_count = deal_count;
    result->compatible_mass = mass;

    for (uint32_t mask = 0u; mask < PE_PLO4_FLOP_CALL_EV_MAX_OUTCOME_MASKS;
         ++mask)
    {
        double share = boards_per_deal > 0u
                           ? normalized_counts[mask] /
                                 (double)boards_per_deal
                           : 0.0;
        result->board_share_counts[mask] = normalized_counts[mask];
        result->outcome_share[mask] = share;
    }
    memset(result->seat_equity, 0, sizeof(result->seat_equity));
    for (uint32_t mask = 1u; mask < PE_PLO4_FLOP_CALL_EV_MAX_OUTCOME_MASKS;
         ++mask)
    {
        uint32_t count = popcount_mask((mask_t)mask);
        uint32_t share;
        if (count == 0u || !(result->outcome_share[mask] > 0.0))
            continue;
        for (share = 0u; share < request->live_seat_count; ++share)
            if ((mask & (1u << share)) != 0u)
                result->seat_equity[share] +=
                    result->outcome_share[mask] / (double)count;
    }
    result->actor_equity = result->seat_equity[request->actor];
    result->call_price = call_price;
    result->gross_pot_after_call = gross;
    result->rake_applied = rake;
    result->net_pot_after_call = net;
    result->break_even_equity = call_price / net;
    result->call_ev_chips = net * result->actor_equity - call_price;
    result->call_ev_bb = result->call_ev_chips / request->big_blind;
    result->conditional_action_ev_chips[call_index] = result->call_ev_chips;
    result->conditional_action_ev_chips[fold_index] = 0.0;
    result->conditional_action_ev_bb[call_index] = result->call_ev_bb;
    result->conditional_action_ev_bb[fold_index] = 0.0;
    return PE_PLO4_FLOP_CALL_EV_OK;
}

pe_plo4_flop_call_ev_status_t pe_plo4_flop_call_ev_evaluate(
    const pe_plo4_flop_call_ev_request_t *request,
    pe_plo4_flop_call_ev_result_t *out_result)
{
    pe_strategy_action_vocabulary_t actions;
    pe_plo4_flop_call_ev_status_t status;
    legal_deal_t deals[PLO4_MAX_JOINT];
    size_t deal_count = 0u;
    double mass = 0.0;
    double call_price = 0.0;
    double gross = 0.0;
    double rake = 0.0;
    double net = 0.0;
    int call_index = -1;
    int fold_index = -1;
    uint32_t seat_count;
    uint32_t seat;

    if (out_result == NULL)
        return PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;
    memset(out_result, 0, sizeof(*out_result));
    out_result->version = PE_PLO4_FLOP_CALL_EV_VERSION_1;
    out_result->folded_seat_index = 0xFFu;
    if (request == NULL || request->version != PE_PLO4_FLOP_CALL_EV_VERSION_1)
    {
        out_result->status = PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;
        return PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;
    }
    if (request->live_seat_count < 2u ||
        request->live_seat_count > PLO4_MAX_LIVE ||
        request->actor >= request->live_seat_count ||
        (request->has_folded_seat != 0u && request->has_folded_seat != 1u))
    {
        out_result->status = PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;
        return PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;
    }
    if (request->input_mode != PE_PLO4_FLOP_CALL_EV_INPUT_FACTORISED &&
        request->input_mode != PE_PLO4_FLOP_CALL_EV_INPUT_JOINT_DEALS)
    {
        out_result->status = PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;
        return PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;
    }
    if (request->payoff != PE_PLO4_FLOP_CALL_EV_PAYOFF_HIGH_ONLY)
    {
        out_result->status = PE_PLO4_FLOP_CALL_EV_ERR_UNKNOWN_PAYOFF;
        return PE_PLO4_FLOP_CALL_EV_ERR_UNKNOWN_PAYOFF;
    }
    if (request->conditioning ==
            PE_PLO4_FLOP_CALL_EV_CONDITIONING_UNKNOWN ||
        (request->conditioning !=
             PE_PLO4_FLOP_CALL_EV_CONDITIONING_AT_NODE_POSTERIOR &&
         request->conditioning !=
             PE_PLO4_FLOP_CALL_EV_CONDITIONING_EXPLICIT_UNIFORM_CONTROL &&
         request->conditioning !=
             PE_PLO4_FLOP_CALL_EV_CONDITIONING_FIXED_KNOWN))
    {
        out_result->status = PE_PLO4_FLOP_CALL_EV_ERR_UNKNOWN_CONDITIONING;
        return PE_PLO4_FLOP_CALL_EV_ERR_UNKNOWN_CONDITIONING;
    }
    if (request->further_action != 0u)
    {
        out_result->status = PE_PLO4_FLOP_CALL_EV_ERR_FURTHER_ACTION;
        return PE_PLO4_FLOP_CALL_EV_ERR_FURTHER_ACTION;
    }

    status = validate_known_cards(request);
    if (status != PE_PLO4_FLOP_CALL_EV_OK)
        goto fail;
    status = validate_actions(request, &call_index, &fold_index);
    if (status != PE_PLO4_FLOP_CALL_EV_OK)
        goto fail;
    status = validate_state(request, &call_price, &gross, &rake, &net);
    if (status != PE_PLO4_FLOP_CALL_EV_OK)
        goto fail;

    if (request->input_mode == PE_PLO4_FLOP_CALL_EV_INPUT_FACTORISED)
        status = collect_factorised_deals(request, deals, &deal_count, &mass);
    else
        status = collect_joint_deals(request, deals, &deal_count, &mass);
    if (status != PE_PLO4_FLOP_CALL_EV_OK)
        goto fail;

    /* Record decision metadata before the enumeration. */
    out_result->status = PE_PLO4_FLOP_CALL_EV_OK;
    out_result->input_mode = request->input_mode;
    out_result->conditioning = request->conditioning;
    out_result->payoff = request->payoff;
    out_result->ev_kind = PE_STRATEGY_EV_CONDITIONAL_ACTION;
    out_result->live_seat_count = request->live_seat_count;
    out_result->actor = request->actor;
    out_result->has_folded_seat = request->has_folded_seat;
    out_result->folded_seat_index =
        request->has_folded_seat ? request->live_seat_count : 0xFFu;
    out_result->board = request->board;
    out_result->dead = request->dead;
    out_result->big_blind = request->big_blind;
    out_result->pot = request->pot;
    seat_count = (uint32_t)request->live_seat_count +
                 (request->has_folded_seat ? 1u : 0u);
    for (seat = 0u; seat < seat_count; ++seat)
        out_result->contributions[seat] = request->contributions[seat];
    if (pe_strategy_action_vocabulary_canonicalize(
            request->legal_actions, request->legal_action_count,
            &actions) != PE_STRATEGY_ACTION_OK)
    {
        out_result->status =
            PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;
        return PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;
    }
    out_result->actions = actions;
    out_result->rake_fraction = request->rake_fraction;
    out_result->rake_cap = request->rake_cap;
    if (request->context != NULL)
    {
        if (!pe_strategy_context_v1_is_complete(request->context) ||
            request->context->board_mask != request->board ||
            request->context->board_card_count != PLO4_FLOP_CARDS ||
            request->context->acting_seat != request->actor ||
            request->context->legal_action_count !=
                (uint32_t)request->legal_action_count)
        {
            status = PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT;
            goto fail;
        }
        out_result->context = *request->context;
        out_result->context_present = 1u;
    }

    status = evaluate_deals(request, out_result, deals, deal_count, mass,
                            call_index, fold_index, call_price, gross, rake,
                            net);
    if (status != PE_PLO4_FLOP_CALL_EV_OK)
        goto fail;
    out_result->status = PE_PLO4_FLOP_CALL_EV_OK;
    return PE_PLO4_FLOP_CALL_EV_OK;

fail:
    memset(out_result, 0, sizeof(*out_result));
    out_result->version = PE_PLO4_FLOP_CALL_EV_VERSION_1;
    out_result->status = (uint32_t)status;
    out_result->folded_seat_index = 0xFFu;
    return status;
}

const char *pe_plo4_flop_call_ev_status_reason(
    pe_plo4_flop_call_ev_status_t status)
{
    switch (status)
    {
    case PE_PLO4_FLOP_CALL_EV_OK:
        return "ok";
    case PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT:
        return "invalid_argument";
    case PE_PLO4_FLOP_CALL_EV_ERR_INVALID_BOARD:
        return "invalid_board";
    case PE_PLO4_FLOP_CALL_EV_ERR_KNOWN_CONFLICT:
        return "known_card_conflict";
    case PE_PLO4_FLOP_CALL_EV_ERR_RANGE_CONFLICT:
        return "range_card_conflict";
    case PE_PLO4_FLOP_CALL_EV_ERR_NON_FINITE_WEIGHT:
        return "non_finite_weight";
    case PE_PLO4_FLOP_CALL_EV_ERR_NEGATIVE_WEIGHT:
        return "negative_weight";
    case PE_PLO4_FLOP_CALL_EV_ERR_ZERO_MASS:
        return "zero_compatible_mass";
    case PE_PLO4_FLOP_CALL_EV_ERR_FURTHER_ACTION:
        return "further_action";
    case PE_PLO4_FLOP_CALL_EV_ERR_UNKNOWN_PAYOFF:
        return "unknown_payoff";
    case PE_PLO4_FLOP_CALL_EV_ERR_UNKNOWN_CONDITIONING:
        return "unknown_conditioning";
    case PE_PLO4_FLOP_CALL_EV_ERR_SIDE_POT:
        return "unsupported_side_pot";
    case PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE:
        return "inconsistent_state";
    case PE_PLO4_FLOP_CALL_EV_ERR_BUDGET:
        return "budget_exceeded";
    default:
        return "unknown";
    }
}
