/* Deterministic witness-distance bucket refinement for issue #359. */

#include <poker_eval/solver/pe_cgar_refinement.h>

#include <float.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

typedef struct pe_cgar_key_row_t {
    uint64_t key;
    size_t row;
    uint32_t bucket;
} pe_cgar_key_row_t;

typedef struct pe_cgar_candidate_t {
    int found;
    uint32_t bucket;
    size_t left_row;
    size_t right_row;
    size_t witness_index;
    size_t action_index;
    double distance;
    double score;
    double cost;
    double max_impact;
    double witness_reach;
    int low_reach;
} pe_cgar_candidate_t;

typedef struct pe_cgar_work_t {
    const pe_cgar_refinement_config_t *config;
    size_t witness_count;
    size_t action_count;
    const double *values;
    uint64_t distance_evaluations;
} pe_cgar_work_t;

static int key_row_compare(const void *left_ptr, const void *right_ptr)
{
    const pe_cgar_key_row_t *left = (const pe_cgar_key_row_t *)left_ptr;
    const pe_cgar_key_row_t *right = (const pe_cgar_key_row_t *)right_ptr;
    if (left->key < right->key) return -1;
    if (left->key > right->key) return 1;
    return 0;
}

static int bucket_key_row_compare(const void *left_ptr, const void *right_ptr)
{
    const pe_cgar_key_row_t *left = (const pe_cgar_key_row_t *)left_ptr;
    const pe_cgar_key_row_t *right = (const pe_cgar_key_row_t *)right_ptr;
    if (left->bucket < right->bucket) return -1;
    if (left->bucket > right->bucket) return 1;
    return key_row_compare(left_ptr, right_ptr);
}

static uint64_t hash_u64(uint64_t hash, uint64_t value)
{
    for (unsigned shift = 0u; shift < 64u; shift += 8u)
    {
        hash ^= (uint8_t)(value >> shift);
        hash *= UINT64_C(1099511628211);
    }
    return hash;
}

static uint64_t mapping_hash(const pe_cgar_key_row_t *sorted_rows,
                             const uint32_t *bucket_ids, size_t count)
{
    uint64_t hash = UINT64_C(1469598103934665603);
    for (size_t i = 0u; i < count; ++i)
    {
        hash = hash_u64(hash, sorted_rows[i].key);
        hash = hash_u64(hash, (uint64_t)bucket_ids[sorted_rows[i].row]);
    }
    return hash;
}

static int snapshot_equal(const pe_cgar_policy_snapshot_t *left,
                          const pe_cgar_policy_snapshot_t *right)
{
    return left && right && left->game_hash == right->game_hash &&
           left->strategy_hash == right->strategy_hash &&
           left->policy_version == right->policy_version;
}

pe_cgar_refinement_config_t pe_cgar_refinement_config_default(void)
{
    pe_cgar_refinement_config_t config;
    memset(&config, 0, sizeof(config));
    config.max_iterations = 64u;
    return config;
}

static int get_distance(pe_cgar_work_t *work, size_t left_row,
                        size_t right_row, double *out_distance,
                        size_t *out_witness, size_t *out_action)
{
    size_t dimension = work->witness_count * work->action_count;
    size_t left_offset = left_row * dimension;
    size_t right_offset = right_row * dimension;
    double maximum = 0.0;
    size_t best_witness = 0u;
    size_t best_action = 0u;
    if (work->distance_evaluations >=
        work->config->max_distance_evaluations)
        return -1;
    ++work->distance_evaluations;
    for (size_t witness = 0u; witness < work->witness_count; ++witness)
    {
        for (size_t action = 0u; action < work->action_count; ++action)
        {
            size_t offset = witness * work->action_count + action;
            double difference = fabs(work->values[left_offset + offset] -
                                     work->values[right_offset + offset]);
            if (!isfinite(difference))
                return -1;
            if (difference > maximum)
            {
                maximum = difference;
                best_witness = witness;
                best_action = action;
            }
        }
    }
    *out_distance = maximum;
    if (out_witness) *out_witness = best_witness;
    if (out_action) *out_action = best_action;
    return 0;
}

