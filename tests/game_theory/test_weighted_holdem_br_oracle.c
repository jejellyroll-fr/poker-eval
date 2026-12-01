/*
 * test_weighted_holdem_br_oracle.c - Independent weighted NLHE river oracle.
 *
 * This deliberately tiny all-in response uses the public vector-game and
 * best-response ports. Its card/range/payoff oracle is an explicit enumeration
 * of the compatible weighted deals declared in the matching JSON fixture.
 */

#include <poker_eval/solver/pe_best_response.h>
#include <poker_eval/solver/pe_holdem_deals.h>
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
    int terminal;
    uint16_t action;
} river_state_t;

typedef struct
{
    mask_t board;
    mask_t hole_cards[2][2];
    double range_weight[2][2];
    double call_probability[2];
} river_fixture_t;

static river_state_t root;
static river_state_t terminals[2];

static mask_t card(int rank, int suit)
{
    return mask_set(MASK_EMPTY, MODERN_MAKE_CARD(rank, suit));
}

static mask_t hand(int rank_a, int suit_a, int rank_b, int suit_b)
{
    return card(rank_a, suit_a) | card(rank_b, suit_b);
}

static int is_terminal(const void *state, void *user)
{
    (void)user;
    return ((const river_state_t *)state)->terminal;
}

static int acting_player(const void *state, void *user)
{
    (void)user;
    return ((const river_state_t *)state)->terminal ? -1 : 0;
}

static uint16_t action_count(const void *state, void *user)
{
    (void)user;
    return ((const river_state_t *)state)->terminal ? 0u : 2u;
}

static uint64_t infoset_key(const void *state, void *user)
{
    (void)state;
    (void)user;
    return UINT64_C(0x345001);
}

static const void *apply_action(const void *state, uint16_t action,
                                void *user)
{
    (void)user;
    return state == &root && action < 2u ? &terminals[action] : NULL;
}

static int fixed_strategy(const void *state, uint64_t key, uint16_t action,
                          pe_value_vec_t *out, void *user)
{
    const river_fixture_t *fixture = (const river_fixture_t *)user;
    size_t combo;
    (void)state;
    (void)key;
    if (fixture == NULL || out == NULL || out->n != 2u || action >= 2u)
        return -1;
    for (combo = 0u; combo < 2u; ++combo)
    {
        double call = fixture->call_probability[combo];
        out->v[combo] = action == 0u ? 1.0 - call : call;
    }
    return 0;
}

static int combos_compatible(const void *state, uint8_t player,
                             pe_combo_id_t player_combo, uint8_t opponent,
                             pe_combo_id_t opponent_combo, void *user)
{
    const river_fixture_t *fixture = (const river_fixture_t *)user;
    (void)state;
    if (fixture == NULL || player > 1u || opponent > 1u ||
        player_combo >= 2u || opponent_combo >= 2u || player == opponent)
        return 0;
    return (fixture->hole_cards[player][player_combo] & fixture->board) ==
               MASK_EMPTY &&
           (fixture->hole_cards[opponent][opponent_combo] & fixture->board) ==
               MASK_EMPTY &&
           (fixture->hole_cards[player][player_combo] &
            fixture->hole_cards[opponent][opponent_combo]) == MASK_EMPTY;
}

static int combo_prior(uint8_t player, pe_combo_id_t combo,
                       double *out_weight, void *user)
{
    const river_fixture_t *fixture = (const river_fixture_t *)user;
    if (fixture == NULL || out_weight == NULL || player > 1u || combo >= 2u)
        return -1;
    *out_weight = fixture->range_weight[player][combo];
    return 0;
}

/*
 * The manifest's exact river table is:
 *   P0 JcTc beats AdAh (broadway straight beats trip aces),
 *   P0 JcTc beats 9d4c (broadway straight beats ace-high),
 *   P0 9d9h loses to AdAh (pair loses to trip aces), and
 *   P0 9d9h is blocked by 9d4c.
 * Fold is -0.5 BB; calling the all-in is +1/-1 BB at showdown.
 */
static double showdown_utility(uint8_t player_zero_combo,
                               uint8_t player_one_combo)
{
    static const double utility[2][2] = {{1.0, 1.0}, {-1.0, 0.0}};
    return utility[player_zero_combo][player_one_combo];
}

