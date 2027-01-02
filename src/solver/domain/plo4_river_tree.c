/*
 * plo4_river_tree.c - weighted PLO4 river ranges and versioned tree (issue 629)
 */

#include <poker_eval/solver/pe_plo4_river_tree.h>
#include <poker_eval/solver/pe_river_preflight.h>
#include <poker_eval/solver/pe_storage.h>
#include <poker_eval/solver/pe_batch.h>
#include <poker_eval/solver/pe_plo4_tree_profile.h>
#include <poker_eval/solver/pe_plo4_mass_index.h>
#include <poker_eval/solver/pe_showdown.h>

#include <ctype.h>
#include <float.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#define PLO4_TREE_EPSILON 1e-9
#define PLO4_TREE_EARLY_ACTION_EXTRA 2u
#define PLO4_TREE_ACTION_CAPACITY \
    (PE_PLO4_RIVER_TREE_MAX_ACTIONS + PLO4_TREE_EARLY_ACTION_EXTRA)

/* ---------------------------------------------------------------------- */
/* Small local SHA-256 (same digest format as tools/pe_sha256.c).          */
/* ---------------------------------------------------------------------- */

typedef struct
{
    uint32_t state[8];
    uint64_t bit_count;
    unsigned char block[64];
    size_t block_size;
} tree_sha256_ctx_t;

static const uint32_t tree_sha256_constants[64] = {
    UINT32_C(0x428a2f98), UINT32_C(0x71374491), UINT32_C(0xb5c0fbcf),
    UINT32_C(0xe9b5dba5), UINT32_C(0x3956c25b), UINT32_C(0x59f111f1),
    UINT32_C(0x923f82a4), UINT32_C(0xab1c5ed5), UINT32_C(0xd807aa98),
    UINT32_C(0x12835b01), UINT32_C(0x243185be), UINT32_C(0x550c7dc3),
    UINT32_C(0x72be5d74), UINT32_C(0x80deb1fe), UINT32_C(0x9bdc06a7),
    UINT32_C(0xc19bf174), UINT32_C(0xe49b69c1), UINT32_C(0xefbe4786),
    UINT32_C(0x0fc19dc6), UINT32_C(0x240ca1cc), UINT32_C(0x2de92c6f),
    UINT32_C(0x4a7484aa), UINT32_C(0x5cb0a9dc), UINT32_C(0x76f988da),
    UINT32_C(0x983e5152), UINT32_C(0xa831c66d), UINT32_C(0xb00327c8),
    UINT32_C(0xbf597fc7), UINT32_C(0xc6e00bf3), UINT32_C(0xd5a79147),
    UINT32_C(0x06ca6351), UINT32_C(0x14292967), UINT32_C(0x27b70a85),
    UINT32_C(0x2e1b2138), UINT32_C(0x4d2c6dfc), UINT32_C(0x53380d13),
    UINT32_C(0x650a7354), UINT32_C(0x766a0abb), UINT32_C(0x81c2c92e),
    UINT32_C(0x92722c85), UINT32_C(0xa2bfe8a1), UINT32_C(0xa81a664b),
    UINT32_C(0xc24b8b70), UINT32_C(0xc76c51a3), UINT32_C(0xd192e819),
    UINT32_C(0xd6990624), UINT32_C(0xf40e3585), UINT32_C(0x106aa070),
    UINT32_C(0x19a4c116), UINT32_C(0x1e376c08), UINT32_C(0x2748774c),
    UINT32_C(0x34b0bcb5), UINT32_C(0x391c0cb3), UINT32_C(0x4ed8aa4a),
    UINT32_C(0x5b9cca4f), UINT32_C(0x682e6ff3), UINT32_C(0x748f82ee),
    UINT32_C(0x78a5636f), UINT32_C(0x84c87814), UINT32_C(0x8cc70208),
    UINT32_C(0x90befffa), UINT32_C(0xa4506ceb), UINT32_C(0xbef9a3f7),
    UINT32_C(0xc67178f2)
};

static uint32_t tree_rotr(uint32_t value, unsigned shift)
{
    return (value >> shift) | (value << (32u - shift));
}

