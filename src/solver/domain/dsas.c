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
    size_t element_size = sizeof(uint64_t);
    if (sizeof(long double) > element_size)
        element_size = sizeof(long double);
    if (capacity > SIZE_MAX / element_size)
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

static int report_add_u64(uint64_t *total, uint64_t value)
{
    if (*total > UINT64_MAX - value)
        return -1;
    *total += value;
    return 0;
}

static int accumulate_mass_call(const pe_dsas_mass_config_t *config,
                                const pe_dsas_weighted_hand_t *hero,
                                size_t hero_count,
                                const pe_dsas_weighted_hand_t *opponent_b,
                                size_t opponent_b_count,
                                const pe_dsas_weighted_hand_t *opponent_c,
                                size_t opponent_c_count, double *out_mass,
                                pe_dsas_mass_report_t *aggregate)
{
    pe_dsas_mass_config_t remaining = *config;
    pe_dsas_mass_report_t current = {0};
    size_t i;
    if (hero_count == 0u)
        return 0;
    if (opponent_b_count == 0u || opponent_c_count == 0u)
    {
        for (i = 0u; i < hero_count; ++i)
            out_mass[i] = 0.0;
        return 0;
    }
    if (aggregate->subset_insertions >= config->max_subset_insertions ||
        aggregate->hero_subset_queries >= config->max_hero_subset_queries)
        return -1;
    remaining.max_subset_insertions =
        config->max_subset_insertions -
        (size_t)aggregate->subset_insertions;
    remaining.max_hero_subset_queries =
        config->max_hero_subset_queries - aggregate->hero_subset_queries;
    if (pe_dsas_three_player_compatible_mass(
            &remaining, hero, hero_count, opponent_b, opponent_b_count,
            opponent_c, opponent_c_count, out_mass, &current) != 0)
        return -1;
    if (report_add_u64(&aggregate->subset_insertions,
                       current.subset_insertions) != 0 ||
        report_add_u64(&aggregate->common_subset_moments,
                       current.common_subset_moments) != 0 ||
        report_add_u64(&aggregate->hero_subset_queries,
                       current.hero_subset_queries) != 0)
        return -1;
    if (current.moment_table_bytes > aggregate->moment_table_bytes)
        aggregate->moment_table_bytes = current.moment_table_bytes;
    return 0;
}

static size_t filter_rank_range(
    const pe_dsas_ranked_weighted_hand_t *input, size_t count,
    int64_t hero_strength, int relation,
    pe_dsas_weighted_hand_t *output)
{
    size_t i;
    size_t written = 0u;
    for (i = 0u; i < count; ++i)
    {
        int matches = relation < 0
            ? input[i].strength < hero_strength
            : input[i].strength == hero_strength;
        if (matches)
        {
            output[written].card_mask = input[i].card_mask;
            output[written].weight = input[i].weight;
            ++written;
        }
    }
    return written;
}

static int ranked_ranges_valid(
    const pe_dsas_ranked_weighted_hand_t *hero_range, size_t hero_count,
    const pe_dsas_ranked_weighted_hand_t *opponent_b_range,
    size_t opponent_b_count,
    const pe_dsas_ranked_weighted_hand_t *opponent_c_range,
    size_t opponent_c_count)
{
    size_t i;
    for (i = 0u; i < hero_count; ++i)
        if (!isfinite(hero_range[i].weight) || hero_range[i].weight < 0.0)
            return 0;
    for (i = 0u; i < opponent_b_count; ++i)
        if (!isfinite(opponent_b_range[i].weight) ||
            opponent_b_range[i].weight < 0.0)
            return 0;
    for (i = 0u; i < opponent_c_count; ++i)
        if (!isfinite(opponent_c_range[i].weight) ||
            opponent_c_range[i].weight < 0.0)
            return 0;
    return 1;
}

#if defined(PE_DSAS_ENABLE_EXPERIMENTAL_RANK_GROUPING)
typedef struct
{
    int64_t strength;
    size_t hero_index;
} pe_dsas_hero_rank_index_t;

static int compare_hero_rank_index(const void *left, const void *right)
{
    const pe_dsas_hero_rank_index_t *a =
        (const pe_dsas_hero_rank_index_t *)left;
    const pe_dsas_hero_rank_index_t *b =
        (const pe_dsas_hero_rank_index_t *)right;
    if (a->strength < b->strength)
        return -1;
    if (a->strength > b->strength)
        return 1;
    if (a->hero_index < b->hero_index)
        return -1;
    if (a->hero_index > b->hero_index)
        return 1;
    return 0;
}
#endif