static int terminal_values(const void *state, const pe_reach_vec_t *reach,
                           pe_value_vec_t *out, uint8_t players, void *user)
{
    const river_fixture_t *fixture = (const river_fixture_t *)user;
    const river_state_t *terminal;
    size_t combo;
    size_t opponent;
    if (fixture == NULL || state == NULL || reach == NULL || out == NULL ||
        players != 2u ||
        ((const river_state_t *)state)->action >= 2u ||
        out[0].n != 2u || out[1].n != 2u ||
        reach[0].n != 2u || reach[1].n != 2u)
        return -1;
    terminal = (const river_state_t *)state;

    for (combo = 0u; combo < 2u; ++combo)
    {
        out[0].v[combo] = 0.0;
        out[1].v[combo] = 0.0;
    }
    for (combo = 0u; combo < 2u; ++combo)
    {
        double compatible_mass_p0 = 0.0;
        double value_p0 = 0.0;
        for (opponent = 0u; opponent < 2u; ++opponent)
        {
            double utility;
            if (!combos_compatible(state, 0u, (pe_combo_id_t)combo, 1u,
                                   (pe_combo_id_t)opponent, user))
                continue;
            utility = terminal->action == 0u
                ? -0.5
                : showdown_utility((uint8_t)combo, (uint8_t)opponent);
            compatible_mass_p0 += reach[1].v[opponent];
            value_p0 += reach[1].v[opponent] * utility;
        }
        out[0].v[combo] = compatible_mass_p0 > 0.0
            ? value_p0 / compatible_mass_p0
            : 0.0;
    }
    for (opponent = 0u; opponent < 2u; ++opponent)
    {
        double compatible_mass_p1 = 0.0;
        double value_p1 = 0.0;
        for (combo = 0u; combo < 2u; ++combo)
        {
            double utility;
            if (!combos_compatible(state, 1u, (pe_combo_id_t)opponent, 0u,
                                   (pe_combo_id_t)combo, user))
                continue;
            utility = terminal->action == 0u
                ? -0.5
                : showdown_utility((uint8_t)combo, (uint8_t)opponent);
            compatible_mass_p1 += reach[0].v[combo];
            value_p1 -= reach[0].v[combo] * utility;
        }
        out[1].v[opponent] = compatible_mass_p1 > 0.0
            ? value_p1 / compatible_mass_p1
            : 0.0;
    }
    return 0;
}

static void init_fixture(river_fixture_t *fixture, pe_vector_game_t *game)
{
    memset(fixture, 0, sizeof(*fixture));
    fixture->board = card(MODERN_RANK_A, MODERN_SUIT_CLUBS) |
                     card(MODERN_RANK_K, MODERN_SUIT_DIAMONDS) |
                     card(MODERN_RANK_Q, MODERN_SUIT_HEARTS) |
                     card(MODERN_RANK_7, MODERN_SUIT_SPADES) |
                     card(MODERN_RANK_2, MODERN_SUIT_CLUBS);
    fixture->hole_cards[0][0] =
        hand(MODERN_RANK_J, MODERN_SUIT_CLUBS,
             MODERN_RANK_T, MODERN_SUIT_CLUBS);
    fixture->hole_cards[0][1] =
        hand(MODERN_RANK_9, MODERN_SUIT_DIAMONDS,
             MODERN_RANK_9, MODERN_SUIT_HEARTS);
    fixture->hole_cards[1][0] =
        hand(MODERN_RANK_A, MODERN_SUIT_DIAMONDS,
             MODERN_RANK_A, MODERN_SUIT_HEARTS);
    fixture->hole_cards[1][1] =
        hand(MODERN_RANK_9, MODERN_SUIT_DIAMONDS,
             MODERN_RANK_4, MODERN_SUIT_CLUBS);
    fixture->range_weight[0][0] = 3.0;
    fixture->range_weight[0][1] = 1.0;
    fixture->range_weight[1][0] = 1.0;
    fixture->range_weight[1][1] = 3.0;
    fixture->call_probability[0] = 1.0;
    fixture->call_probability[1] = 1.0;

    memset(&root, 0, sizeof(root));
    memset(terminals, 0, sizeof(terminals));
    terminals[0].terminal = terminals[1].terminal = 1;
    terminals[0].action = 0u;
    terminals[1].action = 1u;
    memset(game, 0, sizeof(*game));
    game->root = &root;
    game->user = fixture;
    game->player_count = 2u;
    game->combo_count = 2u;
    game->is_terminal = is_terminal;
    game->acting_player = acting_player;
    game->action_count = action_count;
    game->infoset_key = infoset_key;
    game->strategy = fixed_strategy;
    game->apply_action = apply_action;
    game->terminal_values = terminal_values;
    game->combo_compatible = combos_compatible;
    game->combo_prior = combo_prior;
}

