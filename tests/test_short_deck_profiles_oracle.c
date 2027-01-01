/* Independent Short Deck oracle. All rules are expressed in ranks and suits.
 * No evaluator tables, category maps, or production comparisons are used to
 * derive the expected result. The public HandVal wire layout is decoded by
 * packing the independently derived ranks in its documented nibble order.
 */
#include "unity.h"
#include <poker_eval/core/poker_defs.h>
#include <poker_eval/core/pcg_rng.h>
#include <poker_eval/deck/deck_short.h>
#include <poker_eval/games/shortdeck_profiles.h>
#include <poker_eval/equity/RangeEquity.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <math.h>
#include <stdlib.h>

void setUp(void) {}
void tearDown(void) {}

/* Card ID is suit * 9 + (rank - 6), independently of the library masks. */
static int rank_of(int card) { return 6 + card % 9; }
static int suit_of(int card) { return card / 9; }

static ShortDeck_CardMask mask_of(const int *cards, int n)
{
    ShortDeck_CardMask mask;
    ShortDeck_CardMask_RESET(mask);
    for (int i = 0; i < n; ++i)
        ShortDeck_CardMask_SET(mask, ShortDeck_MAKE_CARD(rank_of(cards[i]) - 2,
                                                        suit_of(cards[i])));
    return mask;
}

static uint32_t pack(int category, const int *ranks, int n)
{
    uint32_t value = (uint32_t)category << 24;
    for (int i = 0; i < n; ++i)
        value |= (uint32_t)(ranks[i] - 2) << (16 - 4 * i);
    return value;
}

/* Return the exact public HandVal layout for one five-card hand. */
static uint32_t oracle_five(const int *cards, int trips_first)
{
    int counts[15] = {0}, distinct = 0, hi = 0, lo = 15;
    int flush = 1, suit = suit_of(cards[0]), straight = 0;
    for (int i = 0; i < 5; ++i) {
        int r = rank_of(cards[i]);
        ++counts[r];
        if (suit_of(cards[i]) != suit) flush = 0;
    }
    for (int r = 6; r <= 14; ++r) {
        if (counts[r]) {
            ++distinct;
            if (r < lo) lo = r;
            hi = r;
        }
    }
    if (distinct == 5 && hi - lo == 4) straight = hi;
    /* A-6-7-8-9 is the lowest straight, and has nine as its top card. */
    if (distinct == 5 && counts[14] && counts[6] && counts[7] &&
        counts[8] && counts[9]) straight = 9;

    int groups[5] = {0}, ng = 0;
    /* Multiplicity descending, then rank descending, gives all kickers. */
    for (int multiplicity = 4; multiplicity >= 1; --multiplicity)
        for (int r = 14; r >= 6; --r)
            if (counts[r] == multiplicity) groups[ng++] = r;
    int straight_cat = trips_first ? 3 : 4;
    int trips_cat = trips_first ? 4 : 3;
    if (flush && straight) return pack(8, &straight, 1);
    if (counts[groups[0]] == 4) return pack(7, groups, 2);
    if (flush) return pack(6, groups, 5);
    if (counts[groups[0]] == 3 && counts[groups[1]] == 2)
        return pack(5, groups, 2);
    if (straight && (!trips_first || counts[groups[0]] != 3))
        return pack(straight_cat, &straight, 1);
    if (counts[groups[0]] == 3) return pack(trips_cat, groups, 3);
    if (straight) return pack(straight_cat, &straight, 1);
    if (counts[groups[0]] == 2 && counts[groups[1]] == 2)
        return pack(2, groups, 3);
    if (counts[groups[0]] == 2) return pack(1, groups, 4);
    return pack(0, groups, 5);
}

static uint32_t oracle_best(const int *cards, int n, int trips_first)
{
    uint32_t best = 0;
    for (int a = 0; a < n-4; ++a)
    for (int b = a+1; b < n-3; ++b)
    for (int c = b+1; c < n-2; ++c)
    for (int d = c+1; d < n-1; ++d)
    for (int e = d+1; e < n; ++e) {
        int five[] = {cards[a], cards[b], cards[c], cards[d], cards[e]};
        uint32_t value = oracle_five(five, trips_first);
        if (value > best) best = value;
    }
    return best;
}

