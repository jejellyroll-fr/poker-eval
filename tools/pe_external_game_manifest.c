#include "pe_external_game_manifest.h"

#include <errno.h>
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if defined(_WIN32) && defined(_MSC_VER)
#define strtok_r strtok_s
#endif

#define PE_EXTERNAL_MANIFEST_LINE_BYTES 65536u
#define PE_EXTERNAL_MANIFEST_MAX_ACTIONS PE_EXTERNAL_MAX_ACTIONS
#define PE_EXTERNAL_MANIFEST_ID_BYTES 128u
#define PE_EXTERNAL_MANIFEST_HASH_BYTES 72u

static size_t bounded_string_length(const char *text, size_t capacity)
{
    size_t length = 0u;
    if (!text)
        return capacity;
    while (length < capacity && text[length] != '\0')
        ++length;
    return length;
}

typedef enum
{
    MANIFEST_NODE_TERMINAL = 1,
    MANIFEST_NODE_CHANCE,
    MANIFEST_NODE_DECISION
} manifest_node_kind_t;

struct pe_external_game_manifest_node_t
{
    manifest_node_kind_t kind;
    uint32_t id;
    uint64_t key;
    uint64_t hand_mask;
    uint8_t actor;
    int has_hand_mask;
    uint32_t child_count;
    uint32_t *children;
    double *chance_probabilities;
    char context_id[PE_EXTERNAL_MANIFEST_ID_BYTES];
    char context_hash[PE_EXTERNAL_MANIFEST_HASH_BYTES];
    char **actions;
};

static int split_tabs(char *line, char **fields, size_t *field_lengths,
                      size_t capacity, size_t *out_count)
{
    size_t count = 0u;
    size_t line_length;
    char *cursor = line;
    if (!line || !fields || !field_lengths || !out_count)
        return -1;
    line_length = bounded_string_length(line, PE_EXTERNAL_MANIFEST_LINE_BYTES);
    if (line_length == PE_EXTERNAL_MANIFEST_LINE_BYTES)
        return -1;
    while (count < capacity)
    {
        char *separator;
        fields[count++] = cursor;
        separator = strchr(cursor, '\t');
        if (!separator)
        {
            field_lengths[count - 1u] = line_length -
                (size_t)(cursor - line);
            break;
        }
        if (count == capacity)
            return -1;
        field_lengths[count - 1u] = (size_t)(separator - cursor);
        cursor = separator;
        *cursor++ = '\0';
    }
    *out_count = count;
    return 0;
}

static int parse_u64(const char *text, uint64_t *out)
{
    char *end = NULL;
    unsigned long long value;
    if (!text || !*text || !out || *text == '-')
        return -1;
    errno = 0;
    value = strtoull(text, &end, 0);
    if (errno == ERANGE || end == text || *end != '\0')
        return -1;
    *out = (uint64_t)value;
    return 0;
}

static int parse_double(const char *text, double *out)
{
    char *end = NULL;
    double value;
    if (!text || !*text || !out)
        return -1;
    errno = 0;
    value = strtod(text, &end);
    if (errno != 0 || end == text || *end != '\0' || !isfinite(value))
        return -1;
    *out = value;
    return 0;
}

static int valid_hash(const char *text, size_t text_length)
{
    size_t i;
    if (!text || text_length != 71u ||
        memcmp(text, "sha256:", 7u) != 0)
        return 0;
    for (i = 7u; i < 71u; ++i)
        if (!((text[i] >= '0' && text[i] <= '9') ||
              (text[i] >= 'a' && text[i] <= 'f') ||
              (text[i] >= 'A' && text[i] <= 'F')))
            return 0;
    return 1;
}

static int copy_hash(char *out, size_t out_capacity, const char *text,
                     size_t text_length)
{
    if (!out || out_capacity < PE_EXTERNAL_MANIFEST_HASH_BYTES ||
        !valid_hash(text, text_length))
        return -1;
    (void)snprintf(out, out_capacity, "%s", text);
    return 0;
}

