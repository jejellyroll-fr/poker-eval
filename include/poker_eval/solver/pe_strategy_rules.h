/*
 * pe_strategy_rules.h - bounded, context-scoped strategy rule extraction
 *
 * The extractor is a solver-domain service. It consumes caller-provided row
 * batches and writes typed candidates into caller-owned storage; adapters own
 * files, JSON and command-line concerns.
 */
#ifndef POKER_EVAL_PE_STRATEGY_RULES_H
#define POKER_EVAL_PE_STRATEGY_RULES_H

#include <poker_eval/solver/pe_hand_features.h>
#include <poker_eval/solver/pe_strategy_analysis.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_STRATEGY_RULES_VERSION_1 1u
#define PE_STRATEGY_RULES_MAX_CRITERIA 4u

typedef struct pe_strategy_rule_row_v1_t {
    mask_t hand;
    /* Caller-supplied weight for this single frozen decision context. */
    double reach_weight;
    const double *action_probabilities;
    /* Conditional action EV only; NULL means unavailable for this row. */
    const double *conditional_action_ev;
} pe_strategy_rule_row_v1_t;

typedef int (*pe_strategy_rule_read_batch_v1_fn)(
    void *user_data, uint64_t offset, pe_strategy_rule_row_v1_t *rows,
    size_t capacity, size_t *out_count);

typedef struct pe_strategy_rule_source_v1_t {
    uint32_t version;
    const pe_strategy_context_v1_t *context;
    uint32_t hand_card_count;
    uint32_t action_count;
    uint32_t feature_dimensions;
    pe_strategy_ev_kind_v1_t ev_kind;
    char ev_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    uint64_t row_count;
    size_t batch_rows;
    pe_strategy_rule_read_batch_v1_fn read_batch;
    void *user_data;
} pe_strategy_rule_source_v1_t;

typedef enum pe_strategy_rule_mode_v1_t {
    /* Return the measured mixed action distribution for the matching rule. */
    PE_STRATEGY_RULE_MIXED_DISTRIBUTION = 1,
    /* Return one action only when the configured dominance criteria qualify. */
    PE_STRATEGY_RULE_DOMINANT_ACTION = 2
} pe_strategy_rule_mode_v1_t;

typedef struct pe_strategy_rule_options_v1_t {
    uint32_t version;
    uint32_t max_criteria;
    size_t max_rules;
    size_t minimum_support_combos;
    double minimum_support_weight;
    double minimum_weighted_probability;
    double minimum_dominant_combo_fraction;
    double minimum_probability_margin;
    pe_strategy_rule_mode_v1_t mode;
} pe_strategy_rule_options_v1_t;

typedef enum pe_strategy_rule_absence_reason_v1_t {
    PE_STRATEGY_RULE_ABSENCE_NONE = 0,
    PE_STRATEGY_RULE_ABSENCE_NO_SOURCE_MASS = 1u << 0,
    PE_STRATEGY_RULE_ABSENCE_NO_CANDIDATE = 1u << 1,
    PE_STRATEGY_RULE_ABSENCE_SUPPORT = 1u << 2,
    PE_STRATEGY_RULE_ABSENCE_THRESHOLD = 1u << 3,
    PE_STRATEGY_RULE_ABSENCE_COMPLEXITY = 1u << 4,
    PE_STRATEGY_RULE_ABSENCE_BUDGET = 1u << 5,
    PE_STRATEGY_RULE_ABSENCE_DATA_UNAVAILABLE = 1u << 6
} pe_strategy_rule_absence_reason_v1_t;

