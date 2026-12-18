/*
 * test_plo4_tree_certification.c - independent oracle for issue 632.
 *
 * The main fixture is a tiny asymmetric two-combo weighted game on a
 * multi-size pot-limit tree with raises, short all-ins and folds.  The oracle
 * below enumerates every legal pure response per hero combo, evaluates all
 * legal ordered pairs with the product Omaha evaluator, and computes the
 * policy value, both best responses, NashConv and exploitability by hand.
 * It also checks validation failures (weights, omitted raises, action order,
 * normalization), zero-reach branches, and legacy single-size parity.
 */

#include <poker_eval/deck/deck_std.h>
#include <poker_eval/games/eval_omaha.h>
#include <poker_eval/solver/pe_plo4_certification.h>
#include <poker_eval/solver/pe_plo4_tree_profile.h>

#include <math.h>
#include <stdio.h>
#include <string.h>

static int failures;

#define CHECK(condition, message)                                      \
    do                                                                 \
    {                                                                  \
        if (!(condition))                                              \
        {                                                              \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__,    \
                    message);                                          \
            failures++;                                                \
        }                                                              \
    } while (0)

#define FIXTURE_ARITY 2u

typedef struct
{
    mask_t board;
    pe_plo4_weighted_range_t ranges[2];
    double pot;
    double stacks[2];
    double big_blind;
    double min_raise;
    double bet_fractions[2];
    double raise_fractions[1];
} fixture_t;

static int card_from_text(char rank_char, char suit_char)
{
    static const char ranks[] = "23456789TJQKA";
    static const char suits[] = "cdhs";
    const char *rank = strchr(ranks, rank_char);
    const char *suit = strchr(suits, suit_char);

    return rank && suit ? (int)(rank - ranks) + 13 * (int)(suit - suits)
                        : -1;
}

static mask_t mask_from_text(const char *text)
{
    mask_t mask = MASK_EMPTY;
    size_t i;

    for (i = 0u; text[i] != '\0' && text[i + 1u] != '\0'; i += 2u)
    {
        int card = card_from_text(text[i], text[i + 1u]);
        CHECK(card >= 0, "bad card text");
        if (card >= 0)
            mask = mask_set(mask, card);
    }
    return mask;
}

static StdDeck_CardMask to_std_mask(mask_t cards)
{
    StdDeck_CardMask result;
    int card;

    StdDeck_CardMask_RESET(result);
    for (card = 0; card < MODERN_DECK_SIZE; ++card)
        if (mask_is_set(cards, card))
            StdDeck_CardMask_SET(result, card);
    return result;
}

static int64_t hand_strength(mask_t hole, mask_t board)
{
    HandVal value = HandVal_NOTHING;

    if (StdDeck_OmahaHi_EVAL(to_std_mask(hole), to_std_mask(board),
                             &value) != 0)
        return -1;
    return (int64_t)value;
}

static void fixture_init(fixture_t *fixture)
{
    memset(fixture, 0, sizeof(*fixture));
    fixture->board = mask_from_text("Ks9d4c2hTs");
    fixture->pot = 4.0;
    fixture->stacks[0] = 5.0;
    fixture->stacks[1] = 5.0;
    fixture->big_blind = 2.0;
    fixture->min_raise = 2.0;
    fixture->bet_fractions[0] = 0.5;
    fixture->bet_fractions[1] = 1.0;
    fixture->raise_fractions[0] = 1.0;
    CHECK(pe_plo4_weighted_range_parse("AsAhKdQd:1.5,AcAd7c6c:0.5",
                                       fixture->board,
                                       &fixture->ranges[0]) == 0,
          "fixture range 0 parses");
    CHECK(pe_plo4_weighted_range_parse("AhAcQdJd:2,KhQhJhTh:1",
                                       fixture->board,
                                       &fixture->ranges[1]) == 0,
          "fixture range 1 parses");
}

static void fixture_free(fixture_t *fixture)
{
    pe_plo4_weighted_range_free(&fixture->ranges[0]);
    pe_plo4_weighted_range_free(&fixture->ranges[1]);
    memset(fixture, 0, sizeof(*fixture));
}

