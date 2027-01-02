#include <poker_eval/engine/solvers/cfr/future_utility.h>
#include <math.h>
#include <stdlib.h>
#include "../../../solver/domain/finite_double.h"

struct pe_cfr_future_context {
    int players;
    size_t count;
    uint64_t keys[PE_CFR_FUTURE_MAX_TERMINALS];
    pe_future_result_t results[PE_CFR_FUTURE_MAX_TERMINALS];
    pe_future_mystery_moments_t *moments;
};

pe_cfr_future_context_t *pe_cfr_future_context_create(
    const uint64_t *keys, const pe_future_config_t *configs, size_t count,
    uint64_t samples, uint64_t seed, uint64_t max_nodes_per_terminal)
{
    if (!keys || !configs || !count || count > PE_CFR_FUTURE_MAX_TERMINALS ||
        configs[0].players > CFR_MAX_PLAYERS) return NULL;
    pe_cfr_future_context_t *ctx = calloc(1, sizeof(*ctx));
    if (!ctx) return NULL;
    ctx->players = configs[0].players;
    ctx->count = count;
    for (size_t i = 0; i < count; ++i) {
        if (configs[i].players != ctx->players) goto fail;
        for (size_t j = 0; j < i; ++j) if (keys[j] == keys[i]) goto fail;
        ctx->keys[i] = keys[i];
        if (pe_future_evaluate(&configs[i], samples, seed, max_nodes_per_terminal,
                               &ctx->results[i])) goto fail;
    }
    return ctx;
fail:
    free(ctx);
    return NULL;
}

static pe_cfr_future_context_t *create_settled(
    const uint64_t *keys, const pe_cfr_future_terminal_t *terminals, size_t count,
    uint64_t samples, uint64_t seed, uint64_t max_nodes_per_terminal,
    const pe_cfr_future_pool_t *pools)
{
    if (!keys || !terminals || !count || count > PE_CFR_FUTURE_MAX_TERMINALS ||
        !max_nodes_per_terminal || samples == 1) return NULL;
    int n = terminals[0].num_players;
    if (n < 2 || n > PE_FUTURE_MAX_PLAYERS || n > CFR_MAX_PLAYERS) return NULL;
    pe_cfr_future_context_t *ctx = calloc(1, sizeof(*ctx));
    if (!ctx) return NULL;
    if (pools && !(ctx->moments = calloc(count, sizeof(*ctx->moments)))) goto fail;
    ctx->players = n;
    ctx->count = count;
    for (size_t i = 0; i < count; ++i) {
        const pe_cfr_future_terminal_t *t = &terminals[i];
        pe_future_result_t local = {0}, *out = &ctx->results[i];
        pe_future_mystery_moments_t moments = {0};
        unsigned seen = 0;
        if (t->num_players != n || t->active_count < 1 || t->active_count > n) goto fail;
        for (size_t j = 0; j < i; ++j) if (keys[j] == keys[i]) goto fail;
        ctx->keys[i] = keys[i];
        for (int p = 0; p < n; ++p) {
            if (!pe_finite_double(t->settled_prize[p]) || t->settled_prize[p] < 0 ||
                !pe_finite_double(t->settled_bounty[p]) || t->settled_bounty[p] < 0) goto fail;
            out->prize_ev[p] = t->settled_prize[p];
            out->bounty_ev[p] = t->settled_bounty[p];
        }
        for (int a = 0; a < t->active_count; ++a) {
            int p = t->active_seats[a];
            if (p < 0 || p >= n || (seen & (1u << p))) goto fail;
            seen |= 1u << p;
        }
        if (pools && t->active_count == 1 && (pools[i].tickets || pools[i].count)) goto fail;
        if (t->active_count > 1) {
            if (t->future.players != t->active_count) goto fail;
            if (pools) {
                if (pe_future_evaluate_mystery_pool_moments(&t->future, pools[i].tickets,
                    pools[i].count, samples, seed, max_nodes_per_terminal, &moments)) goto fail;
                local = moments.result;
            } else if (pe_future_evaluate(&t->future, samples, seed, max_nodes_per_terminal, &local)) goto fail;
            out->nodes = local.nodes; out->samples = local.samples; out->seed = local.seed;
            for (int a = 0; a < t->active_count; ++a) {
                int p = t->active_seats[a];
                out->prize_ev[p] += local.prize_ev[a];
                out->bounty_ev[p] += local.bounty_ev[a];
                out->standard_error[p] = local.standard_error[a];
                if (pools) {
                    ctx->moments[i].path_variance[p] = moments.path_variance[a];
                    ctx->moments[i].reward_variance[p] = moments.reward_variance[a];
                    ctx->moments[i].total_variance[p] = moments.total_variance[a];
                    ctx->moments[i].total_standard_error[p] = moments.total_standard_error[a];
                }
            }
        }
        for (int p = 0; p < n; ++p) {
            out->total_ev[p] = out->prize_ev[p] + out->bounty_ev[p];
            if (!pe_finite_double(out->total_ev[p])) goto fail;
        }
        if (pools) ctx->moments[i].result = *out;
    }
    return ctx;
fail:
    free(ctx->moments);
    free(ctx);
    return NULL;
}

pe_cfr_future_context_t *pe_cfr_future_context_create_settled(
    const uint64_t *keys, const pe_cfr_future_terminal_t *terminals, size_t count,
    uint64_t samples, uint64_t seed, uint64_t max_nodes_per_terminal)
{
    return create_settled(keys, terminals, count, samples, seed, max_nodes_per_terminal, NULL);
}

pe_cfr_future_context_t *pe_cfr_future_context_create_settled_pools(
    const uint64_t *keys, const pe_cfr_future_terminal_t *terminals,
    const pe_cfr_future_pool_t *pools, size_t count, uint64_t samples,
    uint64_t seed, uint64_t max_nodes_per_terminal)
{
    if (!pools) return NULL;
    return create_settled(keys, terminals, count, samples, seed, max_nodes_per_terminal, pools);
}

const pe_future_result_t *pe_cfr_future_lookup(
    const pe_cfr_future_context_t *context, uint64_t key, int num_players)
{
    if (!context || num_players != context->players) return NULL;
    for (size_t i = 0; i < context->count; ++i)
        if (context->keys[i] == key) return &context->results[i];
    return NULL;
}

const pe_future_mystery_moments_t *pe_cfr_future_pool_lookup(
    const pe_cfr_future_context_t *context, uint64_t key, int num_players)
{
    if (!context || !context->moments || num_players != context->players) return NULL;
    for (size_t i = 0; i < context->count; ++i)
        if (context->keys[i] == key) return &context->moments[i];
    return NULL;
}

static double future_utility(uint64_t key, int num_players, int player, void *user)
{
    const pe_future_result_t *r = pe_cfr_future_lookup(user, key, num_players);
    return r && player >= 0 && player < num_players ? r->total_ev[player] : NAN;
}

void pe_cfr_future_context_destroy(pe_cfr_future_context_t *context)
{
    if (context) free(context->moments);
    free(context);
}

int pe_cfr_set_future_utility(cfr_game_t *game, pe_cfr_future_context_t *context)
{
    if (!game || !context || !context->count || game->num_players != context->players)
        return -1;
    return pe_cfr_set_terminal_utility_function(game, future_utility, context);
}
