/* test_stud_draw_street_gates.c
 *
 * Issue #534: per-street gates for Stud high, Stud Hi/Lo, Razz, Badugi,
 * 2-7 triple draw, A-5 triple draw, 2-7 single draw and 5-card draw high.
 *
 * The fixture in docs/cfr/research/stud_draw_street_gates.json describes every
 * street of the nine games. The generated header in tests/fixtures/ holds the
 * same data. This test checks two things:
 *
 *   1. the fixture matches the engine, so the document cannot drift;
 *   2. the gates marked "tested" agree with an independent reference written
 *      here from the rules, with no call into the evaluator being tested.
 *
 * Gates marked "unsupported" have no code to test. The fixture lists them with
 * the missing code path, and the summary below prints the count.
 */

#include <assert.h>
#include <stdio.h>
#include <string.h>

#include <poker_eval/core/enumdefs.h>
#include <poker_eval/core/eval.h>
#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/core/cardmask_compat.h>
#include <poker_eval/core/low_eval.h>
#include <poker_eval/core/low_qualifier.h>
#include <poker_eval/games/badugi_eval.h>
#include <poker_eval/games/eval_low.h>
#include <poker_eval/games/eval_low27.h>
#include <poker_eval/games/triple_draw.h>
#include <poker_eval/engine/solvers/cfr/draw_chance.h>
#include <poker_eval/engine/stud_betting.h>
#include <poker_eval/engine/stud_streets.h>

#include "fixtures/stud_draw_street_gates.h"

#define MAX_HAND 7

/* ------------------------------------------------------------------------- */
/* Small helpers                                                              */
/* ------------------------------------------------------------------------- */

static unsigned rng_state = 0x9e3779b9u;

static unsigned next_rand(void)
{
    unsigned x = rng_state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    rng_state = x;
    return x;
}

static int card_rank(int card) { return card % MODERN_RANK_COUNT; }
static int card_suit(int card) { return card / MODERN_RANK_COUNT; }

/* Ace low: 1, deuce: 2, ... king: 13. */
static int rank_value(int card)
{
    int rank = card_rank(card);
    return (rank == MODERN_RANK_A) ? 1 : rank + 2;
}

/* Ace high: 2 ... 14. */
static int rank_value_27(int card) { return card_rank(card) + 2; }

static mask_t random_hand(int count)
{
    mask_t mask = MASK_EMPTY;
    while (mask_popcount(mask) < count)
    {
        int card = (int)(next_rand() % MODERN_DECK_SIZE);
        mask = mask_set(mask, card);
    }
    return mask;
}

static int hand_cards(mask_t hand, int out[MAX_HAND])
{
    int count = 0;
    assert(mask_popcount(hand) <= MAX_HAND);
    for (int card = 0; card < MODERN_DECK_SIZE; ++card)
        if (mask_is_set(hand, card)) out[count++] = card;
    return count;
}

static int cmp_int(int a, int b) { return (a > b) - (a < b); }

static int desc_cmp(const int *a, const int *b, int n)
{
    for (int i = 0; i < n; ++i)
        if (a[i] != b[i]) return cmp_int(a[i], b[i]);
    return 0;
}

static void sort_desc(int *values, int n)
{
    for (int i = 0; i < n; ++i)
        for (int j = i + 1; j < n; ++j)
            if (values[j] > values[i])
            {
                int tmp = values[i];
                values[i] = values[j];
                values[j] = tmp;
            }
}

/* ------------------------------------------------------------------------- */
/* Reference: standard five-card ranking, used by A-5 and 2-7                 */
/* ------------------------------------------------------------------------- */

/* Category order follows the standard ranking. For A-5 the straights and
 * flushes are switched off and the aces are low. For 2-7 the aces are high and
 * the two penalties are on, which makes a straight or a flush worse than any
 * hand without one, exactly as the 2-7 rules say. Lower category and lower
 * ranks are the better hand. */
typedef struct
{
    int category;
    int n;
    int rank[5];
} ref_std_t;

static ref_std_t ref_std_eval(const int cards[5], int ace_low, int with_straights)
{
    ref_std_t out;
    int ranks[5];
    int counts[15];
    int distinct = 0;
    int flush = 1;
    int straight = 0;
    int min_rank = 15;
    int max_rank = 0;
    int quads = -1, trips = -1, pairs = 0, pair_high = -1, pair_low = -1;

    memset(counts, 0, sizeof(counts));
    for (int i = 0; i < 5; ++i)
    {
        int rank = ace_low ? rank_value(cards[i]) : rank_value_27(cards[i]);
        ranks[i] = rank;
        if (card_suit(cards[i]) != card_suit(cards[0])) flush = 0;
        if (counts[rank]++ == 0) distinct++;
        if (rank < min_rank) min_rank = rank;
        if (rank > max_rank) max_rank = rank;
    }
    sort_desc(ranks, 5);
    if (with_straights && distinct == 5 && max_rank - min_rank == 4)
    {
        straight = 1;
        /* Ace high: A-2-3-4-5 is not a straight in 2-7. */
        if (!ace_low && ranks[0] == 14 && ranks[1] == 5) straight = 0;
    }

    for (int rank = 14; rank >= 1; --rank)
    {
        if (counts[rank] == 4) quads = rank;
        else if (counts[rank] == 3) trips = rank;
        else if (counts[rank] == 2)
        {
            if (pair_high < 0) pair_high = rank;
            else pair_low = rank;
            pairs++;
        }
    }

    memset(out.rank, 0, sizeof(out.rank));
    out.n = 0;
    if (with_straights && straight && flush)
    {
        out.category = 8;
        out.rank[0] = ranks[0];
        out.n = 1;
    }
    else if (with_straights && flush)
    {
        out.category = 5;
        for (int i = 0; i < 5; ++i) out.rank[i] = ranks[i];
        out.n = 5;
    }
    else if (with_straights && straight)
    {
        out.category = 4;
        out.rank[0] = ranks[0];
        out.n = 1;
    }
    else if (quads >= 0)
    {
        int k = 1;
        out.category = 7;
        out.rank[0] = quads;
        for (int i = 0; i < 5; ++i)
            if (ranks[i] != quads) out.rank[k++] = ranks[i];
        out.n = 2;
    }
    else if (trips >= 0 && pairs >= 1)
    {
        out.category = 6;
        out.rank[0] = trips;
        out.rank[1] = pair_high;
        out.n = 2;
    }
    else if (trips >= 0)
    {
        int k = 1;
        out.category = 3;
        out.rank[0] = trips;
        for (int i = 0; i < 5 && k < 3; ++i)
            if (ranks[i] != trips) out.rank[k++] = ranks[i];
        out.n = 3;
    }
    else if (pairs == 2)
    {
        out.category = 2;
        out.rank[0] = pair_high;
        out.rank[1] = pair_low;
        for (int i = 0; i < 5; ++i)
            if (counts[ranks[i]] == 1)
            {
                out.rank[2] = ranks[i];
                break;
            }
        out.n = 3;
    }
    else if (pairs == 1)
    {
        out.category = 1;
        out.rank[0] = pair_high;
        int k = 1;
        for (int i = 0; i < 5 && k < 4; ++i)
            if (counts[ranks[i]] == 1) out.rank[k++] = ranks[i];
        out.n = 4;
    }
    else
    {
        out.category = 0;
        for (int i = 0; i < 5; ++i) out.rank[i] = ranks[i];
        out.n = 5;
    }
    return out;
}

