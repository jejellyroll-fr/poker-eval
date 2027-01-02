/* Compare the optional CUDA update adapter with the CPU reference (#239).
 * Timings cover complete port calls, including packing and transfers.
 */
#include <poker_eval/solver/pe_compute.h>

#include <math.h>
#include <float.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define ACTIONS 3u
#define COMBOS 16u
#define SLOTS (ACTIONS * COMBOS)

typedef struct
{
    int available;
    double create_seconds;
    double update_seconds;
    double strategy_seconds;
    double *regrets;
    double *averages;
    float *strategies;
    size_t storage_bytes;
    pe_cuda_update_profile_t profile;
} result_t;

static double seconds(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + (double)t.tv_nsec * 1e-9;
}

static void print_residency_mode(const pe_cuda_residency_mode_t *mode)
{
    printf("{\"host_to_device_bytes\":%llu,\"device_to_host_bytes\":%llu,"
           "\"peak_device_bytes\":%llu,\"host_to_device_ms\":%.9g,\"kernel_ms\":%.9g,"
           "\"device_to_host_ms\":%.9g,\"max_reference_error\":%.9g}",
           (unsigned long long)mode->host_to_device_bytes,
           (unsigned long long)mode->device_to_host_bytes,
           (unsigned long long)mode->peak_device_bytes, mode->host_to_device_ms,
           mode->kernel_ms, mode->device_to_host_ms, mode->max_reference_error);
}

static void release_result(result_t *result)
{
    free(result->regrets);
    free(result->averages);
    free(result->strategies);
}

