/* test_draw_multiplayer_chance.c
 *
 * Issue #534: independent multi-player chance test for Draw replacement.
 *
 * `pe_draw_chance` samples one seat's replacement from the cards that no
 * other seat holds: C(52 - |kept union blocked|, k) equally likely k-subsets.
 * This test compares it with a reference written from the rules:
 *
 *   - three seats draw in order for three rounds in Badugi, 2-7 and A-5,
 *     and for one round in the single draw games (2-7 and 5-card draw high);
 *   - every seat's outcome count equals C(52 - |kept union other hands|, k);
 *   - every outcome replaces exactly k cards, keeps the hand size, avoids
 *     kept and blocked cards, and the outcomes cover every available subset
 *     exactly once (colex rank check);
 *   - a discarded card returns to the pool: the same seat can draw it back,
 *     a later seat can draw it, and once a seat holds it, it is blocked;
 *   - two tied hands still block all their cards and keep a stand-pat draw
 *     to one outcome.
 *
 * This checks chance only.  It does not run betting and it does not solve a
 * multi-round Draw game.
 */

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <poker_eval/engine/solvers/cfr/draw_chance.h>

static int g_failures;

#define CHECK(cond, ...)                                                   \
    do                                                                     \
    {                                                                      \
        if (!(cond))                                                       \
        {                                                                  \
            fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__);        \
            fprintf(stderr, __VA_ARGS__);                                  \
            fputc('\n', stderr);                                           \
            ++g_failures;                                                  \
        }                                                                  \
    } while (0)

/* ------------------------------------------------------------------------- */
/* Cards and independent helpers                                             */
/* ------------------------------------------------------------------------- */

static int card_of_pair(char rank, char suit)
{
    static const char ranks[] = "23456789TJQKA";
    static const char suits[] = "cdhs";
    const char *r = strchr(ranks, rank);
    const char *s = strchr(suits, suit);
    if (!r || !s || rank == '\0' || suit == '\0')
        return -1;
    return MODERN_MAKE_CARD((int)(r - ranks), (int)(s - suits));
}

static mask_t mask_of(const char *text)
{
    mask_t m = MASK_EMPTY;
    for (size_t i = 0u; text[i] != '\0' && text[i + 1u] != '\0'; i += 2u)
    {
        int card = card_of_pair(text[i], text[i + 1u]);
        if (card >= 0)
            m = mask_set(m, card);
    }
    return m;
}

static uint64_t ref_binom(int n, int k)
{
    uint64_t r;
    if (n < 0 || k < 0 || k > n) return 0u;
    if (k > n - k) k = n - k;
    r = 1u;
    for (int i = 1; i <= k; ++i)
        r = r * (uint64_t)(n - k + i) / (uint64_t)i;
    return r;
}

static mask_t take_cards(mask_t hand, int k, int offset)
{
    int cards[MODERN_DECK_SIZE];
    int n = 0;
    mask_t out = MASK_EMPTY;
    mask_t bits = hand;
    MASK_FOR_EACH_SET_BIT(bits, card)
    {
        cards[n++] = card;
    }
    if (k <= 0 || n == 0) return MASK_EMPTY;
    for (int i = 0; i < k; ++i)
        out = mask_set(out, cards[(offset + i) % n]);
    return out;
}

/* Independent Badugi key: largest distinct-rank/distinct-suit subset, then
 * lowest cards with ace low. */
typedef struct
{
    int size;
    int rank[4];
} ref_badugi_key_t;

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

