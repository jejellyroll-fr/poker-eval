#include <poker_eval/solver/pe_strategy_transferability.h>

#include "jsmn.h"

#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define INPUT_LIMIT_BYTES (2u * 1024u * 1024u)

typedef struct json_doc_t {
    char *text;
    jsmntok_t *tokens;
    int count;
} json_doc_t;

static void release_json_doc(json_doc_t *doc)
{
    if (!doc)
        return;
    free(doc->text);
    free(doc->tokens);
    doc->text = NULL;
    doc->tokens = NULL;
    doc->count = 0;
}

static int token_after(const json_doc_t *doc, int index)
{
    int next = index + 1;
    int end = doc->tokens[index].end;
    while (next < doc->count && doc->tokens[next].start < end)
        ++next;
    return next;
}

static int token_string_equals(const json_doc_t *doc, int index,
                               const char *expected)
{
    const jsmntok_t *token;
    size_t length, expected_length = 0u;
    if (index < 0 || index >= doc->count || !expected)
        return 0;
    token = &doc->tokens[index];
    length = (size_t)(token->end - token->start);
    while (expected_length <= length && expected[expected_length] != '\0')
        ++expected_length;
    return token->type == JSMN_STRING &&
           expected_length == length &&
           memcmp(doc->text + token->start, expected, length) == 0;
}

static int object_property(const json_doc_t *doc, int object,
                           const char *name)
{
    int index;
    if (object < 0 || object >= doc->count ||
        doc->tokens[object].type != JSMN_OBJECT)
        return -1;
    index = object + 1;
    while (index < doc->count && doc->tokens[index].start < doc->tokens[object].end)
    {
        int value = index + 1;
        if (value >= doc->count)
            return -1;
        if (token_string_equals(doc, index, name))
            return value;
        index = token_after(doc, value);
    }
    return -1;
}

static int token_copy_string(const json_doc_t *doc, int index,
                             char *out, size_t capacity)
{
    const jsmntok_t *token;
    size_t length;
    if (index < 0 || index >= doc->count || !out || capacity == 0u)
        return 0;
    token = &doc->tokens[index];
    if (token->type != JSMN_STRING || token->start < 0 || token->end < token->start)
        return 0;
    length = (size_t)(token->end - token->start);
    if (length >= capacity || memchr(doc->text + token->start, '\\', length))
        return 0;
    for (size_t i = 0u; i < length; ++i)
        out[i] = doc->text[token->start + (int)i];
    out[length] = '\0';
    return 1;
}

static int token_number(const json_doc_t *doc, int index, double *out)
{
    char buffer[96];
    char *end = NULL;
    double value;
    if (index < 0 || index >= doc->count || !out ||
        doc->tokens[index].type != JSMN_PRIMITIVE)
        return 0;
    size_t length = (size_t)(doc->tokens[index].end - doc->tokens[index].start);
    if (length == 0u || length >= sizeof(buffer))
        return 0;
    for (size_t i = 0u; i < length; ++i)
        buffer[i] = doc->text[doc->tokens[index].start + (int)i];
    buffer[length] = '\0';
    errno = 0;
    value = strtod(buffer, &end);
    if (errno != 0 || !end || *end != '\0' || !isfinite(value))
        return 0;
    *out = value;
    return 1;
}

static int token_uint64(const json_doc_t *doc, int index, uint64_t *out)
{
    char buffer[32];
    char *end = NULL;
    unsigned long long value;
    if (index < 0 || index >= doc->count || !out ||
        doc->tokens[index].type != JSMN_PRIMITIVE)
        return 0;
    size_t length = (size_t)(doc->tokens[index].end - doc->tokens[index].start);
    if (length == 0u || length >= sizeof(buffer))
        return 0;
    for (size_t i = 0u; i < length; ++i)
        buffer[i] = doc->text[doc->tokens[index].start + (int)i];
    buffer[length] = '\0';
    if (buffer[0] == '-')
        return 0;
    errno = 0;
    value = strtoull(buffer, &end, 10);
    if (errno != 0 || !end || *end != '\0')
        return 0;
    *out = (uint64_t)value;
    return 1;
}

static int token_uint32(const json_doc_t *doc, int index, uint32_t *out)
{
    char buffer[32];
    char *end = NULL;
    unsigned long long value;
    size_t length;
    if (index < 0 || index >= doc->count || !out ||
        doc->tokens[index].type != JSMN_PRIMITIVE)
        return 0;
    length = (size_t)(doc->tokens[index].end - doc->tokens[index].start);
    if (length == 0u || length >= sizeof(buffer))
        return 0;
    for (size_t i = 0u; i < length; ++i)
        if (doc->text[doc->tokens[index].start + (int)i] < '0' ||
            doc->text[doc->tokens[index].start + (int)i] > '9')
            return 0;
    for (size_t i = 0u; i < length; ++i)
        buffer[i] = doc->text[doc->tokens[index].start + (int)i];
    buffer[length] = '\0';
    errno = 0;
    value = strtoull(buffer, &end, 10);
    if (errno != 0 || !end || *end != '\0' || value > UINT32_MAX)
        return 0;
    *out = (uint32_t)value;
    return 1;
}

