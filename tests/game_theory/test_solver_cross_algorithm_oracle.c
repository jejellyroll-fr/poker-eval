/*
 * test_solver_cross_algorithm_oracle.c - Independent cross-algorithm BR oracle.
 *
 * The driven game adapter exercises the public solver port. A separate
 * exhaustive normal-form calculation checks policy value and unilateral gains
 * without using another solver preset as an oracle.
 */

#include <poker_eval/solver/pe_best_response.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_traversal.h>

#include <math.h>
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

typedef struct
{
    uint8_t depth;
    uint8_t first_action;
    uint8_t second_action;
} cross_state_t;

typedef struct
{
    const pe_solver_t *solver;
    int choose_action_zero;
    int permute_player_zero_actions;
    int swap_player_seats;
} solver_policy_t;

static cross_state_t cross_root;
static cross_state_t cross_after_first[2];
static cross_state_t cross_terminal[2][2];

static int cross_is_terminal(const void *state, void *user)
{
    (void)user;
    return ((const cross_state_t *)state)->depth == 2u;
}

static int cross_acting_player(const void *state, void *user)
{
    const cross_state_t *node = (const cross_state_t *)state;
    const solver_policy_t *policy = (const solver_policy_t *)user;
    int player;
    if (node->depth >= 2u)
        return -1;
    player = node->depth == 0u ? 0 : 1;
    if (policy != NULL && policy->swap_player_seats)
        player = 1 - player;
    return player;
}

static uint16_t cross_action_count(const void *state, void *user)
{
    (void)user;
    return ((const cross_state_t *)state)->depth < 2u ? 2u : 0u;
}

static uint64_t cross_infoset_key(const void *state, void *user)
{
    int player = cross_acting_player(state, user);
    /* Player one does not observe player zero's action. */
    return player == 0 ? UINT64_C(0x101) : UINT64_C(0x202);
}

static const void *cross_apply_action(const void *state, uint16_t action,
                                      void *user)
{
    const cross_state_t *node = (const cross_state_t *)state;
    const solver_policy_t *policy = (const solver_policy_t *)user;
    int actor;
    uint16_t mapped_action = action;
    if (action >= 2u)
        return NULL;
    actor = cross_acting_player(state, user);
    if (actor == 0 && policy != NULL &&
        policy->permute_player_zero_actions)
        mapped_action = (uint16_t)(1u - action);
    if (node->depth == 0u)
    {
        return &cross_after_first[mapped_action];
    }
    if (node->depth == 1u)
        return &cross_terminal[node->first_action][mapped_action];
    return NULL;
}

static int cross_terminal_values(const void *state,
                                 const pe_reach_vec_t *reach,
                                 pe_value_vec_t *out_values,
                                 uint8_t player_count, void *user)
{
    const cross_state_t *node = (const cross_state_t *)state;
    const solver_policy_t *policy = (const solver_policy_t *)user;
    double utility;
    (void)reach;
    if (player_count != 2u || out_values[0].n != 1u ||
        out_values[1].n != 1u)
        return -1;

    /* Matching pennies: player zero wins on equal actions. */
    utility = node->first_action == node->second_action ? 1.0 : -1.0;
    if (policy != NULL && policy->swap_player_seats)
        utility = -utility;
    out_values[0].v[0] = utility;
    out_values[1].v[0] = -utility;
    return 0;
}

static int solver_policy(const void *state, uint64_t infoset_key,
                         uint16_t action, pe_value_vec_t *out, void *user)
{
    const solver_policy_t *policy = (const solver_policy_t *)user;
    size_t index;
    (void)state;
    if (policy == NULL || out == NULL || out->n != 1u || action >= 2u)
        return -1;
    if (policy->choose_action_zero)
    {
        uint16_t preferred_action =
            infoset_key == UINT64_C(0x101) &&
                    policy->permute_player_zero_actions
                ? 1u
                : 0u;
        out->v[0] = action == preferred_action ? 1.0 : 0.0;
        return 0;
    }
    if (policy->solver == NULL)
        return -1;

    for (index = 0u; index < pe_solver_strategy_count(policy->solver); ++index)
    {
        uint64_t key = 0u;
        pe_strategy_query_t query = {0u};
        pe_strategy_view_t view = {0};
        if (pe_solver_strategy_key_at(policy->solver, (uint32_t)index, &key) !=
            PE_SOLVER_OK)
            return -1;
        if (key != infoset_key)
            continue;
        query.infoset = (uint32_t)index;
        if (pe_solver_strategy(policy->solver, &query, &view) != PE_SOLVER_OK ||
            view.action_count != 2u || view.combo_count != 1u ||
            view.count != 2u || view.values == NULL)
            return -1;
        out->v[0] = view.values[action];
        return 0;
    }
    return -1;
}

