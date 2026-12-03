#include <poker_eval/solver/pe_strategy_rules.h>

#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

typedef struct fixture_t {
    pe_strategy_rule_row_v1_t rows[3];
    double probabilities[3][2];
    double conditional_evs[2][2];
    size_t order[3];
} fixture_t;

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

static int read_rows(void *user_data, uint64_t offset,
                     pe_strategy_rule_row_v1_t *rows, size_t capacity,
                     size_t *out_count)
{
    fixture_t *fixture = (fixture_t *)user_data;
    if (offset >= 3u || capacity == 0u)
        return 1;
    *out_count = 3u - (size_t)offset;
    if (*out_count > capacity)
        *out_count = capacity;
    for (size_t i = 0u; i < *out_count; ++i)
    {
        size_t index = fixture->order[(size_t)offset + i];
        rows[i] = fixture->rows[index];
        rows[i].action_probabilities = fixture->probabilities[index];
        rows[i].conditional_action_ev =
            index < 2u ? fixture->conditional_evs[index] : NULL;
    }
    return 0;
}

static void init_fixture(fixture_t *fixture)
{
    memset(fixture, 0, sizeof(*fixture));
    fixture->order[0] = 0u;
    fixture->order[1] = 1u;
    fixture->order[2] = 2u;
    fixture->rows[0].hand = ((mask_t)1u << 0u) | ((mask_t)1u << 13u) |
                            ((mask_t)1u << 26u) | ((mask_t)1u << 39u);
    fixture->rows[1].hand = ((mask_t)1u << 1u) | ((mask_t)1u << 14u) |
                            ((mask_t)1u << 27u) | ((mask_t)1u << 40u);
    fixture->rows[2].hand = ((mask_t)1u << 2u) | ((mask_t)1u << 15u) |
                            ((mask_t)1u << 28u) | ((mask_t)1u << 41u);
    fixture->rows[0].reach_weight = 1.0;
    fixture->rows[1].reach_weight = 1.0;
    fixture->rows[2].reach_weight = 0.0;
    fixture->rows[0].conditional_action_ev = fixture->conditional_evs[0];
    fixture->rows[1].conditional_action_ev = fixture->conditional_evs[1];
    fixture->conditional_evs[0][0] = 1.0;
    fixture->conditional_evs[0][1] = 1.0;
    fixture->conditional_evs[1][0] = 3.0;
    fixture->conditional_evs[1][1] = 6.0;
    for (size_t i = 0u; i < 3u; ++i)
    {
        fixture->probabilities[i][0] = 0.8;
        fixture->probabilities[i][1] = 0.2;
    }
}

