#include <poker_eval/solver/pe_strategy_rules.h>
#include <poker_eval/solver/pe_strategy_rules_vector_adapter.h>
#include <poker_eval/solver/pe_plo4_cert_strategy_rules_adapter.h>
#include <poker_eval/solver/pe_best_response.h>
#include <poker_eval/solver/pe_traversal.h>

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

typedef struct toy_state_t {
    uint8_t terminal;
    uint8_t context_tag;
    uint16_t action;
    uint16_t action_count;
} toy_state_t;

typedef struct toy_game_t {
    toy_state_t states[4];
    double policy[3];
    int complete_policy;
    const pe_strategy_rule_result_v1_t *rules;
    pe_strategy_context_v1_t context;
    pe_hand_features_t features;
    double source_policy[2];
    pe_strategy_rule_fallback_v1_t fallback;
} toy_game_t;

static int toy_is_terminal(const void *state, void *user)
{
    (void)user;
    return ((const toy_state_t *)state)->terminal;
}

static int toy_acting_player(const void *state, void *user)
{
    (void)state;
    (void)user;
    return 0;
}

static uint16_t toy_action_count(const void *state, void *user)
{
    (void)user;
    const toy_state_t *toy = (const toy_state_t *)state;
    return toy->terminal ? 0u : (toy->action_count ? toy->action_count : 2u);
}

static uint64_t toy_infoset_key(const void *state, void *user)
{
    (void)state;
    (void)user;
    return 1u;
}

static int toy_strategy(const void *state, uint64_t infoset, uint16_t action,
                        pe_value_vec_t *out, void *user)
{
    toy_game_t *game = (toy_game_t *)user;
    double probabilities[2];
    (void)state;
    (void)infoset;
    if (action >= 2u || !out || out->n != 1u)
        return 1;
    if (game->rules)
    {
        if (pe_strategy_rules_resolve_policy_v1(
                game->rules, &game->context, &game->features,
                game->source_policy, game->fallback, probabilities, 2u,
                NULL, NULL, NULL) != PE_STRATEGY_RULE_OK)
            return 1;
        out->v[0] = probabilities[action];
        return 0;
    }
    if (!game->complete_policy)
        return 1;
    out->v[0] = game->policy[action];
    return 0;
}

static const void *toy_apply_action(const void *state, uint16_t action,
                                    void *user)
{
    toy_game_t *game = (toy_game_t *)user;
    (void)state;
    if (action >= 3u)
        return NULL;
    game->states[action + 1u].terminal = 1u;
    game->states[action + 1u].action = action;
    return &game->states[action + 1u];
}

static int toy_terminal_values(const void *state, const pe_reach_vec_t *reach,
                               pe_value_vec_t *out, uint8_t players,
                               void *user)
{
    const toy_state_t *terminal = (const toy_state_t *)state;
    const double payoff[] = {1.0, 4.0, 2.0};
    (void)reach;
    (void)user;
    if (!terminal->terminal || players != 2u || out[0].n != 1u ||
        out[1].n != 1u || terminal->action >= 3u)
        return 1;
    out[0].v[0] = payoff[terminal->action];
    out[1].v[0] = -payoff[terminal->action];
    return 0;
}

static void check_rule_simplification_with_exact_game_oracle(
    const double source_policy[2], const double simplified_policy[2])
{
    toy_game_t state;
    pe_vector_game_t game;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();
    pe_exploitability_vector_result_t source_result, simplified_result;

    memset(&state, 0, sizeof(state));
    state.policy[0] = source_policy[0];
    state.policy[1] = source_policy[1];
    state.complete_policy = 1;
    memset(&game, 0, sizeof(game));
    game.root = &state.states[0];
    game.user = &state;
    game.player_count = 2u;
    game.combo_count = 1u;
    game.is_terminal = toy_is_terminal;
    game.acting_player = toy_acting_player;
    game.action_count = toy_action_count;
    game.infoset_key = toy_infoset_key;
    game.strategy = toy_strategy;
    game.apply_action = toy_apply_action;
    game.terminal_values = toy_terminal_values;

    assert(pe_exploitability_vector(&game, &config, &source_result) ==
           PE_SOLVER_OK);
    assert(fabs(source_result.policy_value[0] - 1.6) < 1e-12);
    assert(fabs(source_result.br_gap[0] - 2.4) < 1e-12);

    state.policy[0] = simplified_policy[0];
    state.policy[1] = simplified_policy[1];
    assert(pe_exploitability_vector(&game, &config, &simplified_result) ==
           PE_SOLVER_OK);
    assert(fabs(simplified_result.policy_value[0] - 1.0) < 1e-12);
    assert(fabs(simplified_result.br_gap[0] - 3.0) < 1e-12);
    assert(simplified_result.br_gap[0] > source_result.br_gap[0]);
}