static ref_badugi_key_t ref_badugi_key(mask_t hand)
{
    int cards[5], n = 0;
    ref_badugi_key_t best;
    mask_t bits = hand;
    memset(&best, 0, sizeof(best));
    MASK_FOR_EACH_SET_BIT(bits, card)
    {
        if (n < 5) cards[n++] = card;
    }
    for (int subset = 1; subset < (1 << n); ++subset)
    {
        int count = 0;
        int ranks[14] = {0};
        int suits[4] = {0};
        int key[5];
        int ok = 1;
        for (int i = 0; i < n; ++i)
            if (subset & (1 << i))
            {
                int r = MODERN_GET_RANK(cards[i]) + 2;
                int s = MODERN_GET_SUIT(cards[i]);
                if (r == 14) r = 1; /* ace low */
                if (ranks[r] || suits[s]) ok = 0;
                ranks[r] = 1;
                suits[s] = 1;
                key[count++] = r;
            }
        if (!ok || count < best.size) continue;
        sort_desc(key, count);
        int better = (count > best.size);
        if (!better && count == best.size)
        {
            for (int i = 0; i < count; ++i)
                if (key[i] != best.rank[i])
                {
                    better = key[i] < best.rank[i];
                    break;
                }
        }
        if (better)
        {
            best.size = count;
            for (int i = 0; i < 4; ++i)
                best.rank[i] = (i < count) ? key[i] : 0;
        }
    }
    return best;
}

static int ref_badugi_equal(mask_t a, mask_t b)
{
    ref_badugi_key_t ka = ref_badugi_key(a);
    ref_badugi_key_t kb = ref_badugi_key(b);
    if (ka.size != kb.size) return 0;
    for (int i = 0; i < ka.size; ++i)
        if (ka.rank[i] != kb.rank[i])
            return 0;
    return 1;
}

/* Independent standard five-card key (used only to check tied showdowns). */
typedef struct
{
    int category;
    int n;
    int rank[5];
} ref_show_key_t;

static ref_show_key_t ref_show5_key(mask_t hand)
{
    int cards[5], n = 0;
    int ranks[5];
    int counts[15] = {0};
    int distinct = 0, flush = 1, straight = 0;
    int min_rank = 15, max_rank = 0;
    int quads = -1, trips = -1, pairs = 0, pair_high = -1, pair_low = -1;
    ref_show_key_t out;
    mask_t bits = hand;
    memset(&out, 0, sizeof(out));
    MASK_FOR_EACH_SET_BIT(bits, card)
    {
        if (n < 5) cards[n++] = card;
    }
    if (n != 5) return out;
    for (int i = 0; i < 5; ++i)
    {
        int rank = MODERN_GET_RANK(cards[i]) + 2;
        ranks[i] = rank;
        if (MODERN_GET_SUIT(cards[i]) != MODERN_GET_SUIT(cards[0])) flush = 0;
        if (counts[rank]++ == 0) distinct++;
        if (rank < min_rank) min_rank = rank;
        if (rank > max_rank) max_rank = rank;
    }
    sort_desc(ranks, 5);
    if (distinct == 5 && max_rank - min_rank == 4 && !(ranks[0] == 14 && ranks[1] == 5))
        straight = 1;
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
    if (straight && flush)
    {
        out.category = 8; out.n = 1; out.rank[0] = ranks[0];
    }
    else if (flush)
    {
        out.category = 5; out.n = 5;
        for (int i = 0; i < 5; ++i) out.rank[i] = ranks[i];
    }
    else if (straight)
    {
        out.category = 4; out.n = 1; out.rank[0] = ranks[0];
    }
    else if (quads >= 0)
    {
        out.category = 7; out.n = 2; out.rank[0] = quads;
        for (int i = 0; i < 5; ++i)
            if (ranks[i] != quads) { out.rank[1] = ranks[i]; break; }
    }
    else if (trips >= 0 && pairs >= 1)
    {
        out.category = 6; out.n = 2; out.rank[0] = trips; out.rank[1] = pair_high;
    }
    else if (trips >= 0)
    {
        int k = 1;
        out.category = 3; out.n = 3; out.rank[0] = trips;
        for (int i = 0; i < 5 && k < 3; ++i)
            if (ranks[i] != trips) out.rank[k++] = ranks[i];
    }
    else if (pairs == 2)
    {
        out.category = 2; out.n = 3; out.rank[0] = pair_high; out.rank[1] = pair_low;
        for (int i = 0; i < 5; ++i)
            if (counts[ranks[i]] == 1) { out.rank[2] = ranks[i]; break; }
    }
    else if (pairs == 1)
    {
        int k = 1;
        out.category = 1; out.n = 4; out.rank[0] = pair_high;
        for (int i = 0; i < 5 && k < 4; ++i)
            if (counts[ranks[i]] == 1) out.rank[k++] = ranks[i];
    }
    else
    {
        out.category = 0; out.n = 5;
        for (int i = 0; i < 5; ++i) out.rank[i] = ranks[i];
    }
    return out;
}

