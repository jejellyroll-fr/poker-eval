/*
 * Stud streets: the deal order, the bring-in and the per-street action order.
 *
 * Issue #534. This module holds the rules of the Stud high, Stud Hi/Lo and Razz streets.
 * It does not bet and it does not evaluate showdown: it says who brings in,
 * who acts first, and how many cards each street deals. A solver can use it to
 * walk the streets; the betting rules stay outside.
 *
 * Cards use the modern deck index: card = rank + 13 * suit, with ranks 0 (2)
 * to 12 (ace). Seats are 0-based and sit clockwise.
 */
#ifndef POKER_EVAL_STUD_STREETS_H
#define POKER_EVAL_STUD_STREETS_H

#include <stdbool.h>
#include <poker_eval/core/modern_cardmask.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_STUD_MAX_SEATS 8
#define PE_STUD_MAX_UP_CARDS 4  /* third street deals one, the seventh deals none */
#define PE_STUD_MAX_DOWN_CARDS 3

/* The street, in play order. SHOWDOWN deals nothing and has no action. */
typedef enum
{
    PE_STUD_STREET_THIRD = 0,
    PE_STUD_STREET_FOURTH,
    PE_STUD_STREET_FIFTH,
    PE_STUD_STREET_SIXTH,
    PE_STUD_STREET_SEVENTH,
    PE_STUD_STREET_SHOWDOWN,
    PE_STUD_STREET_COUNT
} pe_stud_street_t;

/* Which card brings in on third street, and which board decides the action
 * order from fourth street on: the highest card and board for Stud high, the
 * lowest card and the best A-5 low board for Razz. The deal order and the
 * action order are the same in all three games. Stud Hi/Lo follows Stud high
 * on every street; the split-pot showdown stays outside this module. */
typedef enum
{
    PE_STUD_GAME_HIGH = 0, /* Stud high: the highest board acts first */
    PE_STUD_GAME_RAZZ,     /* Razz: the best A-5 low board acts first */
    PE_STUD_GAME_HILO      /* Stud Hi/Lo: same streets as Stud high */
} pe_stud_game_t;

typedef struct
{
    int seats;
    pe_stud_game_t game;
    int dealer; /* ties go to the first live seat clockwise from here */
    pe_stud_street_t street;

    int up[PE_STUD_MAX_SEATS][PE_STUD_MAX_UP_CARDS];
    int down[PE_STUD_MAX_SEATS][PE_STUD_MAX_DOWN_CARDS];
    int n_up[PE_STUD_MAX_SEATS];
    int n_down[PE_STUD_MAX_SEATS];
    bool folded[PE_STUD_MAX_SEATS];

    mask_t dealt; /* every card of the hand, to refuse a duplicate */
} pe_stud_street_state_t;

/* Street shape. Dealt is hidden + visible. SHOWDOWN deals nothing. */
const char *PeStud_StreetName(pe_stud_street_t street);
int PeStud_StreetDealt(pe_stud_street_t street);
int PeStud_StreetHidden(pe_stud_street_t street);
int PeStud_StreetVisible(pe_stud_street_t street);

/* Reset the state, then deal. Both refuse a folded seat, a card outside the
 * deck and a card the hand already holds. */
void PeStud_StateInit(pe_stud_street_state_t *state, int seats,
                      pe_stud_game_t game, int dealer);
bool PeStud_DealUp(pe_stud_street_state_t *state, int seat, int card);
bool PeStud_DealDown(pe_stud_street_state_t *state, int seat, int card);
bool PeStud_Fold(pe_stud_street_state_t *state, int seat);

/* True when every live seat holds the cards the current street deals. */
bool PeStud_StreetComplete(const pe_stud_street_state_t *state);

/* Move to the next street. Fails, and changes nothing, when the current street
 * is not complete. The seventh street moves the hand to SHOWDOWN. */
bool PeStud_AdvanceStreet(pe_stud_street_state_t *state);

/* Third street only: the live seat that brings in. Stud high brings in the
 * lowest up card and Razz the highest, because Razz is an ace-low game; the ace
 * counts low in both. A tie goes to the suit: the lower suit brings in on Stud
 * high, clubs then diamonds then hearts then spades, and the higher suit on
 * Razz, spades first. */
int PeStud_BringInSeat(const pe_stud_street_state_t *state);

/* Third street: the first live seat clockwise after the bring-in. Later
 * streets: the best board, with a tie to the first live seat clockwise from
 * the dealer. SHOWDOWN, or fewer than two live seats, gives -1. */
int PeStud_FirstToAct(const pe_stud_street_state_t *state);

/* First live seat clockwise after seat, or -1 when no other seat is live. */
int PeStud_NextSeat(const pe_stud_street_state_t *state, int seat);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_STUD_STREETS_H */
