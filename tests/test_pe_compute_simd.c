/*
 * test_pe_compute_simd.c - differential tests for selectable solver SIMD
 * kernels (issue 628).
 */

#include <poker_eval/solver/pe_compute.h>
#include <poker_eval/solver/pe_solver_plan.h>

#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int failures;

#define CHECK(condition, ...)                                      \
    do                                                             \
    {                                                              \
        if (!(condition))                                          \
        {                                                          \
            fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__); \
            fprintf(stderr, __VA_ARGS__);                         \
            fputc('\n', stderr);                                  \
            failures++;                                            \
        }                                                          \
    } while (0)

static int close_enough(double actual, double expected, double tolerance)
{
    double scale = fabs(expected) > 1.0 ? fabs(expected) : 1.0;
    return fabs(actual - expected) <= tolerance * scale;
}

static const pe_simd_kernel_t candidate_kernels[] = {
    PE_SIMD_KERNEL_SCALAR,
    PE_SIMD_KERNEL_NEON,
    PE_SIMD_KERNEL_AVX2,
    PE_SIMD_KERNEL_AVX512
};

static void test_selection_and_plan(void)
{
    pe_simd_kernel_t parsed = PE_SIMD_KERNEL_COUNT;
    pe_simd_kernel_t selected = PE_SIMD_KERNEL_COUNT;
    pe_simd_kernel_probe_t probe;
    pe_solver_config_t cfg = pe_solver_config_default();
    pe_execution_plan_t plan;
    pe_diagnostics_t diag;
    char reason[PE_SIMD_KERNEL_REASON_MAX];
    size_t k;

    CHECK(pe_simd_kernel_parse("auto", &parsed) == 0 &&
              parsed == PE_SIMD_KERNEL_AUTO,
          "auto did not parse");
    CHECK(pe_simd_kernel_parse("SCALAR", &parsed) == 0 &&
              parsed == PE_SIMD_KERNEL_SCALAR,
          "scalar did not parse case-insensitively");
    CHECK(pe_simd_kernel_parse("neon", &parsed) == 0 &&
              parsed == PE_SIMD_KERNEL_NEON,
          "neon did not parse");
    CHECK(pe_simd_kernel_parse("avx2", &parsed) == 0 &&
              parsed == PE_SIMD_KERNEL_AVX2,
          "avx2 did not parse");
    CHECK(pe_simd_kernel_parse("avx-512", &parsed) == 0 &&
              parsed == PE_SIMD_KERNEL_AVX512,
          "avx-512 did not parse");
    CHECK(pe_simd_kernel_parse("bogus", &parsed) != 0,
          "bogus kernel parsed");
    CHECK(pe_simd_kernel_parse(NULL, &parsed) != 0,
          "NULL kernel parsed");
    CHECK(strcmp(pe_simd_kernel_name(PE_SIMD_KERNEL_AVX512), "avx512") == 0,
          "unexpected avx512 name");
    CHECK(strcmp(pe_simd_kernel_precision(PE_SIMD_KERNEL_SCALAR),
                 "f32-strategy+f64-updates") == 0,
          "unexpected precision description");

    CHECK(pe_simd_kernel_available(PE_SIMD_KERNEL_SCALAR, reason,
                                   sizeof(reason)) == 1,
          "scalar kernel must always be available");
    CHECK(pe_simd_kernel_available(PE_SIMD_KERNEL_AUTO, reason,
                                   sizeof(reason)) == 0 &&
              reason[0] != '\0',
          "AUTO must not be an executable kernel");
    CHECK(pe_simd_kernel_available(PE_SIMD_KERNEL_COUNT, reason,
                                   sizeof(reason)) == 0 &&
              reason[0] != '\0',
          "out-of-range kernel must be unavailable");

    CHECK(pe_simd_kernel_probe(&probe) == 0, "probe failed");
    CHECK(probe.scalar_available == 1, "probe did not report scalar");
    CHECK(probe.selected >= PE_SIMD_KERNEL_SCALAR &&
              probe.selected <= PE_SIMD_KERNEL_AVX512,
          "probe selected invalid kernel");
    CHECK(probe.precision != NULL && probe.precision[0] != '\0',
          "probe did not report precision");
    CHECK(pe_simd_kernel_resolve(PE_SIMD_KERNEL_AUTO, &selected, reason,
                                 sizeof(reason)) == 0 &&
              selected == probe.selected,
          "AUTO resolution disagrees with probe");
    if (probe.avx512_available)
        CHECK(probe.selected == PE_SIMD_KERNEL_AVX512,
              "AUTO should prefer available AVX-512");
    else if (probe.avx2_available)
        CHECK(probe.selected == PE_SIMD_KERNEL_AVX2,
              "AUTO should prefer available AVX2");
    else if (probe.neon_available)
        CHECK(probe.selected == PE_SIMD_KERNEL_NEON,
              "AUTO should prefer available NEON");
    else
        CHECK(probe.selected == PE_SIMD_KERNEL_SCALAR,
              "AUTO should fall back to scalar");

    CHECK(cfg.execution.simd_kernel == PE_SIMD_KERNEL_AUTO,
          "default configuration must use AUTO");
    pe_diagnostics_clear(&diag);
    CHECK(pe_plan_resolve(&cfg, pe_config_required_caps(&cfg), &plan,
                          &diag) != PE_VALID_ERROR &&
              plan.valid == 1 && plan.simd_kernel == probe.selected,
          "plan did not record the resolved kernel");

    for (k = 0u; k < sizeof(candidate_kernels) /
                        sizeof(candidate_kernels[0]); ++k) {
        pe_simd_kernel_t kernel = candidate_kernels[k];
        pe_simd_kernel_t failed_selected = PE_SIMD_KERNEL_SCALAR;
        int available = pe_simd_kernel_available(kernel, reason,
                                                 sizeof(reason));

        if (available) {
            pe_simd_kernel_t actual = PE_SIMD_KERNEL_COUNT;
            CHECK(pe_simd_kernel_resolve(kernel, &actual, reason,
                                         sizeof(reason)) == 0 &&
                      actual == kernel,
                  "%s resolution did not return the requested kernel",
                  pe_simd_kernel_name(kernel));
            cfg.execution.simd_kernel = kernel;
            pe_diagnostics_clear(&diag);
            CHECK(pe_plan_resolve(&cfg, pe_config_required_caps(&cfg), &plan,
                                  &diag) != PE_VALID_ERROR &&
                      plan.valid == 1 && plan.simd_kernel == kernel,
                  "plan did not accept available %s kernel",
                  pe_simd_kernel_name(kernel));
        } else {
            CHECK(reason[0] != '\0', "%s unavailable without a reason",
                  pe_simd_kernel_name(kernel));
            CHECK(pe_simd_kernel_resolve(kernel, &failed_selected, reason,
                                         sizeof(reason)) != 0,
                  "unavailable %s resolved",
                  pe_simd_kernel_name(kernel));
            cfg.execution.simd_kernel = kernel;
            pe_diagnostics_clear(&diag);
            CHECK(pe_plan_resolve(&cfg, pe_config_required_caps(&cfg), &plan,
                                  &diag) == PE_VALID_ERROR &&
                      plan.valid == 0 &&
                      diag.worst == PE_VALID_ERROR,
                  "plan accepted unavailable %s kernel",
                  pe_simd_kernel_name(kernel));
            {
                const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
                pe_compute_config_t compute_cfg = {0};
                void *backend = NULL;
                CHECK(ops != NULL && ops->create != NULL,
                      "cpu_ref ops missing");
                if (ops != NULL && ops->create != NULL) {
                    compute_cfg.cpu_threads = 1;
                    compute_cfg.deterministic = 1;
                    compute_cfg.simd_kernel = kernel;
                    CHECK(ops->create(&backend, &compute_cfg) != 0 &&
                              backend == NULL,
                          "adapter instantiated unavailable %s kernel",
                          pe_simd_kernel_name(kernel));
                }
            }
        }
    }
}

