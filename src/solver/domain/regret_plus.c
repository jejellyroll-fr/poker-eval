/*
 * regret_plus.c - CFR+ regret accumulation and matching (ALG-01)
 */

#include <poker_eval/solver/pe_regret.h>

#include "finite_double.h"

#include <math.h>

int pe_regret_plus_apply_delta(double *regrets, const double *delta,
                               size_t count)
{
    size_t i;

    if (!regrets || !delta || count == 0u)
        return -1;

    /* Validate before mutating so a bad batch cannot leave a partially
       updated regret span. */
    for (i = 0; i < count; ++i)
        if (!pe_finite_double(regrets[i]) || !pe_finite_double(delta[i]))
            return -1;

    for (i = 0; i < count; ++i)
    {
        double updated = regrets[i] + delta[i];
        if (!pe_finite_double(updated))
            return -1;
        regrets[i] = updated > 0.0 ? updated : 0.0;
    }
    return 0;
}

int pe_regret_match_plus_vector(const double *regrets, double *strategy,
                               uint16_t action_count, pe_combo_count_t combo_count)
{
    return pe_regret_match_vector(regrets, strategy,
                                  action_count, combo_count);
}

int pe_regret_predictive_plus_vector(const double *regrets,
                                     const double *prediction,
                                     const double *previous_strategy,
                                     double *strategy,
                                     uint16_t action_count,
                                     pe_combo_count_t combo_count)
{
    uint16_t action;
    pe_combo_id_t combo;

    if (!regrets || !prediction || !previous_strategy || !strategy ||
        action_count == 0u || combo_count == 0u)
        return -1;

    for (combo = 0u; combo < combo_count; ++combo)
    {
        double inner_product = 0.0;
        double positive_sum = 0.0;
        for (action = 0u; action < action_count; ++action)
        {
            size_t slot = (size_t)action * combo_count + combo;
            double z = regrets[slot];
            double m = prediction[slot];
            double x = previous_strategy[slot];
            if (!pe_finite_double(z) || !pe_finite_double(m) ||
                !pe_finite_double(x) || x < 0.0)
                return -1;
            inner_product += m * x;
        }
        if (!pe_finite_double(inner_product))
            return -1;
        for (action = 0u; action < action_count; ++action)
        {
            size_t slot = (size_t)action * combo_count + combo;
            double theta = regrets[slot] + inner_product - prediction[slot];
            if (!pe_finite_double(theta))
                return -1;
            strategy[slot] = theta > 0.0 ? theta : 0.0;
            positive_sum += strategy[slot];
        }
        if (!pe_finite_double(positive_sum))
            return -1;
        if (positive_sum > 0.0)
            for (action = 0u; action < action_count; ++action)
                strategy[(size_t)action * combo_count + combo] /= positive_sum;
        else
            for (action = 0u; action < action_count; ++action)
                strategy[(size_t)action * combo_count + combo] =
                    1.0 / (double)action_count;
    }
    return 0;
}

int pe_pdcfr_discount_factor(double alpha, uint64_t iteration,
                             double *out_factor)
{
    double powered;
    if (!out_factor || !pe_finite_double(alpha) || alpha < 0.0)
        return -1;
    if (iteration == 0u)
    {
        *out_factor = 0.0;
        return 0;
    }
    powered = pow((double)iteration, alpha);
    if (!pe_finite_double(powered))
    {
        /* The limiting discount is one; avoid inf/inf for large t or alpha. */
        *out_factor = 1.0;
        return 0;
    }
    *out_factor = powered / (powered + 1.0);
    return pe_finite_double(*out_factor) ? 0 : -1;
}

int pe_regret_predictive_discounted_plus_vector(
    const double *regrets, const double *prediction,
    const double *previous_strategy, double alpha, uint64_t iteration,
    double *strategy, uint16_t action_count, pe_combo_count_t combo_count)
{
    uint16_t action;
    pe_combo_id_t combo;
    double discount;

    if (!regrets || !prediction || !previous_strategy || !strategy ||
        action_count == 0u || combo_count == 0u ||
        pe_pdcfr_discount_factor(alpha, iteration, &discount) != 0)
        return -1;
    for (combo = 0u; combo < combo_count; ++combo)
    {
        double inner_product = 0.0;
        double positive_sum = 0.0;
        for (action = 0u; action < action_count; ++action)
        {
            size_t slot = (size_t)action * combo_count + combo;
            double m = prediction[slot];
            double x = previous_strategy[slot];
            if (!pe_finite_double(regrets[slot]) || !pe_finite_double(m) ||
                !pe_finite_double(x) || x < 0.0)
                return -1;
            inner_product += m * x;
        }
        if (!pe_finite_double(inner_product))
            return -1;
        for (action = 0u; action < action_count; ++action)
        {
            size_t slot = (size_t)action * combo_count + combo;
            double theta = discount * regrets[slot] + inner_product -
                           prediction[slot];
            if (!pe_finite_double(theta))
                return -1;
            strategy[slot] = theta > 0.0 ? theta : 0.0;
            positive_sum += strategy[slot];
        }
        if (!pe_finite_double(positive_sum))
            return -1;
        if (positive_sum > 0.0)
            for (action = 0u; action < action_count; ++action)
                strategy[(size_t)action * combo_count + combo] /= positive_sum;
        else
            for (action = 0u; action < action_count; ++action)
                strategy[(size_t)action * combo_count + combo] =
                    1.0 / (double)action_count;
    }
    return 0;
}

