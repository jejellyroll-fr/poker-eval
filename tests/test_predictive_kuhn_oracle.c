/*
 * Independent iterative Kuhn oracle for the production PCFR+ and PDCFR+ lanes.
 *
 * The game adapter, tree evaluator, counterfactual values and scalar update
 * recurrences live entirely in tests. Production is entered only through the
 * public vector-game and solver/storage ports.
 */
#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_storage.h>
#include <poker_eval/solver/pe_traversal.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define HANDS 3
#define PHASES 4
#define INFOSETS (HANDS * PHASES)
#define ACTIONS 2
#define DEALS 6
#define ITERATIONS 4
#define TOL 2e-10

enum { ROOT, AFTER_CHECK, FACING_BET, CHECK_BET };
enum { SHOWDOWN, FOLD_P0, CALL_P0, FOLD_P1, CALL_P1 };
static int failures;

static int matches_oracle(double actual, double expected)
{
    return isfinite(actual) && isfinite(expected) &&
           fabs(actual - expected) <= TOL;
}

typedef struct {
    double regret[INFOSETS][ACTIONS];
    double prediction[INFOSETS][ACTIONS];
    double previous[INFOSETS][ACTIONS];
    double policy[INFOSETS][ACTIONS];
    double average[INFOSETS][ACTIONS];
} oracle_t;
typedef struct { int p0, p1, phase, terminal; } kuhn_state_t;

static const int deals[DEALS][2] = {{0,1},{0,2},{1,0},{1,2},{2,0},{2,1}};
static kuhn_state_t states[HANDS][HANDS][PHASES][6];
static kuhn_state_t chance_root;

static const void *state_pack(int p0, int p1, int phase, int terminal)
{
    kuhn_state_t *node = &states[p0][p1][phase][terminal];
    node->p0 = p0;
    node->p1 = p1;
    node->phase = phase;
    node->terminal = terminal;
    return node;
}

static void state_unpack(const void *state, int *p0, int *p1, int *phase,
                         int *terminal)
{
    const kuhn_state_t *node = (const kuhn_state_t *)state;
    *p0 = node->p0;
    *p1 = node->p1;
    *phase = node->phase;
    *terminal = node->terminal;
}

