/*
 * Copyright (C) 2002-2006
 *           Michael Maurer <mjmaurer@yahoo.com>
 *           Loic Dachary <loic@dachary.org>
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
/* $Id: enumdefs.h 5146 2008-12-04 03:11:22Z bkuhn $ */

#ifndef ENUMDEFS_H
#define ENUMDEFS_H

#include <poker_eval/equity/enumord.h>
#include <poker_eval/core/pokereval_export.h>
#include <poker_eval/deck/deck_std.h>
#include <poker_eval/core/low_qualifier.h>

#define ENUM_MAXPLAYERS 12

typedef enum {
  /* do not reorder -- some other static arrays depend on this order */
  game_holdem,
  game_holdem8,
  game_omaha,
  game_omaha5,
  game_omaha6,
  game_omaha8,
  game_omaha85,
  game_omaha86,
  game_7stud,
  game_7stud8,
  game_7studnsq,
  game_razz,
  game_5draw,
  game_5draw8,
  game_5drawnsq,
  game_lowball,
  game_lowball27,
  game_sdholdem,
  game_doubleflop_holdem,
  game_drawmaha,
  game_pineapple,
  game_pineapple8,
  game_27_triple_draw,
  game_a5_triple_draw,
  game_badacey,
  game_badeucy,
  game_badugi,
  game_fusion,
  game_courchevel,
  game_courchevel8,
  game_irish,
  game_ofc,
  game_manila,
  /* New games must be appended here: enum_gameparams[] is indexed by this
     enum, so inserting in the middle silently mismatches every later game. */
  game_pineapple_crazy,
  game_pineapple_lazy,
  /* Extended variant registry (ISSUE-08/#164).  Keep appended: the
     enum_gameparams table is indexed by enum_game_t. */
  game_royal,
  game_astud,
  game_italian,
  game_archie,
  game_badugi_hilo,
  game_drawmaha49,
  game_drawmaha_zero,
  game_drawmaha_dugi,
  game_doubleboard_omaha85,
  game_chinese13,
  /* Five-card draw dealt from the standard 52-card deck (#303).  game_5draw*
     above are the joker variants and deal from a 53-card JokerDeck. */
  game_5draw_std,
  game_5draw8_std,
  game_5drawnsq_std,
  /* Sökö / Soko (Scandinavian / Canadian Stud): five-card stud, one downcard
     and four upcards, high only, ranked with the official Sökö order
     (four-card straight and four-card flush sit above one pair). */
  game_soko,
  game_NUMGAMES,
  /* Internal equity dispatch for the explicit straight-first profile.
   * Keep outside the legacy game range and its public name registry. */
  game_sdholdem_straight_first = game_NUMGAMES + 1
} enum_game_t;

typedef struct {
  enum_game_t	game;
  int           minpocket;
  int           maxpocket;
  int          	maxboard;
  int		haslopot;
  int		hashipot;
  low_qualifier_t low_qualifier;  /* LOW_QUALIFIER_NONE, LOW_QUALIFIER_8, or LOW_QUALIFIER_7 */
  const char *	name;
} enum_gameparams_t;

typedef enum { ENUM_EXHAUSTIVE, ENUM_SAMPLE } enum_sample_t;

typedef struct {
  enum_game_t game;
  enum_sample_t sampleType;
  unsigned int nsamples;
  unsigned int nplayers;
  unsigned int nwinhi[ENUM_MAXPLAYERS];	/* qualifies for high and wins (no tie) */
  unsigned int ntiehi[ENUM_MAXPLAYERS];	/* qualifies for high and ties */
  unsigned int nlosehi[ENUM_MAXPLAYERS];/* qualifies for high and loses */
  unsigned int nwinlo[ENUM_MAXPLAYERS];	/* qualifies for low and wins (no tie) */
  unsigned int ntielo[ENUM_MAXPLAYERS];	/* qualifies for low and ties */
  unsigned int nloselo[ENUM_MAXPLAYERS];/* qualifies for low and loses */
  unsigned int nscoop[ENUM_MAXPLAYERS]; /* wins entire pot */

  /* nsharehi[i][H] is the number of times that player i tied for the best
     high hand with H total players (including player i), or received no
     share of the pot if H=0; likewise for nsharelo. */
  unsigned int nsharehi[ENUM_MAXPLAYERS][ENUM_MAXPLAYERS+1];
  unsigned int nsharelo[ENUM_MAXPLAYERS][ENUM_MAXPLAYERS+1];

  /* nshare[i][H][L] is the number of times that player i tied for the best
     high hand with H total players (including player i) and simultaneously
     tied for the best low hand with L total players (including player i),
     where H=0 and L=0 indicate that player i did not win the corresponding
     share of the pot.  For example, nshare[i][1][1] is the number of times
     that player i scooped both high and low; nshare[i][1][2] is the number of
     times that player i won high and split low with one player.  Note that
     the H=0 and L=0 buckets include cases where player i didn't qualify
     (e.g., for an 8-or-better low), which differs from the definition of
     nlosehi[] and nloselo[] above.  So you can't compute ev[] from
     nshare[][][]. */
  unsigned int nshare[ENUM_MAXPLAYERS][ENUM_MAXPLAYERS+1][ENUM_MAXPLAYERS+1];

  /* ev[i] is the pot equity of player i averaged over all outcomes */
  double ev[ENUM_MAXPLAYERS];

  enum_ordering_t *ordering;	/* detailed relative hand rank ordering */
} enum_result_t;  

