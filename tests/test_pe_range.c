/*
 * test_pe_range.c - RNG-01: the solver's invariants on a range
 *
 * Copyright (C) 2026 poker-eval contributors
 *
 * The ticket asked for a range type. The repository already had one —
 * pe_combo_t and pe_range_t are exactly what architecture v3 §7.1 describes —
 * so what is tested here is the part that did not exist: the guarantee a
 * traversal relies on when it indexes combos by position thousands of times
 * per node.
 *
 * Non-empty, deduplicated, stably ordered, positively weighted, summing to 1.
 * Each of those is something the traversal will assume without checking, which
 * is precisely why they are checked once, here.
 */

#include <poker_eval/solver/pe_range.h>
#include <poker_eval/range/AdvancedRangeParser.h>

#include <math.h>
#include <stdio.h>
#include <string.h>

static int g_failures = 0;

#define CHECK(cond, ...)                                       \
    do                                                         \
    {                                                          \
        if (!(cond))                                           \
        {                                                      \
            fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__); \
            fprintf(stderr, __VA_ARGS__);                      \
            fprintf(stderr, "\n");                             \
            g_failures++;                                      \
        }                                                      \
    } while (0)

static StdDeck_CardMask no_dead(void)
{
    StdDeck_CardMask m;
    StdDeck_CardMask_RESET(m);
    return m;
}

static double weight_sum(const pe_range_t *r)
{
    double t = 0.0;
    size_t i;
    for (i = 0; i < r->count; ++i)
        t += r->combos[i].weight;
    return t;
}

/* ------------------------------------------------------------------ *
 * The counts the ticket names
 * ------------------------------------------------------------------ */

static void expect_count(const char *str, size_t expected)
{
    pe_range_t *r = NULL;
    pe_solver_status_t st = pe_solver_range_parse(game_holdem, str, no_dead(), &r);

    CHECK(st == PE_SOLVER_OK, "\"%s\" was refused (%d)", str, (int)st);
    if (st != PE_SOLVER_OK) return;

    CHECK(r->count == expected, "\"%s\" holds %zu combos, expected %zu",
          str, r->count, expected);

    /* Every weight equal, and summing to 1: an unweighted range is uniform. */
    CHECK(fabs(weight_sum(r) - 1.0) < 1e-12,
          "\"%s\" weights sum to %.17g", str, weight_sum(r));
    if (r->count > 0)
    {
        double w0 = r->combos[0].weight;
        size_t i;
        for (i = 1; i < r->count; ++i)
            CHECK(fabs(r->combos[i].weight - w0) < 1e-12,
                  "\"%s\" combo %zu weighs %.17g, expected %.17g",
                  str, i, r->combos[i].weight, w0);
        CHECK(fabs(w0 - 1.0 / (double)expected) < 1e-12,
              "\"%s\" uniform weight is %.17g, expected %.17g",
              str, w0, 1.0 / (double)expected);
    }

    CHECK(pe_solver_range_is_prepared(r, 1e-12), "\"%s\" is not prepared", str);
    pe_range_free(r);
}

static void test_hand_counts(void)
{
    expect_count("AA", 6);       /* C(4,2) */
    expect_count("AKs", 4);      /* one per suit */
    expect_count("AKo", 12);     /* 4*4 - 4 */
    expect_count("AA,KK", 12);
}

/* ------------------------------------------------------------------ *
 * Refusals
 * ------------------------------------------------------------------ */

static void test_refusals(void)
{
    pe_range_t *r = (pe_range_t *)(uintptr_t)1;   /* poisoned */

    /* A string that reaches nothing is a rejected string, not an empty range
       the caller discovers three layers down. */
    CHECK(pe_solver_range_parse(game_holdem, "", no_dead(), &r) != PE_SOLVER_OK,
          "an empty string produced a range");
    CHECK(r == NULL, "a refused parse left a pointer behind");

    r = (pe_range_t *)(uintptr_t)1;
    CHECK(pe_solver_range_parse(game_holdem, "@@@", no_dead(), &r) != PE_SOLVER_OK,
          "nonsense produced a range");
    CHECK(r == NULL, "a refused parse left a pointer behind");

    CHECK(pe_solver_range_parse(game_holdem, NULL, no_dead(), &r)
              == PE_SOLVER_ERR_NULL_ARGUMENT, "NULL string");
    CHECK(pe_solver_range_parse(game_holdem, "AA", no_dead(), NULL)
              == PE_SOLVER_ERR_NULL_ARGUMENT, "NULL out");
    CHECK(pe_solver_range_prepare(NULL) == PE_SOLVER_ERR_NULL_ARGUMENT, "NULL range");
}