static int is_chance(const void *state, void *user)
{
    (void)user;
    return state == &chance_root;
}
static uint16_t chance_count(const void *state, void *user)
{
    (void)user;
    return is_chance(state, NULL) ? DEALS : 0u;
}
static double chance_weight(const void *state, uint16_t outcome, void *user)
{
    (void)user;
    return is_chance(state, NULL) && outcome < DEALS ? 1.0 / DEALS : 0.0;
}
static const void *apply_chance(const void *state, int outcome, void *user)
{
    (void)user;
    return is_chance(state, NULL) && outcome >= 0 && outcome < DEALS
        ? state_pack(deals[outcome][0], deals[outcome][1], ROOT, 0)
        : NULL;
}
static int is_terminal(const void *state, void *user)
{
    int p0, p1, phase, terminal;
    (void)user;
    if (!state || is_chance(state, NULL)) return 0;
    state_unpack(state, &p0, &p1, &phase, &terminal);
    return terminal != 0;
}
static int acting_player(const void *state, void *user)
{
    int p0, p1, phase, terminal;
    (void)user;
    if (!state || is_terminal(state, NULL)) return -1;
    state_unpack(state, &p0, &p1, &phase, &terminal);
    return (phase == ROOT || phase == CHECK_BET) ? 0 : 1;
}
static uint16_t action_count(const void *state, void *user)
{
    return acting_player(state, user) >= 0 ? ACTIONS : 0u;
}
static uint64_t infoset_key(const void *state, void *user)
{
    int p0, p1, phase, terminal;
    int player;
    (void)user;
    player = acting_player(state, NULL);
    if (player < 0) return 0;
    state_unpack(state, &p0, &p1, &phase, &terminal);
    return (uint64_t)(1 + phase * HANDS + (player == 0 ? p0 : p1));
}
static const void *apply_action(const void *state, uint16_t action, void *user)
{
    int p0, p1, phase, terminal;
    int next_phase, next_terminal = 0;
    (void)user;
    if (!state || action >= ACTIONS || is_terminal(state, NULL)) return NULL;
    state_unpack(state, &p0, &p1, &phase, &terminal);
    switch (phase)
    {
        case ROOT: next_phase = action == 0 ? AFTER_CHECK : FACING_BET; break;
        case AFTER_CHECK:
            next_phase = action == 0 ? ROOT : CHECK_BET;
            if (action == 0) next_terminal = SHOWDOWN + 1;
            break;
        case FACING_BET:
            next_phase = ROOT;
            next_terminal = (action == 0 ? FOLD_P1 : CALL_P1) + 1;
            break;
        case CHECK_BET:
            next_phase = ROOT;
            next_terminal = (action == 0 ? FOLD_P0 : CALL_P0) + 1;
            break;
        default: return NULL;
    }
    /* Terminal values are encoded in terminal and retain the deal. */
    if (phase == AFTER_CHECK && action == 0)
        next_terminal = SHOWDOWN + 1;
    return state_pack(p0, p1, next_phase, next_terminal);
}
static double terminal_payoff(int p0, int p1, int terminal)
{
    int p0_wins = p0 > p1;
    switch (terminal)
    {
        case SHOWDOWN + 1: return p0_wins ? 1.0 : -1.0;
        case FOLD_P0 + 1: return -1.0;
        case CALL_P0 + 1: return p0_wins ? 2.0 : -2.0;
        case FOLD_P1 + 1: return 1.0;
        case CALL_P1 + 1: return p0_wins ? 2.0 : -2.0;
        default: return 0.0;
    }
}
static int terminal_values(const void *state, const pe_reach_vec_t *reach,
                           pe_value_vec_t *out, uint8_t players, void *user)
{
    int p0, p1, phase, terminal;
    size_t combo;
    double value;
    (void)reach; (void)user;
    if (!state || !out || players != 2u || out[0].n != 1u || out[1].n != 1u)
        return -1;
    state_unpack(state, &p0, &p1, &phase, &terminal);
    if (!terminal) return -1;
    value = terminal_payoff(p0, p1, terminal);
    for (combo = 0u; combo < out[0].n; ++combo)
    {
        out[0].v[combo] = value;
        out[1].v[combo] = -value;
    }
    return 0;
}

static double oracle_pdcfr_discount(double alpha, unsigned iteration)
{
    double powered;
    if (iteration == 0u) return 0.0;
    powered = pow((double)iteration, alpha);
    return powered / (powered + 1.0);
}

static void policy_from_state(oracle_t *o, int discounted, double alpha,
                              unsigned iteration, int update_player)
{
    int i, a;
    for (i = 0; i < INFOSETS; ++i)
    {
        int player = ((i / HANDS) == ROOT || (i / HANDS) == CHECK_BET)
            ? 0 : 1;
        unsigned policy_iteration = iteration;
        double regret_discount;
        if (discounted && player >= update_player && iteration > 0u)
            policy_iteration = iteration - 1u;
        regret_discount = discounted
            ? oracle_pdcfr_discount(alpha, policy_iteration) : 1.0;
        double predicted_value = 0.0, sum = 0.0, projected[ACTIONS];
        for (a = 0; a < ACTIONS; ++a)
            predicted_value += o->prediction[i][a] * o->previous[i][a];
        for (a = 0; a < ACTIONS; ++a)
        {
            projected[a] = regret_discount * o->regret[i][a] + predicted_value -
                           o->prediction[i][a];
            if (projected[a] < 0.0) projected[a] = 0.0;
            sum += projected[a];
        }
        for (a = 0; a < ACTIONS; ++a)
            o->policy[i][a] = sum > 0.0 ? projected[a] / sum : 0.5;
    }
}

