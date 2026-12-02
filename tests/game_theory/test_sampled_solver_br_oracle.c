/* Issue #345: exercise sampled solver lanes against an exact Kuhn oracle.
 *
 * The solver traverses the game through its public external-game port. Its
 * exported average policy is read back through the strategy API, then a
 * separate terminal enumerator computes policy value and unilateral best
 * responses. The external BR API is checked against that independent result.
 */

#include <poker_eval/solver/pe_external_best_response.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_solver_config.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

enum { DEAL_COUNT = 6, STRATEGY_COUNT = 64 };

static const int deals[DEAL_COUNT][2] = {
    {0, 1}, {0, 2}, {1, 0}, {1, 2}, {2, 0}, {2, 1}
};

typedef struct
{
    double probability[4][3][2];
} kuhn_policy_t;

typedef struct
{
    const pe_solver_t *solver;
} policy_user_t;

typedef struct
{
    double value;
    double nashconv;
} sampled_metrics_t;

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

#define NODE_DEAL(state) (((int)(uintptr_t)(state) - 1) / 100)
#define NODE_ID(state)   (((int)(uintptr_t)(state) - 1) % 100)

static int is_terminal(const void *state, void *user)
{
    int node = NODE_ID(state);
    (void)user;
    return node == 3 || node == 5 || node == 6 || node == 7 || node == 8;
}

static int acting_player(const void *state, void *user)
{
    int node = NODE_ID(state);
    (void)user;
    if (node == 0 || node == 4) return 0;
    if (node == 1 || node == 2) return 1;
    return -1;
}

static uint16_t action_count(const void *state, void *user)
{
    int node = NODE_ID(state);
    (void)user;
    return node == 0 || node == 1 || node == 2 || node == 4 ? 2u : 0u;
}

static uint64_t infoset_key(const void *state, void *user)
{
    int deal = NODE_DEAL(state);
    int node = NODE_ID(state);
    int card = node == 0 || node == 4 ? deals[deal][0] : deals[deal][1];
    int history = node == 0 ? 0 : node == 1 ? 1 : node == 2 ? 2 : 3;
    (void)user;
    return (uint64_t)(card * 16 + history);
}

