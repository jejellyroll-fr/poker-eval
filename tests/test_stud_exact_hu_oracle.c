/* test_stud_exact_hu_oracle.c
 *
 * Issue #534: exact heads-up oracle for the Stud river adapters.
 *
 * The Stud river adapters (7-card Stud high, Stud Hi/Lo 8-or-better, Stud Hi/Lo
 * no qualifier and Razz) expose a finite heads-up game with fixed seven-card
 * hands, one bet size and one raise.  This test builds the same game
 * independently from the rules:
 *
 *   1. the reference tree owns its own hand evaluator (five-card ranking, best
 *      five of seven, A-5 low with and without the 8-or-better qualifier) and
 *      its own pot, raise and fold transitions;
 *   2. every node, action and terminal payoff of the adapter is compared with
 *      that reference, so a transition or evaluator drift fails here;
 *   3. an exact best response is computed from the reference tree for a fixed
 *      non-uniform strategy and compared with cfr_best_response_perfect_info
 *      and cfr_best_response_value_infoset;
 *   4. the averaged strategy of the production solver is measured with the
 *      same exact oracle and its NashConv is compared with the adapter's own
 *      exploitability and with the independent minimax value.
 */

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include <poker_eval/core/eval_context.h>
#include <poker_eval/core/low_qualifier.h>
#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/engine/solvers/cfr/cfr_core.h>
#include <poker_eval/engine/solvers/cfr/razz_river_adapter.h>
#include <poker_eval/engine/solvers/cfr/stud8_river_adapter.h>
#include <poker_eval/engine/solvers/cfr/stud_river_adapter.h>

#define REF_MAX_NODES 64
#define REF_MAX_ACTIONS 4
#define CFR_ITERATIONS 2000

static int g_failures;

#define CHECK(cond, ...)                                                   \
    do                                                                     \
    {                                                                      \
        if (!(cond))                                                       \
        {                                                                  \
            fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__);        \
            fprintf(stderr, __VA_ARGS__);                                  \
            fputc('\n', stderr);                                           \
            ++g_failures;                                                  \
        }                                                                  \
    } while (0)

/* ------------------------------------------------------------------------- */
/* Cards and the independent hand evaluator                                  */
/* ------------------------------------------------------------------------- */

static int card_of_pair(char rank, char suit)
{
    static const char ranks[] = "23456789TJQKA";
    static const char suits[] = "cdhs";
    const char *r = strchr(ranks, rank);
    const char *s = strchr(suits, suit);
    if (!r || !s || rank == '\0' || suit == '\0')
        return -1;
    return MODERN_MAKE_CARD((int)(r - ranks), (int)(s - suits));
}

/* Parse compact card text such as "AsKsQsJs9s3d2c". */
static mask_t mask_of(const char *text)
{
    mask_t m = MASK_EMPTY;
    size_t i;
    for (i = 0u; text[i] != '\0' && text[i + 1u] != '\0'; i += 2u)
    {
        int card = card_of_pair(text[i], text[i + 1u]);
        if (card >= 0)
            m = mask_set(m, card);
    }
    return m;
}

typedef struct
{
    int category;
    int n;
    int rank[5];
} ref_rank_t;

static int ref_cmp_int(int a, int b) { return (a > b) - (a < b); }

static int ref_rank_value(int card, int ace_low)
{
    int rank = MODERN_GET_RANK(card);
    return ace_low ? ((rank == MODERN_RANK_A) ? 1 : rank + 2) : rank + 2;
}

static void sort_desc(int *v, int n)
{
    for (int i = 0; i < n; ++i)
        for (int j = i + 1; j < n; ++j)
            if (v[j] > v[i])
            {
                int tmp = v[i];
                v[i] = v[j];
                v[j] = tmp;
            }
}

/* Five-card rank written from the rules. Lower category and lower rank are
 * better for A-5; higher is better for standard high. Ace low turns off
 * straights and flushes. A-5 low hands have the same shape as standard ranks,
 * only the direction of comparison changes. */
