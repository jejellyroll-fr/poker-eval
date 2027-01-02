#include <poker_eval/range.h>
#include <poker_eval/range/StudRangeParser.h>
#include <poker_eval/range/AdvancedRangeParser.h>
#include <poker_eval/deck/deck_std.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <stdio.h>
#include <float.h>
#include <math.h>

/* --- Internal Helpers --- */

/* A range can enumerate every concrete PLO4 hand with per-hand weights. Keep
 * the accepted textual form large enough for that payload while bounding all
 * later parser operations on caller-provided C strings. */
#define PE_RANGE_MAX_INPUT_BYTES (16u * 1024u * 1024u)

static int char_to_rank(char c) {
    switch (toupper(c)) {
        case 'A': return 12;
        case 'K': return 11;
        case 'Q': return 10;
        case 'J': return 9;
        case 'T': return 8;
        case '9': return 7;
        case '8': return 6;
        case '7': return 5;
        case '6': return 4;
        case '5': return 3;
        case '4': return 2;
        case '3': return 1;
        case '2': return 0;
        default: return -1;
    }
}

static int char_to_suit(char c) {
    switch (toupper(c)) {
        case 'S': return StdDeck_Suit_SPADES;
        case 'H': return StdDeck_Suit_HEARTS;
        case 'D': return StdDeck_Suit_DIAMONDS;
        case 'C': return StdDeck_Suit_CLUBS;
        default: return -1;
    }
}

/* Helper: Add a combo to pe_range_t */
static int pe_range_add_combo(pe_range_t *range, StdDeck_CardMask hand, double weight) {
    if (range->count >= range->capacity) {
        size_t new_cap = range->capacity ? range->capacity * 2 : 256;
        pe_combo_t *new_combos = realloc(range->combos, new_cap * sizeof(pe_combo_t));
        if (!new_combos) return 0;
        range->combos = new_combos;
        range->capacity = new_cap;
    }
    range->combos[range->count].hand = hand;
    range->combos[range->count].weight = weight;
    range->count++;
    range->total_weight += weight;
    return 1;
}

/* ---------------- PPT-style rank patterns for 5- and 6-card Omaha -------
 *
 * ProPokerTools notation (the one PLO Mastermind and the rest of the PLO
 * tooling use) writes an agnostic hand as n rank slots, with 'x' for "any
 * rank": AAxx / AKQxx / AAKKx.  ARP already implements this for PLO4, but
 * OmahaHand_Instantiate is written as hand-unrolled four-card loops and its
 * ranked tables are C(52,4), so a 5- or 6-card pattern sent through it came
 * back as FOUR-card hands.  This is the n-card expander.
 *
 * The suit-property suffixes (ds, ss, ts, qs, r) are still NOT accepted here.
 * Their four-card definitions are exact suit-count shapes -- ds is 2-2-0-0,
 * rainbow is 1-1-1-1 -- and those shapes do not carry over to five and six
 * cards on their own (six cards cannot be rainbow at all, and "double suited"
 * could mean 2-2-1-1 or 2-2-2-0).  Picking one would be inventing notation
 * rather than following it, so a suffixed 5/6-card pattern stays rejected.
 *
 * What replaces the suffixes on this path is the shape itself:
 * `AAxxx[suits=2-2-1]`.  The shape is the multiset of suit-group sizes, which
 * is the one thing the four-card names were standing in for, and it is exact
 * at every width.  See pe_suit_shape_parse() for what is refused.
 *
 * "At least" semantics, as in PPT: AAxx contains AhAsAcKd.  A hand is
 * therefore reachable through several required/wildcard splits, so the
 * expansion deduplicates. */

#define PLO_PATTERN_MAX_COMBOS 500000u
#define PINEAPPLE_RANGE_MAX_COMBOS 500000u

enum { FIXED_INVALID = 0, FIXED_OK = 1, FIXED_OOM = -1, FIXED_LIMIT = -2 };

static int plo_streq_ci(const char *lhs, const char *rhs)
{
    for (; *lhs && *rhs; ++lhs, ++rhs)
        if (tolower((unsigned char)*lhs) != tolower((unsigned char)*rhs))
            return 0;
    return *lhs == '\0' && *rhs == '\0';
}

static int plo_starts_with_ci(const char *text, const char *prefix)
{
    for (; *prefix; ++text, ++prefix)
        if (tolower((unsigned char)*text) != tolower((unsigned char)*prefix))
            return 0;
    return 1;
}

/* ---------------- Suit structure as a shape, not a name -----------------
 *
 * A suit suffix is a four-card word: ds is 2-2-0-0, ss is 2-1-1-0, ts is
 * 3-1-0-0, qs is 4-0-0-0, r is 1-1-1-1.  Widening the hand breaks the words
 * rather than the structure, so the structure is what is written down here:
 * the sizes of the non-empty suit groups, largest first.  PLO5 2-2-1,
 * PLO6 2-2-2.  Nothing is named, so nothing has to be guessed, and a shape
 * that does not sum to the card count -- or that asks for more groups than
 * the deck has suits -- is an error instead of a different hand. */

static int pe_suit_shape_is_valid(const pe_suit_shape_t *shape)
{
    unsigned total = 0u;

    if (!shape || shape->group_count == 0u ||
        shape->group_count > (unsigned)StdDeck_Suit_COUNT ||
        shape->cards == 0u || shape->cards > PE_SUIT_SHAPE_MAX_GROUPS)
        return 0;

    for (unsigned i = 0u; i < shape->group_count; ++i)
    {
        unsigned group = shape->groups[i];
        if (group == 0u || group > (unsigned)StdDeck_Rank_COUNT ||
            (i > 0u && shape->groups[i - 1u] < group))
            return 0;
        total += group;
    }
    return total == shape->cards;
}

int pe_suit_shape_equal(const pe_suit_shape_t *a, const pe_suit_shape_t *b)
{
    unsigned i;

    if (!pe_suit_shape_is_valid(a) || !pe_suit_shape_is_valid(b))
        return 0;
    if (a->group_count != b->group_count || a->cards != b->cards)
        return 0;
    for (i = 0u; i < a->group_count; ++i)
        if (a->groups[i] != b->groups[i])
            return 0;
    return 1;
}

