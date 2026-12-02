/* pe_solution_report - aggregate a .pe_sol by optional spot metadata. */

#include <poker_eval/engine/solvers/cfr/mpf_compact_storage.h>
#include <poker_eval/solver/pe_monker.h>
#include <poker_eval/solver/pe_monker_key.h>
#include <poker_eval/solver/pe_monker_strategy.h>
#include <poker_eval/solver/pe_strategy_analysis.h>

#include <errno.h>
#include <inttypes.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../src/solver/domain/finite_double.h"

#if defined(_WIN32) && defined(_MSC_VER)
#define strtok_r strtok_s
#endif

#define PE_REPORT_MAX_ACTIONS 256
#define PE_REPORT_MAX_GROUPS 16384
#define PE_REPORT_MAX_CONTEXTS 16384
#define PE_REPORT_MAX_METADATA_ROWS 262144u
#define PE_REPORT_MAX_STRATEGY_ROWS 5000000u
#define PE_REPORT_ACTION_SPEC_BYTES 512
#define PE_REPORT_ACTION_NAME_BYTES 64
#define PE_REPORT_GROUP_NAME_BYTES 1024

typedef struct {
    uint64_t key;
    char street[32];
    char board[64];
    char flop[64];
    char runout[64];
    char context_id[128];
    char policy_hash[96];
    char tree_hash[96];
    double weight;
    char *action_spec;
} metadata_row_t;

typedef struct {
    pe_strategy_context_v1_t value;
} context_row_t;

typedef struct {
    char name[PE_REPORT_GROUP_NAME_BYTES];
    size_t infosets;
    size_t strategy_rows_expected;
    size_t strategy_rows_available;
    double weight;
    double actions[PE_REPORT_MAX_ACTIONS];
    int action_count;
    int action_semantics_known;
    char action_descriptors[PE_REPORT_ACTION_SPEC_BYTES];
    char context_id[128];
    char policy_hash[96];
    char tree_hash[96];
    int has_context;
    pe_strategy_context_v1_t context;
    /* 0: supplied metadata, 1: unverified unit fallback, 2: Monker class count. */
    int weight_source;
    size_t missing_strategy_rows;
} report_group_t;

static void usage(const char *program)
{
    fprintf(stderr,
            "Usage: %s --solution FILE [--metadata CSV] [--contexts CSV] [--json FILE] [--html FILE]\n"
            "       %s --monker-tree TREE --monker-mkr MKR [--entry NAME]\n"
            "       %s --decode-key HEX [--packed-board-shift N --packed-board-cards N]\n"
            "Metadata CSV columns: key,street,board,weight[,flop,runout,actions,context_id,policy_hash,tree_hash]\n"
            "Versioned decision contexts: --contexts FILE (pe-strategy-context/v1)\n"
            "Use canonical action descriptors separated by | (e.g. fold|call|raise_to:6bb).\n"
            "Use context_id only for an immutable full decision-context identity.\n"
            "Without context_id, native infosets are reported separately by key.\n"
            "Aggregation: --aggregate board|flop|runout (default board)\n",
            program, program, program);
}

static void trim(char *text)
{
    char *start = text;
    char *end;
    while (*start == ' ' || *start == '\t' || *start == '\r' || *start == '\n')
        ++start;
    if (start != text)
        memmove(text, start, strlen(start) + 1u);
    end = text + strlen(text);
    while (end > text && (end[-1] == ' ' || end[-1] == '\t' ||
                          end[-1] == '\r' || end[-1] == '\n'))
        *--end = '\0';
}

static int valid_identity_token(const char *text);

static int compare_metadata_keys(const void *left, const void *right)
{
    const metadata_row_t *a = (const metadata_row_t *)left;
    const metadata_row_t *b = (const metadata_row_t *)right;
    return a->key < b->key ? -1 : (a->key > b->key ? 1 : 0);
}

