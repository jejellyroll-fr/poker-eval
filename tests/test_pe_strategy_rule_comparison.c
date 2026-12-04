#include <poker_eval/solver/pe_strategy_rules.h>

#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

static void set_hash(char hash[PE_STRATEGY_CONTEXT_HASH_BYTES], unsigned id)
{
    (void)snprintf(hash, PE_STRATEGY_CONTEXT_HASH_BYTES,
                   "sha256:%064x", id);
}

static void make_context(pe_strategy_context_v1_t *context)
{
    memset(context, 0, sizeof(*context));
    context->version = PE_STRATEGY_CONTEXT_VERSION_1;
    context->game_id = 1u;
    context->variant_id = 1u;
    context->deck_card_count = 52u;
    context->street_id = 0u;
    context->acting_seat = 1u;
    context->seat_count = 6u;
    context->legal_action_count = 2u;
    set_hash(context->decision_context_hash, 1u);
    set_hash(context->canonical_game_hash, 2u);
    set_hash(context->game_tree_hash, 3u);
    set_hash(context->frozen_policy_hash, 4u);
    set_hash(context->ordered_history_hash, 5u);
    set_hash(context->seat_state_hash, 6u);
    set_hash(context->pot_commitments_stacks_hash, 7u);
    set_hash(context->rules_hash, 8u);
    set_hash(context->payoff_hash, 9u);
    set_hash(context->rake_hash, 10u);
    set_hash(context->antes_hash, 11u);
    set_hash(context->legal_actions_hash, 12u);
    set_hash(context->range_provenance_hash, 13u);
    set_hash(context->chance_provenance_hash, 14u);
}