int pe_suit_shape_parse(const char *text, unsigned cards, pe_suit_shape_t *out)
{
    unsigned char groups[PE_SUIT_SHAPE_MAX_GROUPS];
    unsigned count = 0u;
    unsigned total = 0u;
    const char *p;

    if (!text || !out || cards == 0u || cards > PE_SUIT_SHAPE_MAX_GROUPS)
        return 0;

    for (p = text;;)
    {
        unsigned value = 0u;

        if (*p < '0' || *p > '9')
            return 0;
        while (*p >= '0' && *p <= '9')
        {
            value = value * 10u + (unsigned)(*p - '0');
            if (value > (unsigned)StdDeck_Rank_COUNT)
                return 0;
            ++p;
        }
        /* A zero group would be a second spelling of a shape that already
         * exists (2-2-0-0 vs 2-2), which is exactly the ambiguity this
         * representation is meant to end. */
        if (value == 0u || count == PE_SUIT_SHAPE_MAX_GROUPS)
            return 0;
        groups[count++] = (unsigned char)value;
        total += value;
        if (*p == '\0')
            break;
        if (*p != '-')
            return 0;
        ++p;
    }

    if (count > (unsigned)StdDeck_Suit_COUNT)
        return 0;
    if (total != cards)
        return 0;

    /* Canonical descending order: 1-2-2 and 2-2-1 are the same shape. */
    for (unsigned i = 1u; i < count; ++i)
    {
        unsigned char key = groups[i];
        unsigned j = i;
        while (j > 0u && groups[j - 1u] < key)
        {
            groups[j] = groups[j - 1u];
            --j;
        }
        groups[j] = key;
    }

    memset(out, 0, sizeof(*out));
    out->cards = (unsigned char)cards;
    out->group_count = (unsigned char)count;
    for (unsigned i = 0u; i < count; ++i)
        out->groups[i] = groups[i];
    return 1;
}

int pe_suit_shape_from_mask(StdDeck_CardMask hand, pe_suit_shape_t *out)
{
    unsigned char groups[PE_SUIT_SHAPE_MAX_GROUPS];
    unsigned count = 0u;
    unsigned total = 0u;
    int suit;

    if (!out)
        return 0;
    for (suit = 0; suit < StdDeck_Suit_COUNT; ++suit)
    {
        unsigned in_suit = 0u;
        int rank;
        for (rank = 0; rank < StdDeck_Rank_COUNT; ++rank)
            if (StdDeck_CardMask_CARD_IS_SET(hand,
                                             StdDeck_MAKE_CARD(rank, suit)))
                ++in_suit;
        if (in_suit > 0u)
            groups[count++] = (unsigned char)in_suit;
        total += in_suit;
    }
    if (total == 0u || total > PE_SUIT_SHAPE_MAX_GROUPS)
        return 0;

    memset(out, 0, sizeof(*out));
    out->cards = (unsigned char)total;
    out->group_count = (unsigned char)count;
    for (unsigned i = 0u; i < count; ++i)
    {
        unsigned at = 0u;
        while (at < i && out->groups[at] >= groups[i])
            ++at;
        for (unsigned move = i; move > at; --move)
            out->groups[move] = out->groups[move - 1u];
        out->groups[at] = groups[i];
    }
    return 1;
}

int pe_suit_shape_format(const pe_suit_shape_t *shape, char *out, size_t out_size)
{
    size_t used = 0u;
    unsigned i;

    if (!shape || !out || out_size == 0u || shape->group_count == 0u ||
        shape->group_count > PE_SUIT_SHAPE_MAX_GROUPS)
        return 0;
    for (i = 0u; i < shape->group_count; ++i)
    {
        int written;

        if (shape->groups[i] == 0u)
            return 0;
        written = snprintf(out + used, out_size - used, "%s%u", i ? "-" : "",
                           (unsigned)shape->groups[i]);
        if (written < 0 || (size_t)written >= out_size - used)
            return 0;
        used += (size_t)written;
    }
    out[used] = '\0';
    return (int)used;
}

size_t pe_range_memory_bytes(const pe_range_t *range)
{
    if (!range)
        return 0u;
    return range->capacity * sizeof(pe_combo_t);
}

typedef struct {
    int ranks[6];       /* required ranks, ascending; length required_count */
    size_t required_count;
    size_t wildcards;
} plo_rank_pattern_t;

/* "AAxxx" -> required {A,A}, 3 wildcards.  Returns 0 if this is not a rank
 * pattern of the requested width (callers then try other token forms). */
static int plo_rank_pattern_parse(const char *compact, size_t expected_cards,
                                  plo_rank_pattern_t *out)
{
    size_t length = strnlen(compact, 16u);
    memset(out, 0, sizeof(*out));
    if (length != expected_cards)
        return 0;
    for (size_t i = 0u; i < length; ++i) {
        if (compact[i] == 'x' || compact[i] == 'X') {
            out->wildcards++;
        } else {
            int rank = char_to_rank(compact[i]);
            if (rank < 0)
                return 0;
            out->ranks[out->required_count++] = rank;
        }
    }
    /* All wildcards is the complete range; callers handle that spelling
     * separately because it must not be materialised. */
    return out->required_count > 0u || (expected_cards == 3u && out->wildcards == 3u);
}

static int mask_compare_qsort(const void *a, const void *b)
{
    return memcmp(a, b, sizeof(StdDeck_CardMask));
}

/* Choose distinct suits for the required ranks, then draw the wildcards from
 * whatever is left.  Recursive over required cards, then over wildcards. */
typedef struct {
    StdDeck_CardMask *hands;
    size_t count;
    size_t capacity;
    StdDeck_CardMask dead;
    const plo_rank_pattern_t *pattern;
    const pe_suit_shape_t *shape;   /* NULL when unconstrained */
    int failure;
} plo_expand_ctx_t;

static int plo_expand_emit(plo_expand_ctx_t *ctx, StdDeck_CardMask hand)
{
    if (ctx->shape) {
        pe_suit_shape_t actual;
        /* Filtering at the leaf keeps the rejected shape out of the array
         * entirely: a shape is a property of the whole six-card hand, so no
         * prefix of the recursion can decide it. */
        if (!pe_suit_shape_from_mask(hand, &actual) ||
            !pe_suit_shape_equal(&actual, ctx->shape))
            return 1;
    }
    if (ctx->count == ctx->capacity) {
        size_t grown = ctx->capacity ? ctx->capacity * 2u : 4096u;
        StdDeck_CardMask *bigger;
        if (grown > PLO_PATTERN_MAX_COMBOS) {
            if (ctx->capacity >= PLO_PATTERN_MAX_COMBOS) {
                ctx->failure = FIXED_LIMIT;
                return 0;
            }
            grown = PLO_PATTERN_MAX_COMBOS;
        }
        bigger = realloc(ctx->hands, grown * sizeof(*bigger));
        if (!bigger) {
            ctx->failure = FIXED_OOM;
            return 0;
        }
        ctx->hands = bigger;
        ctx->capacity = grown;
    }
    ctx->hands[ctx->count++] = hand;
    return 1;
}