/* ------------------------------------------------------------------ *
 * The invariants, on ranges built by hand
 * ------------------------------------------------------------------ */

static pe_range_t *hand_built(const pe_combo_t *src, size_t n)
{
    pe_range_t *r = NULL;
    size_t i;

    if (pe_solver_range_parse(game_holdem, "AA", no_dead(), &r) != PE_SOLVER_OK)
        return NULL;
    /* Reuse the allocation, overwrite the contents: building a pe_range_t from
       nothing is the range engine's business, not this test's. */
    for (i = 0; i < n && i < r->count; ++i)
        r->combos[i] = src[i];
    r->count = (n < r->count) ? n : r->count;
    return r;
}

static void test_duplicates_are_folded(void)
{
    pe_range_t *seed = NULL;
    pe_combo_t src[4];
    pe_range_t *r;
    double total;

    CHECK(pe_solver_range_parse(game_holdem, "AA", no_dead(), &seed) == PE_SOLVER_OK,
          "seed parse failed");
    if (!seed) return;

    /* Two distinct hands, one of them listed twice with different weights. */
    src[0] = seed->combos[0]; src[0].weight = 0.25;
    src[1] = seed->combos[1]; src[1].weight = 0.25;
    src[2] = seed->combos[0]; src[2].weight = 0.50;   /* duplicate of [0] */
    src[3] = seed->combos[1]; src[3].weight = 0.00;   /* dropped */
    pe_range_free(seed);

    r = hand_built(src, 4);
    CHECK(r != NULL, "hand-built range failed");
    if (!r) return;

    CHECK(pe_solver_range_prepare(r) == PE_SOLVER_OK, "prepare failed");
    CHECK(r->count == 2, "duplicates left %zu combos, expected 2", r->count);

    total = weight_sum(r);
    CHECK(fabs(total - 1.0) < 1e-12, "weights sum to %.17g", total);

    /* 0.25 + 0.50 against 0.25 + 0.00, normalised: 0.75 and 0.25. */
    {
        double a = r->combos[0].weight, b = r->combos[1].weight;
        double hi = (a > b) ? a : b, lo = (a > b) ? b : a;
        CHECK(fabs(hi - 0.75) < 1e-12, "folded weight is %.17g, expected 0.75", hi);
        CHECK(fabs(lo - 0.25) < 1e-12, "other weight is %.17g, expected 0.25", lo);
    }

    CHECK(pe_solver_range_is_prepared(r, 1e-12), "not prepared after preparing");
    pe_range_free(r);
}

static void test_preparation_is_idempotent(void)
{
    pe_range_t *r = NULL;
    double first[16];
    size_t n, i;

    CHECK(pe_solver_range_parse(game_holdem, "AA,KK,AKs", no_dead(), &r) == PE_SOLVER_OK,
          "parse failed");
    if (!r) return;

    n = (r->count < 16) ? r->count : 16;
    for (i = 0; i < n; ++i)
        first[i] = r->combos[i].weight;

    /* Preparing again must change nothing: the traversal may re-enter setup
       between iterations, and a second normalisation that shifted weights
       would move the solve without anyone asking. */
    CHECK(pe_solver_range_prepare(r) == PE_SOLVER_OK, "second prepare failed");
    for (i = 0; i < n; ++i)
        CHECK(r->combos[i].weight == first[i],
              "combo %zu moved from %.17g to %.17g", i, first[i], r->combos[i].weight);

    pe_range_free(r);
}

