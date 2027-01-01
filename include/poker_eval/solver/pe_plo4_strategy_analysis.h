/*
 * pe_plo4_strategy_analysis.h - bridge PLO4 profile batches to analysis rows
 *
 * This adapter preserves the concrete combo identities and the declared
 * context when a bounded PLO4 certification stream is consumed by a generic
 * strategy-analysis consumer. It performs no file I/O and contains no poker
 * payoff or traversal logic.
 */

#ifndef POKER_EVAL_PE_PLO4_STRATEGY_ANALYSIS_H
#define POKER_EVAL_PE_PLO4_STRATEGY_ANALYSIS_H

#include <poker_eval/solver/pe_plo4_certification.h>
#include <poker_eval/solver/pe_strategy_analysis.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_PLO4_STRATEGY_ANALYSIS_VERSION_1 1u

typedef int (*pe_plo4_strategy_analysis_consume_batch_v1_fn)(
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

typedef struct
{
    uint32_t version;
    /* Four exact contexts indexed by PE_PLO4_CERT_INFOSET_* keys. */
    const pe_strategy_context_v1_t *contexts;
    const char *hand_mapping_hash;
    const char *weight_provenance_hash;
    pe_strategy_ev_kind_v1_t ev_kind;
    const char *ev_provenance_hash;
    const char *uncertainty_provenance_hash;
    size_t max_batch_rows;
    pe_plo4_strategy_analysis_consume_batch_v1_fn consume;
    void *user;
} pe_plo4_strategy_analysis_options_v1_t;

/* Caller-owned state; initialize with pe_plo4_strategy_analysis_init_v1. */
typedef struct
{
    uint32_t version;
    pe_strategy_context_v1_t contexts[PE_PLO4_CERT_INFOSET_COUNT];
    char hand_mapping_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char weight_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char ev_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char uncertainty_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    pe_strategy_ev_kind_v1_t ev_kind;
    size_t max_batch_rows;
    uint64_t next_ordinal[PE_PLO4_CERT_INFOSET_COUNT];
    pe_plo4_strategy_analysis_consume_batch_v1_fn consume;
    void *user;
} pe_plo4_strategy_analysis_adapter_v1_t;

/* Copies and validates all configuration. Contexts and hashes remain stable
 * for the adapter lifetime; profile rows are checked against these contexts. */
int pe_plo4_strategy_analysis_init_v1(
    pe_plo4_strategy_analysis_adapter_v1_t *adapter,
    const pe_plo4_strategy_analysis_options_v1_t *options);

/* Compatible with pe_plo4_cert_strategy_rows_fn. Rows and derived arrays are
 * borrowed only during the downstream synchronous consume callback. */
int pe_plo4_strategy_analysis_on_rows_v1(
    const pe_plo4_cert_strategy_rows_v1_t *rows, void *adapter);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_PLO4_STRATEGY_ANALYSIS_H */