static int independent_policy_probability(const pe_solver_t *solver,
                                          uint64_t key, double *out_probability)
{
    size_t index;
    for (index = 0u; index < pe_solver_strategy_count(solver); ++index)
    {
        uint64_t actual_key = 0u;
        pe_strategy_query_t query = {0u};
        pe_strategy_view_t view = {0};
        pe_solver_status_t status = pe_solver_strategy_key_at(
            solver, (uint32_t)index, &actual_key);
        if (status != PE_SOLVER_OK)
        {
            fprintf(stderr, "strategy_key_at(%zu) returned %d\n", index,
                    status);
            return -1;
        }
        if (actual_key != key)
            continue;
        query.infoset = (uint32_t)index;
        status = pe_solver_strategy(solver, &query, &view);
        if (status != PE_SOLVER_OK ||
            view.action_count != 2u || view.combo_count != 1u ||
            view.count != 2u || view.values == NULL ||
            !isfinite(view.values[0]) || !isfinite(view.values[1]) ||
            view.values[0] < 0.0 || view.values[1] < 0.0 ||
            fabs(view.values[0] + view.values[1] - 1.0) > 1e-12)
            return -1;
        *out_probability = view.values[0];
        return 0;
    }
    return -1;
}

static int run_fixture(pe_algorithm_preset_t preset, const char *name,
                       int permute_player_zero_actions,
                       int swap_player_seats,
                       double out_br_gaps[2], double *out_nashconv)
{
    pe_solver_config_t config = pe_solver_config_default();
    pe_solver_deps_t deps = pe_solver_deps_default();
    pe_vector_game_t game;
    pe_vector_game_t evaluation_game;
    pe_solver_t *solver;
    solver_policy_t policy;
    pe_best_response_vector_config_t br_config =
        pe_best_response_vector_config_default();
    pe_exploitability_vector_result_t measured = {0};
    pe_exploitability_vector_result_t exploitable = {0};
    double p0_action_zero = 0.0;
    double p1_action_zero = 0.0;
    double expected_value;
    double expected_br0;
    double expected_br1;
    double expected_gap0;
    double expected_gap1;

    memset(&cross_root, 0, sizeof(cross_root));
    cross_root.depth = 0u;
    for (uint8_t action = 0u; action < 2u; ++action)
    {
        cross_after_first[action].depth = 1u;
        cross_after_first[action].first_action = action;
        for (uint8_t response = 0u; response < 2u; ++response)
        {
            cross_terminal[action][response].depth = 2u;
            cross_terminal[action][response].first_action = action;
            cross_terminal[action][response].second_action = response;
        }
    }

    memset(&game, 0, sizeof(game));
    game.root = &cross_root;
    game.player_count = 2u;
    game.combo_count = 1u;
    game.is_terminal = cross_is_terminal;
    game.acting_player = cross_acting_player;
    game.action_count = cross_action_count;
    game.infoset_key = cross_infoset_key;
    game.apply_action = cross_apply_action;
    game.terminal_values = cross_terminal_values;
    policy.solver = NULL;
    policy.choose_action_zero = 0;
    policy.permute_player_zero_actions = permute_player_zero_actions;
    policy.swap_player_seats = swap_player_seats;
    game.user = &policy;

    config.algorithm.preset = preset;
    if (preset == PE_PRESET_WOP_CFR)
        config.algorithm.wop_warmup_iterations = 0u;
    if (preset == PE_PRESET_VAD_CFR)
        config.algorithm.vad_warmup_iterations = 0u;
    config.max_iterations = 32u;
    config.problem.expected_infosets = 2u;
    config.problem.expected_actions = 2u;
    config.problem.expected_combos = 1u;
    deps.vector_game = &game;

    solver = pe_solver_create(&config, &deps);
    CHECK(solver != NULL, "%s solver creation failed", name);
    if (solver == NULL)
        return -1;
    if (pe_solver_run(solver) != PE_SOLVER_OK)
    {
        CHECK(0, "%s solve failed", name);
        pe_solver_destroy(solver);
        return -1;
    }

    CHECK(independent_policy_probability(solver, UINT64_C(0x101),
                                         &p0_action_zero) == 0,
          "%s did not expose player zero's average policy", name);
    CHECK(independent_policy_probability(solver, UINT64_C(0x202),
                                         &p1_action_zero) == 0,
          "%s did not expose player one's average policy", name);
    CHECK(isfinite(p0_action_zero) && p0_action_zero >= 0.0 &&
              p0_action_zero <= 1.0 && isfinite(p1_action_zero) &&
              p1_action_zero >= 0.0 && p1_action_zero <= 1.0,
          "%s produced a non-normalized policy", name);

    /* Enumerate all four pure action pairs independently of solver code. */
    expected_value = (2.0 * p0_action_zero - 1.0) *
                     (2.0 * p1_action_zero - 1.0);
    expected_br0 = fabs(2.0 * p1_action_zero - 1.0);
    expected_br1 = fabs(2.0 * p0_action_zero - 1.0);
    expected_gap0 = expected_br0 - expected_value;
    expected_gap1 = expected_br1 + expected_value;

    policy.solver = solver;
    evaluation_game = game;
    evaluation_game.strategy = solver_policy;
    evaluation_game.user = &policy;
    CHECK(pe_exploitability_vector(&evaluation_game, &br_config, &measured) ==
              PE_SOLVER_OK,
          "%s exact best-response measurement failed", name);
    CHECK(fabs(measured.policy_value[0] - expected_value) < 1e-12 &&
              fabs(measured.policy_value[1] + expected_value) < 1e-12,
          "%s policy value disagrees with independent matrix enumeration",
          name);
    CHECK(fabs(measured.br_value[0] - expected_br0) < 1e-12 &&
              fabs(measured.br_value[1] - expected_br1) < 1e-12,
          "%s best-response values disagree with independent enumeration",
          name);
    CHECK(fabs(measured.br_gap[0] - expected_gap0) < 1e-12 &&
              fabs(measured.br_gap[1] - expected_gap1) < 1e-12 &&
              fabs(measured.exploitability_raw -
                   (expected_gap0 + expected_gap1)) < 1e-12,
          "%s NashConv disagrees with independent unilateral-gain sum",
          name);
    if (out_nashconv != NULL)
        *out_nashconv = measured.exploitability_raw;
    if (out_br_gaps != NULL)
    {
        out_br_gaps[0] = measured.br_gap[0];
        out_br_gaps[1] = measured.br_gap[1];
    }

    /* A deliberately exploitable pure profile guards the oracle against
       reporting zero merely because solver outputs happen to be near Nash. */
    policy.choose_action_zero = 1;
    CHECK(pe_exploitability_vector(&evaluation_game, &br_config, &exploitable) ==
              PE_SOLVER_OK,
          "%s deliberately exploitable policy measurement failed", name);
    CHECK(fabs(exploitable.policy_value[0] -
               (swap_player_seats ? -1.0 : 1.0)) < 1e-12 &&
              fabs(exploitable.policy_value[1] -
                   (swap_player_seats ? 1.0 : -1.0)) < 1e-12 &&
              fabs(exploitable.br_value[0] - 1.0) < 1e-12 &&
              fabs(exploitable.br_value[1] - 1.0) < 1e-12 &&
              fabs(exploitable.br_gap[0] -
                   (swap_player_seats ? 2.0 : 0.0)) < 1e-12 &&
              fabs(exploitable.br_gap[1] -
                   (swap_player_seats ? 0.0 : 2.0)) < 1e-12 &&
              fabs(exploitable.exploitability_raw - 2.0) < 1e-12,
          "%s pure matching-pennies policy should expose NashConv 2",
          name);
    pe_solver_destroy(solver);
    return 0;
}

