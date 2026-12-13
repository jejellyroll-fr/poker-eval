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
/* Helper: deal an exact hand up to a street                                 */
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
            {
                assert(PeStud_DealDown(state, seat, down[seat][2]));
            }
            else
            {
                assert(PeStud_DealUp(state, seat, up[seat][street - PE_STUD_STREET_THIRD]));
            }
        }
        assert(PeStud_StreetComplete(state));
        if (street < last) assert(PeStud_AdvanceStreet(state));
    }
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
        if (state->folded[seat]) continue;
        if (state->n_up[seat] != 2) continue;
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
        return (rules->big_bet > rules->small_bet) ? 2 : 1;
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
    assert(!PeStud_BettingRulesValid(NULL));
    puts("stud betting rules: $10/$20 and a three-raise cap, invalid rules refused");
}

static void test_street_bet(void)
{
    static const int64_t expected[PE_STUD_STREET_COUNT] = {10, 10, 20, 20, 20, 0};
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    /* Two seats with distinct cards on every street. */
    const int up[MAX_SEATS][MAX_UP] = {
        {card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS),
         card_of(MODERN_RANK_6, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_8, MODERN_SUIT_CLUBS)},
        {card_of(MODERN_RANK_T, MODERN_SUIT_HEARTS), card_of(MODERN_RANK_J, MODERN_SUIT_HEARTS),
         card_of(MODERN_RANK_Q, MODERN_SUIT_HEARTS), card_of(MODERN_RANK_A, MODERN_SUIT_HEARTS)}};
    const int down[MAX_SEATS][MAX_DOWN] = {
        {card_of(MODERN_RANK_3, MODERN_SUIT_DIAMONDS), card_of(MODERN_RANK_5, MODERN_SUIT_DIAMONDS),
         card_of(MODERN_RANK_9, MODERN_SUIT_HEARTS)},
        {card_of(MODERN_RANK_K, MODERN_SUIT_DIAMONDS), card_of(MODERN_RANK_9, MODERN_SUIT_DIAMONDS),
         card_of(MODERN_RANK_8, MODERN_SUIT_HEARTS)}};
    int street;

    for (street = PE_STUD_STREET_THIRD; street < PE_STUD_STREET_SHOWDOWN; ++street)
    {
        pe_stud_street_state_t state;

        deal_hand(&state, 2, PE_STUD_GAME_RAZZ, street, up, down);
        assert(state.street == street);
        assert(PeStud_StreetBet(&state, &rules) == expected[street]);
    }

    /* The last street deals and has no betting round. */
    {
        pe_stud_street_state_t hand;
        pe_stud_bet_round_t round;
        int64_t bets[2];

        deal_hand(&hand, 2, PE_STUD_GAME_HIGH, PE_STUD_STREET_SEVENTH, up, down);
        assert(PeStud_StreetBet(&hand, &rules) == 20);
        assert(PeStud_AdvanceStreet(&hand));
        assert(hand.street == PE_STUD_STREET_SHOWDOWN);
        assert(PeStud_StreetBet(&hand, &rules) == 0);
        assert(PeStud_AllowedBets(&hand, &rules, bets) == 0);
        assert(!PeStud_BetRoundInit(&round, &hand, &rules));
    }

    /* Invalid rules give no unit. */
    {
        pe_stud_betting_rules_t bad = PeStud_DefaultBettingRules();
        pe_stud_street_state_t state;
        pe_stud_bet_round_t round;

        deal_hand(&state, 2, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, up, down);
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
    int64_t bets[2];

    /* Fourth street, seat 0 shows 7-7: both amounts are allowed. */
    {
        pe_stud_street_state_t state;
        const int up[MAX_SEATS][MAX_UP] = {
            {card_of(MODERN_RANK_7, MODERN_SUIT_CLUBS),
             card_of(MODERN_RANK_7, MODERN_SUIT_DIAMONDS)},
            {card_of(MODERN_RANK_9, MODERN_SUIT_CLUBS),
             card_of(MODERN_RANK_T, MODERN_SUIT_HEARTS)}};
        const int down[MAX_SEATS][MAX_DOWN] = {{card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_3, MODERN_SUIT_CLUBS)},
                                               {card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_5, MODERN_SUIT_CLUBS)}};

        deal_hand(&state, 2, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, up, down);
        assert(PeStud_OpenPair(&state));
        assert(PeStud_AllowedBets(&state, &rules, bets) == 2);
        assert(bets[0] == 10 && bets[1] == 20);
    }

    /* Fourth street, seat 1 shows A-A: the pair acts even when seat 0 has none. */
    {
        pe_stud_street_state_t state;
        const int up[MAX_SEATS][MAX_UP] = {
            {card_of(MODERN_RANK_7, MODERN_SUIT_CLUBS),
             card_of(MODERN_RANK_8, MODERN_SUIT_DIAMONDS)},
            {card_of(MODERN_RANK_A, MODERN_SUIT_CLUBS),
             card_of(MODERN_RANK_A, MODERN_SUIT_HEARTS)}};
        const int down[MAX_SEATS][MAX_DOWN] = {{card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_3, MODERN_SUIT_CLUBS)},
                                               {card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_5, MODERN_SUIT_CLUBS)}};

        deal_hand(&state, 2, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, up, down);
        assert(PeStud_OpenPair(&state));
        assert(PeStud_AllowedBets(&state, &rules, bets) == 2);
    }

    /* Fourth street without a pair: small bet only. */
    {
        pe_stud_street_state_t state;
        const int up[MAX_SEATS][MAX_UP] = {
            {card_of(MODERN_RANK_7, MODERN_SUIT_CLUBS),
             card_of(MODERN_RANK_8, MODERN_SUIT_DIAMONDS)},
            {card_of(MODERN_RANK_9, MODERN_SUIT_CLUBS),
             card_of(MODERN_RANK_T, MODERN_SUIT_HEARTS)}};
        const int down[MAX_SEATS][MAX_DOWN] = {{card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_3, MODERN_SUIT_CLUBS)},
                                               {card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_5, MODERN_SUIT_CLUBS)}};

        deal_hand(&state, 2, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, up, down);
        assert(!PeStud_OpenPair(&state));
        assert(PeStud_AllowedBets(&state, &rules, bets) == 1);
        assert(bets[0] == 10);
    }

    /* A hidden pair does not count. */
    {
        pe_stud_street_state_t state;
        const int up[MAX_SEATS][MAX_UP] = {
            {card_of(MODERN_RANK_7, MODERN_SUIT_CLUBS),
             card_of(MODERN_RANK_8, MODERN_SUIT_DIAMONDS)},
            {card_of(MODERN_RANK_9, MODERN_SUIT_CLUBS),
             card_of(MODERN_RANK_T, MODERN_SUIT_HEARTS)}};
        const int down[MAX_SEATS][MAX_DOWN] = {{card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_2, MODERN_SUIT_DIAMONDS)},
                                               {card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_5, MODERN_SUIT_CLUBS)}};

        deal_hand(&state, 2, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, up, down);
        assert(!PeStud_OpenPair(&state));
        assert(PeStud_AllowedBets(&state, &rules, bets) == 1);
    }

    /* A folded seat shows no pair. */
    {
        pe_stud_street_state_t state;
        const int up[MAX_SEATS][MAX_UP] = {
            {card_of(MODERN_RANK_7, MODERN_SUIT_CLUBS),
             card_of(MODERN_RANK_7, MODERN_SUIT_DIAMONDS)},
            {card_of(MODERN_RANK_9, MODERN_SUIT_CLUBS),
             card_of(MODERN_RANK_T, MODERN_SUIT_HEARTS)},
            {card_of(MODERN_RANK_J, MODERN_SUIT_CLUBS),
             card_of(MODERN_RANK_Q, MODERN_SUIT_HEARTS)}};
        const int down[MAX_SEATS][MAX_DOWN] = {{card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_3, MODERN_SUIT_CLUBS)},
                                               {card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_5, MODERN_SUIT_CLUBS)},
                                               {card_of(MODERN_RANK_6, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_8, MODERN_SUIT_CLUBS)}};

        deal_hand(&state, 3, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, up, down);
        assert(PeStud_OpenPair(&state));
        assert(PeStud_Fold(&state, 0));
        assert(!PeStud_OpenPair(&state));
        assert(PeStud_AllowedBets(&state, &rules, bets) == 1);
    }

    /* Third street has one up card per seat, so no pair can show. */
    {
        pe_stud_street_state_t state;
        const int up[MAX_SEATS][MAX_UP] = {
            {card_of(MODERN_RANK_7, MODERN_SUIT_CLUBS), 0},
            {card_of(MODERN_RANK_7, MODERN_SUIT_DIAMONDS), 0}};
        const int down[MAX_SEATS][MAX_DOWN] = {{card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_3, MODERN_SUIT_CLUBS)},
                                               {card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_5, MODERN_SUIT_CLUBS)}};

        deal_hand(&state, 2, PE_STUD_GAME_HIGH, PE_STUD_STREET_THIRD, up, down);
        assert(!PeStud_OpenPair(&state));
        assert(PeStud_AllowedBets(&state, &rules, bets) == 1);
        assert(bets[0] == 10);
    }

    /* Fifth street with trips showing: the big bet is the only size anyway. */
    {
        pe_stud_street_state_t state;
        const int up[MAX_SEATS][MAX_UP] = {
            {card_of(MODERN_RANK_7, MODERN_SUIT_CLUBS),
             card_of(MODERN_RANK_7, MODERN_SUIT_DIAMONDS),
             card_of(MODERN_RANK_7, MODERN_SUIT_HEARTS), 0},
            {card_of(MODERN_RANK_9, MODERN_SUIT_CLUBS),
             card_of(MODERN_RANK_T, MODERN_SUIT_HEARTS),
             card_of(MODERN_RANK_J, MODERN_SUIT_SPADES), 0}};
        const int down[MAX_SEATS][MAX_DOWN] = {{card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_3, MODERN_SUIT_CLUBS)},
                                               {card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                                                card_of(MODERN_RANK_5, MODERN_SUIT_CLUBS)}};

        deal_hand(&state, 2, PE_STUD_GAME_HIGH, PE_STUD_STREET_FIFTH, up, down);
        assert(!PeStud_OpenPair(&state));
        assert(PeStud_AllowedBets(&state, &rules, bets) == 1);
        assert(bets[0] == 20);
    }
    puts("stud betting: the big bet needs an open pair on fourth street");
}

