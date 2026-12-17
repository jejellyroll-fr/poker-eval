/* test_stud_hand.c
 *
 * Issue #534: the whole-hand Stud driver. It walks every street of Stud high,
 * Stud Hi/Lo and Razz on one stack per seat, posts the ante and the bring-in, deals the
 * cards of each street, runs the betting round, and pays the pot at the
 * showdown with side pots.
 *
 * The reference below is written from the rules and never calls the code it
 * checks.
 *
 * Rules used by the reference:
 *   - Third street posts the ante for every live seat and the bring-in for the
 *     seat that brings in. Antes and bets stay in put_in and pot.
 *   - A street deals its cards to every live seat. When the street is complete
 *     the betting round starts; the round closes when fewer than two live
 *     seats remain, or every live seat with chips has acted and matched.
 *   - All-in seats stay live, get the cards of later streets and are skipped by
 *     the action. A folded seat never gets another card and keeps its chips.
 *   - The pot is paid in layers by contribution. A seat can win only the
 *     layers its put_in reaches. The best place among the live seats that
 *     reached a layer takes it; tied places share it. A layer that no live
 *     seat reached goes to the best live seat, because only folded seats paid
 *     it.
 *   - Odd chips of a split go to the first tied seat clockwise from the dealer.
 */

#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include <poker_eval/engine/stud_betting.h>

#include "fixtures/stud_draw_street_gates.h"

#define MAX_SEATS PE_STUD_MAX_SEATS

static unsigned rng_state = 0x6a09e667u;

static unsigned next_rand(void)
{
    unsigned x = rng_state;

    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    rng_state = x;
    return x;
}

static int live_count(const pe_stud_hand_t *hand)
{
    int seat, live = 0;

    for (seat = 0; seat < hand->state.seats; ++seat)
        if (!hand->state.folded[seat]) live++;
    return live;
}

static int64_t stack_total(const pe_stud_hand_t *hand)
{
    int64_t total = 0;
    int seat;

    for (seat = 0; seat < hand->state.seats; ++seat) total += hand->stack[seat];
    return total;
}

static int64_t put_in_total(const pe_stud_hand_t *hand)
{
    int64_t total = 0;
    int seat;

    for (seat = 0; seat < hand->state.seats; ++seat) total += hand->put_in[seat];
    return total;
}

/* Every chip is either on a stack or in the pot, and put_in sums to the pot. */
static void assert_conserved(const pe_stud_hand_t *hand, int64_t initial)
{
    int seat;

    assert(stack_total(hand) + hand->pot == initial);
    assert(put_in_total(hand) == hand->pot);
    for (seat = 0; seat < hand->state.seats; ++seat) assert(hand->stack[seat] >= 0);
}

/* Deal one complete street to every live seat, in seat order, from distinct
 * cards counted by `next_card`. */
static void deal_street(pe_stud_hand_t *hand, int *next_card)
{
    pe_stud_street_t street = hand->state.street;
    int seat, i;

    for (seat = 0; seat < hand->state.seats; ++seat)
    {
        if (hand->state.folded[seat]) continue;
        for (i = 0; i < PeStud_StreetHidden(street); ++i)
            assert(PeStud_HandDealDown(hand, seat, (*next_card)++));
        for (i = 0; i < PeStud_StreetVisible(street); ++i)
            assert(PeStud_HandDealUp(hand, seat, (*next_card)++));
    }
}

/* Close a betting round with checks. Returns the number of actions. */
static int check_round(pe_stud_hand_t *hand)
{
    int actions = 0;

    while (PeStud_HandToAct(hand) >= 0)
    {
        assert(PeStud_HandOwed(hand) == 0);
        assert(PeStud_HandCheck(hand));
        actions++;
        assert(actions <= MAX_SEATS * 2);
    }
    assert(PeStud_HandRoundClosed(hand));
    return actions;
}

/* Open a round with a full bet and call it around. */
static void bet_call_round(pe_stud_hand_t *hand, int64_t amount)
{
    int actions = 0;

    assert(PeStud_HandToAct(hand) >= 0);
    assert(PeStud_HandOwed(hand) == 0);
    assert(PeStud_HandBet(hand, amount));
    while (PeStud_HandToAct(hand) >= 0)
    {
        assert(PeStud_HandOwed(hand) > 0);
        assert(PeStud_HandCall(hand));
        actions++;
        assert(actions <= MAX_SEATS);
    }
    assert(PeStud_HandRoundClosed(hand));
}

/* Advance to the next street and deal it. */
static void next_street(pe_stud_hand_t *hand, int *next_card)
{
    assert(PeStud_HandAdvance(hand));
    assert(hand->state.street != PE_STUD_STREET_SHOWDOWN);
    deal_street(hand, next_card);
}

/* ------------------------------------------------------------------------- */
/* Full hands                                                                */
/* ------------------------------------------------------------------------- */

