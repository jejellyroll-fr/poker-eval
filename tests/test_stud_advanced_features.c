/*
 * test_stud_advanced_features.c - Advanced features of the stud range parser
 *
 * Counts are combinations, not named hands: "AA" is 6 combos, "AAA" is 4.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
#include <poker_eval/range/AdvancedRangeParser.h>
#include <poker_eval/core/enumdefs.h>
#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/core/cardmask_compat.h>

static void test_combine_ranges_union() {
    printf("Test: ARP_UnionRanges...\n");

    arp_range_t range1, range2, result;
    StdDeck_CardMask dead;
    StdDeck_CardMask_RESET(dead);

    // range1: AA, KK (6 + 6 combos)
    int result1 = ARP_ParseRange("AA, KK", dead, game_7stud, &range1);
    assert(result1 == 1);
    assert(range1.count == 12);

    // range2: QQ, JJ (6 + 6 combos)
    int result2 = ARP_ParseRange("QQ, JJ", dead, game_7stud, &range2);
    assert(result2 == 1);
    assert(range2.count == 12);

    int combine_result = ARP_UnionRanges(&range1, &range2, &result);
    assert(combine_result == 1);
    assert(result.count == 24); // AA, KK, QQ, JJ

    ARP_FreeRange(&range1);
    ARP_FreeRange(&range2);
    ARP_FreeRange(&result);

    printf("✓ Union test passed\n");
}

static void test_combine_ranges_subtract() {
    printf("Test: ARP_SubtractRanges...\n");

    arp_range_t range1, range2, result;
    StdDeck_CardMask dead;
    StdDeck_CardMask_RESET(dead);

    // range1: AA-TT (5 pairs, 30 combos)
    int result1 = ARP_ParseRange("AA-TT", dead, game_7stud, &range1);
    assert(result1 == 1);
    assert(range1.count == 30);

    // range2: AA, KK (12 combos)
    int result2 = ARP_ParseRange("AA, KK", dead, game_7stud, &range2);
    assert(result2 == 1);
    assert(range2.count == 12);

    // AA-TT minus AA,KK = QQ,JJ,TT (18 combos)
    int combine_result = ARP_SubtractRanges(&range1, &range2, &result);
    assert(combine_result == 1);
    assert(result.count == 18);

    ARP_FreeRange(&range1);
    ARP_FreeRange(&range2);
    ARP_FreeRange(&result);

    printf("✓ Subtract test passed\n");
}

static void test_combine_ranges_with_duplicates() {
    printf("Test: ARP_UnionRanges - Union with duplicates...\n");

    arp_range_t range1, range2, result;
    StdDeck_CardMask dead;
    StdDeck_CardMask_RESET(dead);

    // range1: AA, KK, QQ (18 combos)
    int result1 = ARP_ParseRange("AA, KK, QQ", dead, game_7stud, &range1);
    assert(result1 == 1);
    assert(range1.count == 18);

    // range2: KK, QQ, JJ (18 combos, two of them shared with range1)
    int result2 = ARP_ParseRange("KK, QQ, JJ", dead, game_7stud, &range2);
    assert(result2 == 1);
    assert(range2.count == 18);

    // The union drops the shared combos: AA, KK, QQ, JJ = 24
    int combine_result = ARP_UnionRanges(&range1, &range2, &result);
    assert(combine_result == 1);
    assert(result.count == 24);

    ARP_FreeRange(&range1);
    ARP_FreeRange(&range2);
    ARP_FreeRange(&result);

    printf("✓ Union with duplicates test passed\n");
}

static void test_top_percentage() {
    printf("Test: ARP_GetStudTopPercentage...\n");

    arp_range_t result;
    StdDeck_CardMask dead;
    StdDeck_CardMask_RESET(dead);

    int get_result = ARP_GetStudTopPercentage(0.1f, game_7stud, dead, &result);
    assert(get_result == 1);
    assert(result.is_percentage == true);
    assert(result.percentage_used == 0.1f);
    assert(result.count > 0);

    printf("Top 10%% contains %zu hands\n", result.count);

    // A stud hand here is three cards.
    for (size_t i = 0; i < result.count; i++) {
        mask_t hand = cardmask_to_mask_t(result.hands[i]);
        assert(mask_popcount(hand) == 3);
    }

    // The range starts with trips: the first four hands are the AAA combos.
    for (size_t i = 0; i < 4; i++) {
        mask_t hand = cardmask_to_mask_t(result.hands[i]);
        int trips_rank = -1;
        for (int card = 0; card < 52; card++) {
            if (!mask_is_set(hand, card))
                continue;
            int rank = MODERN_GET_RANK(card);
            if (trips_rank < 0)
                trips_rank = rank;
            else
                assert(rank == trips_rank);
        }
        assert(trips_rank == MODERN_RANK_A);
    }

    ARP_FreeRange(&result);

    printf("✓ Top percentage test passed\n");
}

static void test_complex_operations() {
    printf("Test: Complex operations...\n");

    arp_range_t premium_pairs, trips, combined, to_remove, final_result;
    StdDeck_CardMask dead;
    StdDeck_CardMask_RESET(dead);

    // AA-QQ: 18 combos
    int result1 = ARP_ParseRange("AA-QQ", dead, game_7stud, &premium_pairs);
    assert(result1 == 1);
    assert(premium_pairs.count == 18);

    // AAA, KKK: 4 + 4 combos
    int result2 = ARP_ParseRange("AAA, KKK", dead, game_7stud, &trips);
    assert(result2 == 1);
    assert(trips.count == 8);

    int combine1 = ARP_UnionRanges(&premium_pairs, &trips, &combined);
    assert(combine1 == 1);
    assert(combined.count == 26);

    // Remove QQ: 6 combos
    int result3 = ARP_ParseRange("QQ", dead, game_7stud, &to_remove);
    assert(result3 == 1);
    assert(to_remove.count == 6);

    int combine2 = ARP_SubtractRanges(&combined, &to_remove, &final_result);
    assert(combine2 == 1);
    assert(final_result.count == 20); // AA, KK, AAA, KKK

    ARP_FreeRange(&premium_pairs);
    ARP_FreeRange(&trips);
    ARP_FreeRange(&combined);
    ARP_FreeRange(&to_remove);
    ARP_FreeRange(&final_result);

    printf("✓ Complex operations test passed\n");
}

static void test_range_to_string() {
    printf("Test: ARP_RangeToString...\n");

    arp_range_t range1, range2, combined;
    StdDeck_CardMask dead;
    StdDeck_CardMask_RESET(dead);

    int result1 = ARP_ParseRange("AA, KK", dead, game_7stud, &range1);
    assert(result1 == 1);

    int result2 = ARP_ParseRange("QQ, JJ", dead, game_7stud, &range2);
    assert(result2 == 1);

    int combine_result = ARP_UnionRanges(&range1, &range2, &combined);
    assert(combine_result == 1);

    char buffer[512];
    int len = ARP_RangeToString(&combined, buffer, sizeof(buffer));
    assert(len > 0);
    assert(strlen(buffer) > 0);

    printf("Combined range string: %s\n", buffer);

    ARP_FreeRange(&range1);
    ARP_FreeRange(&range2);
    ARP_FreeRange(&combined);

    printf("✓ Range to string test passed\n");
}

int main() {
    printf("=== StudRangeParser Advanced Features Tests ===\n\n");

    test_combine_ranges_union();
    test_combine_ranges_subtract();
    test_combine_ranges_with_duplicates();
    test_top_percentage();
    test_complex_operations();
    test_range_to_string();

    printf("\n=== All advanced features tests passed! ===\n");
    return 0;
}
