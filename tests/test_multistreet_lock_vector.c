/*
 * Synthetic three-street regression for issue #789.
 * Original fixture and test, generated with AI assistance for this repository.
 * All utilities are incremental BB, with no rake. Player 0 chooses an
 * outside option or continues. Player 1's river fold/call policy is locked.
 */
#include <poker_eval/solver/pe_traversal.h>
#include <poker_eval/solver/pe_persist.h>
#include <poker_eval/solver/pe_regret.h>

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { FLOP, TURN, RIVER, RESPONSE, TAKE3, TAKE2, CHECK0, FOLD10, CALL10 };
static const int next[][2] = {
    {TAKE3, TURN}, {TAKE2, RIVER}, {CHECK0, RESPONSE}, {FOLD10, CALL10}
};
static const double payoff[] = {0, 0, 0, 0, 3, 2, 0, 10, -10};
static const int states[] = {FLOP, TURN, RIVER, RESPONSE, TAKE3, TAKE2,
                             CHECK0, FOLD10, CALL10};
typedef struct {
    double fold;
    int fail_terminal;
    int mutate_payoff;
    int skip_river;
    int force_continue;
    int force_action_enabled;
    int force_street;
    int force_action;
    const pe_storage_ops_t *store;
    void *storage;
} fixture_t;
static int failures;

#define CHECK(c, ...) do { if (!(c)) { \
    fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__); \
    fprintf(stderr, __VA_ARGS__); fputc('\n', stderr); ++failures; \
} } while (0)
#define NEAR(a, b) (fabs((a) - (b)) < 1e-9)

static int state_id(const void *state) { return *(const int *)state; }
static int terminal(const void *s, void *u) { (void)u; return state_id(s) >= TAKE3; }
static int player(const void *s, void *u)
{ (void)u; return state_id(s) == RESPONSE ? 1 : 0; }
static uint16_t actions(const void *s, void *u)
{ (void)u; return state_id(s) < TAKE3 ? 2u : 0u; }
static uint64_t key(const void *s, void *u)
{ (void)u; return (uint64_t)(100 + state_id(s)); }
static const void *step(const void *s, uint16_t a, void *u)
{
    fixture_t *f = u;
    if (state_id(s) >= TAKE3 || a > 1u) return NULL;
    if (f->skip_river && state_id(s) == TURN && a == 1u) return &states[CHECK0];
    return &states[next[state_id(s)][a]];
}
static int terminal_values(const void *s, const pe_reach_vec_t *r,
                           pe_value_vec_t *v, uint8_t n, void *u)
{
    fixture_t *f = u;
    (void)r;
    if (n != 2u || f->fail_terminal || state_id(s) < TAKE3) return -1;
    for (size_t c = 0; c < v[0].n; ++c) {
        v[0].v[c] = payoff[state_id(s)];
        if (f->mutate_payoff && state_id(s) == CALL10) v[0].v[c] += 5.0;
        v[1].v[c] = -v[0].v[c];
    }
    return 0;
}
/* Separate elementary reference; ties retain both actions. */
static void reference(double f, double q[3][2], double *root)
{
    q[2][0] = 0.0; q[2][1] = 20.0 * f - 10.0;
    q[1][0] = 2.0; q[1][1] = fmax(q[2][0], q[2][1]);
    q[0][0] = 3.0; q[0][1] = fmax(q[1][0], q[1][1]);
    *root = fmax(q[0][0], q[0][1]);
}
/* Deterministic except for an equal mixture at an indifferent decision. */
static int reference_policy(const void *s, uint64_t k, uint16_t a,
                            pe_value_vec_t *v, void *u)
{
    fixture_t *f = u;
    double q[3][2], root, p;
    int id = state_id(s);
    (void)k;
    reference(f->fold, q, &root);
    if (id == RESPONSE) p = a == 0 ? f->fold : 1.0 - f->fold;
    else if (id >= FLOP && id <= RIVER) {
        double d = q[id][1] - q[id][0];
        double p_continue = fabs(d) < 1e-10 ? 0.5 : (d > 0.0 ? 1.0 : 0.0);
        p = a == 0 ? 1.0 - p_continue : p_continue;
    } else return -1;
    v->v[0] = p;
    return 0;
}
static pe_vector_game_t game_for(fixture_t *f);
static void check_mutated_propagation(void)
{
    fixture_t f = {.fold = 0.8};
    pe_vector_game_t game = game_for(&f);
    pe_best_response_vector_config_t cfg = pe_best_response_vector_config_default();
    pe_exploitability_vector_result_t ev = {0};
    game.strategy = reference_policy;
    CHECK(pe_exploitability_vector(&game, &cfg, &ev) == PE_SOLVER_OK &&
          NEAR(ev.policy_value[0], 6.0), "baseline propagation");
    f.mutate_payoff = 1;
    CHECK(pe_exploitability_vector(&game, &cfg, &ev) == PE_SOLVER_OK &&
          !NEAR(ev.policy_value[0], 6.0), "river payoff mutation escaped");
    f.mutate_payoff = 0;
    f.skip_river = 1;
    CHECK(pe_exploitability_vector(&game, &cfg, &ev) == PE_SOLVER_OK &&
          !NEAR(ev.policy_value[0], 6.0), "skipped propagation escaped");
}

/* A fixed profile can avoid the locked path at the root. Forcing the
 * earlier continuation makes the same river lock relevant. */
