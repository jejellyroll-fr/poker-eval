/*
 * pe_strategy_analysis.h - consumer-neutral frozen strategy context contract
 *
 * Contexts are values supplied by a solver snapshot adapter. Hashes identify
 * canonical source artifacts and the decision inputs that are not represented
 * by the scalar fields. This module performs no file I/O and depends on no
 * report, UI, or solver backend.
 */

#ifndef POKER_EVAL_PE_STRATEGY_ANALYSIS_H
#define POKER_EVAL_PE_STRATEGY_ANALYSIS_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_STRATEGY_CONTEXT_VERSION_1 1u
#define PE_STRATEGY_ANALYSIS_VERSION_1 1u
#define PE_STRATEGY_CONTEXT_HASH_BYTES 72u
#define PE_STRATEGY_ANALYSIS_MAX_ACTIONS 256u
#define PE_STRATEGY_ACTION_DESCRIPTOR_BYTES 64u
#define PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS 1024u
#define PE_STRATEGY_ANALYSIS_MAX_ROWS 5000000u

typedef enum pe_strategy_context_compatibility_t {
    PE_STRATEGY_CONTEXT_UNKNOWN = 0,
    PE_STRATEGY_CONTEXT_EXACT_MATCH,
    PE_STRATEGY_CONTEXT_VALIDATED_MAPPING,
    PE_STRATEGY_CONTEXT_INCOMPATIBLE
} pe_strategy_context_compatibility_t;

/**
 * Immutable identity for one frozen strategy decision context. The card
 * count cannot exceed 64 because board and concrete-hand identities use
 * uint64 masks.
 *
 * Hash strings must be `sha256:` followed by 64 hexadecimal digits. The
 * caller computes each hash from its canonical serialization; this contract
 * validates its shape and compares it, but does not claim to verify a source
 * artifact it cannot read. `ordered_history_hash` includes every public
 * action in order (including folds, limps and raises). The opaque state hashes
 * cover seat state, commitments/pot/stacks, rules, payoff, rake, antes, legal
 * actions and range/chance provenance respectively.
 */
typedef struct pe_strategy_context_v1_t {
    uint32_t version;
    uint32_t game_id;
    uint32_t variant_id;
    uint32_t deck_card_count;
    uint32_t street_id;
    uint32_t acting_seat;
    uint32_t seat_count;
    uint32_t board_card_count;
    uint64_t board_mask;
    uint32_t legal_action_count;
    char decision_context_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char canonical_game_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char game_tree_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char frozen_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char ordered_history_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char seat_state_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char pot_commitments_stacks_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char rules_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char payoff_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char rake_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char antes_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char legal_actions_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char range_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char chance_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
} pe_strategy_context_v1_t;

/** Return 1 only when every required field and SHA-256 reference is present. */
int pe_strategy_context_v1_is_complete(const pe_strategy_context_v1_t *context);

/**
 * Compare contexts for reuse or roll-up.
 *
 * A non-empty validated_mapping_hash is an explicit caller assertion that a
 * separately verified mapping connects the two contexts. Exact equality is
 * always preferred. Incomplete or unsupported versions return UNKNOWN;
 * complete contexts that differ return INCOMPATIBLE unless that mapping proof
 * is supplied.
 */
pe_strategy_context_compatibility_t pe_strategy_context_v1_compare(
    const pe_strategy_context_v1_t *left,
    const pe_strategy_context_v1_t *right,
    const char *validated_mapping_hash);

typedef enum pe_strategy_action_status_t {
    PE_STRATEGY_ACTION_OK = 0,
    PE_STRATEGY_ACTION_ERR_INVALID
} pe_strategy_action_status_t;

