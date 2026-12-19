/*
 * monker_classes.c - Four-card hand-class numbering
 *
 * The numbering is the solver's own, not an enumeration of the deck. A class
 * is a hand up to suit isomorphism, that is the multiset of rank sets its
 * suits hold, and the solver numbers those multisets block by block, one
 * block per suit pattern, largest suit first:
 *
 *   1111 (rainbow), 211, 22, 31, 4 (monotone)   [blocks of 1820, 7098, 3081,
 *                                                3718 and 715 classes]
 *
 * Inside a block the largest rank sets vary slowest, and the rank sets of one
 * size are a multiset of the k-rank combinations in lexicographic order, 2
 * through A. The deck below is suit-major (card i has suit i / 13, rank
 * i % 13; suits s, h, c, d); it names cards and canonical forms, it does not
 * order classes.
 *
 * The table is indexed by the colexicographic rank of the four-card set,
 * because that is the ranking this project already has. The values come from
 * the solver order above, which is what defines the numbering.
 */

#include <poker_eval/solver/pe_monker_classes.h>
#include <poker_eval/solver/pe_combinations.h>

#include <stdlib.h>
#include <string.h>

struct pe_monker_classes_t
{
    uint16_t *class_of_combo;
    uint8_t *representatives;
};

typedef struct
{
    uint8_t ranks[4];
    uint8_t size;
} rank_set_t;

/*
 * Canonical form of a hand under suit relabelling, packed into 64 bits.
 *
 * Each suit contributes the 13-bit mask of its ranks; the four masks are
 * sorted so that relabelling the suits cannot change the result.
 */
static uint64_t canonical_key(const int *cards)
{
    uint32_t suits[4] = {0u, 0u, 0u, 0u};
    uint64_t key = 0u;
    int i;
    int j;

    for (i = 0; i < 4; ++i)
        suits[cards[i] / 13] |= 1u << (unsigned)(cards[i] % 13);
    for (i = 1; i < 4; ++i)
    {
        uint32_t value = suits[i];
        for (j = i - 1; j >= 0 && suits[j] > value; --j)
            suits[j + 1] = suits[j];
        suits[j + 1] = value;
    }
    for (i = 0; i < 4; ++i)
        key = (key << 13) | (uint64_t)suits[i];
    return key;
}

/* Open-addressed map from canonical key to class index, sized well above the
   16432 keys it holds so probing stays short. Keys are non-zero by
   construction: every hand puts at least one rank bit somewhere. */
#define PE_MONKER_MAP_SIZE 65536u

typedef struct
{
    uint64_t key;
    uint32_t value;
} class_entry_t;

static size_t map_slot(uint64_t key)
{
    /* SplitMix64 finalizer: the low bits of a packed suit key are far from
       uniform, and linear probing needs them to be. */
    key ^= key >> 30;
    key *= 0xbf58476d1ce4e5b9ULL;
    key ^= key >> 27;
    key *= 0x94d049bb133111ebULL;
    key ^= key >> 31;
    return (size_t)(key & (PE_MONKER_MAP_SIZE - 1u));
}

/* Lexicographic combinations of `size` ranks from 0..12. */
static void enum_rank_sets(rank_set_t *out, size_t *count, unsigned size,
                           unsigned start, unsigned depth, unsigned ranks[4])
{
    unsigned rank;
    if (depth == size)
    {
        unsigned i;
        out[*count].size = (uint8_t)size;
        for (i = 0u; i < size; ++i)
            out[*count].ranks[i] = (uint8_t)ranks[i];
        (*count)++;
        return;
    }
    for (rank = start; rank < 13u; ++rank)
    {
        ranks[depth] = rank;
        enum_rank_sets(out, count, size, rank + 1u, depth + 1u, ranks);
    }
}

typedef struct
{
    rank_set_t *sets_by_size[5];
    size_t counts_by_size[5];
    const unsigned *group_sizes;
    const unsigned *group_mult;
    unsigned group_count;
    class_entry_t *map;
    uint8_t *representatives;
    uint32_t next_class;
    int failed;
} class_gen_t;