typedef struct pe_strategy_rule_candidate_v1_t {
    uint32_t predicate_dimensions;
    uint64_t predicate_key;
    size_t support_combos;
    size_t positive_reach_combos;
    double support_weight;
    double weighted_action_mass[PE_HF_MAX_ACTIONS];
    double mean_action_probability[PE_HF_MAX_ACTIONS];
    size_t conditional_ev_combos;
    double conditional_ev_weight;
    double mean_conditional_action_ev[PE_HF_MAX_ACTIONS];
    double dominant_combo_fraction[PE_HF_MAX_ACTIONS];
    int32_t dominant_action; /* -1 when no unique dominant action exists */
    double dominant_probability_margin;
    uint8_t qualifies;
} pe_strategy_rule_candidate_v1_t;

typedef struct pe_strategy_rule_result_v1_t {
    uint32_t version;
    pe_strategy_rule_mode_v1_t mode;
    pe_strategy_context_v1_t context;
    uint32_t action_count;
    uint32_t feature_dimensions;
    pe_strategy_ev_kind_v1_t ev_kind;
    char ev_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    uint64_t rows_with_conditional_ev;
    double conditional_ev_reach_weight;
    uint64_t rows_expected;
    uint64_t rows_read;
    uint8_t complete;
    uint8_t budget_exhausted;
    uint8_t rules_limited;
    size_t candidate_count;
    size_t candidate_capacity;
    pe_strategy_rule_candidate_v1_t *candidates;
    double source_action_mass[PE_HF_MAX_ACTIONS];
    uint32_t action_absence_reasons[PE_HF_MAX_ACTIONS];
} pe_strategy_rule_result_v1_t;

/** Per-action fidelity metrics, weighted by the source reach. */
typedef struct pe_strategy_rule_action_metrics_v1_t {
    double source_action_mass;
    double predicted_action_mass;
    /* Sum of reach * min(source probability, predicted probability). */
    double matched_action_mass;
    double omitted_source_mass;
    double uncovered_source_action_mass;
    double covered_source_action_mass;
    double precision;
    double recall;
    uint8_t precision_defined;
    uint8_t recall_defined;
} pe_strategy_rule_action_metrics_v1_t;

/**
 * Independent, row-wise evaluation of a complete resolved rule set against
 * the full frozen source stream. Fidelity and coverage are kept separate:
 * the total-variation score is conditional on covered reach, while abstained
 * reach is reported explicitly. This API evaluates no game EV or exploitability.
 */
typedef struct pe_strategy_rule_evaluation_v1_t {
    uint32_t version;
    uint32_t action_count;
    uint64_t rows_expected;
    uint64_t rows_read;
    uint64_t rows_covered;
    uint64_t rows_abstained;
    uint64_t rows_positive_reach;
    uint64_t rows_positive_reach_covered;
    uint64_t rows_with_overlap;
    uint64_t overlap_matches;
    uint64_t rows_with_conflict;
    uint64_t rows_with_conditional_ev;
    double total_reach_weight;
    double covered_reach_weight;
    double abstained_reach_weight;
    double conditional_ev_reach_weight;
    uint64_t conditional_ev_rule_rows;
    double conditional_ev_rule_reach_weight;
    double conditional_ev_rule_loss_weighted;
    /* Signed simplified-rule value minus frozen-source value on matched rows. */
    double conditional_ev_source_delta_weighted;
    uint8_t conditional_ev_rule_metrics_defined;
    /* Mean 1/2 L1 distance over covered reach only; undefined if no coverage. */
    double covered_weighted_total_variation;
    uint8_t total_variation_defined;
    uint8_t complete;
    double source_action_mass_covered[PE_HF_MAX_ACTIONS];
    pe_strategy_rule_action_metrics_v1_t actions[PE_HF_MAX_ACTIONS];
} pe_strategy_rule_evaluation_v1_t;

typedef enum pe_strategy_rule_fallback_v1_t {
    /* Unmatched rows remain unresolved; the evaluated profile is incomplete. */
    PE_STRATEGY_RULE_FALLBACK_ABSTAIN = 1,
    /* Reuse the frozen source policy only for unmatched rows in this stream. */
    PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY = 2
} pe_strategy_rule_fallback_v1_t;