static int plo_expand_wildcards(plo_expand_ctx_t *ctx, StdDeck_CardMask hand,
                                size_t remaining, int first_card)
{
    if (remaining == 0u)
        return plo_expand_emit(ctx, hand);
    for (int card = first_card; card < StdDeck_N_CARDS; ++card) {
        StdDeck_CardMask next = hand;
        if (StdDeck_CardMask_CARD_IS_SET(hand, card) ||
            StdDeck_CardMask_CARD_IS_SET(ctx->dead, card))
            continue;
        StdDeck_CardMask_SET(next, card);
        if (!plo_expand_wildcards(ctx, next, remaining - 1u, card + 1))
            return 0;
    }
    return 1;
}

static int plo_expand_required(plo_expand_ctx_t *ctx, StdDeck_CardMask hand,
                               size_t index)
{
    if (index == ctx->pattern->required_count)
        return plo_expand_wildcards(ctx, hand, ctx->pattern->wildcards, 0);
    for (int suit = 0; suit < StdDeck_Suit_COUNT; ++suit) {
        int card = StdDeck_MAKE_CARD(ctx->pattern->ranks[index], suit);
        StdDeck_CardMask next = hand;
        if (StdDeck_CardMask_CARD_IS_SET(hand, card) ||
            StdDeck_CardMask_CARD_IS_SET(ctx->dead, card))
            continue;
        StdDeck_CardMask_SET(next, card);
        if (!plo_expand_required(ctx, next, index + 1u))
            return 0;
    }
    return 1;
}

/* Expand one pattern into range, deduplicated. Empty expansions are valid. */
static int plo_rank_pattern_expand(pe_range_t *range,
                                   const plo_rank_pattern_t *pattern,
                                   StdDeck_CardMask dead_cards, double weight,
                                   size_t expected_cards,
                                   const pe_suit_shape_t *shape)
{
    plo_expand_ctx_t ctx;
    int ok = 1;

    memset(&ctx, 0, sizeof(ctx));
    ctx.dead = dead_cards;
    ctx.pattern = pattern;
    ctx.shape = shape;

    if (pattern->required_count + pattern->wildcards != expected_cards)
        return 0;

    {
        StdDeck_CardMask empty;
        StdDeck_CardMask_RESET(empty);
        if (!plo_expand_required(&ctx, empty, 0u))
            ok = 0;
    }
    if (!ok) {
        free(ctx.hands);
        return ctx.failure ? ctx.failure : FIXED_INVALID;
    }
    if (ok && ctx.count > 0u) {
        /* "At least" semantics let one hand arise from several splits. */
        qsort(ctx.hands, ctx.count, sizeof(*ctx.hands), mask_compare_qsort);
        for (size_t i = 0u; i < ctx.count; ++i) {
            if (i > 0u && StdDeck_CardMask_EQUAL(ctx.hands[i], ctx.hands[i - 1u]))
                continue;
            if (expected_cards == 3u && range->count >= PINEAPPLE_RANGE_MAX_COMBOS) {
                free(ctx.hands);
                return FIXED_LIMIT;
            }
            if (!pe_range_add_combo(range, ctx.hands[i], weight)) {
                free(ctx.hands);
                return FIXED_OOM;
            }
        }
    }
    free(ctx.hands);
    return ok;
}

/* Split a trailing `[suits=<shape>]` off `compact`, in place, and shorten
 * `*length` (the caller's count of characters in `compact`) to what is left.
 * The brackets are the whole grammar: one key, `suits=`, and a shape that has
 * to be exact for this width.  An unknown key, an empty bracket, an unterminated bracket, a
 * second bracket or embedded whitespace is a parse error rather than an
 * ignored annotation, because ignoring it would accept a different range than
 * the one written. */
static int plo_split_suit_shape(char *compact, size_t *length,
                                size_t expected_cards, pe_suit_shape_t *shape,
                                int *has_shape)
{
    char *open = strchr(compact, '[');
    char *close;

    *has_shape = 0;
    if (!open)
        return strchr(compact, ']') == NULL;
    if (*length == 0u || compact[*length - 1u] != ']')
        return 0;
    close = compact + *length - 1u;
    if (strchr(open + 1, '['))
        return 0;
    *open = '\0';
    *close = '\0';
    *length = (size_t)(open - compact);

    /* Keep the inner grammar whitespace-free so "2 - 2 - 1" cannot be read
     * two ways; the token-level trim already happened for the outside. */
    for (const char *p = open + 1; p < close; ++p)
        if (isspace((unsigned char)*p))
            return 0;

    if (!plo_starts_with_ci(open + 1, "suits="))
        return 0;
    if (!pe_suit_shape_parse(open + 7, (unsigned)expected_cards, shape))
        return 0;
    *has_shape = 1;
    return 1;
}

/* Suit-property suffixes are recognised only to reject them explicitly. */
static int plo_has_suit_suffix(const char *compact)
{
    size_t length = strnlen(compact, 16u);
    if (length >= 2u) {
        const char *tail = compact + length - 2u;
        if (plo_streq_ci(tail, "ds") || plo_streq_ci(tail, "ss") ||
            plo_streq_ci(tail, "ts") || plo_streq_ci(tail, "qs") ||
            plo_streq_ci(tail, "rr"))
            return 1;
    }
    return length >= 1u && (compact[length - 1u] == 'r' ||
                            compact[length - 1u] == 'R');
}

/* Parse a fixed number of private cards. Concrete cards and rank patterns
 * have distinct widths. Pineapple and wider Omaha share this grammar;
 * historical PLO4 patterns continue to use ARP. */
