#include <poker_eval/engine/solvers/cfr/future_utility.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed %d: %s\n", __LINE__, #x); return 1; } } while (0)
static int terminal(cfr_game_t *g, uint64_t k, void *u) { (void)g; (void)u; return k != 2; }
static int chance(cfr_game_t *g, uint64_t k, void *u) { (void)g; (void)u; return k == 2; }
static int outcomes(cfr_game_t *g, uint64_t k, void *u) { (void)g; (void)k; (void)u; return 2; }
static double weight(cfr_game_t *g, uint64_t k, int i, void *u)
{ (void)g; (void)k; (void)u; return i ? 3 : 1; }
static uint64_t deal(cfr_game_t *g, uint64_t k, int i, void *u)
{ (void)g; (void)k; (void)u; return (uint64_t)i; }
static int actor(cfr_game_t *g, uint64_t k, void *u) { (void)g; (void)k; (void)u; return 0; }
static int near(double a, double b) { return fabs(a - b) < 1e-8; }

int main(void)
{
    const uint64_t keys[] = {0, 1}, duplicate[] = {0, 0};
    pe_future_config_t c[2] = {{0}};
    pe_cfr_future_context_t *ctx, *mc;
    pe_future_result_t direct;
    cfr_game_t game = {0};
    cfr_config_t config = {0};
    cfr_policy_value_result_t values;
    cfr_storage_t *storage = cfr_storage_create();
    CHECK(storage);
    c[0].players = c[0].payouts = 2;
    c[0].button = 0;
    c[0].stacks[0] = c[0].stacks[1] = 10;
    c[0].prize[0] = 100;
    c[0].winner_weight[0] = 3; c[0].winner_weight[1] = 1;
    c[1] = c[0];
    c[1].hands = 1; c[1].small_blind[0] = 5; c[1].big_blind[0] = 10;
    c[1].bounty_mode = PE_BOUNTY_PROGRESSIVE; c[1].cash_fraction = 0.5;
    c[1].bounty[0] = 20; c[1].bounty[1] = 30;
    CHECK(!pe_cfr_future_context_create(duplicate, c, 2, 0, 0, 3));
    CHECK(!pe_cfr_future_context_create(keys, c, 2, 0, 0, 2));
    ctx = pe_cfr_future_context_create(keys, c, 2, 0, 0, 3);
    CHECK(ctx && !pe_cfr_future_lookup(ctx, 3, 2) && !pe_cfr_future_lookup(ctx, 0, 3));
    CHECK(near(pe_cfr_future_lookup(ctx, 0, 2)->total_ev[0], 50));
    CHECK(near(pe_cfr_future_lookup(ctx, 1, 2)->prize_ev[0], 75));
    CHECK(near(pe_cfr_future_lookup(ctx, 1, 2)->bounty_ev[0], 11.25));
    CHECK(!pe_future_evaluate(&c[1], 50000, 123, 100000, &direct));
    mc = pe_cfr_future_context_create(keys, c, 2, 50000, 123, 100000);
    CHECK(mc && near(pe_cfr_future_lookup(mc, 1, 2)->total_ev[0], direct.total_ev[0]));
    CHECK(near(pe_cfr_future_lookup(mc, 1, 2)->standard_error[0], direct.standard_error[0]));
    pe_cfr_future_context_destroy(mc);
    c[1].prize[0] = 0; /* The snapshot owns its results. */
    game.num_players = 2;
    CHECK(!pe_cfr_set_future_utility(&game, ctx));
    game.is_terminal = terminal; game.is_chance = chance; game.current_player = actor;
    game.get_chance_outcomes = outcomes; game.get_chance_weight = weight; game.apply_chance = deal;
    game.initial_state = (void *)(uintptr_t)2;
    config.max_iterations = 1;
    CHECK(cfr_solve(&game, storage, &config, NULL) >= 0);
    CHECK(!cfr_compute_policy_values_detailed(&game, storage, NULL, &values));
    CHECK(near(values.ev[0], 0.25 * 50 + 0.75 * 86.25));
    CHECK(near(cfr_best_response_value_multiway(&game, storage, 0, NULL), values.ev[0]));
    game.initial_state = (void *)(uintptr_t)3;
    CHECK(cfr_solve(&game, storage, &config, NULL) < 0);
    CHECK(cfr_compute_policy_values_detailed(&game, storage, NULL, &values) != 0);
    CHECK(isnan(cfr_best_response_value_multiway(&game, storage, 0, NULL)));
    {
        pe_cfr_future_terminal_t t[2] = {{0}};
        pe_cfr_future_context_t *settled;
        t[0].num_players = t[1].num_players = 3;
        t[0].active_count = 2; t[0].active_seats[0] = 2; t[0].active_seats[1] = 0;
        t[0].future = c[0];
        t[0].future.hands = 1; t[0].future.small_blind[0] = 5; t[0].future.big_blind[0] = 10;
        t[0].settled_prize[1] = 10; t[0].settled_bounty[0] = 4;
        t[1].active_count = 1; t[1].active_seats[0] = 0;
        t[1].settled_prize[0] = 60; t[1].settled_prize[1] = 10; t[1].settled_prize[2] = 30;
        settled = pe_cfr_future_context_create_settled(keys, t, 2, 0, 0, 3);
        CHECK(settled);
        CHECK(near(pe_cfr_future_lookup(settled, 0, 3)->total_ev[0], 29));
        CHECK(near(pe_cfr_future_lookup(settled, 0, 3)->prize_ev[1], 10));
        CHECK(near(pe_cfr_future_lookup(settled, 0, 3)->total_ev[2], 75));
        CHECK(near(pe_cfr_future_lookup(settled, 1, 3)->total_ev[0], 60));
        game.num_players = 3; game.initial_state = (void *)(uintptr_t)2;
        CHECK(!pe_cfr_set_future_utility(&game, settled));
        CHECK(cfr_solve(&game, storage, &config, NULL) >= 0);
        CHECK(!cfr_compute_policy_values_detailed(&game, storage, NULL, &values));
        CHECK(near(values.ev[0], 0.25 * 29 + 0.75 * 60));
        pe_cfr_future_context_destroy(settled);
        t[0].active_seats[1] = 2;
        CHECK(!pe_cfr_future_context_create_settled(keys, t, 2, 0, 0, 3));
        t[0].active_seats[1] = 0; t[0].settled_bounty[0] = NAN;
        CHECK(!pe_cfr_future_context_create_settled(keys, t, 2, 0, 0, 3));
    }
    {
        const double tickets[] = {10, 30};
        pe_cfr_future_terminal_t t[2] = {{0}};
        pe_cfr_future_pool_t pools[2] = {{tickets, 2}, {NULL, 0}};
        pe_future_mystery_moments_t direct_pool;
        t[0].num_players = t[1].num_players = 3;
        t[0].active_count = 2; t[0].active_seats[0] = 2; t[0].active_seats[1] = 0;
        t[0].future = c[0]; t[0].future.hands = 1;
        t[0].future.small_blind[0] = 5; t[0].future.big_blind[0] = 10;
        t[0].settled_bounty[1] = 4;
        t[1].active_count = 1; t[1].active_seats[0] = 0;
        t[1].settled_prize[0] = 100;
        CHECK(!pe_future_evaluate_mystery_pool_moments(&t[0].future, tickets, 2,
            50000, 123, 100000, &direct_pool));
        pe_cfr_future_context_t *pool = pe_cfr_future_context_create_settled_pools(
            keys, t, pools, 2, 50000, 123, 100000);
        CHECK(pool);
        const pe_future_mystery_moments_t *m = pe_cfr_future_pool_lookup(pool, 0, 3);
        CHECK(m && near(m->result.total_ev[2], direct_pool.result.total_ev[0]));
        CHECK(near(m->reward_variance[2], direct_pool.reward_variance[0]));
        CHECK(near(m->total_standard_error[0], direct_pool.total_standard_error[1]));
        CHECK(near(m->result.total_ev[1], 4) && near(m->total_variance[1], 0));
        CHECK(!pe_cfr_future_pool_lookup(pool, 2, 3) && !pe_cfr_future_pool_lookup(pool, 0, 2));
        CHECK(near(pe_cfr_future_lookup(pool, 1, 3)->total_ev[0], 100));
        game.num_players = 3; game.initial_state = (void *)(uintptr_t)2;
        CHECK(!pe_cfr_set_future_utility(&game, pool));
        CHECK(cfr_solve(&game, storage, &config, NULL) >= 0);
        CHECK(!cfr_compute_policy_values_detailed(&game, storage, NULL, &values));
        CHECK(near(values.ev[2], 0.25 * m->result.total_ev[2]));
        pe_cfr_future_context_destroy(pool);
        pools[1].tickets = tickets; pools[1].count = 2;
        CHECK(!pe_cfr_future_context_create_settled_pools(keys, t, pools, 2, 0, 0, 100));
        pools[1].tickets = NULL; pools[1].count = 0; pools[0].count = 0;
        CHECK(!pe_cfr_future_context_create_settled_pools(keys, t, pools, 2, 0, 0, 100));
        CHECK(!pe_cfr_future_pool_lookup(ctx, 0, 2));
    }
    CHECK(pe_cfr_set_future_utility(&game, NULL) != 0);
    cfr_storage_destroy(storage);
    pe_cfr_future_context_destroy(ctx);
    puts("Future utility tests passed");
    return 0;
}