int main(void)
{
    pe_strategy_context_v1_t context;
    pe_strategy_rule_candidate_v1_t simple_candidates[1] = {{0}};
    pe_strategy_rule_candidate_v1_t complex_candidates[1] = {{0}};
    pe_strategy_rule_result_v1_t simple_rules = {0};
    pe_strategy_rule_result_v1_t complex_rules = {0};
    pe_strategy_rule_evaluation_v1_t simple_eval = {0};
    pe_strategy_rule_evaluation_v1_t complex_eval = {0};
    pe_strategy_rule_comparison_input_v1_t input = {0};
    pe_strategy_rule_comparison_v1_t result;
    pe_strategy_rule_tradeoff_point_v1_t points[4] = {{0}};
    pe_strategy_retained_value_input_v1_t retained_input = {0};
    pe_strategy_retained_value_v1_t retained_value;
    uint8_t frontier[4] = {0};
    uint32_t objectives = 0u;

    make_context(&context);
    simple_candidates[0].qualifies = 1u;
    complex_candidates[0].qualifies = 1u;
    simple_rules.version = PE_STRATEGY_RULES_VERSION_1;
    simple_rules.mode = PE_STRATEGY_RULE_DOMINANT_ACTION;
    simple_rules.context = context;
    simple_rules.action_count = 2u;
    simple_rules.feature_dimensions = PE_HF_DIM_PAIRS;
    simple_rules.ev_kind = PE_STRATEGY_EV_CONDITIONAL_ACTION;
    simple_rules.candidate_count = 1u;
    simple_rules.candidate_capacity = 1u;
    simple_rules.candidates = simple_candidates;
    simple_rules.rows_expected = simple_rules.rows_read = 10u;
    simple_rules.complete = 1u;
    set_hash(simple_rules.ev_provenance_hash, 50u);
    complex_rules = simple_rules;
    complex_rules.candidates = complex_candidates;

    simple_eval.version = PE_STRATEGY_RULES_VERSION_1;
    simple_eval.action_count = 2u;
    simple_eval.rows_expected = simple_eval.rows_read = 10u;
    simple_eval.rows_covered = 5u;
    simple_eval.rows_abstained = 5u;
    simple_eval.rows_with_conditional_ev = 10u;
    simple_eval.total_reach_weight = 10.0;
    simple_eval.covered_reach_weight = 5.0;
    simple_eval.abstained_reach_weight = 5.0;
    simple_eval.conditional_ev_reach_weight = 5.0;
    simple_eval.conditional_ev_rule_rows = 5u;
    simple_eval.conditional_ev_rule_metrics_defined = 1u;
    simple_eval.conditional_ev_rule_reach_weight = 5.0;
    simple_eval.conditional_ev_rule_loss_weighted = 0.5;
    simple_eval.complete = 1u;
    complex_eval = simple_eval;

    input.version = PE_STRATEGY_RULES_VERSION_1;
    input.simpler_rules = &simple_rules;
    input.simpler_evaluation = &simple_eval;
    input.complexer_rules = &complex_rules;
    input.complexer_evaluation = &complex_eval;
    input.coverage_tolerance = 0.01;
    input.ev_loss_tolerance = 0.03;

    assert(pe_strategy_rules_compare_v1(&input, &result) ==
           PE_STRATEGY_RULE_OK);
    assert(result.matched_coverage && result.matched_complexity);
    assert(result.economic_metrics_defined && result.economic_equivalent);
    assert(result.simpler_economic_advantage == 0);
    assert(result.matched_tradeoff_comparable);

    complex_eval.conditional_ev_rule_loss_weighted = 0.9;
    assert(pe_strategy_rules_compare_v1(&input, &result) ==
           PE_STRATEGY_RULE_OK);
    assert(result.matched_tradeoff_comparable);
    assert(!result.economic_equivalent);
    assert(result.simpler_economic_advantage == 1);
    assert(fabs(result.complexer_minus_simpler_ev_loss - 0.08) < 1e-12);

    /* Denominators must be compared relatively even when reach is tiny. */
    simple_eval.total_reach_weight = 1e-12;
    simple_eval.covered_reach_weight = 0.5e-12;
    simple_eval.abstained_reach_weight = 0.5e-12;
    simple_eval.conditional_ev_reach_weight = 1e-12;
    simple_eval.conditional_ev_rule_reach_weight = 0.5e-12;
    simple_eval.conditional_ev_rule_loss_weighted = 0.05e-12;
    complex_eval = simple_eval;
    complex_eval.total_reach_weight = 5e-11;
    complex_eval.covered_reach_weight = 2.5e-11;
    complex_eval.abstained_reach_weight = 2.5e-11;
    complex_eval.conditional_ev_reach_weight = 5e-11;
    complex_eval.conditional_ev_rule_reach_weight = 2.5e-11;
    complex_eval.conditional_ev_rule_loss_weighted = 0.25e-11;
    assert(pe_strategy_rules_compare_v1(&input, &result) ==
           PE_STRATEGY_RULE_ERR_CONTEXT);

    simple_eval.total_reach_weight = 1.0;
    simple_eval.covered_reach_weight = 0.5;
    simple_eval.abstained_reach_weight = 0.5;
    complex_eval = simple_eval;
    simple_eval.conditional_ev_reach_weight = 1.0;
    complex_eval.conditional_ev_reach_weight = 1.0;
    simple_eval.conditional_ev_rule_reach_weight = 1e-12;
    complex_eval.conditional_ev_rule_reach_weight = 5e-11;
    simple_eval.conditional_ev_rule_loss_weighted = 0.5e-13;
    complex_eval.conditional_ev_rule_loss_weighted = 2.5e-12;
    assert(pe_strategy_rules_compare_v1(&input, &result) ==
           PE_STRATEGY_RULE_OK);
    assert(!result.economic_metrics_defined);
    assert(!result.matched_tradeoff_comparable);

    simple_eval.total_reach_weight = 10.0;
    simple_eval.covered_reach_weight = 5.0;
    simple_eval.abstained_reach_weight = 5.0;
    simple_eval.conditional_ev_reach_weight = 5.0;
    simple_eval.conditional_ev_rule_reach_weight = 5.0;
    simple_eval.conditional_ev_rule_loss_weighted = 0.5;
    complex_eval = simple_eval;
    complex_eval.covered_reach_weight = 4.0;
    complex_eval.abstained_reach_weight = 6.0;
    assert(pe_strategy_rules_compare_v1(&input, &result) ==
           PE_STRATEGY_RULE_OK);
    assert(!result.matched_coverage && !result.matched_tradeoff_comparable);

    complex_eval.covered_reach_weight = 5.0;
    complex_eval.abstained_reach_weight = 5.0;

    /* A rule set trained on 10 rows may be compared on a separate 3-row
       evaluation split, provided both candidates use that same split. */
    simple_eval.rows_expected = simple_eval.rows_read = 3u;
    simple_eval.rows_covered = 2u;
    simple_eval.rows_abstained = 1u;
    simple_eval.rows_positive_reach = 3u;
    simple_eval.rows_positive_reach_covered = 2u;
    simple_eval.rows_with_conditional_ev = 3u;
    simple_eval.total_reach_weight = 3.0;
    simple_eval.covered_reach_weight = 2.0;
    simple_eval.abstained_reach_weight = 1.0;
    simple_eval.conditional_ev_reach_weight = 3.0;
    simple_eval.conditional_ev_rule_rows = 2u;
    simple_eval.conditional_ev_rule_reach_weight = 2.0;
    simple_eval.conditional_ev_rule_loss_weighted = 0.2;
    complex_eval = simple_eval;
    assert(pe_strategy_rules_compare_v1(&input, &result) ==
           PE_STRATEGY_RULE_OK);
    assert(result.economic_metrics_defined && result.matched_tradeoff_comparable);
    assert(fabs(result.simpler_mean_conditional_ev_loss - 0.1) < 1e-12);

    complex_rules.context.acting_seat++;
    assert(pe_strategy_rules_compare_v1(&input, &result) ==
           PE_STRATEGY_RULE_ERR_CONTEXT);

    points[0].version = PE_STRATEGY_RULES_VERSION_1;
    points[0].rule_count = 2u;
    points[0].covered_reach_weight = 8.0;
    points[0].total_reach_weight = 10.0;
    points[0].conditional_ev_reach_weight = 5.0;
    points[0].conditional_ev_loss_per_reach = 0.10;
    points[0].conditional_ev_loss_defined = 1u;
    points[1] = points[0];
    points[1].rule_count = 1u;
    points[1].covered_reach_weight = 7.0;
    points[1].conditional_ev_loss_per_reach = 0.05;
    points[2] = points[0];
    points[2].rule_count = 3u;
    points[2].covered_reach_weight = 6.0;
    points[2].conditional_ev_loss_per_reach = 0.20;
    points[3] = points[0]; /* Equal points remain nondominated. */
    assert(pe_strategy_rules_pareto_front_v1(points, 4u, frontier,
                                              &objectives) ==
           PE_STRATEGY_RULE_OK);
    assert(objectives == (PE_STRATEGY_RULE_PARETO_COVERAGE |
                          PE_STRATEGY_RULE_PARETO_COMPLEXITY |
                          PE_STRATEGY_RULE_PARETO_CONDITIONAL_EV));
    assert(frontier[0] && frontier[1] && !frontier[2] && frontier[3]);

    /* Unequal EV reach makes the economic objective incomparable, so the
       function reports the explicit coverage/complexity-only frontier. */
    points[1].conditional_ev_reach_weight = 3.0;
    assert(pe_strategy_rules_pareto_front_v1(points, 4u, frontier,
                                              &objectives) ==
           PE_STRATEGY_RULE_OK);
    assert(objectives == (PE_STRATEGY_RULE_PARETO_COVERAGE |
                          PE_STRATEGY_RULE_PARETO_COMPLEXITY));
    assert(frontier[0] && frontier[1] && !frontier[2] && frontier[3]);
    points[3].total_reach_weight = 11.0;
    assert(pe_strategy_rules_pareto_front_v1(points, 4u, frontier,
                                              &objectives) ==
           PE_STRATEGY_RULE_ERR_CONTEXT);

    /* A 0.02336 BB gain over a 0 BB baseline retains 73% of a 0.032 BB
       reference improvement; the residual is 0.00864 BB. */
    retained_input.version = PE_STRATEGY_RULES_VERSION_1;
    retained_input.context = &context;
    retained_input.weight_kind = PE_STRATEGY_WEIGHT_REALIZATION_REACH;
    retained_input.scope = PE_STRATEGY_RETAINED_VALUE_ROOT_WEIGHTED;
    retained_input.uncertainty = PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_EXACT;
    memcpy(retained_input.source_policy_hash,
           context.frozen_policy_hash, sizeof(retained_input.source_policy_hash));
    set_hash(retained_input.weight_provenance_hash, 60u);
    set_hash(retained_input.conditional_ev_provenance_hash, 61u);
    set_hash(retained_input.common_support_hash, 62u);
    (void)snprintf(retained_input.weight_measure,
                   sizeof(retained_input.weight_measure), "root_realization_reach");
    (void)snprintf(retained_input.ev_units, sizeof(retained_input.ev_units), "bb");
    (void)snprintf(retained_input.baseline_name,
                   sizeof(retained_input.baseline_name), "always_check");
    (void)snprintf(retained_input.reference_name,
                   sizeof(retained_input.reference_name), "source_policy");
    retained_input.rows_expected = retained_input.rows_read = 2u;
    retained_input.rows_with_complete_ev = 2u;
    retained_input.rows_with_common_support = 2u;
    retained_input.total_reach_weight = 1.0;
    retained_input.common_support_reach_weight = 1.0;
    retained_input.baseline_value_weighted_sum = 0.0;
    retained_input.reference_value_weighted_sum = 0.032;
    retained_input.candidate_value_weighted_sum = 0.02336;
    retained_input.frozen_source_value_weighted_sum = 0.032;
    retained_input.local_best_action_value_weighted_sum = 0.032;
    retained_input.denominator_tolerance = 1e-6;
    assert(pe_strategy_retained_value_compute_v1(&retained_input,
                                                  &retained_value) ==
           PE_STRATEGY_RULE_OK);
    assert(retained_value.ratio_status ==
           PE_STRATEGY_RETAINED_VALUE_RATIO_DEFINED);
    assert(retained_value.baseline_relative_recovery_defined);
    assert(fabs(retained_value.baseline_relative_recovery - 0.73) < 1e-12);
    assert(fabs(retained_value.recovery_denominator - 0.032) < 1e-12);
    assert(fabs(retained_value.recovery_numerator - 0.02336) < 1e-12);
    assert(fabs(retained_value.residual_value_loss - 0.00864) < 1e-12);
    assert(fabs(retained_value.local_best_action_regret - 0.00864) < 1e-12);
    assert(retained_value.scope == PE_STRATEGY_RETAINED_VALUE_ROOT_WEIGHTED);
    assert(memcmp(&retained_value.context, &context, sizeof(context)) == 0);
    assert(strcmp(retained_value.ev_units, "bb") == 0);

    /* Additive utility offsets and positive unit changes preserve recovery. */
    retained_input.baseline_value_weighted_sum += 7.0;
    retained_input.reference_value_weighted_sum += 7.0;
    retained_input.candidate_value_weighted_sum += 7.0;
    retained_input.frozen_source_value_weighted_sum += 7.0;
    retained_input.local_best_action_value_weighted_sum += 7.0;
    assert(pe_strategy_retained_value_compute_v1(&retained_input,
                                                  &retained_value) ==
           PE_STRATEGY_RULE_OK);
    assert(fabs(retained_value.baseline_relative_recovery - 0.73) < 1e-12);
    retained_input.baseline_value_weighted_sum *= 100.0;
    retained_input.reference_value_weighted_sum *= 100.0;
    retained_input.candidate_value_weighted_sum *= 100.0;
    retained_input.frozen_source_value_weighted_sum *= 100.0;
    retained_input.local_best_action_value_weighted_sum *= 100.0;
    retained_input.denominator_tolerance *= 100.0;
    assert(pe_strategy_retained_value_compute_v1(&retained_input,
                                                  &retained_value) ==
           PE_STRATEGY_RULE_OK);
    assert(fabs(retained_value.baseline_relative_recovery - 0.73) < 1e-12);

    /* Observed recoveries are never clamped to [0, 1]. */
    retained_input.baseline_value_weighted_sum = 0.0;
    retained_input.reference_value_weighted_sum = 3.2;
    retained_input.candidate_value_weighted_sum = 4.0;
    retained_input.frozen_source_value_weighted_sum = 3.2;
    retained_input.local_best_action_value_weighted_sum = 4.0;
    assert(pe_strategy_retained_value_compute_v1(&retained_input,
                                                  &retained_value) ==
           PE_STRATEGY_RULE_OK);
    assert(retained_value.baseline_relative_recovery == 1.25);
    assert(fabs(retained_value.residual_value_loss + 0.8) < 1e-12);
    retained_input.candidate_value_weighted_sum = -1.0;
    retained_input.local_best_action_value_weighted_sum = 0.0;
    assert(pe_strategy_retained_value_compute_v1(&retained_input,
                                                  &retained_value) ==
           PE_STRATEGY_RULE_OK);
    assert(fabs(retained_value.baseline_relative_recovery + 0.3125) < 1e-12);

    retained_input.reference_value_weighted_sum = 0.00001;
    retained_input.candidate_value_weighted_sum = 0.000005;
    retained_input.local_best_action_value_weighted_sum = 0.00001;
    retained_input.denominator_tolerance = 0.001;
    assert(pe_strategy_retained_value_compute_v1(&retained_input,
                                                  &retained_value) ==
           PE_STRATEGY_RULE_OK);
    assert(retained_value.ratio_status ==
           PE_STRATEGY_RETAINED_VALUE_NO_REFERENCE_IMPROVEMENT);
    assert(!retained_value.baseline_relative_recovery_defined);
    retained_input.reference_value_weighted_sum = -0.02;
    assert(pe_strategy_retained_value_compute_v1(&retained_input,
                                                  &retained_value) ==
           PE_STRATEGY_RULE_OK);
    assert(retained_value.ratio_status ==
           PE_STRATEGY_RETAINED_VALUE_NO_REFERENCE_IMPROVEMENT);

    /* Unknown uncertainty never turns a point denominator into a claim. */
    retained_input.reference_value_weighted_sum = 0.032;
    retained_input.candidate_value_weighted_sum = 0.02336;
    retained_input.local_best_action_value_weighted_sum = 0.032;
    retained_input.denominator_tolerance = 1e-6;
    retained_input.uncertainty =
        PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_UNKNOWN;
    assert(pe_strategy_retained_value_compute_v1(&retained_input,
                                                  &retained_value) ==
           PE_STRATEGY_RULE_OK);
    assert(retained_value.ratio_status ==
           PE_STRATEGY_RETAINED_VALUE_RATIO_INCONCLUSIVE);
    assert(!retained_value.baseline_relative_recovery_defined);

    /* Without paired covariance, summed standard errors bound the denominator. */
    retained_input.uncertainty =
        PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_ESTIMATED;
    retained_input.uncertainty_multiplier = 1.96;
    retained_input.baseline_standard_error = 0.01;
    retained_input.reference_standard_error = 0.01;
    retained_input.candidate_standard_error = 0.01;
    retained_input.paired_covariance_defined = 0u;
    assert(pe_strategy_retained_value_compute_v1(&retained_input,
                                                  &retained_value) ==
           PE_STRATEGY_RULE_OK);
    assert(retained_value.ratio_status ==
           PE_STRATEGY_RETAINED_VALUE_RATIO_INCONCLUSIVE);
    retained_input.paired_covariance_defined = 1u;
    retained_input.baseline_reference_covariance = 0.000099;
    retained_input.candidate_baseline_covariance = 0.000099;
    assert(pe_strategy_retained_value_compute_v1(&retained_input,
                                                  &retained_value) ==
           PE_STRATEGY_RULE_OK);
    assert(retained_value.ratio_status ==
           PE_STRATEGY_RETAINED_VALUE_RATIO_DEFINED);

    /* A fixed absolute epsilon must not legitimize impossible small covariance. */
    retained_input.baseline_standard_error = 1e-7;
    retained_input.reference_standard_error = 1e-7;
    retained_input.candidate_standard_error = 1e-7;
    retained_input.baseline_reference_covariance = 1e-13;
    retained_input.candidate_baseline_covariance = 1e-13;
    assert(pe_strategy_retained_value_compute_v1(&retained_input,
                                                  &retained_value) ==
           PE_STRATEGY_RULE_ERR_INVALID_INPUT);

    /* Unit fallback and mismatched source-policy identity cannot certify value. */
    retained_input.weight_kind = PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED;
    assert(pe_strategy_retained_value_compute_v1(&retained_input,
                                                  &retained_value) ==
           PE_STRATEGY_RULE_ERR_INVALID_INPUT);
    retained_input.weight_kind = PE_STRATEGY_WEIGHT_REALIZATION_REACH;
    set_hash(retained_input.source_policy_hash, 99u);
    assert(pe_strategy_retained_value_compute_v1(&retained_input,
                                                  &retained_value) ==
           PE_STRATEGY_RULE_ERR_INVALID_INPUT);

    puts("test_pe_strategy_rule_comparison: OK");
    return 0;
}
