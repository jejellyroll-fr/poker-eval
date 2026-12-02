/*
 * Exhaustive game-tree checks for the experimental WOP-CFR and VAD-CFR
 * presets. The game descriptions and policy-value enumerator live in this
 * test adapter; production remains behind the existing vector-game port.
 */

#include <poker_eval/solver/pe_best_response.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_traversal.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static int failures;

#define CHECK(condition, ...)                                              \
    do                                                                     \
    {                                                                      \
        if (!(condition))                                                  \
        {                                                                  \
            fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__);        \
            fprintf(stderr, __VA_ARGS__);                                 \
            fputc('\n', stderr);                                           \
            failures++;                                                    \
        }                                                                  \
    } while (0)

typedef enum
{
    EXHAUSTIVE_KUHN = 0,
    EXHAUSTIVE_LEDUC = 1
} exhaustive_game_kind_t;

typedef struct
{
    exhaustive_game_kind_t kind;
    const pe_solver_t *solver;
} exhaustive_game_user_t;

#define EXHAUSTIVE_ROOT_KEY UINT64_MAX

/* Kuhn: J=0 < Q=1 < K=2; phase bits match the independent legacy fixture. */
enum
{
    KUHN_ROOT = 0,
    KUHN_P2_CHECK = 1,
    KUHN_P1_RESPONSE = 2,
    KUHN_P2_RESPONSE = 3,
    KUHN_TERMINAL = 4
};

static uint64_t kuhn_state(int p0, int p1, int phase, int last)
{
    return (uint64_t)(p0 & 3) | ((uint64_t)(p1 & 3) << 2) |
           ((uint64_t)(phase & 7) << 4) | ((uint64_t)(last & 3) << 7);
}

static void kuhn_decode(uint64_t key, int *p0, int *p1, int *phase, int *last)
{
    *p0 = (int)(key & 3u);
    *p1 = (int)((key >> 2) & 3u);
    *phase = (int)((key >> 4) & 7u);
    *last = (int)((key >> 7) & 3u);
}

static double kuhn_utility_p0(uint64_t key)
{
    int p0, p1, phase, last;
    kuhn_decode(key, &p0, &p1, &phase, &last);
    if (phase == KUHN_TERMINAL + KUHN_P2_CHECK)
        return p0 > p1 ? 1.0 : -1.0;
    if (phase == KUHN_TERMINAL + KUHN_P1_RESPONSE)
        return last == 0 ? -1.0 : (p0 > p1 ? 2.0 : -2.0);
    if (phase == KUHN_TERMINAL + KUHN_P2_RESPONSE)
        return last == 0 ? 1.0 : (p0 > p1 ? 2.0 : -2.0);
    return 0.0;
}

static uint64_t kuhn_step(uint64_t key, uint16_t action)
{
    int p0, p1, phase, last;
    kuhn_decode(key, &p0, &p1, &phase, &last);
    switch (phase)
    {
    case KUHN_ROOT:
        return kuhn_state(p0, p1, action == 0u ? KUHN_P2_CHECK :
                          KUHN_P2_RESPONSE, action);
    case KUHN_P2_CHECK:
        return kuhn_state(p0, p1, action == 0u
                          ? KUHN_TERMINAL + KUHN_P2_CHECK
                          : KUHN_P1_RESPONSE, action);
    case KUHN_P1_RESPONSE:
        return kuhn_state(p0, p1, KUHN_TERMINAL + KUHN_P1_RESPONSE, action);
    case KUHN_P2_RESPONSE:
        return kuhn_state(p0, p1, KUHN_TERMINAL + KUHN_P2_RESPONSE, action);
    default:
        return key;
    }
}

/* Compact reference rules for two-round, no-fold Leduc (6 physical cards). */
enum { LEDUC_R1 = 0, LEDUC_PUBLIC = 1, LEDUC_R2 = 2, LEDUC_SHOWDOWN = 3 };

typedef struct
{
    int p0, p1, public_card;
    int phase, turn, raises, to_call, checks, contribution0, contribution1;
} leduc_state_t;

