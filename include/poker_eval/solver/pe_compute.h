/*
 * pe_compute.h - Compute port and CPU-parallel adapter contract (PAR-03)
 */

#ifndef POKER_EVAL_PE_COMPUTE_H
#define POKER_EVAL_PE_COMPUTE_H

#include <poker_eval/solver/pe_batch.h>
#include <poker_eval/solver/pe_storage_port.h>
#include <poker_eval/solver/pe_capabilities.h>
#include <poker_eval/solver/pe_compute_simd.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_vector.h>
#include <poker_eval/core/enumdefs.h>

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct pe_compute_config_t
{
    int cpu_threads;
    int deterministic;
    size_t sample_batch_size;
    size_t terminal_batch_size;
    size_t update_batch_size;

    /* Optional storage target for apply_update_batch. A NULL pair keeps the
       adapter usable as a compute-only validator until the full solver loop
       injects its storage port. */
    const pe_storage_ops_t *storage;
    void *storage_self;

    /* Update semantics are part of the compute contract.  Keeping them here
       prevents a backend from silently treating CFR+, DCFR or a weighted
       average as vanilla CFR. Appending these fields preserves source
       compatibility for existing positional initializers. */
    pe_regret_mode_t regret_mode;
    pe_policy_mode_t policy_mode;
    pe_averaging_mode_t averaging_mode;
    double dcfr_alpha;
    double dcfr_beta;
    double dcfr_gamma;
    pe_dcfr_schedule_t dcfr_schedule;
    uint64_t dcfr_schedule_horizon;
    int averaging_delay;
    double exponential_lambda;
    pe_pcfr_schedule_t pcfr_schedule;
    uint64_t pcfr_schedule_horizon;
    double pdcfr_alpha;
    double pdcfr_gamma;
    uint64_t wop_warmup_iterations;
    uint64_t vad_warmup_iterations;
    pe_experimental_ablation_t experimental_ablation;

    /* Selectable SIMD kernel for dense CPU strategy/update/reduction work.
       PE_SIMD_KERNEL_AUTO keeps the widest supported kernel on this host;
       an explicit ISA is resolved before the adapter is created. */
    pe_simd_kernel_t simd_kernel;

    /* Metal only: 1 caches input/state buffers across dispatches, 0 allocates
       them per dispatch. Zero keeps the historical per-dispatch behaviour. */
    int metal_reuse_buffers;
} pe_compute_config_t;

/*
 * Ragged strategy batches. For infoset i, the owned span is
 * [offsets[i], offsets[i + 1]) in `regrets`/`strategies`; action_counts[i]
 * says how many entries in that span are live actions. The remaining entries
 * are padding owned by the caller and are cleared by strategy_batch().
 *
 * The layout is deliberately independent of storage IDs: a strategy kernel
 * only needs contiguous values and shape metadata. Update batches retain
 * infoset IDs because they are applied through the storage port.
 */
typedef struct pe_infoset_batch_t
{
    size_t count;
    const uint32_t *offsets;       /* count + 1 entries                    */
    const uint16_t *action_counts; /* count entries                        */
    const float *regrets;          /* offsets[count] entries               */
} pe_infoset_batch_t;

typedef struct pe_strategy_batch_t
{
    size_t count;
    size_t capacity;               /* number of float entries              */
    const uint32_t *offsets;       /* same ragged layout as the input       */
    float *strategies;
} pe_strategy_batch_t;

/* Shape metadata used to flatten a storage update into a GPU slot. `infosets`
 * need not be dense; the resolver performs a deterministic linear lookup. */
typedef struct pe_infoset_layout_t
{
    size_t count;
    const pe_infoset_id_t *infosets;
    const uint32_t *offsets;       /* count + 1 entries                    */
    const uint16_t *action_counts; /* count entries                        */
    const pe_combo_count_t *combo_counts;  /* count entries                        */
} pe_infoset_layout_t;

/**
 * Resolve one logical update to its flattened ragged slot.
 *
 * The search is linear: the layout need not be sorted or dense. A caller
 * resolving many updates against one layout should build its own index and
 * use pe_infoset_layout_slot_at, or the batch becomes quadratic.
 */
int pe_infoset_layout_resolve_slot(const pe_infoset_layout_t *layout,
                                   const pe_update_t *update,
                                   uint32_t *out_slot);

/**
 * The same resolution for a caller that already knows which entry the update
 * belongs to. Validates that `index` really is that entry, so a wrong index
 * is refused rather than silently addressing another infoset's span.
 */
int pe_infoset_layout_slot_at(const pe_infoset_layout_t *layout, size_t index,
                              const pe_update_t *update, uint32_t *out_slot);
typedef struct pe_showdown_job_t pe_showdown_job_t;

/*
 * Terminal evaluation is the first compute operation with a stable public
 * batch contract. Hold'em/stud/razz consume `cards`; Omaha consumes `hole` and
 * `board`. Card values are the standard 0..51 deck indices used by the GPU
 * batched evaluator. Unused pointers are ignored for the selected game.
 */
