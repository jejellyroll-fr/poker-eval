#include <poker_eval/economics/bounty.h>
#include <poker_eval/engine/solvers/cfr/tournament_utility.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "check failed at %d: %s\n", __LINE__, #x); return 1; } } while (0)
static int near(double a, double b) { return fabs(a - b) < 1e-8; }
static int final_stacks(cfr_game_t *game, uint64_t key, int32_t *out, void *user)
{
    const pe_tournament_terminal_t *terminals = game->game_data;
    (void)user;
    if (key >= 2 || !terminals || !out) return -1;
    memcpy(out, terminals[key].stacks, (size_t)game->num_players * sizeof(*out));
    return 0;
}

static int terminal_state(cfr_game_t *game, uint64_t key, void *user)
{ (void)game; (void)key; (void)user; return 1; }
static int terminal_player(cfr_game_t *game, uint64_t key, void *user)
{ (void)game; (void)key; (void)user; return 0; }
static int failed_stacks(cfr_game_t *game, uint64_t key, int32_t *out, void *user)
{ (void)game; (void)key; (void)out; (void)user; return -1; }
static int indexed_terminal(cfr_game_t *game, uint64_t key, void *user)
{ (void)game; (void)user; return key < 2; }
static int indexed_chance(cfr_game_t *game, uint64_t key, void *user)
{ (void)game; (void)user; return key == 2; }
static int indexed_outcomes(cfr_game_t *game, uint64_t key, void *user)
{ (void)game; (void)key; (void)user; return 2; }
static double indexed_weight(cfr_game_t *game, uint64_t key, int outcome, void *user)
{ (void)game; (void)key; (void)user; return outcome == 0 ? 1.0 : 3.0; }
static uint64_t indexed_deal(cfr_game_t *game, uint64_t key, int outcome, void *user)
{ (void)game; (void)key; (void)user; return (uint64_t)outcome; }
static double legacy_value(cfr_game_t *game, uint64_t key, int player, void *user)
{ (void)game; (void)key; (void)player; (void)user; return 999; }