static ref_rank_t ref_rank5(const int cards[5], int ace_low, int with_straights)
{
    ref_rank_t out;
    int ranks[5];
    int counts[15];
    int distinct = 0;
    int flush = 1;
    int straight = 0;
    int straight_high = 0;
    int min_rank = 15, max_rank = 0;
    int quads = -1, trips = -1, pairs = 0, pair_high = -1, pair_low = -1;

    memset(counts, 0, sizeof(counts));
    for (int i = 0; i < 5; ++i)
    {
        int rank = ref_rank_value(cards[i], ace_low);
        ranks[i] = rank;
        if (MODERN_GET_SUIT(cards[i]) != MODERN_GET_SUIT(cards[0]))
            flush = 0;
        if (counts[rank]++ == 0)
            distinct++;
        if (rank < min_rank) min_rank = rank;
        if (rank > max_rank) max_rank = rank;
    }
    sort_desc(ranks, 5);
    if (with_straights && distinct == 5)
    {
        if (!ace_low && ranks[0] == 14 && ranks[1] == 5 &&
            ranks[2] == 4 && ranks[3] == 3 && ranks[4] == 2)
        {
            straight = 1;
            straight_high = 5; /* the wheel is a five-high straight */
        }
        else if (max_rank - min_rank == 4)
        {
            straight = 1;
            straight_high = ranks[0];
        }
    }
    for (int rank = 14; rank >= 1; --rank)
    {
        if (counts[rank] == 4) quads = rank;
        else if (counts[rank] == 3) trips = rank;
        else if (counts[rank] == 2)
        {
            if (pair_high < 0) pair_high = rank;
            else pair_low = rank;
            pairs++;
        }
    }

    memset(out.rank, 0, sizeof(out.rank));
    out.n = 0;
    if (with_straights && straight && flush)
    {
        out.category = 8;
        out.rank[0] = straight_high;
        out.n = 1;
    }
    else if (with_straights && flush)
    {
        out.category = 5;
        for (int i = 0; i < 5; ++i) out.rank[i] = ranks[i];
        out.n = 5;
    }
    else if (with_straights && straight)
    {
        out.category = 4;
        out.rank[0] = straight_high;
        out.n = 1;
    }
    else if (quads >= 0)
    {
        int k = 1;
        out.category = 7;
        out.rank[0] = quads;
        for (int i = 0; i < 5; ++i)
            if (ranks[i] != quads) out.rank[k++] = ranks[i];
        out.n = 2;
    }
    else if (trips >= 0 && pairs >= 1)
    {
        out.category = 6;
        out.rank[0] = trips;
        out.rank[1] = pair_high;
        out.n = 2;
    }
    else if (trips >= 0)
    {
        int k = 1;
        out.category = 3;
        out.rank[0] = trips;
        for (int i = 0; i < 5 && k < 3; ++i)
            if (ranks[i] != trips) out.rank[k++] = ranks[i];
        out.n = 3;
    }
    else if (pairs == 2)
    {
        out.category = 2;
        out.rank[0] = pair_high;
        out.rank[1] = pair_low;
        for (int i = 0; i < 5; ++i)
            if (counts[ranks[i]] == 1)
            {
                out.rank[2] = ranks[i];
                break;
            }
        out.n = 3;
    }
    else if (pairs == 1)
    {
        int k = 1;
        out.category = 1;
        out.rank[0] = pair_high;
        for (int i = 0; i < 5 && k < 4; ++i)
            if (counts[ranks[i]] == 1) out.rank[k++] = ranks[i];
        out.n = 4;
    }
    else
    {
        out.category = 0;
        for (int i = 0; i < 5; ++i) out.rank[i] = ranks[i];
        out.n = 5;
    }
    return out;
}

static int ref_rank_cmp(const ref_rank_t *a, const ref_rank_t *b)
{
    if (a->category != b->category)
        return ref_cmp_int(a->category, b->category);
    for (int i = 0; i < a->n && i < b->n; ++i)
        if (a->rank[i] != b->rank[i])
            return ref_cmp_int(a->rank[i], b->rank[i]);
    return 0;
}

