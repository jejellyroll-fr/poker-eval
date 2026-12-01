/* Independent exhaustive oracle for the DSAS three-player mass operator. */

#include <poker_eval/solver/pe_dsas.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>

enum
{
    MAX_COMBINATIONS = 20000,
    HERO_COUNT = 12,
    OPPONENT_B_COUNT = 13,
    OPPONENT_C_COUNT = 14
};

static unsigned failures;

#define CHECK(condition, ...)                                             \
    do                                                                     \
    {                                                                      \
        if (!(condition))                                                  \
        {                                                                  \
            fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__);        \
            fprintf(stderr, __VA_ARGS__);                                  \
            fputc('\n', stderr);                                           \
            ++failures;                                                    \
        }                                                                  \
    } while (0)

static size_t enumerate_hands(unsigned deck_size, unsigned hand_size,
                              uint64_t *masks, size_t capacity)
{
    unsigned cards[6];
    size_t count = 0u;
    unsigned i;

    if (hand_size < 2u || hand_size > 6u || deck_size < hand_size)
        return 0u;
    for (i = 0u; i < hand_size; ++i)
        cards[i] = i;

    for (;;)
    {
        uint64_t mask = 0u;
        for (i = 0u; i < hand_size; ++i)
            mask |= UINT64_C(1) << cards[i];
        if (count >= capacity)
            return 0u;
        masks[count++] = mask;

        i = hand_size;
        while (i > 0u && cards[i - 1u] == deck_size - hand_size + i - 1u)
            --i;
        if (i == 0u)
            break;
        ++cards[i - 1u];
        while (i < hand_size)
        {
            cards[i] = cards[i - 1u] + 1u;
            ++i;
        }
    }
    return count;
}

static size_t gcd_size(size_t a, size_t b)
{
    while (b != 0u)
    {
        size_t remainder = a % b;
        a = b;
        b = remainder;
    }
    return a;
}

static void fill_range(pe_dsas_weighted_hand_t *range, size_t count,
                       const uint64_t *masks, size_t mask_count,
                       size_t offset, size_t stride, unsigned weight_seed)
{
    size_t i;
    for (i = 0u; i < count; ++i)
    {
        size_t index = (offset + i * stride) % mask_count;
        unsigned numerator = (unsigned)((index * 7u + weight_seed * 3u) % 17u);
        range[i].card_mask = masks[index];
        range[i].weight = (i + weight_seed) % 9u == 0u
                              ? 0.0
                              : (double)(numerator + 1u) / 17.0;
    }
}

/* Deliberately simple O(H*B*C) oracle: it enumerates legal triples directly
 * and shares no subset-moment or inclusion-exclusion logic with production. */
static void triple_oracle(const pe_dsas_mass_config_t *config,
                          const pe_dsas_weighted_hand_t *hero, size_t hero_count,
                          const pe_dsas_weighted_hand_t *opponent_b,
                          size_t opponent_b_count,
                          const pe_dsas_weighted_hand_t *opponent_c,
                          size_t opponent_c_count, double *out)
{
    size_t h;
    for (h = 0u; h < hero_count; ++h)
    {
        long double total = 0.0L;
        size_t b;
        for (b = 0u; b < opponent_b_count; ++b)
        {
            size_t c;
            if ((hero[h].card_mask & opponent_b[b].card_mask) != 0u ||
                (opponent_b[b].card_mask & config->unavailable_cards) != 0u)
                continue;
            for (c = 0u; c < opponent_c_count; ++c)
            {
                if ((hero[h].card_mask & opponent_c[c].card_mask) != 0u ||
                    (opponent_b[b].card_mask & opponent_c[c].card_mask) != 0u ||
                    (opponent_c[c].card_mask & config->unavailable_cards) != 0u)
                    continue;
                total += (long double)hero[h].weight *
                         (long double)opponent_b[b].weight *
                         (long double)opponent_c[c].weight;
            }
        }
        out[h] = (double)total;
    }
}

static pe_dsas_mass_config_t config_for(unsigned hand_size,
                                        uint64_t unavailable_cards)
{
    pe_dsas_mass_config_t config;
    config.private_cards_per_hand = (uint8_t)hand_size;
    config.unavailable_cards = unavailable_cards;
    config.max_subset_insertions = 10000u;
    config.max_hero_subset_queries = UINT64_C(10000000);
    return config;
}