static void fixture_tree_config(const fixture_t *fixture,
                                pe_plo4_river_tree_config_t *config)
{
    pe_plo4_river_tree_config_default(config);
    config->pot = fixture->pot;
    config->stacks[0] = fixture->stacks[0];
    config->stacks[1] = fixture->stacks[1];
    config->big_blind = fixture->big_blind;
    config->first_to_act = 1u;
    config->min_raise = fixture->min_raise;
    config->bet_fraction_count = 2u;
    config->bet_fractions[0] = fixture->bet_fractions[0];
    config->bet_fractions[1] = fixture->bet_fractions[1];
    config->raise_fraction_count = 1u;
    config->raise_fractions[0] = fixture->raise_fractions[0];
    config->short_all_in = 1u;
    config->all_in_action = 0u;
    config->raise_cap = 0u;
}

/* A deterministic asymmetric profile mirrored by the oracle.  The root check
 * has probability zero, so every branch under r/check is zero-reach under the
 * profile but still reachable by a unilateral deviation of player 1. */
static double fixed_probability(uint32_t node, uint16_t action,
                                uint16_t action_count, size_t combo)
{
    double weight;
    double total = 0.0;
    uint16_t a;

    if (node == 0u)
        return action == 1u ? 1.0 : 0.0;
    for (a = 0u; a < action_count; ++a)
    {
        double w = 1.0 + (double)((node * 7u + (uint32_t)a * 3u +
                                   (uint32_t)combo * 5u) % 5u);
        total += w;
    }
    weight = 1.0 + (double)((node * 7u + (uint32_t)action * 3u +
                             (uint32_t)combo * 5u) % 5u);
    return weight / total;
}

static int fill_profile(pe_plo4_tree_profile_t *profile,
                        const pe_plo4_river_tree_t *tree)
{
    size_t row_index;

    for (row_index = 0u; row_index < profile->decision_count; ++row_index)
    {
        const pe_plo4_tree_profile_row_t *row =
            pe_plo4_tree_profile_row_at(profile, row_index);
        uint16_t action;
        size_t combo;

        for (action = 0u; action < row->action_count; ++action)
        {
            double *slot = pe_plo4_tree_profile_probabilities(
                profile, row->node_id, action);
            if (!slot)
                return -1;
            for (combo = 0u; combo < profile->combo_width; ++combo)
                slot[combo] = fixed_probability(
                    row->node_id, action, row->action_count, combo);
        }
    }
    (void)tree;
    return pe_plo4_tree_profile_seal(profile);
}

static int uniform_strategy(void *user, uint16_t infoset, uint16_t action,
                            pe_value_vec_t *out)
{
    pe_combo_id_t combo;
    (void)user;
    (void)infoset;
    (void)action;
    if (!out || !out->v)
        return -1;
    for (combo = 0u; combo < out->n; ++combo)
        out->v[combo] = 0.5;
    return 0;
}

static int slot_for(const pe_plo4_tree_profile_t *profile,
                    const pe_plo4_river_tree_node_t *node, uint16_t action,
                    size_t combo, double *out)
{
    const pe_plo4_tree_profile_row_t *row =
        pe_plo4_tree_profile_find_row(profile, node->id);

    if (!row || action >= row->action_count || combo >= profile->combo_width)
        return -1;
    *out = row->probabilities[(size_t)action * profile->combo_width + combo];
    return 0;
}

static int profile_matches_oracle(const pe_plo4_tree_profile_t *profile,
                                  const pe_plo4_river_tree_t *tree)
{
    size_t index;

    for (index = 0u; index < tree->node_count; ++index)
    {
        const pe_plo4_river_tree_node_t *node = &tree->nodes[index];
        uint16_t action;
        size_t combo;

        if (node->terminal)
            continue;
        for (action = 0u; action < node->action_count; ++action)
            for (combo = 0u; combo < profile->combo_width; ++combo)
            {
                double probability;
                double expected = fixed_probability(
                    node->id, action, node->action_count, combo);
                if (slot_for(profile, node, action, combo, &probability) !=
                        0 ||
                    fabs(probability - expected) > 1e-12)
                    return 0;
            }
    }
    return 1;
}

/* Evaluate one legal ordered pair.  When pure_player is 0 or 1, that player's
 * combo follows pure_choice[node_id] at every one of its information sets;
 * the other player follows the fixed profile. */
