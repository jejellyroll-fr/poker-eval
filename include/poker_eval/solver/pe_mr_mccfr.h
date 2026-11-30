/*
 * pe_mr_mccfr.h - coupled multilevel residual estimator primitive (#360)
 *
 * Domain-level estimator only. Sampling/evaluation adapters provide values
 * for matched legal deals and remain responsible for the target measure.
 */

#ifndef POKER_EVAL_PE_MR_MCCFR_H
#define POKER_EVAL_PE_MR_MCCFR_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct pe_mr_mccfr_t pe_mr_mccfr_t;

typedef struct pe_mr_mccfr_ticket_t {
    uint64_t generation;
    uint32_t residual_level; /* Levels are numbered 1..L; V0 is always base. */
} pe_mr_mccfr_ticket_t;

/* `initial_costs` has residual_level_count positive values; NULL uses unit
 * costs. probability_floor must be positive and L*floor < 1. */
pe_mr_mccfr_t *pe_mr_mccfr_create(size_t residual_level_count,
                                   size_t action_count,
                                   double probability_floor,
                                   const double *initial_costs);
void pe_mr_mccfr_destroy(pe_mr_mccfr_t *estimator);

/* Draw a level using a caller-owned uniform variate in [0,1). The distribution
 * is predictable from prior samples only. A ticket becomes stale after one
 * successful estimate update. */
int pe_mr_mccfr_choose_level(pe_mr_mccfr_t *estimator,
                             double uniform_0_1,
                             pe_mr_mccfr_ticket_t *out_ticket,
                             double *out_probability);

/* Return V0 + (V_l - V_(l-1))/p_l componentwise. The two adjacent level
 * values must refer to the same coupled sample_id. base_values may come from
 * an independent fresh draw from the same target law. `observed_pair_cost`
 * updates the cost estimate for future level allocation. Outputs and state
 * remain unchanged on invalid input or stale ticket. out_estimate_capacity
 * must cover action_count values. */
int pe_mr_mccfr_estimate_update(
    pe_mr_mccfr_t *estimator,
    const pe_mr_mccfr_ticket_t *ticket,
    const double *base_values,
    const double *lower_level_values,
    const double *upper_level_values,
    uint64_t lower_sample_id,
    uint64_t upper_sample_id,
    double observed_pair_cost,
    size_t out_estimate_capacity,
    double *out_estimate);

/* Copy the current residual-level probabilities and empirical second-moment
 * and cost summaries. Each output array is optional; a supplied array needs
 * residual_level_count elements. */
int pe_mr_mccfr_get_profile(const pe_mr_mccfr_t *estimator,
                            double *out_probabilities,
                            double *out_second_moments,
                            double *out_mean_costs,
                            uint64_t *out_sample_counts,
                            size_t capacity);

/* Number of residual levels. */
size_t pe_mr_mccfr_level_count(const pe_mr_mccfr_t *estimator);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_MR_MCCFR_H */
