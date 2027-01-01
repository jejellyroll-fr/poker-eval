/*
 * test_plo4_river_tree.c - weighted PLO4 river ranges and versioned tree
 *
 * Issue #629.  The test covers the explicit weighted range contract, the
 * multi-size pot-limit tree (including short all-ins, stack caps, rounding,
 * deduplication, rake and stable action IDs), a hand-checked legacy fixture
 * and the canonical manifest hashes.
 */

#include <poker_eval/solver/pe_plo4_certification.h>
#include <poker_eval/solver/pe_plo4_river_tree.h>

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

#define CHECKF(condition, ...)                                         \
    do                                                                 \
    {                                                                  \
        if (!(condition))                                              \
        {                                                              \
            fprintf(stderr, "FAIL %s:%d: ", __FILE__, __LINE__);       \
            fprintf(stderr, __VA_ARGS__);                              \
            fputc('\n', stderr);                                       \
            failures++;                                                \
        }                                                              \
    } while (0)

static mask_t mask_from_text(const char *text)
{
    static const char ranks[] = "23456789TJQKA";
    static const char suits[] = "cdhs";
    mask_t mask = MASK_EMPTY;
    size_t i = 0u;

    while (text[i] != '\0')
    {
        const char *rank;
        const char *suit;
        int card;

        if (text[i] == ' ' || text[i] == '\t')
        {
            ++i;
            continue;
        }
        if (text[i + 1u] == '\0')
            break;
        rank = strchr(ranks, text[i]);
        suit = strchr(suits, text[i + 1u]);
        CHECK(rank != NULL && suit != NULL, "bad card text");
        if (rank && suit)
        {
            card = (int)(rank - ranks) + 13 * (int)(suit - suits);
            mask = mask_set(mask, card);
        }
        i += 2u;
    }
    return mask;
}

static uint64_t test_mask_key(mask_t mask)
{
    uint64_t key = 0u;
    int card;
    for (card = 0; card < MODERN_DECK_SIZE; ++card)
        if (mask_is_set(mask, card))
            key |= UINT64_C(1) << (unsigned)card;
    return key;
}

static const pe_plo4_river_tree_node_t *find_path(
    const pe_plo4_river_tree_t *tree, const char *path)
{
    size_t i;
    for (i = 0u; i < tree->node_count; ++i)
        if (strcmp(tree->nodes[i].path, path) == 0)
            return &tree->nodes[i];
    return NULL;
}

