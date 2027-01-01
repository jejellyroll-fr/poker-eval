/*
 * pe_persist.h - Backend-independent solver checkpoints (API-04)
 */

#ifndef POKER_EVAL_PE_PERSIST_H
#define POKER_EVAL_PE_PERSIST_H

#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_storage_port.h>

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/** File target for a checkpoint adapter. The path is borrowed. */
struct pe_persist_target_t {
    const char *path;
    uint64_t game_hash;
    uint64_t tree_hash;
    /* Issue #256: sampler state the solver carries across a checkpoint (the
       adaptive-variance policy's learned budgets), as opaque bytes.
       pe_solver_save fills these; callers leave them zero. */
    const void *sampler_state;
    size_t sampler_state_size;
    /* Solver-owned reach mode. Zero denotes the historical unit mode. */
    uint32_t weighted_priors;
};

/** File source for a checkpoint adapter. The path is borrowed. */
struct pe_persist_source_t {
    const char *path;
    uint64_t game_hash;
    uint64_t tree_hash;
    /* Issue #256: where the adapter returns the sampler-state bytes, if the
       checkpoint has any and they fit. pe_solver_load fills these; callers
       leave them zero, and the bytes are then skipped. */
    void *sampler_state;
    size_t sampler_state_capacity;
    size_t *sampler_state_size;
    /* Expected reach mode, checked before restoring storage. */
    uint32_t weighted_priors;
};

#ifndef POKER_EVAL_PE_PERSIST_OPS_T_DEFINED
typedef struct pe_persist_ops_t pe_persist_ops_t;
#define POKER_EVAL_PE_PERSIST_OPS_T_DEFINED
#endif

/**
 * Persistence adapter contract. The storage pair is the live solver state;
 * adapters must not retain it after the call returns.
 */
struct pe_persist_ops_t {
    const char *name;
    int (*save)(void *self, const pe_persist_target_t *target,
                const pe_solver_config_t *config,
                const pe_storage_ops_t *storage, void *storage_self,
                uint64_t iteration);
    int (*load)(void *self, const pe_persist_source_t *source,
                const pe_solver_config_t *config,
                const pe_storage_ops_t *storage, void *storage_self,
                uint64_t *out_iteration);
};

/** The portable checkpoint adapter at the current format version. */
const pe_persist_ops_t *pe_persist_checkpoint_ops(void);

/**
 * The same adapter at an explicit format version, for compatibility testing
 * and migration diagnostics. Version 2 writes the pre-widening flat layout:
 * 16-bit combo counts and no sampler-state section, and it refuses an infoset
 * wider than UINT16_MAX rather than truncating it. The current version writes
 * 32-bit combo counts. The current version also persists adaptive precision
 * state. Readers accept versions 2 through the current version; this selector
 * exposes version 2 and the current writer. Other versions return NULL.
 * The returned table is static.
 */
const pe_persist_ops_t *pe_persist_checkpoint_ops_versioned(uint32_t version);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_PERSIST_H */
