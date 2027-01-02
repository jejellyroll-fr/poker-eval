/*
 * test_plo4_certification.c - independent oracle for issue #283 tranche 1.
 *
 * The main fixture is a two-combo ranges game on a river board. Profile-row
 * conditional EVs are also checked on a turn board with an independent
 * enumeration of river runouts. The oracle below
 * enumerates every legal ordered pair, derives hand strengths with the product
 * Omaha evaluator, and computes the policy value and both best responses by
 * hand instead of reusing the certification module or the showdown kernel.
 * It therefore checks the whole contract: weighted ranges, blockers, the
 * check/bet/fold tree, net-of-investment payoffs, the NashConv definition and
 * the exact/not_certified labels.
 */

#include <poker_eval/deck/deck_std.h>
#include <poker_eval/games/eval_omaha.h>
#include <poker_eval/solver/pe_plo4_certification.h>
#include <poker_eval/solver/pe_plo4_strategy_analysis.h>
#include <poker_eval/solver/pe_strategy_rules.h>

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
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

#define FIXTURE_MAX_COMBOS 4u

typedef struct
{
    mask_t board;
    pe_omaha_combo_t combos[2][FIXTURE_MAX_COMBOS];
    size_t count[2];
    HandVal strength[2][FIXTURE_MAX_COMBOS];
    double pot;
    double invested[2];
    double bet_size;
    double big_blind;
} fixture_t;

typedef enum
{
    TERMINAL_SHOWDOWN_10 = 0,
    TERMINAL_SHOWDOWN_20,
    TERMINAL_FOLD_P0,
    TERMINAL_FOLD_P1
} terminal_t;

static mask_t card(int rank, int suit)
{
    return mask_set(MASK_EMPTY, MODERN_MAKE_CARD(rank, suit));
}

static StdDeck_CardMask to_std_mask(mask_t cards)
{
    StdDeck_CardMask result;
    int card_index;

    StdDeck_CardMask_RESET(result);
    for (card_index = 0; card_index < MODERN_DECK_SIZE; ++card_index)
        if (mask_is_set(cards, card_index))
            StdDeck_CardMask_SET(result, card_index);
    return result;
}

static int card_from_text(char rank_char, char suit_char)
{
    static const char ranks[] = "23456789TJQKA";
    const char *found = strchr(ranks, rank_char);
    int suit;

    if (!found || rank_char == '\0')
        return -1;
    switch (suit_char)
    {
    case 'c': suit = MODERN_SUIT_CLUBS; break;
    case 'd': suit = MODERN_SUIT_DIAMONDS; break;
    case 'h': suit = MODERN_SUIT_HEARTS; break;
    case 's': suit = MODERN_SUIT_SPADES; break;
    default: return -1;
    }
    return MODERN_MAKE_CARD((int)(found - ranks), suit);
}

static mask_t mask_from_text(const char *text)
{
    mask_t result = MASK_EMPTY;
    size_t i;

    for (i = 0u; text[i] != '\0' && text[i + 1u] != '\0'; i += 2u)
    {
        int value = card_from_text(text[i], text[i + 1u]);
        CHECK(value >= 0, "bad card text");
        if (value >= 0)
            result = mask_set(result, value);
    }
    return result;
}

static mask_t relabel_suits(mask_t cards)
{
    mask_t result = MASK_EMPTY;
    int card_index;

    for (card_index = 0; card_index < MODERN_DECK_SIZE; ++card_index)
        if (mask_is_set(cards, card_index))
        {
            int rank = MODERN_GET_RANK(card_index);
            int suit = (MODERN_GET_SUIT(card_index) + 1) % 4;
            result = mask_set(result, MODERN_MAKE_CARD(rank, suit));
        }
    return result;
}

static int g_strategy_mode = 0;

/* The strategy the module is handed, mirrored here as a pure function so the
 * oracle can read it without calling the module. */
static double strategy_prob(uint16_t infoset, size_t combo, uint16_t action)
{
    double second;
    if (g_strategy_mode == 1)
    {
        static const double second_by_infoset[4] = {0.25, 0.4, 0.55, 0.75};
        second = second_by_infoset[infoset % 4u];
        return action == 1u ? second : 1.0 - second;
    }
    switch (infoset)
    {
    case PE_PLO4_CERT_INFOSET_OPEN_P0: second = combo == 0u ? 0.0 : 1.0; break;
    case PE_PLO4_CERT_INFOSET_FACING_P0: second = combo == 0u ? 0.5 : 0.2; break;
    case PE_PLO4_CERT_INFOSET_OPEN_P1: second = combo == 0u ? 0.4 : 0.9; break;
    case PE_PLO4_CERT_INFOSET_FACING_P1:
    default: second = 0.5; break;
    }
    return action == 1u ? second : 1.0 - second;
}

static int fixture_strategy(void *user, uint16_t infoset, uint16_t action,
                            pe_value_vec_t *out)
{
    size_t combo;

    (void)user;
    if (!out || action >= PE_PLO4_CERT_ACTION_COUNT)
        return -1;
    for (combo = 0u; combo < out->n; ++combo)
        out->v[combo] = strategy_prob(infoset, combo, action);
    return 0;
}

static int all_fold_strategy(void *user, uint16_t infoset, uint16_t action,
                             pe_value_vec_t *out)
{
    size_t combo;

    (void)user;
    (void)infoset;
    if (!out || action >= PE_PLO4_CERT_ACTION_COUNT)
        return -1;
    for (combo = 0u; combo < out->n; ++combo)
        out->v[combo] = 1.0;
    return 0;
}

static int all_check_strategy(void *user, uint16_t infoset, uint16_t action,
                              pe_value_vec_t *out)
{
    size_t combo;

    (void)user;
    (void)infoset;
    if (!out || action >= PE_PLO4_CERT_ACTION_COUNT)
        return -1;
    for (combo = 0u; combo < out->n; ++combo)
        out->v[combo] = action == 0u ? 1.0 : 0.0;
    return 0;
}

static int setup_fixture(fixture_t *fixture, int weighted)
{
    size_t player;
    size_t combo;

    memset(fixture, 0, sizeof(*fixture));
    fixture->board = card(MODERN_RANK_2, MODERN_SUIT_CLUBS) |
                     card(MODERN_RANK_7, MODERN_SUIT_DIAMONDS) |
                     card(MODERN_RANK_T, MODERN_SUIT_HEARTS) |
                     card(MODERN_RANK_J, MODERN_SUIT_SPADES) |
                     card(MODERN_RANK_Q, MODERN_SUIT_CLUBS);
    /* P0: Broadway, then a pair of nines. */
    fixture->combos[0][0].cards =
        card(MODERN_RANK_A, MODERN_SUIT_SPADES) |
        card(MODERN_RANK_K, MODERN_SUIT_SPADES) |
        card(MODERN_RANK_Q, MODERN_SUIT_HEARTS) |
        card(MODERN_RANK_J, MODERN_SUIT_HEARTS);
    fixture->combos[0][1].cards =
        card(MODERN_RANK_9, MODERN_SUIT_SPADES) |
        card(MODERN_RANK_9, MODERN_SUIT_HEARTS) |
        card(MODERN_RANK_8, MODERN_SUIT_SPADES) |
        card(MODERN_RANK_8, MODERN_SUIT_HEARTS);
    /* P1: Broadway, then a pair of sevens. */
    fixture->combos[1][0].cards =
        card(MODERN_RANK_A, MODERN_SUIT_DIAMONDS) |
        card(MODERN_RANK_K, MODERN_SUIT_DIAMONDS) |
        card(MODERN_RANK_Q, MODERN_SUIT_DIAMONDS) |
        card(MODERN_RANK_J, MODERN_SUIT_DIAMONDS);
    fixture->combos[1][1].cards =
        card(MODERN_RANK_7, MODERN_SUIT_SPADES) |
        card(MODERN_RANK_7, MODERN_SUIT_HEARTS) |
        card(MODERN_RANK_6, MODERN_SUIT_SPADES) |
        card(MODERN_RANK_6, MODERN_SUIT_HEARTS);
    fixture->count[0] = 2u;
    fixture->count[1] = 2u;
    fixture->combos[0][0].weight = weighted ? 1.0 : 1.0;
    fixture->combos[0][1].weight = weighted ? 2.0 : 1.0;
    fixture->combos[1][0].weight = weighted ? 0.5 : 1.0;
    fixture->combos[1][1].weight = weighted ? 1.5 : 1.0;
    fixture->pot = 10.0;
    fixture->invested[0] = 5.0;
    fixture->invested[1] = 5.0;
    fixture->bet_size = 5.0;
    fixture->big_blind = 2.0;
    for (player = 0u; player < 2u; ++player)
        for (combo = 0u; combo < fixture->count[player]; ++combo)
        {
            HandVal value = HandVal_NOTHING;

            if (StdDeck_OmahaHi_EVAL(
                    to_std_mask(fixture->combos[player][combo].cards),
                    to_std_mask(fixture->board), &value) != 0)
                return -1;
            fixture->strength[player][combo] = value;
        }
    return 0;
}

static int fixture_recompute_strengths(fixture_t *fixture)
{
    size_t player;
    size_t combo;

    for (player = 0u; player < 2u; ++player)
        for (combo = 0u; combo < fixture->count[player]; ++combo)
        {
            HandVal value = HandVal_NOTHING;

            if (StdDeck_OmahaHi_EVAL(
                    to_std_mask(fixture->combos[player][combo].cards),
                    to_std_mask(fixture->board), &value) != 0)
                return -1;
            fixture->strength[player][combo] = value;
        }
    return 0;
}

static void init_custom_fixture(fixture_t *fixture)
{
    memset(fixture, 0, sizeof(*fixture));
    fixture->board = mask_from_text("2c7dThJsQc");
    fixture->pot = 10.0;
    fixture->invested[0] = 5.0;
    fixture->invested[1] = 5.0;
    fixture->bet_size = 5.0;
    fixture->big_blind = 2.0;
}

static void set_combo(fixture_t *fixture, size_t player, size_t index,
                      const char *text, double weight)
{
    fixture->combos[player][index].cards = mask_from_text(text);
    fixture->combos[player][index].weight = weight;
    if (index + 1u > fixture->count[player])
        fixture->count[player] = index + 1u;
}

static void build_spec(const fixture_t *fixture, pe_plo4_cert_spec_t *spec,
                       pe_omaha_range_t ranges[2],
                       pe_plo4_cert_strategy_fn strategy)
{
    memset(spec, 0, sizeof(*spec));
    ranges[0].combos = fixture->combos[0];
    ranges[0].count = fixture->count[0];
    ranges[1].combos = fixture->combos[1];
    ranges[1].count = fixture->count[1];
    spec->board = fixture->board;
    spec->ranges = ranges;
    spec->pot = fixture->pot;
    spec->invested[0] = fixture->invested[0];
    spec->invested[1] = fixture->invested[1];
    spec->stacks[0] = 5.0;
    spec->stacks[1] = 5.0;
    spec->bet_size = fixture->bet_size;
    spec->big_blind = fixture->big_blind;
    spec->strategy = strategy;
    spec->strategy_user = NULL;
}

static int pair_legal(const fixture_t *fixture, size_t h0, size_t h1)
{
    mask_t left = fixture->combos[0][h0].cards;
    mask_t right = fixture->combos[1][h1].cards;

    if ((left & fixture->board) != 0u || (right & fixture->board) != 0u)
        return 0;
    return (left & right) == 0u;
}

static double joint_mass(const fixture_t *fixture)
{
    double mass = 0.0;
    size_t h0;
    size_t h1;

    for (h0 = 0u; h0 < fixture->count[0]; ++h0)
        for (h1 = 0u; h1 < fixture->count[1]; ++h1)
            if (pair_legal(fixture, h0, h1))
                mass += fixture->combos[0][h0].weight *
                        fixture->combos[1][h1].weight;
    return mass;
}

/* P0's utility at one terminal, in chips, net of its investment. */
static double terminal_u0(const fixture_t *fixture, terminal_t terminal,
                          size_t h0, size_t h1)
{
    double pot;
    double invested;
    double share;
    HandVal left = fixture->strength[0][h0];
    HandVal right = fixture->strength[1][h1];

    switch (terminal)
    {
    case TERMINAL_FOLD_P0:
        return -fixture->invested[0];
    case TERMINAL_FOLD_P1:
        return fixture->pot - fixture->invested[0];
    case TERMINAL_SHOWDOWN_10:
        pot = fixture->pot;
        invested = fixture->invested[0];
        break;
    case TERMINAL_SHOWDOWN_20:
    default:
        pot = fixture->pot + 2.0 * fixture->bet_size;
        invested = fixture->invested[0] + fixture->bet_size;
        break;
    }
    share = left > right ? pot : (left == right ? pot * 0.5 : 0.0);
    return share - invested;
}

