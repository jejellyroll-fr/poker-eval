/**
 * test_low_eval.c
 *
 * Tests for low evaluation functions to improve code coverage.
 * Tests 2-7 lowball (Kansas City) and A-5 low evaluators.
 */

#include "unity.h"
#include <stdio.h>
#include <poker_eval/core/poker_defs.h>
#include <poker_eval/core/eval.h>
#include <poker_eval/core/low_eval.h>
#include <poker_eval/deck/deck_std.h>
#include <poker_eval/games/eval_low.h>
#include <poker_eval/games/eval_low27.h>
#include <poker_eval/games/eval_low8.h>

void setUp(void) {}
void tearDown(void) {}

/* Helper to add card to mask */
static void add_card(StdDeck_CardMask *mask, int rank, int suit) {
  StdDeck_CardMask_SET(*mask, StdDeck_MAKE_CARD(rank, suit));
}

/* Test: 2-7 Lowball best hand (7-5-4-3-2) */
static void test_lowball27_best_hand(void) {
  StdDeck_CardMask hand;
  StdDeck_CardMask_RESET(hand);

  /* 7-5-4-3-2 off-suit = best 2-7 low */
  add_card(&hand, StdDeck_Rank_7, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_5, StdDeck_Suit_HEARTS);
  add_card(&hand, StdDeck_Rank_4, StdDeck_Suit_CLUBS);
  add_card(&hand, StdDeck_Rank_3, StdDeck_Suit_DIAMONDS);
  add_card(&hand, StdDeck_Rank_2, StdDeck_Suit_SPADES);

  HandVal value = StdDeck_Lowball27_EVAL_N(hand, 5);
  TEST_ASSERT_TRUE(value > 0);
  TEST_ASSERT_EQUAL_INT(StdRules_HandType_NOPAIR, HandVal_HANDTYPE(value));
}

/* Test: 2-7 Lowball pair (bad hand in lowball) */
static void test_lowball27_pair(void) {
  StdDeck_CardMask hand;
  StdDeck_CardMask_RESET(hand);

  /* Pair of 2s */
  add_card(&hand, StdDeck_Rank_2, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_2, StdDeck_Suit_HEARTS);
  add_card(&hand, StdDeck_Rank_5, StdDeck_Suit_CLUBS);
  add_card(&hand, StdDeck_Rank_7, StdDeck_Suit_DIAMONDS);
  add_card(&hand, StdDeck_Rank_8, StdDeck_Suit_SPADES);

  HandVal value = StdDeck_Lowball27_EVAL_N(hand, 5);
  TEST_ASSERT_EQUAL_INT(StdRules_HandType_ONEPAIR, HandVal_HANDTYPE(value));
}

/* Test: 2-7 Lowball two pair */
static void test_lowball27_two_pair(void) {
  StdDeck_CardMask hand;
  StdDeck_CardMask_RESET(hand);

  /* Two pair */
  add_card(&hand, StdDeck_Rank_2, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_2, StdDeck_Suit_HEARTS);
  add_card(&hand, StdDeck_Rank_3, StdDeck_Suit_CLUBS);
  add_card(&hand, StdDeck_Rank_3, StdDeck_Suit_DIAMONDS);
  add_card(&hand, StdDeck_Rank_8, StdDeck_Suit_SPADES);

  HandVal value = StdDeck_Lowball27_EVAL_N(hand, 5);
  TEST_ASSERT_EQUAL_INT(StdRules_HandType_TWOPAIR, HandVal_HANDTYPE(value));
}

/* Test: 2-7 Lowball trips */
static void test_lowball27_trips(void) {
  StdDeck_CardMask hand;
  StdDeck_CardMask_RESET(hand);

  /* Three of a kind */
  add_card(&hand, StdDeck_Rank_4, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_4, StdDeck_Suit_HEARTS);
  add_card(&hand, StdDeck_Rank_4, StdDeck_Suit_CLUBS);
  add_card(&hand, StdDeck_Rank_7, StdDeck_Suit_DIAMONDS);
  add_card(&hand, StdDeck_Rank_8, StdDeck_Suit_SPADES);

  HandVal value = StdDeck_Lowball27_EVAL_N(hand, 5);
  TEST_ASSERT_EQUAL_INT(StdRules_HandType_TRIPS, HandVal_HANDTYPE(value));
}

