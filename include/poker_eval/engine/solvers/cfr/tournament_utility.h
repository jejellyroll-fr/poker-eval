#ifndef POKER_EVAL_CFR_TOURNAMENT_UTILITY_H
#define POKER_EVAL_CFR_TOURNAMENT_UTILITY_H

#include <poker_eval/economics/tournament_utility.h>
#include <poker_eval/engine/solvers/cfr/cfr_core.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_CFR_TOURNAMENT_MAX_TERMINALS 64

/* Immutable, owned snapshot. Only the implementation can access its table. */
typedef struct pe_cfr_tournament_context pe_cfr_tournament_context_t;

/* Stack vectors must be unique. At most CFR_MAX_PLAYERS and eight active
   stacks per terminal are supported. Conditions and terminals are copied. */
pe_cfr_tournament_context_t *pe_cfr_tournament_context_create(
    const pe_tournament_terminal_t *terminals, size_t count,
    const double *payouts, int num_payouts,
    const pe_tournament_conditions_t *conditions);
/* Uninstall the utility or finish the solve before destroying the snapshot. */
/* Keys are the game's stable terminal state keys. Unlike stack lookup, this
 * permits distinct settlements with identical final stacks. Keys must be unique. */
pe_cfr_tournament_context_t *pe_cfr_tournament_context_create_indexed(
    const uint64_t *state_keys, const pe_tournament_terminal_t *terminals, size_t count,
    const double *payouts, int num_payouts, const pe_tournament_conditions_t *conditions);
const pe_tournament_utility_t *pe_cfr_tournament_lookup_state(
    const pe_cfr_tournament_context_t *context, uint64_t state_key, int num_players);
int pe_cfr_set_tournament_indexed_utility(cfr_game_t *game,
                                         const pe_cfr_tournament_context_t *context);
void pe_cfr_tournament_context_destroy(pe_cfr_tournament_context_t *context);
const pe_tournament_utility_t *pe_cfr_tournament_lookup(
    const pe_cfr_tournament_context_t *context, const int32_t *stacks, int num_players);
double pe_cfr_tournament_utility(const int32_t *stacks, int num_players,
                                 int player, void *user);
int pe_cfr_set_tournament_utility(cfr_game_t *game,
                                  const pe_cfr_tournament_context_t *context);

#ifdef __cplusplus
}
#endif
#endif
