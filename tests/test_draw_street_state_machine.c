/*
 * Draw street machine: Badugi, 2-7 triple draw, A-5 triple draw, 2-7 single
 * draw and 5-card draw high. Issue #534.
 *
 * The reference in this file is written from the rules and does not call the
 * code it checks for the expected values. A triple draw hand walks the three
 * draw rounds and closes each of the four betting rounds. A single draw hand
 * walks one draw round and two betting rounds.
 */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include <poker_eval/engine/draw_streets.h>

#include "fixtures/stud_draw_street_gates.h"

static const char *const expected_steps[PE_DRAW_STEP_COUNT] = {
    "deal", "bet1", "draw1", "bet2", "draw2", "bet3", "draw3", "bet4",
    "showdown"
};

/* Deal a whole hand from the low cards, in order, so the deal order is
 * readable: card n goes to the n-th seat in the deal order. */
static void deal_all(pe_draw_hand_t *hand)
{
    int total = hand->seats * hand->hand_size;
    int card;

    for (card = 0; card < total; card++)
        assert(PeDraw_HandDeal(hand, card));
    assert(PeDraw_HandDealSeat(hand) == -1);
}

/* Close a betting round with checks. Returns the number of actions taken. */
static int check_round(pe_draw_hand_t *hand)
{
    int actions = 0;

    while (PeDraw_HandToAct(hand) >= 0)
    {
        assert(PeDraw_HandOwed(hand) == 0);
        assert(PeDraw_HandCheck(hand));
        actions++;
        assert(actions <= PE_DRAW_MAX_SEATS);
    }
    assert(PeDraw_HandRoundClosed(hand));
    return actions;
}

/* Open a betting round with a bet, then call it around. */
static void bet_and_call_round(pe_draw_hand_t *hand)
{
    int actions = 0;

    assert(PeDraw_HandToAct(hand) >= 0);
    assert(PeDraw_HandOwed(hand) == 0);
    assert(PeDraw_HandBet(hand));
    while (PeDraw_HandToAct(hand) >= 0)
    {
        assert(PeDraw_HandCall(hand));
        actions++;
        assert(actions <= PE_DRAW_MAX_SEATS);
    }
    assert(PeDraw_HandRoundClosed(hand));
}

/* Stand pat and check every round, up to the showdown. */
static void stand_pat_to_showdown(pe_draw_hand_t *hand)
{
    while (hand->step != PE_DRAW_STEP_SHOWDOWN)
    {
        if (PeDraw_StepIsDraw(hand->step))
        {
            while (PeDraw_HandDrawSeat(hand) >= 0)
                assert(PeDraw_HandDiscard(hand, MASK_EMPTY));
        }
        else if (PeDraw_HandToAct(hand) >= 0)
        {
            check_round(hand);
        }
        assert(PeDraw_HandAdvance(hand));
    }
}

static mask_t card_mask(int card)
{
    return mask_set(MASK_EMPTY, card);
}

/* The `count` lowest cards of a hand. */
static mask_t first_cards(mask_t hand, int count)
{
    mask_t out = MASK_EMPTY;

    while (count > 0)
    {
        int card = mask_first_set(hand & ~out);
        if (card < 0) break;
        out = mask_set(out, card);
        count--;
    }
    return out;
}

static void test_step_shape(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    int step;

    assert(PeDraw_HandCards(PE_DRAW_BADUGI) == 4);
    assert(PeDraw_HandCards(PE_DRAW_TRIPLE_DRAW_27) == 5);
    assert(PeDraw_HandCards(PE_DRAW_SINGLE_DRAW_27) == 5);
    assert(PeDraw_HandCards(PE_DRAW_SINGLE_DRAW_HIGH) == 5);
    assert(PeDraw_HandCards(PE_DRAW_TRIPLE_DRAW_A5) == 5);
    assert(PeDraw_HandCards((pe_draw_variant_t)7) == 0);

    for (step = 0; step < PE_DRAW_STEP_COUNT; step++)
        assert(strcmp(PeDraw_StepName((pe_draw_step_t)step),
                      expected_steps[step]) == 0);
    assert(strcmp(PeDraw_StepName((pe_draw_step_t)99), "invalid") == 0);

    /* Four betting rounds: small, small, big, big. Three draw rounds. */
    assert(PeDraw_StepBet(PE_DRAW_STEP_DEAL, &rules) == 0);
    assert(PeDraw_StepBet(PE_DRAW_STEP_BET1, &rules) == rules.small_bet);
    assert(PeDraw_StepBet(PE_DRAW_STEP_DRAW1, &rules) == 0);
    assert(PeDraw_StepBet(PE_DRAW_STEP_BET2, &rules) == rules.small_bet);
    assert(PeDraw_StepBet(PE_DRAW_STEP_DRAW2, &rules) == 0);
    assert(PeDraw_StepBet(PE_DRAW_STEP_BET3, &rules) == rules.big_bet);
    assert(PeDraw_StepBet(PE_DRAW_STEP_DRAW3, &rules) == 0);
    assert(PeDraw_StepBet(PE_DRAW_STEP_BET4, &rules) == rules.big_bet);
    assert(PeDraw_StepBet(PE_DRAW_STEP_SHOWDOWN, &rules) == 0);
    assert(PeDraw_StepBet(PE_DRAW_STEP_BET1, NULL) == 0);

    /* 2-7 single draw: small bet before the draw, big bet after the draw. */
    assert(PeDraw_StepBetForVariant(PE_DRAW_STEP_BET1,
                                    PE_DRAW_SINGLE_DRAW_27, &rules) ==
           rules.small_bet);
    assert(PeDraw_StepBetForVariant(PE_DRAW_STEP_BET2,
                                    PE_DRAW_SINGLE_DRAW_27, &rules) ==
           rules.big_bet);
    assert(PeDraw_StepBetForVariant(PE_DRAW_STEP_BET2,
                                    PE_DRAW_SINGLE_DRAW_HIGH, &rules) ==
           rules.big_bet);
    assert(PeDraw_StepBetForVariant(PE_DRAW_STEP_BET2,
                                    PE_DRAW_TRIPLE_DRAW_27, &rules) ==
           rules.small_bet);
    assert(PeDraw_StepBetForVariant(PE_DRAW_STEP_BET2,
                                    PE_DRAW_SINGLE_DRAW_27, NULL) == 0);

    assert(!PeDraw_StepIsBet(PE_DRAW_STEP_DEAL));
    assert(PeDraw_StepIsBet(PE_DRAW_STEP_BET4));
    assert(!PeDraw_StepIsBet(PE_DRAW_STEP_DRAW3));
    assert(PeDraw_StepIsDraw(PE_DRAW_STEP_DRAW1));
    assert(PeDraw_StepIsDraw(PE_DRAW_STEP_DRAW3));
    assert(!PeDraw_StepIsDraw(PE_DRAW_STEP_BET4));
    assert(!PeDraw_StepIsDraw(PE_DRAW_STEP_SHOWDOWN));
    puts("draw step shape: 4 betting rounds and 3 draw rounds");
}

