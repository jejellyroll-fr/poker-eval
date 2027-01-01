#include <poker_eval/solver/pe_strategy_rules.h>

#include <float.h>
#include <math.h>
#include <string.h>

static int close_enough(double left, double right)
{
    double scale = fmax(fabs(left), fabs(right));
    if (scale <= 0.0)
        return 1;
    return fabs(left - right) <= 1e-10 * scale;
}

static int valid_evaluation(const pe_strategy_rule_result_v1_t *rules,
                            const pe_strategy_rule_evaluation_v1_t *evaluation)
{
    return rules && evaluation &&
           rules->version == PE_STRATEGY_RULES_VERSION_1 &&
           evaluation->version == PE_STRATEGY_RULES_VERSION_1 &&
           rules->context.version == PE_STRATEGY_CONTEXT_VERSION_1 &&
           rules->action_count > 0u &&
           rules->action_count <= PE_HF_MAX_ACTIONS &&
           rules->action_count == rules->context.legal_action_count &&
           rules->candidate_count <= rules->candidate_capacity &&
           (rules->candidate_count == 0u || rules->candidates != NULL) &&
           rules->complete && !rules->budget_exhausted && evaluation->complete &&
           evaluation->action_count == rules->action_count &&
           evaluation->rows_read == evaluation->rows_expected &&
           evaluation->rows_covered <= evaluation->rows_read &&
           evaluation->rows_abstained ==
               evaluation->rows_read - evaluation->rows_covered &&
           evaluation->rows_positive_reach <= evaluation->rows_read &&
           evaluation->rows_positive_reach_covered <=
               evaluation->rows_positive_reach &&
           evaluation->rows_with_conditional_ev <= evaluation->rows_read &&
           isfinite(evaluation->total_reach_weight) &&
           evaluation->total_reach_weight > 0.0 &&
           isfinite(evaluation->covered_reach_weight) &&
           evaluation->covered_reach_weight >= 0.0 &&
           evaluation->covered_reach_weight <=
               evaluation->total_reach_weight + 1e-10 &&
           isfinite(evaluation->abstained_reach_weight) &&
           evaluation->abstained_reach_weight >= 0.0 &&
           close_enough(evaluation->covered_reach_weight +
                            evaluation->abstained_reach_weight,
                        evaluation->total_reach_weight) &&
           isfinite(evaluation->conditional_ev_reach_weight) &&
           evaluation->conditional_ev_reach_weight >= 0.0 &&
           evaluation->conditional_ev_reach_weight <=
               evaluation->total_reach_weight + 1e-10 &&
           isfinite(evaluation->conditional_ev_rule_loss_weighted) &&
           isfinite(evaluation->conditional_ev_rule_reach_weight) &&
           evaluation->conditional_ev_rule_rows <= evaluation->rows_read &&
           evaluation->conditional_ev_rule_reach_weight >= 0.0 &&
           evaluation->conditional_ev_rule_reach_weight <=
               evaluation->conditional_ev_reach_weight + 1e-10 &&
           (!evaluation->conditional_ev_rule_metrics_defined ||
            (rules->ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION &&
             evaluation->conditional_ev_rule_rows > 0u &&
             evaluation->conditional_ev_rule_reach_weight > 0.0 &&
             evaluation->conditional_ev_rule_loss_weighted >= -1e-10));
}

static uint64_t count_qualifying_rules(const pe_strategy_rule_result_v1_t *rules)
{
    uint64_t count = 0u;
    if (!rules->candidates && rules->candidate_count != 0u) return UINT64_MAX;
    for (size_t i = 0u; i < rules->candidate_count; ++i)
        if (rules->candidates[i].qualifies) ++count;
    return count;
}

