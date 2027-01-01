/* test_stud_street_state_machine.c
 *
 * Issue #534: the per-street Stud state machine, the bring-in and the action
 * order. The reference below is written from the rules and never calls the
 * code it checks.
 *
 * Rules used by the reference:
 *   - Third street: two down, one up. Fourth to sixth: one up. Seventh: one
 *     down. A complete hand is four up and three down.
 *   - The bring-in is the lowest up card on Stud high and the highest up card
 *     on Razz, ace low in both. On a tie the lower suit brings in on Stud high
 *     (clubs, diamonds, hearts, spades) and the higher suit on Razz (spades
 *     first).
 *   - Third street: the first live seat clockwise after the bring-in acts.
 *   - Fourth street on: the best board acts, highest for Stud high and best
 *     A-5 low for Razz. A board has at most four cards, so no straight and no
 *     flush can appear in it. A tie goes to the first live seat clockwise from
 *     the dealer.
 *   - Fewer than two live seats gives no action.
 */

#include <assert.h>
#include <stdio.h>
#include <string.h>

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/engine/stud_streets.h>

#include "fixtures/stud_draw_street_gates.h"

#define MAX_SEATS PE_STUD_MAX_SEATS
#define MAX_UP PE_STUD_MAX_UP_CARDS

static unsigned rng_state = 0x2545f491u;

static unsigned next_rand(void)
{
    unsigned x = rng_state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    rng_state = x;
    return x;
}

/* Ace low: 1 is an ace and 13 a king. */
static int ref_rank_low(int card)
{
    int rank = MODERN_GET_RANK(card);
    return (rank == MODERN_RANK_A) ? 1 : rank + 2;
}

/* Ace high: 2 is a deuce and 14 an ace. */
static int ref_rank_high(int card)
{
    int rank = MODERN_GET_RANK(card);
    return (rank == MODERN_RANK_A) ? 14 : rank + 2;
}

static int ref_suit(int card) { return MODERN_GET_SUIT(card); }

/* ------------------------------------------------------------------------- */
/* Reference: bring-in                                                       */
/* ------------------------------------------------------------------------- */

/* `high` chooses the Razz rule: the highest up card brings in. Otherwise the
 * lowest brings in. The ace is low in both. A tie goes to the suit: the lower
 * suit for Stud high and the higher suit for Razz. */
static int ref_bring_in(const int up[MAX_SEATS], const int live[MAX_SEATS], int seats,
                        int high)
{
    int best = -1;
    int seat;

    for (seat = 0; seat < seats; ++seat)
    {
        int rank, best_rank;

        if (!live[seat]) continue;
        if (best < 0)
        {
            best = seat;
            continue;
        }
        rank = ref_rank_low(up[seat]);
        best_rank = ref_rank_low(up[best]);
        if (rank != best_rank)
        {
            if (high ? (rank > best_rank) : (rank < best_rank)) best = seat;
        }
        else if (ref_suit(up[seat]) != ref_suit(up[best]))
        {
            if (high ? (ref_suit(up[seat]) > ref_suit(up[best]))
                     : (ref_suit(up[seat]) < ref_suit(up[best])))
                best = seat;
        }
    }
    return best;
}

/* ------------------------------------------------------------------------- */
/* Reference: board comparison                                               */
/* ------------------------------------------------------------------------- */

typedef struct
{
    int cards;
    int category;     /* 0 high card, 1 pair, 2 two pair, 3 trips, 4 quads */
    int rank[MAX_UP]; /* highest first */
} ref_board_t;

static void ref_board(const int *cards, int n, int low, ref_board_t *out)
{
    int seen[15] = {0};
    int i, j, pairs = 0, trips = 0, quads = 0;

    out->cards = n;
    for (i = 0; i < n; ++i)
        out->rank[i] = low ? ref_rank_low(cards[i]) : ref_rank_high(cards[i]);
    for (i = 1; i < n; ++i)
    {
        int key = out->rank[i];
        for (j = i - 1; j >= 0 && out->rank[j] < key; --j) out->rank[j + 1] = out->rank[j];
        out->rank[j + 1] = key;
    }
    for (i = 0; i < n; ++i) seen[out->rank[i]]++;
    for (i = 0; i < 15; ++i)
    {
        if (seen[i] == 2) pairs++;
        else if (seen[i] == 3) trips++;
        else if (seen[i] == 4) quads++;
    }
    if (quads) out->category = 4;
    else if (trips) out->category = 3;
    else if (pairs > 1) out->category = 2;
    else if (pairs) out->category = 1;
    else out->category = 0;
}