/* Test: 2-7 Lowball straight (bad hand in 2-7) */
static void test_lowball27_straight(void) {
  StdDeck_CardMask hand;
  StdDeck_CardMask_RESET(hand);

  /* 6-high straight */
  add_card(&hand, StdDeck_Rank_6, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_5, StdDeck_Suit_HEARTS);
  add_card(&hand, StdDeck_Rank_4, StdDeck_Suit_CLUBS);
  add_card(&hand, StdDeck_Rank_3, StdDeck_Suit_DIAMONDS);
  add_card(&hand, StdDeck_Rank_2, StdDeck_Suit_SPADES);

  HandVal value = StdDeck_Lowball27_EVAL_N(hand, 5);
  TEST_ASSERT_EQUAL_INT(StdRules_HandType_STRAIGHT, HandVal_HANDTYPE(value));
}

/* Test: 2-7 Lowball flush (bad hand in 2-7) */
static void test_lowball27_flush(void) {
  StdDeck_CardMask hand;
  StdDeck_CardMask_RESET(hand);

  /* All spades, no straight */
  add_card(&hand, StdDeck_Rank_7, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_5, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_4, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_3, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_2, StdDeck_Suit_SPADES);

  HandVal value = StdDeck_Lowball27_EVAL_N(hand, 5);
  /* Flush beats straight beat, but in lowball this is actually a straight
   * flush! */
  TEST_ASSERT_TRUE(HandVal_HANDTYPE(value) >= StdRules_HandType_FLUSH);
}

/* Test: 2-7 Lowball full house */
static void test_lowball27_full_house(void) {
  StdDeck_CardMask hand;
  StdDeck_CardMask_RESET(hand);

  /* Full house: 333-22 */
  add_card(&hand, StdDeck_Rank_3, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_3, StdDeck_Suit_HEARTS);
  add_card(&hand, StdDeck_Rank_3, StdDeck_Suit_CLUBS);
  add_card(&hand, StdDeck_Rank_2, StdDeck_Suit_DIAMONDS);
  add_card(&hand, StdDeck_Rank_2, StdDeck_Suit_SPADES);

  HandVal value = StdDeck_Lowball27_EVAL_N(hand, 5);
  TEST_ASSERT_EQUAL_INT(StdRules_HandType_FULLHOUSE, HandVal_HANDTYPE(value));
}

/* Test: 2-7 Lowball quads */
static void test_lowball27_quads(void) {
  StdDeck_CardMask hand;
  StdDeck_CardMask_RESET(hand);

  /* Four of a kind */
  add_card(&hand, StdDeck_Rank_4, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_4, StdDeck_Suit_HEARTS);
  add_card(&hand, StdDeck_Rank_4, StdDeck_Suit_CLUBS);
  add_card(&hand, StdDeck_Rank_4, StdDeck_Suit_DIAMONDS);
  add_card(&hand, StdDeck_Rank_8, StdDeck_Suit_SPADES);

  HandVal value = StdDeck_Lowball27_EVAL_N(hand, 5);
  TEST_ASSERT_EQUAL_INT(StdRules_HandType_QUADS, HandVal_HANDTYPE(value));
}

/* Test: 2-7 Lowball with 7 cards */
static void test_lowball27_seven_cards(void) {
  StdDeck_CardMask hand;
  StdDeck_CardMask_RESET(hand);

  /* 7 cards - should pick best 5 */
  add_card(&hand, StdDeck_Rank_7, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_5, StdDeck_Suit_HEARTS);
  add_card(&hand, StdDeck_Rank_4, StdDeck_Suit_CLUBS);
  add_card(&hand, StdDeck_Rank_3, StdDeck_Suit_DIAMONDS);
  add_card(&hand, StdDeck_Rank_2, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_ACE, StdDeck_Suit_HEARTS);
  add_card(&hand, StdDeck_Rank_KING, StdDeck_Suit_CLUBS);

  HandVal value = StdDeck_Lowball27_EVAL_N(hand, 7);
  TEST_ASSERT_TRUE(value > 0);
}