static int ref_std_cmp(const ref_std_t *a, const ref_std_t *b)
{
    if (a->category != b->category) return cmp_int(a->category, b->category);
    for (int i = 0; i < a->n && i < b->n; ++i)
        if (a->rank[i] != b->rank[i]) return cmp_int(a->rank[i], b->rank[i]);
    return 0;
}

/* A-5: same ranking, aces low, straights and flushes ignored. */
static int ref_a5_cmp(const int a[5], const int b[5])
{
    ref_std_t ra = ref_std_eval(a, 1, 0);
    ref_std_t rb = ref_std_eval(b, 1, 0);
    return ref_std_cmp(&ra, &rb);
}

/* 2-7: same ranking, aces high, straights and flushes count against the hand. */
static int ref27_cmp(const ref_std_t *a, const ref_std_t *b) { return ref_std_cmp(a, b); }

/* Best five-card 2-7 hand of a bigger hand: the lowest of its five-card
 * subsets under the standard ranking, because the worst high hand wins. */
static ref_std_t ref27_best_of_seven(const int cards[MAX_HAND], int n)
{
    ref_std_t best;
    int found = 0;

    for (int a = 0; a < n; ++a)
        for (int b = a + 1; b < n; ++b)
            for (int c = b + 1; c < n; ++c)
                for (int d = c + 1; d < n; ++d)
                    for (int e = d + 1; e < n; ++e)
                    {
                        int sub[5] = {cards[a], cards[b], cards[c], cards[d], cards[e]};
                        ref_std_t value = ref_std_eval(sub, 0, 1);
                        if (!found || ref_std_cmp(&value, &best) < 0)
                        {
                            best = value;
                            found = 1;
                        }
                    }
    assert(found);
    return best;
}

/* ------------------------------------------------------------------------- */
/* Reference: badugi                                                          */
/* ------------------------------------------------------------------------- */

typedef struct
{
    int size;
    int rank[4]; /* high first, ace low */
} ref_badugi_t;

/* Best badugi of the hand: the largest subset with distinct ranks and suits,
 * then the lowest high card. */
static ref_badugi_t ref_badugi_eval(const int cards[5], int n)
{
    ref_badugi_t best;
    best.size = 0;
    for (int i = 0; i < 4; ++i) best.rank[i] = 0;
    for (int mask = 1; mask < (1 << n); ++mask)
    {
        int subset[5];
        int count = 0;
        int ranks[15], suits[4];
        int key[5];
        int ok = 1;
        memset(ranks, 0, sizeof(ranks));
        memset(suits, 0, sizeof(suits));
        for (int i = 0; i < n; ++i)
            if (mask & (1 << i)) subset[count++] = cards[i];
        if (count < best.size) continue;
        for (int i = 0; i < count; ++i)
        {
            int r = rank_value(subset[i]);
            int s = card_suit(subset[i]);
            if (ranks[r] || suits[s]) ok = 0;
            ranks[r] = 1;
            suits[s] = 1;
        }
        if (!ok) continue;
        for (int i = 0; i < count; ++i) key[i] = rank_value(subset[i]);
        sort_desc(key, count);
        if (count > best.size || (count == best.size && desc_cmp(key, best.rank, count) < 0))
        {
            best.size = count;
            for (int i = 0; i < 4; ++i) best.rank[i] = (i < count) ? key[i] : 0;
        }
    }
    return best;
}

static int ref_badugi_cmp(const ref_badugi_t *a, const ref_badugi_t *b)
{
    if (a->size != b->size) return cmp_int(b->size, a->size);
    return desc_cmp(a->rank, b->rank, a->size);
}

/* ------------------------------------------------------------------------- */
/* Fixture checks                                                             */
/* ------------------------------------------------------------------------- */

static int status_is_known(const char *status)
{
    for (int i = 0; i < PE_STREET_GATE_STATUS_COUNT; ++i)
        if (strcmp(status, PE_STREET_GATE_STATUS_VOCABULARY[i]) == 0) return 1;
    return 0;
}

static int count_status(const char *status)
{
    int total = 0;
    for (int g = 0; g < PE_STREET_GATE_GAME_COUNT; ++g)
        for (int i = 0; i < PE_STREET_GATE_GAMES[g].gate_count; ++i)
            if (strcmp(PE_STREET_GATE_GAMES[g].gate_status[i], status) == 0) total++;
    return total;
}

static void test_fixture_matches_engine(void)
{
    assert(PE_STREET_GATE_GAME_COUNT == 9);
    for (int g = 0; g < PE_STREET_GATE_GAME_COUNT; ++g)
    {
        const pe_street_gate_game_t *game = &PE_STREET_GATE_GAMES[g];
        enum_gameparams_t *params = enumGameParams((enum_game_t)game->game);
        int dealt = 0;

        assert(params != NULL);
        assert(game->players_min <= game->players_max);
        assert(game->final_uses <= game->final_cards);
        if (strcmp(game->id, "7stud_hilo8") == 0 ||
            strcmp(game->id, "7stud_hilo_noqual") == 0)
        {
            assert(params->hashipot == 1);
            assert(params->haslopot == 1);
        }
        if (strcmp(game->id, "5draw_high_std") == 0)
        {
            assert(params->hashipot == 1);
            assert(params->haslopot == 0);
        }
        /* The engine's own card count must agree with the fixture. */
        assert(params->maxpocket == game->final_cards);
        assert(game->street_count > 0);
        assert(game->gate_count > 0);

        for (int r = 0; r < game->street_count; ++r)
        {
            const pe_street_gate_row_t *row = &game->streets[r];
            assert(row->dealt == row->hidden + row->visible);
            assert(row->dealt >= 0 && row->draws >= 0);
            dealt += row->dealt;
        }
        assert(dealt == game->final_cards);

        for (int i = 0; i < game->gate_count; ++i)
        {
            assert(status_is_known(game->gate_status[i]));
            assert(game->gate_ids[i] != NULL && game->gate_ids[i][0] != '\0');
        }
    }
    /* This test backs the "tested" rows below. The counts stop a gate from
     * disappearing from the fixture without a test noticing. */
    assert(count_status("tested") == 73);
    assert(count_status("unsupported") == 9);
    puts("street gate fixture matches the engine");
}

/* ------------------------------------------------------------------------- */
/* Fixture column: the bet size of each street                              */
/* ------------------------------------------------------------------------- */

/* Deal a two-seat Stud hand up to `street`. Seat 0 shows 7-7 on fourth street
 * when `open_pair` is set; the cards are fixed so each board is readable. */
