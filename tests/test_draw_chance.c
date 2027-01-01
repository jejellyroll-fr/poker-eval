#include <assert.h>
#include <stdio.h>

#include <poker_eval/engine/solvers/cfr/draw_chance.h>

static mask_t cards(const int *values, int count)
{
    mask_t result = MASK_EMPTY;
    for (int i = 0; i < count; ++i) result = mask_set(result, values[i]);
    return result;
}

int main(void)
{
    const int values[] = {
        MODERN_MAKE_CARD(MODERN_RANK_A, MODERN_SUIT_CLUBS),
        MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_DIAMONDS),
        MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_HEARTS),
        MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_SPADES)
    };
    pe_draw_chance_t chance;
    mask_t discard = mask_set(MASK_EMPTY, values[1]);
    assert(pe_draw_chance_init(&chance, PE_DRAW_BADUGI, cards(values, 4), discard) == 0);
    assert(pe_draw_chance_kind(&chance) == PE_CHANCE_DRAW_N);
    assert(pe_draw_chance_outcome_count(&chance) == 49u);
    for (uint64_t i = 0; i < pe_draw_chance_outcome_count(&chance); ++i) {
        mask_t replacement, new_hand;
        assert(pe_draw_chance_outcome(&chance, i, &replacement) == 0);
        assert(mask_popcount(replacement) == 1);
        assert((replacement & (chance.hand & ~chance.discard)) == MASK_EMPTY);
        assert(pe_draw_chance_apply(&chance, i, &new_hand) == 0);
        assert(mask_popcount(new_hand) == 4);
    }
    assert(pe_draw_chance_init(&chance, PE_DRAW_BADUGI, cards(values, 4), MASK_EMPTY) == 0);
    assert(pe_draw_chance_outcome_count(&chance) == 1u);
    {
        mask_t new_hand = MASK_EMPTY;
        assert(pe_draw_chance_apply(&chance, 0u, &new_hand) == 0);
        assert(new_hand == chance.hand);
    }
    /* A seat-aware draw removes the opponent's cards too; the drawn card
     * must not overlap either player's kept cards. */
    {
        mask_t hand = cards(values, 4);
        mask_t blocked = mask_set(MASK_EMPTY,
            MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_CLUBS));
        blocked = mask_set(blocked,
            MODERN_MAKE_CARD(MODERN_RANK_8, MODERN_SUIT_DIAMONDS));
        mask_t kept;
        assert(pe_draw_chance_init_blocked(&chance, PE_DRAW_BADUGI, hand,
                                           discard, blocked) == 0);
        kept = hand & ~discard;
        assert(pe_draw_chance_outcome_count(&chance) ==
               (uint64_t)(52 - mask_popcount(kept) - mask_popcount(blocked)));
        for (uint64_t i = 0; i < pe_draw_chance_outcome_count(&chance); ++i) {
            mask_t replacement, new_hand;
            assert(pe_draw_chance_outcome(&chance, i, &replacement) == 0);
            assert(mask_popcount(replacement) == 1);
            assert((replacement & kept) == MASK_EMPTY);
            assert((replacement & blocked) == MASK_EMPTY);
            assert(pe_draw_chance_apply(&chance, i, &new_hand) == 0);
            assert((new_hand & blocked) == MASK_EMPTY);
        }
        /* Another seat cannot block a card this seat keeps. */
        assert(pe_draw_chance_init_blocked(&chance, PE_DRAW_BADUGI, hand,
                                           discard, kept) == -1);
    }
    /* 2-7 Single Draw uses the same five-card one-round chance rules. */
    {
        const int single_values[] = {
            MODERN_MAKE_CARD(MODERN_RANK_A, MODERN_SUIT_CLUBS),
            MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_DIAMONDS),
            MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_HEARTS),
            MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_SPADES),
            MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_CLUBS)
        };
        mask_t single_hand = cards(single_values, 5);
        mask_t single_discard = mask_set(MASK_EMPTY, single_values[4]);
        assert(pe_draw_chance_init(&chance, PE_DRAW_SINGLE_DRAW_27,
                                   single_hand, single_discard) == 0);
        assert(pe_draw_chance_outcome_count(&chance) == 48u);
        for (uint64_t i = 0; i < pe_draw_chance_outcome_count(&chance); ++i) {
            mask_t new_hand;
            assert(pe_draw_chance_apply(&chance, i, &new_hand) == 0);
            assert(mask_popcount(new_hand) == 5);
        }
        assert(pe_draw_chance_init(&chance, PE_DRAW_SINGLE_DRAW_27,
                                   single_hand, MASK_EMPTY) == 0);
        assert(pe_draw_chance_outcome_count(&chance) == 1u);
    }
    /* A-5 Triple Draw uses the same five-card one-round chance rules. */
    {
        const int a5_values[] = {
            MODERN_MAKE_CARD(MODERN_RANK_A, MODERN_SUIT_CLUBS),
            MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_DIAMONDS),
            MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_HEARTS),
            MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_SPADES),
            MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_CLUBS)
        };
        mask_t a5_hand = cards(a5_values, 5);
        mask_t a5_discard = mask_set(MASK_EMPTY, a5_values[4]);
        assert(pe_draw_chance_init(&chance, PE_DRAW_TRIPLE_DRAW_A5,
                                   a5_hand, a5_discard) == 0);
        assert(pe_draw_chance_outcome_count(&chance) == 48u);
        for (uint64_t i = 0; i < pe_draw_chance_outcome_count(&chance); ++i) {
            mask_t new_hand;
            assert(pe_draw_chance_apply(&chance, i, &new_hand) == 0);
            assert(mask_popcount(new_hand) == 5);
        }
        assert(pe_draw_chance_init(&chance, PE_DRAW_TRIPLE_DRAW_A5,
                                   a5_hand, MASK_EMPTY) == 0);
        assert(pe_draw_chance_outcome_count(&chance) == 1u);
    }
    /* 5-card draw high uses the same five-card one-round chance rules. */
    {
        const int high_values[] = {
            MODERN_MAKE_CARD(MODERN_RANK_A, MODERN_SUIT_CLUBS),
            MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_DIAMONDS),
            MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_HEARTS),
            MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_SPADES),
            MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_CLUBS)
        };
        mask_t high_hand = cards(high_values, 5);
        mask_t high_discard = mask_set(MASK_EMPTY, high_values[4]);
        assert(pe_draw_chance_init(&chance, PE_DRAW_SINGLE_DRAW_HIGH,
                                   high_hand, high_discard) == 0);
        assert(pe_draw_chance_outcome_count(&chance) == 48u);
        for (uint64_t i = 0; i < pe_draw_chance_outcome_count(&chance); ++i) {
            mask_t new_hand;
            assert(pe_draw_chance_apply(&chance, i, &new_hand) == 0);
            assert(mask_popcount(new_hand) == 5);
        }
        assert(pe_draw_chance_init(&chance, PE_DRAW_SINGLE_DRAW_HIGH,
                                   high_hand, MASK_EMPTY) == 0);
        assert(pe_draw_chance_outcome_count(&chance) == 1u);
    }
    puts("Draw chance tests passed");
    return 0;
}
