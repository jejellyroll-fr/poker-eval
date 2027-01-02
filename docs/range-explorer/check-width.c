/* Range Explorer regression. Reject an unsupported alias or emit only real PLO4 hands. */
#include <poker_eval/range.h>
#include <poker_eval/range/AdvancedRangeParser.h>
#include <stdio.h>
int main(void) {
    StdDeck_CardMask dead;
    StdDeck_CardMask_RESET(dead);
    const char *tokens[] = {"AA@100","AA@100,KK@50","KcKd9c9d@100,AcAdKhQs@50"};
    int fails = 0;
    for (int i=0;i<3;i++) {
        pe_range_t *x=NULL;
        arp_range_t y={0};
        int ok = pe_range_parse(game_omaha,tokens[i],dead,NULL,&x)==PE_STATUS_OK;
        int good = ok ? (x && x->count>0) : i<2;
        size_t bad = 0;
        if(ok && x) for(size_t j=0;j<x->count;j++) bad+=StdDeck_numCards(x->combos[j].hand)!=4;
        if(i==2 && ok && x && x->count!=2) good=0;
        printf("pe %s accepted=%d bad-width=%zu\n",tokens[i],ok,bad);
        fails+=(!good || bad>0);
        if(x) pe_range_free(x);
        ok = ARP_ParseOmahaRange(tokens[i],dead,game_omaha,&y);
        good = ok ? (y.count>0) : i<2;
        bad = 0;
        if(ok) for(size_t j=0;j<y.count;j++) bad+=StdDeck_numCards(y.hands[j])!=4;
        if(i==2 && ok && y.count!=2) good=0;
        printf("ARP %s accepted=%d bad-width=%zu\n",tokens[i],ok,bad);
        fails+=(!good || bad>0);
        if(ok) ARP_FreeRange(&y);
    }
    printf("failed checks %d / 6\n", fails);
    return fails?1:0;
}