/* Test: A-5 Low best hand (wheel A-2-3-4-5) */
static void test_low_a5_wheel(void) {
  StdDeck_CardMask hand;
  StdDeck_CardMask_RESET(hand);

  /* Wheel: A-2-3-4-5 = best A-5 low */
  add_card(&hand, StdDeck_Rank_ACE, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_2, StdDeck_Suit_HEARTS);
  add_card(&hand, StdDeck_Rank_3, StdDeck_Suit_CLUBS);
  add_card(&hand, StdDeck_Rank_4, StdDeck_Suit_DIAMONDS);
  add_card(&hand, StdDeck_Rank_5, StdDeck_Suit_SPADES);

  LowHandVal value = StdDeck_Lowball_EVAL(hand, 5);
  TEST_ASSERT_TRUE(value != LowHandVal_NOTHING);
}

/* Test: A-5 8-or-better qualifying */
static void test_low8_qualifying(void) {
  StdDeck_CardMask hand;
  StdDeck_CardMask_RESET(hand);

  /* 8-low qualifying: A-2-4-5-8 */
  add_card(&hand, StdDeck_Rank_ACE, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_2, StdDeck_Suit_HEARTS);
  add_card(&hand, StdDeck_Rank_4, StdDeck_Suit_CLUBS);
  add_card(&hand, StdDeck_Rank_5, StdDeck_Suit_DIAMONDS);
  add_card(&hand, StdDeck_Rank_8, StdDeck_Suit_SPADES);

  LowHandVal value = StdDeck_Lowball8_EVAL(hand, 5);
  TEST_ASSERT_TRUE(value != LowHandVal_NOTHING);
}

/* Test: A-5 8-or-better non-qualifying */
static void test_low8_non_qualifying(void) {
  StdDeck_CardMask hand;
  StdDeck_CardMask_RESET(hand);

  /* 9-low doesn't qualify for 8-or-better: A-2-4-5-9 */
  add_card(&hand, StdDeck_Rank_ACE, StdDeck_Suit_SPADES);
  add_card(&hand, StdDeck_Rank_2, StdDeck_Suit_HEARTS);
  add_card(&hand, StdDeck_Rank_4, StdDeck_Suit_CLUBS);
  add_card(&hand, StdDeck_Rank_5, StdDeck_Suit_DIAMONDS);
  add_card(&hand, StdDeck_Rank_9, StdDeck_Suit_SPADES);

  LowHandVal value = StdDeck_Lowball8_EVAL(hand, 5);
  TEST_ASSERT_EQUAL(LowHandVal_NOTHING, value);
}

/* Test: Hand comparison - 7-low beats 8-low in 2-7 */
static void test_lowball27_comparison(void) {
  StdDeck_CardMask hand1, hand2;

  /* Hand 1: 7-5-4-3-2 (better) */
  StdDeck_CardMask_RESET(hand1);
  add_card(&hand1, StdDeck_Rank_7, StdDeck_Suit_SPADES);
  add_card(&hand1, StdDeck_Rank_5, StdDeck_Suit_HEARTS);
  add_card(&hand1, StdDeck_Rank_4, StdDeck_Suit_CLUBS);
  add_card(&hand1, StdDeck_Rank_3, StdDeck_Suit_DIAMONDS);
  add_card(&hand1, StdDeck_Rank_2, StdDeck_Suit_SPADES);

  /* Hand 2: 8-5-4-3-2 (worse) */
  StdDeck_CardMask_RESET(hand2);
  add_card(&hand2, StdDeck_Rank_8, StdDeck_Suit_SPADES);
  add_card(&hand2, StdDeck_Rank_5, StdDeck_Suit_HEARTS);
  add_card(&hand2, StdDeck_Rank_4, StdDeck_Suit_CLUBS);
  add_card(&hand2, StdDeck_Rank_3, StdDeck_Suit_DIAMONDS);
  add_card(&hand2, StdDeck_Rank_2, StdDeck_Suit_HEARTS);

  HandVal val1 = StdDeck_Lowball27_EVAL_N(hand1, 5);
  HandVal val2 = StdDeck_Lowball27_EVAL_N(hand2, 5);

  /* In 2-7, lower cards are better, so val1 should be LESS than val2 */
  /* Both are no-pair, so we compare by top card */
  TEST_ASSERT_TRUE(val1 < val2);
}

