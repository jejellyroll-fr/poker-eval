/*
 * test_pe_traversal_vector.c - VEC-02: exact vector traversal skeleton
 */

#include <poker_eval/solver/pe_traversal.h>

#include <math.h>
#include <stdio.h>
#include <string.h>

static int failures;
static int terminal_calls;

#define CHECK(cond, ...)                                                   \
    do                                                                     \
    {                                                                      \
        if (!(cond))                                                       \
        {                                                                  \
            fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__);       \
            fprintf(stderr, __VA_ARGS__);                                 \
            fputc('\n', stderr);                                           \
            failures++;                                                    \
        }                                                                  \
    } while (0)

typedef struct
{
    int terminal;
    int action;
} toy_state_t;

static const toy_state_t TOY_ROOT = {0, -1};
static const toy_state_t TOY_LEAVES[2] = {{1, 0}, {1, 1}};

static int toy_is_terminal(const void *state, void *user)
{
    (void)user;
    return ((const toy_state_t *)state)->terminal;
}

static int toy_acting_player(const void *state, void *user)
{
    (void)state;
    (void)user;
    return 0;
}

static uint16_t toy_action_count(const void *state, void *user)
{
    (void)user;
    return ((const toy_state_t *)state)->terminal ? 0u : 2u;
}

static uint64_t toy_infoset_key(const void *state, void *user)
{
    (void)state;
    (void)user;
    return UINT64_C(42);
}

static int toy_strategy(const void *state, uint64_t infoset_key,
                        uint16_t action, pe_value_vec_t *out, void *user)
{
    size_t combo;
    (void)state;
    (void)user;
    if (infoset_key != UINT64_C(42) || action > 1u)
        return -1;
    for (combo = 0; combo < out->n; ++combo)
        out->v[combo] = action == 0u
                           ? (0.25 + 0.25 * (double)combo)
                           : (0.75 - 0.25 * (double)combo);
    return 0;
}

static const void *toy_apply_action(const void *state, uint16_t action,
                                    void *user)
{
    (void)state;
    (void)user;
    return action < 2u ? &TOY_LEAVES[action] : NULL;
}

static int toy_combo_compatible(const void *state, uint8_t player,
                                pe_combo_id_t player_combo, uint8_t opponent,
                                pe_combo_id_t opponent_combo, void *user)
{
    (void)state;
    (void)user;
    return player != opponent && player_combo != opponent_combo;
}

static int toy_terminal_values(const void *state, const pe_reach_vec_t *reach,
                               pe_value_vec_t *out_values,
                               uint8_t player_count, void *user)
{
    const toy_state_t *toy = (const toy_state_t *)state;
    size_t combo;
    (void)user;
    CHECK(player_count == 2u, "terminal callback saw %u players", player_count);
    CHECK(toy->action >= 0 && toy->action < 2,
          "terminal callback saw action %d", toy->action);
    CHECK(fabs(pe_vec_sum(&reach[0]) - 1.5) < 1e-12,
          "reach sum is %.17g, expected 1.5", pe_vec_sum(&reach[0]));
    CHECK(fabs(pe_vec_sum(&reach[1]) - 3.0) < 1e-12,
          "opponent reach sum is %.17g, expected 3", pe_vec_sum(&reach[1]));
    for (combo = 0; combo < out_values[0].n; ++combo)
    {
        out_values[0].v[combo] = toy->action == 0 ? 1.0 : -1.0;
        out_values[1].v[combo] = -out_values[0].v[combo];
    }
    terminal_calls++;
    return 0;
}

static int toy_terminal_values_unchecked(const void *state,
                                        const pe_reach_vec_t *reach,
                                        pe_value_vec_t *out_values,
                                        uint8_t player_count, void *user)
{
    const toy_state_t *toy = (const toy_state_t *)state;
    (void)reach;
    (void)user;
    if (player_count != 2u || toy->action < 0 || toy->action > 1)
        return -1;
    for (size_t combo = 0u; combo < out_values[0].n; ++combo)
    {
        out_values[0].v[combo] = toy->action == 0 ? 1.0 : -1.0;
        out_values[1].v[combo] = -out_values[0].v[combo];
    }
    return 0;
}

typedef struct
{
    unsigned calls;
    uint64_t expected_iteration;
    int fail;
} terminal_trace_probe_t;

