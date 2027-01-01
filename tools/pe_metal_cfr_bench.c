/*
 * pe-metal-cfr-bench - Metal CFR+/DCFR update probe (issue #631)
 *
 * Compares batched CFR+ and DCFR updates, frozen regret-matching policies,
 * timing, memory and crossover between CPU FP64, NEON, CPU parallel and Metal
 * (per-dispatch and persistent-buffer contexts) on identical inputs.  The
 * tool prints one JSON document (schema pe-metal-cfr-bench/v1).  Timings are
 * evidence, not CI thresholds.
 */

#include <poker_eval/solver/pe_compute.h>
#include <poker_eval/solver/pe_storage_port.h>
#include <poker_eval/gpu/pe_compute_metal_diag.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define BENCH_ACTIONS 5u
#define BENCH_COMBOS 256u
#define BENCH_MAX_BACKENDS 5u

typedef struct
{
    size_t groups;
    uint16_t actions;
    pe_combo_count_t combos;
    size_t group_slots;
    size_t total_slots;
    double *initial_regrets;
    double *initial_averages;
    pe_update_batch_t batch;
} workload_t;

typedef struct
{
    const char *name;
    const pe_compute_ops_t *ops;
    pe_simd_kernel_t simd_kernel;
    int cpu_threads;
    int metal_reuse_buffers;
    int is_metal;
    const char *precision;
} backend_spec_t;

typedef struct
{
    int available;
    char reason[192];
    double create_seconds;
    double warmup_seconds;
    double median_update_seconds;
    double total_update_seconds;
    double timed_update_seconds;
    double strategy_seconds;
    double *final_regrets;
    double *final_averages;
    size_t final_slots;
    float *strategies;
    size_t strategy_count;
    size_t host_storage_bytes;
    int has_metal;
    pe_regret_metal_info_t info;
    pe_regret_metal_metrics_t metrics;
} backend_result_t;

typedef struct
{
    const char *name;
    const char *mode;
    pe_regret_mode_t regret_mode;
    pe_averaging_mode_t averaging_mode;
    int delay;
} mode_spec_t;