static shortdeck_profile_t profile(int trips_first)
{
    return trips_first ? PE_SD_TRIPS_FIRST_V1 : PE_SD_STRAIGHT_FIRST_V1;
}

static void check_hand(const int *cards, int n, int trips_first)
{
    uint32_t expected = oracle_best(cards, n, trips_first);
    HandVal actual = 0;
    int status = pe_shortdeck_evaluate(mask_of(cards, n), n, profile(trips_first), &actual);
    if (status != 0 || actual != expected) {
        char msg[256];
        snprintf(msg, sizeof(msg),
                 "profile=%d n=%d cards=%d,%d,%d,%d,%d,%d,%d status=%d expected=%08x actual=%08x",
                 trips_first, n, cards[0], cards[1], cards[2], cards[3], cards[4],
                 n > 5 ? cards[5] : -1, n > 6 ? cards[6] : -1,
                 status, (unsigned)expected, (unsigned)actual);
        TEST_FAIL_MESSAGE(msg);
    }
}

static void test_exhaustive_five(void)
{
    const unsigned expected_counts[9] = {122400, 193536, 36288, 16128, 6120,
                                         1728, 480, 288, 24};
    unsigned counts[2][9] = {{0}};
    for (int a = 0; a < 32; ++a)
    for (int b = a+1; b < 33; ++b)
    for (int c = b+1; c < 34; ++c)
    for (int d = c+1; d < 35; ++d)
    for (int e = d+1; e < 36; ++e) {
        int cards[] = {a,b,c,d,e};
        for (int trips_first = 0; trips_first <= 1; ++trips_first) {
            uint32_t expected = oracle_five(cards, trips_first);
            int type = (int)(expected >> 24);
            /* Normalize category order to the independent histogram. */
            if (trips_first && type == 3) type = 4;
            else if (trips_first && type == 4) type = 3;
            ++counts[trips_first][type];
            check_hand(cards, 5, trips_first);
        }
    }
    for (int p = 0; p < 2; ++p)
        for (int c = 0; c < 9; ++c)
            TEST_ASSERT_EQUAL_UINT(expected_counts[c], counts[p][c]);
}

static uint32_t next_random(uint32_t *state)
{
    uint32_t x = *state;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    return *state = x;
}

static void test_best_five_of_six_and_seven(void)
{
    /* Fixed seed, unique cards, both orders of the input and both profiles. */
    uint32_t state = 764003u;
    for (int sample = 0; sample < 10000; ++sample) {
        int deck[36], cards[7], reversed[7];
        int n = 6 + sample % 2;
        for (int i = 0; i < 36; ++i) deck[i] = i;
        for (int i = 0; i < n; ++i) {
            int j = i + (int)(next_random(&state) % (uint32_t)(36-i));
            int t = deck[i]; deck[i] = deck[j]; deck[j] = t;
            cards[i] = deck[i];
        }
        for (int i = 0; i < n; ++i) reversed[i] = cards[n-1-i];
        for (int p = 0; p < 2; ++p) {
            check_hand(cards, n, p);
            check_hand(reversed, n, p);
        }
    }
}

static int parse_card(const char *s)
{
    const char *ranks = "6789TJQKA", *suits = "hdcs";
    const char *r = strchr(ranks, s[0]), *u = strchr(suits, s[1]);
    return r && u ? (int)(u-suits)*9 + (int)(r-ranks) : -1;
}