static int off_path_policy(const void *s, uint64_t k, uint16_t a,
                           pe_value_vec_t *v, void *u)
{
    fixture_t *f = u;
    int id = state_id(s);
    double p0;
    (void)k;
    if (id == RESPONSE) p0 = f->fold;
    else if (id == FLOP) p0 = f->force_continue ? 0.0 : 1.0;
    else if (id == TURN || id == RIVER) p0 = 0.0;
    else return -1;
    v->v[0] = a == 0 ? p0 : 1.0 - p0;
    return 0;
}
static void check_unreachable_lock(void)
{
    const double folds[] = {0.55, 0.8};
    pe_best_response_vector_config_t cfg = pe_best_response_vector_config_default();
    for (size_t i = 0; i < sizeof(folds) / sizeof(folds[0]); ++i) {
        fixture_t f = {.fold = folds[i]};
        pe_vector_game_t game = game_for(&f);
        pe_exploitability_vector_result_t ev = {0};
        game.strategy = off_path_policy;
        CHECK(pe_exploitability_vector(&game, &cfg, &ev) == PE_SOLVER_OK,
              "fixed profile evaluation");
        CHECK(NEAR(ev.policy_value[0], 3.0), "unreachable lock changed root");
        /* Evaluate the legal deviation at the root with later actions fixed. */
        f.force_continue = 1;
        CHECK(pe_exploitability_vector(&game, &cfg, &ev) == PE_SOLVER_OK,
              "deviation evaluation");
        CHECK(NEAR(ev.policy_value[0], 20.0 * folds[i] - 10.0),
              "off-policy continuation did not use lock");
    }
}
/* The callback deliberately disagrees with the stored river lock.
   Evaluation uses reference_policy separately because it does not read storage. */
static int decoy_policy(const void *s, uint64_t k, uint16_t a,
                        pe_value_vec_t *v, void *u)
{
    if (state_id(s) == RESPONSE) {
        v->v[0] = a == 0 ? 0.123 : 0.877;
        return 0;
    }
    return reference_policy(s, k, a, v, u);
}
/* Measure each conditional action through the engine evaluator. The forced
   action is local to the selected street; later decisions retain the policy. */
static int forced_policy(const void *s, uint64_t k, uint16_t a,
                         pe_value_vec_t *v, void *u)
{
    fixture_t *f = u;
    if (f->force_action_enabled && state_id(s) == f->force_street) {
        v->v[0] = a == (uint16_t)f->force_action ? 1.0 : 0.0;
        return 0;
    }
    return reference_policy(s, k, a, v, u);
}
/* Evaluate the actually accumulated policy. A zero-reach average has no
   observations and falls back to uniform; it is never evidence of a decision. */