static double now_seconds(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static void copy_text(char *dst, size_t cap, const char *src)
{
    size_t length;

    if (dst == NULL || cap == 0u)
        return;
    memset(dst, 0, cap);
    if (src == NULL)
        return;
    length = strlen(src);
    if (length >= cap)
        length = cap - 1u;
    memcpy(dst, src, length);
}

static void print_json_string(const char *text)
{
    const char *p = text == NULL ? "" : text;

    putchar('"');
    for (; *p != '\0'; ++p)
    {
        unsigned char c = (unsigned char)*p;
        if (c == '"' || c == '\\')
            printf("\\%c", c);
        else if (c == '\n')
            fputs("\\n", stdout);
        else if (c == '\r')
            fputs("\\r", stdout);
        else if (c == '\t')
            fputs("\\t", stdout);
        else if (c < 0x20u)
            printf("\\u%04x", (unsigned int)c);
        else
            putchar((int)c);
    }
    putchar('"');
}

static double median_of(double *values, size_t count)
{
    size_t i;

    if (count == 0u)
        return 0.0;
    for (i = 1u; i < count; ++i)
    {
        double key = values[i];
        size_t j = i;
        while (j > 0u && values[j - 1u] > key)
        {
            values[j] = values[j - 1u];
            --j;
        }
        values[j] = key;
    }
    if ((count % 2u) == 0u)
        return 0.5 * (values[count / 2u - 1u] + values[count / 2u]);
    return values[count / 2u];
}

static pe_compute_config_t base_config(void)
{
    pe_compute_config_t cfg;

    memset(&cfg, 0, sizeof(cfg));
    cfg.cpu_threads = 1;
    cfg.deterministic = 1;
    cfg.sample_batch_size = 1u;
    cfg.terminal_batch_size = 8u;
    cfg.update_batch_size = 64u;
    cfg.regret_mode = PE_REGRET_VANILLA;
    cfg.policy_mode = PE_POLICY_REGRET_MATCHING;
    cfg.averaging_mode = PE_AVG_UNIFORM;
    cfg.dcfr_alpha = 1.5;
    cfg.dcfr_beta = 0.0;
    cfg.dcfr_gamma = 2.0;
    cfg.dcfr_schedule = PE_DCFR_SCHEDULE_FIXED;
    cfg.dcfr_schedule_horizon = 1000u;
    cfg.averaging_delay = 0;
    cfg.simd_kernel = PE_SIMD_KERNEL_SCALAR;
    return cfg;
}

static int workload_init(workload_t *work, size_t groups)
{
    pe_infoset_id_t id;
    size_t group;
    size_t g;

    memset(work, 0, sizeof(*work));
    work->groups = groups;
    work->actions = BENCH_ACTIONS;
    work->combos = BENCH_COMBOS;
    work->group_slots = (size_t)BENCH_ACTIONS * (size_t)BENCH_COMBOS;
    if (groups == 0u || work->group_slots > SIZE_MAX / groups)
        return -1;
    work->total_slots = groups * work->group_slots;
    work->initial_regrets =
        (double *)calloc(work->total_slots, sizeof(*work->initial_regrets));
    work->initial_averages =
        (double *)calloc(work->total_slots, sizeof(*work->initial_averages));
    if (work->initial_regrets == NULL || work->initial_averages == NULL)
        return -1;
    for (group = 0u; group < groups; ++group)
    {
        size_t offset = group * work->group_slots;
        size_t j;
        for (j = 0u; j < work->group_slots; ++j)
        {
            size_t global = offset + j;
            double base = (double)((global % 23u) + 1u) * 0.0625 -
                          (double)(global % 17u) * 0.03125;
            work->initial_regrets[global] =
                ((global + group) % 2u) == 0u ? base : -base;
            work->initial_averages[global] =
                (double)((global * 7u + group) % 19u + 1u) * 0.015625;
        }
    }
    for (g = 1u; g <= groups; ++g)
    {
        double *regret_deltas = NULL;
        double *average_deltas = NULL;
        size_t j;

        id = (pe_infoset_id_t)(g - 1u);
        if (pe_update_batch_soa_begin_group(&work->batch, id,
                                            work->actions, work->combos,
                                            &regret_deltas,
                                            &average_deltas) != 0 ||
            regret_deltas == NULL || average_deltas == NULL)
            return -1;
        for (j = 0u; j < work->group_slots; ++j)
        {
            size_t global = (g - 1u) * work->group_slots + j;
            double magnitude = (double)((global % 11u) + 1u) * 0.015625;
            regret_deltas[j] = ((global % 3u) == 0u) ? -magnitude : magnitude;
            average_deltas[j] =
                (double)((global % 7u) + 1u) * 0.00390625;
        }
    }
    return 0;
}

static void workload_destroy(workload_t *work)
{
    pe_update_batch_destroy(&work->batch);
    free(work->initial_regrets);
    free(work->initial_averages);
    memset(work, 0, sizeof(*work));
}

static void fill_backends(backend_spec_t *backends)
{
    backends[0].name = "cpu_ref_fp64";
    backends[0].ops = pe_compute_cpu_ref_ops();
    backends[0].simd_kernel = PE_SIMD_KERNEL_SCALAR;
    backends[0].cpu_threads = 1;
    backends[0].metal_reuse_buffers = 0;
    backends[0].is_metal = 0;
    backends[0].precision = "f32-strategy+f64-updates";

    backends[1].name = "cpu_ref_neon";
    backends[1].ops = pe_compute_cpu_ref_ops();
    backends[1].simd_kernel = PE_SIMD_KERNEL_NEON;
    backends[1].cpu_threads = 1;
    backends[1].metal_reuse_buffers = 0;
    backends[1].is_metal = 0;
    backends[1].precision = "f32-strategy+f64-updates";

    backends[2].name = "cpu_par_4";
    backends[2].ops = pe_compute_cpu_par_ops();
    backends[2].simd_kernel = PE_SIMD_KERNEL_AUTO;
    backends[2].cpu_threads = 4;
    backends[2].metal_reuse_buffers = 0;
    backends[2].is_metal = 0;
    backends[2].precision = "f32-strategy+f64-updates";

    backends[3].name = "metal_transient";
    backends[3].ops = pe_compute_metal_ops();
    backends[3].simd_kernel = PE_SIMD_KERNEL_AUTO;
    backends[3].cpu_threads = 1;
    backends[3].metal_reuse_buffers = 0;
    backends[3].is_metal = 1;
    backends[3].precision = pe_compute_metal_precision();

    backends[4].name = "metal_persistent";
    backends[4].ops = pe_compute_metal_ops();
    backends[4].simd_kernel = PE_SIMD_KERNEL_AUTO;
    backends[4].cpu_threads = 1;
    backends[4].metal_reuse_buffers = 1;
    backends[4].is_metal = 1;
    backends[4].precision = pe_compute_metal_precision();
}

static int copy_final_arrays(const pe_storage_ops_t *ops, const void *storage,
                             const workload_t *work, backend_result_t *res)
{
    size_t group;

    res->final_slots = work->total_slots;
    res->final_regrets =
        (double *)calloc(res->final_slots, sizeof(*res->final_regrets));
    res->final_averages =
        (double *)calloc(res->final_slots, sizeof(*res->final_averages));
    if (res->final_regrets == NULL || res->final_averages == NULL)
        return -1;
    for (group = 0u; group < work->groups; ++group)
    {
        size_t length = 0u;
        const double *regrets;
        const double *averages;
        size_t offset = group * work->group_slots;

        regrets = ops->values_const(storage, (pe_infoset_id_t)group,
                                    PE_VALUES_REGRET, &length);
        averages = ops->values_const(storage, (pe_infoset_id_t)group,
                                     PE_VALUES_AVERAGE, NULL);
        if (regrets == NULL || averages == NULL ||
            length < work->group_slots)
            return -1;
        memcpy(res->final_regrets + offset, regrets,
               work->group_slots * sizeof(*regrets));
        memcpy(res->final_averages + offset, averages,
               work->group_slots * sizeof(*averages));
    }
    return 0;
}

static int run_policy(const pe_compute_ops_t *ops, void *ctx,
                      const workload_t *work, const backend_result_t *res,
                      backend_result_t *out)
{
    pe_infoset_batch_t in;
    pe_strategy_batch_t out_batch;
    uint32_t *offsets;
    uint16_t *actions;
    float *regrets;
    float *strategies;
    size_t infoset_count = work->groups;
    size_t count = infoset_count * work->actions;
    size_t group;
    double start;
    int rc;

    offsets = (uint32_t *)calloc(infoset_count + 1u, sizeof(*offsets));
    actions = (uint16_t *)calloc(infoset_count, sizeof(*actions));
    regrets = (float *)calloc(count, sizeof(*regrets));
    strategies = (float *)calloc(count, sizeof(*strategies));
    if (offsets == NULL || actions == NULL || regrets == NULL ||
        strategies == NULL)
    {
        free(offsets);
        free(actions);
        free(regrets);
        free(strategies);
        return -1;
    }
    for (group = 0u; group < infoset_count; ++group)
    {
        uint16_t action;
        offsets[group] = (uint32_t)(group * work->actions);
        actions[group] = work->actions;
        for (action = 0u; action < work->actions; ++action)
        {
            double sum = 0.0;
            pe_combo_count_t combo;
            for (combo = 0u; combo < work->combos; ++combo)
            {
                size_t slot = group * work->group_slots +
                              (size_t)action * work->combos + combo;
                sum += res->final_regrets[slot];
            }
            regrets[(size_t)group * work->actions + action] = (float)sum;
        }
    }
    offsets[infoset_count] = (uint32_t)count;
    memset(&in, 0, sizeof(in));
    in.count = infoset_count;
    in.offsets = offsets;
    in.action_counts = actions;
    in.regrets = regrets;
    memset(&out_batch, 0, sizeof(out_batch));
    out_batch.capacity = count;
    out_batch.offsets = offsets;
    out_batch.strategies = strategies;
    start = now_seconds();
    rc = ops->strategy_batch(ctx, &in, &out_batch);
    if (rc == 0 && ops->sync != NULL)
        rc = ops->sync(ctx);
    out->strategy_seconds = now_seconds() - start;
    if (rc == 0)
    {
        out->strategies = strategies;
        out->strategy_count = count;
        strategies = NULL;
    }
    free(offsets);
    free(actions);
    free(regrets);
    free(strategies);
    return rc;
}

static void run_backend_case(const workload_t *work,
                             const backend_spec_t *spec,
                             const mode_spec_t *mode,
                             int iterations,
                             backend_result_t *res)
{
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t cfg = base_config();
    void *storage = NULL;
    void *ctx = NULL;
    double *times = NULL;
    double *sorted = NULL;
    size_t group;
    int iteration;

    memset(res, 0, sizeof(*res));
    copy_text(res->reason, sizeof(res->reason), "uninitialized");
    if (spec->ops == NULL || spec->ops->create == NULL || iterations < 2)
    {
        copy_text(res->reason, sizeof(res->reason), "invalid benchmark spec");
        return;
    }
    if (storage_ops->create(&storage, work->groups) != 0 || storage == NULL)
    {
        copy_text(res->reason, sizeof(res->reason), "storage create failed");
        return;
    }
    for (group = 0u; group < work->groups; ++group)
    {
        pe_infoset_id_t id = storage_ops->resolve(
            storage, (uint64_t)group, work->actions, work->combos,
            PE_STREET_UNKNOWN);
        if (id != (pe_infoset_id_t)group)
        {
            copy_text(res->reason, sizeof(res->reason),
                      "storage did not return dense ids");
            goto cleanup;
        }
        {
            size_t length = 0u;
            double *regrets = storage_ops->values(
                storage, id, PE_VALUES_REGRET, &length);
            double *averages = storage_ops->values(
                storage, id, PE_VALUES_AVERAGE, NULL);
            if (regrets == NULL || averages == NULL ||
                length < work->group_slots)
            {
                copy_text(res->reason, sizeof(res->reason),
                          "storage values unavailable");
                goto cleanup;
            }
            memcpy(regrets, work->initial_regrets +
                                group * work->group_slots,
                   work->group_slots * sizeof(*regrets));
            memcpy(averages, work->initial_averages +
                                 group * work->group_slots,
                   work->group_slots * sizeof(*averages));
        }
    }
    cfg.regret_mode = mode->regret_mode;
    cfg.averaging_mode = mode->averaging_mode;
    cfg.averaging_delay = mode->delay;
    cfg.simd_kernel = spec->simd_kernel;
    cfg.cpu_threads = spec->cpu_threads;
    cfg.metal_reuse_buffers = spec->metal_reuse_buffers;
    cfg.storage = storage_ops;
    cfg.storage_self = storage;
    {
        double start = now_seconds();
        int rc = spec->ops->create(&ctx, &cfg);
        res->create_seconds = now_seconds() - start;
        if (rc != 0 || ctx == NULL)
        {
            copy_text(res->reason, sizeof(res->reason),
                      spec->is_metal ? "Metal context unavailable"
                                     : "CPU backend unavailable");
            goto cleanup;
        }
    }
    if (spec->is_metal)
    {
        pe_regret_metal_info_t info;
        pe_regret_metal_metrics_t metrics;
        if (pe_compute_metal_diagnostics(ctx, &info, &metrics) == 0)
        {
            res->has_metal = 1;
            res->info = info;
        }
        pe_compute_metal_reset_diagnostics(ctx);
    }
    times = (double *)calloc((size_t)iterations, sizeof(*times));
    sorted = (double *)calloc((size_t)iterations, sizeof(*sorted));
    if (times == NULL || sorted == NULL)
    {
        copy_text(res->reason, sizeof(res->reason), "timer allocation failed");
        goto cleanup;
    }
    for (iteration = 1; iteration <= iterations; ++iteration)
    {
        pe_update_batch_t batch = work->batch;
        double start;
        int rc;

        batch.iteration = (uint64_t)iteration;
        start = now_seconds();
        rc = spec->ops->apply_update_batch(ctx, &batch);
        if (rc == 0 && spec->ops->sync != NULL)
            rc = spec->ops->sync(ctx);
        times[iteration - 1] = now_seconds() - start;
        if (rc != 0)
        {
            copy_text(res->reason, sizeof(res->reason),
                      "apply_update_batch failed");
            goto cleanup;
        }
        if (iteration == 1 && spec->is_metal)
            pe_compute_metal_reset_diagnostics(ctx);
    }
    res->warmup_seconds = times[0];
    res->total_update_seconds = 0.0;
    res->timed_update_seconds = 0.0;
    for (iteration = 0; iteration < iterations; ++iteration)
        res->total_update_seconds += times[iteration];
    for (iteration = 1; iteration < iterations; ++iteration)
    {
        res->timed_update_seconds += times[iteration];
        sorted[iteration - 1] = times[iteration];
    }
    res->median_update_seconds =
        median_of(sorted, (size_t)(iterations - 1));
    if (spec->is_metal)
        (void)pe_compute_metal_diagnostics(ctx, NULL, &res->metrics);
    if (copy_final_arrays(storage_ops, storage, work, res) != 0)
    {
        copy_text(res->reason, sizeof(res->reason),
                  "final storage copy failed");
        goto cleanup;
    }
    res->host_storage_bytes = storage_ops->bytes(storage);
    if (spec->is_metal)
        pe_compute_metal_reset_diagnostics(ctx);
    if (run_policy(spec->ops, ctx, work, res, res) != 0)
    {
        copy_text(res->reason, sizeof(res->reason),
                  "strategy_batch failed");
        goto cleanup;
    }
    res->available = 1;
    res->reason[0] = '\0';

cleanup:
    free(times);
    free(sorted);
    if (ctx != NULL)
        spec->ops->destroy(ctx);
    if (storage != NULL)
        storage_ops->destroy(storage);
}

static void free_result(backend_result_t *res)
{
    free(res->final_regrets);
    free(res->final_averages);
    free(res->strategies);
    memset(res, 0, sizeof(*res));
}

static double max_abs_double_error(const double *actual, const double *expected,
                                   size_t count)
{
    double worst = 0.0;
    size_t i;

    for (i = 0u; i < count; ++i)
    {
        double error = fabs(actual[i] - expected[i]);
        if (error > worst)
            worst = error;
    }
    return worst;
}

static double max_abs_float_error(const float *actual, const float *expected,
                                  size_t count)
{
    double worst = 0.0;
    size_t i;

    for (i = 0u; i < count; ++i)
    {
        double error = fabs((double)actual[i] - (double)expected[i]);
        if (error > worst)
            worst = error;
    }
    return worst;
}

static void print_metal_object(const backend_result_t *res)
{
    const pe_regret_metal_info_t *info = &res->info;
    const pe_regret_metal_metrics_t *m = &res->metrics;

    printf("\"device\": {");
    printf("\"name\": "); print_json_string(info->name);
    printf(", \"os_version\": "); print_json_string(info->os_version);
    printf(", \"unified_memory\": %s", info->unified_memory ? "true" : "false");
    printf(", \"storage_precision_bits\": %d", info->storage_precision_bits);
    printf(", \"arithmetic_precision_bits\": %d", info->arithmetic_precision_bits);
    printf(", \"native_fp64_supported\": %s",
           info->native_fp64_supported ? "true" : "false");
    printf(", \"page_size\": %zu", info->page_size);
    printf(", \"compilation_seconds\": %.9g}", info->compilation_seconds);
    printf(", \"metrics\": {");
    printf("\"dispatches\": %llu", (unsigned long long)m->dispatches);
    printf(", \"synchronizations\": %llu",
           (unsigned long long)m->synchronizations);
    printf(", \"sync_calls\": %llu", (unsigned long long)m->sync_calls);
    printf(", \"failed_dispatches\": %llu",
           (unsigned long long)m->failed_dispatches);
    printf(", \"fallback_dispatches\": %llu",
           (unsigned long long)m->fallback_dispatches);
    printf(", \"setup_seconds\": %.9g", m->setup_seconds);
    printf(", \"dispatch_seconds\": %.9g", m->dispatch_seconds);
    printf(", \"writeback_seconds\": %.9g", m->writeback_seconds);
    printf(", \"sync_seconds\": %.9g", m->sync_seconds);
    printf(", \"host_to_device_bytes\": %llu",
           (unsigned long long)m->host_to_device_bytes);
    printf(", \"device_to_host_bytes\": %llu",
           (unsigned long long)m->device_to_host_bytes);
    printf(", \"mapped_bytes\": %llu",
           (unsigned long long)m->mapped_bytes);
    printf(", \"owned_buffer_bytes\": %llu",
           (unsigned long long)m->owned_buffer_bytes);
    printf(", \"peak_owned_buffer_bytes\": %llu",
           (unsigned long long)m->peak_owned_buffer_bytes);
    printf(", \"peak_transient_buffer_bytes\": %llu",
           (unsigned long long)m->peak_transient_buffer_bytes);
    printf(", \"peak_transient_mapped_bytes\": %llu",
           (unsigned long long)m->peak_transient_mapped_bytes);
    printf(", \"unique_resident_bytes\": %llu",
           (unsigned long long)m->unique_resident_bytes);
    printf("}");
}

static void print_backend_result(const backend_spec_t *spec,
                                 const backend_result_t *res,
                                 const backend_result_t *baseline,
                                 int first_in_list)
{
    if (!first_in_list)
        printf(",");
    printf("{\"name\": "); print_json_string(spec->name);
    printf(", \"precision\": "); print_json_string(spec->precision);
    printf(", \"available\": %s", res->available ? "true" : "false");
    printf(", \"reason\": "); print_json_string(res->reason);
    if (!res->available)
    {
        printf("}");
        return;
    }
    printf(", \"create_seconds\": %.9g", res->create_seconds);
    printf(", \"warmup_seconds\": %.9g", res->warmup_seconds);
    printf(", \"median_update_seconds\": %.9g",
           res->median_update_seconds);
    printf(", \"total_update_seconds\": %.9g",
           res->total_update_seconds);
    printf(", \"timed_update_seconds\": %.9g",
           res->timed_update_seconds);
    if (res->has_metal)
    {
        double phase_total = res->metrics.setup_seconds +
                             res->metrics.dispatch_seconds +
                             res->metrics.writeback_seconds +
                             res->metrics.sync_seconds;
        double host_pack = res->timed_update_seconds - phase_total;
        if (host_pack < 0.0)
            host_pack = 0.0;
        printf(", \"host_pack_seconds\": %.9g", host_pack);
    }
    printf(", \"strategy_seconds\": %.9g", res->strategy_seconds);
    printf(", \"host_storage_bytes\": %zu", res->host_storage_bytes);
    printf(", \"max_abs_regret_error\": %.9g",
           baseline != NULL && baseline->final_regrets != NULL &&
                   res->final_regrets != NULL
               ? max_abs_double_error(res->final_regrets,
                                      baseline->final_regrets,
                                      res->final_slots)
               : 0.0);
    printf(", \"max_abs_average_error\": %.9g",
           baseline != NULL && baseline->final_averages != NULL &&
                   res->final_averages != NULL
               ? max_abs_double_error(res->final_averages,
                                      baseline->final_averages,
                                      res->final_slots)
               : 0.0);
    printf(", \"max_abs_strategy_error\": %.9g",
           baseline != NULL && baseline->strategies != NULL &&
                   res->strategies != NULL
               ? max_abs_float_error(res->strategies,
                                     baseline->strategies,
                                     res->strategy_count)
               : 0.0);
    if (res->has_metal)
    {
        printf(", ");
        print_metal_object(res);
    }
    printf("}");
}

static void emit_support_check(const char *name,
                               const pe_compute_config_t *cfg,
                               int first)
{
    char reason[192];
    int supported;

    reason[0] = '\0';
    supported = pe_compute_metal_support(cfg, reason, sizeof(reason));
    if (!first)
        printf(",");
    printf("{\"case\": ");
    print_json_string(name);
    printf(", \"supported\": %s, \"reason\": ",
           supported ? "true" : "false");
    print_json_string(reason);
    printf("}");
}

static void run_case(const mode_spec_t *mode, size_t groups,
                     int iterations, int print_first,
                     const backend_spec_t *backends, size_t backend_count,
                     int include_errors)
{
    workload_t work;
    backend_result_t results[BENCH_MAX_BACKENDS];
    backend_result_t baseline;
    size_t i;
    int have_baseline = 0;

    memset(results, 0, sizeof(results));
    memset(&baseline, 0, sizeof(baseline));
    if (workload_init(&work, groups) != 0)
    {
        fprintf(stderr, "pe-metal-cfr-bench: workload init failed\n");
        exit(1);
    }
    for (i = 0u; i < backend_count; ++i)
        run_backend_case(&work, &backends[i], mode, iterations, &results[i]);
    if (results[0].available)
    {
        baseline = results[0];
        have_baseline = 1;
    }
    if (!print_first)
        printf(",");
    printf("{\"mode\": ");
    print_json_string(mode->mode);
    printf(", \"groups\": %zu, \"actions\": %u, \"combos\": %u, "
           "\"total_slots\": %zu, \"iterations\": %d, \"backends\": [",
           work.groups, (unsigned int)work.actions,
           (unsigned int)work.combos, work.total_slots, iterations);
    for (i = 0u; i < backend_count; ++i)
        print_backend_result(&backends[i], &results[i],
                             include_errors && have_baseline ? &baseline : NULL,
                             i == 0u);
    printf("]}");
    for (i = 0u; i < backend_count; ++i)
        free_result(&results[i]);
    if (have_baseline)
    {
        baseline.final_regrets = NULL;
        baseline.final_averages = NULL;
        baseline.strategies = NULL;
    }
    workload_destroy(&work);
}

int main(int argc, char **argv)
{
    int iterations = 8;
    int crossover_iterations = 4;
    int quick = 0;
    int skip_crossover = 0;
    int i;
    static const mode_spec_t modes[] = {
        {"cfr_plus", "cfr_plus", PE_REGRET_PLUS, PE_AVG_DELAYED_LINEAR, 0},
        {"dcfr", "dcfr", PE_REGRET_DCFR, PE_AVG_POWER, 0}
    };
    static const size_t sizes[] = {2u, 8u, 32u, 128u};
    backend_spec_t backends[BENCH_MAX_BACKENDS];
    mode_spec_t mode_specs[2];
    int metal_available = 0;
    pe_regret_metal_info_t device_info;
    char metal_reason[192];

    memset(&device_info, 0, sizeof(device_info));
    metal_reason[0] = '\0';
    for (i = 1; i < argc; ++i)
    {
        if (strcmp(argv[i], "--quick") == 0)
            quick = 1;
        else if (strcmp(argv[i], "--skip-crossover") == 0)
            skip_crossover = 1;
        else if (strcmp(argv[i], "--iterations") == 0 && i + 1 < argc)
            iterations = atoi(argv[++i]);
        else if (strcmp(argv[i], "--crossover-iterations") == 0 &&
                 i + 1 < argc)
            crossover_iterations = atoi(argv[++i]);
        else
        {
            fprintf(stderr, "usage: %s [--quick] [--skip-crossover] "
                            "[--iterations N] [--crossover-iterations N]\n",
                    argv[0]);
            return 2;
        }
    }
    if (quick)
    {
        iterations = 3;
        crossover_iterations = 2;
    }
    if (iterations < 2)
        iterations = 2;
    if (crossover_iterations < 2)
        crossover_iterations = 2;
    mode_specs[0] = modes[0];
    mode_specs[1] = modes[1];
    fill_backends(backends);

    {
        pe_compute_config_t cfg = base_config();
        const pe_compute_ops_t *metal_ops = pe_compute_metal_ops();
        void *ctx = NULL;
        if (metal_ops != NULL && metal_ops->create(&ctx, &cfg) == 0 &&
            ctx != NULL)
        {
            metal_available = 1;
            (void)pe_compute_metal_diagnostics(ctx, &device_info, NULL);
            metal_ops->destroy(ctx);
        }
        else
        {
            if (metal_ops == NULL)
                copy_text(metal_reason, sizeof(metal_reason),
                          "Metal adapter is NULL");
            else if (pe_compute_metal_support(&cfg, metal_reason,
                                              sizeof(metal_reason)) == 0)
                ; /* support wrote a precise refusal reason */
            else
                copy_text(metal_reason, sizeof(metal_reason),
                          "Metal device/context unavailable or parity gate "
                          "refused the context");
        }
    }

    printf("{\"schema\": \"pe-metal-cfr-bench/v1\", \"issue\": 631, "
           "\"available\": %s, \"reason\": ",
           metal_available ? "true" : "false");
    print_json_string(metal_reason);
    printf(", \"precision\": {\"declared\": ");
    print_json_string(pe_compute_metal_precision());
    printf(", \"cpu_reference\": \"f32-strategy+f64-updates\", "
           "\"metal_storage_bits\": 32, \"metal_arithmetic_bits\": 32, "
           "\"native_fp64_supported\": %s}",
           pe_compute_metal_native_fp64_supported() ? "true" : "false");
    printf(", \"build\": {\"compiler\": ");
#ifdef __clang__
    print_json_string(__VERSION__);
#elif defined(__GNUC__)
    print_json_string(__VERSION__);
#else
    print_json_string("unknown");
#endif
    printf(", \"date\": "); print_json_string(__DATE__);
    printf(", \"time\": "); print_json_string(__TIME__);
#ifdef NDEBUG
    printf(", \"optimized\": true");
#else
    printf(", \"optimized\": false");
#endif
    printf("}");

    if (metal_available)
    {
        printf(", \"device\": {\"name\": ");
        print_json_string(device_info.name);
        printf(", \"os_version\": "); print_json_string(device_info.os_version);
        printf(", \"unified_memory\": %s",
               device_info.unified_memory ? "true" : "false");
        printf(", \"page_size\": %zu", device_info.page_size);
        printf(", \"storage_precision_bits\": %d",
               device_info.storage_precision_bits);
        printf(", \"arithmetic_precision_bits\": %d",
               device_info.arithmetic_precision_bits);
        printf(", \"native_fp64_supported\": %s",
               device_info.native_fp64_supported ? "true" : "false");
        printf(", \"compilation_seconds\": %.9g}",
               device_info.compilation_seconds);
    }
    else
    {
        printf(", \"device\": null");
    }

    printf(", \"unsupported\": [");
    {
        pe_compute_config_t cfg = base_config();
        int first = 1;
        cfg.policy_mode = PE_POLICY_EXPONENTIAL;
        emit_support_check("policy=exponential", &cfg, first);
        first = 0;
        cfg = base_config();
        cfg.regret_mode = PE_REGRET_LEGACY_EXP;
        emit_support_check("regret=legacy_exp", &cfg, first);
        cfg = base_config();
        cfg.regret_mode = PE_REGRET_LINEAR;
        emit_support_check("regret=linear", &cfg, first);
        cfg = base_config();
        cfg.regret_mode = PE_REGRET_PREDICTIVE_PLUS;
        emit_support_check("regret=predictive_plus", &cfg, first);
        cfg = base_config();
        cfg.regret_mode = PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS;
        emit_support_check("regret=predictive_discounted_plus", &cfg, first);
        cfg = base_config();
        cfg.regret_mode = PE_REGRET_WOP;
        emit_support_check("regret=wop", &cfg, first);
        cfg = base_config();
        cfg.regret_mode = PE_REGRET_VAD;
        emit_support_check("regret=vad", &cfg, first);
        cfg = base_config();
        cfg.averaging_mode = PE_AVG_IMPORTANCE;
        emit_support_check("averaging=importance", &cfg, first);
    }
    printf("]");

    if (!metal_available)
    {
        printf(", \"cases\": [], \"crossover\": []}\n");
        return 0;
    }

    printf(", \"cases\": [");
    for (i = 0; i < 2; ++i)
        run_case(&mode_specs[i], quick ? 8u : 32u,
                 quick ? iterations : iterations, i == 0, backends,
                 BENCH_MAX_BACKENDS, 1);
    printf("]");

    printf(", \"crossover\": [");
    if (skip_crossover)
        ;
    else
    {
        size_t size_index;
        int first_row = 1;
        for (i = 0; i < 2; ++i)
        {
            size_t max_size = quick ? 32u : 128u;
            for (size_index = 0u;
                 size_index < sizeof(sizes) / sizeof(sizes[0]);
                 ++size_index)
            {
                if (sizes[size_index] > max_size)
                    continue;
                run_case(&mode_specs[i], sizes[size_index],
                         quick ? 2 : crossover_iterations, first_row,
                         backends, BENCH_MAX_BACKENDS, 1);
                first_row = 0;
            }
        }
    }
    printf("]}\n");
    return 0;
}