/* 1 when a is better, -1 when b is better, 0 on a tie. */
static int ref_board_cmp(const ref_board_t *a, const ref_board_t *b, int low)
{
    int i;

    if (a->category != b->category)
        return low ? (b->category - a->category) : (a->category - b->category);
    for (i = 0; i < a->cards; ++i)
        if (a->rank[i] != b->rank[i])
            return low ? (b->rank[i] - a->rank[i]) : (a->rank[i] - b->rank[i]);
    return 0;
}

/* First live seat clockwise after the bring-in, or the best board first. */
static int ref_first_to_act(const int up[MAX_SEATS][MAX_UP], const int n_up[MAX_SEATS],
                            const int live[MAX_SEATS], int seats, int dealer, int low,
                            int bring_in)
{
    int best = -1;
    int step;
    int live_count = 0;
    ref_board_t best_board;

    for (step = 0; step < seats; ++step) live_count += live[step] ? 1 : 0;
    if (live_count < 2) return -1;

    if (bring_in >= 0)
    {
        for (step = 1; step <= seats; ++step)
        {
            int seat = (bring_in + step) % seats;
            if (live[seat]) return seat;
        }
        return -1;
    }

    /* First pass: the best board of the table. */
    for (step = 0; step < seats; ++step)
    {
        ref_board_t board;

        if (!live[step]) continue;
        ref_board(up[step], n_up[step], low, &board);
        if (best < 0 || ref_board_cmp(&board, &best_board, low) > 0)
        {
            best = step;
            best_board = board;
        }
    }
    if (best < 0) return -1;

    /* Second pass: a tie goes to the first such seat clockwise from the
     * dealer, which is not always the best seat found above. */
    for (step = 1; step <= seats; ++step)
    {
        int seat = (dealer + step) % seats;
        ref_board_t board;

        if (!live[seat]) continue;
        ref_board(up[seat], n_up[seat], low, &board);
        if (ref_board_cmp(&board, &best_board, low) == 0) return seat;
    }
    return best;
}

/* ------------------------------------------------------------------------- */
/* Gates: street shape and fixture status                                    */
/* ------------------------------------------------------------------------- */

static int fixture_row(const char *game_id, pe_stud_street_t street, int *dealt,
                       int *hidden, int *visible)
{
    for (int g = 0; g < PE_STREET_GATE_GAME_COUNT; ++g)
    {
        const pe_street_gate_game_t *game = &PE_STREET_GATE_GAMES[g];
        if (strcmp(game->id, game_id) != 0) continue;
        for (int r = 0; r < game->street_count; ++r)
        {
            if (strcmp(game->streets[r].street, PeStud_StreetName(street)) != 0) continue;
            *dealt = game->streets[r].dealt;
            *hidden = game->streets[r].hidden;
            *visible = game->streets[r].visible;
            return 1;
        }
    }
    return 0;
}

static void test_street_shape(void)
{
    static const int dealt[PE_STUD_STREET_COUNT] = {3, 1, 1, 1, 1, 0};
    static const int hidden[PE_STUD_STREET_COUNT] = {2, 0, 0, 0, 1, 0};
    const char *games[4] = {"7stud_high", "razz", "7stud_hilo8",
                            "7stud_hilo_noqual"};

    for (int street = PE_STUD_STREET_THIRD; street < PE_STUD_STREET_COUNT; ++street)
    {
        assert(PeStud_StreetDealt((pe_stud_street_t)street) == dealt[street]);
        assert(PeStud_StreetHidden((pe_stud_street_t)street) == hidden[street]);
        assert(PeStud_StreetVisible((pe_stud_street_t)street) ==
               dealt[street] - hidden[street]);
        if (street == PE_STUD_STREET_SHOWDOWN) continue;
        for (int g = 0; g < 4; ++g)
        {
            int d = -1, h = -1, v = -1;
            assert(fixture_row(games[g], (pe_stud_street_t)street, &d, &h, &v));
            assert(d == dealt[street]);
            assert(h == hidden[street]);
            assert(v == dealt[street] - hidden[street]);
        }
    }
    assert(PeStud_StreetDealt(PE_STUD_STREET_COUNT) == -1);
    puts("gate 7stud.street_cards / razz.street_cards / 7stud_hilo*: deal shape matches the fixture");
}

