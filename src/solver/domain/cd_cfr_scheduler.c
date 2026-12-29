/* Certificate-aware allocation heuristic for issue #356. */

#include <poker_eval/solver/pe_cd_cfr_scheduler.h>

#include <math.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>

typedef struct pe_cd_cfr_ranked_t {
    pe_cd_cfr_work_item_t item;
    uint64_t key;
    uint64_t visits;
    int coverage_tier;
    int overdue_tier;
} pe_cd_cfr_ranked_t;

static int snapshot_equal(const pe_cd_cfr_snapshot_t *left,
                          const pe_cd_cfr_snapshot_t *right)
{
    return left && right && left->game_hash == right->game_hash &&
           left->strategy_hash == right->strategy_hash &&
           left->policy_version == right->policy_version;
}

static int certificate_valid(const pe_cd_cfr_certificate_t *certificate)
{
    if (!certificate ||
        (certificate->kind != PE_CD_CFR_CERT_DETERMINISTIC &&
         certificate->kind != PE_CD_CFR_CERT_STATISTICAL) ||
        (certificate->scope != PE_CD_CFR_CERT_LOCAL &&
         certificate->scope != PE_CD_CFR_CERT_GLOBAL) ||
        !isfinite(certificate->gain_lower) ||
        !isfinite(certificate->gain_upper) ||
        certificate->gain_lower > certificate->gain_upper ||
        certificate->gain_upper < 0.0)
        return 0;
    if (certificate->kind == PE_CD_CFR_CERT_STATISTICAL &&
        (!isfinite(certificate->confidence) ||
         !(certificate->confidence > 0.0 && certificate->confidence < 1.0) ||
         !certificate->simultaneous_valid))
        return 0;
    return 1;
}

static int ranked_compare(const void *left_ptr, const void *right_ptr)
{
    const pe_cd_cfr_ranked_t *left = (const pe_cd_cfr_ranked_t *)left_ptr;
    const pe_cd_cfr_ranked_t *right = (const pe_cd_cfr_ranked_t *)right_ptr;
    if (left->item.action != right->item.action)
        return left->item.action == PE_CD_CFR_WORK_RECERTIFY ? -1 : 1;
    if (left->coverage_tier != right->coverage_tier)
        return left->coverage_tier > right->coverage_tier ? -1 : 1;
    if (left->overdue_tier != right->overdue_tier)
        return left->overdue_tier > right->overdue_tier ? -1 : 1;
    if (left->overdue_tier &&
        left->item.waited_epochs != right->item.waited_epochs)
        return left->item.waited_epochs > right->item.waited_epochs ? -1 : 1;
    if (left->item.heuristic_priority > right->item.heuristic_priority)
        return -1;
    if (left->item.heuristic_priority < right->item.heuristic_priority)
        return 1;
    if (left->key != right->key)
        return left->key < right->key ? -1 : 1;
    if (left->item.candidate_index != right->item.candidate_index)
        return left->item.candidate_index < right->item.candidate_index ? -1 : 1;
    return 0;
}

pe_cd_cfr_schedule_config_t pe_cd_cfr_schedule_config_default(void)
{
    pe_cd_cfr_schedule_config_t config;
    config.cost_epsilon = 1e-12;
    config.minimum_visits = 1u;
    config.max_wait_epochs = 32u;
    return config;
}

int pe_cd_cfr_certificate_is_current(
    const pe_cd_cfr_certificate_t *certificate,
    const pe_cd_cfr_snapshot_t *snapshot)
{
    return certificate_valid(certificate) &&
           snapshot_equal(&certificate->snapshot, snapshot);
}

pe_cd_cfr_certificate_status_t pe_cd_cfr_certificate_status(
    const pe_cd_cfr_certificate_t *certificate,
    const pe_cd_cfr_snapshot_t *snapshot)
{
    if (!certificate_valid(certificate))
        return PE_CD_CFR_STATUS_UNKNOWN;
    if (!snapshot_equal(&certificate->snapshot, snapshot))
        return PE_CD_CFR_STATUS_STALE;
    if (certificate->scope == PE_CD_CFR_CERT_LOCAL)
        return certificate->kind == PE_CD_CFR_CERT_STATISTICAL
                   ? PE_CD_CFR_STATUS_LOCAL_STATISTICAL
                   : PE_CD_CFR_STATUS_LOCAL_ONLY;
    if (certificate->kind == PE_CD_CFR_CERT_STATISTICAL)
        return PE_CD_CFR_STATUS_STATISTICAL;
    return PE_CD_CFR_STATUS_DETERMINISTIC_GLOBAL;
}