static int parse_fixed_card_token(pe_range_t *range, char *token,
                                   StdDeck_CardMask dead_cards,
                                   size_t expected_cards, double default_weight, int allow_weights)
{
    char compact[32];
    pe_suit_shape_t shape;
    int has_shape = 0;
    char *weight_text;
    size_t length = 0u;
    size_t cards;
    int blocked = 0;
    double weight = default_weight;
    StdDeck_CardMask hand;

    if (!range || !token || expected_cards < 3u || expected_cards > 6u)
        return 0;

    weight_text = strpbrk(token, ":@");
    if (weight_text) {
        char *end = NULL;
        if (!allow_weights)
            return FIXED_INVALID;
        *weight_text++ = '\0';
        weight = strtod(weight_text, &end);
        if (end == weight_text) return FIXED_INVALID;
        if (*end == '%') { weight /= 100.0; ++end; }
        while (isspace((unsigned char)*end)) ++end;
        if (end == weight_text || *end != '\0' ||
            !(weight >= 0.0) || weight > DBL_MAX)
            return 0;
    }

    int in_shape = 0;
    for (size_t i = 0u; token[i] != '\0'; ++i) {
        if (token[i] == '[') in_shape = 1;
        if (in_shape && isspace((unsigned char)token[i]))
            return FIXED_INVALID;
        if (token[i] == ']') in_shape = 0;
        if (!isspace((unsigned char)token[i])) {
            if (length + 1u >= sizeof(compact))
                return 0;
            compact[length++] = token[i];
        }
    }
    compact[length] = '\0';

    /* A suit shape is an annotation on the token, so strip it before the rank
     * or concrete-hand grammar sees the token; `length` then describes what is
     * left.  `[suits=...]` is the documented spelling -- see range.h. */
    if (!plo_split_suit_shape(compact, &length, expected_cards, &shape,
                              &has_shape))
        return 0;

    /* PPT rank pattern (AAxxx / AKQxx): n rank slots, 'x' for any rank.
     * Checked before the concrete-hand form, which is twice as long. */
    if (length == expected_cards) {
        plo_rank_pattern_t pattern;
        if (plo_has_suit_suffix(compact))
            return 0;
        if (plo_rank_pattern_parse(compact, expected_cards, &pattern))
            return plo_rank_pattern_expand(range, &pattern, dead_cards, weight,
                                           expected_cards,
                                           has_shape ? &shape : NULL);
        return 0;
    }
    if (length != expected_cards * 2u)
        return 0;

    StdDeck_CardMask_RESET(hand);
    cards = 0u;
    for (size_t i = 0u; i < length; i += 2u) {
        int rank = char_to_rank(compact[i]);
        int suit = char_to_suit(compact[i + 1u]);
        int card;
        if (rank < 0 || suit < 0)
            return 0;
        card = StdDeck_MAKE_CARD(rank, suit);
        if (StdDeck_CardMask_CARD_IS_SET(hand, card))
            return 0;
        if (StdDeck_CardMask_CARD_IS_SET(dead_cards, card))
            blocked = 1;
        StdDeck_CardMask_SET(hand, card);
        ++cards;
    }
    if (cards != expected_cards)
        return 0;
    /* A concrete hand already has a shape; writing one is allowed only when it
     * is the one the cards have, so `AsKsQd3c9h[suits=2-2-1]` round-trips and
     * `AsKsQd3c9h[suits=3-1-1]` is refused instead of quietly re-read. */
    if (has_shape) {
        pe_suit_shape_t actual;
        if (!pe_suit_shape_from_mask(hand, &actual) ||
            !pe_suit_shape_equal(&actual, &shape))
            return 0;
    }
    if (blocked) return FIXED_OK;
    if (expected_cards == 3u && range->count >= PINEAPPLE_RANGE_MAX_COMBOS)
        return FIXED_LIMIT;
    return pe_range_add_combo(range, hand, weight) ? FIXED_OK : FIXED_OOM;
}

static pe_status_t parse_fixed_omaha_range(enum_game_t variant,
                                           const char *range_str,
                                           StdDeck_CardMask dead_cards,
                                           const pe_parse_opts_t *opts,
                                           pe_range_t *range)
{
    char *copy;
    char *token;
    size_t expected_cards = variant == game_omaha5 || variant == game_omaha85 ||
                            variant == game_doubleboard_omaha85 ? 5u :
                            variant == game_omaha6 || variant == game_omaha86 ? 6u : 4u;
    double default_weight = opts ? opts->default_weight : 1.0;

    if (!(default_weight >= 0.0) || default_weight > DBL_MAX)
        return PE_STATUS_PARSE_ERROR;

    copy = strdup(range_str);
    if (!copy)
        return PE_STATUS_OUT_OF_MEMORY;
    token = copy;
    while (token) {
        char *next = strchr(token, ',');
        int result;
        if (next) *next++ = '\0';
        while (isspace((unsigned char)*token))
            ++token;
        result = *token ? parse_fixed_card_token(range, token, dead_cards,
                        expected_cards, default_weight, !opts || opts->allow_weights) : FIXED_INVALID;
        if (result != FIXED_OK) {
            free(copy);
            return result == FIXED_OOM ? PE_STATUS_OUT_OF_MEMORY : PE_STATUS_PARSE_ERROR;
        }
        token = next;
    }
    free(copy);
    return range->count > 0u ? PE_STATUS_OK : PE_STATUS_PARSE_ERROR;
}

/* Recognise only a comma-separated list of concrete PLO4 hands.  Keeping the
 * dispatch narrow preserves ARP's existing PLO4 pattern and percentage
 * vocabulary while giving concrete hands their literal card identity. */
static int is_concrete_omaha4_range(const char *range_str, size_t range_length)
{
    const char *token = range_str;
    const char *range_end;
    int found = 0;

    if (!range_str || range_length == 0u)
        return 0;
    range_end = range_str + range_length;

    while (token < range_end) {
        const char *separator = (const char *)memchr(
            token, ',', (size_t)(range_end - token));
        const char *end = separator ? separator : range_end;
        const char *p = token;
        char cards_text[8];
        size_t cards_text_length = 0u;

        while (p < end && isspace((unsigned char)*p))
            ++p;
        while (end > p && isspace((unsigned char)end[-1]))
            --end;
        if (p == end)
            return 0;

        for (; p < end && *p != ':' && *p != '@'; ++p) {
            if (!isspace((unsigned char)*p)) {
                if (cards_text_length == sizeof(cards_text)) return 0;
                cards_text[cards_text_length++] = *p;
            }
        }
        if (cards_text_length != sizeof(cards_text)) return 0;
        for (size_t i = 0; i < sizeof(cards_text); i += 2u)
            if (char_to_rank(cards_text[i]) < 0 || char_to_suit(cards_text[i + 1u]) < 0)
                return 0;
        if (p < end) {
            char *weight_end = NULL;
            const char *weight = ++p;
            (void)strtod(weight, &weight_end);
            if (weight_end == weight || weight_end > end)
                return 0;
            p = weight_end;
            if (p < end && *p == '%') ++p;
            while (p < end && isspace((unsigned char)*p)) ++p;
            if (p != end) return 0;
        }
        found = 1;

        if (!separator)
            break;
        token = separator + 1;
        if (token == range_end)
            return 0;
    }
    return found;
}

/* Comparator for pe_combo_t (sort by hand mask) */
static int pe_combo_compare(const void *a, const void *b) {
    const pe_combo_t *c1 = (const pe_combo_t *)a;
    const pe_combo_t *c2 = (const pe_combo_t *)b;

    /* Compare Card Masks.
       We access internals depending on USE_INT64 macro, but since we are inside implementation
       and have deck_std.h, we can rely on what macros expose OR manual access.
       The safest is memcmp for canonical ordering, but we want numeric sort.
       Wait, StdDeck_CardMask is a union.
    */
#ifdef USE_INT64
    if (c1->hand.cards_n < c2->hand.cards_n) return -1;
    if (c1->hand.cards_n > c2->hand.cards_n) return 1;
    return 0;
#else
    if (c1->hand.cards_nn.n1 < c2->hand.cards_nn.n1) return -1;
    if (c1->hand.cards_nn.n1 > c2->hand.cards_nn.n1) return 1;
    if (c1->hand.cards_nn.n2 < c2->hand.cards_nn.n2) return -1;
    if (c1->hand.cards_nn.n2 > c2->hand.cards_nn.n2) return 1;
    return 0;
#endif
}

