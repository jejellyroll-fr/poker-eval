/*
 * test_wide_sweep.c - the wide inclusion-exclusion sweep of issue #332.
 *
 * pe_showdown_wide_mass() prices five- and six-card ranges by accumulating
 * opponent reach per card subset instead of visiting every pair. This test
 * holds it against the pairwise oracle, which sums the same products one pair
 * at a time, and pins the regression that found it: the sweep used to forget
 * the opponents stronger than every hero, because its table was only filled as
 * far as the hero cursor reached. That bug left the compatible mass short and
 * only showed when the two ranges had different maximum strengths.
 *
 * The cases run four strength ladders, because the bug only showed when the
 * opponents above every hero were a large part of the range: one where the
 * heroes are on top, one where heroes straddle the opponent range, one where
 * every opponent is stronger than every hero, and one where a single hero is
 * blocked by all but one opponent, so its compatible mass is one opponent's
 * reach against a whole range of scale. That last ladder exists to measure the
 * error the scale-relative tolerance permits on a thin combo.
 *
 * The weights are thirds and sevenths on purpose: unlike the benchmark's
 * dyadic weights, these are not exactly representable, so the test compares
 * with a tolerance instead of expecting the re-associated sum to be identical
 * bit for bit.
 *
 * Two cases at five and six cards add the shapes only the four-card residue
 * test had: repeated opponent masks carrying different reaches, and hands
 * blocked by a non-empty dead card. Three more run at the 2,000-combo size the
 * sparse gate uses, where the table fills to half its capacity and each hero
 * sums the subsets over the whole opponent range. The last case pins the
 * static sweep_table_fits() boundary through the public entry point, at the
 * largest range the subset table holds and one opponent past it.
 */

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/solver/pe_showdown.h>
#include <poker_eval/solver/pe_vector.h>

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static int g_failures;

/* Worst residues seen, printed on success: CSR is exact in real arithmetic but
 * re-associates the sum, so the report has to carry what the last bits did. */
static double g_worst_mass;
static double g_worst_mass_scale;
static double g_worst_value;
static double g_worst_value_scale;
static double g_worst_rel;
static double g_worst_rel_mass;
/* The thin-mass ladder reports apart from the worst case overall: its combo is
 * where the scale-relative bound is at its loosest, so its error and the error
 * the bound would allow there are printed together. */
static double g_thin_mass;
static double g_thin_rel;
static double g_thin_allowed;

#define CHECK(cond, ...)                                                    \
    do                                                                      \
    {                                                                       \
        if (!(cond))                                                        \
        {                                                                   \
            fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__);          \
            fprintf(stderr, __VA_ARGS__);                                   \
            fputc('\n', stderr);                                            \
            ++g_failures;                                                   \
        }                                                                   \
    } while (0)

static uint64_t g_rng = 0x9e3779b97f4a7c15ull;

static uint32_t next32(void)
{
    g_rng = g_rng * 6364136223846793005ull + 1442695040888963407ull;
    return (uint32_t)(g_rng >> 33);
}

/* A six- or five-card hand whose cards are all absent from `used`. */
static mask_t random_hand(mask_t used, unsigned hole_cards)
{
    mask_t mask = 0;
    unsigned need = hole_cards;

    while (need > 0u)
    {
        int card = (int)(next32() % 52u);
        if (mask_is_set(used, card) || mask_is_set(mask, card))
            continue;
        mask = mask_set(mask, card);
        --need;
    }
    return mask;
}

/* The first card of a hand, or -1 when it is empty. */
static int first_card(mask_t hand)
{
    int card;

    for (card = 0; card < 52; ++card)
        if (mask_is_set(hand, card))
            return card;
    return -1;
}

static double thirds(unsigned index)
{
    switch (index % 7u)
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
        return 3.0 / 7.0;
    case 5u:
        return 5.0 / 7.0;
    default:
        return 1.0;
    }
}

/* Strength ladders.  The tail the sweep used to drop is the set of opponents
 * above every hero, so the interesting cases are the ones where that set is
 * large: LADDER_HEROES_ABOVE fills the table as the walk reaches it,
 * LADDER_OPPONENTS_ABOVE makes the whole opponent range a tail, and
 * LADDER_MIXED has heroes both above and below the opponent range. */
