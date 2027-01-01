/*
 * pe-plo4-mass-bench - blocker-aware compatible-mass probe (issue #633)
 *
 * Compares the existing pe_showdown_vector_mass() sweep with the cached
 * subset-key PLO4 mass index on fixed PLO4 river ranges.  It measures the
 * query path, index construction, scratch memory and phase times, and checks
 * the index output against the existing sweep with the documented mass bound.
 * The tool writes one JSON document on stdout (schema
 * pe-plo4-blocker-mass-bench/v1).  Timings are evidence, not CI thresholds.
 */

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/deck/deck_std.h>
#include <poker_eval/games/eval_omaha.h>
#include <poker_eval/solver/pe_plo4_mass_index.h>
#include <poker_eval/solver/pe_showdown.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if defined(_WIN32)
#include <windows.h>
#else
#include <time.h>
#endif

#define BENCH_BOARD_CARDS 5u
#define BENCH_MASS_TOL 1e-9

typedef struct
{
    mask_t *masks;
    int64_t *strength;
    size_t count;
} range_t;

static uint64_t g_rng = 20261108ULL;

static uint64_t rng_next(void)
{
    g_rng = g_rng * 6364136223846793005ULL + 1442695040888963407ULL;
    return g_rng;
}

static double now_seconds(void)
{
#if defined(_WIN32)
    LARGE_INTEGER frequency;
    LARGE_INTEGER counter;

    if (!QueryPerformanceFrequency(&frequency) || frequency.QuadPart <= 0)
        return 0.0;
    QueryPerformanceCounter(&counter);
    return (double)counter.QuadPart / (double)frequency.QuadPart;
#elif defined(CLOCK_MONOTONIC)
    struct timespec ts;

    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0)
        return 0.0;
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
#else
    return (double)clock() / (double)CLOCKS_PER_SEC;
#endif
}

static int card_from_text(const char *text)
{
    static const char *ranks = "23456789TJQKA";
    static const char *suits = "cdhs";
    const char *rank_pos = strchr(ranks, text[0]);
    const char *suit_pos = strchr(suits, text[1]);

    if (rank_pos == NULL || suit_pos == NULL)
        return -1;
    return MODERN_MAKE_CARD((int)(rank_pos - ranks), (int)(suit_pos - suits));
}

static mask_t parse_board(const char *text)
{
    mask_t board = MASK_EMPTY;
    size_t i;

    if (text == NULL || strlen(text) != 10u)
        return MASK_EMPTY;
    for (i = 0u; i < BENCH_BOARD_CARDS; ++i)
    {
        int card = card_from_text(text + i * 2u);
        if (card < 0 || mask_is_set(board, card))
            return MASK_EMPTY;
        board = mask_set(board, card);
    }
    return board;
}

static StdDeck_CardMask to_std_mask(mask_t cards)
{
    StdDeck_CardMask result;
    int card;

    StdDeck_CardMask_RESET(result);
    for (card = 0; card < MODERN_DECK_SIZE; ++card)
        if (mask_is_set(cards, card))
            StdDeck_CardMask_SET(result, card);
    return result;
}

static int64_t omaha_strength(mask_t hole, mask_t board)
{
    HandVal value = HandVal_NOTHING;

    if (StdDeck_OmahaHi_EVAL(to_std_mask(hole), to_std_mask(board), &value) != 0)
        return 0;
    return (int64_t)value;
}

static int build_all_ranges(mask_t board, mask_t **out_masks,
                            int64_t **out_strength, size_t *out_count)
{
    int live[MODERN_DECK_SIZE];
    size_t live_count = 0u;
    size_t count = 0u;
    int card;
    mask_t *masks;
    int64_t *strength;
    size_t a;
    size_t b;
    size_t c;
    size_t d;

    for (card = 0; card < MODERN_DECK_SIZE; ++card)
        if (!mask_is_set(board, card))
            live[live_count++] = card;
    for (a = 0u; a < live_count; ++a)
        for (b = a + 1u; b < live_count; ++b)
            for (c = b + 1u; c < live_count; ++c)
                for (d = c + 1u; d < live_count; ++d)
                    ++count;
    masks = (mask_t *)calloc(count, sizeof(*masks));
    strength = (int64_t *)calloc(count, sizeof(*strength));
    if (masks == NULL || strength == NULL)
    {
        free(masks);
        free(strength);
        return -1;
    }
    count = 0u;
    for (a = 0u; a < live_count; ++a)
        for (b = a + 1u; b < live_count; ++b)
            for (c = b + 1u; c < live_count; ++c)
                for (d = c + 1u; d < live_count; ++d)
                {
                    mask_t hand = MASK_EMPTY;
                    hand = mask_set(hand, live[a]);
                    hand = mask_set(hand, live[b]);
                    hand = mask_set(hand, live[c]);
                    hand = mask_set(hand, live[d]);
                    masks[count] = hand;
                    strength[count] = omaha_strength(hand, board);
                    ++count;
                }
    *out_masks = masks;
    *out_strength = strength;
    *out_count = count;
    return 0;
}