static void test_weighted_holdem_river_matches_direct_enumeration(void)
{
    river_fixture_t fixture;
    pe_vector_game_t game;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();
    pe_exploitability_vector_result_t measured = {0};
    static const double weights[2][2] = {{3.0, 1.0}, {1.0, 3.0}};
    static const double call_utility[2][2] = {{1.0, 1.0}, {-1.0, 0.0}};
    static const int compatible[2][2] = {{1, 1}, {1, 0}};
    double total_weight = 0.0;
    double policy_utility = 0.0;
    double best_response_utility = 0.0;
    size_t hero;
    size_t opponent;

    init_fixture(&fixture, &game);
    config.max_iterations = 4u;
    for (hero = 0u; hero < 2u; ++hero)
    {
        double call_value = 0.0;
        double fold_value = 0.0;
        double compatible_weight = 0.0;
        for (opponent = 0u; opponent < 2u; ++opponent)
        {
            double deal_weight;
            if (!compatible[hero][opponent])
                continue;
            deal_weight = weights[0][hero] * weights[1][opponent];
            total_weight += deal_weight;
            compatible_weight += weights[1][opponent];
            policy_utility += deal_weight * call_utility[hero][opponent];
            call_value += weights[1][opponent] *
                          call_utility[hero][opponent];
        }
        fold_value = -0.5 * compatible_weight;
        best_response_utility += weights[0][hero] *
                                 fmax(call_value, fold_value);
    }
    CHECK(fabs(total_weight - 13.0) <= 1e-12,
          "fixture legal deal mass must be 13, got %.17g", total_weight);
    CHECK(fabs(policy_utility - 11.0) <= 1e-12 &&
              fabs(best_response_utility - 11.5) <= 1e-12,
          "direct table enumeration expected raw values 11 and 11.5, got "
          "%.17g and %.17g", policy_utility, best_response_utility);
    CHECK(pe_exploitability_vector(&game, &config, &measured) == PE_SOLVER_OK,
          "weighted Hold'em river best-response measurement failed");
    /* The vector BR API reports the raw weighted range sum averaged over the
       own combo dimension. The fixture separately reports BB expectations
       after normalising by legal joint range mass. */
    CHECK(fabs(measured.policy_value[0] * 2.0 - policy_utility) <=
              1e-12,
          "weighted policy value %.17g differs from raw independent %.17g",
          measured.policy_value[0], policy_utility / 2.0);
    CHECK(fabs(measured.br_value[0] * 2.0 - best_response_utility) <=
              1e-12,
          "weighted BR value %.17g differs from raw independent %.17g",
          measured.br_value[0], best_response_utility / 2.0);
    CHECK(fabs(measured.br_gap[0] * 2.0 -
               (best_response_utility - policy_utility)) <=
              1e-12,
          "weighted deviation gain %.17g differs from raw independent %.17g",
          measured.br_gap[0],
          (best_response_utility - policy_utility) / 2.0);
    CHECK(fabs(measured.policy_value[0] * 2.0 / total_weight -
               policy_utility / total_weight) <= 1e-12 &&
              fabs(measured.br_value[0] * 2.0 / total_weight -
                   best_response_utility / total_weight) <= 1e-12 &&
              fabs(measured.br_gap[0] * 2.0 / total_weight -
                   (best_response_utility - policy_utility) / total_weight) <=
                  1e-12,
          "normalized BB metrics differ from direct weighted enumeration");
    CHECK(fabs(measured.br_gap[1]) <= 1e-12,
          "player one has no decision and must have zero deviation gain");
    CHECK(fabs(measured.exploitability_raw - measured.br_gap[0] -
               measured.br_gap[1]) <= 1e-12,
          "raw exploitability must equal the two unilateral deviation gains");
}

int main(void)
{
    test_weighted_holdem_river_matches_direct_enumeration();
    if (failures != 0)
    {
        fprintf(stderr, "%d weighted Hold'em oracle assertion(s) failed\n",
                failures);
        return 1;
    }
    puts("Weighted Hold'em river best-response oracle passed.");
    return 0;
}
