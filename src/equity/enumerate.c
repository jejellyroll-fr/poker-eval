/* enumerate.c -- functions to compute pot equity by enumerating outcomes
  Exports:
        enumExhaustive()	exhaustive enumeration of outcomes
        enumGameParams()	look up rule parameters by game type
        enumResultAlloc()	allocate ordering histograms in result object
        enumResultClear()	clear enumeration result object
        enumResultFree()	free ordering histograms in result object
        enumResultPrint()	print enumeration result object
        enumResultPrintTerse()	print enumeration result object, tersely
        enumSample()		monte carlo sampling of outcomes

   Copyright (C) Apr 2002, Michael Maurer.
 *
 * This program gives you software freedom; you can copy, convey,
 * propagate, redistribute and/or modify this program under the terms of
 * the GNU General Public License (GPL) as published by the Free Software
 * Foundation (FSF), either version 3 of the License, or (at your option)
 * any later version of the GPL published by the FSF.
 *
 * This program is distributed in the hope that it will be useful, but
 * WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
 * General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License along
 * with this program in a file in the toplevel directory called "GPLv3".
 * If not, see <http://www.gnu.org/licenses/>.
 */

#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdint.h>

#include <poker_eval/core/poker_defs.h>
#include <poker_eval/core/eval.h>
#include <poker_eval/games/eval_low.h>
#include <poker_eval/games/eval_low8.h>
#include <poker_eval/games/eval_low27.h>
#include <poker_eval/games/eval_joker_low.h>
#include <poker_eval/games/eval_joker_low8.h>
#include <poker_eval/games/eval_joker.h>
#include <poker_eval/games/eval_omaha.h>
#include <poker_eval/games/eval_fusion.h>
#include <poker_eval/games/eval_drawmaha.h>
#include <poker_eval/games/eval_pineapple.h>
#include <poker_eval/games/badugi_eval.h>
#include <poker_eval/games/split_draw.h>

#include <poker_eval/deck/deck_std.h>
#include <poker_eval/games/rules_std.h>

#include <poker_eval/core/enumerate.h>
#include <poker_eval/core/enumdefs.h>
#include <poker_eval/core/low_eval.h>
#include <poker_eval/core/universal_deck.h> // For Universal_ConvertStdToJoker
#include <poker_eval/deck/deck_short.h>
#include <poker_eval/deck/deck_astud.h>
#include <poker_eval/games/rules_short.h>
#include <poker_eval/games/rules_astud.h>
#include <poker_eval/games/eval_astud.h>
#include <poker_eval/games/eval_short.h>
#include <poker_eval/games/shortdeck_profiles.h>
#include <poker_eval/core/enumeration_adapters.h>
#include <poker_eval/core/low_qualifier.h>
#include <poker_eval/core/configurable_ranking.h>
#include <poker_eval/deck/generalized_deck.h>
#include <poker_eval/utils/micro_optimizations.h>
#include <poker_eval/core/eval_cache.h>

static inline LowHandVal apply_low_qualifier(LowHandVal value, low_qualifier_t qualifier)
{
  if (value == LowHandVal_NOTHING || qualifier == LOW_QUALIFIER_NONE)
    return value;
  return pe_low_qualify5(value, qualifier) ? value : LowHandVal_NOTHING;
}

static int mask_uses_only_ranks(StdDeck_CardMask mask, int first_rank)
{
  for (int card = 0; card < StdDeck_N_CARDS; ++card)
    if (StdDeck_CardMask_CARD_IS_SET(mask, card) && StdDeck_RANK(card) < first_rank)
      return 0;
  return 1;
}

static int shortdeck_validate_deal(StdDeck_CardMask pockets[],
                                   StdDeck_CardMask board,
                                   StdDeck_CardMask dead, int npockets,
                                   int nboard, int allow_combined_dead)
{
  StdDeck_CardMask used, overlap;
  if (!pockets || npockets < 1 || npockets > ENUM_MAXPLAYERS ||
      nboard < 0 || nboard > 5 || pe_shortdeck_validate_cards(board) ||
      pe_shortdeck_validate_cards(dead) || StdDeck_numCards(board) != nboard)
    return 1;
  StdDeck_CardMask_AND(overlap, board, dead);
  if (!allow_combined_dead && !StdDeck_CardMask_IS_EMPTY(overlap))
    return 1;
  used = board;
  for (int i = 0; i < npockets; ++i)
  {
    if (pe_shortdeck_validate_cards(pockets[i]) || StdDeck_numCards(pockets[i]) != 2)
      return 1;
    StdDeck_CardMask_AND(overlap, used, pockets[i]);
    if (!StdDeck_CardMask_IS_EMPTY(overlap) ||
        (!allow_combined_dead && StdDeck_CardMask_ANY_SET(dead, pockets[i])))
      return 1;
    StdDeck_CardMask_OR(used, used, pockets[i]);
  }
  StdDeck_CardMask_OR(used, used, dead);
  return StdDeck_numCards(used) + 5 - nboard > ShortDeck_N_CARDS;
}

/* Legacy split enumeration accepts the historical combined dead mask.
 * Check available cards before invoking the sampling macros, which otherwise
 * cannot terminate when the deck is exhausted. */
static int split_draw_deal_possible(StdDeck_CardMask pockets[], StdDeck_CardMask board,
                                    StdDeck_CardMask effective_dead, int npockets, int nboard)
{
  StdDeck_CardMask used, overlap;
  int missing = 0;
  if (!pockets || npockets < 1 || npockets > ENUM_MAXPLAYERS ||
      nboard != 0 || !StdDeck_CardMask_IS_EMPTY(board)) return 0;
  StdDeck_CardMask_RESET(used);
  for (int i = 0; i < npockets; ++i) {
    int count = StdDeck_numCards(pockets[i]);
    StdDeck_CardMask_AND(overlap, used, pockets[i]);
    if (count > 5 || !StdDeck_CardMask_IS_EMPTY(overlap)) return 0;
    missing += 5 - count;
    StdDeck_CardMask_OR(used, used, pockets[i]);
  }
  return missing <= StdDeck_N_CARDS - StdDeck_numCards(effective_dead);
}

static enum_gameparams_t enum_gameparams[] = {
    /* must be in same order as enum_game_t */
    /* {game, minpocket, maxpocket, maxboard, haslopot, hashipot, low_qualifier, name} */
    {game_holdem, 2, 2, 5, 0, 1, LOW_QUALIFIER_NONE, "Holdem Hi"},
    {game_holdem8, 2, 2, 5, 1, 1, LOW_QUALIFIER_8, "Holdem Hi/Low 8-or-better"},
    {game_omaha, 4, 4, 5, 0, 1, LOW_QUALIFIER_NONE, "Omaha Hi"},
    {game_omaha5, 5, 5, 5, 0, 1, LOW_QUALIFIER_NONE, "Omaha Hi 5cards"},
    {game_omaha6, 6, 6, 5, 0, 1, LOW_QUALIFIER_NONE, "Omaha Hi 6cards"},
    {game_omaha8, 4, 4, 5, 1, 1, LOW_QUALIFIER_8, "Omaha Hi/Low 8-or-better"},
    {game_omaha85, 5, 5, 5, 1, 1, LOW_QUALIFIER_8, "Omaha 5cards Hi/Low 8-or-better"},
    {game_omaha86, 6, 6, 5, 1, 1, LOW_QUALIFIER_8, "Omaha 6cards Hi/Low 8-or-better"},
    {game_7stud, 3, 7, 0, 0, 1, LOW_QUALIFIER_NONE, "7-card Stud Hi"},
    {game_7stud8, 3, 7, 0, 1, 1, LOW_QUALIFIER_8, "7-card Stud Hi/Low 8-or-better"},
    {game_7studnsq, 3, 7, 0, 1, 1, LOW_QUALIFIER_NONE, "7-card Stud Hi/Low no qualifier"},
    {game_razz, 3, 7, 0, 1, 0, LOW_QUALIFIER_NONE, "Razz (7-card Stud A-5 Low)"},
    {game_5draw, 0, 5, 0, 0, 1, LOW_QUALIFIER_NONE, "5-card Draw Hi with joker"},
    {game_5draw8, 0, 5, 0, 1, 1, LOW_QUALIFIER_8, "5-card Draw Hi/Low 8-or-better with joker"},
    {game_5drawnsq, 0, 5, 0, 1, 1, LOW_QUALIFIER_NONE, "5-card Draw Hi/Low no qualifier with joker"},
    {game_lowball, 0, 5, 0, 1, 0, LOW_QUALIFIER_NONE, "5-card Draw A-5 Lowball with joker"},
    {game_lowball27, 0, 5, 0, 1, 0, LOW_QUALIFIER_NONE, "5-card Draw 2-7 Lowball"},
    {game_sdholdem, 2, 2, 5, 0, 1, LOW_QUALIFIER_NONE, "ShortDeck Holdem NL Hi"},
    {game_doubleflop_holdem, 2, 2, 10, 0, 1, LOW_QUALIFIER_NONE, "Double Flop Holdem Hi"},
    {game_drawmaha, 5, 5, 5, 1, 1, LOW_QUALIFIER_NONE, "Drawmaha (Sviten Special)"},
    {game_pineapple, 3, 3, 5, 0, 1, LOW_QUALIFIER_NONE, "Pineapple Holdem"},
    {game_pineapple8, 3, 3, 5, 1, 1, LOW_QUALIFIER_8, "Pineapple Hi/Lo"},
    {game_27_triple_draw, 5, 5, 0, 1, 0, LOW_QUALIFIER_NONE, "2-7 Triple Draw"},
    {game_a5_triple_draw, 5, 5, 0, 1, 0, LOW_QUALIFIER_NONE, "A-5 Triple Draw"},
    {game_badacey, 5, 5, 0, 1, 1, LOW_QUALIFIER_NONE, "Badacey"},
    {game_badeucy, 5, 5, 0, 1, 1, LOW_QUALIFIER_NONE, "Badeucy"},
    {game_badugi, 4, 4, 0, 1, 0, LOW_QUALIFIER_NONE, "Badugi"},
    /* Fusion holds 2 hole cards preflop, 3 on the flop and 4 from the turn
       on, and is evaluated Omaha-style, so it accepts 2..4 hole cards. */
    {game_fusion, 2, 4, 5, 0, 1, LOW_QUALIFIER_NONE, "Fusion"},
    {game_courchevel, 5, 5, 5, 0, 1, LOW_QUALIFIER_NONE, "Courchevel"},
    {game_courchevel8, 5, 5, 5, 1, 1, LOW_QUALIFIER_8, "Courchevel Hi/Lo 8-or-better"},
    {game_irish, 4, 4, 5, 0, 1, LOW_QUALIFIER_NONE, "Irish Poker"},
    {game_ofc, 13, 13, 0, 0, 1, LOW_QUALIFIER_NONE, "Open Face Chinese"},
    {game_manila, 2, 2, 5, 0, 1, LOW_QUALIFIER_NONE, "Manila Poker"},
    {game_pineapple_crazy, 3, 3, 5, 0, 1, LOW_QUALIFIER_NONE, "Crazy Pineapple"},
    {game_pineapple_lazy, 3, 3, 5, 0, 1, LOW_QUALIFIER_NONE, "Lazy Pineapple (Tahoe)"},
    {game_royal, 2, 2, 5, 0, 1, LOW_QUALIFIER_NONE, "Royal Hold'em (20-card deck)"},
    {game_astud, 3, 7, 0, 0, 1, LOW_QUALIFIER_NONE, "Asian / Spanish Stud"},
    {game_italian, 2, 2, 5, 0, 1, LOW_QUALIFIER_NONE, "Italian Poker"},
    {game_archie, 5, 5, 0, 1, 1, LOW_QUALIFIER_8, "Archie Triple Draw Hi/Lo"},
    {game_badugi_hilo, 4, 4, 0, 1, 1, LOW_QUALIFIER_NONE, "Badugi Hi/Lo"},
    {game_drawmaha49, 5, 5, 5, 1, 1, LOW_QUALIFIER_NONE, "Drawmaha 49"},
    {game_drawmaha_zero, 5, 5, 5, 1, 1, LOW_QUALIFIER_NONE, "Drawmaha Zero"},
    {game_drawmaha_dugi, 5, 5, 5, 1, 1, LOW_QUALIFIER_NONE, "Drawmaha Low-Dugi"},
    {game_doubleboard_omaha85, 5, 5, 10, 1, 1, LOW_QUALIFIER_8, "Double-board Omaha 5 Hi/Lo"},
    {game_chinese13, 13, 13, 0, 0, 1, LOW_QUALIFIER_NONE, "Classic Chinese Poker 13-card"},
    {game_5draw_std, 0, 5, 0, 0, 1, LOW_QUALIFIER_NONE, "5-card Draw Hi"},
    {game_5draw8_std, 0, 5, 0, 1, 1, LOW_QUALIFIER_8, "5-card Draw Hi/Low 8-or-better"},
    {game_5drawnsq_std, 0, 5, 0, 1, 1, LOW_QUALIFIER_NONE, "5-card Draw Hi/Low no qualifier"},
    {game_soko, 0, 5, 0, 0, 1, LOW_QUALIFIER_NONE, "Sökö (Canadian Stud) Hi"},
    {game_sdholdem_straight_first, 2, 2, 5, 0, 1, LOW_QUALIFIER_NONE, "Short Deck Holdem Straight First V1"},
};

/* INNER_LOOP is executed in every iteration of the combinatorial enumerator
   macros DECK_ENUMERATE_n_CARDS_D() and DECK_ENUMERATE_PERMUTATIONS_D.  It
   evaluates each player's hand based on the enumerated community cards and
   accumulates statistics on wins, ties, losses, and pot equity.

   Macro argument:
    evalwrap -- code that evaluates pockets[i], board, sharedCards, and/or
              unsharedCards[i] as a poker hand, then stores the result
                    in hival[i] and loval[i] and stores an error code in err
   Loop variable: either of
    StdDeck_CardMask sharedCards;
    StdDeck_CardMask unsharedCards[];
   Inputs:
    StdDeck_CardMask pockets[];
        StdDeck_CardMask board;
        int npockets;
   Outputs:
    enum_result_t *result;
*/

#define INNER_LOOP(evalwrap)                                                 \
  do                                                                         \
  {                                                                          \
    int i;                                                                   \
    HandVal hival[ENUM_MAXPLAYERS];                                          \
    LowHandVal loval[ENUM_MAXPLAYERS];                                       \
    HandVal besthi = HandVal_NOTHING;                                        \
    LowHandVal bestlo = LowHandVal_NOTHING;                                  \
    int hishare = 0;                                                         \
    int loshare = 0;                                                         \
    double hipot, lopot;                                                     \
    /* find winning hands for high and low */                                \
    for (i = 0; i < npockets; i++)                                           \
    {                                                                        \
      int err;                                                               \
      {                                                                      \
        evalwrap                                                             \
      }                                                                      \
      if (err != 0)                                                          \
        return 1000 + err;                                                   \
      if (hival[i] != HandVal_NOTHING)                                       \
      {                                                                      \
        if (hival[i] > besthi)                                               \
        {                                                                    \
          besthi = hival[i];                                                 \
          hishare = 1;                                                       \
        }                                                                    \
        else if (hival[i] == besthi)                                         \
        {                                                                    \
          hishare++;                                                         \
        }                                                                    \
      }                                                                      \
      if (loval[i] != LowHandVal_NOTHING)                                    \
      {                                                                      \
        if (loval[i] < bestlo)                                               \
        {                                                                    \
          bestlo = loval[i];                                                 \
          loshare = 1;                                                       \
        }                                                                    \
        else if (loval[i] == bestlo)                                         \
        {                                                                    \
          loshare++;                                                         \
        }                                                                    \
      }                                                                      \
    }                                                                        \
    /* now award pot fractions to winning hands */                           \
    if (likely(bestlo != LowHandVal_NOTHING &&                               \
               besthi != HandVal_NOTHING))                                   \
    {                                                                        \
      hipot = get_hishare_half_reciprocal(hishare);                          \
      lopot = get_hishare_half_reciprocal(loshare);                          \
    }                                                                        \
    else if (likely(bestlo == LowHandVal_NOTHING &&                          \
                    besthi != HandVal_NOTHING))                              \
    {                                                                        \
      hipot = get_hishare_reciprocal(hishare);                               \
      lopot = 0;                                                             \
    }                                                                        \
    else if (unlikely(bestlo != LowHandVal_NOTHING &&                        \
                      besthi == HandVal_NOTHING))                            \
    {                                                                        \
      hipot = 0;                                                             \
      lopot = get_hishare_reciprocal(loshare);                               \
    }                                                                        \
    else                                                                     \
    {                                                                        \
      hipot = lopot = 0;                                                     \
    }                                                                        \
    for (i = 0; i < npockets; i++)                                           \
    {                                                                        \
      double potfrac = 0;                                                    \
      int H = 0, L = 0;                                                      \
      if (hival[i] != HandVal_NOTHING)                                       \
      {                                                                      \
        if (hival[i] == besthi)                                              \
        {                                                                    \
          H = hishare;                                                       \
          potfrac += hipot;                                                  \
          if (hishare == 1)                                                  \
            result->nwinhi[i]++;                                             \
          else                                                               \
            result->ntiehi[i]++;                                             \
        }                                                                    \
        else                                                                 \
        {                                                                    \
          result->nlosehi[i]++;                                              \
        }                                                                    \
      }                                                                      \
      if (loval[i] != LowHandVal_NOTHING)                                    \
      {                                                                      \
        if (loval[i] == bestlo)                                              \
        {                                                                    \
          L = loshare;                                                       \
          potfrac += lopot;                                                  \
          if (loshare == 1)                                                  \
            result->nwinlo[i]++;                                             \
          else                                                               \
            result->ntielo[i]++;                                             \
        }                                                                    \
        else                                                                 \
        {                                                                    \
          result->nloselo[i]++;                                              \
        }                                                                    \
      }                                                                      \
      result->nsharehi[i][H]++;                                              \
      result->nsharelo[i][L]++;                                              \
      result->nshare[i][H][L]++;                                             \
      if (besthi != HandVal_NOTHING && hival[i] == besthi && hishare == 1 &&       \
          (bestlo == LowHandVal_NOTHING || (loval[i] == bestlo && loshare == 1)))  \
      {                                                                      \
        result->nscoop[i]++;                                                 \
      }                                                                      \
      result->ev[i] += potfrac;                                              \
    }                                                                        \
    if (result->ordering != NULL)                                            \
    {                                                                        \
      if (result->ordering->mode == enum_ordering_mode_hi)                   \
      {                                                                      \
        int hiranks[ENUM_ORDERING_MAXPLAYERS];                               \
        ENUM_ORDERING_RANK_HI(hival, HandVal_NOTHING, npockets, hiranks);    \
        ENUM_ORDERING_INCREMENT(result->ordering, npockets, hiranks);        \
      }                                                                      \
      if (result->ordering->mode == enum_ordering_mode_lo)                   \
      {                                                                      \
        int loranks[ENUM_ORDERING_MAXPLAYERS];                               \
        ENUM_ORDERING_RANK_LO(loval, LowHandVal_NOTHING, npockets, loranks); \
        ENUM_ORDERING_INCREMENT(result->ordering, npockets, loranks);        \
      }                                                                      \
      if (result->ordering->mode == enum_ordering_mode_hilo)                 \
      {                                                                      \
        int hiranks[ENUM_ORDERING_MAXPLAYERS_HILO];                          \
        int loranks[ENUM_ORDERING_MAXPLAYERS_HILO];                          \
        ENUM_ORDERING_RANK_HI(hival, HandVal_NOTHING, npockets, hiranks);    \
        ENUM_ORDERING_RANK_LO(loval, LowHandVal_NOTHING, npockets, loranks); \
        ENUM_ORDERING_INCREMENT_HILO(result->ordering, npockets,             \
                                     hiranks, loranks);                      \
      }                                                                      \
    }                                                                        \
    result->nsamples++;                                                      \
  } while (0);

