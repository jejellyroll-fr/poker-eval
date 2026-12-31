/*
 * test_pe_traversal_vector.c - VEC-02: exact vector traversal skeleton
 */

#include <poker_eval/solver/pe_traversal.h>
#include <poker_eval/solver/pe_blockers.h>
#include <poker_eval/solver/pe_best_response.h>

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

/* Two-decision fixture for the aggregate-mass fast path: player 0 acts, then
 * player 1 acts on an infoset that depends on player 0's action. Ten combos
 * are the pairs of five cards; two combos are compatible when they share no
 * card. Terminal values are conditional on the owner's combo, as the PLO4
 * adapter's are, so the non-acting player's action weights matter. */
#define DUO_COMBOS 10u

typedef struct
{
    int depth;
    int first;
    int second;
} duo_state_t;

static const duo_state_t DUO_ROOT = {0, -1, -1};
static const duo_state_t DUO_MIDDLE[2] = {{1, 0, -1}, {1, 1, -1}};
static const duo_state_t DUO_LEAVES[2][2] = {
    {{2, 0, 0}, {2, 0, 1}}, {{2, 1, 0}, {2, 1, 1}}};
static unsigned duo_mass_calls;
/* 0 = normal, 1 = callback error, 2 = NaN, 3 = +Infinity. */
static int duo_bad_mass;
static mask_t duo_wide_masks[DUO_COMBOS];
static int duo_wide_enabled;
static pe_blockers_hu_mass_t duo_wide_context;

static mask_t duo_mask(pe_combo_id_t combo)
{
    unsigned index = 0u;
    if (duo_wide_enabled && combo < DUO_COMBOS)
        return duo_wide_masks[combo];
    for (unsigned a = 0u; a < 5u; ++a)
        for (unsigned b = a + 1u; b < 5u; ++b, ++index)
            if (index == combo)
                return (1u << a) | (1u << b);
    return 0u;
}

static int duo_wide_dead(const void *state, mask_t *dead, void *user)
{
    (void)state;
    (void)user;
    *dead = 0u;
    return 0;
}

static int duo_is_terminal(const void *state, void *user)
{
    (void)user;
    return ((const duo_state_t *)state)->depth == 2;
}

static int duo_acting_player(const void *state, void *user)
{
    (void)user;
    return ((const duo_state_t *)state)->depth;
}

static uint16_t duo_action_count(const void *state, void *user)
{
    (void)user;
    return ((const duo_state_t *)state)->depth == 2 ? 0u : 2u;
}

static uint64_t duo_infoset_key(const void *state, void *user)
{
    const duo_state_t *duo = (const duo_state_t *)state;
    (void)user;
    return duo->depth == 0 ? UINT64_C(1) : UINT64_C(10) + (uint64_t)duo->first;
}

static int duo_strategy(const void *state, uint64_t infoset_key,
                        uint16_t action, pe_value_vec_t *out, void *user)
{
    (void)state;
    (void)user;
    if (action > 1u)
        return -1;
    for (size_t combo = 0u; combo < out->n; ++combo)
    {
        double first = 0.15 + 0.07 * (double)combo +
                       0.05 * (double)(infoset_key % 3u);
        out->v[combo] = action == 0u ? first : 1.0 - first;
    }
    return 0;
}

static const void *duo_apply_action(const void *state, uint16_t action,
                                    void *user)
{
    const duo_state_t *duo = (const duo_state_t *)state;
    (void)user;
    if (action > 1u || duo->depth > 1)
        return NULL;
    return duo->depth == 0 ? (const void *)&DUO_MIDDLE[action]
                           : (const void *)&DUO_LEAVES[duo->first][action];
}

static int duo_combo_compatible(const void *state, uint8_t player,
                                pe_combo_id_t player_combo, uint8_t opponent,
                                pe_combo_id_t opponent_combo, void *user)
{
    (void)state;
    (void)user;
    return player != opponent &&
           (duo_mask(player_combo) & duo_mask(opponent_combo)) == 0u;
}

static double duo_payoff(pe_combo_id_t hero, pe_combo_id_t villain,
                         const duo_state_t *leaf)
{
    return (double)((hero * 7u + villain * 3u + (unsigned)leaf->first * 5u +
                     (unsigned)leaf->second * 11u) % 9u) - 4.0;
}

