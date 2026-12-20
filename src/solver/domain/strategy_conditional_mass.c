/* Conditional action masses and blocker ablation for a frozen river context. */

#include <poker_eval/solver/pe_strategy_conditional_mass.h>

#include <math.h>
#include <string.h>

static int valid_sha256_reference(const char *reference)
{
    size_t i;
    if (!reference || strncmp(reference, "sha256:", 7u) != 0)
        return 0;
    for (i = 7u; i < 71u; ++i)
    {
        char c = reference[i];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') ||
              (c >= 'A' && c <= 'F')))
            return 0;
    }
    return reference[71] == '\0';
}

static int copy_simple_text(char *out, size_t capacity, const char *source)
{
    size_t length;
    if (!out || !source || capacity == 0u)
        return 0;
    length = strnlen(source, capacity);
    if (length == 0u || length >= capacity)
        return 0;
    for (size_t i = 0u; i < length; ++i)
    {
        char c = source[i];
        if (c < 0x21 || c > 0x7e)
            return 0;
    }
    memcpy(out, source, length + 1u);
    return 1;
}

static int valid_deck_mask(mask_t mask)
{
    return (mask & ~((UINT64_C(1) << 52) - UINT64_C(1))) == 0u;
}

static int finite_nonnegative(double value)
{
    return isfinite(value) && value >= 0.0;
}

static pe_strategy_conditional_action_kind_t
classify_action(const char *descriptor)
{
    if (strcmp(descriptor, "fold") == 0)
        return PE_STRATEGY_CONDITIONAL_ACTION_FOLD;
    if (strcmp(descriptor, "check") == 0)
        return PE_STRATEGY_CONDITIONAL_ACTION_CHECK;
    if (strcmp(descriptor, "call") == 0 ||
        strcmp(descriptor, "all_in_call") == 0)
        return PE_STRATEGY_CONDITIONAL_ACTION_CALL;
    if (strncmp(descriptor, "bet:", 4u) == 0 ||
        strncmp(descriptor, "all_in_bet:", 11u) == 0)
        return PE_STRATEGY_CONDITIONAL_ACTION_BET;
    if (strncmp(descriptor, "raise_to:", 9u) == 0 ||
        strncmp(descriptor, "raise_by:", 9u) == 0 ||
        strncmp(descriptor, "all_in_raise_to:", 16u) == 0 ||
        strncmp(descriptor, "all_in_raise_by:", 16u) == 0)
        return PE_STRATEGY_CONDITIONAL_ACTION_RAISE;
    return PE_STRATEGY_CONDITIONAL_ACTION_OTHER;
}

static pe_strategy_conditional_mass_status_t fail_status(
    pe_strategy_conditional_mass_result_t *out,
    pe_strategy_conditional_mass_status_t status)
{
    if (out)
    {
        memset(out, 0, sizeof(*out));
        out->version = PE_STRATEGY_CONDITIONAL_MASS_VERSION_1;
        out->status = status;
    }
    return status;
}

static int policy_row_normalize(const double *values, size_t action_count,
                                double *out_normalized)
{
    double sum = 0.0;
    for (size_t action = 0u; action < action_count; ++action)
    {
        double value = values[action];
        if (!finite_nonnegative(value))
            return 0;
        sum += value;
    }
    if (!isfinite(sum) || !(sum > 0.0) || fabs(sum - 1.0) > 1e-6)
        return 0;
    for (size_t action = 0u; action < action_count; ++action)
        out_normalized[action] = values[action] / sum;
    return 1;
}

static uint32_t popcount_mask(mask_t mask)
{
    uint32_t count = 0u;
    while (mask != 0u)
    {
        count += (uint32_t)(mask & UINT64_C(1));
        mask >>= 1u;
    }
    return count;
}

static int mask_has_card(mask_t mask, uint32_t card)
{
    return ((mask >> card) & UINT64_C(1)) != 0u;
}

