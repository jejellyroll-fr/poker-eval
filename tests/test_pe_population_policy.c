/*
 * test_pe_population_policy.c - paired fixed-opponent policy evaluation (#460).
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

static int close_to(double actual, double expected)
{
    return fabs(actual - expected) < 1e-12;
}

static void test_paired_model_comparison(void)
{
    /* Exact response values for the payoff matrix [[3, -1], [1, 2]]:
       loose opponent mix [0.75, 0.25] -> [2, 1.25];
       aggressive mix [0.25, 0.75] -> [0.5, 1.75]. */
    const double loose_ev[] = {2.0, 1.25};
    const double aggressive_ev[] = {0.5, 1.75};
    const pe_population_ev_scenario_v1_t scenarios[] = {
        {k_context_hash, k_actions_hash, k_loose_hash, 0.8,
         loose_ev, NULL},
        {k_context_hash, k_actions_hash, k_aggressive_hash, 0.2,
         aggressive_ev, NULL}
    };
    const double baseline_policy[] = {1.0, 0.0};
    const double candidate_policy[] = {0.0, 1.0};
    pe_population_policy_comparison_v1_t result;

    CHECK(pe_population_compare_policies_v1(
              scenarios, 2u, 2u, 0.0, baseline_policy, candidate_policy,
              &result) == PE_POPULATION_MODEL_OK,
          "valid paired fixed-opponent comparison was rejected");
    CHECK(result.version == 1u && result.action_count == 2u &&
              result.scenario_count == 2u,
          "comparison result version or shape is invalid");
    CHECK(close_to(result.baseline.nominal_ev, 1.7) &&
              close_to(result.candidate.nominal_ev, 1.35),
          "nominal policy values are %.12g / %.12g, expected 1.7 / 1.35",
          result.baseline.nominal_ev, result.candidate.nominal_ev);
    CHECK(close_to(result.baseline.worst_case_lower_ev, 0.5) &&
              close_to(result.candidate.worst_case_lower_ev, 1.25),
          "worst-case policy EVs are %.12g / %.12g",
          result.baseline.worst_case_lower_ev,
          result.candidate.worst_case_lower_ev);
    CHECK(close_to(result.baseline.weighted_q10_lower_ev, 0.5) &&
              close_to(result.candidate.weighted_q10_lower_ev, 1.25),
          "weighted lower deciles are %.12g / %.12g, expected 0.5 / 1.25",
          result.baseline.weighted_q10_lower_ev,
          result.candidate.weighted_q10_lower_ev);
    CHECK(close_to(result.baseline.nominal_fixed_opponent_br_gap, 0.25) &&
              close_to(result.candidate.nominal_fixed_opponent_br_gap, 0.6),
          "nominal fixed-opponent BR gaps are incorrect");
    CHECK(close_to(result.baseline.worst_case_fixed_opponent_br_gap, 1.25) &&
              close_to(result.candidate.worst_case_fixed_opponent_br_gap, 0.75),
          "worst fixed-opponent BR gaps are incorrect");
    CHECK(close_to(result.nominal_delta_ev, -0.35) &&
              close_to(result.worst_case_delta_ev, -0.75) &&
              close_to(result.weighted_q10_delta_ev, -0.75),
          "paired candidate losses do not match the fixed-model oracle");
}

static void test_training_benefit_and_misspecification_downside(void)
{
    const double loose_ev[] = {2.0, 1.25};
    const double aggressive_ev[] = {0.5, 1.75};
    const pe_population_ev_scenario_v1_t train[] = {
        {k_context_hash, k_actions_hash, k_aggressive_hash, 1.0,
         aggressive_ev, NULL}
    };
    const pe_population_ev_scenario_v1_t heldout[] = {
        {k_context_hash, k_actions_hash, k_loose_hash, 1.0,
         loose_ev, NULL}
    };
    const double baseline_policy[] = {1.0, 0.0};
    const double policy_adapted_to_train[] = {0.0, 1.0};
    pe_population_policy_comparison_v1_t result;

    CHECK(pe_population_compare_policies_v1(
              train, 1u, 2u, 0.0, baseline_policy,
              policy_adapted_to_train, &result) == PE_POPULATION_MODEL_OK,
          "training-model comparison was rejected");
    CHECK(close_to(result.nominal_delta_ev, 1.25),
          "adaptation did not benefit by 1.25 against its training model");

    CHECK(pe_population_compare_policies_v1(
              heldout, 1u, 2u, 0.0, baseline_policy,
              policy_adapted_to_train, &result) == PE_POPULATION_MODEL_OK,
          "held-out misspecified-model comparison was rejected");
    CHECK(close_to(result.nominal_delta_ev, -0.75),
          "held-out shift did not expose the 0.75 EV downside");
}

