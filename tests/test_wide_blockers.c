/* Differential tests and opt-in benchmark for wide HU compatible reach. */
#include <poker_eval/solver/pe_blockers.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static uint64_t state = UINT64_C(0x9e3779b97f4a7c15);

static int state_dead(const void *public_state, mask_t *dead, void *user)
{
    (void)user;
    if (!public_state) return -1;
    *dead = *(const mask_t *)public_state;
    return 0;
}

static int check_vector_callback(void)
{
    mask_t masks0[3] = {31u, 992u, 31744u};
    mask_t masks1[3] = {992u, 1015808u, 31u};
    mask_t dead = 1u;
    double r0[3] = {0.5, 0.0, 0.75}, r1[3] = {0.25, 0.8, 0.15};
    double output[3], expected[3];
    pe_reach_vec_t reach[2] = {{r0, 3u}, {r1, 3u}};
    pe_value_vec_t out = {output, 3u};
    pe_blockers_hu_mass_t context = {{masks0, masks1}, 3u, 0u, state_dead, NULL};
    int failed = 0;
    if (pe_blockers_wide_workspace_bytes(3u, 5u, &context.max_workspace_bytes) != PE_SOLVER_OK)
        return 1;
    for (uint8_t player = 0u; player < 2u; ++player)
    {
        if (pe_blockers_hu_combo_mass(&dead, reach, player, &out, &context) != 0 ||
            pe_blockers_compatible_sum_pairwise(context.masks[player], 3u,
                context.masks[1u - player], reach[1u - player].v, 3u, dead, expected) != PE_SOLVER_OK)
            return 1;
        for (size_t i = 0u; i < 3u; ++i)
            if (fabs(output[i] - expected[i]) > 1e-12) failed = 1;
    }
    if (pe_blockers_hu_combo_mass(NULL, reach, 0u, &out, &context) == 0 ||
        pe_blockers_hu_combo_mass(&dead, reach, 2u, &out, &context) == 0)
        failed = 1;
    out.n = 2u;
    if (pe_blockers_hu_combo_mass(&dead, reach, 0u, &out, &context) == 0) failed = 1;
    return failed;
}
static uint64_t random_word(void)
{
    state ^= state >> 12;
    state ^= state << 25;
    state ^= state >> 27;
    return state * UINT64_C(2685821657736338717);
}

static mask_t hand(unsigned holes, mask_t excluded)
{
    mask_t result = 0;
    while (holes)
    {
        unsigned card = (unsigned)(random_word() % 52u);
        mask_t bit = (mask_t)1u << card;
        if ((excluded | result) & bit)
            continue;
        result |= bit;
        --holes;
    }
    return result;
}

static int check(unsigned holes, size_t n, size_t m, int bench)
{
    mask_t dead = 31u;
    mask_t *hero = calloc(n, sizeof(*hero)), *opp = calloc(m, sizeof(*opp));
    double *reach = calloc(m, sizeof(*reach)), *actual = calloc(n, sizeof(*actual));
    double *expected = calloc(n, sizeof(*expected));
    size_t i, bytes = 0, compatible = 0;
    pe_blockers_wide_stats_t stats = {0};
    double max_error = 0, wide_time, pair_time;
    clock_t start, middle, end;
    int failed = 0;
    if (!hero || !opp || !reach || !actual || !expected)
        return 1;
    for (i = 0; i < n; ++i)
        hero[i] = hand(holes, dead);
    for (i = 0; i < m; ++i)
    {
        opp[i] = hand(holes, dead);
        /* Action reach is deliberately skewed and includes zero mass. */
        reach[i] = i % 11u == 0 ? 0.0 : (double)(1u + random_word() % 100u) / 97.0;
        if (i % 101u == 0)
            reach[i] *= 100.0;
    }
    if (!bench && n >= 4 && m >= 4)
    {
        opp[0] = opp[1];
        reach[0] = 0.75;
        opp[2] = dead;
        /* Keep masks valid-width, including hands intersecting the board. */
        hero[0] = hand(holes - 1u, dead) | 1u;
        opp[2] = hand(holes - 1u, dead) | 2u;
    }
    if (pe_blockers_wide_workspace_bytes(m, holes, &bytes) != PE_SOLVER_OK)
        failed = 1;
    start = clock();
    if (pe_blockers_compatible_sum_wide(hero, n, opp, reach, m, dead, bytes,
                                        actual, &stats) != PE_SOLVER_OK)
        failed = 1;
    middle = clock();
    if (pe_blockers_compatible_sum_pairwise(hero, n, opp, reach, m, dead, expected) != PE_SOLVER_OK)
        failed = 1;
    end = clock();
    wide_time = (double)(middle - start) / CLOCKS_PER_SEC;
    pair_time = (double)(end - middle) / CLOCKS_PER_SEC;
    for (i = 0; i < n; ++i)
    {
        if (!isfinite(actual[i]) || !isfinite(expected[i])) failed = 1;
        double error = fabs(actual[i] - expected[i]);
        if (error > max_error) max_error = error;
        if (error > 1e-8 * (1.0 + fabs(expected[i]))) failed = 1;
        if (bench)
        {
            size_t j;
            for (j = 0; j < m; ++j)
                if (!(hero[i] & opp[j]) && !(opp[j] & dead) && !(hero[i] & dead))
                    ++compatible;
        }
    }
#ifdef _WIN32
    const char *clock_kind = "elapsed";
#else
    const char *clock_kind = "process_cpu";
#endif
    if (bench)
        printf("{\"clock_kind\":\"%s\",\"holes\":%u,\"hero\":%zu,\"opp\":%zu,\"workspace_bytes\":%zu,"
               "\"wide_clock_s\":%.6f,\"pairwise_clock_s\":%.6f,\"compatible_pairs\":%zu,"
               "\"build_cpu_s\":%.6f,\"query_cpu_s\":%.6f,"
               "\"fallback_rows\":%zu,\"max_abs_error\":%.12g,\"pass\":%s}\n",
               clock_kind, holes, n, m, bytes, wide_time, pair_time, compatible,
               stats.build_cpu_seconds, stats.query_cpu_seconds, stats.pairwise_rows,
               max_error, failed ? "false" : "true");
    free(hero); free(opp); free(reach); free(actual); free(expected);
    return failed;
}