pe_strategy_rule_status_v1_t pe_strategy_rules_compare_v1(
    const pe_strategy_rule_comparison_input_v1_t *input,
    pe_strategy_rule_comparison_v1_t *out_comparison)
{
    pe_strategy_rule_comparison_v1_t result;
    const pe_strategy_rule_result_v1_t *simple_rules;
    const pe_strategy_rule_result_v1_t *complex_rules;
    const pe_strategy_rule_evaluation_v1_t *simple_eval;
    const pe_strategy_rule_evaluation_v1_t *complex_eval;
    double simple_total_ev_reach;
    double complex_total_ev_reach;

    if (!input || !out_comparison || input->version != PE_STRATEGY_RULES_VERSION_1 ||
        !isfinite(input->coverage_tolerance) || input->coverage_tolerance < 0.0 ||
        !isfinite(input->ev_loss_tolerance) || input->ev_loss_tolerance < 0.0)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    simple_rules = input->simpler_rules;
    complex_rules = input->complexer_rules;
    simple_eval = input->simpler_evaluation;
    complex_eval = input->complexer_evaluation;
    if (!valid_evaluation(simple_rules, simple_eval) ||
        !valid_evaluation(complex_rules, complex_eval))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    if (pe_strategy_context_v1_compare(&simple_rules->context,
            &complex_rules->context, NULL) != PE_STRATEGY_CONTEXT_EXACT_MATCH ||
        simple_rules->action_count != complex_rules->action_count ||
        simple_rules->feature_dimensions != complex_rules->feature_dimensions ||
        simple_rules->rows_expected != complex_rules->rows_expected ||
        simple_rules->rows_read != complex_rules->rows_read ||
        simple_rules->ev_kind != complex_rules->ev_kind ||
        strcmp(simple_rules->ev_provenance_hash,
               complex_rules->ev_provenance_hash) != 0 ||
        simple_eval->rows_expected != complex_eval->rows_expected ||
        simple_eval->rows_read != complex_eval->rows_read ||
        !close_enough(simple_eval->total_reach_weight,
                      complex_eval->total_reach_weight))
        return PE_STRATEGY_RULE_ERR_CONTEXT;

    memset(&result, 0, sizeof(result));
    result.version = PE_STRATEGY_RULES_VERSION_1;
    result.simpler_rule_count = count_qualifying_rules(simple_rules);
    result.complexer_rule_count = count_qualifying_rules(complex_rules);
    if (result.simpler_rule_count == UINT64_MAX ||
        result.complexer_rule_count == UINT64_MAX)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    result.simpler_coverage = simple_eval->covered_reach_weight /
                              simple_eval->total_reach_weight;
    result.complexer_coverage = complex_eval->covered_reach_weight /
                                complex_eval->total_reach_weight;
    result.coverage_difference = fabs(result.simpler_coverage -
                                      result.complexer_coverage);
    result.matched_coverage = result.coverage_difference <=
                              input->coverage_tolerance;
    result.matched_complexity = result.simpler_rule_count ==
                                result.complexer_rule_count;

    simple_total_ev_reach = simple_eval->conditional_ev_rule_reach_weight;
    complex_total_ev_reach = complex_eval->conditional_ev_rule_reach_weight;
    if (simple_eval->conditional_ev_rule_metrics_defined &&
        complex_eval->conditional_ev_rule_metrics_defined &&
        simple_total_ev_reach > 0.0 && complex_total_ev_reach > 0.0 &&
        close_enough(simple_total_ev_reach, complex_total_ev_reach))
    {
        result.economic_metrics_defined = 1u;
        result.simpler_mean_conditional_ev_loss =
            simple_eval->conditional_ev_rule_loss_weighted / simple_total_ev_reach;
        result.complexer_mean_conditional_ev_loss =
            complex_eval->conditional_ev_rule_loss_weighted / complex_total_ev_reach;
        result.complexer_minus_simpler_ev_loss =
            result.complexer_mean_conditional_ev_loss -
            result.simpler_mean_conditional_ev_loss;
        result.economic_equivalent =
            fabs(result.complexer_minus_simpler_ev_loss) <=
            input->ev_loss_tolerance;
        result.simpler_economic_advantage = result.economic_equivalent ? 0 :
            result.complexer_minus_simpler_ev_loss > 0.0 ? 1 : -1;
    }
    result.matched_tradeoff_comparable = result.matched_coverage &&
        result.matched_complexity && result.economic_metrics_defined;
    *out_comparison = result;
    return PE_STRATEGY_RULE_OK;
}

