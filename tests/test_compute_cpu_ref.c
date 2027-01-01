/*
 * test_compute_cpu_ref.c - GPU-01: reference backend contract
 */

#include <poker_eval/solver/pe_compute.h>

#include <math.h>
#include <stdio.h>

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

static void test_reference_contract(void)
{
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t cfg = {1, 1, 0u, 0u, 1u, storage_ops, NULL};
    void *storage = NULL;
    void *backend = NULL;
    pe_update_batch_t batch = {0};
    pe_infoset_id_t id;
    const double *regrets;
    const double *average;
    size_t length;
    uint64_t caps;

    CHECK(ops != NULL && ops->name != NULL, "cpu_ref did not register");
    if (ops == NULL)
        return;
    CHECK(ops->name[0] == 'c' && ops->name[4] == 'r',
          "unexpected cpu_ref name");
    caps = ops->capabilities(NULL);
    CHECK((caps & PE_CAP_DETERMINISTIC) != 0u,
          "cpu_ref must advertise deterministic execution");
    CHECK((caps & (PE_CAP_GPU_TERMINAL_EVAL | PE_CAP_GPU_VECTOR_SHOWDOWN |
                   PE_CAP_GPU_REGRET_UPDATE | PE_CAP_GPU_TRAVERSAL)) == 0u,
          "cpu_ref must not advertise GPU capabilities");
    CHECK((caps & PE_CAP_CPU_PARALLEL) == 0u,
          "cpu_ref must not advertise CPU parallelism");

    CHECK(storage_ops->create(&storage, 1u) == 0, "storage creation failed");
    if (storage == NULL)
        return;
    cfg.storage_self = storage;
    id = storage_ops->resolve(storage, 0xBEEF, 2u, 2u, PE_STREET_UNKNOWN);
    CHECK(id != PE_INFOSET_ID_INVALID, "infoset resolution failed");
    CHECK(ops->create(&backend, &cfg) == 0 && backend != NULL,
          "cpu_ref creation failed");
    if (backend != NULL) {
        CHECK(pe_update_batch_push(&batch,
                                   (pe_update_t){id, 1u, 1u, 1.5, 2.5}) == 0,
              "update push failed");
        CHECK(ops->apply_update_batch(backend, &batch) == 0,
              "reference update failed");
        regrets = storage_ops->values(storage, id, PE_VALUES_REGRET,
                                      &length);
        average = storage_ops->values_const(storage, id, PE_VALUES_AVERAGE,
                                            &length);
        CHECK(regrets != NULL && average != NULL && regrets[3] == 1.5 &&
                  average[3] == 2.5,
              "reference update did not reach storage");
        CHECK(ops->sync(backend) == 0, "reference sync failed");
        ops->destroy(backend);
    }
    pe_update_batch_destroy(&batch);
    storage_ops->destroy(storage);
}

static void test_regret_and_average_modes(void)
{
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t plus_cfg = {
        .cpu_threads = 1,
        .deterministic = 1,
        .storage = storage_ops,
        .regret_mode = PE_REGRET_PLUS,
        .averaging_mode = PE_AVG_UNIFORM
    };
    pe_compute_config_t dcfr_cfg = {
        .cpu_threads = 1,
        .deterministic = 1,
        .storage = storage_ops,
        .regret_mode = PE_REGRET_DCFR,
        .averaging_mode = PE_AVG_POWER,
        .dcfr_alpha = 1.5,
        .dcfr_beta = 0.0,
        .dcfr_gamma = 2.0
    };
    pe_update_batch_t batch = {0};
    void *storage = NULL;
    void *backend = NULL;
    pe_infoset_id_t id;
    double *regrets;
    const double *average;
    size_t length;

    CHECK(storage_ops->create(&storage, 1u) == 0 && storage,
          "mode test storage creation failed");
    if (!storage)
        return;
    plus_cfg.storage_self = storage;
    id = storage_ops->resolve(storage, 0xA11CEu, 2u, 1u, PE_STREET_UNKNOWN);
    CHECK(id != PE_INFOSET_ID_INVALID, "CFR+ infoset resolution failed");
    CHECK(ops->create(&backend, &plus_cfg) == 0 && backend,
          "CFR+ backend creation failed");
    if (backend) {
        batch.iteration = 1u;
        CHECK(pe_update_batch_push(&batch,
                                   (pe_update_t){id, 1u, 0u, -2.0, 1.0}) == 0,
              "CFR+ update push failed");
        CHECK(ops->apply_update_batch(backend, &batch) == 0,
              "CFR+ update failed");
        regrets = storage_ops->values(storage, id, PE_VALUES_REGRET,
                                      &length);
        average = storage_ops->values_const(storage, id, PE_VALUES_AVERAGE,
                                            &length);
        CHECK(regrets && average && regrets[1] == 0.0 && average[1] == 1.0,
              "CFR+ did not clamp regret or preserve average update");
        ops->destroy(backend);
    }
    pe_update_batch_clear(&batch);
    storage_ops->destroy(storage);
    storage = NULL;
    backend = NULL;

    CHECK(storage_ops->create(&storage, 1u) == 0 && storage,
          "DCFR storage creation failed");
    if (!storage) {
        pe_update_batch_destroy(&batch);
        return;
    }
    dcfr_cfg.storage_self = storage;
    id = storage_ops->resolve(storage, 0xDCFEu, 2u, 1u, PE_STREET_UNKNOWN);
    CHECK(id != PE_INFOSET_ID_INVALID, "DCFR infoset resolution failed");
    regrets = storage_ops->values(storage, id, PE_VALUES_REGRET, &length);
    CHECK(regrets != NULL && length == 2u, "DCFR regret storage unavailable");
    if (regrets)
        regrets[0] = 8.0;
    CHECK(ops->create(&backend, &dcfr_cfg) == 0 && backend,
          "DCFR backend creation failed");
    if (backend) {
        batch.iteration = 1u;
        CHECK(pe_update_batch_push(&batch,
                                   (pe_update_t){id, 0u, 0u, 0.0, 4.0}) == 0,
              "DCFR update push failed");
        CHECK(ops->apply_update_batch(backend, &batch) == 0,
              "DCFR update failed");
        regrets = storage_ops->values(storage, id, PE_VALUES_REGRET,
                                      &length);
        average = storage_ops->values_const(storage, id, PE_VALUES_AVERAGE,
                                            &length);
        CHECK(regrets && average && fabs(regrets[0] - 4.0) < 1e-12 &&
                  fabs(average[0] - 1.0) < 1e-12,
              "DCFR did not discount regret and power-weight average");
        ops->destroy(backend);
    }
    pe_update_batch_destroy(&batch);
    storage_ops->destroy(storage);
}

