/* Bounded multiway flop check/jam game over supplied joint board deals. */
#ifndef POKER_EVAL_SOLVER_PE_MULTIBOARD_MULTIWAY_H
#define POKER_EVAL_SOLVER_PE_MULTIBOARD_MULTIWAY_H
#include <poker_eval/solver/pe_external_traversal.h>
#include <poker_eval/solver/pe_multiboard_settlement.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif
#define PE_MB_MULTI_MAX_PLAYERS 6
#define PE_MB_MULTI_MAX_DEALS 8 /* Legacy scheduled/sample output capacity. */
/* Base, ranked and card constructors accept up to this many supplied deals. */
#define PE_MB_MULTI_EXT_MAX_DEALS 256
#define PE_MB_MULTI_MAX_TYPES 16
#define PE_MB_MULTI_MAX_WEIGHT 4096
#define PE_MB_MULTI_MAX_NODES 1024

typedef enum { PE_MB_MULTI_NL, PE_MB_MULTI_PL, PE_MB_MULTI_FL } pe_mb_multi_limit_t;
typedef struct {
    int players, button;
    int64_t ante, stacks[PE_MB_MULTI_MAX_PLAYERS], fixed_raise;
    pe_mb_multi_limit_t limit;
} pe_mb_multi_rules_t;
typedef struct {
    uint8_t type[PE_MB_MULTI_MAX_PLAYERS];
    uint32_t weight;
} pe_mb_multi_deal_t;

/* Return awards including uncalled refunds, in chips, for the supplied deal.
   Folded seats remain in contributions. The callback runs during creation. */
typedef int (*pe_mb_multi_settle_fn)(size_t deal, const int64_t *contributions,
                                    uint32_t folded_mask, double *awards, void *user);
/* Probability of action 1 at this public history and private type. NULL means
   uniform. History starts at 1 and appends each action as one bit. Action 0 is
   check/fold, action 1 is jam/call. */
typedef double (*pe_mb_multi_policy_fn)(int player, uint8_t type, uint64_t history, void *user);
typedef struct pe_mb_multi_context pe_mb_multi_context_t;

/* Builds a bounded immutable public betting tree. Callbacks are used only
   during creation. Private types and joint weights are caller supplied. */
pe_mb_multi_context_t *pe_mb_multi_create(const pe_mb_multi_rules_t *rules,
    const pe_mb_multi_deal_t *deals, size_t count, pe_mb_multi_settle_fn settle,
    void *settle_user, pe_mb_multi_policy_fn policy, void *policy_user);

/* Evaluated ranks for one joint deal. The caller must evaluate every board
   using the game's private/public card rules and retain folded-card blockers. */
typedef struct {
    uint64_t high[PE_MB_SETTLE_BOARDS][PE_MB_MULTI_MAX_PLAYERS];
    uint64_t low[PE_MB_SETTLE_BOARDS][PE_MB_MULTI_MAX_PLAYERS];
    uint32_t low_qualified[PE_MB_SETTLE_BOARDS];
} pe_mb_multi_ranks_t;

/* Settle each terminal using native integer side pots. ranks has one entry per
   deal and is only read during creation. Boards must be 2..4. */
pe_mb_multi_context_t *pe_mb_multi_create_ranked(const pe_mb_multi_rules_t *rules,
    const pe_mb_multi_deal_t *deals, const pe_mb_multi_ranks_t *ranks, size_t count,
    int boards, int hilo, pe_mb_multi_policy_fn policy, void *policy_user);
const pe_external_game_t *pe_mb_multi_game(pe_mb_multi_context_t *context);
void pe_mb_multi_destroy(pe_mb_multi_context_t *context);
#ifdef __cplusplus
}
#endif
#endif