static int parse_list_count(const char *text, size_t text_length,
                            char delimiter,
                            size_t maximum, size_t *out_count)
{
    size_t count = 1u;
    if (!text || text_length == 0u || !out_count)
        return -1;
    for (size_t i = 0u; i < text_length; ++i)
    {
        if (text[i] == delimiter)
        {
            if (i == 0u || text[i - 1u] == delimiter)
                return -1;
            ++count;
        }
    }
    if (text[text_length - 1u] == delimiter || count > maximum)
        return -1;
    *out_count = count;
    return 0;
}

static int parse_children(const char *text, size_t text_length, size_t count,
                          uint32_t *children,
                          uint32_t node_id, size_t node_count)
{
    char *copy, *save = NULL, *token;
    size_t index = 0u;
    if (!text || !children || count == 0u || text_length == 0u ||
        text_length >= PE_EXTERNAL_MANIFEST_LINE_BYTES)
        return -1;
    copy = (char *)malloc(text_length + 1u);
    if (!copy)
        return -1;
    (void)snprintf(copy, text_length + 1u, "%s", text);
    token = strtok_r(copy, ",", &save);
    while (token)
    {
        uint64_t child;
        if (index >= count || parse_u64(token, &child) != 0 ||
            child >= node_count || child <= node_id)
        {
            free(copy);
            return -1;
        }
        children[index++] = (uint32_t)child;
        token = strtok_r(NULL, ",", &save);
    }
    free(copy);
    return index == count ? 0 : -1;
}

static int parse_actions(const char *text, size_t text_length, size_t count,
                         char ***out_actions)
{
    char *copy, *save = NULL, *token;
    char **actions;
    size_t index = 0u;
    if (!text || !out_actions || count == 0u ||
        count > PE_EXTERNAL_MANIFEST_MAX_ACTIONS)
        return -1;
    actions = (char **)calloc(count, sizeof(*actions));
    if (text_length == 0u || text_length >= PE_EXTERNAL_MANIFEST_LINE_BYTES)
    {
        free(actions);
        return -1;
    }
    copy = (char *)malloc(text_length + 1u);
    if (!actions || !copy)
    {
        free(actions);
        free(copy);
        return -1;
    }
    (void)snprintf(copy, text_length + 1u, "%s", text);
    token = strtok_r(copy, "|", &save);
    while (token)
    {
        size_t length = bounded_string_length(token, 64u);
        if (index >= count || length == 0u || length >= 64u ||
            strpbrk(token, "\r\n\t,"))
            goto fail;
        actions[index] = (char *)malloc(length + 1u);
        if (!actions[index])
            goto fail;
        (void)snprintf(actions[index], length + 1u, "%s", token);
        ++index;
        token = strtok_r(NULL, "|", &save);
    }
    if (index != count)
        goto fail;
    free(copy);
    copy = NULL;
    *out_actions = actions;
    actions = NULL;
    return 0;
fail:
    free(copy);
    for (size_t i = 0u; i < count; ++i) free(actions[i]);
    free(actions);
    return -1;
}

static int parse_chance_probabilities(const char *text, size_t text_length,
                                      size_t count,
                                      double *probabilities)
{
    char *copy, *save = NULL, *token;
    size_t index = 0u;
    double total = 0.0;
    if (!text || !probabilities || count == 0u)
        return -1;
    if (text_length == 0u || text_length >= PE_EXTERNAL_MANIFEST_LINE_BYTES)
        return -1;
    copy = (char *)malloc(text_length + 1u);
    if (!copy)
        return -1;
    (void)snprintf(copy, text_length + 1u, "%s", text);
    token = strtok_r(copy, "|", &save);
    while (token)
    {
        if (index >= count || parse_double(token, &probabilities[index]) != 0 ||
            probabilities[index] < 0.0)
        {
            free(copy);
            return -1;
        }
        total += probabilities[index++];
        token = strtok_r(NULL, "|", &save);
    }
    free(copy);
    return index == count && isfinite(total) && fabs(total - 1.0) <= 1e-9
        ? 0 : -1;
}

