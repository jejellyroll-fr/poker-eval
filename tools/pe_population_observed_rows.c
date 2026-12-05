#include <poker_eval/solver/pe_population_model.h>

#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define LINE_BYTES 65536u
#define MAX_ROWS 100000u
#define MAX_CELLS 2000000u
#define HASH_BYTES PE_POPULATION_MODEL_HASH_BYTES
#define ID_BYTES 97u

typedef struct {
    char id[ID_BYTES];
    double range_weight;
    double baseline_reach;
    double candidate_reach;
    double *baseline_policy;
    double *candidate_policy;
} input_row_t;

static size_t bounded_length(const char *text, size_t capacity)
{
    size_t length = 0u;
    if (!text) return 0u;
    while (length < capacity && text[length] != '\0') ++length;
    return length;
}

static int copy_text(char *dst, size_t capacity, const char *src)
{
    size_t length = bounded_length(src, capacity);
    if (!dst || !src || capacity == 0u || length >= capacity) return -1;
    for (size_t index = 0u; index < length; ++index)
        dst[index] = src[index];
    dst[length] = '\0';
    return 0;
}

static int valid_hash(const char *value)
{
    if (bounded_length(value, HASH_BYTES) != HASH_BYTES - 1u ||
        memcmp(value, "sha256:", 7u) != 0) return 0;
    for (size_t index = 7u; index < HASH_BYTES - 1u; ++index)
        if (!((value[index] >= '0' && value[index] <= '9') ||
              (value[index] >= 'a' && value[index] <= 'f'))) return 0;
    return 1;
}

static int parse_double(const char *text, double *out)
{
    char *end = NULL;
    double value;
    if (!text || !text[0] || !out) return -1;
    errno = 0;
    value = strtod(text, &end);
    if (errno || end == text || *end != '\0' || !isfinite(value)) return -1;
    *out = value;
    return 0;
}

static int parse_u64(const char *text, uint64_t *out)
{
    char *end = NULL;
    unsigned long long value;
    if (!text || !text[0] || !out || text[0] == '-') return -1;
    errno = 0;
    value = strtoull(text, &end, 10);
    if (errno || end == text || *end != '\0') return -1;
    *out = (uint64_t)value;
    return 0;
}

static int read_line(FILE *file, char *line)
{
    size_t length;
    if (!fgets(line, (int)LINE_BYTES, file)) return feof(file) ? 0 : -1;
    length = bounded_length(line, LINE_BYTES);
    if (length == LINE_BYTES - 1u && line[length - 1u] != '\n' && !feof(file))
        return -1;
    if (length && line[length - 1u] == '\n') line[--length] = '\0';
    if (length && line[length - 1u] == '\r') line[--length] = '\0';
    return 1;
}

static size_t split(char *line, char **fields, size_t capacity)
{
    size_t count = 1u;
    fields[0] = line;
    for (char *cursor = line; *cursor; ++cursor)
        if (*cursor == '\t')
        {
            *cursor = '\0';
            if (count == capacity) return 0u;
            fields[count++] = cursor + 1;
        }
    return count;
}