static uint32_t tree_read_u32_be(const unsigned char *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

static void tree_sha256_init(tree_sha256_ctx_t *ctx)
{
    ctx->state[0] = UINT32_C(0x6a09e667);
    ctx->state[1] = UINT32_C(0xbb67ae85);
    ctx->state[2] = UINT32_C(0x3c6ef372);
    ctx->state[3] = UINT32_C(0xa54ff53a);
    ctx->state[4] = UINT32_C(0x510e527f);
    ctx->state[5] = UINT32_C(0x9b05688c);
    ctx->state[6] = UINT32_C(0x1f83d9ab);
    ctx->state[7] = UINT32_C(0x5be0cd19);
    ctx->bit_count = 0u;
    ctx->block_size = 0u;
}

static void tree_sha256_transform(tree_sha256_ctx_t *ctx,
                                  const unsigned char block[64])
{
    uint32_t w[64];
    uint32_t a, b, c, d, e, f, g, h;
    size_t i;

    for (i = 0u; i < 16u; ++i)
        w[i] = tree_read_u32_be(block + i * 4u);
    for (i = 16u; i < 64u; ++i)
    {
        uint32_t x = w[i - 15u];
        uint32_t y = w[i - 2u];
        uint32_t s0 = tree_rotr(x, 7u) ^ tree_rotr(x, 18u) ^ (x >> 3);
        uint32_t s1 = tree_rotr(y, 17u) ^ tree_rotr(y, 19u) ^ (y >> 10);
        w[i] = w[i - 16u] + s0 + w[i - 7u] + s1;
    }
    a = ctx->state[0];
    b = ctx->state[1];
    c = ctx->state[2];
    d = ctx->state[3];
    e = ctx->state[4];
    f = ctx->state[5];
    g = ctx->state[6];
    h = ctx->state[7];
    for (i = 0u; i < 64u; ++i)
    {
        uint32_t s1 = tree_rotr(e, 6u) ^ tree_rotr(e, 11u) ^
                      tree_rotr(e, 25u);
        uint32_t choose = (e & f) ^ (~e & g);
        uint32_t t1 = h + s1 + choose + tree_sha256_constants[i] + w[i];
        uint32_t s0 = tree_rotr(a, 2u) ^ tree_rotr(a, 13u) ^
                      tree_rotr(a, 22u);
        uint32_t majority = (a & b) ^ (a & c) ^ (b & c);
        uint32_t t2 = s0 + majority;
        h = g;
        g = f;
        f = e;
        e = d + t1;
        d = c;
        c = b;
        b = a;
        a = t1 + t2;
    }
    ctx->state[0] += a;
    ctx->state[1] += b;
    ctx->state[2] += c;
    ctx->state[3] += d;
    ctx->state[4] += e;
    ctx->state[5] += f;
    ctx->state[6] += g;
    ctx->state[7] += h;
}

static void tree_sha256_update(tree_sha256_ctx_t *ctx,
                               const unsigned char *data, size_t size)
{
    size_t offset = 0u;

    ctx->bit_count += (uint64_t)size * 8u;
    while (offset < size)
    {
        size_t take = sizeof(ctx->block) - ctx->block_size;
        if (take > size - offset)
            take = size - offset;
        memcpy(ctx->block + ctx->block_size, data + offset, take);
        ctx->block_size += take;
        offset += take;
        if (ctx->block_size == sizeof(ctx->block))
        {
            tree_sha256_transform(ctx, ctx->block);
            ctx->block_size = 0u;
        }
    }
}

static void tree_sha256_final(tree_sha256_ctx_t *ctx, unsigned char digest[32])
{
    unsigned char pad = 0x80u;
    unsigned char length[8];
    uint64_t bits = ctx->bit_count;
    size_t i;

    tree_sha256_update(ctx, &pad, 1u);
    while (ctx->block_size != 56u)
    {
        unsigned char zero = 0u;
        tree_sha256_update(ctx, &zero, 1u);
    }
    for (i = 0u; i < 8u; ++i)
        length[7u - i] = (unsigned char)(bits >> (i * 8u));
    tree_sha256_update(ctx, length, 8u);
    for (i = 0u; i < 8u; ++i)
    {
        digest[i * 4u] = (unsigned char)(ctx->state[i] >> 24);
        digest[i * 4u + 1u] = (unsigned char)(ctx->state[i] >> 16);
        digest[i * 4u + 2u] = (unsigned char)(ctx->state[i] >> 8);
        digest[i * 4u + 3u] = (unsigned char)ctx->state[i];
    }
}

static void tree_hash_hex(const unsigned char digest[32], char out[72])
{
    static const char hex[] = "0123456789abcdef";
    size_t i;

    memcpy(out, "sha256:", 7u);
    for (i = 0u; i < 32u; ++i)
    {
        out[7u + i * 2u] = hex[digest[i] >> 4];
        out[8u + i * 2u] = hex[digest[i] & 0x0fu];
    }
    out[71] = '\0';
}

/* ---------------------------------------------------------------------- */
/* Canonical text buffer for hashing.                                      */
/* ---------------------------------------------------------------------- */

typedef struct
{
    char *data;
    size_t length;
    size_t capacity;
    int failed;
    tree_sha256_ctx_t *stream;
} tree_text_t;

/* Hash large canonical representations incrementally. The caller owns the
   context until tree_text_finish_hash returns. */
static void tree_text_start_stream(tree_text_t *text, tree_sha256_ctx_t *stream)
{
    memset(text, 0, sizeof(*text));
    tree_sha256_init(stream);
    text->stream = stream;
}

static void tree_text_reserve(tree_text_t *text, size_t extra)
{
    size_t needed;
    char *grown;
    size_t capacity;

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

static void tree_text_append(tree_text_t *text, const char *value)
{
    size_t length;
    if (!value)
        value = "";
    length = strlen(value);
    if (text->stream)
    {
        tree_sha256_update(text->stream, (const unsigned char *)value, length);
        return;
    }
    tree_text_reserve(text, length);
    if (text->failed)
        return;
    memcpy(text->data + text->length, value, length);
    text->length += length;
    text->data[text->length] = '\0';
}

static void tree_text_append_double(tree_text_t *text, double value)
{
    uint64_t bits = 0u;
    char buffer[24];
    memcpy(&bits, &value, sizeof(bits));
    (void)snprintf(buffer, sizeof(buffer), "%016llx",
                   (unsigned long long)bits);
    tree_text_append(text, buffer);
}

static void tree_text_append_u64(tree_text_t *text, uint64_t value)
{
    char buffer[24];
    (void)snprintf(buffer, sizeof(buffer), "%llu",
                   (unsigned long long)value);
    tree_text_append(text, buffer);
}

static void tree_text_append_i64(tree_text_t *text, int64_t value)
{
    char buffer[24];
    (void)snprintf(buffer, sizeof(buffer), "%lld",
                   (long long)value);
    tree_text_append(text, buffer);
}

static void tree_text_finish_hash(tree_text_t *text, char out_hash[72])
{
    tree_sha256_ctx_t ctx;
    unsigned char digest[32];

    if (text->stream)
        tree_sha256_final(text->stream, digest);
    else
    {
        tree_sha256_init(&ctx);
        if (!text->failed && text->length > 0u)
            tree_sha256_update(&ctx,
                               (const unsigned char *)text->data, text->length);
        tree_sha256_final(&ctx, digest);
    }
    tree_hash_hex(digest, out_hash);
    free(text->data);
    text->data = NULL;
    text->length = 0u;
    text->capacity = 0u;
}

/* ---------------------------------------------------------------------- */
/* Range parsing.                                                          */
/* ---------------------------------------------------------------------- */

static int tree_rank_value(char rank)
{
    const char *ranks = "23456789TJQKA";
    const char *found = strchr(ranks, rank);
    return found ? (int)(found - ranks) : -1;
}

static int tree_suit_value(char suit)
{
    const char *suits = "cdhs";
    const char *found = strchr(suits, suit);
    if (found)
        return (int)(found - suits);
    if (suit == 'C')
        return 0;
    if (suit == 'D')
        return 1;
    if (suit == 'H')
        return 2;
    if (suit == 'S')
        return 3;
    return -1;
}

static int tree_card_from_text(char rank, char suit)
{
    int r = tree_rank_value(rank);
    int s = tree_suit_value(suit);
    if (r < 0 || s < 0)
        return -1;
    return r + 13 * s;
}

static uint64_t tree_mask_key(mask_t mask)
{
    uint64_t key = 0u;
    int card;

    for (card = 0; card < MODERN_DECK_SIZE; ++card)
        if (mask_is_set(mask, card))
            key |= UINT64_C(1) << (unsigned)card;
    return key;
}

static int tree_combo_compare(const void *left, const void *right)
{
    const pe_omaha_combo_t *a = (const pe_omaha_combo_t *)left;
    const pe_omaha_combo_t *b = (const pe_omaha_combo_t *)right;
    uint64_t ka = tree_mask_key(a->cards);
    uint64_t kb = tree_mask_key(b->cards);
    if (ka < kb)
        return -1;
    return ka > kb ? 1 : 0;
}

static int tree_parse_weight(const char *text, double *out)
{
    char *end = NULL;
    double value;

    if (!text || !*text || !out || isspace((unsigned char)*text))
        return -1;
    value = strtod(text, &end);
    if (end == text || *end != '\0' || !(value >= 0.0) ||
        !(value <= DBL_MAX))
        return -1;
    *out = value;
    return 0;
}

static int tree_parse_entry(const char *begin, const char *end,
                            mask_t board, pe_omaha_combo_t *out)
{
    const char *colon = NULL;
    const char *cursor;
    char cards[16];
    size_t card_length = 0u;
    size_t i;
    mask_t hand = MASK_EMPTY;
    double weight = 1.0;

    while (begin < end && isspace((unsigned char)*begin))
        ++begin;
    while (end > begin && isspace((unsigned char)*(end - 1)))
        --end;
    if (begin == end)
        return -1;
    for (cursor = begin; cursor < end; ++cursor)
    {
        if (*cursor == ':')
        {
            if (colon)
                return -1;
            colon = cursor;
        }
        else if (isspace((unsigned char)*cursor))
            return -1;
    }
    {
        const char *cards_end = colon ? colon : end;
        if (colon)
        {
            char weight_text[64];
            size_t weight_length = (size_t)(end - (colon + 1));
            if (weight_length == 0u ||
                weight_length >= sizeof(weight_text))
                return -1;
            memcpy(weight_text, colon + 1, weight_length);
            weight_text[weight_length] = '\0';
            if (tree_parse_weight(weight_text, &weight) != 0)
                return -1;
        }
        card_length = (size_t)(cards_end - begin);
        if (card_length != 8u || card_length >= sizeof(cards))
            return -1;
        memcpy(cards, begin, card_length);
        cards[card_length] = '\0';
    }
    for (i = 0u; i < card_length; i += 2u)
    {
        int card = tree_card_from_text(cards[i], cards[i + 1u]);
        if (card < 0 || mask_is_set(hand, card) ||
            mask_is_set(board, card))
            return -1;
        hand = mask_set(hand, card);
    }
    if (mask_popcount(hand) != 4 || !mask_is_valid(hand) ||
        (hand & board) != 0u)
        return -1;
    out->cards = hand;
    out->weight = weight;
    return 0;
}

void pe_plo4_weighted_range_free(pe_plo4_weighted_range_t *range)
{
    if (!range)
        return;
    free(range->combos);
    memset(range, 0, sizeof(*range));
}

int pe_plo4_weighted_range_hash(const pe_plo4_weighted_range_t *range,
                                char out_hash[72])
{
    tree_text_t text;
    tree_sha256_ctx_t stream;
    size_t i;

    if (!range || !out_hash || (range->count > 0u && !range->combos))
        return -1;
    tree_text_start_stream(&text, &stream);
    tree_text_append(&text, "pe-plo4-weighted-range/v1|");
    tree_text_append_u64(&text, (uint64_t)range->count);
    tree_text_append(&text, "|");
    for (i = 0u; i < range->count; ++i)
    {
        int card;
        int found = 0;
        tree_text_append(&text, "[");
        for (card = 0; card < MODERN_DECK_SIZE; ++card)
        {
            if (mask_is_set(range->combos[i].cards, card))
            {
                if (found)
                    tree_text_append(&text, ",");
                tree_text_append_i64(&text, (int64_t)card);
                ++found;
            }
        }
        tree_text_append(&text, "]:");
        tree_text_append_double(&text, range->combos[i].weight);
        tree_text_append(&text, ";");
    }
    if (text.failed)
    {
        free(text.data);
        return -1;
    }
    tree_text_finish_hash(&text, out_hash);
    return 0;
}

int pe_plo4_weighted_range_parse(const char *text,
                                 mask_t board,
                                 pe_plo4_weighted_range_t *out_range)
{
    const char *cursor;
    size_t capacity = 16u;
    size_t count = 0u;
    pe_omaha_combo_t *combos;
    size_t i;
    size_t live = 0u;
    double positive_sum = 0.0;
    double declared_sum = 0.0;

    if (!text || !out_range)
        return -1;
    memset(out_range, 0, sizeof(*out_range));
    if (!mask_is_valid(board) || (mask_popcount(board) != 4 &&
                                  mask_popcount(board) != 5))
        return -1;
    combos = (pe_omaha_combo_t *)malloc(capacity * sizeof(*combos));
    if (!combos)
        return -1;
    cursor = text;
    while (*cursor != '\0')
    {
        const char *begin;
        const char *end;

        while (*cursor == ',' || isspace((unsigned char)*cursor))
            ++cursor;
        if (*cursor == '\0')
            break;
        begin = cursor;
        while (*cursor != '\0' && *cursor != ',')
            ++cursor;
        end = cursor;
        if (count == capacity)
        {
            pe_omaha_combo_t *grown;
            if (capacity >= PE_PLO4_RIVER_RANGE_MAX_COMBOS)
            {
                free(combos);
                return -1;
            }
            capacity *= 2u;
            if (capacity > PE_PLO4_RIVER_RANGE_MAX_COMBOS)
                capacity = PE_PLO4_RIVER_RANGE_MAX_COMBOS;
            grown = (pe_omaha_combo_t *)realloc(
                combos, capacity * sizeof(*grown));
            if (!grown)
            {
                free(combos);
                return -1;
            }
            combos = grown;
        }
        if (tree_parse_entry(begin, end, board, &combos[count]) != 0)
        {
            free(combos);
            return -1;
        }
        ++count;
    }
    if (count == 0u)
    {
        free(combos);
        return -1;
    }
    qsort(combos, count, sizeof(*combos), tree_combo_compare);
    for (i = 0u; i < count; ++i)
    {
        if (i > 0u &&
            tree_mask_key(combos[i].cards) ==
                tree_mask_key(combos[i - 1u].cards))
        {
            free(combos);
            return -1;
        }
        declared_sum += combos[i].weight;
        if (combos[i].weight > 0.0)
        {
            ++live;
            positive_sum += combos[i].weight;
        }
    }
    if (live == 0u || !(positive_sum > 0.0) || !(positive_sum <= DBL_MAX) ||
        !(declared_sum >= 0.0) || !(declared_sum <= DBL_MAX))
    {
        free(combos);
        return -1;
    }
    out_range->combos = combos;
    out_range->count = count;
    out_range->live_count = live;
    out_range->positive_weight_sum = positive_sum;
    out_range->declared_weight_sum = declared_sum;
    if (pe_plo4_weighted_range_hash(out_range, out_range->hash) != 0)
    {
        pe_plo4_weighted_range_free(out_range);
        return -1;
    }
    return 0;
}

/* ---------------------------------------------------------------------- */
/* Tree configuration and build.                                           */
/* ---------------------------------------------------------------------- */

static int tree_finite(double value)
{
    return value >= -DBL_MAX && value <= DBL_MAX;
}

static int tree_finite_nonnegative(double value)
{
    return value >= 0.0 && value <= DBL_MAX;
}

static int tree_finite_positive(double value)
{
    return value > 0.0 && value <= DBL_MAX;
}

void pe_plo4_river_tree_config_default(
    pe_plo4_river_tree_config_t *out_config)
{
    if (!out_config)
        return;
    memset(out_config, 0, sizeof(*out_config));
    out_config->version = PE_PLO4_RIVER_TREE_VERSION;
    out_config->pot = 20.0;
    out_config->stacks[0] = 80.0;
    out_config->stacks[1] = 80.0;
    out_config->big_blind = 2.0;
    out_config->first_to_act = 1u;
    out_config->bet_fractions[0] = 0.5;
    out_config->bet_fractions[1] = 1.0;
    out_config->bet_fraction_count = 2u;
    out_config->raise_fractions[0] = 0.5;
    out_config->raise_fractions[1] = 1.0;
    out_config->raise_fraction_count = 2u;
    out_config->min_raise = 1.0;
    out_config->pot_limit = 1;
    out_config->short_all_in = 1u;
}

static int tree_config_valid(const pe_plo4_river_tree_config_t *config, int allow_nolimit)
{
    size_t i;

    if (!config || config->version != PE_PLO4_RIVER_TREE_VERSION ||
        !tree_finite_positive(config->pot) ||
        !tree_finite_positive(config->big_blind) ||
        !tree_finite_nonnegative(config->invested[0]) ||
        !tree_finite_nonnegative(config->invested[1]) ||
        !tree_finite_positive(config->stacks[0]) ||
        !tree_finite_positive(config->stacks[1]) ||
        config->first_to_act > 1u ||
        !tree_finite_nonnegative(config->rake_fraction) ||
        config->rake_fraction > 1.0 ||
        !tree_finite_nonnegative(config->rake_cap) ||
        !tree_finite_positive(config->min_raise) ||
        (config->pot_limit != 1 && !(allow_nolimit && config->pot_limit == 0)) ||
        !tree_finite_nonnegative(config->rounding_chip) ||
        (config->all_in_action != 0u && config->all_in_action != 1u) ||
        (config->short_all_in != 0u && config->short_all_in != 1u) ||
        config->bet_fraction_count == 0u ||
        config->bet_fraction_count > PE_PLO4_RIVER_TREE_MAX_SIZES ||
        config->raise_fraction_count > PE_PLO4_RIVER_TREE_MAX_SIZES ||
        config->raise_cap > 10000u)
        return 0;
    for (i = 0u; i < config->bet_fraction_count; ++i)
        if (!tree_finite_positive(config->bet_fractions[i]) ||
            config->bet_fractions[i] > 1000.0)
            return 0;
    for (i = 0u; i < config->raise_fraction_count; ++i)
        if (!tree_finite_positive(config->raise_fractions[i]) ||
            config->raise_fractions[i] > 1000.0)
            return 0;
    if (config->rounding_chip > 0.0 &&
        config->rounding_chip > config->pot + config->stacks[0] +
                                     config->stacks[1])
        return 0;
    /* Sizes written as a fraction of the pot must describe a legal opening
     * bet at the root when they are not capped to all-in. */
    for (i = 0u; i < config->bet_fraction_count; ++i)
    {
        double raw = config->bet_fractions[i] * config->pot;
        double stack = config->stacks[config->first_to_act];
        if (raw <= PLO4_TREE_EPSILON)
            return 0;
        if (raw < config->min_raise - PLO4_TREE_EPSILON &&
            raw < stack - PLO4_TREE_EPSILON)
            return 0;
    }
    return 1;
}

static double tree_rake_for(const pe_plo4_river_tree_config_t *config,
                            double pot, int contested)
{
    double rake;

    if (!contested || !(config->rake_fraction > 0.0))
        return 0.0;
    rake = config->rake_fraction * pot;
    if (config->rake_cap > 0.0 && rake > config->rake_cap)
        rake = config->rake_cap;
    if (rake > pot)
        rake = pot;
    if (rake < 0.0)
        rake = 0.0;
    return rake;
}

typedef struct
{
    pe_plo4_river_tree_t *tree;
    pe_plo4_river_tree_config_t config;
    pe_betting_rules_t rules;
    size_t depth_limit;
    size_t node_limit;
} tree_builder_t;

static size_t tree_format_size_id(char *out, size_t out_size, double fraction)
{
    int written = snprintf(out, out_size, "%g", fraction);
    if (written < 0)
        return 0u;
    return (size_t)written;
}

static int tree_append_candidate(pe_plo4_tree_action_t *candidates,
                                 size_t *count, size_t capacity,
                                 const pe_plo4_tree_action_t *candidate)
{
    size_t i;

    for (i = 0u; i < *count; ++i)
    {
        if (candidates[i].kind == candidate->kind &&
            fabs(candidates[i].commitment - candidate->commitment) <=
                PLO4_TREE_EPSILON)
            return 0;
        if (fabs(candidates[i].commitment - candidate->commitment) <=
                PLO4_TREE_EPSILON &&
            (candidate->kind == PE_ACTION_BET ||
             candidate->kind == PE_ACTION_RAISE ||
             candidate->kind == PE_ACTION_ALL_IN) &&
            (candidates[i].kind == PE_ACTION_BET ||
             candidates[i].kind == PE_ACTION_RAISE ||
             candidates[i].kind == PE_ACTION_ALL_IN))
            return 0;
    }
    if (*count >= capacity)
        return -1;
    candidates[*count] = *candidate;
    ++(*count);
    return 0;
}

static int tree_action_candidate(pe_plo4_tree_action_t *out,
                                 pe_action_kind_t kind, double commitment,
                                 double increment, double to, double fraction,
                                 int size_index, int is_all_in,
                                 const char *id)
{
    memset(out, 0, sizeof(*out));
    out->kind = (uint8_t)kind;
    out->is_all_in = (uint8_t)is_all_in;
    out->size_index = (int16_t)size_index;
    out->fraction = fraction;
    out->commitment = commitment;
    out->to = to;
    (void)snprintf(out->id, sizeof(out->id), "%.*s",
                   (int)sizeof(out->id) - 1, id ? id : "");
    out->child = UINT32_MAX;
    out->semantic = pe_action_invalid();
    if (kind == PE_ACTION_FOLD)
        out->semantic.kind = PE_ACTION_FOLD;
    else if (kind == PE_ACTION_CHECK)
        out->semantic.kind = PE_ACTION_CHECK;
    else if (kind == PE_ACTION_CALL)
        out->semantic.kind = PE_ACTION_CALL;
    else if (kind == PE_ACTION_ALL_IN)
    {
        out->semantic.kind = PE_ACTION_ALL_IN;
        out->semantic.amount_kind = PE_AMOUNT_NONE;
    }
    else if (kind == PE_ACTION_BET || kind == PE_ACTION_RAISE)
    {
        out->semantic.kind = kind;
        out->semantic.amount_kind = PE_AMOUNT_CHIPS;
        out->semantic.amount = increment;
        out->semantic.size_index = size_index;
    }
    else
        return -1;
    return 0;
}

static double tree_round_chip(double amount, double step)
{
    double rounded;

    if (!(step > 0.0))
        return amount;
    if (amount <= 0.0)
        return 0.0;
    rounded = floor(amount / step + 1e-12) * step;
    if (rounded < 0.0)
        rounded = 0.0;
    return rounded;
}

static int tree_build_node(tree_builder_t *builder, const pe_betting_state_t *state,
                           const char *path, size_t depth,
                           uint32_t *out_id)
{
    pe_plo4_river_tree_node_t *nodes;
    pe_plo4_tree_action_t candidates[PLO4_TREE_ACTION_CAPACITY];
    size_t candidate_count = 0u;
    pe_plo4_river_tree_node_t node;
    uint32_t id;
    uint8_t player;
    double outstanding;
    double stack;
    double pot_before = state->pot;
    size_t i;

    if (depth > builder->depth_limit ||
        builder->tree->node_count >= builder->node_limit)
        return -1;
    id = (uint32_t)builder->tree->node_count;
    memset(&node, 0, sizeof(node));
    node.id = id;
    node.player = -1;
    node.winner = -1;
    node.state = *state;
    {
        int written = snprintf(node.path, sizeof(node.path), "%s", path);
        if (written < 0 || (size_t)written >= sizeof(node.path))
            return -1;
    }
    nodes = (pe_plo4_river_tree_node_t *)realloc(
        builder->tree->nodes,
        (builder->tree->node_count + 1u) * sizeof(*nodes));
    if (!nodes)
        return -1;
    builder->tree->nodes = nodes;
    builder->tree->nodes[id] = node;
    ++builder->tree->node_count;

    if (state->terminal || state->round_complete)
    {
        pe_plo4_river_tree_node_t *stored = &builder->tree->nodes[id];
        int contested = state->winner < 0;
        memset(stored->actions, 0, sizeof(stored->actions));
        stored->terminal = 1u;
        stored->showdown = contested ? 1u : 0u;
        stored->winner = (int8_t)state->winner;
        stored->terminal_pot = state->pot;
        stored->terminal_invested[0] = state->invested[0];
        stored->terminal_invested[1] = state->invested[1];
        stored->rake = tree_rake_for(&builder->config, state->pot,
                                     contested);
        if (!contested && state->winner >= 0 && state->winner < 2)
        {
            stored->payoff[state->winner] =
                state->pot - state->invested[state->winner];
            stored->payoff[1 - state->winner] =
                -state->invested[1 - state->winner];
        }
        ++builder->tree->terminal_count;
        *out_id = id;
        return 0;
    }

    player = (uint8_t)state->to_act;
    if (player >= 2u)
        return -1;
    outstanding = state->to_call > state->round_contrib[player]
                      ? state->to_call - state->round_contrib[player]
                      : 0.0;
    stack = state->stack[player];

    if (outstanding <= PLO4_TREE_EPSILON)
    {
        pe_plo4_tree_action_t candidate;
        char size_id[32];
        char id_text[40];
        if (tree_action_candidate(&candidate, PE_ACTION_CHECK, 0.0, 0.0,
                                  0.0, 0.0, -1, 0, "check") != 0 ||
            tree_append_candidate(candidates, &candidate_count,
                                  PLO4_TREE_ACTION_CAPACITY,
                                  &candidate) != 0)
            return -1;
        for (i = 0u; i < builder->config.bet_fraction_count; ++i)
        {
            double fraction = builder->config.bet_fractions[i];
            double raw = fraction * pot_before;
            double amount = raw < stack ? raw : stack;
            int capped = raw >= stack - PLO4_TREE_EPSILON;

            if (!capped)
            {
                amount = tree_round_chip(amount, builder->config.rounding_chip);
                if (amount < builder->config.min_raise - PLO4_TREE_EPSILON)
                    continue;
            }
            if (amount <= PLO4_TREE_EPSILON)
                continue;
            if (amount > stack)
                amount = stack;
            capped = amount >= stack - PLO4_TREE_EPSILON;
            if (capped)
            {
                if (tree_action_candidate(
                        &candidate, PE_ACTION_ALL_IN, stack, stack, stack,
                        fraction, (int)i, 1, "all-in") != 0)
                    return -1;
            }
            else
            {
                (void)tree_format_size_id(size_id, sizeof(size_id), fraction);
                (void)snprintf(id_text, sizeof(id_text), "bet:%s", size_id);
                if (tree_action_candidate(
                        &candidate, PE_ACTION_BET, amount, amount, amount,
                        fraction, (int)i, 0, id_text) != 0)
                    return -1;
            }
            if (tree_append_candidate(candidates, &candidate_count,
                                      PLO4_TREE_ACTION_CAPACITY,
                                      &candidate) != 0)
                return -1;
        }
        if (builder->config.all_in_action && stack > PLO4_TREE_EPSILON)
        {
            if (tree_action_candidate(&candidate, PE_ACTION_ALL_IN, stack,
                                      stack, stack, 0.0, -1, 1,
                                      "all-in") != 0 ||
                tree_append_candidate(candidates, &candidate_count,
                                      PLO4_TREE_ACTION_CAPACITY,
                                      &candidate) != 0)
                return -1;
        }
    }
    else
    {
        pe_plo4_tree_action_t candidate;
        char size_id[32];
        char id_text[40];
        double call_commit = outstanding < stack ? outstanding : stack;

        if (tree_action_candidate(&candidate, PE_ACTION_FOLD, 0.0, 0.0, 0.0,
                                  0.0, -1, 0, "fold") != 0 ||
            tree_append_candidate(candidates, &candidate_count,
                                  PLO4_TREE_ACTION_CAPACITY,
                                  &candidate) != 0)
            return -1;
        if (outstanding < stack - PLO4_TREE_EPSILON)
        {
            if (tree_action_candidate(&candidate, PE_ACTION_CALL,
                                      call_commit, call_commit,
                                      state->round_contrib[player] +
                                          call_commit,
                                      0.0, -1, 0, "call") != 0 ||
                tree_append_candidate(candidates, &candidate_count,
                                      PLO4_TREE_ACTION_CAPACITY,
                                      &candidate) != 0)
                return -1;
        }
        else
        {
            if (tree_action_candidate(&candidate, PE_ACTION_ALL_IN, stack,
                                      stack,
                                      state->round_contrib[player] + stack,
                                      0.0, -1, 1, "call-all-in") != 0 ||
                tree_append_candidate(candidates, &candidate_count,
                                      PLO4_TREE_ACTION_CAPACITY,
                                      &candidate) != 0)
                return -1;
        }
        if (stack > outstanding + PLO4_TREE_EPSILON)
        {
            double raise_base = pot_before + outstanding;
            for (i = 0u; i < builder->config.raise_fraction_count; ++i)
            {
                double fraction = builder->config.raise_fractions[i];
                double max_increment = stack - outstanding;
                double increment = fraction * raise_base;
                int capped = increment >= max_increment - PLO4_TREE_EPSILON;
                double commitment;
                double to;

                if (capped)
                    increment = max_increment;
                else
                {
                    increment = tree_round_chip(
                        increment, builder->config.rounding_chip);
                    if (increment < builder->config.min_raise -
                                        PLO4_TREE_EPSILON)
                        continue;
                }
                if (increment <= PLO4_TREE_EPSILON)
                    continue;
                if (increment > max_increment)
                    increment = max_increment;
                capped = increment >= max_increment - PLO4_TREE_EPSILON;
                if (capped && increment < builder->config.min_raise -
                                                  PLO4_TREE_EPSILON &&
                    !builder->config.short_all_in)
                    continue;
                commitment = outstanding + increment;
                to = state->round_contrib[player] + commitment;
                if (capped)
                {
                    if (tree_action_candidate(
                            &candidate, PE_ACTION_ALL_IN, stack, increment,
                            to, fraction, (int)i, 1, "all-in") != 0)
                        return -1;
                }
                else
                {
                    (void)tree_format_size_id(size_id, sizeof(size_id),
                                              fraction);
                    (void)snprintf(id_text, sizeof(id_text), "raise:%s",
                                   size_id);
                    if (tree_action_candidate(
                            &candidate, PE_ACTION_RAISE, commitment,
                            increment, to, fraction, (int)i, 0,
                            id_text) != 0)
                        return -1;
                }
                if (tree_append_candidate(candidates, &candidate_count,
                                          PLO4_TREE_ACTION_CAPACITY,
                                          &candidate) != 0)
                    return -1;
            }
        }
        if (builder->config.all_in_action && stack > PLO4_TREE_EPSILON)
        {
            double commitment = outstanding < stack ? outstanding : stack;
            if (outstanding < stack - PLO4_TREE_EPSILON)
                commitment = stack;
            if (tree_action_candidate(
                    &candidate, PE_ACTION_ALL_IN, commitment,
                    commitment - (outstanding < stack ? outstanding : stack),
                    state->round_contrib[player] + commitment, 0.0, -1, 1,
                    "all-in") != 0 ||
                tree_append_candidate(candidates, &candidate_count,
                                      PLO4_TREE_ACTION_CAPACITY,
                                      &candidate) != 0)
                return -1;
        }
    }

    {
        size_t kept = 0u;
        for (i = 0u; i < candidate_count; ++i)
        {
            if (pe_betting_action_is_legal(state, &builder->rules,
                                           &candidates[i].semantic) ==
                PE_BETTING_OK)
                candidates[kept++] = candidates[i];
        }
        candidate_count = kept;
    }
    if (candidate_count == 0u ||
        candidate_count > PE_PLO4_RIVER_TREE_MAX_ACTIONS)
        return -1;
    for (i = 0u; i < candidate_count; ++i)
    {
        pe_betting_state_t child;
        char child_path[192];
        uint32_t child_id;
        pe_betting_status_t apply_status;

        if (pe_betting_action_is_legal(state, &builder->rules,
                                       &candidates[i].semantic) !=
            PE_BETTING_OK)
            return -1;
        apply_status = pe_betting_apply_action(
            state, &builder->rules, &candidates[i].semantic, &child);
        if (apply_status != PE_BETTING_OK)
            return -1;
        {
            double actual = state->pot - child.pot;
            if (fabs(actual + candidates[i].commitment) > 1e-7)
                return -1;
        }
        {
            int written = snprintf(child_path, sizeof(child_path), "%s/%s", path,
                                   candidates[i].id);
            if (written < 0 || (size_t)written >= sizeof(child_path))
                return -1;
        }
        if (tree_build_node(builder, &child, child_path, depth + 1u,
                            &child_id) != 0)
            return -1;
        candidates[i].child = child_id;
    }
    {
        pe_plo4_river_tree_node_t *stored = &builder->tree->nodes[id];
        stored->player = (int8_t)player;
        stored->action_count = (uint16_t)candidate_count;
        if ((uint16_t)candidate_count > builder->tree->max_action_count)
            builder->tree->max_action_count = (uint16_t)candidate_count;
        for (i = 0u; i < candidate_count; ++i)
        {
            stored->actions[i] = candidates[i];
            stored->semantic[i] = candidates[i].semantic;
        }
    }
    ++builder->tree->decision_count;
    *out_id = id;
    return 0;
}

static void tree_hash_build(const pe_plo4_river_tree_t *tree, char out_hash[72])
{
    tree_text_t text;
    tree_sha256_ctx_t stream;
    const pe_plo4_river_tree_config_t *cfg = &tree->config;
    size_t i;

    tree_text_start_stream(&text, &stream);
    tree_text_append(&text, cfg->pot_limit ? "pe-plo4-river-tree/v1|" :
                                           "pe-nlhe-river-tree/v1|");
    tree_text_append_u64(&text, cfg->version);
    tree_text_append(&text, "|pot:");
    tree_text_append_double(&text, cfg->pot);
    tree_text_append(&text, "|inv:");
    tree_text_append_double(&text, cfg->invested[0]);
    tree_text_append(&text, ",");
    tree_text_append_double(&text, cfg->invested[1]);
    tree_text_append(&text, "|stack:");
    tree_text_append_double(&text, cfg->stacks[0]);
    tree_text_append(&text, ",");
    tree_text_append_double(&text, cfg->stacks[1]);
    tree_text_append(&text, "|first:");
    tree_text_append_u64(&text, cfg->first_to_act);
    tree_text_append(&text, "|rake:");
    tree_text_append_double(&text, cfg->rake_fraction);
    tree_text_append(&text, ",");
    tree_text_append_double(&text, cfg->rake_cap);
    tree_text_append(&text, "|bets:");
    for (i = 0u; i < cfg->bet_fraction_count; ++i)
    {
        tree_text_append_double(&text, cfg->bet_fractions[i]);
        tree_text_append(&text, ",");
    }
    tree_text_append(&text, "|raises:");
    for (i = 0u; i < cfg->raise_fraction_count; ++i)
    {
        tree_text_append_double(&text, cfg->raise_fractions[i]);
        tree_text_append(&text, ",");
    }
    tree_text_append(&text, "|min:");
    tree_text_append_double(&text, cfg->min_raise);
    tree_text_append(&text, "|round:");
    tree_text_append_double(&text, cfg->rounding_chip);
    tree_text_append(&text, "|allin:");
    tree_text_append_u64(&text, cfg->all_in_action);
    tree_text_append(&text, "|short:");
    tree_text_append_u64(&text, cfg->short_all_in);
    tree_text_append(&text, "|cap:");
    tree_text_append_u64(&text, cfg->raise_cap);
    tree_text_append(&text, "|nodes:");
    tree_text_append_u64(&text, tree->node_count);
    for (i = 0u; i < tree->node_count; ++i)
    {
        const pe_plo4_river_tree_node_t *node = &tree->nodes[i];
        size_t action;
        tree_text_append(&text, "\n{");
        tree_text_append_u64(&text, node->id);
        tree_text_append(&text, "|");
        tree_text_append(&text, node->path);
        tree_text_append(&text, "|p:");
        tree_text_append_i64(&text, node->player);
        tree_text_append(&text, "|t:");
        tree_text_append_u64(&text, node->terminal);
        tree_text_append(&text, "|show:");
        tree_text_append_u64(&text, node->showdown);
        tree_text_append(&text, "|w:");
        tree_text_append_i64(&text, node->winner);
        tree_text_append(&text, "|pot:");
        tree_text_append_double(&text, node->state.pot);
        tree_text_append(&text, "|tc:");
        tree_text_append_double(&text, node->state.to_call);
        tree_text_append(&text, "|mr:");
        tree_text_append_double(&text, node->state.min_raise);
        tree_text_append(&text, "|rm:");
        tree_text_append_u64(&text, node->state.raises_made);
        for (action = 0u; action < 2u; ++action)
        {
            tree_text_append(&text, "|s:");
            tree_text_append_double(&text, node->state.stack[action]);
            tree_text_append(&text, ",");
            tree_text_append_double(&text, node->state.round_contrib[action]);
            tree_text_append(&text, ",");
            tree_text_append_double(&text, node->state.invested[action]);
        }
        for (action = 0u; action < node->action_count; ++action)
        {
            const pe_plo4_tree_action_t *act = &node->actions[action];
            tree_text_append(&text, "|a:");
            tree_text_append(&text, act->id);
            tree_text_append(&text, "@");
            tree_text_append_double(&text, act->commitment);
            tree_text_append(&text, ">");
            tree_text_append_double(&text, act->to);
            tree_text_append(&text, "->");
            tree_text_append_u64(&text, act->child);
        }
        if (node->terminal)
        {
            tree_text_append(&text, "|tp:");
            tree_text_append_double(&text, node->terminal_pot);
            tree_text_append(&text, "|tr:");
            tree_text_append_double(&text, node->rake);
            tree_text_append(&text, "|pay:");
            tree_text_append_double(&text, node->payoff[0]);
            tree_text_append(&text, ",");
            tree_text_append_double(&text, node->payoff[1]);
        }
        tree_text_append(&text, "}");
    }
    tree_text_finish_hash(&text, out_hash);
}

void pe_plo4_river_tree_free(pe_plo4_river_tree_t *tree)
{
    if (!tree)
        return;
    free(tree->nodes);
    memset(tree, 0, sizeof(*tree));
}

static int tree_build_bounded(const pe_plo4_river_tree_config_t *config,
                              int allow_nolimit, size_t node_limit,
                              pe_plo4_river_tree_t *out_tree)
{
    tree_builder_t builder;
    pe_betting_status_t status;
    uint32_t root_id = 0u;

    if (!config || !out_tree)
        return -1;
    memset(out_tree, 0, sizeof(*out_tree));
    if (!tree_config_valid(config, allow_nolimit) || node_limit == 0u ||
        node_limit > PE_PLO4_RIVER_TREE_MAX_NODES)
        return -1;
    memset(&builder, 0, sizeof(builder));
    builder.config = *config;
    builder.tree = out_tree;
    builder.depth_limit = PE_PLO4_RIVER_TREE_MAX_DEPTH;
    builder.node_limit = node_limit;
    out_tree->version = config->version;
    out_tree->config = *config;
    pe_betting_rules_default(&builder.rules, 2u);
    builder.rules.min_raise = config->min_raise;
    builder.rules.pot_limit = config->pot_limit;
    builder.rules.raise_cap = (int)config->raise_cap;
    status = pe_betting_state_init(&out_tree->root, &builder.rules,
                                   config->stacks, 2u,
                                   (int)config->first_to_act, config->pot,
                                   0.0);
    if (status != PE_BETTING_OK)
        return -1;
    out_tree->root.invested[0] = config->invested[0];
    out_tree->root.invested[1] = config->invested[1];
    out_tree->rules = builder.rules;
    if (tree_build_node(&builder, &out_tree->root, "r", 0u, &root_id) != 0 ||
        root_id != 0u)
    {
        pe_plo4_river_tree_free(out_tree);
        return -1;
    }
    tree_hash_build(out_tree, out_tree->hash);
    if (!out_tree->hash[0])
    {
        pe_plo4_river_tree_free(out_tree);
        return -1;
    }
    return 0;
}

int pe_plo4_river_tree_build(const pe_plo4_river_tree_config_t *config,
                             pe_plo4_river_tree_t *out_tree)
{
    return tree_build_bounded(config, 0, PE_PLO4_RIVER_TREE_MAX_NODES, out_tree);
}

static int preflight_add(uint64_t *value, uint64_t addition)
{
    if (*value > UINT64_MAX - addition) return -1;
    *value += addition;
    return 0;
}

/* Hash values explicitly instead of hashing C structs with padding or
   platform-dependent enum representations. Tree identity covers betting rules. */
static int preflight_identity(const pe_river_preflight_config_t *cfg,
                              const pe_execution_plan_t *plan,
                              const char *tree_hash, char out[72])
{
    tree_text_t text;
    memset(&text, 0, sizeof(text));
    tree_text_append(&text, "pe-river-preflight/v5|");
    tree_text_append(&text, tree_hash);
#define ADD_INTEGER(value) do { tree_text_append(&text, "|"); \
    tree_text_append_u64(&text, (uint64_t)(value)); } while (0)
#define ADD_DOUBLE(value) do { tree_text_append(&text, "|"); \
    tree_text_append_double(&text, (value)); } while (0)
    ADD_INTEGER(cfg->model);
    ADD_DOUBLE(cfg->betting.big_blind);
    ADD_INTEGER(sizeof(pe_plo4_river_tree_node_t));
    ADD_INTEGER(cfg->combos[0]); ADD_INTEGER(cfg->combos[1]); ADD_INTEGER(cfg->max_nodes);
    ADD_INTEGER(cfg->host_budget_bytes); ADD_INTEGER(cfg->device_budget_bytes);
    ADD_INTEGER(cfg->thread_scratch_bytes); ADD_INTEGER(cfg->locked_bytes);
    ADD_INTEGER(cfg->terminal_bytes); ADD_INTEGER(cfg->checkpoint_bytes);
    ADD_INTEGER(cfg->checkpoint_budget_bytes);
    ADD_INTEGER(cfg->device_extra_bytes); ADD_INTEGER(cfg->shared_bytes);
    ADD_INTEGER(cfg->device_available); ADD_INTEGER(cfg->unified_memory);
    ADD_INTEGER(plan->traversal); ADD_INTEGER(plan->regret); ADD_INTEGER(plan->policy);
    ADD_INTEGER(plan->averaging); ADD_INTEGER(plan->pruning);
    ADD_INTEGER(plan->stages.traversal); ADD_INTEGER(plan->stages.update);
    ADD_INTEGER(plan->stages.terminal_eval); ADD_INTEGER(plan->precision);
    ADD_INTEGER(plan->storage_policy); ADD_INTEGER(plan->cpu_threads);
    ADD_INTEGER(plan->deterministic); ADD_INTEGER(plan->simd_kernel);
    ADD_INTEGER(plan->pcfr_schedule); ADD_INTEGER(plan->pcfr_schedule_horizon);
    ADD_INTEGER(plan->wop_warmup_iterations); ADD_INTEGER(plan->vad_warmup_iterations);
    ADD_INTEGER(plan->experimental_ablation);
    ADD_DOUBLE(plan->precision_error_budget);
    ADD_DOUBLE(plan->pdcfr_alpha); ADD_DOUBLE(plan->pdcfr_gamma);
#undef ADD_INTEGER
#undef ADD_DOUBLE
    if (text.failed) { free(text.data); return -1; }
    tree_text_finish_hash(&text, out);
    return 0;
}