/** Canonical action vocabulary and a mapping from source positions. */
typedef struct pe_strategy_action_vocabulary_t {
    uint32_t count;
    char descriptors[PE_STRATEGY_ANALYSIS_MAX_ACTIONS]
                    [PE_STRATEGY_ACTION_DESCRIPTOR_BYTES];
    uint16_t source_to_canonical[PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
} pe_strategy_action_vocabulary_t;

/**
 * Validate and canonicalize one ordered legal-action vocabulary. Amounts use
 * normalized decimal spelling (`6.0bb` becomes `6bb`), `chip` is normalized
 * to `chips`, and percent-of-pot amounts are normalized to a pot fraction
 * (`50%pot` becomes `0.5pot`). Different amount bases remain distinct because
 * their equivalence depends on the decision context. Semantically duplicate
 * descriptors are rejected after normalization.
 *
 * Supported descriptors are fold, check, call, all_in_call, and sized
 * bet/raise actions such as `bet:0.5pot`, `raise_to:6bb`, or
 * `raise_by:100chips`. All-in bets and raises include the concrete size and
 * `reopens` / `no_reopen` semantics, e.g. `all_in_raise_to:100bb:no_reopen`.
 * Sized actions require a positive concrete size and an explicit chips, bb,
 * pot, or percent-of-pot unit. This operation only aligns actions within a
 * verified shared decision context; it does not assert that two sizes are
 * equivalent.
 */
pe_strategy_action_status_t pe_strategy_action_vocabulary_canonicalize(
    const char *const *source_descriptors,
    size_t count,
    pe_strategy_action_vocabulary_t *out);

typedef enum pe_strategy_hand_mapping_v1_t {
    PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK = 1,
    PE_STRATEGY_HAND_MAPPING_ABSTRACTION_KEY = 2
} pe_strategy_hand_mapping_v1_t;

typedef enum pe_strategy_weight_kind_v1_t {
    PE_STRATEGY_WEIGHT_RANGE_PRIOR = 1,
    PE_STRATEGY_WEIGHT_REALIZATION_REACH = 2,
    PE_STRATEGY_WEIGHT_COUNTERFACTUAL_REACH = 3,
    PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED = 4
} pe_strategy_weight_kind_v1_t;

typedef enum pe_strategy_ev_kind_v1_t {
    PE_STRATEGY_EV_UNKNOWN = 0,
    PE_STRATEGY_EV_CONDITIONAL_ACTION = 1,
    PE_STRATEGY_EV_RAW_COUNTERFACTUAL = 2,
    PE_STRATEGY_EV_BEST_RESPONSE = 3
} pe_strategy_ev_kind_v1_t;

typedef enum pe_strategy_analysis_status_v1_t {
    PE_STRATEGY_ANALYSIS_OK = 0,
    PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE,
    PE_STRATEGY_ANALYSIS_ERR_READ,
    PE_STRATEGY_ANALYSIS_ERR_INVALID_ROW,
    PE_STRATEGY_ANALYSIS_ERR_CONSUMER,
    PE_STRATEGY_ANALYSIS_ERR_BUDGET
} pe_strategy_analysis_status_v1_t;

/** One borrowed row in a source batch; arrays use canonical action order. */
typedef struct pe_strategy_analysis_row_v1_t {
    uint64_t ordinal;
    uint64_t hand_id;
    double reach_weight;
    /* Zero-based action ID i corresponds to actions->descriptors[i]. */
    const double *action_probabilities;
    /* Conditional action EV only. NULL means unavailable for this row. */
    const double *conditional_action_ev;
    /* Optional standard error for each conditional action EV. */
    const double *action_ev_standard_error;
} pe_strategy_analysis_row_v1_t;

/**
 * Read exactly `capacity` rows beginning at `offset` into `rows`. Any array
 * referenced by a returned row must remain valid until the consumer callback
 * returns. Return zero on success and nonzero on source failure.
 */
typedef int (*pe_strategy_analysis_read_batch_v1_fn)(
    void *user_data, uint64_t offset,
    pe_strategy_analysis_row_v1_t *rows, size_t capacity,
    size_t *out_count);

/** Synchronous borrowed batch consumer; nonzero aborts the stream. */
typedef int (*pe_strategy_analysis_consume_batch_v1_fn)(
    void *user_data, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions,
    pe_strategy_hand_mapping_v1_t hand_mapping,
    pe_strategy_weight_kind_v1_t weight_kind,
    pe_strategy_ev_kind_v1_t ev_kind,
    const pe_strategy_analysis_row_v1_t *rows, size_t row_count);

/**
 * Pull-based, bounded-memory adapter over one frozen strategy. A source must
 * declare the meaning and hash provenance of its weight values. Unit
 * fallbacks remain explicit and are never relabeled as observed reach. When
 * `ev_kind` is CONDITIONAL_ACTION, individual rows may still omit EVs; other
 * EV kinds are recorded as unavailable conditional action EVs. Concrete
 * masks use the canonical deck bit positions and may not overlap the board.
 */
typedef struct pe_strategy_analysis_source_v1_t {
    uint32_t version;
    const pe_strategy_context_v1_t *context;
    const pe_strategy_action_vocabulary_t *actions;
    pe_strategy_hand_mapping_v1_t hand_mapping;
    uint32_t hand_card_count;
    char hand_mapping_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    pe_strategy_weight_kind_v1_t weight_kind;
    char weight_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    pe_strategy_ev_kind_v1_t ev_kind;
    char ev_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char uncertainty_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    uint64_t row_count;
    size_t batch_rows;
    pe_strategy_analysis_read_batch_v1_fn read_batch;
    void *user_data;
} pe_strategy_analysis_source_v1_t;

/** Coverage and denominators observed while the source was streamed. */
typedef struct pe_strategy_analysis_coverage_v1_t {
    uint64_t rows_expected;
    uint64_t rows_read;
    uint64_t rows_positive_reach;
    uint64_t rows_zero_reach;
    uint64_t rows_with_conditional_ev;
    uint64_t rows_with_ev_uncertainty;
    uint64_t conditional_ev_values;
    double reach_weight_sum;
    double conditional_ev_weight_sum;
} pe_strategy_analysis_coverage_v1_t;

/** Reach-weighted summary for exactly one frozen decision context. */
typedef struct pe_strategy_analysis_summary_v1_t {
    uint32_t action_count;
    /** Sum(reach_weight * action_probability), including rows without EV. */
    double action_probability_reach_mass[PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
    /** Reach denominator and EV numerator, per action, over rows with EV. */
    double action_ev_reach_weight[PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
    double action_ev_reach_weighted_sum[PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
    /** Sum(reach * frozen-policy EV) over rows with a complete EV vector. */
    double policy_value_reach_weighted_sum;
    /** Sum(reach * best legal action EV) on those same rows. */
    double best_action_value_reach_weighted_sum;
    /** Sum(reach * (best action EV - frozen-policy EV)). */
    double regret_reach_weighted_sum;
    /** Common reach denominator for the three EV sums above. */
    double complete_ev_reach_weight;
    pe_strategy_analysis_coverage_v1_t coverage;
} pe_strategy_analysis_summary_v1_t;

/** Caller-owned state for incremental reduction of one frozen context. */
typedef struct pe_strategy_analysis_accumulator_v1_t {
    pe_strategy_analysis_summary_v1_t summary;
    uint32_t metadata_bound;
    pe_strategy_hand_mapping_v1_t hand_mapping;
    pe_strategy_weight_kind_v1_t weight_kind;
    pe_strategy_ev_kind_v1_t ev_kind;
    char decision_context_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
} pe_strategy_analysis_accumulator_v1_t;

/** Initialize a caller-owned incremental summary for one frozen context. */
pe_strategy_analysis_status_v1_t pe_strategy_analysis_summary_init_v1(
    pe_strategy_analysis_accumulator_v1_t *accumulator,
    uint32_t action_count,
    uint64_t rows_expected);

/**
 * Incrementally reduce one already-validated borrowed batch into a summary.
 * This function has the same signature as the stream consumer callback, so it
 * can be used directly with pull streams or push adapters. Batches must arrive
 * in ordinal order, starting at zero, and must describe the accumulator's
 * single context. The caller initializes the expected row count before
 * consuming. Invalid batches leave the accumulator unchanged.
 */
int pe_strategy_analysis_summary_consume_batch_v1(
    void *summary, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions,
    pe_strategy_hand_mapping_v1_t hand_mapping,
    pe_strategy_weight_kind_v1_t weight_kind,
    pe_strategy_ev_kind_v1_t ev_kind,
    const pe_strategy_analysis_row_v1_t *rows, size_t row_count);

/** Copy a complete accumulated summary; reject a stream with missing rows. */
pe_strategy_analysis_status_v1_t pe_strategy_analysis_summary_finish_v1(
    const pe_strategy_analysis_accumulator_v1_t *accumulator,
    pe_strategy_analysis_summary_v1_t *out_summary);

/** Validate and synchronously stream a source in caller-bounded batches. */
pe_strategy_analysis_status_v1_t pe_strategy_analysis_stream_v1(
    const pe_strategy_analysis_source_v1_t *source,
    pe_strategy_analysis_consume_batch_v1_fn consume,
    void *consumer_user_data,
    pe_strategy_analysis_coverage_v1_t *out_coverage);

/**
 * Stream and summarize a single context without retaining individual rows.
 * Probability and EV fields are weighted sums; callers divide only by their
 * corresponding explicit reach denominator. EV regret is evaluated only on
 * rows with a complete conditional-action-EV vector, so missing EV rows do
 * not silently become zero-cost evidence.
 */
pe_strategy_analysis_status_v1_t pe_strategy_analysis_summarize_v1(
    const pe_strategy_analysis_source_v1_t *source,
    pe_strategy_analysis_summary_v1_t *out_summary);

typedef enum pe_strategy_decision_classification_v1_t {
    PE_STRATEGY_DECISION_EV_UNAVAILABLE = 0,
    PE_STRATEGY_DECISION_WITHIN_TOLERANCE,
    PE_STRATEGY_DECISION_MATERIALLY_WORSE,
    PE_STRATEGY_DECISION_UNCERTAIN
} pe_strategy_decision_classification_v1_t;

typedef struct pe_strategy_decision_score_v1_t {
    pe_strategy_decision_classification_v1_t classification;
    uint32_t selected_action;
    uint32_t best_action;
    uint8_t uncertainty_available;
    double estimated_ev_loss;
    double uncertainty;
    double loss_lower_bound;
    double loss_upper_bound;
} pe_strategy_decision_score_v1_t;

typedef enum pe_strategy_decision_score_status_v1_t {
    PE_STRATEGY_DECISION_SCORE_OK = 0,
    PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT
} pe_strategy_decision_score_status_v1_t;

/**
 * Score one legal action against conditional action EVs from the same frozen
 * decision context. A missing EV vector returns EV_UNAVAILABLE; it never
 * derives an economic score from strategy frequency. If standard errors are
 * supplied, loss bounds compare the highest plausible action EV against the
 * selected action's plausible EV, including uncertainty from every legal
 * action (also when the selected action has the highest point estimate).
 * Without standard errors, EV loss is only a point estimate and the
 * classification is UNCERTAIN.
 */
pe_strategy_decision_score_status_v1_t pe_strategy_decision_score_v1(
    const double *conditional_action_ev,
    const double *action_ev_standard_error,
    size_t action_count,
    size_t selected_action,
    double ev_tolerance,
    double uncertainty_multiplier,
    pe_strategy_decision_score_v1_t *out_score);

typedef struct pe_strategy_mixed_decision_score_v1_t {
    pe_strategy_decision_classification_v1_t classification;
    uint32_t best_action;
    uint8_t uncertainty_available;
    double expected_policy_ev;
    double estimated_ev_loss;
    double uncertainty;
    double loss_lower_bound;
    double loss_upper_bound;
} pe_strategy_mixed_decision_score_v1_t;

/**
 * Score a mixed policy by its expected EV, not by its most frequent action.
 * The probability vector must describe the legal action distribution in the
 * same frozen context as the conditional EVs. When standard errors are
 * supplied, bounds use conservative per-action intervals and the weighted
 * interval of the policy; no independence assumption is made. Missing EVs
 * produce EV_UNAVAILABLE after validating the policy distribution.
 */
pe_strategy_decision_score_status_v1_t pe_strategy_mixed_decision_score_v1(
    const double *policy_probabilities,
    const double *conditional_action_ev,
    const double *action_ev_standard_error,
    size_t action_count,
    double ev_tolerance,
    double uncertainty_multiplier,
    pe_strategy_mixed_decision_score_v1_t *out_score);

#define PE_STRATEGY_ANALYSIS_ELIGIBILITY_VERSION_1 1u

typedef enum pe_strategy_analysis_capability_v1_t {
    PE_STRATEGY_CAPABILITY_DISPLAY = 1u << 0,
    PE_STRATEGY_CAPABILITY_WEIGHTED_AGGREGATION = 1u << 1,
    PE_STRATEGY_CAPABILITY_ECONOMIC_GRADING = 1u << 2,
    PE_STRATEGY_CAPABILITY_FULL_TREE_NAVIGATION = 1u << 3
} pe_strategy_analysis_capability_v1_t;

typedef enum pe_strategy_analysis_refusal_reason_v1_t {
    PE_STRATEGY_REFUSAL_NONE = 0u,
    PE_STRATEGY_REFUSAL_INCOMPLETE_CONTEXT = 1u << 0,
    PE_STRATEGY_REFUSAL_CONTEXT_ARTIFACTS_UNVERIFIED = 1u << 1,
    PE_STRATEGY_REFUSAL_INCOMPLETE_ROWS = 1u << 2,
    PE_STRATEGY_REFUSAL_ACTIONS_NOT_CANONICAL = 1u << 3,
    PE_STRATEGY_REFUSAL_UNSUPPORTED_ACTION_MAPPING = 1u << 4,
    PE_STRATEGY_REFUSAL_ABSTRACTION_ONLY = 1u << 5,
    PE_STRATEGY_REFUSAL_UNVERIFIED_WEIGHTS = 1u << 6,
    PE_STRATEGY_REFUSAL_NO_POSITIVE_REACH = 1u << 7,
    PE_STRATEGY_REFUSAL_CONDITIONAL_EV_UNAVAILABLE = 1u << 8,
    PE_STRATEGY_REFUSAL_PARTIAL_CONDITIONAL_EV = 1u << 9,
    PE_STRATEGY_REFUSAL_EV_UNCERTAINTY_INCOMPLETE = 1u << 10,
    PE_STRATEGY_REFUSAL_MONKER_PROVENANCE_UNVERIFIED = 1u << 11,
    PE_STRATEGY_REFUSAL_EV_UNITS_OR_PROVENANCE_UNVERIFIED = 1u << 12,
    PE_STRATEGY_REFUSAL_FULL_TREE_TRANSITIONS_UNVERIFIED = 1u << 13
} pe_strategy_analysis_refusal_reason_v1_t;

/**
 * Inputs for one frozen decision-context eligibility classification. The
 * classification separates presentation from weighted aggregation, economic
 * grading and full-tree navigation. It never infers missing provenance: a
 * game fingerprint, unit fallback or Monker class key alone enables none of
 * the stricter capabilities.
 */
typedef struct pe_strategy_analysis_eligibility_input_v1_t {
    uint32_t version;
    const pe_strategy_context_v1_t *context;
    pe_strategy_hand_mapping_v1_t hand_mapping;
    pe_strategy_weight_kind_v1_t weight_kind;
    pe_strategy_ev_kind_v1_t ev_kind;
    uint32_t actions_canonical;
    uint32_t context_artifacts_verified;
    uint32_t action_mapping_supported;
    uint32_t monker_source;
    uint32_t monker_decoder_version;
    uint32_t ev_units_present;
    uint32_t ev_provenance_verified;
    uint32_t full_tree_transitions_verified;
    uint64_t rows_expected;
    uint64_t rows_read;
    uint64_t rows_positive_reach;
    uint64_t rows_with_conditional_ev;
    uint64_t rows_with_ev_uncertainty;
} pe_strategy_analysis_eligibility_input_v1_t;

typedef struct pe_strategy_analysis_eligibility_v1_t {
    uint32_t capabilities;
    uint32_t refusal_reasons;
} pe_strategy_analysis_eligibility_v1_t;

/**
 * Classify what one analysis context may be used for. Display requires a
 * complete decision context, canonical ordered actions, a supported mapping
 * and all expected rows. Weighted aggregation additionally needs declared
 * non-fallback weights and positive reach. Economic grading additionally
 * needs concrete hand identity, verified context artifacts, complete
 * conditional action EVs and uncertainty, verified EV units/provenance, and
 * verified Monker decoder provenance when applicable. Full-tree navigation
 * additionally needs verified state transitions. Refusal reasons are a
 * bitmask of PE_STRATEGY_REFUSAL_* values.
 */
pe_strategy_analysis_status_v1_t pe_strategy_analysis_eligibility_v1(
    const pe_strategy_analysis_eligibility_input_v1_t *input,
    pe_strategy_analysis_eligibility_v1_t *out_eligibility);

const char *pe_strategy_analysis_capability_name_v1(uint32_t capability);
const char *pe_strategy_analysis_refusal_reason_name_v1(uint32_t reason);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_STRATEGY_ANALYSIS_H */
