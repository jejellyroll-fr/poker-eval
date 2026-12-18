/*
 * test_plo4_mass_index.c - cached blocker-aware compatible-mass differential
 * tests for issue #633.
 */

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/solver/pe_plo4_mass_index.h>
#include <poker_eval/solver/pe_showdown.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MASS_TOL 1e-9
#define MAX_WIDTH 1024u
#define TOTAL_COMBOS 178365u

static int g_failures;
static int g_checks;

#define CHECK(cond, ...)                                                     \
    do                                                                       \
    {                                                                        \
        ++g_checks;                                                          \
        if (!(cond))                                                         \
        {                                                                    \
            fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__);           \
            fprintf(stderr, __VA_ARGS__);                                    \
            fputc('\n', stderr);                                             \
            ++g_failures;                                                    \
        }                                                                    \
    } while (0)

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

static mask_t mask_from_text(const char *text)
{
    mask_t mask = MASK_EMPTY;
    size_t i;

    for (i = 0u; text[2u * i] != '\0'; ++i)
        mask = mask_set(mask, card_from_text(text + 2u * i));
    return mask;
}

static int build_population(mask_t board, mask_t *masks, size_t *out_count)
{
    int live[MODERN_DECK_SIZE];
    size_t live_count = 0u;
    size_t count = 0u;
    int card;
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
                {
                    mask_t hand = MASK_EMPTY;
                    hand = mask_set(hand, live[a]);
                    hand = mask_set(hand, live[b]);
                    hand = mask_set(hand, live[c]);
                    hand = mask_set(hand, live[d]);
                    if (count < TOTAL_COMBOS)
                        masks[count] = hand;
                    ++count;
                }
    *out_count = count;
    return count == TOTAL_COMBOS ? 0 : -1;
}

