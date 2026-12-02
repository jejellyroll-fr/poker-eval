/* Consumer-neutral strategy context identity and compatibility rules. */

#include <poker_eval/solver/pe_strategy_analysis.h>

#include <string.h>

static int valid_sha256_reference(const char *text)
{
    static const char prefix[] = "sha256:";
    if (text == NULL || strnlen(text, PE_STRATEGY_CONTEXT_HASH_BYTES) != 71u ||
        memcmp(text, prefix, sizeof(prefix) - 1u) != 0)
        return 0;
    for (size_t i = sizeof(prefix) - 1u; i < sizeof(prefix) - 1u + 64u; ++i)
    {
        char ch = text[i];
        if (!((ch >= '0' && ch <= '9') ||
              (ch >= 'a' && ch <= 'f') ||
              (ch >= 'A' && ch <= 'F')))
            return 0;
    }
    return text[sizeof(prefix) - 1u + 64u] == '\0';
}

int pe_strategy_context_v1_is_complete(const pe_strategy_context_v1_t *context)
{
    uint64_t board;
    uint32_t observed_board_cards = 0u;
    if (context == NULL || context->version != PE_STRATEGY_CONTEXT_VERSION_1 ||
        context->game_id == 0u || context->deck_card_count == 0u ||
        context->seat_count < 2u || context->seat_count > 8u ||
        context->acting_seat >= context->seat_count ||
        context->board_card_count > 7u ||
        context->legal_action_count == 0u ||
        context->legal_action_count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS)
        return 0;
    board = context->board_mask;
    while (board != 0u)
    {
        observed_board_cards += (uint32_t)(board & 1u);
        board >>= 1u;
    }
    if (observed_board_cards != context->board_card_count)
        return 0;
    return valid_sha256_reference(context->decision_context_hash) &&
           valid_sha256_reference(context->canonical_game_hash) &&
           valid_sha256_reference(context->game_tree_hash) &&
           valid_sha256_reference(context->frozen_policy_hash) &&
           valid_sha256_reference(context->ordered_history_hash) &&
           valid_sha256_reference(context->seat_state_hash) &&
           valid_sha256_reference(context->pot_commitments_stacks_hash) &&
           valid_sha256_reference(context->rules_hash) &&
           valid_sha256_reference(context->payoff_hash) &&
           valid_sha256_reference(context->rake_hash) &&
           valid_sha256_reference(context->antes_hash) &&
           valid_sha256_reference(context->legal_actions_hash) &&
           valid_sha256_reference(context->range_provenance_hash) &&
           valid_sha256_reference(context->chance_provenance_hash);
}

static int contexts_equal(const pe_strategy_context_v1_t *left,
                          const pe_strategy_context_v1_t *right)
{
    return left->game_id == right->game_id &&
           left->variant_id == right->variant_id &&
           left->deck_card_count == right->deck_card_count &&
           left->street_id == right->street_id &&
           left->acting_seat == right->acting_seat &&
           left->seat_count == right->seat_count &&
           left->board_card_count == right->board_card_count &&
           left->board_mask == right->board_mask &&
           left->legal_action_count == right->legal_action_count &&
           strcmp(left->decision_context_hash,
                  right->decision_context_hash) == 0 &&
           strcmp(left->canonical_game_hash, right->canonical_game_hash) == 0 &&
           strcmp(left->game_tree_hash, right->game_tree_hash) == 0 &&
           strcmp(left->frozen_policy_hash, right->frozen_policy_hash) == 0 &&
           strcmp(left->ordered_history_hash, right->ordered_history_hash) == 0 &&
           strcmp(left->seat_state_hash, right->seat_state_hash) == 0 &&
           strcmp(left->pot_commitments_stacks_hash,
                  right->pot_commitments_stacks_hash) == 0 &&
           strcmp(left->rules_hash, right->rules_hash) == 0 &&
           strcmp(left->payoff_hash, right->payoff_hash) == 0 &&
           strcmp(left->rake_hash, right->rake_hash) == 0 &&
           strcmp(left->antes_hash, right->antes_hash) == 0 &&
           strcmp(left->legal_actions_hash, right->legal_actions_hash) == 0 &&
           strcmp(left->range_provenance_hash,
                  right->range_provenance_hash) == 0 &&
           strcmp(left->chance_provenance_hash,
                  right->chance_provenance_hash) == 0;
}

pe_strategy_context_compatibility_t pe_strategy_context_v1_compare(
    const pe_strategy_context_v1_t *left,
    const pe_strategy_context_v1_t *right,
    const char *validated_mapping_hash)
{
    if (!pe_strategy_context_v1_is_complete(left) ||
        !pe_strategy_context_v1_is_complete(right))
        return PE_STRATEGY_CONTEXT_UNKNOWN;
    if (contexts_equal(left, right))
        return PE_STRATEGY_CONTEXT_EXACT_MATCH;
    if (valid_sha256_reference(validated_mapping_hash))
        return PE_STRATEGY_CONTEXT_VALIDATED_MAPPING;
    return PE_STRATEGY_CONTEXT_INCOMPATIBLE;
}

static int text_equals(const char *text, size_t text_size,
                       const char *expected, size_t expected_size)
{
    if (text_size != expected_size)
        return 0;
    for (size_t i = 0u; i < text_size; ++i)
        if (text[i] != expected[i])
            return 0;
    return 1;
}

