/*
 * plo4_mass_index.c - cached blocker-aware compatible-mass index (issue #633)
 */

#include <poker_eval/solver/pe_plo4_mass_index.h>

#include <math.h>
#include <stdlib.h>
#include <string.h>

#if defined(_WIN32)
#include <windows.h>
#else
#include <time.h>
#endif

#define PLO4_MI_SUBSETS 15u
#define PLO4_MI_HOLE_CARDS 4u
#define PLO4_MI_OFFSET_SINGLE 0u
#define PLO4_MI_OFFSET_PAIR 52u
#define PLO4_MI_OFFSET_TRIPLE 1378u
#define PLO4_MI_OFFSET_QUAD 23478u
#define PLO4_MI_SLOTS 294203u
#define PLO4_MI_BLOCKED UINT32_MAX

static const uint8_t PLO4_MI_ODD_SUBSET[PLO4_MI_SUBSETS] = {
    1u, 1u, 0u, 1u, 0u, 0u, 1u, 1u, 0u, 0u, 1u, 0u, 1u, 1u, 0u
};

struct pe_plo4_mass_index_t
{
    uint32_t *keys[2];
    mask_t *masks[2];
    double *table;
    uint32_t *touched;
    uint32_t *active;
    size_t active_count;
    size_t combo_count;
    size_t touched_count;
    size_t peak_touched;
    size_t index_bytes;
    size_t scratch_bytes;
    size_t resident_bytes;
    uint64_t queries;
    uint64_t opponent_contributions;
    uint64_t opponent_subset_adds;
    uint64_t hero_queries;
    uint64_t hero_subset_lookups;
    uint64_t zero_mass_heroes;
    uint64_t pairwise_fallback_heroes;
    uint64_t reset_slots_total;
    double last_reset_seconds;
    double last_accumulate_seconds;
    double last_query_seconds;
    double last_total_seconds;
};

