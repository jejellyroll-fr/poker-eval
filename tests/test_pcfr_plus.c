#include <poker_eval/solver/pe_regret.h>
#include <poker_eval/solver/pe_regret_vad.h>
#include <poker_eval/solver/pe_compute.h>
#include <poker_eval/solver/pe_persist.h>

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <unistd.h>
#endif

static int failures;

/* Create an empty file for the checkpoint round trip. */
static int make_checkpoint_path(char *buffer, size_t len)
{
#ifdef _WIN32
    char tmp_dir[MAX_PATH];
    DWORD dir_len = GetTempPathA((DWORD)sizeof(tmp_dir), tmp_dir);
    if (len < MAX_PATH || dir_len == 0 || dir_len >= sizeof(tmp_dir))
        return -1;
    return GetTempFileNameA(tmp_dir, "pcf", 0, buffer) != 0 ? 0 : -1;
#else
    int written = snprintf(buffer, len, "/tmp/pe-pcfr-plus-XXXXXX");
    int fd;
    if (written < 0 || (size_t)written >= len)
        return -1;
    fd = mkstemp(buffer);
    if (fd < 0)
        return -1;
    close(fd);
    return 0;
#endif
}

#define CHECK(condition, message) \
    do { if (!(condition)) { fprintf(stderr, "%s\n", message); ++failures; } } while (0)

static void test_wide_combo_predictive_update(void)
{
    const pe_combo_count_t combo_count = 65537u;
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t config = {0};
    pe_update_batch_t batch = {0};
    void *storage = NULL;
    void *backend = NULL;
    pe_infoset_id_t id;
    double *delta = NULL;
    double *average_delta = NULL;
    const double *regrets;
    const double *averages;
    const double *predictions;

    config.cpu_threads = 1;
    config.deterministic = 1;
    config.regret_mode = PE_REGRET_PREDICTIVE_PLUS;
    config.policy_mode = PE_POLICY_REGRET_MATCHING;
    config.averaging_mode = PE_AVG_QUADRATIC;
    config.storage = storage_ops;
    CHECK(storage_ops->create(&storage, 1u) == 0,
          "could not create wide-combo storage");
    if (!storage)
        return;
    config.storage_self = storage;
    id = storage_ops->resolve(storage, 0xC342u, 1u, combo_count,
                              PE_STREET_UNKNOWN);
    CHECK(id != PE_INFOSET_ID_INVALID,
          "could not create 65,537-combo infoset");
    CHECK(ops->create(&backend, &config) == 0,
          "could not create wide-combo CPU reference adapter");
    CHECK(pe_update_batch_soa_begin_group(&batch, id, 1u, combo_count,
                                          &delta, &average_delta) == 0,
          "could not create wide-combo update group");
    if (batch.soa.group_count == 1u)
    {
        delta[0] = 1.0;
        delta[combo_count - 1u] = 7.0;
        average_delta[0] = 0.5;
        average_delta[combo_count - 1u] = 0.75;
        batch.iteration = 2u;
        CHECK(ops->apply_update_batch(backend, &batch) == 0,
              "wide-combo CPU update failed");
        regrets = storage_ops->values_const(storage, id, PE_VALUES_REGRET, NULL);
        averages = storage_ops->values_const(storage, id, PE_VALUES_AVERAGE, NULL);
        predictions = storage_ops->values_const(storage, id,
                                                PE_VALUES_PREDICTION, NULL);
        CHECK(regrets && regrets[0] == 1.0 &&
                  regrets[combo_count - 1u] == 7.0,
              "wide combo ids must not wrap onto earlier combos");
        CHECK(averages && averages[0] == 2.0 &&
                  averages[combo_count - 1u] == 3.0,
              "wide combo average contributions must remain in their own slots");
        CHECK(predictions && fabs(predictions[0] + 1.0) < 1e-12 &&
                  fabs(predictions[combo_count - 1u] + 7.0) < 1e-12,
              "wide combo loss predictions must remain in their own slots");
    }
    pe_update_batch_destroy(&batch);
    if (backend)
        ops->destroy(backend);
    storage_ops->destroy(storage);
}

static void test_pdcfr_plus_predictor_uses_loss_sign(void)
{
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t config = {0};
    pe_update_batch_t batch = {0};
    void *storage = NULL;
    void *backend = NULL;
    pe_infoset_id_t id;
    double *delta;
    double *average_delta;
    const double *prediction;
    const double *average;

    config.cpu_threads = 1;
    config.deterministic = 1;
    config.regret_mode = PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS;
    config.policy_mode = PE_POLICY_REGRET_MATCHING;
    config.averaging_mode = PE_AVG_POWER;
    config.pdcfr_alpha = 2.3;
    config.pdcfr_gamma = 5.0;
    config.storage = storage_ops;
    CHECK(storage_ops->create(&storage, 1u) == 0,
          "could not create PDCFR+ predictor storage");
    if (!storage)
        return;
    config.storage_self = storage;
    id = storage_ops->resolve(storage, 0xC343u, 2u, 1u,
                              PE_STREET_UNKNOWN);
    CHECK(ops->create(&backend, &config) == 0,
          "could not create PDCFR+ predictor adapter");
    CHECK(pe_update_batch_soa_begin_group(&batch, id, 2u, 1u,
                                          &delta, &average_delta) == 0,
          "could not create PDCFR+ predictor update group");
    if (batch.soa.group_count == 1u)
    {
        /* A negative utility advantage means action 0 lost value; the
           predictive RM expression consumes the corresponding loss. */
        delta[0] = -1.0;
        delta[1] = 0.0;
        average_delta[0] = 0.0;
        average_delta[1] = 0.0;
        batch.iteration = 2u;
        CHECK(ops->apply_update_batch(backend, &batch) == 0,
              "PDCFR+ predictor update failed");
        prediction = storage_ops->values_const(
            storage, id, PE_VALUES_PREDICTION, NULL);
        average = storage_ops->values_const(
            storage, id, PE_VALUES_AVERAGE, NULL);
        CHECK(prediction && fabs(prediction[0] - 1.0) < 1e-12 &&
                  fabs(prediction[1]) < 1e-12,
              "PDCFR+ must store loss predictions opposite utility advantages");
        CHECK(average && average[0] == 0.0 && average[1] == 0.0,
              "zero-reach PDCFR+ updates must not add average-strategy mass");
    }
    pe_update_batch_destroy(&batch);
    if (backend)
        ops->destroy(backend);
    storage_ops->destroy(storage);
}

