/*
 * pe_showdown.h - Sorted vector showdown (architecture v3, VEC-06)
 */

#ifndef POKER_EVAL_PE_SHOWDOWN_H
#define POKER_EVAL_PE_SHOWDOWN_H

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_vector.h>

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    PE_SHOWDOWN_PATH_NONE = 0,
    PE_SHOWDOWN_PATH_SORTED,
    PE_SHOWDOWN_PATH_PAIRWISE,
    PE_SHOWDOWN_PATH_MULTIWAY,
    /* Four-card ranges through the blocker-aware sweep: opponent reach is
       accumulated per card subset and removed by inclusion-exclusion. */
    PE_SHOWDOWN_PATH_PLO4,
    /* Five- and six-card ranges through the same sweep, over 2^holes - 1
       nonempty subsets (31 at 5 cards, 63 at 6) instead of 15. */
    PE_SHOWDOWN_PATH_PLO_WIDE
} pe_showdown_path_t;

typedef struct
{
    const mask_t *masks;
    const int64_t *strength;
    const double *reach;
    size_t combo_count;
} pe_showdown_player_t;

typedef struct
{
    double amount;
    uint8_t eligible_players;
} pe_showdown_sidepot_t;

/**
 * Compute the per-hero-combo showdown value.
 *
 * Strengths are ordered from worst to best. A win pays `pot`, a tie pays half
 * and a loss pays zero. Opponent reach is removed for board and hand blockers.
 * Two-card ranges use a sorted prefix path; four-card ranges of at least
 * PE_SHOWDOWN_PLO4_MIN_OPPONENTS entries use the inclusion-exclusion sweep
 * ("PLO4" path); anything else uses the exact pairwise fallback.
 *
 * The sweep sorts both ranges once and then walks opponent strengths in
 * ascending order, accumulating reach per nonempty card subset of each
 * opponent hand. For a hero hand the reach of every compatible opponent is
 * total minus the reach of the opponents sharing at least one card with it,
 * expanded over the hero's 15 nonempty subsets. Cost is O((opp_n + hero_n) *
 * log + 15 * (opp_n + hero_n)); memory is the subset table, bounded by the
 * number of distinct card subsets, not by opp_n * heroes.
 *
 * The inclusion-exclusion sum subtracts positive terms from a larger one, so
 * a compatible mass that is mathematically zero can come back slightly
 * negative; the sweep reports zero when the residue stays within
 * 1e-9 * (1 + accumulated reach) of it. Values agree with the pairwise
 * oracle to floating-point rounding, bounded by
 * 1e-9 * (1 + pot * 15 * sum of opponent reach) for this four-card sweep.
 */
pe_solver_status_t pe_showdown_vector(const mask_t *hero_masks,
                                      const int64_t *hero_strength,
                                      size_t hero_n,
                                      const mask_t *opp_masks,
                                      const int64_t *opp_strength,
                                      const double *opp_reach,
                                      size_t opp_n,
                                      mask_t dead,
                                      double pot,
                                      pe_value_vec_t *out_values,
                                      pe_showdown_path_t *out_path);

/** Minimum opponent count before the four-card sweep is worth its setup. */
#define PE_SHOWDOWN_PLO4_MIN_OPPONENTS 32u

/**
 * Same as pe_showdown_vector(), and also reports the compatible opponent reach
 * mass per hero combo: the sum of `opp_reach` over the opponents that share no
 * card with the hero hand and are not blocked by `dead`.
 *
 * Terminals that pay out net of a player's investment need that mass to
 * subtract `invested * mass` and to normalise, and recovering it separately
 * would repeat the whole blocker computation. `out_mass` may be NULL.
 *
 * A hero hand blocked by `dead` gets zero for both outputs.
 */
pe_solver_status_t pe_showdown_vector_mass(
    const mask_t *hero_masks,
    const int64_t *hero_strength,
    size_t hero_n,
    const mask_t *opp_masks,
    const int64_t *opp_strength,
    const double *opp_reach,
    size_t opp_n,
    mask_t dead,
    double pot,
    pe_value_vec_t *out_values,
    double *out_mass,
    pe_showdown_path_t *out_path);

