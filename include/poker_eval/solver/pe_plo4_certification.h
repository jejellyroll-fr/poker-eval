/*
 * pe_plo4_certification.h - heads-up PLO4 turn/river exploitability certificate
 *
 * Issue #283, first tranche.  The module defines a small, fully enumerated
 * heads-up PLO4 one-street game and measures a fixed strategy against an
 * information-set-consistent best response for both players.  It does not
 * implement a new best response: the measurement goes through
 * pe_exploitability_vector(), so the numbers share the vector lane's
 * definition of a unilateral gap and of the policy value.
 *
 * Game contract
 * -------------
 * - Four-card turn or five-card river board, two weighted four-card ranges.
 * - One fixed bet size.  Each decision offers check/bet when nothing is owed
 *   and fold/call when facing the bet.  The resulting tree is
 *
 *       P0: check -> P1: check        -> showdown
 *       P0: check -> P1: bet          -> P0: fold | call -> fold | showdown
 *       P0: bet   -> P1: fold | call  -> fold | showdown
 *
 *   which is the standard one-street value/bluff tree with a single sizing.
 * - At a turn showdown, all unseen river cards are enumerated with uniform
 *   chance weight.  Hole-card overlaps have zero mass and the conditional
 *   payoff is normalized over the legal runouts for each combo pair.  The
 *   vector traversal sees this as an exact terminal operator, not a sampled
 *   chance node; chance-sampling presets therefore remain unavailable here.
 * - No rake: the pot is returned exactly to its winners.
 * - The fixed strategy is a callback over four information sets:
 *   PE_PLO4_CERT_INFOSET_OPEN_P0 (P0 with nothing owed),
 *   PE_PLO4_CERT_INFOSET_FACING_P0 (P0 facing the bet),
 *   PE_PLO4_CERT_INFOSET_OPEN_P1 (P1 after a check),
 *   PE_PLO4_CERT_INFOSET_FACING_P1 (P1 facing the bet).
 *   The callback returns one probability vector per action, per combo, so an
 *   abstraction-expanded strategy is accepted as-is.
 *
 * Measurement
 * -----------
 * Private hands are drawn from the declared ranges: a hero combo weighs its
 * window weight and the opponent combo weighs its own, and the legal ordered
 * pairs are normalised by their total mass.  Terminal values are conditional
 * on the hero's own combo and net of that player's investment.  The reported
 * values are in chips per hand under that joint distribution, with the usual
 * normalized units alongside (bb/hand, mbb/hand, percent of the reference
 * pot).  For this two-player zero-sum game the raw NashConv is the sum of the
 * two unilateral gaps and the conventional exploitability is half of it.
 *
 * The CLI, the emitted schema and a certified example are documented in
 * docs/cfr/guides/plo4_river_certification.md.
 *
 * A result is labelled PE_PLO4_CERT_VERDICT_CERTIFIED only when the declared
 * tree was enumerated completely and both best responses converged.  Sampling
 * is never used here, so a sampled label exists only to keep an explicit
 * vocabulary for callers that add one later.  Non-convergence and incomplete
 * measurements are reported as NOT_CERTIFIED with their reason, never as an
 * exact number.
 */

#ifndef POKER_EVAL_PE_PLO4_CERTIFICATION_H
#define POKER_EVAL_PE_PLO4_CERTIFICATION_H

#include <stddef.h>
#include <stdint.h>

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/solver/pe_actions.h>
#include <poker_eval/solver/pe_best_response.h>
#include <poker_eval/solver/pe_omaha_deals.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_plo4_river_tree.h>
#include <poker_eval/solver/pe_plo4_tree_profile.h>
#include <poker_eval/solver/pe_showdown.h>
#include <poker_eval/solver/pe_strategy_analysis.h>
#include <poker_eval/solver/pe_traversal.h>
#include <poker_eval/solver/pe_vector.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Information sets of the declared tree, and the two actions each offers. */
#define PE_PLO4_CERT_INFOSET_OPEN_P0 0u
#define PE_PLO4_CERT_INFOSET_FACING_P0 1u
#define PE_PLO4_CERT_INFOSET_OPEN_P1 2u
#define PE_PLO4_CERT_INFOSET_FACING_P1 3u
#define PE_PLO4_CERT_INFOSET_COUNT 4u
#define PE_PLO4_CERT_ACTION_COUNT 2u
#define PE_PLO4_CERT_PLAYERS 2u