/* ------------------------------------------------------------------------- */
/* The raise cap                                                             */
/* ------------------------------------------------------------------------- */

static void test_raise_cap(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    const int up[MAX_SEATS][MAX_UP] = {
        {card_of(MODERN_RANK_7, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_8, MODERN_SUIT_DIAMONDS)},
        {card_of(MODERN_RANK_9, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_T, MODERN_SUIT_HEARTS)}};
    const int down[MAX_SEATS][MAX_DOWN] = {{card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                                            card_of(MODERN_RANK_3, MODERN_SUIT_CLUBS)},
                                           {card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                                            card_of(MODERN_RANK_5, MODERN_SUIT_CLUBS)}};
    pe_stud_street_state_t state;
    pe_stud_bet_round_t round;

    deal_hand(&state, 2, PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, up, down);
    assert(PeStud_BetRoundInit(&round, &state, &rules));
    assert(!round.opened && round.raises == 0);
    assert(!PeStud_BetRoundCanRaise(&round, &rules));
    assert(PeStud_BetRoundCall(&round, 0) == 0);

    /* One bet and three raises of the small bet: 10, 20, 30, 40. */
    assert(PeStud_BetRoundOpen(&round, 10));
    assert(!PeStud_BetRoundOpen(&round, 10));
    assert(round.bet == 10 && round.increment == 10);
    for (int i = 1; i <= 3; ++i)
    {
        assert(PeStud_BetRoundCanRaise(&round, &rules));
        assert(PeStud_BetRoundRaise(&round, &rules, 10));
        assert(round.raises == i);
        assert(round.bet == 10 + 10 * i);
    }
    assert(round.bet == 40);
    assert(!PeStud_BetRoundCanRaise(&round, &rules));
    assert(!PeStud_BetRoundRaise(&round, &rules, 10));
    assert(round.bet == 40 && round.raises == 3);

    /* A different cap and a different unit follow the same rule. */
    {
        pe_stud_betting_rules_t wide = rules;
        pe_stud_bet_round_t other;

        wide.raise_cap = 4;
        assert(PeStud_BetRoundInit(&other, &state, &wide));
        assert(PeStud_BetRoundOpen(&other, 10));
        for (int i = 0; i < 4; ++i) assert(PeStud_BetRoundRaise(&other, &wide, 10));
        assert(other.bet == 50);
        assert(!PeStud_BetRoundRaise(&other, &wide, 10));

        wide.raise_cap = 0;
        assert(PeStud_BetRoundInit(&other, &state, &wide));
        assert(PeStud_BetRoundOpen(&other, 10));
        assert(!PeStud_BetRoundRaise(&other, &wide, 10));
        assert(other.bet == 10);
    }

    /* A round cannot open with a size the street does not allow. */
    assert(PeStud_BetRoundInit(&round, &state, &rules));
    assert(!PeStud_BetRoundOpen(&round, 20));
    assert(!PeStud_BetRoundOpen(&round, 5));
    assert(PeStud_BetRoundOpen(&round, 10));

    /* Nothing raises before the opening bet. */
    assert(PeStud_BetRoundInit(&round, &state, &rules));
    assert(!PeStud_BetRoundRaise(&round, &rules, 10));
    puts("stud betting: one bet and three raises fill a round");
}