static int parse_header(char *line, const char *name, char **out_value)
{
    size_t name_length = bounded_string_length(name, 64u);
    if (!line || name_length == 64u || !out_value)
        return -1;
    if (strncmp(line, name, name_length) != 0 || line[name_length] != '=')
        return -1;
    *out_value = line + name_length + 1u;
    return **out_value ? 0 : -1;
}

static int parse_node(char *line, pe_external_game_manifest_node_t *nodes,
                      size_t expected_id, size_t node_count,
                      uint8_t manifest_version)
{
    char *fields[10] = {0};
    size_t field_lengths[10] = {0u};
    size_t field_count = 0u;
    uint64_t id;
    if (split_tabs(line, fields, field_lengths, 10u, &field_count) != 0 || field_count < 3u ||
        strcmp(fields[0], "node") != 0 || parse_u64(fields[1], &id) != 0 ||
        id != expected_id || id >= node_count)
        return -1;
    pe_external_game_manifest_node_t *node = &nodes[id];
    node->id = (uint32_t)id;
    if (strcmp(fields[2], "terminal") == 0)
    {
        if (field_count != 3u)
            return -1;
        node->kind = MANIFEST_NODE_TERMINAL;
        return 0;
    }
    if (strcmp(fields[2], "chance") == 0)
    {
        size_t children = 0u, probabilities = 0u;
        if (field_count != 5u ||
            parse_list_count(fields[3], field_lengths[3], '|', node_count,
                             &probabilities) != 0 ||
            parse_list_count(fields[4], field_lengths[4], ',', node_count,
                             &children) != 0 || children != probabilities)
            return -1;
        node->kind = MANIFEST_NODE_CHANCE;
        node->child_count = (uint32_t)children;
        node->children = (uint32_t *)calloc(children, sizeof(*node->children));
        node->chance_probabilities = (double *)calloc(
            children, sizeof(*node->chance_probabilities));
        if (!node->children || !node->chance_probabilities ||
            parse_children(fields[4], field_lengths[4], children, node->children,
                           node->id, node_count) != 0 ||
            parse_chance_probabilities(fields[3], field_lengths[3], children,
                                       node->chance_probabilities) != 0)
            return -1;
        return 0;
    }
    if (strcmp(fields[2], "decision") == 0)
    {
        uint64_t key, actor;
        size_t actions = 0u, children = 0u;
        if (field_count != (manifest_version >= 2u ? 10u : 9u) ||
            parse_u64(fields[3], &key) != 0 ||
            parse_u64(fields[4], &actor) != 0 || actor > UINT8_MAX ||
            !fields[5][0] || field_lengths[5] >= sizeof(node->context_id) ||
            !valid_hash(fields[6], field_lengths[6]) ||
            parse_list_count(fields[7], field_lengths[7], '|', PE_EXTERNAL_MANIFEST_MAX_ACTIONS,
                             &actions) != 0 ||
            parse_list_count(fields[8], field_lengths[8], ',', PE_EXTERNAL_MANIFEST_MAX_ACTIONS,
                             &children) != 0 || children != actions)
            return -1;
        node->kind = MANIFEST_NODE_DECISION;
        node->key = key;
        node->actor = (uint8_t)actor;
        if (manifest_version >= 2u)
        {
            if (parse_u64(fields[9], &node->hand_mask) != 0 ||
                node->hand_mask == 0u)
                return -1;
            node->has_hand_mask = 1;
        }
        node->child_count = (uint32_t)children;
        (void)snprintf(node->context_id, sizeof(node->context_id), "%s", fields[5]);
        (void)snprintf(node->context_hash, sizeof(node->context_hash), "%s",
                       fields[6]);
        node->children = (uint32_t *)calloc(children, sizeof(*node->children));
        if (!node->children ||
            parse_children(fields[8], field_lengths[8], children, node->children,
                           node->id, node_count) != 0 ||
            parse_actions(fields[7], field_lengths[7], actions,
                          &node->actions) != 0)
            return -1;
        return 0;
    }
    return -1;
}

static int game_is_terminal(const void *state, void *user)
{
    const pe_external_game_manifest_node_t *node = state;
    (void)user;
    return node && node->kind == MANIFEST_NODE_TERMINAL;
}