static inline HandVal italian_adjust_handval(HandVal value)
{
  unsigned int category = HandVal_HANDTYPE(value);
  if (category == StdRules_HandType_FLUSH)
    category = StdRules_HandType_FULLHOUSE;
  else if (category == StdRules_HandType_FULLHOUSE)
    category = StdRules_HandType_FLUSH;
  return (value & ~HandVal_HANDTYPE_MASK) |
         HandVal_HANDTYPE_VALUE(category);
}

/* A ten-card board is represented by the public card-mask argument in deck
 * order: the first five cards belong to board one and the next five to board
 * two.  For the usual nboard <= 5 form, the supplied prefix is shared by both
 * boards and the remaining cards are dealt independently. */
static void split_double_board(StdDeck_CardMask supplied,
                               StdDeck_CardMask *board1,
                               StdDeck_CardMask *board2)
{
  int seen = 0;
  StdDeck_CardMask_RESET(*board1);
  StdDeck_CardMask_RESET(*board2);
  for (int card = 0; card < StdDeck_N_CARDS; ++card)
    if (StdDeck_CardMask_CARD_IS_SET(supplied, card))
    {
      if (seen++ < 5)
        StdDeck_CardMask_SET(*board1, card);
      else
        StdDeck_CardMask_SET(*board2, card);
    }
}

typedef struct
{
  StdDeck_CardMask board1;
  StdDeck_CardMask board2;
} enum_double_board_override_t;

#define INNER_LOOP_HOLDEM                                 \
  INNER_LOOP({                                            \
    StdDeck_CardMask _hand;                               \
    StdDeck_CardMask _finalBoard;                         \
    StdDeck_CardMask_OR(_finalBoard, board, sharedCards); \
    StdDeck_CardMask_OR(_hand, pockets[i], _finalBoard);  \
    hival[i] = StdDeck_StdRules_EVAL_N_Cached(_hand, 7);  \
    if (game == game_italian)                              \
      hival[i] = italian_adjust_handval(hival[i]);         \
    loval[i] = LowHandVal_NOTHING;                        \
    err = 0;                                              \
  })

#define INNER_LOOP_SDHOLDEM                                 \
  INNER_LOOP({                                              \
    ShortDeck_CardMask _hand;                               \
    ShortDeck_CardMask _finalBoard;                         \
    ShortDeck_CardMask_OR(_finalBoard, board, sharedCards); \
    ShortDeck_CardMask_OR(_hand, pockets[i], _finalBoard);  \
    hival[i] = game == game_sdholdem_straight_first         \
        ? ShortDeck_StraightFirst_EVAL_N(_hand, 7)         \
        : ShortDeck_ShortRules_EVAL_N(_hand, 7);           \
    loval[i] = LowHandVal_NOTHING;                          \
    err = 0;                                                \
  })

#define INNER_LOOP_HOLDEM8                                \
  INNER_LOOP({                                            \
    StdDeck_CardMask _hand;                               \
    StdDeck_CardMask _finalBoard;                         \
    StdDeck_CardMask_OR(_finalBoard, board, sharedCards); \
    StdDeck_CardMask_OR(_hand, pockets[i], _finalBoard);  \
    hival[i] = StdDeck_StdRules_EVAL_N_Cached(_hand, 7);  \
    loval[i] = StdDeck_Lowball8_EVAL(_hand, 7);           \
    loval[i] = apply_low_qualifier(loval[i], LOW_QUALIFIER_8); \
    err = 0;                                              \
  })

static inline int evaluate_best_two_hole_holdem(StdDeck_CardMask pocket,
                                                StdDeck_CardMask final_board,
                                                int expected_hole_cards,
                                                HandVal *value)
{
  int hole_cards[4];
  int hole_count = 0;
  HandVal best = HandVal_NOTHING;

  if (!value || expected_hole_cards < 2 || expected_hole_cards > 4 ||
      StdDeck_numCards(final_board) != 5)
    return 1;

  for (int card = 0; card < StdDeck_N_CARDS; ++card)
  {
    if (StdDeck_CardMask_CARD_IS_SET(pocket, card))
    {
      if (hole_count >= expected_hole_cards)
        return 1;
      hole_cards[hole_count++] = card;
    }
  }
  if (hole_count != expected_hole_cards)
    return 1;

  for (int first = 0; first < hole_count - 1; ++first)
  {
    for (int second = first + 1; second < hole_count; ++second)
    {
      StdDeck_CardMask candidate;
      StdDeck_CardMask_RESET(candidate);
      StdDeck_CardMask_SET(candidate, hole_cards[first]);
      StdDeck_CardMask_SET(candidate, hole_cards[second]);
      StdDeck_CardMask_OR(candidate, candidate, final_board);
      HandVal current = StdDeck_StdRules_EVAL_N_Cached(candidate, 7);
      if (current > best)
        best = current;
    }
  }

  *value = best;
  return best == HandVal_NOTHING;
}

/* Hi/Lo variant of the above: choose the best two hole cards independently
 * for the high and the low hand (like Omaha Hi/Lo, the low may use a
 * different pair than the high). The low result is already qualified. */
static int evaluate_best_two_hole_holdem8(StdDeck_CardMask pocket,
                                          StdDeck_CardMask final_board,
                                          int expected_hole_cards,
                                          HandVal *hivalue,
                                          HandVal *lovalue)
{
  int hole_cards[4];
  int hole_count = 0;
  HandVal best_hi = HandVal_NOTHING;
  LowHandVal best_lo = LowHandVal_NOTHING;

  if (!hivalue || !lovalue || expected_hole_cards < 2 || expected_hole_cards > 4 ||
      StdDeck_numCards(final_board) != 5)
    return 1;

  for (int card = 0; card < StdDeck_N_CARDS; ++card)
  {
    if (StdDeck_CardMask_CARD_IS_SET(pocket, card))
    {
      if (hole_count >= expected_hole_cards)
        return 1;
      hole_cards[hole_count++] = card;
    }
  }
  if (hole_count != expected_hole_cards)
    return 1;

  for (int first = 0; first < hole_count - 1; ++first)
  {
    for (int second = first + 1; second < hole_count; ++second)
    {
      StdDeck_CardMask candidate;
      StdDeck_CardMask_RESET(candidate);
      StdDeck_CardMask_SET(candidate, hole_cards[first]);
      StdDeck_CardMask_SET(candidate, hole_cards[second]);
      StdDeck_CardMask_OR(candidate, candidate, final_board);
      HandVal current = StdDeck_StdRules_EVAL_N_Cached(candidate, 7);
      if (current > best_hi)
        best_hi = current;
      LowHandVal low = StdDeck_Lowball8_EVAL(candidate, 7);
      low = apply_low_qualifier(low, LOW_QUALIFIER_8);
      if (low < best_lo)
        best_lo = low;
    }
  }

  *hivalue = best_hi;
  *lovalue = best_lo;
  return best_hi == HandVal_NOTHING;
}

/* Commit each player's Crazy Pineapple discard.
 *
 * In Crazy Pineapple the third card is thrown away after the flop, so the
 * decision may use the flop but not the turn or the river. Modelling it as
 * "best two of three against the final board" - what game_pineapple does -
 * would hand the player information they did not have and overstate equity.
 *
 * For every player and every candidate discard, this measures that player's
 * equity over all runouts that were still possible when the decision was made,
 * with opponents holding all three cards, then keeps the best pair. The chosen
 * two cards are what the caller plays out.
 *
 * `board` must contain exactly the flop. A mask cannot represent street order.
 * Returns 0 on success, 1 if the flop is unknown or a pocket is malformed.
 */
/* A known flop must be a three-card subset of the ordered board. */
int pe_crazy_pineapple_flop_valid(StdDeck_CardMask board, StdDeck_CardMask flop)
{
  StdDeck_CardMask intersection;
  StdDeck_CardMask_RESET(intersection);
  StdDeck_CardMask_AND(intersection, board, flop);
  return StdDeck_numCards(board) >= 3 && StdDeck_numCards(board) <= 5 &&
         StdDeck_numCards(flop) == 3 && StdDeck_CardMask_EQUAL(intersection, flop);
}

int pe_crazy_pineapple_commit(StdDeck_CardMask pockets[], int npockets,
                              StdDeck_CardMask board, StdDeck_CardMask dead,
                              StdDeck_CardMask committed[])
{
  StdDeck_CardMask flop;
  StdDeck_CardMask decided_dead;
  int flop_cards[3];
  int nflop = 0;

  if (npockets < 1 || npockets > ENUM_MAXPLAYERS || StdDeck_numCards(board) != 3)
    return 1;

  /* A mask has no street order. Require the caller to supply the flop alone. */
  StdDeck_CardMask_RESET(flop);
  for (int card = 0; card < StdDeck_N_CARDS && nflop < 3; ++card)
    if (StdDeck_CardMask_CARD_IS_SET(board, card))
      flop_cards[nflop++] = card;
  if (nflop != 3)
    return 1;
  for (int i = 0; i < 3; ++i)
    StdDeck_CardMask_SET(flop, flop_cards[i]);

  /* Cards that were already accounted for when the discard was made: every
     player's three hole cards, the flop, and any dead cards. The turn and
     river are unknown at that point even when the caller supplied them. */
  StdDeck_CardMask_RESET(decided_dead);
  StdDeck_CardMask_OR(decided_dead, decided_dead, flop);
  StdDeck_CardMask_OR(decided_dead, decided_dead, dead);
  for (int p = 0; p < npockets; ++p)
    StdDeck_CardMask_OR(decided_dead, decided_dead, pockets[p]);

  for (int p = 0; p < npockets; ++p)
  {
    int hole[3];
    int nhole = 0;
    double best_equity = -1.0;

    if (StdDeck_numCards(pockets[p]) != 3 || StdDeck_CardMask_ANY_SET(pockets[p], flop))
      return 1;
    for (int card = 0; card < StdDeck_N_CARDS && nhole < 3; ++card)
      if (StdDeck_CardMask_CARD_IS_SET(pockets[p], card))
        hole[nhole++] = card;
    if (nhole != 3)
      return 1;

    StdDeck_CardMask_RESET(committed[p]);

    for (int discard = 0; discard < 3; ++discard)
    {
      StdDeck_CardMask keep;
      double equity = 0.0;
      long runouts = 0;

      StdDeck_CardMask_RESET(keep);
      for (int i = 0; i < 3; ++i)
        if (i != discard)
          StdDeck_CardMask_SET(keep, hole[i]);

      /* Enumerate every turn/river pair that was still live at the flop. */
      for (int turn = 0; turn < StdDeck_N_CARDS; ++turn)
      {
        if (StdDeck_CardMask_CARD_IS_SET(decided_dead, turn))
          continue;
        for (int river = turn + 1; river < StdDeck_N_CARDS; ++river)
        {
          StdDeck_CardMask final_board;
          HandVal mine;
          StdDeck_CardMask mine_hand;
          int winners = 1;
          int beaten = 0;

          if (StdDeck_CardMask_CARD_IS_SET(decided_dead, river))
            continue;

          final_board = flop;
          StdDeck_CardMask_SET(final_board, turn);
          StdDeck_CardMask_SET(final_board, river);

          StdDeck_CardMask_OR(mine_hand, keep, final_board);
          mine = StdDeck_StdRules_EVAL_N(mine_hand, 7);

          /* Opponents still hold three cards and play their best two. */
          for (int o = 0; o < npockets && !beaten; ++o)
          {
            HandVal theirs;
            if (o == p)
              continue;
            if (evaluate_best_two_hole_holdem(pockets[o], final_board, 3, &theirs))
              return 1;
            if (theirs > mine)
              beaten = 1;
            else if (theirs == mine)
              winners++;
          }

          if (!beaten)
            equity += 1.0 / (double)winners;
          runouts++;
        }
      }

      if (runouts > 0)
        equity /= (double)runouts;

      if (equity > best_equity)
      {
        best_equity = equity;
        committed[p] = keep;
      }
    }

    if (best_equity < 0.0)
      return 1;
  }

  return 0;
}

#define INNER_LOOP_DISCARD_HOLDEM(expected_hole_cards)       \
  INNER_LOOP({                                                \
    StdDeck_CardMask _finalBoard;                             \
    StdDeck_CardMask_OR(_finalBoard, board, sharedCards);     \
    err = evaluate_best_two_hole_holdem(pockets[i],           \
                                        _finalBoard,          \
                                        (expected_hole_cards),\
                                        &hival[i]);           \
    loval[i] = LowHandVal_NOTHING;                            \
  })

#define INNER_LOOP_PINEAPPLE INNER_LOOP_DISCARD_HOLDEM(3)
#define INNER_LOOP_IRISH INNER_LOOP_DISCARD_HOLDEM(4)

/* Lazy Pineapple (Tahoe): all three hole cards reach showdown and the best two
   play. That is what INNER_LOOP_DISCARD_HOLDEM(3) already computes, so this is
   deliberately the same evaluation as game_pineapple; the separate game exists
   so callers can name the variant they mean. */
#define INNER_LOOP_PINEAPPLE_LAZY INNER_LOOP_DISCARD_HOLDEM(3)

/* Crazy Pineapple: the discard is committed on the flop, so the two surviving
   cards are fixed before this loop runs (see pe_crazy_pineapple_commit) and play
   out as an ordinary Hold'em pocket. */
#define INNER_LOOP_PINEAPPLE_CRAZY                            \
  INNER_LOOP({                                                \
    StdDeck_CardMask _finalBoard;                             \
    StdDeck_CardMask _crazyHand;                              \
    StdDeck_CardMask_OR(_finalBoard, board, sharedCards);     \
    StdDeck_CardMask_OR(_crazyHand, _committed[i],            \
                        _finalBoard);                         \
    hival[i] = StdDeck_StdRules_EVAL_N(_crazyHand, 7);        \
    loval[i] = LowHandVal_NOTHING;                            \
    err = 0;                                                  \
  })

#define INNER_LOOP_PINEAPPLE8                                 \
  INNER_LOOP({                                                \
    StdDeck_CardMask _finalBoard;                             \
    StdDeck_CardMask_OR(_finalBoard, board, sharedCards);     \
    err = evaluate_best_two_hole_holdem8(pockets[i],          \
                                         _finalBoard,         \
                                         3,                   \
                                         &hival[i],           \
                                         &loval[i]);          \
  })

#define INNER_LOOP_OMAHA                                      \
  INNER_LOOP({                                                \
    StdDeck_CardMask _finalBoard;                             \
    StdDeck_CardMask_OR(_finalBoard, board, sharedCards);     \
    int nboard = StdDeck_numCards(_finalBoard);               \
    if (nboard < 3)                                           \
    {                                                         \
      /* Not enough board cards for Omaha evaluation */       \
      hival[i] = HandVal_NOTHING;                             \
      err = 0;                                                \
    }                                                         \
    else                                                      \
    {                                                         \
      err = StdDeck_OmahaHiLow8_EVAL(pockets[i], _finalBoard, \
                                     &hival[i], NULL);        \
    }                                                         \
    loval[i] = LowHandVal_NOTHING;                            \
  })

#define INNER_LOOP_OMAHA5                                     \
  INNER_LOOP({                                                \
    StdDeck_CardMask _finalBoard;                             \
    StdDeck_CardMask_OR(_finalBoard, board, sharedCards);     \
    int nboard = StdDeck_numCards(_finalBoard);               \
    if (nboard < 3)                                           \
    {                                                         \
      /* Not enough board cards for Omaha evaluation */       \
      hival[i] = HandVal_NOTHING;                             \
      err = 0;                                                \
    }                                                         \
    else                                                      \
    {                                                         \
      err = StdDeck_OmahaHiLow8_EVAL(pockets[i], _finalBoard, \
                                     &hival[i], NULL);        \
    }                                                         \
    loval[i] = LowHandVal_NOTHING;                            \
  })

#define INNER_LOOP_OMAHA6                                     \
  INNER_LOOP({                                                \
    StdDeck_CardMask _finalBoard;                             \
    StdDeck_CardMask_OR(_finalBoard, board, sharedCards);     \
    int nboard = StdDeck_numCards(_finalBoard);               \
    if (nboard < 3)                                           \
    {                                                         \
      /* Not enough board cards for Omaha evaluation */       \
      hival[i] = HandVal_NOTHING;                             \
      err = 0;                                                \
    }                                                         \
    else                                                      \
    {                                                         \
      err = StdDeck_OmahaHiLow8_EVAL(pockets[i], _finalBoard, \
                                     &hival[i], NULL);        \
    }                                                         \
    loval[i] = LowHandVal_NOTHING;                            \
  })

#define INNER_LOOP_OMAHA8                                     \
  INNER_LOOP({                                                \
    StdDeck_CardMask _finalBoard;                             \
    StdDeck_CardMask_OR(_finalBoard, board, sharedCards);     \
    int nboard = StdDeck_numCards(_finalBoard);               \
    if (nboard < 3)                                           \
    {                                                         \
      /* Not enough board cards for Omaha evaluation */       \
      hival[i] = HandVal_NOTHING;                             \
      loval[i] = LowHandVal_NOTHING;                          \
      err = 0;                                                \
    }                                                         \
    else                                                      \
    {                                                         \
      err = StdDeck_OmahaHiLow8_EVAL(pockets[i], _finalBoard, \
                                     &hival[i], &loval[i]);   \
      if (err == 0)                                           \
        loval[i] = apply_low_qualifier(loval[i], LOW_QUALIFIER_8); \
      else                                                    \
        loval[i] = LowHandVal_NOTHING;                        \
    }                                                         \
  })

#define INNER_LOOP_OMAHA85                                    \
  INNER_LOOP({                                                \
    StdDeck_CardMask _finalBoard;                             \
    StdDeck_CardMask_OR(_finalBoard, board, sharedCards);     \
    int nboard = StdDeck_numCards(_finalBoard);               \
    if (nboard < 3)                                           \
    {                                                         \
      /* Not enough board cards for Omaha evaluation */       \
      hival[i] = HandVal_NOTHING;                             \
      loval[i] = LowHandVal_NOTHING;                          \
      err = 0;                                                \
    }                                                         \
    else                                                      \
    {                                                         \
      err = StdDeck_OmahaHiLow8_EVAL(pockets[i], _finalBoard, \
                                     &hival[i], &loval[i]);   \
      if (err == 0)                                           \
        loval[i] = apply_low_qualifier(loval[i], LOW_QUALIFIER_8); \
      else                                                    \
        loval[i] = LowHandVal_NOTHING;                        \
    }                                                         \
  })