/* Helper: Convert ARP range to PE range */
static void convert_arp_to_pe(const arp_range_t *src, pe_range_t *dst) {
    for (size_t i = 0; i < src->count; i++) {
        double w = (src->weights) ? src->weights[i] : 1.0;
        pe_range_add_combo(dst, src->hands[i], w);
    }
}

/* Helper: Convert PE range to ARP range (Temporary for compatibility) */
static void convert_pe_to_arp(const pe_range_t *src, arp_range_t *dst) {
    memset(dst, 0, sizeof(arp_range_t));
    dst->count = src->count;
    dst->capacity = src->count;
    dst->hands = malloc(src->count * sizeof(StdDeck_CardMask));
    dst->weights = malloc(src->count * sizeof(double));
    if (!dst->hands || !dst->weights) {
        free(dst->hands);
        free(dst->weights);
        return;
    }
    dst->game_type = src->game_type;
    dst->has_weights = 1;

    if (src->combos) {
        for(size_t i=0; i<src->count; i++) {
            dst->hands[i] = src->combos[i].hand;
            dst->weights[i] = src->combos[i].weight;
        }
    }
}

/* Helper: Free manual ARP range */
static void free_manual_arp(arp_range_t *arp) {
    if (arp->hands) free(arp->hands);
    if (arp->weights) free(arp->weights);
}

/* --- Hold'em Parsing Logic --- */

static int add_pair(pe_range_t *range, int rank, double weight, StdDeck_CardMask dead) {
    /* 6 combos: S-H, S-D, S-C, H-D, H-C, D-C */
    int suits[4] = {StdDeck_Suit_SPADES, StdDeck_Suit_HEARTS, StdDeck_Suit_DIAMONDS, StdDeck_Suit_CLUBS};
    int added = 0;
    for (int i = 0; i < 3; i++) {
        for (int j = i + 1; j < 4; j++) {
            StdDeck_CardMask hand;
            StdDeck_CardMask_RESET(hand);
            /* Create temp card masks using StdDeck_MASK */
            StdDeck_CardMask c1 = StdDeck_MASK(StdDeck_MAKE_CARD(rank, suits[i]));
            StdDeck_CardMask c2 = StdDeck_MASK(StdDeck_MAKE_CARD(rank, suits[j]));
            StdDeck_CardMask_OR(hand, hand, c1);
            StdDeck_CardMask_OR(hand, hand, c2);

            if (!StdDeck_CardMask_ANY_SET(hand, dead)) {
                pe_range_add_combo(range, hand, weight);
                added++;
            }
        }
    }
    return added;
}

static int add_offsuit(pe_range_t *range, int r1, int r2, double weight, StdDeck_CardMask dead) {
    /* 12 combos: r1 != r2, suits distinct */
    /* Offsuit means suits are different. */
    int suits[4] = {StdDeck_Suit_SPADES, StdDeck_Suit_HEARTS, StdDeck_Suit_DIAMONDS, StdDeck_Suit_CLUBS};
    int added = 0;
    for (int i = 0; i < 4; i++) {
        for (int j = 0; j < 4; j++) {
            if (i == j) continue; /* Suited */
            StdDeck_CardMask hand;
            StdDeck_CardMask_RESET(hand);
            StdDeck_CardMask c1 = StdDeck_MASK(StdDeck_MAKE_CARD(r1, suits[i]));
            StdDeck_CardMask c2 = StdDeck_MASK(StdDeck_MAKE_CARD(r2, suits[j]));
            StdDeck_CardMask_OR(hand, hand, c1);
            StdDeck_CardMask_OR(hand, hand, c2);

            if (!StdDeck_CardMask_ANY_SET(hand, dead)) {
                pe_range_add_combo(range, hand, weight);
                added++;
            }
        }
    }
    return added;
}

static int add_suited(pe_range_t *range, int r1, int r2, double weight, StdDeck_CardMask dead) {
    /* 4 combos: r1 != r2, same suit */
    int suits[4] = {StdDeck_Suit_SPADES, StdDeck_Suit_HEARTS, StdDeck_Suit_DIAMONDS, StdDeck_Suit_CLUBS};
    int added = 0;
    for (int i = 0; i < 4; i++) {
        StdDeck_CardMask hand;
        StdDeck_CardMask_RESET(hand);
        StdDeck_CardMask c1 = StdDeck_MASK(StdDeck_MAKE_CARD(r1, suits[i]));
        StdDeck_CardMask c2 = StdDeck_MASK(StdDeck_MAKE_CARD(r2, suits[i]));
        StdDeck_CardMask_OR(hand, hand, c1);
        StdDeck_CardMask_OR(hand, hand, c2);

        if (!StdDeck_CardMask_ANY_SET(hand, dead)) {
            pe_range_add_combo(range, hand, weight);
            added++;
        }
    }
    return added;
}

