#include <poker_eval/solver/pe_strategy_scorecard.h>
#include <poker_eval/solver/pe_plo4_cert_strategy_scorecard_adapter.h>

#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct fixture_t {
    mask_t hands[4];
    double weights[4];
    double probabilities[4][2];
    double ev[4][2];
    size_t order[4];
    int omit_ev_row;
} fixture_t;

typedef struct plo4_training_rows_t {
    mask_t hands[2];
    double probabilities[2][2];
    double ev[2][2];
} plo4_training_rows_t;

static void set_hash(char hash[PE_STRATEGY_CONTEXT_HASH_BYTES], unsigned id)
{
    (void)snprintf(hash, PE_STRATEGY_CONTEXT_HASH_BYTES,
                   "sha256:%064x", id);
}

static mask_t card(unsigned rank, unsigned suit)
{
    return (mask_t)1u << (rank + 13u * suit);
}

static void make_context(pe_strategy_context_v1_t *context, mask_t board)
{
    memset(context, 0, sizeof(*context));
    context->version = PE_STRATEGY_CONTEXT_VERSION_1;
    context->game_id = 1u;
    context->variant_id = 4u;
    context->deck_card_count = 52u;
    context->street_id = 1u;
    context->acting_seat = 1u;
    context->seat_count = 2u;
    context->board_card_count = 3u;
    context->board_mask = board;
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
    fixture_t *fixture = user_data;
    size_t count;
    if (!fixture || !rows || !out_count || offset >= 4u || capacity == 0u)
        return -1;
    count = 4u - (size_t)offset;
    if (count > capacity)
        count = capacity;
    *out_count = count;
    for (size_t i = 0u; i < count; ++i)
    {
        size_t row = fixture->order[(size_t)offset + i];
        rows[i].hand = fixture->hands[row];
        rows[i].reach_weight = fixture->weights[row];
        rows[i].action_probabilities = fixture->probabilities[row];
        rows[i].conditional_action_ev =
            fixture->omit_ev_row == (int)row ? NULL : fixture->ev[row];
    }
    return 0;
}

static void init_fixture(fixture_t *fixture, mask_t board)
{
    memset(fixture, 0, sizeof(*fixture));
    fixture->omit_ev_row = -1;
    for (size_t i = 0u; i < 4u; ++i)
    {
        fixture->weights[i] = 1.0;
        fixture->order[i] = i;
    }
    /* Three distinct one-pair Omaha hands and one unpaired hand. */
    fixture->hands[0] = card(4u, 0u) | card(4u, 1u) |
                        card(7u, 2u) | card(9u, 3u);
    fixture->hands[1] = card(5u, 0u) | card(5u, 1u) |
                        card(8u, 2u) | card(10u, 3u);
    fixture->hands[2] = card(6u, 0u) | card(6u, 1u) |
                        card(9u, 2u) | card(11u, 3u);
    fixture->hands[3] = card(3u, 0u) | card(5u, 1u) |
                        card(7u, 2u) | card(9u, 3u);
    for (size_t i = 0u; i < 3u; ++i)
    {
        fixture->probabilities[i][0] = 1.0;
        fixture->ev[i][0] = 0.0;
        fixture->ev[i][1] = 10.0;
    }
    fixture->probabilities[3][1] = 1.0;
    fixture->ev[3][0] = 10.0;
    fixture->ev[3][1] = 0.0;
    (void)board;
}

static int read_plo4_training_rows(void *user_data, uint64_t offset,
                                  pe_strategy_rule_row_v1_t *rows,
                                  size_t capacity, size_t *out_count)
{
    plo4_training_rows_t *training = (plo4_training_rows_t *)user_data;
    if (!training || !rows || !out_count || offset >= 2u || capacity == 0u)
        return -1;
    *out_count = 2u - (size_t)offset;
    if (*out_count > capacity)
        *out_count = capacity;
    for (size_t i = 0u; i < *out_count; ++i)
    {
        size_t row = (size_t)offset + i;
        rows[i].hand = training->hands[row];
        rows[i].reach_weight = 1.0;
        rows[i].action_probabilities = training->probabilities[row];
        rows[i].conditional_action_ev = training->ev[row];
    }
    return 0;
}

static int all_action_one_strategy(void *user, uint16_t infoset,
                                   uint16_t action, pe_value_vec_t *out)
{
    (void)user;
    (void)infoset;
    if (action > 1u || !out || !out->v)
        return 1;
    for (size_t i = 0u; i < out->n; ++i)
        out->v[i] = action == 1u ? 1.0 : 0.0;
    return 0;
}