/* The blinds are posted before bet1, and bet1 starts on the seat after the big
 * blind, not on the seat after the button. */
static void test_blinds(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    pe_draw_hand_t hand;
    int seat;

    /* Four seats: the button is 0, the small blind 1, the big blind 2, and the
     * first seat to act is 3. The seat after the button is 1, so a rule that
     * started there would fail. */
    assert(PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 4, 0, &rules, NULL));
    deal_all(&hand);
    assert(hand.step == PE_DRAW_STEP_BET1);
    assert(hand.committed[1] == rules.small_blind);
    assert(hand.committed[2] == rules.big_blind);
    assert(hand.committed[0] == 0);
    assert(hand.committed[3] == 0);
    assert(hand.bet == rules.big_blind);
    assert(hand.unit == rules.small_bet);
    assert(hand.pot == rules.small_blind + rules.big_blind);
    assert(PeDraw_HandToAct(&hand) == 3);
    for (seat = 0; seat < 4; seat++) assert(!hand.acted[seat]);

    /* Three calls bring the pot to four big blinds, then the big blind has
     * the option and checks. */
    assert(PeDraw_HandCall(&hand));
    assert(PeDraw_HandToAct(&hand) == 0);
    assert(PeDraw_HandCall(&hand));
    assert(PeDraw_HandToAct(&hand) == 1);
    assert(PeDraw_HandCall(&hand));
    assert(PeDraw_HandToAct(&hand) == 2);
    assert(PeDraw_HandOwed(&hand) == 0);
    assert(PeDraw_HandCheck(&hand));
    assert(PeDraw_HandRoundClosed(&hand));
    assert(hand.pot == 4 * rules.big_blind);

    /* bet2 posts no blind: it starts after the button with no money in. */
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_DRAW1);
    for (seat = 0; seat < 4; seat++)
    {
        assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    }
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_BET2);
    for (seat = 0; seat < 4; seat++) assert(hand.committed[seat] == 0);
    assert(hand.bet == 0);
    assert(PeDraw_HandToAct(&hand) == 1);
    assert(hand.pot == 4 * rules.big_blind); /* no second blind */

    /* Two seats: the button posts the small blind and acts first. */
    assert(PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 2, 1, &rules, NULL));
    deal_all(&hand);
    assert(hand.committed[1] == rules.small_blind);
    assert(hand.committed[0] == rules.big_blind);
    assert(hand.pot == rules.small_blind + rules.big_blind);
    assert(PeDraw_HandToAct(&hand) == 1);
    assert(PeDraw_HandOwed(&hand) == rules.small_blind);
    puts("blinds: small 5 and big 10 before bet1, action after the big blind");
}

/* Walk a whole three-handed Badugi hand: deal, four closed betting rounds and
 * three draw rounds, then the showdown. */
static void test_full_badugi_hand(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    pe_draw_hand_t hand;
    int seat, i;

    assert(PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 3, 0, &rules, NULL));
    assert(hand.step == PE_DRAW_STEP_DEAL);
    assert(hand.hand_size == 4);
    assert(PeDraw_HandDealSeat(&hand) == 1);
    assert(PeDraw_HandToAct(&hand) == -1);
    /* The deal opens bet1 by itself, so there is no step to advance to. */
    assert(!PeDraw_HandAdvance(&hand));
    /* No draw round has started, so there is no draw count to read. */
    assert(PeDraw_HandRoundDraws(&hand, 0) == -1);
    deal_all(&hand);

    /* The deal goes one card at a time from the seat left of the button. */
    for (seat = 0; seat < 3; seat++) assert(mask_popcount(hand.hand[seat]) == 4);
    assert(!mask_is_set(hand.hand[1], 1)); /* card 1 went to seat 2 */
    assert(mask_is_set(hand.hand[2], 1));

    /* Round 1: the blinds are in, and the big blind counts as the bet. */
    assert(hand.step == PE_DRAW_STEP_BET1);
    assert(hand.unit == rules.small_bet);
    assert(hand.committed[1] == rules.small_blind);
    assert(hand.committed[2] == rules.big_blind);
    assert(hand.bet == rules.big_blind);
    assert(hand.pot == rules.small_blind + rules.big_blind);
    /* The action starts after the big blind, which is the button here. */
    assert(PeDraw_HandToAct(&hand) == 0);
    assert(!PeDraw_HandBet(&hand));
    assert(PeDraw_HandCall(&hand)); /* seat 0 calls the big blind */
    assert(PeDraw_HandToAct(&hand) == 1);
    assert(PeDraw_HandCall(&hand)); /* the small blind completes */
    assert(PeDraw_HandToAct(&hand) == 2);
    assert(PeDraw_HandCheck(&hand)); /* the big blind checks its option */
    assert(PeDraw_HandRoundClosed(&hand));
    assert(hand.pot == 3 * rules.small_bet);
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_DRAW1);

    /* Draw 1: one card each, clockwise from the seat left of the button. */
    assert(PeDraw_HandDrawSeat(&hand) == 1);
    for (seat = 0; seat < 3; seat++)
        assert(PeDraw_HandRoundDraws(&hand, seat) == -1); /* none has drawn */
    for (i = 0; i < 3; i++)
    {
        int seat_to_draw = PeDraw_HandDrawSeat(&hand);
        mask_t hand_before = hand.hand[seat_to_draw];
        int first = mask_first_set(hand_before);
        assert(PeDraw_HandRoundDraws(&hand, seat_to_draw) == -1);
        assert(PeDraw_HandDiscard(&hand, card_mask(first)));
        assert(PeDraw_HandPendingDiscard(&hand) == card_mask(first));
        assert(PeDraw_HandReplace(&hand, card_mask(20 + i)));
        assert(mask_popcount(hand.hand[seat_to_draw]) == 4);
        assert(hand.draws[seat_to_draw] == 1);
        assert(PeDraw_HandRoundDraws(&hand, seat_to_draw) == 1);
    }
    assert(PeDraw_HandDrawSeat(&hand) == -1);
    for (seat = 0; seat < 3; seat++) assert(PeDraw_HandRoundDraws(&hand, seat) == 1);
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_BET2);
    assert(hand.unit == rules.small_bet);
    bet_and_call_round(&hand);
    assert(hand.pot == 6 * rules.small_bet);
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_DRAW2);

    /* Draw 2: everybody stands pat. The round count goes back to zero, the
     * total keeps what the hand already drew. */
    for (i = 0; i < 3; i++)
    {
        assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
        assert(PeDraw_HandPendingDiscard(&hand) == MASK_EMPTY);
    }
    for (seat = 0; seat < 3; seat++)
    {
        assert(PeDraw_HandRoundDraws(&hand, seat) == 0);
        assert(hand.draws[seat] == 1);
    }
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_BET3);
    assert(hand.unit == rules.big_bet);
    bet_and_call_round(&hand);
    assert(hand.pot == 6 * rules.small_bet + 3 * rules.big_bet);
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_DRAW3);

    /* Draw 3: one seat throws two cards, the others stand pat. */
    {
        int seat_to_draw = PeDraw_HandDrawSeat(&hand);
        mask_t before = hand.hand[seat_to_draw];
        int first = mask_first_set(before);
        int second = mask_first_set(before & ~card_mask(first));
        mask_t discard = card_mask(first) | card_mask(second);
        assert(PeDraw_HandDiscard(&hand, discard));
        assert(PeDraw_HandReplace(&hand, card_mask(23) | card_mask(24)));
        assert(hand.draws[seat_to_draw] == 3);
        assert(PeDraw_HandRoundDraws(&hand, seat_to_draw) == 2);
        assert(mask_popcount(hand.hand[seat_to_draw]) == 4);
    }
    assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    /* The other two seats drew nothing on this round. */
    for (seat = 0; seat < 3; seat++)
    {
        if (hand.draws[seat] == 3)
            assert(PeDraw_HandRoundDraws(&hand, seat) == 2);
        else
            assert(PeDraw_HandRoundDraws(&hand, seat) == 0);
    }
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_BET4);
    bet_and_call_round(&hand);
    assert(hand.pot == 6 * rules.small_bet + 6 * rules.big_bet);

    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_SHOWDOWN);
    assert(!PeDraw_HandAdvance(&hand));

    /* Each seat kept a four-card hand, and no card sits in two hands. */
    for (seat = 0; seat < 3; seat++)
        assert(mask_popcount(hand.hand[seat]) == 4);
    assert(!mask_intersects(hand.hand[0], hand.hand[1]));
    assert(!mask_intersects(hand.hand[0], hand.hand[2]));
    assert(!mask_intersects(hand.hand[1], hand.hand[2]));
    assert(hand.pot == 180);
    puts("full badugi hand: 4 rounds closed with a bet and two calls, pot 180");
}