static void check_incomplete_profile_cannot_publish_exploitability(void)
{
    toy_game_t state = {0};
    pe_vector_game_t game = {0};
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();
    pe_exploitability_vector_result_t result = {0};

    state.policy[0] = 0.5;
    state.policy[1] = 0.5;
    state.complete_policy = 0;
    game.root = &state.states[0];
    game.user = &state;
    game.player_count = 2u;
    game.combo_count = 1u;
    game.is_terminal = toy_is_terminal;
    game.acting_player = toy_acting_player;
    game.action_count = toy_action_count;
    game.infoset_key = toy_infoset_key;
    game.strategy = toy_strategy;
    game.apply_action = toy_apply_action;
    game.terminal_values = toy_terminal_values;
    result.policy_value[0] = 123.0;
    result.br_gap[0] = 456.0;
    result.exploitability_raw = 789.0;

    assert(pe_exploitability_vector(&game, &config, &result) ==
           PE_SOLVER_ERR_INVALID_STATE);
    assert(result.policy_value[0] == 123.0);
    assert(result.br_gap[0] == 456.0);
    assert(result.exploitability_raw == 789.0);
}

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

static int toy_rule_row(const void *state, uint64_t infoset_key,
                        pe_combo_id_t combo,
                        pe_strategy_context_v1_t *out_context,
                        pe_hand_features_t *out_features, void *user_data)
{
    const toy_game_t *game = (const toy_game_t *)user_data;
    (void)state;
    (void)infoset_key;
    if (!game || combo != 0u || !out_context || !out_features)
        return 1;
    *out_context = game->context;
    const toy_state_t *node = (const toy_state_t *)state;
    if (node->context_tag == 2u || node->action_count == 3u)
    {
        out_context->legal_action_count = 3u;
        set_hash(out_context->decision_context_hash, 99u);
        set_hash(out_context->legal_actions_hash, 100u);
    }
    else if (node->context_tag == 3u)
        set_hash(out_context->decision_context_hash, 101u);
    *out_features = game->features;
    return 0;
}

static int toy_source_policy(const void *state, uint64_t infoset_key,
                             pe_combo_id_t combo, uint32_t action_count,
                             double *out_probabilities, void *user_data)
{
    const toy_game_t *game = (const toy_game_t *)user_data;
    (void)state;
    (void)infoset_key;
    if (!game || combo != 0u || (action_count != 2u && action_count != 3u) ||
        !out_probabilities || !game->complete_policy)
        return 1;
    if (action_count == 3u)
    {
        out_probabilities[0] = 0.25;
        out_probabilities[1] = 0.25;
        out_probabilities[2] = 0.5;
    }
    else
    {
        out_probabilities[0] = game->source_policy[0];
        out_probabilities[1] = game->source_policy[1];
    }
    return 0;
}

