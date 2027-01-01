#include <poker_eval/solver/pe_strategy_rules_vector_adapter.h>

#include <math.h>
#include <string.h>

static pe_strategy_rule_vector_adapter_v1_t *adapter_from_user(void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *adapter =
        (pe_strategy_rule_vector_adapter_v1_t *)user;
    return adapter &&
                   (adapter->version == PE_STRATEGY_RULE_VECTOR_ADAPTER_VERSION_1 ||
                    adapter->version == PE_STRATEGY_RULE_VECTOR_ADAPTER_VERSION_2)
               ? adapter : NULL;
}

static int rule_vector_matching_rules(
    const pe_strategy_rule_vector_adapter_v1_t *adapter,
    const pe_strategy_context_v1_t *context,
    const pe_strategy_rule_result_v1_t **out_rules)
{
    *out_rules = NULL;
    if (adapter->version == PE_STRATEGY_RULE_VECTOR_ADAPTER_VERSION_1)
    {
        if (pe_strategy_context_v1_compare(&adapter->rules->context,
                                           context, NULL) ==
            PE_STRATEGY_CONTEXT_EXACT_MATCH)
            *out_rules = adapter->rules;
        return 0;
    }
    if (adapter->version == PE_STRATEGY_RULE_VECTOR_ADAPTER_VERSION_2)
    {
        const pe_strategy_rule_vector_adapter_v2_t *multi =
            (const pe_strategy_rule_vector_adapter_v2_t *)adapter;
        size_t first = 0u;
        size_t last = multi->rule_set_count;
        while (first < last)
        {
            size_t middle = first + (last - first) / 2u;
            int order = strcmp(
                multi->rule_sets[middle]->context.decision_context_hash,
                context->decision_context_hash);
            if (order < 0)
                first = middle + 1u;
            else
                last = middle;
        }
        if (first < multi->rule_set_count &&
            strcmp(multi->rule_sets[first]->context.decision_context_hash,
                   context->decision_context_hash) == 0)
        {
            if (pe_strategy_context_v1_compare(
                    &multi->rule_sets[first]->context, context, NULL) !=
                PE_STRATEGY_CONTEXT_EXACT_MATCH)
                return -1;
            *out_rules = multi->rule_sets[first];
        }
        return 0;
    }
    return -1;
}

static int rule_vector_is_chance(const void *state, void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (!a)
        return 0;
    return a->source_game->is_chance(state, a->source_game->user);
}

static uint16_t rule_vector_chance_outcome_count(const void *state, void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (!a)
        return 0u;
    return a->source_game->chance_outcome_count(state, a->source_game->user);
}

static double rule_vector_chance_outcome_weight(const void *state,
                                                uint16_t outcome, void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (!a)
        return 0.0;
    return a->source_game->chance_outcome_weight(
        state, outcome, a->source_game->user);
}

static const void *rule_vector_apply_chance(const void *state, int outcome,
                                            void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (!a)
        return NULL;
    return a->source_game->apply_chance(state, outcome, a->source_game->user);
}

static int rule_vector_is_terminal(const void *state, void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (!a)
        return 1;
    return a->source_game->is_terminal(state, a->source_game->user);
}

static int rule_vector_acting_player(const void *state, void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (!a)
        return -1;
    return a->source_game->acting_player(state, a->source_game->user);
}

static uint16_t rule_vector_action_count(const void *state, void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (!a)
        return 0u;
    return a->source_game->action_count(state, a->source_game->user);
}

static uint64_t rule_vector_infoset_key(const void *state, void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (!a)
        return 0u;
    return a->source_game->infoset_key(state, a->source_game->user);
}

static int rule_vector_valid_policy(const double *probabilities,
                                    uint16_t action_count)
{
    double sum = 0.0;
    if (!probabilities || action_count == 0u ||
        action_count > PE_HF_MAX_ACTIONS)
        return 0;
    for (uint16_t action = 0u; action < action_count; ++action)
    {
        if (!isfinite(probabilities[action]) || probabilities[action] < 0.0 ||
            probabilities[action] > 1.0)
            return 0;
        sum += probabilities[action];
    }
    return isfinite(sum) && fabs(sum - 1.0) <= 1e-8;
}

