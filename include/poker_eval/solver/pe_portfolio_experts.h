/*
 * pe_portfolio_experts.h - full-information Hedge over shared CFR feedback
 *
 * This domain primitive mixes policies proposed by caller-owned experts at
 * one information set. It does not implement or own the experts.
 */

#ifndef POKER_EVAL_PE_PORTFOLIO_EXPERTS_H
#define POKER_EVAL_PE_PORTFOLIO_EXPERTS_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct pe_portfolio_experts_t pe_portfolio_experts_t;

/* utility_min/max bound every action utility. learning_rate applies to
 * utilities normalized to [0,1] and must be finite and positive. */
pe_portfolio_experts_t *pe_portfolio_experts_create(
    size_t expert_count, size_t action_count, double learning_rate,
    double utility_min, double utility_max);
void pe_portfolio_experts_destroy(pe_portfolio_experts_t *portfolio);

/* One online round. Policies are expert_count x action_count, row-major;
 * each row must be a finite probability simplex. All experts receive the
 * same action_utilities vector from the actually played profile. The policy
 * is mixed using weights from prior rounds, then weights are updated for the
 * next round. Output arrays have action_count and expert_count elements;
 * optional expert_rewards may be NULL. Output buffers must not alias inputs. */
int pe_portfolio_experts_step(pe_portfolio_experts_t *portfolio,
                              const double *expert_policies,
                              const double *action_utilities,
                              double *out_mixed_policy,
                              double *out_expert_rewards,
                              double *out_mixed_reward);

uint64_t pe_portfolio_experts_rounds(const pe_portfolio_experts_t *portfolio);

/* Standard Hedge upper bound on meta-regret versus the best fixed expert on
 * the same bounded, full-information utility sequence. It says nothing about
 * the experts' own regret; that must be proved for the shared sequence. */
double pe_portfolio_experts_meta_regret_bound(
    const pe_portfolio_experts_t *portfolio);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_PORTFOLIO_EXPERTS_H */
