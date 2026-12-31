/* Full-game enumeration for a bounded nested re-solving fixture (#352). */
#include <poker_eval/engine/solvers/cfr/cfr_core.h>
#include <poker_eval/engine/solvers/cfr/cfr_resolve.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#define CHECK(c, m) do { if (!(c)) { fprintf(stderr, "%s\n", m); return 1; } } while (0)
enum { ROOT = 1, OUTER, INNER, CHOICE, ZERO, GOOD, BAD };

static int terminal(cfr_game_t *g, uint64_t k, void *u)
{ (void)g; (void)u; return k >= ZERO; }
static int player(cfr_game_t *g, uint64_t k, void *u)
{ (void)g; (void)u; return k == OUTER || k == INNER ? 1 : 0; }
static int actions(cfr_game_t *g, uint64_t k, int *out, int max, void *u)
{
    (void)g; (void)k; (void)u;
    if (max < 2) return 0;
    out[0] = 0; out[1] = 1; return 2;
}
static uint64_t act(cfr_game_t *g, uint64_t k, int a, void *u)
{
    (void)g; (void)u;
    if (k == ROOT) return a ? OUTER : ZERO;
    if (k == OUTER) return a ? INNER : ZERO;
    if (k == INNER) return a ? CHOICE : ZERO;
    return a ? BAD : GOOD;
}
static double utility(cfr_game_t *g, uint64_t k, int p, void *u)
{
    (void)g; (void)u;
    double v = k == GOOD ? 1.0 : k == BAD ? -3.0 : 0.0;
    return p == 0 ? v : -v;
}

/* Enumerate the two pure policies of each of the two decisions per player.
 * The oracle uses the full game payoff, independently of gadget margins. */
static double full_value(double enter, double outer, double inner, double good)
{ return enter * outer * inner * (good - 3.0 * (1.0 - good)); }
static double full_nashconv(cfr_storage_t *s)
{
    double p[2], q[2], r[2], t[2];
    cfr_storage_get_avg_strategy(s, ROOT, 2, p);
    cfr_storage_get_avg_strategy(s, OUTER, 2, q);
    cfr_storage_get_avg_strategy(s, INNER, 2, r);
    cfr_storage_get_avg_strategy(s, CHOICE, 2, t);
    double max0 = -1e30, min0 = 1e30;
    for (int a = 0; a <= 1; ++a)
        for (int b = 0; b <= 1; ++b)
        {
            double v0 = full_value(a, q[1], r[1], b);
            double v1 = full_value(p[1], a, b, t[0]);
            if (v0 > max0) max0 = v0;
            if (v1 < min0) min0 = v1;
        }
    return max0 - min0;
}
static int lock(cfr_storage_t *s, uint64_t key, double a, double b)
{
    double probs[] = {a, b};
    return cfr_storage_set_locked_strategy(s, key, probs, 2);
}

int main(void)
{
    cfr_game_t game;
    memset(&game, 0, sizeof(game));
    game.current_player = player; game.is_terminal = terminal;
    game.get_actions = actions; game.apply_action = act; game.get_utility = utility;
    game.initial_state = (void *)(uintptr_t)ROOT; game.num_players = 2;
    cfr_storage_t *blue = cfr_storage_create(), *unsafe = cfr_storage_create();
    cfr_storage_t *outer = cfr_storage_create(), *inner = cfr_storage_create();
    CHECK(blue && unsafe && outer && inner, "allocate storage");
    for (int i = 0; i < 2; ++i)
    {
        cfr_storage_t *s = i ? unsafe : blue;
        CHECK(lock(s, ROOT, 0, 1) == 0 && lock(s, OUTER, 1, 0) == 0 &&
              lock(s, INNER, 1, 0) == 0 && lock(s, CHOICE, i ? 0 : 1, i ? 1 : 0) == 0,
              "lock fixture policies");
    }
    cfr_config_t cfg;
    memset(&cfg, 0, sizeof(cfg)); cfg.max_iterations = 2;
    double expl = 0;
    CHECK(cfr_solve(&game, blue, &cfg, &expl) >= 0 &&
          cfr_solve(&game, unsafe, &cfg, &expl) >= 0, "seed profiles");
    CHECK(fabs(full_nashconv(blue)) < 1e-10, "blueprint full-game oracle");
    CHECK(full_nashconv(unsafe) > 2.9, "unsafe replacement detected by full-game oracle");

    pe_cfr_boundary_t bd = {OUTER, 0, 0};
    pe_cfr_subgame_t sub = {OUTER, 0, &bd, 1};
    pe_cfr_resolve_config_t rcfg;
    memset(&rcfg, 0, sizeof(rcfg));
    rcfg.cfr.max_iterations = 5000; rcfg.cfr.enable_dcfr = 1;
    rcfg.lock_trunk = 1; rcfg.margin_tolerance = 0.01;
    pe_cfr_resolve_result_t result;
    CHECK(pe_cfr_resolve_subgame(&game, blue, outer, &sub, &rcfg, NULL, &result) == 0,
          "outer resolve");
    CHECK(full_nashconv(outer) < 0.05, "outer stitched full-game oracle");
    bd.infoset = INNER; sub.root_state_key = INNER;
    CHECK(pe_cfr_resolve_subgame(&game, outer, inner, &sub, &rcfg, NULL, &result) == 0,
          "nested resolve");
    CHECK(full_nashconv(inner) < 0.05, "nested stitched full-game oracle");
    cfr_storage_destroy(blue); cfr_storage_destroy(unsafe);
    cfr_storage_destroy(outer); cfr_storage_destroy(inner);
    return 0;
}
