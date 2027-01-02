#ifndef POKER_EVAL_CFR_FUTURE_UTILITY_H
#define POKER_EVAL_CFR_FUTURE_UTILITY_H

#include <poker_eval/economics/fgs_future.h>
#include <poker_eval/engine/solvers/cfr/cfr_core.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_CFR_FUTURE_MAX_TERMINALS 64

typedef struct pe_cfr_future_context pe_cfr_future_context_t;

/* Precompute one bounded future evaluation per stable terminal key. All
 * configs must cover the same active seats in game order. A common seed is
 * used for each evaluation. The node budget applies to each terminal. */
pe_cfr_future_context_t *pe_cfr_future_context_create(
    const uint64_t *keys, const pe_future_config_t *configs, size_t count,
    uint64_t samples, uint64_t seed, uint64_t max_nodes_per_terminal);

/* A settled current hand may eliminate seats. active_seats maps the future
 * configuration's local clockwise order to game seats. Settled rewards are
 * added once in game-seat order. With one active seat, future is ignored and
 * all awards must be supplied in the settled arrays. */
typedef struct {
    int num_players, active_count;
    int active_seats[PE_FUTURE_MAX_PLAYERS];
    pe_future_config_t future;
    double settled_prize[PE_FUTURE_MAX_PLAYERS];
    double settled_bounty[PE_FUTURE_MAX_PLAYERS];
} pe_cfr_future_terminal_t;
pe_cfr_future_context_t *pe_cfr_future_context_create_settled(
    const uint64_t *keys, const pe_cfr_future_terminal_t *terminals, size_t count,
    uint64_t samples, uint64_t seed, uint64_t max_nodes_per_terminal);

/* One cash-only finite ticket pool per terminal, in local future seat order.
 * A terminal with one survivor has no future pool (NULL, count zero).
 * Pools are read during creation only. Future configs must satisfy
 * pe_future_evaluate_mystery_pool_moments. */
typedef struct {
    const double *tickets;
    size_t count;
} pe_cfr_future_pool_t;
pe_cfr_future_context_t *pe_cfr_future_context_create_settled_pools(
    const uint64_t *keys, const pe_cfr_future_terminal_t *terminals,
    const pe_cfr_future_pool_t *pools, size_t count, uint64_t samples,
    uint64_t seed, uint64_t max_nodes_per_terminal);
/* Only available for pool contexts. All moment arrays use game-seat order.
 * Settled rewards are deterministic and contribute no variance. */
const pe_future_mystery_moments_t *pe_cfr_future_pool_lookup(
    const pe_cfr_future_context_t *context, uint64_t key, int num_players);
const pe_future_result_t *pe_cfr_future_lookup(
    const pe_cfr_future_context_t *context, uint64_t key, int num_players);
/* Finish using the game or replace its utility before destroying the context. */
void pe_cfr_future_context_destroy(pe_cfr_future_context_t *context);
int pe_cfr_set_future_utility(cfr_game_t *game, pe_cfr_future_context_t *context);

#ifdef __cplusplus
}
#endif
#endif
