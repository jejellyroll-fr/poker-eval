/* test_stud_bet_driver.c
 *
 * Issue #534: the driver that runs one fixed-limit Stud betting round. The
 * reference below is written from the rules and never calls the code it
 * checks.
 *
 * Rules used by the reference:
 *   - The first seat to act is the one PeStud_FirstToAct gives; the action
 *     then goes clockwise to the next live seat.
 *   - A round closes when every live seat has acted and put in the same
 *     amount. A fold that leaves one live seat closes it, since that seat has
 *     already acted and matched. A bet or a raise makes every other live seat
 *     act again.
 *   - A check needs nothing owed, a call needs something owed, a bet opens an
 *     unopened round, a raise follows the cap, and a fold is always allowed.
 *   - Third street posts the ante for every seat and the bring-in for the seat
 *     that brings in, then starts the action on that seat. The ante is dead
 *     money, so it is not part of what a seat must match. A completion raises
 *     the round to the small bet and uses no raise of the cap.
 *   - A seat plays a stack. An all-in seat keeps its hand but never acts. A
 *     call puts the rest of the stack in when it does not cover, and a bet, a
 *     completion and a raise need their full amount. Chips are conserved:
 *     every stack plus the pot equals the chips the seats started with.
 */

#include <assert.h>
#include <stdio.h>

#include <poker_eval/engine/stud_betting.h>
#include <poker_eval/engine/stud_streets.h>

#define MAX_SEATS PE_STUD_MAX_SEATS

/* Deal cards in order from the low end of the deck, so every card differs. */
static void deal_stud_game(pe_stud_street_state_t *state, int seats,
                           pe_stud_game_t game, int last)
{
    int next_card = 0;
    int street, seat, i;

    PeStud_StateInit(state, seats, game, 0);
    for (street = PE_STUD_STREET_THIRD; street <= last; ++street)
    {
        for (seat = 0; seat < seats; ++seat)
        {
            for (i = 0; i < PeStud_StreetHidden(state->street); ++i)
                assert(PeStud_DealDown(state, seat, next_card++));
            for (i = 0; i < PeStud_StreetVisible(state->street); ++i)
                assert(PeStud_DealUp(state, seat, next_card++));
        }
        assert(PeStud_StreetComplete(state));
        if (street < last) assert(PeStud_AdvanceStreet(state));
    }
}

static void deal_stud(pe_stud_street_state_t *state, int seats, int last)
{
    deal_stud_game(state, seats, PE_STUD_GAME_HIGH, last);
}

static int live_count(const pe_stud_bet_driver_t *driver)
{
    int seat, live = 0;

    for (seat = 0; seat < driver->seats; ++seat) live += driver->live[seat] ? 1 : 0;
    return live;
}

/* ------------------------------------------------------------------------- */
/* Start and a round of checks                                               */
/* ------------------------------------------------------------------------- */

static void test_checks_close_the_round(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_driver_t driver;
    int first, actions = 0;

    deal_stud(&state, 3, PE_STUD_STREET_FOURTH);
    first = PeStud_FirstToAct(&state);
    assert(first >= 0);

    assert(PeStud_BetDriverInit(&driver, &state, &rules));
    assert(PeStud_BetDriverToAct(&driver) == first);
    assert(!PeStud_BetDriverClosed(&driver));
    assert(driver.round.bet == 0 && driver.round.raises == 0);

    while (!PeStud_BetDriverClosed(&driver))
    {
        int seat = PeStud_BetDriverToAct(&driver);
        int next = PeStud_NextSeat(&state, seat);

        assert(PeStud_BetDriverCheck(&driver));
        actions++;
        if (!PeStud_BetDriverClosed(&driver)) assert(PeStud_BetDriverToAct(&driver) == next);
    }
    assert(actions == 3);
    assert(live_count(&driver) == 3);
    assert(driver.round.bet == 0);
    for (int seat = 0; seat < 3; ++seat) assert(driver.committed[seat] == 0);
    puts("bet driver: three checks close fourth street with no bet");
}

/* ------------------------------------------------------------------------- */
/* A bet, calls, and the answers a raise needs                               */
/* ------------------------------------------------------------------------- */

static void test_bet_and_calls_close_the_round(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_driver_t driver;
    int first, actions = 1;

    deal_stud(&state, 3, PE_STUD_STREET_FOURTH);
    first = PeStud_FirstToAct(&state);
    assert(PeStud_BetDriverInit(&driver, &state, &rules));

    assert(PeStud_BetDriverBet(&driver, 10));
    assert(driver.round.bet == 10);
    assert(driver.committed[first] == 10);
    assert(!PeStud_BetDriverClosed(&driver));

    while (!PeStud_BetDriverClosed(&driver))
    {
        int seat = PeStud_BetDriverToAct(&driver);

        assert(seat != first);
        assert(PeStud_BetDriverCall(&driver));
        assert(driver.committed[seat] == 10);
        actions++;
    }
    assert(actions == 3);
    assert(driver.round.raises == 0);
    for (int seat = 0; seat < 3; ++seat) assert(driver.committed[seat] == 10);
    puts("bet driver: one bet and two calls close fourth street");
}