static double pair_value_recursive(const fixture_t *fixture,
                                   const pe_plo4_river_tree_t *tree,
                                   const pe_plo4_tree_profile_t *profile,
                                   uint32_t node_id, uint8_t hero,
                                   size_t h0, size_t h1, int pure_player,
                                   const int *pure_choice)
{
    const pe_plo4_river_tree_node_t *node = &tree->nodes[node_id];
    double value = 0.0;
    uint16_t action;

    if (node->terminal)
    {
        if (node->state.winner >= 0)
            return node->state.winner == (int)hero
                       ? node->state.pot - node->state.invested[hero]
                       : -node->state.invested[hero];
        {
            double pot = node->state.pot;
            double rake = tree->config.rake_fraction * pot;
            size_t hero_combo = hero == 0u ? h0 : h1;
            size_t opponent_combo = hero == 0u ? h1 : h0;
            mask_t hero_cards =
                fixture->ranges[hero].combos[hero_combo].cards;
            mask_t opponent_cards =
                fixture->ranges[1u - hero].combos[opponent_combo].cards;
            int64_t hero_strength =
                hand_strength(hero_cards, fixture->board);
            int64_t opponent_strength =
                hand_strength(opponent_cards, fixture->board);

            if (tree->config.rake_cap > 0.0 && rake > tree->config.rake_cap)
                rake = tree->config.rake_cap;
            if (rake > pot)
                rake = pot;
            pot -= rake;
            if (hero_strength > opponent_strength)
                return pot - node->state.invested[hero];
            if (hero_strength < opponent_strength)
                return -node->state.invested[hero];
            return pot * 0.5 - node->state.invested[hero];
        }
    }
    {
        uint8_t player = (uint8_t)node->player;
        size_t combo = player == 0u ? h0 : h1;

        if (pure_player >= 0 && (int)player == pure_player)
        {
            action = (uint16_t)pure_choice[node_id];
            return pair_value_recursive(
                fixture, tree, profile, node->actions[action].child, hero,
                h0, h1, pure_player, pure_choice);
        }
        for (action = 0u; action < node->action_count; ++action)
        {
            double probability;
            if (slot_for(profile, node, action, combo, &probability) != 0)
                continue;
            if (!(probability > 0.0))
                continue;
            value += probability *
                     pair_value_recursive(
                         fixture, tree, profile,
                         node->actions[action].child, hero, h0, h1,
                         pure_player, pure_choice);
        }
    }
    return value;
}

typedef struct
{
    const fixture_t *fixture;
    const pe_plo4_river_tree_t *tree;
    const pe_plo4_tree_profile_t *profile;
    uint32_t hero_nodes[PE_PLO4_RIVER_TREE_MAX_NODES];
    size_t hero_node_count;
    uint8_t hero;
    size_t hero_combo;
    int choice[PE_PLO4_RIVER_TREE_MAX_NODES];
    double pair_weights[FIXTURE_ARITY];
    size_t opponent_index[FIXTURE_ARITY];
    size_t opponent_count;
    double best;
} pure_enum_t;

static void pure_enumerate(pure_enum_t *state, size_t depth)
{
    if (depth == state->hero_node_count)
    {
        double total = 0.0;
        size_t other;

        for (other = 0u; other < state->opponent_count; ++other)
        {
            size_t h0 = state->hero == 0u ? state->hero_combo
                                          : state->opponent_index[other];
            size_t h1 = state->hero == 1u ? state->hero_combo
                                          : state->opponent_index[other];
            total += state->pair_weights[other] *
                     pair_value_recursive(
                         state->fixture, state->tree, state->profile, 0u,
                         state->hero, h0, h1, (int)state->hero,
                         state->choice);
        }
        if (total > state->best)
            state->best = total;
        return;
    }
    {
        const pe_plo4_river_tree_node_t *node =
            &state->tree->nodes[state->hero_nodes[depth]];
        uint16_t action;

        for (action = 0u; action < node->action_count; ++action)
        {
            state->choice[node->id] = (int)action;
            pure_enumerate(state, depth + 1u);
        }
    }
}

typedef struct
{
    double policy[2];
    double br[2];
    double gap[2];
    double nashconv;
    double exploitability;
    double joint_mass;
} oracle_t;

static int pair_legal(const fixture_t *fixture, size_t h0, size_t h1)
{
    return (fixture->ranges[0].combos[h0].cards &
            fixture->ranges[1].combos[h1].cards) == 0u;
}

