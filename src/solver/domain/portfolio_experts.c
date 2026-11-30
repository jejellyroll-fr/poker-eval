/* Full-information Hedge meta-controller for issue #357. */

#include <poker_eval/solver/pe_portfolio_experts.h>

#include <float.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

struct pe_portfolio_experts_t {
    size_t expert_count;
    size_t action_count;
    double learning_rate;
    double utility_min;
    double utility_max;
    double utility_range;
    uint64_t rounds;
    double *log_weights;
    double *next_log_weights;
    double *weights;
    double *rewards;
    double *mixed_policy;
};

pe_portfolio_experts_t *pe_portfolio_experts_create(
    size_t expert_count, size_t action_count, double learning_rate,
    double utility_min, double utility_max)
{
    pe_portfolio_experts_t *portfolio;

    if (expert_count == 0u || action_count == 0u ||
        expert_count > SIZE_MAX / action_count ||
        !isfinite(learning_rate) || !(learning_rate > 0.0) ||
        !isfinite(utility_min) || !isfinite(utility_max) ||
        utility_max < utility_min ||
        !isfinite(utility_max - utility_min))
        return NULL;

    portfolio = (pe_portfolio_experts_t *)calloc(1u, sizeof(*portfolio));
    if (!portfolio)
        return NULL;
    portfolio->expert_count = expert_count;
    portfolio->action_count = action_count;
    portfolio->learning_rate = learning_rate;
    portfolio->utility_min = utility_min;
    portfolio->utility_max = utility_max;
    portfolio->utility_range = utility_max - utility_min;
    portfolio->log_weights = (double *)calloc(expert_count, sizeof(double));
    portfolio->next_log_weights = (double *)malloc(expert_count * sizeof(double));
    portfolio->weights = (double *)malloc(expert_count * sizeof(double));
    portfolio->rewards = (double *)malloc(expert_count * sizeof(double));
    portfolio->mixed_policy = (double *)malloc(action_count * sizeof(double));
    if (!portfolio->log_weights || !portfolio->next_log_weights ||
        !portfolio->weights || !portfolio->rewards ||
        !portfolio->mixed_policy)
    {
        pe_portfolio_experts_destroy(portfolio);
        return NULL;
    }
    return portfolio;
}

void pe_portfolio_experts_destroy(pe_portfolio_experts_t *portfolio)
{
    if (!portfolio)
        return;
    free(portfolio->log_weights);
    free(portfolio->next_log_weights);
    free(portfolio->weights);
    free(portfolio->rewards);
    free(portfolio->mixed_policy);
    free(portfolio);
}

static int valid_feedback(const pe_portfolio_experts_t *portfolio,
                          const double *policies,
                          const double *utilities)
{
    size_t expert;
    size_t action;
    if (!portfolio || !policies || !utilities)
        return 0;
    for (expert = 0u; expert < portfolio->expert_count; ++expert)
    {
        long double row_sum = 0.0L;
        for (action = 0u; action < portfolio->action_count; ++action)
        {
            double probability = policies[expert * portfolio->action_count + action];
            if (!isfinite(probability) || probability < 0.0)
                return 0;
            row_sum += (long double)probability;
        }
        if (fabsl(row_sum - 1.0L) > 1e-9L)
            return 0;
    }
    for (action = 0u; action < portfolio->action_count; ++action)
        if (!isfinite(utilities[action]) ||
            utilities[action] < portfolio->utility_min ||
            utilities[action] > portfolio->utility_max)
            return 0;
    return portfolio->rounds != UINT64_MAX;
}

static long double policy_row_sum(const double *policies, size_t expert,
                                  size_t action_count)
{
    long double sum = 0.0L;
    size_t action;
    for (action = 0u; action < action_count; ++action)
        sum += (long double)policies[expert * action_count + action];
    return sum;
}

