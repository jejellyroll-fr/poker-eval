/* Exact weighted chance and boundary fan for the CFR-D gadget (#352). */
#include <poker_eval/engine/solvers/cfr/cfr_core.h>
#include <poker_eval/engine/solvers/cfr/cfr_resolve.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#define CHECK(c, m) do { if (!(c)) { fprintf(stderr, "%s\n", m); return 1; } } while (0)

/* State 1 deals one of three hidden histories. States 2..4 share the
 * opponent's information set 20. Their first-action utilities differ. */
static int terminal(cfr_game_t *g, uint64_t k, void *u)
{ (void)g; (void)u; return k >= 5; }
static int player(cfr_game_t *g, uint64_t k, void *u)
{ (void)g; (void)u; return k == 1 ? -1 : 1; }
static int chance(cfr_game_t *g, uint64_t k, void *u)
{ (void)g; (void)u; return k == 1; }
static int outcomes(cfr_game_t *g, uint64_t k, void *u)
{ (void)g; (void)k; (void)u; return 3; }
static double weight(cfr_game_t *g, uint64_t k, int i, void *u)
{ (void)g; (void)k; (void)u; const double w[] = {1, 3, 0}; return w[i]; }
static uint64_t deal(cfr_game_t *g, uint64_t k, int i, void *u)
{ (void)g; (void)k; (void)u; return (uint64_t)(2 + i); }
static int actions(cfr_game_t *g, uint64_t k, int *out, int max, void *u)
{
    (void)g; (void)k; (void)u;
    if (max < 2) return 0;
    out[0] = 0; out[1] = 1; return 2;
}
static uint64_t act(cfr_game_t *g, uint64_t k, int a, void *u)
{ (void)g; (void)u; return 5 + 2 * (k - 2) + (uint64_t)a; }
static double utility(cfr_game_t *g, uint64_t k, int p, void *u)
{
    (void)g; (void)u;
    const double values[] = {2, -2, 10, -10, 999, -999};
    double v = values[k - 5];
    return p == 1 ? v : -v;
}
static uint64_t infoset(const void *state)
{
    uint64_t k = (uint64_t)(uintptr_t)state;
    return k >= 2 && k <= 4 ? 20 : k;
}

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
    cfr_storage_t *storage = cfr_storage_create();
    CHECK(storage, "create storage");
    const double pure[] = {1, 0};
    CHECK(cfr_storage_set_locked_strategy(storage, 20, pure, 2) == 0, "lock");
    pe_cfr_boundary_t bd = {20, 0, 0};
    CHECK(pe_cfr_blueprint_cfv(&game, storage, 1, NULL, &bd, 1) == 0, "compute");
    CHECK(fabs(bd.cfv - 8.0) < 1e-12, "chance-weighted CFV");
    CHECK(fabs(bd.reach - 1.0) < 1e-12, "chance reach excludes zero-weight history");

    pe_cfr_boundary_t bounds[] = {{20, 1, 2}, {21, 3, 4}, {22, 1e-9, 0}, {23, 0, 0}};
    pe_cfr_subgame_t sub = {2, 0, bounds, 4};
    pe_cfr_gadget_t *gadget = NULL;
    cfr_game_t wrapped;
    CHECK(pe_cfr_gadget_create(&game, &sub, NULL, &gadget, &wrapped) == 0, "create gadget");
    uint64_t root = (uint64_t)(uintptr_t)wrapped.initial_state;
    CHECK(wrapped.get_chance_outcomes(&wrapped, root, NULL) == 3, "positive boundaries only");
    CHECK(wrapped.get_chance_weight(&wrapped, root, 0, NULL) == 1 &&
          wrapped.get_chance_weight(&wrapped, root, 1, NULL) == 3 &&
          wrapped.get_chance_weight(&wrapped, root, 2, NULL) == 1e-9, "exact reach weights");
    pe_cfr_gadget_destroy(gadget);
    bounds[1].infoset = 20;
    CHECK(pe_cfr_gadget_create(&game, &sub, NULL, &gadget, &wrapped) == PE_CFR_RESOLVE_EINVAL,
          "duplicate boundary rejected");
    bounds[1].infoset = 21; bounds[1].reach = NAN;
    CHECK(pe_cfr_gadget_create(&game, &sub, NULL, &gadget, &wrapped) == PE_CFR_RESOLVE_EINVAL,
          "nonfinite reach rejected");
    bounds[0].reach = 1e308; bounds[1].reach = 1e308;
    CHECK(pe_cfr_gadget_create(&game, &sub, NULL, &gadget, &wrapped) == PE_CFR_RESOLVE_EINVAL,
          "overflowing total reach rejected");
    pe_cfr_boundary_t unreachable = {99, 0, 0};
    sub.boundary = &unreachable; sub.boundary_count = 1;
    cfr_storage_t *resolved = cfr_storage_create();
    CHECK(resolved, "create resolved storage");
    CHECK(pe_cfr_resolve_subgame(&game, storage, resolved, &sub, NULL, NULL, NULL) ==
          PE_CFR_RESOLVE_EINVAL, "unreachable boundary rejected");
    cfr_storage_destroy(resolved);
    cfr_storage_destroy(storage);
    return 0;
}
