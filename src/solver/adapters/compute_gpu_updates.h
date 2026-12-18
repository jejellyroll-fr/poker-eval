/* Shared host-side preparation for GPU-06 regret updates. */

#ifndef POKER_EVAL_COMPUTE_GPU_UPDATES_H
#define POKER_EVAL_COMPUTE_GPU_UPDATES_H

#include <poker_eval/solver/pe_compute.h>

#include <stddef.h>
#include <stdint.h>

typedef struct
{
    pe_infoset_id_t id;
    uint16_t actions;
    pe_combo_count_t combos;
    size_t length;
    double *regrets;
    double *averages;
} pe_gpu_update_group_t;

typedef struct
{
    pe_gpu_update_group_t *groups;
    size_t group_count;
    size_t total_slots;

    pe_infoset_layout_t layout;
    pe_infoset_id_t *infosets;
    uint32_t *offsets;
    uint16_t *action_counts;
    pe_combo_count_t *combo_counts;

    float *regrets;
    float *averages;
    size_t count;
    uint32_t *slots;
    float *regret_deltas;
    float *average_deltas;
} pe_gpu_update_pack_t;

typedef struct
{
    int clip_negative;
    int discount_mode;
    float discount_positive;
    float discount_negative;
    float average_scale;
} pe_gpu_update_cfr_params_t;

int pe_gpu_update_pack_build(const pe_compute_config_t *config,
                             const pe_update_batch_t *batch,
                             pe_gpu_update_pack_t *out);

/*
 * Build the raw per-slot deltas for a device-side fused update kernel.
 * Returns 0 on success, 1 when the batch contains duplicate slots (caller must
 * fall back to the effective-add path), and -1 for an unsupported mode or
 * invalid input. Only regret matching with vanilla/CFR+/DCFR regret modes and
 * uniform/linear/quadratic/power/delayed-linear averaging are accepted; the
 * resolved discount and average-scale factors are returned in *out_params.
 */
int pe_gpu_update_pack_build_raw(const pe_compute_config_t *config,
                                 const pe_update_batch_t *batch,
                                 pe_gpu_update_pack_t *out,
                                 pe_gpu_update_cfr_params_t *out_params,
                                 int *out_duplicate);
int pe_gpu_update_pack_commit(pe_gpu_update_pack_t *pack);
void pe_gpu_update_pack_destroy(pe_gpu_update_pack_t *pack);

#endif /* POKER_EVAL_COMPUTE_GPU_UPDATES_H */