static int parse_actions(char *text, char **actions, size_t *out_count)
{
    size_t count = 0u;
    char *cursor = text;
    if (!out_count) return -1;
    *out_count = 0u;
    while (cursor)
    {
        char *separator = strchr(cursor, '|');
        size_t length;
        if (separator) *separator = '\0';
        length = bounded_length(cursor, ID_BYTES);
        if (length == 0u || length >= ID_BYTES || count >= PE_POPULATION_MODEL_MAX_ACTIONS)
            return -1;
        for (size_t character = 0u; character < length; ++character)
        {
            char ch = cursor[character];
            if (!((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') ||
                  (ch >= '0' && ch <= '9') || ch == '_' || ch == '-' ||
                  ch == '.' || ch == ':')) return -1;
        }
        for (size_t previous = 0u; previous < count; ++previous)
            if (strcmp(actions[previous], cursor) == 0) return -1;
        actions[count] = (char *)malloc(length + 1u);
        if (!actions[count] || copy_text(actions[count], length + 1u, cursor) != 0)
        {
            free(actions[count]);
            actions[count] = NULL;
            return -1;
        }
        ++count;
        *out_count = count;
        cursor = separator ? separator + 1 : NULL;
    }
    return count ? 0 : -1;
}

static int parse_counts(char *text, size_t action_count, uint64_t *counts)
{
    size_t count = 0u;
    char *cursor = text;
    while (cursor)
    {
        char *separator = strchr(cursor, '|');
        if (separator) *separator = '\0';
        if (count >= action_count || parse_u64(cursor, &counts[count]) != 0)
            return -1;
        ++count;
        cursor = separator ? separator + 1 : NULL;
    }
    return count == action_count ? 0 : -1;
}

static int parse_vector(char *text, size_t action_count, double *values,
                        int probability)
{
    size_t count = 0u;
    char *cursor = text;
    while (cursor)
    {
        char *separator = strchr(cursor, '|');
        if (separator) *separator = '\0';
        if (count >= action_count || parse_double(cursor, &values[count]) != 0 ||
            (probability && (values[count] < 0.0 || values[count] > 1.0)))
            return -1;
        ++count;
        cursor = separator ? separator + 1 : NULL;
    }
    return count == action_count ? 0 : -1;
}

static void release_rows(input_row_t *rows, size_t count, char **actions,
                         size_t action_count)
{
    if (rows)
        for (size_t index = 0u; index < count; ++index)
        {
            free(rows[index].baseline_policy);
            free(rows[index].candidate_policy);
        }
    free(rows);
    for (size_t action = 0u; action < action_count; ++action) free(actions[action]);
}

static void write_vector(const double *values, size_t count)
{
    putchar('[');
    for (size_t index = 0u; index < count; ++index)
    {
        if (index) putchar(',');
        printf("%.17g", values[index]);
    }
    putchar(']');
}

static int write_report(const char *context_hash, const char *actions_hash,
                        const char *const *actions, size_t action_count,
                        const pe_population_observed_policy_fit_v1_t *fit)
{
    printf("{\"schema\":\"pe-population-observed-policy-rows-result/v1\","
           "\"context_sha256\":\"%s\",\"legal_actions_sha256\":\"%s\","
           "\"action_ids\":[", context_hash, actions_hash);
    for (size_t index = 0u; index < action_count; ++index)
    {
        if (index) putchar(',');
        printf("\"%s\"", actions[index]);
    }
    printf("],\"opportunities\":%llu,\"observed\":%llu,"
           "\"observation_coverage\":%.17g,\"prior_per_action\":%.17g,"
           "\"confidence_level\":%.17g,\"frequency_gap_available\":%s,"
           "\"observed_mean\":",
           (unsigned long long)fit->opportunities,
           (unsigned long long)fit->observed, fit->observation_coverage,
           fit->prior_per_action, fit->confidence_level,
           fit->frequency_gap_available ? "true" : "false");
    write_vector(fit->observed_mean, action_count);
    fputs(",\"observed_lower\":", stdout);
    write_vector(fit->observed_lower, action_count);
    fputs(",\"observed_upper\":", stdout);
    write_vector(fit->observed_upper, action_count);
    fputs(",\"baseline_predicted\":", stdout);
    write_vector(fit->baseline_predicted, action_count);
    fputs(",\"candidate_predicted\":", stdout);
    write_vector(fit->candidate_predicted, action_count);
    fputs(",\"baseline_absolute_frequency_gap\":", stdout);
    write_vector(fit->baseline_absolute_frequency_gap, action_count);
    fputs(",\"candidate_absolute_frequency_gap\":", stdout);
    write_vector(fit->candidate_absolute_frequency_gap, action_count);
    printf(",\"baseline_brier_score_available\":%s,"
           "\"baseline_brier_score\":%.17g,"
           "\"candidate_brier_score_available\":%s,"
           "\"candidate_brier_score\":%.17g,"
           "\"baseline_log_loss_available\":%s,"
           "\"baseline_log_loss\":%.17g,"
           "\"candidate_log_loss_available\":%s,"
           "\"candidate_log_loss\":%.17g}\n",
           fit->baseline_brier_available ? "true" : "false", fit->baseline_brier_score,
           fit->candidate_brier_available ? "true" : "false", fit->candidate_brier_score,
           fit->baseline_log_loss_available ? "true" : "false", fit->baseline_log_loss,
           fit->candidate_log_loss_available ? "true" : "false", fit->candidate_log_loss);
    return ferror(stdout) ? -1 : 0;
}

int main(int argc, char **argv)
{
    FILE *file = NULL;
    char *line = (char *)malloc(LINE_BYTES);
    char context_hash[HASH_BYTES] = {0};
    char actions_hash[HASH_BYTES] = {0};
    char *actions[PE_POPULATION_MODEL_MAX_ACTIONS] = {0};
    size_t action_count = 0u;
    size_t row_count = 0u;
    uint64_t opportunities = 0u;
    uint64_t counts[PE_POPULATION_MODEL_MAX_ACTIONS] = {0u};
    double prior = 0.0, confidence = 0.0;
    input_row_t *rows = NULL;
    pe_population_observed_policy_row_v1_t *domain_rows = NULL;
    pe_population_observed_policy_fit_v1_t fit;
    int status = 2;

    if (argc != 2 || !line) goto done;
    file = fopen(argv[1], "rb");
    if (!file || read_line(file, line) != 1 ||
        strcmp(line, "pe-population-observed-policy-rows-input/v1") != 0 ||
        read_line(file, line) != 1)
        goto done;
    {
        char *fields[2];
        if (split(line, fields, 2u) != 2u || strcmp(fields[0], "context_sha256") != 0 ||
            !valid_hash(fields[1]) || copy_text(context_hash, sizeof(context_hash), fields[1]) != 0)
            goto done;
    }
    {
        char *fields[2];
        if (read_line(file, line) != 1 || split(line, fields, 2u) != 2u ||
            strcmp(fields[0], "legal_actions_sha256") != 0 || !valid_hash(fields[1]) ||
            copy_text(actions_hash, sizeof(actions_hash), fields[1]) != 0)
            goto done;
    }
    {
        char *fields[2];
        if (read_line(file, line) != 1 || split(line, fields, 2u) != 2u ||
            strcmp(fields[0], "opportunities") != 0 || parse_u64(fields[1], &opportunities) != 0)
            goto done;
    }
    {
        char *fields[2];
        if (read_line(file, line) != 1 || split(line, fields, 2u) != 2u ||
            strcmp(fields[0], "prior_per_action") != 0 || parse_double(fields[1], &prior) != 0)
            goto done;
    }
    {
        char *fields[2];
        if (read_line(file, line) != 1 || split(line, fields, 2u) != 2u ||
            strcmp(fields[0], "confidence_level") != 0 || parse_double(fields[1], &confidence) != 0)
            goto done;
    }
    {
        char *fields[2];
        if (read_line(file, line) != 1 || split(line, fields, 2u) != 2u ||
            strcmp(fields[0], "action_ids") != 0 ||
            parse_actions(fields[1], actions, &action_count) != 0)
            goto done;
    }
    {
        char *fields[2];
        if (read_line(file, line) != 1 || split(line, fields, 2u) != 2u ||
            strcmp(fields[0], "observed_counts") != 0 ||
            parse_counts(fields[1], action_count, counts) != 0)
            goto done;
    }
    {
        char *fields[2];
        if (read_line(file, line) != 1 || split(line, fields, 2u) != 2u ||
            strcmp(fields[0], "row_count") != 0)
            goto done;
        uint64_t parsed = 0u;
        if (parse_u64(fields[1], &parsed) != 0 || parsed == 0u || parsed > MAX_ROWS ||
            parsed > MAX_CELLS / action_count)
            goto done;
        row_count = (size_t)parsed;
    }
    rows = (input_row_t *)calloc(row_count, sizeof(*rows));
    domain_rows = (pe_population_observed_policy_row_v1_t *)calloc(row_count,
                                                                    sizeof(*domain_rows));
    if (!rows || !domain_rows) goto done;
    for (size_t index = 0u; index < row_count; ++index)
    {
        char *fields[7];
        if (read_line(file, line) != 1 || split(line, fields, 7u) != 7u ||
            strcmp(fields[0], "row") != 0 ||
            bounded_length(fields[1], ID_BYTES) >= ID_BYTES || !fields[1][0] ||
            copy_text(rows[index].id, sizeof(rows[index].id), fields[1]) != 0 ||
            parse_double(fields[2], &rows[index].range_weight) != 0 ||
            parse_double(fields[3], &rows[index].baseline_reach) != 0 ||
            parse_double(fields[4], &rows[index].candidate_reach) != 0)
            goto done;
        rows[index].baseline_policy = (double *)calloc(action_count, sizeof(double));
        rows[index].candidate_policy = (double *)calloc(action_count, sizeof(double));
        if (!rows[index].baseline_policy || !rows[index].candidate_policy ||
            parse_vector(fields[5], action_count, rows[index].baseline_policy, 1) != 0 ||
            parse_vector(fields[6], action_count, rows[index].candidate_policy, 1) != 0)
            goto done;
        domain_rows[index].row_id = rows[index].id;
        domain_rows[index].range_weight = rows[index].range_weight;
        domain_rows[index].baseline_root_reach = rows[index].baseline_reach;
        domain_rows[index].candidate_root_reach = rows[index].candidate_reach;
        domain_rows[index].baseline_policy = rows[index].baseline_policy;
        domain_rows[index].candidate_policy = rows[index].candidate_policy;
    }
    if (read_line(file, line) != 0 || ferror(file) ||
        pe_population_fit_observed_policy_rows_v1(
            domain_rows, row_count, action_count, counts, opportunities,
            prior, confidence, &fit) != PE_POPULATION_MODEL_OK ||
        write_report(context_hash, actions_hash, (const char *const *)actions,
                     action_count, &fit) != 0)
        goto done;
    status = 0;
done:
    if (file) fclose(file);
    release_rows(rows, row_count, actions, action_count);
    free(domain_rows);
    free(line);
    if (status != 0)
        fprintf(stderr, "invalid or unsupported observed policy-row input\n");
    return status;
}