/* The gates this test backs must say so in the fixture. */
static void test_gate_status(void)
{
    const char *games[4] = {"7stud_high", "razz", "7stud_hilo8",
                            "7stud_hilo_noqual"};
    const char *gates[2] = {"bring_in", "street_order"};

    for (int g = 0; g < 4; ++g)
    {
        int found = 0;
        for (int i = 0; i < PE_STREET_GATE_GAME_COUNT; ++i)
        {
            const pe_street_gate_game_t *game = &PE_STREET_GATE_GAMES[i];
            if (strcmp(game->id, games[g]) != 0) continue;
            for (int j = 0; j < game->gate_count; ++j)
            {
                const char *dot = strchr(game->gate_ids[j], '.');
                assert(dot != NULL);
                for (int k = 0; k < 2; ++k)
                    if (strcmp(dot + 1, gates[k]) == 0)
                    {
                        assert(strcmp(game->gate_status[j], "tested") == 0);
                        found++;
                    }
            }
        }
        assert(found == 2);
    }
    puts("fixture marks bring-in and street order as tested");
}

/* ------------------------------------------------------------------------- */
/* Gates: bring-in                                                           */
/* ------------------------------------------------------------------------- */

static void test_bring_in_anchor(void)
{
    pe_stud_street_state_t state;

    /* Stud high: the lowest up card brings in, ace low, so A-spades beats
     * 2-clubs and K-diamonds. */
    PeStud_StateInit(&state, 3, PE_STUD_GAME_HIGH, 0);
    assert(PeStud_DealUp(&state, 0, MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_CLUBS)));
    assert(PeStud_DealUp(&state, 1, MODERN_MAKE_CARD(MODERN_RANK_A, MODERN_SUIT_SPADES)));
    assert(PeStud_DealUp(&state, 2, MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_DIAMONDS)));
    assert(PeStud_BringInSeat(&state) == 1);

    /* Razz: the same cards bring in the king, because Razz brings in the
     * highest up card and the ace is low. */
    PeStud_StateInit(&state, 3, PE_STUD_GAME_RAZZ, 0);
    assert(PeStud_DealUp(&state, 0, MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_CLUBS)));
    assert(PeStud_DealUp(&state, 1, MODERN_MAKE_CARD(MODERN_RANK_A, MODERN_SUIT_SPADES)));
    assert(PeStud_DealUp(&state, 2, MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_DIAMONDS)));
    assert(PeStud_BringInSeat(&state) == 2);

    /* Stud high: a tie goes to the lower suit, so 7-clubs brings in before
     * 7-spades. */
    PeStud_StateInit(&state, 2, PE_STUD_GAME_HIGH, 0);
    assert(PeStud_DealUp(&state, 0, MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_SPADES)));
    assert(PeStud_DealUp(&state, 1, MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_CLUBS)));
    assert(PeStud_BringInSeat(&state) == 1);

    /* Razz: the same tie goes to the higher suit. */
    PeStud_StateInit(&state, 2, PE_STUD_GAME_RAZZ, 0);
    assert(PeStud_DealUp(&state, 0, MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_SPADES)));
    assert(PeStud_DealUp(&state, 1, MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_CLUBS)));
    assert(PeStud_BringInSeat(&state) == 0);

    /* A folded seat cannot bring in, in either game. */
    PeStud_StateInit(&state, 2, PE_STUD_GAME_RAZZ, 0);
    assert(PeStud_DealUp(&state, 0, MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_SPADES)));
    assert(PeStud_DealUp(&state, 1, MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_CLUBS)));
    assert(PeStud_Fold(&state, 0));
    assert(PeStud_BringInSeat(&state) == 1);

    /* The bring-in is a third-street rule. */
    assert(PeStud_AdvanceStreet(&state) == false);
    puts("gate 7stud.bring_in / razz.bring_in: anchor hands match the rule");
}

