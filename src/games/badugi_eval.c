/*
 * Copyright (C) 2024
 *           Poker-eval contributors
 *
 * This program gives you software freedom; you can copy, convey,
 * propagate, redistribute and/or modify this program under the terms of
 * the GNU General Public License (GPL) as published by the Free Software
 * Foundation (FSF), either version 3 of the License, or (at your option)
 * any later version of the GPL published by the FSF.
 *
 * This program is distributed in the hope that it will be useful, but
 * WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
 * General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License along
 * with this program in a file in the toplevel directory called "GPLv3".
 * If not, see <http://www.gnu.org/licenses/>.
 */

#include <stdio.h>
#include <stddef.h>
#include <string.h>
#include <poker_eval/games/badugi_eval.h>
#include <poker_eval/games/rules_badugi.h>
#include <poker_eval/deck/deck_std.h>
#include <poker_eval/core/low_eval.h>

/*
 * Cursor arithmetic for the bounded appends below.
 *
 * snprintf reports what it *would* have written, so adding its return value to
 * the cursor walks past the end of the buffer as soon as the output is
 * truncated. room_left keeps the pointer in bounds and advance_cursor clamps.
 */
static size_t room_left(size_t size, int length) {
    if (length < 0 || (size_t)length >= size) return 0;
    return size - (size_t)length;
}

static int advance_cursor(int length, size_t size, int written) {
    size_t room = room_left(size, length);
    if (written < 0 || room == 0) return length;
    if ((size_t)written >= room) return (int)size - 1;   /* truncated */
    return length + written;
}

/*
 * The best badugi of a hand.
 *
 * A badugi holds at most one card per suit.  A card below the fourth card of
 * its suit never belongs to the best badugi: the rest of the badugi holds
 * three cards at most, so one of the four lower cards of that suit carries a
 * rank that is free, and swapping that card in keeps the hand valid and lowers
 * it.  So keep the four lowest cards of each suit and try every choice: at most
 * 5^4 branches.
 *
 * The old code took the lowest card of each suit and then dropped a whole suit
 * whose lowest rank was already taken, so 6d 6s 9h 7s scored as the two-card
 * badugi 9-6 instead of the three-card 9-7-6.
 */
#define BadugiEval_MAX_CARDS StdDeck_Suit_COUNT   /* one card per suit */

typedef struct {
    int card[BadugiEval_MAX_CARDS][BadugiEval_MAX_CARDS]; /* lowest cards of each suit */
    int count[BadugiEval_MAX_CARDS]; /* how many of them the hand holds */
    int ace_high;                   /* 0: ace below the deuce; 1: ace above the king */
    int best_ranks;                 /* one bit per ordinal of the best badugi */
    int best_count;
    StdDeck_CardMask best_cards;    /* the cards of the best badugi */
} BadugiEval_Search;

/*
 * The ordinal of a card, 0 for the best rank and 12 for the worst.  Ace low
 * (classic Badugi, Badacey): A=0, 2=1 ... K=12.  Ace high (Badeucey): 2=0 ...
 * K=11, A=12.  A lower ordinal is a better card.
 */
static int badugi_ordinal(int rank, int ace_high)
{
    if (ace_high) return rank;
    return (rank == StdDeck_Rank_ACE) ? 0 : rank + 1;
}

static int badugi_rank(int card, int ace_high)
{
    return badugi_ordinal(StdDeck_RANK(card), ace_high);
}

/*
 * Keep this badugi when it beats the best one so far: more cards first, then
 * the lower high card, then the next one down.  Two badugis of the same size
 * differ first at the highest rank only one of them holds, so the one whose
 * ranks carry the lower bits is the better one.
 */
static void badugi_record(BadugiEval_Search *search, int ranks,
                          StdDeck_CardMask picked, int count)
{
    if (count < search->best_count) return;                        /* fewer cards never win */
    if (count == search->best_count && ranks >= search->best_ranks) return;

    search->best_count = count;
    search->best_ranks = ranks;
    search->best_cards = picked;
}