static int game_acting_player(const void *state, void *user)
{
    const pe_external_game_manifest_node_t *node = state;
    (void)user;
    return node && node->kind == MANIFEST_NODE_DECISION ? node->actor : -1;
}

static uint16_t game_action_count(const void *state, void *user)
{
    const pe_external_game_manifest_node_t *node = state;
    (void)user;
    return node && node->kind == MANIFEST_NODE_DECISION
        ? (uint16_t)node->child_count : 0u;
}

static uint64_t game_infoset_key(const void *state, void *user)
{
    const pe_external_game_manifest_node_t *node = state;
    (void)user;
    return node ? node->key : 0u;
}

static const void *game_apply_action(const void *state, uint16_t action,
                                     void *user)
{
    const pe_external_game_manifest_node_t *node = state;
    pe_external_game_manifest_t *manifest = user;
    if (!node || !manifest || node->kind != MANIFEST_NODE_DECISION ||
        action >= node->child_count)
        return NULL;
    return &manifest->nodes[node->children[action]];
}

static const void *game_apply_chance(const void *state, int outcome, void *user)
{
    const pe_external_game_manifest_node_t *node = state;
    pe_external_game_manifest_t *manifest = user;
    if (!node || !manifest || node->kind != MANIFEST_NODE_CHANCE ||
        outcome < 0 || (uint32_t)outcome >= node->child_count)
        return NULL;
    return &manifest->nodes[node->children[outcome]];
}

static double game_chance_probability(const void *state, uint32_t outcome,
                                      void *user)
{
    const pe_external_game_manifest_node_t *node = state;
    (void)user;
    if (!node || node->kind != MANIFEST_NODE_CHANCE ||
        outcome >= node->child_count)
        return NAN;
    return node->chance_probabilities[outcome];
}

static uint32_t game_chance_count(const void *state, void *user)
{
    const pe_external_game_manifest_node_t *node = state;
    (void)user;
    return node && node->kind == MANIFEST_NODE_CHANCE ? node->child_count : 0u;
}

static double game_terminal_value(const void *state, int player, void *user)
{
    (void)state;
    (void)player;
    (void)user;
    /* This manifest drives reach only; no EV or payoff claim is made. */
    return 0.0;
}

