#ifndef __EVAL_SHORT_H__
#define __EVAL_SHORT_H__

#include <poker_eval/core/poker_defs.h>
#include <poker_eval/core/eval.h>
#include <stdio.h>
#include <poker_eval/games/rules_short.h>

#define SC ShortDeck_CardMask_CLUBS(cards)
#define SD ShortDeck_CardMask_DIAMONDS(cards)
#define SH ShortDeck_CardMask_HEARTS(cards)
#define SS ShortDeck_CardMask_SPADES(cards)

static uint32 ShortHandTypeMap[StdRules_HandType_LAST + 1] = {
    HandVal_HANDTYPE_VALUE(ShortRules_HandType_NOPAIR),
    HandVal_HANDTYPE_VALUE(ShortRules_HandType_ONEPAIR),
    HandVal_HANDTYPE_VALUE(ShortRules_HandType_TWOPAIR),
    HandVal_HANDTYPE_VALUE(ShortRules_HandType_TRIPS),
    HandVal_HANDTYPE_VALUE(ShortRules_HandType_STRAIGHT),
    HandVal_HANDTYPE_VALUE(ShortRules_HandType_FLUSH),
    HandVal_HANDTYPE_VALUE(ShortRules_HandType_FULLHOUSE),
    HandVal_HANDTYPE_VALUE(ShortRules_HandType_QUADS),
    HandVal_HANDTYPE_VALUE(ShortRules_HandType_STFLUSH)};

static inline HandVal
ShortDeck_ShortRules_EVAL_N(ShortDeck_CardMask cards, int n_cards)
{
  StdDeck_CardMask stdcards;
  HandVal retval;
  uint32 ranks, n_ranks, stdHandType, stdCards;

  /* The strategy here is to first use the standard evaluator, and then
   * make adjustments for the asian stud rules, which are
   * "flush beats full house" and "A-7-8-9-T straight".
   * We make use of the assumption that the standard card mask and Short
   * card mask have same layout.
   */
  stdcards = cards;
  retval = StdDeck_StdRules_EVAL_N(stdcards, n_cards);
  stdHandType = HandVal_HANDTYPE(retval);
  stdCards = HandVal_CARDS(retval);

  ranks = SC | SD | SH | SS;
  n_ranks = nBitsTable[ranks];

  switch (stdHandType)
  {
  case StdRules_HandType_QUADS:
  case StdRules_HandType_FLUSH:
    if (n_ranks >= 5)
    {
      if ((SS & ShortRules_9_STRAIGHT) == ShortRules_9_STRAIGHT)
        return HandVal_HANDTYPE_VALUE(ShortRules_HandType_STFLUSH) + HandVal_TOP_CARD_VALUE(ShortDeck_Rank_9);
      else if ((SC & ShortRules_9_STRAIGHT) == ShortRules_9_STRAIGHT)
        return HandVal_HANDTYPE_VALUE(ShortRules_HandType_STFLUSH) + HandVal_TOP_CARD_VALUE(ShortDeck_Rank_9);
      else if ((SD & ShortRules_9_STRAIGHT) == ShortRules_9_STRAIGHT)
        return HandVal_HANDTYPE_VALUE(ShortRules_HandType_STFLUSH) + HandVal_TOP_CARD_VALUE(ShortDeck_Rank_9);
      else if ((SH & ShortRules_9_STRAIGHT) == ShortRules_9_STRAIGHT)
        return HandVal_HANDTYPE_VALUE(ShortRules_HandType_STFLUSH) + HandVal_TOP_CARD_VALUE(ShortDeck_Rank_9);
    };
    return ShortHandTypeMap[stdHandType] + stdCards;
    break;

  case StdRules_HandType_STFLUSH:
    return ShortHandTypeMap[stdHandType] + stdCards;
    break;

  case StdRules_HandType_STRAIGHT:
  {
    /* A standard straight can hide a suited A-6-7-8-9. A standard
     * straight flush, handled above, always outranks this short-deck wheel. */
    if ((SC & ShortRules_9_STRAIGHT) == ShortRules_9_STRAIGHT ||
        (SD & ShortRules_9_STRAIGHT) == ShortRules_9_STRAIGHT ||
        (SH & ShortRules_9_STRAIGHT) == ShortRules_9_STRAIGHT ||
        (SS & ShortRules_9_STRAIGHT) == ShortRules_9_STRAIGHT)
      return HandVal_HANDTYPE_VALUE(ShortRules_HandType_STFLUSH) +
             HandVal_TOP_CARD_VALUE(ShortDeck_Rank_9);
    /* Hold'em ranks a straight above trips, but Short Deck does the reverse.
     * The standard evaluator therefore hides a made trips hand whenever the
     * seven cards also contain a straight. Rebuild the trips value directly
     * from the rank masks before returning the straight. */
    uint32 trips_rank = 0;
    uint32 kicker_high = 0;
    uint32 kicker_low = 0;
    for (uint32 rank = ShortDeck_Rank_FIRST; rank <= ShortDeck_Rank_LAST; ++rank)
    {
      uint32 rank_bit = 1u << rank;
      int rank_count = ((SC & rank_bit) != 0) + ((SD & rank_bit) != 0) +
                       ((SH & rank_bit) != 0) + ((SS & rank_bit) != 0);
      if (rank_count >= 3)
        trips_rank = rank;
      else if (rank_count > 0)
      {
        kicker_low = kicker_high;
        kicker_high = rank;
      }
    }

    if (trips_rank != 0)
      return HandVal_HANDTYPE_VALUE(ShortRules_HandType_TRIPS) +
             HandVal_TOP_CARD_VALUE(trips_rank) +
             HandVal_SECOND_CARD_VALUE(kicker_high) +
             HandVal_THIRD_CARD_VALUE(kicker_low);

    return ShortHandTypeMap[stdHandType] + stdCards;
  }

  case StdRules_HandType_FULLHOUSE:
    if (n_ranks >= 5)
    {
      if (nBitsTable[SS] >= 5)
      {
        if ((SS & ShortRules_9_STRAIGHT) == ShortRules_9_STRAIGHT)
          return HandVal_HANDTYPE_VALUE(ShortRules_HandType_STFLUSH) + HandVal_TOP_CARD_VALUE(ShortDeck_Rank_9);
        else
          return HandVal_HANDTYPE_VALUE(ShortRules_HandType_FLUSH) + topFiveCardsTable[SS];
      }
      else if (nBitsTable[SC] >= 5)
      {
        if ((SC & ShortRules_9_STRAIGHT) == ShortRules_9_STRAIGHT)
          return HandVal_HANDTYPE_VALUE(ShortRules_HandType_STFLUSH) + HandVal_TOP_CARD_VALUE(ShortDeck_Rank_9);
        else
          return HandVal_HANDTYPE_VALUE(ShortRules_HandType_FLUSH) + topFiveCardsTable[SC];
      }
      else if (nBitsTable[SD] >= 5)
      {
        if ((SD & ShortRules_9_STRAIGHT) == ShortRules_9_STRAIGHT)
          return HandVal_HANDTYPE_VALUE(ShortRules_HandType_STFLUSH) + HandVal_TOP_CARD_VALUE(ShortDeck_Rank_9);
        else
          return HandVal_HANDTYPE_VALUE(ShortRules_HandType_FLUSH) + topFiveCardsTable[SD];
      }
      else if (nBitsTable[SH] >= 5)
      {
        if ((SH & ShortRules_9_STRAIGHT) == ShortRules_9_STRAIGHT)
          return HandVal_HANDTYPE_VALUE(ShortRules_HandType_STFLUSH) + HandVal_TOP_CARD_VALUE(ShortDeck_Rank_9);
        else
          return HandVal_HANDTYPE_VALUE(ShortRules_HandType_FLUSH) + topFiveCardsTable[SH];
      }
    };
    return HandVal_HANDTYPE_VALUE(ShortRules_HandType_FULLHOUSE) + stdCards;
    break;

  case StdRules_HandType_TRIPS:
    /* Trips outrank a Short Deck wheel. Do not upgrade this category to a
     * straight merely because A-6-7-8-9 is also present. */
    return ShortHandTypeMap[stdHandType] + stdCards;

  case StdRules_HandType_TWOPAIR:
  case StdRules_HandType_ONEPAIR:
  case StdRules_HandType_NOPAIR:
    if ((ranks & ShortRules_9_STRAIGHT) == ShortRules_9_STRAIGHT)
      return HandVal_HANDTYPE_VALUE(ShortRules_HandType_STRAIGHT) + HandVal_TOP_CARD_VALUE(ShortDeck_Rank_9);
    else
      return ShortHandTypeMap[stdHandType] + stdCards;
    break;

  default:
    /* Should not reach here */
    return 0;
  };

  return 0;
}

