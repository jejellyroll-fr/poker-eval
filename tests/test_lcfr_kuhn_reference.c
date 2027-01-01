/* Native LCFR benchmark on the same six-deal Kuhn game as OpenSpiel.
 * The card and betting adapter follows test_br_default_bias.c. */
#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_traversal.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#ifndef _WIN32
#include <sys/resource.h>
#endif

/* deal d in 0..5 -> (card0, card1), cards 0=J 1=Q 2=K */
static const int kuhn_deals[6][2] = {
    {0, 1}, {0, 2}, {1, 0}, {1, 2}, {2, 0}, {2, 1}
};

/* State handles are one-based because NULL is reserved for an invalid child. */
#define KUHN_NODE_DEAL(state) (((int)(uintptr_t)(state) - 1) / 100)
#define KUHN_NODE_ID(state)   (((int)(uintptr_t)(state) - 1) % 100)

static int kuhn_terminal(const void *state, void *user)
{
    int node = KUHN_NODE_ID(state);
    (void)user;
    return node == 3 || node == 5 || node == 6 || node == 7 || node == 8;
}

static int kuhn_acting(const void *state, void *user)
{
    int node = KUHN_NODE_ID(state);
    (void)user;
    if (node == 0 || node == 4) return 0;
    if (node == 1 || node == 2) return 1;
    return -1;
}

static uint16_t kuhn_actions(const void *state, void *user)
{
    int node = KUHN_NODE_ID(state);
    (void)user;
    return (node == 0 || node == 1 || node == 2 || node == 4) ? 2u : 0u;
}

static uint64_t kuhn_key(const void *state, void *user)
{
    int deal = KUHN_NODE_DEAL(state);
    int node = KUHN_NODE_ID(state);
    (void)user;
    if (node == 0) return (uint64_t)(kuhn_deals[deal][0] * 16 + 0);
    if (node == 1) return (uint64_t)(kuhn_deals[deal][1] * 16 + 1);
    if (node == 2) return (uint64_t)(kuhn_deals[deal][1] * 16 + 2);
    if (node == 4) return (uint64_t)(kuhn_deals[deal][0] * 16 + 3);
    return 0u;
}

static const void *kuhn_apply_action(const void *state, uint16_t action,
                                     void *user)
{
    int deal = KUHN_NODE_DEAL(state);
    int node = KUHN_NODE_ID(state);
    (void)user;
    if (node == 0)
        return (const void *)(uintptr_t)(deal * 100 + (action ? 2 : 1) + 1);
    if (node == 1)
        return (const void *)(uintptr_t)(deal * 100 + (action ? 4 : 3) + 1);
    if (node == 2)
        return (const void *)(uintptr_t)(deal * 100 + (action ? 6 : 5) + 1);
    if (node == 4)
        return (const void *)(uintptr_t)(deal * 100 + (action ? 8 : 7) + 1);
    return NULL;
}

static double kuhn_utility(const void *state, int player, void *user)
{
    int deal = KUHN_NODE_DEAL(state);
    int node = KUHN_NODE_ID(state);
    int c0 = kuhn_deals[deal][0], c1 = kuhn_deals[deal][1];
    int p0_wins = c0 > c1;
    double p0;
    (void)user;
    switch (node)
    {
    case 3: p0 = p0_wins ? 1.0 : -1.0; break; /* both passed  */
    case 5: p0 = 1.0; break;                  /* p1 folded    */
    case 6: p0 = p0_wins ? 2.0 : -2.0; break; /* bet called   */
    case 7: p0 = -1.0; break;                 /* p0 folded    */
    case 8: p0 = p0_wins ? 2.0 : -2.0; break; /* bet called   */
    default: return 0.0;
    }
    return player == 0 ? p0 : -p0;
}

