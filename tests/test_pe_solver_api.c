/* API-01: public lifecycle state and invalid-state contracts. */

#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_storage.h>
#include <poker_eval/solver/pe_traversal.h>

#include <math.h>
#include <stdio.h>
#include <string.h>

static int failures;

static int terminal_root(const void *state, void *user)
{
    return state == user;
}

static int acting_root(const void *state, void *user)
{
    (void)state;
    (void)user;
    return 0;
}

static uint16_t actions_root(const void *state, void *user)
{
    (void)state;
    (void)user;
    return 0;
}

static const void *apply_root(const void *state, uint16_t action, void *user)
{
    (void)state;
    (void)action;
    (void)user;
    return NULL;
}

static int terminal_one_step(const void *state, void *user)
{
    return state != user;
}

static uint16_t actions_one_step(const void *state, void *user)
{
    return state == user ? 2u : 0u;
}

static uint64_t key_one_step(const void *state, void *user)
{
    (void)state;
    (void)user;
    return 0x1234u;
}

static const void *apply_one_step(const void *state, uint16_t action, void *user)
{
    return state == user
        ? (const void *)((const char *)user + 1 + action)
        : NULL;
}

static int values_one_step(const void *state, const pe_reach_vec_t *reach,
                           pe_value_vec_t *out_values, uint8_t players,
                           void *user)
{
    size_t combo;
    double value;
    (void)reach;
    (void)user;
    if (!state || !out_values || players != 2u)
        return -1;
    value = state == (const void *)((const char *)user + 1) ? 0.0 : 1.0;
    for (combo = 0u; combo < out_values[0].n; ++combo)
    {
        out_values[0].v[combo] = value;
        out_values[1].v[combo] = -value;
    }
    return 0;
}

typedef struct {
    char chance_root;
    char decision_states[2];
    char terminal_states[2][2];
} chance_oracle_fixture_t;

static int chance_oracle_is_chance(const void *state, void *user)
{
    const chance_oracle_fixture_t *fixture =
        (const chance_oracle_fixture_t *)user;
    return fixture != NULL && state == &fixture->chance_root;
}

static uint16_t chance_oracle_outcome_count(const void *state, void *user)
{
    const chance_oracle_fixture_t *fixture =
        (const chance_oracle_fixture_t *)user;
    return fixture != NULL && state == &fixture->chance_root ? 2u : 0u;
}

static double chance_oracle_outcome_weight(const void *state,
                                           uint16_t outcome, void *user)
{
    const chance_oracle_fixture_t *fixture =
        (const chance_oracle_fixture_t *)user;
    if (fixture == NULL || state != &fixture->chance_root || outcome >= 2u)
        return 0.0;
    return outcome == 0u ? 0.25 : 0.75;
}

static const void *chance_oracle_apply_chance(const void *state,
                                              int outcome, void *user)
{
    const chance_oracle_fixture_t *fixture =
        (const chance_oracle_fixture_t *)user;
    if (fixture == NULL || state != &fixture->chance_root ||
        outcome < 0 || outcome >= 2)
        return NULL;
    return &fixture->decision_states[outcome];
}

static int chance_oracle_is_terminal(const void *state, void *user)
{
    const chance_oracle_fixture_t *fixture =
        (const chance_oracle_fixture_t *)user;
    size_t outcome;
    size_t action;
    if (fixture == NULL)
        return 0;
    for (outcome = 0u; outcome < 2u; ++outcome)
        for (action = 0u; action < 2u; ++action)
            if (state == &fixture->terminal_states[outcome][action])
                return 1;
    return 0;
}

static int chance_oracle_acting_player(const void *state, void *user)
{
    const chance_oracle_fixture_t *fixture =
        (const chance_oracle_fixture_t *)user;
    size_t outcome;
    if (fixture == NULL)
        return -1;
    for (outcome = 0u; outcome < 2u; ++outcome)
        if (state == &fixture->decision_states[outcome])
            return 0;
    return -1;
}

static uint16_t chance_oracle_action_count(const void *state, void *user)
{
    return chance_oracle_acting_player(state, user) == 0 ? 2u : 0u;
}

static uint64_t chance_oracle_infoset_key(const void *state, void *user)
{
    return chance_oracle_acting_player(state, user) == 0 ? 0x345u : 0u;
}

static const void *chance_oracle_apply_action(const void *state,
                                              uint16_t action, void *user)
{
    const chance_oracle_fixture_t *fixture =
        (const chance_oracle_fixture_t *)user;
    size_t outcome;
    if (fixture == NULL || action >= 2u)
        return NULL;
    for (outcome = 0u; outcome < 2u; ++outcome)
        if (state == &fixture->decision_states[outcome])
            return &fixture->terminal_states[outcome][action];
    return NULL;
}

static int chance_oracle_terminal_values(const void *state,
                                         const pe_reach_vec_t *reach,
                                         pe_value_vec_t *out_values,
                                         uint8_t players, void *user)
{
    const chance_oracle_fixture_t *fixture =
        (const chance_oracle_fixture_t *)user;
    static const double payoffs[2][2] = {{0.0, 0.8}, {0.0, 0.4}};
    size_t outcome;
    size_t action;
    size_t combo;
    (void)reach;
    if (fixture == NULL || out_values == NULL || players != 2u ||
        out_values[0].n != out_values[1].n)
        return -1;
    for (outcome = 0u; outcome < 2u; ++outcome)
        for (action = 0u; action < 2u; ++action)
            if (state == &fixture->terminal_states[outcome][action])
            {
                for (combo = 0u; combo < out_values[0].n; ++combo)
                {
                    out_values[0].v[combo] = payoffs[outcome][action];
                    out_values[1].v[combo] = -payoffs[outcome][action];
                }
                return 0;
            }
    return -1;
}

/* Issue #249: the heartbeat publishes 0.0 while nothing has been measured.
 * What keeps that placeholder from reading as a converged zero is the
 * statement it carries with it, so pin the statement: every heartbeat taken
 * before a measurement must say `br_mode=unmeasured`, and none may omit it. */
typedef struct {
    int heartbeats;
    int stated_unmeasured;
    int missing_statement;
} heartbeat_capture_t;

static void heartbeat_cb(const pe_telemetry_event_t *event, void *user)
{
    heartbeat_capture_t *capture = (heartbeat_capture_t *)user;
    const char *line;
    if (capture == NULL || event == NULL || event->message == NULL)
        return;
    line = event->message;
    if (strstr(line, "progress iteration=") == NULL)
        return;
    capture->heartbeats++;
    if (strstr(line, " br_mode=unmeasured") != NULL)
        capture->stated_unmeasured++;
    else if (strstr(line, " br_mode=") == NULL)
        capture->missing_statement++;
}

#define CHECK(condition, ...)                                      \
    do                                                             \
    {                                                              \
        if (!(condition))                                          \
        {                                                          \
            fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__); \
            fprintf(stderr, __VA_ARGS__);                          \
            fputc('\n', stderr);                                   \
            failures++;                                             \
        }                                                          \
    } while (0)