static int pair_precedes(const pe_cgar_hand_observation_t *hands,
                         size_t left_a, size_t right_a,
                         size_t left_b, size_t right_b)
{
    uint64_t a0 = hands[left_a].hand_key;
    uint64_t a1 = hands[right_a].hand_key;
    uint64_t b0 = hands[left_b].hand_key;
    uint64_t b1 = hands[right_b].hand_key;
    uint64_t lo_a = a0 < a1 ? a0 : a1;
    uint64_t hi_a = a0 < a1 ? a1 : a0;
    uint64_t lo_b = b0 < b1 ? b0 : b1;
    uint64_t hi_b = b0 < b1 ? b1 : b0;
    return lo_a < lo_b || (lo_a == lo_b && hi_a < hi_b);
}

static int choose_candidate(pe_cgar_work_t *work,
                            const pe_cgar_refinement_config_t *config,
                            const pe_cgar_hand_observation_t *hands,
                            const pe_cgar_key_row_t *sorted_rows,
                            size_t hand_count,
                            const double *witness_reaches,
                            size_t witness_count,
                            size_t *members,
                            pe_cgar_candidate_t *out_best,
                            int *out_any_conflict,
                            int *out_any_impact)
{
    pe_cgar_candidate_t best;
    int any_conflict = 0;
    int any_impact = 0;
    memset(&best, 0, sizeof(best));

    for (size_t group_begin = 0u; group_begin < hand_count;)
    {
        size_t member_count = 0u;
        long double cost_sum = 0.0L;
        size_t left_index;
        double bucket_cost;
        uint32_t bucket = sorted_rows[group_begin].bucket;
        size_t group_end = group_begin;
        while (group_end < hand_count &&
               sorted_rows[group_end].bucket == bucket)
        {
            size_t row = sorted_rows[group_end].row;
            members[member_count++] = row;
            cost_sum += (long double)hands[row].estimated_split_cost;
            ++group_end;
        }
        group_begin = group_end;
        if (member_count < 2u)
            continue;
        bucket_cost = (double)(cost_sum / (long double)member_count);
        if (!isfinite(bucket_cost) || !(bucket_cost > 0.0))
            return -1;
        for (left_index = 0u; left_index < member_count; ++left_index)
        {
            for (size_t right_index = left_index + 1u;
                 right_index < member_count; ++right_index)
            {
                size_t left_row = members[left_index];
                size_t right_row = members[right_index];
                size_t witness_index;
                size_t action_index;
                double distance;
                double impact = hands[left_row].impact_weight >
                                hands[right_row].impact_weight
                                    ? hands[left_row].impact_weight
                                    : hands[right_row].impact_weight;
                double score;
                int better;
                if (get_distance(work, left_row, right_row, &distance,
                                 &witness_index, &action_index) != 0)
                    return -1;
                if (distance > 0.0)
                    any_conflict = 1;
                if (impact > 0.0)
                    any_impact = 1;
                score = distance * impact / bucket_cost;
                if (!isfinite(score))
                    return -1;
                better = !best.found || score > best.score ||
                    (!(score < best.score) && !(score > best.score) &&
                     (bucket < best.bucket ||
                      (bucket == best.bucket && pair_precedes(
                          hands, left_row, right_row,
                          best.left_row, best.right_row))));
                if (!better)
                    continue;
                best.found = 1;
                best.bucket = bucket;
                if (hands[left_row].hand_key < hands[right_row].hand_key)
                {
                    best.left_row = left_row;
                    best.right_row = right_row;
                }
                else
                {
                    best.left_row = right_row;
                    best.right_row = left_row;
                }
                best.witness_index = witness_index;
                best.action_index = action_index;
                best.distance = distance;
                best.score = score;
                best.cost = bucket_cost;
                best.max_impact = impact;
                best.witness_reach = witness_reaches[witness_index];
                best.low_reach =
                    !(hands[left_row].reach_weight > 0.0) ||
                    !(hands[right_row].reach_weight > 0.0) ||
                    !(best.witness_reach > 0.0) ||
                    hands[left_row].reach_weight <
                        config->minimum_witness_reach ||
                    hands[right_row].reach_weight <
                        config->minimum_witness_reach ||
                    best.witness_reach < config->minimum_witness_reach;
            }
        }
    }
    *out_best = best;
    *out_any_conflict = any_conflict;
    *out_any_impact = any_impact;
    return 0;
}