/** Profile-level summary derived from an independently completed row pass. */
typedef struct pe_strategy_rule_fallback_summary_v1_t {
    uint32_t version;
    pe_strategy_rule_fallback_v1_t fallback;
    uint8_t complete;
    uint8_t total_variation_defined;
    uint64_t rows_resolved;
    uint64_t rows_fallback;
    double resolved_reach_weight;
    double fallback_reach_weight;
    /* TV over resolved reach; source-policy fallback contributes exactly 0. */
    double resolved_weighted_total_variation;
} pe_strategy_rule_fallback_summary_v1_t;

/** Pairwise matched-coverage/complexity comparison for two evaluated rules. */
typedef struct pe_strategy_rule_comparison_input_v1_t {
    uint32_t version;
    const pe_strategy_rule_result_v1_t *simpler_rules;
    const pe_strategy_rule_evaluation_v1_t *simpler_evaluation;
    const pe_strategy_rule_result_v1_t *complexer_rules;
    const pe_strategy_rule_evaluation_v1_t *complexer_evaluation;
    double coverage_tolerance;
    /* In the declared conditional-EV unit of both sources. */
    double ev_loss_tolerance;
} pe_strategy_rule_comparison_input_v1_t;

typedef struct pe_strategy_rule_comparison_v1_t {
    uint32_t version;
    uint64_t simpler_rule_count;
    uint64_t complexer_rule_count;
    double simpler_coverage;
    double complexer_coverage;
    double coverage_difference;
    uint8_t matched_coverage;
    uint8_t matched_complexity;
    uint8_t economic_metrics_defined;
    uint8_t economic_equivalent;
    /* +1: simpler set has lower EV loss; -1: complexer set; 0: within tolerance. */
    int8_t simpler_economic_advantage;
    double simpler_mean_conditional_ev_loss;
    double complexer_mean_conditional_ev_loss;
    /* complexer loss minus simpler loss; positive favors the simpler set. */
    double complexer_minus_simpler_ev_loss;
    uint8_t matched_tradeoff_comparable;
} pe_strategy_rule_comparison_v1_t;

enum {
    PE_STRATEGY_RULE_PARETO_COVERAGE = 1u << 0,
    PE_STRATEGY_RULE_PARETO_COMPLEXITY = 1u << 1,
    PE_STRATEGY_RULE_PARETO_CONDITIONAL_EV = 1u << 2
};

/** Scalar tradeoff point projected from a complete evaluation. */
typedef struct pe_strategy_rule_tradeoff_point_v1_t {
    uint32_t version;
    uint64_t rule_count;
    double covered_reach_weight;
    double total_reach_weight;
    double conditional_ev_reach_weight;
    double conditional_ev_loss_per_reach;
    uint8_t conditional_ev_loss_defined;
} pe_strategy_rule_tradeoff_point_v1_t;

typedef enum pe_strategy_rule_status_v1_t {
    PE_STRATEGY_RULE_OK = 0,
    PE_STRATEGY_RULE_ERR_INVALID_INPUT,
    PE_STRATEGY_RULE_ERR_INVALID_ROW,
    PE_STRATEGY_RULE_ERR_READ,
    PE_STRATEGY_RULE_ERR_BUDGET,
    PE_STRATEGY_RULE_ERR_CONTEXT,
    PE_STRATEGY_RULE_ERR_UNRESOLVED
} pe_strategy_rule_status_v1_t;

#define PE_STRATEGY_RETAINED_VALUE_LABEL_BYTES 64u
#define PE_STRATEGY_RETAINED_VALUE_UNIT_BYTES 24u
#define PE_STRATEGY_RETAINED_VALUE_MEASURE_BYTES 48u

typedef enum pe_strategy_retained_value_scope_v1_t {
    PE_STRATEGY_RETAINED_VALUE_ROOT_WEIGHTED = 1,
    PE_STRATEGY_RETAINED_VALUE_DECISION_CONDITIONAL = 2
} pe_strategy_retained_value_scope_v1_t;