static oracle_t oracle_measure(const fixture_t *fixture,
                               const pe_plo4_river_tree_t *tree,
                               const pe_plo4_tree_profile_t *profile)
{
    oracle_t oracle;
    size_t h0;
    size_t h1;
    uint8_t player;

    memset(&oracle, 0, sizeof(oracle));
    for (h0 = 0u; h0 < fixture->ranges[0].count; ++h0)
        for (h1 = 0u; h1 < fixture->ranges[1].count; ++h1)
            if (pair_legal(fixture, h0, h1))
            {
                double weight = fixture->ranges[0].combos[h0].weight *
                                fixture->ranges[1].combos[h1].weight;
                if (!(weight > 0.0))
                    continue;
                oracle.joint_mass += weight;
                oracle.policy[0] +=
                    weight * pair_value_recursive(
                                 fixture, tree, profile, 0u, 0u, h0, h1,
                                 -1, NULL);
                oracle.policy[1] +=
                    weight * pair_value_recursive(
                                 fixture, tree, profile, 0u, 1u, h0, h1,
                                 -1, NULL);
            }
    oracle.policy[0] /= oracle.joint_mass;
    oracle.policy[1] /= oracle.joint_mass;

    for (player = 0u; player < 2u; ++player)
    {
        size_t combo;
        const pe_plo4_weighted_range_t *hero_range =
            &fixture->ranges[player];
        const pe_plo4_weighted_range_t *opponent_range =
            &fixture->ranges[1u - player];

        for (combo = 0u; combo < hero_range->count; ++combo)
        {
            pure_enum_t state;
            size_t index;

            if (!(hero_range->combos[combo].weight > 0.0))
                continue;
            memset(&state, 0, sizeof(state));
            state.fixture = fixture;
            state.tree = tree;
            state.profile = profile;
            state.hero = player;
            state.hero_combo = combo;
            state.best = -INFINITY;
            for (index = 0u; index < tree->node_count; ++index)
                if (!tree->nodes[index].terminal &&
                    tree->nodes[index].player == (int8_t)player)
                    state.hero_nodes[state.hero_node_count++] = (uint32_t)index;
            for (index = 0u; index < opponent_range->count; ++index)
            {
                size_t h0 = player == 0u ? combo : index;
                size_t h1 = player == 1u ? combo : index;
                if (!pair_legal(fixture, h0, h1))
                    continue;
                state.opponent_index[state.opponent_count] = index;
                state.pair_weights[state.opponent_count] =
                    opponent_range->combos[index].weight;
                ++state.opponent_count;
            }
            pure_enumerate(&state, 0u);
            oracle.br[player] +=
                hero_range->combos[combo].weight * state.best;
        }
        oracle.br[player] /= oracle.joint_mass;
        oracle.gap[player] = oracle.br[player] - oracle.policy[player];
    }
    oracle.nashconv = oracle.gap[0] + oracle.gap[1];
    oracle.exploitability = oracle.nashconv * 0.5;
    return oracle;
}