/* Independent turn-showdown oracle: enumerate all legal river cards rather
 * than reusing the certifier's precomputed runout strengths. */
static double expected_terminal_u0(const fixture_t *fixture,
                                   terminal_t terminal, size_t h0, size_t h1)
{
    double pot;
    double invested;
    double share_sum = 0.0;
    size_t runouts = 0u;
    int river;

    if (mask_popcount(fixture->board) == 5 ||
        terminal == TERMINAL_FOLD_P0 || terminal == TERMINAL_FOLD_P1)
        return terminal_u0(fixture, terminal, h0, h1);
    if (terminal == TERMINAL_SHOWDOWN_10)
    {
        pot = fixture->pot;
        invested = fixture->invested[0];
    }
    else
    {
        pot = fixture->pot + 2.0 * fixture->bet_size;
        invested = fixture->invested[0] + fixture->bet_size;
    }
    for (river = 0; river < MODERN_DECK_SIZE; ++river)
    {
        mask_t river_board;
        HandVal left = HandVal_NOTHING;
        HandVal right = HandVal_NOTHING;
        if (mask_is_set(fixture->board, river) ||
            mask_is_set(fixture->combos[0][h0].cards, river) ||
            mask_is_set(fixture->combos[1][h1].cards, river))
            continue;
        river_board = mask_set(fixture->board, river);
        if (StdDeck_OmahaHi_EVAL(
                to_std_mask(fixture->combos[0][h0].cards),
                to_std_mask(river_board), &left) != 0 ||
            StdDeck_OmahaHi_EVAL(
                to_std_mask(fixture->combos[1][h1].cards),
                to_std_mask(river_board), &right) != 0)
            return NAN;
        share_sum += left > right ? pot
                                   : (left == right ? pot * 0.5 : 0.0);
        ++runouts;
    }
    return runouts > 0u ? share_sum / (double)runouts - invested : NAN;
}

/* P0 utility under the policy for one legal pair. */
static double policy_u0(const fixture_t *fixture, size_t h0, size_t h1)
{
    double value = 0.0;
    double p_check = strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P0, h0, 0u);
    double p_bet = strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P0, h0, 1u);
    double p1_check = strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P1, h1, 0u);
    double p1_bet = strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P1, h1, 1u);
    double p0_fold = strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P0, h0, 0u);
    double p0_call = strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P0, h0, 1u);
    double p1_fold = strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P1, h1, 0u);
    double p1_call = strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P1, h1, 1u);

    if (p_check > 0.0)
    {
        value += p_check * p1_check *
                 terminal_u0(fixture, TERMINAL_SHOWDOWN_10, h0, h1);
        value += p_check * p1_bet *
                 (p0_fold * terminal_u0(fixture, TERMINAL_FOLD_P0, h0, h1) +
                  p0_call * terminal_u0(fixture, TERMINAL_SHOWDOWN_20, h0, h1));
    }
    if (p_bet > 0.0)
        value += p_bet *
                 (p1_fold * terminal_u0(fixture, TERMINAL_FOLD_P1, h0, h1) +
                  p1_call * terminal_u0(fixture, TERMINAL_SHOWDOWN_20, h0, h1));
    return value;
}

/* P1 utility under the policy, measured independently from P0's. */
static double policy_u1(const fixture_t *fixture, size_t h0, size_t h1)
{
    double value = 0.0;
    double p_check = strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P0, h0, 0u);
    double p_bet = strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P0, h0, 1u);
    double p1_check = strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P1, h1, 0u);
    double p1_bet = strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P1, h1, 1u);
    double p0_fold = strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P0, h0, 0u);
    double p0_call = strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P0, h0, 1u);
    double p1_fold = strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P1, h1, 0u);
    double p1_call = strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P1, h1, 1u);

    if (p_check > 0.0)
    {
        value += p_check * p1_check *
                 (-terminal_u0(fixture, TERMINAL_SHOWDOWN_10, h0, h1));
        value += p_check * p1_bet *
                 (p0_fold * (-terminal_u0(fixture, TERMINAL_FOLD_P0, h0, h1)) +
                  p0_call *
                      (-terminal_u0(fixture, TERMINAL_SHOWDOWN_20, h0, h1)));
    }
    if (p_bet > 0.0)
        value += p_bet *
                 (p1_fold * (-terminal_u0(fixture, TERMINAL_FOLD_P1, h0, h1)) +
                  p1_call *
                      (-terminal_u0(fixture, TERMINAL_SHOWDOWN_20, h0, h1)));
    return value;
}

/* P0 best response: per-hand choice at its two information sets. */
static double best_response_u0(const fixture_t *fixture, size_t h0,
                               int open_action, int facing_action)
{
    double value = 0.0;
    size_t h1;

    for (h1 = 0u; h1 < fixture->count[1]; ++h1)
    {
        double weight;
        if (!pair_legal(fixture, h0, h1))
            continue;
        weight = fixture->combos[1][h1].weight;
        if (open_action == 0)
        {
            double p1_check = strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P1, h1, 0u);
            double p1_bet = strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P1, h1, 1u);
            double after_bet =
                facing_action == 0
                    ? terminal_u0(fixture, TERMINAL_FOLD_P0, h0, h1)
                    : terminal_u0(fixture, TERMINAL_SHOWDOWN_20, h0, h1);
            value += weight * (p1_check *
                                   terminal_u0(fixture, TERMINAL_SHOWDOWN_10, h0,
                                               h1) +
                               p1_bet * after_bet);
        }
        else
        {
            double p1_fold = strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P1, h1, 0u);
            double p1_call = strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P1, h1, 1u);
            value += weight * (p1_fold *
                                   terminal_u0(fixture, TERMINAL_FOLD_P1, h0, h1) +
                               p1_call *
                                   terminal_u0(fixture, TERMINAL_SHOWDOWN_20, h0,
                                               h1));
        }
    }
    return value;
}

/* P1 best response: per-hand choice at its two information sets. */
static double best_response_u1(const fixture_t *fixture, size_t h1,
                               int open_action, int facing_action)
{
    double value = 0.0;
    size_t h0;

    for (h0 = 0u; h0 < fixture->count[0]; ++h0)
    {
        double weight;
        if (!pair_legal(fixture, h0, h1))
            continue;
        weight = fixture->combos[0][h0].weight;
        {
            double p0_check = strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P0, h0, 0u);
            double p0_bet = strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P0, h0, 1u);
            double p0_fold = strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P0, h0, 0u);
            double p0_call = strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P0, h0, 1u);
            /* P1's first decision follows a check; its second follows P0's
             * bet.  The two branches are disjoint in the tree. */
            double after_check =
                open_action == 0
                    ? -terminal_u0(fixture, TERMINAL_SHOWDOWN_10, h0, h1)
                    : p0_fold *
                              (-terminal_u0(fixture, TERMINAL_FOLD_P0, h0, h1)) +
                          p0_call * (-terminal_u0(fixture, TERMINAL_SHOWDOWN_20,
                                                  h0, h1));
            double after_bet =
                facing_action == 0
                    ? -terminal_u0(fixture, TERMINAL_FOLD_P1, h0, h1)
                    : -terminal_u0(fixture, TERMINAL_SHOWDOWN_20, h0, h1);
            value += weight * (p0_check * after_check + p0_bet * after_bet);
        }
    }
    return value;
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

static oracle_t oracle_measure(const fixture_t *fixture)
{
    oracle_t oracle;
    size_t h0;
    size_t h1;

    memset(&oracle, 0, sizeof(oracle));
    oracle.joint_mass = joint_mass(fixture);
    if (!(oracle.joint_mass > 0.0))
        return oracle;
    for (h0 = 0u; h0 < fixture->count[0]; ++h0)
        for (h1 = 0u; h1 < fixture->count[1]; ++h1)
        {
            double weight;

            if (!pair_legal(fixture, h0, h1))
                continue;
            weight = fixture->combos[0][h0].weight *
                     fixture->combos[1][h1].weight;
            oracle.policy[0] += weight * policy_u0(fixture, h0, h1);
            oracle.policy[1] += weight * policy_u1(fixture, h0, h1);
        }
    oracle.policy[0] /= oracle.joint_mass;
    oracle.policy[1] /= oracle.joint_mass;

    for (h0 = 0u; h0 < fixture->count[0]; ++h0)
    {
        double best = -INFINITY;
        int open_action;
        int facing_action;

        if (!(fixture->combos[0][h0].weight > 0.0))
            continue;
        for (open_action = 0; open_action < 2; ++open_action)
            for (facing_action = 0; facing_action < 2; ++facing_action)
            {
                double candidate =
                    best_response_u0(fixture, h0, open_action, facing_action);
                if (candidate > best)
                    best = candidate;
            }
        oracle.br[0] += fixture->combos[0][h0].weight * best;
    }
    for (h1 = 0u; h1 < fixture->count[1]; ++h1)
    {
        double best = -INFINITY;
        int open_action;
        int facing_action;

        if (!(fixture->combos[1][h1].weight > 0.0))
            continue;
        for (open_action = 0; open_action < 2; ++open_action)
            for (facing_action = 0; facing_action < 2; ++facing_action)
            {
                double candidate =
                    best_response_u1(fixture, h1, open_action, facing_action);
                if (candidate > best)
                    best = candidate;
            }
        oracle.br[1] += fixture->combos[1][h1].weight * best;
    }
    oracle.br[0] /= oracle.joint_mass;
    oracle.br[1] /= oracle.joint_mass;
    oracle.gap[0] = oracle.br[0] - oracle.policy[0];
    oracle.gap[1] = oracle.br[1] - oracle.policy[1];
    oracle.nashconv = oracle.gap[0] + oracle.gap[1];
    oracle.exploitability = oracle.nashconv * 0.5;
    return oracle;
}

static void check_against_oracle(const char *label, const fixture_t *fixture,
                                 const pe_plo4_cert_result_t *result)
{
    oracle_t oracle = oracle_measure(fixture);
    char message[256];

    snprintf(message, sizeof(message), "%s: policy value P0", label);
    CHECK(fabs(result->policy_value[0] - oracle.policy[0]) <= 1e-9, message);
    snprintf(message, sizeof(message), "%s: policy value P1", label);
    CHECK(fabs(result->policy_value[1] - oracle.policy[1]) <= 1e-9, message);
    snprintf(message, sizeof(message), "%s: BR value P0", label);
    CHECK(fabs(result->br_value[0] - oracle.br[0]) <= 1e-9, message);
    snprintf(message, sizeof(message), "%s: BR value P1", label);
    CHECK(fabs(result->br_value[1] - oracle.br[1]) <= 1e-9, message);
    snprintf(message, sizeof(message), "%s: gap P0", label);
    CHECK(fabs(result->br_gap[0] - oracle.gap[0]) <= 1e-9, message);
    snprintf(message, sizeof(message), "%s: gap P1", label);
    CHECK(fabs(result->br_gap[1] - oracle.gap[1]) <= 1e-9, message);
    snprintf(message, sizeof(message), "%s: NashConv", label);
    CHECK(fabs(result->nashconv - oracle.nashconv) <= 1e-9, message);
    snprintf(message, sizeof(message), "%s: exploitability", label);
    CHECK(fabs(result->exploitability - oracle.exploitability) <= 1e-9,
          message);
    snprintf(message, sizeof(message), "%s: joint mass", label);
    CHECK(fabs(result->joint_mass - oracle.joint_mass) <= 1e-12, message);
    snprintf(message, sizeof(message), "%s: zero-sum policy values", label);
    CHECK(fabs(result->policy_value[0] + result->policy_value[1]) <= 1e-9,
          message);
        /* Best responses are separate maxima against the same policy, so their
     * values are not opposite; each one must at least match the policy. */
    snprintf(message, sizeof(message), "%s: BR P0 dominates the policy", label);
    CHECK(result->br_value[0] >= result->policy_value[0] - 1e-9, message);
    snprintf(message, sizeof(message), "%s: BR P1 dominates the policy", label);
    CHECK(result->br_value[1] >= result->policy_value[1] - 1e-9, message);
    snprintf(message, sizeof(message), "%s: NashConv is non-negative", label);
    CHECK(result->nashconv >= -1e-9, message);
}

