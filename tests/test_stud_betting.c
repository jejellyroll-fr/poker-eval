/* test_stud_betting.c
 *
 * Issue #534: the fixed-limit betting rules of the Stud streets. The reference
 * below is written from the rules and never calls the code it checks.
 *
 * Rules used by the reference:
 *   - Third and fourth street use the small bet. Fifth to seventh use the big
 *     bet.
 *   - On fourth street only, a live seat that shows two up cards of one rank
 *     lets any player bet or raise the small or the big amount. A hidden pair
 *     does not count, and neither does a pair held by a folded seat.
 *   - Once the big amount is used in a round, every later bet and raise in
 *     that round uses the big amount.
 *   - A round holds one bet and at most `raise_cap` raises.
 *   - A round keeps the rules it started with.
 *   - Every seat posts the ante before the third street action, and the seat
 *     that brings in posts the bring-in. The ante is dead money: a seat does
 *     not match it. Any seat may complete the bring-in to the small bet. A
 *     completion is not a raise, so it uses no raise of the cap.
 */

#include <assert.h>
#include <stdio.h>
#include <string.h>

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/engine/stud_betting.h>
#include <poker_eval/engine/stud_streets.h>

#define MAX_SEATS PE_STUD_MAX_SEATS
#define MAX_UP PE_STUD_MAX_UP_CARDS
#define MAX_DOWN PE_STUD_MAX_DOWN_CARDS

static unsigned rng_state = 0x6d2b79f5u;

static unsigned next_rand(void)
{
    unsigned x = rng_state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    rng_state = x;
    return x;
}

static int card_of(int rank, int suit) { return MODERN_MAKE_CARD(rank, suit); }

/* ------------------------------------------------------------------------- */
/* Helpers                                                                   */
/* ------------------------------------------------------------------------- */

/* `up[seat][k]` is the k-th up card of the seat, in deal order. The first two
 * down cards come from `down[seat][0]` and `down[seat][1]`; the seventh street
 * takes `down[seat][2]`. */
static void deal_hand(pe_stud_street_state_t *state, int seats, pe_stud_game_t game,
                      int last, const int up[MAX_SEATS][MAX_UP],
                      const int down[MAX_SEATS][MAX_DOWN])
{
    int street, seat;

    PeStud_StateInit(state, seats, game, 0);
    for (street = PE_STUD_STREET_THIRD; street <= last; ++street)
    {
        for (seat = 0; seat < seats; ++seat)
        {
            if (street == PE_STUD_STREET_THIRD)
            {
                assert(PeStud_DealDown(state, seat, down[seat][0]));
                assert(PeStud_DealDown(state, seat, down[seat][1]));
                assert(PeStud_DealUp(state, seat, up[seat][0]));
            }
            else if (street == PE_STUD_STREET_SEVENTH)
                assert(PeStud_DealDown(state, seat, down[seat][2]));
            else
                assert(PeStud_DealUp(state, seat, up[seat][street - PE_STUD_STREET_THIRD]));
        }
        assert(PeStud_StreetComplete(state));
        if (street < last) assert(PeStud_AdvanceStreet(state));
    }
}

/* Two seats. Seat 0 shows 7-7 on fourth street when `open_pair` is set. */
static void deal_stud(pe_stud_street_state_t *state, pe_stud_game_t game, int street,
                      int open_pair)
{
    const int down[2][MAX_DOWN] = {
        {card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_3, MODERN_SUIT_CLUBS),
         card_of(MODERN_RANK_2, MODERN_SUIT_DIAMONDS)},
        {card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_5, MODERN_SUIT_CLUBS),
         card_of(MODERN_RANK_3, MODERN_SUIT_DIAMONDS)}};
    const int up[2][MAX_UP] = {
        {card_of(MODERN_RANK_7, MODERN_SUIT_CLUBS),
         open_pair ? card_of(MODERN_RANK_7, MODERN_SUIT_DIAMONDS)
                   : card_of(MODERN_RANK_6, MODERN_SUIT_CLUBS),
         card_of(MODERN_RANK_9, MODERN_SUIT_SPADES),
         card_of(MODERN_RANK_A, MODERN_SUIT_SPADES)},
        {card_of(MODERN_RANK_T, MODERN_SUIT_HEARTS),
         card_of(MODERN_RANK_J, MODERN_SUIT_HEARTS),
         card_of(MODERN_RANK_Q, MODERN_SUIT_HEARTS),
         card_of(MODERN_RANK_K, MODERN_SUIT_HEARTS)}};

    deal_hand(state, 2, game, street, up, down);
}

