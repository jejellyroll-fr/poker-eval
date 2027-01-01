/*
 * test_compute_metal_contract.c - issue 631 Metal CFR+ / DCFR update contract.
 *
 * Portable part: support checks, declared precision (F32, no native FP64) and
 * explicit refusal of unsupported modes always run. Device part: when a Metal
 * device is available, vanilla, CFR+ and DCFR fused updates are compared with
 * cpu_ref over identical inputs and iterations, for both per-dispatch and
 * persistent-buffer contexts, plus the duplicate-slot fallback path.
 */

#include <poker_eval/solver/pe_compute.h>
#include <poker_eval/solver/pe_storage_port.h>

#include <math.h>
#include <stdio.h>
#include <string.h>

static int failures;
static int device_exercised;

#define CHECK(condition, ...)                                      \
    do                                                             \
    {                                                              \
        if (!(condition))                                          \
        {                                                          \
            fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__); \
            fprintf(stderr, __VA_ARGS__);                          \
            fputc('\n', stderr);                                   \
            failures++;                                            \
        }                                                          \
    } while (0)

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

static void support_contract(void)
{
    pe_compute_config_t cfg = base_config();
    char reason[192];

    CHECK(pe_compute_metal_ops() != NULL, "metal ops is NULL");
    CHECK(strcmp(pe_compute_metal_precision(), "f32-strategy+f32-updates") == 0,
          "unexpected precision declaration: %s",
          pe_compute_metal_precision());
    CHECK(pe_compute_metal_native_fp64_supported() == 0,
          "Metal must not advertise native FP64");

    reason[0] = '\0';
    CHECK(pe_compute_metal_support(&cfg, reason, sizeof(reason)) == 1,
          "vanilla config refused: %s", reason);
    CHECK(pe_compute_metal_support(NULL, reason, sizeof(reason)) == 0 &&
              reason[0] != '\0',
          "NULL config must be refused with a reason");

    cfg.policy_mode = PE_POLICY_EXPONENTIAL;
    reason[0] = '\0';
    CHECK(pe_compute_metal_support(&cfg, reason, sizeof(reason)) == 0 &&
              strstr(reason, "policy") != NULL,
          "exponential policy was not refused explicitly: %s", reason);
    cfg = base_config();

    cfg.regret_mode = PE_REGRET_LINEAR;
    reason[0] = '\0';
    CHECK(pe_compute_metal_support(&cfg, reason, sizeof(reason)) == 0 &&
              strstr(reason, "regret") != NULL,
          "linear regret was not refused explicitly: %s", reason);
    cfg.regret_mode = PE_REGRET_PREDICTIVE_PLUS;
    CHECK(pe_compute_metal_support(&cfg, reason, sizeof(reason)) == 0,
          "predictive regret was not refused");
    cfg = base_config();

    cfg.averaging_mode = PE_AVG_IMPORTANCE;
    reason[0] = '\0';
    CHECK(pe_compute_metal_support(&cfg, reason, sizeof(reason)) == 0 &&
              strstr(reason, "averaging") != NULL,
          "importance averaging was not refused explicitly: %s", reason);

    cfg = base_config();
    cfg.regret_mode = PE_REGRET_PLUS;
    cfg.averaging_mode = PE_AVG_DELAYED_LINEAR;
    CHECK(pe_compute_metal_support(&cfg, reason, sizeof(reason)) == 1,
          "CFR+ mode refused: %s", reason);
    cfg.regret_mode = PE_REGRET_DCFR;
    cfg.averaging_mode = PE_AVG_POWER;
    CHECK(pe_compute_metal_support(&cfg, reason, sizeof(reason)) == 1,
          "DCFR mode refused: %s", reason);
}

static void seed_storage(const pe_storage_ops_t *ops, void *storage,
                         const pe_infoset_id_t *ids, size_t id_count)
{
    size_t i;

    for (i = 0u; i < id_count; ++i)
    {
        size_t length = 0u;
        double *regrets = ops->values(storage, ids[i], PE_VALUES_REGRET,
                                      &length);
        double *averages = ops->values(storage, ids[i], PE_VALUES_AVERAGE,
                                       NULL);
        size_t j;

        if (regrets == NULL || averages == NULL)
            continue;
        for (j = 0u; j < length; ++j)
        {
            double base = (double)(i + 1u) * 0.5 + (double)j * 0.375;
            regrets[j] = (j % 2u) == 0u ? base : -base;
            averages[j] = (double)j * 0.125;
        }
    }
}