static uint64_t leduc_encode(const leduc_state_t *state)
{
    uint64_t key = 0u;
    key |= (uint64_t)(state->p0 & 7);
    key |= (uint64_t)(state->p1 & 7) << 3;
    key |= (uint64_t)((state->public_card < 0 ? 7 : state->public_card) & 7) << 6;
    key |= (uint64_t)(state->phase & 3) << 9;
    key |= (uint64_t)(state->turn & 1) << 11;
    key |= (uint64_t)(state->raises & 3) << 12;
    key |= (uint64_t)(state->to_call & 3) << 14;
    key |= (uint64_t)(state->checks & 1) << 16;
    key |= (uint64_t)(state->contribution0 & 7) << 17;
    key |= (uint64_t)(state->contribution1 & 7) << 20;
    return key;
}

static void leduc_decode(uint64_t key, leduc_state_t *state)
{
    int public_card;
    state->p0 = (int)(key & 7u);
    state->p1 = (int)((key >> 3) & 7u);
    public_card = (int)((key >> 6) & 7u);
    state->public_card = public_card == 7 ? -1 : public_card;
    state->phase = (int)((key >> 9) & 3u);
    state->turn = (int)((key >> 11) & 1u);
    state->raises = (int)((key >> 12) & 3u);
    state->to_call = (int)((key >> 14) & 3u);
    state->checks = (int)((key >> 16) & 1u);
    state->contribution0 = (int)((key >> 17) & 7u);
    state->contribution1 = (int)((key >> 20) & 7u);
}

static int leduc_showdown(int p0, int p1, int public_card)
{
    const int rank0 = p0 >> 1;
    const int rank1 = p1 >> 1;
    const int public_rank = public_card >> 1;
    const int pair0 = rank0 == public_rank;
    const int pair1 = rank1 == public_rank;
    if (pair0 != pair1)
        return pair0 ? 1 : -1;
    return rank0 > rank1 ? 1 : (rank0 < rank1 ? -1 : 0);
}

static uint64_t leduc_step(uint64_t key, uint16_t action)
{
    leduc_state_t state;
    leduc_decode(key, &state);
    if (action == 0u)
    {
        if (state.to_call > 0)
        {
            if (state.turn == 0)
                state.contribution0 += state.to_call * 2;
            else
                state.contribution1 += state.to_call * 2;
            state.to_call = 0;
            state.phase = state.phase == LEDUC_R1 ? LEDUC_PUBLIC : LEDUC_SHOWDOWN;
        }
        else if (state.checks > 0)
            state.phase = state.phase == LEDUC_R1 ? LEDUC_PUBLIC : LEDUC_SHOWDOWN;
        else
        {
            state.checks = 1;
            state.turn = 1 - state.turn;
        }
    }
    else
    {
        if (state.raises >= 2)
            return key;
        if (state.turn == 0)
            state.contribution0 += 2;
        else
            state.contribution1 += 2;
        state.to_call = 1;
        state.raises++;
        state.checks = 0;
        state.turn = 1 - state.turn;
    }
    return leduc_encode(&state);
}

static int is_chance(const void *state, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (key == EXHAUSTIVE_ROOT_KEY)
        return 1;
    if (adapter->kind == EXHAUSTIVE_KUHN)
        return 0;
    {
        leduc_state_t decoded;
        leduc_decode(key, &decoded);
        return decoded.phase == LEDUC_PUBLIC;
    }
}

static uint16_t chance_count(const void *state, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (adapter->kind == EXHAUSTIVE_KUHN)
        return key == EXHAUSTIVE_ROOT_KEY ? 6u : 0u;
    if (key == EXHAUSTIVE_ROOT_KEY)
        return 30u;
    return 4u;
}

static double chance_weight(const void *state, uint16_t outcome, void *user)
{
    const uint16_t count = chance_count(state, user);
    (void)outcome;
    return count == 0u ? 0.0 : 1.0 / (double)count;
}