#define INNER_LOOP_OMAHA86                                    \
  INNER_LOOP({                                                \
    StdDeck_CardMask _finalBoard;                             \
    StdDeck_CardMask_OR(_finalBoard, board, sharedCards);     \
    int nboard = StdDeck_numCards(_finalBoard);               \
    if (nboard < 3)                                           \
    {                                                         \
      /* Not enough board cards for Omaha evaluation */       \
      hival[i] = HandVal_NOTHING;                             \
      loval[i] = LowHandVal_NOTHING;                          \
      err = 0;                                                \
    }                                                         \
    else                                                      \
    {                                                         \
      err = StdDeck_OmahaHiLow8_EVAL(pockets[i], _finalBoard, \
                                     &hival[i], &loval[i]);   \
      if (err == 0)                                           \
        loval[i] = apply_low_qualifier(loval[i], LOW_QUALIFIER_8); \
      else                                                    \
        loval[i] = LowHandVal_NOTHING;                        \
    }                                                         \
  })

/* Courchevel: 5 hole cards, Omaha-style evaluation (2+3 rule) */
#define INNER_LOOP_COURCHEVEL                                 \
  INNER_LOOP({                                                \
    StdDeck_CardMask _finalBoard;                             \
    StdDeck_CardMask_OR(_finalBoard, board, sharedCards);     \
    int nboard = StdDeck_numCards(_finalBoard);               \
    if (nboard < 3)                                           \
    {                                                         \
      /* Not enough board cards for Courchevel evaluation */  \
      hival[i] = HandVal_NOTHING;                             \
      err = 0;                                                \
    }                                                         \
    else                                                      \
    {                                                         \
      err = StdDeck_OmahaHiLow8_EVAL(pockets[i], _finalBoard, \
                                     &hival[i], NULL);        \
    }                                                         \
    loval[i] = LowHandVal_NOTHING;                            \
  })

/* Courchevel Hi/Lo: 5 hole cards, Omaha Hi/Lo-style evaluation */
#define INNER_LOOP_COURCHEVEL8                                \
  INNER_LOOP({                                                \
    StdDeck_CardMask _finalBoard;                             \
    StdDeck_CardMask_OR(_finalBoard, board, sharedCards);     \
    int nboard = StdDeck_numCards(_finalBoard);               \
    if (nboard < 3)                                           \
    {                                                         \
      /* Not enough board cards for Courchevel evaluation */  \
      hival[i] = HandVal_NOTHING;                             \
      loval[i] = LowHandVal_NOTHING;                          \
      err = 0;                                                \
    }                                                         \
    else                                                      \
    {                                                         \
      err = StdDeck_OmahaHiLow8_EVAL(pockets[i], _finalBoard, \
                                     &hival[i], &loval[i]);   \
      if (err == 0)                                           \
        loval[i] = apply_low_qualifier(loval[i], LOW_QUALIFIER_8); \
      else                                                    \
        loval[i] = LowHandVal_NOTHING;                        \
    }                                                         \
  })

/* The enum engine awards the low side to the *smallest* LowHandVal, and only
 * to values below LowHandVal_NOTHING.  These map high-is-better values onto
 * that range, reversed, so they can be played on the low side.
 *
 * A Badugi value keeps its hand type (0..3) in bits 28-31 and its cards in
 * bits 9-24: packing the type down to bits 25-26 gives at most 0x07FFFFFF,
 * below LowHandVal_NOTHING, while keeping the order. */
static LowHandVal badugi_low_value(BadugiHandVal badugi)
{
  uint32_t packed;

  if (badugi == BadugiHandVal_NOTHING)
    return LowHandVal_NOTHING;
  packed = ((uint32_t)BadugiHandVal_HANDTYPE(badugi) << 25) |
           (badugi & 0x01FFFFFFu);
  return (LowHandVal)(0x07FFFFFFu - packed);
}

/* A standard high HandVal never exceeds LowHandVal_NOTHING - 1 (a royal
 * flush), so reversing it inside that range keeps every value playable. */
static LowHandVal high_value_as_low(HandVal value)
{
  if (value == HandVal_NOTHING)
    return LowHandVal_NOTHING;
  return (LowHandVal)((LowHandVal_NOTHING - 1u) - (uint32_t)value);
}

/* Cards to deal to complete each Drawmaha pocket to five cards, then the
   board to five, in numToDeal[0..npockets].  Returns 1 when some pocket
   misses a card, 0 when every pocket is complete, -1 on an oversized hand. */
static int drawmaha_deal_plan(StdDeck_CardMask pockets[], int npockets,
                              int nboard, int numToDeal[])
{
  int missing = 0;

  if (nboard < 0 || nboard > 5)
    return -1;
  for (int p = 0; p < npockets; ++p)
  {
    numToDeal[p] = 5 - StdDeck_numCards(pockets[p]);
    if (numToDeal[p] < 0)
      return -1;
    if (numToDeal[p] > 0)
      missing = 1;
  }
  numToDeal[npockets] = 5 - nboard;
  return missing;
}

static LowHandVal drawmaha_variant_low(StdDeck_CardMask hand, enum_game_t variant)
{
  if (variant == game_drawmaha_dugi)
    return badugi_low_value(
        StdDeck_BadugiRules_EVAL_N(hand, StdDeck_numCards(hand)));

  if (variant == game_drawmaha_zero)
    return pe_eval_low_a5(hand);

  /* Drawmaha 49 uses the sum of A=1..K=13 as its low-point value.  The
   * high bits hold the point total and the lower bits retain a deterministic
   * tie breaker, so lower totals compare better through LowHandVal. */
  int points = 0;
  for (int card = 0; card < StdDeck_N_CARDS; ++card)
    if (StdDeck_CardMask_CARD_IS_SET(hand, card))
    {
      int rank = StdDeck_RANK(card);
      points += rank == StdDeck_Rank_ACE ? 1 : rank + 2;
    }
  if (points > 49)
    return LowHandVal_NOTHING;
  return (LowHandVal)((points << 16) |
                      ((unsigned int)StdDeck_StdRules_EVAL_N(hand, 5) & 0xFFFFU));
}

/* Evaluates one Drawmaha hand: the Omaha hand on the high side, the
   five-card hand on the low side. */
#define DRAWMAHA_EVAL(_pocket, _finalBoard)                             \
  do                                                                    \
  {                                                                     \
    if (StdDeck_numCards(_finalBoard) < 3)                              \
    {                                                                   \
      /* Not enough board cards for Drawmaha evaluation */              \
      hival[i] = HandVal_NOTHING;                                       \
      loval[i] = LowHandVal_NOTHING;                                    \
      err = 0;                                                          \
    }                                                                   \
    else                                                                \
    {                                                                   \
      err = StdDeck_DrawmahaRules_EVAL_OPTIMAL(_pocket, _finalBoard,    \
                                               &hival[i], &loval[i]);   \
      /* The second half plays the five-card hand: the best draw hand  \
         for Drawmaha, reversed so the low side can award it. */        \
      if (err == 0 && game == game_drawmaha)                            \
        loval[i] = high_value_as_low(StdDeck_StdRules_EVAL_N(_pocket, 5)); \
      else if (err == 0)                                                \
        loval[i] = drawmaha_variant_low(_pocket, game);                 \
    }                                                                   \
  } while (0)

#define INNER_LOOP_DRAWMAHA                                             \
  INNER_LOOP({                                                          \
    StdDeck_CardMask _finalBoard;                                       \
    StdDeck_CardMask_OR(_finalBoard, board, sharedCards);               \
    DRAWMAHA_EVAL(pockets[i], _finalBoard);                             \
  })

/* Drawmaha with pockets still to complete: unsharedCards[i] completes
   pocket i and unsharedCards[npockets] completes the board. */
#define INNER_LOOP_DRAWMAHA_DEALT                                       \
  INNER_LOOP({                                                          \
    StdDeck_CardMask _pocket;                                           \
    StdDeck_CardMask _finalBoard;                                       \
    StdDeck_CardMask_OR(_pocket, pockets[i], unsharedCards[i]);         \
    StdDeck_CardMask_OR(_finalBoard, board, unsharedCards[npockets]);   \
    DRAWMAHA_EVAL(_pocket, _finalBoard);                                \
  })

#define INNER_LOOP_7STUD                                      \
  INNER_LOOP({                                                \
    StdDeck_CardMask _hand;                                   \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]); \
    hival[i] = StdDeck_StdRules_EVAL_N(_hand, 7);             \
    loval[i] = LowHandVal_NOTHING;                            \
    err = 0;                                                  \
  })

#define INNER_LOOP_ASTUD                                      \
  INNER_LOOP({                                                \
    StdDeck_CardMask _hand;                                   \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]); \
    hival[i] = AStudDeck_AStudRules_EVAL_N(_hand, 7);         \
    loval[i] = LowHandVal_NOTHING;                            \
    err = 0;                                                  \
  })

#define INNER_LOOP_7STUD8                                     \
  INNER_LOOP({                                                \
    StdDeck_CardMask _hand;                                   \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]); \
    hival[i] = StdDeck_StdRules_EVAL_N(_hand, 7);             \
    loval[i] = StdDeck_Lowball8_EVAL(_hand, 7);               \
    loval[i] = apply_low_qualifier(loval[i], LOW_QUALIFIER_8); \
    err = 0;                                                  \
  })

#define INNER_LOOP_7STUDNSQ                                   \
  INNER_LOOP({                                                \
    StdDeck_CardMask _hand;                                   \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]); \
    hival[i] = StdDeck_StdRules_EVAL_N(_hand, 7);             \
    loval[i] = pe_eval_low_a5(_hand);                         \
    err = 0;                                                  \
  })

#define INNER_LOOP_RAZZ                                       \
  INNER_LOOP({                                                \
    StdDeck_CardMask _hand;                                   \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]); \
    hival[i] = HandVal_NOTHING;                               \
    loval[i] = pe_eval_low_a5(_hand);                         \
    err = 0;                                                  \
  })

/* Badugi is a lowball game: its game parameters declare a low pot only, so
   the hand plays on the low side. */
#define INNER_LOOP_BADUGI                                     \
  INNER_LOOP({                                                \
    StdDeck_CardMask _hand;                                   \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]); \
    hival[i] = HandVal_NOTHING;                               \
    loval[i] = badugi_low_value(StdDeck_BadugiRules_EVAL_N(    \
        _hand, StdDeck_numCards(_hand)));                     \
    err = 0;                                                  \
  })

/* The legacy result has separate high/low fields. Use high for Badugi
 * and low for the five-card component. Offset the Badugi value to keep
 * HandVal_NOTHING reserved for an absent high hand. */
#define INNER_LOOP_SPLIT_DRAW \
  INNER_LOOP({ \
    StdDeck_CardMask _hand; \
    pe_split_draw_rank_t _rank; \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]); \
    err = pe_split_draw_rank(game == game_badacey ? PE_SPLIT_BADACEY_A5 : \
                             PE_SPLIT_BADEUCEY_27, _hand, &_rank); \
    if (!err) { \
      hival[i] = _rank.badugi_value + 1u; \
      loval[i] = _rank.low_value; \
    } \
  })

#define INNER_LOOP_5DRAW                                      \
  INNER_LOOP({                                                \
    JokerDeck_CardMask _hand;                                 \
    JokerDeck_CardMask _jpocket;                              \
    Universal_ConvertStdToJoker(pockets[i], &_jpocket);       \
    JokerDeck_CardMask_OR(_hand, _jpocket, unsharedCards[i]); \
    hival[i] = JokerDeck_JokerRules_EVAL_N(_hand, 5);         \
    loval[i] = LowHandVal_NOTHING;                            \
    err = 0;                                                  \
  })

#define INNER_LOOP_5DRAW8                                     \
  INNER_LOOP({                                                \
    JokerDeck_CardMask _hand;                                 \
    JokerDeck_CardMask _jpocket;                              \
    Universal_ConvertStdToJoker(pockets[i], &_jpocket);       \
    JokerDeck_CardMask_OR(_hand, _jpocket, unsharedCards[i]); \
    hival[i] = JokerDeck_JokerRules_EVAL_N(_hand, 5);         \
    loval[i] = JokerDeck_Lowball8_EVAL(_hand, 5);             \
    loval[i] = apply_low_qualifier(loval[i], LOW_QUALIFIER_8); \
    err = 0;                                                  \
  })

#define INNER_LOOP_5DRAWNSQ                                   \
  INNER_LOOP({                                                \
    JokerDeck_CardMask _hand;                                 \
    JokerDeck_CardMask _jpocket;                              \
    Universal_ConvertStdToJoker(pockets[i], &_jpocket);       \
    JokerDeck_CardMask_OR(_hand, _jpocket, unsharedCards[i]); \
    hival[i] = JokerDeck_JokerRules_EVAL_N(_hand, 5);         \
    loval[i] = JokerDeck_Lowball_EVAL(_hand, 5);              \
    err = 0;                                                  \
  })

/* Five-card draw on the standard deck: the pocket plus the cards still to come
   is exactly five cards, evaluated as such. */
#define INNER_LOOP_5DRAW_STD                                  \
  INNER_LOOP({                                                \
    StdDeck_CardMask _hand;                                   \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]); \
    hival[i] = StdDeck_StdRules_EVAL_N(_hand, 5);             \
    loval[i] = LowHandVal_NOTHING;                            \
    err = 0;                                                  \
  })

#define INNER_LOOP_5DRAW8_STD                                  \
  INNER_LOOP({                                                 \
    StdDeck_CardMask _hand;                                    \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]);  \
    hival[i] = StdDeck_StdRules_EVAL_N(_hand, 5);              \
    loval[i] = StdDeck_Lowball8_EVAL(_hand, 5);                \
    loval[i] = apply_low_qualifier(loval[i], LOW_QUALIFIER_8); \
    err = 0;                                                   \
  })

#define INNER_LOOP_5DRAWNSQ_STD                               \
  INNER_LOOP({                                                \
    StdDeck_CardMask _hand;                                   \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]); \
    hival[i] = StdDeck_StdRules_EVAL_N(_hand, 5);             \
    loval[i] = pe_eval_low_a5(_hand);                         \
    err = 0;                                                  \
  })

/* Sökö (Canadian Stud): five-card stud, high only, ranked with the official
   Sökö order (four-card flush above four-card straight, both above one pair).
   The deck spec and ranking config are built once per enumeration call and
   passed in, so the inner loop stays allocation- and lock-free. */
#define INNER_LOOP_SOKO(deck, cfg)                                    \
  INNER_LOOP({                                                        \
    StdDeck_CardMask _hand;                                           \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]);         \
    hival[i] = pe_eval_configurable_hand(                             \
        &(deck), &(cfg),                                              \
        (pe_card_mask_t)cardmask_to_mask_t(_hand),                    \
        StdDeck_numCards(_hand));                                     \
    loval[i] = LowHandVal_NOTHING;                                    \
    err = 0;                                                          \
  })

#define INNER_LOOP_LOWBALL                                    \
  INNER_LOOP({                                                \
    JokerDeck_CardMask _hand;                                 \
    JokerDeck_CardMask _jpocket;                              \
    Universal_ConvertStdToJoker(pockets[i], &_jpocket);       \
    JokerDeck_CardMask_OR(_hand, _jpocket, unsharedCards[i]); \
    hival[i] = HandVal_NOTHING;                               \
    loval[i] = JokerDeck_Lowball_EVAL(_hand, 5);              \
    err = 0;                                                  \
  })

#define INNER_LOOP_LOWBALL27                                  \
  INNER_LOOP({                                                \
    StdDeck_CardMask _hand;                                   \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]); \
    hival[i] = HandVal_NOTHING;                               \
    loval[i] = StdDeck_Lowball27_EVAL_N(_hand, 5);            \
    err = 0;                                                  \
  })

#define INNER_LOOP_27_TRIPLE_DRAW                             \
  INNER_LOOP({                                                \
    StdDeck_CardMask _hand;                                   \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]); \
    hival[i] = HandVal_NOTHING;                               \
    loval[i] = StdDeck_Lowball27_EVAL_N(_hand, 5);            \
    err = 0;                                                  \
  })

#define INNER_LOOP_A5_TRIPLE_DRAW                             \
  INNER_LOOP({                                                \
    StdDeck_CardMask _hand;                                   \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]); \
    hival[i] = HandVal_NOTHING;                               \
    loval[i] = pe_eval_low_a5(_hand);                         \
    err = 0;                                                  \
  })

static HandVal archie_high_value(StdDeck_CardMask hand)
{
  HandVal value = StdDeck_StdRules_EVAL_N(hand, 5);
  int category = HandVal_HANDTYPE(value);
  if (category > StdRules_HandType_ONEPAIR)
    return value;
  if (category != StdRules_HandType_ONEPAIR)
    return HandVal_NOTHING;

  int rank_count[StdDeck_Rank_COUNT] = {0};
  for (int card = 0; card < StdDeck_N_CARDS; ++card)
    if (StdDeck_CardMask_CARD_IS_SET(hand, card))
      ++rank_count[StdDeck_RANK(card)];
  for (int rank = StdDeck_Rank_9; rank <= StdDeck_Rank_ACE; ++rank)
    if (rank_count[rank] >= 2)
      return value;
  return HandVal_NOTHING;
}

#define INNER_LOOP_ARCHIE                                     \
  INNER_LOOP({                                                \
    StdDeck_CardMask _hand;                                   \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]); \
    hival[i] = archie_high_value(_hand);                       \
    loval[i] = StdDeck_Lowball8_EVAL(_hand, 5);               \
    loval[i] = apply_low_qualifier(loval[i], LOW_QUALIFIER_8); \
    err = 0;                                                  \
  })

/* Badugi's native value is ordered high-is-better.  Reversing the complete
 * value gives the enum engine's low-is-better ordering while preserving the
 * four-card qualification and the card tie breakers. */
#define INNER_LOOP_BADUGI_HILO                               \
  INNER_LOOP({                                                \
    StdDeck_CardMask _hand;                                   \
    BadugiHandVal _badugi;                                    \
    StdDeck_CardMask_OR(_hand, pockets[i], unsharedCards[i]); \
    _badugi = StdDeck_BadugiRules_EVAL_N(                     \
        _hand, StdDeck_numCards(_hand));                      \
    hival[i] = (_badugi == BadugiHandVal_NOTHING)             \
                   ? HandVal_NOTHING                          \
                   : (HandVal)_badugi;                        \
    loval[i] = badugi_low_value(_badugi);                     \
    err = 0;                                                  \
  })

typedef struct
{
  HandVal top;
  HandVal middle;
  HandVal bottom;
} chinese13_rows_t;