static int average_policy(const void *s, uint64_t k, uint16_t a,
                          pe_value_vec_t *v, void *u)
{
    fixture_t *f = u;
    pe_infoset_id_t id = f->store->find(f->storage, k);
    const double *weights;
    uint8_t flags = 0;
    (void)s;
    if (id == PE_INFOSET_ID_INVALID || a > 1u ||
        f->store->get_flags(f->storage, id, &flags)) return -1;
    weights = f->store->values_const(f->storage, id,
        flags & PE_INFOSET_LOCKED ? PE_VALUES_LOCKED : PE_VALUES_AVERAGE, NULL);
    if (!weights) return -1;
    v->v[0] = weights[0] + weights[1] > 0.0
        ? weights[a] / (weights[0] + weights[1]) : 0.5;
    return 0;
}
static pe_vector_game_t game_for(fixture_t *f)
{
    pe_vector_game_t g;
    memset(&g, 0, sizeof(g));
    g.root = &states[FLOP]; g.user = f; g.player_count = 2; g.combo_count = 1;
    g.is_terminal = terminal; g.acting_player = player; g.action_count = actions;
    g.infoset_key = key; g.apply_action = step; g.terminal_values = terminal_values;
    return g;
}
static int lock_response(const pe_storage_ops_t *ops, void *storage, double fold)
{
    pe_infoset_id_t id = ops->resolve(storage, 103u, 2u, 1u, PE_STREET_UNKNOWN);
    double *v;
    if (id == PE_INFOSET_ID_INVALID) return -1;
    v = ops->values(storage, id, PE_VALUES_LOCKED, NULL);
    if (!v) return -1;
    v[0] = fold; v[1] = 1.0 - fold;
    return ops->set_flags(storage, id, PE_INFOSET_LOCKED, 0u);
}
static const pe_update_group_t *group_for(const pe_update_batch_t *b,
                                         pe_infoset_id_t id)
{
    for (size_t i = 0; i < b->soa.group_count; ++i)
        if (b->soa.groups[i].infoset == id) return &b->soa.groups[i];
    return NULL;
}
static void check_reference(double fold)
{
    const pe_storage_ops_t *store = pe_storage_ram_ops();
    const pe_traversal_ops_t *ops = pe_traversal_full_vector_ops();
    pe_traversal_ctx_t ctx = {0};
    pe_update_batch_t batch = {0};
    fixture_t f = {.fold = fold};
    pe_vector_game_t game = game_for(&f);
    pe_best_response_vector_config_t brcfg = pe_best_response_vector_config_default();
    pe_exploitability_vector_result_t ev = {0};
    void *storage = NULL;
    double q[3][2], root;
    double gaps[3] = {0};
    reference(fold, q, &root);
    CHECK(store->create(&storage, 4u) == 0, "storage create");
    if (!storage) goto done;
    CHECK(lock_response(store, storage, fold) == 0, "lock response");
    game.strategy = decoy_policy;
    CHECK(pe_traversal_ctx_init(&ctx, &game) == 0, "context init");
    if (!ctx.initialized) goto done;
    CHECK(pe_traversal_ctx_set_storage(&ctx, store, storage) == 0, "set storage");
    CHECK(ops->begin_iteration(&ctx, 1u) == 0, "begin");
    CHECK(ops->run_iteration(&ctx, &batch) == 0, "traversal");
    CHECK(ctx.terminal_nodes == 5u, "expected five terminal leaves, got %zu", ctx.terminal_nodes);
    for (int street = FLOP; street <= RESPONSE; ++street) {
        pe_infoset_id_t id = store->find(storage, (uint64_t)(100 + street));
        const pe_update_group_t *g = group_for(&batch, id);
        CHECK(g && g->actions == 2 && g->combos == 1, "missing street %d", street);
        if (!g) continue;
        const double *d = batch.soa.deltas + g->offset;
        if (street <= RIVER) gaps[street] = d[1] - d[0];
        if (street == RESPONSE) {
            CHECK(NEAR(d[0], 0) && NEAR(d[1], 0), "locked regrets %.9g %.9g", d[0], d[1]);
        } else {
            double diff = q[street][1] - q[street][0];
            double d0 = diff > 1e-10 ? -diff : 0.0;
            double d1 = diff < -1e-10 ? diff : 0.0;
            CHECK(NEAR(d[0], d0) && NEAR(d[1], d1),
                  "F=%.3f street=%d regrets (%.9g,%.9g), expected (%.9g,%.9g)",
                  fold, street, d[0], d[1], d0, d1);
        }
    }
    CHECK(ops->end_iteration(&ctx, 1u) == 0, "end");
    /* Evaluate this exact policy through the independent engine evaluator.
       Off-path nodes above are checked even when root reach is zero. */
    pe_vector_game_t evaluated = game;
    evaluated.strategy = reference_policy;
    CHECK(pe_exploitability_vector(&evaluated, &brcfg, &ev) == PE_SOLVER_OK, "evaluate");
    CHECK(NEAR(ev.policy_value[0], root) && NEAR(ev.policy_value[1], -root),
          "F=%.3f root %.9g expected %.9g", fold, ev.policy_value[0], root);
    /* Optional machine-readable measurements for cross-repository checks.
       Each subtree is evaluated even when it has zero root-policy reach. */
    if (getenv("PE_WAVE1_EMIT")) {
        double measured[3] = {0};
        for (int street = FLOP; street <= RIVER; ++street) {
            pe_exploitability_vector_result_t sub = {0};
            evaluated.root = &states[street];
            CHECK(pe_exploitability_vector(&evaluated, &brcfg, &sub) == PE_SOLVER_OK,
                  "subtree evaluation failed");
            measured[street] = sub.policy_value[0];
        }
        printf("{\"fold\":%.17g,\"flop\":%.17g,\"turn\":%.17g,\"river\":%.17g}\n",
               fold, measured[FLOP], measured[TURN], measured[RIVER]);
    }
    if (getenv("PE_789_CONTROL_EMIT")) {
        double measured[3][2] = {{0}};
        evaluated.strategy = forced_policy;
        f.force_action_enabled = 1;
        for (int street = FLOP; street <= RIVER; ++street) {
            for (int action = 0; action < 2; ++action) {
                pe_exploitability_vector_result_t sub = {0};
                f.force_street = street;
                f.force_action = action;
                evaluated.root = &states[street];
                CHECK(pe_exploitability_vector(&evaluated, &brcfg, &sub) == PE_SOLVER_OK,
                      "forced action evaluation");
                measured[street][action] = sub.policy_value[0];
            }
        }
        f.force_action_enabled = 0;
        printf("CONTROL {\"fold\":%.17g,\"q\":[[%.17g,%.17g],[%.17g,%.17g],[%.17g,%.17g]],"
               "\"gaps\":[%.17g,%.17g,%.17g],\"root\":%.17g}\n", fold,
               measured[0][0], measured[0][1], measured[1][0], measured[1][1],
               measured[2][0], measured[2][1], gaps[0], gaps[1], gaps[2], ev.policy_value[0]);
    }
    /* Negative control: removing the flag must expose the decoy in
       the river action values and change the free ancestor update. */
    {
        pe_infoset_id_t response = store->find(storage, 103u);
        CHECK(store->set_flags(storage, response, 0u, PE_INFOSET_LOCKED) == 0,
              "remove lock");
        pe_update_batch_clear(&batch);
        CHECK(ops->begin_iteration(&ctx, 2u) == 0 &&
              ops->run_iteration(&ctx, &batch) == 0, "decoy traversal");
        const pe_update_group_t *river = group_for(&batch, store->find(storage, 102u));
        const pe_update_group_t *flop = group_for(&batch, store->find(storage, 100u));
        CHECK(river && flop, "negative control ancestors missing");
        if (river && flop) {
            const double *rd = batch.soa.deltas + river->offset;
            const double *fd = batch.soa.deltas + flop->offset;
            CHECK(NEAR(rd[1] - rd[0], 20.0 * 0.123 - 10.0),
                  "unlocked river did not use decoy");
            if (NEAR(fold, 0.8))
                CHECK(fabs((fd[1] - fd[0]) - (q[0][1] - q[0][0])) > 1.0,
                      "unlocked decoy did not change root action gap");
        }
        CHECK(ops->end_iteration(&ctx, 2u) == 0, "decoy end");
    }
done:
    pe_update_batch_destroy(&batch);
    pe_traversal_ctx_destroy(&ctx);
    if (storage) store->destroy(storage);
}