int main(void)
{
    pe_solver_config_t config = pe_solver_config_default();
    pe_solver_t *solver;
    pe_progress_t progress;
    pe_metrics_t metrics;
    pe_strategy_query_t query = {0u};
    pe_strategy_view_t view;
    uint64_t caps = 0u;

    config.problem.expected_infosets = 100u;
    config.problem.expected_actions = 2u;
    config.problem.expected_combos = 1u;
    solver = pe_solver_create(&config, NULL);
    CHECK(solver != NULL, "solver creation failed");
    if (solver == NULL)
        return 1;

    CHECK(pe_solver_progress(solver, &progress) == PE_SOLVER_ERR_INVALID_STATE,
          "progress before validation should be an invalid state");
    CHECK(pe_solver_pause(solver) == PE_SOLVER_ERR_INVALID_STATE,
          "pause before run should be an invalid state");
    CHECK(pe_solver_resume(solver) == PE_SOLVER_ERR_INVALID_STATE,
          "resume before pause should be an invalid state");
    CHECK(pe_solver_stop(solver) == PE_SOLVER_ERR_INVALID_STATE,
          "stop before run should be an invalid state");
    CHECK(pe_solver_strategy(solver, &query, &view) == PE_SOLVER_ERR_INVALID_STATE,
          "strategy before run should be an invalid state");
    CHECK(pe_solver_metrics(solver, &metrics) == PE_SOLVER_ERR_INVALID_STATE,
          "metrics before run should be an invalid state");
    CHECK(pe_solver_validate(solver, NULL) == PE_SOLVER_OK,
          "validation failed");
    CHECK(pe_solver_capabilities(solver, &caps) == PE_SOLVER_OK && caps != 0u,
          "capability query failed after validation");
    CHECK(pe_solver_get_storage(solver) != NULL &&
              strcmp(pe_solver_get_storage(solver)->name, "ram") == 0,
          "solver should resolve the default RAM storage adapter");
    CHECK(pe_solver_plan(solver, NULL) == PE_SOLVER_ERR_NULL_ARGUMENT,
          "plan must reject a NULL output");
    CHECK(pe_solver_run(solver) == PE_SOLVER_ERR_NOT_IMPLEMENTED,
          "valid run should remain explicit until the driver is wired");
    CHECK(pe_solver_progress(solver, &progress) == PE_SOLVER_OK &&
              !progress.running && !progress.complete &&
              progress.iteration == 0u && progress.total_iterations == config.max_iterations &&
              progress.fraction == 0.0,
          "post-run progress snapshot is inconsistent");
    CHECK(pe_solver_run(solver) == PE_SOLVER_ERR_INVALID_STATE,
          "a solver must reject a second run attempt");
    CHECK(pe_solver_stop(solver) == PE_SOLVER_ERR_INVALID_STATE,
          "stop after an unimplemented run should not claim a running solve");
    CHECK(pe_solver_save(solver, NULL) == PE_SOLVER_ERR_NULL_ARGUMENT,
          "save must reject a NULL target");
    CHECK(pe_solver_load(solver, NULL) == PE_SOLVER_ERR_NULL_ARGUMENT,
          "load must reject a NULL source");
    pe_solver_destroy(solver);

    {
        pe_solver_config_t precision_config = pe_solver_config_default();
        pe_storage_adaptive_usage_t usage;
        precision_config.execution.precision = PE_PREC_F32;
        precision_config.problem.expected_infosets = 1u;
        solver = pe_solver_create(&precision_config, NULL);
        CHECK(solver != NULL, "precision-configured solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_storage_precision(pe_solver_get_storage_instance(solver)) ==
                      PE_PREC_F32,
                  "default RAM storage must honor configured precision");
            CHECK(pe_solver_adaptive_usage(solver, &usage) ==
                      PE_SOLVER_ERR_INVALID_CONFIG,
                  "non-adaptive storage must reject adaptive diagnostics");
            pe_solver_destroy(solver);
        }
        precision_config.execution.precision = PE_PREC_ADAPTIVE;
        solver = pe_solver_create(&precision_config, NULL);
        CHECK(solver != NULL, "adaptive solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_adaptive_usage(solver, &usage) == PE_SOLVER_OK &&
                      usage.controller_bytes == 0 && usage.f64_commits == 0,
                  "adaptive solver diagnostics must start empty");
            pe_solver_destroy(solver);
        }
        CHECK(pe_solver_adaptive_usage(NULL, &usage) == PE_SOLVER_ERR_NULL_ARGUMENT,
              "NULL solver must be rejected");
    }

    {
        static int root;
        pe_solver_config_t vector_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_progress_t vector_progress;

        memset(&game, 0, sizeof(game));
        game.root = &root;
        game.user = &root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_root;
        game.acting_player = acting_root;
        game.action_count = actions_root;
        game.apply_action = apply_root;
        vector_config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        vector_config.max_iterations = 3u;
        vector_config.problem.expected_infosets = 1u;
        vector_config.problem.expected_actions = 1u;
        vector_config.problem.expected_combos = 1u;
        deps.vector_game = &game;
        {
            heartbeat_capture_t capture = {0};
            pe_telemetry_callback_ctx_t context;
            pe_telemetry_ops_t ops;
            if (pe_telemetry_callback_init(&context, heartbeat_cb, &capture,
                                           PE_LOG_INFO) == 0)
            {
                ops = pe_telemetry_callback_ops(&context);
                deps.telemetry = &ops;
            }
            solver = pe_solver_create(&vector_config, &deps);
            CHECK(solver != NULL, "vector solver creation failed");
            if (solver != NULL)
            {
                CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                      "vector solver run failed");
                CHECK(pe_solver_progress(solver, &vector_progress) == PE_SOLVER_OK &&
                          vector_progress.iteration == 3u &&
                          vector_progress.total_iterations == 3u &&
                          vector_progress.fraction == 1.0 &&
                          vector_progress.complete,
                      "vector solver progress snapshot is inconsistent");
                pe_solver_destroy(solver);
            }
            CHECK(capture.heartbeats > 0,
                  "the vector lane emitted no heartbeat to check");
            CHECK(capture.missing_statement == 0,
                  "%d heartbeat(s) published a value without saying whether it "
                  "was measured", capture.missing_statement);
            CHECK(capture.stated_unmeasured == capture.heartbeats,
                  "a heartbeat taken before any measurement must say "
                  "br_mode=unmeasured (%d of %d did)",
                  capture.stated_unmeasured, capture.heartbeats);
        }
    }

    {
        static char one_step_root;
        pe_solver_config_t vector_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_strategy_query_t strategy_query = {0u};
        pe_strategy_view_t strategy_view = {0};
        uint8_t combo_present[1] = {0u};
        pe_storage_t *storage;
        pe_infoset_id_t infoset;
        const double *regrets;

        memset(&game, 0, sizeof(game));
        game.root = &one_step_root;
        game.user = &one_step_root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_one_step;
        game.acting_player = acting_root;
        game.action_count = actions_one_step;
        game.infoset_key = key_one_step;
        game.apply_action = apply_one_step;
        game.terminal_values = values_one_step;
        vector_config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        vector_config.algorithm.regret = PE_REGRET_VANILLA;
        vector_config.max_iterations = 1u;
        vector_config.problem.expected_infosets = 1u;
        vector_config.problem.expected_actions = 2u;
        vector_config.problem.expected_combos = 1u;
        deps.vector_game = &game;

        solver = pe_solver_create(&vector_config, &deps);
        CHECK(solver != NULL, "storage-backed vector solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "storage-backed vector solver run failed");
            CHECK(pe_solver_strategy(solver, &strategy_query, &strategy_view) ==
                      PE_SOLVER_OK && strategy_view.count == 2u &&
                      strategy_view.action_count == 2u &&
                      strategy_view.combo_count == 1u &&
                      strategy_view.values[0] == 0.5 &&
                      strategy_view.values[1] == 0.5,
                  "strategy query should normalize the stored average per combo");
            CHECK(pe_solver_strategy_with_presence(
                      solver, &strategy_query, &strategy_view, combo_present,
                      sizeof(combo_present)) == PE_SOLVER_OK &&
                      strategy_view.combo_count == 1u && combo_present[0] == 1u,
                  "strategy availability query should mark accumulated policy");
            CHECK(pe_solver_strategy_with_presence(
                      solver, &strategy_query, &strategy_view, combo_present,
                      0u) == PE_SOLVER_ERR_INVALID_CONFIG,
                  "strategy availability query should reject a short buffer");
            storage = (pe_storage_t *)
                pe_solver_get_storage_instance(solver);
            infoset = pe_storage_find(storage, key_one_step(NULL, NULL));
            {
                double *average = pe_storage_values(storage, infoset,
                                                     PE_VALUES_AVERAGE);
                CHECK(average != NULL,
                      "test needs mutable access to the average policy");
                if (average != NULL)
                {
                    average[0] = 0.0;
                    average[1] = 0.0;
                    CHECK(pe_solver_strategy_with_presence(
                              solver, &strategy_query, &strategy_view,
                              combo_present, sizeof(combo_present)) ==
                              PE_SOLVER_OK && combo_present[0] == 0u &&
                              strategy_view.values[0] == 0.5 &&
                              strategy_view.values[1] == 0.5,
                          "presence query should expose missing storage while "
                          "preserving legacy fallback probabilities");
                }
            }
            regrets = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_REGRET);
            CHECK(regrets != NULL && fabs(regrets[0] - (-0.5)) < 1e-12 &&
                      fabs(regrets[1] - 0.5) < 1e-12,
                  "one-step vanilla regrets should match the independent "
                  "uniform-policy equation [-0.5, 0.5] (got [%g, %g])",
                  regrets ? regrets[0] : NAN, regrets ? regrets[1] : NAN);
            pe_solver_destroy(solver);
        }
    }

    {
        /* On the same two-action game, CFR+ applies regret matching+ after
           adding the hand-computed instantaneous regret. The negative action
           regret is clamped to zero; the positive action retains 0.5. */
        static char one_step_plus_root;
        pe_solver_config_t plus_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        const pe_storage_t *storage;
        pe_infoset_id_t infoset;
        const double *regrets;

        memset(&game, 0, sizeof(game));
        game.root = &one_step_plus_root;
        game.user = &one_step_plus_root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_one_step;
        game.acting_player = acting_root;
        game.action_count = actions_one_step;
        game.infoset_key = key_one_step;
        game.apply_action = apply_one_step;
        game.terminal_values = values_one_step;
        plus_config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        plus_config.algorithm.regret = PE_REGRET_PLUS;
        plus_config.max_iterations = 1u;
        plus_config.problem.expected_infosets = 1u;
        plus_config.problem.expected_actions = 2u;
        plus_config.problem.expected_combos = 1u;
        deps.vector_game = &game;

        solver = pe_solver_create(&plus_config, &deps);
        CHECK(solver != NULL, "one-step CFR+ solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "one-step CFR+ run failed");
            storage = (const pe_storage_t *)
                pe_solver_get_storage_instance(solver);
            infoset = pe_storage_find(storage, key_one_step(NULL, NULL));
            regrets = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_REGRET);
            CHECK(regrets != NULL && fabs(regrets[0]) < 1e-12 &&
                      fabs(regrets[1] - 0.5) < 1e-12,
                  "one-step CFR+ regrets should match the independent "
                  "clamped equation [0, 0.5] (got [%g, %g])",
                  regrets ? regrets[0] : NAN, regrets ? regrets[1] : NAN);
            pe_solver_destroy(solver);
        }
    }

    {
        /* DCFR iteration two discounts the previous negative and positive
           regrets with their separate exponents before adding the current
           counterfactual regret. After iteration one the policy selects the
           winning action with probability one, so iteration two contributes
           [-1, 0]. The expected result is therefore
           [-0.5 * (1/2) - 1, 0.5 * (2^1.5/(2^1.5+1))]. */
        static char one_step_dcfr_root;
        pe_solver_config_t dcfr_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        const pe_storage_t *storage;
        pe_infoset_id_t infoset;
        const double *regrets;
        const double positive_factor = pow(2.0, 1.5) /
                                       (pow(2.0, 1.5) + 1.0);

        memset(&game, 0, sizeof(game));
        game.root = &one_step_dcfr_root;
        game.user = &one_step_dcfr_root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_one_step;
        game.acting_player = acting_root;
        game.action_count = actions_one_step;
        game.infoset_key = key_one_step;
        game.apply_action = apply_one_step;
        game.terminal_values = values_one_step;
        dcfr_config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        dcfr_config.algorithm.regret = PE_REGRET_DCFR;
        dcfr_config.algorithm.dcfr_alpha = 1.5;
        dcfr_config.algorithm.dcfr_beta = 0.0;
        dcfr_config.algorithm.dcfr_gamma = 2.0;
        dcfr_config.algorithm.dcfr_schedule = PE_DCFR_SCHEDULE_FIXED;
        dcfr_config.max_iterations = 2u;
        dcfr_config.problem.expected_infosets = 1u;
        dcfr_config.problem.expected_actions = 2u;
        dcfr_config.problem.expected_combos = 1u;
        deps.vector_game = &game;

        solver = pe_solver_create(&dcfr_config, &deps);
        CHECK(solver != NULL, "two-step DCFR solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "two-step DCFR run failed");
            storage = (const pe_storage_t *)
                pe_solver_get_storage_instance(solver);
            infoset = pe_storage_find(storage, key_one_step(NULL, NULL));
            regrets = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_REGRET);
            CHECK(regrets != NULL &&
                      fabs(regrets[0] - (-1.25)) < 1e-12 &&
                      fabs(regrets[1] - (0.5 * positive_factor)) < 1e-12,
                  "two-step DCFR regrets should match the independent "
                  "discount-and-update equation [-1.25, %g] (got [%g, %g])",
                  0.5 * positive_factor,
                  regrets ? regrets[0] : NAN, regrets ? regrets[1] : NAN);
            pe_solver_destroy(solver);
        }
    }

    {
        /* Two hidden chance outcomes share one information set. With a
           uniform policy, the action values are 0 and
           (0.25 * 0.8) + (0.75 * 0.4) = 0.5. The independently calculated
           one-step regrets must therefore be [-0.25, 0.25]. */
        chance_oracle_fixture_t fixture = {0};
        pe_solver_config_t chance_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        const pe_storage_t *storage;
        pe_infoset_id_t infoset;
        const double *regrets;

        memset(&game, 0, sizeof(game));
        game.root = &fixture.chance_root;
        game.user = &fixture;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_chance = chance_oracle_is_chance;
        game.chance_outcome_count = chance_oracle_outcome_count;
        game.chance_outcome_weight = chance_oracle_outcome_weight;
        game.apply_chance = chance_oracle_apply_chance;
        game.is_terminal = chance_oracle_is_terminal;
        game.acting_player = chance_oracle_acting_player;
        game.action_count = chance_oracle_action_count;
        game.infoset_key = chance_oracle_infoset_key;
        game.apply_action = chance_oracle_apply_action;
        game.terminal_values = chance_oracle_terminal_values;
        chance_config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        chance_config.algorithm.regret = PE_REGRET_VANILLA;
        chance_config.max_iterations = 1u;
        chance_config.problem.expected_infosets = 1u;
        chance_config.problem.expected_actions = 2u;
        chance_config.problem.expected_combos = 1u;
        deps.vector_game = &game;

        solver = pe_solver_create(&chance_config, &deps);
        CHECK(solver != NULL, "chance-oracle solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "chance-oracle solver run failed");
            storage = (const pe_storage_t *)
                pe_solver_get_storage_instance(solver);
            infoset = pe_storage_find(storage, 0x345u);
            regrets = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_REGRET);
            CHECK(regrets != NULL && fabs(regrets[0] - (-0.25)) < 1e-12 &&
                      fabs(regrets[1] - 0.25) < 1e-12,
                  "chance-weighted regrets should match the independent "
                  "equation [-0.25, 0.25] (got [%g, %g])",
                  regrets ? regrets[0] : NAN, regrets ? regrets[1] : NAN);
            pe_solver_destroy(solver);
        }
    }

    {
        /* HS-DCFR15 with horizon two reaches alpha=4 and beta=-3 at
           iteration two. Iteration one stores [-0.5, 0.5]; iteration two
           selects action one, discounts the old values by 1/9 and 16/17,
           then adds [-1, 0]. */
        static char one_step_hs15_root;
        pe_solver_config_t hs15_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        const pe_storage_t *storage;
        pe_infoset_id_t infoset;
        const double *regrets;
        const double negative_factor = 1.0 / 9.0;
        const double positive_factor = 16.0 / 17.0;

        memset(&game, 0, sizeof(game));
        game.root = &one_step_hs15_root;
        game.user = &one_step_hs15_root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_one_step;
        game.acting_player = acting_root;
        game.action_count = actions_one_step;
        game.infoset_key = key_one_step;
        game.apply_action = apply_one_step;
        game.terminal_values = values_one_step;
        hs15_config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        hs15_config.algorithm.regret = PE_REGRET_DCFR;
        hs15_config.algorithm.dcfr_schedule = PE_DCFR_SCHEDULE_HS15;
        hs15_config.algorithm.dcfr_schedule_horizon = 2u;
        hs15_config.max_iterations = 2u;
        hs15_config.problem.expected_infosets = 1u;
        hs15_config.problem.expected_actions = 2u;
        hs15_config.problem.expected_combos = 1u;
        deps.vector_game = &game;

        solver = pe_solver_create(&hs15_config, &deps);
        CHECK(solver != NULL, "HS-DCFR15 solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "two-step HS-DCFR15 run failed");
            storage = (const pe_storage_t *)
                pe_solver_get_storage_instance(solver);
            infoset = pe_storage_find(storage, key_one_step(NULL, NULL));
            regrets = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_REGRET);
            CHECK(regrets != NULL &&
                      fabs(regrets[0] - (-1.0 - 0.5 * negative_factor)) < 1e-12 &&
                      fabs(regrets[1] - (0.5 * positive_factor)) < 1e-12,
                  "HS-DCFR15 regrets should match the independent "
                  "schedule equation [-1 - 0.5/9, 8/17] (got [%g, %g])",
                  regrets ? regrets[0] : NAN, regrets ? regrets[1] : NAN);
            pe_solver_destroy(solver);
        }
    }

    {
        /* HS-DCFR30 shares alpha/beta with HS15, so the regret trajectory
           alone cannot distinguish the schedules. Its gamma schedule gives
           iteration weights (1/2)^27.5 and (2/3)^25. Iteration one plays
           uniformly; iteration two plays action one after the first regret
           update, so the public average must match the independently
           normalized weighted policy below. */
        static char one_step_hs30_root;
        pe_solver_config_t hs30_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_strategy_query_t strategy_query = {0u};
        pe_strategy_view_t strategy_view = {0};
        const pe_storage_t *storage;
        pe_infoset_id_t infoset;
        const double *regrets;
        const double negative_factor = 1.0 / 9.0;
        const double positive_factor = 16.0 / 17.0;
        const double first_weight = pow(0.5, 27.5);
        const double second_weight = pow(2.0 / 3.0, 25.0);
        const double weight_total = first_weight + second_weight;

        memset(&game, 0, sizeof(game));
        game.root = &one_step_hs30_root;
        game.user = &one_step_hs30_root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_one_step;
        game.acting_player = acting_root;
        game.action_count = actions_one_step;
        game.infoset_key = key_one_step;
        game.apply_action = apply_one_step;
        game.terminal_values = values_one_step;
        hs30_config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        hs30_config.algorithm.regret = PE_REGRET_DCFR;
        hs30_config.algorithm.averaging = PE_AVG_POWER;
        hs30_config.algorithm.dcfr_schedule = PE_DCFR_SCHEDULE_HS30;
        hs30_config.algorithm.dcfr_schedule_horizon = 2u;
        hs30_config.max_iterations = 2u;
        hs30_config.problem.expected_infosets = 1u;
        hs30_config.problem.expected_actions = 2u;
        hs30_config.problem.expected_combos = 1u;
        deps.vector_game = &game;

        solver = pe_solver_create(&hs30_config, &deps);
        CHECK(solver != NULL, "HS-DCFR30 solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "two-step HS-DCFR30 run failed");
            storage = (const pe_storage_t *)
                pe_solver_get_storage_instance(solver);
            infoset = pe_storage_find(storage, key_one_step(NULL, NULL));
            regrets = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_REGRET);
            CHECK(regrets != NULL &&
                      fabs(regrets[0] - (-1.0 - 0.5 * negative_factor)) < 1e-12 &&
                      fabs(regrets[1] - (0.5 * positive_factor)) < 1e-12,
                  "HS-DCFR30 regrets should match the independent schedule "
                  "equation [-1 - 0.5/9, 8/17] (got [%g, %g])",
                  regrets ? regrets[0] : NAN, regrets ? regrets[1] : NAN);
            CHECK(pe_solver_strategy(solver, &strategy_query, &strategy_view) ==
                      PE_SOLVER_OK && strategy_view.count == 2u &&
                      fabs(strategy_view.values[0] -
                           (0.5 * first_weight / weight_total)) < 1e-12 &&
                      fabs(strategy_view.values[1] -
                           ((0.5 * first_weight + second_weight) / weight_total)) <
                          1e-12,
                  "HS-DCFR30 average should match independent gamma weights "
                  "[%.17g, %.17g] (got [%g, %g])",
                  0.5 * first_weight / weight_total,
                  (0.5 * first_weight + second_weight) / weight_total,
                  strategy_view.values ? strategy_view.values[0] : NAN,
                  strategy_view.values ? strategy_view.values[1] : NAN);
            pe_solver_destroy(solver);
        }
    }

    {
        /* LCFR weights both regret increments and average-policy mass by the
           iteration. The first update matches vanilla CFR; the second policy
           chooses action one, adding [-2, 0] to the old regrets. Average mass
           is [0.5, 0.5] + [0, 2], which normalizes to [1/6, 5/6]. */
        static char one_step_lcfr_root;
        pe_solver_config_t lcfr_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_strategy_query_t strategy_query = {0u};
        pe_strategy_view_t strategy_view = {0};
        const pe_storage_t *storage;
        pe_infoset_id_t infoset;
        const double *regrets;

        memset(&game, 0, sizeof(game));
        game.root = &one_step_lcfr_root;
        game.user = &one_step_lcfr_root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_one_step;
        game.acting_player = acting_root;
        game.action_count = actions_one_step;
        game.infoset_key = key_one_step;
        game.apply_action = apply_one_step;
        game.terminal_values = values_one_step;
        lcfr_config.algorithm.preset = PE_PRESET_LCFR;
        lcfr_config.max_iterations = 2u;
        lcfr_config.problem.expected_infosets = 1u;
        lcfr_config.problem.expected_actions = 2u;
        lcfr_config.problem.expected_combos = 1u;
        deps.vector_game = &game;

        solver = pe_solver_create(&lcfr_config, &deps);
        CHECK(solver != NULL, "LCFR solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "two-step LCFR run failed");
            storage = (const pe_storage_t *)
                pe_solver_get_storage_instance(solver);
            infoset = pe_storage_find(storage, key_one_step(NULL, NULL));
            regrets = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_REGRET);
            CHECK(regrets != NULL &&
                      fabs(regrets[0] - (-2.5)) < 1e-12 &&
                      fabs(regrets[1] - 0.5) < 1e-12,
                  "LCFR regrets should match weighted increments [-2.5, 0.5] "
                  "(got [%g, %g])",
                  regrets ? regrets[0] : NAN, regrets ? regrets[1] : NAN);
            CHECK(pe_solver_strategy(solver, &strategy_query, &strategy_view) ==
                      PE_SOLVER_OK && strategy_view.count == 2u &&
                      fabs(strategy_view.values[0] - (1.0 / 6.0)) < 1e-12 &&
                      fabs(strategy_view.values[1] - (5.0 / 6.0)) < 1e-12,
                  "LCFR average should normalize weighted policies to "
                  "[1/6, 5/6] (got [%g, %g])",
                  strategy_view.values ? strategy_view.values[0] : NAN,
                  strategy_view.values ? strategy_view.values[1] : NAN);
            pe_solver_destroy(solver);
        }
    }


    {
        /* PCFR+ predicts the next loss from the negative utility-advantage
           vector. After the first uniform pass, m=[0.5,-0.5] and x=[0.5,0.5].
           The predictive projection is therefore [0,1] on pass two; RM+
           leaves regrets [0,0.5], while quadratic averaging accumulates
           [0.5,4.5] and normalizes to [0.1,0.9]. */
        static char one_step_pcfr_root;
        pe_solver_config_t pcfr_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_strategy_query_t strategy_query = {0u};
        pe_strategy_view_t strategy_view = {0};
        const pe_storage_t *storage;
        pe_infoset_id_t infoset;
        const double *regrets;
        const double *average;
        const double *prediction;
        const double *previous_strategy;

        memset(&game, 0, sizeof(game));
        game.root = &one_step_pcfr_root;
        game.user = &one_step_pcfr_root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_one_step;
        game.acting_player = acting_root;
        game.action_count = actions_one_step;
        game.infoset_key = key_one_step;
        game.apply_action = apply_one_step;
        game.terminal_values = values_one_step;
        pcfr_config.algorithm.preset = PE_PRESET_PCFR_PLUS;
        pcfr_config.max_iterations = 2u;
        pcfr_config.problem.expected_infosets = 1u;
        pcfr_config.problem.expected_actions = 2u;
        pcfr_config.problem.expected_combos = 1u;
        deps.vector_game = &game;

        solver = pe_solver_create(&pcfr_config, &deps);
        CHECK(solver != NULL, "PCFR+ solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "two-step PCFR+ run failed");
            storage = (const pe_storage_t *)
                pe_solver_get_storage_instance(solver);
            infoset = pe_storage_find(storage, key_one_step(NULL, NULL));
            regrets = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_REGRET);
            average = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_AVERAGE);
            prediction = pe_storage_values_const(storage, infoset,
                                                  PE_VALUES_PREDICTION);
            previous_strategy = pe_storage_values_const(
                storage, infoset, PE_VALUES_CURRENT);
            CHECK(regrets != NULL && fabs(regrets[0]) < 1e-12 &&
                      fabs(regrets[1] - 0.5) < 1e-12,
                  "PCFR+ regrets should match [0, 0.5] (got [%g, %g])",
                  regrets ? regrets[0] : NAN, regrets ? regrets[1] : NAN);
            CHECK(prediction != NULL &&
                      fabs(prediction[0] - 1.0) < 1e-12 &&
                      fabs(prediction[1]) < 1e-12 &&
                      previous_strategy != NULL &&
                      fabs(previous_strategy[0]) < 1e-12 &&
                      fabs(previous_strategy[1] - 1.0) < 1e-12,
                  "PCFR+ should persist loss prediction [1, 0] and policy "
                  "[0, 1]");
            CHECK(average != NULL && fabs(average[0] - 0.5) < 1e-12 &&
                      fabs(average[1] - 4.5) < 1e-12,
                  "PCFR+ quadratic average should match [0.5, 4.5] "
                  "(got [%g, %g])",
                  average ? average[0] : NAN, average ? average[1] : NAN);
            CHECK(pe_solver_strategy(solver, &strategy_query, &strategy_view) ==
                      PE_SOLVER_OK && strategy_view.count == 2u &&
                      fabs(strategy_view.values[0] - 0.1) < 1e-12 &&
                      fabs(strategy_view.values[1] - 0.9) < 1e-12,
                  "PCFR+ average strategy should match [0.1, 0.9] "
                  "(got [%g, %g])",
                  strategy_view.values ? strategy_view.values[0] : NAN,
                  strategy_view.values ? strategy_view.values[1] : NAN);
            pe_solver_destroy(solver);
        }
    }

    {
        /* HS-PCFR+ shares PCFR+'s predictive regret trajectory and changes
           only recursive average decay through its scheduled gamma. Pin both
           public presets at horizon two so their averages are independently
           distinguishable while regret and predictive state remain exact. */
        static char one_step_hs_pcfr_roots[2];
        static const pe_algorithm_preset_t presets[2] = {
            PE_PRESET_HS_PCFR_PLUS_15,
            PE_PRESET_HS_PCFR_PLUS_30
        };
        static const double gamma_at_two[2] = {10.0, 25.0};
        static const char *preset_names[2] = {"HS-PCFR+15", "HS-PCFR+30"};
        size_t preset_index;

        for (preset_index = 0u; preset_index < 2u; ++preset_index)
        {
            pe_solver_config_t hs_pcfr_config = pe_solver_config_default();
            pe_solver_deps_t deps = pe_solver_deps_default();
            pe_vector_game_t game;
            pe_strategy_query_t strategy_query = {0u};
            pe_strategy_view_t strategy_view = {0};
            const pe_storage_t *storage;
            pe_infoset_id_t infoset;
            const double *regrets;
            const double *average;
            const double *prediction;
            const double *previous_strategy;
            const double second_weight = pow(2.0 / 3.0,
                                             gamma_at_two[preset_index]);
            const double first_average = 0.5 * second_weight;
            const double average_total = first_average +
                                         first_average + 1.0;

            memset(&game, 0, sizeof(game));
            game.root = &one_step_hs_pcfr_roots[preset_index];
            game.user = &one_step_hs_pcfr_roots[preset_index];
            game.player_count = 2u;
            game.combo_count = 1u;
            game.is_terminal = terminal_one_step;
            game.acting_player = acting_root;
            game.action_count = actions_one_step;
            game.infoset_key = key_one_step;
            game.apply_action = apply_one_step;
            game.terminal_values = values_one_step;
            hs_pcfr_config.algorithm.preset = presets[preset_index];
            hs_pcfr_config.algorithm.pcfr_schedule_horizon = 2u;
            hs_pcfr_config.max_iterations = 2u;
            hs_pcfr_config.problem.expected_infosets = 1u;
            hs_pcfr_config.problem.expected_actions = 2u;
            hs_pcfr_config.problem.expected_combos = 1u;
            deps.vector_game = &game;

            solver = pe_solver_create(&hs_pcfr_config, &deps);
            CHECK(solver != NULL, "%s solver creation failed",
                  preset_names[preset_index]);
            if (solver != NULL)
            {
                CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                      "two-step %s run failed", preset_names[preset_index]);
                storage = (const pe_storage_t *)
                    pe_solver_get_storage_instance(solver);
                infoset = pe_storage_find(storage, key_one_step(NULL, NULL));
                regrets = pe_storage_values_const(storage, infoset,
                                                   PE_VALUES_REGRET);
                average = pe_storage_values_const(storage, infoset,
                                                   PE_VALUES_AVERAGE);
                prediction = pe_storage_values_const(storage, infoset,
                                                      PE_VALUES_PREDICTION);
                previous_strategy = pe_storage_values_const(
                    storage, infoset, PE_VALUES_CURRENT);
                CHECK(regrets != NULL && fabs(regrets[0]) < 1e-12 &&
                          fabs(regrets[1] - 0.5) < 1e-12,
                      "%s regrets should match [0, 0.5]",
                      preset_names[preset_index]);
                CHECK(prediction != NULL &&
                          fabs(prediction[0] - 1.0) < 1e-12 &&
                          fabs(prediction[1]) < 1e-12 &&
                          previous_strategy != NULL &&
                          fabs(previous_strategy[0]) < 1e-12 &&
                          fabs(previous_strategy[1] - 1.0) < 1e-12,
                      "%s should persist prediction [1, 0] and policy [0, 1]",
                      preset_names[preset_index]);
                CHECK(average != NULL &&
                          fabs(average[0] - first_average) < 1e-12 &&
                          fabs(average[1] - (first_average + 1.0)) < 1e-12,
                      "%s scheduled average accumulator mismatch "
                      "(got [%g, %g])",
                      preset_names[preset_index],
                      average ? average[0] : NAN,
                      average ? average[1] : NAN);
                CHECK(pe_solver_strategy(solver, &strategy_query,
                                         &strategy_view) == PE_SOLVER_OK &&
                          strategy_view.count == 2u &&
                          fabs(strategy_view.values[0] -
                               first_average / average_total) < 1e-12 &&
                          fabs(strategy_view.values[1] -
                               (first_average + 1.0) / average_total) < 1e-12,
                      "%s average strategy mismatch (got [%g, %g])",
                      preset_names[preset_index],
                      strategy_view.values ? strategy_view.values[0] : NAN,
                      strategy_view.values ? strategy_view.values[1] : NAN);
                pe_solver_destroy(solver);
            }
        }
    }

    {
        /* PDCFR+ discounts the prior regret by 1/2 at t=2 for alpha=2.3,
           then adds [-1, 0] and clips to [0, 0.25]. Its policy uses the
           discounted regret plus the loss predictor, and its average decays
           by (1/2)^5 before adding the current policy. */
        static char one_step_pdcfr_root;
        pe_solver_config_t pdcfr_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_strategy_query_t strategy_query = {0u};
        pe_strategy_view_t strategy_view = {0};
        const pe_storage_t *storage;
        pe_infoset_id_t infoset;
        const double *regrets;
        const double *average;
        const double *prediction;
        const double *previous_strategy;
        const double prior_average = 1.0 / 64.0;

        memset(&game, 0, sizeof(game));
        game.root = &one_step_pdcfr_root;
        game.user = &one_step_pdcfr_root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_one_step;
        game.acting_player = acting_root;
        game.action_count = actions_one_step;
        game.infoset_key = key_one_step;
        game.apply_action = apply_one_step;
        game.terminal_values = values_one_step;
        pdcfr_config.algorithm.preset = PE_PRESET_PDCFR_PLUS;
        pdcfr_config.algorithm.pdcfr_alpha = 2.3;
        pdcfr_config.algorithm.pdcfr_gamma = 5.0;
        pdcfr_config.max_iterations = 2u;
        pdcfr_config.problem.expected_infosets = 1u;
        pdcfr_config.problem.expected_actions = 2u;
        pdcfr_config.problem.expected_combos = 1u;
        deps.vector_game = &game;

        solver = pe_solver_create(&pdcfr_config, &deps);
        CHECK(solver != NULL, "PDCFR+ solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "two-step PDCFR+ run failed");
            storage = (const pe_storage_t *)
                pe_solver_get_storage_instance(solver);
            infoset = pe_storage_find(storage, key_one_step(NULL, NULL));
            regrets = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_REGRET);
            average = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_AVERAGE);
            prediction = pe_storage_values_const(storage, infoset,
                                                  PE_VALUES_PREDICTION);
            previous_strategy = pe_storage_values_const(
                storage, infoset, PE_VALUES_CURRENT);
            CHECK(regrets != NULL && fabs(regrets[0]) < 1e-12 &&
                      fabs(regrets[1] - 0.25) < 1e-12,
                  "PDCFR+ regrets should match [0, 0.25] (got [%g, %g])",
                  regrets ? regrets[0] : NAN, regrets ? regrets[1] : NAN);
            CHECK(prediction != NULL &&
                      fabs(prediction[0] - 1.0) < 1e-12 &&
                      fabs(prediction[1]) < 1e-12 &&
                      previous_strategy != NULL &&
                      fabs(previous_strategy[0]) < 1e-12 &&
                      fabs(previous_strategy[1] - 1.0) < 1e-12,
                  "PDCFR+ should persist loss prediction [1, 0] and policy "
                  "[0, 1]");
            CHECK(average != NULL &&
                      fabs(average[0] - prior_average) < 1e-12 &&
                      fabs(average[1] - (1.0 + prior_average)) < 1e-12,
                  "PDCFR+ recursively weighted average should match "
                  "[1/64, 65/64] (got [%g, %g])",
                  average ? average[0] : NAN, average ? average[1] : NAN);
            CHECK(pe_solver_strategy(solver, &strategy_query, &strategy_view) ==
                      PE_SOLVER_OK && strategy_view.count == 2u &&
                      fabs(strategy_view.values[0] - (1.0 / 66.0)) < 1e-12 &&
                      fabs(strategy_view.values[1] - (65.0 / 66.0)) < 1e-12,
                  "PDCFR+ average strategy should match [1/66, 65/66] "
                  "(got [%g, %g])",
                  strategy_view.values ? strategy_view.values[0] : NAN,
                  strategy_view.values ? strategy_view.values[1] : NAN);
            pe_solver_destroy(solver);
        }
    }

    {
        /* WOP-CFR keeps signed regrets and derives a powered optimistic
           policy after each update. At t=2 the negative old regret uses
           2^-0.1/(2^-0.1+1), the positive old regret uses 2^1.5/(2^1.5+1),
           and zeroing the warm-up exposes its quadratic average [0.5, 4.5]. */
        static char one_step_wop_root;
        pe_solver_config_t wop_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_strategy_query_t strategy_query = {0u};
        pe_strategy_view_t strategy_view = {0};
        const pe_storage_t *storage;
        pe_infoset_id_t infoset;
        const double *regrets;
        const double *average;
        const double positive_power = pow(2.0, 1.5);
        const double negative_power = pow(2.0, -0.1);
        const double positive_factor = positive_power / (positive_power + 1.0);
        const double negative_factor = negative_power / (negative_power + 1.0);

        memset(&game, 0, sizeof(game));
        game.root = &one_step_wop_root;
        game.user = &one_step_wop_root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_one_step;
        game.acting_player = acting_root;
        game.action_count = actions_one_step;
        game.infoset_key = key_one_step;
        game.apply_action = apply_one_step;
        game.terminal_values = values_one_step;
        wop_config.algorithm.preset = PE_PRESET_WOP_CFR;
        wop_config.algorithm.wop_warmup_iterations = 0u;
        wop_config.max_iterations = 2u;
        wop_config.problem.expected_infosets = 1u;
        wop_config.problem.expected_actions = 2u;
        wop_config.problem.expected_combos = 1u;
        deps.vector_game = &game;

        solver = pe_solver_create(&wop_config, &deps);
        CHECK(solver != NULL, "WOP-CFR solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "two-step WOP-CFR run failed");
            storage = (const pe_storage_t *)
                pe_solver_get_storage_instance(solver);
            infoset = pe_storage_find(storage, key_one_step(NULL, NULL));
            regrets = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_REGRET);
            average = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_AVERAGE);
            CHECK(regrets != NULL &&
                      fabs(regrets[0] - (-1.0 - 0.5 * negative_factor)) < 1e-12 &&
                      fabs(regrets[1] - (0.5 * positive_factor)) < 1e-12,
                  "WOP-CFR signed regrets mismatch (got [%g, %g])",
                  regrets ? regrets[0] : NAN, regrets ? regrets[1] : NAN);
            CHECK(pe_storage_values_const(storage, infoset,
                                          PE_VALUES_CURRENT) != NULL &&
                      fabs(pe_storage_values_const(storage, infoset,
                                                   PE_VALUES_CURRENT)[0]) < 1e-12 &&
                      fabs(pe_storage_values_const(storage, infoset,
                                                   PE_VALUES_CURRENT)[1] - 1.0) <
                          1e-12,
                  "WOP-CFR should persist the next policy [0, 1]");
            CHECK(average != NULL && fabs(average[0] - 0.5) < 1e-12 &&
                      fabs(average[1] - 4.5) < 1e-12,
                  "WOP-CFR quadratic average should match [0.5, 4.5] "
                  "(got [%g, %g])",
                  average ? average[0] : NAN, average ? average[1] : NAN);
            CHECK(pe_solver_strategy(solver, &strategy_query, &strategy_view) ==
                      PE_SOLVER_OK && strategy_view.count == 2u &&
                      fabs(strategy_view.values[0] - 0.1) < 1e-12 &&
                      fabs(strategy_view.values[1] - 0.9) < 1e-12,
                  "WOP-CFR average strategy should match [0.1, 0.9] "
                  "(got [%g, %g])",
                  strategy_view.values ? strategy_view.values[0] : NAN,
                  strategy_view.values ? strategy_view.values[1] : NAN);
            pe_solver_destroy(solver);
        }
    }

    {
        /* VAD-CFR adapts both discount exponents from the running utility
           magnitude. The two observed magnitudes are 0.5 then 1.0, so the
           second EWMA is 0.55 and its schedule uses alpha=1.3625, beta=-0.2375.
           Setting warm-up to zero lets the public average expose both
           adaptive contribution weights. */
        static char one_step_vad_oracle_root;
        pe_solver_config_t vad_oracle_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_strategy_query_t strategy_query = {0u};
        pe_strategy_view_t strategy_view = {0};
        const pe_storage_t *storage;
        pe_infoset_id_t infoset;
        const double *regrets;
        const double *average;
        const double *current;
        const double *state;
        const double negative_power = pow(2.0, -0.2375);
        const double positive_power = pow(2.0, 1.3625);
        const double negative_factor = negative_power / (negative_power + 1.0);
        const double positive_factor = positive_power / (positive_power + 1.0);
        const double first_weight = sqrt(1.25) /
                                    (1.0 + pow(0.5, 1.5));
        const double second_weight = pow(2.0, 2.75) * 0.5 * sqrt(1.5);
        const double average_first = 0.5 * first_weight;
        const double average_second = average_first + second_weight;
        const double average_total = average_first + average_second;

        memset(&game, 0, sizeof(game));
        game.root = &one_step_vad_oracle_root;
        game.user = &one_step_vad_oracle_root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_one_step;
        game.acting_player = acting_root;
        game.action_count = actions_one_step;
        game.infoset_key = key_one_step;
        game.apply_action = apply_one_step;
        game.terminal_values = values_one_step;
        vad_oracle_config.algorithm.preset = PE_PRESET_VAD_CFR;
        vad_oracle_config.algorithm.vad_warmup_iterations = 0u;
        vad_oracle_config.max_iterations = 2u;
        vad_oracle_config.problem.expected_infosets = 1u;
        vad_oracle_config.problem.expected_actions = 2u;
        vad_oracle_config.problem.expected_combos = 1u;
        deps.vector_game = &game;

        solver = pe_solver_create(&vad_oracle_config, &deps);
        CHECK(solver != NULL, "VAD-CFR oracle solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "two-step VAD-CFR run failed");
            storage = (const pe_storage_t *)
                pe_solver_get_storage_instance(solver);
            infoset = pe_storage_find(storage, key_one_step(NULL, NULL));
            regrets = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_REGRET);
            average = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_AVERAGE);
            current = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_CURRENT);
            state = pe_storage_values_const(storage, 0u,
                                             PE_VALUES_ALGORITHM_STATE);
            CHECK(regrets != NULL &&
                      fabs(regrets[0] - (-1.0 - 0.5 * negative_factor)) < 1e-12 &&
                      fabs(regrets[1] - (0.55 * positive_factor)) < 1e-12,
                  "VAD-CFR adaptive regrets mismatch (got [%g, %g])",
                  regrets ? regrets[0] : NAN, regrets ? regrets[1] : NAN);
            CHECK(current != NULL && fabs(current[0]) < 1e-12 &&
                      fabs(current[1] - 1.0) < 1e-12 && state != NULL &&
                      fabs(state[0] - 0.55) < 1e-12,
                  "VAD-CFR should persist policy [0, 1] and EWMA 0.55");
            CHECK(average != NULL &&
                      fabs(average[0] - average_first) < 1e-12 &&
                      fabs(average[1] - average_second) < 1e-12,
                  "VAD-CFR adaptive average accumulator mismatch "
                  "(got [%g, %g])",
                  average ? average[0] : NAN, average ? average[1] : NAN);
            CHECK(pe_solver_strategy(solver, &strategy_query, &strategy_view) ==
                      PE_SOLVER_OK && strategy_view.count == 2u &&
                      fabs(strategy_view.values[0] -
                           average_first / average_total) < 1e-12 &&
                      fabs(strategy_view.values[1] -
                           average_second / average_total) < 1e-12,
                  "VAD-CFR average strategy mismatch (got [%g, %g])",
                  strategy_view.values ? strategy_view.values[0] : NAN,
                  strategy_view.values ? strategy_view.values[1] : NAN);
            pe_solver_destroy(solver);
        }
    }

    {
        /* Fixed-schedule PCFR+ predicts the next regret increment. The first
           update stores regrets [0, 0.5] and the loss prediction [0.5, -0.5].
           Predictive regret matching then selects action one at iteration two.
           The positive-regret clamp keeps the final regrets [0, 0.5], while
           quadratic averaging weights the policies by one and four, yielding
           normalized mass [1/10, 9/10]. */
        static char one_step_pcfr_root;
        pe_solver_config_t pcfr_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_strategy_query_t strategy_query = {0u};
        pe_strategy_view_t strategy_view = {0};
        const pe_storage_t *storage;
        pe_infoset_id_t infoset;
        const double *regrets;
        const double *prediction;

        memset(&game, 0, sizeof(game));
        game.root = &one_step_pcfr_root;
        game.user = &one_step_pcfr_root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_one_step;
        game.acting_player = acting_root;
        game.action_count = actions_one_step;
        game.infoset_key = key_one_step;
        game.apply_action = apply_one_step;
        game.terminal_values = values_one_step;
        pcfr_config.algorithm.preset = PE_PRESET_PCFR_PLUS;
        pcfr_config.max_iterations = 2u;
        pcfr_config.problem.expected_infosets = 1u;
        pcfr_config.problem.expected_actions = 2u;
        pcfr_config.problem.expected_combos = 1u;
        deps.vector_game = &game;

        solver = pe_solver_create(&pcfr_config, &deps);
        CHECK(solver != NULL, "PCFR+ solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "two-step PCFR+ run failed");
            storage = (const pe_storage_t *)
                pe_solver_get_storage_instance(solver);
            infoset = pe_storage_find(storage, key_one_step(NULL, NULL));
            regrets = pe_storage_values_const(storage, infoset,
                                               PE_VALUES_REGRET);
            prediction = pe_storage_values_const(storage, infoset,
                                                  PE_VALUES_PREDICTION);
            CHECK(regrets != NULL && fabs(regrets[0]) < 1e-12 &&
                      fabs(regrets[1] - 0.5) < 1e-12,
                  "PCFR+ regrets should match the positive-clamped trajectory "
                  "[0, 0.5] (got [%g, %g])",
                  regrets ? regrets[0] : NAN, regrets ? regrets[1] : NAN);
            CHECK(prediction != NULL && fabs(prediction[0] - 1.0) < 1e-12 &&
                      fabs(prediction[1]) < 1e-12,
                  "PCFR+ prediction should be the negated second regret "
                  "increment [1, 0] (got [%g, %g])",
                  prediction ? prediction[0] : NAN,
                  prediction ? prediction[1] : NAN);
            CHECK(pe_solver_strategy(solver, &strategy_query, &strategy_view) ==
                      PE_SOLVER_OK && strategy_view.count == 2u &&
                      fabs(strategy_view.values[0] - 0.1) < 1e-12 &&
                      fabs(strategy_view.values[1] - 0.9) < 1e-12,
                  "PCFR+ average should match independent quadratic weights "
                  "[1/10, 9/10] (got [%g, %g])",
                  strategy_view.values ? strategy_view.values[0] : NAN,
                  strategy_view.values ? strategy_view.values[1] : NAN);
            pe_solver_destroy(solver);
        }
    }

    {
        static char vad_root;
        pe_solver_config_t vad_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_strategy_query_t strategy_query = {0u};
        pe_strategy_view_t strategy_view;

        memset(&game, 0, sizeof(game));
        game.root = &vad_root;
        game.user = &vad_root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_one_step;
        game.acting_player = acting_root;
        game.action_count = actions_one_step;
        game.infoset_key = key_one_step;
        game.apply_action = apply_one_step;
        vad_config.algorithm.preset = PE_PRESET_VAD_CFR;
        vad_config.max_iterations = 1u;
        vad_config.problem.expected_infosets = 1u;
        vad_config.problem.expected_actions = 2u;
        vad_config.problem.expected_combos = 1u;
        deps.vector_game = &game;

        solver = pe_solver_create(&vad_config, &deps);
        CHECK(solver != NULL, "VAD-CFR solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "one-iteration VAD-CFR run failed");
            CHECK(!pe_solver_average_valid(solver),
                  "VAD-CFR average must remain invalid during its preset warm-up");
            CHECK(pe_solver_strategy(solver, &strategy_query, &strategy_view) ==
                      PE_SOLVER_ERR_INVALID_STATE,
                  "VAD-CFR must not expose a uniform fallback as a valid average");
            pe_solver_destroy(solver);
        }
    }

    {
        static char target_root;
        pe_solver_config_t target_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_progress_t target_progress;
        pe_metrics_t target_metrics;
        pe_best_response_vector_config_t br_config =
            pe_best_response_vector_config_default();
        pe_exploitability_vector_result_t direct = {0};

        memset(&game, 0, sizeof(game));
        game.root = &target_root;
        game.user = &target_root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_one_step;
        game.acting_player = acting_root;
        game.action_count = actions_one_step;
        game.infoset_key = key_one_step;
        game.apply_action = apply_one_step;
        game.terminal_values = values_one_step;
        target_config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        target_config.max_iterations = 0u;
        target_config.target_exploitability_mbb = 600.0;
        target_config.exploitability_interval = 1u;
        target_config.problem.expected_infosets = 1u;
        target_config.problem.expected_actions = 2u;
        target_config.problem.expected_combos = 1u;
        deps.vector_game = &game;
        CHECK(pe_exploitability_vector(&game, &br_config, &direct) ==
                  PE_SOLVER_OK && direct.exploitability_raw > 0.0,
              "direct exploitability was %g (gaps %g/%g)",
              direct.exploitability_raw, direct.br_gap[0], direct.br_gap[1]);
        solver = pe_solver_create(&target_config, &deps);
        CHECK(solver != NULL, "target solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "exploitability-target run failed");
            CHECK(pe_solver_progress(solver, &target_progress) == PE_SOLVER_OK &&
                      target_progress.complete && target_progress.iteration == 1u,
                  "target stop did not complete at iteration one");
            CHECK(pe_solver_metrics(solver, &target_metrics) == PE_SOLVER_OK &&
                      target_metrics.exploitability_raw > 0.0 &&
                      target_metrics.exploitability_mbb_per_game <= 600.0,
                  "target metrics were not recorded (raw=%g mbb=%g)",
                  target_metrics.exploitability_raw,
                  target_metrics.exploitability_mbb_per_game);
            /* Issue #235: metrics carry the storage's memory accounting. The
               one-infoset solve must report exactly one infoset, non-zero
               storage bytes and a consistent bytes-per-infoset figure. */
            CHECK(target_metrics.storage_memory.total_infosets == 1u,
                  "storage memory reported %zu infosets, expected 1",
                  target_metrics.storage_memory.total_infosets);
            CHECK(target_metrics.storage_memory.storage_bytes > 0u &&
                      target_metrics.storage_memory.bytes_per_infoset > 0.0,
                  "storage memory reported no bytes");
            CHECK(fabs(target_metrics.storage_memory.bytes_per_infoset -
                       (double)target_metrics.storage_memory.storage_bytes /
                           (double)target_metrics.storage_memory.total_infosets) <
                      0.01,
                  "bytes_per_infoset does not follow from storage_bytes");
            pe_solver_destroy(solver);
        }
    }

    {
        static char measured_root;
        pe_solver_config_t measured_config = pe_solver_config_default();
        pe_solver_deps_t measured_deps = pe_solver_deps_default();
        pe_vector_game_t measured_game;
        pe_exploitability_vector_result_t direct = {0};
        pe_best_response_vector_config_t br_config =
            pe_best_response_vector_config_default();
        pe_metrics_t measured_metrics;

        memset(&measured_game, 0, sizeof(measured_game));
        measured_game.root = &measured_root;
        measured_game.user = &measured_root;
        measured_game.player_count = 2u;
        measured_game.combo_count = 1u;
        measured_game.is_terminal = terminal_one_step;
        measured_game.acting_player = acting_root;
        measured_game.action_count = actions_one_step;
        measured_game.infoset_key = key_one_step;
        measured_game.apply_action = apply_one_step;
        measured_game.terminal_values = values_one_step;
        measured_config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        measured_config.max_iterations = 2u;
        measured_config.exploitability_interval = 1u;
        measured_config.problem.expected_infosets = 1u;
        measured_config.problem.expected_actions = 2u;
        measured_config.problem.expected_combos = 1u;
        measured_deps.vector_game = &measured_game;

        CHECK(pe_exploitability_vector(&measured_game, &br_config, &direct) ==
                  PE_SOLVER_OK,
              "direct baseline exploitability failed");
        solver = pe_solver_create(&measured_config, &measured_deps);
        CHECK(solver != NULL, "metric solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "vector metric run failed");
            CHECK(pe_solver_metrics(solver, &measured_metrics) == PE_SOLVER_OK,
                  "vector metrics were not measured without a target");
            CHECK(fabs(measured_metrics.exploitability_raw -
                       direct.exploitability_raw) > 1e-12,
                  "vector metrics still measured the uniform policy");
            pe_solver_destroy(solver);
        }
    }
    {
        /* Issue #234: the worst-player target stops the loop too, and the
           measurement metadata stamps the iteration that produced it. */
        static char gap_target_root;
        pe_solver_config_t gap_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_progress_t gap_progress;
        pe_metrics_t gap_metrics;

        memset(&game, 0, sizeof(game));
        game.root = &gap_target_root;
        game.user = &gap_target_root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_one_step;
        game.acting_player = acting_root;
        game.action_count = actions_one_step;
        game.infoset_key = key_one_step;
        game.apply_action = apply_one_step;
        game.terminal_values = values_one_step;
        gap_config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        gap_config.max_iterations = 0u;
        gap_config.target_max_br_gap_mbb = 600.0;
        gap_config.exploitability_interval = 1u;
        gap_config.problem.expected_infosets = 1u;
        gap_config.problem.expected_actions = 2u;
        gap_config.problem.expected_combos = 1u;
        deps.vector_game = &game;
        solver = pe_solver_create(&gap_config, &deps);
        CHECK(solver != NULL, "gap-target solver creation failed");
        if (solver != NULL)
        {
            CHECK(pe_solver_run(solver) == PE_SOLVER_OK,
                  "max-br-gap target run failed");
            CHECK(pe_solver_progress(solver, &gap_progress) == PE_SOLVER_OK &&
                      gap_progress.complete && gap_progress.iteration == 1u,
                  "max-br-gap stop did not complete at iteration one");
            CHECK(pe_solver_metrics(solver, &gap_metrics) == PE_SOLVER_OK &&
                      gap_metrics.max_br_gap > 0.0 &&
                      gap_metrics.max_br_gap / gap_metrics.big_blind * 1000.0 <=
                          600.0 &&
                      gap_metrics.measurement_iteration == 1u &&
                      gap_metrics.sample_count == 0u &&
                      gap_metrics.br_mode == PE_BR_EXACT,
                  "gap-target metrics were not recorded "
                  "(max=%g iter=%llu)",
                  gap_metrics.max_br_gap,
                  (unsigned long long)gap_metrics.measurement_iteration);
            pe_solver_destroy(solver);
        }
    }
    return failures != 0;
}
