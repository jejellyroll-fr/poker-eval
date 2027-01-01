/*
 * pe_plo4_flop_call_ev.h - exact PLO4 closing flop call EV reference (issue 659)
 *
 * This is a bounded reference calculation for one closing call/fold decision
 * on a PLO4 high flop: two or three live seats, at most one folded range and
 * one eligible pot. Both branches end strategic play. It is intentionally
 * separate from strategy certification (#347), exploitability and solve time
 * (#284): it reports the exact local call EV for the supplied conditional
 * holdings, weights and rake, not a certified policy or a solver benchmark.
 *
 * The folded holding is marginalised before the action is chosen: every legal
 * joint deal keeps its folded cards out of the deck, its chips in the pot, and
 * excludes the folded hand from the showdown. Colliding combos are rejected
 * from the joint support and the remaining joint mass is normalised once.
 *
 * Cards use the canonical modern deck indices (card = rank + 13 * suit).
 */

#ifndef POKER_EVAL_PE_PLO4_FLOP_CALL_EV_H
#define POKER_EVAL_PE_PLO4_FLOP_CALL_EV_H

#include <stddef.h>
#include <stdint.h>

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/solver/pe_strategy_analysis.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_PLO4_FLOP_CALL_EV_VERSION_1 1u
#define PE_PLO4_FLOP_CALL_EV_MAX_LIVE_SEATS 3u
#define PE_PLO4_FLOP_CALL_EV_MAX_SEATS 4u
#define PE_PLO4_FLOP_CALL_EV_MAX_RANGE_COMBOS 64u
#define PE_PLO4_FLOP_CALL_EV_MAX_JOINT_DEALS 64u
#define PE_PLO4_FLOP_CALL_EV_MAX_OUTCOME_MASKS 8u

typedef enum
{
    PE_PLO4_FLOP_CALL_EV_OK = 0,
    PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT,
    PE_PLO4_FLOP_CALL_EV_ERR_INVALID_BOARD,
    PE_PLO4_FLOP_CALL_EV_ERR_KNOWN_CONFLICT,
    PE_PLO4_FLOP_CALL_EV_ERR_RANGE_CONFLICT,
    PE_PLO4_FLOP_CALL_EV_ERR_NON_FINITE_WEIGHT,
    PE_PLO4_FLOP_CALL_EV_ERR_NEGATIVE_WEIGHT,
    PE_PLO4_FLOP_CALL_EV_ERR_ZERO_MASS,
    PE_PLO4_FLOP_CALL_EV_ERR_FURTHER_ACTION,
    PE_PLO4_FLOP_CALL_EV_ERR_UNKNOWN_PAYOFF,
    PE_PLO4_FLOP_CALL_EV_ERR_UNKNOWN_CONDITIONING,
    PE_PLO4_FLOP_CALL_EV_ERR_SIDE_POT,
    PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE,
    PE_PLO4_FLOP_CALL_EV_ERR_BUDGET
} pe_plo4_flop_call_ev_status_t;

typedef enum
{
    PE_PLO4_FLOP_CALL_EV_INPUT_FACTORISED = 1,
    PE_PLO4_FLOP_CALL_EV_INPUT_JOINT_DEALS = 2
} pe_plo4_flop_call_ev_input_mode_t;

typedef enum
{
    /* Unknown folds are never silently treated as a verified distribution. */
    PE_PLO4_FLOP_CALL_EV_CONDITIONING_UNKNOWN = 0,
    PE_PLO4_FLOP_CALL_EV_CONDITIONING_AT_NODE_POSTERIOR = 1,
    PE_PLO4_FLOP_CALL_EV_CONDITIONING_EXPLICIT_UNIFORM_CONTROL = 2,
    PE_PLO4_FLOP_CALL_EV_CONDITIONING_FIXED_KNOWN = 3
} pe_plo4_flop_call_ev_conditioning_t;

typedef enum
{
    PE_PLO4_FLOP_CALL_EV_PAYOFF_UNKNOWN = 0,
    PE_PLO4_FLOP_CALL_EV_PAYOFF_HIGH_ONLY = 1
} pe_plo4_flop_call_ev_payoff_t;

typedef struct
{
    mask_t cards;
    double weight;
} pe_plo4_flop_call_ev_combo_t;

/* One seat's weighted four-card combos. Zero-weight combos are disabled. */
typedef struct
{
    const pe_plo4_flop_call_ev_combo_t *combos;
    size_t count;
} pe_plo4_flop_call_ev_range_t;

/* One complete weighted joint deal. Live cards are indexed by live seat. */
typedef struct
{
    mask_t live_cards[PE_PLO4_FLOP_CALL_EV_MAX_LIVE_SEATS];
    mask_t folded_cards;
    double weight;
} pe_plo4_flop_call_ev_joint_deal_t;