/* One hand with chosen up cards and two low down cards per seat. */
static void deal_board(pe_stud_street_state_t *state, pe_stud_game_t game, int street,
                       const int up[2][MAX_UP], const int down[2][2])
{
    const int full_down[2][MAX_DOWN] = {{down[0][0], down[0][1], 0},
                                        {down[1][0], down[1][1], 0}};

    deal_hand(state, 2, game, street, up, full_down);
}

static void check_allowed(const pe_stud_street_state_t *state,
                          const pe_stud_betting_rules_t *rules, int count,
                          int64_t first, int64_t second)
{
    int64_t bets[2] = {0, 0};
    int got = PeStud_AllowedBets(state, rules, bets);

    assert(got == count);
    assert(bets[0] == first);
    assert(bets[1] == second);
}

/* ------------------------------------------------------------------------- */
/* Reference                                                                 */
/* ------------------------------------------------------------------------- */

static int ref_open_pair(const pe_stud_street_state_t *state)
{
    int seat;

    if (state->street != PE_STUD_STREET_FOURTH) return 0;
    for (seat = 0; seat < state->seats; ++seat)
    {
        if (state->folded[seat] || state->n_up[seat] != 2) continue;
        if (MODERN_GET_RANK(state->up[seat][0]) == MODERN_GET_RANK(state->up[seat][1]))
            return 1;
    }
    return 0;
}

static int ref_allowed_bets(const pe_stud_street_state_t *state,
                            const pe_stud_betting_rules_t *rules, int64_t out[2])
{
    if (state->street == PE_STUD_STREET_SHOWDOWN)
    {
        out[0] = 0;
        out[1] = 0;
        return 0;
    }
    if (state->street == PE_STUD_STREET_THIRD || state->street == PE_STUD_STREET_FOURTH)
    {
        if (!ref_open_pair(state))
        {
            out[0] = rules->small_bet;
            out[1] = rules->small_bet;
            return 1;
        }
        out[0] = rules->small_bet;
        out[1] = rules->big_bet;
        return 2;
    }
    out[0] = rules->big_bet;
    out[1] = rules->big_bet;
    return 1;
}

/* ------------------------------------------------------------------------- */
/* Rules and street units                                                    */
/* ------------------------------------------------------------------------- */

static void test_default_rules(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();

    assert(rules.small_bet == 10);
    assert(rules.big_bet == 20);
    assert(rules.ante == 2);
    assert(rules.bring_in == 3);
    assert(rules.raise_cap == 3);
    assert(PeStud_BettingRulesValid(&rules));

    rules.small_bet = 0;
    assert(!PeStud_BettingRulesValid(&rules));
    rules = PeStud_DefaultBettingRules();
    rules.big_bet = 5;
    assert(!PeStud_BettingRulesValid(&rules));
    rules = PeStud_DefaultBettingRules();
    rules.raise_cap = -1;
    assert(!PeStud_BettingRulesValid(&rules));
    rules = PeStud_DefaultBettingRules();
    rules.ante = -1;
    assert(!PeStud_BettingRulesValid(&rules));
    rules = PeStud_DefaultBettingRules();
    rules.bring_in = 0;
    assert(!PeStud_BettingRulesValid(&rules));
    /* A bring-in of the small bet, or more, would already be a full bet. */
    rules = PeStud_DefaultBettingRules();
    rules.bring_in = 10;
    assert(!PeStud_BettingRulesValid(&rules));
    assert(!PeStud_BettingRulesValid(NULL));
    puts("stud betting rules: $10/$20, a $2 ante, a $3 bring-in and a three-raise cap, "
         "invalid rules refused");
}