static int token_int16(const json_doc_t *doc, int index, int16_t *out)
{
    char buffer[32];
    char *end = NULL;
    long value;
    size_t length;
    size_t first_digit = 0u;
    if (index < 0 || index >= doc->count || !out ||
        doc->tokens[index].type != JSMN_PRIMITIVE)
        return 0;
    length = (size_t)(doc->tokens[index].end - doc->tokens[index].start);
    if (length == 0u || length >= sizeof(buffer))
        return 0;
    if (doc->text[doc->tokens[index].start] == '-')
        first_digit = 1u;
    if (first_digit == length)
        return 0;
    for (size_t i = first_digit; i < length; ++i)
        if (doc->text[doc->tokens[index].start + (int)i] < '0' ||
            doc->text[doc->tokens[index].start + (int)i] > '9')
            return 0;
    for (size_t i = 0u; i < length; ++i)
        buffer[i] = doc->text[doc->tokens[index].start + (int)i];
    buffer[length] = '\0';
    errno = 0;
    value = strtol(buffer, &end, 10);
    if (errno != 0 || !end || *end != '\0' ||
        value < INT16_MIN || value > INT16_MAX)
        return 0;
    *out = (int16_t)value;
    return 1;
}

static int read_context(const json_doc_t *doc, int object,
                        pe_strategy_context_v1_t *context)
{
    static const char *const hashes[] = {
        "decision_context_hash", "canonical_game_hash", "game_tree_hash",
        "frozen_policy_hash", "ordered_history_hash", "seat_state_hash",
        "pot_commitments_stacks_hash", "rules_hash", "payoff_hash",
        "rake_hash", "antes_hash", "legal_actions_hash",
        "range_provenance_hash", "chance_provenance_hash"};
    char *destinations[] = {
        context->decision_context_hash, context->canonical_game_hash,
        context->game_tree_hash, context->frozen_policy_hash,
        context->ordered_history_hash, context->seat_state_hash,
        context->pot_commitments_stacks_hash, context->rules_hash,
        context->payoff_hash, context->rake_hash, context->antes_hash,
        context->legal_actions_hash, context->range_provenance_hash,
        context->chance_provenance_hash};
    uint32_t *integers[] = {
        &context->version, &context->game_id, &context->variant_id,
        &context->deck_card_count, &context->street_id, &context->acting_seat,
        &context->seat_count, &context->board_card_count,
        &context->legal_action_count};
    static const char *const integer_names[] = {
        "version", "game_id", "variant_id", "deck_card_count", "street_id",
        "acting_seat", "seat_count", "board_card_count", "legal_action_count"};
    int value;
    memset(context, 0, sizeof(*context));
    for (size_t i = 0u; i < sizeof(integer_names) / sizeof(integer_names[0]); ++i)
    {
        value = object_property(doc, object, integer_names[i]);
        if (!token_uint32(doc, value, integers[i]))
            return 0;
    }
    value = object_property(doc, object, "board_mask");
    if (!token_uint64(doc, value, &context->board_mask))
        return 0;
    for (size_t i = 0u; i < sizeof(hashes) / sizeof(hashes[0]); ++i)
    {
        value = object_property(doc, object, hashes[i]);
        if (!token_copy_string(doc, value, destinations[i],
                               PE_STRATEGY_CONTEXT_HASH_BYTES))
            return 0;
    }
    return pe_strategy_context_v1_is_complete(context);
}

static int read_action_rows(const json_doc_t *doc, int array,
                            int is_source, size_t *count,
                            char descriptors[PE_STRATEGY_ANALYSIS_MAX_ACTIONS]
                                           [PE_STRATEGY_ACTION_DESCRIPTOR_BYTES],
                            const char *descriptor_ptrs[PE_STRATEGY_ANALYSIS_MAX_ACTIONS],
                            double probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS],
                            double values[PE_STRATEGY_ANALYSIS_MAX_ACTIONS],
                            double errors[PE_STRATEGY_ANALYSIS_MAX_ACTIONS])
{
    int item;
    size_t n = 0u;
    if (array < 0 || doc->tokens[array].type != JSMN_ARRAY)
        return 0;
    item = array + 1;
    while (item < doc->count && doc->tokens[item].start < doc->tokens[array].end)
    {
        int descriptor = object_property(doc, item, "descriptor");
        int probability = object_property(doc, item, "probability");
        int ev = object_property(doc, item, "ev_bb");
        int error = object_property(doc, item, "standard_error_bb");
        if (n >= PE_STRATEGY_ANALYSIS_MAX_ACTIONS ||
            !token_copy_string(doc, descriptor, descriptors[n],
                               PE_STRATEGY_ACTION_DESCRIPTOR_BYTES) ||
            !token_number(doc, probability, &probabilities[n]))
            return 0;
        descriptor_ptrs[n] = descriptors[n];
        if (!is_source &&
            (!token_number(doc, ev, &values[n]) ||
             !token_number(doc, error, &errors[n])))
            return 0;
        ++n;
        item = token_after(doc, item);
    }
    if (n == 0u)
        return 0;
    *count = n;
    return 1;
}

