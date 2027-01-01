/*
 * Test suite for Badugi, Badacey, and Badeucy evaluation
 */

#include <stdio.h>
#include <stdlib.h>
#include <assert.h>
#include <string.h>

#include <poker_eval/games/badugi_eval.h>
#include <poker_eval/games/rules_badugi.h>
#include <poker_eval/deck/deck_std.h>
#include <poker_eval/games/eval_badugi.h>

/* Helper function to create a card mask from individual cards */
static StdDeck_CardMask create_hand(int card1, int card2, int card3, int card4, int card5)
{
    StdDeck_CardMask hand;
    StdDeck_CardMask_RESET(hand);

    if (card1 >= 0)
        StdDeck_CardMask_SET(hand, card1);
    if (card2 >= 0)
        StdDeck_CardMask_SET(hand, card2);
    if (card3 >= 0)
        StdDeck_CardMask_SET(hand, card3);
    if (card4 >= 0)
        StdDeck_CardMask_SET(hand, card4);
    if (card5 >= 0)
        StdDeck_CardMask_SET(hand, card5);

    return hand;
}

/* Helper function to make a card from rank and suit */
static int make_card(int rank, int suit)
{
    return StdDeck_MAKE_CARD(rank, suit);
}

/* Test basic Badugi evaluation */
static void test_badugi_basic(void)
{
    printf("Testing basic Badugi evaluation...\n");

    /* Perfect Badugi: A♠ 2♥ 3♦ 4♣ */
    StdDeck_CardMask hand1 = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_2, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_4, StdDeck_Suit_CLUBS),
        -1);

    BadugiHandVal val1 = StdDeck_BadugiRules_EVAL_4(hand1);
    assert(BadugiHandVal_HANDTYPE(val1) == BadugiRules_HandType_BADUGI);
    (void)val1; /* Suppress unused variable warning */
    printf("✓ Perfect Badugi (A234) recognized\n");

    /* Three-card hand: A♠ 2♥ 3♦ 3♣ (duplicate rank) */
    StdDeck_CardMask hand2 = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_2, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_CLUBS),
        -1);

    BadugiHandVal val2 = StdDeck_BadugiRules_EVAL_4(hand2);
    assert(BadugiHandVal_HANDTYPE(val2) == BadugiRules_HandType_THREE);
    (void)val2; /* Suppress unused variable warning */
    printf("✓ Three-card hand (duplicate rank) recognized\n");

    /* Two-card hand: A♠ 2♥ 3♥ 4♥ (duplicate suits) */
    StdDeck_CardMask hand3 = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_2, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_4, StdDeck_Suit_HEARTS),
        -1);

    BadugiHandVal val3 = StdDeck_BadugiRules_EVAL_4(hand3);
    assert(BadugiHandVal_HANDTYPE(val3) == BadugiRules_HandType_TWO);
    (void)val3; /* Suppress unused variable warning */
    printf("✓ Two-card hand (duplicate suits) recognized\n");

    /* One-card hand: A♠ A♥ A♦ A♣ (all same rank) */
    StdDeck_CardMask hand4 = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_CLUBS),
        -1);

    BadugiHandVal val4 = StdDeck_BadugiRules_EVAL_4(hand4);
    assert(BadugiHandVal_HANDTYPE(val4) == BadugiRules_HandType_ONE);
    (void)val4; /* Suppress unused variable warning */
    printf("✓ One-card hand (all same rank) recognized\n");
}

