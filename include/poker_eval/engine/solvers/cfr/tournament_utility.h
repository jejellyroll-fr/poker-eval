#ifndef POKER_EVAL_CFR_TOURNAMENT_UTILITY_H
#define POKER_EVAL_CFR_TOURNAMENT_UTILITY_H

#include <poker_eval/economics/tournament_utility.h>
#include <poker_eval/engine/solvers/cfr/cfr_core.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_CFR_TOURNAMENT_MAX_TERMINALS 64

typedef struct {
    int32_t stacks[ICM_MAX_PLAYERS];
    pe_tournament_utility_t utility;
} pe_cfr_tournament_entry_t;

typedef struct {
    int num_players;
    size_t count;
    pe_cfr_tournament_entry_t entries[PE_CFR_TOURNAMENT_MAX_TERMINALS];
} pe_cfr_tournament_context_t;

/* Precompute a table of explicitly settled terminals. Stack vectors must be
   unique: the generic CFR port supplies stacks only, so ambiguous bounty or
   placement outcomes cannot be distinguished by this adapter. */
int pe_cfr_tournament_context_init(pe_cfr_tournament_context_t *context,
                                    const pe_tournament_terminal_t *terminals,
                                    size_t count, const double *payouts, int num_payouts);

/* Lookup returns NULL for an unknown terminal. The callback returns NaN in
   that case. The context must outlive the solve and cover every terminal. */
const pe_tournament_utility_t *pe_cfr_tournament_lookup(
    const pe_cfr_tournament_context_t *context, const int32_t *stacks, int num_players);
double pe_cfr_tournament_utility(const int32_t *stacks, int num_players,
                                 int player, void *user);
int pe_cfr_set_tournament_utility(cfr_game_t *game, pe_cfr_tournament_context_t *context);

#ifdef __cplusplus
}
#endif
#endif
