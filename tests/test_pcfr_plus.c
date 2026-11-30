#include <poker_eval/solver/pe_regret.h>
#include <poker_eval/solver/pe_compute.h>

#include <math.h>
#include <stdio.h>

static int failures;

#define CHECK(condition, message) \
    do { if (!(condition)) { fprintf(stderr, "%s\n", message); ++failures; } } while (0)

int main(void)
{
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
                CHECK(stored_prediction && stored_prediction[0] == 1.0 &&
                      fabs(stored_prediction[1] + 1.0) < 1e-12,
                      "PCFR+ must persist the latest instantaneous regret");
                CHECK(stored_policy && stored_policy[0] == 0.5 &&
                      stored_policy[1] == 0.5,
                      "PCFR+ must persist the policy used for the update");
                CHECK(stored_average && stored_average[0] == 2.0 &&
                      stored_average[1] == 2.0,
                      "PCFR+ averaging must use the iteration-squared weight");
                CHECK(pe_regret_predictive_plus_vector(
                          stored_regret, stored_prediction, stored_policy,
                          next_policy, 2u, 1u) == 0 &&
                      next_policy[0] == 0.0 && next_policy[1] == 1.0,
                      "next PCFR+ policy must use the stored predictor state");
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

    if (failures != 0)
        return 1;
    puts("test_pcfr_plus: all tests passed");
    return 0;
}