/* Execute actual regret-matching traversal and apply its raw updates.
   Average sums are kept separately from regrets and cleared on a new lock. */
static int iterate(pe_traversal_ctx_t *ctx, const pe_storage_ops_t *store,
                   void *storage, unsigned first, unsigned iterations)
{
    const pe_traversal_ops_t *ops = pe_traversal_full_vector_ops();
    pe_update_batch_t batch = {0};
    int rc = 0;
    for (unsigned it = 1; it <= iterations && rc == 0; ++it) {
        pe_update_batch_clear(&batch);
        if (ops->begin_iteration(ctx, (uint64_t)first + it - 1u) || ops->run_iteration(ctx, &batch) ||
            ops->end_iteration(ctx, (uint64_t)first + it - 1u)) { rc = -1; break; }
        for (size_t j = 0; j < batch.soa.group_count; ++j) {
            pe_update_group_t g = batch.soa.groups[j];
            double *regret = store->values(storage, g.infoset, PE_VALUES_REGRET, NULL);
            double *average = store->values(storage, g.infoset, PE_VALUES_AVERAGE, NULL);
            if (!regret || !average || g.actions != 2 || g.combos != 1) {
                rc = -1; break;
            }
            for (size_t k = 0; k < 2; ++k) {
                regret[k] += batch.soa.deltas[g.offset + k];
                average[k] += batch.soa.average_deltas[g.offset + k];
            }
        }
    }
    pe_update_batch_destroy(&batch);
    return rc;
}
static void check_resume(void)
{
    const pe_storage_ops_t *store = pe_storage_ram_ops();
    const pe_persist_ops_t *persist = pe_persist_checkpoint_ops();
    const char *path = "test_multistreet_lock_vector_checkpoint.bin";
    pe_persist_target_t target = {path, 789u, 1u, NULL, 0u};
    pe_persist_source_t source = {path, 789u, 1u, NULL, 0u, NULL};
    pe_solver_config_t config = pe_solver_config_default();
    fixture_t f = {.fold = 0.55};
    pe_vector_game_t game = game_for(&f);
    pe_traversal_ctx_t ctx = {0}, restored_ctx = {0}, fresh_ctx = {0};
    void *storage = NULL, *restored = NULL, *fresh = NULL;
    uint64_t iteration = 0;
    CHECK(store->create(&storage, 4u) == 0 && store->create(&restored, 4u) == 0,
          "create stores");
    if (!storage || !restored) goto done;
    CHECK(lock_response(store, storage, f.fold) == 0, "initial lock");
    CHECK(pe_traversal_ctx_init(&ctx, &game) == 0, "context init");
    if (!ctx.initialized) goto done;
    CHECK(pe_traversal_ctx_set_storage(&ctx, store, storage) == 0, "storage attach");
    CHECK(iterate(&ctx, store, storage, 1u, 100u) == 0, "baseline solve");
    CHECK(lock_response(store, storage, 0.8) == 0, "change lock");
    f.fold = 0.8;
    pe_infoset_id_t flop = store->find(storage, 100u);
    const double *old = store->values_const(storage, flop, PE_VALUES_AVERAGE, NULL);
    CHECK(old && old[0] + old[1] > 0.0, "baseline average missing");
    /* A river-only solve cannot update a previously saved ancestor. */
    {
        const double *r = store->values_const(storage, flop, PE_VALUES_REGRET, NULL);
        double saved_r[2] = {r ? r[0] : 0.0, r ? r[1] : 0.0};
        double saved_a[2] = {old ? old[0] : 0.0, old ? old[1] : 0.0};
        pe_vector_game_t river_game = game;
        pe_traversal_ctx_t river_ctx = {0};
        river_game.root = &states[RIVER];
        CHECK(pe_traversal_ctx_init(&river_ctx, &river_game) == 0, "river context");
        if (river_ctx.initialized) {
            CHECK(pe_traversal_ctx_set_storage(&river_ctx, store, storage) == 0, "river storage");
            CHECK(iterate(&river_ctx, store, storage, 101u, 20u) == 0, "river-only solve");
            r = store->values_const(storage, flop, PE_VALUES_REGRET, NULL);
            old = store->values_const(storage, flop, PE_VALUES_AVERAGE, NULL);
            CHECK(r && old && NEAR(r[0], saved_r[0]) && NEAR(r[1], saved_r[1]) &&
                  NEAR(old[0], saved_a[0]) && NEAR(old[1], saved_a[1]),
                  "river-only solve changed ancestor");
        }
        pe_traversal_ctx_destroy(&river_ctx);
    }
    /* Raw port writes do not invalidate historical averages. Detect the
       stale response average before resetting the affected profile. */
    {
        const double *history = store->values_const(storage, store->find(storage, 103u),
                                                    PE_VALUES_AVERAGE, NULL);
        CHECK(history && history[0] + history[1] > 0.0 &&
              fabs(history[0] / (history[0] + history[1]) - f.fold) > 0.1,
              "fixture failed to expose historical lock average");
    }
    {
        const double invalid[2] = {0.8, 0.8};
        const double policy[2] = {0.8, 0.2};
        const double *before = store->values_const(storage, flop, PE_VALUES_AVERAGE, NULL);
        double saved = before ? before[0] : 0.0;
        CHECK(pe_traversal_set_lock_and_reset(&ctx, 103u, invalid, 2u) != 0,
              "invalid policy accepted");
        CHECK(pe_traversal_set_lock_and_reset(&ctx, 999u, policy, 2u) != 0,
              "missing infoset accepted");
        before = store->values_const(storage, flop, PE_VALUES_AVERAGE, NULL);
        CHECK(before && NEAR(before[0], saved), "invalid change altered history");
        CHECK(pe_traversal_set_lock_and_reset(&ctx, 103u, policy, 2u) == 0,
              "lock and invalidate history");
        CHECK(ctx.iteration == 0u, "context iteration was not reset");
        for (int s = FLOP; s <= RESPONSE; ++s) {
            pe_infoset_id_t id = store->find(storage, (uint64_t)(100 + s));
            const double *r = store->values_const(storage, id, PE_VALUES_REGRET, NULL);
            const double *a = store->values_const(storage, id, PE_VALUES_AVERAGE, NULL);
            CHECK(r && a && r[0] == 0 && r[1] == 0 && a[0] == 0 && a[1] == 0,
                  "history survived at street %d", s);
        }
    }
    const double *cleared = store->values_const(storage, flop, PE_VALUES_AVERAGE, NULL);
    CHECK(cleared && cleared[0] == 0.0 && cleared[1] == 0.0, "stale average survived reset");
    CHECK(iterate(&ctx, store, storage, 1u, 1000u) == 0, "re-solve from flop");
    const double *avg = store->values_const(storage, flop, PE_VALUES_AVERAGE, NULL);
    CHECK(avg && avg[1] / (avg[0] + avg[1]) > 0.98, "flop did not adapt");
    pe_infoset_id_t turn = store->find(storage, 101u);
    pe_infoset_id_t river = store->find(storage, 102u);
    pe_infoset_id_t response = store->find(storage, 103u);
    const double *ta = store->values_const(storage, turn, PE_VALUES_AVERAGE, NULL);
    const double *ra = store->values_const(storage, river, PE_VALUES_AVERAGE, NULL);
    const double *rr = store->values_const(storage, response, PE_VALUES_REGRET, NULL);
    CHECK(ta && ta[1] / (ta[0] + ta[1]) > 0.98, "turn did not adapt");
    CHECK(ra && ra[1] / (ra[0] + ra[1]) > 0.98, "river did not adapt");
    CHECK(rr && rr[0] == 0.0 && rr[1] == 0.0, "locked regret accumulated");
    /* Reset-and-resolve must match a clean solve under the same lock. */
    CHECK(store->create(&fresh, 4u) == 0, "fresh storage");
    if (fresh) {
        CHECK(lock_response(store, fresh, f.fold) == 0, "fresh lock");
        CHECK(pe_traversal_ctx_init(&fresh_ctx, &game) == 0, "fresh context");
        if (fresh_ctx.initialized) {
            CHECK(pe_traversal_ctx_set_storage(&fresh_ctx, store, fresh) == 0, "fresh attach");
            CHECK(iterate(&fresh_ctx, store, fresh, 1u, 1000u) == 0, "clean solve");
            for (int s = FLOP; s <= RESPONSE; ++s) {
                pe_infoset_id_t a = store->find(storage, (uint64_t)(100 + s));
                pe_infoset_id_t b = store->find(fresh, (uint64_t)(100 + s));
                const double *x = store->values_const(storage, a, PE_VALUES_AVERAGE, NULL);
                const double *y = store->values_const(fresh, b, PE_VALUES_AVERAGE, NULL);
                CHECK(x && y && NEAR(x[0], y[0]) && NEAR(x[1], y[1]),
                      "reset differs from clean average at street %d", s);
            }
        }
    }
    {
        pe_vector_game_t evaluated = game;
        pe_best_response_vector_config_t brcfg = pe_best_response_vector_config_default();
        pe_exploitability_vector_result_t ev = {0};
        f.store = store; f.storage = storage;
        evaluated.strategy = average_policy;
        CHECK(pe_exploitability_vector(&evaluated, &brcfg, &ev) == PE_SOLVER_OK,
              "evaluate accumulated policy");
        CHECK(fabs(ev.policy_value[0] - 6.0) < 0.02,
              "accumulated root EV %.9g, expected near 6", ev.policy_value[0]);
    }
    CHECK(persist->save(NULL, &target, &config, store, storage, 1000u) == 0, "save");
    CHECK(persist->load(NULL, &source, &config, store, restored, &iteration) == 0, "load");
    CHECK(iteration == 1000u, "checkpoint iteration");
    CHECK(pe_traversal_ctx_init(&restored_ctx, &game) == 0, "restored context");
    if (!restored_ctx.initialized) goto done;
    CHECK(pe_traversal_ctx_set_storage(&restored_ctx, store, restored) == 0, "restored attach");
    CHECK(iterate(&ctx, store, storage, 1001u, 1u) == 0 &&
          iterate(&restored_ctx, store, restored, 1001u, 1u) == 0, "resume iteration");
    for (int s = FLOP; s <= RESPONSE; ++s) {
        pe_infoset_id_t a = store->find(storage, (uint64_t)(100 + s));
        pe_infoset_id_t b = store->find(restored, (uint64_t)(100 + s));
        for (int which = PE_VALUES_REGRET; which <= PE_VALUES_AVERAGE; ++which) {
            const double *x = store->values_const(storage, a, (pe_value_array_t)which, NULL);
            const double *y = store->values_const(restored, b, (pe_value_array_t)which, NULL);
            CHECK(x && y && NEAR(x[0], y[0]) && NEAR(x[1], y[1]), "resume differs street %d", s);
        }
    }
    CHECK(pe_traversal_set_lock_and_reset(&restored_ctx, 103u, NULL, 0u) == 0,
          "unlock and reset");
    CHECK(iterate(&restored_ctx, store, restored, 1u, 1u) == 0, "unlocked iteration");
    rr = store->values_const(restored, store->find(restored, 103u), PE_VALUES_REGRET, NULL);
    CHECK(rr && (fabs(rr[0]) > 1e-9 || fabs(rr[1]) > 1e-9), "unlock did not resume regret");
    {
        pe_update_batch_t batch = {0};
        const pe_traversal_ops_t *ops = pe_traversal_full_vector_ops();
        f.fail_terminal = 1;
        CHECK(ops->begin_iteration(&restored_ctx, 2000u) == 0, "cancel begin");
        CHECK(ops->run_iteration(&restored_ctx, &batch) != 0, "terminal cancellation ignored");
        pe_update_batch_destroy(&batch); /* Discard partial updates. */
        f.fail_terminal = 0;
    }
done:
    pe_traversal_ctx_destroy(&ctx);
    pe_traversal_ctx_destroy(&restored_ctx);
    pe_traversal_ctx_destroy(&fresh_ctx);
    if (fresh) store->destroy(fresh);
    if (storage) store->destroy(storage);
    if (restored) store->destroy(restored);
    remove(path);
}