static int duo_terminal_values(const void *state, const pe_reach_vec_t *reach,
                               pe_value_vec_t *out_values,
                               uint8_t player_count, void *user)
{
    const duo_state_t *leaf = (const duo_state_t *)state;
    (void)user;
    if (player_count != 2u)
        return -1;
    for (uint8_t player = 0u; player < 2u; ++player)
        for (pe_combo_id_t combo = 0u; combo < DUO_COMBOS; ++combo)
        {
            double mass = 0.0;
            double value = 0.0;
            for (pe_combo_id_t other = 0u; other < DUO_COMBOS; ++other)
            {
                double weight;
                if ((duo_mask(combo) & duo_mask(other)) != 0u)
                    continue;
                weight = reach[1u - player].v[other];
                mass += weight;
                value += weight * (player == 0u
                                       ? duo_payoff(combo, other, leaf)
                                       : -duo_payoff(other, combo, leaf));
            }
            out_values[player].v[combo] = mass > 0.0 ? value / mass : 0.0;
        }
    return 0;
}

static int duo_combo_mass(const void *state, const pe_reach_vec_t *reach,
                          uint8_t player, pe_value_vec_t *out_mass,
                          void *user)
{
    (void)state;
    (void)user;
    if (player > 1u || out_mass->n != DUO_COMBOS)
        return -1;
    if (duo_bad_mass == 1)
        return -1;
    for (pe_combo_id_t combo = 0u; combo < DUO_COMBOS; ++combo)
    {
        /* Summed backwards, so the comparison below is not bit-for-bit by
           construction. */
        double mass = 0.0;
        for (pe_combo_id_t other = DUO_COMBOS; other-- > 0u;)
            if ((duo_mask(combo) & duo_mask(other)) == 0u)
                mass += reach[1u - player].v[other];
        out_mass->v[combo] = mass;
    }
    if (duo_bad_mass == 2)
        out_mass->v[0] = NAN;
    else if (duo_bad_mass == 3)
        out_mass->v[0] = INFINITY;
    ++duo_mass_calls;
    return 0;
}

static void duo_init_game(pe_vector_game_t *game, int with_mass)
{
    memset(game, 0, sizeof(*game));
    game->root = &DUO_ROOT;
    game->player_count = 2u;
    game->combo_count = DUO_COMBOS;
    game->is_terminal = duo_is_terminal;
    game->acting_player = duo_acting_player;
    game->action_count = duo_action_count;
    game->infoset_key = duo_infoset_key;
    game->strategy = duo_strategy;
    game->apply_action = duo_apply_action;
    game->terminal_values = duo_terminal_values;
    game->combo_compatible = duo_combo_compatible;
    game->combo_mass = with_mass == 2 ? pe_blockers_hu_combo_mass :
                       with_mass ? duo_combo_mass : NULL;
    game->user = with_mass == 2 ? &duo_wide_context : NULL;
}

static int duo_run(int with_mass, pe_update_batch_t *batch)
{
    pe_vector_game_t game;
    pe_traversal_ctx_t ctx;
    const pe_traversal_ops_t *ops = pe_traversal_full_vector_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    void *storage = NULL;
    int rc = -1;

    duo_init_game(&game, with_mass);

    if (pe_traversal_ctx_init(&ctx, &game) != 0)
        return -1;
    if (storage_ops->create(&storage, 3u) == 0 &&
        pe_traversal_ctx_set_storage(&ctx, storage_ops, storage) == 0 &&
        ops->begin_iteration(&ctx, 1u) == 0 &&
        ops->run_iteration(&ctx, batch) == 0 &&
        ops->end_iteration(&ctx, 1u) == 0)
        rc = 0;
    pe_traversal_ctx_destroy(&ctx);
    if (storage)
        storage_ops->destroy(storage);
    return rc;
}

