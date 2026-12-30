#include <poker_eval/engine/solvers/cfr/tournament_utility.h>
#include <math.h>
#include <string.h>

int pe_cfr_tournament_context_init(pe_cfr_tournament_context_t *context,
                                    const pe_tournament_terminal_t *terminals,
                                    size_t count, const double *payouts, int num_payouts)
{
    pe_cfr_tournament_context_t next = {0};
    if (!context || !terminals || !count || count > PE_CFR_TOURNAMENT_MAX_TERMINALS) return -1;
    int n = terminals[0].num_players;
    if (n < 2 || n > ICM_MAX_PLAYERS) return -1;
    next.num_players = n;
    next.count = count;
    for (size_t i = 0; i < count; ++i) {
        if (terminals[i].num_players != n ||
            pe_tournament_terminal_evaluate(&terminals[i], payouts, num_payouts,
                                             &next.entries[i].utility)) return -1;
        for (size_t j = 0; j < i; ++j)
            if (!memcmp(next.entries[j].stacks, terminals[i].stacks, (size_t)n * sizeof(int32_t)))
                return -1;
        memcpy(next.entries[i].stacks, terminals[i].stacks, (size_t)n * sizeof(int32_t));
    }
    *context = next;
    return 0;
}

const pe_tournament_utility_t *pe_cfr_tournament_lookup(
    const pe_cfr_tournament_context_t *context, const int32_t *stacks, int num_players)
{
    if (!context || !stacks || num_players != context->num_players || num_players < 2 ||
        num_players > ICM_MAX_PLAYERS || context->count > PE_CFR_TOURNAMENT_MAX_TERMINALS)
        return NULL;
    for (size_t i = 0; i < context->count; ++i)
        if (!memcmp(context->entries[i].stacks, stacks, (size_t)num_players * sizeof(int32_t)))
            return &context->entries[i].utility;
    return NULL;
}

double pe_cfr_tournament_utility(const int32_t *stacks, int num_players, int player, void *user)
{
    const pe_tournament_utility_t *result = pe_cfr_tournament_lookup(user, stacks, num_players);
    if (!result || player < 0 || player >= num_players) return NAN;
    return result->total[player];
}

int pe_cfr_set_tournament_utility(cfr_game_t *game, pe_cfr_tournament_context_t *context)
{
    pe_cfr_utility_config_t config;
    if (!game || !game->get_final_stacks || !context || !context->count ||
        game->num_players != context->num_players || context->count > PE_CFR_TOURNAMENT_MAX_TERMINALS)
        return -1;
    config.utility_fn = pe_cfr_tournament_utility;
    config.user_data = context;
    config.is_non_linear = 1;
    return pe_cfr_set_utility_function(game, config);
}
