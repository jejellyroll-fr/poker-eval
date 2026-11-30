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

int main(void)
{
    unsigned hand_size;
    for (hand_size = 2u; hand_size <= 6u; ++hand_size)
        compare_fixture(hand_size);
    test_opponents_colliding_have_zero_mass();
    test_query_cap_refusal_preserves_output();

    if (failures != 0u)
    {
        fprintf(stderr, "test_pe_dsas: %u failure(s)\n", failures);
        return 1;
    }
    puts("test_pe_dsas: exhaustive triple oracle passed for 2-6 cards");
    return 0;
}
