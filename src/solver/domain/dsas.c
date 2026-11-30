/* Sparse subset-moment algebra for issue #358. */

#include <poker_eval/solver/pe_dsas.h>

#include <float.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#define PE_DSAS_CARD_MASK ((UINT64_C(1) << 52u) - UINT64_C(1))

typedef struct pe_dsas_moment_map_t {
    size_t capacity;
    size_t entry_capacity;
    size_t count;
    uint64_t *keys;
    uint64_t *dense_keys;
    long double *values;
    uint8_t *occupied;
} pe_dsas_moment_map_t;

static uint64_t mix64(uint64_t x)
{
    x ^= x >> 30u;
    x *= UINT64_C(0xBF58476D1CE4E5B9);
    x ^= x >> 27u;
    x *= UINT64_C(0x94D049BB133111EB);
    x ^= x >> 31u;
    return x;
}

static unsigned popcount64(uint64_t mask)
{
    unsigned count = 0u;
    while (mask != 0u)
    {
        mask &= mask - 1u;
        ++count;
    }
    return count;
}

static int make_capacity(size_t max_insertions, size_t *out_capacity)
{
    size_t target;
    size_t capacity = 8u;
    if (!out_capacity || max_insertions > SIZE_MAX / 2u)
        return -1;
    target = max_insertions * 2u;
    while (capacity < target)
    {
        if (capacity > SIZE_MAX / 2u)
            return -1;
        capacity *= 2u;
    }
    if (capacity > SIZE_MAX / sizeof(uint64_t) ||
        capacity > SIZE_MAX / sizeof(long double))
        return -1;
    *out_capacity = capacity;
    return 0;
}

static int map_init(pe_dsas_moment_map_t *map, size_t capacity,
                    size_t entry_capacity)
{
    if (!map || capacity == 0u ||
        entry_capacity > SIZE_MAX / sizeof(uint64_t))
        return -1;
    memset(map, 0, sizeof(*map));
    map->keys = (uint64_t *)malloc(capacity * sizeof(uint64_t));
    map->dense_keys = entry_capacity
        ? (uint64_t *)malloc(entry_capacity * sizeof(uint64_t)) : NULL;
    map->values = (long double *)calloc(capacity, sizeof(long double));
    map->occupied = (uint8_t *)calloc(capacity, sizeof(uint8_t));
    if (!map->keys || (entry_capacity && !map->dense_keys) ||
        !map->values || !map->occupied)
    {
        free(map->keys);
        free(map->dense_keys);
        free(map->values);
        free(map->occupied);
        memset(map, 0, sizeof(*map));
        return -1;
    }
    map->capacity = capacity;
    map->entry_capacity = entry_capacity;
    return 0;
}

static void map_destroy(pe_dsas_moment_map_t *map)
{
    if (!map)
        return;
    free(map->keys);
    free(map->dense_keys);
    free(map->values);
    free(map->occupied);
    memset(map, 0, sizeof(*map));
}

static int map_add(pe_dsas_moment_map_t *map, uint64_t key,
                   long double weight)
{
    size_t index = (size_t)(mix64(key) & (uint64_t)(map->capacity - 1u));
    size_t probes;
    for (probes = 0u; probes < map->capacity; ++probes)
    {
        if (!map->occupied[index])
        {
            if (map->count >= map->entry_capacity)
                return -1;
            map->occupied[index] = 1u;
            map->keys[index] = key;
            map->dense_keys[map->count] = key;
            map->values[index] = weight;
            ++map->count;
            return isfinite(map->values[index]) ? 0 : -1;
        }
        if (map->keys[index] == key)
        {
            map->values[index] += weight;
            return isfinite(map->values[index]) ? 0 : -1;
        }
        index = (index + 1u) & (map->capacity - 1u);
    }
    return -1;
}

static int map_get(const pe_dsas_moment_map_t *map, uint64_t key,
                   long double *out_value)
{
    size_t index = (size_t)(mix64(key) & (uint64_t)(map->capacity - 1u));
    size_t probes;
    for (probes = 0u; probes < map->capacity; ++probes)
    {
        if (!map->occupied[index])
            return 0;
        if (map->keys[index] == key)
        {
            *out_value = map->values[index];
            return 1;
        }
        index = (index + 1u) & (map->capacity - 1u);
    }
    return 0;
}

