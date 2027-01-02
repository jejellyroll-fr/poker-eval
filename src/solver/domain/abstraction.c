/*
 * abstraction.c - Port adapter for the existing strength and texture engines
 *
 * Policy identifiers and model provenance live at this existing port. The
 * lower-level hand-strength and board-texture algorithms remain unchanged.
 */

#include <poker_eval/solver/pe_abstraction.h>
#include <poker_eval/engine/solvers/cfr/cfr_core.h>

#include <errno.h>
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#if defined(_WIN32)
#include <process.h>
#include <windows.h>
#define pe_abstraction_getpid _getpid
#else
#include <unistd.h>
#define pe_abstraction_getpid getpid
#endif

#define PE_ABSTRACTION_SCHEMA_VERSION 3u
#define PE_ABSTRACTION_FILE_VERSION 3u
#define PE_ABSTRACTION_FILE_MAGIC "PEABS001"
#define PE_ABSTRACTION_MAX_FILE_BYTES (256u * 1024u * 1024u)
#define PE_ABSTRACTION_MAX_PATH_BYTES 4096u
#define PE_ABSTRACTION_FILE_HEADER_BYTES 92u
#define PE_FNV64_OFFSET 0xcbf29ce484222325ULL
#define PE_FNV64_PRIME 0x100000001b3ULL

struct pe_abstraction_model_t
{
    pe_strength_table_t *strength;
    pe_abstraction_policy_id_t policy_id;
    pe_texture_filter_level_t texture_filter;
    eval_deck_type_t deck_type;
    eval_rules_t rules;
    mask_t board;
    int hole_cards;
    uint32_t training_hand_count;
    uint32_t bucket_count;
    uint32_t street_mask;
    uint32_t seed;
    pe_strength_cluster_opts_t strength_options;
    uint64_t fingerprint;
    uint64_t preprocessing_nanoseconds;
    mask_t *identity_hands;
    size_t identity_hand_count;
    size_t identity_hand_capacity;
    uint32_t *bucket_distribution;
    int provenance_available;
    int preprocessing_timing_available;
};

static const pe_abstraction_policy_descriptor_t g_policies[] = {
    {PE_ABSTRACTION_POLICY_STRENGTH_TEXTURE, "strength_ehs_ehs2_texture", 1u,
     PE_ABSTRACTION_STREET_POSTFLOP, 1u << EVAL_DECK_STANDARD,
     1u << EVAL_RULES_HIGH,
     PE_ABSTRACTION_HOLE_CARDS_BIT(2) | PE_ABSTRACTION_HOLE_CARDS_BIT(4),
     1, 1, 1, 0},
    {PE_ABSTRACTION_POLICY_NONE, "none_identity", 1u,
     PE_ABSTRACTION_STREET_POSTFLOP, UINT32_MAX, UINT32_MAX,
     PE_ABSTRACTION_HOLE_CARDS_BIT(1) | PE_ABSTRACTION_HOLE_CARDS_BIT(2) |
         PE_ABSTRACTION_HOLE_CARDS_BIT(3) | PE_ABSTRACTION_HOLE_CARDS_BIT(4) |
         PE_ABSTRACTION_HOLE_CARDS_BIT(5) | PE_ABSTRACTION_HOLE_CARDS_BIT(6),
     1, 0, 1, 1},
    {PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2, "strength_ehs_ehs2", 1u,
     PE_ABSTRACTION_STREET_POSTFLOP, 1u << EVAL_DECK_STANDARD,
     1u << EVAL_RULES_HIGH,
     PE_ABSTRACTION_HOLE_CARDS_BIT(2) | PE_ABSTRACTION_HOLE_CARDS_BIT(4),
     1, 1, 1, 0},
    {PE_ABSTRACTION_POLICY_LOSSLESS_SUIT, "lossless_suit_canonicalization", 1u,
     PE_ABSTRACTION_STREET_POSTFLOP, 1u << EVAL_DECK_STANDARD,
     1u << EVAL_RULES_HIGH,
     PE_ABSTRACTION_HOLE_CARDS_BIT(2) | PE_ABSTRACTION_HOLE_CARDS_BIT(4) |
         PE_ABSTRACTION_HOLE_CARDS_BIT(5) | PE_ABSTRACTION_HOLE_CARDS_BIT(6),
     1, 0, 1, 0}
};

const pe_abstraction_policy_descriptor_t *pe_abstraction_policy_descriptor(
    pe_abstraction_policy_id_t id)
{
    size_t index;
    for (index = 0u; index < sizeof(g_policies) / sizeof(g_policies[0]); ++index)
        if (g_policies[index].id == id)
            return &g_policies[index];
    return NULL;
}

int pe_abstraction_resolve_plan(const pe_abstraction_policy_plan_t *plan,
                                pe_abstraction_policy_id_t *out_id)
{
    pe_abstraction_policy_id_t id;
    if (plan == NULL || out_id == NULL ||
        plan->version != PE_ABSTRACTION_PLAN_VERSION ||
        plan->actions != PE_ABSTRACTION_ACTION_EXACT)
        return -1;
    if (plan->board == PE_ABSTRACTION_BOARD_EXACT)
    {
        if (plan->texture_filter != PE_TEXTURE_FILTER_NONE)
            return -1;
        if (plan->cards == PE_ABSTRACTION_CARDS_IDENTITY)
            id = PE_ABSTRACTION_POLICY_NONE;
        else if (plan->cards == PE_ABSTRACTION_CARDS_SUIT_ORBITS)
            id = PE_ABSTRACTION_POLICY_LOSSLESS_SUIT;
        else if (plan->cards == PE_ABSTRACTION_CARDS_EHS_EHS2)
            id = PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2;
        else
            return -1;
    }
    else if (plan->board == PE_ABSTRACTION_BOARD_TEXTURE &&
             plan->cards == PE_ABSTRACTION_CARDS_EHS_EHS2 &&
             plan->texture_filter > PE_TEXTURE_FILTER_NONE &&
             plan->texture_filter < PE_TEXTURE_FILTER_COUNT)
        id = PE_ABSTRACTION_POLICY_STRENGTH_TEXTURE;
    else
        return -1;
    *out_id = id;
    return 0;
}

int pe_abstraction_model_plan(const pe_abstraction_model_t *model,
                              pe_abstraction_policy_plan_t *out_plan)
{
    pe_abstraction_policy_plan_t plan;
    if (model == NULL || out_plan == NULL || !model->provenance_available)
        return -1;
    memset(&plan, 0, sizeof(plan));
    plan.version = PE_ABSTRACTION_PLAN_VERSION;
    plan.actions = PE_ABSTRACTION_ACTION_EXACT;
    plan.board = PE_ABSTRACTION_BOARD_EXACT;
    plan.texture_filter = PE_TEXTURE_FILTER_NONE;
    switch (model->policy_id)
    {
    case PE_ABSTRACTION_POLICY_NONE:
        plan.cards = PE_ABSTRACTION_CARDS_IDENTITY;
        break;
    case PE_ABSTRACTION_POLICY_LOSSLESS_SUIT:
        plan.cards = PE_ABSTRACTION_CARDS_SUIT_ORBITS;
        break;
    case PE_ABSTRACTION_POLICY_STRENGTH_TEXTURE:
    case PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2:
        plan.cards = PE_ABSTRACTION_CARDS_EHS_EHS2;
        if (model->texture_filter != PE_TEXTURE_FILTER_NONE)
        {
            plan.board = PE_ABSTRACTION_BOARD_TEXTURE;
            plan.texture_filter = model->texture_filter;
        }
        break;
    default:
        return -1;
    }
    *out_plan = plan;
    return 0;
}

static uint64_t fnv1a_bytes(uint64_t hash, const void *data, size_t size)
{
    const unsigned char *bytes = (const unsigned char *)data;
    size_t index;
    for (index = 0u; index < size; ++index)
    {
        hash ^= bytes[index];
        hash *= PE_FNV64_PRIME;
    }
    return hash;
}

static uint64_t fnv1a_u32(uint64_t hash, uint32_t value)
{
    unsigned char bytes[4];
    unsigned int index;
    for (index = 0u; index < 4u; ++index)
        bytes[index] = (unsigned char)((value >> (index * 8u)) & 0xffu);
    return fnv1a_bytes(hash, bytes, sizeof(bytes));
}

static uint64_t fnv1a_u64(uint64_t hash, uint64_t value)
{
    unsigned char bytes[8];
    unsigned int index;
    for (index = 0u; index < 8u; ++index)
        bytes[index] = (unsigned char)((value >> (index * 8u)) & 0xffu);
    return fnv1a_bytes(hash, bytes, sizeof(bytes));
}

static uint64_t fnv1a_double(uint64_t hash, double value)
{
    union
    {
        double floating;
        uint64_t bits;
    } representation;
    representation.floating = value;
    return fnv1a_u64(hash, representation.bits);
}

