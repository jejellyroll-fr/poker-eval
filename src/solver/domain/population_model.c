#include <poker_eval/solver/pe_population_model.h>

#include "finite_double.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

#define PE_POPULATION_MAX_EXACT_COUNT UINT64_C(9007199254740991)

/* Acklam's rational approximation to the inverse standard-normal CDF. */
static double inverse_normal_cdf(double p)
{
    static const double a[] = {
        -3.969683028665376e+01, 2.209460984245205e+02,
        -2.759285104469687e+02, 1.383577518672690e+02,
        -3.066479806614716e+01, 2.506628277459239e+00
    };
    static const double b[] = {
        -5.447609879822406e+01, 1.615858368580409e+02,
        -1.556989798598866e+02, 6.680131188771972e+01,
        -1.328068155288572e+01
    };
    static const double c[] = {
        -7.784894002430293e-03, -3.223964580411365e-01,
        -2.400758277161838e+00, -2.549732539343734e+00,
        4.374664141464968e+00, 2.938163982698783e+00
    };
    static const double d[] = {
        7.784695709041462e-03, 3.224671290700398e-01,
        2.445134137142996e+00, 3.754408661907416e+00
    };
    const double low = 0.02425;
    const double high = 1.0 - low;
    double q;
    double r;
    if (p < low)
    {
        q = sqrt(-2.0 * log(p));
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q +
                  c[4]) * q + c[5]) /
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0);
    }
    if (p > high)
    {
        q = sqrt(-2.0 * log(1.0 - p));
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q +
                   c[4]) * q + c[5]) /
                ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0);
    }
    q = p - 0.5;
    r = q * q;
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r +
              a[4]) * r + a[5]) * q /
           (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r +
              b[4]) * r + 1.0);
}

static int valid_hash(const char *hash)
{
    size_t length = 0u;
    if (!hash) return 0;
    while (length < PE_POPULATION_MODEL_HASH_BYTES && hash[length] != '\0')
        ++length;
    if (length != 71u || memcmp(hash, "sha256:", 7u) != 0)
        return 0;
    for (size_t i = 7u; i < 71u; ++i)
        if (!((hash[i] >= '0' && hash[i] <= '9') ||
              (hash[i] >= 'a' && hash[i] <= 'f') ||
              (hash[i] >= 'A' && hash[i] <= 'F')))
            return 0;
    return 1;
}

static int equal_hash(const char *left, const char *right)
{
    for (size_t i = 0u; i < PE_POPULATION_MODEL_HASH_BYTES - 1u; ++i)
    {
        char a = left[i];
        char b = right[i];
        if (a >= 'A' && a <= 'F') a = (char)(a - 'A' + 'a');
        if (b >= 'A' && b <= 'F') b = (char)(b - 'A' + 'a');
        if (a != b) return 0;
    }
    return 1;
}

pe_population_model_status_v1_t pe_population_calibrate_frequencies_v1(
    const uint64_t *observed_counts, size_t action_count,
    uint64_t opportunities, double prior_per_action,
    double confidence_level, pe_population_frequency_v1_t *out)
{
    pe_population_frequency_v1_t result;
    uint64_t observed = 0u;
    double denominator;
    double z;
    if (!observed_counts || !out || action_count == 0u ||
        action_count > PE_POPULATION_MODEL_MAX_ACTIONS ||
        !pe_finite_double(prior_per_action) || prior_per_action <= 0.0 ||
        !pe_finite_double(confidence_level) || confidence_level <= 0.0 ||
        confidence_level >= 1.0)
        return PE_POPULATION_MODEL_ERR_INVALID;
    memset(&result, 0, sizeof(result));
    for (size_t i = 0u; i < action_count; ++i)
    {
        if (UINT64_MAX - observed < observed_counts[i])
            return PE_POPULATION_MODEL_ERR_INVALID;
        observed += observed_counts[i];
    }
    if (observed > opportunities || opportunities > PE_POPULATION_MAX_EXACT_COUNT)
        return PE_POPULATION_MODEL_ERR_INVALID;
    z = inverse_normal_cdf(0.5 + confidence_level / 2.0);
    denominator = (double)observed +
                  (double)action_count * prior_per_action;
    if (!pe_finite_double(z) || z <= 0.0 ||
        !pe_finite_double(denominator) || denominator <= 0.0)
        return PE_POPULATION_MODEL_ERR_INVALID;
    result.version = 1u;
    result.action_count = (uint32_t)action_count;
    result.opportunities = opportunities;
    result.observed = observed;
    result.observation_coverage = opportunities == 0u ? 0.0 :
        (double)observed / (double)opportunities;
    result.prior_per_action = prior_per_action;
    result.confidence_level = confidence_level;
    result.hand_conditional_policy_identified = 0u;
    result.selection_bias_corrected = 0u;
    for (size_t i = 0u; i < action_count; ++i)
    {
        result.mean[i] = ((double)observed_counts[i] + prior_per_action) /
                         denominator;
        if (observed == 0u)
        {
            result.lower[i] = 0.0;
            result.upper[i] = 1.0;
        }
        else
        {
            const double n = (double)observed;
            const double p = (double)observed_counts[i] / n;
            const double z2 = z * z;
            const double scale = 1.0 + z2 / n;
            const double center = (p + z2 / (2.0 * n)) / scale;
            const double half = z * sqrt((p * (1.0 - p) / n) +
                                         (z2 / (4.0 * n * n))) / scale;
            result.lower[i] = fmax(0.0, center - half);
            result.upper[i] = fmin(1.0, center + half);
        }
        if (!pe_finite_double(result.mean[i]) ||
            !pe_finite_double(result.lower[i]) ||
            !pe_finite_double(result.upper[i]))
            return PE_POPULATION_MODEL_ERR_INVALID;
    }
    *out = result;
    return PE_POPULATION_MODEL_OK;
}

