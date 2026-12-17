/*
 * Stud betting: fixed-limit small and big bets, the open-pair big bet, the
 * raise cap, the ante and the bring-in. Issue #534.
 *
 * The rules are written once, in stud_betting.h. This file only applies them.
 */
#include <poker_eval/engine/stud_betting.h>

#include <assert.h>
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
    /* Third street opens at the bring-in, never with a bet. */
    if (round->bring_in > 0) return false;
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
/* The betting round driver                                                  */
/* ------------------------------------------------------------------------- */

static bool driver_all_in(const pe_stud_bet_driver_t *driver, int seat)
{
    return driver->stack[seat] <= 0;
}

static int driver_live_with_chips(const pe_stud_bet_driver_t *driver)
{
    int seat, live = 0;

    for (seat = 0; seat < driver->seats; seat++)
        if (driver->live[seat] && !driver_all_in(driver, seat)) live++;
    return live;
}

static int driver_next_live(const pe_stud_bet_driver_t *driver, int seat)
{
    int step;

    for (step = 1; step < driver->seats; step++)
    {
        int next = (seat + step) % driver->seats;

        if (driver->live[next] && !driver_all_in(driver, next)) return next;
    }
    return -1;
}

/* The first live seat with chips at or after `seat` clockwise, or -1. */
static int driver_actor_from(const pe_stud_bet_driver_t *driver, int seat)
{
    int step;

    for (step = 0; step < driver->seats; step++)
    {
        int next = (seat + step) % driver->seats;

        if (driver->live[next] && !driver_all_in(driver, next)) return next;
    }
    return -1;
}

/* Closed when fewer than two live seats remain, or every live seat with chips
 * left has put in the same amount and has acted when another seat with chips
 * can still answer. An all-in seat cannot act or match, so it is skipped. A
 * fold that leaves one live seat closes the round even if the folded seat put
 * in more, as with a bring-in that folds heads-up. */
static bool driver_round_closed(const pe_stud_bet_driver_t *driver)
{
    int seat, live = 0, contenders = 0;

    for (seat = 0; seat < driver->seats; seat++)
    {
        if (!driver->live[seat]) continue;
        live++;
        if (!driver_all_in(driver, seat)) contenders++;
    }
    if (live < 2) return true;

    for (seat = 0; seat < driver->seats; seat++)
    {
        if (!driver->live[seat]) continue;
        if (driver_all_in(driver, seat)) continue;
        if (driver->committed[seat] != driver->round.bet) return false;
        if (contenders >= 2 && !driver->acted[seat]) return false;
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

/* Take chips from a seat, up to its stack. Returns the amount taken. */
static int64_t take_chips(pe_stud_bet_driver_t *driver, int seat, int64_t amount)
{
    int64_t paid;

    if (amount <= 0) return 0;
    paid = (amount < driver->stack[seat]) ? amount : driver->stack[seat];
    if (paid <= 0) return 0;
    driver->stack[seat] -= paid;
    driver->put_in[seat] += paid;
    driver->pot += paid;
    return paid;
}

/* Pay a street amount: chips also enter committed. */
static void pay(pe_stud_bet_driver_t *driver, int seat, int64_t amount)
{
    driver->committed[seat] += take_chips(driver, seat, amount);
}

/* The part every round start shares: copy the rules and the live seats, set
 * the stacks, and leave the action unset. */
static bool driver_start(pe_stud_bet_driver_t *driver,
                         const pe_stud_street_state_t *state,
                         const pe_stud_betting_rules_t *rules,
                         const int64_t *stacks)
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
        int64_t stack = (stacks == NULL) ? PE_STUD_STACK_UNLIMITED : stacks[seat];

        if (stack < 0) return false;
        driver->stack[seat] = stack;
        driver->live[seat] = !state->folded[seat];
        if (driver->live[seat]) live++;
    }
    return live >= 2;
}

bool PeStud_BetDriverInitStacks(pe_stud_bet_driver_t *driver,
                                const pe_stud_street_state_t *state,
                                const pe_stud_betting_rules_t *rules,
                                const int64_t *stacks)
{
    int first;

    /* Third street owes the ante and the bring-in, so it has its own start. */
    if (state != NULL && state->street == PE_STUD_STREET_THIRD) return false;
    if (!driver_start(driver, state, rules, stacks)) return false;

    first = PeStud_FirstToAct(state);
    if (first < 0) return false;
    if (driver_live_with_chips(driver) >= 2)
        driver->to_act = driver_actor_from(driver, first);
    return true;
}

bool PeStud_BetDriverInit(pe_stud_bet_driver_t *driver,
                          const pe_stud_street_state_t *state,
                          const pe_stud_betting_rules_t *rules)
{
    return PeStud_BetDriverInitStacks(driver, state, rules, NULL);
}

