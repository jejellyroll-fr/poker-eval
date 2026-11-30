/*
 * pe_cgar_refinement.h - witness-guided card-bucket refinement prototype
 *
 * Solver-domain primitive for issue #359. It consumes frozen original-game
 * action-value signatures; it does not solve or certify the game.
 */

#ifndef POKER_EVAL_PE_CGAR_REFINEMENT_H
#define POKER_EVAL_PE_CGAR_REFINEMENT_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct pe_cgar_hand_observation_t {
    uint64_t hand_key;
    uint32_t bucket_id;
    /* Caller supplied estimates used to distinguish strategic impact from
     * raw witness distance, and to price a split. */
    double reach_weight;
    double impact_weight;
    double estimated_split_cost;
} pe_cgar_hand_observation_t;

typedef struct pe_cgar_refinement_config_t {
    uint64_t input_mapping_version;
    uint32_t bucket_count;
    uint32_t max_bucket_count;
    size_t max_hands;
    uint64_t max_distance_evaluations;
    uint32_t max_iterations;
    double minimum_witness_reach;
} pe_cgar_refinement_config_t;

typedef struct pe_cgar_policy_snapshot_t {
    uint64_t game_hash;
    uint64_t strategy_hash;
    uint64_t policy_version;
} pe_cgar_policy_snapshot_t;

typedef enum pe_cgar_refinement_result_t {
    PE_CGAR_SPLIT_APPLIED = 0,
    PE_CGAR_NO_CONFLICT = 1,
    PE_CGAR_NO_IMPACT = 2,
    PE_CGAR_BUCKET_BUDGET_REACHED = 3
} pe_cgar_refinement_result_t;

typedef struct pe_cgar_mapping_metadata_t {
    uint64_t version;
    uint64_t mapping_hash;
    uint32_t bucket_count;
    pe_cgar_policy_snapshot_t snapshot;
} pe_cgar_mapping_metadata_t;

typedef struct pe_cgar_refinement_report_t {
    uint32_t split_parent_bucket;
    uint32_t new_bucket_id;
    uint64_t witness_id;
    size_t witness_index;
    size_t action_index;
    uint64_t left_hand_key;
    uint64_t right_hand_key;
    double witness_conflict_linf;
    double reach_weighted_conflict;
    double estimated_split_cost;
    double priority_score;
    int low_reach_witness;
    uint64_t distance_evaluations;
} pe_cgar_refinement_report_t;

/* Defaults: 64 iterations, minimum witness reach 0, all other limits remain
 * zero and must be supplied by the caller. */
pe_cgar_refinement_config_t pe_cgar_refinement_config_default(void);

/* Refine one existing bucket by a deterministic farthest-witness medoid split.
 * Witness evidence is refused unless its game, strategy and policy version
 * exactly match the caller's expected frozen snapshot.
 * `action_values` is hand_count x witness_count x action_count, row-major, for
 * one frozen original-game policy and common legal actions. Values must use a
 * common normalization and units. `witness_reaches` and `witness_ids` each
 * have witness_count elements. `out_bucket_ids` has hand_count elements and
 * receives a complete mapping for the supplied rows, with every old row
 * retained; `out_metadata` versions and hashes that mapping independently of
 * row order. Outputs remain untouched on negative return.
 *
 * Returns one of pe_cgar_refinement_result_t or -1 on invalid input, distance
 * budget refusal, non-convergence, or numerical failure. Reaching the
 * configured bucket count is reported as PE_CGAR_BUCKET_BUDGET_REACHED. The
 * returned witness metric and priority are diagnostics/heuristics, never an
 * abstraction-error certificate. */
int pe_cgar_refine_bucket(
    const pe_cgar_refinement_config_t *config,
    const pe_cgar_policy_snapshot_t *expected_snapshot,
    const pe_cgar_policy_snapshot_t *witness_snapshot,
    const pe_cgar_hand_observation_t *hands, size_t hand_count,
    const uint64_t *witness_ids, const double *witness_reaches,
    size_t witness_count, size_t action_count,
    const double *action_values,
    uint32_t *out_bucket_ids,
    pe_cgar_mapping_metadata_t *out_metadata,
    pe_cgar_refinement_report_t *out_report);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_CGAR_REFINEMENT_H */
