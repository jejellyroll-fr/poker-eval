/* Batch rank adapter for the bounded wide-hand river benchmark. */
#include <poker_eval/games/eval_omaha.h>
#include <stdint.h>
#include <stddef.h>

static StdDeck_CardMask std_mask(uint64_t mask)
{
    StdDeck_CardMask result;
    StdDeck_CardMask_RESET(result);
    for (int c=0;c<52;++c) if (mask & (UINT64_C(1)<<c)) StdDeck_CardMask_SET(result,c);
    return result;
}

int wide_rank_many(const uint64_t *hands,size_t count,uint64_t board,int64_t *ranks)
{
    if (!hands || !ranks || !count) return -1;
    StdDeck_CardMask b=std_mask(board);
    for (size_t i=0;i<count;++i) {
        HandVal value;
        if (StdDeck_OmahaHi_EVAL(std_mask(hands[i]),b,&value)) return -1;
        ranks[i]=(int64_t)value;
    }
    return 0;
}