typedef enum
{
    PE_PLO4_CERT_VERDICT_NOT_EVALUATED = 0,
    PE_PLO4_CERT_VERDICT_CERTIFIED,
    PE_PLO4_CERT_VERDICT_NOT_CERTIFIED
} pe_plo4_cert_verdict_t;

typedef enum
{
    PE_PLO4_CERT_REASON_NONE = 0,
    PE_PLO4_CERT_REASON_INVALID_GAME,
    PE_PLO4_CERT_REASON_NOT_CONVERGED,
    PE_PLO4_CERT_REASON_INCOMPLETE,
    PE_PLO4_CERT_REASON_SAMPLED,
    PE_PLO4_CERT_REASON_DELTA_APPROXIMATION,
    PE_PLO4_CERT_REASON_RESTRICTED_RESPONSE
} pe_plo4_cert_reason_t;

typedef struct
{
    uint64_t update_count;
    uint64_t rebuild_count;
    uint64_t changed_opponents_total;
    uint64_t compatible_pairs_total;
    uint64_t changed_opponents_last_update;
    uint64_t compatible_pairs_last_update;
    double changed_fraction_last_update;
    double incremental_fraction_threshold;
    size_t resident_bytes;
    size_t peak_transient_bytes;
    double max_share_error_bound;
    double max_mass_error_bound;
} pe_plo4_cert_delta_metrics_t;

/*
 * Fill `probabilities` with the probability of one action for every private
 * combo, in combo order.  `infoset` is one of the PE_PLO4_CERT_INFOSET_
 * constants.  The row over actions must sum to one for every combo; the
 * evaluator checks that before it measures anything.
 */
typedef int (*pe_plo4_cert_strategy_fn)(void *user, uint16_t infoset,
                                        uint16_t action,
                                        pe_value_vec_t *probabilities);

typedef enum
{
    PE_PLO4_CERT_ACTION_EV_UNAVAILABLE = 0,
    PE_PLO4_CERT_ACTION_EV_EXACT_FROZEN_CONTINUATION = 1
} pe_plo4_cert_action_ev_kind_t;

/*
 * A bounded batch of concrete-combo rows from one frozen PLO4 policy.
 * reach_weights[i] is the exact joint-range probability that this decision
 * context is reached with combo_masks[i], normalized by the legal root
 * joint range mass. It includes both players' range priors, blockers and all
 * preceding behavioral action probabilities. A zero-reach combo is retained.
 *
 * action_probabilities is action-major: action a, row i is at
 * action_probabilities[a * combo_count + i]. The action descriptors and
 * decision-context fields identify the exact one-street node. When requested,
 * conditional_action_ev contains action-major EVs under the frozen
 * continuation policy, conditional on this combo and the legal opponent
 * distribution at this context. An unavailable entry is distinguished from
 * a zero EV by conditional_action_ev_available.
 *
 * All pointers are borrowed for the synchronous callback only. A callback
 * error stops the operation; callers that persist rows should write to a
 * temporary artifact and publish it only after the API returns PE_SOLVER_OK.
 */
typedef struct
{
    uint64_t infoset_key;
    pe_strategy_context_v1_t context;
    uint8_t acting_player;
    uint8_t first_to_act;
    uint16_t action_count;
    uint32_t combo_offset;
    size_t combo_count;
    mask_t board;
    double pot;
    double invested[PE_PLO4_CERT_PLAYERS];
    double stacks[PE_PLO4_CERT_PLAYERS];
    double bet_size;
    double big_blind;
    const mask_t *combo_masks;
    const double *reach_weights;
    const double *action_probabilities;
    /* Chips per hero hand, conditional on the current context and combo. */
    const double *conditional_action_ev;
    const uint8_t *conditional_action_ev_available;
    pe_plo4_cert_action_ev_kind_t conditional_action_ev_kind;
    pe_action_t actions[PE_PLO4_CERT_ACTION_COUNT];
} pe_plo4_cert_strategy_rows_v1_t;