static void test_wide_mass_vector(void)
{
    for (unsigned holes = 4u; holes <= 6u; ++holes)
    {
        pe_update_batch_t pairwise = {0}, wide = {0};
        pe_vector_game_t plain_game, wide_game;
        pe_exploitability_vector_result_t plain_br = {0}, wide_br = {0};
        pe_best_response_vector_config_t br_config = pe_best_response_vector_config_default();
        mask_t full = ((mask_t)1u << (2u * holes)) - 1u;
        for (size_t pair = 0u; pair < DUO_COMBOS / 2u; ++pair)
        {
            /* Distinct hands and their complements give nonzero legal mass. */
            mask_t mask = (((mask_t)1u << (holes - 1u)) - 1u) |
                          ((mask_t)1u << (holes - 1u + pair));
            duo_wide_masks[2u * pair] = mask;
            duo_wide_masks[2u * pair + 1u] = full ^ mask;
        }
        memset(&duo_wide_context, 0, sizeof(duo_wide_context));
        duo_wide_context.masks[0] = duo_wide_masks;
        duo_wide_context.masks[1] = duo_wide_masks;
        duo_wide_context.combo_count = DUO_COMBOS;
        duo_wide_context.dead_cards = duo_wide_dead;
        CHECK(pe_blockers_wide_workspace_bytes(DUO_COMBOS, holes,
              &duo_wide_context.max_workspace_bytes) == PE_SOLVER_OK,
              "wide workspace estimate failed");
        duo_wide_enabled = 1;
        CHECK(duo_run(0, &pairwise) == 0, "wide pairwise traversal failed");
        CHECK(duo_run(2, &wide) == 0, "wide mass traversal failed");
        CHECK(wide.soa.value_count == pairwise.soa.value_count && wide.soa.value_count > 0u,
              "wide traversal layout differs");
        if (wide.soa.value_count == pairwise.soa.value_count)
            for (size_t i = 0u; i < wide.soa.value_count; ++i)
            {
                CHECK(fabs(wide.soa.deltas[i] - pairwise.soa.deltas[i]) < 1e-10,
                      "wide regret differs at %zu", i);
                CHECK(fabs(wide.soa.average_deltas[i] - pairwise.soa.average_deltas[i]) < 1e-10,
                      "wide average differs at %zu", i);
            }
        duo_init_game(&plain_game, 0);
        duo_init_game(&wide_game, 2);
        CHECK(pe_exploitability_vector(&plain_game, &br_config, &plain_br) == PE_SOLVER_OK &&
              pe_exploitability_vector(&wide_game, &br_config, &wide_br) == PE_SOLVER_OK,
              "wide best response failed");
        for (unsigned p = 0u; p < 2u; ++p)
        {
            CHECK(fabs(plain_br.policy_value[p] - wide_br.policy_value[p]) < 1e-10,
                  "wide policy value differs for player %u", p);
            CHECK(fabs(plain_br.br_value[p] - wide_br.br_value[p]) < 1e-10,
                  "wide best response differs for player %u", p);
        }
        --duo_wide_context.max_workspace_bytes;
        {
            pe_update_batch_t rejected = {0};
            CHECK(duo_run(2, &rejected) != 0, "wide budget was ignored");
            pe_update_batch_destroy(&rejected);
        }
        duo_wide_enabled = 0;
        pe_update_batch_destroy(&pairwise);
        pe_update_batch_destroy(&wide);
    }
}

/* The aggregate callback must reproduce the pairwise walk: same regret and
 * average deltas at both decisions, including player 0's root regrets, which
 * read player 0's values through player 1's action weights. */
static void test_combo_mass_matches_pairwise(void)
{
    pe_update_batch_t pairwise = {0};
    pe_update_batch_t aggregate = {0};

    duo_mass_calls = 0u;
    CHECK(duo_run(0, &pairwise) == 0, "pairwise traversal failed");
    CHECK(duo_mass_calls == 0u, "pairwise run called combo_mass");
    CHECK(duo_run(1, &aggregate) == 0, "aggregate traversal failed");
    CHECK(duo_mass_calls > 0u, "aggregate run never called combo_mass");
    CHECK(pairwise.soa.group_count == 3u &&
              aggregate.soa.group_count == pairwise.soa.group_count &&
              aggregate.soa.value_count == pairwise.soa.value_count,
          "group layout differs: %zu/%zu groups, %zu/%zu values",
          (size_t)pairwise.soa.group_count, (size_t)aggregate.soa.group_count,
          (size_t)pairwise.soa.value_count, (size_t)aggregate.soa.value_count);
    if (aggregate.soa.value_count == pairwise.soa.value_count)
    {
        double largest = 0.0;
        for (size_t slot = 0u; slot < pairwise.soa.value_count; ++slot)
        {
            double scale = 1.0 + fabs(pairwise.soa.deltas[slot]);
            CHECK(fabs(aggregate.soa.deltas[slot] -
                       pairwise.soa.deltas[slot]) <= 1e-12 * scale,
                  "regret delta %zu: aggregate %.17g, pairwise %.17g", slot,
                  aggregate.soa.deltas[slot], pairwise.soa.deltas[slot]);
            CHECK(fabs(aggregate.soa.average_deltas[slot] -
                       pairwise.soa.average_deltas[slot]) <= 1e-12,
                  "average delta %zu: aggregate %.17g, pairwise %.17g", slot,
                  aggregate.soa.average_deltas[slot],
                  pairwise.soa.average_deltas[slot]);
            if (fabs(pairwise.soa.deltas[slot]) > largest)
                largest = fabs(pairwise.soa.deltas[slot]);
        }
        CHECK(largest > 0.1, "fixture produced no regret signal");
    }
    pe_update_batch_destroy(&pairwise);
    pe_update_batch_destroy(&aggregate);
}