static int combo_action_legal(uint64_t key, uint16_t action,
                              pe_combo_id_t combo, void *user)
{
    if (key != 103u || (user && combo == 0u)) return -1;
    return !(action == 1u && combo == 1u);
}

static int allow_lock_action(uint64_t key, uint16_t action,
                             pe_combo_id_t combo, void *user)
{
    (void)key; (void)action; (void)combo; (void)user;
    return 1;
}

static void check_combo_reset(pe_precision_mode_t precision)
{
    const pe_storage_ops_t *store = pe_storage_ram_ops();
    fixture_t f = {0};
    pe_vector_game_t game = game_for(&f);
    pe_traversal_ctx_t ctx = {0};
    void *storage = NULL;
    game.combo_count = 2;
    CHECK(store->create_configured &&
          store->create_configured(&storage, 2u, precision, 1e-6) == 0,
          "combo storage");
    if (!storage) return;
    pe_infoset_id_t first = store->resolve(storage, 103u, 2u, 2u, PE_STREET_UNKNOWN);
    pe_infoset_id_t other = store->resolve(storage, 202u, 2u, 2u, PE_STREET_UNKNOWN);
    CHECK(first != PE_INFOSET_ID_INVALID && other != PE_INFOSET_ID_INVALID, "combo ids");
    if (first == PE_INFOSET_ID_INVALID || other == PE_INFOSET_ID_INVALID) goto done;
    {
        double *v = store->values(storage, other, PE_VALUES_LOCKED, NULL);
        CHECK(v != NULL, "other lock span");
        if (!v) goto done;
        v[0] = 0.1; v[1] = 0.3; v[2] = 0.9; v[3] = 0.7;
        CHECK(store->set_flags(storage, other, PE_INFOSET_LOCKED, 0u) == 0, "other lock");
        for (int which = PE_VALUES_REGRET; which <= PE_VALUES_AVERAGE; ++which) {
            double *h = store->values(storage, first, (pe_value_array_t)which, NULL);
            CHECK(h != NULL, "history span");
            if (h) for (int i = 0; i < 4; ++i) h[i] = i + 1.0;
        }
    }
    CHECK(pe_traversal_ctx_init(&ctx, &game) == 0, "combo context");
    if (!ctx.initialized) goto done;
    CHECK(pe_traversal_ctx_set_storage(&ctx, store, storage) == 0, "combo attach");
    {
        const double policy[] = {0.8, 0.2, 0.2, 0.8};
        const double invalid[] = {0.8, 0.2, 0.2, 0.7};
        const double legal_policy[] = {0.8, 1.0, 0.2, 0.0};
        const double wrong_shape[] = {0.5, 0.5};
        const double *history = store->values_const(storage, first, PE_VALUES_REGRET, NULL);
        double saved_history = history ? history[0] : 0.0;
        CHECK(history && saved_history > 0.9, "seeded history");
        CHECK(store->resolve(storage, 303u, 2u, 1u, PE_STREET_UNKNOWN) !=
              PE_INFOSET_ID_INVALID, "mismatched infoset");
        CHECK(pe_traversal_set_lock_and_reset_checked(&ctx, 303u, wrong_shape, 2u,
                  allow_lock_action, NULL) != 0, "mismatched live combo count accepted");
        history = store->values_const(storage, first, PE_VALUES_REGRET, NULL);
        CHECK(history && history[0] == saved_history, "shape rejection reset history");
        CHECK(pe_traversal_set_lock_and_reset_checked(&ctx, 103u, policy, 4u,
                  combo_action_legal, NULL) != 0, "illegal combo action accepted");
        CHECK(pe_traversal_set_lock_and_reset_checked(&ctx, 103u, legal_policy, 4u,
                  NULL, NULL) != 0, "missing legality check accepted");
        CHECK(pe_traversal_set_lock_and_reset_checked(&ctx, 103u, legal_policy, 4u,
                  combo_action_legal, &ctx) != 0, "unknown legality accepted");
        history = store->values_const(storage, first, PE_VALUES_REGRET, NULL);
        CHECK(history && history[0] == saved_history, "failed legality check reset history");
        CHECK(pe_traversal_set_lock_and_reset_checked(&ctx, 103u, legal_policy, 4u,
                  combo_action_legal, NULL) == 0, "legal per-combo lock rejected");
        {
            const double *v = store->values_const(storage, first, PE_VALUES_LOCKED, NULL);
            CHECK(v && fabs(v[0] - 0.8) < 1e-3 && fabs(v[1] - 1.0) < 1e-3 &&
                  fabs(v[2] - 0.2) < 1e-3 && fabs(v[3]) < 1e-3,
                  "checked lock changed per-combo policy");
        }
        CHECK(pe_traversal_set_lock_and_reset_checked(&ctx, 103u, NULL, 0u,
                  NULL, NULL) == 0, "checked unlock");
        CHECK(pe_traversal_set_lock_and_reset(&ctx, 103u, invalid, 4u) != 0,
              "invalid combo row accepted");
        CHECK(pe_traversal_set_lock_and_reset(&ctx, 103u, policy, 4u) == 0,
              "combo lock reset");
        if (store->drop_recomputable)
            CHECK(store->drop_recomputable(storage, -1) == 0, "flush compact storage");
        const double *v = store->values_const(storage, first, PE_VALUES_LOCKED, NULL);
        const double *w = store->values_const(storage, other, PE_VALUES_LOCKED, NULL);
        CHECK(v && fabs(v[0] - 0.8) < 1e-3 && fabs(v[1] - 0.2) < 1e-3 &&
              fabs(v[2] - 0.2) < 1e-3 && fabs(v[3] - 0.8) < 1e-3, "combo policy");
        CHECK(w && fabs(w[0] - 0.1) < 1e-3 && fabs(w[1] - 0.3) < 1e-3 &&
              fabs(w[2] - 0.9) < 1e-3 && fabs(w[3] - 0.7) < 1e-3, "other policy changed");
        CHECK(v && fabs(v[0] + v[2] - 1) <= 1e-3 &&
              fabs(v[1] + v[3] - 1) <= 1e-3, "flushed lock exceeds precision bound");
        for (int which = PE_VALUES_REGRET; which <= PE_VALUES_AVERAGE; ++which) {
            const double *h = store->values_const(storage, first, (pe_value_array_t)which, NULL);
            CHECK(h && h[0] == 0 && h[1] == 0 && h[2] == 0 && h[3] == 0,
                  "combo history survived");
        }
        {
            const pe_traversal_ops_t *ops = pe_traversal_full_vector_ops();
            pe_update_batch_t batch = {0};
            CHECK(ops->begin_iteration(&ctx, 1u) == 0 &&
                  ops->run_iteration(&ctx, &batch) == 0 &&
                  ops->end_iteration(&ctx, 1u) == 0, "flushed lock traversal");
            pe_update_batch_destroy(&batch);
        }
    }
done:
    pe_traversal_ctx_destroy(&ctx);
    store->destroy(storage);
}
/* Revalidate policies read from storage even if they bypassed the checked
 * setter or came from a checkpoint with a different action mapping. */
