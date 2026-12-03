#include <poker_eval/solver/pe_strategy_transferability.h>

#include <math.h>
#include <string.h>

#define PE_TRANSFER_PROBABILITY_TOLERANCE 1e-8

static int valid_distribution(const double *values, size_t count)
{
    double sum = 0.0;
    if (!values || count == 0u || count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS)
        return 0;
    for (size_t i = 0u; i < count; ++i)
    {
        if (!isfinite(values[i]) || values[i] < 0.0) return 0;
        sum += values[i];
    }
    return isfinite(sum) && fabs(sum - 1.0) <= PE_TRANSFER_PROBABILITY_TOLERANCE;
}

static int valid_action_vocabulary(const char *const *descriptors, size_t count)
{
    pe_strategy_action_vocabulary_t vocabulary;
    return pe_strategy_action_vocabulary_canonicalize(
        descriptors, count, &vocabulary) == PE_STRATEGY_ACTION_OK;
}

static int is_raise(const char *descriptor)
{
    return strncmp(descriptor, "raise", 5u) == 0 ||
           strncmp(descriptor, "all_in_raise", 12u) == 0;
}

static int is_fold(const char *descriptor)
{
    return strcmp(descriptor, "fold") == 0;
}

static double raise_mass(const char *const *descriptors,
                         const double *probabilities, size_t count)
{
    double mass = 0.0;
    for (size_t i = 0u; i < count; ++i)
        if (is_raise(descriptors[i])) mass += probabilities[i];
    return mass;
}

static double continue_mass(const char *const *descriptors,
                            const double *probabilities, size_t count)
{
    double mass = 0.0;
    for (size_t i = 0u; i < count; ++i)
        if (!is_fold(descriptors[i])) mass += probabilities[i];
    return mass;
}

static double expected_value(const double *policy, const double *ev, size_t count)
{
    double value = 0.0;
    for (size_t i = 0u; i < count; ++i) value += policy[i] * ev[i];
    return value;
}

