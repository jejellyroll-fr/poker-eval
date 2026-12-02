/*
 * pe_regret.h - Vector regret matching (architecture v3, VEC-03)
 */

#ifndef POKER_EVAL_PE_REGRET_H
#define POKER_EVAL_PE_REGRET_H

#include <stdint.h>
#include <poker_eval/solver/pe_storage_port.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/**
 * Compute vanilla regret-matching strategy probabilities.
 *
 * Both arrays use the storage layout [action][combo]. Positive regrets are
 * normalized independently for every combo. If a combo has no positive
 * regret, all actions receive 1/action_count.
 *
 * @return 0 on success, -1 for NULL arrays or a zero dimension.
 */
int pe_regret_match_vector(const double *regrets, double *strategy,
                           uint16_t action_count, pe_combo_count_t combo_count);

/**
 * Apply one regret-delta batch using CFR+ semantics.
 *
 * The delta is accumulated first and the complete span is clamped once at
 * the end of the call. Callers invoke this once per iteration, never once per
 * traversal visit, so negative cumulative regret cannot leak into the next
 * iteration and the update remains order-independent within the batch.
 *
 * @return 0 on success, -1 for NULL arrays, a zero length, or non-finite data.
 */
int pe_regret_plus_apply_delta(double *regrets, const double *delta,
                               size_t count);

/** Compute regret-matching+ probabilities from a clamped regret span. */
int pe_regret_match_plus_vector(const double *regrets, double *strategy,
                               uint16_t action_count, pe_combo_count_t combo_count);

/**
 * Predictive regret-matching+ policy from PCFR+ (Farina et al., 2021).
 * `prediction` is the previous instantaneous loss-prediction vector and
 * `previous_strategy` is the policy used to produce it. Each combo computes
 * [regret + <prediction, previous_strategy> - prediction]_+ and normalizes
 * the result, falling back to uniform when its positive mass is zero.
 */
int pe_regret_predictive_plus_vector(const double *regrets,
                                     const double *prediction,
                                     const double *previous_strategy,
                                     double *strategy,
                                     uint16_t action_count,
                                     pe_combo_count_t combo_count);

/** PDCFR+ predictive policy using t^alpha/(t^alpha+1) on cumulative
 * regrets before adding the predicted instantaneous regret. `iteration` may
 * be zero for the initial uniform policy. */
int pe_regret_predictive_discounted_plus_vector(
    const double *regrets, const double *prediction,
    const double *previous_strategy, double alpha, uint64_t iteration,
    double *strategy, uint16_t action_count, pe_combo_count_t combo_count);

/** Resolve t^alpha/(t^alpha+1), with the defined zero factor at t=0. */
int pe_pdcfr_discount_factor(double alpha, uint64_t iteration,
                             double *out_factor);

/** Apply WOP-CFR's signed, asymmetric discount update (iteration is 1-based). */
int pe_wop_regret_update(double old_regret, double instantaneous_regret,
                         uint64_t iteration, double *out_regret);
int pe_wop_regret_update_ablation(
    double old_regret, double instantaneous_regret, uint64_t iteration,
    pe_experimental_ablation_t ablation, double *out_regret);

/** WOP-CFR next-policy projection from updated cumulative regret and this
 * iteration's instantaneous regret, using t-dependent optimism and 1.5 power. */
int pe_wop_policy_vector(const double *regrets, const double *instantaneous,
                         uint64_t iteration, double *strategy,
                         uint16_t action_count, pe_combo_count_t combo_count);
int pe_wop_policy_vector_ablation(
    const double *regrets, const double *instantaneous, uint64_t iteration,
    double *strategy, uint16_t action_count, pe_combo_count_t combo_count,
    pe_experimental_ablation_t ablation);

/** Resolve the HS-PCFR+ averaging exponent for one iteration. */
int pe_pcfr_gamma_resolve(pe_pcfr_schedule_t schedule, uint64_t horizon,
                          uint64_t iteration, double *out_gamma);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_REGRET_H */