static void test_street_bet(void)
{
    static const int64_t expected[PE_STUD_STREET_COUNT] = {10, 10, 20, 20, 20, 0};
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    int street;

    for (street = PE_STUD_STREET_THIRD; street < PE_STUD_STREET_SHOWDOWN; ++street)
    {
        deal_stud(&state, PE_STUD_GAME_RAZZ, street, 0);
        assert(state.street == street);
        assert(PeStud_StreetBet(&state, &rules) == expected[street]);
    }

    /* The last street deals and has no betting round. */
    deal_stud(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_SEVENTH, 0);
    assert(PeStud_StreetBet(&state, &rules) == 20);
    assert(PeStud_AdvanceStreet(&state));
    assert(state.street == PE_STUD_STREET_SHOWDOWN);
    assert(PeStud_StreetBet(&state, &rules) == 0);
    check_allowed(&state, &rules, 0, 0, 0);
    {
        pe_stud_bet_round_t round;
        assert(!PeStud_BetRoundInit(&round, &state, &rules));
    }

    /* The opening amount is the street's own. */
    {
        pe_stud_bet_round_t round;

        deal_stud(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_FIFTH, 0);
        assert(PeStud_BetRoundInit(&round, &state, &rules));
        assert(!PeStud_BetRoundOpen(&round, 10));
        assert(PeStud_BetRoundOpen(&round, 20));
    }

    /* Invalid rules give no unit. */
    {
        pe_stud_betting_rules_t bad = PeStud_DefaultBettingRules();
        pe_stud_bet_round_t round;

        deal_stud(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, 0);
        bad.small_bet = -1;
        assert(PeStud_StreetBet(&state, &bad) == 0);
        assert(PeStud_StreetBet(NULL, &rules) == 0);
        assert(!PeStud_BetRoundInit(&round, &state, &bad));
        assert(!PeStud_BetRoundInit(NULL, &state, &rules));
    }
    puts("stud betting: third and fourth are small, fifth to seventh are big");
}

/* ------------------------------------------------------------------------- */
/* The big bet on a paired board                                             */
/* ------------------------------------------------------------------------- */

static void test_open_pair_anchors(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;

    /* Fourth street, seat 0 shows 7-7: both amounts are allowed. */
    deal_stud(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, 1);
    assert(PeStud_OpenPair(&state));
    check_allowed(&state, &rules, 2, 10, 20);

    /* A pair on any seat counts, here seat 1 with A-A. */
    {
        const int up[2][MAX_UP] = {
            {card_of(MODERN_RANK_7, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_8, MODERN_SUIT_DIAMONDS)},
            {card_of(MODERN_RANK_A, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_A, MODERN_SUIT_HEARTS)}};
        const int down[2][2] = {{card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                                 card_of(MODERN_RANK_3, MODERN_SUIT_CLUBS)},
                                {card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                                 card_of(MODERN_RANK_5, MODERN_SUIT_CLUBS)}};

        deal_board(&state, PE_STUD_GAME_RAZZ, PE_STUD_STREET_FOURTH, up, down);
        assert(PeStud_OpenPair(&state));
        check_allowed(&state, &rules, 2, 10, 20);
    }

    /* Fourth street without a pair: small bet only. */
    deal_stud(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, 0);
    assert(!PeStud_OpenPair(&state));
    check_allowed(&state, &rules, 1, 10, 10);

    /* A hidden pair does not count. */
    {
        const int up[2][MAX_UP] = {
            {card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_3, MODERN_SUIT_CLUBS)},
            {card_of(MODERN_RANK_T, MODERN_SUIT_HEARTS), card_of(MODERN_RANK_J, MODERN_SUIT_HEARTS)}};
        const int down[2][2] = {{card_of(MODERN_RANK_7, MODERN_SUIT_DIAMONDS),
                                 card_of(MODERN_RANK_7, MODERN_SUIT_HEARTS)},
                                {card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                                 card_of(MODERN_RANK_5, MODERN_SUIT_CLUBS)}};

        deal_board(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, up, down);
        assert(!PeStud_OpenPair(&state));
        check_allowed(&state, &rules, 1, 10, 10);
    }

    /* A folded seat shows no pair. */
    {
        const int up[2][MAX_UP] = {
            {card_of(MODERN_RANK_7, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_8, MODERN_SUIT_DIAMONDS)},
            {card_of(MODERN_RANK_A, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_A, MODERN_SUIT_HEARTS)}};
        const int down[2][2] = {{card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                                 card_of(MODERN_RANK_3, MODERN_SUIT_CLUBS)},
                                {card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                                 card_of(MODERN_RANK_5, MODERN_SUIT_CLUBS)}};

        deal_board(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, up, down);
        assert(PeStud_OpenPair(&state));
        assert(PeStud_Fold(&state, 1));
        assert(!PeStud_OpenPair(&state));
        check_allowed(&state, &rules, 1, 10, 10);
    }

    /* Third street shows one up card per seat, so no pair can show. */
    deal_stud(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_THIRD, 1);
    assert(!PeStud_OpenPair(&state));
    check_allowed(&state, &rules, 1, 10, 10);

    /* Fifth street with trips showing: the big bet is the only size anyway. */
    {
        const int up[2][MAX_UP] = {
            {card_of(MODERN_RANK_7, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_7, MODERN_SUIT_DIAMONDS),
             card_of(MODERN_RANK_7, MODERN_SUIT_HEARTS), 0},
            {card_of(MODERN_RANK_9, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_T, MODERN_SUIT_HEARTS),
             card_of(MODERN_RANK_J, MODERN_SUIT_SPADES), 0}};
        const int down[2][2] = {{card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                                 card_of(MODERN_RANK_3, MODERN_SUIT_CLUBS)},
                                {card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                                 card_of(MODERN_RANK_5, MODERN_SUIT_CLUBS)}};

        deal_board(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_FIFTH, up, down);
        assert(!PeStud_OpenPair(&state));
        check_allowed(&state, &rules, 1, 20, 20);
    }
    puts("stud betting: the big bet needs an open pair on fourth street");
}

