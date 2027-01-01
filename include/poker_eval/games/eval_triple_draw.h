/*
 * Copyright (C) 2024
 * Version finale pour Triple Draw - utilise la logique correcte
 */

#ifndef __EVAL_TRIPLE_DRAW_H__
#define __EVAL_TRIPLE_DRAW_H__

#include <poker_eval/core/poker_defs.h>
#include <poker_eval/deck/deck_std.h>
#include <poker_eval/games/eval_low27.h>
#include <poker_eval/games/eval_low.h>

/* Version finale et correcte des fonctions d'évaluation Triple Draw */

/* Best 2-7 hand among the five-card subsets of `cards`.
 *
 * In 2-7 the worst standard high hand wins, so the lowest HandVal is the best
 * hand. The five loops give one subset for five cards, six for six cards and
 * 21 for seven cards. */
static inline LowHandVal
TripleDraw_27_EVAL_BEST_OF(const int *cards, int n_cards)
{
    LowHandVal best = LowHandVal_NOTHING;

    for (int a = 0; a < n_cards; ++a)
        for (int b = a + 1; b < n_cards; ++b)
            for (int c = b + 1; c < n_cards; ++c)
                for (int d = c + 1; d < n_cards; ++d)
                    for (int e = d + 1; e < n_cards; ++e)
                    {
                        StdDeck_CardMask sub;
                        LowHandVal value;

                        StdDeck_CardMask_RESET(sub);
                        StdDeck_CardMask_SET(sub, cards[a]);
                        StdDeck_CardMask_SET(sub, cards[b]);
                        StdDeck_CardMask_SET(sub, cards[c]);
                        StdDeck_CardMask_SET(sub, cards[d]);
                        StdDeck_CardMask_SET(sub, cards[e]);
                        value = (LowHandVal)StdDeck_Lowball27_EVAL_N(sub, 5);
                        if (value < best)
                            best = value;
                    }
    return best;
}

/* 2-7 Triple Draw evaluation - five to seven cards.
 *
 * StdDeck_Lowball27_EVAL_N ranks exactly five cards, so a six- or seven-card
 * hand takes the best of its five-card subsets, as the Stud games do. */
static inline LowHandVal
TripleDraw_27_EVAL_INLINE(StdDeck_CardMask cards, int n_cards)
{
    int list[7];
    int count = 0;

    if (n_cards < 5 || n_cards > 7)
    {
        return LowHandVal_NOTHING;
    }

    if (n_cards == 5)
    {
        /* StdDeck_Lowball27_EVAL_N returns a HandVal; the cast keeps the bits,
         * and the order of the values is the same. */
        return (LowHandVal)StdDeck_Lowball27_EVAL_N(cards, 5);
    }

    for (int card = 0; card < StdDeck_N_CARDS; ++card)
        if (StdDeck_CardMask_CARD_IS_SET(cards, card))
            list[count++] = card;
    if (count != n_cards)
    {
        return LowHandVal_NOTHING;
    }
    return TripleDraw_27_EVAL_BEST_OF(list, count);
}

/* A-5 Triple Draw evaluation - version correcte */
static inline LowHandVal
TripleDraw_A5_EVAL_INLINE(StdDeck_CardMask cards, int n_cards)
{
    if (n_cards != 5)
    {
        return LowHandVal_NOTHING;
    }

    /* Pour A-5, on utilise directement l'évaluation A-5 lowball
     * StdDeck_Lowball_EVAL retourne déjà un LowHandVal correct
     */
    return StdDeck_Lowball_EVAL(cards, n_cards);
}

/* Utility function to check if a hand is valid for Triple Draw */
static inline int
TripleDraw_IsValidHand(StdDeck_CardMask cards, int n_cards)
{
    return (n_cards >= 0 && n_cards <= 5 &&
            StdDeck_numCards(cards) == n_cards);
}

/* Get the number of cards that need to be dealt to complete a hand */
static inline int
TripleDraw_GetCardsNeeded(StdDeck_CardMask cards)
{
    int current_cards = StdDeck_numCards(cards);
    return (current_cards < 5) ? (5 - current_cards) : 0;
}

#endif /* __EVAL_TRIPLE_DRAW_H__ */