static void test_tiny_exhaustive_oracle(void)
{
    fixture_t fixture;
    pe_plo4_river_tree_config_t config;
    pe_plo4_river_tree_t tree;
    pe_plo4_tree_profile_t profile;
    pe_best_response_vector_config_t br =
        pe_best_response_vector_config_default();
    pe_plo4_cert_result_t result;
    oracle_t oracle;

    fixture_init(&fixture);
    fixture_tree_config(&fixture, &config);
    CHECK(pe_plo4_river_tree_build(&config, &tree) == 0,
          "tiny multi-size tree builds");
    CHECK(tree.decision_count == 10u && tree.terminal_count == 17u,
          "tiny tree has 10 decisions and 17 terminals");
    CHECK(pe_plo4_tree_profile_init(&tree, fixture.ranges, fixture.board,
                                    "declared", &profile) == 0,
          "tiny profile allocates");
    CHECK(fill_profile(&profile, &tree) == 0, "tiny profile seals");
    CHECK(pe_plo4_tree_profile_validate(&profile, &tree, fixture.ranges,
                                        fixture.board) == 0,
          "tiny profile validates");
    CHECK(profile_matches_oracle(&profile, &tree),
          "profile rows match the independent probability function");
    CHECK(pe_plo4_tree_profile_find_row(&profile, 0u) != NULL &&
              pe_plo4_tree_profile_probabilities(&profile, 0u, 0u) != NULL,
          "root rows exist");
    {
        double *check = pe_plo4_tree_profile_probabilities(&profile, 0u, 0u);
        CHECK(check && check[0] == 0.0 && check[1] == 0.0,
              "root check row is a zero-reach branch");
    }

    br.max_iterations = 64u;
    CHECK(pe_plo4_cert_evaluate_tree_profile(
              &tree, fixture.ranges, fixture.board, &profile, &br,
              &result) == PE_SOLVER_OK,
          "tiny frozen tree profile evaluates");
    CHECK(result.verdict == PE_PLO4_CERT_VERDICT_CERTIFIED,
          "tiny tree certificate is certified");
    CHECK(result.converged, "tiny best responses converged");
    oracle = oracle_measure(&fixture, &tree, &profile);
    CHECK(fabs(result.joint_mass - oracle.joint_mass) <= 1e-9,
          "joint mass matches exhaustive legal-pair enumeration");
    CHECK(fabs(result.policy_value[0] - oracle.policy[0]) <= 1e-9,
          "policy value P0 matches pure-response oracle");
    CHECK(fabs(result.policy_value[1] - oracle.policy[1]) <= 1e-9,
          "policy value P1 matches pure-response oracle");
    CHECK(fabs(result.br_value[0] - oracle.br[0]) <= 1e-9,
          "BR value P0 matches exhaustive pure-response enumeration");
    CHECK(fabs(result.br_value[1] - oracle.br[1]) <= 1e-9,
          "BR value P1 matches exhaustive pure-response enumeration");
    CHECK(fabs(result.br_gap[0] - oracle.gap[0]) <= 1e-9,
          "BR gap P0 matches exhaustive pure-response enumeration");
    CHECK(fabs(result.br_gap[1] - oracle.gap[1]) <= 1e-9,
          "BR gap P1 matches exhaustive pure-response enumeration");
    CHECK(fabs(result.nashconv - oracle.nashconv) <= 1e-9,
          "NashConv matches exhaustive pure-response enumeration");
    CHECK(fabs(result.exploitability - oracle.exploitability) <= 1e-9,
          "NashConv/2 exploitability matches pure-response oracle");
    CHECK(result.br_value[0] >= result.policy_value[0] - 1e-9 &&
              result.br_value[1] >= result.policy_value[1] - 1e-9,
          "BR values dominate profile values");
    CHECK(result.nashconv >= -1e-9, "NashConv is non-negative");

    pe_plo4_tree_profile_free(&profile);
    pe_plo4_river_tree_free(&tree);
    fixture_free(&fixture);
}

static void set_other_range_weight(pe_plo4_weighted_range_t *range,
                                   size_t index, double weight)
{
    if (index < range->count)
        range->combos[index].weight = weight;
}