/* ------------------------------------------------------------------------- */
/* The raise cap                                                             */
/* ------------------------------------------------------------------------- */

static void test_raise_cap(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_round_t round;

    deal_stud(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, 0);
    assert(PeStud_BetRoundInit(&round, &state, &rules));
    assert(round.increment == 0 && round.raises == 0);
    assert(!PeStud_BetRoundCanRaise(&round));
    assert(PeStud_BetRoundCall(&round, 0) == 0);

    /* One bet and three raises of the small bet: 10, 20, 30, 40. */
    assert(PeStud_BetRoundOpen(&round, 10));
    assert(!PeStud_BetRoundOpen(&round, 10));
    assert(round.bet == 10 && round.increment == 10);
    for (int i = 1; i <= 3; ++i)
    {
        assert(PeStud_BetRoundCanRaise(&round));
        assert(PeStud_BetRoundRaise(&round, 10));
        assert(round.raises == i);
        assert(round.bet == 10 + 10 * i);
    }
    assert(round.bet == 40);
    assert(!PeStud_BetRoundCanRaise(&round));
    assert(!PeStud_BetRoundRaise(&round, 10));
    assert(round.bet == 40 && round.raises == 3);

    /* A different cap follows the same rule. */
    {
        pe_stud_betting_rules_t wide = rules;
        pe_stud_bet_round_t other;

        wide.raise_cap = 4;
        assert(PeStud_BetRoundInit(&other, &state, &wide));
        assert(PeStud_BetRoundOpen(&other, 10));
        for (int i = 0; i < 4; ++i) assert(PeStud_BetRoundRaise(&other, 10));
        assert(other.bet == 50);
        assert(!PeStud_BetRoundRaise(&other, 10));

        wide.raise_cap = 0;
        assert(PeStud_BetRoundInit(&other, &state, &wide));
        assert(PeStud_BetRoundOpen(&other, 10));
        assert(!PeStud_BetRoundRaise(&other, 10));
        assert(other.bet == 10);
    }

    /* A round cannot open with a size the street does not allow. */
    assert(PeStud_BetRoundInit(&round, &state, &rules));
    assert(!PeStud_BetRoundOpen(&round, 20));
    assert(!PeStud_BetRoundOpen(&round, 5));
    assert(PeStud_BetRoundOpen(&round, 10));

    /* Nothing raises before the opening bet. */
    assert(PeStud_BetRoundInit(&round, &state, &rules));
    assert(!PeStud_BetRoundRaise(&round, 10));
    puts("stud betting: one bet and three raises fill a round");
}

static void test_round_keeps_its_rules(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_round_t round;

    deal_stud(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, 1);

    /* The caller changes its own copy after the round starts. The round must
     * keep the cap, the size and the big amount it started with. */
    assert(PeStud_BetRoundInit(&round, &state, &rules));
    assert(PeStud_BetRoundOpen(&round, 10));
    rules.small_bet = 1;
    rules.big_bet = 100;
    rules.raise_cap = 0;
    for (int i = 0; i < 3; ++i) assert(PeStud_BetRoundRaise(&round, 10));
    assert(round.bet == 40);
    assert(!PeStud_BetRoundCanRaise(&round));
    assert(!PeStud_BetRoundRaise(&round, 10));
    assert(!PeStud_BetRoundRaise(&round, 100));

    /* A cap of zero at the start stays zero. */
    rules = PeStud_DefaultBettingRules();
    rules.raise_cap = 0;
    assert(PeStud_BetRoundInit(&round, &state, &rules));
    assert(PeStud_BetRoundOpen(&round, 10));
    rules.raise_cap = 5;
    assert(!PeStud_BetRoundCanRaise(&round));
    puts("stud betting: a round keeps the rules it started with");
}

