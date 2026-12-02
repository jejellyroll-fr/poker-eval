/* OUT-01: one trajectory per iteration with epsilon exploration. */

#include <poker_eval/solver/pe_outcome_traversal.h>
#include <poker_eval/solver/pe_storage.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>

static int is_terminal(const void *state, void *user)
{
    (void)user;
    return (uintptr_t)state >= 100u;
}

static int acting_player(const void *state, void *user)
{
    (void)state;
    (void)user;
    return 0;
}

static uint16_t action_count(const void *state, void *user)
{
    (void)user;
    return (uintptr_t)state == 10u ? 2u : 0u;
}

static uint64_t infoset_key(const void *state, void *user)
{
    (void)user;
    return (uint64_t)(uintptr_t)state;
}

static const void *apply_action(const void *state, uint16_t action, void *user)
{
    (void)user;
    if ((uintptr_t)state != 10u || action > 1u)
        return NULL;
    return (const void *)(uintptr_t)(action == 0u ? 100u : 110u);
}

static double action_probability(const void *state, uint64_t key,
                                 uint16_t action, void *user)
{
    (void)state;
    (void)key;
    (void)user;
    return action == 0u ? 0.2 : 0.8;
}

static double terminal_value(const void *state, int player, void *user)
{
    (void)user;
    if (player != 0)
        return 0.0;
    return (uintptr_t)state < 110u ? 1.0 : -1.0;
}

static int sample_chance(const void *state, pe_rng_t *rng,
                         pe_chance_sample_t *out)
{
    (void)state;
    (void)rng;
    (void)out;
    return 1;
}

static int average_is_terminal(const void *state, void *user)
{
    (void)user;
    return (uintptr_t)state >= 100u;
}

static int average_acting_player(const void *state, void *user)
{
    (void)user;
    return (uintptr_t)state == 10u ? 1 : 0;
}

static uint16_t average_action_count(const void *state, void *user)
{
    uintptr_t node = (uintptr_t)state;
    (void)user;
    return node == 10u || node == 20u || node == 30u ? 2u : 0u;
}

static uint64_t average_infoset_key(const void *state, void *user)
{
    (void)user;
    return (uintptr_t)state == 10u ? 10u : 20u;
}

static const void *average_apply_action(const void *state, uint16_t action,
                                        void *user)
{
    uintptr_t node = (uintptr_t)state;
    (void)user;
    if (action > 1u)
        return NULL;
    if (node == 10u)
        return (const void *)(uintptr_t)(action == 0u ? 20u : 30u);
    if (node == 20u || node == 30u)
        return (const void *)(uintptr_t)(100u + action);
    return NULL;
}

static double average_action_probability(const void *state, uint64_t key,
                                         uint16_t action, void *user)
{
    (void)key;
    (void)user;
    if ((uintptr_t)state == 10u)
        return action == 0u ? 0.1 : 0.9;
    return 0.5;
}

static double average_terminal_value(const void *state, int player, void *user)
{
    double value = (uintptr_t)state == 100u ? 1.0 : -1.0;
    (void)user;
    return player == 0 ? value : -value;
}

static int test_opponent_reach_does_not_weight_average(void)
{
    pe_external_game_t game = {0};
    pe_outcome_sampling_ctx_t ctx;
    pe_update_batch_t batch = {0};
    pe_storage_t *storage = pe_storage_create(2u);
    if (!storage)
        return 1;
    game.root = (const void *)(uintptr_t)10u;
    game.player_count = 2u;
    game.is_terminal = average_is_terminal;
    game.acting_player = average_acting_player;
    game.action_count = average_action_count;
    game.infoset_key = average_infoset_key;
    game.apply_action = average_apply_action;
    game.action_probability = average_action_probability;
    game.terminal_value = average_terminal_value;
    game.sample_chance = sample_chance;
    if (pe_outcome_sampling_ctx_init(&ctx, &game, pe_storage_ram_ops(),
                                     storage, 0, 1.0, 0x9876u) != 0)
    {
        pe_storage_destroy(storage);
        return 1;
    }
    for (int iteration = 0; iteration < 1000; ++iteration)
    {
        if (pe_outcome_sampling_run(&ctx, &batch) != 0 || batch.count != 2u ||
            fabs(batch.items[0].average_delta +
                 batch.items[1].average_delta - 2.0) > 1e-12)
        {
            fprintf(stderr,
                    "test_outcome_mccfr: opponent target reach biased "
                    "average-policy weight\n");
            pe_update_batch_destroy(&batch);
            pe_outcome_sampling_ctx_destroy(&ctx);
            pe_storage_destroy(storage);
            return 1;
        }
    }
    pe_update_batch_destroy(&batch);
    pe_outcome_sampling_ctx_destroy(&ctx);
    pe_storage_destroy(storage);
    return 0;
}