static void test_scenario_dependent_root_reach(void)
{
    /* The candidate improves conditional EV by 0.85 over the weighted model
     * set, but loses root EV when the intervention reduces its reach. */
    const double aggressive_ev[] = {1.0, 2.25};
    const double loose_ev[] = {2.0, 1.25};
    const pe_population_ev_scenario_v1_t scenarios[] = {
        {k_context_hash, k_actions_hash, k_aggressive_hash, 0.8,
         aggressive_ev, NULL},
        {k_context_hash, k_actions_hash, k_loose_hash, 0.2,
         loose_ev, NULL}
    };
    const double baseline_policy[] = {1.0, 0.0};
    const double candidate_policy[] = {0.0, 1.0};
    const double baseline_reach[] = {0.5, 0.1};
    const double candidate_reach[] = {0.1, 0.05};
    const double opportunity_mass[] = {100.0, 100.0};
    pe_population_policy_comparison_v1_t local;
    pe_population_root_policy_comparison_v1_t root;

    CHECK(pe_population_compare_policies_v1(
              scenarios, 2u, 2u, 0.0, baseline_policy, candidate_policy,
              &local) == PE_POPULATION_MODEL_OK,
          "valid local policy comparison was rejected");
    CHECK(close_to(local.nominal_delta_ev, 0.85),
          "conditional candidate delta is %.12g, expected 0.85",
          local.nominal_delta_ev);
    CHECK(pe_population_compare_root_policies_v1(
              scenarios, 2u, 2u, 0.0, baseline_policy, candidate_policy,
              baseline_reach, candidate_reach, opportunity_mass, &root) ==
              PE_POPULATION_MODEL_OK,
          "scenario-dependent root-reach comparison was rejected");
    CHECK(close_to(root.baseline.nominal_root_ev, 44.0) &&
              close_to(root.candidate.nominal_root_ev, 19.25),
          "root EVs are %.12g / %.12g, expected 44 / 19.25",
          root.baseline.nominal_root_ev, root.candidate.nominal_root_ev);
    CHECK(close_to(root.baseline.root_opportunity_mass, 42.0) &&
              close_to(root.candidate.root_opportunity_mass, 9.0),
          "root opportunity masses are %.12g / %.12g, expected 42 / 9",
          root.baseline.root_opportunity_mass,
          root.candidate.root_opportunity_mass);
    CHECK(close_to(root.nominal_delta_root_ev, -24.75) &&
              close_to(root.worst_case_delta_root_ev, -27.5) &&
              close_to(root.weighted_q10_delta_root_ev, -27.5),
          "reach-adjusted paired root deltas are incorrect");

    {
        const double invalid_reach[] = {1.01, 0.1};
        CHECK(pe_population_compare_root_policies_v1(
                  scenarios, 2u, 2u, 0.0, baseline_policy, candidate_policy,
                  invalid_reach, candidate_reach, opportunity_mass, &root) ==
                  PE_POPULATION_MODEL_ERR_INVALID,
              "root reach above one was accepted");
    }
}

