/*
 * pe_plo4_strategy_rules_analysis.h - bounded PLO4 profile to rule evaluation
 *
 * This adapter evaluates materialized heuristic rules against the same
 * streamed, concrete-combo PLO4 profile used by strategy analysis. It owns no
 * solver traversal, payoff, file I/O, or report serialization.
 */
#ifndef POKER_EVAL_PE_PLO4_STRATEGY_RULES_ANALYSIS_H
#define POKER_EVAL_PE_PLO4_STRATEGY_RULES_ANALYSIS_H

#include <poker_eval/solver/pe_plo4_strategy_analysis.h>
#include <poker_eval/solver/pe_strategy_rules.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_PLO4_STRATEGY_RULES_ANALYSIS_VERSION_1 1u

typedef struct pe_plo4_strategy_rules_analysis_options_v1_t {
    uint32_t version;
    /* Complete rule sets indexed by PE_PLO4_CERT_INFOSET_* keys. */
    const pe_strategy_rule_result_v1_t *rules[PE_PLO4_CERT_INFOSET_COUNT];
    /* Exact profile row counts expected for each context. */
    uint64_t rows_expected[PE_PLO4_CERT_INFOSET_COUNT];
} pe_plo4_strategy_rules_analysis_options_v1_t;

/** Caller-owned, bounded accumulator for four independently scoped contexts. */
typedef struct pe_plo4_strategy_rules_analysis_adapter_v1_t {
    uint32_t version;
    uint32_t provenance_bound;
    char hand_mapping_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char weight_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char uncertainty_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    const pe_strategy_rule_result_v1_t *rules[PE_PLO4_CERT_INFOSET_COUNT];
    uint64_t rows_expected[PE_PLO4_CERT_INFOSET_COUNT];
    uint64_t next_ordinal[PE_PLO4_CERT_INFOSET_COUNT];
    double covered_tv_reach_weighted_sum[PE_PLO4_CERT_INFOSET_COUNT];
    pe_strategy_rule_evaluation_v1_t evaluations[PE_PLO4_CERT_INFOSET_COUNT];
} pe_plo4_strategy_rules_analysis_adapter_v1_t;

/* Copies and validates all rule references and expected row counts. Rule
 * results and their candidate storage must remain stable for the adapter life. */
pe_strategy_rule_status_v1_t pe_plo4_strategy_rules_analysis_init_v1(
    pe_plo4_strategy_rules_analysis_adapter_v1_t *adapter,
    const pe_plo4_strategy_rules_analysis_options_v1_t *options);

/* Compatible with pe_plo4_strategy_analysis_consume_batch_v1_fn. Rows are
 * borrowed only for this call. The evaluator counts rule abstentions as
 * uncovered and reports local conditional-EV regret, not global BR quality. */
int pe_plo4_strategy_rules_analysis_on_batch_v1(
    void *user, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions,
    pe_strategy_hand_mapping_v1_t hand_mapping,
    pe_strategy_weight_kind_v1_t weight_kind,
    pe_strategy_ev_kind_v1_t ev_kind,
    const char *hand_mapping_hash,
    const char *weight_provenance_hash,
    const char *ev_provenance_hash,
    const char *uncertainty_provenance_hash,
    const pe_strategy_analysis_row_v1_t *rows, size_t row_count);

/* Returns complete independent rule evaluations only when every expected
 * profile row in all four contexts has been consumed. */
pe_strategy_rule_status_v1_t pe_plo4_strategy_rules_analysis_finish_v1(
    const pe_plo4_strategy_rules_analysis_adapter_v1_t *adapter,
    pe_strategy_rule_evaluation_v1_t out_evaluations[
        PE_PLO4_CERT_INFOSET_COUNT]);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_PLO4_STRATEGY_RULES_ANALYSIS_H */
