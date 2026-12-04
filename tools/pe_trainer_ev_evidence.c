#include "pe_trainer_ev_evidence.h"

#include "pe_sha256.h"

#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PE_TRAINER_EV_MAX_ROWS 100000u
#define PE_TRAINER_EV_LINE_BYTES 65536u

static int compare_rows(const void *left, const void *right)
{
    const pe_trainer_ev_evidence_row_t *a =
        (const pe_trainer_ev_evidence_row_t *)left;
    const pe_trainer_ev_evidence_row_t *b =
        (const pe_trainer_ev_evidence_row_t *)right;
    return a->infoset_key < b->infoset_key ? -1 :
           a->infoset_key > b->infoset_key ? 1 : 0;
}

static int valid_hash(const char *value)
{
    if (!value || strnlen(value, PE_STRATEGY_CONTEXT_HASH_BYTES) != 71u ||
        memcmp(value, "sha256:", 7u) != 0)
        return 0;
    for (size_t i = 7u; i < 71u; ++i)
        if (!((value[i] >= '0' && value[i] <= '9') ||
              (value[i] >= 'a' && value[i] <= 'f') ||
              (value[i] >= 'A' && value[i] <= 'F')))
            return 0;
    return 1;
}

static int hash_matches(const char *declared, const char *computed)
{
    if (!valid_hash(declared) || !valid_hash(computed))
        return 0;
    for (size_t i = 0u; i < PE_STRATEGY_CONTEXT_HASH_BYTES - 1u; ++i)
    {
        char left = declared[i];
        char right = computed[i];
        if (left >= 'A' && left <= 'F') left = (char)(left - 'A' + 'a');
        if (right >= 'A' && right <= 'F') right = (char)(right - 'A' + 'a');
        if (left != right) return 0;
    }
    return 1;
}

static int parse_double(const char *text, double *out)
{
    char *end = NULL;
    errno = 0;
    double value = strtod(text, &end);
    if (errno != 0 || end == text || *end != '\0' || !isfinite(value))
        return -1;
    *out = value;
    return 0;
}

static int copy_text(char *destination, size_t capacity, const char *value)
{
    size_t length;
    if (!destination || !value || capacity == 0u)
        return -1;
    length = strnlen(value, capacity);
    if (length >= capacity)
        return -1;
    for (size_t i = 0u; i <= length; ++i)
        destination[i] = value[i];
    return 0;
}

static int read_pair(FILE *file, const char *expected, char *value,
                     size_t capacity, char *line, size_t line_capacity)
{
    if (!line || line_capacity == 0u ||
        !fgets(line, (int)line_capacity, file))
        return -1;
    size_t line_length = strnlen(line, line_capacity);
    char *newline = (char *)memchr(line, '\n', line_length);
    if (!newline) return -1;
    *newline = '\0';
    if (newline > line && newline[-1] == '\r') newline[-1] = '\0';
    size_t key_length = strnlen(expected, line_capacity);
    if (key_length >= line_capacity) return -1;
    if (strncmp(line, expected, key_length) != 0 || line[key_length] != '\t' ||
        strnlen(line + key_length + 1u, capacity) >= capacity)
        return -1;
    (void)snprintf(value, capacity, "%s", line + key_length + 1u);
    return 0;
}

static int parse_key(const char *text, uint64_t *out)
{
    char *end = NULL;
    errno = 0;
    unsigned long long value = strtoull(text, &end, 0);
    if (errno != 0 || end == text || *end != '\0') return -1;
    *out = (uint64_t)value;
    return 0;
}

static int parse_vector(char *text, double *values, size_t count)
{
    char *cursor = text;
    for (size_t i = 0u; i < count; ++i)
    {
        char *separator = strchr(cursor, '|');
        if (separator) *separator = '\0';
        if (parse_double(cursor, &values[i]) != 0 ||
            (i + 1u < count && !separator) ||
            (i + 1u == count && separator))
            return -1;
        cursor = separator ? separator + 1u :
            cursor + strnlen(cursor, PE_TRAINER_EV_LINE_BYTES);
    }
    return 0;
}

