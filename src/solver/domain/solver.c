/*
 * solver.c - Solver lifecycle skeleton (architecture v3, CTR-01)
 *
 * Copyright (C) 2026 poker-eval contributors
 *
 * CTR-01 stood the hexagon up without wiring anything into it. CTR-04 gives it
 * a real create/destroy: the instance now owns a copy of its configuration and
 * a resolved set of driven ports, where "resolved" means every port left NULL
 * by the caller has been replaced by its default adapter. Nothing downstream
 * ever tests a port for NULL — that check happens once, here.
 *
 * Nothing in this file includes cfr_core, the GPU headers or <stdio.h>: the
 * domain reaches the outside world only through the ports.
 *
 * The vector lifecycle is executable here, including exploitability-target
 * stopping. The scalar, sampled and tree-port entry points still return
 * PE_SOLVER_ERR_NOT_IMPLEMENTED until their traversal adapters are wired.
 */

#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_solver_plan.h>
#include <poker_eval/solver/pe_compute.h>
#include <poker_eval/solver/pe_runtime.h>
#include <poker_eval/solver/pe_best_response.h>
#include <poker_eval/solver/pe_persist.h>
#include <poker_eval/solver/pe_telemetry.h>
#include <poker_eval/solver/pe_traversal.h>
#include <poker_eval/solver/pe_external_traversal.h>
#include <poker_eval/solver/pe_external_best_response.h>
#include <poker_eval/solver/pe_outcome_traversal.h>
#include <poker_eval/core/pthread_compat.h>
#include <poker_eval/core/time_compat.h>

#include "../adapters/storage_ram.h"

#include <stddef.h>
#include <inttypes.h>
#include <float.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#define PE_SOLVER_DEFAULT_GPU_BATCH 256u

static int finite_double(double value)
{
    return value >= -DBL_MAX && value <= DBL_MAX;
}

static double pe_solver_now_seconds(void)
{
    struct timespec ts;

    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0)
        return 0.0;
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1000000000.0;
}

typedef struct
{
    double *values;
    size_t capacity;
} pe_strategy_cache_t;

static void pe_solver_destroy_batch_array(pe_update_batch_t *batches,
                                          size_t count)
{
    size_t i;
    if (batches == NULL)
        return;
    for (i = 0u; i < count; ++i)
        pe_update_batch_destroy(&batches[i]);
    free(batches);
}

/*
 * The instance. Opaque to callers: everything reaches it through pe_solver.h,
 * so the layout is free to change as later tickets add the storage, the plan
 * and the run state.
 */
struct pe_solver_t {
    pe_solver_config_t config;

    /* The port describes the adapter; the instance is owned by this solver.
       Keeping the pair here makes the default RAM adapter real rather than a
       promise in pe_ports.h, and gives result queries one stable store. */
    const pe_storage_ops_t *storage;
    void *storage_self;
    pe_strategy_cache_t *strategy_cache;

    /* Filled by the execution backend once a solve has produced a result.
       Keeping availability separate from the zero-valued metrics prevents a
       caller from mistaking an unrun solver for a solved zero-exploitability
       game. */
    pe_metrics_t metrics;
    int metrics_available;
    uint64_t full_vector_update_passes;
    int full_vector_update_passes_available;

    /* Resolved dependencies: no member is NULL once creation succeeds, except
       ports whose absence is meaningful (persist, where NULL means "refuse to
       save" rather than "write somewhere"). */
    pe_solver_deps_t deps;
    pe_runtime_capabilities_t runtime;
    int runtime_probed;
    int state;
    int checkpoint_loaded;
    int weighted_priors;
    /* Issue #256: what the adaptive-variance policy has learned, kept current
       after every sampled iteration and restored when a run starts, so a
       checkpoint can carry it across a resume. */
    pe_adaptive_state_t adaptive_state;
    int adaptive_state_valid;
    uint64_t iteration;
    int runner_active;
    /* Footprint measured at the last heartbeat, and whether a budget stopped
       the run.  A sampled lane grows its state space as it samples, so the
       only honest bound is one checked while it runs. */
    uint64_t memory_bytes;
    int memory_exhausted;
    pe_stop_cause_t stop_cause;
    /* Set by the run loop after it has reached the iteration boundary at
       which a pause request is safe for persistence. */
    int pause_acknowledged;
    pthread_mutex_t lifecycle_lock;
    pthread_cond_t lifecycle_cond;
};

enum {
    PE_SOLVER_STATE_CREATED = 0,
    PE_SOLVER_STATE_VALIDATED,
    PE_SOLVER_STATE_RUNNING,
    PE_SOLVER_STATE_PAUSED,
    PE_SOLVER_STATE_STOPPED,
    PE_SOLVER_STATE_COMPLETED
};

static pthread_mutex_t *pe_solver_lifecycle_lock(const pe_solver_t *solver)
{
    return (pthread_mutex_t *)(uintptr_t)&solver->lifecycle_lock;
}

static int pe_solver_state(const pe_solver_t *solver)
{
    int state;
    pthread_mutex_lock(pe_solver_lifecycle_lock(solver));
    state = solver->state;
    pthread_mutex_unlock(pe_solver_lifecycle_lock(solver));
    return state;
}

static uint64_t pe_solver_iteration(const pe_solver_t *solver)
{
    uint64_t iteration;
    pthread_mutex_lock(pe_solver_lifecycle_lock(solver));
    iteration = solver->iteration;
    pthread_mutex_unlock(pe_solver_lifecycle_lock(solver));
    return iteration;
}

static void pe_solver_set_state(pe_solver_t *solver, int state)
{
    pthread_mutex_lock(&solver->lifecycle_lock);
    solver->state = state;
    pthread_cond_broadcast(&solver->lifecycle_cond);
    pthread_mutex_unlock(&solver->lifecycle_lock);
}

static void pe_solver_set_iteration(pe_solver_t *solver, uint64_t iteration)
{
    pthread_mutex_lock(&solver->lifecycle_lock);
    solver->iteration = iteration;
    pthread_mutex_unlock(&solver->lifecycle_lock);
}

/* The run call owns execution. A pause therefore keeps that call suspended at
 * a safe iteration boundary until resume or stop wakes it. */
static int pe_solver_wait_until_running(pe_solver_t *solver)
{
    int running;
    pthread_mutex_lock(&solver->lifecycle_lock);
    if (solver->state == PE_SOLVER_STATE_PAUSED)
    {
        solver->pause_acknowledged = 1;
        pthread_cond_broadcast(&solver->lifecycle_cond);
    }
    while (solver->state == PE_SOLVER_STATE_PAUSED)
        pthread_cond_wait(&solver->lifecycle_cond, &solver->lifecycle_lock);
    running = solver->state == PE_SOLVER_STATE_RUNNING;
    pthread_mutex_unlock(&solver->lifecycle_lock);
    return running;
}

static int pe_solver_uses_alternating_predictive_updates(
    const pe_execution_plan_t *plan)
{
    return plan != NULL &&
           (plan->regret == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS ||
            (plan->regret == PE_REGRET_PREDICTIVE_PLUS &&
             plan->averaging == PE_AVG_QUADRATIC &&
             plan->pcfr_schedule == PE_PCFR_SCHEDULE_FIXED));
}

/* ------------------------------------------------------------------ *
 * Lifecycle
 * ------------------------------------------------------------------ */

pe_solver_t *pe_solver_create(const pe_solver_config_t *cfg,
                              const pe_solver_deps_t *deps)
{
    pe_solver_t *solver;
    pe_telemetry_event_t event;
    int using_default_storage;
    int storage_rc;

    /* `deps` is optional by contract; the configuration is not. */
    if (cfg == NULL)
        return NULL;

    solver = (pe_solver_t *)calloc(1, sizeof(*solver));
    if (solver == NULL)
        return NULL;

    /* The configuration is copied, so the caller may release theirs on
       return. The dependencies are not: they are borrowed pointers whose
       adapters must outlive the solver. */
    solver->config = *cfg;
    solver->state = PE_SOLVER_STATE_CREATED;

    if (deps != NULL)
        solver->deps = *deps;
    else
        memset(&solver->deps, 0, sizeof(solver->deps));

    using_default_storage = solver->deps.storage == NULL;
    solver->storage = using_default_storage
        ? pe_storage_ram_ops() : solver->deps.storage;
    if (solver->storage == NULL || solver->storage->create == NULL ||
        solver->storage->destroy == NULL)
        storage_rc = -1;
    else if (using_default_storage)
    {
        /* ISS-235 (phase 6): the default-storage path honours the resolved
           storage tier. An injected port remains authoritative and is not
           second-guessed by the tier: honouring it is that port's job. */
        if (solver->config.execution.precision == PE_PREC_ADAPTIVE)
            solver->storage_self = pe_storage_ram_create_adaptive_with_tier(
                (size_t)solver->config.problem.expected_infosets,
                solver->config.execution.precision_error_budget,
                solver->config.execution.storage_policy);
        else
            solver->storage_self = pe_storage_ram_create_with_tier(
                (size_t)solver->config.problem.expected_infosets,
                solver->config.execution.precision,
                solver->config.execution.storage_policy);
        storage_rc = solver->storage_self != NULL ? 0 : -1;
    }
    else if (solver->config.execution.precision == PE_PREC_ADAPTIVE)
    {
        /* Adaptive precision carries an explicit error budget and cannot be
           silently downgraded through the legacy create callback. */
        storage_rc = pe_storage_create_configured(
            solver->storage, &solver->storage_self,
            (size_t)solver->config.problem.expected_infosets,
            solver->config.execution.precision,
            solver->config.execution.precision_error_budget);
    }
    else
        storage_rc = solver->storage->create(
            &solver->storage_self,
            (size_t)solver->config.problem.expected_infosets);
    if (storage_rc != 0)
    {
        free(solver);
        return NULL;
    }
    solver->strategy_cache = (pe_strategy_cache_t *)calloc(1u, sizeof(*solver->strategy_cache));
    if (solver->strategy_cache == NULL)
    {
        solver->storage->destroy(solver->storage_self);
        free(solver);
        return NULL;
    }
    if (solver->config.problem.expected_actions != 0u &&
        solver->config.problem.expected_combos != 0u &&
        (size_t)solver->config.problem.expected_actions >
            SIZE_MAX / (size_t)solver->config.problem.expected_combos)
    {
        free(solver->strategy_cache);
        solver->storage->destroy(solver->storage_self);
        free(solver);
        return NULL;
    }
    solver->strategy_cache->capacity =
        (size_t)solver->config.problem.expected_actions *
        (size_t)solver->config.problem.expected_combos;
    if (solver->strategy_cache->capacity == 0u)
        solver->strategy_cache->capacity = 1u;
    solver->strategy_cache->values = (double *)calloc(
        solver->strategy_cache->capacity, sizeof(double));
    if (solver->strategy_cache->values == NULL)
    {
        free(solver->strategy_cache);
        solver->storage->destroy(solver->storage_self);
        free(solver);
        return NULL;
    }
    if (pthread_mutex_init(&solver->lifecycle_lock, NULL) != 0)
    {
        free(solver->strategy_cache->values);
        free(solver->strategy_cache);
        solver->storage->destroy(solver->storage_self);
        free(solver);
        return NULL;
    }
    if (pthread_cond_init(&solver->lifecycle_cond, NULL) != 0)
    {
        pthread_mutex_destroy(&solver->lifecycle_lock);
        free(solver->strategy_cache->values);
        free(solver->strategy_cache);
        solver->storage->destroy(solver->storage_self);
        free(solver);
        return NULL;
    }
    /* The compute adapters consume the same resolved pair once the execution
       driver is installed. Keep the dependency view coherent for accessors
       and for that next tranche. */
    solver->deps.storage = solver->storage;

    /* Runtime probing is deliberately lazy at the solver boundary: a caller
       that selected a concrete backend pays no probe cost, while AUTO gets a
       real machine-specific decision before plan validation. An injected
       compute port remains authoritative and is not second-guessed by the
       host probe. */
    if ((solver->config.execution.backend == PE_COMPUTE_AUTO ||
         solver->config.execution.stages.traversal == PE_COMPUTE_AUTO ||
         solver->config.execution.stages.update == PE_COMPUTE_AUTO ||
         solver->config.execution.stages.terminal_eval == PE_COMPUTE_AUTO) &&
        solver->deps.compute == NULL && pe_runtime_probe(&solver->runtime) == 0)
        solver->runtime_probed = 1;

    /* Resolve the ports exactly once. Substituting the sink here is what lets
       every later emit call be unconditional. */
    if (solver->deps.telemetry == NULL)
        solver->deps.telemetry = pe_telemetry_null();

    /* The first event a solver ever produces. It exists to prove the port is
       wired: a caller that installed an adapter sees it, and its absence means
       the injection silently dropped the adapter. */
    memset(&event, 0, sizeof(event));
    event.level = PE_LOG_INFO;
    event.category = "solver";
    event.message = "solver created\n";
    event.iteration = 0;
    pe_telemetry_emit(solver->deps.telemetry, &event);

    return solver;
}

void pe_solver_destroy(pe_solver_t *solver)
{
    if (solver == NULL)
        return;

    pthread_mutex_lock(&solver->lifecycle_lock);
    if (solver->state == PE_SOLVER_STATE_RUNNING ||
        solver->state == PE_SOLVER_STATE_PAUSED)
        solver->state = PE_SOLVER_STATE_STOPPED;
    pthread_cond_broadcast(&solver->lifecycle_cond);
    while (solver->runner_active)
        pthread_cond_wait(&solver->lifecycle_cond, &solver->lifecycle_lock);
    pthread_mutex_unlock(&solver->lifecycle_lock);

    /* Give a buffering adapter its chance before the pointer goes away. */
    pe_telemetry_flush(solver->deps.telemetry);

    if (solver->storage != NULL && solver->storage->destroy != NULL)
        solver->storage->destroy(solver->storage_self);
    if (solver->strategy_cache != NULL)
    {
        free(solver->strategy_cache->values);
        free(solver->strategy_cache);
    }

    pthread_cond_destroy(&solver->lifecycle_cond);
    pthread_mutex_destroy(&solver->lifecycle_lock);
    free(solver);
}

/* ------------------------------------------------------------------ *
 * Introspection of what was actually installed
 * ------------------------------------------------------------------ */

const pe_solver_config_t *pe_solver_get_config(const pe_solver_t *solver)
{
    if (solver == NULL)
        return NULL;
    return &solver->config;
}

const pe_telemetry_ops_t *pe_solver_get_telemetry(const pe_solver_t *solver)
{
    if (solver == NULL)
        return NULL;
    return solver->deps.telemetry;
}

const pe_storage_ops_t *pe_solver_get_storage(const pe_solver_t *solver)
{
    if (solver == NULL)
        return NULL;
    return solver->storage;
}