typedef enum pe_strategy_retained_value_uncertainty_v1_t {
    /* Values come from an exact, deterministic evaluator. */
    PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_EXACT = 1,
    /* Standard errors are supplied for all three policies. */
    PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_ESTIMATED = 2,
    /* No defensible uncertainty statement is available. */
    PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_UNKNOWN = 3
} pe_strategy_retained_value_uncertainty_v1_t;

typedef enum pe_strategy_retained_value_ratio_status_v1_t {
    PE_STRATEGY_RETAINED_VALUE_RATIO_DEFINED = 1,
    PE_STRATEGY_RETAINED_VALUE_NO_REFERENCE_IMPROVEMENT = 2,
    PE_STRATEGY_RETAINED_VALUE_RATIO_INCONCLUSIVE = 3
} pe_strategy_retained_value_ratio_status_v1_t;

/**
 * One paired aggregate over the same immutable rows for baseline, reference,
 * candidate, frozen-source and local-best-action policies. Weighted sums are
 * supplied by a row evaluator; this domain contract validates their shared
 * identity/denominator and computes baseline-relative retained value. It does
 * not evaluate a game or claim global exploitability.
 */
typedef struct pe_strategy_retained_value_input_v1_t {
    uint32_t version;
    const pe_strategy_context_v1_t *context;
    pe_strategy_weight_kind_v1_t weight_kind;
    pe_strategy_retained_value_scope_v1_t scope;
    pe_strategy_retained_value_uncertainty_v1_t uncertainty;
    char source_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char baseline_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char reference_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char candidate_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char weight_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char conditional_ev_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char uncertainty_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    /* Caller-declared digest identifying the common row support. */
    char common_support_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char weight_measure[PE_STRATEGY_RETAINED_VALUE_MEASURE_BYTES];
    char ev_units[PE_STRATEGY_RETAINED_VALUE_UNIT_BYTES];
    char baseline_name[PE_STRATEGY_RETAINED_VALUE_LABEL_BYTES];
    char reference_name[PE_STRATEGY_RETAINED_VALUE_LABEL_BYTES];
    uint64_t rows_expected;
    uint64_t rows_read;
    uint64_t rows_with_complete_ev;
    uint64_t rows_with_common_support;
    uint64_t rows_with_zero_reach;
    uint64_t rows_with_missing_policy;
    double total_reach_weight;
    double common_support_reach_weight;
    double baseline_value_weighted_sum;
    double reference_value_weighted_sum;
    double candidate_value_weighted_sum;
    double frozen_source_value_weighted_sum;
    double local_best_action_value_weighted_sum;
    double denominator_tolerance;
    double uncertainty_multiplier;
    double baseline_standard_error;
    double reference_standard_error;
    double candidate_standard_error;
    uint8_t paired_covariance_defined;
    double baseline_reference_covariance;
    double candidate_baseline_covariance;
} pe_strategy_retained_value_input_v1_t;

typedef struct pe_strategy_retained_value_v1_t {
    uint32_t version;
    pe_strategy_retained_value_scope_v1_t scope;
    pe_strategy_retained_value_ratio_status_v1_t ratio_status;
    pe_strategy_retained_value_uncertainty_v1_t uncertainty;
    pe_strategy_context_v1_t context;
    char baseline_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char reference_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char candidate_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char weight_measure[PE_STRATEGY_RETAINED_VALUE_MEASURE_BYTES];
    char ev_units[PE_STRATEGY_RETAINED_VALUE_UNIT_BYTES];
    char baseline_name[PE_STRATEGY_RETAINED_VALUE_LABEL_BYTES];
    char reference_name[PE_STRATEGY_RETAINED_VALUE_LABEL_BYTES];
    char source_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char weight_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char conditional_ev_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char uncertainty_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char common_support_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    uint64_t rows_expected;
    uint64_t rows_read;
    uint64_t rows_with_complete_ev;
    uint64_t rows_with_common_support;
    uint64_t rows_with_zero_reach;
    uint64_t rows_with_missing_policy;
    double total_reach_weight;
    double common_support_reach_weight;
    double coverage_rate;
    double baseline_value;
    double reference_value;
    double candidate_value;
    double frozen_source_value;
    double local_best_action_value;
    double candidate_minus_source_value;
    double local_best_action_regret;
    double recovery_numerator;
    double recovery_denominator;
    double baseline_relative_recovery;
    double residual_value_loss;
    double numerator_uncertainty_bound;
    double denominator_uncertainty_bound;
    uint8_t baseline_relative_recovery_defined;
} pe_strategy_retained_value_v1_t;