static void test_raise_makes_the_bettor_act_again(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_driver_t driver;
    int first, raiser, third;

    deal_stud(&state, 3, PE_STUD_STREET_FOURTH);
    first = PeStud_FirstToAct(&state);
    assert(PeStud_BetDriverInit(&driver, &state, &rules));

    assert(PeStud_BetDriverBet(&driver, 10));
    raiser = PeStud_BetDriverToAct(&driver);
    assert(PeStud_BetDriverRaise(&driver, 10));
    assert(driver.round.bet == 20 && driver.round.raises == 1);
    assert(driver.committed[raiser] == 20);

    /* The bettor owes the raise, so the action comes back to it. */
    third = PeStud_BetDriverToAct(&driver);
    assert(third == PeStud_NextSeat(&state, raiser));
    assert(PeStud_BetDriverCall(&driver));
    assert(PeStud_BetDriverToAct(&driver) == first);
    assert(PeStud_BetDriverCall(&driver));
    assert(PeStud_BetDriverClosed(&driver));
    for (int seat = 0; seat < 3; ++seat) assert(driver.committed[seat] == 20);
    puts("bet driver: a raise sends the action back to the bettor");
}

/* ------------------------------------------------------------------------- */
/* Folds, the cap and the big street                                        */
/* ------------------------------------------------------------------------- */

static void test_fold_can_close_the_round(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_driver_t driver;

    /* Two live seats: a bet and a fold leave one live seat. */
    deal_stud(&state, 2, PE_STUD_STREET_FOURTH);
    assert(PeStud_BetDriverInit(&driver, &state, &rules));
    assert(PeStud_BetDriverBet(&driver, 10));
    assert(PeStud_BetDriverFold(&driver));
    assert(PeStud_BetDriverClosed(&driver));
    assert(live_count(&driver) == 1);

    /* A fold before any bet leaves one live seat that owes nothing: the round
     * closes without it acting. */
    deal_stud(&state, 2, PE_STUD_STREET_FOURTH);
    assert(PeStud_BetDriverInit(&driver, &state, &rules));
    assert(PeStud_BetDriverFold(&driver));
    assert(PeStud_BetDriverClosed(&driver));
    assert(live_count(&driver) == 1);

    /* Three live seats: one fold still needs the third seat to answer. */
    deal_stud(&state, 3, PE_STUD_STREET_FOURTH);
    assert(PeStud_BetDriverInit(&driver, &state, &rules));
    assert(PeStud_BetDriverCheck(&driver));
    assert(PeStud_BetDriverFold(&driver));
    assert(!PeStud_BetDriverClosed(&driver));
    assert(live_count(&driver) == 2);
    assert(PeStud_BetDriverCheck(&driver));
    assert(PeStud_BetDriverClosed(&driver));

    /* Heads-up third street: the bring-in seat folds before anyone calls. The
     * other seat owes nothing more, so the round closes right away. */
    deal_stud(&state, 2, PE_STUD_STREET_THIRD);
    assert(PeStud_BetDriverInitThirdStreet(&driver, &state, &rules));
    assert(PeStud_BetDriverToAct(&driver) == PeStud_BringInSeat(&state));
    assert(PeStud_BetDriverFold(&driver));
    assert(PeStud_BetDriverClosed(&driver));
    assert(PeStud_BetDriverToAct(&driver) == -1);
    assert(live_count(&driver) == 1);
    assert(driver.pot == 2 * rules.ante + rules.bring_in);
    puts("bet driver: a fold removes a seat, and one live seat closes the round");
}

static void test_cap_and_calls(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_driver_t driver;
    int raises = 0;

    deal_stud(&state, 2, PE_STUD_STREET_FOURTH);
    assert(PeStud_BetDriverInit(&driver, &state, &rules));
    assert(PeStud_BetDriverBet(&driver, 10));

    /* Two seats: each raise is answered by the other seat, and the cap holds
     * at three raises. */
    while (driver.round.raises < rules.raise_cap)
    {
        int seat = PeStud_BetDriverToAct(&driver);

        assert(PeStud_BetDriverRaise(&driver, 10));
        raises++;
        assert(driver.committed[seat] == driver.round.bet);
    }
    assert(raises == 3);
    assert(driver.round.bet == 40);
    assert(!PeStud_BetDriverRaise(&driver, 10));
    assert(driver.round.bet == 40 && driver.round.raises == 3);

    while (!PeStud_BetDriverClosed(&driver)) assert(PeStud_BetDriverCall(&driver));
    assert(driver.committed[0] == 40 && driver.committed[1] == 40);
    puts("bet driver: the raise cap holds, then the calls close the round");
}