static int ref_show5_equal(mask_t a, mask_t b)
{
    ref_show_key_t ka = ref_show5_key(a);
    ref_show_key_t kb = ref_show5_key(b);
    if (ka.category != kb.category || ka.n != kb.n) return 0;
    for (int i = 0; i < ka.n; ++i)
        if (ka.rank[i] != kb.rank[i])
            return 0;
    return 1;
}

/* ------------------------------------------------------------------------- */
/* Independent chance check                                                  */
/* ------------------------------------------------------------------------- */

static void verify_chance(const char *label, pe_draw_variant_t variant,
                          mask_t hand, mask_t discard, mask_t blocked)
{
    pe_draw_chance_t chance;
    mask_t kept = hand & ~discard;
    mask_t unavailable = kept | blocked;
    int k = mask_popcount(discard);
    int card_index[MODERN_DECK_SIZE];
    int available = 0;
    uint64_t expected = ref_binom(MODERN_DECK_SIZE - mask_popcount(unavailable), k);
    unsigned char *seen = NULL;

    CHECK((discard & ~hand) == MASK_EMPTY,
          "%s: test discard is outside the hand", label);
    CHECK((blocked & kept) == MASK_EMPTY,
          "%s: test blocked cards overlap kept cards", label);
    for (int card = 0; card < MODERN_DECK_SIZE; ++card)
        card_index[card] = -1;
    for (int card = 0; card < MODERN_DECK_SIZE; ++card)
        if (!mask_is_set(unavailable, card))
            card_index[card] = available++;

    CHECK(pe_draw_chance_init_blocked(&chance, variant, hand, discard, blocked) == 0,
          "%s: pe_draw_chance_init_blocked refused a valid draw", label);
    CHECK(pe_draw_chance_kind(&chance) == PE_CHANCE_DRAW_N,
          "%s: chance kind is not PE_CHANCE_DRAW_N", label);
    CHECK(pe_draw_chance_outcome_count(&chance) == expected,
          "%s: outcome count %llu != independent C(%d,%d)=%llu", label,
          (unsigned long long)pe_draw_chance_outcome_count(&chance),
          MODERN_DECK_SIZE - mask_popcount(unavailable), k,
          (unsigned long long)expected);
    if (pe_draw_chance_outcome_count(&chance) != expected) return;

    if (expected > 0u)
    {
        seen = (unsigned char *)calloc((size_t)expected, 1u);
        CHECK(seen != NULL, "%s: coverage array allocation failed", label);
        if (!seen) return;
    }

    for (uint64_t outcome = 0; outcome < expected; ++outcome)
    {
        mask_t replacement = MASK_EMPTY;
        mask_t new_hand = MASK_EMPTY;
        int picked[8], count = 0;
        uint64_t rank = 0u;
        mask_t bits;

        CHECK(pe_draw_chance_outcome(&chance, outcome, &replacement) == 0,
              "%s: outcome %llu failed", label, (unsigned long long)outcome);
        CHECK(pe_draw_chance_apply(&chance, outcome, &new_hand) == 0,
              "%s: apply outcome %llu failed", label, (unsigned long long)outcome);
        CHECK(mask_popcount(replacement) == k,
              "%s: outcome %llu replaces %d cards, expected %d", label,
              (unsigned long long)outcome, mask_popcount(replacement), k);
        CHECK((replacement & unavailable) == MASK_EMPTY,
              "%s: outcome %llu uses a kept or blocked card", label,
              (unsigned long long)outcome);
        CHECK(new_hand == (kept | replacement),
              "%s: outcome %llu new hand is not kept|replacement", label,
              (unsigned long long)outcome);
        CHECK(mask_popcount(new_hand) == mask_popcount(hand),
              "%s: outcome %llu changed hand size", label,
              (unsigned long long)outcome);
        CHECK((new_hand & blocked) == MASK_EMPTY,
              "%s: outcome %llu overlaps another seat", label,
              (unsigned long long)outcome);
        CHECK((new_hand & kept) == kept,
              "%s: outcome %llu dropped a kept card", label,
              (unsigned long long)outcome);
        bits = replacement;
        MASK_FOR_EACH_SET_BIT(bits, card)
        {
            CHECK(card_index[card] >= 0,
                  "%s: replacement card %d is not available", label, card);
            if (count < 8) picked[count] = card_index[card];
            count++;
        }
        CHECK(count == k, "%s: replacement card count mismatch", label);
        if (count == k && k < 8)
        {
            for (int i = 0; i < k; ++i)
                rank += ref_binom(picked[i], i + 1);
            CHECK(rank < expected, "%s: replacement rank %llu out of range",
                  label, (unsigned long long)rank);
            if (rank < expected)
            {
                CHECK(!seen[rank],
                      "%s: duplicate replacement at colex rank %llu", label,
                      (unsigned long long)rank);
                seen[rank] = 1;
            }
        }
    }
    for (uint64_t rank = 0; rank < expected; ++rank)
        CHECK(seen[rank], "%s: missing replacement at colex rank %llu",
              label, (unsigned long long)rank);

    {
        mask_t replacement = MASK_EMPTY;
        CHECK(pe_draw_chance_outcome(&chance, expected, &replacement) == -1,
              "%s: out-of-range outcome was accepted", label);
        CHECK(replacement == MASK_EMPTY,
              "%s: out-of-range outcome returned a replacement", label);
    }
    if (kept != MASK_EMPTY)
    {
        mask_t kept_card = MASK_EMPTY;
        mask_t bits = kept;
        MASK_FOR_EACH_SET_BIT(bits, card)
        {
            kept_card = mask_set(kept_card, card);
            break;
        }
        CHECK(pe_draw_chance_init_blocked(&chance, variant, hand, discard,
                                          blocked | kept_card) == -1,
              "%s: blocked card overlapping kept was accepted", label);
    }
    free(seen);
}