static int parse_holdem_token(pe_range_t *range, char *token, StdDeck_CardMask dead_cards, double default_weight) {
    /* Check for weight override ":weight" */
    double weight = default_weight;
    char *w_ptr = strchr(token, ':');
    if (w_ptr) {
        *w_ptr = '\0';
        weight = atof(w_ptr + 1);
    }

    /* Check for Percentage */
    if (strchr(token, '%')) {
        double pct = atof(token) / 100.0;  /* Convert from percentage (0-100) to ratio (0.0-1.0) */
        pe_range_t *sub = NULL;
        pe_range_top_percent(range->game_type, pct, dead_cards, &sub);
        if (sub) {
            for (size_t i = 0; i < sub->count; i++) {
                pe_range_add_combo(range, sub->combos[i].hand, weight); /* Use override weight if specified? Or keep relative? Assume flat for now */
            }
            pe_range_free(sub);
            return 1;
        }
        return 0;
    }

    /* Specific Hand: AsKh (len 4) */
    if (strnlen(token, 16) == 4 && char_to_suit(token[1]) != -1 && char_to_suit(token[3]) != -1) {
        int r1 = char_to_rank(token[0]);
        int s1 = char_to_suit(token[1]);
        int r2 = char_to_rank(token[2]);
        int s2 = char_to_suit(token[3]);
        if (r1 >= 0 && s1 >= 0 && r2 >= 0 && s2 >= 0) {
            StdDeck_CardMask hand;
            StdDeck_CardMask_RESET(hand);
            StdDeck_CardMask c1 = StdDeck_MASK(StdDeck_MAKE_CARD(r1, s1));
            StdDeck_CardMask c2 = StdDeck_MASK(StdDeck_MAKE_CARD(r2, s2));
            StdDeck_CardMask_OR(hand, hand, c1);
            StdDeck_CardMask_OR(hand, hand, c2);
            if (!StdDeck_CardMask_ANY_SET(hand, dead_cards)) {
                pe_range_add_combo(range, hand, weight);
                return 1;
            }
            return 1; // Hand valid but dead, effectively added 0
        }
    }

    /* Range/Pair/Suited/Offsuit */
    int len = (int)strnlen(token, 16);
    int is_plus = (len > 0 && token[len-1] == '+');
    if (is_plus) token[len-1] = '\0';

    int is_dash = 0;
    char *dash = strchr(token, '-');
    char p1[16] = {0}, p2[16] = {0};
    if (dash) {
        is_dash = 1;
        snprintf(p1, sizeof(p1), "%.*s", (int)(dash - token), token);
        snprintf(p2, sizeof(p2), "%s", dash + 1);
    } else {
        snprintf(p1, sizeof(p1), "%s", token);
    }

    /* Parse part 1 */
    int r1a = char_to_rank(p1[0]);
    int r1b = char_to_rank(p1[1]);
    char type1 = (strlen(p1) > 2) ? p1[2] : 0; /* 's' or 'o' or 0 */

    /* If Pair */
    if (r1a == r1b && r1a >= 0) {
        if (is_plus) {
            /* 88+ -> 88, 99... AA */
            for (int r = r1a; r <= 12; r++) {
                add_pair(range, r, weight, dead_cards);
            }
        } else if (is_dash) {
            /* 99-77 */
            int r2a = char_to_rank(p2[0]);
            int start = r1a;
            int end = r2a;
            if (start < end) { int t=start; start=end; end=t; } /* Swap if wrong order */
            for (int r = end; r <= start; r++) {
                add_pair(range, r, weight, dead_cards);
            }
        } else {
            /* 88 */
            add_pair(range, r1a, weight, dead_cards);
        }
        return 1;
    }

    /* If Hand (AK, AKs, AKo) */
    if (r1a != r1b && r1a >= 0 && r1b >= 0) {
        /* Normalize so r1 is high */
        if (r1a < r1b) { int t=r1a; r1a=r1b; r1b=t; }

        if (is_plus) {
            /* AJs+ -> AJs, AQs, AKs */
            /* KJs+ -> KJs, KQs (Keep high card, increment low card) */
            for (int r = r1b; r < r1a; r++) {
                if (type1 == 's') add_suited(range, r1a, r, weight, dead_cards);
                else if (type1 == 'o') add_offsuit(range, r1a, r, weight, dead_cards);
                else {
                    add_suited(range, r1a, r, weight, dead_cards);
                    add_offsuit(range, r1a, r, weight, dead_cards);
                }
            }
        } else if (is_dash) {
            /* AK-AJ */
            int r2a = char_to_rank(p2[0]);
            int r2b = char_to_rank(p2[1]);
            if (r2a < r2b) { int t=r2a; r2a=r2b; r2b=t; }

            /* Assuming High card matches (e.g. AK-AJ). If not (KQ-J9), it's ambiguous/complex, assume same high card */
            if (r1a == r2a) {
                int start = r1b;
                int end = r2b;
                if (start < end) { int t=start; start=end; end=t; }
                for (int r = end; r <= start; r++) {
                    if (type1 == 's') add_suited(range, r1a, r, weight, dead_cards);
                    else if (type1 == 'o') add_offsuit(range, r1a, r, weight, dead_cards);
                    else {
                        add_suited(range, r1a, r, weight, dead_cards);
                        add_offsuit(range, r1a, r, weight, dead_cards);
                    }
                }
            }
        } else {
            /* AKs */
            if (type1 == 's') add_suited(range, r1a, r1b, weight, dead_cards);
            else if (type1 == 'o') add_offsuit(range, r1a, r1b, weight, dead_cards);
            else {
                add_suited(range, r1a, r1b, weight, dead_cards);
                add_offsuit(range, r1a, r1b, weight, dead_cards);
            }
        }
        return 1;
    }

    return 0; /* Failed to parse */
}

/* Pineapple uses the same fixed-width rank and suit-shape grammar as
 * wider Omaha, with three private cards. No ranked percentage is implied. */
static int parse_pineapple_token(pe_range_t *range, char *token,
                                 StdDeck_CardMask dead_cards, double default_weight, int allow_weights)
{
    return parse_fixed_card_token(range, token, dead_cards, 3u, default_weight, allow_weights);
}

/* --- Public API Implementation --- */

void pe_range_opts_init(pe_parse_opts_t *opts) {
    if (opts) {
        opts->strict_syntax = 0;
        opts->allow_weights = 1;
        opts->default_weight = 1.0;
    }
}