/* ------------------------------------------------------------------------- */
/* The big amount in a round                                                 */
/* ------------------------------------------------------------------------- */

static void test_big_amount_in_round(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_round_t round;

    deal_stud(&state, PE_STUD_GAME_RAZZ, PE_STUD_STREET_FOURTH, 1);

    /* A small bet may be raised big once, then the round is big only. */
    assert(PeStud_BetRoundInit(&round, &state, &rules));
    assert(PeStud_BetRoundOpen(&round, 10));
    assert(PeStud_BetRoundRaise(&round, 20));
    assert(round.bet == 30 && round.increment == 20);
    assert(!PeStud_BetRoundRaise(&round, 10));
    assert(PeStud_BetRoundRaise(&round, 20));
    assert(round.bet == 50);
    assert(PeStud_BetRoundRaise(&round, 20));
    assert(round.bet == 70);
    assert(!PeStud_BetRoundRaise(&round, 20));
    assert(round.bet == 70 && round.raises == 3);

    /* Opening big closes the small amount for the rest of the round. */
    assert(PeStud_BetRoundInit(&round, &state, &rules));
    assert(PeStud_BetRoundOpen(&round, 20));
    assert(!PeStud_BetRoundRaise(&round, 10));
    assert(PeStud_BetRoundRaise(&round, 20));
    assert(round.bet == 40 && round.raises == 1);
    assert(PeStud_BetRoundRaise(&round, 20));
    assert(round.bet == 60 && round.raises == 2);

    /* Call amounts follow the highest bet. */
    assert(PeStud_BetRoundCall(&round, 0) == 60);
    assert(PeStud_BetRoundCall(&round, 20) == 40);
    assert(PeStud_BetRoundCall(&round, 60) == 0);
    assert(PeStud_BetRoundCall(&round, 80) == 0);
    puts("stud betting: a big amount turns the rest of the round big");
}

/* ------------------------------------------------------------------------- */
/* The ante and the bring-in                                                 */
/* ------------------------------------------------------------------------- */

static void test_ante_and_bring_in(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_third_street_open_t open;
    int seat, bring_in;

    deal_stud(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_THIRD, 0);
    bring_in = PeStud_BringInSeat(&state);
    assert(bring_in >= 0);

    assert(PeStud_PostAntesAndBringIn(&open, &state, &rules));
    assert(open.ante == 2 && open.bring_in == 3);
    assert(open.bring_in_seat == bring_in);
    for (seat = 0; seat < state.seats; ++seat)
        assert(open.committed[seat] == (seat == bring_in ? 3 : 0));

    /* Every seat antes, so the bring-in does not depend on the ante. */
    {
        pe_stud_betting_rules_t rich = rules;

        rich.ante = 5;
        assert(PeStud_PostAntesAndBringIn(&open, &state, &rich));
        assert(open.ante == 5 && open.committed[bring_in] == 3);
    }

    /* The other streets have no bring-in. */
    deal_stud(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, 0);
    assert(!PeStud_PostAntesAndBringIn(&open, &state, &rules));
    assert(open.bring_in_seat == -1 && open.ante == 0);

    /* Refusals. */
    {
        pe_stud_betting_rules_t bad = rules;

        deal_stud(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_THIRD, 0);
        bad.ante = -1;
        assert(!PeStud_PostAntesAndBringIn(&open, &state, &bad));
        assert(!PeStud_PostAntesAndBringIn(&open, &state, NULL));
        assert(!PeStud_PostAntesAndBringIn(NULL, &state, &rules));
        assert(!PeStud_PostAntesAndBringIn(&open, NULL, &rules));
    }
    puts("stud betting: every seat antes and the seat that brings in posts the bring-in");
}

