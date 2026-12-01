/*
 * Reproducible DSAS payoff-kernel crossover probe for issue #358.
 * The reference is an optimized direct triple walk with the same weighted
 * outputs as the sparse subset-moment domain operator.
 */

#include <poker_eval/solver/pe_dsas.h>

#include <float.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

enum
{
    REPEATS = 5,
    CASE_COUNT = 5,
    HAND_SIZE_COUNT = 3,
    RANGE_KIND_COUNT = 2
};

#define RANDOM_ORACLE_ERROR_TOLERANCE 1e-12
#define DENSE_ORACLE_ERROR_TOLERANCE 5e-12
#if defined(PE_DSAS_ENABLE_EXPERIMENTAL_RANK_GROUPING)
#define RANK_GROUPING_ENABLED_TEXT "true"
#else
#define RANK_GROUPING_ENABLED_TEXT "false"
#endif

static const size_t range_sizes[CASE_COUNT] = {16u, 32u, 64u, 128u, 256u};
static const unsigned hand_sizes[HAND_SIZE_COUNT] = {4u, 5u, 6u};

static uint64_t next_random(uint64_t *state)
{
    uint64_t value = *state;
    value ^= value >> 12u;
    value ^= value << 25u;
    value ^= value >> 27u;
    *state = value;
    return value * UINT64_C(2685821657736338717);
}

static unsigned popcount64(uint64_t value)
{
    unsigned count = 0u;
    while (value != 0u)
    {
        value &= value - 1u;
        ++count;
    }
    return count;
}

static uint64_t mix64(uint64_t value)
{
    value ^= value >> 30u;
    value *= UINT64_C(0xBF58476D1CE4E5B9);
    value ^= value >> 27u;
    value *= UINT64_C(0x94D049BB133111EB);
    value ^= value >> 31u;
    return value;
}

static int contains_mask(const pe_dsas_ranked_weighted_hand_t *range,
                         size_t count, uint64_t mask)
{
    size_t i;
    for (i = 0u; i < count; ++i)
        if (range[i].card_mask == mask)
            return 1;
    return 0;
}

static int fill_range(pe_dsas_ranked_weighted_hand_t *range, size_t count,
                      unsigned hand_size, uint64_t seed)
{
    const uint64_t seat_seed = seed;
    size_t i;
    for (i = 0u; i < count; ++i)
    {
        uint64_t mask;
        unsigned card;
        do
        {
            mask = 0u;
            while (popcount64(mask) < hand_size)
            {
                card = (unsigned)(next_random(&seed) % 52u);
                mask |= UINT64_C(1) << card;
            }
        } while (contains_mask(range, i, mask));
        range[i].card_mask = mask;
        range[i].weight =
            (double)((i * 37u + (size_t)(seat_seed % 89u)) % 89u + 1u) /
            89.0;
        range[i].strength =
            (int64_t)(mix64(mask ^ seat_seed) % UINT64_C(31));
    }
    return 0;
}

static int fill_dense_overlap_range(
    pe_dsas_ranked_weighted_hand_t *range, size_t count,
    unsigned hand_size)
{
    const unsigned pool_size = hand_size + 9u;
    unsigned cards[6];
    size_t i;
    unsigned card_index;
    for (card_index = 0u; card_index < hand_size; ++card_index)
        cards[card_index] = card_index;
    for (i = 0u; i < count; ++i)
    {
        uint64_t mask = 0u;
        unsigned position;
        for (position = 0u; position < hand_size; ++position)
            mask |= UINT64_C(1) << cards[position];
        range[i].card_mask = mask;
        range[i].weight = (double)(i % 7u + 1u) / 7.0;
        range[i].strength = (int64_t)(i % 5u);
        if (i + 1u == count)
            break;
        position = hand_size;
        while (position > 0u)
        {
            unsigned reset;
            --position;
            if (cards[position] >= pool_size - hand_size + position)
                continue;
            ++cards[position];
            for (reset = position + 1u; reset < hand_size; ++reset)
                cards[reset] = cards[reset - 1u] + 1u;
            break;
        }
        if (position == 0u &&
            cards[0] >= pool_size - hand_size + 1u && i + 1u < count)
            return -1;
    }
    return 0;
}