static void test_weighted_fixture(void)
{
    fixture_t fixture;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_plo4_cert_result_t result;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();

    if (setup_fixture(&fixture, 1) != 0)
    {
        CHECK(0, "fixture strength evaluation");
        return;
    }
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &result) == PE_SOLVER_OK,
          "weighted fixture evaluation");
    CHECK(result.verdict == PE_PLO4_CERT_VERDICT_CERTIFIED,
          "weighted fixture must be certified");
    CHECK(result.reason == PE_PLO4_CERT_REASON_NONE, "certified reason");
    CHECK(result.converged == 1, "both best responses must converge");
    CHECK(strcmp(result.mode, "exact") == 0, "certified mode is exact");
    CHECK(strcmp(result.guarantee, "nash") == 0, "certified guarantee is nash");
    CHECK(result.showdown_path == PE_SHOWDOWN_PATH_PAIRWISE,
          "two four-card combos take the pairwise path");
    CHECK(result.combo_count == 2u, "combo width");
    CHECK(result.live_combos[0] == 2u && result.live_combos[1] == 2u,
          "live combos");
    CHECK(fabs(result.pot_reference - fixture.pot) <= 1e-12, "pot reference");
    CHECK(fabs(result.exploitability_mbb_per_game -
               result.exploitability / fixture.big_blind * 1000.0) <= 1e-9,
          "mbb conversion");
    CHECK(fabs(result.exploitability_pct_of_pot -
               result.exploitability / fixture.pot * 100.0) <= 1e-9,
          "percent-of-pot conversion");
    check_against_oracle("weighted", &fixture, &result);
}

/* Independent Phase A turn oracle: enumerate candidate rivers, remove rivers
 * held by either private hand, then normalize each legal pair by its 40-card
 * conditional chance space. */
static void test_turn_matches_phase_a_chance_fixture(void)
{
    fixture_t fixture;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_plo4_cert_result_t result;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();
    double weighted_utility = 0.0;
    double weighted_deal_mass = 0.0;
    double pair_mass = 0.0;
    size_t h0;
    size_t h1;
    size_t candidates = 0u;
    int river;

    if (setup_fixture(&fixture, 1) != 0)
    {
        CHECK(0, "turn fixture strength evaluation");
        return;
    }
    fixture.board &= ~card(MODERN_RANK_Q, MODERN_SUIT_CLUBS);
    build_spec(&fixture, &spec, ranges, all_check_strategy);

    for (river = 0; river < MODERN_DECK_SIZE; ++river)
    {
        mask_t river_bit = mask_set(MASK_EMPTY, river);
        if ((fixture.board & river_bit) == 0u)
            candidates++;
    }
    CHECK(candidates == 48u, "turn oracle has 48 candidate rivers");

    for (h0 = 0u; h0 < fixture.count[0]; ++h0)
        for (h1 = 0u; h1 < fixture.count[1]; ++h1)
        {
            double pair_weight;
            size_t legal_rivers = 0u;

            if (!pair_legal(&fixture, h0, h1))
                continue;
            pair_weight = fixture.combos[0][h0].weight *
                          fixture.combos[1][h1].weight;
            pair_mass += pair_weight;
            for (river = 0; river < MODERN_DECK_SIZE; ++river)
            {
                mask_t river_bit = mask_set(MASK_EMPTY, river);
                HandVal p0 = HandVal_NOTHING;
                HandVal p1 = HandVal_NOTHING;
                double utility;

                if ((fixture.board & river_bit) != 0u ||
                    (fixture.combos[0][h0].cards & river_bit) != 0u ||
                    (fixture.combos[1][h1].cards & river_bit) != 0u)
                    continue;
                {
                    StdDeck_CardMask river_board =
                        to_std_mask(fixture.board | river_bit);
                    if (StdDeck_OmahaHi_EVAL(
                            to_std_mask(fixture.combos[0][h0].cards),
                            river_board, &p0) != 0 ||
                        StdDeck_OmahaHi_EVAL(
                            to_std_mask(fixture.combos[1][h1].cards),
                            river_board, &p1) != 0)
                    {
                        CHECK(0, "turn oracle evaluates every legal river");
                        return;
                    }
                }
                utility = p0 > p1 ? fixture.pot - fixture.invested[0]
                                  : p0 == p1 ? 0.0
                                             : -fixture.invested[0];
                weighted_utility += pair_weight * utility;
                weighted_deal_mass += pair_weight;
                legal_rivers++;
            }
            CHECK(legal_rivers == 40u,
                  "four private hands leave 40 rivers per pair");
        }

    CHECK(fabs(weighted_deal_mass - 40.0 * pair_mass) <= 1e-12,
          "turn chance mass reflects 40 legal rivers per pair");
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &result) == PE_SOLVER_OK,
          "turn certification evaluates the Phase A fixture");
    CHECK(result.verdict == PE_PLO4_CERT_VERDICT_CERTIFIED,
          "turn fixture is exactly certified");
    CHECK(strcmp(result.guarantee, "nash") == 0,
          "turn best response covers the enumerated chance space");
    CHECK(fabs(result.policy_value[0] -
               weighted_utility / weighted_deal_mass) <= 1e-9,
          "turn policy value matches the independent chance oracle");
    CHECK(fabs(result.policy_value[0] + result.policy_value[1]) <= 1e-9,
          "turn policy remains zero-sum");
}

static void test_padded_range(void)
{
    fixture_t fixture;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_plo4_cert_result_t result;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();

    if (setup_fixture(&fixture, 1) != 0)
    {
        CHECK(0, "padded fixture strength evaluation");
        return;
    }
    /* A one-combo range must be padded rather than rejected. */
    fixture.count[1] = 1u;
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &result) == PE_SOLVER_OK,
          "padded range evaluation");
    CHECK(result.verdict == PE_PLO4_CERT_VERDICT_CERTIFIED,
          "padded range must be certified");
    CHECK(result.combo_count == 2u, "padded combo width");
    CHECK(result.live_combos[0] == 2u && result.live_combos[1] == 1u,
          "padded live combos");
    check_against_oracle("padded", &fixture, &result);
}

static void test_uniform_and_weighted_differ(void)
{
    fixture_t fixture;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_plo4_cert_result_t weighted;
    pe_plo4_cert_result_t uniform;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();

    if (setup_fixture(&fixture, 1) != 0)
        return;
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    if (pe_plo4_cert_evaluate(&spec, &config, &weighted) != PE_SOLVER_OK)
        return;
    fixture.combos[0][1].weight = 1.0;
    fixture.combos[1][0].weight = 1.0;
    fixture.combos[1][1].weight = 1.0;
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    if (pe_plo4_cert_evaluate(&spec, &config, &uniform) != PE_SOLVER_OK)
        return;
    CHECK(fabs(weighted.policy_value[0] - uniform.policy_value[0]) > 1e-6,
          "range weights must move the policy value");
    CHECK(fabs(weighted.joint_mass - uniform.joint_mass) > 1e-6,
          "range weights must move the joint mass");
    check_against_oracle("uniform", &fixture, &uniform);
}

static void test_not_converged_label(void)
{
    fixture_t fixture;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_plo4_cert_result_t result;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();

    if (setup_fixture(&fixture, 1) != 0)
        return;
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    config.max_iterations = 1u;
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &result) == PE_SOLVER_OK,
          "one-iteration evaluation");
    CHECK(result.verdict == PE_PLO4_CERT_VERDICT_NOT_CERTIFIED,
          "one iteration cannot be certified");
    CHECK(result.reason == PE_PLO4_CERT_REASON_NOT_CONVERGED,
          "one iteration reports not_converged");
    CHECK(strcmp(result.mode, "not_certified") == 0,
          "not-converged mode");
    CHECK(strcmp(result.guarantee, "none") == 0,
          "not-converged guarantee");
    CHECK(result.converged == 0, "not-converged flag");
}

static void test_invalid_inputs(void)
{
    fixture_t fixture;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_plo4_cert_result_t result;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();

    if (setup_fixture(&fixture, 1) != 0)
        return;
    build_spec(&fixture, &spec, ranges, fixture_strategy);

    spec.board = card(MODERN_RANK_2, MODERN_SUIT_CLUBS) |
                 card(MODERN_RANK_7, MODERN_SUIT_DIAMONDS) |
                 card(MODERN_RANK_T, MODERN_SUIT_HEARTS);
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &result) ==
              PE_SOLVER_ERR_INVALID_CONFIG,
          "three-card board must be rejected");
    spec.board = fixture.board;

    fixture.combos[0][0].cards =
        card(MODERN_RANK_A, MODERN_SUIT_SPADES) |
        card(MODERN_RANK_K, MODERN_SUIT_SPADES) |
        card(MODERN_RANK_Q, MODERN_SUIT_HEARTS);
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &result) ==
              PE_SOLVER_ERR_INVALID_CONFIG,
          "three-card combo must be rejected");
    setup_fixture(&fixture, 1);
    build_spec(&fixture, &spec, ranges, fixture_strategy);

    spec.bet_size = 6.0;
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &result) ==
              PE_SOLVER_ERR_INVALID_CONFIG,
          "a bet larger than the stack must be rejected");
    spec.bet_size = fixture.bet_size;

    spec.strategy = all_fold_strategy;
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &result) ==
              PE_SOLVER_ERR_INVALID_CONFIG,
          "an unnormalised strategy must be rejected");
    spec.strategy = fixture_strategy;

    fixture.combos[0][0].weight = 0.0;
    fixture.combos[0][1].weight = 0.0;
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &result) ==
              PE_SOLVER_ERR_INVALID_CONFIG,
          "a range with no live weight must be rejected");
}

typedef struct
{
    size_t calls;
    size_t combo_count;
    int invalid;
} reach_trace_capture_t;

static int capture_training_showdown_reach(
    const pe_plo4_cert_reach_trace_t *trace, void *user)
{
    reach_trace_capture_t *capture = (reach_trace_capture_t *)user;

    if (!capture || !trace || !trace->reach || !trace->invested ||
        !trace->masks || !trace->strength || !trace->prior ||
        trace->iteration != 1u || !isfinite(trace->chance_reach) ||
        trace->chance_reach < 0.0 || !isfinite(trace->pot) ||
        trace->pot <= 0.0 ||
        trace->reach[0].n != trace->combo_count ||
        trace->reach[1].n != trace->combo_count || trace->combo_count == 0u)
    {
        if (capture)
            capture->invalid = 1;
        return -1;
    }
    capture->combo_count = trace->combo_count;
    ++capture->calls;
    return 0;
}

static void test_live_cfr_terminal_reach_observer(void)
{
    fixture_t fixture;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_solver_config_t config = pe_solver_config_default();
    pe_plo4_cert_observer_t observer = {0};
    pe_plo4_cert_solve_result_t result;
    reach_trace_capture_t capture = {0u, 0u, 0};

    if (setup_fixture(&fixture, 1) != 0)
    {
        CHECK(0, "could not build live-reach fixture");
        return;
    }
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    config.max_iterations = 1u;
    config.exploitability_interval = 1u;
    observer.on_showdown_reach = capture_training_showdown_reach;
    observer.showdown_reach_user = &capture;

    CHECK(pe_plo4_cert_solve_observed(&spec, &config, &observer, &result) ==
              PE_SOLVER_OK,
          "observed one-iteration CFR solve failed");
    CHECK(capture.calls > 0u,
          "the solver emitted no live showdown reach traces");
    CHECK(capture.combo_count == result.combo_count,
          "trace width differs from solver width");
    CHECK(!capture.invalid, "the solver emitted an invalid reach trace");
    CHECK(result.iterations == 1u,
          "the reach trace solve did not run exactly one iteration");
}

typedef struct
{
    size_t calls;
    size_t rows_by_context[PE_PLO4_CERT_INFOSET_COUNT];
    const fixture_t *fixture;
    int require_action_ev;
    int invalid;
} strategy_rows_capture_t;