static void test_big_street(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_driver_t driver;

    deal_stud(&state, 2, PE_STUD_STREET_FIFTH);
    assert(PeStud_BetDriverInit(&driver, &state, &rules));
    assert(!PeStud_BetDriverBet(&driver, 10)); /* small bet is not a size here */
    assert(PeStud_BetDriverBet(&driver, 20));
    assert(PeStud_BetDriverCall(&driver));
    assert(PeStud_BetDriverClosed(&driver));
    assert(driver.committed[0] == 20 && driver.committed[1] == 20);
    puts("bet driver: fifth street runs the big bet");
}

/* ------------------------------------------------------------------------- */
/* Third street: the ante and the bring-in                                  */
/* ------------------------------------------------------------------------- */

static void test_third_street_starts_at_the_bring_in(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_driver_t driver;
    int bring_in, seat, actions;

    deal_stud(&state, 3, PE_STUD_STREET_THIRD);
    bring_in = PeStud_BringInSeat(&state);
    assert(bring_in >= 0);

    /* Third street must not start without the ante and the bring-in. */
    assert(!PeStud_BetDriverInit(&driver, &state, &rules));

    assert(PeStud_BetDriverInitThirdStreet(&driver, &state, &rules));
    assert(driver.ante == 2);
    assert(PeStud_BetDriverToAct(&driver) == bring_in);
    for (seat = 0; seat < 3; ++seat)
        assert(driver.committed[seat] == (seat == bring_in ? 3 : 0));
    assert(driver.round.bet == 3 && driver.round.raises == 0);

    /* The bring-in is not a bet: a raise needs a completion, and a bet is a
     * different opening. */
    assert(!PeStud_BetDriverRaise(&driver, 10));
    assert(!PeStud_BetDriverBet(&driver, 10));
    assert(PeStud_BetDriverToAct(&driver) == bring_in);

    /* The bring-in seat completes for 7 more, and the other seats call 10. */
    assert(PeStud_BetDriverComplete(&driver));
    assert(driver.round.bet == 10 && driver.round.raises == 0);
    assert(driver.committed[bring_in] == 10);
    actions = 0;
    while (!PeStud_BetDriverClosed(&driver))
    {
        assert(PeStud_BetDriverCall(&driver));
        actions++;
    }
    assert(actions == 2);
    for (seat = 0; seat < 3; ++seat) assert(driver.committed[seat] == 10);
    assert(driver.round.raises == 0); /* the completion used no raise of the cap */

    /* Another seat may complete instead. The bring-in seat first matches its
     * own bring-in, then pays the 7 it owes. */
    assert(PeStud_BetDriverInitThirdStreet(&driver, &state, &rules));
    assert(PeStud_BetDriverCheck(&driver));
    assert(PeStud_BetDriverToAct(&driver) == PeStud_NextSeat(&state, bring_in));
    assert(PeStud_BetDriverComplete(&driver));
    assert(driver.round.raises == 0);
    while (!PeStud_BetDriverClosed(&driver)) assert(PeStud_BetDriverCall(&driver));
    for (seat = 0; seat < 3; ++seat) assert(driver.committed[seat] == 10);
    assert(driver.round.raises == 0);

    /* A raise after the completion still uses the cap. */
    assert(PeStud_BetDriverInitThirdStreet(&driver, &state, &rules));
    assert(PeStud_BetDriverComplete(&driver));
    seat = PeStud_BetDriverToAct(&driver);
    assert(PeStud_BetDriverRaise(&driver, 10));
    assert(driver.round.bet == 20 && driver.round.raises == 1);
    assert(driver.committed[seat] == 20);

    /* Fourth street has no ante and no bring-in. */
    deal_stud(&state, 3, PE_STUD_STREET_FOURTH);
    assert(!PeStud_BetDriverInitThirdStreet(&driver, &state, &rules));
    assert(!PeStud_BetDriverComplete(&driver));
    puts("bet driver: third street starts at the bring-in, and a completion is not a raise");
}

/* ------------------------------------------------------------------------- */
/* Refusals                                                                  */
/* ------------------------------------------------------------------------- */

