/*
 * pe_population_model.h - bounded population-frequency and finite-model
 * evaluation primitives (issue #460).
 *
 * These functions operate on one already-validated decision context. They do
 * not infer private-card policies from aggregate action observations and do
 * not create an equilibrium or exploitability guarantee.
 */

#ifndef POKER_EVAL_PE_POPULATION_MODEL_H
#define POKER_EVAL_PE_POPULATION_MODEL_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_POPULATION_MODEL_MAX_ACTIONS 256u
#define PE_POPULATION_MODEL_HASH_BYTES 72u

typedef enum pe_population_model_status_v1_t {
    PE_POPULATION_MODEL_OK = 0,
    PE_POPULATION_MODEL_ERR_INVALID = 1
} pe_population_model_status_v1_t;

/** Smoothed action frequencies and per-action Wilson intervals. */
typedef struct pe_population_frequency_v1_t {
    uint32_t version;
    uint32_t action_count;
    uint64_t opportunities;
    uint64_t observed;
    double observation_coverage;
    double prior_per_action;
    double confidence_level;
    double mean[PE_POPULATION_MODEL_MAX_ACTIONS];
    double lower[PE_POPULATION_MODEL_MAX_ACTIONS];
    double upper[PE_POPULATION_MODEL_MAX_ACTIONS];
    /* Aggregate observations do not identify hand-conditional policies. */
    uint8_t hand_conditional_policy_identified;
    /* Selection and censoring effects are reported as unknown by this API. */
    uint8_t selection_bias_corrected;
} pe_population_frequency_v1_t;

/**
 * Calibrate aggregate action counts for one declared decision context.
 * `observed_counts` must sum to no more than `opportunities`; omitted
 * opportunities remain unobserved and are reflected in coverage. Frequencies
 * use a symmetric Dirichlet prior. Confidence intervals use the Wilson score
 * interval over observed counts and are descriptive of the observed sample;
 * this function does not correct selection or showdown bias.
 */
pe_population_model_status_v1_t pe_population_calibrate_frequencies_v1(
    const uint64_t *observed_counts, size_t action_count,
    uint64_t opportunities, double prior_per_action,
    double confidence_level, pe_population_frequency_v1_t *out);

/** Hand-conditional policy rows for comparison with aggregate observations. */
typedef struct pe_population_observed_policy_row_v1_t {
    const char *row_id;
    double range_weight;
    double baseline_root_reach;
    double candidate_root_reach;
    const double *baseline_policy;
    const double *candidate_policy;
} pe_population_observed_policy_row_v1_t;

/** Aggregate observation fit for a pair of reach-weighted policies. */
typedef struct pe_population_observed_policy_fit_v1_t {
    uint32_t version;
    uint32_t action_count;
    uint32_t row_count;
    uint64_t opportunities;
    uint64_t observed;
    double observation_coverage;
    double prior_per_action;
    double confidence_level;
    double observed_mean[PE_POPULATION_MODEL_MAX_ACTIONS];
    double observed_lower[PE_POPULATION_MODEL_MAX_ACTIONS];
    double observed_upper[PE_POPULATION_MODEL_MAX_ACTIONS];
    double baseline_predicted[PE_POPULATION_MODEL_MAX_ACTIONS];
    double candidate_predicted[PE_POPULATION_MODEL_MAX_ACTIONS];
    double baseline_absolute_frequency_gap[PE_POPULATION_MODEL_MAX_ACTIONS];
    double candidate_absolute_frequency_gap[PE_POPULATION_MODEL_MAX_ACTIONS];
    double baseline_brier_score;
    double candidate_brier_score;
    double baseline_log_loss;
    double candidate_log_loss;
    uint8_t frequency_gap_available;
    uint8_t baseline_brier_available;
    uint8_t candidate_brier_available;
    uint8_t baseline_log_loss_available;
    uint8_t candidate_log_loss_available;
} pe_population_observed_policy_fit_v1_t;