static const void *apply_chance(const void *state, int outcome, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (adapter->kind == EXHAUSTIVE_KUHN)
    {
        static const int pairs[6][2] = {
            {0, 1}, {0, 2}, {1, 0}, {1, 2}, {2, 0}, {2, 1}
        };
        if (key != EXHAUSTIVE_ROOT_KEY || outcome < 0 || outcome >= 6)
            return NULL;
        return (const void *)(uintptr_t)kuhn_state(
            pairs[outcome][0], pairs[outcome][1], KUHN_ROOT, 0);
    }
    if (key == EXHAUSTIVE_ROOT_KEY)
    {
        int index = 0;
        for (int p0 = 0; p0 < 6; ++p0)
            for (int p1 = 0; p1 < 6; ++p1)
                if (p0 != p1 && index++ == outcome)
                {
                    leduc_state_t dealt = {
                        .p0 = p0, .p1 = p1, .public_card = -1,
                        .phase = LEDUC_R1, .turn = 0, .raises = 0,
                        .to_call = 0, .checks = 0,
                        .contribution0 = 1, .contribution1 = 1
                    };
                    return (const void *)(uintptr_t)leduc_encode(&dealt);
                }
    }
    else
    {
        leduc_state_t old_state;
        int index = 0;
        leduc_decode(key, &old_state);
        for (int card = 0; card < 6; ++card)
            if (card != old_state.p0 && card != old_state.p1 &&
                index++ == outcome)
            {
                old_state.public_card = card;
                old_state.phase = LEDUC_R2;
                old_state.turn = 0;
                old_state.raises = 0;
                old_state.to_call = 0;
                old_state.checks = 0;
                return (const void *)(uintptr_t)leduc_encode(&old_state);
            }
    }
    return NULL;
}

static int is_terminal(const void *state, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (key == EXHAUSTIVE_ROOT_KEY)
        return 0;
    if (adapter->kind == EXHAUSTIVE_KUHN)
        return ((key >> 4) & 7u) >= KUHN_TERMINAL;
    {
        leduc_state_t decoded;
        leduc_decode(key, &decoded);
        return decoded.phase == LEDUC_SHOWDOWN;
    }
}

static int acting_player(const void *state, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (adapter->kind == EXHAUSTIVE_KUHN)
    {
        const int phase = (int)((key >> 4) & 7u);
        if (phase == KUHN_ROOT || phase == KUHN_P1_RESPONSE)
            return 0;
        if (phase == KUHN_P2_CHECK || phase == KUHN_P2_RESPONSE)
            return 1;
        return -1;
    }
    {
        leduc_state_t decoded;
        leduc_decode(key, &decoded);
        return decoded.phase == LEDUC_R1 || decoded.phase == LEDUC_R2
            ? decoded.turn : -1;
    }
}

static uint16_t action_count(const void *state, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (is_terminal(state, user) || is_chance(state, user))
        return 0u;
    if (adapter->kind == EXHAUSTIVE_KUHN)
        return 2u;
    {
        leduc_state_t decoded;
        leduc_decode(key, &decoded);
        return decoded.raises >= 2 ? 1u : 2u;
    }
}

static uint64_t infoset_key(const void *state, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (adapter->kind == EXHAUSTIVE_KUHN)
    {
        int p0, p1, phase, last;
        int private_card;
        kuhn_decode(key, &p0, &p1, &phase, &last);
        (void)last;
        private_card = phase == KUHN_ROOT || phase == KUHN_P1_RESPONSE ? p0 : p1;
        return (UINT64_C(1) << 60) | ((uint64_t)private_card << 8) |
               (uint64_t)phase;
    }
    {
        leduc_state_t decoded;
        uint64_t result = UINT64_C(1) << 60;
        leduc_decode(key, &decoded);
        result |= (uint64_t)((decoded.turn == 0 ? decoded.p0 : decoded.p1) & 7);
        result |= (uint64_t)(decoded.phase & 3) << 3;
        result |= (uint64_t)(decoded.raises & 3) << 5;
        result |= (uint64_t)(decoded.to_call & 3) << 7;
        result |= (uint64_t)(decoded.checks & 1) << 9;
        if (decoded.phase == LEDUC_R2)
            result |= (uint64_t)(decoded.public_card & 7) << 10;
        return result;
    }
}

static const void *apply_action(const void *state, uint16_t action, void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    if (action >= action_count(state, user))
        return NULL;
    return (const void *)(uintptr_t)(adapter->kind == EXHAUSTIVE_KUHN
        ? kuhn_step(key, action) : leduc_step(key, action));
}

static int terminal_values(const void *state, const pe_reach_vec_t *reach,
                           pe_value_vec_t *values, uint8_t player_count,
                           void *user)
{
    const uint64_t key = (uint64_t)(uintptr_t)state;
    const exhaustive_game_user_t *adapter = user;
    double utility;
    (void)reach;
    if (player_count != 2u || values[0].n != 1u || values[1].n != 1u)
        return -1;
    if (adapter->kind == EXHAUSTIVE_KUHN)
        utility = kuhn_utility_p0(key);
    else
    {
        leduc_state_t decoded;
        int winner;
        leduc_decode(key, &decoded);
        winner = leduc_showdown(decoded.p0, decoded.p1, decoded.public_card);
        utility = winner > 0 ? (double)decoded.contribution1 :
                  (winner < 0 ? -(double)decoded.contribution0 : 0.0);
    }
    values[0].v[0] = utility;
    values[1].v[0] = -utility;
    return 0;
}