static int chinese13_evaluate_rows(StdDeck_CardMask hand, chinese13_rows_t *out)
{
  int cards[13];
  int n = 0;
  chinese13_rows_t best = {HandVal_NOTHING, HandVal_NOTHING, HandVal_NOTHING};

  for (int card = 0; card < StdDeck_N_CARDS && n < 13; ++card)
    if (StdDeck_CardMask_CARD_IS_SET(hand, card))
      cards[n++] = card;
  if (n != 13 || out == NULL)
    return 0;

  for (int t0 = 0; t0 < 11; ++t0)
    for (int t1 = t0 + 1; t1 < 12; ++t1)
      for (int t2 = t1 + 1; t2 < 13; ++t2)
      {
        StdDeck_CardMask top, remaining;
        StdDeck_CardMask_RESET(top);
        StdDeck_CardMask_SET(top, cards[t0]);
        StdDeck_CardMask_SET(top, cards[t1]);
        StdDeck_CardMask_SET(top, cards[t2]);
        StdDeck_CardMask_NOT(remaining, top);
        StdDeck_CardMask_AND(remaining, remaining, hand);

        int middle_cards[10];
        int middle_count = 0;
        for (int card = 0; card < StdDeck_N_CARDS; ++card)
          if (StdDeck_CardMask_CARD_IS_SET(remaining, card))
            middle_cards[middle_count++] = card;

        for (int m0 = 0; m0 < 6; ++m0)
          for (int m1 = m0 + 1; m1 < 7; ++m1)
            for (int m2 = m1 + 1; m2 < 8; ++m2)
              for (int m3 = m2 + 1; m3 < 9; ++m3)
                for (int m4 = m3 + 1; m4 < 10; ++m4)
                {
                  StdDeck_CardMask middle, bottom;
                  StdDeck_CardMask_RESET(middle);
                  StdDeck_CardMask_SET(middle, middle_cards[m0]);
                  StdDeck_CardMask_SET(middle, middle_cards[m1]);
                  StdDeck_CardMask_SET(middle, middle_cards[m2]);
                  StdDeck_CardMask_SET(middle, middle_cards[m3]);
                  StdDeck_CardMask_SET(middle, middle_cards[m4]);
                  StdDeck_CardMask_XOR(bottom, remaining, middle);

                  HandVal top_value = StdDeck_StdRules_EVAL_N(top, 3);
                  HandVal middle_value = StdDeck_StdRules_EVAL_N(middle, 5);
                  HandVal bottom_value = StdDeck_StdRules_EVAL_N(bottom, 5);
                  if (bottom_value >= middle_value && middle_value >= top_value &&
                      (best.bottom == HandVal_NOTHING || bottom_value > best.bottom))
                  {
                    best.top = top_value;
                    best.middle = middle_value;
                    best.bottom = bottom_value;
                  }
                }
      }
  if (best.bottom == HandVal_NOTHING)
    return 0;
  *out = best;
  return 1;
}

#define INNER_LOOP_CHINESE13                                                       \
  do                                                                               \
  {                                                                                \
    chinese13_rows_t rows[ENUM_MAXPLAYERS];                                       \
    HandVal best_top = HandVal_NOTHING, best_middle = HandVal_NOTHING;             \
    HandVal best_bottom = HandVal_NOTHING;                                         \
    int top_share = 0, middle_share = 0, bottom_share = 0;                         \
    for (int _i = 0; _i < npockets; ++_i)                                           \
    {                                                                                \
      StdDeck_CardMask _hand;                                                       \
      StdDeck_CardMask_OR(_hand, pockets[_i], unsharedCards[_i]);                   \
      if (!chinese13_evaluate_rows(_hand, &rows[_i]))                               \
        rows[_i].top = rows[_i].middle = rows[_i].bottom = HandVal_NOTHING;         \
      if (rows[_i].top != HandVal_NOTHING &&                                       \
          (best_top == HandVal_NOTHING || rows[_i].top > best_top))                 \
        best_top = rows[_i].top, top_share = 1;                                     \
      else if (rows[_i].top != HandVal_NOTHING && rows[_i].top == best_top)          \
        ++top_share;                                                                \
      if (rows[_i].middle != HandVal_NOTHING &&                                     \
          (best_middle == HandVal_NOTHING || rows[_i].middle > best_middle))        \
        best_middle = rows[_i].middle, middle_share = 1;                            \
      else if (rows[_i].middle != HandVal_NOTHING && rows[_i].middle == best_middle) \
        ++middle_share;                                                             \
      if (rows[_i].bottom != HandVal_NOTHING &&                                     \
          (best_bottom == HandVal_NOTHING || rows[_i].bottom > best_bottom))        \
        best_bottom = rows[_i].bottom, bottom_share = 1;                            \
      else if (rows[_i].bottom != HandVal_NOTHING && rows[_i].bottom == best_bottom) \
        ++bottom_share;                                                             \
    }                                                                               \
    for (int _i = 0; _i < npockets; ++_i)                                           \
    {                                                                                \
      int _wins = 0;                                                                \
      if (rows[_i].top == best_top && best_top != HandVal_NOTHING)                  \
        result->ev[_i] += get_hishare_reciprocal(top_share) / 3.0, ++_wins;         \
      if (rows[_i].middle == best_middle && best_middle != HandVal_NOTHING)          \
        result->ev[_i] += get_hishare_reciprocal(middle_share) / 3.0, ++_wins;      \
      if (rows[_i].bottom == best_bottom && best_bottom != HandVal_NOTHING)          \
        result->ev[_i] += get_hishare_reciprocal(bottom_share) / 3.0, ++_wins;      \
      if (_wins == 3) ++result->nscoop[_i];                                         \
      if (_wins == 3) ++result->nwinhi[_i];                                         \
      else if (_wins > 0) ++result->ntiehi[_i];                                     \
      else ++result->nlosehi[_i];                                                   \
    }                                                                               \
    result->nsamples++;                                                             \
  } while (0);

#define INNER_LOOP_DOUBLEFLOP_HOLDEM(evalwrap1, evalwrap2)                             \
  do                                                                                   \
  {                                                                                    \
    int i;                                                                             \
    HandVal hival1[ENUM_MAXPLAYERS], hival2[ENUM_MAXPLAYERS];                          \
    HandVal besthi1 = HandVal_NOTHING, besthi2 = HandVal_NOTHING;                      \
    int hishare1 = 0, hishare2 = 0;                                                    \
    double hipot1, hipot2;                                                             \
                                                                                       \
    /* First pass: evaluate all hands and find best hands */                           \
    for (i = 0; i < npockets; i++)                                                     \
    {                                                                                  \
      /* Evaluate hand for first board */                                              \
      {                                                                                \
        evalwrap1                                                                      \
      }                                                                                \
      /* Evaluate hand for second board */                                             \
      {                                                                                \
        evalwrap2                                                                      \
      }                                                                                \
    }                                                                                  \
                                                                                       \
    /* Find best hands for both boards */                                              \
    for (i = 0; i < npockets; i++)                                                     \
    {                                                                                  \
      if (hival1[i] > besthi1)                                                         \
      {                                                                                \
        besthi1 = hival1[i];                                                           \
        hishare1 = 1;                                                                  \
      }                                                                                \
      else if (hival1[i] == besthi1)                                                   \
      {                                                                                \
        hishare1++;                                                                    \
      }                                                                                \
      if (hival2[i] > besthi2)                                                         \
      {                                                                                \
        besthi2 = hival2[i];                                                           \
        hishare2 = 1;                                                                  \
      }                                                                                \
      else if (hival2[i] == besthi2)                                                   \
      {                                                                                \
        hishare2++;                                                                    \
      }                                                                                \
    }                                                                                  \
                                                                                       \
    /* Pot distribution for each board */                                              \
    hipot1 = besthi1 != HandVal_NOTHING ? get_hishare_reciprocal(hishare1) : 0;        \
    hipot2 = besthi2 != HandVal_NOTHING ? get_hishare_reciprocal(hishare2) : 0;        \
                                                                                       \
    /* Award pots and update statistics */                                             \
    for (i = 0; i < npockets; i++)                                                     \
    {                                                                                  \
      double potfrac = 0;                                                              \
      int wins = 0, ties = 0, losses = 0;                                              \
                                                                                       \
      /* Board 1 results */                                                            \
      if (hival1[i] == besthi1)                                                        \
      {                                                                                \
        potfrac += hipot1 / 2; /* Half pot from board 1 */                             \
        if (hishare1 == 1)                                                             \
          wins++;                                                                      \
        else                                                                           \
          ties++;                                                                      \
      }                                                                                \
      else                                                                             \
      {                                                                                \
        losses++;                                                                      \
      }                                                                                \
                                                                                       \
      /* Board 2 results */                                                            \
      if (hival2[i] == besthi2)                                                        \
      {                                                                                \
        potfrac += hipot2 / 2; /* Half pot from board 2 */                             \
        if (hishare2 == 1)                                                             \
          wins++;                                                                      \
        else                                                                           \
          ties++;                                                                      \
      }                                                                                \
      else                                                                             \
      {                                                                                \
        losses++;                                                                      \
      }                                                                                \
                                                                                       \
      /* Update EV */                                                                  \
      result->ev[i] += potfrac;                                                        \
                                                                                       \
      /* Update win/tie/loss counters based on overall result */                       \
      if (wins == 2)                                                                   \
      {                                                                                \
        /* Won both boards outright */                                                 \
        result->nwinhi[i]++;                                                           \
        result->nscoop[i]++;                                                           \
      }                                                                                \
      else if (wins == 1 && ties == 1)                                                 \
      {                                                                                \
        /* Won one, tied one */                                                        \
        result->nwinhi[i]++;                                                           \
      }                                                                                \
      else if (wins == 1 && losses == 1)                                               \
      {                                                                                \
        /* Won one, lost one - this is a tie overall */                                \
        result->ntiehi[i]++;                                                           \
      }                                                                                \
      else if (ties == 2)                                                              \
      {                                                                                \
        /* Tied both boards */                                                         \
        result->ntiehi[i]++;                                                           \
      }                                                                                \
      else if (ties == 1 && losses == 1)                                               \
      {                                                                                \
        /* Tied one, lost one */                                                       \
        result->nlosehi[i]++;                                                          \
      }                                                                                \
      else if (losses == 2)                                                            \
      {                                                                                \
        /* Lost both boards */                                                         \
        result->nlosehi[i]++;                                                          \
      }                                                                                \
    }                                                                                  \
                                                                                       \
    /* Update ordering histogram for hihi mode if applicable */                        \
    if (result->ordering != NULL && result->ordering->mode == enum_ordering_mode_hihi) \
    {                                                                                  \
      int hiranks1[ENUM_ORDERING_MAXPLAYERS], hiranks2[ENUM_ORDERING_MAXPLAYERS];      \
      ENUM_ORDERING_RANK_HI(hival1, HandVal_NOTHING, npockets, hiranks1);              \
      ENUM_ORDERING_RANK_HI(hival2, HandVal_NOTHING, npockets, hiranks2);              \
      for (i = 0; i < npockets; i++)                                                   \
      {                                                                                \
        int rank1 = hiranks1[i], rank2 = hiranks2[i];                                  \
        int combinedRank = rank1 * ENUM_ORDERING_MAXPLAYERS + rank2;                   \
        if (combinedRank < result->ordering->nentries)                                 \
        {                                                                              \
          result->ordering->hist[combinedRank]++;                                      \
        }                                                                              \
      }                                                                                \
    }                                                                                  \
    result->nsamples++;                                                                \
  } while (0);

#define INNER_LOOP_DOUBLEBOARD_OMAHA85(evalwrap1, evalwrap2)                          \
  do                                                                                   \
  {                                                                                    \
    int i;                                                                             \
    HandVal hival1[ENUM_MAXPLAYERS], hival2[ENUM_MAXPLAYERS];                          \
    LowHandVal loval1[ENUM_MAXPLAYERS], loval2[ENUM_MAXPLAYERS];                       \
    HandVal besthi1 = HandVal_NOTHING, besthi2 = HandVal_NOTHING;                      \
    LowHandVal bestlo1 = LowHandVal_NOTHING, bestlo2 = LowHandVal_NOTHING;              \
    int hishare1 = 0, hishare2 = 0, loshare1 = 0, loshare2 = 0;                        \
    for (i = 0; i < npockets; ++i)                                                      \
    {                                                                                  \
      { evalwrap1 }                                                                    \
      { evalwrap2 }                                                                    \
    }                                                                                  \
    for (i = 0; i < npockets; ++i)                                                      \
    {                                                                                  \
      if (hival1[i] != HandVal_NOTHING && (besthi1 == HandVal_NOTHING || hival1[i] > besthi1)) \
        besthi1 = hival1[i], hishare1 = 1;                                             \
      else if (hival1[i] != HandVal_NOTHING && hival1[i] == besthi1)                    \
        ++hishare1;                                                                    \
      if (hival2[i] != HandVal_NOTHING && (besthi2 == HandVal_NOTHING || hival2[i] > besthi2)) \
        besthi2 = hival2[i], hishare2 = 1;                                             \
      else if (hival2[i] != HandVal_NOTHING && hival2[i] == besthi2)                    \
        ++hishare2;                                                                    \
      if (loval1[i] != LowHandVal_NOTHING && (bestlo1 == LowHandVal_NOTHING || loval1[i] < bestlo1)) \
        bestlo1 = loval1[i], loshare1 = 1;                                             \
      else if (loval1[i] != LowHandVal_NOTHING && loval1[i] == bestlo1)                 \
        ++loshare1;                                                                    \
      if (loval2[i] != LowHandVal_NOTHING && (bestlo2 == LowHandVal_NOTHING || loval2[i] < bestlo2)) \
        bestlo2 = loval2[i], loshare2 = 1;                                             \
      else if (loval2[i] != LowHandVal_NOTHING && loval2[i] == bestlo2)                 \
        ++loshare2;                                                                    \
    }                                                                                  \
    for (i = 0; i < npockets; ++i)                                                      \
    {                                                                                  \
      double ev = 0.0;                                                                 \
      double hi_unit1 = bestlo1 == LowHandVal_NOTHING ? 0.5 : 0.25;                    \
      double hi_unit2 = bestlo2 == LowHandVal_NOTHING ? 0.5 : 0.25;                    \
      int eligible = 0, outright = 0;                                                   \
      if (hival1[i] == besthi1 && besthi1 != HandVal_NOTHING)                          \
      {                                                                                  \
        ev += get_hishare_reciprocal(hishare1) * hi_unit1;                              \
        ++eligible;                                                                     \
        if (hishare1 == 1) ++outright, ++result->nwinhi[i];                             \
        else ++result->ntiehi[i];                                                       \
        ++result->nsharehi[i][hishare1];                                                \
      }                                                                                  \
      else if (besthi1 != HandVal_NOTHING)                                              \
        ++eligible, ++result->nlosehi[i];                                               \
      if (loval1[i] == bestlo1 && bestlo1 != LowHandVal_NOTHING)                       \
      {                                                                                  \
        ev += get_hishare_reciprocal(loshare1) * 0.25;                                 \
        ++eligible;                                                                     \
        if (loshare1 == 1) ++outright, ++result->nwinlo[i];                             \
        else ++result->ntielo[i];                                                       \
        ++result->nsharelo[i][loshare1];                                                \
      }                                                                                  \
      else if (bestlo1 != LowHandVal_NOTHING)                                           \
        ++eligible, ++result->nloselo[i];                                               \
      if (hival2[i] == besthi2 && besthi2 != HandVal_NOTHING)                          \
      {                                                                                  \
        ev += get_hishare_reciprocal(hishare2) * hi_unit2;                              \
        ++eligible;                                                                     \
        if (hishare2 == 1) ++outright, ++result->nwinhi[i];                             \
        else ++result->ntiehi[i];                                                       \
        ++result->nsharehi[i][hishare2];                                                \
      }                                                                                  \
      else if (besthi2 != HandVal_NOTHING)                                              \
        ++eligible, ++result->nlosehi[i];                                               \
      if (loval2[i] == bestlo2 && bestlo2 != LowHandVal_NOTHING)                       \
      {                                                                                  \
        ev += get_hishare_reciprocal(loshare2) * 0.25;                                 \
        ++eligible;                                                                     \
        if (loshare2 == 1) ++outright, ++result->nwinlo[i];                             \
        else ++result->ntielo[i];                                                       \
        ++result->nsharelo[i][loshare2];                                                \
      }                                                                                  \
      else if (bestlo2 != LowHandVal_NOTHING)                                           \
        ++eligible, ++result->nloselo[i];                                               \
      result->ev[i] += ev;                                                             \
      if (eligible > 0 && outright == eligible) ++result->nscoop[i];                   \
    }                                                                                  \
    result->nsamples++;                                                                \
  } while (0)

/* ---------------------------------------------------------------------------
 * Fusion (issue #295)
 *
 * Fusion starts as Hold'em and ends as Omaha Hi: a player holds two hole cards
 * preflop, three once the flop is out and four from the turn on, and the
 * showdown uses exactly two hole cards with three board cards
 * (StdDeck_Fusion_EVAL).
 *
 * The hole cards therefore cannot be treated as fixed input the way they are
 * for every other board game here: a trial has to deal the missing board cards
 * *and* each player's missing hole cards from the same deck.  Exhaustive
 * enumeration and Monte Carlo sampling share one dealing plan and both end in
 * the regular INNER_LOOP, so Fusion equity accounting matches the other games.
 * Preflop the exhaustive space is C(48,5) boards times two hole cards per
 * player, which is far too large to finish; those spots want enumSample().
 * ------------------------------------------------------------------------- */

/* Hole cards a Fusion player holds at showdown.  Every trial completes each
 * player to this count, so a flop all-in still receives its turn card. */
#define FUSION_HOLE_CARDS 4

/* Hole cards a player can already hold once the board shows `nboard` cards: two
 * preflop, three on the flop, four from the turn on.  Anything more is not a
 * Fusion state.  Returns -1 for board sizes Fusion never has. */
static int fusion_stage_hole_cards(int nboard)
{
  switch (nboard)
  {
  case 0:
    return 2;
  case 3:
    return 3;
  case 4:
  case 5:
    return 4;
  default:
    return -1;
  }
}

#define INNER_LOOP_FUSION                                                   \
  INNER_LOOP({                                                              \
    StdDeck_CardMask _finalBoard;                                           \
    StdDeck_CardMask_OR(_finalBoard, board, fusionExtraBoard);               \
    loval[i] = LowHandVal_NOTHING;                                          \
    err = StdDeck_Fusion_EVAL(pockets[i], _finalBoard, &hival[i]);           \
  })

typedef struct
{
  enum_result_t *result;
  int npockets;
  StdDeck_CardMask board;
  int board_need;                               /* board cards still to deal */
  int hole_need[ENUM_MAXPLAYERS];               /* hole cards still to deal */
  StdDeck_CardMask pockets[ENUM_MAXPLAYERS];    /* cards the caller supplied */
  StdDeck_CardMask extra_board;                 /* board cards dealt per trial */
  StdDeck_CardMask extra_hole[ENUM_MAXPLAYERS]; /* hole cards dealt per trial */
} fusion_deal_t;

/* One completed Fusion showdown.  INNER_LOOP reads `pockets`, `board`,
 * `npockets` and `result` from its own scope, so they are named here exactly as
 * every other game names them and the equity accounting stays shared. */