static void test_equity_reference(void)
{
    static const char *hero[] = {"AsAd","AhKh","9c8c"};
    static const char *villain[] = {"KcKs","QsQd","AhKd"};
    static const char *flop[] = {"6s7d9h","JhTh6c","7c6dKh"};
    /* [case][profile: straight-first=0, trips-first=1][W,T,L]. */
    static const unsigned expected[3][2][3] = {
        {{339,24,43},{339,16,51}},
        {{244,0,162},{229,0,177}},
        {{179,0,227},{172,0,234}}
    };
    for (int k = 0; k < 3; ++k) {
        int h[2], v[2], f[3], used[36] = {0}, rest[29], nr = 0;
        for (int i = 0; i < 2; ++i) {
            h[i] = parse_card(hero[k]+2*i); v[i] = parse_card(villain[k]+2*i);
            used[h[i]] = used[v[i]] = 1;
        }
        for (int i = 0; i < 3; ++i) {
            f[i] = parse_card(flop[k]+2*i); used[f[i]] = 1;
        }
        for (int i = 0; i < 36; ++i) if (!used[i]) rest[nr++] = i;
        TEST_ASSERT_EQUAL_INT(29, nr);
        for (int p = 0; p < 2; ++p) {
            unsigned wtl[3] = {0};
            for (int a = 0; a < nr; ++a)
            for (int b = a+1; b < nr; ++b) {
                int hc[] = {h[0],h[1],f[0],f[1],f[2],rest[a],rest[b]};
                int vc[] = {v[0],v[1],f[0],f[1],f[2],rest[a],rest[b]};
                uint32_t hv = oracle_best(hc, 7, p), vv = oracle_best(vc, 7, p);
                ++wtl[hv > vv ? 0 : hv == vv ? 1 : 2];
                check_hand(hc, 7, p);
                check_hand(vc, 7, p);
            }
            for (int i = 0; i < 3; ++i)
                TEST_ASSERT_EQUAL_UINT(expected[k][p][i], wtl[i]);
            ShortDeck_CardMask hands[2] = {mask_of(h,2), mask_of(v,2)};
            ShortDeck_CardMask board = mask_of(f,3), dead;
            ShortDeck_CardMask_RESET(dead);
            for (int reverse = 0; reverse < 2; ++reverse) {
                PlayerRange ranges[] = {
                    {.hand_masks=&hands[reverse], .weights=NULL, .count=1, .total_weight=1},
                    {.hand_masks=&hands[1-reverse], .weights=NULL, .count=1, .total_weight=1}
                };
                enum_result_t result;
                enumResultClear(&result);
                int game = p ? game_sdholdem : game_sdholdem_straight_first;
                ShortDeck_CardMask ordered[2] = {hands[reverse], hands[1-reverse]};
                TEST_ASSERT_EQUAL_INT(0, enumExhaustive(
                    game, ordered, board, dead, 2, 3, 0, &result));
                TEST_ASSERT_EQUAL_UINT(406, result.nsamples);
                TEST_ASSERT_EQUAL_UINT(wtl[reverse ? 2 : 0], result.nwinhi[0]);
                TEST_ASSERT_EQUAL_UINT(wtl[1], result.ntiehi[0]);
                TEST_ASSERT_EQUAL_UINT(wtl[reverse ? 0 : 2], result.nlosehi[0]);
                double ev = (2.0 * wtl[reverse ? 2 : 0] + wtl[1]) / 812.0;
                TEST_ASSERT_DOUBLE_WITHIN(1e-12, ev, result.ev[0] / result.nsamples);
                enumResultFree(&result);
                enumResultClear(&result);
                TEST_ASSERT_EQUAL_INT(1, CalculateEquityForRanges(
                    game, ranges, 2, board, dead, 2, false, 0, 0, &result));
                TEST_ASSERT_EQUAL_UINT(1, result.nsamples);
                TEST_ASSERT_EQUAL_UINT(wtl[reverse ? 2 : 0], result.nwinhi[0]);
                TEST_ASSERT_EQUAL_UINT(wtl[1], result.ntiehi[0]);
                TEST_ASSERT_EQUAL_UINT(wtl[reverse ? 0 : 2], result.nlosehi[0]);
                TEST_ASSERT_DOUBLE_WITHIN(1e-12, ev, result.ev[0]);
                TEST_ASSERT_DOUBLE_WITHIN(1e-12, 1.0-ev, result.ev[1]);
                enumResultFree(&result);
            }
        }
    }
}

