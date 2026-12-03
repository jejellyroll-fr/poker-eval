/*
 * test_pe_population_model.c - calibration and finite-model oracle (#460).
 *
 * The tiny payoff table below is its own exact oracle: response values are
 * calculated by hand from each fixed opponent mix before calling the robust
 * evaluator. It does not reuse the evaluator to derive the expected values.
 */

#include <poker_eval/solver/pe_population_model.h>

#include <math.h>
#include <stdio.h>
#include <string.h>

static int failures;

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

static const char k_context_hash[] =
    "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
static const char k_actions_hash[] =
    "sha256:abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789";
static const char k_loose_hash[] =
    "sha256:1111111111111111111111111111111111111111111111111111111111111111";
static const char k_aggressive_hash[] =
    "sha256:2222222222222222222222222222222222222222222222222222222222222222";

static void test_frequency_calibration_oracle(void)
{
    const uint64_t observed[] = {60u, 40u};
    pe_population_frequency_v1_t result;

    CHECK(pe_population_calibrate_frequencies_v1(
              observed, 2u, 125u, 1.0, 0.95, &result) ==
              PE_POPULATION_MODEL_OK,
          "known aggregate frequencies were rejected");
    CHECK(result.version == 1u && result.action_count == 2u,
          "frequency result version/shape is invalid");
    CHECK(result.observed == 100u && result.opportunities == 125u,
          "observed/opportunity counts were not retained");
    CHECK(fabs(result.mean[0] - 61.0 / 102.0) < 1e-12 &&
              fabs(result.mean[1] - 41.0 / 102.0) < 1e-12,
          "Dirichlet-smoothed means differ from the hand calculation");
    CHECK(fabs(result.observation_coverage - 0.8) < 1e-12,
          "coverage is %.17g, expected 0.8", result.observation_coverage);
    CHECK(result.hand_conditional_policy_identified == 0u &&
              result.selection_bias_corrected == 0u,
          "aggregate counts made an unsupported identification claim");
    CHECK(result.lower[0] <= 0.6 && result.upper[0] >= 0.6,
          "Wilson interval does not contain the observed 60%% frequency");

    /* Two different combo-conditional policies have the same aggregate
       action-0 frequency: [1, 0] and [0, 1] both average to 0.5. The
       aggregate API must not claim which policy generated the observations. */
    {
        const double policy_a[] = {1.0, 0.0};
        const double policy_b[] = {0.0, 1.0};
        const uint64_t same_aggregate[] = {1u, 1u};
        const double aggregate_a = (policy_a[0] + policy_a[1]) / 2.0;
        const double aggregate_b = (policy_b[0] + policy_b[1]) / 2.0;
        CHECK(fabs(aggregate_a - aggregate_b) < 1e-12,
              "non-identifiability fixture does not have equal aggregates");
        CHECK(pe_population_calibrate_frequencies_v1(
                  same_aggregate, 2u, 2u, 1.0, 0.95, &result) ==
                  PE_POPULATION_MODEL_OK &&
                  result.hand_conditional_policy_identified == 0u,
              "equal aggregate actions identified a hand-conditional policy");
    }

    {
        const uint64_t inconsistent[] = {60u, 66u};
        CHECK(pe_population_calibrate_frequencies_v1(
                  inconsistent, 2u, 125u, 1.0, 0.95, &result) ==
                  PE_POPULATION_MODEL_ERR_INVALID,
              "counts exceeding declared opportunities were accepted");
    }
}

static void test_fixed_opponent_and_robust_oracle(void)
{
    /* Hero payoff matrix (rows are hero actions; columns are opponent
       actions): [[3, -1], [1, 2]].

       Against the loose profile (75%% column 0), exact action EVs are
       [3*.75 - 1*.25, 1*.75 + 2*.25] = [2, 1.25].
       Against the aggressive profile (25%% column 0), they are
       [3*.25 - 1*.75, 1*.25 + 2*.75] = [.5, 1.75].
       These hand-derived values are the independent fixed-profile oracle. */
    const double loose_ev[] = {2.0, 1.25};
    const double aggressive_ev[] = {0.5, 1.75};
    const double loose_se[] = {0.1, 0.2};
    const double aggressive_se[] = {0.2, 0.1};
    const pe_population_ev_scenario_v1_t scenarios[] = {
        {k_context_hash, k_actions_hash, k_loose_hash, 0.8,
         loose_ev, loose_se},
        {k_context_hash, k_actions_hash, k_aggressive_hash, 0.2,
         aggressive_ev, aggressive_se}
    };
    pe_population_robust_result_v1_t result;

    CHECK(pe_population_robust_evaluate_v1(
              scenarios, 2u, 2u, 1.0, &result) == PE_POPULATION_MODEL_OK,
          "finite two-model evaluation was rejected");
    CHECK(result.version == 1u && result.scenario_count == 2u &&
              result.action_count == 2u,
          "robust result version/shape is invalid");
    CHECK(fabs(result.nominal_ev[0] - 1.7) < 1e-12 &&
              fabs(result.nominal_ev[1] - 1.35) < 1e-12,
          "weighted nominal values do not match the independent oracle");
    CHECK(fabs(result.worst_case_lower_ev[0] - 0.3) < 1e-12 &&
              fabs(result.worst_case_lower_ev[1] - 1.05) < 1e-12,
          "uncertainty-adjusted finite minima do not match the oracle");
    CHECK(result.robust_action == 1u,
          "finite-model maximin selected action %u, expected action 1",
          result.robust_action);
    /* The nominal weighted mean favors action 0 (1.7 > 1.35), while the
       declared finite-model maximin favors action 1 (1.05 > 0.3). */
    CHECK(result.nominal_ev[0] > result.nominal_ev[1] &&
              result.worst_case_lower_ev[1] > result.worst_case_lower_ev[0],
          "fixture failed to expose the nominal/robust trade-off");

    {
        pe_population_ev_scenario_v1_t mismatched[2];
        memcpy(mismatched, scenarios, sizeof(mismatched));
        mismatched[1].legal_actions_hash = k_context_hash;
        CHECK(pe_population_robust_evaluate_v1(
                  mismatched, 2u, 2u, 1.0, &result) ==
                  PE_POPULATION_MODEL_ERR_INVALID,
              "scenarios with different legal-action hashes were combined");
    }
}

int main(void)
{
    test_frequency_calibration_oracle();
    test_fixed_opponent_and_robust_oracle();
    if (failures != 0)
    {
        fprintf(stderr, "test_pe_population_model: %d failure(s)\n", failures);
        return 1;
    }
    puts("test_pe_population_model: calibration and robust oracle passed");
    return 0;
}