static void test_full_stud_high_hand(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_hand_t hand;
    int64_t stacks[3] = {100, 100, 100};
    int places[3] = {2, 1, 3};
    int next_card = 0, seat;

    assert(PeStud_HandInit(&hand, 3, PE_STUD_GAME_HIGH, 0, &rules, stacks));
    assert(hand.state.street == PE_STUD_STREET_THIRD);
    assert(hand.state.seats == 3 && hand.state.game == PE_STUD_GAME_HIGH);
    assert(hand.pot == 0 && hand.stack[0] == 100);
    assert(PeStud_HandToAct(&hand) == -1);
    assert(!PeStud_HandRoundClosed(&hand));
    assert(PeStud_HandOwed(&hand) == 0);
    assert(!PeStud_HandAdvance(&hand));
    assert(!PeStud_HandCheck(&hand));
    assert(!PeStud_HandFold(&hand));
    assert_conserved(&hand, 300);

    /* Third street: seat 0 has the lowest up card and brings in. */
    deal_street(&hand, &next_card);
    assert(hand.state.street == PE_STUD_STREET_THIRD);
    assert(PeStud_HandToAct(&hand) == 0);
    assert(!PeStud_HandRoundClosed(&hand));
    assert(PeStud_HandOwed(&hand) == 0);
    assert(hand.driver.round.bet == rules.bring_in);
    assert(hand.pot == 3 * rules.ante + rules.bring_in);
    assert(hand.stack[0] == 95 && hand.stack[1] == 98 && hand.stack[2] == 98);
    assert(hand.put_in[0] == 5 && hand.put_in[1] == 2 && hand.put_in[2] == 2);
    assert_conserved(&hand, 300);

    /* The bring-in seat completes, then the other two call the small bet. */
    assert(PeStud_HandComplete(&hand));
    assert(hand.driver.round.bet == rules.small_bet);
    assert(hand.driver.round.raises == 0);
    assert(PeStud_HandToAct(&hand) == 1);
    assert(PeStud_HandCall(&hand));
    assert(PeStud_HandToAct(&hand) == 2);
    assert(PeStud_HandCall(&hand));
    assert(PeStud_HandRoundClosed(&hand));
    assert(PeStud_HandToAct(&hand) == -1);
    assert(hand.pot == 36);
    for (seat = 0; seat < 3; ++seat)
    {
        assert(hand.stack[seat] == 88);
        assert(hand.put_in[seat] == 12);
        assert(hand.driver.committed[seat] == rules.small_bet);
    }
    assert_conserved(&hand, 300);

    /* A card cannot be dealt while the round is running. */
    assert(!PeStud_HandDealUp(&hand, 0, 40));

    assert(PeStud_HandAdvance(&hand));
    assert(hand.state.street == PE_STUD_STREET_FOURTH);
    assert(PeStud_HandToAct(&hand) == -1);
    assert(!PeStud_HandRoundClosed(&hand));
    assert(!PeStud_HandCheck(&hand));
    assert(hand.pot == 36 && stack_total(&hand) == 264);

    /* Fourth street: no open pair, so only the small bet is allowed. */
    deal_street(&hand, &next_card);
    assert(PeStud_HandToAct(&hand) >= 0);
    assert(hand.driver.round.unit == rules.small_bet);
    assert(!PeStud_HandBet(&hand, rules.big_bet));
    bet_call_round(&hand, rules.small_bet);
    assert(hand.pot == 66);
    for (seat = 0; seat < 3; ++seat) assert(hand.stack[seat] == 78);
    assert_conserved(&hand, 300);

    /* Fifth street uses the big bet. */
    next_street(&hand, &next_card);
    assert(hand.state.street == PE_STUD_STREET_FIFTH);
    assert(hand.driver.round.unit == rules.big_bet);
    bet_call_round(&hand, rules.big_bet);
    assert(hand.pot == 126);
    for (seat = 0; seat < 3; ++seat) assert(hand.stack[seat] == 58);
    assert_conserved(&hand, 300);

    /* Sixth street is checked around. */
    next_street(&hand, &next_card);
    assert(hand.state.street == PE_STUD_STREET_SIXTH);
    assert(hand.driver.round.unit == rules.big_bet);
    assert(check_round(&hand) == 3);
    assert(hand.pot == 126);
    for (seat = 0; seat < 3; ++seat) assert(hand.stack[seat] == 58);
    assert_conserved(&hand, 300);

    /* Seventh street deals down and runs the big bet. */
    next_street(&hand, &next_card);
    assert(hand.state.street == PE_STUD_STREET_SEVENTH);
    assert(hand.driver.round.unit == rules.big_bet);
    for (seat = 0; seat < 3; ++seat)
        assert(hand.state.n_up[seat] == 4 && hand.state.n_down[seat] == 3);
    bet_call_round(&hand, rules.big_bet);
    assert(hand.pot == 186);
    for (seat = 0; seat < 3; ++seat)
    {
        assert(hand.stack[seat] == 38);
        assert(hand.put_in[seat] == 62);
    }
    assert_conserved(&hand, 300);

    assert(PeStud_HandAdvance(&hand));
    assert(hand.state.street == PE_STUD_STREET_SHOWDOWN);
    assert(!PeStud_HandAdvance(&hand));
    assert(!PeStud_HandDealUp(&hand, 0, 49));
    assert(!PeStud_HandDealDown(&hand, 0, 49));
    assert(PeStud_HandToAct(&hand) == -1);
    assert(!PeStud_HandRoundClosed(&hand));
    assert(!PeStud_HandCheck(&hand));

    /* Seat 1 wins the whole pot. */
    assert(PeStud_HandShowdown(&hand, places));
    assert(hand.stack[0] == 38 && hand.stack[1] == 224 && hand.stack[2] == 38);
    assert(hand.pot == 0);
    assert(stack_total(&hand) == 300);
    assert(!PeStud_HandShowdown(&hand, places));
    puts("full Stud high hand: every street runs on one stack, pot 186");
}