int pe_external_game_manifest_load(const char *path, size_t max_bytes,
                                   size_t max_nodes,
                                   pe_external_game_manifest_t *out)
{
    FILE *file = NULL;
    char *line;
    size_t bytes = 0u, first_line_bytes = 0u, parsed_nodes = 0u;
    uint64_t root = 0u, players = 0u, node_count = 0u;
    int have_players = 0, have_root = 0, have_nodes = 0;
    int have_hand_card_count = 0;
    char *value = NULL;
    pe_external_game_manifest_t manifest;
    memset(&manifest, 0, sizeof(manifest));
    if (!path || !out || max_bytes == 0u || max_nodes == 0u)
        return -1;
    line = (char *)malloc(PE_EXTERNAL_MANIFEST_LINE_BYTES);
    if (!line)
        return -1;
    file = fopen(path, "rb");
    if (!file)
    {
        free(line);
        return -1;
    }
    if (!fgets(line, PE_EXTERNAL_MANIFEST_LINE_BYTES, file))
        goto fail;
    first_line_bytes = bounded_string_length(
        line, PE_EXTERNAL_MANIFEST_LINE_BYTES);
    if (first_line_bytes == PE_EXTERNAL_MANIFEST_LINE_BYTES)
        goto fail;
    bytes = first_line_bytes;
    if (bytes > max_bytes)
        goto fail;
    while (first_line_bytes &&
           (line[first_line_bytes - 1u] == '\n' ||
            line[first_line_bytes - 1u] == '\r'))
        line[--first_line_bytes] = '\0';
    if (strcmp(line, "pe-external-game/v1") == 0)
        manifest.version = 1u;
    else if (strcmp(line, "pe-external-game/v2") == 0)
        manifest.version = 2u;
    else
        goto fail;
    while (fgets(line, PE_EXTERNAL_MANIFEST_LINE_BYTES, file))
    {
        size_t length = bounded_string_length(line,
                                              PE_EXTERNAL_MANIFEST_LINE_BYTES);
        if (length == PE_EXTERNAL_MANIFEST_LINE_BYTES)
            goto fail;
        bytes += length;
        if (bytes > max_bytes || (!strchr(line, '\n') && !feof(file)))
            goto fail;
        while (length && (line[length - 1u] == '\n' || line[length - 1u] == '\r'))
            line[--length] = '\0';
        if (length == 0u || line[0] == '#')
            continue;
        if (strncmp(line, "node\t", 5u) == 0)
        {
            if (!have_nodes || parsed_nodes >= node_count ||
                parse_node(line, manifest.nodes, parsed_nodes,
                           manifest.node_count, manifest.version) != 0)
                goto fail;
            ++parsed_nodes;
            continue;
        }
        if (have_nodes)
            goto fail;
        if (parse_header(line, "players", &value) == 0)
        {
            if (have_players || parse_u64(value, &players) != 0 ||
                players < 2u || players > PE_TRAVERSAL_MAX_PLAYERS)
                goto fail;
            manifest.player_count = (uint8_t)players;
            have_players = 1;
        }
        else if (parse_header(line, "root", &value) == 0)
        {
            if (have_root || parse_u64(value, &root) != 0 || root > UINT32_MAX)
                goto fail;
            manifest.root_id = (uint32_t)root;
            have_root = 1;
        }
        else if (parse_header(line, "nodes", &value) == 0)
        {
            if (have_nodes || parse_u64(value, &node_count) != 0 ||
                node_count == 0u || node_count > max_nodes ||
                node_count > (uint64_t)INT_MAX)
                goto fail;
            manifest.node_count = (size_t)node_count;
            manifest.nodes = (pe_external_game_manifest_node_t *)calloc(
                manifest.node_count, sizeof(*manifest.nodes));
            if (!manifest.nodes)
                goto fail;
            have_nodes = 1;
        }
        else if (parse_header(line, "hand_card_count", &value) == 0)
        {
            uint64_t count = 0u;
            if (manifest.version < 2u || have_hand_card_count ||
                parse_u64(value, &count) != 0 || count < 2u || count > 6u)
                goto fail;
            manifest.hand_card_count = (uint8_t)count;
            have_hand_card_count = 1;
        }
        else if (parse_header(line, "source_sha256", &value) == 0)
        {
            if (manifest.source_sha256[0] ||
                copy_hash(manifest.source_sha256,
                          sizeof(manifest.source_sha256), value,
                          length - (size_t)(value - line)) != 0)
                goto fail;
        }
        else if (parse_header(line, "tree_sha256", &value) == 0)
        {
            if (manifest.tree_sha256[0] ||
                copy_hash(manifest.tree_sha256,
                          sizeof(manifest.tree_sha256), value,
                          length - (size_t)(value - line)) != 0)
                goto fail;
        }
        else if (parse_header(line, "range_provenance_sha256", &value) == 0)
        {
            if (manifest.range_provenance_sha256[0] ||
                copy_hash(manifest.range_provenance_sha256,
                          sizeof(manifest.range_provenance_sha256), value,
                          length - (size_t)(value - line)) != 0)
                goto fail;
        }
        else if (parse_header(line, "chance_provenance_sha256", &value) == 0)
        {
            if (manifest.chance_provenance_sha256[0] ||
                copy_hash(manifest.chance_provenance_sha256,
                          sizeof(manifest.chance_provenance_sha256), value,
                          length - (size_t)(value - line)) != 0)
                goto fail;
        }
        else
            goto fail;
    }
    if (ferror(file) || !have_nodes || parsed_nodes != node_count ||
        !have_players || !have_root || root >= node_count ||
        (manifest.version >= 2u && !have_hand_card_count) ||
        !manifest.source_sha256[0] || !manifest.tree_sha256[0] ||
        !manifest.range_provenance_sha256[0] ||
        !manifest.chance_provenance_sha256[0])
        goto fail;
    fclose(file);
    file = NULL;
    free(line);
    line = NULL;
    {
        uint32_t *parents = (uint32_t *)calloc(manifest.node_count,
                                               sizeof(*parents));
        if (!parents)
            goto fail;
        for (size_t i = 0u; i < manifest.node_count; ++i)
        {
            const pe_external_game_manifest_node_t *node = &manifest.nodes[i];
            if (node->kind == MANIFEST_NODE_DECISION &&
                node->actor >= manifest.player_count)
            {
                free(parents);
                goto fail;
            }
            if (i == manifest.root_id && node->id != i)
            {
                free(parents);
                goto fail;
            }
            for (size_t child = 0u; child < node->child_count; ++child)
                if (++parents[node->children[child]] != 1u)
                {
                    free(parents);
                    goto fail;
                }
        }
        for (size_t i = 0u; i < manifest.node_count; ++i)
            if ((i == manifest.root_id && parents[i] != 0u) ||
                (i != manifest.root_id && parents[i] != 1u))
            {
                free(parents);
                goto fail;
            }
        free(parents);
    }
    manifest.game.player_count = manifest.player_count;
    manifest.game.is_terminal = game_is_terminal;
    manifest.game.acting_player = game_acting_player;
    manifest.game.action_count = game_action_count;
    manifest.game.infoset_key = game_infoset_key;
    manifest.game.apply_action = game_apply_action;
    manifest.game.terminal_value = game_terminal_value;
    manifest.game.apply_chance = game_apply_chance;
    manifest.game.chance_outcome_count = game_chance_count;
    *out = manifest;
    out->game.root = &out->nodes[out->root_id];
    out->game.user = out;
    return 0;
fail:
    if (file) fclose(file);
    free(line);
    pe_external_game_manifest_close(&manifest);
    return -1;
}

