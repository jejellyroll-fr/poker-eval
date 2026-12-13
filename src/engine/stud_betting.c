/*
 * Stud betting: fixed-limit small and big bets, the open-pair big bet, the
 * raise cap, the ante and the bring-in. Issue #534.
 *
 * The rules are written once, in stud_betting.h. This file only applies them.
 */
#include <poker_eval/engine/stud_betting.h>

#include <string.h>

pe_stud_betting_rules_t PeStud_DefaultBettingRules(void)
{
    pe_stud_betting_rules_t rules;

    rules.small_bet = PE_STUD_DEFAULT_SMALL_BET;
    rules.big_bet = PE_STUD_DEFAULT_BIG_BET;
    rules.ante = PE_STUD_DEFAULT_ANTE;
    rules.bring_in = PE_STUD_DEFAULT_BRING_IN;
    rules.raise_cap = PE_STUD_DEFAULT_RAISE_CAP;
    return rules;
}

bool PeStud_BettingRulesValid(const pe_stud_betting_rules_t *rules)
{
    if (rules == NULL) return false;
    if (rules->small_bet <= 0) return false;
    if (rules->big_bet < rules->small_bet) return false;
    if (rules->ante < 0) return false;
    /* A bring-in at or above the small bet would already be a full bet. */
    if (rules->bring_in <= 0 || rules->bring_in >= rules->small_bet) return false;
    if (rules->raise_cap < 0) return false;
    return true;
}

int64_t PeStud_StreetBet(const pe_stud_street_state_t *state,
                         const pe_stud_betting_rules_t *rules)
{
    if (state == NULL || !PeStud_BettingRulesValid(rules)) return 0;
    switch (state->street)
    {
    case PE_STUD_STREET_THIRD:
    case PE_STUD_STREET_FOURTH: return rules->small_bet;
    case PE_STUD_STREET_FIFTH:
    case PE_STUD_STREET_SIXTH:
    case PE_STUD_STREET_SEVENTH: return rules->big_bet;
    case PE_STUD_STREET_SHOWDOWN:
    case PE_STUD_STREET_COUNT:
    default: return 0;
    }
}

bool PeStud_OpenPair(const pe_stud_street_state_t *state)
{
    int seat;

    if (state == NULL) return false;
    /* The option is a fourth-street rule. Third street shows one card per seat,
     * and from fifth street on the big bet is the only size anyway. */
    if (state->street != PE_STUD_STREET_FOURTH) return false;

    for (seat = 0; seat < state->seats; seat++)
    {
        if (state->folded[seat] || state->n_up[seat] != 2) continue;
        if (MODERN_GET_RANK(state->up[seat][0]) == MODERN_GET_RANK(state->up[seat][1]))
            return true;
    }
    return false;
}

int PeStud_AllowedBets(const pe_stud_street_state_t *state,
                       const pe_stud_betting_rules_t *rules, int64_t out[2])
{
    int64_t unit = PeStud_StreetBet(state, rules);

    if (out == NULL || unit <= 0) return 0;
    out[0] = unit;
    out[1] = unit;
    if (!PeStud_OpenPair(state)) return 1;

    out[0] = rules->small_bet;
    out[1] = rules->big_bet;
    return (rules->big_bet > rules->small_bet) ? 2 : 1;
}

bool PeStud_BetRoundInit(pe_stud_bet_round_t *round,
                         const pe_stud_street_state_t *state,
                         const pe_stud_betting_rules_t *rules)
{
    if (round == NULL) return false;
    memset(round, 0, sizeof *round);
    if (!PeStud_BettingRulesValid(rules)) return false;
    if (PeStud_StreetBet(state, rules) <= 0) return false;

    round->small_bet = rules->small_bet;
    round->big_bet = rules->big_bet;
    round->unit = PeStud_StreetBet(state, rules);
    round->raise_cap = rules->raise_cap;
    round->big_option = PeStud_OpenPair(state) && rules->big_bet > rules->small_bet;
    /* The bring-in belongs to third street; the other streets start with no
     * money in the round. */
    round->bring_in = (state->street == PE_STUD_STREET_THIRD) ? rules->bring_in : 0;
    return true;
}

int64_t PeStud_BetRoundCall(const pe_stud_bet_round_t *round, int64_t committed)
{
    int64_t need;

    if (round == NULL || round->bet <= 0) return 0;
    need = round->bet - committed;
    return (need > 0) ? need : 0;
}