static int fusion_eval_trial(const fusion_deal_t *deal)
{
  enum_result_t *result = deal->result;
  StdDeck_CardMask board = deal->board;
  StdDeck_CardMask fusionExtraBoard = deal->extra_board;
  StdDeck_CardMask pockets[ENUM_MAXPLAYERS];
  int npockets = deal->npockets;
  int p;

  for (p = 0; p < npockets; ++p)
    StdDeck_CardMask_OR(pockets[p], deal->pockets[p], deal->extra_hole[p]);

  INNER_LOOP_FUSION;
  return 0;
}

static int fusion_deal_group(fusion_deal_t *deal, int group,
                             StdDeck_CardMask avail);

/* Chooses `need` of the cards in `avail` for the group being dealt, keeping the
 * picks in increasing order so each set is visited exactly once, and hands what
 * is left to the next group.  Each pick leaves `avail`, which is what keeps a
 * card from being dealt to two places. */
static int fusion_pick_cards(fusion_deal_t *deal, int group,
                             StdDeck_CardMask avail, StdDeck_CardMask chosen,
                             int need, int first)
{
  int card;

  if (need == 0)
  {
    if (group == 0)
      deal->extra_board = chosen;
    else
      deal->extra_hole[group - 1] = chosen;
    return fusion_deal_group(deal, group + 1, avail);
  }

  for (card = first; card < StdDeck_N_CARDS; ++card)
  {
    StdDeck_CardMask next, rest;
    int err;

    if (!StdDeck_CardMask_CARD_IS_SET(avail, card))
      continue;
    StdDeck_CardMask_RESET(next);
    StdDeck_CardMask_SET(next, card);
    StdDeck_CardMask_OR(next, next, chosen);
    rest = avail;
    StdDeck_CardMask_UNSET(rest, card);
    err = fusion_pick_cards(deal, group, rest, next, need - 1, card + 1);
    if (err != 0)
      return err;
  }
  return 0;
}

/* Group 0 completes the board, group p+1 completes player p's hole cards.  A
 * group with nothing to deal is cleared and skipped, and the group past the
 * last player evaluates one showdown. */
static int fusion_deal_group(fusion_deal_t *deal, int group,
                             StdDeck_CardMask avail)
{
  StdDeck_CardMask none;
  int need;

  if (group == 0)
  {
    need = deal->board_need;
    if (need == 0)
      StdDeck_CardMask_RESET(deal->extra_board);
  }
  else
  {
    int player = group - 1;
    if (player >= deal->npockets)
      return fusion_eval_trial(deal);
    need = deal->hole_need[player];
    if (need == 0)
      StdDeck_CardMask_RESET(deal->extra_hole[player]);
  }
  if (need == 0)
    return fusion_deal_group(deal, group + 1, avail);

  StdDeck_CardMask_RESET(none);
  return fusion_pick_cards(deal, group, avail, none, need, 0);
}

/* Draws `need` cards uniformly from `avail`, removing each one as it is drawn. */
static int fusion_draw_cards(StdDeck_CardMask *avail, int need,
                             StdDeck_CardMask *drawn)
{
  int i;

  StdDeck_CardMask_RESET(*drawn);
  for (i = 0; i < need; ++i)
  {
    int remaining = StdDeck_numCards(*avail);
    int selected;
    int card;

    if (remaining <= 0)
      return 1;
    selected = (int)pe_rng_below(pe_rng_current(), (uint32_t)remaining);
    for (card = 0; card < StdDeck_N_CARDS; ++card)
    {
      if (!StdDeck_CardMask_CARD_IS_SET(*avail, card))
        continue;
      if (selected-- != 0)
        continue;
      StdDeck_CardMask_SET(*drawn, card);
      StdDeck_CardMask_UNSET(*avail, card);
      break;
    }
  }
  return 0;
}

static int fusion_sample(fusion_deal_t *deal, StdDeck_CardMask dead, int niter)
{
  int iter;

  for (iter = 0; iter < niter; ++iter)
  {
    StdDeck_CardMask avail;
    int err;
    int p;

    StdDeck_CardMask_NOT(avail, dead);
    err = fusion_draw_cards(&avail, deal->board_need, &deal->extra_board);
    for (p = 0; p < deal->npockets && err == 0; ++p)
      err = fusion_draw_cards(&avail, deal->hole_need[p],
                              &deal->extra_hole[p]);
    if (err == 0)
      err = fusion_eval_trial(deal);
    if (err != 0)
      return err;
  }
  return 0;
}

/* Validates a Fusion request and records what each trial still has to deal.
 * A player may supply fewer hole cards than the stage dealt him (those are
 * dealt) but never more, and every player is completed to FUSION_HOLE_CARDS
 * because that is what the showdown is evaluated from. */
static int fusion_prepare(StdDeck_CardMask pockets[], StdDeck_CardMask board,
                          StdDeck_CardMask dead, int npockets, int nboard,
                          enum_result_t *result, fusion_deal_t *deal)
{
  int stage_max = fusion_stage_hole_cards(nboard);
  int total;
  int p;

  if (stage_max < 0 || npockets <= 0 || npockets > ENUM_MAXPLAYERS)
    return 1;
  if (StdDeck_numCards(board) != nboard)
    return 1;

  deal->result = result;
  deal->npockets = npockets;
  deal->board = board;
  deal->board_need = 5 - nboard;
  total = deal->board_need;
  StdDeck_CardMask_RESET(deal->extra_board);
  for (p = 0; p < npockets; ++p)
  {
    int held = StdDeck_numCards(pockets[p]);
    if (held > stage_max)
      return 1;
    deal->pockets[p] = pockets[p];
    deal->hole_need[p] = FUSION_HOLE_CARDS - held;
    total += deal->hole_need[p];
    StdDeck_CardMask_RESET(deal->extra_hole[p]);
  }
  if (total > StdDeck_N_CARDS - StdDeck_numCards(dead))
    return 1;
  return 0;
}

/* sample != 0 draws niter trials (none when niter <= 0, as for every other
 * game); sample == 0 enumerates every deal and ignores niter. The mode is its
 * own argument so a zero or negative sampling budget can never fall into the
 * exhaustive walk, which preflop is far too large to finish. */
static int enum_fusion(StdDeck_CardMask pockets[], StdDeck_CardMask board,
                       StdDeck_CardMask dead, int npockets, int nboard,
                       int sample, int niter, enum_result_t *result)
{
  fusion_deal_t deal;
  StdDeck_CardMask avail;
  int err = fusion_prepare(pockets, board, dead, npockets, nboard, result,
                           &deal);

  if (err != 0)
    return err;
  if (sample)
    return fusion_sample(&deal, dead, niter);
  StdDeck_CardMask_NOT(avail, dead);
  return fusion_deal_group(&deal, 0, avail);
}

static int enumExhaustive_with_override(
    enum_game_t game, StdDeck_CardMask pockets[], StdDeck_CardMask board,
    StdDeck_CardMask dead, int npockets, int nboard, int orderflag,
    enum_result_t *result, const enum_double_board_override_t *override)
{
  int idx;

  if (!result) return 1;
  enumResultClear(result);
  if ((game == game_sdholdem || game == game_sdholdem_straight_first) &&
      shortdeck_validate_deal(pockets, board, dead, npockets, nboard, game == game_sdholdem))
    return 1;
  if (npockets > ENUM_MAXPLAYERS)
    return 1;
  /* Optional: initialize global eval cache for exhaustive if requested */
  {
    static int _cache_checked = 0;
    if (!_cache_checked)
    {
      _cache_checked = 1;
      const char *env_mb = getenv("PE_EXHAUSTIVE_CACHE_MB");
      if (env_mb && *env_mb)
      {
        long mb = strtol(env_mb, NULL, 10);
        if (mb > 0)
        {
          size_t entries = (size_t)mb * 1024ULL * 1024ULL / sizeof(eval_cache_entry_t);
          if (entries < EVAL_CACHE_MIN_SIZE)
            entries = EVAL_CACHE_MIN_SIZE;
          if (entries > EVAL_CACHE_MAX_SIZE)
            entries = EVAL_CACHE_MAX_SIZE;
          eval_cache_init_global((uint32_t)entries);
        }
      }
    }
  }
  /* Ensure we never enumerate cards already in board or pockets */
  StdDeck_CardMask effective_dead = dead;
  for (idx = 0; idx < npockets; idx++)
  {
    StdDeck_CardMask_OR(effective_dead, effective_dead, pockets[idx]);
  }
  StdDeck_CardMask_OR(effective_dead, effective_dead, board);
  if (game == game_royal || game == game_astud || game == game_italian)
  {
    int first_rank = game == game_royal ? StdDeck_Rank_TEN :
                     game == game_astud ? StdDeck_Rank_7 :
                     npockets <= 4 ? StdDeck_Rank_8 :
                     npockets == 5 ? StdDeck_Rank_7 : StdDeck_Rank_5;
    for (idx = 0; idx < npockets; ++idx)
      if (!mask_uses_only_ranks(pockets[idx], first_rank))
        return 1;
    if (!mask_uses_only_ranks(board, first_rank))
      return 1;
  }
  if (game == game_royal)
  {
    for (int rank = StdDeck_Rank_2; rank <= StdDeck_Rank_9; ++rank)
      for (int suit = StdDeck_Suit_FIRST; suit <= StdDeck_Suit_LAST; ++suit)
        StdDeck_CardMask_SET(effective_dead, StdDeck_MAKE_CARD(rank, suit));
  }
  else if (game == game_astud)
  {
    for (int rank = StdDeck_Rank_2; rank <= StdDeck_Rank_6; ++rank)
      for (int suit = StdDeck_Suit_FIRST; suit <= StdDeck_Suit_LAST; ++suit)
        StdDeck_CardMask_SET(effective_dead, StdDeck_MAKE_CARD(rank, suit));
  }
  else if (game == game_italian)
  {
    int first_rank = npockets <= 4 ? StdDeck_Rank_8 :
                     (npockets == 5 ? StdDeck_Rank_7 : StdDeck_Rank_5);
    for (int rank = StdDeck_Rank_2; rank < first_rank; ++rank)
      for (int suit = StdDeck_Suit_FIRST; suit <= StdDeck_Suit_LAST; ++suit)
        StdDeck_CardMask_SET(effective_dead, StdDeck_MAKE_CARD(rank, suit));
  }
  if (orderflag)
  {
    enum_ordering_mode_t mode;
    switch (game)
    {
    case game_holdem:
    case game_royal:
    case game_italian:
    case game_omaha:
    case game_omaha5:
    case game_omaha6:
    case game_7stud:
    case game_astud:
    case game_5draw:
    case game_5draw_std:
    case game_soko:
    case game_sdholdem:
    case game_sdholdem_straight_first:
      mode = enum_ordering_mode_hi;
      break;
    case game_razz:
    case game_lowball:
    case game_lowball27:
      mode = enum_ordering_mode_lo;
      break;
    case game_holdem8:
    case game_omaha8:
    case game_omaha85:
    case game_omaha86:
    case game_7stud8:
    case game_7studnsq:
    case game_5draw8:
    case game_5drawnsq:
    case game_5draw8_std:
    case game_5drawnsq_std:
    case game_pineapple8:
    case game_archie:
    case game_badugi_hilo:
    case game_badacey:
    case game_badeucy:
      mode = enum_ordering_mode_hilo;
      break;
    case game_doubleflop_holdem:
      mode = enum_ordering_mode_hihi;
      break;
    case game_drawmaha:
    case game_drawmaha49:
    case game_drawmaha_zero:
    case game_drawmaha_dugi:
    case game_pineapple:
    case game_pineapple_crazy:
    case game_pineapple_lazy:
    case game_27_triple_draw:
    case game_a5_triple_draw:
    case game_badugi:
    case game_fusion:
    case game_courchevel:
    case game_courchevel8:
    case game_irish:
    case game_ofc:
    case game_manila:
    case game_doubleboard_omaha85:
    case game_chinese13:
      mode = enum_ordering_mode_hi;
      break;
    case game_NUMGAMES:
    default:
      return 1;
    }
    if (enumResultAlloc(result, npockets, mode))
      return 1;
  }

  if (game == game_holdem || game == game_royal || game == game_italian)
  {
    StdDeck_CardMask sharedCards;
    if (nboard == 0)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_HOLDEM);
    }
    else if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_HOLDEM);
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_HOLDEM);
    }
    else if (nboard == 5)
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_HOLDEM;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_sdholdem || game == game_sdholdem_straight_first)
  {
    ShortDeck_CardMask sharedCards;
    if (nboard < 5)
    {
      ENUM_SHORTDECK_ENUMERATE_K_FROM_DEAD(5 - nboard, effective_dead, sharedCards, INNER_LOOP_SDHOLDEM);
    }
    else if (nboard == 5)
    {
      ShortDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_SDHOLDEM;
    }
  }
  else if (game == game_doubleflop_holdem)
  {
    StdDeck_CardMask sharedCards1, sharedCards2;
    if (nboard == 0)
    {
      ENUM_STDDECK_ENUMERATE_KxK_FROM_DEAD(5, 5, effective_dead, sharedCards1, sharedCards2,
                                           INNER_LOOP_DOUBLEFLOP_HOLDEM({
          StdDeck_CardMask _finalBoard1;
          StdDeck_CardMask_OR(_finalBoard1, board, sharedCards1);
          StdDeck_CardMask _hand1;
          StdDeck_CardMask_OR(_hand1, pockets[i], _finalBoard1);
          hival1[i] = StdDeck_StdRules_EVAL_N(_hand1, 7); }, {
          StdDeck_CardMask _finalBoard2;
          StdDeck_CardMask_OR(_finalBoard2, board, sharedCards2);
          StdDeck_CardMask _hand2;
          StdDeck_CardMask_OR(_hand2, pockets[i], _finalBoard2);
          hival2[i] = StdDeck_StdRules_EVAL_N(_hand2, 7); }));
    }
    else if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_KxK_FROM_DEAD(2, 2, effective_dead, sharedCards1, sharedCards2,
                                           INNER_LOOP_DOUBLEFLOP_HOLDEM({
          StdDeck_CardMask _finalBoard1;
          StdDeck_CardMask_OR(_finalBoard1, board, sharedCards1);
          StdDeck_CardMask _hand1;
          StdDeck_CardMask_OR(_hand1, pockets[i], _finalBoard1);
          hival1[i] = StdDeck_StdRules_EVAL_N(_hand1, 7); }, {
          StdDeck_CardMask _finalBoard2;
          StdDeck_CardMask_OR(_finalBoard2, board, sharedCards2);
          StdDeck_CardMask _hand2;
          StdDeck_CardMask_OR(_hand2, pockets[i], _finalBoard2);
          hival2[i] = StdDeck_StdRules_EVAL_N(_hand2, 7); }));
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_KxK_FROM_DEAD(1, 1, effective_dead, sharedCards1, sharedCards2,
                                           INNER_LOOP_DOUBLEFLOP_HOLDEM({
          StdDeck_CardMask _finalBoard1;
          StdDeck_CardMask_OR(_finalBoard1, board, sharedCards1);
          StdDeck_CardMask _hand1;
          StdDeck_CardMask_OR(_hand1, pockets[i], _finalBoard1);
          hival1[i] = StdDeck_StdRules_EVAL_N(_hand1, 7); }, {
          StdDeck_CardMask _finalBoard2;
          StdDeck_CardMask_OR(_finalBoard2, board, sharedCards2);
          StdDeck_CardMask _hand2;
          StdDeck_CardMask_OR(_hand2, pockets[i], _finalBoard2);
          hival2[i] = StdDeck_StdRules_EVAL_N(_hand2, 7); }));
    }
    else if (nboard == 5)
    {
      /* For double flop with 5 board cards, we need to handle this differently */
      /* This case is not yet implemented */
      return 1;
      /*
      StdDeck_CardMask board1, board2;
      INNER_LOOP_DOUBLEFLOP_HOLDEM({
              StdDeck_CardMask _finalBoard1 = board1;
              StdDeck_CardMask _hand1;
              StdDeck_CardMask_OR(_hand1, pockets[i], _finalBoard1);
              hival1[i] = StdDeck_StdRules_EVAL_N(_hand1, 7); }, {
              StdDeck_CardMask _finalBoard2 = board2;
              StdDeck_CardMask _hand2;
              StdDeck_CardMask_OR(_hand2, pockets[i], _finalBoard2);
              hival2[i] = StdDeck_StdRules_EVAL_N(_hand2, 7); });
      */
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_doubleboard_omaha85)
  {
    StdDeck_CardMask sharedCards1, sharedCards2;
    StdDeck_CardMask board_base1, board_base2;
    int need1, need2;
    if (nboard < 0 || nboard > 10)
      return 1;
    if (override != NULL)
      board_base1 = override->board1, board_base2 = override->board2;
    else if (nboard > 5)
      split_double_board(board, &board_base1, &board_base2);
    else
      board_base1 = board_base2 = board;
    need1 = 5 - StdDeck_numCards(board_base1);
    need2 = 5 - StdDeck_numCards(board_base2);
#define DOUBLEBOARD_OMAHA_EVAL(base_board, extra_cards, hi, lo)                     \
    do                                                                              \
    {                                                                               \
      StdDeck_CardMask _final_board;                                                \
      StdDeck_CardMask_OR(_final_board, (base_board), (extra_cards));               \
      StdDeck_OmahaHiLow8_EVAL(pockets[i], _final_board, &(hi), &(lo));              \
      (lo) = apply_low_qualifier((lo), LOW_QUALIFIER_8);                             \
    } while (0)
    if (need1 > 0 || need2 > 0)
    {
      ENUM_STDDECK_ENUMERATE_KxK_FROM_DEAD(need1, need2, effective_dead,
                                           sharedCards1, sharedCards2,
                                           INNER_LOOP_DOUBLEBOARD_OMAHA85({
          DOUBLEBOARD_OMAHA_EVAL(board_base1, sharedCards1, hival1[i], loval1[i]); }, {
          DOUBLEBOARD_OMAHA_EVAL(board_base2, sharedCards2, hival2[i], loval2[i]); }));
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards1);
      StdDeck_CardMask_RESET(sharedCards2);
      INNER_LOOP_DOUBLEBOARD_OMAHA85({
          DOUBLEBOARD_OMAHA_EVAL(board_base1, sharedCards1, hival1[i], loval1[i]); }, {
          DOUBLEBOARD_OMAHA_EVAL(board_base2, sharedCards2, hival2[i], loval2[i]); });
    }