static void shuffle_indices(size_t *order, size_t count, uint64_t seed)
{
    size_t i;

    for (i = 0u; i < count; ++i)
        order[i] = i;
    g_rng = seed;
    for (i = count; i > 1u; --i)
    {
        size_t pick = (size_t)(rng_next() % (uint64_t)i);
        size_t tmp = order[i - 1u];
        order[i - 1u] = order[pick];
        order[pick] = tmp;
    }
}

static int make_range(const mask_t *all_masks, const int64_t *all_strength,
                      size_t total, size_t width, uint64_t seed, range_t *out)
{
    size_t *order;
    size_t i;

    out->masks = (mask_t *)calloc(width, sizeof(*out->masks));
    out->strength = (int64_t *)calloc(width, sizeof(*out->strength));
    out->count = width;
    order = (size_t *)calloc(total, sizeof(*order));
    if (out->masks == NULL || out->strength == NULL || order == NULL)
    {
        free(out->masks);
        free(out->strength);
        free(order);
        return -1;
    }
    shuffle_indices(order, total, seed);
    for (i = 0u; i < width; ++i)
    {
        out->masks[i] = all_masks[order[i]];
        out->strength[i] = all_strength[order[i]];
    }
    free(order);
    return 0;
}

static void free_range(range_t *range)
{
    free(range->masks);
    free(range->strength);
    memset(range, 0, sizeof(*range));
}

static void fill_reach(double *reach, size_t width, int sparse, uint64_t seed)
{
    size_t i;

    for (i = 0u; i < width; ++i)
    {
        if (sparse && (i % 8u) != (size_t)(seed % 8u))
            reach[i] = 0.0;
        else
            reach[i] = 0.1 + 0.7 *
                                  (double)((i * 37u + seed * 13u) % 17u) /
                                  17.0;
    }
}

static void sort_doubles(double *values, size_t count)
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

static double median_copy(const double *values, size_t count)
{
    double sorted[32];
    size_t copy = count > 32u ? 32u : count;
    size_t i;

    for (i = 0u; i < copy; ++i)
        sorted[i] = values[i];
    sort_doubles(sorted, copy);
    if (copy == 0u)
        return 0.0;
    if ((copy & 1u) != 0u)
        return sorted[copy / 2u];
    return 0.5 * (sorted[copy / 2u - 1u] + sorted[copy / 2u]);
}

static int run_baseline(const range_t *hero, const range_t *opponent,
                        const double *opponent_reach, mask_t board,
                        double *values, double *mass, double *seconds,
                        size_t repeats, pe_showdown_path_t *out_path)
{
    pe_value_vec_t values_vec = pe_vec_wrap(values, hero->count);
    size_t i;

    for (i = 0u; i < repeats; ++i)
    {
        double start = now_seconds();
        pe_solver_status_t status = pe_showdown_vector_mass(
            hero->masks, hero->strength, hero->count, opponent->masks,
            opponent->strength, opponent_reach, opponent->count, board, 1.0,
            &values_vec, mass, out_path);
        seconds[i] = now_seconds() - start;
        if (status != PE_SOLVER_OK)
            return -1;
    }
    return 0;
}