int pe_cd_cfr_schedule(const pe_cd_cfr_candidate_t *candidates,
                       size_t candidate_count,
                       const pe_cd_cfr_snapshot_t *snapshot,
                       uint64_t epoch,
                       const pe_cd_cfr_schedule_config_t *config,
                       pe_cd_cfr_work_item_t *out_items,
                       size_t out_capacity,
                       pe_cd_cfr_schedule_stats_t *out_stats)
{
    pe_cd_cfr_schedule_config_t resolved;
    pe_cd_cfr_ranked_t *ranked = NULL;
    pe_cd_cfr_schedule_stats_t stats;
    size_t i;

    memset(&stats, 0, sizeof(stats));
    if (out_stats)
        *out_stats = stats;
    if (!snapshot || (!candidates && candidate_count != 0u) ||
        (!out_items && candidate_count != 0u) || out_capacity < candidate_count ||
        candidate_count > SIZE_MAX / sizeof(*ranked) ||
        candidate_count > (size_t)INT_MAX)
        return -1;
    resolved = config ? *config : pe_cd_cfr_schedule_config_default();
    if (!isfinite(resolved.cost_epsilon) || !(resolved.cost_epsilon > 0.0) ||
        resolved.minimum_visits == 0u || resolved.max_wait_epochs == 0u)
        return -1;
    if (candidate_count != 0u)
    {
        ranked = (pe_cd_cfr_ranked_t *)malloc(candidate_count * sizeof(*ranked));
        if (!ranked)
            return -1;
    }

    for (i = 0u; i < candidate_count; ++i)
    {
        const pe_cd_cfr_candidate_t *candidate = &candidates[i];
        int current = pe_cd_cfr_certificate_is_current(
            &candidate->local_certificate, snapshot);
        int local = current &&
            candidate->local_certificate.scope == PE_CD_CFR_CERT_LOCAL;
        uint64_t waited;
        if (!isfinite(candidate->predicted_gap_reduction) ||
            candidate->predicted_gap_reduction < 0.0 ||
            !isfinite(candidate->predicted_cost) ||
            candidate->predicted_cost < 0.0 ||
            candidate->last_served_epoch > epoch)
        {
            free(ranked);
            return -1;
        }
        waited = epoch - candidate->last_served_epoch;
        ranked[i].key = candidate->key;
        ranked[i].visits = candidate->visits;
        ranked[i].item.candidate_index = i;
        ranked[i].item.action = local ? PE_CD_CFR_WORK_SOLVE
                                      : PE_CD_CFR_WORK_RECERTIFY;
        ranked[i].item.waited_epochs = waited;
        ranked[i].item.heuristic_priority = local
            ? candidate->predicted_gap_reduction /
                  (candidate->predicted_cost + resolved.cost_epsilon)
            : 0.0;
        ranked[i].coverage_tier = local &&
            candidate->visits < resolved.minimum_visits;
        ranked[i].overdue_tier = waited >= resolved.max_wait_epochs;
        if (ranked[i].item.action == PE_CD_CFR_WORK_SOLVE)
            ++stats.solve_items;
        else
            ++stats.recertify_items;
        if (!local)
            ++stats.stale_or_unknown_certificates;
        if (ranked[i].coverage_tier)
            ++stats.coverage_items;
        if (ranked[i].overdue_tier)
            ++stats.overdue_items;
    }

    if (candidate_count > 1u)
        qsort(ranked, candidate_count, sizeof(*ranked), ranked_compare);
    for (i = 0u; i < candidate_count; ++i)
        out_items[i] = ranked[i].item;
    free(ranked);
    if (out_stats)
        *out_stats = stats;
    return (int)candidate_count;
}

int pe_cd_cfr_best_snapshot_observe(
    pe_cd_cfr_best_snapshot_t *best,
    const pe_cd_cfr_snapshot_t *snapshot,
    const pe_cd_cfr_certificate_t *global_certificate)
{
    if (!best || (best->initialized != 0 && best->initialized != 1) ||
        !snapshot || !certificate_valid(global_certificate) ||
        global_certificate->scope != PE_CD_CFR_CERT_GLOBAL ||
        !snapshot_equal(&global_certificate->snapshot, snapshot))
        return -1;
    if (best->initialized &&
        (!certificate_valid(&best->certificate) ||
         best->certificate.scope != PE_CD_CFR_CERT_GLOBAL ||
         !snapshot_equal(&best->certificate.snapshot, &best->snapshot) ||
         best->snapshot.game_hash != snapshot->game_hash))
        return -1;
    if (!best->initialized ||
        global_certificate->gain_upper < best->certificate.gain_upper ||
        (!(global_certificate->gain_upper < best->certificate.gain_upper) &&
         !(global_certificate->gain_upper > best->certificate.gain_upper) &&
         global_certificate->kind == PE_CD_CFR_CERT_DETERMINISTIC &&
         best->certificate.kind != PE_CD_CFR_CERT_DETERMINISTIC))
    {
        best->initialized = 1;
        best->snapshot = *snapshot;
        best->certificate = *global_certificate;
        return 1;
    }
    return 0;
}

int pe_cd_cfr_certificate_meets_target(
    const pe_cd_cfr_certificate_t *certificate,
    const pe_cd_cfr_snapshot_t *snapshot,
    double target)
{
    return isfinite(target) && target >= 0.0 &&
           pe_cd_cfr_certificate_is_current(certificate, snapshot) &&
           certificate->scope == PE_CD_CFR_CERT_GLOBAL &&
           certificate->gain_upper <= target;
}