static void badugi_search(BadugiEval_Search *search, int suit, int ranks,
                          StdDeck_CardMask picked, int count)
{
    int i;

    if (suit >= StdDeck_Suit_COUNT)   /* also keeps suit inside the arrays below */
    {
        badugi_record(search, ranks, picked, count);
        return;
    }

    /* Each remaining suit adds one card at most. */
    if (count + StdDeck_Suit_COUNT - suit < search->best_count) return;

    /* Take a card before skipping the suit: a large badugi then comes early,
     * and the line above cuts the branches that cannot reach it. */
    for (i = 0; i < search->count[suit]; i++)
    {
        int card = search->card[suit][i];
        int bit = 1 << badugi_rank(card, search->ace_high);
        StdDeck_CardMask next;

        if (ranks & bit) continue;

        next = picked;
        StdDeck_CardMask_SET(next, card);
        badugi_search(search, suit + 1, ranks | bit, next, count + 1);
    }

    /* Take no card from this suit. */
    badugi_search(search, suit + 1, ranks, picked, count);
}

/* Fill best_badugi with the best badugi of the hand and return its card count. */
static int badugi_best_cards(StdDeck_CardMask cards, StdDeck_CardMask *best_badugi,
                             int ace_high)
{
    BadugiEval_Search search;
    StdDeck_CardMask picked;
    int ordinal, suit;

    for (suit = 0; suit < StdDeck_Suit_COUNT; suit++) search.count[suit] = 0;
    search.ace_high = ace_high;
    search.best_count = 0;
    search.best_ranks = 0;
    StdDeck_CardMask_RESET(search.best_cards);
    StdDeck_CardMask_RESET(picked);

    /* Keep the best cards of each suit, from the best ordinal down. */
    for (suit = 0; suit < StdDeck_Suit_COUNT; suit++)
    {
        for (ordinal = 0; ordinal < StdDeck_Rank_COUNT && search.count[suit] < BadugiEval_MAX_CARDS; ordinal++)
        {
            int rank = ace_high ? ordinal
                                : (ordinal == 0 ? StdDeck_Rank_ACE : ordinal - 1);
            int card = StdDeck_MAKE_CARD(rank, suit);

            if (!StdDeck_CardMask_CARD_IS_SET(cards, card)) continue;

            search.card[suit][search.count[suit]++] = card;
        }
    }

    badugi_search(&search, 0, 0, picked, 0);

    *best_badugi = search.best_cards;
    return search.best_count;
}

/*
 * Get the best Badugi hand from a set of cards
 * Returns the number of cards in the best Badugi and fills best_badugi with the cards
 */
int BadugiEval_GetBestBadugi(StdDeck_CardMask cards, int n_cards,
                             StdDeck_CardMask *best_badugi, int *badugi_size)
{
    int count;

    (void)n_cards; /* the mask holds the cards */

    count = badugi_best_cards(cards, best_badugi, 0);
    if (badugi_size) *badugi_size = count;
    return count;
}

/*
 * Reduce a hand to its best badugi: the most cards of different ranks and
 * suits, then the lowest high card.  Every card of unique_cards takes part in
 * the badugi; the cards left out are the ones that spoil it.
 */
int BadugiEval_RemoveDuplicates(StdDeck_CardMask cards, int n_cards,
                                StdDeck_CardMask *unique_cards)
{
    (void)n_cards; /* the mask holds the cards */

    return badugi_best_cards(cards, unique_cards, 0);
}

/*
 * Count unique suits in a hand
 */
int BadugiEval_CountUniqueSuits(StdDeck_CardMask cards, int n_cards)
{
    int suits_seen[StdDeck_Suit_COUNT] = {0};
    int unique_suits = 0;
    int i, suit;

    for (i = 0; i < StdDeck_N_CARDS; i++)
    {
        if (StdDeck_CardMask_CARD_IS_SET(cards, i))
        {
            suit = StdDeck_SUIT(i);
            if (!suits_seen[suit])
            {
                suits_seen[suit] = 1;
                unique_suits++;
            }
        }
    }

    return unique_suits;
}

/*
 * Count unique ranks in a hand
 */
int BadugiEval_CountUniqueRanks(StdDeck_CardMask cards, int n_cards)
{
    int ranks_seen[StdDeck_Rank_COUNT] = {0};
    int unique_ranks = 0;
    int i, rank;

    for (i = 0; i < StdDeck_N_CARDS; i++)
    {
        if (StdDeck_CardMask_CARD_IS_SET(cards, i))
        {
            rank = StdDeck_RANK(i);
            if (!ranks_seen[rank])
            {
                ranks_seen[rank] = 1;
                unique_ranks++;
            }
        }
    }

    return unique_ranks;
}