/* Best five-card standard high hand among seven cards. */
static ref_rank_t ref_best_high7(mask_t seven)
{
    int cards[7], n = 0;
    ref_rank_t best;
    int found = 0;
    for (int card = 0; card < MODERN_DECK_SIZE; ++card)
        if (mask_is_set(seven, card)) cards[n++] = card;
    memset(&best, 0, sizeof(best));
    for (int a = 0; a < n; ++a)
        for (int b = a + 1; b < n; ++b)
            for (int c = b + 1; c < n; ++c)
                for (int d = c + 1; d < n; ++d)
                    for (int e = d + 1; e < n; ++e)
                    {
                        int five[5] = {cards[a], cards[b], cards[c], cards[d], cards[e]};
                        ref_rank_t value = ref_rank5(five, 0, 1);
                        if (!found || ref_rank_cmp(&value, &best) > 0)
                        {
                            best = value;
                            found = 1;
                        }
                    }
    return best;
}

/* Best A-5 low hand (minimum key) among seven cards, straights and flushes
 * ignored. */
static ref_rank_t ref_best_a5_low7(mask_t seven)
{
    int cards[7], n = 0;
    ref_rank_t best;
    int found = 0;
    for (int card = 0; card < MODERN_DECK_SIZE; ++card)
        if (mask_is_set(seven, card)) cards[n++] = card;
    memset(&best, 0, sizeof(best));
    for (int a = 0; a < n; ++a)
        for (int b = a + 1; b < n; ++b)
            for (int c = b + 1; c < n; ++c)
                for (int d = c + 1; d < n; ++d)
                    for (int e = d + 1; e < n; ++e)
                    {
                        int five[5] = {cards[a], cards[b], cards[c], cards[d], cards[e]};
                        ref_rank_t value = ref_rank5(five, 1, 0);
                        if (!found || ref_rank_cmp(&value, &best) < 0)
                        {
                            best = value;
                            found = 1;
                        }
                    }
    return best;
}

static int ref_low_qualifies(const ref_rank_t *low)
{
    return low->category == 0 && low->n == 5 && low->rank[0] <= 8;
}

typedef enum
{
    REF_STUD_HIGH = 0,
    REF_STUD8 = 1,
    REF_RAZZ = 2,
    REF_STUD_NOQUAL = 3
} ref_game_mode_t;

typedef struct
{
    mask_t p0;
    mask_t p1;
    ref_game_mode_t mode;
} ref_pair_t;

static double ref_showdown_u0(const ref_pair_t *pair, double pot)
{
    ref_rank_t hi0 = ref_best_high7(pair->p0);
    ref_rank_t hi1 = ref_best_high7(pair->p1);
    int hi_cmp = ref_rank_cmp(&hi0, &hi1);
    if (pair->mode == REF_RAZZ)
    {
        /* Razz uses A-5 low, best five of seven, with no qualifier. */
        ref_rank_t lo0 = ref_best_a5_low7(pair->p0);
        ref_rank_t lo1 = ref_best_a5_low7(pair->p1);
        int lo_cmp = ref_rank_cmp(&lo0, &lo1);
        if (lo_cmp < 0) return pot;
        if (lo_cmp > 0) return -pot;
        return 0.0;
    }
    if (pair->mode == REF_STUD_HIGH)
    {
        if (hi_cmp > 0) return pot;
        if (hi_cmp < 0) return -pot;
        return 0.0;
    }
    ref_rank_t lo0 = ref_best_a5_low7(pair->p0);
    ref_rank_t lo1 = ref_best_a5_low7(pair->p1);
    int q0 = (pair->mode == REF_STUD_NOQUAL) ? 1 : ref_low_qualifies(&lo0);
    int q1 = (pair->mode == REF_STUD_NOQUAL) ? 1 : ref_low_qualifies(&lo1);
    int low_any = q0 || q1;
    double hi_pool = low_any ? 0.5 * pot : pot;
    double lo_pool = low_any ? 0.5 * pot : 0.0;
    double share0 = 0.0, share1 = 0.0;
    if (hi_cmp > 0) share0 += hi_pool;
    else if (hi_cmp < 0) share1 += hi_pool;
    else { share0 += 0.5 * hi_pool; share1 += 0.5 * hi_pool; }
    if (low_any)
    {
        int lo_cmp = ref_rank_cmp(&lo0, &lo1);
        if (!q0 && q1) share1 += lo_pool;
        else if (q0 && !q1) share0 += lo_pool;
        else if (q0 && q1)
        {
            if (lo_cmp < 0) share0 += lo_pool;
            else if (lo_cmp > 0) share1 += lo_pool;
            else { share0 += 0.5 * lo_pool; share1 += 0.5 * lo_pool; }
        }
    }
    return share0 - share1;
}

