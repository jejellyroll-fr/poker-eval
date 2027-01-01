/* test_draw_exact_hu_oracle.c
 *
 * Issue #534: exact heads-up oracle for one-draw Stud-independent Draw games.
 *
 * The production one-draw adapter (pe_draw_cfr_build_game) plays a finite
 * two-player game with fixed initial hands, caller-supplied discard menus,
 * uniform replacement draws and a terminal showdown callback.  This test
 * checks it against an oracle written from the rules:
 *
 *   1. the independent reference owns the Badugi, 2-7, A-5 low and 5-card high
 *      evaluators, the discard/keep replacement pools and the public discard
 *      count;
 *   2. every P0 action, P1 action, replacement outcome and terminal payoff is
 *      walked through the adapter and compared with the reference, including
 *      every replacement combination and the no-overlap invariant;
 *   3. the oracle covers several fixed starting hands, tied showdowns and
 *      discard sizes from 0 to the hand size for each seat; the exact walk
 *      covers Badugi 0..4 and 2-7/A-5/5-card high 0..4, and the five-card discard is
 *      checked by its exact outcome count and a deterministic adapter sample
 *      because C(47,5) leaves would dominate the sanitizer run;
 *   4. a fixed behavioral strategy is evaluated and responded to exactly by
 *      the reference, and its best responses are compared with
 *      cfr_best_response_value_infoset;
 *   5. on the bounded two-action games the production average strategy is
 *      scored by the independent exact response, compared with the value of
 *      an exact matrix-game LP, and checked for convergence.
 *
 * This remains a one-draw, no-betting oracle with fixed hands.  It is not a
 * multi-round Draw solver.
 */

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <poker_eval/core/cardmask_compat.h>
#include <poker_eval/core/eval.h>
#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/engine/solvers/cfr/cfr_core.h>
#include <poker_eval/engine/solvers/cfr/draw_game_adapter.h>
#include <poker_eval/games/badugi_eval.h>
#include <poker_eval/games/triple_draw.h>

#include "game_theory/analytical_oracles.h"

#define CFR_ITERATIONS 500
#define REF_MAX_ACTIONS 8
#define REF_MAX_COUNTS 6   /* discard counts 0..5 for Badugi and 2-7 */
#define REF_MAX_LP_COLS 64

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
    mask_t bits = hand;
    best.size = 0;
    for (int i = 0; i < 4; ++i) best.rank[i] = 0;
    MASK_FOR_EACH_SET_BIT(bits, card)
    {
        if (n < 5) cards[n++] = card;
    }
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

/* Standard five-card high rank, written from the rules. Higher is better.
 * With wheel_straight set, A-2-3-4-5 is a 5-high straight (5-card high);
 * without it, the wheel is not a straight (2-7 lowball). */
