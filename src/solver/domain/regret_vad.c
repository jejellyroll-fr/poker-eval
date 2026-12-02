/* VAD-CFR rules reproduced from arXiv:2602.16928v3, Appendix 7.2.1. */
#include <poker_eval/solver/pe_regret_vad.h>

#include "finite_double.h"

#include <math.h>

int pe_vad_adaptive_params(size_t iteration_index, double magnitude,
                           double ewma_magnitude, pe_vad_params_t *out)
{
    const double t = (double)iteration_index + 1.0;
    double projected;
    double volatility;
    double alpha;
    double beta;
    double positive_power;
    double negative_power;

    if (!out || !pe_finite_double(magnitude) || magnitude < 0.0 ||
        !pe_finite_double(ewma_magnitude) || ewma_magnitude < 0.0)
        return -1;
    projected = iteration_index == 0u
        ? magnitude : 0.1 * magnitude + 0.9 * ewma_magnitude;
    if (!pe_finite_double(projected))
        return -1;
    volatility = fmin(1.0, projected / 2.0);
    alpha = fmax(0.1, 1.5 - 0.5 * volatility);
    beta = fmin(alpha, -0.1 - 0.5 * volatility);
    positive_power = pow(t, alpha);
    negative_power = pow(t, beta);
    if (!pe_finite_double(positive_power) ||
        !pe_finite_double(negative_power))
        return -1;
    out->ewma_magnitude = projected;
    out->normalized_volatility = volatility;
    out->discount_positive = positive_power / (positive_power + 1.0);
    out->discount_negative = negative_power / (negative_power + 1.0);
    return pe_finite_double(out->discount_positive) &&
           pe_finite_double(out->discount_negative) ? 0 : -1;
}

int pe_vad_regret_update(double old_regret, double instantaneous_regret,
                         const pe_vad_params_t *params, double *out)
{
    return pe_vad_regret_update_ablation(
        old_regret, instantaneous_regret, params,
        PE_EXPERIMENTAL_ABLATION_NONE, out);
}

int pe_vad_regret_update_ablation(
    double old_regret, double instantaneous_regret,
    const pe_vad_params_t *params, pe_experimental_ablation_t ablation,
    double *out)
{
    double instantaneous;
    double positive_discount;
    double negative_discount;
    double value;
    if (!params || !out || !pe_finite_double(old_regret) ||
        ablation < PE_EXPERIMENTAL_ABLATION_NONE ||
        ablation >= PE_EXPERIMENTAL_ABLATION_COUNT ||
        !pe_finite_double(instantaneous_regret) ||
        !pe_finite_double(params->discount_positive) ||
        !pe_finite_double(params->discount_negative) ||
        params->discount_positive < 0.0 || params->discount_positive > 1.0 ||
        params->discount_negative < 0.0 || params->discount_negative > 1.0)
        return -1;
    instantaneous = instantaneous_regret > 0.0
        ? instantaneous_regret * 1.1 : instantaneous_regret;
    positive_discount = ablation == PE_EXPERIMENTAL_ABLATION_NO_DISCOUNT
        ? 1.0 : params->discount_positive;
    negative_discount = ablation == PE_EXPERIMENTAL_ABLATION_NO_DISCOUNT
        ? 1.0 : params->discount_negative;
    value = (old_regret >= 0.0 ? positive_discount
                                : negative_discount) * old_regret +
            instantaneous;
    if (value < -20.0)
        value = -20.0;
    if (!pe_finite_double(value))
        return -1;
    *out = value;
    return 0;
}

int pe_vad_policy_vector(const double *old_regrets, const double *deltas,
                         size_t action_count, size_t iteration_index,
                         const pe_vad_params_t *params, double *out_policy)
{
    return pe_vad_policy_vector_combo(old_regrets, deltas, action_count, 1u,
                                      0u, iteration_index, params, out_policy);
}