pe_population_model_status_v1_t pe_population_score_frequencies_v1(
    const double *predicted_probabilities, const uint64_t *observed_counts,
    size_t action_count, uint64_t opportunities,
    pe_population_predictive_score_v1_t *out)
{
    pe_population_predictive_score_v1_t result;
    uint64_t observed = 0u;
    double probability_sum = 0.0;
    double probability_square_sum = 0.0;
    double predicted_observed_mass = 0.0;
    double log_loss_sum = 0.0;

    if (!predicted_probabilities || !observed_counts || !out ||
        action_count == 0u || action_count > PE_POPULATION_MODEL_MAX_ACTIONS ||
        opportunities > PE_POPULATION_MAX_EXACT_COUNT)
        return PE_POPULATION_MODEL_ERR_INVALID;

    for (size_t action = 0u; action < action_count; ++action)
    {
        double probability = predicted_probabilities[action];
        if (!pe_finite_double(probability) || probability < 0.0 || probability > 1.0 ||
            UINT64_MAX - observed < observed_counts[action])
            return PE_POPULATION_MODEL_ERR_INVALID;
        observed += observed_counts[action];
        probability_sum += probability;
        probability_square_sum += probability * probability;
        predicted_observed_mass += (double)observed_counts[action] * probability;
        if (observed_counts[action] > 0u && probability > 0.0)
            log_loss_sum -= (double)observed_counts[action] * log(probability);
    }
    if (observed > opportunities || observed > PE_POPULATION_MAX_EXACT_COUNT ||
        !pe_finite_double(probability_sum) || fabs(probability_sum - 1.0) > 1e-8 ||
        !pe_finite_double(probability_square_sum) ||
        !pe_finite_double(predicted_observed_mass))
        return PE_POPULATION_MODEL_ERR_INVALID;

    memset(&result, 0, sizeof(result));
    result.version = 1u;
    result.action_count = (uint32_t)action_count;
    result.opportunities = opportunities;
    result.observed = observed;
    result.observation_coverage = opportunities == 0u ? 0.0 :
        (double)observed / (double)opportunities;
    result.score_available = observed > 0u;
    if (observed > 0u)
    {
        result.brier_score = 1.0 + probability_square_sum -
            2.0 * predicted_observed_mass / (double)observed;
        /* Roundoff may put a theoretically non-negative score just below 0. */
        if (result.brier_score < 0.0 && result.brier_score > -1e-12)
            result.brier_score = 0.0;
        if (!pe_finite_double(result.brier_score) || result.brier_score < 0.0 ||
            result.brier_score > 2.0 + 1e-12)
            return PE_POPULATION_MODEL_ERR_INVALID;
        result.log_loss_available = 1u;
        for (size_t action = 0u; action < action_count; ++action)
            if (observed_counts[action] > 0u && predicted_probabilities[action] <= 0.0)
                result.log_loss_available = 0u;
        if (result.log_loss_available)
        {
            result.log_loss = log_loss_sum / (double)observed;
            if (!pe_finite_double(result.log_loss) || result.log_loss < 0.0)
                return PE_POPULATION_MODEL_ERR_INVALID;
        }
    }
    *out = result;
    return PE_POPULATION_MODEL_OK;
}

pe_population_model_status_v1_t pe_population_robust_evaluate_v1(
    const pe_population_ev_scenario_v1_t *scenarios, size_t scenario_count,
    size_t action_count, double uncertainty_multiplier,
    pe_population_robust_result_v1_t *out)
{
    pe_population_robust_result_v1_t result;
    double weight_sum = 0.0;
    double worst[PE_POPULATION_MODEL_MAX_ACTIONS];
    if (!scenarios || !out || scenario_count == 0u ||
        scenario_count > UINT32_MAX || action_count == 0u ||
        action_count > PE_POPULATION_MODEL_MAX_ACTIONS ||
        !pe_finite_double(uncertainty_multiplier) ||
        uncertainty_multiplier < 0.0 ||
        !valid_hash(scenarios[0].context_hash) ||
        !valid_hash(scenarios[0].legal_actions_hash) ||
        !valid_hash(scenarios[0].scenario_hash))
        return PE_POPULATION_MODEL_ERR_INVALID;
    memset(&result, 0, sizeof(result));
    for (size_t a = 0u; a < action_count; ++a)
        worst[a] = INFINITY;
    for (size_t m = 0u; m < scenario_count; ++m)
    {
        const pe_population_ev_scenario_v1_t *scenario = &scenarios[m];
        if (!valid_hash(scenario->context_hash) ||
            !valid_hash(scenario->legal_actions_hash) ||
            !valid_hash(scenario->scenario_hash) ||
            !equal_hash(scenario->context_hash, scenarios[0].context_hash) ||
            !equal_hash(scenario->legal_actions_hash,
                        scenarios[0].legal_actions_hash) ||
            !scenario->action_ev || !pe_finite_double(scenario->weight) ||
            scenario->weight < 0.0)
            return PE_POPULATION_MODEL_ERR_INVALID;
        for (size_t previous = 0u; previous < m; ++previous)
            if (equal_hash(scenario->scenario_hash,
                           scenarios[previous].scenario_hash))
                return PE_POPULATION_MODEL_ERR_INVALID;
        weight_sum += scenario->weight;
        if (!pe_finite_double(weight_sum))
            return PE_POPULATION_MODEL_ERR_INVALID;
        for (size_t a = 0u; a < action_count; ++a)
        {
            const double ev = scenario->action_ev[a];
            double lower = ev;
            if (!pe_finite_double(ev))
                return PE_POPULATION_MODEL_ERR_INVALID;
            if (scenario->action_ev_standard_error)
            {
                const double se = scenario->action_ev_standard_error[a];
                if (!pe_finite_double(se) || se < 0.0)
                    return PE_POPULATION_MODEL_ERR_INVALID;
                lower -= uncertainty_multiplier * se;
            }
            if (!pe_finite_double(lower))
                return PE_POPULATION_MODEL_ERR_INVALID;
            result.nominal_ev[a] += scenario->weight * ev;
            if (lower < worst[a]) worst[a] = lower;
        }
    }
    if (!pe_finite_double(weight_sum) || weight_sum <= 0.0)
        return PE_POPULATION_MODEL_ERR_INVALID;
    result.version = 1u;
    result.action_count = (uint32_t)action_count;
    result.scenario_count = (uint32_t)scenario_count;
    result.normalized_weight_sum = weight_sum;
    result.robust_action = 0u;
    for (size_t a = 0u; a < action_count; ++a)
    {
        result.nominal_ev[a] /= weight_sum;
        result.worst_case_lower_ev[a] = worst[a];
        if (!pe_finite_double(result.nominal_ev[a]) ||
            !pe_finite_double(result.worst_case_lower_ev[a]))
            return PE_POPULATION_MODEL_ERR_INVALID;
        if (worst[a] > worst[result.robust_action])
            result.robust_action = (uint32_t)a;
    }
    *out = result;
    return PE_POPULATION_MODEL_OK;
}