static int run_backend(const pe_compute_ops_t *ops, size_t groups, int iterations,
                       pe_regret_mode_t mode, result_t *result)
{
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t cfg;
    pe_update_batch_t batch;
    pe_infoset_batch_t input;
    pe_strategy_batch_t output;
    void *storage = NULL, *ctx = NULL;
    uint32_t *offsets = NULL;
    uint16_t *actions = NULL;
    float *policy_input = NULL;
    size_t group, slot;
    double started;
    int iteration, rc = -1;

    memset(result, 0, sizeof(*result));
    memset(&cfg, 0, sizeof(cfg));
    memset(&batch, 0, sizeof(batch));
    cfg.cpu_threads = 1;
    cfg.deterministic = 1;
    cfg.terminal_batch_size = 8u;
    cfg.update_batch_size = groups * SLOTS;
    cfg.regret_mode = mode;
    cfg.policy_mode = PE_POLICY_REGRET_MATCHING;
    cfg.averaging_mode = PE_AVG_POWER;
    cfg.dcfr_alpha = 1.5;
    cfg.dcfr_beta = 0.0;
    cfg.dcfr_gamma = 2.0;
    cfg.dcfr_schedule = PE_DCFR_SCHEDULE_FIXED;
    cfg.dcfr_schedule_horizon = 1000u;
    cfg.simd_kernel = PE_SIMD_KERNEL_SCALAR;

    if (storage_ops->create(&storage, groups) != 0 || storage == NULL)
        goto cleanup;
    cfg.storage = storage_ops;
    cfg.storage_self = storage;
    for (group = 0u; group < groups; ++group)
    {
        pe_infoset_id_t id = storage_ops->resolve(storage, (uint64_t)group,
                                                   ACTIONS, COMBOS, PE_STREET_UNKNOWN);
        size_t length = 0u;
        double *regrets, *averages, *deltas, *average_deltas;
        if (id != (pe_infoset_id_t)group ||
            pe_update_batch_soa_begin_group(&batch, id, ACTIONS, COMBOS,
                                             &deltas, &average_deltas) != 0)
            goto cleanup;
        regrets = storage_ops->values(storage, id, PE_VALUES_REGRET, &length);
        averages = storage_ops->values(storage, id, PE_VALUES_AVERAGE, NULL);
        if (regrets == NULL || averages == NULL || length < SLOTS)
            goto cleanup;
        for (slot = 0u; slot < SLOTS; ++slot)
        {
            size_t index = group * SLOTS + slot;
            regrets[slot] = ((double)(index % 13u) - 6.0) * 0.125;
            averages[slot] = 0.25;
            deltas[slot] = ((double)(index % 7u) - 3.0) * 0.03125;
            average_deltas[slot] = 0.015625;
        }
    }
    started = seconds();
    if (ops == NULL || ops->create(&ctx, &cfg) != 0 || ctx == NULL)
    {
        result->create_seconds = seconds() - started;
        rc = 0; /* unavailable is recorded explicitly */
        goto cleanup;
    }
    result->create_seconds = seconds() - started;
    if (ops == pe_compute_cuda_ops() && pe_compute_cuda_profile_enable(ctx) != 0)
        goto cleanup;
    for (iteration = 1; iteration <= iterations; ++iteration)
    {
        batch.iteration = (uint64_t)iteration;
        started = seconds();
        if (ops->apply_update_batch(ctx, &batch) != 0 ||
            (ops->sync != NULL && ops->sync(ctx) != 0))
            goto cleanup;
        result->update_seconds += seconds() - started;
    }
    if (ops == pe_compute_cuda_ops() &&
        (pe_compute_cuda_profile_read(ctx, &result->profile) != 0 ||
         result->profile.updates != (uint64_t)iterations ||
         result->profile.host_to_device_bytes !=
             (uint64_t)groups * SLOTS * 20u * (uint64_t)iterations ||
         result->profile.device_to_host_bytes !=
             (uint64_t)groups * SLOTS * 8u * (uint64_t)iterations ||
         result->profile.peak_device_bytes != (uint64_t)groups * SLOTS * 20u))
        goto cleanup;
    result->regrets = (double *)calloc(groups * SLOTS, sizeof(double));
    result->averages = (double *)calloc(groups * SLOTS, sizeof(double));
    result->strategies = (float *)calloc(groups * ACTIONS, sizeof(float));
    offsets = (uint32_t *)calloc(groups + 1u, sizeof(*offsets));
    actions = (uint16_t *)calloc(groups, sizeof(*actions));
    policy_input = (float *)calloc(groups * ACTIONS, sizeof(*policy_input));
    if (result->regrets == NULL || result->averages == NULL ||
        result->strategies == NULL || offsets == NULL || actions == NULL ||
        policy_input == NULL)
        goto cleanup;
    for (group = 0u; group < groups; ++group)
    {
        size_t regret_length = 0u, average_length = 0u;
        const double *regrets = storage_ops->values_const(storage, (pe_infoset_id_t)group,
                                                          PE_VALUES_REGRET, &regret_length);
        const double *averages = storage_ops->values_const(storage, (pe_infoset_id_t)group,
                                                           PE_VALUES_AVERAGE, &average_length);
        if (regrets == NULL || averages == NULL || regret_length < SLOTS || average_length < SLOTS)
            goto cleanup;
        for (slot = 0u; slot < SLOTS; ++slot)
        {
            result->regrets[group * SLOTS + slot] = regrets[slot];
            result->averages[group * SLOTS + slot] = averages[slot];
        }
        offsets[group] = (uint32_t)(group * ACTIONS);
        actions[group] = ACTIONS;
        for (slot = 0u; slot < ACTIONS; ++slot)
        {
            size_t combo;
            double sum = 0.0;
            for (combo = 0u; combo < COMBOS; ++combo)
                sum += regrets[slot * COMBOS + combo];
            policy_input[group * ACTIONS + slot] = (float)sum;
        }
    }
    offsets[groups] = (uint32_t)(groups * ACTIONS);
    memset(&input, 0, sizeof(input));
    memset(&output, 0, sizeof(output));
    input.count = groups;
    input.offsets = offsets;
    input.action_counts = actions;
    input.regrets = policy_input;
    output.capacity = groups * ACTIONS;
    output.strategies = result->strategies;
    started = seconds();
    if (ops->strategy_batch(ctx, &input, &output) != 0 ||
        (ops->sync != NULL && ops->sync(ctx) != 0))
        goto cleanup;
    result->strategy_seconds = seconds() - started;
    result->storage_bytes = storage_ops->bytes(storage);
    result->available = 1;
    rc = 0;
cleanup:
    pe_update_batch_destroy(&batch);
    free(offsets);
    free(actions);
    free(policy_input);
    if (ctx != NULL)
        ops->destroy(ctx);
    if (storage != NULL)
        storage_ops->destroy(storage);
    return rc;
}

