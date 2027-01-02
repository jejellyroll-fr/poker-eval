#ifndef FPDB3_EXACT_H
#define FPDB3_EXACT_H

#include <poker_eval/core/enumdefs.h>
#include <poker_eval/core/enumerate.h>
#include <string.h>

/* Card indices are rank * 4 + suit, with suits ordered clubs, diamonds,
 * hearts, spades. The Cython caller validates uniqueness and bounds. */
static inline StdDeck_CardMask fpdb3_mask(const int *cards, int count)
{
    static const int suits[4] = { StdDeck_Suit_CLUBS, StdDeck_Suit_DIAMONDS,
                                  StdDeck_Suit_HEARTS, StdDeck_Suit_SPADES };
    StdDeck_CardMask mask;
    int i;
    StdDeck_CardMask_RESET(mask);
    for (i = 0; i < count; ++i)
        StdDeck_CardMask_SET(mask, StdDeck_MAKE_CARD(cards[i] / 4, suits[cards[i] % 4]));
    return mask;
}

static inline int fpdb3_exact(int game, const int *pockets, int width, int players,
                              const int *board, const int *dead, int ndead, double *ev)
{
    StdDeck_CardMask hands[ENUM_MAXPLAYERS];
    enum_result_t result;
    int i, status;
    memset(&result, 0, sizeof(result));
    for (i = 0; i < players; ++i)
        hands[i] = fpdb3_mask(pockets + i * width, width);
    status = enumExhaustive((enum_game_t)game, hands, fpdb3_mask(board, 5),
                            fpdb3_mask(dead, ndead), players, 5, 0, &result);
    if (status == 0)
        for (i = 0; i < players; ++i)
            ev[i] = result.ev[i];
    enumResultFree(&result);
    return status;
}
#endif