#undef DOUBLEBOARD_OMAHA_EVAL
  }
  else if (game == game_holdem8)
  {
    StdDeck_CardMask sharedCards;
    if (nboard == 0)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_HOLDEM8);
    }
    else if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_HOLDEM8);
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_HOLDEM8);
    }
    else if (nboard == 5)
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_HOLDEM8;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_omaha)
  {
    StdDeck_CardMask sharedCards;
    if (nboard == 0)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_OMAHA);
    }
    else if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_OMAHA);
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_OMAHA);
    }
    else if (nboard == 5)
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_OMAHA;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_omaha5)
  {
    StdDeck_CardMask sharedCards;
    if (nboard == 0)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_OMAHA5);
    }
    else if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_OMAHA5);
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_OMAHA5);
    }
    else if (nboard == 5)
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_OMAHA5;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_omaha6)
  {
    StdDeck_CardMask sharedCards;
    if (nboard == 0)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_OMAHA6);
    }
    else if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_OMAHA6);
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_OMAHA6);
    }
    else if (nboard == 5)
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_OMAHA6;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_omaha8)
  {
    StdDeck_CardMask sharedCards;
    if (nboard == 0)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_OMAHA8);
    }
    else if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_OMAHA8);
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_OMAHA8);
    }
    else if (nboard == 5)
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_OMAHA8;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_omaha85)
  {
    StdDeck_CardMask sharedCards;
    if (nboard == 0)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_OMAHA85);
    }
    else if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_OMAHA85);
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_OMAHA85);
    }
    else if (nboard == 5)
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_OMAHA85;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_omaha86)
  {
    StdDeck_CardMask sharedCards;
    if (nboard == 0)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_OMAHA86);
    }
    else if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_OMAHA86);
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_OMAHA86);
    }
    else if (nboard == 5)
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_OMAHA86;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_courchevel)
  {
    /* Courchevel: 5 hole cards, one flop card revealed pre-flop */
    StdDeck_CardMask sharedCards;
    if (nboard == 0)
    {
      /* Pre-flop without revealed card: enumerate all 5 community cards */
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_COURCHEVEL);
    }
    else if (nboard == 1)
    {
      /* Pre-flop with one revealed card: enumerate remaining 4 community cards */
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(4, effective_dead, sharedCards, INNER_LOOP_COURCHEVEL);
    }
    else if (nboard == 3)
    {
      /* Flop: enumerate turn and river */
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_COURCHEVEL);
    }
    else if (nboard == 4)
    {
      /* Turn: enumerate river */
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_COURCHEVEL);
    }
    else if (nboard == 5)
    {
      /* River: final evaluation */
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_COURCHEVEL;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_courchevel8)
  {
    /* Courchevel Hi/Lo: 5 hole cards, one flop card revealed pre-flop */
    StdDeck_CardMask sharedCards;
    if (nboard == 0)
    {
      /* Pre-flop without revealed card: enumerate all 5 community cards */
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_COURCHEVEL8);
    }
    else if (nboard == 1)
    {
      /* Pre-flop with one revealed card: enumerate remaining 4 community cards */
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(4, effective_dead, sharedCards, INNER_LOOP_COURCHEVEL8);
    }
    else if (nboard == 3)
    {
      /* Flop: enumerate turn and river */
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_COURCHEVEL8);
    }
    else if (nboard == 4)
    {
      /* Turn: enumerate river */
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_COURCHEVEL8);
    }
    else if (nboard == 5)
    {
      /* River: final evaluation */
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_COURCHEVEL8;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_pineapple)
  {
    /* Choose the optimal discard, then evaluate the remaining two cards as
       a normal Hold'em pocket against the complete board. */
    StdDeck_CardMask sharedCards;
    if (nboard == 0)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_PINEAPPLE);
    }
    else if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_PINEAPPLE);
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_PINEAPPLE);
    }
    else if (nboard == 5)
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_PINEAPPLE;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_pineapple8)
  {
    /* Pineapple Hi/Lo: choose the best two hole cards independently for the
       high and the low hand, evaluated against the complete board. */
    StdDeck_CardMask sharedCards;
    if (nboard == 0)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_PINEAPPLE8);
    }
    else if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_PINEAPPLE8);
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_PINEAPPLE8);
    }
    else if (nboard == 5)
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_PINEAPPLE8;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_pineapple_lazy)
  {
    /* All three cards reach showdown and the best two play: the same
       evaluation as game_pineapple, exposed under its own name. */
    StdDeck_CardMask sharedCards;
    if (nboard == 0)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_PINEAPPLE_LAZY);
    }
    else if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_PINEAPPLE_LAZY);
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_PINEAPPLE_LAZY);
    }
    else if (nboard == 5)
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_PINEAPPLE_LAZY;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_pineapple_crazy)
  {
    /* The discard is committed on the flop, so it is resolved once here and the
       surviving two cards then play out as an ordinary Hold'em pocket. Without
       a flop there is nothing to decide on, so those states are rejected rather
       than silently evaluated with turn/river knowledge. */
    StdDeck_CardMask sharedCards;
    StdDeck_CardMask _committed[ENUM_MAXPLAYERS];

    if (nboard < 3 || nboard > 5)
      return 1;
    if (pe_crazy_pineapple_commit(pockets, npockets, board, dead, _committed))
      return 1;

    if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_PINEAPPLE_CRAZY);
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_PINEAPPLE_CRAZY);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_PINEAPPLE_CRAZY;
    }
  }
  else if (game == game_irish)
  {
    StdDeck_CardMask sharedCards;
    if (nboard == 0)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_IRISH);
    }
    else if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_IRISH);
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_IRISH);
    }
    else if (nboard == 5)
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_IRISH;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_fusion)
  {
    /* Deal the missing board cards and future hole cards, then evaluate the
       showdown with Omaha Hi rules. */
    int fusion_err = enum_fusion(pockets, board, effective_dead, npockets,
                                 nboard, 0, 0, result);
    if (fusion_err != 0)
      return fusion_err;
  }
  else if (game == game_7stud)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 7 - StdDeck_numCards(pockets[idx]);
    ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, dead, unsharedCards, INNER_LOOP_7STUD);
  }
  else if (game == game_astud)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 7 - StdDeck_numCards(pockets[idx]);
    ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, effective_dead,
                                           unsharedCards, INNER_LOOP_ASTUD);
  }
  else if (game == game_7stud8)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 7 - StdDeck_numCards(pockets[idx]);
    ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, dead, unsharedCards, INNER_LOOP_7STUD8);
  }
  else if (game == game_7studnsq)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 7 - StdDeck_numCards(pockets[idx]);
    ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, dead, unsharedCards, INNER_LOOP_7STUDNSQ);
  }
  else if (game == game_razz)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 7 - StdDeck_numCards(pockets[idx]);
    ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, dead, unsharedCards, INNER_LOOP_RAZZ);
  }
  else if (game == game_badugi)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 4 - StdDeck_numCards(pockets[idx]);
    ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, effective_dead,
                                            unsharedCards, INNER_LOOP_BADUGI);
  }
  else if (game == game_badugi_hilo)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 4 - StdDeck_numCards(pockets[idx]);
    ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, effective_dead,
                                            unsharedCards, INNER_LOOP_BADUGI_HILO);
  }
  else if (game == game_5draw)
  {
    /* we have a type problem: pockets should be JokerDeck_CardMask[] */
    JokerDeck_CardMask jpockets[ENUM_MAXPLAYERS];
    JokerDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    JokerDeck_CardMask jdead_5draw;

    /* Convert StdDeck pockets to JokerDeck */
    for (idx = 0; idx < npockets; idx++)
    {
      Universal_ConvertStdToJoker(pockets[idx], &jpockets[idx]);
      numToDeal[idx] = 5 - JokerDeck_numCards(jpockets[idx]);
    }
    Universal_ConvertStdToJoker(effective_dead, &jdead_5draw);

    ENUM_JOKERDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, jdead_5draw, unsharedCards, INNER_LOOP_5DRAW);
  }
  else if (game == game_5draw8)
  {
    /* we have a type problem: pockets should be JokerDeck_CardMask[] */
    JokerDeck_CardMask jpockets[ENUM_MAXPLAYERS];
    JokerDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    JokerDeck_CardMask jdead_5draw8;

    /* Convert StdDeck pockets to JokerDeck */
    for (idx = 0; idx < npockets; idx++)
    {
      Universal_ConvertStdToJoker(pockets[idx], &jpockets[idx]);
      numToDeal[idx] = 5 - JokerDeck_numCards(jpockets[idx]);
    }
    Universal_ConvertStdToJoker(effective_dead, &jdead_5draw8);

    ENUM_JOKERDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, jdead_5draw8, unsharedCards, INNER_LOOP_5DRAW8);
  }
  else if (game == game_5drawnsq)
  {
    /* we have a type problem: pockets should be JokerDeck_CardMask[] */
    JokerDeck_CardMask jpockets[ENUM_MAXPLAYERS];
    JokerDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    JokerDeck_CardMask jdead_5drawnsq;

    /* Convert StdDeck pockets to JokerDeck */
    for (idx = 0; idx < npockets; idx++)
    {
      Universal_ConvertStdToJoker(pockets[idx], &jpockets[idx]);
      numToDeal[idx] = 5 - JokerDeck_numCards(jpockets[idx]);
    }
    Universal_ConvertStdToJoker(effective_dead, &jdead_5drawnsq);

    ENUM_JOKERDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, jdead_5drawnsq, unsharedCards, INNER_LOOP_5DRAWNSQ);
  }
  else if (game == game_5draw_std || game == game_5draw8_std ||
           game == game_5drawnsq_std)
  {
    /* Standard 52-card deck: no joker can be dealt. */
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    if (nboard != 0)
      return 1;
    for (idx = 0; idx < npockets; idx++)
    {
      numToDeal[idx] = 5 - StdDeck_numCards(pockets[idx]);
      if (numToDeal[idx] < 0)
        return 1;
    }
    if (game == game_5draw_std)
    {
      ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, effective_dead,
                                             unsharedCards, INNER_LOOP_5DRAW_STD);
    }
    else if (game == game_5draw8_std)
    {
      ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, effective_dead,
                                             unsharedCards, INNER_LOOP_5DRAW8_STD);
    }
    else
    {
      ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, effective_dead,
                                             unsharedCards, INNER_LOOP_5DRAWNSQ_STD);
    }
  }
  else if (game == game_soko)
  {
    /* Five-card stud from the standard deck: complete each pocket to five
       cards and rank the result with the Sökö rules. */
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    pe_deck_spec_t soko_deck;
    pe_hand_ranking_config_t soko_cfg;
    if (nboard != 0)
      return 1; /* Sökö deals no board cards */
    if (pe_deck_get_predefined(PE_DECK_PRESET_STD, &soko_deck) != 0)
      return 1;
    if (pe_ranking_config_set_preset("soko", &soko_cfg) != 0)
      return 1;
    for (idx = 0; idx < npockets; idx++)
    {
      numToDeal[idx] = 5 - StdDeck_numCards(pockets[idx]);
      if (numToDeal[idx] < 0)
        return 1;
    }
    ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, effective_dead,
                                           unsharedCards,
                                           INNER_LOOP_SOKO(soko_deck, soko_cfg));
  }
  else if (game == game_lowball)
  {
    fprintf(stderr, "DEBUG: Entering game_lowball enumeration\n");
    fprintf(stderr, "DEBUG: npockets=%d, nboard=%d\n", npockets, nboard);

    /* we have a type problem: pockets should be JokerDeck_CardMask[] */
    JokerDeck_CardMask jpockets[ENUM_MAXPLAYERS];
    JokerDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    JokerDeck_CardMask jdead_lowball;

    /* Convert StdDeck pockets to JokerDeck */
    for (idx = 0; idx < npockets; idx++)
    {
      Universal_ConvertStdToJoker(pockets[idx], &jpockets[idx]);
      numToDeal[idx] = 5 - JokerDeck_numCards(jpockets[idx]);
      fprintf(stderr, "DEBUG: Player %d has %d cards, needs %d more\n",
              idx, JokerDeck_numCards(jpockets[idx]), numToDeal[idx]);
    }
    Universal_ConvertStdToJoker(effective_dead, &jdead_lowball);
    fprintf(stderr, "DEBUG: Dead cards count = %d\n", JokerDeck_numCards(jdead_lowball));
    fprintf(stderr, "DEBUG: Calling JOKERDECK_ENUMERATE_COMBINATIONS_D\n");

    ENUM_JOKERDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, jdead_lowball, unsharedCards, INNER_LOOP_LOWBALL);

    fprintf(stderr, "DEBUG: Finished game_lowball enumeration\n");
  }
  else if (game == game_lowball27)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 5 - StdDeck_numCards(pockets[idx]);
    ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, dead, unsharedCards, INNER_LOOP_LOWBALL27);
  }
  else if (game == game_drawmaha || game == game_drawmaha49 ||
           game == game_drawmaha_zero || game == game_drawmaha_dugi)
  {
    StdDeck_CardMask sharedCards;
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS + 1];
    int numToDeal[ENUM_MAXPLAYERS + 1];
    int plan = drawmaha_deal_plan(pockets, npockets, nboard, numToDeal);
    if (plan < 0)
    {
      return 1;
    }
    else if (plan > 0)
    {
      /* Some pocket is incomplete: deal the pockets and the board together. */
      ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets + 1, numToDeal,
                                             effective_dead, unsharedCards,
                                             INNER_LOOP_DRAWMAHA_DEALT);
    }
    else if (nboard == 0)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(5, effective_dead, sharedCards, INNER_LOOP_DRAWMAHA);
    }
    else if (nboard == 3)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(2, effective_dead, sharedCards, INNER_LOOP_DRAWMAHA);
    }
    else if (nboard == 4)
    {
      ENUM_STDDECK_ENUMERATE_K_FROM_DEAD(1, effective_dead, sharedCards, INNER_LOOP_DRAWMAHA);
    }
    else if (nboard == 5)
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_DRAWMAHA;
    }
    else
    {
      return 1;
    }
  }
  else if (game == game_badacey || game == game_badeucy)
  {
    if (!split_draw_deal_possible(pockets, board, effective_dead, npockets, nboard)) return 1;
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; ++idx) {
      numToDeal[idx] = 5 - StdDeck_numCards(pockets[idx]);
      if (numToDeal[idx] < 0) return 1;
    }
    ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, effective_dead,
                                           unsharedCards, INNER_LOOP_SPLIT_DRAW);
  }
  else if (game == game_27_triple_draw)
  {
    /* Triple draw is a draw poker game with no board */
    if (nboard != 0)
    {
      return 1; /* Triple draw has no board cards */
    }
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 5 - StdDeck_numCards(pockets[idx]);
    ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, effective_dead, unsharedCards, INNER_LOOP_27_TRIPLE_DRAW);
  }
  else if (game == game_a5_triple_draw)
  {
    /* A-5 Triple draw is a draw poker game with no board */
    if (nboard != 0)
    {
      return 1; /* Triple draw has no board cards */
    }
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 5 - StdDeck_numCards(pockets[idx]);
    ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, effective_dead, unsharedCards, INNER_LOOP_A5_TRIPLE_DRAW);
  }
  else if (game == game_archie)
  {
    if (nboard != 0)
      return 1;
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 5 - StdDeck_numCards(pockets[idx]);
    ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, effective_dead,
                                            unsharedCards, INNER_LOOP_ARCHIE);
  }
  else if (game == game_chinese13)
  {
    if (nboard != 0)
      return 1;
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 13 - StdDeck_numCards(pockets[idx]);
    ENUM_STDDECK_ENUMERATE_MULTI_FROM_DEAD(npockets, numToDeal, dead,
                                            unsharedCards, INNER_LOOP_CHINESE13);
  }
  else
  {
    return 1;
  }

  result->game = game;
  result->nplayers = npockets;
  result->sampleType = ENUM_EXHAUSTIVE;
  return 0;
}

int enumExhaustive(enum_game_t game, StdDeck_CardMask pockets[],
                   StdDeck_CardMask board, StdDeck_CardMask dead,
                   int npockets, int nboard, int orderflag,
                   enum_result_t *result)
{
  return enumExhaustive_with_override(game, pockets, board, dead, npockets,
                                      nboard, orderflag, result, NULL);
}

int enumExhaustiveDoubleBoard(enum_game_t game, StdDeck_CardMask pockets[],
                              StdDeck_CardMask board1, int nboard1,
                              StdDeck_CardMask board2, int nboard2,
                              StdDeck_CardMask dead, int npockets,
                              int orderflag, enum_result_t *result)
{
  StdDeck_CardMask overlap;
  StdDeck_CardMask_AND(overlap, board1, board2);
  if (game != game_doubleboard_omaha85 || nboard1 < 0 || nboard1 > 5 ||
      nboard2 < 0 || nboard2 > 5 || StdDeck_CardMask_ANY_SET(overlap, overlap))
    return 1;
  StdDeck_CardMask effective_dead = dead;
  StdDeck_CardMask_OR(effective_dead, effective_dead, board2);
  enum_double_board_override_t override = {board1, board2};
  return enumExhaustive_with_override(
      game, pockets, board1, effective_dead, npockets, nboard1 + nboard2,
      orderflag, result, &override);
}

