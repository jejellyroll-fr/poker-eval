/* AI-assisted adapter to the existing GPL-covered public evaluator API.
 * This adapter is used only for differential testing, never as oracle truth.
 */
#include <stdint.h>
#include <poker_eval/games/eval_omaha.h>

static StdDeck_CardMask convert(uint64_t modern)
{
    static const int suits[4] = { StdDeck_Suit_CLUBS, StdDeck_Suit_DIAMONDS,
                                  StdDeck_Suit_HEARTS, StdDeck_Suit_SPADES };
    StdDeck_CardMask result;
    StdDeck_CardMask_RESET(result);
    for (int suit = 0; suit < 4; ++suit)
        for (int rank = 0; rank < 13; ++rank)
            if (modern & (UINT64_C(1) << (rank + 13 * suit)))
                StdDeck_CardMask_SET(result, rank + 13 * suits[suit]);
    return result;
}

int64_t node_lock_omaha_strength(uint64_t hole, uint64_t board)
{
    HandVal value;
    if (StdDeck_OmahaHi_EVAL(convert(hole), convert(board), &value))
        return -1;
    return (int64_t)value;
}