static int live_lock_legal(const void *state, uint8_t actor_id,
                           uint16_t action, pe_combo_id_t combo, void *user)
{
    fixture_t *f = user;
    if (actor_id == 1u && state_id(state) == RESPONSE && action == 1u && combo == 1u)
        return f->force_action;
    return 1;
}

static void check_live_lock_legality(void)
{
    const pe_storage_ops_t *store = pe_storage_ram_ops();
    fixture_t f = {.fold = 0.8};
    pe_vector_game_t game = game_for(&f);
    pe_traversal_ctx_t ctx = {0};
    pe_update_batch_t batch = {0};
    const pe_traversal_ops_t *ops = pe_traversal_full_vector_ops();
    void *storage = NULL;
    game.combo_count = 2u;
    game.locked_action_legal = live_lock_legal;
    CHECK(store->create(&storage, 4u) == 0, "live legality store");
    if (!storage) return;
    pe_infoset_id_t id = store->resolve(storage, 103u, 2u, 2u, PE_STREET_UNKNOWN);
    double *policy = id == PE_INFOSET_ID_INVALID ? NULL :
        store->values(storage, id, PE_VALUES_LOCKED, NULL);
    CHECK(policy != NULL, "raw lock span");
    if (!policy) goto done;
    policy[0] = 0.8; policy[1] = 0.8;
    policy[2] = 0.2; policy[3] = 0.2;
    CHECK(store->set_flags(storage, id, PE_INFOSET_LOCKED, 0u) == 0, "raw lock");
    CHECK(pe_traversal_ctx_init(&ctx, &game) == 0, "live legality context");
    if (!ctx.initialized) goto done;
    CHECK(pe_traversal_ctx_set_storage(&ctx, store, storage) == 0, "live legality attach");
    CHECK(ops->begin_iteration(&ctx, 1u) == 0, "live legality begin");
    CHECK(ops->run_iteration(&ctx, &batch) != 0, "illegal stored action accepted");
    pe_update_batch_clear(&batch);
    f.force_action = -1;
    CHECK(ops->run_iteration(&ctx, &batch) != 0, "unknown stored legality accepted");
    pe_update_batch_clear(&batch);
    policy = store->values(storage, id, PE_VALUES_LOCKED, NULL);
    if (!policy) { CHECK(0, "lock span"); goto done; }
    policy[1] = 1.0; policy[3] = 0.0;
    CHECK(ops->run_iteration(&ctx, &batch) == 0, "zero probability rejected");
    pe_update_batch_clear(&batch);
    f.force_action = 1;
    policy = store->values(storage, id, PE_VALUES_LOCKED, NULL);
    if (!policy) { CHECK(0, "lock span"); goto done; }
    policy[1] = 0.8; policy[3] = 0.2;
    CHECK(ops->run_iteration(&ctx, &batch) == 0, "legal stored action rejected");
    CHECK(ops->end_iteration(&ctx, 1u) == 0, "live legality end");
done:
    pe_update_batch_destroy(&batch);
    pe_traversal_ctx_destroy(&ctx);
    store->destroy(storage);
}