static void compare_fixture(unsigned hand_size)
{
    const unsigned deck_size = hand_size * 3u;
    const uint64_t unavailable = UINT64_C(1) << 51u;
    uint64_t masks[MAX_COMBINATIONS];
    pe_dsas_weighted_hand_t hero[HERO_COUNT];
    pe_dsas_weighted_hand_t opponent_b[OPPONENT_B_COUNT];
    pe_dsas_weighted_hand_t opponent_c[OPPONENT_C_COUNT];
    double actual[HERO_COUNT];
    double expected[HERO_COUNT];
    double swapped[HERO_COUNT];
    pe_dsas_mass_report_t report = {0};
    pe_dsas_mass_config_t config = config_for(hand_size, unavailable);
    size_t mask_count = enumerate_hands(deck_size, hand_size, masks,
                                        MAX_COMBINATIONS);
    size_t stride = 5u;
    size_t i;
    int has_positive_mass = 0;
    int status;

    CHECK(mask_count >= OPPONENT_C_COUNT,
          "hand enumeration too small for %u-card fixture", hand_size);
    if (mask_count < OPPONENT_C_COUNT)
        return;
    while (gcd_size(stride, mask_count) != 1u)
        ++stride;

    fill_range(hero, HERO_COUNT, masks, mask_count, 0u, stride, 1u);
    fill_range(opponent_b, OPPONENT_B_COUNT, masks, mask_count, 1u, stride, 3u);
    fill_range(opponent_c, OPPONENT_C_COUNT, masks, mask_count, 2u, stride, 5u);
    hero[0].card_mask = 0u;
    opponent_b[0].card_mask = 0u;
    opponent_c[0].card_mask = 0u;
    for (i = 0u; i < hand_size; ++i)
    {
        hero[0].card_mask |= UINT64_C(1) << i;
        opponent_b[0].card_mask |= UINT64_C(1) << (hand_size + i);
        opponent_c[0].card_mask |= UINT64_C(1) << (2u * hand_size + i);
    }
    hero[0].weight = 1.0 / 17.0;
    opponent_b[0].weight = 3.0 / 17.0;
    opponent_c[0].weight = 5.0 / 17.0;
    triple_oracle(&config, hero, HERO_COUNT, opponent_b, OPPONENT_B_COUNT,
                  opponent_c, OPPONENT_C_COUNT, expected);
    for (i = 0u; i < HERO_COUNT; ++i)
        if (expected[i] > 0.0)
            has_positive_mass = 1;
    CHECK(has_positive_mass,
          "%u-card fixture must contain a positive legal triple", hand_size);

    for (i = 0u; i < HERO_COUNT; ++i)
        actual[i] = -1.0;
    status = pe_dsas_three_player_compatible_mass(
        &config, hero, HERO_COUNT, opponent_b, OPPONENT_B_COUNT,
        opponent_c, OPPONENT_C_COUNT, actual, &report);
    CHECK(status == 0,
          "%u-card DSAS call failed", hand_size);
    if (status != 0)
        return;
    for (i = 0u; i < HERO_COUNT; ++i)
    {
        double error = fabs(actual[i] - expected[i]);
        double bound = 1e-12 * (1.0 + fabs(expected[i]));
        CHECK(isfinite(actual[i]) && error <= bound,
              "%u-card hero %zu: DSAS %.17g, triple oracle %.17g, bound %.3g",
              hand_size, i, actual[i], expected[i], bound);
        if (hero[i].weight == 0.0)
            CHECK(actual[i] == 0.0,
                  "%u-card zero-reach hero %zu has nonzero mass %.17g",
                  hand_size, i, actual[i]);
    }
    CHECK(report.subset_insertions > 0u,
          "%u-card DSAS report omitted subset insertions", hand_size);
    CHECK(report.hero_subset_queries > 0u,
          "%u-card DSAS report omitted hero queries", hand_size);
    CHECK(report.moment_table_bytes > 0u,
          "%u-card DSAS report omitted table memory", hand_size);

    for (i = 0u; i < HERO_COUNT; ++i)
        swapped[i] = -1.0;
    status = pe_dsas_three_player_compatible_mass(
        &config, hero, HERO_COUNT, opponent_c, OPPONENT_C_COUNT,
        opponent_b, OPPONENT_B_COUNT, swapped, NULL);
    CHECK(status == 0,
          "%u-card seat-swapped DSAS call failed", hand_size);
    if (status != 0)
        return;
    for (i = 0u; i < HERO_COUNT; ++i)
        CHECK(isfinite(swapped[i]) && fabs(swapped[i] - actual[i]) <=
                  1e-12 * (1.0 + fabs(actual[i])),
              "%u-card opponent-seat swap changed hero %zu mass", hand_size, i);
}

