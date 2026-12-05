#include <poker_eval/solver/pe_plo4_cert_strategy_scorecard_adapter.h>

#include <string.h>

static int same_hash(const char *left, const char *right)
{
    return left && right && strcmp(left, right) == 0;
}

static uint8_t expected_actor(uint16_t infoset)
{
    return (uint8_t)(infoset >> 1u);
}

static pe_strategy_rule_status_v1_t validate_scorecards(
    const pe_plo4_cert_spec_t *spec,
    const pe_strategy_scorecard_v1_t scorecards[PE_PLO4_CERT_INFOSET_COUNT])
{
    const pe_strategy_context_v1_t *base;
    uint32_t board_count;

    if (!spec || !scorecards || spec->first_to_act > 1u || !spec->ranges ||
        !spec->ranges[0].combos || !spec->ranges[1].combos ||
        spec->ranges[0].count == 0u || spec->ranges[1].count == 0u ||
        !mask_is_valid(spec->board))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    board_count = (uint32_t)mask_popcount(spec->board);
    if (board_count != 4u && board_count != 5u)
        return PE_STRATEGY_RULE_ERR_CONTEXT;
    base = &scorecards[0].context;

    for (uint16_t infoset = 0u; infoset < PE_PLO4_CERT_INFOSET_COUNT;
         ++infoset)
    {
        const pe_strategy_scorecard_v1_t *scorecard = &scorecards[infoset];
        const pe_strategy_context_v1_t *context = &scorecard->context;

        if (scorecard->version != PE_STRATEGY_SCORECARD_VERSION_1 ||
            scorecard->feature_revision !=
                PE_STRATEGY_SCORECARD_FEATURE_REVISION_1 ||
            !scorecard->complete || !scorecard->validation_status ||
            scorecard->budget_exhausted || scorecard->action_count != 2u ||
            !pe_strategy_context_v1_is_complete(context) ||
            context->acting_seat != expected_actor(infoset) ||
            context->seat_count != 2u || context->legal_action_count != 2u ||
            context->board_card_count != board_count ||
            context->board_mask != (uint64_t)spec->board)
            return PE_STRATEGY_RULE_ERR_CONTEXT;
        if (infoset > 0u &&
            (!same_hash(context->canonical_game_hash,
                        base->canonical_game_hash) ||
             !same_hash(context->game_tree_hash, base->game_tree_hash) ||
             !same_hash(context->frozen_policy_hash,
                        base->frozen_policy_hash) ||
             !same_hash(context->range_provenance_hash,
                        base->range_provenance_hash) ||
             !same_hash(context->chance_provenance_hash,
                        base->chance_provenance_hash)))
            return PE_STRATEGY_RULE_ERR_CONTEXT;
        for (uint16_t earlier = 0u; earlier < infoset; ++earlier)
            if (same_hash(context->decision_context_hash,
                          scorecards[earlier].context.decision_context_hash))
                return PE_STRATEGY_RULE_ERR_CONTEXT;
    }
    if (!same_hash(scorecards[0].context.legal_actions_hash,
                   scorecards[2].context.legal_actions_hash) ||
        !same_hash(scorecards[1].context.legal_actions_hash,
                   scorecards[3].context.legal_actions_hash))
        return PE_STRATEGY_RULE_ERR_CONTEXT;
    return PE_STRATEGY_RULE_OK;
}

static int scorecard_strategy(void *user, uint16_t infoset, uint16_t action,
                              pe_value_vec_t *out)
{
    pe_plo4_cert_strategy_scorecard_adapter_v1_t *adapter =
        (pe_plo4_cert_strategy_scorecard_adapter_v1_t *)user;
    const pe_strategy_scorecard_v1_t *scorecard;
    const pe_omaha_range_t *range;
    size_t width;

    if (!adapter || adapter->version !=
                        PE_PLO4_CERT_STRATEGY_SCORECARD_ADAPTER_VERSION_1 ||
        infoset >= PE_PLO4_CERT_INFOSET_COUNT || action >= 2u || !out ||
        !out->v || out->n == 0u)
        return 1;
    scorecard = &adapter->scorecards[infoset];
    range = &adapter->spec.ranges[expected_actor(infoset)];
    width = out->n;
    for (size_t combo = 0u; combo < width; ++combo)
    {
        pe_hand_features_t features;
        double probabilities[2];
        int32_t resolved_action = -1;

        if (combo >= range->count)
        {
            /* The certifier pads unequal ranges; padded combos have no prior. */
            out->v[combo] = 0.5;
            continue;
        }
        if (pe_hand_features_compute(&adapter->board_features,
                                     range->combos[combo].cards,
                                     &features) != PE_SOLVER_OK ||
            pe_strategy_scorecard_apply_v1(
                scorecard, &scorecard->context,
                PE_STRATEGY_SCORECARD_FEATURE_REVISION_1, &features,
                probabilities, 2u, &resolved_action) != PE_STRATEGY_RULE_OK ||
            resolved_action < 0)
            return 1;
        out->v[combo] = probabilities[action];
    }
    return 0;
}

pe_strategy_rule_status_v1_t
pe_plo4_cert_strategy_scorecard_adapter_init_v1(
    pe_plo4_cert_strategy_scorecard_adapter_v1_t *out_adapter,
    const pe_plo4_cert_spec_t *source_spec,
    const pe_strategy_scorecard_v1_t
        scorecards[PE_PLO4_CERT_INFOSET_COUNT])
{
    pe_plo4_cert_strategy_scorecard_adapter_v1_t adapter;
    pe_strategy_rule_status_v1_t status;

    if (!out_adapter || !source_spec || !scorecards)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    status = validate_scorecards(source_spec, scorecards);
    if (status != PE_STRATEGY_RULE_OK)
        return status;
    memset(&adapter, 0, sizeof(adapter));
    if (pe_hf_board_prepare(source_spec->board, &adapter.board_features) !=
        PE_SOLVER_OK)
        return PE_STRATEGY_RULE_ERR_CONTEXT;
    adapter.version = PE_PLO4_CERT_STRATEGY_SCORECARD_ADAPTER_VERSION_1;
    adapter.spec = *source_spec;
    memcpy(adapter.scorecards, scorecards, sizeof(adapter.scorecards));
    adapter.spec.strategy = scorecard_strategy;
    adapter.spec.strategy_user = out_adapter;
    *out_adapter = adapter;
    out_adapter->spec.strategy_user = out_adapter;
    return PE_STRATEGY_RULE_OK;
}
