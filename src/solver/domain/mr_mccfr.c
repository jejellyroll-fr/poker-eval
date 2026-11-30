/* Coupled multilevel residual importance estimator for issue #360. */

#include <poker_eval/solver/pe_mr_mccfr.h>

#include <float.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

struct pe_mr_mccfr_t {
    size_t level_count;
    size_t action_count;
    double probability_floor;
    uint64_t generation;
    double *probabilities;
    double *second_moments;
    double *mean_costs;
    uint64_t *sample_counts;
    double *scratch_estimate;
};

pe_mr_mccfr_t *pe_mr_mccfr_create(size_t residual_level_count,
                                   size_t action_count,
                                   double probability_floor,
                                   const double *initial_costs)
{
    pe_mr_mccfr_t *estimator;
    long double floor_mass;
    if (residual_level_count == 0u || action_count == 0u ||
        residual_level_count > (size_t)UINT32_MAX ||
        residual_level_count > SIZE_MAX / sizeof(double) ||
        residual_level_count > SIZE_MAX / sizeof(long double) ||
        action_count > SIZE_MAX / sizeof(double) ||
        !isfinite(probability_floor) || !(probability_floor > 0.0))
        return NULL;
    floor_mass = (long double)residual_level_count *
                 (long double)probability_floor;
    if (!(floor_mass < 1.0L))
        return NULL;

    estimator = (pe_mr_mccfr_t *)calloc(1u, sizeof(*estimator));
    if (!estimator)
        return NULL;
    estimator->level_count = residual_level_count;
    estimator->action_count = action_count;
    estimator->probability_floor = probability_floor;
    estimator->probabilities = (double *)malloc(
        residual_level_count * sizeof(double));
    estimator->second_moments = (double *)calloc(
        residual_level_count, sizeof(double));
    estimator->mean_costs = (double *)malloc(
        residual_level_count * sizeof(double));
    estimator->sample_counts = (uint64_t *)calloc(
        residual_level_count, sizeof(uint64_t));
    estimator->scratch_estimate = (double *)malloc(
        action_count * sizeof(double));
    if (!estimator->probabilities || !estimator->second_moments ||
        !estimator->mean_costs || !estimator->sample_counts ||
        !estimator->scratch_estimate)
    {
        pe_mr_mccfr_destroy(estimator);
        return NULL;
    }
    for (size_t i = 0u; i < residual_level_count; ++i)
    {
        double cost = initial_costs ? initial_costs[i] : 1.0;
        if (!isfinite(cost) || !(cost > 0.0))
        {
            pe_mr_mccfr_destroy(estimator);
            return NULL;
        }
        estimator->mean_costs[i] = cost;
        estimator->probabilities[i] =
            1.0 / (double)residual_level_count;
    }
    return estimator;
}

void pe_mr_mccfr_destroy(pe_mr_mccfr_t *estimator)
{
    if (!estimator)
        return;
    free(estimator->probabilities);
    free(estimator->second_moments);
    free(estimator->mean_costs);
    free(estimator->sample_counts);
    free(estimator->scratch_estimate);
    free(estimator);
}

static int update_probabilities(pe_mr_mccfr_t *estimator)
{
    long double *log_scores;
    long double maximum = -INFINITY;
    long double sum = 0.0L;
    long double remaining;
    long double total = 0.0L;
    size_t largest = 0u;

    log_scores = (long double *)malloc(
        estimator->level_count * sizeof(long double));
    if (!log_scores)
        return -1;
    for (size_t i = 0u; i < estimator->level_count; ++i)
    {
        long double log_score;
        if (estimator->sample_counts[i] == 0u)
            log_score = -0.5L * logl((long double)estimator->mean_costs[i]);
        else if (estimator->second_moments[i] > 0.0)
            log_score = 0.5L * (
                logl((long double)estimator->second_moments[i]) -
                logl((long double)estimator->mean_costs[i]));
        else
            log_score = -INFINITY;
        log_scores[i] = log_score;
        if (log_score > maximum)
            maximum = log_score;
    }
    if (!isfinite(maximum))
    {
        for (size_t i = 0u; i < estimator->level_count; ++i)
            log_scores[i] = 0.0L;
        maximum = 0.0L;
    }
    for (size_t i = 0u; i < estimator->level_count; ++i)
    {
        long double score = isfinite(log_scores[i])
            ? expl(log_scores[i] - maximum) : 0.0L;
        if (!isfinite(score) || score < 0.0L)
        {
            free(log_scores);
            return -1;
        }
        log_scores[i] = score;
        sum += score;
    }
    if (!(sum > 0.0L) || !isfinite(sum))
    {
        free(log_scores);
        return -1;
    }

    remaining = 1.0L - (long double)estimator->level_count *
                          (long double)estimator->probability_floor;
    for (size_t i = 0u; i < estimator->level_count; ++i)
    {
        long double probability =
            (long double)estimator->probability_floor +
            remaining * log_scores[i] / sum;
        estimator->probabilities[i] = (double)probability;
        if (!isfinite(estimator->probabilities[i]) ||
            estimator->probabilities[i] < estimator->probability_floor)
        {
            free(log_scores);
            return -1;
        }
        total += (long double)estimator->probabilities[i];
        if (estimator->probabilities[i] > estimator->probabilities[largest])
            largest = i;
    }
    free(log_scores);
    if (!(total > 0.0L) || !isfinite(total))
        return -1;
    {
        long double normalized_sum = 0.0L;
        for (size_t i = 0u; i < estimator->level_count; ++i)
        {
            estimator->probabilities[i] = (double)(
                (long double)estimator->probabilities[i] / total);
            normalized_sum += (long double)estimator->probabilities[i];
        }
        estimator->probabilities[largest] = (double)(
            (long double)estimator->probabilities[largest] +
            (1.0L - normalized_sum));
        if (!isfinite(estimator->probabilities[largest]) ||
            estimator->probabilities[largest] < estimator->probability_floor)
            return -1;
    }
    return 0;
}