void pe_external_game_manifest_close(pe_external_game_manifest_t *manifest)
{
    if (!manifest)
        return;
    if (manifest->nodes)
    {
        for (size_t i = 0u; i < manifest->node_count; ++i)
        {
            pe_external_game_manifest_node_t *node = &manifest->nodes[i];
            free(node->children);
            free(node->chance_probabilities);
            if (node->actions)
            {
                for (size_t action = 0u; action < node->child_count; ++action)
                    free(node->actions[action]);
                free(node->actions);
            }
        }
        free(manifest->nodes);
    }
    memset(manifest, 0, sizeof(*manifest));
}

uint64_t pe_external_game_manifest_node_key(const void *state)
{
    const pe_external_game_manifest_node_t *node = state;
    return node && node->kind == MANIFEST_NODE_DECISION ? node->key : 0u;
}

uint8_t pe_external_game_manifest_node_actor(const void *state)
{
    const pe_external_game_manifest_node_t *node = state;
    return node && node->kind == MANIFEST_NODE_DECISION ? node->actor : 0u;
}

int pe_external_game_manifest_node_hand_mask(const void *state,
                                             uint64_t *out_mask)
{
    const pe_external_game_manifest_node_t *node = state;
    if (!node || !out_mask || node->kind != MANIFEST_NODE_DECISION ||
        !node->has_hand_mask)
        return -1;
    *out_mask = node->hand_mask;
    return 0;
}

const char *pe_external_game_manifest_node_context_id(const void *state)
{
    const pe_external_game_manifest_node_t *node = state;
    return node && node->kind == MANIFEST_NODE_DECISION ? node->context_id : NULL;
}

const char *pe_external_game_manifest_node_context_hash(const void *state)
{
    const pe_external_game_manifest_node_t *node = state;
    return node && node->kind == MANIFEST_NODE_DECISION ? node->context_hash : NULL;
}

uint16_t pe_external_game_manifest_node_action_count(const void *state)
{
    return game_action_count(state, NULL);
}

const char *pe_external_game_manifest_node_action(const void *state,
                                                  uint16_t action)
{
    const pe_external_game_manifest_node_t *node = state;
    return node && node->kind == MANIFEST_NODE_DECISION &&
           action < node->child_count ? node->actions[action] : NULL;
}

double pe_external_game_manifest_chance_probability(const void *state,
                                                    uint32_t outcome,
                                                    void *user)
{
    return game_chance_probability(state, outcome, user);
}