/* Straight-first uses the same HandVal layout, with category values 3
 * (trips) and 4 (straight). Values may only be compared within a profile. */
static inline HandVal
ShortDeck_StraightFirst_EVAL_N(ShortDeck_CardMask cards, int n_cards)
{
  HandVal value = ShortDeck_ShortRules_EVAL_N(cards, n_cards);
  uint32 type = HandVal_HANDTYPE(value);
  if (type == ShortRules_HandType_TRIPS)
  {
    uint32 ranks = ShortDeck_CardMask_CLUBS(cards) |
                   ShortDeck_CardMask_DIAMONDS(cards) |
                   ShortDeck_CardMask_HEARTS(cards) |
                   ShortDeck_CardMask_SPADES(cards);
    uint32 straight = straightTable[ranks];
    if (!straight && (ranks & ShortRules_9_STRAIGHT) == ShortRules_9_STRAIGHT)
      straight = ShortDeck_Rank_9;
    if (straight)
      return HandVal_HANDTYPE_VALUE(ShortRules_HandType_TRIPS) +
             HandVal_TOP_CARD_VALUE(straight);
    return HandVal_HANDTYPE_VALUE(ShortRules_HandType_STRAIGHT) + HandVal_CARDS(value);
  }
  if (type == ShortRules_HandType_STRAIGHT)
    return HandVal_HANDTYPE_VALUE(ShortRules_HandType_TRIPS) + HandVal_CARDS(value);
  return value;
}

#undef SC
#undef SH
#undef SD
#undef SS

#endif