/* ------------------------------------------------------------------------- */
/* Independent river tree                                                    */
/* ------------------------------------------------------------------------- */

typedef struct
{
    double pot;
    double to_call;
    int to_act;
    int raises_left;
    uint32_t hist;
} ref_state_t;

typedef struct
{
    int terminal;
    int player;
    int n_actions;
    int child[REF_MAX_ACTIONS];
    double u0;
    uint64_t key;
} ref_node_t;

typedef struct
{
    ref_node_t nodes[REF_MAX_NODES];
    int count;
} ref_tree_t;

static int ref_is_terminal(const ref_state_t *st, const ref_pair_t *pair, double *u0)
{
    if (st->hist & (1u << 5))
    {
        int winner = 1 - st->to_act;
        *u0 = (winner == 0) ? st->pot : -st->pot;
        return 1;
    }
    int check_check = (st->hist & 0x3u) == 0x3u;
    int bet_call = ((st->hist & (1u << 2)) && (st->hist & (1u << 4))) ||
                   ((st->hist & (1u << 3)) && (st->hist & (1u << 4)));
    if (check_check || bet_call)
    {
        *u0 = ref_showdown_u0(pair, st->pot);
        return 1;
    }
    return 0;
}

static int ref_num_actions(const ref_state_t *st)
{
    return (st->to_call > 0.0) ? ((st->raises_left > 0) ? 3 : 2) : 2;
}

static int ref_apply_action(const ref_state_t *st, int action, ref_state_t *out)
{
    ref_state_t ns = *st;
    if (ns.to_call > 0.0)
    {
        if (action == 0)
        {
            ns.pot += ns.to_call;
            ns.to_call = 0.0;
            ns.hist |= (1u << 4);
            ns.to_act = 1 - ns.to_act;
        }
        else if (action == 1)
        {
            ns.hist |= (1u << 5);
        }
        else if (action == 2 && ns.raises_left > 0)
        {
            double raise_amt = ns.pot; /* one bet size: 100% of the pot */
            ns.pot += ns.to_call + raise_amt;
            ns.to_call = raise_amt;
            ns.raises_left--;
            ns.to_act = 1 - ns.to_act;
        }
        else
            return 0;
    }
    else
    {
        if (action == 0)
        {
            ns.hist |= (1u << ns.to_act);
            ns.to_act = 1 - ns.to_act;
        }
        else if (action == 1)
        {
            ns.hist |= (1u << (2 + ns.to_act));
            double amt = ns.pot;
            ns.pot += amt;
            ns.to_act = 1 - ns.to_act;
            ns.to_call = amt;
            ns.raises_left = 1; /* raise_cap */
        }
        else
            return 0;
    }
    *out = ns;
    return 1;
}

static int ref_build_node(ref_tree_t *tree, const ref_state_t *st,
                          const ref_pair_t *pair)
{
    int index = tree->count++;
    ref_node_t *node;
    double u0 = 0.0;

    if (index >= REF_MAX_NODES)
    {
        fprintf(stderr, "reference tree overflow\n");
        return -1;
    }
    node = &tree->nodes[index];
    memset(node, 0, sizeof(*node));
    if (ref_is_terminal(st, pair, &u0))
    {
        node->terminal = 1;
        node->u0 = u0;
        return index;
    }
    node->player = st->to_act;
    node->n_actions = ref_num_actions(st);
    for (int a = 0; a < node->n_actions; ++a)
    {
        ref_state_t next;
        if (!ref_apply_action(st, a, &next))
        {
            fprintf(stderr, "reference action %d rejected\n", a);
            return -1;
        }
        node->child[a] = ref_build_node(tree, &next, pair);
        if (node->child[a] < 0)
            return -1;
    }
    return index;
}