pe_strategy_rule_status_v1_t pe_strategy_rules_pareto_front_v1(
    const pe_strategy_rule_tradeoff_point_v1_t *points, size_t point_count,
    uint8_t *out_frontier, uint32_t *out_objectives)
{
    uint32_t objectives = PE_STRATEGY_RULE_PARETO_COVERAGE |
                          PE_STRATEGY_RULE_PARETO_COMPLEXITY;
    int common_ev_denominator = 1;

    if (!points || point_count == 0u || !out_frontier || !out_objectives)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    for (size_t i = 0u; i < point_count; ++i)
    {
        const pe_strategy_rule_tradeoff_point_v1_t *point = &points[i];
        if (point->version != PE_STRATEGY_RULES_VERSION_1 ||
            !isfinite(point->covered_reach_weight) ||
            !isfinite(point->total_reach_weight) ||
            point->total_reach_weight <= 0.0 ||
            point->covered_reach_weight < 0.0 ||
            point->covered_reach_weight > point->total_reach_weight + 1e-10 ||
            !isfinite(point->conditional_ev_reach_weight) ||
            point->conditional_ev_reach_weight < 0.0 ||
            point->conditional_ev_reach_weight > point->total_reach_weight + 1e-10 ||
            point->conditional_ev_loss_defined > 1u ||
            (point->conditional_ev_loss_defined &&
             (!isfinite(point->conditional_ev_loss_per_reach) ||
              point->conditional_ev_loss_per_reach < -1e-10 ||
              point->conditional_ev_reach_weight <= 0.0)))
            return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
        if (i > 0u &&
            !close_enough(point->total_reach_weight,
                          points[0].total_reach_weight))
            return PE_STRATEGY_RULE_ERR_CONTEXT;
        if (!point->conditional_ev_loss_defined ||
            point->conditional_ev_reach_weight <= 0.0 ||
            (i > 0u && !close_enough(point->conditional_ev_reach_weight,
                                     points[0].conditional_ev_reach_weight)))
            common_ev_denominator = 0;
    }
    if (common_ev_denominator)
        objectives |= PE_STRATEGY_RULE_PARETO_CONDITIONAL_EV;

    for (size_t i = 0u; i < point_count; ++i)
    {
        double coverage_i = points[i].covered_reach_weight /
                            points[i].total_reach_weight;
        int dominated = 0;
        for (size_t j = 0u; j < point_count && !dominated; ++j)
        {
            double coverage_j;
            int no_worse;
            int strictly_better;
            if (i == j) continue;
            coverage_j = points[j].covered_reach_weight /
                         points[j].total_reach_weight;
            no_worse = coverage_j >= coverage_i &&
                       points[j].rule_count <= points[i].rule_count;
            strictly_better = coverage_j > coverage_i ||
                              points[j].rule_count < points[i].rule_count;
            if (objectives & PE_STRATEGY_RULE_PARETO_CONDITIONAL_EV)
            {
                no_worse = no_worse &&
                    points[j].conditional_ev_loss_per_reach <=
                    points[i].conditional_ev_loss_per_reach;
                strictly_better = strictly_better ||
                    points[j].conditional_ev_loss_per_reach <
                    points[i].conditional_ev_loss_per_reach;
            }
            if (no_worse && strictly_better) dominated = 1;
        }
        out_frontier[i] = (uint8_t)!dominated;
    }
    *out_objectives = objectives;
    return PE_STRATEGY_RULE_OK;
}

static int retained_value_hash_is_valid(const char *hash)
{
    if (!hash || strnlen(hash, PE_STRATEGY_CONTEXT_HASH_BYTES) != 71u ||
        memcmp(hash, "sha256:", 7u) != 0)
        return 0;
    for (size_t i = 7u; i < 71u; ++i)
        if (!((hash[i] >= '0' && hash[i] <= '9') ||
              (hash[i] >= 'a' && hash[i] <= 'f') ||
              (hash[i] >= 'A' && hash[i] <= 'F')))
            return 0;
    return 1;
}

static int retained_value_hash_equal(const char *left, const char *right)
{
    if (!retained_value_hash_is_valid(left) ||
        !retained_value_hash_is_valid(right))
        return 0;
    for (size_t i = 0u; i < 71u; ++i)
    {
        char a = left[i], b = right[i];
        if (a >= 'A' && a <= 'F') a = (char)(a - 'A' + 'a');
        if (b >= 'A' && b <= 'F') b = (char)(b - 'A' + 'a');
        if (a != b) return 0;
    }
    return 1;
}

static size_t retained_value_text_length(const char *text, size_t capacity)
{
    size_t length = 0u;
    if (!text || capacity == 0u) return capacity;
    while (length < capacity && text[length]) ++length;
    return length;
}

static int retained_value_copy_text(char *dst, size_t capacity,
                                    const char *src)
{
    size_t length = retained_value_text_length(src, capacity);
    if (!dst || !src || capacity == 0u || length == 0u || length >= capacity)
        return -1;
    memcpy(dst, src, length + 1u);
    return 0;
}

static int retained_value_valid_weight_kind(pe_strategy_weight_kind_v1_t kind)
{
    return kind == PE_STRATEGY_WEIGHT_RANGE_PRIOR ||
           kind == PE_STRATEGY_WEIGHT_REALIZATION_REACH ||
           kind == PE_STRATEGY_WEIGHT_COUNTERFACTUAL_REACH;
}

static int retained_value_difference_variance(double left_error,
                                              double right_error,
                                              double covariance,
                                              double *out_variance)
{
    double left_variance = left_error * left_error;
    double right_variance = right_error * right_error;
    double covariance_limit = left_error * right_error;
    double variance_scale, variance, covariance_tolerance;

    if (!out_variance || !isfinite(left_variance) ||
        !isfinite(right_variance) || !isfinite(covariance_limit) ||
        !isfinite(covariance))
        return 0;

    covariance_tolerance = 16.0 * DBL_EPSILON * covariance_limit;
    if (fabs(covariance) - covariance_limit > covariance_tolerance)
        return 0;

    variance = left_variance + right_variance - 2.0 * covariance;
    variance_scale = left_variance + right_variance + 2.0 * fabs(covariance);
    if (!isfinite(variance) || !isfinite(variance_scale) ||
        variance < -16.0 * DBL_EPSILON * variance_scale)
        return 0;

    *out_variance = fmax(0.0, variance);
    return 1;
}

