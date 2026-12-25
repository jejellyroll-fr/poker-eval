/* Independent subset and split-share oracle for the explicit split draw API.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include <poker_eval/games/split_draw.h>
#include <poker_eval/core/enumdefs.h>
#include <poker_eval/core/pcg_rng.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { \
    fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #x); exit(1); \
} } while (0)

static StdDeck_CardMask mask_of(const int *cards, int n)
{
    StdDeck_CardMask m;
    int i;
    StdDeck_CardMask_RESET(m);
    for (i = 0; i < n; ++i) StdDeck_CardMask_SET(m, cards[i]);
    return m;
}

/* Rank each subset by cardinality, then descending ace-low ranks.
 * This intentionally enumerates all subsets rather than using the engine search.
 */
static unsigned badugi_key(const int cards[5], unsigned *selected)
{
    unsigned best = 0, best_mask = 0, subset;
    for (subset = 1; subset < 32; ++subset) {
        unsigned ranks = 0, suits = 0, key = 0;
        int n = 0, valid = 1, i, r;
        for (i = 0; i < 5; ++i) if (subset & (1u << i)) {
            unsigned rank = (unsigned)((StdDeck_RANK(cards[i]) + 1) % 13);
            unsigned suit = (unsigned)StdDeck_SUIT(cards[i]);
            if ((ranks & (1u << rank)) || (suits & (1u << suit))) {
                valid = 0;
                break;
            }
            ranks |= 1u << rank;
            suits |= 1u << suit;
            ++n;
        }
        if (!valid) continue;
        /* Same cardinality is ordered by the highest differing rank. */
        key = (unsigned)n << 16;
        for (r = 12; r >= 0; --r) if (ranks & (1u << r))
            key |= (unsigned)(12 - r) << (4 * (--n));
        if (key > best) { best = key; best_mask = subset; }
    }
    if (selected) *selected = best_mask;
    return best;
}

/* Convert the public Badugi value into the independent comparison key. */
static unsigned decode_badugi(BadugiHandVal v)
{
    unsigned n = (v >> 28) + 1, key = n << 16;
    unsigned i;
    CHECK(n >= 1 && n <= 4);
    for (i = 0; i < n; ++i)
        key |= ((v >> (21 - 4 * i)) & 15u) << (4 * (n - 1 - i));
    return key;
}

/* Independent five-card lowball classification.  Return the documented
 * public rank representation and a category for distribution checks.
 * A-5 ignores straights and flushes.  2-7 treats the ace as high.
 */
static unsigned low_key(const int cards[5], int ace_low, int *category)
{
    int counts[13] = {0}, ranks[5], groups[5], i, r, k = 0, g = 0;
    int flush = 1, straight = 0, cat = 0;
    unsigned value;
    for (i = 0; i < 5; ++i) {
        r = StdDeck_RANK(cards[i]);
        if (ace_low) r = (r + 1) % 13;
        ++counts[r];
        if (StdDeck_SUIT(cards[i]) != StdDeck_SUIT(cards[0])) flush = 0;
    }
    for (r = 12; r >= 0; --r) if (counts[r]) ranks[k++] = r;
    if (k == 5 && ranks[0] - ranks[4] == 4) straight = 1;
    if (!ace_low && flush && straight) cat = 8;
    else if (counts[ranks[0]] == 4 || (k == 2 && (counts[ranks[1]] == 4))) cat = 7;
    else if (k == 2 && (counts[ranks[0]] == 3 || counts[ranks[1]] == 3)) cat = 6;
    else if (!ace_low && flush) cat = 5;
    else if (!ace_low && straight) cat = 4;
    else if (k == 3 && (counts[ranks[0]] == 3 || counts[ranks[1]] == 3 || counts[ranks[2]] == 3)) cat = 3;
    else if (k == 3) cat = 2;
    else if (k == 4) cat = 1;
    *category = cat;
    if (cat == 4 || cat == 8) { groups[g++] = ranks[0]; }
    else if (cat == 5 || cat == 0) {
        for (i = 0; i < k; ++i) groups[g++] = ranks[i];
    } else {
        /* Repeated rank groups first, then kickers, each in descending order. */
        int count;
        for (count = 4; count >= 1; --count)
            for (i = 0; i < k; ++i)
                if (counts[ranks[i]] == count) groups[g++] = ranks[i];
    }
    value = (unsigned)cat << 24;
    for (i = 0; i < g; ++i) value |= (unsigned)groups[i] << (16 - 4 * i);
    return value;
}

