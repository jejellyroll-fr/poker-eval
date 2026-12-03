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

    puts("test_pe_strategy_rule_comparison: OK");
    return 0;
}