/* A borrowed tree is used by the lane adapter, which already owns the
   validated tree. Avoid allocating a second copy during its preflight. */
static int river_preflight(const pe_river_preflight_config_t *config,
    const pe_execution_plan_t *plan, pe_river_preflight_report_t *out,
    const pe_plo4_river_tree_t *borrowed)
{
    pe_plo4_river_tree_t tree;
    pe_problem_config_t shape;
    uint64_t total, reserved, tree_bytes, build_peak;
    size_t i;
    int gpu;

    if (!config || !plan || !out) return -1;
    memset(out, 0, sizeof(*out));
    out->verdict = PE_PREFLIGHT_INDETERMINATE;
    out->reason = "invalid model, plan, or dimensions";
    if (!plan->valid || !config->combos[0] || !config->combos[1] ||
        (config->model != PE_RIVER_NLHE && config->model != PE_RIVER_PLO4) ||
        config->betting.pot_limit != (config->model == PE_RIVER_PLO4)) return 0;
    if (config->combos[0] > (config->model == PE_RIVER_NLHE ? 1326u : PE_PLO4_RIVER_RANGE_MAX_COMBOS) ||
        config->combos[1] > (config->model == PE_RIVER_NLHE ? 1326u : PE_PLO4_RIVER_RANGE_MAX_COMBOS)) return 0;
    if (config->model == PE_RIVER_PLO4)
    {
        for (i = 0u; i < config->betting.bet_fraction_count && i < PE_PLO4_RIVER_TREE_MAX_SIZES; ++i)
            if (config->betting.bet_fractions[i] > 1.0) return 0;
        for (i = 0u; i < config->betting.raise_fraction_count && i < PE_PLO4_RIVER_TREE_MAX_SIZES; ++i)
            if (config->betting.raise_fractions[i] > 1.0) return 0;
    }
    out->reason = "invalid betting configuration or tree exceeds node/depth limit";
    if (borrowed)
    {
        if (!borrowed->nodes || !borrowed->node_count || borrowed->node_count > config->max_nodes)
            return 0;
        tree = *borrowed;
    }
    else if (tree_build_bounded(&config->betting, 1, config->max_nodes, &tree) != 0)
        return 0;
    /* A capped or rounded size can collapse onto another root action. Do not
       silently certify a tree that omitted a requested opening size. */
    for (i = 0u; i < config->betting.bet_fraction_count; ++i)
    {
        size_t a;
        for (a = 0u; a < tree.nodes[0].action_count; ++a)
            if (tree.nodes[0].actions[a].size_index == (int)i) break;
        if (a == tree.nodes[0].action_count)
        {
            if (!borrowed) pe_plo4_river_tree_free(&tree);
            out->reason = "requested opening sizes collapse or are illegal";
            return 0;
        }
    }
    out->nodes = tree.node_count;
    out->decisions = tree.decision_count;
    out->terminals = tree.terminal_count;
    /* Each node is appended with realloc. If it moves, the final growth can
       temporarily retain both the old and new arrays. The builder's node
       limit bounds these products well below UINT64_MAX. */
    tree_bytes = (uint64_t)tree.node_count * sizeof(*tree.nodes);
    build_peak = tree_bytes + (uint64_t)(tree.node_count - 1u) * sizeof(*tree.nodes);
    out->tree_bytes = tree_bytes;
    out->tree_build_peak_bytes = build_peak;
    {
        int written = snprintf(out->tree_hash, sizeof(out->tree_hash), "%.*s",
                               (int)sizeof(tree.hash), tree.hash);
        if (written < 0 || (size_t)written >= sizeof(out->tree_hash))
        {
            if (!borrowed) pe_plo4_river_tree_free(&tree);
            out->reason = "tree hash exceeds report capacity";
            return 0;
        }
    }
    for (i = 0u; i < tree.node_count; ++i)
    {
        const pe_plo4_river_tree_node_t *node = &tree.nodes[i];
        if (!node->terminal)
        {
            int player = node->player;
            double outstanding = node->state.to_call - node->state.round_contrib[player];
            if (outstanding > PLO4_TREE_EPSILON &&
                node->state.stack[player] > outstanding + PLO4_TREE_EPSILON &&
                (!config->betting.raise_cap ||
                 node->state.raises_made < config->betting.raise_cap))
            {
                for (size_t r = 0; r < config->betting.raise_fraction_count; ++r)
                {
                    size_t a;
                    for (a = 0; a < node->action_count; ++a)
                        if (node->actions[a].size_index == (int)r) break;
                    if (a == node->action_count)
                    {
                        if (!borrowed) pe_plo4_river_tree_free(&tree);
                        out->reason = "requested raise sizes collapse or are illegal";
                        return 0;
                    }
                }
            }
            out->actions += node->action_count;
            ++out->seat_decisions[node->player];
            out->seat_infosets[node->player] += config->combos[node->player];
            out->seat_slots[node->player] += (uint64_t)node->action_count * config->combos[node->player];
            out->slots += (uint64_t)node->action_count * config->combos[node->player];
        }
    }
    shape.expected_infosets = tree.decision_count;
    shape.expected_actions = tree.max_action_count;
    shape.expected_combos = config->combos[0] > config->combos[1]
                                ? config->combos[0] : config->combos[1];
    if (!borrowed) pe_plo4_river_tree_free(&tree);
    out->reason = "memory estimate overflow or empty tree";
    if (pe_plan_estimate(plan, &shape, 0, &out->plan, NULL) != PE_VALID_OK) return 0;
    out->reason = "storage capacity overflow or unsupported precision";
    if (pe_storage_reserved_estimate(out->plan.infosets, out->plan.slots,
                                     plan->precision, out->plan.value_arrays, &reserved)) return 0;
    if (reserved > out->plan.storage_bytes)
    {
        if (preflight_add(&out->plan.host_bytes, reserved - out->plan.storage_bytes)) return 0;
        out->plan.storage_bytes = reserved;
    }
    out->reason = "sampled tree growth is unknown";
    if (plan->traversal != PE_TRAVERSAL_FULL_VECTOR &&
        plan->traversal != PE_TRAVERSAL_FULL_SCALAR) return 0;
    gpu = pe_compute_kind_is_gpu(plan->stages.traversal) ||
          pe_compute_kind_is_gpu(plan->stages.update) ||
          pe_compute_kind_is_gpu(plan->stages.terminal_eval);
    out->reason = "requested device is unavailable";
    if ((gpu || config->device_extra_bytes) && !config->device_available) return 0;
    /* The plan currently estimates device value arrays for traversal/update.
       A terminal-only GPU needs a caller-declared allocation allowance. */
    if (pe_compute_kind_is_gpu(plan->stages.terminal_eval) &&
        !pe_compute_kind_is_gpu(plan->stages.traversal) &&
        !pe_compute_kind_is_gpu(plan->stages.update) && !config->device_extra_bytes)
    {
        out->reason = "terminal device allocation is unknown";
        return 0;
    }
    out->reason = "additional allocations or shared memory are unknown";
    if (config->thread_scratch_bytes == UINT64_MAX || config->locked_bytes == UINT64_MAX ||
        config->terminal_bytes == UINT64_MAX || config->checkpoint_bytes == UINT64_MAX ||
        config->device_extra_bytes == UINT64_MAX ||
        config->shared_bytes == UINT64_MAX) return 0;
    out->host_peak_bytes = out->plan.host_bytes;
    out->device_peak_bytes = out->plan.device_bytes;
    /* CUDA/HIP allocate a slot index and two float deltas per update.
       The reduced batch contains at most one update per planned slot. */
    if (plan->stages.update == PE_COMPUTE_CUDA || plan->stages.update == PE_COMPUTE_HIP)
    {
        const uint64_t update_slot_bytes = sizeof(uint32_t) + 2u * sizeof(float);
        if (out->plan.slots > UINT64_MAX / update_slot_bytes ||
            preflight_add(&out->device_peak_bytes, out->plan.slots * update_slot_bytes)) return 0;
    }
    out->checkpoint_bytes = config->checkpoint_bytes;
    out->thread_scratch_bytes = config->thread_scratch_bytes;
    out->locked_bytes = config->locked_bytes;
    out->terminal_bytes = config->terminal_bytes;
    out->shared_bytes = config->shared_bytes;
    out->reason = "memory estimate overflow or invalid shared allocation";
    if (preflight_add(&out->host_peak_bytes, tree_bytes) ||
        preflight_add(&out->host_peak_bytes, config->thread_scratch_bytes) ||
        preflight_add(&out->host_peak_bytes, config->locked_bytes) ||
        preflight_add(&out->host_peak_bytes, config->terminal_bytes) ||
        preflight_add(&out->device_peak_bytes, config->device_extra_bytes) ||
        (!config->unified_memory && out->shared_bytes != 0u) ||
        /* The tree is allocated by the host builder and cannot be shared
           with a device. Subtracting it would understate the solve peak. */
        out->shared_bytes > out->host_peak_bytes - tree_bytes ||
        out->shared_bytes > out->device_peak_bytes) return 0;
    /* The solve starts after the tree is built. Keep its host allocation
       separate from the construction peak when computing the unified union. */
    out->solve_host_bytes = out->host_peak_bytes;
    total = out->solve_host_bytes;
    if (config->unified_memory) {
        total -= out->shared_bytes;
        if (preflight_add(&total, out->device_peak_bytes)) return 0;
    }
    if (out->host_peak_bytes < build_peak) out->host_peak_bytes = build_peak;
    if (total < build_peak) total = build_peak;
    out->budgeted_host_bytes = total;
    if (preflight_identity(config, plan, out->tree_hash, out->estimate_hash))
    {
        out->reason = "cannot allocate estimate identity";
        return 0;
    }
    out->verdict = ((config->host_budget_bytes && total > config->host_budget_bytes) ||
                    (config->device_budget_bytes &&
                     out->device_peak_bytes > config->device_budget_bytes) ||
                    (config->checkpoint_budget_bytes &&
                     out->checkpoint_bytes > config->checkpoint_budget_bytes))
                       ? PE_PREFLIGHT_EXCEEDS : PE_PREFLIGHT_FITS;
    out->reason = out->verdict == PE_PREFLIGHT_FITS
                      ? "estimated memory and checkpoint size fit declared budgets"
                      : "estimated memory or checkpoint size exceeds a declared budget";
    return 0;
}