/**
 * Return 0 and fill a legal action distribution, 1 when no policy is defined
 * for this row, or a negative value on callback failure.
 */
typedef int (*pe_strategy_retained_value_policy_v1_fn)(
    void *user_data, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions, uint64_t hand_id,
    double out_action_probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS]);

/** Configuration for a bounded-memory reduction over strategy-analysis rows. */
typedef struct pe_strategy_retained_value_stream_options_v1_t {
    uint32_t version;
    const pe_strategy_analysis_source_v1_t *source;
    pe_strategy_retained_value_scope_v1_t scope;
    pe_strategy_retained_value_uncertainty_v1_t uncertainty;
    char common_support_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char baseline_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char reference_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char candidate_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char weight_measure[PE_STRATEGY_RETAINED_VALUE_MEASURE_BYTES];
    char ev_units[PE_STRATEGY_RETAINED_VALUE_UNIT_BYTES];
    char baseline_name[PE_STRATEGY_RETAINED_VALUE_LABEL_BYTES];
    char reference_name[PE_STRATEGY_RETAINED_VALUE_LABEL_BYTES];
    double denominator_tolerance;
    double uncertainty_multiplier;
    pe_strategy_retained_value_policy_v1_fn baseline_policy;
    /* NULL selects the source probabilities already present in each row. */
    pe_strategy_retained_value_policy_v1_fn reference_policy;
    pe_strategy_retained_value_policy_v1_fn candidate_policy;
    void *policy_user_data;
} pe_strategy_retained_value_stream_options_v1_t;

pe_strategy_rule_status_v1_t pe_strategy_retained_value_compute_v1(
    const pe_strategy_retained_value_input_v1_t *input,
    pe_strategy_retained_value_v1_t *out_value);

pe_strategy_rule_status_v1_t pe_strategy_retained_value_stream_v1(
    const pe_strategy_retained_value_stream_options_v1_t *options,
    pe_strategy_retained_value_v1_t *out_value);

/**
 * Stream all distinct feature conjunctions up to `max_criteria`. Candidate
 * storage is caller-owned and bounds memory. Rules are sorted by
 * (predicate_dimensions, predicate_key) and raw candidates are retained even
 * when thresholds reject them. Zero-reach rows count toward combo support but
 * never create action mass. A budget result is explicitly incomplete.
 */
pe_strategy_rule_status_v1_t pe_strategy_rules_extract_v1(
    const pe_strategy_rule_source_v1_t *source,
    const pe_strategy_rule_options_v1_t *options,
    pe_strategy_rule_candidate_v1_t *candidate_storage,
    size_t candidate_capacity,
    pe_strategy_rule_result_v1_t *out_result);

/**
 * Apply candidates only to an identical frozen context. More specific
 * qualifying predicates win; remaining ties use the sorted candidate order.
 * `out_overlaps` reports other matching candidates, and `out_conflict` marks
 * overlapping dominant-action candidates that disagree. In mixed mode no
 * action is invented when a candidate has no measured reach distribution.
 */