#define LADDER_MIXED 0
#define LADDER_HEROES_ABOVE 1
#define LADDER_OPPONENTS_ABOVE 2
#define LADDER_THIN_MASS 3
/* LADDER_BLOCKED keeps the mixed ladder and adds the shapes only the four-card
   cases had: repeated opponent masks and a non-empty dead card. */
#define LADDER_BLOCKED 4
/* All strengths equal: one tie group holding the whole opponent range, the
   worst case for the equal-strength table and its inclusion-exclusion. */
#define LADDER_ALL_EQUAL 5
/* Two large tie groups of about half the range each, so the equal table is
   rebuilt and reset more than once at production scale. */
#define LADDER_TWO_BIG_TIES 6

/* A hand of `hole_cards` cards that holds the card in `dead_mask`, so the sweep
   has to drop it. */
static mask_t blocked_hand(mask_t dead_mask, unsigned hole_cards)
{
    return mask_set(random_hand(dead_mask, hole_cards - 1u),
                    first_card(dead_mask));
}

/* One case: `hero_n` heroes against `opp_n` opponents of the same width. */
static void run_case(unsigned hole_cards, size_t hero_n, size_t opp_n,
                     int ladder)
{
    mask_t dead_cards = 0;
    mask_t *hero_masks = (mask_t *)calloc(hero_n, sizeof(*hero_masks));
    mask_t *opp_masks = (mask_t *)calloc(opp_n, sizeof(*opp_masks));
    int64_t *hero_strength = (int64_t *)calloc(hero_n, sizeof(*hero_strength));
    int64_t *opp_strength = (int64_t *)calloc(opp_n, sizeof(*opp_strength));
    double *opp_reach = (double *)calloc(opp_n, sizeof(*opp_reach));
    double *mass = (double *)calloc(hero_n, sizeof(*mass));
    pe_value_vec_t sweep = {0};
    pe_value_vec_t pairwise = {0};
    pe_showdown_path_t path = PE_SHOWDOWN_PATH_NONE;
    size_t i;
    size_t j;
    /* 2^holes - 1: the nonempty subsets the values are summed over, so the
       value tolerance scales the opponent mass by that count. */
    unsigned subsets = (1u << hole_cards) - 1u;
    const double pot = 63.0;
    double case_worst_rel = 0.0;
    double case_worst_rel_mass = 0.0;
    double case_worst_allowed = 0.0;

    for (i = 0; i < hero_n; ++i)
        hero_masks[i] = random_hand(0, hole_cards);
    for (i = 0; i < opp_n; ++i)
    {
        opp_masks[i] = random_hand(0, hole_cards);
        opp_reach[i] = thirds((unsigned)i + 3u);
    }
    if (ladder == LADDER_THIN_MASS)
    {
        /* Give hero 0 a compatible mass of one opponent's reach: every other
         * opponent carries one of its cards, so only opponent 0 can be
         * disjoint from it. The tolerance is measured against the whole
         * range, which is two orders of magnitude larger than that mass. */
        int blocker = first_card(hero_masks[0]);
        mask_t blocker_mask = mask_set(0, blocker);

        for (i = 0; i < opp_n; ++i)
        {
            if (i == 0)
                opp_masks[i] = random_hand(hero_masks[0], hole_cards);
            else
                opp_masks[i] = mask_set(
                    random_hand(blocker_mask, hole_cards - 1u), blocker);
        }
    }
    if (ladder == LADDER_BLOCKED)
    {
        /* One opponent in four holds the dead card, and from the halfway point
           on one in five repeats an earlier mask at its own reach: a table
           keyed on the mask instead of adding each entry, or one that ignored
           `dead`, moves the mass here. Hero 0 is blocked too, so the exact
           zero a dead card forces is never left unmeasured. */
        dead_cards = mask_set(0, 51);
        for (i = 0; i < opp_n; i += 4u)
            opp_masks[i] = blocked_hand(dead_cards, hole_cards);
        for (i = opp_n / 2u; i < opp_n; i += 5u)
            opp_masks[i] = opp_masks[i / 2u];
        hero_masks[0] = blocked_hand(dead_cards, hole_cards);
    }
    for (i = 0; i < opp_n; ++i)
    {
        if (ladder == LADDER_ALL_EQUAL)
            opp_strength[i] = 0;
        else if (ladder == LADDER_TWO_BIG_TIES)
            opp_strength[i] = (i < opp_n / 2u) ? 0 : 1000;
        else
            opp_strength[i] = ladder == LADDER_OPPONENTS_ABOVE
                                  ? (int64_t)(i % 17u) * 1000 + 50000
                                  : (int64_t)(i % 17u) * 1000 +
                                        (int64_t)(i % 5u);
    }
    for (i = 0; i < hero_n; ++i)
    {
        if (ladder == LADDER_ALL_EQUAL)
            hero_strength[i] = 0;
        else if (ladder == LADDER_TWO_BIG_TIES)
            hero_strength[i] = (i < hero_n / 2u) ? 0 : 1000;
        else
            hero_strength[i] = ladder == LADDER_HEROES_ABOVE
                                   ? (int64_t)(i % 13u) * 1100 + 90000
                                   : (int64_t)(i % 13u) * 1100;
    }

    CHECK(pe_vec_alloc(&sweep, hero_n) == PE_SOLVER_OK, "sweep alloc");
    CHECK(pe_vec_alloc(&pairwise, hero_n) == PE_SOLVER_OK, "pairwise alloc");
    CHECK(pe_showdown_wide_mass(hero_masks, hero_strength, hero_n, opp_masks,
                                opp_strength, opp_reach, opp_n, dead_cards,
                                pot, hole_cards, &sweep, mass, &path) ==
              PE_SOLVER_OK,
          "wide sweep failed for %zu heroes / %zu opponents", hero_n, opp_n);
    CHECK(pe_showdown_vector_pairwise(hero_masks, hero_strength, hero_n,
                                      opp_masks, opp_strength, opp_reach, opp_n,
                                      dead_cards, pot,
                                      &pairwise) == PE_SOLVER_OK,
          "pairwise oracle failed");

    for (i = 0; i < hero_n; ++i)
    {
        double expected = 0.0;
        double scale = 0.0;
        double mass_scale;
        double value_scale;
        double dm;
        double dv;

        for (j = 0; j < opp_n; ++j)
        {
            double reach =
                (opp_masks[j] & dead_cards) == 0 ? opp_reach[j] : 0.0;

            scale += reach;
            if ((hero_masks[i] & opp_masks[j]) == 0)
                expected += reach;
        }
        /* A hero blocked by the dead card is priced at zero by both paths. */
        if ((hero_masks[i] & dead_cards) != 0)
            expected = 0.0;
        mass_scale = 1.0 + scale;
        value_scale = 1.0 + pot * scale * (double)subsets;
        dm = fabs(mass[i] - expected);
        dv = fabs(sweep.v[i] - pairwise.v[i]);

        if (dm > g_worst_mass)
        {
            g_worst_mass = dm;
            g_worst_mass_scale = dm / mass_scale;
        }
        if (dv > g_worst_value)
        {
            g_worst_value = dv;
            g_worst_value_scale = dv / value_scale;
        }
        if (ladder == LADDER_THIN_MASS && i == 0u)
            CHECK(fabs(expected - 1.0 / 7.0) <= 1e-12,
                  "thin ladder: hero 0 mass %.17g is not one opponent's "
                  "reach", expected);
        if (expected > 0.0)
        {
            double relative = dm / expected;

            if (relative > case_worst_rel)
            {
                case_worst_rel = relative;
                case_worst_rel_mass = expected;
                case_worst_allowed = 1e-9 * mass_scale;
            }
            if (relative > g_worst_rel)
            {
                g_worst_rel = relative;
                g_worst_rel_mass = expected;
            }
        }
        CHECK(dm <= 1e-9 * mass_scale,
              "%u holes, hero %zu: sweep mass %.17g, pairwise %.17g",
              hole_cards, i, mass[i], expected);
        CHECK(dv <= 1e-9 * value_scale,
              "%u holes, hero %zu: sweep value %.17g, pairwise %.17g",
              hole_cards, i, sweep.v[i], pairwise.v[i]);
    }
    /* A hero blocked by the dead card is the one place both outputs are exact
       rather than bounded, so every blocked hero is pinned, not its first. */
    if (ladder == LADDER_BLOCKED)
        for (i = 0; i < hero_n; ++i)
            if ((hero_masks[i] & dead_cards) != 0)
                CHECK(mass[i] == 0.0 && sweep.v[i] == 0.0,
                      "%u holes, hero %zu blocked by the dead card: mass "
                      "%.17g, value %.17g",
                      hole_cards, i, mass[i], sweep.v[i]);
    CHECK(path == (hole_cards == 4u ? PE_SHOWDOWN_PATH_PLO4
                                    : PE_SHOWDOWN_PATH_PLO_WIDE),
          "%u holes reported path %d", hole_cards, (int)path);

    /* A thin combo is where the scale-relative tolerance is at its loosest:
     * 1e-9 of the range allows 1.4e-7 on a mass of 1/7. Measured, the worst
     * thin combo sits at 9.7e-15 on both builds, so the ladder locks that
     * rather than leaving it a printed number. */
    if (ladder == LADDER_THIN_MASS)
    {
        CHECK(case_worst_rel <= 1e-12,
              "%u holes thin ladder: per-combo relative error %.3g at mass "
              "%.17g exceeds 1e-12", hole_cards, case_worst_rel,
              case_worst_rel_mass);
        if (case_worst_rel > g_thin_rel)
        {
            g_thin_rel = case_worst_rel;
            g_thin_mass = case_worst_rel_mass;
            g_thin_allowed = case_worst_allowed / case_worst_rel_mass;
        }
    }

    pe_vec_free(&sweep);
    pe_vec_free(&pairwise);
    free(mass);
    free(opp_reach);
    free(opp_strength);
    free(hero_strength);
    free(opp_masks);
    free(hero_masks);
}

