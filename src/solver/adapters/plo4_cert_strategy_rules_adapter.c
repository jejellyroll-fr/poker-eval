#include <poker_eval/solver/pe_plo4_cert_strategy_rules_adapter.h>

#include <stdlib.h>
#include <string.h>

static int same_hash(const char *left, const char *right)
{
    return left && right && strcmp(left, right) == 0;
}

static uint8_t expected_actor(uint8_t first_to_act, uint16_t infoset)
{
    if (infoset == 0u)
        return first_to_act;
    if (infoset == 1u || infoset == 2u)
        return (uint8_t)(1u - first_to_act);
    return first_to_act;
}

static pe_strategy_rule_status_v1_t validate_rules(
    const pe_plo4_cert_spec_t *spec,
    const pe_strategy_rule_result_v1_t rules[PE_PLO4_CERT_INFOSET_COUNT])
{
    const pe_strategy_context_v1_t *base;

    if (!spec || !rules || spec->first_to_act > 1u)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    base = &rules[0].context;
    for (uint16_t infoset = 0u;
         infoset < PE_PLO4_CERT_INFOSET_COUNT; ++infoset)
    {
        const pe_strategy_rule_result_v1_t *rule = &rules[infoset];
        const pe_strategy_context_v1_t *context = &rule->context;

        if (rule->version != PE_STRATEGY_RULES_VERSION_1 || !rule->complete ||
            rule->action_count != PE_PLO4_CERT_ACTION_COUNT ||
            !pe_strategy_context_v1_is_complete(context) ||
            context->acting_seat != expected_actor(spec->first_to_act, infoset) ||
            context->seat_count != 2u ||
            context->legal_action_count != PE_PLO4_CERT_ACTION_COUNT ||
            context->board_card_count != (uint32_t)mask_popcount(spec->board) ||
            context->board_mask != (uint64_t)spec->board ||
            (rule->mode != PE_STRATEGY_RULE_MIXED_DISTRIBUTION &&
             rule->mode != PE_STRATEGY_RULE_DOMINANT_ACTION) ||
            rule->candidate_count > rule->candidate_capacity ||
            (rule->candidate_count > 0u && !rule->candidates))
            return PE_STRATEGY_RULE_ERR_CONTEXT;
        if (infoset > 0u &&
            (!same_hash(context->canonical_game_hash,
                        base->canonical_game_hash) ||
             !same_hash(context->game_tree_hash, base->game_tree_hash) ||
             !same_hash(context->frozen_policy_hash, base->frozen_policy_hash) ||
             !same_hash(context->range_provenance_hash,
                        base->range_provenance_hash) ||
             !same_hash(context->chance_provenance_hash,
                        base->chance_provenance_hash)))
            return PE_STRATEGY_RULE_ERR_CONTEXT;
        for (uint16_t earlier = 0u; earlier < infoset; ++earlier)
            if (same_hash(context->decision_context_hash,
                          rules[earlier].context.decision_context_hash))
                return PE_STRATEGY_RULE_ERR_CONTEXT;
    }
    if (!same_hash(rules[0].context.legal_actions_hash,
                   rules[2].context.legal_actions_hash) ||
        !same_hash(rules[1].context.legal_actions_hash,
                   rules[3].context.legal_actions_hash))
        return PE_STRATEGY_RULE_ERR_CONTEXT;
    return PE_STRATEGY_RULE_OK;
}

static int source_probabilities(
    const pe_plo4_cert_strategy_rules_adapter_v1_t *adapter,
    uint16_t infoset, size_t width, double *storage)
{
    pe_value_vec_t vector;
    if (!adapter->source_strategy || !storage || width == 0u)
        return 1;
    vector.n = width;
    for (uint16_t action = 0u; action < PE_PLO4_CERT_ACTION_COUNT; ++action)
    {
        vector.v = storage + (size_t)action * width;
        if (adapter->source_strategy(adapter->source_strategy_user, infoset,
                                     action, &vector) != 0)
            return 1;
    }
    return 0;
}

