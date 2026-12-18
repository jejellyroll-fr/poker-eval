/*
 * plo4_tree_profile.c - frozen strategy profile for PLO4 river trees
 * (issue 632).
 */

#include <poker_eval/solver/pe_plo4_tree_profile.h>

#include <float.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#define PLO4_PROFILE_SUM_EPSILON 1e-9

typedef struct
{
    char *data;
    size_t length;
    size_t capacity;
    int failed;
} profile_text_t;

static void profile_text_reserve(profile_text_t *text, size_t extra)
{
    size_t needed;
    size_t capacity;
    char *grown;

    if (text->failed)
        return;
    if (extra > SIZE_MAX - text->length - 1u)
    {
        text->failed = 1;
        return;
    }
    needed = text->length + extra + 1u;
    if (needed <= text->capacity)
        return;
    capacity = text->capacity ? text->capacity : 256u;
    while (capacity < needed)
    {
        if (capacity > SIZE_MAX / 2u)
        {
            capacity = needed;
            break;
        }
        capacity *= 2u;
    }
    grown = (char *)realloc(text->data, capacity);
    if (!grown)
    {
        text->failed = 1;
        return;
    }
    text->data = grown;
    text->capacity = capacity;
}

static void profile_text_append(profile_text_t *text, const char *value)
{
    size_t length;

    if (!value)
        value = "";
    length = strlen(value);
    profile_text_reserve(text, length);
    if (text->failed)
        return;
    memcpy(text->data + text->length, value, length);
    text->length += length;
    text->data[text->length] = '\0';
}

static void profile_text_append_u64(profile_text_t *text, uint64_t value)
{
    char buffer[24];
    (void)snprintf(buffer, sizeof(buffer), "%llu",
                   (unsigned long long)value);
    profile_text_append(text, buffer);
}

static void profile_text_append_double_bits(profile_text_t *text,
                                            double value)
{
    uint64_t bits = 0u;
    char buffer[24];

    memcpy(&bits, &value, sizeof(bits));
    (void)snprintf(buffer, sizeof(buffer), "%016llx",
                   (unsigned long long)bits);
    profile_text_append(text, buffer);
}

static int profile_card_compare(const void *left, const void *right)
{
    const pe_omaha_combo_t *a = (const pe_omaha_combo_t *)left;
    const pe_omaha_combo_t *b = (const pe_omaha_combo_t *)right;
    uint64_t ka = 0u;
    uint64_t kb = 0u;
    int card;

    for (card = 0; card < MODERN_DECK_SIZE; ++card)
    {
        if (mask_is_set(a->cards, card))
            ka |= UINT64_C(1) << (unsigned)card;
        if (mask_is_set(b->cards, card))
            kb |= UINT64_C(1) << (unsigned)card;
    }
    if (ka < kb)
        return -1;
    return ka > kb ? 1 : 0;
}

static int profile_ranges_canonical(const pe_plo4_river_tree_t *tree,
                                    const pe_plo4_weighted_range_t ranges[2],
                                    mask_t board, size_t *out_width)
{
    size_t width = 0u;
    uint8_t seat;

    if (!tree || !ranges || mask_popcount(board) != 5 ||
        !mask_is_valid(board) || tree->version != PE_PLO4_RIVER_TREE_VERSION)
        return 0;
    for (seat = 0u; seat < 2u; ++seat)
    {
        const pe_plo4_weighted_range_t *range = &ranges[seat];
        size_t index;

        if (range->count == 0u || !range->combos ||
            range->count > PE_PLO4_RIVER_RANGE_MAX_COMBOS)
            return 0;
        for (index = 0u; index < range->count; ++index)
        {
            mask_t cards = range->combos[index].cards;
            double weight = range->combos[index].weight;
            if (!mask_is_valid(cards) || mask_popcount(cards) != 4 ||
                (cards & board) != 0u || !(weight >= 0.0) ||
                !(weight <= DBL_MAX))
                return 0;
            if (index > 0u &&
                profile_card_compare(&range->combos[index - 1u],
                                     &range->combos[index]) >= 0)
                return 0;
        }
        if (range->count > width)
            width = range->count;
    }
    *out_width = width;
    return width > 0u;
}

static pe_plo4_tree_profile_row_t *profile_row_mut(
    pe_plo4_tree_profile_t *profile, uint32_t node_id)
{
    size_t index;

    if (!profile || !profile->rows)
        return NULL;
    for (index = 0u; index < profile->decision_count; ++index)
        if (profile->rows[index].node_id == node_id)
            return &profile->rows[index];
    return NULL;
}

