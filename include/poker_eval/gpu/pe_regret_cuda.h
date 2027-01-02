/* pe_regret_cuda.h - CUDA ragged strategy and regret-update adapter. */

#ifndef POKER_EVAL_GPU_PE_REGRET_CUDA_H
#define POKER_EVAL_GPU_PE_REGRET_CUDA_H

#include <poker_eval/solver/pe_compute.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct pe_regret_cuda_context_t pe_regret_cuda_context_t;

typedef struct
{
    size_t count;
    const uint32_t *slots;
    const float *regret_deltas;
    const float *average_deltas;
} pe_regret_cuda_update_batch_t;

pe_regret_cuda_context_t *pe_regret_cuda_create(void);
void pe_regret_cuda_destroy(pe_regret_cuda_context_t *ctx);
int pe_regret_cuda_strategy_batch(pe_regret_cuda_context_t *ctx,
                                  const pe_infoset_batch_t *in,
                                  pe_strategy_batch_t *out);
int pe_regret_cuda_apply_update_slots(
    pe_regret_cuda_context_t *ctx, float *regrets, float *averages,
    size_t value_count, const pe_regret_cuda_update_batch_t *batch);
int pe_regret_cuda_profile_enable(pe_regret_cuda_context_t *ctx);
int pe_regret_cuda_profile_read(pe_regret_cuda_context_t *ctx,
                                 pe_cuda_update_profile_t *out);
int pe_regret_cuda_residency_probe(size_t values, uint32_t iterations,
                                   pe_cuda_residency_probe_t *out);
int pe_regret_cuda_sync(pe_regret_cuda_context_t *ctx);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_GPU_PE_REGRET_CUDA_H */
