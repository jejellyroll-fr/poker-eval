#ifndef PE_TRAINER_EV_EVIDENCE_H
#define PE_TRAINER_EV_EVIDENCE_H

#include <poker_eval/solver/pe_strategy_analysis.h>

#include <stddef.h>
#include <stdint.h>

#define PE_TRAINER_EV_UNITS_BYTES 16u

typedef struct pe_trainer_ev_evidence_row_t {
    uint64_t infoset_key;
    char decision_context_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char frozen_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char legal_actions_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    uint32_t action_count;
    char (*action_descriptors)[PE_STRATEGY_ACTION_DESCRIPTOR_BYTES];
    double *action_ev;
    double *action_ev_standard_error;
    int has_standard_errors;
} pe_trainer_ev_evidence_row_t;

typedef struct pe_trainer_ev_evidence_t {
    /* v1 compatibility field; populated only for native solution evidence. */
    char solution_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char source_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char source_kind[24];
    char ev_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char units[PE_TRAINER_EV_UNITS_BYTES];
    uint32_t schema_version;
    int ev_source_digest_verified;
    double ev_tolerance;
    double uncertainty_multiplier;
    size_t row_count;
    pe_trainer_ev_evidence_row_t *rows;
} pe_trainer_ev_evidence_t;

/* Load strict v1 native-solution or v2 typed-source TSV evidence. */
int pe_trainer_ev_evidence_load(const char *path, const char *source_path,
                               const char *ev_source_path,
                               pe_trainer_ev_evidence_t *out);
void pe_trainer_ev_evidence_destroy(pe_trainer_ev_evidence_t *evidence);
const pe_trainer_ev_evidence_row_t *pe_trainer_ev_evidence_find(
    const pe_trainer_ev_evidence_t *evidence, uint64_t infoset_key);

#endif