static int load_metadata(const char *path, metadata_row_t **out, size_t *count)
{
    FILE *file;
    metadata_row_t *rows = NULL;
    size_t used = 0u, capacity = 0u;
    char line[1024u];
    if (!path) { *out = NULL; *count = 0u; return 0; }
    file = fopen(path, "r");
    if (!file) return -1;
    while (fgets(line, sizeof(line), file))
    {
        char *fields[10] = {0};
        int n = 0;
        if (!strchr(line, '\n') && !feof(file))
        {
            for (size_t i = 0u; i < used; ++i)
                free(rows[i].action_spec);
            free(rows);
            fclose(file);
            return -1;
        }
        trim(line);
        if (!line[0] || line[0] == '#') continue;
        fields[n++] = line;
        for (char *cursor = line; *cursor && n < 10; ++cursor)
            if (*cursor == ',')
            {
                *cursor = '\0';
                fields[n++] = cursor + 1;
            }
        if (n == 10 && strchr(fields[9], ',') != NULL)
        {
            for (size_t i = 0u; i < used; ++i)
                free(rows[i].action_spec);
            free(rows);
            fclose(file);
            return -1;
        }
        if (strcmp(fields[0], "key") == 0) continue;
        if (n < 4)
        {
            for (size_t i = 0u; i < used; ++i)
                free(rows[i].action_spec);
            free(rows);
            fclose(file);
            return -1;
        }
        if (used == capacity)
        {
            size_t next = capacity ? capacity * 2u : 64u;
            metadata_row_t *grown;
            if (used == PE_REPORT_MAX_METADATA_ROWS)
            {
                for (size_t i = 0u; i < used; ++i)
                    free(rows[i].action_spec);
                free(rows);
                fclose(file);
                errno = E2BIG;
                return -1;
            }
            if (next > PE_REPORT_MAX_METADATA_ROWS)
                next = PE_REPORT_MAX_METADATA_ROWS;
            grown = (metadata_row_t *)realloc(rows, next * sizeof(*rows));
            if (!grown)
            {
                for (size_t i = 0u; i < used; ++i)
                    free(rows[i].action_spec);
                free(rows);
                fclose(file);
                return -1;
            }
            rows = grown; capacity = next;
        }
        memset(&rows[used], 0, sizeof(rows[used]));
        {
            char *end = NULL;
            errno = 0;
            rows[used].key = strtoull(fields[0], &end, 0);
            if (errno == ERANGE || end == fields[0] || *end != '\0' ||
                fields[0][0] == '-')
            {
                for (size_t i = 0u; i < used; ++i)
                    free(rows[i].action_spec);
                free(rows);
                fclose(file);
                return -1;
            }
        }
        if (strlen(fields[1]) >= sizeof(rows[used].street) ||
            strlen(fields[2]) >= sizeof(rows[used].board) ||
            (n >= 5 && strlen(fields[4]) >= sizeof(rows[used].flop)) ||
            (n >= 6 && strlen(fields[5]) >= sizeof(rows[used].runout)))
        {
            for (size_t i = 0u; i < used; ++i)
                free(rows[i].action_spec);
            free(rows);
            fclose(file);
            return -1;
        }
        snprintf(rows[used].street, sizeof(rows[used].street), "%s", fields[1]);
        snprintf(rows[used].board, sizeof(rows[used].board), "%s", fields[2]);
        if (n >= 5) snprintf(rows[used].flop, sizeof(rows[used].flop), "%s", fields[4]);
        if (n >= 6) snprintf(rows[used].runout, sizeof(rows[used].runout), "%s", fields[5]);
        if (n >= 7 && fields[6][0])
        {
            size_t action_spec_size = strlen(fields[6]);
            if (action_spec_size >= PE_REPORT_ACTION_SPEC_BYTES)
            {
                for (size_t i = 0u; i < used; ++i)
                    free(rows[i].action_spec);
                free(rows);
                fclose(file);
                return -1;
            }
            rows[used].action_spec = (char *)malloc(action_spec_size + 1u);
            if (!rows[used].action_spec)
            {
                for (size_t i = 0u; i < used; ++i)
                    free(rows[i].action_spec);
                free(rows);
                fclose(file);
                return -1;
            }
            memcpy(rows[used].action_spec, fields[6], action_spec_size + 1u);
        }
        if (n >= 8) snprintf(rows[used].context_id, sizeof(rows[used].context_id), "%s", fields[7]);
        if (n >= 9) snprintf(rows[used].policy_hash, sizeof(rows[used].policy_hash), "%s", fields[8]);
        if (n >= 10) snprintf(rows[used].tree_hash, sizeof(rows[used].tree_hash), "%s", fields[9]);
        if ((n >= 8 && strlen(fields[7]) >= sizeof(rows[used].context_id)) ||
            (n >= 9 && strlen(fields[8]) >= sizeof(rows[used].policy_hash)) ||
            (n >= 10 && strlen(fields[9]) >= sizeof(rows[used].tree_hash)))
        {
            free(rows[used].action_spec);
            for (size_t i = 0u; i < used; ++i)
                free(rows[i].action_spec);
            free(rows);
            fclose(file);
            return -1;
        }
        if ((n >= 8 && fields[7][0] && !valid_identity_token(fields[7])) ||
            (n >= 9 && fields[8][0] && !valid_identity_token(fields[8])) ||
            (n >= 10 && fields[9][0] && !valid_identity_token(fields[9])))
        {
            free(rows[used].action_spec);
            for (size_t i = 0u; i < used; ++i)
                free(rows[i].action_spec);
            free(rows);
            fclose(file);
            return -1;
        }
        {
            char *end = NULL;
            rows[used].weight = strtod(fields[3], &end);
            if (end == fields[3] || *end != '\0' ||
                !pe_finite_double(rows[used].weight) ||
                rows[used].weight < 0.0)
            {
                free(rows[used].action_spec);
                for (size_t i = 0u; i < used; ++i)
                    free(rows[i].action_spec);
                free(rows);
                fclose(file);
                return -1;
            }
        }
        ++used;
    }
    if (ferror(file))
    {
        for (size_t i = 0u; i < used; ++i)
            free(rows[i].action_spec);
        free(rows);
        fclose(file);
        return -1;
    }
    fclose(file);
    if (used > 1u)
        qsort(rows, used, sizeof(*rows), compare_metadata_keys);
    for (size_t i = 1u; i < used; ++i)
        if (rows[i - 1u].key == rows[i].key)
        {
            for (size_t j = 0u; j < used; ++j)
                free(rows[j].action_spec);
            free(rows);
            return -1;
        }
    *out = rows;
    *count = used;
    return 0;
}

static int parse_u32_field(const char *text, uint32_t *out)
{
    char *end = NULL;
    unsigned long long value;
    errno = 0;
    value = strtoull(text, &end, 0);
    if (errno == ERANGE || end == text || *end != '\0' || text[0] == '-' ||
        value > UINT32_MAX)
        return -1;
    *out = (uint32_t)value;
    return 0;
}

static int parse_u64_field(const char *text, uint64_t *out)
{
    char *end = NULL;
    unsigned long long value;
    errno = 0;
    value = strtoull(text, &end, 0);
    if (errno == ERANGE || end == text || *end != '\0' || text[0] == '-')
        return -1;
    *out = (uint64_t)value;
    return 0;
}

static int copy_context_hash(char destination[PE_STRATEGY_CONTEXT_HASH_BYTES],
                             const char *source)
{
    size_t length = strlen(source);
    if (length >= PE_STRATEGY_CONTEXT_HASH_BYTES)
        return -1;
    memcpy(destination, source, length + 1u);
    return 0;
}

static int compare_context_rows(const void *left, const void *right)
{
    const context_row_t *a = (const context_row_t *)left;
    const context_row_t *b = (const context_row_t *)right;
    return strcmp(a->value.decision_context_hash,
                  b->value.decision_context_hash);
}

