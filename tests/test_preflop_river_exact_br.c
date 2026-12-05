/* test_preflop_river_exact_br.c - exact best response on a river-root game.
 *
 * Issue #579.  The sampled best response deals every hand at the root and
 * then maximises per history, so it sees the opponent's cards: on a river
 * root its exploitability stays 8-230x above the true value whatever the
 * iteration count.  A river-root game over explicit, equally weighted ranges
 * has one chance event (the deal), so the game lists every deal and the exact
 * best response (#233) applies.
 *
 * Game: board As 7d 4c 2h Ks, pot 10, one bet of 10, no raise.  Seat 1 bets
 * or checks with three sets of aces and six air hands; seat 0 folds or calls
 * with three king-queen bluff-catchers.  No card of one range blocks the
 * other, so the closed form applies: bet every set, bluff 1.5 of the 6 air
 * combos (each air hand bets 25%), call 50%.  Payoffs are constant-sum
 * (10), so NashConv is the sum of both best-response gaps.
 *
 * Checks:
 *   1. the river root lists the 27 legal deals and each one seats its holes
 *      with the board dead;
 *   2. exact NashConv is 0 on the analytic equilibrium and 10/3 on the
 *      uniform strategy (both computed by hand);
 *   3. the exact measurement works on the solver's own average strategy;
 *   4. a flop root keeps refusing the exact best response explicitly.
 */

#include <poker_eval/core/cardmask_compat.h>
#include <poker_eval/deck/deck_std.h>
#include <poker_eval/engine/solvers/cfr/mpf_tree.h>
#include <poker_eval/range.h>
#include <poker_eval/solver/pe_external_best_response.h>
#include <poker_eval/solver/pe_preflop_allin_game.h>
#include <poker_eval/solver/pe_range.h>
#include <poker_eval/solver/pe_rng.h>
#include <poker_eval/solver/pe_storage.h>

#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#define TREE_JSON_TEMPLATE \
"{" \
"  \"version\": 1," \
"  \"root\": \"bettor\"," \
"  \"betProfiles\": [ { \"id\": \"fixed\", \"sizes\": [10.0], \"pot_sizing\": false } ]," \
"  \"nodes\": [" \
"    { \"id\": \"bettor\", \"type\": \"player\", \"street\": \"%s\", \"player\": 1," \
"      \"bet_profile\": \"fixed\"," \
"      \"actions\": [ { \"type\": \"call\", \"next\": \"showdown\" }," \
"                     { \"type\": \"raise\", \"size_index\": 0, \"next\": \"caller\" } ] }," \
"    { \"id\": \"caller\", \"type\": \"player\", \"street\": \"%s\", \"player\": 0," \
"      \"bet_profile\": \"fixed\"," \
"      \"actions\": [ { \"type\": \"fold\", \"next\": \"bettor_wins\" }," \
"                     { \"type\": \"call\", \"next\": \"showdown\" } ] }," \
"    { \"id\": \"bettor_wins\", \"type\": \"terminal\", \"street\": \"%s\" }," \
"    { \"id\": \"showdown\", \"type\": \"terminal\", \"street\": \"%s\" }" \
"  ]" \
"}"

#define BETTOR_RANGE "AhAd,AhAc,AdAc,6h5h,6d5d,6c5c,6s5s,9h8h,9d8d"
#define CALLER_RANGE "KhQh,KdQd,KcQc"

typedef enum
{
    POLICY_EQUILIBRIUM,
    POLICY_UNIFORM
} policy_t;

static policy_t g_policy;
static mask_t g_aces; /* the three live aces: a bettor hand holding one is value */

static mask_t card_mask(int rank, int suit)
{
    StdDeck_CardMask mask;
    StdDeck_CardMask_RESET(mask);
    StdDeck_CardMask_SET(mask, StdDeck_MAKE_CARD(rank, suit));
    return cardmask_to_mask_t(mask);
}

/* Frozen behavioral policy, read from the dealt state: node 0 is the bettor
 * (check, bet), node 1 the caller (fold, call). */
static double fixed_policy(const void *state, uint64_t infoset_key,
                           uint16_t action, void *user)
{
    const pe_preflop_betting_state_t *s = state;
    double aggressive = 0.5;
    (void)infoset_key;
    (void)user;
    if (g_policy == POLICY_EQUILIBRIUM)
    {
        if (s->betting.to_act == 1)
            aggressive = (s->holes[1] & g_aces) ? 1.0 : 0.25;
        else
            aggressive = 0.5;
    }
    return action == 1u ? aggressive : 1.0 - aggressive;
}

