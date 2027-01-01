/* Consumer-neutral strategy context identity and compatibility rules. */

#include <poker_eval/solver/pe_strategy_analysis.h>

#include <math.h>
#include <string.h>

pe_strategy_analysis_status_v1_t pe_strategy_analysis_eligibility_v1(
    const pe_strategy_analysis_eligibility_input_v1_t *input,
    pe_strategy_analysis_eligibility_v1_t *out_eligibility)
{
    uint32_t capabilities = 0u;
    uint32_t reasons = PE_STRATEGY_REFUSAL_NONE;
    int context_complete;
    int display_ok;
    int weighted_ok;

    if (!out_eligibility)
        return PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE;
    memset(out_eligibility, 0, sizeof(*out_eligibility));
    if (!input || input->version != PE_STRATEGY_ANALYSIS_ELIGIBILITY_VERSION_1 ||
        (input->hand_mapping != PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK &&
         input->hand_mapping != PE_STRATEGY_HAND_MAPPING_ABSTRACTION_KEY) ||
        input->weight_kind < PE_STRATEGY_WEIGHT_RANGE_PRIOR ||
        input->weight_kind > PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED ||
        input->ev_kind < PE_STRATEGY_EV_UNKNOWN ||
        input->ev_kind > PE_STRATEGY_EV_BEST_RESPONSE ||
        input->actions_canonical > 1u ||
        input->context_artifacts_verified > 1u ||
        input->action_mapping_supported > 1u ||
        input->monker_source > 1u ||
        input->ev_units_present > 1u ||
        input->ev_provenance_verified > 1u ||
        input->full_tree_transitions_verified > 1u ||
        input->rows_expected == 0u ||
        input->rows_read > input->rows_expected ||
        input->rows_positive_reach > input->rows_read ||
        input->rows_with_conditional_ev > input->rows_read ||
        input->rows_with_ev_uncertainty > input->rows_with_conditional_ev)
        return PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE;

    context_complete = pe_strategy_context_v1_is_complete(input->context);
    if (!context_complete)
        reasons |= PE_STRATEGY_REFUSAL_INCOMPLETE_CONTEXT;
    if (!input->actions_canonical)
        reasons |= PE_STRATEGY_REFUSAL_ACTIONS_NOT_CANONICAL;
    if (!input->action_mapping_supported)
        reasons |= PE_STRATEGY_REFUSAL_UNSUPPORTED_ACTION_MAPPING;
    if (input->rows_read != input->rows_expected)
        reasons |= PE_STRATEGY_REFUSAL_INCOMPLETE_ROWS;
    display_ok = context_complete && input->actions_canonical &&
                 input->action_mapping_supported &&
                 input->rows_read == input->rows_expected;
    if (display_ok)
        capabilities |= PE_STRATEGY_CAPABILITY_DISPLAY;

    if (input->weight_kind == PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED)
        reasons |= PE_STRATEGY_REFUSAL_UNVERIFIED_WEIGHTS;
    if (input->rows_positive_reach == 0u)
        reasons |= PE_STRATEGY_REFUSAL_NO_POSITIVE_REACH;
    weighted_ok = display_ok &&
                  input->weight_kind !=
                      PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED &&
                  input->rows_positive_reach > 0u;
    if (weighted_ok)
        capabilities |= PE_STRATEGY_CAPABILITY_WEIGHTED_AGGREGATION;

    if (input->hand_mapping != PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK)
        reasons |= PE_STRATEGY_REFUSAL_ABSTRACTION_ONLY;
    if (!input->context_artifacts_verified)
        reasons |= PE_STRATEGY_REFUSAL_CONTEXT_ARTIFACTS_UNVERIFIED;
    if (input->ev_kind != PE_STRATEGY_EV_CONDITIONAL_ACTION ||
        input->rows_with_conditional_ev == 0u)
        reasons |= PE_STRATEGY_REFUSAL_CONDITIONAL_EV_UNAVAILABLE;
    else if (input->rows_with_conditional_ev != input->rows_read)
        reasons |= PE_STRATEGY_REFUSAL_PARTIAL_CONDITIONAL_EV;
    if (input->ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION &&
        input->rows_with_conditional_ev > 0u &&
        input->rows_with_ev_uncertainty !=
            input->rows_with_conditional_ev)
        reasons |= PE_STRATEGY_REFUSAL_EV_UNCERTAINTY_INCOMPLETE;
    if (!input->ev_units_present || !input->ev_provenance_verified)
        reasons |= PE_STRATEGY_REFUSAL_EV_UNITS_OR_PROVENANCE_UNVERIFIED;
    if (input->monker_source && input->monker_decoder_version != 2u)
        reasons |= PE_STRATEGY_REFUSAL_MONKER_PROVENANCE_UNVERIFIED;
    if (!input->full_tree_transitions_verified)
        reasons |= PE_STRATEGY_REFUSAL_FULL_TREE_TRANSITIONS_UNVERIFIED;

    if (weighted_ok &&
        input->hand_mapping == PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK &&
        input->context_artifacts_verified &&
        input->ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION &&
        input->ev_units_present && input->ev_provenance_verified &&
        input->rows_with_conditional_ev == input->rows_read &&
        input->rows_with_ev_uncertainty == input->rows_read &&
        (!input->monker_source || input->monker_decoder_version == 2u))
        capabilities |= PE_STRATEGY_CAPABILITY_ECONOMIC_GRADING;

    if (display_ok &&
        input->hand_mapping == PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK &&
        input->context_artifacts_verified &&
        input->full_tree_transitions_verified &&
        (!input->monker_source || input->monker_decoder_version == 2u))
        capabilities |= PE_STRATEGY_CAPABILITY_FULL_TREE_NAVIGATION;

    out_eligibility->capabilities = capabilities;
    out_eligibility->refusal_reasons = reasons;
    return PE_STRATEGY_ANALYSIS_OK;
}