static void check_resolved_profile_with_exact_game_oracle(void)
{
    toy_game_t state = {0};
    pe_strategy_rule_candidate_v1_t candidate = {0};
    pe_strategy_rule_result_v1_t rules = {0};
    pe_hf_board_t board;
    pe_vector_game_t game = {0};
    pe_strategy_rule_vector_adapter_v1_t adapter;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();
    pe_exploitability_vector_result_t result = {0};
    double unresolved[2] = {11.0, 22.0};
    uint8_t applied = 7u, conflict = 9u;
    size_t overlaps = 13u;
    const mask_t hand = ((mask_t)1u << 0u) | ((mask_t)1u << 13u) |
                       ((mask_t)1u << 26u) | ((mask_t)1u << 39u);

    make_context(&state.context);
    assert(pe_hf_board_prepare(0u, &board) == PE_SOLVER_OK);
    assert(pe_hand_features_compute(&board, hand, &state.features) ==
           PE_SOLVER_OK);
    candidate.qualifies = 1u;
    candidate.support_weight = 1.0;
    candidate.dominant_action = 1;
    candidate.mean_action_probability[1] = 1.0;
    rules.version = PE_STRATEGY_RULES_VERSION_1;
    rules.mode = PE_STRATEGY_RULE_MIXED_DISTRIBUTION;
    rules.context = state.context;
    rules.action_count = 2u;
    rules.complete = 1u;
    rules.candidate_count = 1u;
    rules.candidate_capacity = 1u;
    rules.candidates = &candidate;
    state.rules = &rules;
    state.complete_policy = 1;
    state.source_policy[0] = 0.5;
    state.source_policy[1] = 0.5;
    state.fallback = PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY;

    game.root = &state.states[0];
    game.user = &state;
    game.player_count = 2u;
    game.combo_count = 1u;
    game.is_terminal = toy_is_terminal;
    game.acting_player = toy_acting_player;
    game.action_count = toy_action_count;
    game.infoset_key = toy_infoset_key;
    game.strategy = toy_strategy;
    game.apply_action = toy_apply_action;
    game.terminal_values = toy_terminal_values;

    assert(pe_strategy_rules_vector_adapter_init_v1(
               &adapter, &game, &rules,
               PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY, toy_rule_row,
               NULL, &state) == PE_STRATEGY_RULE_OK);
    assert(pe_exploitability_vector(&adapter.game, &config, &result) ==
           PE_SOLVER_OK);
    assert(fabs(result.policy_value[0] - 4.0) < 1e-12);
    assert(fabs(result.br_gap[0]) < 1e-12);

    candidate.qualifies = 0u;
    state.fallback = PE_STRATEGY_RULE_FALLBACK_ABSTAIN;
    assert(pe_strategy_rules_resolve_policy_v1(
               &rules, &state.context, &state.features, state.source_policy,
               state.fallback, unresolved, 2u, &applied, &overlaps,
               &conflict) == PE_STRATEGY_RULE_ERR_UNRESOLVED);
    assert(unresolved[0] == 11.0 && unresolved[1] == 22.0);
    assert(applied == 7u && overlaps == 13u && conflict == 9u);

    state.fallback = PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY;
    assert(pe_strategy_rules_vector_adapter_init_v1(
               &adapter, &game, &rules,
               PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY, toy_rule_row,
               toy_source_policy, &state) == PE_STRATEGY_RULE_OK);
    assert(pe_exploitability_vector(&adapter.game, &config, &result) ==
           PE_SOLVER_OK);
    assert(fabs(result.policy_value[0] - 2.5) < 1e-12);
    assert(fabs(result.br_gap[0] - 1.5) < 1e-12);

    state.fallback = PE_STRATEGY_RULE_FALLBACK_ABSTAIN;
    assert(pe_strategy_rules_vector_adapter_init_v1(
               &adapter, &game, &rules, state.fallback, toy_rule_row, NULL,
               &state) == PE_STRATEGY_RULE_OK);
    result.policy_value[0] = 123.0;
    result.br_gap[0] = 456.0;
    result.exploitability_raw = 789.0;
    assert(pe_exploitability_vector(&adapter.game, &config, &result) ==
           PE_SOLVER_ERR_INVALID_STATE);
    assert(result.policy_value[0] == 123.0);
    assert(result.br_gap[0] == 456.0);
    assert(result.exploitability_raw == 789.0);
}