bool PeStud_BetRoundCanRaise(const pe_stud_bet_round_t *round)
{
    return round != NULL && round->increment > 0 && round->raises < round->raise_cap;
}

bool PeStud_BetRoundPostBringIn(pe_stud_bet_round_t *round)
{
    if (round == NULL || round->bet > 0) return false;
    if (round->bring_in <= 0 || round->bring_in >= round->unit) return false;

    round->bet = round->bring_in;
    /* A bring-in is not a bet: no raise is allowed until a completion. */
    round->increment = 0;
    return true;
}

bool PeStud_BetRoundComplete(pe_stud_bet_round_t *round)
{
    if (round == NULL || round->increment > 0) return false;
    if (round->bring_in <= 0 || round->bet != round->bring_in) return false;

    round->bet = round->unit;
    /* The completion pays up to the street's unit; later raises add that unit
     * again. `raises` does not change: a completion is not a raise. */
    round->increment = round->unit;
    return true;
}

bool PeStud_BetRoundOpen(pe_stud_bet_round_t *round, int64_t amount)
{
    if (round == NULL || round->bet > 0) return false;
    /* The opening amount is the street's own amount, or the big amount when
     * the open pair offers it. */
    if (amount != round->unit && !(round->big_option && amount == round->big_bet))
        return false;

    round->bet = amount;
    round->increment = amount;
    /* Once the big amount is on the table, the round grows by that amount. */
    if (amount == round->big_bet) round->big_option = false;
    return true;
}

bool PeStud_BetRoundRaise(pe_stud_bet_round_t *round, int64_t increment)
{
    if (!PeStud_BetRoundCanRaise(round)) return false;
    if (increment != round->increment)
    {
        /* The open pair lets a small round become a big one, once. */
        if (!round->big_option || increment != round->big_bet ||
            round->increment >= round->big_bet)
            return false;
    }

    round->bet += increment;
    round->increment = increment;
    round->raises++;
    if (increment == round->big_bet) round->big_option = false;
    return true;
}

/* ------------------------------------------------------------------------- */
/* The forced money of third street                                          */
/* ------------------------------------------------------------------------- */

bool PeStud_PostAntesAndBringIn(pe_stud_third_street_open_t *open,
                                const pe_stud_street_state_t *state,
                                const pe_stud_betting_rules_t *rules)
{
    int bring_in;

    if (open == NULL) return false;
    memset(open, 0, sizeof *open);
    open->bring_in_seat = -1;
    if (!PeStud_BettingRulesValid(rules)) return false;
    if (state == NULL || state->street != PE_STUD_STREET_THIRD) return false;
    if (state->seats <= 0 || state->seats > PE_STUD_MAX_SEATS) return false;

    bring_in = PeStud_BringInSeat(state);
    if (bring_in < 0) return false;

    open->ante = rules->ante;
    open->bring_in = rules->bring_in;
    open->bring_in_seat = bring_in;
    open->committed[bring_in] = rules->bring_in;
    return true;
}

/* ------------------------------------------------------------------------- */
/* The betting round driver                                                  */
/* ------------------------------------------------------------------------- */

static int driver_next_live(const pe_stud_bet_driver_t *driver, int seat)
{
    int step;

    for (step = 1; step < driver->seats; step++)
    {
        int next = (seat + step) % driver->seats;

        if (driver->live[next]) return next;
    }
    return -1;
}

/* Closed when every live seat has acted and put in the same amount. One live
 * seat needs no extra rule: a fold is the only way to lose a live seat, and a
 * fold that leaves one seat leaves a seat that has already acted and matched.
 * A short round that could still owe money is closed by driver_next_live,
 * which finds no seat and returns -1. */
static bool driver_round_closed(const pe_stud_bet_driver_t *driver)
{
    int seat;

    for (seat = 0; seat < driver->seats; seat++)
    {
        if (!driver->live[seat]) continue;
        if (!driver->acted[seat]) return false;
        if (driver->committed[seat] != driver->round.bet) return false;
    }
    return true;
}

static void driver_end_action(pe_stud_bet_driver_t *driver)
{
    int seat = driver->to_act;

    driver->acted[seat] = true;
    if (driver_round_closed(driver))
        driver->to_act = -1;
    else
        driver->to_act = driver_next_live(driver, seat);
}