const char *pe_strategy_analysis_capability_name_v1(uint32_t capability)
{
    switch (capability)
    {
    case PE_STRATEGY_CAPABILITY_DISPLAY: return "display";
    case PE_STRATEGY_CAPABILITY_WEIGHTED_AGGREGATION:
        return "weighted_aggregation";
    case PE_STRATEGY_CAPABILITY_ECONOMIC_GRADING: return "economic_grading";
    case PE_STRATEGY_CAPABILITY_FULL_TREE_NAVIGATION:
        return "full_tree_navigation";
    default: return NULL;
    }
}

const char *pe_strategy_analysis_refusal_reason_name_v1(uint32_t reason)
{
    switch (reason)
    {
    case PE_STRATEGY_REFUSAL_INCOMPLETE_CONTEXT:
        return "incomplete_context";
    case PE_STRATEGY_REFUSAL_CONTEXT_ARTIFACTS_UNVERIFIED:
        return "context_artifacts_unverified";
    case PE_STRATEGY_REFUSAL_INCOMPLETE_ROWS: return "incomplete_rows";
    case PE_STRATEGY_REFUSAL_ACTIONS_NOT_CANONICAL:
        return "actions_not_canonical";
    case PE_STRATEGY_REFUSAL_UNSUPPORTED_ACTION_MAPPING:
        return "unsupported_action_mapping";
    case PE_STRATEGY_REFUSAL_ABSTRACTION_ONLY: return "abstraction_only";
    case PE_STRATEGY_REFUSAL_UNVERIFIED_WEIGHTS:
        return "unverified_weights";
    case PE_STRATEGY_REFUSAL_NO_POSITIVE_REACH:
        return "no_positive_reach";
    case PE_STRATEGY_REFUSAL_CONDITIONAL_EV_UNAVAILABLE:
        return "conditional_ev_unavailable";
    case PE_STRATEGY_REFUSAL_PARTIAL_CONDITIONAL_EV:
        return "partial_conditional_ev";
    case PE_STRATEGY_REFUSAL_EV_UNCERTAINTY_INCOMPLETE:
        return "ev_uncertainty_incomplete";
    case PE_STRATEGY_REFUSAL_MONKER_PROVENANCE_UNVERIFIED:
        return "monker_provenance_unverified";
    case PE_STRATEGY_REFUSAL_EV_UNITS_OR_PROVENANCE_UNVERIFIED:
        return "ev_units_or_provenance_unverified";
    case PE_STRATEGY_REFUSAL_FULL_TREE_TRANSITIONS_UNVERIFIED:
        return "full_tree_transitions_unverified";
    default: return NULL;
    }
}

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
        context->deck_card_count > 64u ||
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
    if (context->deck_card_count < 64u &&
        (context->board_mask >> context->deck_card_count) != 0u)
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

static int append_text(char *destination, size_t capacity, size_t *used,
                       const char *text, size_t length)
{
    if (!destination || !used || !text || *used >= capacity ||
        length >= capacity - *used)
        return 0;
    for (size_t i = 0u; i < length; ++i)
        destination[*used + i] = text[i];
    *used += length;
    destination[*used] = '\0';
    return 1;
}

/* Render a positive decimal without insignificant leading/trailing zeroes. */
static int normalize_decimal(const char *number, size_t length, int percent,
                             char *out, size_t capacity)
{
    char digits[PE_STRATEGY_ACTION_DESCRIPTOR_BYTES];
    char integer[PE_STRATEGY_ACTION_DESCRIPTOR_BYTES];
    char fraction[PE_STRATEGY_ACTION_DESCRIPTOR_BYTES];
    size_t digit_count = 0u;
    size_t integer_digits = 0u;
    size_t integer_length;
    size_t fraction_length;
    size_t first_nonzero = 0u;
    int saw_decimal = 0;
    int nonzero = 0;
    int decimal_point;
    size_t out_used = 0u;

    if (!number || !out || capacity == 0u || length == 0u ||
        length >= sizeof(digits))
        return 0;
    for (size_t i = 0u; i < length; ++i)
    {
        if (number[i] == '.')
        {
            if (saw_decimal)
                return 0;
            saw_decimal = 1;
            integer_digits = digit_count;
        }
        else if (number[i] >= '0' && number[i] <= '9')
        {
            digits[digit_count++] = number[i];
            nonzero |= number[i] != '0';
            if (!saw_decimal)
                integer_digits = digit_count;
        }
        else
            return 0;
    }
    if (digit_count == 0u || !nonzero)
        return 0;

    decimal_point = (int)integer_digits - (percent ? 2 : 0);
    if (decimal_point <= 0)
    {
        integer[0] = '0';
        integer_length = 1u;
        size_t zeroes = (size_t)(-decimal_point);
        if (zeroes + digit_count >= sizeof(fraction))
            return 0;
        memset(fraction, '0', zeroes);
        for (size_t i = 0u; i < digit_count; ++i)
            fraction[zeroes + i] = digits[i];
        fraction_length = zeroes + digit_count;
    }
    else if ((size_t)decimal_point >= digit_count)
    {
        integer_length = digit_count +
                         ((size_t)decimal_point - digit_count);
        if (integer_length >= sizeof(integer))
            return 0;
        for (size_t i = 0u; i < digit_count; ++i)
            integer[i] = digits[i];
        memset(integer + digit_count, '0',
               integer_length - digit_count);
        fraction_length = 0u;
    }
    else
    {
        integer_length = (size_t)decimal_point;
        for (size_t i = 0u; i < integer_length; ++i)
            integer[i] = digits[i];
        fraction_length = digit_count - integer_length;
        for (size_t i = 0u; i < fraction_length; ++i)
            fraction[i] = digits[integer_length + i];
    }

    while (first_nonzero + 1u < integer_length &&
           integer[first_nonzero] == '0')
        ++first_nonzero;
    if (first_nonzero > 0u)
    {
        memmove(integer, integer + first_nonzero,
                integer_length - first_nonzero);
        integer_length -= first_nonzero;
    }
    while (fraction_length > 0u && fraction[fraction_length - 1u] == '0')
        --fraction_length;

    if (!append_text(out, capacity, &out_used, integer, integer_length))
        return 0;
    if (fraction_length > 0u &&
        (!append_text(out, capacity, &out_used, ".", 1u) ||
         !append_text(out, capacity, &out_used, fraction, fraction_length)))
        return 0;
    return 1;
}