static double profile_value(const void *state, const oracle_t *o)
{
    int p0, p1, phase, terminal, player;
    double total = 0.0;
    int a;
    if (state == &chance_root)
    {
        int d;
        for (d = 0; d < DEALS; ++d)
            total += profile_value(state_pack(deals[d][0], deals[d][1], ROOT, 0), o) / DEALS;
        return total;
    }
    state_unpack(state, &p0, &p1, &phase, &terminal);
    if (terminal) return terminal_payoff(p0, p1, terminal);
    player = phase == ROOT || phase == CHECK_BET ? 0 : 1;
    {
        int id = phase * HANDS + (player == 0 ? p0 : p1);
        for (a = 0; a < ACTIONS; ++a)
            total += o->policy[id][a] * profile_value(apply_action(state, (uint16_t)a, NULL), o);
    }
    return total;
}

static double continuation(const void *state, const oracle_t *o)
{
    return profile_value(state, o);
}

/* Sum each history in the target infoset with chance and opponent reach;
   the target player's prior reach is excluded as counterfactual regret needs. */
static void target_values_walk(const void *state, int target, const oracle_t *o,
                               double chance, double reach0, double reach1,
                               double out[ACTIONS])
{
    int p0, p1, phase, terminal, player, action;
    if (state == &chance_root)
    {
        int d;
        for (d = 0; d < DEALS; ++d)
            target_values_walk(state_pack(deals[d][0], deals[d][1], ROOT, 0),
                               target, o, chance / DEALS, reach0, reach1, out);
        return;
    }
    state_unpack(state, &p0, &p1, &phase, &terminal);
    if (terminal) return;
    player = phase == ROOT || phase == CHECK_BET ? 0 : 1;
    {
        int info = phase * HANDS + (player == 0 ? p0 : p1);
        if (info == target)
        {
            double counterfactual_reach = chance * (player == 0 ? reach1 : reach0);
            for (action = 0; action < ACTIONS; ++action)
                out[action] += counterfactual_reach *
                    continuation(apply_action(state, (uint16_t)action, NULL), o);
            return;
        }
        for (action = 0; action < ACTIONS; ++action)
        {
            double r0 = reach0, r1 = reach1;
            double probability = o->policy[info][action];
            if (player == 0) r0 *= probability; else r1 *= probability;
            target_values_walk(apply_action(state, (uint16_t)action, NULL), target,
                               o, chance, r0, r1, out);
        }
    }
}

static void oracle_step(oracle_t *o, unsigned t, int discounted,
                        double alpha, double gamma)
{
    int update_player;
    for (update_player = 0; update_player < 2; ++update_player)
    {
        int i, a;
        double instant[INFOSETS][ACTIONS] = {{0.0}};
        double average_reach[INFOSETS] = {0.0};
        /* In alternating updates, the second player's traversal observes the
           first player's completed update at this same iteration. */
        policy_from_state(o, discounted, alpha, t, update_player);
        for (i = 0; i < INFOSETS; ++i)
        {
            double action_value[ACTIONS] = {0.0, 0.0};
            double node_value = 0.0;
            int phase = i / HANDS;
            int hand = i % HANDS;
            int player = (phase == ROOT || phase == CHECK_BET) ? 0 : 1;
            int d;
            if (player != update_player) continue;
            for (d = 0; d < DEALS; ++d)
            {
                int own_hand = player == 0 ? deals[d][0] : deals[d][1];
                if (own_hand == hand)
                {
                    double own_reach = 1.0;
                    if (phase == CHECK_BET)
                        own_reach = o->policy[ROOT * HANDS + hand][0];
                    average_reach[i] += own_reach / DEALS;
                }
            }
            target_values_walk(&chance_root, i, o, 1.0, 1.0, 1.0,
                               action_value);
            for (a = 0; a < ACTIONS; ++a)
                node_value += o->policy[i][a] * action_value[a] *
                              (player == 0 ? 1.0 : -1.0);
            for (a = 0; a < ACTIONS; ++a)
                instant[i][a] = action_value[a] *
                                (player == 0 ? 1.0 : -1.0) - node_value;
        }
        for (i = 0; i < INFOSETS; ++i)
        {
            int phase = i / HANDS;
            int player = (phase == ROOT || phase == CHECK_BET) ? 0 : 1;
            if (player != update_player) continue;
            for (a = 0; a < ACTIONS; ++a)
            {
                double factor = discounted
                    ? oracle_pdcfr_discount(alpha, t - 1u) : 1.0;
                o->regret[i][a] = factor * o->regret[i][a] + instant[i][a];
                if (o->regret[i][a] < 0.0) o->regret[i][a] = 0.0;
                o->prediction[i][a] = -instant[i][a];
                if (discounted)
                    o->average[i][a] = o->average[i][a] *
                        pow(((double)t - 1.0) / (double)t, gamma) +
                        average_reach[i] * o->policy[i][a];
                else
                    o->average[i][a] += (double)t * (double)t *
                                        average_reach[i] * o->policy[i][a];
                o->previous[i][a] = o->policy[i][a];
            }
        }
    }
}