static void test_opponents_colliding_have_zero_mass(void)
{
    const pe_dsas_mass_config_t config = config_for(2u, 0u);
    const pe_dsas_weighted_hand_t hero[] = {{UINT64_C(0x3), 0.5}};
    const pe_dsas_weighted_hand_t opponent_b[] = {{UINT64_C(0xC), 0.7}};
    const pe_dsas_weighted_hand_t opponent_c[] = {{UINT64_C(0xC), 0.9}};
    double mass = -1.0;

    CHECK(pe_dsas_three_player_compatible_mass(
              &config, hero, 1u, opponent_b, 1u, opponent_c, 1u,
              &mass, NULL) == 0,
          "DSAS should accept a fixture with no legal triple");
    CHECK(mass == 0.0,
          "opponents holding the same cards must have zero joint mass");
}

static void test_query_cap_refusal_preserves_output(void)
{
    pe_dsas_mass_config_t config = config_for(2u, 0u);
    const pe_dsas_weighted_hand_t hero[] = {{UINT64_C(0x3), 1.0}};
    const pe_dsas_weighted_hand_t opponent_b[] = {{UINT64_C(0xC), 1.0}};
    const pe_dsas_weighted_hand_t opponent_c[] = {{UINT64_C(0x30), 1.0}};
    double mass = 42.0;

    config.max_hero_subset_queries = 1u;
    CHECK(pe_dsas_three_player_compatible_mass(
              &config, hero, 1u, opponent_b, 1u, opponent_c, 1u,
              &mass, NULL) != 0,
          "DSAS should refuse a request above the query cap");
    CHECK(mass == 42.0,
          "query-cap refusal must leave caller output untouched");
}

static void payoff_oracle(
    const pe_dsas_ranked_weighted_hand_t *hero, size_t hero_count,
    const double *investment,
    const pe_dsas_ranked_weighted_hand_t *opponent_b, size_t b_count,
    const pe_dsas_ranked_weighted_hand_t *opponent_c, size_t c_count,
    uint64_t unavailable, double pot, pe_dsas_payoff_t *out)
{
    size_t h;
    for (h = 0u; h < hero_count; ++h)
    {
        long double compatible = 0.0L;
        long double wins = 0.0L;
        long double ties = 0.0L;
        long double gross = 0.0L;
        size_t b;
        for (b = 0u; b < b_count; ++b)
        {
            size_t c;
            if ((hero[h].card_mask & opponent_b[b].card_mask) != 0u ||
                (opponent_b[b].card_mask & unavailable) != 0u)
                continue;
            for (c = 0u; c < c_count; ++c)
            {
                long double weight;
                int64_t best;
                unsigned winners = 0u;
                if ((hero[h].card_mask & opponent_c[c].card_mask) != 0u ||
                    (opponent_b[b].card_mask & opponent_c[c].card_mask) != 0u ||
                    (opponent_c[c].card_mask & unavailable) != 0u)
                    continue;
                weight = (long double)hero[h].weight *
                         (long double)opponent_b[b].weight *
                         (long double)opponent_c[c].weight;
                compatible += weight;
                best = hero[h].strength;
                if (opponent_b[b].strength > best)
                    best = opponent_b[b].strength;
                if (opponent_c[c].strength > best)
                    best = opponent_c[c].strength;
                if (hero[h].strength != best)
                    continue;
                ++winners;
                if (opponent_b[b].strength == best)
                    ++winners;
                if (opponent_c[c].strength == best)
                    ++winners;
                if (winners == 1u)
                    wins += weight;
                else
                    ties += weight;
                gross += weight * (long double)pot / (long double)winners;
            }
        }
        out[h].compatible_mass = (double)compatible;
        out[h].outright_win_mass = (double)wins;
        out[h].tie_mass = (double)ties;
        out[h].gross_pot_share_mass = (double)gross;
        out[h].net_payoff_mass =
            (double)(gross - (long double)investment[h] * compatible);
    }
}

