/*
 * pe_strategy_conditional_mass.h - conditional response masses and blocker
 * ablation for a bounded frozen heads-up river context (issue 455).
 *
 * This module is a solver-domain reference calculation. It takes a complete
 * immutable decision context, one concrete hero combo, a declared opponent
 * range with its pre-conditioning weights, the frozen opponent response
 * policy and caller-supplied conditional continuation EVs. It does not parse
 * ranges, evaluate poker hands, solve a game or read files.
 *
 * The structural blocker flags are pure card-removal facts: which declared
 * opponent combos share a card with the hero combo. The conditional fold,
 * call and raise masses and the value removal are computed against the
 * declared range and frozen policy, so they change when either input changes.
 * Conditional action EVs are normalized by the legal compatible opponent
 * reach denominator. Unnormalized counterfactual values and local regret are
 * reported separately and are never substituted for conditional EVs.
 */

#ifndef POKER_EVAL_PE_STRATEGY_CONDITIONAL_MASS_H
#define POKER_EVAL_PE_STRATEGY_CONDITIONAL_MASS_H

#include <stddef.h>
#include <stdint.h>

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/solver/pe_strategy_analysis.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_STRATEGY_CONDITIONAL_MASS_VERSION_1 1u
#define PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS 8u
#define PE_STRATEGY_CONDITIONAL_MASS_MAX_COMBOS 4096u
#define PE_STRATEGY_CONDITIONAL_MASS_MIN_HAND_CARDS 2u
#define PE_STRATEGY_CONDITIONAL_MASS_MAX_HAND_CARDS 6u
#define PE_STRATEGY_CONDITIONAL_MASS_BOARD_CARDS 5u
#define PE_STRATEGY_CONDITIONAL_MASS_RIVER_STREET_ID 3u
#define PE_STRATEGY_CONDITIONAL_MASS_TEXT_BYTES 32u

#define PE_STRATEGY_CONDITIONAL_MASS_STRUCTURAL_INTERSECTS_RANGE (1u << 0)
#define PE_STRATEGY_CONDITIONAL_MASS_STRUCTURAL_REMOVES_ALL_POSITIVE_REACH \
    (1u << 1)

#define PE_STRATEGY_CONDITIONAL_MASS_UNKNOWN_POLICY_ROW (1u << 0)
#define PE_STRATEGY_CONDITIONAL_MASS_UNKNOWN_CONTINUATION_EV_ROW (1u << 1)
#define PE_STRATEGY_CONDITIONAL_MASS_UNKNOWN_UNCERTAINTY_ROW (1u << 2)

typedef enum
{
    PE_STRATEGY_CONDITIONAL_MASS_OK = 0,
    PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ARGUMENT,
    PE_STRATEGY_CONDITIONAL_MASS_ERR_UNSUPPORTED,
    PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_CONTEXT,
    PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_CARDS,
    PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_WEIGHT,
    PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ACTIONS,
    PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_POLICY,
    PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_EV,
    PE_STRATEGY_CONDITIONAL_MASS_ERR_BUDGET
} pe_strategy_conditional_mass_status_t;

typedef enum
{
    PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_OK = 0,
    PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_ZERO_COMPATIBLE_MASS,
    PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_UNKNOWN
} pe_strategy_conditional_mass_classification_t;

typedef enum
{
    PE_STRATEGY_CONDITIONAL_ACTION_OTHER = 0,
    PE_STRATEGY_CONDITIONAL_ACTION_FOLD,
    PE_STRATEGY_CONDITIONAL_ACTION_CHECK,
    PE_STRATEGY_CONDITIONAL_ACTION_CALL,
    PE_STRATEGY_CONDITIONAL_ACTION_BET,
    PE_STRATEGY_CONDITIONAL_ACTION_RAISE
} pe_strategy_conditional_action_kind_t;

/*
 * One bounded river query.
 *
 * `board` must contain exactly five cards and `dead` must not intersect it.
 * `hero_mask` and every opponent mask must contain `hand_card_count` cards
 * (2..6), avoid board/dead cards, and opponent masks must be unique.
 *
 * `opponent_reach_weights` are the declared pre-conditioning weights, in
 * caller units named by `weight_measure`. They are not normalized here.
 * `opponent_policy_probabilities` is action-major in the source order of
 * `response_action_descriptors`: element `source_action * combo_count + i`.
 * A present row must contain finite nonnegative probabilities summing to one
 * within 1e-6; the row is normalized by its sum. `policy_present` is optional;
 * NULL means every row is present. A missing row for a positive-weight combo
 * leaves response masses unknown rather than zero.
 *
 * `continuation_action_ev` uses the same action-major layout in the source
 * order of `continuation_action_descriptors`. It is the hero's conditional
 * continuation EV for that action against that opponent combo under the same
 * frozen policy, expressed in `ev_units`. `continuation_ev_present` and
 * `continuation_se_present` are optional layouts; NULL means present.
 * When `continuation_ev_estimated` is nonzero, standard errors are required
 * for complete uncertainty coverage. `hero_policy_probabilities`, when
 * supplied, are in source action order and enable local regret.
 *
 * `context` is required and must be a complete #455 context for this
 * heads-up river board. `payoff_provenance_hash` is a SHA-256 reference for
 * the supplied continuation EV source. The domain validates the reference
 * shape and preserves it; it cannot prove the caller hashed those inputs.
 */