static void write_bounded_generalization_br_report(
    unsigned profile_id,
    const pe_plo4_cert_spec_t *spec,
    const pe_strategy_context_v1_t contexts[PE_PLO4_CERT_INFOSET_COUNT],
    const pe_plo4_cert_result_t *source,
    const pe_plo4_cert_result_t *simplified)
{
    const char *path = getenv("PE_STRATEGY_GENERALIZATION_BR_REPORT");
    FILE *out;

    if (!path || !path[0])
        return;
    out = fopen(path, "w");
    assert(out != NULL);
    fprintf(out,
            "{\"schema\":\"pe-strategy-generalization-plo4-br/v2\","
            "\"status\":\"certified\","
            "\"profile_id\":\"plo4-river-profile-%u\","
            "\"source_policy\":\"constant_action_1\","
            "\"simplified_policy\":\"learned_scorecard_action_0\","
            "\"game\":{\"variant_id\":4,\"street\":\"river\","
            "\"board_family\":\"rank-pattern-%u\","
            "\"tree_family\":\"plo4-river-fold-call-v1\","
            "\"range_family\":\"four-combo-profile-%u\","
            "\"board_mask\":\"0x%016llx\",\"pot_chips\":%.17g,"
            "\"invested_chips\":[%.17g,%.17g],"
            "\"stacks_chips\":[%.17g,%.17g],"
            "\"bet_size_chips\":%.17g,\"big_blind_chips\":%.17g,"
            "\"range_combos_per_player\":[2,2],"
            "\"range_weights\":[%.17g,%.17g,%.17g,%.17g],"
            "\"range_combo_masks\":[\"0x%016llx\",\"0x%016llx\","
            "\"0x%016llx\",\"0x%016llx\"],"
            "\"context_hashes\":[",
            profile_id, profile_id, profile_id,
            (unsigned long long)spec->board, spec->pot,
            spec->invested[0], spec->invested[1],
            spec->stacks[0], spec->stacks[1], spec->bet_size,
            spec->big_blind,
            spec->ranges[0].combos[0].weight,
            spec->ranges[0].combos[1].weight,
            spec->ranges[1].combos[0].weight,
            spec->ranges[1].combos[1].weight,
            (unsigned long long)spec->ranges[0].combos[0].cards,
            (unsigned long long)spec->ranges[0].combos[1].cards,
            (unsigned long long)spec->ranges[1].combos[0].cards,
            (unsigned long long)spec->ranges[1].combos[1].cards);
    for (size_t i = 0u; i < PE_PLO4_CERT_INFOSET_COUNT; ++i)
    {
        if (i) fputc(',', out);
        fprintf(out, "\"%s\"", contexts[i].decision_context_hash);
    }
    fprintf(out,
            "]},\"source\":{\"nash_conv_chips\":%.17g,"
            "\"exploitability_chips\":%.17g,\"br_gap_chips\":[%.17g,%.17g]},"
            "\"simplified\":{\"nash_conv_chips\":%.17g,"
            "\"exploitability_chips\":%.17g,\"br_gap_chips\":[%.17g,%.17g]},"
            "\"delta_simplified_minus_source_nash_conv_chips\":%.17g,"
            "\"measurement\":{\"algorithm\":\"exact PLO4 river best response\","
            "\"sampled\":false,\"within_profile_uncertainty\":0,"
            "\"between_profile_uncertainty\":\"descriptive_only\"}}\n",
            source->nashconv, source->exploitability,
            source->br_gap[0], source->br_gap[1],
            simplified->nashconv, simplified->exploitability,
            simplified->br_gap[0], simplified->br_gap[1],
            simplified->nashconv - source->nashconv);
    assert(fclose(out) == 0);
}

static mask_t profile_board(unsigned profile_id)
{
    switch (profile_id)
    {
    case 0u:
        return card(0u, 0u) | card(4u, 1u) | card(8u, 2u) |
               card(10u, 3u) | card(12u, 0u);
    case 1u:
        return card(0u, 2u) | card(3u, 0u) | card(6u, 3u) |
               card(9u, 1u) | card(12u, 2u);
    case 2u:
        return card(1u, 3u) | card(4u, 0u) | card(7u, 2u) |
               card(10u, 1u) | card(12u, 3u);
    default:
        assert(profile_id < 3u);
        abort();
        return 0u;
    }
}

static void make_profile_hands(unsigned profile_id, mask_t board,
                               mask_t hands[4])
{
    size_t combo = 0u;
    size_t card_in_combo = 0u;

    memset(hands, 0, sizeof(mask_t) * 4u);
    for (unsigned offset = 0u; offset < 52u && combo < 4u; ++offset)
    {
        unsigned card_id = (offset + profile_id * 7u) % 52u;
        mask_t selected = card(card_id % 13u, card_id / 13u);
        if (board & selected)
            continue;
        hands[combo] |= selected;
        if (++card_in_combo == 4u)
        {
            ++combo;
            card_in_combo = 0u;
        }
    }
    assert(combo == 4u && card_in_combo == 0u);
}

static unsigned generalization_profile_id(void)
{
    const char *value = getenv("PE_STRATEGY_GENERALIZATION_PROFILE");
    char *end = NULL;
    unsigned long parsed;

    if (!value || !value[0])
        return 0u;
    parsed = strtoul(value, &end, 10);
    if (end == value || *end != '\0' || parsed >= 3u)
    {
        fputs("invalid PE_STRATEGY_GENERALIZATION_PROFILE\n", stderr);
        abort();
    }
    return (unsigned)parsed;
}