static void test_refusals(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_driver_t driver;
    int before;

    deal_stud(&state, 3, PE_STUD_STREET_FOURTH);
    assert(PeStud_BetDriverInit(&driver, &state, &rules));

    /* Nothing is owed yet: a call is not allowed, and neither is a raise. */
    before = PeStud_BetDriverToAct(&driver);
    assert(!PeStud_BetDriverCall(&driver));
    assert(!PeStud_BetDriverRaise(&driver, 10));
    assert(PeStud_BetDriverToAct(&driver) == before);

    /* A seat may not bet twice in a row, and a bet must be an allowed size. */
    assert(!PeStud_BetDriverBet(&driver, 20)); /* no open pair, small only */
    assert(PeStud_BetDriverBet(&driver, 10));
    before = PeStud_BetDriverToAct(&driver);
    assert(!PeStud_BetDriverBet(&driver, 10));
    assert(!PeStud_BetDriverCheck(&driver)); /* something is owed */
    assert(PeStud_BetDriverToAct(&driver) == before);
    assert(driver.round.bet == 10 && driver.committed[0] + driver.committed[1] +
           driver.committed[2] == 10);

    /* Play the round out, then every action is refused. */
    while (!PeStud_BetDriverClosed(&driver)) assert(PeStud_BetDriverCall(&driver));
    assert(PeStud_BetDriverToAct(&driver) == -1);
    assert(!PeStud_BetDriverCheck(&driver));
    assert(!PeStud_BetDriverCall(&driver));
    assert(!PeStud_BetDriverBet(&driver, 10));
    assert(!PeStud_BetDriverRaise(&driver, 10));
    assert(!PeStud_BetDriverFold(&driver));

    /* A hand with one live seat cannot start a round, and neither can a
     * showdown. */
    deal_stud(&state, 2, PE_STUD_STREET_FOURTH);
    assert(PeStud_Fold(&state, 0));
    assert(!PeStud_BetDriverInit(&driver, &state, &rules));

    deal_stud(&state, 3, PE_STUD_STREET_SEVENTH);
    assert(PeStud_AdvanceStreet(&state));
    assert(!PeStud_BetDriverInit(&driver, &state, &rules));
    assert(!PeStud_BetDriverInit(NULL, &state, &rules));
    puts("bet driver: actions that do not fit are refused");
}

/* Sum the chips still on the seats of a round. */
static int64_t stack_total(const pe_stud_bet_driver_t *driver)
{
    int64_t total = 0;
    int seat;

    for (seat = 0; seat < driver->seats; ++seat) total += driver->stack[seat];
    return total;
}

/* Sum what the seats paid in the round: the other half of conservation. */
static int64_t put_in_total(const pe_stud_bet_driver_t *driver)
{
    int64_t total = 0;
    int seat;

    for (seat = 0; seat < driver->seats; ++seat) total += driver->put_in[seat];
    return total;
}

/* Number of live seats that can still act. */
static int live_with_chips(const pe_stud_bet_driver_t *driver)
{
    int seat, live = 0;

    for (seat = 0; seat < driver->seats; ++seat)
        if (driver->live[seat] && driver->stack[seat] > 0) live++;
    return live;
}

/* ------------------------------------------------------------------------- */
/* Stacks: the ante, the bring-in and an all-in seat                         */
/* ------------------------------------------------------------------------- */

static void test_third_street_stacks(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_driver_t driver;
    int64_t stacks[3];
    int bring_in, seat;

    deal_stud(&state, 3, PE_STUD_STREET_THIRD);
    bring_in = PeStud_BringInSeat(&state);
    assert(bring_in >= 0);

    /* Every seat pays the ante, the bring-in seat also pays the bring-in.
     * None of the ante enters committed; all of it enters the pot. */
    for (seat = 0; seat < 3; ++seat) stacks[seat] = 100;
    assert(PeStud_BetDriverInitThirdStreetStacks(&driver, &state, &rules, stacks));
    assert(driver.ante == 2);
    assert(driver.round.bet == 3);
    assert(driver.to_act == bring_in);
    assert(PeStud_BetDriverOwed(&driver) == 0); /* the bring-in seat has matched */
    assert(driver.pot == 3 * 2 + 3);
    for (seat = 0; seat < 3; ++seat)
    {
        int64_t paid = (seat == bring_in) ? 5 : 2;

        assert(driver.put_in[seat] == paid);
        assert(driver.stack[seat] == 100 - paid);
        assert(driver.committed[seat] == (seat == bring_in ? 3 : 0));
    }
    assert(stack_total(&driver) + driver.pot == 300);

    /* A stack below the ante goes all-in for the ante. With no seat left to
     * bet against, the round starts closed. */
    {
        pe_stud_street_state_t two;
        int64_t tiny[2] = {1, 1};

        deal_stud(&two, 2, PE_STUD_STREET_THIRD);
        assert(PeStud_BetDriverInitThirdStreetStacks(&driver, &two, &rules, tiny));
        assert(PeStud_BetDriverClosed(&driver));
        assert(PeStud_BetDriverOwed(&driver) == 0);
        assert(driver.pot == 2);
        assert(driver.stack[0] == 0 && driver.stack[1] == 0);
        assert(driver.committed[0] == 0 && driver.committed[1] == 0);
    }

    /* Heads-up: the bring-in seat is all-in for the ante, so it pays no
     * bring-in. The other seat still owes the bring-in and must act. */
    {
        pe_stud_street_state_t two;
        int64_t short_bring_in[2] = {2, 100};

        deal_stud(&two, 2, PE_STUD_STREET_THIRD);
        assert(PeStud_BringInSeat(&two) == 0);
        assert(PeStud_BetDriverInitThirdStreetStacks(&driver, &two, &rules,
                                                     short_bring_in));
        assert(!PeStud_BetDriverClosed(&driver));
        assert(PeStud_BetDriverToAct(&driver) == 1);
        assert(PeStud_BetDriverOwed(&driver) == rules.bring_in);
        assert(driver.stack[0] == 0 && driver.put_in[0] == 2);
        assert(driver.committed[0] == 0);
        assert(PeStud_BetDriverCall(&driver));
        assert(PeStud_BetDriverClosed(&driver));
        assert(driver.pot == 7);
        assert(stack_total(&driver) + driver.pot == 102);
    }

    /* A non-bring-in seat below the ante posts what it holds, stays live and
     * is skipped by the action; the others still play the bring-in. */
    {
        int skipped = PeStud_NextSeat(&state, bring_in);
        int64_t partial[3];

        for (seat = 0; seat < 3; ++seat) partial[seat] = 100;
        partial[skipped] = 1;
        assert(PeStud_BetDriverInitThirdStreetStacks(&driver, &state, &rules, partial));
        assert(driver.stack[skipped] == 0);
        assert(driver.put_in[skipped] == 1);
        assert(driver.committed[skipped] == 0);
        assert(driver.live[skipped]);
        assert(driver.to_act == bring_in);
        assert(PeStud_BetDriverCheck(&driver));
        assert(PeStud_BetDriverToAct(&driver) != skipped);
        while (!PeStud_BetDriverClosed(&driver)) assert(PeStud_BetDriverCall(&driver));
        assert(driver.pot == 11);
        assert(stack_total(&driver) + driver.pot == 201);
        assert(put_in_total(&driver) == driver.pot);
    }

    /* A negative stack is refused and leaves the driver zeroed. */
    stacks[0] = -1;
    assert(!PeStud_BetDriverInitThirdStreetStacks(&driver, &state, &rules, stacks));
    assert(PeStud_BetDriverToAct(&driver) == -1);
    puts("stacks: the ante is dead money and a short bring-in goes all-in");
}