static void test_dense_operations(void)
{
    const size_t counts[] = {1u, 2u, 3u, 4u, 5u, 7u, 8u, 9u, 15u, 16u,
                             17u, 31u, 32u, 33u, 63u, 64u, 65u};
    const size_t max_count = 65u;
    float *fregrets = (float *)malloc((max_count + 2u) * sizeof(float));
    float *fstrategies = (float *)malloc((max_count + 2u) * sizeof(float));
    float *fref_strategies = (float *)malloc((max_count + 2u) * sizeof(float));
    double *regrets = (double *)malloc((max_count + 2u) * sizeof(double));
    double *averages = (double *)malloc((max_count + 2u) * sizeof(double));
    double *deltas = (double *)malloc((max_count + 2u) * sizeof(double));
    double *average_deltas = (double *)malloc((max_count + 2u) * sizeof(double));
    double *ref_regrets = (double *)malloc((max_count + 2u) * sizeof(double));
    double *ref_averages = (double *)malloc((max_count + 2u) * sizeof(double));
    double *left = (double *)malloc((max_count + 2u) * sizeof(double));
    double *right = (double *)malloc((max_count + 2u) * sizeof(double));
    double *destination = (double *)malloc((max_count + 2u) * sizeof(double));
    double *ref_destination = (double *)malloc((max_count + 2u) * sizeof(double));
    size_t k;
    size_t count_index;
    int shifted = 0;

    if (!fregrets || !fstrategies || !fref_strategies || !regrets ||
        !averages || !deltas || !average_deltas || !ref_regrets ||
        !ref_averages || !left || !right || !destination ||
        !ref_destination) {
        fprintf(stderr, "allocation failed\n");
        failures++;
        goto cleanup;
    }
    /* Offset by one element to exercise unaligned vector loads/stores. */
    shifted = 1;
    fregrets += 1;
    fstrategies += 1;
    fref_strategies += 1;
    regrets += 1;
    averages += 1;
    deltas += 1;
    average_deltas += 1;
    ref_regrets += 1;
    ref_averages += 1;
    left += 1;
    right += 1;
    destination += 1;
    ref_destination += 1;

    for (size_t i = 0u; i < max_count; ++i) {
        double sign = (i % 5u == 0u) ? -1.0 : 1.0;
        double magnitude = (i % 4u == 0u) ? 1.0e-12 : 1.0 + (double)(i % 9u);
        fregrets[i] = (float)(sign * magnitude * ((i % 3u) + 0.25));
        regrets[i] = sign * magnitude;
        averages[i] = (double)(i % 7u) * 0.125 - 0.25;
        deltas[i] = ((double)((int)(i % 11u) - 5)) * 0.0625;
        average_deltas[i] = (double)(i % 5u) * 0.03125;
        left[i] = (double)((int)(i % 7u) - 3) * 0.5;
        right[i] = (double)((int)(i % 5u) - 2) * 0.25;
        destination[i] = (double)(i % 3u) * 0.5;
        ref_destination[i] = destination[i];
    }
    /* Small legal extremes: tiny/huge weighable values without overflow. */
    fregrets[2] = 1.0e-20f;
    fregrets[3] = -0.0f;
    regrets[2] = -0.0;
    deltas[2] = -0.0;

    for (count_index = 0u;
         count_index < sizeof(counts) / sizeof(counts[0]); ++count_index) {
        size_t count = counts[count_index];
        double positive = (double)pe_compute_simd_positive_sum(
            PE_SIMD_KERNEL_SCALAR, fregrets, count);
        double ref_sum = pe_compute_simd_sum(PE_SIMD_KERNEL_SCALAR, left,
                                             count);
        double ref_dot = pe_compute_simd_dot(PE_SIMD_KERNEL_SCALAR, left,
                                             right, count);

        CHECK(positive >= 0.0, "scalar positive sum went negative");
        if (positive > 0.0) {
            CHECK(pe_compute_simd_regret_match(
                      PE_SIMD_KERNEL_SCALAR, fregrets, fref_strategies, count,
                      (float)positive) == 1,
                  "scalar regret matching failed");
        } else {
            CHECK(pe_compute_simd_regret_match(
                      PE_SIMD_KERNEL_SCALAR, fregrets, fref_strategies, count,
                      (float)positive) == 0,
                  "zero positive sum must not run regret matching");
        }
        for (size_t i = 0u; i < count; ++i) {
            ref_regrets[i] = regrets[i];
            ref_averages[i] = averages[i];
            ref_destination[i] = (double)(i % 3u) * 0.5;
        }
        CHECK(pe_compute_simd_apply_uniform(
                  PE_SIMD_KERNEL_SCALAR, ref_regrets, ref_averages, deltas,
                  average_deltas, count, 1) == 1,
              "scalar clamped uniform update failed");
        CHECK(pe_compute_simd_axpy(PE_SIMD_KERNEL_SCALAR, ref_destination,
                                   left, 0.5, count) == 1,
              "scalar axpy failed");

        for (k = 0u; k < sizeof(candidate_kernels) /
                            sizeof(candidate_kernels[0]); ++k) {
            pe_simd_kernel_t kernel = candidate_kernels[k];
            double candidate_sum;
            double candidate_dot;
            double candidate_positive;
            double weighted_ref_r[65];
            double weighted_ref_a[65];
            double weighted_cand_r[65];
            double weighted_cand_a[65];
            double uniform_cand_r[65];
            double uniform_cand_a[65];

            if (!pe_simd_kernel_available(kernel, NULL, 0u))
                continue;
            candidate_positive = (double)pe_compute_simd_positive_sum(
                kernel, fregrets, count);
            CHECK(close_enough(candidate_positive, positive, 1e-5),
                  "%s positive_sum differs for count %zu: %.17g vs %.17g",
                  pe_simd_kernel_name(kernel), count, candidate_positive,
                  positive);
            if (positive > 0.0) {
                CHECK(pe_compute_simd_regret_match(
                          kernel, fregrets, fstrategies, count,
                          (float)positive) == 1,
                      "%s regret_match failed for count %zu",
                      pe_simd_kernel_name(kernel), count);
                for (size_t i = 0u; i < count; ++i)
                    CHECK(close_enough(fstrategies[i], fref_strategies[i],
                                       1e-5),
                          "%s regret_match differs at %zu (count %zu)",
                          pe_simd_kernel_name(kernel), i, count);
            } else {
                CHECK(pe_compute_simd_regret_match(
                          kernel, fregrets, fstrategies, count,
                          (float)positive) == 0,
                      "%s ran with zero positive sum",
                      pe_simd_kernel_name(kernel));
            }

            for (size_t i = 0u; i < count; ++i) {
                uniform_cand_r[i] = regrets[i];
                uniform_cand_a[i] = averages[i];
                weighted_ref_r[i] = regrets[i];
                weighted_ref_a[i] = averages[i];
                weighted_cand_r[i] = regrets[i];
                weighted_cand_a[i] = averages[i];
            }
            CHECK(pe_compute_simd_apply_uniform(
                      kernel, uniform_cand_r, uniform_cand_a, deltas,
                      average_deltas, count, 1) == 1,
                  "%s apply_uniform failed for count %zu",
                  pe_simd_kernel_name(kernel), count);
            for (size_t i = 0u; i < count; ++i) {
                CHECK(close_enough(uniform_cand_r[i], ref_regrets[i], 1e-12),
                      "%s uniform regret differs at %zu (count %zu)",
                      pe_simd_kernel_name(kernel), i, count);
                CHECK(close_enough(uniform_cand_a[i], ref_averages[i],
                                   1e-12),
                      "%s uniform average differs at %zu (count %zu)",
                      pe_simd_kernel_name(kernel), i, count);
                if (i == 2u && count > 2u)
                    CHECK(signbit(uniform_cand_r[i]) ==
                              signbit(ref_regrets[i]),
                          "%s uniform -0 sign differs at %zu",
                          pe_simd_kernel_name(kernel), i);
            }

            CHECK(pe_compute_simd_apply_weighted(
                      PE_SIMD_KERNEL_SCALAR, weighted_ref_r, weighted_ref_a,
                      deltas, average_deltas, count, 0.75, 0.5, 0.25, 1) == 1,
                  "scalar weighted update failed");
            CHECK(pe_compute_simd_apply_weighted(
                      kernel, weighted_cand_r, weighted_cand_a, deltas,
                      average_deltas, count, 0.75, 0.5, 0.25, 1) == 1,
                  "%s weighted update failed for count %zu",
                  pe_simd_kernel_name(kernel), count);
            for (size_t i = 0u; i < count; ++i) {
                CHECK(close_enough(weighted_cand_r[i], weighted_ref_r[i],
                                   1e-11),
                      "%s weighted regret differs at %zu (count %zu)",
                      pe_simd_kernel_name(kernel), i, count);
                CHECK(close_enough(weighted_cand_a[i], weighted_ref_a[i],
                                   1e-11),
                      "%s weighted average differs at %zu (count %zu)",
                      pe_simd_kernel_name(kernel), i, count);
                if (i == 2u && count > 2u)
                    CHECK(signbit(weighted_cand_r[i]) ==
                              signbit(weighted_ref_r[i]),
                          "%s weighted -0 sign differs at %zu",
                          pe_simd_kernel_name(kernel), i);
            }

            candidate_sum = pe_compute_simd_sum(kernel, left, count);
            candidate_dot = pe_compute_simd_dot(kernel, left, right, count);
            CHECK(close_enough(candidate_sum, ref_sum, 1e-10),
                  "%s sum differs for count %zu", pe_simd_kernel_name(kernel),
                  count);
            CHECK(close_enough(candidate_dot, ref_dot, 1e-10),
                  "%s dot differs for count %zu", pe_simd_kernel_name(kernel),
                  count);
            for (size_t i = 0u; i < count; ++i)
                destination[i] = (double)(i % 3u) * 0.5;
            CHECK(pe_compute_simd_axpy(kernel, destination, left, 0.5,
                                       count) == 1,
                  "%s axpy failed for count %zu",
                  pe_simd_kernel_name(kernel), count);
            for (size_t i = 0u; i < count; ++i)
                CHECK(close_enough(destination[i], ref_destination[i], 1e-12),
                      "%s axpy differs at %zu (count %zu)",
                      pe_simd_kernel_name(kernel), i, count);
        }
    }

    /* Extreme legal update factors and weights stay finite and match. */
    for (k = 0u; k < sizeof(candidate_kernels) /
                        sizeof(candidate_kernels[0]); ++k) {
        pe_simd_kernel_t kernel = candidate_kernels[k];
        double rr[5] = {1.0e12, -1.0e12, 0.0, -0.0, 3.5e-12};
        double ar[5] = {0.0, 0.0, 0.0, 0.0, 0.0};
        double rc[5] = {1.0e12, -1.0e12, 0.0, -0.0, 3.5e-12};
        double ac[5] = {0.0, 0.0, 0.0, 0.0, 0.0};
        double dd[5] = {1.0e-12, 1.0e-12, 0.0, -0.0, -1.0e-12};
        double aa[5] = {1.0e-12, 0.0, 0.0, 0.0, 1.0e12};
        if (!pe_simd_kernel_available(kernel, NULL, 0u))
            continue;
        CHECK(pe_compute_simd_apply_weighted(
                  PE_SIMD_KERNEL_SCALAR, rr, ar, dd, aa, 5u, 1.0e-6, 2.0e-6,
                  0.5, 1) == 1,
              "scalar extreme weighted update failed");
        CHECK(pe_compute_simd_apply_weighted(
                  kernel, rc, ac, dd, aa, 5u, 1.0e-6, 2.0e-6, 0.5, 1) == 1,
              "%s extreme weighted update failed",
              pe_simd_kernel_name(kernel));
        for (size_t i = 0u; i < 5u; ++i) {
            CHECK(isfinite(rc[i]) && isfinite(ac[i]) &&
                      close_enough(rc[i], rr[i], 1e-10) &&
                      close_enough(ac[i], ar[i], 1e-10),
                  "%s extreme weighted value differs at %zu",
                  pe_simd_kernel_name(kernel), i);
        }
    }

cleanup:
    if (shifted) {
        free(fregrets - 1);
        free(fstrategies - 1);
        free(fref_strategies - 1);
        free(regrets - 1);
        free(averages - 1);
        free(deltas - 1);
        free(average_deltas - 1);
        free(ref_regrets - 1);
        free(ref_averages - 1);
        free(left - 1);
        free(right - 1);
        free(destination - 1);
        free(ref_destination - 1);
    } else {
        free(fregrets);
        free(fstrategies);
        free(fref_strategies);
        free(regrets);
        free(averages);
        free(deltas);
        free(average_deltas);
        free(ref_regrets);
        free(ref_averages);
        free(left);
        free(right);
        free(destination);
        free(ref_destination);
    }
}