int pe_river_preflight(const pe_river_preflight_config_t *config,
                       const pe_execution_plan_t *plan,
                       pe_river_preflight_report_t *out)
{
    return river_preflight(config, plan, out, NULL);
}

/* Check the borrowed builder output before using its counts and identity. */
static int preflight_tree_valid(const pe_plo4_river_tree_t *tree)
{
    size_t decisions = 0u, terminals = 0u;
    uint16_t max_actions = 0u;
    char hash[72] = {0};
    if (!tree_config_valid(&tree->config, 0) || tree->version != tree->config.version ||
        !memchr(tree->hash, 0, sizeof(tree->hash))) return 0;
    for (size_t i = 0u; i < tree->node_count; ++i)
    {
        const pe_plo4_river_tree_node_t *node = &tree->nodes[i];
        if (node->id != i || node->terminal > 1u || !memchr(node->path, 0, sizeof(node->path)) ||
            node->action_count > PE_PLO4_RIVER_TREE_MAX_ACTIONS) return 0;
        if (node->terminal) { ++terminals; continue; }
        if (node->player < 0 || node->player > 1 || !node->action_count) return 0;
        ++decisions;
        if (node->action_count > max_actions) max_actions = node->action_count;
        for (size_t a = 0u; a < node->action_count; ++a)
            if (node->actions[a].child >= tree->node_count ||
                !memchr(node->actions[a].id, 0, sizeof(node->actions[a].id))) return 0;
    }
    if (decisions != tree->decision_count || terminals != tree->terminal_count ||
        max_actions != tree->max_action_count) return 0;
    tree_hash_build(tree, hash);
    return hash[0] && strcmp(hash, tree->hash) == 0;
}