/* ------------------------------------------------------------------------- */
/* The big amount in a round                                                 */
/* ------------------------------------------------------------------------- */

static void test_big_amount_in_round(void)
{
    pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();
    const int up[MAX_SEATS][MAX_UP] = {
        {card_of(MODERN_RANK_7, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_7, MODERN_SUIT_DIAMONDS)},
        {card_of(MODERN_RANK_9, MODERN_SUIT_CLUBS), card_of(MODERN_RANK_T, MODERN_SUIT_HEARTS)}};
    const int down[MAX_SEATS][MAX_DOWN] = {{card_of(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                                            card_of(MODERN_RANK_3, MODERN_SUIT_CLUBS)},
                                           {card_of(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                                            card_of(MODERN_RANK_5, MODERN_SUIT_CLUBS)}};
    pe_stud_street_state_t state;
    pe_stud_bet_round_t round;

    deal_hand(&state, 2, PE_STUD_GAME_RAZZ, PE_STUD_STREET_FOURTH, up, down);

    /* A small bet may be raised big once, then the round is big only. */
    assert(PeStud_BetRoundInit(&round, &state, &rules));
    assert(PeStud_BetRoundOpen(&round, 10));
    assert(PeStud_BetRoundRaise(&round, &rules, 20));
    assert(round.bet == 30 && round.increment == 20);
    assert(!PeStud_BetRoundRaise(&round, &rules, 10));
    assert(PeStud_BetRoundRaise(&round, &rules, 20));
    assert(round.bet == 50);
    assert(PeStud_BetRoundRaise(&round, &rules, 20));
    assert(round.bet == 70);
    assert(!PeStud_BetRoundRaise(&round, &rules, 20));
    assert(round.bet == 70 && round.raises == 3);

    /* Opening big closes the small amount for the rest of the round. */
    assert(PeStud_BetRoundInit(&round, &state, &rules));
    assert(PeStud_BetRoundOpen(&round, 20));
    assert(!PeStud_BetRoundRaise(&round, &rules, 10));
    assert(PeStud_BetRoundRaise(&round, &rules, 20));
    assert(round.bet == 40 && round.raises == 1);
    assert(PeStud_BetRoundRaise(&round, &rules, 20));
    assert(round.bet == 60 && round.raises == 2);

    /* Call amounts follow the highest bet. */
    assert(PeStud_BetRoundCall(&round, 0) == 60);
    assert(PeStud_BetRoundCall(&round, 20) == 40);
    assert(PeStud_BetRoundCall(&round, 60) == 0);
    assert(PeStud_BetRoundCall(&round, 80) == 0);
    puts("stud betting: a big amount turns the rest of the round big");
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
    test_big_amount_in_round();
    test_random_boards();
    puts("stud betting tests passed");
    return 0;
}