static int chance(const void *state, void *user)
{ (void)user; return KUHN_NODE_ID(state) == 9; }
static uint16_t outcomes(const void *state, void *user)
{ (void)state; (void)user; return 6u; }
static double weight(const void *state, uint16_t outcome, void *user)
{ (void)state; (void)outcome; (void)user; return 1.0; }
static const void *deal(const void *state, int outcome, void *user)
{
    (void)state; (void)user;
    return outcome >= 0 && outcome < 6
        ? (const void *)(uintptr_t)(outcome * 100 + 1) : NULL;
}
static int terminal_values(const void *state, const pe_reach_vec_t *reach,
                           pe_value_vec_t *values, uint8_t players, void *user)
{
    (void)reach;
    if (players != 2u || values[0].n != 1u || values[1].n != 1u) return -1;
    values[0].v[0] = kuhn_utility(state, 0, user);
    values[1].v[0] = kuhn_utility(state, 1, user);
    return 0;
}
int main(int argc, char **argv)
{
    pe_vector_game_t game = {0};
    pe_solver_config_t cfg = pe_solver_config_default();
    pe_solver_deps_t deps = pe_solver_deps_default();
    pe_metrics_t metrics = {0};
    pe_solver_t *solver;
    unsigned long iterations = argc > 1 ? strtoul(argv[1], NULL, 10) : 1000u;
    const char *name = argc > 2 ? argv[2] : "lcfr";
    double target = argc > 3 ? strtod(argv[3], NULL) : 0.0;
    pe_progress_t progress = {0};
    unsigned long long peak_rss = 0;
    clock_t start;
    if (!iterations || iterations > 100000u || !isfinite(target) || target < 0) return 2;
    game.root = (const void *)(uintptr_t)10u;
    game.player_count = 2u; game.combo_count = 1u;
    game.is_chance = chance; game.chance_outcome_count = outcomes;
    game.chance_outcome_weight = weight; game.apply_chance = deal;
    game.is_terminal = kuhn_terminal; game.acting_player = kuhn_acting;
    game.action_count = kuhn_actions; game.infoset_key = kuhn_key;
    game.apply_action = kuhn_apply_action; game.terminal_values = terminal_values;
    if (!strcmp(name, "lcfr")) cfg.algorithm.preset = PE_PRESET_LCFR;
    else if (!strcmp(name, "pcfr_plus")) cfg.algorithm.preset = PE_PRESET_PCFR_PLUS;
    else if (!strcmp(name, "hs_pcfr_plus_15")) cfg.algorithm.preset = PE_PRESET_HS_PCFR_PLUS_15;
    else if (!strcmp(name, "hs_pcfr_plus_30")) cfg.algorithm.preset = PE_PRESET_HS_PCFR_PLUS_30;
    else { fprintf(stderr, "unknown preset\n"); return 2; }
    cfg.max_iterations = (uint32_t)iterations;
    cfg.problem.expected_infosets = 12u;
    cfg.problem.expected_actions = 2u; cfg.problem.expected_combos = 1u;
    cfg.br_mode = PE_BR_EXACT; cfg.exploitability_interval = (uint32_t)iterations;
    if (target > 0) {
        cfg.execution.big_blind = 1.0;
        cfg.target_nash_conv_mbb = target * 1000.0;
        cfg.exploitability_interval = 1;
    }
    deps.vector_game = &game;
    start = clock();
    solver = pe_solver_create(&cfg, &deps);
    if (!solver) return 1;
    if (pe_solver_run(solver) != PE_SOLVER_OK ||
        pe_solver_metrics(solver, &metrics) != PE_SOLVER_OK ||
        pe_solver_progress(solver, &progress) != PE_SOLVER_OK) {
        pe_solver_destroy(solver); return 1;
    }
    if (!isfinite(metrics.exploitability_raw) || metrics.exploitability_raw < 0 ||
        (argc == 1 && metrics.exploitability_raw > 0.02)) {
        pe_solver_destroy(solver); return 1;
    }
#ifndef _WIN32
    {
        struct rusage usage;
        if (getrusage(RUSAGE_SELF, &usage) == 0) {
#ifdef __APPLE__
            peak_rss = (unsigned long long)usage.ru_maxrss;
#else
            peak_rss = (unsigned long long)usage.ru_maxrss * 1024u;
#endif
        }
    }
#endif
    printf("{\"algorithm\":\"native_%s\",\"game\":\"kuhn_poker\","
           "\"iterations\":%llu,\"nashconv\":%.17g,\"cpu_seconds\":%.9g,"
           "\"peak_process_rss_bytes\":%llu,\"policy\":[",
           name, (unsigned long long)progress.iteration, metrics.exploitability_raw,
           (double)(clock() - start) / CLOCKS_PER_SEC, peak_rss);
    for (size_t i = 0; i < pe_solver_strategy_count(solver); ++i) {
        uint64_t key;
        pe_strategy_query_t query = {0};
        pe_strategy_view_t view = {0};
        if (pe_solver_strategy_key_at(solver, (uint32_t)i, &key) != PE_SOLVER_OK) {
            pe_solver_destroy(solver); return 1;
        }
        query.infoset = (uint32_t)i;
        if (pe_solver_strategy(solver, &query, &view) != PE_SOLVER_OK ||
            view.count != 2u || !view.values) {
            pe_solver_destroy(solver); return 1;
        }
        printf("%s{\"key\":%llu,\"actions\":[%.17g,%.17g]}", i ? "," : "",
               (unsigned long long)key, view.values[0], view.values[1]);
    }
    puts("]}");
    pe_solver_destroy(solver);
    return 0;
}