static int assign_to_medoids(pe_cgar_work_t *work,
                             const size_t *members, size_t member_count,
                             size_t left_medoid, size_t right_medoid,
                             uint8_t *assignments)
{
    for (size_t i = 0u; i < member_count; ++i)
    {
        size_t row = members[i];
        size_t left_row = members[left_medoid];
        size_t right_row = members[right_medoid];
        double left_distance;
        double right_distance;
        if (get_distance(work, row, left_row, &left_distance, NULL, NULL) != 0 ||
            get_distance(work, row, right_row, &right_distance, NULL, NULL) != 0)
            return -1;
        if (left_distance < right_distance)
            assignments[i] = 0u;
        else if (right_distance < left_distance)
            assignments[i] = 1u;
        else
            assignments[i] = 0u;
    }
    return 0;
}

static int update_medoid(pe_cgar_work_t *work,
                         const pe_cgar_hand_observation_t *hands,
                         const size_t *members, size_t member_count,
                         const uint8_t *assignments, uint8_t cluster,
                         size_t *out_medoid)
{
    size_t best_medoid = SIZE_MAX;
    long double best_cost = 0.0L;
    for (size_t candidate = 0u; candidate < member_count; ++candidate)
    {
        long double total = 0.0L;
        if (assignments[candidate] != cluster)
            continue;
        for (size_t other = 0u; other < member_count; ++other)
        {
            double distance;
            if (assignments[other] != cluster)
                continue;
            if (get_distance(work, members[candidate], members[other],
                             &distance, NULL, NULL) != 0)
                return -1;
            total += (long double)distance;
            if (!isfinite(total))
                return -1;
        }
        if (best_medoid == SIZE_MAX || total < best_cost ||
            (!(total < best_cost) && !(total > best_cost) &&
             hands[members[candidate]].hand_key <
                 hands[members[best_medoid]].hand_key))
        {
            best_medoid = candidate;
            best_cost = total;
        }
    }
    if (best_medoid == SIZE_MAX)
        return -1;
    *out_medoid = best_medoid;
    return 0;
}

static int split_members(pe_cgar_work_t *work,
                         const pe_cgar_refinement_config_t *config,
                         const pe_cgar_hand_observation_t *hands,
                         const size_t *members, size_t member_count,
                         size_t left_row, size_t right_row,
                         uint8_t *assignments)
{
    size_t left_medoid = 0u;
    size_t right_medoid = 0u;
    int converged = 0;
    for (size_t i = 0u; i < member_count; ++i)
    {
        if (members[i] == left_row) left_medoid = i;
        if (members[i] == right_row) right_medoid = i;
    }
    if (left_medoid == right_medoid)
        return -1;

    for (uint32_t iteration = 0u; iteration < config->max_iterations;
         ++iteration)
    {
        size_t next_left;
        size_t next_right;
        int medoids_stable;
        if (assign_to_medoids(work, members, member_count,
                              left_medoid, right_medoid, assignments) != 0 ||
            update_medoid(work, hands, members, member_count, assignments,
                          0u, &next_left) != 0 ||
            update_medoid(work, hands, members, member_count, assignments,
                          1u, &next_right) != 0)
            return -1;
        medoids_stable = next_left == left_medoid &&
                         next_right == right_medoid;
        left_medoid = next_left;
        right_medoid = next_right;
        if (medoids_stable)
        {
            /* assignments already correspond to these unchanged medoids. */
            converged = 1;
            break;
        }
    }
    return converged ? 0 : -1;
}