void pe_plo4_tree_profile_free(pe_plo4_tree_profile_t *profile)
{
    size_t index;

    if (!profile)
        return;
    if (profile->rows)
        for (index = 0u; index < profile->decision_count; ++index)
            free(profile->rows[index].probabilities);
    free(profile->rows);
    memset(profile, 0, sizeof(*profile));
}

int pe_plo4_tree_profile_init(const pe_plo4_river_tree_t *tree,
                              const pe_plo4_weighted_range_t ranges[2],
                              mask_t board, const char *averaging,
                              pe_plo4_tree_profile_t *out_profile)
{
    size_t width = 0u;
    size_t row_count = 0u;
    size_t index;

    if (!out_profile)
        return -1;
    memset(out_profile, 0, sizeof(*out_profile));
    if (!profile_ranges_canonical(tree, ranges, board, &width) ||
        !averaging || averaging[0] == '\0' ||
        strlen(averaging) >= PE_PLO4_TREE_PROFILE_AVERAGING_MAX)
        return -1;

    for (index = 0u; index < tree->node_count; ++index)
        if (!tree->nodes[index].terminal)
            ++row_count;
    if (row_count == 0u || row_count != tree->decision_count)
        return -1;
    out_profile->board = board;
    memcpy(out_profile->tree_hash, tree->hash,
           sizeof(out_profile->tree_hash));
    if (pe_plo4_weighted_range_hash(&ranges[0], out_profile->range_hash[0]) !=
            0 ||
        pe_plo4_weighted_range_hash(&ranges[1], out_profile->range_hash[1]) !=
            0)
        return -1;
    out_profile->combo_width = width;
    out_profile->decision_count = row_count;
    memcpy(out_profile->averaging, averaging, strlen(averaging) + 1u);
    memset(out_profile->quantization, 0, sizeof(out_profile->quantization));
    memcpy(out_profile->quantization, "float64", sizeof("float64"));
    out_profile->rows = (pe_plo4_tree_profile_row_t *)calloc(
        row_count, sizeof(*out_profile->rows));
    if (!out_profile->rows)
    {
        pe_plo4_tree_profile_free(out_profile);
        return -1;
    }

    row_count = 0u;
    for (index = 0u; index < tree->node_count; ++index)
    {
        const pe_plo4_river_tree_node_t *node = &tree->nodes[index];
        pe_plo4_tree_profile_row_t *row;
        size_t values;
        uint16_t action;

        if (node->terminal)
            continue;
        row = &out_profile->rows[row_count++];
        row->node_id = node->id;
        row->player = node->player;
        row->action_count = node->action_count;
        if (strlen(node->path) >= sizeof(row->path) ||
            node->action_count == 0u ||
            node->action_count > PE_PLO4_RIVER_TREE_MAX_ACTIONS ||
            width > SIZE_MAX / node->action_count / sizeof(double))
        {
            pe_plo4_tree_profile_free(out_profile);
            return -1;
        }
        memcpy(row->path, node->path, strlen(node->path) + 1u);
        for (action = 0u; action < node->action_count; ++action)
        {
            if (strlen(node->actions[action].id) >=
                sizeof(row->action_ids[action]))
            {
                pe_plo4_tree_profile_free(out_profile);
                return -1;
            }
            memcpy(row->action_ids[action], node->actions[action].id,
                   strlen(node->actions[action].id) + 1u);
        }
        values = (size_t)node->action_count * width;
        row->probabilities =
            (double *)calloc(values, sizeof(*row->probabilities));
        if (!row->probabilities)
        {
            pe_plo4_tree_profile_free(out_profile);
            return -1;
        }
    }
    return 0;
}

const pe_plo4_tree_profile_row_t *pe_plo4_tree_profile_row_at(
    const pe_plo4_tree_profile_t *profile, size_t index)
{
    if (!profile || !profile->rows || index >= profile->decision_count)
        return NULL;
    return &profile->rows[index];
}

const pe_plo4_tree_profile_row_t *pe_plo4_tree_profile_find_row(
    const pe_plo4_tree_profile_t *profile, uint32_t node_id)
{
    size_t index;

    if (!profile || !profile->rows)
        return NULL;
    for (index = 0u; index < profile->decision_count; ++index)
        if (profile->rows[index].node_id == node_id)
            return &profile->rows[index];
    return NULL;
}