static void bring_in_exhaustive_game(pe_stud_game_t game)
{
    static const int ranks[4] = {MODERN_RANK_A, MODERN_RANK_2, MODERN_RANK_7, MODERN_RANK_K};
    int high = (game == PE_STUD_GAME_RAZZ);
    int deck[16];
    int seats, i, k;

    for (i = 0; i < 16; ++i) deck[i] = MODERN_MAKE_CARD(ranks[i / 4], i % 4);

    /* Two and three seats: every assignment of distinct up cards. */
    for (seats = 2; seats <= 3; ++seats)
    {
        int total = 1;
        for (i = 0; i < seats; ++i) total *= 16;
        for (k = 0; k < total; ++k)
        {
            int code = k;
            int up[MAX_SEATS] = {0}, live[MAX_SEATS] = {0};
            int seen = 0, repeated = 0;
            pe_stud_street_state_t state;

            for (i = 0; i < seats; ++i)
            {
                int pick = code % 16;
                code /= 16;
                if (seen & (1 << pick)) repeated = 1;
                seen |= 1 << pick;
                up[i] = pick;
            }
            if (repeated) continue;

            PeStud_StateInit(&state, seats, game, 0);
            for (i = 0; i < seats; ++i)
            {
                assert(PeStud_DealUp(&state, i, deck[up[i]]));
                up[i] = deck[up[i]];
                live[i] = 1;
            }
            assert(PeStud_BringInSeat(&state) == ref_bring_in(up, live, seats, high));
        }
    }

    /* Four to eight seats: random deals from the full deck. */
    for (k = 0; k < 2000; ++k)
    {
        pe_stud_street_state_t state;
        int up[MAX_SEATS] = {0}, live[MAX_SEATS] = {0};
        mask_t used = MASK_EMPTY;

        seats = 4 + (int)(next_rand() % (unsigned)(MAX_SEATS - 3));
        PeStud_StateInit(&state, seats, game, 0);
        for (i = 0; i < seats; ++i)
        {
            int card;
            do
            {
                card = (int)(next_rand() % MODERN_DECK_SIZE);
            } while (mask_is_set(used, card));
            used = mask_set(used, card);
            assert(PeStud_DealUp(&state, i, card));
            up[i] = card;
            live[i] = (next_rand() % 5) != 0;
            if (!live[i]) assert(PeStud_Fold(&state, i));
        }
        assert(PeStud_BringInSeat(&state) == ref_bring_in(up, live, seats, high));
    }
}

static void test_bring_in_exhaustive(void)
{
    bring_in_exhaustive_game(PE_STUD_GAME_HIGH);
    bring_in_exhaustive_game(PE_STUD_GAME_RAZZ);
    bring_in_exhaustive_game(PE_STUD_GAME_HILO);
    puts("gate 7stud.bring_in / razz.bring_in / 7stud_hilo*.bring_in: "
         "exhaustive and random deals match");
}

/* ------------------------------------------------------------------------- */
/* Gate: per-street action order                                             */
/* ------------------------------------------------------------------------- */

static int draw_card(mask_t *used)
{
    int card;
    do
    {
        card = (int)(next_rand() % MODERN_DECK_SIZE);
    } while (mask_is_set(*used, card));
    *used = mask_set(*used, card);
    return card;
}

/* Fill one street for every live seat, then move on until `last`. */
static void build_hand(pe_stud_street_state_t *state, int last, const int live[MAX_SEATS])
{
    mask_t used = MASK_EMPTY;
    int street, seat, i;

    for (street = PE_STUD_STREET_THIRD; street <= last; ++street)
    {
        for (seat = 0; seat < state->seats; ++seat)
        {
            if (!live[seat]) continue;
            for (i = 0; i < PeStud_StreetHidden(state->street); ++i)
                assert(PeStud_DealDown(state, seat, draw_card(&used)));
            for (i = 0; i < PeStud_StreetVisible(state->street); ++i)
                assert(PeStud_DealUp(state, seat, draw_card(&used)));
        }
        assert(PeStud_StreetComplete(state));
        if (street < last) assert(PeStud_AdvanceStreet(state));
    }
    assert(state->street == (pe_stud_street_t)last);
}