static int solver_strategy(const void *state, uint64_t key, uint16_t action,
                           pe_value_vec_t *out, void *user)
{
    const exhaustive_game_user_t *adapter = user;
    if (adapter->solver == NULL || out == NULL || out->n != 1u ||
        action >= action_count(state, user))
        return -1;
    const size_t count = pe_solver_strategy_count(adapter->solver);
    for (size_t index = 0u; index < count; ++index)
    {
        uint64_t stored_key = 0u;
        pe_strategy_query_t query = {0u};
        pe_strategy_view_t view = {0};
        if (pe_solver_strategy_key_at(adapter->solver, (uint32_t)index,
                                      &stored_key) != PE_SOLVER_OK)
            return -1;
        if (stored_key != key)
            continue;
        query.infoset = (uint32_t)index;
        if (pe_solver_strategy(adapter->solver, &query, &view) != PE_SOLVER_OK ||
            view.combo_count != 1u || view.action_count != action_count(state, user) ||
            view.count != view.action_count || view.values == NULL)
            return -1;
        out->v[0] = view.values[action];
        return 0;
    }
    return -1;
}

static double enumerate_policy_value(const pe_vector_game_t *game,
                                     const void *state, size_t *terminals,
                                     int *error)
{
    const uint16_t actions = game->action_count(state, game->user);
    if (game->is_chance(state, game->user))
    {
        const uint16_t count = game->chance_outcome_count(state, game->user);
        double result = 0.0;
        for (uint16_t outcome = 0u; outcome < count; ++outcome)
        {
            const void *child = game->apply_chance(state, outcome, game->user);
            if (child == NULL)
            {
                *error = 1;
                return 0.0;
            }
            result += game->chance_outcome_weight(state, outcome, game->user) *
                      enumerate_policy_value(game, child, terminals, error);
        }
        return result;
    }
    if (game->is_terminal(state, game->user))
    {
        ++*terminals;
        /* The terminal utility formula is re-derived here, outside solver API. */
        if (((exhaustive_game_user_t *)game->user)->kind == EXHAUSTIVE_KUHN)
            return kuhn_utility_p0((uint64_t)(uintptr_t)state);
        {
            leduc_state_t decoded;
            int winner;
            leduc_decode((uint64_t)(uintptr_t)state, &decoded);
            winner = leduc_showdown(decoded.p0, decoded.p1, decoded.public_card);
            return winner > 0 ? (double)decoded.contribution1 :
                   (winner < 0 ? -(double)decoded.contribution0 : 0.0);
        }
    }
    {
        const int actor = game->acting_player(state, game->user);
        const uint64_t key = game->infoset_key(state, game->user);
        double value = 0.0;
        if (actions == 0u || actor < 0 || actor > 1)
        {
            *error = 1;
            return 0.0;
        }
        for (uint16_t action = 0u; action < actions; ++action)
        {
            pe_value_vec_t probability = {0};
            const void *child = game->apply_action(state, action, game->user);
            probability.n = 1u;
            probability.v = (double[1]){0.0};
            if (child == NULL || game->strategy(state, key, action,
                                                &probability, game->user) != 0)
            {
                *error = 1;
                return 0.0;
            }
            value += probability.v[0] * enumerate_policy_value(
                game, child, terminals, error);
        }
        return value;
    }
}

static void init_game(pe_vector_game_t *game,
                      exhaustive_game_user_t *adapter,
                      exhaustive_game_kind_t kind)
{
    memset(game, 0, sizeof(*game));
    adapter->kind = kind;
    adapter->solver = NULL;
    game->root = (const void *)(uintptr_t)EXHAUSTIVE_ROOT_KEY;
    game->user = adapter;
    game->player_count = 2u;
    game->combo_count = 1u;
    game->is_chance = is_chance;
    game->chance_outcome_count = chance_count;
    game->chance_outcome_weight = chance_weight;
    game->apply_chance = apply_chance;
    game->is_terminal = is_terminal;
    game->acting_player = acting_player;
    game->action_count = action_count;
    game->infoset_key = infoset_key;
    game->apply_action = apply_action;
    game->terminal_values = terminal_values;
}