static void check_hand(const int cards[5], unsigned hist[2][9])
{
    StdDeck_CardMask hand = mask_of(cards, 5);
    unsigned selected, expected = badugi_key(cards, &selected);
    int rule, i, category;
    for (rule = 0; rule < 2; ++rule) {
        pe_split_draw_rank_t rank;
        int selected_cards[5], n = 0;
        unsigned low = low_key(cards, rule == 0, &category);
        CHECK(pe_split_draw_rank(rule == 0 ? PE_SPLIT_BADACEY_A5 : PE_SPLIT_BADEUCEY_27,
                                 hand, &rank) == PE_SPLIT_OK);
        if (decode_badugi(rank.badugi_value) != expected || rank.low_value != low) {
            fprintf(stderr, "rank mismatch rule=%d cards=%d,%d,%d,%d,%d bad=%x expected=%x low=%x expected=%x\n",
                    rule, cards[0], cards[1], cards[2], cards[3], cards[4],
                    decode_badugi(rank.badugi_value), expected, rank.low_value, low);
            exit(1);
        }
        CHECK(StdDeck_numCards(rank.low_cards) == 5);
        for (i = 0; i < 5; ++i) if (StdDeck_CardMask_CARD_IS_SET(rank.badugi_cards, cards[i]))
            selected_cards[n++] = cards[i];
        CHECK(n == StdDeck_numCards(rank.badugi_cards));
        CHECK(n == (int)(expected >> 16));
        /* A selected set must itself be legal and attain the oracle key. */
        {
            unsigned ranks = 0, suits = 0, key;
            for (i = 0; i < n; ++i) {
                unsigned r = 1u << ((StdDeck_RANK(selected_cards[i]) + 1) % 13);
                unsigned s = 1u << StdDeck_SUIT(selected_cards[i]);
                CHECK(!(ranks & r) && !(suits & s));
                ranks |= r; suits |= s;
            }
            key = (unsigned)n << 16;
            for (i = 12; i >= 0; --i) if (ranks & (1u << i))
                key |= (unsigned)(12 - i) << (4 * (--n));
            CHECK(key == expected);
        }
        ++hist[rule][category];
    }
}

static void exhaustive_hands(void)
{
    unsigned hist[2][9] = {{0}};
    const unsigned expected[2][9] = {
        {1317888,1098240,123552,54912,0,0,3744,624,0},
        {1303560,1098240,123552,54912,9180,5112,3744,624,36}
    };
    int c[5];
    for (c[0] = 0; c[0] < 48; ++c[0])
    for (c[1] = c[0]+1; c[1] < 49; ++c[1])
    for (c[2] = c[1]+1; c[2] < 50; ++c[2])
    for (c[3] = c[2]+1; c[3] < 51; ++c[3])
    for (c[4] = c[3]+1; c[4] < 52; ++c[4])
        check_hand(c, hist);
    CHECK(memcmp(hist, expected, sizeof(hist)) == 0);
    printf("2598960 hands per rule, 5197920 independent rank comparisons; histograms verified\n");
    for (int rule = 0; rule < 2; ++rule) {
        printf("rule %d low categories:", rule);
        for (int i = 0; i < 9; ++i) printf(" %u", hist[rule][i]);
        puts("");
    }
}

/* Parse only fixed, synthetic fixtures. */
static int parse_cards(const char *text, int *out)
{
    const char *ranks = "23456789TJQKA", *suits = "hdcs";
    int n = 0;
    while (*text) {
        const char *r, *s;
        if (*text == ' ') { ++text; continue; }
        r = strchr(ranks, text[0]);
        s = text[1] ? strchr(suits, text[1]) : NULL;
        CHECK(r && s && n < 5);
        out[n++] = StdDeck_MAKE_CARD((int)(r-ranks), (int)(s-suits));
        text += 2;
    }
    return n;
}

static StdDeck_CardMask parse_mask(const char *text)
{
    int cards[5], n = parse_cards(text, cards);
    return mask_of(cards, n);
}

/* Independent rational allocation, using the LCM of 1..10 as the unit
 * denominator.  No production evaluator or equity helper is called here. */
