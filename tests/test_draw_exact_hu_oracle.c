/* test_draw_exact_hu_oracle.c
 *
 * Issue #534: exact heads-up oracle for one-draw Stud-independent Draw games.
 *
 * The production one-draw adapter (pe_draw_cfr_build_game) plays a finite
 * two-player game with fixed initial hands, caller-supplied discard menus,
 * uniform replacement draws and a terminal showdown callback.  This test
 * checks it against an oracle written from the rules:
 *
 *   1. the independent reference owns the Badugi and 2-7 low evaluators, the
 *      discard/keep replacement pools and the public discard count;
 *   2. every P0 action, P1 action, replacement outcome and terminal payoff is
 *      walked through the adapter and compared with the reference, including
 *      the no-overlap invariant between the two seats;
 *   3. a fixed behavioral strategy is evaluated and responded to exactly by
 *      the reference, and its best responses are compared with
 *      cfr_best_response_value_infoset;
 *   4. the production average strategy is scored by the independent exact
 *      response, compared with the value of an exact matrix-game LP,
 *      and checked for convergence.
 */

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include <poker_eval/core/cardmask_compat.h>
#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/engine/solvers/cfr/cfr_core.h>
#include <poker_eval/engine/solvers/cfr/draw_game_adapter.h>
#include <poker_eval/games/badugi_eval.h>
#include <poker_eval/games/triple_draw.h>

#include "game_theory/analytical_oracles.h"

#define CFR_ITERATIONS 2500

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
/* Cards and independent evaluators                                          */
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

static int card_rank_ace_low(int card)
{
    int rank = MODERN_GET_RANK(card);
    return (rank == MODERN_RANK_A) ? 1 : rank + 2;
}

static int card_rank_ace_high(int card)
{
    return MODERN_GET_RANK(card) + 2;
}

static void sort_desc(int *values, int n)
{
    for (int i = 0; i < n; ++i)
        for (int j = i + 1; j < n; ++j)
            if (values[j] > values[i])
            {
                int tmp = values[i];
                values[i] = values[j];
                values[j] = tmp;
            }
}

typedef struct
{
    int size;
    int rank[4]; /* high card first, ace low */
} ref_badugi_t;

/* Best subset with distinct ranks and distinct suits, then lowest high card. */
static ref_badugi_t ref_badugi_eval(mask_t hand)
{
    int cards[5], n = 0;
    ref_badugi_t best;
    best.size = 0;
    for (int i = 0; i < 4; ++i) best.rank[i] = 0;
    for (int card = 0; card < MODERN_DECK_SIZE; ++card)
        if (mask_is_set(hand, card)) cards[n++] = card;
    for (int subset = 1; subset < (1 << n); ++subset)
    {
        int count = 0;
        int ranks[14] = {0};
        int suits[4] = {0};
        int key[5];
        int ok = 1;
        for (int i = 0; i < n; ++i)
            if (subset & (1 << i))
            {
                int r = card_rank_ace_low(cards[i]);
                int s = MODERN_GET_SUIT(cards[i]);
                if (ranks[r] || suits[s]) ok = 0;
                ranks[r] = 1;
                suits[s] = 1;
                key[count++] = r;
            }
        if (!ok || count < best.size) continue;
        sort_desc(key, count);
        int better = (count > best.size);
        if (!better && count == best.size)
        {
            for (int i = 0; i < count; ++i)
                if (key[i] != best.rank[i])
                {
                    better = key[i] < best.rank[i];
                    break;
                }
        }
        if (better)
        {
            best.size = count;
            for (int i = 0; i < 4; ++i)
                best.rank[i] = (i < count) ? key[i] : 0;
        }
    }
    return best;
}

static int ref_badugi_cmp(const ref_badugi_t *a, const ref_badugi_t *b)
{
    if (a->size != b->size) return a->size > b->size ? 1 : -1;
    for (int i = 0; i < a->size; ++i)
        if (a->rank[i] != b->rank[i])
            return a->rank[i] < b->rank[i] ? 1 : -1;
    return 0;
}

typedef struct
{
    int category;
    int n;
    int rank[5];
} ref_std_t;

static int ref_cmp_int(int a, int b) { return (a > b) - (a < b); }