static void check_exhaustive_game(pe_algorithm_preset_t preset,
                                  const char *algorithm_name,
                                  exhaustive_game_kind_t kind,
                                  const char *game_name,
                                  uint64_t iterations,
                                  size_t minimum_terminals)
{
    pe_solver_config_t config = pe_solver_config_default();
    pe_solver_deps_t deps = pe_solver_deps_default();
    pe_vector_game_t game;
    exhaustive_game_user_t adapter;
    pe_solver_t *solver;
    pe_best_response_vector_config_t br_config =
        pe_best_response_vector_config_default();
    pe_exploitability_vector_result_t measured = {0};
    double independent_value;
    size_t terminals = 0u;
    int enumeration_error = 0;

    init_game(&game, &adapter, kind);
    config.algorithm.preset = preset;
    config.max_iterations = iterations;
    config.problem.expected_infosets = 2u;
    config.problem.expected_actions = 2u;
    config.problem.expected_combos = 1u;
    config.execution.cpu_threads = 1u;
    config.execution.deterministic = 1;
    deps.vector_game = &game;
    deps.storage = pe_storage_ram_ops();

    solver = pe_solver_create(&config, &deps);
    CHECK(solver != NULL, "%s/%s solver creation failed", game_name,
          algorithm_name);
    if (solver == NULL)
        return;
    adapter.solver = solver;
    {
        const pe_solver_status_t run_status = pe_solver_run(solver);
        if (run_status != PE_SOLVER_OK)
        {
            CHECK(0, "%s/%s solve failed with status %d", game_name,
                  algorithm_name, (int)run_status);
            pe_solver_destroy(solver);
            return;
        }
    }
    game.strategy = solver_strategy;
    independent_value = enumerate_policy_value(&game, game.root, &terminals,
                                               &enumeration_error);
    CHECK(!enumeration_error && terminals >= minimum_terminals,
          "%s/%s independent oracle did not enumerate the complete tree "
          "(terminals=%zu error=%d)", game_name, algorithm_name, terminals,
          enumeration_error);
    CHECK(pe_exploitability_vector(&game, &br_config, &measured) ==
              PE_SOLVER_OK,
          "%s/%s exact exploitability evaluation failed", game_name,
          algorithm_name);
    CHECK(isfinite(independent_value) &&
              fabs(measured.policy_value[0] - independent_value) < 1e-10,
          "%s/%s policy value disagrees with exhaustive enumeration "
          "(oracle=%.12g solver=%.12g)", game_name, algorithm_name,
          independent_value, measured.policy_value[0]);
    CHECK(isfinite(measured.br_gap[0]) && isfinite(measured.br_gap[1]) &&
              measured.br_gap[0] >= -1e-10 && measured.br_gap[1] >= -1e-10 &&
              isfinite(measured.exploitability_raw),
          "%s/%s exact best response produced invalid deviation gains",
          game_name, algorithm_name);
    CHECK(fabs(measured.policy_value[0] + measured.policy_value[1]) < 1e-10,
          "%s/%s zero-sum policy values do not cancel", game_name,
          algorithm_name);
    printf("  %s/%s: iter=%llu terminals=%zu value=%.8f NashConv=%.8f\n",
           game_name, algorithm_name, (unsigned long long)iterations,
           terminals, independent_value, measured.exploitability_raw);
    pe_solver_destroy(solver);
}

int main(void)
{
    static const struct
    {
        pe_algorithm_preset_t preset;
        const char *name;
    } algorithms[] = {
        {PE_PRESET_WOP_CFR, "WOP-CFR"},
        {PE_PRESET_VAD_CFR, "VAD-CFR"}
    };
    puts("Exhaustive WOP/VAD Kuhn and Leduc references:");
    for (size_t index = 0u; index < sizeof(algorithms) / sizeof(algorithms[0]);
         ++index)
    {
        check_exhaustive_game(algorithms[index].preset, algorithms[index].name,
                              EXHAUSTIVE_KUHN, "Kuhn", 1000u, 30u);
        check_exhaustive_game(algorithms[index].preset, algorithms[index].name,
                              EXHAUSTIVE_LEDUC, "Leduc", 1000u, 1000u);
    }
    if (failures != 0)
    {
        fprintf(stderr, "%d exhaustive-game assertion(s) failed\n", failures);
        return 1;
    }
    puts("Exhaustive WOP/VAD game-tree checks passed.");
    return 0;
}
