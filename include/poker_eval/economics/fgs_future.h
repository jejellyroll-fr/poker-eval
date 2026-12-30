/* Bounded future-game evaluation with an explicit matched-blind policy. */
#ifndef POKER_EVAL_ECONOMICS_FGS_FUTURE_H
#define POKER_EVAL_ECONOMICS_FGS_FUTURE_H
#include <poker_eval/economics/bounty.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_FUTURE_MAX_PLAYERS 6
#define PE_FUTURE_MAX_HANDS 8

typedef struct {
    int players, payouts, hands, button;
    double stacks[PE_FUTURE_MAX_PLAYERS];
    double prize[PE_FUTURE_MAX_PLAYERS];
    double bounty[PE_FUTURE_MAX_PLAYERS];
    /* mode 0 means no bounty. Otherwise use pe_bounty_mode_t. */
    int bounty_mode;
    double cash_fraction;
    double small_blind[PE_FUTURE_MAX_HANDS];
    double big_blind[PE_FUTURE_MAX_HANDS];
    double ante[PE_FUTURE_MAX_HANDS];
    /* Positive winner weights by clockwise position from the button.
       All active players match one big blind plus ante, capped at the
       smallest active stack. No discretionary betting is modelled. */
    double winner_weight[PE_FUTURE_MAX_PLAYERS];
} pe_future_config_t;

typedef struct {
    double prize_ev[PE_FUTURE_MAX_PLAYERS];
    double bounty_ev[PE_FUTURE_MAX_PLAYERS];
    double total_ev[PE_FUTURE_MAX_PLAYERS];
    double standard_error[PE_FUTURE_MAX_PLAYERS]; /* total EV, MC only */
    uint64_t nodes, samples, seed;
} pe_future_result_t;

/* Terminal value is static ICM plus cash bounties earned within the horizon.
   Remaining bounty balances have no terminal value. max_nodes bounds all
   visited states in either mode. Exact mode uses samples=0; MC requires >=2.
   Returns -1 on invalid input or exhausted budget, leaving result unchanged. */
int pe_future_evaluate(const pe_future_config_t *config, uint64_t samples,
                       uint64_t seed, uint64_t max_nodes, pe_future_result_t *result);

#ifdef __cplusplus
}
#endif
#endif
