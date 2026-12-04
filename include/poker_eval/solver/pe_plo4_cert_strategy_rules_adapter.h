/*
 * pe_plo4_cert_strategy_rules_adapter.h - resolve strategy rules in the
 * original bounded PLO4 certification game.
 */
#ifndef POKER_EVAL_PE_PLO4_CERT_STRATEGY_RULES_ADAPTER_H
#define POKER_EVAL_PE_PLO4_CERT_STRATEGY_RULES_ADAPTER_H

#include <poker_eval/solver/pe_plo4_certification.h>
#include <poker_eval/solver/pe_strategy_rules.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_PLO4_CERT_STRATEGY_RULES_ADAPTER_VERSION_1 1u

/* The feature mapping belongs to the game adapter. It receives the exact
 * frozen context selected for this information set and a declared concrete
 * four-card hand. */
typedef int (*pe_plo4_cert_rule_features_v1_fn)(
    uint16_t infoset_key, pe_combo_id_t combo, mask_t hand, mask_t board,
    const pe_strategy_context_v1_t *context,
    pe_hand_features_t *out_features, void *user_data);

/* Caller-owned adapter. The four complete rule results and their candidate
 * arrays, ranges, and callback data must outlive evaluations using `spec`.
 * The original PLO4 game, ranges, chance, and payoff stay in the certifier;
 * this adapter replaces only its fixed-strategy lookup. */
typedef struct pe_plo4_cert_strategy_rules_adapter_v1_t {
    uint32_t version;
    pe_plo4_cert_spec_t spec;
    pe_plo4_cert_strategy_fn source_strategy;
    void *source_strategy_user;
    pe_strategy_rule_result_v1_t rules[PE_PLO4_CERT_INFOSET_COUNT];
    pe_plo4_cert_rule_features_v1_fn features;
    pe_strategy_rule_fallback_v1_t fallback;
    size_t max_fallback_policy_bytes;
    void *user_data;
} pe_plo4_cert_strategy_rules_adapter_v1_t;

/* Build a borrowed PLO4 specification whose policy resolves a complete rule
 * result for each of the four exact decision contexts. SOURCE_POLICY fallback
 * calls the frozen source policy from `source_spec`; ABSTAIN fails closed on
 * any unresolved declared combo. Synthetic width-padding combos are
 * unreachable and receive an internal uniform row solely to satisfy the
 * certifier's rectangular strategy callback contract. The source fallback
 * requires `max_fallback_policy_bytes` to fit two action-major vectors across
 * the wider declared range; ABSTAIN may pass zero. */
pe_strategy_rule_status_v1_t pe_plo4_cert_strategy_rules_adapter_init_v1(
    pe_plo4_cert_strategy_rules_adapter_v1_t *out_adapter,
    const pe_plo4_cert_spec_t *source_spec,
    const pe_strategy_rule_result_v1_t rules[PE_PLO4_CERT_INFOSET_COUNT],
    pe_strategy_rule_fallback_v1_t fallback,
    size_t max_fallback_policy_bytes,
    pe_plo4_cert_rule_features_v1_fn features, void *user_data);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_PLO4_CERT_STRATEGY_RULES_ADAPTER_H */