static int init_storage(const pe_storage_ops_t *storage_ops, void *storage,
                        pe_infoset_id_t id, uint16_t actions,
                        pe_combo_count_t combos)
{
    double *regrets;
    double *averages;
    size_t length;
    size_t count = (size_t)actions * (size_t)combos;

    regrets = storage_ops->values(storage, id, PE_VALUES_REGRET, &length);
    if (!regrets || length != count)
        return -1;
    averages = storage_ops->values(storage, id, PE_VALUES_AVERAGE, &length);
    if (!averages || length != count)
        return -1;
    for (size_t i = 0u; i < count; ++i) {
        regrets[i] = (double)((int)(i % 7u) - 3) * 1.25;
        averages[i] = (double)(i % 5u) * 0.25;
    }
    return 0;
}

static int run_update_mode(const pe_compute_ops_t *ops,
                           pe_simd_kernel_t kernel,
                           pe_regret_mode_t regret_mode,
                           pe_averaging_mode_t averaging_mode,
                           uint64_t iteration, double *out_regrets,
                           double *out_averages, size_t *out_values)
{
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t cfg = {0};
    pe_update_batch_t batch = {0};
    void *storage = NULL;
    void *backend = NULL;
    pe_infoset_id_t id0;
    pe_infoset_id_t id1;
    double *deltas0;
    double *average0;
    double *deltas1;
    double *average1;
    const double *regrets0;
    const double *average_regrets0;
    size_t length0;
    const double *regrets1;
    const double *average_regrets1;
    size_t length1;
    int result = -1;

    if (!storage_ops || !storage_ops->create ||
        storage_ops->create(&storage, 1u) != 0 || !storage)
        return -1;
    id0 = storage_ops->resolve(storage, UINT64_C(0x5100), 3u, 5u,
                               PE_STREET_UNKNOWN);
    id1 = storage_ops->resolve(storage, UINT64_C(0x5101), 2u, 3u,
                               PE_STREET_UNKNOWN);
    if (id0 == PE_INFOSET_ID_INVALID || id1 == PE_INFOSET_ID_INVALID ||
        init_storage(storage_ops, storage, id0, 3u, 5u) != 0 ||
        init_storage(storage_ops, storage, id1, 2u, 3u) != 0)
        goto cleanup;
    if (pe_update_batch_soa_begin_group(&batch, id0, 3u, 5u, &deltas0,
                                        &average0) != 0 ||
        pe_update_batch_soa_begin_group(&batch, id1, 2u, 3u, &deltas1,
                                        &average1) != 0)
        goto cleanup;
    for (size_t i = 0u; i < 15u; ++i) {
        deltas0[i] = ((double)((int)(i % 9u) - 4)) * 0.2;
        average0[i] = (double)(i % 6u) * 0.125;
    }
    for (size_t i = 0u; i < 6u; ++i) {
        deltas1[i] = ((double)((int)(i % 5u) - 2)) * 0.3;
        average1[i] = (double)(i + 1u) * 0.25;
    }
    batch.iteration = iteration;
    cfg.cpu_threads = 1;
    cfg.deterministic = 1;
    cfg.simd_kernel = kernel;
    cfg.storage = storage_ops;
    cfg.storage_self = storage;
    cfg.regret_mode = regret_mode;
    cfg.averaging_mode = averaging_mode;
    cfg.dcfr_alpha = 1.5;
    cfg.dcfr_beta = 0.0;
    cfg.dcfr_gamma = 2.0;
    cfg.dcfr_schedule = PE_DCFR_SCHEDULE_FIXED;
    if (!ops || !ops->create || ops->create(&backend, &cfg) != 0 || !backend)
        goto cleanup;
    if (ops->apply_update_batch(backend, &batch) != 0)
        goto cleanup;
    regrets0 = storage_ops->values_const(storage, id0, PE_VALUES_REGRET,
                                         &length0);
    average_regrets0 = storage_ops->values_const(
        storage, id0, PE_VALUES_AVERAGE, &length0);
    regrets1 = storage_ops->values_const(storage, id1, PE_VALUES_REGRET,
                                         &length1);
    average_regrets1 = storage_ops->values_const(
        storage, id1, PE_VALUES_AVERAGE, &length1);
    if (!regrets0 || !average_regrets0 || !regrets1 || !average_regrets1 ||
        length0 != 15u || length1 != 6u)
        goto cleanup;
    if (out_regrets)
        memcpy(out_regrets, regrets0, 15u * sizeof(double));
    if (out_regrets)
        memcpy(out_regrets + 15u, regrets1, 6u * sizeof(double));
    if (out_averages)
        memcpy(out_averages, average_regrets0, 15u * sizeof(double));
    if (out_averages)
        memcpy(out_averages + 15u, average_regrets1, 6u * sizeof(double));
    if (out_values)
        *out_values = 21u;
    result = 0;

cleanup:
    if (backend && ops && ops->destroy)
        ops->destroy(backend);
    pe_update_batch_destroy(&batch);
    if (storage && storage_ops && storage_ops->destroy)
        storage_ops->destroy(storage);
    return result;
}