/* Canonicalize amount spelling without conflating different amount bases. */
static int canonicalize_action_descriptor(
    const char *descriptor, size_t length,
    char out[PE_STRATEGY_ACTION_DESCRIPTOR_BYTES])
{
    static const char *const prefixes[] = {
        "all_in_raise_to:", "all_in_raise_by:", "all_in_bet:",
        "raise_to:", "raise_by:", "bet:"
    };
    static const size_t prefix_lengths[] = {
        sizeof("all_in_raise_to:") - 1u,
        sizeof("all_in_raise_by:") - 1u,
        sizeof("all_in_bet:") - 1u,
        sizeof("raise_to:") - 1u,
        sizeof("raise_by:") - 1u,
        sizeof("bet:") - 1u
    };
    size_t base_length = length;
    size_t suffix_start = length;
    const char *suffix = "";
    size_t suffix_length = 0u;
    const char *prefix = NULL;
    size_t prefix_length = 0u;
    const char *unit = NULL;
    size_t unit_length = 0u;
    const char *number;
    size_t number_length;
    char normalized[PE_STRATEGY_ACTION_DESCRIPTOR_BYTES];
    size_t normalized_length;
    size_t used = 0u;
    int percent = 0;

    if (strcmp(descriptor, "fold") == 0 || strcmp(descriptor, "check") == 0 ||
        strcmp(descriptor, "call") == 0 ||
        strcmp(descriptor, "all_in_call") == 0)
    {
        if (length >= PE_STRATEGY_ACTION_DESCRIPTOR_BYTES)
            return 0;
        for (size_t i = 0u; i < length; ++i)
            out[i] = descriptor[i];
        out[length] = '\0';
        return 1;
    }
    if (strncmp(descriptor, "all_in_", sizeof("all_in_") - 1u) == 0)
    {
        for (size_t i = 0u; i < length; ++i)
            if (descriptor[i] == ':')
                suffix_start = i;
        if (suffix_start == length)
            return 0;
        suffix = descriptor + suffix_start;
        suffix_length = length - suffix_start;
        if (strcmp(suffix, ":reopens") != 0 &&
            strcmp(suffix, ":no_reopen") != 0)
            return 0;
        base_length = suffix_start;
    }
    for (size_t i = 0u; i < sizeof(prefixes) / sizeof(prefixes[0]); ++i)
    {
        if (base_length >= prefix_lengths[i] &&
            memcmp(descriptor, prefixes[i], prefix_lengths[i]) == 0)
        {
            prefix = prefixes[i];
            prefix_length = prefix_lengths[i];
            break;
        }
    }
    if (!prefix ||
        ((strncmp(prefix, "all_in_", sizeof("all_in_") - 1u) == 0) !=
         (suffix_length != 0u)))
        return 0;

    number = descriptor + prefix_length;
    number_length = base_length - prefix_length;
    if (number_length >= sizeof(normalized))
        return 0;
    for (size_t i = 0u; i < number_length; ++i)
    {
        if (!((number[i] >= '0' && number[i] <= '9') || number[i] == '.'))
        {
            unit = number + i;
            unit_length = number_length - i;
            number_length = i;
            break;
        }
    }
    if (!unit)
        return 0;
    if (unit_length == sizeof("chip") - 1u &&
        memcmp(unit, "chip", unit_length) == 0)
        unit = "chips", unit_length = sizeof("chips") - 1u;
    else if (unit_length == sizeof("%pot") - 1u &&
             memcmp(unit, "%pot", unit_length) == 0)
        unit = "pot", unit_length = sizeof("pot") - 1u, percent = 1;
    else if (!((unit_length == sizeof("chips") - 1u &&
                memcmp(unit, "chips", unit_length) == 0) ||
               (unit_length == sizeof("bb") - 1u &&
                memcmp(unit, "bb", unit_length) == 0) ||
               (unit_length == sizeof("pot") - 1u &&
                memcmp(unit, "pot", unit_length) == 0)))
        return 0;

    if (!normalize_decimal(number, number_length, percent, normalized,
                           sizeof(normalized)))
        return 0;
    normalized_length = strnlen(normalized, sizeof(normalized));
    if (normalized_length >= sizeof(normalized))
        return 0;
    out[0] = '\0';
    if (!append_text(out, PE_STRATEGY_ACTION_DESCRIPTOR_BYTES, &used,
                     prefix, prefix_length) ||
        !append_text(out, PE_STRATEGY_ACTION_DESCRIPTOR_BYTES, &used,
                     normalized, normalized_length) ||
        !append_text(out, PE_STRATEGY_ACTION_DESCRIPTOR_BYTES, &used,
                     unit, unit_length) ||
        !append_text(out, PE_STRATEGY_ACTION_DESCRIPTOR_BYTES, &used,
                     suffix, suffix_length))
        return 0;
    return 1;
}