static void compare_storage(const pe_storage_ops_t *ops,
                            const void *cpu_storage, const void *gpu_storage,
                            const pe_infoset_id_t *cpu_ids,
                            const pe_infoset_id_t *gpu_ids, size_t id_count,
                            const char *label)
{
    size_t i;

    for (i = 0u; i < id_count; ++i)
    {
        size_t cpu_len = 0u;
        size_t gpu_len = 0u;
        const double *cpu_regret = ops->values_const(
            cpu_storage, cpu_ids[i], PE_VALUES_REGRET, &cpu_len);
        const double *gpu_regret = ops->values_const(
            gpu_storage, gpu_ids[i], PE_VALUES_REGRET, &gpu_len);
        const double *cpu_average = ops->values_const(
            cpu_storage, cpu_ids[i], PE_VALUES_AVERAGE, NULL);
        const double *gpu_average = ops->values_const(
            gpu_storage, gpu_ids[i], PE_VALUES_AVERAGE, NULL);
        size_t j;

        CHECK(cpu_regret != NULL && gpu_regret != NULL &&
                  cpu_average != NULL && gpu_average != NULL &&
                  cpu_len == gpu_len,
              "%s: storage read failed", label);
        if (cpu_regret == NULL || gpu_regret == NULL ||
            cpu_average == NULL || gpu_average == NULL || cpu_len != gpu_len)
            continue;
        for (j = 0u; j < cpu_len; ++j)
        {
            CHECK(fabs(cpu_regret[j] - gpu_regret[j]) <= 2.0e-4,
                  "%s: regret %zu/%zu is %.9g, cpu_ref says %.9g", label,
                  i, j, gpu_regret[j], cpu_regret[j]);
            CHECK(fabs(cpu_average[j] - gpu_average[j]) <= 2.0e-4,
                  "%s: average %zu/%zu is %.9g, cpu_ref says %.9g", label,
                  i, j, gpu_average[j], cpu_average[j]);
        }
    }
}

typedef struct
{
    const char *name;
    pe_regret_mode_t regret_mode;
    pe_averaging_mode_t averaging_mode;
    pe_dcfr_schedule_t schedule;
    int delay;
    int reuse_buffers;
    int iterations;
    int duplicate_fallback;
} metal_case_t;

