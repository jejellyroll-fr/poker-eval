/*
 * pe_strategy_practice.h - reusable strategy practice metrics
 *
 * These value-only operations stay in the solver domain. Interactive tools
 * own randomness, input, session files and presentation.
 */
#ifndef POKER_EVAL_PE_STRATEGY_PRACTICE_H
#define POKER_EVAL_PE_STRATEGY_PRACTICE_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_STRATEGY_PRACTICE_VERSION_1 1u
#define PE_STRATEGY_PRACTICE_MAX_ACTIONS 256u

typedef enum pe_strategy_practice_status_v1_t {
    PE_STRATEGY_PRACTICE_OK = 0,
    PE_STRATEGY_PRACTICE_ERR_INVALID_INPUT
} pe_strategy_practice_status_v1_t;

/**
 * Compare repeated user choices with a target mixed strategy. Returns total
 * variation distance, 0.5 * sum(|observed frequency - target probability|),
 * for one exact decision context. A zero-trial sample is invalid.
 */
pe_strategy_practice_status_v1_t pe_strategy_frequency_fidelity_v1(
    const double *target_probabilities,
    const size_t *observed_action_counts,
    size_t action_count,
    double *out_total_variation,
    size_t *out_trials);

/**
 * Select the action whose cumulative target probability contains `draw`.
 * `draw` must be in [0,1); callers supply it from a seeded RNG when they need
 * reproducible mix practice. No random state is stored in this domain API.
 */
pe_strategy_practice_status_v1_t pe_strategy_mix_sample_v1(
    const double *target_probabilities,
    size_t action_count,
    double draw,
    size_t *out_action);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_STRATEGY_PRACTICE_H */