static void test_profile_validation_rejections(void)
{
    fixture_t fixture;
    pe_plo4_river_tree_config_t config;
    pe_plo4_river_tree_t tree;
    pe_plo4_river_tree_t other_tree;
    pe_plo4_tree_profile_t profile;
    pe_best_response_vector_config_t br =
        pe_best_response_vector_config_default();
    pe_plo4_cert_result_t result;

    fixture_init(&fixture);
    fixture_tree_config(&fixture, &config);
    CHECK(pe_plo4_river_tree_build(&config, &tree) == 0,
          "validation tree builds");
    CHECK(pe_plo4_tree_profile_init(&tree, fixture.ranges, fixture.board,
                                    "declared", &profile) == 0 &&
              fill_profile(&profile, &tree) == 0,
          "validation profile builds");
    CHECK(pe_plo4_cert_evaluate_tree_profile(
              &tree, fixture.ranges, fixture.board, &profile, &br,
              &result) == PE_SOLVER_OK &&
              result.verdict == PE_PLO4_CERT_VERDICT_CERTIFIED,
          "base profile certifies");

    /* Wrong weight: same combos, changed range prior identity. */
    {
        double saved_weight = fixture.ranges[0].combos[0].weight;
        set_other_range_weight(&fixture.ranges[0], 0u, 1.0);
        CHECK(pe_plo4_tree_profile_validate(&profile, &tree,
                                            fixture.ranges,
                                            fixture.board) != 0,
              "changed range weight invalidates the profile");
        CHECK(pe_plo4_cert_evaluate_tree_profile(
                  &tree, fixture.ranges, fixture.board, &profile, &br,
                  &result) == PE_SOLVER_ERR_INVALID_CONFIG,
              "evaluation rejects a changed range weight");
        fixture.ranges[0].combos[0].weight = saved_weight;
    }

    /* Omitted raises: rebuilt tree has a different canonical hash. */
    config.raise_fraction_count = 0u;
    CHECK(pe_plo4_river_tree_build(&config, &other_tree) == 0,
          "raise-free mutation tree builds");
    CHECK(strcmp(other_tree.hash, tree.hash) != 0,
          "omitted raises change the tree hash");
    CHECK(pe_plo4_tree_profile_validate(&profile, &other_tree,
                                        fixture.ranges, fixture.board) != 0,
          "profile for the raise tree rejects a raise-free tree");
    pe_plo4_river_tree_free(&other_tree);

    /* Wrong pot accounting changes the tree identity. */
    fixture_tree_config(&fixture, &config);
    config.pot = 4.0 + 1e-3;
    CHECK(pe_plo4_river_tree_build(&config, &other_tree) == 0,
          "different-pot mutation tree builds");
    CHECK(strcmp(other_tree.hash, tree.hash) != 0,
          "different pot changes the tree hash");
    CHECK(pe_plo4_tree_profile_validate(&profile, &other_tree,
                                        fixture.ranges, fixture.board) != 0,
          "profile rejects wrong pot accounting");
    pe_plo4_river_tree_free(&other_tree);

    /* Mismatched action order. */
    {
        char saved[32];
        pe_plo4_tree_profile_row_t *row =
            (pe_plo4_tree_profile_row_t *)pe_plo4_tree_profile_row_at(
                &profile, 0u);
        memcpy(saved, row->action_ids[0], sizeof(saved));
        memcpy(row->action_ids[0], row->action_ids[1],
               sizeof(row->action_ids[0]));
        memcpy(row->action_ids[1], saved, sizeof(row->action_ids[1]));
        CHECK(pe_plo4_tree_profile_seal(&profile) == 0 &&
                  pe_plo4_tree_profile_validate(&profile, &tree,
                                                fixture.ranges,
                                                fixture.board) != 0,
              "mismatched action order is rejected");
        memcpy(saved, row->action_ids[0], sizeof(saved));
        memcpy(row->action_ids[0], row->action_ids[1],
               sizeof(row->action_ids[0]));
        memcpy(row->action_ids[1], saved, sizeof(row->action_ids[1]));
        CHECK(pe_plo4_tree_profile_seal(&profile) == 0 &&
                  pe_plo4_tree_profile_validate(&profile, &tree,
                                                fixture.ranges,
                                                fixture.board) == 0,
              "restored action order validates");
    }

    /* Non-normalized row. */
    {
        double *slot = pe_plo4_tree_profile_probabilities(&profile, 0u, 1u);
        double saved = slot[0];
        slot[0] = 0.5;
        CHECK(pe_plo4_tree_profile_seal(&profile) == 0 &&
                  pe_plo4_tree_profile_validate(&profile, &tree,
                                                fixture.ranges,
                                                fixture.board) != 0,
              "non-normalized profile row is rejected");
        slot[0] = saved;
        CHECK(pe_plo4_tree_profile_seal(&profile) == 0 &&
                  pe_plo4_tree_profile_validate(&profile, &tree,
                                                fixture.ranges,
                                                fixture.board) == 0,
              "restored probabilities validate");
    }

    pe_plo4_tree_profile_free(&profile);
    pe_plo4_river_tree_free(&tree);
    fixture_free(&fixture);
}