static void test_lcfr_weights_regret_and_average_by_iteration(void)
{
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t cfg = {
        .cpu_threads = 1,
        .deterministic = 1,
        .storage = storage_ops,
        .regret_mode = PE_REGRET_LINEAR,
        .averaging_mode = PE_AVG_LINEAR
    };
    pe_update_batch_t batch = {0};
    void *storage = NULL;
    void *backend = NULL;
    pe_infoset_id_t id;
    const double *regrets;
    const double *average;
    size_t length;

    CHECK(storage_ops->create(&storage, 1u) == 0 && storage,
          "LCFR storage creation failed");
    if (!storage)
        return;
    cfg.storage_self = storage;
    id = storage_ops->resolve(storage, 0x1CF0u, 2u, 1u, PE_STREET_UNKNOWN);
    CHECK(id != PE_INFOSET_ID_INVALID, "LCFR infoset resolution failed");
    CHECK(ops->create(&backend, &cfg) == 0 && backend,
          "LCFR reference adapter creation failed");
    if (backend) {
        batch.iteration = 2u;
        CHECK(pe_update_batch_push(&batch,
                                   (pe_update_t){id, 0u, 0u, 1.5, 2.0}) == 0,
              "LCFR update push failed");
        CHECK(ops->apply_update_batch(backend, &batch) == 0,
              "LCFR update failed");
        regrets = storage_ops->values(storage, id, PE_VALUES_REGRET, &length);
        average = storage_ops->values_const(storage, id, PE_VALUES_AVERAGE,
                                            &length);
        CHECK(regrets && average && fabs(regrets[0] - 3.0) < 1e-12 &&
                  fabs(average[0] - 4.0) < 1e-12,
              "LCFR did not multiply regret and average contributions by t");
        batch.iteration = 3u;
        batch.count = 0u;
        CHECK(pe_update_batch_push(&batch,
                                   (pe_update_t){id, 0u, 0u, -2.0, 0.5}) == 0,
              "LCFR second update push failed");
        CHECK(ops->apply_update_batch(backend, &batch) == 0,
              "LCFR second update failed");
        regrets = storage_ops->values(storage, id, PE_VALUES_REGRET, &length);
        average = storage_ops->values_const(storage, id, PE_VALUES_AVERAGE,
                                            &length);
        CHECK(regrets && average && fabs(regrets[0] + 3.0) < 1e-12 &&
                  fabs(average[0] - 5.5) < 1e-12,
              "LCFR must retain signed weighted regret and average");
        ops->destroy(backend);
    }
    pe_update_batch_destroy(&batch);
    storage_ops->destroy(storage);
}