static void test_full_cfr_plus_and_dcfr_updates(void)
{
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const pe_simd_kernel_t cases[] = {
        PE_SIMD_KERNEL_SCALAR,
        PE_SIMD_KERNEL_NEON,
        PE_SIMD_KERNEL_AVX2,
        PE_SIMD_KERNEL_AVX512
    };

    CHECK(ops != NULL && ops->create != NULL && ops->destroy != NULL &&
              ops->apply_update_batch != NULL,
          "cpu_ref compute ops incomplete");
    if (!ops)
        return;
    for (size_t k = 0u; k < sizeof(cases) / sizeof(cases[0]); ++k) {
        pe_simd_kernel_t kernel = cases[k];
        double ref_r[21];
        double ref_a[21];
        double cand_r[21];
        double cand_a[21];
        size_t count = 0u;

        if (!pe_simd_kernel_available(kernel, NULL, 0u))
            continue;
        CHECK(run_update_mode(ops, kernel, PE_REGRET_PLUS, PE_AVG_UNIFORM,
                              1u, ref_r, ref_a, &count) == 0,
              "%s CFR+ scalar reference update failed",
              pe_simd_kernel_name(kernel));
        {
            double other_r[21];
            double other_a[21];
            size_t other_count = 0u;
            CHECK(run_update_mode(ops, PE_SIMD_KERNEL_SCALAR,
                                  PE_REGRET_PLUS, PE_AVG_UNIFORM, 1u,
                                  other_r, other_a, &other_count) == 0,
                  "CFR+ scalar oracle update failed");
            for (size_t i = 0u; i < 21u; ++i) {
                CHECK(close_enough(ref_r[i], other_r[i], 1e-12),
                      "%s CFR+ regret differs at %zu",
                      pe_simd_kernel_name(kernel), i);
                CHECK(close_enough(ref_a[i], other_a[i], 1e-12),
                      "%s CFR+ average differs at %zu",
                      pe_simd_kernel_name(kernel), i);
            }
            CHECK(count == other_count && count == 21u,
                  "CFR+ output count mismatch");
        }
        CHECK(run_update_mode(ops, kernel, PE_REGRET_DCFR, PE_AVG_POWER,
                              4u, cand_r, cand_a, &count) == 0,
              "%s DCFR update failed", pe_simd_kernel_name(kernel));
        {
            double dcfr_r[21];
            double dcfr_a[21];
            size_t dcfr_count = 0u;
            CHECK(run_update_mode(ops, PE_SIMD_KERNEL_SCALAR,
                                  PE_REGRET_DCFR, PE_AVG_POWER, 4u,
                                  dcfr_r, dcfr_a, &dcfr_count) == 0,
                  "DCFR scalar oracle update failed");
            for (size_t i = 0u; i < 21u; ++i) {
                CHECK(close_enough(cand_r[i], dcfr_r[i], 1e-11),
                      "%s DCFR regret differs at %zu",
                      pe_simd_kernel_name(kernel), i);
                CHECK(close_enough(cand_a[i], dcfr_a[i], 1e-11),
                      "%s DCFR average differs at %zu",
                      pe_simd_kernel_name(kernel), i);
            }
            CHECK(count == dcfr_count && count == 21u,
                  "DCFR output count mismatch");
        }
    }
}