/* A deliberately scalar test oracle for a synthetic, two-combo infoset.
   Keep this recurrence independent of the production vector projection. */
static void scalar_pcfr_policy(const double *regret, const double *prediction,
                               const double *previous, double *policy,
                               uint16_t actions, pe_combo_count_t combos)
{
    pe_combo_count_t combo;
    uint16_t action;
    for (combo = 0u; combo < combos; ++combo)
    {
        double predicted_value = 0.0;
        double positive_sum = 0.0;
        for (action = 0u; action < actions; ++action)
        {
            size_t slot = (size_t)action * combos + combo;
            predicted_value += prediction[slot] * previous[slot];
        }
        for (action = 0u; action < actions; ++action)
        {
            size_t slot = (size_t)action * combos + combo;
            double projected = regret[slot] + predicted_value - prediction[slot];
            policy[slot] = projected > 0.0 ? projected : 0.0;
            positive_sum += policy[slot];
        }
        for (action = 0u; action < actions; ++action)
        {
            size_t slot = (size_t)action * combos + combo;
            policy[slot] = positive_sum > 0.0
                               ? policy[slot] / positive_sum
                               : 1.0 / (double)actions;
        }
    }
}

static void test_pcfr_plus_synthetic_scalar_trajectory(void)
{
    enum { ACTIONS = 3, COMBOS = 2, ITERATIONS = 4, SLOTS = ACTIONS * COMBOS };
    const double deltas[ITERATIONS][SLOTS] = {
        { 1.0, -0.5, -0.5, 0.25, 0.0, 0.25 },
        {-0.75, 0.5, 1.0, -0.25, -0.25, -0.25 },
        { 0.25, 0.0, -0.5, 0.5, 0.25, -0.5 },
        {-0.5, 0.75, 0.25, -0.25, 0.25, -0.5 }
    };
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t config = {0};
    pe_update_batch_t batch = {0};
    void *storage = NULL;
    void *backend = NULL;
    pe_infoset_id_t id;
    double *delta = NULL;
    double *average_delta = NULL;
    double regret[SLOTS] = {0.0};
    double prediction[SLOTS] = {0.0};
    double previous[SLOTS];
    double policy[SLOTS];
    double average[SLOTS] = {0.0};
    const double *actual_regret;
    const double *actual_prediction;
    const double *actual_average;
    size_t slot;
    unsigned iteration;

    for (slot = 0u; slot < SLOTS; ++slot)
        previous[slot] = 1.0 / (double)ACTIONS;
    config.cpu_threads = 1;
    config.deterministic = 1;
    config.regret_mode = PE_REGRET_PREDICTIVE_PLUS;
    config.policy_mode = PE_POLICY_REGRET_MATCHING;
    config.averaging_mode = PE_AVG_QUADRATIC;
    config.storage = storage_ops;
    CHECK(storage_ops->create(&storage, 1u) == 0,
          "could not create scalar-trajectory storage");
    if (!storage)
        return;
    config.storage_self = storage;
    id = storage_ops->resolve(storage, 0xC344u, ACTIONS, COMBOS,
                              PE_STREET_UNKNOWN);
    CHECK(id != PE_INFOSET_ID_INVALID,
          "could not create scalar-trajectory infoset");
    CHECK(ops->create(&backend, &config) == 0,
          "could not create scalar-trajectory CPU adapter");
    CHECK(pe_update_batch_soa_begin_group(&batch, id, ACTIONS, COMBOS,
                                          &delta, &average_delta) == 0,
          "could not create scalar-trajectory update group");

    if (batch.soa.group_count == 1u)
    {
        for (iteration = 1u; iteration <= ITERATIONS; ++iteration)
        {
            double expected_policy[SLOTS];
            scalar_pcfr_policy(regret, prediction, previous, expected_policy,
                               ACTIONS, COMBOS);
            CHECK(pe_regret_predictive_plus_vector(
                      regret, prediction, previous, policy, ACTIONS, COMBOS) == 0,
                  "PCFR+ production projection rejected the scalar trajectory");
            for (slot = 0u; slot < SLOTS; ++slot)
            {
                CHECK(fabs(policy[slot] - expected_policy[slot]) < 1e-12,
                      "PCFR+ policy diverged from independent scalar recurrence");
                delta[slot] = deltas[iteration - 1u][slot];
                average_delta[slot] = expected_policy[slot];
            }
            batch.iteration = iteration;
            CHECK(ops->apply_update_batch(backend, &batch) == 0,
                  "PCFR+ scalar-trajectory update failed");
            for (slot = 0u; slot < SLOTS; ++slot)
            {
                regret[slot] += deltas[iteration - 1u][slot];
                if (regret[slot] < 0.0)
                    regret[slot] = 0.0;
                prediction[slot] = -deltas[iteration - 1u][slot];
                average[slot] += (double)iteration * (double)iteration *
                                 expected_policy[slot];
                previous[slot] = expected_policy[slot];
            }
            actual_regret = storage_ops->values_const(
                storage, id, PE_VALUES_REGRET, NULL);
            actual_prediction = storage_ops->values_const(
                storage, id, PE_VALUES_PREDICTION, NULL);
            actual_average = storage_ops->values_const(
                storage, id, PE_VALUES_AVERAGE, NULL);
            for (slot = 0u; slot < SLOTS; ++slot)
            {
                CHECK(actual_regret && fabs(actual_regret[slot] - regret[slot]) < 1e-12,
                      "PCFR+ regret trajectory diverged from scalar oracle");
                CHECK(actual_prediction &&
                          fabs(actual_prediction[slot] - prediction[slot]) < 1e-12,
                      "PCFR+ prediction trajectory diverged from scalar oracle");
                CHECK(actual_average &&
                          fabs(actual_average[slot] - average[slot]) < 1e-12,
                      "PCFR+ average-strategy trajectory diverged from scalar oracle");
            }
        }
    }
    pe_update_batch_destroy(&batch);
    if (backend)
        ops->destroy(backend);
    storage_ops->destroy(storage);
}