pe_strategy_rule_status_v1_t pe_strategy_retained_value_compute_v1(
    const pe_strategy_retained_value_input_v1_t *input,
    pe_strategy_retained_value_v1_t *out_value)
{
    pe_strategy_retained_value_v1_t result;
    double baseline, reference, candidate, source, best;
    double denominator, numerator;

    if (!out_value)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    memset(out_value, 0, sizeof(*out_value));
    memset(&result, 0, sizeof(result));
    if (!input || input->version != PE_STRATEGY_RULES_VERSION_1 ||
        !input->context ||
        !pe_strategy_context_v1_is_complete(input->context) ||
        !retained_value_valid_weight_kind(input->weight_kind) ||
        (input->scope != PE_STRATEGY_RETAINED_VALUE_ROOT_WEIGHTED &&
         input->scope != PE_STRATEGY_RETAINED_VALUE_DECISION_CONDITIONAL) ||
        (input->uncertainty != PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_EXACT &&
         input->uncertainty !=
             PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_ESTIMATED &&
         input->uncertainty !=
             PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_UNKNOWN) ||
        !retained_value_hash_equal(input->source_policy_hash,
                                   input->context->frozen_policy_hash) ||
        !retained_value_hash_is_valid(input->baseline_policy_hash) ||
        !retained_value_hash_is_valid(input->reference_policy_hash) ||
        !retained_value_hash_is_valid(input->candidate_policy_hash) ||
        !retained_value_hash_is_valid(input->weight_provenance_hash) ||
        !retained_value_hash_is_valid(input->conditional_ev_provenance_hash) ||
        !retained_value_hash_is_valid(input->common_support_hash) ||
        retained_value_text_length(input->weight_measure,
                                   sizeof(input->weight_measure)) == 0u ||
        retained_value_text_length(input->weight_measure,
                                   sizeof(input->weight_measure)) >=
            sizeof(input->weight_measure) ||
        retained_value_text_length(input->ev_units,
                                   sizeof(input->ev_units)) == 0u ||
        retained_value_text_length(input->ev_units,
                                   sizeof(input->ev_units)) >=
            sizeof(input->ev_units) ||
        retained_value_text_length(input->baseline_name,
                                   sizeof(input->baseline_name)) == 0u ||
        retained_value_text_length(input->baseline_name,
                                   sizeof(input->baseline_name)) >=
            sizeof(input->baseline_name) ||
        retained_value_text_length(input->reference_name,
                                   sizeof(input->reference_name)) == 0u ||
        retained_value_text_length(input->reference_name,
                                   sizeof(input->reference_name)) >=
            sizeof(input->reference_name) ||
        input->rows_expected == 0u || input->rows_read != input->rows_expected ||
        input->rows_with_complete_ev > input->rows_read ||
        input->rows_with_common_support == 0u ||
        input->rows_with_common_support > input->rows_with_complete_ev ||
        input->rows_with_zero_reach > input->rows_read ||
        input->rows_with_missing_policy > input->rows_read ||
        !isfinite(input->total_reach_weight) ||
        input->total_reach_weight <= 0.0 ||
        !isfinite(input->common_support_reach_weight) ||
        input->common_support_reach_weight <= 0.0 ||
        input->common_support_reach_weight > input->total_reach_weight + 1e-10 ||
        !isfinite(input->baseline_value_weighted_sum) ||
        !isfinite(input->reference_value_weighted_sum) ||
        !isfinite(input->candidate_value_weighted_sum) ||
        !isfinite(input->frozen_source_value_weighted_sum) ||
        !isfinite(input->local_best_action_value_weighted_sum) ||
        !isfinite(input->denominator_tolerance) ||
        input->denominator_tolerance < 0.0 ||
        input->paired_covariance_defined > 1u)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;

    if (input->uncertainty == PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_ESTIMATED)
    {
        if (!isfinite(input->uncertainty_multiplier) ||
            input->uncertainty_multiplier <= 0.0 ||
            !retained_value_hash_is_valid(input->uncertainty_provenance_hash) ||
            !isfinite(input->baseline_standard_error) ||
            input->baseline_standard_error < 0.0 ||
            !isfinite(input->reference_standard_error) ||
            input->reference_standard_error < 0.0 ||
            !isfinite(input->candidate_standard_error) ||
            input->candidate_standard_error < 0.0)
            return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
        if (input->paired_covariance_defined &&
            (!isfinite(input->baseline_reference_covariance) ||
             !isfinite(input->candidate_baseline_covariance)))
            return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    }
    else if (input->paired_covariance_defined)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;

    baseline = input->baseline_value_weighted_sum /
               input->common_support_reach_weight;
    reference = input->reference_value_weighted_sum /
                input->common_support_reach_weight;
    candidate = input->candidate_value_weighted_sum /
                input->common_support_reach_weight;
    source = input->frozen_source_value_weighted_sum /
             input->common_support_reach_weight;
    best = input->local_best_action_value_weighted_sum /
           input->common_support_reach_weight;
    if (!isfinite(baseline) || !isfinite(reference) || !isfinite(candidate) ||
        !isfinite(source) || !isfinite(best) ||
        best < candidate - 1e-10)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;

    result.version = PE_STRATEGY_RULES_VERSION_1;
    result.scope = input->scope;
    result.uncertainty = input->uncertainty;
    result.context = *input->context;
    memcpy(result.baseline_policy_hash, input->baseline_policy_hash,
           sizeof(result.baseline_policy_hash));
    memcpy(result.reference_policy_hash, input->reference_policy_hash,
           sizeof(result.reference_policy_hash));
    memcpy(result.candidate_policy_hash, input->candidate_policy_hash,
           sizeof(result.candidate_policy_hash));
    result.rows_expected = input->rows_expected;
    result.rows_read = input->rows_read;
    result.rows_with_complete_ev = input->rows_with_complete_ev;
    result.rows_with_common_support = input->rows_with_common_support;
    result.rows_with_zero_reach = input->rows_with_zero_reach;
    result.rows_with_missing_policy = input->rows_with_missing_policy;
    result.total_reach_weight = input->total_reach_weight;
    result.common_support_reach_weight = input->common_support_reach_weight;
    result.coverage_rate = input->common_support_reach_weight /
                           input->total_reach_weight;
    result.baseline_value = baseline;
    result.reference_value = reference;
    result.candidate_value = candidate;
    result.frozen_source_value = source;
    result.local_best_action_value = best;
    result.candidate_minus_source_value = candidate - source;
    result.local_best_action_regret = best - candidate;
    result.recovery_numerator = candidate - baseline;
    result.recovery_denominator = reference - baseline;
    result.residual_value_loss = reference - candidate;
    (void)retained_value_copy_text(result.weight_measure,
                                   sizeof(result.weight_measure),
                                   input->weight_measure);
    (void)retained_value_copy_text(result.ev_units, sizeof(result.ev_units),
                                   input->ev_units);
    (void)retained_value_copy_text(result.baseline_name,
                                   sizeof(result.baseline_name),
                                   input->baseline_name);
    (void)retained_value_copy_text(result.reference_name,
                                   sizeof(result.reference_name),
                                   input->reference_name);
    memcpy(result.source_policy_hash, input->source_policy_hash,
           sizeof(result.source_policy_hash));
    memcpy(result.weight_provenance_hash, input->weight_provenance_hash,
           sizeof(result.weight_provenance_hash));
    memcpy(result.conditional_ev_provenance_hash,
           input->conditional_ev_provenance_hash,
           sizeof(result.conditional_ev_provenance_hash));
    if (retained_value_hash_is_valid(input->uncertainty_provenance_hash))
        memcpy(result.uncertainty_provenance_hash,
               input->uncertainty_provenance_hash,
               sizeof(result.uncertainty_provenance_hash));
    memcpy(result.common_support_hash, input->common_support_hash,
           sizeof(result.common_support_hash));

    denominator = result.recovery_denominator;
    numerator = result.recovery_numerator;
    if (input->uncertainty == PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_EXACT)
    {
        result.denominator_uncertainty_bound = 0.0;
        result.numerator_uncertainty_bound = 0.0;
        result.ratio_status = denominator > input->denominator_tolerance
            ? PE_STRATEGY_RETAINED_VALUE_RATIO_DEFINED
            : PE_STRATEGY_RETAINED_VALUE_NO_REFERENCE_IMPROVEMENT;
    }
    else if (input->uncertainty ==
             PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_ESTIMATED)
    {
        double denominator_error;
        double numerator_error;
        if (input->paired_covariance_defined)
        {
            double denominator_variance, numerator_variance;
            if (!retained_value_difference_variance(
                    input->reference_standard_error,
                    input->baseline_standard_error,
                    input->baseline_reference_covariance,
                    &denominator_variance) ||
                !retained_value_difference_variance(
                    input->candidate_standard_error,
                    input->baseline_standard_error,
                    input->candidate_baseline_covariance,
                    &numerator_variance))
                return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
            denominator_error = sqrt(denominator_variance);
            numerator_error = sqrt(numerator_variance);
        }
        else
        {
            /* Without paired covariance, sum standard errors as a conservative bound. */
            denominator_error = input->reference_standard_error +
                                input->baseline_standard_error;
            numerator_error = input->candidate_standard_error +
                              input->baseline_standard_error;
        }
        result.denominator_uncertainty_bound =
            input->uncertainty_multiplier * denominator_error;
        result.numerator_uncertainty_bound =
            input->uncertainty_multiplier * numerator_error;
        if (!isfinite(result.denominator_uncertainty_bound) ||
            !isfinite(result.numerator_uncertainty_bound))
            return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
        if (denominator - result.denominator_uncertainty_bound >
            input->denominator_tolerance)
            result.ratio_status = PE_STRATEGY_RETAINED_VALUE_RATIO_DEFINED;
        else if (denominator + result.denominator_uncertainty_bound <=
                 input->denominator_tolerance)
            result.ratio_status =
                PE_STRATEGY_RETAINED_VALUE_NO_REFERENCE_IMPROVEMENT;
        else
            result.ratio_status =
                PE_STRATEGY_RETAINED_VALUE_RATIO_INCONCLUSIVE;
    }
    else
    {
        result.ratio_status = PE_STRATEGY_RETAINED_VALUE_RATIO_INCONCLUSIVE;
    }

    if (result.ratio_status == PE_STRATEGY_RETAINED_VALUE_RATIO_DEFINED)
    {
        if (!(denominator > 0.0) || !isfinite(numerator / denominator))
            return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
        result.baseline_relative_recovery = numerator / denominator;
        result.baseline_relative_recovery_defined = 1u;
    }
    *out_value = result;
    return PE_STRATEGY_RULE_OK;
}