static int validate_range(const pe_dsas_weighted_hand_t *range, size_t count,
                          unsigned hand_size, uint64_t unavailable)
{
    size_t i;
    if (count != 0u && !range)
        return -1;
    for (i = 0u; i < count; ++i)
    {
        if ((range[i].card_mask & ~PE_DSAS_CARD_MASK) != 0u ||
            popcount64(range[i].card_mask) != hand_size ||
            (range[i].card_mask & unavailable) != 0u ||
            !isfinite(range[i].weight) || range[i].weight < 0.0)
            return -1;
    }
    return 0;
}

static int build_moments(pe_dsas_moment_map_t *map,
                         const pe_dsas_weighted_hand_t *range, size_t count,
                         unsigned hand_size)
{
    size_t i;
    for (i = 0u; i < count; ++i)
    {
        uint64_t subset = range[i].card_mask;
        for (;;)
        {
            if (map_add(map, subset, (long double)range[i].weight) != 0)
                return -1;
            if (subset == 0u)
                break;
            subset = (subset - 1u) & range[i].card_mask;
        }
    }
    (void)hand_size;
    return 0;
}

static int disjoint_moment(const pe_dsas_moment_map_t *map, uint64_t subset,
                           uint64_t hero, long double *out)
{
    uint64_t excluded = hero;
    long double sum = 0.0L;
    for (;;)
    {
        long double moment;
        if (map_get(map, subset | excluded, &moment))
        {
            if (popcount64(excluded) & 1u)
                sum -= moment;
            else
                sum += moment;
        }
        if (excluded == 0u)
            break;
        excluded = (excluded - 1u) & hero;
    }
    if (!isfinite(sum))
        return -1;
    *out = sum;
    return 0;
}

static int checked_u64_product(uint64_t a, uint64_t b, uint64_t *out)
{
    if (a != 0u && b > UINT64_MAX / a)
        return -1;
    *out = a * b;
    return 0;
}