/* Find whether one-card replacement `target` is one of the outcomes, and
 * return its outcome index. */
static int find_replacement(const pe_draw_chance_t *chance, mask_t target,
                            uint64_t *out_index)
{
    uint64_t count = pe_draw_chance_outcome_count(chance);
    for (uint64_t i = 0; i < count; ++i)
    {
        mask_t replacement = MASK_EMPTY;
        if (pe_draw_chance_outcome(chance, i, &replacement) == 0 &&
            replacement == target)
        {
            if (out_index) *out_index = i;
            return 1;
        }
    }
    return 0;
}

/* ------------------------------------------------------------------------- */
/* Scenarios                                                                 */
/* ------------------------------------------------------------------------- */

static mask_t masks_unset_self(const mask_t hands[3], int seat)
{
    mask_t blocked = MASK_EMPTY;
    for (int i = 0; i < 3; ++i)
        if (i != seat) blocked |= hands[i];
    return blocked;
}

static void test_three_seat_rounds(const char *label, pe_draw_variant_t variant,
                                   int hand_size, const char *h0, const char *h1,
                                   const char *h2, int rounds,
                                   const int counts[3][3])
{
    mask_t hands[3];
    pe_draw_chance_t chance;
    hands[0] = mask_of(h0);
    hands[1] = mask_of(h1);
    hands[2] = mask_of(h2);
    for (int i = 0; i < 3; ++i)
        CHECK(mask_popcount(hands[i]) == hand_size,
              "%s: seat %d starts with %d cards", label, i,
              mask_popcount(hands[i]));
    CHECK((hands[0] & hands[1]) == MASK_EMPTY &&
          (hands[0] & hands[2]) == MASK_EMPTY &&
          (hands[1] & hands[2]) == MASK_EMPTY,
          "%s: starting hands overlap", label);

    for (int round = 0; round < rounds; ++round)
    {
        for (int seat = 0; seat < 3; ++seat)
        {
            mask_t discard = take_cards(hands[seat], counts[round][seat],
                                        (round + seat) % hand_size);
            mask_t blocked = masks_unset_self(hands, seat);
            char step[128];
            snprintf(step, sizeof(step), "%s r%d s%d", label, round + 1, seat);
            verify_chance(step, variant, hands[seat], discard, blocked);
            if (pe_draw_chance_init_blocked(&chance, variant, hands[seat],
                                            discard, blocked) != 0)
            {
                CHECK(0, "%s: init for state transition failed", step);
                continue;
            }
            uint64_t total = pe_draw_chance_outcome_count(&chance);
            if (total > 0u)
            {
                uint64_t pick = (uint64_t)(round * 17 + seat * 7) % total;
                mask_t new_hand = MASK_EMPTY;
                CHECK(pe_draw_chance_apply(&chance, pick, &new_hand) == 0,
                      "%s: state transition apply failed", step);
                hands[seat] = new_hand;
            }
            CHECK(mask_popcount(hands[seat]) == hand_size,
                  "%s: hand size changed after draw", step);
            for (int other = 0; other < 3; ++other)
                if (other != seat)
                    CHECK((hands[seat] & hands[other]) == MASK_EMPTY,
                          "%s: hand now overlaps seat %d", step, other);
        }
    }
}