static void oracle_deal(const int hands[][5], int players, int ace_low,
                        pe_split_draw_equity_t *out)
{
    unsigned bad[10], low[10], best_bad = 0, best_low = ~0u;
    int nb = 0, nl = 0, i, cat;
    for (i = 0; i < players; ++i) {
        bad[i] = badugi_key(hands[i], NULL);
        low[i] = low_key(hands[i], ace_low, &cat);
        if (bad[i] > best_bad) { best_bad = bad[i]; nb = 1; }
        else if (bad[i] == best_bad) ++nb;
        if (low[i] < best_low) { best_low = low[i]; nl = 1; }
        else if (low[i] == best_low) ++nl;
    }
    for (i = 0; i < players; ++i) {
        uint64_t b = bad[i] == best_bad ? 2520u / (unsigned)nb : 0;
        uint64_t l = low[i] == best_low ? 2520u / (unsigned)nl : 0;
        out->badugi_units[i] += b;
        out->low_units[i] += l;
        out->share_units[i] += b + l;
    }
    ++out->deals;
    out->denominator += 5040;
}

static void check_equity(const pe_split_draw_equity_t *actual,
                         const pe_split_draw_equity_t *expected, int players)
{
    uint64_t sum = 0, bad = 0, low = 0;
    int i;
    CHECK(actual->deals == expected->deals);
    CHECK(actual->denominator == expected->denominator);
    for (i = 0; i < players; ++i) {
        CHECK(actual->share_units[i] == expected->share_units[i]);
        CHECK(actual->badugi_units[i] == expected->badugi_units[i]);
        CHECK(actual->low_units[i] == expected->low_units[i]);
        sum += actual->share_units[i];
        bad += actual->badugi_units[i];
        low += actual->low_units[i];
    }
    CHECK(sum == actual->denominator);
    CHECK(bad == actual->denominator / 2 && low == actual->denominator / 2);
}

static void complete_fixture(const char **texts, int players, int rule, int kind)
{
    int hands[10][5], reverse[10][5], i;
    StdDeck_CardMask pockets[10];
    pe_split_draw_equity_t expected = {0}, actual, reversed_expected = {0}, reversed;
    StdDeck_CardMask empty;
    StdDeck_CardMask_RESET(empty);
    for (i = 0; i < players; ++i) {
        CHECK(parse_cards(texts[i], hands[i]) == 5);
        pockets[i] = mask_of(hands[i], 5);
        memcpy(reverse[players-1-i], hands[i], sizeof(hands[i]));
    }
    oracle_deal(hands, players, rule == PE_SPLIT_BADACEY_A5, &expected);
    /* Check the intended scenario independently of the engine as well. */
    if (kind == 0) CHECK(expected.badugi_units[0] == 2520 && expected.low_units[0] == 2520);
    if (kind == 1) CHECK(expected.badugi_units[0] == 2520 && expected.low_units[1] == 2520);
    if (kind == 2) CHECK(expected.badugi_units[0] == 1260 && expected.badugi_units[1] == 1260 && expected.low_units[1] == 2520);
    if (kind == 3 || kind == 4) {
        for (i = 0; i < players; ++i)
            CHECK(expected.badugi_units[i] == 2520u / (unsigned)players &&
                  expected.low_units[i] == 2520u / (unsigned)players);
    }
    CHECK(pe_split_draw_equity((pe_split_draw_rule_t)rule, pockets, players,
                              empty, 0, 0, &actual) == PE_SPLIT_OK);
    check_equity(&actual, &expected, players);
    /* Historical game IDs now expose both halves through hi/lo results. */
    {
        enum_result_t legacy;
        enumResultClear(&legacy);
        CHECK(enumExhaustive(rule == PE_SPLIT_BADACEY_A5 ? game_badacey : game_badeucy,
                             pockets, empty, empty, players, 0, 0, &legacy) == 0);
        CHECK(legacy.nsamples == 1);
        for (i = 0; i < players; ++i) {
            uint64_t bad = 0, low = 0;
            for (int k = 1; k <= players; ++k) {
                bad += (uint64_t)legacy.nsharehi[i][k] * (2520u / (unsigned)k);
                low += (uint64_t)legacy.nsharelo[i][k] * (2520u / (unsigned)k);
            }
            CHECK(bad == expected.badugi_units[i] && low == expected.low_units[i]);
        }
        enumResultFree(&legacy);
    }
    for (i = 0; i < players / 2; ++i) {
        StdDeck_CardMask tmp = pockets[i];
        pockets[i] = pockets[players-1-i]; pockets[players-1-i] = tmp;
    }
    oracle_deal(reverse, players, rule == PE_SPLIT_BADACEY_A5, &reversed_expected);
    CHECK(pe_split_draw_equity((pe_split_draw_rule_t)rule, pockets, players,
                              empty, 0, 0, &reversed) == PE_SPLIT_OK);
    check_equity(&reversed, &reversed_expected, players);
    for (i = 0; i < players; ++i)
        CHECK(actual.share_units[i] == reversed.share_units[players-1-i]);
}