static void check_source_fallback_across_context_and_action_count(void)
{
    toy_game_t state = {0};
    pe_strategy_rule_result_v1_t rules = {0};
    pe_vector_game_t game = {0};
    pe_strategy_rule_vector_adapter_v1_t adapter;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();
    pe_exploitability_vector_result_t result = {0};

    make_context(&state.context);
    rules.version = PE_STRATEGY_RULES_VERSION_1;
    rules.mode = PE_STRATEGY_RULE_MIXED_DISTRIBUTION;
    rules.context = state.context;
    rules.action_count = 2u;
    rules.complete = 1u;
    state.complete_policy = 1;
    state.states[0].action_count = 3u;

    game.root = &state.states[0];
    game.user = &state;
    game.player_count = 2u;
    game.combo_count = 1u;
    game.is_terminal = toy_is_terminal;
    game.acting_player = toy_acting_player;
    game.action_count = toy_action_count;
    game.infoset_key = toy_infoset_key;
    game.strategy = toy_strategy;
    game.apply_action = toy_apply_action;
    game.terminal_values = toy_terminal_values;

    assert(pe_strategy_rules_vector_adapter_init_v1(
               &adapter, &game, &rules,
               PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY, toy_rule_row,
               toy_source_policy, &state) == PE_STRATEGY_RULE_OK);
    assert(pe_exploitability_vector(&adapter.game, &config, &result) ==
           PE_SOLVER_OK);
    assert(fabs(result.policy_value[0] - 2.25) < 1e-12);

    /* A missing source callback is acceptable until a context needs fallback. */
    assert(pe_strategy_rules_vector_adapter_init_v1(
               &adapter, &game, &rules,
               PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY, toy_rule_row,
               NULL, &state) == PE_STRATEGY_RULE_OK);
    assert(pe_exploitability_vector(&adapter.game, &config, &result) ==
           PE_SOLVER_ERR_INVALID_STATE);
}