static void test_discard_returns(const char *label, pe_draw_variant_t variant,
                                 const char *h0, const char *h1, const char *h2,
                                 const char *discarded_text)
{
    mask_t h[3];
    mask_t discarded = mask_of(discarded_text);
    pe_draw_chance_t chance;
    uint64_t pick = 0u, found = 0u;
    mask_t new0, new1;
    h[0] = mask_of(h0);
    h[1] = mask_of(h1);
    h[2] = mask_of(h2);
    CHECK(mask_popcount(discarded) == 1, "%s: discarded card is invalid", label);
    CHECK((discarded & h[0]) == discarded,
          "%s: discarded card is not in seat 0 hand", label);

    /* Seat 0's own discarded card is back in its pool: another one-card
     * outcome can draw it back. */
    CHECK(pe_draw_chance_init_blocked(&chance, variant, h[0], discarded,
                                      h[1] | h[2]) == 0,
          "%s: seat 0 init failed", label);
    CHECK(find_replacement(&chance, discarded, &found),
          "%s: seat 0 cannot draw back its own discarded card", label);
    {
        uint64_t count = pe_draw_chance_outcome_count(&chance);
        pick = (found + 1u) % count;
        CHECK(pe_draw_chance_apply(&chance, pick, &new0) == 0,
              "%s: seat 0 apply failed", label);
    }
    CHECK((new0 & discarded) == MASK_EMPTY,
          "%s: seat 0 kept the discarded card after a different draw", label);
    CHECK((new0 & (h[1] | h[2])) == MASK_EMPTY,
          "%s: seat 0 overlaps another seat", label);
    CHECK(mask_popcount(new0) == mask_popcount(h[0]),
          "%s: seat 0 size changed", label);

    /* Seat 1 sees the discarded card free and can draw it. */
    {
        mask_t d1 = take_cards(h[1], 1, 0);
        mask_t blocked = new0 | h[2];
        CHECK((discarded & (h[1] & ~d1)) == MASK_EMPTY &&
              (discarded & blocked) == MASK_EMPTY,
              "%s: scene setup leaves the discarded card blocked", label);
        CHECK(pe_draw_chance_init_blocked(&chance, variant, h[1], d1,
                                          blocked) == 0,
              "%s: seat 1 init failed", label);
        CHECK(find_replacement(&chance, discarded, &found),
              "%s: seat 1 cannot draw the card seat 0 discarded", label);
        CHECK(pe_draw_chance_apply(&chance, found, &new1) == 0,
              "%s: seat 1 apply failed", label);
        CHECK((new1 & discarded) == discarded,
              "%s: seat 1 did not receive the returned card", label);
    }
    CHECK((new1 & new0) == MASK_EMPTY && (new1 & h[2]) == MASK_EMPTY,
          "%s: seat 1 overlaps another seat", label);

    /* Seat 2 now finds the card held by seat 1, so it is blocked. */
    {
        mask_t d2 = take_cards(h[2], 1, 0);
        mask_t blocked = new0 | new1;
        CHECK(pe_draw_chance_init_blocked(&chance, variant, h[2], d2,
                                          blocked) == 0,
              "%s: seat 2 init failed", label);
        uint64_t count = pe_draw_chance_outcome_count(&chance);
        for (uint64_t i = 0; i < count; ++i)
        {
            mask_t replacement = MASK_EMPTY;
            CHECK(pe_draw_chance_outcome(&chance, i, &replacement) == 0,
                  "%s: seat 2 outcome %llu failed", label,
                  (unsigned long long)i);
            CHECK((replacement & discarded) == MASK_EMPTY,
                  "%s: seat 2 drew a card held by seat 1", label);
        }
    }
}

