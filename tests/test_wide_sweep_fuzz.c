/* test_wide_sweep_fuzz.c - property-based differential fuzzing of
 * pe_showdown_wide_mass() against pe_showdown_vector_pairwise().
 *
 * The fixed ladders in test_wide_sweep.c certify specific shapes. This fuzzer
 * draws random widths, sizes, masks, strengths, reaches, dead cards and pot
 * values, and checks the published tolerance on every draw, so that a shape
 * nobody thought of still has to agree with the oracle.
 *
 * Fixed seed, bounded duration: re-running reproduces the exact sequence.
 * On the first failure it prints the full case and exits 1.
 */

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/solver/pe_showdown.h>
#include <poker_eval/solver/pe_vector.h>

#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define MAXN 64

/* The two canaries asserted in main() are deliberately stricter than the bound
 * published in pe_showdown.h. Each is measured in ulp of its own scale, which
 * is the size of one rounding step in the terms both paths add, so the number
 * says how far a residue moved from representation error rather than from pot
 * and range size. See each assertion for the margin it leaves. */
#define VALUE_CANARY_ULPS 100.0
/* Mass has the same shape of residue: a sum of opponent reaches, added in a
 * different order by each path. The published mass bound is 1e-9 of the mass
 * scale, about 4.5e6 ulp of it, so a slow drift toward the bound would pass
 * the contract check for a long time. Five million draws peak at 4.6 ulp of
 * the mass scale, so this alarm sits about twenty times above the peak and
 * 45,000 times below the contract. It asserts nothing the header promises. */
#define MASS_CANARY_ULPS 100.0

static uint64_t g_rng = 0x9e3779b97f4a7c15ull;

static uint32_t next32(void)
{
    g_rng = g_rng * 6364136223846793005ull + 1442695040888963407ull;
    return (uint32_t)(g_rng >> 33);
}

static mask_t random_mask(unsigned hole_cards)
{
    mask_t m = 0;
    unsigned need = hole_cards;
    int tries = 0;
    while (need > 0u && tries < 100000)
    {
        ++tries;
        int c = (int)(next32() % 52u);
        if (!mask_is_set(m, c))
        {
            m = mask_set(m, c);
            --need;
        }
    }
    if (need > 0u)
        return 0;
    return m;
}

static mask_t random_dead(void)
{
    mask_t d = 0;
    int k = (int)(next32() % 4u);
    for (int i = 0; i < k; ++i)
        d = mask_set(d, (int)(next32() % 52u));
    return d;
}

static size_t random_n(void)
{
    uint32_t r = next32() % 10u;
    if (r < 6u)
        return 1u + (size_t)(next32() % 8u);
    if (r < 9u)
        return 1u + (size_t)(next32() % 16u);
    return 1u + (size_t)(next32() % 32u);
}

static int64_t random_strength(void)
{
    uint32_t r = next32() % 5u;
    if (r == 0u)
        return 0;
    if (r == 1u)
        return (int64_t)(next32() % 5u);
    return (int64_t)(next32() % 50u) - 10;
}

static double random_reach(void)
{
    switch (next32() % 10u)
    {
    case 0u:
        return 0.0;
    case 1u:
        return 1.0 / 3.0;
    case 2u:
        return 2.0 / 3.0;
    case 3u:
        return 1.0 / 7.0;
    case 4u:
        return 1.0;
    case 5u:
        return (double)(next32() % 100u) / 100.0;
    default:
        return (double)(next32() % 10u) + 0.5;
    }
}