static void oracle_hs_step(oracle_t *o, unsigned t, double gamma_start,
                           unsigned schedule_horizon)
{
    int i, a;
    double instant[INFOSETS][ACTIONS] = {{0.0}};
    double average_reach[INFOSETS] = {0.0};
    double gamma = gamma_start - 5.0 *
        (double)(t < schedule_horizon ? t : schedule_horizon) /
        (double)schedule_horizon;
    double average_discount = pow((double)t / ((double)t + 1.0), gamma);

    /* HS-PCFR+ uses one simultaneous policy profile for both traversals. */
    policy_from_state(o, 0, 0.0, t, 0);
    for (i = 0; i < INFOSETS; ++i)
    {
        double action_value[ACTIONS] = {0.0, 0.0};
        double node_value = 0.0;
        int phase = i / HANDS;
        int hand = i % HANDS;
        int player = (phase == ROOT || phase == CHECK_BET) ? 0 : 1;
        int d;
        for (d = 0; d < DEALS; ++d)
        {
            int own_hand = player == 0 ? deals[d][0] : deals[d][1];
            if (own_hand == hand)
            {
                double own_reach = 1.0;
                if (phase == CHECK_BET)
                    own_reach = o->policy[ROOT * HANDS + hand][0];
                average_reach[i] += own_reach / DEALS;
            }
        }
        target_values_walk(&chance_root, i, o, 1.0, 1.0, 1.0,
                           action_value);
        for (a = 0; a < ACTIONS; ++a)
            node_value += o->policy[i][a] * action_value[a] *
                          (player == 0 ? 1.0 : -1.0);
        for (a = 0; a < ACTIONS; ++a)
            instant[i][a] = action_value[a] *
                            (player == 0 ? 1.0 : -1.0) - node_value;
    }
    for (i = 0; i < INFOSETS; ++i)
        for (a = 0; a < ACTIONS; ++a)
        {
            o->regret[i][a] += instant[i][a];
            if (o->regret[i][a] < 0.0) o->regret[i][a] = 0.0;
            o->prediction[i][a] = -instant[i][a];
            o->average[i][a] = o->average[i][a] * average_discount +
                                average_reach[i] * o->policy[i][a];
            o->previous[i][a] = o->policy[i][a];
        }
}