static pe_strategy_rule_source_v1_t make_source(
    pe_strategy_context_v1_t *context, fixture_t *fixture)
{
    pe_strategy_rule_source_v1_t source;
    memset(&source, 0, sizeof(source));
    source.version = PE_STRATEGY_RULES_VERSION_1;
    source.context = context;
    source.hand_card_count = 4u;
    source.action_count = 2u;
    source.feature_dimensions = PE_HF_DIM_PAIRS;
    source.ev_kind = PE_STRATEGY_EV_CONDITIONAL_ACTION;
    set_hash(source.ev_provenance_hash, 20u);
    source.row_count = 4u;
    source.batch_rows = 2u;
    source.read_batch = read_rows;
    source.user_data = fixture;
    return source;
}

static void check_heldout_validation(mask_t board_mask)
{
    fixture_t training, heldout;
    pe_strategy_context_v1_t context, mismatched_context;
    pe_strategy_rule_source_v1_t training_source, heldout_source;
    pe_strategy_scorecard_options_v1_t options = {0};
    pe_strategy_scorecard_v1_t model;
    pe_strategy_scorecard_validation_v1_t validation;
    const uint64_t pair_key = UINT64_C(0x0400000400000000);

    make_context(&context, board_mask);
    init_fixture(&training, board_mask);
    training_source = make_source(&context, &training);
    options.version = PE_STRATEGY_SCORECARD_VERSION_1;
    options.predicate_keys = &pair_key;
    options.predicate_count = 1u;
    options.max_predicates = 1u;
    options.max_abs_points = 1;
    options.max_total_point_magnitude = 1u;
    options.threshold_min = -1;
    options.threshold_max = 1;
    options.low_score_action = 0u;
    options.high_score_action = 1u;
    options.tie_action = 0;
    options.minimum_ev_support_combos = 1u;
    options.minimum_ev_support_weight = 1.0;
    options.minimum_ev_coverage = 1.0;
    options.max_search_states = 100u;
    assert(pe_strategy_scorecard_learn_v1(&training_source, &options,
                                          &model) == PE_STRATEGY_RULE_OK);

    init_fixture(&heldout, board_mask);
    heldout.hands[0] = card(2u, 0u) | card(2u, 1u) |
                       card(8u, 2u) | card(10u, 3u);
    heldout.hands[1] = card(3u, 0u) | card(3u, 1u) |
                       card(9u, 2u) | card(11u, 3u);
    heldout.hands[2] = card(10u, 0u) | card(10u, 1u) |
                       card(7u, 2u) | card(12u, 3u);
    heldout.hands[3] = card(2u, 0u) | card(5u, 1u) |
                       card(8u, 2u) | card(12u, 3u);
    heldout_source = make_source(&context, &heldout);
    assert(pe_strategy_scorecard_validate_v1(&model, &heldout_source,
                                             &validation) ==
           PE_STRATEGY_RULE_OK);
    assert(validation.complete && validation.rows_expected == 4u);
    assert(validation.rows_evaluated == 4u && validation.rows_with_ev == 4u);
    assert(validation.rows_resolved == 4u && validation.rows_abstained == 0u);
    assert(validation.policy_coverage == 1.0);
    assert(validation.ev_coverage == 1.0);
    assert(validation.mean_local_ev_loss_when_covered <= 1e-12);
    assert(validation.signed_scorecard_minus_source_when_covered > 0.0);
    assert(validation.mean_frequency_total_variation_when_covered > 0.0);

    heldout.omit_ev_row = 0;
    heldout_source.user_data = &heldout;
    assert(pe_strategy_scorecard_validate_v1(&model, &heldout_source,
                                             &validation) ==
           PE_STRATEGY_RULE_OK);
    assert(validation.rows_with_ev == 3u && validation.rows_without_ev == 1u);
    assert(validation.ev_coverage == 1.0);
    assert(validation.mean_frequency_total_variation_when_resolved > 0.0);

    model.predicate_count = 0u;
    model.tie_action = -1;
    model.threshold = 0;
    heldout.omit_ev_row = -1;
    heldout_source.user_data = &heldout;
    assert(pe_strategy_scorecard_validate_v1(&model, &heldout_source,
                                             &validation) ==
           PE_STRATEGY_RULE_OK);
    assert(validation.rows_abstained == 4u && validation.rows_resolved == 0u);
    assert(validation.ev_coverage == 0.0);
    assert(validation.policy_coverage == 0.0);
    assert(!validation.has_covered_ev_reach);

    mismatched_context = context;
    set_hash(mismatched_context.decision_context_hash, 100u);
    heldout_source.context = &mismatched_context;
    assert(pe_strategy_scorecard_validate_v1(&model, &heldout_source,
                                             &validation) ==
           PE_STRATEGY_RULE_ERR_CONTEXT);
}

