/*
 * compute_metal.c - Metal compute adapter for Apple GPUs (GPU-03)
 *
 * The public port is always compiled. The device implementation is linked only
 * on Apple platforms with the Metal framework, so every other build is
 * unaffected.
 *
 * All the Objective-C lives in src/gpu/metal/pe_regret_metal.m behind a C ABI;
 * nothing here knows what a MTLDevice is. There is no Metal terminal
 * evaluator yet -- the batched evaluator is CUDA/OpenCL only -- so this
 * adapter advertises the regret capability alone and refuses terminal batches
 * rather than pretending to serve them.
 */

#include <poker_eval/solver/pe_compute.h>
#include <poker_eval/solver/pe_solver_plan.h>
#include "compute_gpu_updates.h"

#include <stdio.h>
#include <stdlib.h>

#include <poker_eval/gpu/pe_compute_metal_diag.h>

#if defined(PE_COMPUTE_METAL_AVAILABLE)
#include <poker_eval/gpu/pe_regret_metal.h>
#endif

typedef struct
{
#if defined(PE_COMPUTE_METAL_AVAILABLE)
    pe_regret_metal_context_t *regret_context;
#endif
    pe_compute_config_t config;
    size_t max_batch_size;
} pe_compute_metal_t;

static void metal_set_reason(char *reason, size_t reason_size,
                             const char *text)
{
    if (reason == NULL || reason_size == 0u)
        return;
    snprintf(reason, reason_size, "%s", text == NULL ? "" : text);
}

int pe_compute_metal_support(const pe_compute_config_t *config,
                             char *reason, size_t reason_size)
{
    if (reason != NULL && reason_size != 0u)
        reason[0] = '\0';
    if (config == NULL)
    {
        metal_set_reason(reason, reason_size, "configuration is NULL");
        return 0;
    }
    if (config->policy_mode != PE_POLICY_REGRET_MATCHING)
    {
        char message[160];
        snprintf(message, sizeof(message),
                 "policy mode %s is unsupported by Metal (regret matching only)",
                 pe_policy_name(config->policy_mode));
        metal_set_reason(reason, reason_size, message);
        return 0;
    }
    if (config->regret_mode != PE_REGRET_VANILLA &&
        config->regret_mode != PE_REGRET_PLUS &&
        config->regret_mode != PE_REGRET_DCFR)
    {
        char message[160];
        snprintf(message, sizeof(message),
                 "regret mode %s is unsupported by Metal",
                 pe_regret_name(config->regret_mode));
        metal_set_reason(reason, reason_size, message);
        return 0;
    }
    switch (config->averaging_mode)
    {
    case PE_AVG_UNIFORM:
    case PE_AVG_LINEAR:
    case PE_AVG_QUADRATIC:
    case PE_AVG_POWER:
    case PE_AVG_DELAYED_LINEAR:
        break;
    case PE_AVG_IMPORTANCE:
    case PE_AVG_COUNT:
    default: {
        char message[160];
        snprintf(message, sizeof(message),
                 "averaging mode %s is unsupported by Metal",
                 pe_averaging_name(config->averaging_mode));
        metal_set_reason(reason, reason_size, message);
        return 0;
    }
    }
    return 1;
}

const char *pe_compute_metal_precision(void)
{
    return "f32-strategy+f32-updates";
}

int pe_compute_metal_native_fp64_supported(void)
{
    return 0;
}

static uint64_t compute_metal_capabilities(void *self)
{
    uint64_t caps = 0u;
    (void)self;
#if defined(PE_COMPUTE_METAL_AVAILABLE)
    /* No Metal terminal evaluator exists yet, so PE_CAP_GPU_TERMINAL_EVAL is
       deliberately absent: the resolver must not route terminal batches here
       and then discover the refusal at run time. */
    if (pe_gpu_regret_update_gate_is_open())
        caps |= PE_CAP_GPU_REGRET_UPDATE;
#endif
    return caps;
}

static int compute_metal_create(void **self, const pe_compute_config_t *cfg)
{
    if (self == NULL || cfg == NULL)
        return -1;
    *self = NULL;
    if (!pe_compute_metal_support(cfg, NULL, 0u))
        return -1;

#if !defined(PE_COMPUTE_METAL_AVAILABLE)
    return -1;
#else
    pe_compute_metal_t *backend;
    pe_regret_metal_options_t options;

    backend = (pe_compute_metal_t *)calloc(1u, sizeof(*backend));
    if (backend == NULL)
        return -1;
    backend->config = *cfg;
    options.reuse_buffers = cfg->metal_reuse_buffers != 0 ? 1 : 0;
    backend->regret_context = pe_regret_metal_create_with_options(&options);
    if (backend->regret_context == NULL) {
        free(backend);
        return -1;
    }
    backend->max_batch_size = cfg->terminal_batch_size;
    *self = backend;
    return 0;
#endif
}

static void compute_metal_destroy(void *self)
{
    pe_compute_metal_t *backend = (pe_compute_metal_t *)self;

#if defined(PE_COMPUTE_METAL_AVAILABLE)
    if (backend != NULL)
        pe_regret_metal_destroy(backend->regret_context);
#endif
    free(backend);
}

