/*
 * plo4_profile_json.h - JSON adapters for PLO4 tree manifests and frozen
 * strategy profiles (issue 632).  Parsing and file handling stay in the CLI
 * layer; the solver-domain contracts remain in the C modules.
 */

#ifndef PLO4_PROFILE_JSON_H
#define PLO4_PROFILE_JSON_H

#include <poker_eval/solver/pe_plo4_tree_profile.h>
#include <poker_eval/solver/pe_plo4_river_tree.h>

#include "jsmn.h"

#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PLO4_JSON_INPUT_LIMIT_BYTES (64u * 1024u * 1024u)

typedef struct
{
    char *text;
    jsmntok_t *tokens;
    int count;
} plo4_json_doc_t;

static void plo4_json_release(plo4_json_doc_t *doc)
{
    if (!doc)
        return;
    free(doc->text);
    free(doc->tokens);
    memset(doc, 0, sizeof(*doc));
}

static int plo4_json_read_file(const char *path, plo4_json_doc_t *doc)
{
    FILE *file;
    long length;
    jsmn_parser parser;

    if (!path || !doc)
        return 0;
    memset(doc, 0, sizeof(*doc));
    file = fopen(path, "rb");
    if (!file)
        return 0;
    if (fseek(file, 0, SEEK_END) != 0 || (length = ftell(file)) < 0 ||
        (unsigned long)length > PLO4_JSON_INPUT_LIMIT_BYTES ||
        fseek(file, 0, SEEK_SET) != 0)
    {
        fclose(file);
        return 0;
    }
    doc->text = (char *)malloc((size_t)length + 1u);
    doc->tokens = (jsmntok_t *)calloc((size_t)length + 1u,
                                      sizeof(*doc->tokens));
    if (!doc->text || !doc->tokens ||
        fread(doc->text, 1u, (size_t)length, file) != (size_t)length)
    {
        fclose(file);
        plo4_json_release(doc);
        return 0;
    }
    fclose(file);
    doc->text[length] = '\0';
    jsmn_init(&parser);
    doc->count = jsmn_parse(&parser, doc->text, (size_t)length,
                            doc->tokens, (unsigned int)length + 1u);
    if (doc->count <= 0)
    {
        plo4_json_release(doc);
        return 0;
    }
    return 1;
}

static int plo4_json_after(const plo4_json_doc_t *doc, int index)
{
    int next = index + 1;
    int end = doc->tokens[index].end;

    while (next < doc->count && doc->tokens[next].start < end)
        ++next;
    return next;
}

static int plo4_json_string_equals(const plo4_json_doc_t *doc, int index,
                                   const char *expected)
{
    size_t length;
    size_t expected_length;

    if (index < 0 || index >= doc->count || !expected)
        return 0;
    length = (size_t)(doc->tokens[index].end - doc->tokens[index].start);
    expected_length = strlen(expected);
    return doc->tokens[index].type == JSMN_STRING &&
           length == expected_length &&
           memcmp(doc->text + doc->tokens[index].start, expected,
                  length) == 0;
}

static int plo4_json_literal(const plo4_json_doc_t *doc, int index,
                             const char *literal)
{
    size_t length;
    size_t expected_length;

    if (index < 0 || index >= doc->count || !literal ||
        doc->tokens[index].type != JSMN_PRIMITIVE)
        return 0;
    length = (size_t)(doc->tokens[index].end - doc->tokens[index].start);
    expected_length = strlen(literal);
    return length == expected_length &&
           memcmp(doc->text + doc->tokens[index].start, literal,
                  length) == 0;
}

static int plo4_json_property(const plo4_json_doc_t *doc, int object,
                              const char *name)
{
    int index;

    if (object < 0 || object >= doc->count || !name ||
        doc->tokens[object].type != JSMN_OBJECT)
        return -1;
    index = object + 1;
    while (index < doc->count &&
           doc->tokens[index].start < doc->tokens[object].end)
    {
        int value = index + 1;
        if (value >= doc->count)
            return -1;
        if (plo4_json_string_equals(doc, index, name))
            return value;
        index = plo4_json_after(doc, value);
    }
    return -1;
}