/*
 * One decision request.
 *
 * `contributions` holds the total chips each seat has put in the pot at the
 * decision point: live seats 0..live_seat_count-1, then the folded seat at
 * index live_seat_count when `has_folded_seat` is set. `pot` is the gross pot
 * before the actor calls and includes any dead money not listed in
 * `contributions` (for example blinds from earlier folds). All chip amounts
 * are in the units named by `big_blind`; BB is the reporting unit.
 *
 * The actor must face a closing call: the other live seats have committed the
 * same (all-in) amount, the actor has chips left to call it, the legal actions
 * are exactly fold plus call (or all_in_call), and no further action is
 * possible. Anything else is rejected rather than approximated.
 *
 * `legal_actions` is validated with the #455 canonical action vocabulary and
 * recorded in canonical order. `context` is optional; when supplied it must
 * be a complete #455 context whose board, actor seat and legal action count
 * agree with this request, and is copied into the result.
 */
typedef struct
{
    uint32_t version;
    uint32_t input_mode;
    uint32_t conditioning;
    uint32_t payoff;
    uint8_t live_seat_count;
    uint8_t actor;
    uint8_t has_folded_seat;
    uint8_t further_action;
    mask_t board;
    mask_t dead;
    double big_blind;
    double pot;
    double contributions[PE_PLO4_FLOP_CALL_EV_MAX_SEATS];
    double rake_fraction;
    double rake_cap;
    const char *const *legal_actions;
    size_t legal_action_count;
    const pe_plo4_flop_call_ev_range_t *ranges;
    const pe_plo4_flop_call_ev_joint_deal_t *joint_deals;
    size_t joint_deal_count;
    const pe_strategy_context_v1_t *context;
} pe_plo4_flop_call_ev_request_t;

/* Raw board counts for one legal complete joint deal. */
typedef struct
{
    mask_t live_cards[PE_PLO4_FLOP_CALL_EV_MAX_LIVE_SEATS];
    mask_t folded_cards;
    double weight;
    uint32_t boards;
    /* Count of boards by winner mask over live seats (bit i = seat i). */
    uint32_t outcome_counts[PE_PLO4_FLOP_CALL_EV_MAX_OUTCOME_MASKS];
} pe_plo4_flop_call_ev_deal_result_t;

typedef struct
{
    uint32_t version;
    uint32_t status;
    uint32_t input_mode;
    uint32_t conditioning;
    uint32_t payoff;
    uint32_t ev_kind; /* PE_STRATEGY_EV_CONDITIONAL_ACTION */
    uint8_t live_seat_count;
    uint8_t actor;
    uint8_t has_folded_seat;
    uint8_t coverage_complete;
    uint8_t context_present;
    uint8_t folded_seat_index; /* 0xFF when no folded seat is present */
    mask_t board;
    mask_t dead;
    double big_blind;
    double pot;
    double contributions[PE_PLO4_FLOP_CALL_EV_MAX_SEATS];
    pe_strategy_action_vocabulary_t actions;
    double rake_fraction;
    double rake_cap;
    double rake_applied;
    double call_price;
    double gross_pot_after_call;
    double net_pot_after_call;
    double compatible_mass;
    uint64_t legal_joint_deals;
    uint64_t boards_per_deal;
    uint64_t boards_enumerated;
    /* Weighted board-equivalent counts, normalised by compatible_mass. */
    double board_share_counts[PE_PLO4_FLOP_CALL_EV_MAX_OUTCOME_MASKS];
    /* Probability of each outcome mask across the normalised joint support. */
    double outcome_share[PE_PLO4_FLOP_CALL_EV_MAX_OUTCOME_MASKS];
    double seat_equity[PE_PLO4_FLOP_CALL_EV_MAX_LIVE_SEATS];
    double actor_equity;
    double break_even_equity;
    double call_ev_chips;
    double call_ev_bb;
    /* Aligned with `actions.descriptors`; fold is zero, call is the delta. */
    double conditional_action_ev_chips[2];
    double conditional_action_ev_bb[2];
    size_t deal_result_count;
    /* Exact raw board counts for each legal complete joint deal. */
    pe_plo4_flop_call_ev_deal_result_t deal_results[
        PE_PLO4_FLOP_CALL_EV_MAX_JOINT_DEALS];
    pe_strategy_context_v1_t context;
} pe_plo4_flop_call_ev_result_t;

/*
 * Evaluate one closing flop call/fold decision.
 *
 * On failure the output is zeroed, its status field names the rejection and
 * the function returns that status. On success the result records the
 * conditioning mode, actor, complete legal action vocabulary, contributions,
 * pot, units, rake, dead cards, compatible mass, exact per-deal and normalized
 * outcome counts, call price, EV in chips and BB, and coverage.
 */
pe_plo4_flop_call_ev_status_t pe_plo4_flop_call_ev_evaluate(
    const pe_plo4_flop_call_ev_request_t *request,
    pe_plo4_flop_call_ev_result_t *out_result);

/* Short stable reason text for a status code. */
const char *pe_plo4_flop_call_ev_status_reason(
    pe_plo4_flop_call_ev_status_t status);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_PLO4_FLOP_CALL_EV_H */