static void test_ranked_payoff_against_triple_oracle(void)
{
    const uint64_t unavailable = UINT64_C(1) << 51u;
    const double pot = 3.25;
    pe_dsas_ranked_weighted_hand_t hero[] = {
        {UINT64_C(0x3), 1.0 / 3.0, 5},
        {UINT64_C(0xC), 0.7, 7},
        {UINT64_C(0x30), 0.9, 9},
    };
    pe_dsas_ranked_weighted_hand_t opponent_b[] = {
        {UINT64_C(0xC0), 0.25, 4},
        {UINT64_C(0x300), 0.5, 5},
        {UINT64_C(0xC00), 0.75, 7},
        {UINT64_C(0x3000), 1.0 / 17.0, 9},
        {UINT64_C(0xC000), 0.0, 12},
    };
    pe_dsas_ranked_weighted_hand_t opponent_c[] = {
        {UINT64_C(0x30000), 0.4, 3},
        {UINT64_C(0xC0000), 0.6, 5},
        {UINT64_C(0x300000), 0.8, 7},
        {UINT64_C(0xC00000), 1.0 / 19.0, 9},
        {UINT64_C(0x3000000), 0.2, 10},
    };
    const double investment[] = {0.5, 1.25, 2.0};
    pe_dsas_mass_config_t config = config_for(2u, unavailable);
    pe_dsas_payoff_t actual[3];
    pe_dsas_payoff_t expected[3];
    pe_dsas_payoff_t swapped[3];
    pe_dsas_mass_report_t report = {0};
    size_t h;
    int status;

    /* Make one opponent collision explicit while preserving hand size. */
    opponent_c[4].card_mask = UINT64_C(0xC00);
    payoff_oracle(hero, 3u, investment, opponent_b, 5u, opponent_c, 5u,
                  unavailable, pot, expected);
    CHECK(expected[0].outright_win_mass > 0.0 &&
              expected[0].tie_mass > 0.0,
          "payoff fixture must exercise both sole wins and ties");
    status = pe_dsas_three_player_high_payoff(
        &config, hero, 3u, investment, opponent_b, 5u, opponent_c, 5u,
        pot, actual, &report);
    CHECK(status == 0, "DSAS ranked payoff call failed");
    if (status != 0)
        return;
    CHECK(report.subset_insertions > 0u && report.hero_subset_queries > 0u,
          "ranked payoff report omitted cumulative work");
    for (h = 0u; h < 3u; ++h)
    {
        const double tolerance = 1e-12;
        CHECK(fabs(actual[h].compatible_mass - expected[h].compatible_mass) <=
                  tolerance * (1.0 + fabs(expected[h].compatible_mass)),
              "hero %zu compatible mass differs from triple oracle", h);
        CHECK(fabs(actual[h].outright_win_mass -
                   expected[h].outright_win_mass) <=
                  tolerance * (1.0 + fabs(expected[h].outright_win_mass)),
              "hero %zu win mass differs from triple oracle", h);
        CHECK(fabs(actual[h].tie_mass - expected[h].tie_mass) <=
                  tolerance * (1.0 + fabs(expected[h].tie_mass)),
              "hero %zu tie mass differs from triple oracle", h);
        CHECK(fabs(actual[h].gross_pot_share_mass -
                   expected[h].gross_pot_share_mass) <=
                  tolerance * (1.0 + fabs(expected[h].gross_pot_share_mass)),
              "hero %zu gross pot share differs from triple oracle", h);
        CHECK(fabs(actual[h].net_payoff_mass -
                   expected[h].net_payoff_mass) <=
                  tolerance * (1.0 + fabs(expected[h].net_payoff_mass)),
              "hero %zu net payoff differs from triple oracle", h);
        CHECK(actual[h].gross_pot_share_mass <=
                  pot * actual[h].compatible_mass + tolerance,
              "hero %zu gross share exceeds the compatible pot mass", h);
    }
    status = pe_dsas_three_player_high_payoff(
        &config, hero, 3u, investment, opponent_c, 5u, opponent_b, 5u,
        pot, swapped, NULL);
    CHECK(status == 0, "seat-swapped DSAS ranked payoff call failed");
    if (status == 0)
        for (h = 0u; h < 3u; ++h)
            CHECK(fabs(swapped[h].net_payoff_mass -
                       actual[h].net_payoff_mass) <=
                      1e-12 * (1.0 + fabs(actual[h].net_payoff_mass)),
                  "seat swap changed hero %zu payoff", h);

    config.max_subset_insertions = 1u;
    actual[0].net_payoff_mass = 42.0;
    report.subset_insertions = 123u;
    status = pe_dsas_three_player_high_payoff(
        &config, hero, 3u, investment, opponent_b, 5u, opponent_c, 5u,
        pot, actual, &report);
    CHECK(status != 0, "ranked payoff should refuse the insertion cap");
    CHECK(actual[0].net_payoff_mass == 42.0 &&
              report.subset_insertions == 123u,
          "cap refusal must leave payoff and report untouched");

    config = config_for(2u, 0u);
    config.max_hero_subset_queries = 1u;
    actual[0].net_payoff_mass = 84.0;
    report.hero_subset_queries = 456u;
    status = pe_dsas_three_player_high_payoff(
        &config, hero, 3u, investment, opponent_b, 5u, opponent_c, 5u,
        pot, actual, &report);
    CHECK(status != 0, "ranked payoff should refuse the cumulative query cap");
    CHECK(actual[0].net_payoff_mass == 84.0 &&
              report.hero_subset_queries == 456u,
          "query-cap refusal must leave payoff and report untouched");
}