/**
 * Fit aggregate action counts against two hand-conditional policies. Policy
 * predictions are weighted by range weight times each policy's root reach;
 * each policy is normalized over its own reachable rows. `opportunities` is
 * the declared observation denominator; unobserved opportunities affect
 * coverage and are not imputed. Aggregate observations never identify a
 * unique private-hand policy, and this result does not correct selection bias.
 */
pe_population_model_status_v1_t pe_population_fit_observed_policy_rows_v1(
    const pe_population_observed_policy_row_v1_t *rows, size_t row_count,
    size_t action_count, const uint64_t *observed_counts,
    uint64_t opportunities, double prior_per_action, double confidence_level,
    pe_population_observed_policy_fit_v1_t *out);

/** Predictive score of a frozen action distribution on observed outcomes. */
typedef struct pe_population_predictive_score_v1_t {
    uint32_t version;
    uint32_t action_count;
    uint64_t opportunities;
    uint64_t observed;
    double observation_coverage;
    double brier_score;
    double log_loss;
    /* No observed outcomes means both scores are unavailable, not zero. */
    uint8_t score_available;
    /* A zero-probability action observed in validation makes log loss infinite. */
    uint8_t log_loss_available;
} pe_population_predictive_score_v1_t;

/**
 * Score a normalized predicted action distribution against held-out counts.
 * Brier and log loss are averaged over observed outcomes, not declared
 * opportunities; missing outcomes affect coverage but are never imputed.
 * A zero predicted probability with positive observed count leaves Brier
 * available and marks log loss unavailable instead of returning infinity.
 */
pe_population_model_status_v1_t pe_population_score_frequencies_v1(
    const double *predicted_probabilities, const uint64_t *observed_counts,
    size_t action_count, uint64_t opportunities,
    pe_population_predictive_score_v1_t *out);

/** EVs against one fully specified member of a finite opponent-model set. */
typedef struct pe_population_ev_scenario_v1_t {
    const char *context_hash;
    const char *legal_actions_hash;
    const char *scenario_hash;
    double weight;
    const double *action_ev;
    /* Optional standard errors; NULL means the scenario has point estimates. */
    const double *action_ev_standard_error;
} pe_population_ev_scenario_v1_t;

/** Nominal and worst-case action values over an explicitly finite set. */
typedef struct pe_population_robust_result_v1_t {
    uint32_t version;
    uint32_t action_count;
    uint32_t scenario_count;
    uint32_t robust_action;
    double normalized_weight_sum;
    double nominal_ev[PE_POPULATION_MODEL_MAX_ACTIONS];
    double worst_case_lower_ev[PE_POPULATION_MODEL_MAX_ACTIONS];
} pe_population_robust_result_v1_t;

/**
 * Evaluate a finite, predeclared opponent-model set. All scenarios must use
 * the same exact context and legal-action hashes. The robust action maximizes
 * the minimum uncertainty-adjusted EV across the supplied models only; this
 * is not a universal best-response or exploitability bound.
 */
pe_population_model_status_v1_t pe_population_robust_evaluate_v1(
    const pe_population_ev_scenario_v1_t *scenarios, size_t scenario_count,
    size_t action_count, double uncertainty_multiplier,
    pe_population_robust_result_v1_t *out);

/** Summary for one complete policy evaluated against fixed opponent models. */
typedef struct pe_population_policy_metrics_v1_t {
    double nominal_ev;
    double worst_case_lower_ev;
    double weighted_q10_lower_ev;
    double nominal_fixed_opponent_br_gap;
    double worst_case_fixed_opponent_br_gap;
} pe_population_policy_metrics_v1_t;

/** Paired comparison of a candidate with a declared baseline policy. */
typedef struct pe_population_policy_comparison_v1_t {
    uint32_t version;
    uint32_t action_count;
    uint32_t scenario_count;
    double normalized_weight_sum;
    pe_population_policy_metrics_v1_t baseline;
    pe_population_policy_metrics_v1_t candidate;
    /* Candidate EV minus baseline EV in each same fixed-model scenario. */
    double nominal_delta_ev;
    double worst_case_delta_ev;
    double weighted_q10_delta_ev;
} pe_population_policy_comparison_v1_t;