static uint64_t model_fingerprint(const pe_abstraction_model_t *model)
{
    static const char identity[] = "poker-eval-abstraction-mapping/v2";
    uint64_t hash = fnv1a_bytes(PE_FNV64_OFFSET, identity, sizeof(identity) - 1u);
    size_t index;

    hash = fnv1a_u32(hash, (uint32_t)model->policy_id);
    hash = fnv1a_u32(hash, (uint32_t)model->deck_type);
    hash = fnv1a_u32(hash, (uint32_t)model->rules);
    hash = fnv1a_u64(hash, (uint64_t)model->board);
    hash = fnv1a_u32(hash, (uint32_t)model->hole_cards);
    hash = fnv1a_u32(hash, (uint32_t)model->texture_filter);
    hash = fnv1a_u32(hash, model->seed);
    hash = fnv1a_u32(hash, (uint32_t)model->strength_options.n_buckets);
    hash = fnv1a_u32(hash, (uint32_t)model->strength_options.max_iterations);
    hash = fnv1a_u32(hash, model->strength_options.max_samples);
    hash = fnv1a_u32(hash, model->strength_options.opp_samples);
    hash = fnv1a_u32(hash, model->bucket_count);
    hash = fnv1a_u32(hash, model->training_hand_count);
    for (index = 0u; index < model->identity_hand_count; ++index)
        hash = fnv1a_u64(hash, (uint64_t)model->identity_hands[index]);
    for (index = 0u; index < model->bucket_count; ++index)
    {
        hash = fnv1a_u32(hash, model->bucket_distribution[index]);
        if (model->strength != NULL)
        {
            double centroid_ehs;
            double centroid_ehs2;
            hash = fnv1a_double(hash, pe_strength_table_bucket_ehs(
                model->strength, (int)index));
            hash = fnv1a_double(hash, pe_strength_table_bucket_ehs2(
                model->strength, (int)index));
            if (pe_strength_table_bucket_centroid(model->strength, (int)index,
                                                  &centroid_ehs,
                                                  &centroid_ehs2) == 0)
            {
                hash = fnv1a_double(hash, centroid_ehs);
                hash = fnv1a_double(hash, centroid_ehs2);
            }
        }
    }
    return hash;
}

static int compare_masks(const void *left, const void *right)
{
    mask_t a = *(const mask_t *)left;
    mask_t b = *(const mask_t *)right;
    return a < b ? -1 : (a > b ? 1 : 0);
}

static mask_t permute_suits(mask_t cards, const int permutation[4])
{
    mask_t result = 0u;
    int card;
    for (card = 0; card < 52; ++card)
        if ((cards & ((mask_t)1u << card)) != 0u)
            result |= (mask_t)1u << (card % 13 + 13 * permutation[card / 13]);
    return result;
}

static int next_suit_permutation(int permutation[4])
{
    int pivot = 2;
    int successor;
    int left;
    int right;
    while (pivot >= 0 && permutation[pivot] >= permutation[pivot + 1])
        --pivot;
    if (pivot < 0)
        return 0;
    successor = 3;
    while (permutation[successor] <= permutation[pivot])
        --successor;
    {
        int temporary = permutation[pivot];
        permutation[pivot] = permutation[successor];
        permutation[successor] = temporary;
    }
    left = pivot + 1;
    right = 3;
    while (left < right)
    {
        int temporary = permutation[left];
        permutation[left++] = permutation[right];
        permutation[right--] = temporary;
    }
    return 1;
}

static mask_t canonicalize_suit_hand(mask_t board, mask_t hand)
{
    int permutation[4] = {0, 1, 2, 3};
    mask_t canonical = hand;
    do
    {
        if (permute_suits(board, permutation) == board)
        {
            mask_t candidate = permute_suits(hand, permutation);
            if (candidate < canonical)
                canonical = candidate;
        }
    } while (next_suit_permutation(permutation));
    return canonical;
}

static size_t unique_sorted_masks(mask_t *masks, size_t count)
{
    size_t input;
    size_t output = 0u;
    qsort(masks, count, sizeof(mask_t), compare_masks);
    for (input = 0u; input < count; ++input)
        if (output == 0u || masks[input] != masks[output - 1u])
            masks[output++] = masks[input];
    return output;
}

static int identity_bucket_index(const pe_abstraction_model_t *model, mask_t hand)
{
    size_t low = 0u;
    size_t high;
    if (model->policy_id == PE_ABSTRACTION_POLICY_LOSSLESS_SUIT)
        hand = canonicalize_suit_hand(model->board, hand);
    high = model->identity_hand_count;
    while (low < high)
    {
        size_t middle = low + (high - low) / 2u;
        if (model->identity_hands[middle] == hand)
            return (int)middle;
        if (model->identity_hands[middle] < hand)
            low = middle + 1u;
        else
            high = middle;
    }
    return -1;
}

static int monotonic_nanoseconds(uint64_t *out_nanoseconds)
{
    if (out_nanoseconds == NULL)
        return -1;
#if defined(_WIN32)
    {
        LARGE_INTEGER frequency;
        LARGE_INTEGER counter;
        if (!QueryPerformanceFrequency(&frequency) ||
            !QueryPerformanceCounter(&counter) || frequency.QuadPart <= 0)
            return -1;
        *out_nanoseconds = (uint64_t)(counter.QuadPart / frequency.QuadPart) *
                               1000000000u +
                           (uint64_t)(counter.QuadPart % frequency.QuadPart) *
                               1000000000u / (uint64_t)frequency.QuadPart;
        return 0;
    }
#else
    {
        struct timespec now;
        if (clock_gettime(CLOCK_MONOTONIC, &now) != 0 || now.tv_sec < 0 ||
            now.tv_nsec < 0)
            return -1;
        *out_nanoseconds = (uint64_t)now.tv_sec * 1000000000u +
                           (uint64_t)now.tv_nsec;
        return 0;
    }
#endif
}

static int postflop_street_mask(mask_t board)
{
    switch (mask_popcount(board))
    {
        case 3: return PE_ABSTRACTION_STREET_FLOP;
        case 4: return PE_ABSTRACTION_STREET_TURN;
        case 5: return PE_ABSTRACTION_STREET_RIVER;
        default: return 0;
    }
}

/* eval_context_validate_mask() validates evaluator inputs and therefore
 * requires at least five cards. An abstraction hand can be smaller: validate
 * its actual cards by adding deck-valid padding cards only for that generic
 * subset check. */
static int abstraction_cards_valid(const EvalContext *ctx, mask_t hole,
                                   mask_t board)
{
    mask_t cards;
    int count;
    int card;

    if (ctx == NULL || (hole & board) != 0u)
        return 0;
    cards = hole | board;
    count = mask_popcount(cards);
    if (eval_context_validate_mask(ctx, cards))
        return 1;
    while (count < 5)
    {
        int padded = 0;
        for (card = 0; card < (int)(sizeof(mask_t) * CHAR_BIT); ++card)
        {
            mask_t bit = (mask_t)1 << card;
            if ((cards & bit) == 0u &&
                eval_context_validate_mask(ctx, cards | bit))
            {
                cards |= bit;
                ++count;
                padded = 1;
                break;
            }
        }
        if (!padded)
            return 0;
    }
    return 1;
}

static int street_matches_board(int street, mask_t board)
{
    int expected = postflop_street_mask(board);
    if (expected == PE_ABSTRACTION_STREET_FLOP)
        return street == CFR_STREET_FLOP;
    if (expected == PE_ABSTRACTION_STREET_TURN)
        return street == CFR_STREET_TURN;
    if (expected == PE_ABSTRACTION_STREET_RIVER)
        return street == CFR_STREET_RIVER;
    return 0;
}

static void normalize_strength_options(pe_strength_cluster_opts_t *options)
{
    if (options->n_buckets == 0)
        options->n_buckets = PE_SBK_DEFAULT_BUCKETS;
    if (options->hole_cards == 0)
        options->hole_cards = 2;
    if (options->max_samples == 0u)
        options->max_samples = PE_SBK_DEFAULT_MAX_SAMPLES;
    if (options->opp_samples == 0u)
        options->opp_samples = PE_SBK_DEFAULT_OPP_SAMPLES;
    if (options->max_iterations == 0)
        options->max_iterations = PE_SBK_DEFAULT_ITERATIONS;
}

int pe_abstraction_estimate_training(pe_abstraction_policy_id_t policy,
    size_t hand_count, const pe_abstraction_config_t *config,
    pe_abstraction_training_memory_t *out)
{
    pe_abstraction_training_memory_t estimate;
    const pe_abstraction_policy_descriptor_t *descriptor = pe_abstraction_policy_descriptor(policy);
    pe_strength_cluster_opts_t options = {0};
    pe_texture_filter_level_t filter = PE_TEXTURE_FILTER_NONE;
    uint64_t peak, resident, distribution;
    if (!out || !descriptor || !descriptor->implemented || !hand_count ||
        hand_count > (PE_ABSTRACTION_MAX_FILE_BYTES - PE_ABSTRACTION_FILE_HEADER_BYTES) / sizeof(mask_t))
        return -1;
    if (config)
    {
        options = config->strength;
        filter = config->texture_filter;
    }
    if (filter < PE_TEXTURE_FILTER_NONE || filter >= PE_TEXTURE_FILTER_COUNT)
        return -1;
    distribution = (uint64_t)hand_count * sizeof(uint32_t);
    if (policy == PE_ABSTRACTION_POLICY_NONE || policy == PE_ABSTRACTION_POLICY_LOSSLESS_SUIT)
    {
        if (filter != PE_TEXTURE_FILTER_NONE) return -1;
        resident = (uint64_t)hand_count * sizeof(mask_t) + distribution;
        peak = resident;
    }
    else
    {
        normalize_strength_options(&options);
        if (options.hole_cards < 0 || options.hole_cards >= 32 ||
            !(descriptor->hole_cards_mask & PE_ABSTRACTION_HOLE_CARDS_BIT(options.hole_cards)) ||
            (policy == PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2 && filter != PE_TEXTURE_FILTER_NONE) ||
            pe_strength_table_train_memory_estimate(hand_count, &options, &peak, &resident))
            return -1;
        if (resident + distribution > peak) peak = resident + distribution;
        resident += distribution;
    }
    estimate.peak_requested_bytes_upper = sizeof(pe_abstraction_model_t) + peak;
    estimate.resident_requested_bytes_upper = sizeof(pe_abstraction_model_t) + resident;
    *out = estimate;
    return 0;
}