static int fixed_test_strategy(const void *state, uint64_t key_id, uint16_t action,
                               pe_value_vec_t *out, void *user)
{
    fixture_t *f = user;
    (void)key_id;
    double first = state_id(state) == RESPONSE ? f->fold : 0.0;
    for (size_t c = 0; c < out->n; ++c)
        out->v[c] = action == 0u ? first : 1.0 - first;
    return 0;
}

static int fixed_test_combo(uint64_t key_id, uint8_t player_id,
                            uint32_t combo, void *user)
{
    fixture_t *f = user;
    if (f->fail_terminal) return -1;
    return key_id == 103u && player_id == 1u && combo == 1u;
}

/* Two private combos represent two shared cards. A player can hold either
   card, but the same card cannot be dealt to both players. */
static int fixed_test_compatible(const void *state, uint8_t player_id,
                                 pe_combo_id_t combo, uint8_t opponent,
                                 pe_combo_id_t opponent_combo, void *user)
{
    (void)state; (void)player_id; (void)opponent; (void)user;
    return combo != opponent_combo;
}

static void check_fixed_best_response(void)
{
    fixture_t f = {.fold = 0.8};
    pe_vector_game_t game = game_for(&f);
    pe_best_response_vector_config_t config = pe_best_response_vector_config_default();
    pe_best_response_vector_result_t free_br = {0}, fixed_br = {0};
    game.combo_count = 2u;
    game.strategy = fixed_test_strategy;
    CHECK(pe_best_response_vector_fixed(&game, 1u, &config, fixed_test_combo, &f,
                                        &fixed_br) != PE_SOLVER_OK,
          "shared-action game accepted a partial combo lock");
    game.combo_compatible = fixed_test_compatible;
    CHECK(pe_best_response_vector(&game, 1u, &config, &free_br) == PE_SOLVER_OK,
          "unrestricted response");
    CHECK(pe_best_response_vector_fixed(&game, 1u, &config, fixed_test_combo, &f,
                                        &fixed_br) == PE_SOLVER_OK, "fixed response");
    /* P0 always continues. P1 calls with combo 0 and follows the 80/20
       fold/call policy with combo 1. Values are +10 and -6 respectively. */
    CHECK(free_br.converged && fixed_br.converged &&
          NEAR(free_br.value, 10.0) && NEAR(fixed_br.value, 2.0),
          "fixed response values %.9g %.9g", free_br.value, fixed_br.value);
    CHECK(pe_best_response_vector_fixed(&game, 0u, &config, fixed_test_combo, &f,
                                        &fixed_br) == PE_SOLVER_OK &&
          NEAR(fixed_br.value, 6.0), "opponent policy not frozen");
    f.fail_terminal = 1;
    CHECK(pe_best_response_vector_fixed(&game, 1u, &config, fixed_test_combo, &f,
                                        &fixed_br) != PE_SOLVER_OK,
          "unknown fixed mask accepted");
    f.fail_terminal = 0;
    f.fold = 1.1;
    CHECK(pe_best_response_vector_fixed(&game, 1u, &config, fixed_test_combo, &f,
                                        &fixed_br) != PE_SOLVER_OK,
          "invalid fixed distribution accepted");
    game.strategy = NULL;
    CHECK(pe_best_response_vector_fixed(&game, 1u, &config, fixed_test_combo, &f,
                                        &fixed_br) == PE_SOLVER_ERR_INVALID_CONFIG,
          "missing fixed strategy accepted");
}

int main(void)
{
    const double folds[] = {0, .4, .49, .5, .51, .55, .59, .6, .61, .64, .65, .66, .7, .8, .9, 1};
    for (size_t i = 0; i < sizeof(folds) / sizeof(folds[0]); ++i) check_reference(folds[i]);
    check_mutated_propagation();
    check_unreachable_lock();
    check_resume();
    check_live_lock_legality();
    check_fixed_best_response();
    check_combo_reset(PE_PREC_F64);
    check_combo_reset(PE_PREC_F32);
    check_combo_reset(PE_PREC_FIXED16);
    check_combo_reset(PE_PREC_ADAPTIVE);
    if (failures) { fprintf(stderr, "%d failures\n", failures); return 1; }
    puts("multistreet lock vector: thresholds, reach, regrets and resume passed");
    return 0;
}
