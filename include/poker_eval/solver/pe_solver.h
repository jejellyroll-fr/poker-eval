/*
 * pe_solver.h - Public solver lifecycle (architecture v3, CTR-01)
 *
 * Copyright (C) 2026 poker-eval contributors
 *
 * Primary driving port of the hexagonal solver described in
 * docs/project/SOLVER_ARCHITECTURE_V3.md. Everything a caller needs to run a
 * solve goes through this header: configuration in, lifecycle control, results
 * out. The domain behind it knows nothing about CUDA, OpenCL, the filesystem
 * or stderr — those reach it as driven adapters injected via pe_solver_deps_t.
 *
 * This is the CTR-01 skeleton: the contract and its granularity are fixed here
 * and every entry point is present, but the implementations are stubs that
 * report PE_SOLVER_ERR_NOT_IMPLEMENTED. The types referenced by the prototypes are
 * forward-declared and completed by later tickets:
 *
 *   pe_solver_config_t     CTR-03  (pe_solver_config.h)
 *   pe_solver_deps_t       CTR-04  (pe_ports.h)
 *   pe_execution_plan_t    CTR-06  (pe_solver_plan.h)
 *   pe_diagnostics_t       CTR-06  (pe_solver_plan.h)
 *   pe_estimate_t          STO-05
 *   pe_progress_t          API-01
 *   pe_metrics_t           API-01
 *   pe_strategy_query_t    API-01
 *   pe_strategy_view_t     API-01
 *   pe_persist_target_t    API-04  (pe_persist.h)
 *   pe_persist_source_t    API-04  (pe_persist.h)
 *
 * Each of those headers includes this one and defines the struct body for the
 * tag declared here, so a typedef is never repeated (C99 forbids it).
 */

#ifndef POKER_EVAL_PE_SOLVER_H
#define POKER_EVAL_PE_SOLVER_H

#include <stddef.h>
#include <stdint.h>

#include <poker_eval/solver/pe_storage_port.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ------------------------------------------------------------------ *
 * Status codes
 * ------------------------------------------------------------------ */

/*
 * Every entry point that can fail reports a pe_solver_status_t. PE_SOLVER_OK is
 * zero so `if (pe_solver_run(s) != PE_SOLVER_OK)` reads the way callers expect.
 *
 * Named pe_solver_status_t rather than pe_status_t because that name is taken
 * twice already: <poker_eval/core/status.h> and <poker_eval/range.h> each
 * define a different enum under it, reconciled by a PE_STATUS_T_DEFINED guard
 * where the first include wins. Adding a third would have made including this
 * header alongside either of those a hard error — which is exactly what
 * happened the moment the solver needed to parse a range.
 *
 * This set covers exactly what the CTR-01 skeleton can return. Later tickets
 * extend it (invalid configuration, budget overrun, I/O failure, ...) by
 * appending values; existing values never change, since they cross the public
 * ABI.
 */
typedef enum {
    PE_SOLVER_OK = 0,
    PE_SOLVER_ERR_NULL_ARGUMENT,   /* a required pointer argument was NULL */
    PE_SOLVER_ERR_INVALID_STATE,   /* the call is not legal in the solver's state */
    PE_SOLVER_ERR_OUT_OF_MEMORY,   /* allocation failed */
    PE_SOLVER_ERR_NOT_IMPLEMENTED, /* the entry point exists but has no body yet */
    PE_SOLVER_ERR_INVALID_CONFIG,  /* the configuration cannot be honoured */
    PE_SOLVER_ERR_BUDGET_EXCEEDED, /* the estimate does not fit max_ram_bytes */
    PE_SOLVER_ERR_EXECUTION        /* an injected execution port failed */
} pe_solver_status_t;

/* ------------------------------------------------------------------ *
 * Forward declarations
 * ------------------------------------------------------------------ */

/* The solver instance is opaque: callers hold a pointer and nothing else. */
typedef struct pe_solver_t pe_solver_t;