static void check_scorecard_profile_uses_independent_plo4_br(void)
{
    static const double profile_weights[3][4] = {
        {1.0, 1.0, 1.0, 1.0},
        {1.0, 0.5, 0.75, 1.25},
        {1.5, 0.5, 1.0, 0.25}
    };
    unsigned profile_id = generalization_profile_id();
    pe_plo4_cert_strategy_scorecard_adapter_v1_t adapter;
    pe_plo4_cert_spec_t spec = {0};
    pe_plo4_cert_result_t source_result = {0};
    pe_plo4_cert_result_t result = {0};
    pe_best_response_vector_config_t br_config =
        pe_best_response_vector_config_default();
    pe_omaha_range_t ranges[2] = {{0}};
    pe_omaha_combo_t combos[4] = {{0}};
    pe_strategy_context_v1_t contexts[PE_PLO4_CERT_INFOSET_COUNT];
    pe_strategy_rule_source_v1_t sources[PE_PLO4_CERT_INFOSET_COUNT];
    pe_strategy_scorecard_options_v1_t options = {0};
    pe_strategy_scorecard_v1_t scorecards[PE_PLO4_CERT_INFOSET_COUNT];
    pe_strategy_scorecard_v1_t invalid_scorecards[PE_PLO4_CERT_INFOSET_COUNT];
    plo4_training_rows_t training[PE_PLO4_CERT_INFOSET_COUNT] = {0};
    mask_t board = profile_board(profile_id);
    mask_t hands[4];

    make_profile_hands(profile_id, board, hands);

    for (size_t i = 0u; i < 4u; ++i)
    {
        combos[i].cards = hands[i];
        combos[i].weight = profile_weights[profile_id][i];
    }
    ranges[0].combos = &combos[0];
    ranges[0].count = 2u;
    ranges[1].combos = &combos[2];
    ranges[1].count = 2u;
    spec.board = board;
    spec.ranges = ranges;
    spec.pot = profile_id == 0u ? 10.0 : (profile_id == 1u ? 18.0 : 20.0);
    spec.invested[0] = spec.pot * 0.5;
    spec.invested[1] = spec.pot * 0.5;
    spec.stacks[0] = profile_id == 0u ? 5.0 : (profile_id == 1u ? 6.0 : 10.0);
    spec.stacks[1] = profile_id == 0u ? 5.0 : (profile_id == 1u ? 6.0 : 8.0);
    spec.bet_size = profile_id == 0u ? 5.0 : (profile_id == 1u ? 4.0 : 7.0);
    spec.big_blind = 2.0;
    spec.first_to_act = 0u;
    spec.strategy = all_action_one_strategy;

    options.version = PE_STRATEGY_SCORECARD_VERSION_1;
    options.max_predicates = 0u;
    options.max_abs_points = 1;
    options.max_total_point_magnitude = 0u;
    options.threshold_min = 0;
    options.threshold_max = 0;
    options.low_score_action = 0u;
    options.high_score_action = 1u;
    options.tie_action = 0;
    options.minimum_ev_support_combos = 1u;
    options.minimum_ev_support_weight = 1.0;
    options.minimum_ev_coverage = 1.0;
    options.max_search_states = 10u;

    for (uint16_t infoset = 0u; infoset < PE_PLO4_CERT_INFOSET_COUNT;
         ++infoset)
    {
        size_t player = infoset >> 1u;
        make_context(&contexts[infoset], board);
        contexts[infoset].acting_seat = (uint8_t)player;
        contexts[infoset].seat_count = 2u;
        contexts[infoset].board_card_count = 5u;
        contexts[infoset].legal_action_count = 2u;
        unsigned profile_hash_offset = 1000u * (profile_id + 1u);
        set_hash(contexts[infoset].decision_context_hash,
                 profile_hash_offset + 100u + infoset);
        set_hash(contexts[infoset].ordered_history_hash,
                 profile_hash_offset + 200u + infoset);
        set_hash(contexts[infoset].seat_state_hash,
                 profile_hash_offset + 300u + infoset);
        set_hash(contexts[infoset].pot_commitments_stacks_hash,
                 profile_hash_offset + 400u + infoset);
        set_hash(contexts[infoset].legal_actions_hash,
                 (infoset & 1u) ? 12u : 11u);
        training[infoset].hands[0] = hands[player * 2u];
        training[infoset].hands[1] = hands[player * 2u + 1u];
        for (size_t row = 0u; row < 2u; ++row)
        {
            training[infoset].probabilities[row][1] = 1.0;
            training[infoset].ev[row][0] = 1.0;
            training[infoset].ev[row][1] = 0.0;
        }
        memset(&sources[infoset], 0, sizeof(sources[infoset]));
        sources[infoset].version = PE_STRATEGY_RULES_VERSION_1;
        sources[infoset].context = &contexts[infoset];
        sources[infoset].hand_card_count = 4u;
        sources[infoset].action_count = 2u;
        sources[infoset].feature_dimensions = PE_HF_DIM_PAIRS;
        sources[infoset].ev_kind = PE_STRATEGY_EV_CONDITIONAL_ACTION;
        set_hash(sources[infoset].ev_provenance_hash, 500u);
        sources[infoset].row_count = 2u;
        sources[infoset].batch_rows = 2u;
        sources[infoset].read_batch = read_plo4_training_rows;
        sources[infoset].user_data = &training[infoset];
        assert(pe_strategy_scorecard_learn_v1(
                   &sources[infoset], &options, &scorecards[infoset]) ==
               PE_STRATEGY_RULE_OK);
    }

    assert(pe_plo4_cert_evaluate(&spec, &br_config, &source_result) ==
           PE_SOLVER_OK);
    assert(source_result.verdict == PE_PLO4_CERT_VERDICT_CERTIFIED);
    assert(isfinite(source_result.nashconv) && source_result.nashconv >= 0.0);
    assert(isfinite(source_result.br_gap[0]) &&
           isfinite(source_result.br_gap[1]));
    assert(source_result.br_gap[0] >= 0.0 && source_result.br_gap[1] >= 0.0);
    assert(fabs(source_result.nashconv - source_result.br_gap[0] -
                source_result.br_gap[1]) < 1e-12);
    assert(fabs(source_result.exploitability - source_result.nashconv * 0.5) <
           1e-12);

    assert(pe_plo4_cert_strategy_scorecard_adapter_init_v1(
               &adapter, &spec, scorecards) == PE_STRATEGY_RULE_OK);
    assert(pe_plo4_cert_evaluate(&adapter.spec, &br_config, &result) ==
           PE_SOLVER_OK);
    assert(result.verdict == PE_PLO4_CERT_VERDICT_CERTIFIED);
    assert(isfinite(result.br_gap[0]) && isfinite(result.br_gap[1]));
    assert(result.br_gap[0] >= 0.0 && result.br_gap[1] >= 0.0);
    assert(fabs(result.nashconv - result.br_gap[0] - result.br_gap[1]) <
           1e-12);
    assert(fabs(result.exploitability - result.nashconv * 0.5) < 1e-12);
    write_bounded_generalization_br_report(profile_id, &spec, contexts,
                                           &source_result, &result);

    memcpy(invalid_scorecards, scorecards, sizeof(invalid_scorecards));
    invalid_scorecards[3].context.acting_seat = 0u;
    assert(pe_plo4_cert_strategy_scorecard_adapter_init_v1(
               &adapter, &spec, invalid_scorecards) ==
           PE_STRATEGY_RULE_ERR_CONTEXT);

    memcpy(invalid_scorecards, scorecards, sizeof(invalid_scorecards));
    invalid_scorecards[0].tie_action = -1;
    assert(pe_plo4_cert_strategy_scorecard_adapter_init_v1(
               &adapter, &spec, invalid_scorecards) == PE_STRATEGY_RULE_OK);
    assert(pe_plo4_cert_evaluate(&adapter.spec, &br_config, &result) !=
           PE_SOLVER_OK);
    assert(result.verdict != PE_PLO4_CERT_VERDICT_CERTIFIED);
}