static void ref_tree_build(ref_tree_t *tree, const ref_pair_t *pair)
{
    ref_state_t start;
    memset(tree, 0, sizeof(*tree));
    memset(&start, 0, sizeof(start));
    start.pot = 1.0;
    start.to_act = 0;
    start.raises_left = 0;
    if (ref_build_node(tree, &start, pair) < 0)
        g_failures++;
}

static double ref_minimax_p0(const ref_tree_t *tree, int node)
{
    const ref_node_t *n = &tree->nodes[node];
    if (n->terminal)
        return n->u0;
    double best = (n->player == 0) ? -1e300 : 1e300;
    for (int a = 0; a < n->n_actions; ++a)
    {
        double v = ref_minimax_p0(tree, n->child[a]);
        if (n->player == 0)
        {
            if (v > best) best = v;
        }
        else
        {
            if (v < best) best = v;
        }
    }
    return best;
}

static double ref_policy_value_p0(const ref_tree_t *tree, int node,
                                  double probs[REF_MAX_NODES][REF_MAX_ACTIONS])
{
    const ref_node_t *n = &tree->nodes[node];
    if (n->terminal)
        return n->u0;
    double value = 0.0;
    for (int a = 0; a < n->n_actions; ++a)
        value += probs[node][a] *
                 ref_policy_value_p0(tree, n->child[a], probs);
    return value;
}

/* Exact best response for `br` against the other player's fixed behavior. */
static double ref_br_value(const ref_tree_t *tree, int node, int br,
                           double probs[REF_MAX_NODES][REF_MAX_ACTIONS])
{
    const ref_node_t *n = &tree->nodes[node];
    if (n->terminal)
        return (br == 0) ? n->u0 : -n->u0;
    if (n->player == br)
    {
        double best = -1e300;
        for (int a = 0; a < n->n_actions; ++a)
        {
            double v = ref_br_value(tree, n->child[a], br, probs);
            if (v > best) best = v;
        }
        return best;
    }
    double value = 0.0;
    for (int a = 0; a < n->n_actions; ++a)
        value += probs[node][a] *
                 ref_br_value(tree, n->child[a], br, probs);
    return value;
}

/* ------------------------------------------------------------------------- */
/* Adapter verification and exact measurements                               */
/* ------------------------------------------------------------------------- */

static uint64_t adapter_key(cfr_game_t *game, uint64_t state_key)
{
    if (game->get_infoset_key_with_user)
        return game->get_infoset_key_with_user((const void *)(uintptr_t)state_key,
                                               game->infoset_user_data);
    if (game->get_infoset_key)
        return game->get_infoset_key((const void *)(uintptr_t)state_key);
    return state_key;
}

static void verify_adapter_node(cfr_game_t *game, uint64_t state_key,
                                int must_release, ref_tree_t *tree, int ref_node,
                                int *terminals)
{
    ref_node_t *rn = &tree->nodes[ref_node];
    int terminal = game->is_terminal(game, state_key, NULL) != 0;
    CHECK(terminal == rn->terminal, "terminal mismatch at reference node %d",
          ref_node);
    if (terminal)
    {
        double u0 = game->get_utility(game, state_key, 0, NULL);
        double u1 = game->get_utility(game, state_key, 1, NULL);
        CHECK(fabs(u0 - rn->u0) < 1e-12, "terminal utility p0 %.12f != %.12f",
              u0, rn->u0);
        CHECK(fabs(u0 + u1) < 1e-12, "terminal utilities do not sum to zero");
        (*terminals)++;
        if (must_release)
            game->release_state(game, state_key, NULL);
        return;
    }

    int player = game->current_player(game, state_key, NULL);
    CHECK(player == rn->player, "player mismatch at reference node %d: %d != %d",
          ref_node, player, rn->player);
    int actions[CFR_MAX_ACTIONS];
    int n = game->get_actions(game, state_key, actions, CFR_MAX_ACTIONS, NULL);
    CHECK(n == rn->n_actions, "action count mismatch at node %d: %d != %d",
          ref_node, n, rn->n_actions);
    rn->key = adapter_key(game, state_key);
    if (n > REF_MAX_ACTIONS)
        n = REF_MAX_ACTIONS;
    for (int a = 0; a < n && a < rn->n_actions; ++a)
    {
        CHECK(actions[a] == a, "action label %d expected at node %d",
              a, ref_node);
        uint64_t child = game->apply_action(game, state_key, actions[a], NULL);
        CHECK(child != 0u, "apply_action returned null at node %d action %d",
              ref_node, a);
        if (child != 0u)
            verify_adapter_node(game, child, 1, tree, rn->child[a], terminals);
    }
    if (must_release)
        game->release_state(game, state_key, NULL);
}