int pe_dsas_three_player_compatible_mass(
    const pe_dsas_mass_config_t *config,
    const pe_dsas_weighted_hand_t *hero_range, size_t hero_count,
    const pe_dsas_weighted_hand_t *opponent_b_range, size_t opponent_b_count,
    const pe_dsas_weighted_hand_t *opponent_c_range, size_t opponent_c_count,
    double *out_joint_mass,
    pe_dsas_mass_report_t *out_report)
{
    pe_dsas_moment_map_t b_moments = {0};
    pe_dsas_moment_map_t c_moments = {0};
    pe_dsas_mass_report_t report = {0};
    double *temporary = NULL;
    size_t subsets_per_hand;
    size_t b_insertions;
    size_t c_insertions;
    size_t b_capacity;
    size_t c_capacity;
    size_t i;
    size_t common_count = 0u;
    size_t active_hero_count = 0u;
    uint64_t query_bound;
    int result = -1;

    if (!config || config->private_cards_per_hand < 2u ||
        config->private_cards_per_hand > 6u ||
        (config->unavailable_cards & ~PE_DSAS_CARD_MASK) != 0u ||
        config->max_subset_insertions == 0u ||
        (hero_count != 0u && (!hero_range || !out_joint_mass)) ||
        validate_range(hero_range, hero_count,
                       config->private_cards_per_hand,
                       config->unavailable_cards) != 0 ||
        validate_range(opponent_b_range, opponent_b_count,
                       config->private_cards_per_hand,
                       config->unavailable_cards) != 0 ||
        validate_range(opponent_c_range, opponent_c_count,
                       config->private_cards_per_hand,
                       config->unavailable_cards) != 0)
        return -1;

    subsets_per_hand = (size_t)1u << config->private_cards_per_hand;
    if (opponent_b_count > SIZE_MAX / subsets_per_hand ||
        opponent_c_count > SIZE_MAX / subsets_per_hand)
        return -1;
    b_insertions = opponent_b_count * subsets_per_hand;
    c_insertions = opponent_c_count * subsets_per_hand;
    if (b_insertions > SIZE_MAX - c_insertions ||
        b_insertions + c_insertions > config->max_subset_insertions ||
        make_capacity(b_insertions, &b_capacity) != 0 ||
        make_capacity(c_insertions, &c_capacity) != 0)
        return -1;
    if (map_init(&b_moments, b_capacity, b_insertions) != 0 ||
        map_init(&c_moments, c_capacity, c_insertions) != 0)
        goto cleanup;
    if (build_moments(&b_moments, opponent_b_range, opponent_b_count,
                      config->private_cards_per_hand) != 0 ||
        build_moments(&c_moments, opponent_c_range, opponent_c_count,
                      config->private_cards_per_hand) != 0)
        goto cleanup;
    report.subset_insertions = (uint64_t)(b_insertions + c_insertions);
    for (i = 0u; i < hero_count; ++i)
        if (hero_range[i].weight > 0.0)
            ++active_hero_count;
    {
        size_t table_stride = sizeof(uint64_t) + sizeof(long double) +
                              sizeof(uint8_t);
        size_t b_bytes;
        size_t c_bytes;
        if (b_moments.capacity > SIZE_MAX / table_stride ||
            c_moments.capacity > SIZE_MAX / table_stride ||
            b_moments.entry_capacity > SIZE_MAX / sizeof(uint64_t) ||
            c_moments.entry_capacity > SIZE_MAX / sizeof(uint64_t))
            goto cleanup;
        b_bytes = b_moments.capacity * table_stride +
                  b_moments.entry_capacity * sizeof(uint64_t);
        c_bytes = c_moments.capacity * table_stride +
                  c_moments.entry_capacity * sizeof(uint64_t);
        if (b_bytes < b_moments.capacity * table_stride ||
            c_bytes < c_moments.capacity * table_stride ||
            b_bytes > SIZE_MAX - c_bytes)
            goto cleanup;
        report.moment_table_bytes = b_bytes + c_bytes;
    }

    for (i = 0u; i < b_moments.count; ++i)
    {
        long double ignored;
        if (map_get(&c_moments, b_moments.dense_keys[i], &ignored))
            ++common_count;
    }
    report.common_subset_moments = (uint64_t)common_count;
    if (checked_u64_product((uint64_t)common_count,
                            (uint64_t)subsets_per_hand * 2u,
                            &query_bound) != 0 ||
        (uint64_t)b_moments.count > UINT64_MAX - query_bound)
        goto cleanup;
    query_bound += (uint64_t)b_moments.count;
    if (checked_u64_product((uint64_t)active_hero_count, query_bound,
                            &query_bound) != 0 ||
        query_bound > config->max_hero_subset_queries)
        goto cleanup;

    if (hero_count > SIZE_MAX / sizeof(double))
        goto cleanup;
    if (hero_count != 0u)
    {
        temporary = (double *)malloc(hero_count * sizeof(double));
        if (!temporary)
            goto cleanup;
    }

    for (size_t hero_index = 0u; hero_index < hero_count; ++hero_index)
    {
        uint64_t hero = hero_range[hero_index].card_mask;
        long double total = 0.0L;
        long double absolute_total = 0.0L;
        long double correction = 0.0L;
        if (!(hero_range[hero_index].weight > 0.0))
        {
            temporary[hero_index] = 0.0;
            continue;
        }
        report.hero_subset_queries += (uint64_t)b_moments.count;
        for (i = 0u; i < b_moments.count; ++i)
        {
            uint64_t subset = b_moments.dense_keys[i];
            long double moment_c;
            long double moment_b_disjoint;
            long double moment_c_disjoint;
            long double term;
            long double adjusted;
            long double next;
            if (!map_get(&c_moments, subset, &moment_c))
                continue;
            (void)moment_c;
            report.hero_subset_queries +=
                (uint64_t)subsets_per_hand * UINT64_C(2);
            if (disjoint_moment(&b_moments, subset, hero,
                                &moment_b_disjoint) != 0 ||
                disjoint_moment(&c_moments, subset, hero,
                                &moment_c_disjoint) != 0)
                goto cleanup;
            term = moment_b_disjoint * moment_c_disjoint;
            absolute_total += fabsl(term);
            if (popcount64(subset) & 1u)
                term = -term;
            adjusted = term - correction;
            next = total + adjusted;
            correction = (next - total) - adjusted;
            total = next;
            if (!isfinite(total))
                goto cleanup;
        }
        if (!isfinite(absolute_total))
            goto cleanup;
        if (total < 0.0L)
        {
            long double residue_bound =
                64.0L * LDBL_EPSILON * (1.0L + absolute_total) *
                (1.0L + (long double)subsets_per_hand);
            if (total < -residue_bound)
                goto cleanup;
            total = 0.0L;
        }
        total *= (long double)hero_range[hero_index].weight;
        if (!isfinite(total) || total < 0.0L || total > (long double)DBL_MAX)
            goto cleanup;
        temporary[hero_index] = (double)total;
        if (!isfinite(temporary[hero_index]))
            goto cleanup;
    }

    for (i = 0u; i < hero_count; ++i)
        out_joint_mass[i] = temporary[i];
    if (out_report)
    {
        *out_report = report;
    }
    result = 0;

cleanup:
    free(temporary);
    map_destroy(&b_moments);
    map_destroy(&c_moments);
    return result;
}