/* Test Badugi hand comparison */
static void test_badugi_comparison(void)
{
    printf("\nTesting Badugi hand comparison...\n");

    /* A♠ 2♥ 3♦ 4♣ vs A♠ 2♥ 3♦ 5♣ */
    StdDeck_CardMask hand1 = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_2, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_4, StdDeck_Suit_CLUBS),
        -1);

    StdDeck_CardMask hand2 = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_2, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_5, StdDeck_Suit_CLUBS),
        -1);

    BadugiHandVal val1 = StdDeck_BadugiRules_EVAL_4(hand1);
    BadugiHandVal val2 = StdDeck_BadugiRules_EVAL_4(hand2);

    assert(val1 > val2);
    (void)val1;
    (void)val2; /* Suppress unused variable warnings */
    printf("✓ A234 beats A235\n");

    /* Four-card vs three-card */
    StdDeck_CardMask hand3 = create_hand(
        make_card(StdDeck_Rank_KING, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_QUEEN, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_JACK, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_TEN, StdDeck_Suit_CLUBS),
        -1);

    StdDeck_CardMask hand4 = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_2, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_CLUBS),
        -1);

    BadugiHandVal val3 = StdDeck_BadugiRules_EVAL_4(hand3);
    BadugiHandVal val4 = StdDeck_BadugiRules_EVAL_4(hand4);

    assert(val3 > val4);
    (void)val3;
    (void)val4; /* Suppress unused variable warnings */
    printf("✓ Four-card KQJT beats three-card A23\n");

    /* Compare the highest differing card first: six-high beats seven-high. */
    StdDeck_CardMask seven_high = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_2, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_6, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_7, StdDeck_Suit_CLUBS),
        -1);

    StdDeck_CardMask six_high = create_hand(
        make_card(StdDeck_Rank_3, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_4, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_5, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_6, StdDeck_Suit_CLUBS),
        -1);

    BadugiHandVal seven_high_val = StdDeck_BadugiRules_EVAL_4(seven_high);
    BadugiHandVal six_high_val = StdDeck_BadugiRules_EVAL_4(six_high);

    assert(six_high_val > seven_high_val);
    (void)seven_high_val;
    (void)six_high_val;
    printf("✓ 3456 beats A267 by comparing the highest card first\n");
}

/* Test 5-card Badugi (best 4 cards) */
static void test_badugi_5_cards(void)
{
    printf("\nTesting 5-card Badugi evaluation...\n");

    /* A♠ 2♥ 3♦ 4♣ 5♠ - should use A♠ 2♥ 3♦ 4♣ */
    StdDeck_CardMask hand = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_2, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_4, StdDeck_Suit_CLUBS),
        make_card(StdDeck_Rank_5, StdDeck_Suit_SPADES) /* Duplicate suit */
    );

    BadugiHandVal val = StdDeck_BadugiRules_EVAL_5(hand);
    assert(BadugiHandVal_HANDTYPE(val) == BadugiRules_HandType_BADUGI);
    (void)val; /* Suppress unused variable warning */
    printf("✓ 5-card hand correctly evaluates best 4-card Badugi\n");
}

/*
 * The lowest card of a suit may share its rank with another suit, and then the
 * next card of that suit is the one that makes the badugi.  Picking the lowest
 * card of each suit and dropping the whole suit on a clash scored 6d 6s 9h 7s
 * as the two-card badugi 9-6: it lost to J-5-3.
 */
static void test_badugi_lowest_card_of_a_suit_is_blocked(void)
{
    printf("\nTesting a badugi whose lowest suit card is blocked...\n");

    /* 6d 6s 9h 7s is the three-card badugi 9-7-6, from the 6d, the 7s and the 9h. */
    StdDeck_CardMask blocked = create_hand(
        make_card(StdDeck_Rank_6, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_6, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_9, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_7, StdDeck_Suit_SPADES),
        -1);

    BadugiHandVal blocked_val = StdDeck_BadugiRules_EVAL_4(blocked);
    assert(BadugiHandVal_HANDTYPE(blocked_val) == BadugiRules_HandType_THREE);

    /* The badugi is the 6d, the 7s and the 9h: the 6s stays out. */
    StdDeck_CardMask best_badugi;
    int badugi_size = 0;
    int count = BadugiEval_GetBestBadugi(blocked, 4, &best_badugi, &badugi_size);
    assert(count == 3);
    assert(badugi_size == 3);
    assert(StdDeck_numCards(best_badugi) == 3);
    assert(StdDeck_CardMask_CARD_IS_SET(best_badugi, make_card(StdDeck_Rank_6, StdDeck_Suit_DIAMONDS)));
    assert(StdDeck_CardMask_CARD_IS_SET(best_badugi, make_card(StdDeck_Rank_7, StdDeck_Suit_SPADES)));
    assert(StdDeck_CardMask_CARD_IS_SET(best_badugi, make_card(StdDeck_Rank_9, StdDeck_Suit_HEARTS)));
    assert(!StdDeck_CardMask_CARD_IS_SET(best_badugi, make_card(StdDeck_Rank_6, StdDeck_Suit_SPADES)));

    /* J-5-3 is the worse badugi, so 9-7-6 wins. */
    StdDeck_CardMask j53 = create_hand(
        make_card(StdDeck_Rank_JACK, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_5, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_5, StdDeck_Suit_CLUBS),
        -1);

    BadugiHandVal j53_val = StdDeck_BadugiRules_EVAL_4(j53);
    assert(BadugiHandVal_HANDTYPE(j53_val) == BadugiRules_HandType_THREE);
    assert(blocked_val > j53_val);

    /* One blocked suit in five cards: Ah 2s 3d 4c 4h is still A-2-3-4. */
    StdDeck_CardMask five_cards = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_2, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_3, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_4, StdDeck_Suit_CLUBS),
        make_card(StdDeck_Rank_4, StdDeck_Suit_HEARTS));

    BadugiHandVal five_cards_val = StdDeck_BadugiRules_EVAL_5(five_cards);
    assert(BadugiHandVal_HANDTYPE(five_cards_val) == BadugiRules_HandType_BADUGI);

    /* The hand can only keep one four, and it must keep the ace and the deuce: four cards. */
    count = BadugiEval_RemoveDuplicates(five_cards, 5, &best_badugi);
    assert(count == 4);
    assert(StdDeck_numCards(best_badugi) == 4);
    assert(StdDeck_CardMask_CARD_IS_SET(best_badugi, make_card(StdDeck_Rank_ACE, StdDeck_Suit_HEARTS)));
    assert(StdDeck_CardMask_CARD_IS_SET(best_badugi, make_card(StdDeck_Rank_2, StdDeck_Suit_SPADES)));

    printf("✓ 6d 6s 9h 7s is 9-7-6, and it beats J-5-3\n");
}