static void test_bad_weights_are_refused(void)
{
    pe_range_t *seed = NULL;
    pe_combo_t src[2];
    pe_range_t *r;

    CHECK(pe_solver_range_parse(game_holdem, "AA", no_dead(), &seed) == PE_SOLVER_OK,
          "seed parse failed");
    if (!seed) return;
    src[0] = seed->combos[0];
    src[1] = seed->combos[1];
    pe_range_free(seed);

    /* Negative: refused rather than clamped. A clamp would hide a caller's
       arithmetic error inside a solve whose numbers still look plausible. */
    src[0].weight = -0.5; src[1].weight = 1.0;
    r = hand_built(src, 2);
    CHECK(pe_solver_range_prepare(r) == PE_SOLVER_ERR_INVALID_CONFIG,
          "a negative weight was accepted");
    pe_range_free(r);

    /* All zero: nothing to normalise against. */
    src[0].weight = 0.0; src[1].weight = 0.0;
    r = hand_built(src, 2);
    CHECK(pe_solver_range_prepare(r) == PE_SOLVER_ERR_INVALID_CONFIG,
          "an all-zero range was accepted");
    pe_range_free(r);
}

static void test_order_is_stable(void)
{
    pe_range_t *a = NULL;
    pe_range_t *b = NULL;
    size_t i;

    /* The same set written in two orders must come out identical: a combo
       index is what a checkpoint stores and what a device buffer is addressed
       by, so it cannot depend on how the string was typed. */
    CHECK(pe_solver_range_parse(game_holdem, "AA,KK,QQ", no_dead(), &a) == PE_SOLVER_OK,
          "parse a failed");
    CHECK(pe_solver_range_parse(game_holdem, "QQ,KK,AA", no_dead(), &b) == PE_SOLVER_OK,
          "parse b failed");
    if (!a || !b) { pe_range_free(a); pe_range_free(b); return; }

    CHECK(a->count == b->count, "counts differ: %zu vs %zu", a->count, b->count);
    for (i = 0; i < a->count && i < b->count; ++i)
    {
        CHECK(memcmp(&a->combos[i].hand, &b->combos[i].hand,
                     sizeof(StdDeck_CardMask)) == 0,
              "combo %zu differs between the two orderings", i);
        CHECK(a->combos[i].weight == b->combos[i].weight,
              "combo %zu weighs differently", i);
    }

    pe_range_free(a);
    pe_range_free(b);
}

static void test_view(void)
{
    pe_range_t *r = NULL;
    pe_range_view_t v;

    CHECK(pe_solver_range_parse(game_holdem, "AA", no_dead(), &r) == PE_SOLVER_OK,
          "parse failed");
    v = pe_solver_range_view(r);
    CHECK(v.count == 6 && v.combos == r->combos, "the view does not borrow");

    v = pe_solver_range_view(NULL);
    CHECK(v.combos == NULL && v.count == 0, "a view of nothing is not empty");
    pe_range_free(r);
}