typedef struct
{
    uint32_t version;
    mask_t board;
    mask_t dead;
    mask_t hero_mask;
    uint32_t hand_card_count;
    const pe_strategy_context_v1_t *context;
    const char *payoff_provenance_hash;
    const char *ev_units;
    const char *weight_measure;
    const char *const *response_action_descriptors;
    size_t response_action_count;
    const mask_t *opponent_masks;
    const double *opponent_reach_weights;
    size_t opponent_combo_count;
    const uint8_t *policy_present;
    const double *opponent_policy_probabilities;
    const char *const *continuation_action_descriptors;
    size_t continuation_action_count;
    const uint8_t *continuation_ev_present;
    const double *continuation_action_ev;
    uint8_t continuation_ev_estimated;
    const uint8_t *continuation_se_present;
    const double *continuation_action_se;
    const double *hero_policy_probabilities;
} pe_strategy_conditional_mass_request_t;

/*
 * Result of one query. Arrays indexed by response or continuation actions are
 * aligned with the canonical action vocabulary in `response_actions` and
 * `continuation_actions`. Unavailable numeric values stay zero and their
 * availability flag is zero; `classification` and `unknown_reasons` name the
 * reason. In `ZERO_COMPATIBLE_MASS`, conditional masses/EVs are unavailable
 * while structural counts and the pre-conditioning reference remain valid.
 */
typedef struct
{
    uint32_t version;
    pe_strategy_conditional_mass_status_t status;
    pe_strategy_conditional_mass_classification_t classification;
    uint32_t unknown_reasons;
    uint32_t ev_kind; /* PE_STRATEGY_EV_CONDITIONAL_ACTION */
    uint8_t continuation_ev_estimated;
    uint8_t response_data_available;
    uint8_t local_regret_available;
    uint8_t hero_card_count;
    mask_t board;
    mask_t dead;
    mask_t hero_mask;
    uint64_t hero_combo_id;
    uint8_t hero_cards[PE_STRATEGY_CONDITIONAL_MASS_MAX_HAND_CARDS];
    uint32_t hero_card_blocked_combos[
        PE_STRATEGY_CONDITIONAL_MASS_MAX_HAND_CARDS];
    pe_strategy_context_v1_t context;
    char payoff_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char ev_units[PE_STRATEGY_CONDITIONAL_MASS_TEXT_BYTES];
    char weight_measure[PE_STRATEGY_CONDITIONAL_MASS_TEXT_BYTES];
    pe_strategy_action_vocabulary_t response_actions;
    pe_strategy_action_vocabulary_t continuation_actions;
    pe_strategy_conditional_action_kind_t
        response_action_kinds[PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    pe_strategy_conditional_action_kind_t
        continuation_action_kinds[PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    uint32_t opponent_combo_count;
    uint32_t reference_combo_count;
    uint32_t compatible_combo_count;
    uint32_t blocked_reference_combo_count;
    uint32_t structural_blocker_flags;
    double preconditioning_mass;
    double reference_mass;
    double compatible_mass;
    double response_mass[PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    double response_probability[PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    double reference_response_mass[
        PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    double reference_response_probability[
        PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    double blocker_removed_response_mass[
        PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    double blocker_removed_response_probability[
        PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    double fold_mass;
    double check_mass;
    double call_mass;
    double raise_mass;
    double reference_fold_mass;
    double reference_check_mass;
    double reference_call_mass;
    double reference_raise_mass;
    double blocker_removed_fold_mass;
    double blocker_removed_check_mass;
    double blocker_removed_call_mass;
    double blocker_removed_raise_mass;
    double conditional_action_ev[PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    double conditional_action_se[PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    double unnormalized_counterfactual_value[
        PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    double reference_conditional_action_ev[
        PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    double blocker_removed_action_ev[
        PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    double reference_action_se[PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    uint8_t conditional_action_ev_available[
        PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    uint8_t conditional_action_se_available[
        PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    uint8_t reference_action_ev_available[
        PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    uint8_t blocker_removed_action_ev_available[
        PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    double hero_policy_probability[PE_STRATEGY_CONDITIONAL_MASS_MAX_ACTIONS];
    double policy_ev;
    double best_action_ev;
    uint32_t best_continuation_action;
    double local_regret;
} pe_strategy_conditional_mass_result_t;

/*
 * Evaluate one bounded river query.
 *
 * On invalid or unsupported input the output is zeroed, its status names the
 * rejection and the function returns that status. On success the status is
 * OK, even when the classification is ZERO_COMPATIBLE_MASS or UNKNOWN. In
 * those cases the result still records the structural blocker facts and the
 * pre-conditioning reference; it never invents missing policy, continuation
 * EV or uncertainty values.
 */
pe_strategy_conditional_mass_status_t pe_strategy_conditional_mass_evaluate_v1(
    const pe_strategy_conditional_mass_request_t *request,
    pe_strategy_conditional_mass_result_t *out_result);

/* Short stable reason text for a status code. */
const char *pe_strategy_conditional_mass_status_reason(
    pe_strategy_conditional_mass_status_t status);

/* Stable names for classifications, action kinds and unknown reason bits. */
const char *pe_strategy_conditional_mass_classification_name(
    pe_strategy_conditional_mass_classification_t classification);
const char *pe_strategy_conditional_action_kind_name(
    pe_strategy_conditional_action_kind_t kind);
const char *pe_strategy_conditional_mass_unknown_reason_name(uint32_t reason);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_STRATEGY_CONDITIONAL_MASS_H */