static void test_pdcfr_plus_synthetic_scalar_trajectory(void)
{
    enum { ACTIONS = 2, ITERATIONS = 4, SLOTS = ACTIONS };
    const double deltas[ITERATIONS][SLOTS] = {
        { 1.0, -0.5 }, {-0.75, 0.25}, {0.25, -0.5}, {-0.5, 0.75}
    };
    const double alpha = 2.3;
    const double gamma = 3.0;
    const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    pe_compute_config_t config = {0};
    pe_update_batch_t batch = {0};
    void *storage = NULL;
    void *backend = NULL;
    pe_infoset_id_t id;
    double *delta = NULL;
    double *average_delta = NULL;
    double regret[SLOTS] = {0.0};
    double prediction[SLOTS] = {0.0};
    double previous[SLOTS] = {0.5, 0.5};
    double average[SLOTS] = {0.0};
    double policy[SLOTS];
    const double *actual_regret;
    const double *actual_prediction;
    const double *actual_average;
    unsigned iteration;
    size_t action;

    config.cpu_threads = 1;
    config.deterministic = 1;
    config.regret_mode = PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS;
    config.policy_mode = PE_POLICY_REGRET_MATCHING;
    config.averaging_mode = PE_AVG_POWER;
    config.pdcfr_alpha = alpha;
    config.pdcfr_gamma = gamma;
    config.storage = storage_ops;
    CHECK(storage_ops->create(&storage, 1u) == 0,
          "could not create PDCFR+ scalar-trajectory storage");
    if (!storage)
        return;
    config.storage_self = storage;
    id = storage_ops->resolve(storage, 0xC345u, ACTIONS, 1u,
                              PE_STREET_UNKNOWN);
    CHECK(id != PE_INFOSET_ID_INVALID,
          "could not create PDCFR+ scalar-trajectory infoset");
    CHECK(ops->create(&backend, &config) == 0,
          "could not create PDCFR+ scalar-trajectory CPU adapter");
    CHECK(pe_update_batch_soa_begin_group(&batch, id, ACTIONS, 1u,
                                          &delta, &average_delta) == 0,
          "could not create PDCFR+ scalar-trajectory update group");

    if (batch.soa.group_count == 1u)
    {
        for (iteration = 1u; iteration <= ITERATIONS; ++iteration)
        {
            double expected_policy[SLOTS];
            double discount = 0.0;
            double prior_average_weight = pow(
                ((double)iteration - 1.0) / (double)iteration, gamma);
            double predicted_value = 0.0;
            double positive_sum = 0.0;
            CHECK(pe_pdcfr_discount_factor(alpha, iteration, &discount) == 0,
                  "PDCFR+ scalar oracle could not resolve policy discount");
            for (action = 0u; action < ACTIONS; ++action)
                predicted_value += prediction[action] * previous[action];
            for (action = 0u; action < ACTIONS; ++action)
            {
                double projected = discount * regret[action] + predicted_value -
                                   prediction[action];
                expected_policy[action] = projected > 0.0 ? projected : 0.0;
                positive_sum += expected_policy[action];
            }
            for (action = 0u; action < ACTIONS; ++action)
                expected_policy[action] = positive_sum > 0.0
                                              ? expected_policy[action] / positive_sum
                                              : 1.0 / (double)ACTIONS;
            CHECK(pe_regret_predictive_discounted_plus_vector(
                      regret, prediction, previous, alpha, iteration,
                      policy, ACTIONS, 1u) == 0,
                  "PDCFR+ production projection rejected the scalar trajectory");
            for (action = 0u; action < ACTIONS; ++action)
            {
                CHECK(fabs(policy[action] - expected_policy[action]) < 1e-12,
                      "PDCFR+ policy diverged from independent scalar recurrence");
                delta[action] = deltas[iteration - 1u][action];
                average_delta[action] = expected_policy[action];
            }
            batch.iteration = iteration;
            CHECK(ops->apply_update_batch(backend, &batch) == 0,
                  "PDCFR+ scalar-trajectory update failed");
            {
                double regret_discount = 0.0;
                CHECK(pe_pdcfr_discount_factor(alpha, iteration - 1u,
                                               &regret_discount) == 0,
                      "PDCFR+ scalar oracle could not resolve regret discount");
                for (action = 0u; action < ACTIONS; ++action)
                {
                    regret[action] = regret[action] * regret_discount +
                                     deltas[iteration - 1u][action];
                    if (regret[action] < 0.0)
                        regret[action] = 0.0;
                    prediction[action] = -deltas[iteration - 1u][action];
                    average[action] = average[action] * prior_average_weight +
                                      expected_policy[action];
                    previous[action] = expected_policy[action];
                }
            }
            actual_regret = storage_ops->values_const(
                storage, id, PE_VALUES_REGRET, NULL);
            actual_prediction = storage_ops->values_const(
                storage, id, PE_VALUES_PREDICTION, NULL);
            actual_average = storage_ops->values_const(
                storage, id, PE_VALUES_AVERAGE, NULL);
            for (action = 0u; action < ACTIONS; ++action)
            {
                CHECK(actual_regret && fabs(actual_regret[action] - regret[action]) < 1e-12,
                      "PDCFR+ regret trajectory diverged from scalar oracle");
                CHECK(actual_prediction &&
                          fabs(actual_prediction[action] - prediction[action]) < 1e-12,
                      "PDCFR+ prediction trajectory diverged from scalar oracle");
                CHECK(actual_average &&
                          fabs(actual_average[action] - average[action]) < 1e-12,
                      "PDCFR+ average-strategy trajectory diverged from scalar oracle");
            }
        }
    }
    pe_update_batch_destroy(&batch);
    if (backend)
        ops->destroy(backend);
    storage_ops->destroy(storage);
}

