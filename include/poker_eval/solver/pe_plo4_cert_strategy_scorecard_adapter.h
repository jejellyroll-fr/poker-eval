/*
 * pe_plo4_cert_strategy_scorecard_adapter.h - resolve complete scorecards in
 * the original bounded PLO4 certification game.
 */
#ifndef POKER_EVAL_PE_PLO4_CERT_STRATEGY_SCORECARD_ADAPTER_H
#define POKER_EVAL_PE_PLO4_CERT_STRATEGY_SCORECARD_ADAPTER_H

#include <poker_eval/solver/pe_plo4_certification.h>
#include <poker_eval/solver/pe_strategy_scorecard.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_PLO4_CERT_STRATEGY_SCORECARD_ADAPTER_VERSION_1 1u

/* Caller-owned adapter. Scorecards are copied at initialization. The source
 * game ranges are borrowed through the PLO4 spec for the synchronous
 * evaluation. Every reachable combo must resolve in its exact context; an
 * abstention or unsupported feature causes certification to fail closed. */
typedef struct pe_plo4_cert_strategy_scorecard_adapter_v1_t {
    uint32_t version;
    pe_plo4_cert_spec_t spec;
    pe_hf_board_t board_features;
    pe_strategy_scorecard_v1_t scorecards[PE_PLO4_CERT_INFOSET_COUNT];
} pe_plo4_cert_strategy_scorecard_adapter_v1_t;

pe_strategy_rule_status_v1_t
pe_plo4_cert_strategy_scorecard_adapter_init_v1(
    pe_plo4_cert_strategy_scorecard_adapter_v1_t *out_adapter,
    const pe_plo4_cert_spec_t *source_spec,
    const pe_strategy_scorecard_v1_t
        scorecards[PE_PLO4_CERT_INFOSET_COUNT]);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_PLO4_CERT_STRATEGY_SCORECARD_ADAPTER_H */