/*
 * Pack the value of a badugi whose cards are all in the mask.  Each field
 * holds 12 minus the card's ordinal, highest card first, so a higher value is
 * a better badugi under the chosen ace convention.  Ace low, A=12 and K=0.
 * Ace high, 2=12 and A=0.
 */
static BadugiHandVal badugi_pack(StdDeck_CardMask badugi, int count, int ace_high)
{
    int fields[BadugiEval_MAX_CARDS];
    int present[StdDeck_Rank_COUNT] = {0};
    int i, ordinal, n = 0;
    BadugiHandVal retval;

    for (i = 0; i < StdDeck_N_CARDS; i++)
        if (StdDeck_CardMask_CARD_IS_SET(badugi, i))
            present[badugi_rank(i, ace_high)] = 1;

    /* Highest (worst) ordinal first. */
    for (ordinal = StdDeck_Rank_COUNT - 1; ordinal >= 0 && n < count; ordinal--)
        if (present[ordinal])
            fields[n++] = (StdDeck_Rank_COUNT - 1) - ordinal;

    switch (count)
    {
    case 4:
        retval = BadugiHandVal_HANDTYPE_VALUE(BadugiRules_HandType_BADUGI);
        retval |= BadugiHandVal_FIRST_CARD_VALUE(fields[0]);
        retval |= BadugiHandVal_SECOND_CARD_VALUE(fields[1]);
        retval |= BadugiHandVal_THIRD_CARD_VALUE(fields[2]);
        retval |= BadugiHandVal_FOURTH_CARD_VALUE(fields[3]);
        break;

    case 3:
        retval = BadugiHandVal_HANDTYPE_VALUE(BadugiRules_HandType_THREE);
        retval |= BadugiHandVal_FIRST_CARD_VALUE(fields[0]);
        retval |= BadugiHandVal_SECOND_CARD_VALUE(fields[1]);
        retval |= BadugiHandVal_THIRD_CARD_VALUE(fields[2]);
        break;

    case 2:
        retval = BadugiHandVal_HANDTYPE_VALUE(BadugiRules_HandType_TWO);
        retval |= BadugiHandVal_FIRST_CARD_VALUE(fields[0]);
        retval |= BadugiHandVal_SECOND_CARD_VALUE(fields[1]);
        break;

    case 1:
        retval = BadugiHandVal_HANDTYPE_VALUE(BadugiRules_HandType_ONE);
        retval |= BadugiHandVal_FIRST_CARD_VALUE(fields[0]);
        break;

    default:
        retval = BadugiHandVal_NOTHING;
        break;
    }

    return retval;
}

/*
 * Main Badugi evaluation function (ace low)
 */
BadugiHandVal StdDeck_BadugiRules_EVAL_N(StdDeck_CardMask cards, int n_cards)
{
    StdDeck_CardMask unique_cards;
    int unique_count;

    unique_count = BadugiEval_RemoveDuplicates(cards, n_cards, &unique_cards);
    return badugi_pack(unique_cards, unique_count, 0);
}

/*
 * Ace-high Badugi, as the Badugi half of Badeucey: 5-4-3-2 in four suits is
 * the best hand and the ace is the worst card.  The value and the selected
 * cards come from the same search, so they always agree.
 */
BadugiHandVal BadugiEval_RankAceHigh(StdDeck_CardMask cards,
                                     StdDeck_CardMask *best_badugi,
                                     int *badugi_size)
{
    StdDeck_CardMask picked;
    int count = badugi_best_cards(cards, &picked, 1);

    if (best_badugi) *best_badugi = picked;
    if (badugi_size) *badugi_size = count;
    return badugi_pack(picked, count, 1);
}

/*
 * 4-card Badugi evaluation
 */
BadugiHandVal StdDeck_BadugiRules_EVAL_4(StdDeck_CardMask cards)
{
    return StdDeck_BadugiRules_EVAL_N(cards, 4);
}

/*
 * 5-card Badugi evaluation (best 4 cards)
 */
BadugiHandVal StdDeck_BadugiRules_EVAL_5(StdDeck_CardMask cards)
{
    return StdDeck_BadugiRules_EVAL_N(cards, 5);
}