static int abstraction_train_policy(pe_abstraction_model_t **out,
                                    const EvalContext *ctx,
                                    mask_t board,
                                    const mask_t *hands,
                                    size_t hand_count,
                                    const pe_abstraction_config_t *config,
                                    pe_abstraction_policy_id_t policy_id)
{
    pe_abstraction_model_t *model;
    pe_strength_cluster_opts_t options = {0};
    pe_texture_filter_level_t filter = PE_TEXTURE_FILTER_NONE;
    const pe_abstraction_policy_descriptor_t *descriptor;
    const EvalConfig *eval_config;
    uint64_t training_start = 0u;
    uint64_t training_end = 0u;
    size_t index;

    if (out == NULL || ctx == NULL || hands == NULL || hand_count == 0u ||
        hand_count > UINT32_MAX ||
        hand_count > (PE_ABSTRACTION_MAX_FILE_BYTES -
                      PE_ABSTRACTION_FILE_HEADER_BYTES) / sizeof(mask_t) ||
        hand_count > SIZE_MAX / sizeof(mask_t))
        return -1;
    *out = NULL;
    if (config != NULL)
    {
        options = config->strength;
        filter = config->texture_filter;
    }
    descriptor = pe_abstraction_policy_descriptor(policy_id);
    eval_config = eval_context_get_config(ctx);
    if (descriptor == NULL || !descriptor->implemented || eval_config == NULL ||
        postflop_street_mask(board) == 0 ||
        (unsigned int)eval_config->deck_type >= 32u ||
        (descriptor->deck_mask & (1u << (unsigned int)eval_config->deck_type)) == 0u ||
        (unsigned int)eval_config->rules >= 32u ||
        eval_config->rules >= EVAL_RULES_MAX ||
        (descriptor->rules_mask & (1u << (unsigned int)eval_config->rules)) == 0u ||
        filter < PE_TEXTURE_FILTER_NONE || filter >= PE_TEXTURE_FILTER_COUNT)
        return -1;

    if (policy_id == PE_ABSTRACTION_POLICY_STRENGTH_TEXTURE ||
        policy_id == PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2)
    {
        if (eval_config->deck_type != EVAL_DECK_STANDARD ||
            eval_config->rules != EVAL_RULES_HIGH)
            return -1;
        normalize_strength_options(&options);
        if (options.hole_cards < 0 || options.hole_cards >= 32 ||
            (descriptor->hole_cards_mask &
             PE_ABSTRACTION_HOLE_CARDS_BIT(options.hole_cards)) == 0u)
            return -1;
        if (policy_id == PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2 &&
            filter != PE_TEXTURE_FILTER_NONE)
            return -1;
    }
    else if (filter != PE_TEXTURE_FILTER_NONE)
        return -1;
    if (monotonic_nanoseconds(&training_start) != 0)
        training_start = 0u;

    model = (pe_abstraction_model_t *)calloc(1u, sizeof(*model));
    if (model == NULL)
        return -1;
    model->policy_id = policy_id;
    model->texture_filter = filter;
    model->deck_type = eval_config->deck_type;
    model->rules = eval_config->rules;
    model->board = board;
    model->training_hand_count = (uint32_t)hand_count;
    model->street_mask = (uint32_t)postflop_street_mask(board);
    model->provenance_available = 1;
    model->seed = options.seed;
    if (policy_id == PE_ABSTRACTION_POLICY_NONE ||
        policy_id == PE_ABSTRACTION_POLICY_LOSSLESS_SUIT)
        model->seed = 0u;

    if (policy_id == PE_ABSTRACTION_POLICY_NONE ||
        policy_id == PE_ABSTRACTION_POLICY_LOSSLESS_SUIT)
    {
        int card_count = mask_popcount(hands[0]);
        if (hand_count > (size_t)INT_MAX || card_count < 1 || card_count >= 32 ||
            (descriptor->hole_cards_mask &
             PE_ABSTRACTION_HOLE_CARDS_BIT(card_count)) == 0u)
            goto fail;
        model->identity_hands = (mask_t *)malloc(hand_count * sizeof(mask_t));
        if (model->identity_hands == NULL)
            goto fail;
        model->identity_hand_capacity = hand_count;
        for (index = 0u; index < hand_count; ++index)
        {
            model->identity_hands[index] = hands[index];
            if (mask_popcount(hands[index]) != card_count ||
                !abstraction_cards_valid(ctx, hands[index], board))
                goto fail;
            if (policy_id == PE_ABSTRACTION_POLICY_LOSSLESS_SUIT)
                model->identity_hands[index] = canonicalize_suit_hand(board, hands[index]);
        }
        if (policy_id == PE_ABSTRACTION_POLICY_LOSSLESS_SUIT &&
            (eval_config->deck_type != EVAL_DECK_STANDARD ||
             eval_config->rules != EVAL_RULES_HIGH ||
             (card_count != 2 && card_count != 4 && card_count != 5 && card_count != 6)))
            goto fail;
        model->identity_hand_count = unique_sorted_masks(model->identity_hands,
                                                         hand_count);
        if (policy_id == PE_ABSTRACTION_POLICY_NONE &&
            model->identity_hand_count != hand_count)
            goto fail;
        model->hole_cards = card_count;
        model->bucket_count = (uint32_t)model->identity_hand_count;
        if ((uint64_t)model->identity_hand_count * sizeof(mask_t) +
                (uint64_t)model->bucket_count * sizeof(uint32_t) >
            PE_ABSTRACTION_MAX_FILE_BYTES - PE_ABSTRACTION_FILE_HEADER_BYTES)
            goto fail;
        model->bucket_distribution = (uint32_t *)calloc(
            model->bucket_count, sizeof(uint32_t));
        if (model->bucket_distribution == NULL)
            goto fail;
        for (index = 0u; index < hand_count; ++index)
        {
            int bucket = identity_bucket_index(model, hands[index]);
            if (bucket < 0 || model->bucket_distribution[bucket] == UINT32_MAX)
                goto fail;
            ++model->bucket_distribution[bucket];
        }
    }
    else
    {
        for (index = 0u; index < hand_count; ++index)
        {
            if (mask_popcount(hands[index]) != options.hole_cards ||
                !abstraction_cards_valid(ctx, hands[index], board))
                goto fail;
        }
        model->hole_cards = options.hole_cards;
        model->strength = pe_strength_table_train(ctx, board, hands, hand_count,
                                                  &options, NULL);
        if (model->strength == NULL)
            goto fail;
        if (pe_strength_table_get_options(model->strength,
                                          &model->strength_options) != 0)
            goto fail;
        model->bucket_count = (uint32_t)pe_strength_table_count(model->strength);
        if (model->bucket_count == 0u)
            goto fail;
        model->bucket_distribution = (uint32_t *)calloc(
            model->bucket_count, sizeof(uint32_t));
        if (model->bucket_distribution == NULL)
            goto fail;
        for (index = 0u; index < model->bucket_count; ++index)
        {
            int bucket_size = pe_strength_table_bucket_size(
                model->strength, (int)index);
            if (bucket_size < 0)
                goto fail;
            model->bucket_distribution[index] = (uint32_t)bucket_size;
        }
    }

    model->fingerprint = model_fingerprint(model);
    if (training_start != 0u &&
        monotonic_nanoseconds(&training_end) == 0 && training_end >= training_start)
    {
        model->preprocessing_nanoseconds = training_end - training_start;
        model->preprocessing_timing_available = 1;
    }
    *out = model;
    return 0;

fail:
    pe_strength_table_free(model->strength);
    free(model->identity_hands);
    free(model->bucket_distribution);
    free(model);
    return -1;
}

int pe_abstraction_train_with_policy(pe_abstraction_model_t **out,
                                     const EvalContext *ctx,
                                     mask_t board,
                                     const mask_t *hands,
                                     size_t hand_count,
                                     const pe_abstraction_config_t *config,
                                     pe_abstraction_policy_id_t policy_id)
{
    return abstraction_train_policy(out, ctx, board, hands, hand_count,
                                    config, policy_id);
}

int pe_abstraction_train_plan(pe_abstraction_model_t **out,
                              const EvalContext *ctx, mask_t board,
                              const mask_t *hands, size_t hand_count,
                              const pe_strength_cluster_opts_t *strength,
                              const pe_abstraction_policy_plan_t *plan)
{
    pe_abstraction_policy_id_t id;
    pe_abstraction_config_t config;
    if (out == NULL)
        return -1;
    *out = NULL;
    if (pe_abstraction_resolve_plan(plan, &id) != 0)
        return -1;
    memset(&config, 0, sizeof(config));
    if (strength != NULL)
        config.strength = *strength;
    config.texture_filter = plan->texture_filter;
    return pe_abstraction_train_with_policy(out, ctx, board, hands, hand_count,
                                            &config, id);
}