static int compute_metal_strategy_batch(void *self, const pe_infoset_batch_t *in,
                                       pe_strategy_batch_t *out)
{
#if defined(PE_COMPUTE_METAL_AVAILABLE)
    pe_compute_metal_t *backend = (pe_compute_metal_t *)self;
    return backend ? pe_regret_metal_strategy_batch(backend->regret_context, in,
                                                   out) : -1;
#else
    (void)self;
    (void)in;
    (void)out;
#endif
    return -1;
}

static int compute_metal_apply_update_batch(void *self,
                                           const pe_update_batch_t *batch)
{
#if defined(PE_COMPUTE_METAL_AVAILABLE)
    pe_compute_metal_t *backend = (pe_compute_metal_t *)self;
    pe_gpu_update_pack_t pack;
    pe_gpu_update_cfr_params_t cfr_params;
    pe_regret_metal_cfr_params_t gpu_params;
    pe_regret_metal_update_batch_t gpu_batch;
    int duplicate = 0;
    int raw_rc;
    int rc;

    if (backend == NULL || batch == NULL)
        return -1;
    if (batch->count == 0u && batch->soa.group_count == 0u)
        return 0;
    if (backend->regret_context == NULL)
        return -1;
    raw_rc = pe_gpu_update_pack_build_raw(&backend->config, batch, &pack,
                                          &cfr_params, &duplicate);
    if (raw_rc < 0)
        return -1;
    if (raw_rc > 0)
    {
        pe_regret_metal_record_fallback(backend->regret_context);
        if (pe_gpu_update_pack_build(&backend->config, batch, &pack) != 0)
            return -1;
    }
    gpu_batch.count = pack.count;
    gpu_batch.slots = pack.slots;
    gpu_batch.regret_deltas = pack.regret_deltas;
    gpu_batch.average_deltas = pack.average_deltas;
    if (raw_rc == 0)
    {
        gpu_params.clip_negative = cfr_params.clip_negative;
        gpu_params.discount_mode = cfr_params.discount_mode;
        gpu_params.discount_positive = cfr_params.discount_positive;
        gpu_params.discount_negative = cfr_params.discount_negative;
        gpu_params.average_scale = cfr_params.average_scale;
        rc = pe_regret_metal_apply_cfr_updates(
            backend->regret_context, pack.regrets, pack.averages,
            pack.total_slots, &gpu_batch, &gpu_params);
    }
    else
    {
        rc = pe_regret_metal_apply_update_slots(
            backend->regret_context, pack.regrets, pack.averages,
            pack.total_slots, &gpu_batch);
    }
    if (rc != 0 || pe_gpu_update_pack_commit(&pack) != 0)
    {
        pe_gpu_update_pack_destroy(&pack);
        return -1;
    }
    pe_gpu_update_pack_destroy(&pack);
    return 0;
#else
    (void)self;
    (void)batch;
#endif
    return -1;
}

static int compute_metal_terminal_eval_batch(void *self,
                                           const pe_terminal_batch_t *in,
                                           pe_value_batch_t *out)
{
    /* Refused rather than silently served on the host: the capability bit
       above says this backend cannot do it, and the two must agree. */
    (void)self;
    (void)in;
    (void)out;
    return -1;
}

static int compute_metal_vector_showdown(void *self,
                                        const pe_showdown_job_t *job,
                                        pe_value_vec_t *out)
{
    (void)self;
    (void)job;
    (void)out;
    return -1;
}

static int compute_metal_sync(void *self)
{
#if defined(PE_COMPUTE_METAL_AVAILABLE)
    pe_compute_metal_t *backend = (pe_compute_metal_t *)self;
    return backend == NULL ? -1
                           : pe_regret_metal_sync(backend->regret_context);
#else
    (void)self;
    return -1;
#endif
}

int pe_compute_metal_diagnostics(void *self, pe_regret_metal_info_t *out_info,
                                 pe_regret_metal_metrics_t *out_metrics)
{
#if defined(PE_COMPUTE_METAL_AVAILABLE)
    pe_compute_metal_t *backend = (pe_compute_metal_t *)self;

    if (backend == NULL || backend->regret_context == NULL)
        return -1;
    if (out_info != NULL)
        pe_regret_metal_get_info(backend->regret_context, out_info);
    if (out_metrics != NULL)
        pe_regret_metal_get_metrics(backend->regret_context, out_metrics);
    return 0;
#else
    (void)self;
    (void)out_info;
    (void)out_metrics;
    return -1;
#endif
}

void pe_compute_metal_reset_diagnostics(void *self)
{
#if defined(PE_COMPUTE_METAL_AVAILABLE)
    pe_compute_metal_t *backend = (pe_compute_metal_t *)self;

    if (backend != NULL && backend->regret_context != NULL)
        pe_regret_metal_reset_metrics(backend->regret_context);
#else
    (void)self;
#endif
}

const pe_compute_ops_t *pe_compute_metal_ops(void)
{
    static const pe_compute_ops_t ops = {
        "metal",
        compute_metal_capabilities,
        compute_metal_create,
        compute_metal_destroy,
        compute_metal_strategy_batch,
        compute_metal_apply_update_batch,
        compute_metal_terminal_eval_batch,
        compute_metal_vector_showdown,
        compute_metal_sync
    };
    return &ops;
}