typedef struct pe_solver_config_t   pe_solver_config_t;
typedef struct pe_solver_deps_t     pe_solver_deps_t;
typedef struct pe_execution_plan_t  pe_execution_plan_t;
typedef struct pe_diagnostics_t     pe_diagnostics_t;
typedef struct pe_estimate_t        pe_estimate_t;
typedef struct pe_progress_t        pe_progress_t;
typedef struct pe_metrics_t         pe_metrics_t;
typedef struct pe_strategy_query_t  pe_strategy_query_t;
typedef struct pe_strategy_view_t   pe_strategy_view_t;
typedef struct pe_persist_target_t  pe_persist_target_t;
typedef struct pe_persist_source_t  pe_persist_source_t;

#define PE_SOLVER_MAX_PLAYERS 8u

/**
 * Unit of a raw-currency convergence metric (issue #234).
 *
 * Every metric that leaves the API states its unit. Raw values are expressed
 * in the game's own currency (chips per game); normalized variants are
 * derived from execution.big_blind.
 */
typedef enum {
    PE_METRIC_UNIT_CHIPS_PER_GAME = 0,
    PE_METRIC_UNIT_BB_PER_GAME,
    PE_METRIC_UNIT_MBB_PER_GAME
} pe_metric_unit_t;

/** Stable name of a metric unit, for logs and UI
 *  ("chips/game", "bb/game", "mbb/game"). Never NULL. */
const char *pe_metric_unit_name(pe_metric_unit_t unit);

/**
 * What a reported exploitability measurement actually guarantees.
 *
 * UNSPECIFIED is intentional: a raw BR conversion has no game topology from
 * which to infer a guarantee and must not accidentally look like Nash.
 */
typedef enum {
    PE_GUARANTEE_UNSPECIFIED = 0,
    PE_GUARANTEE_NASH,
    PE_GUARANTEE_NO_REGRET_ONLY,
    PE_GUARANTEE_EMPIRICAL
} pe_guarantee_t;

/**
 * How a best-response measurement was, or must be, computed (issue #233).
 *
 * EXACT enumerates the game tree deterministically and carries a mathematical
 * guarantee. SAMPLED estimates the value from random trajectories and always
 * reports PE_GUARANTEE_EMPIRICAL. AUTO lets the measurement layer choose:
 * exact when the tree fits the configured budget, otherwise sampled. A result
 * always records the mode that was actually used, so an AUTO fallback can
 * never be presented as an exact result.
 */
typedef enum {
    /* Zero preserves the historical zero-initialised/positional default. */
    PE_BR_SAMPLED = 0,
    PE_BR_EXACT,
    PE_BR_AUTO
} pe_br_mode_t;

/* BR-03/05 metrics are available before the full API-01 lifecycle is wired.
 *
 * Issue #234: the multiplayer convergence model. The primary aggregate is
 * nash_conv, the NashConv of the profile:
 *
 *     NashConv(sigma) = sum_i [ u_i(BR_i(sigma_-i), sigma_-i) - u_i(sigma) ]
 *
 * i.e. the sum of the per-player unilateral best-response gains (br_gap).
 * Units and normalization:
 *
 *   - nash_conv, max_br_gap, mean_br_gap and the per-player br_gap entries
 *     are raw values in the game's currency per game; their unit is
 *     nash_conv_unit (always PE_METRIC_UNIT_CHIPS_PER_GAME today).
 *   - nash_conv_bb_per_game  = nash_conv / big_blind
 *   - nash_conv_mbb_per_game = nash_conv / big_blind * 1000
 *
 * exploitability_raw / exploitability_mbb_per_game are kept for ABI
 * compatibility and always equal nash_conv / nash_conv_mbb_per_game.
 *
 * Exact vs sampled: a result is a ground-truth measurement only when
 * br_mode == PE_BR_EXACT (guarantee NASH for two-player zero-sum, or
 * NO_REGRET_ONLY for multiway zero-sum). Whenever br_mode is
 * PE_BR_SAMPLED every value here is an empirical estimate and the
 * sampling metadata below applies; a low sampled value alone must never
 * be read as an equilibrium guarantee.
 */