pe_status_t pe_range_parse(
    enum_game_t variant,
    const char *range_str,
    StdDeck_CardMask dead_cards,
    const pe_parse_opts_t *opts,
    pe_range_t **out_range
) {
    if (!out_range) return PE_STATUS_INVALID_ARG;
    *out_range = NULL;
    if (!range_str) return PE_STATUS_INVALID_ARG;
    size_t range_length = strnlen(range_str, PE_RANGE_MAX_INPUT_BYTES + 1u);
    if (range_length > PE_RANGE_MAX_INPUT_BYTES)
        return PE_STATUS_PARSE_ERROR;

    pe_range_t *range;
    pe_status_t status = pe_range_create(variant, &range);
    if (status != PE_STATUS_OK) return status;

    /* For Stud games, use Stud parser.  Sökö is a five-card stud game, and
     * the stud parser emits hands of the pattern's own width (3..7 cards),
     * which is exactly what its 0..5-card pockets need. */
    if (variant == game_7stud || variant == game_7stud8 ||
        variant == game_7studnsq || variant == game_razz ||
        variant == game_soko) {
        arp_range_t arp_range;
        memset(&arp_range, 0, sizeof(arp_range_t));
        int ret = ARP_ParseStudPattern(range_str, dead_cards, &arp_range);
        if (ret) {
            convert_arp_to_pe(&arp_range, range);
            ARP_FreeRange(&arp_range);
            *out_range = range;
            return PE_STATUS_OK;
        } else {
            pe_range_free(range);
            *out_range = NULL;
            return PE_STATUS_PARSE_ERROR;
        }
    }

    /* For Badugi, use the generic range parser which supports 4-card hands */
    if (variant == game_badugi) {
        arp_range_t arp_range;
        memset(&arp_range, 0, sizeof(arp_range_t));
        int ret = ARP_ParseRange(range_str, dead_cards, variant, &arp_range);
        if (ret) {
            convert_arp_to_pe(&arp_range, range);
            ARP_FreeRange(&arp_range);
            *out_range = range;
            return PE_STATUS_OK;
        } else {
            pe_range_free(range);
            *out_range = NULL;
            return PE_STATUS_PARSE_ERROR;
        }
    }

    if (variant == game_pineapple || variant == game_pineapple8 ||
        variant == game_pineapple_crazy || variant == game_pineapple_lazy) {
        char *str_copy = strdup(range_str);
        if (!str_copy) {
            pe_range_free(range);
            return PE_STATUS_OUT_OF_MEMORY;
        }

        char *token = strtok(str_copy, ",");
        while (token) {
            /* Trim whitespace */
            while(isspace(*token)) token++;
            char *end = token + strlen(token) - 1;
            while(end > token && isspace(*end)) *end-- = '\0';

            if (*token) {
                double weight = opts ? opts->default_weight : 1.0;
                int result = (!(weight >= 0.0) || weight > DBL_MAX) ? FIXED_INVALID :
                    parse_pineapple_token(range, token, dead_cards, weight, !opts || opts->allow_weights);
                if (result != FIXED_OK) {
                    free(str_copy);
                    pe_range_free(range);
                    *out_range = NULL;
                    return result == FIXED_OOM ? PE_STATUS_OUT_OF_MEMORY : PE_STATUS_PARSE_ERROR;
                }
            }
            token = strtok(NULL, ",");
        }

        free(str_copy);
        *out_range = range;
        return PE_STATUS_OK;
    }

    /* ARP's concrete-hand grammar and its ranked tables stop at PLO4:
     * omaha_hand_rankings and OMAHA_ALL_CONCRETE_HANDS are both C(52,4).
     * Handing a PLO5/PLO6 string to that path returned FOUR-card combos for
     * patterns and percentages, silently solving the wrong game.  So this is
     * the only path for 5- and 6-card Omaha, and anything it cannot honour
     * exactly is a parse error rather than a hand of the wrong width. */
    if (variant == game_omaha5 || variant == game_omaha6 ||
        variant == game_omaha85 || variant == game_omaha86 ||
        variant == game_doubleboard_omaha85) {
        pe_status_t fixed_status = parse_fixed_omaha_range(
            variant, range_str, dead_cards, opts, range);
        if (fixed_status != PE_STATUS_OK) {
            pe_range_free(range);
            *out_range = NULL;
            return fixed_status;
        }
        *out_range = range;
        return PE_STATUS_OK;
    }

    /* Preserve exact card identity for comma-separated concrete ranges.
     * Pattern expressions remain on ARP. */
    if ((variant == game_omaha || variant == game_omaha8) &&
        is_concrete_omaha4_range(range_str, range_length)) {
        pe_status_t fixed_status = parse_fixed_omaha_range(
            variant, range_str, dead_cards, opts, range);
        if (fixed_status != PE_STATUS_OK) {
            pe_range_free(range);
            *out_range = NULL;
            return fixed_status;
        }
        *out_range = range;
        return PE_STATUS_OK;
    }

    /* For Omaha and other non-Hold'em, use Omaha parser */
    if (variant != game_holdem) {
        arp_range_t arp_range;
        memset(&arp_range, 0, sizeof(arp_range_t));
        int ret = ARP_ParseOmahaRange(range_str, dead_cards, variant, &arp_range);
        if (ret) {
            convert_arp_to_pe(&arp_range, range);
            ARP_FreeRange(&arp_range);
            *out_range = range;
            return PE_STATUS_OK;
        } else {
            pe_range_free(range);
            *out_range = NULL;
            return PE_STATUS_PARSE_ERROR;
        }
    }

    /* Hold'em Parsing */
    char *str_copy = strdup(range_str);
    if (!str_copy) {
        pe_range_free(range);
        return PE_STATUS_OUT_OF_MEMORY;
    }

    char *token = strtok(str_copy, ",");
    while (token) {
        /* Trim whitespace */
        while(isspace(*token)) token++;
        char *end = token + strlen(token) - 1;
        while(end > token && isspace(*end)) *end-- = '\0';

        if (*token) {
            parse_holdem_token(range, token, dead_cards, opts ? opts->default_weight : 1.0);
        }
        token = strtok(NULL, ",");
    }

    free(str_copy);
    *out_range = range;
    return PE_STATUS_OK;
}

void pe_range_free(pe_range_t *range) {
    if (range) {
        if (range->combos) free(range->combos);
        free(range);
    }
}

pe_status_t pe_range_create(enum_game_t variant, pe_range_t **out_range) {
    if (!out_range) return PE_STATUS_INVALID_ARG;

    pe_range_t *range = malloc(sizeof(pe_range_t));
    if (!range) return PE_STATUS_OUT_OF_MEMORY;

    memset(range, 0, sizeof(pe_range_t));
    range->game_type = variant;
    range->capacity = 64;
    range->combos = malloc(range->capacity * sizeof(pe_combo_t));
    if (!range->combos) {
        free(range);
        return PE_STATUS_OUT_OF_MEMORY;
    }

    *out_range = range;
    return PE_STATUS_OK;
}

pe_status_t pe_range_compile(
    const pe_range_t *in_range,
    const pe_compile_opts_t *opts,
    pe_compiled_range_t **out_range
) {
    if (!in_range || !out_range) return PE_STATUS_INVALID_ARG;

    /* Clone first */
    pe_range_t *res;
    if (pe_range_create(in_range->game_type, &res) != PE_STATUS_OK) return PE_STATUS_OUT_OF_MEMORY;

    for (size_t i = 0; i < in_range->count; i++) {
        pe_range_add_combo(res, in_range->combos[i].hand, in_range->combos[i].weight);
    }

    /* Sort */
    if (res->count > 1) {
        qsort(res->combos, res->count, sizeof(pe_combo_t), pe_combo_compare);
    }

    /* Dedup */
    if (res->count > 0) {
        size_t write_idx = 0;
        for (size_t i = 1; i < res->count; i++) {
            if (pe_combo_compare(&res->combos[write_idx], &res->combos[i]) == 0) {
                /* Same hand, merge weight (ADD) */
                res->combos[write_idx].weight += res->combos[i].weight;
                /* Note: total_weight already sums all inputs, but now we have fewer combos.
                   Wait, merging weights preserves total weight. */
            } else {
                write_idx++;
                res->combos[write_idx] = res->combos[i];
            }
        }
        res->count = write_idx + 1;
    }

    *out_range = res;
    return PE_STATUS_OK;
}