int main(int argc, char **argv)
{
    unsigned holes;
    int failed = check_vector_callback();
    if (argc == 4 && strcmp(argv[1], "--bench") == 0)
    {
        unsigned width = (unsigned)strtoul(argv[2], NULL, 10);
        size_t count = (size_t)strtoull(argv[3], NULL, 10);
        if (width < 4 || width > 6 || !count || count > 40000)
            return 2;
        return check(width, count, count, 1);
    }
    for (holes = 4; holes <= 6; ++holes)
        failed |= check(holes, 127, 173, 0);
    {
        /* Two action reaches partition the same opponent reach. The sum of
           compatible action masses must equal the parent compatible mass. */
        mask_t hero[3] = {31u, 992u, 31744u};
        mask_t opp[3] = {31u, 992u, 1015808u};
        double parent[3] = {0.25, 0.5, 0.75};
        double action_a[3] = {0.05, 0.2, 0.6};
        double action_b[3] = {0.2, 0.3, 0.15};
        double p[3], a[3], b[3];
        size_t bytes = 0, i;
        if (pe_blockers_wide_workspace_bytes(3, 5, &bytes) != PE_SOLVER_OK ||
            pe_blockers_compatible_sum_wide(hero, 3, opp, parent, 3, 0, bytes, p, NULL) != PE_SOLVER_OK ||
            pe_blockers_compatible_sum_wide(hero, 3, opp, action_a, 3, 0, bytes, a, NULL) != PE_SOLVER_OK ||
            pe_blockers_compatible_sum_wide(hero, 3, opp, action_b, 3, 0, bytes, b, NULL) != PE_SOLVER_OK)
            failed = 1;
        else
            for (i = 0; i < 3; ++i)
                if (!isfinite(p[i]) || !isfinite(a[i]) || !isfinite(b[i]) ||
                    fabs(p[i] - a[i] - b[i]) > 1e-12)
                    failed = 1;
    }
    {
        mask_t hero = 15u, opp[2] = {15u, 240u};
        double reach[2] = {1.0, 1e-14}, out = 0;
        size_t bytes = 0;
        pe_blockers_wide_stats_t stats;
        if (pe_blockers_wide_workspace_bytes(2, 4, &bytes) != PE_SOLVER_OK ||
            pe_blockers_compatible_sum_wide(&hero, 1, opp, reach, 2, 0, bytes,
                                            &out, &stats) != PE_SOLVER_OK ||
            out != reach[1] || stats.pairwise_rows != 1)
            failed = 1;
        if (pe_blockers_compatible_sum_wide(&hero, 1, opp, reach, 2, 0, bytes - 1,
                                             &out, NULL) != PE_SOLVER_ERR_BUDGET_EXCEEDED)
            failed = 1;
        {
            double large[2] = {1e308, 1e308};
            if (pe_blockers_compatible_sum_wide(&hero, 1, opp, large, 2, 0, bytes,
                                                &out, &stats) != PE_SOLVER_OK || out != 1e308)
                failed = 1;
        }
        reach[1] = -1;
        if (pe_blockers_compatible_sum_wide(&hero, 1, opp, reach, 2, 0, bytes,
                                            &out, NULL) != PE_SOLVER_ERR_INVALID_CONFIG)
            failed = 1;
        reach[1] = NAN;
        if (pe_blockers_compatible_sum_wide(&hero, 1, opp, reach, 2, 0, bytes,
                                            &out, NULL) != PE_SOLVER_ERR_INVALID_CONFIG)
            failed = 1;
        if (pe_blockers_wide_workspace_bytes((size_t)-1, 6, &bytes) != PE_SOLVER_ERR_BUDGET_EXCEEDED)
            failed = 1;
    }
    if (failed) fprintf(stderr, "wide compatible mass mismatch\n");
    return failed;
}