static void check_multicontext_profile_routing(void)
{
    toy_game_t state = {0};
    pe_strategy_context_v1_t second_context;
    pe_strategy_rule_candidate_v1_t candidates[2] = {{0}};
    pe_strategy_rule_result_v1_t rule_sets_storage[2] = {{0}};
    const pe_strategy_rule_result_v1_t *rule_sets[2];
    pe_vector_game_t game = {0};
    pe_strategy_rule_vector_adapter_v2_t adapter;
    double output_values[1] = {0.0};
    pe_value_vec_t output = {.v = output_values, .n = 1u};

    make_context(&state.context);
    second_context = state.context;
    second_context.legal_action_count = 3u;
    set_hash(second_context.decision_context_hash, 99u);
    set_hash(second_context.legal_actions_hash, 100u);

    candidates[0].qualifies = 1u;
    candidates[0].support_weight = 1.0;
    candidates[0].dominant_action = 0;
    candidates[0].mean_action_probability[0] = 1.0;
    candidates[1].qualifies = 1u;
    candidates[1].support_weight = 1.0;
    candidates[1].dominant_action = 2;
    candidates[1].mean_action_probability[2] = 1.0;

    rule_sets_storage[0].version = PE_STRATEGY_RULES_VERSION_1;
    rule_sets_storage[0].mode = PE_STRATEGY_RULE_MIXED_DISTRIBUTION;
    rule_sets_storage[0].context = state.context;
    rule_sets_storage[0].action_count = 2u;
    rule_sets_storage[0].complete = 1u;
    rule_sets_storage[0].candidate_count = 1u;
    rule_sets_storage[0].candidate_capacity = 1u;
    rule_sets_storage[0].candidates = &candidates[0];
    rule_sets_storage[1].version = PE_STRATEGY_RULES_VERSION_1;
    rule_sets_storage[1].mode = PE_STRATEGY_RULE_MIXED_DISTRIBUTION;
    rule_sets_storage[1].context = second_context;
    rule_sets_storage[1].action_count = 3u;
    rule_sets_storage[1].complete = 1u;
    rule_sets_storage[1].candidate_count = 1u;
    rule_sets_storage[1].candidate_capacity = 1u;
    rule_sets_storage[1].candidates = &candidates[1];
    rule_sets[0] = &rule_sets_storage[0];
    rule_sets[1] = &rule_sets_storage[1];

    state.features.hole_count = 4u;
    state.complete_policy = 1;
    state.source_policy[0] = 0.25;
    state.source_policy[1] = 0.75;
    game.root = &state.states[0];
    game.user = &state;
    game.player_count = 2u;
    game.combo_count = 1u;
    game.is_terminal = toy_is_terminal;
    game.acting_player = toy_acting_player;
    game.action_count = toy_action_count;
    game.infoset_key = toy_infoset_key;
    game.strategy = toy_strategy;
    game.apply_action = toy_apply_action;
    game.terminal_values = toy_terminal_values;

    assert(pe_strategy_rules_vector_adapter_init_v2(
               &adapter, &game, rule_sets, 2u,
               PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY, toy_rule_row,
               toy_source_policy, &state) == PE_STRATEGY_RULE_OK);
    assert(adapter.game.strategy(&state.states[0], 1u, 0u, &output,
                                 adapter.game.user) == 0);
    assert(fabs(output_values[0] - 1.0) < 1e-12);

    state.states[1].action_count = 3u;
    state.states[1].context_tag = 2u;
    output_values[0] = 0.0;
    assert(adapter.game.strategy(&state.states[1], 2u, 2u, &output,
                                 adapter.game.user) == 0);
    assert(fabs(output_values[0] - 1.0) < 1e-12);

    state.states[2].action_count = 2u;
    state.states[2].context_tag = 3u;
    output_values[0] = 0.0;
    assert(adapter.game.strategy(&state.states[2], 3u, 1u, &output,
                                 adapter.game.user) == 0);
    assert(fabs(output_values[0] - 0.75) < 1e-12);

    assert(pe_strategy_rules_vector_adapter_init_v2(
               &adapter, &game, rule_sets, 2u,
               PE_STRATEGY_RULE_FALLBACK_ABSTAIN, toy_rule_row,
               NULL, &state) == PE_STRATEGY_RULE_OK);
    assert(adapter.game.strategy(&state.states[2], 3u, 1u, &output,
                                 adapter.game.user) != 0);

    rule_sets[0] = &rule_sets_storage[1];
    rule_sets[1] = &rule_sets_storage[0];
    assert(pe_strategy_rules_vector_adapter_init_v2(
               &adapter, &game, rule_sets, 2u,
               PE_STRATEGY_RULE_FALLBACK_ABSTAIN, toy_rule_row,
               NULL, &state) == PE_STRATEGY_RULE_ERR_CONTEXT);
}

static int all_action_one_strategy(void *user, uint16_t infoset,
                                   uint16_t action, pe_value_vec_t *out)
{
    (void)user;
    (void)infoset;
    if (!out || action >= PE_PLO4_CERT_ACTION_COUNT)
        return 1;
    for (size_t combo = 0u; combo < out->n; ++combo)
        out->v[combo] = action == 1u ? 1.0 : 0.0;
    return 0;
}

static int empty_plo4_features(
    uint16_t infoset, pe_combo_id_t combo, mask_t hand, mask_t board,
    const pe_strategy_context_v1_t *context,
    pe_hand_features_t *out_features, void *user_data)
{
    (void)infoset;
    (void)combo;
    (void)hand;
    (void)board;
    (void)user_data;
    if (!context || !out_features)
        return 1;
    memset(out_features, 0, sizeof(*out_features));
    return 0;
}

static int features_match_absolute_actor(
    uint16_t infoset, pe_combo_id_t combo, mask_t hand, mask_t board,
    const pe_strategy_context_v1_t *context,
    pe_hand_features_t *out_features, void *user_data)
{
    const pe_omaha_range_t *ranges = (const pe_omaha_range_t *)user_data;
    uint8_t player;
    (void)board;

    if (!ranges || !context || !out_features || infoset >= 4u ||
        context->acting_seat != (uint8_t)(infoset >> 1u))
        return 1;
    player = (uint8_t)(infoset >> 1u);
    if ((size_t)combo >= ranges[player].count ||
        ranges[player].combos[combo].cards != hand)
        return 1;
    memset(out_features, 0, sizeof(*out_features));
    return 0;
}