static void test_strategy_batch_ragged(void)
{
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const uint32_t offsets[] = {0u, 1u, 3u, 6u, 10u, 15u, 24u};
    const uint16_t actions[] = {1u, 2u, 3u, 4u, 5u, 9u};
    float regrets[24];
    float scalar_strategies[24];
    float candidate_strategies[24];
    pe_infoset_batch_t input;
    pe_strategy_batch_t output;
    const pe_simd_kernel_t cases[] = {
        PE_SIMD_KERNEL_NEON, PE_SIMD_KERNEL_AVX2, PE_SIMD_KERNEL_AVX512
    };

    for (size_t i = 0u; i < 24u; ++i)
        regrets[i] = (i % 4u == 0u) ? -1.0f * (float)(i % 5u)
                                   : (float)((i % 5u) + 1u) * 0.125f;
    /* One all-negative span exercises uniform fallback. */
    regrets[15] = -0.5f;
    regrets[16] = -0.25f;
    input.count = 6u;
    input.offsets = offsets;
    input.action_counts = actions;
    input.regrets = regrets;
    output.offsets = offsets;
    output.capacity = 24u;
    output.strategies = scalar_strategies;
    CHECK(ops->strategy_batch != NULL, "cpu_ref strategy_batch missing");
    if (!ops->strategy_batch)
        return;
    {
        pe_compute_config_t cfg = {0};
        void *scalar_backend = NULL;
        void *candidate_backend = NULL;
        cfg.cpu_threads = 1;
        cfg.deterministic = 1;
        cfg.simd_kernel = PE_SIMD_KERNEL_SCALAR;
        CHECK(ops->create(&scalar_backend, &cfg) == 0 && scalar_backend,
              "scalar strategy backend creation failed");
        if (!scalar_backend)
            return;
        CHECK(ops->strategy_batch(scalar_backend, &input, &output) == 0,
              "scalar strategy_batch failed");
        for (size_t k = 0u; k < sizeof(cases) / sizeof(cases[0]); ++k) {
            pe_simd_kernel_t kernel = cases[k];
            if (!pe_simd_kernel_available(kernel, NULL, 0u))
                continue;
            memset(candidate_strategies, 0xA5,
                   sizeof(candidate_strategies));
            cfg.simd_kernel = kernel;
            CHECK(ops->create(&candidate_backend, &cfg) == 0 &&
                      candidate_backend,
                  "%s strategy backend creation failed",
                  pe_simd_kernel_name(kernel));
            if (!candidate_backend)
                continue;
            output.strategies = candidate_strategies;
            CHECK(ops->strategy_batch(candidate_backend, &input, &output) == 0,
                  "%s strategy_batch failed", pe_simd_kernel_name(kernel));
            for (size_t i = 0u; i < 24u; ++i)
                CHECK(close_enough(candidate_strategies[i],
                                   scalar_strategies[i], 1e-6),
                      "%s strategy differs at %zu",
                      pe_simd_kernel_name(kernel), i);
            ops->destroy(candidate_backend);
            candidate_backend = NULL;
        }
        ops->destroy(scalar_backend);
    }
}