/* Aces are high in 2-7, including when all five ranks share a suit. */
static void test_lowball27_ace_wheel(void) {
  for (int suit = 0; suit < StdDeck_Suit_COUNT; ++suit) {
    StdDeck_CardMask suited;
    StdDeck_CardMask_RESET(suited);
    add_card(&suited, StdDeck_Rank_ACE, suit);
    for (int rank = StdDeck_Rank_2; rank <= StdDeck_Rank_5; ++rank)
      add_card(&suited, rank, suit);
    TEST_ASSERT_EQUAL_INT(StdRules_HandType_FLUSH,
        HandVal_HANDTYPE(StdDeck_Lowball27_EVAL_N(suited, 5)));
    TEST_ASSERT_EQUAL_INT(StdRules_HandType_STFLUSH,
        HandVal_HANDTYPE(StdDeck_StdRules_EVAL_N(suited, 5)));
  }

  StdDeck_CardMask wheel, pair, straight;
  StdDeck_CardMask_RESET(wheel);
  add_card(&wheel, StdDeck_Rank_ACE, StdDeck_Suit_SPADES);
  add_card(&wheel, StdDeck_Rank_2, StdDeck_Suit_DIAMONDS);
  add_card(&wheel, StdDeck_Rank_3, StdDeck_Suit_CLUBS);
  add_card(&wheel, StdDeck_Rank_4, StdDeck_Suit_HEARTS);
  add_card(&wheel, StdDeck_Rank_5, StdDeck_Suit_SPADES);
  StdDeck_CardMask_RESET(pair);
  add_card(&pair, StdDeck_Rank_KING, StdDeck_Suit_CLUBS);
  add_card(&pair, StdDeck_Rank_KING, StdDeck_Suit_DIAMONDS);
  add_card(&pair, StdDeck_Rank_3, StdDeck_Suit_HEARTS);
  add_card(&pair, StdDeck_Rank_4, StdDeck_Suit_SPADES);
  add_card(&pair, StdDeck_Rank_6, StdDeck_Suit_SPADES);
  StdDeck_CardMask_RESET(straight);
  for (int rank = StdDeck_Rank_2; rank <= StdDeck_Rank_6; ++rank)
    add_card(&straight, rank, StdDeck_Suit_HEARTS);
  TEST_ASSERT_EQUAL_INT(StdRules_HandType_NOPAIR,
      HandVal_HANDTYPE(StdDeck_Lowball27_EVAL_N(wheel, 5)));
  TEST_ASSERT_EQUAL_INT(StdRules_HandType_STRAIGHT,
      HandVal_HANDTYPE(StdDeck_StdRules_EVAL_N(wheel, 5)));
  TEST_ASSERT_EQUAL_INT(StdRules_HandType_STFLUSH,
      HandVal_HANDTYPE(StdDeck_Lowball27_EVAL_N(straight, 5)));
  TEST_ASSERT_TRUE(pe_eval_low_27(wheel) < pe_eval_low_27(pair));
}

/* Independent classifier using rank frequencies and ordinary adjacency.
 * Rank indices run from deuce through ace, so the wheel is not consecutive. */
static int low27_reference_category(const int cards[5]) {
  int ranks[StdDeck_Rank_COUNT] = {0};
  int flush = 1, distinct = 0, pairs = 0, trips = 0, quads = 0;
  int first = StdDeck_Rank_COUNT, last = -1;
  for (int i = 0; i < 5; ++i) {
    int rank = StdDeck_RANK(cards[i]);
    ++ranks[rank];
    if (StdDeck_SUIT(cards[i]) != StdDeck_SUIT(cards[0])) flush = 0;
    if (rank < first) first = rank;
    if (rank > last) last = rank;
  }
  for (int rank = 0; rank < StdDeck_Rank_COUNT; ++rank) {
    distinct += ranks[rank] != 0;
    pairs += ranks[rank] == 2;
    trips += ranks[rank] == 3;
    quads += ranks[rank] == 4;
  }
  int straight = distinct == 5 && last - first == 4;
  if (straight && flush) return StdRules_HandType_STFLUSH;
  if (quads) return StdRules_HandType_QUADS;
  if (trips && pairs) return StdRules_HandType_FULLHOUSE;
  if (flush) return StdRules_HandType_FLUSH;
  if (straight) return StdRules_HandType_STRAIGHT;
  if (trips) return StdRules_HandType_TRIPS;
  if (pairs == 2) return StdRules_HandType_TWOPAIR;
  if (pairs == 1) return StdRules_HandType_ONEPAIR;
  return StdRules_HandType_NOPAIR;
}