static int run_solve(pe_preflop_allin_game_t *game, int iterations,
                     uint64_t seed, pe_storage_t **out_storage)
{
    pe_storage_t *storage = pe_storage_create(32);
    pe_external_sampling_ctx_t ctx[2];
    pe_update_batch_t batch = {0};
    const pe_external_game_t *external = pe_preflop_allin_external(game);
    int failed = 0;

    if (!storage)
        return -1;
    pe_preflop_allin_game_set_storage(game, storage);
    for (int player = 0; player < 2; ++player)
        if (pe_external_sampling_ctx_init(&ctx[player], external,
                                          pe_storage_ram_ops(), storage,
                                          player, seed + (uint64_t)player) != 0)
        {
            pe_storage_destroy(storage);
            return -1;
        }
    for (int iteration = 0; iteration < iterations && !failed; ++iteration)
    {
        for (int player = 0; player < 2 && !failed; ++player)
        {
            if (pe_external_sampling_run(&ctx[player], &batch) != 0)
            {
                failed = 1;
                break;
            }
            for (size_t i = 0u; i < batch.count; ++i)
            {
                double *regret = pe_storage_values(
                    storage, batch.items[i].infoset, PE_VALUES_REGRET);
                double *average = pe_storage_values(
                    storage, batch.items[i].infoset, PE_VALUES_AVERAGE);
                if (!regret || !average)
                {
                    failed = 1;
                    break;
                }
                regret[batch.items[i].action] += batch.items[i].delta;
                average[batch.items[i].action] += batch.items[i].average_delta;
            }
            pe_update_batch_clear(&batch);
        }
    }
    pe_update_batch_destroy(&batch);
    for (int player = 0; player < 2; ++player)
        pe_external_sampling_ctx_destroy(&ctx[player]);
    if (failed)
    {
        pe_storage_destroy(storage);
        return -1;
    }
    *out_storage = storage;
    return 0;
}

/* NashConv of `external` measured exactly, or a negative BR status. */
static int exact_nash_conv(const pe_external_game_t *external, double *out)
{
    pe_external_br_config_t config = pe_external_br_config_default();
    double total = 0.0;
    config.mode = PE_BR_EXACT;
    for (uint8_t player = 0u; player < 2u; ++player)
    {
        pe_external_br_result_t result;
        int status;
        memset(&result, 0, sizeof(result));
        status = pe_external_best_response_exact(external, player, &config,
                                                 &result);
        if (status != PE_BR_OK)
            return status;
        assert(result.mode == PE_BR_EXACT);
        assert(result.guarantee == PE_GUARANTEE_NASH);
        total += result.br_gap;
    }
    *out = total;
    return PE_BR_OK;
}

typedef struct
{
    mpf_tree_def_t *tree;
    pe_range_t *ranges[2];
    pe_preflop_allin_game_t *game;
    mask_t board;
} river_game_t;

static void river_game_create(river_game_t *out, const char *street_word,
                              int street, const char *board_text)
{
    char tree_json[2048];
    mpf_tree_error_t tree_error;
    StdDeck_CardMask board;
    pe_preflop_allin_rules_t rules;
    int cards = 0;

    memset(out, 0, sizeof(*out));
    snprintf(tree_json, sizeof(tree_json), TREE_JSON_TEMPLATE, street_word,
             street_word, street_word, street_word);
    memset(&tree_error, 0, sizeof(tree_error));
    out->tree = mpf_tree_load_json(tree_json, strlen(tree_json), &tree_error);
    assert(out->tree != NULL);

    StdDeck_CardMask_RESET(board);
    for (size_t i = 0u; board_text[i] && board_text[i + 1u]; i += 2u)
    {
        char text[3] = { board_text[i], board_text[i + 1u], '\0' };
        int card = -1;
        assert(StdDeck_stringToCard(text, &card) == 2);
        StdDeck_CardMask_SET(board, card);
        cards++;
    }
    assert(cards == (street == (int)PE_HOLDEM_RIVER ? 5 : 3));
    out->board = cardmask_to_mask_t(board);

    /* Seat 0 is the caller, seat 1 the bettor (the tree's player labels). */
    assert(pe_solver_range_parse(game_holdem, CALLER_RANGE, board,
                                 &out->ranges[0]) == PE_SOLVER_OK);
    assert(pe_solver_range_parse(game_holdem, BETTOR_RANGE, board,
                                 &out->ranges[1]) == PE_SOLVER_OK);

    memset(&rules, 0, sizeof(rules));
    rules.variant = PE_PREFLOP_HOLDEM;
    rules.player_count = 2;
    rules.stacks[0] = 100.0;
    rules.stacks[1] = 100.0;
    rules.min_raise = 1.0;
    rules.raise_cap = 4;
    rules.allow_nonallin_call = 1;
    rules.showdown_samples = 64;
    rules.showdown_seed = 0x579u;
    rules.tree = out->tree;
    rules.tree_showdown = 1;
    rules.root_street = street;
    rules.root_board = (uint64_t)out->board;
    rules.root_pot = 10.0;
    rules.root_to_act = 1;

    out->game = pe_preflop_allin_game_create(&rules, out->ranges);
    assert(out->game != NULL);
}