/* A bet or a raise makes every other live seat answer it again. */
static void driver_clear_acted(pe_stud_bet_driver_t *driver)
{
    int seat;

    for (seat = 0; seat < driver->seats; seat++) driver->acted[seat] = false;
}

/* The part every round start shares: copy the rules and the live seats, and
 * leave the action unset. */
static bool driver_start(pe_stud_bet_driver_t *driver,
                         const pe_stud_street_state_t *state,
                         const pe_stud_betting_rules_t *rules)
{
    int seat, live = 0;

    if (driver == NULL) return false;
    memset(driver, 0, sizeof *driver);
    driver->to_act = -1;
    if (state == NULL || state->seats <= 0 || state->seats > PE_STUD_MAX_SEATS)
        return false;
    if (!PeStud_BetRoundInit(&driver->round, state, rules)) return false;

    driver->seats = state->seats;
    for (seat = 0; seat < state->seats; seat++)
    {
        driver->live[seat] = !state->folded[seat];
        if (driver->live[seat]) live++;
    }
    return live >= 2;
}

bool PeStud_BetDriverInit(pe_stud_bet_driver_t *driver,
                          const pe_stud_street_state_t *state,
                          const pe_stud_betting_rules_t *rules)
{
    if (!driver_start(driver, state, rules)) return false;

    driver->to_act = PeStud_FirstToAct(state);
    return driver->to_act >= 0;
}

bool PeStud_BetDriverInitThirdStreet(pe_stud_bet_driver_t *driver,
                                     const pe_stud_street_state_t *state,
                                     const pe_stud_betting_rules_t *rules)
{
    pe_stud_third_street_open_t open;
    int seat;

    /* The forced money is worked out first, so a refused hand leaves the driver
     * untouched. */
    if (!PeStud_PostAntesAndBringIn(&open, state, rules)) return false;
    if (!driver_start(driver, state, rules)) return false;
    if (!PeStud_BetRoundPostBringIn(&driver->round)) return false;

    driver->ante = open.ante;
    for (seat = 0; seat < driver->seats; seat++)
        driver->committed[seat] = open.committed[seat];
    driver->to_act = open.bring_in_seat;
    return true;
}

int PeStud_BetDriverToAct(const pe_stud_bet_driver_t *driver)
{
    return (driver == NULL) ? -1 : driver->to_act;
}

bool PeStud_BetDriverClosed(const pe_stud_bet_driver_t *driver)
{
    return driver == NULL || driver->to_act < 0;
}

bool PeStud_BetDriverCheck(pe_stud_bet_driver_t *driver)
{
    if (driver == NULL || driver->to_act < 0) return false;
    if (driver->committed[driver->to_act] != driver->round.bet) return false;
    driver_end_action(driver);
    return true;
}

bool PeStud_BetDriverCall(pe_stud_bet_driver_t *driver)
{
    int64_t need;

    if (driver == NULL || driver->to_act < 0) return false;
    need = PeStud_BetRoundCall(&driver->round, driver->committed[driver->to_act]);
    if (need <= 0) return false;
    driver->committed[driver->to_act] += need;
    driver_end_action(driver);
    return true;
}

bool PeStud_BetDriverBet(pe_stud_bet_driver_t *driver, int64_t amount)
{
    if (driver == NULL || driver->to_act < 0) return false;
    if (!PeStud_BetRoundOpen(&driver->round, amount)) return false;
    driver->committed[driver->to_act] = amount;
    driver_clear_acted(driver);
    driver_end_action(driver);
    return true;
}

bool PeStud_BetDriverComplete(pe_stud_bet_driver_t *driver)
{
    if (driver == NULL || driver->to_act < 0) return false;
    if (!PeStud_BetRoundComplete(&driver->round)) return false;
    driver->committed[driver->to_act] = driver->round.bet;
    driver_clear_acted(driver);
    driver_end_action(driver);
    return true;
}

bool PeStud_BetDriverRaise(pe_stud_bet_driver_t *driver, int64_t increment)
{
    if (driver == NULL || driver->to_act < 0) return false;
    if (!PeStud_BetRoundRaise(&driver->round, increment)) return false;
    driver->committed[driver->to_act] = driver->round.bet;
    driver_clear_acted(driver);
    driver_end_action(driver);
    return true;
}

bool PeStud_BetDriverFold(pe_stud_bet_driver_t *driver)
{
    if (driver == NULL || driver->to_act < 0) return false;
    driver->live[driver->to_act] = false;
    driver_end_action(driver);
    return true;
}