static void deal_stud_street(pe_stud_street_state_t *state, int street, int open_pair,
                             pe_stud_game_t game)
{
    const int down[2][PE_STUD_MAX_DOWN_CARDS] = {
        {MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_CLUBS),
         MODERN_MAKE_CARD(MODERN_RANK_3, MODERN_SUIT_CLUBS),
         MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_DIAMONDS)},
        {MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_CLUBS),
         MODERN_MAKE_CARD(MODERN_RANK_5, MODERN_SUIT_CLUBS),
         MODERN_MAKE_CARD(MODERN_RANK_3, MODERN_SUIT_DIAMONDS)}};
    const int up[2][PE_STUD_MAX_UP_CARDS] = {
        {MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_CLUBS),
         open_pair ? MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_DIAMONDS)
                   : MODERN_MAKE_CARD(MODERN_RANK_6, MODERN_SUIT_CLUBS),
         MODERN_MAKE_CARD(MODERN_RANK_9, MODERN_SUIT_SPADES),
         MODERN_MAKE_CARD(MODERN_RANK_A, MODERN_SUIT_SPADES)},
        {MODERN_MAKE_CARD(MODERN_RANK_T, MODERN_SUIT_HEARTS),
         MODERN_MAKE_CARD(MODERN_RANK_J, MODERN_SUIT_HEARTS),
         MODERN_MAKE_CARD(MODERN_RANK_Q, MODERN_SUIT_HEARTS),
         MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_HEARTS)}};

    PeStud_StateInit(state, 2, game, 0);
    for (int s = PE_STUD_STREET_THIRD; s <= street; ++s)
    {
        for (int seat = 0; seat < 2; ++seat)
        {
            if (s == PE_STUD_STREET_THIRD)
            {
                assert(PeStud_DealDown(state, seat, down[seat][0]));
                assert(PeStud_DealDown(state, seat, down[seat][1]));
                assert(PeStud_DealUp(state, seat, up[seat][0]));
            }
            else if (s == PE_STUD_STREET_SEVENTH)
                assert(PeStud_DealDown(state, seat, down[seat][2]));
            else
                assert(PeStud_DealUp(state, seat, up[seat][s - PE_STUD_STREET_THIRD]));
        }
        assert(PeStud_StreetComplete(state));
        if (s < street) assert(PeStud_AdvanceStreet(state));
    }
}

static const char *fixture_bet(const char *game_id, pe_stud_street_t street)
{
    for (int g = 0; g < PE_STREET_GATE_GAME_COUNT; ++g)
    {
        const pe_street_gate_game_t *game = &PE_STREET_GATE_GAMES[g];
        if (strcmp(game->id, game_id) != 0) continue;
        for (int r = 0; r < game->street_count; ++r)
            if (strcmp(game->streets[r].street, PeStud_StreetName(street)) == 0)
                return game->streets[r].bet;
    }
    return NULL;
}

/* The fixture states the bet size of every Stud street. The engine must agree,
 * so a change on one side alone fails here and not in a solver later. In
 * particular third street shows one up card per seat, so no pair can show and
 * the big amount is never on offer there. */
static void test_bet_column(void)
{
    static const char *const games[4] = {"7stud_high", "razz", "7stud_hilo8",
                                          "7stud_hilo_noqual"};
    static const pe_stud_game_t engine_games[4] = {PE_STUD_GAME_HIGH,
                                                   PE_STUD_GAME_RAZZ,
                                                   PE_STUD_GAME_HILO,
                                                   PE_STUD_GAME_HILO};
    const pe_stud_betting_rules_t rules = PeStud_DefaultBettingRules();

    for (int g = 0; g < 4; ++g)
        for (int street = PE_STUD_STREET_THIRD; street <= PE_STUD_STREET_SEVENTH; ++street)
        {
            pe_stud_street_state_t state;
            const char *bet;
            int64_t sizes[2];

            deal_stud_street(&state, street, 0, engine_games[g]);
            bet = fixture_bet(games[g], (pe_stud_street_t)street);
            assert(bet != NULL);
            assert(PeStud_AllowedBets(&state, &rules, sizes) == 1);
            if (street == PE_STUD_STREET_THIRD)
            {
                assert(strcmp(bet, "small") == 0);
                assert(sizes[0] == rules.small_bet);
            }
            else if (street == PE_STUD_STREET_FOURTH)
            {
                assert(strcmp(bet, "small_or_big_if_open_pair") == 0);
                assert(sizes[0] == rules.small_bet);
            }
            else
            {
                assert(strcmp(bet, "big") == 0);
                assert(sizes[0] == rules.big_bet);
            }
        }

    /* The fourth-street option is real: a pair showing offers both amounts. */
    {
        pe_stud_street_state_t state;
        int64_t sizes[2];

        deal_stud_street(&state, PE_STUD_STREET_FOURTH, 1, PE_STUD_GAME_HIGH);
        assert(strcmp(fixture_bet("7stud_high", PE_STUD_STREET_FOURTH),
                      "small_or_big_if_open_pair") == 0);
        assert(PeStud_AllowedBets(&state, &rules, sizes) == 2);
        assert(sizes[0] == rules.small_bet && sizes[1] == rules.big_bet);
    }

    /* No street may claim the open-pair option except fourth street. */
    for (int g = 0; g < PE_STREET_GATE_GAME_COUNT; ++g)
    {
        const pe_street_gate_game_t *game = &PE_STREET_GATE_GAMES[g];
        for (int r = 0; r < game->street_count; ++r)
            if (strcmp(game->streets[r].bet, "small_or_big_if_open_pair") == 0)
                assert(strcmp(game->streets[r].street, "fourth") == 0);
    }
    puts("fixture bet column matches the Stud betting rules");
}

/* ------------------------------------------------------------------------- */
/* Fixture column: who brings in on third street                             */
/* ------------------------------------------------------------------------- */

static const char *fixture_action(const char *game_id, pe_stud_street_t street)
{
    for (int g = 0; g < PE_STREET_GATE_GAME_COUNT; ++g)
    {
        const pe_street_gate_game_t *game = &PE_STREET_GATE_GAMES[g];
        if (strcmp(game->id, game_id) != 0) continue;
        for (int r = 0; r < game->street_count; ++r)
            if (strcmp(game->streets[r].street, PeStud_StreetName(street)) == 0)
                return game->streets[r].action;
    }
    return NULL;
}

/* The lowest and the highest up card sit on different seats: seat 0 shows
 * K-diamonds and seat 1 shows 2-clubs, so the rule alone decides the seat. The
 * bring-in reads up cards only. */
static void deal_bring_in_hand(pe_stud_street_state_t *state, pe_stud_game_t game)
{
    PeStud_StateInit(state, 2, game, 0);
    assert(PeStud_DealUp(state, 0, MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_DIAMONDS)));
    assert(PeStud_DealUp(state, 1, MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_CLUBS)));
}

/* The fixture says who brings in on third street. The engine must pick the same
 * seat, so a change in the table or in PeStud_BringInSeat alone fails here. The
 * other streets name the board, which is not the bring-in, so an action string
 * this test does not know fails the build too. */
static void test_bring_in_column(void)
{
    static const char *const games[4] = {"7stud_high", "razz", "7stud_hilo8",
                                          "7stud_hilo_noqual"};
    static const pe_stud_game_t engine_games[4] = {PE_STUD_GAME_HIGH,
                                                   PE_STUD_GAME_RAZZ,
                                                   PE_STUD_GAME_HILO,
                                                   PE_STUD_GAME_HILO};

    for (int g = 0; g < 4; ++g)
    {
        pe_stud_street_state_t state;
        const char *action;
        int seat;

        deal_bring_in_hand(&state, engine_games[g]);
        action = fixture_action(games[g], PE_STUD_STREET_THIRD);
        assert(action != NULL);

        if (strcmp(action, "lowest_up_card_brings_in") == 0)
            seat = 1; /* the 2, ace low */
        else if (strcmp(action, "highest_up_card_brings_in") == 0)
            seat = 0; /* the king */
        else
            assert(0 && "third street must name the card that brings in");

        assert(PeStud_BringInSeat(&state) == seat);
    }
    puts("fixture third-street action column matches PeStud_BringInSeat");
}

