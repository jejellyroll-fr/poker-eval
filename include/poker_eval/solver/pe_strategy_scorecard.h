/*
 * pe_strategy_scorecard.h - bounded integer scorecards for one frozen
 * two-action Omaha decision context.
 *
 * This is a solver-domain analysis API. Callers provide the same streamed
 * rows as strategy-rule analysis; file formats and command-line concerns stay
 * in adapters. Search is exhaustive over the declared finite space and marks
 * its result incomplete if the caller's state budget is reached.
 */
#ifndef POKER_EVAL_PE_STRATEGY_SCORECARD_H
#define POKER_EVAL_PE_STRATEGY_SCORECARD_H

#include <poker_eval/solver/pe_strategy_rules.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_STRATEGY_SCORECARD_VERSION_1 1u
#define PE_STRATEGY_SCORECARD_FEATURE_REVISION_1 1u
#define PE_STRATEGY_SCORECARD_MAX_PREDICATES 16u

typedef struct pe_strategy_scorecard_options_v1_t {
    uint32_t version;
    const uint64_t *predicate_keys;
    size_t predicate_count;
    uint32_t max_predicates;
    int32_t max_abs_points;
    uint64_t max_total_point_magnitude;
    int32_t threshold_min;
    int32_t threshold_max;
    /* Binary action IDs are canonical positions 0 and 1 in the source. */
    uint32_t low_score_action;
    uint32_t high_score_action;
    /* -1 explicitly abstains on an exact threshold tie. */
    int32_t tie_action;
    uint64_t minimum_ev_support_combos;
    double minimum_ev_support_weight;
    /* Reach-weighted conditional-EV coverage required for feasibility. */
    double minimum_ev_coverage;
    /* Number of complete scorecards whose objective may be evaluated. */
    uint64_t max_search_states;
} pe_strategy_scorecard_options_v1_t;

typedef struct pe_strategy_scorecard_predicate_v1_t {
    /* A one-dimension pe_hf_key; key dimensions identify its typed feature. */
    uint64_t feature_key;
    int32_t points;
} pe_strategy_scorecard_predicate_v1_t;

typedef struct pe_strategy_scorecard_v1_t {
    uint32_t version;
    uint32_t feature_revision;
    pe_strategy_context_v1_t context;
    uint32_t feature_dimensions;
    uint32_t action_count;
    char ev_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    uint32_t low_score_action;
    uint32_t high_score_action;
    int32_t tie_action;
    int32_t threshold;
    int32_t threshold_min;
    int32_t threshold_max;
    uint32_t predicate_count;
    pe_strategy_scorecard_predicate_v1_t
        predicates[PE_STRATEGY_SCORECARD_MAX_PREDICATES];
    /* V1 is a single-priority scorecard with no exception clauses. */
    uint32_t priority;
    uint32_t exception_count;
    uint32_t max_predicates;
    int32_t max_abs_points;
    uint64_t max_total_point_magnitude;
    uint64_t max_search_states;
    uint64_t minimum_ev_support_combos;
    double minimum_ev_support_weight;
    uint64_t search_states_examined;
    double minimum_ev_coverage;
    double ev_coverage;
    double mean_local_ev_loss;
    double signed_source_delta;
    double total_ev_reach_weight;
    double covered_ev_reach_weight;
    uint64_t rows_with_ev;
    uint64_t rows_without_ev;
    /* A feasible scorecard is publishable only when validation_status is 1. */
    uint8_t complete;
    uint8_t validation_status;
    uint8_t budget_exhausted;
} pe_strategy_scorecard_v1_t;

/* Metrics on a caller-declared held-out row group from the exact same
 * decision context. EV and fidelity metrics are reported only on rows where
 * the scorecard resolves to a legal action; coverage makes each denominator
 * explicit. The API does not infer split membership. */
typedef struct pe_strategy_scorecard_validation_v1_t {
    uint32_t version;
    uint64_t rows_expected;
    uint64_t rows_evaluated;
    uint64_t rows_with_ev;
    uint64_t rows_without_ev;
    uint64_t rows_resolved;
    uint64_t rows_abstained;
    uint64_t zero_reach_rows;
    double total_reach_weight;
    double resolved_reach_weight;
    double policy_coverage;
    double known_ev_reach_weight;
    double covered_ev_reach_weight;
    double ev_coverage;
    double mean_local_ev_loss_when_covered;
    double signed_scorecard_minus_source_when_covered;
    double mean_frequency_total_variation_when_covered;
    double mean_frequency_total_variation_when_resolved;
    uint8_t has_total_reach_weight;
    uint8_t has_resolved_reach_weight;
    uint8_t has_frequency_reach;
    uint8_t has_known_ev_reach;
    uint8_t has_covered_ev_reach;
    uint8_t complete;
} pe_strategy_scorecard_validation_v1_t;

/**
 * Exhaustively optimize a binary scorecard over the supplied one-feature
 * predicates, signed point range, and threshold interval. The source must
 * carry conditional action EV. Rows without EV are counted and excluded from
 * the objective; their values are never inferred from action frequencies.
 *
 * Returns PE_STRATEGY_RULE_ERR_BUDGET when search is incomplete; the result
 * then contains the best feasible model found so far, if any, with complete=0.
 */
pe_strategy_rule_status_v1_t pe_strategy_scorecard_learn_v1(
    const pe_strategy_rule_source_v1_t *source,
    const pe_strategy_scorecard_options_v1_t *options,
    pe_strategy_scorecard_v1_t *out_scorecard);

/** Resolve a scorecard only in its exact context and feature revision. */
pe_strategy_rule_status_v1_t pe_strategy_scorecard_apply_v1(
    const pe_strategy_scorecard_v1_t *scorecard,
    const pe_strategy_context_v1_t *context,
    uint32_t feature_revision,
    const pe_hand_features_t *features,
    double *out_action_probabilities,
    size_t action_capacity,
    int32_t *out_action);

/** Evaluate a complete scorecard on a held-out source from its exact context.
 * The supplied source must carry conditional action EV and the same EV
 * provenance hash. Missing EV is counted but never inferred. Abstentions are
 * reported separately and excluded from covered-row loss/fidelity averages. */
pe_strategy_rule_status_v1_t pe_strategy_scorecard_validate_v1(
    const pe_strategy_scorecard_v1_t *scorecard,
    const pe_strategy_rule_source_v1_t *heldout_source,
    pe_strategy_scorecard_validation_v1_t *out_validation);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_STRATEGY_SCORECARD_H */