static void run_metal_case(const metal_case_t *tc,
                           const pe_compute_ops_t *metal_ops,
                           const pe_compute_ops_t *cpu_ops,
                           const pe_storage_ops_t *storage_ops)
{
    pe_compute_config_t cfg = base_config();
    void *cpu = NULL;
    void *gpu = NULL;
    void *cpu_storage = NULL;
    void *gpu_storage = NULL;
    pe_infoset_id_t cpu_ids[2] = {PE_INFOSET_ID_INVALID,
                                  PE_INFOSET_ID_INVALID};
    pe_infoset_id_t gpu_ids[2] = {PE_INFOSET_ID_INVALID,
                                  PE_INFOSET_ID_INVALID};
    int iteration;

    cfg.regret_mode = tc->regret_mode;
    cfg.averaging_mode = tc->averaging_mode;
    cfg.dcfr_schedule = tc->schedule;
    cfg.averaging_delay = tc->delay;
    cfg.metal_reuse_buffers = tc->reuse_buffers;
    if (storage_ops->create(&cpu_storage, 4u) != 0 ||
        storage_ops->create(&gpu_storage, 4u) != 0)
        goto cleanup;
    cpu_ids[0] = storage_ops->resolve(cpu_storage, UINT64_C(0x6311), 2u, 2u,
                                      PE_STREET_UNKNOWN);
    cpu_ids[1] = storage_ops->resolve(cpu_storage, UINT64_C(0x6312), 3u, 1u,
                                      PE_STREET_UNKNOWN);
    gpu_ids[0] = storage_ops->resolve(gpu_storage, UINT64_C(0x6311), 2u, 2u,
                                      PE_STREET_UNKNOWN);
    gpu_ids[1] = storage_ops->resolve(gpu_storage, UINT64_C(0x6312), 3u, 1u,
                                      PE_STREET_UNKNOWN);
    if (cpu_ids[0] == PE_INFOSET_ID_INVALID ||
        cpu_ids[1] == PE_INFOSET_ID_INVALID ||
        gpu_ids[0] == PE_INFOSET_ID_INVALID ||
        gpu_ids[1] == PE_INFOSET_ID_INVALID)
    {
        CHECK(0, "%s: storage resolve failed", tc->name);
        goto cleanup;
    }
    seed_storage(storage_ops, cpu_storage, cpu_ids, 2u);
    seed_storage(storage_ops, gpu_storage, gpu_ids, 2u);
    cfg.storage = storage_ops;
    cfg.storage_self = gpu_storage;
    if (metal_ops->create(&gpu, &cfg) != 0 || gpu == NULL)
    {
        CHECK(0, "%s: Metal create failed", tc->name);
        goto cleanup;
    }
    cfg.storage_self = cpu_storage;
    if (cpu_ops->create(&cpu, &cfg) != 0 || cpu == NULL)
    {
        CHECK(0, "%s: cpu_ref create failed", tc->name);
        goto cleanup;
    }
    device_exercised++;

    if (tc->duplicate_fallback)
    {
        pe_update_t updates[3];
        pe_update_batch_t batch;

        memset(&batch, 0, sizeof(batch));
        memset(updates, 0, sizeof(updates));
        updates[0].infoset = cpu_ids[0];
        updates[0].action = 0u;
        updates[0].combo = 0u;
        updates[0].delta = 1.25;
        updates[0].average_delta = 0.5;
        updates[1].infoset = cpu_ids[0];
        updates[1].action = 1u;
        updates[1].combo = 0u;
        updates[1].delta = -0.75;
        updates[1].average_delta = 0.25;
        updates[2].infoset = cpu_ids[0];
        updates[2].action = 0u;
        updates[2].combo = 0u;
        updates[2].delta = 0.5;
        updates[2].average_delta = 0.25;
        batch.items = updates;
        batch.count = 3u;
        batch.capacity = 3u;
        batch.iteration = 1u;
        CHECK(cpu_ops->apply_update_batch(cpu, &batch) == 0,
              "%s: cpu duplicate batch failed", tc->name);
        updates[0].infoset = gpu_ids[0];
        updates[1].infoset = gpu_ids[0];
        updates[2].infoset = gpu_ids[0];
        CHECK(metal_ops->apply_update_batch(gpu, &batch) == 0,
              "%s: Metal duplicate fallback failed", tc->name);
        compare_storage(storage_ops, cpu_storage, gpu_storage, cpu_ids,
                        gpu_ids, 2u, tc->name);
        goto cleanup;
    }

    for (iteration = 1; iteration <= tc->iterations; ++iteration)
    {
        pe_update_batch_t batch;
        double *regret_deltas = NULL;
        double *average_deltas = NULL;
        size_t j;

        memset(&batch, 0, sizeof(batch));
        batch.iteration = (uint64_t)iteration;
        if (pe_update_batch_soa_begin_group(&batch, cpu_ids[0], 2u, 2u,
                                            &regret_deltas,
                                            &average_deltas) != 0)
        {
            CHECK(0, "%s: SoA group 0 failed", tc->name);
            break;
        }
        for (j = 0u; j < 4u; ++j)
        {
            regret_deltas[j] = ((j % 2u) == 0u ? 0.75 : -0.5) +
                               (double)iteration * 0.0625;
            average_deltas[j] = 0.125 + (double)j * 0.03125;
        }
        if (pe_update_batch_soa_begin_group(&batch, cpu_ids[1], 3u, 1u,
                                            &regret_deltas,
                                            &average_deltas) != 0)
        {
            CHECK(0, "%s: SoA group 1 failed", tc->name);
            pe_update_batch_destroy(&batch);
            break;
        }
        for (j = 0u; j < 3u; ++j)
        {
            regret_deltas[j] = (j % 2u) == 0u ? -0.625 : 0.875;
            average_deltas[j] = 0.2 + (double)j * 0.05;
        }
        if (cpu_ops->apply_update_batch(cpu, &batch) != 0)
        {
            CHECK(0, "%s: cpu_ref refused iteration %d", tc->name,
                  iteration);
            pe_update_batch_destroy(&batch);
            break;
        }
        /* Rename group ids to the GPU storage instance. */
        batch.soa.groups[0].infoset = gpu_ids[0];
        batch.soa.groups[1].infoset = gpu_ids[1];
        if (metal_ops->apply_update_batch(gpu, &batch) != 0)
        {
            CHECK(0, "%s: Metal refused iteration %d", tc->name, iteration);
            pe_update_batch_destroy(&batch);
            break;
        }
        pe_update_batch_destroy(&batch);
    }
    compare_storage(storage_ops, cpu_storage, gpu_storage, cpu_ids, gpu_ids,
                    2u, tc->name);
    if (metal_ops->sync != NULL)
        CHECK(metal_ops->sync(gpu) == 0, "%s: Metal sync failed", tc->name);

cleanup:
    if (cpu != NULL)
        cpu_ops->destroy(cpu);
    if (gpu != NULL)
        metal_ops->destroy(gpu);
    if (cpu_storage != NULL)
        storage_ops->destroy(cpu_storage);
    if (gpu_storage != NULL)
        storage_ops->destroy(gpu_storage);
}