static void load_policy_from_storage(cfr_storage_t *storage, ref_tree_t *tree,
                                     double probs[REF_MAX_NODES][REF_MAX_ACTIONS])
{
    memset(probs, 0, sizeof(double) * REF_MAX_NODES * REF_MAX_ACTIONS);
    for (int i = 0; i < tree->count; ++i)
    {
        const ref_node_t *n = &tree->nodes[i];
        if (n->terminal)
            continue;
        cfr_storage_get_avg_strategy(storage, n->key, n->n_actions, probs[i]);
    }
}

static void check_exact_against_adapter(cfr_game_t *game, ref_tree_t *tree,
                                        const char *name)
{
    double probs[REF_MAX_NODES][REF_MAX_ACTIONS];
    double probs_value;
    double br0, br1, nashconv, returned_expl;
    cfr_storage_t *storage = cfr_storage_create();
    cfr_config_t cfg;
    CHECK(storage != NULL, "%s: storage allocation failed", name);
    if (!storage)
        return;

    /* Every decision history is its own infoset: no state collision. */
    for (int i = 0; i < tree->count; ++i)
    {
        if (tree->nodes[i].terminal)
            continue;
        for (int j = i + 1; j < tree->count; ++j)
            if (!tree->nodes[j].terminal)
                CHECK(tree->nodes[i].key != tree->nodes[j].key,
                      "%s: decision nodes %d and %d share infoset key", name, i, j);
    }

    /* Fixed non-uniform strategy: exact best-response values. */
    memset(probs, 0, sizeof(probs));
    for (int i = 0; i < tree->count; ++i)
    {
        const ref_node_t *n = &tree->nodes[i];
        if (n->terminal)
            continue;
        double sum = 0.0;
        for (int a = 0; a < n->n_actions; ++a)
        {
            probs[i][a] = 1.0 + (double)((i * 7 + a * 3) % 5);
            sum += probs[i][a];
        }
        for (int a = 0; a < n->n_actions; ++a)
            probs[i][a] /= sum;
        CHECK(cfr_storage_set_locked_strategy(storage, n->key, probs[i],
                                              n->n_actions) == 0,
              "%s: could not store the fixed policy at node %d", name, i);
    }
    br0 = ref_br_value(tree, 0, 0, probs);
    br1 = ref_br_value(tree, 0, 1, probs);
    double prod_br0 = cfr_best_response_perfect_info(game, storage, 0, NULL);
    double prod_br1 = cfr_best_response_perfect_info(game, storage, 1, NULL);
    double infoset_br0 = cfr_best_response_value_infoset(game, storage, 0, NULL);
    double infoset_br1 = cfr_best_response_value_infoset(game, storage, 1, NULL);
    CHECK(fabs(prod_br0 - br0) < 1e-9, "%s: BR0 %.12f != %.12f", name,
          prod_br0, br0);
    CHECK(fabs(prod_br1 - br1) < 1e-9, "%s: BR1 %.12f != %.12f", name,
          prod_br1, br1);
    CHECK(fabs(infoset_br0 - br0) < 1e-9, "%s: infoset BR0 %.12f != %.12f",
          name, infoset_br0, br0);
    CHECK(fabs(infoset_br1 - br1) < 1e-9, "%s: infoset BR1 %.12f != %.12f",
          name, infoset_br1, br1);
    cfr_storage_destroy(storage);

    /* Production solver average strategy against the independent oracle. */
    storage = cfr_storage_create();
    CHECK(storage != NULL, "%s: second storage allocation failed", name);
    if (!storage)
        return;
    memset(&cfg, 0, sizeof(cfg));
    cfg.max_iterations = CFR_ITERATIONS;
    cfg.enable_dcfr = 1;
    cfg.dcfr_alpha = 1.5;
    cfg.dcfr_beta = 0.0;
    cfg.dcfr_gamma = 2.0;
    returned_expl = cfr_solve(game, storage, &cfg, NULL);
    load_policy_from_storage(storage, tree, probs);
    probs_value = ref_policy_value_p0(tree, 0, probs);
    br0 = ref_br_value(tree, 0, 0, probs);
    br1 = ref_br_value(tree, 0, 1, probs);
    nashconv = br0 + br1;
    double prod_expl = cfr_exploitability_perfect_info(game, storage, NULL);
    double minimax = ref_minimax_p0(tree, 0);
    CHECK(fabs(prod_expl - nashconv) < 1e-6,
          "%s: production exploitability %.9f != oracle NashConv %.9f",
          name, prod_expl, nashconv);
    CHECK(fabs(returned_expl - nashconv) < 1e-6,
          "%s: cfr_solve exploitability %.9f != oracle NashConv %.9f",
          name, returned_expl, nashconv);
    CHECK(fabs(probs_value - minimax) < 2e-3,
          "%s: average value %.6f != minimax %.6f", name, probs_value, minimax);
    CHECK(nashconv < 2e-3, "%s: NashConv %.6f too large", name, nashconv);
    printf("%-28s minimax=%+.4f value=%+.4f NashConv=%.6f\n",
           name, minimax, probs_value, nashconv);
    cfr_storage_destroy(storage);
}