static void dump_case(uint64_t seed, unsigned long iter, unsigned hole_cards,
                      double pot, mask_t dead, size_t hero_n, size_t opp_n,
                      const mask_t *hero_masks, const int64_t *hero_strength,
                      const mask_t *opp_masks, const int64_t *opp_strength,
                      const double *opp_reach)
{
    fprintf(stderr, "\n=== FUZZ FAILURE ===\n");
    fprintf(stderr, "seed=0x%016llx  iter=%lu  hole_cards=%u  pot=%.17g\n",
            (unsigned long long)seed, iter, hole_cards, pot);
    fprintf(stderr, "dead=0x%016llx\n", (unsigned long long)dead);
    fprintf(stderr, "hero_n=%zu  opp_n=%zu\n", hero_n, opp_n);
    fprintf(stderr, "hero_masks =");
    for (size_t i = 0; i < hero_n; ++i)
        fprintf(stderr, " 0x%016llx", (unsigned long long)hero_masks[i]);
    fprintf(stderr, "\nhero_strength =");
    for (size_t i = 0; i < hero_n; ++i)
        fprintf(stderr, " %lld", (long long)hero_strength[i]);
    fprintf(stderr, "\nopp_masks =");
    for (size_t i = 0; i < opp_n; ++i)
        fprintf(stderr, " 0x%016llx", (unsigned long long)opp_masks[i]);
    fprintf(stderr, "\nopp_strength =");
    for (size_t i = 0; i < opp_n; ++i)
        fprintf(stderr, " %lld", (long long)opp_strength[i]);
    fprintf(stderr, "\nopp_reach =");
    for (size_t i = 0; i < opp_n; ++i)
        fprintf(stderr, " %.17g", opp_reach[i]);
    fprintf(stderr, "\n====================\n");
}