static void test_pineapple_named_ranges(void)
{
    const struct { const char *name; size_t count; } cases[] = {
        {"AKQ", 64u}, {"AAx", 292u}, {"xxx", 22100u},
        {"AKQ[suits=3]", 4u}, {"AKQ[suits=2-1]", 36u},
        {"AKQ[suits=1-1-1]", 24u}, {"AsKhQd", 1u}
    };
    for (size_t i = 0u; i < sizeof(cases) / sizeof(cases[0]); ++i)
    {
        pe_range_t *range = NULL;
        pe_status_t status = pe_range_parse(game_pineapple, cases[i].name,
                                           no_dead(), NULL, &range);
        CHECK(status == PE_STATUS_OK && range != NULL, "Pineapple %s failed", cases[i].name);
        if (range)
        {
            CHECK(range->count == cases[i].count, "%s has %zu combos, expected %zu",
                  cases[i].name, range->count, cases[i].count);
            pe_range_free(range);
        }
    }
    StdDeck_CardMask dead = no_dead();
    StdDeck_CardMask_SET(dead, StdDeck_MAKE_CARD(StdDeck_Rank_ACE, StdDeck_Suit_SPADES));
    pe_range_t *weighted = NULL;
    CHECK(pe_range_parse(game_pineapple8, "AKQ:0.5", dead, NULL, &weighted)
          == PE_STATUS_OK && weighted != NULL, "weighted Pineapple parse failed");
    if (weighted)
    {
        CHECK(weighted->count == 48u, "blocked Pineapple count %zu", weighted->count);
        for (size_t i = 0u; i < weighted->count; ++i)
        {
            CHECK(weighted->combos[i].weight == 0.5, "Pineapple weight differs");
            CHECK(!StdDeck_CardMask_ANY_SET(weighted->combos[i].hand, dead),
                  "Pineapple returned a dead card");
        }
        pe_range_free(weighted);
    }
    weighted = NULL;
    CHECK(pe_range_parse(game_pineapple, "AsKhQd", dead, NULL, &weighted)
          == PE_STATUS_OK && weighted != NULL && weighted->count == 0u,
          "blocked concrete Pineapple hand was not skipped");
    pe_range_free(weighted);

    /* A blocked pattern contributes no hands and does not invalidate later terms. */
    StdDeck_CardMask_SET(dead, StdDeck_MAKE_CARD(StdDeck_Rank_ACE, StdDeck_Suit_HEARTS));
    weighted = NULL;
    CHECK(pe_range_parse(game_pineapple, "AAA,KKK:0.5", dead, NULL, &weighted)
          == PE_STATUS_OK && weighted != NULL && weighted->count == 4u,
          "blocked named pattern discarded live hands");
    if (weighted) {
        CHECK(weighted->total_weight == 2.0, "live pattern weight differs");
        pe_range_free(weighted);
    }

    pe_parse_opts_t opts;
    pe_range_opts_init(&opts);
    opts.allow_weights = 0;
    opts.default_weight = 0.25;
    weighted = NULL;
    CHECK(pe_range_parse(game_pineapple, "AKQ:0.5", no_dead(), &opts, &weighted)
          == PE_STATUS_PARSE_ERROR && weighted == NULL, "disabled weight accepted");
    CHECK(pe_range_parse(game_pineapple, " AKQ ", no_dead(), &opts, &weighted)
          == PE_STATUS_OK && weighted != NULL && weighted->total_weight == 16.0,
          "unweighted default rejected");
    pe_range_free(weighted);

    char broad[100] = "xxx";
    for (size_t i = 1u; i < 23u; ++i) strcat(broad, ",xxx");
    weighted = NULL;
    CHECK(pe_range_parse(game_pineapple, broad, no_dead(), NULL, &weighted)
          == PE_STATUS_PARSE_ERROR && weighted == NULL, "cumulative range limit not enforced");

    const char *invalid[] = {"AKQ[suits=2-2]", "AKQ[suits=0-3]", "10%", "AsAsQd", "AKQs",
                             "AKQ[sui ts=2-1]", "AKQ[suits=2 -1]"};
    for (size_t i = 0u; i < sizeof(invalid) / sizeof(invalid[0]); ++i)
    {
        pe_range_t *range = NULL;
        CHECK(pe_range_parse(game_pineapple8, invalid[i], no_dead(), NULL, &range)
              != PE_STATUS_OK, "invalid Pineapple token %s accepted", invalid[i]);
        pe_range_free(range);
    }
}