static double brute_force_oracle(const pe_strategy_rule_source_v1_t *source,
                                 uint64_t key)
{
    pe_hf_board_t board;
    double best = INFINITY;
    assert(pe_hf_board_prepare((mask_t)source->context->board_mask, &board) ==
           PE_SOLVER_OK);
    /* Independent enumeration of the declared 3 x 3 one-predicate space. */
    for (int points = -1; points <= 1; ++points)
        for (int threshold = -1; threshold <= 1; ++threshold)
        {
            double loss = 0.0;
            for (size_t row = 0u; row < 4u; ++row)
            {
                pe_hand_features_t features;
                int score, action;
                assert(pe_hand_features_compute(&board,
                       ((fixture_t *)source->user_data)->hands[row],
                       &features) == PE_SOLVER_OK);
                score = points != 0 && pe_hf_key_matches(&features, key)
                    ? points : 0;
                action = score > threshold ? 1 : 0; /* ties choose action 0 */
                loss += fmax(((fixture_t *)source->user_data)->ev[row][0],
                             ((fixture_t *)source->user_data)->ev[row][1]) -
                        ((fixture_t *)source->user_data)->ev[row][action];
            }
            if (loss / 4.0 < best)
                best = loss / 4.0;
        }
    return best;
}

int main(void)
{
    pe_strategy_context_v1_t context;
    pe_strategy_rule_source_v1_t source;
    pe_strategy_scorecard_options_v1_t options;
    pe_strategy_scorecard_v1_t scorecard, permuted, negative, incomplete;
    pe_strategy_scorecard_v1_t baseline, conflicting, covered_scorecard;
    pe_strategy_scorecard_v1_t no_feasible_budget;
    pe_strategy_rule_options_v1_t rule_options;
    pe_strategy_rule_candidate_v1_t rule_candidates[64];
    pe_strategy_rule_result_v1_t rules;
    pe_strategy_rule_evaluation_v1_t rule_evaluation;
    fixture_t fixture, reverse, zero_reach;
    pe_hf_board_t board;
    pe_hand_features_t features;
    mask_t board_mask = card(0u, 0u) | card(1u, 1u) | card(2u, 2u);
    uint64_t pair_key, impossible_key;
    uint64_t predicates[2];
    double predicted[2];
    int32_t action;
    pe_strategy_rule_status_v1_t status;

    make_context(&context, board_mask);
    init_fixture(&fixture, board_mask);
    source = make_source(&context, &fixture);
    assert(pe_hf_board_prepare(board_mask, &board) == PE_SOLVER_OK);
    assert(pe_hand_features_compute(&board, fixture.hands[0], &features) ==
           PE_SOLVER_OK);
    pair_key = pe_hf_key(&features, PE_HF_DIM_PAIRS);
    assert(pe_hand_features_compute(
               &board, card(4u, 0u) | card(4u, 1u) |
                       card(5u, 2u) | card(5u, 3u),
               &features) == PE_SOLVER_OK);
    impossible_key = pe_hf_key(&features, PE_HF_DIM_PAIRS);
    assert(pair_key != impossible_key);
    predicates[0] = pair_key;
    predicates[1] = impossible_key;

    memset(&options, 0, sizeof(options));
    options.version = PE_STRATEGY_SCORECARD_VERSION_1;
    options.predicate_keys = predicates;
    options.predicate_count = 2u;
    options.max_predicates = 1u;
    options.max_abs_points = 1;
    options.max_total_point_magnitude = 1u;
    options.minimum_ev_support_combos = 1u;
    options.threshold_min = -1;
    options.threshold_max = 1;
    options.low_score_action = 0u;
    options.high_score_action = 1u;
    options.tie_action = 0;
    options.minimum_ev_coverage = 1.0;
    options.max_search_states = 100u;

    /* The source chooses action 0 on three of four rows, while EV favors 1. */
    status = pe_strategy_scorecard_learn_v1(&source, &options, &scorecard);
    assert(status == PE_STRATEGY_RULE_OK);
    assert(scorecard.complete && scorecard.validation_status);
    assert(scorecard.mean_local_ev_loss <= 1e-12);
    assert(scorecard.ev_coverage == 1.0);
    assert(scorecard.rows_with_ev == 4u && scorecard.rows_without_ev == 0u);
    assert(scorecard.predicate_count == 1u);
    assert(scorecard.predicates[0].feature_key == pair_key);
    assert(scorecard.predicates[0].points == 1);
    assert(fabs(scorecard.signed_source_delta - 10.0) < 1e-12);
    assert(fabs(brute_force_oracle(&source, pair_key) -
                scorecard.mean_local_ev_loss) < 1e-12);

    /* A constant action is the explicit baseline; exact threshold ties use
     * the configured tie action, and the feature scorecard improves on it. */
    options.predicate_keys = NULL;
    options.predicate_count = 0u;
    options.max_predicates = 0u;
    options.max_total_point_magnitude = 0u;
    options.threshold_min = 0;
    options.threshold_max = 0;
    options.tie_action = 1;
    assert(pe_strategy_scorecard_learn_v1(&source, &options, &baseline) ==
           PE_STRATEGY_RULE_OK);
    assert(baseline.predicate_count == 0u);
    assert(fabs(baseline.mean_local_ev_loss - 2.5) < 1e-12);
    assert(scorecard.mean_local_ev_loss < baseline.mean_local_ev_loss);
    assert(pe_hand_features_compute(&board, fixture.hands[3], &features) ==
           PE_SOLVER_OK);
    assert(pe_strategy_scorecard_apply_v1(
               &baseline, &context, PE_STRATEGY_SCORECARD_FEATURE_REVISION_1,
               &features, predicted, 2u, &action) == PE_STRATEGY_RULE_OK);
    assert(action == 1 && predicted[1] == 1.0);

    /* At one-predicate complexity and 75% reach, scorecards can use EV to
     * choose the right action; the dominance rule keeps source frequency. */
    options.predicate_keys = predicates;
    options.predicate_count = 2u;
    options.max_predicates = 1u;
    options.max_total_point_magnitude = 1u;
    options.threshold_min = -1;
    options.threshold_max = 1;
    options.tie_action = -1;
    options.minimum_ev_coverage = 0.75;
    assert(pe_strategy_scorecard_learn_v1(&source, &options,
                                          &covered_scorecard) ==
           PE_STRATEGY_RULE_OK);
    assert(covered_scorecard.predicate_count == 1u);
    assert(fabs(covered_scorecard.ev_coverage - 0.75) < 1e-12);
    assert(covered_scorecard.mean_local_ev_loss <= 1e-12);
    memset(&rule_options, 0, sizeof(rule_options));
    rule_options.version = PE_STRATEGY_RULES_VERSION_1;
    rule_options.max_criteria = 1u;
    rule_options.max_rules = 1u;
    rule_options.minimum_support_combos = 1u;
    rule_options.minimum_support_weight = 1.0;
    rule_options.minimum_weighted_probability = 0.7;
    rule_options.minimum_dominant_combo_fraction = 0.7;
    rule_options.minimum_probability_margin = 0.0;
    rule_options.mode = PE_STRATEGY_RULE_DOMINANT_ACTION;
    assert(pe_strategy_rules_extract_v1(&source, &rule_options,
                                        rule_candidates, 64u, &rules) ==
           PE_STRATEGY_RULE_OK);
    assert(rules.complete);
    assert(pe_strategy_rules_evaluate_source_v1(&source, &rules,
                                               &rule_evaluation) ==
           PE_STRATEGY_RULE_OK);
    assert(rule_evaluation.conditional_ev_rule_metrics_defined);
    assert(fabs(rule_evaluation.conditional_ev_rule_reach_weight /
                rule_evaluation.conditional_ev_reach_weight - 0.75) < 1e-12);
    assert(fabs(rule_evaluation.conditional_ev_rule_loss_weighted /
                rule_evaluation.conditional_ev_reach_weight - 7.5) < 1e-12);
    assert(covered_scorecard.mean_local_ev_loss <
           rule_evaluation.conditional_ev_rule_loss_weighted /
               rule_evaluation.conditional_ev_reach_weight);

    options.tie_action = 0;
    options.minimum_ev_coverage = 1.0;
    options.predicate_keys = predicates;
    options.predicate_count = 2u;
    options.max_predicates = 1u;
    options.max_total_point_magnitude = 1u;
    options.threshold_min = -1;
    options.threshold_max = 1;
    options.tie_action = 0;

    /* Two matching predicates can contribute opposing signed points; their
     * sum is resolved once, with the tie behavior still explicit. */
    assert(pe_hand_features_compute(&board, fixture.hands[0], &features) ==
           PE_SOLVER_OK);
    {
        uint64_t made_key = pe_hf_key(&features, PE_HF_DIM_MADE);
    conflicting = scorecard;
    conflicting.feature_dimensions |= PE_HF_DIM_MADE;
    conflicting.max_predicates = 2u;
    conflicting.max_abs_points = 2;
    conflicting.max_total_point_magnitude = 3u;
    conflicting.predicate_count = 2u;
        if (made_key < pair_key)
        {
            conflicting.predicates[0].feature_key = made_key;
            conflicting.predicates[0].points = -2;
            conflicting.predicates[1].feature_key = pair_key;
            conflicting.predicates[1].points = 1;
        }
        else
        {
            conflicting.predicates[0].feature_key = pair_key;
            conflicting.predicates[0].points = 1;
            conflicting.predicates[1].feature_key = made_key;
            conflicting.predicates[1].points = -2;
        }
    conflicting.tie_action = 0;
    conflicting.threshold = 0;
    assert(pe_strategy_scorecard_apply_v1(
               &conflicting, &context, PE_STRATEGY_SCORECARD_FEATURE_REVISION_1,
               &features, predicted, 2u, &action) == PE_STRATEGY_RULE_OK);
    assert(action == 0);
    }

    /* Application is context-bound, deterministic, and leaves Omaha features
     * to the existing feature calculator. */
    assert(pe_hand_features_compute(&board, fixture.hands[0], &features) ==
           PE_SOLVER_OK);
    assert(pe_strategy_scorecard_apply_v1(
               &scorecard, &context, PE_STRATEGY_SCORECARD_FEATURE_REVISION_1,
               &features, predicted, 2u, &action) == PE_STRATEGY_RULE_OK);
    assert(action == 1 && predicted[0] == 0.0 && predicted[1] == 1.0);
    assert(pe_strategy_scorecard_apply_v1(
               &scorecard, &context, 99u, &features, predicted, 2u,
               &action) == PE_STRATEGY_RULE_ERR_CONTEXT);

    /* Candidate order and source row order do not alter the selected model. */
    reverse = fixture;
    reverse.order[0] = 3u;
    reverse.order[1] = 2u;
    reverse.order[2] = 1u;
    reverse.order[3] = 0u;
    source.user_data = &reverse;
    predicates[0] = impossible_key;
    predicates[1] = pair_key;
    status = pe_strategy_scorecard_learn_v1(&source, &options, &permuted);
    assert(status == PE_STRATEGY_RULE_OK);
    assert(permuted.predicate_count == scorecard.predicate_count);
    assert(permuted.predicates[0].feature_key == scorecard.predicates[0].feature_key);
    assert(permuted.predicates[0].points == scorecard.predicates[0].points);
    assert(fabs(permuted.mean_local_ev_loss - scorecard.mean_local_ev_loss) <
           1e-12);
    assert(permuted.predicate_count == 1u &&
           permuted.predicates[0].feature_key != impossible_key);

    /* Signed points matter: reversing the action mapping selects the paired
     * group using a negative coefficient. */
    options.low_score_action = 1u;
    options.high_score_action = 0u;
    predicates[0] = pair_key;
    options.predicate_count = 1u;
    status = pe_strategy_scorecard_learn_v1(&source, &options, &negative);
    assert(status == PE_STRATEGY_RULE_OK);
    assert(negative.predicates[0].points == -1);
    assert(negative.mean_local_ev_loss <= 1e-12);

    /* Training and application use the same documented tolerance at the
     * minimum-coverage boundary for very small reach weights. */
    {
        fixture_t tiny_uncovered = fixture;
        tiny_uncovered.weights[3] = 1e-13;
        source.user_data = &tiny_uncovered;
        options.low_score_action = 0u;
        options.high_score_action = 1u;
        options.predicate_count = 1u;
        options.threshold_min = 0;
        options.threshold_max = 0;
        options.tie_action = -1;
        options.minimum_ev_coverage = 1.0;
        options.max_search_states = 100u;
        assert(pe_strategy_scorecard_learn_v1(&source, &options, &permuted) ==
               PE_STRATEGY_RULE_OK);
        assert(permuted.ev_coverage < 1.0);
        assert(permuted.ev_coverage + 1e-12 >= 1.0);
        assert(pe_hand_features_compute(&board, tiny_uncovered.hands[0],
                                        &features) == PE_SOLVER_OK);
        assert(pe_strategy_scorecard_apply_v1(
                   &permuted, &context,
                   PE_STRATEGY_SCORECARD_FEATURE_REVISION_1, &features,
                   predicted, 2u, &action) == PE_STRATEGY_RULE_OK);
    }

    /* Unknown EV is reported and excluded, never inferred from frequencies. */
    fixture.omit_ev_row = 0;
    source.user_data = &fixture;
    options.low_score_action = 0u;
    options.high_score_action = 1u;
    options.threshold_min = -1;
    options.threshold_max = 1;
    options.tie_action = 0;
    options.minimum_ev_coverage = 1.0;
    status = pe_strategy_scorecard_learn_v1(&source, &options, &permuted);
    assert(status == PE_STRATEGY_RULE_OK);
    assert(permuted.rows_with_ev == 3u && permuted.rows_without_ev == 1u);
    assert(permuted.mean_local_ev_loss <= 1e-12);

    /* Zero reach remains explicit; it cannot manufacture a feasible EV fit. */
    fixture.omit_ev_row = -1;
    zero_reach = fixture;
    for (size_t i = 0u; i < 4u; ++i)
        zero_reach.weights[i] = 0.0;
    source.user_data = &zero_reach;
    assert(pe_strategy_scorecard_learn_v1(&source, &options, &permuted) ==
           PE_STRATEGY_RULE_ERR_UNRESOLVED);

    /* Exhaustion is explicit and cannot produce a publishable model. */
    source.user_data = &fixture;
    options.max_search_states = 1u;
    status = pe_strategy_scorecard_learn_v1(&source, &options, &incomplete);
    assert(status == PE_STRATEGY_RULE_ERR_BUDGET);
    assert(!incomplete.complete && !incomplete.validation_status);
    assert(incomplete.budget_exhausted && incomplete.search_states_examined == 1u);

    /* A budget can expire before any candidate meets coverage; diagnostics
     * still report actual work even though there is no model to serialize. */
    options.tie_action = -1;
    options.minimum_ev_coverage = 1.0;
    options.max_search_states = 1u;
    assert(pe_strategy_scorecard_learn_v1(&source, &options,
                                          &no_feasible_budget) ==
           PE_STRATEGY_RULE_ERR_BUDGET);
    assert(no_feasible_budget.version == 0u);
    assert(no_feasible_budget.budget_exhausted);
    assert(no_feasible_budget.search_states_examined == 1u);

    /* Incompatible feature dimensions and non-binary actions are rejected. */
    options.max_search_states = 100u;
    options.predicate_keys = &impossible_key;
    options.predicate_count = 1u;
    source.feature_dimensions = PE_HF_DIM_PAIRS;
    {
        uint64_t unsupported = pe_hf_key(&features, PE_HF_DIM_MADE);
        options.predicate_keys = &unsupported;
        assert(pe_strategy_scorecard_learn_v1(&source, &options, &permuted) ==
               PE_STRATEGY_RULE_ERR_INVALID_INPUT);
    }
    options.predicate_keys = &pair_key;
    source.action_count = 3u;
    assert(pe_strategy_scorecard_learn_v1(&source, &options, &permuted) ==
           PE_STRATEGY_RULE_ERR_INVALID_INPUT);

    check_heldout_validation(board_mask);
    check_scorecard_profile_uses_independent_plo4_br();
    puts("test_pe_strategy_scorecard: OK");
    return 0;
}