static void test_unavailable_kernels_fail_before_write(void)
{
    const pe_simd_kernel_t cases[] = {
        PE_SIMD_KERNEL_NEON, PE_SIMD_KERNEL_AVX2, PE_SIMD_KERNEL_AVX512
    };
    float fvalues[4] = {1.0f, 2.0f, 3.0f, 4.0f};
    float fout[4] = {9.0f, 9.0f, 9.0f, 9.0f};
    double r[4] = {1.0, 2.0, 3.0, 4.0};
    double a[4] = {5.0, 6.0, 7.0, 8.0};
    double d[4] = {0.1, 0.2, 0.3, 0.4};
    double ad[4] = {1.0, 1.0, 1.0, 1.0};
    double dst[4] = {10.0, 20.0, 30.0, 40.0};

    for (size_t k = 0u; k < sizeof(cases) / sizeof(cases[0]); ++k) {
        pe_simd_kernel_t kernel = cases[k];
        double old_r[4];
        double old_a[4];
        double old_dst[4];
        if (pe_simd_kernel_available(kernel, NULL, 0u))
            continue;
        memcpy(old_r, r, sizeof(r));
        memcpy(old_a, a, sizeof(a));
        memcpy(old_dst, dst, sizeof(dst));
        CHECK(pe_compute_simd_positive_sum(kernel, fvalues, 4u) == 0.0f,
              "unavailable %s positive_sum returned data",
              pe_simd_kernel_name(kernel));
        CHECK(pe_compute_simd_regret_match(kernel, fvalues, fout, 4u, 10.0f) ==
                  0,
              "unavailable %s regret_match ran",
              pe_simd_kernel_name(kernel));
        CHECK(fout[0] == 9.0f && fout[3] == 9.0f,
              "unavailable %s regret_match wrote output",
              pe_simd_kernel_name(kernel));
        CHECK(pe_compute_simd_apply_uniform(kernel, r, a, d, ad, 4u, 1) == 0,
              "unavailable %s apply_uniform ran",
              pe_simd_kernel_name(kernel));
        CHECK(memcmp(r, old_r, sizeof(r)) == 0 &&
                  memcmp(a, old_a, sizeof(a)) == 0,
              "unavailable %s apply_uniform wrote output",
              pe_simd_kernel_name(kernel));
        CHECK(pe_compute_simd_apply_weighted(kernel, r, a, d, ad, 4u, 0.5,
                                             0.25, 1.0, 1) == 0,
              "unavailable %s apply_weighted ran",
              pe_simd_kernel_name(kernel));
        CHECK(memcmp(r, old_r, sizeof(r)) == 0 &&
                  memcmp(a, old_a, sizeof(a)) == 0,
              "unavailable %s apply_weighted wrote output",
              pe_simd_kernel_name(kernel));
        CHECK(pe_compute_simd_sum(kernel, r, 4u) == 0.0,
              "unavailable %s sum returned data",
              pe_simd_kernel_name(kernel));
        CHECK(pe_compute_simd_dot(kernel, r, a, 4u) == 0.0,
              "unavailable %s dot returned data",
              pe_simd_kernel_name(kernel));
        CHECK(pe_compute_simd_axpy(kernel, dst, r, 2.0, 4u) == 0,
              "unavailable %s axpy ran",
              pe_simd_kernel_name(kernel));
        CHECK(memcmp(dst, old_dst, sizeof(dst)) == 0,
              "unavailable %s axpy wrote output",
              pe_simd_kernel_name(kernel));
    }
}