/* The same short bring-in case for one game. `stack` is the bring-in seat's
 * stack before the ante: 4 leaves 2 for the bring-in, 5 leaves the full 3. */
static void check_short_bring_in(pe_stud_game_t game, int64_t stack)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_driver_t driver;
    int64_t stacks[3];
    int64_t paid = stack - rules.ante;
    int bring_in, seat;

    deal_stud_game(&state, 3, game, PE_STUD_STREET_THIRD);
    bring_in = PeStud_BringInSeat(&state);
    assert(bring_in >= 0);
    for (seat = 0; seat < 3; ++seat) stacks[seat] = 100;
    stacks[bring_in] = stack;
    assert(PeStud_BetDriverInitThirdStreetStacks(&driver, &state, &rules, stacks));
    assert(driver.stack[bring_in] == 0);
    assert(driver.committed[bring_in] == paid);
    assert(driver.put_in[bring_in] == stack);
    assert(driver.live[bring_in]);
    assert(driver.round.bet == rules.bring_in);
    assert(driver.pot == 3 * rules.ante + paid);
    assert(driver.to_act == PeStud_NextSeat(&state, bring_in));
    while (!PeStud_BetDriverClosed(&driver))
    {
        assert(PeStud_BetDriverToAct(&driver) != bring_in);
        assert(PeStud_BetDriverCall(&driver));
    }
    assert(driver.stack[bring_in] == 0);
    assert(driver.committed[bring_in] == paid);
    assert(driver.pot == 3 * rules.ante + paid + 2 * rules.bring_in);
    assert(stack_total(&driver) + driver.pot == 200 + stack);
    assert(PeStud_BetDriverOwed(&driver) == 0);
}

static void test_short_bring_in_both_games(void)
{
    /* Stud high and Stud Hi/Lo: the last 2 chips make the bring-in short.
     * Razz: the bring-in posts the full 3 and is all-in on the last chip. */
    check_short_bring_in(PE_STUD_GAME_HIGH, 4);
    check_short_bring_in(PE_STUD_GAME_RAZZ, 5);
    check_short_bring_in(PE_STUD_GAME_HILO, 4);
    puts("stacks: a short bring-in goes all-in in Stud high, Razz and Stud Hi/Lo");
}

/* A completion is a full bet: a short seat cannot complete the bring-in, but
 * it can call all-in for less. */