int pe_abstraction_train_streets(
    const EvalContext *ctx, uint32_t selected_streets,
    const pe_abstraction_street_spec_t specs[3],
    pe_abstraction_model_t *out_models[3])
{
    pe_abstraction_model_t *models[3] = {NULL, NULL, NULL};
    mask_t previous_board = MASK_EMPTY;
    int hole_cards = 0;
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    if (out_models == NULL)
        return -1;
    for (size_t i = 0u; i < 3u; ++i)
        out_models[i] = NULL;
    if (ctx == NULL || specs == NULL || ops == NULL ||
        selected_streets == 0u ||
        (selected_streets & ~(uint32_t)PE_ABSTRACTION_STREET_POSTFLOP) != 0u)
        return -1;

    /* Validate the sequence before starting any potentially costly training. */
    for (size_t i = 0u; i < 3u; ++i)
    {
        pe_abstraction_policy_id_t id;
        const pe_abstraction_street_spec_t *spec = &specs[i];
        if ((selected_streets & (1u << i)) == 0u)
            continue;
        if (mask_popcount(spec->board) != (int)i + 3 ||
            !mask_is_subset(previous_board, spec->board) ||
            spec->hands == NULL || spec->hand_count == 0u ||
            pe_abstraction_resolve_plan(&spec->plan, &id) != 0)
            return -1;
        if (hole_cards == 0)
            hole_cards = mask_popcount(spec->hands[0]);
        if (hole_cards <= 0)
            return -1;
        for (size_t hand = 0u; hand < spec->hand_count; ++hand)
            if (mask_popcount(spec->hands[hand]) != hole_cards ||
                !abstraction_cards_valid(ctx, spec->hands[hand], spec->board))
                return -1;
        previous_board = spec->board;
    }
    for (size_t i = 0u; i < 3u; ++i)
    {
        const pe_abstraction_street_spec_t *spec = &specs[i];
        if ((selected_streets & (1u << i)) != 0u &&
            pe_abstraction_train_plan(&models[i], ctx, spec->board, spec->hands,
                                      spec->hand_count, &spec->strength,
                                      &spec->plan) != 0)
        {
            for (size_t j = 0u; j < 3u; ++j)
                ops->destroy(models[j]);
            return -1;
        }
    }
    for (size_t i = 0u; i < 3u; ++i)
        out_models[i] = models[i];
    return 0;
}

static int abstraction_train(pe_abstraction_model_t **out,
                             const EvalContext *ctx,
                             mask_t board,
                             const mask_t *hands,
                             size_t hand_count,
                             const pe_abstraction_config_t *config)
{
    return pe_abstraction_train_with_policy(
        out, ctx, board, hands, hand_count, config,
        PE_ABSTRACTION_POLICY_STRENGTH_TEXTURE);
}

static int write_u32(FILE *stream, uint32_t value)
{
    unsigned char bytes[4];
    unsigned int index;
    for (index = 0u; index < 4u; ++index)
        bytes[index] = (unsigned char)((value >> (8u * index)) & 0xffu);
    return fwrite(bytes, 1u, sizeof(bytes), stream) == sizeof(bytes) ? 0 : -1;
}

static int write_u64(FILE *stream, uint64_t value)
{
    unsigned char bytes[8];
    unsigned int index;
    for (index = 0u; index < 8u; ++index)
        bytes[index] = (unsigned char)((value >> (8u * index)) & 0xffu);
    return fwrite(bytes, 1u, sizeof(bytes), stream) == sizeof(bytes) ? 0 : -1;
}

static int read_u32(FILE *stream, uint32_t *out)
{
    unsigned char bytes[4];
    unsigned int index;
    uint32_t value = 0u;
    if (fread(bytes, 1u, sizeof(bytes), stream) != sizeof(bytes))
        return -1;
    for (index = 0u; index < 4u; ++index)
        value |= (uint32_t)bytes[index] << (8u * index);
    *out = value;
    return 0;
}

static int read_u64(FILE *stream, uint64_t *out)
{
    unsigned char bytes[8];
    unsigned int index;
    uint64_t value = 0u;
    if (fread(bytes, 1u, sizeof(bytes), stream) != sizeof(bytes))
        return -1;
    for (index = 0u; index < 8u; ++index)
        value |= (uint64_t)bytes[index] << (8u * index);
    *out = value;
    return 0;
}

static int make_temp_path(const char *path, const char *suffix, char **out)
{
    char *temp;
    int written;
    if (path == NULL || suffix == NULL || out == NULL)
        return -1;
    temp = (char *)malloc(PE_ABSTRACTION_MAX_PATH_BYTES);
    if (temp == NULL)
        return -1;
    written = snprintf(temp, PE_ABSTRACTION_MAX_PATH_BYTES, "%s.%ld.%s", path,
                       (long)pe_abstraction_getpid(), suffix);
    if (written < 0 || (size_t)written >= PE_ABSTRACTION_MAX_PATH_BYTES)
    {
        free(temp);
        return -1;
    }
    *out = temp;
    return 0;
}

static int copy_file_bytes(FILE *source, FILE *destination, uint64_t max_size,
                           uint64_t *out_size, uint64_t *in_out_hash)
{
    unsigned char buffer[8192];
    uint64_t size = 0u;
    uint64_t hash = in_out_hash != NULL ? *in_out_hash : PE_FNV64_OFFSET;
    size_t count;
    while ((count = fread(buffer, 1u, sizeof(buffer), source)) != 0u)
    {
        if ((uint64_t)count > max_size - size ||
            fwrite(buffer, 1u, count, destination) != count)
            return -1;
        size += (uint64_t)count;
        hash = fnv1a_bytes(hash, buffer, count);
    }
    if (ferror(source))
        return -1;
    if (out_size != NULL)
        *out_size = size;
    if (in_out_hash != NULL)
        *in_out_hash = hash;
    return 0;
}

static int abstraction_save(const pe_abstraction_model_t *model,
                            const char *path)
{
    char *strength_path = NULL;
    char *temp_path = NULL;
    FILE *source = NULL;
    FILE *target = NULL;
    uint64_t strength_size = 0u;
    uint64_t artifact_hash = PE_FNV64_OFFSET;
    uint64_t max_strength_size;
    uint32_t index;
    int status = -1;

    if (model == NULL || path == NULL ||
        pe_abstraction_policy_descriptor(model->policy_id) == NULL ||
        !pe_abstraction_policy_descriptor(model->policy_id)->implemented)
        return -1;
    if (!model->provenance_available)
        return model->strength != NULL
            ? pe_strength_table_save(model->strength, path) : -1;
    if (model->identity_hand_count >
        (PE_ABSTRACTION_MAX_FILE_BYTES - PE_ABSTRACTION_FILE_HEADER_BYTES) /
            sizeof(uint64_t))
        return -1;
    if (model->bucket_distribution == NULL || model->bucket_count == 0u ||
        (uint64_t)model->identity_hand_count * sizeof(uint64_t) +
            (uint64_t)model->bucket_count * sizeof(uint32_t) >
        PE_ABSTRACTION_MAX_FILE_BYTES - PE_ABSTRACTION_FILE_HEADER_BYTES)
        return -1;
    max_strength_size = PE_ABSTRACTION_MAX_FILE_BYTES -
        PE_ABSTRACTION_FILE_HEADER_BYTES -
        (uint64_t)model->identity_hand_count * sizeof(uint64_t) -
        (uint64_t)model->bucket_count * sizeof(uint32_t);
    if (make_temp_path(path, "strength.sbk", &strength_path) != 0 ||
        make_temp_path(path, "metadata.tmp", &temp_path) != 0)
        goto done;
    if (model->strength != NULL &&
        pe_strength_table_save(model->strength, strength_path) != 0)
        goto done;
    if (model->strength != NULL)
    {
        source = fopen(strength_path, "rb");
        if (source == NULL)
            goto done;
    }
    target = fopen(temp_path, "wb");
    if (target == NULL)
        goto done;
    if (fwrite(PE_ABSTRACTION_FILE_MAGIC, 1u, 8u, target) != 8u ||
        write_u32(target, PE_ABSTRACTION_FILE_VERSION) != 0 ||
        write_u32(target, (uint32_t)model->policy_id) != 0 ||
        write_u32(target, (uint32_t)model->texture_filter) != 0 ||
        write_u32(target, (uint32_t)model->deck_type) != 0 ||
        write_u32(target, (uint32_t)model->rules) != 0 ||
        write_u32(target, (uint32_t)model->hole_cards) != 0 ||
        write_u32(target, model->seed) != 0 ||
        write_u32(target, model->training_hand_count) != 0 ||
        write_u32(target, (uint32_t)model->identity_hand_count) != 0 ||
        write_u32(target, model->bucket_count) != 0 ||
        write_u32(target, model->bucket_count) != 0 ||
        write_u64(target, (uint64_t)model->board) != 0 ||
        write_u64(target, model->fingerprint) != 0 ||
        write_u64(target, model->preprocessing_nanoseconds) != 0)
        goto done;
    /* Payload metadata follows its bytes; write a placeholder and backfill. */
    {
        long payload_offset = ftell(target);
        if (payload_offset < 0 || write_u64(target, 0u) != 0 ||
            write_u64(target, 0u) != 0)
            goto done;
        for (index = 0u; index < (uint32_t)model->identity_hand_count; ++index)
        {
            uint64_t hand = (uint64_t)model->identity_hands[index];
            if (write_u64(target, hand) != 0)
                goto done;
            artifact_hash = fnv1a_u64(artifact_hash, hand);
        }
        for (index = 0u; index < model->bucket_count; ++index)
        {
            if (write_u32(target, model->bucket_distribution[index]) != 0)
                goto done;
            artifact_hash = fnv1a_u32(artifact_hash,
                                      model->bucket_distribution[index]);
        }
        if (source != NULL && copy_file_bytes(source, target, max_strength_size,
                                              &strength_size, &artifact_hash) != 0)
            goto done;
        if (fseek(target, payload_offset, SEEK_SET) != 0 ||
            write_u64(target, strength_size) != 0 ||
            write_u64(target, artifact_hash) != 0 ||
            fseek(target, 0L, SEEK_END) != 0)
            goto done;
    }
    if (fclose(target) != 0)
    {
        target = NULL;
        goto done;
    }
    target = NULL;
    if (source != NULL)
    {
        fclose(source);
        source = NULL;
    }
#if defined(_WIN32)
    if (!MoveFileExA(temp_path, path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH))
#else
    if (rename(temp_path, path) != 0)
#endif
        goto done;
    status = 0;

done:
    if (target != NULL)
        fclose(target);
    if (source != NULL)
        fclose(source);
    if (strength_path != NULL)
        remove(strength_path);
    if (temp_path != NULL)
        remove(temp_path);
    free(strength_path);
    free(temp_path);
    return status;
}

