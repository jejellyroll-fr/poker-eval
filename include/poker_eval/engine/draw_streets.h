/*
 * Draw streets: the three draw rounds of Badugi, 2-7 triple draw and A-5 triple
 * draw, the single draw round of 2-7 single draw and 5-card draw high, and the
 * fixed-limit betting between them.
 *
 * Issue #534. This module walks a whole draw hand: it deals, runs the betting
 * and draw rounds in order, and closes each round. Triple draw and Badugi play
 * four betting rounds and three draw rounds. The single draw games play two
 * betting rounds and one draw round.
 * It does not evaluate the showdown: the caller gives the place of each seat,
 * and the module pays the pot out in layers.
 *
 * The rules used here, once, so that the callers do not repeat them:
 *
 *   - Badugi deals four cards, 2-7 triple draw, A-5 triple draw, 2-7 single
 *     draw and 5-card draw high five. The deal goes clockwise from the seat
 *     left of the button, one card to each live seat at a time.
 *   - A triple draw or Badugi hand has four betting rounds: before the first
 *     draw, between the draws, and after the last draw. The first two use the
 *     small bet, the last two the big bet.
 *   - A single draw hand (2-7 single draw or 5-card draw high) has two betting
 *     rounds: bet1 before the draw uses the small bet, and bet2 after the draw
 *     uses the big bet. It stops there and goes to the showdown.
 *   - The seat left of the button posts the small blind, and the seat after it
 *     posts the big blind, before the first betting round. With two seats the
 *     button posts the small blind, because the button acts first before the
 *     draw. There is no ante.
 *   - A round holds one bet and at most `raise_cap` raises. Default is three
 *     raises with $5/$10 blinds and $10/$20 limits. The big blind counts as
 *     the opening bet, so bet1 starts with a call, a fold or a raise.
 *   - A seat plays a stack. A blind above the stack posts the whole stack, and
 *     the opening bet of bet1 stays the big blind, so a short blind does not
 *     lower it. A call that costs more than the stack puts the whole stack in
 *     and leaves the seat all-in with an empty stack: it stays in the hand and
 *     draws, but it never acts again. A bet and a raise must be a full bet,
 *     so a short seat can only check, call or fold. A seat owes no more than
 *     it holds.
 *   - The first betting round starts on the first live seat after the big
 *     blind. The other rounds start on the first live seat after the button.
 *   - A round closes as soon as every live seat with chips left has acted and
 *     put in the same amount. One live seat with chips left closes it.
 *   - A draw round lets every live seat, clockwise from the seat left of the
 *     button, throw cards away and take replacements. The number of cards a
 *     seat replaces is public; the cards themselves are not.
 *   - A seat may discard a card only from its own hand, and may replace it
 *     only with a card that no seat holds. A card thrown away can come back,
 *     as in the chance model of draw_chance.h.
 *
 * Cards use the modern deck index: card = rank + 13 * suit.
 */
#ifndef POKER_EVAL_DRAW_STREETS_H
#define POKER_EVAL_DRAW_STREETS_H

#include <stdbool.h>
#include <stdint.h>
#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/engine/solvers/cfr/draw_abstraction.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_DRAW_MAX_SEATS 6 /* the cap of all three games */
#define PE_DRAW_DEFAULT_SMALL_BLIND 5
#define PE_DRAW_DEFAULT_BIG_BLIND 10
#define PE_DRAW_DEFAULT_SMALL_BET 10
#define PE_DRAW_DEFAULT_BIG_BET 20
#define PE_DRAW_DEFAULT_RAISE_CAP 3
#define PE_DRAW_STACK_UNLIMITED INT64_MAX /* a seat with no chip limit */

/* The steps of a hand, in play order. `deal` deals the hand, `drawN` replaces
 * cards, `betN` bets, and `showdown` does nothing. A single draw hand uses
 * deal, bet1, draw1 and bet2, then goes to showdown. */
typedef enum
{
    PE_DRAW_STEP_DEAL = 0,
    PE_DRAW_STEP_BET1,
    PE_DRAW_STEP_DRAW1,
    PE_DRAW_STEP_BET2,
    PE_DRAW_STEP_DRAW2,
    PE_DRAW_STEP_BET3,
    PE_DRAW_STEP_DRAW3,
    PE_DRAW_STEP_BET4,
    PE_DRAW_STEP_SHOWDOWN,
    PE_DRAW_STEP_COUNT
} pe_draw_step_t;