static void test_soa_update_reaches_storage(void)
{
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t cfg = {
        .cpu_threads = 1,
        .deterministic = 1,
        .storage = storage_ops,
        .averaging_mode = PE_AVG_UNIFORM
    };
    pe_update_batch_t batch = {0};
    void *storage = NULL;
    void *backend = NULL;
    pe_infoset_id_t id;
    double *deltas;
    double *averages;
    const double *regrets;
    const double *average;
    size_t length;

    CHECK(storage_ops->create(&storage, 1u) == 0 && storage,
          "SoA storage creation failed");
    if (!storage)
        return;
    cfg.storage_self = storage;
    id = storage_ops->resolve(storage, 0x50Au, 2u, 3u, PE_STREET_UNKNOWN);
    CHECK(id != PE_INFOSET_ID_INVALID, "SoA infoset resolution failed");
    CHECK(pe_update_batch_soa_begin_group(
              &batch, id, 2u, 3u, &deltas, &averages) == 0,
          "SoA group creation failed");
    if (deltas == NULL || averages == NULL)
        goto cleanup;
    for (size_t i = 0u; i < 6u; ++i)
    {
        deltas[i] = (double)i + 0.5;
        averages[i] = (double)i + 10.5;
    }
    batch.iteration = 1u;
    CHECK(ops->create(&backend, &cfg) == 0 && backend,
          "SoA reference backend creation failed");
    if (!backend)
        goto cleanup;
    CHECK(ops->apply_update_batch(backend, &batch) == 0,
          "SoA reference update failed");
    regrets = storage_ops->values_const(storage, id, PE_VALUES_REGRET,
                                        &length);
    average = storage_ops->values_const(storage, id, PE_VALUES_AVERAGE,
                                        &length);
    CHECK(regrets != NULL && average != NULL && length == 6u,
          "SoA storage output is incomplete");
    if (regrets != NULL && average != NULL)
        for (size_t i = 0u; i < 6u; ++i)
            CHECK(fabs(regrets[i] - deltas[i]) < 1e-12 &&
                      fabs(average[i] - averages[i]) < 1e-12,
                  "SoA value %zu was not applied", i);

cleanup:
    if (backend)
        ops->destroy(backend);
    pe_update_batch_destroy(&batch);
    storage_ops->destroy(storage);
}

static void test_vad_updates_and_persists_global_state(void)
{
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t cfg = {
        .cpu_threads = 1,
        .deterministic = 1,
        .storage = storage_ops,
        .regret_mode = PE_REGRET_VAD,
        .averaging_mode = PE_AVG_QUADRATIC,
        .vad_warmup_iterations = 0u
    };
    pe_update_batch_t batch = {0};
    void *storage = NULL;
    void *backend = NULL;
    pe_infoset_id_t id;
    double *deltas;
    double *averages;
    const double *regrets;
    const double *average;
    const double *policy;
    const double *state;
    double weight = 0.5 * sqrt(1.5);
    size_t length = 0u;

    CHECK(storage_ops->create(&storage, 1u) == 0 && storage,
          "VAD storage creation failed");
    if (!storage)
        return;
    cfg.storage_self = storage;
    id = storage_ops->resolve(storage, 0x51Au, 2u, 1u, PE_STREET_UNKNOWN);
    CHECK(id == 0u, "VAD first infoset must own the checkpointed state slot");
    CHECK(pe_update_batch_soa_begin_group(&batch, id, 2u, 1u,
                                          &deltas, &averages) == 0,
          "VAD SoA group creation failed");
    if (!deltas || !averages)
        goto cleanup;
    deltas[0] = 1.0;
    deltas[1] = -1.0;
    averages[0] = 0.25;
    averages[1] = 0.75;
    batch.iteration = 1u;
    CHECK(ops->create(&backend, &cfg) == 0 && backend,
          "VAD reference backend creation failed");
    if (!backend)
        goto cleanup;
    CHECK(ops->apply_update_batch(backend, &batch) == 0,
          "VAD reference update failed");
    regrets = storage_ops->values_const(storage, id, PE_VALUES_REGRET, &length);
    average = storage_ops->values_const(storage, id, PE_VALUES_AVERAGE, NULL);
    policy = storage_ops->values_const(storage, id, PE_VALUES_CURRENT, NULL);
    state = storage_ops->values_const(storage, id, PE_VALUES_ALGORITHM_STATE, NULL);
    CHECK(regrets && average && policy && state && length == 2u,
          "VAD did not persist all algorithm arrays");
    if (regrets && average && policy && state)
    {
        CHECK(fabs(regrets[0] - 1.1) < 1e-12 &&
                  fabs(regrets[1] + 1.0) < 1e-12,
              "VAD signed regret update or positive boost is incorrect");
        CHECK(fabs(policy[0] - 1.0) < 1e-12 && policy[1] == 0.0,
              "VAD predicted policy was not stored for the next traversal");
        CHECK(fabs(average[0] - 0.25 * weight) < 1e-12 &&
                  fabs(average[1] - 0.75 * weight) < 1e-12,
              "VAD adaptive policy averaging is incorrect");
        CHECK(fabs(state[0] - 1.0) < 1e-12,
              "VAD global EWMA was not persisted through storage");
    }

    if (backend)
    {
        ops->destroy(backend);
        backend = NULL;
    }
    deltas[0] = 0.0;
    deltas[1] = 0.0;
    averages[0] = 0.0;
    averages[1] = 0.0;
    batch.iteration = 2u;
    CHECK(ops->create(&backend, &cfg) == 0 && backend,
          "VAD backend recreation failed");
    if (backend)
    {
        CHECK(ops->apply_update_batch(backend, &batch) == 0,
              "VAD resumed update failed");
        state = storage_ops->values_const(storage, id, PE_VALUES_ALGORITHM_STATE, NULL);
        CHECK(state && fabs(state[0] - 0.9) < 1e-12,
              "VAD EWMA did not continue after backend restart");
    }

cleanup:
    if (backend)
        ops->destroy(backend);
    pe_update_batch_destroy(&batch);
    storage_ops->destroy(storage);
}

