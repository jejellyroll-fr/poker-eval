/*
 * Stud betting: the fixed-limit rules of the Stud high and Razz streets.
 *
 * Issue #534. This module holds the money rules that go with the street
 * machine in stud_streets.h. It says what a bet costs and when a round may
 * raise no more. The rule helpers do not move chips; the betting round driver
 * below tracks the chips, the stacks and the all-ins of one street.
 *
 * The rules used here, once, so that the callers do not repeat them:
 *
 *   - Every seat posts the ante before the third street action. The ante is
 *     dead money: it is not part of the amount a seat must match.
 *   - On third street the seat that brings in posts the bring-in: the lowest
 *     up card on Stud high and the highest on Razz, ace low in both.
 *     Any seat may complete it to the small bet. A completion is not a raise:
 *     it uses no raise of the cap, and the cap still allows its full number of
 *     raises after it.
 *   - Third and fourth street use the small bet. Fifth, sixth and seventh use
 *     the big bet, normally twice the small bet.
 *   - On fourth street only, a live seat that shows a pair in its two up cards
 *     lets any player bet or raise the small or the big amount. Once the big
 *     amount is used, the rest of the round uses the big amount.
 *   - A round holds one bet and at most `raise_cap` raises. The default cap is
 *     3 raises.
 *
 * Amounts are integers with the same unit as the money the caller uses.
 */
#ifndef POKER_EVAL_STUD_BETTING_H
#define POKER_EVAL_STUD_BETTING_H

#include <stdbool.h>
#include <stdint.h>
#include <poker_eval/engine/stud_streets.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_STUD_DEFAULT_SMALL_BET 10
#define PE_STUD_DEFAULT_BIG_BET 20
#define PE_STUD_DEFAULT_ANTE 2
#define PE_STUD_DEFAULT_BRING_IN 3
#define PE_STUD_DEFAULT_RAISE_CAP 3
#define PE_STUD_STACK_UNLIMITED INT64_MAX /* a seat with no chip limit */

typedef struct
{
    int64_t small_bet;
    int64_t big_bet;
    int64_t ante;     /* posted by every seat before the third street action */
    int64_t bring_in; /* the forced first amount of third street */
    int raise_cap;    /* raises after the opening bet; 3 means four bets */
} pe_stud_betting_rules_t;

/* $10/$20 with a $2 ante, a $3 bring-in and the usual three-raise cap. */
pe_stud_betting_rules_t PeStud_DefaultBettingRules(void);

/* True when the small bet is positive, the big bet is at least the small bet,
 * the ante is zero or more, the bring-in is positive and below the small bet,
 * and the raise cap is zero or more. */
bool PeStud_BettingRulesValid(const pe_stud_betting_rules_t *rules);

/* The base unit of the street: small on third and fourth, big on fifth to
 * seventh. SHOWDOWN, NULL and invalid rules give 0. */
int64_t PeStud_StreetBet(const pe_stud_street_state_t *state,
                         const pe_stud_betting_rules_t *rules);

/* Fourth street only: true when a live seat shows two up cards of one rank.
 * A hidden pair, or a pair held by a folded seat, does not count. */
bool PeStud_OpenPair(const pe_stud_street_state_t *state);

/* The amounts a bet or a raise may use on the current street, small bet first.
 * Normally one amount; two on fourth street with an open pair. `out` must hold
 * two entries. Returns the count, or 0 when the street has no betting. */
int PeStud_AllowedBets(const pe_stud_street_state_t *state,
                       const pe_stud_betting_rules_t *rules, int64_t out[2]);

/* One betting round. Init copies the rules, so the rest of the round uses the
 * rules it started with and cannot be changed from outside. */
typedef struct
{
    int64_t small_bet;
    int64_t big_bet;
    int64_t bring_in;  /* the rule on third street, 0 on the other streets */
    int64_t unit;      /* the street's own amount: the small or the big bet */
    int64_t bet;       /* highest total a seat must match on this street */
    int64_t increment; /* size of the opening bet or of the last raise; 0 before */
    int raise_cap;
    int raises;        /* raises after the opening bet; a completion is not one */
    bool big_option;   /* the big amount is still available in this round */
} pe_stud_bet_round_t;

/* Start a round for the street the state is on. Fails for SHOWDOWN and for
 * invalid rules; `round` is zeroed on failure. */
bool PeStud_BetRoundInit(pe_stud_bet_round_t *round,
                         const pe_stud_street_state_t *state,
                         const pe_stud_betting_rules_t *rules);

/* Post the bring-in, so that every seat now owes `bring_in`. The round cannot
 * raise yet: a raise must follow a completion. Fails on a street without a
 * bring-in, and when the round already holds money. */
bool PeStud_BetRoundPostBringIn(pe_stud_bet_round_t *round);

/* Complete the bring-in to the unit of the street. A completion does not use a
 * raise of the cap, so `raises` does not change and the cap offers its full
 * number of raises afterwards. Fails when the bring-in is not the only money in
 * the round. */
bool PeStud_BetRoundComplete(pe_stud_bet_round_t *round);

/* Open the betting with `amount`, one of PeStud_AllowedBets. Fails when the
 * round is already open, and on third street, which opens at the bring-in and
 * never with a bet. */
bool PeStud_BetRoundOpen(pe_stud_bet_round_t *round, int64_t amount);

/* Raise by `increment`: the increment in play, or the big amount from
 * PeStud_AllowedBets while the open pair still allows it. Fails when the round
 * holds no bet or no completion yet, and when the raise cap is reached. */
