/*
 * Stud streets: deal order, bring-in and per-street action order. Issue #534.
 *
 * The rules used here, once, so that the callers do not repeat them:
 *
 *   - Third street deals two down and one up. Fourth to sixth deal one up.
 *     Seventh deals one down. A hand ends with four up and three down.
 *   - The bring-in is the lowest up card on Stud high and Stud Hi/Lo and the
 *     highest on Razz, ace low in all of them. Clubs, diamonds, hearts and
 *     spades run low to high, so a
 *     tie goes to the lower suit on Stud high and to the higher suit on Razz.
 *   - The seat after the bring-in acts first on third street. From fourth
 *     street on, the best board acts first: the highest hand for Stud high and
 *     Stud Hi/Lo, the best A-5 low hand for Razz. A tie goes to the first live seat
 *     clockwise from the dealer.
 *   - A board is at most four cards, so a straight or a flush cannot appear in
 *     it. Only the pairs matter.
 */
#include <poker_eval/engine/stud_streets.h>

#include <string.h>

static const char *const street_names[PE_STUD_STREET_COUNT] = {
    "third", "fourth", "fifth", "sixth", "seventh", "showdown"
};

const char *PeStud_StreetName(pe_stud_street_t street)
{
    if (street < 0 || street >= PE_STUD_STREET_COUNT) return "invalid";
    return street_names[street];
}

int PeStud_StreetDealt(pe_stud_street_t street)
{
    switch (street)
    {
    case PE_STUD_STREET_THIRD: return 3;
    case PE_STUD_STREET_FOURTH:
    case PE_STUD_STREET_FIFTH:
    case PE_STUD_STREET_SIXTH:
    case PE_STUD_STREET_SEVENTH: return 1;
    case PE_STUD_STREET_SHOWDOWN: return 0;
    case PE_STUD_STREET_COUNT: return -1;
    default: return -1;
    }
}

int PeStud_StreetHidden(pe_stud_street_t street)
{
    switch (street)
    {
    case PE_STUD_STREET_THIRD: return 2;
    case PE_STUD_STREET_SEVENTH: return 1;
    case PE_STUD_STREET_FOURTH:
    case PE_STUD_STREET_FIFTH:
    case PE_STUD_STREET_SIXTH:
    case PE_STUD_STREET_SHOWDOWN: return 0;
    case PE_STUD_STREET_COUNT: return -1;
    default: return -1;
    }
}

int PeStud_StreetVisible(pe_stud_street_t street)
{
    int hidden = PeStud_StreetHidden(street);
    int dealt = PeStud_StreetDealt(street);
    if (hidden < 0 || dealt < 0) return -1;
    return dealt - hidden;
}

/* Cards a seat holds at the end of each street. */
static int total_up(pe_stud_street_t street)
{
    switch (street)
    {
    case PE_STUD_STREET_THIRD: return 1;
    case PE_STUD_STREET_FOURTH: return 2;
    case PE_STUD_STREET_FIFTH: return 3;
    case PE_STUD_STREET_SIXTH:
    case PE_STUD_STREET_SEVENTH:
    case PE_STUD_STREET_SHOWDOWN: return 4;
    case PE_STUD_STREET_COUNT:
    default: return -1;
    }
}

static int total_down(pe_stud_street_t street)
{
    switch (street)
    {
    case PE_STUD_STREET_THIRD:
    case PE_STUD_STREET_FOURTH:
    case PE_STUD_STREET_FIFTH:
    case PE_STUD_STREET_SIXTH: return 2;
    case PE_STUD_STREET_SEVENTH:
    case PE_STUD_STREET_SHOWDOWN: return 3;
    case PE_STUD_STREET_COUNT:
    default: return -1;
    }
}

void PeStud_StateInit(pe_stud_street_state_t *state, int seats,
                      pe_stud_game_t game, int dealer)
{
    if (state == NULL) return;
    memset(state, 0, sizeof *state);
    if (seats < 0) seats = 0;
    if (seats > PE_STUD_MAX_SEATS) seats = PE_STUD_MAX_SEATS;
    state->seats = seats;
    state->game = game;
    state->dealer = (seats > 0) ? ((dealer % seats + seats) % seats) : 0;
    state->street = PE_STUD_STREET_THIRD;
    state->dealt = MASK_EMPTY;
}

