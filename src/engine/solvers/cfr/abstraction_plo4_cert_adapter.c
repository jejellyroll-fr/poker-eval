/* Compose versioned abstraction mappings with the exact PLO4 river BR lane. */

#include <poker_eval/engine/solvers/cfr/abstraction_plo4_cert_adapter.h>

#include <poker_eval/engine/solvers/cfr/cfr_core.h>
#include <poker_eval/solver/pe_vector.h>

#include <stddef.h>
#include <stdint.h>
#include <string.h>

typedef struct
{
    const EvalContext *ctx;
    const pe_abstraction_model_t *model;
    const pe_plo4_cert_spec_t *spec;
    const pe_abstraction_ops_t *ops;
    const double *strategy;
    const uint8_t *row_present;
    uint32_t bucket_count;
    size_t combo_count;
} abstraction_plo4_policy_t;

static int abstraction_size_multiply(size_t left, size_t right,
                                     size_t *out_product)
{
    if (out_product == NULL || (left != 0u && right > SIZE_MAX / left))
        return -1;
    *out_product = left * right;
    return 0;
}

static int abstraction_plo4_strategy(void *user,
                                     uint16_t infoset,
                                     uint16_t action,
                                     pe_value_vec_t *probabilities)
{
    abstraction_plo4_policy_t *policy = (abstraction_plo4_policy_t *)user;
    uint8_t player;
    const pe_omaha_range_t *range;
    size_t combo;

    if (policy == NULL || probabilities == NULL || probabilities->v == NULL ||
        probabilities->n != policy->combo_count ||
        infoset >= PE_PLO4_CERT_INFOSET_COUNT ||
        action >= PE_PLO4_CERT_ACTION_COUNT)
        return -1;
    player = infoset < 2u ? 0u : 1u;
    range = &policy->spec->ranges[player];
    for (combo = 0u; combo < probabilities->n; ++combo)
    {
        if (combo >= range->count)
        {
            probabilities->v[combo] = action == 0u ? 1.0 : 0.0;
            continue;
        }
        else
        {
            mask_t hand = range->combos[combo].cards;
            int bucket = policy->ops->bucket_of(
                policy->model, policy->ctx, hand, policy->spec->board,
                CFR_STREET_RIVER);
            size_t row;
            size_t offset;
            double probability;
            if (bucket < 0 || (uint32_t)bucket >= policy->bucket_count)
                return -1;
            row = (size_t)infoset * policy->bucket_count + (uint32_t)bucket;
            if (policy->row_present != NULL &&
                policy->row_present[row] == 0u)
                return -1;
            offset = row * PE_PLO4_CERT_ACTION_COUNT + action;
            probability = policy->strategy[offset];
            if (!(probability >= 0.0) || !(probability <= 1.0))
                return -1;
            probabilities->v[combo] = probability;
        }
    }
    return 0;
}

static uint64_t abstraction_plo4_response_group(const void *state,
                                                uint64_t infoset_key,
                                                uint8_t player,
                                                pe_combo_id_t combo,
                                                void *user)
{
    abstraction_plo4_policy_t *policy = (abstraction_plo4_policy_t *)user;
    const pe_omaha_range_t *range;
    int bucket;

    (void)state;
    (void)infoset_key;
    if (policy == NULL || player >= 2u)
        return UINT64_MAX;
    range = &policy->spec->ranges[player];
    /* The cert lane pads unequal range widths with blocked, zero-prior
       combos. Keep every such slot isolated from real response groups. */
    if (combo >= range->count)
        return UINT64_MAX - (uint64_t)combo;
    bucket = policy->ops->bucket_of(policy->model, policy->ctx,
                                    range->combos[combo].cards,
                                    policy->spec->board, CFR_STREET_RIVER);
    return bucket >= 0 && (uint32_t)bucket < policy->bucket_count
               ? (uint64_t)(uint32_t)bucket
               : UINT64_MAX - (uint64_t)combo;
}

pe_solver_status_t pe_abstraction_plo4_river_certify(
    const EvalContext *ctx,
    const pe_abstraction_model_t *model,
    const pe_plo4_cert_spec_t *spec,
    const double *bucket_strategy,
    const uint8_t *row_present,
    const pe_best_response_vector_config_t *config,
    pe_plo4_cert_result_t *out_result)
{
    pe_plo4_cert_result_t restricted_result;
    pe_abstraction_model_info_t info;
    const pe_abstraction_ops_t *ops;
    const EvalConfig *eval_config;
    pe_plo4_cert_spec_t lifted_spec;
    abstraction_plo4_policy_t policy;
    size_t strategy_row_count;

    if (out_result != NULL)
        memset(out_result, 0, sizeof(*out_result));
    if (ctx == NULL || model == NULL || spec == NULL ||
        bucket_strategy == NULL || out_result == NULL || spec->ranges == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (pe_abstraction_model_info(model, &info) != 0 ||
        !info.provenance_available || info.training_board != spec->board ||
        info.hole_cards != 4u ||
        (info.street_mask & PE_ABSTRACTION_STREET_RIVER) == 0u ||
        info.bucket_count == 0u ||
        abstraction_size_multiply((size_t)info.bucket_count,
                                  PE_PLO4_CERT_INFOSET_COUNT,
                                  &strategy_row_count) != 0)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    if (abstraction_size_multiply(strategy_row_count,
                                  PE_PLO4_CERT_ACTION_COUNT,
                                  &strategy_row_count) != 0)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    eval_config = eval_context_get_config(ctx);
    if (eval_config == NULL || eval_config->deck_type != EVAL_DECK_STANDARD ||
        eval_config->rules != EVAL_RULES_HIGH ||
        eval_config->deck_type != info.deck_type ||
        eval_config->rules != info.rules)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    ops = pe_abstraction_ops();
    if (ops == NULL || ops->bucket_of == NULL)
        return PE_SOLVER_ERR_INVALID_CONFIG;

    policy.ctx = ctx;
    policy.model = model;
    policy.spec = spec;
    policy.ops = ops;
    policy.strategy = bucket_strategy;
    policy.row_present = row_present;
    policy.bucket_count = info.bucket_count;
    policy.combo_count = spec->ranges[0].count > spec->ranges[1].count
        ? spec->ranges[0].count : spec->ranges[1].count;
    if (policy.combo_count == 0u)
        return PE_SOLVER_ERR_INVALID_CONFIG;

    lifted_spec = *spec;
    lifted_spec.strategy = abstraction_plo4_strategy;
    lifted_spec.strategy_user = &policy;
    {
        pe_solver_status_t status =
            pe_plo4_cert_evaluate(&lifted_spec, config, out_result);
        if (status != PE_SOLVER_OK)
            return status;
        status = pe_plo4_cert_evaluate_grouped(
            &lifted_spec, config, abstraction_plo4_response_group, &policy,
            &restricted_result);
        if (status != PE_SOLVER_OK)
            return status;
    }
    out_result->abstract_br_value[0] = restricted_result.br_value[0];
    out_result->abstract_br_value[1] = restricted_result.br_value[1];
    out_result->abstract_br_gap[0] = restricted_result.br_gap[0];
    out_result->abstract_br_gap[1] = restricted_result.br_gap[1];
    out_result->abstract_nashconv = restricted_result.nashconv;
    out_result->abstract_exploitability = restricted_result.exploitability;
    out_result->abstract_br_converged = restricted_result.converged;
    out_result->abstract_br_iterations[0] = restricted_result.br_iterations[0];
    out_result->abstract_br_iterations[1] = restricted_result.br_iterations[1];
    return PE_SOLVER_OK;
}