static void test_completion_is_not_a_raise(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    pe_stud_street_state_t state;
    pe_stud_bet_round_t round;

    deal_stud(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_THIRD, 0);
    assert(PeStud_BetRoundInit(&round, &state, &rules));
    assert(round.bring_in == 3 && round.bet == 0 && round.increment == 0);

    assert(PeStud_BetRoundPostBringIn(&round));
    assert(round.bet == 3 && round.increment == 0 && round.raises == 0);
    assert(!PeStud_BetRoundPostBringIn(&round)); /* the bring-in is already in */
    assert(!PeStud_BetRoundCanRaise(&round));    /* a raise needs a completion */
    assert(!PeStud_BetRoundRaise(&round, 10));
    assert(!PeStud_BetRoundOpen(&round, 10));    /* a bet does not complete */
    assert(PeStud_BetRoundCall(&round, 0) == 3);
    assert(PeStud_BetRoundCall(&round, 3) == 0);

    /* The bring-in seat completes for the difference, 10 - 3. */
    assert(PeStud_BetRoundComplete(&round));
    assert(round.bet == 10 && round.increment == 10);
    assert(round.raises == 0); /* a completion is not a raise */
    assert(PeStud_BetRoundCall(&round, 0) == 10);
    assert(PeStud_BetRoundCall(&round, 3) == 7);
    assert(!PeStud_BetRoundComplete(&round)); /* nothing left to complete */

    /* The cap is untouched: three raises still fit after the completion. */
    for (int i = 1; i <= 3; ++i)
    {
        assert(PeStud_BetRoundCanRaise(&round));
        assert(PeStud_BetRoundRaise(&round, 10));
        assert(round.raises == i);
    }
    assert(round.bet == 40);
    assert(!PeStud_BetRoundCanRaise(&round));
    assert(!PeStud_BetRoundRaise(&round, 10));

    /* A round on another street has no bring-in, so it cannot complete it. */
    deal_stud(&state, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, 0);
    assert(PeStud_BetRoundInit(&round, &state, &rules));
    assert(round.bring_in == 0);
    assert(!PeStud_BetRoundPostBringIn(&round));
    assert(!PeStud_BetRoundComplete(&round));
    assert(PeStud_BetRoundInit(NULL, &state, &rules) == false);
    puts("stud betting: a completion is not a raise and uses no raise of the cap");
}

/* ------------------------------------------------------------------------- */
/* Random boards: fourth-street pairs                                         */
/* ------------------------------------------------------------------------- */

static void test_random_boards(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();

    for (int trial = 0; trial < 500; ++trial)
    {
        pe_stud_street_state_t state;
        int up[MAX_SEATS][MAX_UP] = {{0}};
        int down[MAX_SEATS][MAX_DOWN] = {{0}};
        mask_t used = MASK_EMPTY;
        int seats = 2 + (int)(next_rand() % 3u);
        int64_t bets[2];
        int64_t expected[2];
        int got, want;

        for (int seat = 0; seat < seats; ++seat)
            for (int i = 0; i < 2; ++i)
            {
                int card;
                do
                {
                    card = (int)(next_rand() % MODERN_DECK_SIZE);
                } while (mask_is_set(used, card));
                used = mask_set(used, card);
                up[seat][i] = card;
            }
        /* Half the trials give seat 0's board a pair. */
        if (trial % 2 == 0)
        {
            int rank = MODERN_GET_RANK(up[0][0]);
            for (int suit = 0; suit < 4; ++suit)
            {
                int card = MODERN_MAKE_CARD(rank, suit);
                if (mask_is_set(used, card)) continue;
                up[0][1] = card;
                used = mask_set(used, card);
                break;
            }
        }
        for (int seat = 0; seat < seats; ++seat)
            for (int i = 0; i < 2; ++i)
            {
                int card;
                do
                {
                    card = (int)(next_rand() % MODERN_DECK_SIZE);
                } while (mask_is_set(used, card));
                used = mask_set(used, card);
                down[seat][i] = card;
            }

        deal_hand(&state, seats, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, up, down);
        if (trial % 3 == 0) assert(PeStud_Fold(&state, seats - 1));

        want = ref_allowed_bets(&state, &rules, expected);
        got = PeStud_AllowedBets(&state, &rules, bets);
        assert(got == want);
        assert(PeStud_OpenPair(&state) == (ref_open_pair(&state) != 0));
        for (int i = 0; i < want; ++i) assert(bets[i] == expected[i]);
    }
    puts("stud betting: 500 random fourth-street boards match the reference");
}

int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    test_default_rules();
    test_street_bet();
    test_open_pair_anchors();
    test_raise_cap();
    test_round_keeps_its_rules();
    test_big_amount_in_round();
    test_ante_and_bring_in();
    test_completion_is_not_a_raise();
    test_random_boards();
    puts("stud betting tests passed");
    return 0;
}