typedef int (*pe_plo4_cert_strategy_rows_fn)(
    const pe_plo4_cert_strategy_rows_v1_t *rows, void *user);

typedef struct
{
    /* Maximum concrete combos delivered in one synchronous callback. */
    size_t max_batch_combos;
    /* Required cap for the immutable 8 * combo_count policy snapshot. */
    size_t max_policy_bytes;
    /* Optional cap for exact conditional action EV workspace and output
       batches. Zero disables EV calculation and leaves its row pointers NULL.
       Delta-sweep terminal approximations cannot be used when enabled; frozen
       multi-size trees use pe_plo4_cert_evaluate_tree_profile() instead. */
    size_t max_action_ev_bytes;
    /* Four complete source identities indexed by infoset key 0..3. The
       caller supplies canonical hashes; the evaluator checks compatibility
       with the declared PLO4 board, actors, actions and shared game fields. */
    const pe_strategy_context_v1_t *contexts;
    pe_plo4_cert_strategy_rows_fn on_rows;
    void *user;
} pe_plo4_cert_strategy_rows_options_v1_t;

/* Compatible-mass aggregation mode (issue #633).  CACHED is the default:
   plo4_combo_mass answers from a precomputed subset-key index.  LEGACY keeps
   the full showdown sweep of pe_showdown_vector_mass for measurements that
   compare the two paths or need the old numeric order. */
typedef enum
{
    PE_PLO4_BLOCKER_MASS_CACHED = 0,
    PE_PLO4_BLOCKER_MASS_LEGACY = 1
} pe_plo4_blocker_mass_mode_t;

typedef struct
{
    /* Four-card turn board or five-card river board. */
    mask_t board;
    /* Two ranges, player 0 first.  They may differ in length; the shorter one
     * is padded with zero-weight combos internally.  A combo with weight zero
     * is disabled but must still be a legal four-card hand off the board. */
    const pe_omaha_range_t *ranges;
    /* Chips already in the middle at the root. */
    double pot;
    /* Chips each player has already committed, included in `pot`. */
    double invested[2];
    /* Chips still behind. */
    double stacks[2];
    /* The single bet size, in chips, no larger than either remaining stack. */
    double bet_size;
    /* Unit used for the bb and mbb conversions. */
    double big_blind;
    pe_plo4_cert_strategy_fn strategy;
    void *strategy_user;
    /* Seat that acts first at the root: 0 (default) or 1. The tree is the
       same river value/bluff tree either way. */
    uint8_t first_to_act;
    /* Optional versioned multi-size tree (issue 629).  When NULL the legacy
       fixed-bet tree above is used unchanged.  When set, pot, invested,
       stacks and first_to_act must match the tree configuration; bet_size is
       ignored and the strategy callback receives decision-node IDs as
       infoset keys with each node's own action count. */
    const pe_plo4_river_tree_t *tree;
    /* Optional compatible-mass path; zero initializes to CACHED. */
    pe_plo4_blocker_mass_mode_t blocker_mass_mode;
} pe_plo4_cert_spec_t;