static void test_sampled_equity_fixed_seed(void)
{
    /* 100000 samples; bounded variable in [0,1] has variance <= 1/4.
       Six worst-case standard errors give 0.009487, chosen in advance. */
    int h[] = {parse_card("As"),parse_card("Ad")};
    int v[] = {parse_card("Kc"),parse_card("Ks")};
    int f[] = {parse_card("6s"),parse_card("7d"),parse_card("9h")};
    ShortDeck_CardMask hands[] = {mask_of(h,2),mask_of(v,2)};
    ShortDeck_CardMask board = mask_of(f,3), dead;
    ShortDeck_CardMask_RESET(dead);
    PlayerRange ranges[] = {
        {.hand_masks=&hands[0], .weights=NULL, .count=1, .total_weight=1},
        {.hand_masks=&hands[1], .weights=NULL, .count=1, .total_weight=1}
    };
    for (int p = 0; p < 2; ++p) {
        double expected = p ? 347.0/406.0 : 351.0/406.0;
        double previous = 0;
        for (int repeat = 0; repeat < 2; ++repeat) {
            enum_result_t result;
            enumResultClear(&result);
            pe_rng_seed_current(764003);
            TEST_ASSERT_EQUAL_INT(0, enumSample(
                p ? game_sdholdem : game_sdholdem_straight_first,
                hands, board, dead, 2, 3, 100000, 0, &result));
            TEST_ASSERT_EQUAL_UINT(100000, result.nsamples);
            TEST_ASSERT_DOUBLE_WITHIN(0.009487, expected, result.ev[0] / result.nsamples);
            enumResultFree(&result);
            enumResultClear(&result);
            pe_rng_seed_current(764003);
            TEST_ASSERT_EQUAL_INT(1, CalculateEquityForRanges(
                p ? game_sdholdem : game_sdholdem_straight_first,
                ranges, 2, board, dead, 2, true, 100000, 0, &result));
            TEST_ASSERT_EQUAL_UINT(1, result.nsamples);
            TEST_ASSERT_DOUBLE_WITHIN(0.009487, expected, result.ev[0]);
            TEST_ASSERT_DOUBLE_WITHIN(1e-12, 1.0, result.ev[0]+result.ev[1]);
            if (repeat) TEST_ASSERT_DOUBLE_WITHIN(1e-12, previous, result.ev[0]);
            previous = result.ev[0];
            enumResultFree(&result);
        }
    }
}

static void test_selected_suits_and_validation(void)
{
    /* A-6-7-8-9 on the board, plus two eights in the pocket. */
    int cards[] = {parse_card("6s"), parse_card("7d"), parse_card("9h"),
                   parse_card("8c"), parse_card("Ac"), parse_card("8d"),
                   parse_card("8h")};
    for (int a = 0; a < 4; ++a)
    for (int b = 0; b < 4; ++b) if (b != a)
    for (int c = 0; c < 4; ++c) if (c != a && c != b)
    for (int d = 0; d < 4; ++d) if (d != a && d != b && d != c)
    {
        int permutation[] = {a,b,c,d}, permuted[7];
        for (int i = 0; i < 7; ++i)
            permuted[i] = permutation[suit_of(cards[i])] * 9 + cards[i] % 9;
        ShortDeck_CardMask mask = mask_of(permuted, 7);
        for (int p = 0; p < 2; ++p)
        {
            HandVal value, selected_value, repeat_value;
            ShortDeck_CardMask selected, repeat, outside, complement;
            TEST_ASSERT_EQUAL_INT(0, pe_shortdeck_evaluate_best(
                mask, 7, profile(p), &value, &selected));
            TEST_ASSERT_EQUAL_UINT32(oracle_best(cards, 7, p), value);
            TEST_ASSERT_EQUAL_INT(5, StdDeck_numCards(selected));
            StdDeck_CardMask_NOT(complement, mask);
            StdDeck_CardMask_AND(outside, selected, complement);
            TEST_ASSERT_TRUE(StdDeck_CardMask_IS_EMPTY(outside));
            TEST_ASSERT_EQUAL_INT(0, pe_shortdeck_evaluate(
                selected, 5, profile(p), &selected_value));
            TEST_ASSERT_EQUAL_UINT32(value, selected_value);
            TEST_ASSERT_EQUAL_INT(0, pe_shortdeck_evaluate_best(
                mask, 7, profile(p), &repeat_value, &repeat));
            StdDeck_CardMask_AND(outside, selected, repeat);
            TEST_ASSERT_EQUAL_INT(5, StdDeck_numCards(outside));
            TEST_ASSERT_EQUAL_UINT32(value, repeat_value);
        }
    }

    ShortDeck_CardMask mask = mask_of(cards, 7), bad, dead, pockets[2], board;
    HandVal value = 123;
    StdDeck_CardMask_RESET(bad);
    StdDeck_CardMask_SET(bad, StdDeck_MAKE_CARD(StdDeck_Rank_2, 0));
    TEST_ASSERT_EQUAL_INT(-1, pe_shortdeck_validate_cards(bad));
    TEST_ASSERT_EQUAL_INT(-1, pe_shortdeck_evaluate(mask, 4, profile(0), &value));
    TEST_ASSERT_EQUAL_UINT32(123, value);
    TEST_ASSERT_EQUAL_INT(-1, pe_shortdeck_evaluate(mask, 6, profile(0), &value));
    TEST_ASSERT_EQUAL_INT(-1, pe_shortdeck_evaluate(mask, 7, (shortdeck_profile_t)99, &value));
    TEST_ASSERT_EQUAL_INT(-1, pe_shortdeck_evaluate(mask, 7, profile(0), NULL));
    TEST_ASSERT_EQUAL_INT(-1, pe_shortdeck_evaluate_best(mask, 7, profile(0), &value, NULL));

    board = mask_of(cards, 5);
    pockets[0] = mask_of(cards+5, 2);
    int other[] = {parse_card("Ks"), parse_card("Qd")};
    pockets[1] = mask_of(other, 2);
    StdDeck_CardMask_RESET(dead);
    enum_result_t result;
    enumResultClear(&result);
    TEST_ASSERT_EQUAL_INT(0, enumSample(game_sdholdem, pockets, board, dead,
                                       2, 5, 19, 0, &result));
    TEST_ASSERT_EQUAL_UINT(19, result.nsamples);
    enumResultFree(&result);
    enumResultClear(&result);
    /* Historical game accepts a combined exclusion mask. Explicit profiles
     * require dead cards to be disjoint from the known deal. */
    TEST_ASSERT_EQUAL_INT(0, enumExhaustive(game_sdholdem, pockets, board,
                                          pockets[0], 2, 5, 0, &result));
    TEST_ASSERT_EQUAL_INT(1, enumExhaustive(game_sdholdem_straight_first, pockets, board,
                                          pockets[0], 2, 5, 0, &result));
    TEST_ASSERT_EQUAL_INT(1, enumExhaustive(game_sdholdem, pockets, board,
                                          bad, 2, 5, 0, &result));
    TEST_ASSERT_EQUAL_INT(1, enumExhaustive(game_sdholdem, pockets, board,
                                          dead, 2, 4, 0, &result));
    TEST_ASSERT_EQUAL_INT(1, enumSample(game_sdholdem, pockets, board, dead,
                                       2, 5, 0, 0, &result));
    pockets[1] = pockets[0];
    TEST_ASSERT_EQUAL_INT(1, enumExhaustive(game_sdholdem_straight_first,
                                          pockets, board, dead, 2, 5, 0, &result));
    enumResultFree(&result);
}