static int load_contexts(const char *path, context_row_t **out, size_t *count)
{
    static const char columns[] =
        "decision_context_hash,game_id,variant_id,deck_card_count,street_id,"
        "acting_seat,seat_count,board_card_count,board_mask,legal_action_count,"
        "canonical_game_hash,game_tree_hash,frozen_policy_hash,"
        "ordered_history_hash,seat_state_hash,pot_commitments_stacks_hash,"
        "rules_hash,payoff_hash,rake_hash,antes_hash,legal_actions_hash,"
        "range_provenance_hash,chance_provenance_hash";
    FILE *file;
    context_row_t *rows = NULL;
    size_t used = 0u, capacity = 0u;
    size_t line_number = 0u;
    char line[4096u];
    int header_state = 0;
    *out = NULL;
    *count = 0u;
    file = fopen(path, "r");
    if (!file)
        return -1;
    while (fgets(line, sizeof(line), file))
    {
        char *fields[23] = {0};
        int n = 0;
        ++line_number;
        if (!strchr(line, '\n') && !feof(file))
            goto fail;
        trim(line);
        if (!line[0] || line[0] == '#')
            continue;
        if (header_state == 0)
        {
            if (strcmp(line, "schema,pe-strategy-context/v1") != 0)
                goto fail;
            header_state = 1;
            continue;
        }
        if (header_state == 1)
        {
            if (strcmp(line, columns) != 0)
                goto fail;
            header_state = 2;
            continue;
        }
        fields[n++] = line;
        for (char *cursor = line; *cursor && n < 23; ++cursor)
            if (*cursor == ',')
            {
                *cursor = '\0';
                fields[n++] = cursor + 1;
            }
        if (n != 23 || strchr(fields[22], ',') != NULL)
            goto fail;
        if (used == PE_REPORT_MAX_CONTEXTS)
        {
            errno = E2BIG;
            goto fail;
        }
        if (used == capacity)
        {
            size_t next = capacity ? capacity * 2u : 32u;
            context_row_t *grown;
            if (next > PE_REPORT_MAX_CONTEXTS)
                next = PE_REPORT_MAX_CONTEXTS;
            grown = (context_row_t *)realloc(rows, next * sizeof(*rows));
            if (!grown)
                goto fail;
            rows = grown;
            capacity = next;
        }
        memset(&rows[used], 0, sizeof(rows[used]));
        rows[used].value.version = PE_STRATEGY_CONTEXT_VERSION_1;
        if (parse_u32_field(fields[1], &rows[used].value.game_id) != 0 ||
            parse_u32_field(fields[2], &rows[used].value.variant_id) != 0 ||
            parse_u32_field(fields[3], &rows[used].value.deck_card_count) != 0 ||
            parse_u32_field(fields[4], &rows[used].value.street_id) != 0 ||
            parse_u32_field(fields[5], &rows[used].value.acting_seat) != 0 ||
            parse_u32_field(fields[6], &rows[used].value.seat_count) != 0 ||
            parse_u32_field(fields[7], &rows[used].value.board_card_count) != 0 ||
            parse_u64_field(fields[8], &rows[used].value.board_mask) != 0 ||
            parse_u32_field(fields[9], &rows[used].value.legal_action_count) != 0)
            goto fail;
        {
            char *hashes[] = {
                rows[used].value.decision_context_hash,
                rows[used].value.canonical_game_hash,
                rows[used].value.game_tree_hash,
                rows[used].value.frozen_policy_hash,
                rows[used].value.ordered_history_hash,
                rows[used].value.seat_state_hash,
                rows[used].value.pot_commitments_stacks_hash,
                rows[used].value.rules_hash,
                rows[used].value.payoff_hash,
                rows[used].value.rake_hash,
                rows[used].value.antes_hash,
                rows[used].value.legal_actions_hash,
                rows[used].value.range_provenance_hash,
                rows[used].value.chance_provenance_hash};
            const size_t field_index[] = {
                0u, 10u, 11u, 12u, 13u, 14u, 15u,
                16u, 17u, 18u, 19u, 20u, 21u, 22u};
            for (size_t h = 0u; h < sizeof(field_index) / sizeof(field_index[0]); ++h)
                if (copy_context_hash(hashes[h], fields[field_index[h]]) != 0)
                    goto fail;
        }
        if (!pe_strategy_context_v1_is_complete(&rows[used].value))
            goto fail;
        ++used;
    }
    if (ferror(file) || header_state != 2 || used == 0u)
        goto fail;
    fclose(file);
    if (used > 1u)
        qsort(rows, used, sizeof(*rows), compare_context_rows);
    for (size_t i = 1u; i < used; ++i)
        if (strcmp(rows[i - 1u].value.decision_context_hash,
                   rows[i].value.decision_context_hash) == 0)
        {
            free(rows);
            return -1;
        }
    *out = rows;
    *count = used;
    return 0;
fail:
    fprintf(stderr, "Invalid strategy context sidecar at line %zu\n", line_number);
    free(rows);
    fclose(file);
    return -1;
}

static const pe_strategy_context_v1_t *find_context(
    const context_row_t *rows, size_t count, const char *decision_context_hash)
{
    size_t lo = 0u, hi = count;
    if (!rows || !decision_context_hash || !decision_context_hash[0])
        return NULL;
    while (lo < hi)
    {
        size_t mid = lo + (hi - lo) / 2u;
        int comparison = strcmp(rows[mid].value.decision_context_hash,
                                decision_context_hash);
        if (comparison < 0)
            lo = mid + 1u;
        else
            hi = mid;
    }
    return lo < count && strcmp(rows[lo].value.decision_context_hash,
                                decision_context_hash) == 0
        ? &rows[lo].value : NULL;
}

static void free_metadata(metadata_row_t *rows, size_t count)
{
    if (!rows)
        return;
    for (size_t i = 0u; i < count; ++i)
        free(rows[i].action_spec);
    free(rows);
}

/* Parse the serialized list, then delegate action semantics and positional
 * alignment to the solver domain contract. */