static void test_27_bet_and_raise(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    pe_draw_hand_t hand;
    int seat;

    assert(PeDraw_HandInit(&hand, PE_DRAW_TRIPLE_DRAW_27, 2, 0, &rules, NULL));
    assert(hand.hand_size == 5);
    deal_all(&hand);
    assert(hand.step == PE_DRAW_STEP_BET1);
    /* Two seats: the button posts the small blind, so the button acts first. */
    assert(hand.committed[0] == rules.small_blind);
    assert(hand.committed[1] == rules.big_blind);
    assert(hand.bet == rules.big_blind);
    assert(hand.pot == rules.small_blind + rules.big_blind);
    assert(PeDraw_HandToAct(&hand) == 0);
    assert(PeDraw_HandOwed(&hand) == rules.small_blind);
    /* The big blind is the opening bet, so a plain bet is refused. */
    assert(!PeDraw_HandBet(&hand));
    assert(!PeDraw_HandCheck(&hand)); /* it owes the small blind */

    assert(PeDraw_HandRaise(&hand)); /* the small blind raises to two bets */
    assert(hand.bet == 2 * rules.small_bet);
    assert(hand.raises == 1);
    /* The raise adds the call plus the unit: 15, so the pot holds three units. */
    assert(hand.pot == 3 * rules.small_bet);
    assert(PeDraw_HandToAct(&hand) == 1);
    assert(PeDraw_HandOwed(&hand) == rules.small_bet);
    assert(PeDraw_HandRaise(&hand)); /* the big blind re-raises */
    assert(hand.bet == 3 * rules.small_bet);
    assert(hand.raises == 2);
    assert(PeDraw_HandToAct(&hand) == 0);
    assert(PeDraw_HandCall(&hand));
    assert(PeDraw_HandRoundClosed(&hand));
    for (seat = 0; seat < 2; seat++)
    {
        assert(hand.committed[seat] == 3 * rules.small_bet);
        assert(hand.acted[seat]);
    }
    assert(!PeDraw_HandCall(&hand));
    assert(!PeDraw_HandBet(&hand));

    /* A cap of one raise: the second raise is refused, the call closes. */
    rules.raise_cap = 1;
    assert(PeDraw_HandInit(&hand, PE_DRAW_TRIPLE_DRAW_27, 2, 0, &rules, NULL));
    deal_all(&hand);
    assert(PeDraw_HandRaise(&hand));
    assert(!PeDraw_HandRaise(&hand));
    assert(hand.raises == 1);
    assert(PeDraw_HandCall(&hand));
    assert(PeDraw_HandRoundClosed(&hand));
    puts("27 betting: blind, raise, call, and the cap refuses a second raise");
}

static void test_a5_triple_draw_hand(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    pe_draw_hand_t hand;
    int seat;

    assert(PeDraw_HandInit(&hand, PE_DRAW_TRIPLE_DRAW_A5, 2, 0, &rules, NULL));
    assert(hand.hand_size == 5);
    deal_all(&hand);
    assert(hand.step == PE_DRAW_STEP_BET1);
    assert(PeDraw_HandCall(&hand));
    assert(PeDraw_HandCheck(&hand));
    assert(PeDraw_HandRoundClosed(&hand));
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_DRAW1);
    while (PeDraw_HandDrawSeat(&hand) >= 0)
        assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_BET2);

    stand_pat_to_showdown(&hand);
    assert(hand.step == PE_DRAW_STEP_SHOWDOWN);
    for (seat = 0; seat < 2; seat++)
        assert(mask_popcount(hand.hand[seat]) == 5);
    assert(!mask_intersects(hand.hand[0], hand.hand[1]));
    puts("A-5 triple draw hand: 5 cards, three draw rounds and four betting rounds");
}

/* Walk a three-handed 2-7 single draw hand: deal, one small betting round, one
 * draw round, one big betting round, then the showdown. */