/* Optional full seven-card campaign. Cache independently calculated five-card
 * values by combinatorial number system index, then enumerate all 21 subsets.
 * Set PE_SHORTDECK_EXHAUSTIVE_SEVEN=1 to enable this longer test. */
static void test_exhaustive_seven(void)
{
    static uint32_t values[2][376992];
    static unsigned choose[37][6];
    unsigned long count = 0;
    for (int n = 0; n <= 36; ++n) {
        choose[n][0] = 1;
        if (n) for (int k = 1; k <= 5; ++k)
            choose[n][k] = choose[n-1][k-1] + choose[n-1][k];
    }
    for (int a=0; a<32; ++a) for (int b=a+1; b<33; ++b)
    for (int c=b+1; c<34; ++c) for (int d=c+1; d<35; ++d)
    for (int e=d+1; e<36; ++e) {
        int cards[] = {a,b,c,d,e};
        unsigned index = choose[a][1]+choose[b][2]+choose[c][3]+choose[d][4]+choose[e][5];
        for (int p=0; p<2; ++p) values[p][index] = oracle_five(cards,p);
    }
    for (int a=0; a<30; ++a) for (int b=a+1; b<31; ++b)
    for (int c=b+1; c<32; ++c) for (int d=c+1; d<33; ++d)
    for (int e=d+1; e<34; ++e) for (int f=e+1; f<35; ++f)
    for (int g=f+1; g<36; ++g) {
        int cards[] = {a,b,c,d,e,f,g};
        uint32_t best[2] = {0,0};
        ShortDeck_CardMask mask = mask_of(cards,7);
        for (int i=0; i<3; ++i) for (int j=i+1; j<4; ++j)
        for (int k=j+1; k<5; ++k) for (int l=k+1; l<6; ++l)
        for (int m=l+1; m<7; ++m) {
            unsigned index = choose[cards[i]][1]+choose[cards[j]][2]+
                choose[cards[k]][3]+choose[cards[l]][4]+choose[cards[m]][5];
            for (int p=0; p<2; ++p)
                if (values[p][index] > best[p]) best[p] = values[p][index];
        }
        for (int p=0; p<2; ++p) {
            HandVal actual = 0;
            if (pe_shortdeck_evaluate(mask,7,profile(p),&actual) || actual != best[p]) {
                char msg[256];
                snprintf(msg,sizeof(msg),"seven-card mismatch profile=%d cards=%d,%d,%d,%d,%d,%d,%d expected=%08x actual=%08x",
                         p,a,b,c,d,e,f,g,(unsigned)best[p],(unsigned)actual);
                TEST_FAIL_MESSAGE(msg);
            }
        }
        ++count;
    }
    TEST_ASSERT_EQUAL_UINT(8347680, count);
    printf("Exhaustive seven-card comparisons per profile: %lu\n",count);
}