static void direct_triple_oracle(
    const pe_dsas_ranked_weighted_hand_t *hero, size_t count,
    const double *investment,
    const pe_dsas_ranked_weighted_hand_t *opponent_b,
    const pe_dsas_ranked_weighted_hand_t *opponent_c,
    double pot, pe_dsas_payoff_t *out)
{
    size_t h;
    for (h = 0u; h < count; ++h)
    {
        long double compatible = 0.0L;
        long double wins = 0.0L;
        long double ties = 0.0L;
        long double gross = 0.0L;
        size_t b;
        for (b = 0u; b < count; ++b)
        {
            size_t c;
            if ((hero[h].card_mask & opponent_b[b].card_mask) != 0u)
                continue;
            for (c = 0u; c < count; ++c)
            {
                long double weight;
                int64_t best;
                unsigned winners = 0u;
                if ((hero[h].card_mask & opponent_c[c].card_mask) != 0u ||
                    (opponent_b[b].card_mask & opponent_c[c].card_mask) != 0u)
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

static void optimized_triple_walk(
    const pe_dsas_ranked_weighted_hand_t *hero, size_t count,
    const double *investment,
    const pe_dsas_ranked_weighted_hand_t *opponent_b,
    const pe_dsas_ranked_weighted_hand_t *opponent_c,
    double pot, pe_dsas_payoff_t *out)
{
    size_t h;
    for (h = 0u; h < count; ++h)
    {
        double compatible = 0.0;
        double wins = 0.0;
        double ties = 0.0;
        double gross = 0.0;
        size_t b;
        for (b = 0u; b < count; ++b)
        {
            size_t c;
            if ((hero[h].card_mask & opponent_b[b].card_mask) != 0u)
                continue;
            for (c = 0u; c < count; ++c)
            {
                double weight;
                int64_t best;
                unsigned winners = 0u;
                if ((hero[h].card_mask & opponent_c[c].card_mask) != 0u ||
                    (opponent_b[b].card_mask & opponent_c[c].card_mask) != 0u)
                    continue;
                weight = hero[h].weight * opponent_b[b].weight *
                         opponent_c[c].weight;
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
                gross += weight * pot / (double)winners;
            }
        }
        out[h].compatible_mass = compatible;
        out[h].outright_win_mass = wins;
        out[h].tie_mass = ties;
        out[h].gross_pot_share_mass = gross;
        out[h].net_payoff_mass = gross - investment[h] * compatible;
    }
}

static double seconds_between(clock_t start, clock_t finish)
{
    return (double)(finish - start) / (double)CLOCKS_PER_SEC;
}

static void sort_values(double *values, size_t count);

static double measure_triple_median(
    const pe_dsas_ranked_weighted_hand_t *hero, size_t count,
    const double *investment,
    const pe_dsas_ranked_weighted_hand_t *opponent_b,
    const pe_dsas_ranked_weighted_hand_t *opponent_c,
    double pot, pe_dsas_payoff_t *out)
{
    double samples[REPEATS];
    size_t repeats = 1u;
    size_t sample;
    do
    {
        clock_t start = clock();
        size_t repeat;
        for (repeat = 0u; repeat < repeats; ++repeat)
            optimized_triple_walk(hero, count, investment,
                                  opponent_b, opponent_c, pot, out);
        if (seconds_between(start, clock()) >= 0.02 || repeats >= 1024u)
            break;
        repeats *= 2u;
    } while (1);
    for (sample = 0u; sample < REPEATS; ++sample)
    {
        clock_t start = clock();
        size_t repeat;
        for (repeat = 0u; repeat < repeats; ++repeat)
            optimized_triple_walk(hero, count, investment,
                                  opponent_b, opponent_c, pot, out);
        samples[sample] = seconds_between(start, clock()) / (double)repeats;
    }
    sort_values(samples, REPEATS);
    return samples[REPEATS / 2u];
}

static void sort_values(double *values, size_t count)
{
    size_t i;
    for (i = 1u; i < count; ++i)
    {
        double value = values[i];
        size_t j = i;
        while (j > 0u && values[j - 1u] > value)
        {
            values[j] = values[j - 1u];
            --j;
        }
        values[j] = value;
    }
}

static double maximum_output_error(const pe_dsas_payoff_t *actual,
                                   const pe_dsas_payoff_t *expected,
                                   size_t count)
{
    double maximum = 0.0;
    size_t i;
    for (i = 0u; i < count; ++i)
    {
        const double actual_values[5] = {
            actual[i].compatible_mass, actual[i].outright_win_mass,
            actual[i].tie_mass, actual[i].gross_pot_share_mass,
            actual[i].net_payoff_mass};
        const double expected_values[5] = {
            expected[i].compatible_mass, expected[i].outright_win_mass,
            expected[i].tie_mass, expected[i].gross_pot_share_mass,
            expected[i].net_payoff_mass};
        size_t field;
        for (field = 0u; field < 5u; ++field)
        {
            double error = fabs(actual_values[field] - expected_values[field]);
            double scale = 1.0 + fabs(expected_values[field]);
            double normalized;
            if (field == 4u)
                scale = 1.0 + fabs(expected[i].gross_pot_share_mass) +
                        fabs(expected[i].gross_pot_share_mass -
                             expected[i].net_payoff_mass);
            normalized = error / scale;
            if (normalized > maximum)
                maximum = normalized;
        }
    }
    return maximum;
}

static const char *range_kind_name(unsigned range_kind)
{
    return range_kind == 0u ? "random_sparse" : "dense_overlap";
}

static int run_case(unsigned hand_size, size_t count, unsigned range_kind,
                    double *out_dsas_median)
{
    const double pot = 3.25;
    pe_dsas_ranked_weighted_hand_t *hero = NULL;
    pe_dsas_ranked_weighted_hand_t *opponent_b = NULL;
    pe_dsas_ranked_weighted_hand_t *opponent_c = NULL;
    pe_dsas_payoff_t *expected = NULL;
    pe_dsas_payoff_t *actual = NULL;
    double *investment = NULL;
    double triple_times[REPEATS];
    double dsas_times[REPEATS];
    pe_dsas_mass_config_t config;
    pe_dsas_mass_report_t report = {0};
    size_t i;
    double oracle_error_tolerance = range_kind == 1u
        ? DENSE_ORACLE_ERROR_TOLERANCE
        : RANDOM_ORACLE_ERROR_TOLERANCE;
    int status = 1;

    hero = (pe_dsas_ranked_weighted_hand_t *)malloc(count * sizeof(*hero));
    opponent_b = (pe_dsas_ranked_weighted_hand_t *)malloc(
        count * sizeof(*opponent_b));
    opponent_c = (pe_dsas_ranked_weighted_hand_t *)malloc(
        count * sizeof(*opponent_c));
    expected = (pe_dsas_payoff_t *)malloc(count * sizeof(*expected));
    actual = (pe_dsas_payoff_t *)malloc(count * sizeof(*actual));
    investment = (double *)malloc(count * sizeof(*investment));
    if (!hero || !opponent_b || !opponent_c || !expected || !actual ||
        !investment)
        goto cleanup;
    if (range_kind == 0u)
    {
        (void)fill_range(hero, count, hand_size,
                         UINT64_C(0xD5A5) + hand_size);
        (void)fill_range(opponent_b, count, hand_size,
                         UINT64_C(0xB00B) + hand_size * 3u);
        (void)fill_range(opponent_c, count, hand_size,
                         UINT64_C(0xC0FFEE) + hand_size * 5u);
    }
    else if (range_kind == 1u)
    {
        if (fill_dense_overlap_range(hero, count, hand_size) != 0 ||
            fill_dense_overlap_range(opponent_b, count, hand_size) != 0 ||
            fill_dense_overlap_range(opponent_c, count, hand_size) != 0)
            goto cleanup;
    }
    else
        goto cleanup;
    for (i = 0u; i < count; ++i)
        investment[i] = (double)((i * 11u + 7u) % 23u + 1u) / 8.0;

    config.private_cards_per_hand = (uint8_t)hand_size;
    config.unavailable_cards = 0u;
    config.max_subset_insertions = SIZE_MAX;
    config.max_hero_subset_queries = UINT64_MAX;
    direct_triple_oracle(hero, count, investment, opponent_b, opponent_c,
                         pot, expected);

    for (i = 0u; i < REPEATS; ++i)
        triple_times[i] = measure_triple_median(
            hero, count, investment, opponent_b, opponent_c, pot, actual);
    if (maximum_output_error(actual, expected, count) > oracle_error_tolerance)
    {
        fprintf(stderr, "triple walk disagrees with long-double oracle "
                        "PLO%u n=%zu\n", hand_size, count);
        goto cleanup;
    }
    for (i = 0u; i < REPEATS; ++i)
    {
        clock_t start = clock();
        if (pe_dsas_three_player_high_payoff(
                &config, hero, count, investment, opponent_b, count,
                opponent_c, count, pot, actual, &report) != 0)
        {
            fprintf(stderr, "DSAS refused PLO%u n=%zu\n", hand_size, count);
            goto cleanup;
        }
        dsas_times[i] = seconds_between(start, clock());
        if (maximum_output_error(actual, expected, count) > oracle_error_tolerance)
        {
            size_t row;
            fprintf(stderr, "oracle mismatch PLO%u n=%zu error=%.9g\n",
                    hand_size, count,
                    maximum_output_error(actual, expected, count));
            for (row = 0u; row < count; ++row)
            {
                const double actual_values[5] = {
                    actual[row].compatible_mass,
                    actual[row].outright_win_mass,
                    actual[row].tie_mass,
                    actual[row].gross_pot_share_mass,
                    actual[row].net_payoff_mass};
                const double expected_values[5] = {
                    expected[row].compatible_mass,
                    expected[row].outright_win_mass,
                    expected[row].tie_mass,
                    expected[row].gross_pot_share_mass,
                    expected[row].net_payoff_mass};
                size_t field;
                for (field = 0u; field < 5u; ++field)
                {
                    double scale = 1.0 + fabs(expected_values[field]);
                    if (field == 4u)
                        scale = 1.0 + fabs(expected[row].gross_pot_share_mass) +
                                fabs(expected[row].gross_pot_share_mass -
                                     expected[row].net_payoff_mass);
                    if (fabs(actual_values[field] - expected_values[field]) >
                        1e-12 * scale)
                        fprintf(stderr,
                                "  row=%zu field=%zu DSAS=%.17g triple=%.17g\n",
                                row, field, actual_values[field],
                                expected_values[field]);
                }
            }
            goto cleanup;
        }
    }
    sort_values(triple_times, REPEATS);
    sort_values(dsas_times, REPEATS);
    printf("measurement,%s,%s,%u,%zu,%.9f,%.9f,%.6g,%.3g,%zu,%llu,%llu,%llu,\n",
           RANK_GROUPING_ENABLED_TEXT,
           range_kind_name(range_kind), hand_size, count,
           triple_times[REPEATS / 2u],
           dsas_times[REPEATS / 2u],
           triple_times[REPEATS / 2u] / dsas_times[REPEATS / 2u],
           maximum_output_error(actual, expected, count),
           report.moment_table_bytes,
           (unsigned long long)report.subset_insertions,
           (unsigned long long)report.common_subset_moments,
           (unsigned long long)report.hero_subset_queries);
    if (out_dsas_median != NULL)
        *out_dsas_median = dsas_times[REPEATS / 2u];
    (void)fflush(stdout);
    status = 0;

cleanup:
    free(hero);
    free(opponent_b);
    free(opponent_c);
    free(expected);
    free(actual);
    free(investment);
    return status;
}

static double fit_log_log_exponent(const size_t *sizes, const double *times,
                                   size_t count)
{
    long double sum_x = 0.0L;
    long double sum_y = 0.0L;
    long double sum_xx = 0.0L;
    long double sum_xy = 0.0L;
    size_t i;
    for (i = 0u; i < count; ++i)
    {
        long double x = logl((long double)sizes[i]);
        long double y = logl((long double)times[i]);
        sum_x += x;
        sum_y += y;
        sum_xx += x * x;
        sum_xy += x * y;
    }
    if (count < 2u ||
        fabsl(count * sum_xx - sum_x * sum_x) <= LDBL_EPSILON)
        return NAN;
    return (double)((count * sum_xy - sum_x * sum_y) /
                    (count * sum_xx - sum_x * sum_x));
}

static int run_scaling_series(unsigned hand_size, unsigned range_kind)
{
    double medians[CASE_COUNT];
    size_t i;
    for (i = 0u; i < CASE_COUNT; ++i)
        if (run_case(hand_size, range_sizes[i], range_kind, &medians[i]) != 0)
            return 1;
    printf("fit,%s,%s,%u,0,,,,,,,,,%.6f\n",
           RANK_GROUPING_ENABLED_TEXT,
           range_kind_name(range_kind), hand_size,
           fit_log_log_exponent(range_sizes, medians, CASE_COUNT));
    (void)fflush(stdout);
    return 0;
}

int main(int argc, char **argv)
{
    unsigned hand_index;
    unsigned range_kind;
    puts("record_type,rank_grouping_enabled,range_kind,hand_size,range_size,"
         "triple_median_s,"
         "dsas_median_s,speedup,max_scale_normalized_error,"
         "peak_table_bytes,subset_insertions,common_subset_moments,"
         "hero_queries,dsas_loglog_exponent");
    if (argc == 3)
    {
        unsigned hand_size = (unsigned)strtoul(argv[1], NULL, 10);
        size_t count = (size_t)strtoull(argv[2], NULL, 10);
        if (hand_size < 4u || hand_size > 6u || count < 16u ||
            count > 4096u || (count & (count - 1u)) != 0u)
        {
            fprintf(stderr, "usage: %s [hand_size(4|5|6) range_size_power_of_two]\n",
                    argv[0]);
            return 2;
        }
        return run_case(hand_size, count, 0u, NULL);
    }
    if (argc != 1)
    {
        fprintf(stderr, "usage: %s [hand_size(4|5|6) range_size_power_of_two]\n",
                argv[0]);
        return 2;
    }
    for (hand_index = 0u; hand_index < HAND_SIZE_COUNT; ++hand_index)
        for (range_kind = 0u; range_kind < RANGE_KIND_COUNT; ++range_kind)
            if (run_scaling_series(hand_sizes[hand_index], range_kind) != 0)
                return 1;
    return 0;
}
