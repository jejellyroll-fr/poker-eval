/*
 * test_cardmask_compat.c - Test CardMask compatibility layer
 */

#include <poker_eval/core/cardmask_compat.h>
#include <stdio.h>
#include <assert.h>
#include <string.h>

int main() {
    printf("Testing CardMask compatibility layer...\n");

    // Test 1: Empty mask conversion
    StdDeck_CardMask empty_cardmask;
    StdDeck_CardMask_RESET(empty_cardmask);

    mask_t empty_mask = cardmask_to_mask_t(empty_cardmask);
    assert(empty_mask == MASK_EMPTY);
    printf("✅ Empty mask conversion\n");

    // Test 2: Single card conversion
    StdDeck_CardMask single_cardmask;
    StdDeck_CardMask_RESET(single_cardmask);
    StdDeck_CardMask_SET(single_cardmask,
                         StdDeck_MAKE_CARD(StdDeck_Rank_2, StdDeck_Suit_CLUBS));

    mask_t single_mask = cardmask_to_mask_t(single_cardmask);
    assert(mask_popcount(single_mask) == 1);
    /* Legacy suits run hearts, diamonds, clubs, spades, so legacy card 0 is
       the 2h, not the 2c. The modern mask puts clubs first. */
    assert(mask_is_set(single_mask,
                       MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_CLUBS)));
    printf("✅ Single card conversion\n");

    // Test 3: Round-trip conversion
    StdDeck_CardMask original_cardmask;
    StdDeck_CardMask_RESET(original_cardmask);
    StdDeck_CardMask_SET(original_cardmask, 0);   // 2h (legacy card 0)
    StdDeck_CardMask_SET(original_cardmask, 12);  // Ah (hearts, rank 12)
    StdDeck_CardMask_SET(original_cardmask, 51);  // As (spades, rank 12)

    mask_t intermediate_mask = cardmask_to_mask_t(original_cardmask);
    StdDeck_CardMask roundtrip_cardmask = mask_t_to_cardmask(intermediate_mask);

    assert(StdDeck_CardMask_EQUAL(original_cardmask, roundtrip_cardmask));
    printf("✅ Round-trip conversion\n");

    // Test 4: Population count
    assert(cardmask_popcount(original_cardmask) == 3);
    printf("✅ Population count\n");

    // Test 5: Valid hand check
    assert(cardmask_is_valid_hand(original_cardmask, 3));
    assert(!cardmask_is_valid_hand(original_cardmask, 5));
    printf("✅ Valid hand check\n");

    // Test 6: String conversion
    char buffer[256];
    const char *result = cardmask_to_string(original_cardmask, buffer, sizeof(buffer));
    assert(result != NULL);
    /* The mask holds 2h, Ah and As. The text must name these three cards, so a
       wrong string fails here. The order comes from the modern mask. */
    assert(strcmp(buffer, "2h Ah As") == 0);
    assert(result == buffer);
    printf("✅ String conversion: %s\n", buffer);

    // Test 7: Text to mask round trip
    StdDeck_CardMask parsed_cardmask;
    StdDeck_CardMask_RESET(parsed_cardmask);
    assert(string_to_cardmask("2h Ah As", &parsed_cardmask));
    assert(StdDeck_CardMask_EQUAL(parsed_cardmask, original_cardmask));

    /* Back to text: the same three cards must come out, in the same order. */
    char roundtrip_buffer[256];
    const char *roundtrip_result =
        cardmask_to_string(parsed_cardmask, roundtrip_buffer, sizeof(roundtrip_buffer));
    assert(roundtrip_result != NULL);
    assert(strcmp(roundtrip_buffer, "2h Ah As") == 0);

    /* No card, or no room for the result: the call must say so. */
    StdDeck_CardMask empty_parsed;
    StdDeck_CardMask_RESET(empty_parsed);
    assert(!string_to_cardmask("", &empty_parsed));
    assert(!string_to_cardmask("zz", &empty_parsed));
    assert(!string_to_cardmask(NULL, &empty_parsed));
    assert(!string_to_cardmask("2h Ah As", NULL));
    printf("✅ Text to mask round trip\n");

    // Test 8: Modern operations
    StdDeck_CardMask mask1, mask2, result_mask;
    StdDeck_CardMask_RESET(mask1);
    StdDeck_CardMask_RESET(mask2);

    StdDeck_CardMask_SET(mask1, 0);   // 2h (legacy card 0)
    StdDeck_CardMask_SET(mask2, 1);   // 2d (diamonds, rank 0)

    MODERN_CardMask_OR(result_mask, mask1, mask2);
    assert(cardmask_popcount(result_mask) == 2);
    printf("✅ Modern OR operation\n");

    printf("✅ All CardMask compatibility tests passed!\n");
    return 0;
}