/* CUDA stream timings exclude host/runtime overhead. */
typedef struct
{
    uint64_t updates, host_to_device_bytes, device_to_host_bytes, peak_device_bytes;
    double host_to_device_ms, kernel_ms, device_to_host_ms;
} pe_cuda_update_profile_t;

struct pe_metrics_t {
    double exploitability_raw;
    double exploitability_mbb_per_game;
    double big_blind;

    pe_guarantee_t guarantee;
    uint8_t num_players;
    double br_gap[PE_SOLVER_MAX_PLAYERS];
    double cce_gap;
    double utility_imbalance;

    /* Issue #233: which measurement path produced the metrics above.
       PE_BR_SAMPLED whenever any sampled estimate contributed. */
    pe_br_mode_t br_mode;

    /* Issue #234: named convergence aggregates. nash_conv is the sum of the
       unilateral BR gaps (the multiway NashConv); max/mean_br_gap guard
       against the aggregate hiding one badly exploitable player. */
    double nash_conv;
    pe_metric_unit_t nash_conv_unit;
    double nash_conv_bb_per_game;
    double nash_conv_mbb_per_game;
    double max_br_gap;
    double mean_br_gap;

    /* Issue #234: sampling metadata, meaningful when br_mode is
       PE_BR_SAMPLED. sample_count is the total number of trajectories the
       measurement drew, seed the RNG stream it used, and
       measurement_iteration the solve iteration at which the measurement
       was taken. standard_error and confidence_interval_95 are the
       standard error and the 95% half-width of nash_conv in its raw unit;
       0 means "not computed" -- it is NOT a claim of zero error. On an
       exact measurement sample_count, seed and both statistics are 0. */
    uint64_t sample_count;
    uint64_t seed;
    uint64_t measurement_iteration;
    double standard_error;
    double confidence_interval_95;

    /* Issue #235 (phase 1): where the solve's memory went, measured at query
       time from the live storage. The breakdown names the subsystems (hash
       index, metadata, regret and average values, decoded staging spans,
       allocator overhead) and derives the first-class bytes_per_infoset and
       bytes_per_strategy_slot figures; zeros mean the resolved storage
       adapter cannot attribute its memory. */
    pe_storage_memory_report_t storage_memory;

    /* Issue #235: bytes held on top of the storage by the game adapter
       (per-infoset descriptions, deal samplers). Derived at query time from
       the footprint the memory budget enforces, minus the storage's own
       self-report through its bytes() op — so the storage footprint stays
       attributed to the storage even when a custom port implements no
       detailed breakdown. 0 only when nothing sits outside the storage. */
    uint64_t adapter_bytes;

    /* Issue #235 (phase 6): the storage tier that actually ran, visible on
       the metrics even when the resolved port implements none of the drop
       machinery. Never inferred; whatever was configured. */
    pe_storage_policy_t storage_memory_policy;

    /* Issue #235 (phase 6): solver-reported drop accounting.
       recompute_calls      Re-materialisations of recomputable state a drop
                            pass removed.
       recompute_time_ms    Wall clock those re-materialisations spent.
       bytes_saved_vs_full  Recomputable bytes drop passes removed across the
                            run (cumulative; a span evicted twice counts
                            twice). The measured RAM saved against
                            PE_STORAGE_FULL. */
    uint64_t recompute_calls;
    double recompute_time_ms;
    uint64_t bytes_saved_vs_full;
    /* False while an algorithm has not yet accumulated a reportable average. */
    int average_policy_valid;

    /* Issue #339: successful full-vector update passes represented by this
       solve. For a resumed full-vector solve this includes the completed
       iterations restored from its checkpoint. Unavailable for sampled or
       non-vector execution, or if the counter would overflow. */
    uint64_t full_vector_update_passes;
    int full_vector_update_passes_available;
    pe_cuda_update_profile_t cuda_update_profile;
    int cuda_update_profile_available;
};