static double expected_profile_action_ev(const fixture_t *fixture,
                                         uint16_t infoset, size_t combo,
                                         uint16_t action, int *available)
{
    uint8_t player = (uint8_t)(infoset >> 1);
    uint8_t opponent = (uint8_t)(1u - player);
    double numerator = 0.0;
    double denominator = 0.0;
    size_t other;

    for (other = 0u; other < fixture->count[opponent]; ++other)
    {
        size_t h0 = player == 0u ? combo : other;
        size_t h1 = player == 1u ? combo : other;
        double weight = fixture->combos[opponent][other].weight;
        double payoff = 0.0;

        if (!pair_legal(fixture, h0, h1))
            continue;
        if (infoset == PE_PLO4_CERT_INFOSET_FACING_P0)
            weight *= strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P1, h1, 1u);
        else if (infoset == PE_PLO4_CERT_INFOSET_OPEN_P1)
            weight *= strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P0, h0, 0u);
        else if (infoset == PE_PLO4_CERT_INFOSET_FACING_P1)
            weight *= strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P0, h0, 1u);
        if (!(weight > 0.0))
            continue;

        if (infoset == PE_PLO4_CERT_INFOSET_OPEN_P0)
        {
            double p1_check = strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P1,
                                            h1, 0u);
            double p1_bet = strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P1,
                                          h1, 1u);
            if (action == 0u)
                payoff = p1_check *
                             expected_terminal_u0(
                                 fixture, TERMINAL_SHOWDOWN_10, h0, h1) +
                         p1_bet *
                             (strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P0,
                                            h0, 0u) *
                                  terminal_u0(fixture, TERMINAL_FOLD_P0, h0,
                                              h1) +
                              strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P0,
                                            h0, 1u) *
                                  expected_terminal_u0(
                                      fixture, TERMINAL_SHOWDOWN_20, h0, h1));
            else
                payoff = strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P1, h1,
                                       0u) *
                             terminal_u0(fixture, TERMINAL_FOLD_P1, h0, h1) +
                         strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P1, h1,
                                       1u) *
                             expected_terminal_u0(
                                 fixture, TERMINAL_SHOWDOWN_20, h0, h1);
        }
        else if (infoset == PE_PLO4_CERT_INFOSET_FACING_P0)
            payoff = action == 0u
                         ? -fixture->invested[0]
                         : expected_terminal_u0(
                               fixture, TERMINAL_SHOWDOWN_20, h0, h1);
        else if (infoset == PE_PLO4_CERT_INFOSET_OPEN_P1)
        {
            if (action == 0u)
                payoff = -expected_terminal_u0(
                    fixture, TERMINAL_SHOWDOWN_10, h0, h1);
            else
                payoff = strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P0, h0,
                                       0u) *
                             (-terminal_u0(fixture, TERMINAL_FOLD_P0, h0,
                                           h1)) +
                         strategy_prob(PE_PLO4_CERT_INFOSET_FACING_P0, h0,
                                       1u) *
                             (-expected_terminal_u0(
                                 fixture, TERMINAL_SHOWDOWN_20, h0, h1));
        }
        else
            payoff = action == 0u
                         ? -fixture->invested[1]
                         : -expected_terminal_u0(
                               fixture, TERMINAL_SHOWDOWN_20, h0, h1);
        denominator += weight;
        numerator += weight * payoff;
    }
    *available = denominator > 0.0;
    return denominator > 0.0 ? numerator / denominator : 0.0;
}

static void set_context_hash(char hash[PE_STRATEGY_CONTEXT_HASH_BYTES],
                             unsigned id)
{
    (void)snprintf(hash, PE_STRATEGY_CONTEXT_HASH_BYTES,
                   "sha256:%064x", id);
}

static void make_profile_contexts(
    pe_strategy_context_v1_t contexts[PE_PLO4_CERT_INFOSET_COUNT],
    const fixture_t *fixture)
{
    size_t key;
    for (key = 0u; key < PE_PLO4_CERT_INFOSET_COUNT; ++key)
    {
        pe_strategy_context_v1_t *context = &contexts[key];
        memset(context, 0, sizeof(*context));
        context->version = PE_STRATEGY_CONTEXT_VERSION_1;
        context->game_id = 1u;
        context->variant_id = 4u;
        context->deck_card_count = 52u;
        context->street_id = 3u;
        context->acting_seat = (uint32_t)(key >> 1);
        context->seat_count = 2u;
        context->board_card_count = (uint32_t)mask_popcount(fixture->board);
        context->board_mask = (uint64_t)fixture->board;
        context->legal_action_count = PE_PLO4_CERT_ACTION_COUNT;
        set_context_hash(context->decision_context_hash,
                         (unsigned)(100u + key));
        set_context_hash(context->canonical_game_hash, 1u);
        set_context_hash(context->game_tree_hash, 2u);
        set_context_hash(context->frozen_policy_hash, 3u);
        set_context_hash(context->ordered_history_hash, (unsigned)(10u + key));
        set_context_hash(context->seat_state_hash, (unsigned)(20u + key));
        set_context_hash(context->pot_commitments_stacks_hash,
                         (unsigned)(30u + key));
        set_context_hash(context->rules_hash, 4u);
        set_context_hash(context->payoff_hash, 5u);
        set_context_hash(context->rake_hash, 6u);
        set_context_hash(context->antes_hash, 7u);
        set_context_hash(context->legal_actions_hash,
                         (unsigned)(40u + (key & 1u)));
        set_context_hash(context->range_provenance_hash, 8u);
        set_context_hash(context->chance_provenance_hash, 9u);
    }
}

static int capture_strategy_rows(
    const pe_plo4_cert_strategy_rows_v1_t *rows, void *user)
{
    strategy_rows_capture_t *capture = (strategy_rows_capture_t *)user;
    uint16_t action;

    if (!capture || !rows || rows->infoset_key >= PE_PLO4_CERT_INFOSET_COUNT ||
        rows->combo_count != 1u || rows->combo_offset >= 2u ||
        rows->acting_player != (uint8_t)(rows->infoset_key >> 1) ||
        rows->action_count != PE_PLO4_CERT_ACTION_COUNT ||
        !rows->combo_masks || !rows->reach_weights ||
        !rows->action_probabilities || rows->context.acting_seat !=
            rows->acting_player || !isfinite(rows->reach_weights[0]) ||
        rows->reach_weights[0] < 0.0 || rows->reach_weights[0] > 1.0)
    {
        if (capture)
            capture->invalid = 1;
        return -1;
    }
    if (rows->combo_masks[0] == 0u ||
        fabs(rows->action_probabilities[0] +
             rows->action_probabilities[1] - 1.0) > 1e-12)
    {
        capture->invalid = 1;
        return -1;
    }
    if (capture->require_action_ev &&
        (!rows->conditional_action_ev ||
         !rows->conditional_action_ev_available ||
         rows->conditional_action_ev_kind !=
             PE_PLO4_CERT_ACTION_EV_EXACT_FROZEN_CONTINUATION))
    {
        capture->invalid = 1;
        return -1;
    }
    if (!capture->require_action_ev &&
        (rows->conditional_action_ev ||
         rows->conditional_action_ev_available ||
         rows->conditional_action_ev_kind !=
             PE_PLO4_CERT_ACTION_EV_UNAVAILABLE))
    {
        capture->invalid = 1;
        return -1;
    }
    for (action = 0u; action < rows->action_count; ++action)
    {
        if (!isfinite(rows->action_probabilities[action]) ||
            rows->action_probabilities[action] < 0.0 ||
            rows->action_probabilities[action] > 1.0 ||
            fabs(rows->action_probabilities[action] -
                 strategy_prob((uint16_t)rows->infoset_key,
                               rows->combo_offset, action)) > 1e-12)
        {
            capture->invalid = 1;
            return -1;
        }
        if (capture->require_action_ev)
        {
            int expected_available = 0;
            double expected = expected_profile_action_ev(
                capture->fixture, (uint16_t)rows->infoset_key,
                rows->combo_offset, action, &expected_available);
            size_t ev_slot = (size_t)action * rows->combo_count;
            if (rows->conditional_action_ev_available[ev_slot] !=
                    (uint8_t)expected_available ||
                !isfinite(rows->conditional_action_ev[ev_slot]) ||
                (expected_available &&
                 fabs(rows->conditional_action_ev[ev_slot] - expected) >
                     1e-9))
            {
                capture->invalid = 1;
                return -1;
            }
        }
    }
    if (!capture->fixture ||
        rows->combo_masks[0] !=
            capture->fixture->combos[rows->acting_player]
                                   [rows->combo_offset].cards)
    {
        capture->invalid = 1;
        return -1;
    }
    ++capture->calls;
    ++capture->rows_by_context[rows->infoset_key];
    return 0;
}

typedef struct
{
    size_t calls;
    size_t rows_by_context[PE_PLO4_CERT_INFOSET_COUNT];
    size_t rows_with_ev;
    const fixture_t *fixture;
    FILE *fixture_out;
    int invalid;
} analysis_rows_capture_t;

static int capture_analysis_rows(
    void *user, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions,
    pe_strategy_hand_mapping_v1_t hand_mapping,
    pe_strategy_weight_kind_v1_t weight_kind,
    pe_strategy_ev_kind_v1_t ev_kind,
    const char *hand_mapping_hash, const char *weight_provenance_hash,
    const char *ev_provenance_hash,
    const char *uncertainty_provenance_hash,
    const pe_strategy_analysis_row_v1_t *rows, size_t row_count)
{
    analysis_rows_capture_t *capture = (analysis_rows_capture_t *)user;
    size_t context_key;
    int facing;
    int has_check = 0;
    int has_bet = 0;
    int has_fold = 0;
    int has_call = 0;
    size_t action;
    if (!capture || !context || !actions || !rows || row_count != 1u ||
        context->acting_seat >= 2u || actions->count != 2u ||
        hand_mapping != PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK ||
        weight_kind != PE_STRATEGY_WEIGHT_REALIZATION_REACH ||
        ev_kind != PE_STRATEGY_EV_CONDITIONAL_ACTION ||
        !hand_mapping_hash || !weight_provenance_hash || !ev_provenance_hash ||
        uncertainty_provenance_hash)
        goto invalid;
    for (action = 0u; action < actions->count; ++action)
    {
        const char *descriptor = actions->descriptors[action];
        if (strcmp(descriptor, "check") == 0) has_check = 1;
        else if (strncmp(descriptor, "bet:", 4u) == 0) has_bet = 1;
        else if (strcmp(descriptor, "fold") == 0) has_fold = 1;
        else if (strcmp(descriptor, "call") == 0) has_call = 1;
        else goto invalid;
    }
    if ((has_check && has_bet && !has_fold && !has_call) ||
        (has_fold && has_call && !has_check && !has_bet))
        facing = has_fold && has_call;
    else
        goto invalid;
    context_key = context->acting_seat * 2u + (size_t)facing;
    if (rows[0].ordinal != capture->rows_by_context[context_key] ||
        rows[0].hand_id == 0u || !rows[0].action_probabilities ||
        !isfinite(rows[0].reach_weight) || rows[0].reach_weight < 0.0 ||
        fabs(rows[0].action_probabilities[0] +
             rows[0].action_probabilities[1] - 1.0) > 1e-6)
        goto invalid;
    if (rows[0].conditional_action_ev &&
        (!isfinite(rows[0].conditional_action_ev[0]) ||
         !isfinite(rows[0].conditional_action_ev[1])))
        goto invalid;
    if (!capture->fixture)
        goto invalid;
    for (action = 0u; action < actions->count; ++action)
    {
        const int source_action =
            strcmp(actions->descriptors[action], "check") == 0 ||
                    strcmp(actions->descriptors[action], "fold") == 0
                ? 0 : 1;
        const double expected_probability = strategy_prob(
            (uint16_t)context_key, (size_t)rows[0].ordinal,
            (uint16_t)source_action);
        if (fabs(rows[0].action_probabilities[action] -
                 expected_probability) > 1e-12)
            goto invalid;
        if (rows[0].conditional_action_ev)
        {
            int expected_available = 0;
            const double expected_ev = expected_profile_action_ev(
                capture->fixture, (uint16_t)context_key,
                (size_t)rows[0].ordinal, (uint16_t)source_action,
                &expected_available);
            if (!expected_available ||
                fabs(rows[0].conditional_action_ev[action] - expected_ev) >
                    1e-9)
                goto invalid;
        }
    }
    if (rows[0].conditional_action_ev)
        ++capture->rows_with_ev;
    if (capture->fixture_out && capture->calls == 0u)
    {
        fprintf(capture->fixture_out,
                "{\"schema\":\"pe-strategy-analysis-row/v1\",\"decision_context\":{\"schema\":\"pe-strategy-context/v1\",\"decision_context_hash\":\"%s\",\"game_id\":%u,\"variant_id\":%u,\"deck_card_count\":%u,\"street_id\":%u,\"acting_seat\":%u,\"seat_count\":%u,\"board_card_count\":%u,\"board_mask\":\"0x%016llx\",\"legal_action_count\":%u,\"hashes\":{\"canonical_game\":\"%s\",\"game_tree\":\"%s\",\"frozen_policy\":\"%s\",\"ordered_history\":\"%s\",\"seat_state\":\"%s\",\"pot_commitments_stacks\":\"%s\",\"rules\":\"%s\",\"payoff\":\"%s\",\"rake\":\"%s\",\"antes\":\"%s\",\"legal_actions\":\"%s\",\"range_provenance\":\"%s\",\"chance_provenance\":\"%s\"}},",
                context->decision_context_hash, context->game_id,
                context->variant_id, context->deck_card_count,
                context->street_id, context->acting_seat, context->seat_count,
                context->board_card_count,
                (unsigned long long)context->board_mask,
                context->legal_action_count, context->canonical_game_hash,
                context->game_tree_hash, context->frozen_policy_hash,
                context->ordered_history_hash, context->seat_state_hash,
                context->pot_commitments_stacks_hash, context->rules_hash,
                context->payoff_hash, context->rake_hash, context->antes_hash,
                context->legal_actions_hash, context->range_provenance_hash,
                context->chance_provenance_hash);
        fprintf(capture->fixture_out,
                "\"context_identity_status\":\"complete_references_unverified\",\"source_sha256\":\"%s\",\"hand_mapping_sha256\":\"%s\",\"weight_provenance_sha256\":\"%s\",\"ordinal\":%llu,\"hand_mapping\":\"concrete_mask\",\"hand_card_count\":4,\"hand_id\":\"0x%016llx\",\"weight_kind\":\"realization_reach\",\"weight_semantics_status\":\"caller_declared_unverified\",\"reach_weight\":%.17g,\"conditional_action_ev_available\":true,\"conditional_action_ev_status\":\"bound_to_solution_context_and_actions\",\"conditional_action_ev_provenance_sha256\":\"%s\",\"conditional_action_ev_units\":\"chips\",\"ev_source_digest_verified\":false,\"action_probabilities\":[",
                context->frozen_policy_hash, hand_mapping_hash,
                weight_provenance_hash, (unsigned long long)rows[0].ordinal,
                (unsigned long long)rows[0].hand_id, rows[0].reach_weight,
                ev_provenance_hash);
        for (action = 0u; action < actions->count; ++action)
        {
            if (action)
                fputc(',', capture->fixture_out);
            fprintf(capture->fixture_out,
                    "{\"action\":\"%s\",\"probability\":%.17g,\"conditional_action_ev\":%.17g}",
                    actions->descriptors[action],
                    rows[0].action_probabilities[action],
                    rows[0].conditional_action_ev[action]);
        }
        fputs("]}\n", capture->fixture_out);
        fflush(capture->fixture_out);
        if (ferror(capture->fixture_out))
            capture->invalid = 1;
    }
    ++capture->calls;
    ++capture->rows_by_context[context_key];
    return 0;

invalid:
    if (capture)
        capture->invalid = 1;
    return -1;
}