static int rule_vector_strategy(const void *state, uint64_t infoset_key,
                                uint16_t action, pe_value_vec_t *out,
                                void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    const pe_vector_game_t *source_game;
    uint16_t action_count;
    if (!a || !out || !out->v)
        return 1;
    source_game = a->source_game;
    action_count = source_game->action_count(state, source_game->user);
    if (action >= action_count || action_count == 0u ||
        action_count > PE_HF_MAX_ACTIONS || out->n != source_game->combo_count)
        return 1;
    for (pe_combo_id_t combo = 0u; combo < source_game->combo_count; ++combo)
    {
        pe_strategy_context_v1_t context;
        pe_hand_features_t features;
        double source_probabilities[PE_HF_MAX_ACTIONS];
        double resolved_probabilities[PE_HF_MAX_ACTIONS];
        const pe_strategy_rule_result_v1_t *rules;
        pe_strategy_rule_status_v1_t status;
        memset(&context, 0, sizeof(context));
        memset(&features, 0, sizeof(features));
        if (a->row(state, infoset_key, combo, &context, &features,
                   a->user_data) != 0)
            return 1;
        if (rule_vector_matching_rules(a, &context, &rules) != 0)
            return 1;
        if (rules)
        {
            if (action_count != rules->action_count ||
                context.legal_action_count != action_count)
                return 1;
            status = pe_strategy_rules_resolve_policy_v1(
                rules, &context, &features, NULL,
                PE_STRATEGY_RULE_FALLBACK_ABSTAIN,
                resolved_probabilities, PE_HF_MAX_ACTIONS, NULL, NULL, NULL);
            if (status == PE_STRATEGY_RULE_ERR_UNRESOLVED &&
                a->fallback == PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY)
            {
                if (!a->source_policy ||
                    a->source_policy(state, infoset_key, combo, action_count,
                                     source_probabilities, a->user_data) != 0)
                    return 1;
                if (!rule_vector_valid_policy(source_probabilities, action_count))
                    return 1;
                status = pe_strategy_rules_resolve_policy_v1(
                    rules, &context, &features, source_probabilities,
                    a->fallback,
                    resolved_probabilities, PE_HF_MAX_ACTIONS, NULL, NULL,
                    NULL);
            }
            if (status != PE_STRATEGY_RULE_OK)
                return 1;
        }
        else
        {
            if (a->fallback != PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY ||
                !a->source_policy ||
                a->source_policy(state, infoset_key, combo, action_count,
                                 source_probabilities, a->user_data) != 0 ||
                !rule_vector_valid_policy(source_probabilities, action_count))
                return 1;
            for (uint16_t fallback_action = 0u;
                 fallback_action < action_count; ++fallback_action)
                resolved_probabilities[fallback_action] =
                    source_probabilities[fallback_action];
        }
        out->v[combo] = resolved_probabilities[action];
    }
    return 0;
}

static const void *rule_vector_apply_action(const void *state, uint16_t action,
                                            void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (!a)
        return NULL;
    return a->source_game->apply_action(state, action, a->source_game->user);
}

static int rule_vector_terminal_values(const void *state,
                                       const pe_reach_vec_t *reach,
                                       pe_value_vec_t *out_values,
                                       uint8_t player_count, void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (!a)
        return 1;
    return a->source_game->terminal_values(
        state, reach, out_values, player_count, a->source_game->user);
}

static void rule_vector_release_state(const void *state, void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (a)
        a->source_game->release_state(state, a->source_game->user);
}

static int rule_vector_combo_compatible(const void *state, uint8_t player,
                                        pe_combo_id_t player_combo,
                                        uint8_t opponent,
                                        pe_combo_id_t opponent_combo,
                                        void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (!a)
        return 0;
    return a->source_game->combo_compatible(
        state, player, player_combo, opponent, opponent_combo,
        a->source_game->user);
}

static int rule_vector_combo_mass(const void *state,
                                  const pe_reach_vec_t *reach, uint8_t player,
                                  pe_value_vec_t *out_mass, void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (!a)
        return 1;
    return a->source_game->combo_mass(
        state, reach, player, out_mass, a->source_game->user);
}

static int rule_vector_combo_prior(uint8_t player, pe_combo_id_t combo,
                                   double *out_weight, void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (!a)
        return 1;
    return a->source_game->combo_prior(
        player, combo, out_weight, a->source_game->user);
}

static int rule_vector_combo_available(const void *state, uint8_t player,
                                       pe_combo_id_t combo, void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    return a ? a->source_game->combo_available(
        state, player, combo, a->source_game->user) : -1;
}

static double rule_vector_chance_denominator(const void *state, void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    return a ? a->source_game->chance_weight_denominator(state, a->source_game->user) : 0.0;
}