static void split_fixtures(void)
{
    const char *scoop[] = {"As 2h 3d 4c 5s", "6s 7h 8d 9c Ts"};
    const char *split[] = {"As 2h 3d 4c Ks", "5s 6h 7d 8c Ts"};
    const char *quarter[] = {"As 2h 3d 4c 9s", "Ah 2d 3c 4s 8h"};
    const char *both_tie[] = {"As 2h 3d 4c 9s", "Ah 2d 3c 4s 9h"};
    const char *three_tie[] = {"As 2h 3d 4c 9s", "Ah 2d 3c 4s 9h", "Ad 2c 3s 4h 9d"};
    int rule;
    for (rule = 1; rule <= 2; ++rule) {
        complete_fixture(scoop, 2, rule, 0);
        complete_fixture(split, 2, rule, 1);
        complete_fixture(quarter, 2, rule, 2);
        complete_fixture(both_tie, 2, rule, 3);
        complete_fixture(three_tie, 3, rule, 4);
    }
    puts("complete split fixtures: scoop, split, quarter/three-quarter, two- and three-way ties; both seat orders");
}

static void restricted_draws(void)
{
    const char *pocket_text[] = {"As 2h 3d 4c", "Ah 2d 3c 8s", "Ad 5c 6s 7h"};
    int available[] = {StdDeck_MAKE_CARD(StdDeck_Rank_5, 0),
                       StdDeck_MAKE_CARD(StdDeck_Rank_6, 1),
                       StdDeck_MAKE_CARD(StdDeck_Rank_9, 2),
                       StdDeck_MAKE_CARD(StdDeck_Rank_TEN, 3),
                       StdDeck_MAKE_CARD(StdDeck_Rank_JACK, 0),
                       StdDeck_MAKE_CARD(StdDeck_Rank_QUEEN, 1)};
    int hands[3][5], i, a, b, c, rule;
    StdDeck_CardMask pockets[3], dead, occupied;
    StdDeck_CardMask_RESET(occupied);
    for (i = 0; i < 3; ++i) {
        CHECK(parse_cards(pocket_text[i], hands[i]) == 4);
        pockets[i] = mask_of(hands[i], 4);
        for (int j = 0; j < 4; ++j) StdDeck_CardMask_SET(occupied, hands[i][j]);
    }
    for (i = 0; i < 6; ++i) StdDeck_CardMask_SET(occupied, available[i]);
    StdDeck_CardMask_NOT(dead, occupied);
    /* Restrict the complement to actual deck cards, including on 32-bit builds. */
    {
        StdDeck_CardMask full;
        StdDeck_CardMask_RESET(full);
        for (i = 0; i < 52; ++i) StdDeck_CardMask_SET(full, i);
        StdDeck_CardMask_AND(dead, dead, full);
    }
    for (rule = 1; rule <= 2; ++rule) {
        pe_split_draw_equity_t expected = {0}, actual, mc, repeat;
        for (a = 0; a < 6; ++a) for (b = 0; b < 6; ++b) if (a != b)
            for (c = 0; c < 6; ++c) if (c != a && c != b) {
                hands[0][4] = available[a]; hands[1][4] = available[b]; hands[2][4] = available[c];
                oracle_deal(hands, 3, rule == PE_SPLIT_BADACEY_A5, &expected);
            }
        CHECK(expected.deals == 120);
        CHECK(pe_split_draw_equity((pe_split_draw_rule_t)rule, pockets, 3, dead, 0, 0, &actual) == PE_SPLIT_OK);
        check_equity(&actual, &expected, 3);
        {
            enum_result_t legacy;
            enum_game_t game = rule == PE_SPLIT_BADACEY_A5 ? game_badacey : game_badeucy;
            enumResultClear(&legacy);
            CHECK(enumExhaustive_dispatch(game, pockets, (StdDeck_CardMask){0}, dead,
                                          3, 0, 0, &legacy) == 0);
            CHECK(legacy.nsamples == expected.deals);
            for (i = 0; i < 3; ++i) {
                uint64_t bad = 0, low = 0;
                for (int k = 1; k <= 3; ++k) {
                    bad += (uint64_t)legacy.nsharehi[i][k] * (2520u / (unsigned)k);
                    low += (uint64_t)legacy.nsharelo[i][k] * (2520u / (unsigned)k);
                }
                CHECK(bad == expected.badugi_units[i] && low == expected.low_units[i]);
            }
            enumResultFree(&legacy);
            enumResultClear(&legacy);
            pe_rng_seed_current(1234567);
            CHECK(enumSample(game, pockets, (StdDeck_CardMask){0}, dead,
                             3, 0, 100000, 0, &legacy) == 0);
            CHECK(legacy.nsamples == 100000);
            for (i = 0; i < 3; ++i) {
                double difference = legacy.ev[i] / legacy.nsamples -
                    (double)expected.share_units[i] / (double)expected.denominator;
                CHECK(difference >= -0.009486833 && difference <= 0.009486833);
            }
            enumResultFree(&legacy);
        }
        /* Bound declared before sampling. Hoeffding, [0,1] per-deal share,
         * epsilon = 6 sqrt(1/(4N)); failure probability <= 2 exp(-18). */
        {
            const unsigned samples = 100000;
            const double tolerance = 0.009486833;
            CHECK(pe_split_draw_equity((pe_split_draw_rule_t)rule, pockets, 3, dead, samples, 1234567, &mc) == PE_SPLIT_OK);
            CHECK(pe_split_draw_equity((pe_split_draw_rule_t)rule, pockets, 3, dead, samples, 1234567, &repeat) == PE_SPLIT_OK);
            CHECK(memcmp(&mc, &repeat, sizeof(mc)) == 0);
            CHECK(mc.deals == samples && mc.denominator == (uint64_t)samples * 5040);
            for (i = 0; i < 3; ++i) {
                double diff = (double)mc.share_units[i] / (double)mc.denominator -
                              (double)expected.share_units[i] / (double)expected.denominator;
                CHECK(diff >= -tolerance && diff <= tolerance);
            }
        }
    }
    puts("restricted deck: 120 exact deals and 100000 seeded samples per rule, repeated deterministically");
}