static void test_short_completion_refused(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_driver_t driver;
    int64_t stacks[2];
    int bring_in, other;

    deal_stud(&state, 2, PE_STUD_STREET_THIRD);
    bring_in = PeStud_BringInSeat(&state);
    other = PeStud_NextSeat(&state, bring_in);
    stacks[bring_in] = 100;
    stacks[other] = 5; /* 2 for the ante, then 3 for the bring-in */
    assert(PeStud_BetDriverInitThirdStreetStacks(&driver, &state, &rules, stacks));
    assert(driver.to_act == bring_in);
    assert(PeStud_BetDriverCheck(&driver));
    assert(PeStud_BetDriverToAct(&driver) == other);
    assert(PeStud_BetDriverOwed(&driver) == 3);

    /* 3 to call and 7 more to complete: 10 in all, more than the 3 left. */
    assert(!PeStud_BetDriverComplete(&driver));
    assert(driver.round.bet == rules.bring_in);
    assert(driver.stack[other] == 3);
    assert(driver.committed[other] == 0);
    assert(PeStud_BetDriverCall(&driver)); /* all-in for 3 */
    assert(PeStud_BetDriverClosed(&driver));
    assert(driver.stack[other] == 0);
    assert(driver.committed[other] == 3);
    assert(driver.pot == 2 * rules.ante + rules.bring_in + 3);
    assert(stack_total(&driver) + driver.pot == 105);
    puts("stacks: a short seat cannot complete, but it can call all-in");
}

/* Negative stacks, NULL stacks, a closed later street and a wrong street. */
static void test_stack_init_edges(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_driver_t driver;
    int64_t stacks[2] = {100, 0};

    deal_stud(&state, 2, PE_STUD_STREET_FOURTH);

    /* NULL is the unlimited stack. */
    assert(PeStud_BetDriverInitStacks(&driver, &state, &rules, NULL));
    assert(driver.stack[0] == PE_STUD_STACK_UNLIMITED);
    assert(driver.stack[1] == PE_STUD_STACK_UNLIMITED);

    /* One live seat with chips: the round starts closed, and it still lets the
     * caller read the stacks and the pot. */
    assert(PeStud_BetDriverInitStacks(&driver, &state, &rules, stacks));
    assert(PeStud_BetDriverClosed(&driver));
    assert(PeStud_BetDriverOwed(&driver) == 0);
    assert(driver.stack[0] == 100 && driver.stack[1] == 0);
    assert(driver.pot == 0);

    /* A negative stack is refused. */
    stacks[0] = 100;
    stacks[1] = -1;
    assert(!PeStud_BetDriverInitStacks(&driver, &state, &rules, stacks));
    assert(PeStud_BetDriverToAct(&driver) == -1);

    /* Each initializer refuses the other street. */
    deal_stud(&state, 2, PE_STUD_STREET_THIRD);
    assert(!PeStud_BetDriverInitStacks(&driver, &state, &rules, NULL));
    deal_stud(&state, 2, PE_STUD_STREET_FOURTH);
    assert(!PeStud_BetDriverInitThirdStreetStacks(&driver, &state, &rules, NULL));
    puts("stacks: NULL is unlimited, negative is refused, one chip seat starts closed");
}

/* ------------------------------------------------------------------------- */
/* Stacks: full bets, short calls, and a short all-in that does not reopen   */
/* ------------------------------------------------------------------------- */