pe_strategy_rule_status_v1_t pe_strategy_rules_apply_v1(
    const pe_strategy_rule_result_v1_t *rules,
    const pe_strategy_context_v1_t *context,
    const pe_hand_features_t *features,
    double *out_action_probabilities,
    size_t action_capacity,
    int32_t *out_action,
    size_t *out_overlaps,
    uint8_t *out_conflict);

/**
 * Resolve one concrete hand at one exact decision context into a complete
 * action distribution. A game adapter may call this from its vector-game
 * strategy callback for every state/combo. If no qualifying rule applies,
 * SOURCE_POLICY copies the supplied frozen source distribution; ABSTAIN
 * returns ERR_UNRESOLVED. Outputs are left untouched on failure. This helper
 * resolves one row only: complete-game coverage still depends on the caller
 * visiting every reachable state/combo and failing when any row is unresolved.
 */
pe_strategy_rule_status_v1_t pe_strategy_rules_resolve_policy_v1(
    const pe_strategy_rule_result_v1_t *rules,
    const pe_strategy_context_v1_t *context,
    const pe_hand_features_t *features,
    const double *source_action_probabilities,
    pe_strategy_rule_fallback_v1_t fallback,
    double *out_action_probabilities,
    size_t action_capacity,
    uint8_t *out_rule_applied,
    size_t *out_overlaps,
    uint8_t *out_conflict);

/**
 * Evaluate a complete rule result by streaming every source row and applying
 * the resolved rules. The source must have the same exact context and action
 * order as the rules. Weights retain the source provider's meaning for this
 * one context; this operation does not infer root reach across other nodes.
 * Zero-reach rows are validated and counted but add no
 * weighted evidence. A failed/incomplete stream never returns a complete
 * evaluation. No EV or NashConv certificate is inferred from frequency data.
 */
pe_strategy_rule_status_v1_t pe_strategy_rules_evaluate_source_v1(
    const pe_strategy_rule_source_v1_t *source,
    const pe_strategy_rule_result_v1_t *rules,
    pe_strategy_rule_evaluation_v1_t *out_evaluation);

/**
 * Derive a profile-completeness view without changing the rule-coverage
 * metrics. Source-policy fallback is valid only for the already enumerated
 * frozen source rows; it makes no claim about newly reachable histories.
 */
pe_strategy_rule_status_v1_t pe_strategy_rules_summarize_fallback_v1(
    const pe_strategy_rule_evaluation_v1_t *rule_evaluation,
    pe_strategy_rule_fallback_v1_t fallback,
    pe_strategy_rule_fallback_summary_v1_t *out_summary);

/**
 * Compare two completed rule evaluations on the same evaluation stream.
 * Either rule set may have been extracted from a different row split, but both
 * evaluations must use the exact same context, actions and positive-reach
 * denominator. Coverage uses covered reach / total reach; complexity counts
 * qualifying rules. Conditional-EV losses are compared only when both
 * summaries have a nonzero EV denominator. This pairwise diagnostic is not a
 * full-game metric.
 */
pe_strategy_rule_status_v1_t pe_strategy_rules_compare_v1(
    const pe_strategy_rule_comparison_input_v1_t *input,
    pe_strategy_rule_comparison_v1_t *out_comparison);

/**
 * Mark nondominated points while maximizing coverage and minimizing rule
 * count. Conditional EV loss is also minimized only when every point has
 * finite loss over a common positive EV reach denominator; otherwise the
 * returned objective mask explicitly describes a fidelity-only frontier.
 * Equal points remain on the frontier. `out_frontier` has `point_count`
 * bytes and receives 1 for nondominated points, 0 otherwise.
 */
pe_strategy_rule_status_v1_t pe_strategy_rules_pareto_front_v1(
    const pe_strategy_rule_tradeoff_point_v1_t *points, size_t point_count,
    uint8_t *out_frontier, uint32_t *out_objectives);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_STRATEGY_RULES_H */