static void test_combo_mass_rejects_failures(void)
{
    int mode;

    for (mode = 1; mode <= 3; ++mode)
    {
        pe_update_batch_t batch = {0};
        duo_bad_mass = mode;
        CHECK(duo_run(1, &batch) != 0,
              "bad combo_mass mode %d was not rejected", mode);
        pe_update_batch_destroy(&batch);
    }
    duo_bad_mass = 0;
}

/* Three-player game with one root decision.  Compatibility is pairwise
 * disjointness of tiny card masks.  Terminal values are +1 on action 0 and
 * -1 on action 1, so with the uniform strategy each root combo's regret
 * delta is half its exact compatible pair count. */
#define TRIO_COMBOS 4u

typedef struct
{
    int terminal;
} trio_state_t;

static const trio_state_t TRIO_ROOT = {0};
static const trio_state_t TRIO_LEAVES[2] = {{1}, {1}};

static unsigned trio_mask(pe_combo_id_t combo)
{
    static const unsigned masks[TRIO_COMBOS] = {
        (1u << 0) | (1u << 1),
        (1u << 2) | (1u << 3),
        (1u << 4) | (1u << 5),
        (1u << 1) | (1u << 2)
    };
    return combo < TRIO_COMBOS ? masks[combo] : 0u;
}

static int trio_is_terminal(const void *state, void *user)
{
    (void)user;
    return ((const trio_state_t *)state)->terminal;
}

static int trio_acting_player(const void *state, void *user)
{
    (void)state;
    (void)user;
    return 0;
}

static uint16_t trio_action_count(const void *state, void *user)
{
    (void)user;
    return ((const trio_state_t *)state)->terminal ? 0u : 2u;
}

static uint64_t trio_infoset_key(const void *state, void *user)
{
    (void)state;
    (void)user;
    return UINT64_C(77);
}

static int trio_strategy(const void *state, uint64_t infoset_key,
                         uint16_t action, pe_value_vec_t *out, void *user)
{
    (void)state;
    (void)user;
    if (infoset_key != UINT64_C(77) || action > 1u)
        return -1;
    for (size_t combo = 0u; combo < out->n; ++combo)
        out->v[combo] = 0.5;
    return 0;
}

static const void *trio_apply_action(const void *state, uint16_t action,
                                     void *user)
{
    (void)state;
    (void)user;
    return action < 2u ? (const void *)&TRIO_LEAVES[action] : NULL;
}

static int trio_combo_compatible(const void *state, uint8_t player,
                                 pe_combo_id_t player_combo,
                                 uint8_t opponent,
                                 pe_combo_id_t opponent_combo, void *user)
{
    (void)state;
    (void)user;
    return player != opponent &&
           (trio_mask(player_combo) & trio_mask(opponent_combo)) == 0u;
}

static int trio_terminal_values(const void *state,
                                const pe_reach_vec_t *reach,
                                pe_value_vec_t *out_values,
                                uint8_t player_count, void *user)
{
    (void)reach;
    (void)user;
    if (player_count != 3u)
        return -1;
    for (uint8_t player = 0u; player < 3u; ++player)
        for (pe_combo_id_t combo = 0u; combo < TRIO_COMBOS; ++combo)
            out_values[player].v[combo] =
                state == &TRIO_LEAVES[0] ? 1.0 : -1.0;
    return 0;
}