static void test_action_order(void)
{
    int trial;

    for (trial = 0; trial < 1500; ++trial)
    {
        pe_stud_street_state_t state;
        int up[MAX_SEATS][MAX_UP] = {{0}};
        int live[MAX_SEATS] = {0};
        /* Seven seats hold 49 of the 52 cards: the eighth would need 56 and
         * the deck cannot pay. Deck exhaustion is still an open hole (#534). */
        int seats = 2 + (int)(next_rand() % 6u);
        int game = (int)(next_rand() % 3);
        int dealer = (int)(next_rand() % (unsigned)seats);
        int last = PE_STUD_STREET_THIRD + (int)(next_rand() % 5);
        int expected, actual, seat, card;

        for (seat = 0; seat < seats; ++seat) live[seat] = (next_rand() % 6) != 0;
        /* At least two seats see the street: the action order is undefined
         * with fewer, and that case has its own check below. */
        {
            int count = 0;
            for (seat = 0; seat < seats; ++seat) count += live[seat];
            while (count < 2)
            {
                int pick = (int)(next_rand() % (unsigned)seats);
                if (!live[pick])
                {
                    live[pick] = 1;
                    count++;
                }
            }
        }
        PeStud_StateInit(&state, seats, (pe_stud_game_t)game, dealer);
        for (seat = 0; seat < seats; ++seat)
            if (!live[seat]) assert(PeStud_Fold(&state, seat));
        build_hand(&state, last, live);

        for (seat = 0; seat < seats; ++seat)
            for (card = 0; card < state.n_up[seat]; ++card) up[seat][card] = state.up[seat][card];

        /* Third street: after the bring-in. Later streets: best board. */
        if (state.street == PE_STUD_STREET_THIRD)
        {
            int first_up[MAX_SEATS] = {0};
            int bring_in;

            for (seat = 0; seat < seats; ++seat) first_up[seat] = up[seat][0];
            bring_in = ref_bring_in(first_up, live, seats, game == PE_STUD_GAME_RAZZ);
            expected = ref_first_to_act(up, state.n_up, live, seats, dealer,
                                        game == PE_STUD_GAME_RAZZ, bring_in);
            assert(PeStud_BringInSeat(&state) == bring_in);
        }
        else
        {
            expected = ref_first_to_act(up, state.n_up, live, seats, dealer,
                                        game == PE_STUD_GAME_RAZZ, -1);
        }
        actual = PeStud_FirstToAct(&state);
        if (expected != actual)
        {
            printf("mismatch street=%s game=%d seats=%d dealer=%d expected=%d got=%d\n",
                   PeStud_StreetName(state.street), game, seats, dealer, expected, actual);
            for (seat = 0; seat < seats; ++seat)
            {
                printf("  seat %d live=%d up:", seat, live[seat]);
                for (card = 0; card < state.n_up[seat]; ++card)
                    printf(" %d/%d", MODERN_GET_RANK(state.up[seat][card]),
                           MODERN_GET_SUIT(state.up[seat][card]));
                printf("\n");
            }
        }
        assert(expected == actual);
    }

    /* One live seat left: no action. */
    {
        pe_stud_street_state_t state;
        int live[MAX_SEATS] = {1, 1, 1};
        PeStud_StateInit(&state, 3, PE_STUD_GAME_HIGH, 0);
        build_hand(&state, PE_STUD_STREET_FOURTH, live);
        assert(PeStud_FirstToAct(&state) >= 0);
        assert(PeStud_Fold(&state, 0) && PeStud_Fold(&state, 1));
        assert(PeStud_FirstToAct(&state) == -1);
    }
    puts("gate 7stud.street_order / razz.street_order: action seat matches the reference");
}

/* ------------------------------------------------------------------------- */
/* Gate: board ranking, pinned by anchor hands                              */
/* ------------------------------------------------------------------------- */