static void test_all_in_call(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_driver_t driver;
    int64_t stacks[3];
    int first, second, third;

    deal_stud(&state, 3, PE_STUD_STREET_FOURTH);
    first = PeStud_FirstToAct(&state);
    second = PeStud_NextSeat(&state, first);
    third = PeStud_NextSeat(&state, second);
    assert(first >= 0 && second >= 0 && third >= 0);

    stacks[0] = stacks[1] = stacks[2] = 100;
    stacks[second] = 7;
    assert(PeStud_BetDriverInitStacks(&driver, &state, &rules, stacks));
    assert(PeStud_BetDriverToAct(&driver) == first);
    assert(PeStud_BetDriverBet(&driver, 10));
    assert(PeStud_BetDriverToAct(&driver) == second);
    assert(PeStud_BetDriverOwed(&driver) == 7); /* never more than the stack */

    /* A raise is a full raise: 10 to call and 10 more to raise, more than the
     * 7 chips left. The refusal changes nothing. */
    assert(!PeStud_BetDriverRaise(&driver, 10));
    assert(driver.round.bet == 10 && driver.committed[second] == 0);
    assert(driver.stack[second] == 7);

    /* The call takes the whole stack and leaves the seat all-in. */
    assert(PeStud_BetDriverCall(&driver));
    assert(driver.stack[second] == 0);
    assert(driver.committed[second] == 7);
    assert(driver.put_in[second] == 7);
    assert(driver.pot == 17);
    assert(PeStud_BetDriverToAct(&driver) == third); /* the all-in seat is skipped */
    assert(PeStud_BetDriverCall(&driver));
    assert(PeStud_BetDriverClosed(&driver));
    assert(driver.committed[first] == 10 && driver.committed[second] == 7 &&
           driver.committed[third] == 10);
    assert(driver.pot == 27);
    assert(driver.stack[first] == 90 && driver.stack[third] == 90);
    assert(stack_total(&driver) + driver.pot == 207);

    /* A short stack cannot open a full bet, but it can check and then call
     * all-in for less. */
    {
        int opener;
        int other;

        deal_stud(&state, 2, PE_STUD_STREET_FOURTH);
        opener = PeStud_FirstToAct(&state);
        other = PeStud_NextSeat(&state, opener);
        stacks[0] = stacks[1] = 100;
        stacks[opener] = 5;
        stacks[other] = 100;
        assert(PeStud_BetDriverInitStacks(&driver, &state, &rules, stacks));
        assert(PeStud_BetDriverToAct(&driver) == opener);
        assert(!PeStud_BetDriverBet(&driver, 10)); /* a bet is a full bet */
        assert(PeStud_BetDriverCheck(&driver));
        assert(PeStud_BetDriverToAct(&driver) == other);
        assert(PeStud_BetDriverBet(&driver, 10));
        assert(PeStud_BetDriverOwed(&driver) == 5);
        assert(PeStud_BetDriverCall(&driver)); /* all-in for 5 */
        assert(PeStud_BetDriverClosed(&driver));
        assert(driver.stack[opener] == 0);
        assert(driver.committed[opener] == 5 && driver.committed[other] == 10);
        assert(driver.pot == 15);
        assert(stack_total(&driver) + driver.pot == 105);
    }

    /* A full all-in bet leaves only one opponent with chips. That seat still
     * owes the bet, so the round is not closed and it must call or fold. */
    {
        int bettor, caller;

        deal_stud(&state, 2, PE_STUD_STREET_FOURTH);
        bettor = PeStud_FirstToAct(&state);
        caller = PeStud_NextSeat(&state, bettor);
        stacks[0] = stacks[1] = 100;
        stacks[bettor] = 10;
        assert(PeStud_BetDriverInitStacks(&driver, &state, &rules, stacks));
        assert(PeStud_BetDriverToAct(&driver) == bettor);
        assert(PeStud_BetDriverBet(&driver, 10)); /* all-in full bet */
        assert(driver.stack[bettor] == 0);
        assert(!PeStud_BetDriverClosed(&driver));
        assert(PeStud_BetDriverToAct(&driver) == caller);
        assert(PeStud_BetDriverOwed(&driver) == 10);
        assert(PeStud_BetDriverCall(&driver));
        assert(PeStud_BetDriverClosed(&driver));
        assert(driver.pot == 20);
        assert(stack_total(&driver) + driver.pot == 110);
    }

    /* A short all-in call does not reopen the action: the bettor does not act
     * again once the third seat calls. */
    deal_stud(&state, 3, PE_STUD_STREET_FOURTH);
    stacks[0] = stacks[1] = stacks[2] = 100;
    stacks[second] = 6;
    assert(PeStud_BetDriverInitStacks(&driver, &state, &rules, stacks));
    assert(PeStud_BetDriverToAct(&driver) == first);
    assert(PeStud_BetDriverBet(&driver, 10));
    assert(PeStud_BetDriverCall(&driver)); /* second, all-in for 6 */
    assert(driver.stack[second] == 0);
    assert(PeStud_BetDriverToAct(&driver) == third);
    assert(PeStud_BetDriverCall(&driver));
    assert(PeStud_BetDriverClosed(&driver));
    assert(driver.committed[first] == 10 && driver.committed[second] == 6 &&
           driver.committed[third] == 10);
    assert(driver.pot == 26);
    assert(stack_total(&driver) + driver.pot == 206);

    /* The same all-in call on Razz: the driver is shared by both games. */
    {
        pe_stud_street_state_t razz;
        int rfirst, rsecond, rthird;

        deal_stud_game(&razz, 3, PE_STUD_GAME_RAZZ, PE_STUD_STREET_FOURTH);
        rfirst = PeStud_FirstToAct(&razz);
        rsecond = PeStud_NextSeat(&razz, rfirst);
        rthird = PeStud_NextSeat(&razz, rsecond);
        assert(rfirst >= 0 && rsecond >= 0 && rthird >= 0);
        stacks[0] = stacks[1] = stacks[2] = 100;
        stacks[rsecond] = 7;
        assert(PeStud_BetDriverInitStacks(&driver, &razz, &rules, stacks));
        assert(PeStud_BetDriverToAct(&driver) == rfirst);
        assert(PeStud_BetDriverBet(&driver, 10));
        assert(PeStud_BetDriverCall(&driver)); /* rsecond, all-in for 7 */
        assert(driver.stack[rsecond] == 0);
        assert(PeStud_BetDriverToAct(&driver) == rthird);
        assert(PeStud_BetDriverCall(&driver));
        assert(PeStud_BetDriverClosed(&driver));
        assert(driver.pot == 27);
        assert(stack_total(&driver) + driver.pot == 207);
    }
    puts("stacks: a short call goes all-in and a full bet or raise needs the chips");
}

/* A deterministic pile of random rounds checks the chip invariant after every
 * action, skips every all-in seat, and closes every round. */