static int index_case(const range_t *player0, const range_t *player1,
                      const double *reach1, mask_t board,
                      const double *reference_mass, size_t width,
                      size_t repeats, double *out_index_seconds,
                      double *out_reset_seconds,
                      double *out_accumulate_seconds,
                      double *out_query_seconds,
                      double *out_normalization_seconds,
                      double *out_build_seconds, double *out_max_abs_error,
                      double *out_abs_budget, int *out_zero_support,
                      int *out_stale_guard, int *out_finite,
                      pe_plo4_mass_index_metrics_t *out_metrics,
                      size_t *out_resident_bytes, size_t *out_index_bytes,
                      size_t *out_scratch_bytes)
{
    pe_plo4_mass_index_t *index = NULL;
    double *mass = (double *)calloc(width, sizeof(*mass));
    double *zero_reach = (double *)calloc(width, sizeof(*zero_reach));
    double *normalized = (double *)calloc(width, sizeof(*normalized));
    double *seconds = (double *)calloc(repeats, sizeof(*seconds));
    double *build_seconds = (double *)calloc(repeats, sizeof(*build_seconds));
    double *reset_seconds = (double *)calloc(repeats, sizeof(*reset_seconds));
    double *accumulate_seconds = (double *)calloc(repeats, sizeof(*accumulate_seconds));
    double *query_seconds = (double *)calloc(repeats, sizeof(*query_seconds));
    double *norm_seconds = (double *)calloc(repeats, sizeof(*norm_seconds));
    double max_abs = 0.0;
    double total_reach = 0.0;
    double abs_budget;
    size_t i;
    int ok = -1;

    if (mass == NULL || zero_reach == NULL || normalized == NULL ||
        seconds == NULL || build_seconds == NULL || reset_seconds == NULL ||
        accumulate_seconds == NULL || query_seconds == NULL ||
        norm_seconds == NULL)
        goto done;
    for (i = 0u; i < width; ++i)
        total_reach += reach1[i];
    abs_budget = BENCH_MASS_TOL * (1.0 + total_reach);
    *out_abs_budget = abs_budget;
    *out_zero_support = 1;
    *out_stale_guard = 1;
    *out_finite = 1;

    for (i = 0u; i < repeats; ++i)
    {
        double start = now_seconds();
        pe_solver_status_t status = pe_plo4_mass_index_create(
            &index, player0->masks, player1->masks, width, board);
        build_seconds[i] = now_seconds() - start;
        if (status != PE_SOLVER_OK || index == NULL)
            goto done;
        pe_plo4_mass_index_destroy(index);
        index = NULL;
    }
    if (pe_plo4_mass_index_create(&index, player0->masks, player1->masks,
                                  width, board) != PE_SOLVER_OK)
        goto done;
    pe_plo4_mass_index_get_metrics(index, out_metrics);
    *out_resident_bytes = out_metrics->resident_bytes;
    *out_index_bytes = out_metrics->index_bytes;
    *out_scratch_bytes = out_metrics->scratch_bytes;

    for (i = 0u; i < repeats; ++i)
    {
        pe_plo4_mass_index_metrics_t metrics;
        double start = now_seconds();
        pe_solver_status_t status = pe_plo4_mass_index_query(
            index, 0u, reach1, mass, &metrics);
        double start_norm;
        double sum = 0.0;
        double inv;

        seconds[i] = now_seconds() - start;
        if (status != PE_SOLVER_OK)
            goto done;
        reset_seconds[i] = metrics.last_reset_seconds;
        accumulate_seconds[i] = metrics.last_accumulate_seconds;
        query_seconds[i] = metrics.last_query_seconds;
        start_norm = now_seconds();
        for (size_t combo = 0u; combo < width; ++combo)
            sum += mass[combo];
        inv = sum > 0.0 ? 1.0 / sum : 0.0;
        for (size_t combo = 0u; combo < width; ++combo)
            normalized[combo] = mass[combo] * inv;
        norm_seconds[i] = now_seconds() - start_norm;
        for (size_t combo = 0u; combo < width; ++combo)
        {
            double error = fabs(mass[combo] - reference_mass[combo]);

            if (!isfinite(mass[combo]))
                *out_finite = 0;
            if (error > max_abs)
                max_abs = error;
        }
    }
    *out_max_abs_error = max_abs;
    if (pe_plo4_mass_index_query(index, 0u, zero_reach, mass, NULL) !=
        PE_SOLVER_OK)
        goto done;
    for (i = 0u; i < width; ++i)
        if (mass[i] < 0.0 || mass[i] > 0.0)
        {
            *out_zero_support = 0;
            break;
        }
    if (pe_plo4_mass_index_query(index, 1u, zero_reach, mass, NULL) !=
        PE_SOLVER_OK)
        goto done;
    for (i = 0u; i < width; ++i)
        if (mass[i] < 0.0 || mass[i] > 0.0)
        {
            *out_zero_support = 0;
            break;
        }
    if (pe_plo4_mass_index_query(index, 0u, reach1, mass, NULL) !=
        PE_SOLVER_OK)
        goto done;
    for (i = 0u; i < width; ++i)
        if (!isfinite(mass[i]) ||
            fabs(mass[i] - reference_mass[i]) > abs_budget)
        {
            *out_stale_guard = 0;
            break;
        }
    pe_plo4_mass_index_get_metrics(index, out_metrics);
    *out_index_seconds = median_copy(seconds, repeats);
    *out_reset_seconds = median_copy(reset_seconds, repeats);
    *out_accumulate_seconds = median_copy(accumulate_seconds, repeats);
    *out_query_seconds = median_copy(query_seconds, repeats);
    *out_normalization_seconds = median_copy(norm_seconds, repeats);
    *out_build_seconds = median_copy(build_seconds, repeats);
    ok = 0;
done:
    pe_plo4_mass_index_destroy(index);
    free(mass);
    free(zero_reach);
    free(normalized);
    free(seconds);
    free(build_seconds);
    free(reset_seconds);
    free(accumulate_seconds);
    free(query_seconds);
    free(norm_seconds);
    return ok;
}