/* ------------------------------------------------------------------------- */
/* Gate: Stud high showdown                                                   */
/* ------------------------------------------------------------------------- */

static void test_stud_high_showdown(void)
{
    int high_is_better;
    /* Anchor: king high beats seven high in a high game. */
    {
        mask_t weak = MASK_EMPTY, strong = MASK_EMPTY;
        int hw[5] = {MODERN_MAKE_CARD(MODERN_RANK_K, 0), MODERN_MAKE_CARD(MODERN_RANK_Q, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_J, 2), MODERN_MAKE_CARD(MODERN_RANK_9, 3),
                     MODERN_MAKE_CARD(MODERN_RANK_8, 0)};
        int hs[5] = {MODERN_MAKE_CARD(MODERN_RANK_7, 0), MODERN_MAKE_CARD(MODERN_RANK_5, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_4, 0), MODERN_MAKE_CARD(MODERN_RANK_3, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_2, 2)};
        HandVal vw, vs;
        for (int i = 0; i < 5; ++i)
        {
            weak = mask_set(weak, hw[i]);
            strong = mask_set(strong, hs[i]);
        }
        vw = StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(weak), 5);
        vs = StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(strong), 5);
        assert(vs != vw);
        /* King high beats seven high here. Read the direction from that pair
         * instead of assuming how HandVal orders its fields. */
        high_is_better = vw > vs;
    }

    for (int trial = 0; trial < 400; ++trial)
    {
        mask_t seven = random_hand(7);
        int cards[MAX_HAND];
        int n = hand_cards(seven, cards);
        HandVal full = StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(seven), 7);
        HandVal best = 0;
        int found = 0;
        assert(n == 7);
        for (int a = 0; a < n; ++a)
            for (int b = a + 1; b < n; ++b)
                for (int c = b + 1; c < n; ++c)
                    for (int d = c + 1; d < n; ++d)
                        for (int e = d + 1; e < n; ++e)
                        {
                            mask_t sub = MASK_EMPTY;
                            HandVal value;
                            sub = mask_set(sub, cards[a]);
                            sub = mask_set(sub, cards[b]);
                            sub = mask_set(sub, cards[c]);
                            sub = mask_set(sub, cards[d]);
                            sub = mask_set(sub, cards[e]);
                            value = StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(sub), 5);
                            if (!found ||
                                (high_is_better ? value > best : value < best))
                            {
                                best = value;
                                found = 1;
                            }
                        }
        assert(found && full == best);
    }
    puts("gate 7stud.showdown: best 5 of 7 matches 21 five-card evaluations");
}

/* ------------------------------------------------------------------------- */
/* Gate: Razz showdown (A-5 low, best 5 of 7)                                 */
/* ------------------------------------------------------------------------- */

static LowHandVal a5_seven(mask_t seven)
{
    return StdDeck_Lowball_EVAL(mask_t_to_cardmask(seven), 7);
}

static void test_razz_showdown(void)
{
    int high_is_better;
    {
        mask_t weak = MASK_EMPTY, strong = MASK_EMPTY;
        int hw[5] = {MODERN_MAKE_CARD(MODERN_RANK_K, 0), MODERN_MAKE_CARD(MODERN_RANK_Q, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_J, 2), MODERN_MAKE_CARD(MODERN_RANK_9, 3),
                     MODERN_MAKE_CARD(MODERN_RANK_8, 0)};
        int hs[5] = {MODERN_MAKE_CARD(MODERN_RANK_7, 0), MODERN_MAKE_CARD(MODERN_RANK_5, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_4, 0), MODERN_MAKE_CARD(MODERN_RANK_3, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_2, 2)};
        for (int i = 0; i < 5; ++i)
        {
            weak = mask_set(weak, hw[i]);
            strong = mask_set(strong, hs[i]);
        }
        assert(a5_seven(strong) != a5_seven(weak));
        high_is_better = a5_seven(strong) > a5_seven(weak);
    }

    /* Five-card order against the reference. */
    for (int trial = 0; trial < 500; ++trial)
    {
        mask_t a = random_hand(5);
        mask_t b = random_hand(5);
        int ca[5], cb[5];
        int cmp, native;
        hand_cards(a, ca);
        hand_cards(b, cb);
        cmp = ref_a5_cmp(ca, cb);
        native = cmp_int((int)StdDeck_Lowball_EVAL(mask_t_to_cardmask(a), 5),
                         (int)StdDeck_Lowball_EVAL(mask_t_to_cardmask(b), 5));
        if (high_is_better) native = -native;
        assert(cmp == native);
    }

    /* Seven-card hands must equal the best of their 21 five-card subsets.
     * This is a consistency gate: the reference covers the five-card order
     * above, and this row checks that the seven-card path really picks a
     * five-card hand. */
    for (int trial = 0; trial < 300; ++trial)
    {
        mask_t seven = random_hand(7);
        int cards[MAX_HAND];
        int n = hand_cards(seven, cards);
        LowHandVal best = 0;
        int found = 0;
        assert(n == 7);
        for (int i = 0; i < n; ++i)
            for (int j = i + 1; j < n; ++j)
                for (int k = j + 1; k < n; ++k)
                    for (int l = k + 1; l < n; ++l)
                        for (int m = l + 1; m < n; ++m)
                        {
                            mask_t sub = MASK_EMPTY;
                            LowHandVal value;
                            sub = mask_set(sub, cards[i]);
                            sub = mask_set(sub, cards[j]);
                            sub = mask_set(sub, cards[k]);
                            sub = mask_set(sub, cards[l]);
                            sub = mask_set(sub, cards[m]);
                            value = StdDeck_Lowball_EVAL(mask_t_to_cardmask(sub), 5);
                            if (!found || (high_is_better ? value > best : value < best))
                            {
                                best = value;
                                found = 1;
                            }
                        }
        assert(found && a5_seven(seven) == best);
    }
    puts("gate razz.showdown: A-5 order matches the reference on 5 cards, and 7 cards picks a 5-card hand");
}

/* ------------------------------------------------------------------------- */
/* Gate: Stud Hi/Lo showdown (high, and A-5 low with or without qualifier)    */
/* ------------------------------------------------------------------------- */

/* A-5 8-or-better: five distinct ranks, all at most eight, ace low. */
static int ref_a5_qualifies8(const ref_std_t *value)
{
    return value->category == 0 && value->rank[0] <= 8;
}

/* Best A-5 low of seven cards, optionally restricted to the 8-or-better
 * qualifier. Returns 1 when a qualifying five-card hand exists. */
static int ref_best_a5_low7(mask_t seven, int eight_or_better, ref_std_t *out)
{
    int cards[MAX_HAND];
    int n = hand_cards(seven, cards);
    int found = 0;
    ref_std_t best;

    memset(&best, 0, sizeof(best));
    assert(n == 7);
    for (int a = 0; a < n; ++a)
        for (int b = a + 1; b < n; ++b)
            for (int c = b + 1; c < n; ++c)
                for (int d = c + 1; d < n; ++d)
                    for (int e = d + 1; e < n; ++e)
                    {
                        int sub[5] = {cards[a], cards[b], cards[c], cards[d], cards[e]};
                        ref_std_t value = ref_std_eval(sub, 1, 0);
                        if (eight_or_better && !ref_a5_qualifies8(&value))
                            continue;
                        if (!found || ref_std_cmp(&value, &best) < 0)
                        {
                            best = value;
                            found = 1;
                        }
                    }
    *out = best;
    return found;
}