static void run_stud_case(const EvalContext *ctx, const char *p0_text,
                          const char *p1_text, ref_game_mode_t mode,
                          const char *name)
{
    ref_pair_t pair;
    ref_tree_t tree;
    cfr_game_t game;
    stud_state_t stud_state;
    s8_state_t s8_state;
    razz_state_t razz_state;
    int terminals = 0;

    pair.p0 = mask_of(p0_text);
    pair.p1 = mask_of(p1_text);
    pair.mode = mode;
    CHECK(mask_popcount(pair.p0) == 7 && mask_popcount(pair.p1) == 7,
          "%s: bad hand text", name);
    CHECK((pair.p0 & pair.p1) == MASK_EMPTY, "%s: overlapping hands", name);
    ref_tree_build(&tree, &pair);
    CHECK(tree.nodes[0].terminal == 0, "%s: empty tree", name);

    if (mode == REF_STUD_HIGH)
    {
        stud_build_game(ctx, pair.p0, pair.p1, &game, &stud_state);
        stud_state.bucket_mode = 0;
        stud_state.n_bet_sizes = 1;
        stud_state.bet_fracs[0] = 1.0;
        stud_state.raise_cap = 1;
        verify_adapter_node(&game, (uint64_t)(uintptr_t)&stud_state, 0,
                            &tree, 0, &terminals);
    }
    else if (mode == REF_STUD8 || mode == REF_STUD_NOQUAL)
    {
        if (mode == REF_STUD_NOQUAL)
            s8_build_game_qualifier(ctx, pair.p0, pair.p1, LOW_QUALIFIER_NONE,
                                    &game, &s8_state);
        else
            s8_build_game(ctx, pair.p0, pair.p1, &game, &s8_state);
        CHECK(s8_state.low_qualifier ==
                  (mode == REF_STUD_NOQUAL ? LOW_QUALIFIER_NONE : LOW_QUALIFIER_8),
              "%s: unexpected low qualifier", name);
        s8_state.bucket_mode = 0;
        s8_state.n_bet_sizes = 1;
        s8_state.bet_fracs[0] = 1.0;
        s8_state.raise_cap = 1;
        verify_adapter_node(&game, (uint64_t)(uintptr_t)&s8_state, 0,
                            &tree, 0, &terminals);
    }
    else
    {
        razz_build_game(ctx, pair.p0, pair.p1, &game, &razz_state);
        razz_state.bucket_mode = 0;
        razz_state.n_bet_sizes = 1;
        razz_state.bet_fracs[0] = 1.0;
        razz_state.raise_cap = 1;
        verify_adapter_node(&game, (uint64_t)(uintptr_t)&razz_state, 0,
                            &tree, 0, &terminals);
    }
    CHECK(terminals > 0, "%s: no terminal nodes walked", name);
    check_exact_against_adapter(&game, &tree, name);
}