static pe_abstraction_model_t *load_versioned(const char *path)
{
    FILE *stream = NULL;
    pe_abstraction_model_t *model = NULL;
    char magic[8];
    uint32_t version, policy_id, filter, deck, rules, hole_cards, seed;
    uint32_t training_count, identity_count, bucket_count, distribution_count;
    uint64_t board, fingerprint, preprocessing_ns, payload_size, payload_hash;
    uint64_t measured_hash = PE_FNV64_OFFSET;
    uint64_t index;
    unsigned char buffer[8192];
    FILE *strength_stream = NULL;

    stream = fopen(path, "rb");
    if (stream == NULL)
        return NULL;
    if (fread(magic, 1u, sizeof(magic), stream) != sizeof(magic) ||
        memcmp(magic, PE_ABSTRACTION_FILE_MAGIC, sizeof(magic)) != 0 ||
        read_u32(stream, &version) != 0 || version != PE_ABSTRACTION_FILE_VERSION ||
        read_u32(stream, &policy_id) != 0 || policy_id >= PE_ABSTRACTION_POLICY_COUNT ||
        read_u32(stream, &filter) != 0 || filter >= PE_TEXTURE_FILTER_COUNT ||
        read_u32(stream, &deck) != 0 || deck >= EVAL_DECK_MAX ||
        read_u32(stream, &rules) != 0 || rules >= EVAL_RULES_MAX ||
        read_u32(stream, &hole_cards) != 0 || hole_cards == 0u || hole_cards > 6u ||
        read_u32(stream, &seed) != 0 ||
        read_u32(stream, &training_count) != 0 || training_count == 0u ||
        read_u32(stream, &identity_count) != 0 || identity_count > training_count ||
        read_u32(stream, &bucket_count) != 0 || bucket_count == 0u ||
        read_u32(stream, &distribution_count) != 0 ||
        distribution_count != bucket_count ||
        read_u64(stream, &board) != 0 || read_u64(stream, &fingerprint) != 0 ||
        read_u64(stream, &preprocessing_ns) != 0 ||
        (uint64_t)identity_count * sizeof(uint64_t) +
                (uint64_t)distribution_count * sizeof(uint32_t) >
            PE_ABSTRACTION_MAX_FILE_BYTES - PE_ABSTRACTION_FILE_HEADER_BYTES ||
        read_u64(stream, &payload_size) != 0 ||
        payload_size > PE_ABSTRACTION_MAX_FILE_BYTES -
                           PE_ABSTRACTION_FILE_HEADER_BYTES -
                           (uint64_t)identity_count * sizeof(uint64_t) -
                           (uint64_t)distribution_count * sizeof(uint32_t) ||
        read_u64(stream, &payload_hash) != 0)
        goto fail;
    model = (pe_abstraction_model_t *)calloc(1u, sizeof(*model));
    if (model == NULL)
        goto fail;
    model->policy_id = (pe_abstraction_policy_id_t)policy_id;
    {
        const pe_abstraction_policy_descriptor_t *descriptor =
            pe_abstraction_policy_descriptor(model->policy_id);
        if (descriptor == NULL || !descriptor->implemented ||
            (descriptor->deck_mask & (1u << deck)) == 0u ||
            (descriptor->rules_mask & (1u << rules)) == 0u ||
            hole_cards >= 32u ||
            (descriptor->hole_cards_mask &
             PE_ABSTRACTION_HOLE_CARDS_BIT(hole_cards)) == 0u)
            goto fail;
    }
    model->texture_filter = (pe_texture_filter_level_t)filter;
    model->deck_type = (eval_deck_type_t)deck;
    model->rules = (eval_rules_t)rules;
    model->hole_cards = (int)hole_cards;
    model->seed = seed;
    model->training_hand_count = training_count;
    model->identity_hand_count = identity_count;
    model->identity_hand_capacity = identity_count;
    model->bucket_count = bucket_count;
    model->board = (mask_t)board;
    model->street_mask = (uint32_t)postflop_street_mask(model->board);
    model->fingerprint = fingerprint;
    model->preprocessing_nanoseconds = preprocessing_ns;
    model->preprocessing_timing_available = preprocessing_ns != 0u;
    model->provenance_available = 1;
    if (model->street_mask == 0u)
        goto fail;
    if (identity_count != 0u)
    {
        model->identity_hands = (mask_t *)malloc((size_t)identity_count * sizeof(mask_t));
        if (model->identity_hands == NULL)
            goto fail;
        for (index = 0u; index < identity_count; ++index)
        {
            uint64_t hand;
            if (read_u64(stream, &hand) != 0)
                goto fail;
            model->identity_hands[index] = (mask_t)hand;
            measured_hash = fnv1a_u64(measured_hash, hand);
            if (index > 0u && model->identity_hands[index] <=
                                  model->identity_hands[index - 1u])
                goto fail;
        }
    }
    model->bucket_distribution = (uint32_t *)calloc(
        model->bucket_count, sizeof(uint32_t));
    if (model->bucket_distribution == NULL)
        goto fail;
    for (index = 0u; index < distribution_count; ++index)
    {
        if (read_u32(stream, &model->bucket_distribution[index]) != 0)
            goto fail;
        measured_hash = fnv1a_u32(measured_hash,
                                  model->bucket_distribution[index]);
    }
    if ((model->policy_id == PE_ABSTRACTION_POLICY_NONE &&
         (identity_count != training_count || payload_size != 0u || bucket_count != identity_count)) ||
        (model->policy_id == PE_ABSTRACTION_POLICY_LOSSLESS_SUIT &&
         (identity_count == 0u || payload_size != 0u || bucket_count != identity_count)) ||
        (model->policy_id != PE_ABSTRACTION_POLICY_NONE &&
         model->policy_id != PE_ABSTRACTION_POLICY_LOSSLESS_SUIT &&
         (identity_count != 0u || payload_size == 0u)) ||
        ((model->policy_id == PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2 ||
          model->policy_id == PE_ABSTRACTION_POLICY_NONE ||
          model->policy_id == PE_ABSTRACTION_POLICY_LOSSLESS_SUIT) &&
         model->texture_filter != PE_TEXTURE_FILTER_NONE))
        goto fail;
    {
        uint64_t distribution_total = 0u;
        for (index = 0u; index < model->bucket_count; ++index)
            distribution_total += model->bucket_distribution[index];
        if (distribution_total != model->training_hand_count)
            goto fail;
    }
    if (model->policy_id == PE_ABSTRACTION_POLICY_NONE ||
        model->policy_id == PE_ABSTRACTION_POLICY_LOSSLESS_SUIT)
    {
        int index_hole_cards;
        if (identity_count == 0u)
            goto fail;
        index_hole_cards = mask_popcount(model->identity_hands[0]);
        if (index_hole_cards != (int)hole_cards ||
            (model->policy_id == PE_ABSTRACTION_POLICY_LOSSLESS_SUIT &&
             (model->deck_type != EVAL_DECK_STANDARD ||
              model->rules != EVAL_RULES_HIGH ||
              (hole_cards != 2u && hole_cards != 4u && hole_cards != 5u && hole_cards != 6u))))
            goto fail;
        for (index = 0u; index < identity_count; ++index)
            if (mask_popcount(model->identity_hands[index]) != index_hole_cards ||
                (model->identity_hands[index] & model->board) != 0u ||
                (model->policy_id == PE_ABSTRACTION_POLICY_LOSSLESS_SUIT &&
                 canonicalize_suit_hand(model->board, model->identity_hands[index]) !=
                     model->identity_hands[index]))
                goto fail;
    }
    else if (model->deck_type != EVAL_DECK_STANDARD ||
             model->rules != EVAL_RULES_HIGH ||
             (model->policy_id == PE_ABSTRACTION_POLICY_STRENGTH_TEXTURE &&
              hole_cards != 2u && hole_cards != 4u) ||
             (model->policy_id == PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2 &&
              hole_cards != 2u && hole_cards != 4u))
        goto fail;
    if (payload_size != 0u)
    {
        strength_stream = tmpfile();
        if (strength_stream == NULL)
            goto fail;
        {
            uint64_t remaining = payload_size;
            while (remaining != 0u)
            {
                size_t chunk = remaining < sizeof(buffer)
                    ? (size_t)remaining : sizeof(buffer);
                if (fread(buffer, 1u, chunk, stream) != chunk ||
                    fwrite(buffer, 1u, chunk, strength_stream) != chunk)
                    goto fail;
                measured_hash = fnv1a_bytes(measured_hash, buffer, chunk);
                remaining -= (uint64_t)chunk;
            }
        }
        if (fflush(strength_stream) != 0 ||
            fseek(strength_stream, 0L, SEEK_SET) != 0)
            goto fail;
        model->strength = pe_strength_table_load_stream(strength_stream);
        if (fclose(strength_stream) != 0)
        {
            strength_stream = NULL;
            goto fail;
        }
        strength_stream = NULL;
        if (model->strength == NULL ||
            pe_strength_table_board(model->strength) != model->board ||
            pe_strength_table_count(model->strength) != (int)model->bucket_count)
            goto fail;
        if (pe_strength_table_get_options(model->strength,
                                          &model->strength_options) != 0 ||
            model->strength_options.seed != model->seed ||
            model->strength_options.hole_cards != model->hole_cards)
            goto fail;
        for (index = 0u; index < model->bucket_count; ++index)
        {
            int bucket_size = pe_strength_table_bucket_size(model->strength,
                                                            (int)index);
            if (bucket_size < 0 || model->bucket_distribution[index] !=
                                   (uint32_t)bucket_size)
                goto fail;
        }
    }
    if (measured_hash != payload_hash)
        goto fail;
    if (model->fingerprint != model_fingerprint(model))
        goto fail;
    {
        long payload_end = ftell(stream);
        long file_end;
        if (payload_end < 0 || fseek(stream, 0L, SEEK_END) != 0)
            goto fail;
        file_end = ftell(stream);
        if (file_end < 0 || file_end != payload_end ||
            fseek(stream, payload_end, SEEK_SET) != 0)
            goto fail;
    }
    fclose(stream);
    return model;

fail:
    if (strength_stream != NULL)
        fclose(strength_stream);
    if (stream != NULL)
        fclose(stream);
    if (model != NULL)
    {
        pe_strength_table_free(model->strength);
        free(model->identity_hands);
        free(model->bucket_distribution);
        free(model);
    }
    errno = EINVAL;
    return NULL;
}

