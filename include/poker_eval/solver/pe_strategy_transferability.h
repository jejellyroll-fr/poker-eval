/*
 * Consumer-neutral transfer metrics for explicitly mapped preflop policies.
 * The domain accepts frozen context/action/policy values; file and solver
 * adapters remain outside this API.
 */
#ifndef POKER_EVAL_PE_STRATEGY_TRANSFERABILITY_H
#define POKER_EVAL_PE_STRATEGY_TRANSFERABILITY_H

#include <poker_eval/solver/pe_strategy_analysis.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_STRATEGY_TRANSFER_VERSION_1 1u

typedef enum pe_strategy_transfer_status_v1_t {
    PE_STRATEGY_TRANSFER_OK = 0,
    PE_STRATEGY_TRANSFER_ERR_INVALID_INPUT,
    PE_STRATEGY_TRANSFER_ERR_CONTEXT,
    PE_STRATEGY_TRANSFER_ERR_ACTION_MAPPING,
    PE_STRATEGY_TRANSFER_NOT_TRANSFERABLE
} pe_strategy_transfer_status_v1_t;

typedef struct pe_strategy_transfer_input_v1_t {
    uint32_t version;
    uint32_t source_limper_count;
    uint32_t target_limper_count;
    const pe_strategy_context_v1_t *source_context;
    const pe_strategy_context_v1_t *target_context;
    const char *const *source_action_descriptors;
    size_t source_action_count;
    const char *const *target_action_descriptors;
    size_t target_action_count;
    const double *source_policy;
    const double *target_native_policy;
    /* One explicit target index per source action; -1 means unmapped. A
       validated many-to-one mapping sums the source probabilities. */
    const int16_t *source_to_target_action;
    /* Required proof hash when contexts/actions are mapped rather than exact. */
    const char *validated_mapping_hash;
    /* Conditional action EVs in target action order; NULL means unavailable. */
    const double *target_conditional_action_ev;
    /* Optional standard errors in the same target action order. */
    const double *target_action_ev_standard_error;
    double uncertainty_multiplier;
} pe_strategy_transfer_input_v1_t;

typedef struct pe_strategy_transfer_result_v1_t {
    uint32_t source_limper_count;
    uint32_t target_limper_count;
    uint32_t target_action_count;
    uint8_t ev_available;
    uint8_t uncertainty_available;
    double source_raise_frequency;
    double source_continue_frequency;
    double transferred_raise_frequency;
    double transferred_continue_frequency;
    double target_native_raise_frequency;
    double target_native_continue_frequency;
    double transferred_target_value;
    double target_native_value;
    double target_native_minus_transferred_value;
    double transferred_best_action_regret;
    double transfer_value_uncertainty;
    double native_minus_transferred_uncertainty;
    double transferred_best_action_regret_upper_bound;
} pe_strategy_transfer_result_v1_t;

/*
 * Assess RFI policy transfer into a target with zero, one, or two limpers.
 * It reports only local frequencies and conditional-EV deltas for this
 * decision context; it does not certify a complete strategy or game.
 */
pe_strategy_transfer_status_v1_t pe_strategy_transfer_assess_v1(
    const pe_strategy_transfer_input_v1_t *input,
    pe_strategy_transfer_result_v1_t *out_result);

#ifdef __cplusplus
}
#endif

#endif