static void test_stud_hilo_showdown(void)
{
    int low_bigger = 1;  /* 1 when a larger LowHandVal is the better hand */

    /* High side: anchor king high against seven high, then compare the engine
     * order with the reference on five cards and best five of seven. */
    {
        mask_t weak = MASK_EMPTY, strong = MASK_EMPTY;
        int hw[5] = {MODERN_MAKE_CARD(MODERN_RANK_K, 0), MODERN_MAKE_CARD(MODERN_RANK_Q, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_J, 2), MODERN_MAKE_CARD(MODERN_RANK_9, 3),
                     MODERN_MAKE_CARD(MODERN_RANK_8, 0)};
        int hs[5] = {MODERN_MAKE_CARD(MODERN_RANK_7, 0), MODERN_MAKE_CARD(MODERN_RANK_5, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_4, 0), MODERN_MAKE_CARD(MODERN_RANK_3, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_2, 2)};
        for (int i = 0; i < 5; ++i)
        {
            weak = mask_set(weak, hw[i]);
            strong = mask_set(strong, hs[i]);
        }
        assert(StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(weak), 5) >
               StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(strong), 5));
    }

    for (int trial = 0; trial < 200; ++trial)
    {
        mask_t a = random_hand(5), b = random_hand(5);
        int ca[5], cb[5];
        ref_std_t ra, rb;
        int cmp, native;
        hand_cards(a, ca);
        hand_cards(b, cb);
        ra = ref_std_eval(ca, 0, 1);
        rb = ref_std_eval(cb, 0, 1);
        cmp = ref_std_cmp(&ra, &rb);
        native = cmp_int((int)StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(a), 5),
                         (int)StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(b), 5));
        assert(native == cmp);
    }

    for (int trial = 0; trial < 200; ++trial)
    {
        mask_t seven = random_hand(7);
        int cards[MAX_HAND];
        int n = hand_cards(seven, cards);
        HandVal full = StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(seven), 7);
        HandVal best = 0;
        int found = 0;
        assert(n == 7);
        for (int a = 0; a < n; ++a)
            for (int b = a + 1; b < n; ++b)
                for (int c = b + 1; c < n; ++c)
                    for (int d = c + 1; d < n; ++d)
                        for (int e = d + 1; e < n; ++e)
                        {
                            mask_t sub = MASK_EMPTY;
                            HandVal value;
                            sub = mask_set(sub, cards[a]);
                            sub = mask_set(sub, cards[b]);
                            sub = mask_set(sub, cards[c]);
                            sub = mask_set(sub, cards[d]);
                            sub = mask_set(sub, cards[e]);
                            value = StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(sub), 5);
                            if (!found || value > best)
                            {
                                best = value;
                                found = 1;
                            }
                        }
        assert(found && full == best);
    }

    /* Low side: anchor 7-5-4-3-2 against K-Q-J-T-9 to read the direction. */
    {
        mask_t strong = MASK_EMPTY, weak = MASK_EMPTY;
        int hs[5] = {MODERN_MAKE_CARD(MODERN_RANK_7, 0), MODERN_MAKE_CARD(MODERN_RANK_5, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_4, 2), MODERN_MAKE_CARD(MODERN_RANK_3, 3),
                     MODERN_MAKE_CARD(MODERN_RANK_2, 0)};
        int hw[5] = {MODERN_MAKE_CARD(MODERN_RANK_K, 0), MODERN_MAKE_CARD(MODERN_RANK_Q, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_J, 2), MODERN_MAKE_CARD(MODERN_RANK_T, 3),
                     MODERN_MAKE_CARD(MODERN_RANK_9, 0)};
        LowHandVal vs, vw;
        for (int i = 0; i < 5; ++i)
        {
            strong = mask_set(strong, hs[i]);
            weak = mask_set(weak, hw[i]);
        }
        vs = pe_eval_low_a5(mask_t_to_cardmask(strong));
        vw = pe_eval_low_a5(mask_t_to_cardmask(weak));
        assert(vs != vw);
        low_bigger = (vs > vw) ? 1 : -1;
    }

    /* Five-card A-5 order and the 8-or-better qualifier against the
     * reference. */
    for (int trial = 0; trial < 300; ++trial)
    {
        mask_t a = random_hand(5), b = random_hand(5);
        int ca[5], cb[5];
        ref_std_t ra;
        LowHandVal va, vb;
        int cmp, native;
        hand_cards(a, ca);
        hand_cards(b, cb);
        va = pe_eval_low_a5(mask_t_to_cardmask(a));
        vb = pe_eval_low_a5(mask_t_to_cardmask(b));
        cmp = ref_a5_cmp(ca, cb);
        native = cmp_int((int)va, (int)vb);
        if (low_bigger > 0) native = -native;
        assert(cmp == native);
        ra = ref_std_eval(ca, 1, 0);
        assert((pe_low_qualify5(va, LOW_QUALIFIER_8) ? 1 : 0) ==
               ref_a5_qualifies8(&ra));
        assert(pe_low_qualify5(va, LOW_QUALIFIER_NONE));
    }

    /* Seven-card low: both qualifier modes compare the best five-card low of
     * each hand with the reference, and a hand with no 8-or-better low fails
     * the 8 qualifier. */
    for (int trial = 0; trial < 300; ++trial)
    {
        mask_t a = random_hand(7), b = random_hand(7);
        LowHandVal va = pe_eval_low_a5(mask_t_to_cardmask(a));
        LowHandVal vb = pe_eval_low_a5(mask_t_to_cardmask(b));

        for (int mode = 0; mode < 2; ++mode)
        {
            low_qualifier_t qualifier = (mode == 0) ? LOW_QUALIFIER_NONE
                                                    : LOW_QUALIFIER_8;
            int eight = (mode == 1);
            bool qa = pe_low_qualify5(va, qualifier);
            bool qb = pe_low_qualify5(vb, qualifier);
            ref_std_t ra, rb;
            int fa = ref_best_a5_low7(a, eight, &ra);
            int fb = ref_best_a5_low7(b, eight, &rb);
            assert((qa ? 1 : 0) == fa);
            assert((qb ? 1 : 0) == fb);
            if (fa && fb)
            {
                int native = cmp_int((int)va, (int)vb);
                if (low_bigger > 0) native = -native;
                assert(native == ref_std_cmp(&ra, &rb));
            }
        }
    }
    puts("gate 7stud_hilo8.showdown / 7stud_hilo_noqual.showdown: high and A-5 low "
         "match the reference, with and without the 8-or-better qualifier");
}

/* ------------------------------------------------------------------------- */
/* Gate: 2-7 showdown                                                         */
/* ------------------------------------------------------------------------- */