pe_strategy_conditional_mass_status_t pe_strategy_conditional_mass_evaluate_v1(
    const pe_strategy_conditional_mass_request_t *request,
    pe_strategy_conditional_mass_result_t *out_result)
{
    pe_strategy_conditional_mass_result_t *result = out_result;
    pe_strategy_action_vocabulary_t response_vocab;
    pe_strategy_action_vocabulary_t continuation_vocab;
    const size_t response_count =
        request ? request->response_action_count : 0u;
    const size_t continuation_count =
        request ? request->continuation_action_count : 0u;
    const size_t combo_count = request ? request->opponent_combo_count : 0u;
    size_t positive_reference_count = 0u;
    int policy_missing = 0;
    double policy_normalized[PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    double hero_policy_normalized[PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];

    if (!request || !out_result)
        return fail_status(out_result,
                           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ARGUMENT);
    memset(out_result, 0, sizeof(*out_result));
    result->version = PE_STRATEGY_CONDITIONAL_MASS_VERSION_1;
    result->ev_kind = PE_STRATEGY_EV_CONDITIONAL_ACTION;

    if (request->version != PE_STRATEGY_CONDITIONAL_MASS_VERSION_1)
        return fail_status(out_result,
                           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ARGUMENT);
    if (!request->context ||
        !pe_strategy_context_v1_is_complete(request->context))
        return fail_status(out_result,
                           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_CONTEXT);
    if (!copy_simple_text(result->ev_units, sizeof(result->ev_units),
                          request->ev_units) ||
        !copy_simple_text(result->weight_measure,
                          sizeof(result->weight_measure),
                          request->weight_measure) ||
        !valid_sha256_reference(request->payoff_provenance_hash))
        return fail_status(out_result,
                           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ARGUMENT);
    strcpy(result->payoff_provenance_hash,
           request->payoff_provenance_hash);

    if (request->hand_card_count <
            PE_STRATEGY_CONDITIONAL_MASS_MIN_HAND_CARDS ||
        request->hand_card_count >
            PE_STRATEGY_CONDITIONAL_MASS_MAX_HAND_CARDS ||
        request->context->street_id !=
            PE_STRATEGY_CONDITIONAL_MASS_RIVER_STREET_ID ||
        request->context->seat_count != 2u ||
        request->context->board_card_count !=
            PE_STRATEGY_CONDITIONAL_MASS_BOARD_CARDS)
        return fail_status(out_result,
                           PE_STRATEGY_CONDITIONAL_MASS_ERR_UNSUPPORTED);

    if (!valid_deck_mask(request->board) || !valid_deck_mask(request->dead) ||
        mask_intersects(request->board, request->dead) ||
        !valid_deck_mask(request->hero_mask))
        return fail_status(out_result,
                           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_CARDS);
    if (popcount_mask(request->board) !=
        PE_STRATEGY_CONDITIONAL_MASS_BOARD_CARDS)
        return fail_status(out_result,
                           PE_STRATEGY_CONDITIONAL_MASS_ERR_UNSUPPORTED);
    if (popcount_mask(request->hero_mask) != request->hand_card_count ||
        mask_intersects(request->hero_mask, request->board) ||
        mask_intersects(request->hero_mask, request->dead))
        return fail_status(out_result,
                           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_CARDS);
    if (request->context->board_mask != request->board)
        return fail_status(out_result,
                           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_CONTEXT);

    if (!request->response_action_descriptors ||
        response_count == 0u ||
        response_count > PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS ||
        !request->continuation_action_descriptors ||
        continuation_count == 0u ||
        continuation_count > PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS)
        return fail_status(out_result,
                           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ACTIONS);
    if (pe_strategy_action_vocabulary_canonicalize(
            request->response_action_descriptors, response_count,
            &response_vocab) != PE_STRATEGY_ACTION_OK ||
        pe_strategy_action_vocabulary_canonicalize(
            request->continuation_action_descriptors, continuation_count,
            &continuation_vocab) != PE_STRATEGY_ACTION_OK)
        return fail_status(out_result,
                           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ACTIONS);

    if (!request->opponent_masks || !request->opponent_reach_weights ||
        !request->opponent_policy_probabilities ||
        !request->continuation_action_ev || combo_count == 0u)
        return fail_status(out_result,
                           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ARGUMENT);
    if (combo_count > PE_STRATEGY_CONDITIONAL_MASS_MAX_COMBOS ||
        response_count > SIZE_MAX / combo_count ||
        continuation_count > SIZE_MAX / combo_count)
        return fail_status(out_result,
                           PE_STRATEGY_CONDITIONAL_MASS_ERR_BUDGET);

    result->board = request->board;
    result->dead = request->dead;
    result->hero_mask = request->hero_mask;
    result->hero_combo_id = (uint64_t)request->hero_mask;
    result->context = *request->context;
    result->response_actions = response_vocab;
    result->continuation_actions = continuation_vocab;
    result->continuation_ev_estimated =
        request->continuation_ev_estimated ? 1u : 0u;
    result->opponent_combo_count = (uint32_t)combo_count;
    {
        uint32_t hero_card_index = 0u;
        for (uint32_t card = 0u; card < 52u; ++card)
            if (mask_has_card(request->hero_mask, card))
                result->hero_cards[hero_card_index++] = (uint8_t)card;
        result->hero_card_count = (uint8_t)hero_card_index;
    }
    for (size_t action = 0u; action < response_count; ++action)
        result->response_action_kinds[action] = classify_action(
            response_vocab.descriptors[action]);
    for (size_t action = 0u; action < continuation_count; ++action)
        result->continuation_action_kinds[action] = classify_action(
            continuation_vocab.descriptors[action]);

    /* Validate opponent combos, uniqueness and weights. */
    for (size_t i = 0u; i < combo_count; ++i)
    {
        mask_t combo = request->opponent_masks[i];
        double weight = request->opponent_reach_weights[i];
        if (!valid_deck_mask(combo) ||
            popcount_mask(combo) != request->hand_card_count ||
            mask_intersects(combo, request->board) ||
            mask_intersects(combo, request->dead))
            return fail_status(out_result,
                               PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_CARDS);
        if (!isfinite(weight) || weight < 0.0)
            return fail_status(out_result,
                               PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_WEIGHT);
        for (size_t j = 0u; j < i; ++j)
            if (request->opponent_masks[j] == combo)
                return fail_status(
                    out_result,
                    PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_CARDS);
        if (!(weight > 0.0))
            continue;
        result->preconditioning_mass += weight;
        result->reference_mass += weight;
        ++result->reference_combo_count;
        if (mask_intersects(combo, request->hero_mask))
        {
            ++result->blocked_reference_combo_count;
            result->structural_blocker_flags |=
                PE_STRATEGY_CONDITIONAL_MASS_STRUCTURAL_INTERSECTS_RANGE;
            for (uint32_t slot = 0u; slot < result->hero_card_count; ++slot)
                if (mask_has_card(combo, result->hero_cards[slot]))
                    ++result->hero_card_blocked_combos[slot];
        }
        else
        {
            ++result->compatible_combo_count;
            result->compatible_mass += weight;
        }
        ++positive_reference_count;
    }
    if (positive_reference_count == 0u ||
        !isfinite(result->preconditioning_mass) ||
        !isfinite(result->reference_mass))
        return fail_status(out_result,
                           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_WEIGHT);
    if (result->compatible_combo_count == 0u)
        result->structural_blocker_flags |=
            PE_STRATEGY_CONDITIONAL_MASS_STRUCTURAL_REMOVES_ALL_POSITIVE_REACH;

    /* Validate every present policy row, including zero-weight combos. */
    for (size_t combo = 0u; combo < combo_count; ++combo)
    {
        if (request->policy_present && !request->policy_present[combo])
        {
            if (request->opponent_reach_weights[combo] > 0.0)
                policy_missing = 1;
            continue;
        }
        for (size_t action = 0u; action < response_count; ++action)
            policy_normalized[action] =
                request->opponent_policy_probabilities[
                    action * combo_count + combo];
        if (!policy_row_normalize(policy_normalized, response_count,
                                  policy_normalized))
            return fail_status(out_result,
                               PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_POLICY);
    }
    if (policy_missing)
    {
        result->unknown_reasons |=
            PE_STRATEGY_CONDITIONAL_MASS_UNKNOWN_POLICY_ROW;
        result->response_data_available = 0u;
    }
    else
    {
        result->response_data_available = 1u;
        for (size_t combo = 0u; combo < combo_count; ++combo)
        {
            double weight = request->opponent_reach_weights[combo];
            int compatible;
            if (!(weight > 0.0))
                continue;
            compatible = !mask_intersects(request->opponent_masks[combo],
                                          request->hero_mask);
            for (size_t action = 0u; action < response_count; ++action)
                policy_normalized[action] =
                    request->opponent_policy_probabilities[
                        action * combo_count + combo];
            (void)policy_row_normalize(policy_normalized, response_count,
                                       policy_normalized);
            for (size_t source = 0u; source < response_count; ++source)
            {
                size_t canonical =
                    response_vocab.source_to_canonical[source];
                double mass = weight * policy_normalized[source];
                result->reference_response_mass[canonical] += mass;
                if (compatible)
                    result->response_mass[canonical] += mass;
            }
        }
        if (result->reference_mass > 0.0)
            for (size_t action = 0u; action < response_count; ++action)
                result->reference_response_probability[action] =
                    result->reference_response_mass[action] /
                    result->reference_mass;
        if (result->compatible_mass > 0.0)
        {
            for (size_t action = 0u; action < response_count; ++action)
            {
                result->response_probability[action] =
                    result->response_mass[action] / result->compatible_mass;
                result->blocker_removed_response_mass[action] =
                    result->reference_response_mass[action] -
                    result->response_mass[action];
                result->blocker_removed_response_probability[action] =
                    result->reference_response_probability[action] -
                    result->response_probability[action];
            }
        }
        for (size_t action = 0u; action < response_count; ++action)
        {
            double mass = result->response_mass[action];
            double ref_mass = result->reference_response_mass[action];
            double removed = result->blocker_removed_response_mass[action];
            switch (result->response_action_kinds[action])
            {
            case PE_STRATEGY_CONDITIONAL_ACTION_FOLD:
                result->fold_mass += mass;
                result->reference_fold_mass += ref_mass;
                result->blocker_removed_fold_mass += removed;
                break;
            case PE_STRATEGY_CONDITIONAL_ACTION_CHECK:
                result->check_mass += mass;
                result->reference_check_mass += ref_mass;
                result->blocker_removed_check_mass += removed;
                break;
            case PE_STRATEGY_CONDITIONAL_ACTION_CALL:
                result->call_mass += mass;
                result->reference_call_mass += ref_mass;
                result->blocker_removed_call_mass += removed;
                break;
            case PE_STRATEGY_CONDITIONAL_ACTION_BET:
            case PE_STRATEGY_CONDITIONAL_ACTION_RAISE:
                result->raise_mass += mass;
                result->reference_raise_mass += ref_mass;
                result->blocker_removed_raise_mass += removed;
                break;
            case PE_STRATEGY_CONDITIONAL_ACTION_OTHER:
            default:
                break;
            }
        }
    }

    /* Validate all present continuation EV and uncertainty rows. */
    for (size_t source = 0u; source < continuation_count; ++source)
    {
        for (size_t combo = 0u; combo < combo_count; ++combo)
        {
            size_t index = source * combo_count + combo;
            int ev_present =
                !request->continuation_ev_present ||
                request->continuation_ev_present[index];
            int se_present =
                request->continuation_action_se &&
                (!request->continuation_se_present ||
                 request->continuation_se_present[index]);
            if (ev_present &&
                !isfinite(request->continuation_action_ev[index]))
                return fail_status(
                    out_result,
                    PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_EV);
            if (request->continuation_ev_estimated && se_present &&
                !finite_nonnegative(request->continuation_action_se[index]))
                return fail_status(
                    out_result,
                    PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_EV);
        }
    }

    for (size_t source = 0u; source < continuation_count; ++source)
    {
        size_t canonical =
            continuation_vocab.source_to_canonical[source];
        int compatible_ev_complete = 1;
        int reference_ev_complete = 1;
        int compatible_se_complete = 1;
        int reference_se_complete = 1;
        double ev_sum = 0.0;
        double reference_ev_sum = 0.0;
        double se_square_sum = 0.0;
        double reference_se_square_sum = 0.0;
        for (size_t combo = 0u; combo < combo_count; ++combo)
        {
            double weight = request->opponent_reach_weights[combo];
            size_t index = source * combo_count + combo;
            int ev_present =
                !request->continuation_ev_present ||
                request->continuation_ev_present[index];
            int se_present =
                request->continuation_action_se &&
                (!request->continuation_se_present ||
                 request->continuation_se_present[index]);
            int compatible;
            if (!(weight > 0.0))
                continue;
            compatible = !mask_intersects(request->opponent_masks[combo],
                                          request->hero_mask);
            if (!ev_present)
            {
                reference_ev_complete = 0;
                if (compatible)
                    compatible_ev_complete = 0;
                continue;
            }
            {
                double value = request->continuation_action_ev[index];
                reference_ev_sum += weight * value;
                if (compatible)
                    ev_sum += weight * value;
            }
            if (request->continuation_ev_estimated)
            {
                if (!se_present)
                {
                    reference_se_complete = 0;
                    if (compatible)
                        compatible_se_complete = 0;
                    continue;
                }
                {
                    double error =
                        weight * request->continuation_action_se[index];
                    reference_se_square_sum += error * error;
                    if (compatible)
                        se_square_sum += error * error;
                }
            }
        }
        if (result->compatible_mass > 0.0 && compatible_ev_complete)
        {
            result->conditional_action_ev[canonical] =
                ev_sum / result->compatible_mass;
            result->unnormalized_counterfactual_value[canonical] = ev_sum;
            result->conditional_action_ev_available[canonical] = 1u;
            if (!request->continuation_ev_estimated)
            {
                result->conditional_action_se_available[canonical] = 1u;
            }
            else if (compatible_se_complete)
            {
                result->conditional_action_se[canonical] =
                    sqrt(se_square_sum) / result->compatible_mass;
                result->conditional_action_se_available[canonical] = 1u;
            }
            else
            {
                result->unknown_reasons |=
                    PE_STRATEGY_CONDITIONAL_MASS_UNKNOWN_UNCERTAINTY_ROW;
            }
        }
        if (result->reference_mass > 0.0 && reference_ev_complete)
        {
            result->reference_conditional_action_ev[canonical] =
                reference_ev_sum / result->reference_mass;
            result->reference_action_ev_available[canonical] = 1u;
            if (request->continuation_ev_estimated)
            {
                if (reference_se_complete)
                    result->reference_action_se[canonical] =
                        sqrt(reference_se_square_sum) / result->reference_mass;
                else
                    result->unknown_reasons |=
                        PE_STRATEGY_CONDITIONAL_MASS_UNKNOWN_UNCERTAINTY_ROW;
            }
        }
        if (result->conditional_action_ev_available[canonical] &&
            result->reference_action_ev_available[canonical])
        {
            result->blocker_removed_action_ev[canonical] =
                result->reference_conditional_action_ev[canonical] -
                result->conditional_action_ev[canonical];
            result->blocker_removed_action_ev_available[canonical] = 1u;
        }
        if (!compatible_ev_complete || !reference_ev_complete)
            result->unknown_reasons |=
                PE_STRATEGY_CONDITIONAL_MASS_UNKNOWN_CONTINUATION_EV_ROW;
    }

    if (request->hero_policy_probabilities)
    {
        double sum = 0.0;
        int evs_complete = 1;
        for (size_t source = 0u; source < continuation_count; ++source)
        {
            double probability = request->hero_policy_probabilities[source];
            if (!finite_nonnegative(probability))
                return fail_status(
                    out_result,
                    PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_EV);
            sum += probability;
            hero_policy_normalized[source] = probability;
        }
        if (!isfinite(sum) || !(sum > 0.0) || fabs(sum - 1.0) > 1e-6)
            return fail_status(out_result,
                               PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_EV);
        for (size_t source = 0u; source < continuation_count; ++source)
        {
            size_t canonical =
                continuation_vocab.source_to_canonical[source];
            result->hero_policy_probability[canonical] =
                hero_policy_normalized[source] / sum;
        }
        for (size_t action = 0u; action < continuation_count; ++action)
            if (!result->conditional_action_ev_available[action])
                evs_complete = 0;
        if (evs_complete)
        {
            double policy_ev = 0.0;
            double best_ev = result->conditional_action_ev[0];
            uint32_t best_action = 0u;
            for (size_t action = 0u; action < continuation_count; ++action)
            {
                double ev = result->conditional_action_ev[action];
                policy_ev += result->hero_policy_probability[action] * ev;
                if (action == 0u || ev > best_ev)
                {
                    best_ev = ev;
                    best_action = (uint32_t)action;
                }
            }
            if (!isfinite(policy_ev) || !isfinite(best_ev))
                return fail_status(
                    out_result,
                    PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_EV);
            result->policy_ev = policy_ev;
            result->best_action_ev = best_ev;
            result->best_continuation_action = best_action;
            result->local_regret = best_ev - policy_ev;
            if (result->local_regret < 0.0)
                result->local_regret = 0.0;
            result->local_regret_available = 1u;
        }
    }

    if (!(result->compatible_mass > 0.0))
        result->classification =
            PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_ZERO_COMPATIBLE_MASS;
    else if (result->unknown_reasons != 0u)
        result->classification =
            PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_UNKNOWN;
    else
        result->classification =
            PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_OK;
    result->status = PE_STRATEGY_CONDITIONAL_MASS_OK;
    return PE_STRATEGY_CONDITIONAL_MASS_OK;
}

const char *pe_strategy_conditional_mass_status_reason(
    pe_strategy_conditional_mass_status_t status)
{
    switch (status)
    {
    case PE_STRATEGY_CONDITIONAL_MASS_OK: return "ok";
    case PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ARGUMENT:
        return "invalid_argument";
    case PE_STRATEGY_CONDITIONAL_MASS_ERR_UNSUPPORTED:
        return "unsupported_context";
    case PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_CONTEXT:
        return "invalid_context";
    case PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_CARDS:
        return "invalid_cards";
    case PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_WEIGHT:
        return "invalid_weight";
    case PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ACTIONS:
        return "invalid_actions";
    case PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_POLICY:
        return "invalid_policy";
    case PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_EV:
        return "invalid_ev";
    case PE_STRATEGY_CONDITIONAL_MASS_ERR_BUDGET: return "budget";
    default: return "unknown_status";
    }
}

const char *pe_strategy_conditional_mass_classification_name(
    pe_strategy_conditional_mass_classification_t classification)
{
    switch (classification)
    {
    case PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_OK: return "ok";
    case PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_ZERO_COMPATIBLE_MASS:
        return "zero_compatible_mass";
    case PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_UNKNOWN:
        return "unknown";
    default: return "unknown_classification";
    }
}

const char *pe_strategy_conditional_action_kind_name(
    pe_strategy_conditional_action_kind_t kind)
{
    switch (kind)
    {
    case PE_STRATEGY_CONDITIONAL_ACTION_OTHER: return "other";
    case PE_STRATEGY_CONDITIONAL_ACTION_FOLD: return "fold";
    case PE_STRATEGY_CONDITIONAL_ACTION_CHECK: return "check";
    case PE_STRATEGY_CONDITIONAL_ACTION_CALL: return "call";
    case PE_STRATEGY_CONDITIONAL_ACTION_BET: return "bet";
    case PE_STRATEGY_CONDITIONAL_ACTION_RAISE: return "raise";
    default: return "unknown_kind";
    }
}

const char *pe_strategy_conditional_mass_unknown_reason_name(uint32_t reason)
{
    switch (reason)
    {
    case PE_STRATEGY_CONDITIONAL_MASS_UNKNOWN_POLICY_ROW:
        return "policy_row_missing";
    case PE_STRATEGY_CONDITIONAL_MASS_UNKNOWN_CONTINUATION_EV_ROW:
        return "continuation_ev_row_missing";
    case PE_STRATEGY_CONDITIONAL_MASS_UNKNOWN_UNCERTAINTY_ROW:
        return "uncertainty_row_missing";
    default: return NULL;
    }
}