static void check_plo4_rule_adapter_uses_original_certifier(void)
{
    pe_plo4_cert_strategy_rules_adapter_v1_t adapter;
    pe_plo4_cert_result_t source_result = {0};
    pe_plo4_cert_result_t resolved_result = {0};
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();
    pe_plo4_cert_spec_t source_spec = {0};
    pe_omaha_range_t ranges[2] = {0};
    pe_omaha_combo_t combos[3];
    pe_strategy_rule_result_v1_t rules[PE_PLO4_CERT_INFOSET_COUNT] = {0};
    pe_strategy_rule_candidate_v1_t candidates[PE_PLO4_CERT_INFOSET_COUNT] =
        {{0}};

    memset(combos, 0, sizeof(combos));
    combos[0].cards = ((mask_t)0xfu << 5u);
    combos[0].weight = 1.0;
    combos[1].cards = ((mask_t)0xfu << 9u);
    combos[1].weight = 1.0;
    combos[2].cards = ((mask_t)0xfu << 13u);
    combos[2].weight = 1.0;
    ranges[0].combos = &combos[0];
    ranges[0].count = 1u;
    ranges[1].combos = &combos[1];
    ranges[1].count = 2u;
    source_spec.board = (mask_t)0x1fu;
    source_spec.ranges = ranges;
    source_spec.pot = 10.0;
    source_spec.invested[0] = 5.0;
    source_spec.invested[1] = 5.0;
    source_spec.stacks[0] = 5.0;
    source_spec.stacks[1] = 5.0;
    source_spec.bet_size = 5.0;
    source_spec.big_blind = 2.0;
    source_spec.strategy = all_action_one_strategy;
    source_spec.first_to_act = 0u;

    for (uint16_t infoset = 0u;
         infoset < PE_PLO4_CERT_INFOSET_COUNT; ++infoset)
    {
        pe_strategy_context_v1_t *context = &rules[infoset].context;
        make_context(context);
        context->seat_count = 2u;
        context->acting_seat = (uint8_t)(infoset >> 1u);
        context->board_card_count = 5u;
        context->board_mask = (uint64_t)source_spec.board;
        context->legal_action_count = PE_PLO4_CERT_ACTION_COUNT;
        set_hash(context->decision_context_hash, 100u + infoset);
        set_hash(context->ordered_history_hash, 200u + infoset);
        set_hash(context->seat_state_hash, 300u + infoset);
        set_hash(context->pot_commitments_stacks_hash, 400u + infoset);
        set_hash(context->legal_actions_hash, infoset & 1u ? 12u : 11u);

        candidates[infoset].qualifies = 1u;
        candidates[infoset].support_weight = 1.0;
        candidates[infoset].mean_action_probability[1] = 1.0;
        rules[infoset].version = PE_STRATEGY_RULES_VERSION_1;
        rules[infoset].mode = PE_STRATEGY_RULE_MIXED_DISTRIBUTION;
        rules[infoset].action_count = PE_PLO4_CERT_ACTION_COUNT;
        rules[infoset].complete = 1u;
        rules[infoset].candidate_count = 1u;
        rules[infoset].candidate_capacity = 1u;
        rules[infoset].candidates = &candidates[infoset];
    }

    assert(pe_plo4_cert_evaluate(&source_spec, &config, &source_result) ==
           PE_SOLVER_OK);
    assert(pe_plo4_cert_strategy_rules_adapter_init_v1(
               &adapter, &source_spec, rules,
               PE_STRATEGY_RULE_FALLBACK_ABSTAIN, 0u,
               features_match_absolute_actor,
               ranges) == PE_STRATEGY_RULE_OK);
    assert(pe_plo4_cert_evaluate(&adapter.spec, &config, &resolved_result) ==
           PE_SOLVER_OK);
    assert(resolved_result.verdict == PE_PLO4_CERT_VERDICT_CERTIFIED);
    assert(fabs(resolved_result.policy_value[0] - source_result.policy_value[0]) <
           1e-12);
    assert(fabs(resolved_result.br_gap[0] - source_result.br_gap[0]) < 1e-12);
    assert(fabs(resolved_result.nashconv - source_result.nashconv) < 1e-12);

    /* A resolved all-check/fold simplification must be measured against the
     * same PLO4 game as the frozen source policy; the independent best
     * response must expose the economic cost of the changed rule profile. */
    for (uint16_t infoset = 0u;
         infoset < PE_PLO4_CERT_INFOSET_COUNT; ++infoset)
    {
        candidates[infoset].mean_action_probability[0] = 1.0;
        candidates[infoset].mean_action_probability[1] = 0.0;
    }
    assert(pe_plo4_cert_strategy_rules_adapter_init_v1(
               &adapter, &source_spec, rules,
               PE_STRATEGY_RULE_FALLBACK_ABSTAIN, 0u,
               features_match_absolute_actor,
               ranges) == PE_STRATEGY_RULE_OK);
    assert(pe_plo4_cert_evaluate(&adapter.spec, &config, &resolved_result) ==
           PE_SOLVER_OK);
    assert(resolved_result.verdict == PE_PLO4_CERT_VERDICT_CERTIFIED);
    assert(resolved_result.nashconv > source_result.nashconv + 1e-8);
    assert(fabs(resolved_result.policy_value[0] - source_result.policy_value[0]) >
           1e-8);
    for (uint16_t infoset = 0u;
         infoset < PE_PLO4_CERT_INFOSET_COUNT; ++infoset)
    {
        candidates[infoset].mean_action_probability[0] = 0.0;
        candidates[infoset].mean_action_probability[1] = 1.0;
    }

    candidates[1].qualifies = 0u;
    assert(pe_plo4_cert_strategy_rules_adapter_init_v1(
               &adapter, &source_spec, rules,
               PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY, 0u,
               features_match_absolute_actor, ranges) ==
           PE_STRATEGY_RULE_ERR_INVALID_INPUT);
    assert(pe_plo4_cert_strategy_rules_adapter_init_v1(
               &adapter, &source_spec, rules,
               PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY,
               PE_PLO4_CERT_ACTION_COUNT * 2u * sizeof(double),
               empty_plo4_features, NULL) == PE_STRATEGY_RULE_OK);
    assert(pe_plo4_cert_evaluate(&adapter.spec, &config, &resolved_result) ==
           PE_SOLVER_OK);
    assert(fabs(resolved_result.policy_value[0] - source_result.policy_value[0]) <
           1e-12);

    assert(pe_plo4_cert_strategy_rules_adapter_init_v1(
               &adapter, &source_spec, rules,
               PE_STRATEGY_RULE_FALLBACK_ABSTAIN, 0u,
               features_match_absolute_actor,
               ranges) == PE_STRATEGY_RULE_OK);
    assert(pe_plo4_cert_evaluate(&adapter.spec, &config, &resolved_result) !=
           PE_SOLVER_OK);
    assert(resolved_result.verdict != PE_PLO4_CERT_VERDICT_CERTIFIED);
    candidates[1].qualifies = 1u;

    /* Absolute info sets retain the same actor when the first-to-act seat
     * changes. Unequal ranges make a routing error visible to the callback. */
    source_spec.first_to_act = 1u;
    assert(pe_plo4_cert_strategy_rules_adapter_init_v1(
               &adapter, &source_spec, rules,
               PE_STRATEGY_RULE_FALLBACK_ABSTAIN, 0u,
               features_match_absolute_actor,
               ranges) == PE_STRATEGY_RULE_OK);
    assert(pe_plo4_cert_evaluate(&adapter.spec, &config, &resolved_result) ==
           PE_SOLVER_OK);

    rules[3].context.acting_seat = 0u;
    assert(pe_plo4_cert_strategy_rules_adapter_init_v1(
               &adapter, &source_spec, rules,
               PE_STRATEGY_RULE_FALLBACK_ABSTAIN, 0u,
               empty_plo4_features,
               NULL) == PE_STRATEGY_RULE_ERR_CONTEXT);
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
        /* Source vocabulary: action 0 = raise, action 1 = fold. */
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
    pe_strategy_rule_fallback_summary_v1_t fallback_summary;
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
    assert(fabs(candidates[0].mean_action_probability[0] - 0.8) < 1e-12);
    assert(fabs(candidates[0].dominant_combo_fraction[0] - 1.0) < 1e-12);

    assert(pe_strategy_rules_evaluate_source_v1(&source, &result,
                                                &evaluation) ==
           PE_STRATEGY_RULE_OK);
    assert(evaluation.complete && evaluation.rows_read == 3u);
    assert(evaluation.rows_covered == 3u);
    assert(evaluation.rows_abstained == 0u);
    assert(evaluation.rows_positive_reach == 2u);
    assert(evaluation.rows_positive_reach_covered == 2u);
    assert(evaluation.rows_with_overlap == 3u);
    assert(evaluation.overlap_matches > 0u);
    assert(fabs(evaluation.covered_reach_weight - 2.0) < 1e-12);
    assert(fabs(evaluation.source_action_mass_covered[0] - 1.6) < 1e-12);
    assert(fabs(evaluation.source_action_mass_covered[1] - 0.4) < 1e-12);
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
    check_rule_simplification_with_exact_game_oracle(
        fixture.probabilities[0], probabilities);
    check_incomplete_profile_cannot_publish_exploitability();
    check_resolved_profile_with_exact_game_oracle();
    check_source_fallback_across_context_and_action_count();
    check_multicontext_profile_routing();
    check_plo4_rule_adapter_uses_original_certifier();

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
    assert(fabs(evaluation.actions[0].uncovered_source_action_mass - 1.6) <
           1e-12);
    assert(fabs(evaluation.actions[1].uncovered_source_action_mass - 0.4) <
           1e-12);
    assert(fabs(evaluation.total_reach_weight - 2.0) < 1e-12);
    assert(fabs(evaluation.abstained_reach_weight - 2.0) < 1e-12);
    assert(!evaluation.total_variation_defined);
    assert(evaluation.actions[0].recall_defined);
    assert(fabs(evaluation.actions[0].recall) < 1e-12);
    assert(!evaluation.conditional_ev_rule_metrics_defined);
    assert(pe_strategy_rules_summarize_fallback_v1(
               &evaluation, PE_STRATEGY_RULE_FALLBACK_ABSTAIN,
               &fallback_summary) ==
           PE_STRATEGY_RULE_OK);
    assert(!fallback_summary.complete);
    assert(fallback_summary.rows_resolved == 0u &&
           fallback_summary.rows_fallback == 0u);
    assert(!fallback_summary.total_variation_defined);
    assert(pe_strategy_rules_summarize_fallback_v1(
               &evaluation, PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY,
               &fallback_summary) == PE_STRATEGY_RULE_OK);
    assert(fallback_summary.complete);
    assert(fallback_summary.rows_resolved == 3u &&
           fallback_summary.rows_fallback == 3u);
    assert(fabs(fallback_summary.resolved_reach_weight - 2.0) < 1e-12);
    assert(fabs(fallback_summary.fallback_reach_weight - 2.0) < 1e-12);
    assert(fallback_summary.total_variation_defined);
    assert(fabs(fallback_summary.resolved_weighted_total_variation) < 1e-12);

    assert(pe_strategy_rules_extract_v1(&source, &options, candidates, 1u,
                                        &result) == PE_STRATEGY_RULE_ERR_BUDGET);
    assert(result.budget_exhausted);
    assert(!result.complete);

    test_position_threshold_preserves_fold_mass(&context, &fixture, &source,
                                                &options);

    puts("test_pe_strategy_rules: OK");
    return 0;
}