static void test_hand_conditional_root_rows(void)
{
    const double always_first[] = {1.0, 0.0};
    const double always_second[] = {0.0, 1.0};
    const double ev_a_row0[] = {4.0, 0.0};
    const double ev_a_row1[] = {0.0, 4.0};
    const double ev_b_row0[] = {0.0, 4.0};
    const double ev_b_row1[] = {4.0, 0.0};
    const double se[] = {0.1, 0.2};
    const pe_population_root_policy_row_v1_t model_a_rows[] = {
        {"hand-a", 0.5, 1.0, 0.5, always_first, always_second, ev_a_row0, se},
        {"hand-b", 0.5, 0.5, 1.0, always_second, always_first, ev_a_row1, se}
    };
    const pe_population_root_policy_row_v1_t model_b_rows[] = {
        {"hand-a", 0.5, 1.0, 1.0, always_first, always_second, ev_b_row0, se},
        {"hand-b", 0.5, 1.0, 1.0, always_second, always_first, ev_b_row1, se}
    };
    const pe_population_root_policy_rows_scenario_v1_t scenarios[] = {
        {k_context_hash, k_actions_hash, k_loose_hash, k_aggressive_hash,
         0.5, 10.0, model_a_rows, 2u},
        {k_context_hash, k_actions_hash, k_aggressive_hash, k_loose_hash,
         0.5, 10.0, model_b_rows, 2u}
    };
    pe_population_root_policy_comparison_v1_t result;

    CHECK(pe_population_compare_root_policy_rows_v1(
              scenarios, 2u, 2u, 2.0, &result) == PE_POPULATION_MODEL_OK,
          "valid hand-conditional root rows were rejected");
    CHECK(close_to(result.baseline.nominal_root_ev, 15.0) &&
              close_to(result.candidate.nominal_root_ev, 20.0),
          "row-wise paired root values are %.12g / %.12g, expected 15 / 20",
          result.baseline.nominal_root_ev, result.candidate.nominal_root_ev);
    CHECK(close_to(result.baseline.root_opportunity_mass, 8.75) &&
              close_to(result.candidate.root_opportunity_mass, 8.75),
          "row-wise opportunity mass is %.12g / %.12g, expected 8.75 / 8.75",
          result.baseline.root_opportunity_mass,
          result.candidate.root_opportunity_mass);
    CHECK(close_to(result.nominal_delta_root_ev, 5.0) &&
              close_to(result.worst_case_delta_root_ev, -30.0) &&
              close_to(result.weighted_q10_delta_root_ev, -30.0),
          "row-wise held-out downside was not retained in paired results");
    CHECK(close_to(result.baseline.worst_case_lower_root_ev, -3.0) &&
              close_to(result.candidate.worst_case_lower_root_ev, -2.0),
          "row-wise conservative uncertainty bounds were not retained");
    {
        pe_population_root_policy_row_v1_t invalid_rows[2];
        pe_population_root_policy_rows_scenario_v1_t invalid_scenario[2];
        memcpy(invalid_rows, model_a_rows, sizeof(invalid_rows));
        invalid_rows[0].range_weight = 0.6;
        invalid_rows[1].range_weight = 0.5;
        memcpy(invalid_scenario, scenarios, sizeof(invalid_scenario));
        invalid_scenario[0].rows = invalid_rows;
        memset(&result, 0xA5, sizeof(result));
        CHECK(pe_population_compare_root_policy_rows_v1(
                  invalid_scenario, 2u, 2u, 0.0, &result) ==
                  PE_POPULATION_MODEL_ERR_INVALID,
              "range weights that do not sum to one were accepted");
        CHECK(((const unsigned char *)&result)[0] == 0xA5,
              "failed row comparison partially modified the output structure");
    }
}

static void test_observed_policy_row_fit(void)
{
    const double first_action[] = {1.0, 0.0};
    const double second_action[] = {0.0, 1.0};
    const uint64_t observed_counts[] = {80u, 20u};
    const pe_population_observed_policy_row_v1_t rows[] = {
        {"hand-a", 0.5, 1.0, 1.0, first_action, first_action},
        {"hand-b", 0.5, 1.0, 0.25, second_action, second_action}
    };
    pe_population_observed_policy_fit_v1_t result;

    CHECK(pe_population_fit_observed_policy_rows_v1(
              rows, 2u, 2u, observed_counts, 120u, 0.5, 0.95,
              &result) == PE_POPULATION_MODEL_OK,
          "valid reach-weighted observation fit was rejected");
    CHECK(result.opportunities == 120u && result.observed == 100u &&
              close_to(result.observation_coverage, 100.0 / 120.0),
          "observation opportunity denominator or coverage was lost");
    CHECK(result.frequency_gap_available &&
              close_to(result.baseline_predicted[0], 0.5) &&
              close_to(result.candidate_predicted[0], 0.8) &&
              close_to(result.candidate_absolute_frequency_gap[0], 0.0) &&
              close_to(result.baseline_absolute_frequency_gap[0], 0.3),
          "reach-conditioned policy frequencies or empirical gaps are incorrect");
    CHECK(result.baseline_brier_available && result.candidate_brier_available &&
              result.candidate_brier_score < result.baseline_brier_score &&
              result.candidate_log_loss < result.baseline_log_loss,
          "candidate predictive scores did not reflect the closer aggregate fit");
    CHECK(result.observed_lower[0] <= result.observed_mean[0] &&
              result.observed_mean[0] <= result.observed_upper[0],
          "reported uncertainty interval does not contain its smoothed mean");
    {
        const double always_first[] = {1.0, 0.0};
        const uint64_t unanimous_counts[] = {6u, 0u};
        const pe_population_observed_policy_row_v1_t repeated_rows[] = {
            {"hand-0", 1.0 / 6.0, 1.0, 1.0, always_first, always_first},
            {"hand-1", 1.0 / 6.0, 1.0, 1.0, always_first, always_first},
            {"hand-2", 1.0 / 6.0, 1.0, 1.0, always_first, always_first},
            {"hand-3", 1.0 / 6.0, 1.0, 1.0, always_first, always_first},
            {"hand-4", 1.0 / 6.0, 1.0, 1.0, always_first, always_first},
            {"hand-5", 1.0 / 6.0, 1.0, 1.0, always_first, always_first}
        };
        CHECK(pe_population_fit_observed_policy_rows_v1(
                  repeated_rows, 6u, 2u, unanimous_counts, 6u, 0.5, 0.95,
                  &result) == PE_POPULATION_MODEL_OK,
              "roundoff in a six-row unanimous policy broke predictive scoring");
        CHECK(result.baseline_predicted[0] <= 1.0 &&
                  result.candidate_predicted[0] <= 1.0 &&
                  close_to(result.baseline_predicted[0], 1.0) &&
                  close_to(result.candidate_predicted[0], 1.0),
              "roundoff normalization changed a unanimous aggregate policy");
    }
    {
        pe_population_observed_policy_row_v1_t invalid[2];
        memcpy(invalid, rows, sizeof(invalid));
        invalid[0].row_id = invalid[1].row_id;
        memset(&result, 0xA5, sizeof(result));
        CHECK(pe_population_fit_observed_policy_rows_v1(
                  invalid, 2u, 2u, observed_counts, 120u, 0.5, 0.95,
                  &result) == PE_POPULATION_MODEL_ERR_INVALID,
              "duplicate policy row IDs were accepted");
        CHECK(((const unsigned char *)&result)[0] == 0xA5,
              "failed observation fit partially modified its output");
    }
}