static double max_error(const double *a, const double *b, size_t count)
{
    double error = 0.0;
    size_t i;
    for (i = 0u; i < count; ++i)
    {
        double difference = fabs(a[i] - b[i]);
        if (!isfinite(difference))
            return DBL_MAX;
        if (difference > error)
            error = difference;
    }
    return error;
}

static double strategy_error(const float *a, const float *b, size_t count)
{
    double error = 0.0;
    size_t i;
    for (i = 0u; i < count; ++i)
    {
        double difference = fabs((double)a[i] - (double)b[i]);
        if (!isfinite(difference))
            return DBL_MAX;
        if (difference > error)
            error = difference;
    }
    return error;
}

int main(int argc, char **argv)
{
    const size_t sizes[] = {1u, 16u, 128u};
    int quick = 0, require_cuda = 0, iterations, mode, failed = 0;
    size_t index, size_count, cuda_cases = 0u;
    int arg;
    for (arg = 1; arg < argc; ++arg)
    {
        if (strcmp(argv[arg], "--quick") == 0)
            quick = 1;
        else if (strcmp(argv[arg], "--require-cuda") == 0)
            require_cuda = 1;
        else
        {
            fprintf(stderr, "usage: %s [--quick] [--require-cuda]\n", argv[0]);
            return 2;
        }
    }
    iterations = quick ? 3 : 20;
    size_count = quick ? 2u : sizeof(sizes) / sizeof(sizes[0]);
    printf("{\"schema\":\"pe-cuda-cfr-bench/v1\",\"issue\":239,"
           "\"iterations\":%d,\"precision\":\"cuda-f32-updates/cpu-f64\",\"cases\":[",
           iterations);
    for (mode = 0; mode < 2; ++mode)
    {
        for (index = 0u; index < size_count; ++index)
        {
            size_t groups = sizes[index];
            result_t cpu, cuda;
            double regret_error = 0.0, average_error = 0.0, policy_error = 0.0;
            pe_regret_mode_t regret_mode = mode ? PE_REGRET_DCFR : PE_REGRET_PLUS;
            int cpu_rc = run_backend(pe_compute_cpu_ref_ops(), groups, iterations, regret_mode, &cpu);
            int cuda_rc = run_backend(pe_compute_cuda_ops(), groups, iterations, regret_mode, &cuda);
            if (cpu_rc != 0 || !cpu.available || cuda_rc != 0)
                failed = 1;
            if (cpu.available && cuda.available)
            {
                ++cuda_cases;
                regret_error = max_error(cpu.regrets, cuda.regrets, groups * SLOTS);
                average_error = max_error(cpu.averages, cuda.averages, groups * SLOTS);
                policy_error = strategy_error(cpu.strategies, cuda.strategies, groups * ACTIONS);
                if (regret_error > 1e-3 || average_error > 1e-3 || policy_error > 2e-4)
                    failed = 1;
            }
            if (mode != 0 || index != 0u)
                putchar(',');
            printf("{\"mode\":\"%s\",\"groups\":%zu,\"actions\":%u,\"combos\":%u,"
                   "\"cpu_available\":%s,\"cuda_available\":%s,"
                   "\"cpu_create_seconds\":%.9g,"
                   "\"cpu_update_seconds\":%.9g,"
                   "\"cpu_strategy_seconds\":%.9g,"
                   "\"host_storage_bytes\":%zu",
                   mode ? "dcfr" : "cfr_plus", groups, ACTIONS, COMBOS,
                   cpu.available ? "true" : "false", cuda.available ? "true" : "false",
                   cpu.create_seconds, cpu.update_seconds, cpu.strategy_seconds,
                   cpu.storage_bytes);
            if (cpu.available && cuda.available)
                printf(",\"cuda_create_seconds\":%.9g,\"cuda_update_seconds\":%.9g,"
                       "\"cuda_strategy_seconds\":%.9g,"
                       "\"max_regret_error\":%.9g,\"max_average_error\":%.9g,"
                       "\"max_strategy_error\":%.9g,"
                       "\"profile\":{\"updates\":%llu,\"host_to_device_bytes\":%llu,"
                       "\"device_to_host_bytes\":%llu,\"peak_device_bytes\":%llu,"
                       "\"host_to_device_ms\":%.9g,\"kernel_ms\":%.9g,"
                       "\"device_to_host_ms\":%.9g}",
                       cuda.create_seconds, cuda.update_seconds, cuda.strategy_seconds,
                       regret_error, average_error, policy_error,
                       (unsigned long long)cuda.profile.updates,
                       (unsigned long long)cuda.profile.host_to_device_bytes,
                       (unsigned long long)cuda.profile.device_to_host_bytes,
                       (unsigned long long)cuda.profile.peak_device_bytes,
                       cuda.profile.host_to_device_ms, cuda.profile.kernel_ms,
                       cuda.profile.device_to_host_ms);
            else
                printf(",\"cuda_create_seconds\":null,\"cuda_update_seconds\":null,"
                       "\"cuda_strategy_seconds\":null,\"parity\":null,"
                       "\"reason\":\"CUDA context unavailable or probe failed\"");
            if (cuda.available) {
                pe_cuda_residency_probe_t probe;
                if (pe_compute_cuda_residency_probe(groups * SLOTS, (uint32_t)iterations, &probe) != 0) {
                    printf(",\"residency_probe\":null,\"residency_probe_error\":\"CUDA measurement failed\"");
                    failed = 1;
                } else {
                    uint64_t slots = (uint64_t)groups * SLOTS;
                    printf(",\"residency_probe\":{\"per_call\":");
                    print_residency_mode(&probe.per_call);
                    printf(",\"resident\":");
                    print_residency_mode(&probe.resident);
                    putchar('}');
                    if (probe.per_call.host_to_device_bytes != slots * 20u * (uint64_t)iterations ||
                        probe.per_call.device_to_host_bytes != slots * 8u * (uint64_t)iterations ||
                        probe.resident.host_to_device_bytes != slots * (8u + 12u * (uint64_t)iterations) ||
                        probe.resident.device_to_host_bytes != slots * 8u ||
                        probe.per_call.peak_device_bytes != slots * 20u ||
                        probe.resident.peak_device_bytes != slots * 20u ||
                        probe.per_call.max_reference_error > 1e-5 || probe.resident.max_reference_error > 1e-5)
                        failed = 1;
                }
            } else {
                printf(",\"residency_probe\":null");
            }
            {
                unsigned long long slots = (unsigned long long)groups * SLOTS;
                /* Fixed dense batch, no host mutations or intermediate reads.
                   This is a byte-count model, not a resident implementation. */
                printf(",\"residency_byte_model\":{\"current_h2d\":%llu,\"current_d2h\":%llu,"
                       "\"resident_h2d\":%llu,\"resident_d2h\":%llu}",
                       slots * 20u * (unsigned)iterations, slots * 8u * (unsigned)iterations,
                       slots * (8u + 12u * (unsigned)iterations), slots * 8u);
            }
            putchar('}');
            release_result(&cpu);
            release_result(&cuda);
        }
    }
    puts("]}");
    if (require_cuda && cuda_cases != 2u * size_count)
    {
        fprintf(stderr, "CUDA parity completed for %zu of %zu cases\n",
                cuda_cases, 2u * size_count);
        failed = 1;
    }
    return failed ? 1 : 0;
}