static void test_single_draw_hand(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    pe_draw_hand_t hand;
    int64_t stacks[3] = {100, 100, 100};
    int places[3] = {1, 2, 3};
    int seat;

    assert(PeDraw_HandInit(&hand, PE_DRAW_SINGLE_DRAW_27, 3, 0, &rules, stacks));
    assert(hand.hand_size == 5);
    deal_all(&hand);
    assert(hand.step == PE_DRAW_STEP_BET1);
    assert(hand.unit == rules.small_bet);
    assert(PeDraw_HandCall(&hand)); /* button calls the big blind */
    assert(PeDraw_HandCall(&hand)); /* small blind completes */
    assert(PeDraw_HandCheck(&hand)); /* big blind checks */
    assert(PeDraw_HandRoundClosed(&hand));
    assert(hand.pot == 3 * rules.small_bet);
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_DRAW1);

    /* One draw round: seat 1 replaces two cards, seats 2 and 0 stand pat. */
    assert(PeDraw_HandDrawSeat(&hand) == 1);
    {
        mask_t two = first_cards(hand.hand[1], 2);
        mask_t replacement = mask_set(mask_set(MASK_EMPTY, 20), 21);
        assert(mask_popcount(two) == 2);
        assert(PeDraw_HandDiscard(&hand, two));
        assert(PeDraw_HandReplace(&hand, replacement));
        assert(hand.draws[1] == 2);
        assert(PeDraw_HandRoundDraws(&hand, 1) == 2);
    }
    assert(PeDraw_HandDrawSeat(&hand) == 2);
    assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    assert(PeDraw_HandDrawSeat(&hand) == 0);
    assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    assert(PeDraw_HandDrawSeat(&hand) == -1);
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_BET2);
    assert(hand.unit == rules.big_bet);
    assert(PeDraw_HandToAct(&hand) == 1);
    for (seat = 0; seat < 3; seat++)
    {
        assert(hand.committed[seat] == 0);
        assert(PeDraw_HandRoundDraws(&hand, seat) == (seat == 1 ? 2 : 0));
    }
    assert(hand.pot == 3 * rules.small_bet);
    bet_and_call_round(&hand);
    assert(hand.pot == 3 * rules.small_bet + 3 * rules.big_bet);
    assert(PeDraw_HandAdvance(&hand));
    /* No draw2, bet3, draw3 or bet4: single draw goes straight to showdown. */
    assert(hand.step == PE_DRAW_STEP_SHOWDOWN);
    assert(PeDraw_HandDrawSeat(&hand) == -1);
    assert(!PeDraw_HandAdvance(&hand));
    assert(PeDraw_HandShowdown(&hand, places));
    assert(hand.stack[0] == 100 - rules.small_bet - rules.big_bet +
                             3 * rules.small_bet + 3 * rules.big_bet);
    assert(hand.stack[1] == 100 - rules.small_bet - rules.big_bet);
    assert(hand.stack[2] == 100 - rules.small_bet - rules.big_bet);
    assert(hand.stack[0] + hand.stack[1] + hand.stack[2] == 300);
    assert(hand.pot == 0);
    puts("27 single draw hand: 5 cards, one draw round and two betting rounds");
}

/* Walk a heads-up 5-card draw high hand: one small betting round, one draw
 * round, one big betting round and the showdown. */
static void test_5draw_high_hand(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    pe_draw_hand_t hand;
    int64_t stacks[2] = {100, 100};
    int places[2] = {1, 2};

    assert(PeDraw_HandInit(&hand, PE_DRAW_SINGLE_DRAW_HIGH, 2, 0,
                           &rules, stacks));
    assert(hand.hand_size == 5);
    deal_all(&hand);
    assert(hand.step == PE_DRAW_STEP_BET1);
    assert(hand.unit == rules.small_bet);
    /* Heads-up: the button posts the small blind and calls, then checks. */
    assert(PeDraw_HandCall(&hand));
    assert(PeDraw_HandCheck(&hand));
    assert(PeDraw_HandRoundClosed(&hand));
    assert(hand.pot == 2 * rules.small_bet);
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_DRAW1);

    assert(PeDraw_HandDrawSeat(&hand) == 1);
    {
        mask_t two = first_cards(hand.hand[1], 2);
        mask_t replacement = mask_set(mask_set(MASK_EMPTY, 20), 21);
        assert(mask_popcount(two) == 2);
        assert(PeDraw_HandDiscard(&hand, two));
        assert(PeDraw_HandReplace(&hand, replacement));
        assert(PeDraw_HandRoundDraws(&hand, 1) == 2);
    }
    assert(PeDraw_HandDrawSeat(&hand) == 0);
    assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    assert(PeDraw_HandDrawSeat(&hand) == -1);
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_BET2);
    assert(hand.unit == rules.big_bet);
    assert(PeDraw_HandToAct(&hand) == 1);
    assert(PeDraw_HandRoundDraws(&hand, 1) == 2);
    assert(PeDraw_HandRoundDraws(&hand, 0) == 0);
    bet_and_call_round(&hand);
    assert(hand.pot == 2 * rules.small_bet + 2 * rules.big_bet);
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_SHOWDOWN);
    assert(PeDraw_HandDrawSeat(&hand) == -1);
    assert(!PeDraw_HandAdvance(&hand));
    assert(PeDraw_HandShowdown(&hand, places));
    assert(hand.stack[0] == 100 - rules.small_bet - rules.big_bet +
                             2 * rules.small_bet + 2 * rules.big_bet);
    assert(hand.stack[1] == 100 - rules.small_bet - rules.big_bet);
    assert(hand.pot == 0);
    puts("5-card draw high hand: 5 cards, one draw round and two betting rounds");
}

static void test_fold_ends_the_hand(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    pe_draw_hand_t hand;
    int64_t stacks[3];
    int places[3];

    stacks[0] = 100;
    stacks[1] = 100;
    stacks[2] = 100;
    assert(PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 3, 0, &rules, stacks));
    deal_all(&hand);
    assert(PeDraw_HandToAct(&hand) == 0);
    assert(PeDraw_HandFold(&hand)); /* the button folds */
    assert(PeDraw_HandToAct(&hand) == 1);
    assert(PeDraw_HandFold(&hand)); /* the small blind folds */
    assert(PeDraw_HandRoundClosed(&hand));
    assert(PeDraw_LiveSeats(&hand) == 1);
    /* The big blind takes the pot: its own blind and the small blind. */
    assert(hand.pot == rules.small_blind + rules.big_blind);
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_SHOWDOWN);

    /* One live seat is enough for a place, and it wins in two layers: 10
     * from the two blinds, then the 5 the small blind could match alone. */
    places[0] = 0; /* the folded seats have no place to give */
    places[1] = 0;
    places[2] = 1;
    assert(PeDraw_HandShowdown(&hand, places));
    assert(hand.stack[2] == 105); /* 90 left and the 15 of the pot */
    assert(hand.stack[1] == 95);
    assert(hand.stack[0] == 100);
    assert(hand.pot == 0);
    puts("folds leave one seat: the hand goes to the showdown and that seat is paid");
}