static void test_full_razz_hand(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_hand_t hand;
    int64_t stacks[3] = {100, 100, 100};
    int places[3] = {2, 1, 3};
    int next_card = 0, seat;

    assert(PeStud_HandInit(&hand, 3, PE_STUD_GAME_RAZZ, 0, &rules, stacks));

    /* Razz brings in the highest up card, seat 2 with the ten. */
    deal_street(&hand, &next_card);
    assert(PeStud_HandToAct(&hand) == 2);
    assert(hand.pot == 3 * rules.ante + rules.bring_in);
    assert(hand.stack[2] == 95 && hand.stack[0] == 98 && hand.stack[1] == 98);

    assert(PeStud_HandComplete(&hand));
    while (PeStud_HandToAct(&hand) >= 0) assert(PeStud_HandCall(&hand));
    assert(PeStud_HandRoundClosed(&hand));
    assert(hand.pot == 36);
    for (seat = 0; seat < 3; ++seat) assert(hand.stack[seat] == 88);
    assert_conserved(&hand, 300);

    next_street(&hand, &next_card);
    assert(hand.state.street == PE_STUD_STREET_FOURTH);
    assert(check_round(&hand) == 3);

    next_street(&hand, &next_card);
    assert(hand.state.street == PE_STUD_STREET_FIFTH);
    bet_call_round(&hand, rules.big_bet);
    assert(hand.pot == 96);
    for (seat = 0; seat < 3; ++seat) assert(hand.stack[seat] == 68);
    assert_conserved(&hand, 300);

    next_street(&hand, &next_card);
    assert(hand.state.street == PE_STUD_STREET_SIXTH);
    assert(check_round(&hand) == 3);
    next_street(&hand, &next_card);
    assert(hand.state.street == PE_STUD_STREET_SEVENTH);
    assert(check_round(&hand) == 3);

    assert(PeStud_HandAdvance(&hand));
    assert(hand.state.street == PE_STUD_STREET_SHOWDOWN);
    assert(PeStud_HandShowdown(&hand, places));
    assert(hand.stack[0] == 68 && hand.stack[1] == 164 && hand.stack[2] == 68);
    assert(hand.pot == 0 && stack_total(&hand) == 300);
    puts("full Razz hand: the highest up card brings in and the big bet runs");
}

/* ------------------------------------------------------------------------- */
/* Side pots                                                                 */
/* ------------------------------------------------------------------------- */

/* The bring-in seat is short: its last chips make it all in for 4 in all,
 * while the other two seats put in 5. The main pot is 12 and the side pot 2. */
static void check_side_pot_game(pe_stud_game_t game, int short_wins)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_hand_t hand;
    int64_t stacks[3] = {100, 100, 100};
    int places[3];
    int bring_in = (game == PE_STUD_GAME_HIGH) ? 0 : 2;
    int short_seat = bring_in;
    int deeper1 = (short_seat + 1) % 3;
    int deeper2 = (short_seat + 2) % 3;
    int next_card = 0, actions = 0;
    int street;

    stacks[short_seat] = 4;
    assert(PeStud_HandInit(&hand, 3, game, 0, &rules, stacks));
    deal_street(&hand, &next_card);
    assert(PeStud_HandToAct(&hand) == deeper1);
    assert(hand.stack[short_seat] == 0);
    assert(hand.put_in[short_seat] == 4);
    assert(hand.driver.round.bet == rules.bring_in); /* a short bring-in does not lower it */
    assert(hand.pot == 3 * rules.ante + 2);
    assert_conserved(&hand, 204);

    /* The other two seats call the full bring-in. */
    while (PeStud_HandToAct(&hand) >= 0)
    {
        assert(PeStud_HandOwed(&hand) == rules.bring_in);
        assert(PeStud_HandCall(&hand));
        actions++;
    }
    assert(actions == 2);
    assert(PeStud_HandRoundClosed(&hand));
    assert(hand.pot == 14);
    assert(hand.put_in[short_seat] == 4);
    assert(hand.put_in[deeper1] == 5 && hand.put_in[deeper2] == 5);
    assert(hand.stack[deeper1] == 95 && hand.stack[deeper2] == 95);
    assert_conserved(&hand, 204);

    /* The all-in seat is still live and still takes every later card. */
    for (street = PE_STUD_STREET_FOURTH; street <= PE_STUD_STREET_SEVENTH; ++street)
    {
        assert(PeStud_HandAdvance(&hand));
        assert(hand.state.street == (pe_stud_street_t)street);
        assert(hand.state.folded[short_seat] == false);
        deal_street(&hand, &next_card);
        assert(hand.state.n_down[short_seat] >= 2);
        assert(check_round(&hand) == 2); /* the all-in seat is skipped */
        assert(hand.stack[short_seat] == 0);
        assert_conserved(&hand, 204);
    }

    assert(PeStud_HandAdvance(&hand));
    assert(hand.state.street == PE_STUD_STREET_SHOWDOWN);
    assert(hand.pot == 14);

    if (short_wins)
    {
        places[short_seat] = 1;
        places[deeper1] = 2;
        places[deeper2] = 3;
        assert(PeStud_HandShowdown(&hand, places));
        /* The short seat takes the 12 main pot, and the 2 side pot goes to
         * the better of the two seats that reached it. */
        assert(hand.stack[short_seat] == 12);
        assert(hand.stack[deeper1] == 97);
        assert(hand.stack[deeper2] == 95);
    }
    else
    {
        places[short_seat] = 3;
        places[deeper1] = 1;
        places[deeper2] = 2;
        assert(PeStud_HandShowdown(&hand, places));
        /* The short seat cannot reach the side pot and loses the main pot. */
        assert(hand.stack[short_seat] == 0);
        assert(hand.stack[deeper1] == 109);
        assert(hand.stack[deeper2] == 95);
    }
    assert(hand.pot == 0 && stack_total(&hand) == 204);
}