typedef struct
{
    pe_plo4_cert_verdict_t verdict;
    pe_plo4_cert_reason_t reason;
    /* "exact" when the measurement enumerated the declared tree, else
     * "not_certified". */
    const char *mode;
    /* "nash" only for a certified two-player zero-sum measurement, else
     * "none". */
    const char *guarantee;
    /* Human-readable scope of the claim: the declared tree and ranges. */
    const char *game_scope;
    int converged;
    /* Showdown path the exact terminal took for the root range width. */
    pe_showdown_path_t showdown_path;
    /* Padded combo width and the number of live combos per player. */
    pe_combo_count_t combo_count;
    size_t live_combos[2];
    /* Total weight of the legal ordered pairs, sum over h,o of w0(h)w1(o). */
    double joint_mass;
    double pot_reference;
    double big_blind;
    /* Chips per hand under the declared joint range distribution. */
    double policy_value[2];
    double br_value[2];
    double br_gap[2];
    /* Sum of the two unilateral gaps. */
    double nashconv;
    /* nashconv / 2, the conventional heads-up zero-sum exploitability. */
    double exploitability;
    double exploitability_mbb_per_game;
    double exploitability_pct_of_pot;
    /* Best-response fixed-point iterations used for each player. */
    uint32_t br_iterations[2];
    int delta_sweep_used;
    pe_plo4_cert_delta_metrics_t delta_sweep[2];
    /* Optional abstraction-constrained BR diagnostics. These fields are zero
       for pe_plo4_cert_evaluate(); they are not original-game certificates. */
    double abstract_br_value[2];
    double abstract_br_gap[2];
    double abstract_nashconv;
    double abstract_exploitability;
    int abstract_br_converged;
    uint32_t abstract_br_iterations[2];
} pe_plo4_cert_result_t;

/*
 * Solve the declared game with the v3 solver instead of measuring a fixed
 * strategy. The vector game built for pe_plo4_cert_evaluate is handed to
 * pe_solver_create; the engine's regret updates drive the solve and every
 * convergence measurement is the exact best response of
 * pe_exploitability_vector (br_mode=exact, guarantee=nash).
 *
 * `config` may be NULL for the v3 defaults. Its algorithm block selects the
 * preset and the DCFR schedule. `target_exploitability_mbb`, when positive, is
 * expressed in the same chips-per-hand mbb unit pe_plo4_cert_evaluate reports,
 * and is converted to the solver's internal vector-combo scale here. The
 * problem-size fields and the big blind are filled from the declared game.
 */
typedef struct
{
    /* Iterations actually run and whether the run stopped on its target. */
    uint64_t iterations;
    int complete;
    int target_reached;
    /* Combo width of the vector game and total weight of legal pairs. */
    pe_combo_count_t combo_count;
    double joint_mass;
    /* Chips per hand under the declared joint range distribution. */
    double nash_conv;
    double exploitability;
    double exploitability_mbb_per_game;
    double exploitability_pct_of_pot;
    /* The solver's exact measurement, scaled to chips per hand. */
    pe_metrics_t metrics;
    /* Cumulative values materialized by the PLO4 terminal adapter during
       traversal and exact best-response checkpoints. A batch is one terminal
       callback; slots count player/combo values produced by that callback. */
    uint64_t terminal_value_batches;
    uint64_t terminal_value_slots;
    /* Player-specific showdown sweeps; fold terminals are excluded. */
    uint64_t terminal_showdown_batches;
} pe_plo4_cert_solve_result_t;

/* Result of an explicitly experimental PLO4 river solve that updates the
 * showdown operator from reaches produced by the configured CFR solver.
 * Kept separate from pe_plo4_cert_solve_result_t so the established solve
 * result layout stays ABI-stable. */
typedef struct
{
    pe_plo4_cert_solve_result_t solve;
    int delta_sweep_used;
    pe_plo4_cert_delta_metrics_t delta_sweep[2];
} pe_plo4_cert_delta_solve_result_t;

/* One exact measurement taken during a solve, before the range scaling the
 * public result applies. `metrics` is the solver's raw vector-lane reading;
 * an observer that wants chips per hand must apply the same
 * combo_count/joint_mass scale as pe_plo4_cert_solve. */
typedef struct
{
    uint64_t iteration;
    double elapsed_seconds;
    double solve_seconds;
    double br_seconds;
    pe_metrics_t metrics;
    /* Cumulative PLO4 terminal work through this exact checkpoint. */
    uint64_t terminal_value_batches;
    uint64_t terminal_value_slots;
    /* Cumulative player-specific showdown sweeps; excludes fold terminals. */
    uint64_t terminal_showdown_batches;
} pe_plo4_cert_checkpoint_t;