/* The public count of a draw round: it resets at each draw round, while the
 * total over the hand keeps growing. */
static void test_round_draw_counts(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    pe_draw_hand_t hand;
    int seat;

    assert(PeDraw_HandInit(&hand, PE_DRAW_TRIPLE_DRAW_27, 2, 0, &rules, NULL));
    /* Before the first draw there is no count to read, not a count of zero. */
    assert(PeDraw_HandRoundDraws(&hand, 0) == -1);
    assert(PeDraw_HandRoundDraws(&hand, -1) == -1);
    assert(PeDraw_HandRoundDraws(&hand, 2) == -1);
    assert(PeDraw_HandRoundDraws(NULL, 0) == -1);
    deal_all(&hand);
    for (seat = 0; seat < 2; seat++) assert(PeDraw_HandRoundDraws(&hand, seat) == -1);

    /* Bet1: the button calls the big blind, the big blind checks. */
    assert(PeDraw_HandCall(&hand));
    assert(PeDraw_HandCheck(&hand));
    assert(PeDraw_HandRoundClosed(&hand));

    /* Draw 1: seat 1 stands pat, seat 0 throws two cards. */
    assert(PeDraw_HandAdvance(&hand));
    assert(PeDraw_HandDrawSeat(&hand) == 1);
    /* Neither seat has drawn yet. */
    assert(PeDraw_HandRoundDraws(&hand, 0) == -1);
    assert(PeDraw_HandRoundDraws(&hand, 1) == -1);
    assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    /* A stand pat is a draw of zero, so the count is known and is 0. */
    assert(PeDraw_HandRoundDraws(&hand, 1) == 0);
    assert(PeDraw_HandDrawSeat(&hand) == 0);
    {
        mask_t two = first_cards(hand.hand[0], 2);
        assert(mask_popcount(two) == 2);
        assert(PeDraw_HandDiscard(&hand, two));
        /* The discard waits for a replacement, so the draw is not done. */
        assert(PeDraw_HandRoundDraws(&hand, 0) == -1);
        assert(PeDraw_HandReplace(&hand, card_mask(30) | card_mask(31)));
    }
    assert(PeDraw_HandRoundDraws(&hand, 0) == 2);
    assert(PeDraw_HandRoundDraws(&hand, 1) == 0);
    assert(hand.draws[0] == 2);
    assert(hand.draws[1] == 0);
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_BET2);
    /* A seat outside the table has no count, even where the step allows one. */
    assert(PeDraw_HandRoundDraws(&hand, 2) == -1);
    assert(PeDraw_HandRoundDraws(&hand, -1) == -1);
    assert(PeDraw_HandRoundDraws(&hand, 0) == 2);
    assert(check_round(&hand) == 2);
    assert(PeDraw_HandAdvance(&hand));

    /* Draw 2: both stand pat. The round count falls back to zero, the total
     * over the hand does not. */
    assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    assert(PeDraw_HandRoundDraws(&hand, 0) == 0);
    assert(PeDraw_HandRoundDraws(&hand, 1) == 0);
    assert(hand.draws[0] == 2);
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_BET3);
    assert(check_round(&hand) == 2);
    assert(PeDraw_HandAdvance(&hand));

    /* Draw 3: seat 1 throws all five cards. */
    assert(PeDraw_HandDrawSeat(&hand) == 1);
    {
        mask_t all = hand.hand[1];
        assert(mask_popcount(all) == 5);
        assert(PeDraw_HandDiscard(&hand, all));
        assert(PeDraw_HandReplace(&hand, card_mask(32) | card_mask(33) |
                                             card_mask(34) | card_mask(35) |
                                             card_mask(36)));
    }
    assert(PeDraw_HandRoundDraws(&hand, 1) == 5);
    assert(hand.draws[1] == 5);
    assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    assert(PeDraw_HandRoundDraws(&hand, 0) == 0);
    assert(hand.draws[0] == 2);
    assert(PeDraw_HandAdvance(&hand));

    /* The last draw round of the hand is closed: no new count comes in. */
    assert(hand.step == PE_DRAW_STEP_BET4);
    assert(PeDraw_HandRoundDraws(&hand, 1) == 5);
    assert(!PeDraw_HandDiscard(&hand, MASK_EMPTY));
    puts("round draw counts: 2 then 0 then 5, totals 2 and 5");
}

static void test_draw_legality(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    pe_draw_hand_t hand;
    int seat, first, second;

    assert(PeDraw_HandInit(&hand, PE_DRAW_TRIPLE_DRAW_27, 2, 0, &rules, NULL));
    deal_all(&hand);
    assert(PeDraw_HandCall(&hand));
    assert(PeDraw_HandCheck(&hand));
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_DRAW1);

    assert(PeDraw_HandDrawSeat(&hand) == 1);

    seat = PeDraw_HandDrawSeat(&hand);
    first = mask_first_set(hand.hand[seat]);
    second = mask_first_set(hand.hand[seat] & ~card_mask(first));

    /* A card the seat does not hold is refused. */
    assert(!PeDraw_HandDiscard(&hand, card_mask(40)));

    assert(PeDraw_HandDiscard(&hand, card_mask(first)));
    /* A second discard on the same draw is refused. */
    assert(!PeDraw_HandDiscard(&hand, card_mask(second)));
    /* The replacement count must match the discard. */
    assert(!PeDraw_HandReplace(&hand, card_mask(41) | card_mask(42)));
    /* The replacement cannot be a card the seat still holds. */
    assert(!PeDraw_HandReplace(&hand, card_mask(second)));
    /* It cannot be a card the other seat holds. */
    assert(!PeDraw_HandReplace(&hand, card_mask(mask_first_set(hand.hand[0]))));
    /* A card thrown away can come back. */
    assert(PeDraw_HandReplace(&hand, card_mask(first)));
    assert(hand.draws[seat] == 1);
    assert(mask_popcount(hand.hand[seat]) == 5);
    assert(PeDraw_HandDrawSeat(&hand) == 0);
    assert(hand.draws[0] == 0);

    /* A mask with a bit past the deck is refused. */
    assert(!PeDraw_HandDiscard(&hand, (mask_t)1 << 60));
    puts("draw legality: own cards only, matching replacement count");
}