int pe_plo4_lane_river_preflight(const pe_plo4_river_tree_t *tree,
    const uint32_t combos[2], const pe_execution_plan_t *plan,
    uint64_t host_budget_bytes, int cached_blockers, int frozen_profile, int device_available,
    pe_river_preflight_report_t *out)
{
    pe_river_preflight_config_t cfg = {0};
    uint64_t actions = 0u, values, value_capacity = 64u;
    uint64_t groups = 16u, index_capacity = 32u;
    uint64_t depth = PE_PLO4_RIVER_TREE_MAX_DEPTH + 1u, frame, width;
    if (!tree || !tree->nodes || !combos || !plan || !out ||
        !tree->node_count || tree->node_count > PE_PLO4_RIVER_TREE_MAX_NODES ||
        tree->decision_count > tree->node_count ||
        tree->max_action_count > PE_PLO4_RIVER_TREE_MAX_ACTIONS + 2u ||
        !combos[0] || !combos[1] || combos[0] > PE_PLO4_RIVER_RANGE_MAX_COMBOS ||
        combos[1] > PE_PLO4_RIVER_RANGE_MAX_COMBOS || !preflight_tree_valid(tree)) return -1;
    width = combos[0] > combos[1] ? combos[0] : combos[1];
    cfg.model = PE_RIVER_PLO4;
    cfg.betting = tree->config;
    cfg.combos[0] = combos[0]; cfg.combos[1] = combos[1];
    cfg.max_nodes = PE_PLO4_RIVER_TREE_MAX_NODES;
    cfg.host_budget_bytes = host_budget_bytes;
    cfg.device_available = device_available;
    /* Builder limits bound the products and capacity growth below UINT64_MAX. */
    for (size_t i = 0u; i < tree->node_count; ++i)
        if (!tree->nodes[i].terminal) actions += tree->nodes[i].action_count;
    values = actions * width;
    while (value_capacity < values) value_capacity *= 2u;
    while (groups < tree->decision_count) groups *= 2u;
    while (index_capacity < 2u * tree->decision_count) index_capacity *= 2u;
    cfg.thread_scratch_bytes = 2u * value_capacity * sizeof(double) +
        groups * sizeof(pe_update_group_t) + index_capacity * sizeof(uint32_t);
    frame = ((uint64_t)tree->max_action_count * 2u + 1u) * width * sizeof(double) +
        ((uint64_t)tree->max_action_count * 2u + 3u) * 2u * width * sizeof(double) +
        (uint64_t)tree->max_action_count * 2u * sizeof(pe_value_vec_t);
    cfg.thread_scratch_bytes += depth * (4u * frame + 65536u);
    if (frozen_profile)
        cfg.locked_bytes = (uint64_t)tree->decision_count * sizeof(pe_plo4_tree_profile_row_t) +
            values * sizeof(double) + sizeof(pe_plo4_tree_profile_t);
    cfg.terminal_bytes = width *
        (2u * (sizeof(mask_t) + sizeof(int64_t) + sizeof(double)) + 2u * sizeof(double));
    if (cached_blockers && width >= PE_SHOWDOWN_PLO4_MIN_OPPONENTS)
    {
        uint64_t index_bytes;
        if (pe_plo4_mass_index_estimate((size_t)width, &index_bytes) ||
            UINT64_MAX - cfg.terminal_bytes < index_bytes) return -1;
        cfg.terminal_bytes += index_bytes;
    }
    return river_preflight(&cfg, plan, out, tree);
}

