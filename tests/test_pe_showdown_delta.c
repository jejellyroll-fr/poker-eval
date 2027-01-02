/* Independent pairwise oracle for incremental fixed-board showdown updates. */

#include <poker_eval/solver/pe_showdown_delta.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

enum
{
    HERO_COUNT = 12,
    OPPONENT_COUNT = 24,
    DECK_CARDS = 32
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

static uint64_t next_random(uint64_t *state)
{
    uint64_t value = *state;
    value ^= value >> 12u;
    value ^= value << 25u;
    value ^= value >> 27u;
    *state = value;
    return value * UINT64_C(2685821657736338717);
}

static mask_t random_hand(uint64_t *state, unsigned hand_size)
{
    mask_t hand = 0;
    unsigned count = 0u;
    while (count < hand_size)
    {
        unsigned card = (unsigned)(next_random(state) % DECK_CARDS);
        mask_t bit = (mask_t)1u << card;
        if ((hand & bit) == 0u)
        {
            hand |= bit;
            ++count;
        }
    }
    return hand;
}

static void fill_hands(mask_t *masks, int64_t *strength, size_t count,
                       unsigned hand_size, uint64_t seed)
{
    size_t i;
    for (i = 0u; i < count; ++i)
    {
        int duplicate;
        do
        {
            size_t previous;
            masks[i] = random_hand(&seed, hand_size);
            duplicate = 0;
            for (previous = 0u; previous < i; ++previous)
                if (masks[previous] == masks[i])
                    duplicate = 1;
        } while (duplicate);
        strength[i] = (int64_t)((i * 37u + hand_size * 11u) % 31u);
    }
}

static void pairwise_oracle(const mask_t *hero_masks,
                            const int64_t *hero_strength,
                            const double *opponent_reach,
                            const mask_t *opponent_masks,
                            const int64_t *opponent_strength,
                            mask_t dead, double pot,
                            double *shares, double *masses)
{
    size_t hero;
    for (hero = 0u; hero < HERO_COUNT; ++hero)
    {
        long double share = 0.0L;
        long double mass = 0.0L;
        size_t opponent;
        for (opponent = 0u; opponent < OPPONENT_COUNT; ++opponent)
        {
            if ((hero_masks[hero] & dead) != 0u ||
                (opponent_masks[opponent] & dead) != 0u ||
                (hero_masks[hero] & opponent_masks[opponent]) != 0u)
                continue;
            mass += (long double)opponent_reach[opponent];
            if (hero_strength[hero] > opponent_strength[opponent])
                share += (long double)pot *
                         (long double)opponent_reach[opponent];
            else if (hero_strength[hero] == opponent_strength[opponent])
                share += (long double)pot * 0.5L *
                         (long double)opponent_reach[opponent];
        }
        shares[hero] = (double)share;
        masses[hero] = (double)mass;
    }
}

static int snapshot_matches_oracle(
    pe_showdown_delta_t *state, const mask_t *hero_masks,
    const int64_t *hero_strength, const double *reach,
    const mask_t *opponent_masks, const int64_t *opponent_strength,
    unsigned hand_size, mask_t dead, double pot,
    pe_showdown_delta_metrics_t *metrics_out)
{
    double expected_share[HERO_COUNT];
    double expected_mass[HERO_COUNT];
    double actual_share[HERO_COUNT];
    double actual_mass[HERO_COUNT];
    pe_showdown_delta_metrics_t metrics;
    size_t hero;
    pe_solver_status_t status;

    pairwise_oracle(hero_masks, hero_strength, reach, opponent_masks,
                    opponent_strength, dead, pot, expected_share,
                    expected_mass);
    status = pe_showdown_delta_snapshot(state, actual_share, HERO_COUNT,
                                        actual_mass, HERO_COUNT, &metrics);
    CHECK(status == PE_SOLVER_OK, "delta snapshot failed: %d", (int)status);
    if (status != PE_SOLVER_OK)
        return 0;

    for (hero = 0u; hero < HERO_COUNT; ++hero)
    {
        CHECK(isfinite(actual_share[hero]) && isfinite(actual_mass[hero]),
              "hero %zu returned a non-finite value", hero);
        CHECK(fabs(actual_share[hero] - expected_share[hero]) <=
                  metrics.max_share_error_bound + 1e-14,
              "hero %zu share %.17g differs from oracle %.17g (bound %.3g)",
              hero, actual_share[hero], expected_share[hero],
              metrics.max_share_error_bound);
        CHECK(fabs(actual_mass[hero] - expected_mass[hero]) <=
                  metrics.max_mass_error_bound + 1e-14,
              "hero %zu mass %.17g differs from oracle %.17g (bound %.3g)",
              hero, actual_mass[hero], expected_mass[hero],
              metrics.max_mass_error_bound);
    }
    if (metrics_out)
        *metrics_out = metrics;
    return 1;
}

static void run_update_fixture(unsigned hand_size)
{
    const mask_t dead = (mask_t)1u << 31u;
    const double pot = 3.25;
    mask_t hero_masks[HERO_COUNT];
    mask_t opponent_masks[OPPONENT_COUNT];
    int64_t hero_strength[HERO_COUNT];
    int64_t opponent_strength[OPPONENT_COUNT];
    double reach[OPPONENT_COUNT];
    double invalid_reach[OPPONENT_COUNT];
    pe_showdown_delta_config_t config = {0.25};
    pe_showdown_delta_metrics_t metrics;
    pe_showdown_delta_t *state = NULL;
    size_t i;
    pe_solver_status_t status;

    fill_hands(hero_masks, hero_strength, HERO_COUNT, hand_size,
               UINT64_C(0x5EED1234) + hand_size);
    fill_hands(opponent_masks, opponent_strength, OPPONENT_COUNT, hand_size,
               UINT64_C(0xC0FFEE) + hand_size);
    hero_masks[0] = 0u;
    opponent_masks[0] = 0u;
    for (i = 0u; i < hand_size; ++i)
    {
        hero_masks[0] |= (mask_t)1u << i;
        opponent_masks[0] |= (mask_t)1u << (hand_size + i);
    }
    hero_strength[0] = 100;
    opponent_strength[0] = 1;
    hero_strength[1] = 7;
    opponent_strength[1] = 7;
    for (i = 0u; i < OPPONENT_COUNT; ++i)
        reach[i] = i % 7u == 0u ? 0.0 : (double)((i * 5u) % 13u + 1u) / 13.0;
    reach[0] = 1.0 / 13.0;

    status = pe_showdown_delta_create(
        &state, hero_masks, hero_strength, HERO_COUNT, opponent_masks,
        opponent_strength, OPPONENT_COUNT, reach, dead, pot, hand_size,
        &config);
    CHECK(status == PE_SOLVER_OK, "%u-card delta create failed: %d",
          hand_size, (int)status);
    if (status != PE_SOLVER_OK)
        return;
    CHECK(snapshot_matches_oracle(state, hero_masks, hero_strength, reach,
                                  opponent_masks, opponent_strength,
                                  hand_size, dead, pot, &metrics),
          "%u-card initial state did not match pairwise oracle", hand_size);
    CHECK(metrics.rebuild_count == 1u && metrics.update_count == 0u,
          "%u-card initial metrics did not record one build", hand_size);

    /* Two signed changes below the configured density trigger the sparse path. */
    reach[1] += 0.125;
    reach[3] -= 0.0625;
    status = pe_showdown_delta_update(state, reach);
    CHECK(status == PE_SOLVER_OK, "%u-card sparse update failed", hand_size);
    CHECK(snapshot_matches_oracle(state, hero_masks, hero_strength, reach,
                                  opponent_masks, opponent_strength,
                                  hand_size, dead, pot, &metrics),
          "%u-card sparse update diverged from pairwise oracle", hand_size);
    CHECK(metrics.rebuilt_last_update == 0 &&
              metrics.changed_opponents_last_update == 2u,
          "%u-card sparse update selected the wrong path", hand_size);

    /* Dense changes cross the threshold and reset the accumulated error budget. */
    for (i = 0u; i < OPPONENT_COUNT * 2u / 3u; ++i)
        reach[i] = i % 2u == 0u ? reach[i] + 0.2 : 0.0;
    status = pe_showdown_delta_update(state, reach);
    CHECK(status == PE_SOLVER_OK, "%u-card dense rebuild failed", hand_size);
    CHECK(snapshot_matches_oracle(state, hero_masks, hero_strength, reach,
                                  opponent_masks, opponent_strength,
                                  hand_size, dead, pot, &metrics),
          "%u-card dense rebuild diverged from pairwise oracle", hand_size);
    CHECK(metrics.rebuilt_last_update == 1 && metrics.rebuild_count == 2u,
          "%u-card dense update did not rebuild the operator", hand_size);

    /* Repeated sparse updates exercise accumulated signed deltas and bounds. */
    for (unsigned round = 0u; round < 8u; ++round)
    {
        size_t first = (size_t)(round * 3u) % OPPONENT_COUNT;
        for (i = 0u; i < 3u; ++i)
        {
            size_t index = (first + i) % OPPONENT_COUNT;
            reach[index] = !(reach[index] > 0.0)
                               ? 1.0 / 19.0
                               : reach[index] * (round % 2u == 0u ? 0.75 : 1.125);
        }
        status = pe_showdown_delta_update(state, reach);
        CHECK(status == PE_SOLVER_OK,
              "%u-card signed update %u failed", hand_size, round);
        CHECK(snapshot_matches_oracle(state, hero_masks, hero_strength, reach,
                                      opponent_masks, opponent_strength,
                                      hand_size, dead, pot, &metrics),
              "%u-card signed update %u diverged from pairwise oracle",
              hand_size, round);
        CHECK(metrics.rebuilt_last_update == 0,
              "%u-card sparse update %u unexpectedly rebuilt", hand_size,
              round);
    }

    /* Rejected input must leave the last accepted reach vector untouched. */
    for (i = 0u; i < OPPONENT_COUNT; ++i)
        invalid_reach[i] = reach[i];
    invalid_reach[0] = -1.0;
    status = pe_showdown_delta_update(state, invalid_reach);
    CHECK(status == PE_SOLVER_ERR_INVALID_CONFIG,
          "%u-card negative reach was not rejected", hand_size);
    CHECK(snapshot_matches_oracle(state, hero_masks, hero_strength, reach,
                                  opponent_masks, opponent_strength,
                                  hand_size, dead, pot, NULL),
          "%u-card failed update mutated the delta state", hand_size);
    {
        pe_showdown_delta_t *fresh = NULL;
        pe_showdown_delta_metrics_t before, after, fresh_metrics;
        double share[HERO_COUNT], mass[HERO_COUNT];
        double fresh_share[HERO_COUNT], fresh_mass[HERO_COUNT];
        status = pe_showdown_delta_snapshot(state, share, HERO_COUNT, mass,
                                            HERO_COUNT, &before);
        CHECK(status == PE_SOLVER_OK, "pre-rebuild snapshot failed");
        status = pe_showdown_delta_rebuild(state);
        CHECK(status == PE_SOLVER_OK, "%u-card forced rebuild failed", hand_size);
        status = pe_showdown_delta_snapshot(state, share, HERO_COUNT, mass,
                                            HERO_COUNT, &after);
        CHECK(status == PE_SOLVER_OK, "post-rebuild snapshot failed");
        CHECK(after.rebuilt_last_update && after.changed_opponents_last_update == 0u &&
                  after.rebuild_count == before.rebuild_count + 1u &&
                  after.update_count == before.update_count + 1u,
              "%u-card forced rebuild metrics incorrect", hand_size);
        CHECK(snapshot_matches_oracle(state, hero_masks, hero_strength, reach,
                                      opponent_masks, opponent_strength,
                                      hand_size, dead, pot, NULL),
              "%u-card forced rebuild diverged from oracle", hand_size);
        status = pe_showdown_delta_create(&fresh, hero_masks, hero_strength, HERO_COUNT,
                                          opponent_masks, opponent_strength, OPPONENT_COUNT,
                                          reach, dead, pot, hand_size, &config);
        CHECK(status == PE_SOLVER_OK, "fresh canonical create failed");
        if (status == PE_SOLVER_OK)
        {
            status = pe_showdown_delta_snapshot(fresh, fresh_share, HERO_COUNT,
                                                fresh_mass, HERO_COUNT, &fresh_metrics);
            CHECK(status == PE_SOLVER_OK, "fresh canonical snapshot failed");
            if (status == PE_SOLVER_OK)
            {
                CHECK(memcmp(share, fresh_share, sizeof(share)) == 0 &&
                          memcmp(mass, fresh_mass, sizeof(mass)) == 0,
                      "%u-card restart differs from fresh sweep", hand_size);
                CHECK(after.max_share_error_bound == fresh_metrics.max_share_error_bound &&
                          after.max_mass_error_bound == fresh_metrics.max_mass_error_bound,
                      "%u-card restart did not reset error bounds", hand_size);
            }
        }
        pe_showdown_delta_destroy(fresh);
        CHECK(pe_showdown_delta_rebuild(NULL) == PE_SOLVER_ERR_NULL_ARGUMENT,
              "null rebuild was accepted");
    }
    pe_showdown_delta_destroy(state);
}

static void test_thin_mass_with_many_blocked_reaches(void)
{
    const unsigned hand_size = 4u;
    const mask_t dead = 0u;
    const double pot = 3.25;
    const mask_t hero_mask = (mask_t)0x0Fu;
    mask_t hero_masks[HERO_COUNT];
    mask_t opponent_masks[OPPONENT_COUNT];
    int64_t hero_strength[HERO_COUNT];
    int64_t opponent_strength[OPPONENT_COUNT];
    double reach[OPPONENT_COUNT];
    double expected_share[HERO_COUNT];
    double expected_mass[HERO_COUNT];
    double actual_share[HERO_COUNT];
    double actual_mass[HERO_COUNT];
    pe_showdown_delta_config_t config = {1.0};
    pe_showdown_delta_metrics_t metrics;
    pe_showdown_delta_t *state = NULL;
    uint64_t seed = UINT64_C(0x71A11);
    pe_solver_status_t status;
    size_t i;

    for (i = 0u; i < HERO_COUNT; ++i)
    {
        hero_masks[i] = hero_mask;
        hero_strength[i] = 20;
    }
    opponent_masks[0] = (mask_t)0xF0u;
    opponent_masks[1] = (mask_t)0xF00u;
    opponent_strength[0] = 20;
    opponent_strength[1] = 10;
    reach[0] = 1e-12;
    reach[1] = 2e-12;
    for (i = 2u; i < OPPONENT_COUNT; ++i)
    {
        int duplicate;
        do
        {
            size_t previous;
            opponent_masks[i] = random_hand(&seed, hand_size);
            duplicate = (opponent_masks[i] & hero_mask) == 0u;
            for (previous = 0u; previous < i; ++previous)
                if (opponent_masks[previous] == opponent_masks[i])
                    duplicate = 1;
        } while (duplicate);
        opponent_strength[i] = (int64_t)(i % 31u);
        reach[i] = 1.0;
    }

    status = pe_showdown_delta_create(
        &state, hero_masks, hero_strength, HERO_COUNT, opponent_masks,
        opponent_strength, OPPONENT_COUNT, reach, dead, pot, hand_size,
        &config);
    CHECK(status == PE_SOLVER_OK,
          "thin-mass fixture create failed: %d", (int)status);
    if (status != PE_SOLVER_OK)
        return;

    for (unsigned round = 0u; round < 32u; ++round)
    {
        reach[0] = round % 2u == 0u ? 1e-12 : 1e-14;
        reach[1] = round % 3u == 0u ? 0.0 : 2e-12;
        reach[2] = round % 2u == 0u ? 1.1 : 1.0;
        pairwise_oracle(hero_masks, hero_strength, reach, opponent_masks,
                        opponent_strength, dead, pot, expected_share,
                        expected_mass);
        status = pe_showdown_delta_update(state, reach);
        CHECK(status == PE_SOLVER_OK,
              "thin-mass update %u failed: %d", round, (int)status);
        if (status != PE_SOLVER_OK)
            break;
        status = pe_showdown_delta_snapshot(
            state, actual_share, HERO_COUNT, actual_mass, HERO_COUNT,
            &metrics);
        CHECK(status == PE_SOLVER_OK,
              "thin-mass snapshot %u failed: %d", round, (int)status);
        if (status != PE_SOLVER_OK)
            break;
        CHECK(expected_mass[0] > 0.0 && expected_mass[0] < 1e-9,
              "thin-mass oracle did not stay in the intended range");
        for (i = 0u; i < HERO_COUNT; ++i)
        {
            CHECK(fabs(actual_mass[i] - expected_mass[i]) <= 1e-14,
                  "thin hero %zu mass drifted by %.3g at update %u", i,
                  fabs(actual_mass[i] - expected_mass[i]), round);
            CHECK(fabs(actual_share[i] - expected_share[i]) <= 1e-14,
                  "thin hero %zu share drifted by %.3g at update %u", i,
                  fabs(actual_share[i] - expected_share[i]), round);
            CHECK(fabs(actual_mass[i] - expected_mass[i]) <=
                      metrics.max_mass_error_bound + 1e-14,
                  "thin hero %zu exceeded the reported mass bound", i);
            CHECK(fabs(actual_share[i] - expected_share[i]) <=
                      metrics.max_share_error_bound + 1e-14,
                  "thin hero %zu exceeded the reported share bound", i);
        }
    }
    pe_showdown_delta_destroy(state);
}

static void test_conditional_bounds(void)
{
    mask_t hero[] = {(mask_t)0xFu, (mask_t)0xF0u};
    mask_t opponents[] = {(mask_t)0xF0u, (mask_t)0xF00u, (mask_t)0xF000u};
    int64_t hero_strength[] = {2, 1}, opponent_strength[] = {1, 2, 3};
    double reach[] = {1., 2., 3.}, low[2], high[2];
    uint8_t defined[2];
    pe_showdown_delta_t *state = NULL;
    pe_showdown_delta_config_t config = {1.};
    pe_solver_status_t status = pe_showdown_delta_create(
        &state, hero, hero_strength, 2u, opponents, opponent_strength, 3u,
        reach, 0u, 6., 4u, &config);
    CHECK(status == PE_SOLVER_OK, "conditional fixture create failed");
    if (status != PE_SOLVER_OK) return;
    {
        pe_showdown_delta_metrics_t metrics;
        low[0] = -9.;
        CHECK(pe_showdown_delta_snapshot(state, low, 2u, low, 2u, &metrics) ==
                  PE_SOLVER_ERR_INVALID_CONFIG && low[0] == -9.,
              "overlapping snapshot outputs accepted or modified");
    }
    status = pe_showdown_delta_conditional_bounds(state, low, 2u, high, 2u,
                                                    defined, 2u);
    CHECK(status == PE_SOLVER_OK && defined[0] && defined[1],
          "positive mass was not certified");
    if (status != PE_SOLVER_OK || !defined[0] || !defined[1]) { pe_showdown_delta_destroy(state); return; }
    /* Hero 0 wins weight 1, ties weight 2, loses weight 3. */
    CHECK(low[0] <= 2. && high[0] >= 2. && high[0] - low[0] < 1e-4,
          "conditional interval did not enclose exact value");
    reach[0] = 2.; reach[1] = 1.; reach[2] = 1.;
    status = pe_showdown_delta_update(state, reach);
    CHECK(status == PE_SOLVER_OK, "sparse conditional update failed");
    status = pe_showdown_delta_conditional_bounds(state, low, 2u, high, 2u,
                                                    defined, 2u);
    CHECK(status == PE_SOLVER_OK && defined[0] && low[0] <= 3.75 && high[0] >= 3.75,
          "incremental conditional interval missed exact value");
    low[0] = -9.;
    CHECK(pe_showdown_delta_conditional_bounds(state, low, 2u, low, 2u,
              defined, 2u) == PE_SOLVER_ERR_INVALID_CONFIG && low[0] < 0.,
          "overlapping output accepted or modified");
    CHECK(pe_showdown_delta_conditional_bounds(state, low, 1u, high, 2u,
              defined, 2u) == PE_SOLVER_ERR_INVALID_CONFIG,
          "short output accepted");
    reach[0] = reach[1] = reach[2] = 1e-14;
    status = pe_showdown_delta_update(state, reach);
    CHECK(status == PE_SOLVER_OK, "thin conditional update failed");
    status = pe_showdown_delta_rebuild(state);
    CHECK(status == PE_SOLVER_OK, "thin conditional rebuild failed");
    status = pe_showdown_delta_conditional_bounds(state, low, 2u, high, 2u,
                                                    defined, 2u);
    CHECK(status == PE_SOLVER_OK && !defined[0] && fabs(low[0]) < 1e-12 &&
              fabs(high[0] - 6.) < 1e-12, "uncertain thin mass was certified");
    reach[0] = reach[1] = reach[2] = 0.;
    status = pe_showdown_delta_update(state, reach);
    CHECK(status == PE_SOLVER_OK, "zero reach update failed");
    status = pe_showdown_delta_conditional_bounds(state, low, 2u, high, 2u,
                                                    defined, 2u);
    CHECK(status == PE_SOLVER_OK && !defined[0] && !defined[1] &&
              fabs(low[0]) < 1e-12 && fabs(high[0] - 6.) < 1e-12,
          "zero mass was certified");
    pe_showdown_delta_destroy(state);
}

int main(void)
{
    unsigned hand_size;
    for (hand_size = 4u; hand_size <= 6u; ++hand_size)
        run_update_fixture(hand_size);
    test_thin_mass_with_many_blocked_reaches();
    test_conditional_bounds();

    if (failures != 0u)
    {
        fprintf(stderr, "test_pe_showdown_delta: %u failure(s)\n", failures);
        return 1;
    }
    puts("test_pe_showdown_delta: pairwise oracle passed for 4-6 cards");
    return 0;
}
