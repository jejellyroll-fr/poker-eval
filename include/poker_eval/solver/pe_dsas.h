/*
 * pe_dsas.h - sparse subset-moment mass operator for three-player poker
 *
 * Domain numerical primitive for issue #358. Inputs are weighted private
 * hands represented by bits 0..51. This module computes legal opponent mass;
 * it does not rank hands or award terminal payoffs.
 */

#ifndef POKER_EVAL_PE_DSAS_H
#define POKER_EVAL_PE_DSAS_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct pe_dsas_weighted_hand_t {
    uint64_t card_mask;
    double weight;
} pe_dsas_weighted_hand_t;

typedef struct pe_dsas_mass_config_t {
    uint8_t private_cards_per_hand;
    uint64_t unavailable_cards; /* board plus dead cards */
    /* Hard cap on subset-moment insertion work and corresponding hash-table
     * capacity. The operator refuses inputs whose worst-case expansion
     * exceeds this cap before allocating tables. */
    size_t max_subset_insertions;
    /* Hard cap on every moment-map lookup across all nonzero-weight heroes,
     * including support probes and disjoint-moment subset lookups. */
    uint64_t max_hero_subset_queries;
} pe_dsas_mass_config_t;

typedef struct pe_dsas_mass_report_t {
    uint64_t subset_insertions;
    uint64_t common_subset_moments;
    uint64_t hero_subset_queries;
    size_t moment_table_bytes;
} pe_dsas_mass_report_t;

/* For every hero range row h, compute
 *
 *   weight(h) * sum_{b,c} weight(b) weight(c)
 *
 * over opponent hands b,c disjoint from h, each other, and unavailable_cards.
 * `out_joint_mass` has hero_count elements. A zero result is valid (no legal
 * triple); a small negative inclusion-exclusion residue within the
 * scale-aware floating-point threshold is clamped to zero. A negative status
 * means invalid input, resource-cap refusal, or a non-finite/materially
 * negative numerical result; outputs remain untouched on error.
 *
 * Expected time is O(H * (M_B + M * 2^(k+1))), where H is hero_count, M_B is
 * the number of distinct subset masks in opponent B's table, M is the number
 * present in both opponent tables, and k is private_cards_per_hand. The query
 * cap and report count all map lookups, including the M_B support probes and
 * the disjoint-moment subset probes. Memory is bounded by the configured
 * insertion cap; worst-case map capacity remains exponential in k per input
 * hand. This is an exact real-arithmetic identity, evaluated in long double
 * with finite-precision output. */
int pe_dsas_three_player_compatible_mass(
    const pe_dsas_mass_config_t *config,
    const pe_dsas_weighted_hand_t *hero_range, size_t hero_count,
    const pe_dsas_weighted_hand_t *opponent_b_range, size_t opponent_b_count,
    const pe_dsas_weighted_hand_t *opponent_c_range, size_t opponent_c_count,
    double *out_joint_mass,
    pe_dsas_mass_report_t *out_report);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_DSAS_H */
