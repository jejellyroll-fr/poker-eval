#include <poker_eval/engine/solvers/cfr/future_utility.h>
#include <math.h>
#include <stdlib.h>

struct pe_cfr_future_context {
    int players;
    size_t count;
    uint64_t keys[PE_CFR_FUTURE_MAX_TERMINALS];
    pe_future_result_t results[PE_CFR_FUTURE_MAX_TERMINALS];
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

const pe_future_result_t *pe_cfr_future_lookup(
    const pe_cfr_future_context_t *context, uint64_t key, int num_players)
{
    if (!context || num_players != context->players) return NULL;
    for (size_t i = 0; i < context->count; ++i)
        if (context->keys[i] == key) return &context->results[i];
    return NULL;
}

static double future_utility(uint64_t key, int num_players, int player, void *user)
{
    const pe_future_result_t *r = pe_cfr_future_lookup(user, key, num_players);
    return r && player >= 0 && player < num_players ? r->total_ev[player] : NAN;
}

void pe_cfr_future_context_destroy(pe_cfr_future_context_t *context) { free(context); }

int pe_cfr_set_future_utility(cfr_game_t *game, pe_cfr_future_context_t *context)
{
    if (!game || !context || !context->count || game->num_players != context->players)
        return -1;
    return pe_cfr_set_terminal_utility_function(game, future_utility, context);
}