static int tree_state_equal(const pe_betting_state_t *state,
                            const pe_betting_state_t *node_state)
{
    uint8_t player;

    if (!state || !node_state ||
        state->player_count != node_state->player_count ||
        state->to_act != node_state->to_act ||
        state->round_complete != node_state->round_complete ||
        state->terminal != node_state->terminal ||
        state->winner != node_state->winner ||
        state->raises_made != node_state->raises_made ||
        fabs(state->pot - node_state->pot) > 1e-7 ||
        fabs(state->to_call - node_state->to_call) > 1e-7 ||
        fabs(state->current_bet - node_state->current_bet) > 1e-7 ||
        fabs(state->min_raise - node_state->min_raise) > 1e-7)
        return 0;
    for (player = 0u; player < 2u; ++player)
    {
        if (state->active[player] != node_state->active[player] ||
            state->all_in[player] != node_state->all_in[player] ||
            state->acted[player] != node_state->acted[player] ||
            fabs(state->stack[player] - node_state->stack[player]) > 1e-7 ||
            fabs(state->round_contrib[player] -
                 node_state->round_contrib[player]) > 1e-7 ||
            fabs(state->invested[player] -
                 node_state->invested[player]) > 1e-7)
            return 0;
    }
    return 1;
}

const pe_plo4_river_tree_node_t *pe_plo4_river_tree_find_node(
    const pe_plo4_river_tree_t *tree, const pe_betting_state_t *state)
{
    size_t i;

    if (!tree || !state)
        return NULL;
    for (i = 0u; i < tree->node_count; ++i)
        if (tree_state_equal(state, &tree->nodes[i].state))
            return &tree->nodes[i];
    return NULL;
}