typedef struct retained_value_stream_state_v1_t {
    const pe_strategy_retained_value_stream_options_v1_t *options;
    pe_strategy_retained_value_input_v1_t aggregate;
    double baseline_error_sum;
    double reference_error_sum;
    double candidate_error_sum;
    int uncertainty_complete;
    pe_strategy_rule_status_v1_t status;
} retained_value_stream_state_v1_t;

static int retained_value_policy_value(
    const double *probabilities, uint32_t action_count,
    const double *conditional_action_ev, double *out_value,
    double *out_error_bound, const double *action_ev_standard_error)
{
    double probability_sum = 0.0;
    double value = 0.0;
    double error_bound = 0.0;

    if (!probabilities || !conditional_action_ev || !out_value ||
        !out_error_bound || action_count == 0u ||
        action_count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS)
        return -1;
    for (uint32_t action = 0u; action < action_count; ++action)
    {
        double probability = probabilities[action];
        double ev = conditional_action_ev[action];
        if (!isfinite(probability) || probability < 0.0 || probability > 1.0 ||
            !isfinite(ev))
            return -1;
        probability_sum += probability;
        value += probability * ev;
        if (action_ev_standard_error)
        {
            double standard_error = action_ev_standard_error[action];
            if (!isfinite(standard_error) || standard_error < 0.0)
                return -1;
            error_bound += probability * standard_error;
        }
    }
    if (!isfinite(probability_sum) || fabs(probability_sum - 1.0) > 1e-6 ||
        !isfinite(value) || !isfinite(error_bound))
        return -1;
    *out_value = value;
    *out_error_bound = error_bound;
    return 0;
}