/* Standard five-card high rank, written from the rules. Higher is better. */
static ref_std_t ref_high5(mask_t hand)
{
    int cards[5], n = 0;
    int ranks[5];
    int counts[15] = {0};
    int distinct = 0, flush = 1, straight = 0;
    int min_rank = 15, max_rank = 0;
    int quads = -1, trips = -1, pairs = 0, pair_high = -1, pair_low = -1;
    ref_std_t out;

    for (int card = 0; card < MODERN_DECK_SIZE; ++card)
        if (mask_is_set(hand, card)) cards[n++] = card;
    if (n != 5)
    {
        memset(&out, 0, sizeof(out));
        return out;
    }
    for (int i = 0; i < 5; ++i)
    {
        int rank = card_rank_ace_high(cards[i]);
        ranks[i] = rank;
        if (MODERN_GET_SUIT(cards[i]) != MODERN_GET_SUIT(cards[0])) flush = 0;
        if (counts[rank]++ == 0) distinct++;
        if (rank < min_rank) min_rank = rank;
        if (rank > max_rank) max_rank = rank;
    }
    sort_desc(ranks, 5);
    if (distinct == 5 && max_rank - min_rank == 4)
    {
        straight = 1;
        if (ranks[0] == 14 && ranks[1] == 5) straight = 0;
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
    memset(&out, 0, sizeof(out));
    if (straight && flush)
    {
        out.category = 8; out.rank[0] = ranks[0]; out.n = 1;
    }
    else if (flush)
    {
        out.category = 5; for (int i = 0; i < 5; ++i) out.rank[i] = ranks[i]; out.n = 5;
    }
    else if (straight)
    {
        out.category = 4; out.rank[0] = ranks[0]; out.n = 1;
    }
    else if (quads >= 0)
    {
        int k = 1; out.category = 7; out.rank[0] = quads;
        for (int i = 0; i < 5; ++i) if (ranks[i] != quads) out.rank[k++] = ranks[i];
        out.n = 2;
    }
    else if (trips >= 0 && pairs >= 1)
    {
        out.category = 6; out.rank[0] = trips; out.rank[1] = pair_high; out.n = 2;
    }
    else if (trips >= 0)
    {
        int k = 1; out.category = 3; out.rank[0] = trips;
        for (int i = 0; i < 5 && k < 3; ++i)
            if (ranks[i] != trips) out.rank[k++] = ranks[i];
        out.n = 3;
    }
    else if (pairs == 2)
    {
        out.category = 2; out.rank[0] = pair_high; out.rank[1] = pair_low;
        for (int i = 0; i < 5; ++i)
            if (counts[ranks[i]] == 1) { out.rank[2] = ranks[i]; break; }
        out.n = 3;
    }
    else if (pairs == 1)
    {
        int k = 1; out.category = 1; out.rank[0] = pair_high;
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

static int ref_std_cmp(const ref_std_t *a, const ref_std_t *b)
{
    if (a->category != b->category)
        return ref_cmp_int(a->category, b->category);
    for (int i = 0; i < a->n && i < b->n; ++i)
        if (a->rank[i] != b->rank[i])
            return ref_cmp_int(a->rank[i], b->rank[i]);
    return 0;
}

/* ------------------------------------------------------------------------- */
/* Independent one-draw game                                                 */
/* ------------------------------------------------------------------------- */

typedef struct
{
    pe_draw_variant_t variant;
    int hand_size;
    mask_t p0;
    mask_t p1;
    mask_t discard[2][2]; /* [player][action]: action 0 keeps, action 1 draws */
} ref_draw_t;

static int ref_popcount(mask_t m) { return mask_popcount(m); }

static mask_t ref_kept(const ref_draw_t *rg, int player, int action)
{
    return (player == 0 ? rg->p0 : rg->p1) & ~rg->discard[player][action];
}

static int ref_available(const ref_draw_t *rg, int player, int action,
                         mask_t opponent)
{
    mask_t kept = ref_kept(rg, player, action);
    mask_t unavailable = kept | opponent;
    return MODERN_DECK_SIZE - ref_popcount(unavailable);
}

static int ref_draw_outcomes(const ref_draw_t *rg, int player, int action,
                             mask_t opponent)
{
    int discarded = ref_popcount(rg->discard[player][action]);
    int available = ref_available(rg, player, action, opponent);
    if (discarded == 0) return 1;
    /* This oracle deliberately uses one-card draws only. */
    return (discarded == 1) ? available : 0;
}

static int ref_has_card(mask_t m, int card)
{
    return card >= 0 && (m & (1ULL << card)) != 0;
}

static double ref_showdown_u0(const ref_draw_t *rg, mask_t p0, mask_t p1)
{
    if (rg->variant == PE_DRAW_BADUGI)
    {
        ref_badugi_t a = ref_badugi_eval(p0);
        ref_badugi_t b = ref_badugi_eval(p1);
        int cmp = ref_badugi_cmp(&a, &b);
        return (cmp > 0) ? 1.0 : (cmp < 0) ? -1.0 : 0.0;
    }
    {
        ref_std_t a = ref_high5(p0);
        ref_std_t b = ref_high5(p1);
        int cmp = ref_std_cmp(&a, &b);
        /* In 2-7 lowball the worse standard high hand wins. */
        if (cmp < 0) return 1.0;
        if (cmp > 0) return -1.0;
        return 0.0;
    }
}

/* Expected P0 payoff for action pair (a0, a1), averaging both uniform draws. */
static double ref_pair_expected(const ref_draw_t *rg, int a0, int a1)
{
    int c0 = ref_popcount(rg->discard[0][a0]);
    int c1 = ref_popcount(rg->discard[1][a1]);
    mask_t kept0 = ref_kept(rg, 0, a0);
    mask_t kept1 = ref_kept(rg, 1, a1);
    double sum = 0.0;
    int count = 0;

    if (a0 == 0 && rg->discard[0][0] != MASK_EMPTY) return 0.0;
    if (a1 == 0 && rg->discard[1][0] != MASK_EMPTY) return 0.0;

    for (int card0 = -1; card0 < MODERN_DECK_SIZE; ++card0)
    {
        mask_t p0 = rg->p0;
        if (c0 == 1)
        {
            if (card0 < 0) continue;
            if (ref_has_card(kept0 | rg->p1, card0)) continue;
            p0 = kept0 | (1ULL << card0);
        }
        else if (card0 >= 0)
            continue;
        if (ref_popcount(p0) != rg->hand_size) continue;
        if ((p0 & rg->p1) != MASK_EMPTY) continue;

        for (int card1 = -1; card1 < MODERN_DECK_SIZE; ++card1)
        {
            mask_t p1 = rg->p1;
            if (c1 == 1)
            {
                if (card1 < 0) continue;
                if (ref_has_card(kept1 | p0, card1)) continue;
                p1 = kept1 | (1ULL << card1);
            }
            else if (card1 >= 0)
                continue;
            if (ref_popcount(p1) != rg->hand_size) continue;
            if ((p0 & p1) != MASK_EMPTY) continue;
            sum += ref_showdown_u0(rg, p0, p1);
            count++;
        }
    }
    CHECK(count > 0, "reference action pair has no terminal history");
    return (count > 0) ? sum / (double)count : 0.0;
}

/* Exact metrics of behavioral strategy x (P0) and q[observed count][action]
 * (P1). All probabilities are for the player's own action index. */
static void ref_strategy_metrics(const ref_draw_t *rg,
                                 const double x[2], const double q[2][2],
                                 double *out_value, double *out_br0,
                                 double *out_br1)
{
    int count0[2];
    double value_for_a0[2];
    double value = 0.0, br0 = -1e300, br1 = 0.0;

    for (int a = 0; a < 2; ++a)
        count0[a] = ref_popcount(rg->discard[0][a]);

    for (int a0 = 0; a0 < 2; ++a0)
    {
        int c = count0[a0];
        double sum = 0.0;
        int n0 = 0;
        mask_t kept0 = ref_kept(rg, 0, a0);
        int c0 = ref_popcount(rg->discard[0][a0]);
        for (int card0 = -1; card0 < MODERN_DECK_SIZE; ++card0)
        {
            mask_t p0 = rg->p0;
            if (c0 == 1)
            {
                if (card0 < 0 || ref_has_card(kept0 | rg->p1, card0)) continue;
                p0 = kept0 | (1ULL << card0);
            }
            else if (card0 >= 0) continue;
            if ((p0 & rg->p1) != MASK_EMPTY || ref_popcount(p0) != rg->hand_size)
                continue;
            n0++;
            for (int a1 = 0; a1 < 2; ++a1)
            {
                int c1 = ref_popcount(rg->discard[1][a1]);
                mask_t kept1 = ref_kept(rg, 1, a1);
                double sub = 0.0;
                int n1 = 0;
                for (int card1 = -1; card1 < MODERN_DECK_SIZE; ++card1)
                {
                    mask_t p1 = rg->p1;
                    if (c1 == 1)
                    {
                        if (card1 < 0 || ref_has_card(kept1 | p0, card1)) continue;
                        p1 = kept1 | (1ULL << card1);
                    }
                    else if (card1 >= 0) continue;
                    if ((p0 & p1) != MASK_EMPTY || ref_popcount(p1) != rg->hand_size)
                        continue;
                    sub += ref_showdown_u0(rg, p0, p1);
                    n1++;
                }
                CHECK(n1 > 0, "no P1 replacement outcome");
                if (n1 > 0) sum += q[c][a1] * (sub / (double)n1);
            }
        }
        CHECK(n0 > 0, "no P0 replacement outcome");
        value_for_a0[a0] = (n0 > 0) ? sum / (double)n0 : 0.0;
        value += x[a0] * value_for_a0[a0];
        if (value_for_a0[a0] > br0) br0 = value_for_a0[a0];
    }

    /* P1 sees the public discard count before acting; each count is its own
     * information set. Compute the unilateral best response per count. */
    for (int observed = 0; observed <= 1; ++observed)
    {
        double best = -1e300;
        int reachable = 0;
        for (int a1 = 0; a1 < 2; ++a1)
        {
            double numer = 0.0;
            for (int a0 = 0; a0 < 2; ++a0)
            {
                if (count0[a0] != observed) continue;
                reachable = 1;
                double pair_value = ref_pair_expected(rg, a0, a1);
                numer += x[a0] * (-pair_value); /* utility of P1 is -u0 */
            }
            if (reachable && numer > best) best = numer;
        }
        if (reachable) br1 += best;
    }

    if (out_value) *out_value = value;
    if (out_br0) *out_br0 = br0;
    if (out_br1) *out_br1 = br1;
}

/* ------------------------------------------------------------------------- */
/* Production terminal callback and adapter walk                            */
/* ------------------------------------------------------------------------- */

typedef struct
{
    pe_draw_variant_t variant;
    int td27_lower_better;
} prod_terminal_ctx_t;

static StdDeck_CardMask to_std_mask(mask_t m)
{
    StdDeck_CardMask out;
    StdDeck_CardMask_RESET(out);
    for (int card = 0; card < MODERN_DECK_SIZE; ++card)
        if (mask_is_set(m, card))
        {
            int rank = MODERN_GET_RANK(card);
            int suit = MODERN_GET_SUIT(card);
            int std_suit = StdDeck_Suit_CLUBS;
            if (suit == MODERN_SUIT_DIAMONDS) std_suit = StdDeck_Suit_DIAMONDS;
            else if (suit == MODERN_SUIT_HEARTS) std_suit = StdDeck_Suit_HEARTS;
            else if (suit == MODERN_SUIT_SPADES) std_suit = StdDeck_Suit_SPADES;
            StdDeck_CardMask_SET(out, StdDeck_MAKE_CARD(rank, std_suit));
        }
    return out;
}

static double prod_terminal_value(mask_t p0, mask_t p1, int player, void *user)
{
    prod_terminal_ctx_t *ctx = (prod_terminal_ctx_t *)user;
    double u0;
    if (ctx->variant == PE_DRAW_BADUGI)
    {
        BadugiHandVal a = StdDeck_BadugiRules_EVAL_N(to_std_mask(p0),
                                                     mask_popcount(p0));
        BadugiHandVal b = StdDeck_BadugiRules_EVAL_N(to_std_mask(p1),
                                                     mask_popcount(p1));
        u0 = (a > b) ? 1.0 : (a < b) ? -1.0 : 0.0;
    }
    else
    {
        LowHandVal a = TripleDraw_27_EVAL_N(to_std_mask(p0), mask_popcount(p0));
        LowHandVal b = TripleDraw_27_EVAL_N(to_std_mask(p1), mask_popcount(p1));
        if (ctx->td27_lower_better)
            u0 = (a < b) ? 1.0 : (a > b) ? -1.0 : 0.0;
        else
            u0 = (a > b) ? 1.0 : (a < b) ? -1.0 : 0.0;
    }
    return (player == 0) ? u0 : -u0;
}

static uint64_t adapter_key(cfr_game_t *game, uint64_t state_key)
{
    if (game->get_infoset_key_with_user)
        return game->get_infoset_key_with_user((const void *)(uintptr_t)state_key,
                                               game->infoset_user_data);
    if (game->get_infoset_key)
        return game->get_infoset_key((const void *)(uintptr_t)state_key);
    return state_key;
}

typedef struct
{
    double sums[2][2];
    int counts[2][2];
    uint64_t p0_key;
    uint64_t p1_key[2];
    int p1_key_seen[2];
    int p0_action_count[2];
} adapter_walk_t;

static void walk_draw_adapter(cfr_game_t *game, pe_draw_cfr_state_t *root,
                              const ref_draw_t *rg, adapter_walk_t *walk)
{
    uint64_t root_key = (uint64_t)(uintptr_t)root;
    int root_actions[CFR_MAX_ACTIONS];
    int n0 = game->get_actions(game, root_key, root_actions, CFR_MAX_ACTIONS, NULL);

    memset(walk, 0, sizeof(*walk));
    CHECK(game->current_player(game, root_key, NULL) == 0,
          "root must be player 0");
    CHECK(n0 == 2, "root action count %d != 2", n0);
    walk->p0_key = adapter_key(game, root_key);

    for (int a0 = 0; a0 < 2; ++a0)
    {
        int observed = ref_popcount(rg->discard[0][a0]);
        walk->p0_action_count[a0] = observed;
        CHECK(root_actions[a0] == a0, "P0 action labels");
        uint64_t chance0 = game->apply_action(game, root_key, a0, NULL);
        CHECK(chance0 != 0u, "P0 apply_action returned null");
        if (!chance0) continue;
        CHECK(game->is_chance(game, chance0, NULL) != 0,
              "P0 action must lead to chance");
        int outcomes0 = game->get_chance_outcomes(game, chance0, NULL);
        int expected0 = ref_draw_outcomes(rg, 0, a0, rg->p1);
        CHECK(outcomes0 == expected0, "P0 chance outcomes %d != %d",
              outcomes0, expected0);
        int seen0[MODERN_DECK_SIZE] = {0};
        int p0_walks = 0;

        for (int o0 = 0; o0 < outcomes0; ++o0)
        {
            uint64_t p1_state = game->apply_chance(game, chance0, o0, NULL);
            CHECK(p1_state != 0u, "P0 apply_chance returned null");
            if (!p1_state) continue;
            pe_draw_cfr_state_t *st1 = (pe_draw_cfr_state_t *)(uintptr_t)p1_state;
            mask_t kept0 = ref_kept(rg, 0, a0);
            mask_t p0_new = st1->hands[0];
            CHECK(st1->hands[1] == rg->p1, "P1 hand changed during P0 draw");
            CHECK((p0_new & st1->hands[1]) == MASK_EMPTY,
                  "P0 replacement overlaps P1 hand");
            CHECK((p0_new & kept0) == kept0, "P0 kept cards changed");
            CHECK(ref_popcount(p0_new) == rg->hand_size,
                  "P0 hand size after draw");
            if (observed == 0)
                CHECK(p0_new == rg->p0, "P0 keep action changed the hand");
            else
            {
                mask_t drawn = p0_new & ~kept0;
                CHECK(ref_popcount(drawn) == 1, "P0 draw count != 1");
                int card = -1;
                for (int c = 0; c < MODERN_DECK_SIZE; ++c)
                    if (ref_has_card(drawn, c)) card = c;
                CHECK(card >= 0 && !seen0[card], "P0 draw repeated a card");
                CHECK(card >= 0 && !ref_has_card(kept0 | rg->p1, card),
                      "P0 drew a kept or blocked card");
                if (card >= 0) seen0[card] = 1;
            }
            p0_walks++;

            CHECK(game->current_player(game, p1_state, NULL) == 1,
                  "P1 must act after P0 draw");
            uint64_t key1 = adapter_key(game, p1_state);
            if (!walk->p1_key_seen[observed])
            {
                walk->p1_key[observed] = key1;
                walk->p1_key_seen[observed] = 1;
            }
            else
                CHECK(walk->p1_key[observed] == key1,
                      "P1 infoset key changed with hidden P0 card");

            int p1_actions[CFR_MAX_ACTIONS];
            int n1 = game->get_actions(game, p1_state, p1_actions,
                                       CFR_MAX_ACTIONS, NULL);
            CHECK(n1 == 2, "P1 action count %d != 2", n1);
            for (int a1 = 0; a1 < 2 && a1 < n1; ++a1)
            {
                CHECK(p1_actions[a1] == a1, "P1 action labels");
                uint64_t chance1 = game->apply_action(game, p1_state, a1, NULL);
                CHECK(chance1 != 0u, "P1 apply_action returned null");
                if (!chance1) continue;
                CHECK(game->is_chance(game, chance1, NULL) != 0,
                      "P1 action must lead to chance");
                int outcomes1 = game->get_chance_outcomes(game, chance1, NULL);
                int expected1 = ref_draw_outcomes(rg, 1, a1, p0_new);
                CHECK(outcomes1 == expected1, "P1 chance outcomes %d != %d",
                      outcomes1, expected1);
                int seen1[MODERN_DECK_SIZE] = {0};
                mask_t kept1 = ref_kept(rg, 1, a1);
                int c1 = ref_popcount(rg->discard[1][a1]);
                for (int o1 = 0; o1 < outcomes1; ++o1)
                {
                    uint64_t term = game->apply_chance(game, chance1, o1, NULL);
                    CHECK(term != 0u, "P1 apply_chance returned null");
                    if (!term) continue;
                    pe_draw_cfr_state_t *st = (pe_draw_cfr_state_t *)(uintptr_t)term;
                    mask_t p0_final = st->hands[0];
                    mask_t p1_final = st->hands[1];
                    CHECK(game->is_terminal(game, term, NULL) != 0,
                          "P1 draw must lead to terminal");
                    CHECK(p0_final == p0_new, "P0 hand changed during P1 draw");
                    CHECK((p0_final & p1_final) == MASK_EMPTY,
                          "P1 replacement overlaps P0 hand");
                    CHECK((p1_final & kept1) == kept1, "P1 kept cards changed");
                    CHECK(ref_popcount(p1_final) == rg->hand_size,
                          "P1 hand size after draw");
                    if (c1 == 0)
                        CHECK(p1_final == rg->p1, "P1 keep action changed hand");
                    else
                    {
                        mask_t drawn = p1_final & ~kept1;
                        CHECK(ref_popcount(drawn) == 1, "P1 draw count != 1");
                        int card = -1;
                        for (int c = 0; c < MODERN_DECK_SIZE; ++c)
                            if (ref_has_card(drawn, c)) card = c;
                        CHECK(card >= 0 && !seen1[card], "P1 draw repeated a card");
                        CHECK(card >= 0 && !ref_has_card(kept1 | p0_new, card),
                              "P1 drew a kept or blocked card");
                        if (card >= 0) seen1[card] = 1;
                    }
                    double u0 = game->get_utility(game, term, 0, NULL);
                    double u1 = game->get_utility(game, term, 1, NULL);
                    double expected_u0 = ref_showdown_u0(rg, p0_final, p1_final);
                    CHECK(fabs(u0 - expected_u0) < 1e-12,
                          "terminal payoff %.6f != independent %.6f", u0, expected_u0);
                    CHECK(fabs(u0 + u1) < 1e-12,
                          "terminal payoffs do not sum to zero");
                    walk->sums[a0][a1] += u0;
                    walk->counts[a0][a1]++;
                    game->release_state(game, term, NULL);
                }
                game->release_state(game, chance1, NULL);
            }
            game->release_state(game, p1_state, NULL);
        }
        if (observed == 1)
            CHECK(p0_walks == ref_available(rg, 0, a0, rg->p1),
                  "P0 draw did not visit every available card");
        game->release_state(game, chance0, NULL);
    }

    CHECK(walk->p1_key_seen[0] && walk->p1_key_seen[1],
          "P1 must see both public discard counts");
    CHECK(walk->p1_key[0] != walk->p1_key[1],
          "P1 infoset key ignores the public discard count");

    for (int a0 = 0; a0 < 2; ++a0)
        for (int a1 = 0; a1 < 2; ++a1)
        {
            int expected0 = ref_draw_outcomes(rg, 0, a0, rg->p1);
            double expected = ref_pair_expected(rg, a0, a1);
            double average = walk->counts[a0][a1] > 0
                                 ? walk->sums[a0][a1] / walk->counts[a0][a1]
                                 : 0.0;
            CHECK(fabs(average - expected) < 1e-12,
                  "action pair (%d,%d) average %.12f != reference %.12f",
                  a0, a1, average, expected);
            CHECK(walk->counts[a0][a1] > 0 && expected0 > 0,
                  "action pair (%d,%d) has no terminal leaves", a0, a1);
        }
}

static void run_draw_case(pe_draw_variant_t variant, int hand_size,
                          const char *p0_text, const char *p1_text,
                          const char *discard0_text, const char *discard1_text,
                          int td27_lower_better, const char *name)
{
    ref_draw_t rg;
    prod_terminal_ctx_t term_ctx;
    pe_draw_cfr_config_t config;
    cfr_game_t game;
    pe_draw_cfr_state_t state;
    adapter_walk_t walk;
    cfr_storage_t *storage;
    cfr_config_t cfg;
    double returned_expl;
    double x[2], q[2][2];
    double value, br0, br1, nashconv;
    double prod_br0, prod_br1;
    double matrix[2][4], transpose[4][2], lp_value = 0.0;

    memset(&rg, 0, sizeof(rg));
    rg.variant = variant;
    rg.hand_size = hand_size;
    rg.p0 = mask_of(p0_text);
    rg.p1 = mask_of(p1_text);
    rg.discard[0][0] = MASK_EMPTY;
    rg.discard[0][1] = mask_of(discard0_text);
    rg.discard[1][0] = MASK_EMPTY;
    rg.discard[1][1] = mask_of(discard1_text);
    CHECK(ref_popcount(rg.p0) == hand_size, "%s: bad P0 hand", name);
    CHECK(ref_popcount(rg.p1) == hand_size, "%s: bad P1 hand", name);
    CHECK((rg.p0 & rg.p1) == MASK_EMPTY, "%s: hands overlap", name);
    CHECK(ref_popcount(rg.discard[0][1]) == 1 &&
          (rg.discard[0][1] & ~rg.p0) == MASK_EMPTY, "%s: bad P0 discard", name);
    CHECK(ref_popcount(rg.discard[1][1]) == 1 &&
          (rg.discard[1][1] & ~rg.p1) == MASK_EMPTY, "%s: bad P1 discard", name);

    term_ctx.variant = variant;
    term_ctx.td27_lower_better = td27_lower_better;
    memset(&config, 0, sizeof(config));
    config.variant = variant;
    config.player0_hand = rg.p0;
    config.player1_hand = rg.p1;
    config.action_count[0] = 2;
    config.action_count[1] = 2;
    for (int a = 0; a < 2; ++a)
    {
        config.discard_actions[0][a] = rg.discard[0][a];
        config.discard_actions[1][a] = rg.discard[1][a];
    }
    config.terminal_value = prod_terminal_value;
    config.terminal_user_data = &term_ctx;
    CHECK(pe_draw_cfr_build_game(&config, &game, &state) == 0,
          "%s: build failed", name);

    walk_draw_adapter(&game, &state, &rg, &walk);

    /* Fixed behavioral strategy: exact BRs from reference vs production. */
    x[0] = 0.25; x[1] = 0.75;
    q[0][0] = 0.60; q[0][1] = 0.40;
    q[1][0] = 0.30; q[1][1] = 0.70;
    double ref_v, ref_br0, ref_br1;
    ref_strategy_metrics(&rg, x, q, &ref_v, &ref_br0, &ref_br1);
    (void)ref_v;
    storage = cfr_storage_create();
    CHECK(storage != NULL, "%s: storage allocation failed", name);
    if (!storage) return;
    double p0_probs[2] = {x[0], x[1]};
    double p1_probs0[2] = {q[0][0], q[0][1]};
    double p1_probs1[2] = {q[1][0], q[1][1]};
    CHECK(cfr_storage_set_locked_strategy(storage, walk.p0_key, p0_probs, 2) == 0,
          "%s: cannot lock P0 policy", name);
    CHECK(cfr_storage_set_locked_strategy(storage, walk.p1_key[0], p1_probs0, 2) == 0,
          "%s: cannot lock P1 count-0 policy", name);
    CHECK(cfr_storage_set_locked_strategy(storage, walk.p1_key[1], p1_probs1, 2) == 0,
          "%s: cannot lock P1 count-1 policy", name);
    prod_br0 = cfr_best_response_value_infoset(&game, storage, 0, NULL);
    prod_br1 = cfr_best_response_value_infoset(&game, storage, 1, NULL);
    CHECK(fabs(prod_br0 - ref_br0) < 1e-9, "%s: BR0 %.12f != %.12f",
          name, prod_br0, ref_br0);
    CHECK(fabs(prod_br1 - ref_br1) < 1e-9, "%s: BR1 %.12f != %.12f",
          name, prod_br1, ref_br1);
    cfr_storage_destroy(storage);

    /* Production solve against the independent exact oracle and matrix LP. */
    storage = cfr_storage_create();
    CHECK(storage != NULL, "%s: second storage allocation failed", name);
    if (!storage) return;
    memset(&cfg, 0, sizeof(cfg));
    cfg.max_iterations = CFR_ITERATIONS;
    cfg.enable_dcfr = 1;
    cfg.dcfr_alpha = 1.5;
    cfg.dcfr_beta = 0.0;
    cfg.dcfr_gamma = 2.0;
    returned_expl = cfr_solve(&game, storage, &cfg, NULL);
    cfr_storage_get_avg_strategy(storage, walk.p0_key, 2, x);
    cfr_storage_get_avg_strategy(storage, walk.p1_key[0], 2, q[0]);
    cfr_storage_get_avg_strategy(storage, walk.p1_key[1], 2, q[1]);
    ref_strategy_metrics(&rg, x, q, &value, &br0, &br1);
    nashconv = br0 + br1;
    prod_br0 = cfr_best_response_value_infoset(&game, storage, 0, NULL);
    prod_br1 = cfr_best_response_value_infoset(&game, storage, 1, NULL);
    CHECK(fabs(prod_br0 - br0) < 1e-6, "%s: BR0 %.9f != oracle %.9f",
          name, prod_br0, br0);
    CHECK(fabs(prod_br1 - br1) < 1e-6, "%s: BR1 %.9f != oracle %.9f",
          name, prod_br1, br1);
    CHECK(fabs(returned_expl - nashconv) < 1e-5,
          "%s: returned exploitability %.9f != oracle NashConv %.9f",
          name, returned_expl, nashconv);
    CHECK(nashconv < 5e-2, "%s: NashConv %.6f too large", name, nashconv);

    /* Exact zero-sum matrix LP: rows P0 actions, columns P1 pure plans
     * (action against observed count 0, action against observed count 1). */
    for (int a0 = 0; a0 < 2; ++a0)
        for (int c0 = 0; c0 < 2; ++c0)
            for (int c1 = 0; c1 < 2; ++c1)
            {
                int a1 = (walk.p0_action_count[a0] == 0) ? c0 : c1;
                int col = 2 * c0 + c1;
                matrix[a0][col] = ref_pair_expected(&rg, a0, a1);
            }
    /* seqform_lp_solve maximizes over the columns of its argument, so pass
     * the transpose to obtain the value for the row player P0. */
    for (int i = 0; i < 2; ++i)
        for (int j = 0; j < 4; ++j)
            transpose[j][i] = matrix[i][j];
    int lp_status = seqform_lp_solve(&transpose[0][0], 4, 2, &lp_value, NULL, NULL);
    CHECK(lp_status == 0, "%s: matrix-game LP failed (%d)", name, lp_status);
    CHECK(fabs(value - lp_value) < 5e-2,
          "%s: policy value %.6f != LP value %.6f", name, value, lp_value);
    printf("%-20s LP=%+.4f value=%+.4f NashConv=%.6f\n",
           name, lp_value, value, nashconv);
    cfr_storage_destroy(storage);
}

int main(void)
{
    int td27_lower_better = 1;
    {
        mask_t strong = mask_of("2s3d4c5h7s");
        mask_t weak = mask_of("9sTsJsQsKs");
        LowHandVal vs = TripleDraw_27_EVAL_N(to_std_mask(strong), 5);
        LowHandVal vw = TripleDraw_27_EVAL_N(to_std_mask(weak), 5);
        if (vs < vw)
            td27_lower_better = 1;
        else if (vs > vw)
            td27_lower_better = 0;
        else
            CHECK(0, "2-7 evaluator returned equal values for 7-high and K-high");
        printf("2-7 evaluator direction: %s is better\n",
               td27_lower_better ? "lower value" : "higher value");
    }

    run_draw_case(PE_DRAW_BADUGI, 4, "As2d7c7h", "KsQdJc9h", "7h", "9h", 0,
                  "badugi exact HU");
    run_draw_case(PE_DRAW_TRIPLE_DRAW_27, 5, "2s3d4c5hKs", "2h3c4d6s8h",
                  "Ks", "8h", td27_lower_better, "27 triple-draw exact HU");

    if (g_failures != 0)
    {
        fprintf(stderr, "%d failure(s)\n", g_failures);
        return 1;
    }
    puts("Draw exact HU oracle tests passed");
    return 0;
}
