/*
 * pe_adaptive_precision.h - Error-budgeted precision decisions per value block
 *
 * Experimental domain policy for issue #355. It measures a candidate block
 * quantization and only recommends it when its accumulated storage error
 * remains within budget and action ordering is robust.
 */

#ifndef POKER_EVAL_PE_ADAPTIVE_PRECISION_H
#define POKER_EVAL_PE_ADAPTIVE_PRECISION_H

#include <poker_eval/solver/pe_solver_config.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct
{
    /* A demoted block must fit below this fraction of its budget. */
    double demotion_hysteresis;
} pe_adaptive_precision_config_t;

typedef struct pe_adaptive_precision_block_t
{
    pe_precision_mode_t precision;
    /* Fixed per-block budget supplied at initialization. */
    double absolute_error_budget;
    /* Conservative maximum absolute error accumulated over update calls. */
    double accumulated_error_bound;
    uint64_t updates;
    uint64_t promotions;
    uint64_t demotions;
} pe_adaptive_precision_block_t;

typedef struct
{
    pe_precision_mode_t selected_precision;
    double local_error_bound;
    double accumulated_error_bound;
    int action_ordering_robust;
    /* State version the plan was computed against; prevents stale/double
       commits after a concurrent or repeated plan. */
    pe_precision_mode_t expected_precision;
    uint64_t expected_updates;
} pe_adaptive_precision_result_t;

pe_adaptive_precision_config_t pe_adaptive_precision_config_default(void);

/* Initialize one infoset/value-array block. F64 is the exact starting tier. */
int pe_adaptive_precision_block_init(
    pe_adaptive_precision_block_t *block,
    double absolute_error_budget);

/*
 * Consider reduced precision for a block laid out [action][combo]. The input
 * values are the current F64 values. A reduced tier is selected only if its
 * conservative quantization error plus the existing block bound fits the
 * budget and the best action remains separated from the runner-up for every
 * combo. Otherwise the block stays or is promoted to F64. The error bound is
 * monotone: promotion never erases error already accumulated.
 *
 * This is a domain policy primitive. It does not mutate the block, input
 * array, or storage. A storage adapter first obtains a plan, applies the
 * representation change atomically, and only then commits the plan.
 */
int pe_adaptive_precision_block_plan(
    const pe_adaptive_precision_block_t *block,
    const pe_adaptive_precision_config_t *config,
    const double *values,
    size_t action_count,
    size_t combo_count,
    pe_adaptive_precision_result_t *out_result);

/* Commit a previously planned update after its storage write has succeeded. */
int pe_adaptive_precision_block_commit(
    pe_adaptive_precision_block_t *block,
    const pe_adaptive_precision_result_t *result);

/* Validate a serialized controller state before restoring it. */
int pe_adaptive_precision_block_validate(
    const pe_adaptive_precision_block_t *block);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_ADAPTIVE_PRECISION_H */