static void test_side_pots_both_games(void)
{
    check_side_pot_game(PE_STUD_GAME_HIGH, 1);
    check_side_pot_game(PE_STUD_GAME_HIGH, 0);
    check_side_pot_game(PE_STUD_GAME_RAZZ, 1);
    check_side_pot_game(PE_STUD_GAME_RAZZ, 0);
    puts("side pots: a short all-in seat takes the main pot, not the side pot above it");
}

/* ------------------------------------------------------------------------- */
/* Ties, dead money and folds                                                */
/* ------------------------------------------------------------------------- */

static void test_tied_pot_odd_chip(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_hand_t hand;
    int64_t stacks[3] = {100, 100, 100};
    int places[3] = {1, 3, 1};
    int next_card = 0, seat;

    assert(PeStud_HandInit(&hand, 3, PE_STUD_GAME_HIGH, 0, &rules, stacks));
    deal_street(&hand, &next_card);

    /* The bring-in seat checks; the other two call the bring-in. Each seat
     * puts in 2 ante plus 3, so the pot is 15 in one layer. */
    assert(PeStud_HandToAct(&hand) == 0);
    assert(PeStud_HandCheck(&hand));
    assert(PeStud_HandCall(&hand));
    assert(PeStud_HandCall(&hand));
    assert(PeStud_HandRoundClosed(&hand));
    assert(hand.pot == 15);
    for (seat = 0; seat < 3; ++seat)
    {
        assert(hand.stack[seat] == 95);
        assert(hand.put_in[seat] == 5);
    }
    assert_conserved(&hand, 300);

    for (int street = PE_STUD_STREET_FOURTH; street <= PE_STUD_STREET_SEVENTH; ++street)
    {
        next_street(&hand, &next_card);
        assert(hand.state.street == (pe_stud_street_t)street);
        assert(check_round(&hand) == 3);
    }
    assert(PeStud_HandAdvance(&hand));
    assert(hand.state.street == PE_STUD_STREET_SHOWDOWN);
    assert(hand.pot == 15);

    /* Seats 0 and 2 tie. Dealer 0, so the first tied seat clockwise from the
     * dealer is seat 2: it takes the odd chip, 8 against 7. */
    assert(PeStud_HandShowdown(&hand, places));
    assert(hand.stack[0] == 102);
    assert(hand.stack[1] == 95);
    assert(hand.stack[2] == 103);
    assert(hand.pot == 0 && stack_total(&hand) == 300);
    puts("tied pot: 15 splits 8 and 7, and the odd chip goes clockwise from the dealer");
}

static void test_folded_seat_dead_money(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_hand_t hand;
    int64_t stacks[3] = {100, 100, 100};
    int places[3] = {1, 1, 2}; /* folded seat 1 has the best place on paper */
    int next_card = 0;

    assert(PeStud_HandInit(&hand, 3, PE_STUD_GAME_HIGH, 0, &rules, stacks));
    deal_street(&hand, &next_card);
    assert(PeStud_HandToAct(&hand) == 0);

    /* Seat 0 completes, seat 1 folds with its ante, seat 2 calls. */
    assert(PeStud_HandComplete(&hand));
    assert(PeStud_HandToAct(&hand) == 1);
    assert(PeStud_HandFold(&hand));
    assert(hand.state.folded[1]);
    assert(PeStud_HandToAct(&hand) == 2);
    assert(PeStud_HandCall(&hand));
    assert(PeStud_HandRoundClosed(&hand));
    assert(hand.pot == 26);
    assert(hand.put_in[0] == 12 && hand.put_in[1] == 2 && hand.put_in[2] == 12);
    assert(hand.stack[0] == 88 && hand.stack[1] == 98 && hand.stack[2] == 88);
    assert_conserved(&hand, 300);

    /* The folded seat gets no later card and cannot act. */
    for (int street = PE_STUD_STREET_FOURTH; street <= PE_STUD_STREET_SEVENTH; ++street)
    {
        next_street(&hand, &next_card);
        assert(hand.state.street == (pe_stud_street_t)street);
        assert(check_round(&hand) == 2);
    }
    assert(PeStud_HandAdvance(&hand));
    assert(hand.state.street == PE_STUD_STREET_SHOWDOWN);
    assert(hand.state.n_up[1] == 1 && hand.state.n_down[1] == 2);
    assert(hand.pot == 26);

    /* Seat 0 wins the whole pot. The folded seat's ante and its place count
     * for nothing; it keeps the chips it did not pay. */
    assert(PeStud_HandShowdown(&hand, places));
    assert(hand.stack[0] == 114);
    assert(hand.stack[1] == 98);
    assert(hand.stack[2] == 88);
    assert(hand.pot == 0 && stack_total(&hand) == 300);
    puts("folded seat: its ante is dead money and its place wins nothing");
}

/* Heads-up: the bring-in seat folds before anyone calls. The other seat does
 * not match the bring-in, and the folded bring-in is dead money. */
static void test_bring_in_fold_heads_up(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_game_t games[3] = {PE_STUD_GAME_HIGH, PE_STUD_GAME_RAZZ, PE_STUD_GAME_HILO};
    int g;

    for (g = 0; g < 3; ++g)
    {
        pe_stud_hand_t hand;
        int64_t stacks[2] = {100, 100};
        int places[2] = {0, 0};
        int next_card = 0, bring_in, other;

        assert(PeStud_HandInit(&hand, 2, games[g], 0, &rules, stacks));
        deal_street(&hand, &next_card);
        bring_in = PeStud_HandToAct(&hand);
        assert(bring_in == 0 || bring_in == 1);
        other = 1 - bring_in;

        assert(PeStud_HandFold(&hand));
        assert(hand.state.folded[bring_in]);
        assert(PeStud_HandRoundClosed(&hand));
        assert(PeStud_HandToAct(&hand) == -1);
        assert(!PeStud_HandFold(&hand)); /* the last live seat cannot fold */
        assert(hand.stack[other] == 98); /* the ante only, no call */
        assert(hand.put_in[bring_in] == 5 && hand.put_in[other] == 2);
        assert(hand.pot == 7);
        assert_conserved(&hand, 200);

        assert(PeStud_HandAdvance(&hand));
        assert(hand.state.street == PE_STUD_STREET_SHOWDOWN);
        places[other] = 1;
        assert(PeStud_HandShowdown(&hand, places));
        assert(hand.stack[other] == 105);
        assert(hand.stack[bring_in] == 95);
        assert(hand.pot == 0 && stack_total(&hand) == 200);
    }
    puts("heads-up bring-in fold: the last live seat wins without a call (high, Razz, Hi/Lo)");
}