/** Snapshot of lifecycle progress; values are stable for one call. */
/** Why a solve loop ended.  See pe_progress_t::stop_cause. */
typedef enum {
    PE_STOP_NONE = 0,        /**< Still running, or never run. */
    PE_STOP_ITERATIONS,      /**< Reached config.max_iterations. */
    PE_STOP_TARGET,          /**< Reached the exploitability target. */
    PE_STOP_REQUESTED,       /**< pe_solver_stop() -- caller, or a signal. */
    PE_STOP_PAUSED,          /**< Left the loop paused. */
    PE_STOP_MEMORY_BUDGET,   /**< Footprint crossed execution.max_ram_bytes. */
    PE_STOP_ERROR            /**< A traversal or compute step failed. */
} pe_stop_cause_t;

/** Name for a stop cause, for logs and UI.  Never NULL. */
const char *pe_stop_cause_name(pe_stop_cause_t cause);

struct pe_progress_t {
    uint64_t iteration;
    uint64_t total_iterations;
    double fraction;
    int running;
    int paused;
    int complete;
    /* Bytes held by storage plus the game adapter, as of the last heartbeat.
       0 when the lane does not measure it. */
    uint64_t memory_bytes;
    /* Set when the solve stopped because memory_bytes crossed
       execution.max_ram_bytes rather than because it finished. */
    int memory_exhausted;
    /* Why the loop last ended.  A run that ends early can do so for several
       unrelated reasons -- the caller asked, a signal arrived, the budget was
       reached -- and reporting them all as "stopped" leaves a user watching a
       solve end on its own with nothing to go on. */
    pe_stop_cause_t stop_cause;
};

/** Identifies one infoset strategy query. */
struct pe_strategy_query_t {
    uint32_t infoset;
};

/** Borrowed view returned by a strategy query; valid until the next query. */
struct pe_strategy_view_t {
    const double *values;
    size_t count;
    uint16_t action_count;
    pe_combo_count_t combo_count;
};

/* ------------------------------------------------------------------ *
 * Lifecycle
 * ------------------------------------------------------------------ */

/**
 * Create a solver instance.
 *
 * @param cfg   Resolved configuration. Copied by the solver; the caller keeps
 *              ownership and may release it on return.
 * @param deps  Driven adapters (compute, evaluator, storage, persistence,
 *              telemetry). May be NULL, in which case the solver installs its
 *              default adapters. The pointed-to adapters must outlive the
 *              solver.
 * @return The instance, or NULL on failure.
 */
pe_solver_t *pe_solver_create(const pe_solver_config_t *cfg,
                              const pe_solver_deps_t *deps);

/**
 * Release a solver instance and everything it owns. Safe on NULL. A running
 * solve is stopped first.
 */
void pe_solver_destroy(pe_solver_t *solver);

/* ------------------------------------------------------------------ *
 * Introspection of what was actually installed
 * ------------------------------------------------------------------ */

/**
 * The configuration the solver is running, as copied at creation.
 *
 * The solver owns this copy, so it is unaffected by anything the caller does
 * to theirs after pe_solver_create returns. Valid until pe_solver_destroy.
 *
 * @return The configuration, or NULL when `solver` is NULL.
 */
const pe_solver_config_t *pe_solver_get_config(const pe_solver_t *solver);

/* ------------------------------------------------------------------ *
 * Validation and introspection — no solve, no allocation of solve memory
 * ------------------------------------------------------------------ */

/**
 * Check the configuration against the capability matrix without running
 * anything. A configuration that cannot be honoured is rejected here rather
 * than silently downgraded.
 *
 * @param out  Receives the diagnostics (errors, warnings, fallbacks). May be
 *             NULL when the caller only wants the status.
 */
pe_solver_status_t pe_solver_validate(const pe_solver_t *solver,
                               pe_diagnostics_t *out);

/** Capability bits the resolved plan actually provides. */
pe_solver_status_t pe_solver_capabilities(const pe_solver_t *solver,
                                   uint64_t *out_caps);