/* A short stack goes all in, and the round closes without it. The blind and
 * the big-blind opening bet stay as they are. */
static void test_all_in(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    pe_draw_hand_t hand;
    int64_t stacks[4];

    /* Four seats, button 0: the small blind (seat 1) has 3, less than its 5
     * blind, so it posts the whole stack. */
    stacks[0] = 100;
    stacks[1] = 3;
    stacks[2] = 100;
    stacks[3] = 100;
    assert(PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 4, 0, &rules, stacks));
    deal_all(&hand);
    assert(hand.step == PE_DRAW_STEP_BET1);
    assert(hand.committed[1] == 3); /* the whole stack */
    assert(hand.stack[1] == 0); /* all-in */
    assert(hand.committed[2] == rules.big_blind);
    assert(hand.stack[2] == 100 - rules.big_blind);
    /* A short blind does not lower the opening bet. */
    assert(hand.bet == rules.big_blind);
    assert(hand.increment == rules.big_blind);
    assert(hand.pot == 3 + rules.big_blind);
    assert(PeDraw_HandToAct(&hand) == 3);

    assert(PeDraw_HandCall(&hand)); /* seat 3 calls the big blind */
    assert(PeDraw_HandToAct(&hand) == 0); /* the all-in seat is skipped */
    assert(PeDraw_HandCall(&hand)); /* the button calls */
    assert(PeDraw_HandToAct(&hand) == 2); /* the big blind keeps its option */
    assert(!hand.acted[1]); /* the all-in seat never acts */
    assert(PeDraw_HandOwed(&hand) == 0);
    assert(PeDraw_HandCheck(&hand));
    assert(PeDraw_HandRoundClosed(&hand));
    /* Three big blinds and the short blind. */
    assert(hand.pot == 3 * rules.big_blind + 3);
    assert(hand.stack[0] == 100 - rules.big_blind);
    assert(!PeDraw_HandCheck(&hand));

    /* Heads-up with the button on seat 1: the button posts the small blind
     * with 10 left, so it cannot pay the big blind. A raise needs a full bet,
     * so it can only call all in, and then no seat is left to act. */
    stacks[0] = 100;
    stacks[1] = 10;
    assert(PeDraw_HandInit(&hand, PE_DRAW_TRIPLE_DRAW_27, 2, 1, &rules, stacks));
    deal_all(&hand);
    assert(hand.committed[1] == rules.small_blind);
    assert(hand.stack[1] == 10 - rules.small_blind);
    assert(PeDraw_HandToAct(&hand) == 1);
    assert(PeDraw_HandOwed(&hand) == 5); /* never more than the stack */
    assert(!PeDraw_HandRaise(&hand)); /* a full raise costs 15 */
    assert(PeDraw_HandCall(&hand));
    assert(hand.stack[1] == 0);
    assert(hand.committed[1] == rules.big_blind);
    /* One seat can act, so the big blind gets no option. */
    assert(PeDraw_HandRoundClosed(&hand));
    assert(hand.pot == 2 * rules.big_blind);

    /* An all-in seat still draws: it keeps its hand to the showdown. */
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_DRAW1);
    assert(PeDraw_HandDrawSeat(&hand) == 0);
    assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    assert(PeDraw_HandDrawSeat(&hand) == 1);
    assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_BET2);
    /* Nobody can act, so the round is closed as it starts. */
    assert(PeDraw_HandToAct(&hand) == -1);
    assert(PeDraw_HandRoundClosed(&hand));

    /* Three seats: seat 2 has 4, so it posts a short big blind of 4 while the
     * opening bet stays 10. Seat 1 keeps 2 chips after bet1, less than the
     * small bet, so it can check but not bet. */
    stacks[0] = 100;
    stacks[1] = 12;
    stacks[2] = 4;
    assert(PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 3, 0, &rules, stacks));
    deal_all(&hand);
    assert(hand.committed[2] == 4);
    assert(hand.stack[2] == 0);
    assert(hand.bet == rules.big_blind);
    assert(hand.pot == rules.small_blind + 4);
    assert(PeDraw_HandToAct(&hand) == 0);
    assert(PeDraw_HandCall(&hand)); /* 10 */
    assert(PeDraw_HandToAct(&hand) == 1);
    assert(PeDraw_HandOwed(&hand) == rules.small_blind);
    assert(PeDraw_HandCall(&hand)); /* 5 */
    assert(PeDraw_HandRoundClosed(&hand)); /* seat 2 cannot answer */
    assert(hand.pot == 2 * rules.big_blind + 4); /* 5, 4, then 10 and 5 more */
    assert(hand.stack[1] == 12 - 2 * rules.small_blind);

    assert(PeDraw_HandAdvance(&hand));
    assert(PeDraw_HandDrawSeat(&hand) == 1);
    assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    assert(PeDraw_HandDrawSeat(&hand) == 2); /* all-in, and still draws */
    assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    assert(PeDraw_HandDrawSeat(&hand) == 0);
    assert(PeDraw_HandDiscard(&hand, MASK_EMPTY));
    assert(PeDraw_HandAdvance(&hand));
    assert(hand.step == PE_DRAW_STEP_BET2);
    assert(PeDraw_HandToAct(&hand) == 1);
    assert(hand.stack[1] == 2);
    assert(!PeDraw_HandBet(&hand)); /* a bet is a full small bet */
    assert(PeDraw_HandCheck(&hand));
    assert(PeDraw_HandToAct(&hand) == 0);
    assert(PeDraw_HandBet(&hand));
    assert(PeDraw_HandToAct(&hand) == 1);
    assert(PeDraw_HandOwed(&hand) == 2); /* the rest of the stack */
    assert(PeDraw_HandCall(&hand));
    assert(hand.stack[1] == 0);
    assert(PeDraw_HandRoundClosed(&hand)); /* the short call closes bet2 */
    assert(hand.pot == 2 * rules.big_blind + 4 + rules.small_bet + 2);

    /* A seat with no chips plays no part: the action skips it even when it is
     * the first seat after the big blind. Seat 3 is all in from the deal. */
    stacks[0] = 100;
    stacks[1] = 100;
    stacks[2] = 100;
    stacks[3] = 0;
    assert(PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 4, 0, &rules, stacks));
    deal_all(&hand);
    assert(hand.pot == rules.small_blind + rules.big_blind);
    assert(PeDraw_HandToAct(&hand) == 0); /* seat 3 owes nothing to call */

    /* A negative stack is refused. */
    stacks[0] = -1;
    assert(!PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 2, 0, &rules, stacks));
    puts("all-in: a short stack calls for less and the round closes without it");
}