static void test_position_threshold_preserves_fold_mass(
    const pe_strategy_context_v1_t *base_context,
    const fixture_t *base_fixture,
    const pe_strategy_rule_source_v1_t *base_source,
    const pe_strategy_rule_options_v1_t *base_options)
{
    const uint32_t positions[] = {0u, 5u}; /* early position and BTN */
    fixture_t fold_fixture = *base_fixture;
    pe_strategy_context_v1_t context;
    pe_strategy_rule_source_v1_t source = *base_source;
    pe_strategy_rule_options_v1_t options = *base_options;
    pe_strategy_rule_candidate_v1_t candidates[64];
    pe_strategy_rule_result_v1_t rules;
    pe_strategy_rule_evaluation_v1_t evaluation;

    /* In this synthetic legal-action vocabulary, index 1 is fold. */
    for (size_t row = 0u; row < 3u; ++row)
    {
        fold_fixture.probabilities[row][0] = 0.2;
        fold_fixture.probabilities[row][1] = 0.8;
    }
    options.mode = PE_STRATEGY_RULE_DOMINANT_ACTION;
    options.minimum_weighted_probability = 0.7;

    for (size_t i = 0u; i < sizeof(positions) / sizeof(positions[0]); ++i)
    {
        context = *base_context;
        context.acting_seat = positions[i];
        set_hash(context.decision_context_hash, 100u + positions[i]);
        source.context = &context;
        source.user_data = &fold_fixture;

        assert(pe_strategy_rules_extract_v1(&source, &options, candidates,
                                            64u, &rules) ==
               PE_STRATEGY_RULE_OK);
        assert(rules.complete);
        assert(fabs(rules.source_action_mass[1] - 1.6) < 1e-12);
        {
            int has_fold_rule = 0;
            for (size_t candidate = 0u; candidate < rules.candidate_count;
                 ++candidate)
                if (candidates[candidate].qualifies &&
                    candidates[candidate].dominant_action == 1)
                    has_fold_rule = 1;
            assert(has_fold_rule);
        }

        options.minimum_weighted_probability = 0.9;
        assert(pe_strategy_rules_extract_v1(&source, &options, candidates,
                                            64u, &rules) ==
               PE_STRATEGY_RULE_OK);
        assert(rules.complete);
        assert(fabs(rules.source_action_mass[1] - 1.6) < 1e-12);
        assert((rules.action_absence_reasons[1] &
                PE_STRATEGY_RULE_ABSENCE_THRESHOLD) != 0u);
        for (size_t candidate = 0u; candidate < rules.candidate_count;
             ++candidate)
            assert(!candidates[candidate].qualifies);
        assert(pe_strategy_rules_evaluate_source_v1(&source, &rules,
                                                    &evaluation) ==
               PE_STRATEGY_RULE_OK);
        assert(evaluation.complete && evaluation.rows_abstained == 3u);
        assert(evaluation.actions[1].recall_defined);
        assert(fabs(evaluation.actions[1].recall) < 1e-12);
        options.minimum_weighted_probability = 0.7;
    }
}