static int read_integer_array(const json_doc_t *doc, int array,
                              int16_t values[PE_STRATEGY_ANALYSIS_MAX_ACTIONS],
                              size_t expected)
{
    size_t n = 0u;
    int item;
    if (array < 0 || doc->tokens[array].type != JSMN_ARRAY)
        return 0;
    item = array + 1;
    while (item < doc->count && doc->tokens[item].start < doc->tokens[array].end)
    {
        if (n >= PE_STRATEGY_ANALYSIS_MAX_ACTIONS ||
            !token_int16(doc, item, &values[n]) || values[n] < -1)
            return 0;
        ++n;
        item = token_after(doc, item);
    }
    return n == expected;
}

static int read_file(const char *path, json_doc_t *doc)
{
    FILE *file = fopen(path, "rb");
    long length;
    jsmn_parser parser;
    if (!file)
        return 0;
    if (fseek(file, 0, SEEK_END) != 0 || (length = ftell(file)) < 0 ||
        (unsigned long)length > INPUT_LIMIT_BYTES || fseek(file, 0, SEEK_SET) != 0)
    {
        fclose(file);
        return 0;
    }
    doc->text = (char *)malloc((size_t)length + 1u);
    doc->tokens = (jsmntok_t *)calloc((size_t)length + 1u, sizeof(*doc->tokens));
    if (!doc->text || !doc->tokens ||
        fread(doc->text, 1u, (size_t)length, file) != (size_t)length)
    {
        fclose(file);
        release_json_doc(doc);
        return 0;
    }
    fclose(file);
    doc->text[length] = '\0';
    jsmn_init(&parser);
    doc->count = jsmn_parse(&parser, doc->text, (size_t)length,
                            doc->tokens, (unsigned int)length + 1u);
    return doc->count > 0;
}

static const char *status_name(pe_strategy_transfer_status_v1_t status)
{
    switch (status)
    {
    case PE_STRATEGY_TRANSFER_OK: return "ok";
    case PE_STRATEGY_TRANSFER_NOT_TRANSFERABLE: return "not_transferable";
    case PE_STRATEGY_TRANSFER_ERR_CONTEXT: return "context_mismatch";
    case PE_STRATEGY_TRANSFER_ERR_ACTION_MAPPING: return "invalid_action_mapping";
    case PE_STRATEGY_TRANSFER_ERR_INVALID_INPUT: return "invalid_input";
    default: return "unknown";
    }
}

static void usage(const char *program)
{
    fprintf(stderr, "usage: %s --input pe-preflop-transfer-input/v1.json\n", program);
}