int main(void)
{
    static const metal_case_t cases[] = {
        {"vanilla-uniform-transient", PE_REGRET_VANILLA, PE_AVG_UNIFORM,
         PE_DCFR_SCHEDULE_FIXED, 0, 0, 1, 0},
        {"cfr-plus-delayed-persistent", PE_REGRET_PLUS,
         PE_AVG_DELAYED_LINEAR, PE_DCFR_SCHEDULE_FIXED, 1, 1, 3, 0},
        {"dcfr-fixed-power-transient", PE_REGRET_DCFR, PE_AVG_POWER,
         PE_DCFR_SCHEDULE_FIXED, 0, 0, 3, 0},
        {"dcfr-hs15-power-persistent", PE_REGRET_DCFR, PE_AVG_POWER,
         PE_DCFR_SCHEDULE_HS15, 0, 1, 3, 0},
        {"vanilla-linear-persistent", PE_REGRET_VANILLA, PE_AVG_LINEAR,
         PE_DCFR_SCHEDULE_FIXED, 0, 1, 3, 0},
        {"vanilla-quadratic-transient", PE_REGRET_VANILLA,
         PE_AVG_QUADRATIC, PE_DCFR_SCHEDULE_FIXED, 0, 0, 3, 0},
        {"cfr-plus-duplicate-fallback", PE_REGRET_PLUS,
         PE_AVG_DELAYED_LINEAR, PE_DCFR_SCHEDULE_FIXED, 0, 1, 1, 1}
    };
    const pe_compute_ops_t *metal_ops = pe_compute_metal_ops();
    const pe_compute_ops_t *cpu_ops = pe_compute_cpu_ref_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t probe = base_config();
    void *probe_ctx = NULL;
    size_t i;

    support_contract();

    /* A refused create is the explicit negative path on hosts without a
       Metal device or in builds without the Metal framework. */
    probe.storage = storage_ops;
    if (storage_ops->create(&probe.storage_self, 2u) != 0)
    {
        CHECK(0, "probe storage create failed");
        return failures == 0 ? 0 : 1;
    }
    if (metal_ops->create(&probe_ctx, &probe) != 0 || probe_ctx == NULL)
    {
        printf("test_compute_metal_contract: Metal device unavailable "
               "(explicit refusal verified; portable contract passed)\n");
        storage_ops->destroy(probe.storage_self);
        return failures == 0 ? 0 : 1;
    }
    metal_ops->destroy(probe_ctx);
    storage_ops->destroy(probe.storage_self);

    for (i = 0u; i < sizeof(cases) / sizeof(cases[0]); ++i)
        run_metal_case(&cases[i], metal_ops, cpu_ops, storage_ops);

    /* Unsupported configurations must also fail at create time. */
    {
        pe_compute_config_t bad = base_config();
        void *ctx = NULL;
        bad.policy_mode = PE_POLICY_EXPONENTIAL;
        CHECK(metal_ops->create(&ctx, &bad) != 0 && ctx == NULL,
              "exponential policy create was not refused");
        bad = base_config();
        bad.averaging_mode = PE_AVG_IMPORTANCE;
        CHECK(metal_ops->create(&ctx, &bad) != 0 && ctx == NULL,
              "importance averaging create was not refused");
        bad = base_config();
        bad.regret_mode = PE_REGRET_VAD;
        CHECK(metal_ops->create(&ctx, &bad) != 0 && ctx == NULL,
              "VAD regret create was not refused");
    }

    printf("test_compute_metal_contract: %d device cases matched cpu_ref\n",
           device_exercised);
    return failures == 0 ? 0 : 1;
}
