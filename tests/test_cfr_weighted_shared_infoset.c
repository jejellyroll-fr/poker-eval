/* Weighted chance at a shared information set, independent hand calculation. */
#include <poker_eval/engine/solvers/cfr/cfr_core.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#define CHECK(c, m) do { if (!(c)) { fprintf(stderr, "%s\n", m); return 1; } } while (0)
static int reverse_order;
static int weight_mode;
static int terminal(cfr_game_t *g, uint64_t k, void *u)
{ (void)g; (void)u; return k >= 5; }
static int player(cfr_game_t *g, uint64_t k, void *u)
{ (void)g; (void)k; (void)u; return 1; }
static int chance(cfr_game_t *g, uint64_t k, void *u)
{ (void)g; (void)u; return k == 1; }
static int outcomes(cfr_game_t *g, uint64_t k, void *u)
{ (void)g; (void)k; (void)u; return 3; }
static double weight(cfr_game_t *g, uint64_t k, int i, void *u)
{
    const double weights[] = {1, 3, 0};
    (void)g; (void)k; (void)u;
    double w = weights[reverse_order ? 2-i : i];
    if (weight_mode == 1) return w * 5e307;
    if (weight_mode == 2 && i == 1) return NAN;
    return w;
}
static uint64_t deal(cfr_game_t *g, uint64_t k, int i, void *u)
{ (void)g; (void)k; (void)u; return 2 + (reverse_order ? 2-i : i); }
static int actions(cfr_game_t *g, uint64_t k, int *out, int max, void *u)
{
    (void)g; (void)k; (void)u;
    if (max < 2) return 0;
    out[0] = 0; out[1] = 1; return 2;
}
static uint64_t act(cfr_game_t *g, uint64_t k, int a, void *u)
{ (void)g; (void)u; return 5 + 2*(k-2) + (uint64_t)a; }
static double utility(cfr_game_t *g, uint64_t k, int p, void *u)
{
    const double values[] = {2, -2, 10, -10, 999, -999};
    (void)g; (void)u;
    return p == 1 ? values[k-5] : -values[k-5];
}
static uint64_t infoset(const void *state)
{ uint64_t k = (uint64_t)(uintptr_t)state; return k >= 2 && k <= 4 ? 20 : k; }

int main(void)
{
    cfr_game_t game;
    memset(&game, 0, sizeof(game));
    game.current_player = player; game.is_terminal = terminal;
    game.is_chance = chance; game.get_chance_outcomes = outcomes;
    game.get_chance_weight = weight; game.apply_chance = deal;
    game.get_actions = actions; game.apply_action = act;
    game.get_utility = utility; game.get_infoset_key = infoset;
    game.initial_state = (void *)(uintptr_t)1; game.num_players = 2;
    for (weight_mode = 0; weight_mode < 2; ++weight_mode)
    for (reverse_order = 0; reverse_order < 2; ++reverse_order)
    {
        cfr_storage_t *storage = cfr_storage_create();
        cfr_config_t cfg;
        memset(&cfg, 0, sizeof(cfg));
        cfg.max_iterations = 2;
        double expl = 0;
        CHECK(storage, "create storage");
        CHECK(cfr_solve(&game, storage, &cfg, &expl) >= 0, "solve");
        double *regret = cfr_storage_regret_span(storage, 20, 2);
        double *avg = cfr_storage_avg_span(storage, 20, 2);
        /* Iteration 1: weighted action value (2 + 3*10)/4 = 8.
           Iteration 2: pure first action, yielding regrets (0,-16). */
        CHECK(regret && fabs(regret[0]-8) < 1e-10 && fabs(regret[1]+24) < 1e-10,
              "chance-weighted regrets or frozen policy incorrect");
        CHECK(avg && fabs(avg[0]-1.5) < 1e-10 && fabs(avg[1]-.5) < 1e-10,
              "chance-weighted average incorrect");
        cfr_storage_destroy(storage);
    }
    {
        cfr_storage_t *storage = cfr_storage_create();
        cfr_config_t cfg;
        double expl = 0;
        memset(&cfg, 0, sizeof(cfg)); cfg.max_iterations = 1;
        weight_mode = 2;
        CHECK(storage && cfr_solve(&game, storage, &cfg, &expl) < 0,
              "nonfinite chance weight rejected");
        cfr_storage_destroy(storage);
    }
    return 0;
}