/* sweep_table_fits() is static, so its boundary is pinned through the public
   entry point. The probe needs the 2^20-slot table at or below a 0.5 load
   factor, which holds entries * 2^holes <= 2^19; at six cards, the tightest
   width, that is 2^19 / 2^holes opponents. The largest range that fits must
   still be priced, and one opponent more must be refused rather than filled
   past capacity. */
static void test_table_fit_boundary(void)
{
    enum { HOLE = 6, LIMIT = (1 << 19) >> HOLE, HERO_N = 2 };
    double subsets = (double)((1u << HOLE) - 1u);
    mask_t *hero_masks = (mask_t *)calloc(HERO_N, sizeof(*hero_masks));
    mask_t *opp_masks =
        (mask_t *)calloc((size_t)LIMIT + 1u, sizeof(*opp_masks));
    int64_t *hero_strength = (int64_t *)calloc(HERO_N, sizeof(*hero_strength));
    int64_t *opp_strength =
        (int64_t *)calloc((size_t)LIMIT + 1u, sizeof(*opp_strength));
    double *opp_reach =
        (double *)calloc((size_t)LIMIT + 1u, sizeof(*opp_reach));
    double *mass = (double *)calloc(HERO_N, sizeof(*mass));
    pe_value_vec_t sweep = {0};
    pe_value_vec_t pairwise = {0};
    double total_reach = 0.0;
    size_t i;

    for (i = 0; i < HERO_N; ++i)
    {
        hero_masks[i] = random_hand(0, HOLE);
        hero_strength[i] = (int64_t)(i % 13u) * 1100;
    }
    for (i = 0; i <= (size_t)LIMIT; ++i)
    {
        opp_masks[i] = random_hand(0, HOLE);
        opp_strength[i] = (int64_t)(i % 37u);
        opp_reach[i] = thirds((unsigned)i);
        total_reach += opp_reach[i];
    }
    CHECK(pe_vec_alloc(&sweep, HERO_N) == PE_SOLVER_OK, "sweep alloc");
    CHECK(pe_vec_alloc(&pairwise, HERO_N) == PE_SOLVER_OK, "pairwise alloc");

    CHECK(pe_showdown_wide_mass(hero_masks, hero_strength, HERO_N, opp_masks,
                                opp_strength, opp_reach, (size_t)LIMIT + 1u, 0,
                                63.0, HOLE, &sweep, mass, NULL) ==
              PE_SOLVER_ERR_INVALID_CONFIG,
          "a range of %d six-card opponents was accepted", LIMIT + 1);

    CHECK(pe_showdown_wide_mass(hero_masks, hero_strength, HERO_N, opp_masks,
                                opp_strength, opp_reach, (size_t)LIMIT, 0, 63.0,
                                HOLE, &sweep, mass, NULL) == PE_SOLVER_OK,
          "the largest six-card range that fits was refused");
    CHECK(pe_showdown_vector_pairwise(hero_masks, hero_strength, HERO_N,
                                      opp_masks, opp_strength, opp_reach,
                                      (size_t)LIMIT, 0, 63.0,
                                      &pairwise) == PE_SOLVER_OK,
          "pairwise oracle failed at the table limit");
    for (i = 0; i < HERO_N; ++i)
        CHECK(fabs(sweep.v[i] - pairwise.v[i]) <=
                  1e-9 * (1.0 + 63.0 * subsets * total_reach),
              "table-limit hero %zu: sweep value %.17g, pairwise %.17g", i,
              sweep.v[i], pairwise.v[i]);

    pe_vec_free(&sweep);
    pe_vec_free(&pairwise);
    free(mass);
    free(opp_reach);
    free(opp_strength);
    free(hero_strength);
    free(opp_masks);
    free(hero_masks);
}