int pe_mr_mccfr_choose_level(pe_mr_mccfr_t *estimator,
                             double uniform_0_1,
                             pe_mr_mccfr_ticket_t *out_ticket,
                             double *out_probability)
{
    long double cumulative = 0.0L;
    size_t selected;
    if (!estimator || !out_ticket || !out_probability ||
        !isfinite(uniform_0_1) || uniform_0_1 < 0.0 ||
        !(uniform_0_1 < 1.0) || update_probabilities(estimator) != 0)
        return -1;
    selected = estimator->level_count - 1u;
    for (size_t i = 0u; i < estimator->level_count; ++i)
    {
        cumulative += (long double)estimator->probabilities[i];
        if ((long double)uniform_0_1 < cumulative)
        {
            selected = i;
            break;
        }
    }
    out_ticket->generation = estimator->generation;
    out_ticket->residual_level = (uint32_t)(selected + 1u);
    *out_probability = estimator->probabilities[selected];
    return 0;
}

int pe_mr_mccfr_estimate_update(
    pe_mr_mccfr_t *estimator,
    const pe_mr_mccfr_ticket_t *ticket,
    const double *base_values,
    const double *lower_level_values,
    const double *upper_level_values,
    uint64_t lower_sample_id,
    uint64_t upper_sample_id,
    double observed_pair_cost,
    size_t out_estimate_capacity,
    double *out_estimate)
{
    size_t level;
    double probability;
    long double second_moment = 0.0L;
    uint64_t next_count;
    double next_second_moment;
    double next_mean_cost;

    if (!estimator || !ticket || !base_values || !lower_level_values ||
        !upper_level_values || !out_estimate ||
        out_estimate_capacity < estimator->action_count ||
        ticket->generation != estimator->generation ||
        ticket->residual_level == 0u ||
        (size_t)ticket->residual_level > estimator->level_count ||
        lower_sample_id != upper_sample_id ||
        !isfinite(observed_pair_cost) || !(observed_pair_cost > 0.0) ||
        estimator->generation == UINT64_MAX)
        return -1;
    level = (size_t)ticket->residual_level - 1u;
    probability = estimator->probabilities[level];
    if (!isfinite(probability) || !(probability > 0.0) ||
        estimator->sample_counts[level] == UINT64_MAX)
        return -1;
    next_count = estimator->sample_counts[level] + 1u;

    for (size_t action = 0u; action < estimator->action_count; ++action)
    {
        double delta;
        double estimate;
        long double square;
        if (!isfinite(base_values[action]) ||
            !isfinite(lower_level_values[action]) ||
            !isfinite(upper_level_values[action]))
            return -1;
        delta = upper_level_values[action] - lower_level_values[action];
        if (!isfinite(delta))
            return -1;
        estimate = base_values[action] + delta / probability;
        if (!isfinite(estimate))
            return -1;
        estimator->scratch_estimate[action] = estimate;
        square = (long double)delta * (long double)delta;
        second_moment += square;
        if (!isfinite(second_moment) || second_moment > (long double)DBL_MAX)
            return -1;
    }

    if (estimator->sample_counts[level] == 0u)
        next_second_moment = (double)second_moment;
    else
    {
        long double mean = (long double)estimator->second_moments[level];
        long double updated = mean +
            (second_moment - mean) / (long double)next_count;
        if (!isfinite(updated) || updated < 0.0L || updated > (long double)DBL_MAX)
            return -1;
        next_second_moment = (double)updated;
    }
    if (estimator->sample_counts[level] == 0u)
        next_mean_cost = observed_pair_cost;
    else
    {
        long double mean = (long double)estimator->mean_costs[level];
        long double updated = mean +
            ((long double)observed_pair_cost - mean) / (long double)next_count;
        if (!isfinite(updated) || !(updated > 0.0L) || updated > (long double)DBL_MAX)
            return -1;
        next_mean_cost = (double)updated;
    }

    for (size_t action = 0u; action < estimator->action_count; ++action)
        out_estimate[action] = estimator->scratch_estimate[action];
    estimator->second_moments[level] = next_second_moment;
    estimator->mean_costs[level] = next_mean_cost;
    estimator->sample_counts[level] = next_count;
    ++estimator->generation;
    return 0;
}

int pe_mr_mccfr_get_profile(const pe_mr_mccfr_t *estimator,
                            double *out_probabilities,
                            double *out_second_moments,
                            double *out_mean_costs,
                            uint64_t *out_sample_counts,
                            size_t capacity)
{
    if (!estimator || capacity < estimator->level_count)
        return -1;
    if (out_probabilities)
        for (size_t level = 0u; level < estimator->level_count; ++level)
            out_probabilities[level] = estimator->probabilities[level];
    if (out_second_moments)
        for (size_t level = 0u; level < estimator->level_count; ++level)
            out_second_moments[level] = estimator->second_moments[level];
    if (out_mean_costs)
        for (size_t level = 0u; level < estimator->level_count; ++level)
            out_mean_costs[level] = estimator->mean_costs[level];
    if (out_sample_counts)
        for (size_t level = 0u; level < estimator->level_count; ++level)
            out_sample_counts[level] = estimator->sample_counts[level];
    return 0;
}

size_t pe_mr_mccfr_level_count(const pe_mr_mccfr_t *estimator)
{
    return estimator ? estimator->level_count : 0u;
}