/* Convert between the distinct BadugiHandVal and HandVal bit layouts. */
static HandVal badugi_to_handval(BadugiHandVal badugi_val, int badugi_type)
{
    HandVal retval = HandVal_HANDTYPE_VALUE(badugi_type);

    retval |= HandVal_TOP_CARD_VALUE(BadugiHandVal_FIRST_CARD(badugi_val));
    if (badugi_type >= BadugiRules_HandType_TWO)
        retval |= HandVal_SECOND_CARD_VALUE(BadugiHandVal_SECOND_CARD(badugi_val));
    if (badugi_type >= BadugiRules_HandType_THREE)
        retval |= HandVal_THIRD_CARD_VALUE(BadugiHandVal_THIRD_CARD(badugi_val));
    if (badugi_type >= BadugiRules_HandType_BADUGI)
        retval |= HandVal_FOURTH_CARD_VALUE(BadugiHandVal_FOURTH_CARD(badugi_val));

    return retval;
}

/*
 * Badacey evaluation (Badugi + A-5 lowball)
 */
HandVal StdDeck_BadaceyRules_EVAL_N(StdDeck_CardMask cards, int n_cards)
{
    BadugiHandVal badugi_val = StdDeck_BadugiRules_EVAL_N(cards, n_cards);
    int badugi_type = BadugiHandVal_HANDTYPE(badugi_val);

    /* If we have any Badugi (even 1-card), use it */
    if (badugi_type >= BadugiRules_HandType_ONE &&
        badugi_type <= BadugiRules_HandType_BADUGI)
    {
        return badugi_to_handval(badugi_val, badugi_type);
    }

    /* No Badugi possible, evaluate as A-5 lowball */
    LowHandVal low_val = pe_eval_low_a5(cards);
    if (low_val != LowHandVal_NOTHING)
    {
        return HandVal_HANDTYPE_VALUE(BadaceyRules_HandType_A5_LOW) | LowHandVal_CARDS(low_val);
    }

    return HandVal_NOTHING;
}

/*
 * Badeucy evaluation (Badugi + 2-7 lowball).  Both halves play aces high, so
 * the Badugi part uses the ace-high ranking: 5-4-3-2 is the best badugi.
 */
HandVal StdDeck_BadeucyRules_EVAL_N(StdDeck_CardMask cards, int n_cards)
{
    BadugiHandVal badugi_val = BadugiEval_RankAceHigh(cards, NULL, NULL);
    int badugi_type = BadugiHandVal_HANDTYPE(badugi_val);

    (void)n_cards; /* the mask holds the cards */

    /* If we have any Badugi (even 1-card), use it */
    if (badugi_type >= BadugiRules_HandType_ONE &&
        badugi_type <= BadugiRules_HandType_BADUGI)
    {
        HandVal retval = badugi_to_handval(badugi_val, badugi_type);

        /* A lone ace is the worst one-card Badugi: its type and card fields
         * are all zero, which is HandVal_NOTHING.  Mark it in the unused
         * fifth-card field so it still ranks below every other one-card
         * Badugi but stays distinct from an empty holding. */
        if (retval == HandVal_NOTHING)
            retval = HandVal_FIFTH_CARD_VALUE(1);
        return retval;
    }

    /* Preserve the scalar fallback for an absent Badugi. The low half
     * follows 2-7 rules with aces high. */
    LowHandVal low_val = pe_eval_low_27(cards);
    if (low_val != LowHandVal_NOTHING)
    {
        return HandVal_HANDTYPE_VALUE(BadeucyRules_HandType_27_LOW) | LowHandVal_CARDS(low_val);
    }

    return HandVal_NOTHING;
}

/*
 * 5-card Badacey evaluation
 */
HandVal StdDeck_BadaceyRules_EVAL_5(StdDeck_CardMask cards)
{
    return StdDeck_BadaceyRules_EVAL_N(cards, 5);
}

/*
 * 5-card Badeucy evaluation
 */
HandVal StdDeck_BadeucyRules_EVAL_5(StdDeck_CardMask cards)
{
    return StdDeck_BadeucyRules_EVAL_N(cards, 5);
}

/*
 * The packed card fields do not hold ranks.  The evaluator inverts them before
 * packing, so 0 is a king, 1 a queen, and 12 an ace.
 */