static int canonicalize_action_spec(const char *spec, int action_count,
                                    char names[PE_REPORT_MAX_ACTIONS]
                                                 [PE_REPORT_ACTION_NAME_BYTES],
                                    int out_index[PE_REPORT_MAX_ACTIONS],
                                    char canonical[PE_REPORT_ACTION_SPEC_BYTES])
{
    char copy[PE_REPORT_ACTION_SPEC_BYTES];
    char *save = NULL;
    char *token;
    const char *source[PE_REPORT_MAX_ACTIONS];
    size_t count = 0u;
    size_t written = 0u;
    pe_strategy_action_vocabulary_t vocabulary;

    if (!spec || action_count <= 0 || action_count > PE_REPORT_MAX_ACTIONS)
        return -1;
    if (spec[0] == '|' || spec[strlen(spec) - 1u] == '|' || strstr(spec, "||"))
        return -1;
    snprintf(copy, sizeof(copy), "%s", spec);
    token = strtok_r(copy, "|", &save);
    while (token)
    {
        if (count >= (size_t)action_count ||
            strlen(token) >= PE_REPORT_ACTION_NAME_BYTES)
            return -1;
        snprintf(names[count], PE_REPORT_ACTION_NAME_BYTES, "%s", token);
        source[count] = names[count];
        ++count;
        token = strtok_r(NULL, "|", &save);
    }
    if (count != (size_t)action_count ||
        pe_strategy_action_vocabulary_canonicalize(source, count,
                                                    &vocabulary) !=
            PE_STRATEGY_ACTION_OK)
        return -1;
    canonical[0] = '\0';
    for (size_t i = 0u; i < count; ++i)
    {
        size_t length = strlen(vocabulary.descriptors[i]);
        if (i != 0)
        {
            if (written + 1u >= PE_REPORT_ACTION_SPEC_BYTES)
                return -1;
            canonical[written++] = '|';
        }
        if (length >= PE_REPORT_ACTION_SPEC_BYTES - written)
            return -1;
        memcpy(canonical + written, vocabulary.descriptors[i], length);
        written += length;
        canonical[written] = '\0';
    }
    for (size_t i = 0u; i < count; ++i)
        out_index[i] = (int)vocabulary.source_to_canonical[i];
    return 0;
}

static const metadata_row_t *find_metadata(const metadata_row_t *rows,
                                           size_t count, uint64_t key)
{
    size_t lo = 0u, hi = count;
    while (lo < hi)
    {
        size_t mid = lo + (hi - lo) / 2u;
        if (rows[mid].key < key)
            lo = mid + 1u;
        else
            hi = mid;
    }
    return lo < count && rows[lo].key == key ? &rows[lo] : NULL;
}

static int valid_identity_token(const char *text)
{
    if (!text || !text[0])
        return 0;
    for (; *text; ++text)
        if (!((*text >= 'a' && *text <= 'z') ||
              (*text >= 'A' && *text <= 'Z') ||
              (*text >= '0' && *text <= '9')) &&
            !strchr("_:-+./", *text))
            return 0;
    return 1;
}

static report_group_t *find_group(report_group_t *groups, size_t *count,
                                  const char *name)
{
    for (size_t i = 0u; i < *count; ++i)
        if (strcmp(groups[i].name, name) == 0) return &groups[i];
    if (*count >= PE_REPORT_MAX_GROUPS) return NULL;
    snprintf(groups[*count].name, sizeof(groups[*count].name), "%s", name);
    return &groups[(*count)++];
}

static void json_string(FILE *out, const char *text)
{
    fputc('"', out);
    for (; *text; ++text)
    {
        if (*text == '"' || *text == '\\') fputc('\\', out);
        if ((unsigned char)*text < 0x20u)
            fprintf(out, "\\u%04x", (unsigned char)*text);
        else
            fputc(*text, out);
    }
    fputc('"', out);
}

static void html_string(FILE *out, const char *text)
{
    for (; *text; ++text)
    {
        switch (*text)
        {
        case '&': fputs("&amp;", out); break;
        case '<': fputs("&lt;", out); break;
        case '>': fputs("&gt;", out); break;
        case '"': fputs("&quot;", out); break;
        case '\'': fputs("&#39;", out); break;
        default: fputc(*text, out); break;
        }
    }
}

static void write_context_json(FILE *out,
                               const pe_strategy_context_v1_t *context)
{
    fprintf(out,
            "{\"schema\":\"pe-strategy-context/v1\",\"decision_context_hash\":");
    json_string(out, context->decision_context_hash);
    fprintf(out,
            ",\"game_id\":%" PRIu32 ",\"variant_id\":%" PRIu32
            ",\"deck_card_count\":%" PRIu32 ",\"street_id\":%" PRIu32
            ",\"acting_seat\":%" PRIu32 ",\"seat_count\":%" PRIu32
            ",\"board_card_count\":%" PRIu32 ",\"board_mask\":\"0x%016"
            PRIx64 "\",\"legal_action_count\":%" PRIu32 ",\"hashes\":{",
            context->game_id, context->variant_id, context->deck_card_count,
            context->street_id, context->acting_seat, context->seat_count,
            context->board_card_count, context->board_mask,
            context->legal_action_count);
    fputs("\"canonical_game\":", out);
    json_string(out, context->canonical_game_hash);
    fputs(",\"game_tree\":", out);
    json_string(out, context->game_tree_hash);
    fputs(",\"frozen_policy\":", out);
    json_string(out, context->frozen_policy_hash);
    fputs(",\"ordered_history\":", out);
    json_string(out, context->ordered_history_hash);
    fputs(",\"seat_state\":", out);
    json_string(out, context->seat_state_hash);
    fputs(",\"pot_commitments_stacks\":", out);
    json_string(out, context->pot_commitments_stacks_hash);
    fputs(",\"rules\":", out);
    json_string(out, context->rules_hash);
    fputs(",\"payoff\":", out);
    json_string(out, context->payoff_hash);
    fputs(",\"rake\":", out);
    json_string(out, context->rake_hash);
    fputs(",\"antes\":", out);
    json_string(out, context->antes_hash);
    fputs(",\"legal_actions\":", out);
    json_string(out, context->legal_actions_hash);
    fputs(",\"range_provenance\":", out);
    json_string(out, context->range_provenance_hash);
    fputs(",\"chance_provenance\":", out);
    json_string(out, context->chance_provenance_hash);
    fputs("}}", out);
}