/* Pay the pot at the showdown. A short all-in seat takes the main pot it could
 * cover, and the side pot above it goes to the best of the seats that reached
 * it. */
static void test_side_pots(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    pe_draw_hand_t hand;
    int64_t stacks[4];
    int places[4];

    /* Three seats, button 0: seat 1 posts the small blind with 6 chips, so its
     * call leaves it all in for 6 while the other two put in 10 each. */
    stacks[0] = 100;
    stacks[1] = 6;
    stacks[2] = 100;
    assert(PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 3, 0, &rules, stacks));
    deal_all(&hand);
    assert(PeDraw_HandCall(&hand)); /* seat 0 calls */
    assert(PeDraw_HandCall(&hand)); /* seat 1 calls all in for its last chip */
    assert(hand.stack[1] == 0);
    assert(PeDraw_HandCheck(&hand)); /* the big blind checks */
    assert(hand.pot == 26);
    assert(hand.put_in[0] == 10);
    assert(hand.put_in[1] == 6);
    assert(hand.put_in[2] == 10);
    stand_pat_to_showdown(&hand);
    assert(hand.pot == 26);

    /* Every live seat needs a place, 1 for the best hand. */
    places[0] = 2;
    places[1] = 1;
    places[2] = 3;
    assert(!PeDraw_HandShowdown(NULL, places));
    assert(!PeDraw_HandShowdown(&hand, NULL));
    places[0] = 0; /* a live seat with no place */
    assert(!PeDraw_HandShowdown(&hand, places));
    assert(hand.pot == 26); /* a refused call pays nothing */

    /* Seat 1 has the best hand. It takes the three layers of 6 it covered, 18
     * in all, and the 8 above it go to seat 0. */
    places[0] = 2;
    assert(PeDraw_HandShowdown(&hand, places));
    assert(hand.stack[1] == 18);
    assert(hand.stack[0] == 98); /* 90 left, and the 8 of the side pot */
    assert(hand.stack[2] == 90);
    assert(hand.pot == 0);
    assert(hand.stack[0] + hand.stack[1] + hand.stack[2] == 206);
    /* The pot is paid once. */
    assert(!PeDraw_HandShowdown(&hand, places));

    /* Only the showdown pays, and a folded seat has no claim: seat 0 folds, so
     * seats 1 and 2 play on. The chips of seat 0 are dead money. */
    stacks[0] = 100;
    stacks[1] = 100;
    stacks[2] = 100;
    assert(PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 3, 0, &rules, stacks));
    deal_all(&hand);
    places[2] = 2;
    places[1] = 3;
    assert(!PeDraw_HandShowdown(&hand, places)); /* bet1 is not the showdown */
    assert(PeDraw_HandFold(&hand)); /* seat 0 folds with nothing in */
    assert(PeDraw_HandCall(&hand)); /* the small blind calls 5 */
    assert(PeDraw_HandCheck(&hand)); /* the big blind checks */
    stand_pat_to_showdown(&hand);
    assert(hand.pot == 20); /* 5 and 10 of blinds, then 5 more from seat 1 */
    places[0] = 1; /* the best place, and no hand to win with */
    assert(PeDraw_HandShowdown(&hand, places));
    assert(hand.stack[2] == 110); /* 90 left, and the whole pot of 20 */
    assert(hand.stack[1] == 90);
    assert(hand.stack[0] == 100); /* a folded seat keeps what it did not pay */

    /* A pile with no limit stays at the top of the stack: the 20 of the pot
     * over the 10 paid in must not go over it. */
    assert(PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 2, 0, &rules, NULL));
    deal_all(&hand);
    assert(PeDraw_HandCall(&hand)); /* the button calls 5 */
    assert(PeDraw_HandCheck(&hand));
    stand_pat_to_showdown(&hand);
    assert(hand.pot == 20);
    places[0] = 1;
    places[1] = 2;
    assert(PeDraw_HandShowdown(&hand, places));
    assert(hand.stack[0] == INT64_MAX);
    assert(hand.stack[1] == INT64_MAX - rules.big_blind);
    puts("side pots: a short all-in seat wins the 18 of the main pot, not the 8 above it");
}

/* Seats that tie share the layer they reach. The chips left over by a split all
 * go to one seat: the first tied seat left of the button. */
static void test_tied_pots(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    pe_draw_hand_t hand;
    int64_t stacks[4];
    int places[4];

    /* Two seats tie. Seat 1 folds with its 5, so the 25 of the pot come in two
     * layers of 15 and 10. Seats 0 and 2 share both, and the chip left over by
     * the first split goes to seat 2: the first tied seat left of the button. */
    stacks[0] = 100;
    stacks[1] = 100;
    stacks[2] = 100;
    assert(PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 3, 0, &rules, stacks));
    deal_all(&hand);
    assert(PeDraw_HandCall(&hand)); /* the button calls 10 */
    assert(PeDraw_HandFold(&hand)); /* the small blind folds with its 5 in */
    assert(PeDraw_HandCheck(&hand)); /* the big blind checks */
    stand_pat_to_showdown(&hand);
    assert(hand.pot == 25);
    places[0] = 1;
    places[1] = 1; /* folded, so its place does not count */
    places[2] = 1; /* the same hand as the button */
    assert(PeDraw_HandShowdown(&hand, places));
    assert(hand.stack[2] == 103); /* 90 left, 8 then 5 of the two splits */
    assert(hand.stack[0] == 102); /* 90 left, 7 then 5 */
    assert(hand.stack[1] == 95); /* a folded seat keeps the rest of its blind */
    assert(hand.pot == 0);
    assert(hand.stack[0] + hand.stack[1] + hand.stack[2] == 300);

    /* Three seats tie, and the first layer leaves two chips over. Seat 1 folds
     * with its 5, so the 35 of the pot come in two layers of 20 and 15. The 20
     * split three ways leave two chips, and both go to seat 2: the first tied
     * seat left of the button, because the folded seat 1 sits in front of it. */
    stacks[0] = 100;
    stacks[1] = 100;
    stacks[2] = 100;
    stacks[3] = 100;
    assert(PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 4, 0, &rules, stacks));
    deal_all(&hand);
    assert(PeDraw_HandCall(&hand)); /* seat 3 calls 10 */
    assert(PeDraw_HandCall(&hand)); /* the button calls 10 */
    assert(PeDraw_HandFold(&hand)); /* the small blind folds with its 5 in */
    assert(PeDraw_HandCheck(&hand)); /* the big blind checks */
    stand_pat_to_showdown(&hand);
    assert(hand.pot == 35);
    places[0] = 1;
    places[1] = 1; /* folded, so its place does not count */
    places[2] = 1;
    places[3] = 1;
    assert(PeDraw_HandShowdown(&hand, places));
    assert(hand.stack[2] == 103); /* 90 left, then 8 and 5 */
    assert(hand.stack[3] == 101); /* 90 left, then 6 and 5 */
    assert(hand.stack[0] == 101);
    assert(hand.stack[1] == 95);
    assert(hand.pot == 0);
    assert(hand.stack[0] + hand.stack[1] + hand.stack[2] + hand.stack[3] == 400);
    puts("tied pots: 7 and 8 then 5 each, 8, 6 and 6, and the chips left over go left of the button");
}