/* Small scalar recurrences below are deliberately written independently of
   the production domain helpers. They verify the adapter's iteration order,
   policy projection, averaging and persisted VAD state end to end. */
static void test_wop_iterations_match_scalar_reference(void)
{
    static const double deltas[4][2] = {
        {1.0, -0.5}, {-0.25, 1.5}, {0.75, -1.0}, {-1.25, 0.5}
    };
    static const double average_deltas[4][2] = {
        {0.4, 0.6}, {0.2, 0.8}, {0.7, 0.3}, {0.5, 0.5}
    };
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t cfg = {
        .cpu_threads = 1,
        .deterministic = 1,
        .storage = storage_ops,
        .regret_mode = PE_REGRET_WOP,
        .averaging_mode = PE_AVG_QUADRATIC,
        .wop_warmup_iterations = 0u
    };
    pe_update_batch_t batch = {0};
    pe_infoset_id_t id;
    void *storage = NULL;
    void *backend = NULL;
    double *batch_deltas = NULL;
    double *batch_average_deltas = NULL;
    double expected_regrets[2] = {2.0, -3.0};
    double expected_average[2] = {0.0, 0.0};
    unsigned iteration;
    size_t action;

    CHECK(storage_ops->create(&storage, 1u) == 0 && storage,
          "WOP scalar-reference storage creation failed");
    if (!storage)
        return;
    cfg.storage_self = storage;
    id = storage_ops->resolve(storage, 0xB00Fu, 2u, 1u, PE_STREET_UNKNOWN);
    CHECK(id != PE_INFOSET_ID_INVALID,
          "WOP scalar-reference infoset resolution failed");
    if (id == PE_INFOSET_ID_INVALID)
        goto cleanup;
    {
        double *stored = storage_ops->values(storage, id, PE_VALUES_REGRET,
                                             NULL);
        CHECK(stored != NULL, "WOP scalar-reference regrets unavailable");
        if (stored)
        {
            stored[0] = expected_regrets[0];
            stored[1] = expected_regrets[1];
        }
    }
    CHECK(pe_update_batch_soa_begin_group(&batch, id, 2u, 1u,
                                          &batch_deltas,
                                          &batch_average_deltas) == 0,
          "WOP scalar-reference batch allocation failed");
    CHECK(batch_deltas != NULL && batch_average_deltas != NULL,
          "WOP scalar-reference batch values unavailable");
    if (!batch_deltas || !batch_average_deltas)
        goto cleanup;
    CHECK(ops->create(&backend, &cfg) == 0 && backend,
          "WOP scalar-reference backend creation failed");
    if (!backend)
        goto cleanup;

    for (iteration = 1u; iteration <= 4u; ++iteration)
    {
        const double t = (double)iteration;
        const double positive_power = pow(t, 1.5);
        const double negative_power = pow(t, -0.1);
        const double positive_discount = positive_power / (positive_power + 1.0);
        const double negative_discount = negative_power / (negative_power + 1.0);
        const double optimism = 1.0 / (1.0 + (t - 1.0) / 100.0);
        double projected[2];
        double positive[2];
        double positive_total = 0.0;
        const double *stored_regrets;
        const double *stored_average;
        const double *stored_policy;

        for (action = 0u; action < 2u; ++action)
        {
            const double discount = expected_regrets[action] >= 0.0
                ? positive_discount : negative_discount;
            batch_deltas[action] = deltas[iteration - 1u][action];
            batch_average_deltas[action] =
                average_deltas[iteration - 1u][action];
            expected_regrets[action] = discount * expected_regrets[action] +
                                       batch_deltas[action];
            projected[action] = (expected_regrets[action] >= 0.0
                ? positive_discount : negative_discount) *
                expected_regrets[action] + optimism * batch_deltas[action];
            positive[action] = pow(fmax(0.0, projected[action]), 1.5);
            positive_total += positive[action];
            expected_average[action] += batch_average_deltas[action] * t * t;
        }
        batch.iteration = iteration;
        CHECK(ops->apply_update_batch(backend, &batch) == 0,
              "WOP scalar-reference iteration %u failed", iteration);
        stored_regrets = storage_ops->values_const(
            storage, id, PE_VALUES_REGRET, NULL);
        stored_average = storage_ops->values_const(
            storage, id, PE_VALUES_AVERAGE, NULL);
        stored_policy = storage_ops->values_const(
            storage, id, PE_VALUES_CURRENT, NULL);
        CHECK(stored_regrets && stored_average && stored_policy,
              "WOP scalar-reference arrays missing at iteration %u", iteration);
        if (stored_regrets && stored_average && stored_policy)
            for (action = 0u; action < 2u; ++action)
            {
                const double expected_policy = positive_total > 0.0
                    ? positive[action] / positive_total : 0.5;
                CHECK(fabs(stored_regrets[action] - expected_regrets[action]) <
                          1e-12,
                      "WOP regret parity failed at iteration %u action %zu",
                      iteration, action);
                CHECK(fabs(stored_average[action] - expected_average[action]) <
                          1e-12,
                      "WOP average parity failed at iteration %u action %zu",
                      iteration, action);
                CHECK(fabs(stored_policy[action] - expected_policy) < 1e-12,
                      "WOP policy parity failed at iteration %u action %zu",
                      iteration, action);
            }
    }

cleanup:
    if (backend)
        ops->destroy(backend);
    pe_update_batch_destroy(&batch);
    storage_ops->destroy(storage);
}