static void emit_case(int first, const char *kind, size_t width,
                      size_t repeats, double base_seconds,
                      double index_seconds, double build_seconds,
                      double reset_seconds, double accumulate_seconds,
                      double query_seconds, double norm_seconds,
                      double max_abs_error, double abs_budget,
                      int zero_support, int stale_guard, int finite,
                      const pe_plo4_mass_index_metrics_t *metrics,
                      size_t resident_bytes, size_t index_bytes,
                      size_t scratch_bytes)
{
    double speedup = index_seconds > 0.0 ? base_seconds / index_seconds : 0.0;

    printf("%s{\"kind\":\"%s\",\"width\":%zu,\"repetitions\":%zu,"
           "\"baseline_seconds\":%.17g,\"index_seconds\":%.17g,"
           "\"speedup\":%.17g,\"index_build_seconds\":%.17g,"
           "\"phase_seconds\":{\"reset\":%.17g,\"accumulate\":%.17g,"
           "\"query\":%.17g,\"sum\":%.17g},"
           "\"normalization_seconds\":%.17g,"
           "\"memory\":{\"resident_bytes\":%zu,\"index_bytes\":%zu,"
           "\"scratch_bytes\":%zu,\"peak_touched_slots\":%zu,"
           "\"last_touched_slots\":%zu},"
           "\"correctness\":{\"max_abs_error\":%.17g,"
           "\"abs_budget\":%.17g,\"within_budget\":%s,"
           "\"zero_support\":%s,\"stale_reach_guard\":%s,\"finite\":%s},"
           "\"counters\":{\"queries\":%llu,\"opponent_contributions\":%llu,"
           "\"opponent_subset_adds\":%llu,\"hero_queries\":%llu,"
           "\"hero_subset_lookups\":%llu,\"zero_mass_heroes\":%llu,"
           "\"pairwise_fallback_heroes\":%llu,"
           "\"reset_slots_total\":%llu}}",
           first ? "" : ",", kind, width, repeats, base_seconds,
           index_seconds, speedup, build_seconds, reset_seconds,
           accumulate_seconds, query_seconds,
           reset_seconds + accumulate_seconds + query_seconds, norm_seconds,
           resident_bytes, index_bytes, scratch_bytes,
           metrics->peak_touched_slots, metrics->last_touched_slots,
           max_abs_error, abs_budget,
           max_abs_error <= abs_budget ? "true" : "false",
           zero_support ? "true" : "false",
           stale_guard ? "true" : "false", finite ? "true" : "false",
           (unsigned long long)metrics->queries,
           (unsigned long long)metrics->opponent_contributions,
           (unsigned long long)metrics->opponent_subset_adds,
           (unsigned long long)metrics->hero_queries,
           (unsigned long long)metrics->hero_subset_lookups,
           (unsigned long long)metrics->zero_mass_heroes,
           (unsigned long long)metrics->pairwise_fallback_heroes,
           (unsigned long long)metrics->reset_slots_total);
}