static int plo4_json_copy_string(const plo4_json_doc_t *doc, int index,
                                 char *out, size_t capacity)
{
    const jsmntok_t *token;
    size_t length;
    size_t i;

    if (index < 0 || index >= doc->count || !out || capacity == 0u)
        return 0;
    token = &doc->tokens[index];
    if (token->type != JSMN_STRING || token->start < 0 ||
        token->end < token->start)
        return 0;
    length = (size_t)(token->end - token->start);
    if (length >= capacity || memchr(doc->text + token->start, '\\', length))
        return 0;
    for (i = 0u; i < length; ++i)
        out[i] = doc->text[token->start + (int)i];
    out[length] = '\0';
    return 1;
}

static int plo4_json_double(const plo4_json_doc_t *doc, int index,
                            double *out)
{
    char buffer[96];
    char *end = NULL;
    double value;
    size_t length;
    size_t i;

    if (index < 0 || index >= doc->count || !out ||
        doc->tokens[index].type != JSMN_PRIMITIVE)
        return 0;
    length = (size_t)(doc->tokens[index].end - doc->tokens[index].start);
    if (length == 0u || length >= sizeof(buffer))
        return 0;
    for (i = 0u; i < length; ++i)
        buffer[i] = doc->text[doc->tokens[index].start + (int)i];
    buffer[length] = '\0';
    errno = 0;
    value = strtod(buffer, &end);
    if (errno != 0 || !end || *end != '\0' || !isfinite(value))
        return 0;
    *out = value;
    return 1;
}

static int plo4_json_u64(const plo4_json_doc_t *doc, int index,
                         uint64_t *out)
{
    char buffer[32];
    char *end = NULL;
    unsigned long long value;
    size_t length;
    size_t i;

    if (index < 0 || index >= doc->count || !out ||
        doc->tokens[index].type != JSMN_PRIMITIVE)
        return 0;
    length = (size_t)(doc->tokens[index].end - doc->tokens[index].start);
    if (length == 0u || length >= sizeof(buffer))
        return 0;
    for (i = 0u; i < length; ++i)
    {
        char character = doc->text[doc->tokens[index].start + (int)i];
        if (character < '0' || character > '9')
            return 0;
        buffer[i] = character;
    }
    buffer[length] = '\0';
    errno = 0;
    value = strtoull(buffer, &end, 10);
    if (errno != 0 || !end || *end != '\0')
        return 0;
    *out = (uint64_t)value;
    return 1;
}

static int plo4_json_bool(const plo4_json_doc_t *doc, int index, int *out)
{
    if (plo4_json_literal(doc, index, "true"))
    {
        *out = 1;
        return 1;
    }
    if (plo4_json_literal(doc, index, "false"))
    {
        *out = 0;
        return 1;
    }
    return 0;
}

static int plo4_json_object(const plo4_json_doc_t *doc, int index)
{
    return index >= 0 && index < doc->count &&
           doc->tokens[index].type == JSMN_OBJECT;
}

static int plo4_json_array(const plo4_json_doc_t *doc, int index)
{
    return index >= 0 && index < doc->count &&
           doc->tokens[index].type == JSMN_ARRAY;
}

static int plo4_json_array_count(const plo4_json_doc_t *doc, int array)
{
    int item;
    int count = 0;

    if (!plo4_json_array(doc, array))
        return -1;
    item = array + 1;
    while (item < doc->count &&
           doc->tokens[item].start < doc->tokens[array].end)
    {
        ++count;
        item = plo4_json_after(doc, item);
    }
    return count;
}

static int plo4_json_double_array(const plo4_json_doc_t *doc, int array,
                                  double *out, size_t count)
{
    int item;
    size_t i = 0u;

    if (!plo4_json_array(doc, array) || plo4_json_array_count(doc, array) !=
                                          (int)count)
        return 0;
    item = array + 1;
    while (item < doc->count &&
           doc->tokens[item].start < doc->tokens[array].end)
    {
        if (!plo4_json_double(doc, item, &out[i++]))
            return 0;
        item = plo4_json_after(doc, item);
    }
    return i == count;
}

static int plo4_json_close(double left, double right)
{
    return fabs(left - right) <= 1e-9 * (1.0 + fabs(right));
}