bool PeStud_BetDriverInitThirdStreetStacks(pe_stud_bet_driver_t *driver,
                                           const pe_stud_street_state_t *state,
                                           const pe_stud_betting_rules_t *rules,
                                           const int64_t *stacks)
{
    int bring_in, seat;

    /* Work out the bring-in first, so a refused hand leaves the driver as it
     * was. Another street has no bring-in, and a hand with no up card has no
     * seat to bring in. */
    if (state == NULL || state->street != PE_STUD_STREET_THIRD) return false;
    bring_in = PeStud_BringInSeat(state);
    if (bring_in < 0) return false;
    if (!driver_start(driver, state, rules, stacks)) return false;
    if (!PeStud_BetRoundPostBringIn(&driver->round)) return false;

    driver->ante = rules->ante;
    /* The ante is dead money: it leaves the stack but never enters
     * committed. A short stack posts what it holds and goes all-in. */
    for (seat = 0; seat < driver->seats; seat++)
        if (driver->live[seat]) take_chips(driver, seat, driver->ante);
    pay(driver, bring_in, driver->round.bet);

    if (driver_round_closed(driver))
        driver->to_act = -1;
    else if (!driver_all_in(driver, bring_in))
        driver->to_act = bring_in;
    else
        driver->to_act = driver_next_live(driver, bring_in);
    return true;
}

bool PeStud_BetDriverInitThirdStreet(pe_stud_bet_driver_t *driver,
                                     const pe_stud_street_state_t *state,
                                     const pe_stud_betting_rules_t *rules)
{
    return PeStud_BetDriverInitThirdStreetStacks(driver, state, rules, NULL);
}

int PeStud_BetDriverToAct(const pe_stud_bet_driver_t *driver)
{
    return (driver == NULL) ? -1 : driver->to_act;
}

bool PeStud_BetDriverClosed(const pe_stud_bet_driver_t *driver)
{
    return driver == NULL || driver->to_act < 0;
}

int64_t PeStud_BetDriverOwed(const pe_stud_bet_driver_t *driver)
{
    int64_t need;

    if (driver == NULL || driver->to_act < 0) return 0;
    if (driver_all_in(driver, driver->to_act)) return 0;
    need = driver->round.bet - driver->committed[driver->to_act];
    if (need > driver->stack[driver->to_act]) need = driver->stack[driver->to_act];
    return (need > 0) ? need : 0;
}

bool PeStud_BetDriverCheck(pe_stud_bet_driver_t *driver)
{
    if (driver == NULL || driver->to_act < 0) return false;
    if (PeStud_BetDriverOwed(driver) != 0) return false;
    driver_end_action(driver);
    return true;
}

bool PeStud_BetDriverCall(pe_stud_bet_driver_t *driver)
{
    int64_t need;

    if (driver == NULL || driver->to_act < 0) return false;
    need = PeStud_BetDriverOwed(driver);
    if (need <= 0) return false;
    pay(driver, driver->to_act, need); /* the whole stack when it does not cover */
    driver_end_action(driver);
    return true;
}

bool PeStud_BetDriverBet(pe_stud_bet_driver_t *driver, int64_t amount)
{
    pe_stud_bet_round_t next;
    int64_t need;
    int seat;

    if (driver == NULL || driver->to_act < 0) return false;
    next = driver->round;
    if (!PeStud_BetRoundOpen(&next, amount)) return false;
    seat = driver->to_act;
    need = next.bet - driver->committed[seat];
    if (need > driver->stack[seat]) return false; /* a bet is a full bet */
    driver->round = next;
    pay(driver, seat, need);
    driver_clear_acted(driver);
    driver_end_action(driver);
    return true;
}

bool PeStud_BetDriverComplete(pe_stud_bet_driver_t *driver)
{
    pe_stud_bet_round_t next;
    int64_t need;
    int seat;

    if (driver == NULL || driver->to_act < 0) return false;
    next = driver->round;
    if (!PeStud_BetRoundComplete(&next)) return false;
    seat = driver->to_act;
    need = next.bet - driver->committed[seat];
    if (need > driver->stack[seat]) return false; /* a completion is a full bet */
    driver->round = next;
    pay(driver, seat, need);
    driver_clear_acted(driver);
    driver_end_action(driver);
    return true;
}