static void write_json(FILE *out, const report_group_t *groups, size_t count,
                       const char *aggregation)
{
    fputs("{\"schema\":\"pe-solution-report/v4\",\"aggregation\":", out);
    json_string(out, aggregation);
    fputs(",\"groups\":[", out);
    for (size_t i = 0u; i < count; ++i)
    {
        const report_group_t *g = &groups[i];
        double entropy = 0.0;
        if (g->weight > 0.0)
            for (int a = 0; a < g->action_count; ++a)
            {
                double p = g->actions[a] / g->weight;
                if (p > 0.0) entropy -= p * (log(p) / log(2.0));
            }
        if (i) fputc(',', out);
        fprintf(out, "{\"group\":"); json_string(out, g->name);
        fprintf(out, ",\"infosets\":%zu,\"strategy_rows_expected\":%zu,"
                     "\"strategy_rows_available\":%zu,\"weight\":%.12g,"
                     "\"entropy_bits\":%.12g,\"action_semantics_known\":%s,"
                     "\"weight_source\":\"%s\",\"missing_strategy_rows\":%zu,"
                     "\"context_identity_status\":\"%s\","
                     "\"conditional_action_ev_available\":false,\"context_id\":",
                g->infosets, g->strategy_rows_expected,
                g->strategy_rows_available, g->weight, entropy,
                g->action_semantics_known ? "true" : "false",
                g->weight_source == 1 ? "unit_fallback_unverified" :
                    (g->weight_source == 2 ? "monker_hand_class_unit_weight_unverified" :
                                             "metadata_weight_unverified"),
                g->missing_strategy_rows,
                g->has_context ? "complete_references_unverified" :
                (g->context_id[0] && g->policy_hash[0] && g->tree_hash[0]
                    ? "external_id_unverified" : "incomplete"));
        if (g->has_context)
            json_string(out, g->context.decision_context_hash);
        else if (g->context_id[0])
            json_string(out, g->context_id);
        else
            fputs("null", out);
        fputs(",\"decision_context\":", out);
        if (g->has_context)
            write_context_json(out, &g->context);
        else
            fputs("null", out);
        fputs(",\"policy_hash\":", out);
        if (g->policy_hash[0]) json_string(out, g->policy_hash);
        else fputs("null", out);
        fputs(",\"tree_hash\":", out);
        if (g->tree_hash[0]) json_string(out, g->tree_hash);
        else fputs("null", out);
        fputs(",\"action_descriptors\":", out);
        if (g->action_semantics_known)
        {
            char descriptors[PE_REPORT_ACTION_SPEC_BYTES];
            char *save = NULL;
            char *token;
            snprintf(descriptors, sizeof(descriptors), "%s",
                     g->action_descriptors);
            fputc('[', out);
            token = strtok_r(descriptors, "|", &save);
            while (token)
            {
                if (token != descriptors)
                    fputc(',', out);
                json_string(out, token);
                token = strtok_r(NULL, "|", &save);
            }
            fputc(']', out);
        }
        else
            fputs("null", out);
        fputs(",\"action_frequency\":[", out);
        for (int a = 0; a < g->action_count; ++a)
        {
            if (a) fputc(',', out);
            fprintf(out, "%.12g",
                    g->weight > 0.0 ? g->actions[a] / g->weight : 0.0);
        }
        fputs("]}", out);
    }
    fputs("]}\n", out);
}

static void write_html(FILE *out, const report_group_t *groups, size_t count,
                       const char *aggregation)
{
    fputs("<!doctype html><meta charset=\"utf-8\"><title>poker-eval solution report</title>"
          "<style>body{font:15px system-ui;margin:2rem}table{border-collapse:collapse}"
          "td,th{border:1px solid #ccc;padding:.45rem}.bar{display:inline-block;"
          "height:1rem;background:#3b82f6;margin-right:2px;vertical-align:middle}</style>"
          "<h1>Solution report</h1><p>Aggregation: <code>", out);
    fputs(aggregation, out);
    fputs("</code></p><label>Filter <input id=\"filter\" placeholder=\"flop, street, node...\"></label>"
          "<table id=\"report\"><thead><tr><th>Group</th><th>Infosets</th>"
          "<th>Rows available / expected</th><th>Rows missing</th>"
          "<th>Entropy</th><th>Action frequencies</th></tr></thead><tbody>", out);
    for (size_t i = 0u; i < count; ++i)
    {
        const report_group_t *g = &groups[i];
        double entropy = 0.0;
        char descriptors[PE_REPORT_ACTION_SPEC_BYTES];
        char *descriptor_save = NULL;
        char *descriptor = NULL;
        if (g->action_semantics_known)
        {
            snprintf(descriptors, sizeof(descriptors), "%s",
                     g->action_descriptors);
            descriptor = strtok_r(descriptors, "|", &descriptor_save);
        }
        fprintf(out, "<tr><td>");
        html_string(out, g->name);
        fprintf(out, "</td><td>%zu</td><td>%zu / %zu</td><td>%zu</td><td>",
                g->infosets, g->strategy_rows_available,
                g->strategy_rows_expected, g->missing_strategy_rows);
        if (g->weight > 0.0)
            for (int a = 0; a < g->action_count; ++a)
            {
                double p = g->actions[a] / g->weight;
                if (p > 0.0) entropy -= p * (log(p) / log(2.0));
            }
        fprintf(out, "%.4f</td><td>", entropy);
        for (int a = 0; a < g->action_count; ++a)
        {
            double p = g->weight > 0.0 ? g->actions[a] / g->weight : 0.0;
            const char *label = descriptor ? descriptor : "action index";
            fprintf(out, "<span class=bar style=\"width:%.1fpx\" title=\"%s %.2f%%\"></span>",
                    p * 160.0,
                    label,
                    p * 100.0);
            if (descriptor)
                descriptor = strtok_r(NULL, "|", &descriptor_save);
        }
        fputs("</td></tr>", out);
    }
    fputs("</tbody></table><script>const q=document.getElementById('filter');"
          "q.addEventListener('input',()=>{const s=q.value.toLowerCase();"
          "document.querySelectorAll('#report tbody tr').forEach(r=>r.hidden="
          "!r.textContent.toLowerCase().includes(s));});</script>", out);
}

