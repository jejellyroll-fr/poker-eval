#include <poker_eval/solver/pe_strategy_practice.h>

#include <math.h>
#include <stdint.h>

static int practice_validate_probabilities(const double *probabilities,
                                           size_t action_count)
{
    double sum = 0.0;
    if (!probabilities || action_count == 0u ||
        action_count > PE_STRATEGY_PRACTICE_MAX_ACTIONS)
        return 0;
    for (size_t action = 0u; action < action_count; ++action)
    {
        if (!isfinite(probabilities[action]) || probabilities[action] < 0.0 ||
            probabilities[action] > 1.0)
            return 0;
        sum += probabilities[action];
    }
    return isfinite(sum) && fabs(sum - 1.0) <= 1e-8;
}

pe_strategy_practice_status_v1_t pe_strategy_frequency_fidelity_v1(
    const double *target_probabilities,
    const size_t *observed_action_counts,
    size_t action_count,
    double *out_total_variation,
    size_t *out_trials)
{
    size_t trials = 0u;
    double distance = 0.0;
    if (!out_total_variation || !out_trials || !observed_action_counts ||
        !practice_validate_probabilities(target_probabilities, action_count))
        return PE_STRATEGY_PRACTICE_ERR_INVALID_INPUT;
    for (size_t action = 0u; action < action_count; ++action)
    {
        if (observed_action_counts[action] > SIZE_MAX - trials)
            return PE_STRATEGY_PRACTICE_ERR_INVALID_INPUT;
        trials += observed_action_counts[action];
    }
    if (trials == 0u)
        return PE_STRATEGY_PRACTICE_ERR_INVALID_INPUT;
    for (size_t action = 0u; action < action_count; ++action)
    {
        double observed = (double)observed_action_counts[action] /
                          (double)trials;
        distance += fabs(observed - target_probabilities[action]);
    }
    *out_total_variation = 0.5 * distance;
    *out_trials = trials;
    return isfinite(*out_total_variation) ? PE_STRATEGY_PRACTICE_OK
                                          : PE_STRATEGY_PRACTICE_ERR_INVALID_INPUT;
}

pe_strategy_practice_status_v1_t pe_strategy_mix_sample_v1(
    const double *target_probabilities,
    size_t action_count,
    double draw,
    size_t *out_action)
{
    double cumulative = 0.0;
    if (!out_action || !isfinite(draw) || draw < 0.0 || draw >= 1.0 ||
        !practice_validate_probabilities(target_probabilities, action_count))
        return PE_STRATEGY_PRACTICE_ERR_INVALID_INPUT;
    for (size_t action = 0u; action < action_count; ++action)
    {
        cumulative += target_probabilities[action];
        if (draw < cumulative)
        {
            *out_action = action;
            return PE_STRATEGY_PRACTICE_OK;
        }
    }
    /* A normalized vector may sum to 1 within tolerance from rounding. */
    *out_action = action_count - 1u;
    return PE_STRATEGY_PRACTICE_OK;
}
