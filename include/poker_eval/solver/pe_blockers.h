/*
 * pe_blockers.h - Card removal at terminal nodes (architecture v3, RNG-05)
 *
 * Copyright (C) 2026 poker-eval contributors
 *
 * Two players cannot hold the same card. At a terminal node that means the
 * opponent reach a hero combo actually faces is not the whole range but the
 * part of it that does not use the hero's cards — and the difference is not
 * small: with both sides holding "AA", six of thirty-six pairs survive.
 *
 * Doing that by pairing every hero combo with every opponent combo is
 * O(n*m) — 270725^2 for two PLO ranges, which is the wall RNG-03's enumeration
 * cap runs into. The way out is inclusion-exclusion over 52 per-card
 * accumulators: the opponent reach a hero hand blocks is the sum over its
 * cards of what each card carries, minus what was counted twice. That is O(n)
 * for the setup and O(1) per hero combo.
 *
 * The fast path covers two-card hands, where the only double count is the
 * opponent combo made of exactly the hero's two cards. Wider hands take an
 * exact pairwise fallback rather than an approximation — a blocker correction
 * that is nearly right produces a solve that is quietly wrong, and PLO gets
 * its own inclusion-exclusion when the vector lane needs it.
 */

#ifndef POKER_EVAL_PE_BLOCKERS_H
#define POKER_EVAL_PE_BLOCKERS_H

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_vector.h>

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/** Which path pe_blockers_compatible_sum took, for tests and diagnostics. */
typedef enum {
    PE_BLOCKERS_PATH_NONE = 0,
    /** Inclusion-exclusion over per-card accumulators: O(n + m). */
    PE_BLOCKERS_PATH_ACCUMULATED,
    /** Exact pairwise fallback: O(n * m). Correct, and slow on purpose. */
    PE_BLOCKERS_PATH_PAIRWISE
} pe_blockers_path_t;

/**
 * Opponent reach compatible with each hero combo.
 *
 * out[i] receives the sum of opp_reach[j] over every opponent combo j whose
 * cards intersect neither hero combo i nor `dead`. A hero combo that itself
 * touches `dead` gets 0: it cannot be held, so it faces nothing.
 *
 * `dead` is the board and any other known card. Removing it once here is what
 * keeps the caller from having to filter both ranges beforehand.
 *
 * @param hero_masks  One card mask per hero combo.
 * @param opp_masks   One card mask per opponent combo.
 * @param opp_reach   Reach probability per opponent combo, same order.
 * @param out         Receives hero_n values.
 * @param out_path    Which path was taken. May be NULL.
 *
 * @return PE_SOLVER_OK, PE_SOLVER_ERR_NULL_ARGUMENT, or
 *         PE_SOLVER_ERR_INVALID_CONFIG when either side is empty.
 */
pe_solver_status_t pe_blockers_compatible_sum(const mask_t *hero_masks,
                                              size_t hero_n,
                                              const mask_t *opp_masks,
                                              const double *opp_reach,
                                              size_t opp_n,
                                              mask_t dead,
                                              double *out,
                                              pe_blockers_path_t *out_path);

/**
 * The same, computed by pairing every combo with every combo.
 *
 * Exposed because it is the reference the fast path is checked against: the
 * two must agree, and a test that only exercised the fast path would be
 * testing it against itself.
 */
pe_solver_status_t pe_blockers_compatible_sum_pairwise(const mask_t *hero_masks,
                                                       size_t hero_n,
                                                       const mask_t *opp_masks,
                                                       const double *opp_reach,
                                                       size_t opp_n,
                                                       mask_t dead,
                                                       double *out);

/** Upper bound for the opt-in wide-hand subset table (four to six cards).
 * Returns BUDGET_EXCEEDED if the supported table capacity would be exceeded.
 */
pe_solver_status_t pe_blockers_wide_workspace_bytes(size_t opp_n,
                                                     unsigned hole_cards,
                                                     size_t *out_bytes);

typedef struct {
    size_t workspace_bytes;
    size_t pairwise_rows;
    /** Process CPU seconds, including allocation in build. */
    double build_cpu_seconds;
    double query_cpu_seconds;
} pe_blockers_wide_stats_t;

/** Compatible opponent reach using a sparse subset index. Supports HU hands
 * of four to six cards. Each call accepts one action's nonnegative reach.
 * The table is bounded by max_workspace_bytes. Near cancellation, individual
 * results are recomputed by direct legal-pair enumeration. The caller may use
 * the pairwise API when the table does not fit. Optional stats measure CPU
 * time for construction and queries separately. No solver path selects this
 * implementation automatically.
 */
pe_solver_status_t pe_blockers_compatible_sum_wide(const mask_t *hero_masks,
                                                  size_t hero_n,
                                                  const mask_t *opp_masks,
                                                  const double *opp_reach,
                                                  size_t opp_n,
                                                  mask_t dead,
                                                  size_t max_workspace_bytes,
                                                  double *out,
                                                  pe_blockers_wide_stats_t *stats);

/** Borrowed heads-up ranges for a vector game's combo_mass callback.
 * Both ranges have combo_count entries. The caller owns the masks and context
 * for the lifetime of the game. A game with its own user context can forward
 * to pe_blockers_hu_combo_mass with this structure from a wrapper callback.
 */
typedef struct {
    const mask_t *masks[2];
    size_t combo_count;
    size_t max_workspace_bytes;
    /* Return zero and set dead to the cards unavailable in this state. */
    int (*dead_cards)(const void *state, mask_t *dead, void *user);
    void *dead_user;
} pe_blockers_hu_mass_t;

/** Opt-in pe_vector_game_t.combo_mass callback for HU 4–6 card ranges.
 * Returns zero on success and -1 on invalid input or resource failure.
 * Budget failures propagate to the solver. Callers may explicitly select a
 * different callback when pairwise evaluation is appropriate.
 */
int pe_blockers_hu_combo_mass(const void *state, const pe_reach_vec_t *reach,
                              uint8_t player, pe_value_vec_t *out_mass, void *user);

/**
 * Fold payoff for the remaining player, per hero combo.
 *
 * This is the compatible opponent reach multiplied by `pot`, using the same
 * accumulated O(n + m) path for two-card hands and exact pairwise fallback for
 * wider hands. `out_values->n` must equal hero_n and its storage must be
 * writable.
 */
pe_solver_status_t pe_blockers_fold_vector(const mask_t *hero_masks,
                                           size_t hero_n,
                                           const mask_t *opp_masks,
                                           const double *opp_reach,
                                           size_t opp_n,
                                           mask_t dead,
                                           double pot,
                                           pe_value_vec_t *out_values,
                                           pe_blockers_path_t *out_path);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_BLOCKERS_H */