/* Heads-up: the bring-in seat is all-in for its ante, so it pays no bring-in.
 * The other seat still owes the bring-in and the hand runs to showdown. */
static void test_short_bring_in_heads_up(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_hand_t hand;
    int64_t stacks[2] = {2, 100};
    int places[2] = {1, 2};
    int next_card = 0;

    assert(PeStud_HandInit(&hand, 2, PE_STUD_GAME_HIGH, 0, &rules, stacks));
    deal_street(&hand, &next_card);
    assert(PeStud_HandToAct(&hand) == 1);
    assert(hand.stack[0] == 0 && hand.put_in[0] == 2);
    assert(PeStud_HandOwed(&hand) == rules.bring_in);
    assert(PeStud_HandCall(&hand));
    assert(PeStud_HandRoundClosed(&hand));
    assert(hand.pot == 7);
    assert_conserved(&hand, 102);

    for (int street = PE_STUD_STREET_FOURTH; street <= PE_STUD_STREET_SEVENTH; ++street)
    {
        next_street(&hand, &next_card);
        assert(hand.state.street == (pe_stud_street_t)street);
        assert(check_round(&hand) == 0); /* the all-in seat is skipped */
    }
    assert(PeStud_HandAdvance(&hand));
    assert(hand.state.street == PE_STUD_STREET_SHOWDOWN);
    assert(PeStud_HandShowdown(&hand, places));
    assert(hand.stack[0] == 4); /* the main pot it covered */
    assert(hand.stack[1] == 98); /* 95 left, and the 3 above the main pot */
    assert(hand.pot == 0 && stack_total(&hand) == 102);
    puts("short bring-in heads-up: the other seat calls, and the all-in seat wins the main pot");
}

/* Fourth street: an open pair lets the hand bet the big amount. */
static void test_open_pair_big_bet(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_hand_t hand;
    int64_t stacks[2] = {100, 100};

    assert(PeStud_HandInit(&hand, 2, PE_STUD_GAME_HIGH, 0, &rules, stacks));
    assert(PeStud_HandDealDown(&hand, 0, 0));
    assert(PeStud_HandDealDown(&hand, 0, 1));
    assert(PeStud_HandDealUp(&hand, 0, 5)); /* 7c */
    assert(PeStud_HandDealDown(&hand, 1, 2));
    assert(PeStud_HandDealDown(&hand, 1, 3));
    assert(PeStud_HandDealUp(&hand, 1, 7)); /* 9c */
    assert(PeStud_HandToAct(&hand) == 0); /* the 7 brings in */
    assert(PeStud_HandCheck(&hand));
    assert(PeStud_HandCall(&hand));
    assert(PeStud_HandRoundClosed(&hand));
    assert(hand.pot == 10);

    assert(PeStud_HandAdvance(&hand));
    assert(PeStud_HandDealUp(&hand, 0, 18)); /* 7d, an open pair */
    assert(PeStud_HandDealUp(&hand, 1, 9));
    assert(PeStud_OpenPair(&hand.state));
    assert(hand.driver.round.big_option);
    assert(PeStud_HandToAct(&hand) == 0);
    assert(PeStud_HandBet(&hand, rules.big_bet));
    assert(hand.driver.round.bet == rules.big_bet);
    assert(PeStud_HandOwed(&hand) == rules.big_bet);
    assert(PeStud_HandCall(&hand));
    assert(PeStud_HandRoundClosed(&hand));
    assert(hand.pot == 50);
    for (int seat = 0; seat < 2; ++seat)
    {
        assert(hand.stack[seat] == 75);
        assert(hand.put_in[seat] == 25);
    }
    assert_conserved(&hand, 200);
    puts("open pair: fourth street bets the big amount through the hand driver");
}

/* Three live seats tie. A folded seat paid only the ante, so its chips form a
 * low layer and the odd chips pass it by. */
static void test_three_way_tie_dead_money(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_hand_t hand;
    int64_t stacks[4] = {100, 100, 100, 100};
    int places[4] = {1, 1, 1, 1};
    int next_card = 0;

    assert(PeStud_HandInit(&hand, 4, PE_STUD_GAME_HIGH, 0, &rules, stacks));
    deal_street(&hand, &next_card);
    assert(PeStud_HandToAct(&hand) == 0); /* the 4 brings in */
    assert(PeStud_HandComplete(&hand));
    assert(PeStud_HandToAct(&hand) == 1);
    assert(PeStud_HandFold(&hand));
    assert(PeStud_HandCall(&hand));
    assert(PeStud_HandCall(&hand));
    assert(PeStud_HandRoundClosed(&hand));
    assert(hand.pot == 38);
    assert(hand.put_in[0] == 12 && hand.put_in[1] == 2);
    assert(hand.put_in[2] == 12 && hand.put_in[3] == 12);
    assert_conserved(&hand, 400);

    for (int street = PE_STUD_STREET_FOURTH; street <= PE_STUD_STREET_SEVENTH; ++street)
    {
        next_street(&hand, &next_card);
        assert(hand.state.street == (pe_stud_street_t)street);
        assert(check_round(&hand) == 3);
    }
    assert(PeStud_HandAdvance(&hand));
    assert(hand.state.street == PE_STUD_STREET_SHOWDOWN);
    assert(hand.pot == 38);

    /* The 8 of the ante layer splits 4, 2 and 2 from seat 2, past the folded
     * seat 1. The 30 above it splits 10 each. */
    assert(PeStud_HandShowdown(&hand, places));
    assert(hand.stack[0] == 100);
    assert(hand.stack[1] == 98);
    assert(hand.stack[2] == 102);
    assert(hand.stack[3] == 100);
    assert(hand.pot == 0 && stack_total(&hand) == 400);
    puts("three-way tie: the folded seat is passed over and every layer is paid");
}