static void invalid_inputs(void)
{
    StdDeck_CardMask pockets[2] = {parse_mask("As 2h 3d 4c"), parse_mask("Ah 2d 3c 4s")};
    StdDeck_CardMask empty, invalid, full;
    pe_split_draw_rank_t rank;
    pe_split_draw_equity_t result;
    int i;
    StdDeck_CardMask_RESET(empty);
    StdDeck_CardMask_NOT(invalid, empty);
    StdDeck_CardMask_RESET(full);
    for (i = 0; i < 52; ++i) StdDeck_CardMask_SET(full, i);
    CHECK(pe_split_draw_rank((pe_split_draw_rule_t)0, pockets[0], &rank) == PE_SPLIT_INVALID_RULE);
    CHECK(pe_split_draw_rank(PE_SPLIT_BADACEY_A5, pockets[0], &rank) == PE_SPLIT_INSUFFICIENT);
    CHECK(pe_split_draw_rank(PE_SPLIT_BADACEY_A5, invalid, &rank) == PE_SPLIT_INVALID_INPUT);
    CHECK(pe_split_draw_rank(PE_SPLIT_BADACEY_A5, full, &rank) == PE_SPLIT_INVALID_INPUT);
    CHECK(pe_split_draw_rank(PE_SPLIT_BADACEY_A5, pockets[0], NULL) == PE_SPLIT_INVALID_INPUT);
    CHECK(pe_split_draw_equity(PE_SPLIT_BADACEY_A5, pockets, 1, empty, 0, 0, &result) == PE_SPLIT_INVALID_INPUT);
    CHECK(pe_split_draw_equity(PE_SPLIT_BADACEY_A5, pockets, 2, pockets[0], 0, 0, &result) == PE_SPLIT_INVALID_INPUT);
    CHECK(pe_split_draw_equity(PE_SPLIT_BADACEY_A5, pockets, 2, full, 0, 0, &result) == PE_SPLIT_INVALID_INPUT);
    pockets[1] = pockets[0];
    CHECK(pe_split_draw_equity(PE_SPLIT_BADACEY_A5, pockets, 2, empty, 0, 0, &result) == PE_SPLIT_INVALID_INPUT);
    pockets[0] = empty; pockets[1] = empty;
    CHECK(pe_split_draw_equity(PE_SPLIT_BADACEY_A5, pockets, 2, empty, 0, 0, &result) == PE_SPLIT_LIMIT);
    CHECK(pe_split_draw_equity(PE_SPLIT_BADACEY_A5, pockets, 2, empty, PE_SPLIT_MAX_SAMPLES + 1, 0, &result) == PE_SPLIT_LIMIT);
}

int main(int argc, char **argv)
{
    if (!(argc == 2 && strcmp(argv[1], "--equity-only") == 0)) exhaustive_hands();
    split_fixtures();
    restricted_draws();
    invalid_inputs();
    return 0;
}