static int check_pcfr_plus(void)
{
    unsigned horizon;
    for (horizon = 1u; horizon <= ITERATIONS; ++horizon)
    {
        const char *name = "PCFR+";
        oracle_t oracle;
        pe_solver_config_t config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_solver_t *solver;
        const pe_storage_t *storage;
        unsigned t;
        int info, action;
        memset(&oracle, 0, sizeof(oracle));
        for (info = 0; info < INFOSETS; ++info)
            for (action = 0; action < ACTIONS; ++action)
                oracle.previous[info][action] = 0.5;
        memset(&game, 0, sizeof(game));
        game.root = &chance_root;
        game.user = &game;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_chance = is_chance;
        game.chance_outcome_count = chance_count;
        game.chance_outcome_weight = chance_weight;
        game.apply_chance = apply_chance;
        game.is_terminal = is_terminal;
        game.acting_player = acting_player;
        game.action_count = action_count;
        game.infoset_key = infoset_key;
        game.apply_action = apply_action;
        game.terminal_values = terminal_values;
        config.algorithm.preset = PE_PRESET_PCFR_PLUS;
        config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        config.max_iterations = horizon;
        config.problem.expected_infosets = INFOSETS;
        config.problem.expected_actions = ACTIONS;
        config.problem.expected_combos = 1u;
        deps.vector_game = &game;
        solver = pe_solver_create(&config, &deps);
        if (!solver)
        {
            fprintf(stderr, "%s Kuhn solver creation failed\n", name);
            return 1;
        }
        if (pe_solver_run(solver) != PE_SOLVER_OK)
        {
            fprintf(stderr, "%s Kuhn solve failed at horizon %u\n", name, horizon);
            pe_solver_destroy(solver);
            return 1;
        }
        for (t = 1u; t <= horizon; ++t)
            oracle_step(&oracle, t, 0, 0.0, 0.0);
        storage = (const pe_storage_t *)pe_solver_get_storage_instance(solver);
        for (info = 0; info < INFOSETS; ++info)
        {
            uint64_t key = (uint64_t)(info + 1);
            pe_infoset_id_t id = pe_storage_find(storage, key);
            const double *regret = pe_storage_values_const(storage, id, PE_VALUES_REGRET);
            const double *prediction = pe_storage_values_const(storage, id, PE_VALUES_PREDICTION);
            const double *previous = pe_storage_values_const(storage, id, PE_VALUES_CURRENT);
            const double *average = pe_storage_values_const(storage, id, PE_VALUES_AVERAGE);
            if (id == PE_INFOSET_ID_INVALID || !regret || !prediction || !previous || !average)
            {
                fprintf(stderr, "%s Kuhn infoset %d missing persisted state\n", name, info);
                ++failures;
                continue;
            }
            for (action = 0; action < ACTIONS; ++action)
            {
                if (!matches_oracle(regret[action], oracle.regret[info][action]) ||
                    !matches_oracle(prediction[action], oracle.prediction[info][action]) ||
                    !matches_oracle(previous[action], oracle.previous[info][action]) ||
                    !matches_oracle(average[action], oracle.average[info][action]))
                {
                    fprintf(stderr,
                        "%s Kuhn t=%u info=%d action=%d mismatch: regret %.12g/%.12g prediction %.12g/%.12g policy %.12g/%.12g average %.12g/%.12g\n",
                        name, horizon, info, action,
                        regret[action], oracle.regret[info][action],
                        prediction[action], oracle.prediction[info][action],
                        previous[action], oracle.previous[info][action],
                        average[action], oracle.average[info][action]);
                    ++failures;
                }
            }
        }
        (void)profile_value(game.root, &oracle);
        pe_solver_destroy(solver);
    }
    return 0;
}