static void test_profile_strategy_row_export(void)
{
    fixture_t fixture;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_omaha_combo_t zero_prefix_combos[FIXTURE_MAX_COMBOS];
    pe_plo4_cert_result_t result;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();
    pe_strategy_context_v1_t contexts[PE_PLO4_CERT_INFOSET_COUNT];
    strategy_rows_capture_t capture = {0};
    pe_plo4_cert_strategy_rows_options_v1_t options = {0};
    pe_plo4_strategy_analysis_adapter_v1_t analysis_adapter;
    pe_plo4_strategy_analysis_options_v1_t analysis_options = {0};
    analysis_rows_capture_t analysis_capture = {0};
    const char *fixture_output_path =
        getenv("PE_PLO4_FIXTURE_OUTPUT_PATH");
    char mapping_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char weight_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char ev_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    size_t key;

    if (setup_fixture(&fixture, 1) != 0)
    {
        CHECK(0, "could not build profile row fixture");
        return;
    }
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    make_profile_contexts(contexts, &fixture);
    capture.fixture = &fixture;
    options.max_batch_combos = 1u;
    options.max_policy_bytes = 4u * PE_PLO4_CERT_ACTION_COUNT *
                               2u * sizeof(double);
    options.contexts = contexts;
    options.on_rows = capture_strategy_rows;
    options.user = &capture;

    CHECK(pe_plo4_cert_evaluate_profile_rows_v1(
              &spec, &config, &options, &result) == PE_SOLVER_OK,
          "profile row export failed for complete compatible contexts");
    CHECK(result.verdict == PE_PLO4_CERT_VERDICT_CERTIFIED,
          "profile rows and certificate should share the evaluated snapshot");
    CHECK(capture.calls == 8u,
          "two combo batches should be emitted for each of four contexts");
    for (key = 0u; key < PE_PLO4_CERT_INFOSET_COUNT; ++key)
        CHECK(capture.rows_by_context[key] == 2u,
              "profile row export omitted a context combo");
    CHECK(!capture.invalid,
          "profile row callback received malformed combo or policy data");
    check_against_oracle("profile row snapshot", &fixture, &result);

    /* A declared range remains ordered; a zero-weight prefix must not hide
       the positive-weight combo that follows it from the exported rows. */
    memcpy(zero_prefix_combos, fixture.combos[0],
           fixture.count[0] * sizeof(*zero_prefix_combos));
    zero_prefix_combos[0].weight = 0.0;
    zero_prefix_combos[1].weight = 1.0;
    ranges[0].combos = zero_prefix_combos;
    memset(&capture, 0, sizeof(capture));
    capture.fixture = &fixture;
    CHECK(pe_plo4_cert_evaluate_profile_rows_v1(
              &spec, &config, &options, &result) == PE_SOLVER_OK,
          "profile row export failed with a zero-weight prefix");
    CHECK(capture.calls == 8u,
          "zero-weight prefixes must not truncate declared combo rows");
    for (key = 0u; key < PE_PLO4_CERT_INFOSET_COUNT; ++key)
        CHECK(capture.rows_by_context[key] == 2u,
              "profile row export omitted a combo after a zero-weight prefix");
    CHECK(!capture.invalid,
          "zero-weight prefix export received malformed combo or policy data");

    ranges[0].combos = fixture.combos[0];
    memset(&capture, 0, sizeof(capture));
    capture.fixture = &fixture;
    capture.require_action_ev = 1;
    options.max_action_ev_bytes = 1u;
    CHECK(pe_plo4_cert_evaluate_profile_rows_v1(
              &spec, &config, &options, &result) ==
              PE_SOLVER_ERR_INVALID_CONFIG,
          "an insufficient action-EV memory budget was not rejected");
    CHECK(capture.calls == 0u,
          "budget rejection emitted a partial strategy profile");

    options.max_action_ev_bytes = 256u;
    CHECK(pe_plo4_cert_evaluate_profile_rows_v1(
              &spec, &config, &options, &result) == PE_SOLVER_OK,
          "profile row export failed with exact action EVs enabled");
    CHECK(capture.calls == 8u && !capture.invalid,
          "conditional action EV rows differ from independent pairwise oracle");

    set_context_hash(mapping_hash, 71u);
    set_context_hash(weight_hash, 72u);
    set_context_hash(ev_hash, 73u);
    analysis_options.version = PE_PLO4_STRATEGY_ANALYSIS_VERSION_1;
    analysis_options.contexts = contexts;
    analysis_options.hand_mapping_hash = mapping_hash;
    analysis_options.weight_provenance_hash = weight_hash;
    analysis_options.ev_kind = PE_STRATEGY_EV_CONDITIONAL_ACTION;
    analysis_options.ev_provenance_hash = ev_hash;
    analysis_options.max_batch_rows = 1u;
    analysis_options.consume = capture_analysis_rows;
    analysis_options.user = &analysis_capture;
    analysis_capture.fixture = &fixture;
    if (fixture_output_path)
    {
        analysis_capture.fixture_out = fopen(fixture_output_path, "w");
        CHECK(analysis_capture.fixture_out != NULL,
              "could not open native PLO4 fixture output");
    }
    CHECK(pe_plo4_strategy_analysis_init_v1(&analysis_adapter,
                                               &analysis_options) == 0,
          "PLO4 analysis bridge rejected complete context/provenance input");
    options.on_rows = pe_plo4_strategy_analysis_on_rows_v1;
    options.user = &analysis_adapter;
    CHECK(pe_plo4_cert_evaluate_profile_rows_v1(
              &spec, &config, &options, &result) == PE_SOLVER_OK,
          "PLO4 profile rows did not stream through the analysis bridge");
    CHECK(analysis_capture.calls == 8u && !analysis_capture.invalid,
          "analysis bridge changed row identities, actions, reaches, or EVs");
    CHECK(analysis_capture.rows_with_ev > 0u,
          "analysis bridge discarded every complete conditional EV row");
    if (analysis_capture.fixture_out)
    {
        CHECK(fclose(analysis_capture.fixture_out) == 0,
              "could not close native PLO4 fixture output");
        analysis_capture.fixture_out = NULL;
    }
    for (key = 0u; key < PE_PLO4_CERT_INFOSET_COUNT; ++key)
        CHECK(analysis_capture.rows_by_context[key] == 2u,
              "analysis bridge omitted a concrete combo from a context");
    options.on_rows = capture_strategy_rows;
    options.user = &capture;

    fixture.board &= ~card(MODERN_RANK_Q, MODERN_SUIT_CLUBS);
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    make_profile_contexts(contexts, &fixture);
    memset(&capture, 0, sizeof(capture));
    capture.fixture = &fixture;
    capture.require_action_ev = 1;
    CHECK(pe_plo4_cert_evaluate_profile_rows_v1(
              &spec, &config, &options, &result) == PE_SOLVER_OK,
          "turn profile export failed with exact action EVs enabled");
    CHECK(capture.calls == 8u && !capture.invalid,
          "turn conditional action EVs differ from independent runout oracle");

    contexts[3].frozen_policy_hash[8] =
        contexts[3].frozen_policy_hash[8] == 'a' ? 'b' : 'a';
    memset(&capture, 0, sizeof(capture));
    capture.fixture = &fixture;
    CHECK(pe_plo4_cert_evaluate_profile_rows_v1(
              &spec, &config, &options, &result) ==
              PE_SOLVER_ERR_INVALID_CONFIG,
          "profile export must reject contexts with a different policy hash");
    CHECK(capture.calls == 0u,
          "invalid context metadata must be rejected before row callbacks");
}

typedef struct
{
    pe_strategy_context_v1_t contexts[PE_PLO4_CERT_INFOSET_COUNT];
    pe_strategy_action_vocabulary_t actions[PE_PLO4_CERT_INFOSET_COUNT];
    pe_strategy_analysis_row_v1_t rows[PE_PLO4_CERT_INFOSET_COUNT]
                                      [FIXTURE_MAX_COMBOS];
    double probabilities[PE_PLO4_CERT_INFOSET_COUNT]
                        [FIXTURE_MAX_COMBOS][PE_PLO4_CERT_ACTION_COUNT];
    double action_ev[PE_PLO4_CERT_INFOSET_COUNT]
                    [FIXTURE_MAX_COMBOS][PE_PLO4_CERT_ACTION_COUNT];
    size_t row_count[PE_PLO4_CERT_INFOSET_COUNT];
    int invalid;
} retained_profile_capture_t;

typedef struct
{
    const retained_profile_capture_t *profile;
    size_t context_key;
} retained_profile_source_view_t;

static int capture_retained_profile_rows(
    void *user, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions,
    pe_strategy_hand_mapping_v1_t hand_mapping,
    pe_strategy_weight_kind_v1_t weight_kind,
    pe_strategy_ev_kind_v1_t ev_kind,
    const char *hand_mapping_hash, const char *weight_provenance_hash,
    const char *ev_provenance_hash,
    const char *uncertainty_provenance_hash,
    const pe_strategy_analysis_row_v1_t *rows, size_t row_count)
{
    retained_profile_capture_t *capture = user;
    size_t key;
    size_t index;
    int facing = 0;
    int passive_action = 0;
    int aggressive_action = 0;

    if (!capture || !context || !actions || !rows || row_count == 0u ||
        actions->count != PE_PLO4_CERT_ACTION_COUNT ||
        hand_mapping != PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK ||
        weight_kind != PE_STRATEGY_WEIGHT_REALIZATION_REACH ||
        ev_kind != PE_STRATEGY_EV_CONDITIONAL_ACTION ||
        !hand_mapping_hash || !weight_provenance_hash || !ev_provenance_hash ||
        uncertainty_provenance_hash)
        goto invalid;

    for (index = 0u; index < actions->count; ++index)
    {
        const char *descriptor = actions->descriptors[index];
        if (strcmp(descriptor, "check") == 0 ||
            strcmp(descriptor, "fold") == 0)
            passive_action = 1;
        else if (strncmp(descriptor, "bet:", 4u) == 0 ||
                 strcmp(descriptor, "call") == 0)
            aggressive_action = 1;
        else
            goto invalid;
        if (strcmp(descriptor, "fold") == 0 ||
            strcmp(descriptor, "call") == 0)
            facing = 1;
    }
    if (!passive_action || !aggressive_action)
        goto invalid;
    key = (size_t)context->acting_seat * 2u + (size_t)facing;
    if (key >= PE_PLO4_CERT_INFOSET_COUNT ||
        context->acting_seat != key / 2u ||
        context->legal_action_count != actions->count ||
        row_count > FIXTURE_MAX_COMBOS - capture->row_count[key])
        goto invalid;

    if (capture->row_count[key] == 0u)
    {
        capture->contexts[key] = *context;
        capture->actions[key] = *actions;
    }
    else if (pe_strategy_context_v1_compare(
                 &capture->contexts[key], context, NULL) !=
                 PE_STRATEGY_CONTEXT_EXACT_MATCH ||
             capture->actions[key].count != actions->count)
        goto invalid;
    else
        for (index = 0u; index < actions->count; ++index)
            if (strcmp(capture->actions[key].descriptors[index],
                       actions->descriptors[index]) != 0 ||
                capture->actions[key].source_to_canonical[index] !=
                    actions->source_to_canonical[index])
                goto invalid;

    for (index = 0u; index < row_count; ++index)
    {
        size_t ordinal = capture->row_count[key] + index;
        pe_strategy_analysis_row_v1_t *stored = &capture->rows[key][ordinal];
        if (rows[index].ordinal != ordinal || rows[index].hand_id == 0u ||
            !rows[index].action_probabilities ||
            !rows[index].conditional_action_ev ||
            !isfinite(rows[index].reach_weight) ||
            rows[index].reach_weight < 0.0)
            goto invalid;
        *stored = rows[index];
        memcpy(capture->probabilities[key][ordinal],
               rows[index].action_probabilities,
               sizeof(capture->probabilities[key][ordinal]));
        memcpy(capture->action_ev[key][ordinal],
               rows[index].conditional_action_ev,
               sizeof(capture->action_ev[key][ordinal]));
        stored->action_probabilities = capture->probabilities[key][ordinal];
        stored->conditional_action_ev = capture->action_ev[key][ordinal];
        stored->action_ev_standard_error = NULL;
    }
    capture->row_count[key] += row_count;
    return 0;

invalid:
    if (capture)
        capture->invalid = 1;
    return -1;
}