static const char *street_name(mpf_street_t street)
{
    switch (street)
    {
    case MPF_STREET_PREFLOP: return "preflop";
    case MPF_STREET_FLOP: return "flop";
    case MPF_STREET_TURN: return "turn";
    case MPF_STREET_RIVER: return "river";
    case MPF_STREET_SHOWDOWN: return "showdown";
    default: return "unknown";
    }
}

static const char *find_strategy_entry(const pe_monker_mkr_t *archive)
{
    const char *found = NULL;
    if (!archive) return NULL;
    for (size_t i = 0u; i < archive->count; ++i)
        if (strstr(archive->entries[i].name, "storedstrategy") != NULL)
        {
            if (found != NULL)
                return NULL;
            found = archive->entries[i].name;
        }
    return found;
}

static int load_monker_groups(const char *tree_path, const char *mkr_path,
                              const char *entry_name,
                              report_group_t *groups, size_t *group_count)
{
    mpf_tree_def_t *tree = NULL;
    pe_monker_mkr_t archive;
    pe_monker_mkr_strategy_t strategy;
    pe_monker_classes_t *classes = NULL;
    pe_monker_strategy_t *view = NULL;
    uint32_t class_count = 0u;
    size_t rows_expected = 0u;
    const char *selected_entry = entry_name;
    pe_monker_status_t tree_status;
    pe_monker_mkr_status_t mkr_status;
    int result = -1;
    memset(&archive, 0, sizeof(archive));
    memset(&strategy, 0, sizeof(strategy));
    tree_status = pe_monker_tree_load(tree_path, &tree);
    if (tree_status != PE_MONKER_OK || !tree)
        return -1;
    mkr_status = pe_monker_mkr_read(mkr_path, &archive);
    if (mkr_status != PE_MONKER_MKR_OK)
        goto cleanup;
    if (!selected_entry) selected_entry = find_strategy_entry(&archive);
    if (!selected_entry || pe_monker_mkr_read_strategy(
            &archive, selected_entry, &strategy) != PE_MONKER_MKR_OK)
        goto cleanup;
    if (pe_monker_classes_create(&classes) != PE_MONKER_OK || !classes ||
        pe_monker_strategy_open(tree, &strategy, classes, &view) != PE_MONKER_OK ||
        !view)
        goto cleanup;
    class_count = pe_monker_strategy_class_count(view);
    if (class_count == 0u)
    {
        errno = EINVAL;
        goto cleanup;
    }

    /* Report the frozen Monker policy through the strict adapter. It validates
     * node/slot coverage and normalizes quantized bytes. All-zero class rows
     * are counted as missing; the adapter's compatibility uniform fallback is
     * never included in the observed-policy aggregate. */
    for (int32_t node_index = 0; node_index < tree->node_count; ++node_index)
    {
        mpf_tree_node_t *node;
        report_group_t *group;
        char name[100];
        int name_length;
        node = &tree->nodes[node_index];
        if (node->action_count <= 0)
            continue;
        if ((size_t)class_count > PE_REPORT_MAX_STRATEGY_ROWS - rows_expected)
        {
            errno = E2BIG;
            goto cleanup;
        }
        rows_expected += (size_t)class_count;
        name_length = snprintf(name, sizeof(name), "%s/%s",
                               street_name(node->street),
                               node->id ? node->id : "node");
        if (name_length < 0 || (size_t)name_length >= sizeof(name))
        {
            errno = EINVAL;
            goto cleanup;
        }
        group = find_group(groups, group_count, name);
        if (!group)
        {
            errno = E2BIG;
            goto cleanup;
        }
        if (node->action_count > PE_REPORT_MAX_ACTIONS)
        {
            errno = E2BIG;
            goto cleanup;
        }
        group->action_count = node->action_count;
        group->strategy_rows_expected += (size_t)class_count;
        group->weight_source = 2;
        for (uint32_t class_index = 0u; class_index < class_count; ++class_index)
        {
            int cards[4];
            int specified = 0;
            uint16_t action_count = 0u;
            double probs[PE_REPORT_MAX_ACTIONS];
            if (pe_monker_class_representative(classes, class_index, cards) !=
                    PE_MONKER_OK ||
                pe_monker_strategy_probs(view, node_index, cards, probs,
                                         PE_REPORT_MAX_ACTIONS, &action_count,
                                         &specified) != PE_MONKER_OK ||
                action_count != (uint16_t)node->action_count)
            {
                errno = EINVAL;
                goto cleanup;
            }
            if (!specified)
            {
                group->missing_strategy_rows++;
                continue;
            }
            group->infosets++;
            group->strategy_rows_available++;
            group->weight += 1.0;
            for (int action = 0; action < node->action_count; ++action)
                group->actions[action] += probs[action];
        }
    }

    result = *group_count > 0u ? 0 : -1;
cleanup:
    pe_monker_strategy_close(view);
    pe_monker_classes_destroy(classes);
    pe_monker_mkr_strategy_free(&strategy);
    pe_monker_mkr_free(&archive);
    mpf_tree_free(tree);
    return result;
}

