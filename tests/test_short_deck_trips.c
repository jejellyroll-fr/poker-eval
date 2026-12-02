#include "unity.h"

#include <poker_eval/core/poker_defs.h>
#include <poker_eval/deck/deck_short.h>
#include <poker_eval/deck/deck_std.h>
#include <poker_eval/games/eval_short.h>
#include <poker_eval/equity/RangeEquity.h>

void setUp(void) {}
void tearDown(void) {}

typedef struct shortdeck_showdown_case {
    int hero_ranks[2];
    int hero_suits[2];
    int villain_ranks[2];
    int villain_suits[2];
    int board_ranks[5];
    int board_suits[5];
} shortdeck_showdown_case_t;

static const shortdeck_showdown_case_t cases[] = {
    /* AsAd vs KcKs on 6s7d9h8cAc: trips beat the A-6-7-8-9 board straight. */
    {{StdDeck_Rank_ACE, StdDeck_Rank_ACE},
     {StdDeck_Suit_SPADES, StdDeck_Suit_DIAMONDS},
     {StdDeck_Rank_KING, StdDeck_Rank_KING},
     {StdDeck_Suit_CLUBS, StdDeck_Suit_SPADES},
     {StdDeck_Rank_6, StdDeck_Rank_7, StdDeck_Rank_9, StdDeck_Rank_8, StdDeck_Rank_ACE},
     {StdDeck_Suit_SPADES, StdDeck_Suit_DIAMONDS, StdDeck_Suit_HEARTS,
      StdDeck_Suit_CLUBS, StdDeck_Suit_CLUBS}},
    /* AsAd vs 9c9d on Ac6s7d8c9h: aces beat nines over the board straight. */
    {{StdDeck_Rank_ACE, StdDeck_Rank_ACE},
     {StdDeck_Suit_SPADES, StdDeck_Suit_DIAMONDS},
     {StdDeck_Rank_9, StdDeck_Rank_9},
     {StdDeck_Suit_CLUBS, StdDeck_Suit_DIAMONDS},
     {StdDeck_Rank_ACE, StdDeck_Rank_6, StdDeck_Rank_7, StdDeck_Rank_8, StdDeck_Rank_9},
     {StdDeck_Suit_CLUBS, StdDeck_Suit_SPADES, StdDeck_Suit_DIAMONDS,
      StdDeck_Suit_CLUBS, StdDeck_Suit_HEARTS}},
    /* AsAd vs KcKs on 6s7d9h8cAh: trips beat the board straight. */
    {{StdDeck_Rank_ACE, StdDeck_Rank_ACE},
     {StdDeck_Suit_SPADES, StdDeck_Suit_DIAMONDS},
     {StdDeck_Rank_KING, StdDeck_Rank_KING},
     {StdDeck_Suit_CLUBS, StdDeck_Suit_SPADES},
     {StdDeck_Rank_6, StdDeck_Rank_7, StdDeck_Rank_9, StdDeck_Rank_8, StdDeck_Rank_ACE},
     {StdDeck_Suit_SPADES, StdDeck_Suit_DIAMONDS, StdDeck_Suit_HEARTS,
      StdDeck_Suit_CLUBS, StdDeck_Suit_HEARTS}},
    /* 7c7s vs KcKs on 6s7d9h8cTd: the standard evaluator picks the 6-T straight. */
    {{StdDeck_Rank_7, StdDeck_Rank_7},
     {StdDeck_Suit_CLUBS, StdDeck_Suit_SPADES},
     {StdDeck_Rank_KING, StdDeck_Rank_KING},
     {StdDeck_Suit_CLUBS, StdDeck_Suit_SPADES},
     {StdDeck_Rank_6, StdDeck_Rank_7, StdDeck_Rank_9, StdDeck_Rank_8, StdDeck_Rank_TEN},
     {StdDeck_Suit_SPADES, StdDeck_Suit_DIAMONDS, StdDeck_Suit_HEARTS,
      StdDeck_Suit_CLUBS, StdDeck_Suit_DIAMONDS}},
    /* AsAd vs KcKs on Ac6s7d8cKd: trips over trips, with no straight. */
    {{StdDeck_Rank_ACE, StdDeck_Rank_ACE},
     {StdDeck_Suit_SPADES, StdDeck_Suit_DIAMONDS},
     {StdDeck_Rank_KING, StdDeck_Rank_KING},
     {StdDeck_Suit_CLUBS, StdDeck_Suit_SPADES},
     {StdDeck_Rank_ACE, StdDeck_Rank_6, StdDeck_Rank_7, StdDeck_Rank_8, StdDeck_Rank_KING},
     {StdDeck_Suit_CLUBS, StdDeck_Suit_SPADES, StdDeck_Suit_DIAMONDS,
      StdDeck_Suit_CLUBS, StdDeck_Suit_DIAMONDS}}
};