static void test_vad_iterations_match_scalar_reference(void)
{
    static const double deltas[4][2] = {
        {1.0, -0.5}, {-0.25, 1.5}, {0.75, -1.0}, {-1.25, 0.5}
    };
    static const double average_deltas[4][2] = {
        {0.4, 0.6}, {0.2, 0.8}, {0.7, 0.3}, {0.5, 0.5}
    };
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t cfg = {
        .cpu_threads = 1,
        .deterministic = 1,
        .storage = storage_ops,
        .regret_mode = PE_REGRET_VAD,
        .averaging_mode = PE_AVG_QUADRATIC,
        .vad_warmup_iterations = 0u
    };
    pe_update_batch_t batch = {0};
    pe_infoset_id_t id;
    void *storage = NULL;
    void *backend = NULL;
    double *batch_deltas = NULL;
    double *batch_average_deltas = NULL;
    double expected_regrets[2] = {1.0, -2.0};
    double expected_average[2] = {0.0, 0.0};
    double expected_ewma = 0.0;
    unsigned iteration;
    size_t action;

    CHECK(storage_ops->create(&storage, 1u) == 0 && storage,
          "VAD scalar-reference storage creation failed");
    if (!storage)
        return;
    cfg.storage_self = storage;
    id = storage_ops->resolve(storage, 0x7ADu, 2u, 1u, PE_STREET_UNKNOWN);
    CHECK(id != PE_INFOSET_ID_INVALID,
          "VAD scalar-reference infoset resolution failed");
    if (id == PE_INFOSET_ID_INVALID)
        goto cleanup;
    {
        double *stored = storage_ops->values(storage, id, PE_VALUES_REGRET,
                                             NULL);
        CHECK(stored != NULL, "VAD scalar-reference regrets unavailable");
        if (stored)
        {
            stored[0] = expected_regrets[0];
            stored[1] = expected_regrets[1];
        }
    }
    CHECK(pe_update_batch_soa_begin_group(&batch, id, 2u, 1u,
                                          &batch_deltas,
                                          &batch_average_deltas) == 0,
          "VAD scalar-reference batch allocation failed");
    CHECK(batch_deltas != NULL && batch_average_deltas != NULL,
          "VAD scalar-reference batch values unavailable");
    if (!batch_deltas || !batch_average_deltas)
        goto cleanup;
    CHECK(ops->create(&backend, &cfg) == 0 && backend,
          "VAD scalar-reference backend creation failed");
    if (!backend)
        goto cleanup;

    for (iteration = 1u; iteration <= 4u; ++iteration)
    {
        const size_t index = (size_t)iteration - 1u;
        double magnitude = 0.0;
        double volatility;
        double alpha;
        double beta;
        double positive_power;
        double negative_power;
        double positive_discount;
        double negative_discount;
        double optimism;
        double gamma;
        double average_weight;
        double projected[2];
        double positive[2];
        double positive_total = 0.0;
        const double *stored_regrets;
        const double *stored_average;
        const double *stored_policy;
        const double *stored_state;

        for (action = 0u; action < 2u; ++action)
        {
            batch_deltas[action] = deltas[index][action];
            batch_average_deltas[action] = average_deltas[index][action];
            if (fabs(batch_deltas[action]) > magnitude)
                magnitude = fabs(batch_deltas[action]);
        }
        expected_ewma = iteration == 1u
            ? magnitude : 0.1 * magnitude + 0.9 * expected_ewma;
        volatility = fmin(1.0, expected_ewma / 2.0);
        alpha = fmax(0.1, 1.5 - 0.5 * volatility);
        beta = fmin(alpha, -0.1 - 0.5 * volatility);
        positive_power = pow((double)iteration, alpha);
        negative_power = pow((double)iteration, beta);
        positive_discount = positive_power / (positive_power + 1.0);
        negative_discount = negative_power / (negative_power + 1.0);
        optimism = 1.0 / (1.0 + (double)index / 100.0) *
                   fmax(0.0, 1.0 - 0.5 * volatility);
        gamma = fmin(4.0, 2.0 +
                     1.5 * fmin(1.0, magnitude / 2.0));
        average_weight = pow((double)iteration, gamma) /
                         (1.0 + pow(magnitude, 1.5)) *
                         fmax(0.1, sqrt(1.0 + magnitude / 2.0));

        for (action = 0u; action < 2u; ++action)
        {
            const double old_regret = expected_regrets[action];
            const double instant = batch_deltas[action] > 0.0
                ? batch_deltas[action] * 1.1 : batch_deltas[action];
            const double discount = old_regret >= 0.0
                ? positive_discount : negative_discount;
            projected[action] = discount * old_regret + optimism * instant;
            positive[action] = pow(fmax(0.0, projected[action]), 1.5);
            positive_total += positive[action];
            expected_regrets[action] = discount * old_regret + instant;
            if (expected_regrets[action] < -20.0)
                expected_regrets[action] = -20.0;
            expected_average[action] +=
                batch_average_deltas[action] * average_weight;
        }
        batch.iteration = iteration;
        CHECK(ops->apply_update_batch(backend, &batch) == 0,
              "VAD scalar-reference iteration %u failed", iteration);
        stored_regrets = storage_ops->values_const(
            storage, id, PE_VALUES_REGRET, NULL);
        stored_average = storage_ops->values_const(
            storage, id, PE_VALUES_AVERAGE, NULL);
        stored_policy = storage_ops->values_const(
            storage, id, PE_VALUES_CURRENT, NULL);
        stored_state = storage_ops->values_const(
            storage, id, PE_VALUES_ALGORITHM_STATE, NULL);
        CHECK(stored_regrets && stored_average && stored_policy && stored_state,
              "VAD scalar-reference arrays missing at iteration %u", iteration);
        if (stored_regrets && stored_average && stored_policy && stored_state)
        {
            CHECK(fabs(stored_state[0] - expected_ewma) < 1e-12,
                  "VAD EWMA parity failed at iteration %u", iteration);
            for (action = 0u; action < 2u; ++action)
            {
                const double expected_policy = positive_total > 0.0
                    ? positive[action] / positive_total : 0.5;
                CHECK(fabs(stored_regrets[action] - expected_regrets[action]) <
                          1e-12,
                      "VAD regret parity failed at iteration %u action %zu",
                      iteration, action);
                CHECK(fabs(stored_average[action] - expected_average[action]) <
                          1e-12,
                      "VAD average parity failed at iteration %u action %zu",
                      iteration, action);
                CHECK(fabs(stored_policy[action] - expected_policy) < 1e-12,
                      "VAD policy parity failed at iteration %u action %zu",
                      iteration, action);
            }
        }
    }

cleanup:
    if (backend)
        ops->destroy(backend);
    pe_update_batch_destroy(&batch);
    storage_ops->destroy(storage);
}