static int plo4_json_card_value(char rank, char suit)
{
    static const char ranks[] = "23456789TJQKA";
    static const char suits[] = "cdhs";
    const char *r = strchr(ranks, rank);
    const char *s = strchr(suits, suit);

    return r && s ? (int)(r - ranks) + 13 * (int)(s - suits) : -1;
}

static int plo4_json_board(const plo4_json_doc_t *doc, int array,
                           mask_t *out_board)
{
    int item;
    mask_t board = MASK_EMPTY;
    int count = 0;

    if (!plo4_json_array(doc, array) || plo4_json_array_count(doc, array) != 5)
        return 0;
    item = array + 1;
    while (item < doc->count &&
           doc->tokens[item].start < doc->tokens[array].end)
    {
        const jsmntok_t *token = &doc->tokens[item];
        size_t length = (size_t)(token->end - token->start);
        int card;

        if (token->type != JSMN_STRING || length != 2u)
            return 0;
        card = plo4_json_card_value(doc->text[token->start],
                                    doc->text[token->start + 1]);
        if (card < 0 || mask_is_set(board, card))
            return 0;
        board = mask_set(board, card);
        ++count;
        item = plo4_json_after(doc, item);
    }
    if (count != 5 || mask_popcount(board) != 5)
        return 0;
    *out_board = board;
    return 1;
}

static int plo4_json_board_string(const plo4_json_doc_t *doc, int index,
                                  mask_t *out_board)
{
    const jsmntok_t *token;
    mask_t board = MASK_EMPTY;
    size_t length;
    size_t at = 0u;
    int cards = 0;

    if (index < 0 || index >= doc->count || !out_board ||
        doc->tokens[index].type != JSMN_STRING)
        return 0;
    token = &doc->tokens[index];
    length = (size_t)(token->end - token->start);
    if (length != 14u)
        return 0;
    while (at < length)
    {
        int card;
        if (cards > 0)
        {
            if (doc->text[token->start + (int)at] != ',')
                return 0;
            ++at;
        }
        if (at + 1u >= length)
            return 0;
        card = plo4_json_card_value(doc->text[token->start + (int)at],
                                    doc->text[token->start + (int)at + 1]);
        if (card < 0 || mask_is_set(board, card))
            return 0;
        board = mask_set(board, card);
        ++cards;
        at += 2u;
    }
    if (cards != 5 || mask_popcount(board) != 5)
        return 0;
    *out_board = board;
    return 1;
}

typedef struct
{
    pe_plo4_river_tree_t tree;
    mask_t board;
    char range_hash[2][72];
    size_t declared_combos[2];
    size_t live_combos[2];
    double declared_weight_sum[2];
    double positive_weight_sum[2];
} plo4_loaded_tree_t;

static void plo4_loaded_tree_release(plo4_loaded_tree_t *loaded)
{
    if (!loaded)
        return;
    pe_plo4_river_tree_free(&loaded->tree);
    memset(loaded, 0, sizeof(*loaded));
}