static void test_27_showdown(void)
{
    int high_is_better;
    {
        mask_t a = MASK_EMPTY, b = MASK_EMPTY;
        int ha[5] = {MODERN_MAKE_CARD(MODERN_RANK_7, 0), MODERN_MAKE_CARD(MODERN_RANK_5, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_4, 2), MODERN_MAKE_CARD(MODERN_RANK_3, 3),
                     MODERN_MAKE_CARD(MODERN_RANK_2, 0)};
        int hb[5] = {MODERN_MAKE_CARD(MODERN_RANK_K, 0), MODERN_MAKE_CARD(MODERN_RANK_Q, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_J, 2), MODERN_MAKE_CARD(MODERN_RANK_T, 3),
                     MODERN_MAKE_CARD(MODERN_RANK_9, 0)};
        for (int i = 0; i < 5; ++i)
        {
            a = mask_set(a, ha[i]);
            b = mask_set(b, hb[i]);
        }
        assert(TripleDraw_27_EVAL_N(mask_t_to_cardmask(a), 5) !=
               TripleDraw_27_EVAL_N(mask_t_to_cardmask(b), 5));
        high_is_better = TripleDraw_27_EVAL_N(mask_t_to_cardmask(a), 5) >
                         TripleDraw_27_EVAL_N(mask_t_to_cardmask(b), 5);
    }

    for (int trial = 0; trial < 500; ++trial)
    {
        mask_t a = random_hand(5);
        mask_t b = random_hand(5);
        int ca[5], cb[5];
        ref_std_t ra, rb;
        int cmp, native;
        hand_cards(a, ca);
        hand_cards(b, cb);
        ra = ref_std_eval(ca, 0, 1);
        rb = ref_std_eval(cb, 0, 1);
        cmp = ref27_cmp(&ra, &rb);
        native = cmp_int((int)TripleDraw_27_EVAL_N(mask_t_to_cardmask(a), 5),
                         (int)TripleDraw_27_EVAL_N(mask_t_to_cardmask(b), 5));
        if (high_is_better) native = -native;
        assert(cmp == native);
    }

    /* Two cards that cannot help must leave the value alone: 2-3-4-5-7 plus a
     * king and a pair of kings is still the 7-5-4-3-2. */
    {
        mask_t seven = MASK_EMPTY, five = MASK_EMPTY;
        int h7[7] = {MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_3, MODERN_SUIT_DIAMONDS),
                     MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_HEARTS),
                     MODERN_MAKE_CARD(MODERN_RANK_5, MODERN_SUIT_SPADES),
                     MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_DIAMONDS),
                     MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_HEARTS)};
        int h5[5] = {MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_5, MODERN_SUIT_SPADES),
                     MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_HEARTS),
                     MODERN_MAKE_CARD(MODERN_RANK_3, MODERN_SUIT_DIAMONDS),
                     MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_CLUBS)};

        for (int i = 0; i < 7; ++i) seven = mask_set(seven, h7[i]);
        for (int i = 0; i < 5; ++i) five = mask_set(five, h5[i]);
        assert(TripleDraw_27_EVAL_N(mask_t_to_cardmask(seven), 7) ==
               TripleDraw_27_EVAL_N(mask_t_to_cardmask(five), 5));
    }

    /* The seven-card path must drop a card that makes a straight: 2-3-4-5-6-7
     * plays the 7-5-4-3-2 and not the 3-4-5-6-7 straight. */
    {
        mask_t seven = MASK_EMPTY, five = MASK_EMPTY;
        int h7[7] = {MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_3, MODERN_SUIT_DIAMONDS),
                     MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_HEARTS),
                     MODERN_MAKE_CARD(MODERN_RANK_5, MODERN_SUIT_SPADES),
                     MODERN_MAKE_CARD(MODERN_RANK_6, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_DIAMONDS),
                     MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_HEARTS)};
        int h5[5] = {MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_DIAMONDS),
                     MODERN_MAKE_CARD(MODERN_RANK_5, MODERN_SUIT_SPADES),
                     MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_HEARTS),
                     MODERN_MAKE_CARD(MODERN_RANK_3, MODERN_SUIT_DIAMONDS),
                     MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_CLUBS)};

        for (int i = 0; i < 7; ++i) seven = mask_set(seven, h7[i]);
        for (int i = 0; i < 5; ++i) five = mask_set(five, h5[i]);
        assert(TripleDraw_27_EVAL_N(mask_t_to_cardmask(seven), 7) ==
               TripleDraw_27_EVAL_N(mask_t_to_cardmask(five), 5));
    }

    /* The same for a flush: five clubs plus the nine of diamonds play the
     * 9-5-4-3-2, because every five-card hand of clubs is a flush. */
    {
        mask_t seven = MASK_EMPTY, five = MASK_EMPTY;
        int h7[7] = {MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_3, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_5, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_9, MODERN_SUIT_DIAMONDS),
                     MODERN_MAKE_CARD(MODERN_RANK_K, MODERN_SUIT_HEARTS)};
        int h5[5] = {MODERN_MAKE_CARD(MODERN_RANK_9, MODERN_SUIT_DIAMONDS),
                     MODERN_MAKE_CARD(MODERN_RANK_5, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_3, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_CLUBS)};

        for (int i = 0; i < 7; ++i) seven = mask_set(seven, h7[i]);
        for (int i = 0; i < 5; ++i) five = mask_set(five, h5[i]);
        assert(TripleDraw_27_EVAL_N(mask_t_to_cardmask(seven), 7) ==
               TripleDraw_27_EVAL_N(mask_t_to_cardmask(five), 5));
    }

    /* Seven cards: the order matches the reference on the best 5 of 7. */
    for (int trial = 0; trial < 300; ++trial)
    {
        mask_t a = random_hand(7);
        mask_t b = random_hand(7);
        int ca[MAX_HAND], cb[MAX_HAND];
        ref_std_t ra, rb;
        int cmp, native;

        hand_cards(a, ca);
        hand_cards(b, cb);
        ra = ref27_best_of_seven(ca, 7);
        rb = ref27_best_of_seven(cb, 7);
        cmp = ref27_cmp(&ra, &rb);
        native = cmp_int((int)TripleDraw_27_EVAL_N(mask_t_to_cardmask(a), 7),
                         (int)TripleDraw_27_EVAL_N(mask_t_to_cardmask(b), 7));
        assert((cmp < 0) == (native < 0));
        assert((cmp > 0) == (native > 0));
    }

    /* A hand shorter than five cards keeps its old answer. */
    assert(TripleDraw_27_EVAL_N(mask_t_to_cardmask(random_hand(4)), 4) == LowHandVal_NOTHING);
    puts("gate 27_triple_draw.showdown: 5-card order matches the reference, and 7 cards pick the best 5 of 7");
}

/* ------------------------------------------------------------------------- */
/* Gate: 2-7 single draw showdown                                             */
/* ------------------------------------------------------------------------- */

static void test_27_single_draw_showdown(void)
{
    int high_is_better;
    {
        mask_t a = MASK_EMPTY, b = MASK_EMPTY;
        int ha[5] = {MODERN_MAKE_CARD(MODERN_RANK_7, 0), MODERN_MAKE_CARD(MODERN_RANK_5, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_4, 2), MODERN_MAKE_CARD(MODERN_RANK_3, 3),
                     MODERN_MAKE_CARD(MODERN_RANK_2, 0)};
        int hb[5] = {MODERN_MAKE_CARD(MODERN_RANK_K, 0), MODERN_MAKE_CARD(MODERN_RANK_Q, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_J, 2), MODERN_MAKE_CARD(MODERN_RANK_T, 3),
                     MODERN_MAKE_CARD(MODERN_RANK_9, 0)};
        for (int i = 0; i < 5; ++i)
        {
            a = mask_set(a, ha[i]);
            b = mask_set(b, hb[i]);
        }
        assert(StdDeck_Lowball27_EVAL_N(mask_t_to_cardmask(a), 5) !=
               StdDeck_Lowball27_EVAL_N(mask_t_to_cardmask(b), 5));
        high_is_better = StdDeck_Lowball27_EVAL_N(mask_t_to_cardmask(a), 5) >
                         StdDeck_Lowball27_EVAL_N(mask_t_to_cardmask(b), 5);
    }

    for (int trial = 0; trial < 500; ++trial)
    {
        mask_t a = random_hand(5);
        mask_t b = random_hand(5);
        int ca[5], cb[5];
        ref_std_t ra, rb;
        int cmp, native;
        hand_cards(a, ca);
        hand_cards(b, cb);
        ra = ref_std_eval(ca, 0, 1);
        rb = ref_std_eval(cb, 0, 1);
        cmp = ref27_cmp(&ra, &rb);
        native = cmp_int((int)StdDeck_Lowball27_EVAL_N(mask_t_to_cardmask(a), 5),
                         (int)StdDeck_Lowball27_EVAL_N(mask_t_to_cardmask(b), 5));
        if (high_is_better) native = -native;
        assert(cmp == native);
    }
    puts("gate 27_single_draw.showdown_5: 5-card 2-7 order matches the reference");
}

