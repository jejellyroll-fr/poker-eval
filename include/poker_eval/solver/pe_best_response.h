/*
 * pe_best_response.h - Vector information-set best response (BR-02)
 */

#ifndef POKER_EVAL_PE_BEST_RESPONSE_H
#define POKER_EVAL_PE_BEST_RESPONSE_H

#include <poker_eval/solver/pe_solver.h>

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct
{
    uint32_t max_iterations;
    double tie_tolerance;
} pe_best_response_vector_config_t;

typedef struct
{
    double value;
    uint32_t iterations;
    uint32_t infosets;
    size_t visited_nodes;
    int converged;
} pe_best_response_vector_result_t;

typedef struct
{
    double policy_value[PE_SOLVER_MAX_PLAYERS];
    double br_value[PE_SOLVER_MAX_PLAYERS];
    double br_gap[PE_SOLVER_MAX_PLAYERS];
    double exploitability_raw;
    uint32_t br_iterations[PE_SOLVER_MAX_PLAYERS];
    int converged;
} pe_exploitability_vector_result_t;

struct pe_vector_game_t;

/** Defaults: 32 fixed-point passes and exact action comparisons. */
pe_best_response_vector_config_t pe_best_response_vector_config_default(void);

/**
 * Compute a vector information-set-consistent best response.
 *
 * The game adapter's terminal_values callback must return raw utility vectors;
 * this routine applies counterfactual reach for every player other than
 * `br_player`. Exact chance enumeration is supported when the optional chance
 * callbacks on pe_vector_game_t are populated; outcome weights are normalized
 * per chance state and default to uniform.
 */
pe_solver_status_t pe_best_response_vector(
    const struct pe_vector_game_t *game,
    uint8_t br_player,
    const pe_best_response_vector_config_t *config,
    pe_best_response_vector_result_t *out_result);

/* Return 1 to keep game->strategy for this private combo at the infoset,
 * 0 to optimise it, or a negative value to reject the measurement. The
 * callback must be deterministic for a given infoset/player/combo. */
typedef int (*pe_br_fixed_combo_fn)(uint64_t infoset_key, uint8_t player,
                                    uint32_t combo, void *user);

/* Best response with selected private-combo policies fixed. The game must
 * provide a strategy callback. Other players always follow that strategy.
 * This reports a constrained response value, not unrestricted exploitability.
 * Response grouping is currently unsupported with fixed combos. Without
 * combo compatibility/availability callbacks, the shared-action response
 * is preserved and any request to fix a combo is rejected. */
pe_solver_status_t pe_best_response_vector_fixed(
    const struct pe_vector_game_t *game, uint8_t br_player,
    const pe_best_response_vector_config_t *config,
    pe_br_fixed_combo_fn fixed, void *user,
    pe_best_response_vector_result_t *out_result);

/**
 * Measure a strategy's vector exploitability.
 *
 * The policy value is evaluated with all players following `game->strategy`.
 * Each best-response value then replaces one player's policy, consistently at
 * information sets. `br_gap` is the unilateral gain and
 * `exploitability_raw` is their sum (NashConv for multiway games).
 *
 * When the game declares `combo_prior`, the root reach starts from those
 * per-combo weights and both values share that range prior. Terminal values
 * stay conditional on the hero's own combo, exactly as without a prior.
 * The output is written only after policy evaluation and all player best
 * responses complete successfully; incomplete profiles leave it unchanged.
 */
pe_solver_status_t pe_exploitability_vector(
    const struct pe_vector_game_t *game,
    const pe_best_response_vector_config_t *config,
    pe_exploitability_vector_result_t *out_result);

/**
 * Convert a raw exploitability value expressed in the game's currency to
 * milli-big-blinds per game. `big_blind` must use the same currency unit as
 * `raw_value`; a raw value of 0.001 BB therefore becomes 1.0 mbb/g.
 */
pe_solver_status_t pe_best_response_metrics_from_raw(
    double raw_value, double big_blind, pe_metrics_t *out_metrics);

/**
 * Classify the guarantee that applies to a game's exploitability metric.
 *
 * A two-player zero-sum game may report Nash. Multiway zero-sum games report
 * no-regret only, while any non-zero-sum game reports an empirical measure.
 */
pe_solver_status_t pe_best_response_guarantee_for_game(
    uint8_t num_players, int is_zero_sum, pe_guarantee_t *out_guarantee);

/**
 * Build a multiway metrics snapshot from per-player unilateral gains.
 *
 * `br_gaps` contains one non-negative raw-currency gain per player. The raw
 * exploitability is their sum (the multiway NashConv, also reported as
 * `nash_conv` in chips/game with bb/game and mbb/game conversions);
 * `max_br_gap` and `mean_br_gap` summarise the per-player decomposition.
 * CCE and utility imbalance are reported alongside it in the same raw
 * currency: `cce_gap` is a caller-supplied coarse-correlated-equilibrium
 * deviation gain and `utility_imbalance` a caller-supplied measure of how
 * far realised utilities are from balanced; both must be non-negative and
 * are 0.0 when the caller does not measure them. Sampling metadata
 * (sample_count, seed, measurement_iteration, standard_error,
 * confidence_interval_95) is left zeroed here: fill it from the measurement
 * that produced `br_gaps`.
 */
pe_solver_status_t pe_best_response_metrics_from_multiway(
    uint8_t num_players, int is_zero_sum, const double *br_gaps,
    double cce_gap, double utility_imbalance, double big_blind,
    pe_metrics_t *out_metrics);

/** Return whether a measured mbb/g value satisfies a configured target. */
pe_solver_status_t pe_best_response_target_reached(
    double measured_mbb, double target_mbb, int *out_reached);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_BEST_RESPONSE_H */