int pe_dsas_three_player_high_payoff(
    const pe_dsas_mass_config_t *config,
    const pe_dsas_ranked_weighted_hand_t *hero_range, size_t hero_count,
    const double *hero_investment,
    const pe_dsas_ranked_weighted_hand_t *opponent_b_range,
    size_t opponent_b_count,
    const pe_dsas_ranked_weighted_hand_t *opponent_c_range,
    size_t opponent_c_count, double pot,
    pe_dsas_payoff_t *out_payoffs,
    pe_dsas_mass_report_t *out_report)
{
    pe_dsas_weighted_hand_t *hero_all = NULL;
#if defined(PE_DSAS_ENABLE_EXPERIMENTAL_RANK_GROUPING)
    pe_dsas_weighted_hand_t *hero_group = NULL;
    size_t *hero_indices = NULL;
    pe_dsas_hero_rank_index_t *rank_index = NULL;
#endif
    pe_dsas_weighted_hand_t *b_all = NULL;
    pe_dsas_weighted_hand_t *c_all = NULL;
    pe_dsas_weighted_hand_t *b_less = NULL;
    pe_dsas_weighted_hand_t *b_equal = NULL;
    pe_dsas_weighted_hand_t *c_less = NULL;
    pe_dsas_weighted_hand_t *c_equal = NULL;
    double *compatible = NULL;
    double *win = NULL;
    double *tie_b = NULL;
    double *tie_c = NULL;
    double *tie_both = NULL;
    pe_dsas_payoff_t *temporary = NULL;
    pe_dsas_mass_report_t report = {0};
    size_t i;
    int result = -1;

    if (!config || config->private_cards_per_hand < 2u ||
        config->private_cards_per_hand > 6u ||
        (config->unavailable_cards & ~PE_DSAS_CARD_MASK) != 0u ||
        config->max_subset_insertions == 0u ||
        !isfinite(pot) || pot < 0.0 ||
        (hero_count != 0u && (!hero_range || !hero_investment ||
                              !out_payoffs)) ||
        (opponent_b_count != 0u && !opponent_b_range) ||
        (opponent_c_count != 0u && !opponent_c_range) ||
        !ranked_ranges_valid(hero_range, hero_count,
                             opponent_b_range, opponent_b_count,
                             opponent_c_range, opponent_c_count))
        return -1;
    for (i = 0u; i < hero_count; ++i)
        if (!isfinite(hero_investment[i]) || hero_investment[i] < 0.0)
            return -1;

    if (hero_count > SIZE_MAX / sizeof(*temporary) ||
        hero_count > SIZE_MAX / sizeof(*hero_all) ||
#if defined(PE_DSAS_ENABLE_EXPERIMENTAL_RANK_GROUPING)
        hero_count > SIZE_MAX / sizeof(*hero_indices) ||
        hero_count > SIZE_MAX / sizeof(*rank_index) ||
#endif
        hero_count > SIZE_MAX / sizeof(double) ||
        opponent_b_count > SIZE_MAX / sizeof(*b_all) ||
        opponent_c_count > SIZE_MAX / sizeof(*c_all))
        return -1;
    if (hero_count != 0u)
    {
        temporary = (pe_dsas_payoff_t *)calloc(hero_count, sizeof(*temporary));
        hero_all = (pe_dsas_weighted_hand_t *)malloc(
            hero_count * sizeof(*hero_all));
#if defined(PE_DSAS_ENABLE_EXPERIMENTAL_RANK_GROUPING)
        hero_group = (pe_dsas_weighted_hand_t *)malloc(
            hero_count * sizeof(*hero_group));
        hero_indices = (size_t *)malloc(hero_count * sizeof(*hero_indices));
        rank_index = (pe_dsas_hero_rank_index_t *)malloc(
            hero_count * sizeof(*rank_index));
#endif
        compatible = (double *)malloc(hero_count * sizeof(*compatible));
        win = (double *)malloc(hero_count * sizeof(*win));
        tie_b = (double *)malloc(hero_count * sizeof(*tie_b));
        tie_c = (double *)malloc(hero_count * sizeof(*tie_c));
        tie_both = (double *)malloc(hero_count * sizeof(*tie_both));
        b_less = opponent_b_count
            ? (pe_dsas_weighted_hand_t *)malloc(opponent_b_count * sizeof(*b_less))
            : NULL;
        b_equal = opponent_b_count
            ? (pe_dsas_weighted_hand_t *)malloc(opponent_b_count * sizeof(*b_equal))
            : NULL;
        c_less = opponent_c_count
            ? (pe_dsas_weighted_hand_t *)malloc(opponent_c_count * sizeof(*c_less))
            : NULL;
        c_equal = opponent_c_count
            ? (pe_dsas_weighted_hand_t *)malloc(opponent_c_count * sizeof(*c_equal))
            : NULL;
        if (!temporary || !hero_all ||
#if defined(PE_DSAS_ENABLE_EXPERIMENTAL_RANK_GROUPING)
            !hero_group || !hero_indices || !rank_index ||
#endif
            !compatible || !win || !tie_b || !tie_c || !tie_both ||
            (opponent_b_count &&
            (!b_less || !b_equal)) || (opponent_c_count &&
            (!c_less || !c_equal)))
            goto cleanup;
    }
    if (opponent_b_count)
    {
        b_all = (pe_dsas_weighted_hand_t *)malloc(
            opponent_b_count * sizeof(*b_all));
        if (!b_all)
            goto cleanup;
    }
    if (opponent_c_count)
    {
        c_all = (pe_dsas_weighted_hand_t *)malloc(
            opponent_c_count * sizeof(*c_all));
        if (!c_all)
            goto cleanup;
    }
    for (i = 0u; i < opponent_b_count; ++i)
    {
        b_all[i].card_mask = opponent_b_range[i].card_mask;
        b_all[i].weight = opponent_b_range[i].weight;
    }
    for (i = 0u; i < opponent_c_count; ++i)
    {
        c_all[i].card_mask = opponent_c_range[i].card_mask;
        c_all[i].weight = opponent_c_range[i].weight;
    }
    for (i = 0u; i < hero_count; ++i)
    {
        hero_all[i].card_mask = hero_range[i].card_mask;
        hero_all[i].weight = hero_range[i].weight;
    }
    if (validate_range(b_all, opponent_b_count,
                       config->private_cards_per_hand,
                       config->unavailable_cards) != 0 ||
        validate_range(c_all, opponent_c_count,
                       config->private_cards_per_hand,
                       config->unavailable_cards) != 0 ||
        validate_range(hero_all, hero_count,
                       config->private_cards_per_hand,
                       config->unavailable_cards) != 0)
        goto cleanup;
#if defined(PE_DSAS_ENABLE_EXPERIMENTAL_RANK_GROUPING)
    {
        size_t positive_count = 0u;
        size_t sorted_index = 0u;
        for (i = 0u; i < hero_count; ++i)
            if (hero_all[i].weight > 0.0)
            {
                rank_index[positive_count].strength = hero_range[i].strength;
                rank_index[positive_count].hero_index = i;
                ++positive_count;
            }
        qsort(rank_index, positive_count, sizeof(*rank_index),
              compare_hero_rank_index);
        while (sorted_index < positive_count)
        {
            size_t end_index = sorted_index + 1u;
            size_t group_count;
            size_t group_index;
            size_t b_less_count;
            size_t b_equal_count;
            size_t c_less_count;
            size_t c_equal_count;
            int64_t strength = rank_index[sorted_index].strength;
            while (end_index < positive_count &&
                   rank_index[end_index].strength == strength)
                ++end_index;
            group_count = end_index - sorted_index;
            for (group_index = 0u; group_index < group_count; ++group_index)
            {
                hero_indices[group_index] =
                    rank_index[sorted_index + group_index].hero_index;
                hero_group[group_index] = hero_all[hero_indices[group_index]];
            }
            b_less_count = filter_rank_range(
                opponent_b_range, opponent_b_count, strength, -1, b_less);
            b_equal_count = filter_rank_range(
                opponent_b_range, opponent_b_count, strength, 0, b_equal);
            c_less_count = filter_rank_range(
                opponent_c_range, opponent_c_count, strength, -1, c_less);
            c_equal_count = filter_rank_range(
                opponent_c_range, opponent_c_count, strength, 0, c_equal);
            if (accumulate_mass_call(config, hero_group, group_count,
                                     b_all, opponent_b_count,
                                     c_all, opponent_c_count, compatible,
                                     &report) != 0 ||
                accumulate_mass_call(config, hero_group, group_count,
                                     b_less, b_less_count,
                                     c_less, c_less_count, win, &report) != 0 ||
                accumulate_mass_call(config, hero_group, group_count,
                                     b_equal, b_equal_count,
                                     c_less, c_less_count, tie_b, &report) != 0 ||
                accumulate_mass_call(config, hero_group, group_count,
                                     b_less, b_less_count,
                                     c_equal, c_equal_count, tie_c, &report) != 0 ||
                accumulate_mass_call(config, hero_group, group_count,
                                     b_equal, b_equal_count,
                                     c_equal, c_equal_count, tie_both,
                                     &report) != 0)
                goto cleanup;
            for (group_index = 0u; group_index < group_count; ++group_index)
            {
                size_t hero_index = hero_indices[group_index];
                long double tie_mass = (long double)tie_b[group_index] +
                    (long double)tie_c[group_index] +
                    (long double)tie_both[group_index];
                long double share_mass = (long double)win[group_index] +
                    0.5L * ((long double)tie_b[group_index] +
                            (long double)tie_c[group_index]) +
                    (long double)tie_both[group_index] / 3.0L;
                long double gross = (long double)pot * share_mass;
                long double net = gross -
                    (long double)hero_investment[hero_index] *
                    (long double)compatible[group_index];
                if (!isfinite(tie_mass) || !isfinite(share_mass) ||
                    !isfinite(gross) || !isfinite(net) ||
                    tie_mass > (long double)DBL_MAX ||
                    gross > (long double)DBL_MAX ||
                    fabsl(net) > (long double)DBL_MAX)
                    goto cleanup;
                temporary[hero_index].compatible_mass =
                    compatible[group_index];
                temporary[hero_index].outright_win_mass = win[group_index];
                temporary[hero_index].tie_mass = (double)tie_mass;
                temporary[hero_index].gross_pot_share_mass = (double)gross;
                temporary[hero_index].net_payoff_mass = (double)net;
            }
            sorted_index = end_index;
        }
    }
#else
    for (i = 0u; i < hero_count; ++i)
    {
        size_t b_less_count;
        size_t b_equal_count;
        size_t c_less_count;
        size_t c_equal_count;
        if (!(hero_all[i].weight > 0.0))
            continue;
        b_less_count = filter_rank_range(opponent_b_range, opponent_b_count,
                                         hero_range[i].strength, -1, b_less);
        b_equal_count = filter_rank_range(opponent_b_range, opponent_b_count,
                                          hero_range[i].strength, 0, b_equal);
        c_less_count = filter_rank_range(opponent_c_range, opponent_c_count,
                                         hero_range[i].strength, -1, c_less);
        c_equal_count = filter_rank_range(opponent_c_range, opponent_c_count,
                                          hero_range[i].strength, 0, c_equal);
        if (accumulate_mass_call(config, &hero_all[i], 1u,
                                 b_all, opponent_b_count,
                                 c_all, opponent_c_count, compatible,
                                 &report) != 0 ||
            accumulate_mass_call(config, &hero_all[i], 1u,
                                 b_less, b_less_count,
                                 c_less, c_less_count, win, &report) != 0 ||
            accumulate_mass_call(config, &hero_all[i], 1u,
                                 b_equal, b_equal_count,
                                 c_less, c_less_count, tie_b, &report) != 0 ||
            accumulate_mass_call(config, &hero_all[i], 1u,
                                 b_less, b_less_count,
                                 c_equal, c_equal_count, tie_c, &report) != 0 ||
            accumulate_mass_call(config, &hero_all[i], 1u,
                                 b_equal, b_equal_count,
                                 c_equal, c_equal_count, tie_both,
                                 &report) != 0)
            goto cleanup;
        {
            long double tie_mass = (long double)tie_b[0] +
                (long double)tie_c[0] + (long double)tie_both[0];
            long double share_mass = (long double)win[0] +
                0.5L * ((long double)tie_b[0] + (long double)tie_c[0]) +
                (long double)tie_both[0] / 3.0L;
            long double gross = (long double)pot * share_mass;
            long double net = gross - (long double)hero_investment[i] *
                                      (long double)compatible[0];
            if (!isfinite(tie_mass) || !isfinite(share_mass) ||
                !isfinite(gross) || !isfinite(net) ||
                tie_mass > (long double)DBL_MAX ||
                gross > (long double)DBL_MAX ||
                fabsl(net) > (long double)DBL_MAX)
                goto cleanup;
            temporary[i].compatible_mass = compatible[0];
            temporary[i].outright_win_mass = win[0];
            temporary[i].tie_mass = (double)tie_mass;
            temporary[i].gross_pot_share_mass = (double)gross;
            temporary[i].net_payoff_mass = (double)net;
        }
    }
#endif
    for (i = 0u; i < hero_count; ++i)
        out_payoffs[i] = temporary[i];
    if (out_report)
        *out_report = report;
    result = 0;

cleanup:
    free(hero_all);
#if defined(PE_DSAS_ENABLE_EXPERIMENTAL_RANK_GROUPING)
    free(hero_group);
    free(hero_indices);
    free(rank_index);
#endif
    free(compatible);
    free(win);
    free(tie_b);
    free(tie_c);
    free(tie_both);
    free(b_all);
    free(c_all);
    free(b_less);
    free(b_equal);
    free(c_less);
    free(c_equal);
    free(temporary);
    return result;
}