static int abstraction_load(pe_abstraction_model_t **out, const char *path)
{
    pe_abstraction_model_t *model;
    if (out == NULL || path == NULL)
        return -1;
    *out = NULL;
    model = load_versioned(path);
    if (model == NULL)
    {
        /* Accept pre-v1 .pe_sbk files as legacy strength-only models. */
        model = (pe_abstraction_model_t *)calloc(1u, sizeof(*model));
        if (model == NULL)
            return -1;
        model->strength = pe_strength_table_load(path);
        if (model->strength == NULL)
        {
            free(model);
            return -1;
        }
        if (pe_strength_table_get_options(model->strength,
                                          &model->strength_options) != 0)
        {
            pe_strength_table_free(model->strength);
            free(model);
            return -1;
        }
        model->seed = model->strength_options.seed;
        model->hole_cards = model->strength_options.hole_cards;
        model->policy_id = PE_ABSTRACTION_POLICY_STRENGTH_TEXTURE;
        model->texture_filter = PE_TEXTURE_FILTER_NONE;
        model->board = pe_strength_table_board(model->strength);
        model->bucket_count = (uint32_t)pe_strength_table_count(model->strength);
        model->bucket_distribution = (uint32_t *)calloc(
            model->bucket_count, sizeof(uint32_t));
        if (model->bucket_distribution == NULL)
        {
            pe_strength_table_free(model->strength);
            free(model);
            return -1;
        }
        {
            uint32_t bucket;
            for (bucket = 0u; bucket < model->bucket_count; ++bucket)
            {
                int bucket_size = pe_strength_table_bucket_size(model->strength,
                                                                (int)bucket);
                if (bucket_size < 0)
                {
                    pe_strength_table_free(model->strength);
                    free(model->bucket_distribution);
                    free(model);
                    return -1;
                }
                model->bucket_distribution[bucket] = (uint32_t)bucket_size;
                model->training_hand_count += (uint32_t)bucket_size;
            }
        }
        model->provenance_available = 0;
    }
    *out = model;
    return 0;
}

static void abstraction_destroy(pe_abstraction_model_t *model)
{
    if (model == NULL)
        return;
    pe_strength_table_free(model->strength);
    free(model->identity_hands);
    free(model->bucket_distribution);
    free(model);
}

int pe_abstraction_model_info(const pe_abstraction_model_t *model,
                              pe_abstraction_model_info_t *out_info)
{
    const pe_abstraction_policy_descriptor_t *descriptor;
    if (model == NULL || out_info == NULL)
        return -1;
    descriptor = pe_abstraction_policy_descriptor(model->policy_id);
    if (descriptor == NULL)
        return -1;
    memset(out_info, 0, sizeof(*out_info));
    out_info->schema_version = PE_ABSTRACTION_SCHEMA_VERSION;
    out_info->policy_id = model->policy_id;
    out_info->deck_type = model->deck_type;
    out_info->rules = model->rules;
    out_info->training_board = model->board;
    out_info->training_hand_count = model->training_hand_count;
    out_info->bucket_count = model->bucket_count;
    out_info->street_mask = model->street_mask;
    out_info->texture_filter = (uint32_t)model->texture_filter;
    out_info->fingerprint_fnv1a64 = model->fingerprint;
    out_info->seed = model->seed;
    out_info->hole_cards = (uint32_t)model->hole_cards;
    out_info->preprocessing_nanoseconds = model->preprocessing_nanoseconds;
    out_info->preprocessing_timing_available =
        model->preprocessing_timing_available;
    out_info->resident_model_bytes = sizeof(*model) +
        (uint64_t)model->identity_hand_capacity * sizeof(mask_t) +
        (uint64_t)model->bucket_count * sizeof(uint32_t);
    out_info->serialized_model_bytes = model->provenance_available
        ? PE_ABSTRACTION_FILE_HEADER_BYTES +
              (uint64_t)model->identity_hand_count * sizeof(uint64_t) +
              (uint64_t)model->bucket_count * sizeof(uint32_t)
        : 0u;
    if (model->strength != NULL)
    {
        pe_strength_table_metrics_t metrics;
        pe_strength_cluster_opts_t options;
        if (pe_strength_table_get_metrics(model->strength, &metrics) != 0)
            return -1;
        if (pe_strength_table_get_options(model->strength, &options) != 0)
            return -1;
        out_info->resident_model_bytes += metrics.resident_bytes;
        out_info->serialized_model_bytes += 44u +
            (uint64_t)options.n_buckets * 36u;
        out_info->cache_bytes = metrics.cache_bytes;
        out_info->cache_entries = metrics.cache_entries;
        out_info->cache_capacity = metrics.cache_capacity;
        if (!model->provenance_available)
            out_info->serialized_model_bytes = 44u +
                (uint64_t)options.n_buckets * 36u;
    }
    out_info->lossy = descriptor->lossy;
    out_info->provenance_available = model->provenance_available;
    out_info->strength_options = model->strength_options;
    return 0;
}

int pe_abstraction_bucket_distribution(const pe_abstraction_model_t *model,
                                       uint32_t *counts,
                                       size_t capacity,
                                       size_t *out_required)
{
    size_t index;
    if (model == NULL || out_required == NULL || model->bucket_distribution == NULL)
        return -1;
    *out_required = model->bucket_count;
    if (counts == NULL)
        return capacity == 0u ? 0 : -1;
    if (capacity < model->bucket_count)
        return -1;
    for (index = 0u; index < model->bucket_count; ++index)
        counts[index] = model->bucket_distribution[index];
    return 0;
}

static int abstraction_bucket_of(const pe_abstraction_model_t *model,
                                 const EvalContext *ctx,
                                 mask_t hole,
                                 mask_t board,
                                 int street)
{
    size_t low = 0u;
    size_t high;
    const EvalConfig *config;
    if (model == NULL || ctx == NULL ||
        (model->provenance_available && board != model->board))
        return -1;
    config = eval_context_get_config(ctx);
    if (config == NULL ||
        (model->provenance_available &&
         (config->deck_type != model->deck_type || config->rules != model->rules)) ||
        (model->hole_cards > 0 && mask_popcount(hole) != model->hole_cards) ||
        !abstraction_cards_valid(ctx, hole, board) ||
        !street_matches_board(street, board) ||
        (model->provenance_available &&
         postflop_street_mask(board) != (int)model->street_mask))
        return -1;
    if (model->policy_id == PE_ABSTRACTION_POLICY_NONE ||
        model->policy_id == PE_ABSTRACTION_POLICY_LOSSLESS_SUIT)
    {
        if (model->policy_id == PE_ABSTRACTION_POLICY_LOSSLESS_SUIT)
            hole = canonicalize_suit_hand(board, hole);
        high = model->identity_hand_count;
        while (low < high)
        {
            size_t middle = low + (high - low) / 2u;
            if (model->identity_hands[middle] == hole)
                return (int)middle;
            if (model->identity_hands[middle] < hole)
                low = middle + 1u;
            else
                high = middle;
        }
        return -1;
    }
    if (model->strength == NULL)
        return -1;
    return pe_strength_table_assign_cached(model->strength, ctx, hole, board);
}

int pe_abstraction_lift_hands(const pe_abstraction_model_t *source,
                              const pe_abstraction_model_t *target,
                              const EvalContext *ctx,
                              const mask_t *hands,
                              size_t hand_count,
                              int source_street,
                              int target_street,
                              uint32_t *out_source_buckets,
                              size_t out_source_capacity,
                              uint32_t *out_target_buckets,
                              size_t out_target_capacity)
{
    uint32_t *source_buckets = NULL;
    uint32_t *target_buckets = NULL;
    uintptr_t source_begin;
    uintptr_t target_begin;
    size_t output_bytes;
    size_t index;
    const EvalConfig *eval_config;
    int cross_rules;
    int status = -1;

    if (source == NULL || target == NULL || ctx == NULL || hands == NULL ||
        hand_count == 0u || hand_count > SIZE_MAX / sizeof(uint32_t) ||
        out_source_buckets == NULL || out_target_buckets == NULL ||
        out_source_capacity < hand_count || out_target_capacity < hand_count ||
        !source->provenance_available || !target->provenance_available ||
        source->deck_type != target->deck_type ||
        source->hole_cards != target->hole_cards ||
        source->street_mask == target->street_mask ||
        (source->board & target->board) != source->board ||
        mask_popcount(target->board) <= mask_popcount(source->board) ||
        !street_matches_board(source_street, source->board) ||
        !street_matches_board(target_street, target->board))
        return -1;
    eval_config = eval_context_get_config(ctx);
    cross_rules = source->rules != target->rules;
    if (eval_config == NULL || eval_config->deck_type != source->deck_type ||
        (cross_rules && (source->policy_id != PE_ABSTRACTION_POLICY_NONE ||
                         target->policy_id != PE_ABSTRACTION_POLICY_NONE)))
        return -1;

    output_bytes = hand_count * sizeof(uint32_t);
    source_begin = (uintptr_t)out_source_buckets;
    target_begin = (uintptr_t)out_target_buckets;
    if (source_begin > UINTPTR_MAX - output_bytes ||
        target_begin > UINTPTR_MAX - output_bytes ||
        (source_begin < target_begin + output_bytes &&
         target_begin < source_begin + output_bytes))
        return -1;

    source_buckets = (uint32_t *)malloc(output_bytes);
    target_buckets = (uint32_t *)malloc(output_bytes);
    if (source_buckets == NULL || target_buckets == NULL)
        goto done;
    for (index = 0u; index < hand_count; ++index)
    {
        int source_bucket;
        int target_bucket;
        if (cross_rules)
        {
            if (mask_popcount(hands[index]) != source->hole_cards ||
                !abstraction_cards_valid(ctx, hands[index], source->board) ||
                !abstraction_cards_valid(ctx, hands[index], target->board))
                goto done;
            source_bucket = identity_bucket_index(source, hands[index]);
            target_bucket = identity_bucket_index(target, hands[index]);
        }
        else
        {
            source_bucket = abstraction_bucket_of(source, ctx, hands[index],
                                                  source->board, source_street);
            target_bucket = abstraction_bucket_of(target, ctx, hands[index],
                                                  target->board, target_street);
        }
        if (source_bucket < 0 || target_bucket < 0)
            goto done;
        source_buckets[index] = (uint32_t)source_bucket;
        target_buckets[index] = (uint32_t)target_bucket;
    }
    for (index = 0u; index < hand_count; ++index)
    {
        out_source_buckets[index] = source_buckets[index];
        out_target_buckets[index] = target_buckets[index];
    }
    status = 0;

done:
    free(source_buckets);
    free(target_buckets);
    return status;
}