double *pe_plo4_tree_profile_probabilities(pe_plo4_tree_profile_t *profile,
                                           uint32_t node_id, uint16_t action)
{
    pe_plo4_tree_profile_row_t *row = profile_row_mut(profile, node_id);

    if (!row || !row->probabilities || action >= row->action_count)
        return NULL;
    return row->probabilities + (size_t)action * profile->combo_width;
}

static void profile_hash_compute(const pe_plo4_tree_profile_t *profile,
                                 char out_hash[72])
{
    profile_text_t text;
    size_t row_index;
    int card;

    memset(&text, 0, sizeof(text));
    profile_text_append(&text, PE_PLO4_TREE_PROFILE_SCHEMA "|");
    profile_text_append(&text, profile->tree_hash);
    profile_text_append(&text, "|");
    profile_text_append(&text, profile->range_hash[0]);
    profile_text_append(&text, "|");
    profile_text_append(&text, profile->range_hash[1]);
    profile_text_append(&text, "|board:");
    for (card = 0; card < MODERN_DECK_SIZE; ++card)
        if (mask_is_set(profile->board, card))
        {
            char card_text[4];
            (void)snprintf(card_text, sizeof(card_text), "%d,", card);
            profile_text_append(&text, card_text);
        }
    profile_text_append(&text, "|width:");
    profile_text_append_u64(&text, (uint64_t)profile->combo_width);
    profile_text_append(&text, "|rows:");
    profile_text_append_u64(&text, (uint64_t)profile->decision_count);
    profile_text_append(&text, "|avg:");
    profile_text_append(&text, profile->averaging);
    profile_text_append(&text, "|quant:");
    profile_text_append(&text, profile->quantization);
    for (row_index = 0u; row_index < profile->decision_count; ++row_index)
    {
        const pe_plo4_tree_profile_row_t *row = &profile->rows[row_index];
        uint16_t action;
        size_t combo;

        profile_text_append(&text, "\n{");
        profile_text_append_u64(&text, row->node_id);
        profile_text_append(&text, "|");
        profile_text_append(&text, row->path);
        profile_text_append(&text, "|p:");
        profile_text_append_u64(&text, (uint64_t)(uint8_t)row->player);
        profile_text_append(&text, "|a:");
        profile_text_append_u64(&text, row->action_count);
        for (action = 0u; action < row->action_count; ++action)
        {
            profile_text_append(&text, "|");
            profile_text_append(&text, row->action_ids[action]);
        }
        profile_text_append(&text, "|v:");
        if (row->probabilities)
            for (action = 0u; action < row->action_count; ++action)
                for (combo = 0u; combo < profile->combo_width; ++combo)
                {
                    profile_text_append_double_bits(
                        &text,
                        row->probabilities[(size_t)action *
                                               profile->combo_width +
                                           combo]);
                    profile_text_append(&text, ",");
                }
        profile_text_append(&text, "}");
    }
    if (text.failed)
    {
        free(text.data);
        out_hash[0] = '\0';
        return;
    }
    if (pe_plo4_river_tree_sha256_hex(text.data ? text.data : "",
                                      text.length, out_hash) != 0)
        out_hash[0] = '\0';
    free(text.data);
}

int pe_plo4_tree_profile_seal(pe_plo4_tree_profile_t *profile)
{
    if (!profile || !profile->rows || profile->decision_count == 0u ||
        profile->combo_width == 0u)
        return -1;
    profile_hash_compute(profile, profile->hash);
    return profile->hash[0] != '\0' ? 0 : -1;
}

