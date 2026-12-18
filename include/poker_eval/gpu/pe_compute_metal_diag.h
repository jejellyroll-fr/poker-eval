/* pe_compute_metal_diag.h - Metal compute adapter diagnostics (issue #631). */

#ifndef POKER_EVAL_GPU_PE_COMPUTE_METAL_DIAG_H
#define POKER_EVAL_GPU_PE_COMPUTE_METAL_DIAG_H

#include <poker_eval/gpu/pe_regret_metal.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * Read-only diagnostics for a context created by pe_compute_metal_ops().
 * `self` must be the opaque pointer returned by create. Returns 0 on success,
 * -1 for NULL or non-Metal builds.
 */
int pe_compute_metal_diagnostics(void *self, pe_regret_metal_info_t *out_info,
                                 pe_regret_metal_metrics_t *out_metrics);

/* Reset cumulative counters while keeping compiled pipelines and cached
   persistent buffers intact. */
void pe_compute_metal_reset_diagnostics(void *self);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_GPU_PE_COMPUTE_METAL_DIAG_H */