static int crosswalk_compare(const void *left, const void *right)
{
    const pe_abstraction_crosswalk_entry_t *a = left, *b = right;
    if (a->source_bucket != b->source_bucket)
        return a->source_bucket < b->source_bucket ? -1 : 1;
    if (a->target_bucket != b->target_bucket)
        return a->target_bucket < b->target_bucket ? -1 : 1;
    return a->weight < b->weight ? -1 : a->weight > b->weight;
}

int pe_abstraction_crosswalk(const pe_abstraction_model_t *source,
                            const pe_abstraction_model_t *target,
                            const EvalContext *ctx, const mask_t *hands,
                            const double *weights, size_t hand_count,
                            int source_street, int target_street,
                            pe_abstraction_crosswalk_entry_t *out,
                            size_t capacity, size_t *out_required)
{
    pe_abstraction_crosswalk_entry_t *rows = NULL;
    uint32_t *source_ids = NULL, *target_ids = NULL;
    size_t i, n = 0;
    int status = -1;
    if (!weights || !out_required || !hand_count || hand_count > UINT32_MAX ||
        hand_count > SIZE_MAX / sizeof(*rows) || (!out && capacity != 0u))
        return -1;
    rows = malloc(hand_count * sizeof(*rows));
    source_ids = malloc(hand_count * sizeof(*source_ids));
    target_ids = malloc(hand_count * sizeof(*target_ids));
    if (!rows || !source_ids || !target_ids ||
        pe_abstraction_lift_hands(source, target, ctx, hands, hand_count,
            source_street, target_street, source_ids, hand_count, target_ids, hand_count))
        goto done;
    for (i = 0; i < hand_count; ++i)
    {
        if (!isfinite(weights[i]) || weights[i] < 0.)
            goto done;
        rows[i].source_bucket = source_ids[i];
        rows[i].target_bucket = target_ids[i];
        rows[i].hand_count = 1u;
        rows[i].weight = weights[i];
    }
    /* Sort weights too, so input permutations use the same summation order. */
    qsort(rows, hand_count, sizeof(*rows), crosswalk_compare);
    for (i = 0; i < hand_count; ++i)
    {
        if (n && rows[n-1].source_bucket == rows[i].source_bucket &&
            rows[n-1].target_bucket == rows[i].target_bucket)
        {
            double sum = rows[n-1].weight + rows[i].weight;
            if (!isfinite(sum))
                goto done;
            rows[n-1].weight = sum;
            ++rows[n-1].hand_count;
        }
        else
            rows[n++] = rows[i];
    }
    if (out && capacity < n)
        goto done;
    if (out)
        for (i = 0u; i < n; ++i)
            out[i] = rows[i];
    *out_required = n;
    status = 0;
done:
    free(rows);
    free(source_ids);
    free(target_ids);
    return status;
}

static int abstraction_output_ranges_overlap(const void *left,
                                            size_t left_size,
                                            const void *right,
                                            size_t right_size)
{
    uintptr_t left_begin = (uintptr_t)left;
    uintptr_t right_begin = (uintptr_t)right;
    if (left_begin > UINTPTR_MAX - left_size ||
        right_begin > UINTPTR_MAX - right_size)
        return 1;
    return left_begin < right_begin + right_size &&
           right_begin < left_begin + left_size;
}

static int abstraction_size_multiply(size_t left, size_t right,
                                     size_t *out_product)
{
    if (out_product == NULL || (left != 0u && right > SIZE_MAX / left))
        return -1;
    *out_product = left * right;
    return 0;
}

int pe_abstraction_lift_strategy_checked(
    const pe_abstraction_model_t *source, const pe_abstraction_model_t *target,
    const EvalContext *ctx, const mask_t *hands, const double *hand_weights,
    size_t hand_count, int source_street, int target_street,
    const double *source_strategy, const uint8_t *source_row_present,
    const uint64_t *source_action_ids, const uint64_t *target_action_ids,
    size_t action_count, double *out_target_strategy,
    size_t out_target_strategy_capacity, double *out_target_weight,
    size_t out_target_weight_capacity, uint32_t *out_target_hand_count,
    size_t out_target_hand_count_capacity)
{
    const EvalConfig *config;
    if (!source || !target || !ctx || !source_action_ids || !target_action_ids ||
        !action_count || action_count > SIZE_MAX / sizeof(uint64_t) ||
        source->deck_type != target->deck_type ||
        source->rules != target->rules || !source->provenance_available ||
        !target->provenance_available)
        return -1;
    config = eval_context_get_config(ctx);
    if (!config || config->deck_type != source->deck_type || config->rules != source->rules)
        return -1;
    for (size_t i = 0u; i < action_count; ++i)
    {
        if (source_action_ids[i] != target_action_ids[i]) return -1;
        for (size_t j = 0u; j < i; ++j)
            if (source_action_ids[i] == source_action_ids[j]) return -1;
    }
    return pe_abstraction_lift_strategy(source, target, ctx, hands, hand_weights,
        hand_count, source_street, target_street, source_strategy, source_row_present,
        action_count, out_target_strategy, out_target_strategy_capacity,
        out_target_weight, out_target_weight_capacity, out_target_hand_count,
        out_target_hand_count_capacity);
}