int pe_portfolio_experts_step(pe_portfolio_experts_t *portfolio,
                              const double *expert_policies,
                              const double *action_utilities,
                              double *out_mixed_policy,
                              double *out_expert_rewards,
                              double *out_mixed_reward)
{
    double max_log_weight = -INFINITY;
    long double weight_sum = 0.0L;
    size_t expert;
    size_t action;

    if (!out_mixed_policy || !out_mixed_reward ||
        !valid_feedback(portfolio, expert_policies, action_utilities))
        return -1;

    for (expert = 0u; expert < portfolio->expert_count; ++expert)
        if (portfolio->log_weights[expert] > max_log_weight)
            max_log_weight = portfolio->log_weights[expert];
    for (expert = 0u; expert < portfolio->expert_count; ++expert)
    {
        double difference;
        if (portfolio->log_weights[expert] < max_log_weight - 745.0)
            portfolio->weights[expert] = 0.0;
        else
        {
            difference = portfolio->log_weights[expert] - max_log_weight;
            portfolio->weights[expert] = exp(difference);
        }
        weight_sum += (long double)portfolio->weights[expert];
    }
    if (!(weight_sum > 0.0L) || !isfinite((double)weight_sum))
        return -1;
    for (expert = 0u; expert < portfolio->expert_count; ++expert)
        portfolio->weights[expert] = (double)(
            (long double)portfolio->weights[expert] / weight_sum);

    for (action = 0u; action < portfolio->action_count; ++action)
    {
        long double mixed = 0.0L;
        for (expert = 0u; expert < portfolio->expert_count; ++expert)
            mixed += (long double)portfolio->weights[expert] *
                     ((long double)expert_policies[
                          expert * portfolio->action_count + action] /
                      policy_row_sum(expert_policies, expert,
                                     portfolio->action_count));
        portfolio->mixed_policy[action] = (double)mixed;
    }

    for (expert = 0u; expert < portfolio->expert_count; ++expert)
    {
        long double reward = 0.0L;
        long double row_sum = policy_row_sum(expert_policies, expert,
                                             portfolio->action_count);
        for (action = 0u; action < portfolio->action_count; ++action)
            reward += (long double)expert_policies[
                          expert * portfolio->action_count + action] / row_sum *
                      (long double)action_utilities[action];
        portfolio->rewards[expert] = (double)reward;
        if (!isfinite(portfolio->rewards[expert]))
            return -1;
    }

    {
        long double mixed_reward = 0.0L;
        for (action = 0u; action < portfolio->action_count; ++action)
            mixed_reward += (long double)portfolio->mixed_policy[action] *
                            (long double)action_utilities[action];
        *out_mixed_reward = (double)mixed_reward;
        if (!isfinite(*out_mixed_reward))
            return -1;
    }

    for (expert = 0u; expert < portfolio->expert_count; ++expert)
    {
        long double normalized_reward = 0.0L;
        long double row_sum = policy_row_sum(expert_policies, expert,
                                             portfolio->action_count);
        if (portfolio->utility_range > 0.0)
            for (action = 0u; action < portfolio->action_count; ++action)
                normalized_reward +=
                    ((long double)expert_policies[
                         expert * portfolio->action_count + action] /
                     row_sum) *
                    (((long double)action_utilities[action] -
                      (long double)portfolio->utility_min) /
                     (long double)portfolio->utility_range);
        portfolio->next_log_weights[expert] =
            portfolio->log_weights[expert] +
            portfolio->learning_rate * (double)normalized_reward;
        if (!isfinite(portfolio->next_log_weights[expert]))
            return -1;
    }
    {
        double next_max = -INFINITY;
        for (expert = 0u; expert < portfolio->expert_count; ++expert)
            if (portfolio->next_log_weights[expert] > next_max)
                next_max = portfolio->next_log_weights[expert];
        for (expert = 0u; expert < portfolio->expert_count; ++expert)
        {
            portfolio->next_log_weights[expert] -= next_max;
            if (!isfinite(portfolio->next_log_weights[expert]))
                return -1;
        }
    }

    for (action = 0u; action < portfolio->action_count; ++action)
        out_mixed_policy[action] = portfolio->mixed_policy[action];
    if (out_expert_rewards)
        for (expert = 0u; expert < portfolio->expert_count; ++expert)
            out_expert_rewards[expert] = portfolio->rewards[expert];
    for (expert = 0u; expert < portfolio->expert_count; ++expert)
        portfolio->log_weights[expert] = portfolio->next_log_weights[expert];
    ++portfolio->rounds;
    return 0;
}

uint64_t pe_portfolio_experts_rounds(const pe_portfolio_experts_t *portfolio)
{
    return portfolio ? portfolio->rounds : 0u;
}

double pe_portfolio_experts_meta_regret_bound(
    const pe_portfolio_experts_t *portfolio)
{
    long double bound;
    if (!portfolio)
        return NAN;
    if (portfolio->expert_count <= 1u || portfolio->utility_range <= 0.0)
        return 0.0;
    bound = (long double)portfolio->utility_range *
        ((logl((long double)portfolio->expert_count) /
          (long double)portfolio->learning_rate) +
         ((long double)portfolio->learning_rate *
          (long double)portfolio->rounds / 8.0L));
    return bound >= (long double)DBL_MAX ? DBL_MAX : (double)bound;
}
