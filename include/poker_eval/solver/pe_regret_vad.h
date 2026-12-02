/*
 * pe_regret_vad.h - VAD-CFR reference update primitives.
 *
 * VAD is an experimental reproduction of arXiv:2602.16928v3, Appendix 7.2.1.
 * The helpers are domain rules; storage and execution remain port-owned.
 */
#ifndef POKER_EVAL_PE_REGRET_VAD_H
#define POKER_EVAL_PE_REGRET_VAD_H

#include <poker_eval/solver/pe_solver_config.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct pe_vad_params_t
{
    double ewma_magnitude;
    double normalized_volatility;
    double discount_positive;
    double discount_negative;
} pe_vad_params_t;

int pe_vad_adaptive_params(size_t iteration_index, double magnitude,
                           double ewma_magnitude, pe_vad_params_t *out);
int pe_vad_regret_update(double old_regret, double instantaneous_regret,
                         const pe_vad_params_t *params, double *out);
int pe_vad_regret_update_ablation(
    double old_regret, double instantaneous_regret,
    const pe_vad_params_t *params, pe_experimental_ablation_t ablation,
    double *out);
int pe_vad_policy_vector(const double *old_regrets, const double *deltas,
                         size_t action_count, size_t iteration_index,
                         const pe_vad_params_t *params, double *out_policy);
int pe_vad_policy_vector_combo(const double *old_regrets, const double *deltas,
                               size_t action_count, size_t combo_count,
                               size_t combo, size_t iteration_index,
                               const pe_vad_params_t *params,
                               double *out_policy);
int pe_vad_policy_vector_combo_ablation(
    const double *old_regrets, const double *deltas, size_t action_count,
    size_t combo_count, size_t combo, size_t iteration_index,
    const pe_vad_params_t *params, pe_experimental_ablation_t ablation,
    double *out_policy);
int pe_vad_average_weight(size_t iteration_index, double magnitude,
                          double *out_weight);

#ifdef __cplusplus
}
#endif

#endif