static void mint_class(class_gen_t *gen, rank_set_t *const chosen[4],
                       unsigned suit_count)
{
    int cards[4];
    unsigned count = 0u;
    unsigned suit;
    uint64_t key;
    size_t slot;
    size_t probes = 0u;

    for (suit = 0u; suit < suit_count; ++suit)
    {
        unsigned i;
        for (i = 0u; i < chosen[suit]->size; ++i)
            cards[count++] = (int)(suit * 13u + chosen[suit]->ranks[i]);
    }
    if (count != 4u)
    {
        gen->failed = 1;
        return;
    }
    key = canonical_key(cards);
    slot = map_slot(key);
    while (gen->map[slot].key != 0u && gen->map[slot].key != key)
    {
        slot = (slot + 1u) & (PE_MONKER_MAP_SIZE - 1u);
        if (++probes >= PE_MONKER_MAP_SIZE)
        {
            gen->failed = 1;
            return;
        }
    }
    if (gen->map[slot].key == 0u)
    {
        if (gen->next_class >= PE_MONKER_CLASS_COUNT)
        {
            gen->failed = 1;
            return;
        }
        gen->map[slot].key = key;
        gen->map[slot].value = gen->next_class;
        gen->representatives[gen->next_class * 4u] = (uint8_t)cards[0];
        gen->representatives[gen->next_class * 4u + 1u] = (uint8_t)cards[1];
        gen->representatives[gen->next_class * 4u + 2u] = (uint8_t)cards[2];
        gen->representatives[gen->next_class * 4u + 3u] = (uint8_t)cards[3];
        gen->next_class++;
        return;
    }
    /* The solver's generator names one class twice: not this numbering. */
    gen->failed = 1;
}

static void generate_groups(class_gen_t *gen, unsigned group_index,
                            rank_set_t *chosen[4], unsigned chosen_count);

/* Combinations with replacement of rank sets for one size group, followed by
   the next group. Indices are non-decreasing, as itertools'
   combinations_with_replacement enumerates them. */
static void choose_group_sets(class_gen_t *gen, unsigned group_index,
                              rank_set_t *list, size_t list_count,
                              unsigned need, size_t start,
                              unsigned chosen_count, rank_set_t *chosen[4])
{
    size_t index;
    if (need == 0u)
    {
        generate_groups(gen, group_index + 1u, chosen, chosen_count);
        return;
    }
    for (index = start; index < list_count && !gen->failed; ++index)
    {
        if (chosen_count >= 4u)
        {
            gen->failed = 1;
            return;
        }
        chosen[chosen_count] = &list[index];
        choose_group_sets(gen, group_index, list, list_count, need - 1u,
                          index, chosen_count + 1u, chosen);
    }
}

static void generate_groups(class_gen_t *gen, unsigned group_index,
                            rank_set_t *chosen[4], unsigned chosen_count)
{
    unsigned size;
    unsigned mult;
    if (gen->failed)
        return;
    if (group_index == gen->group_count)
    {
        mint_class(gen, chosen, chosen_count);
        return;
    }
    size = gen->group_sizes[group_index];
    mult = gen->group_mult[group_index];
    choose_group_sets(gen, group_index, gen->sets_by_size[size],
                      gen->counts_by_size[size], mult, 0u, chosen_count,
                      chosen);
}