typedef struct pe_population_weighted_value_t {
    double value;
    double weight;
} pe_population_weighted_value_t;

static int weighted_value_compare(const void *left, const void *right)
{
    const pe_population_weighted_value_t *a =
        (const pe_population_weighted_value_t *)left;
    const pe_population_weighted_value_t *b =
        (const pe_population_weighted_value_t *)right;
    if (a->value < b->value) return -1;
    if (a->value > b->value) return 1;
    return 0;
}

static double weighted_lower_quantile(
    pe_population_weighted_value_t *values, size_t count,
    double weight_sum, double quantile)
{
    double cumulative = 0.0;
    double last_positive_value = NAN;
    const double target = weight_sum * quantile;
    qsort(values, count, sizeof(*values), weighted_value_compare);
    for (size_t i = 0u; i < count; ++i)
    {
        if (values[i].weight <= 0.0)
            continue;
        last_positive_value = values[i].value;
        cumulative += values[i].weight;
        if (cumulative >= target)
            return values[i].value;
    }
    return last_positive_value;
}

pe_population_model_status_v1_t pe_population_compare_policies_v1(
    const pe_population_ev_scenario_v1_t *scenarios, size_t scenario_count,
    size_t action_count, double uncertainty_multiplier,
    const double *baseline_policy, const double *candidate_policy,
    pe_population_policy_comparison_v1_t *out)
{
    pe_population_robust_result_v1_t validated;
    pe_population_policy_comparison_v1_t result;
    pe_population_weighted_value_t *baseline_lowers = NULL;
    pe_population_weighted_value_t *candidate_lowers = NULL;
    pe_population_weighted_value_t *paired_deltas = NULL;
    double baseline_sum = 0.0;
    double candidate_sum = 0.0;
    double baseline_worst_lower = INFINITY;
    double candidate_worst_lower = INFINITY;
    double baseline_br_gap_sum = 0.0;
    double candidate_br_gap_sum = 0.0;
    double baseline_worst_br_gap = 0.0;
    double candidate_worst_br_gap = 0.0;
    pe_population_model_status_v1_t status = PE_POPULATION_MODEL_ERR_INVALID;

    if (!out || !baseline_policy || !candidate_policy ||
        action_count == 0u || action_count > PE_POPULATION_MODEL_MAX_ACTIONS)
        return PE_POPULATION_MODEL_ERR_INVALID;
    for (size_t action = 0u; action < action_count; ++action)
    {
        if (!pe_finite_double(baseline_policy[action]) ||
            !pe_finite_double(candidate_policy[action]) ||
            baseline_policy[action] < 0.0 || baseline_policy[action] > 1.0 ||
            candidate_policy[action] < 0.0 || candidate_policy[action] > 1.0)
            return PE_POPULATION_MODEL_ERR_INVALID;
        baseline_sum += baseline_policy[action];
        candidate_sum += candidate_policy[action];
    }
    if (!pe_finite_double(baseline_sum) || !pe_finite_double(candidate_sum) ||
        fabs(baseline_sum - 1.0) > 1e-12 ||
        fabs(candidate_sum - 1.0) > 1e-12)
        return PE_POPULATION_MODEL_ERR_INVALID;

    /* Reuse the domain validator for scenario identity, EV and SE contracts. */
    if (pe_population_robust_evaluate_v1(
            scenarios, scenario_count, action_count, uncertainty_multiplier,
            &validated) != PE_POPULATION_MODEL_OK)
        return PE_POPULATION_MODEL_ERR_INVALID;
    if (scenario_count > SIZE_MAX / sizeof(*baseline_lowers))
        return PE_POPULATION_MODEL_ERR_INVALID;
    baseline_lowers = (pe_population_weighted_value_t *)calloc(
        scenario_count, sizeof(*baseline_lowers));
    candidate_lowers = (pe_population_weighted_value_t *)calloc(
        scenario_count, sizeof(*candidate_lowers));
    paired_deltas = (pe_population_weighted_value_t *)calloc(
        scenario_count, sizeof(*paired_deltas));
    if (!baseline_lowers || !candidate_lowers || !paired_deltas)
        goto invalid;

    memset(&result, 0, sizeof(result));
    result.version = 1u;
    result.action_count = (uint32_t)action_count;
    result.scenario_count = (uint32_t)scenario_count;
    result.normalized_weight_sum = validated.normalized_weight_sum;
    baseline_sum = 0.0;
    candidate_sum = 0.0;
    for (size_t model = 0u; model < scenario_count; ++model)
    {
        const pe_population_ev_scenario_v1_t *scenario = &scenarios[model];
        double baseline_ev = 0.0;
        double candidate_ev = 0.0;
        double baseline_se = 0.0;
        double candidate_se = 0.0;
        double best_response_ev = -INFINITY;
        double baseline_gap;
        double candidate_gap;

        for (size_t action = 0u; action < action_count; ++action)
        {
            const double action_ev = scenario->action_ev[action];
            if (action_ev > best_response_ev)
                best_response_ev = action_ev;
            baseline_ev += baseline_policy[action] * action_ev;
            candidate_ev += candidate_policy[action] * action_ev;
            if (scenario->action_ev_standard_error)
            {
                const double action_se =
                    scenario->action_ev_standard_error[action];
                baseline_se += baseline_policy[action] * action_se;
                candidate_se += candidate_policy[action] * action_se;
            }
        }
        baseline_gap = best_response_ev - baseline_ev;
        candidate_gap = best_response_ev - candidate_ev;
        /* A feasible mixed policy cannot beat its best pure action. Ignore
           only tiny cancellation error caused by the dot product. */
        if (baseline_gap < -1e-10 || candidate_gap < -1e-10)
            goto invalid;
        if (baseline_gap < 0.0) baseline_gap = 0.0;
        if (candidate_gap < 0.0) candidate_gap = 0.0;

        const double baseline_lower = baseline_ev -
            uncertainty_multiplier * baseline_se;
        const double candidate_lower = candidate_ev -
            uncertainty_multiplier * candidate_se;
        const double delta = candidate_ev - baseline_ev;
        if (!pe_finite_double(baseline_ev) ||
            !pe_finite_double(candidate_ev) ||
            !pe_finite_double(baseline_lower) ||
            !pe_finite_double(candidate_lower) ||
            !pe_finite_double(delta) || !pe_finite_double(baseline_gap) ||
            !pe_finite_double(candidate_gap))
            goto invalid;

        baseline_lowers[model].value = baseline_lower;
        baseline_lowers[model].weight = scenario->weight;
        candidate_lowers[model].value = candidate_lower;
        candidate_lowers[model].weight = scenario->weight;
        paired_deltas[model].value = delta;
        paired_deltas[model].weight = scenario->weight;
        baseline_sum += scenario->weight * baseline_ev;
        candidate_sum += scenario->weight * candidate_ev;
        baseline_br_gap_sum += scenario->weight * baseline_gap;
        candidate_br_gap_sum += scenario->weight * candidate_gap;
        if (baseline_lower < baseline_worst_lower)
            baseline_worst_lower = baseline_lower;
        if (candidate_lower < candidate_worst_lower)
            candidate_worst_lower = candidate_lower;
        if (baseline_gap > baseline_worst_br_gap)
            baseline_worst_br_gap = baseline_gap;
        if (candidate_gap > candidate_worst_br_gap)
            candidate_worst_br_gap = candidate_gap;
    }

    result.baseline.nominal_ev = baseline_sum / result.normalized_weight_sum;
    result.candidate.nominal_ev = candidate_sum / result.normalized_weight_sum;
    result.baseline.worst_case_lower_ev = baseline_worst_lower;
    result.candidate.worst_case_lower_ev = candidate_worst_lower;
    result.baseline.weighted_q10_lower_ev = weighted_lower_quantile(
        baseline_lowers, scenario_count, result.normalized_weight_sum, 0.10);
    result.candidate.weighted_q10_lower_ev = weighted_lower_quantile(
        candidate_lowers, scenario_count, result.normalized_weight_sum, 0.10);
    result.baseline.nominal_fixed_opponent_br_gap =
        baseline_br_gap_sum / result.normalized_weight_sum;
    result.candidate.nominal_fixed_opponent_br_gap =
        candidate_br_gap_sum / result.normalized_weight_sum;
    result.baseline.worst_case_fixed_opponent_br_gap = baseline_worst_br_gap;
    result.candidate.worst_case_fixed_opponent_br_gap = candidate_worst_br_gap;

    result.nominal_delta_ev = result.candidate.nominal_ev -
                              result.baseline.nominal_ev;
    result.worst_case_delta_ev = INFINITY;
    for (size_t model = 0u; model < scenario_count; ++model)
        if (paired_deltas[model].value < result.worst_case_delta_ev)
            result.worst_case_delta_ev = paired_deltas[model].value;
    result.weighted_q10_delta_ev = weighted_lower_quantile(
        paired_deltas, scenario_count, result.normalized_weight_sum, 0.10);
    if (!pe_finite_double(result.baseline.nominal_ev) ||
        !pe_finite_double(result.candidate.nominal_ev) ||
        !pe_finite_double(result.baseline.nominal_fixed_opponent_br_gap) ||
        !pe_finite_double(result.candidate.nominal_fixed_opponent_br_gap) ||
        !pe_finite_double(result.nominal_delta_ev) ||
        !pe_finite_double(result.worst_case_delta_ev) ||
        !pe_finite_double(result.weighted_q10_delta_ev))
        goto invalid;
    *out = result;
    status = PE_POPULATION_MODEL_OK;
    goto cleanup;

invalid:
    status = PE_POPULATION_MODEL_ERR_INVALID;
cleanup:
    free(paired_deltas);
    free(candidate_lowers);
    free(baseline_lowers);
    return status;
}