int main(void)
{
    static const struct
    {
        pe_algorithm_preset_t preset;
        const char *name;
    } cases[] = {
        {PE_PRESET_CFR, "CFR"},
        {PE_PRESET_CFR_VECTOR, "CFR-vector"},
        {PE_PRESET_CFR_PLUS, "CFR+"},
        {PE_PRESET_DCFR, "DCFR"},
        {PE_PRESET_LCFR, "LCFR"},
        {PE_PRESET_PCFR_PLUS, "PCFR+"},
        {PE_PRESET_HS_PCFR_PLUS_15, "HS-PCFR+15"},
        {PE_PRESET_HS_PCFR_PLUS_30, "HS-PCFR+30"},
        {PE_PRESET_PDCFR_PLUS, "PDCFR+"},
        {PE_PRESET_WOP_CFR, "WOP-CFR"},
        {PE_PRESET_VAD_CFR, "VAD-CFR"}
    };

    for (size_t i = 0u; i < sizeof(cases) / sizeof(cases[0]); ++i)
    {
        double base_nashconv = 0.0;
        double permuted_nashconv = 0.0;
        double swapped_nashconv = 0.0;
        double base_gaps[2] = {0.0, 0.0};
        double permuted_gaps[2] = {0.0, 0.0};
        double swapped_gaps[2] = {0.0, 0.0};
        (void)run_fixture(cases[i].preset, cases[i].name, 0, 0,
                          base_gaps, &base_nashconv);
        (void)run_fixture(cases[i].preset, cases[i].name, 1, 0,
                          permuted_gaps, &permuted_nashconv);
        (void)run_fixture(cases[i].preset, cases[i].name, 0, 1,
                          swapped_gaps, &swapped_nashconv);
        CHECK(fabs(base_nashconv - permuted_nashconv) < 1e-12 &&
                  fabs(base_gaps[0] - permuted_gaps[0]) < 1e-12 &&
                  fabs(base_gaps[1] - permuted_gaps[1]) < 1e-12,
              "%s NashConv or per-player deviation gains changed after "
              "player-zero action relabeling", cases[i].name);
        CHECK(fabs(base_nashconv - swapped_nashconv) < 1e-12 &&
                  fabs(base_gaps[0] - swapped_gaps[1]) < 1e-12 &&
                  fabs(base_gaps[1] - swapped_gaps[0]) < 1e-12,
              "%s NashConv or deviation gains changed after swapping seats",
              cases[i].name);
    }
    if (failures != 0)
    {
        fprintf(stderr, "%d cross-algorithm oracle assertion(s) failed\n",
                failures);
        return 1;
    }
    puts("Cross-algorithm independent BR/NashConv oracle passed.");
    return 0;
}
