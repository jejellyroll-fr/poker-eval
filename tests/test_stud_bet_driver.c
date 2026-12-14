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
 */

#include <assert.h>
#include <stdio.h>

#include <poker_eval/engine/stud_betting.h>
#include <poker_eval/engine/stud_streets.h>

#define MAX_SEATS PE_STUD_MAX_SEATS

/* Deal cards in order from the low end of the deck, so every card differs. */
static void deal_stud(pe_stud_street_state_t *state, int seats, int last)
{
    int next_card = 0;
    int street, seat, i;

    PeStud_StateInit(state, seats, PE_STUD_GAME_HIGH, 0);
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

    /* Three live seats: one fold still needs the third seat to answer. */
    deal_stud(&state, 3, PE_STUD_STREET_FOURTH);
    assert(PeStud_BetDriverInit(&driver, &state, &rules));
    assert(PeStud_BetDriverCheck(&driver));
    assert(PeStud_BetDriverFold(&driver));
    assert(!PeStud_BetDriverClosed(&driver));
    assert(live_count(&driver) == 2);
    assert(PeStud_BetDriverCheck(&driver));
    assert(PeStud_BetDriverClosed(&driver));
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
    test_refusals();
    test_random_rounds();
    puts("stud bet driver tests passed");
    return 0;
}