/* Test Badacey evaluation */
static void test_badacey(void)
{
    printf("\nTesting Badacey evaluation...\n");

    /* A four-card Badugi should beat a one-card Badugi */
    StdDeck_CardMask badugi_hand = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_2, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_4, StdDeck_Suit_CLUBS),
        make_card(StdDeck_Rank_5, StdDeck_Suit_SPADES));

    /* All cards share a suit, so only the lowest one-card Badugi remains */
    StdDeck_CardMask one_card_hand = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_2, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_3, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_4, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_5, StdDeck_Suit_SPADES));

    HandVal val1 = StdDeck_BadaceyRules_EVAL_5(badugi_hand);
    HandVal val2 = StdDeck_BadaceyRules_EVAL_5(one_card_hand);

    assert(HandVal_HANDTYPE(val1) == BadaceyRules_HandType_BADUGI);
    assert(HandVal_HANDTYPE(val2) == BadaceyRules_HandType_ONE);
    assert(val1 > val2);
    (void)val1;
    (void)val2; /* Suppress unused variable warnings */
    printf("✓ Four-card Badugi beats one-card Badugi in Badacey\n");
}

/* Test Badeucy evaluation */
static void test_badeucy(void)
{
    printf("\nTesting Badeucy evaluation...\n");

    /* A four-card Badugi should beat a one-card Badugi */
    StdDeck_CardMask badugi_hand = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_2, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_4, StdDeck_Suit_CLUBS),
        make_card(StdDeck_Rank_5, StdDeck_Suit_SPADES));

    /* All cards share a suit, so only the lowest one-card Badugi remains */
    StdDeck_CardMask one_card_hand = create_hand(
        make_card(StdDeck_Rank_2, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_3, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_4, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_5, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_7, StdDeck_Suit_SPADES));

    HandVal val1 = StdDeck_BadeucyRules_EVAL_5(badugi_hand);
    HandVal val2 = StdDeck_BadeucyRules_EVAL_5(one_card_hand);

    assert(HandVal_HANDTYPE(val1) == BadeucyRules_HandType_BADUGI);
    assert(HandVal_HANDTYPE(val2) == BadeucyRules_HandType_ONE);
    assert(val1 > val2);
    (void)val1;
    (void)val2; /* Suppress unused variable warnings */
    printf("✓ Four-card Badugi beats one-card Badugi in Badeucy\n");
}