static int plo4_json_manifest_nodes(const plo4_json_doc_t *doc, int array,
                                    const pe_plo4_river_tree_t *tree)
{
    int item;
    size_t index = 0u;

    if (!plo4_json_array(doc, array) ||
        plo4_json_array_count(doc, array) != (int)tree->node_count)
        return 0;
    item = array + 1;
    while (item < doc->count &&
           doc->tokens[item].start < doc->tokens[array].end)
    {
        const pe_plo4_river_tree_node_t *node = &tree->nodes[index];
        uint64_t u64;
        int boolean;
        double value;
        double values[2];
        int terminal;
        int field;
        char node_path[192];

        if (!plo4_json_object(doc, item) ||
            !plo4_json_u64(doc, plo4_json_property(doc, item, "id"), &u64) ||
            u64 != node->id ||
            !plo4_json_copy_string(
                doc, plo4_json_property(doc, item, "path"), node_path,
                sizeof(node_path)) ||
            strcmp(node_path, node->path) != 0)
            return 0;
        if (!plo4_json_bool(doc, plo4_json_property(doc, item, "terminal"),
                            &terminal) ||
            (terminal != 0) != (node->terminal != 0u))
            return 0;
        if (node->terminal)
        {
            char kind[16];
            if (!plo4_json_copy_string(
                    doc, plo4_json_property(doc, item, "terminal_kind"),
                    kind, sizeof(kind)) ||
                strcmp(kind, node->showdown ? "showdown" : "fold") != 0)
                return 0;
            field = plo4_json_property(doc, item, "winner");
            if (node->winner < 0)
            {
                if (!plo4_json_literal(doc, field, "null"))
                    return 0;
            }
            else if (!plo4_json_u64(doc, field, &u64) ||
                     (int64_t)u64 != (int64_t)node->winner)
                return 0;
            if (!plo4_json_double(doc, plo4_json_property(doc, item, "pot"),
                                  &value) ||
                !plo4_json_close(value, node->terminal_pot) ||
                !plo4_json_double_array(
                    doc, plo4_json_property(doc, item, "invested"), values,
                    2u) ||
                !plo4_json_close(values[0], node->terminal_invested[0]) ||
                !plo4_json_close(values[1], node->terminal_invested[1]) ||
                !plo4_json_double(doc, plo4_json_property(doc, item, "rake"),
                                  &value) ||
                !plo4_json_close(value, node->rake))
                return 0;
            field = plo4_json_property(doc, item, "payoff");
            if (node->showdown)
            {
                if (!plo4_json_literal(doc, field, "null"))
                    return 0;
            }
            else
            {
                if (!plo4_json_double_array(doc, field, values, 2u) ||
                    !plo4_json_close(values[0], node->payoff[0]) ||
                    !plo4_json_close(values[1], node->payoff[1]))
                    return 0;
            }
        }
        else
        {
            int actions;
            int action_item;
            uint16_t action = 0u;

            if (!plo4_json_u64(doc, plo4_json_property(doc, item, "player"),
                               &u64) ||
                (int)u64 != (int)node->player ||
                !plo4_json_double(doc, plo4_json_property(doc, item, "pot"),
                                  &value) ||
                !plo4_json_close(value, node->state.pot) ||
                !plo4_json_double(doc,
                                  plo4_json_property(doc, item, "to_call"),
                                  &value) ||
                !plo4_json_close(value, node->state.to_call) ||
                !plo4_json_double_array(
                    doc, plo4_json_property(doc, item, "stacks"), values,
                    2u) ||
                !plo4_json_close(values[0], node->state.stack[0]) ||
                !plo4_json_close(values[1], node->state.stack[1]) ||
                !plo4_json_double_array(
                    doc, plo4_json_property(doc, item, "round_contrib"),
                    values, 2u) ||
                !plo4_json_close(values[0], node->state.round_contrib[0]) ||
                !plo4_json_close(values[1], node->state.round_contrib[1]) ||
                !plo4_json_double_array(
                    doc, plo4_json_property(doc, item, "invested"), values,
                    2u) ||
                !plo4_json_close(values[0], node->state.invested[0]) ||
                !plo4_json_close(values[1], node->state.invested[1]) ||
                !plo4_json_double(doc,
                                  plo4_json_property(doc, item, "min_raise"),
                                  &value) ||
                !plo4_json_close(value, node->state.min_raise))
                return 0;
            actions = plo4_json_property(doc, item, "actions");
            if (!plo4_json_array(doc, actions) ||
                plo4_json_array_count(doc, actions) !=
                    (int)node->action_count)
                return 0;
            action_item = actions + 1;
            while (action_item < doc->count &&
                   doc->tokens[action_item].start <
                       doc->tokens[actions].end)
            {
                const pe_plo4_tree_action_t *act =
                    &node->actions[action];
                char text[64];

                if (!plo4_json_object(doc, action_item) ||
                    !plo4_json_copy_string(
                        doc, plo4_json_property(doc, action_item, "id"),
                        text, sizeof(text)) ||
                    strcmp(text, act->id) != 0 ||
                    !plo4_json_copy_string(
                        doc, plo4_json_property(doc, action_item, "kind"),
                        text, sizeof(text)) ||
                    strcmp(text, pe_action_kind_string(
                                     act->semantic.kind)) != 0 ||
                    !plo4_json_double(
                        doc,
                        plo4_json_property(doc, action_item, "amount"),
                        &value) ||
                    !plo4_json_close(value, act->commitment) ||
                    !plo4_json_double(
                        doc, plo4_json_property(doc, action_item, "to"),
                        &value) ||
                    !plo4_json_close(value, act->to) ||
                    !plo4_json_bool(
                        doc,
                        plo4_json_property(doc, action_item, "all_in"),
                        &boolean) ||
                    (boolean != 0) != (act->is_all_in != 0u))
                    return 0;
                field = plo4_json_property(doc, action_item,
                                           "size_fraction");
                if (act->size_index < 0)
                {
                    if (!plo4_json_literal(doc, field, "null"))
                        return 0;
                }
                else if (!plo4_json_double(doc, field, &value) ||
                         !plo4_json_close(value, act->fraction))
                    return 0;
                if (!plo4_json_u64(
                        doc, plo4_json_property(doc, action_item, "child"),
                        &u64) ||
                    u64 != act->child)
                    return 0;
                ++action;
                action_item = plo4_json_after(doc, action_item);
            }
            if (action != node->action_count)
                return 0;
        }
        ++index;
        item = plo4_json_after(doc, item);
    }
    return index == tree->node_count;
}