bool PeStud_BetDriverRaise(pe_stud_bet_driver_t *driver, int64_t increment)
{
    pe_stud_bet_round_t next;
    int64_t add;
    int seat;

    if (driver == NULL || driver->to_act < 0) return false;
    next = driver->round;
    if (!PeStud_BetRoundRaise(&next, increment)) return false;
    seat = driver->to_act;
    add = next.bet - driver->committed[seat];
    if (add > driver->stack[seat]) return false; /* a raise is a full raise */
    driver->round = next;
    pay(driver, seat, add);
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

/* ------------------------------------------------------------------------- */
/* The whole-hand driver                                                     */
/* ------------------------------------------------------------------------- */

/* Copy the active street round back into the hand totals. */
static void hand_sync(pe_stud_hand_t *hand)
{
    int seat;

    hand->pot = 0;
    for (seat = 0; seat < hand->state.seats; seat++)
    {
        hand->stack[seat] = hand->driver.stack[seat];
        hand->put_in[seat] = hand->put_in_before_round[seat] + hand->driver.put_in[seat];
        hand->pot += hand->put_in[seat];
    }
}

/* Start the betting round of the completed street. On third street the first
 * round posts the ante and the bring-in; the other streets start at
 * PeStud_FirstToAct. */
static bool hand_start_betting(pe_stud_hand_t *hand)
{
    int seat;
    bool ok;

    if (hand->state.street == PE_STUD_STREET_THIRD)
        ok = PeStud_BetDriverInitThirdStreetStacks(&hand->driver, &hand->state,
                                                   &hand->rules, hand->stack);
    else
        ok = PeStud_BetDriverInitStacks(&hand->driver, &hand->state,
                                        &hand->rules, hand->stack);
    if (!ok) return false;

    for (seat = 0; seat < hand->state.seats; seat++)
        hand->put_in_before_round[seat] = hand->put_in[seat];
    hand->round_active = true;
    hand_sync(hand);
    return true;
}

bool PeStud_HandInit(pe_stud_hand_t *hand, int seats, pe_stud_game_t game,
                     int dealer, const pe_stud_betting_rules_t *rules,
                     const int64_t *stacks)
{
    int seat;

    if (hand == NULL) return false;
    memset(hand, 0, sizeof *hand);
    if (game != PE_STUD_GAME_HIGH && game != PE_STUD_GAME_RAZZ &&
        game != PE_STUD_GAME_HILO)
        return false;
    if (!PeStud_BettingRulesValid(rules)) return false;
    if (seats < 2 || seats > PE_STUD_MAX_SEATS) return false;
    if (stacks != NULL)
        for (seat = 0; seat < seats; seat++)
            if (stacks[seat] < 0) return false;

    PeStud_StateInit(&hand->state, seats, game, dealer);
    hand->rules = *rules;
    hand->driver.to_act = -1;
    hand->driver.seats = seats;
    for (seat = 0; seat < seats; seat++)
        hand->stack[seat] = (stacks == NULL) ? PE_STUD_STACK_UNLIMITED : stacks[seat];
    return true;
}

static bool hand_deal_card(pe_stud_hand_t *hand, int seat, int card, bool up)
{
    if (hand == NULL || hand->round_active) return false;
    if (hand->state.street == PE_STUD_STREET_SHOWDOWN) return false;
    if (up)
    {
        if (!PeStud_DealUp(&hand->state, seat, card)) return false;
    }
    else if (!PeStud_DealDown(&hand->state, seat, card))
    {
        return false;
    }
    if (PeStud_StreetComplete(&hand->state)) return hand_start_betting(hand);
    return true;
}

bool PeStud_HandDealUp(pe_stud_hand_t *hand, int seat, int card)
{
    return hand_deal_card(hand, seat, card, true);
}

bool PeStud_HandDealDown(pe_stud_hand_t *hand, int seat, int card)
{
    return hand_deal_card(hand, seat, card, false);
}

int PeStud_HandToAct(const pe_stud_hand_t *hand)
{
    if (hand == NULL || !hand->round_active) return -1;
    return PeStud_BetDriverToAct(&hand->driver);
}

bool PeStud_HandRoundClosed(const pe_stud_hand_t *hand)
{
    return hand != NULL && hand->round_active &&
           PeStud_BetDriverClosed(&hand->driver);
}

int64_t PeStud_HandOwed(const pe_stud_hand_t *hand)
{
    if (hand == NULL || !hand->round_active) return 0;
    return PeStud_BetDriverOwed(&hand->driver);
}

bool PeStud_HandCheck(pe_stud_hand_t *hand)
{
    if (hand == NULL || !hand->round_active) return false;
    if (!PeStud_BetDriverCheck(&hand->driver)) return false;
    hand_sync(hand);
    return true;
}

bool PeStud_HandCall(pe_stud_hand_t *hand)
{
    if (hand == NULL || !hand->round_active) return false;
    if (!PeStud_BetDriverCall(&hand->driver)) return false;
    hand_sync(hand);
    return true;
}

bool PeStud_HandBet(pe_stud_hand_t *hand, int64_t amount)
{
    if (hand == NULL || !hand->round_active) return false;
    if (!PeStud_BetDriverBet(&hand->driver, amount)) return false;
    hand_sync(hand);
    return true;
}

bool PeStud_HandComplete(pe_stud_hand_t *hand)
{
    if (hand == NULL || !hand->round_active) return false;
    if (!PeStud_BetDriverComplete(&hand->driver)) return false;
    hand_sync(hand);
    return true;
}

bool PeStud_HandRaise(pe_stud_hand_t *hand, int64_t increment)
{
    if (hand == NULL || !hand->round_active) return false;
    if (!PeStud_BetDriverRaise(&hand->driver, increment)) return false;
    hand_sync(hand);
    return true;
}

bool PeStud_HandFold(pe_stud_hand_t *hand)
{
    int seat;

    if (hand == NULL || !hand->round_active) return false;
    seat = PeStud_BetDriverToAct(&hand->driver);
    if (!PeStud_BetDriverFold(&hand->driver)) return false;
    hand->state.folded[seat] = true;
    hand_sync(hand);
    return true;
}

bool PeStud_HandAdvance(pe_stud_hand_t *hand)
{
    int seat, live = 0;

    if (hand == NULL || hand->state.street == PE_STUD_STREET_SHOWDOWN)
        return false;
    if (!hand->round_active) return false;
    if (!PeStud_StreetComplete(&hand->state)) return false;
    if (!PeStud_BetDriverClosed(&hand->driver)) return false;

    for (seat = 0; seat < hand->state.seats; seat++)
        if (!hand->state.folded[seat]) live++;
    if (live < 2)
    {
        hand->state.street = PE_STUD_STREET_SHOWDOWN;
        hand->round_active = false;
        return true;
    }
    if (!PeStud_AdvanceStreet(&hand->state)) return false;
    hand->round_active = false;
    return true;
}

bool PeStud_HandShowdown(pe_stud_hand_t *hand, const int *places)
{
    int64_t level = 0;
    int seat;

    if (hand == NULL || hand->state.street != PE_STUD_STREET_SHOWDOWN)
        return false;
    if (hand->pot <= 0 || places == NULL) return false;
    for (seat = 0; seat < hand->state.seats; seat++)
        if (!hand->state.folded[seat] && places[seat] < 1) return false;

    /* One layer per contribution level, in turn. The seats that put in at
     * least that much pay it, and the best place among them takes it. */
    for (;;)
    {
        int64_t next = INT64_MAX, layer, share, odd;
        int payers = 0, best = 0, ties = 0, given = 0, offset;
        bool reached = true;

        for (seat = 0; seat < hand->state.seats; seat++)
            if (hand->put_in[seat] > level && hand->put_in[seat] < next)
                next = hand->put_in[seat];
        if (next == INT64_MAX) break;
        for (seat = 0; seat < hand->state.seats; seat++)
            if (hand->put_in[seat] >= next) payers++;
        layer = (next - level) * payers;
        level = next;

        /* The live seats that reached the layer share its best place. If no
         * live seat reached it, only folded seats paid the layer, so the best
         * live seat takes it. */
        for (int pass = 0; pass < 2 && ties == 0; pass++)
        {
            if (pass == 1) reached = false;
            for (seat = 0; seat < hand->state.seats; seat++)
            {
                if (hand->state.folded[seat]) continue;
                if (pass == 0 && hand->put_in[seat] < level) continue;
                if (best == 0 || places[seat] < best)
                {
                    best = places[seat];
                    ties = 1;
                }
                else if (places[seat] == best)
                {
                    ties++;
                }
            }
        }
        assert(best > 0); /* a hand in play always has at least one live seat */

        /* The tied seats share the layer. They take it from the first seat
         * clockwise from the dealer, so the chips left over by the split go to
         * the first tied seat in that order. */
        share = layer / ties;
        odd = layer % ties;
        for (offset = 1; offset <= hand->state.seats; offset++)
        {
            int64_t won;

            seat = (hand->state.dealer + offset) % hand->state.seats;
            if (hand->state.folded[seat] || places[seat] != best) continue;
            if (reached && hand->put_in[seat] < level) continue;
            won = share + ((given == 0) ? odd : 0);
            given++;
            /* A pile with no limit stays at the top of the stack rather than
             * going over it. */
            if (hand->stack[seat] > INT64_MAX - won)
                hand->stack[seat] = INT64_MAX;
            else
                hand->stack[seat] += won;
        }
    }
    hand->pot = 0;
    return true;
}