pe_population_model_status_v1_t pe_population_compare_root_policies_v1(
    const pe_population_ev_scenario_v1_t *scenarios, size_t scenario_count,
    size_t action_count, double uncertainty_multiplier,
    const double *baseline_policy, const double *candidate_policy,
    const double *baseline_root_reach, const double *candidate_root_reach,
    const double *opportunity_mass,
    pe_population_root_policy_comparison_v1_t *out)
{
    pe_population_policy_comparison_v1_t local_comparison;
    pe_population_root_policy_comparison_v1_t result;
    pe_population_weighted_value_t *baseline_lowers = NULL;
    pe_population_weighted_value_t *candidate_lowers = NULL;
    pe_population_weighted_value_t *paired_deltas = NULL;
    double baseline_root_sum = 0.0;
    double candidate_root_sum = 0.0;
    double baseline_opportunity_sum = 0.0;
    double candidate_opportunity_sum = 0.0;
    double baseline_worst_lower = INFINITY;
    double candidate_worst_lower = INFINITY;
    double worst_delta = INFINITY;
    pe_population_model_status_v1_t status = PE_POPULATION_MODEL_ERR_INVALID;

    if (!out || !baseline_root_reach || !candidate_root_reach ||
        !opportunity_mass || scenario_count == 0u ||
        scenario_count > SIZE_MAX / sizeof(*baseline_lowers))
        return PE_POPULATION_MODEL_ERR_INVALID;
    if (pe_population_compare_policies_v1(
            scenarios, scenario_count, action_count, uncertainty_multiplier,
            baseline_policy, candidate_policy, &local_comparison) !=
        PE_POPULATION_MODEL_OK)
        return PE_POPULATION_MODEL_ERR_INVALID;

    for (size_t scenario = 0u; scenario < scenario_count; ++scenario)
        if (!pe_finite_double(baseline_root_reach[scenario]) ||
            !pe_finite_double(candidate_root_reach[scenario]) ||
            !pe_finite_double(opportunity_mass[scenario]) ||
            baseline_root_reach[scenario] < 0.0 ||
            baseline_root_reach[scenario] > 1.0 ||
            candidate_root_reach[scenario] < 0.0 ||
            candidate_root_reach[scenario] > 1.0 ||
            opportunity_mass[scenario] < 0.0)
            return PE_POPULATION_MODEL_ERR_INVALID;

    baseline_lowers = (pe_population_weighted_value_t *)calloc(
        scenario_count, sizeof(*baseline_lowers));
    candidate_lowers = (pe_population_weighted_value_t *)calloc(
        scenario_count, sizeof(*candidate_lowers));
    paired_deltas = (pe_population_weighted_value_t *)calloc(
        scenario_count, sizeof(*paired_deltas));
    if (!baseline_lowers || !candidate_lowers || !paired_deltas)
        goto cleanup;

    memset(&result, 0, sizeof(result));
    result.version = 1u;
    result.scenario_count = (uint32_t)scenario_count;
    result.normalized_weight_sum = local_comparison.normalized_weight_sum;
    for (size_t model = 0u; model < scenario_count; ++model)
    {
        const pe_population_ev_scenario_v1_t *scenario = &scenarios[model];
        double baseline_ev = 0.0;
        double candidate_ev = 0.0;
        double baseline_se = 0.0;
        double candidate_se = 0.0;
        double baseline_mass = baseline_root_reach[model] *
                               opportunity_mass[model];
        double candidate_mass = candidate_root_reach[model] *
                                opportunity_mass[model];
        double baseline_lower;
        double candidate_lower;
        double delta;

        for (size_t action = 0u; action < action_count; ++action)
        {
            baseline_ev += baseline_policy[action] * scenario->action_ev[action];
            candidate_ev += candidate_policy[action] * scenario->action_ev[action];
            if (scenario->action_ev_standard_error)
            {
                baseline_se += baseline_policy[action] *
                    scenario->action_ev_standard_error[action];
                candidate_se += candidate_policy[action] *
                    scenario->action_ev_standard_error[action];
            }
        }
        baseline_lower = baseline_mass *
            (baseline_ev - uncertainty_multiplier * baseline_se);
        candidate_lower = candidate_mass *
            (candidate_ev - uncertainty_multiplier * candidate_se);
        delta = candidate_mass * candidate_ev - baseline_mass * baseline_ev;
        if (!pe_finite_double(baseline_mass) ||
            !pe_finite_double(candidate_mass) ||
            !pe_finite_double(baseline_lower) ||
            !pe_finite_double(candidate_lower) || !pe_finite_double(delta))
            goto cleanup;

        baseline_lowers[model].value = baseline_lower;
        candidate_lowers[model].value = candidate_lower;
        paired_deltas[model].value = delta;
        baseline_lowers[model].weight = scenario->weight;
        candidate_lowers[model].weight = scenario->weight;
        paired_deltas[model].weight = scenario->weight;
        baseline_root_sum += scenario->weight * baseline_mass * baseline_ev;
        candidate_root_sum += scenario->weight * candidate_mass * candidate_ev;
        baseline_opportunity_sum += scenario->weight * baseline_mass;
        candidate_opportunity_sum += scenario->weight * candidate_mass;
        if (baseline_lower < baseline_worst_lower)
            baseline_worst_lower = baseline_lower;
        if (candidate_lower < candidate_worst_lower)
            candidate_worst_lower = candidate_lower;
        if (delta < worst_delta)
            worst_delta = delta;
    }

    result.baseline.nominal_root_ev =
        baseline_root_sum / result.normalized_weight_sum;
    result.candidate.nominal_root_ev =
        candidate_root_sum / result.normalized_weight_sum;
    result.baseline.root_opportunity_mass =
        baseline_opportunity_sum / result.normalized_weight_sum;
    result.candidate.root_opportunity_mass =
        candidate_opportunity_sum / result.normalized_weight_sum;
    result.baseline.worst_case_lower_root_ev = baseline_worst_lower;
    result.candidate.worst_case_lower_root_ev = candidate_worst_lower;
    result.baseline.weighted_q10_lower_root_ev = weighted_lower_quantile(
        baseline_lowers, scenario_count, result.normalized_weight_sum, 0.10);
    result.candidate.weighted_q10_lower_root_ev = weighted_lower_quantile(
        candidate_lowers, scenario_count, result.normalized_weight_sum, 0.10);
    result.nominal_delta_root_ev = result.candidate.nominal_root_ev -
                                   result.baseline.nominal_root_ev;
    result.worst_case_delta_root_ev = worst_delta;
    result.weighted_q10_delta_root_ev = weighted_lower_quantile(
        paired_deltas, scenario_count, result.normalized_weight_sum, 0.10);
    if (!pe_finite_double(result.baseline.nominal_root_ev) ||
        !pe_finite_double(result.baseline.worst_case_lower_root_ev) ||
        !pe_finite_double(result.baseline.weighted_q10_lower_root_ev) ||
        !pe_finite_double(result.candidate.nominal_root_ev) ||
        !pe_finite_double(result.candidate.worst_case_lower_root_ev) ||
        !pe_finite_double(result.candidate.weighted_q10_lower_root_ev) ||
        !pe_finite_double(result.baseline.root_opportunity_mass) ||
        !pe_finite_double(result.candidate.root_opportunity_mass) ||
        !pe_finite_double(result.nominal_delta_root_ev) ||
        !pe_finite_double(result.worst_case_delta_root_ev) ||
        !pe_finite_double(result.weighted_q10_delta_root_ev))
        goto cleanup;
    *out = result;
    status = PE_POPULATION_MODEL_OK;

cleanup:
    free(paired_deltas);
    free(candidate_lowers);
    free(baseline_lowers);
    return status;
}

