#include <poker_eval/solver/pe_strategy_analysis.h>

#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

static void set_hash(char out[PE_STRATEGY_CONTEXT_HASH_BYTES], unsigned value)
{
    (void)snprintf(out, PE_STRATEGY_CONTEXT_HASH_BYTES,
                   "sha256:%064x", value);
}

static void make_context(pe_strategy_context_v1_t *context)
{
    memset(context, 0, sizeof(*context));
    context->version = PE_STRATEGY_CONTEXT_VERSION_1;
    context->game_id = 1u;
    context->variant_id = 2u;
    context->deck_card_count = 52u;
    context->street_id = 1u;
    context->acting_seat = 0u;
    context->seat_count = 2u;
    context->board_card_count = 3u;
    context->board_mask = UINT64_C(0x7);
    context->legal_action_count = 2u;
    set_hash(context->decision_context_hash, 13u);
    set_hash(context->canonical_game_hash, 14u);
    set_hash(context->game_tree_hash, 1u);
    set_hash(context->frozen_policy_hash, 2u);
    set_hash(context->ordered_history_hash, 3u);
    set_hash(context->seat_state_hash, 4u);
    set_hash(context->pot_commitments_stacks_hash, 5u);
    set_hash(context->rules_hash, 6u);
    set_hash(context->payoff_hash, 7u);
    set_hash(context->rake_hash, 8u);
    set_hash(context->antes_hash, 9u);
    set_hash(context->legal_actions_hash, 10u);
    set_hash(context->range_provenance_hash, 11u);
    set_hash(context->chance_provenance_hash, 12u);
}

typedef struct stream_fixture_t {
    pe_strategy_analysis_row_v1_t rows[3];
    size_t read_batches;
    size_t consumed_rows;
} stream_fixture_t;

static const double row0_probabilities[] = {0.8, 0.2};
static const double row1_probabilities[] = {0.5, 0.5};
static const double row2_probabilities[] = {0.1, 0.9};
static const double invalid_probabilities[] = {0.6, 0.6};
static const double row0_ev[] = {-2.0, 1.0};
static const double row2_ev[] = {0.0, 2.0};
static const double row0_stderr[] = {0.2, 0.2};

static int read_stream_batch(void *user_data, uint64_t offset,
                             pe_strategy_analysis_row_v1_t *rows,
                             size_t capacity, size_t *out_count)
{
    stream_fixture_t *fixture = (stream_fixture_t *)user_data;
    if (offset > 3u || capacity > 3u - (size_t)offset)
        return -1;
    ++fixture->read_batches;
    for (size_t i = 0u; i < capacity; ++i)
        rows[i] = fixture->rows[(size_t)offset + i];
    *out_count = capacity;
    return 0;
}

static int consume_stream_batch(
    void *user_data, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions,
    pe_strategy_hand_mapping_v1_t hand_mapping,
    pe_strategy_weight_kind_v1_t weight_kind,
    pe_strategy_ev_kind_v1_t ev_kind,
    const pe_strategy_analysis_row_v1_t *rows, size_t row_count)
{
    stream_fixture_t *fixture = (stream_fixture_t *)user_data;
    assert(pe_strategy_context_v1_is_complete(context));
    assert(actions->count == 2u);
    assert(strcmp(actions->descriptors[0], "call") == 0);
    assert(strcmp(actions->descriptors[1], "fold") == 0);
    assert(hand_mapping == PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK);
    assert(weight_kind == PE_STRATEGY_WEIGHT_REALIZATION_REACH);
    assert(ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION);
    for (size_t i = 0u; i < row_count; ++i)
    {
        assert(rows[i].action_probabilities != NULL);
        fixture->consumed_rows++;
    }
    return 0;
}