/* ------------------------------------------------------------------------- */
/* Gate: 5-card draw high showdown                                            */
/* ------------------------------------------------------------------------- */

static void test_5draw_high_showdown(void)
{
    int high_is_better;
    {
        mask_t a = MASK_EMPTY, b = MASK_EMPTY;
        int ha[5] = {MODERN_MAKE_CARD(MODERN_RANK_K, 0), MODERN_MAKE_CARD(MODERN_RANK_Q, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_J, 2), MODERN_MAKE_CARD(MODERN_RANK_9, 3),
                     MODERN_MAKE_CARD(MODERN_RANK_8, 0)};
        int hb[5] = {MODERN_MAKE_CARD(MODERN_RANK_7, 0), MODERN_MAKE_CARD(MODERN_RANK_5, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_4, 2), MODERN_MAKE_CARD(MODERN_RANK_3, 3),
                     MODERN_MAKE_CARD(MODERN_RANK_2, 0)};
        for (int i = 0; i < 5; ++i)
        {
            a = mask_set(a, ha[i]);
            b = mask_set(b, hb[i]);
        }
        assert(StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(a), 5) !=
               StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(b), 5));
        high_is_better = StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(a), 5) >
                         StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(b), 5);
    }

    for (int trial = 0; trial < 500; ++trial)
    {
        mask_t a = random_hand(5);
        mask_t b = random_hand(5);
        int ca[5], cb[5];
        ref_std_t ra, rb;
        int cmp, native;
        hand_cards(a, ca);
        hand_cards(b, cb);
        ra = ref_std_eval(ca, 0, 1);
        rb = ref_std_eval(cb, 0, 1);
        cmp = ref_std_cmp(&ra, &rb);
        native = cmp_int((int)StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(a), 5),
                         (int)StdDeck_StdRules_EVAL_N(mask_t_to_cardmask(b), 5));
        if (!high_is_better) native = -native;
        assert(cmp == native);
    }
    puts("gate 5draw_high_std.showdown_5: 5-card high order matches the reference");
}

/* ------------------------------------------------------------------------- */
/* Gate: A-5 triple draw showdown                                             */
/* ------------------------------------------------------------------------- */

static void test_a5_triple_draw_showdown(void)
{
    int high_is_better;
    {
        mask_t a = MASK_EMPTY, b = MASK_EMPTY;
        int ha[5] = {MODERN_MAKE_CARD(MODERN_RANK_7, 0), MODERN_MAKE_CARD(MODERN_RANK_5, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_4, 2), MODERN_MAKE_CARD(MODERN_RANK_3, 3),
                     MODERN_MAKE_CARD(MODERN_RANK_2, 0)};
        int hb[5] = {MODERN_MAKE_CARD(MODERN_RANK_K, 0), MODERN_MAKE_CARD(MODERN_RANK_Q, 1),
                     MODERN_MAKE_CARD(MODERN_RANK_J, 2), MODERN_MAKE_CARD(MODERN_RANK_T, 3),
                     MODERN_MAKE_CARD(MODERN_RANK_9, 0)};
        for (int i = 0; i < 5; ++i)
        {
            a = mask_set(a, ha[i]);
            b = mask_set(b, hb[i]);
        }
        assert(TripleDraw_A5_EVAL_N(mask_t_to_cardmask(a), 5) !=
               TripleDraw_A5_EVAL_N(mask_t_to_cardmask(b), 5));
        high_is_better = TripleDraw_A5_EVAL_N(mask_t_to_cardmask(a), 5) >
                         TripleDraw_A5_EVAL_N(mask_t_to_cardmask(b), 5);
    }

    for (int trial = 0; trial < 500; ++trial)
    {
        mask_t a = random_hand(5);
        mask_t b = random_hand(5);
        int ca[5], cb[5];
        int cmp, native;
        hand_cards(a, ca);
        hand_cards(b, cb);
        cmp = ref_a5_cmp(ca, cb);
        native = cmp_int((int)TripleDraw_A5_EVAL_N(mask_t_to_cardmask(a), 5),
                         (int)TripleDraw_A5_EVAL_N(mask_t_to_cardmask(b), 5));
        if (high_is_better) native = -native;
        assert(cmp == native);
    }

    /* Anchor: the wheel is best even as a straight or a flush, because A-5
     * ignores both. */
    {
        mask_t wheel = MASK_EMPTY, suited = MASK_EMPTY, six = MASK_EMPTY;
        int hw[5] = {MODERN_MAKE_CARD(MODERN_RANK_A, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_DIAMONDS),
                     MODERN_MAKE_CARD(MODERN_RANK_3, MODERN_SUIT_HEARTS),
                     MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_SPADES),
                     MODERN_MAKE_CARD(MODERN_RANK_5, MODERN_SUIT_CLUBS)};
        int hs[5] = {MODERN_MAKE_CARD(MODERN_RANK_A, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_3, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_5, MODERN_SUIT_CLUBS)};
        int h6[5] = {MODERN_MAKE_CARD(MODERN_RANK_A, MODERN_SUIT_CLUBS),
                     MODERN_MAKE_CARD(MODERN_RANK_2, MODERN_SUIT_DIAMONDS),
                     MODERN_MAKE_CARD(MODERN_RANK_3, MODERN_SUIT_HEARTS),
                     MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_SPADES),
                     MODERN_MAKE_CARD(MODERN_RANK_6, MODERN_SUIT_CLUBS)};
        for (int i = 0; i < 5; ++i)
        {
            wheel = mask_set(wheel, hw[i]);
            suited = mask_set(suited, hs[i]);
            six = mask_set(six, h6[i]);
        }
        assert(TripleDraw_A5_EVAL_N(mask_t_to_cardmask(wheel), 5) ==
               TripleDraw_A5_EVAL_N(mask_t_to_cardmask(suited), 5));
        assert(TripleDraw_A5_EVAL_N(mask_t_to_cardmask(wheel), 5) !=
               TripleDraw_A5_EVAL_N(mask_t_to_cardmask(six), 5));
        assert(ref_a5_cmp(hw, h6) < 0);
    }

    /* A-5 triple draw plays exactly five cards. */
    assert(TripleDraw_A5_EVAL_N(mask_t_to_cardmask(random_hand(4)), 4) ==
           LowHandVal_NOTHING);
    assert(TripleDraw_A5_EVAL_N(mask_t_to_cardmask(random_hand(7)), 7) ==
           LowHandVal_NOTHING);
    puts("gate a5_triple_draw.showdown_5: 5-card A-5 order matches the reference, "
         "straights and flushes ignored");
}