/**
 * The same inclusion-exclusion sweep as the four-card path, for ranges whose
 * hands all have `hole_cards` cards: four, five or six.
 *
 * Not reached from pe_showdown_vector_mass(), which will not silently move a
 * five- or six-card caller off its exact pairwise reference. A caller opts in
 * by name, and a caller that needs the certified walk stays where it is.
 *
 * Exact in real arithmetic, not bit-identical to the pairwise sum: the
 * inclusion-exclusion subtracts positive terms from a larger one and the
 * summation order differs. Certified against the pairwise oracle by tolerance:
 *
 *   |d mass|  <= 1e-9 * (1 + sum of opponent reach)
 *   |d value| <= 1e-9 * (1 + pot * (2^holes - 1) * sum of opponent reach)
 *
 * where 2^holes - 1 is the subset count (15, 31 or 63). The mass bound is
 * relative to the opponent mass scale; the value bound also scales that
 * scale by `pot`. Neither is relative to each combo's own mass.
 * `test_pe_showdown` certifies the four-card bound through
 * pe_showdown_vector_mass(), and `test_wide_sweep` certifies it at four, five
 * and six cards through pe_showdown_wide_mass(), so no width rests on a
 * tolerance nothing checks.
 *
 * Returns PE_SOLVER_ERR_INVALID_CONFIG when the widths disagree, when
 * `hole_cards` is outside 4..6, or when the subset tables for this many combos
 * would not fit. The tables have 2^20 slots each and are kept at or below a
 * 0.5 load factor, so a range of `entries` hands holds only where
 * entries * 2^holes <= 2^19; both the hero and the opponent range must fit.
 * `test_wide_sweep` pins the boundary: 2^19 / 64 six-card opponents are
 * priced, and one opponent more is refused.
 */
pe_solver_status_t pe_showdown_wide_mass(
    const mask_t *hero_masks,
    const int64_t *hero_strength,
    size_t hero_n,
    const mask_t *opp_masks,
    const int64_t *opp_strength,
    const double *opp_reach,
    size_t opp_n,
    mask_t dead,
    double pot,
    unsigned hole_cards,
    pe_value_vec_t *out_values,
    double *out_mass,
    pe_showdown_path_t *out_path);

/**
 * Return the peak temporary bytes used internally by pe_showdown_wide_mass()
 * for these range sizes. The caller-owned buffers are excluded. The estimate
 * uses the worst case where all opponents have equal strength.
 */
pe_solver_status_t pe_showdown_wide_workspace_bytes(size_t hero_n,
                                                    size_t opp_n,
                                                    unsigned hole_cards,
                                                    size_t *out_bytes);

/** Independent O(hero_n * opp_n) reference implementation. */
pe_solver_status_t pe_showdown_vector_pairwise(const mask_t *hero_masks,
                                               const int64_t *hero_strength,
                                               size_t hero_n,
                                               const mask_t *opp_masks,
                                               const int64_t *opp_strength,
                                               const double *opp_reach,
                                               size_t opp_n,
                                               mask_t dead,
                                               double pot,
                                               pe_value_vec_t *out_values);

/**
 * Exact multiway showdown for two to eight players.
 *
 * The returned value for one combo excludes that player's own reach. The
 * conservation identity is therefore reach-weighted: summing
 * `reach[p][combo] * value[p][combo]` over all players gives the pot times the
 * compatible joint reach mass. Equal best hands split the pot equally.
 */
pe_solver_status_t pe_showdown_multiway_vector(
    const pe_showdown_player_t *players,
    uint8_t player_count,
    mask_t dead,
    double pot,
    pe_value_vec_t *out_values,
    pe_showdown_path_t *out_path);

/** Multiway showdown with explicit pot amounts and eligible-player masks. */
pe_solver_status_t pe_showdown_multiway_sidepots(
    const pe_showdown_player_t *players,
    uint8_t player_count,
    mask_t dead,
    const pe_showdown_sidepot_t *sidepots,
    size_t sidepot_count,
    pe_value_vec_t *out_values,
    pe_showdown_path_t *out_path);

/** Multiway fold value: all other players fold and the selected player wins. */
pe_solver_status_t pe_fold_multiway_vector(
    const pe_showdown_player_t *players,
    uint8_t player_count,
    uint8_t hero_player,
    mask_t dead,
    double pot,
    pe_value_vec_t *out_values,
    pe_showdown_path_t *out_path);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_SHOWDOWN_H */