static int plo4_json_load_tree_manifest(const char *path,
                                        plo4_loaded_tree_t *out)
{
    plo4_json_doc_t doc;
    pe_plo4_river_tree_config_t config;
    int root;
    int field;
    int integer;
    uint64_t u64;
    double fractions[PE_PLO4_RIVER_TREE_MAX_SIZES];
    size_t fraction_count;
    int item;
    size_t range_index = 0u;
    char schema[64];
    char hash[72];

    if (!path || !out)
        return 0;
    memset(out, 0, sizeof(*out));
    if (!plo4_json_read_file(path, &doc))
        return 0;
    root = 0;
    if (!plo4_json_object(&doc, root) ||
        !plo4_json_copy_string(
            &doc, plo4_json_property(&doc, root, "schema"), schema,
            sizeof(schema)) ||
        strcmp(schema, "pe-plo4-river-tree/v1") != 0)
        goto fail;
    if (!plo4_json_u64(&doc, plo4_json_property(&doc, root, "version"), &u64) ||
        u64 != PE_PLO4_RIVER_TREE_VERSION ||
        !plo4_json_u64(&doc, plo4_json_property(&doc, root, "seats"), &u64) ||
        u64 != 2u)
        goto fail;
    if (!plo4_json_board_string(
            &doc, plo4_json_property(&doc, root, "board"), &out->board))
        goto fail;
    pe_plo4_river_tree_config_default(&config);
    memset(&config, 0, sizeof(config));
    config.version = PE_PLO4_RIVER_TREE_VERSION;
    if (!plo4_json_double(&doc, plo4_json_property(&doc, root, "big_blind"),
                          &config.big_blind) ||
        !plo4_json_double(&doc, plo4_json_property(&doc, root, "pot"),
                          &config.pot) ||
        !plo4_json_double_array(&doc,
                                plo4_json_property(&doc, root, "invested"),
                                config.invested, 2u) ||
        !plo4_json_double_array(&doc,
                                plo4_json_property(&doc, root, "stacks"),
                                config.stacks, 2u) ||
        !plo4_json_u64(&doc,
                       plo4_json_property(&doc, root, "first_to_act"), &u64) ||
        u64 > 1u)
        goto fail;
    config.first_to_act = (uint8_t)u64;
    field = plo4_json_property(&doc, root, "rake");
    if (!plo4_json_object(&doc, field) ||
        !plo4_json_double(
            &doc, plo4_json_property(&doc, field, "fraction"),
            &config.rake_fraction) ||
        !plo4_json_double(&doc, plo4_json_property(&doc, field, "cap"),
                          &config.rake_cap) ||
        !plo4_json_copy_string(
            &doc, plo4_json_property(&doc, field, "scope"), schema,
            sizeof(schema)) ||
        strcmp(schema, "contested showdown pot") != 0)
        goto fail;
    field = plo4_json_property(&doc, root, "bet_fractions");
    fraction_count = (size_t)plo4_json_array_count(&doc, field);
    if (fraction_count == 0u ||
        fraction_count > PE_PLO4_RIVER_TREE_MAX_SIZES ||
        plo4_json_array_count(&doc, field) != (int)fraction_count ||
        !plo4_json_double_array(&doc, field, fractions, fraction_count))
        goto fail;
    config.bet_fraction_count = fraction_count;
    memcpy(config.bet_fractions, fractions,
           fraction_count * sizeof(fractions[0]));
    field = plo4_json_property(&doc, root, "raise_fractions");
    fraction_count = (size_t)plo4_json_array_count(&doc, field);
    if (fraction_count > PE_PLO4_RIVER_TREE_MAX_SIZES ||
        plo4_json_array_count(&doc, field) != (int)fraction_count ||
        (fraction_count > 0u &&
         !plo4_json_double_array(&doc, field, fractions, fraction_count)))
        goto fail;
    config.raise_fraction_count = fraction_count;
    memcpy(config.raise_fractions, fractions,
           fraction_count * sizeof(fractions[0]));
    if (!plo4_json_double(&doc,
                          plo4_json_property(&doc, root, "min_raise"),
                          &config.min_raise) ||
        !plo4_json_double(&doc,
                          plo4_json_property(&doc, root, "rounding_chip"),
                          &config.rounding_chip) ||
        !plo4_json_bool(&doc,
                        plo4_json_property(&doc, root, "pot_limit"), &integer) ||
        !integer ||
        !plo4_json_bool(&doc,
                        plo4_json_property(&doc, root, "short_all_in"),
                        &integer))
        goto fail;
    config.short_all_in = (uint8_t)integer;
    if (!plo4_json_bool(&doc,
                        plo4_json_property(&doc, root, "all_in_action"),
                        &integer))
        goto fail;
    config.all_in_action = (uint8_t)integer;
    if (!plo4_json_u64(&doc, plo4_json_property(&doc, root, "raise_cap"),
                       &u64) ||
        u64 > 10000u)
        goto fail;
    config.raise_cap = (uint32_t)u64;
    config.pot_limit = 1;
    if (!plo4_json_copy_string(
            &doc, plo4_json_property(&doc, root, "reopening"), schema,
            sizeof(schema)) ||
        strcmp(schema, "full-raise-only") != 0)
        goto fail;
    if (!plo4_json_copy_string(
            &doc, plo4_json_property(&doc, root, "tree_hash"), hash,
            sizeof(hash)))
        goto fail;
    if (pe_plo4_river_tree_build(&config, &out->tree) != 0)
        goto fail;
    if (strcmp(hash, out->tree.hash) != 0)
        goto fail;

    field = plo4_json_property(&doc, root, "tree_nodes");
    if (!plo4_json_object(&doc, field) ||
        !plo4_json_u64(&doc, plo4_json_property(&doc, field, "total"), &u64) ||
        u64 != out->tree.node_count ||
        !plo4_json_u64(&doc, plo4_json_property(&doc, field, "decisions"),
                       &u64) ||
        u64 != out->tree.decision_count ||
        !plo4_json_u64(&doc, plo4_json_property(&doc, field, "terminals"),
                       &u64) ||
        u64 != out->tree.terminal_count ||
        !plo4_json_u64(&doc, plo4_json_property(&doc, field, "max_actions"),
                       &u64) ||
        u64 != out->tree.max_action_count)
        goto fail;

    field = plo4_json_property(&doc, root, "ranges");
    if (!plo4_json_array(&doc, field) ||
        plo4_json_array_count(&doc, field) != 2)
        goto fail;
    item = field + 1;
    while (item < doc.count &&
           doc.tokens[item].start < doc.tokens[field].end)
    {
        int range = plo4_json_property(&doc, item, "player");
        if (!plo4_json_object(&doc, item) ||
            !plo4_json_u64(&doc, range, &u64) || u64 != range_index ||
            !plo4_json_u64(&doc,
                           plo4_json_property(&doc, item, "declared_combos"),
                           &u64) ||
            u64 > PE_PLO4_RIVER_RANGE_MAX_COMBOS)
            goto fail;
        out->declared_combos[range_index] = (size_t)u64;
        if (!plo4_json_u64(&doc,
                           plo4_json_property(&doc, item, "live_combos"),
                           &u64) ||
            u64 > out->declared_combos[range_index])
            goto fail;
        out->live_combos[range_index] = (size_t)u64;
        if (!plo4_json_double(
                &doc,
                plo4_json_property(&doc, item, "declared_weight_sum"),
                &out->declared_weight_sum[range_index]) ||
            !plo4_json_double(
                &doc,
                plo4_json_property(&doc, item, "positive_weight_sum"),
                &out->positive_weight_sum[range_index]) ||
            !plo4_json_copy_string(
                &doc, plo4_json_property(&doc, item, "hash"),
                out->range_hash[range_index],
                sizeof(out->range_hash[range_index])))
            goto fail;
        ++range_index;
        item = plo4_json_after(&doc, item);
    }
    if (range_index != 2u ||
        !plo4_json_manifest_nodes(
            &doc, plo4_json_property(&doc, root, "nodes"), &out->tree))
        goto fail;
    plo4_json_release(&doc);
    return 1;

fail:
    plo4_json_release(&doc);
    plo4_loaded_tree_release(out);
    return 0;
}