int pe_cgar_refine_bucket(
    const pe_cgar_refinement_config_t *config,
    const pe_cgar_policy_snapshot_t *expected_snapshot,
    const pe_cgar_policy_snapshot_t *witness_snapshot,
    const pe_cgar_hand_observation_t *hands, size_t hand_count,
    const uint64_t *witness_ids, const double *witness_reaches,
    size_t witness_count, size_t action_count,
    const double *action_values,
    uint32_t *out_bucket_ids,
    pe_cgar_mapping_metadata_t *out_metadata,
    pe_cgar_refinement_report_t *out_report)
{
    pe_cgar_key_row_t *sorted_rows = NULL;
    size_t *members = NULL;
    uint8_t *assignments = NULL;
    uint32_t *temporary_ids = NULL;
    pe_cgar_refinement_config_t resolved;
    pe_cgar_candidate_t candidate;
    pe_cgar_refinement_report_t report;
    pe_cgar_mapping_metadata_t metadata;
    pe_cgar_work_t work;
    size_t values_per_hand;
    size_t member_count = 0u;
    int any_conflict = 0;
    int any_impact = 0;
    int status = -1;

    memset(&report, 0, sizeof(report));
    report.split_parent_bucket = UINT32_MAX;
    report.new_bucket_id = UINT32_MAX;
    if (!config || !snapshot_equal(expected_snapshot, witness_snapshot) ||
        !hands || hand_count == 0u || !witness_ids ||
        !witness_reaches || witness_count == 0u || action_count == 0u ||
        !action_values || !out_bucket_ids || !out_metadata ||
        config->bucket_count == 0u ||
        config->max_bucket_count < config->bucket_count ||
        hand_count > config->max_hands || config->max_hands == 0u ||
        config->max_distance_evaluations == 0u ||
        config->max_iterations == 0u ||
        !isfinite(config->minimum_witness_reach) ||
        config->minimum_witness_reach < 0.0 ||
        hand_count > SIZE_MAX / sizeof(*sorted_rows) ||
        hand_count > SIZE_MAX / sizeof(*members) ||
        hand_count > SIZE_MAX / sizeof(*temporary_ids) ||
        hand_count > SIZE_MAX / witness_count ||
        hand_count * witness_count > SIZE_MAX / action_count)
        return -1;
    resolved = *config;
    values_per_hand = witness_count * action_count;
    if (values_per_hand > SIZE_MAX / hand_count)
        return -1;

    sorted_rows = (pe_cgar_key_row_t *)malloc(hand_count * sizeof(*sorted_rows));
    members = (size_t *)malloc(hand_count * sizeof(*members));
    assignments = (uint8_t *)malloc(hand_count * sizeof(*assignments));
    temporary_ids = (uint32_t *)malloc(hand_count * sizeof(*temporary_ids));
    if (!sorted_rows || !members || !assignments || !temporary_ids)
        goto cleanup;

    for (size_t i = 0u; i < hand_count; ++i)
    {
        if (hands[i].bucket_id >= resolved.bucket_count ||
            !isfinite(hands[i].reach_weight) || hands[i].reach_weight < 0.0 ||
            !isfinite(hands[i].impact_weight) || hands[i].impact_weight < 0.0 ||
            !isfinite(hands[i].estimated_split_cost) ||
            !(hands[i].estimated_split_cost > 0.0))
            goto cleanup;
        sorted_rows[i].key = hands[i].hand_key;
        sorted_rows[i].row = i;
        sorted_rows[i].bucket = hands[i].bucket_id;
        temporary_ids[i] = hands[i].bucket_id;
        for (size_t j = 0u; j < values_per_hand; ++j)
            if (!isfinite(action_values[i * values_per_hand + j]))
                goto cleanup;
    }
    qsort(sorted_rows, hand_count, sizeof(*sorted_rows), key_row_compare);
    for (size_t i = 1u; i < hand_count; ++i)
        if (sorted_rows[i - 1u].key == sorted_rows[i].key)
            goto cleanup;
    qsort(sorted_rows, hand_count, sizeof(*sorted_rows), bucket_key_row_compare);
    for (size_t w = 0u; w < witness_count; ++w)
        if (!isfinite(witness_reaches[w]) || witness_reaches[w] < 0.0)
            goto cleanup;

    work.config = &resolved;
    work.witness_count = witness_count;
    work.action_count = action_count;
    work.values = action_values;
    work.distance_evaluations = 0u;
    if (choose_candidate(&work, &resolved, hands, sorted_rows, hand_count,
                         witness_reaches, witness_count, members,
                         &candidate, &any_conflict, &any_impact) != 0)
        goto cleanup;

    /* Candidate grouping uses bucket/key order; mapping identity is always
       hashed in global hand-key order, independent of refinement history. */
    qsort(sorted_rows, hand_count, sizeof(*sorted_rows), key_row_compare);
    metadata.version = resolved.input_mapping_version;
    metadata.bucket_count = resolved.bucket_count;
    metadata.mapping_hash = mapping_hash(sorted_rows, temporary_ids, hand_count);
    metadata.snapshot = *expected_snapshot;
    if (!candidate.found || !any_conflict)
        status = PE_CGAR_NO_CONFLICT;
    else if (!any_impact || !(candidate.score > 0.0))
        status = PE_CGAR_NO_IMPACT;
    else if (resolved.bucket_count >= resolved.max_bucket_count)
        status = PE_CGAR_BUCKET_BUDGET_REACHED;
    else if (resolved.input_mapping_version == UINT64_MAX)
        goto cleanup;
    else
    {
        for (size_t i = 0u; i < hand_count; ++i)
        {
            size_t row = sorted_rows[i].row;
            if (hands[row].bucket_id == candidate.bucket)
                members[member_count++] = row;
        }
        if (member_count < 2u ||
            split_members(&work, &resolved, hands, members, member_count,
                          candidate.left_row, candidate.right_row,
                          assignments) != 0)
            goto cleanup;
        {
            /* The farthest-pair endpoint with the smaller key keeps the old
               bucket id; the other cluster receives the appended id. */
            size_t parent_seed = SIZE_MAX;
            uint8_t parent_cluster;
            for (size_t i = 0u; i < member_count; ++i)
                if (members[i] == candidate.left_row)
                {
                    parent_seed = i;
                    break;
                }
            if (parent_seed == SIZE_MAX)
                goto cleanup;
            parent_cluster = assignments[parent_seed];
            for (size_t i = 0u; i < member_count; ++i)
            {
                int keep = assignments[i] == parent_cluster;
                temporary_ids[members[i]] = keep
                    ? candidate.bucket : resolved.bucket_count;
            }
        }
        metadata.version = resolved.input_mapping_version + 1u;
        metadata.bucket_count = resolved.bucket_count + 1u;
        metadata.mapping_hash = mapping_hash(sorted_rows, temporary_ids,
                                              hand_count);
        report.split_parent_bucket = candidate.bucket;
        report.new_bucket_id = resolved.bucket_count;
        report.witness_id = witness_ids[candidate.witness_index];
        report.witness_index = candidate.witness_index;
        report.action_index = candidate.action_index;
        if (hands[candidate.left_row].hand_key <
            hands[candidate.right_row].hand_key)
        {
            report.left_hand_key = hands[candidate.left_row].hand_key;
            report.right_hand_key = hands[candidate.right_row].hand_key;
        }
        else
        {
            report.left_hand_key = hands[candidate.right_row].hand_key;
            report.right_hand_key = hands[candidate.left_row].hand_key;
        }
        report.witness_conflict_linf = candidate.distance;
        report.reach_weighted_conflict =
            candidate.distance * candidate.witness_reach;
        if (!isfinite(report.reach_weighted_conflict))
            goto cleanup;
        report.estimated_split_cost = candidate.cost;
        report.priority_score = candidate.score;
        report.low_reach_witness = candidate.low_reach;
        status = PE_CGAR_SPLIT_APPLIED;
    }
    report.distance_evaluations = work.distance_evaluations;
    for (size_t i = 0u; i < hand_count; ++i)
        out_bucket_ids[i] = temporary_ids[i];
    *out_metadata = metadata;
    if (out_report)
        *out_report = report;

cleanup:
    free(sorted_rows);
    free(members);
    free(assignments);
    free(temporary_ids);
    return status;
}