bool PeStud_BetRoundRaise(pe_stud_bet_round_t *round, int64_t increment);

/* What a seat that already put `committed` into the street must add to call.
 * A seat ahead of the bet adds nothing, so the result is never negative. */
int64_t PeStud_BetRoundCall(const pe_stud_bet_round_t *round, int64_t committed);

/* True while another raise is allowed: a bet or a completion is in and the cap
 * is not reached. */
bool PeStud_BetRoundCanRaise(const pe_stud_bet_round_t *round);

/* ------------------------------------------------------------------------- */
/* The betting round driver                                                  */
/* ------------------------------------------------------------------------- */

/*
 * The round type prices one round. The driver also moves the action: it says
 * whose turn it is, takes the action, and closes the round as soon as every
 * live seat with chips left has acted and matched the highest bet. One live
 * seat with chips left closes it.
 *
 * The driver plays a stack per seat. A seat with no chips left is all-in: it
 * stays live for the showdown, but it never acts again. A seat owes no more
 * than it holds. A call puts the rest of the stack in when that is less than
 * the amount owed, and leaves the seat all-in. A bet, a completion and a raise
 * are full bets: a short seat can only check, call or fold. The ante is dead
 * money: it leaves the stack, it enters `put_in` and `pot`, and it is never
 * part of `committed`, which holds only the money a seat must match this
 * street. */
typedef struct
{
    pe_stud_bet_round_t round;
    int seats;
    int64_t ante;                         /* posted by every seat; never called */
    int64_t committed[PE_STUD_MAX_SEATS]; /* street money: bring-in and calls */
    bool live[PE_STUD_MAX_SEATS];
    bool acted[PE_STUD_MAX_SEATS]; /* acted since the last bet or raise */
    int to_act;                    /* -1 once the round is closed */

    int64_t stack[PE_STUD_MAX_SEATS];  /* chips left; 0 is all-in */
    int64_t put_in[PE_STUD_MAX_SEATS]; /* chips paid this round, ante included */
    int64_t pot;                       /* ante plus every chip paid this round */
} pe_stud_bet_driver_t;

/* Start a round at the street the state is on. `PeStud_FirstToAct` says who
 * acts first; an all-in seat is skipped. Fails for SHOWDOWN, for invalid
 * rules, for fewer than two live seats, and for third street, which starts at
 * the bring-in. When fewer than two live seats have chips left, the round
 * starts closed (`ToAct` returns -1) and this call still returns true. */
bool PeStud_BetDriverInit(pe_stud_bet_driver_t *driver,
                          const pe_stud_street_state_t *state,
                          const pe_stud_betting_rules_t *rules);

/* Same as PeStud_BetDriverInit with one stack per seat. A NULL list gives
 * every seat PE_STUD_STACK_UNLIMITED, the round without chips. A negative
 * stack is refused. */
bool PeStud_BetDriverInitStacks(pe_stud_bet_driver_t *driver,
                                const pe_stud_street_state_t *state,
                                const pe_stud_betting_rules_t *rules,
                                const int64_t *stacks);

/* Start the third street round: every live seat posts the ante, the bring-in
 * seat posts the bring-in, and the action starts on that seat. `ante` and
 * `committed` then say what each seat put in; the ante is dead money and is
 * never part of `committed`. A short stack posts what it holds and goes
 * all-in; a short bring-in does not lower `round.bet`, as a short blind does
 * not lower the opening bet in a draw game. Third street only, with the same
 * refusals as PeStud_BetDriverInit. */
bool PeStud_BetDriverInitThirdStreet(pe_stud_bet_driver_t *driver,
                                     const pe_stud_street_state_t *state,
                                     const pe_stud_betting_rules_t *rules);

/* Same as PeStud_BetDriverInitThirdStreet with one stack per seat. */
bool PeStud_BetDriverInitThirdStreetStacks(pe_stud_bet_driver_t *driver,
                                           const pe_stud_street_state_t *state,
                                           const pe_stud_betting_rules_t *rules,
                                           const int64_t *stacks);

/* The seat that must act now, or -1 when the round is closed. */
int PeStud_BetDriverToAct(const pe_stud_bet_driver_t *driver);
bool PeStud_BetDriverClosed(const pe_stud_bet_driver_t *driver);

/* What the seat that must act owes to call, never more than its stack, or 0
 * when the round is closed. */
int64_t PeStud_BetDriverOwed(const pe_stud_bet_driver_t *driver);

/* Take an action for the seat that must act. Each returns false, and changes
 * nothing, when the action does not fit:
 *   - check needs nothing owed;
 *   - call needs something owed, and puts the whole stack in when that is less,
 *     which leaves the seat all-in;
 *   - bet needs the round still unopened, an allowed size and the chips for a
 *     full bet;
 *   - complete needs a bring-in that is still the only money in the round and
 *     the chips for a full completion;
 *   - raise follows PeStud_BetRoundRaise, so the cap still applies, and needs
 *     the chips for the call plus the full increment;
 *   - fold is always allowed. */
bool PeStud_BetDriverCheck(pe_stud_bet_driver_t *driver);
bool PeStud_BetDriverCall(pe_stud_bet_driver_t *driver);
bool PeStud_BetDriverBet(pe_stud_bet_driver_t *driver, int64_t amount);
bool PeStud_BetDriverComplete(pe_stud_bet_driver_t *driver);
bool PeStud_BetDriverRaise(pe_stud_bet_driver_t *driver, int64_t increment);
bool PeStud_BetDriverFold(pe_stud_bet_driver_t *driver);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_STUD_BETTING_H */