static void set_stream_fixture(stream_fixture_t *fixture)
{
    memset(fixture, 0, sizeof(*fixture));
    fixture->rows[0].ordinal = 0u;
    fixture->rows[0].hand_id = UINT64_C(0x18);
    fixture->rows[0].reach_weight = 0.25;
    fixture->rows[0].action_probabilities = row0_probabilities;
    fixture->rows[0].conditional_action_ev = row0_ev;
    fixture->rows[0].action_ev_standard_error = row0_stderr;
    fixture->rows[1].ordinal = 1u;
    fixture->rows[1].hand_id = UINT64_C(0x60);
    fixture->rows[1].reach_weight = 0.0;
    fixture->rows[1].action_probabilities = row1_probabilities;
    fixture->rows[2].ordinal = 2u;
    fixture->rows[2].hand_id = UINT64_C(0x180);
    fixture->rows[2].reach_weight = 0.75;
    fixture->rows[2].action_probabilities = row2_probabilities;
    fixture->rows[2].conditional_action_ev = row2_ev;
}

static void test_analysis_stream(void)
{
    pe_strategy_context_v1_t context;
    pe_strategy_action_vocabulary_t actions;
    pe_strategy_analysis_source_v1_t source;
    pe_strategy_analysis_coverage_v1_t coverage;
    pe_strategy_analysis_summary_v1_t summary;
    pe_strategy_analysis_accumulator_v1_t accumulator;
    stream_fixture_t fixture;
    const char *names[] = {"fold", "call"};

    make_context(&context);
    assert(pe_strategy_action_vocabulary_canonicalize(names, 2u,
                                                       &actions) ==
           PE_STRATEGY_ACTION_OK);
    set_stream_fixture(&fixture);
    memset(&source, 0, sizeof(source));
    source.version = PE_STRATEGY_ANALYSIS_VERSION_1;
    source.context = &context;
    source.actions = &actions;
    source.hand_mapping = PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK;
    source.hand_card_count = 2u;
    set_hash(source.hand_mapping_hash, 20u);
    source.weight_kind = PE_STRATEGY_WEIGHT_REALIZATION_REACH;
    set_hash(source.weight_provenance_hash, 21u);
    source.ev_kind = PE_STRATEGY_EV_CONDITIONAL_ACTION;
    set_hash(source.ev_provenance_hash, 22u);
    set_hash(source.uncertainty_provenance_hash, 23u);
    source.row_count = 3u;
    source.batch_rows = 2u;
    source.read_batch = read_stream_batch;
    source.user_data = &fixture;
    assert(pe_strategy_analysis_stream_v1(&source, consume_stream_batch,
                                          &fixture, &coverage) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert(fixture.read_batches == 2u && fixture.consumed_rows == 3u);
    assert(coverage.rows_expected == 3u && coverage.rows_read == 3u);
    assert(coverage.rows_positive_reach == 2u && coverage.rows_zero_reach == 1u);
    assert(coverage.rows_with_conditional_ev == 2u);
    assert(coverage.rows_with_ev_uncertainty == 1u);
    assert(coverage.conditional_ev_values == 4u);
    assert(coverage.reach_weight_sum > 0.999999 &&
           coverage.reach_weight_sum < 1.000001);
    assert(coverage.conditional_ev_weight_sum > 0.999999 &&
           coverage.conditional_ev_weight_sum < 1.000001);

    /* The reusable reducer keeps mixed-policy EV separate from frequency. */
    set_stream_fixture(&fixture);
    source.user_data = &fixture;
    assert(pe_strategy_analysis_summarize_v1(&source, &summary) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert(summary.action_count == 2u);
    assert(summary.action_probability_reach_mass[0] > 0.274999 &&
           summary.action_probability_reach_mass[0] < 0.275001);
    assert(summary.action_probability_reach_mass[1] > 0.724999 &&
           summary.action_probability_reach_mass[1] < 0.725001);
    assert(summary.action_ev_reach_weighted_sum[0] > -0.500001 &&
           summary.action_ev_reach_weighted_sum[0] < -0.499999);
    assert(summary.action_ev_reach_weighted_sum[1] > 1.749999 &&
           summary.action_ev_reach_weighted_sum[1] < 1.750001);
    assert(summary.policy_value_reach_weighted_sum > 0.999999 &&
           summary.policy_value_reach_weighted_sum < 1.000001);
    assert(summary.best_action_value_reach_weighted_sum > 1.749999 &&
           summary.best_action_value_reach_weighted_sum < 1.750001);
    assert(summary.regret_reach_weighted_sum > 0.749999 &&
           summary.regret_reach_weighted_sum < 0.750001);
    assert(summary.complete_ev_reach_weight > 0.999999 &&
           summary.complete_ev_reach_weight < 1.000001);

    /* Push batches use the same fixed-size reducer without retaining rows. */
    set_stream_fixture(&fixture);
    assert(pe_strategy_analysis_summary_init_v1(
               &accumulator, actions.count, 3u) == PE_STRATEGY_ANALYSIS_OK);
    assert(pe_strategy_analysis_summary_finish_v1(&accumulator, &summary) ==
           PE_STRATEGY_ANALYSIS_ERR_READ);
    assert(pe_strategy_analysis_summary_consume_batch_v1(
               &accumulator, &context, &actions,
               PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK,
               PE_STRATEGY_WEIGHT_REALIZATION_REACH,
               PE_STRATEGY_EV_CONDITIONAL_ACTION, fixture.rows, 2u) == 0);
    assert(accumulator.summary.coverage.rows_read == 2u);
    assert(pe_strategy_analysis_summary_finish_v1(&accumulator, &summary) ==
           PE_STRATEGY_ANALYSIS_ERR_READ);
    assert(pe_strategy_analysis_summary_consume_batch_v1(
               &accumulator, &context, &actions,
               PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK,
               PE_STRATEGY_WEIGHT_REALIZATION_REACH,
               PE_STRATEGY_EV_CONDITIONAL_ACTION, &fixture.rows[2], 1u) == 0);
    assert(pe_strategy_analysis_summary_finish_v1(&accumulator, &summary) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert(summary.coverage.rows_expected == 3u &&
           summary.coverage.rows_read == 3u);
    assert(summary.action_probability_reach_mass[0] > 0.274999 &&
           summary.action_probability_reach_mass[0] < 0.275001);
    assert(summary.regret_reach_weighted_sum > 0.749999 &&
           summary.regret_reach_weighted_sum < 0.750001);

    /* Positive-reach rows without EV remain in frequency, not EV coverage. */
    set_stream_fixture(&fixture);
    fixture.rows[1].reach_weight = 0.5;
    fixture.rows[2].reach_weight = 0.25;
    source.user_data = &fixture;
    assert(pe_strategy_analysis_summarize_v1(&source, &summary) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert(summary.coverage.reach_weight_sum > 0.999999 &&
           summary.coverage.reach_weight_sum < 1.000001);
    assert(summary.complete_ev_reach_weight > 0.499999 &&
           summary.complete_ev_reach_weight < 0.500001);
    assert(summary.regret_reach_weighted_sum > 0.649999 &&
           summary.regret_reach_weighted_sum < 0.650001);

    /* A PLO-sized concrete hand uses the same bounded stream contract. */
    make_context(&context);
    context.variant_id = 4u;
    set_stream_fixture(&fixture);
    fixture.rows[0].hand_id = UINT64_C(0x78);
    fixture.rows[1].hand_id = UINT64_C(0x780);
    fixture.rows[2].hand_id = UINT64_C(0x7800);
    source.context = &context;
    source.hand_card_count = 4u;
    source.user_data = &fixture;
    assert(pe_strategy_analysis_stream_v1(&source, consume_stream_batch,
                                          &fixture, &coverage) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert(coverage.rows_read == 3u && coverage.rows_zero_reach == 1u);

    /* PLO5 and PLO6 rows remain concrete and bounded by the same batches. */
    for (uint32_t hand_card_count = 5u; hand_card_count <= 6u;
         ++hand_card_count)
    {
        make_context(&context);
        context.variant_id = hand_card_count;
        source.context = &context;
        source.hand_card_count = hand_card_count;
        set_stream_fixture(&fixture);
        if (hand_card_count == 5u)
        {
            fixture.rows[0].hand_id = UINT64_C(0x1f0);
            fixture.rows[1].hand_id = UINT64_C(0x3e00);
            fixture.rows[2].hand_id = UINT64_C(0x7c000);
        }
        else
        {
            fixture.rows[0].hand_id = UINT64_C(0x3f0);
            fixture.rows[1].hand_id = UINT64_C(0x7e000);
            fixture.rows[2].hand_id = UINT64_C(0xfc00000);
        }
        source.user_data = &fixture;
        assert(pe_strategy_analysis_stream_v1(&source, consume_stream_batch,
                                              &fixture, &coverage) ==
               PE_STRATEGY_ANALYSIS_OK);
        assert(coverage.rows_read == 3u && coverage.rows_zero_reach == 1u);
    }

    make_context(&context);
    source.context = &context;
    source.hand_card_count = 2u;
    set_stream_fixture(&fixture);
    source.user_data = &fixture;
    fixture.rows[1].action_probabilities = invalid_probabilities;
    assert(pe_strategy_analysis_stream_v1(&source, consume_stream_batch,
                                          &fixture, &coverage) ==
           PE_STRATEGY_ANALYSIS_ERR_INVALID_ROW);
    assert(coverage.rows_read == 1u);

    set_stream_fixture(&fixture);
    source.user_data = &fixture;
    fixture.rows[0].hand_id |= context.board_mask;
    assert(pe_strategy_analysis_stream_v1(&source, consume_stream_batch,
                                          &fixture, &coverage) ==
           PE_STRATEGY_ANALYSIS_ERR_INVALID_ROW);

    set_stream_fixture(&fixture);
    source.user_data = &fixture;
    source.weight_provenance_hash[0] = '\0';
    assert(pe_strategy_analysis_stream_v1(&source, consume_stream_batch,
                                          &fixture, &coverage) ==
           PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE);
}

static void test_decision_score(void)
{
    pe_strategy_decision_score_v1_t score;
    const double equal_ev[] = {4.0, 4.0};
    const double different_ev[] = {4.0, 2.0};
    const double near_ev[] = {4.0, 3.8};
    const double exact_stderr[] = {0.0, 0.0};
    const double near_stderr[] = {0.1, 0.1};
    const double equal_stderr[] = {0.1, 0.1};

    assert(pe_strategy_decision_score_v1(equal_ev, exact_stderr, 2u, 1u,
                                         0.05, 1.96, &score) ==
           PE_STRATEGY_DECISION_SCORE_OK);
    assert(score.classification == PE_STRATEGY_DECISION_WITHIN_TOLERANCE);
    assert(score.selected_action == 1u && score.best_action == 0u);
    assert(score.uncertainty_available == 1u);
    assert(score.estimated_ev_loss == 0.0 && score.uncertainty == 0.0);

    /* Array position must not hide a potentially better competing action. */
    assert(pe_strategy_decision_score_v1(equal_ev, equal_stderr, 2u, 0u,
                                         0.05, 1.96, &score) ==
           PE_STRATEGY_DECISION_SCORE_OK);
    assert(score.classification == PE_STRATEGY_DECISION_UNCERTAIN);
    assert(score.loss_lower_bound == 0.0);
    assert(score.loss_upper_bound > 0.05);
    assert(pe_strategy_decision_score_v1(equal_ev, equal_stderr, 2u, 1u,
                                         0.05, 1.96, &score) ==
           PE_STRATEGY_DECISION_SCORE_OK);
    assert(score.classification == PE_STRATEGY_DECISION_UNCERTAIN);
    assert(score.loss_lower_bound == 0.0);
    assert(score.loss_upper_bound > 0.05);

    assert(pe_strategy_decision_score_v1(different_ev, exact_stderr, 2u, 1u,
                                         0.25, 1.96, &score) ==
           PE_STRATEGY_DECISION_SCORE_OK);
    assert(score.classification == PE_STRATEGY_DECISION_MATERIALLY_WORSE);
    assert(score.estimated_ev_loss == 2.0);
    assert(score.loss_lower_bound == 2.0 && score.loss_upper_bound == 2.0);

    assert(pe_strategy_decision_score_v1(different_ev, NULL, 2u, 1u,
                                         0.25, 1.96, &score) ==
           PE_STRATEGY_DECISION_SCORE_OK);
    assert(score.classification == PE_STRATEGY_DECISION_UNCERTAIN);
    assert(score.uncertainty_available == 0u);

    assert(pe_strategy_decision_score_v1(near_ev, near_stderr, 2u, 1u,
                                         0.25, 1.96, &score) ==
           PE_STRATEGY_DECISION_SCORE_OK);
    assert(score.classification == PE_STRATEGY_DECISION_UNCERTAIN);
    assert(score.loss_lower_bound < 0.25 && score.loss_upper_bound > 0.25);

    assert(pe_strategy_decision_score_v1(NULL, NULL, 2u, 1u,
                                         0.25, 1.96, &score) ==
           PE_STRATEGY_DECISION_SCORE_OK);
    assert(score.classification == PE_STRATEGY_DECISION_EV_UNAVAILABLE);
    assert(pe_strategy_decision_score_v1(equal_ev, NULL, 2u, 2u,
                                         0.25, 1.96, &score) ==
           PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT);
}

static void test_mixed_decision_score_normalizes_accepted_probabilities(void)
{
    pe_strategy_mixed_decision_score_v1_t score;
    const double probabilities[] = {0.7, 0.2999995};
    const double equal_ev[] = {100.0, 100.0};
    const double exact_stderr[] = {0.0, 0.0};
    const double uneven_stderr[] = {0.0, 0.1};
    const double probability_sum = 0.7 + 0.2999995;
    const double normalized_second_probability = 0.2999995 / probability_sum;
    const double expected_upper_loss = 1.96 * 0.1 *
                                       (1.0 + normalized_second_probability);

    assert(pe_strategy_mixed_decision_score_v1(
               probabilities, equal_ev, exact_stderr, 2u, 1e-6, 1.96,
               &score) == PE_STRATEGY_DECISION_SCORE_OK);
    assert(score.classification == PE_STRATEGY_DECISION_WITHIN_TOLERANCE);
    assert(score.expected_policy_ev > 99.999999999 &&
           score.expected_policy_ev < 100.000000001);
    assert(score.estimated_ev_loss < 1e-12);
    assert(score.loss_lower_bound < 1e-12 && score.loss_upper_bound < 1e-12);

    assert(pe_strategy_mixed_decision_score_v1(
               probabilities, equal_ev, uneven_stderr, 2u, 1e-6, 1.96,
               &score) == PE_STRATEGY_DECISION_SCORE_OK);
    assert(score.expected_policy_ev > 99.999999999 &&
           score.expected_policy_ev < 100.000000001);
    assert(fabs(score.loss_upper_bound - expected_upper_loss) < 1e-12);
}

static pe_strategy_analysis_eligibility_input_v1_t eligibility_fixture(
    const pe_strategy_context_v1_t *context)
{
    pe_strategy_analysis_eligibility_input_v1_t input;
    memset(&input, 0, sizeof(input));
    input.version = PE_STRATEGY_ANALYSIS_ELIGIBILITY_VERSION_1;
    input.context = context;
    input.hand_mapping = PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK;
    input.weight_kind = PE_STRATEGY_WEIGHT_REALIZATION_REACH;
    input.ev_kind = PE_STRATEGY_EV_CONDITIONAL_ACTION;
    input.actions_canonical = 1u;
    input.context_artifacts_verified = 1u;
    input.action_mapping_supported = 1u;
    input.ev_units_present = 1u;
    input.ev_provenance_verified = 1u;
    input.rows_expected = 2u;
    input.rows_read = 2u;
    input.rows_positive_reach = 2u;
    input.rows_with_conditional_ev = 2u;
    input.rows_with_ev_uncertainty = 2u;
    return input;
}

static void test_analysis_eligibility(void)
{
    pe_strategy_context_v1_t context;
    pe_strategy_analysis_eligibility_input_v1_t input;
    pe_strategy_analysis_eligibility_v1_t eligibility;
    make_context(&context);

    input = eligibility_fixture(&context);
    assert(pe_strategy_analysis_eligibility_v1(&input, &eligibility) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert(eligibility.capabilities ==
           (PE_STRATEGY_CAPABILITY_DISPLAY |
            PE_STRATEGY_CAPABILITY_WEIGHTED_AGGREGATION |
            PE_STRATEGY_CAPABILITY_ECONOMIC_GRADING));
    assert(eligibility.refusal_reasons ==
           PE_STRATEGY_REFUSAL_FULL_TREE_TRANSITIONS_UNVERIFIED);

    input.full_tree_transitions_verified = 1u;
    assert(pe_strategy_analysis_eligibility_v1(&input, &eligibility) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert(eligibility.capabilities ==
           (PE_STRATEGY_CAPABILITY_DISPLAY |
            PE_STRATEGY_CAPABILITY_WEIGHTED_AGGREGATION |
            PE_STRATEGY_CAPABILITY_ECONOMIC_GRADING |
            PE_STRATEGY_CAPABILITY_FULL_TREE_NAVIGATION));
    assert(eligibility.refusal_reasons == PE_STRATEGY_REFUSAL_NONE);

    input = eligibility_fixture(&context);
    input.hand_mapping = PE_STRATEGY_HAND_MAPPING_ABSTRACTION_KEY;
    assert(pe_strategy_analysis_eligibility_v1(&input, &eligibility) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert((eligibility.capabilities & PE_STRATEGY_CAPABILITY_ECONOMIC_GRADING)
           == 0u);
    assert((eligibility.capabilities &
            PE_STRATEGY_CAPABILITY_WEIGHTED_AGGREGATION) != 0u);
    assert((eligibility.refusal_reasons & PE_STRATEGY_REFUSAL_ABSTRACTION_ONLY)
           != 0u);

    input = eligibility_fixture(&context);
    input.weight_kind = PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED;
    assert(pe_strategy_analysis_eligibility_v1(&input, &eligibility) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert(eligibility.capabilities == PE_STRATEGY_CAPABILITY_DISPLAY);
    assert(eligibility.refusal_reasons &
           PE_STRATEGY_REFUSAL_UNVERIFIED_WEIGHTS);
    assert(eligibility.refusal_reasons &
           PE_STRATEGY_REFUSAL_FULL_TREE_TRANSITIONS_UNVERIFIED);

    input = eligibility_fixture(&context);
    input.rows_with_conditional_ev = 1u;
    input.rows_with_ev_uncertainty = 1u;
    assert(pe_strategy_analysis_eligibility_v1(&input, &eligibility) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert((eligibility.capabilities & PE_STRATEGY_CAPABILITY_ECONOMIC_GRADING)
           == 0u);
    assert(eligibility.refusal_reasons &
           PE_STRATEGY_REFUSAL_PARTIAL_CONDITIONAL_EV);

    input = eligibility_fixture(&context);
    input.rows_with_ev_uncertainty = 1u;
    assert(pe_strategy_analysis_eligibility_v1(&input, &eligibility) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert((eligibility.capabilities & PE_STRATEGY_CAPABILITY_ECONOMIC_GRADING)
           == 0u);
    assert(eligibility.refusal_reasons &
           PE_STRATEGY_REFUSAL_EV_UNCERTAINTY_INCOMPLETE);

    input = eligibility_fixture(&context);
    input.monker_source = 1u;
    input.monker_decoder_version = 1u;
    assert(pe_strategy_analysis_eligibility_v1(&input, &eligibility) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert((eligibility.capabilities & PE_STRATEGY_CAPABILITY_ECONOMIC_GRADING)
           == 0u);
    assert(eligibility.refusal_reasons &
           PE_STRATEGY_REFUSAL_MONKER_PROVENANCE_UNVERIFIED);
    input.monker_decoder_version = 2u;
    assert(pe_strategy_analysis_eligibility_v1(&input, &eligibility) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert(eligibility.capabilities & PE_STRATEGY_CAPABILITY_ECONOMIC_GRADING);
    assert((eligibility.refusal_reasons &
            PE_STRATEGY_REFUSAL_MONKER_PROVENANCE_UNVERIFIED) == 0u);

    input = eligibility_fixture(&context);
    input.action_mapping_supported = 0u;
    assert(pe_strategy_analysis_eligibility_v1(&input, &eligibility) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert(eligibility.capabilities == 0u);
    assert(eligibility.refusal_reasons &
           PE_STRATEGY_REFUSAL_UNSUPPORTED_ACTION_MAPPING);

    input = eligibility_fixture(&context);
    input.rows_positive_reach = 0u;
    assert(pe_strategy_analysis_eligibility_v1(&input, &eligibility) ==
           PE_STRATEGY_ANALYSIS_OK);
    assert((eligibility.capabilities &
            PE_STRATEGY_CAPABILITY_WEIGHTED_AGGREGATION) == 0u);
    assert(eligibility.refusal_reasons &
           PE_STRATEGY_REFUSAL_NO_POSITIVE_REACH);

    input = eligibility_fixture(&context);
    input.rows_read = 3u;
    assert(pe_strategy_analysis_eligibility_v1(&input, &eligibility) ==
           PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE);
    input = eligibility_fixture(&context);
    input.version = 2u;
    assert(pe_strategy_analysis_eligibility_v1(&input, &eligibility) ==
           PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE);
    assert(pe_strategy_analysis_eligibility_v1(&input, NULL) ==
           PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE);
    assert(strcmp(pe_strategy_analysis_capability_name_v1(
                      PE_STRATEGY_CAPABILITY_ECONOMIC_GRADING),
                  "economic_grading") == 0);
    assert(strcmp(pe_strategy_analysis_refusal_reason_name_v1(
                      PE_STRATEGY_REFUSAL_PARTIAL_CONDITIONAL_EV),
                  "partial_conditional_ev") == 0);
    assert(pe_strategy_analysis_capability_name_v1(0u) == NULL);
    assert(pe_strategy_analysis_refusal_reason_name_v1(0u) == NULL);
}

int main(void)
{
    pe_strategy_context_v1_t base;
    pe_strategy_context_v1_t other;
    pe_strategy_action_vocabulary_t vocabulary;
    pe_strategy_action_vocabulary_t reference_vocabulary;
    const char *permuted[] = {"raise_to:6bb", "fold", "call"};
    const char *reference_actions[] = {"fold", "raise_to:6bb"};
    const char *equivalent_permuted[] = {"raise_to:06.0bb", "fold"};
    const char *noncanonical_amounts[] = {"raise_to:06.000bb", "fold"};
    const char *percent_of_pot[] = {"bet:050.0%pot", "call"};
    const char *duplicate_amounts[] = {
        "raise_by:0001.500chip", "raise_by:1.5chips"
    };
    const char *all_in_percent[] = {"all_in_bet:050%pot:no_reopen"};
    const char *underspecified[] = {"fold", "bet"};
    const char *all_in_actions[] = {"all_in_raise_to:100bb:no_reopen", "all_in_call"};
    const char *incomplete_all_in[] = {"all_in_raise_to:100bb"};
    char mapping_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];

    make_context(&base);
    other = base;
    assert(pe_strategy_context_v1_is_complete(&base));
    assert(pe_strategy_context_v1_compare(&base, &other, NULL) ==
           PE_STRATEGY_CONTEXT_EXACT_MATCH);

    other = base;
    other.acting_seat = 1u;
    assert(pe_strategy_context_v1_compare(&base, &other, NULL) ==
           PE_STRATEGY_CONTEXT_INCOMPATIBLE);
    assert(pe_strategy_context_v1_compare(&base, &other, "sha256:invalid") ==
           PE_STRATEGY_CONTEXT_INCOMPATIBLE);

    set_hash(mapping_hash, 99u);
    assert(pe_strategy_context_v1_compare(&base, &other, mapping_hash) ==
           PE_STRATEGY_CONTEXT_VALIDATED_MAPPING);

    other = base;
    set_hash(other.ordered_history_hash, 33u);
    assert(pe_strategy_context_v1_compare(&base, &other, NULL) ==
           PE_STRATEGY_CONTEXT_INCOMPATIBLE);
    other = base;
    set_hash(other.pot_commitments_stacks_hash, 55u);
    assert(pe_strategy_context_v1_compare(&base, &other, NULL) ==
           PE_STRATEGY_CONTEXT_INCOMPATIBLE);
    other = base;
    set_hash(other.rake_hash, 88u);
    assert(pe_strategy_context_v1_compare(&base, &other, NULL) ==
           PE_STRATEGY_CONTEXT_INCOMPATIBLE);
    other = base;
    other.variant_id++;
    assert(pe_strategy_context_v1_compare(&base, &other, NULL) ==
           PE_STRATEGY_CONTEXT_INCOMPATIBLE);

    other = base;
    other.chance_provenance_hash[0] = '\0';
    assert(!pe_strategy_context_v1_is_complete(&other));
    assert(pe_strategy_context_v1_compare(&base, &other, NULL) ==
           PE_STRATEGY_CONTEXT_UNKNOWN);
    other = base;
    other.board_card_count++;
    assert(!pe_strategy_context_v1_is_complete(&other));
    other = base;
    other.acting_seat = other.seat_count;
    assert(!pe_strategy_context_v1_is_complete(&other));
    assert(pe_strategy_action_vocabulary_canonicalize(
               permuted, 3u, &vocabulary) == PE_STRATEGY_ACTION_OK);
    assert(strcmp(vocabulary.descriptors[0], "call") == 0);
    assert(strcmp(vocabulary.descriptors[1], "fold") == 0);
    assert(strcmp(vocabulary.descriptors[2], "raise_to:6bb") == 0);
    assert(vocabulary.source_to_canonical[0] == 2u);
    assert(vocabulary.source_to_canonical[1] == 1u);
    assert(vocabulary.source_to_canonical[2] == 0u);
    assert(pe_strategy_action_vocabulary_canonicalize(
               reference_actions, 2u, &reference_vocabulary) ==
           PE_STRATEGY_ACTION_OK);
    assert(pe_strategy_action_vocabulary_canonicalize(
               equivalent_permuted, 2u, &vocabulary) == PE_STRATEGY_ACTION_OK);
    assert(strcmp(vocabulary.descriptors[0],
                  reference_vocabulary.descriptors[0]) == 0);
    assert(strcmp(vocabulary.descriptors[1],
                  reference_vocabulary.descriptors[1]) == 0);
    assert(vocabulary.source_to_canonical[0] == 1u);
    assert(vocabulary.source_to_canonical[1] == 0u);
    assert(pe_strategy_action_vocabulary_canonicalize(
               noncanonical_amounts, 2u, &vocabulary) == PE_STRATEGY_ACTION_OK);
    assert(strcmp(vocabulary.descriptors[1], "raise_to:6bb") == 0);
    assert(vocabulary.source_to_canonical[0] == 1u);
    assert(pe_strategy_action_vocabulary_canonicalize(
               percent_of_pot, 2u, &vocabulary) == PE_STRATEGY_ACTION_OK);
    assert(strcmp(vocabulary.descriptors[0], "bet:0.5pot") == 0);
    assert(vocabulary.source_to_canonical[0] == 0u);
    assert(pe_strategy_action_vocabulary_canonicalize(
               duplicate_amounts, 2u, &vocabulary) == PE_STRATEGY_ACTION_ERR_INVALID);
    assert(pe_strategy_action_vocabulary_canonicalize(
               all_in_percent, 1u, &vocabulary) == PE_STRATEGY_ACTION_OK);
    assert(strcmp(vocabulary.descriptors[0],
                  "all_in_bet:0.5pot:no_reopen") == 0);
    assert(pe_strategy_action_vocabulary_canonicalize(
               underspecified, 2u, &vocabulary) == PE_STRATEGY_ACTION_ERR_INVALID);
    assert(pe_strategy_action_vocabulary_canonicalize(
               all_in_actions, 2u, &vocabulary) == PE_STRATEGY_ACTION_OK);
    assert(strcmp(vocabulary.descriptors[0], "all_in_call") == 0);
    assert(strcmp(vocabulary.descriptors[1], "all_in_raise_to:100bb:no_reopen") == 0);
    assert(pe_strategy_action_vocabulary_canonicalize(
               incomplete_all_in, 1u, &vocabulary) == PE_STRATEGY_ACTION_ERR_INVALID);
    test_analysis_stream();
    test_analysis_eligibility();
    test_decision_score();
    test_mixed_decision_score_normalizes_accepted_probabilities();
    puts("test_pe_strategy_analysis: OK");
    return 0;
}
