#ifndef POKER_EVAL_SOLVER_PE_SOL_STRATEGY_EXTERNAL_GAME_H
#define POKER_EVAL_SOLVER_PE_SOL_STRATEGY_EXTERNAL_GAME_H

#include <stddef.h>
#include <stdint.h>

#include <poker_eval/engine/solvers/cfr/mpf_compact_storage.h>
#include <poker_eval/solver/pe_external_traversal.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum
{
    PE_SOL_STRATEGY_OK = 0,
    PE_SOL_STRATEGY_ERR_ARGUMENT = -1,
    PE_SOL_STRATEGY_ERR_TOPOLOGY = -2,
    PE_SOL_STRATEGY_ERR_MEMORY = -3,
    PE_SOL_STRATEGY_ERR_SOURCE = -4,
    PE_SOL_STRATEGY_ERR_BUDGET = -5
} pe_sol_strategy_status_t;

/* This mandatory callback binds one external-game decision to the exact
 * frozen source context and artifact identity (including its independently
 * computed source hash). It must reject a different tree/policy identity,
 * actor, history, legal action vocabulary or action order. `.pe_sol` stores
 * keys and probabilities, not those semantics, so they cannot be inferred
 * from the solution file. The callback must be read-only and deterministic. */
typedef int (*pe_sol_strategy_context_validator_fn)(
    const void *state, uint64_t infoset_key, uint16_t action_count,
    void *user);

/* Borrowed `.pe_sol` policy view wrapped around a caller-owned game port.
 * The adapter owns only its bounded key index; it does not close `solution`
 * or release any game state. */
typedef struct
{
    pe_external_game_t game;
    const pe_external_game_t *base;
    const pe_sol_mmap_t *solution;
    void *key_index;
    size_t key_count;
    size_t key_index_bytes;
    pe_sol_strategy_context_validator_fn validate_context;
    void *validate_user;
} pe_sol_strategy_external_game_t;

/* Wrap `base` with the average behavioral policy stored in `solution`.
 * The key index is built once under `max_index_bytes`, then queried by binary
 * search during reach traversal. Missing/zero-mass rows, incompatible action
 * counts, failed context validation and absent keys return a non-finite policy
 * probability; exact reach therefore fails closed instead of substituting a
 * uniform policy. The validator is required because the source format does
 * not encode tree/context/action semantics. The index budget covers only the
 * adapter's key-to-row table; configure traversal memory separately. All
 * inputs are borrowed and must remain unchanged and alive until `adapter` is
 * no longer used. Initialize only a fresh/zeroed adapter; call `close` before
 * reusing an initialized adapter. */
pe_sol_strategy_status_t pe_sol_strategy_external_game_init_strict(
    pe_sol_strategy_external_game_t *adapter,
    const pe_external_game_t *base,
    const pe_sol_mmap_t *solution,
    size_t max_index_bytes,
    pe_sol_strategy_context_validator_fn validate_context,
    void *validate_user);

/* Release the adapter-owned key index. The wrapped game is invalidated. */
void pe_sol_strategy_external_game_close(
    pe_sol_strategy_external_game_t *adapter);

#ifdef __cplusplus
}
#endif

#endif