static double now_seconds(void)
{
#if defined(_WIN32)
    LARGE_INTEGER frequency;
    LARGE_INTEGER counter;

    if (!QueryPerformanceFrequency(&frequency) ||
        frequency.QuadPart <= 0)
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

static uint32_t combinadic_rank(const int *cards, unsigned count,
                                uint32_t binom[53][5])
{
    uint32_t rank = 0u;
    unsigned j;

    for (j = 0u; j < count; ++j)
        rank += binom[cards[j]][j + 1u];
    return rank;
}

static void build_binomials(uint32_t binom[53][5])
{
    unsigned n;
    unsigned k;

    memset(binom, 0, sizeof(uint32_t) * 53u * 5u);
    for (n = 0u; n <= 52u; ++n)
    {
        binom[n][0] = 1u;
        for (k = 1u; k <= 4u && k <= n; ++k)
        {
            uint64_t value = 1u;
            unsigned i;

            for (i = 1u; i <= k; ++i)
                value = value * (uint64_t)(n - k + i) / (uint64_t)i;
            binom[n][k] = (uint32_t)value;
        }
    }
}

static uint32_t subset_slot(const int *cards, unsigned subset,
                            uint32_t binom[53][5])
{
    int selected[PLO4_MI_HOLE_CARDS];
    unsigned selected_count = 0u;
    unsigned bit;
    uint32_t rank;

    for (bit = 0u; bit < PLO4_MI_HOLE_CARDS; ++bit)
        if ((subset & (1u << bit)) != 0u)
            selected[selected_count++] = cards[bit];
    rank = combinadic_rank(selected, selected_count, binom);
    switch (selected_count)
    {
    case 1u:
        return PLO4_MI_OFFSET_SINGLE + rank;
    case 2u:
        return PLO4_MI_OFFSET_PAIR + rank;
    case 3u:
        return PLO4_MI_OFFSET_TRIPLE + rank;
    default:
        return PLO4_MI_OFFSET_QUAD + rank;
    }
}

static pe_solver_status_t build_player_keys(
    uint32_t *keys, const mask_t *masks, size_t combo_count, mask_t dead,
    uint32_t binom[53][5])
{
    size_t combo;

    for (combo = 0u; combo < combo_count; ++combo)
    {
        mask_t hand = masks[combo];
        int cards[PLO4_MI_HOLE_CARDS];
        unsigned card_count = 0u;
        int card;
        unsigned subset;

        if (!mask_is_valid(hand))
            return PE_SOLVER_ERR_INVALID_CONFIG;
        if ((hand & dead) != 0u)
        {
            keys[combo * PLO4_MI_SUBSETS] = PLO4_MI_BLOCKED;
            continue;
        }
        for (card = 0; card < 52; ++card)
            if (mask_is_set(hand, card))
            {
                if (card_count < PLO4_MI_HOLE_CARDS)
                    cards[card_count] = card;
                ++card_count;
            }
        if (card_count != PLO4_MI_HOLE_CARDS)
            return PE_SOLVER_ERR_INVALID_CONFIG;
        for (subset = 1u; subset < (1u << PLO4_MI_HOLE_CARDS); ++subset)
            keys[combo * PLO4_MI_SUBSETS + (subset - 1u)] =
                subset_slot(cards, subset, binom);
    }
    return PE_SOLVER_OK;
}

static void clear_touched(pe_plo4_mass_index_t *index)
{
    size_t i;

    for (i = 0u; i < index->touched_count; ++i)
        index->table[index->touched[i]] = 0.0;
    index->reset_slots_total += (uint64_t)index->touched_count;
    index->touched_count = 0u;
}

void pe_plo4_mass_index_get_metrics(
    const pe_plo4_mass_index_t *index,
    pe_plo4_mass_index_metrics_t *out_metrics)
{
    if (index == NULL || out_metrics == NULL)
        return;
    memset(out_metrics, 0, sizeof(*out_metrics));
    out_metrics->queries = index->queries;
    out_metrics->opponent_contributions = index->opponent_contributions;
    out_metrics->opponent_subset_adds = index->opponent_subset_adds;
    out_metrics->hero_queries = index->hero_queries;
    out_metrics->hero_subset_lookups = index->hero_subset_lookups;
    out_metrics->zero_mass_heroes = index->zero_mass_heroes;
    out_metrics->pairwise_fallback_heroes =
        index->pairwise_fallback_heroes;
    out_metrics->reset_slots_total = index->reset_slots_total;
    out_metrics->last_touched_slots = index->touched_count;
    out_metrics->peak_touched_slots = index->peak_touched;
    out_metrics->index_bytes = index->index_bytes;
    out_metrics->scratch_bytes = index->scratch_bytes;
    out_metrics->resident_bytes = index->resident_bytes;
    out_metrics->last_reset_seconds = index->last_reset_seconds;
    out_metrics->last_accumulate_seconds = index->last_accumulate_seconds;
    out_metrics->last_query_seconds = index->last_query_seconds;
    out_metrics->last_total_seconds = index->last_total_seconds;
}

int pe_plo4_mass_index_estimate(size_t combo_count, uint64_t *out_bytes)
{
    uint64_t fixed = sizeof(pe_plo4_mass_index_t) +
        (uint64_t)PLO4_MI_SLOTS * (sizeof(double) + sizeof(uint32_t)) +
        8u * 16u; /* allocator overhead estimate, including the index */
    uint64_t per_combo = 2u * PLO4_MI_SUBSETS * sizeof(uint32_t) +
        2u * sizeof(mask_t) + sizeof(uint32_t);
    if (!out_bytes || !combo_count || combo_count > (UINT64_MAX - fixed) / per_combo)
        return -1;
    *out_bytes = fixed + (uint64_t)combo_count * per_combo;
    return 0;
}

pe_solver_status_t pe_plo4_mass_index_create(
    pe_plo4_mass_index_t **out,
    const mask_t *player0_masks,
    const mask_t *player1_masks,
    size_t combo_count,
    mask_t dead)
{
    pe_plo4_mass_index_t *index;
    uint32_t binom[53][5];
    size_t keys_count;
    size_t keys_bytes;
    pe_solver_status_t status;

    if (out == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    *out = NULL;
    if (player0_masks == NULL || player1_masks == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (combo_count == 0u ||
        combo_count > SIZE_MAX / PLO4_MI_SUBSETS / sizeof(uint32_t))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    if (!mask_is_valid(dead))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    keys_count = combo_count * PLO4_MI_SUBSETS;
    keys_bytes = keys_count * sizeof(uint32_t);
    if (keys_bytes > SIZE_MAX - sizeof(*index))
        return PE_SOLVER_ERR_OUT_OF_MEMORY;
    index = (pe_plo4_mass_index_t *)calloc(1u, sizeof(*index));
    if (index == NULL)
        return PE_SOLVER_ERR_OUT_OF_MEMORY;
    index->combo_count = combo_count;
    index->keys[0] = (uint32_t *)calloc(keys_count, sizeof(uint32_t));
    index->keys[1] = (uint32_t *)calloc(keys_count, sizeof(uint32_t));
    index->masks[0] = (mask_t *)calloc(combo_count, sizeof(mask_t));
    index->masks[1] = (mask_t *)calloc(combo_count, sizeof(mask_t));
    index->table = (double *)calloc(PLO4_MI_SLOTS, sizeof(double));
    index->touched = (uint32_t *)calloc(PLO4_MI_SLOTS, sizeof(uint32_t));
    index->active = (uint32_t *)calloc(combo_count, sizeof(uint32_t));
    if (index->keys[0] == NULL || index->keys[1] == NULL ||
        index->masks[0] == NULL || index->masks[1] == NULL ||
        index->table == NULL || index->touched == NULL ||
        index->active == NULL)
    {
        pe_plo4_mass_index_destroy(index);
        return PE_SOLVER_ERR_OUT_OF_MEMORY;
    }
    memcpy(index->masks[0], player0_masks, combo_count * sizeof(mask_t));
    memcpy(index->masks[1], player1_masks, combo_count * sizeof(mask_t));
    index->index_bytes = 2u * keys_bytes +
                         2u * combo_count * sizeof(mask_t);
    index->scratch_bytes = PLO4_MI_SLOTS * sizeof(double) +
                           PLO4_MI_SLOTS * sizeof(uint32_t) +
                           combo_count * sizeof(uint32_t);
    index->resident_bytes = sizeof(*index) + index->index_bytes +
                            index->scratch_bytes;
    build_binomials(binom);
    status = build_player_keys(index->keys[0], player0_masks, combo_count,
                               dead, binom);
    if (status == PE_SOLVER_OK)
        status = build_player_keys(index->keys[1], player1_masks,
                                   combo_count, dead, binom);
    if (status != PE_SOLVER_OK)
    {
        pe_plo4_mass_index_destroy(index);
        return status;
    }
    *out = index;
    return PE_SOLVER_OK;
}

pe_solver_status_t pe_plo4_mass_index_query(
    pe_plo4_mass_index_t *index,
    uint8_t player,
    const double *opponent_reach,
    double *out_mass,
    pe_plo4_mass_index_metrics_t *out_metrics)
{
    const uint32_t *hero_keys;
    const uint32_t *opp_keys;
    double total = 0.0;
    double start = 0.0;
    double reset_end = 0.0;
    double accumulate_end = 0.0;
    double query_end = 0.0;
    size_t combo;
    int measure = out_metrics != NULL;

    if (index == NULL || opponent_reach == NULL || out_mass == NULL)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (player > 1u)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    if (measure)
        start = now_seconds();
    clear_touched(index);
    index->active_count = 0u;
    if (measure)
        reset_end = now_seconds();
    hero_keys = index->keys[player];
    opp_keys = index->keys[1u - player];
    for (combo = 0u; combo < index->combo_count; ++combo)
    {
        const uint32_t *slots = opp_keys + combo * PLO4_MI_SUBSETS;
        double weight = opponent_reach[combo];
        unsigned subset;

        if (!(weight >= 0.0) || !isfinite(weight))
        {
            clear_touched(index);
            index->active_count = 0u;
            return PE_SOLVER_ERR_INVALID_CONFIG;
        }
        if (slots[0] == PLO4_MI_BLOCKED || !(weight > 0.0))
            continue;
        total += weight;
        index->active[index->active_count++] = (uint32_t)combo;
        ++index->opponent_contributions;
        for (subset = 0u; subset < PLO4_MI_SUBSETS; ++subset)
        {
            uint32_t slot = slots[subset];

            if (index->table[slot] <= 0.0)
            {
                if (index->touched_count >= PLO4_MI_SLOTS)
                {
                    clear_touched(index);
                    index->active_count = 0u;
                    return PE_SOLVER_ERR_EXECUTION;
                }
                index->touched[index->touched_count++] = slot;
            }
            index->table[slot] += weight;
            ++index->opponent_subset_adds;
        }
    }
    if (index->touched_count > index->peak_touched)
        index->peak_touched = index->touched_count;
    if (measure)
        accumulate_end = now_seconds();
    for (combo = 0u; combo < index->combo_count; ++combo)
    {
        const uint32_t *slots = hero_keys + combo * PLO4_MI_SUBSETS;
        double mass;
        unsigned subset;

        ++index->hero_queries;
        if (slots[0] == PLO4_MI_BLOCKED)
        {
            out_mass[combo] = 0.0;
            ++index->zero_mass_heroes;
            continue;
        }
        mass = total;
        for (subset = 0u; subset < PLO4_MI_SUBSETS; ++subset)
        {
            double part = index->table[slots[subset]];

            ++index->hero_subset_lookups;
            if (PLO4_MI_ODD_SUBSET[subset] != 0u)
                mass -= part;
            else
                mass += part;
        }
        if (total > 0.0 && mass <= 1e-7 * total)
        {
            mask_t hero_mask = index->masks[player][combo];
            size_t active_index;
            double exact = 0.0;

            for (active_index = 0u; active_index < index->active_count;
                 ++active_index)
            {
                uint32_t opponent = index->active[active_index];
                if ((index->masks[1u - player][opponent] & hero_mask) == 0u)
                    exact += opponent_reach[opponent];
            }
            mass = exact;
            ++index->pairwise_fallback_heroes;
        }
        if (mass < 0.0 && mass > -1e-9 * (1.0 + total))
            mass = 0.0;
        out_mass[combo] = mass;
        if (!(mass > 0.0))
            ++index->zero_mass_heroes;
    }
    ++index->queries;
    if (measure)
    {
        query_end = now_seconds();
        index->last_reset_seconds = reset_end - start;
        index->last_accumulate_seconds = accumulate_end - reset_end;
        index->last_query_seconds = query_end - accumulate_end;
        index->last_total_seconds = query_end - start;
        pe_plo4_mass_index_get_metrics(index, out_metrics);
    }
    return PE_SOLVER_OK;
}

void pe_plo4_mass_index_destroy(pe_plo4_mass_index_t *index)
{
    if (index == NULL)
        return;
    free(index->keys[0]);
    free(index->keys[1]);
    free(index->masks[0]);
    free(index->masks[1]);
    free(index->table);
    free(index->touched);
    free(index->active);
    free(index);
}