int pe_plo4_river_tree_sha256_hex(const char *data, size_t size,
                                  char out_hash[72])
{
    tree_sha256_ctx_t ctx;
    unsigned char digest[32];

    if (!out_hash || (size > 0u && !data))
        return -1;
    tree_sha256_init(&ctx);
    if (size > 0u)
        tree_sha256_update(&ctx, (const unsigned char *)data, size);
    tree_sha256_final(&ctx, digest);
    tree_hash_hex(digest, out_hash);
    return 0;
}

const char *pe_plo4_river_tree_action_id_name(
    const pe_plo4_tree_action_t *action)
{
    return action ? action->id : "";
}

static void tree_manifest_cards(FILE *out, mask_t mask)
{
    static const char ranks[] = "23456789TJQKA";
    static const char suits[] = "cdhs";
    int card;
    int first = 1;

    fputc('"', out);
    for (card = 0; card < MODERN_DECK_SIZE; ++card)
    {
        if (!mask_is_set(mask, card))
            continue;
        if (!first)
            fputc(',', out);
        fprintf(out, "%c%c", ranks[card % 13], suits[card / 13]);
        first = 0;
    }
    fputc('"', out);
}

static void tree_manifest_double(FILE *out, double value)
{
    fprintf(out, "%.17g", value);
}