int main(void)
{
    EvalConfig cfg = eval_config_stud();
    EvalContext *ctx = eval_context_create(&cfg);

    if (!ctx)
    {
        fprintf(stderr, "could not create the Stud evaluation context\n");
        return 1;
    }

    /* 7-card Stud high: player 0 wins, player 1 wins, and a tie. */
    run_stud_case(ctx, "AsKsQsJs9s3d2c", "AhAdKhQdJc8s7d", REF_STUD_HIGH,
                  "7stud high P0 wins");
    run_stud_case(ctx, "AhAdKhQdJc8s7d", "AsKsQsJs9s3d2c", REF_STUD_HIGH,
                  "7stud high P1 wins");
    run_stud_case(ctx, "AsKdQcJhTs2c3d", "AhKsQdJcTc4s5h", REF_STUD_HIGH,
                  "7stud high tie");

    /* Stud Hi/Lo 8-or-better: sweep, split and high-only pot. */
    run_stud_case(ctx, "As2d3c4h5sKdKc", "AhAd9sTsJs4c3s", REF_STUD8,
                  "stud8 P0 sweeps high+low");
    run_stud_case(ctx, "AhAd9sTsJs4c3s", "As2d3c4h5sKdKc", REF_STUD8,
                  "stud8 P1 sweeps high+low");
    run_stud_case(ctx, "KsQsJsTs9s7d2c", "Ah2d3c4h6sKdQc", REF_STUD8,
                  "stud8 high to P0 low to P1");
    run_stud_case(ctx, "AhAdKsQsJs9d2c", "KhKdQhJh8c7d3s", REF_STUD8,
                  "stud8 high only");

    /* Stud Hi/Lo no qualifier: every low qualifies, so the split is checked
     * on hands with no 8-or-better low and on a tied low. */
    run_stud_case(ctx, "As2d3c4h5sKdKc", "AhAd9sTsJs4c3s", REF_STUD_NOQUAL,
                  "stud noqual P0 sweeps high+low");
    run_stud_case(ctx, "9s8d7c6h5sKdKc", "AhAdAsQdQh2c2d", REF_STUD_NOQUAL,
                  "stud noqual P0 low P1 high");
    run_stud_case(ctx, "AhAdAsQdQh2c2d", "9s8d7c6h5sKdKc", REF_STUD_NOQUAL,
                  "stud noqual P0 high P1 low");
    run_stud_case(ctx, "As2d3c4h5sKdQc", "Ah2c3d4s5hKcQd", REF_STUD_NOQUAL,
                  "stud noqual high and low tie");

    /* Razz: A-5 low, no qualifier, best five of seven; straights and flushes
     * do not count.  The two last cases have no 8-or-better low at all, so a
     * Hi/Lo qualifier accidentally used by the Razz adapter fails here. */
    run_stud_case(ctx, "As2d3c4h5sKdQc", "Ah2c3d4s6h9d9s", REF_RAZZ,
                  "razz P0 wheel beats 6-low");
    run_stud_case(ctx, "Ah2c3d4s6h9d9s", "As2d3c4h5sKdQc", REF_RAZZ,
                  "razz P1 wheel beats 6-low");
    run_stud_case(ctx, "As2d3c4h5sKdQc", "Ah2c3d4s5hKcQd", REF_RAZZ,
                  "razz A-5 low tie");
    run_stud_case(ctx, "9s8d7c6h5sKdQc", "9h9d7s6c4hKcQd", REF_RAZZ,
                  "razz no-8-low P0 wins");
    run_stud_case(ctx, "9h9d7s6c4hKcQd", "9s8d7c6h5sKdQc", REF_RAZZ,
                  "razz no-8-low P1 wins");

    eval_context_destroy(ctx);
    if (g_failures != 0)
    {
        fprintf(stderr, "%d failure(s)\n", g_failures);
        return 1;
    }
    puts("Stud exact HU oracle tests passed");
    return 0;
}