typedef struct
{
    int64_t small_blind; /* posted by the seat left of the button */
    int64_t big_blind;   /* posted by the seat after the small blind */
    int64_t small_bet;
    int64_t big_bet;
    int raise_cap; /* raises after the opening bet; 3 means four bets */
} pe_draw_betting_rules_t;

/* The house game: $5/$10 blinds, $10/$20 limits, three-raise cap. */
pe_draw_betting_rules_t PeDraw_DefaultBettingRules(void);

/* True when the small bet is positive, the big bet is at least the small bet,
 * the small blind is positive, the big blind is at least the small blind and
 * no more than the small bet, and the raise cap is zero or more. */
bool PeDraw_BettingRulesValid(const pe_draw_betting_rules_t *rules);

/* The hand size of the variant, or 0 when the variant is unknown. */
int PeDraw_HandCards(pe_draw_variant_t variant);

/* Step shape. The name is never NULL; an unknown step gives "invalid". */
const char *PeDraw_StepName(pe_draw_step_t step);
bool PeDraw_StepIsBet(pe_draw_step_t step);
bool PeDraw_StepIsDraw(pe_draw_step_t step);

/* The unit of the triple-draw step: 0 for the deal, the draws and the
 * showdown, the small bet on bet1 and bet2, the big bet on bet3 and bet4. */
int64_t PeDraw_StepBet(pe_draw_step_t step,
                       const pe_draw_betting_rules_t *rules);

/* The unit of a step for a variant. It matches PeDraw_StepBet except in the
 * single draw games, where bet2 uses the big bet. */
int64_t PeDraw_StepBetForVariant(pe_draw_step_t step,
                                 pe_draw_variant_t variant,
                                 const pe_draw_betting_rules_t *rules);

/* One hand. The draws of a seat are public only as a count. */
typedef struct
{
    pe_draw_variant_t variant;
    pe_draw_betting_rules_t rules;
    int seats;
    int button;    /* the action starts on the first live seat after it */
    int hand_size; /* 4 for Badugi, 5 for the other draw games */
    pe_draw_step_t step;

    mask_t hand[PE_DRAW_MAX_SEATS];
    mask_t discarded[PE_DRAW_MAX_SEATS]; /* waiting for a replacement */
    int draws[PE_DRAW_MAX_SEATS];       /* cards replaced, all rounds */
    int round_draws[PE_DRAW_MAX_SEATS]; /* cards replaced on the last draw round */
    bool folded[PE_DRAW_MAX_SEATS];

    int deal_seat;              /* next seat to deal, -1 when the deal is done */
    int draw_seat;              /* next seat to draw, -1 when the draw is done */
    bool drew[PE_DRAW_MAX_SEATS]; /* drew or stood pat on this draw step */

    int64_t unit;      /* the bet size of the current betting round */
    int64_t bet;       /* highest amount a seat must match in this round */
    int64_t increment; /* the opening bet or the last raise; 0 before */
    int raises;        /* raises after the opening bet */

    int64_t stack[PE_DRAW_MAX_SEATS];   /* chips left; 0 is all-in */
    int64_t put_in[PE_DRAW_MAX_SEATS];  /* chips this seat put in, all rounds */

    int64_t committed[PE_DRAW_MAX_SEATS]; /* this round only */
    bool acted[PE_DRAW_MAX_SEATS];        /* acted since the last bet or raise */
    int to_act;                           /* -1 once the round is closed */

    int64_t pot; /* every amount that went in, from all the rounds */
} pe_draw_hand_t;

/* Start a hand at the deal. Fails on a NULL hand, an unknown variant, invalid
 * rules, a seat count outside 2..PE_DRAW_MAX_SEATS, and a negative stack. The
 * button wraps. `stacks` holds one stack per seat, and NULL gives every seat
 * PE_DRAW_STACK_UNLIMITED, which is the hand without chips. */
bool PeDraw_HandInit(pe_draw_hand_t *hand,
                     pe_draw_variant_t variant,
                     int seats,
                     int button,
                     const pe_draw_betting_rules_t *rules,
                     const int64_t *stacks);

/* The seat that takes the next dealt card, or -1 when the deal is done. */
int PeDraw_HandDealSeat(const pe_draw_hand_t *hand);

/* Deal one card to PeDraw_HandDealSeat. Refuses a card outside the deck, a
 * card a seat already holds, and a call outside the deal. The last card of the
 * deal opens the first betting round. */
