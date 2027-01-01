/*
 * pe_cd_cfr_scheduler.h - certificate-aware work allocation prototype (#356)
 *
 * Domain-only scheduling policy. It consumes versioned evidence and caller
 * supplied improvement/cost estimates; it does not compute certificates,
 * mutate a strategy, or make a global guarantee from local contributions.
 */

#ifndef POKER_EVAL_PE_CD_CFR_SCHEDULER_H
#define POKER_EVAL_PE_CD_CFR_SCHEDULER_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct pe_cd_cfr_snapshot_t {
    uint64_t game_hash;
    uint64_t strategy_hash;
    uint64_t policy_version;
} pe_cd_cfr_snapshot_t;

typedef enum pe_cd_cfr_certificate_kind_t {
    PE_CD_CFR_CERT_UNKNOWN = 0,
    PE_CD_CFR_CERT_DETERMINISTIC,
    PE_CD_CFR_CERT_STATISTICAL
} pe_cd_cfr_certificate_kind_t;

typedef enum pe_cd_cfr_certificate_scope_t {
    PE_CD_CFR_CERT_LOCAL = 0,
    PE_CD_CFR_CERT_GLOBAL
} pe_cd_cfr_certificate_scope_t;

typedef struct pe_cd_cfr_certificate_t {
    pe_cd_cfr_snapshot_t snapshot;
    pe_cd_cfr_certificate_kind_t kind;
    pe_cd_cfr_certificate_scope_t scope;
    /* Bounds on deviation gain in one documented, caller-chosen unit. */
    double gain_lower;
    double gain_upper;
    /* Required for statistical evidence; not an exactness claim. */
    double confidence;
    /* Set only for simultaneous-valid intervals under adaptive stopping. */
    int simultaneous_valid;
} pe_cd_cfr_certificate_t;

typedef enum pe_cd_cfr_work_action_t {
    PE_CD_CFR_WORK_SOLVE = 0,
    PE_CD_CFR_WORK_RECERTIFY
} pe_cd_cfr_work_action_t;

typedef struct pe_cd_cfr_candidate_t {
    uint64_t key;
    pe_cd_cfr_certificate_t local_certificate;
    /* Heuristic estimate supplied by the caller, not a certified bound. */
    double predicted_gap_reduction;
    double predicted_cost;
    uint64_t visits;
    uint64_t last_served_epoch;
} pe_cd_cfr_candidate_t;

typedef struct pe_cd_cfr_schedule_config_t {
    /* Positive denominator regularizer in the caller's cost unit. */
    double cost_epsilon;
    /* Unvisited candidates are scheduled before priority-ranked solver work. */
    uint64_t minimum_visits;
    /* Force overdue work ahead of score-ranked work. Zero selects 32 epochs. */
    uint64_t max_wait_epochs;
} pe_cd_cfr_schedule_config_t;

typedef struct pe_cd_cfr_work_item_t {
    size_t candidate_index;
    pe_cd_cfr_work_action_t action;
    double heuristic_priority;
    uint64_t waited_epochs;
} pe_cd_cfr_work_item_t;

typedef struct pe_cd_cfr_schedule_stats_t {
    size_t solve_items;
    size_t recertify_items;
    size_t overdue_items;
    size_t coverage_items;
    size_t stale_or_unknown_certificates;
} pe_cd_cfr_schedule_stats_t;

typedef struct pe_cd_cfr_best_snapshot_t {
    int initialized;
    pe_cd_cfr_snapshot_t snapshot;
    pe_cd_cfr_certificate_t certificate;
} pe_cd_cfr_best_snapshot_t;

typedef enum pe_cd_cfr_certificate_status_t {
    PE_CD_CFR_STATUS_UNKNOWN = 0,
    PE_CD_CFR_STATUS_STALE,
    PE_CD_CFR_STATUS_LOCAL_ONLY,
    PE_CD_CFR_STATUS_LOCAL_STATISTICAL,
    PE_CD_CFR_STATUS_STATISTICAL,
    PE_CD_CFR_STATUS_DETERMINISTIC_GLOBAL
} pe_cd_cfr_certificate_status_t;

pe_cd_cfr_schedule_config_t pe_cd_cfr_schedule_config_default(void);

/* True only for valid, finite intervals with an exact snapshot identity. */
int pe_cd_cfr_certificate_is_current(
    const pe_cd_cfr_certificate_t *certificate,
    const pe_cd_cfr_snapshot_t *snapshot);

/* Describe evidence without upgrading local or statistical evidence into an
 * exact global certificate. */
pe_cd_cfr_certificate_status_t pe_cd_cfr_certificate_status(
    const pe_cd_cfr_certificate_t *certificate,
    const pe_cd_cfr_snapshot_t *snapshot);

/* Order a batch for one frozen policy snapshot. Any strategy change makes
 * evidence stale and produces RECERTIFY work until fresh evidence is supplied.
 * The caller must perform only the returned action and update visit metadata.
 * Returns ordered item count, or -1 for invalid input. */
int pe_cd_cfr_schedule(const pe_cd_cfr_candidate_t *candidates,
                       size_t candidate_count,
                       const pe_cd_cfr_snapshot_t *snapshot,
                       uint64_t epoch,
                       const pe_cd_cfr_schedule_config_t *config,
                       pe_cd_cfr_work_item_t *out_items,
                       size_t out_capacity,
                       pe_cd_cfr_schedule_stats_t *out_stats);

/* Pass a zero-initialized record, then retain the best independently
 * certified frozen snapshot by smallest upper
 * deviation-gain bound. The caller remains responsible for retaining the
 * strategy data addressed by the snapshot identity. Observations from a
 * different game are rejected; start a new record for a different game. */
int pe_cd_cfr_best_snapshot_observe(
    pe_cd_cfr_best_snapshot_t *best,
    const pe_cd_cfr_snapshot_t *snapshot,
    const pe_cd_cfr_certificate_t *global_certificate);

/* A target passes only when a current global deterministic or simultaneous-
 * valid statistical certificate has an upper bound at or below target. */
int pe_cd_cfr_certificate_meets_target(
    const pe_cd_cfr_certificate_t *certificate,
    const pe_cd_cfr_snapshot_t *snapshot,
    double target);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_CD_CFR_SCHEDULER_H */