static void test_conservative_policy_uncertainty(void)
{
    const double action_ev[] = {2.0, 1.0};
    const double action_se[] = {0.2, 0.4};
    const pe_population_ev_scenario_v1_t scenario = {
        k_context_hash, k_actions_hash, k_loose_hash, 1.0,
        action_ev, action_se
    };
    const double baseline_policy[] = {0.5, 0.5};
    const double candidate_policy[] = {1.0, 0.0};
    pe_population_policy_comparison_v1_t result;

    CHECK(pe_population_compare_policies_v1(
              &scenario, 1u, 2u, 2.0, baseline_policy, candidate_policy,
              &result) == PE_POPULATION_MODEL_OK,
          "uncertainty-adjusted policy comparison was rejected");
    CHECK(close_to(result.baseline.nominal_ev, 1.5) &&
              close_to(result.baseline.worst_case_lower_ev, 0.9),
          "weighted standard-error penalty for the mixed policy is wrong");
    CHECK(close_to(result.candidate.nominal_ev, 2.0) &&
              close_to(result.candidate.worst_case_lower_ev, 1.6),
          "standard-error penalty for the pure policy is wrong");
}

static void test_rejects_infeasible_policies(void)
{
    const double action_ev[] = {1.0, 0.0};
    const pe_population_ev_scenario_v1_t scenario = {
        k_context_hash, k_actions_hash, k_loose_hash, 1.0, action_ev, NULL
    };
    const double baseline_policy[] = {0.4, 0.4};
    const double candidate_policy[] = {1.0, 0.0};
    pe_population_policy_comparison_v1_t result;

    memset(&result, 0xA5, sizeof(result));
    CHECK(pe_population_compare_policies_v1(
              &scenario, 1u, 2u, 0.0, baseline_policy, candidate_policy,
              &result) == PE_POPULATION_MODEL_ERR_INVALID,
          "a policy with total probability 0.8 was silently normalized");
    CHECK(((const unsigned char *)&result)[0] == 0xA5,
          "failed comparison partially modified the output structure");
}

int main(void)
{
    test_paired_model_comparison();
    test_training_benefit_and_misspecification_downside();
    test_scenario_dependent_root_reach();
    test_hand_conditional_root_rows();
    test_observed_policy_row_fit();
    test_conservative_policy_uncertainty();
    test_rejects_infeasible_policies();
    if (failures != 0)
    {
        fprintf(stderr, "test_pe_population_policy: %d failure(s)\n", failures);
        return 1;
    }
    puts("test_pe_population_policy: paired policy evaluation passed");
    return 0;
}