/* Test string representation */
static void test_string_representation(void)
{
    printf("\nTesting string representation...\n");

    StdDeck_CardMask hand = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_2, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_4, StdDeck_Suit_CLUBS),
        -1);

    BadugiHandVal val = StdDeck_BadugiRules_EVAL_4(hand);
    char str[80];
    int n;

    /* The text names the cards lowest first, as the table writes a badugi:
     * A-2-3-4 from the ace up to the four. */
    n = BadugiHandVal_toString_n(val, str, sizeof(str));
    assert(strcmp(str, "Badugi: A-2-3-4") == 0);
    assert(n == (int)strlen(str));
    printf("✓ Hand string: %s\n", str);

    /* K-Q-J-T is the worst badugi, and its packed fields are 0 1 2 3, so its
     * text is the other way round: T-J-Q-K. */
    StdDeck_CardMask king_high = create_hand(
        make_card(StdDeck_Rank_KING, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_QUEEN, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_JACK, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_TEN, StdDeck_Suit_CLUBS),
        -1);

    n = BadugiHandVal_toString_n(StdDeck_BadugiRules_EVAL_4(king_high), str, sizeof(str));
    assert(strcmp(str, "Badugi: T-J-Q-K") == 0);
    assert(n == (int)strlen(str));
    printf("✓ Worst badugi string: %s\n", str);

    /* 6d 6s 9h 7s is the three-card badugi 9-7-6, once the duplicate six is
     * dropped. Lowest first, the text is 6-7-9. */
    StdDeck_CardMask three_card = create_hand(
        make_card(StdDeck_Rank_6, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_6, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_9, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_7, StdDeck_Suit_SPADES),
        -1);

    n = BadugiHandVal_toString_n(StdDeck_BadugiRules_EVAL_4(three_card), str, sizeof(str));
    assert(strcmp(str, "Three-card: 6-7-9") == 0);
    assert(n == (int)strlen(str));
    printf("✓ Three-card string: %s\n", str);

    /* The two fixed texts and the length report stay as they were. */
    n = BadugiHandVal_toString_n(BadugiHandVal_NOTHING, str, sizeof(str));
    assert(strcmp(str, "Nothing") == 0);
    assert(n == 7);
    n = BadugiHandVal_toString_n(BadugiHandVal_HANDTYPE_VALUE(0xFu), str, sizeof(str));
    assert(strcmp(str, "Invalid") == 0);
    printf("✓ Nothing and invalid strings keep their text\n");

    /* A short buffer still stops at its last byte and reports the length. */
    char tiny[8];
    n = BadugiHandVal_toString_n(val, tiny, sizeof(tiny));
    assert(n == (int)strlen(tiny));
    assert(n == (int)sizeof(tiny) - 1);
    assert(strncmp(tiny, "Badugi: ", 7) == 0);
    printf("✓ Short buffer: \"%s\" (%d bytes)\n", tiny, n);

    /* Test hand type names */
    printf("✓ Hand type names:\n");
    for (int i = 0; i < BadugiRules_HandType_COUNT; i++)
    {
        printf("  %s\n", BadugiRules_handTypeNames[i]);
    }
}

/* Build a mask from text such as "As 2h 3d 4c Ks". */
static StdDeck_CardMask mask_from_text(const char *text)
{
    const char *ranks = "23456789TJQKA", *suits = "hdcs";
    StdDeck_CardMask m;
    StdDeck_CardMask_RESET(m);
    while (*text)
    {
        const char *r, *u;
        if (*text == ' ') { text++; continue; }
        r = strchr(ranks, text[0]);
        u = text[1] ? strchr(suits, text[1]) : NULL;
        if (!r || !u) { fprintf(stderr, "bad card text %s\n", text); exit(1); }
        StdDeck_CardMask_SET(m, StdDeck_MAKE_CARD((int)(r - ranks), (int)(u - suits)));
        text += 2;
    }
    return m;
}

/* Fails in every build type: assert() is compiled out under NDEBUG. */
static void expect_text(int (*fn)(HandVal, char *, size_t), HandVal hv,
                        const char *expected)
{
    char buf[80];
    int n = fn(hv, buf, sizeof(buf));
    if (strcmp(buf, expected) != 0 || n != (int)strlen(buf))
    {
        fprintf(stderr, "HandVal text \"%s\" (%d), expected \"%s\"\n", buf, n, expected);
        exit(1);
    }
}

/* The HandVal formatters name the hand type and decode the inverted ace-low
 * card codes, highest card first. */