/*
 * What a solve would cost, before committing to it.
 *
 * Every figure is derived from the resolved plan and the declared problem
 * size; nothing here allocates or runs. The point of the structure is that
 * the parts are visible: a caller who is 30% over budget wants to know
 * whether it is the value arrays or the scratch, because only one of those
 * responds to abstraction.
 */
struct pe_estimate_t {
    /** Inputs echoed back, so a printed estimate stands on its own. */
    uint64_t infosets;
    uint64_t slots;              /**< infosets * actions * combos */
    uint32_t bytes_per_slot;     /**< from the resolved precision */
    uint32_t value_arrays;       /**< how many the plan will keep */
    pe_storage_policy_t policy;  /**< the resolved tier, echoed */

    /** Value arrays, metadata and the key map. */
    uint64_t storage_bytes;
    /** Traversal scratch and the update batches. */
    uint64_t scratch_bytes;
    /**
     * The decoded hot-span layer, at steady state (between iterations):
     * what survives the iteration boundary under the echoed tier. One
     * decoded span per touched infoset per staged array (actions * combos
     * doubles, 8 bytes each). Non-zero only under a staged compact
     * precision (f32, fixed16); f64 and mixed stage nothing, so they
     * answer zero whatever the tier echoed.
     *
     * FULL keeps everything touched (everything, for a full-tree solve);
     * COMPACT keeps only infosets acting before its pressure point — a
     * share the declared shape cannot know, so its figure is a documented
     * street-symmetric midpoint (half the layer) that carries far below
     * the slack a budget is set with; RECOMPUTE_DEEP survives nothing
     * (deterministic zero). The peak an iteration demands is the FULL
     * figure regardless of tier — the tier changes what survives the
     * boundary, not the on-demand materialisation inside one — and that
     * peak is what host_bytes covers. */
    uint64_t span_bytes;
    /** storage + scratch + the span peak. What max_ram_bytes is compared
     * against. */
    uint64_t host_bytes;
    /** 0 unless a stage was resolved onto a device. */
    uint64_t device_bytes;

    /** The budget in force, echoed; 0 when none was declared. */
    uint64_t budget_bytes;
    /** Nonzero when host_bytes fits the budget, or there is none. */
    int within_budget;
};

/**
 * Estimate the resources a solve would consume before committing to it.
 *
 * Memory is a first-class input of the configuration, not a consequence
 * discovered at run time: pe_solver_validate() refuses a plan whose estimate
 * exceeds pe_execution_config_t::max_ram_bytes, before anything is allocated.
 *
 * Returns PE_SOLVER_ERR_INVALID_CONFIG when the declared problem size is empty —
 * estimating nothing is not an estimate of zero.
 */
pe_solver_status_t pe_solver_estimate(const pe_solver_t *solver,
                               pe_estimate_t *out);

/**
 * The resolved, immutable execution plan: traversal, regret, averaging and
 * pruning ops, effective backend per stage, precision, capabilities. Exposed
 * so a caller can print what will actually run instead of what was asked for.
 */
pe_solver_status_t pe_solver_plan(const pe_solver_t *solver,
                           pe_execution_plan_t *out);

/* ------------------------------------------------------------------ *
 * Execution
 * ------------------------------------------------------------------ */

/** Run until a stop condition is met. Blocking. */
pe_solver_status_t pe_solver_run(pe_solver_t *solver);

/* Opt in to using vector_game->combo_prior as root reach for full-vector
 * training. Set before running or loading a checkpoint. The default remains
 * unit training reach. Checkpoint callers must also include the actual
 * ranges and weights in their game hash. */
pe_solver_status_t pe_solver_set_weighted_priors(pe_solver_t *solver, int enabled);

/** Request a pause at the next safe point. Idempotent; may block until the
 * current iteration reaches that point. */
pe_solver_status_t pe_solver_pause(pe_solver_t *solver);

/** Resume a paused solve. Idempotent. */
pe_solver_status_t pe_solver_resume(pe_solver_t *solver);

/** Request a graceful stop at the next safe point. Idempotent. */
pe_solver_status_t pe_solver_stop(pe_solver_t *solver);