pe_strategy_transfer_status_v1_t pe_strategy_transfer_assess_v1(
    const pe_strategy_transfer_input_v1_t *input,
    pe_strategy_transfer_result_v1_t *out_result)
{
    pe_strategy_transfer_result_v1_t result;
    pe_strategy_action_vocabulary_t source_vocabulary, target_vocabulary;
    double transferred[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0.0};
    uint8_t target_used[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0u};
    pe_strategy_context_compatibility_t compatibility;

    if (!input || !out_result || input->version != PE_STRATEGY_TRANSFER_VERSION_1 ||
        input->source_limper_count != 0u || input->target_limper_count > 2u ||
        !input->source_context || !input->target_context ||
        input->source_action_count == 0u || input->target_action_count == 0u ||
        input->source_action_count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS ||
        input->target_action_count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS ||
        !input->source_to_target_action ||
        !valid_distribution(input->source_policy, input->source_action_count) ||
        !valid_distribution(input->target_native_policy, input->target_action_count) ||
        !valid_action_vocabulary(input->source_action_descriptors,
                                 input->source_action_count) ||
        !valid_action_vocabulary(input->target_action_descriptors,
                                 input->target_action_count) ||
        !isfinite(input->uncertainty_multiplier) ||
        input->uncertainty_multiplier <= 0.0)
        return PE_STRATEGY_TRANSFER_ERR_INVALID_INPUT;

    memset(&result, 0, sizeof(result));
    result.source_limper_count = input->source_limper_count;
    result.target_limper_count = input->target_limper_count;
    result.target_action_count = (uint32_t)input->target_action_count;

    if (!pe_strategy_context_v1_is_complete(input->source_context) ||
        !pe_strategy_context_v1_is_complete(input->target_context) ||
        input->source_context->legal_action_count != input->source_action_count ||
        input->target_context->legal_action_count != input->target_action_count ||
        input->source_context->street_id != 0u ||
        input->target_context->street_id != 0u ||
        input->source_context->board_card_count != 0u ||
        input->target_context->board_card_count != 0u ||
        input->source_context->game_id != input->target_context->game_id ||
        input->source_context->variant_id != input->target_context->variant_id ||
        input->source_context->acting_seat != input->target_context->acting_seat ||
        input->source_context->seat_count != input->target_context->seat_count)
        return PE_STRATEGY_TRANSFER_ERR_CONTEXT;
    compatibility = pe_strategy_context_v1_compare(
        input->source_context, input->target_context,
        input->validated_mapping_hash);
    if (compatibility == PE_STRATEGY_CONTEXT_UNKNOWN ||
        compatibility == PE_STRATEGY_CONTEXT_INCOMPATIBLE)
        return PE_STRATEGY_TRANSFER_ERR_CONTEXT;

    (void)pe_strategy_action_vocabulary_canonicalize(
        input->source_action_descriptors, input->source_action_count,
        &source_vocabulary);
    (void)pe_strategy_action_vocabulary_canonicalize(
        input->target_action_descriptors, input->target_action_count,
        &target_vocabulary);
    for (size_t source = 0u; source < input->source_action_count; ++source)
    {
        int16_t target = input->source_to_target_action[source];
        if (target < -1 || target >= (int16_t)input->target_action_count)
            return PE_STRATEGY_TRANSFER_ERR_ACTION_MAPPING;
        if (target < 0)
        {
            if (input->source_policy[source] > PE_TRANSFER_PROBABILITY_TOLERANCE)
                return PE_STRATEGY_TRANSFER_NOT_TRANSFERABLE;
            continue;
        }
        if (target_used[target])
            return PE_STRATEGY_TRANSFER_ERR_ACTION_MAPPING;
        target_used[target] = 1u;
        if (compatibility == PE_STRATEGY_CONTEXT_EXACT_MATCH &&
            strcmp(source_vocabulary.descriptors[
                       source_vocabulary.source_to_canonical[source]],
                   target_vocabulary.descriptors[
                       target_vocabulary.source_to_canonical[target]]) != 0)
            return PE_STRATEGY_TRANSFER_ERR_ACTION_MAPPING;
        transferred[target] += input->source_policy[source];
    }
    if (!valid_distribution(transferred, input->target_action_count))
        return PE_STRATEGY_TRANSFER_NOT_TRANSFERABLE;

    result.source_raise_frequency = raise_mass(
        input->source_action_descriptors, input->source_policy,
        input->source_action_count);
    result.source_continue_frequency = continue_mass(
        input->source_action_descriptors, input->source_policy,
        input->source_action_count);
    result.transferred_raise_frequency = raise_mass(
        input->target_action_descriptors, transferred,
        input->target_action_count);
    result.transferred_continue_frequency = continue_mass(
        input->target_action_descriptors, transferred,
        input->target_action_count);
    result.target_native_raise_frequency = raise_mass(
        input->target_action_descriptors, input->target_native_policy,
        input->target_action_count);
    result.target_native_continue_frequency = continue_mass(
        input->target_action_descriptors, input->target_native_policy,
        input->target_action_count);

    if (!input->target_conditional_action_ev)
    {
        *out_result = result;
        return PE_STRATEGY_TRANSFER_OK;
    }
    for (size_t action = 0u; action < input->target_action_count; ++action)
        if (!isfinite(input->target_conditional_action_ev[action]))
            return PE_STRATEGY_TRANSFER_ERR_INVALID_INPUT;
    result.ev_available = 1u;
    result.transferred_target_value = expected_value(
        transferred, input->target_conditional_action_ev,
        input->target_action_count);
    result.target_native_value = expected_value(
        input->target_native_policy, input->target_conditional_action_ev,
        input->target_action_count);
    result.target_native_minus_transferred_value =
        result.target_native_value - result.transferred_target_value;
    double best_value = input->target_conditional_action_ev[0];
    for (size_t action = 1u; action < input->target_action_count; ++action)
        if (input->target_conditional_action_ev[action] > best_value)
        {
            best_value = input->target_conditional_action_ev[action];
        }
    result.transferred_best_action_regret =
        best_value - result.transferred_target_value;

    if (input->target_action_ev_standard_error)
    {
        double transfer_error = 0.0;
        double delta_error = 0.0;
        double transfer_lower_value = 0.0;
        double best_upper_value = -INFINITY;
        for (size_t action = 0u; action < input->target_action_count; ++action)
        {
            double error = input->target_action_ev_standard_error[action];
            if (!isfinite(error) || error < 0.0)
                return PE_STRATEGY_TRANSFER_ERR_INVALID_INPUT;
            transfer_error += transferred[action] * error;
            delta_error += fabs(input->target_native_policy[action] -
                                transferred[action]) * error;
            transfer_lower_value += transferred[action] *
                (input->target_conditional_action_ev[action] -
                 input->uncertainty_multiplier * error);
            double action_upper = input->target_conditional_action_ev[action] +
                                  input->uncertainty_multiplier * error;
            if (action_upper > best_upper_value) best_upper_value = action_upper;
        }
        result.uncertainty_available = 1u;
        result.transfer_value_uncertainty =
            input->uncertainty_multiplier * transfer_error;
        result.native_minus_transferred_uncertainty =
            input->uncertainty_multiplier * delta_error;
        result.transferred_best_action_regret_upper_bound =
            best_upper_value - transfer_lower_value;
    }
    else
        result.transferred_best_action_regret_upper_bound =
            result.transferred_best_action_regret;
    *out_result = result;
    return PE_STRATEGY_TRANSFER_OK;
}