/**
 * Compare two complete action distributions using the same fixed-opponent
 * action-EV scenarios. Policies must be finite distributions in [0, 1]; they
 * are never silently normalized. The uncertainty penalty is the conservative
 * sum of policy-weighted per-action standard errors. The reported best
 * response gap is exact only for this one decision context and these action
 * values; it is not a full-game exploitability bound.
 *
 * The worst-case fields include every declared scenario, including a scenario
 * whose nominal weight is zero. Weighted means and quantiles use the supplied
 * scenario weights. The q10 values are empirical weighted lower deciles.
 */
pe_population_model_status_v1_t pe_population_compare_policies_v1(
    const pe_population_ev_scenario_v1_t *scenarios, size_t scenario_count,
    size_t action_count, double uncertainty_multiplier,
    const double *baseline_policy, const double *candidate_policy,
    pe_population_policy_comparison_v1_t *out);

/** Paired root-value comparison when an intervention changes context reach. */
typedef struct pe_population_root_policy_metrics_v1_t {
    double nominal_root_ev;
    double worst_case_lower_root_ev;
    double weighted_q10_lower_root_ev;
    double root_opportunity_mass;
} pe_population_root_policy_metrics_v1_t;

typedef struct pe_population_root_policy_comparison_v1_t {
    uint32_t version;
    uint32_t scenario_count;
    double normalized_weight_sum;
    pe_population_root_policy_metrics_v1_t baseline;
    pe_population_root_policy_metrics_v1_t candidate;
    double nominal_delta_root_ev;
    double worst_case_delta_root_ev;
    double weighted_q10_delta_root_ev;
} pe_population_root_policy_comparison_v1_t;

/**
 * Compare paired root contributions for one decision context. Each scenario
 * supplies the conditional action EVs and model weight; callers also provide
 * baseline/candidate reach and a common opportunity mass for each scenario.
 * Root value is reach * opportunity mass * conditional EV. Reach must be in
 * [0, 1] and may differ between policies to reflect changed upstream paths.
 * The existing fixed-opponent policy comparison validates the context, action
 * values and policy distributions. Observation denominators and range/reach
 * provenance still need validation by the research adapter. This remains a
 * finite-model, one-context result, not a global strategy improvement claim.
 */
pe_population_model_status_v1_t pe_population_compare_root_policies_v1(
    const pe_population_ev_scenario_v1_t *scenarios, size_t scenario_count,
    size_t action_count, double uncertainty_multiplier,
    const double *baseline_policy, const double *candidate_policy,
    const double *baseline_root_reach, const double *candidate_root_reach,
    const double *opportunity_mass,
    pe_population_root_policy_comparison_v1_t *out);

/** One native row of a hand-conditional root policy comparison. */
typedef struct pe_population_root_policy_row_v1_t {
    const char *row_id;
    double range_weight;
    double baseline_root_reach;
    double candidate_root_reach;
    const double *baseline_policy;
    const double *candidate_policy;
    const double *action_ev;
    /* Optional conservative per-action standard errors. */
    const double *action_ev_standard_error;
} pe_population_root_policy_row_v1_t;

/** A finite-model scenario containing hand-conditional decision rows. */
typedef struct pe_population_root_policy_rows_scenario_v1_t {
    const char *context_hash;
    const char *legal_actions_hash;
    const char *model_hash;
    const char *scenario_hash;
    double weight;
    double opportunity_mass;
    const pe_population_root_policy_row_v1_t *rows;
    size_t row_count;
} pe_population_root_policy_rows_scenario_v1_t;

/**
 * Compare root contributions where action distributions and EVs vary by
 * hand/context row. Range weights must sum to one per scenario; root reach
 * may vary by row and policy. The same row IDs and legal action order are
 * required in every model. EV uncertainty uses a conservative sum of
 * policy-weighted standard errors. This is a finite-set result over the
 * supplied rows and models only.
 */
pe_population_model_status_v1_t pe_population_compare_root_policy_rows_v1(
    const pe_population_root_policy_rows_scenario_v1_t *scenarios,
    size_t scenario_count, size_t action_count, double uncertainty_multiplier,
    pe_population_root_policy_comparison_v1_t *out);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_POPULATION_MODEL_H */