static void make_range(const mask_t *population, size_t population_count,
                       size_t width, uint64_t seed, mask_t *masks,
                       int64_t *strength)
{
    /* 7919 is coprime with 178365, so this is a unique deterministic sample. */
    size_t offset = (size_t)(seed % (uint64_t)population_count);
    size_t i;

    for (i = 0u; i < width; ++i)
    {
        size_t pick = (offset + i * 7919u) % population_count;
        masks[i] = population[pick];
        strength[i] = (int64_t)masks[i];
    }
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

static double pairwise_mass(const mask_t *hero_masks, size_t width,
                            const mask_t *opp_masks, const double *opp_reach,
                            mask_t dead, size_t hero_index)
{
    double mass = 0.0;
    size_t opp;

    if ((hero_masks[hero_index] & dead) != 0u)
        return 0.0;
    for (opp = 0u; opp < width; ++opp)
        if ((opp_masks[opp] & dead) == 0u &&
            (opp_masks[opp] & hero_masks[hero_index]) == 0u)
            mass += opp_reach[opp];
    return mass;
}

static void compare_to_baseline(const char *label, const mask_t *hero_masks,
                                const mask_t *opp_masks, size_t width,
                                mask_t dead, const double *reach,
                                double *max_abs, double *abs_budget)
{
    pe_plo4_mass_index_t *index = NULL;
    double *values = (double *)calloc(width, sizeof(*values));
    double *baseline_mass = (double *)calloc(width, sizeof(*baseline_mass));
    double *index_mass = (double *)calloc(width, sizeof(*index_mass));
    int64_t *hero_strength = (int64_t *)calloc(width, sizeof(*hero_strength));
    int64_t *opp_strength = (int64_t *)calloc(width, sizeof(*opp_strength));
    pe_value_vec_t values_vec = pe_vec_wrap(values, width);
    pe_showdown_path_t path = PE_SHOWDOWN_PATH_NONE;
    double total_reach = 0.0;
    size_t i;

    for (i = 0u; i < width; ++i)
    {
        hero_strength[i] = (int64_t)hero_masks[i];
        opp_strength[i] = (int64_t)opp_masks[i];
        total_reach += reach[i];
    }
    *abs_budget = MASS_TOL * (1.0 + total_reach);
    CHECK(pe_showdown_vector_mass(hero_masks, hero_strength, width, opp_masks,
                                  opp_strength, reach, width, dead, 1.0,
                                  &values_vec, baseline_mass, &path) ==
              PE_SOLVER_OK,
          "%s: baseline failed", label);
    CHECK(pe_plo4_mass_index_create(&index, hero_masks, opp_masks, width,
                                    dead) == PE_SOLVER_OK,
          "%s: index create failed", label);
    if (index != NULL)
    {
        pe_plo4_mass_index_metrics_t metrics;
        CHECK(pe_plo4_mass_index_query(index, 0u, reach, index_mass,
                                       &metrics) == PE_SOLVER_OK,
              "%s: index query failed", label);
        for (i = 0u; i < width; ++i)
        {
            double error = fabs(index_mass[i] - baseline_mass[i]);
            double oracle = pairwise_mass(hero_masks, width, opp_masks, reach,
                                          dead, i);
            double oracle_error = fabs(index_mass[i] - oracle);
            if (error > *max_abs)
                *max_abs = error;
            CHECK(isfinite(index_mass[i]), "%s: non-finite mass %zu", label,
                  i);
            CHECK(error <= *abs_budget,
                  "%s: combo %zu mass %.17g vs baseline %.17g exceeds %.3g",
                  label, i, index_mass[i], baseline_mass[i], *abs_budget);
            CHECK(oracle_error <= *abs_budget,
                  "%s: combo %zu mass %.17g vs oracle %.17g exceeds %.3g",
                  label, i, index_mass[i], oracle, *abs_budget);
        }
        /* The opposite direction uses the other key array. */
        {
            double *other_mass = (double *)calloc(width, sizeof(*other_mass));
            double *other_base = (double *)calloc(width, sizeof(*other_base));
            double *other_reach = (double *)calloc(width, sizeof(*other_reach));
            for (i = 0u; i < width; ++i)
                other_reach[i] = reach[(i * 29u + 7u) % width];
            total_reach = 0.0;
            for (i = 0u; i < width; ++i)
                total_reach += other_reach[i];
            *abs_budget = MASS_TOL * (1.0 + total_reach);
            CHECK(pe_showdown_vector_mass(opp_masks, opp_strength, width,
                                          hero_masks, hero_strength, other_reach,
                                          width, dead, 1.0, &values_vec,
                                          other_base, &path) == PE_SOLVER_OK,
                  "%s: reverse baseline failed", label);
            CHECK(pe_plo4_mass_index_query(index, 1u, other_reach, other_mass,
                                           NULL) == PE_SOLVER_OK,
                  "%s: reverse index query failed", label);
            for (i = 0u; i < width; ++i)
            {
                double error = fabs(other_mass[i] - other_base[i]);
                if (error > *max_abs)
                    *max_abs = error;
                CHECK(error <= *abs_budget,
                      "%s: reverse combo %zu mass %.17g vs %.17g exceeds %.3g",
                      label, i, other_mass[i], other_base[i], *abs_budget);
            }
            free(other_mass);
            free(other_base);
            free(other_reach);
        }
        pe_plo4_mass_index_destroy(index);
    }
    free(values);
    free(baseline_mass);
    free(index_mass);
    free(hero_strength);
    free(opp_strength);
}

static void test_dense_and_sparse_widths(void)
{
    static const size_t widths[] = {32u, 128u, 257u, 1024u};
    mask_t board = mask_from_text("Ks9h6d3c2h");
    mask_t *population = (mask_t *)calloc(TOTAL_COMBOS, sizeof(*population));
    size_t population_count = 0u;
    size_t w;
    double worst_abs = 0.0;

    CHECK(build_population(board, population, &population_count) == 0,
          "population construction failed");
    for (w = 0u; w < sizeof(widths) / sizeof(widths[0]); ++w)
    {
        size_t width = widths[w];
        mask_t *hero = (mask_t *)calloc(width, sizeof(*hero));
        mask_t *opp = (mask_t *)calloc(width, sizeof(*opp));
        int64_t *hero_strength = (int64_t *)calloc(width, sizeof(*hero_strength));
        int64_t *opp_strength = (int64_t *)calloc(width, sizeof(*opp_strength));
        double *reach = (double *)calloc(width, sizeof(*reach));
        double max_abs = 0.0;
        double budget = 0.0;
        char label[64];

        make_range(population, population_count, width, 11u + w, hero,
                   hero_strength);
        make_range(population, population_count, width, 23u + w, opp,
                   opp_strength);
        fill_reach(reach, width, 0, 11u + w);
        snprintf(label, sizeof(label), "dense width %zu", width);
        compare_to_baseline(label, hero, opp, width, board, reach, &max_abs,
                            &budget);
        if (max_abs > worst_abs)
            worst_abs = max_abs;
        fill_reach(reach, width, 1, 23u + w);
        snprintf(label, sizeof(label), "sparse width %zu", width);
        compare_to_baseline(label, hero, opp, width, board, reach, &max_abs,
                            &budget);
        if (max_abs > worst_abs)
            worst_abs = max_abs;
        free(hero);
        free(opp);
        free(hero_strength);
        free(opp_strength);
        free(reach);
    }
    printf("PLO4 mass index dense/sparse: widths 32..1024, worst abs %.3g\n",
           worst_abs);
    free(population);
}

static void test_zero_support_and_stale_guard(void)
{
    mask_t board = mask_from_text("Ks9h6d3c2h");
    mask_t *population = (mask_t *)calloc(TOTAL_COMBOS, sizeof(*population));
    size_t population_count = 0u;
    size_t width = 96u;
    mask_t *hero = (mask_t *)calloc(width, sizeof(*hero));
    mask_t *opp = (mask_t *)calloc(width, sizeof(*opp));
    int64_t *strength = (int64_t *)calloc(width, sizeof(*strength));
    double *dense = (double *)calloc(width, sizeof(*dense));
    double *sparse = (double *)calloc(width, sizeof(*sparse));
    double *zero = (double *)calloc(width, sizeof(*zero));
    double *scratch = (double *)calloc(width, sizeof(*scratch));
    double *reference = (double *)calloc(width, sizeof(*reference));
    double *mass = (double *)calloc(width, sizeof(*mass));
    pe_plo4_mass_index_t *index = NULL;
    pe_value_vec_t values = pe_vec_wrap(scratch, width);
    pe_showdown_path_t path = PE_SHOWDOWN_PATH_NONE;
    size_t i;
    double budget;

    CHECK(build_population(board, population, &population_count) == 0,
          "stale fixture population failed");
    make_range(population, population_count, width, 41u, hero, strength);
    make_range(population, population_count, width, 59u, opp, strength);
    fill_reach(dense, width, 0, 41u);
    fill_reach(sparse, width, 1, 59u);

    CHECK(pe_plo4_mass_index_create(&index, hero, opp, width, board) ==
              PE_SOLVER_OK,
          "stale fixture index create");
    CHECK(pe_showdown_vector_mass(hero, strength, width, opp, strength, dense,
                                  width, board, 1.0, &values, reference,
                                  &path) == PE_SOLVER_OK,
          "stale fixture dense baseline");
    budget = 0.0;
    for (i = 0u; i < width; ++i)
        budget += dense[i];
    budget = MASS_TOL * (1.0 + budget);
    CHECK(pe_plo4_mass_index_query(index, 0u, dense, mass, NULL) ==
              PE_SOLVER_OK,
          "stale fixture dense query");
    for (i = 0u; i < width; ++i)
        CHECK(fabs(mass[i] - reference[i]) <= budget,
              "dense query mismatch %zu", i);
    /* All-zero reach must clear the previous dense table. */
    CHECK(pe_plo4_mass_index_query(index, 0u, zero, mass, NULL) ==
              PE_SOLVER_OK,
          "stale fixture zero query");
    for (i = 0u; i < width; ++i)
        CHECK(!(mass[i] > 0.0) && !(mass[i] < 0.0) &&
              !signbit(mass[i]),
              "zero query left stale mass %zu %.17g", i, mass[i]);
    /* A sparse action reach must not see values from the dense query. */
    CHECK(pe_showdown_vector_mass(hero, strength, width, opp, strength,
                                  sparse, width, board, 1.0, &values,
                                  reference, &path) == PE_SOLVER_OK,
          "stale fixture sparse baseline");
    budget = 0.0;
    for (i = 0u; i < width; ++i)
        budget += sparse[i];
    budget = MASS_TOL * (1.0 + budget);
    CHECK(pe_plo4_mass_index_query(index, 0u, sparse, mass, NULL) ==
              PE_SOLVER_OK,
          "stale fixture sparse query");
    for (i = 0u; i < width; ++i)
        CHECK(fabs(mass[i] - reference[i]) <= budget,
              "sparse query mismatch %zu %.17g vs %.17g", i, mass[i],
              reference[i]);
    /* Returning to dense must match after the sparse and zero queries. */
    CHECK(pe_showdown_vector_mass(hero, strength, width, opp, strength, dense,
                                  width, board, 1.0, &values, reference,
                                  &path) == PE_SOLVER_OK,
          "stale fixture dense repeat baseline");
    CHECK(pe_plo4_mass_index_query(index, 0u, dense, mass, NULL) ==
              PE_SOLVER_OK,
          "stale fixture dense repeat query");
    budget = 0.0;
    for (i = 0u; i < width; ++i)
        budget += dense[i];
    budget = MASS_TOL * (1.0 + budget);
    for (i = 0u; i < width; ++i)
        CHECK(fabs(mass[i] - reference[i]) <= budget,
              "dense repeat mismatch %zu", i);
    /* Invalid reach must fail and leave the index clean for the next query. */
    {
        double bad = -1.0;
        CHECK(pe_plo4_mass_index_query(index, 0u, &bad, mass, NULL) ==
                  PE_SOLVER_ERR_INVALID_CONFIG ||
                  width == 0u,
              "negative reach accepted");
        bad = NAN;
        CHECK(pe_plo4_mass_index_query(index, 0u, &bad, mass, NULL) ==
                  PE_SOLVER_ERR_INVALID_CONFIG,
              "NaN reach accepted");
        bad = INFINITY;
        CHECK(pe_plo4_mass_index_query(index, 0u, &bad, mass, NULL) ==
                  PE_SOLVER_ERR_INVALID_CONFIG,
              "Infinity reach accepted");
        CHECK(pe_plo4_mass_index_query(index, 0u, dense, mass, NULL) ==
                  PE_SOLVER_OK,
              "query after invalid reach failed");
    }
    {
        pe_plo4_mass_index_metrics_t metrics;
        pe_plo4_mass_index_get_metrics(index, &metrics);
        CHECK(metrics.queries >= 4u, "query counter did not advance");
        CHECK(metrics.reset_slots_total > 0u, "reset counter did not advance");
        CHECK(metrics.resident_bytes >=
                  metrics.index_bytes + metrics.scratch_bytes,
              "resident bytes are inconsistent");
        CHECK(metrics.peak_touched_slots > 0u &&
                  metrics.peak_touched_slots <=
                      PE_PLO4_MASS_INDEX_SUBSET_SLOTS,
              "touched slots out of range");
        CHECK(metrics.last_touched_slots == 0u ||
                  metrics.last_touched_slots <= metrics.peak_touched_slots,
              "last touched slots exceed peak");
    }
    pe_plo4_mass_index_destroy(index);
    free(population);
    free(hero);
    free(opp);
    free(strength);
    free(dense);
    free(sparse);
    free(zero);
    free(scratch);
    free(reference);
    free(mass);
    printf("PLO4 mass index zero support and stale reach guard: ok\n");
}

static void test_tiny_legal_mass_and_blockers(void)
{
    mask_t board = mask_from_text("2c7dThJsQc");
    mask_t hero[4] = {mask_from_text("AsKsQhJh"),
                      mask_from_text("9s9h8s8h"),
                      mask_from_text("2c7dThJs"),
                      mask_from_text("3s3h2d2s")};
    mask_t opp[4] = {mask_from_text("AsKdQdJd"),
                     mask_from_text("As9s3d4d"),
                     mask_from_text("2c7dThJs"),
                     mask_from_text("3s3h2d2s")};
    double reach[4] = {1e-12, 1e12, 0.0, 0.0};
    double mass[4];
    pe_plo4_mass_index_t *index = NULL;
    pe_plo4_mass_index_metrics_t metrics;
    size_t i;

    CHECK(pe_plo4_mass_index_create(&index, hero, opp, 4u, board) ==
              PE_SOLVER_OK,
          "tiny fixture index create");
    CHECK(pe_plo4_mass_index_query(index, 0u, reach, mass, &metrics) ==
              PE_SOLVER_OK,
          "tiny fixture query");
    for (i = 0u; i < 4u; ++i)
    {
        double oracle = pairwise_mass(hero, 4u, opp, reach, board, i);
        CHECK(fabs(mass[i] - oracle) <= 1e-9 * (1.0 + oracle),
              "tiny fixture combo %zu mass %.17g vs oracle %.17g", i,
              mass[i], oracle);
    }
    CHECK(mass[1] > 0.0 && fabs(mass[1] - 1e-12) <= 1e-24,
          "tiny legal mass %.17g was lost", mass[1]);
    CHECK(!(mass[2] > 0.0) && !(mass[2] < 0.0) && !signbit(mass[2]),
          "fully blocked combo got mass %.17g", mass[2]);
    CHECK(metrics.pairwise_fallback_heroes > 0u,
          "tiny support did not take the pairwise safety fallback");
    pe_plo4_mass_index_destroy(index);

    /* Board-blocked combos are zero in both directions. */
    {
        mask_t padded = mask_from_text("2c7dThJs");
        mask_t blocked_hero[4] = {padded, mask_from_text("AsKsAdKd"),
                                  mask_from_text("9s9h8s8h"),
                                  mask_from_text("3s3h4s4h")};
        mask_t blocked_opp[4] = {mask_from_text("5s5h6s6h"), padded,
                                 mask_from_text("AsKsAdKd"),
                                 mask_from_text("7c8c9dTd")};
        double w[4] = {1.0, 2.0, 3.0, 4.0};
        double out[4];
        pe_plo4_mass_index_t *blocked = NULL;
        CHECK(pe_plo4_mass_index_create(&blocked, blocked_hero, blocked_opp,
                                        4u, board) == PE_SOLVER_OK,
              "blocked fixture create");
        if (blocked != NULL)
        {
            CHECK(pe_plo4_mass_index_query(blocked, 0u, w, out, NULL) ==
                      PE_SOLVER_OK,
                  "blocked fixture query p0");
            CHECK(!(out[0] > 0.0) && !(out[0] < 0.0) &&
                      !signbit(out[0]) && out[1] > 0.0,
                  "board-blocked hero mass wrong: %.17g %.17g", out[0],
                  out[1]);
            CHECK(pe_plo4_mass_index_query(blocked, 1u, w, out, NULL) ==
                      PE_SOLVER_OK,
                  "blocked fixture query p1");
            CHECK(!(out[1] > 0.0) && !(out[1] < 0.0) &&
                      !signbit(out[1]) && out[0] > 0.0,
                  "board-blocked opponent mass wrong: %.17g %.17g", out[0],
                  out[1]);
            pe_plo4_mass_index_destroy(blocked);
        }
    }
    printf("PLO4 mass index tiny support and blockers: ok\n");
}

static void test_invalid_inputs(void)
{
    mask_t board = mask_from_text("Ks9h6d3c2h");
    mask_t good[2] = {mask_from_text("AsQsJsTs"),
                      mask_from_text("KdQdJdTd")};
    mask_t bad[2] = {mask_from_text("AsQsJs"), mask_from_text("KdQdJdTd")};
    mask_t blocked[2] = {mask_from_text("Ks9h6d3c"),
                         mask_from_text("KdQdJdTd")};
    double reach[2] = {1.0, 2.0};
    double out[2] = {99.0, 99.0};
    pe_plo4_mass_index_t *index = NULL;

    CHECK(pe_plo4_mass_index_create(NULL, good, good, 2u, board) ==
              PE_SOLVER_ERR_NULL_ARGUMENT,
          "NULL output accepted");
    CHECK(pe_plo4_mass_index_create(&index, NULL, good, 2u, board) ==
              PE_SOLVER_ERR_NULL_ARGUMENT,
          "NULL masks accepted");
    CHECK(pe_plo4_mass_index_create(&index, bad, good, 2u, board) ==
              PE_SOLVER_ERR_INVALID_CONFIG,
          "three-card unblocked mask accepted");
    CHECK(pe_plo4_mass_index_create(&index, blocked, good, 2u, board) ==
              PE_SOLVER_OK,
          "board-blocked padding mask rejected");
    pe_plo4_mass_index_destroy(index);
    index = NULL;
    CHECK(pe_plo4_mass_index_create(&index, good, good, 2u, board) ==
              PE_SOLVER_OK,
          "valid fixture create failed");
    if (index != NULL)
    {
        CHECK(pe_plo4_mass_index_query(NULL, 0u, reach, out, NULL) ==
                  PE_SOLVER_ERR_NULL_ARGUMENT,
              "NULL index accepted");
        CHECK(pe_plo4_mass_index_query(index, 2u, reach, out, NULL) ==
                  PE_SOLVER_ERR_INVALID_CONFIG,
              "bad player accepted");
        CHECK(pe_plo4_mass_index_query(index, 0u, NULL, out, NULL) ==
                  PE_SOLVER_ERR_NULL_ARGUMENT,
              "NULL reach accepted");
        CHECK(pe_plo4_mass_index_query(index, 0u, reach, NULL, NULL) ==
                  PE_SOLVER_ERR_NULL_ARGUMENT,
              "NULL output accepted");
        pe_plo4_mass_index_destroy(index);
    }
    printf("PLO4 mass index invalid inputs: ok\n");
}

static void test_metrics_phases(void)
{
    mask_t board = mask_from_text("2c7dThJsQc");
    mask_t hero[4] = {mask_from_text("AsKsQhJh"),
                      mask_from_text("9s9h8s8h"),
                      mask_from_text("AsKsQhJh"),
                      mask_from_text("3s3h2d2s")};
    mask_t opp[4] = {mask_from_text("AsKdQdJd"),
                     mask_from_text("As9s3d4d"),
                     mask_from_text("AsKdQdJd"),
                     mask_from_text("3s3h2d2s")};
    double reach[4] = {1e12, 1e-12, 0.0, 2.5};
    double out[4];
    pe_plo4_mass_index_t *index = NULL;
    pe_plo4_mass_index_metrics_t metrics;

    CHECK(pe_plo4_mass_index_create(&index, hero, opp, 4u, board) ==
              PE_SOLVER_OK,
          "metrics fixture create");
    if (index == NULL)
        return;
    CHECK(pe_plo4_mass_index_query(index, 0u, reach, out, &metrics) ==
              PE_SOLVER_OK,
          "metrics query failed");
    CHECK(metrics.queries == 1u, "query counter is %llu",
          (unsigned long long)metrics.queries);
    CHECK(metrics.hero_queries == 4u, "hero query counter is %llu",
          (unsigned long long)metrics.hero_queries);
    CHECK(metrics.hero_subset_lookups > 0u, "lookup counter is zero");
    CHECK(metrics.resident_bytes >= metrics.index_bytes +
                                        metrics.scratch_bytes,
          "resident byte totals are inconsistent");
    CHECK(metrics.last_total_seconds >= 0.0 &&
              metrics.last_reset_seconds >= 0.0 &&
              metrics.last_accumulate_seconds >= 0.0 &&
              metrics.last_query_seconds >= 0.0,
          "phase timing is negative");
    CHECK(metrics.reset_slots_total == 0u,
          "first query reset slots without prior table");
    CHECK(pe_plo4_mass_index_query(index, 0u, reach, out, NULL) ==
              PE_SOLVER_OK,
          "second metrics query failed");
    CHECK(metrics.queries == 1u, "metrics alias changed unexpectedly");
    pe_plo4_mass_index_get_metrics(index, &metrics);
    CHECK(metrics.queries == 2u, "second query counter is %llu",
          (unsigned long long)metrics.queries);
    CHECK(metrics.reset_slots_total > 0u,
          "second query did not reset touched slots");
    pe_plo4_mass_index_destroy(index);
    printf("PLO4 mass index metrics and phases: ok\n");
}

int main(void)
{
    test_dense_and_sparse_widths();
    test_zero_support_and_stale_guard();
    test_tiny_legal_mass_and_blockers();
    test_invalid_inputs();
    test_metrics_phases();
    printf("test_plo4_mass_index: %d checks, %d failures\n", g_checks,
           g_failures);
    return g_failures == 0 ? 0 : 1;
}