static void test_limits(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    pe_draw_hand_t hand;

    assert(!PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 1, 0, &rules, NULL));
    assert(!PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 7, 0, &rules, NULL));
    assert(!PeDraw_HandInit(&hand, (pe_draw_variant_t)9, 2, 0, &rules, NULL));
    assert(!PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 2, 0, NULL, NULL));

    rules.small_bet = 0;
    assert(!PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 2, 0, &rules, NULL));
    rules = PeDraw_DefaultBettingRules();
    rules.big_bet = rules.small_bet - 1;
    assert(!PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 2, 0, &rules, NULL));
    rules = PeDraw_DefaultBettingRules();
    rules.raise_cap = -1;
    assert(!PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 2, 0, &rules, NULL));
    rules = PeDraw_DefaultBettingRules();
    rules.small_blind = 0;
    assert(!PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 2, 0, &rules, NULL));
    rules = PeDraw_DefaultBettingRules();
    rules.big_blind = rules.small_blind - 1;
    assert(!PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 2, 0, &rules, NULL));
    rules = PeDraw_DefaultBettingRules();
    rules.big_blind = rules.small_bet + 1;
    assert(!PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 2, 0, &rules, NULL));

    rules = PeDraw_DefaultBettingRules();
    assert(PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 6, 0, &rules, NULL));
    assert(hand.seats == 6);
    assert(PeDraw_HandInit(&hand, PE_DRAW_BADUGI, 3, 7, &rules, NULL));
    assert(hand.button == 1);
    assert(PeDraw_HandDealSeat(&hand) == 2);

    /* A card dealt twice is refused, and so is a card outside the deck. */
    assert(PeDraw_HandDeal(&hand, 5));
    assert(!PeDraw_HandDeal(&hand, 5));
    assert(!PeDraw_HandDeal(&hand, -1));
    assert(!PeDraw_HandDeal(&hand, 52));
    puts("limits: 2..6 seats, button wraps, one card per seat");
}

/* Read the two draw games from the generated fixture and check that the
 * document and the draw machine give the same street order, bet sizes and
 * action. */
static void test_fixture_rows(void)
{
    pe_draw_betting_rules_t rules = PeDraw_DefaultBettingRules();
    int g;

    for (g = 0; g < PE_STREET_GATE_GAME_COUNT; g++)
    {
        const pe_street_gate_game_t *game = &PE_STREET_GATE_GAMES[g];
        pe_draw_variant_t variant;
        int row;

        if (strcmp(game->id, "badugi") == 0)
            variant = PE_DRAW_BADUGI;
        else if (strcmp(game->id, "27_triple_draw") == 0)
            variant = PE_DRAW_TRIPLE_DRAW_27;
        else if (strcmp(game->id, "a5_triple_draw") == 0)
            variant = PE_DRAW_TRIPLE_DRAW_A5;
        else if (strcmp(game->id, "27_single_draw") == 0)
            variant = PE_DRAW_SINGLE_DRAW_27;
        else if (strcmp(game->id, "5draw_high_std") == 0)
            variant = PE_DRAW_SINGLE_DRAW_HIGH;
        else
            continue;

        /* Triple draw and Badugi use 8 steps; single draw uses deal, bet1,
         * draw1 and bet2. */
        assert(game->street_count ==
               ((variant == PE_DRAW_SINGLE_DRAW_27 ||
                 variant == PE_DRAW_SINGLE_DRAW_HIGH) ? 4 : 8));
        assert(PeDraw_HandCards(variant) == game->final_cards);
        assert(PE_DRAW_MAX_SEATS == game->players_max);
        for (row = 0; row < game->street_count; row++)
        {
            const pe_street_gate_row_t *r = &game->streets[row];
            pe_draw_step_t step = (pe_draw_step_t)row;

            assert(strcmp(PeDraw_StepName(step), r->street) == 0);
            if (PeDraw_StepIsBet(step))
            {
                int64_t unit = PeDraw_StepBetForVariant(step, variant, &rules);
                assert(unit > 0);
                /* bet1 starts after the big blind, the rest after the button. */
                assert(strcmp(r->action, step == PE_DRAW_STEP_BET1
                                             ? "left_of_big_blind"
                                             : "left_of_button") == 0);
                assert(r->draws == 0);
                assert(strcmp(r->bet, unit == rules.small_bet ? "small" : "big") == 0);
            }
            else if (PeDraw_StepIsDraw(step))
            {
                assert(PeDraw_StepBet(step, &rules) == 0);
                assert(strcmp(r->bet, "none") == 0);
                assert(strcmp(r->action, "none") == 0);
                assert(r->draws == game->final_cards);
            }
            else if (step == PE_DRAW_STEP_DEAL)
            {
                assert(r->dealt == game->final_cards);
                assert(!PeDraw_StepIsBet(step));
            }
            else
            {
                assert(0 && "unexpected draw step");
            }
        }

        /* These rows are no longer unsupported: this test backs them. */
        for (row = 0; row < game->gate_count; row++)
        {
            if (strcmp(game->gate_ids[row], "street_order") == 0 ||
                strcmp(game->gate_ids[row], "betting") == 0 ||
                strcmp(game->gate_ids[row], "player_cap") == 0)
                assert(strcmp(game->gate_status[row], "tested") == 0);
        }
    }
    puts("fixture: draw street order, bet sizes and action agree with the machine");
}

int main(void)
{
    test_step_shape();
    test_blinds();
    test_full_badugi_hand();
    test_27_bet_and_raise();
    test_a5_triple_draw_hand();
    test_single_draw_hand();
    test_5draw_high_hand();
    test_fold_ends_the_hand();
    test_all_in();
    test_side_pots();
    test_tied_pots();
    test_round_draw_counts();
    test_draw_legality();
    test_limits();
    test_fixture_rows();
    puts("draw street machine tests passed");
    return 0;
}