static void test_tie_blockers(const char *label, pe_draw_variant_t variant,
                              int hand_size, const char *h0, const char *h1,
                              const char *h2)
{
    mask_t hands[3];
    pe_draw_chance_t chance;
    hands[0] = mask_of(h0);
    hands[1] = mask_of(h1);
    hands[2] = mask_of(h2);
    CHECK(mask_popcount(hands[0]) == hand_size &&
          mask_popcount(hands[1]) == hand_size &&
          mask_popcount(hands[2]) == hand_size,
          "%s: tie scenario hand size mismatch", label);
    CHECK((hands[0] & hands[1]) == MASK_EMPTY &&
          (hands[0] & hands[2]) == MASK_EMPTY &&
          (hands[1] & hands[2]) == MASK_EMPTY,
          "%s: tie scenario hands overlap", label);
    if (variant == PE_DRAW_BADUGI)
        CHECK(ref_badugi_equal(hands[0], hands[1]),
              "%s: the two hands are not a Badugi tie in the reference", label);
    else
        CHECK(ref_show5_equal(hands[0], hands[1]),
              "%s: the two hands are not a five-card tie in the reference", label);

    /* Both tied hands still remove their cards from the third seat's pool. */
    verify_chance(label, variant, hands[2], take_cards(hands[2], 1, 0),
                  hands[0] | hands[1]);

    /* A stand-pat seat gets one outcome and keeps its tied hand. */
    CHECK(pe_draw_chance_init_blocked(&chance, variant, hands[0], MASK_EMPTY,
                                      hands[1] | hands[2]) == 0,
          "%s: stand-pat init failed", label);
    CHECK(pe_draw_chance_outcome_count(&chance) == 1u,
          "%s: stand pat should have one outcome", label);
    {
        mask_t replacement = MASK_FULL;
        mask_t new_hand = MASK_EMPTY;
        CHECK(pe_draw_chance_outcome(&chance, 0u, &replacement) == 0,
              "%s: stand-pat outcome failed", label);
        CHECK(replacement == MASK_EMPTY,
              "%s: stand pat returned a replacement card", label);
        CHECK(pe_draw_chance_apply(&chance, 0u, &new_hand) == 0,
              "%s: stand-pat apply failed", label);
        CHECK(new_hand == hands[0], "%s: stand pat changed the hand", label);
    }
}