static void test_vad_updates_all_combos_in_vector_infosets(void)
{
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t cfg = {
        .cpu_threads = 1,
        .deterministic = 1,
        .storage = storage_ops,
        .regret_mode = PE_REGRET_VAD,
        .averaging_mode = PE_AVG_QUADRATIC,
        .vad_warmup_iterations = 0u
    };
    pe_update_batch_t batch = {0};
    void *storage = NULL;
    void *backend = NULL;
    pe_infoset_id_t id;
    double *deltas;
    double *averages;
    const double *regrets;
    const double *average;
    const double *policy;
    const double *state;
    double expected_weight_combo0 = 0.5 * sqrt(1.5);
    double expected_weight_combo1 = 1.0 / (1.0 + pow(2.0, 1.5)) * sqrt(2.0);
    size_t length = 0u;

    CHECK(storage_ops->create(&storage, 1u) == 0 && storage,
          "VAD multi-combo storage creation failed");
    if (!storage)
        return;
    cfg.storage_self = storage;
    id = storage_ops->resolve(storage, 0x51Bu, 2u, 2u, PE_STREET_UNKNOWN);
    CHECK(id != PE_INFOSET_ID_INVALID,
          "VAD multi-combo infoset resolution failed");
    CHECK(pe_update_batch_soa_begin_group(&batch, id, 2u, 2u,
                                          &deltas, &averages) == 0,
          "VAD multi-combo SoA group creation failed");
    if (!deltas || !averages)
        goto cleanup;
    /* Values use action-major slots: (a0,c0), (a0,c1), (a1,c0), (a1,c1). */
    deltas[0] = 1.0;
    deltas[1] = 2.0;
    deltas[2] = -1.0;
    deltas[3] = -0.5;
    averages[0] = 0.25;
    averages[1] = 0.5;
    averages[2] = 0.75;
    averages[3] = 1.0;
    batch.iteration = 1u;
    CHECK(ops->create(&backend, &cfg) == 0 && backend,
          "VAD multi-combo reference backend creation failed");
    if (!backend)
        goto cleanup;
    CHECK(ops->apply_update_batch(backend, &batch) == 0,
          "VAD rejected an infoset with multiple combo lanes");
    regrets = storage_ops->values_const(storage, id, PE_VALUES_REGRET, &length);
    average = storage_ops->values_const(storage, id, PE_VALUES_AVERAGE, NULL);
    policy = storage_ops->values_const(storage, id, PE_VALUES_CURRENT, NULL);
    state = storage_ops->values_const(storage, id, PE_VALUES_ALGORITHM_STATE, NULL);
    CHECK(regrets && average && policy && state && length == 4u,
          "VAD multi-combo outputs are incomplete");
    if (regrets && average && policy && state)
    {
        CHECK(fabs(regrets[0] - 1.1) < 1e-12 &&
                  fabs(regrets[1] - 2.2) < 1e-12 &&
                  fabs(regrets[2] + 1.0) < 1e-12 &&
                  fabs(regrets[3] + 0.5) < 1e-12,
              "VAD multi-combo signed regret updates are incorrect");
        CHECK(fabs(policy[0] - 1.0) < 1e-12 && policy[2] == 0.0 &&
                  fabs(policy[1] - 1.0) < 1e-12 && policy[3] == 0.0,
              "VAD multi-combo predicted policies were not stored per lane");
        CHECK(fabs(average[0] - 0.25 * expected_weight_combo0) < 1e-12 &&
                  fabs(average[2] - 0.75 * expected_weight_combo0) < 1e-12 &&
                  fabs(average[1] - 0.5 * expected_weight_combo1) < 1e-12 &&
                  fabs(average[3] - expected_weight_combo1) < 1e-12,
              "VAD multi-combo average weights did not use each lane's magnitude");
        CHECK(fabs(state[0] - 2.0) < 1e-12,
              "VAD did not persist the last combo lane's EWMA");
    }

cleanup:
    if (backend)
        ops->destroy(backend);
    pe_update_batch_destroy(&batch);
    storage_ops->destroy(storage);
}