static int enumSample_with_override(
    enum_game_t game, StdDeck_CardMask pockets[], StdDeck_CardMask board,
    StdDeck_CardMask dead, int npockets, int nboard, int niter, int orderflag,
    enum_result_t *result, const enum_double_board_override_t *override)
{
  int idx;
  int numCards;

  if (!result) return 1;
  enumResultClear(result);
  if ((game == game_sdholdem || game == game_sdholdem_straight_first) &&
      (niter < 1 || shortdeck_validate_deal(pockets, board, dead, npockets, nboard, game == game_sdholdem)))
    return 1;
  if (npockets > ENUM_MAXPLAYERS)
    return 1;

  /* Ensure we never enumerate cards already in board or pockets */
  StdDeck_CardMask effective_dead = dead;
  for (idx = 0; idx < npockets; idx++)
  {
    StdDeck_CardMask_OR(effective_dead, effective_dead, pockets[idx]);
  }
  StdDeck_CardMask_OR(effective_dead, effective_dead, board);
  if (game == game_royal || game == game_astud || game == game_italian)
  {
    int first_rank = game == game_royal ? StdDeck_Rank_TEN :
                     game == game_astud ? StdDeck_Rank_7 :
                     npockets <= 4 ? StdDeck_Rank_8 :
                     npockets == 5 ? StdDeck_Rank_7 : StdDeck_Rank_5;
    for (idx = 0; idx < npockets; ++idx)
      if (!mask_uses_only_ranks(pockets[idx], first_rank))
        return 1;
    if (!mask_uses_only_ranks(board, first_rank))
      return 1;
  }
  if (game == game_royal)
  {
    for (int rank = StdDeck_Rank_2; rank <= StdDeck_Rank_9; ++rank)
      for (int suit = StdDeck_Suit_FIRST; suit <= StdDeck_Suit_LAST; ++suit)
        StdDeck_CardMask_SET(effective_dead, StdDeck_MAKE_CARD(rank, suit));
  }
  else if (game == game_astud)
  {
    for (int rank = StdDeck_Rank_2; rank <= StdDeck_Rank_6; ++rank)
      for (int suit = StdDeck_Suit_FIRST; suit <= StdDeck_Suit_LAST; ++suit)
        StdDeck_CardMask_SET(effective_dead, StdDeck_MAKE_CARD(rank, suit));
  }
  else if (game == game_italian)
  {
    int first_rank = npockets <= 4 ? StdDeck_Rank_8 :
                     (npockets == 5 ? StdDeck_Rank_7 : StdDeck_Rank_5);
    for (int rank = StdDeck_Rank_2; rank < first_rank; ++rank)
      for (int suit = StdDeck_Suit_FIRST; suit <= StdDeck_Suit_LAST; ++suit)
        StdDeck_CardMask_SET(effective_dead, StdDeck_MAKE_CARD(rank, suit));
  }
  if (orderflag)
  {
    enum_ordering_mode_t mode;
    switch (game)
    {
    case game_holdem:
    case game_royal:
    case game_italian:
    case game_omaha:
    case game_omaha5:
    case game_omaha6:
    case game_7stud:
    case game_astud:
    case game_5draw:
    case game_5draw_std:
    case game_soko:
    case game_sdholdem:
    case game_sdholdem_straight_first:
      mode = enum_ordering_mode_hi;
      break;
    case game_razz:
    case game_lowball:
    case game_lowball27:
      mode = enum_ordering_mode_lo;
      break;
    case game_holdem8:
    case game_omaha8:
    case game_omaha85:
    case game_omaha86:
    case game_7stud8:
    case game_7studnsq:
    case game_5draw8:
    case game_5drawnsq:
    case game_5draw8_std:
    case game_5drawnsq_std:
    case game_pineapple8:
    case game_archie:
    case game_badugi_hilo:
    case game_badacey:
    case game_badeucy:
      mode = enum_ordering_mode_hilo;
      break;
    case game_doubleflop_holdem:
      mode = enum_ordering_mode_hihi;
      break;
    case game_drawmaha:
    case game_drawmaha49:
    case game_drawmaha_zero:
    case game_drawmaha_dugi:
    case game_pineapple:
    case game_pineapple_crazy:
    case game_pineapple_lazy:
    case game_27_triple_draw:
    case game_a5_triple_draw:
    case game_badugi:
    case game_fusion:
    case game_courchevel:
    case game_courchevel8:
    case game_irish:
    case game_ofc:
    case game_manila:
    case game_doubleboard_omaha85:
    case game_chinese13:
      mode = enum_ordering_mode_hi;
      break;
    case game_NUMGAMES:
    default:
      return 1;
    }
    if (enumResultAlloc(result, npockets, mode))
      return 1;
  }

  if (game == game_holdem || game == game_royal || game == game_italian)
  {
    StdDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_HOLDEM);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      for (int iter = 0; iter < niter; ++iter)
        INNER_LOOP_HOLDEM;
    }
  }
  else if (game == game_sdholdem || game == game_sdholdem_straight_first)
  {
    ShortDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(ShortDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_SDHOLDEM);
    }
    else
    {
      ShortDeck_CardMask_RESET(sharedCards);
      for (int iter = 0; iter < niter; ++iter)
        INNER_LOOP_SDHOLDEM;
    }
  }
  else if (game == game_holdem8)
  {
    StdDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_HOLDEM8);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_HOLDEM8;
      return 1;
    }
  }
  else if (game == game_omaha)
  {
    StdDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_OMAHA);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_OMAHA;
      return 1;
    }
  }
  else if (game == game_omaha5)
  {
    StdDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_OMAHA5);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_OMAHA5;
      return 1;
    }
  }
  else if (game == game_omaha6)
  {
    StdDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_OMAHA6);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_OMAHA6;
      return 1;
    }
  }
  else if (game == game_omaha8)
  {
    StdDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_OMAHA8);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_OMAHA8;
      return 1;
    }
  }
  else if (game == game_omaha85)
  {
    StdDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_OMAHA85);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_OMAHA85;
      return 1;
    }
  }
  else if (game == game_omaha86)
  {
    StdDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_OMAHA86);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_OMAHA86;
      return 1;
    }
  }
  else if (game == game_courchevel)
  {
    /* Courchevel: 5 hole cards, Omaha-style evaluation */
    StdDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_COURCHEVEL);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_COURCHEVEL;
      return 1;
    }
  }
  else if (game == game_courchevel8)
  {
    /* Courchevel Hi/Lo: 5 hole cards, Omaha Hi/Lo-style evaluation */
    StdDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_COURCHEVEL8);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      INNER_LOOP_COURCHEVEL8;
      return 1;
    }
  }
  else if (game == game_7stud)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 7 - StdDeck_numCards(pockets[idx]);
    DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards,
                                   npockets, numToDeal,
                                   dead, niter, INNER_LOOP_7STUD);
  }
  else if (game == game_astud)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 7 - StdDeck_numCards(pockets[idx]);
    DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards,
                                   npockets, numToDeal,
                                   effective_dead, niter, INNER_LOOP_ASTUD);
  }
  else if (game == game_7stud8)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 7 - StdDeck_numCards(pockets[idx]);
    DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards,
                                   npockets, numToDeal,
                                   dead, niter, INNER_LOOP_7STUD8);
  }
  else if (game == game_7studnsq)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 7 - StdDeck_numCards(pockets[idx]);
    DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards,
                                   npockets, numToDeal,
                                   dead, niter, INNER_LOOP_7STUDNSQ);
  }
  else if (game == game_razz)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 7 - StdDeck_numCards(pockets[idx]);
    DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards,
                                   npockets, numToDeal,
                                   dead, niter, INNER_LOOP_RAZZ);
  }
  else if (game == game_5draw)
  {
    /* we have a type problem: pockets should be JokerDeck_CardMask[] */
    JokerDeck_CardMask jpockets[ENUM_MAXPLAYERS];
    JokerDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    JokerDeck_CardMask jdead_5draw;

    /* Convert StdDeck pockets to JokerDeck */
    for (idx = 0; idx < npockets; idx++)
    {
      Universal_ConvertStdToJoker(pockets[idx], &jpockets[idx]);
      numToDeal[idx] = 5 - JokerDeck_numCards(jpockets[idx]);
    }
    Universal_ConvertStdToJoker(effective_dead, &jdead_5draw);

    JOKERDECK_MONTECARLO_PERMUTATIONS_D(unsharedCards,
                                        npockets, numToDeal,
                                        jdead_5draw, niter, INNER_LOOP_5DRAW);
  }
  else if (game == game_5draw8)
  {
    /* we have a type problem: pockets should be JokerDeck_CardMask[] */
    JokerDeck_CardMask jpockets[ENUM_MAXPLAYERS];
    JokerDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    JokerDeck_CardMask jdead_5draw8;

    /* Convert StdDeck pockets to JokerDeck */
    for (idx = 0; idx < npockets; idx++)
    {
      Universal_ConvertStdToJoker(pockets[idx], &jpockets[idx]);
      numToDeal[idx] = 5 - JokerDeck_numCards(jpockets[idx]);
    }
    Universal_ConvertStdToJoker(effective_dead, &jdead_5draw8);

    JOKERDECK_MONTECARLO_PERMUTATIONS_D(unsharedCards,
                                        npockets, numToDeal,
                                        jdead_5draw8, niter, INNER_LOOP_5DRAW8);
  }
  else if (game == game_5drawnsq)
  {
    /* we have a type problem: pockets should be JokerDeck_CardMask[] */
    JokerDeck_CardMask jpockets[ENUM_MAXPLAYERS];
    JokerDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    JokerDeck_CardMask jdead_5drawnsq;

    /* Convert StdDeck pockets to JokerDeck */
    for (idx = 0; idx < npockets; idx++)
    {
      Universal_ConvertStdToJoker(pockets[idx], &jpockets[idx]);
      numToDeal[idx] = 5 - JokerDeck_numCards(jpockets[idx]);
    }
    Universal_ConvertStdToJoker(effective_dead, &jdead_5drawnsq);

    JOKERDECK_MONTECARLO_PERMUTATIONS_D(unsharedCards,
                                        npockets, numToDeal,
                                        jdead_5drawnsq, niter, INNER_LOOP_5DRAWNSQ);
  }
  else if (game == game_5draw_std || game == game_5draw8_std ||
           game == game_5drawnsq_std)
  {
    /* Standard 52-card deck: no joker can be dealt. */
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    if (nboard != 0)
      return 1;
    for (idx = 0; idx < npockets; idx++)
    {
      numToDeal[idx] = 5 - StdDeck_numCards(pockets[idx]);
      if (numToDeal[idx] < 0)
        return 1;
    }
    if (game == game_5draw_std)
    {
      DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards, npockets, numToDeal,
                                     effective_dead, niter, INNER_LOOP_5DRAW_STD);
    }
    else if (game == game_5draw8_std)
    {
      DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards, npockets, numToDeal,
                                     effective_dead, niter, INNER_LOOP_5DRAW8_STD);
    }
    else
    {
      DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards, npockets, numToDeal,
                                     effective_dead, niter, INNER_LOOP_5DRAWNSQ_STD);
    }
  }
  else if (game == game_soko)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    pe_deck_spec_t soko_deck;
    pe_hand_ranking_config_t soko_cfg;
    if (nboard != 0)
      return 1; /* Sökö deals no board cards */
    if (pe_deck_get_predefined(PE_DECK_PRESET_STD, &soko_deck) != 0)
      return 1;
    if (pe_ranking_config_set_preset("soko", &soko_cfg) != 0)
      return 1;
    for (idx = 0; idx < npockets; idx++)
    {
      numToDeal[idx] = 5 - StdDeck_numCards(pockets[idx]);
      if (numToDeal[idx] < 0)
        return 1;
    }
    DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards, npockets, numToDeal,
                                   effective_dead, niter,
                                   INNER_LOOP_SOKO(soko_deck, soko_cfg));
  }
  else if (game == game_lowball)
  {
    /* we have a type problem: pockets should be JokerDeck_CardMask[] */
    JokerDeck_CardMask jpockets[ENUM_MAXPLAYERS];
    JokerDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    JokerDeck_CardMask jdead_lowball;

    /* Convert StdDeck pockets to JokerDeck */
    for (idx = 0; idx < npockets; idx++)
    {
      Universal_ConvertStdToJoker(pockets[idx], &jpockets[idx]);
      numToDeal[idx] = 5 - JokerDeck_numCards(jpockets[idx]);
    }
    Universal_ConvertStdToJoker(effective_dead, &jdead_lowball);

    JOKERDECK_MONTECARLO_PERMUTATIONS_D(unsharedCards,
                                        npockets, numToDeal,
                                        jdead_lowball, niter, INNER_LOOP_LOWBALL);
  }
  else if (game == game_lowball27)
  {
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 5 - StdDeck_numCards(pockets[idx]);
    DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards,
                                   npockets, numToDeal,
                                   dead, niter, INNER_LOOP_LOWBALL27);
  }
  else if (game == game_drawmaha || game == game_drawmaha49 ||
           game == game_drawmaha_zero || game == game_drawmaha_dugi)
  {
    StdDeck_CardMask sharedCards;
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS + 1];
    int numToDeal[ENUM_MAXPLAYERS + 1];
    int plan = drawmaha_deal_plan(pockets, npockets, nboard, numToDeal);
    numCards = 5 - nboard;
    if (plan < 0)
    {
      return 1;
    }
    else if (plan > 0)
    {
      /* Some pocket is incomplete: deal the pockets and the board together. */
      DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards, npockets + 1,
                                     numToDeal, effective_dead, niter,
                                     INNER_LOOP_DRAWMAHA_DEALT);
    }
    else if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_DRAWMAHA);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      for (int iter = 0; iter < niter; iter++)
      {
        INNER_LOOP_DRAWMAHA;
      }
    }
  }
  else if (game == game_pineapple)
  {
    StdDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_PINEAPPLE);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      for (int iter = 0; iter < niter; iter++)
      {
        INNER_LOOP_PINEAPPLE;
      }
    }
  }
  else if (game == game_pineapple8)
  {
    StdDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_PINEAPPLE8);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      for (int iter = 0; iter < niter; iter++)
      {
        INNER_LOOP_PINEAPPLE8;
      }
    }
  }
  else if (game == game_pineapple_lazy)
  {
    StdDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      /* effective_dead, not dead: the sampler must not redeal the board or
         anyone's hole cards. Most other games here still pass `dead` and
         misdeal because of it. */
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_PINEAPPLE_LAZY);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      for (int iter = 0; iter < niter; iter++)
      {
        INNER_LOOP_PINEAPPLE_LAZY;
      }
    }
  }
  else if (game == game_pineapple_crazy)
  {
    /* See the exhaustive path: the discard needs a flop and is resolved once,
       before sampling the remaining board cards. */
    StdDeck_CardMask sharedCards;
    StdDeck_CardMask _committed[ENUM_MAXPLAYERS];

    if (nboard < 3 || nboard > 5)
      return 1;
    if (pe_crazy_pineapple_commit(pockets, npockets, board, dead, _committed))
      return 1;

    numCards = 5 - nboard;
    if (numCards > 0)
    {
      /* effective_dead, not dead: the sampler must not redeal the board or
         anyone's hole cards. Most other games here still pass `dead` and
         misdeal because of it. */
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_PINEAPPLE_CRAZY);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      for (int iter = 0; iter < niter; iter++)
      {
        INNER_LOOP_PINEAPPLE_CRAZY;
      }
    }
  }
  else if (game == game_27_triple_draw)
  {
    if (nboard != 0)
    {
      return 1; /* Triple draw has no board cards */
    }
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 5 - StdDeck_numCards(pockets[idx]);
    DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards,
                                   npockets, numToDeal,
                                   effective_dead, niter, INNER_LOOP_27_TRIPLE_DRAW);
  }
  else if (game == game_a5_triple_draw)
  {
    if (nboard != 0)
    {
      return 1; /* Triple draw has no board cards */
    }
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 5 - StdDeck_numCards(pockets[idx]);
    DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards,
                                   npockets, numToDeal,
                                   effective_dead, niter, INNER_LOOP_A5_TRIPLE_DRAW);
  }
  else if (game == game_archie)
  {
    if (nboard != 0)
      return 1;
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 5 - StdDeck_numCards(pockets[idx]);
    DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards,
                                   npockets, numToDeal,
                                   effective_dead, niter, INNER_LOOP_ARCHIE);
  }
  else if (game == game_badacey || game == game_badeucy)
  {
    if (!split_draw_deal_possible(pockets, board, effective_dead, npockets, nboard)) return 1;
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; ++idx) {
      numToDeal[idx] = 5 - StdDeck_numCards(pockets[idx]);
      if (numToDeal[idx] < 0) return 1;
    }
    DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards, npockets,
                                  numToDeal, effective_dead, niter, INNER_LOOP_SPLIT_DRAW);
  }
  else if (game == game_badugi)
  {
    if (nboard != 0)
    {
      return 1; /* Badugi has no board cards */
    }
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 4 - StdDeck_numCards(pockets[idx]);
    DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards,
                                   npockets, numToDeal,
                                   effective_dead, niter, INNER_LOOP_BADUGI);
  }
  else if (game == game_badugi_hilo)
  {
    if (nboard != 0)
      return 1;
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 4 - StdDeck_numCards(pockets[idx]);
    DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards,
                                   npockets, numToDeal,
                                   effective_dead, niter, INNER_LOOP_BADUGI_HILO);
  }
  else if (game == game_chinese13)
  {
    if (nboard != 0)
      return 1;
    StdDeck_CardMask unsharedCards[ENUM_MAXPLAYERS];
    int numToDeal[ENUM_MAXPLAYERS];
    for (idx = 0; idx < npockets; idx++)
      numToDeal[idx] = 13 - StdDeck_numCards(pockets[idx]);
    DECK_MONTECARLO_PERMUTATIONS_D(StdDeck, unsharedCards,
                                   npockets, numToDeal,
                                   dead, niter, INNER_LOOP_CHINESE13);
  }
  else if (game == game_irish)
  {
    StdDeck_CardMask sharedCards;
    numCards = 5 - nboard;
    if (numCards > 0)
    {
      DECK_MONTECARLO_N_CARDS_D(StdDeck, sharedCards, effective_dead, numCards,
                                niter, INNER_LOOP_IRISH);
    }
    else
    {
      StdDeck_CardMask_RESET(sharedCards);
      for (int iter = 0; iter < niter; iter++)
      {
        INNER_LOOP_IRISH;
      }
    }
  }
  else if (game == game_fusion)
  {
    /* Sample the missing board cards and future hole cards, then evaluate the
       showdown with Omaha Hi rules. */
    int fusion_err = enum_fusion(pockets, board, effective_dead, npockets,
                                 nboard, 1, niter, result);
    if (fusion_err != 0)
      return fusion_err;
  }
  else if (game == game_doubleboard_omaha85)
  {
    if (nboard < 0 || nboard > 10)
      return 1;
    StdDeck_CardMask board_base1, board_base2;
    if (override != NULL)
      board_base1 = override->board1, board_base2 = override->board2;
    else if (nboard > 5)
      split_double_board(board, &board_base1, &board_base2);
    else
      board_base1 = board_base2 = board;
    int cardsNeeded1 = 5 - StdDeck_numCards(board_base1);
    int cardsNeeded2 = 5 - StdDeck_numCards(board_base2);
    for (int iter = 0; iter < niter; ++iter)
    {
      StdDeck_CardMask available, board1 = board_base1, board2 = board_base2;
      StdDeck_CardMask drawn;
      StdDeck_CardMask_RESET(drawn);
      StdDeck_CardMask_NOT(available, effective_dead);
      for (int j = 0; j < cardsNeeded1 + cardsNeeded2; ++j)
      {
        int count = StdDeck_numCards(available);
        if (count == 0)
          return 1;
        int selected = (int)pe_rng_below(pe_rng_current(), (uint32_t)count);
        for (int card = 0; card < StdDeck_N_CARDS; ++card)
        {
          if (!StdDeck_CardMask_CARD_IS_SET(available, card))
            continue;
          if (selected-- != 0)
            continue;
          StdDeck_CardMask_SET(drawn, card);
          StdDeck_CardMask_UNSET(available, card);
          if (j < cardsNeeded1)
            StdDeck_CardMask_SET(board1, card);
          else
            StdDeck_CardMask_SET(board2, card);
          break;
        }
      }
      {
        StdDeck_CardMask sharedCards1 = board1, sharedCards2 = board2;
        StdDeck_CardMask no_extra;
        StdDeck_CardMask_RESET(no_extra);
#define DOUBLEBOARD_OMAHA_EVAL_SAMPLE(board_mask, hi, lo)                           \
        do                                                                          \
        {                                                                           \
          StdDeck_CardMask _final_board;                                             \
          StdDeck_CardMask_OR(_final_board, (board_mask), no_extra);                 \
          StdDeck_OmahaHiLow8_EVAL(pockets[i], _final_board, &(hi), &(lo));           \
          (lo) = apply_low_qualifier((lo), LOW_QUALIFIER_8);                         \
        } while (0)
        INNER_LOOP_DOUBLEBOARD_OMAHA85({
            DOUBLEBOARD_OMAHA_EVAL_SAMPLE(sharedCards1, hival1[i], loval1[i]); }, {
            DOUBLEBOARD_OMAHA_EVAL_SAMPLE(sharedCards2, hival2[i], loval2[i]); });
#undef DOUBLEBOARD_OMAHA_EVAL_SAMPLE
      }
    }
  }
  else if (game == game_doubleflop_holdem)
  {
    fprintf(stderr, "DEBUG: Entering double flop Monte Carlo, niter=%d\n", niter);

    /* We need to sample cards for two boards */
    /* Each board needs 5 cards total */
    int cardsNeeded = 5 - nboard;           /* Cards needed per board */
    int totalCardsNeeded = cardsNeeded * 2; /* Total for both boards */

    for (int iter = 0; iter < niter; iter++)
    {
      StdDeck_CardMask availableCards;
      StdDeck_CardMask board1, board2;
      StdDeck_CardMask drawn;

      /* Start with all cards except dead ones */
      StdDeck_CardMask_NOT(availableCards, dead);
      StdDeck_CardMask_RESET(drawn);

      /* Initialize boards with existing board cards */
      board1 = board;
      board2 = board;

      /* Draw random cards for the two boards */
      for (int j = 0; j < totalCardsNeeded; j++)
      {
        int numAvailable = StdDeck_numCards(availableCards);
        if (numAvailable == 0)
          break;

        int r = (int)pe_rng_below(pe_rng_current(), (uint32_t)numAvailable);
        int count = 0;

        /* Find the r-th available card */
        for (int c = 0; c < StdDeck_N_CARDS; c++)
        {
          if (StdDeck_CardMask_CARD_IS_SET(availableCards, c))
          {
            if (count == r)
            {
              StdDeck_CardMask_SET(drawn, c);
              StdDeck_CardMask_UNSET(availableCards, c);

              /* Distribute cards: first cardsNeeded go to board1, rest to board2 */
              if (j < cardsNeeded)
              {
                StdDeck_CardMask_SET(board1, c);
              }
              else
              {
                StdDeck_CardMask_SET(board2, c);
              }
              break;
            }
            count++;
          }
        }
      }

      /* Now evaluate using the double flop inner loop */
      {
        int i;
        HandVal hival1[ENUM_MAXPLAYERS], hival2[ENUM_MAXPLAYERS];
        HandVal besthi1 = HandVal_NOTHING, besthi2 = HandVal_NOTHING;
        int hishare1 = 0, hishare2 = 0;
        double hipot1, hipot2;

        /* First pass: evaluate all hands */
        for (i = 0; i < npockets; i++)
        {
          StdDeck_CardMask _hand1, _hand2;
          StdDeck_CardMask_OR(_hand1, pockets[i], board1);
          StdDeck_CardMask_OR(_hand2, pockets[i], board2);
          hival1[i] = StdDeck_StdRules_EVAL_N(_hand1, 7);
          hival2[i] = StdDeck_StdRules_EVAL_N(_hand2, 7);
        }

        /* Find best hands for both boards */
        for (i = 0; i < npockets; i++)
        {
          if (hival1[i] > besthi1)
          {
            besthi1 = hival1[i];
            hishare1 = 1;
          }
          else if (hival1[i] == besthi1)
          {
            hishare1++;
          }
          if (hival2[i] > besthi2)
          {
            besthi2 = hival2[i];
            hishare2 = 1;
          }
          else if (hival2[i] == besthi2)
          {
            hishare2++;
          }
        }

        /* Pot distribution for each board */
        hipot1 = besthi1 != HandVal_NOTHING ? 1.0 / hishare1 : 0;
        hipot2 = besthi2 != HandVal_NOTHING ? 1.0 / hishare2 : 0;

        /* Award pots and update statistics */
        for (i = 0; i < npockets; i++)
        {
          double potfrac = 0;
          int wins = 0, ties = 0, losses = 0;

          /* Board 1 results */
          if (hival1[i] == besthi1)
          {
            potfrac += hipot1 / 2; /* Half pot from board 1 */
            if (hishare1 == 1)
              wins++;
            else
              ties++;
          }
          else
          {
            losses++;
          }

          /* Board 2 results */
          if (hival2[i] == besthi2)
          {
            potfrac += hipot2 / 2; /* Half pot from board 2 */
            if (hishare2 == 1)
              wins++;
            else
              ties++;
          }
          else
          {
            losses++;
          }

          /* Update EV */
          result->ev[i] += potfrac;

          /* Update win/tie/loss counters based on overall result */
          if (wins == 2)
          {
            /* Won both boards outright */
            result->nwinhi[i]++;
            result->nscoop[i]++;
            if (iter < 5)
              fprintf(stderr, "DEBUG: Player %d won both boards (iter %d)\n", i, iter);
          }
          else if (wins == 1 && ties == 1)
          {
            /* Won one, tied one */
            result->nwinhi[i]++;
            if (iter < 5)
              fprintf(stderr, "DEBUG: Player %d won one, tied one (iter %d)\n", i, iter);
          }
          else if (wins == 1 && losses == 1)
          {
            /* Won one, lost one - this is a tie overall */
            result->ntiehi[i]++;
            if (iter < 5)
              fprintf(stderr, "DEBUG: Player %d won one, lost one = tie (iter %d)\n", i, iter);
          }
          else if (ties == 2)
          {
            /* Tied both boards */
            result->ntiehi[i]++;
            if (iter < 5)
              fprintf(stderr, "DEBUG: Player %d tied both boards (iter %d)\n", i, iter);
          }
          else if (ties == 1 && losses == 1)
          {
            /* Tied one, lost one */
            result->nlosehi[i]++;
            if (iter < 5)
              fprintf(stderr, "DEBUG: Player %d tied one, lost one (iter %d)\n", i, iter);
          }
          else if (losses == 2)
          {
            /* Lost both boards */
            result->nlosehi[i]++;
            if (iter < 5)
              fprintf(stderr, "DEBUG: Player %d lost both boards (iter %d)\n", i, iter);
          }
        }

        /* Increment samples counter for this iteration */
        result->nsamples++;
      }
    }
  }
  else
  {
    return 1;
  }

  result->game = game;
  result->nplayers = npockets;
  result->sampleType = ENUM_SAMPLE;

  /* Debug output for double flop */
  if (game == game_doubleflop_holdem)
  {
    fprintf(stderr, "\nDEBUG: Final statistics for double flop:\n");
    for (int i = 0; i < npockets; i++)
    {
      fprintf(stderr, "Player %d: wins=%d, losses=%d, ties=%d, scoops=%d, ev=%.3f\n",
              i, result->nwinhi[i], result->nlosehi[i], result->ntiehi[i],
              result->nscoop[i], result->ev[i]);
    }
    fprintf(stderr, "Total samples: %d\n\n", result->nsamples);
  }

  return 0;
}