int main(void)
{
    test_wide_combo_predictive_update();
    test_pdcfr_plus_predictor_uses_loss_sign();
    test_pcfr_plus_synthetic_scalar_trajectory();
    test_pdcfr_plus_synthetic_scalar_trajectory();
    {
        double gamma = 0.0;
        double factor = 0.0;
        double pdcfr_policy[2];
        const double pdcfr_regrets[] = {4.0, 2.0};
        const double pdcfr_prediction[] = {2.0, -2.0};
        const double pdcfr_previous[] = {0.5, 0.5};
        double wop_regret = 0.0;
        double wop_policy[2];
        const double wop_updated[] = {
            2.0 * pow(501.0, 1.5) / (pow(501.0, 1.5) + 1.0) + 1.0,
            -0.2 * pow(501.0, -0.1) / (pow(501.0, -0.1) + 1.0) - 1.0
        };
        const double wop_delta[] = {1.0, -1.0};
        double wop_proj0;
        double wop_proj1;
        pe_vad_params_t vad_params;
        double vad_regret;
        double vad_policy[2];
        double vad_weight;
        CHECK(pe_pcfr_gamma_resolve(PE_PCFR_SCHEDULE_FIXED, 1000u, 1u,
                                    &gamma) == 0 && gamma == 2.0,
              "fixed PCFR+ gamma must remain 2");
        CHECK(pe_pcfr_gamma_resolve(PE_PCFR_SCHEDULE_HS15, 1000u, 500u,
                                    &gamma) == 0 && fabs(gamma - 12.5) < 1e-12,
              "HS15 gamma schedule is incorrect");
        CHECK(pe_pcfr_gamma_resolve(PE_PCFR_SCHEDULE_HS30, 1000u, 1500u,
                                    &gamma) == 0 && fabs(gamma - 25.0) < 1e-12,
              "HS30 gamma must stop at its horizon endpoint");
        CHECK(pe_pcfr_gamma_resolve(PE_PCFR_SCHEDULE_HS30, 0u, 1u,
                                    &gamma) != 0,
              "HS-PCFR+ must reject a zero horizon");
        CHECK(pe_pdcfr_discount_factor(2.3, 0u, &factor) == 0 && factor == 0.0,
              "PDCFR+ initial discounted regret factor must be zero");
        CHECK(pe_pdcfr_discount_factor(2.3, 2u, &factor) == 0 &&
                  fabs(factor - pow(2.0, 2.3) / (pow(2.0, 2.3) + 1.0)) < 1e-12,
              "PDCFR+ regret discount factor is incorrect");
        CHECK(pe_pdcfr_discount_factor(2.3, UINT64_MAX, &factor) == 0 &&
                  factor == 1.0,
              "PDCFR+ discount must remain finite at the iteration limit");
        {
            const double tied_regrets[] = {2.0, 2.0};
            const double zero_prediction[] = {0.0, 0.0};
            const double tied_previous[] = {0.5, 0.5};
            double tied_policy[2] = {0.0};
            CHECK(pe_regret_predictive_discounted_plus_vector(
                      tied_regrets, zero_prediction, tied_previous, 2.3, 2u,
                      tied_policy, 2u, 1u) == 0 &&
                      fabs(tied_policy[0] - 0.5) < 1e-12 &&
                      fabs(tied_policy[1] - 0.5) < 1e-12,
                  "PDCFR+ must split a tied predictive regret projection");
        }
        CHECK(pe_pdcfr_discount_factor(2.3, 2u, &factor) == 0,
              "PDCFR+ policy discount could not be recomputed");
        CHECK(pe_regret_predictive_discounted_plus_vector(
                  pdcfr_regrets, pdcfr_prediction, pdcfr_previous,
                  2.3, 2u, pdcfr_policy, 2u, 1u) == 0 &&
                  fabs(pdcfr_policy[0] -
                       (4.0 * factor - 2.0) /
                           ((4.0 * factor - 2.0) + (2.0 * factor + 2.0))) < 1e-12 &&
                  pdcfr_policy[1] > pdcfr_policy[0],
              "PDCFR+ strategy must use discounted cumulative regret plus prediction");
        CHECK(pe_wop_regret_update(-2.0, 0.5, 1u, &wop_regret) == 0 &&
                  fabs(wop_regret + 0.5) < 1e-12,
              "WOP-CFR must asymmetrically discount signed prior regret");
        CHECK(pe_wop_regret_update_ablation(
                  -2.0, 0.5, 1u, PE_EXPERIMENTAL_ABLATION_NO_DISCOUNT,
                  &wop_regret) == 0 && fabs(wop_regret + 1.5) < 1e-12,
              "WOP no-discount ablation must preserve prior regret");
        CHECK(pe_wop_policy_vector_ablation(
                  wop_updated, wop_delta, 501u, wop_policy, 2u, 1u,
                  PE_EXPERIMENTAL_ABLATION_NO_PREDICTION) == 0 &&
                  wop_policy[0] > wop_policy[1],
              "WOP no-prediction ablation must project cumulative regret only");
        CHECK(pe_wop_policy_vector(wop_updated, wop_delta, 501u, wop_policy,
                                   2u, 1u) == 0,
              "WOP-CFR policy projection failed");
        wop_proj0 = pow(501.0, 1.5) / (pow(501.0, 1.5) + 1.0) * wop_updated[0] + 1.0 / 6.0;
        wop_proj1 = pow(501.0, -0.1) / (pow(501.0, -0.1) + 1.0) * wop_updated[1] - 1.0 / 6.0;
        wop_proj0 = pow(wop_proj0, 1.5);
        wop_proj1 = pow(wop_proj1 > 0.0 ? wop_proj1 : 0.0, 1.5);
        CHECK(fabs(wop_policy[0] - wop_proj0 / (wop_proj0 + wop_proj1)) < 1e-12,
              "WOP-CFR must apply the decaying optimistic nonlinear projection");
        CHECK(pe_vad_adaptive_params(0u, 1.0, 0.0, &vad_params) == 0 &&
                  fabs(vad_params.ewma_magnitude - 1.0) < 1e-12 &&
                  fabs(vad_params.normalized_volatility - 0.5) < 1e-12 &&
                  fabs(vad_params.discount_positive - 0.5) < 1e-12 &&
                  fabs(vad_params.discount_negative - 0.5) < 1e-12,
              "VAD-CFR first-iteration adaptive parameters are incorrect");
        CHECK(pe_vad_regret_update(0.0, 2.0, &vad_params, &vad_regret) == 0 &&
                  fabs(vad_regret - 2.2) < 1e-12,
              "VAD-CFR positive instantaneous regret boost is incorrect");
        CHECK(pe_vad_regret_update_ablation(
                  -2.0, 0.0, &vad_params,
                  PE_EXPERIMENTAL_ABLATION_NO_DISCOUNT, &vad_regret) == 0 &&
                  fabs(vad_regret + 2.0) < 1e-12,
              "VAD no-discount ablation must preserve prior regret");
        {
            const double old_regrets[] = {0.0, 0.0};
            const double deltas[] = {1.0, -1.0};
            CHECK(pe_vad_policy_vector(old_regrets, deltas, 2u, 0u,
                                       &vad_params, vad_policy) == 0 &&
                      vad_policy[0] == 1.0 && vad_policy[1] == 0.0,
                  "VAD-CFR optimistic nonlinear policy projection is incorrect");
            CHECK(pe_vad_policy_vector_combo_ablation(
                      old_regrets, deltas, 2u, 1u, 0u, 0u, &vad_params,
                      PE_EXPERIMENTAL_ABLATION_NO_PREDICTION,
                      vad_policy) == 0 &&
                      fabs(vad_policy[0] - 0.5) < 1e-12 &&
                      fabs(vad_policy[1] - 0.5) < 1e-12,
                  "VAD no-prediction ablation must use uniform zero-regret policy");
        }
        CHECK(pe_vad_average_weight(0u, 1.0, &vad_weight) == 0 &&
                  fabs(vad_weight - (0.5 * sqrt(1.5))) < 1e-12,
              "VAD-CFR regret-informed average weight is incorrect");
        CHECK(pe_vad_adaptive_params(1u, INFINITY, 1.0, &vad_params) != 0,
              "VAD-CFR must reject non-finite instantaneous regret magnitudes");
    }

    /* For combo 0: <m,x> = 0 and [z + <m,x> - m]+ = [0,2].
       Combo 1 has a tied positive update; both actions normalize equally. */
    const double regrets[] = {1.0, 1.0, 0.0, 1.0};
    const double prediction[] = {2.0, 1.0, -2.0, 1.0};
    const double previous[] = {0.5, 0.5, 0.5, 0.5};
    double strategy[4] = {0.0};

    CHECK(pe_regret_predictive_plus_vector(regrets, prediction, previous,
                                           strategy, 2u, 2u) == 0,
          "predictive RM+ rejected finite vectors");
    CHECK(fabs(strategy[0] - 0.0) < 1e-12 &&
          fabs(strategy[2] - 1.0) < 1e-12,
          "predictive RM+ did not apply the positive-part predictor");
    CHECK(fabs(strategy[1] - 0.5) < 1e-12 &&
          fabs(strategy[3] - 0.5) < 1e-12,
          "predictive RM+ did not split a tied prediction");

    {
        const double zero[] = {0.0, 0.0};
        const double negative[] = {-3.0, -3.0};
        const double prior[] = {0.0, 0.0};
        double uniform[2] = {0.0};
        CHECK(pe_regret_predictive_plus_vector(zero, negative, prior,
                                               uniform, 2u, 1u) == 0,
              "predictive RM+ rejected zero-mass input");
        CHECK(uniform[0] == 0.5 && uniform[1] == 0.5,
              "zero positive mass must fall back to uniform");
    }

    {
        const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
        const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
        pe_compute_config_t config = {0};
        pe_update_batch_t batch = {0};
        void *storage = NULL;
        void *backend = NULL;
        pe_infoset_id_t id;
        double *delta;
        double *average_delta;
        const double *stored_regret;
        const double *stored_average;
        const double *stored_prediction;
        const double *stored_policy;
        double next_policy[2] = {0.0};

        config.cpu_threads = 1;
        config.deterministic = 1;
        config.regret_mode = PE_REGRET_PREDICTIVE_PLUS;
        config.policy_mode = PE_POLICY_REGRET_MATCHING;
        config.averaging_mode = PE_AVG_QUADRATIC;
        config.storage = storage_ops;
        CHECK(storage_ops->create(&storage, 1u) == 0,
              "could not create PCFR+ storage");
        if (storage)
        {
            config.storage_self = storage;
            id = storage_ops->resolve(storage, 0xC339u, 2u, 1u,
                                      PE_STREET_UNKNOWN);
            CHECK(id != PE_INFOSET_ID_INVALID, "could not create PCFR+ infoset");
            CHECK(ops->create(&backend, &config) == 0,
                  "could not create PCFR+ CPU reference adapter");
            CHECK(pe_update_batch_soa_begin_group(&batch, id, 2u, 1u,
                                                  &delta, &average_delta) == 0,
                  "could not create PCFR+ update group");
            if (batch.soa.group_count == 1u)
            {
                delta[0] = 1.0;
                delta[1] = -1.0;
                average_delta[0] = 0.5;
                average_delta[1] = 0.5;
                batch.iteration = 2u;
                CHECK(ops->apply_update_batch(backend, &batch) == 0,
                      "PCFR+ CPU update failed");
                stored_regret = storage_ops->values_const(
                    storage, id, PE_VALUES_REGRET, NULL);
                stored_average = storage_ops->values_const(
                    storage, id, PE_VALUES_AVERAGE, NULL);
                stored_prediction = storage_ops->values_const(
                    storage, id, PE_VALUES_PREDICTION, NULL);
                stored_policy = storage_ops->values_const(
                    storage, id, PE_VALUES_CURRENT, NULL);
                CHECK(stored_regret && stored_regret[0] == 1.0 &&
                      stored_regret[1] == 0.0,
                      "PCFR+ must accumulate and clip cumulative regret");
                CHECK(stored_prediction && fabs(stored_prediction[0] + 1.0) < 1e-12 &&
                      fabs(stored_prediction[1] - 1.0) < 1e-12,
                      "PCFR+ must persist the loss prediction for utility advantages");
                CHECK(stored_policy && stored_policy[0] == 0.5 &&
                      stored_policy[1] == 0.5,
                      "PCFR+ must persist the policy used for the update");
                CHECK(stored_average && stored_average[0] == 2.0 &&
                      stored_average[1] == 2.0,
                      "PCFR+ averaging must use the iteration-squared weight");
                CHECK(pe_regret_predictive_plus_vector(
                          stored_regret, stored_prediction, stored_policy,
                          next_policy, 2u, 1u) == 0 &&
                      next_policy[0] == 1.0 && next_policy[1] == 0.0,
                      "next PCFR+ policy must favor the positively valued action");

                {
                    const pe_persist_ops_t *persist = pe_persist_checkpoint_ops();
                    pe_persist_target_t target = {0};
                    pe_persist_source_t source = {0};
                    pe_solver_config_t solver_config = pe_solver_config_default();
                    void *restored_storage = NULL;
                    pe_infoset_id_t restored_id;
                    uint64_t restored_iteration = 0u;
                    char path[512];
                    int created = make_checkpoint_path(path, sizeof(path)) == 0;
                    solver_config.algorithm.preset = PE_PRESET_PCFR_PLUS;
                    CHECK(created, "could not create PCFR+ checkpoint path");
                    if (created)
                    {
                        target.path = path;
                        target.game_hash = 11u;
                        target.tree_hash = 22u;
                        source.path = path;
                        source.game_hash = 11u;
                        source.tree_hash = 22u;
                        CHECK(persist->save(NULL, &target, &solver_config,
                                            storage_ops, storage, 2u) == 0,
                              "could not save PCFR+ checkpoint");
                        CHECK(storage_ops->create(&restored_storage, 1u) == 0,
                              "could not create restored PCFR+ storage");
                        if (restored_storage)
                        {
                            CHECK(persist->load(NULL, &source, &solver_config,
                                                storage_ops, restored_storage,
                                                &restored_iteration) == 0,
                                  "could not load PCFR+ checkpoint");
                            restored_id = storage_ops->resolve(
                                restored_storage, 0xC339u, 2u, 1u,
                                PE_STREET_UNKNOWN);
                            stored_prediction = storage_ops->values_const(
                                restored_storage, restored_id,
                                PE_VALUES_PREDICTION, NULL);
                            stored_policy = storage_ops->values_const(
                                restored_storage, restored_id,
                                PE_VALUES_CURRENT, NULL);
                            CHECK(restored_iteration == 2u &&
                                  stored_prediction &&
                                  fabs(stored_prediction[0] + 1.0) < 1e-12 &&
                                  fabs(stored_prediction[1] - 1.0) < 1e-12 &&
                                  stored_policy && stored_policy[0] == 0.5 &&
                                  stored_policy[1] == 0.5,
                                  "checkpoint must preserve PCFR+ prediction and policy state");
                            storage_ops->destroy(restored_storage);
                        }
                        remove(path);
                    }
                }
            }
        }
        pe_update_batch_destroy(&batch);
        if (backend)
            ops->destroy(backend);
        if (storage)
            storage_ops->destroy(storage);
    }

    {
        const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
        const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
        pe_compute_config_t config = {0};
        pe_update_batch_t batch = {0};
        void *storage = NULL;
        void *backend = NULL;
        pe_infoset_id_t id;
        double *delta;
        double *average_delta;
        double *regrets;
        double *average;
        const double *stored_regrets;
        const double *stored_average;
        const double *stored_current;
        const double positive_discount = pow(501.0, 1.5) /
                                         (pow(501.0, 1.5) + 1.0);
        const double negative_discount = pow(501.0, -0.1) /
                                         (pow(501.0, -0.1) + 1.0);
        double expected_policy[2];
        double p0;
        double p1;

        config.cpu_threads = 1;
        config.deterministic = 1;
        config.regret_mode = PE_REGRET_WOP;
        config.policy_mode = PE_POLICY_REGRET_MATCHING;
        config.averaging_mode = PE_AVG_QUADRATIC;
        config.wop_warmup_iterations = 500u;
        config.storage = storage_ops;
        CHECK(storage_ops->create(&storage, 1u) == 0,
              "could not create WOP-CFR storage");
        if (storage)
        {
            id = storage_ops->resolve(storage, 0xC342u, 2u, 1u,
                                      PE_STREET_UNKNOWN);
            config.storage_self = storage;
            regrets = storage_ops->values(storage, id, PE_VALUES_REGRET, NULL);
            average = storage_ops->values(storage, id, PE_VALUES_AVERAGE, NULL);
            regrets[0] = 2.0;
            regrets[1] = -0.2;
            average[0] = 3.0;
            average[1] = 4.0;
            CHECK(ops->create(&backend, &config) == 0,
                  "could not create WOP-CFR adapter");
            CHECK(pe_update_batch_soa_begin_group(&batch, id, 2u, 1u,
                                                  &delta, &average_delta) == 0,
                  "could not create WOP-CFR update group");
            if (batch.soa.group_count == 1u)
            {
                delta[0] = 1.0;
                delta[1] = -1.0;
                average_delta[0] = 2.0;
                average_delta[1] = 3.0;
                batch.iteration = 501u;
                CHECK(ops->apply_update_batch(backend, &batch) == 0,
                      "WOP-CFR update failed");
                stored_regrets = storage_ops->values_const(
                    storage, id, PE_VALUES_REGRET, NULL);
                stored_average = storage_ops->values_const(
                    storage, id, PE_VALUES_AVERAGE, NULL);
                stored_current = storage_ops->values_const(
                    storage, id, PE_VALUES_CURRENT, NULL);
                CHECK(fabs(stored_regrets[0] - (positive_discount * 2.0 + 1.0)) < 1e-12 &&
                          fabs(stored_regrets[1] - (negative_discount * -0.2 - 1.0)) < 1e-12,
                      "WOP-CFR regret update must preserve signed asymmetric regrets");
                CHECK(fabs(stored_average[0] - (3.0 + 2.0 * 501.0 * 501.0)) < 1e-8 &&
                          fabs(stored_average[1] - (4.0 + 3.0 * 501.0 * 501.0)) < 1e-8,
                      "WOP-CFR average must start after warm-up with quadratic weights");
                p0 = positive_discount * stored_regrets[0] + 1.0 / 6.0;
                p1 = negative_discount * stored_regrets[1] - 1.0 / 6.0;
                p0 = pow(p0, 1.5);
                p1 = pow(p1 > 0.0 ? p1 : 0.0, 1.5);
                expected_policy[0] = p0 / (p0 + p1);
                expected_policy[1] = p1 / (p0 + p1);
                CHECK(fabs(stored_current[0] - expected_policy[0]) < 1e-12 &&
                          fabs(stored_current[1] - expected_policy[1]) < 1e-12,
                      "WOP-CFR adapter must persist the exact next policy");
            }
        }
        pe_update_batch_destroy(&batch);
        if (backend)
            ops->destroy(backend);
        if (storage)
            storage_ops->destroy(storage);
    }
    {
        const double z[] = {0.0};
        const double m[] = {NAN};
        const double x[] = {1.0};
        double out[] = {0.0};
        CHECK(pe_regret_predictive_plus_vector(z, m, x, out, 1u, 1u) != 0,
              "predictive RM+ accepted a non-finite prediction");
    }

    {
        const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
        const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
        pe_compute_config_t config = {0};
        pe_update_batch_t batch = {0};
        void *storage = NULL;
        void *backend = NULL;
        pe_infoset_id_t id;
        double *delta;
        double *average_delta;
        double *average;
        const double *stored_average;
        double gamma = 0.0;
        double weight;

        config.cpu_threads = 1;
        config.deterministic = 1;
        config.regret_mode = PE_REGRET_PREDICTIVE_PLUS;
        config.policy_mode = PE_POLICY_REGRET_MATCHING;
        config.averaging_mode = PE_AVG_POWER;
        config.pcfr_schedule = PE_PCFR_SCHEDULE_HS30;
        config.pcfr_schedule_horizon = 1000u;
        config.storage = storage_ops;
        CHECK(storage_ops->create(&storage, 1u) == 0,
              "could not create HS-PCFR+ storage");
        if (storage)
        {
            id = storage_ops->resolve(storage, 0xC340u, 2u, 1u,
                                      PE_STREET_UNKNOWN);
            config.storage_self = storage;
            average = storage_ops->values(storage, id, PE_VALUES_AVERAGE, NULL);
            average[0] = 10.0;
            average[1] = 20.0;
            CHECK(ops->create(&backend, &config) == 0,
                  "could not create HS-PCFR+ adapter");
            CHECK(pe_update_batch_soa_begin_group(&batch, id, 2u, 1u,
                                                  &delta, &average_delta) == 0,
                  "could not create HS-PCFR+ update group");
            if (batch.soa.group_count == 1u)
            {
                delta[0] = 0.0;
                delta[1] = 0.0;
                average_delta[0] = 1.0;
                average_delta[1] = 2.0;
                batch.iteration = 500u;
                CHECK(pe_pcfr_gamma_resolve(config.pcfr_schedule,
                                            config.pcfr_schedule_horizon,
                                            batch.iteration, &gamma) == 0,
                      "could not resolve HS30 gamma");
                weight = pow(500.0 / 501.0, gamma);
                CHECK(ops->apply_update_batch(backend, &batch) == 0,
                      "HS-PCFR+ averaging update failed");
                stored_average = storage_ops->values_const(
                    storage, id, PE_VALUES_AVERAGE, NULL);
                CHECK(fabs(stored_average[0] - (10.0 * weight + 1.0)) < 1e-12 &&
                      fabs(stored_average[1] - (20.0 * weight + 2.0)) < 1e-12,
                      "HS-PCFR+ must decay prior average by scheduled gamma");
            }
        }
        pe_update_batch_destroy(&batch);
        if (backend)
            ops->destroy(backend);
        if (storage)
            storage_ops->destroy(storage);
    }

    /* Quadratic averaging must use the weighted CPU/SIMD update path even
       when the caller selects the underlying regret and averaging axes
       directly instead of a named PCFR+ preset. */
    {
        const pe_compute_ops_t *ops = pe_compute_cpu_ref_ops();
        const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
        pe_compute_config_t config = {0};
        pe_update_batch_t batch = {0};
        void *storage = NULL;
        void *backend = NULL;
        pe_infoset_id_t id;
        double *delta;
        double *average_delta;
        const double *stored_average;

        config.cpu_threads = 1;
        config.deterministic = 1;
        config.regret_mode = PE_REGRET_PLUS;
        config.policy_mode = PE_POLICY_REGRET_MATCHING;
        config.averaging_mode = PE_AVG_QUADRATIC;
        config.storage = storage_ops;
        CHECK(storage_ops->create(&storage, 1u) == 0,
              "could not create quadratic-axis storage");
        if (storage)
        {
            config.storage_self = storage;
            id = storage_ops->resolve(storage, 0xC341u, 2u, 1u,
                                      PE_STREET_UNKNOWN);
            CHECK(ops->create(&backend, &config) == 0,
                  "could not create quadratic-axis CPU reference adapter");
            CHECK(pe_update_batch_soa_begin_group(&batch, id, 2u, 1u,
                                                  &delta, &average_delta) == 0,
                  "could not create quadratic-axis update group");
            if (batch.soa.group_count == 1u)
            {
                delta[0] = 0.0;
                delta[1] = 0.0;
                average_delta[0] = 0.5;
                average_delta[1] = 0.5;
                batch.iteration = 2u;
                CHECK(ops->apply_update_batch(backend, &batch) == 0,
                      "quadratic-axis CPU update failed");
                stored_average = storage_ops->values_const(
                    storage, id, PE_VALUES_AVERAGE, NULL);
                CHECK(stored_average && stored_average[0] == 2.0 &&
                          stored_average[1] == 2.0,
                      "quadratic averaging must be consistent on the SIMD path");
            }
        }
        pe_update_batch_destroy(&batch);
        if (backend)
            ops->destroy(backend);
        if (storage)
            storage_ops->destroy(storage);
    }

    if (failures != 0)
        return 1;
    puts("test_pcfr_plus: all tests passed");
    return 0;
}