static ref_std_t ref_high5_variant(mask_t hand, int wheel_straight)
{
    int cards[5], n = 0;
    int ranks[5];
    int counts[15] = {0};
    int distinct = 0, flush = 1, straight = 0;
    int min_rank = 15, max_rank = 0;
    int quads = -1, trips = -1, pairs = 0, pair_high = -1, pair_low = -1;
    ref_std_t out;
    mask_t bits = hand;

    MASK_FOR_EACH_SET_BIT(bits, card)
    {
        if (n < 5) cards[n++] = card;
    }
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
        straight = 1;
    else if (wheel_straight && distinct == 5 &&
             ranks[0] == 14 && ranks[1] == 5 && ranks[2] == 4 &&
             ranks[3] == 3 && ranks[4] == 2)
    {
        straight = 1;
        ranks[0] = 5; /* the wheel counts as a 5-high straight */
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

static ref_std_t ref_high5(mask_t hand)
{
    return ref_high5_variant(hand, 0);
}

static ref_std_t ref_high_std5(mask_t hand)
{
    return ref_high5_variant(hand, 1);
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

typedef struct
{
    int category;
    int n;
    int rank[5];
} ref_a5_t;

/* A-5 low: aces low, straights and flushes ignored. Lower category and lower
 * ranks are better, the same direction as the standard low ranking. */
static ref_a5_t ref_a5_eval(mask_t hand)
{
    int ranks[5], n = 0;
    int counts[15] = {0};
    int quads = -1, trips = -1, pairs = 0, pair_high = -1, pair_low = -1;
    ref_a5_t out;
    mask_t bits = hand;
    memset(&out, 0, sizeof(out));
    MASK_FOR_EACH_SET_BIT(bits, card)
    {
        if (n < 5) ranks[n++] = card_rank_ace_low(card);
    }
    if (n != 5) return out;
    for (int i = 0; i < 5; ++i) counts[ranks[i]]++;
    sort_desc(ranks, 5);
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
    if (quads >= 0)
    {
        int k = 1;
        out.category = 5; out.rank[0] = quads;
        for (int i = 0; i < 5; ++i)
            if (ranks[i] != quads) out.rank[k++] = ranks[i];
        out.n = 2;
    }
    else if (trips >= 0 && pairs >= 1)
    {
        out.category = 4; out.rank[0] = trips; out.rank[1] = pair_high; out.n = 2;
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

static int ref_a5_cmp(const ref_a5_t *a, const ref_a5_t *b)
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
    int action_count[2];
    mask_t discard[2][REF_MAX_ACTIONS];
} ref_draw_t;

static uint64_t ref_binom(int n, int k)
{
    uint64_t r;
    if (n < 0 || k < 0 || k > n) return 0u;
    if (k > n - k) k = n - k;
    r = 1u;
    for (int i = 1; i <= k; ++i)
        r = r * (uint64_t)(n - k + i) / (uint64_t)i;
    return r;
}

static int ref_popcount(mask_t m) { return mask_popcount(m); }

static mask_t ref_kept(const ref_draw_t *rg, int player, int action)
{
    mask_t hand = (player == 0) ? rg->p0 : rg->p1;
    return hand & ~rg->discard[player][action];
}

static int ref_available(const ref_draw_t *rg, int player, int action,
                         mask_t opponent)
{
    mask_t kept = ref_kept(rg, player, action);
    mask_t unavailable = kept | opponent;
    return MODERN_DECK_SIZE - ref_popcount(unavailable);
}

static uint64_t ref_draw_outcomes(const ref_draw_t *rg, int player, int action,
                                  mask_t opponent)
{
    int discarded = ref_popcount(rg->discard[player][action]);
    int available = ref_available(rg, player, action, opponent);
    return ref_binom(available, discarded);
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
    if (rg->variant == PE_DRAW_TRIPLE_DRAW_A5)
    {
        ref_a5_t a = ref_a5_eval(p0);
        ref_a5_t b = ref_a5_eval(p1);
        int cmp = ref_a5_cmp(&a, &b);
        /* A-5 lowball: the lower hand wins. */
        if (cmp < 0) return 1.0;
        if (cmp > 0) return -1.0;
        return 0.0;
    }
    if (rg->variant == PE_DRAW_SINGLE_DRAW_HIGH)
    {
        ref_std_t a = ref_high_std5(p0);
        ref_std_t b = ref_high_std5(p1);
        int cmp = ref_std_cmp(&a, &b);
        /* 5-card high: the higher standard hand wins. */
        if (cmp > 0) return 1.0;
        if (cmp < 0) return -1.0;
        return 0.0;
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

/* Enumerate every k-card replacement set from the cards not in kept|blocked.
 * The callback receives the resulting hand. */
typedef void (*ref_new_hand_fn)(mask_t new_hand, void *user);

static void ref_comb_recurse(const int *cards, int n, int k, int start,
                             int depth, mask_t replacement, mask_t kept,
                             ref_new_hand_fn fn, void *user)
{
    if (depth == k)
    {
        fn(kept | replacement, user);
        return;
    }
    for (int i = start; i <= n - (k - depth); ++i)
        ref_comb_recurse(cards, n, k, i + 1, depth + 1,
                         mask_set(replacement, cards[i]), kept, fn, user);
}

static int ref_foreach_hand(mask_t hand, mask_t discard, mask_t opponent,
                            ref_new_hand_fn fn, void *user)
{
    mask_t kept = hand & ~discard;
    mask_t unavailable = kept | opponent;
    int k = ref_popcount(discard);
    int cards[MODERN_DECK_SIZE];
    int n = 0;
    for (int card = 0; card < MODERN_DECK_SIZE; ++card)
        if (!mask_is_set(unavailable, card))
            cards[n++] = card;
    if (k > n) return 0;
    if (k == 0)
    {
        fn(kept, user);
        return 1;
    }
    ref_comb_recurse(cards, n, k, 0, 0, MASK_EMPTY, kept, fn, user);
    return 1;
}

typedef struct
{
    const ref_draw_t *rg;
    mask_t p0_hand;
    int a1;
    double sum;
    uint64_t count;
} ref_p1_eval_t;

static void ref_p1_hand_cb(mask_t p1_hand, void *user)
{
    ref_p1_eval_t *ctx = (ref_p1_eval_t *)user;
    ctx->sum += ref_showdown_u0(ctx->rg, ctx->p0_hand, p1_hand);
    ctx->count++;
}

typedef struct
{
    const ref_draw_t *rg;
    int a1;
    double total;
    uint64_t p0_count;
} ref_pair_ctx_t;

static void ref_pair_p0_cb(mask_t p0_hand, void *user)
{
    ref_pair_ctx_t *ctx = (ref_pair_ctx_t *)user;
    ref_p1_eval_t ce;
    uint64_t expected;
    memset(&ce, 0, sizeof(ce));
    ce.rg = ctx->rg;
    ce.p0_hand = p0_hand;
    ce.a1 = ctx->a1;
    ref_foreach_hand((ctx->rg->p1), ctx->rg->discard[1][ctx->a1], p0_hand,
                     ref_p1_hand_cb, &ce);
    expected = ref_draw_outcomes(ctx->rg, 1, ctx->a1, p0_hand);
    CHECK(ce.count == expected,
          "reference P1 outcomes %llu != %llu",
          (unsigned long long)ce.count, (unsigned long long)expected);
    if (ce.count > 0)
        ctx->total += ce.sum / (double)ce.count;
    ctx->p0_count++;
}

/* Expected P0 payoff for action pair (a0, a1), averaging both uniform draws. */
static double ref_pair_expected(const ref_draw_t *rg, int a0, int a1)
{
    ref_pair_ctx_t ctx;
    uint64_t expected0;
    memset(&ctx, 0, sizeof(ctx));
    ctx.rg = rg;
    ctx.a1 = a1;
    ref_foreach_hand(rg->p0, rg->discard[0][a0], rg->p1,
                     ref_pair_p0_cb, &ctx);
    expected0 = ref_draw_outcomes(rg, 0, a0, rg->p1);
    CHECK(ctx.p0_count == expected0,
          "reference P0 outcomes %llu != %llu",
          (unsigned long long)ctx.p0_count,
          (unsigned long long)expected0);
    return (ctx.p0_count > 0) ? ctx.total / (double)ctx.p0_count : 0.0;
}

/* Exact metrics of behavioral strategy x (P0) and q[observed count][action]
 * (P1), using the independent pair-expectation matrix. */
static void ref_strategy_metrics(const ref_draw_t *rg, const double *x,
                                 const double q[REF_MAX_COUNTS][REF_MAX_ACTIONS],
                                 const double pair_expected[REF_MAX_ACTIONS][REF_MAX_ACTIONS],
                                 double *out_value, double *out_br0,
                                 double *out_br1)
{
    double value = 0.0, br0 = -1e300, br1 = 0.0;
    int a0, a1, c;

    for (a0 = 0; a0 < rg->action_count[0]; ++a0)
    {
        int observed = ref_popcount(rg->discard[0][a0]);
        double ev = 0.0;
        for (a1 = 0; a1 < rg->action_count[1]; ++a1)
            ev += q[observed][a1] * pair_expected[a0][a1];
        value += x[a0] * ev;
        if (ev > br0) br0 = ev;
    }

    /* P1 sees the public discard count before acting; each count is its own
     * information set. Compute the unilateral best response per count. */
    for (c = 0; c <= rg->hand_size; ++c)
    {
        double best = -1e300;
        int reachable = 0;
        for (a1 = 0; a1 < rg->action_count[1]; ++a1)
        {
            double numer = 0.0;
            for (a0 = 0; a0 < rg->action_count[0]; ++a0)
            {
                if (ref_popcount(rg->discard[0][a0]) != c) continue;
                reachable = 1;
                numer += x[a0] * (-pair_expected[a0][a1]);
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
    mask_t bits = m;
    StdDeck_CardMask_RESET(out);
    MASK_FOR_EACH_SET_BIT(bits, card)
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
    else if (ctx->variant == PE_DRAW_SINGLE_DRAW_HIGH)
    {
        /* Standard high HandVal: the larger value is the better hand. */
        HandVal a = StdDeck_StdRules_EVAL_N(to_std_mask(p0), mask_popcount(p0));
        HandVal b = StdDeck_StdRules_EVAL_N(to_std_mask(p1), mask_popcount(p1));
        u0 = (a > b) ? 1.0 : (a < b) ? -1.0 : 0.0;
    }
    else
    {
        LowHandVal a, b;
        if (ctx->variant == PE_DRAW_TRIPLE_DRAW_A5)
        {
            a = TripleDraw_A5_EVAL_N(to_std_mask(p0), mask_popcount(p0));
            b = TripleDraw_A5_EVAL_N(to_std_mask(p1), mask_popcount(p1));
        }
        else
        {
            a = TripleDraw_27_EVAL_N(to_std_mask(p0), mask_popcount(p0));
            b = TripleDraw_27_EVAL_N(to_std_mask(p1), mask_popcount(p1));
        }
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

static int prepare_available(int *card_index, int *avail_cards, mask_t unavailable)
{
    int n = 0;
    for (int card = 0; card < MODERN_DECK_SIZE; ++card) card_index[card] = -1;
    for (int card = 0; card < MODERN_DECK_SIZE; ++card)
        if (!mask_is_set(unavailable, card))
        {
            card_index[card] = n;
            avail_cards[n++] = card;
        }
    return n;
}

/* Colex rank of the replacement mask inside a fixed available-card list.
 * Returns -1 when the mask is not a valid k-subset of that list. */
static int64_t ref_replacement_rank(mask_t replacement, int k,
                                    const int *card_index)
{
    int idx[REF_MAX_COUNTS];
    int count = 0;
    uint64_t rank = 0;
    mask_t bits = replacement;
    MASK_FOR_EACH_SET_BIT(bits, card)
    {
        if (card < 0 || card >= MODERN_DECK_SIZE || count >= REF_MAX_COUNTS)
            return -1;
        if (card_index[card] < 0) return -1;
        idx[count++] = card_index[card];
    }
    if (count != k) return -1;
    for (int i = 0; i < k; ++i)
        rank += ref_binom(idx[i], i + 1);
    return (int64_t)rank;
}

typedef struct
{
    double sums[REF_MAX_ACTIONS][REF_MAX_ACTIONS];
    uint64_t counts[REF_MAX_ACTIONS][REF_MAX_ACTIONS];
    uint64_t p0_key;
    uint64_t p1_key[REF_MAX_COUNTS];
    int p1_key_seen[REF_MAX_COUNTS];
    int p0_discard_count[REF_MAX_ACTIONS];
} adapter_walk_t;

static void note_p1_key(adapter_walk_t *walk, int observed, uint64_t key)
{
    CHECK(observed >= 0 && observed < REF_MAX_COUNTS,
          "observed discard count %d out of range", observed);
    if (observed < 0 || observed >= REF_MAX_COUNTS) return;
    if (!walk->p1_key_seen[observed])
    {
        walk->p1_key[observed] = key;
        walk->p1_key_seen[observed] = 1;
    }
    else
        CHECK(walk->p1_key[observed] == key,
              "P1 infoset key changed with hidden P0 cards (count %d)", observed);
}

static void walk_draw_adapter(cfr_game_t *game, pe_draw_cfr_state_t *root,
                              const ref_draw_t *rg, adapter_walk_t *walk,
                              int check_zero_sum_all)
{
    uint64_t root_key = (uint64_t)(uintptr_t)root;
    int root_actions[CFR_MAX_ACTIONS];
    int n0 = game->get_actions(game, root_key, root_actions, CFR_MAX_ACTIONS, NULL);
    int a0, a1;

    memset(walk, 0, sizeof(*walk));
    CHECK(game->current_player(game, root_key, NULL) == 0,
          "root must be player 0");
    CHECK(n0 == rg->action_count[0], "root action count %d != %d",
          n0, rg->action_count[0]);
    walk->p0_key = adapter_key(game, root_key);

    for (a0 = 0; a0 < rg->action_count[0]; ++a0)
    {
        int c0 = ref_popcount(rg->discard[0][a0]);
        mask_t kept0 = ref_kept(rg, 0, a0);
        uint64_t expected0 = ref_draw_outcomes(rg, 0, a0, rg->p1);
        int card_index[MODERN_DECK_SIZE], avail_cards[MODERN_DECK_SIZE];
        unsigned char *seen0 = NULL;
        uint64_t seen0_cards = 0;
        int avail_n;
        int available0 = ref_available(rg, 0, a0, rg->p1);

        walk->p0_discard_count[a0] = c0;
        CHECK(a0 < REF_MAX_ACTIONS && root_actions[a0] == a0,
              "P0 action labels");
        uint64_t chance0 = game->apply_action(game, root_key, a0, NULL);
        CHECK(chance0 != 0u, "P0 apply_action returned null");
        if (!chance0) continue;
        CHECK(game->is_chance(game, chance0, NULL) != 0,
              "P0 action must lead to chance");
        int outcomes0 = game->get_chance_outcomes(game, chance0, NULL);
        CHECK((uint64_t)outcomes0 == expected0,
              "P0 chance outcomes %d != %llu", outcomes0,
              (unsigned long long)expected0);
        avail_n = prepare_available(card_index, avail_cards,
                                    kept0 | rg->p1);
        CHECK(avail_n == available0,
              "available card list length %d != %d", avail_n, available0);
        CHECK(expected0 == ref_binom(available0, c0),
              "P0 outcome count %llu != C(%d,%d)",
              (unsigned long long)expected0, available0, c0);
        if (c0 >= 2)
        {
            seen0 = (unsigned char *)calloc((size_t)expected0, 1u);
            CHECK(seen0 != NULL, "P0 seen allocation failed for %llu outcomes",
                  (unsigned long long)expected0);
        }
        if (c0 >= 2 && !seen0)
        {
            game->release_state(game, chance0, NULL);
            continue;
        }

        for (int o0 = 0; o0 < outcomes0; ++o0)
        {
            uint64_t p1_state = game->apply_chance(game, chance0, o0, NULL);
            CHECK(p1_state != 0u, "P0 apply_chance returned null");
            if (!p1_state) continue;
            pe_draw_cfr_state_t *st1 = (pe_draw_cfr_state_t *)(uintptr_t)p1_state;
            mask_t p0_new = st1->hands[0];
            mask_t drawn0 = p0_new & ~kept0;
            CHECK(st1->hands[1] == rg->p1, "P1 hand changed during P0 draw");
            CHECK((p0_new & st1->hands[1]) == MASK_EMPTY,
                  "P0 replacement overlaps P1 hand");
            CHECK((p0_new & kept0) == kept0, "P0 kept cards changed");
            CHECK(ref_popcount(p0_new) == rg->hand_size,
                  "P0 hand size after draw");
            CHECK(ref_popcount(drawn0) == c0, "P0 draw count != %d", c0);
            CHECK((drawn0 & (kept0 | rg->p1)) == MASK_EMPTY,
                  "P0 drew a kept or blocked card");
            if (c0 == 0)
                CHECK(p0_new == rg->p0, "P0 keep action changed the hand");
            else if (c0 == 1)
            {
                int card = -1;
                mask_t bits = drawn0;
                MASK_FOR_EACH_SET_BIT(bits, bit) { card = bit; }
                CHECK(card >= 0 && !ref_has_card(seen0_cards, card),
                      "P0 draw repeated a card");
                if (card >= 0) seen0_cards |= (1ULL << card);
            }
            else
            {
                int64_t rank = ref_replacement_rank(drawn0, c0, card_index);
                CHECK(rank >= 0 && (uint64_t)rank < expected0 &&
                      seen0 && !seen0[rank],
                      "P0 replacement mask invalid or repeated");
                if (rank >= 0 && (uint64_t)rank < expected0 && seen0)
                    seen0[rank] = 1;
            }

            CHECK(game->current_player(game, p1_state, NULL) == 1,
                  "P1 must act after P0 draw");
            uint64_t key1 = adapter_key(game, p1_state);
            note_p1_key(walk, c0, key1);

            int p1_actions[CFR_MAX_ACTIONS];
            int n1 = game->get_actions(game, p1_state, p1_actions,
                                       CFR_MAX_ACTIONS, NULL);
            CHECK(n1 == rg->action_count[1], "P1 action count %d != %d",
                  n1, rg->action_count[1]);
            for (a1 = 0; a1 < rg->action_count[1] && a1 < n1; ++a1)
            {
                int c1 = ref_popcount(rg->discard[1][a1]);
                mask_t kept1 = ref_kept(rg, 1, a1);
                uint64_t expected1 = ref_draw_outcomes(rg, 1, a1, p0_new);
                int card_index1[MODERN_DECK_SIZE], avail_cards1[MODERN_DECK_SIZE];
                unsigned char *seen1 = NULL;
                uint64_t seen1_cards = 0;
                int avail_n1;
                int available1 = ref_available(rg, 1, a1, p0_new);

                CHECK(p1_actions[a1] == a1, "P1 action labels");
                uint64_t chance1 = game->apply_action(game, p1_state, a1, NULL);
                CHECK(chance1 != 0u, "P1 apply_action returned null");
                if (!chance1) continue;
                CHECK(game->is_chance(game, chance1, NULL) != 0,
                      "P1 action must lead to chance");
                int outcomes1 = game->get_chance_outcomes(game, chance1, NULL);
                CHECK((uint64_t)outcomes1 == expected1,
                      "P1 chance outcomes %d != %llu", outcomes1,
                      (unsigned long long)expected1);
                avail_n1 = prepare_available(card_index1, avail_cards1,
                                             kept1 | p0_new);
                CHECK(avail_n1 == available1,
                      "P1 available card list length %d != %d",
                      avail_n1, available1);
                CHECK(expected1 == ref_binom(available1, c1),
                      "P1 outcome count %llu != C(%d,%d)",
                      (unsigned long long)expected1, available1, c1);
                if (c1 >= 2)
                {
                    seen1 = (unsigned char *)calloc((size_t)expected1, 1u);
                    CHECK(seen1 != NULL,
                          "P1 seen allocation failed for %llu outcomes",
                          (unsigned long long)expected1);
                }
                if (c1 >= 2 && !seen1)
                {
                    game->release_state(game, chance1, NULL);
                    continue;
                }

                for (int o1 = 0; o1 < outcomes1; ++o1)
                {
                    uint64_t term = game->apply_chance(game, chance1, o1, NULL);
                    CHECK(term != 0u, "P1 apply_chance returned null");
                    if (!term) continue;
                    pe_draw_cfr_state_t *st = (pe_draw_cfr_state_t *)(uintptr_t)term;
                    mask_t p0_final = st->hands[0];
                    mask_t p1_final = st->hands[1];
                    mask_t drawn1 = p1_final & ~kept1;
                    CHECK(game->is_terminal(game, term, NULL) != 0,
                          "P1 draw must lead to terminal");
                    CHECK(p0_final == p0_new, "P0 hand changed during P1 draw");
                    CHECK((p0_final & p1_final) == MASK_EMPTY,
                          "P1 replacement overlaps P0 hand");
                    CHECK((p1_final & kept1) == kept1, "P1 kept cards changed");
                    CHECK(ref_popcount(p1_final) == rg->hand_size,
                          "P1 hand size after draw");
                    CHECK(ref_popcount(drawn1) == c1, "P1 draw count != %d", c1);
                    CHECK((drawn1 & (kept1 | p0_new)) == MASK_EMPTY,
                          "P1 drew a kept or blocked card");
                    if (c1 == 0)
                        CHECK(p1_final == rg->p1, "P1 keep action changed hand");
                    else if (c1 == 1)
                    {
                        int card = -1;
                        mask_t bits = drawn1;
                        MASK_FOR_EACH_SET_BIT(bits, bit) { card = bit; }
                        CHECK(card >= 0 && !ref_has_card(seen1_cards, card),
                              "P1 draw repeated a card");
                        if (card >= 0) seen1_cards |= (1ULL << card);
                    }
                    else
                    {
                        int64_t rank = ref_replacement_rank(drawn1, c1, card_index1);
                        CHECK(rank >= 0 && (uint64_t)rank < expected1 &&
                              seen1 && !seen1[rank],
                              "P1 replacement mask invalid or repeated");
                        if (rank >= 0 && (uint64_t)rank < expected1 && seen1)
                            seen1[rank] = 1;
                    }
                    double u0 = game->get_utility(game, term, 0, NULL);
                    double expected_u0 = ref_showdown_u0(rg, p0_final, p1_final);
                    CHECK(fabs(u0 - expected_u0) < 1e-12,
                          "terminal payoff %.6f != independent %.6f",
                          u0, expected_u0);
                    if (check_zero_sum_all || walk->counts[a0][a1] == 0)
                    {
                        double u1 = game->get_utility(game, term, 1, NULL);
                        CHECK(fabs(u0 + u1) < 1e-12,
                              "terminal payoffs do not sum to zero");
                    }
                    walk->sums[a0][a1] += u0;
                    walk->counts[a0][a1]++;
                    game->release_state(game, term, NULL);
                }
                if (c1 == 1)
                    CHECK(mask_popcount(seen1_cards) == avail_n1 && outcomes1 > 0,
                          "P1 one-card draw visited %d of %d cards",
                          mask_popcount(seen1_cards), avail_n1);
                free(seen1);
                game->release_state(game, chance1, NULL);
            }
            game->release_state(game, p1_state, NULL);
        }
        if (c0 == 1)
            CHECK(mask_popcount(seen0_cards) == avail_n && outcomes0 > 0,
                  "P0 one-card draw visited %d of %d cards",
                  mask_popcount(seen0_cards), avail_n);
        free(seen0);
        game->release_state(game, chance0, NULL);
    }

    for (int c = 0; c <= rg->hand_size; ++c)
    {
        int reachable = 0;
        for (a0 = 0; a0 < rg->action_count[0]; ++a0)
            if (walk->p0_discard_count[a0] == c) reachable = 1;
        if (reachable)
            CHECK(walk->p1_key_seen[c], "P1 infoset key missing for count %d", c);
        for (int d = c + 1; d <= rg->hand_size; ++d)
            if (reachable && walk->p1_key_seen[d])
                CHECK(walk->p1_key[c] != walk->p1_key[d],
                      "P1 infoset key ignores public discard counts %d/%d", c, d);
    }
}

static void run_draw_case_ref(const ref_draw_t *input, int td27_lower_better,
                              int cfr_iterations, const char *name)
{
    ref_draw_t rg = *input;
    prod_terminal_ctx_t term_ctx;
    pe_draw_cfr_config_t config;
    cfr_game_t game;
    pe_draw_cfr_state_t state;
    adapter_walk_t walk;
    cfr_storage_t *storage;
    cfr_config_t cfg;
    double returned_expl;
    double pair_expected[REF_MAX_ACTIONS][REF_MAX_ACTIONS];
    double x[REF_MAX_ACTIONS], x_avg[REF_MAX_ACTIONS];
    double q[REF_MAX_COUNTS][REF_MAX_ACTIONS];
    double q_avg[REF_MAX_COUNTS][REF_MAX_ACTIONS];
    double value, br0, br1, nashconv;
    double prod_br0, prod_br1;
    int a0, a1, c;
    int observed_counts[REF_MAX_COUNTS];
    int observed_count_n = 0;
    uint64_t lp_cols = 1u;
    double *matrix = NULL, *transpose = NULL, lp_value = 0.0;

    CHECK(rg.action_count[0] >= 1 && rg.action_count[0] <= REF_MAX_ACTIONS,
          "%s: bad P0 action count", name);
    CHECK(rg.action_count[1] >= 1 && rg.action_count[1] <= REF_MAX_ACTIONS,
          "%s: bad P1 action count", name);
    CHECK(ref_popcount(rg.p0) == rg.hand_size, "%s: bad P0 hand", name);
    CHECK(ref_popcount(rg.p1) == rg.hand_size, "%s: bad P1 hand", name);
    CHECK((rg.p0 & rg.p1) == MASK_EMPTY, "%s: hands overlap", name);
    for (a0 = 0; a0 < rg.action_count[0]; ++a0)
        CHECK((rg.discard[0][a0] & ~rg.p0) == MASK_EMPTY,
              "%s: P0 action %d discards a card outside its hand", name, a0);
    for (a1 = 0; a1 < rg.action_count[1]; ++a1)
        CHECK((rg.discard[1][a1] & ~rg.p1) == MASK_EMPTY,
              "%s: P1 action %d discards a card outside its hand", name, a1);

    term_ctx.variant = rg.variant;
    term_ctx.td27_lower_better = td27_lower_better;
    memset(&config, 0, sizeof(config));
    config.variant = rg.variant;
    config.player0_hand = rg.p0;
    config.player1_hand = rg.p1;
    config.action_count[0] = rg.action_count[0];
    config.action_count[1] = rg.action_count[1];
    for (a0 = 0; a0 < rg.action_count[0]; ++a0)
        config.discard_actions[0][a0] = rg.discard[0][a0];
    for (a1 = 0; a1 < rg.action_count[1]; ++a1)
        config.discard_actions[1][a1] = rg.discard[1][a1];
    config.terminal_value = prod_terminal_value;
    config.terminal_user_data = &term_ctx;
    CHECK(pe_draw_cfr_build_game(&config, &game, &state) == 0,
          "%s: build failed", name);

    walk_draw_adapter(&game, &state, &rg, &walk, cfr_iterations > 0);

    memset(pair_expected, 0, sizeof(pair_expected));
    for (a0 = 0; a0 < rg.action_count[0]; ++a0)
        for (a1 = 0; a1 < rg.action_count[1]; ++a1)
        {
            double average = walk.counts[a0][a1] > 0
                                 ? walk.sums[a0][a1] / (double)walk.counts[a0][a1]
                                 : 0.0;
            CHECK(walk.counts[a0][a1] > 0,
                  "%s: action pair (%d,%d) has no terminal leaves",
                  name, a0, a1);
            CHECK(isfinite(average),
                  "%s: action pair (%d,%d) average is not finite", name, a0, a1);
            /* The walk checked every terminal leaf against the independent
             * evaluator and every replacement subset is covered once.  For
             * the bounded DCFR games, also rebuild the matrix independently
             * as a cross-check; for the large 0..N menus the per-leaf check
             * already covers every entry without a second full enumeration. */
            if (cfr_iterations > 0)
            {
                double expected = ref_pair_expected(&rg, a0, a1);
                CHECK(fabs(average - expected) < 1e-12,
                      "%s: action pair (%d,%d) average %.12f != reference %.12f",
                      name, a0, a1, average, expected);
                pair_expected[a0][a1] = expected;
            }
            else
            {
                pair_expected[a0][a1] = average;
            }
        }

    memset(x, 0, sizeof(x));
    memset(q, 0, sizeof(q));
    {
        double sum = 0.0;
        for (a0 = 0; a0 < rg.action_count[0]; ++a0)
        {
            x[a0] = 1.0 + (double)((a0 * 7 + 3) % 5);
            sum += x[a0];
        }
        for (a0 = 0; a0 < rg.action_count[0]; ++a0) x[a0] /= sum;
    }
    for (c = 0; c <= rg.hand_size; ++c)
    {
        double sum = 0.0;
        for (a1 = 0; a1 < rg.action_count[1]; ++a1)
        {
            q[c][a1] = 1.0 + (double)((c * 5 + a1 * 3 + 1) % 5);
            sum += q[c][a1];
        }
        for (a1 = 0; a1 < rg.action_count[1]; ++a1)
            q[c][a1] /= sum;
    }

    /* Fixed behavioral strategy: exact BRs from reference vs production. */
    double ref_v, ref_br0, ref_br1;
    ref_strategy_metrics(&rg, x, q, pair_expected, &ref_v, &ref_br0, &ref_br1);
    (void)ref_v;
    storage = cfr_storage_create();
    CHECK(storage != NULL, "%s: storage allocation failed", name);
    if (!storage) return;
    CHECK(cfr_storage_set_locked_strategy(storage, walk.p0_key, x,
                                          rg.action_count[0]) == 0,
          "%s: cannot lock P0 policy", name);
    for (c = 0; c <= rg.hand_size; ++c)
        if (walk.p1_key_seen[c])
            CHECK(cfr_storage_set_locked_strategy(storage, walk.p1_key[c], q[c],
                                                  rg.action_count[1]) == 0,
                  "%s: cannot lock P1 count-%d policy", name, c);
    prod_br0 = cfr_best_response_value_infoset(&game, storage, 0, NULL);
    prod_br1 = cfr_best_response_value_infoset(&game, storage, 1, NULL);
    CHECK(fabs(prod_br0 - ref_br0) < 1e-9, "%s: BR0 %.12f != %.12f",
          name, prod_br0, ref_br0);
    CHECK(fabs(prod_br1 - ref_br1) < 1e-9, "%s: BR1 %.12f != %.12f",
          name, prod_br1, ref_br1);
    cfr_storage_destroy(storage);

    /* Matrix of P0 actions x P1 pure plans over the observed counts. */
    for (a0 = 0; a0 < rg.action_count[0]; ++a0)
    {
        int obs = ref_popcount(rg.discard[0][a0]);
        int seen = 0;
        for (int i = 0; i < observed_count_n; ++i)
            if (observed_counts[i] == obs) seen = 1;
        if (!seen && observed_count_n < REF_MAX_COUNTS)
            observed_counts[observed_count_n++] = obs;
    }
    for (int i = 0; i < observed_count_n; ++i)
        lp_cols *= (uint64_t)rg.action_count[1];
    CHECK(lp_cols >= 1u && lp_cols <= (uint64_t)REF_MAX_LP_COLS,
          "%s: LP column count %llu out of range", name,
          (unsigned long long)lp_cols);
    if (lp_cols < 1u || lp_cols > (uint64_t)REF_MAX_LP_COLS)
        lp_cols = 1u;
    matrix = (double *)calloc((size_t)rg.action_count[0] * (size_t)lp_cols,
                              sizeof(double));
    transpose = (double *)calloc((size_t)lp_cols * (size_t)rg.action_count[0],
                                 sizeof(double));
    CHECK(matrix != NULL && transpose != NULL, "%s: LP buffer allocation failed", name);
    if (!matrix || !transpose)
    {
        free(matrix);
        free(transpose);
        return;
    }
    for (a0 = 0; a0 < rg.action_count[0]; ++a0)
    {
        int obs = ref_popcount(rg.discard[0][a0]);
        int ci = 0;
        for (int i = 0; i < observed_count_n; ++i)
            if (observed_counts[i] == obs) ci = i;
        for (uint64_t col = 0; col < lp_cols; ++col)
        {
            uint64_t tmp = col;
            int chosen[REF_MAX_COUNTS] = {0};
            for (int i = 0; i < observed_count_n; ++i)
            {
                chosen[i] = (int)(tmp % (uint64_t)rg.action_count[1]);
                tmp /= (uint64_t)rg.action_count[1];
            }
            matrix[(size_t)a0 * (size_t)lp_cols + (size_t)col] =
                pair_expected[a0][chosen[ci]];
        }
    }
    for (uint64_t col = 0; col < lp_cols; ++col)
        for (a0 = 0; a0 < rg.action_count[0]; ++a0)
            transpose[(size_t)col * (size_t)rg.action_count[0] + (size_t)a0] =
                matrix[(size_t)a0 * (size_t)lp_cols + (size_t)col];

    /* Production solve against the independent exact oracle and matrix LP. */
    if (cfr_iterations > 0)
    {
        storage = cfr_storage_create();
        CHECK(storage != NULL, "%s: second storage allocation failed", name);
        if (!storage)
        {
            free(matrix);
            free(transpose);
            return;
        }
        memset(&cfg, 0, sizeof(cfg));
        cfg.max_iterations = cfr_iterations;
        cfg.enable_dcfr = 1;
        cfg.dcfr_alpha = 1.5;
        cfg.dcfr_beta = 0.0;
        cfg.dcfr_gamma = 2.0;
        returned_expl = cfr_solve(&game, storage, &cfg, NULL);
        memset(x_avg, 0, sizeof(x_avg));
        memset(q_avg, 0, sizeof(q_avg));
        cfr_storage_get_avg_strategy(storage, walk.p0_key, rg.action_count[0], x_avg);
        for (c = 0; c <= rg.hand_size; ++c)
            if (walk.p1_key_seen[c])
                cfr_storage_get_avg_strategy(storage, walk.p1_key[c],
                                             rg.action_count[1], q_avg[c]);
        ref_strategy_metrics(&rg, x_avg, q_avg, pair_expected, &value, &br0, &br1);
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
        cfr_storage_destroy(storage);
    }

    int lp_status = seqform_lp_solve(transpose, (int)lp_cols,
                                     rg.action_count[0], &lp_value, NULL, NULL);
    CHECK(lp_status == 0, "%s: matrix-game LP failed (%d)", name, lp_status);
    if (cfr_iterations > 0)
    {
        CHECK(fabs(value - lp_value) < 5e-2,
              "%s: policy value %.6f != LP value %.6f", name, value, lp_value);
        printf("%-24s actions=%dx%d LP=%+.4f value=%+.4f NashConv=%.6f\n",
               name, rg.action_count[0], rg.action_count[1],
               lp_value, value, nashconv);
    }
    else
    {
        double simple;
        if (rg.action_count[0] == 1)
        {
            simple = matrix[0];
            for (uint64_t col = 1; col < lp_cols; ++col)
                if (matrix[col] < simple) simple = matrix[col];
            CHECK(fabs(lp_value - simple) < 1e-9,
                  "%s: LP %.9f != independent value %.9f", name, lp_value, simple);
        }
        else if (lp_cols == 1u)
        {
            simple = matrix[0];
            for (a0 = 1; a0 < rg.action_count[0]; ++a0)
                if (matrix[(size_t)a0 * (size_t)lp_cols] > simple)
                    simple = matrix[(size_t)a0 * (size_t)lp_cols];
            CHECK(fabs(lp_value - simple) < 1e-9,
                  "%s: LP %.9f != independent value %.9f", name, lp_value, simple);
        }
        printf("%-24s actions=%dx%d LP=%+.4f (exact walk/BR, no DCFR)\n",
               name, rg.action_count[0], rg.action_count[1], lp_value);
    }
    free(matrix);
    free(transpose);
}

static void run_draw_case(pe_draw_variant_t variant, int hand_size,
                          const char *p0_text, const char *p1_text,
                          const char *discard0_text, const char *discard1_text,
                          int td27_lower_better, const char *name)
{
    ref_draw_t rg;
    memset(&rg, 0, sizeof(rg));
    rg.variant = variant;
    rg.hand_size = hand_size;
    rg.p0 = mask_of(p0_text);
    rg.p1 = mask_of(p1_text);
    rg.action_count[0] = 2;
    rg.action_count[1] = 2;
    rg.discard[0][0] = MASK_EMPTY;
    rg.discard[0][1] = mask_of(discard0_text);
    rg.discard[1][0] = MASK_EMPTY;
    rg.discard[1][1] = mask_of(discard1_text);
    CHECK(ref_popcount(rg.discard[0][1]) == 1,
          "%s: P0 discard must be one card", name);
    CHECK(ref_popcount(rg.discard[1][1]) == 1,
          "%s: P1 discard must be one card", name);
    run_draw_case_ref(&rg, td27_lower_better, CFR_ITERATIONS, name);
}

/* One seat gets an action menu with every discard count 0..hand_size; the
 * other seat stands pat with a single action.  This keeps the exact walk
 * feasible for large discards while covering the full 0..N range and the
 * public count keys for every count. */
static void run_discard_range_case(pe_draw_variant_t variant, int hand_size,
                                   const char *p0_text, const char *p1_text,
                                   int drawer, int max_discard,
                                   int td27_lower_better, const char *name)
{
    ref_draw_t rg;
    int k;
    memset(&rg, 0, sizeof(rg));
    rg.variant = variant;
    rg.hand_size = hand_size;
    rg.p0 = mask_of(p0_text);
    rg.p1 = mask_of(p1_text);
    for (int player = 0; player < 2; ++player)
    {
        mask_t hand = (player == 0) ? rg.p0 : rg.p1;
        if (player != drawer)
        {
            rg.action_count[player] = 1;
            rg.discard[player][0] = MASK_EMPTY;
            continue;
        }
        int cards[MODERN_DECK_SIZE];
        int n = 0;
        mask_t bits = hand;
        MASK_FOR_EACH_SET_BIT(bits, card) { cards[n++] = card; }
        CHECK(max_discard >= 0 && max_discard <= hand_size,
              "%s: max discard %d out of range", name, max_discard);
        rg.action_count[player] = max_discard + 1;
        for (k = 0; k <= max_discard; ++k)
        {
            mask_t d = MASK_EMPTY;
            for (int i = 0; i < k; ++i)
                d = mask_set(d, cards[i]);
            rg.discard[player][k] = d;
        }
    }
    run_draw_case_ref(&rg, td27_lower_better, 0, name);
}

/* A five-card discard has C(47,5) = 1,533,939 replacement outcomes per
 * seat.  Walking every leaf through the allocating adapter is too slow under
 * ASan, so this case checks the exact action/chance shape and a deterministic
 * sample of outcomes through the adapter, including the first and last
 * outcomes and the independent terminal payoff. */
static void run_full_discard_case(pe_draw_variant_t variant,
                                     const char *p0_text, const char *p1_text,
                                     int drawer, const char *name)
{
    ref_draw_t rg;
    prod_terminal_ctx_t term_ctx;
    pe_draw_cfr_config_t config;
    cfr_game_t game;
    pe_draw_cfr_state_t state;
    uint64_t expected = ref_binom(47, 5);
    const uint64_t sample[] = {
        0u, 1u, 2u, 3u, 17u, 12345u, 100000u,
        383484u, 766969u, 1200000u, 1533936u, 1533937u, 1533938u
    };
    uint64_t seen_sample[sizeof(sample) / sizeof(sample[0])];
    int seen_n = 0;
    int a0, a1;

    memset(&rg, 0, sizeof(rg));
    rg.variant = variant;
    rg.hand_size = 5;
    rg.p0 = mask_of(p0_text);
    rg.p1 = mask_of(p1_text);
    for (int player = 0; player < 2; ++player)
    {
        mask_t hand = (player == 0) ? rg.p0 : rg.p1;
        rg.action_count[player] = (player == drawer) ? 2 : 1;
        rg.discard[player][0] = MASK_EMPTY;
        rg.discard[player][1] = (player == drawer) ? hand : MASK_EMPTY;
    }
    CHECK(ref_popcount(rg.p0) == 5 && ref_popcount(rg.p1) == 5,
          "%s: bad starting hand", name);
    CHECK((rg.p0 & rg.p1) == MASK_EMPTY, "%s: hands overlap", name);
    CHECK(drawer == 0 || drawer == 1, "%s: bad drawer", name);
    CHECK(expected == 1533939u, "%s: C(47,5) constant", name);

    term_ctx.variant = rg.variant;
    term_ctx.td27_lower_better = 1;
    memset(&config, 0, sizeof(config));
    config.variant = rg.variant;
    config.player0_hand = rg.p0;
    config.player1_hand = rg.p1;
    config.action_count[0] = rg.action_count[0];
    config.action_count[1] = rg.action_count[1];
    for (a0 = 0; a0 < rg.action_count[0]; ++a0)
        config.discard_actions[0][a0] = rg.discard[0][a0];
    for (a1 = 0; a1 < rg.action_count[1]; ++a1)
        config.discard_actions[1][a1] = rg.discard[1][a1];
    config.terminal_value = prod_terminal_value;
    config.terminal_user_data = &term_ctx;
    if (pe_draw_cfr_build_game(&config, &game, &state) != 0)
    {
        CHECK(0, "%s: build failed", name);
        return;
    }

    uint64_t root = (uint64_t)(uintptr_t)&state;
    CHECK(game.current_player(&game, root, NULL) == 0, "%s: root player", name);

    if (drawer == 0)
    {
        int root_actions[CFR_MAX_ACTIONS];
        int n0 = game.get_actions(&game, root, root_actions, CFR_MAX_ACTIONS, NULL);
        CHECK(n0 == 2, "%s: P0 action count %d", name, n0);
        uint64_t chance0 = game.apply_action(&game, root, 1, NULL);
        CHECK(chance0 != 0u, "%s: P0 full discard rejected", name);
        if (!chance0) return;
        int outcomes0 = game.get_chance_outcomes(&game, chance0, NULL);
        CHECK((uint64_t)outcomes0 == expected,
              "%s: P0 full discard outcomes %d != %llu", name, outcomes0,
              (unsigned long long)expected);
        CHECK((uint64_t)outcomes0 == ref_draw_outcomes(&rg, 0, 1, rg.p1),
              "%s: P0 full discard count disagrees with reference", name);
        for (size_t s = 0; s < sizeof(sample) / sizeof(sample[0]); ++s)
        {
            uint64_t outcome = sample[s];
            int duplicate = 0;
            for (int k = 0; k < seen_n; ++k)
                if (seen_sample[k] == outcome) duplicate = 1;
            if (duplicate || outcome >= expected) continue;
            seen_sample[seen_n++] = outcome;

            uint64_t p1_state = game.apply_chance(&game, chance0, (int)outcome, NULL);
            CHECK(p1_state != 0u, "%s: P0 sample outcome %llu failed", name,
                  (unsigned long long)outcome);
            if (!p1_state) continue;
            pe_draw_cfr_state_t *st1 = (pe_draw_cfr_state_t *)(uintptr_t)p1_state;
            mask_t p0_new = st1->hands[0];
            CHECK(st1->hands[1] == rg.p1, "%s: P1 hand changed in P0 draw", name);
            CHECK(mask_popcount(p0_new) == 5, "%s: P0 hand size", name);
            CHECK((p0_new & rg.p1) == MASK_EMPTY, "%s: P0 overlaps P1", name);
            CHECK(game.current_player(&game, p1_state, NULL) == 1,
                  "%s: P1 must act after P0 draw", name);
            int p1_actions[CFR_MAX_ACTIONS];
            int n1 = game.get_actions(&game, p1_state, p1_actions,
                                      CFR_MAX_ACTIONS, NULL);
            CHECK(n1 == 1, "%s: P1 action count %d", name, n1);
            uint64_t chance1 = game.apply_action(&game, p1_state, 0, NULL);
            CHECK(chance1 != 0u, "%s: P1 stand pat rejected", name);
            if (!chance1)
            {
                game.release_state(&game, p1_state, NULL);
                continue;
            }
            CHECK(game.get_chance_outcomes(&game, chance1, NULL) == 1,
                  "%s: P1 stand pat must have one outcome", name);
            uint64_t term = game.apply_chance(&game, chance1, 0, NULL);
            CHECK(term != 0u, "%s: P1 stand pat apply failed", name);
            if (term)
            {
                CHECK(game.is_terminal(&game, term, NULL) != 0,
                      "%s: sample must be terminal", name);
                double u0 = game.get_utility(&game, term, 0, NULL);
                double u1 = game.get_utility(&game, term, 1, NULL);
                double expected_u0 = ref_showdown_u0(&rg, p0_new, rg.p1);
                CHECK(fabs(u0 - expected_u0) < 1e-12,
                      "%s: sample payoff %.6f != %.6f", name, u0, expected_u0);
                CHECK(fabs(u0 + u1) < 1e-12,
                      "%s: sample payoffs do not sum to zero", name);
                game.release_state(&game, term, NULL);
            }
            game.release_state(&game, chance1, NULL);
            game.release_state(&game, p1_state, NULL);
        }
        game.release_state(&game, chance0, NULL);
        printf("%-24s actions=2x1 exact outcomes=%llu sampled=%d\n",
               name, (unsigned long long)expected, seen_n);
    }
    else
    {
        int root_actions[CFR_MAX_ACTIONS];
        int n0 = game.get_actions(&game, root, root_actions, CFR_MAX_ACTIONS, NULL);
        CHECK(n0 == 1, "%s: P0 stand pat action count %d", name, n0);
        uint64_t chance0 = game.apply_action(&game, root, 0, NULL);
        CHECK(chance0 != 0u, "%s: P0 stand pat rejected", name);
        if (!chance0) return;
        CHECK(game.get_chance_outcomes(&game, chance0, NULL) == 1,
              "%s: P0 stand pat must have one outcome", name);
        uint64_t p1_state = game.apply_chance(&game, chance0, 0, NULL);
        CHECK(p1_state != 0u, "%s: P0 stand pat apply failed", name);
        if (!p1_state)
        {
            game.release_state(&game, chance0, NULL);
            return;
        }
        int p1_actions[CFR_MAX_ACTIONS];
        int n1 = game.get_actions(&game, p1_state, p1_actions,
                                  CFR_MAX_ACTIONS, NULL);
        CHECK(n1 == 2, "%s: P1 action count %d", name, n1);
        uint64_t chance1 = game.apply_action(&game, p1_state, 1, NULL);
        CHECK(chance1 != 0u, "%s: P1 full discard rejected", name);
        if (!chance1)
        {
            game.release_state(&game, p1_state, NULL);
            game.release_state(&game, chance0, NULL);
            return;
        }
        int outcomes1 = game.get_chance_outcomes(&game, chance1, NULL);
        CHECK((uint64_t)outcomes1 == expected,
              "%s: P1 full discard outcomes %d != %llu", name, outcomes1,
              (unsigned long long)expected);
        CHECK((uint64_t)outcomes1 == ref_draw_outcomes(&rg, 1, 1, rg.p0),
              "%s: P1 full discard count disagrees with reference", name);
        for (size_t s = 0; s < sizeof(sample) / sizeof(sample[0]); ++s)
        {
            uint64_t outcome = sample[s];
            int duplicate = 0;
            for (int k = 0; k < seen_n; ++k)
                if (seen_sample[k] == outcome) duplicate = 1;
            if (duplicate || outcome >= expected) continue;
            seen_sample[seen_n++] = outcome;

            uint64_t term = game.apply_chance(&game, chance1, (int)outcome, NULL);
            CHECK(term != 0u, "%s: P1 sample outcome %llu failed", name,
                  (unsigned long long)outcome);
            if (!term) continue;
            pe_draw_cfr_state_t *st = (pe_draw_cfr_state_t *)(uintptr_t)term;
            mask_t p1_new = st->hands[1];
            CHECK(st->hands[0] == rg.p0, "%s: P0 hand changed in P1 draw", name);
            CHECK(mask_popcount(p1_new) == 5, "%s: P1 hand size", name);
            CHECK((p1_new & rg.p0) == MASK_EMPTY, "%s: P1 overlaps P0", name);
            CHECK(game.is_terminal(&game, term, NULL) != 0,
                  "%s: P1 sample must be terminal", name);
            double u0 = game.get_utility(&game, term, 0, NULL);
            double u1 = game.get_utility(&game, term, 1, NULL);
            double expected_u0 = ref_showdown_u0(&rg, rg.p0, p1_new);
            CHECK(fabs(u0 - expected_u0) < 1e-12,
                  "%s: P1 sample payoff %.6f != %.6f", name, u0, expected_u0);
            CHECK(fabs(u0 + u1) < 1e-12,
                  "%s: P1 sample payoffs do not sum to zero", name);
            game.release_state(&game, term, NULL);
        }
        game.release_state(&game, chance1, NULL);
        game.release_state(&game, p1_state, NULL);
        game.release_state(&game, chance0, NULL);
        printf("%-24s actions=1x2 exact outcomes=%llu sampled=%d\n",
               name, (unsigned long long)expected, seen_n);
    }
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

    /* Bounded two-action games: several hands, ties, and DCFR convergence. */
    run_draw_case(PE_DRAW_BADUGI, 4, "As2d7c7h", "KsQdJc9h", "7h", "9h", 0,
                  "badugi exact HU");
    run_draw_case(PE_DRAW_BADUGI, 4, "As2d3h4c", "Ah2c3s4d", "4c", "4d", 0,
                  "badugi tie hand");
    run_draw_case(PE_DRAW_BADUGI, 4, "2s3d5h7c", "AhAdKcQd", "7c", "Qd", 0,
                  "badugi second hand");
    run_draw_case(PE_DRAW_TRIPLE_DRAW_27, 5, "2s3d4c5hKs", "2h3c4d6s8h",
                  "Ks", "8h", td27_lower_better, "27 triple-draw exact HU");
    run_draw_case(PE_DRAW_TRIPLE_DRAW_27, 5, "2s3d4c5h7s", "2h3c4d5s7h",
                  "7s", "7h", td27_lower_better, "27 tie hand");
    run_draw_case(PE_DRAW_TRIPLE_DRAW_27, 5, "2s3d4c6h8s", "3c4d5h6s7c",
                  "8s", "7c", td27_lower_better, "27 second hand");
    run_draw_case(PE_DRAW_SINGLE_DRAW_27, 5, "2s3d4c5hKs", "2h3c4d6s8h",
                  "Ks", "8h", td27_lower_better, "27 single-draw exact HU");
    run_draw_case(PE_DRAW_SINGLE_DRAW_27, 5, "2s3d4c5h7s", "2h3c4d5s7h",
                  "7s", "7h", td27_lower_better, "27 single-draw tie");
    run_draw_case(PE_DRAW_SINGLE_DRAW_HIGH, 5, "AsKdQcJh9s", "AdKcQsJd8h",
                  "9s", "8h", 0, "5-card high exact HU");
    run_draw_case(PE_DRAW_SINGLE_DRAW_HIGH, 5, "AsAdKcQdJh", "AhAcKsQsJs",
                  "Jh", "Js", 0, "5-card high tie");
    run_draw_case(PE_DRAW_SINGLE_DRAW_HIGH, 5, "As2d3c4h6s", "KdQcJh9s8d",
                  "6s", "8d", 0, "5-card high second hand");
    run_draw_case(PE_DRAW_TRIPLE_DRAW_A5, 5, "As2d3c4h5s", "Ah2c3s4d6h",
                  "5s", "6h", 1, "a5 triple-draw exact HU");
    run_draw_case(PE_DRAW_TRIPLE_DRAW_A5, 5, "As2d3c4h5s", "Ah2c3s4d5h",
                  "5s", "5h", 1, "a5 tie hand");
    run_draw_case(PE_DRAW_TRIPLE_DRAW_A5, 5, "As2d3c4hKs", "Ah2c3s4dQh",
                  "Ks", "Qh", 1, "a5 second hand");

    /* Discard sizes 0..4 for each seat in turn, with the other seat standing
     * pat; the exact walk covers every replacement combination. */
    run_discard_range_case(PE_DRAW_BADUGI, 4, "As2d7c7h", "KsQdJc9h", 0, 4, 0,
                           "badugi P0 discards 0..4");
    run_discard_range_case(PE_DRAW_BADUGI, 4, "As2d7c7h", "KsQdJc9h", 1, 4, 0,
                           "badugi P1 discards 0..4");
    run_discard_range_case(PE_DRAW_TRIPLE_DRAW_27, 5, "2s3d4c5hKs",
                           "2h3c4d6s8h", 0, 4, td27_lower_better,
                           "27 P0 discards 0..4");
    run_discard_range_case(PE_DRAW_TRIPLE_DRAW_27, 5, "2s3d4c5hKs",
                           "2h3c4d6s8h", 1, 4, td27_lower_better,
                           "27 P1 discards 0..4");
    run_discard_range_case(PE_DRAW_SINGLE_DRAW_27, 5, "2s3d4c5hKs",
                           "2h3c4d6s8h", 0, 4, td27_lower_better,
                           "27 single P0 discards 0..4");
    run_discard_range_case(PE_DRAW_SINGLE_DRAW_27, 5, "2s3d4c5hKs",
                           "2h3c4d6s8h", 1, 4, td27_lower_better,
                           "27 single P1 discards 0..4");
    run_discard_range_case(PE_DRAW_SINGLE_DRAW_HIGH, 5, "AsKdQcJh9s",
                           "AdKcQsJd8h", 0, 4, 0,
                           "5-card high P0 discards 0..4");
    run_discard_range_case(PE_DRAW_SINGLE_DRAW_HIGH, 5, "AsKdQcJh9s",
                           "AdKcQsJd8h", 1, 4, 0,
                           "5-card high P1 discards 0..4");
    run_discard_range_case(PE_DRAW_TRIPLE_DRAW_A5, 5, "As2d3c4hKs",
                           "Ah2c3s4dQh", 0, 4, 1,
                           "a5 P0 discards 0..4");
    run_discard_range_case(PE_DRAW_TRIPLE_DRAW_A5, 5, "As2d3c4hKs",
                           "Ah2c3s4dQh", 1, 4, 1,
                           "a5 P1 discards 0..4");
    run_full_discard_case(PE_DRAW_TRIPLE_DRAW_27, "2s3d4c5hKs",
                          "2h3c4d6s8h", 0, "27 P0 discards all 5");
    run_full_discard_case(PE_DRAW_TRIPLE_DRAW_27, "2s3d4c5hKs",
                          "2h3c4d6s8h", 1, "27 P1 discards all 5");
    run_full_discard_case(PE_DRAW_SINGLE_DRAW_27, "2s3d4c5hKs",
                          "2h3c4d6s8h", 0, "27 single P0 all 5");
    run_full_discard_case(PE_DRAW_SINGLE_DRAW_27, "2s3d4c5hKs",
                          "2h3c4d6s8h", 1, "27 single P1 all 5");
    run_full_discard_case(PE_DRAW_SINGLE_DRAW_HIGH, "AsKdQcJh9s",
                          "AdKcQsJd8h", 0, "5-card high P0 all 5");
    run_full_discard_case(PE_DRAW_SINGLE_DRAW_HIGH, "AsKdQcJh9s",
                          "AdKcQsJd8h", 1, "5-card high P1 all 5");
    run_full_discard_case(PE_DRAW_TRIPLE_DRAW_A5, "As2d3c4hKs",
                          "Ah2c3s4dQh", 0, "a5 P0 discards all 5");
    run_full_discard_case(PE_DRAW_TRIPLE_DRAW_A5, "As2d3c4hKs",
                          "Ah2c3s4dQh", 1, "a5 P1 discards all 5");

    if (g_failures != 0)
    {
        fprintf(stderr, "%d failure(s)\n", g_failures);
        return 1;
    }
    puts("Draw exact HU oracle tests passed");
    return 0;
}