static int valid_sized_action(const char *descriptor, size_t descriptor_size,
                              const char *prefix, size_t prefix_size)
{
    const char *cursor;
    const char *unit;
    if (descriptor_size <= prefix_size)
        return 0;
    for (size_t i = 0u; i < prefix_size; ++i)
        if (descriptor[i] != prefix[i])
            return 0;
    cursor = descriptor + prefix_size;
    const char *end = descriptor + descriptor_size;
    {
        size_t digits = 0u;
        int decimal_point = 0;
        int nonzero = 0;
        while (cursor < end &&
               ((*cursor >= '0' && *cursor <= '9') || *cursor == '.'))
        {
            if (*cursor == '.')
            {
                if (decimal_point)
                    return 0;
                decimal_point = 1;
            }
            else
            {
                ++digits;
                if (*cursor != '0')
                    nonzero = 1;
            }
            ++cursor;
        }
        if (digits == 0u || !nonzero)
            return 0;
    }
    unit = cursor;
    size_t unit_size = (size_t)(end - unit);
    return text_equals(unit, unit_size, "chips", sizeof("chips") - 1u) ||
           text_equals(unit, unit_size, "chip", sizeof("chip") - 1u) ||
           text_equals(unit, unit_size, "bb", sizeof("bb") - 1u) ||
           text_equals(unit, unit_size, "pot", sizeof("pot") - 1u) ||
           text_equals(unit, unit_size, "%pot", sizeof("%pot") - 1u);
}

static int valid_all_in_action(const char *descriptor, size_t descriptor_size,
                               const char *prefix, size_t prefix_size)
{
    char copy[PE_STRATEGY_ACTION_DESCRIPTOR_BYTES];
    size_t colon = descriptor_size;
    for (size_t i = 0u; i < descriptor_size; ++i)
        if (descriptor[i] == ':')
            colon = i;
    if (colon == descriptor_size || descriptor_size >= sizeof(copy) ||
        (!text_equals(descriptor + colon + 1u,
                      descriptor_size - colon - 1u,
                      "reopens", sizeof("reopens") - 1u) &&
         !text_equals(descriptor + colon + 1u,
                      descriptor_size - colon - 1u,
                      "no_reopen", sizeof("no_reopen") - 1u)))
        return 0;
    for (size_t i = 0u; i < colon; ++i)
        copy[i] = descriptor[i];
    copy[colon] = '\0';
    return valid_sized_action(copy, colon, prefix, prefix_size);
}

static int valid_action_descriptor(const char *descriptor, size_t size)
{
    return text_equals(descriptor, size, "fold", sizeof("fold") - 1u) ||
           text_equals(descriptor, size, "check", sizeof("check") - 1u) ||
           text_equals(descriptor, size, "call", sizeof("call") - 1u) ||
           text_equals(descriptor, size, "all_in_call",
                       sizeof("all_in_call") - 1u) ||
           valid_sized_action(descriptor, size, "bet:", sizeof("bet:") - 1u) ||
           valid_sized_action(descriptor, size, "raise_to:",
                              sizeof("raise_to:") - 1u) ||
           valid_sized_action(descriptor, size, "raise_by:",
                              sizeof("raise_by:") - 1u) ||
           valid_all_in_action(descriptor, size, "all_in_bet:",
                               sizeof("all_in_bet:") - 1u) ||
           valid_all_in_action(descriptor, size, "all_in_raise_to:",
                               sizeof("all_in_raise_to:") - 1u) ||
           valid_all_in_action(descriptor, size, "all_in_raise_by:",
                               sizeof("all_in_raise_by:") - 1u);
}

pe_strategy_action_status_t pe_strategy_action_vocabulary_canonicalize(
    const char *const *source_descriptors,
    size_t count,
    pe_strategy_action_vocabulary_t *out)
{
    uint16_t order[PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
    if (source_descriptors == NULL || out == NULL || count == 0u ||
        count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS)
        return PE_STRATEGY_ACTION_ERR_INVALID;
    memset(out, 0, sizeof(*out));
    for (size_t i = 0u; i < count; ++i)
    {
        size_t length;
        if (source_descriptors[i] == NULL)
            return PE_STRATEGY_ACTION_ERR_INVALID;
        length = strnlen(source_descriptors[i],
                         PE_STRATEGY_ACTION_DESCRIPTOR_BYTES);
        if (length == 0u || length >= PE_STRATEGY_ACTION_DESCRIPTOR_BYTES ||
            !valid_action_descriptor(source_descriptors[i], length))
            return PE_STRATEGY_ACTION_ERR_INVALID;
        for (size_t j = 0u; j < i; ++j)
            if (strcmp(source_descriptors[j], source_descriptors[i]) == 0)
                return PE_STRATEGY_ACTION_ERR_INVALID;
        order[i] = (uint16_t)i;
    }
    for (size_t i = 1u; i < count; ++i)
    {
        uint16_t value = order[i];
        size_t j = i;
        while (j > 0u && strcmp(source_descriptors[order[j - 1u]],
                                source_descriptors[value]) > 0)
        {
            order[j] = order[j - 1u];
            --j;
        }
        order[j] = value;
    }
    out->count = (uint32_t)count;
    for (size_t canonical = 0u; canonical < count; ++canonical)
    {
        uint16_t source = order[canonical];
        size_t length = strnlen(source_descriptors[source],
                                PE_STRATEGY_ACTION_DESCRIPTOR_BYTES);
        for (size_t i = 0u; i <= length; ++i)
            out->descriptors[canonical][i] = source_descriptors[source][i];
        out->source_to_canonical[source] = (uint16_t)canonical;
    }
    return PE_STRATEGY_ACTION_OK;
}