/* Both public parsers must reject short Omaha tokens before dead-card filtering. */
static void test_omaha_private_width(void)
{
    const enum_game_t four[] = {game_omaha, game_omaha8};
    const enum_game_t five[] = {game_omaha5, game_omaha85, game_doubleboard_omaha85};
    const enum_game_t six[] = {game_omaha6, game_omaha86};
    const char *bad[] = {"AA@100", "AA@100,KK@50", "AsKsQhJc,AA@100",
                         "AAxx,KK", "AsKs", "AsKsQsQs"};
    StdDeck_CardMask dead = no_dead();
    StdDeck_CardMask_SET(dead, StdDeck_MAKE_CARD(StdDeck_Rank_ACE, StdDeck_Suit_SPADES));
    for (size_t g = 0; g < sizeof(four)/sizeof(four[0]); ++g) {
        for (size_t i = 0; i < sizeof(bad)/sizeof(bad[0]); ++i) {
            pe_range_t *pe = NULL;
            arp_range_t arp = {0};
            CHECK(pe_range_parse(four[g], bad[i], dead, NULL, &pe) != PE_STATUS_OK &&
                  pe == NULL, "PE accepted invalid Omaha %s", bad[i]);
            int ok = ARP_ParseOmahaRange(bad[i], dead, four[g], &arp);
            CHECK(!ok, "ARP accepted invalid Omaha %s", bad[i]);
            if (ok) ARP_FreeRange(&arp);
        }
    }

    arp_range_t invalid = {0};
    arp_error_details_t detail = {0};
    CHECK(!ARP_ParseRangeWithError("AA", no_dead(), game_omaha, &invalid, &detail) &&
          strstr(detail.error_message, "Omaha") != NULL, "specific Omaha error");

    for (size_t g = 0; g < sizeof(four)/sizeof(four[0]); ++g) {
        pe_range_t *pe = NULL;
        arp_range_t arp = {0};
        const char *weighted = "KcKd9c9d@100,AcAdKhQs@50";
        int ok = pe_range_parse(four[g], weighted, no_dead(), NULL, &pe) == PE_STATUS_OK;
        CHECK(ok && pe && pe->count == 2, "PE weighted concrete PLO4");
        if (ok && pe) {
            CHECK(fabs(pe->combos[0].weight / pe->combos[1].weight - 2.0) < 1e-10,
                  "PE weight ratio");
            for (size_t i = 0; i < pe->count; ++i)
                CHECK(StdDeck_numCards(pe->combos[i].hand) == 4, "PE width");
        }
        pe_range_free(pe);
        ok = ARP_ParseOmahaRange(weighted, no_dead(), four[g], &arp);
        CHECK(ok && arp.count == 2, "ARP weighted concrete PLO4");
        if (ok) {
            CHECK(arp.has_weights && fabs(arp.weights[0] / arp.weights[1] - 2.0) < 1e-10,
                  "ARP weight ratio");
            for (size_t i = 0; i < arp.count; ++i)
                CHECK(StdDeck_numCards(arp.hands[i]) == 4, "ARP width");
            ARP_FreeRange(&arp);
        }
        pe = NULL;
        CHECK(pe_range_parse(four[g], "KcKd9c9d:1,AcAdKhQs:0.5", no_dead(), NULL, &pe)
              == PE_STATUS_OK && pe && pe->count == 2, "colon weights");
        pe_range_free(pe);
        pe = NULL;
        CHECK(pe_range_parse(four[g], "AsKsQhJc,KcKd9c9d", dead, NULL, &pe)
              == PE_STATUS_OK && pe && pe->count == 1, "blocked concrete");
        pe_range_free(pe);
        const char *expressions[] = {"AsKsQhJc@50 + AcKcQdJh@50",
                                     "AsKsQhJc@50 - AcKcQdJh@50", "AAxx + 10%"};
        for (size_t i = 0; i < sizeof(expressions)/sizeof(expressions[0]); ++i) {
            pe = NULL;
            arp_range_t reference = {0};
            int parsed = ARP_ParseOmahaRange(expressions[i], no_dead(), four[g], &reference);
            int status = pe_range_parse(four[g], expressions[i], no_dead(), NULL, &pe);
            CHECK(parsed && status == PE_STATUS_OK && pe && pe->count == reference.count,
                  "weighted Omaha expression %s", expressions[i]);
            if (parsed) ARP_FreeRange(&reference);
            pe_range_free(pe);
        }
    }

    for (size_t g = 0; g < sizeof(five)/sizeof(five[0]); ++g) {
        pe_range_t *pe = NULL;
        CHECK(pe_range_parse(five[g], "AsKsQd3c9h", no_dead(), NULL, &pe)
              == PE_STATUS_OK && pe && pe->count == 1 &&
              StdDeck_numCards(pe->combos[0].hand) == 5, "PLO5 width");
        pe_range_free(pe);
        pe = NULL;
        CHECK(pe_range_parse(five[g], "AsKsQd3c9h,AA", no_dead(), NULL, &pe)
              != PE_STATUS_OK && !pe, "PLO5 partial failure");
    }
    for (size_t g = 0; g < sizeof(six)/sizeof(six[0]); ++g) {
        pe_range_t *pe = NULL;
        CHECK(pe_range_parse(six[g], "AsKsQd3c9hTc", no_dead(), NULL, &pe)
              == PE_STATUS_OK && pe && pe->count == 1 &&
              StdDeck_numCards(pe->combos[0].hand) == 6, "PLO6 width");
        pe_range_free(pe);
    }
    /* The PLO4 ARP dialect reserves wildcards for non-ace ranks. */
    StdDeck_CardMask restricted = no_dead();
    for (int card = 0; card < 52; ++card) {
        int keep = 0;
        const int ranks[] = {StdDeck_Rank_ACE, StdDeck_Rank_KING, StdDeck_Rank_QUEEN};
        for (size_t r = 0; r < sizeof(ranks)/sizeof(ranks[0]); ++r)
            for (int suit = 0; suit < 4; ++suit)
                if (card == StdDeck_MAKE_CARD(ranks[r], suit) &&
                    (r == 0 || (r == 1 && suit < 2) || (r == 2 && suit == 0))) keep = 1;
        if (!keep) StdDeck_CardMask_SET(restricted, card);
    }
    arp_range_t exactly = {0}, at_least = {0};
    int a = ARP_ParseOmahaRange("AAxx", restricted, game_omaha, &exactly);
    int b = ARP_ParseOmahaRange("AAxx + AAAx + AsAhAdAc", restricted, game_omaha, &at_least);
    CHECK(a && exactly.count == 18, "exactly two aces: %zu", exactly.count);
    CHECK(b && at_least.count == 31, "at least two aces: %zu", at_least.count);
    if (a) ARP_FreeRange(&exactly);
    if (b) ARP_FreeRange(&at_least);

    pe_range_t *hold = NULL;
    CHECK(pe_range_parse(game_holdem, "AA", no_dead(), NULL, &hold)
          == PE_STATUS_OK && hold && hold->count == 6, "Hold'em pair");
    pe_range_free(hold);
}