int pe_abstraction_lift_strategy(const pe_abstraction_model_t *source,
                                 const pe_abstraction_model_t *target,
                                 const EvalContext *ctx,
                                 const mask_t *hands,
                                 const double *hand_weights,
                                 size_t hand_count,
                                 int source_street,
                                 int target_street,
                                 const double *source_strategy,
                                 const uint8_t *source_row_present,
                                 size_t action_count,
                                 double *out_target_strategy,
                                 size_t out_target_strategy_capacity,
                                 double *out_target_weight,
                                 size_t out_target_weight_capacity,
                                 uint32_t *out_target_hand_count,
                                 size_t out_target_hand_count_capacity)
{
    pe_abstraction_model_info_t source_info;
    pe_abstraction_model_info_t target_info;
    uint32_t *source_buckets = NULL;
    uint32_t *target_buckets = NULL;
    uint32_t *target_hand_count = NULL;
    double *target_weight = NULL;
    double *target_strategy = NULL;
    uint8_t *row_validated = NULL;
    size_t source_cells;
    size_t target_cells;
    size_t target_strategy_bytes;
    size_t target_weight_bytes;
    size_t target_count_bytes;
    size_t hand_bytes;
    size_t index;
    int status = -1;

    if (source == NULL || target == NULL || ctx == NULL || hands == NULL ||
        hand_weights == NULL || source_strategy == NULL ||
        out_target_strategy == NULL || out_target_weight == NULL ||
        out_target_hand_count == NULL || hand_count == 0u ||
        hand_count > UINT32_MAX || action_count == 0u ||
        pe_abstraction_model_info(source, &source_info) != 0 ||
        pe_abstraction_model_info(target, &target_info) != 0 ||
        source_info.bucket_count == 0u || target_info.bucket_count == 0u)
        return -1;

    if (abstraction_size_multiply((size_t)source_info.bucket_count,
                                  action_count, &source_cells) != 0 ||
        abstraction_size_multiply((size_t)target_info.bucket_count,
                                  action_count, &target_cells) != 0 ||
        abstraction_size_multiply(target_cells, sizeof(double),
                                  &target_strategy_bytes) != 0 ||
        abstraction_size_multiply((size_t)target_info.bucket_count,
                                  sizeof(double), &target_weight_bytes) != 0 ||
        abstraction_size_multiply((size_t)target_info.bucket_count,
                                  sizeof(uint32_t), &target_count_bytes) != 0 ||
        abstraction_size_multiply(hand_count, sizeof(uint32_t), &hand_bytes) != 0 ||
        out_target_strategy_capacity < target_cells ||
        out_target_weight_capacity < target_info.bucket_count ||
        out_target_hand_count_capacity < target_info.bucket_count ||
        abstraction_output_ranges_overlap(
            out_target_strategy, target_strategy_bytes,
            out_target_weight, target_weight_bytes) ||
        abstraction_output_ranges_overlap(
            out_target_strategy, target_strategy_bytes,
            out_target_hand_count, target_count_bytes) ||
        abstraction_output_ranges_overlap(
            out_target_weight, target_weight_bytes,
            out_target_hand_count, target_count_bytes))
        return -1;

    source_buckets = (uint32_t *)malloc(hand_bytes);
    target_buckets = (uint32_t *)malloc(hand_bytes);
    target_hand_count = (uint32_t *)calloc(target_info.bucket_count,
                                            sizeof(uint32_t));
    target_weight = (double *)calloc(target_info.bucket_count, sizeof(double));
    target_strategy = (double *)calloc(target_cells, sizeof(double));
    row_validated = (uint8_t *)calloc(source_info.bucket_count, sizeof(uint8_t));
    if (source_buckets == NULL || target_buckets == NULL ||
        target_hand_count == NULL || target_weight == NULL ||
        target_strategy == NULL || row_validated == NULL)
        goto done;
    if (pe_abstraction_lift_hands(source, target, ctx, hands, hand_count,
                                  source_street, target_street, source_buckets,
                                  hand_count, target_buckets, hand_count) != 0)
        goto done;

    for (index = 0u; index < hand_count; ++index)
    {
        uint32_t source_bucket = source_buckets[index];
        uint32_t target_bucket = target_buckets[index];
        double weight = hand_weights[index];
        size_t action;
        if (!isfinite(weight) || weight < 0.0 ||
            source_bucket >= source_info.bucket_count ||
            target_bucket >= target_info.bucket_count ||
            target_hand_count[target_bucket] == UINT32_MAX)
            goto done;
        ++target_hand_count[target_bucket];
        if (weight <= 0.0)
            continue;
        if (source_row_present != NULL &&
            source_row_present[source_bucket] == 0u)
            goto done;
        if (!row_validated[source_bucket])
        {
            double probability_sum = 0.0;
            size_t row_offset = (size_t)source_bucket * action_count;
            for (action = 0u; action < action_count; ++action)
            {
                double probability = source_strategy[row_offset + action];
                if (!isfinite(probability) || probability < 0.0)
                    goto done;
                probability_sum += probability;
                if (!isfinite(probability_sum))
                    goto done;
            }
            if (fabs(probability_sum - 1.0) > 1e-9)
                goto done;
            row_validated[source_bucket] = 1u;
        }
        /* Accumulate a weighted mean. Multiplying a tiny reach by a
           probability first can underflow even when the final mean is
           perfectly representable. */
        double previous_weight = target_weight[target_bucket];
        double combined_weight = previous_weight + weight;
        if (!isfinite(combined_weight)) goto done;
        for (action = 0u; action < action_count; ++action)
        {
            size_t target_offset = (size_t)target_bucket * action_count;
            size_t source_offset = (size_t)source_bucket * action_count;
            double old = target_strategy[target_offset + action];
            double incoming = source_strategy[source_offset + action];
            /* Anchor the mean on the heavier side. Equal subnormal
               probabilities then survive even when half-products underflow. */
            double mean = previous_weight >= weight
                ? old + (incoming - old) * (weight / combined_weight)
                : incoming + (old - incoming) * (previous_weight / combined_weight);
            if (!isfinite(mean))
                goto done;
            target_strategy[target_offset + action] = mean;
        }
        target_weight[target_bucket] = combined_weight;
    }

    for (index = 0u; index < target_cells; ++index)
        out_target_strategy[index] = target_strategy[index];
    for (index = 0u; index < target_info.bucket_count; ++index)
    {
        out_target_weight[index] = target_weight[index];
        out_target_hand_count[index] = target_hand_count[index];
    }
    status = 0;

done:
    free(source_buckets);
    free(target_buckets);
    free(target_hand_count);
    free(target_weight);
    free(target_strategy);
    free(row_validated);
    return status;
}

static uint64_t abstraction_texture_of(const pe_abstraction_model_t *model,
                                       mask_t board,
                                       int street)
{
    if (model == NULL || model->policy_id == PE_ABSTRACTION_POLICY_NONE ||
        model->policy_id == PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2 ||
        model->policy_id == PE_ABSTRACTION_POLICY_LOSSLESS_SUIT ||
        !street_matches_board(street, board))
        return 0u;
    return pe_board_texture_id(board, model->texture_filter);
}

const pe_abstraction_ops_t *pe_abstraction_ops(void)
{
    static const pe_abstraction_ops_t ops = {
        "strength_texture",
        abstraction_train,
        abstraction_save,
        abstraction_load,
        abstraction_destroy,
        abstraction_bucket_of,
        abstraction_texture_of
    };
    return &ops;
}

int pe_abstraction_model_matches(const pe_abstraction_model_t *model,
    const EvalContext *ctx, mask_t board, uint32_t hole_cards,
    const pe_abstraction_policy_plan_t *plan, const uint64_t *fingerprint)
{
    const EvalConfig *config;
    pe_abstraction_policy_plan_t actual;
    pe_abstraction_policy_id_t id;
    if (!model || !ctx || !plan || !hole_cards || hole_cards > 6u || !model->provenance_available ||
        pe_abstraction_resolve_plan(plan, &id) ||
        pe_abstraction_model_plan(model, &actual)) return -1;
    config = eval_context_get_config(ctx);
    if (!config || model->deck_type != config->deck_type || model->rules != config->rules ||
        model->board != board || model->hole_cards != (int)hole_cards ||
        model->street_mask != (uint32_t)postflop_street_mask(board) ||
        actual.cards != plan->cards || actual.board != plan->board ||
        actual.actions != plan->actions || actual.texture_filter != plan->texture_filter ||
        (fingerprint && model->fingerprint != *fingerprint)) return -1;
    return 0;
}

int pe_abstraction_model_matches_hands(const pe_abstraction_model_t *model,
    const EvalContext *ctx, const mask_t *hands, size_t hand_count)
{
    const EvalConfig *config;
    uint32_t *counts;
    int result = -1;
    if (!model || !ctx || !hands || !model->provenance_available ||
        (model->policy_id != PE_ABSTRACTION_POLICY_NONE &&
         model->policy_id != PE_ABSTRACTION_POLICY_LOSSLESS_SUIT) ||
        hand_count != model->training_hand_count || !model->bucket_count ||
        !model->bucket_distribution) return -1;
    config = eval_context_get_config(ctx);
    if (!config || config->deck_type != model->deck_type || config->rules != model->rules)
        return -1;
    counts = (uint32_t *)calloc(model->bucket_count, sizeof(*counts));
    if (!counts) return -1;
    for (size_t i = 0u; i < hand_count; ++i)
    {
        int bucket;
        if (mask_popcount(hands[i]) != model->hole_cards ||
            !abstraction_cards_valid(ctx, hands[i], model->board)) goto done;
        bucket = identity_bucket_index(model, hands[i]);
        if (bucket < 0 || counts[bucket] == UINT32_MAX) goto done;
        ++counts[bucket];
    }
    if (memcmp(counts, model->bucket_distribution,
               (size_t)model->bucket_count * sizeof(*counts)) == 0) result = 0;
done:
    free(counts);
    return result;
}

int pe_abstraction_load_checked(pe_abstraction_model_t **out, const char *path,
    const EvalContext *ctx, mask_t board, uint32_t hole_cards,
    const pe_abstraction_policy_plan_t *plan, const uint64_t *fingerprint)
{
    pe_abstraction_model_t *model = NULL;
    if (!out || *out || !path || abstraction_load(&model, path)) return -1;
    if (pe_abstraction_model_matches(model, ctx, board, hole_cards, plan, fingerprint))
    {
        abstraction_destroy(model);
        return -1;
    }
    *out = model;
    return 0;
}

int pe_abstraction_model_matches_options(const pe_abstraction_model_t *model,
    const EvalContext *ctx, mask_t board, uint32_t hole_cards,
    const pe_abstraction_policy_plan_t *plan,
    const pe_strength_cluster_opts_t *strength, const uint64_t *fingerprint)
{
    pe_strength_cluster_opts_t expected = {0};
    const pe_strength_cluster_opts_t *actual;
    if (pe_abstraction_model_matches(model, ctx, board, hole_cards, plan, fingerprint))
        return -1;
    if (!model->strength) return strength == NULL ? 0 : -1;
    if (strength) expected = *strength;
    if (expected.n_buckets < 0 || expected.hole_cards < 0 || expected.max_iterations < 0)
        return -1;
    normalize_strength_options(&expected);
    if (expected.n_buckets > PE_SBK_MAX_BUCKETS) expected.n_buckets = PE_SBK_MAX_BUCKETS;
    if (expected.opp_samples > PE_SBK_MAX_OPP_SAMPLES)
        expected.opp_samples = PE_SBK_MAX_OPP_SAMPLES;
    if ((uint32_t)expected.n_buckets > model->training_hand_count)
        expected.n_buckets = (int)model->training_hand_count;
    actual = &model->strength_options;
    return expected.n_buckets == actual->n_buckets &&
           expected.hole_cards == actual->hole_cards &&
           expected.max_samples == actual->max_samples &&
           expected.opp_samples == actual->opp_samples &&
           expected.seed == actual->seed &&
           expected.max_iterations == actual->max_iterations ? 0 : -1;
}

int pe_abstraction_load_options_checked(pe_abstraction_model_t **out, const char *path,
    const EvalContext *ctx, mask_t board, uint32_t hole_cards,
    const pe_abstraction_policy_plan_t *plan,
    const pe_strength_cluster_opts_t *strength, const uint64_t *fingerprint)
{
    pe_abstraction_model_t *model = NULL;
    if (!out || *out || pe_abstraction_load_checked(&model, path, ctx, board,
                                                     hole_cards, plan, fingerprint))
        return -1;
    if (pe_abstraction_model_matches_options(model, ctx, board, hole_cards, plan,
                                              strength, fingerprint))
    {
        abstraction_destroy(model);
        return -1;
    }
    *out = model;
    return 0;
}