int main(void)
{
    const double payouts[] = {60, 30, 10};
    pe_bounty_input_t bounty = {0};
    pe_bounty_result_t reward;
    pe_tournament_terminal_t terminal[2] = {0};
    pe_tournament_utility_t result, unchanged;
    pe_cfr_tournament_context_t *context;
    pe_tournament_conditions_t conditions = {1, {{1, 2, 1}}, "USD"};
    cfr_game_t game = {0};
    bounty.num_players = 4;
    bounty.mode = PE_BOUNTY_PROGRESSIVE;
    bounty.cash_fraction = 0.5;
    bounty.stacks_before[0] = 100; bounty.stacks_before[1] = 80;
    bounty.stacks_before[2] = 50; bounty.stacks_before[3] = 50;
    bounty.stacks_after[0] = 180; bounty.stacks_after[1] = 100;
    bounty.bounty_before[2] = 30; bounty.bounty_before[3] = 40;
    bounty.knockout_share[2][0] = 0.5; bounty.knockout_share[2][1] = 0.5;
    bounty.knockout_share[3][0] = 1;
    CHECK(pe_bounty_apply(&bounty, &reward) == 0);
    terminal[0].num_players = 4;
    terminal[0].stacks[0] = 180; terminal[0].stacks[1] = 100;
    terminal[0].finish_position[2] = 3; terminal[0].finish_position[3] = 4;
    memcpy(terminal[0].cash_reward, reward.cash_reward, sizeof(reward.cash_reward));
    CHECK(pe_tournament_terminal_evaluate(&terminal[0], payouts, 3, &result) == 0);
    CHECK(near(result.prize_ev[0], 345.0 / 7.0) && near(result.prize_ev[1], 285.0 / 7.0));
    CHECK(near(result.prize_ev[2], 10) && near(result.prize_ev[3], 0));
    CHECK(near(result.bounty_ev[0], 27.5) && near(result.bounty_ev[1], 7.5));
    CHECK(near(result.total[0], 345.0 / 7.0 + 27.5));
    terminal[1] = terminal[0];
    terminal[1].finish_position[3] = 3;
    memset(&unchanged, 0x5a, sizeof(unchanged));
    result = unchanged;
    CHECK(pe_tournament_terminal_evaluate(&terminal[1], payouts, 3, &result) != 0);
    CHECK(memcmp(&result, &unchanged, sizeof(result)) == 0);
    terminal[1] = terminal[0];
    CHECK(pe_cfr_tournament_context_create(terminal, 2, payouts, 3, &conditions) == NULL);
    terminal[1].stacks[0] = 200; terminal[1].stacks[1] = 80;
    terminal[0].eligible_mask = terminal[1].eligible_mask = 3;
    context = pe_cfr_tournament_context_create(terminal, 2, payouts, 3, &conditions);
    CHECK(context != NULL);
    {
        const pe_tournament_utility_t *snapshot = pe_cfr_tournament_lookup(context, terminal[0].stacks, 4);
        double original = terminal[0].cash_reward[0];
        terminal[0].cash_reward[0] += 100.0;
        CHECK(snapshot && near(snapshot->total[0], 345.0 / 7.0 + 27.5));
        terminal[0].cash_reward[0] = original;
        conditions.currency[0] = 'u';
        CHECK(pe_cfr_tournament_context_create(terminal, 2, payouts, 3, &conditions) == NULL);
        conditions.currency[0] = 'U';
        conditions.levels[0].big_blind = 0;
        CHECK(pe_cfr_tournament_context_create(terminal, 2, payouts, 3, &conditions) == NULL);
        conditions.levels[0].big_blind = 2;
    }
    CHECK(pe_cfr_set_tournament_utility(&game, context) != 0);
    game.num_players = 4;
    game.get_final_stacks = final_stacks;
    CHECK(pe_cfr_set_tournament_utility(&game, context) == 0);
    CHECK(game.utility.is_non_linear && game.utility.utility_fn);
    CHECK(near(game.utility.utility_fn(terminal[0].stacks, 4, 0, game.utility.user_data),
               345.0 / 7.0 + 27.5));
    CHECK(pe_cfr_tournament_lookup(context, terminal[1].stacks, 4) != NULL);
    {
        const int32_t unknown[] = {70, 70, 70, 70};
        CHECK(pe_cfr_tournament_lookup(context, unknown, 4) == NULL);
    }
    {
        pe_tournament_terminal_t no_bounty = {0};
        icm_input_t input = {0};
        icm_result_t reference = {0};
        no_bounty.num_players = input.num_players = input.num_payouts = 3;
        no_bounty.stacks[0] = 50; no_bounty.stacks[1] = 30; no_bounty.stacks[2] = 20;
        for (int p = 0; p < 3; ++p) {
            input.stacks[p] = no_bounty.stacks[p];
            input.payouts[p] = payouts[p];
        }
        CHECK(pe_icm_calculate(&input, &reference) == 0);
        CHECK(pe_tournament_terminal_evaluate(&no_bounty, payouts, 3, &result) == 0);
        for (int p = 0; p < 3; ++p) {
            CHECK(near(result.prize_ev[p], reference.icm_ev[p]));
            CHECK(near(result.bounty_ev[p], 0) && near(result.total[p], reference.icm_ev[p]));
        }
    }
    {
        cfr_storage_t *storage = cfr_storage_create();
        cfr_config_t config = {0};
        cfr_policy_value_result_t values;
        CHECK(storage != NULL);
        game.is_terminal = terminal_state;
        game.current_player = terminal_player;
        game.get_utility = legacy_value;
        game.game_data = terminal;
        config.max_iterations = 1;
        CHECK(cfr_solve(&game, storage, &config, NULL) >= 0);
        CHECK(cfr_compute_policy_values_detailed(&game, storage, terminal, &values) == 0);
        CHECK(near(values.ev[0], 345.0 / 7.0 + 27.5));
        game.get_final_stacks = failed_stacks;
        CHECK(cfr_solve(&game, storage, &config, NULL) < 0);
        CHECK(cfr_compute_policy_values_detailed(&game, storage, NULL, &values) != 0);
        CHECK(isnan(cfr_best_response_value_multiway(&game, storage, 0, NULL)));
        game.get_final_stacks = final_stacks;
        terminal[0].stacks[0] = 179;
        CHECK(cfr_solve(&game, storage, &config, NULL) < 0);
        CHECK(isnan(cfr_best_response_value_multiway(&game, storage, 0, NULL)));
        cfr_storage_destroy(storage);
        game.num_players = CFR_MAX_PLAYERS + 1;
        CHECK(pe_cfr_set_tournament_utility(&game, context) != 0);
    }
    {
        /* Two settlements have identical stacks but different bounty recipients. */
        const uint64_t keys[] = {0u, 1u}, duplicates[] = {1u, 1u};
        pe_tournament_terminal_t settlements[2] = {terminal[1], terminal[1]};
        pe_cfr_tournament_context_t *indexed;
        cfr_storage_t *storage = cfr_storage_create();
        cfr_config_t config = {0};
        cfr_policy_value_result_t values;
        CHECK(storage != NULL);
        game.num_players = 4;
        settlements[1].cash_reward[0] += 1.0;
        settlements[1].cash_reward[1] -= 1.0;
        CHECK(pe_cfr_tournament_context_create_indexed(duplicates, settlements, 2,
                                                       payouts, 3, &conditions) == NULL);
        indexed = pe_cfr_tournament_context_create_indexed(keys, settlements, 2,
                                                           payouts, 3, &conditions);
        CHECK(indexed != NULL);
        CHECK(pe_cfr_tournament_lookup(indexed, settlements[0].stacks, 4) == NULL);
        CHECK(pe_cfr_tournament_lookup_state(indexed, 0, 4) != NULL);
        CHECK(pe_cfr_tournament_lookup_state(indexed, 2, 4) == NULL);
        CHECK(pe_cfr_set_tournament_utility(&game, indexed) != 0);
        CHECK(pe_cfr_set_tournament_indexed_utility(&game, indexed) == 0);
        game.initial_state = (void *)(uintptr_t)1;
        config.max_iterations = 1;
        CHECK(cfr_solve(&game, storage, &config, NULL) >= 0);
        CHECK(cfr_compute_policy_values_detailed(&game, storage, NULL, &values) == 0);
        CHECK(near(values.ev[0], pe_cfr_tournament_lookup_state(indexed, 1, 4)->total[0]));
        CHECK(near(cfr_best_response_value_multiway(&game, storage, 0, NULL), values.ev[0]));
        game.initial_state = NULL;
        CHECK(cfr_compute_policy_values_detailed(&game, storage, NULL, &values) == 0);
        CHECK(near(values.ev[0], pe_cfr_tournament_lookup_state(indexed, 0, 4)->total[0]));
        /* Both identical-stack settlements occur in one weighted chance tree. */
        game.is_terminal = indexed_terminal;
        game.is_chance = indexed_chance;
        game.get_chance_outcomes = indexed_outcomes;
        game.get_chance_weight = indexed_weight;
        game.apply_chance = indexed_deal;
        game.initial_state = (void *)(uintptr_t)2;
        CHECK(cfr_solve(&game, storage, &config, NULL) >= 0);
        CHECK(cfr_compute_policy_values_detailed(&game, storage, NULL, &values) == 0);
        CHECK(near(values.ev[0], 0.25 * pe_cfr_tournament_lookup_state(indexed, 0, 4)->total[0]
                               + 0.75 * pe_cfr_tournament_lookup_state(indexed, 1, 4)->total[0]));
        CHECK(near(cfr_best_response_value_multiway(&game, storage, 0, NULL), values.ev[0]));
        game.is_terminal = terminal_state;
        game.is_chance = NULL;
        game.initial_state = (void *)(uintptr_t)3;
        CHECK(cfr_solve(&game, storage, &config, NULL) < 0);
        CHECK(cfr_compute_policy_values_detailed(&game, storage, NULL, &values) != 0);
        CHECK(isnan(cfr_best_response_value_multiway(&game, storage, 0, NULL)));
        terminal[0].stacks[0] = 180;
        CHECK(pe_cfr_set_tournament_utility(&game, context) == 0);
        game.initial_state = NULL;
        CHECK(cfr_compute_policy_values_detailed(&game, storage, NULL, &values) == 0);
        cfr_storage_destroy(storage);
        pe_cfr_tournament_context_destroy(indexed);
    }
    {
        pe_tournament_terminal_t large = {0};
        const double flat[8] = {1, 1, 1, 1, 1, 1, 1, 1};
        large.num_players = 8;
        for (int p = 0; p < 8; ++p) large.stacks[p] = 1;
        CHECK(pe_tournament_terminal_evaluate(&large, flat, 8, &result) == 0);
        for (int p = 0; p < 8; ++p) CHECK(near(result.total[p], 1));
        large.num_players = CFR_MAX_PLAYERS + 1;
        for (int p = 0; p < large.num_players; ++p) large.stacks[p] = 1;
        CHECK(pe_cfr_tournament_context_create(&large, 1, payouts, 3, &conditions) == NULL);
        CHECK(pe_tournament_terminal_evaluate(&large, payouts, 3, &result) != 0);
    }
    pe_cfr_tournament_context_destroy(context);
    puts("Tournament terminal utility tests passed");
    return 0;
}