static int plo4_json_profile_header(const plo4_json_doc_t *doc, int root,
                                    const pe_plo4_river_tree_t *tree,
                                    const pe_plo4_weighted_range_t ranges[2],
                                    mask_t board, char *out_averaging,
                                    size_t averaging_size,
                                    char out_hash[72])
{
    char schema[64];
    char tree_hash[72];
    char expected_range[72];
    char computed_range[72];
    uint64_t u64;
    int field;
    int item;
    size_t range_index = 0u;
    mask_t loaded_board = MASK_EMPTY;

    if (!plo4_json_copy_string(
            doc, plo4_json_property(doc, root, "schema"), schema,
            sizeof(schema)) ||
        strcmp(schema, PE_PLO4_TREE_PROFILE_SCHEMA) != 0 ||
        !plo4_json_copy_string(
            doc, plo4_json_property(doc, root, "game"), schema,
            sizeof(schema)) ||
        strcmp(schema, "plo4_river_tree") != 0 ||
        !plo4_json_copy_string(
            doc, plo4_json_property(doc, root, "tree_hash"), tree_hash,
            sizeof(tree_hash)))
        return 0;
    if (strcmp(tree_hash, tree->hash) != 0)
        return 0;
    field = plo4_json_property(doc, root, "range_hashes");
    if (!plo4_json_array(doc, field) ||
        plo4_json_array_count(doc, field) != 2)
        return 0;
    item = field + 1;
    while (item < doc->count &&
           doc->tokens[item].start < doc->tokens[field].end)
    {
        if (range_index >= 2u ||
            !plo4_json_copy_string(doc, item, expected_range,
                                   sizeof(expected_range)))
            return 0;
        if (pe_plo4_weighted_range_hash(&ranges[range_index],
                                        computed_range) != 0 ||
            strcmp(expected_range, computed_range) != 0)
            return 0;
        ++range_index;
        item = plo4_json_after(doc, item);
    }
    if (range_index != 2u ||
        !plo4_json_board(doc, plo4_json_property(doc, root, "board"),
                         &loaded_board) ||
        loaded_board != board)
        return 0;
    if (!plo4_json_u64(doc, plo4_json_property(doc, root, "combo_width"),
                       &u64))
        return 0;
    {
        size_t width = ranges[0].count > ranges[1].count
                           ? ranges[0].count
                           : ranges[1].count;
        if (u64 != width)
            return 0;
    }
    if (!plo4_json_copy_string(
            doc, plo4_json_property(doc, root, "averaging"),
            out_averaging, averaging_size))
        return 0;
    if (strcmp(out_averaging, "average_policy") != 0 &&
        strcmp(out_averaging, "declared") != 0)
        return 0;
    if (!plo4_json_copy_string(
            doc, plo4_json_property(doc, root, "quantization"), schema,
            sizeof(schema)) ||
        strcmp(schema, "float64") != 0 ||
        !plo4_json_copy_string(
            doc, plo4_json_property(doc, root, "strategy_hash"), out_hash,
            72u))
        return 0;
    return 1;
}