static bool seat_is_live(const pe_stud_street_state_t *state, int seat)
{
    return state != NULL && seat >= 0 && seat < state->seats && !state->folded[seat];
}

static bool deal(pe_stud_street_state_t *state, int seat, int card, bool up)
{
    int *count;
    int limit;

    if (!seat_is_live(state, seat)) return false;
    if (card < 0 || card >= MODERN_DECK_SIZE) return false;
    if (mask_is_set(state->dealt, card)) return false;

    if (up)
    {
        count = &state->n_up[seat];
        limit = total_up(state->street);
        if (limit < 0 || *count >= limit || *count >= PE_STUD_MAX_UP_CARDS)
            return false;
        state->up[seat][*count] = card;
    }
    else
    {
        count = &state->n_down[seat];
        limit = total_down(state->street);
        if (limit < 0 || *count >= limit || *count >= PE_STUD_MAX_DOWN_CARDS)
            return false;
        state->down[seat][*count] = card;
    }

    (*count)++;
    state->dealt = mask_set(state->dealt, card);
    return true;
}

bool PeStud_DealUp(pe_stud_street_state_t *state, int seat, int card)
{
    return deal(state, seat, card, true);
}

bool PeStud_DealDown(pe_stud_street_state_t *state, int seat, int card)
{
    return deal(state, seat, card, false);
}

bool PeStud_Fold(pe_stud_street_state_t *state, int seat)
{
    if (!seat_is_live(state, seat)) return false;
    state->folded[seat] = true;
    return true;
}

bool PeStud_StreetComplete(const pe_stud_street_state_t *state)
{
    int up, down, seat;
    int live = 0;

    if (state == NULL) return false;
    up = total_up(state->street);
    down = total_down(state->street);
    if (up < 0 || down < 0) return false;

    for (seat = 0; seat < state->seats; seat++)
    {
        if (state->folded[seat]) continue;
        live++;
        if (state->n_up[seat] != up || state->n_down[seat] != down)
            return false;
    }
    return live > 0;
}

bool PeStud_AdvanceStreet(pe_stud_street_state_t *state)
{
    if (!PeStud_StreetComplete(state)) return false;
    if (state->street == PE_STUD_STREET_SEVENTH)
        state->street = PE_STUD_STREET_SHOWDOWN;
    else
        state->street = (pe_stud_street_t)(state->street + 1);
    return true;
}

/* Ace low: the ace is 1 and the king is 13. */
static int rank_low(int card)
{
    int rank = MODERN_GET_RANK(card);
    return (rank == MODERN_RANK_A) ? 1 : rank + 2;
}

/* Ace high: the deuce is 2 and the ace is 14. */
static int rank_high(int card)
{
    int rank = MODERN_GET_RANK(card);
    return (rank == MODERN_RANK_A) ? 14 : rank + 2;
}

int PeStud_BringInSeat(const pe_stud_street_state_t *state)
{
    int seat, best = -1, best_rank = 0, best_suit = 0;
    bool high;

    if (state == NULL || state->street != PE_STUD_STREET_THIRD) return -1;

    /* Stud high and Stud Hi/Lo bring in the lowest up card and Razz the
     * highest, because Razz is an ace-low game. The ace is low in all of
     * them. A tie goes to the suit: the lower suit brings in on Stud high and
     * Stud Hi/Lo (clubs first), the higher suit on Razz (spades first). */
    high = (state->game == PE_STUD_GAME_RAZZ);
    for (seat = 0; seat < state->seats; seat++)
    {
        int card, rank, suit;
        bool better;

        if (state->folded[seat] || state->n_up[seat] < 1) continue;
        card = state->up[seat][0];
        rank = rank_low(card);
        suit = MODERN_GET_SUIT(card);

        if (best < 0)
            better = true;
        else if (rank != best_rank)
            better = high ? (rank > best_rank) : (rank < best_rank);
        else
            better = high ? (suit > best_suit) : (suit < best_suit);

        if (better)
        {
            best = seat;
            best_rank = rank;
            best_suit = suit;
        }
    }
    return best;
}