int main(void)
{
    static const int badugi_counts[3][3] = {
        {1, 2, 1},
        {2, 0, 1},
        {1, 1, 0}
    };
    static const int td27_counts[3][3] = {
        {1, 2, 1},
        {2, 1, 0},
        {1, 0, 2}
    };
    static const int tda5_counts[3][3] = {
        {1, 2, 1},
        {2, 0, 2},
        {1, 1, 0}
    };

    test_three_seat_rounds("badugi three seats", PE_DRAW_BADUGI, 4,
                           "As2d7c7h", "KsQdJc9h", "8s8d6c5h", 3,
                           badugi_counts);
    test_three_seat_rounds("27 three seats", PE_DRAW_TRIPLE_DRAW_27, 5,
                           "2s3d4c5hKs", "6s7d8c9hTs", "JcQdKhAh9c", 3,
                           td27_counts);
    test_three_seat_rounds("a5 three seats", PE_DRAW_TRIPLE_DRAW_A5, 5,
                           "As2d3c4hKs", "5s6d7c8hTs", "9sJdQhKhTc", 3,
                           tda5_counts);
    test_three_seat_rounds("27 single draw three seats",
                           PE_DRAW_SINGLE_DRAW_27, 5,
                           "2s3d4c5hKs", "6s7d8c9hTs", "JcQdKhAh9c", 1,
                           td27_counts);
    test_three_seat_rounds("5-card draw high three seats",
                           PE_DRAW_SINGLE_DRAW_HIGH, 5,
                           "2s3d4c5hKs", "6s7d8c9hTs", "JcQdKhAh9c", 1,
                           td27_counts);

    test_discard_returns("badugi discarded card returns", PE_DRAW_BADUGI,
                         "As2d7c7h", "KsQdJc9h", "8s8d6c5h", "7h");
    test_discard_returns("27 discarded card returns", PE_DRAW_TRIPLE_DRAW_27,
                         "2s3d4c5hKs", "6s7d8c9hTs", "JcQdKhAh9c", "Ks");
    test_discard_returns("a5 discarded card returns", PE_DRAW_TRIPLE_DRAW_A5,
                         "As2d3c4hKs", "5s6d7c8hTs", "9sJdQhKhTc", "Ks");
    test_discard_returns("27 single draw discarded card returns",
                         PE_DRAW_SINGLE_DRAW_27,
                         "2s3d4c5hKs", "6s7d8c9hTs", "JcQdKhAh9c", "Ks");
    test_discard_returns("5-card draw high discarded card returns",
                         PE_DRAW_SINGLE_DRAW_HIGH,
                         "2s3d4c5hKs", "6s7d8c9hTs", "JcQdKhAh9c", "Ks");

    test_tie_blockers("badugi tie blockers", PE_DRAW_BADUGI, 4,
                      "As2d3h4c", "Ah2c3s4d", "5s6d7c8h");
    test_tie_blockers("27 tie blockers", PE_DRAW_TRIPLE_DRAW_27, 5,
                      "2s3d4c5h7s", "2h3c4d5s7h", "6s8d9cThJs");
    test_tie_blockers("a5 tie blockers", PE_DRAW_TRIPLE_DRAW_A5, 5,
                      "As2d3h4c5s", "Ah2c3s4d5h", "6s7d8c9hTs");
    test_tie_blockers("27 single draw tie blockers", PE_DRAW_SINGLE_DRAW_27, 5,
                      "2s3d4c5h7s", "2h3c4d5s7h", "6s8d9cThJs");
    test_tie_blockers("5-card draw high tie blockers",
                      PE_DRAW_SINGLE_DRAW_HIGH, 5,
                      "2s3d4c5h7s", "2h3c4d5s7h", "6s8d9cThJs");

    if (g_failures != 0)
    {
        fprintf(stderr, "%d failure(s)\n", g_failures);
        return 1;
    }
    puts("Draw multi-player chance tests passed");
    return 0;
}