static int retained_value_stream_consume_v1(
    void *user_data, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions,
    pe_strategy_hand_mapping_v1_t hand_mapping,
    pe_strategy_weight_kind_v1_t weight_kind,
    pe_strategy_ev_kind_v1_t ev_kind,
    const pe_strategy_analysis_row_v1_t *rows, size_t row_count)
{
    retained_value_stream_state_v1_t *state = user_data;
    const pe_strategy_retained_value_stream_options_v1_t *options;
    if (!state || !state->options || !context || !actions || !rows ||
        row_count == 0u)
        return -1;
    options = state->options;
    if (hand_mapping != options->source->hand_mapping ||
        weight_kind != options->source->weight_kind ||
        ev_kind != PE_STRATEGY_EV_CONDITIONAL_ACTION ||
        pe_strategy_context_v1_compare(context, options->source->context,
                                       NULL) != PE_STRATEGY_CONTEXT_EXACT_MATCH)
    {
        state->status = PE_STRATEGY_RULE_ERR_CONTEXT;
        return -1;
    }

    for (size_t row_index = 0u; row_index < row_count; ++row_index)
    {
        const pe_strategy_analysis_row_v1_t *row = &rows[row_index];
        double baseline_probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0.0};
        double reference_probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0.0};
        double candidate_probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0.0};
        double baseline_value, reference_value, candidate_value, source_value;
        double best_value, unused_error;
        int baseline_status, reference_status = 0, candidate_status;

        ++state->aggregate.rows_read;
        if (row->reach_weight <= 0.0)
            ++state->aggregate.rows_with_zero_reach;
        state->aggregate.total_reach_weight += row->reach_weight;
        if (!isfinite(state->aggregate.total_reach_weight))
        {
            state->status = PE_STRATEGY_RULE_ERR_INVALID_INPUT;
            return -1;
        }
        if (!row->conditional_action_ev)
            continue;

        ++state->aggregate.rows_with_complete_ev;
        baseline_status = options->baseline_policy(
            options->policy_user_data, context, actions, row->hand_id,
            baseline_probabilities);
        candidate_status = options->candidate_policy(
            options->policy_user_data, context, actions, row->hand_id,
            candidate_probabilities);
        if (options->reference_policy)
            reference_status = options->reference_policy(
                options->policy_user_data, context, actions, row->hand_id,
                reference_probabilities);
        else
            memcpy(reference_probabilities, row->action_probabilities,
                   actions->count * sizeof(reference_probabilities[0]));

        if (baseline_status < 0 || baseline_status > 1 ||
            candidate_status < 0 || candidate_status > 1 ||
            reference_status < 0 || reference_status > 1)
        {
            state->status = PE_STRATEGY_RULE_ERR_INVALID_INPUT;
            return -1;
        }
        if (baseline_status == 1 || candidate_status == 1 ||
            reference_status == 1)
        {
            ++state->aggregate.rows_with_missing_policy;
            continue;
        }

        if (retained_value_policy_value(
                baseline_probabilities, actions->count,
                row->conditional_action_ev, &baseline_value, &unused_error,
                NULL) != 0 ||
            retained_value_policy_value(
                reference_probabilities, actions->count,
                row->conditional_action_ev, &reference_value, &unused_error,
                NULL) != 0 ||
            retained_value_policy_value(
                candidate_probabilities, actions->count,
                row->conditional_action_ev, &candidate_value, &unused_error,
                NULL) != 0)
        {
            state->status = PE_STRATEGY_RULE_ERR_INVALID_INPUT;
            return -1;
        }
        best_value = row->conditional_action_ev[0];
        source_value = 0.0;
        for (uint32_t action = 0u; action < actions->count; ++action)
        {
            if (row->conditional_action_ev[action] > best_value)
                best_value = row->conditional_action_ev[action];
            source_value += row->action_probabilities[action] *
                            row->conditional_action_ev[action];
        }
        if (!isfinite(source_value))
        {
            state->status = PE_STRATEGY_RULE_ERR_INVALID_INPUT;
            return -1;
        }

        state->aggregate.baseline_value_weighted_sum +=
            row->reach_weight * baseline_value;
        state->aggregate.reference_value_weighted_sum +=
            row->reach_weight * reference_value;
        state->aggregate.candidate_value_weighted_sum +=
            row->reach_weight * candidate_value;
        state->aggregate.frozen_source_value_weighted_sum +=
            row->reach_weight * source_value;
        state->aggregate.local_best_action_value_weighted_sum +=
            row->reach_weight * best_value;
        state->aggregate.common_support_reach_weight += row->reach_weight;
        ++state->aggregate.rows_with_common_support;
        if (!isfinite(state->aggregate.baseline_value_weighted_sum) ||
            !isfinite(state->aggregate.reference_value_weighted_sum) ||
            !isfinite(state->aggregate.candidate_value_weighted_sum) ||
            !isfinite(state->aggregate.frozen_source_value_weighted_sum) ||
            !isfinite(state->aggregate.local_best_action_value_weighted_sum) ||
            !isfinite(state->aggregate.common_support_reach_weight))
        {
            state->status = PE_STRATEGY_RULE_ERR_INVALID_INPUT;
            return -1;
        }

        if (options->uncertainty ==
            PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_ESTIMATED)
        {
            double baseline_error, reference_error, candidate_error;
            if (!row->action_ev_standard_error ||
                retained_value_policy_value(
                    baseline_probabilities, actions->count,
                    row->conditional_action_ev, &baseline_value,
                    &baseline_error, row->action_ev_standard_error) != 0 ||
                retained_value_policy_value(
                    reference_probabilities, actions->count,
                    row->conditional_action_ev, &reference_value,
                    &reference_error, row->action_ev_standard_error) != 0 ||
                retained_value_policy_value(
                    candidate_probabilities, actions->count,
                    row->conditional_action_ev, &candidate_value,
                    &candidate_error, row->action_ev_standard_error) != 0)
            {
                state->uncertainty_complete = 0;
            }
            else
            {
                state->baseline_error_sum += row->reach_weight * baseline_error;
                state->reference_error_sum += row->reach_weight * reference_error;
                state->candidate_error_sum += row->reach_weight * candidate_error;
                if (!isfinite(state->baseline_error_sum) ||
                    !isfinite(state->reference_error_sum) ||
                    !isfinite(state->candidate_error_sum))
                {
                    state->status = PE_STRATEGY_RULE_ERR_INVALID_INPUT;
                    return -1;
                }
            }
        }
    }
    return 0;
}

