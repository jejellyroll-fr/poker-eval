/*
 * Stud betting: the fixed-limit rules of the Stud high and Razz streets.
 *
 * Issue #534. This module holds the money rules that go with the street
 * machine in stud_streets.h. It says what a bet costs and when a round may
 * raise no more. It does not move chips and it does not track stacks.
 *
 * The rules used here, once, so that the callers do not repeat them:
 *
 *   - Third and fourth street use the small bet. Fifth, sixth and seventh use
 *     the big bet. The big bet is normally twice the small bet.
 *   - On fourth street, if any live seat shows a pair in its two up cards, any
 *     player may bet or raise the small or the big amount. As soon as one
 *     amount of the big bet is used in the round, every later bet and raise in
 *     that round uses the big bet.
 *   - Third street has one up card per seat, so no pair can show there. The
 *     option belongs to fourth street only.
 *   - A betting round is capped at one bet plus `raise_cap` raises. The
 *     default cap is 3 raises, which makes four bets of the unit. A completion
 *     of the bring-in is not a raise; this module does not model the bring-in.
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
#define PE_STUD_DEFAULT_RAISE_CAP 3

typedef struct
{
    int64_t small_bet;
    int64_t big_bet;
    int raise_cap; /* raises after the opening bet; 3 means four bets */
} pe_stud_betting_rules_t;

/* $10/$20 with the usual three-raise cap. */
pe_stud_betting_rules_t PeStud_DefaultBettingRules(void);

/* True when the small bet is positive, the big bet is at least the small bet,
 * and the raise cap is zero or more. */
bool PeStud_BettingRulesValid(const pe_stud_betting_rules_t *rules);

/* The base unit of the street: small on third and fourth, big on fifth to
 * seventh. SHOWDOWN and an unknown street give 0. */
int64_t PeStud_StreetBet(const pe_stud_street_state_t *state,
                         const pe_stud_betting_rules_t *rules);

/* Fourth street only: true when a live seat shows two up cards of one rank.
 * A pair that is hidden, or held by a folded seat, does not count. */
bool PeStud_OpenPair(const pe_stud_street_state_t *state);

/* The amounts a bet or a raise may use on the current street, small bet first.
 * Normally one amount; two on fourth street with an open pair. `out` must hold
 * two entries. Returns the count, or 0 for SHOWDOWN or invalid rules. */
int PeStud_AllowedBets(const pe_stud_street_state_t *state,
                       const pe_stud_betting_rules_t *rules, int64_t out[2]);

/* One betting round on one street. */
typedef struct
{
    pe_stud_street_t street;
    int64_t small_bet;
    int64_t big_bet;
    int64_t bet;       /* highest total a seat must match on this street */
    int64_t increment; /* size of the opening bet or of the last raise */
    int raises;        /* raises after the opening bet */
    bool opened;
    bool big_option; /* the big amount is still available in this round */
} pe_stud_bet_round_t;

/* Start a round for the street the state is on. Fails for SHOWDOWN, for
 * invalid rules and for a NULL argument; `round` is zeroed on failure. */
bool PeStud_BetRoundInit(pe_stud_bet_round_t *round,
                         const pe_stud_street_state_t *state,
                         const pe_stud_betting_rules_t *rules);

/* Open the betting with `amount`, which must be one of PeStud_AllowedBets.
 * Fails when the round is already open. */
bool PeStud_BetRoundOpen(pe_stud_bet_round_t *round, int64_t amount);

/* Raise by `increment`: the small or the big amount from PeStud_AllowedBets, or
 * the increment already in play. Fails when the round is not open, when the
 * raise cap is reached, and when `increment` is not an allowed size. */
bool PeStud_BetRoundRaise(pe_stud_bet_round_t *round,
                          const pe_stud_betting_rules_t *rules, int64_t increment);

/* What a seat that already put `committed` into the street must add to call.
 * A seat ahead of the bet adds nothing, so the result is never negative. */
int64_t PeStud_BetRoundCall(const pe_stud_bet_round_t *round, int64_t committed);

/* True while another raise is allowed: the round is open and the cap is not
 * reached. */
bool PeStud_BetRoundCanRaise(const pe_stud_bet_round_t *round,
                             const pe_stud_betting_rules_t *rules);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_STUD_BETTING_H */