/* Deal a hand up to `last` with the given up cards, in deal order. The hidden
 * cards take the lowest cards the hand does not hold and the anchor does not
 * plan to turn up, so the visible board of an anchor stays readable. */
static void deal_anchor_hand(pe_stud_street_state_t *state, int last,
                             const int up[MAX_SEATS][MAX_UP])
{
    mask_t planned = MASK_EMPTY;
    int street, seat, i;

    for (seat = 0; seat < state->seats; ++seat)
        for (i = 0; i < MAX_UP; ++i) planned = mask_set(planned, up[seat][i]);

    for (street = PE_STUD_STREET_THIRD; street <= last; ++street)
    {
        for (seat = 0; seat < state->seats; ++seat)
        {
            if (PeStud_StreetVisible(state->street) > 0)
                assert(PeStud_DealUp(state, seat, up[seat][street - PE_STUD_STREET_THIRD]));
            for (i = 0; i < PeStud_StreetHidden(state->street); ++i)
            {
                int card = 0;
                while (card < MODERN_DECK_SIZE &&
                       (mask_is_set(state->dealt, card) || mask_is_set(planned, card)))
                    ++card;
                assert(card < MODERN_DECK_SIZE);
                assert(PeStud_DealDown(state, seat, card));
            }
        }
        assert(PeStud_StreetComplete(state));
        if (street < last) assert(PeStud_AdvanceStreet(state));
    }
}

/* Two seats, dealer at 0, no tie: the boards decide on their own. */
static void expect_first_to_act(pe_stud_game_t game, int last,
                                const int up[MAX_SEATS][MAX_UP], int expected)
{
    pe_stud_street_state_t state;
    int actual;

    PeStud_StateInit(&state, 2, game, 0);
    deal_anchor_hand(&state, last, up);
    actual = PeStud_FirstToAct(&state);
    if (actual != expected)
    {
        printf("board anchor game=%d street=%s expected=%d got=%d\n", (int)game,
               PeStud_StreetName(state.street), expected, actual);
        printf("  seat 0 up:");
        for (int i = 0; i < state.n_up[0]; ++i)
            printf(" %d/%d", MODERN_GET_RANK(state.up[0][i]), MODERN_GET_SUIT(state.up[0][i]));
        printf("\n  seat 1 up:");
        for (int i = 0; i < state.n_up[1]; ++i)
            printf(" %d/%d", MODERN_GET_RANK(state.up[1][i]), MODERN_GET_SUIT(state.up[1][i]));
        printf("\n");
    }
    assert(actual == expected);
}

static void test_board_rank_anchors(void)
{
    /* Fourth street: one up card from third street plus one more.
     * Seat 0 holds a high card, seat 1 a pair of nines. */
    const int fourth[2][MAX_UP] = {
        {MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_CLUBS),
         MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_DIAMONDS)},
        {MODERN_MAKE_CARD(MODERN_RANK_9, MODERN_SUIT_HEARTS),
         MODERN_MAKE_CARD(MODERN_RANK_9, MODERN_SUIT_SPADES)}
    };
    /* Sixth street, four up cards. Seat 0 holds two pair, seat 1 a pair. */
    const int two_pair[2][MAX_UP] = {
        {MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_CLUBS),
         MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_DIAMONDS),
         MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_SPADES),
         MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_HEARTS)},
        {MODERN_MAKE_CARD(MODERN_RANK_A, MODERN_SUIT_CLUBS),
         MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_HEARTS),
         MODERN_MAKE_CARD(MODERN_RANK_A, MODERN_SUIT_SPADES),
         MODERN_MAKE_CARD(MODERN_RANK_3, MODERN_SUIT_DIAMONDS)}
    };
    /* Sixth street again. Seat 0 holds trips, seat 1 two pair. */
    const int trips[2][MAX_UP] = {
        {MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_CLUBS),
         MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_DIAMONDS),
         MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_SPADES),
         MODERN_MAKE_CARD(MODERN_RANK_3, MODERN_SUIT_HEARTS)},
        {MODERN_MAKE_CARD(MODERN_RANK_A, MODERN_SUIT_CLUBS),
         MODERN_MAKE_CARD(MODERN_RANK_A, MODERN_SUIT_DIAMONDS),
         MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_CLUBS),
         MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_DIAMONDS)}
    };

    /* Stud high: the bigger grouping acts first. */
    expect_first_to_act(PE_STUD_GAME_HIGH, PE_STUD_STREET_FOURTH, fourth, 1);
    expect_first_to_act(PE_STUD_GAME_HIGH, PE_STUD_STREET_SIXTH, two_pair, 0);
    expect_first_to_act(PE_STUD_GAME_HIGH, PE_STUD_STREET_SIXTH, trips, 0);

    /* Razz: the same boards turn round, because a pair is worse than a high
     * card and every extra pair is worse again. */
    expect_first_to_act(PE_STUD_GAME_RAZZ, PE_STUD_STREET_FOURTH, fourth, 0);
    expect_first_to_act(PE_STUD_GAME_RAZZ, PE_STUD_STREET_SIXTH, two_pair, 1);
    expect_first_to_act(PE_STUD_GAME_RAZZ, PE_STUD_STREET_SIXTH, trips, 1);

    puts("gate 7stud.street_order / razz.street_order: anchor boards rank as the rules say");
}