static void test_legacy_single_size_parity(void)
{
    fixture_t fixture;
    pe_plo4_river_tree_config_t config;
    pe_plo4_river_tree_t tree;
    pe_plo4_tree_profile_t profile;
    pe_best_response_vector_config_t br =
        pe_best_response_vector_config_default();
    pe_plo4_cert_result_t legacy_result;
    pe_plo4_cert_result_t profile_result;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    size_t row_index;

    fixture_init(&fixture);
    fixture_tree_config(&fixture, &config);
    config.pot = 63.0;
    config.stacks[0] = 68.5;
    config.stacks[1] = 68.5;
    config.bet_fraction_count = 1u;
    config.bet_fractions[0] = 1.0;
    config.raise_fraction_count = 0u;
    config.min_raise = 63.0;
    config.short_all_in = 0u;
    CHECK(pe_plo4_river_tree_build(&config, &tree) == 0,
          "legacy-equivalent tree builds");
    CHECK(tree.decision_count == 4u && tree.max_action_count == 2u,
          "legacy-equivalent tree keeps four binary decisions");
    CHECK(pe_plo4_tree_profile_init(&tree, fixture.ranges, fixture.board,
                                    "declared", &profile) == 0,
          "legacy-equivalent profile allocates");
    for (row_index = 0u; row_index < profile.decision_count; ++row_index)
    {
        const pe_plo4_tree_profile_row_t *row =
            pe_plo4_tree_profile_row_at(&profile, row_index);
        uint16_t action;
        size_t combo;
        for (action = 0u; action < row->action_count; ++action)
        {
            double *slot = pe_plo4_tree_profile_probabilities(
                &profile, row->node_id, action);
            for (combo = 0u; combo < profile.combo_width; ++combo)
                slot[combo] = 0.5;
        }
    }
    CHECK(pe_plo4_tree_profile_seal(&profile) == 0 &&
              pe_plo4_tree_profile_validate(&profile, &tree, fixture.ranges,
                                            fixture.board) == 0,
          "legacy-equivalent profile validates");

    ranges[0].combos = fixture.ranges[0].combos;
    ranges[0].count = fixture.ranges[0].count;
    ranges[1].combos = fixture.ranges[1].combos;
    ranges[1].count = fixture.ranges[1].count;
    memset(&spec, 0, sizeof(spec));
    spec.board = fixture.board;
    spec.ranges = ranges;
    spec.pot = 63.0;
    spec.stacks[0] = 68.5;
    spec.stacks[1] = 68.5;
    spec.bet_size = 63.0;
    spec.big_blind = 2.0;
    spec.first_to_act = 1u;
    spec.strategy = uniform_strategy;
    br.max_iterations = 64u;
    CHECK(pe_plo4_cert_evaluate(&spec, &br, &legacy_result) ==
              PE_SOLVER_OK,
          "legacy single-size fixture evaluates");
    CHECK(pe_plo4_cert_evaluate_tree_profile(
              &tree, fixture.ranges, fixture.board, &profile, &br,
              &profile_result) == PE_SOLVER_OK,
          "legacy-equivalent frozen profile evaluates");
    CHECK(fabs(legacy_result.joint_mass - profile_result.joint_mass) <= 1e-12,
          "legacy and profile joint mass match");
    CHECK(fabs(legacy_result.policy_value[0] - profile_result.policy_value[0]) <=
              1e-9 &&
              fabs(legacy_result.policy_value[1] -
                   profile_result.policy_value[1]) <= 1e-9,
          "legacy and profile policy values match");
    CHECK(fabs(legacy_result.br_value[0] - profile_result.br_value[0]) <= 1e-9 &&
              fabs(legacy_result.br_value[1] -
                   profile_result.br_value[1]) <= 1e-9,
          "legacy and profile BR values match");
    CHECK(fabs(legacy_result.br_gap[0] - profile_result.br_gap[0]) <= 1e-9 &&
              fabs(legacy_result.br_gap[1] - profile_result.br_gap[1]) <= 1e-9,
          "legacy and profile deviation gains match");
    CHECK(fabs(legacy_result.nashconv - profile_result.nashconv) <= 1e-9 &&
              fabs(legacy_result.exploitability -
                   profile_result.exploitability) <= 1e-9,
          "legacy and profile NashConv/exploitability match");
    CHECK(legacy_result.verdict == profile_result.verdict,
          "legacy and profile verdict match");

    pe_plo4_tree_profile_free(&profile);
    pe_plo4_river_tree_free(&tree);
    fixture_free(&fixture);
}

int main(void)
{
    test_tiny_exhaustive_oracle();
    test_profile_validation_rejections();
    test_legacy_single_size_parity();
    if (failures)
        fprintf(stderr, "test_plo4_tree_certification: %d failure(s)\n",
                failures);
    else
        puts("test_plo4_tree_certification: weighted tree profile matches "
             "exhaustive pure-response oracle");
    return failures ? 1 : 0;
}