static int plo4_json_load_profile(const char *path,
                                  const pe_plo4_river_tree_t *tree,
                                  const pe_plo4_weighted_range_t ranges[2],
                                  mask_t board,
                                  pe_plo4_tree_profile_t *out_profile)
{
    plo4_json_doc_t doc;
    int root;
    char averaging[PE_PLO4_TREE_PROFILE_AVERAGING_MAX];
    char expected_hash[72];
    int field;
    int item;
    size_t row_index = 0u;

    if (!path || !tree || !ranges || !out_profile)
        return 0;
    memset(out_profile, 0, sizeof(*out_profile));
    if (!plo4_json_read_file(path, &doc))
        return 0;
    root = 0;
    if (!plo4_json_object(&doc, root) ||
        !plo4_json_profile_header(&doc, root, tree, ranges, board,
                                  averaging, sizeof(averaging),
                                  expected_hash) ||
        pe_plo4_tree_profile_init(tree, ranges, board, averaging,
                                  out_profile) != 0)
        goto fail;
    field = plo4_json_property(&doc, root, "decisions");
    if (!plo4_json_array(&doc, field) ||
        plo4_json_array_count(&doc, field) !=
            (int)out_profile->decision_count)
        goto fail;
    item = field + 1;
    while (item < doc.count &&
           doc.tokens[item].start < doc.tokens[field].end)
    {
        const pe_plo4_tree_profile_row_t *row =
            pe_plo4_tree_profile_row_at(out_profile, row_index);
        uint64_t u64;
        char text[192];
        int actions;
        int action_item;
        uint16_t action = 0u;

        if (!row || !plo4_json_object(&doc, item) ||
            !plo4_json_u64(&doc,
                           plo4_json_property(&doc, item, "node"), &u64) ||
            u64 != row->node_id ||
            !plo4_json_copy_string(
                &doc, plo4_json_property(&doc, item, "path"), text,
                sizeof(text)) ||
            strcmp(text, row->path) != 0 ||
            !plo4_json_u64(&doc,
                           plo4_json_property(&doc, item, "player"), &u64) ||
            (int8_t)u64 != row->player)
            goto fail;
        actions = plo4_json_property(&doc, item, "action_ids");
        if (!plo4_json_array(&doc, actions) ||
            plo4_json_array_count(&doc, actions) !=
                (int)row->action_count)
            goto fail;
        action_item = actions + 1;
        while (action_item < doc.count &&
               doc.tokens[action_item].start < doc.tokens[actions].end)
        {
            if (!plo4_json_copy_string(&doc, action_item, text,
                                       sizeof(text)) ||
                strcmp(text, row->action_ids[action]) != 0)
                goto fail;
            ++action;
            action_item = plo4_json_after(&doc, action_item);
        }
        if (action != row->action_count)
            goto fail;
        actions = plo4_json_property(&doc, item, "probabilities");
        if (!plo4_json_array(&doc, actions) ||
            plo4_json_array_count(&doc, actions) !=
                (int)row->action_count)
            goto fail;
        action_item = actions + 1;
        action = 0u;
        while (action_item < doc.count &&
               doc.tokens[action_item].start < doc.tokens[actions].end)
        {
            size_t combo;
            double probability;
            double *slot;
            int probability_item;

            if (!plo4_json_array(&doc, action_item) ||
                plo4_json_array_count(&doc, action_item) !=
                    (int)out_profile->combo_width)
                goto fail;
            slot = pe_plo4_tree_profile_probabilities(
                out_profile, row->node_id, action);
            if (!slot)
                goto fail;
            probability_item = action_item + 1;
            combo = 0u;
            while (probability_item < doc.count &&
                   doc.tokens[probability_item].start <
                       doc.tokens[action_item].end)
            {
                if (!plo4_json_double(&doc, probability_item, &probability) ||
                    probability < 0.0 || probability > 1.0 ||
                    combo >= out_profile->combo_width)
                    goto fail;
                slot[combo++] = probability;
                probability_item =
                    plo4_json_after(&doc, probability_item);
            }
            if (combo != out_profile->combo_width)
                goto fail;
            ++action;
            action_item = plo4_json_after(&doc, action_item);
        }
        if (action != row->action_count)
            goto fail;
        ++row_index;
        item = plo4_json_after(&doc, item);
    }
    if (row_index != out_profile->decision_count ||
        pe_plo4_tree_profile_seal(out_profile) != 0 ||
        pe_plo4_tree_profile_validate(out_profile, tree, ranges, board) != 0 ||
        strcmp(out_profile->hash, expected_hash) != 0)
        goto fail;
    plo4_json_release(&doc);
    return 1;

fail:
    plo4_json_release(&doc);
    pe_plo4_tree_profile_free(out_profile);
    return 0;
}

#endif /* PLO4_PROFILE_JSON_H */