static int toy_terminal_reach_observer(
    const void *state, const pe_reach_vec_t *reach, uint8_t player_count,
    double chance_reach, uint64_t iteration, void *user)
{
    terminal_trace_probe_t *probe = (terminal_trace_probe_t *)user;

    CHECK(state != NULL && reach != NULL && probe != NULL,
          "terminal reach observer received a null input");
    if (!state || !reach || !probe)
        return -1;
    CHECK(player_count == 2u, "reach observer saw %u players", player_count);
    CHECK(reach[0].n == 3u && reach[1].n == 3u,
          "reach observer saw widths %zu and %zu", reach[0].n, reach[1].n);
    CHECK(fabs(chance_reach - 1.0) < 1e-12,
          "reach observer saw chance reach %.17g", chance_reach);
    CHECK(iteration == probe->expected_iteration,
          "reach observer saw iteration %llu, expected %llu",
          (unsigned long long)iteration,
          (unsigned long long)probe->expected_iteration);
    CHECK(terminal_calls == (int)probe->calls,
          "reach observer did not run before terminal values");
    ++probe->calls;
    return probe->fail ? -1 : 0;
}

static void test_batch_lifetime(void)
{
    pe_update_batch_t batch = {0};
    pe_update_t update = {UINT64_C(7), 2u, 3u, 1.25, 0.0};

    CHECK(pe_update_batch_push(&batch, update) == 0, "batch push failed");
    CHECK(batch.count == 1u && batch.items[0].delta == 1.25,
          "batch push produced invalid item");
    pe_update_batch_clear(&batch);
    CHECK(batch.count == 0u && batch.capacity > 0u,
          "batch clear discarded reusable capacity");
    pe_update_batch_destroy(&batch);
    CHECK(batch.items == NULL && batch.capacity == 0u,
          "batch destroy did not release storage");
}

static void test_toy_tree(void)
{
    pe_vector_game_t game;
    pe_traversal_ctx_t ctx;
    pe_update_batch_t batch = {0};
    const pe_traversal_ops_t *ops = pe_traversal_full_vector_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    terminal_trace_probe_t trace = {0u, 7u, 0};
    void *storage = NULL;

    memset(&game, 0, sizeof(game));
    game.root = &TOY_ROOT;
    game.player_count = 2u;
    game.combo_count = 3u;
    game.is_terminal = toy_is_terminal;
    game.acting_player = toy_acting_player;
    game.action_count = toy_action_count;
    game.infoset_key = toy_infoset_key;
    game.strategy = toy_strategy;
    game.apply_action = toy_apply_action;
    game.terminal_values = toy_terminal_values;
    game.combo_compatible = toy_combo_compatible;

    CHECK(ops != NULL && strcmp(ops->name, "full_vector") == 0,
          "full-vector ops are unavailable");
    CHECK(pe_traversal_ctx_init(&ctx, &game) == 0, "context init failed");
    if (!ctx.initialized)
        return;
    CHECK(storage_ops != NULL && storage_ops->create(&storage, 1u) == 0,
          "storage init failed");
    if (storage == NULL)
    {
        pe_traversal_ctx_destroy(&ctx);
        return;
    }
    CHECK(pe_traversal_ctx_set_storage(&ctx, storage_ops, storage) == 0,
          "storage injection failed");
    ctx.on_terminal_reach = toy_terminal_reach_observer;
    ctx.terminal_reach_user = &trace;

    terminal_calls = 0;
    CHECK(ops->begin_iteration(&ctx, 7u) == 0, "begin failed");
    CHECK(ops->run_iteration(&ctx, &batch) == 0, "run failed");
    CHECK(ctx.visited_nodes == 3u, "visited %zu nodes, expected 3",
          ctx.visited_nodes);
    CHECK(ctx.terminal_nodes == 2u, "visited %zu terminals, expected 2",
          ctx.terminal_nodes);
    CHECK(terminal_calls == 2, "terminal callback called %d times", terminal_calls);
    CHECK(trace.calls == 2u,
          "terminal reach observer called %u times, expected 2", trace.calls);
    CHECK(batch.count == 0u && batch.soa.group_count == 1u &&
              batch.soa.value_count == 6u,
          "vector traversal did not emit one SoA infoset group");
    CHECK(fabs(batch.soa.deltas[0] - 3.0) < 1e-12 &&
              fabs(batch.soa.deltas[1] - 2.0) < 1e-12 &&
              fabs(batch.soa.deltas[2] - 1.0) < 1e-12 &&
              fabs(batch.soa.deltas[3] + 1.0) < 1e-12 &&
              fabs(batch.soa.deltas[4] + 2.0) < 1e-12 &&
              fabs(batch.soa.deltas[5] + 3.0) < 1e-12,
          "counterfactual reach did not use compatible opponent combos");
    CHECK(ctx.counters.vec_allocs == 0u,
          "small traversal escaped the reusable vector arena (%llu allocs)",
          (unsigned long long)ctx.counters.vec_allocs);
    CHECK(ops->end_iteration(&ctx, 7u) == 0, "end failed");
    CHECK(ops->end_iteration(&ctx, 8u) != 0,
          "end accepted a mismatched iteration");

    trace.expected_iteration = 9u;
    trace.fail = 1;
    CHECK(ops->begin_iteration(&ctx, 9u) == 0,
          "begin failed before observer-error check");
    CHECK(ops->run_iteration(&ctx, &batch) != 0,
          "terminal observer failure did not stop traversal");

    pe_update_batch_destroy(&batch);
    pe_traversal_ctx_destroy(&ctx);
    storage_ops->destroy(storage);
}