static void test_handval_strings(void)
{
    printf("\nTesting HandVal strings...\n");

    /* Tables are indexed by hand type. */
    if (strcmp(BadugiRules_handTypeNames[BadugiRules_HandType_BADUGI], "Badugi") != 0 ||
        strcmp(BadugiRules_handTypeNames[BadugiRules_HandType_ONE], "One-card") != 0 ||
        strcmp(BadaceyRules_handTypeNames[BadaceyRules_HandType_THREE], "Three-card") != 0 ||
        strcmp(BadaceyRules_handTypeNames[BadaceyRules_HandType_A5_LOW], "A-5 Low") != 0 ||
        strcmp(BadeucyRules_handTypeNames[BadeucyRules_HandType_TWO], "Two-card") != 0 ||
        strcmp(BadeucyRules_handTypeNames[BadeucyRules_HandType_27_LOW], "2-7 Low") != 0 ||
        strcmp(BadugiRules_handTypeNamesPadded[BadugiRules_HandType_BADUGI], "Badugi    ") != 0 ||
        BadugiRules_nSigCards[BadugiRules_HandType_BADUGI] != 4 ||
        BadugiRules_nSigCards[BadugiRules_HandType_ONE] != 1 ||
        BadaceyRules_nSigCards[BadaceyRules_HandType_A5_LOW] != 5 ||
        BadeucyRules_nSigCards[BadeucyRules_HandType_THREE] != 3)
    {
        fprintf(stderr, "hand type tables are not indexed by hand type\n");
        exit(1);
    }

    expect_text(BadaceyRules_HandVal_toString_n,
                StdDeck_BadaceyRules_EVAL_5(mask_from_text("As 2h 3d 4c Ks")), "Badugi (432A)");
    expect_text(BadaceyRules_HandVal_toString_n,
                StdDeck_BadaceyRules_EVAL_5(mask_from_text("Ks Qh Jd Tc Kh")), "Badugi (KQJT)");
    expect_text(BadaceyRules_HandVal_toString_n,
                StdDeck_BadaceyRules_EVAL_5(mask_from_text("As 2h 3d 3s 2s")), "Three-card (32A)");
    expect_text(BadaceyRules_HandVal_toString_n,
                StdDeck_BadaceyRules_EVAL_5(mask_from_text("As 2s 3s 4h 5h")), "Two-card (4A)");
    expect_text(BadaceyRules_HandVal_toString_n,
                StdDeck_BadaceyRules_EVAL_5(mask_from_text("As 2s 3s 4s 5s")), "One-card (A)");
    /* The Badugi formatter reads the same fields. */
    expect_text(BadugiRules_HandVal_toString_n,
                StdDeck_BadaceyRules_EVAL_5(mask_from_text("6d 6s 9h 7s 9d")), "Three-card (976)");
    printf("✓ Badugi and Badacey HandVal strings\n");
}

/* Test helper functions */
static void test_helper_functions(void)
{
    printf("\nTesting helper functions...\n");

    StdDeck_CardMask hand = create_hand(
        make_card(StdDeck_Rank_ACE, StdDeck_Suit_SPADES),
        make_card(StdDeck_Rank_2, StdDeck_Suit_HEARTS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_DIAMONDS),
        make_card(StdDeck_Rank_3, StdDeck_Suit_CLUBS),
        -1);

    int unique_suits = BadugiEval_CountUniqueSuits(hand, 4);
    int unique_ranks = BadugiEval_CountUniqueRanks(hand, 4);

    assert(unique_suits == 4);
    assert(unique_ranks == 3);
    printf("✓ Unique suits: %d, Unique ranks: %d\n", unique_suits, unique_ranks);

    StdDeck_CardMask best_badugi;
    int badugi_size;
    BadugiEval_GetBestBadugi(hand, 4, &best_badugi, &badugi_size);

    assert(badugi_size == 3);
    printf("✓ Best Badugi size: %d\n", badugi_size);
}

int main(void)
{
    printf("=== Badugi, Badacey, and Badeucy Test Suite ===\n\n");

    test_badugi_basic();
    test_badugi_comparison();
    test_badugi_5_cards();
    test_badugi_lowest_card_of_a_suit_is_blocked();
    test_badacey();
    test_badeucy();
    test_string_representation();
    test_handval_strings();
    test_helper_functions();

    printf("\n🎉 All Badugi tests passed!\n");
    printf("\nBadugi implementation features:\n");
    printf("✓ Pure Badugi evaluation (4-card lowball, unique suits and ranks)\n");
    printf("✓ Badacey evaluation (Badugi + A-5 lowball fallback)\n");
    printf("✓ Badeucy evaluation (Badugi + 2-7 lowball fallback)\n");
    printf("✓ 4-card and 5-card hand evaluation\n");
    printf("✓ Proper hand ranking (fewer cards < more cards, lower ranks < higher ranks)\n");
    printf("✓ String representation and debugging functions\n");
    printf("✓ Helper functions for analysis\n");

    return 0;
}