static void test_three_way_tie_split(void)
{
    const pe_dsas_mass_config_t config = config_for(2u, 0u);
    const pe_dsas_ranked_weighted_hand_t hero[] = {
        {UINT64_C(0x3), 0.5, 100},
    };
    const pe_dsas_ranked_weighted_hand_t opponent_b[] = {
        {UINT64_C(0xC), 0.7, 100},
    };
    const pe_dsas_ranked_weighted_hand_t opponent_c[] = {
        {UINT64_C(0x30), 0.9, 100},
    };
    const double investment[] = {0.25};
    pe_dsas_payoff_t result;

    CHECK(pe_dsas_three_player_high_payoff(
              &config, hero, 1u, investment, opponent_b, 1u,
              opponent_c, 1u, 3.0, &result, NULL) == 0,
          "three-way tie fixture failed");
    CHECK(fabs(result.compatible_mass - 0.315) <= 1e-14,
          "three-way tie compatible mass is incorrect");
    CHECK(fabs(result.outright_win_mass) <= 1e-14 &&
              fabs(result.tie_mass - 0.315) <= 1e-14,
          "three-way tie was not classified as a tie");
    CHECK(fabs(result.gross_pot_share_mass - 0.315) <= 1e-14,
          "three-way tie did not award exactly one third of the pot mass");
    CHECK(fabs(result.net_payoff_mass - 0.23625) <= 1e-14,
          "three-way tie net payoff is incorrect");
}

static uint64_t interval_hand(unsigned first_card, unsigned hand_size)
{
    uint64_t mask = 0u;
    unsigned card;
    for (card = first_card; card < first_card + hand_size; ++card)
        mask |= UINT64_C(1) << card;
    return mask;
}

static void fill_ranked_range(pe_dsas_ranked_weighted_hand_t *range,
                              size_t count, const uint64_t *masks,
                              size_t mask_count, size_t offset,
                              size_t stride, unsigned seed)
{
    size_t i;
    for (i = 0u; i < count; ++i)
    {
        size_t index = (offset + i * stride) % mask_count;
        unsigned numerator = (unsigned)((index * 7u + seed * 3u) % 17u);
        range[i].card_mask = masks[index];
        range[i].weight = (double)(numerator + 1u) / 17.0;
        range[i].strength = (int64_t)((i * 5u + seed * 3u) % 19u);
    }
}

