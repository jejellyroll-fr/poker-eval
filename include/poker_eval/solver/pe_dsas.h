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

typedef struct pe_dsas_ranked_weighted_hand_t {
    uint64_t card_mask;
    double weight;
    /* Larger values represent stronger high hands; equal values tie. */
    int64_t strength;
} pe_dsas_ranked_weighted_hand_t;

typedef struct pe_dsas_payoff_t {
    /* All fields are weighted sums over legal three-player deals. */
    double compatible_mass;
    double outright_win_mass;
    double tie_mass;
    double gross_pot_share_mass;
    double net_payoff_mass;
} pe_dsas_payoff_t;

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

/* Compute high-only terminal outcomes for each hero hand. A sole best hand
 * receives the whole pot; a two-way or three-way best-hand tie receives an
 * equal share. `hero_investment` is the amount already committed by that hero,
 * so net payoff mass is gross pot-share mass minus investment times compatible
 * mass. Larger strength values are better and equal strengths tie. Side pots,
 * rake, low hands and more than three players are outside this operator.
 *
 * The work and query limits in config apply cumulatively across all hero rows
 * and rank partitions. On invalid input, cap refusal, or numerical failure,
 * `out_payoffs` and `out_report` remain untouched. This uses the same sparse
 * subset-moment identity as the compatible-mass primitive; it is exact over
 * real arithmetic and finite-precision in implementation. In its report,
 * moment_table_bytes is the peak working table size for any one partition.
 * The default implementation performs at most five mass sweeps per
 * positive-weight hero. For H heroes, opponent range sizes B/C, k private
 * cards, M_B distinct opponent-B subset moments and M moments shared by both
 * opponents, expected time is O(H * ((B + C) * 2^k + M_B + M * 2^(k+1))).
 * The experimental rank-grouping build option may reduce mass sweeps when
 * many heroes share a strength, at O(H log H) grouping cost; it is disabled
 * by default because current measurements do not meet the PLO5/PLO6 speedup
 * gate. Peak moment table storage is O((B + C) * 2^k); caller ranges, result
 * arrays and rank-filter staging arrays are additional. */
int pe_dsas_three_player_high_payoff(
    const pe_dsas_mass_config_t *config,
    const pe_dsas_ranked_weighted_hand_t *hero_range, size_t hero_count,
    const double *hero_investment,
    const pe_dsas_ranked_weighted_hand_t *opponent_b_range,
    size_t opponent_b_count,
    const pe_dsas_ranked_weighted_hand_t *opponent_c_range,
    size_t opponent_c_count, double pot,
    pe_dsas_payoff_t *out_payoffs,
    pe_dsas_mass_report_t *out_report);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_DSAS_H */