/* ------------------------------------------------------------------------- */
/* Gate: street advance and deal limits                                      */
/* ------------------------------------------------------------------------- */

static void test_advance(void)
{
    pe_stud_street_state_t state;
    int next_card = 0;

    PeStud_StateInit(&state, 3, PE_STUD_GAME_HIGH, 0);
    assert(state.street == PE_STUD_STREET_THIRD);
    assert(PeStud_StreetComplete(&state) == false);
    assert(PeStud_AdvanceStreet(&state) == false);

    for (int street = PE_STUD_STREET_THIRD; street <= PE_STUD_STREET_SEVENTH; ++street)
    {
        int seat, i;
        for (seat = 0; seat < 3; ++seat)
        {
            for (i = 0; i < PeStud_StreetHidden(state.street); ++i)
                assert(PeStud_DealDown(&state, seat, next_card++));
            for (i = 0; i < PeStud_StreetVisible(state.street); ++i)
                assert(PeStud_DealUp(&state, seat, next_card++));
        }
        assert(PeStud_StreetComplete(&state));
        if (street < PE_STUD_STREET_SEVENTH)
        {
            assert(PeStud_AdvanceStreet(&state));
            assert(state.street == street + 1);
        }
    }
    /* Seven cards per seat: four up, three down. */
    for (int seat = 0; seat < 3; ++seat)
    {
        assert(state.n_up[seat] == 4);
        assert(state.n_down[seat] == 3);
    }
    assert(PeStud_AdvanceStreet(&state));
    assert(state.street == PE_STUD_STREET_SHOWDOWN);
    assert(PeStud_StreetComplete(&state));
    assert(PeStud_FirstToAct(&state) == -1);
    assert(PeStud_BringInSeat(&state) == -1);

    /* Refusals: a fifth up card, a repeated card, a card off the deck, a
     * folded seat, and a seat outside the table. */
    {
        pe_stud_street_state_t fresh;

        PeStud_StateInit(&fresh, 2, PE_STUD_GAME_HIGH, 0);
        assert(PeStud_DealUp(&fresh, 0, 0));
        assert(PeStud_DealUp(&fresh, 0, 1) == false); /* one up card on third */
        assert(PeStud_DealDown(&fresh, 0, 1));
        assert(PeStud_DealDown(&fresh, 0, 1) == false); /* repeated card */
        assert(PeStud_DealDown(&fresh, 0, MODERN_DECK_SIZE) == false);
        assert(PeStud_DealDown(&fresh, 0, -1) == false);
        assert(PeStud_DealDown(&fresh, 2, 2) == false);
        assert(PeStud_Fold(&fresh, 0));
        assert(PeStud_DealDown(&fresh, 0, 3) == false);
    }
    puts("gate stud.street_advance: card counts and refusals match the rules");
}

int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    test_street_shape();
    test_gate_status();
    test_bring_in_anchor();
    test_bring_in_exhaustive();
    test_action_order();
    test_board_rank_anchors();
    test_advance();
    puts("stud street state machine tests passed");
    return 0;
}