static void test_ranked_payoff_card_widths(void)
{
    unsigned hand_size;
    for (hand_size = 2u; hand_size <= 6u; ++hand_size)
    {
        enum { PAYOFF_RANGE_COUNT = 6 };
        uint64_t masks[MAX_COMBINATIONS];
        pe_dsas_ranked_weighted_hand_t hero[PAYOFF_RANGE_COUNT];
        pe_dsas_ranked_weighted_hand_t opponent_b[PAYOFF_RANGE_COUNT];
        pe_dsas_ranked_weighted_hand_t opponent_c[PAYOFF_RANGE_COUNT];
        pe_dsas_payoff_t actual[PAYOFF_RANGE_COUNT];
        pe_dsas_payoff_t expected[PAYOFF_RANGE_COUNT];
        double investment[PAYOFF_RANGE_COUNT];
        const uint64_t unavailable = UINT64_C(1) << 51u;
        const double pot = 4.5;
        pe_dsas_mass_config_t config = config_for(hand_size, unavailable);
        size_t mask_count = enumerate_hands(hand_size * 3u, hand_size,
                                            masks, MAX_COMBINATIONS);
        size_t stride = 5u;
        size_t i;
        int status;
        CHECK(mask_count >= PAYOFF_RANGE_COUNT,
              "ranked payoff %u-card deck has too few hands", hand_size);
        if (mask_count < PAYOFF_RANGE_COUNT)
            continue;
        while (gcd_size(stride, mask_count) != 1u)
            ++stride;
        fill_ranked_range(hero, PAYOFF_RANGE_COUNT, masks, mask_count,
                          0u, stride, 1u);
        fill_ranked_range(opponent_b, PAYOFF_RANGE_COUNT, masks, mask_count,
                          1u, stride, 3u);
        fill_ranked_range(opponent_c, PAYOFF_RANGE_COUNT, masks, mask_count,
                          2u, stride, 5u);
        for (i = 0u; i < PAYOFF_RANGE_COUNT; ++i)
            investment[i] = (double)(i + 1u) / 8.0;

        /* The first three rows share one legal deal to force win, two-way tie,
         * and three-way tie cases at every supported private-card width. */
        hero[0].card_mask = hero[1].card_mask = hero[2].card_mask =
            interval_hand(0u, hand_size);
        opponent_b[0].card_mask = opponent_b[1].card_mask =
            opponent_b[2].card_mask = interval_hand(hand_size, hand_size);
        opponent_c[0].card_mask = opponent_c[1].card_mask =
            opponent_c[2].card_mask = interval_hand(2u * hand_size, hand_size);
        hero[0].strength = 10;
        hero[1].strength = 10;
        hero[2].strength = 10;
        opponent_b[0].strength = 8;
        opponent_b[1].strength = 10;
        opponent_b[2].strength = 10;
        opponent_c[0].strength = 7;
        opponent_c[1].strength = 7;
        opponent_c[2].strength = 10;
        payoff_oracle(hero, PAYOFF_RANGE_COUNT, investment,
                      opponent_b, PAYOFF_RANGE_COUNT,
                      opponent_c, PAYOFF_RANGE_COUNT, unavailable, pot,
                      expected);
        CHECK(expected[0].outright_win_mass > 0.0 &&
                  expected[1].tie_mass > 0.0 &&
                  expected[2].tie_mass > 0.0,
              "%u-card payoff fixture lacks win/tie cases", hand_size);
        status = pe_dsas_three_player_high_payoff(
            &config, hero, PAYOFF_RANGE_COUNT, investment,
            opponent_b, PAYOFF_RANGE_COUNT,
            opponent_c, PAYOFF_RANGE_COUNT, pot, actual, NULL);
        CHECK(status == 0,
              "%u-card ranked payoff call failed: %d", hand_size, status);
        if (status != 0)
            continue;
        for (i = 0u; i < PAYOFF_RANGE_COUNT; ++i)
        {
            const double tolerance = 1e-12;
            CHECK(fabs(actual[i].compatible_mass -
                       expected[i].compatible_mass) <=
                      tolerance * (1.0 + fabs(expected[i].compatible_mass)),
                  "%u-card hero %zu compatible mass differs", hand_size, i);
            CHECK(fabs(actual[i].outright_win_mass -
                       expected[i].outright_win_mass) <=
                      tolerance * (1.0 + fabs(expected[i].outright_win_mass)),
                  "%u-card hero %zu win mass differs", hand_size, i);
            CHECK(fabs(actual[i].tie_mass - expected[i].tie_mass) <=
                      tolerance * (1.0 + fabs(expected[i].tie_mass)),
                  "%u-card hero %zu tie mass differs", hand_size, i);
            CHECK(fabs(actual[i].gross_pot_share_mass -
                       expected[i].gross_pot_share_mass) <=
                      tolerance * (1.0 + fabs(expected[i].gross_pot_share_mass)),
                  "%u-card hero %zu gross share differs", hand_size, i);
            CHECK(fabs(actual[i].net_payoff_mass -
                       expected[i].net_payoff_mass) <=
                      tolerance * (1.0 +
                          fabs(expected[i].gross_pot_share_mass) +
                          fabs(expected[i].gross_pot_share_mass -
                               expected[i].net_payoff_mass)),
                  "%u-card hero %zu net payoff differs", hand_size, i);
        }
    }
}

int main(void)
{
    unsigned hand_size;
    for (hand_size = 2u; hand_size <= 6u; ++hand_size)
        compare_fixture(hand_size);
    test_opponents_colliding_have_zero_mass();
    test_query_cap_refusal_preserves_output();
    test_ranked_payoff_against_triple_oracle();
    test_three_way_tie_split();
    test_ranked_payoff_card_widths();

    if (failures != 0u)
    {
        fprintf(stderr, "test_pe_dsas: %u failure(s)\n", failures);
        return 1;
    }
    puts("test_pe_dsas: exhaustive triple oracle passed for 2-6 cards");
    return 0;
}
