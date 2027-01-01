/* pe_regret_metal.h - Metal ragged strategy and regret-update adapter. */

#ifndef POKER_EVAL_GPU_PE_REGRET_Metal_H
#define POKER_EVAL_GPU_PE_REGRET_Metal_H

#include <poker_eval/solver/pe_compute.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct pe_regret_metal_context_t pe_regret_metal_context_t;

typedef struct
{
    size_t count;
    const uint32_t *slots;
    const float *regret_deltas;
    const float *average_deltas;
} pe_regret_metal_update_batch_t;

/* Fused CFR+/DCFR update parameters applied on device per slot.  The batch
   contract requires unique slots: the device kernel performs a non-atomic
   read-modify-write for regret discounting/clamping and average scaling.  A
   caller with duplicate slots must reduce them first (the compute adapter
   does this, or falls back to the effective-add kernel). */
typedef struct
{
    int clip_negative;       /* CFR+: clamp regret at zero after adding delta */
    int discount_mode;       /* 1 = DCFR asymmetric regret discounting           */
    float discount_positive; /* t^alpha/(t^alpha+1)                              */
    float discount_negative; /* t^beta/(t^beta+1)                                */
    float average_scale;     /* per-batch average-strategy weight                */
} pe_regret_metal_cfr_params_t;

/* Device facts and declared precision.  Metal storage and arithmetic are
   F32; this header does not advertise native FP64. */
typedef struct
{
    char name[128];
    char os_version[128];
    int unified_memory;
    int storage_precision_bits;
    int arithmetic_precision_bits;
    int native_fp64_supported;
    double compilation_seconds;
    size_t page_size;
} pe_regret_metal_info_t;

/* Cumulative context metrics.  Mapped no-copy buffers point at caller pages
   and are counted only in mapped_bytes, never again in owned_buffer_bytes or
   unique_resident_bytes.  owned buffers are allocations owned by the context
   (persistent caches in reuse mode, or transient allocations in copy mode). */
typedef struct
{
    double compilation_seconds;
    uint64_t dispatches;
    uint64_t synchronizations;
    uint64_t sync_calls;
    uint64_t failed_dispatches;
    uint64_t fallback_dispatches;
    double setup_seconds;
    double dispatch_seconds;
    double writeback_seconds;
    double sync_seconds;
    uint64_t host_to_device_bytes;
    uint64_t device_to_host_bytes;
    uint64_t mapped_bytes;
    uint64_t owned_buffer_bytes;
    uint64_t peak_owned_buffer_bytes;
    uint64_t peak_transient_buffer_bytes;
    uint64_t peak_transient_mapped_bytes;
    uint64_t unique_resident_bytes;
} pe_regret_metal_metrics_t;

typedef struct
{
    int reuse_buffers; /* 1 = cache Metal input/state buffers across calls */
} pe_regret_metal_options_t;

pe_regret_metal_context_t *pe_regret_metal_create(void);
pe_regret_metal_context_t *pe_regret_metal_create_with_options(
    const pe_regret_metal_options_t *options);
void pe_regret_metal_destroy(pe_regret_metal_context_t *ctx);
void pe_regret_metal_get_info(const pe_regret_metal_context_t *ctx,
                              pe_regret_metal_info_t *out_info);
void pe_regret_metal_get_metrics(const pe_regret_metal_context_t *ctx,
                                 pe_regret_metal_metrics_t *out_metrics);
void pe_regret_metal_reset_metrics(pe_regret_metal_context_t *ctx);
void pe_regret_metal_record_fallback(pe_regret_metal_context_t *ctx);
int pe_regret_metal_strategy_batch(pe_regret_metal_context_t *ctx,
                                  const pe_infoset_batch_t *in,
                                  pe_strategy_batch_t *out);
int pe_regret_metal_apply_update_slots(
    pe_regret_metal_context_t *ctx, float *regrets, float *averages,
    size_t value_count, const pe_regret_metal_update_batch_t *batch);
int pe_regret_metal_apply_cfr_updates(
    pe_regret_metal_context_t *ctx, float *regrets, float *averages,
    size_t value_count, const pe_regret_metal_update_batch_t *batch,
    const pe_regret_metal_cfr_params_t *params);
int pe_regret_metal_sync(pe_regret_metal_context_t *ctx);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_GPU_PE_REGRET_Metal_H */