/* A showdown-terminal reach trace from a live CFR traversal. All arrays are
 * borrowed and player-major arrays use `player * combo_count + combo`. The
 * callback runs synchronously inside the traversal; copy data that must
 * outlive the call. */
typedef struct
{
    uint64_t iteration;
    double chance_reach;
    double pot;
    const double *invested;
    const pe_reach_vec_t *reach;
    const mask_t *masks;
    const int64_t *strength;
    const double *prior;
    size_t combo_count;
} pe_plo4_cert_reach_trace_t;

typedef int (*pe_plo4_cert_reach_trace_fn)(
    const pe_plo4_cert_reach_trace_t *trace, void *user);

/* A completed average-policy row from the native fixed-bet turn game. The
 * probability buffer is borrowed for the synchronous callback and is laid
 * out action-major, then combo index. `combo_count` is the declared range
 * width for `actor` (padded internal slots are omitted). Infoset keys encode
 * actor and facing-bet state in this bounded game; they do not carry a
 * multi-street action history. */
typedef struct
{
    uint64_t infoset_key;
    uint8_t actor;
    uint8_t facing_bet;
    uint16_t action_count;
    size_t combo_count;
    const double *action_probabilities;
    /* Borrowed alongside action_probabilities. False marks a declared range
       combo that is absent from the solver's reachable strategy storage. */
    const uint8_t *combo_present;
} pe_plo4_cert_average_strategy_row_t;

typedef int (*pe_plo4_cert_average_strategy_fn)(
    const pe_plo4_cert_average_strategy_row_t *row, void *user);

typedef struct
{
    void (*on_checkpoint)(const pe_plo4_cert_checkpoint_t *checkpoint,
                          void *user);
    void *user;
    /* Optional live CFR trace for showdown terminals. It receives borrowed
       reaches once per terminal visit; best-response traversals are excluded. */
    pe_plo4_cert_reach_trace_fn on_showdown_reach;
    /* If NULL, the trace callback receives `user`. */
    void *showdown_reach_user;
} pe_plo4_cert_observer_t;

pe_solver_status_t pe_plo4_cert_solve(
    const pe_plo4_cert_spec_t *spec,
    const pe_solver_config_t *config,
    pe_plo4_cert_solve_result_t *out_result);

/* A complete explicit policy for one fixed-bet river infoset. Probabilities
 * are action-major in the acting player's declared range order. All hands in
 * that range are locked. Partial-combo locks and multi-street trees are not
 * supported by this entry point. */
typedef struct
{
    uint64_t infoset_key;
    const double *probabilities;
    size_t probability_count;
} pe_plo4_cert_range_lock_t;

/* Fresh solve with explicit range locks. The reported BR metrics remain
 * unrestricted. The optional callback exports the completed policy; a
 * callback failure aborts the operation. Inputs are borrowed synchronously. */
pe_solver_status_t pe_plo4_cert_solve_locked_ranges(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    const pe_plo4_cert_range_lock_t *locks, size_t lock_count,
    pe_plo4_cert_average_strategy_fn on_average_strategy_row, void *user,
    pe_plo4_cert_solve_result_t *out_result);

/* Fixed-bet river only. As for range locks, but a hand is free when both
 * action-major entries are -1. Every lock must select at least one hand.
 * Other columns must contain a complete probability distribution. */
pe_solver_status_t pe_plo4_cert_solve_locked_combos(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    const pe_plo4_cert_range_lock_t *locks, size_t lock_count,
    pe_plo4_cert_average_strategy_fn on_average_strategy_row, void *user,
    pe_plo4_cert_solve_result_t *out_result);

/* Solve without locks and export the completed fixed-bet policy synchronously. */
pe_solver_status_t pe_plo4_cert_solve_export(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    pe_plo4_cert_average_strategy_fn on_average_strategy_row, void *user,
    pe_plo4_cert_solve_result_t *out_result);

/* Same solve, additionally reporting every exact checkpoint in order. */
pe_solver_status_t pe_plo4_cert_solve_observed(
    const pe_plo4_cert_spec_t *spec,
    const pe_solver_config_t *config,
    const pe_plo4_cert_observer_t *observer,
    pe_plo4_cert_solve_result_t *out_result);