int main(void)
{
    pe_external_game_t game = {0};
    pe_outcome_sampling_ctx_t ctx;
    pe_update_batch_t batch = {0};
    pe_storage_t *storage = pe_storage_create(2u);
    double regrets[2] = {0.0, 0.0};
    double expected_utility = 0.2 * 1.0 + 0.8 * -1.0;
    double expected_regrets[2] = {1.0 - expected_utility,
                                   -1.0 - expected_utility};

    game.root = (const void *)(uintptr_t)10u;
    game.player_count = 1u;
    game.is_terminal = is_terminal;
    game.acting_player = acting_player;
    game.action_count = action_count;
    game.infoset_key = infoset_key;
    game.apply_action = apply_action;
    game.action_probability = action_probability;
    game.terminal_value = terminal_value;
    game.sample_chance = sample_chance;

    if (!storage || pe_outcome_sampling_ctx_init(
            &ctx, &game, pe_storage_ram_ops(), storage, 0, 0.2, 0x4321u) != 0)
    {
        fprintf(stderr, "test_outcome_mccfr: context setup failed\n");
        pe_storage_destroy(storage);
        return 1;
    }
    for (int iteration = 0; iteration < 10000; ++iteration)
    {
        if (pe_outcome_sampling_run(&ctx, &batch) != 0 || batch.count != 2u ||
            ctx.sampled_action_nodes != 1u)
        {
            fprintf(stderr, "test_outcome_mccfr: invalid trajectory\n");
            pe_update_batch_destroy(&batch);
            pe_outcome_sampling_ctx_destroy(&ctx);
            pe_storage_destroy(storage);
            return 1;
        }
        regrets[0] += batch.items[0].delta;
        regrets[1] += batch.items[1].delta;
        if (fabs(batch.items[0].average_delta +
                 batch.items[1].average_delta - 1.0) > 1e-12)
        {
            fprintf(stderr, "test_outcome_mccfr: average weight not conserved\n");
            pe_update_batch_destroy(&batch);
            pe_outcome_sampling_ctx_destroy(&ctx);
            pe_storage_destroy(storage);
            return 1;
        }
    }
    if (fabs(regrets[0] / 10000.0 - expected_regrets[0]) > 0.1 ||
        fabs(regrets[1] / 10000.0 - expected_regrets[1]) > 0.1)
    {
        fprintf(stderr,
                "test_outcome_mccfr: sampled mean differs from exact regret "
                "(mean %.3f/%.3f, expected %.3f/%.3f)\n",
                regrets[0] / 10000.0, regrets[1] / 10000.0,
                expected_regrets[0], expected_regrets[1]);
        pe_update_batch_destroy(&batch);
        pe_outcome_sampling_ctx_destroy(&ctx);
        pe_storage_destroy(storage);
        return 1;
    }
    if (regrets[0] <= 100.0 || regrets[1] >= -100.0 ||
        ctx.visited_nodes == 0u)
    {
        fprintf(stderr, "test_outcome_mccfr: estimator did not separate actions "
                        "(R %.3f/%.3f)\n", regrets[0], regrets[1]);
        pe_update_batch_destroy(&batch);
        pe_outcome_sampling_ctx_destroy(&ctx);
        pe_storage_destroy(storage);
        return 1;
    }
    printf("test_outcome_mccfr: epsilon outcome sampling passed (R %.3f/%.3f)\n",
           regrets[0], regrets[1]);
    pe_update_batch_destroy(&batch);
    pe_outcome_sampling_ctx_destroy(&ctx);
    pe_storage_destroy(storage);
    if (test_opponent_reach_does_not_weight_average() != 0)
        return 1;
    return 0;
}