/*
 * A batch that cannot be applied must leave storage exactly as it was.
 * The failure is placed in the second group so the first has already been
 * computed when it happens: staging is what keeps the first group's values
 * out of storage. Without it the caller sees -1 over half-updated regrets,
 * and a checkpoint taken afterwards would persist them.
 */
static void test_failed_batch_leaves_storage_untouched(void)
{
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t cfg = {
        .cpu_threads = 1,
        .deterministic = 1,
        .storage = storage_ops,
        .regret_mode = PE_REGRET_LEGACY_EXP,
        .averaging_mode = PE_AVG_UNIFORM
    };
    pe_update_batch_t batch = {0};
    void *storage = NULL;
    void *backend = NULL;
    pe_infoset_id_t good;
    pe_infoset_id_t bad;
    double *good_deltas;
    double *good_average;
    double *bad_deltas;
    double *bad_average;
    const double *stored;
    size_t length;
    size_t i;

    CHECK(storage_ops->create(&storage, 2u) == 0 && storage,
          "atomicity: storage creation failed");
    if (!storage)
        return;
    cfg.storage_self = storage;
    good = storage_ops->resolve(storage, 0xA11u, 2u, 2u, PE_STREET_UNKNOWN);
    bad = storage_ops->resolve(storage, 0xA12u, 2u, 2u, PE_STREET_UNKNOWN);
    CHECK(good != PE_INFOSET_ID_INVALID && bad != PE_INFOSET_ID_INVALID,
          "atomicity: infoset resolution failed");
    CHECK(pe_update_batch_soa_begin_group(
              &batch, good, 2u, 2u, &good_deltas, &good_average) == 0 &&
              pe_update_batch_soa_begin_group(
                  &batch, bad, 2u, 2u, &bad_deltas, &bad_average) == 0,
          "atomicity: group creation failed");
    if (good_deltas == NULL || bad_deltas == NULL)
        goto cleanup;
    for (i = 0u; i < 4u; ++i)
    {
        good_deltas[i] = 1.0 + (double)i;
        good_average[i] = 2.0 + (double)i;
        bad_deltas[i] = 1.0;
        bad_average[i] = 1.0;
    }
    /* One value the update rule cannot produce a finite result for. */
    bad_deltas[3] = INFINITY;
    batch.iteration = 1u;

    CHECK(ops->create(&backend, &cfg) == 0 && backend,
          "atomicity: backend creation failed");
    if (!backend)
        goto cleanup;
    CHECK(ops->apply_update_batch(backend, &batch) == -1,
          "atomicity: a non-finite update was accepted");

    stored = storage_ops->values_const(storage, good, PE_VALUES_REGRET,
                                       &length);
    CHECK(stored != NULL && length >= 4u, "atomicity: storage read failed");
    if (stored != NULL)
        for (i = 0u; i < 4u; ++i)
            CHECK(stored[i] == 0.0,
                  "atomicity: regret %zu was written by a refused batch (%f)",
                  i, stored[i]);
    stored = storage_ops->values_const(storage, good, PE_VALUES_AVERAGE,
                                       &length);
    if (stored != NULL)
        for (i = 0u; i < 4u; ++i)
            CHECK(stored[i] == 0.0,
                  "atomicity: average %zu was written by a refused batch (%f)",
                  i, stored[i]);

cleanup:
    if (backend)
        ops->destroy(backend);
    pe_update_batch_destroy(&batch);
    storage_ops->destroy(storage);
}