/* A pile with no limit stays at the top of the stack after a win. */
static void test_unlimited_stack_pile(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_hand_t hand;
    int places[2] = {1, 2};
    int next_card = 0;

    assert(PeStud_HandInit(&hand, 2, PE_STUD_GAME_HIGH, 0, &rules, NULL));
    deal_street(&hand, &next_card);
    assert(PeStud_HandCheck(&hand));
    assert(PeStud_HandCall(&hand));
    assert(PeStud_HandRoundClosed(&hand));
    assert(hand.pot == 10);
    for (int street = PE_STUD_STREET_FOURTH; street <= PE_STUD_STREET_SEVENTH; ++street)
    {
        next_street(&hand, &next_card);
        assert(hand.state.street == (pe_stud_street_t)street);
        assert(check_round(&hand) == 2);
    }
    assert(PeStud_HandAdvance(&hand));
    assert(hand.state.street == PE_STUD_STREET_SHOWDOWN);
    assert(PeStud_HandShowdown(&hand, places));
    assert(hand.stack[0] == INT64_MAX);
    assert(hand.stack[1] == INT64_MAX - 5);
    assert(hand.pot == 0);
    puts("unlimited stack: a win stays at the top of the pile");
}

/* ------------------------------------------------------------------------- */
/* Refusals                                                                  */
/* ------------------------------------------------------------------------- */

static void test_init_and_deal_refusals(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_betting_rules_t bad;
    pe_stud_hand_t hand;
    int64_t stacks[3] = {100, 100, 100};
    int64_t negative[2] = {100, -1};
    int places[2] = {1, 2};
    int next_card;

    assert(!PeStud_HandInit(NULL, 2, PE_STUD_GAME_HIGH, 0, &rules, stacks));
    assert(!PeStud_HandInit(&hand, 1, PE_STUD_GAME_HIGH, 0, &rules, stacks));
    assert(!PeStud_HandInit(&hand, 9, PE_STUD_GAME_HIGH, 0, &rules, stacks));
    assert(!PeStud_HandInit(&hand, 2, (pe_stud_game_t)7, 0, &rules, stacks));
    assert(!PeStud_HandInit(&hand, 2, PE_STUD_GAME_HIGH, 0, NULL, stacks));
    assert(!PeStud_HandInit(&hand, 2, PE_STUD_GAME_HIGH, 0, &rules, negative));
    bad = rules;
    bad.small_bet = 0;
    assert(!PeStud_HandInit(&hand, 2, PE_STUD_GAME_HIGH, 0, &bad, stacks));
    bad = rules;
    bad.ante = -1;
    assert(!PeStud_HandInit(&hand, 2, PE_STUD_GAME_HIGH, 0, &bad, stacks));

    /* The dealer wraps, and NULL stacks are unlimited. */
    assert(PeStud_HandInit(&hand, 2, PE_STUD_GAME_HIGH, 5, &rules, NULL));
    assert(hand.state.dealer == 1);
    assert(hand.stack[0] == PE_STUD_STACK_UNLIMITED);
    assert(hand.stack[1] == PE_STUD_STACK_UNLIMITED);
    assert(PeStud_HandToAct(&hand) == -1);
    assert(!PeStud_HandRoundClosed(&hand));
    assert(PeStud_HandOwed(&hand) == 0);
    assert(!PeStud_HandCheck(&hand));
    assert(!PeStud_HandCall(&hand));
    assert(!PeStud_HandBet(&hand, rules.small_bet));
    assert(!PeStud_HandComplete(&hand));
    assert(!PeStud_HandRaise(&hand, rules.small_bet));
    assert(!PeStud_HandFold(&hand));
    assert(!PeStud_HandAdvance(&hand));

    /* Cards are checked: a repeat, a card outside the deck, and a bad seat. */
    assert(PeStud_HandDealDown(&hand, 0, 0));
    assert(!PeStud_HandDealDown(&hand, 0, 0));
    assert(!PeStud_HandDealDown(&hand, 0, -1));
    assert(!PeStud_HandDealDown(&hand, 0, 52));
    assert(!PeStud_HandDealUp(&hand, 2, 1));
    assert(!PeStud_HandDealDown(&hand, -1, 1));

    /* Finish third street, complete its round, and reach fourth street. */
    assert(PeStud_HandInit(&hand, 2, PE_STUD_GAME_HIGH, 0, &rules, stacks));
    next_card = 0;
    deal_street(&hand, &next_card);
    assert(PeStud_HandToAct(&hand) >= 0);
    assert(!PeStud_HandDealDown(&hand, 0, 40)); /* betting is running */
    assert(PeStud_HandComplete(&hand));
    while (PeStud_HandToAct(&hand) >= 0) assert(PeStud_HandCall(&hand));
    assert(PeStud_HandRoundClosed(&hand));
    assert(PeStud_HandToAct(&hand) == -1);
    assert(!PeStud_HandCheck(&hand));
    assert(!PeStud_HandCall(&hand));
    assert(!PeStud_HandBet(&hand, rules.small_bet));
    assert(!PeStud_HandRaise(&hand, rules.small_bet));
    assert(!PeStud_HandFold(&hand));
    assert(PeStud_HandAdvance(&hand));
    assert(hand.state.street == PE_STUD_STREET_FOURTH);
    assert(!PeStud_HandAdvance(&hand)); /* waiting for cards */
    assert(!PeStud_HandCheck(&hand));
    assert(!PeStud_HandShowdown(&hand, places));

    deal_street(&hand, &next_card);
    assert(PeStud_HandToAct(&hand) >= 0);
    assert(!PeStud_HandComplete(&hand)); /* no bring-in on fourth street */
    assert(!PeStud_HandBet(&hand, rules.big_bet)); /* no open pair */
    puts("refusals: invalid hands, repeated cards and calls outside a round");
}

