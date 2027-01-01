#include <poker_eval/solver/pe_population_model.h>

#include <assert.h>
#include <math.h>
#include <stdio.h>

static void test_known_predictive_scores(void)
{
    const double prediction[] = {0.8, 0.2};
    const uint64_t counts[] = {8u, 2u};
    pe_population_predictive_score_v1_t result;

    assert(pe_population_score_frequencies_v1(
               prediction, counts, 2u, 20u, &result) == PE_POPULATION_MODEL_OK);
    assert(result.version == 1u && result.action_count == 2u);
    assert(result.observed == 10u && result.opportunities == 20u);
    assert(fabs(result.observation_coverage - 0.5) < 1e-12);
    assert(result.score_available && result.log_loss_available);
    assert(fabs(result.brier_score - 0.32) < 1e-12);
    assert(fabs(result.log_loss - 0.5004024235381879) < 1e-12);
}

static void test_missing_and_zero_probability_outcomes(void)
{
    const double prediction[] = {1.0, 0.0};
    const uint64_t no_counts[] = {0u, 0u};
    const uint64_t zero_probability_observed[] = {9u, 1u};
    pe_population_predictive_score_v1_t result;

    assert(pe_population_score_frequencies_v1(
               prediction, no_counts, 2u, 5u, &result) == PE_POPULATION_MODEL_OK);
    assert(result.observation_coverage == 0.0);
    assert(!result.score_available && !result.log_loss_available);
    assert(result.brier_score == 0.0 && result.log_loss == 0.0);

    assert(pe_population_score_frequencies_v1(
               prediction, zero_probability_observed, 2u, 10u, &result) ==
           PE_POPULATION_MODEL_OK);
    assert(result.score_available && !result.log_loss_available);
    assert(fabs(result.brier_score - 0.2) < 1e-12);
}

static void test_rejects_invalid_vectors(void)
{
    const double non_normalized[] = {0.7, 0.2};
    const double normalized[] = {0.5, 0.5};
    const uint64_t counts[] = {2u, 1u};
    pe_population_predictive_score_v1_t result;

    assert(pe_population_score_frequencies_v1(
               non_normalized, counts, 2u, 3u, &result) ==
           PE_POPULATION_MODEL_ERR_INVALID);
    assert(pe_population_score_frequencies_v1(
               normalized, counts, 2u, 2u, &result) ==
           PE_POPULATION_MODEL_ERR_INVALID);
}

int main(void)
{
    test_known_predictive_scores();
    test_missing_and_zero_probability_outcomes();
    test_rejects_invalid_vectors();
    puts("test_pe_population_predictive_score: OK");
    return 0;
}
