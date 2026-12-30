#ifndef POKER_EVAL_ECONOMICS_TOURNAMENT_UTILITY_H
#define POKER_EVAL_ECONOMICS_TOURNAMENT_UTILITY_H

#include <poker_eval/economics/icm.h>
#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_TOURNAMENT_MAX_LEVELS 16

typedef struct {
    int32_t small_blind, big_blind, ante;
} pe_tournament_blind_level_t;

typedef struct {
    size_t level_count;
    pe_tournament_blind_level_t levels[PE_TOURNAMENT_MAX_LEVELS];
    /* Three uppercase currency characters. Utilities use currency units. */
    char currency[4];
} pe_tournament_conditions_t;

typedef struct {
    int num_players;
    int32_t stacks[ICM_MAX_PLAYERS];
    /* Zero for active players. Eliminated players require an explicit,
       one-based finishing position resolved by the tournament rules. */
    int finish_position[ICM_MAX_PLAYERS];
    /* Immediate cash bounty in the same currency as the payout ladder. */
    double cash_reward[ICM_MAX_PLAYERS];
    size_t blind_level;
    uint32_t eligible_mask;
    /* Remaining progressive bounty balances, in the declared currency. */
    double bounty_balance[ICM_MAX_PLAYERS];
} pe_tournament_terminal_t;

typedef struct {
    double prize_ev[ICM_MAX_PLAYERS];
    double bounty_ev[ICM_MAX_PLAYERS];
    double total[ICM_MAX_PLAYERS];
} pe_tournament_utility_t;

/* Evaluate active stacks by static ICM and pay explicit places to busted
   players. Future bounty balances are not assigned an implicit cash value.
   Returns -1 on invalid input, leaving output unchanged. */
int pe_tournament_terminal_evaluate(const pe_tournament_terminal_t *terminal,
                                    const double *payouts, int num_payouts,
                                    pe_tournament_utility_t *out);

#ifdef __cplusplus
}
#endif
#endif