static void test_locked_strategy(void)
{
    pe_vector_game_t game;
    pe_traversal_ctx_t ctx;
    pe_update_batch_t batch = {0};
    const pe_traversal_ops_t *ops = pe_traversal_full_vector_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    void *storage = NULL;
    pe_infoset_id_t infoset;
    double *locked;

    memset(&game, 0, sizeof(game));
    game.root = &TOY_ROOT;
    game.player_count = 2u;
    game.combo_count = 3u;
    game.is_terminal = toy_is_terminal;
    game.acting_player = toy_acting_player;
    game.action_count = toy_action_count;
    game.infoset_key = toy_infoset_key;
    game.strategy = toy_strategy; /* A lock must take precedence over callbacks. */
    game.apply_action = toy_apply_action;
    game.terminal_values = toy_terminal_values_unchecked;
    game.combo_compatible = toy_combo_compatible;

    CHECK(pe_traversal_ctx_init(&ctx, &game) == 0, "locked context init failed");
    if (!ctx.initialized)
        return;
    CHECK(storage_ops->create(&storage, 1u) == 0,
          "locked storage init failed");
    if (storage == NULL)
    {
        pe_traversal_ctx_destroy(&ctx);
        return;
    }
    CHECK(pe_traversal_ctx_set_storage(&ctx, storage_ops, storage) == 0,
          "locked storage injection failed");
    infoset = storage_ops->resolve(storage, UINT64_C(42), 2u, 3u,
                                   PE_STREET_UNKNOWN);
    CHECK(infoset != PE_INFOSET_ID_INVALID,
          "could not resolve locked infoset");
    locked = storage_ops->values(storage, infoset, PE_VALUES_LOCKED, NULL);
    CHECK(locked != NULL, "could not allocate locked policy");
    if (!locked)
        goto cleanup;
    /* [action][combo], deliberately different from toy_strategy(). */
    locked[0] = 0.8; locked[1] = 0.4; locked[2] = 0.6;
    locked[3] = 0.2; locked[4] = 0.6; locked[5] = 0.4;
    CHECK(storage_ops->set_flags(storage, infoset, PE_INFOSET_LOCKED, 0u) == 0,
          "could not flag locked infoset");

    CHECK(ops->begin_iteration(&ctx, 1u) == 0,
          "locked iteration begin failed");
    CHECK(ops->run_iteration(&ctx, &batch) == 0,
          "valid locked policy was rejected");
    CHECK(batch.soa.group_count == 1u && batch.soa.value_count == 6u,
          "locked traversal did not emit one infoset group");
    if (batch.soa.value_count == 6u)
        for (size_t slot = 0u; slot < 6u; ++slot)
        {
            CHECK(fabs(batch.soa.average_deltas[slot] - locked[slot]) < 1e-12,
                  "locked average slot %zu is %.17g, expected %.17g", slot,
                  batch.soa.average_deltas[slot], locked[slot]);
            CHECK(fabs(batch.soa.deltas[slot]) < 1e-12,
                  "locked infoset emitted regret delta %.17g at slot %zu",
                  batch.soa.deltas[slot], slot);
        }
    CHECK(ops->end_iteration(&ctx, 1u) == 0,
          "locked iteration end failed");

    /* Impossible per-combo totals must fail closed instead of being normalized. */
    locked[0] = 0.9;
    locked[3] = 0.2;
    pe_update_batch_clear(&batch);
    CHECK(ops->begin_iteration(&ctx, 2u) == 0,
          "invalid-lock iteration begin failed");
    CHECK(ops->run_iteration(&ctx, &batch) != 0,
          "locked policy with a 1.1 probability sum was accepted");

cleanup:
    pe_update_batch_destroy(&batch);
    pe_traversal_ctx_destroy(&ctx);
    storage_ops->destroy(storage);
}

int main(void)
{
    test_batch_lifetime();
    test_toy_tree();
    test_locked_strategy();
    if (failures != 0)
    {
        fprintf(stderr, "test_pe_traversal_vector: %d failure(s)\n", failures);
        return 1;
    }
    puts("test_pe_traversal_vector: vector traversal skeleton is sound");
    return 0;
}
