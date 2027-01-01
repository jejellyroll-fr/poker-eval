/* Immediate tournament bounty transitions after a settled hand. */
#ifndef POKER_EVAL_ECONOMICS_BOUNTY_H
#define POKER_EVAL_ECONOMICS_BOUNTY_H

#include <stddef.h>
#include <stdint.h>

#ifndef ICM_MAX_PLAYERS
#define ICM_MAX_PLAYERS 23
#endif

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    PE_BOUNTY_FIXED = 1,
    PE_BOUNTY_PROGRESSIVE = 2
} pe_bounty_mode_t;

typedef struct {
    int num_players;
    pe_bounty_mode_t mode;
    /* Fraction paid immediately in progressive mode. Fixed mode pays all. */
    double cash_fraction;
    double stacks_before[ICM_MAX_PLAYERS];
    double stacks_after[ICM_MAX_PLAYERS];
    double bounty_before[ICM_MAX_PLAYERS];
    /* [victim][recipient], supplied by the hand settlement and tournament
     * rules. Each newly eliminated player's shares must sum to one. All other
     * rows must be zero. By default only surviving other players can receive
     * shares. An explicit self-cash rule can also pay the victim. */
    double knockout_share[ICM_MAX_PLAYERS][ICM_MAX_PLAYERS];
} pe_bounty_input_t;

typedef struct {
    double cash_reward[ICM_MAX_PLAYERS];
    double bounty_after[ICM_MAX_PLAYERS];
    int eliminated[ICM_MAX_PLAYERS];
} pe_bounty_result_t;

/* Apply a single settled-hand transition. Chip totals must be conserved.
 * Returns 0 on success and -1 for invalid states. Output is unchanged on
 * failure. Side-pot and tie attribution must be resolved by the caller using
 * the applicable tournament rules. No prize EV or future-game estimate is
 * produced by this function. */
int pe_bounty_apply(const pe_bounty_input_t *input, pe_bounty_result_t *result);

typedef enum {
    PE_BOUNTY_SELF_REJECT = 0,
    /* A self-attributed share is paid entirely in cash to the eliminated
       player, including in progressive mode. No balance survives. */
    PE_BOUNTY_SELF_CASH = 1
} pe_bounty_self_rule_t;
/* Explicit room rule for self attribution. Other eliminated recipients remain
   invalid. The default pe_bounty_apply always rejects self attribution. */
int pe_bounty_apply_with_rule(const pe_bounty_input_t *input,
                              pe_bounty_self_rule_t self_rule, pe_bounty_result_t *result);

typedef struct {
    double reward;
    double probability;
} pe_bounty_outcome_t;

/* Conditional mystery reward distribution for one eligible knockout.
 * Probabilities must sum to one. The caller supplies the event-specific
 * distribution. Returns expected reward and variance in currency units and
 * squared currency units respectively. Outputs are unchanged on failure. */
int pe_bounty_mystery_moments(const pe_bounty_outcome_t *outcomes, size_t count,
                             double *mean, double *variance);

/* A room-specific distribution for a particular event and recipient. The
 * eligibility mask is part of the event state. Outcome storage remains owned
 * by the caller. */
typedef struct {
    uint64_t event_state;
    uint32_t eligible_mask;
    int recipient;
    const pe_bounty_outcome_t *outcomes;
    size_t count;
} pe_bounty_conditional_distribution_t;

/* Resolve exactly one matching event/recipient distribution. Missing,
 * ambiguous, ineligible or inconsistent states fail without changing outputs. */
int pe_bounty_mystery_conditional(
    const pe_bounty_conditional_distribution_t *distributions, size_t count,
    uint64_t event_state, uint32_t eligible_mask, int num_players, int recipient,
    double *mean, double *variance);

#ifdef __cplusplus
}
#endif
#endif