int main(int argc, char **argv)
{
    const char *board_text = "Ks9h6d3c2h";
    size_t widths[16];
    size_t width_count = 3u;
    size_t repetitions = 3u;
    int include_full = 0;
    int arg;
    mask_t board;
    mask_t *all_masks = NULL;
    int64_t *all_strength = NULL;
    size_t total = 0u;
    size_t case_index = 0u;

    widths[0] = 1024u;
    widths[1] = 4096u;
    widths[2] = 19000u;
    for (arg = 1; arg < argc; ++arg)
    {
        if (strcmp(argv[arg], "--repetitions") == 0 && arg + 1 < argc)
        {
            repetitions = (size_t)strtoull(argv[++arg], NULL, 10);
            if (repetitions == 0u || repetitions > 32u)
                repetitions = 3u;
        }
        else if (strcmp(argv[arg], "--include-full-range") == 0)
            include_full = 1;
        else if (strcmp(argv[arg], "--board") == 0 && arg + 1 < argc)
            board_text = argv[++arg];
        else if (strcmp(argv[arg], "--break-even") == 0)
        {
            widths[0] = 32u;
            widths[1] = 64u;
            widths[2] = 128u;
            widths[3] = 256u;
            widths[4] = 512u;
            widths[5] = 1024u;
            width_count = 6u;
        }
        else
        {
            fprintf(stderr, "pe-plo4-mass-bench: unknown argument %s\n",
                    argv[arg]);
            return 2;
        }
    }
    board = parse_board(board_text);
    if (board == MASK_EMPTY)
    {
        fprintf(stderr, "pe-plo4-mass-bench: invalid board\n");
        return 2;
    }
    if (build_all_ranges(board, &all_masks, &all_strength, &total) != 0)
    {
        fprintf(stderr, "pe-plo4-mass-bench: range construction failed\n");
        return 1;
    }
    printf("{\"schema\":\"pe-plo4-blocker-mass-bench/v1\",\"issue\":633,"
           "\"board\":\"%s\",\"total_combos\":%zu,\"cases\":[",
           board_text, total);
    for (size_t case_width = 0u; case_width < width_count; ++case_width)
    {
        size_t width = widths[case_width];

        if (width == 0u || width > total)
            continue;
        for (int kind_index = 0; kind_index < 2; ++kind_index)
        {
            const char *kind = kind_index == 0 ? "dense" : "sparse";
            int sparse = kind_index == 1;
            range_t hero;
            range_t opponent;
            double *reach1 = (double *)calloc(width, sizeof(*reach1));
            double *values = (double *)calloc(width, sizeof(*values));
            double *reference_mass = (double *)calloc(width, sizeof(*reference_mass));
            double *base_seconds = (double *)calloc(repetitions, sizeof(*base_seconds));
            pe_showdown_path_t path = PE_SHOWDOWN_PATH_NONE;
            pe_plo4_mass_index_metrics_t metrics;
            size_t resident_bytes = 0u;
            size_t index_bytes = 0u;
            size_t scratch_bytes = 0u;
            double max_abs_error = 0.0;
            double abs_budget = 0.0;
            double base_median;
            double index_seconds = 0.0;
            double reset_seconds = 0.0;
            double accumulate_seconds = 0.0;
            double query_seconds = 0.0;
            double norm_seconds = 0.0;
            double build_seconds = 0.0;
            int zero_support = 0;
            int stale_guard = 0;
            int finite = 0;
            uint64_t base_seed = 11u + (uint64_t)case_width * 37u +
                                 (uint64_t)kind_index;
            uint64_t opp_seed = 23u + (uint64_t)case_width * 53u +
                                (uint64_t)kind_index;

            if (reach1 == NULL || values == NULL || reference_mass == NULL ||
                base_seconds == NULL ||
                make_range(all_masks, all_strength, total, width, base_seed,
                           &hero) != 0 ||
                make_range(all_masks, all_strength, total, width, opp_seed,
                           &opponent) != 0)
            {
                fprintf(stderr, "pe-plo4-mass-bench: allocation failed\n");
                return 1;
            }
            fill_reach(reach1, width, sparse, 11u);
            if (run_baseline(&hero, &opponent, reach1, board, values,
                             reference_mass, base_seconds, repetitions,
                             &path) != 0)
            {
                fprintf(stderr, "pe-plo4-mass-bench: baseline failed\n");
                return 1;
            }
            base_median = median_copy(base_seconds, repetitions);
            if (index_case(&hero, &opponent, reach1, board, reference_mass,
                           width, repetitions, &index_seconds, &reset_seconds,
                           &accumulate_seconds, &query_seconds, &norm_seconds,
                           &build_seconds, &max_abs_error, &abs_budget,
                           &zero_support, &stale_guard, &finite, &metrics,
                           &resident_bytes, &index_bytes,
                           &scratch_bytes) != 0)
            {
                fprintf(stderr, "pe-plo4-mass-bench: index case failed\n");
                return 1;
            }
            emit_case(case_index == 0u, kind, width, repetitions,
                      base_median, index_seconds, build_seconds,
                      reset_seconds, accumulate_seconds, query_seconds,
                      norm_seconds, max_abs_error, abs_budget, zero_support,
                      stale_guard, finite, &metrics, resident_bytes,
                      index_bytes, scratch_bytes);
            ++case_index;
            free(reach1);
            free(values);
            free(reference_mass);
            free(base_seconds);
            free_range(&hero);
            free_range(&opponent);
        }
    }
    printf("]");
    if (include_full)
    {
        size_t width = total;
        range_t hero;
        range_t opponent;
        double *reach1 = (double *)calloc(width, sizeof(*reach1));
        double *values = (double *)calloc(width, sizeof(*values));
        double *reference_mass = (double *)calloc(width, sizeof(*reference_mass));
        double *base_seconds = (double *)calloc(1u, sizeof(*base_seconds));
        pe_showdown_path_t path = PE_SHOWDOWN_PATH_NONE;
        pe_plo4_mass_index_metrics_t metrics;
        size_t resident_bytes = 0u;
        size_t index_bytes = 0u;
        size_t scratch_bytes = 0u;
        double max_abs_error = 0.0;
        double abs_budget = 0.0;
        double index_seconds = 0.0;
        double reset_seconds = 0.0;
        double accumulate_seconds = 0.0;
        double query_seconds = 0.0;
        double norm_seconds = 0.0;
        double build_seconds = 0.0;
        int zero_support = 0;
        int stale_guard = 0;
        int finite = 0;

        if (reach1 == NULL || values == NULL || reference_mass == NULL ||
            base_seconds == NULL ||
            make_range(all_masks, all_strength, total, width, 11u, &hero) != 0 ||
            make_range(all_masks, all_strength, total, width, 23u, &opponent) != 0)
        {
            fprintf(stderr, "pe-plo4-mass-bench: full-range allocation failed\n");
            return 1;
        }
        fill_reach(reach1, width, 0, 11u);
        if (run_baseline(&hero, &opponent, reach1, board, values,
                         reference_mass, base_seconds, 1u, &path) != 0 ||
            index_case(&hero, &opponent, reach1, board, reference_mass, width,
                       1u, &index_seconds, &reset_seconds,
                       &accumulate_seconds, &query_seconds, &norm_seconds,
                       &build_seconds, &max_abs_error, &abs_budget,
                       &zero_support, &stale_guard, &finite, &metrics,
                       &resident_bytes, &index_bytes, &scratch_bytes) != 0)
        {
            fprintf(stderr, "pe-plo4-mass-bench: full-range case failed\n");
            return 1;
        }
        printf(",\"full_range\":{\"kind\":\"dense_full_range\",\"width\":%zu,"
               "\"repetitions\":1,\"label\":\"timing_only\","
               "\"baseline_seconds\":%.17g,\"index_seconds\":%.17g,"
               "\"speedup\":%.17g,\"index_build_seconds\":%.17g,"
               "\"phase_seconds\":{\"reset\":%.17g,\"accumulate\":%.17g,"
               "\"query\":%.17g},\"normalization_seconds\":%.17g,"
               "\"memory\":{\"resident_bytes\":%zu,\"index_bytes\":%zu,"
               "\"scratch_bytes\":%zu,\"peak_touched_slots\":%zu},"
               "\"correctness\":{\"max_abs_error\":%.17g,"
               "\"abs_budget\":%.17g,\"within_budget\":%s,"
               "\"zero_support\":%s,\"stale_reach_guard\":%s,"
               "\"finite\":%s},\"counters\":{\"queries\":%llu,"
               "\"opponent_subset_adds\":%llu,\"hero_subset_lookups\":%llu}}",
               width, base_seconds[0], index_seconds,
               index_seconds > 0.0 ? base_seconds[0] / index_seconds : 0.0,
               build_seconds, reset_seconds, accumulate_seconds,
               query_seconds, norm_seconds, resident_bytes, index_bytes,
               scratch_bytes, metrics.peak_touched_slots, max_abs_error,
               abs_budget, max_abs_error <= abs_budget ? "true" : "false",
               zero_support ? "true" : "false",
               stale_guard ? "true" : "false", finite ? "true" : "false",
               (unsigned long long)metrics.queries,
               (unsigned long long)metrics.opponent_subset_adds,
               (unsigned long long)metrics.hero_subset_lookups);
        free(reach1);
        free(values);
        free(reference_mass);
        free(base_seconds);
        free_range(&hero);
        free_range(&opponent);
    }
    printf("}\n");
    free(all_masks);
    free(all_strength);
    return 0;
}
