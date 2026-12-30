#include <poker_eval/engine/solvers/cfr/tournament_utility.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "../../../solver/domain/finite_double.h"

struct pe_cfr_tournament_context {
    int num_players;
    size_t count;
    pe_tournament_conditions_t conditions;
    double payouts[ICM_MAX_PLAYERS];
    int num_payouts;
    struct {
        pe_tournament_terminal_t terminal;
        pe_tournament_utility_t utility;
    } entries[PE_CFR_TOURNAMENT_MAX_TERMINALS];
};

pe_cfr_tournament_context_t *pe_cfr_tournament_context_create(
    const pe_tournament_terminal_t *terminals, size_t count,
    const double *payouts, int num_payouts, const pe_tournament_conditions_t *conditions)
{
    if (!terminals || !payouts || !conditions || !count ||
        count > PE_CFR_TOURNAMENT_MAX_TERMINALS || !conditions->level_count ||
        conditions->level_count > PE_TOURNAMENT_MAX_LEVELS ||
        num_payouts < 1 || num_payouts > CFR_MAX_PLAYERS) return NULL;
    int n = terminals[0].num_players;
    if (n < 2 || n > CFR_MAX_PLAYERS || num_payouts > n) return NULL;
    for (int i = 0; i < 3; ++i)
        if (conditions->currency[i] < 'A' || conditions->currency[i] > 'Z') return NULL;
    if (conditions->currency[3]) return NULL;
    for (size_t i = 0; i < conditions->level_count; ++i) {
        pe_tournament_blind_level_t level = conditions->levels[i];
        if (level.small_blind < 0 || level.big_blind <= 0 ||
            level.small_blind > level.big_blind || level.ante < 0) return NULL;
    }
    pe_cfr_tournament_context_t *ctx = calloc(1, sizeof(*ctx));
    if (!ctx) return NULL;
    ctx->num_players = n;
    ctx->count = count;
    ctx->conditions = *conditions;
    ctx->num_payouts = num_payouts;
    for (int i = 0; i < num_payouts; ++i) ctx->payouts[i] = payouts[i];
    for (size_t i = 0; i < count; ++i) {
        const pe_tournament_terminal_t *t = &terminals[i];
        if (t->num_players != n || t->blind_level >= conditions->level_count ||
            (t->eligible_mask >> n) ||
            pe_tournament_terminal_evaluate(t, payouts, num_payouts, &ctx->entries[i].utility))
            goto fail;
        for (int p = 0; p < n; ++p)
            if (!pe_finite_double(t->bounty_balance[p]) || t->bounty_balance[p] < 0.0 ||
                ((t->eligible_mask >> p) & 1u && t->stacks[p] == 0)) goto fail;
        for (size_t j = 0; j < i; ++j)
            if (!memcmp(ctx->entries[j].terminal.stacks, t->stacks,
                        (size_t)n * sizeof(t->stacks[0]))) goto fail;
        ctx->entries[i].terminal = *t;
    }
    return ctx;
fail:
    free(ctx);
    return NULL;
}

void pe_cfr_tournament_context_destroy(pe_cfr_tournament_context_t *context)
{
    free(context);
}

const pe_tournament_utility_t *pe_cfr_tournament_lookup(
    const pe_cfr_tournament_context_t *context, const int32_t *stacks, int num_players)
{
    if (!context || !stacks || num_players != context->num_players || num_players < 2 ||
        num_players > CFR_MAX_PLAYERS) return NULL;
    for (size_t i = 0; i < context->count; ++i)
        if (!memcmp(context->entries[i].terminal.stacks, stacks,
                    (size_t)num_players * sizeof(stacks[0]))) return &context->entries[i].utility;
    return NULL;
}

double pe_cfr_tournament_utility(const int32_t *stacks, int num_players, int player, void *user)
{
    const pe_tournament_utility_t *result = pe_cfr_tournament_lookup(user, stacks, num_players);
    if (!result || player < 0 || player >= num_players) return NAN;
    return result->total[player];
}

int pe_cfr_set_tournament_utility(cfr_game_t *game, const pe_cfr_tournament_context_t *context)
{
    pe_cfr_utility_config_t config;
    if (!game || !game->get_final_stacks || !context || !context->count ||
        game->num_players != context->num_players || game->num_players > CFR_MAX_PLAYERS)
        return -1;
    config.utility_fn = pe_cfr_tournament_utility;
    config.user_data = (void *)context; /* callback ABI accepts void*, snapshot is read-only */
    config.is_non_linear = 1;
    return pe_cfr_set_utility_function(game, config);
}