bool PeDraw_HandDeal(pe_draw_hand_t *hand, int card);

/* Live seats, folded seats left out. */
int PeDraw_LiveSeats(const pe_draw_hand_t *hand);

/* The seat that must act now, or -1 when the betting round is closed. */
int PeDraw_HandToAct(const pe_draw_hand_t *hand);
bool PeDraw_HandRoundClosed(const pe_draw_hand_t *hand);

/* What the seat to act must add to call. A seat ahead of the bet owes 0, and a
 * seat never owes more than its stack. */
int64_t PeDraw_HandOwed(const pe_draw_hand_t *hand);

/* Take a betting action for the seat to act. Each returns false, and changes
 * nothing, when the action does not fit:
 *   - check needs nothing owed, so the big blind may check when everybody
 *     called;
 *   - call needs something owed, and puts the whole stack in when that is
 *     less, which leaves the seat all-in;
 *   - bet needs a round with no bet yet, so it is never the first action of
 *     bet1, where the big blind already is the bet, and a stack of at least
 *     one unit, because a bet is always a full bet;
 *   - raise needs a bet or a raise in the round, room under the cap, and the
 *     chips for the call and the unit, because a raise is a full raise;
 *   - fold is always allowed. */
bool PeDraw_HandCheck(pe_draw_hand_t *hand);
bool PeDraw_HandCall(pe_draw_hand_t *hand);
bool PeDraw_HandBet(pe_draw_hand_t *hand);
bool PeDraw_HandRaise(pe_draw_hand_t *hand);
bool PeDraw_HandFold(pe_draw_hand_t *hand);

/* The seat that must draw now, or -1 when the draw round is done. */
int PeDraw_HandDrawSeat(const pe_draw_hand_t *hand);

/* The discard of the seat to draw that still waits for a replacement. */
mask_t PeDraw_HandPendingDiscard(const pe_draw_hand_t *hand);

/* The number of cards a seat replaced on the current draw round. This count
 * is public: a solver reads it to know how many cards the other seats took.
 * It goes back to zero at the start of each draw round, so during the betting
 * round that follows a draw it still holds that draw round's counts. A seat
 * that stood pat has 0.
 *
 * The result is -1 when the count means nothing: for an unknown seat, during
 * the deal and the first betting round, before the first draw round starts,
 * and during a draw round for a seat that has not drawn yet. */
int PeDraw_HandRoundDraws(const pe_draw_hand_t *hand, int seat);

/* Throw `discard` away for the seat to draw. An empty mask is a stand pat, and
 * moves on to the next seat at once. A non-empty mask waits for
 * PeDraw_HandReplace. Refuses a card the seat does not hold. */
bool PeDraw_HandDiscard(pe_draw_hand_t *hand, mask_t discard);

/* Give the seat to draw its replacements. The count must equal the discard
 * count, and no card may be one a seat already holds. A card thrown away can
 * come back. Then the draw moves on to the next live seat. */
bool PeDraw_HandReplace(pe_draw_hand_t *hand, mask_t replacement);

/* Move to the next step. The last dealt card opens bet1 by itself, so this
 * call does nothing during the deal. A betting round needs to be closed, and a
 * draw round needs every live seat to have drawn or stood pat. When one live
 * seat is left, a closed betting round moves the hand to the showdown. */
bool PeDraw_HandAdvance(pe_draw_hand_t *hand);

/* Pay the pot out at the showdown. `places` gives the place of each seat, by
 * seat number: 1 for the best hand, and two seats with the same place split
 * what they win. A folded seat is out, whatever place it has.
 *
 * The pot is paid in layers. A seat wins from the others at most what it put
 * in, so a short all-in seat takes the main pot it covered and cannot reach
 * the side pot above it. Every layer goes to the live seats with the best place
 * that put in enough to reach it. Seats that tie share their layers. When a
 * layer does not divide, every chip left over goes to one seat: the first tied
 * seat left of the button, with the folded seats passed over. The chips of the
 * folded seats are dead money: they join the lowest layer, because
 * the seat with the highest total is always live. The winnings go back on the
 * stacks, a pile with no limit stays at the top of the stack, and the pot falls
 * to zero.
 *
 * Refuses a call outside the showdown, an empty pot, a NULL `places`, and a
 * live seat with a place below 1. */
bool PeDraw_HandShowdown(pe_draw_hand_t *hand, const int *places);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_DRAW_STREETS_H */