int main(int argc, char **argv)
{
    const char *input_path = NULL;
    json_doc_t doc = {0};
    pe_strategy_context_v1_t source_context, target_context;
    char source_descriptors[PE_STRATEGY_ANALYSIS_MAX_ACTIONS]
                          [PE_STRATEGY_ACTION_DESCRIPTOR_BYTES] = {{0}};
    char target_descriptors[PE_STRATEGY_ANALYSIS_MAX_ACTIONS]
                          [PE_STRATEGY_ACTION_DESCRIPTOR_BYTES] = {{0}};
    const char *source_descriptor_ptrs[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0};
    const char *target_descriptor_ptrs[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0};
    double source_probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0.0};
    double target_probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0.0};
    double target_values[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0.0};
    double target_errors[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0.0};
    int16_t mapping[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0};
    size_t source_count = 0u, target_count = 0u;
    uint32_t source_limpers = 0u, target_limpers = 0u;
    char mapping_hash[PE_STRATEGY_CONTEXT_HASH_BYTES] = {0};
    double uncertainty_multiplier;
    pe_strategy_transfer_input_v1_t input;
    pe_strategy_transfer_result_v1_t result;
    pe_strategy_transfer_status_v1_t status;
    int root, value;

    for (int i = 1; i < argc; ++i)
    {
        if (strcmp(argv[i], "--input") == 0 && i + 1 < argc)
            input_path = argv[++i];
        else
        {
            usage(argv[0]);
            return 2;
        }
    }
    if (!input_path || !read_file(input_path, &doc))
    {
        usage(argv[0]);
        fprintf(stderr, "cannot read bounded transfer input\n");
        release_json_doc(&doc);
        return 2;
    }
    root = 0;
    value = object_property(&doc, root, "schema");
    if (!token_string_equals(&doc, value, "pe-preflop-transfer-input/v1"))
        goto invalid;
    value = object_property(&doc, root, "source_limper_count");
    if (!token_uint32(&doc, value, &source_limpers)) goto invalid;
    value = object_property(&doc, root, "target_limper_count");
    if (!token_uint32(&doc, value, &target_limpers)) goto invalid;
    value = object_property(&doc, root, "mapping_hash");
    if (!token_copy_string(&doc, value, mapping_hash, sizeof(mapping_hash))) goto invalid;
    value = object_property(&doc, root, "uncertainty_multiplier");
    if (!token_number(&doc, value, &uncertainty_multiplier)) goto invalid;
    if (!read_context(&doc, object_property(&doc, root, "source_context"),
                      &source_context) ||
        !read_context(&doc, object_property(&doc, root, "target_context"),
                      &target_context))
        goto invalid;
    if (!read_action_rows(&doc, object_property(&doc, root, "source_actions"),
                          1, &source_count, source_descriptors,
                          source_descriptor_ptrs, source_probabilities,
                          target_values, target_errors) ||
        !read_action_rows(&doc, object_property(&doc, root, "target_actions"),
                          0, &target_count, target_descriptors,
                          target_descriptor_ptrs, target_probabilities,
                          target_values, target_errors) ||
        !read_integer_array(&doc, object_property(&doc, root, "source_to_target_action"),
                            mapping, source_count))
        goto invalid;

    memset(&input, 0, sizeof(input));
    input.version = PE_STRATEGY_TRANSFER_VERSION_1;
    input.source_limper_count = source_limpers;
    input.target_limper_count = target_limpers;
    input.source_context = &source_context;
    input.target_context = &target_context;
    input.source_action_descriptors = source_descriptor_ptrs;
    input.source_action_count = source_count;
    input.target_action_descriptors = target_descriptor_ptrs;
    input.target_action_count = target_count;
    input.source_policy = source_probabilities;
    input.target_native_policy = target_probabilities;
    input.source_to_target_action = mapping;
    input.validated_mapping_hash = mapping_hash;
    input.target_conditional_action_ev = target_values;
    input.target_action_ev_standard_error = target_errors;
    input.uncertainty_multiplier = uncertainty_multiplier;
    status = pe_strategy_transfer_assess_v1(&input, &result);
    if (status != PE_STRATEGY_TRANSFER_OK)
    {
        fprintf(stderr, "transfer rejected: %s\n", status_name(status));
        release_json_doc(&doc);
        return 3;
    }
    printf("{\"schema\":\"pe-preflop-transfer-result/v1\",\"source_limper_count\":%u,"
           "\"target_limper_count\":%u,\"scope\":\"one_decision_combo_conditional\","
           "\"reach_weight\":null,\"ev_available\":%s,\"uncertainty_available\":%s,"
           "\"source_raise_frequency\":%.17g,\"source_continue_frequency\":%.17g,"
           "\"transferred_raise_frequency\":%.17g,\"transferred_continue_frequency\":%.17g,"
           "\"target_native_raise_frequency\":%.17g,\"target_native_continue_frequency\":%.17g,"
           "\"transferred_target_value_bb\":%.17g,\"target_native_value_bb\":%.17g,"
           "\"target_native_minus_transferred_value_bb\":%.17g,"
           "\"transferred_best_action_regret_bb\":%.17g,"
           "\"transfer_value_uncertainty_bb\":%.17g,"
           "\"native_minus_transferred_uncertainty_bb\":%.17g,"
           "\"transferred_best_action_regret_upper_bound_bb\":%.17g}\n",
           result.source_limper_count, result.target_limper_count,
           result.ev_available ? "true" : "false",
           result.uncertainty_available ? "true" : "false",
           result.source_raise_frequency, result.source_continue_frequency,
           result.transferred_raise_frequency, result.transferred_continue_frequency,
           result.target_native_raise_frequency, result.target_native_continue_frequency,
           result.transferred_target_value, result.target_native_value,
           result.target_native_minus_transferred_value,
           result.transferred_best_action_regret,
           result.transfer_value_uncertainty,
           result.native_minus_transferred_uncertainty,
           result.transferred_best_action_regret_upper_bound);
    release_json_doc(&doc);
    return 0;

invalid:
    fprintf(stderr, "invalid pe-preflop-transfer-input/v1 document\n");
    release_json_doc(&doc);
    return 2;
}