/* ------------------------------------------------------------------------- */
/* Gate: Badugi showdown                                                      */
/* ------------------------------------------------------------------------- */

static void test_badugi_showdown(void)
{
    /* The hand type of BadugiHandVal is the size of the best badugi minus one.
     * This gate reads that field and compares it with the reference search,
     * which tries every subset with distinct ranks and suits. */
    for (int trial = 0; trial < 500; ++trial)
    {
        int size = (trial % 3 == 0) ? 5 : 4;
        mask_t hand = random_hand(size);
        int cards[5];
        ref_badugi_t ref;
        BadugiHandVal value;
        hand_cards(hand, cards);
        ref = ref_badugi_eval(cards, size);
        assert(ref.size >= 1);
        value = StdDeck_BadugiRules_EVAL_N(mask_t_to_cardmask(hand), size);
        assert(BadugiHandVal_HANDTYPE(value) + 1 == ref.size);
    }

    /* A hand that is already a 4-card badugi keeps all four cards. */
    {
        mask_t hand = MASK_EMPTY;
        hand = mask_set(hand, MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_DIAMONDS));
        hand = mask_set(hand, MODERN_MAKE_CARD(MODERN_RANK_5, MODERN_SUIT_HEARTS));
        hand = mask_set(hand, MODERN_MAKE_CARD(MODERN_RANK_4, MODERN_SUIT_CLUBS));
        hand = mask_set(hand, MODERN_MAKE_CARD(MODERN_RANK_3, MODERN_SUIT_SPADES));
        assert(BadugiHandVal_HANDTYPE(
                   StdDeck_BadugiRules_EVAL_N(mask_t_to_cardmask(hand), 4)) == 3);
    }

    /* The regression case of #595: 6d 6s 9h 7s is the three-card 9-7-6, not
     * the two-card 9-6. */
    {
        mask_t hand = MASK_EMPTY;
        hand = mask_set(hand, MODERN_MAKE_CARD(MODERN_RANK_6, MODERN_SUIT_DIAMONDS));
        hand = mask_set(hand, MODERN_MAKE_CARD(MODERN_RANK_6, MODERN_SUIT_SPADES));
        hand = mask_set(hand, MODERN_MAKE_CARD(MODERN_RANK_9, MODERN_SUIT_HEARTS));
        hand = mask_set(hand, MODERN_MAKE_CARD(MODERN_RANK_7, MODERN_SUIT_SPADES));
        assert(BadugiHandVal_HANDTYPE(
                   StdDeck_BadugiRules_EVAL_N(mask_t_to_cardmask(hand), 4)) == 2);
    }
    puts("gate badugi.showdown: the best badugi size matches the independent subset search");
}

/* ------------------------------------------------------------------------- */
/* Gates: draw chance and draw legality                                       */
/* ------------------------------------------------------------------------- */

static unsigned long long binom(unsigned n, unsigned k)
{
    unsigned long long out = 1;
    if (k > n) return 0;
    if (k > n - k) k = n - k;
    for (unsigned i = 1; i <= k; ++i) out = out * (n - k + i) / i;
    return out;
}

static void check_draw_variant(pe_draw_variant_t variant, int hand_size, const char *name)
{
    for (int discard_count = 0; discard_count <= hand_size; ++discard_count)
    {
        mask_t hand = random_hand(hand_size);
        int cards[MAX_HAND];
        mask_t discard = MASK_EMPTY;
        pe_draw_chance_t chance;
        unsigned long long expected;
        unsigned long long observed;
        hand_cards(hand, cards);
        for (int i = 0; i < discard_count; ++i) discard = mask_set(discard, cards[i]);
        assert(pe_draw_chance_init(&chance, variant, hand, discard) == 0);
        /* The discarded cards return to the deck, so the pool is 52 - kept. */
        expected = binom((unsigned)(MODERN_DECK_SIZE - (hand_size - discard_count)),
                         (unsigned)discard_count);
        observed = pe_draw_chance_outcome_count(&chance);
        assert(observed == expected);
        if (discard_count == 0) assert(observed == 1u);

        if (observed <= 4096u)
        {
            mask_t kept = hand & ~discard;
            for (unsigned long long outcome = 0; outcome < observed; ++outcome)
            {
                mask_t replacement = MASK_EMPTY;
                mask_t next = MASK_EMPTY;
                assert(pe_draw_chance_outcome(&chance, outcome, &replacement) == 0);
                assert(mask_popcount(replacement) == discard_count);
                assert((replacement & kept) == MASK_EMPTY);
                assert(mask_is_valid(replacement));
                assert(pe_draw_chance_apply(&chance, outcome, &next) == 0);
                assert(mask_popcount(next) == hand_size);
                assert(next == (kept | replacement));
            }
        }
        assert(pe_draw_chance_outcome(&chance, observed, NULL) == -1);
    }

    /* Legality: a discard outside the hand, an oversized hand, and an empty
     * hand are all rejected. */
    {
        mask_t hand = random_hand(hand_size);
        mask_t outside = MASK_EMPTY;
        pe_draw_chance_t chance;
        int outside_card = -1;
        for (int card = 0; card < MODERN_DECK_SIZE; ++card)
            if (!mask_is_set(hand, card))
            {
                outside_card = card;
                break;
            }
        assert(outside_card >= 0);
        outside = mask_set(outside, outside_card);
        assert(pe_draw_chance_init(&chance, variant, hand, outside) == -1);
        assert(pe_draw_chance_init(&chance, variant, MASK_EMPTY, MASK_EMPTY) == -1);
        assert(pe_draw_chance_init(&chance, variant, random_hand(hand_size + 1),
                                   MASK_EMPTY) == -1);
    }
    printf("gate %s: outcome counts and legality match the reference\n", name);
}

static void test_draw_gates(void)
{
    check_draw_variant(PE_DRAW_BADUGI, 4, "badugi.draw_chance");
    check_draw_variant(PE_DRAW_TRIPLE_DRAW_27, 5, "27_triple_draw.draw_chance");
    check_draw_variant(PE_DRAW_TRIPLE_DRAW_A5, 5, "a5_triple_draw.draw_chance");
    check_draw_variant(PE_DRAW_SINGLE_DRAW_27, 5, "27_single_draw.draw_chance");
    check_draw_variant(PE_DRAW_SINGLE_DRAW_HIGH, 5, "5draw_high_std.draw_chance");
}

/* ------------------------------------------------------------------------- */

int main(void)
{
    test_fixture_matches_engine();
    test_bet_column();
    test_bring_in_column();
    test_stud_high_showdown();
    test_razz_showdown();
    test_stud_hilo_showdown();
    test_27_showdown();
    test_27_single_draw_showdown();
    test_5draw_high_showdown();
    test_a5_triple_draw_showdown();
    test_badugi_showdown();
    test_draw_gates();

    printf("%d tested gates checked (the rest live in "
           "tests/test_stud_street_state_machine.c, "
           "tests/test_draw_street_state_machine.c, "
           "tests/test_stud_betting.c and tests/test_stud_hand.c), "
           "%d unsupported gates listed in the fixture\n",
           count_status("tested"), count_status("unsupported"));
    puts("street gate tests passed");
    return 0;
}