typedef struct pe_terminal_batch_t
{
    enum_game_t game;
    const uint8_t *cards;
    const uint8_t *hole;
    const uint8_t *board;
    size_t count;
} pe_terminal_batch_t;

typedef struct pe_value_batch_t
{
    uint32_t *values;
    size_t capacity;
    size_t count;
} pe_value_batch_t;

/* pe_ports.h forward-declares this tag; keep the typedef guarded so either
   header can be included first without a C99 typedef redefinition. */
#ifndef POKER_EVAL_PE_COMPUTE_OPS_T_DEFINED
typedef struct pe_compute_ops_t pe_compute_ops_t;
#define POKER_EVAL_PE_COMPUTE_OPS_T_DEFINED
#endif

struct pe_compute_ops_t
{
    const char *name;
    uint64_t (*capabilities)(void *self);
    int (*create)(void **self, const pe_compute_config_t *cfg);
    void (*destroy)(void *self);

    int (*strategy_batch)(void *self, const pe_infoset_batch_t *in,
                          pe_strategy_batch_t *out);
    int (*apply_update_batch)(void *self, const pe_update_batch_t *batch);
    int (*terminal_eval_batch)(void *self, const pe_terminal_batch_t *in,
                               pe_value_batch_t *out);
    int (*vector_showdown)(void *self, const pe_showdown_job_t *job,
                           pe_value_vec_t *out);
    int (*sync)(void *self);
};

/** The deterministic CPU-parallel adapter. */
const pe_compute_ops_t *pe_compute_cpu_par_ops(void);

/** The one-thread F64 reference adapter used as the backend parity oracle. */
const pe_compute_ops_t *pe_compute_cpu_ref_ops(void);

/** CUDA terminal evaluator; capability is gated until GPU-05 parity passes. */
const pe_compute_ops_t *pe_compute_cuda_ops(void);

/** Optional CUDA update telemetry. Times are CUDA stream elapsed milliseconds.
 * Byte counts cover requested device allocations and copies, excluding runtime overhead.
 */
typedef struct
{
    uint64_t updates;
    uint64_t host_to_device_bytes;
    uint64_t device_to_host_bytes;
    uint64_t peak_device_bytes;
    double host_to_device_ms;
    double kernel_ms;
    double device_to_host_ms;
} pe_cuda_update_profile_t;

/** Fixed dense-batch transfer experiment. Times are CUDA event milliseconds. */
typedef struct
{
    uint64_t host_to_device_bytes;
    uint64_t device_to_host_bytes;
    uint64_t peak_device_bytes;
    double host_to_device_ms;
    double kernel_ms;
    double device_to_host_ms;
    double max_reference_error;
} pe_cuda_residency_mode_t;

typedef struct
{
    pe_cuda_residency_mode_t per_call;
    pe_cuda_residency_mode_t resident;
} pe_cuda_residency_probe_t;

/** Compare per-call copies with device-resident values using the same update kernel. */
int pe_compute_cuda_residency_probe(size_t values, uint32_t iterations,
                                    pe_cuda_residency_probe_t *out);

/** Enable profiling on a context created by pe_compute_cuda_ops(). */
int pe_compute_cuda_profile_enable(void *context);
/** Read cumulative metrics; fails if profiling was unavailable or failed. */
int pe_compute_cuda_profile_read(void *context, pe_cuda_update_profile_t *out);

/**
 * Check whether the CUDA update adapter supports these solver semantics.
 * This checks configuration only. Device availability and parity gates are
 * resolved separately when creating or selecting the backend.
 */
int pe_compute_cuda_support(const pe_compute_config_t *config,
                            char *reason, size_t reason_size);

/** OpenCL terminal evaluator; capability is gated until GPU-05 parity passes. */
const pe_compute_ops_t *pe_compute_opencl_ops(void);

/** HIP/ROCm adapter. Shares its kernels with CUDA; same parity gate. */
const pe_compute_ops_t *pe_compute_hip_ops(void);

/** Metal adapter for Apple GPUs. Unified memory, same parity gate. */
const pe_compute_ops_t *pe_compute_metal_ops(void);

/*
 * Metal mode support check. Writes a short reason into `reason` (when
 * non-NULL and reason_size > 0) and returns 1 when the configuration can be
 * served in this build, 0 for an unsupported mode. The Metal kernels implement
 * regret matching only; exponential policy and advanced regret/averaging modes
 * are refused explicitly rather than approximated.
 */
int pe_compute_metal_support(const pe_compute_config_t *config,
                             char *reason, size_t reason_size);

/* Declared Metal precision: F32 strategy/update storage and arithmetic. */
const char *pe_compute_metal_precision(void);

/* Metal shading language has no native FP64 support; always returns 0. */
int pe_compute_metal_native_fp64_supported(void);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_COMPUTE_H */