pe_strategy_rule_status_v1_t pe_strategy_retained_value_stream_v1(
    const pe_strategy_retained_value_stream_options_v1_t *options,
    pe_strategy_retained_value_v1_t *out_value)
{
    retained_value_stream_state_v1_t state;
    pe_strategy_analysis_coverage_v1_t coverage;
    pe_strategy_analysis_status_v1_t stream_status;

    if (!out_value)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    memset(out_value, 0, sizeof(*out_value));
    memset(&state, 0, sizeof(state));
    memset(&coverage, 0, sizeof(coverage));
    state.status = PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    state.uncertainty_complete = 1;

    if (!options || options->version != PE_STRATEGY_RULES_VERSION_1 ||
        !options->source || !options->source->context ||
        options->source->ev_kind !=
            PE_STRATEGY_EV_CONDITIONAL_ACTION ||
        options->source->weight_kind ==
            PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED ||
        options->scope < PE_STRATEGY_RETAINED_VALUE_ROOT_WEIGHTED ||
        options->scope > PE_STRATEGY_RETAINED_VALUE_DECISION_CONDITIONAL ||
        options->uncertainty < PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_EXACT ||
        options->uncertainty > PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_UNKNOWN ||
        !options->baseline_policy || !options->candidate_policy ||
        (!options->reference_policy &&
         !retained_value_hash_equal(options->reference_policy_hash,
                                    options->source->context->frozen_policy_hash)))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;

    state.options = options;
    state.aggregate.version = PE_STRATEGY_RULES_VERSION_1;
    state.aggregate.context = options->source->context;
    state.aggregate.weight_kind = options->source->weight_kind;
    state.aggregate.scope = options->scope;
    state.aggregate.uncertainty = options->uncertainty;
    memcpy(state.aggregate.source_policy_hash,
           options->source->context->frozen_policy_hash,
           sizeof(state.aggregate.source_policy_hash));
    memcpy(state.aggregate.baseline_policy_hash, options->baseline_policy_hash,
           sizeof(state.aggregate.baseline_policy_hash));
    memcpy(state.aggregate.reference_policy_hash, options->reference_policy_hash,
           sizeof(state.aggregate.reference_policy_hash));
    memcpy(state.aggregate.candidate_policy_hash, options->candidate_policy_hash,
           sizeof(state.aggregate.candidate_policy_hash));
    memcpy(state.aggregate.weight_provenance_hash,
           options->source->weight_provenance_hash,
           sizeof(state.aggregate.weight_provenance_hash));
    memcpy(state.aggregate.conditional_ev_provenance_hash,
           options->source->ev_provenance_hash,
           sizeof(state.aggregate.conditional_ev_provenance_hash));
    memcpy(state.aggregate.uncertainty_provenance_hash,
           options->source->uncertainty_provenance_hash,
           sizeof(state.aggregate.uncertainty_provenance_hash));
    memcpy(state.aggregate.common_support_hash, options->common_support_hash,
           sizeof(state.aggregate.common_support_hash));
    (void)retained_value_copy_text(state.aggregate.weight_measure,
                                   sizeof(state.aggregate.weight_measure),
                                   options->weight_measure);
    (void)retained_value_copy_text(state.aggregate.ev_units,
                                   sizeof(state.aggregate.ev_units),
                                   options->ev_units);
    (void)retained_value_copy_text(state.aggregate.baseline_name,
                                   sizeof(state.aggregate.baseline_name),
                                   options->baseline_name);
    (void)retained_value_copy_text(state.aggregate.reference_name,
                                   sizeof(state.aggregate.reference_name),
                                   options->reference_name);
    state.aggregate.rows_expected = options->source->row_count;
    state.aggregate.denominator_tolerance = options->denominator_tolerance;
    state.aggregate.uncertainty_multiplier = options->uncertainty_multiplier;

    stream_status = pe_strategy_analysis_stream_v1(
        options->source, retained_value_stream_consume_v1, &state, &coverage);
    if (stream_status != PE_STRATEGY_ANALYSIS_OK)
        return state.status == PE_STRATEGY_RULE_ERR_CONTEXT
            ? state.status : PE_STRATEGY_RULE_ERR_UNRESOLVED;
    state.aggregate.rows_read = coverage.rows_read;
    state.aggregate.rows_expected = coverage.rows_expected;
    state.aggregate.rows_with_complete_ev = coverage.rows_with_conditional_ev;
    state.aggregate.rows_with_zero_reach = coverage.rows_zero_reach;
    state.aggregate.total_reach_weight = coverage.reach_weight_sum;
    if (options->uncertainty ==
        PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_ESTIMATED)
    {
        if (!state.uncertainty_complete ||
            !retained_value_hash_is_valid(
                options->source->uncertainty_provenance_hash))
            state.aggregate.uncertainty =
                PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_UNKNOWN;
        else if (state.aggregate.common_support_reach_weight > 0.0)
        {
            state.aggregate.baseline_standard_error =
                state.baseline_error_sum /
                state.aggregate.common_support_reach_weight;
            state.aggregate.reference_standard_error =
                state.reference_error_sum /
                state.aggregate.common_support_reach_weight;
            state.aggregate.candidate_standard_error =
                state.candidate_error_sum /
                state.aggregate.common_support_reach_weight;
            if (!isfinite(state.aggregate.baseline_standard_error) ||
                !isfinite(state.aggregate.reference_standard_error) ||
                !isfinite(state.aggregate.candidate_standard_error))
                return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
        }
    }

    return pe_strategy_retained_value_compute_v1(&state.aggregate, out_value);
}