void *pe_solver_get_storage_instance(const pe_solver_t *solver)
{
    return solver ? solver->storage_self : NULL;
}

/* ------------------------------------------------------------------ *
 * Validation and introspection
 * ------------------------------------------------------------------ */

/*
 * Capabilities available to a plan.
 *
 * Until the game-rules port exists there is nothing to ask, so validation
 * assumes everything is provided and checks what it can: the combination, the
 * parameter ranges and the memory budget. A capability that is genuinely
 * absent will be caught once a game can say so — the resolver already refuses
 * on missing capabilities, it is the source of the mask that is provisional.
 */
static uint64_t pe_solver_available_caps(const pe_solver_t *solver)
{
    (void)solver;
    return (uint64_t)PE_CAP_ALL;
}

static uint64_t pe_solver_validation_caps(const pe_solver_t *solver)
{
    uint64_t caps = pe_solver_available_caps(solver);

    if (!pe_gpu_terminal_eval_gate_is_open())
        caps &= ~((uint64_t)PE_CAP_GPU_TERMINAL_EVAL);
    if (!pe_gpu_regret_update_gate_is_open())
        caps &= ~((uint64_t)PE_CAP_GPU_REGRET_UPDATE);
    return caps;
}

static size_t pe_solver_stage_batch(const pe_solver_config_t *cfg,
                                    const char *stage_name)
{
    if (strcmp(stage_name, "terminal_eval") == 0)
        return cfg->execution.terminal_batch_size;
    if (strcmp(stage_name, "traversal") == 0)
        return cfg->execution.sample_batch_size;
    return cfg->execution.update_batch_size;
}

static void pe_solver_apply_runtime_backends(const pe_solver_t *solver,
                                             pe_solver_config_t *cfg)
{
    struct {
        pe_compute_kind_t *stage;
        const char *name;
    } stages[3];
    size_t i;

    if (!solver || !cfg || !solver->runtime_probed ||
        cfg->execution.backend != PE_COMPUTE_AUTO)
        return;
    stages[0].stage = &cfg->execution.stages.traversal;
    stages[0].name = "traversal";
    stages[1].stage = &cfg->execution.stages.update;
    stages[1].name = "update";
    stages[2].stage = &cfg->execution.stages.terminal_eval;
    stages[2].name = "terminal_eval";
    for (i = 0u; i < sizeof(stages) / sizeof(stages[0]); ++i)
    {
        pe_compute_kind_t selected;
        if (*stages[i].stage != PE_COMPUTE_AUTO)
            continue;
        selected = pe_runtime_recommended_backend_for_batch(
            &solver->runtime, pe_solver_stage_batch(cfg, stages[i].name));
        if (selected != PE_COMPUTE_AUTO)
            *stages[i].stage = selected;
    }
}

/* Issue #234: the exploitability stop condition is one of three targets.
   Every enabled (non-zero) target is expressed in mbb/game and must be
   satisfied by the same BR measurement before the loop stops early. */
static int pe_solver_any_target(const pe_solver_t *solver)
{
    return solver != NULL &&
           (solver->config.target_exploitability_mbb > 0.0 ||
            solver->config.target_nash_conv_mbb > 0.0 ||
            solver->config.target_max_br_gap_mbb > 0.0);
}

static pe_solver_status_t pe_solver_targets_reached(
    const pe_solver_t *solver, const pe_metrics_t *metrics, int *out_reached)
{
    int reached = 1;

    if (!solver || !metrics || !out_reached)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (!pe_solver_any_target(solver))
    {
        /* Measurement-only checks must never stop a solve that disabled
           every target. */
        *out_reached = 0;
        return PE_SOLVER_OK;
    }
    if (solver->config.target_exploitability_mbb > 0.0 &&
        (pe_best_response_target_reached(
             metrics->exploitability_mbb_per_game,
             solver->config.target_exploitability_mbb,
             out_reached) != PE_SOLVER_OK || !*out_reached))
        reached = 0;
    if (reached && solver->config.target_nash_conv_mbb > 0.0 &&
        (pe_best_response_target_reached(
             metrics->nash_conv_mbb_per_game,
             solver->config.target_nash_conv_mbb,
             out_reached) != PE_SOLVER_OK || !*out_reached))
        reached = 0;
    if (reached && solver->config.target_max_br_gap_mbb > 0.0)
    {
        double measured = metrics->max_br_gap / metrics->big_blind * 1000.0;
        if (pe_best_response_target_reached(
                measured, solver->config.target_max_br_gap_mbb,
                out_reached) != PE_SOLVER_OK || !*out_reached)
            reached = 0;
    }
    *out_reached = reached;
    return PE_SOLVER_OK;
}

static pe_valid_severity_t pe_solver_resolve_plan(
    const pe_solver_t *solver, pe_execution_plan_t *out_plan,
    pe_diagnostics_t *out_diag)
{
    pe_solver_config_t cfg;

    if (!solver || !out_plan)
        return PE_VALID_ERROR;
    cfg = solver->config;
    pe_solver_apply_runtime_backends(solver, &cfg);
    return pe_plan_resolve(&cfg, pe_solver_validation_caps(solver), out_plan,
                           out_diag);
}