int enumSample(enum_game_t game, StdDeck_CardMask pockets[],
               StdDeck_CardMask board, StdDeck_CardMask dead,
               int npockets, int nboard, int niter, int orderflag,
               enum_result_t *result)
{
  return enumSample_with_override(game, pockets, board, dead, npockets,
                                  nboard, niter, orderflag, result, NULL);
}

int enumSampleDoubleBoard(enum_game_t game, StdDeck_CardMask pockets[],
                          StdDeck_CardMask board1, int nboard1,
                          StdDeck_CardMask board2, int nboard2,
                          StdDeck_CardMask dead, int npockets, int niter,
                          int orderflag, enum_result_t *result)
{
  StdDeck_CardMask overlap;
  StdDeck_CardMask_AND(overlap, board1, board2);
  if (game != game_doubleboard_omaha85 || nboard1 < 0 || nboard1 > 5 ||
      nboard2 < 0 || nboard2 > 5 || StdDeck_CardMask_ANY_SET(overlap, overlap))
    return 1;
  StdDeck_CardMask effective_dead = dead;
  StdDeck_CardMask_OR(effective_dead, effective_dead, board2);
  enum_double_board_override_t override = {board1, board2};
  return enumSample_with_override(
      game, pockets, board1, effective_dead, npockets, nboard1 + nboard2,
      niter, orderflag, result, &override);
}

void enumResultClear(enum_result_t *result)
{
  memset(result, 0, sizeof(enum_result_t));
}

/* NOTE: this memsets the struct, which drops result->ordering without freeing
 * it. That is deliberate — it doubles as the initializer for a fresh, still
 * uninitialized enum_result_t, so it cannot dereference the old pointer. Call
 * enumResultFree() first if the result may already own an ordering. The
 * enumeration entry points below clear the caller's result on entry and
 * allocate their own ordering, so callers should hand them a cleared struct
 * rather than a pre-allocated one. */
void enumResultClear(enum_result_t *result);

void enumResultFree(enum_result_t *result)
{
  if (result->ordering != NULL)
  {
    if (result->ordering->hist != NULL)
      free(result->ordering->hist);
    free(result->ordering);
    result->ordering = NULL;
  }
}

int enumResultAlloc(enum_result_t *result, int nplayers,
                    enum_ordering_mode_t mode)
{
  int nentries;
  switch (mode)
  {
  case enum_ordering_mode_hi:
  case enum_ordering_mode_lo:
    nentries = ENUM_ORDERING_NENTRIES(nplayers);
    break;
  case enum_ordering_mode_hilo:
    nentries = ENUM_ORDERING_NENTRIES_HILO(nplayers);
    break;
  case enum_ordering_mode_hihi:
    /* For double flop, we need space for all combinations of ranks on both boards */
    nentries = ENUM_ORDERING_NENTRIES(nplayers) * ENUM_ORDERING_NENTRIES(nplayers);
    break;
  case enum_ordering_mode_none:
    return 0;
  default:
    return 1;
  }
  if (nentries <= 0)
    return 1;
  result->ordering = (enum_ordering_t *)malloc(sizeof(enum_ordering_t));
  if (result->ordering == NULL)
    return 1;
  result->ordering->mode = mode;
  result->ordering->nplayers = nplayers;
  result->ordering->nentries = nentries;
  result->ordering->hist = (unsigned int *)calloc(nentries, sizeof(int));
  if (result->ordering->hist == NULL)
  {
    free(result->ordering);
    result->ordering = NULL;
    return 1;
  }
  return 0;
}

enum_gameparams_t *
enumGameParams(enum_game_t game)
{
  if (game == game_sdholdem_straight_first)
    return &enum_gameparams[game_NUMGAMES];
  if (game >= 0 && game < game_NUMGAMES)
    return &enum_gameparams[game];
  else
    return NULL;
}

static void
enumResultPrintOrdering(enum_result_t *result, int terse)
{
  int i, k;

  if (!terse)
    printf("Histogram of relative hand ranks:\n");
  if (result->ordering->mode == enum_ordering_mode_hi ||
      result->ordering->mode == enum_ordering_mode_lo)
  {
    if (!terse)
    {
      for (k = 0; k < result->ordering->nplayers; k++)
        printf(" %2c", 'A' + k);
      printf(" %8s\n", "Freq");
    }
    else
      printf("ORD %d %d:", result->ordering->mode, result->ordering->nplayers);
    for (i = 0; i < result->ordering->nentries; i++)
    {
      if (result->ordering->hist[i] > 0)
      {
        for (k = 0; k < result->ordering->nplayers; k++)
        {
          int rank = ENUM_ORDERING_DECODE_K(i,
                                            result->ordering->nplayers, k);
          if (rank == result->ordering->nplayers)
            printf(" NQ");
          else
          {
            printf(" %2d", rank + 1);
          }
        }
        printf(" %8d", result->ordering->hist[i]);
        printf(terse ? "|" : "\n");
      }
    }
  }
  else if (result->ordering->mode == enum_ordering_mode_hilo)
  {
    if (!terse)
    {
      printf("HI:");
      for (k = 0; k < result->ordering->nplayers; k++)
        printf(" %2c", 'A' + k);
      printf("  LO:");
      for (k = 0; k < result->ordering->nplayers; k++)
        printf(" %2c", 'A' + k);
      printf(" %8s\n", "Freq");
    }
    else
      printf("ORD %d %d:", result->ordering->mode, result->ordering->nplayers);
    for (i = 0; i < result->ordering->nentries; i++)
    {
      if (result->ordering->hist[i] > 0)
      {
        if (!terse)
          printf("   ");
        for (k = 0; k < result->ordering->nplayers; k++)
        {
          int rankhi = ENUM_ORDERING_DECODE_HILO_K_HI(i,
                                                      result->ordering->nplayers, k);
          if (rankhi == result->ordering->nplayers)
            printf(" NQ");
          else
          {
            printf(" %2d", rankhi + 1);
          }
        }
        if (!terse)
          printf("     ");
        for (k = 0; k < result->ordering->nplayers; k++)
        {
          int ranklo = ENUM_ORDERING_DECODE_HILO_K_LO(i,
                                                      result->ordering->nplayers, k);
          if (ranklo == result->ordering->nplayers)
            printf(" NQ");
          else
          {
            printf(" %2d", ranklo + 1);
          }
        }
        printf(" %8d", result->ordering->hist[i]);
        printf(terse ? "|" : "\n");
      }
    }
  }
  else if (result->ordering->mode == enum_ordering_mode_hihi)
  {
    if (!terse)
    {
      printf("Board1:");
      for (k = 0; k < result->ordering->nplayers; k++)
        printf(" %2c", 'A' + k);
      printf("  Board2:");
      for (k = 0; k < result->ordering->nplayers; k++)
        printf(" %2c", 'A' + k);
      printf(" %8s\n", "Freq");
    }
    else
      printf("ORD %d %d:", result->ordering->mode, result->ordering->nplayers);

    for (i = 0; i < result->ordering->nentries; i++)
    {
      if (result->ordering->hist[i] > 0)
      {
        int nplayers = result->ordering->nplayers;
        int rank1_base = i / ENUM_ORDERING_NENTRIES(nplayers);
        int rank2_base = i % ENUM_ORDERING_NENTRIES(nplayers);

        if (!terse)
          printf("      ");

        /* Print ranks for board 1 */
        for (k = 0; k < nplayers; k++)
        {
          int rank1 = ENUM_ORDERING_DECODE_K(rank1_base, nplayers, k);
          if (rank1 == nplayers)
            printf(" NQ");
          else
            printf(" %2d", rank1 + 1);
        }

        if (!terse)
          printf("        ");

        /* Print ranks for board 2 */
        for (k = 0; k < nplayers; k++)
        {
          int rank2 = ENUM_ORDERING_DECODE_K(rank2_base, nplayers, k);
          if (rank2 == nplayers)
            printf(" NQ");
          else
            printf(" %2d", rank2 + 1);
        }

        printf(" %8d", result->ordering->hist[i]);
        printf(terse ? "|" : "\n");
      }
    }
  }
  if (terse)
    printf("\n");
}

/* Hands reach the printers as StdDeck masks. A joker game carries its joker in
 * the mask's joker slot (see Universal_ConvertToStd), so render those with the
 * joker deck, where that slot comes out as "Xx". */
static const char *enum_mask_string(enum_game_t game, StdDeck_CardMask mask) {
  if (Universal_DetermineRequiredDeckType(game) == UNIVERSAL_DECK_JOKER) {
    JokerDeck_CardMask joker;

    Universal_ConvertStdToJoker(mask, &joker);
    return DmaskString(JokerDeck, joker);
  }
  return DmaskString(StdDeck, mask);
}

void enumResultPrint(enum_result_t *result, StdDeck_CardMask pockets[],
                     StdDeck_CardMask board)
{
  int i;
  enum_gameparams_t *gp;
  int width;

  gp = enumGameParams(result->game);
  if (gp == NULL)
  {
    printf("enumResultPrint: invalid game type\n");
    return;
  }
  width = gp->maxpocket * 3 - 1;
  printf("%s: %d %s %s%s", gp->name, result->nsamples,
         (result->sampleType == ENUM_SAMPLE) ? "sampled" : "enumerated",
         (gp->maxboard > 0) ? "board" : "outcome",
         (result->nsamples == 1 ? "" : "s"));
  if (!StdDeck_CardMask_IS_EMPTY(board))
    printf(" containing %s", enum_mask_string(result->game, board));
  printf("\n");

  if (gp->haslopot && gp->hashipot)
  {
    printf("%*s %7s   %7s %7s %7s   %7s %7s %7s   %5s\n",
           -width, "cards", "scoop",
           "HIwin", "HIlos", "HItie",
           "LOwin", "LOlos", "LOtie",
           "EV");
    for (i = 0; i < result->nplayers; i++)
    {
      printf("%*s %7d   %7d %7d %7d   %7d %7d %7d   %5.3f\n",
             -width, enum_mask_string(result->game, pockets[i]), result->nscoop[i],
             result->nwinhi[i], result->nlosehi[i], result->ntiehi[i],
             result->nwinlo[i], result->nloselo[i], result->ntielo[i],
             result->ev[i] / result->nsamples);
    }
#if 0
    {
    int j;
    /* experimental output format to show pot splitting */
    printf("\n%*s", -width, "cards");
    for (j=0; j<=result->nplayers; j++)
      printf(" %6s%d", "HI", j);
    for (j=0; j<=result->nplayers; j++)
      printf(" %6s%d", "LO", j);
    printf("\n");
    for (i=0; i<result->nplayers; i++) {
      printf("%*s", -width, DmaskString(StdDeck, pockets[i]));
      for (j=0; j<=result->nplayers; j++)
        printf(" %7d", result->nsharehi[i][j]);
      for (j=0; j<=result->nplayers; j++)
        printf(" %7d", result->nsharelo[i][j]);
      printf("\n");
    }
    }
#endif
  }
  else
  {
    printf("%*s %7s %6s   %7s %6s   %7s %6s     %5s\n",
           -width, "cards", "win", "%win", "lose", "%lose", "tie", "%tie", "EV");
    if (gp->haslopot)
    {
      for (i = 0; i < result->nplayers; i++)
      {
        printf("%*s %7d %6.2f   %7d %6.2f   %7d %6.2f     %5.3f\n",
               -width, enum_mask_string(result->game, pockets[i]),
               result->nwinlo[i], 100.0 * result->nwinlo[i] / result->nsamples,
               result->nloselo[i], 100.0 * result->nloselo[i] / result->nsamples,
               result->ntielo[i], 100.0 * result->ntielo[i] / result->nsamples,
               result->ev[i] / result->nsamples);
      }
    }
    else if (gp->hashipot)
    {
      for (i = 0; i < result->nplayers; i++)
      {
        printf("%*s %7d %6.2f   %7d %6.2f   %7d %6.2f     %5.3f\n",
               -width, enum_mask_string(result->game, pockets[i]),
               result->nwinhi[i], 100.0 * result->nwinhi[i] / result->nsamples,
               result->nlosehi[i], 100.0 * result->nlosehi[i] / result->nsamples,
               result->ntiehi[i], 100.0 * result->ntiehi[i] / result->nsamples,
               result->ev[i] / result->nsamples);
      }
    }
  }

  if (result->ordering != NULL)
    enumResultPrintOrdering(result, 0);
}

void enumResultPrintTerse(enum_result_t *result, StdDeck_CardMask pockets[],
                          StdDeck_CardMask board)
{
  int i;

  printf("EV %d:", result->nplayers);
  for (i = 0; i < result->nplayers; i++)
    printf(" %8.6f", result->ev[i] / result->nsamples);
  printf("\n");
  if (result->ordering != NULL)
    enumResultPrintOrdering(result, 1);
}