/**
 * Current progress. Never blocks the solve loop, so it is safe to poll from
 * another thread while pe_solver_run is in flight.
 */
pe_solver_status_t pe_solver_progress(const pe_solver_t *solver,
                               pe_progress_t *out);

/* ------------------------------------------------------------------ *
 * Results
 * ------------------------------------------------------------------ */

/**
 * Read part of the solved strategy.
 *
 * @param query  What to read (infoset, street, player, ...).
 * @param out    Receives a view over the solver's storage. The view stays
 *               valid until the next mutating call on the solver.
 */
pe_solver_status_t pe_solver_strategy(const pe_solver_t *solver,
                               const pe_strategy_query_t *query,
                               pe_strategy_view_t *out);

/**
 * Read a strategy and identify combos whose policy is actually stored.
 * The legacy pe_solver_strategy() API retains its uniform fallback for
 * zero-mass combos; this API reports those combos through combo_present so
 * analysis consumers can exclude them from source coverage. The presence
 * flag is not a reach or legality claim. `combo_present` is caller-owned and
 * must hold at least `out->combo_count` bytes; each byte is set to zero or one.
 * A too-small or missing buffer is rejected with PE_SOLVER_ERR_INVALID_CONFIG.
 */
pe_solver_status_t pe_solver_strategy_with_presence(
    const pe_solver_t *solver, const pe_strategy_query_t *query,
    pe_strategy_view_t *out, uint8_t *combo_present,
    size_t combo_present_capacity);

/** Number of infosets materialised by the completed solve. */
size_t pe_solver_strategy_count(const pe_solver_t *solver);

/** Whether the configured algorithm has accumulated a reportable average policy. */
int pe_solver_average_valid(const pe_solver_t *solver);

/** Stable storage key for one materialised infoset id. */
pe_solver_status_t pe_solver_strategy_key_at(const pe_solver_t *solver,
                                             uint32_t infoset,
                                             uint64_t *out_key);

/**
 * Metrics of the solve, including the plan that actually executed: effective
 * backend per stage, resolved precision, and the exploitability guarantee that
 * applies (never "Nash" for a multiway or non-zero-sum game).
 *
 * Issue #249: `out` is filled in full on every return, including
 * PE_SOLVER_ERR_INVALID_STATE. The storage accounting (storage_memory,
 * adapter_bytes, storage_memory_policy and the drop counters) is read from the
 * live storage and the resolved config, so it never depends on a completed
 * measurement; the convergence block (exploitability, nash_conv, br_mode and
 * the sampling metadata) does. PE_SOLVER_ERR_INVALID_STATE therefore means
 * exactly "the convergence block was never measured -- its zeros are absence,
 * not a measurement", and every other field is still valid. A run that stops
 * before its first best-response measurement (memory budget, caller stop)
 * lands in that case.
 */
pe_solver_status_t pe_solver_metrics(const pe_solver_t *solver,
                              pe_metrics_t *out);

/** Read RAM adaptive-controller diagnostics without flushing storage.
 * Returns NOT_IMPLEMENTED for other storage adapters and INVALID_CONFIG
 * for a non-adaptive RAM solver. */
pe_solver_status_t pe_solver_adaptive_usage(
    const pe_solver_t *solver, pe_storage_adaptive_usage_t *out);

/* ------------------------------------------------------------------ *
 * Persistence
 * ------------------------------------------------------------------ */

/** Write a backend-independent checkpoint or a solved-strategy artefact. */
pe_solver_status_t pe_solver_save(const pe_solver_t *solver,
                           const pe_persist_target_t *target);

/** Restore from a checkpoint written by any backend. */
pe_solver_status_t pe_solver_load(pe_solver_t *solver,
                           const pe_persist_source_t *source);

#ifdef __cplusplus
}
#endif

/* BR-02 vector best response. The contract is included here so callers that
 * use the public solver header see the measurement API; the concrete vector
 * game definition remains in pe_traversal.h. */
#include <poker_eval/solver/pe_best_response.h>

#endif /* POKER_EVAL_PE_SOLVER_H */