pe_monker_status_t pe_monker_classes_create(pe_monker_classes_t **out)
{
    static const unsigned p1111_sizes[1] = {1u};
    static const unsigned p1111_mult[1] = {4u};
    static const unsigned p211_sizes[2] = {2u, 1u};
    static const unsigned p211_mult[2] = {1u, 2u};
    static const unsigned p22_sizes[1] = {2u};
    static const unsigned p22_mult[1] = {2u};
    static const unsigned p31_sizes[2] = {3u, 1u};
    static const unsigned p31_mult[2] = {1u, 1u};
    static const unsigned p4_sizes[1] = {4u};
    static const unsigned p4_mult[1] = {1u};
    static const struct
    {
        const unsigned *sizes;
        const unsigned *mult;
        unsigned count;
    } patterns[5] = {
        {p1111_sizes, p1111_mult, 1u},
        {p211_sizes, p211_mult, 2u},
        {p22_sizes, p22_mult, 1u},
        {p31_sizes, p31_mult, 2u},
        {p4_sizes, p4_mult, 1u}
    };
    pe_monker_classes_t *classes;
    class_entry_t *map;
    rank_set_t rank_sets[4][715];
    size_t counts[5] = {0u, 0u, 0u, 0u, 0u};
    class_gen_t gen;
    unsigned size;
    unsigned pattern;
    unsigned c0;
    unsigned c1;
    unsigned c2;
    unsigned c3;
    rank_set_t *chosen[4];

    if (out == NULL)
        return PE_MONKER_ERR_NULL_ARGUMENT;
    *out = NULL;

    classes = (pe_monker_classes_t *)calloc(1u, sizeof(*classes));
    if (classes == NULL)
        return PE_MONKER_ERR_IO;
    classes->class_of_combo = (uint16_t *)malloc(
        (size_t)PE_MONKER_COMBO_COUNT * sizeof(*classes->class_of_combo));
    classes->representatives = (uint8_t *)calloc(
        (size_t)PE_MONKER_CLASS_COUNT * 4u,
        sizeof(*classes->representatives));
    map = (class_entry_t *)calloc(PE_MONKER_MAP_SIZE, sizeof(*map));
    if (classes->class_of_combo == NULL || classes->representatives == NULL ||
        map == NULL)
    {
        free(map);
        pe_monker_classes_destroy(classes);
        return PE_MONKER_ERR_IO;
    }

    for (size = 1u; size <= 4u; ++size)
    {
        unsigned ranks[4] = {0u, 0u, 0u, 0u};
        enum_rank_sets(rank_sets[size - 1u], &counts[size], size, 0u, 0u,
                       ranks);
    }

    memset(&gen, 0, sizeof(gen));
    for (size = 1u; size <= 4u; ++size)
    {
        gen.sets_by_size[size] = rank_sets[size - 1u];
        gen.counts_by_size[size] = counts[size];
    }
    gen.map = map;
    gen.representatives = classes->representatives;

    for (pattern = 0u; pattern < 5u && !gen.failed; ++pattern)
    {
        gen.group_sizes = patterns[pattern].sizes;
        gen.group_mult = patterns[pattern].mult;
        gen.group_count = patterns[pattern].count;
        generate_groups(&gen, 0u, chosen, 0u);
    }
    if (gen.failed || gen.next_class != PE_MONKER_CLASS_COUNT)
    {
        free(map);
        pe_monker_classes_destroy(classes);
        return PE_MONKER_ERR_INVALID_HEADER;
    }

    /* Every four-card hand is indexed by its class through the same map. */
    for (c0 = 0u; c0 < 52u; ++c0)
        for (c1 = c0 + 1u; c1 < 52u; ++c1)
            for (c2 = c1 + 1u; c2 < 52u; ++c2)
                for (c3 = c2 + 1u; c3 < 52u; ++c3)
                {
                    int cards[4];
                    uint64_t key;
                    size_t slot;
                    size_t probes = 0u;
                    unsigned values[4] = {c0, c1, c2, c3};
                    uint64_t rank;

                    cards[0] = (int)c0;
                    cards[1] = (int)c1;
                    cards[2] = (int)c2;
                    cards[3] = (int)c3;
                    key = canonical_key(cards);
                    slot = map_slot(key);
                    while (map[slot].key != 0u && map[slot].key != key)
                    {
                        slot = (slot + 1u) & (PE_MONKER_MAP_SIZE - 1u);
                        if (++probes >= PE_MONKER_MAP_SIZE)
                        {
                            free(map);
                            pe_monker_classes_destroy(classes);
                            return PE_MONKER_ERR_INVALID_HEADER;
                        }
                    }
                    if (map[slot].key != key ||
                        pe_comb_rank(52u, 4u, values, &rank) != PE_SOLVER_OK ||
                        rank >= PE_MONKER_COMBO_COUNT)
                    {
                        free(map);
                        pe_monker_classes_destroy(classes);
                        return PE_MONKER_ERR_IO;
                    }
                    classes->class_of_combo[rank] =
                        (uint16_t)map[slot].value;
                }
    free(map);
    *out = classes;
    return PE_MONKER_OK;
}

void pe_monker_classes_destroy(pe_monker_classes_t *classes)
{
    if (classes == NULL)
        return;
    free(classes->class_of_combo);
    free(classes->representatives);
    free(classes);
}

pe_monker_status_t pe_monker_class_of(const pe_monker_classes_t *classes,
                                      const int *cards,
                                      uint32_t *out_class)
{
    unsigned values[4];
    uint64_t rank;
    int i;
    int j;

    if (classes == NULL || cards == NULL || out_class == NULL)
        return PE_MONKER_ERR_NULL_ARGUMENT;
    for (i = 0; i < 4; ++i)
    {
        if (cards[i] < 0 || cards[i] >= 52)
            return PE_MONKER_ERR_INVALID_HEADER;
        values[i] = (unsigned)cards[i];
    }
    for (i = 1; i < 4; ++i)
    {
        unsigned value = values[i];
        for (j = i - 1; j >= 0 && values[j] > value; --j)
            values[j + 1] = values[j];
        values[j + 1] = value;
    }
    for (i = 1; i < 4; ++i)
        if (values[i] == values[i - 1])
            return PE_MONKER_ERR_INVALID_HEADER;
    if (pe_comb_rank(52u, 4u, values, &rank) != PE_SOLVER_OK ||
        rank >= PE_MONKER_COMBO_COUNT)
        return PE_MONKER_ERR_INVALID_HEADER;
    *out_class = classes->class_of_combo[rank];
    return PE_MONKER_OK;
}

pe_monker_status_t pe_monker_class_representative(
    const pe_monker_classes_t *classes,
    uint32_t class_index,
    int out_cards[4])
{
    unsigned card;

    if (classes == NULL || out_cards == NULL)
        return PE_MONKER_ERR_NULL_ARGUMENT;
    if (class_index >= PE_MONKER_CLASS_COUNT)
        return PE_MONKER_ERR_INVALID_HEADER;
    for (card = 0u; card < 4u; ++card)
        out_cards[card] = classes->representatives[class_index * 4u + card];
    return PE_MONKER_OK;
}