static unsigned trio_sabotage_calls;

static int trio_sabotage_mass(const void *state, const pe_reach_vec_t *reach,
                              uint8_t player, pe_value_vec_t *out_mass,
                              void *user)
{
    (void)state;
    (void)reach;
    (void)player;
    (void)user;
    for (size_t combo = 0u; combo < out_mass->n; ++combo)
        out_mass->v[combo] = 12345.0;
    ++trio_sabotage_calls;
    return 0;
}

static int trio_run(int with_mass, pe_update_batch_t *batch)
{
    pe_vector_game_t game;
    pe_traversal_ctx_t ctx;
    const pe_traversal_ops_t *ops = pe_traversal_full_vector_ops();
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    void *storage = NULL;
    int rc = -1;

    memset(&game, 0, sizeof(game));
    game.root = &TRIO_ROOT;
    game.player_count = 3u;
    game.combo_count = TRIO_COMBOS;
    game.is_terminal = trio_is_terminal;
    game.acting_player = trio_acting_player;
    game.action_count = trio_action_count;
    game.infoset_key = trio_infoset_key;
    game.strategy = trio_strategy;
    game.apply_action = trio_apply_action;
    game.terminal_values = trio_terminal_values;
    game.combo_compatible = trio_combo_compatible;
    game.combo_mass = with_mass ? trio_sabotage_mass : NULL;
    if (pe_traversal_ctx_init(&ctx, &game) != 0)
        return -1;
    if (storage_ops->create(&storage, 1u) == 0 &&
        pe_traversal_ctx_set_storage(&ctx, storage_ops, storage) == 0 &&
        ops->begin_iteration(&ctx, 1u) == 0 &&
        ops->run_iteration(&ctx, batch) == 0 &&
        ops->end_iteration(&ctx, 1u) == 0)
        rc = 0;
    pe_traversal_ctx_destroy(&ctx);
    if (storage)
        storage_ops->destroy(storage);
    return rc;
}