int main(void)
{
    pe_strategy_context_v1_t context, incompatible;
    fixture_t fixture;
    pe_strategy_rule_source_v1_t source;
    pe_strategy_rule_options_v1_t options;
    pe_strategy_rule_candidate_v1_t candidates[64];
    pe_strategy_rule_result_v1_t result;
    pe_strategy_rule_candidate_v1_t permuted_candidates[64];
    pe_strategy_rule_result_v1_t permuted_result;
    pe_strategy_rule_evaluation_v1_t evaluation;
    fixture_t permuted_fixture;
    pe_strategy_rule_source_v1_t permuted_source;
    pe_hf_board_t board;
    pe_hand_features_t features;
    double probabilities[2];
    int32_t action;
    size_t overlaps;
    uint8_t conflict;

    make_context(&context);
    init_fixture(&fixture);
    memset(&source, 0, sizeof(source));
    source.version = PE_STRATEGY_RULES_VERSION_1;
    source.context = &context;
    source.hand_card_count = 4u;
    source.action_count = 2u;
    source.feature_dimensions = PE_HF_DIM_PAIRS | PE_HF_DIM_SUITS |
                               PE_HF_DIM_CONNECTIVITY;
    source.ev_kind = PE_STRATEGY_EV_CONDITIONAL_ACTION;
    set_hash(source.ev_provenance_hash, 15u);
    source.row_count = 3u;
    source.batch_rows = 2u;
    source.read_batch = read_rows;
    source.user_data = &fixture;
    memset(&options, 0, sizeof(options));
    options.version = PE_STRATEGY_RULES_VERSION_1;
    options.max_criteria = 2u;
    options.max_rules = 16u;
    options.minimum_support_combos = 2u;
    options.minimum_support_weight = 1.0;
    options.minimum_weighted_probability = 0.7;
    options.minimum_dominant_combo_fraction = 0.75;
    options.minimum_probability_margin = 0.1;
    options.mode = PE_STRATEGY_RULE_DOMINANT_ACTION;

    assert(pe_strategy_rules_extract_v1(&source, &options, candidates, 64u,
                                        &result) == PE_STRATEGY_RULE_OK);
    assert(result.complete && result.rows_read == 3u);
    assert(fabs(result.source_action_mass[0] - 1.6) < 1e-12);
    assert(fabs(result.source_action_mass[1] - 0.4) < 1e-12);
    assert(result.candidate_count > 0u);
    assert(result.ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION);
    assert(strcmp(result.ev_provenance_hash, source.ev_provenance_hash) == 0);
    assert(result.rows_with_conditional_ev == 2u);
    assert(fabs(result.conditional_ev_reach_weight - 2.0) < 1e-12);
    assert(candidates[0].support_combos == 3u);
    assert(candidates[0].positive_reach_combos == 2u);
    assert(candidates[0].conditional_ev_combos == 2u);
    assert(fabs(candidates[0].mean_conditional_action_ev[0] - 2.0) < 1e-12);
    assert(fabs(candidates[0].mean_conditional_action_ev[1] - 3.5) < 1e-12);
    assert(candidates[0].dominant_action == 0);

    assert(pe_strategy_rules_evaluate_source_v1(&source, &result,
                                                &evaluation) ==
           PE_STRATEGY_RULE_OK);
    assert(evaluation.complete && evaluation.rows_read == 3u);
    assert(evaluation.rows_covered == 3u);
    assert(evaluation.rows_abstained == 0u);
    assert(evaluation.rows_with_overlap == 3u);
    assert(fabs(evaluation.covered_reach_weight - 2.0) < 1e-12);
    assert(fabs(evaluation.abstained_reach_weight) < 1e-12);
    assert(evaluation.total_variation_defined);
    assert(fabs(evaluation.covered_weighted_total_variation - 0.2) < 1e-12);
    assert(evaluation.actions[0].precision_defined);
    assert(evaluation.actions[0].recall_defined);
    assert(fabs(evaluation.actions[0].precision - 0.8) < 1e-12);
    assert(fabs(evaluation.actions[0].recall - 1.0) < 1e-12);
    assert(evaluation.actions[1].precision_defined == 0u);
    assert(evaluation.actions[1].recall_defined);
    assert(fabs(evaluation.actions[1].recall) < 1e-12);
    assert(fabs(evaluation.actions[1].omitted_source_mass - 0.4) < 1e-12);
    assert(evaluation.conditional_ev_rule_metrics_defined);
    assert(evaluation.conditional_ev_rule_rows == 2u);
    assert(fabs(evaluation.conditional_ev_rule_reach_weight - 2.0) < 1e-12);
    assert(fabs(evaluation.conditional_ev_rule_loss_weighted - 3.0) < 1e-12);
    assert(fabs(evaluation.conditional_ev_source_delta_weighted + 0.6) <
           1e-12);

    source.row_count = 4u; /* Reader deliberately has only three source rows. */
    assert(pe_strategy_rules_evaluate_source_v1(&source, &result,
                                                &evaluation) ==
           PE_STRATEGY_RULE_ERR_READ);
    assert(!evaluation.complete && evaluation.rows_read == 3u);
    source.row_count = 3u;

    /* Reordering the stream keeps candidate identities and metrics stable. */
    permuted_fixture = fixture;
    permuted_fixture.order[0] = 2u;
    permuted_fixture.order[1] = 1u;
    permuted_fixture.order[2] = 0u;
    permuted_source = source;
    permuted_source.user_data = &permuted_fixture;
    assert(pe_strategy_rules_extract_v1(&permuted_source, &options,
                                        permuted_candidates, 64u,
                                        &permuted_result) ==
           PE_STRATEGY_RULE_OK);
    assert(permuted_result.complete);
    assert(permuted_result.candidate_count == result.candidate_count);
    for (size_t i = 0u; i < result.candidate_count; ++i)
    {
        assert(permuted_candidates[i].predicate_dimensions ==
               candidates[i].predicate_dimensions);
        assert(permuted_candidates[i].predicate_key ==
               candidates[i].predicate_key);
        assert(permuted_candidates[i].support_combos ==
               candidates[i].support_combos);
        assert(fabs(permuted_candidates[i].support_weight -
                    candidates[i].support_weight) < 1e-12);
        for (uint32_t a = 0u; a < source.action_count; ++a)
            assert(fabs(permuted_candidates[i].mean_action_probability[a] -
                        candidates[i].mean_action_probability[a]) < 1e-12);
    }

    options.mode = PE_STRATEGY_RULE_MIXED_DISTRIBUTION;
    assert(pe_strategy_rules_extract_v1(&source, &options, candidates, 64u,
                                        &result) == PE_STRATEGY_RULE_OK);
    assert(pe_hf_board_prepare(0u, &board) == PE_SOLVER_OK);
    assert(pe_hand_features_compute(&board, fixture.rows[0].hand,
                                    &features) == PE_SOLVER_OK);
    assert(pe_strategy_rules_apply_v1(&result, &context, &features,
                                      probabilities, 2u, &action, &overlaps,
                                      &conflict) == PE_STRATEGY_RULE_OK);
    assert(action == -1);
    assert(fabs(probabilities[0] - 0.8) < 1e-12);
    assert(fabs(probabilities[1] - 0.2) < 1e-12);
    assert(pe_strategy_rules_evaluate_source_v1(&source, &result,
                                                &evaluation) ==
           PE_STRATEGY_RULE_OK);
    assert(evaluation.complete && evaluation.rows_covered == 3u);
    assert(fabs(evaluation.covered_weighted_total_variation) < 1e-12);
    options.mode = PE_STRATEGY_RULE_DOMINANT_ACTION;
    assert(pe_strategy_rules_extract_v1(&source, &options, candidates, 64u,
                                        &result) == PE_STRATEGY_RULE_OK);

    assert(pe_hf_board_prepare(0u, &board) == PE_SOLVER_OK);
    assert(pe_hand_features_compute(&board, fixture.rows[0].hand,
                                    &features) == PE_SOLVER_OK);
    assert(pe_strategy_rules_apply_v1(&result, &context, &features,
                                      probabilities, 2u, &action, &overlaps,
                                      &conflict) == PE_STRATEGY_RULE_OK);
    assert(action == 0);
    assert(overlaps > 0u);
    assert(!conflict);

    incompatible = context;
    incompatible.acting_seat++;
    assert(pe_strategy_rules_apply_v1(&result, &incompatible, &features,
                                      probabilities, 2u, &action, NULL,
                                      NULL) == PE_STRATEGY_RULE_ERR_CONTEXT);
    incompatible = context;
    set_hash(incompatible.ordered_history_hash, 99u);
    assert(pe_strategy_rules_apply_v1(&result, &incompatible, &features,
                                      probabilities, 2u, &action, NULL,
                                      NULL) == PE_STRATEGY_RULE_ERR_CONTEXT);

    options.minimum_weighted_probability = 0.9;
    assert(pe_strategy_rules_extract_v1(&source, &options, candidates, 64u,
                                        &result) == PE_STRATEGY_RULE_OK);
    assert(result.complete);
    assert(fabs(result.source_action_mass[0] - 1.6) < 1e-12);
    assert((result.action_absence_reasons[0] &
            PE_STRATEGY_RULE_ABSENCE_COMPLEXITY) != 0u);
    for (size_t i = 0u; i < result.candidate_count; ++i)
        assert(!candidates[i].qualifies);

    assert(pe_strategy_rules_evaluate_source_v1(&source, &result,
                                                &evaluation) ==
           PE_STRATEGY_RULE_OK);
    assert(evaluation.complete && evaluation.rows_covered == 0u);
    assert(evaluation.rows_abstained == 3u);
    assert(fabs(evaluation.total_reach_weight - 2.0) < 1e-12);
    assert(fabs(evaluation.abstained_reach_weight - 2.0) < 1e-12);
    assert(!evaluation.total_variation_defined);
    assert(evaluation.actions[0].recall_defined);
    assert(fabs(evaluation.actions[0].recall) < 1e-12);
    assert(!evaluation.conditional_ev_rule_metrics_defined);

    assert(pe_strategy_rules_extract_v1(&source, &options, candidates, 1u,
                                        &result) == PE_STRATEGY_RULE_ERR_BUDGET);
    assert(result.budget_exhausted);
    assert(!result.complete);

    test_position_threshold_preserves_fold_mass(&context, &fixture, &source,
                                                &options);

    puts("test_pe_strategy_rules: OK");
    return 0;
}