int pe_vad_policy_vector_combo(const double *old_regrets, const double *deltas,
                               size_t action_count, size_t combo_count,
                               size_t combo, size_t iteration_index,
                               const pe_vad_params_t *params,
                               double *out_policy)
{
    return pe_vad_policy_vector_combo_ablation(
        old_regrets, deltas, action_count, combo_count, combo,
        iteration_index, params, PE_EXPERIMENTAL_ABLATION_NONE, out_policy);
}

int pe_vad_policy_vector_combo_ablation(
    const double *old_regrets, const double *deltas, size_t action_count,
    size_t combo_count, size_t combo, size_t iteration_index,
    const pe_vad_params_t *params, pe_experimental_ablation_t ablation,
    double *out_policy)
{
    double total = 0.0;
    double optimism;
    double positive_discount;
    double negative_discount;
    size_t action;

    if (!old_regrets || !deltas || !params || !out_policy ||
        action_count == 0u || combo_count == 0u || combo >= combo_count ||
        ablation < PE_EXPERIMENTAL_ABLATION_NONE ||
        ablation >= PE_EXPERIMENTAL_ABLATION_COUNT ||
        !pe_finite_double(params->discount_positive) ||
        !pe_finite_double(params->discount_negative) ||
        !pe_finite_double(params->normalized_volatility) ||
        params->discount_positive < 0.0 || params->discount_positive > 1.0 ||
        params->discount_negative < 0.0 || params->discount_negative > 1.0 ||
        params->normalized_volatility < 0.0 ||
        params->normalized_volatility > 1.0)
        return -1;

    optimism = ablation == PE_EXPERIMENTAL_ABLATION_NO_PREDICTION
        ? 0.0
        : (1.0 / (1.0 + (double)iteration_index / 100.0)) *
            fmax(0.0, 1.0 - 0.5 * params->normalized_volatility);
    positive_discount = ablation == PE_EXPERIMENTAL_ABLATION_NO_DISCOUNT
        ? 1.0 : params->discount_positive;
    negative_discount = ablation == PE_EXPERIMENTAL_ABLATION_NO_DISCOUNT
        ? 1.0 : params->discount_negative;
    for (action = 0u; action < action_count; ++action)
    {
        size_t slot = action * combo_count + combo;
        double instant;
        if (!pe_finite_double(old_regrets[slot]) ||
            !pe_finite_double(deltas[slot]))
            return -1;
        instant = deltas[slot] > 0.0 ? deltas[slot] * 1.1 : deltas[slot];
        out_policy[slot] = pow(fmax(0.0,
            (old_regrets[slot] >= 0.0 ? positive_discount
                                      : negative_discount) *
                old_regrets[slot] + optimism * instant), 1.5);
        if (!pe_finite_double(out_policy[slot]))
            return -1;
        total += out_policy[slot];
    }
    if (!pe_finite_double(total))
        return -1;
    for (action = 0u; action < action_count; ++action)
    {
        size_t slot = action * combo_count + combo;
        out_policy[slot] = total > 0.0
            ? out_policy[slot] / total : 1.0 / (double)action_count;
    }
    return 0;
}

int pe_vad_average_weight(size_t iteration_index, double magnitude,
                          double *out_weight)
{
    double volatility;
    double gamma;
    double temporal;
    double stability;
    double magnitude_factor;
    if (!out_weight || !pe_finite_double(magnitude) || magnitude < 0.0)
        return -1;
    volatility = fmin(1.0, magnitude / 2.0);
    gamma = fmin(4.0, 2.0 + 1.5 * volatility);
    temporal = pow((double)iteration_index + 1.0, gamma);
    stability = 1.0 / (1.0 + pow(magnitude, 1.5));
    magnitude_factor = pow(1.0 + magnitude / 2.0, 0.5);
    *out_weight = temporal * stability * fmax(0.1, magnitude_factor);
    return pe_finite_double(*out_weight) ? 0 : -1;
}