/* Solve the bounded fixed-bet turn game and emit its completed average
 * strategy synchronously. The callback and its borrowed buffers are valid
 * only during the call. A nonzero callback result aborts the export. This
 * separate entry point preserves the layout of pe_plo4_cert_observer_t. */
pe_solver_status_t pe_plo4_cert_solve_observed_turn_strategy(
    const pe_plo4_cert_spec_t *spec,
    const pe_solver_config_t *config,
    const pe_plo4_cert_observer_t *observer,
    pe_plo4_cert_average_strategy_fn on_average_strategy_row,
    void *average_strategy_user,
    pe_plo4_cert_solve_result_t *out_result);

/* Experimental river-only solve. During CFR traversal, the showdown adapter
 * incrementally updates from the actual opponent reaches supplied by the
 * solver. Delta statistics exclude the separate exact best-response
 * measurement of the completed average policy. This entry point requires a
 * positive fixed iteration budget and rejects target-based stopping. Results
 * are not certified; compare against pe_plo4_cert_solve() on the same ranges
 * and configuration before using this path. */
pe_solver_status_t pe_plo4_cert_solve_with_delta_sweep(
    const pe_plo4_cert_spec_t *spec,
    const pe_solver_config_t *config,
    pe_plo4_cert_delta_solve_result_t *out_result);

/* Timings exclude game construction and process startup. Solve time excludes
 * measured best-response work; BR time includes all solver measurements and
 * the final exact measurement on the experimental delta path. */
typedef struct
{
    double solve_seconds;
    double best_response_seconds;
} pe_plo4_cert_solve_timing_t;

pe_solver_status_t pe_plo4_cert_solve_timed(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    int use_delta_sweep, pe_plo4_cert_delta_solve_result_t *out_result,
    pe_plo4_cert_solve_timing_t *timing);

/* Export the completed fixed-bet river average policy from the same solve,
 * with either terminal path. The synchronous callback has the same lifetime
 * and failure semantics as pe_plo4_cert_solve_export. The caller can replay
 * these rows through pe_plo4_cert_evaluate for independent measurement. */
pe_solver_status_t pe_plo4_cert_solve_timed_export(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    int use_delta_sweep, pe_plo4_cert_average_strategy_fn on_average_strategy_row,
    void *user, pe_plo4_cert_delta_solve_result_t *out_result,
    pe_plo4_cert_solve_timing_t *timing);

/*
 * Measure the fixed strategy against both best responses.
 *
 * `config` may be NULL for the vector lane defaults; its max_iterations is
 * the BR convergence budget.  Returns PE_SOLVER_OK when the measurement ran,
 * including when the result is labelled NOT_CERTIFIED.  Invalid games return
 * PE_SOLVER_ERR_INVALID_CONFIG; allocation and runtime failures return the
 * matching status and leave `out_result` zeroed.
 */
pe_solver_status_t pe_plo4_cert_evaluate(
    const pe_plo4_cert_spec_t *spec,
    const pe_best_response_vector_config_t *config,
    pe_plo4_cert_result_t *out_result);

/*
 * Evaluate a frozen weighted-range multi-size tree profile (issue 632).
 * The profile is validated before any traversal: hashes and board must match
 * the declared tree/ranges, every decision node must have exactly one row in
 * tree order, action identities and order must match, and every row must be
 * normalized over the full combo width.  The strategy is then measured by
 * the same independent exact best response as pe_plo4_cert_evaluate().
 */
pe_solver_status_t pe_plo4_cert_evaluate_tree_profile(
    const pe_plo4_river_tree_t *tree,
    const pe_plo4_weighted_range_t ranges[2],
    mask_t board,
    const pe_plo4_tree_profile_t *profile,
    const pe_best_response_vector_config_t *config,
    pe_plo4_cert_result_t *out_result);

/*
 * Solve the declared weighted multi-size tree and capture the solver's average
 * policy as a complete frozen profile bound to the tree and range hashes.
 * The profile is validated before it is returned.
 */