static uint64_t rule_vector_response_group(const void *state,
                                           uint64_t infoset_key,
                                           uint8_t player, pe_combo_id_t combo,
                                           void *user)
{
    pe_strategy_rule_vector_adapter_v1_t *a = adapter_from_user(user);
    if (!a)
        return 0u;
    return a->source_game->response_group(
        state, infoset_key, player, combo,
        a->source_game->response_group_user);
}

pe_strategy_rule_status_v1_t pe_strategy_rules_vector_adapter_init_v1(
    pe_strategy_rule_vector_adapter_v1_t *out_adapter,
    const pe_vector_game_t *source_game,
    const pe_strategy_rule_result_v1_t *rules,
    pe_strategy_rule_fallback_v1_t fallback,
    pe_strategy_rule_vector_row_v1_fn row,
    pe_strategy_rule_vector_source_policy_v1_fn source_policy,
    void *user_data)
{
    pe_strategy_rule_vector_adapter_v1_t adapter;
    if (!out_adapter || !source_game || !rules || !row ||
        !source_game->is_terminal || !source_game->acting_player ||
        !source_game->action_count || !source_game->infoset_key ||
        !source_game->apply_action || rules->version !=
            PE_STRATEGY_RULES_VERSION_1 || !rules->complete ||
        !pe_strategy_context_v1_is_complete(&rules->context) ||
        (rules->mode != PE_STRATEGY_RULE_MIXED_DISTRIBUTION &&
         rules->mode != PE_STRATEGY_RULE_DOMINANT_ACTION) ||
        rules->action_count == 0u ||
        rules->action_count > PE_HF_MAX_ACTIONS ||
        rules->candidate_count > rules->candidate_capacity ||
        (rules->candidate_count && !rules->candidates) ||
        (fallback != PE_STRATEGY_RULE_FALLBACK_ABSTAIN &&
         fallback != PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;

    memset(&adapter, 0, sizeof(adapter));
    adapter.version = PE_STRATEGY_RULE_VECTOR_ADAPTER_VERSION_1;
    adapter.source_game = source_game;
    adapter.rules = rules;
    adapter.fallback = fallback;
    adapter.row = row;
    adapter.source_policy = source_policy;
    adapter.user_data = user_data;
    adapter.game = *source_game;
    adapter.game.user = out_adapter;
    adapter.game.is_chance = source_game->is_chance ? rule_vector_is_chance : NULL;
    adapter.game.chance_outcome_count = source_game->chance_outcome_count
        ? rule_vector_chance_outcome_count : NULL;
    adapter.game.chance_outcome_weight = source_game->chance_outcome_weight
        ? rule_vector_chance_outcome_weight : NULL;
    adapter.game.apply_chance = source_game->apply_chance
        ? rule_vector_apply_chance : NULL;
    adapter.game.is_terminal = rule_vector_is_terminal;
    adapter.game.acting_player = rule_vector_acting_player;
    adapter.game.action_count = rule_vector_action_count;
    adapter.game.infoset_key = rule_vector_infoset_key;
    adapter.game.strategy = rule_vector_strategy;
    adapter.game.apply_action = rule_vector_apply_action;
    adapter.game.terminal_values = source_game->terminal_values
        ? rule_vector_terminal_values : NULL;
    adapter.game.release_state = source_game->release_state
        ? rule_vector_release_state : NULL;
    adapter.game.combo_compatible = source_game->combo_compatible
        ? rule_vector_combo_compatible : NULL;
    adapter.game.combo_mass = source_game->combo_mass
        ? rule_vector_combo_mass : NULL;
    adapter.game.combo_prior = source_game->combo_prior
        ? rule_vector_combo_prior : NULL;
    adapter.game.combo_available = source_game->combo_available
        ? rule_vector_combo_available : NULL;
    adapter.game.chance_weight_denominator = source_game->chance_weight_denominator
        ? rule_vector_chance_denominator : NULL;
    adapter.game.response_group = source_game->response_group
        ? rule_vector_response_group : NULL;
    adapter.game.response_group_user = source_game->response_group
        ? out_adapter : NULL;
    *out_adapter = adapter;
    out_adapter->game.user = out_adapter;
    return PE_STRATEGY_RULE_OK;
}

static int rule_vector_ruleset_valid(
    const pe_strategy_rule_result_v1_t *rules)
{
    return rules && rules->version == PE_STRATEGY_RULES_VERSION_1 &&
        rules->complete && !rules->budget_exhausted &&
        pe_strategy_context_v1_is_complete(&rules->context) &&
        (rules->mode == PE_STRATEGY_RULE_MIXED_DISTRIBUTION ||
         rules->mode == PE_STRATEGY_RULE_DOMINANT_ACTION) &&
        rules->action_count > 0u && rules->action_count <= PE_HF_MAX_ACTIONS &&
        rules->action_count == rules->context.legal_action_count &&
        rules->candidate_count <= rules->candidate_capacity &&
        (!rules->candidate_count || rules->candidates);
}

pe_strategy_rule_status_v1_t pe_strategy_rules_vector_adapter_init_v2(
    pe_strategy_rule_vector_adapter_v2_t *out_adapter,
    const pe_vector_game_t *source_game,
    const pe_strategy_rule_result_v1_t *const *rule_sets,
    size_t rule_set_count,
    pe_strategy_rule_fallback_v1_t fallback,
    pe_strategy_rule_vector_row_v1_fn row,
    pe_strategy_rule_vector_source_policy_v1_fn source_policy,
    void *user_data)
{
    pe_strategy_rule_vector_adapter_v2_t adapter;
    if (!out_adapter || !source_game || !rule_sets || rule_set_count == 0u ||
        !row || !source_game->is_terminal || !source_game->acting_player ||
        !source_game->action_count || !source_game->infoset_key ||
        !source_game->apply_action ||
        (fallback != PE_STRATEGY_RULE_FALLBACK_ABSTAIN &&
         fallback != PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY) ||
        (fallback == PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY && !source_policy))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;

    for (size_t i = 0u; i < rule_set_count; ++i)
    {
        if (!rule_vector_ruleset_valid(rule_sets[i]))
            return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
        if (i > 0u && strcmp(
                rule_sets[i - 1u]->context.decision_context_hash,
                rule_sets[i]->context.decision_context_hash) >= 0)
            return PE_STRATEGY_RULE_ERR_CONTEXT;
    }

    memset(&adapter, 0, sizeof(adapter));
    adapter.version = PE_STRATEGY_RULE_VECTOR_ADAPTER_VERSION_2;
    adapter.source_game = source_game;
    adapter.fallback = fallback;
    adapter.row = row;
    adapter.source_policy = source_policy;
    adapter.user_data = user_data;
    adapter.game = *source_game;
    adapter.game.user = out_adapter;
    adapter.game.is_chance = source_game->is_chance ? rule_vector_is_chance : NULL;
    adapter.game.chance_outcome_count = source_game->chance_outcome_count
        ? rule_vector_chance_outcome_count : NULL;
    adapter.game.chance_outcome_weight = source_game->chance_outcome_weight
        ? rule_vector_chance_outcome_weight : NULL;
    adapter.game.apply_chance = source_game->apply_chance
        ? rule_vector_apply_chance : NULL;
    adapter.game.is_terminal = rule_vector_is_terminal;
    adapter.game.acting_player = rule_vector_acting_player;
    adapter.game.action_count = rule_vector_action_count;
    adapter.game.infoset_key = rule_vector_infoset_key;
    adapter.game.strategy = rule_vector_strategy;
    adapter.game.apply_action = rule_vector_apply_action;
    adapter.game.terminal_values = source_game->terminal_values
        ? rule_vector_terminal_values : NULL;
    adapter.game.release_state = source_game->release_state
        ? rule_vector_release_state : NULL;
    adapter.game.combo_compatible = source_game->combo_compatible
        ? rule_vector_combo_compatible : NULL;
    adapter.game.combo_mass = source_game->combo_mass
        ? rule_vector_combo_mass : NULL;
    adapter.game.combo_prior = source_game->combo_prior
        ? rule_vector_combo_prior : NULL;
    adapter.game.combo_available = source_game->combo_available
        ? rule_vector_combo_available : NULL;
    adapter.game.chance_weight_denominator = source_game->chance_weight_denominator
        ? rule_vector_chance_denominator : NULL;
    adapter.game.response_group = source_game->response_group
        ? rule_vector_response_group : NULL;
    adapter.game.response_group_user = source_game->response_group
        ? out_adapter : NULL;
    adapter.rule_sets = rule_sets;
    adapter.rule_set_count = rule_set_count;
    *out_adapter = adapter;
    out_adapter->game.user = out_adapter;
    return PE_STRATEGY_RULE_OK;
}