static void test_showdown_refusals_and_empty_pot(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_hand_t hand;
    int64_t stacks[2] = {100, 100};
    int places[2] = {1, 2};
    int next_card = 0;

    assert(PeStud_HandInit(&hand, 2, PE_STUD_GAME_HIGH, 0, &rules, stacks));
    deal_street(&hand, &next_card);
    assert(!PeStud_HandShowdown(&hand, places)); /* not at the showdown */

    assert(PeStud_HandComplete(&hand));
    assert(PeStud_HandCall(&hand));
    assert(PeStud_HandRoundClosed(&hand));
    for (int street = PE_STUD_STREET_FOURTH; street <= PE_STUD_STREET_SEVENTH; ++street)
    {
        next_street(&hand, &next_card);
        assert(hand.state.street == (pe_stud_street_t)street);
        assert(check_round(&hand) == 2);
    }
    assert(PeStud_HandAdvance(&hand));
    assert(hand.state.street == PE_STUD_STREET_SHOWDOWN);
    assert(hand.pot > 0);

    assert(!PeStud_HandShowdown(NULL, places));
    assert(!PeStud_HandShowdown(&hand, NULL));
    places[0] = 0;
    assert(!PeStud_HandShowdown(&hand, places)); /* a live seat needs a place */
    assert(hand.pot > 0 && stack_total(&hand) + hand.pot == 200);
    places[0] = 1;
    assert(PeStud_HandShowdown(&hand, places));
    assert(hand.pot == 0);
    assert(!PeStud_HandShowdown(&hand, places)); /* the pot is paid once */

    /* Two seats with no chips put nothing in, so there is no pot to pay. */
    {
        int64_t empty[2] = {0, 0};

        assert(PeStud_HandInit(&hand, 2, PE_STUD_GAME_HIGH, 0, &rules, empty));
        next_card = 0;
        while (hand.state.street != PE_STUD_STREET_SHOWDOWN)
        {
            deal_street(&hand, &next_card);
            assert(PeStud_HandRoundClosed(&hand));
            assert(PeStud_HandAdvance(&hand));
        }
        assert(hand.pot == 0);
        assert(!PeStud_HandShowdown(&hand, places));
    }
    puts("showdown refusals: wrong street, no places, no pot, and one payout");
}

/* ------------------------------------------------------------------------- */
/* Gates and random hands                                                    */
/* ------------------------------------------------------------------------- */

/* The fixture marks the whole-hand gates of all Stud games as tested. */
static void test_gate_status(void)
{
    static const char *const games[4] = {"7stud_high", "razz", "7stud_hilo8",
                                        "7stud_hilo_noqual"};
    int g;

    for (g = 0; g < 4; ++g)
    {
        int found = 0, i;

        for (i = 0; i < PE_STREET_GATE_GAME_COUNT; ++i)
        {
            const pe_street_gate_game_t *game = &PE_STREET_GATE_GAMES[i];
            int j;

            if (strcmp(game->id, games[g]) != 0) continue;
            for (j = 0; j < game->gate_count; ++j)
            {
                const char *dot = strchr(game->gate_ids[j], '.');
                assert(dot != NULL);
                if (strcmp(dot + 1, "whole_hand") == 0)
                {
                    assert(strcmp(game->gate_status[j], "tested") == 0);
                    found++;
                }
            }
        }
        assert(found == 1);
    }
    puts("fixture marks the whole-hand gate as tested for 7-stud, Razz and Stud Hi/Lo");
}