static void test_zero_reach_and_zero_weights(void)
{
    const pe_simd_kernel_t cases[] = {
        PE_SIMD_KERNEL_SCALAR, PE_SIMD_KERNEL_NEON,
        PE_SIMD_KERNEL_AVX2, PE_SIMD_KERNEL_AVX512
    };
    double zeros[7] = {0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0};
    double destination[7];
    double source[7];
    double regrets[7] = {-1.0, 0.0, 1.0, -0.0, 2.0, -3.0, 4.0};
    double averages[7] = {1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0};
    double deltas[7] = {0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0};
    double reference_r[7];
    double reference_a[7];

    for (size_t i = 0u; i < 7u; ++i) {
        destination[i] = (double)i + 0.5;
        source[i] = 0.0;
    }
    memcpy(reference_r, regrets, sizeof(regrets));
    memcpy(reference_a, averages, sizeof(averages));
    CHECK(pe_compute_simd_apply_weighted(
              PE_SIMD_KERNEL_SCALAR, reference_r, reference_a, deltas,
              zeros, 7u, 0.0, 0.0, 0.0, 1) == 1,
          "scalar zero-weight update failed");
    for (size_t k = 0u; k < sizeof(cases) / sizeof(cases[0]); ++k) {
        pe_simd_kernel_t kernel = cases[k];
        double candidate_r[7];
        double candidate_a[7];
        float fzero[7] = {0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f};
        float fout[7];
        double candidate_dst[7];

        if (!pe_simd_kernel_available(kernel, NULL, 0u))
            continue;
        memcpy(candidate_r, regrets, sizeof(regrets));
        memcpy(candidate_a, averages, sizeof(averages));
        CHECK(pe_compute_simd_positive_sum(kernel, fzero, 7u) == 0.0f,
              "%s zero positive sum was not zero",
              pe_simd_kernel_name(kernel));
        CHECK(pe_compute_simd_regret_match(kernel, fzero, fout, 7u, 0.0f) ==
                  0,
              "%s zero-regret matching must return unavailable",
              pe_simd_kernel_name(kernel));
        CHECK(pe_compute_simd_sum(kernel, zeros, 7u) == 0.0,
              "%s zero sum was not zero", pe_simd_kernel_name(kernel));
        CHECK(pe_compute_simd_dot(kernel, zeros, zeros, 7u) == 0.0,
              "%s zero dot was not zero", pe_simd_kernel_name(kernel));
        memcpy(candidate_dst, destination, sizeof(destination));
        CHECK(pe_compute_simd_axpy(kernel, candidate_dst, zeros, 2.0, 7u) ==
                  1,
              "%s zero-reach axpy failed", pe_simd_kernel_name(kernel));
        for (size_t i = 0u; i < 7u; ++i)
            CHECK(candidate_dst[i] == destination[i],
                  "%s zero-reach axpy changed destination %zu",
                  pe_simd_kernel_name(kernel), i);
        memcpy(candidate_dst, destination, sizeof(destination));
        CHECK(pe_compute_simd_axpy(kernel, candidate_dst, source, 0.0, 7u) ==
                  1,
              "%s zero-scale axpy failed", pe_simd_kernel_name(kernel));
        for (size_t i = 0u; i < 7u; ++i)
            CHECK(candidate_dst[i] == destination[i],
                  "%s zero-scale axpy changed destination %zu",
                  pe_simd_kernel_name(kernel), i);
        CHECK(pe_compute_simd_apply_weighted(
                  kernel, candidate_r, candidate_a, deltas, zeros, 7u,
                  0.0, 0.0, 0.0, 1) == 1,
              "%s zero-weight update failed",
              pe_simd_kernel_name(kernel));
        for (size_t i = 0u; i < 7u; ++i)
            CHECK(candidate_r[i] == reference_r[i] &&
                      candidate_a[i] == reference_a[i],
                  "%s zero-weight update differs at %zu",
                  pe_simd_kernel_name(kernel), i);
    }
}

int main(void)
{
    pe_simd_kernel_probe_t probe;

    test_selection_and_plan();
    test_dense_operations();
    test_full_cfr_plus_and_dcfr_updates();
    test_strategy_batch_ragged();
    test_unavailable_kernels_fail_before_write();
    test_zero_reach_and_zero_weights();

    if (pe_simd_kernel_probe(&probe) == 0) {
        printf("solver_simd per_isa scalar=verified neon=%s avx2=%s "
               "avx512=%s selected=%s precision=%s\n",
               probe.neon_available ? "verified" : "unavailable",
               probe.avx2_available ? "verified" : "unavailable",
               probe.avx512_available ? "verified" : "unavailable",
               pe_simd_kernel_name(probe.selected), probe.precision);
    }
    if (failures != 0) {
        fprintf(stderr, "%d failure(s)\n", failures);
        return 1;
    }
    printf("compute_simd: ok\n");
    return 0;
}