static double pe_wop_discount(double iteration, double exponent)
{
    double powered = pow(iteration, exponent);
    return powered / (powered + 1.0);
}

int pe_wop_regret_update(double old_regret, double instantaneous_regret,
                         uint64_t iteration, double *out_regret)
{
    return pe_wop_regret_update_ablation(
        old_regret, instantaneous_regret, iteration,
        PE_EXPERIMENTAL_ABLATION_NONE, out_regret);
}

int pe_wop_regret_update_ablation(
    double old_regret, double instantaneous_regret, uint64_t iteration,
    pe_experimental_ablation_t ablation, double *out_regret)
{
    double t;
    double factor;
    double updated;
    if (!out_regret || iteration == 0u ||
        ablation < PE_EXPERIMENTAL_ABLATION_NONE ||
        ablation >= PE_EXPERIMENTAL_ABLATION_COUNT ||
        !pe_finite_double(old_regret) ||
        !pe_finite_double(instantaneous_regret))
        return -1;
    t = (double)iteration;
    factor = ablation == PE_EXPERIMENTAL_ABLATION_NO_DISCOUNT
        ? 1.0
        : pe_wop_discount(t, old_regret >= 0.0 ? 1.5 : -0.1);
    updated = factor * old_regret + instantaneous_regret;
    if (!pe_finite_double(factor) || !pe_finite_double(updated))
        return -1;
    *out_regret = updated;
    return 0;
}

int pe_wop_policy_vector(const double *regrets, const double *instantaneous,
                         uint64_t iteration, double *strategy,
                         uint16_t action_count, pe_combo_count_t combo_count)
{
    return pe_wop_policy_vector_ablation(
        regrets, instantaneous, iteration, strategy, action_count,
        combo_count, PE_EXPERIMENTAL_ABLATION_NONE);
}

int pe_wop_policy_vector_ablation(
    const double *regrets, const double *instantaneous, uint64_t iteration,
    double *strategy, uint16_t action_count, pe_combo_count_t combo_count,
    pe_experimental_ablation_t ablation)
{
    uint16_t action;
    pe_combo_id_t combo;
    double t;
    double optimism;
    if (!regrets || !instantaneous || !strategy || iteration == 0u ||
        ablation < PE_EXPERIMENTAL_ABLATION_NONE ||
        ablation >= PE_EXPERIMENTAL_ABLATION_COUNT ||
        action_count == 0u || combo_count == 0u)
        return -1;
    t = (double)iteration;
    optimism = ablation == PE_EXPERIMENTAL_ABLATION_NO_PREDICTION
        ? 0.0 : 1.0 / (1.0 + (t - 1.0) / 100.0);
    for (combo = 0u; combo < combo_count; ++combo)
    {
        double positive_sum = 0.0;
        for (action = 0u; action < action_count; ++action)
        {
            size_t slot = (size_t)action * combo_count + combo;
            double old_regret = regrets[slot];
            double instantaneous_regret = instantaneous[slot];
            double factor;
            double projected;
            if (!pe_finite_double(old_regret) ||
                !pe_finite_double(instantaneous_regret))
                return -1;
            factor = ablation == PE_EXPERIMENTAL_ABLATION_NO_DISCOUNT
                ? 1.0
                : pe_wop_discount(t, old_regret >= 0.0 ? 1.5 : -0.1);
            projected = factor * old_regret + optimism * instantaneous_regret;
            if (!pe_finite_double(projected))
                return -1;
            projected = projected > 0.0 ? pow(projected, 1.5) : 0.0;
            if (!pe_finite_double(projected))
                return -1;
            strategy[slot] = projected;
            positive_sum += projected;
        }
        if (!pe_finite_double(positive_sum))
            return -1;
        if (positive_sum > 0.0)
            for (action = 0u; action < action_count; ++action)
                strategy[(size_t)action * combo_count + combo] /= positive_sum;
        else
            for (action = 0u; action < action_count; ++action)
                strategy[(size_t)action * combo_count + combo] =
                    1.0 / (double)action_count;
    }
    return 0;
}

int pe_pcfr_gamma_resolve(pe_pcfr_schedule_t schedule, uint64_t horizon,
                          uint64_t iteration, double *out_gamma)
{
    double start;
    double progress;

    if (!out_gamma || iteration == 0u)
        return -1;
    switch (schedule)
    {
    case PE_PCFR_SCHEDULE_FIXED:
        *out_gamma = 2.0;
        return 0;
    case PE_PCFR_SCHEDULE_HS15:
        start = 15.0;
        break;
    case PE_PCFR_SCHEDULE_HS30:
        start = 30.0;
        break;
    case PE_PCFR_SCHEDULE_COUNT:
    default:
        return -1;
    }
    if (horizon == 0u)
        return -1;
    progress = (double)(iteration < horizon ? iteration : horizon) /
               (double)horizon;
    *out_gamma = start - 5.0 * progress;
    return pe_finite_double(*out_gamma) ? 0 : -1;
}