/* Independent layering of the pot, written from the rules. */
static void ref_showdown(const int64_t before[MAX_SEATS],
                         const int64_t put_in[MAX_SEATS],
                         const int folded[MAX_SEATS], const int *places,
                         int seats, int dealer, int64_t out[MAX_SEATS])
{
    int64_t level = 0;
    int seat;

    for (seat = 0; seat < seats; ++seat) out[seat] = before[seat];
    for (;;)
    {
        int64_t next = INT64_MAX, layer, share, odd;
        int payers = 0, best = 0, ties = 0, given = 0, offset;
        int reached = 1;

        for (seat = 0; seat < seats; ++seat)
            if (put_in[seat] > level && put_in[seat] < next) next = put_in[seat];
        if (next == INT64_MAX) break;
        for (seat = 0; seat < seats; ++seat)
            if (put_in[seat] >= next) payers++;
        layer = (next - level) * payers;
        level = next;

        for (int pass = 0; pass < 2 && ties == 0; ++pass)
        {
            if (pass == 1) reached = 0;
            for (seat = 0; seat < seats; ++seat)
            {
                if (folded[seat]) continue;
                if (pass == 0 && put_in[seat] < level) continue;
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
        assert(best > 0);

        share = layer / ties;
        odd = layer % ties;
        for (offset = 1; offset <= seats; ++offset)
        {
            seat = (dealer + offset) % seats;
            if (folded[seat] || places[seat] != best) continue;
            if (reached && put_in[seat] < level) continue;
            out[seat] += share + ((given == 0) ? odd : 0);
            given++;
        }
    }
}

static void test_random_hands(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();

    for (int trial = 0; trial < 200; ++trial)
    {
        pe_stud_hand_t hand;
        int64_t stacks[MAX_SEATS], before[MAX_SEATS], expected[MAX_SEATS];
        int places[MAX_SEATS] = {0};
        int folded[MAX_SEATS];
        int64_t initial = 0, total = 0;
        int seats = 2 + (int)(next_rand() % 6u); /* 2..7: an eight-seat hand needs 56 cards */
        unsigned game_pick = next_rand() % 3u;
        pe_stud_game_t game = (game_pick == 1u) ? PE_STUD_GAME_RAZZ :
                              (game_pick == 2u) ? PE_STUD_GAME_HILO :
                                                   PE_STUD_GAME_HIGH;
        int dealer = (int)(next_rand() % (unsigned)seats);
        int next_card = 0, seat;

        for (seat = 0; seat < seats; ++seat)
        {
            stacks[seat] = 1 + (int64_t)(next_rand() % 200u);
            initial += stacks[seat];
        }
        assert(PeStud_HandInit(&hand, seats, game, dealer, &rules, stacks));
        assert_conserved(&hand, initial);

        while (hand.state.street != PE_STUD_STREET_SHOWDOWN)
        {
            int street = hand.state.street;
            int steps = 0;

            assert(!hand.round_active);
            deal_street(&hand, &next_card);
            assert(hand.round_active);
            assert(PeStud_HandToAct(&hand) >= 0 || PeStud_HandRoundClosed(&hand));

            while (PeStud_HandToAct(&hand) >= 0 && steps++ < 512)
            {
                int actor = PeStud_HandToAct(&hand);
                unsigned choice = next_rand() % 100u;
                int acted = 0;

                assert(actor >= 0 && actor < seats);
                assert(!hand.state.folded[actor]);
                assert(hand.stack[actor] > 0);

                if (choice < 8)
                {
                    acted = PeStud_HandFold(&hand);
                }
                else if (PeStud_HandOwed(&hand) > 0)
                {
                    if (choice >= 80 && hand.driver.round.increment > 0)
                        acted = PeStud_HandRaise(&hand, hand.driver.round.increment);
                    if (!acted) acted = PeStud_HandCall(&hand);
                }
                else
                {
                    int64_t unit = hand.driver.round.unit;

                    if (street == PE_STUD_STREET_THIRD &&
                        hand.driver.round.increment == 0)
                    {
                        if (choice >= 50) acted = PeStud_HandComplete(&hand);
                        if (!acted) acted = PeStud_HandCheck(&hand);
                    }
                    else if (hand.driver.round.increment == 0)
                    {
                        if (choice >= 40) acted = PeStud_HandBet(&hand, unit);
                        if (!acted) acted = PeStud_HandCheck(&hand);
                    }
                    else
                    {
                        acted = PeStud_HandCheck(&hand);
                    }
                }
                assert(acted);
                assert_conserved(&hand, initial);
                for (seat = 0; seat < seats; ++seat)
                    assert(hand.state.folded[seat] == !hand.driver.live[seat]);
            }
            assert(steps < 512);
            assert(PeStud_HandToAct(&hand) == -1);
            assert(PeStud_HandRoundClosed(&hand));
            assert_conserved(&hand, initial);

            assert(PeStud_HandAdvance(&hand));
            if (live_count(&hand) < 2 || street == PE_STUD_STREET_SEVENTH)
                assert(hand.state.street == PE_STUD_STREET_SHOWDOWN);
            else
                assert(hand.state.street == (pe_stud_street_t)(street + 1));
        }

        assert(hand.state.street == PE_STUD_STREET_SHOWDOWN);
        assert(live_count(&hand) >= 1);
        assert(hand.pot > 0);
        for (seat = 0; seat < seats; ++seat)
        {
            before[seat] = hand.stack[seat];
            folded[seat] = hand.state.folded[seat] ? 1 : 0;
            places[seat] = folded[seat] ? 0 : 1 + (int)(next_rand() % 3u);
        }
        ref_showdown(before, hand.put_in, folded, places, seats,
                     hand.state.dealer, expected);

        assert(PeStud_HandShowdown(&hand, places));
        for (seat = 0; seat < seats; ++seat)
        {
            assert(hand.stack[seat] == expected[seat]);
            total += hand.stack[seat];
        }
        assert(hand.pot == 0);
        assert(total == initial);
        assert(!PeStud_HandShowdown(&hand, places));
    }
    puts("random: 200 whole hands conserve every chip and pay side pots as the reference says");
}

int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    test_full_stud_high_hand();
    test_full_razz_hand();
    test_side_pots_both_games();
    test_tied_pot_odd_chip();
    test_folded_seat_dead_money();
    test_bring_in_fold_heads_up();
    test_short_bring_in_heads_up();
    test_open_pair_big_bet();
    test_three_way_tie_dead_money();
    test_unlimited_stack_pile();
    test_init_and_deal_refusals();
    test_showdown_refusals_and_empty_pot();
    test_gate_status();
    test_random_hands();
    puts("stud hand tests passed");
    return 0;
}