pe_strategy_action_status_t pe_strategy_action_vocabulary_canonicalize(
    const char *const *source_descriptors,
    size_t count,
    pe_strategy_action_vocabulary_t *out)
{
    uint16_t order[PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
    char normalized[PE_STRATEGY_ANALYSIS_MAX_ACTIONS]
                  [PE_STRATEGY_ACTION_DESCRIPTOR_BYTES];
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
        if (!canonicalize_action_descriptor(source_descriptors[i], length,
                                            normalized[i]))
            return PE_STRATEGY_ACTION_ERR_INVALID;
        for (size_t j = 0u; j < i; ++j)
            if (strcmp(normalized[j], normalized[i]) == 0)
                return PE_STRATEGY_ACTION_ERR_INVALID;
        order[i] = (uint16_t)i;
    }
    for (size_t i = 1u; i < count; ++i)
    {
        uint16_t value = order[i];
        size_t j = i;
        while (j > 0u && strcmp(normalized[order[j - 1u]],
                                normalized[value]) > 0)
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
        size_t length = strnlen(normalized[source],
                                sizeof(normalized[source]));
        if (length >= sizeof(normalized[source]))
            return PE_STRATEGY_ACTION_ERR_INVALID;
        for (size_t i = 0u; i <= length; ++i)
            out->descriptors[canonical][i] = normalized[source][i];
        out->source_to_canonical[source] = (uint16_t)canonical;
    }
    return PE_STRATEGY_ACTION_OK;
}

static uint32_t count_bits(uint64_t value)
{
    uint32_t count = 0u;
    while (value != 0u)
    {
        count += (uint32_t)(value & 1u);
        value >>= 1u;
    }
    return count;
}

