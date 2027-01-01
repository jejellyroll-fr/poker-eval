/*
 * pe_plo4_mass_index.h - cached blocker-aware compatible-mass index (issue #633)
 *
 * Experimental domain primitive for heads-up PLO4 river ranges.  It precomputes
 * the 15 nonempty card-subset keys of each four-card combo once, then answers
 * compatible-mass queries for a new opponent reach vector with a direct
 * combinadic table.  Strength ordering, showdown values and per-query heap
 * allocation are not needed for the compatible-mass quantity.
 *
 * The index is read-only after creation.  Query scratch is owned by the index;
 * each query clears the slots touched by the previous query before it folds in
 * the new opponent reach, so a zero support or a changed action reach cannot
 * read stale data.  The API is single-threaded: callers synchronize concurrent
 * queries.  It reproduces the semantics of the PLO4 sweep's compatible mass:
 * dead-board blockers are zero, non-positive opponent reach is ignored,
 * inclusion-exclusion uses the same subset signs, and tiny negative rounding
 * residues are clamped with the same 1e-9*(1+total) rule.
 */

#ifndef POKER_EVAL_PE_PLO4_MASS_INDEX_H
#define POKER_EVAL_PE_PLO4_MASS_INDEX_H

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/solver/pe_solver.h>

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_PLO4_MASS_INDEX_HOLE_CARDS 4u
#define PE_PLO4_MASS_INDEX_SUBSET_SLOTS 294203u

typedef struct pe_plo4_mass_index_t pe_plo4_mass_index_t;

typedef struct
{
    /* Cumulative work since creation. */
    uint64_t queries;
    uint64_t opponent_contributions;
    uint64_t opponent_subset_adds;
    uint64_t hero_queries;
    uint64_t hero_subset_lookups;
    uint64_t zero_mass_heroes;
    uint64_t pairwise_fallback_heroes;
    uint64_t reset_slots_total;

    /* Cache state and resident memory. */
    size_t last_touched_slots;
    size_t peak_touched_slots;
    size_t index_bytes;
    size_t scratch_bytes;
    size_t resident_bytes;

    /* Last query phase times; only measured when the caller asks for metrics. */
    double last_reset_seconds;
    double last_accumulate_seconds;
    double last_query_seconds;
    double last_total_seconds;
} pe_plo4_mass_index_metrics_t;

/*
 * Create a fixed-range index.  `player0_masks` and `player1_masks` each hold
 * `combo_count` four-card masks; a mask that intersects `dead` is blocked and
 * gets zero mass in both directions.  Invalid masks, or unblocked masks with a
 * hand width other than four cards, return PE_SOLVER_ERR_INVALID_CONFIG.
 * `*out` is left NULL on failure.
 */
pe_solver_status_t pe_plo4_mass_index_create(
    pe_plo4_mass_index_t **out,
    const mask_t *player0_masks,
    const mask_t *player1_masks,
    size_t combo_count,
    mask_t dead);

/* Resident allocation estimate, including a fixed table and allocation
   headers. Does not allocate or inspect the hands. Returns -1 on overflow. */
int pe_plo4_mass_index_estimate(size_t combo_count, uint64_t *out_bytes);

/*
 * Compute the compatible opponent reach mass for every combo of `player`
 * (`0` or `1`) from `opponent_reach`.  `out_mass` has `combo_count` slots.
 * Negative or non-finite opponent reach returns PE_SOLVER_ERR_INVALID_CONFIG
 * and leaves the index clean for the next valid query.  `out_metrics` may be
 * NULL; when non-NULL the phase times of this query are recorded and the
 * cumulative counters are copied out.
 */
pe_solver_status_t pe_plo4_mass_index_query(
    pe_plo4_mass_index_t *index,
    uint8_t player,
    const double *opponent_reach,
    double *out_mass,
    pe_plo4_mass_index_metrics_t *out_metrics);

/* Copy the cumulative counters and the last recorded phase times. */
void pe_plo4_mass_index_get_metrics(
    const pe_plo4_mass_index_t *index,
    pe_plo4_mass_index_metrics_t *out_metrics);

void pe_plo4_mass_index_destroy(pe_plo4_mass_index_t *index);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_PLO4_MASS_INDEX_H */