/* Top-percent tables rank four-card Omaha hands only. PLO5/PLO6 variants
 * used to receive 13,546 four-card masks from all three public entry points;
 * they must now be refused with nothing returned. */
static void test_top_percent_width(void)
{
    static const struct { enum_game_t game; const char *name; } wide[] = {
        {game_omaha5, "omaha5"}, {game_omaha85, "omaha85"},
        {game_doubleboard_omaha85, "doubleboard_omaha85"},
        {game_omaha6, "omaha6"}, {game_omaha86, "omaha86"},
    };
    static const enum_game_t four[] = {game_omaha, game_omaha8};

    for (size_t i = 0; i < sizeof(wide) / sizeof(wide[0]); ++i) {
        pe_range_t *r = (pe_range_t *)0x1;
        CHECK(pe_range_top_percent(wide[i].game, 0.05, no_dead(), &r)
                  == PE_STATUS_NOT_IMPLEMENTED,
              "%s top percent was not refused", wide[i].name);
        CHECK(r == NULL, "%s top percent left a range behind", wide[i].name);
        if (r && r != (pe_range_t *)0x1) pe_range_free(r);

        arp_range_t arp;
        memset(&arp, 0xA5, sizeof(arp));
        CHECK(!ARP_GetOmahaTopPercentage(0.05f, wide[i].game, no_dead(), &arp),
              "%s ARP Omaha top percent was not refused", wide[i].name);
        CHECK(arp.hands == NULL && arp.count == 0,
              "%s ARP Omaha top percent left hands behind", wide[i].name);

        memset(&arp, 0xA5, sizeof(arp));
        CHECK(!ARP_GetTopPercentage(0.05f, wide[i].game, no_dead(), &arp),
              "%s ARP top percent was not refused", wide[i].name);
        CHECK(arp.hands == NULL && arp.count == 0,
              "%s ARP top percent left hands behind", wide[i].name);
    }

    for (size_t i = 0; i < sizeof(four) / sizeof(four[0]); ++i) {
        pe_range_t *r = NULL;
        CHECK(pe_range_top_percent(four[i], 0.05, no_dead(), &r) == PE_STATUS_OK && r,
              "four-card top percent failed for game %d", (int)four[i]);
        for (size_t k = 0; r && k < r->count; ++k)
            if (StdDeck_numCards(r->combos[k].hand) != 4) {
                CHECK(0, "four-card top percent returned a %d-card hand",
                      StdDeck_numCards(r->combos[k].hand));
                break;
            }
        if (r) pe_range_free(r);
    }
}

int main(void)
{
    test_omaha_private_width();
    test_top_percent_width();
    test_hand_counts();
    test_pineapple_named_ranges();
    test_refusals();
    test_duplicates_are_folded();
    test_preparation_is_idempotent();
    test_bad_weights_are_refused();
    test_order_is_stable();
    test_view();

    if (g_failures != 0)
    {
        fprintf(stderr, "test_pe_range: %d failure(s)\n", g_failures);
        return 1;
    }

    printf("test_pe_range: ranges are deduplicated, ordered and normalised\n");
    return 0;
}