static void add_card(StdDeck_CardMask *mask, int rank, int suit)
{
    StdDeck_CardMask_SET(*mask, StdDeck_MAKE_CARD(rank, suit));
}

static void build_hand(const shortdeck_showdown_case_t *test_case,
                       int player,
                       ShortDeck_CardMask *hand)
{
    ShortDeck_CardMask_RESET(*hand);
    for (int i = 0; i < 2; ++i)
    {
        int rank = player == 0 ? test_case->hero_ranks[i] : test_case->villain_ranks[i];
        int suit = player == 0 ? test_case->hero_suits[i] : test_case->villain_suits[i];
        ShortDeck_CardMask_SET(*hand, ShortDeck_MAKE_CARD(rank, suit));
    }
    for (int i = 0; i < 5; ++i)
        ShortDeck_CardMask_SET(*hand,
                               ShortDeck_MAKE_CARD(test_case->board_ranks[i],
                                                   test_case->board_suits[i]));
}

static void test_trips_win_over_straights_in_reported_boards(void)
{
    for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i)
    {
        ShortDeck_CardMask hero, villain;
        build_hand(&cases[i], 0, &hero);
        build_hand(&cases[i], 1, &villain);

        HandVal hero_value = ShortDeck_ShortRules_EVAL_N(hero, 7);
        HandVal villain_value = ShortDeck_ShortRules_EVAL_N(villain, 7);

        TEST_ASSERT_EQUAL_INT(ShortRules_HandType_TRIPS, HandVal_HANDTYPE(hero_value));
        TEST_ASSERT_GREATER_THAN_UINT32(villain_value, hero_value);
    }
}

static void test_flop_equity_matches_short_deck_reference(void)
{
    StdDeck_CardMask hero, villain, board, dead;
    enum_result_t exact, monte_carlo;
    PlayerRange ranges[2];

    StdDeck_CardMask_RESET(hero);
    add_card(&hero, StdDeck_Rank_ACE, StdDeck_Suit_SPADES);
    add_card(&hero, StdDeck_Rank_ACE, StdDeck_Suit_DIAMONDS);
    StdDeck_CardMask_RESET(villain);
    add_card(&villain, StdDeck_Rank_KING, StdDeck_Suit_CLUBS);
    add_card(&villain, StdDeck_Rank_KING, StdDeck_Suit_SPADES);
    StdDeck_CardMask_RESET(board);
    add_card(&board, StdDeck_Rank_6, StdDeck_Suit_SPADES);
    add_card(&board, StdDeck_Rank_7, StdDeck_Suit_DIAMONDS);
    add_card(&board, StdDeck_Rank_9, StdDeck_Suit_HEARTS);
    StdDeck_CardMask_RESET(dead);

    ranges[0] = (PlayerRange){.hand_masks = &hero, .weights = NULL, .count = 1,
                              .total_weight = 1.0};
    ranges[1] = (PlayerRange){.hand_masks = &villain, .weights = NULL, .count = 1,
                              .total_weight = 1.0};
    enumResultClear(&exact);
    enumResultClear(&monte_carlo);

    TEST_ASSERT_EQUAL_INT(1, CalculateEquityForRanges(
        game_sdholdem, ranges, 2, board, dead, 2, false, 0, 0, &exact));
    TEST_ASSERT_EQUAL_INT(1, CalculateEquityForRanges(
        game_sdholdem, ranges, 2, board, dead, 2, true, 400000, 0, &monte_carlo));
    TEST_ASSERT_DOUBLE_WITHIN(0.0001, 0.8547, exact.ev[0]);
    TEST_ASSERT_DOUBLE_WITHIN(0.005, exact.ev[0], monte_carlo.ev[0]);
    TEST_ASSERT_DOUBLE_WITHIN(0.005, exact.ev[1], monte_carlo.ev[1]);

    enumResultFree(&exact);
    enumResultFree(&monte_carlo);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_trips_win_over_straights_in_reported_boards);
    RUN_TEST(test_flop_equity_matches_short_deck_reference);
    return UNITY_END();
}