static void test_lowball27_exhaustive_categories(void) {
  unsigned counts[9] = {0};
  const unsigned expected[9] = {
      1303560, 1098240, 123552, 54912, 9180, 5112, 3744, 624, 36
  };
  for (int a = 0; a < 48; ++a)
    for (int b = a + 1; b < 49; ++b)
      for (int c = b + 1; c < 50; ++c)
        for (int d = c + 1; d < 51; ++d)
          for (int e = d + 1; e < 52; ++e) {
            int cards[5] = {a, b, c, d, e};
            StdDeck_CardMask hand;
            StdDeck_CardMask_RESET(hand);
            for (int i = 0; i < 5; ++i) StdDeck_CardMask_SET(hand, cards[i]);
            int category = low27_reference_category(cards);
            int native = HandVal_HANDTYPE(StdDeck_Lowball27_EVAL_N(hand, 5));
            int public_category = HandVal_HANDTYPE(pe_eval_low_27(hand));
            if (category != native || category != public_category) {
              char message[128];
              snprintf(message, sizeof(message),
                  "cards %d,%d,%d,%d,%d: expected %d, native %d, public %d",
                  a, b, c, d, e, category, native, public_category);
              TEST_FAIL_MESSAGE(message);
            }
            ++counts[category];
          }
  for (int category = 0; category < 9; ++category)
    TEST_ASSERT_EQUAL_UINT(expected[category], counts[category]);
}

/* Check the public best-of path against explicit five-card subsets. */
static void test_lowball27_best_of_six_and_seven(void) {
  unsigned state = 756;
  for (int n = 6; n <= 7; ++n) {
    for (int trial = 0; trial < 2000; ++trial) {
      int cards[7], used[52] = {0};
      StdDeck_CardMask hand;
      StdDeck_CardMask_RESET(hand);
      for (int i = 0; i < n; ++i) {
        int card;
        do {
          state = 1664525u * state + 1013904223u;
          card = (int)((state >> 8) % 52);
        } while (used[card]);
        used[card] = 1;
        cards[i] = card;
        StdDeck_CardMask_SET(hand, card);
      }
      HandVal best = (HandVal)~0u;
      for (int a = 0; a < n - 4; ++a)
        for (int b = a + 1; b < n - 3; ++b)
          for (int c = b + 1; c < n - 2; ++c)
            for (int d = c + 1; d < n - 1; ++d)
              for (int e = d + 1; e < n; ++e) {
                StdDeck_CardMask five;
                StdDeck_CardMask_RESET(five);
                StdDeck_CardMask_SET(five, cards[a]);
                StdDeck_CardMask_SET(five, cards[b]);
                StdDeck_CardMask_SET(five, cards[c]);
                StdDeck_CardMask_SET(five, cards[d]);
                StdDeck_CardMask_SET(five, cards[e]);
                HandVal value = StdDeck_Lowball27_EVAL_N(five, 5);
                if (value < best) best = value;
              }
      TEST_ASSERT_EQUAL_UINT32(best, pe_eval_low_27(hand));
    }
  }
}

int main(void) {
  UNITY_BEGIN();

  /* 2-7 Lowball tests */
  RUN_TEST(test_lowball27_best_hand);
  RUN_TEST(test_lowball27_pair);
  RUN_TEST(test_lowball27_two_pair);
  RUN_TEST(test_lowball27_trips);
  RUN_TEST(test_lowball27_straight);
  RUN_TEST(test_lowball27_flush);
  RUN_TEST(test_lowball27_full_house);
  RUN_TEST(test_lowball27_quads);
  RUN_TEST(test_lowball27_seven_cards);

  /* A-5 low tests */
  RUN_TEST(test_low_a5_wheel);
  RUN_TEST(test_low8_qualifying);
  RUN_TEST(test_low8_non_qualifying);

  /* Comparisons */
  RUN_TEST(test_lowball27_comparison);
  RUN_TEST(test_lowball27_ace_wheel);
  RUN_TEST(test_lowball27_exhaustive_categories);
  RUN_TEST(test_lowball27_best_of_six_and_seven);

  return UNITY_END();
}