static void river_game_destroy(river_game_t *g)
{
    pe_preflop_allin_game_destroy(g->game);
    pe_range_free(g->ranges[0]);
    pe_range_free(g->ranges[1]);
    mpf_tree_free(g->tree);
}

static void check_deal_list(const river_game_t *g)
{
    const pe_external_game_t *external = pe_preflop_allin_external(g->game);
    mask_t seen[27];
    uint32_t count;

    assert(external->chance_outcome_count != NULL);
    assert(external->apply_chance != NULL);
    count = external->chance_outcome_count(external->root, external->user);
    assert(count == 27u); /* 3 catchers x 9 bettor hands, nothing blocked */
    for (uint32_t outcome = 0u; outcome < count; ++outcome)
    {
        const pe_preflop_betting_state_t *child = external->apply_chance(
            external->root, (int)outcome, external->user);
        assert(child != NULL);
        assert(!child->is_chance);
        assert(child->tree_node_index == 0);
        assert(child->betting.to_act == 1);
        assert((child->holes[0] & g->board) == 0);
        assert((child->holes[1] & g->board) == 0);
        assert((child->holes[0] & child->holes[1]) == 0);
        seen[outcome] = child->holes[0] | child->holes[1];
        for (uint32_t earlier = 0u; earlier < outcome; ++earlier)
            assert(seen[earlier] != seen[outcome]);
        external->release_state(child, external->user);
    }
    /* Past the last deal there is no outcome. */
    assert(external->apply_chance(external->root, (int)count,
                                  external->user) == NULL);
    printf("  river root lists %u deals: OK\n", count);
}

static void check_fixed_policies(const river_game_t *g)
{
    pe_external_game_t external = *pe_preflop_allin_external(g->game);
    double nash_conv = -1.0;

    external.action_probability = fixed_policy;

    g_policy = POLICY_EQUILIBRIUM;
    assert(exact_nash_conv(&external, &nash_conv) == PE_BR_OK);
    printf("  equilibrium NashConv %.9f (expected 0)\n", nash_conv);
    assert(fabs(nash_conv) < 1e-9);

    g_policy = POLICY_UNIFORM;
    assert(exact_nash_conv(&external, &nash_conv) == PE_BR_OK);
    printf("  uniform NashConv %.9f (expected 10/3)\n", nash_conv);
    assert(fabs(nash_conv - 10.0 / 3.0) < 1e-9);
}

static void check_solver_average(const river_game_t *g)
{
    pe_storage_t *storage = NULL;
    double nash_conv = -1.0;

    assert(run_solve(g->game, 20000, 0x579u, &storage) == 0);
    /* Measure the average strategy, as the solver does, not the current
     * regret-matched one. */
    pe_preflop_allin_game_set_average_policy(g->game, 1);
    assert(exact_nash_conv(pe_preflop_allin_external(g->game), &nash_conv) ==
           PE_BR_OK);
    printf("  average strategy after 20000 iterations: NashConv %.6f\n",
           nash_conv);
    /* Far below the uniform 10/3, and a real (non-negative) exploitability.
     * The sampled measurement of the same strategy stays near 5-8 (#579). */
    assert(nash_conv >= -1e-9 && nash_conv < 0.5);
    pe_preflop_allin_game_set_average_policy(g->game, 0);
    pe_preflop_allin_game_set_storage(g->game, NULL);
    pe_storage_destroy(storage);
}

static void check_flop_refuses(void)
{
    river_game_t flop;
    double nash_conv = -1.0;
    river_game_create(&flop, "FLOP", (int)PE_HOLDEM_FLOP, "As7d4c");
    /* More chance after the deal: the deal list is not built, and the exact
     * best response says so instead of measuring the wrong game. */
    assert(pe_preflop_allin_external(flop.game)->chance_outcome_count == NULL);
    assert(exact_nash_conv(pe_preflop_allin_external(flop.game), &nash_conv) ==
           PE_BR_ERR_CHANCE_NOT_ENUMERABLE);
    river_game_destroy(&flop);
    printf("  flop root: exact BR refused (not enumerable): OK\n");
}

int main(void)
{
    river_game_t river;
    printf("test_preflop_river_exact_br\n");
    g_aces = card_mask(StdDeck_Rank_ACE, StdDeck_Suit_HEARTS) |
             card_mask(StdDeck_Rank_ACE, StdDeck_Suit_DIAMONDS) |
             card_mask(StdDeck_Rank_ACE, StdDeck_Suit_CLUBS);
    river_game_create(&river, "RIVER", (int)PE_HOLDEM_RIVER, "As7d4c2hKs");
    check_deal_list(&river);
    check_fixed_policies(&river);
    check_solver_average(&river);
    river_game_destroy(&river);
    check_flop_refuses();
    return 0;
}