static const pe_plo4_tree_action_t *find_action(
    const pe_plo4_river_tree_node_t *node, const char *id)
{
    uint16_t i;
    for (i = 0u; i < node->action_count; ++i)
        if (strcmp(node->actions[i].id, id) == 0)
            return &node->actions[i];
    return NULL;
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

static void base_tree_config(pe_plo4_river_tree_config_t *config)
{
    pe_plo4_river_tree_config_default(config);
    config->pot = 20.0;
    config->stacks[0] = 80.0;
    config->stacks[1] = 80.0;
    config->big_blind = 2.0;
    config->first_to_act = 1u;
    config->rake_fraction = 0.0;
    config->rake_cap = 0.0;
    config->bet_fraction_count = 2u;
    config->bet_fractions[0] = 0.5;
    config->bet_fractions[1] = 1.0;
    config->raise_fraction_count = 2u;
    config->raise_fractions[0] = 0.5;
    config->raise_fractions[1] = 1.0;
    config->min_raise = 2.0;
    config->pot_limit = 1;
    config->rounding_chip = 0.0;
    config->all_in_action = 0u;
    config->short_all_in = 1u;
    config->raise_cap = 0u;
}

static void test_weighted_range_contract(void)
{
    mask_t board = mask_from_text("Ks9d4c2hTs");
    pe_plo4_weighted_range_t first;
    pe_plo4_weighted_range_t reordered;
    pe_plo4_weighted_range_t card_order;
    pe_plo4_weighted_range_t card_order_reordered;
    pe_plo4_weighted_range_t bad;
    char hash1[72];
    char hash2[72];
    size_t i;

    CHECK(pe_plo4_weighted_range_parse(
              "AsAhKdQd:2, KcKd7h6h:0.5, QcQdJcJd:0", board, &first) == 0,
          "weighted range parses");
    CHECK(first.count == 3u, "three declared combos");
    CHECK(first.live_count == 2u, "zero weight combo is not live");
    CHECK(fabs(first.declared_weight_sum - 2.5) < 1e-12,
          "declared weight sum");
    CHECK(fabs(first.positive_weight_sum - 2.5) < 1e-12,
          "positive weight sum ignores zero");
    CHECK(strncmp(first.hash, "sha256:", 7u) == 0, "range hash format");

    CHECK(pe_plo4_weighted_range_parse(
              "QcQdJcJd:0,KcKd7h6h:0.5,AsAhKdQd:2", board, &reordered) == 0,
          "reordered weighted range parses");
    CHECK(first.count == reordered.count, "same combo count");
    CHECK(strcmp(first.hash, reordered.hash) == 0,
          "range hash is independent of input order");
    for (i = 0u; i < first.count; ++i)
        CHECK(test_mask_key(first.combos[i].cards) ==
                      test_mask_key(reordered.combos[i].cards) &&
                  fabs(first.combos[i].weight - reordered.combos[i].weight) <
                      1e-12,
              "canonical combo order and weights");
    CHECK(pe_plo4_weighted_range_parse("AsAhKdQd:2", board, &card_order) == 0,
          "single hand range parses");
    CHECK(pe_plo4_weighted_range_parse("QdKdAhAs:2", board,
                                       &card_order_reordered) == 0,
          "card order inside a hand is free");
    CHECK(pe_plo4_weighted_range_hash(&card_order, hash1) == 0,
          "single hand hash");
    CHECK(pe_plo4_weighted_range_hash(&card_order_reordered, hash2) == 0,
          "reordered single hand hash");
    CHECK(strcmp(hash1, hash2) == 0,
          "canonical card order produces the same hash");
    pe_plo4_weighted_range_free(&card_order_reordered);

    CHECK(pe_plo4_weighted_range_parse("AsAhKdQd,AsAhKdQd", board,
                                       &bad) != 0,
          "duplicate hands are rejected");
    CHECK(pe_plo4_weighted_range_parse("AsAsKdQd", board, &bad) != 0,
          "duplicate cards in a hand are rejected");
    CHECK(pe_plo4_weighted_range_parse("AsKsQdJd", board, &bad) != 0,
          "board conflict is rejected");
    CHECK(pe_plo4_weighted_range_parse("AsAhKdQd:nan", board, &bad) != 0,
          "NaN weight is rejected");
    CHECK(pe_plo4_weighted_range_parse("AsAhKdQd:inf", board, &bad) != 0,
          "infinite weight is rejected");
    CHECK(pe_plo4_weighted_range_parse("AsAhKdQd:-1", board, &bad) != 0,
          "negative weight is rejected");
    CHECK(pe_plo4_weighted_range_parse("AsAhKdQd:", board, &bad) != 0,
          "empty weight is rejected");
    CHECK(pe_plo4_weighted_range_parse("AsAhKdQd:0,KcKd7h6h:0", board,
                                       &bad) != 0,
          "no positive weight is rejected");
    CHECK(pe_plo4_weighted_range_parse("", board, &bad) != 0,
          "empty range is rejected");
    CHECK(pe_plo4_weighted_range_parse("AsAhKd", board, &bad) != 0,
          "short hand is rejected");
    CHECK(pe_plo4_weighted_range_parse("AsAhKdQd:2,", board, &bad) == 0,
          "trailing separator is harmless");
    pe_plo4_weighted_range_free(&bad);
    pe_plo4_weighted_range_free(&card_order);
    pe_plo4_weighted_range_free(&reordered);
    pe_plo4_weighted_range_free(&first);
}

static void test_tree_20bb_80bb(void)
{
    pe_plo4_river_tree_config_t config;
    pe_plo4_river_tree_t tree;
    pe_plo4_river_tree_t again;
    const pe_plo4_river_tree_node_t *root;
    const pe_plo4_river_tree_node_t *facing;
    const pe_plo4_tree_action_t *action;
    size_t i;

    base_tree_config(&config);
    CHECK(pe_plo4_river_tree_build(&config, &tree) == 0,
          "20bb pot / 80bb stack tree builds");
    CHECK(pe_plo4_river_tree_build(&config, &again) == 0,
          "same tree builds twice");
    CHECK(tree.node_count == 69u, "69 nodes in the declared tree");
    CHECK(tree.decision_count == 24u, "24 decision nodes");
    CHECK(tree.terminal_count == 45u, "45 terminal nodes");
    CHECK(tree.max_action_count == 4u, "at most four actions at a decision");
    CHECK(strcmp(tree.hash, again.hash) == 0,
          "tree hash is deterministic and canonical");
    pe_plo4_river_tree_free(&again);

    root = &tree.nodes[0];
    CHECK(root->player == 1, "seat 1 acts first");
    CHECK(root->action_count == 3u, "root has check and two bet sizes");
    CHECK(strcmp(root->actions[0].id, "check") == 0, "stable check id");
    CHECK(strcmp(root->actions[1].id, "bet:0.5") == 0,
          "stable half-pot bet id");
    CHECK(strcmp(root->actions[2].id, "bet:1") == 0, "stable pot bet id");
    CHECK(fabs(root->actions[1].commitment - 10.0) < 1e-12,
          "half-pot bet is 10 chips");
    CHECK(fabs(root->actions[2].commitment - 20.0) < 1e-12,
          "pot bet is 20 chips");

    facing = find_path(&tree, "r/check/bet:0.5");
    CHECK(facing != NULL, "facing node exists");
    if (facing)
    {
        CHECK(facing->player == 1, "seat 1 faces the half-pot bet");
        CHECK(facing->action_count == 4u,
              "facing node offers fold, call and two raises");
        CHECK(strcmp(facing->actions[0].id, "fold") == 0, "fold id");
        CHECK(strcmp(facing->actions[1].id, "call") == 0, "call id");
        CHECK(fabs(facing->actions[1].commitment - 10.0) < 1e-12,
              "call commits 10 chips");
        CHECK(strcmp(facing->actions[2].id, "raise:0.5") == 0,
              "half-pot raise id");
        CHECK(fabs(facing->actions[2].commitment - 30.0) < 1e-12,
              "half-pot raise commits 30 chips");
        CHECK(strcmp(facing->actions[3].id, "raise:1") == 0,
              "pot raise id");
        CHECK(fabs(facing->actions[3].commitment - 50.0) < 1e-12,
              "pot raise commits 50 chips");
    }
    action = find_path(&tree, "r/check/bet:0.5") == NULL
                 ? NULL
                 : find_action(find_path(&tree, "r/check/bet:0.5"), "all-in");
    CHECK(action == NULL, "no explicit all-in action unless requested");
    {
        const pe_plo4_river_tree_node_t *fold =
            find_path(&tree, "r/check/bet:0.5/fold");
        CHECK(fold != NULL && fold->terminal && !fold->showdown,
              "half-pot bet folded is a fold terminal");
        if (fold)
        {
            CHECK(fold->winner == 0, "player 0 wins the folded pot");
            CHECK(fabs(fold->terminal_pot - 30.0) < 1e-12,
                  "fold terminal pot is 30 chips");
            CHECK(fabs(fold->terminal_invested[0] - 10.0) < 1e-12 &&
                      fabs(fold->terminal_invested[1]) < 1e-12,
                  "fold terminal investments are 10 and 0");
            CHECK(fabs(fold->payoff[0] - 20.0) < 1e-12 &&
                      fabs(fold->payoff[1]) < 1e-12,
                  "fold payoff is 20 for the winner and 0 for the folder");
        }
    }

    for (i = 0u; i < tree.node_count; ++i)
    {
        const pe_plo4_river_tree_node_t *node = &tree.nodes[i];
        double total = node->state.stack[0] + node->state.stack[1] +
                       node->state.pot;
        uint16_t a;
        uint16_t b;

        CHECK(fabs(total - 180.0) < 1e-9, "chips conserved at every node");
        if (node->terminal)
        {
            if (!node->showdown)
                CHECK(fabs(node->payoff[0] + node->payoff[1] -
                           (node->terminal_pot -
                            node->terminal_invested[0] -
                            node->terminal_invested[1] - node->rake)) <
                          1e-9,
                      "fold terminal payoff conserves the pot");
            continue;
        }
        CHECK(node->action_count > 0u, "decision node has legal actions");
        for (a = 0u; a < node->action_count; ++a)
        {
            const pe_plo4_tree_action_t *entry = &node->actions[a];
            CHECK(entry->id[0] != '\0', "stable action id is non-empty");
            CHECK(entry->child < tree.node_count &&
                      entry->child > node->id,
                  "child id is stable preorder");
            CHECK(pe_betting_action_is_legal(&node->state, &tree.rules,
                                             &entry->semantic) ==
                      PE_BETTING_OK,
                  "declared action is legal in the rules kernel");
            CHECK(fabs(entry->commitment) <=
                      node->state.stack[node->player] + 1e-9,
                  "action respects the stack cap");
            if (entry->kind == PE_ACTION_RAISE)
            {
                CHECK(entry->semantic.amount + 1e-9 >=
                          node->state.min_raise,
                      "full raise meets the minimum raise");
            }
            for (b = (uint16_t)(a + 1u); b < node->action_count; ++b)
                CHECK(strcmp(entry->id, node->actions[b].id) != 0,
                      "action ids are unique within a node");
        }
    }
    pe_plo4_river_tree_free(&tree);
}

static void test_dedup_short_all_in_rounding_and_rejections(void)
{
    pe_plo4_river_tree_config_t config;
    pe_plo4_river_tree_t tree;
    const pe_plo4_river_tree_node_t *root;
    const pe_plo4_river_tree_node_t *facing;

    /* Both sizes are capped by a 10-chip stack: one all-in action remains. */
    base_tree_config(&config);
    config.stacks[0] = 10.0;
    config.stacks[1] = 10.0;
    config.raise_fraction_count = 0u;
    CHECK(pe_plo4_river_tree_build(&config, &tree) == 0,
          "stack-capped tree builds");
    root = &tree.nodes[0];
    CHECK(root->action_count == 2u,
          "equivalent capped bets are deduplicated");
    CHECK(strcmp(root->actions[1].id, "all-in") == 0,
          "capped bet keeps the all-in id");
    CHECK(fabs(root->actions[1].commitment - 10.0) < 1e-12,
          "capped bet commits the whole stack");
    pe_plo4_river_tree_free(&tree);

    /* Short all-in below min_raise is allowed unless disabled. */
    base_tree_config(&config);
    config.stacks[0] = 25.0;
    config.stacks[1] = 80.0;
    config.bet_fraction_count = 1u;
    config.bet_fractions[0] = 1.0;
    config.raise_fraction_count = 1u;
    config.raise_fractions[0] = 1.0;
    config.min_raise = 20.0;
    config.short_all_in = 1u;
    CHECK(pe_plo4_river_tree_build(&config, &tree) == 0,
          "short all-in tree builds");
    facing = find_path(&tree, "r/bet:1");
    CHECK(facing != NULL && facing->player == 0, "short stack faces pot bet");
    if (facing)
    {
        CHECK(facing->action_count == 3u,
              "short all-in adds an all-in action");
        CHECK(find_action(facing, "all-in") != NULL,
              "short all-in action is present");
        CHECK(find_action(facing, "all-in") != NULL &&
                  fabs(find_action(facing, "all-in")->commitment - 25.0) < 1e-12,
              "short all-in commits only the remaining stack");
    }
    pe_plo4_river_tree_free(&tree);

    config.short_all_in = 0u;
    CHECK(pe_plo4_river_tree_build(&config, &tree) == 0,
          "short all-in disabled tree builds");
    facing = find_path(&tree, "r/bet:1");
    CHECK(facing != NULL && facing->action_count == 2u,
          "short all-in is omitted when disabled");
    pe_plo4_river_tree_free(&tree);

    /* Rounding down to a chip step. */
    base_tree_config(&config);
    config.bet_fraction_count = 1u;
    config.bet_fractions[0] = 0.333;
    config.raise_fraction_count = 0u;
    config.min_raise = 1.0;
    config.rounding_chip = 1.0;
    CHECK(pe_plo4_river_tree_build(&config, &tree) == 0,
          "rounding tree builds");
    root = &tree.nodes[0];
    CHECK(root->action_count == 2u, "rounded tree keeps check and bet");
    CHECK(fabs(root->actions[1].commitment - 6.0) < 1e-12,
          "0.333 of 20 rounded down to 6 chips");
    pe_plo4_river_tree_free(&tree);

    /* Explicit all-in action. */
    base_tree_config(&config);
    config.bet_fraction_count = 1u;
    config.bet_fractions[0] = 0.5;
    config.raise_fraction_count = 0u;
    config.all_in_action = 1u;
    CHECK(pe_plo4_river_tree_build(&config, &tree) == 0,
          "explicit all-in tree builds");
    root = &tree.nodes[0];
    {
        const pe_plo4_tree_action_t *all_in = find_action(root, "all-in");
        CHECK(all_in != NULL, "explicit all-in action is present");
        CHECK(all_in != NULL && fabs(all_in->commitment - 80.0) < 1e-12,
              "explicit all-in commits the stack");
    }
    pe_plo4_river_tree_free(&tree);

    /* Invalid/illegal declarations. */
    base_tree_config(&config);
    config.min_raise = 15.0;
    config.bet_fraction_count = 1u;
    config.bet_fractions[0] = 0.5;
    CHECK(pe_plo4_river_tree_build(&config, &tree) != 0,
          "opening bet below min_raise is rejected");
    base_tree_config(&config);
    config.pot_limit = 0;
    CHECK(pe_plo4_river_tree_build(&config, &tree) != 0,
          "non-pot-limit tree is rejected");
    base_tree_config(&config);
    config.version = 2u;
    CHECK(pe_plo4_river_tree_build(&config, &tree) != 0,
          "unsupported tree version is rejected");
    base_tree_config(&config);
    config.bet_fraction_count = 0u;
    CHECK(pe_plo4_river_tree_build(&config, &tree) != 0,
          "empty bet fraction list is rejected");
    base_tree_config(&config);
    config.bet_fractions[0] = 0.0;
    CHECK(pe_plo4_river_tree_build(&config, &tree) != 0,
          "zero fraction is rejected");
    base_tree_config(&config);
    config.pot = NAN;
    CHECK(pe_plo4_river_tree_build(&config, &tree) != 0,
          "non-finite pot is rejected");
    base_tree_config(&config);
    config.raise_cap = 1u;
    CHECK(pe_plo4_river_tree_build(&config, &tree) == 0,
          "full-raise cap tree builds");
    pe_plo4_river_tree_free(&tree);
}

static void test_rake_and_empty_support(void)
{
    pe_plo4_river_tree_config_t config;
    pe_plo4_river_tree_t tree;
    const pe_plo4_river_tree_node_t *showdown;
    pe_plo4_weighted_range_t ranges[2];
    pe_omaha_combo_t padded[2][4];
    pe_omaha_range_t omaha_ranges[2];
    pe_plo4_cert_spec_t spec;
    pe_best_response_vector_config_t br_config =
        pe_best_response_vector_config_default();
    pe_plo4_cert_result_t result;
    mask_t board = mask_from_text("Ks9d4c2hTs");

    base_tree_config(&config);
    config.bet_fraction_count = 1u;
    config.bet_fractions[0] = 0.5;
    config.raise_fraction_count = 0u;
    config.rake_fraction = 0.05;
    config.rake_cap = 1.0;
    CHECK(pe_plo4_river_tree_build(&config, &tree) == 0,
          "raked tree builds");
    showdown = find_path(&tree, "r/check/check");
    CHECK(showdown != NULL && showdown->showdown,
          "check-check is a showdown terminal");
    if (showdown)
    {
        CHECK(fabs(showdown->rake - 1.0) < 1e-12,
              "rake is capped at one chip");
        CHECK(fabs(showdown->terminal_pot - 20.0) < 1e-12,
              "showdown terminal pot");
    }
    pe_plo4_river_tree_free(&tree);

    /* Ranges whose only hands block each other have no legal deal. */
    CHECK(pe_plo4_weighted_range_parse("AsAhKdQd:1", board, &ranges[0]) == 0,
          "blocking range 0 parses");
    CHECK(pe_plo4_weighted_range_parse("AsKhQcJc:1", board, &ranges[1]) == 0,
          "blocking range 1 parses");
    memset(padded, 0, sizeof(padded));
    padded[0][0] = ranges[0].combos[0];
    padded[1][0] = ranges[1].combos[0];
    omaha_ranges[0].combos = padded[0];
    omaha_ranges[0].count = 1u;
    omaha_ranges[1].combos = padded[1];
    omaha_ranges[1].count = 1u;
    memset(&spec, 0, sizeof(spec));
    spec.board = board;
    spec.ranges = omaha_ranges;
    spec.pot = 20.0;
    spec.stacks[0] = 80.0;
    spec.stacks[1] = 80.0;
    spec.bet_size = 20.0;
    spec.big_blind = 2.0;
    spec.first_to_act = 1u;
    spec.strategy = uniform_strategy;
    CHECK(pe_plo4_cert_evaluate(&spec, &br_config, &result) ==
              PE_SOLVER_ERR_INVALID_CONFIG,
          "empty legal support is rejected");
    pe_plo4_weighted_range_free(&ranges[0]);
    pe_plo4_weighted_range_free(&ranges[1]);
}

static void test_legacy_fixture_reproduced(void)
{
    pe_plo4_river_tree_config_t config;
    pe_plo4_river_tree_t tree;
    pe_plo4_weighted_range_t ranges[2];
    pe_omaha_range_t omaha_ranges[2];
    pe_plo4_cert_spec_t legacy_spec;
    pe_plo4_cert_spec_t tree_spec;
    pe_best_response_vector_config_t br_config =
        pe_best_response_vector_config_default();
    pe_plo4_cert_result_t legacy_result;
    pe_plo4_cert_result_t tree_result;
    mask_t board = mask_from_text("Ks9d4c2hTs");
    uint8_t player;

    br_config.max_iterations = 64u;
    CHECK(pe_plo4_weighted_range_parse(
              "AsAhKdQd:1,AsKhQcJc:1,QcQdJcJd:1,KcKd7h6h:1", board,
              &ranges[0]) == 0,
          "legacy fixture range 0 parses");
    CHECK(pe_plo4_weighted_range_parse(
              "AhAcQdJd:2,KhQhJhTh:1,AcAd7c6c:3,9s9h8s7s:1", board,
              &ranges[1]) == 0,
          "legacy fixture range 1 parses");
    for (player = 0u; player < 2u; ++player)
    {
        omaha_ranges[player].combos = ranges[player].combos;
        omaha_ranges[player].count = ranges[player].count;
    }

    memset(&legacy_spec, 0, sizeof(legacy_spec));
    legacy_spec.board = board;
    legacy_spec.ranges = omaha_ranges;
    legacy_spec.pot = 63.0;
    legacy_spec.stacks[0] = 68.5;
    legacy_spec.stacks[1] = 68.5;
    legacy_spec.bet_size = 63.0;
    legacy_spec.big_blind = 2.0;
    legacy_spec.first_to_act = 1u;
    legacy_spec.strategy = uniform_strategy;

    base_tree_config(&config);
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
    CHECK(tree.decision_count == 4u,
          "legacy-equivalent tree has four decisions");
    CHECK(tree.max_action_count == 2u,
          "legacy-equivalent tree has two actions per decision");

    tree_spec = legacy_spec;
    tree_spec.tree = &tree;
    tree_spec.bet_size = 63.0;

    {
        size_t i;
        size_t j;
        double expected_mass = 0.0;
        for (i = 0u; i < ranges[0].count; ++i)
            for (j = 0u; j < ranges[1].count; ++j)
                if ((ranges[0].combos[i].cards &
                     ranges[1].combos[j].cards) == 0u)
                    expected_mass += ranges[0].combos[i].weight *
                                     ranges[1].combos[j].weight;
        CHECK(pe_plo4_cert_evaluate(&legacy_spec, &br_config,
                                    &legacy_result) == PE_SOLVER_OK,
              "legacy fixture evaluates");
        CHECK(fabs(legacy_result.joint_mass - expected_mass) < 1e-12,
              "hand-computed blockers joint mass matches");
        CHECK(expected_mass > 0.0 &&
                  expected_mass <
                      ranges[0].positive_weight_sum *
                          ranges[1].positive_weight_sum - 1e-12,
              "blockers remove legal pair mass");
    }
    CHECK(pe_plo4_cert_evaluate(&tree_spec, &br_config, &tree_result) ==
              PE_SOLVER_OK,
          "tree fixture evaluates");
    CHECK(fabs(legacy_result.joint_mass - tree_result.joint_mass) < 1e-12,
          "legacy and tree joint mass match");
    CHECK(fabs(legacy_result.policy_value[0] - tree_result.policy_value[0]) <
              1e-9,
          "legacy and tree policy value 0 match");
    CHECK(fabs(legacy_result.policy_value[1] - tree_result.policy_value[1]) <
              1e-9,
          "legacy and tree policy value 1 match");
    CHECK(fabs(legacy_result.br_value[0] - tree_result.br_value[0]) < 1e-9,
          "legacy and tree BR value 0 match");
    CHECK(fabs(legacy_result.br_value[1] - tree_result.br_value[1]) < 1e-9,
          "legacy and tree BR value 1 match");
    CHECK(fabs(legacy_result.nashconv - tree_result.nashconv) < 1e-9,
          "legacy and tree NashConv match");
    CHECK(legacy_result.verdict == tree_result.verdict,
          "legacy and tree verdict match");
    pe_plo4_river_tree_free(&tree);
    pe_plo4_weighted_range_free(&ranges[0]);
    pe_plo4_weighted_range_free(&ranges[1]);
}

static void test_manifest(void)
{
    pe_plo4_river_tree_config_t config;
    pe_plo4_river_tree_t tree;
    pe_plo4_weighted_range_t ranges[2];
    mask_t board = mask_from_text("Ks9d4c2hTs");
    FILE *file;
    char buffer[65536];
    size_t got;

    CHECK(pe_plo4_weighted_range_parse(
              "AsAhKdQd:2,AsKhQcJc:0.5,QcQdJcJd:0,KcKd7h6h:1.5", board,
              &ranges[0]) == 0,
          "manifest range 0 parses");
    CHECK(pe_plo4_weighted_range_parse(
              "AhAcQdJd:1,KhQhJhTh:2,AcAd7c6c:1,9s9h8s7s:1", board,
              &ranges[1]) == 0,
          "manifest range 1 parses");
    base_tree_config(&config);
    CHECK(pe_plo4_river_tree_build(&config, &tree) == 0,
          "manifest tree builds");
    file = tmpfile();
    CHECK(file != NULL, "temporary manifest file opens");
    if (file)
    {
        CHECK(pe_plo4_river_tree_manifest_write(file, &tree, ranges, board) ==
                  0,
              "manifest writes");
        rewind(file);
        got = fread(buffer, 1u, sizeof(buffer) - 1u, file);
        buffer[got] = '\0';
        CHECK(strstr(buffer, "\"schema\": \"pe-plo4-river-tree/v1\"") != NULL,
              "manifest schema");
        CHECK(strstr(buffer, tree.hash) != NULL, "manifest tree hash");
        CHECK(strstr(buffer, ranges[0].hash) != NULL,
              "manifest range 0 hash");
        CHECK(strstr(buffer, ranges[1].hash) != NULL,
              "manifest range 1 hash");
        CHECK(strstr(buffer, "\"decisions\": 24") != NULL,
              "manifest decision count");
        CHECK(strstr(buffer, "\"id\": \"bet:0.5\"") != NULL,
              "manifest action id");
        CHECK(strstr(buffer, "\"terminal_kind\": \"showdown\"") != NULL,
              "manifest showdown terminal");
        CHECK(strstr(buffer, "\"terminal_kind\": \"fold\"") != NULL,
              "manifest fold terminal");
        CHECK(strstr(buffer, "\"payoff\": [") != NULL,
              "manifest fold payoff");
        fclose(file);
    }
    pe_plo4_river_tree_free(&tree);
    pe_plo4_weighted_range_free(&ranges[0]);
    pe_plo4_weighted_range_free(&ranges[1]);
}

static int selector_manifest(int all_in)
{
    pe_plo4_river_tree_config_t config;
    pe_plo4_river_tree_t tree;
    pe_plo4_weighted_range_t ranges[2] = {{0}, {0}};
    mask_t board = mask_from_text("Ks9d4c2hTs");
    int result = 1;
    base_tree_config(&config);
    config.stacks[0] = config.stacks[1] = 200.0;
    config.raise_cap = 2u;
    if (all_in)
    {
        config.stacks[0] = 30.0;
        config.stacks[1] = 15.0;
        config.all_in_action = 1u;
    }
    if (pe_plo4_weighted_range_parse("AsAhKdQd:2", board, &ranges[0]) ||
        pe_plo4_weighted_range_parse("KhQhJhTh:1,AcAd7c6c:0.5,2c3c5c7c:0", board, &ranges[1])) goto done;
    if (pe_plo4_river_tree_build(&config, &tree)) goto done;
    result = pe_plo4_river_tree_manifest_write(stdout, &tree, ranges, board) != 0;
    pe_plo4_river_tree_free(&tree);
done:
    pe_plo4_weighted_range_free(&ranges[0]);
    pe_plo4_weighted_range_free(&ranges[1]);
    return result;
}

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "--selector-manifest")) return selector_manifest(0);
    if (argc == 2 && !strcmp(argv[1], "--selector-all-in-manifest")) return selector_manifest(1);
    test_weighted_range_contract();
    test_tree_20bb_80bb();
    test_dedup_short_all_in_rounding_and_rejections();
    test_rake_and_empty_support();
    test_legacy_fixture_reproduced();
    test_manifest();
    if (failures)
        fprintf(stderr, "test_plo4_river_tree: %d failure(s)\n", failures);
    else
        puts("test_plo4_river_tree: weighted ranges and versioned tree match");
    return failures ? 1 : 0;
}