pe_population_model_status_v1_t pe_population_compare_root_policy_rows_v1(
    const pe_population_root_policy_rows_scenario_v1_t *scenarios,
    size_t scenario_count, size_t action_count, double uncertainty_multiplier,
    pe_population_root_policy_comparison_v1_t *out)
{
    pe_population_root_policy_comparison_v1_t result;
    pe_population_weighted_value_t *baseline_lowers = NULL;
    pe_population_weighted_value_t *candidate_lowers = NULL;
    pe_population_weighted_value_t *paired_deltas = NULL;
    double weight_sum = 0.0;
    double baseline_sum = 0.0;
    double candidate_sum = 0.0;
    double baseline_mass_sum = 0.0;
    double candidate_mass_sum = 0.0;
    double baseline_worst = INFINITY;
    double candidate_worst = INFINITY;
    double worst_delta = INFINITY;
    pe_population_model_status_v1_t status = PE_POPULATION_MODEL_ERR_INVALID;

    if (!scenarios || !out || scenario_count == 0u ||
        scenario_count > UINT32_MAX ||
        scenario_count > SIZE_MAX / sizeof(*baseline_lowers) ||
        action_count == 0u || action_count > PE_POPULATION_MODEL_MAX_ACTIONS ||
        !pe_finite_double(uncertainty_multiplier) ||
        uncertainty_multiplier < 0.0 || uncertainty_multiplier > 100.0)
        return PE_POPULATION_MODEL_ERR_INVALID;
    for (size_t scenario = 0u; scenario < scenario_count; ++scenario)
    {
        const pe_population_root_policy_rows_scenario_v1_t *model =
            &scenarios[scenario];
        double range_weight_sum = 0.0;
        if (!valid_hash(model->context_hash) ||
            !valid_hash(model->legal_actions_hash) ||
            !valid_hash(model->model_hash) || !valid_hash(model->scenario_hash) ||
            !pe_finite_double(model->weight) || model->weight < 0.0 ||
            !pe_finite_double(model->opportunity_mass) ||
            model->opportunity_mass < 0.0 || !model->rows ||
            model->row_count == 0u)
            return PE_POPULATION_MODEL_ERR_INVALID;
        for (size_t previous = 0u; previous < scenario; ++previous)
            if (!equal_hash(scenarios[previous].context_hash,
                            model->context_hash) ||
                !equal_hash(scenarios[previous].legal_actions_hash,
                            model->legal_actions_hash) ||
                equal_hash(scenarios[previous].scenario_hash,
                           model->scenario_hash))
                return PE_POPULATION_MODEL_ERR_INVALID;
        if (scenario > 0u && model->row_count != scenarios[0].row_count)
            return PE_POPULATION_MODEL_ERR_INVALID;
        for (size_t row_index = 0u; row_index < model->row_count; ++row_index)
        {
            const pe_population_root_policy_row_v1_t *row = &model->rows[row_index];
            double baseline_policy_sum = 0.0;
            double candidate_policy_sum = 0.0;
            if (!row->row_id || !row->row_id[0] || !row->baseline_policy ||
                !row->candidate_policy || !row->action_ev ||
                !pe_finite_double(row->range_weight) || row->range_weight < 0.0 ||
                !pe_finite_double(row->baseline_root_reach) ||
                !pe_finite_double(row->candidate_root_reach) ||
                row->baseline_root_reach < 0.0 || row->baseline_root_reach > 1.0 ||
                row->candidate_root_reach < 0.0 || row->candidate_root_reach > 1.0)
                return PE_POPULATION_MODEL_ERR_INVALID;
            if (scenario > 0u &&
                strcmp(row->row_id, scenarios[0].rows[row_index].row_id) != 0)
                return PE_POPULATION_MODEL_ERR_INVALID;
            for (size_t previous = 0u; previous < row_index; ++previous)
                if (strcmp(model->rows[previous].row_id, row->row_id) == 0)
                    return PE_POPULATION_MODEL_ERR_INVALID;
            for (size_t action = 0u; action < action_count; ++action)
            {
                double baseline_probability = row->baseline_policy[action];
                double candidate_probability = row->candidate_policy[action];
                if (!pe_finite_double(baseline_probability) ||
                    !pe_finite_double(candidate_probability) ||
                    baseline_probability < 0.0 || baseline_probability > 1.0 ||
                    candidate_probability < 0.0 || candidate_probability > 1.0 ||
                    !pe_finite_double(row->action_ev[action]) ||
                    (row->action_ev_standard_error &&
                     (!pe_finite_double(row->action_ev_standard_error[action]) ||
                      row->action_ev_standard_error[action] < 0.0)))
                    return PE_POPULATION_MODEL_ERR_INVALID;
                baseline_policy_sum += baseline_probability;
                candidate_policy_sum += candidate_probability;
            }
            if (fabs(baseline_policy_sum - 1.0) > 1e-9 ||
                fabs(candidate_policy_sum - 1.0) > 1e-9)
                return PE_POPULATION_MODEL_ERR_INVALID;
            range_weight_sum += row->range_weight;
        }
        if (!pe_finite_double(range_weight_sum) ||
            fabs(range_weight_sum - 1.0) > 1e-9)
            return PE_POPULATION_MODEL_ERR_INVALID;
        weight_sum += model->weight;
    }
    if (!pe_finite_double(weight_sum) || weight_sum <= 0.0)
        return PE_POPULATION_MODEL_ERR_INVALID;

    baseline_lowers = (pe_population_weighted_value_t *)calloc(
        scenario_count, sizeof(*baseline_lowers));
    candidate_lowers = (pe_population_weighted_value_t *)calloc(
        scenario_count, sizeof(*candidate_lowers));
    paired_deltas = (pe_population_weighted_value_t *)calloc(
        scenario_count, sizeof(*paired_deltas));
    if (!baseline_lowers || !candidate_lowers || !paired_deltas)
        goto cleanup;
    memset(&result, 0, sizeof(result));
    result.version = 1u;
    result.scenario_count = (uint32_t)scenario_count;
    result.normalized_weight_sum = weight_sum;
    for (size_t scenario = 0u; scenario < scenario_count; ++scenario)
    {
        const pe_population_root_policy_rows_scenario_v1_t *model =
            &scenarios[scenario];
        double baseline_ev = 0.0;
        double candidate_ev = 0.0;
        double baseline_se = 0.0;
        double candidate_se = 0.0;
        double baseline_mass = 0.0;
        double candidate_mass = 0.0;
        for (size_t row_index = 0u; row_index < model->row_count; ++row_index)
        {
            const pe_population_root_policy_row_v1_t *row = &model->rows[row_index];
            double row_baseline_ev = 0.0;
            double row_candidate_ev = 0.0;
            double row_baseline_se = 0.0;
            double row_candidate_se = 0.0;
            for (size_t action = 0u; action < action_count; ++action)
            {
                row_baseline_ev += row->baseline_policy[action] * row->action_ev[action];
                row_candidate_ev += row->candidate_policy[action] * row->action_ev[action];
                if (row->action_ev_standard_error)
                {
                    row_baseline_se += row->baseline_policy[action] *
                        row->action_ev_standard_error[action];
                    row_candidate_se += row->candidate_policy[action] *
                        row->action_ev_standard_error[action];
                }
            }
            const double baseline_row_mass = row->range_weight *
                row->baseline_root_reach * model->opportunity_mass;
            const double candidate_row_mass = row->range_weight *
                row->candidate_root_reach * model->opportunity_mass;
            baseline_ev += baseline_row_mass * row_baseline_ev;
            candidate_ev += candidate_row_mass * row_candidate_ev;
            baseline_se += baseline_row_mass * row_baseline_se;
            candidate_se += candidate_row_mass * row_candidate_se;
            baseline_mass += baseline_row_mass;
            candidate_mass += candidate_row_mass;
        }
        const double baseline_lower = baseline_ev - uncertainty_multiplier * baseline_se;
        const double candidate_lower = candidate_ev - uncertainty_multiplier * candidate_se;
        const double delta = candidate_ev - baseline_ev;
        if (!pe_finite_double(baseline_ev) || !pe_finite_double(candidate_ev) ||
            !pe_finite_double(baseline_lower) || !pe_finite_double(candidate_lower) ||
            !pe_finite_double(delta) || !pe_finite_double(baseline_mass) ||
            !pe_finite_double(candidate_mass))
            goto cleanup;
        baseline_lowers[scenario] = (pe_population_weighted_value_t){
            baseline_lower, model->weight};
        candidate_lowers[scenario] = (pe_population_weighted_value_t){
            candidate_lower, model->weight};
        paired_deltas[scenario] = (pe_population_weighted_value_t){
            delta, model->weight};
        baseline_sum += model->weight * baseline_ev;
        candidate_sum += model->weight * candidate_ev;
        baseline_mass_sum += model->weight * baseline_mass;
        candidate_mass_sum += model->weight * candidate_mass;
        if (baseline_lower < baseline_worst) baseline_worst = baseline_lower;
        if (candidate_lower < candidate_worst) candidate_worst = candidate_lower;
        if (delta < worst_delta) worst_delta = delta;
    }
    result.baseline.nominal_root_ev = baseline_sum / weight_sum;
    result.candidate.nominal_root_ev = candidate_sum / weight_sum;
    result.baseline.root_opportunity_mass = baseline_mass_sum / weight_sum;
    result.candidate.root_opportunity_mass = candidate_mass_sum / weight_sum;
    result.baseline.worst_case_lower_root_ev = baseline_worst;
    result.candidate.worst_case_lower_root_ev = candidate_worst;
    result.baseline.weighted_q10_lower_root_ev = weighted_lower_quantile(
        baseline_lowers, scenario_count, weight_sum, 0.10);
    result.candidate.weighted_q10_lower_root_ev = weighted_lower_quantile(
        candidate_lowers, scenario_count, weight_sum, 0.10);
    result.nominal_delta_root_ev = result.candidate.nominal_root_ev -
                                   result.baseline.nominal_root_ev;
    result.worst_case_delta_root_ev = worst_delta;
    result.weighted_q10_delta_root_ev = weighted_lower_quantile(
        paired_deltas, scenario_count, weight_sum, 0.10);
    if (!pe_finite_double(result.baseline.nominal_root_ev) ||
        !pe_finite_double(result.candidate.nominal_root_ev) ||
        !pe_finite_double(result.baseline.root_opportunity_mass) ||
        !pe_finite_double(result.candidate.root_opportunity_mass) ||
        !pe_finite_double(result.worst_case_delta_root_ev) ||
        !pe_finite_double(result.weighted_q10_delta_root_ev))
        goto cleanup;
    *out = result;
    status = PE_POPULATION_MODEL_OK;
cleanup:
    free(paired_deltas);
    free(candidate_lowers);
    free(baseline_lowers);
    return status;
}