int pe_plo4_river_tree_manifest_write(
    FILE *out, const pe_plo4_river_tree_t *tree,
    const pe_plo4_weighted_range_t *ranges, mask_t board)
{
    const pe_plo4_river_tree_config_t *cfg;
    size_t i;

    if (!out || !tree || !ranges)
        return -1;
    cfg = &tree->config;
    fputs("{\n", out);
    fputs("  \"schema\": \"pe-plo4-river-tree/v1\",\n", out);
    fprintf(out, "  \"version\": %u,\n", (unsigned)tree->version);
    fputs("  \"seats\": 2,\n", out);
    fputs("  \"board\": ", out);
    tree_manifest_cards(out, board);
    fputs(",\n", out);
    fputs("  \"big_blind\": ", out);
    tree_manifest_double(out, cfg->big_blind);
    fputs(",\n", out);
    fputs("  \"pot\": ", out);
    tree_manifest_double(out, cfg->pot);
    fputs(",\n", out);
    fputs("  \"invested\": [", out);
    tree_manifest_double(out, cfg->invested[0]);
    fputs(", ", out);
    tree_manifest_double(out, cfg->invested[1]);
    fputs("],\n", out);
    fputs("  \"stacks\": [", out);
    tree_manifest_double(out, cfg->stacks[0]);
    fputs(", ", out);
    tree_manifest_double(out, cfg->stacks[1]);
    fputs("],\n", out);
    fprintf(out, "  \"first_to_act\": %u,\n", (unsigned)cfg->first_to_act);
    fputs("  \"rake\": {\"fraction\": ", out);
    tree_manifest_double(out, cfg->rake_fraction);
    fputs(", \"cap\": ", out);
    tree_manifest_double(out, cfg->rake_cap);
    fputs(", \"scope\": \"contested showdown pot\"},\n", out);
    fputs("  \"bet_fractions\": [", out);
    for (i = 0u; i < cfg->bet_fraction_count; ++i)
    {
        if (i > 0u)
            fputs(", ", out);
        tree_manifest_double(out, cfg->bet_fractions[i]);
    }
    fputs("],\n", out);
    fputs("  \"raise_fractions\": [", out);
    for (i = 0u; i < cfg->raise_fraction_count; ++i)
    {
        if (i > 0u)
            fputs(", ", out);
        tree_manifest_double(out, cfg->raise_fractions[i]);
    }
    fputs("],\n", out);
    fputs("  \"min_raise\": ", out);
    tree_manifest_double(out, cfg->min_raise);
    fputs(",\n", out);
    fputs("  \"pot_limit\": true,\n", out);
    fputs("  \"rounding_chip\": ", out);
    tree_manifest_double(out, cfg->rounding_chip);
    fputs(",\n", out);
    fputs("  \"reopening\": \"full-raise-only\",\n", out);
    fprintf(out, "  \"short_all_in\": %s,\n",
            cfg->short_all_in ? "true" : "false");
    fprintf(out, "  \"all_in_action\": %s,\n",
            cfg->all_in_action ? "true" : "false");
    fprintf(out, "  \"raise_cap\": %u,\n", (unsigned)cfg->raise_cap);
    fprintf(out, "  \"tree_hash\": \"%s\",\n", tree->hash);
    fputs("  \"tree_nodes\": {\"total\": ", out);
    fprintf(out, "%zu, \"decisions\": %zu, \"terminals\": %zu, "
                 "\"max_actions\": %u},\n",
            tree->node_count, tree->decision_count, tree->terminal_count,
            (unsigned)tree->max_action_count);
    fputs("  \"ranges\": [\n", out);
    for (i = 0u; i < 2u; ++i)
    {
        fputs("    {\"player\": ", out);
        fprintf(out, "%zu, \"declared_combos\": %zu, \"live_combos\": %zu, "
                     "\"declared_weight_sum\": ",
                i, ranges[i].count, ranges[i].live_count);
        tree_manifest_double(out, ranges[i].declared_weight_sum);
        fputs(", \"positive_weight_sum\": ", out);
        tree_manifest_double(out, ranges[i].positive_weight_sum);
        fprintf(out, ", \"hash\": \"%s\"}%s\n", ranges[i].hash,
                i == 0u ? "," : "");
    }
    fputs("  ],\n", out);
    fputs("  \"nodes\": [\n", out);
    for (i = 0u; i < tree->node_count; ++i)
    {
        const pe_plo4_river_tree_node_t *node = &tree->nodes[i];
        size_t action;

        fprintf(out, "    {\"id\": %u, \"path\": \"%s\", \"terminal\": %s",
                (unsigned)node->id, node->path,
                node->terminal ? "true" : "false");
        if (node->terminal)
        {
            fprintf(out, ", \"terminal_kind\": \"%s\", \"winner\": ",
                    node->showdown ? "showdown" : "fold");
            if (node->winner >= 0)
                fprintf(out, "%d", (int)node->winner);
            else
                fputs("null", out);
            fputs(", \"pot\": ", out);
            tree_manifest_double(out, node->terminal_pot);
            fputs(", \"invested\": [", out);
            tree_manifest_double(out, node->terminal_invested[0]);
            fputs(", ", out);
            tree_manifest_double(out, node->terminal_invested[1]);
            fputs("], \"rake\": ", out);
            tree_manifest_double(out, node->rake);
            if (node->showdown)
                fputs(", \"payoff\": null", out);
            else
            {
                fputs(", \"payoff\": [", out);
                tree_manifest_double(out, node->payoff[0]);
                fputs(", ", out);
                tree_manifest_double(out, node->payoff[1]);
                fputs("]", out);
            }
        }
        else
        {
            fprintf(out, ", \"player\": %d, \"pot\": ", (int)node->player);
            tree_manifest_double(out, node->state.pot);
            fputs(", \"to_call\": ", out);
            tree_manifest_double(out, node->state.to_call);
            fputs(", \"stacks\": [", out);
            tree_manifest_double(out, node->state.stack[0]);
            fputs(", ", out);
            tree_manifest_double(out, node->state.stack[1]);
            fputs("], \"round_contrib\": [", out);
            tree_manifest_double(out, node->state.round_contrib[0]);
            fputs(", ", out);
            tree_manifest_double(out, node->state.round_contrib[1]);
            fputs("], \"invested\": [", out);
            tree_manifest_double(out, node->state.invested[0]);
            fputs(", ", out);
            tree_manifest_double(out, node->state.invested[1]);
            fputs("], \"min_raise\": ", out);
            tree_manifest_double(out, node->state.min_raise);
            fputs(", \"actions\": [", out);
            for (action = 0u; action < node->action_count; ++action)
            {
                const pe_plo4_tree_action_t *act = &node->actions[action];
                if (action > 0u)
                    fputs(", ", out);
                fprintf(out, "{\"id\": \"%s\", \"kind\": \"%s\", "
                             "\"amount\": ",
                        act->id, pe_action_kind_string(act->semantic.kind));
                tree_manifest_double(out, act->commitment);
                fputs(", \"to\": ", out);
                tree_manifest_double(out, act->to);
                fputs(", \"size_fraction\": ", out);
                if (act->size_index >= 0)
                    tree_manifest_double(out, act->fraction);
                else
                    fputs("null", out);
                fprintf(out, ", \"all_in\": %s, \"child\": %u}",
                        act->is_all_in ? "true" : "false",
                        (unsigned)act->child);
            }
            fputs("]", out);
        }
        fputs(i + 1u < tree->node_count ? "},\n" : "}\n", out);
    }
    fputs("  ]\n", out);
    fputs("}\n", out);
    return ferror(out) ? -1 : 0;
}