static void test_range_entry_points(void)
{
    int h[] = {parse_card("As"), parse_card("Ad")};
    int v[] = {parse_card("Kc"), parse_card("Ks")};
    int f[] = {parse_card("6s"), parse_card("7d"), parse_card("9h")};
    ShortDeck_CardMask hands[] = {mask_of(h, 2), mask_of(v, 2)};
    ShortDeck_CardMask board = mask_of(f, 3), dead;
    ShortDeck_CardMask_RESET(dead);
    PlayerRange ranges[] = {{&hands[0], NULL, 1, 1}, {&hands[1], NULL, 1, 1}};
    double invested[] = {1, 1}, stacks[] = {1, 1};
    MultiwayPotState state = {ranges, stacks, invested, 2};
    MultiwayEquityOptions options = {false, 0, 0};
    MultiwayEquityResult multi;
    enum_result_t result;
    for (int p = 0; p < 2; ++p) {
        enum_game_t game = p ? game_sdholdem : game_sdholdem_straight_first;
        enumResultClear(&result);
        TEST_ASSERT_EQUAL_INT(1, CalculateEquityForRanges(game, ranges, 2, board, dead,
                                                         2, false, 0, 0, &result));
        double expected = p ? 347.0/406 : 351.0/406;
        TEST_ASSERT_DOUBLE_WITHIN(1e-10, expected, result.ev[0]);
        enumResultClear(&result);
        TEST_ASSERT_EQUAL_INT(1, CalculateEquityForRanges_MT(game, ranges, 2, board, dead,
                                                            2, 0, 0, 0, &result, 2));
        TEST_ASSERT_DOUBLE_WITHIN(1e-10, expected, result.ev[0]);
        TEST_ASSERT_EQUAL_INT(1, CalculateMultiwayEquity(game, &state, board, dead, 2, &options, &multi));
        TEST_ASSERT_DOUBLE_WITHIN(1e-10, expected, multi.equity[0]);
    }
    StdDeck_CardMask_RESET(hands[0]);
    StdDeck_CardMask_SET(hands[0], StdDeck_MAKE_CARD(StdDeck_Rank_2, StdDeck_Suit_HEARTS));
    StdDeck_CardMask_SET(hands[0], StdDeck_MAKE_CARD(StdDeck_Rank_ACE, StdDeck_Suit_SPADES));
    TEST_ASSERT_EQUAL_INT(-1, CalculateEquityForRanges(game_sdholdem, ranges, 2, board, dead,
                                                     2, false, 0, 0, &result));
    TEST_ASSERT_EQUAL_INT(-1, CalculateEquityForRanges_MT(game_sdholdem, ranges, 2, board, dead,
                                                        2, 0, 0, 0, &result, 2));
    TEST_ASSERT_EQUAL_INT(-1, CalculateMultiwayEquity(game_sdholdem, &state, board, dead, 2, &options, &multi));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_range_entry_points);
    RUN_TEST(test_exhaustive_five);
    RUN_TEST(test_best_five_of_six_and_seven);
    RUN_TEST(test_equity_reference);
    RUN_TEST(test_sampled_equity_fixed_seed);
    RUN_TEST(test_selected_suits_and_validation);
    if (getenv("PE_SHORTDECK_EXHAUSTIVE_SEVEN")) RUN_TEST(test_exhaustive_seven);
    return UNITY_END();
}
