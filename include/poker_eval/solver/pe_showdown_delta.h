/*
 * pe_showdown_delta.h - Incremental reach updates for fixed Omaha showdowns
 *
 * Experimental domain primitive for issue #354. It reuses the exact wide
 * sweep for initial state and dense rebuilds, and applies sparse signed reach
 * deltas directly to cached per-hero numerator and compatible mass.
 */

#ifndef POKER_EVAL_PE_SHOWDOWN_DELTA_H
#define POKER_EVAL_PE_SHOWDOWN_DELTA_H

#include <poker_eval/solver/pe_showdown.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct pe_showdown_delta_t pe_showdown_delta_t;

typedef struct
{
    /* Rebuild instead of applying pairwise deltas above this changed-range
       fraction. Zero selects a size/hand-width cost estimate; values must be
       in (0, 1]. */
    double max_incremental_fraction;
} pe_showdown_delta_config_t;

typedef struct
{
    uint64_t update_count;
    uint64_t rebuild_count;
    uint64_t changed_opponents_total;
    uint64_t compatible_pairs_total;
    uint64_t changed_opponents_last_update;
    uint64_t compatible_pairs_last_update;
    int rebuilt_last_update;
    double changed_fraction_last_update;
    double incremental_fraction_threshold;
    size_t resident_bytes;
    size_t peak_transient_bytes;
    /* Per-output maximum absolute bounds, including the documented sweep
       residual and accumulated incremental floating-point error. */
    double max_share_error_bound;
    double max_mass_error_bound;
} pe_showdown_delta_metrics_t;

pe_showdown_delta_config_t pe_showdown_delta_config_default(void);

/* Create a fixed-board-compatible operator for four, five or six-card hands.
 * The initial reach is copied; later updates replace it atomically. */
pe_solver_status_t pe_showdown_delta_create(
    pe_showdown_delta_t **out_state,
    const mask_t *hero_masks,
    const int64_t *hero_strength,
    size_t hero_count,
    const mask_t *opponent_masks,
    const int64_t *opponent_strength,
    size_t opponent_count,
    const double *opponent_reach,
    mask_t dead,
    double pot,
    unsigned hole_cards,
    const pe_showdown_delta_config_t *config);

/* Replace the opponent reach vector. Sparse signed differences are applied
 * when their density is below the configured threshold; the update scans the
 * incoming reach once, then visits only changed opponents for each hero hand.
 * Otherwise the exact wide sweep rebuilds the cached outputs. Failed updates
 * leave state intact. */
pe_solver_status_t pe_showdown_delta_update(
    pe_showdown_delta_t *state,
    const double *new_opponent_reach);

/* Recompute outputs from the current reach using the wide sweep, even when
 * no reaches changed. This resets accumulated incremental error to the sweep
 * bound and provides a canonical restart boundary. Counts as an update and
 * a rebuild. Failure leaves the previous state intact. */
pe_solver_status_t pe_showdown_delta_rebuild(pe_showdown_delta_t *state);

/* Copy gross showdown shares and compatible masses into caller-sized output
 * arrays. These have the same semantics as pe_showdown_wide_mass(). The
 * mutable state is single-threaded; callers synchronize concurrent access.
 * Output buffers must be disjoint, including the metrics structure. */
pe_solver_status_t pe_showdown_delta_snapshot(
    const pe_showdown_delta_t *state,
    double *out_share,
    size_t share_capacity,
    double *out_mass,
    size_t mass_capacity,
    pe_showdown_delta_metrics_t *out_metrics);

/* Bounds on gross share divided by compatible mass for each hero. When
 * positive mass cannot be established from the error budget, return [0, pot]
 * and set out_defined to 0 for that row. A zero mass has no conditional value.
 * All output arrays must be disjoint and have at least hero_count elements.
 * These are terminal EV intervals, not a game-level exploitability certificate.
 */
pe_solver_status_t pe_showdown_delta_conditional_bounds(
    const pe_showdown_delta_t *state,
    double *out_lower, size_t lower_capacity,
    double *out_upper, size_t upper_capacity,
    uint8_t *out_defined, size_t defined_capacity);

void pe_showdown_delta_destroy(pe_showdown_delta_t *state);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_SHOWDOWN_DELTA_H */