int PeStud_NextSeat(const pe_stud_street_state_t *state, int seat)
{
    int step;

    if (state == NULL || state->seats <= 0 || seat < 0 || seat >= state->seats)
        return -1;
    for (step = 1; step < state->seats; step++)
    {
        int next = (seat + step) % state->seats;
        if (!state->folded[next]) return next;
    }
    return -1;
}

/*
 * A board of at most four cards. category counts the strongest grouping:
 * 0 high card, 1 pair, 2 two pair, 3 three of a kind, 4 four of a kind.
 * ranks holds the card ranks, highest first.
 */
typedef struct
{
    int category;
    int count;
    int ranks[PE_STUD_MAX_UP_CARDS];
} board_t;

static void board_ranks(const int *cards, int n, bool low, int *out)
{
    int i, j;

    for (i = 0; i < n; i++) out[i] = low ? rank_low(cards[i]) : rank_high(cards[i]);
    for (i = 0; i < n; i++)
        for (j = i + 1; j < n; j++)
            if (out[j] > out[i])
            {
                int tmp = out[i];
                out[i] = out[j];
                out[j] = tmp;
            }
}

static void board_eval(const int *cards, int n, bool low, board_t *out)
{
    int sorted[PE_STUD_MAX_UP_CARDS];
    int counts[15] = {0};
    int i, pairs = 0, trips = 0, quads = 0;

    if (n > PE_STUD_MAX_UP_CARDS) n = PE_STUD_MAX_UP_CARDS;
    board_ranks(cards, n, low, sorted);
    out->count = n;
    for (i = 0; i < n; i++) out->ranks[i] = sorted[i];
    for (i = 0; i < n; i++) counts[sorted[i]]++;
    for (i = 0; i < 15; i++)
    {
        if (counts[i] == 2) pairs++;
        else if (counts[i] == 3) trips++;
        else if (counts[i] == 4) quads++;
    }

    if (quads > 0) out->category = 4;
    else if (trips > 0) out->category = 3;
    else if (pairs > 1) out->category = 2;
    else if (pairs == 1) out->category = 1;
    else out->category = 0;
}

/* Positive when a is the better board, negative when b is, 0 on a tie. */
static int board_compare(const board_t *a, const board_t *b, bool low)
{
    int i;

    if (a->category != b->category)
    {
        int diff = a->category - b->category;
        return low ? -diff : diff;
    }
    for (i = 0; i < a->count && i < b->count; i++)
        if (a->ranks[i] != b->ranks[i])
            return low ? (b->ranks[i] - a->ranks[i]) : (a->ranks[i] - b->ranks[i]);
    /* Fewer cards is a worse board in both games. */
    return a->count - b->count;
}

int PeStud_FirstToAct(const pe_stud_street_state_t *state)
{
    int live = 0, seat, best = -1;

    if (state == NULL) return -1;
    for (seat = 0; seat < state->seats; seat++)
        if (!state->folded[seat]) live++;
    if (live < 2) return -1;

    if (state->street == PE_STUD_STREET_THIRD)
    {
        int bring_in = PeStud_BringInSeat(state);
        if (bring_in < 0) return -1;
        return PeStud_NextSeat(state, bring_in);
    }
    if (state->street == PE_STUD_STREET_SHOWDOWN) return -1;

    for (seat = 0; seat < state->seats; seat++)
    {
        bool low = (state->game == PE_STUD_GAME_RAZZ);
        board_t board, best_board;

        if (state->folded[seat]) continue;
        board_eval(state->up[seat], state->n_up[seat], low, &board);
        if (best < 0)
        {
            best = seat;
            continue;
        }
        board_eval(state->up[best], state->n_up[best], low, &best_board);
        if (board_compare(&board, &best_board, low) > 0) best = seat;
    }
    if (best < 0) return -1;

    /* A tie goes to the first live seat clockwise from the dealer. */
    {
        bool low = (state->game == PE_STUD_GAME_RAZZ);
        int step;

        for (step = 1; step <= state->seats; step++)
        {
            int candidate = (state->dealer + step) % state->seats;
            board_t board, best_board;

            if (state->folded[candidate]) continue;
            board_eval(state->up[candidate], state->n_up[candidate], low, &board);
            board_eval(state->up[best], state->n_up[best], low, &best_board);
            if (board_compare(&board, &best_board, low) == 0) return candidate;
        }
    }
    return best;
}