static int actions_are_canonical(
    const pe_strategy_action_vocabulary_t *actions)
{
    const char *source[PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
    pe_strategy_action_vocabulary_t canonical;
    if (!actions || actions->count == 0u ||
        actions->count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS)
        return 0;
    for (size_t i = 0u; i < actions->count; ++i)
    {
        if (strnlen(actions->descriptors[i],
                    PE_STRATEGY_ACTION_DESCRIPTOR_BYTES) >=
            PE_STRATEGY_ACTION_DESCRIPTOR_BYTES)
            return 0;
        source[i] = actions->descriptors[i];
    }
    if (pe_strategy_action_vocabulary_canonicalize(source, actions->count,
                                                    &canonical) !=
        PE_STRATEGY_ACTION_OK)
        return 0;
    for (size_t i = 0u; i < actions->count; ++i)
        if (canonical.source_to_canonical[i] != i ||
            strcmp(canonical.descriptors[i], actions->descriptors[i]) != 0)
            return 0;
    return 1;
}

static int valid_analysis_row(
    const pe_strategy_analysis_source_v1_t *source,
    const pe_strategy_analysis_row_v1_t *row,
    uint64_t expected_ordinal)
{
    const size_t action_count = source->actions->count;
    double probability_sum = 0.0;
    if (row->ordinal != expected_ordinal ||
        !row->action_probabilities || !isfinite(row->reach_weight) ||
        row->reach_weight < 0.0 ||
        (row->conditional_action_ev &&
         source->ev_kind != PE_STRATEGY_EV_CONDITIONAL_ACTION) ||
        (row->action_ev_standard_error &&
         (!row->conditional_action_ev ||
          !valid_sha256_reference(source->uncertainty_provenance_hash))))
        return 0;
    if (source->hand_mapping == PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK)
    {
        if (row->hand_id == 0u ||
            (row->hand_id & source->context->board_mask) != 0u ||
            count_bits(row->hand_id) != source->hand_card_count ||
            (source->context->deck_card_count < 64u &&
             (row->hand_id >> source->context->deck_card_count) != 0u))
            return 0;
    }
    for (size_t action = 0u; action < action_count; ++action)
    {
        double probability = row->action_probabilities[action];
        if (!isfinite(probability) || probability < 0.0 || probability > 1.0)
            return 0;
        probability_sum += probability;
        if (row->conditional_action_ev &&
            !isfinite(row->conditional_action_ev[action]))
            return 0;
        if (row->action_ev_standard_error &&
            (!isfinite(row->action_ev_standard_error[action]) ||
             row->action_ev_standard_error[action] < 0.0))
            return 0;
    }
    return isfinite(probability_sum) && fabs(probability_sum - 1.0) <= 1e-6;
}

pe_strategy_analysis_status_v1_t pe_strategy_analysis_stream_v1(
    const pe_strategy_analysis_source_v1_t *source,
    pe_strategy_analysis_consume_batch_v1_fn consume,
    void *consumer_user_data,
    pe_strategy_analysis_coverage_v1_t *out_coverage)
{
    pe_strategy_analysis_row_v1_t rows[PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS];
    pe_strategy_analysis_coverage_v1_t coverage;
    if (!out_coverage)
        return PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE;
    memset(&coverage, 0, sizeof(coverage));
    *out_coverage = coverage;
    if (!source || !consume || source->version != PE_STRATEGY_ANALYSIS_VERSION_1 ||
        !source->context || !source->actions || !source->read_batch ||
        !pe_strategy_context_v1_is_complete(source->context) ||
        !actions_are_canonical(source->actions) ||
        source->actions->count != source->context->legal_action_count ||
        source->row_count > PE_STRATEGY_ANALYSIS_MAX_ROWS ||
        source->batch_rows == 0u ||
        source->batch_rows > PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS ||
        !valid_sha256_reference(source->hand_mapping_hash) ||
        !valid_sha256_reference(source->weight_provenance_hash) ||
        source->weight_kind < PE_STRATEGY_WEIGHT_RANGE_PRIOR ||
        source->weight_kind > PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED ||
        source->ev_kind < PE_STRATEGY_EV_UNKNOWN ||
        source->ev_kind > PE_STRATEGY_EV_BEST_RESPONSE ||
        (source->ev_kind != PE_STRATEGY_EV_UNKNOWN &&
         !valid_sha256_reference(source->ev_provenance_hash)))
        return source && source->row_count > PE_STRATEGY_ANALYSIS_MAX_ROWS
            ? PE_STRATEGY_ANALYSIS_ERR_BUDGET
            : PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE;
    if ((source->hand_mapping == PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK &&
         (source->hand_card_count == 0u || source->hand_card_count > 7u)) ||
        (source->hand_mapping == PE_STRATEGY_HAND_MAPPING_ABSTRACTION_KEY &&
         source->hand_card_count != 0u) ||
        (source->hand_mapping != PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK &&
         source->hand_mapping != PE_STRATEGY_HAND_MAPPING_ABSTRACTION_KEY) ||
        (source->context->deck_card_count < 64u &&
         (source->context->board_mask >> source->context->deck_card_count) != 0u))
        return PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE;

    coverage.rows_expected = source->row_count;
    for (uint64_t offset = 0u; offset < source->row_count;)
    {
        uint64_t remaining = source->row_count - offset;
        size_t capacity = remaining < source->batch_rows
            ? (size_t)remaining : source->batch_rows;
        size_t count = 0u;
        memset(rows, 0, capacity * sizeof(rows[0]));
        if (source->read_batch(source->user_data, offset, rows, capacity,
                               &count) != 0)
        {
            *out_coverage = coverage;
            return PE_STRATEGY_ANALYSIS_ERR_READ;
        }
        if (count != capacity)
        {
            *out_coverage = coverage;
            return PE_STRATEGY_ANALYSIS_ERR_READ;
        }
        for (size_t i = 0u; i < count; ++i)
        {
            const pe_strategy_analysis_row_v1_t *row = &rows[i];
            if (!valid_analysis_row(source, row, offset + i))
            {
                *out_coverage = coverage;
                return PE_STRATEGY_ANALYSIS_ERR_INVALID_ROW;
            }
            ++coverage.rows_read;
            if (row->reach_weight > 0.0)
                ++coverage.rows_positive_reach;
            else
                ++coverage.rows_zero_reach;
            coverage.reach_weight_sum += row->reach_weight;
            if (row->conditional_action_ev)
            {
                ++coverage.rows_with_conditional_ev;
                coverage.conditional_ev_values += source->actions->count;
                coverage.conditional_ev_weight_sum += row->reach_weight;
                if (row->action_ev_standard_error)
                    ++coverage.rows_with_ev_uncertainty;
            }
            if (!isfinite(coverage.reach_weight_sum) ||
                !isfinite(coverage.conditional_ev_weight_sum))
            {
                *out_coverage = coverage;
                return PE_STRATEGY_ANALYSIS_ERR_INVALID_ROW;
            }
        }
        if (consume(consumer_user_data, source->context, source->actions,
                    source->hand_mapping, source->weight_kind, source->ev_kind,
                    rows, count) != 0)
        {
            *out_coverage = coverage;
            return PE_STRATEGY_ANALYSIS_ERR_CONSUMER;
        }
        offset += count;
    }
    *out_coverage = coverage;
    return PE_STRATEGY_ANALYSIS_OK;
}

static int add_finite(double *total, double value)
{
    double next = *total + value;
    if (!isfinite(next))
        return -1;
    *total = next;
    return 0;
}

pe_strategy_analysis_status_v1_t pe_strategy_analysis_summary_init_v1(
    pe_strategy_analysis_accumulator_v1_t *accumulator,
    uint32_t action_count,
    uint64_t rows_expected)
{
    if (!accumulator || action_count == 0u ||
        action_count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS ||
        rows_expected > PE_STRATEGY_ANALYSIS_MAX_ROWS)
        return rows_expected > PE_STRATEGY_ANALYSIS_MAX_ROWS
            ? PE_STRATEGY_ANALYSIS_ERR_BUDGET
            : PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE;
    memset(accumulator, 0, sizeof(*accumulator));
    accumulator->summary.action_count = action_count;
    accumulator->summary.coverage.rows_expected = rows_expected;
    return PE_STRATEGY_ANALYSIS_OK;
}

int pe_strategy_analysis_summary_consume_batch_v1(
    void *user_data, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions,
    pe_strategy_hand_mapping_v1_t hand_mapping,
    pe_strategy_weight_kind_v1_t weight_kind,
    pe_strategy_ev_kind_v1_t ev_kind,
    const pe_strategy_analysis_row_v1_t *rows, size_t row_count)
{
    pe_strategy_analysis_accumulator_v1_t *accumulator =
        (pe_strategy_analysis_accumulator_v1_t *)user_data;
    pe_strategy_analysis_accumulator_v1_t next;
    if (!accumulator || !context || !actions || !rows || row_count == 0u ||
        row_count > PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS ||
        !pe_strategy_context_v1_is_complete(context) ||
        !actions_are_canonical(actions) ||
        actions->count != accumulator->summary.action_count ||
        actions->count != context->legal_action_count ||
        (hand_mapping != PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK &&
         hand_mapping != PE_STRATEGY_HAND_MAPPING_ABSTRACTION_KEY) ||
        weight_kind < PE_STRATEGY_WEIGHT_RANGE_PRIOR ||
        weight_kind > PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED ||
        ev_kind < PE_STRATEGY_EV_UNKNOWN ||
        ev_kind > PE_STRATEGY_EV_BEST_RESPONSE ||
        accumulator->summary.coverage.rows_read >
            accumulator->summary.coverage.rows_expected ||
        row_count > accumulator->summary.coverage.rows_expected -
                        accumulator->summary.coverage.rows_read)
        return -1;

    /* Commit all changes atomically so a malformed batch cannot partially
     * mutate a caller-owned accumulator. */
    next = *accumulator;
    if (!next.metadata_bound)
    {
        size_t hash_length = 0u;

        next.metadata_bound = 1u;
        next.hand_mapping = hand_mapping;
        next.weight_kind = weight_kind;
        next.ev_kind = ev_kind;
        while (hash_length < sizeof(context->decision_context_hash) &&
               context->decision_context_hash[hash_length] != '\0')
            ++hash_length;
        if (hash_length == sizeof(context->decision_context_hash) ||
            hash_length >= sizeof(next.decision_context_hash))
            return -1;
        for (size_t i = 0u; i <= hash_length; ++i)
            next.decision_context_hash[i] =
                context->decision_context_hash[i];
    }
    else if (strcmp(next.decision_context_hash,
                    context->decision_context_hash) != 0 ||
             next.hand_mapping != hand_mapping ||
             next.weight_kind != weight_kind || next.ev_kind != ev_kind)
        return -1;
    for (size_t row_index = 0u; row_index < row_count; ++row_index)
    {
        const pe_strategy_analysis_row_v1_t *row = &rows[row_index];
        double policy_ev = 0.0;
        double probability_sum = 0.0;
        double best_action_ev = -INFINITY;
        if (row->ordinal != next.summary.coverage.rows_read ||
            !isfinite(row->reach_weight) || row->reach_weight < 0.0 ||
            !row->action_probabilities ||
            (row->action_ev_standard_error && !row->conditional_action_ev) ||
            (row->conditional_action_ev &&
             ev_kind != PE_STRATEGY_EV_CONDITIONAL_ACTION))
            return -1;
        for (size_t action = 0u;
             action < next.summary.action_count; ++action)
        {
            double probability = row->action_probabilities[action];
            if (!isfinite(probability) || probability < 0.0 || probability > 1.0)
                return -1;
            probability_sum += row->action_probabilities[action];
            if (row->conditional_action_ev &&
                (!isfinite(row->conditional_action_ev[action]) ||
                 (row->action_ev_standard_error &&
                  (!isfinite(row->action_ev_standard_error[action]) ||
                   row->action_ev_standard_error[action] < 0.0))))
                return -1;
        }
        if (!isfinite(probability_sum) || fabs(probability_sum - 1.0) > 1e-6)
            return -1;
        for (size_t action = 0u;
             action < next.summary.action_count; ++action)
        {
            double probability = row->action_probabilities[action];
            double probability_mass = row->reach_weight * probability;
            if (!isfinite(probability_mass) ||
                add_finite(
                    &next.summary.action_probability_reach_mass[action],
                           probability_mass) != 0)
                return -1;
            if (row->conditional_action_ev)
            {
                double ev = row->conditional_action_ev[action];
                double weighted_ev = row->reach_weight * ev;
                double strategy_ev = (probability / probability_sum) * ev;
                if (!isfinite(weighted_ev) || !isfinite(strategy_ev) ||
                    add_finite(&next.summary.action_ev_reach_weight[action],
                               row->reach_weight) != 0 ||
                    add_finite(
                        &next.summary.action_ev_reach_weighted_sum[action],
                        weighted_ev) != 0 ||
                    add_finite(&policy_ev, strategy_ev) != 0)
                    return -1;
                if (ev > best_action_ev)
                    best_action_ev = ev;
            }
        }
        if (row->conditional_action_ev)
        {
            double weighted_policy_ev = row->reach_weight * policy_ev;
            double weighted_best_ev = row->reach_weight * best_action_ev;
            double weighted_regret = row->reach_weight *
                                     (best_action_ev - policy_ev);
            if (!isfinite(weighted_policy_ev) || !isfinite(weighted_best_ev) ||
                !isfinite(weighted_regret) ||
                add_finite(&next.summary.complete_ev_reach_weight,
                           row->reach_weight) != 0 ||
                add_finite(&next.summary.policy_value_reach_weighted_sum,
                           weighted_policy_ev) != 0 ||
                add_finite(
                    &next.summary.best_action_value_reach_weighted_sum,
                           weighted_best_ev) != 0 ||
                add_finite(&next.summary.regret_reach_weighted_sum,
                           weighted_regret) != 0)
                return -1;
        }
        ++next.summary.coverage.rows_read;
        if (row->reach_weight > 0.0)
            ++next.summary.coverage.rows_positive_reach;
        else
            ++next.summary.coverage.rows_zero_reach;
        if (add_finite(&next.summary.coverage.reach_weight_sum,
                       row->reach_weight) != 0)
            return -1;
        if (row->conditional_action_ev)
        {
            ++next.summary.coverage.rows_with_conditional_ev;
            next.summary.coverage.conditional_ev_values +=
                next.summary.action_count;
            if (row->action_ev_standard_error)
                ++next.summary.coverage.rows_with_ev_uncertainty;
            if (add_finite(
                    &next.summary.coverage.conditional_ev_weight_sum,
                           row->reach_weight) != 0)
                return -1;
        }
    }
    *accumulator = next;
    return 0;
}

pe_strategy_analysis_status_v1_t pe_strategy_analysis_summary_finish_v1(
    const pe_strategy_analysis_accumulator_v1_t *accumulator,
    pe_strategy_analysis_summary_v1_t *out_summary)
{
    if (!out_summary)
        return PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE;
    memset(out_summary, 0, sizeof(*out_summary));
    if (!accumulator || accumulator->summary.action_count == 0u ||
        accumulator->summary.action_count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS ||
        accumulator->summary.coverage.rows_read >
            accumulator->summary.coverage.rows_expected)
        return PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE;
    if (accumulator->summary.coverage.rows_read !=
            accumulator->summary.coverage.rows_expected ||
        (accumulator->summary.coverage.rows_expected > 0u &&
         !accumulator->metadata_bound))
        return PE_STRATEGY_ANALYSIS_ERR_READ;
    *out_summary = accumulator->summary;
    return PE_STRATEGY_ANALYSIS_OK;
}

pe_strategy_analysis_status_v1_t pe_strategy_analysis_summarize_v1(
    const pe_strategy_analysis_source_v1_t *source,
    pe_strategy_analysis_summary_v1_t *out_summary)
{
    pe_strategy_analysis_status_v1_t status;
    pe_strategy_analysis_coverage_v1_t coverage;
    pe_strategy_analysis_accumulator_v1_t accumulator;
    if (!out_summary)
        return PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE;
    if (!source || !source->actions ||
        source->actions->count == 0u ||
        source->actions->count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS)
        return PE_STRATEGY_ANALYSIS_ERR_INVALID_SOURCE;
    status = pe_strategy_analysis_summary_init_v1(
        &accumulator, source->actions->count, source->row_count);
    if (status != PE_STRATEGY_ANALYSIS_OK)
        return status;
    status = pe_strategy_analysis_stream_v1(
        source, pe_strategy_analysis_summary_consume_batch_v1,
        &accumulator, &coverage);
    *out_summary = accumulator.summary;
    return status;
}

pe_strategy_decision_score_status_v1_t pe_strategy_decision_score_v1(
    const double *conditional_action_ev,
    const double *action_ev_standard_error,
    size_t action_count,
    size_t selected_action,
    double ev_tolerance,
    double uncertainty_multiplier,
    pe_strategy_decision_score_v1_t *out_score)
{
    size_t best_action = 0u;
    double lower_best_value = 0.0;
    double upper_best_value = 0.0;
    if (!out_score)
        return PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT;
    memset(out_score, 0, sizeof(*out_score));
    if (action_count == 0u ||
        action_count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS ||
        selected_action >= action_count || !isfinite(ev_tolerance) ||
        ev_tolerance < 0.0 || !isfinite(uncertainty_multiplier) ||
        uncertainty_multiplier < 0.0 ||
        (!conditional_action_ev && action_ev_standard_error))
        return PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT;
    out_score->selected_action = (uint32_t)selected_action;
    if (!conditional_action_ev)
    {
        out_score->classification = PE_STRATEGY_DECISION_EV_UNAVAILABLE;
        return PE_STRATEGY_DECISION_SCORE_OK;
    }
    for (size_t action = 0u; action < action_count; ++action)
    {
        if (!isfinite(conditional_action_ev[action]) ||
            (action_ev_standard_error &&
             (!isfinite(action_ev_standard_error[action]) ||
              action_ev_standard_error[action] < 0.0)))
            return PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT;
        if (conditional_action_ev[action] >
            conditional_action_ev[best_action])
            best_action = action;
    }
    out_score->best_action = (uint32_t)best_action;
    out_score->estimated_ev_loss =
        conditional_action_ev[best_action] -
        conditional_action_ev[selected_action];
    if (!isfinite(out_score->estimated_ev_loss))
        return PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT;
    if (!action_ev_standard_error)
    {
        out_score->loss_lower_bound = out_score->estimated_ev_loss;
        out_score->loss_upper_bound = out_score->estimated_ev_loss;
        out_score->classification = PE_STRATEGY_DECISION_UNCERTAIN;
        return PE_STRATEGY_DECISION_SCORE_OK;
    }
    out_score->uncertainty_available = 1u;
    lower_best_value = conditional_action_ev[0] -
        uncertainty_multiplier * action_ev_standard_error[0];
    upper_best_value = conditional_action_ev[0] +
        uncertainty_multiplier * action_ev_standard_error[0];
    for (size_t action = 1u; action < action_count; ++action)
    {
        double lower = conditional_action_ev[action] -
            uncertainty_multiplier * action_ev_standard_error[action];
        double upper = conditional_action_ev[action] +
            uncertainty_multiplier * action_ev_standard_error[action];
        if (lower > lower_best_value)
            lower_best_value = lower;
        if (upper > upper_best_value)
            upper_best_value = upper;
    }
    out_score->loss_lower_bound = fmax(
        0.0, lower_best_value - conditional_action_ev[selected_action] -
                 uncertainty_multiplier *
                     action_ev_standard_error[selected_action]);
    out_score->loss_upper_bound = fmax(
        0.0, upper_best_value - conditional_action_ev[selected_action] +
                 uncertainty_multiplier *
                     action_ev_standard_error[selected_action]);
    out_score->uncertainty = out_score->loss_upper_bound -
                             out_score->loss_lower_bound;
    if (!isfinite(out_score->uncertainty) ||
        !isfinite(out_score->loss_lower_bound) ||
        !isfinite(out_score->loss_upper_bound))
        return PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT;
    if (out_score->loss_upper_bound <= ev_tolerance)
        out_score->classification = PE_STRATEGY_DECISION_WITHIN_TOLERANCE;
    else if (out_score->loss_lower_bound > ev_tolerance)
        out_score->classification = PE_STRATEGY_DECISION_MATERIALLY_WORSE;
    else
        out_score->classification = PE_STRATEGY_DECISION_UNCERTAIN;
    return PE_STRATEGY_DECISION_SCORE_OK;
}

pe_strategy_decision_score_status_v1_t pe_strategy_mixed_decision_score_v1(
    const double *policy_probabilities,
    const double *conditional_action_ev,
    const double *action_ev_standard_error,
    size_t action_count,
    double ev_tolerance,
    double uncertainty_multiplier,
    pe_strategy_mixed_decision_score_v1_t *out_score)
{
    size_t best_action = 0u;
    double probability_sum = 0.0;
    double expected_ev = 0.0;
    double expected_ev_lower = 0.0;
    double expected_ev_upper = 0.0;
    double best_ev_lower = 0.0;
    double best_ev_upper = 0.0;

    if (!out_score)
        return PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT;
    memset(out_score, 0, sizeof(*out_score));
    if (!policy_probabilities || action_count == 0u ||
        action_count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS ||
        !isfinite(ev_tolerance) || ev_tolerance < 0.0 ||
        !isfinite(uncertainty_multiplier) || uncertainty_multiplier < 0.0 ||
        (!conditional_action_ev && action_ev_standard_error))
        return PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT;

    for (size_t action = 0u; action < action_count; ++action)
    {
        double probability = policy_probabilities[action];
        if (!isfinite(probability) || probability < 0.0 || probability > 1.0)
            return PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT;
        probability_sum += probability;
        if (conditional_action_ev &&
            (!isfinite(conditional_action_ev[action]) ||
             (action_ev_standard_error &&
              (!isfinite(action_ev_standard_error[action]) ||
               action_ev_standard_error[action] < 0.0))))
            return PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT;
    }
    if (!isfinite(probability_sum) || fabs(probability_sum - 1.0) > 1e-6)
        return PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT;
    if (!conditional_action_ev)
    {
        out_score->classification = PE_STRATEGY_DECISION_EV_UNAVAILABLE;
        return PE_STRATEGY_DECISION_SCORE_OK;
    }

    for (size_t action = 0u; action < action_count; ++action)
    {
        double ev = conditional_action_ev[action];
        double probability = policy_probabilities[action] / probability_sum;
        if (ev > conditional_action_ev[best_action])
            best_action = action;
        expected_ev += probability * ev;
    }
    if (!isfinite(expected_ev))
        return PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT;
    out_score->best_action = (uint32_t)best_action;
    out_score->expected_policy_ev = expected_ev;
    out_score->estimated_ev_loss = fmax(
        0.0, conditional_action_ev[best_action] - expected_ev);
    if (!isfinite(out_score->estimated_ev_loss))
        return PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT;

    if (!action_ev_standard_error)
    {
        out_score->loss_lower_bound = out_score->estimated_ev_loss;
        out_score->loss_upper_bound = out_score->estimated_ev_loss;
        out_score->classification = PE_STRATEGY_DECISION_UNCERTAIN;
        return PE_STRATEGY_DECISION_SCORE_OK;
    }

    for (size_t action = 0u; action < action_count; ++action)
    {
        double ev = conditional_action_ev[action];
        double margin = uncertainty_multiplier *
                        action_ev_standard_error[action];
        double lower = ev - margin;
        double upper = ev + margin;
        double probability = policy_probabilities[action] / probability_sum;
        if (!isfinite(margin) || !isfinite(lower) || !isfinite(upper))
            return PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT;
        if (action == 0u || lower > best_ev_lower)
            best_ev_lower = lower;
        if (action == 0u || upper > best_ev_upper)
            best_ev_upper = upper;
        expected_ev_lower += probability * lower;
        expected_ev_upper += probability * upper;
    }
    out_score->uncertainty_available = 1u;
    out_score->loss_lower_bound = fmax(
        0.0, best_ev_lower - expected_ev_upper);
    out_score->loss_upper_bound = fmax(
        0.0, best_ev_upper - expected_ev_lower);
    out_score->uncertainty = out_score->loss_upper_bound -
                             out_score->loss_lower_bound;
    if (!isfinite(expected_ev_lower) || !isfinite(expected_ev_upper) ||
        !isfinite(out_score->loss_lower_bound) ||
        !isfinite(out_score->loss_upper_bound) ||
        !isfinite(out_score->uncertainty))
        return PE_STRATEGY_DECISION_SCORE_ERR_INVALID_INPUT;
    if (out_score->loss_upper_bound <= ev_tolerance)
        out_score->classification = PE_STRATEGY_DECISION_WITHIN_TOLERANCE;
    else if (out_score->loss_lower_bound > ev_tolerance)
        out_score->classification = PE_STRATEGY_DECISION_MATERIALLY_WORSE;
    else
        out_score->classification = PE_STRATEGY_DECISION_UNCERTAIN;
    return PE_STRATEGY_DECISION_SCORE_OK;
}