static void test_exponential_policy(void)
{
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    pe_compute_config_t cfg = {
        .cpu_threads = 1,
        .deterministic = 1,
        .policy_mode = PE_POLICY_EXPONENTIAL,
        .exponential_lambda = 1.0
    };
    const uint32_t offsets[] = {0u, 2u};
    const uint16_t actions[] = {2u};
    const float regrets[] = {1.0f, 0.0f};
    float strategies[2] = {0.0f, 0.0f};
    pe_infoset_batch_t input = {1u, offsets, actions, regrets};
    pe_strategy_batch_t output = {0u, 2u, NULL, strategies};
    void *backend = NULL;

    CHECK(ops->create(&backend, &cfg) == 0 && backend,
          "exponential policy backend creation failed");
    if (!backend)
        return;
    CHECK(ops->strategy_batch(backend, &input, &output) == 0,
          "exponential policy evaluation failed");
    CHECK(fabs((double)strategies[0] - 0.7310586) < 1e-5 &&
              fabs((double)strategies[1] - 0.2689414) < 1e-5,
          "exponential policy did not produce a stable softmax");
    ops->destroy(backend);
}

static void test_invalid_parallel_config(void)
{
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    pe_compute_config_t cfg = {2, 1, 0u, 0u, 0u, NULL, NULL};
    void *backend = NULL;
    CHECK(ops->create(&backend, &cfg) == -1 && backend == NULL,
          "cpu_ref accepted more than one worker");
}

static void test_terminal_batch(void)
{
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    pe_compute_config_t cfg = {1, 1, 0u, 2u, 0u, NULL, NULL};
    const uint8_t cards[] = {
        12u, 25u, 38u, 3u, 16u, 29u, 42u,
        11u, 24u, 37u, 2u, 15u, 28u, 41u
    };
    uint32_t values[2] = {0u, 0u};
    pe_terminal_batch_t input = {game_holdem, cards, NULL, NULL, 2u};
    pe_value_batch_t output = {values, 2u, 0u};
    void *backend = NULL;

    CHECK(ops->create(&backend, &cfg) == 0 && backend != NULL,
          "cpu_ref terminal backend creation failed");
    if (backend == NULL)
        return;
    CHECK(ops->terminal_eval_batch(backend, &input, &output) == 0,
          "cpu_ref terminal evaluation failed");
    CHECK(output.count == 2u && values[0] != 0u && values[1] != 0u,
          "cpu_ref terminal output is incomplete");
    ops->destroy(backend);
}

static void test_ragged_strategy_batch(void)
{
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    pe_compute_config_t cfg = {1, 1, 0u, 0u, 0u, NULL, NULL};
    const uint32_t offsets[] = {0u, 3u, 5u};
    const uint16_t actions[] = {2u, 1u};
    const float regrets[] = {2.0f, -1.0f, 9.0f, -4.0f, 8.0f};
    float strategies[5] = {-1.0f, -1.0f, -1.0f, -1.0f, -1.0f};
    pe_infoset_batch_t input = {2u, offsets, actions, regrets};
    pe_strategy_batch_t output = {0u, 5u, NULL, strategies};
    void *backend = NULL;

    CHECK(ops->create(&backend, &cfg) == 0 && backend != NULL,
          "cpu_ref strategy backend creation failed");
    if (backend == NULL)
        return;
    CHECK(ops->strategy_batch(backend, &input, &output) == 0,
          "cpu_ref ragged strategy batch failed");
    CHECK(output.count == 2u && output.offsets == offsets,
          "strategy batch metadata was not returned");
    CHECK(strategies[0] == 1.0f && strategies[1] == 0.0f &&
              strategies[2] == 0.0f && strategies[3] == 1.0f &&
              strategies[4] == 0.0f,
          "ragged regret matching produced an invalid strategy");
    ops->destroy(backend);
}

int main(void)
{
    test_reference_contract();
    test_regret_and_average_modes();
    test_lcfr_weights_regret_and_average_by_iteration();
    test_soa_update_reaches_storage();
    test_vad_updates_and_persists_global_state();
    test_wop_iterations_match_scalar_reference();
    test_vad_iterations_match_scalar_reference();
    test_vad_updates_all_combos_in_vector_infosets();
    test_failed_batch_leaves_storage_untouched();
    test_exponential_policy();
    test_invalid_parallel_config();
    test_terminal_batch();
    test_ragged_strategy_batch();
    if (failures != 0)
        return 1;
    puts("test_compute_cpu_ref: deterministic reference contract passed");
    return 0;
}