int pe_plo4_tree_profile_validate(const pe_plo4_tree_profile_t *profile,
                                  const pe_plo4_river_tree_t *tree,
                                  const pe_plo4_weighted_range_t ranges[2],
                                  mask_t board)
{
    size_t width = 0u;
    size_t tree_decisions = 0u;
    size_t row_index;
    char range_hash[2][72];
    char expected_hash[72];

    if (!profile || !profile->rows || !tree || !ranges ||
        !profile_ranges_canonical(tree, ranges, board, &width) ||
        profile->combo_width != width ||
        profile->board != board ||
        strcmp(profile->tree_hash, tree->hash) != 0 ||
        pe_plo4_weighted_range_hash(&ranges[0], range_hash[0]) != 0 ||
        pe_plo4_weighted_range_hash(&ranges[1], range_hash[1]) != 0 ||
        strcmp(profile->range_hash[0], range_hash[0]) != 0 ||
        strcmp(profile->range_hash[1], range_hash[1]) != 0 ||
        profile->decision_count != tree->decision_count ||
        profile->averaging[0] == '\0' ||
        strcmp(profile->quantization, "float64") != 0)
        return -1;
    for (row_index = 0u; row_index < tree->node_count; ++row_index)
        if (!tree->nodes[row_index].terminal)
        {
            const pe_plo4_river_tree_node_t *node =
                &tree->nodes[row_index];
            const pe_plo4_tree_profile_row_t *row =
                &profile->rows[tree_decisions];
            uint16_t action;
            size_t combo;

            if (row->node_id != node->id || row->player != node->player ||
                row->action_count != node->action_count ||
                strcmp(row->path, node->path) != 0 || !row->probabilities)
                return -1;
            for (action = 0u; action < node->action_count; ++action)
                if (strcmp(row->action_ids[action],
                           node->actions[action].id) != 0)
                    return -1;
            for (combo = 0u; combo < width; ++combo)
            {
                double sum = 0.0;
                for (action = 0u; action < node->action_count; ++action)
                {
                    double probability =
                        row->probabilities[(size_t)action * width + combo];
                    if (!(probability >= 0.0) || !(probability <= 1.0) ||
                        !isfinite(probability))
                        return -1;
                    sum += probability;
                }
                if (!(fabs(sum - 1.0) <= PLO4_PROFILE_SUM_EPSILON))
                    return -1;
            }
            ++tree_decisions;
        }
    if (tree_decisions != tree->decision_count)
        return -1;
    profile_hash_compute(profile, expected_hash);
    if (expected_hash[0] == '\0' || strcmp(expected_hash, profile->hash) != 0)
        return -1;
    return 0;
}

static void profile_write_cards(FILE *out, mask_t mask)
{
    static const char ranks[] = "23456789TJQKA";
    static const char suits[] = "cdhs";
    int card;
    int first = 1;

    fputc('[', out);
    for (card = 0; card < MODERN_DECK_SIZE; ++card)
    {
        if (!mask_is_set(mask, card))
            continue;
        if (!first)
            fputs(", ", out);
        fprintf(out, "\"%c%c\"", ranks[card % 13], suits[card / 13]);
        first = 0;
    }
    fputc(']', out);
}

int pe_plo4_tree_profile_write(FILE *out,
                               const pe_plo4_tree_profile_t *profile)
{
    size_t row_index;

    if (!out || !profile || !profile->rows || profile->decision_count == 0u ||
        profile->combo_width == 0u || profile->hash[0] == '\0')
        return -1;
    fputs("{\n", out);
    fprintf(out, "  \"schema\": \"%s\",\n", PE_PLO4_TREE_PROFILE_SCHEMA);
    fputs("  \"game\": \"plo4_river_tree\",\n", out);
    fprintf(out, "  \"tree_hash\": \"%s\",\n", profile->tree_hash);
    fprintf(out, "  \"range_hashes\": [\"%s\", \"%s\"],\n",
            profile->range_hash[0], profile->range_hash[1]);
    fputs("  \"board\": ", out);
    profile_write_cards(out, profile->board);
    fputs(",\n", out);
    fprintf(out, "  \"combo_width\": %zu,\n", profile->combo_width);
    fprintf(out, "  \"averaging\": \"%s\",\n", profile->averaging);
    fprintf(out, "  \"quantization\": \"%s\",\n", profile->quantization);
    fprintf(out, "  \"strategy_hash\": \"%s\",\n", profile->hash);
    fputs("  \"decisions\": [\n", out);
    for (row_index = 0u; row_index < profile->decision_count; ++row_index)
    {
        const pe_plo4_tree_profile_row_t *row =
            &profile->rows[row_index];
        uint16_t action;
        size_t combo;

        fprintf(out,
                "    {\"node\": %u, \"path\": \"%s\", \"player\": %d, "
                "\"action_ids\": [",
                (unsigned)row->node_id, row->path, (int)row->player);
        for (action = 0u; action < row->action_count; ++action)
            fprintf(out, "%s\"%s\"", action == 0u ? "" : ", ",
                    row->action_ids[action]);
        fputs("], \"probabilities\": [", out);
        for (action = 0u; action < row->action_count; ++action)
        {
            if (action > 0u)
                fputs(", ", out);
            fputc('[', out);
            for (combo = 0u; combo < profile->combo_width; ++combo)
                fprintf(out, "%s%.17g", combo == 0u ? "" : ", ",
                        row->probabilities[(size_t)action *
                                               profile->combo_width +
                                           combo]);
            fputc(']', out);
        }
        fputs("]}", out);
        fputs(row_index + 1u < profile->decision_count ? ",\n" : "\n", out);
    }
    fputs("  ]\n}\n", out);
    return ferror(out) ? -1 : 0;
}