static void test_random_stacks(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    unsigned seed = 0x7f4a7c15u;

    for (int trial = 0; trial < 300; ++trial)
    {
        pe_stud_street_state_t state;
        pe_stud_bet_driver_t driver;
        int64_t stacks[MAX_SEATS];
        int64_t initial = 0;
        int seats, last, steps = 0, seat;

        seed = seed * 1103515245u + 12345u;
        seats = 2 + (int)(seed % 4u);
        last = PE_STUD_STREET_FOURTH + (int)((seed >> 3) % 3u);
        deal_stud(&state, seats, last);
        for (seat = 0; seat < seats; ++seat)
        {
            seed = seed * 1103515245u + 12345u;
            stacks[seat] = (int64_t)(seed % 61u);
            initial += stacks[seat];
        }
        assert(PeStud_BetDriverInitStacks(&driver, &state, &rules, stacks));
        assert(driver.pot == 0);
        assert(stack_total(&driver) == initial);

        while (!PeStud_BetDriverClosed(&driver) && steps++ < 128)
        {
            int actor = PeStud_BetDriverToAct(&driver);
            int choice;
            int acted = 0;

            assert(actor >= 0 && actor < seats);
            assert(driver.live[actor] && driver.stack[actor] > 0);
            seed = seed * 1103515245u + 12345u;
            choice = (int)(seed % 100u);
            if (choice < 8)
                acted = PeStud_BetDriverFold(&driver);
            else if (PeStud_BetDriverOwed(&driver) > 0)
            {
                int64_t unit = PeStud_StreetBet(&state, &rules);

                if (choice >= 45) acted = PeStud_BetDriverRaise(&driver, unit);
                if (!acted) acted = PeStud_BetDriverCall(&driver);
            }
            else
            {
                int64_t unit = PeStud_StreetBet(&state, &rules);

                if (choice >= 45) acted = PeStud_BetDriverBet(&driver, unit);
                if (!acted) acted = PeStud_BetDriverCheck(&driver);
            }
            assert(acted);
            assert(stack_total(&driver) + driver.pot == initial);
            assert(put_in_total(&driver) == driver.pot);
            for (seat = 0; seat < seats; ++seat) assert(driver.stack[seat] >= 0);
        }
        assert(PeStud_BetDriverClosed(&driver));
        assert(stack_total(&driver) + driver.pot == initial);
        assert(put_in_total(&driver) == driver.pot);
        for (seat = 0; seat < seats; ++seat)
            if (driver.live[seat] && driver.stack[seat] > 0)
                assert(driver.committed[seat] == driver.round.bet);
    }
    puts("stacks: 300 random rounds conserve every chip and close");
}

static void test_random_rounds(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    unsigned seed = 0x1f123bb5u;

    for (int trial = 0; trial < 300; ++trial)
    {
        pe_stud_street_state_t state;
        pe_stud_bet_driver_t driver;
        int seats = 2 + (int)(seed % 4u);
        int last = PE_STUD_STREET_FOURTH + (int)((seed >> 3) % 3u);
        int steps = 0;

        seed = seed * 1103515245u + 12345u;
        deal_stud(&state, seats, last);
        assert(PeStud_BetDriverInit(&driver, &state, &rules));

        while (!PeStud_BetDriverClosed(&driver) && steps++ < 64)
        {
            int choice = (int)(seed % 100u);
            int64_t unit = PeStud_StreetBet(&state, &rules);
            int seat = PeStud_BetDriverToAct(&driver);
            int owing = driver.committed[seat] != driver.round.bet;
            int acted = 0;

            seed = seed * 1103515245u + 12345u;
            if (choice < 85)
            {
                /* Try a bet or a raise; fall back to a call or a check when the
                 * cap or the sizes do not allow it. */
                if (driver.round.increment == 0)
                    acted = PeStud_BetDriverBet(&driver, unit);
                else
                    acted = PeStud_BetDriverRaise(&driver, unit);
            }
            if (!acted)
            {
                if (owing)
                    assert(PeStud_BetDriverCall(&driver));
                else
                    assert(PeStud_BetDriverCheck(&driver));
            }
        }
        assert(PeStud_BetDriverClosed(&driver));
        /* A closed round leaves at most one seat still owing. */
        {
            int owing = 0;

            for (int seat = 0; seat < driver.seats; ++seat)
                if (driver.live[seat] && driver.committed[seat] != driver.round.bet) owing++;
            assert(owing <= 1);
        }
    }
    puts("bet driver: 300 random rounds close as the rules say");
}

int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    test_checks_close_the_round();
    test_bet_and_calls_close_the_round();
    test_raise_makes_the_bettor_act_again();
    test_fold_can_close_the_round();
    test_cap_and_calls();
    test_big_street();
    test_third_street_starts_at_the_bring_in();
    test_third_street_stacks();
    test_short_bring_in_both_games();
    test_short_completion_refused();
    test_stack_init_edges();
    test_all_in_call();
    test_random_stacks();
    test_refusals();
    test_random_rounds();
    puts("stud bet driver tests passed");
    return 0;
}
