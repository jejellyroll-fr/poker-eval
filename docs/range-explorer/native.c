#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <assert.h>
#include <poker_eval/core/poker_defs.h>
#include <poker_eval/games/eval_omaha.h>
#include <poker_eval/deck/deck_short.h>
#include <poker_eval/games/eval_short.h>
int n,lo,sd,nb,highs[9],lows[5];StdDeck_CardMask board;
void recurse(StdDeck_CardMask hand,int start,int d){
 if(d==n){
 HandVal hi;LowHandVal l;
 if(n==2){
 StdDeck_CardMask both;StdDeck_CardMask_OR(both,board,hand);
 hi=sd==2?ShortDeck_StraightFirst_EVAL_N(both,nb+2):sd?ShortDeck_ShortRules_EVAL_N(both,nb+2):StdDeck_StdRules_EVAL_N(both,nb+2);
 }else assert(!StdDeck_OmahaHiLow8_EVAL(hand,board,&hi,lo?&l:NULL));
 highs[HandVal_HANDTYPE(hi)]++;
 if(lo){int ix=l==LowHandVal_NOTHING?0:8-LowHandVal_TOP_CARD(l);assert(ix>=0&&ix<=4);lows[ix]++;}
 return;}
 for(int c=start;c<52;c++){
 if((sd&&c%13<4)||StdDeck_CardMask_CARD_IS_SET(board,c))continue;
 StdDeck_CardMask next=hand;StdDeck_CardMask_SET(next,c);recurse(next,c+1,d+1);
 }}
int main(int argc,char**argv){
 n=atoi(argv[1]);sd=atoi(argv[2]);lo=atoi(argv[3]);nb=strlen(argv[4])/2;
 const char *r="23456789TJQKA",*s="hdcs";
 for(int i=0;i<nb;i++){int c=(strchr(r,argv[4][i*2])-r)+13*(strchr(s,argv[4][2*i+1])-s);StdDeck_CardMask_SET(board,c);}
 StdDeck_CardMask empty;StdDeck_CardMask_RESET(empty);recurse(empty,0,0);
 for(int i=0;i<9;i++)printf("%d ",highs[i]);
 for(int i=0;i<5;i++)printf("%d ",lows[i]);
 puts("");
}
