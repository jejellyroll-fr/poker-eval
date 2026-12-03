#include <poker_eval/solver/pe_strategy_rules.h>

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