static int rules_strategy(void *user, uint16_t infoset, uint16_t action,
                          pe_value_vec_t *out)
{
    pe_plo4_cert_strategy_rules_adapter_v1_t *adapter =
        (pe_plo4_cert_strategy_rules_adapter_v1_t *)user;
    size_t width = out ? out->n : 0u;
    uint8_t player;
    size_t declared_count;
    double *source = NULL;
    int status = 0;

    if (!adapter || adapter->version !=
                        PE_PLO4_CERT_STRATEGY_RULES_ADAPTER_VERSION_1 ||
        infoset >= PE_PLO4_CERT_INFOSET_COUNT ||
        action >= PE_PLO4_CERT_ACTION_COUNT || !out || !out->v || width == 0u)
        return 1;
    player = expected_actor(adapter->spec.first_to_act, infoset);
    declared_count = adapter->spec.ranges[player].count;

    for (size_t combo = 0u; combo < width; ++combo)
    {
        double resolved[PE_HF_MAX_ACTIONS];
        pe_hand_features_t features;
        double source_row[PE_PLO4_CERT_ACTION_COUNT];
        pe_strategy_rule_status_v1_t resolve_status;

        if (combo >= declared_count)
        {
            /* The certifier pads unequal ranges to a common width. These
             * synthetic hands have zero prior and are never emitted. */
            out->v[combo] = 1.0 / (double)PE_PLO4_CERT_ACTION_COUNT;
            continue;
        }
        memset(&features, 0, sizeof(features));
        if (adapter->features(infoset, (pe_combo_id_t)combo,
                              adapter->spec.ranges[player].combos[combo].cards,
                              adapter->spec.board,
                              &adapter->rules[infoset].context, &features,
                              adapter->user_data) != 0)
        {
            status = 1;
            break;
        }
        resolve_status = pe_strategy_rules_resolve_policy_v1(
            &adapter->rules[infoset], &adapter->rules[infoset].context,
            &features, NULL, PE_STRATEGY_RULE_FALLBACK_ABSTAIN, resolved,
            PE_HF_MAX_ACTIONS, NULL, NULL, NULL);
        if (resolve_status == PE_STRATEGY_RULE_ERR_UNRESOLVED &&
            adapter->fallback == PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY)
        {
            if (!source)
            {
                if (width > SIZE_MAX / PE_PLO4_CERT_ACTION_COUNT /
                                sizeof(*source) ||
                    width * PE_PLO4_CERT_ACTION_COUNT * sizeof(*source) >
                        adapter->max_fallback_policy_bytes)
                {
                    status = 1;
                    break;
                }
                source = (double *)malloc(width * PE_PLO4_CERT_ACTION_COUNT *
                                          sizeof(*source));
                if (!source || source_probabilities(adapter, infoset, width,
                                                    source) != 0)
                {
                    status = 1;
                    break;
                }
            }
            for (uint16_t source_action = 0u;
                 source_action < PE_PLO4_CERT_ACTION_COUNT; ++source_action)
                source_row[source_action] =
                    source[(size_t)source_action * width + combo];
            resolve_status = pe_strategy_rules_resolve_policy_v1(
                &adapter->rules[infoset], &adapter->rules[infoset].context,
                &features, source_row, adapter->fallback, resolved,
                PE_HF_MAX_ACTIONS, NULL, NULL, NULL);
        }
        if (resolve_status != PE_STRATEGY_RULE_OK)
        {
            status = 1;
            break;
        }
        out->v[combo] = resolved[action];
    }
    free(source);
    return status;
}

pe_strategy_rule_status_v1_t pe_plo4_cert_strategy_rules_adapter_init_v1(
    pe_plo4_cert_strategy_rules_adapter_v1_t *out_adapter,
    const pe_plo4_cert_spec_t *source_spec,
    const pe_strategy_rule_result_v1_t rules[PE_PLO4_CERT_INFOSET_COUNT],
    pe_strategy_rule_fallback_v1_t fallback,
    size_t max_fallback_policy_bytes,
    pe_plo4_cert_rule_features_v1_fn features, void *user_data)
{
    pe_plo4_cert_strategy_rules_adapter_v1_t adapter;
    pe_strategy_rule_status_v1_t status;
    size_t width;
    size_t infoset;

    if (!out_adapter || !source_spec || !source_spec->ranges ||
        !source_spec->ranges[0].combos || !source_spec->ranges[1].combos ||
        source_spec->ranges[0].count == 0u ||
        source_spec->ranges[1].count == 0u || !features ||
        (fallback != PE_STRATEGY_RULE_FALLBACK_ABSTAIN &&
         fallback != PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY) ||
        !mask_is_valid(source_spec->board) ||
        (mask_popcount(source_spec->board) != 4 &&
         mask_popcount(source_spec->board) != 5) ||
        (fallback == PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY &&
         !source_spec->strategy))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    width = source_spec->ranges[0].count > source_spec->ranges[1].count
        ? source_spec->ranges[0].count : source_spec->ranges[1].count;
    if (fallback == PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY &&
        (width > SIZE_MAX / PE_PLO4_CERT_ACTION_COUNT / sizeof(double) ||
         max_fallback_policy_bytes <
             width * PE_PLO4_CERT_ACTION_COUNT * sizeof(double)))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    status = validate_rules(source_spec, rules);
    if (status != PE_STRATEGY_RULE_OK)
        return status;

    memset(&adapter, 0, sizeof(adapter));
    adapter.version = PE_PLO4_CERT_STRATEGY_RULES_ADAPTER_VERSION_1;
    adapter.spec = *source_spec;
    adapter.source_strategy = source_spec->strategy;
    adapter.source_strategy_user = source_spec->strategy_user;
    adapter.spec.strategy = rules_strategy;
    adapter.spec.strategy_user = out_adapter;
    for (infoset = 0u; infoset < PE_PLO4_CERT_INFOSET_COUNT; ++infoset)
        adapter.rules[infoset] = rules[infoset];
    adapter.features = features;
    adapter.fallback = fallback;
    adapter.max_fallback_policy_bytes = max_fallback_policy_bytes;
    adapter.user_data = user_data;
    *out_adapter = adapter;
    out_adapter->spec.strategy_user = out_adapter;
    return PE_STRATEGY_RULE_OK;
}
