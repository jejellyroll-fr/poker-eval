#include <poker_eval/core/low_eval.h>
#include <poker_eval/core/handval_low.h>
#include <poker_eval/games/eval_low.h>
#include <poker_eval/games/eval_low27.h>
#include <poker_eval/games/eval_triple_draw.h>

LowHandVal pe_eval_low_a5(StdDeck_CardMask cards) {
    int count = StdDeck_numCards(cards);
    if (count < 5)
        return LowHandVal_NOTHING;
    return StdDeck_Lowball_EVAL(cards, count);
}

LowHandVal pe_eval_low_27(StdDeck_CardMask cards) {
    int count = StdDeck_numCards(cards);
    if (count < 5)
        return LowHandVal_NOTHING;
    /* One answer for five and for seven cards: a bigger hand takes its best
     * five cards. StdDeck_Lowball27_EVAL_N alone reads a seven-card hand
     * wrongly, because it keeps the highest five ranks. */
    return TripleDraw_27_EVAL_INLINE(cards, count);
}