static const void *apply_action(const void *state, uint16_t action, void *user)
{
    int deal = NODE_DEAL(state);
    int node = NODE_ID(state);
    (void)user;
    if (action > 1u) return NULL;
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

static double uniform_probability(const void *state, uint64_t infoset,
                                 uint16_t action, void *user)
{
    (void)state; (void)infoset; (void)action; (void)user;
    return 0.5;
}

static double terminal_value(const void *state, int player, void *user)
{
    int deal = NODE_DEAL(state);
    int node = NODE_ID(state);
    int p0_wins = deals[deal][0] > deals[deal][1];
    double p0;
    (void)user;
    switch (node)
    {
    case 3: p0 = p0_wins ? 1.0 : -1.0; break;
    case 5: p0 = 1.0; break;
    case 6: p0 = p0_wins ? 2.0 : -2.0; break;
    case 7: p0 = -1.0; break;
    case 8: p0 = p0_wins ? 2.0 : -2.0; break;
    default: p0 = 0.0; break;
    }
    return player == 0 ? p0 : -p0;
}

static int sample_chance(const void *state, pe_rng_t *rng,
                         pe_chance_sample_t *out, void *user)
{
    (void)user;
    if (NODE_ID(state) != 9 || rng == NULL || out == NULL) return -1;
    out->outcome = (int)pe_rng_below(rng, DEAL_COUNT);
    out->importance_ratio = 1.0;
    return 0;
}

static const void *apply_chance(const void *state, int outcome, void *user)
{
    (void)state; (void)user;
    if (outcome < 0 || outcome >= DEAL_COUNT) return NULL;
    return (const void *)(uintptr_t)(outcome * 100 + 1);
}

static uint32_t chance_count(const void *state, void *user)
{
    (void)state; (void)user;
    return DEAL_COUNT;
}

static void init_game(pe_external_game_t *game)
{
    memset(game, 0, sizeof(*game));
    game->root = (const void *)(uintptr_t)10u;
    game->player_count = 2u;
    game->is_terminal = is_terminal;
    game->acting_player = acting_player;
    game->action_count = action_count;
    game->infoset_key = infoset_key;
    game->apply_action = apply_action;
    game->action_probability = uniform_probability;
    game->terminal_value = terminal_value;
    game->sample_chance_with_user = sample_chance;
    game->apply_chance = apply_chance;
    game->chance_outcome_count = chance_count;
}

static double payoff(int deal, int node)
{
    int p0_wins = deals[deal][0] > deals[deal][1];
    switch (node)
    {
    case 3: return p0_wins ? 1.0 : -1.0;
    case 5: return 1.0;
    case 6: return p0_wins ? 2.0 : -2.0;
    case 7: return -1.0;
    case 8: return p0_wins ? 2.0 : -2.0;
    default: return 0.0;
    }
}

static double enumerate_value(int deal, int node, const kuhn_policy_t *policy,
                              int br_player, uint32_t br_bits)
{
    int player, card, history, action;
    double value = 0.0;
    if (node == 3 || node == 5 || node == 6 || node == 7 || node == 8)
        return payoff(deal, node);
    if (node == 0 || node == 4)
    {
        player = 0;
        card = deals[deal][0];
        history = node == 0 ? 0 : 3;
    }
    else
    {
        player = 1;
        card = deals[deal][1];
        history = node == 1 ? 1 : 2;
    }
    for (action = 0; action < 2; ++action)
    {
        double probability;
        int next_node;
        if (player == br_player)
        {
            int player_history = player == 0 ? (history == 0 ? 0 : 1)
                                             : (history == 1 ? 0 : 1);
            uint32_t bit = (uint32_t)(player_history * 3 + card);
            probability = action == (int)((br_bits >> bit) & 1u) ? 1.0 : 0.0;
        }
        else
            probability = policy->probability[history][card][action];
        if (probability == 0.0) continue;

        if (node == 0) next_node = action ? 2 : 1;
        else if (node == 1) next_node = action ? 4 : 3;
        else if (node == 2) next_node = action ? 6 : 5;
        else next_node = action ? 8 : 7;
        value += probability * enumerate_value(deal, next_node, policy,
                                               br_player, br_bits);
    }
    return value;
}

static double policy_value(const kuhn_policy_t *policy)
{
    double value = 0.0;
    for (int deal = 0; deal < DEAL_COUNT; ++deal)
        value += enumerate_value(deal, 0, policy, -1, 0u);
    return value / DEAL_COUNT;
}

static double best_response_value(const kuhn_policy_t *policy, int player)
{
    double best = -INFINITY;
    for (uint32_t bits = 0u; bits < STRATEGY_COUNT; ++bits)
    {
        double value = 0.0;
        for (int deal = 0; deal < DEAL_COUNT; ++deal)
        {
            double p0 = enumerate_value(deal, 0, policy, player, bits);
            value += player == 0 ? p0 : -p0;
        }
        value /= DEAL_COUNT;
        if (value > best) best = value;
    }
    return best;
}

static int read_policy(const pe_solver_t *solver, kuhn_policy_t *out)
{
    for (int history = 0; history < 4; ++history)
        for (int card = 0; card < 3; ++card)
        {
            uint64_t wanted_key = (uint64_t)(card * 16 + history);
            size_t index;
            int found = 0;
            for (index = 0u; index < pe_solver_strategy_count(solver); ++index)
            {
                uint64_t key = 0u;
                pe_strategy_query_t query = {0u};
                pe_strategy_view_t view = {0};
                if (pe_solver_strategy_key_at(solver, (uint32_t)index, &key) !=
                    PE_SOLVER_OK)
                    return -1;
                if (key != wanted_key) continue;
                query.infoset = (uint32_t)index;
                if (pe_solver_strategy(solver, &query, &view) != PE_SOLVER_OK ||
                    view.action_count != 2u || view.combo_count != 1u ||
                    view.count != 2u || view.values == NULL ||
                    !isfinite(view.values[0]) || !isfinite(view.values[1]) ||
                    view.values[0] < 0.0 || view.values[1] < 0.0 ||
                    fabs(view.values[0] + view.values[1] - 1.0) > 1e-10)
                    return -1;
                out->probability[history][card][0] = view.values[0];
                out->probability[history][card][1] = view.values[1];
                found = 1;
                break;
            }
            /* Some card/history pairs are unreachable in Kuhn; the solver
               still exports all six infosets for each player. */
            if (!found) return -1;
        }
    return 0;
}

static double solver_probability(const void *state, uint64_t key,
                                 uint16_t action, void *user)
{
    policy_user_t *policy = (policy_user_t *)user;
    size_t index;
    if (policy == NULL || policy->solver == NULL || action >= 2u)
        return NAN;
    for (index = 0u; index < pe_solver_strategy_count(policy->solver); ++index)
    {
        uint64_t actual_key = 0u;
        pe_strategy_query_t query = {0u};
        pe_strategy_view_t view = {0};
        if (pe_solver_strategy_key_at(policy->solver, (uint32_t)index,
                                      &actual_key) != PE_SOLVER_OK)
            return NAN;
        if (actual_key != key) continue;
        query.infoset = (uint32_t)index;
        if (pe_solver_strategy(policy->solver, &query, &view) != PE_SOLVER_OK ||
            view.action_count != 2u || view.combo_count != 1u ||
            view.count != 2u || view.values == NULL)
            return NAN;
        (void)state;
        return view.values[action];
    }
    return NAN;
}

static void check_sampled_preset(pe_algorithm_preset_t preset,
                                 const char *name, uint64_t seed,
                                 sampled_metrics_t *out_metrics)
{
    pe_solver_config_t config = pe_solver_config_default();
    pe_solver_deps_t deps = pe_solver_deps_default();
    pe_external_game_t game, evaluation_game;
    pe_external_br_config_t br_config = pe_external_br_config_default();
    pe_external_br_result_t measured[2];
    pe_solver_t *solver;
    pe_metrics_t metrics;
    kuhn_policy_t policy = {0};
    policy_user_t user;
    double value, br[2], gap[2];

    init_game(&game);
    config.algorithm.preset = preset;
    config.max_iterations = 10000u;
    config.problem.expected_infosets = 12u;
    config.problem.expected_actions = 2u;
    config.problem.expected_combos = 1u;
    config.seed = seed;
    config.br_mode = PE_BR_EXACT;
    config.exploitability_interval = config.max_iterations;
    deps.external_game = &game;
    solver = pe_solver_create(&config, &deps);
    CHECK(solver != NULL, "%s solver creation failed", name);
    if (solver == NULL) return;
    CHECK(pe_solver_run(solver) == PE_SOLVER_OK, "%s solve failed", name);
    if (pe_solver_metrics(solver, &metrics) != PE_SOLVER_OK)
    {
        CHECK(0, "%s metrics unavailable", name);
        pe_solver_destroy(solver);
        return;
    }
    CHECK(metrics.br_mode == PE_BR_EXACT &&
              metrics.guarantee == PE_GUARANTEE_NASH,
          "%s sampled traversal must keep exact final BR metadata", name);
    CHECK(read_policy(solver, &policy) == 0,
          "%s average strategy was not fully readable and normalized", name);
    value = policy_value(&policy);
    br[0] = best_response_value(&policy, 0);
    br[1] = best_response_value(&policy, 1);
    gap[0] = br[0] - value;
    gap[1] = br[1] + value;
    if (out_metrics != NULL)
    {
        out_metrics->value = value;
        out_metrics->nashconv = gap[0] + gap[1];
    }

    user.solver = solver;
    evaluation_game = game;
    evaluation_game.action_probability = solver_probability;
    evaluation_game.user = &user;
    br_config.mode = PE_BR_EXACT;
    br_config.max_depth = 64u;
    for (int player = 0; player < 2; ++player)
    {
        CHECK(pe_external_best_response_exact(&evaluation_game,
                                               (uint8_t)player,
                                               &br_config,
                                               &measured[player]) == PE_BR_OK,
              "%s exact BR measurement failed for player %d", name, player);
        CHECK(fabs(measured[player].policy_value -
                   (player == 0 ? value : -value)) < 1e-10 &&
                  fabs(measured[player].br_value - br[player]) < 1e-10 &&
                  fabs(measured[player].br_gap - gap[player]) < 1e-10,
              "%s solver BR disagrees with direct enumeration for player %d",
              name, player);
    }
    CHECK(fabs(metrics.br_gap[0] - gap[0]) < 1e-10 &&
              fabs(metrics.br_gap[1] - gap[1]) < 1e-10 &&
              fabs(metrics.exploitability_raw - (gap[0] + gap[1])) < 1e-10,
          "%s final solver telemetry disagrees with direct enumeration "
          "(metrics %.12g/%.12g/%.12g, oracle %.12g/%.12g/%.12g)",
          name, metrics.br_gap[0], metrics.br_gap[1],
          metrics.exploitability_raw, gap[0], gap[1], gap[0] + gap[1]);
    pe_solver_destroy(solver);
}

int main(void)
{
    static const struct
    {
        pe_algorithm_preset_t preset;
        const char *name;
    } cases[] = {
        {PE_PRESET_EXTERNAL_MCCFR, "external-sampling"},
        {PE_PRESET_OUTCOME_MCCFR, "outcome-sampling"}
    };
    sampled_metrics_t results[2][3] = {{{0.0, 0.0}}};
    for (size_t i = 0u; i < sizeof(cases) / sizeof(cases[0]); ++i)
        for (uint64_t seed = 0x345u; seed < 0x348u; ++seed)
            check_sampled_preset(cases[i].preset, cases[i].name, seed,
                                 &results[i][seed - 0x345u]);
    {
        double mean_value[2] = {0.0, 0.0};
        double mean_nashconv[2] = {0.0, 0.0};
        double paired_value_delta[3];
        double paired_nashconv_delta[3];
        double mean_value_delta = 0.0;
        double mean_nashconv_delta = 0.0;
        double value_delta_se = 0.0;
        double nashconv_delta_se = 0.0;
        const double exact_kuhn_value = -1.0 / 18.0;
        for (size_t method = 0u; method < 2u; ++method)
        {
            for (size_t seed_index = 0u; seed_index < 3u; ++seed_index)
            {
                mean_value[method] += results[method][seed_index].value / 3.0;
                mean_nashconv[method] +=
                    results[method][seed_index].nashconv / 3.0;
            }
            CHECK(fabs(mean_value[method] - exact_kuhn_value) <= 0.02,
                  "%s seeded mean policy value %.9f is outside 0.02 of "
                  "the exact Kuhn value %.9f",
                  cases[method].name, mean_value[method], exact_kuhn_value);
            CHECK(mean_nashconv[method] <= 0.12,
                  "%s seeded mean NashConv %.9f exceeds the 0.12 smoke "
                  "threshold",
                  cases[method].name, mean_nashconv[method]);
        }
        for (size_t seed_index = 0u; seed_index < 3u; ++seed_index)
        {
            paired_value_delta[seed_index] =
                results[1][seed_index].value - results[0][seed_index].value;
            paired_nashconv_delta[seed_index] =
                results[1][seed_index].nashconv -
                results[0][seed_index].nashconv;
            mean_value_delta += paired_value_delta[seed_index] / 3.0;
            mean_nashconv_delta += paired_nashconv_delta[seed_index] / 3.0;
        }
        for (size_t seed_index = 0u; seed_index < 3u; ++seed_index)
        {
            double value_residual = paired_value_delta[seed_index] -
                                    mean_value_delta;
            double nashconv_residual = paired_nashconv_delta[seed_index] -
                                       mean_nashconv_delta;
            value_delta_se += value_residual * value_residual;
            nashconv_delta_se += nashconv_residual * nashconv_residual;
        }
        value_delta_se = sqrt(value_delta_se / 6.0);
        nashconv_delta_se = sqrt(nashconv_delta_se / 6.0);
        CHECK(fabs(mean_value_delta) <= 0.02,
              "paired sampled-method mean value delta %.9f exceeds 0.02",
              mean_value_delta);
        CHECK(fabs(mean_nashconv_delta) <= 0.10,
              "paired sampled-method mean NashConv delta %.9f exceeds 0.10",
              mean_nashconv_delta);
        printf("sampled Kuhn 10k/3-seed mean: external value=%.6f "
               "NashConv=%.6f; outcome value=%.6f NashConv=%.6f\n",
               mean_value[0], mean_nashconv[0],
               mean_value[1], mean_nashconv[1]);
        printf("paired outcome-external deltas: value=%.6f +/- %.6f SE, "
               "NashConv=%.6f +/- %.6f SE\n",
               mean_value_delta, value_delta_se,
               mean_nashconv_delta, nashconv_delta_se);
    }
    if (failures != 0)
    {
        fprintf(stderr, "%d sampled-solver oracle assertion(s) failed\n",
                failures);
        return 1;
    }
    puts("Sampled solver exact BR oracle passed.");
    return 0;
}
