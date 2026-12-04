/*
 * pe_strategy_rules_vector_adapter.h - materialize rule policies for vector games
 */
#ifndef POKER_EVAL_PE_STRATEGY_RULES_VECTOR_ADAPTER_H
#define POKER_EVAL_PE_STRATEGY_RULES_VECTOR_ADAPTER_H

#include <stddef.h>

#include <poker_eval/solver/pe_strategy_rules.h>
#include <poker_eval/solver/pe_traversal.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_STRATEGY_RULE_VECTOR_ADAPTER_VERSION_1 1u
#define PE_STRATEGY_RULE_VECTOR_ADAPTER_VERSION_2 2u

/* Translate one game state/combo to its exact frozen decision context and
 * concrete hand features. This mapping belongs to the game adapter. */
typedef int (*pe_strategy_rule_vector_row_v1_fn)(
    const void *state, uint64_t infoset_key, pe_combo_id_t combo,
    pe_strategy_context_v1_t *out_context,
    pe_hand_features_t *out_features, void *user_data);

/* Return the frozen source policy for one state/combo, in the action order
 * declared by that context. Required only for SOURCE_POLICY fallback. */
typedef int (*pe_strategy_rule_vector_source_policy_v1_fn)(
    const void *state, uint64_t infoset_key, pe_combo_id_t combo,
    uint32_t action_count, double *out_action_probabilities,
    void *user_data);

/* Caller-owned adapter. It and its rules/callback data must outlive every
 * evaluation using `game`. Do not modify it while an evaluation is running. */
typedef struct pe_strategy_rule_vector_adapter_v1_t {
    uint32_t version;
    const pe_vector_game_t *source_game;
    const pe_strategy_rule_result_v1_t *rules;
    pe_strategy_rule_fallback_v1_t fallback;
    pe_strategy_rule_vector_row_v1_fn row;
    pe_strategy_rule_vector_source_policy_v1_fn source_policy;
    void *user_data;
    pe_vector_game_t game;
} pe_strategy_rule_vector_adapter_v1_t;

/* Version 2 materializes one rule set per exact decision context. `rule_sets`
 * must be strictly sorted by each context's decision_context_hash. The first
 * fields intentionally match v1 so both versions share the same borrowed
 * game callbacks; keep this prefix stable. `rule_sets` and every pointed-to
 * result remain caller-owned for the adapter's lifetime. */
typedef struct pe_strategy_rule_vector_adapter_v2_t {
    uint32_t version;
    const pe_vector_game_t *source_game;
    const pe_strategy_rule_result_v1_t *rules; /* unused; reserved v1 prefix */
    pe_strategy_rule_fallback_v1_t fallback;
    pe_strategy_rule_vector_row_v1_fn row;
    pe_strategy_rule_vector_source_policy_v1_fn source_policy;
    void *user_data;
    pe_vector_game_t game;
    const pe_strategy_rule_result_v1_t *const *rule_sets;
    size_t rule_set_count;
} pe_strategy_rule_vector_adapter_v2_t;

/* Build a borrowed vector-game view that forwards the original game's rules,
 * chance, payoff, blocker and prior callbacks while replacing only strategy
 * lookup with exact-context rule resolution. A callback error or unresolved
 * row aborts evaluation; pe_exploitability_vector then publishes no partial
 * certificate. */
pe_strategy_rule_status_v1_t pe_strategy_rules_vector_adapter_init_v1(
    pe_strategy_rule_vector_adapter_v1_t *out_adapter,
    const pe_vector_game_t *source_game,
    const pe_strategy_rule_result_v1_t *rules,
    pe_strategy_rule_fallback_v1_t fallback,
    pe_strategy_rule_vector_row_v1_fn row,
    pe_strategy_rule_vector_source_policy_v1_fn source_policy,
    void *user_data);

/* Build a full-profile adapter from distinct, complete rule results. Each
 * row is routed to the single result whose context exactly matches it. Rows
 * with no matching context use SOURCE_POLICY fallback or fail closed with
 * ABSTAIN. Duplicate contexts and malformed results are rejected up front. */
pe_strategy_rule_status_v1_t pe_strategy_rules_vector_adapter_init_v2(
    pe_strategy_rule_vector_adapter_v2_t *out_adapter,
    const pe_vector_game_t *source_game,
    const pe_strategy_rule_result_v1_t *const *rule_sets,
    size_t rule_set_count,
    pe_strategy_rule_fallback_v1_t fallback,
    pe_strategy_rule_vector_row_v1_fn row,
    pe_strategy_rule_vector_source_policy_v1_fn source_policy,
    void *user_data);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_STRATEGY_RULES_VECTOR_ADAPTER_H */