static int check_pdcfr_plus(void)
{
    unsigned horizon;
    const double alpha = 2.3;
    const double gamma = 5.0;
    for (horizon = 1u; horizon <= ITERATIONS; ++horizon)
    {
        const char *name = "PDCFR+";
        oracle_t oracle;
        pe_solver_config_t config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_solver_t *solver;
        const pe_storage_t *storage;
        unsigned t;
        int info, action;
        memset(&oracle, 0, sizeof(oracle));
        for (info = 0; info < INFOSETS; ++info)
            for (action = 0; action < ACTIONS; ++action)
                oracle.previous[info][action] = 0.5;
        memset(&game, 0, sizeof(game));
        game.root = &chance_root;
        game.user = &game;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_chance = is_chance;
        game.chance_outcome_count = chance_count;
        game.chance_outcome_weight = chance_weight;
        game.apply_chance = apply_chance;
        game.is_terminal = is_terminal;
        game.acting_player = acting_player;
        game.action_count = action_count;
        game.infoset_key = infoset_key;
        game.apply_action = apply_action;
        game.terminal_values = terminal_values;
        config.algorithm.preset = PE_PRESET_PDCFR_PLUS;
        config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        config.algorithm.pdcfr_alpha = alpha;
        config.algorithm.pdcfr_gamma = gamma;
        config.max_iterations = horizon;
        config.problem.expected_infosets = INFOSETS;
        config.problem.expected_actions = ACTIONS;
        config.problem.expected_combos = 1u;
        deps.vector_game = &game;
        solver = pe_solver_create(&config, &deps);
        if (!solver)
        {
            fprintf(stderr, "%s Kuhn solver creation failed\n", name);
            return 1;
        }
        if (pe_solver_run(solver) != PE_SOLVER_OK)
        {
            fprintf(stderr, "%s Kuhn solve failed at horizon %u\n", name, horizon);
            pe_solver_destroy(solver);
            return 1;
        }
        for (t = 1u; t <= horizon; ++t)
            oracle_step(&oracle, t, 1, alpha, gamma);
        storage = (const pe_storage_t *)pe_solver_get_storage_instance(solver);
        for (info = 0; info < INFOSETS; ++info)
        {
            uint64_t key = (uint64_t)(info + 1);
            pe_infoset_id_t id = pe_storage_find(storage, key);
            const double *regret = pe_storage_values_const(storage, id, PE_VALUES_REGRET);
            const double *prediction = pe_storage_values_const(storage, id, PE_VALUES_PREDICTION);
            const double *previous = pe_storage_values_const(storage, id, PE_VALUES_CURRENT);
            const double *average = pe_storage_values_const(storage, id, PE_VALUES_AVERAGE);
            if (id == PE_INFOSET_ID_INVALID || !regret || !prediction || !previous || !average)
            {
                fprintf(stderr, "%s Kuhn infoset %d missing persisted state\n", name, info);
                ++failures;
                continue;
            }
            for (action = 0; action < ACTIONS; ++action)
            {
                if (!matches_oracle(regret[action], oracle.regret[info][action]) ||
                    !matches_oracle(prediction[action], oracle.prediction[info][action]) ||
                    !matches_oracle(previous[action], oracle.previous[info][action]) ||
                    !matches_oracle(average[action], oracle.average[info][action]))
                {
                    fprintf(stderr,
                        "%s Kuhn t=%u info=%d action=%d mismatch: regret %.12g/%.12g prediction %.12g/%.12g policy %.12g/%.12g average %.12g/%.12g\n",
                        name, horizon, info, action,
                        regret[action], oracle.regret[info][action],
                        prediction[action], oracle.prediction[info][action],
                        previous[action], oracle.previous[info][action],
                        average[action], oracle.average[info][action]);
                    ++failures;
                }
            }
        }
        pe_solver_destroy(solver);
    }
    return 0;
}