pe_status_t pe_range_combine(
    const pe_range_t *range1,
    const pe_range_t *range2,
    pe_range_op_t op,
    pe_range_t **out_range
) {
    if (!range1 || !range2 || !out_range) return PE_STATUS_INVALID_ARG;

    /* Compile inputs first to ensure sortedness for linear merge */
    pe_range_t *c1 = NULL, *c2 = NULL;

    /* Optimization: If already compiled (sorted), skip sort? We don't track that yet.
       We'll compile anyway. */
    if (pe_range_compile(range1, NULL, &c1) != PE_STATUS_OK) return PE_STATUS_OUT_OF_MEMORY;
    if (pe_range_compile(range2, NULL, &c2) != PE_STATUS_OK) {
        pe_range_free(c1);
        return PE_STATUS_OUT_OF_MEMORY;
    }

    pe_range_t *res = NULL;
    pe_status_t status = pe_range_create(range1->game_type, &res);
    if (status != PE_STATUS_OK) {
        pe_range_free(c1);
        pe_range_free(c2);
        return status;
    }

    size_t i = 0, j = 0;
    while ((i < c1->count || j < c2->count) && status == PE_STATUS_OK) {
        int cmp = 0;
        if (i < c1->count && j < c2->count) {
            cmp = pe_combo_compare(&c1->combos[i], &c2->combos[j]);
        } else if (i < c1->count) {
            cmp = -1; /* c1 remains */
        } else {
            cmp = 1; /* c2 remains */
        }

        if (cmp < 0) {
            /* Hand in 1 only */
            if (op == PE_OP_UNION || op == PE_OP_DIFFERENCE) {
                if (!pe_range_add_combo(
                        res, c1->combos[i].hand, c1->combos[i].weight)) {
                    status = PE_STATUS_OUT_OF_MEMORY;
                }
            }
            i++;
        } else if (cmp > 0) {
            /* Hand in 2 only */
            if (op == PE_OP_UNION) {
                if (!pe_range_add_combo(
                        res, c2->combos[j].hand, c2->combos[j].weight)) {
                    status = PE_STATUS_OUT_OF_MEMORY;
                }
            }
            j++;
        } else {
            /* Hand in both */
            if (op == PE_OP_UNION) {
                /* Combine weights? Max? Sum? Usually max or sum.
                   For sets, union is simple inclusion.
                   If weights differ, usually take max or assume consistency.
                   Let's take max for now to avoid >100% implicitly unless weights are additive counts. */
                 double w = (c1->combos[i].weight > c2->combos[j].weight) ? c1->combos[i].weight : c2->combos[j].weight;
                 if (!pe_range_add_combo(res, c1->combos[i].hand, w)) {
                     status = PE_STATUS_OUT_OF_MEMORY;
                 }
            } else if (op == PE_OP_INTERSECT) {
                 double w = (c1->combos[i].weight < c2->combos[j].weight) ? c1->combos[i].weight : c2->combos[j].weight;
                 if (!pe_range_add_combo(res, c1->combos[i].hand, w)) {
                     status = PE_STATUS_OUT_OF_MEMORY;
                 }
            }
            /* If DIFFERENCE, we exclude it, so do nothing */
            i++;
            j++;
        }
    }

    pe_range_free(c1);
    pe_range_free(c2);

    if (status != PE_STATUS_OK) {
        pe_range_free(res);
        *out_range = NULL;
        return status;
    }

    *out_range = res;
    return PE_STATUS_OK;
}

pe_status_t pe_range_filter_dead(
    const pe_range_t *in_range,
    StdDeck_CardMask dead_cards,
    pe_range_t **out_range
) {
    if (!in_range || !out_range) return PE_STATUS_INVALID_ARG;

    pe_range_t *res;
    if (pe_range_create(in_range->game_type, &res) != PE_STATUS_OK) return PE_STATUS_OUT_OF_MEMORY;

    for (size_t i = 0; i < in_range->count; i++) {
        if (!StdDeck_CardMask_ANY_SET(in_range->combos[i].hand, dead_cards)) {
            pe_range_add_combo(res, in_range->combos[i].hand, in_range->combos[i].weight);
        }
    }

    *out_range = res;
    return PE_STATUS_OK;
}

pe_status_t pe_range_top_percent(
    enum_game_t variant,
    double percent,
    StdDeck_CardMask dead_cards,
    pe_range_t **out_range
) {
    if (!out_range) return PE_STATUS_INVALID_ARG;
    *out_range = NULL;

    /* Top-percent tables rank four-card Omaha hands only. PLO5/PLO6 have no
     * ranking here; refuse instead of returning four-card masks. */
    if (variant == game_omaha5 || variant == game_omaha6 ||
        variant == game_omaha85 || variant == game_omaha86 ||
        variant == game_doubleboard_omaha85)
        return PE_STATUS_NOT_IMPLEMENTED;

    pe_range_t *range = NULL;
    pe_status_t status = pe_range_create(variant, &range);
    if (status != PE_STATUS_OK) return status;

    arp_range_t arp_res;
    memset(&arp_res, 0, sizeof(arp_range_t));

    int ret;
    if (variant == game_omaha || variant == game_omaha5 || variant == game_omaha6) {
        ret = ARP_GetOmahaTopPercentage((float)percent, variant, dead_cards, &arp_res);
    } else if (variant == game_pineapple8) {
        ret = ARP_GetTopPercentage((float)percent, variant, dead_cards, &arp_res);
    } else if (variant == game_7stud || variant == game_7stud8 ||
               variant == game_7studnsq || variant == game_razz) {
        ret = ARP_GetStudTopPercentage((float)percent, variant, dead_cards, &arp_res);
    } else {
        ret = ARP_GetTopPercentage((float)percent, variant, dead_cards, &arp_res);
    }

    if (ret) {
        convert_arp_to_pe(&arp_res, range);
        ARP_FreeRange(&arp_res);
        *out_range = range;
        return PE_STATUS_OK;
    }

    pe_range_free(range);
    return PE_STATUS_ERROR;
}

const char* pe_error_string(pe_status_t status) {
    switch (status) {
        case PE_STATUS_OK: return "No error";
        case PE_STATUS_ERROR: return "Unknown error";
        case PE_STATUS_INVALID_ARG: return "Invalid argument";
        case PE_STATUS_PARSE_ERROR: return "Parsing error";
        case PE_STATUS_OUT_OF_MEMORY: return "Out of memory";
        case PE_STATUS_NOT_IMPLEMENTED: return "Not implemented";
        default: return "Invalid status code";
    }
}