int main(int argc, char **argv)
{
    uint64_t seed = 0x9e3779b97f4a7c15ull;
    int duration = 30;
    unsigned long max_iters = 0; /* 0 = time-limited */
    int have_iters = 0;

    for (int a = 1; a < argc; ++a)
    {
        if (strcmp(argv[a], "--duration") == 0 && a + 1 < argc)
        {
            duration = atoi(argv[++a]);
            if (duration < 1)
                duration = 1;
        }
        else if (strcmp(argv[a], "--iters") == 0 && a + 1 < argc)
        {
            max_iters = (unsigned long)atol(argv[++a]);
            have_iters = 1;
        }
        else if (strcmp(argv[a], "--seed") == 0 && a + 1 < argc)
        {
            seed = (uint64_t)strtoull(argv[++a], NULL, 0);
        }
        else
        {
            fprintf(stderr, "unknown arg: %s\n", argv[a]);
            return 2;
        }
    }

    g_rng = seed;

    mask_t hero_masks[MAXN];
    mask_t opp_masks[MAXN];
    int64_t hero_strength[MAXN];
    int64_t opp_strength[MAXN];
    double opp_reach[MAXN];
    double mass[MAXN];
    pe_value_vec_t sweep = {0};
    pe_value_vec_t pairwise = {0};

    if (pe_vec_alloc(&sweep, MAXN) != PE_SOLVER_OK ||
        pe_vec_alloc(&pairwise, MAXN) != PE_SOLVER_OK)
    {
        fprintf(stderr, "alloc failed\n");
        return 2;
    }

    time_t start = time(NULL);
    unsigned long iter = 0;

    double worst_dm = 0.0;
    double worst_dv = 0.0;
    /* Worst residue in ulp of its own scale, so each canary's margin is read
     * from the log instead of guessed. */
    double worst_dv_ulps = 0.0;
    double worst_dm_ulps = 0.0;
    unsigned long skipped = 0;

    while (1)
    {
        if (have_iters)
        {
            if (iter >= max_iters)
                break;
        }
        else
        {
            if ((int)(time(NULL) - start) >= duration)
                break;
        }

        ++iter;

        unsigned hole_cards = 4u + (unsigned)(next32() % 3u); /* 4,5,6 */
        size_t hero_n = random_n();
        size_t opp_n = random_n();
        if (hero_n > MAXN || opp_n > MAXN)
        {
            skipped++;
            continue;
        }

        mask_t dead = random_dead();
        double pot = (next32() % 2u == 0u) ? 1.0 : 63.0;

        int degenerate = 0;
        for (size_t i = 0; i < hero_n; ++i)
        {
            hero_masks[i] = random_mask((unsigned)hole_cards);
            if (hero_masks[i] == 0)
            {
                degenerate = 1;
                break;
            }
            hero_strength[i] = random_strength();
        }
        if (degenerate)
        {
            skipped++;
            continue;
        }
        for (size_t i = 0; i < opp_n; ++i)
        {
            opp_masks[i] = random_mask((unsigned)hole_cards);
            if (opp_masks[i] == 0)
            {
                degenerate = 1;
                break;
            }
            opp_strength[i] = random_strength();
            opp_reach[i] = random_reach();
        }
        if (degenerate)
        {
            skipped++;
            continue;
        }

        /* Repeated masks with possibly different reaches/strengths. */
        if (next32() % 3u == 0u)
        {
            for (size_t i = opp_n / 2u; i < opp_n; i += 2u + (next32() % 3u))
            {
                size_t src = next32() % (i + 1u);
                opp_masks[i] = opp_masks[src];
                /* reach and strength intentionally left as drawn */
            }
        }

        /* Reach is zero for any opponent whose mask touches a dead card, so
         * that entry is a valid blocked opponent rather than an invalid one. */
        for (size_t i = 0; i < opp_n; ++i)
            if ((opp_masks[i] & dead) != 0)
                opp_reach[i] = 0.0;

        /* Occasionally make one hero blocked by swapping a card for a dead one,
         * keeping the hand's width so it stays a valid blocked hero. */
        if (next32() % 4u == 0u && hero_n > 0u && dead != 0)
        {
            int dc = -1;
            for (int cc = 0; cc < 52; ++cc)
                if (mask_is_set(dead, cc))
                {
                    dc = cc;
                    break;
                }
            if (dc >= 0 && !mask_is_set(hero_masks[0], dc))
            {
                int rc = -1;
                for (int cc = 0; cc < 52; ++cc)
                    if (mask_is_set(hero_masks[0], cc))
                    {
                        rc = cc;
                        break;
                    }
                if (rc >= 0)
                {
                    hero_masks[0] = mask_unset(hero_masks[0], rc);
                    hero_masks[0] = mask_set(hero_masks[0], dc);
                }
            }
        }

        /* Occasionally make a few opponents blocked the same way. */
        if (next32() % 3u == 0u && dead != 0)
        {
            int dc = -1;
            for (int cc = 0; cc < 52; ++cc)
                if (mask_is_set(dead, cc))
                {
                    dc = cc;
                    break;
                }
            if (dc >= 0)
                for (size_t i = 0; i < opp_n; i += 3u + (size_t)(next32() % 4u))
                    if (!mask_is_set(opp_masks[i], dc))
                    {
                        int rc = -1;
                        for (int cc = 0; cc < 52; ++cc)
                            if (mask_is_set(opp_masks[i], cc))
                            {
                                rc = cc;
                                break;
                            }
                        if (rc >= 0)
                        {
                            opp_masks[i] = mask_unset(opp_masks[i], rc);
                            opp_masks[i] = mask_set(opp_masks[i], dc);
                            opp_reach[i] = 0.0;
                        }
                    }
        }

        /* Final reach zeroing: any opponent touching a dead card must have
         * zero reach, including after mask repetition or blocked injection. */
        for (size_t i = 0; i < opp_n; ++i)
            if ((opp_masks[i] & dead) != 0)
                opp_reach[i] = 0.0;

        /* Ensure hero/opp masks are not zero (degenerate guard). */
        int bad = 0;
        for (size_t i = 0; i < hero_n; ++i)
            if (hero_masks[i] == 0)
            {
                bad = 1;
                break;
            }
        if (!bad)
            for (size_t i = 0; i < opp_n; ++i)
                if (opp_masks[i] == 0)
                {
                    bad = 1;
                    break;
                }
        if (bad)
        {
            skipped++;
            continue;
        }

        sweep.n = hero_n;
        pairwise.n = hero_n;
        pe_showdown_path_t path = PE_SHOWDOWN_PATH_NONE;
        pe_solver_status_t st = pe_showdown_wide_mass(
            hero_masks, hero_strength, hero_n,
            opp_masks, opp_strength, opp_reach,
            opp_n, dead, pot, (unsigned)hole_cards, &sweep, mass, &path);
        if (st != PE_SOLVER_OK)
        {
            fprintf(stderr, "\niter %lu: wide_mass returned %d\n",
                    iter, (int)st);
            dump_case(seed, iter, hole_cards, pot, dead, hero_n, opp_n,
                      hero_masks, hero_strength,
                      opp_masks, opp_strength, opp_reach);
            return 1;
        }

        st = pe_showdown_vector_pairwise(
            hero_masks, hero_strength, hero_n,
            opp_masks, opp_strength, opp_reach,
            opp_n, dead, pot, &pairwise);
        if (st != PE_SOLVER_OK)
        {
            fprintf(stderr, "\niter %lu: pairwise returned %d\n",
                    iter, (int)st);
            dump_case(seed, iter, hole_cards, pot, dead, hero_n, opp_n,
                      hero_masks, hero_strength,
                      opp_masks, opp_strength, opp_reach);
            return 1;
        }

        unsigned subsets = (1u << hole_cards) - 1u;
        double scale = 0.0;
        for (size_t j = 0; j < opp_n; ++j)
            if ((opp_masks[j] & dead) == 0)
                scale += opp_reach[j];

        for (size_t i = 0; i < hero_n; ++i)
        {
            double expected_mass = 0.0;
            for (size_t j = 0; j < opp_n; ++j)
            {
                if ((opp_masks[j] & dead) != 0)
                    continue;
                if ((hero_masks[i] & opp_masks[j]) != 0)
                    continue;
                expected_mass += opp_reach[j];
            }
            if ((hero_masks[i] & dead) != 0)
                expected_mass = 0.0;

            /* The bound published in pe_showdown.h, factor for factor:
               mass  <= 1e-9 * (1 + sum of opponent reach)
               value <= 1e-9 * (1 + pot * (2^holes - 1) * sum of opponent reach).
               Dropping pot here would hold the sweep to a stronger bound than
               the API promises, so a real excess could pass unnoticed. */
            double mass_scale = 1.0 + scale;
            double value_scale = 1.0 + pot * scale * (double)subsets;
            double dm = fabs(mass[i] - expected_mass);
            double dv = fabs(sweep.v[i] - pairwise.v[i]);
            /* One rounding step in the terms both paths add. The value scale
               carries pot and the subset count, so this is the scale of the
               numbers being summed, not of the tolerance. */
            double dv_ulps = dv / (DBL_EPSILON * value_scale);
            /* Same reading for mass: the scale the summed reaches live on. */
            double dm_ulps = dm / (DBL_EPSILON * mass_scale);

            if (dm > worst_dm)
                worst_dm = dm;
            if (dv > worst_dv)
                worst_dv = dv;
            if (dv_ulps > worst_dv_ulps)
                worst_dv_ulps = dv_ulps;
            if (dm_ulps > worst_dm_ulps)
                worst_dm_ulps = dm_ulps;

            /* blocked hero: exact zeros */
            if ((hero_masks[i] & dead) != 0)
            {
                if (mass[i] != 0.0 || sweep.v[i] != 0.0)
                {
                    fprintf(stderr,
                            "\niter %lu: blocked hero %zu not exact zero "
                            "(mass=%.17g value=%.17g)\n",
                            iter, i, mass[i], sweep.v[i]);
                    dump_case(seed, iter, hole_cards, pot, dead, hero_n, opp_n,
                              hero_masks, hero_strength,
                              opp_masks, opp_strength, opp_reach);
                    return 1;
                }
            }

            if (!(dm <= 1e-9 * mass_scale + 1e-15))
            {
                fprintf(stderr, "\niter %lu: hero %zu mass tolerance exceeded: "
                                "dm=%.17g bound=%.17g\n",
                        iter, i, dm, 1e-9 * mass_scale);
                dump_case(seed, iter, hole_cards, pot, dead, hero_n, opp_n,
                          hero_masks, hero_strength,
                          opp_masks, opp_strength, opp_reach);
                return 1;
            }
            if (!(dv <= 1e-9 * value_scale + 1e-15))
            {
                fprintf(stderr,
                        "\niter %lu: hero %zu value tolerance exceeded: "
                        "dv=%.17g bound=%.17g\n",
                        iter, i, dv, 1e-9 * value_scale);
                dump_case(seed, iter, hole_cards, pot, dead, hero_n, opp_n,
                          hero_masks, hero_strength,
                          opp_masks, opp_strength, opp_reach);
                return 1;
            }

            /* Canaries, deliberately stricter than the API promises. The
               bounds above leave six to nine orders of margin at these sizes,
               so a drift would pass them. Both paths add the same terms in a
               different order, so each residue stays within a few ulp of its
               own scale. These assert nothing the header promises: the checks
               above are the contract, these are the regression alarms, and a
               failure here means a residue drifted, not that the sweep broke
               its word. The log line prints both margins. */
            double mass_canary = MASS_CANARY_ULPS * DBL_EPSILON * mass_scale;
            if (!(dm <= mass_canary))
            {
                fprintf(stderr,
                        "\niter %lu: hero %zu mass canary tripped: "
                        "dm=%.17g canary=%.17g (%.0f ulp) contract=%.17g\n",
                        iter, i, dm, mass_canary, MASS_CANARY_ULPS,
                        1e-9 * mass_scale);
                dump_case(seed, iter, hole_cards, pot, dead, hero_n, opp_n,
                          hero_masks, hero_strength,
                          opp_masks, opp_strength, opp_reach);
                return 1;
            }
            double value_canary = VALUE_CANARY_ULPS * DBL_EPSILON * value_scale;
            if (!(dv <= value_canary))
            {
                fprintf(stderr,
                        "\niter %lu: hero %zu value canary tripped: "
                        "dv=%.17g canary=%.17g (%.0f ulp) contract=%.17g\n",
                        iter, i, dv, value_canary, VALUE_CANARY_ULPS,
                        1e-9 * value_scale);
                dump_case(seed, iter, hole_cards, pot, dead, hero_n, opp_n,
                          hero_masks, hero_strength,
                          opp_masks, opp_strength, opp_reach);
                return 1;
            }
        }

        /* path check (small n always fits the table) */
        pe_showdown_path_t expected_path =
            (hole_cards == 4u) ? PE_SHOWDOWN_PATH_PLO4
                               : PE_SHOWDOWN_PATH_PLO_WIDE;
        if (path != expected_path)
        {
            fprintf(stderr, "\niter %lu: unexpected path %d (expected %d)\n",
                    iter, (int)path, (int)expected_path);
            dump_case(seed, iter, hole_cards, pot, dead, hero_n, opp_n,
                      hero_masks, hero_strength,
                      opp_masks, opp_strength, opp_reach);
            return 1;
        }

        if (iter % 5000u == 0u)
            fprintf(stderr,
                    "\r%lu iters  worst_dm=%.3g  worst_dv=%.3g  skipped=%lu",
                    iter, worst_dm, worst_dv, skipped);
    }

    fprintf(stderr, "\nFUZZ OK: %lu iters, %lu skipped, worst_dm=%.6g "
                    "(%.3g ulp of its mass scale, canary %.0f), "
                    "worst_dv=%.6g (%.3g ulp of its value scale, canary %.0f), "
                    "seed=0x%016llx\n",
            iter, skipped, worst_dm, worst_dm_ulps, MASS_CANARY_ULPS,
            worst_dv, worst_dv_ulps, VALUE_CANARY_ULPS,
            (unsigned long long)seed);
    pe_vec_free(&sweep);
    pe_vec_free(&pairwise);
    return 0;
}