extern POKEREVAL_EXPORT void enumResultPrint(enum_result_t *result, StdDeck_CardMask pockets[],
                            StdDeck_CardMask board);
extern POKEREVAL_EXPORT void enumResultPrintTerse(enum_result_t *result,
                                 StdDeck_CardMask pockets[],
                                 StdDeck_CardMask board);
extern POKEREVAL_EXPORT void enumResultClear(enum_result_t *result);
extern POKEREVAL_EXPORT void enumResultFree(enum_result_t *result);
extern POKEREVAL_EXPORT int enumResultAlloc(enum_result_t *result, int nplayers,
                           enum_ordering_mode_t mode);
extern POKEREVAL_EXPORT int enumExhaustive(enum_game_t game, StdDeck_CardMask pockets[],
                          StdDeck_CardMask board, StdDeck_CardMask dead,
                          int npockets, int nboard, int orderflag,
                          enum_result_t *result);
/* Double-board Omaha uses separate masks so board membership is not lost in
 * the unordered StdDeck_CardMask representation. */
extern POKEREVAL_EXPORT int enumExhaustiveDoubleBoard(
    enum_game_t game, StdDeck_CardMask pockets[],
    StdDeck_CardMask board1, int nboard1,
    StdDeck_CardMask board2, int nboard2,
    StdDeck_CardMask dead, int npockets, int orderflag,
    enum_result_t *result);
extern POKEREVAL_EXPORT int enumExhaustive_dispatch(enum_game_t game, StdDeck_CardMask pockets[],
                                  StdDeck_CardMask board, StdDeck_CardMask dead,
                                  int npockets, int nboard, int orderflag,
                                  enum_result_t *result);
typedef enum {
  enum_dispatch_backend_classic = 0,
  enum_dispatch_backend_eedc,
  enum_dispatch_backend_eedc_omaha_opt
} enum_dispatch_backend_t;

extern POKEREVAL_EXPORT enum_dispatch_backend_t enum_dispatch_last_backend(void);
extern POKEREVAL_EXPORT const char *enum_dispatch_backend_name(enum_dispatch_backend_t backend);
extern POKEREVAL_EXPORT int enumSample(enum_game_t game, StdDeck_CardMask pockets[],
                      StdDeck_CardMask board, StdDeck_CardMask dead,
                      int npockets, int nboard, int niter, int orderflag,
                      enum_result_t *result);
extern POKEREVAL_EXPORT int enumSampleDoubleBoard(
    enum_game_t game, StdDeck_CardMask pockets[],
    StdDeck_CardMask board1, int nboard1,
    StdDeck_CardMask board2, int nboard2,
    StdDeck_CardMask dead, int npockets, int niter, int orderflag,
    enum_result_t *result);
extern POKEREVAL_EXPORT enum_gameparams_t *enumGameParams(enum_game_t game);

/* A card mask has no street order. Supply exactly the three flop cards when
 * committing a Crazy Pineapple discard. Returns 0 on success. */
extern POKEREVAL_EXPORT int pe_crazy_pineapple_commit(
    StdDeck_CardMask pockets[], int npockets, StdDeck_CardMask board,
    StdDeck_CardMask dead, StdDeck_CardMask committed[]);
extern POKEREVAL_EXPORT int pe_crazy_pineapple_flop_valid(
    StdDeck_CardMask board, StdDeck_CardMask flop);

#endif
