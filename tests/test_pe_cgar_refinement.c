/* Regression checks for witness-guided abstraction refinement (#359). */

#include <poker_eval/solver/pe_cgar_refinement.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>

static int failures;

#define CHECK(condition, message)                                      \
    do                                                                  \
    {                                                                   \
        if (!(condition))                                               \
        {                                                               \
            fprintf(stderr, "FAILED %s:%d: %s\n", __FILE__, __LINE__, \
                    (message));                                         \
            ++failures;                                                 \
        }                                                               \
    } while (0)

static pe_cgar_refinement_config_t config_for(uint32_t bucket_count)
{
    pe_cgar_refinement_config_t config = pe_cgar_refinement_config_default();
    config.bucket_count = bucket_count;
    config.max_bucket_count = bucket_count + 1u;
    config.max_hands = 10000u;
    config.max_distance_evaluations = UINT64_C(1000000);
    config.max_iterations = 64u;
    return config;
}

static pe_cgar_policy_snapshot_t snapshot(void)
{
    pe_cgar_policy_snapshot_t value = {11u, 22u, 33u};
    return value;
}

static void test_selected_witness_reach(void)
{
    pe_cgar_hand_observation_t hands[2] = {
        {1u, 0u, 1.0, 1.0, 1.0},
        {2u, 0u, 1.0, 1.0, 1.0},
    };
    uint64_t witness_ids[2] = {7u, 8u};
    double witness_reaches[2] = {0.0, 1.0};
    /* Row-major by hand, then witness, then action: only witness 0 conflicts. */
    double action_values[4] = {0.0, 0.0, 10.0, 0.0};
    uint32_t bucket_ids[2] = {99u, 99u};
    pe_cgar_refinement_config_t config = config_for(1u);
    pe_cgar_policy_snapshot_t frozen = snapshot();
    pe_cgar_mapping_metadata_t metadata;
    pe_cgar_refinement_report_t report;

    config.minimum_witness_reach = 0.1;
    CHECK(pe_cgar_refine_bucket(
              &config, &frozen, &frozen, hands, 2u, witness_ids,
              witness_reaches, 2u, 1u, action_values, bucket_ids, &metadata,
              &report) == PE_CGAR_SPLIT_APPLIED,
          "zero-reach conflicting witness should still be reported");
    CHECK(report.witness_index == 0u,
          "largest conflict should select the zero-reach witness");
    CHECK(report.reach_weighted_conflict == 0.0,
          "reach-weighted conflict must use the selected witness reach");
    CHECK(report.low_reach_witness,
          "the selected zero-reach witness must be marked low-reach");
}

static void test_mapping_hash_is_stable_across_refinement(void)
{
    pe_cgar_hand_observation_t hands[3] = {
        {1u, 0u, 1.0, 1.0, 1.0},
        {2u, 0u, 1.0, 1.0, 1.0},
        {3u, 0u, 1.0, 1.0, 1.0},
    };
    uint64_t witness_id = 1u;
    double witness_reach = 1.0;
    double action_values[3] = {0.0, 10.0, 0.0};
    uint32_t bucket_ids[3] = {99u, 99u, 99u};
    pe_cgar_refinement_config_t config = config_for(1u);
    pe_cgar_policy_snapshot_t frozen = snapshot();
    pe_cgar_mapping_metadata_t first;
    pe_cgar_mapping_metadata_t second;
    pe_cgar_refinement_report_t report;

    CHECK(pe_cgar_refine_bucket(
              &config, &frozen, &frozen, hands, 3u, &witness_id,
              &witness_reach, 1u, 1u, action_values, bucket_ids, &first,
              &report) == PE_CGAR_SPLIT_APPLIED,
          "three-hand conflict should split");
    for (size_t i = 0u; i < 3u; ++i)
        hands[i].bucket_id = bucket_ids[i];
    config.input_mapping_version = first.version;
    config.bucket_count = first.bucket_count;
    config.max_bucket_count = first.bucket_count + 1u;
    CHECK(pe_cgar_refine_bucket(
              &config, &frozen, &frozen, hands, 3u, &witness_id,
              &witness_reach, 1u, 1u, action_values, bucket_ids, &second,
              &report) == PE_CGAR_NO_CONFLICT,
          "repeating an unchanged mapping should not split again");
    CHECK(second.mapping_hash == first.mapping_hash,
          "mapping hash must not depend on refinement history");
}

static void test_lower_key_seed_keeps_parent_bucket(void)
{
    pe_cgar_hand_observation_t hands[4] = {
        {1u, 0u, 1.0, 1.0, 1.0},
        {2u, 0u, 1.0, 3.0, 1.0},
        {3u, 0u, 1.0, 1.0, 1.0},
        {4u, 0u, 1.0, 1.0, 1.0},
    };
    uint64_t witness_id = 1u;
    double witness_reach = 1.0;
    double action_values[8] = {0.0, 0.0, 0.0, 7.0,
                               5.0, 6.0, 9.0, 4.0};
    uint32_t bucket_ids[4] = {99u, 99u, 99u, 99u};
    pe_cgar_refinement_config_t config = config_for(1u);
    pe_cgar_policy_snapshot_t frozen = snapshot();
    pe_cgar_mapping_metadata_t metadata;
    pe_cgar_refinement_report_t report;

    CHECK(pe_cgar_refine_bucket(
              &config, &frozen, &frozen, hands, 4u, &witness_id,
              &witness_reach, 1u, 2u, action_values, bucket_ids, &metadata,
              &report) == PE_CGAR_SPLIT_APPLIED,
          "four-hand fixture should split");
    CHECK(report.left_hand_key == 2u && report.right_hand_key == 4u,
          "fixture must select the expected farthest-pair seeds");
    CHECK(bucket_ids[1] == report.split_parent_bucket,
          "lower-key seed must retain its parent bucket after medoid updates");
}

int main(void)
{
    test_selected_witness_reach();
    test_mapping_hash_is_stable_across_refinement();
    test_lower_key_seed_keeps_parent_bucket();
    if (failures != 0)
        return 1;
    puts("test_pe_cgar_refinement: all checks passed");
    return 0;
}