static int read_retained_profile_context(
    void *user, uint64_t offset, pe_strategy_analysis_row_v1_t *rows,
    size_t capacity, size_t *out_count)
{
    retained_profile_source_view_t *view = user;
    const retained_profile_capture_t *profile;
    size_t count;

    if (!view || !view->profile || !rows || !out_count || capacity == 0u ||
        view->context_key >= PE_PLO4_CERT_INFOSET_COUNT)
        return -1;
    profile = view->profile;
    if (offset >= profile->row_count[view->context_key])
        return -1;
    count = profile->row_count[view->context_key] - (size_t)offset;
    if (count > capacity)
        count = capacity;
    memcpy(rows, &profile->rows[view->context_key][offset],
           count * sizeof(*rows));
    *out_count = count;
    return 0;
}

static int retained_profile_select_policy(
    int aggressive, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions, uint64_t hand_id,
    double out_action_probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS])
{
    uint32_t selected = UINT32_MAX;
    uint32_t action;
    (void)context;
    (void)hand_id;

    if (!actions || !out_action_probabilities || actions->count != 2u)
        return -1;
    for (action = 0u; action < actions->count; ++action)
    {
        const char *descriptor = actions->descriptors[action];
        const int is_aggressive = strncmp(descriptor, "bet:", 4u) == 0 ||
                                  strcmp(descriptor, "call") == 0;
        const int is_passive = strcmp(descriptor, "check") == 0 ||
                               strcmp(descriptor, "fold") == 0;
        if ((aggressive && is_aggressive) || (!aggressive && is_passive))
            selected = action;
    }
    if (selected == UINT32_MAX)
        return -1;
    for (action = 0u; action < actions->count; ++action)
        out_action_probabilities[action] = action == selected ? 1.0 : 0.0;
    return 0;
}

static int retained_profile_passive_policy(
    void *user, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions, uint64_t hand_id,
    double out_action_probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS])
{
    (void)user;
    return retained_profile_select_policy(
        0, context, actions, hand_id,
        out_action_probabilities);
}

static int retained_profile_aggressive_policy(
    void *user, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions, uint64_t hand_id,
    double out_action_probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS])
{
    (void)user;
    return retained_profile_select_policy(
        1, context, actions, hand_id,
        out_action_probabilities);
}

static void test_retained_value_against_bounded_plo4_br(void)
{
    fixture_t fixture;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_plo4_cert_result_t certificate;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();
    pe_strategy_context_v1_t contexts[PE_PLO4_CERT_INFOSET_COUNT];
    pe_plo4_cert_strategy_rows_options_v1_t profile_options = {0};
    pe_plo4_strategy_analysis_options_v1_t bridge_options = {0};
    pe_plo4_strategy_analysis_adapter_v1_t bridge;
    retained_profile_capture_t profile = {0};
    pe_strategy_analysis_source_v1_t source = {0};
    pe_strategy_retained_value_stream_options_v1_t retained_options = {0};
    pe_strategy_retained_value_v1_t retained[PE_PLO4_CERT_INFOSET_COUNT];
    retained_profile_source_view_t views[PE_PLO4_CERT_INFOSET_COUNT];
    char mapping_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char weight_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char ev_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    double local_gap_by_player[2] = {0.0, 0.0};
    size_t key;

    if (setup_fixture(&fixture, 1) != 0)
    {
        CHECK(0, "could not build bounded PLO4 retained-value fixture");
        return;
    }
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    make_profile_contexts(contexts, &fixture);
    set_context_hash(mapping_hash, 81u);
    set_context_hash(weight_hash, 82u);
    set_context_hash(ev_hash, 83u);

    bridge_options.version = PE_PLO4_STRATEGY_ANALYSIS_VERSION_1;
    bridge_options.contexts = contexts;
    bridge_options.hand_mapping_hash = mapping_hash;
    bridge_options.weight_provenance_hash = weight_hash;
    bridge_options.ev_kind = PE_STRATEGY_EV_CONDITIONAL_ACTION;
    bridge_options.ev_provenance_hash = ev_hash;
    bridge_options.max_batch_rows = 1u;
    bridge_options.consume = capture_retained_profile_rows;
    bridge_options.user = &profile;
    CHECK(pe_plo4_strategy_analysis_init_v1(&bridge, &bridge_options) == 0,
          "PLO4 analysis bridge rejected retained-value provenance");

    profile_options.max_batch_combos = 1u;
    profile_options.max_policy_bytes =
        4u * PE_PLO4_CERT_ACTION_COUNT * 2u * sizeof(double);
    profile_options.max_action_ev_bytes = 256u;
    profile_options.contexts = contexts;
    profile_options.on_rows = pe_plo4_strategy_analysis_on_rows_v1;
    profile_options.user = &bridge;
    CHECK(pe_plo4_cert_evaluate_profile_rows_v1(
              &spec, &config, &profile_options, &certificate) == PE_SOLVER_OK,
          "bounded PLO4 profile did not stream with exact continuation EVs");
    CHECK(certificate.verdict == PE_PLO4_CERT_VERDICT_CERTIFIED &&
              strcmp(certificate.guarantee, "nash") == 0,
          "PLO4 profile did not receive its exact two-player BR guarantee");
    CHECK(!profile.invalid,
          "analysis bridge rows failed retained-value fixture validation");
    for (key = 0u; key < PE_PLO4_CERT_INFOSET_COUNT; ++key)
        CHECK(profile.row_count[key] == fixture.count[key / 2u],
              "retained-value stream did not capture every PLO4 combo row");

    retained_options.version = PE_STRATEGY_RULES_VERSION_1;
    retained_options.scope = PE_STRATEGY_RETAINED_VALUE_DECISION_CONDITIONAL;
    retained_options.uncertainty = PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_EXACT;
    retained_options.baseline_policy = retained_profile_passive_policy;
    retained_options.candidate_policy = retained_profile_aggressive_policy;
    retained_options.denominator_tolerance = 1e-9;
    (void)snprintf(retained_options.ev_units,
                   sizeof(retained_options.ev_units), "chips");
    (void)snprintf(retained_options.weight_measure,
                   sizeof(retained_options.weight_measure),
                   "plo4_root_to_decision_reach");
    (void)snprintf(retained_options.baseline_name,
                   sizeof(retained_options.baseline_name), "check_or_fold");
    (void)snprintf(retained_options.reference_name,
                   sizeof(retained_options.reference_name), "frozen_source");
    set_context_hash(retained_options.baseline_policy_hash, 84u);
    set_context_hash(retained_options.candidate_policy_hash, 85u);

    for (key = 0u; key < PE_PLO4_CERT_INFOSET_COUNT; ++key)
    {
        int passive = 0;
        size_t action;
        views[key].profile = &profile;
        views[key].context_key = key;
        source.version = PE_STRATEGY_ANALYSIS_VERSION_1;
        source.context = &profile.contexts[key];
        source.actions = &profile.actions[key];
        source.hand_mapping = PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK;
        source.hand_card_count = 4u;
        memcpy(source.hand_mapping_hash, mapping_hash, sizeof(mapping_hash));
        source.weight_kind = PE_STRATEGY_WEIGHT_REALIZATION_REACH;
        memcpy(source.weight_provenance_hash, weight_hash, sizeof(weight_hash));
        source.ev_kind = PE_STRATEGY_EV_CONDITIONAL_ACTION;
        memcpy(source.ev_provenance_hash, ev_hash, sizeof(ev_hash));
        source.uncertainty_provenance_hash[0] = '\0';
        source.row_count = profile.row_count[key];
        source.batch_rows = 1u;
        source.read_batch = read_retained_profile_context;
        source.user_data = &views[key];

        for (action = 0u; action < source.actions->count; ++action)
            if (strcmp(source.actions->descriptors[action], "check") == 0 ||
                strcmp(source.actions->descriptors[action], "fold") == 0)
                passive = 1;
        CHECK(passive, "PLO4 action vocabulary lost check/fold baseline");
        retained_options.source = &source;
        set_context_hash(retained_options.common_support_hash,
                         (unsigned)(86u + key));
        memcpy(retained_options.reference_policy_hash,
               source.context->frozen_policy_hash,
               sizeof(retained_options.reference_policy_hash));
        CHECK(pe_strategy_retained_value_stream_v1(&retained_options,
                                                    &retained[key]) ==
                  PE_STRATEGY_RULE_OK,
              "retained-value reduction rejected exact PLO4 rows");
        CHECK(retained[key].rows_read == source.row_count &&
                  retained[key].rows_with_complete_ev == source.row_count &&
                  retained[key].rows_with_common_support == source.row_count,
              "PLO4 retained-value metrics lost complete common support");
        CHECK(retained[key].scope ==
                  PE_STRATEGY_RETAINED_VALUE_DECISION_CONDITIONAL &&
                  retained[key].local_best_action_regret >= 0.0,
              "PLO4 decision-local regret was not labeled or nonnegative");
        CHECK(fabs(retained[key].reference_value -
                   retained[key].frozen_source_value) < 1e-9,
              "source reference differs from the frozen source policy value");
        local_gap_by_player[key / 2u] +=
            retained[key].local_best_action_regret *
            retained[key].common_support_reach_weight;
    }

    CHECK(fabs(certificate.nashconv -
               (certificate.br_gap[0] + certificate.br_gap[1])) < 1e-9,
          "bounded PLO4 NashConv does not equal its exact unilateral gaps");
    CHECK(fabs(local_gap_by_player[0] - certificate.br_gap[0]) > 1e-8 ||
              fabs(local_gap_by_player[1] - certificate.br_gap[1]) > 1e-8,
          "fixture failed to distinguish frozen-continuation local regret from global BR");
}

/* Issue #630: differential tests of the PLO4 adapter's aggregate compatible
 * mass against an oracle that enumerates legal pairs by hand. */
#define PLO4_DIFF_ABS_TOL 1e-9
#define PLO4_DIFF_REL_TOL 1e-9

static double g_worst_abs;
static double g_worst_rel;
static int g_fixed_fixtures;
static int g_seeded_fixtures;

static void record_oracle_error(const char *label, const fixture_t *fixture,
                                const pe_plo4_cert_result_t *result)
{
    oracle_t oracle = oracle_measure(fixture);
    const double actual[8] = {
        result->policy_value[0], result->policy_value[1],
        result->br_value[0], result->br_value[1],
        result->br_gap[0], result->br_gap[1],
        result->nashconv, result->exploitability
    };
    const double expected[8] = {
        oracle.policy[0], oracle.policy[1],
        oracle.br[0], oracle.br[1],
        oracle.gap[0], oracle.gap[1],
        oracle.nashconv, oracle.exploitability
    };
    size_t index;

    for (index = 0u; index < 8u; ++index)
    {
        double diff = fabs(actual[index] - expected[index]);
        double rel = diff / (1.0 + fabs(expected[index]));

        if (diff > g_worst_abs)
            g_worst_abs = diff;
        if (rel > g_worst_rel)
            g_worst_rel = rel;
        CHECKF(diff <= PLO4_DIFF_ABS_TOL,
               "%s: field %zu absolute error %.3g exceeds %.0e", label,
               index, diff, PLO4_DIFF_ABS_TOL);
        CHECKF(rel <= PLO4_DIFF_REL_TOL,
               "%s: field %zu relative error %.3g exceeds %.0e", label,
               index, rel, PLO4_DIFF_REL_TOL);
    }
}

