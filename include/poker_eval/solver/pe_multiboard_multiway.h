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
#define PE_MB_MULTI_EXT_MAX_DEALS 1024
#define PE_MB_MULTI_MAX_TYPES 16
#define PE_MB_MULTI_MAX_WEIGHT 4096
#define PE_MB_MULTI_MAX_NODES 1024
#define PE_MB_MULTI_STREET_MAX_NODES 16384
#define PE_MB_MULTI_STREET_MAX_BYTES ((size_t)256 * 1024 * 1024)
#define PE_MB_RESTRICT_FOLD_OR_ALLIN 1u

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

/* Ordered public cards for the two boards, in StdDeck card IDs. The flop
   and private types are fixed by the caller. Each deal must be validated
   against all private, flop and dead cards before construction. */
typedef struct {
    uint8_t turn[2], river[2];
} pe_mb_multi_runout_t;

/* Visible cards are ordered turn-board-0, turn-board-1, river-board-0,
   river-board-1. Unrevealed entries are 255. History contains betting actions
   only, starting at 1. The callback runs during construction only. */
typedef double (*pe_mb_multi_street_policy_fn)(int player, uint8_t type,
    uint64_t history, int street, const uint8_t visible[4], void *user);

/* Generalized street runouts support two through four ordered boards. Only
   the first `boards` entries of each array are used. The policy sees turns
   at indices 0..3 and rivers at 4..7, with unused or hidden cards set to 255. */
typedef struct {
    uint8_t turn[PE_MB_SETTLE_BOARDS], river[PE_MB_SETTLE_BOARDS];
} pe_mb_multi_boards_runout_t;
typedef double (*pe_mb_multi_boards_policy_fn)(int player, uint8_t type,
    uint64_t history, int street, const uint8_t visible[8], void *user);

/* Opt-in three-street check/jam, fold/call game. Joint deals are selected
   at the root, but only revealed public cards enter information sets.
   The settlement callback receives final contributions for the full deal.
   The public flop is identical across deals. Construction fails on exceeding
   PE_MB_MULTI_STREET_MAX_NODES or PE_MB_MULTI_STREET_MAX_BYTES budget.
   NULL policy means uniform legal actions. */
pe_mb_multi_context_t *pe_mb_multi_create_streets(const pe_mb_multi_rules_t *rules,
    const pe_mb_multi_deal_t *deals, const pe_mb_multi_runout_t *runouts,
    size_t count, pe_mb_multi_settle_fn settle, void *settle_user,
    pe_mb_multi_street_policy_fn policy, void *policy_user);

/* With PE_MB_RESTRICT_FOLD_OR_ALLIN, a player facing a wager may call only
   when the call exhausts their stack. Otherwise folding is forced. Opening
   actions remain check or a legal all-in. Unknown flags are rejected. */
pe_mb_multi_context_t *pe_mb_multi_create_streets_restricted(
    const pe_mb_multi_rules_t *rules, const pe_mb_multi_deal_t *deals,
    const pe_mb_multi_runout_t *runouts, size_t count,
    pe_mb_multi_settle_fn settle, void *settle_user,
    pe_mb_multi_street_policy_fn policy, void *policy_user, unsigned restrictions);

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

/* Ranked settlement variant of the three-street constructor. */
pe_mb_multi_context_t *pe_mb_multi_create_streets_ranked(const pe_mb_multi_rules_t *rules,
    const pe_mb_multi_deal_t *deals, const pe_mb_multi_runout_t *runouts,
    const pe_mb_multi_ranks_t *ranks, size_t count, int hilo,
    pe_mb_multi_street_policy_fn policy, void *policy_user);

pe_mb_multi_context_t *pe_mb_multi_create_streets_ranked_restricted(
    const pe_mb_multi_rules_t *rules, const pe_mb_multi_deal_t *deals,
    const pe_mb_multi_runout_t *runouts, const pe_mb_multi_ranks_t *ranks,
    size_t count, int hilo, pe_mb_multi_street_policy_fn policy,
    void *policy_user, unsigned restrictions);

/* Settle each terminal using native integer side pots. ranks has one entry per
   deal and is only read during creation. Boards must be 2..4. */
pe_mb_multi_context_t *pe_mb_multi_create_ranked(const pe_mb_multi_rules_t *rules,
    const pe_mb_multi_deal_t *deals, const pe_mb_multi_ranks_t *ranks, size_t count,
    int boards, int hilo, pe_mb_multi_policy_fn policy, void *policy_user);

/* Weighted variants use one allocation row per settled pot, in the order
   defined by pe_mb_settle_weighted. Each terminal uses the corresponding
   prefix of the supplied rows. Construction fails if a terminal needs more
   rows. Uncalled refunds are never weighted. Rows are read during creation
   only. The street variant supports two boards and the same restrictions as
   pe_mb_multi_create_streets_ranked_restricted. */
pe_mb_multi_context_t *pe_mb_multi_create_ranked_weighted(const pe_mb_multi_rules_t *rules,
    const pe_mb_multi_deal_t *deals, const pe_mb_multi_ranks_t *ranks, size_t count,
    int boards, int hilo, const pe_mb_board_weights_t *weights, size_t pot_rows,
    pe_mb_multi_policy_fn policy, void *policy_user);
/* Flop-only weighted game with optional response restrictions. */
pe_mb_multi_context_t *pe_mb_multi_create_ranked_weighted_restricted(const pe_mb_multi_rules_t *rules,
    const pe_mb_multi_deal_t *deals, const pe_mb_multi_ranks_t *ranks, size_t count,
    int boards, int hilo, const pe_mb_board_weights_t *weights, size_t pot_rows,
    pe_mb_multi_policy_fn policy, void *policy_user, unsigned restrictions);
pe_mb_multi_context_t *pe_mb_multi_create_streets_ranked_weighted_restricted(
    const pe_mb_multi_rules_t *rules, const pe_mb_multi_deal_t *deals,
    const pe_mb_multi_runout_t *runouts, const pe_mb_multi_ranks_t *ranks,
    size_t count, int hilo, const pe_mb_board_weights_t *weights, size_t pot_rows,
    pe_mb_multi_street_policy_fn policy, void *policy_user, unsigned restrictions);

/* Ranked multi-board street game. Optional weights follow the same per-pot
   convention as the weighted two-board constructor. NULL weights with zero
   rows selects equal board shares. The caller validates runout compatibility
   with private cards and the common visible flops. */
pe_mb_multi_context_t *pe_mb_multi_create_streets_ranked_boards_restricted(
    const pe_mb_multi_rules_t *rules, const pe_mb_multi_deal_t *deals,
    const pe_mb_multi_boards_runout_t *runouts, const pe_mb_multi_ranks_t *ranks,
    size_t count, int boards, int hilo, const pe_mb_board_weights_t *weights,
    size_t pot_rows, pe_mb_multi_boards_policy_fn policy, void *policy_user,
    unsigned restrictions);
const pe_external_game_t *pe_mb_multi_game(pe_mb_multi_context_t *context);
void pe_mb_multi_destroy(pe_mb_multi_context_t *context);
#ifdef __cplusplus
}
#endif
#endif