static int badugi_field_rank(int field, int ace_high)
{
    /* Total over any 4-bit field, so a malformed value cannot index past
     * the rank names: 0..12 decode as stored, 13..15 wrap. */
    if (ace_high)
        return (StdDeck_Rank_ACE - field + StdDeck_Rank_COUNT) % StdDeck_Rank_COUNT;
    return (StdDeck_Rank_KING - field + StdDeck_Rank_ACE + 1) % (StdDeck_Rank_ACE + 1);
}

static const char *const badugi_rank_names[StdDeck_Rank_COUNT] = {
    "2", "3", "4", "5", "6", "7", "8", "9", "T", "J", "Q", "K", "A"
};

/*
 * The rank names of the packed fields, lowest card first: "A-2-3-4".
 * The packed value holds the highest card first, so read it backwards.
 * The value holds no suits, so the names are all the text can show.
 */
static int badugi_ranks_text(const int *codes, int count, char *buf, size_t size,
                             int ace_high)
{
    int i, length = 0;

    for (i = count - 1; i >= 0; i--)
    {
        const char *name = badugi_rank_names[badugi_field_rank(codes[i], ace_high)];

        length = advance_cursor(length, size,
                                snprintf(buf + length, room_left(size, length),
                                         "%s%s", i < count - 1 ? "-" : "", name));
    }

    return length;
}

static int badugi_value_text(BadugiHandVal hv, char *outString, size_t size,
                             int ace_high)
{
    int handType = BadugiHandVal_HANDTYPE(hv);
    const char *label;
    char ranks[BadugiEval_MAX_CARDS * 3];
    int codes[BadugiEval_MAX_CARDS];
    int count;

    if (hv == BadugiHandVal_NOTHING)
    {
        /* Report what was really written: the caller's buffer may be
         * shorter than "Nothing". */
        return advance_cursor(0, size,
                              snprintf(outString, size, "%s", "Nothing"));
    }

    switch (handType)
    {
    case BadugiRules_HandType_BADUGI:
        label = "Badugi: ";
        count = 4;
        break;

    case BadugiRules_HandType_THREE:
        label = "Three-card: ";
        count = 3;
        break;

    case BadugiRules_HandType_TWO:
        label = "Two-card: ";
        count = 2;
        break;

    case BadugiRules_HandType_ONE:
        label = "One-card: ";
        count = 1;
        break;

    default:
        /* Report what was really written: the caller's buffer may be
         * shorter than "Invalid". */
        return advance_cursor(0, size,
                              snprintf(outString, size, "%s", "Invalid"));
    }

    codes[0] = BadugiHandVal_FIRST_CARD(hv);
    codes[1] = BadugiHandVal_SECOND_CARD(hv);
    codes[2] = BadugiHandVal_THIRD_CARD(hv);
    codes[3] = BadugiHandVal_FOURTH_CARD(hv);

    ranks[0] = '\0';
    (void)badugi_ranks_text(codes, count, ranks, sizeof(ranks), ace_high);

    return advance_cursor(0, size,
                          snprintf(outString, size, "%s%s", label, ranks));
}

/*
 * Convert an ace-low Badugi hand value to string
 */
int BadugiHandVal_toString_n(BadugiHandVal hv, char *outString, size_t size)
{
    return badugi_value_text(hv, outString, size, 0);
}

/*
 * Convert an ace-high Badugi hand value (BadugiEval_RankAceHigh) to string:
 * the best one reads "Badugi: 2-3-4-5".
 */
int BadugiHandVal_toStringAceHigh_n(BadugiHandVal hv, char *outString, size_t size)
{
    return badugi_value_text(hv, outString, size, 1);
}

/*
 * Print Badugi hand value
 */
int BadugiHandVal_print(BadugiHandVal hv)
{
    char buf[80];
    int length = BadugiHandVal_toString_n(hv, buf, sizeof(buf));
    printf("%s", buf);
    return length;
}

/*
 * Historical entry point: no length, so the caller must supply at least
 * POKER_EVAL_HANDVAL_STRING_MAX bytes. Kept so the exported API does not break.
 */
int BadugiHandVal_toString(BadugiHandVal hv, char *outString)
{
    return BadugiHandVal_toString_n(hv, outString, POKER_EVAL_HANDVAL_STRING_MAX);
}