static int check_hs_pcfr_plus(double gamma_start, pe_algorithm_preset_t preset)
{
    unsigned horizon;
    char name[32];
    (void)snprintf(name, sizeof(name), "HS-PCFR+(%.0f)", gamma_start);
    for (horizon = 1u; horizon <= ITERATIONS; ++horizon)
    {
        oracle_t oracle;
        pe_solver_config_t config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_solver_t *solver;
        const pe_storage_t *storage;
        unsigned t;
        int info, action;
        memset(&oracle, 0, sizeof(oracle));
        for (info = 0; info < INFOSETS; ++info)
            for (action = 0; action < ACTIONS; ++action)
                oracle.previous[info][action] = 0.5;
        memset(&game, 0, sizeof(game));
        game.root = &chance_root;
        game.user = &game;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_chance = is_chance;
        game.chance_outcome_count = chance_count;
        game.chance_outcome_weight = chance_weight;
        game.apply_chance = apply_chance;
        game.is_terminal = is_terminal;
        game.acting_player = acting_player;
        game.action_count = action_count;
        game.infoset_key = infoset_key;
        game.apply_action = apply_action;
        game.terminal_values = terminal_values;
        config.algorithm.preset = preset;
        config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        config.algorithm.pcfr_schedule_horizon = ITERATIONS;
        config.max_iterations = horizon;
        config.problem.expected_infosets = INFOSETS;
        config.problem.expected_actions = ACTIONS;
        config.problem.expected_combos = 1u;
        deps.vector_game = &game;
        solver = pe_solver_create(&config, &deps);
        if (!solver)
        {
            fprintf(stderr, "%s Kuhn solver creation failed\n", name);
            return 1;
        }
        if (pe_solver_run(solver) != PE_SOLVER_OK)
        {
            fprintf(stderr, "%s Kuhn solve failed at horizon %u\n", name, horizon);
            pe_solver_destroy(solver);
            return 1;
        }
        for (t = 1u; t <= horizon; ++t)
            oracle_hs_step(&oracle, t, gamma_start, ITERATIONS);
        storage = (const pe_storage_t *)pe_solver_get_storage_instance(solver);
        for (info = 0; info < INFOSETS; ++info)
        {
            uint64_t key = (uint64_t)(info + 1);
            pe_infoset_id_t id = pe_storage_find(storage, key);
            const double *regret = pe_storage_values_const(storage, id, PE_VALUES_REGRET);
            const double *prediction = pe_storage_values_const(storage, id, PE_VALUES_PREDICTION);
            const double *previous = pe_storage_values_const(storage, id, PE_VALUES_CURRENT);
            const double *average = pe_storage_values_const(storage, id, PE_VALUES_AVERAGE);
            if (id == PE_INFOSET_ID_INVALID || !regret || !prediction || !previous || !average)
            {
                fprintf(stderr, "%s Kuhn infoset %d missing persisted state\n", name, info);
                ++failures;
                continue;
            }
            for (action = 0; action < ACTIONS; ++action)
                if (!matches_oracle(regret[action], oracle.regret[info][action]) ||
                    !matches_oracle(prediction[action], oracle.prediction[info][action]) ||
                    !matches_oracle(previous[action], oracle.previous[info][action]) ||
                    !matches_oracle(average[action], oracle.average[info][action]))
                {
                    fprintf(stderr,
                        "%s Kuhn t=%u info=%d action=%d mismatch: regret %.12g/%.12g prediction %.12g/%.12g policy %.12g/%.12g average %.12g/%.12g\n",
                        name, horizon, info, action,
                        regret[action], oracle.regret[info][action],
                        prediction[action], oracle.prediction[info][action],
                        previous[action], oracle.previous[info][action],
                        average[action], oracle.average[info][action]);
                    ++failures;
                }
        }
        pe_solver_destroy(solver);
    }
    return 0;
}

int main(void)
{
    failures += check_pcfr_plus();
    failures += check_hs_pcfr_plus(15.0, PE_PRESET_HS_PCFR_PLUS_15);
    failures += check_hs_pcfr_plus(30.0, PE_PRESET_HS_PCFR_PLUS_30);
    failures += check_pdcfr_plus();
    if (failures != 0) return 1;
    puts("test_predictive_kuhn_oracle: PCFR+, HS-PCFR+ and PDCFR+ match independent scalar Kuhn trajectories at iterations 1-4");
    return 0;
}