int main(int argc, char **argv)
{
    const char *solution = NULL, *metadata_path = NULL, *contexts_path = NULL;
    const char *json_path = NULL, *html_path = NULL;
    const char *monker_tree = NULL, *monker_mkr = NULL, *monker_entry = NULL;
    const char *decode_key_text = NULL;
    const char *aggregation = "board";
    unsigned packed_shift = 0u, packed_cards = 0u;
    int packed_layout = 0;
    metadata_row_t *metadata = NULL;
    context_row_t *contexts = NULL;
    report_group_t *groups;
    size_t metadata_count = 0u, group_count = 0u;
    size_t context_count = 0u;
    pe_sol_mmap_t *view = NULL;
    FILE *out;
    for (int i = 1; i < argc; ++i)
    {
        if (strcmp(argv[i], "--solution") == 0 && i + 1 < argc) solution = argv[++i];
        else if (strcmp(argv[i], "--metadata") == 0 && i + 1 < argc) metadata_path = argv[++i];
        else if (strcmp(argv[i], "--contexts") == 0 && i + 1 < argc) contexts_path = argv[++i];
        else if (strcmp(argv[i], "--json") == 0 && i + 1 < argc) json_path = argv[++i];
        else if (strcmp(argv[i], "--html") == 0 && i + 1 < argc) html_path = argv[++i];
        else if (strcmp(argv[i], "--monker-tree") == 0 && i + 1 < argc) monker_tree = argv[++i];
        else if (strcmp(argv[i], "--monker-mkr") == 0 && i + 1 < argc) monker_mkr = argv[++i];
        else if (strcmp(argv[i], "--entry") == 0 && i + 1 < argc) monker_entry = argv[++i];
        else if (strcmp(argv[i], "--aggregate") == 0 && i + 1 < argc)
            aggregation = argv[++i];
        else if (strcmp(argv[i], "--decode-key") == 0 && i + 1 < argc) decode_key_text = argv[++i];
        else if (strcmp(argv[i], "--packed-board-shift") == 0 && i + 1 < argc)
        {
            packed_shift = (unsigned)strtoul(argv[++i], NULL, 0);
            packed_layout = 1;
        }
        else if (strcmp(argv[i], "--packed-board-cards") == 0 && i + 1 < argc)
        {
            packed_cards = (unsigned)strtoul(argv[++i], NULL, 0);
            packed_layout = 1;
        }
        else { usage(argv[0]); return 2; }
    }
    if (strcmp(aggregation, "board") != 0 && strcmp(aggregation, "flop") != 0 &&
        strcmp(aggregation, "runout") != 0)
    {
        usage(argv[0]);
        return 2;
    }
    if (decode_key_text)
    {
        uint64_t key = strtoull(decode_key_text, NULL, 0);
        mask_t board = MASK_EMPTY;
        pe_monker_key_status_t status = packed_layout
            ? pe_monker_key_decode_packed_board(key, packed_shift, packed_cards, &board)
            : pe_monker_key_decode_board(key, &board);
        if (status == PE_MONKER_KEY_OK)
        {
            fputs("{\"schema\":\"pe-monker-key/v1\",\"key\":\"", stdout);
            fputs(decode_key_text, stdout);
            printf("\",\"decodable\":true,\"board_mask\":\"0x%016" PRIx64
                   "\",\"status\":\"%s\"}\n", (uint64_t)board,
                   pe_monker_key_status_string(status));
        }
        else
        {
            fputs("{\"schema\":\"pe-monker-key/v1\",\"key\":\"", stdout);
            fputs(decode_key_text, stdout);
            printf("\",\"decodable\":false,\"board_mask\":null,"
                   "\"status\":\"%s\"}\n",
                   pe_monker_key_status_string(status));
        }
        return status == PE_MONKER_KEY_OK ? 0 : 1;
    }
    if ((!solution && (!monker_tree || !monker_mkr)) ||
        (solution && (monker_tree || monker_mkr)) ||
        (contexts_path && (!solution || !metadata_path)) ||
        (solution && load_metadata(metadata_path, &metadata, &metadata_count) != 0))
    {
        fprintf(stderr, "Use --solution FILE or --monker-tree FILE --monker-mkr FILE\n");
        free_metadata(metadata, metadata_count); return 1;
    }
    if (contexts_path && load_contexts(contexts_path, &contexts, &context_count) != 0)
    {
        fprintf(stderr, "Invalid or unsupported --contexts sidecar\n");
        free_metadata(metadata, metadata_count);
        return 1;
    }
    groups = (report_group_t *)calloc(PE_REPORT_MAX_GROUPS, sizeof(*groups));
    if (!groups)
    {
        free(contexts);
        free_metadata(metadata, metadata_count);
        return 1;
    }
    if (monker_tree)
    {
        errno = 0;
        if (load_monker_groups(monker_tree, monker_mkr, monker_entry,
                               groups, &group_count) != 0)
        {
            fprintf(stderr, errno == E2BIG
                                ? "pe-solution-report: group budget exceeded\n"
                                : "Unable to decode Monker tree/strategy\n");
            free(contexts); free(groups); return 1;
        }
    }
    else if (pe_sol_open_mmap(solution, &view) != 0)
    {
        fprintf(stderr, "Unable to open solution: %s\n", strerror(errno));
        free(contexts); free(groups); free_metadata(metadata, metadata_count); return 1;
    }
    for (size_t i = 0u; solution && i < pe_sol_mmap_infoset_count(view); ++i)
    {
        uint64_t key = 0u;
        double probs[PE_REPORT_MAX_ACTIONS];
        int actions = 0;
        int action_map[PE_REPORT_MAX_ACTIONS];
        char action_names[PE_REPORT_MAX_ACTIONS][PE_REPORT_ACTION_NAME_BYTES];
        char canonical_actions[PE_REPORT_ACTION_SPEC_BYTES];
        int action_semantics_known = 0;
        const metadata_row_t *meta;
        const pe_strategy_context_v1_t *decision_context = NULL;
        char name[PE_REPORT_GROUP_NAME_BYTES];
        char legacy_context[32];
        const char *context_identity;
        report_group_t *group;
        if (pe_sol_mmap_get_strategy(view, i, &key, PE_REPORT_MAX_ACTIONS,
                                     probs, &actions) != 0)
        {
            fprintf(stderr, "Missing or invalid native strategy row at index %zu\n", i);
            pe_sol_close_mmap(view);
            free(contexts);
            free_metadata(metadata, metadata_count);
            free(groups);
            return 1;
        }
        meta = find_metadata(metadata, metadata_count, key);
        if (contexts_path)
        {
            if (!meta || !meta->context_id[0])
            {
                fprintf(stderr,
                        "Missing metadata context reference for infoset 0x%016" PRIx64 "\n",
                        key);
                pe_sol_close_mmap(view);
                free(contexts);
                free_metadata(metadata, metadata_count);
                free(groups);
                return 1;
            }
            decision_context = find_context(contexts, context_count,
                                            meta->context_id);
            if (!decision_context ||
                strcmp(meta->tree_hash, decision_context->game_tree_hash) != 0 ||
                strcmp(meta->policy_hash, decision_context->frozen_policy_hash) != 0)
            {
                fprintf(stderr,
                        "Context sidecar/hash mismatch for infoset 0x%016" PRIx64 "\n",
                        key);
                pe_sol_close_mmap(view);
                free(contexts);
                free_metadata(metadata, metadata_count);
                free(groups);
                return 1;
            }
        }
        if (meta && meta->action_spec)
        {
            if (canonicalize_action_spec(meta->action_spec, actions,
                                         action_names, action_map,
                                         canonical_actions) != 0)
            {
                fprintf(stderr,
                        "Ambiguous action metadata for infoset 0x%016" PRIx64
                        "; expected %d unique canonical descriptors\n",
                        key, actions);
                pe_sol_close_mmap(view);
                free(contexts);
                free_metadata(metadata, metadata_count);
                free(groups);
                return 1;
            }
            action_semantics_known = 1;
        }
        if (contexts_path &&
            (!action_semantics_known ||
             decision_context->legal_action_count != (uint32_t)actions))
        {
            fprintf(stderr,
                    "Context action count or descriptors missing/mismatched for infoset 0x%016" PRIx64 "\n",
                    key);
            pe_sol_close_mmap(view);
            free(contexts);
            free_metadata(metadata, metadata_count);
            free(groups);
            return 1;
        }
        if (meta)
        {
            const char *dimension = meta->board;
            if (decision_context)
                context_identity = decision_context->decision_context_hash;
            else if (meta->context_id[0])
                context_identity = meta->context_id;
            else
            {
                snprintf(legacy_context, sizeof(legacy_context),
                         "key-%016" PRIx64, key);
                context_identity = legacy_context;
            }
            if (strcmp(aggregation, "flop") == 0 && meta->flop[0])
                dimension = meta->flop;
            else if (strcmp(aggregation, "runout") == 0 && meta->runout[0])
                dimension = meta->runout;
            if (action_semantics_known)
                snprintf(name, sizeof(name),
                         "%s/%s/context=%s/policy=%s/tree=%s/actions=%s",
                         meta->street, dimension, context_identity,
                         meta->policy_hash[0] ? meta->policy_hash : "unknown",
                         meta->tree_hash[0] ? meta->tree_hash : "unknown",
                         canonical_actions);
            else
                snprintf(name, sizeof(name), "%s/%s/key=%016" PRIx64,
                         meta->street, dimension, key);
        }
        else
            snprintf(name, sizeof(name), "unknown/unknown/key=%016" PRIx64,
                     key);
        group = find_group(groups, &group_count, name);
        if (!group)
        {
            fprintf(stderr, "pe-solution-report: group budget exceeded\n");
            pe_sol_close_mmap(view);
            free(contexts);
            free_metadata(metadata, metadata_count);
            free(groups);
            return 1;
        }
        group->infosets++;
        group->strategy_rows_expected++;
        group->strategy_rows_available++;
        group->weight += meta ? meta->weight : 1.0;
        group->weight_source = meta == NULL ? 1 : 0;
        group->action_semantics_known = action_semantics_known;
        if (meta)
        {
            snprintf(group->context_id, sizeof(group->context_id), "%s",
                     meta->context_id);
            snprintf(group->policy_hash, sizeof(group->policy_hash), "%s",
                     meta->policy_hash);
            snprintf(group->tree_hash, sizeof(group->tree_hash), "%s",
                     meta->tree_hash);
        }
        if (decision_context)
        {
            if (group->has_context &&
                pe_strategy_context_v1_compare(&group->context,
                                               decision_context, NULL) !=
                    PE_STRATEGY_CONTEXT_EXACT_MATCH)
            {
                fprintf(stderr,
                        "Conflicting context contents share identity %s\n",
                        decision_context->decision_context_hash);
                pe_sol_close_mmap(view);
                free(contexts);
                free_metadata(metadata, metadata_count);
                free(groups);
                return 1;
            }
            group->context = *decision_context;
            group->has_context = 1;
        }
        if (action_semantics_known)
        {
            group->action_count = actions;
            snprintf(group->action_descriptors,
                     sizeof(group->action_descriptors), "%s",
                     canonical_actions);
        }
        else if (actions > group->action_count)
            group->action_count = actions;
        for (int a = 0; a < actions; ++a)
        {
            int target = action_semantics_known ? action_map[a] : a;
            group->actions[target] += probs[a] * (meta ? meta->weight : 1.0);
        }
    }
    if (solution) pe_sol_close_mmap(view);
    free(contexts);
    free_metadata(metadata, metadata_count);
    if (json_path)
    {
        out = fopen(json_path, "w");
        if (!out) { free(groups); return 1; }
        write_json(out, groups, group_count, aggregation); fclose(out);
    }
    else write_json(stdout, groups, group_count, aggregation);
    if (html_path)
    {
        out = fopen(html_path, "w");
        if (!out) { free(groups); return 1; }
        write_html(out, groups, group_count, aggregation); fputc('\n', out); fclose(out);
    }
    free(groups);
    return 0;
}