pe_population_model_status_v1_t pe_population_fit_observed_policy_rows_v1(
    const pe_population_observed_policy_row_v1_t *rows, size_t row_count,
    size_t action_count, const uint64_t *observed_counts,
    uint64_t opportunities, double prior_per_action, double confidence_level,
    pe_population_observed_policy_fit_v1_t *out)
{
    pe_population_observed_policy_fit_v1_t result;
    pe_population_frequency_v1_t observed_frequency;
    pe_population_predictive_score_v1_t baseline_score;
    pe_population_predictive_score_v1_t candidate_score;
    double baseline_mass = 0.0;
    double candidate_mass = 0.0;
    double range_weight_sum = 0.0;
    double baseline_probability_sum = 0.0;
    double candidate_probability_sum = 0.0;
    uint64_t observed = 0u;

    if (!rows || !observed_counts || !out || row_count == 0u ||
        row_count > UINT32_MAX || action_count == 0u ||
        action_count > PE_POPULATION_MODEL_MAX_ACTIONS ||
        row_count > SIZE_MAX / sizeof(*rows) ||
        opportunities > PE_POPULATION_MAX_EXACT_COUNT)
        return PE_POPULATION_MODEL_ERR_INVALID;
    for (size_t action = 0u; action < action_count; ++action)
    {
        if (UINT64_MAX - observed < observed_counts[action])
            return PE_POPULATION_MODEL_ERR_INVALID;
        observed += observed_counts[action];
    }
    if (observed > opportunities || observed > PE_POPULATION_MAX_EXACT_COUNT)
        return PE_POPULATION_MODEL_ERR_INVALID;

    memset(&result, 0, sizeof(result));
    for (size_t row_index = 0u; row_index < row_count; ++row_index)
    {
        const pe_population_observed_policy_row_v1_t *row = &rows[row_index];
        double baseline_sum = 0.0;
        double candidate_sum = 0.0;
        if (!row->row_id || !row->row_id[0] || !row->baseline_policy ||
            !row->candidate_policy ||
            !pe_finite_double(row->range_weight) || row->range_weight < 0.0 ||
            !pe_finite_double(row->baseline_root_reach) ||
            row->baseline_root_reach < 0.0 || row->baseline_root_reach > 1.0 ||
            !pe_finite_double(row->candidate_root_reach) ||
            row->candidate_root_reach < 0.0 || row->candidate_root_reach > 1.0)
            return PE_POPULATION_MODEL_ERR_INVALID;
        for (size_t previous = 0u; previous < row_index; ++previous)
            if (strcmp(rows[previous].row_id, row->row_id) == 0)
                return PE_POPULATION_MODEL_ERR_INVALID;
        for (size_t action = 0u; action < action_count; ++action)
        {
            const double baseline = row->baseline_policy[action];
            const double candidate = row->candidate_policy[action];
            if (!pe_finite_double(baseline) || !pe_finite_double(candidate) ||
                baseline < 0.0 || baseline > 1.0 ||
                candidate < 0.0 || candidate > 1.0)
                return PE_POPULATION_MODEL_ERR_INVALID;
            baseline_sum += baseline;
            candidate_sum += candidate;
        }
        if (fabs(baseline_sum - 1.0) > 1e-9 ||
            fabs(candidate_sum - 1.0) > 1e-9)
            return PE_POPULATION_MODEL_ERR_INVALID;
        range_weight_sum += row->range_weight;
        baseline_mass += row->range_weight * row->baseline_root_reach;
        candidate_mass += row->range_weight * row->candidate_root_reach;
    }
    if (!pe_finite_double(range_weight_sum) ||
        fabs(range_weight_sum - 1.0) > 1e-9 ||
        !pe_finite_double(baseline_mass) || baseline_mass <= 0.0 ||
        !pe_finite_double(candidate_mass) || candidate_mass <= 0.0)
        return PE_POPULATION_MODEL_ERR_INVALID;

    for (size_t row_index = 0u; row_index < row_count; ++row_index)
    {
        const pe_population_observed_policy_row_v1_t *row = &rows[row_index];
        const double baseline_weight = row->range_weight * row->baseline_root_reach /
                                       baseline_mass;
        const double candidate_weight = row->range_weight * row->candidate_root_reach /
                                        candidate_mass;
        for (size_t action = 0u; action < action_count; ++action)
        {
            result.baseline_predicted[action] +=
                baseline_weight * row->baseline_policy[action];
            result.candidate_predicted[action] +=
                candidate_weight * row->candidate_policy[action];
        }
    }
    for (size_t action = 0u; action < action_count; ++action)
    {
        baseline_probability_sum += result.baseline_predicted[action];
        candidate_probability_sum += result.candidate_predicted[action];
    }
    if (!pe_finite_double(baseline_probability_sum) ||
        baseline_probability_sum <= 0.0 ||
        !pe_finite_double(candidate_probability_sum) ||
        candidate_probability_sum <= 0.0)
        return PE_POPULATION_MODEL_ERR_INVALID;
    /* Reach-weighted probabilities are a distribution mathematically. Renormalize
     * the accumulated doubles so roundoff cannot make a component exceed 1 and
     * be rejected by the predictive scorer. */
    for (size_t action = 0u; action < action_count; ++action)
    {
        result.baseline_predicted[action] /= baseline_probability_sum;
        result.candidate_predicted[action] /= candidate_probability_sum;
    }
    if (pe_population_calibrate_frequencies_v1(
            observed_counts, action_count, opportunities, prior_per_action,
            confidence_level, &observed_frequency) != PE_POPULATION_MODEL_OK ||
        pe_population_score_frequencies_v1(
            result.baseline_predicted, observed_counts, action_count,
            opportunities, &baseline_score) != PE_POPULATION_MODEL_OK ||
        pe_population_score_frequencies_v1(
            result.candidate_predicted, observed_counts, action_count,
            opportunities, &candidate_score) != PE_POPULATION_MODEL_OK)
        return PE_POPULATION_MODEL_ERR_INVALID;

    result.version = 1u;
    result.action_count = (uint32_t)action_count;
    result.row_count = (uint32_t)row_count;
    result.opportunities = opportunities;
    result.observed = observed;
    result.observation_coverage = observed_frequency.observation_coverage;
    result.prior_per_action = prior_per_action;
    result.confidence_level = confidence_level;
    result.frequency_gap_available = observed > 0u;
    result.baseline_brier_available = baseline_score.score_available;
    result.candidate_brier_available = candidate_score.score_available;
    result.baseline_log_loss_available = baseline_score.log_loss_available;
    result.candidate_log_loss_available = candidate_score.log_loss_available;
    result.baseline_brier_score = baseline_score.brier_score;
    result.candidate_brier_score = candidate_score.brier_score;
    result.baseline_log_loss = baseline_score.log_loss;
    result.candidate_log_loss = candidate_score.log_loss;
    for (size_t action = 0u; action < action_count; ++action)
    {
        const double empirical = observed > 0u
            ? (double)observed_counts[action] / (double)observed : 0.0;
        result.observed_mean[action] = observed_frequency.mean[action];
        result.observed_lower[action] = observed_frequency.lower[action];
        result.observed_upper[action] = observed_frequency.upper[action];
        if (observed > 0u)
        {
            result.baseline_absolute_frequency_gap[action] =
                fabs(result.baseline_predicted[action] - empirical);
            result.candidate_absolute_frequency_gap[action] =
                fabs(result.candidate_predicted[action] - empirical);
        }
        if (!pe_finite_double(result.baseline_predicted[action]) ||
            !pe_finite_double(result.candidate_predicted[action]) ||
            !pe_finite_double(result.observed_mean[action]) ||
            !pe_finite_double(result.observed_lower[action]) ||
            !pe_finite_double(result.observed_upper[action]) ||
            !pe_finite_double(result.baseline_absolute_frequency_gap[action]) ||
            !pe_finite_double(result.candidate_absolute_frequency_gap[action]))
            return PE_POPULATION_MODEL_ERR_INVALID;
    }
    *out = result;
    return PE_POPULATION_MODEL_OK;
}