pe_solver_status_t pe_plo4_cert_solve_tree_profile(
    const pe_plo4_cert_spec_t *spec,
    const pe_solver_config_t *config,
    const pe_plo4_weighted_range_t ranges[2],
    mask_t board,
    pe_plo4_tree_profile_t *out_profile,
    pe_plo4_cert_solve_result_t *out_result);

/* Same solve with checkpoints/reach observers and a frozen profile. */
pe_solver_status_t pe_plo4_cert_solve_observed_tree_profile(
    const pe_plo4_cert_spec_t *spec,
    const pe_solver_config_t *config,
    const pe_plo4_cert_observer_t *observer,
    const pe_plo4_weighted_range_t ranges[2],
    mask_t board,
    pe_plo4_tree_profile_t *out_profile,
    pe_plo4_cert_solve_result_t *out_result);

/** Reproduce historical training without root priors. The certificate still
 * uses the declared weighted ranges. New solves should use the default API. */
pe_solver_status_t pe_plo4_cert_solve_observed_tree_profile_legacy_unweighted(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    const pe_plo4_cert_observer_t *observer,
    const pe_plo4_weighted_range_t ranges[2], mask_t board,
    pe_plo4_tree_profile_t *out_profile,
    pe_plo4_cert_solve_result_t *out_result);

/** As the observed tree-profile solve, with RAM adaptive usage diagnostics.
 * The requested precision must be ADAPTIVE. Counters are read before
 * destruction without flushing pending spans. */
pe_solver_status_t pe_plo4_cert_solve_observed_tree_profile_usage(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    const pe_plo4_cert_observer_t *observer,
    const pe_plo4_weighted_range_t ranges[2], mask_t board,
    pe_plo4_tree_profile_t *out_profile,
    pe_plo4_cert_solve_result_t *out_result, pe_storage_adaptive_usage_t *usage);

/*
 * Freeze and stream all four information sets of a fixed strategy, then
 * evaluate that same immutable snapshot with the independent exact
 * best-response operator. The policy snapshot is bounded by
 * max_policy_bytes; rows are emitted in batches no larger than
 * max_batch_combos. The returned certificate and streamed rows therefore
 * refer to byte-for-byte identical behavioral probabilities.
 *
 * This reports local source-policy probabilities and exact root-to-decision
 * reach for the declared turn/river ranges. When max_action_ev_bytes is set,
 * it also reports exact continuation-policy EVs for each legal action, under
 * the same frozen policy and declared one-street game. These are computed
 * values, not imported source-EV provenance, and do not extend the certificate
 * outside the declared game.
 */
pe_solver_status_t pe_plo4_cert_evaluate_profile_rows_v1(
    const pe_plo4_cert_spec_t *spec,
    const pe_best_response_vector_config_t *config,
    const pe_plo4_cert_strategy_rows_options_v1_t *rows_options,
    pe_plo4_cert_result_t *out_result);

/* Experimental PLO4 river evaluation through the incremental opponent-reach
 * operator. The result is always NOT_CERTIFIED until the operator has passed
 * independent delta-sequence and reach-trace validation. */
pe_solver_status_t pe_plo4_cert_evaluate_with_delta_sweep(
    const pe_plo4_cert_spec_t *spec,
    const pe_best_response_vector_config_t *config,
    pe_plo4_cert_result_t *out_result);

/* Measure the same fixed strategy with a response restricted to combos that
 * share `response_group` at each infoset. This is a diagnostic for the
 * declared partition; it is never labelled as an original-game certificate. */
pe_solver_status_t pe_plo4_cert_evaluate_grouped(
    const pe_plo4_cert_spec_t *spec,
    const pe_best_response_vector_config_t *config,
    pe_vector_response_group_fn response_group,
    void *response_group_user,
    pe_plo4_cert_result_t *out_result);

const char *pe_plo4_cert_verdict_name(pe_plo4_cert_verdict_t verdict);
const char *pe_plo4_cert_reason_name(pe_plo4_cert_reason_t reason);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_PLO4_CERTIFICATION_H */