static int parse_record(char *line, const char *source_hash,
                        pe_trainer_ev_evidence_row_t *out)
{
    char *fields[8];
    size_t field_count = 0u;
    char *cursor = line;
    while (field_count < 8u)
    {
        fields[field_count++] = cursor;
        char *separator = strchr(cursor, '\t');
        if (!separator) break;
        *separator = '\0';
        cursor = separator + 1u;
        if (field_count == 8u) return -1;
    }
    if (field_count != 8u || strchr(fields[7], '\t') ||
        strcmp(fields[0], "row") != 0 ||
        parse_key(fields[1], &out->infoset_key) != 0 ||
        !valid_hash(fields[2]) || !valid_hash(fields[3]) ||
        !valid_hash(fields[4]) || !hash_matches(fields[3], source_hash))
        return -1;
    (void)snprintf(out->decision_context_hash,
                   sizeof(out->decision_context_hash), "%s", fields[2]);
    (void)snprintf(out->frozen_policy_hash,
                   sizeof(out->frozen_policy_hash), "%s", fields[3]);
    (void)snprintf(out->legal_actions_hash,
                   sizeof(out->legal_actions_hash), "%s", fields[4]);

    char *descriptor_cursor = fields[5];
    size_t action_count = 1u;
    for (const char *p = fields[5]; *p; ++p)
        if (*p == '|') ++action_count;
    if (action_count == 0u || action_count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS)
        return -1;
    out->action_descriptors = (char (*)[PE_STRATEGY_ACTION_DESCRIPTOR_BYTES])
        calloc(action_count, sizeof(*out->action_descriptors));
    out->action_ev = (double *)calloc(action_count, sizeof(*out->action_ev));
    out->action_ev_standard_error = (double *)calloc(
        action_count, sizeof(*out->action_ev_standard_error));
    if (!out->action_descriptors || !out->action_ev ||
        !out->action_ev_standard_error)
        return -1;
    while (out->action_count < action_count)
    {
        char *separator = strchr(descriptor_cursor, '|');
        if (separator) *separator = '\0';
        size_t descriptor_length = strnlen(
            descriptor_cursor, PE_STRATEGY_ACTION_DESCRIPTOR_BYTES);
        if (!*descriptor_cursor ||
            descriptor_length >= PE_STRATEGY_ACTION_DESCRIPTOR_BYTES)
            return -1;
        (void)snprintf(out->action_descriptors[out->action_count],
                       PE_STRATEGY_ACTION_DESCRIPTOR_BYTES, "%s",
                       descriptor_cursor);
        ++out->action_count;
        if (!separator) break;
        descriptor_cursor = separator + 1u;
    }
    if (out->action_count != action_count || strchr(descriptor_cursor, '|'))
        return -1;

    const char *descriptors[PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
    for (size_t i = 0u; i < out->action_count; ++i)
        descriptors[i] = out->action_descriptors[i];
    pe_strategy_action_vocabulary_t vocabulary;
    if (pe_strategy_action_vocabulary_canonicalize(
            descriptors, out->action_count, &vocabulary) !=
        PE_STRATEGY_ACTION_OK)
        return -1;

    if (parse_vector(fields[6], out->action_ev, out->action_count) != 0)
        return -1;
    if (strcmp(fields[7], "-") == 0)
        out->has_standard_errors = 0;
    else
    {
        if (parse_vector(fields[7], out->action_ev_standard_error,
                         out->action_count) != 0)
            return -1;
        for (size_t i = 0u; i < out->action_count; ++i)
            if (out->action_ev_standard_error[i] < 0.0) return -1;
        out->has_standard_errors = 1;
    }
    return 0;
}

void pe_trainer_ev_evidence_destroy(pe_trainer_ev_evidence_t *evidence)
{
    if (!evidence) return;
    for (size_t i = 0u; i < evidence->row_count; ++i)
    {
        free(evidence->rows[i].action_descriptors);
        free(evidence->rows[i].action_ev);
        free(evidence->rows[i].action_ev_standard_error);
    }
    free(evidence->rows);
    memset(evidence, 0, sizeof(*evidence));
}

int pe_trainer_ev_evidence_load(const char *path, const char *source_path,
                               const char *ev_source_path,
                               pe_trainer_ev_evidence_t *out)
{
    FILE *file = NULL;
    char *line = NULL;
    const size_t line_capacity = PE_TRAINER_EV_LINE_BYTES;
    char expected_hash[72];
    char expected_ev_source_hash[72];
    char value[128];
    pe_trainer_ev_evidence_t result = {0};
    size_t capacity = 0u;
    size_t line_length = 0u;
    char *newline = NULL;
    int status = -1;
    if (!path || !source_path || !out) return -1;
    memset(out, 0, sizeof(*out));
    if (pe_sha256_file(source_path, expected_hash) != 0)
        return -1;
    if (ev_source_path &&
        pe_sha256_file(ev_source_path, expected_ev_source_hash) != 0)
        return -1;
    file = fopen(path, "rb");
    if (!file) return -1;
    line = (char *)malloc(line_capacity);
    if (!line) goto done;
    if (!fgets(line, (int)line_capacity, file)) goto done;
    line_length = strnlen(line, line_capacity);
    newline = (char *)memchr(line, '\n', line_length);
    if (!newline) goto done;
    *newline = '\0';
    if (newline > line && newline[-1] == '\r') newline[-1] = '\0';
    if (strcmp(line, "pe-trainer-ev-evidence/v1") == 0)
    {
        if (read_pair(file, "solution_sha256", value, sizeof(value),
                      line, line_capacity) != 0 ||
            !hash_matches(value, expected_hash) ||
            copy_text(result.solution_hash, sizeof(result.solution_hash),
                      value) != 0 ||
            copy_text(result.source_hash, sizeof(result.source_hash), value) != 0 ||
            copy_text(result.source_kind, sizeof(result.source_kind),
                      "native_solution") != 0)
            goto done;
        result.schema_version = 1u;
    }
    else if (strcmp(line, "pe-strategy-ev-evidence/v2") == 0)
    {
        if (read_pair(file, "source_kind", value, sizeof(value),
                      line, line_capacity) != 0 ||
            (strcmp(value, "native_solution") != 0 &&
             strcmp(value, "monker_mkr") != 0) ||
            copy_text(result.source_kind, sizeof(result.source_kind), value) != 0 ||
            read_pair(file, "source_sha256", value, sizeof(value),
                      line, line_capacity) != 0 ||
            !hash_matches(value, expected_hash) ||
            copy_text(result.source_hash, sizeof(result.source_hash), value) != 0)
            goto done;
        result.schema_version = 2u;
    }
    else
        goto done;
    if (read_pair(file, "units", value, sizeof(value),
                  line, line_capacity) != 0 ||
        (strcmp(value, "bb") != 0 && strcmp(value, "chips") != 0 &&
         strcmp(value, "percent_pot") != 0))
        goto done;
    if (copy_text(result.units, sizeof(result.units), value) != 0)
        goto done;
    if (read_pair(file, "ev_provenance_sha256", value, sizeof(value),
                  line, line_capacity) != 0 ||
        !valid_hash(value) ||
        (ev_source_path && !hash_matches(value, expected_ev_source_hash)))
        goto done;
    if (copy_text(result.ev_provenance_hash,
                  sizeof(result.ev_provenance_hash), value) != 0)
        goto done;
    result.ev_source_digest_verified = ev_source_path != NULL;
    if (read_pair(file, "ev_tolerance", value, sizeof(value),
                  line, line_capacity) != 0 ||
        parse_double(value, &result.ev_tolerance) != 0 ||
        result.ev_tolerance < 0.0 ||
        read_pair(file, "uncertainty_multiplier", value, sizeof(value),
                  line, line_capacity) != 0 ||
        parse_double(value, &result.uncertainty_multiplier) != 0 ||
        result.uncertainty_multiplier <= 0.0)
        goto done;
    if (!fgets(line, (int)line_capacity, file)) goto done;
    line_length = strnlen(line, line_capacity);
    newline = (char *)memchr(line, '\n', line_length);
    if (!newline) goto done;
    *newline = '\0';
    if (newline > line && newline[-1] == '\r') newline[-1] = '\0';
    if (strcmp(line, "columns\trow\tinfoset_key\tdecision_context_hash\t"
                     "frozen_policy_hash\tlegal_actions_hash\t"
                     "action_descriptors\tconditional_action_ev\t"
                     "action_ev_standard_error") != 0)
        goto done;

    while (fgets(line, (int)line_capacity, file))
    {
        line_length = strnlen(line, line_capacity);
        newline = (char *)memchr(line, '\n', line_length);
        if (!newline && line_length == line_capacity - 1u && !feof(file))
            goto done;
        if (newline) *newline = '\0';
        if (newline && newline > line && newline[-1] == '\r') newline[-1] = '\0';
        if (!line[0]) continue;
        if (result.row_count >= PE_TRAINER_EV_MAX_ROWS) goto done;
        if (result.row_count == capacity)
        {
            size_t next = capacity ? capacity * 2u : 32u;
            if (next > PE_TRAINER_EV_MAX_ROWS) next = PE_TRAINER_EV_MAX_ROWS;
            pe_trainer_ev_evidence_row_t *grown = (pe_trainer_ev_evidence_row_t *)
                realloc(result.rows, next * sizeof(*result.rows));
            if (!grown) goto done;
            result.rows = grown;
            capacity = next;
        }
        pe_trainer_ev_evidence_row_t *row = &result.rows[result.row_count];
        memset(row, 0, sizeof(*row));
        if (parse_record(line, expected_hash, row) != 0)
        {
            free(row->action_descriptors);
            free(row->action_ev);
            free(row->action_ev_standard_error);
            memset(row, 0, sizeof(*row));
            goto done;
        }
        result.row_count++;
    }
    if (ferror(file) || result.row_count == 0u) goto done;
    qsort(result.rows, result.row_count, sizeof(*result.rows), compare_rows);
    for (size_t i = 1u; i < result.row_count; ++i)
        if (result.rows[i - 1u].infoset_key == result.rows[i].infoset_key)
            goto done;
    *out = result;
    memset(&result, 0, sizeof(result));
    status = 0;
done:
    if (file) fclose(file);
    free(line);
    pe_trainer_ev_evidence_destroy(&result);
    return status;
}

const pe_trainer_ev_evidence_row_t *pe_trainer_ev_evidence_find(
    const pe_trainer_ev_evidence_t *evidence, uint64_t infoset_key)
{
    if (!evidence) return NULL;
    size_t low = 0u;
    size_t high = evidence->row_count;
    while (low < high)
    {
        size_t middle = low + (high - low) / 2u;
        if (evidence->rows[middle].infoset_key < infoset_key)
            low = middle + 1u;
        else
            high = middle;
    }
    if (low < evidence->row_count &&
        evidence->rows[low].infoset_key == infoset_key)
        return &evidence->rows[low];
    return NULL;
}