pe_solver_status_t pe_solver_validate(const pe_solver_t *solver,
                               pe_diagnostics_t *out)
{
    pe_execution_plan_t plan;
    pe_estimate_t estimate;
    pe_diagnostics_t local;
    pe_diagnostics_t *diag = (out != NULL) ? out : &local;

    if (solver == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;

    if (pe_solver_any_target(solver) &&
        (!finite_double(solver->config.execution.big_blind) ||
         solver->config.execution.big_blind <= 0.0))
        return PE_SOLVER_ERR_INVALID_CONFIG;

    if (pe_solver_resolve_plan(solver, &plan, diag) == PE_VALID_ERROR)
        return PE_SOLVER_ERR_INVALID_CONFIG;

    /* Nothing has been allocated at this point, and nothing will be if the
       estimate does not fit: that is the whole point of asking first. */
    if (pe_plan_estimate(&plan, &solver->config.problem,
                         solver->config.execution.max_ram_bytes,
                         &estimate, diag) == PE_VALID_ERROR)
        return (estimate.infosets == 0) ? PE_SOLVER_ERR_INVALID_CONFIG
                                        : PE_SOLVER_ERR_BUDGET_EXCEEDED;

    return PE_SOLVER_OK;
}

pe_solver_status_t pe_solver_capabilities(const pe_solver_t *solver,
                                   uint64_t *out_caps)
{
    if (solver == NULL || out_caps == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    *out_caps = pe_solver_available_caps(solver);
    return PE_SOLVER_OK;
}

pe_solver_status_t pe_solver_estimate(const pe_solver_t *solver,
                               pe_estimate_t *out)
{
    pe_execution_plan_t plan;

    if (solver == NULL || out == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;

    if (pe_solver_resolve_plan(solver, &plan, NULL) == PE_VALID_ERROR)
        return PE_SOLVER_ERR_INVALID_CONFIG;

    switch (pe_plan_estimate(&plan, &solver->config.problem,
                             solver->config.execution.max_ram_bytes, out, NULL))
    {
    case PE_VALID_ERROR:
        /* An empty problem size and a busted budget are different failures,
           and `out` distinguishes them: infosets is 0 for the first. */
        return (out->infosets == 0) ? PE_SOLVER_ERR_INVALID_CONFIG
                                    : PE_SOLVER_ERR_BUDGET_EXCEEDED;
    case PE_VALID_OK:
    case PE_VALID_WARNING:
    case PE_VALID_FALLBACK:
    default:
        return PE_SOLVER_OK;
    }
}

pe_solver_status_t pe_solver_plan(const pe_solver_t *solver,
                           pe_execution_plan_t *out)
{
    if (solver == NULL || out == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;

    if (pe_solver_resolve_plan(solver, out, NULL) == PE_VALID_ERROR)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    return PE_SOLVER_OK;
}

static uint64_t pe_solver_footprint_bytes(const pe_solver_t *solver);

static void pe_solver_vector_emit_heartbeat(pe_solver_t *solver,
                                             uint64_t iteration)
{
    if (!solver)
        return;
    /* Issue #249: this lane published 0.0 as absence without saying so, which
       reads as a converged zero.  `br_mode` carries the same statement the
       sampled heartbeat makes, so a frontend can tell the two apart. */
    pe_telemetry_emitf(
        solver->deps.telemetry, PE_LOG_INFO, "solver", iteration,
        "progress iteration=%" PRIu64 " total=%" PRIu64
        " fraction=%.4f exploitability_mbb=%.6f target_mbb=%.6f"
        " br_mode=%s memory_mb=%.1f budget_mb=%.1f\n",
        iteration, solver->config.max_iterations,
        solver->config.max_iterations > 0u
            ? (double)iteration / (double)solver->config.max_iterations : 0.0,
        solver->metrics_available
            ? solver->metrics.exploitability_mbb_per_game : 0.0,
        solver->config.target_exploitability_mbb,
        solver->metrics_available
            ? pe_br_mode_name(solver->metrics.br_mode) : "unmeasured",
        (double)solver->memory_bytes / (1024.0 * 1024.0),
        (double)solver->config.execution.max_ram_bytes / (1024.0 * 1024.0));
    pe_telemetry_flush(solver->deps.telemetry);
}

typedef struct
{
    const pe_vector_game_t *game;
    const pe_storage_ops_t *storage;
    void *storage_self;
} pe_solver_vector_strategy_adapter_t;

/* A vector game's strategy callback is optional because standalone BR
 * callers may intentionally ask for the uniform policy.  A running solver is
 * different: its exploitability checks must inspect the average strategy it
 * has accumulated in storage. */
static int pe_solver_vector_strategy_from_storage(
    const void *state, uint64_t infoset_key, uint16_t action,
    pe_value_vec_t *out, void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    uint16_t action_count;
    pe_combo_count_t combo_count;
    pe_infoset_id_t id;
    const double *average;
    size_t length = 0u;
    size_t combo;

    if (!adapter || !adapter->game || !adapter->game->action_count ||
        !out || !out->v)
        return -1;
    action_count = adapter->game->action_count(
        state, adapter->game->user);
    if (action_count == 0u || action >= action_count)
        return -1;
    for (combo = 0u; combo < out->n; ++combo)
        out->v[combo] = 1.0 / (double)action_count;

    if (!adapter->storage || !adapter->storage->find ||
        !adapter->storage->shape || !adapter->storage->values_const)
        return adapter->game->strategy
            ? adapter->game->strategy(state, infoset_key, action, out,
                                      adapter->game->user) : 0;
    id = adapter->storage->find(adapter->storage_self, infoset_key);
    if (id == PE_INFOSET_ID_INVALID)
        return adapter->game->strategy
            ? adapter->game->strategy(state, infoset_key, action, out,
                                      adapter->game->user) : 0;
    if (adapter->storage->shape(adapter->storage_self, id, &action_count,
                                &combo_count, NULL) != 0 ||
        action >= action_count || combo_count != out->n)
        return -1;
    const double *partial = NULL;
    if (pe_storage_serves(adapter->storage, PE_VALUES_LOCKED) &&
        adapter->storage->get_flags)
    {
        uint8_t flags = 0u;
        if (adapter->storage->get_flags(adapter->storage_self, id, &flags))
            return -1;
        if (flags & PE_INFOSET_LOCKED)
        {
            const double *locked = adapter->storage->values_const(
                adapter->storage_self, id, PE_VALUES_LOCKED, &length);
            if (!locked || length != (size_t)action_count * combo_count)
                return -1;
            for (combo = 0u; combo < combo_count; ++combo)
            {
                double total = 0.0;
                for (uint16_t a = 0u; a < action_count; ++a)
                {
                    double p = locked[pe_storage_slot_at(
                        combo_count, a, (pe_combo_id_t)combo)];
                    if (!finite_double(p) || p < 0.0 || p > 1.0)
                        return -1;
                    total += p;
                }
                if (!finite_double(total) || total <= 0.0 ||
                    fabs(total - 1.0) > fmin(1e-3, 1e-9 + action_count * 2e-5))
                    return -1;
                out->v[combo] = locked[pe_storage_slot_at(
                    combo_count, action, (pe_combo_id_t)combo)] / total;
            }
            return 0;
        }
        if (flags & PE_INFOSET_PARTIAL_LOCKED)
        {
            partial = adapter->storage->values_const(adapter->storage_self, id,
                                                      PE_VALUES_LOCKED, &length);
            if (!partial || length != (size_t)action_count * combo_count) return -1;
        }
    }
    if (adapter->game->strategy)
        return adapter->game->strategy(state, infoset_key, action, out,
                                      adapter->game->user);
    average = adapter->storage->values_const(
        adapter->storage_self, id, PE_VALUES_AVERAGE, &length);
    if (!average || length < (size_t)action_count * combo_count)
        return -1;
    for (combo = 0u; combo < combo_count; ++combo)
    {
        double total = 0.0;
        uint16_t candidate;
        if (partial && partial[combo] >= 0.0)
        {
            for (candidate = 0u; candidate < action_count; ++candidate)
            {
                double p = partial[pe_storage_slot_at(combo_count, candidate, (pe_combo_id_t)combo)];
                if (!finite_double(p) || p < 0.0 || p > 1.0) return -1;
                total += p;
            }
            if (fabs(total - 1.0) > 1e-9) return -1;
            out->v[combo] = partial[pe_storage_slot_at(combo_count, action, (pe_combo_id_t)combo)] / total;
            continue;
        }
        double value = average[pe_storage_slot_at(
            combo_count, action, (pe_combo_id_t)combo)];
        for (candidate = 0u; candidate < action_count; ++candidate)
        {
            double candidate_value = average[pe_storage_slot_at(
                combo_count, candidate, (pe_combo_id_t)combo)];
            if (!finite_double(candidate_value) || candidate_value < 0.0)
                return -1;
            total += candidate_value;
        }
        if (!finite_double(value) || value < 0.0)
            return -1;
        out->v[combo] = total > 0.0
            ? value / total
            : 1.0 / (double)action_count;
    }
    return 0;
}

static int pe_solver_vector_measure_is_chance(const void *state, void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->is_chance(state, adapter->game->user);
}

static uint16_t pe_solver_vector_measure_chance_count(const void *state,
                                                       void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->chance_outcome_count(state, adapter->game->user);
}

static double pe_solver_vector_measure_chance_weight(const void *state,
                                                      uint16_t outcome,
                                                      void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->chance_outcome_weight(
        state, outcome, adapter->game->user);
}

static const void *pe_solver_vector_measure_apply_chance(const void *state,
                                                          int outcome,
                                                          void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->apply_chance(state, outcome, adapter->game->user);
}

static int pe_solver_vector_measure_is_terminal(const void *state, void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->is_terminal(state, adapter->game->user);
}

static int pe_solver_vector_measure_acting_player(const void *state,
                                                   void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->acting_player(state, adapter->game->user);
}

static uint16_t pe_solver_vector_measure_action_count(const void *state,
                                                       void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->action_count(state, adapter->game->user);
}

static uint64_t pe_solver_vector_measure_infoset_key(const void *state,
                                                      void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->infoset_key(state, adapter->game->user);
}

static const void *pe_solver_vector_measure_apply_action(const void *state,
                                                          uint16_t action,
                                                          void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->apply_action(state, action, adapter->game->user);
}

static int pe_solver_vector_measure_terminal_values(
    const void *state, const pe_reach_vec_t *reach,
    pe_value_vec_t *out_values, uint8_t players, void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->terminal_values(
        state, reach, out_values, players, adapter->game->user);
}

static void pe_solver_vector_measure_release_state(const void *state,
                                                    void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    adapter->game->release_state(state, adapter->game->user);
}

static int pe_solver_vector_measure_combo_compatible(
    const void *state, uint8_t player, pe_combo_id_t player_combo,
    uint8_t opponent, pe_combo_id_t opponent_combo, void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->combo_compatible(
        state, player, player_combo, opponent, opponent_combo,
        adapter->game->user);
}

static int pe_solver_vector_measure_combo_mass(
    const void *state, const pe_reach_vec_t *reach, uint8_t player,
    pe_value_vec_t *out_mass, void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->combo_mass(state, reach, player, out_mass,
                                     adapter->game->user);
}

static int pe_solver_vector_measure_combo_prior(
    uint8_t player, pe_combo_id_t combo, double *out_weight, void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->combo_prior(player, combo, out_weight,
                                      adapter->game->user);
}

static int pe_solver_vector_measure_combo_available(
    const void *state, uint8_t player, pe_combo_id_t combo, void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->combo_available(state, player, combo, adapter->game->user);
}

static double pe_solver_vector_measure_chance_denominator(
    const void *state, void *user)
{
    pe_solver_vector_strategy_adapter_t *adapter =
        (pe_solver_vector_strategy_adapter_t *)user;
    return adapter->game->chance_weight_denominator(state, adapter->game->user);
}

static void pe_solver_drop_recomputable(const pe_solver_t *solver);

static pe_solver_status_t pe_solver_run_vector(pe_solver_t *solver,
                                                const pe_execution_plan_t *plan)
{
    pe_traversal_ctx_t traversal;
    pe_update_batch_t batch = {0};
    const pe_traversal_ops_t *ops;
    const pe_compute_ops_t *compute_ops;
    pe_compute_config_t compute_config;
    void *compute_self = NULL;
    uint64_t iteration;
    uint64_t completed_iterations;
    int target_reached = 0;
    uint8_t update_pass;
    uint8_t update_pass_count;
    const int target_enabled = pe_solver_any_target(solver);
    double run_start_seconds;
    double br_seconds_total = 0.0;
    int rc;

    if (solver->deps.vector_game == NULL ||
        (plan->traversal != PE_TRAVERSAL_FULL_VECTOR &&
         plan->traversal != PE_TRAVERSAL_FULL_SCALAR) ||
        ((plan->regret == PE_REGRET_PREDICTIVE_PLUS ||
          plan->regret == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS) &&
         (solver->deps.vector_game->strategy != NULL ||
          solver->deps.vector_game->player_count != 2u)) ||
        (plan->regret == PE_REGRET_WOP &&
         solver->deps.vector_game->strategy != NULL) ||
        (plan->regret == PE_REGRET_VAD &&
         (solver->deps.vector_game->strategy != NULL ||
          !pe_storage_serves(solver->storage, PE_VALUES_CURRENT) ||
          !pe_storage_serves(solver->storage, PE_VALUES_ALGORITHM_STATE))) ||
        (solver->config.max_iterations == 0u && !target_enabled))
        return PE_SOLVER_ERR_NOT_IMPLEMENTED;

    /* FULL_SCALAR is the scalar algorithm contract. The complete legacy game
       adapter currently exposes the exact vector-form state interface, so it
       uses the same full traversal while preserving the preset's regret,
       policy and averaging axes. This is not a silent preset fallback. */

    ops = pe_traversal_full_vector_ops();
    if (ops == NULL || pe_traversal_ctx_init(&traversal,
                                             solver->deps.vector_game) != 0)
        return PE_SOLVER_ERR_EXECUTION;
    if (pe_traversal_ctx_set_storage(&traversal, solver->storage,
                                     solver->storage_self) != 0)
    {
        pe_traversal_ctx_destroy(&traversal);
        return PE_SOLVER_ERR_EXECUTION;
    }
    traversal.on_terminal_reach = solver->deps.on_terminal_reach;
    traversal.terminal_reach_user = solver->deps.terminal_reach_user;
    traversal.regret_mode = plan->regret;
    traversal.pdcfr_alpha = solver->config.algorithm.pdcfr_alpha;

    compute_ops = solver->deps.compute;
    if (compute_ops == NULL)
    {
        switch (plan->stages.update)
        {
        case PE_COMPUTE_CPU_PAR:
            compute_ops = pe_compute_cpu_par_ops();
            break;
        case PE_COMPUTE_CPU_REF:
        case PE_COMPUTE_AUTO:
            compute_ops = pe_compute_cpu_ref_ops();
            break;
        case PE_COMPUTE_CUDA:
            compute_ops = pe_compute_cuda_ops();
            break;
        case PE_COMPUTE_OPENCL:
            compute_ops = pe_compute_opencl_ops();
            break;
        case PE_COMPUTE_HIP:
            compute_ops = pe_compute_hip_ops();
            break;
        case PE_COMPUTE_METAL:
            compute_ops = pe_compute_metal_ops();
            break;
        case PE_COMPUTE_COUNT:
        default:
            compute_ops = NULL;
            break;
        }
    }
    memset(&compute_config, 0, sizeof(compute_config));
    compute_config.cpu_threads = solver->config.execution.cpu_threads;
    compute_config.deterministic = solver->config.execution.deterministic;
    compute_config.simd_kernel = plan->simd_kernel;
    compute_config.sample_batch_size = solver->config.execution.sample_batch_size;
    compute_config.terminal_batch_size = solver->config.execution.terminal_batch_size;
    compute_config.update_batch_size = solver->config.execution.update_batch_size;
    compute_config.regret_mode = plan->regret;
    compute_config.policy_mode = plan->policy;
    compute_config.averaging_mode = plan->averaging;
    compute_config.dcfr_alpha = solver->config.algorithm.dcfr_alpha;
    compute_config.dcfr_beta = solver->config.algorithm.dcfr_beta;
    compute_config.dcfr_gamma = solver->config.algorithm.dcfr_gamma;
    compute_config.dcfr_schedule = solver->config.algorithm.dcfr_schedule;
    compute_config.dcfr_schedule_horizon =
        solver->config.algorithm.dcfr_schedule_horizon;
    compute_config.averaging_delay = solver->config.algorithm.averaging_delay;
    compute_config.exponential_lambda =
        solver->config.algorithm.exponential_lambda;
    compute_config.pcfr_schedule = plan->pcfr_schedule;
    compute_config.pcfr_schedule_horizon = plan->pcfr_schedule_horizon;
    compute_config.pdcfr_alpha = solver->config.algorithm.pdcfr_alpha;
    compute_config.pdcfr_gamma = solver->config.algorithm.pdcfr_gamma;
    compute_config.wop_warmup_iterations =
        solver->config.algorithm.wop_warmup_iterations;
    compute_config.vad_warmup_iterations =
        solver->config.algorithm.vad_warmup_iterations;
    compute_config.experimental_ablation = plan->experimental_ablation;
    compute_config.storage = solver->storage;
    compute_config.storage_self = solver->storage_self;
    if (pe_compute_kind_is_gpu(plan->stages.update) &&
        compute_config.terminal_batch_size == 0u)
        compute_config.terminal_batch_size = PE_SOLVER_DEFAULT_GPU_BATCH;
    if (compute_ops == NULL || compute_ops->create == NULL ||
        compute_ops->destroy == NULL || compute_ops->apply_update_batch == NULL ||
        compute_ops->create(&compute_self, &compute_config) != 0)
    {
        pe_traversal_ctx_destroy(&traversal);
        return PE_SOLVER_ERR_EXECUTION;
    }

    solver->metrics.cuda_update_profile_available = 0;
    if (solver->config.profile_cuda_updates && plan->stages.update == PE_COMPUTE_CUDA)
    {
        if (compute_ops != pe_compute_cuda_ops() ||
            pe_compute_cuda_profile_enable(compute_self) != 0)
        {
            compute_ops->destroy(compute_self);
            pe_traversal_ctx_destroy(&traversal);
            return PE_SOLVER_ERR_EXECUTION;
        }
    }
    pe_solver_set_state(solver, PE_SOLVER_STATE_RUNNING);
    completed_iterations = pe_solver_iteration(solver);
    update_pass_count = pe_solver_uses_alternating_predictive_updates(plan)
        ? solver->deps.vector_game->player_count : 1u;
    solver->full_vector_update_passes = 0u;
    solver->full_vector_update_passes_available = 1;
    if (update_pass_count != 0u && completed_iterations != 0u)
    {
        if (completed_iterations > UINT64_MAX / update_pass_count)
            solver->full_vector_update_passes_available = 0;
        else
            solver->full_vector_update_passes =
                completed_iterations * update_pass_count;
    }
    run_start_seconds = pe_solver_now_seconds();
    for (iteration = completed_iterations;
         (solver->config.max_iterations == 0u ||
          iteration < solver->config.max_iterations) && !target_reached &&
         pe_solver_wait_until_running(solver);)
    {
        pe_telemetry_counters_t iteration_counters = {0};
        ++iteration;
        rc = 0;
        for (update_pass = 0u; update_pass < update_pass_count; ++update_pass)
        {
            pe_telemetry_counters_t pass_counters;
            traversal.update_player =
                pe_solver_uses_alternating_predictive_updates(plan)
                ? (int)update_pass : -1;
            rc = ops->begin_iteration(&traversal, iteration);
            if (rc == 0 && solver->weighted_priors)
                rc = pe_traversal_set_root_priors(&traversal);
            if (rc == 0)
                rc = ops->run_iteration(&traversal, &batch);
            if (rc == 0)
                rc = ops->end_iteration(&traversal, iteration);
            if (rc == 0)
                batch.iteration = iteration;
            if (rc == 0 && compute_ops->apply_update_batch(
                    compute_self, &batch) != 0)
                rc = -1;
            if (rc != 0)
                break;
            if (solver->full_vector_update_passes_available)
            {
                if (solver->full_vector_update_passes == UINT64_MAX)
                    solver->full_vector_update_passes_available = 0;
                else
                    ++solver->full_vector_update_passes;
            }
            pass_counters = traversal.counters;
            iteration_counters.updates_emitted += pass_counters.updates_emitted;
            iteration_counters.updates_after_reduce +=
                (uint64_t)batch.count + (uint64_t)batch.soa.value_count;
            iteration_counters.batch_peak_bytes =
                iteration_counters.batch_peak_bytes > pass_counters.batch_peak_bytes
                    ? iteration_counters.batch_peak_bytes : pass_counters.batch_peak_bytes;
            iteration_counters.vec_allocs += pass_counters.vec_allocs;
            iteration_counters.merge_comparisons += pass_counters.merge_comparisons;
        }
        if (rc != 0)
        {
            pe_update_batch_destroy(&batch);
            pe_traversal_ctx_destroy(&traversal);
            compute_ops->destroy(compute_self);
            pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
            return PE_SOLVER_ERR_EXECUTION;
        }
        {
            pe_telemetry_counters_t counters = iteration_counters;
            pe_telemetry_emit_counters(
                solver->deps.telemetry, PE_LOG_DEBUG, "compute", iteration,
                &counters, "vector compute counters\n");
        }
        pe_solver_set_iteration(solver, iteration);
        pe_solver_drop_recomputable(solver);

        /* The declared shape can underestimate the actual number of
           information sets. Enforce the same held-memory budget used by
           sampled solves at the iteration boundary. The completed iteration
           remains available for inspection or checkpointing. */
        if (solver->config.execution.max_ram_bytes > 0u)
        {
            solver->memory_bytes = pe_solver_footprint_bytes(solver);
            if (solver->memory_bytes == UINT64_MAX ||
                solver->memory_bytes > solver->config.execution.max_ram_bytes)
            {
                solver->memory_exhausted = 1;
                solver->stop_cause = PE_STOP_MEMORY_BUDGET;
                pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
                break;
            }
        }

        if (((plan->regret != PE_REGRET_VAD &&
              plan->regret != PE_REGRET_WOP) ||
             plan->experimental_ablation ==
                 PE_EXPERIMENTAL_ABLATION_NO_WARMUP ||
             (plan->regret == PE_REGRET_VAD &&
              iteration > plan->vad_warmup_iterations) ||
             (plan->regret == PE_REGRET_WOP &&
              iteration > plan->wop_warmup_iterations)) &&
            ((solver->config.exploitability_interval > 0u &&
              iteration % solver->config.exploitability_interval == 0u) ||
             (target_enabled && solver->config.max_iterations > 0u &&
              iteration == solver->config.max_iterations)))
        {
            pe_best_response_vector_config_t br_config =
                pe_best_response_vector_config_default();
            pe_exploitability_vector_result_t result = {0};
            pe_vector_game_t measured_game = *solver->deps.vector_game;
            pe_solver_vector_strategy_adapter_t strategy_adapter;
            double gaps[PE_SOLVER_MAX_PLAYERS] = {0.0};
            uint8_t player;
            int reached = 0;
            double measurement_start_seconds = pe_solver_now_seconds();

            if (compute_ops->sync != NULL && compute_ops->sync(compute_self) != 0)
            {
                pe_update_batch_destroy(&batch);
                pe_traversal_ctx_destroy(&traversal);
                compute_ops->destroy(compute_self);
                pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
                return PE_SOLVER_ERR_EXECUTION;
            }
            {
                strategy_adapter.game = solver->deps.vector_game;
                strategy_adapter.storage = solver->storage;
                strategy_adapter.storage_self = solver->storage_self;
                measured_game.is_chance = measured_game.is_chance
                    ? pe_solver_vector_measure_is_chance : NULL;
                measured_game.chance_outcome_count =
                    measured_game.chance_outcome_count
                    ? pe_solver_vector_measure_chance_count : NULL;
                measured_game.chance_outcome_weight =
                    measured_game.chance_outcome_weight
                    ? pe_solver_vector_measure_chance_weight : NULL;
                measured_game.apply_chance = measured_game.apply_chance
                    ? pe_solver_vector_measure_apply_chance : NULL;
                measured_game.is_terminal =
                    pe_solver_vector_measure_is_terminal;
                measured_game.acting_player =
                    pe_solver_vector_measure_acting_player;
                measured_game.action_count =
                    pe_solver_vector_measure_action_count;
                measured_game.infoset_key = measured_game.infoset_key
                    ? pe_solver_vector_measure_infoset_key : NULL;
                measured_game.strategy =
                    pe_solver_vector_strategy_from_storage;
                measured_game.apply_action =
                    pe_solver_vector_measure_apply_action;
                measured_game.terminal_values = measured_game.terminal_values
                    ? pe_solver_vector_measure_terminal_values : NULL;
                measured_game.release_state = measured_game.release_state
                    ? pe_solver_vector_measure_release_state : NULL;
                measured_game.combo_compatible =
                    measured_game.combo_compatible
                    ? pe_solver_vector_measure_combo_compatible : NULL;
                measured_game.combo_mass = measured_game.combo_mass
                    ? pe_solver_vector_measure_combo_mass : NULL;
                measured_game.combo_prior = measured_game.combo_prior
                    ? pe_solver_vector_measure_combo_prior : NULL;
                measured_game.combo_available = measured_game.combo_available
                    ? pe_solver_vector_measure_combo_available : NULL;
                measured_game.chance_weight_denominator =
                    measured_game.chance_weight_denominator
                    ? pe_solver_vector_measure_chance_denominator : NULL;
                measured_game.user = &strategy_adapter;
            }
            if (pe_exploitability_vector(&measured_game,
                                          &br_config, &result) != PE_SOLVER_OK)
            {
                pe_update_batch_destroy(&batch);
                pe_traversal_ctx_destroy(&traversal);
                compute_ops->destroy(compute_self);
                pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
                return PE_SOLVER_ERR_EXECUTION;
            }
            for (player = 0u;
                 player < solver->deps.vector_game->player_count; ++player)
                gaps[player] = result.br_gap[player];
            if (pe_best_response_metrics_from_multiway(
                    measured_game.player_count, 1, gaps, 0.0,
                    0.0, solver->config.execution.big_blind,
                    &solver->metrics) != PE_SOLVER_OK ||
                pe_solver_targets_reached(solver, &solver->metrics,
                                          &reached) != PE_SOLVER_OK)
            {
                pe_update_batch_destroy(&batch);
                pe_traversal_ctx_destroy(&traversal);
                compute_ops->destroy(compute_self);
                pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
                return PE_SOLVER_ERR_EXECUTION;
            }
            solver->metrics.br_mode = PE_BR_EXACT;
            /* Issue #234: an exact measurement draws no trajectories; the
               iteration stamp records when the measurement was taken. */
            solver->metrics.sample_count = 0;
            solver->metrics.seed = 0;
            solver->metrics.measurement_iteration = iteration;
            solver->metrics_available = 1;
            target_reached = reached;
            {
                double br_seconds = pe_solver_now_seconds() -
                                    measurement_start_seconds;
                double elapsed_seconds = pe_solver_now_seconds() -
                                         run_start_seconds;
                br_seconds_total += br_seconds;
                if (solver->deps.on_measurement)
                {
                    pe_metrics_t checkpoint_metrics;

                    /* The running metrics contain BR results, while storage
                       attribution is normally filled only by this query.
                       Snapshot it while the storage is still live. */
                    if (pe_solver_metrics(solver, &checkpoint_metrics) != PE_SOLVER_OK)
                    {
                        pe_update_batch_destroy(&batch);
                        pe_traversal_ctx_destroy(&traversal);
                        compute_ops->destroy(compute_self);
                        pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
                        return PE_SOLVER_ERR_EXECUTION;
                    }
                    solver->deps.on_measurement(
                        iteration, elapsed_seconds,
                        elapsed_seconds - br_seconds_total, br_seconds,
                        &checkpoint_metrics, solver->deps.measurement_user);
                }
            }
        }
        /* Full-tree traversal can spend substantial time between BR checks.
           Publish the iteration heartbeat independently so frontends never
           confuse an expensive convergence check with a stalled solver. */
        pe_solver_vector_emit_heartbeat(solver, iteration);
    }

    if (pe_solver_state(solver) == PE_SOLVER_STATE_STOPPED ||
        pe_solver_state(solver) == PE_SOLVER_STATE_PAUSED)
    {
        if (compute_ops->sync != NULL && compute_ops->sync(compute_self) != 0)
        {
            pe_update_batch_destroy(&batch);
            pe_traversal_ctx_destroy(&traversal);
            compute_ops->destroy(compute_self);
            pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
            return PE_SOLVER_ERR_EXECUTION;
        }
        /* Preserve a budget stop already recorded at the iteration boundary.
           A caller-requested stop must also be visible in progress reports. */
        pthread_mutex_lock(&solver->lifecycle_lock);
        if (solver->stop_cause == PE_STOP_NONE)
            solver->stop_cause = solver->state == PE_SOLVER_STATE_PAUSED
                ? PE_STOP_PAUSED : PE_STOP_REQUESTED;
        pthread_mutex_unlock(&solver->lifecycle_lock);
        pe_update_batch_destroy(&batch);
        pe_traversal_ctx_destroy(&traversal);
        compute_ops->destroy(compute_self);
        return PE_SOLVER_OK;
    }

    if (compute_ops->sync != NULL && compute_ops->sync(compute_self) != 0)
    {
        pe_update_batch_destroy(&batch);
        pe_traversal_ctx_destroy(&traversal);
        compute_ops->destroy(compute_self);
        pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
        return PE_SOLVER_ERR_EXECUTION;
    }
    if (solver->config.profile_cuda_updates && plan->stages.update == PE_COMPUTE_CUDA)
    {
        if (pe_compute_cuda_profile_read(compute_self, &solver->metrics.cuda_update_profile) != 0)
        {
            pe_update_batch_destroy(&batch);
            pe_traversal_ctx_destroy(&traversal);
            compute_ops->destroy(compute_self);
            pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
            return PE_SOLVER_ERR_EXECUTION;
        }
        solver->metrics.cuda_update_profile_available = 1;
    }
    pe_update_batch_destroy(&batch);
    pe_traversal_ctx_destroy(&traversal);
    compute_ops->destroy(compute_self);
    pe_solver_set_state(solver, PE_SOLVER_STATE_COMPLETED);
    solver->checkpoint_loaded = 0;
    return PE_SOLVER_OK;
}

typedef struct
{
    const pe_external_game_t *base;
    const pe_storage_ops_t *storage;
    void *storage_self;
    pe_policy_mode_t policy;
    pe_regret_mode_t regret;
    double exponential_lambda;
} pe_sampled_adapter_t;

static int sampled_is_terminal(const void *state, void *user)
{
    pe_sampled_adapter_t *adapter = (pe_sampled_adapter_t *)user;
    return adapter->base->is_terminal(state, adapter->base->user);
}

static int sampled_acting_player(const void *state, void *user)
{
    pe_sampled_adapter_t *adapter = (pe_sampled_adapter_t *)user;
    return adapter->base->acting_player(state, adapter->base->user);
}

static uint16_t sampled_action_count(const void *state, void *user)
{
    pe_sampled_adapter_t *adapter = (pe_sampled_adapter_t *)user;
    return adapter->base->action_count(state, adapter->base->user);
}

/* Installed only over a game that has the callback (see
   pe_solver_run_sampled), so a keyless game stays keyless for its readers:
   the traversals fall back to key 0 themselves, and the best response has to
   be able to tell that there is no key at all. */
static uint64_t sampled_infoset_key(const void *state, void *user)
{
    pe_sampled_adapter_t *adapter = (pe_sampled_adapter_t *)user;
    return adapter->base->infoset_key(state, adapter->base->user);
}

static const void *sampled_apply_action(const void *state, uint16_t action,
                                        void *user)
{
    pe_sampled_adapter_t *adapter = (pe_sampled_adapter_t *)user;
    return adapter->base->apply_action(state, action, adapter->base->user);
}

static const void *sampled_apply_chance(const void *state, int outcome,
                                        void *user)
{
    pe_sampled_adapter_t *adapter = (pe_sampled_adapter_t *)user;
    return adapter->base->apply_chance(state, outcome, adapter->base->user);
}

static void sampled_release_state(const void *state, void *user)
{
    pe_sampled_adapter_t *adapter = (pe_sampled_adapter_t *)user;
    if (adapter->base->release_state)
        adapter->base->release_state(state, adapter->base->user);
}

static int sampled_chance_with_user(const void *state, pe_rng_t *rng,
                                    pe_chance_sample_t *out, void *user)
{
    pe_sampled_adapter_t *adapter = (pe_sampled_adapter_t *)user;
    return adapter->base->sample_chance_with_user(
        state, rng, out, adapter->base->user);
}

static const void *sampled_chance_child(const void *state, pe_rng_t *rng,
                                        pe_chance_sample_t *out, void *user)
{
    pe_sampled_adapter_t *adapter = (pe_sampled_adapter_t *)user;
    return adapter->base->sample_chance_child(
        state, rng, out, adapter->base->user);
}

static int8_t sampled_street_of(const void *state, void *user)
{
    pe_sampled_adapter_t *adapter = (pe_sampled_adapter_t *)user;
    return adapter->base->street_of
        ? adapter->base->street_of(state, adapter->base->user)
        : PE_STREET_UNKNOWN;
}

static double sampled_action_probability(const void *state, uint64_t key,
                                         uint16_t action, void *user)
{
    pe_sampled_adapter_t *adapter = (pe_sampled_adapter_t *)user;
    uint16_t actions = adapter->base->action_count(state, adapter->base->user);
    pe_infoset_id_t id;
    const double *regrets;
    size_t length = 0u;
    double positive = 0.0;
    double lambda;
    if (actions == 0u || action >= actions || !adapter->storage->resolve ||
        !adapter->storage->values_const)
        return 0.0;
    /* Resolve with this state's real street: this callback runs before the
       traversal resolves the same key, so a miss here CREATES the infoset —
       and creating it with PE_STREET_UNKNOWN would leave it uncounted by
       every per-street statistic (ISS-232). */
    id = adapter->storage->resolve(
        adapter->storage_self, key, actions, 1u,
        adapter->base->street_of
            ? adapter->base->street_of(state, adapter->base->user)
            : PE_STREET_UNKNOWN);
    if (id == PE_INFOSET_ID_INVALID)
        return 0.0;
    regrets = adapter->storage->values_const(adapter->storage_self, id,
                                             PE_VALUES_REGRET, &length);
    if (!regrets || length < actions)
        return 1.0 / (double)actions;

    if (adapter->policy == PE_POLICY_EXPONENTIAL)
    {
        double maximum = 0.0;
        double total = 0.0;

        lambda = adapter->exponential_lambda;
        if (!finite_double(lambda) || lambda <= 0.0)
            lambda = 1.0;

        /* The legacy exponential policy deliberately ignores non-positive
           regrets.  Keep that behaviour for PE_REGRET_LEGACY_EXP; the v3
           compute policy remains an all-regret softmax. */
        if (adapter->regret == PE_REGRET_LEGACY_EXP)
        {
            for (uint16_t a = 0u; a < actions; ++a)
                if (finite_double(regrets[a]) && regrets[a] > maximum)
                    maximum = regrets[a];
            if (maximum > 0.0)
            {
                for (uint16_t a = 0u; a < actions; ++a)
                    if (finite_double(regrets[a]) && regrets[a] > 0.0)
                        total += exp(lambda * (regrets[a] - maximum));
                if (finite_double(total) && total > 0.0 &&
                    finite_double(regrets[action]) && regrets[action] > 0.0)
                    return exp(lambda * (regrets[action] - maximum)) / total;
                if (finite_double(total) && total > 0.0)
                    return 0.0;
            }

            return 1.0 / (double)actions;
        }

        for (uint16_t a = 0u; a < actions; ++a)
            if (finite_double(regrets[a]) && regrets[a] > maximum)
                maximum = regrets[a];
        for (uint16_t a = 0u; a < actions; ++a)
            if (finite_double(regrets[a]))
                total += exp(lambda * (regrets[a] - maximum));
        if (finite_double(total) && total > 0.0 &&
            finite_double(regrets[action]))
            return exp(lambda * (regrets[action] - maximum)) / total;
        return 1.0 / (double)actions;
    }

    for (uint16_t a = 0u; a < actions; ++a)
        if (finite_double(regrets[a]) && regrets[a] > 0.0)
            positive += regrets[a];
    if (positive <= 0.0) return 1.0 / (double)actions;
    return regrets[action] > 0.0 ? regrets[action] / positive : 0.0;
}

/* Solver measurements describe the accumulated average strategy. Traversal
   still uses sampled_action_probability (the current regret-matched policy),
   but an exploitability check must not certify that different policy. */
static double sampled_average_action_probability(const void *state,
                                                 uint64_t key,
                                                 uint16_t action,
                                                 void *user)
{
    pe_sampled_adapter_t *adapter = (pe_sampled_adapter_t *)user;
    uint16_t actions;
    pe_infoset_id_t id;
    uint16_t stored_actions = 0u;
    pe_combo_count_t combos = 0u;
    const double *average;
    size_t length = 0u;
    double total = 0.0;
    uint16_t candidate;

    if (!adapter || !adapter->base || !adapter->base->action_count)
        return NAN;
    actions = adapter->base->action_count(state, adapter->base->user);
    if (actions == 0u || action >= actions)
        return NAN;
    if (!adapter->storage || !adapter->storage->find ||
        !adapter->storage->shape || !adapter->storage->values_const)
        return 1.0 / (double)actions;

    id = adapter->storage->find(adapter->storage_self, key);
    if (id == PE_INFOSET_ID_INVALID)
        return 1.0 / (double)actions;
    if (adapter->storage->shape(adapter->storage_self, id, &stored_actions,
                                &combos, NULL) != 0 ||
        stored_actions != actions || combos != 1u)
        return NAN;
    average = adapter->storage->values_const(
        adapter->storage_self, id, PE_VALUES_AVERAGE, &length);
    if (!average || length < actions)
        return NAN;
    for (candidate = 0u; candidate < actions; ++candidate)
    {
        if (!finite_double(average[candidate]) || average[candidate] < 0.0)
            return NAN;
        total += average[candidate];
    }
    if (!finite_double(total) || total < 0.0)
        return NAN;
    return total > 0.0 ? average[action] / total
                       : 1.0 / (double)actions;
}

static double sampled_terminal_value(const void *state, int player, void *user)
{
    pe_sampled_adapter_t *adapter = (pe_sampled_adapter_t *)user;
    return adapter->base->terminal_value(state, player, adapter->base->user);
}

/* Issue #233: exact BR needs deterministic chance enumeration, forwarded to
   the game the caller injected. */
static uint32_t sampled_chance_outcome_count(const void *state, void *user)
{
    pe_sampled_adapter_t *adapter = (pe_sampled_adapter_t *)user;
    return adapter->base->chance_outcome_count(state, adapter->base->user);
}

/* Issue #271: fold one measurement's priority snapshot into a total. The
   layer's counters describe a single ordering, and this measurement runs one
   per player, so the caller adds them. */
static void pe_solver_priority_accumulate(pe_work_priority_stats_t *into,
                                          const pe_work_priority_stats_t *from)
{
    uint32_t b;

    into->items += from->items;
    into->coverage_promotions += from->coverage_promotions;
    into->aging_promotions += from->aging_promotions;
    into->unresolved += from->unresolved;
    into->score_sum += from->score_sum;
    into->score_count += from->score_count;
    into->delay_sum += from->delay_sum;
    for (b = 0u; b < PE_WORK_PRIORITY_MAX_BUCKETS; ++b)
    {
        into->bucket_depth[b] += from->bucket_depth[b];
        into->score_depth[b] += from->score_depth[b];
    }
}

static pe_solver_status_t pe_solver_sampled_measure_br(
    pe_solver_t *solver, const pe_external_game_t *sampled_game,
    uint64_t iteration, int *target_reached)
{
    pe_external_game_t measured_game;
    pe_external_br_config_t br_config = pe_external_br_config_default();
    double gaps[PE_SOLVER_MAX_PLAYERS] = {0.0};
    uint64_t sample_count = 0u;
    pe_br_sampling_stats_t br_totals;
    pe_work_priority_stats_t br_priority_totals;
    pe_work_priority_config_t br_priority;
    pe_br_mode_t measured_mode = PE_BR_SAMPLED;
    uint8_t player;
    int reached = 0;

    if (!solver || !sampled_game || !target_reached)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    measured_game = *sampled_game;
    measured_game.action_probability = sampled_average_action_probability;
    br_config.max_depth = 4096u;
    br_config.samples = solver->config.br_samples == 0u
        ? 256u
        : solver->config.br_samples;
    br_config.seed = solver->config.seed ^ iteration;
    /* Issue #233: the configured mode decides between a deterministic exact
       traversal and the sampled estimate. EXACT either measures or fails
       loudly; AUTO may fall back to sampled but then reports the sampled
       mode, so an exact claim is never made on sampled numbers. */
    br_config.mode = solver->config.br_mode;
    br_config.sampling = solver->config.br_sampling;
    /* Issue #271: the sampled BR's own work allocation. FIFO (the default)
       leaves the measurement exactly as it was. */
    br_config.priority = solver->config.br_priority;
    memset(&br_totals, 0, sizeof(br_totals));
    memset(&br_priority_totals, 0, sizeof(br_priority_totals));
    /* Issue #271: resolved here as well, so the telemetry below names the
       bucket count the layer actually used rather than the one asked for. */
    if (pe_work_priority_resolve(&br_config.priority, &br_priority) != 0)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    for (player = 0u; player < sampled_game->player_count; ++player)
    {
        pe_external_br_result_t br_result;
        if (pe_external_best_response(&measured_game, player,
                                      &br_config, &br_result) != 0)
            return PE_SOLVER_ERR_EXECUTION;
        /* Issue #257: the measurement's sampling totals, over the players. */
        br_totals.decisions += br_result.sampling.decisions;
        br_totals.samples += br_result.sampling.samples;
        br_totals.separated += br_result.sampling.separated;
        br_totals.tolerance_stops += br_result.sampling.tolerance_stops;
        br_totals.max_budget_hits += br_result.sampling.max_budget_hits;
        br_totals.single_action += br_result.sampling.single_action;
        br_totals.eliminated_actions += br_result.sampling.eliminated_actions;
        br_totals.terminal_evaluations += br_result.sampling.terminal_evaluations;
        br_totals.gap_sum += br_result.sampling.gap_sum;
        br_totals.gap_half_width_sum += br_result.sampling.gap_half_width_sum;
        br_totals.selection_value_sum += br_result.sampling.selection_value_sum;
        for (unsigned b = 0u; b < PE_BR_SAMPLING_HISTOGRAM; ++b)
            br_totals.histogram[b] += br_result.sampling.histogram[b];
        pe_solver_priority_accumulate(&br_priority_totals, &br_result.priority);
        gaps[player] = br_result.br_gap;
        /* Issue #234: keep the sampling metadata of the measurement. The
           policy value is re-evaluated once per player's BR, so its
           trajectories are counted each time. */
        sample_count += (uint64_t)br_result.policy_samples +
                        (uint64_t)br_result.br_samples;
        if (player == 0u)
            measured_mode = br_result.mode;
        else if (measured_mode != br_result.mode)
            measured_mode = PE_BR_SAMPLED;
    }
    if (pe_best_response_metrics_from_multiway(
            sampled_game->player_count, 1, gaps, 0.0, 0.0,
            solver->config.execution.big_blind, &solver->metrics) != PE_SOLVER_OK)
        return PE_SOLVER_ERR_EXECUTION;
    solver->metrics.br_mode = measured_mode;
    if (measured_mode == PE_BR_EXACT)
        solver->metrics.guarantee =
            sampled_game->player_count == 2u
                ? PE_GUARANTEE_NASH
                : PE_GUARANTEE_NO_REGRET_ONLY;
    else
        solver->metrics.guarantee = PE_GUARANTEE_EMPIRICAL;
    solver->metrics.sample_count = sample_count;
    solver->metrics.seed = br_config.seed;
    solver->metrics.measurement_iteration = iteration;
    /* standard_error / confidence_interval_95 stay 0: the sampled BR does
       not expose per-trajectory payoffs, so no honest interval can be
       derived here. Zero means "not computed", never "no error". */
    solver->metrics_available = 1;
    /* A zero target means "run to the iteration budget", not "disable
       telemetry".  Keep measuring and publishing the empirical BR at the
       configured interval; pe_solver_targets_reached only reports a stop
       when the caller selected at least one target. */
    if (pe_solver_targets_reached(solver, &solver->metrics, &reached) !=
        PE_SOLVER_OK)
        return PE_SOLVER_ERR_EXECUTION;
    *target_reached = reached;
    pe_telemetry_emitf(
        solver->deps.telemetry, PE_LOG_INFO, "solver", iteration,
        "progress iteration=%" PRIu64 " total=%" PRIu64
        " fraction=%.4f exploitability_mbb=%.6f target_mbb=%.6f"
        " br_mode=%s\n",
        iteration, solver->config.max_iterations,
        solver->config.max_iterations > 0u
            ? (double)iteration / (double)solver->config.max_iterations : 0.0,
        solver->metrics.exploitability_mbb_per_game,
        solver->config.target_exploitability_mbb,
        pe_br_mode_name(solver->metrics.br_mode));
    /* Issue #257: what the measurement cost, and with the confidence-guided
       evaluation, how it stopped. Sampled measurements only: the exact
       traversal reports none of this. */
    if (measured_mode == PE_BR_SAMPLED)
    {
        /* Issue #274: name the estimator that produced the number, so a
           reader can tell a bounded-bias measurement from the historical
           one-rollout maximum without knowing the configuration. */
        pe_telemetry_emitf(
            solver->deps.telemetry, PE_LOG_INFO, "solver", iteration,
            "br_sampling estimator=%s terminal_evaluations=%" PRIu64 "\n",
            pe_br_sampling_enabled(&br_config.sampling) ? "confidence-guided"
                                                       : "one-rollout",
            br_totals.terminal_evaluations);
        if (pe_br_sampling_enabled(&br_config.sampling) && br_totals.decisions)
        {
            double decisions = (double)br_totals.decisions;
            pe_telemetry_emitf(
                solver->deps.telemetry, PE_LOG_INFO, "solver", iteration,
                "br_decisions decisions=%" PRIu64 " samples=%" PRIu64
                " avg_samples=%.3f early_stop_pct=%.2f separated=%" PRIu64
                " tolerance_stops=%" PRIu64 " max_budget_hits=%" PRIu64
                " single_action=%" PRIu64
                " eliminated=%" PRIu64 " mean_gap=%.6g mean_gap_half_width=%.6g"
                " mean_selection_value=%.6g"
                " histogram=%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%" PRIu64
                ",%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%" PRIu64 "\n",
                br_totals.decisions, br_totals.samples,
                (double)br_totals.samples / decisions,
                100.0 * (double)(br_totals.decisions - br_totals.max_budget_hits) /
                    decisions,
                br_totals.separated, br_totals.tolerance_stops,
                br_totals.max_budget_hits, br_totals.single_action,
                br_totals.eliminated_actions,
                br_totals.gap_sum / decisions,
                br_totals.gap_half_width_sum / decisions,
                br_totals.selection_value_sum / decisions,
                br_totals.histogram[0], br_totals.histogram[1],
                br_totals.histogram[2], br_totals.histogram[3],
                br_totals.histogram[4], br_totals.histogram[5],
                br_totals.histogram[6], br_totals.histogram[7]);
        }
        /* Issue #271: the layer's own line, so a baseline measurement and a
           prioritised one can be compared field by field. 1024 bytes covers
           the worst case: a 255-byte head plus 32 buckets of 20 digits. */
        if (br_priority.policy != PE_WORK_SCHED_FIFO && br_priority_totals.items)
        {
            char line[1024];
            size_t needed = pe_work_priority_format_stats(
                &br_priority_totals, br_priority.buckets, line, sizeof(line));
            if (needed < sizeof(line))
                pe_telemetry_emitf(solver->deps.telemetry, PE_LOG_INFO,
                                   "solver", iteration, "%s\n", line);
        }
    }
    pe_telemetry_flush(solver->deps.telemetry);
    return PE_SOLVER_OK;
}

const char *pe_stop_cause_name(pe_stop_cause_t cause)
{
    switch (cause)
    {
    case PE_STOP_ITERATIONS:     return "max_iterations";
    case PE_STOP_TARGET:         return "target";
    case PE_STOP_REQUESTED:      return "stop_requested";
    case PE_STOP_PAUSED:         return "paused";
    case PE_STOP_MEMORY_BUDGET:  return "memory_budget";
    case PE_STOP_ERROR:          return "error";
    case PE_STOP_NONE:
    default:                     return "running";
    }
}

/* Bytes the solve is holding: the solver's own storage plus whatever the game
 * adapter has accumulated (Lane B records one description per infoset it has
 * ever visited, which on an uncapped run is the larger of the two). */
static uint64_t pe_solver_footprint_bytes(const pe_solver_t *solver)
{
    uint64_t total = 0u;
    if (!solver)
        return 0u;
    if (solver->storage && solver->storage->bytes && solver->storage_self)
        total += (uint64_t)solver->storage->bytes(solver->storage_self);
    if (solver->deps.external_game &&
        solver->deps.external_game->footprint_bytes)
    {
        uint64_t external = (uint64_t)solver->deps.external_game->footprint_bytes(
            solver->deps.external_game->user);
        /* Saturation prevents an overflowing adapter report from making a
           large solve appear to fit. UINT64_MAX is treated as exhausted. */
        if (external > UINT64_MAX - total)
            return UINT64_MAX;
        total += external;
    }
    return total;
}

static void pe_solver_sampled_emit_heartbeat(
    pe_solver_t *solver, uint64_t iteration)
{
    if (!solver)
        return;
    /* BR checks are deliberately less frequent than traversal updates: a
       desktop monitor must still show the iteration counter while a sampled
       BR measurement is being accumulated.  The last measured BR is kept
       until the next check and is never presented as a new measurement. */
    pe_telemetry_emitf(
        solver->deps.telemetry, PE_LOG_INFO, "solver", iteration,
        "progress iteration=%" PRIu64 " total=%" PRIu64
        " fraction=%.4f exploitability_mbb=%.6f target_mbb=%.6f"
        " br_mode=%s\n",
        iteration, solver->config.max_iterations,
        solver->config.max_iterations > 0u
            ? (double)iteration / (double)solver->config.max_iterations : 0.0,
        solver->metrics_available
            ? solver->metrics.exploitability_mbb_per_game : 0.0,
        solver->config.target_exploitability_mbb,
        solver->metrics_available
            ? pe_br_mode_name(solver->metrics.br_mode) : "unmeasured");
    pe_telemetry_flush(solver->deps.telemetry);
}

/* Lane B keeps the state space sampled instead of expanding every private
 * deal and every future board.  This is the execution path intended for wide
 * preflop ranges: the external game owns the deal/range sampler, while the
 * solver still owns iteration, storage and compute/update dispatch. */
static pe_solver_status_t pe_solver_run_sampled(pe_solver_t *solver,
                                                 const pe_execution_plan_t *plan)
{
    const pe_external_game_t *game = solver->deps.external_game;
    const pe_compute_ops_t *compute_ops;
    pe_compute_config_t compute_config;
    void *compute_self = NULL;
    pe_update_batch_t aggregated_batch = {0};
    pe_external_sampling_ctx_t external = {0};
    pe_outcome_sampling_ctx_t outcome = {0};
    pe_sampled_adapter_t adapter;
    pe_external_game_t sampled_game;
    uint64_t iteration;
    int use_outcome = plan->traversal == PE_TRAVERSAL_OUTCOME_SAMPLING;
    const int target_enabled = pe_solver_any_target(solver);
    int target_reached = 0;
    int rc;

    if (!game || !game->root ||
        (solver->config.max_iterations == 0u && !target_enabled) ||
        !game->is_terminal || !game->acting_player || !game->action_count ||
        !game->apply_action || !game->terminal_value ||
        ((game->sample_chance || game->sample_chance_with_user) &&
         !game->apply_chance && !game->sample_chance_child))
        return PE_SOLVER_ERR_NOT_IMPLEMENTED;
    /* Issue #271: the BR priority policy allocates each decision by its
       infoset's own previous measurement, so a game that cannot name its
       infosets cannot run it. Refused here, before the first iteration,
       rather than by the best response at the first measurement - but only
       where the sampled BR can run: EXACT never reaches it, and its exact
       evaluator treats a keyless game's nodes separately. AUTO may fall back
       to sampling, so it is refused too. */
    if (solver->config.br_mode != PE_BR_EXACT &&
        pe_br_sampling_enabled(&solver->config.br_sampling) &&
        solver->config.br_priority.policy != PE_WORK_SCHED_FIFO &&
        !game->infoset_key)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    compute_ops = solver->deps.compute;
    if (compute_ops == NULL)
    {
        switch (plan->stages.update)
        {
        case PE_COMPUTE_CPU_PAR:
            compute_ops = pe_compute_cpu_par_ops();
            break;
        case PE_COMPUTE_CPU_REF:
        case PE_COMPUTE_AUTO:
            compute_ops = pe_compute_cpu_ref_ops();
            break;
        case PE_COMPUTE_CUDA:
            compute_ops = pe_compute_cuda_ops();
            break;
        case PE_COMPUTE_OPENCL:
            compute_ops = pe_compute_opencl_ops();
            break;
        case PE_COMPUTE_HIP:
            compute_ops = pe_compute_hip_ops();
            break;
        case PE_COMPUTE_METAL:
            compute_ops = pe_compute_metal_ops();
            break;
        case PE_COMPUTE_COUNT:
        default:
            compute_ops = NULL;
            break;
        }
    }
    memset(&compute_config, 0, sizeof(compute_config));
    compute_config.cpu_threads = solver->config.execution.cpu_threads;
    compute_config.deterministic = solver->config.execution.deterministic;
    compute_config.simd_kernel = plan->simd_kernel;
    compute_config.sample_batch_size = solver->config.execution.sample_batch_size;
    compute_config.terminal_batch_size = solver->config.execution.terminal_batch_size;
    compute_config.update_batch_size = solver->config.execution.update_batch_size;
    compute_config.regret_mode = plan->regret;
    compute_config.policy_mode = plan->policy;
    compute_config.averaging_mode = plan->averaging;
    compute_config.dcfr_alpha = solver->config.algorithm.dcfr_alpha;
    compute_config.dcfr_beta = solver->config.algorithm.dcfr_beta;
    compute_config.dcfr_gamma = solver->config.algorithm.dcfr_gamma;
    compute_config.dcfr_schedule = solver->config.algorithm.dcfr_schedule;
    compute_config.dcfr_schedule_horizon =
        solver->config.algorithm.dcfr_schedule_horizon;
    compute_config.averaging_delay = solver->config.algorithm.averaging_delay;
    compute_config.exponential_lambda =
        solver->config.algorithm.exponential_lambda;
    compute_config.pcfr_schedule = plan->pcfr_schedule;
    compute_config.pcfr_schedule_horizon = plan->pcfr_schedule_horizon;
    compute_config.pdcfr_alpha = solver->config.algorithm.pdcfr_alpha;
    compute_config.pdcfr_gamma = solver->config.algorithm.pdcfr_gamma;
    compute_config.wop_warmup_iterations =
        solver->config.algorithm.wop_warmup_iterations;
    compute_config.vad_warmup_iterations =
        solver->config.algorithm.vad_warmup_iterations;
    compute_config.experimental_ablation = plan->experimental_ablation;
    compute_config.storage = solver->storage;
    compute_config.storage_self = solver->storage_self;
    if (pe_compute_kind_is_gpu(plan->stages.update) &&
        compute_config.terminal_batch_size == 0u)
        compute_config.terminal_batch_size = PE_SOLVER_DEFAULT_GPU_BATCH;
    if (!compute_ops || !compute_ops->create || !compute_ops->destroy ||
        !compute_ops->apply_update_batch ||
        compute_ops->create(&compute_self, &compute_config) != 0)
        return PE_SOLVER_ERR_EXECUTION;

    adapter.base = game;
    adapter.storage = solver->storage;
    adapter.storage_self = solver->storage_self;
    adapter.policy = plan->policy;
    adapter.regret = plan->regret;
    adapter.exponential_lambda = solver->config.algorithm.exponential_lambda;
    memset(&sampled_game, 0, sizeof(sampled_game));
    sampled_game.root = game->root;
    sampled_game.user = &adapter;
    sampled_game.player_count = game->player_count;
    sampled_game.is_terminal = sampled_is_terminal;
    sampled_game.acting_player = sampled_acting_player;
    sampled_game.action_count = sampled_action_count;
    sampled_game.infoset_key = game->infoset_key ? sampled_infoset_key : NULL;
    sampled_game.apply_action = sampled_apply_action;
    sampled_game.action_probability = sampled_action_probability;
    sampled_game.terminal_value = sampled_terminal_value;
    sampled_game.release_state = sampled_release_state;
    sampled_game.sample_chance = game->sample_chance;
    sampled_game.sample_chance_with_user = game->sample_chance_with_user
        ? sampled_chance_with_user : NULL;
    sampled_game.sample_chance_child = game->sample_chance_child
        ? sampled_chance_child : NULL;
    sampled_game.apply_chance = game->apply_chance ? sampled_apply_chance : NULL;
    sampled_game.street_of = sampled_street_of;
    sampled_game.chance_outcome_count = game->chance_outcome_count
        ? sampled_chance_outcome_count : NULL;

    if (use_outcome)
        rc = pe_outcome_sampling_ctx_init(
            &outcome, &sampled_game, solver->storage, solver->storage_self, 0,
            solver->config.algorithm.outcome_epsilon,
            solver->config.seed);
    else
        rc = pe_external_sampling_ctx_init(
            &external, &sampled_game, solver->storage, solver->storage_self, 0,
            solver->config.seed);
    if (rc != 0)
    {
        compute_ops->destroy(compute_self);
        return PE_SOLVER_ERR_EXECUTION;
    }
    /* ISS-232: the sampling policy is an external-sampling axis. The outcome
       sampler owns its whole trajectory, so a per-chance-node work table has
       no place to act there and the config is ignored for it. */
    if (!use_outcome)
    {
        pe_external_sampling_set_policy(
            &external, solver->config.algorithm.sampling_policy,
            solver->config.algorithm.street_replicates);
        /* Issue #256: validation already accepted these settings. */
        if (solver->config.algorithm.sampling_policy ==
                PE_SAMPLING_ADAPTIVE_VARIANCE &&
            pe_external_sampling_set_adaptive(
                &external, &solver->config.algorithm.adaptive) != 0)
        {
            pe_external_sampling_ctx_destroy(&external);
            compute_ops->destroy(compute_self);
            return PE_SOLVER_ERR_INVALID_CONFIG;
        }
        /* A checkpoint carried learned budgets: resume with them instead of
           re-running the pilot. */
        if (solver->config.algorithm.sampling_policy ==
                PE_SAMPLING_ADAPTIVE_VARIANCE &&
            solver->adaptive_state_valid)
            pe_external_sampling_set_adaptive_state(&external,
                                                    &solver->adaptive_state);
    }
    pe_solver_set_state(solver, PE_SOLVER_STATE_RUNNING);
    solver->stop_cause = PE_STOP_NONE;
    solver->memory_exhausted = 0;
    {
        uint64_t memory_max_delta = 0u;
        uint64_t heartbeat_interval = solver->config.exploitability_interval;
        if (heartbeat_interval == 0u)
            heartbeat_interval = 16u;
        else if (heartbeat_interval > 16u)
            heartbeat_interval /= 16u;
        if (heartbeat_interval == 0u)
            heartbeat_interval = 1u;
    for (iteration = pe_solver_iteration(solver) + 1u;
         (solver->config.max_iterations == 0u ||
          iteration <= solver->config.max_iterations) &&
         !target_reached && pe_solver_wait_until_running(solver);
         ++iteration)
    {
        int updating_player = (int)((iteration - 1u) % game->player_count);
        /* A sampled Lane B iteration may contain several independent
           trajectories.  Keep the traversal state local to the thread, merge
           its updates once, and cross the compute port once.  The old value
           (zero) deliberately means one trajectory, preserving the reference
           behaviour while making the configured batch size useful for wide
           preflop ranges. */
        size_t samples = solver->config.execution.sample_batch_size;
        pe_update_batch_t *sample_batches;
        pe_update_batch_source_t *sources;
        if (samples == 0u) samples = 1u;
        rc = 0;
        if (samples > SIZE_MAX / sizeof(*sample_batches) ||
            samples > SIZE_MAX / sizeof(*sources))
            rc = -1;
        sample_batches = NULL;
        sources = NULL;
        if (rc == 0)
        {
            sample_batches = (pe_update_batch_t *)calloc(
                samples, sizeof(*sample_batches));
            sources = (pe_update_batch_source_t *)calloc(
                samples, sizeof(*sources));
            if (sample_batches == NULL || sources == NULL)
            {
                free(sources);
                sources = NULL;
                pe_solver_destroy_batch_array(sample_batches, samples);
                sample_batches = NULL;
                rc = -1;
            }
        }
        pe_update_batch_clear(&aggregated_batch);
        if (rc != -1)
        {
            rc = 0;
            for (size_t sample_index = 0u; sample_index < samples;
                 ++sample_index)
            {
                if (use_outcome)
                {
                    outcome.updating_player = updating_player;
                    rc = pe_outcome_sampling_run(
                        &outcome, &sample_batches[sample_index]);
                }
                else
                {
                    external.updating_player = updating_player;
                    rc = pe_external_sampling_run(
                        &external, &sample_batches[sample_index]);
                }
                sources[sample_index].thread_index = sample_index;
                sources[sample_index].batch = &sample_batches[sample_index];
                if (rc != 0)
                    break;
            }
            if (rc == 0 && pe_update_batch_reduce(
                    sources, samples, &aggregated_batch) != 0)
                rc = -1;
        }
        if (rc == 0) {
            aggregated_batch.iteration = iteration;
            if (compute_ops->apply_update_batch(
                    compute_self, &aggregated_batch) != 0)
                rc = -1;
        }
        if (rc == 0)
        {
            pe_telemetry_counters_t counters = {0};
            counters.updates_emitted = (uint64_t)aggregated_batch.count;
            counters.updates_after_reduce = (uint64_t)aggregated_batch.count;
            counters.batch_peak_bytes =
                (uint64_t)aggregated_batch.count * sizeof(pe_update_t);
            counters.merge_comparisons = aggregated_batch.merge_comparisons;
            pe_telemetry_emit_counters(
                solver->deps.telemetry, PE_LOG_DEBUG, "compute", iteration,
                &counters, "sampled compute counters\n");
        }
        if (rc != 0)
        {
            /* A traversal that returns a non-finite value ends the run at an
               arbitrary iteration and used to look exactly like a manual
               stop.  Say so. */
            solver->stop_cause = PE_STOP_ERROR;
            pe_telemetry_emitf(
                solver->deps.telemetry, PE_LOG_WARN, "solver", iteration,
                "sampled traversal failed at iteration %" PRIu64
                "; the run ends here.\n", iteration);
            pe_telemetry_flush(solver->deps.telemetry);
            pe_solver_destroy_batch_array(sample_batches, samples);
            free(sources);
            pe_update_batch_destroy(&aggregated_batch);
            if (use_outcome) pe_outcome_sampling_ctx_destroy(&outcome);
            else pe_external_sampling_ctx_destroy(&external);
            compute_ops->destroy(compute_self);
            pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
            return PE_SOLVER_ERR_EXECUTION;
        }
        pe_solver_destroy_batch_array(sample_batches, samples);
        free(sources);
        if (!use_outcome && external.policy == PE_SAMPLING_ADAPTIVE_VARIANCE)
        {
            pe_external_sampling_get_adaptive_state(&external,
                                                    &solver->adaptive_state);
            solver->adaptive_state_valid = 1;
        }
        pe_solver_set_iteration(solver, iteration);
        pe_solver_drop_recomputable(solver);

        if (solver->config.exploitability_interval > 0u &&
            (iteration % solver->config.exploitability_interval == 0u ||
             iteration == solver->config.max_iterations))
        {
            if (pe_solver_sampled_measure_br(solver, &sampled_game,
                                             iteration, &target_reached) != PE_SOLVER_OK)
            {
                pe_update_batch_destroy(&aggregated_batch);
                if (use_outcome) pe_outcome_sampling_ctx_destroy(&outcome);
                else pe_external_sampling_ctx_destroy(&external);
                compute_ops->destroy(compute_self);
                pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
                return PE_SOLVER_ERR_EXECUTION;
            }
        }
        else if (iteration == 1u || iteration % heartbeat_interval == 0u ||
                 iteration == solver->config.max_iterations)
        {
            pe_solver_sampled_emit_heartbeat(solver, iteration);
        }

        /* A sampled run with no iteration cap ends only when the caller stops
           it -- or when the kernel does.  Every unseen board is a new infoset
           and a new description, so the footprint grows for as long as the
           run does, and a run left going overnight was killed outright with
           its whole solve lost.  Stopping on the budget instead ends the run
           the same way a manual stop does: the strategy, the report and the
           checkpoint all survive. */
        if (solver->config.execution.max_ram_bytes > 0u &&
            (iteration == 1u || iteration % heartbeat_interval == 0u))
        {
            uint64_t previous = solver->memory_bytes;
            solver->memory_bytes = pe_solver_footprint_bytes(solver);
            /* Anticipate one more step of growth.  The tables double when they
               rehash, so between two checks the footprint can jump by as much
               as it already holds: measuring 11.4 GB against an 11.4 GB budget
               and only then stopping had the run peak at 15.2 GB, which is the
               OOM the budget exists to prevent.  Trip when another step the
               size of the largest one so far would not fit. */
            if (solver->memory_bytes > previous)
            {
                uint64_t delta = solver->memory_bytes - previous;
                if (delta > memory_max_delta)
                    memory_max_delta = delta;
            }
            if (solver->memory_bytes == UINT64_MAX ||
                solver->memory_bytes > solver->config.execution.max_ram_bytes ||
                memory_max_delta > solver->config.execution.max_ram_bytes -
                                       solver->memory_bytes)
            {
                solver->memory_exhausted = 1;
                solver->stop_cause = PE_STOP_MEMORY_BUDGET;
                pe_telemetry_emitf(
                    solver->deps.telemetry, PE_LOG_WARN, "solver", iteration,
                    "memory budget reached: %.1f MB held, %.1f MB allowed"
                    " (largest step between checks %.1f MB, so the next one"
                    " would not fit); stopping at iteration %" PRIu64 " with"
                    " the solve intact.  Raise the budget, cap the iterations,"
                    " or use a coarser board abstraction.\n",
                    (double)solver->memory_bytes / (1024.0 * 1024.0),
                    (double)solver->config.execution.max_ram_bytes /
                        (1024.0 * 1024.0),
                    (double)memory_max_delta / (1024.0 * 1024.0),
                    iteration);
                pe_telemetry_flush(solver->deps.telemetry);
                pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
                break;
            }
        }
    }
    /* Name the reason before anything else can overwrite the state.  The loop
       condition folds three unrelated exits into one test, and reporting them
       all as "stopped" is what left a run that ended on its own with nothing
       to explain it. */
    if (solver->stop_cause == PE_STOP_NONE)
    {
        int state_now = pe_solver_state(solver);
        if (target_reached)
            solver->stop_cause = PE_STOP_TARGET;
        else if (solver->config.max_iterations > 0u &&
                 iteration > solver->config.max_iterations)
            solver->stop_cause = PE_STOP_ITERATIONS;
        else if (state_now == PE_SOLVER_STATE_PAUSED)
            solver->stop_cause = PE_STOP_PAUSED;
        else
            solver->stop_cause = PE_STOP_REQUESTED;
    }
    {
        uint64_t held = pe_solver_footprint_bytes(solver);
        uint64_t storage_bytes = 0u;
        solver->memory_bytes = held;
        if (solver->storage && solver->storage->bytes && solver->storage_self)
            storage_bytes = (uint64_t)solver->storage->bytes(solver->storage_self);
        pe_telemetry_emitf(
            solver->deps.telemetry, PE_LOG_INFO, "solver", iteration,
            "solve_loop_end cause=%s iteration=%" PRIu64 " memory_mb=%.1f"
            " storage_mb=%.1f adapter_mb=%.1f\n",
            pe_stop_cause_name(solver->stop_cause), iteration,
            (double)held / (1024.0 * 1024.0),
            (double)storage_bytes / (1024.0 * 1024.0),
            (double)(held - storage_bytes) / (1024.0 * 1024.0));
        pe_telemetry_flush(solver->deps.telemetry);
    }
    /* ISS-232: per-street traversal accounting. Visits, updates and chance
       draws accumulate in the external ctx; infoset counts and uniform-row
       counts come from one storage sweep, keyed on the street each infoset
       was resolved with. Emitted so a street-balanced run can be compared
       against standard under the same budget. */
    if (!use_outcome)
    {
        static const char *const street_names[PE_SAMPLING_STREET_COUNT] = {
            "preflop", "flop", "turn", "river"
        };
        size_t unique_infosets[PE_SAMPLING_STREET_COUNT] = {0};
        size_t uniform_rows[PE_SAMPLING_STREET_COUNT] = {0};
        if (solver->storage && solver->storage->count && solver->storage->shape &&
            solver->storage_self)
        {
            size_t infoset_count = solver->storage->count(solver->storage_self);
            for (size_t next_id = 0; next_id < infoset_count; ++next_id)
            {
                pe_infoset_id_t id = (pe_infoset_id_t)next_id;
                uint16_t actions = 0u;
                pe_combo_count_t combos = 0u;
                int8_t street = PE_STREET_UNKNOWN;
                const double *average;
                if (solver->storage->shape(solver->storage_self, id,
                                           &actions, &combos, &street) != 0)
                    continue;
                if (street < 0 || street >= PE_SAMPLING_STREET_COUNT)
                    continue;
                unique_infosets[street]++;
                if (!solver->storage->values_const || actions == 0u)
                    continue;
                average = solver->storage->values_const(
                    solver->storage_self, id, PE_VALUES_AVERAGE, NULL);
                if (!average)
                    continue;
                {
                    double total = 0.0;
                    int uniform = 1;
                    for (uint16_t a = 0u; a < actions; ++a)
                    {
                        if (!finite_double(average[a]))
                        {
                            uniform = 0;
                            break;
                        }
                        total += average[a];
                    }
                    /* An untouched average span (all zeros) is the unvisited
                       uniform start; a touched one counts as uniform only
                       when its normalised distribution is uniform. */
                    if (uniform && total > 0.0)
                    {
                        double target = 1.0 / (double)actions;
                        for (uint16_t a = 0u; a < actions; ++a)
                            if (fabs(average[a] / total - target) > 1e-6)
                            {
                                uniform = 0;
                                break;
                            }
                    }
                    if (uniform)
                        uniform_rows[street]++;
                }
            }
        }
        for (int street = 0; street < PE_SAMPLING_STREET_COUNT; ++street)
        {
            /* %zu is not portable across the supported printf targets
               (MinGW) — cast to uint64_t and use PRIu64, as elsewhere. */
            pe_telemetry_emitf(
                solver->deps.telemetry, PE_LOG_INFO, "solver", iteration,
                "street_stats street=%s policy=%s visits=%" PRIu64
                " updates=%" PRIu64
                " chance_samples=%" PRIu64 " unique_infosets=%" PRIu64
                " uniform_rows=%" PRIu64 "\n",
                street_names[street],
                pe_sampling_policy_name(external.policy),
                (uint64_t)external.visits_by_street[street],
                (uint64_t)external.updates_by_street[street],
                (uint64_t)external.chance_samples_by_street[street],
                (uint64_t)unique_infosets[street],
                (uint64_t)uniform_rows[street]);
        }
        /* Issue #256: the effective budget and early-resolution rate of each
           adaptive group, with the spread that drove it. */
        if (external.policy == PE_SAMPLING_ADAPTIVE_VARIANCE)
        {
            for (int group = 0; group < PE_ADAPTIVE_GROUP_COUNT; ++group)
            {
                const pe_adaptive_group_stats_t *g = &external.adaptive_stats[group];
                double variance, avg, std_error;
                if (g->estimates == 0u)
                    continue;
                variance = pe_pooled_variance_value(&g->within);
                avg = (double)g->samples / (double)g->estimates;
                std_error = avg > 0.0 ? sqrt(variance / avg) : 0.0;
                pe_telemetry_emitf(
                    solver->deps.telemetry, PE_LOG_INFO, "solver", iteration,
                    "adaptive_stats group=%s estimates=%" PRIu64
                    " samples=%" PRIu64 " avg_samples=%.3f min_hits=%" PRIu64
                    " max_hits=%" PRIu64 " resolved=%" PRIu64
                    " variance=%.6g std_error=%.6g half_width=%.6g\n",
                    pe_adaptive_group_name(group), g->estimates, g->samples,
                    avg, g->min_hits, g->max_hits, g->resolved, variance,
                    std_error, external.adaptive_z * std_error);
            }
        }
        pe_telemetry_emitf(
            solver->deps.telemetry, PE_LOG_INFO, "solver", iteration,
            "sampling_totals policy=%s terminal_evaluations=%" PRIu64 "\n",
            pe_sampling_policy_name(external.policy),
            external.total_terminal_nodes);
        pe_telemetry_flush(solver->deps.telemetry);
    }
    }
    if (pe_solver_state(solver) == PE_SOLVER_STATE_STOPPED ||
        pe_solver_state(solver) == PE_SOLVER_STATE_PAUSED)
    {
        if (compute_ops->sync && compute_ops->sync(compute_self) != 0)
        {
            pe_update_batch_destroy(&aggregated_batch);
            if (use_outcome) pe_outcome_sampling_ctx_destroy(&outcome);
            else pe_external_sampling_ctx_destroy(&external);
            compute_ops->destroy(compute_self);
            pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
            return PE_SOLVER_ERR_EXECUTION;
        }
        pe_update_batch_destroy(&aggregated_batch);
        if (use_outcome) pe_outcome_sampling_ctx_destroy(&outcome);
        else pe_external_sampling_ctx_destroy(&external);
        compute_ops->destroy(compute_self);
        return PE_SOLVER_OK;
    }
    if (compute_ops->sync && compute_ops->sync(compute_self) != 0)
    {
        pe_update_batch_destroy(&aggregated_batch);
        if (use_outcome) pe_outcome_sampling_ctx_destroy(&outcome);
        else pe_external_sampling_ctx_destroy(&external);
        compute_ops->destroy(compute_self);
        pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
        return PE_SOLVER_ERR_EXECUTION;
    }

    /* Lane B cannot enumerate every private deal, so its BR is explicitly an
       empirical measurement. It is still useful for a configured target and
       for reporting: the caller receives a sampled empirical gap rather
       than a false exact/Nash claim. */
    if (!solver->metrics_available)
    {
        if (pe_solver_sampled_measure_br(solver, &sampled_game,
                                         pe_solver_iteration(solver),
                                         &target_reached) != PE_SOLVER_OK)
        {
            pe_update_batch_destroy(&aggregated_batch);
            if (use_outcome) pe_outcome_sampling_ctx_destroy(&outcome);
            else pe_external_sampling_ctx_destroy(&external);
            compute_ops->destroy(compute_self);
            pe_solver_set_state(solver, PE_SOLVER_STATE_STOPPED);
            return PE_SOLVER_ERR_EXECUTION;
        }
    }
    pe_update_batch_destroy(&aggregated_batch);
    if (use_outcome) pe_outcome_sampling_ctx_destroy(&outcome);
    else pe_external_sampling_ctx_destroy(&external);
    compute_ops->destroy(compute_self);
    pe_solver_set_state(solver, PE_SOLVER_STATE_COMPLETED);
    return PE_SOLVER_OK;
}

/* ------------------------------------------------------------------ *
 * Execution
 * ------------------------------------------------------------------ */

pe_solver_status_t pe_solver_set_weighted_priors(pe_solver_t *solver, int enabled)
{
    pe_execution_plan_t plan;
    if (!solver) return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (enabled != 0 && enabled != 1) return PE_SOLVER_ERR_INVALID_CONFIG;
    if (enabled && (!solver->deps.vector_game || !solver->deps.vector_game->combo_prior ||
        pe_solver_plan(solver, &plan) != PE_SOLVER_OK ||
        plan.traversal != PE_TRAVERSAL_FULL_VECTOR))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    pthread_mutex_lock(&solver->lifecycle_lock);
    if (solver->state != PE_SOLVER_STATE_CREATED || solver->runner_active ||
        solver->checkpoint_loaded)
    {
        pthread_mutex_unlock(&solver->lifecycle_lock);
        return PE_SOLVER_ERR_INVALID_STATE;
    }
    solver->weighted_priors = enabled;
    pthread_mutex_unlock(&solver->lifecycle_lock);
    return PE_SOLVER_OK;
}

pe_solver_status_t pe_solver_run(pe_solver_t *solver)
{
    pe_solver_status_t validation;
    pe_solver_status_t status;
    pe_execution_plan_t plan;

    if (solver == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;

    /* Validation is deliberately pure, so CREATED is also the state after a
       successful pe_solver_validate() call.  A run is nevertheless a
       one-shot lifecycle transition: once dispatch was attempted, accepting
       another call would make a future backend allocate or append a second
       solve on the same instance without an explicit reset contract. */
    pthread_mutex_lock(&solver->lifecycle_lock);
    if (solver->state != PE_SOLVER_STATE_CREATED || solver->runner_active)
    {
        pthread_mutex_unlock(&solver->lifecycle_lock);
        return PE_SOLVER_ERR_INVALID_STATE;
    }
    solver->runner_active = 1;
    pthread_mutex_unlock(&solver->lifecycle_lock);

    /* Do not dispatch an execution backend for a plan that cannot be
       honoured. Once a real backend is installed, this preflight remains the
       first gate and the NOT_IMPLEMENTED result below is replaced by the
       iteration driver. */
    validation = pe_solver_validate(solver, NULL);
    if (validation != PE_SOLVER_OK)
    {
        status = validation;
        goto run_finished;
    }
    pe_solver_set_state(solver, PE_SOLVER_STATE_VALIDATED);
    if (!solver->checkpoint_loaded)
        pe_solver_set_iteration(solver, 0u);

    if (pe_solver_plan(solver, &plan) != PE_SOLVER_OK)
    {
        status = PE_SOLVER_ERR_INVALID_CONFIG;
        goto run_finished;
    }
    if (plan.traversal == PE_TRAVERSAL_EXTERNAL_SAMPLING ||
        plan.traversal == PE_TRAVERSAL_OUTCOME_SAMPLING)
        status = pe_solver_run_sampled(solver, &plan);
    else
        status = pe_solver_run_vector(solver, &plan);

run_finished:
    pthread_mutex_lock(&solver->lifecycle_lock);
    solver->runner_active = 0;
    pthread_cond_broadcast(&solver->lifecycle_cond);
    pthread_mutex_unlock(&solver->lifecycle_lock);
    return status;
}

pe_solver_status_t pe_solver_pause(pe_solver_t *solver)
{
    int status = PE_SOLVER_OK;
    if (solver == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    pthread_mutex_lock(&solver->lifecycle_lock);
    if (solver->state == PE_SOLVER_STATE_PAUSED)
        status = PE_SOLVER_OK;
    else if (solver->state == PE_SOLVER_STATE_RUNNING)
    {
        solver->pause_acknowledged = 0;
        solver->state = PE_SOLVER_STATE_PAUSED;
        /* Do not let a checkpoint observe storage halfway through an
           iteration. The run loop acknowledges only after its current
           iteration has reached wait_until_running(). */
        while (solver->runner_active && solver->state == PE_SOLVER_STATE_PAUSED &&
               !solver->pause_acknowledged)
            pthread_cond_wait(&solver->lifecycle_cond, &solver->lifecycle_lock);
    }
    else
        status = PE_SOLVER_ERR_INVALID_STATE;
    pthread_cond_broadcast(&solver->lifecycle_cond);
    pthread_mutex_unlock(&solver->lifecycle_lock);
    return (pe_solver_status_t)status;
}

pe_solver_status_t pe_solver_resume(pe_solver_t *solver)
{
    int status = PE_SOLVER_OK;
    if (solver == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    pthread_mutex_lock(&solver->lifecycle_lock);
    if (solver->state == PE_SOLVER_STATE_RUNNING)
        status = PE_SOLVER_OK;
    else if (solver->state == PE_SOLVER_STATE_PAUSED)
    {
        solver->pause_acknowledged = 0;
        solver->state = PE_SOLVER_STATE_RUNNING;
    }
    else
        status = PE_SOLVER_ERR_INVALID_STATE;
    pthread_cond_broadcast(&solver->lifecycle_cond);
    pthread_mutex_unlock(&solver->lifecycle_lock);
    return (pe_solver_status_t)status;
}

pe_solver_status_t pe_solver_stop(pe_solver_t *solver)
{
    int status = PE_SOLVER_OK;
    if (solver == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    pthread_mutex_lock(&solver->lifecycle_lock);
    if (solver->state == PE_SOLVER_STATE_STOPPED)
        status = PE_SOLVER_OK;
    else if (solver->state == PE_SOLVER_STATE_RUNNING ||
             solver->state == PE_SOLVER_STATE_PAUSED)
        solver->state = PE_SOLVER_STATE_STOPPED;
    else
        status = PE_SOLVER_ERR_INVALID_STATE;
    pthread_cond_broadcast(&solver->lifecycle_cond);
    pthread_mutex_unlock(&solver->lifecycle_lock);
    return (pe_solver_status_t)status;
}

pe_solver_status_t pe_solver_progress(const pe_solver_t *solver,
                               pe_progress_t *out)
{
    if (solver == NULL || out == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    pthread_mutex_lock(pe_solver_lifecycle_lock(solver));
    if (solver->state == PE_SOLVER_STATE_CREATED)
    {
        pthread_mutex_unlock(pe_solver_lifecycle_lock(solver));
        return PE_SOLVER_ERR_INVALID_STATE;
    }
    memset(out, 0, sizeof(*out));
    out->iteration = solver->iteration;
    out->total_iterations = solver->config.max_iterations;
    if (out->total_iterations > 0u)
        out->fraction = (double)out->iteration /
                        (double)out->total_iterations;
    out->running = solver->state == PE_SOLVER_STATE_RUNNING;
    out->paused = solver->state == PE_SOLVER_STATE_PAUSED;
    out->complete = solver->state == PE_SOLVER_STATE_COMPLETED;
    out->memory_bytes = solver->memory_bytes;
    out->memory_exhausted = solver->memory_exhausted;
    out->stop_cause = solver->stop_cause;
    pthread_mutex_unlock(pe_solver_lifecycle_lock(solver));
    return PE_SOLVER_OK;
}

/* ------------------------------------------------------------------ *
 * Results
 * ------------------------------------------------------------------ */

static pe_solver_status_t pe_solver_strategy_read(
    const pe_solver_t *solver, const pe_strategy_query_t *query,
    pe_strategy_view_t *out, int collect_presence,
    uint8_t *combo_presence, size_t combo_presence_capacity)
{
    if (solver == NULL || query == NULL || out == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (!pe_solver_average_valid(solver))
        return PE_SOLVER_ERR_INVALID_STATE;
    /* The average strategy is meaningful once iterations have run, not
     * only on clean completion: graceful stops (STOPPED) and pauses
     * (PAUSED) must be reportable — otherwise every interrupted run
     * prints an empty HAND TABLE (Studio "no results after Stop").
     * RUNNING stays rejected: storage may be mid-update.  Mirrors the
     * pe_solver_save state guard. */
    {
        int state = pe_solver_state(solver);
        if (state != PE_SOLVER_STATE_COMPLETED &&
            state != PE_SOLVER_STATE_PAUSED &&
            !(state == PE_SOLVER_STATE_STOPPED && solver->pause_acknowledged))
            return PE_SOLVER_ERR_INVALID_STATE;
    }
    if (solver->storage == NULL || solver->storage->shape == NULL ||
        solver->storage->values_const == NULL ||
        !pe_storage_serves(solver->storage, PE_VALUES_AVERAGE) ||
        solver->strategy_cache == NULL || solver->strategy_cache->values == NULL)
        return PE_SOLVER_ERR_EXECUTION;

    memset(out, 0, sizeof(*out));
    if (solver->storage->shape(solver->storage_self, query->infoset,
                               &out->action_count, &out->combo_count,
                               NULL) != 0)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    const double *average = solver->storage->values_const(
        solver->storage_self, query->infoset, PE_VALUES_AVERAGE, &out->count);
    const double *partial = NULL;
    uint8_t flags = 0u;
    if (average == NULL)
        return PE_SOLVER_ERR_INVALID_STATE;
    if (solver->storage->get_flags && solver->storage->get_flags(
            solver->storage_self, query->infoset, &flags))
        return PE_SOLVER_ERR_EXECUTION;
    if (flags & PE_INFOSET_PARTIAL_LOCKED)
    {
        size_t length = 0u;
        if (!solver->storage->values_const || !pe_storage_serves(solver->storage, PE_VALUES_LOCKED) ||
            !(partial = solver->storage->values_const(solver->storage_self, query->infoset,
                                                      PE_VALUES_LOCKED, &length)) ||
            length != (size_t)out->action_count * out->combo_count)
            return PE_SOLVER_ERR_EXECUTION;
    }
    if (collect_presence &&
        (combo_presence == NULL ||
         combo_presence_capacity < (size_t)out->combo_count))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    /* The cache is sized from the problem hint (expected actions x combos),
       and an infoset may be wider than the hint: grow it rather than refuse
       the query. The cache is the solver's scratch, not its state. */
    if (out->count > solver->strategy_cache->capacity)
    {
        double *grown = (double *)realloc(solver->strategy_cache->values,
                                          out->count * sizeof(double));
        if (grown == NULL)
            return PE_SOLVER_ERR_OUT_OF_MEMORY;
        solver->strategy_cache->values = grown;
        solver->strategy_cache->capacity = out->count;
    }
    for (pe_combo_id_t combo = 0u; combo < out->combo_count; ++combo)
    {
        double total = 0.0;
        if (partial && partial[combo] >= 0.0)
        {
            for (uint16_t action = 0u; action < out->action_count; ++action)
            {
                size_t slot = pe_storage_slot_at(out->combo_count, action, combo);
                double p = partial[slot];
                if (!finite_double(p) || p < 0.0 || p > 1.0)
                    return PE_SOLVER_ERR_EXECUTION;
                total += p;
            }
            if (fabs(total - 1.0) > 1e-9) return PE_SOLVER_ERR_EXECUTION;
            if (collect_presence) combo_presence[combo] = 1u;
            for (uint16_t action = 0u; action < out->action_count; ++action)
            {
                size_t slot = pe_storage_slot_at(out->combo_count, action, combo);
                solver->strategy_cache->values[slot] = partial[slot] / total;
            }
            continue;
        }
        for (uint16_t action = 0u; action < out->action_count; ++action)
        {
            size_t slot = pe_storage_slot_at(out->combo_count, action, combo);
            if (!finite_double(average[slot]) || average[slot] < 0.0)
                return PE_SOLVER_ERR_EXECUTION;
            total += average[slot];
        }
        if (collect_presence)
            combo_presence[combo] = total > 0.0 ? 1u : 0u;
        for (uint16_t action = 0u; action < out->action_count; ++action)
        {
            size_t slot = pe_storage_slot_at(out->combo_count, action, combo);
            solver->strategy_cache->values[slot] = total > 0.0
                ? average[slot] / total
                : 1.0 / (double)out->action_count;
        }
    }
    out->values = solver->strategy_cache->values;
    return PE_SOLVER_OK;
}

pe_solver_status_t pe_solver_strategy(const pe_solver_t *solver,
                               const pe_strategy_query_t *query,
                               pe_strategy_view_t *out)
{
    return pe_solver_strategy_read(solver, query, out, 0, NULL, 0u);
}

pe_solver_status_t pe_solver_strategy_with_presence(
    const pe_solver_t *solver, const pe_strategy_query_t *query,
    pe_strategy_view_t *out, uint8_t *combo_present,
    size_t combo_present_capacity)
{
    if (out == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    return pe_solver_strategy_read(solver, query, out, 1, combo_present,
                                   combo_present_capacity);
}

int pe_solver_average_valid(const pe_solver_t *solver)
{
    pe_execution_plan_t plan;
    int valid;
    if (solver == NULL)
        return 0;
    if (pe_solver_resolve_plan(solver, &plan, NULL) == PE_VALID_ERROR)
        return 0;
    pthread_mutex_lock(pe_solver_lifecycle_lock(solver));
    if (plan.experimental_ablation == PE_EXPERIMENTAL_ABLATION_NO_WARMUP)
        valid = solver->iteration > 0u;
    else if (plan.regret == PE_REGRET_VAD)
        valid = solver->iteration > plan.vad_warmup_iterations;
    else if (plan.regret == PE_REGRET_WOP)
        valid = solver->iteration > plan.wop_warmup_iterations;
    else
        valid = solver->iteration > 0u;
    pthread_mutex_unlock(pe_solver_lifecycle_lock(solver));
    return valid;
}

size_t pe_solver_strategy_count(const pe_solver_t *solver)
{
    if (solver == NULL || solver->storage == NULL ||
        solver->storage->count == NULL)
        return 0u;
    return solver->storage->count(solver->storage_self);
}

pe_solver_status_t pe_solver_strategy_key_at(const pe_solver_t *solver,
                                             uint32_t infoset,
                                             uint64_t *out_key)
{
    if (solver == NULL || out_key == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (solver->storage == NULL || solver->storage->key_at == NULL)
        return PE_SOLVER_ERR_EXECUTION;
    if (solver->storage->key_at(solver->storage_self, infoset, out_key) != 0)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    return PE_SOLVER_OK;
}

pe_solver_status_t pe_solver_metrics(const pe_solver_t *solver,
                              pe_metrics_t *out)
{
    if (solver == NULL || out == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    *out = solver->metrics;
    out->full_vector_update_passes = solver->full_vector_update_passes;
    out->full_vector_update_passes_available =
        solver->full_vector_update_passes_available;

    /* Issue #235 (phase 1): measured at query time so the breakdown always
     * reflects the storage as it stands, not a snapshot taken when the solve
     * last touched the metrics. adapter_bytes derives from the same footprint
     * the memory budget enforces, minus what the storage self-reports through
     * its bytes() op. The subtraction uses bytes() even when the port does
     * not implement the detailed breakdown (custom ports, the legacy hash
     * storage): attribution stops there, but the storage footprint is still
     * the storage's, never the game adapter's. The fallback covers an adapter
     * with neither op, where the footprint still counts the storage but no
     * self-report exists to subtract. */
    if (solver->storage && solver->storage->memory_report &&
        solver->storage->memory_report(solver->storage_self,
                                       &out->storage_memory) != 0)
        out->storage_memory.total_infosets = 0;
    {
        uint64_t footprint = pe_solver_footprint_bytes(solver);
        uint64_t storage_bytes = 0u;

        if (solver->storage && solver->storage->bytes)
            storage_bytes = (uint64_t)solver->storage->bytes(solver->storage_self);
        if (storage_bytes == 0u)
            storage_bytes = (uint64_t)out->storage_memory.storage_bytes;
        out->adapter_bytes =
            footprint > storage_bytes ? footprint - storage_bytes : 0u;
    }

    /* Issue #235 (phase 6): the tier that actually ran and what the drop
     * passes reported. A port that does not implement drop_recomputable
     * honours nothing, so these stay zero — the tier stays visible on the
     * metrics either way. */
    out->storage_memory_policy = solver->config.execution.storage_policy;
    out->recompute_calls = out->storage_memory.remat_calls;
    out->recompute_time_ms = out->storage_memory.remat_time_ms;
    out->bytes_saved_vs_full = out->storage_memory.evicted_bytes;
    out->average_policy_valid = pe_solver_average_valid(solver);

    /* Issue #249: everything above is read from the live storage and the
     * resolved config, so it is complete the moment a solver exists; only the
     * convergence block needs a finished best-response measurement. Reporting
     * the missing measurement *after* filling the rest is what keeps a run
     * that stopped early -- on the memory budget, or on a caller stop -- from
     * publishing a zeroed struct that reads as a measured zero. The status
     * keeps its meaning: PE_SOLVER_ERR_INVALID_STATE says the convergence
     * fields were never measured, never that the whole report is unusable. */
    if (!solver->metrics_available)
        return PE_SOLVER_ERR_INVALID_STATE;
    return PE_SOLVER_OK;
}

pe_solver_status_t pe_solver_adaptive_usage(
    const pe_solver_t *solver, pe_storage_adaptive_usage_t *out)
{
    if (!solver || !out)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (solver->storage != pe_storage_ram_ops())
        return PE_SOLVER_ERR_NOT_IMPLEMENTED;
    return pe_storage_adaptive_usage((const pe_storage_t *)solver->storage_self, out) == 0
        ? PE_SOLVER_OK : PE_SOLVER_ERR_INVALID_CONFIG;
}

/* Issue #235 (phase 6): drop the derived decoded state a solver pass just
 * applied, at the one point that guarantees no caller anywhere holds a span
 * pointer: the iteration boundary, between the batch apply and the next
 * traversal. The tier decides the street pressure; a port without the drop
 * op (or F64, which has no derived layer) honours nothing. Checkpoints can
 * only observe the storage at this boundary, never mid-iteration. */
static void pe_solver_drop_recomputable(const pe_solver_t *solver)
{
    int pressure_street;

    if (solver == NULL || solver->storage == NULL || solver->storage_self == NULL ||
        solver->storage->drop_recomputable == NULL)
        return;
    pressure_street = pe_storage_policy_pressure_street(
        solver->config.execution.storage_policy);
    if (pressure_street >= PE_POLICY_STREET_COUNT)
        return; /* PE_STORAGE_FULL: nothing is ever deep enough */
    (void)solver->storage->drop_recomputable(solver->storage_self,
                                             pressure_street);
}

/* ------------------------------------------------------------------ *
 * Persistence
 * ------------------------------------------------------------------ */

pe_solver_status_t pe_solver_save(const pe_solver_t *solver,
                           const pe_persist_target_t *target)
{
    if (solver == NULL || target == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (solver->deps.persist == NULL || solver->deps.persist->save == NULL)
        return PE_SOLVER_ERR_EXECUTION;
    {
        int state = pe_solver_state(solver);
        if (state != PE_SOLVER_STATE_COMPLETED &&
            state != PE_SOLVER_STATE_PAUSED &&
            state != PE_SOLVER_STATE_STOPPED)
            return PE_SOLVER_ERR_INVALID_STATE;
    }
    {
        /* Issue #256: carry the adaptive policy's learned state. */
        pe_persist_target_t with_state = *target;
        unsigned char state_bytes[PE_ADAPTIVE_STATE_BYTES];
        with_state.weighted_priors = solver->weighted_priors ? 1u : 0u;
        if (solver->adaptive_state_valid &&
            solver->config.algorithm.sampling_policy ==
                PE_SAMPLING_ADAPTIVE_VARIANCE)
        {
            with_state.sampler_state_size = pe_adaptive_state_serialize(
                &solver->adaptive_state, state_bytes, sizeof(state_bytes));
            with_state.sampler_state =
                with_state.sampler_state_size ? state_bytes : NULL;
        }
        return solver->deps.persist->save(NULL, &with_state, &solver->config,
                                          solver->storage, solver->storage_self,
                                          pe_solver_iteration(solver)) == 0
            ? PE_SOLVER_OK : PE_SOLVER_ERR_EXECUTION;
    }
}

pe_solver_status_t pe_solver_load(pe_solver_t *solver,
                           const pe_persist_source_t *source)
{
    if (solver == NULL || source == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (solver->deps.persist == NULL || solver->deps.persist->load == NULL)
        return PE_SOLVER_ERR_EXECUTION;
    {
        int state = pe_solver_state(solver);
        if (state != PE_SOLVER_STATE_CREATED &&
            state != PE_SOLVER_STATE_VALIDATED)
            return PE_SOLVER_ERR_INVALID_STATE;
    }
    {
        uint64_t loaded_iteration = 0u;
        /* Issue #256: collect the sampler state, if the checkpoint has one. */
        pe_persist_source_t with_state = *source;
        unsigned char state_bytes[PE_ADAPTIVE_STATE_BYTES];
        size_t state_size = 0u;
        with_state.weighted_priors = solver->weighted_priors ? 1u : 0u;
        with_state.sampler_state = state_bytes;
        with_state.sampler_state_capacity = sizeof(state_bytes);
        with_state.sampler_state_size = &state_size;
    if (solver->deps.persist->load(NULL, &with_state, &solver->config,
                                   solver->storage, solver->storage_self,
                                   &loaded_iteration) != 0)
        return PE_SOLVER_ERR_EXECUTION;
    solver->adaptive_state_valid =
        state_size != 0u &&
        solver->config.algorithm.sampling_policy ==
            PE_SAMPLING_ADAPTIVE_VARIANCE &&
        pe_adaptive_state_deserialize(&solver->adaptive_state, state_bytes,
                                      state_size) == 0;
    pe_solver_set_iteration(solver, loaded_iteration);
    pe_solver_set_state(solver, PE_SOLVER_STATE_CREATED);
    solver->checkpoint_loaded = 1;
    }
    return PE_SOLVER_OK;
}