static void test_combo_mass_fully_blocked_and_single_pair(void)
{
    fixture_t fixture;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_plo4_cert_result_t result;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();
    double naive_mass;

    /* P0[0] is blocked by every P1 combo; P0[1] has two legal pairs. */
    init_custom_fixture(&fixture);
    set_combo(&fixture, 0u, 0u, "AsKsQhJh", 1.0);
    set_combo(&fixture, 0u, 1u, "9s9h8s8h", 2.0);
    set_combo(&fixture, 1u, 0u, "AsKdQdJd", 0.5);
    set_combo(&fixture, 1u, 1u, "KsAdQdJd", 1.5);
    CHECK(fixture_recompute_strengths(&fixture) == 0,
          "fully blocked fixture strength evaluation");
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &result) == PE_SOLVER_OK,
          "fully blocked fixture evaluation");
    CHECK(result.verdict == PE_PLO4_CERT_VERDICT_CERTIFIED,
          "fully blocked fixture must stay certified");
    CHECK(isfinite(result.policy_value[0]) && isfinite(result.policy_value[1]) &&
              isfinite(result.br_value[0]) && isfinite(result.br_value[1]) &&
              isfinite(result.nashconv) && isfinite(result.joint_mass),
          "fully blocked fixture produced a non-finite output");
    CHECKF(fabs(result.joint_mass - 4.0) <= 1e-12,
           "fully blocked fixture joint mass %.17g != 4", result.joint_mass);
    check_against_oracle("fully blocked combo", &fixture, &result);
    record_oracle_error("fully blocked combo", &fixture, &result);
    naive_mass = (1.0 + 2.0) * (0.5 + 1.5);
    CHECK(fabs(result.joint_mass - naive_mass) > 1e-6,
          "wrong-blocker control did not differ from production mass");
    g_fixed_fixtures++;

    /* Only P0[1] with P1[0] is legal; P1[1] overlaps both P0 combos. */
    init_custom_fixture(&fixture);
    set_combo(&fixture, 0u, 0u, "AsKsQhJh", 1.0);
    set_combo(&fixture, 0u, 1u, "9s9h8s8h", 2.0);
    set_combo(&fixture, 1u, 0u, "AsKdQdJd", 0.5);
    set_combo(&fixture, 1u, 1u, "As9s3d4d", 1.5);
    CHECK(fixture_recompute_strengths(&fixture) == 0,
          "single-pair fixture strength evaluation");
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &result) == PE_SOLVER_OK,
          "single-pair fixture evaluation");
    CHECKF(fabs(result.joint_mass - 1.0) <= 1e-12,
           "single legal pair joint mass %.17g != 1", result.joint_mass);
    CHECK(isfinite(result.policy_value[0]) &&
              isfinite(result.policy_value[1]),
          "single-pair fixture produced a non-finite output");
    check_against_oracle("single legal pair", &fixture, &result);
    record_oracle_error("single legal pair", &fixture, &result);
    g_fixed_fixtures++;
}

static void test_combo_mass_tiny_mass_and_sparse_range(void)
{
    fixture_t fixture;
    fixture_t wrong;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_plo4_cert_result_t result;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();
    oracle_t oracle;
    oracle_t wrong_oracle;

    /* Tiny positive legal mass beside huge blocked weights. */
    init_custom_fixture(&fixture);
    set_combo(&fixture, 0u, 0u, "AsKsQhJh", 1e12);
    set_combo(&fixture, 0u, 1u, "9s9h8s8h", 1.0);
    set_combo(&fixture, 1u, 0u, "AsKdQdJd", 1e-12);
    set_combo(&fixture, 1u, 1u, "As9s3d4d", 1e12);
    CHECK(fixture_recompute_strengths(&fixture) == 0,
          "tiny-mass fixture strength evaluation");
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &result) == PE_SOLVER_OK,
          "tiny-mass fixture evaluation");
    CHECKF(result.joint_mass > 0.0 && isfinite(result.joint_mass) &&
               fabs(result.joint_mass - 1e-12) <= 1e-24,
           "tiny legal mass %.17g lost", result.joint_mass);
    CHECK(isfinite(result.policy_value[0]) &&
              isfinite(result.policy_value[1]) &&
              isfinite(result.nashconv),
          "tiny legal mass produced a non-finite output");
    check_against_oracle("tiny legal mass", &fixture, &result);
    record_oracle_error("tiny legal mass", &fixture, &result);
    g_fixed_fixtures++;

    /* Sparse asymmetric ranges: one P0 combo, four P1 entries with a blocked
     * combo, a zero-weight combo, and a zero-probability P0 bet action. */
    init_custom_fixture(&fixture);
    set_combo(&fixture, 0u, 0u, "9s9h8s8h", 2.5);
    set_combo(&fixture, 1u, 0u, "AsKsQhJh", 1.5);
    set_combo(&fixture, 1u, 1u, "3s4s5h6h", 0.5);
    set_combo(&fixture, 1u, 2u, "9sAdKdQd", 2.0);
    set_combo(&fixture, 1u, 3u, "3c4c5c6c", 0.0);
    CHECK(fixture_recompute_strengths(&fixture) == 0,
          "sparse fixture strength evaluation");
    CHECK(strategy_prob(PE_PLO4_CERT_INFOSET_OPEN_P0, 0u, 1u) == 0.0,
          "sparse fixture must have zero P0 open-bet support");
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &result) == PE_SOLVER_OK,
          "sparse fixture evaluation");
    CHECK(result.combo_count == 4u && result.live_combos[0] == 1u &&
              result.live_combos[1] == 3u,
          "sparse fixture width/live combos");
    check_against_oracle("sparse asymmetric", &fixture, &result);
    record_oracle_error("sparse asymmetric", &fixture, &result);
    g_fixed_fixtures++;

    /* Intentional wrong weight must change the independent oracle and must
     * not match production. */
    oracle = oracle_measure(&fixture);
    wrong = fixture;
    wrong.combos[1][0].weight *= 2.0;
    wrong_oracle = oracle_measure(&wrong);
    CHECK(fabs(wrong_oracle.policy[0] - oracle.policy[0]) > 1e-9,
          "wrong-weight control did not change the oracle");
    CHECK(fabs(result.policy_value[0] - wrong_oracle.policy[0]) > 1e-9,
          "wrong-weight control unexpectedly matched production");

    /* Empty legal support must fail before normalization, never turn into a
     * zero-mass policy or a spurious action. */
    init_custom_fixture(&fixture);
    set_combo(&fixture, 0u, 0u, "AsKsQhJh", 1.0);
    set_combo(&fixture, 1u, 0u, "AsKdQdJd", 1.0);
    CHECK(fixture_recompute_strengths(&fixture) == 0,
          "empty-support fixture strength evaluation");
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    memset(&result, 0, sizeof(result));
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &result) ==
              PE_SOLVER_ERR_INVALID_CONFIG,
          "empty legal support was accepted");
    CHECK(result.joint_mass == 0.0 && result.policy_value[0] == 0.0 &&
              result.policy_value[1] == 0.0,
          "empty-support failure did not leave a zero result");
}

static void compare_results(const char *label,
                            const pe_plo4_cert_result_t *left,
                            const pe_plo4_cert_result_t *right)
{
    CHECKF(fabs(left->policy_value[0] - right->policy_value[0]) <= 1e-9 &&
               fabs(left->policy_value[1] - right->policy_value[1]) <= 1e-9 &&
               fabs(left->br_value[0] - right->br_value[0]) <= 1e-9 &&
               fabs(left->br_value[1] - right->br_value[1]) <= 1e-9 &&
               fabs(left->nashconv - right->nashconv) <= 1e-9,
           "%s: values changed", label);
    CHECKF(fabs(left->joint_mass - right->joint_mass) <= 1e-12,
           "%s: joint mass changed", label);
}

static void test_combo_mass_permutation_and_suit_relabeling(void)
{
    fixture_t fixture;
    fixture_t permuted;
    fixture_t relabeled;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_plo4_cert_result_t base;
    pe_plo4_cert_result_t perm;
    pe_plo4_cert_result_t suit;
    pe_best_response_vector_config_t config =
        pe_best_response_vector_config_default();
    size_t player;
    size_t combo;

    if (setup_fixture(&fixture, 1) != 0)
    {
        CHECK(0, "base fixture for permutation test");
        return;
    }
    g_strategy_mode = 1; /* strategy independent of combo index */
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &base) == PE_SOLVER_OK,
          "base fixture evaluation for permutation test");
    check_against_oracle("permutation base", &fixture, &base);
    record_oracle_error("permutation base", &fixture, &base);
    g_fixed_fixtures++;

    permuted = fixture;
    for (player = 0u; player < 2u; ++player)
        for (combo = 0u; combo + 1u < permuted.count[player]; ++combo)
        {
            pe_omaha_combo_t tmp = permuted.combos[player][combo];
            permuted.combos[player][combo] =
                permuted.combos[player][combo + 1u];
            permuted.combos[player][combo + 1u] = tmp;
        }
    CHECK(fixture_recompute_strengths(&permuted) == 0,
          "permuted fixture strength evaluation");
    build_spec(&permuted, &spec, ranges, fixture_strategy);
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &perm) == PE_SOLVER_OK,
          "permuted fixture evaluation");
    check_against_oracle("permuted ranges", &permuted, &perm);
    record_oracle_error("permuted ranges", &permuted, &perm);
    compare_results("permuted ranges", &base, &perm);

    relabeled = fixture;
    relabeled.board = relabel_suits(fixture.board);
    for (player = 0u; player < 2u; ++player)
        for (combo = 0u; combo < relabeled.count[player]; ++combo)
            relabeled.combos[player][combo].cards =
                relabel_suits(fixture.combos[player][combo].cards);
    CHECK(fixture_recompute_strengths(&relabeled) == 0,
          "relabeled fixture strength evaluation");
    build_spec(&relabeled, &spec, ranges, fixture_strategy);
    CHECK(pe_plo4_cert_evaluate(&spec, &config, &suit) == PE_SOLVER_OK,
          "suit-relabeled fixture evaluation");
    check_against_oracle("suit relabeling", &relabeled, &suit);
    record_oracle_error("suit relabeling", &relabeled, &suit);
    compare_results("suit relabeling", &base, &suit);
    g_fixed_fixtures += 2;
    g_strategy_mode = 0;
}

static uint64_t rng_next(uint64_t *state)
{
    *state = *state * UINT64_C(6364136223846793005) +
             UINT64_C(1442695040888963407);
    return *state >> 33;
}

static void test_combo_mass_seeded_random_fixtures(void)
{
    int attempts;
    int evaluated = 0;

    for (attempts = 0; attempts < 40 && evaluated < 8; ++attempts)
    {
        fixture_t fixture;
        pe_plo4_cert_spec_t spec;
        pe_omaha_range_t ranges[2];
        pe_plo4_cert_result_t result;
        pe_best_response_vector_config_t config =
            pe_best_response_vector_config_default();
        uint64_t rng = UINT64_C(0x9e3779b97f4a7c15) ^ (uint64_t)(attempts + 1);
        int deck[MODERN_DECK_SIZE];
        int i;
        mask_t board = MASK_EMPTY;
        size_t player;
        size_t combo;
        char label[64];

        for (i = 0; i < MODERN_DECK_SIZE; ++i)
            deck[i] = i;
        for (i = 0; i < 5; ++i)
        {
            int pick = i + (int)(rng_next(&rng) % (uint64_t)(MODERN_DECK_SIZE - i));
            int tmp = deck[i];
            deck[i] = deck[pick];
            deck[pick] = tmp;
            board = mask_set(board, deck[i]);
        }
        memset(&fixture, 0, sizeof(fixture));
        fixture.board = board;
        fixture.pot = 10.0;
        fixture.invested[0] = 5.0;
        fixture.invested[1] = 5.0;
        fixture.bet_size = 5.0;
        fixture.big_blind = 2.0;
        for (player = 0u; player < 2u; ++player)
            for (combo = 0u; combo < 4u; ++combo)
            {
                mask_t hand = MASK_EMPTY;
                while (mask_popcount(hand) < 4)
                {
                    int pick = 5 + (int)(rng_next(&rng) % 47u);
                    hand = mask_set(hand, deck[pick]);
                }
                fixture.combos[player][combo].cards = hand;
                fixture.combos[player][combo].weight =
                    0.25 + 0.5 * (double)(rng_next(&rng) % 5u);
                fixture.count[player] = combo + 1u;
            }
        if (fixture_recompute_strengths(&fixture) != 0)
            continue;
        build_spec(&fixture, &spec, ranges, fixture_strategy);
        if (pe_plo4_cert_evaluate(&spec, &config, &result) != PE_SOLVER_OK)
            continue;
        {
            oracle_t oracle = oracle_measure(&fixture);
            if (!(oracle.joint_mass > 0.0))
                continue;
        }
        (void)snprintf(label, sizeof(label), "seeded fixture %d", attempts);
        check_against_oracle(label, &fixture, &result);
        record_oracle_error(label, &fixture, &result);
        CHECK(isfinite(result.joint_mass) && result.joint_mass > 0.0,
              "seeded fixture joint mass is not positive finite");
        g_seeded_fixtures++;
        ++evaluated;
    }
    CHECKF(evaluated >= 4,
           "expected at least four seeded fixtures, got %d", evaluated);
}