int main(void)
{
    clock_t start = clock();

    run_case(6u, 33, 38, LADDER_MIXED);
    run_case(6u, 38, 33, LADDER_HEROES_ABOVE);
    run_case(6u, 60, 60, LADDER_MIXED);
    run_case(6u, 33, 38, LADDER_OPPONENTS_ABOVE);
    run_case(6u, 33, 38, LADDER_THIN_MASS);
    run_case(5u, 34, 41, LADDER_THIN_MASS);
    run_case(5u, 34, 41, LADDER_MIXED);
    run_case(5u, 41, 34, LADDER_HEROES_ABOVE);
    run_case(5u, 34, 41, LADDER_OPPONENTS_ABOVE);
    run_case(4u, 40, 40, LADDER_MIXED);
    /* The four-card turn at 512 combos is the configuration the tail moved
       outside these unit cases; test_wide_sweep is what pins it here, as a
       whole opponent range above every hero. */
    run_case(4u, 40, 40, LADDER_OPPONENTS_ABOVE);
    run_case(4u, 24, 40, LADDER_OPPONENTS_ABOVE);
    /* Appended after the cases whose printed residues the guide quotes, so
       those fixtures keep drawing the same sequence. */
    run_case(6u, 33, 38, LADDER_BLOCKED);
    run_case(5u, 34, 41, LADDER_BLOCKED);
    /* The sizes the sparse gate runs at, where the accumulator has to be right:
       the opponent table fills to about half its capacity and each hero sums
       2^holes - 1 subsets over 2,000 opponent entries instead of 40. */
    run_case(6u, 2000, 2000, LADDER_MIXED);
    run_case(5u, 2000, 2000, LADDER_MIXED);
    run_case(6u, 2000, 2000, LADDER_OPPONENTS_ABOVE);
    /* Adversarial equality chains at production scale: one tie group holding
       the whole opponent range, then two large groups rebuilt mid-sweep. */
    run_case(6u, 2000, 2000, LADDER_ALL_EQUAL);
    run_case(5u, 2000, 2000, LADDER_ALL_EQUAL);
    run_case(6u, 2000, 2000, LADDER_TWO_BIG_TIES);
    run_case(5u, 2000, 2000, LADDER_TWO_BIG_TIES);
    test_table_fit_boundary();

    if (g_failures != 0)
    {
        fprintf(stderr, "%d check(s) failed\n", g_failures);
        return 1;
    }
    printf("test_wide_sweep: ok (mass %.3g abs / %.3g of scale, value %.3g abs"
           " / %.3g of scale, per-combo relative %.3g at mass %.6g, thin combo"
           " %.3g at mass %.6g whose allowed relative error is %.3g)\n",
           g_worst_mass, g_worst_mass_scale, g_worst_value, g_worst_value_scale,
           g_worst_rel, g_worst_rel_mass, g_thin_rel, g_thin_mass,
           g_thin_allowed);
    printf("test_wide_sweep: runtime %.3f s\n",
           (double)(clock() - start) / (double)CLOCKS_PER_SEC);
    return 0;
}