static void test_three_player_keeps_joint_compatibility(void)
{
    pe_update_batch_t plain = {0};
    pe_update_batch_t with_mass = {0};
    static const double expected[TRIO_COMBOS] = {2.0, 2.0, 2.0, 0.0};

    trio_sabotage_calls = 0u;
    CHECK(trio_run(0, &plain) == 0, "three-player pairwise traversal failed");
    CHECK(trio_run(1, &with_mass) == 0,
          "three-player traversal with a combo_mass callback failed");
    CHECK(trio_sabotage_calls == 0u,
          "three-player traversal called the heads-up combo_mass callback");
    CHECK(plain.soa.group_count == 1u && plain.soa.value_count == 8u,
          "three-player batch layout %zu groups, %zu values",
          (size_t)plain.soa.group_count, (size_t)plain.soa.value_count);
    CHECK(with_mass.soa.value_count == plain.soa.value_count,
          "three-player callback changed the batch layout");
    if (plain.soa.value_count == 8u && with_mass.soa.value_count == 8u)
    {
        for (size_t combo = 0u; combo < TRIO_COMBOS; ++combo)
        {
            CHECK(fabs(plain.soa.deltas[combo] - expected[combo]) < 1e-12,
                  "three-player combo %zu action 0 delta %.17g", combo,
                  plain.soa.deltas[combo]);
            CHECK(fabs(plain.soa.deltas[TRIO_COMBOS + combo] +
                       expected[combo]) < 1e-12,
                  "three-player combo %zu action 1 delta %.17g", combo,
                  plain.soa.deltas[TRIO_COMBOS + combo]);
            CHECK(fabs(with_mass.soa.deltas[combo] - plain.soa.deltas[combo]) <
                      1e-12,
                  "three-player combo %zu changed with callback", combo);
        }
        for (size_t slot = 0u; slot < 8u; ++slot)
            CHECK(fabs(plain.soa.average_deltas[slot] - 0.5) < 1e-12,
                  "three-player average delta %zu", slot);
    }
    pe_update_batch_destroy(&plain);
    pe_update_batch_destroy(&with_mass);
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

/* Lock only player 1 after root action 0. The sibling and the free
   ancestor must still emit their own counterfactual updates. */
static int duo_lock_run(int enable, double root_delta[2 * DUO_COMBOS],
                        double sibling_delta[2 * DUO_COMBOS],
                        double locked_delta[2 * DUO_COMBOS])
{
    pe_vector_game_t game = {0};
    pe_traversal_ctx_t ctx;
    pe_update_batch_t batch = {0};
    const pe_storage_ops_t *store = pe_storage_ram_ops();
    const pe_traversal_ops_t *ops = pe_traversal_full_vector_ops();
    void *storage = NULL;
    int result = -1;
    game.root = &DUO_ROOT;
    game.player_count = 2u;
    game.combo_count = DUO_COMBOS;
    game.is_terminal = duo_is_terminal;
    game.acting_player = duo_acting_player;
    game.action_count = duo_action_count;
    game.infoset_key = duo_infoset_key;
    game.strategy = duo_strategy;
    game.apply_action = duo_apply_action;
    game.terminal_values = duo_terminal_values;
    game.combo_compatible = duo_combo_compatible;
    if (pe_traversal_ctx_init(&ctx, &game) != 0)
        return -1;
    if (store->create(&storage, 3u) != 0 ||
        pe_traversal_ctx_set_storage(&ctx, store, storage) != 0)
        goto cleanup;
    if (enable)
    {
        pe_infoset_id_t id = store->resolve(storage, UINT64_C(10), 2u,
                                           DUO_COMBOS, PE_STREET_UNKNOWN);
        double *policy = store->values(storage, id, PE_VALUES_LOCKED, NULL);
        if (!policy || store->set_flags(storage, id, PE_INFOSET_LOCKED, 0u) != 0)
            goto cleanup;
        for (size_t c = 0u; c < DUO_COMBOS; ++c)
        {
            policy[c] = 1.0;
            policy[DUO_COMBOS + c] = 0.0;
        }
    }
    if (ops->begin_iteration(&ctx, 1u) != 0 ||
        ops->run_iteration(&ctx, &batch) != 0 ||
        ops->end_iteration(&ctx, 1u) != 0)
        goto cleanup;
    {
        pe_infoset_id_t ids[3] = {store->find(storage, UINT64_C(1)),
                                 store->find(storage, UINT64_C(11)),
                                 store->find(storage, UINT64_C(10))};
        double *outputs[3] = {root_delta, sibling_delta, locked_delta};
        unsigned found = 0u;
        for (size_t g = 0u; g < batch.soa.group_count; ++g)
            for (unsigned k = 0u; k < 3u; ++k)
                if (batch.soa.groups[g].infoset == ids[k] &&
                    batch.soa.groups[g].actions == 2u &&
                    batch.soa.groups[g].combos == DUO_COMBOS)
                {
                    memcpy(outputs[k], batch.soa.deltas + batch.soa.groups[g].offset,
                           2u * DUO_COMBOS * sizeof(double));
                    found |= 1u << k;
                }
        if (found != 7u)
            goto cleanup;
    }
    result = 0;
cleanup:
    pe_update_batch_destroy(&batch);
    pe_traversal_ctx_destroy(&ctx);
    if (storage)
        store->destroy(storage);
    return result;
}

static void test_locked_descendant(void)
{
    double root_before[2 * DUO_COMBOS], sibling_before[2 * DUO_COMBOS];
    double child_before[2 * DUO_COMBOS], root_after[2 * DUO_COMBOS];
    double sibling_after[2 * DUO_COMBOS], child_after[2 * DUO_COMBOS];
    double change = 0.0, free_signal = 0.0;
    CHECK(duo_lock_run(0, root_before, sibling_before, child_before) == 0,
          "unlocked descendant traversal failed");
    CHECK(duo_lock_run(1, root_after, sibling_after, child_after) == 0,
          "locked descendant traversal failed");
    for (pe_combo_id_t h = 0u; h < DUO_COMBOS; ++h)
    {
        double value[2] = {0.0, 0.0}, mass = 0.0;
        double root_prob = 0.15 + 0.07 * (double)h + 0.05;
        for (pe_combo_id_t v = 0u; v < DUO_COMBOS; ++v)
        {
            if ((duo_mask(h) & duo_mask(v)) != 0u)
                continue;
            mass += 1.0;
            value[0] += duo_payoff(h, v, &DUO_LEAVES[0][0]);
            double prob = 0.15 + 0.07 * (double)v + 0.05 * (double)(UINT64_C(11) % 3u);
            value[1] += prob * duo_payoff(h, v, &DUO_LEAVES[1][0]) +
                        (1.0 - prob) * duo_payoff(h, v, &DUO_LEAVES[1][1]);
        }
        double node = root_prob * value[0] + (1.0 - root_prob) * value[1];
        for (unsigned a = 0u; a < 2u; ++a)
        {
            size_t slot = (size_t)a * DUO_COMBOS + h;
            CHECK(fabs(root_after[slot] - (value[a] - node)) < 1e-10,
                  "free ancestor slot %zu has wrong counterfactual delta", slot);
            CHECK(fabs(child_after[slot]) < 1e-12,
                  "locked descendant slot %zu accumulated regret", slot);
            CHECK(fabs(sibling_after[slot] - sibling_before[slot]) < 1e-10,
                  "sibling slot %zu changed under unrelated lock", slot);
            change += fabs(root_after[slot] - root_before[slot]);
            free_signal += fabs(sibling_after[slot]);
        }
        CHECK(mass > 0.0, "fixture has no compatible opponent");
    }
    CHECK(change > 1e-8, "locking the descendant did not affect ancestor regrets");
    CHECK(free_signal > 1e-8, "unlocked sibling emitted no regrets");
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

    /* Invalid per-combo policies must fail closed, including non-finite
       values, illegal probabilities and missing mass in a single column. */
    {
        const double invalid[][2] = {
            {0.9, 0.2}, {NAN, 0.2}, {INFINITY, 0.2},
            {-0.1, 1.1}, {1.1, -0.1}, {0.0, 0.0}
        };
        for (size_t case_id = 0u; case_id < sizeof(invalid) / sizeof(invalid[0]);
             ++case_id)
        {
            locked[0] = invalid[case_id][0];
            locked[3] = invalid[case_id][1];
            pe_update_batch_clear(&batch);
            CHECK(ops->begin_iteration(&ctx, 2u) == 0,
                  "invalid-lock iteration begin failed");
            CHECK(ops->run_iteration(&ctx, &batch) != 0,
                  "invalid locked column %zu was accepted", case_id);
        }
    }

    /* A storage port with no flag reader cannot establish whether a policy
       is locked. An advertised locked array must also be readable. */
    {
        pe_storage_ops_t incomplete = *storage_ops;
        incomplete.get_flags = NULL;
        CHECK(pe_traversal_ctx_set_storage(&ctx, &incomplete, storage) != 0,
              "storage without a flag reader was accepted");
        incomplete = *storage_ops;
        incomplete.values_const = NULL;
        CHECK(pe_traversal_ctx_set_storage(&ctx, &incomplete, storage) != 0,
              "storage advertising locks without a reader was accepted");
        incomplete = *storage_ops;
        incomplete.value_arrays &= (uint8_t)~(1u << PE_VALUES_LOCKED);
        incomplete.get_flags = NULL;
        incomplete.values_const = NULL;
        CHECK(pe_traversal_ctx_set_storage(&ctx, &incomplete, storage) == 0,
              "unlocked-only legacy port was rejected");
        incomplete = *storage_ops;
        incomplete.value_arrays &= (uint8_t)~(1u << PE_VALUES_LOCKED);
        CHECK(pe_traversal_ctx_set_storage(&ctx, &incomplete, storage) == 0,
              "unlocked-only storage could not be injected");
        locked[0] = 0.8;
        locked[3] = 0.2;
        pe_update_batch_clear(&batch);
        CHECK(ops->begin_iteration(&ctx, 3u) == 0,
              "unsupported-lock iteration begin failed");
        CHECK(ops->run_iteration(&ctx, &batch) != 0,
              "unadvertised locked array was accepted");
        CHECK(pe_traversal_ctx_set_storage(&ctx, storage_ops, storage) == 0,
              "restoring storage failed");
    }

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
    test_locked_descendant();
    test_combo_mass_matches_pairwise();
    test_wide_mass_vector();
    test_combo_mass_rejects_failures();
    test_three_player_keeps_joint_compatibility();
    if (failures != 0)
    {
        fprintf(stderr, "test_pe_traversal_vector: %d failure(s)\n", failures);
        return 1;
    }
    puts("test_pe_traversal_vector: vector traversal skeleton is sound");
    return 0;
}