typedef struct
{
    double probabilities[4][2][FIXTURE_MAX_COMBOS];
    size_t width[4];
    unsigned seen;
} lock_export_t;

static int capture_locked_policy(const pe_plo4_cert_average_strategy_row_t *row,
                                 void *user)
{
    lock_export_t *out = (lock_export_t *)user;
    if (!row || !out || row->infoset_key >= 4u || row->action_count != 2u ||
        row->combo_count > FIXTURE_MAX_COMBOS || (out->seen & (1u << row->infoset_key)))
        return -1;
    out->seen |= 1u << row->infoset_key;
    out->width[row->infoset_key] = row->combo_count;
    for (size_t a = 0u; a < 2u; ++a)
        for (size_t c = 0u; c < row->combo_count; ++c)
            out->probabilities[row->infoset_key][a][c] =
                row->action_probabilities[a * row->combo_count + c];
    return 0;
}

static int exported_locked_strategy(void *user, uint16_t key, uint16_t action,
                                     pe_value_vec_t *out)
{
    const lock_export_t *rows = (const lock_export_t *)user;
    if (!rows || !out || key >= 4u || action >= 2u) return -1;
    for (size_t c = 0u; c < out->n; ++c)
        out->v[c] = c < rows->width[key] ? rows->probabilities[key][action][c] : 0.5;
    return 0;
}

static int reject_locked_export(const pe_plo4_cert_average_strategy_row_t *row,
                                void *user)
{
    (void)row;
    (void)user;
    return -1;
}

static void test_timed_frozen_export(void)
{
    fixture_t fixture;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_solver_config_t config = pe_solver_config_default();
    pe_plo4_cert_delta_solve_result_t solved;
    pe_plo4_cert_solve_timing_t timing;
    pe_plo4_cert_result_t measured;

    if (setup_fixture(&fixture, 1)) { CHECK(0, "timed fixture"); return; }
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    config.execution.precision = PE_PREC_F64;
    config.max_iterations = 12u;
    config.exploitability_interval = 12u;
    for (int delta = 0; delta <= 1; ++delta)
    {
        lock_export_t exported = {0};
        spec.strategy = fixture_strategy;
        spec.strategy_user = NULL;
        CHECK(pe_plo4_cert_solve_timed_export(&spec, &config, delta,
              capture_locked_policy, &exported, &solved, &timing) == PE_SOLVER_OK,
              "timed solve exports policy");
        CHECK(exported.seen == 15u && solved.delta_sweep_used == delta,
              "all rows exported from requested terminal path");
        spec.strategy = exported_locked_strategy;
        spec.strategy_user = &exported;
        CHECK(pe_plo4_cert_evaluate(&spec, NULL, &measured) == PE_SOLVER_OK &&
              measured.converged && fabs(solved.solve.nash_conv - measured.nashconv) < 1e-7,
              "frozen policy independently reproduces unrestricted BR");
    }
    spec.strategy = fixture_strategy;
    spec.strategy_user = NULL;
    CHECK(pe_plo4_cert_solve_timed_export(&spec, &config, 2, capture_locked_policy,
          NULL, &solved, &timing) == PE_SOLVER_ERR_INVALID_CONFIG,
          "invalid terminal path rejected");
    CHECK(pe_plo4_cert_solve_timed_export(&spec, &config, 0, reject_locked_export,
          NULL, &solved, &timing) == PE_SOLVER_ERR_EXECUTION,
          "timed export callback failure propagates");
}

static void test_native_range_lock(void)
{
    fixture_t fixture;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_solver_config_t config = pe_solver_config_default();
    pe_plo4_cert_solve_result_t solved;
    pe_plo4_cert_result_t measured;
    lock_export_t exported = {0};
    double mix[4] = {0.38, 0.0, 0.62, 1.0};
    pe_plo4_cert_range_lock_t locks[2] = {{0u, mix, 4u}, {0u, mix, 4u}};
    if (setup_fixture(&fixture, 1)) { CHECK(0, "lock fixture"); return; }
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    config.execution.precision = PE_PREC_F64;
    config.max_iterations = 30u;
    config.exploitability_interval = 30u;
    CHECK(pe_plo4_cert_solve_locked_ranges(&spec, &config, locks, 2u,
          capture_locked_policy, &exported, &solved) == PE_SOLVER_ERR_INVALID_CONFIG,
          "duplicate lock rejected");
    locks[0].probability_count = 3u;
    CHECK(pe_plo4_cert_solve_locked_ranges(&spec, &config, locks, 1u,
          capture_locked_policy, &exported, &solved) == PE_SOLVER_ERR_INVALID_CONFIG,
          "short lock rejected");
    locks[0].probability_count = 4u;
    mix[0] = NAN;
    CHECK(pe_plo4_cert_solve_locked_ranges(&spec, &config, locks, 1u,
          capture_locked_policy, &exported, &solved) == PE_SOLVER_ERR_INVALID_CONFIG,
          "nonfinite lock rejected");
    mix[0] = 0.38;
    if (pe_plo4_cert_solve_locked_ranges(&spec, &config, locks, 1u,
          capture_locked_policy, &exported, &solved) != PE_SOLVER_OK) {
        CHECK(0, "locked solve failed"); return;
    }
    CHECK(exported.seen == 15u, "all four policy rows exported");
    for (size_t a = 0u; a < 2u; ++a)
        for (size_t c = 0u; c < 2u; ++c)
            CHECK(fabs(exported.probabilities[0][a][c] - mix[2u*a+c]) < 1e-10,
                  "requested lock applied to each hand");
    spec.strategy = exported_locked_strategy;
    spec.strategy_user = &exported;
    CHECK(pe_plo4_cert_evaluate(&spec, NULL, &measured) == PE_SOLVER_OK,
          "exported policy independently measured");
    CHECK(fabs(solved.nash_conv - measured.nashconv) < 1e-7,
          "unrestricted BR agrees with exported policy");
    CHECK(pe_plo4_cert_solve_locked_ranges(&spec, &config, locks, 1u,
          reject_locked_export, NULL, &solved) == PE_SOLVER_ERR_EXECUTION,
          "callback failure aborts export");

    /* Different range widths exercise padding and a second locked actor. */
    fixture.count[1] = 1u;
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    {
        double other[2] = {1.0, 0.0};
        locks[1].infoset_key = 3u;
        locks[1].probabilities = other;
        locks[1].probability_count = 2u;
        memset(&exported, 0, sizeof(exported));
        if (pe_plo4_cert_solve_locked_ranges(&spec, &config, locks, 2u,
              capture_locked_policy, &exported, &solved) != PE_SOLVER_OK) {
            CHECK(0, "unequal range lock failed"); return;
        }
        CHECK(fabs(exported.probabilities[3][0][0] - 1.0) < 1e-10 &&
              fabs(exported.probabilities[3][1][0]) < 1e-10,
              "second actor lock preserved");
        spec.strategy = exported_locked_strategy;
        spec.strategy_user = &exported;
        CHECK(pe_plo4_cert_evaluate(&spec, NULL, &measured) == PE_SOLVER_OK &&
              fabs(solved.nash_conv - measured.nashconv) < 1e-7,
              "padded export matches unrestricted evaluation");
    }
}

static void test_native_partial_combo_lock(void)
{
    fixture_t fixture;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_solver_config_t config = pe_solver_config_default();
    pe_plo4_cert_solve_result_t solved;
    pe_plo4_cert_result_t measured;
    lock_export_t exported = {0};
    double mix[4] = {0.38, -1.0, 0.62, -1.0};
    pe_plo4_cert_range_lock_t lock = {1u, mix, 4u};
    if (setup_fixture(&fixture, 1)) { CHECK(0, "partial lock fixture"); return; }
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    config.execution.precision = PE_PREC_F64;
    config.max_iterations = config.exploitability_interval = 30u;
    CHECK(pe_plo4_cert_solve_locked_ranges(&spec, &config, &lock, 1u,
          capture_locked_policy, &exported, &solved) == PE_SOLVER_ERR_INVALID_CONFIG,
          "full range API rejects free columns");
    mix[3] = 0.0;
    CHECK(pe_plo4_cert_solve_locked_combos(&spec, &config, &lock, 1u,
          capture_locked_policy, &exported, &solved) == PE_SOLVER_ERR_INVALID_CONFIG,
          "mixed free column rejected");
    mix[3] = -1.0;
    if (pe_plo4_cert_solve_locked_combos(&spec, &config, &lock, 1u,
          capture_locked_policy, &exported, &solved) != PE_SOLVER_OK) {
        CHECK(0, "partial lock solve failed"); return;
    }
    CHECK(fabs(exported.probabilities[1][0][0] - 0.38) < 1e-10 &&
          fabs(exported.probabilities[1][1][0] - 0.62) < 1e-10,
          "selected hand remains locked");
    CHECK(exported.probabilities[1][0][1] >= 0.0 &&
          exported.probabilities[1][0][1] <= 1.0 &&
          fabs(exported.probabilities[1][0][1] + exported.probabilities[1][1][1] - 1.0) < 1e-10,
          "free hand exports a valid policy");
    spec.strategy = exported_locked_strategy;
    spec.strategy_user = &exported;
    CHECK(pe_plo4_cert_evaluate(&spec, NULL, &measured) == PE_SOLVER_OK &&
          fabs(solved.nash_conv - measured.nashconv) < 1e-7,
          "partial policy matches independent BR evaluation");
}

static void test_weighted_ecfr(void)
{
    fixture_t fixture;
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t ranges[2];
    pe_solver_config_t config = pe_solver_config_default();
    pe_plo4_cert_solve_result_t result;
    if (setup_fixture(&fixture, 0)) { CHECK(0, "ECFR fixture"); return; }
    config.algorithm.preset = PE_PRESET_ECFR;
    config.max_iterations = 2u;
    config.exploitability_interval = 1u;
    for (size_t p = 0u; p < 2u; ++p)
        for (size_t i = 0u; i < fixture.count[p]; ++i)
            fixture.combos[p][i].weight = 2.0;
    build_spec(&fixture, &spec, ranges, fixture_strategy);
    CHECK(pe_plo4_cert_solve(&spec, &config, &result) == PE_SOLVER_OK,
          "uniform scaled ECFR priors must be supported");
    fixture.combos[0][0].weight = 3.0;
    CHECK(pe_plo4_cert_solve(&spec, &config, &result) == PE_SOLVER_OK,
          "nonuniform ECFR priors must be supported");
}

int main(void)
{
    test_weighted_ecfr();
    test_timed_frozen_export();
    test_native_range_lock();
    test_native_partial_combo_lock();
    test_weighted_fixture();
    test_turn_matches_phase_a_chance_fixture();
    test_padded_range();
    test_uniform_and_weighted_differ();
    test_not_converged_label();
    test_invalid_inputs();
    test_live_cfr_terminal_reach_observer();
    test_profile_strategy_row_export();
    test_retained_value_against_bounded_plo4_br();
    test_combo_mass_fully_blocked_and_single_pair();
    test_combo_mass_tiny_mass_and_sparse_range();
    test_combo_mass_permutation_and_suit_relabeling();
    test_combo_mass_seeded_random_fixtures();
    printf("PLO4 combo_mass differential: %d fixed + %d seeded fixtures, "
           "worst abs error %.3g, worst rel error %.3g (tolerances %.0e/%.0e)\n",
           g_fixed_fixtures, g_seeded_fixtures, g_worst_abs, g_worst_rel,
           PLO4_DIFF_ABS_TOL, PLO4_DIFF_REL_TOL);
    if (failures)
        fprintf(stderr, "test_plo4_certification: %d failure(s)\n", failures);
    else
        puts("test_plo4_certification: certificate matches the oracle");
    return failures ? 1 : 0;
}
