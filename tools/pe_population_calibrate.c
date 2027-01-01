#include <poker_eval/solver/pe_population_model.h>

#include <errno.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define INPUT_LINE_BYTES 65536u
#define MAX_CONTEXTS 100000u
#define HASH_BYTES PE_POPULATION_MODEL_HASH_BYTES
#define ACTION_ID_BYTES 97u

typedef struct {
    char dataset_id[257];
    double prior;
    double confidence;
} input_metadata_t;

typedef struct {
    char context_hash[HASH_BYTES];
    char variant[16];
    uint64_t opportunities;
    size_t action_count;
    char actions[PE_POPULATION_MODEL_MAX_ACTIONS][ACTION_ID_BYTES];
    uint64_t counts[PE_POPULATION_MODEL_MAX_ACTIONS];
} input_row_t;

typedef struct {
    char campaign_id[257];
    char split_method[16];
    uint64_t seed;
    double holdout_fraction;
    double prior;
    double confidence;
    uint64_t train_contexts;
    uint64_t validation_contexts;
    uint64_t matched_contexts;
} evaluation_metadata_t;

typedef struct {
    char context_hash[HASH_BYTES];
    char variant[16];
    size_t action_count;
    char actions[PE_POPULATION_MODEL_MAX_ACTIONS][ACTION_ID_BYTES];
    uint64_t train_opportunities;
    uint64_t train_counts[PE_POPULATION_MODEL_MAX_ACTIONS];
    uint64_t validation_opportunities;
    uint64_t validation_counts[PE_POPULATION_MODEL_MAX_ACTIONS];
} evaluation_row_t;

static size_t bounded_length(const char *text, size_t capacity)
{
    size_t length = 0u;
    if (!text) return 0u;
    while (length < capacity && text[length] != '\0') ++length;
    return length;
}

static int split_fields(char *line, char **fields, size_t capacity,
                        size_t *out_count)
{
    size_t count = 1u;
    fields[0] = line;
    for (char *p = line; *p; ++p)
    {
        if (*p != '\t') continue;
        *p = '\0';
        if (count >= capacity) return -1;
        fields[count++] = p + 1;
    }
    *out_count = count;
    return 0;
}

static int parse_u64(const char *text, uint64_t *out)
{
    char *end = NULL;
    unsigned long long value;
    if (!text || !*text || *text == '-' || !out) return -1;
    errno = 0;
    value = strtoull(text, &end, 10);
    if (errno || end == text || *end != '\0') return -1;
    *out = (uint64_t)value;
    return 0;
}

static int parse_double(const char *text, double *out)
{
    char *end = NULL;
    double value;
    if (!text || !*text || !out) return -1;
    errno = 0;
    value = strtod(text, &end);
    if (errno || end == text || *end != '\0' || !isfinite(value)) return -1;
    *out = value;
    return 0;
}

static int valid_hash(const char *text)
{
    if (!text || bounded_length(text, 72u) != 71u || memcmp(text, "sha256:", 7u) != 0)
        return 0;
    for (size_t i = 7u; i < 71u; ++i)
        if (!((text[i] >= '0' && text[i] <= '9') ||
              (text[i] >= 'a' && text[i] <= 'f')))
            return 0;
    return 1;
}

static int copy_field(char *out, size_t capacity, const char *value)
{
    size_t length;
    if (!out || !value || capacity == 0u) return -1;
    length = bounded_length(value, capacity);
    if (length == 0u || length >= capacity) return -1;
    for (size_t i = 0u; i <= length; ++i)
        out[i] = value[i];
    return 0;
}

static int parse_list(char *text, size_t expected, int parse_counts,
                      input_row_t *row)
{
    size_t index = 0u;
    char *cursor = text;
    while (1)
    {
        char *separator = strchr(cursor, '|');
        if (separator) *separator = '\0';
        if (index >= expected || !*cursor) return -1;
        if (parse_counts)
        {
            if (parse_u64(cursor, &row->counts[index]) != 0) return -1;
        }
        else
        {
            if (copy_field(row->actions[index], ACTION_ID_BYTES, cursor) != 0)
                return -1;
            for (size_t prior = 0u; prior < index; ++prior)
                if (strcmp(row->actions[prior], row->actions[index]) == 0)
                    return -1;
        }
        ++index;
        if (!separator) break;
        cursor = separator + 1;
    }
    return index == expected ? 0 : -1;
}

static int parse_row(char *line, input_metadata_t *metadata, input_row_t *row)
{
    char *fields[7];
    size_t count = 0u;
    uint64_t action_count;
    if (split_fields(line, fields, 7u, &count) != 0 || count != 7u ||
        strcmp(fields[0], "row") != 0 || !valid_hash(fields[1]) ||
        (strcmp(fields[2], "holdem") != 0 && strcmp(fields[2], "plo4") != 0 &&
         strcmp(fields[2], "plo5") != 0 && strcmp(fields[2], "plo6") != 0) ||
        parse_u64(fields[3], &row->opportunities) != 0 ||
        parse_u64(fields[4], &action_count) != 0 || action_count == 0u ||
        action_count > PE_POPULATION_MODEL_MAX_ACTIONS)
        return -1;
    if (copy_field(row->context_hash, sizeof(row->context_hash), fields[1]) != 0 ||
        copy_field(row->variant, sizeof(row->variant), fields[2]) != 0)
        return -1;
    row->action_count = (size_t)action_count;
    if (parse_list(fields[5], row->action_count, 0, row) != 0 ||
        parse_list(fields[6], row->action_count, 1, row) != 0)
        return -1;
    pe_population_frequency_v1_t result;
    return pe_population_calibrate_frequencies_v1(
        row->counts, row->action_count, row->opportunities, metadata->prior,
        metadata->confidence, &result) == PE_POPULATION_MODEL_OK ? 0 : -1;
}

static int read_line(FILE *file, char *line, size_t capacity)
{
    size_t length;
    char *newline;
    if (!fgets(line, (int)capacity, file)) return feof(file) ? 0 : -1;
    length = bounded_length(line, capacity);
    newline = (char *)memchr(line, '\n', length);
    if (!newline && length == capacity - 1u && !feof(file)) return -1;
    if (newline) *newline = '\0';
    length = bounded_length(line, capacity);
    if (length > 0u && line[length - 1u] == '\r') line[length - 1u] = '\0';
    return 1;
}

static int read_metadata(FILE *file, char *line, input_metadata_t *metadata)
{
    char *fields[2];
    size_t count = 0u;
    if (read_line(file, line, INPUT_LINE_BYTES) != 1 ||
        strcmp(line, "pe-population-calibration-input/v1") != 0)
        return -1;
    if (read_line(file, line, INPUT_LINE_BYTES) != 1 ||
        split_fields(line, fields, 2u, &count) != 0 || count != 2u ||
        strcmp(fields[0], "dataset_id") != 0 ||
        copy_field(metadata->dataset_id, sizeof(metadata->dataset_id), fields[1]) != 0)
        return -1;
    if (read_line(file, line, INPUT_LINE_BYTES) != 1 ||
        split_fields(line, fields, 2u, &count) != 0 || count != 2u ||
        strcmp(fields[0], "prior_per_action") != 0 ||
        parse_double(fields[1], &metadata->prior) != 0 || metadata->prior <= 0.0)
        return -1;
    if (read_line(file, line, INPUT_LINE_BYTES) != 1 ||
        split_fields(line, fields, 2u, &count) != 0 || count != 2u ||
        strcmp(fields[0], "confidence_level") != 0 ||
        parse_double(fields[1], &metadata->confidence) != 0 ||
        metadata->confidence <= 0.0 || metadata->confidence >= 1.0)
        return -1;
    return 0;
}

static void json_string(FILE *out, const char *text)
{
    fputc('"', out);
    for (const unsigned char *p = (const unsigned char *)text; *p; ++p)
    {
        switch (*p)
        {
        case '"': fputs("\\\"", out); break;
        case '\\': fputs("\\\\", out); break;
        case '\n': fputs("\\n", out); break;
        case '\r': fputs("\\r", out); break;
        case '\t': fputs("\\t", out); break;
        default:
            if (*p < 0x20u) fprintf(out, "\\u%04x", (unsigned)*p);
            else fputc(*p, out);
        }
    }
    fputc('"', out);
}

static int write_report(FILE *file, const input_metadata_t *metadata)
{
    char *line = (char *)malloc(INPUT_LINE_BYTES);
    input_row_t *row = (input_row_t *)malloc(sizeof(*row));
    input_metadata_t parsed_metadata = {0};
    size_t row_count = 0u;
    int status = -1;
    if (!line || !row) goto done;
    if (fseek(file, 0, SEEK_SET) != 0 ||
        read_metadata(file, line, &parsed_metadata) != 0 ||
        strcmp(parsed_metadata.dataset_id, metadata->dataset_id) != 0 ||
        fabs(parsed_metadata.prior - metadata->prior) > 1e-14 ||
        fabs(parsed_metadata.confidence - metadata->confidence) > 1e-14)
        goto done;
    fputs("{\"schema\":\"pe-population-calibration-report/v1\",\"dataset_id\":", stdout);
    json_string(stdout, metadata->dataset_id);
    fprintf(stdout,
            ",\"method\":\"wilson-marginal-dirichlet-symmetric-v1\","
            "\"prior_per_action\":%.17g,\"confidence_level\":%.17g,"
            "\"hand_conditional_policy_identified\":false,"
            "\"selection_bias_corrected\":false,\"contexts\":[",
            metadata->prior, metadata->confidence);
    while (1)
    {
        int read_status = read_line(file, line, INPUT_LINE_BYTES);
        if (read_status == 0) break;
        memset(row, 0, sizeof(*row));
        if (read_status < 0 || parse_row(line, &parsed_metadata, row) != 0)
            goto done;
        pe_population_frequency_v1_t result;
        if (pe_population_calibrate_frequencies_v1(
                row->counts, row->action_count, row->opportunities,
                parsed_metadata.prior, parsed_metadata.confidence, &result) !=
            PE_POPULATION_MODEL_OK)
            goto done;
        if (row_count++) fputc(',', stdout);
        fputs("{\"context_sha256\":", stdout);
        json_string(stdout, row->context_hash);
        fputs(",\"variant\":", stdout);
        json_string(stdout, row->variant);
        fprintf(stdout,
                ",\"opportunities\":%" PRIu64 ",\"observed\":%" PRIu64
                ",\"coverage\":%.17g,\"actions\":[",
                result.opportunities, result.observed, result.observation_coverage);
        for (size_t action = 0u; action < row->action_count; ++action)
        {
            if (action) fputc(',', stdout);
            fputs("{\"id\":", stdout);
            json_string(stdout, row->actions[action]);
            fprintf(stdout,
                    ",\"observed\":%" PRIu64 ",\"mean\":%.17g,"
                    "\"lower\":%.17g,\"upper\":%.17g}",
                    row->counts[action], result.mean[action],
                    result.lower[action], result.upper[action]);
        }
        fputs("]}", stdout);
        if (row_count > MAX_CONTEXTS) goto done;
    }
    if (ferror(file) || row_count == 0u) goto done;
    fputs("]}\n", stdout);
    status = 0;
done:
    free(row);
    free(line);
    return status;
}

static int parse_count_list(char *text, size_t expected, uint64_t *counts)
{
    size_t index = 0u;
    char *cursor = text;
    while (1)
    {
        char *separator = strchr(cursor, '|');
        if (separator) *separator = '\0';
        if (index >= expected || parse_u64(cursor, &counts[index]) != 0)
            return -1;
        ++index;
        if (!separator) break;
        cursor = separator + 1;
    }
    return index == expected ? 0 : -1;
}

static int parse_action_ids(char *text, size_t expected,
                            char actions[][ACTION_ID_BYTES])
{
    size_t index = 0u;
    char *cursor = text;
    while (1)
    {
        char *separator = strchr(cursor, '|');
        if (separator) *separator = '\0';
        if (index >= expected || copy_field(actions[index], ACTION_ID_BYTES, cursor) != 0)
            return -1;
        for (size_t prior = 0u; prior < index; ++prior)
            if (strcmp(actions[prior], actions[index]) == 0)
                return -1;
        ++index;
        if (!separator) break;
        cursor = separator + 1;
    }
    return index == expected ? 0 : -1;
}

static int parse_evaluation_metadata(FILE *file, char *line,
                                     evaluation_metadata_t *metadata)
{
    char *fields[2];
    size_t count = 0u;
    if (read_line(file, line, INPUT_LINE_BYTES) != 1 ||
        strcmp(line, "pe-population-evaluation-input/v1") != 0)
        return -1;
#define READ_EVAL_FIELD(key, parse_expr) \
    do { \
        if (read_line(file, line, INPUT_LINE_BYTES) != 1 || \
            split_fields(line, fields, 2u, &count) != 0 || count != 2u || \
            strcmp(fields[0], key) != 0 || !(parse_expr)) return -1; \
    } while (0)
    READ_EVAL_FIELD("campaign_id", copy_field(metadata->campaign_id,
                                               sizeof(metadata->campaign_id), fields[1]) == 0);
    READ_EVAL_FIELD("split_method",
        copy_field(metadata->split_method, sizeof(metadata->split_method), fields[1]) == 0 &&
        (strcmp(metadata->split_method, "chronological") == 0 ||
         strcmp(metadata->split_method, "grouped") == 0));
    READ_EVAL_FIELD("seed", parse_u64(fields[1], &metadata->seed) == 0);
    READ_EVAL_FIELD("holdout_fraction",
        parse_double(fields[1], &metadata->holdout_fraction) == 0 &&
        metadata->holdout_fraction > 0.0 && metadata->holdout_fraction < 1.0);
    READ_EVAL_FIELD("prior_per_action",
        parse_double(fields[1], &metadata->prior) == 0 && metadata->prior > 0.0);
    READ_EVAL_FIELD("confidence_level",
        parse_double(fields[1], &metadata->confidence) == 0 &&
        metadata->confidence > 0.0 && metadata->confidence < 1.0);
    READ_EVAL_FIELD("train_contexts",
        parse_u64(fields[1], &metadata->train_contexts) == 0);
    READ_EVAL_FIELD("validation_contexts",
        parse_u64(fields[1], &metadata->validation_contexts) == 0);
    READ_EVAL_FIELD("matched_contexts",
        parse_u64(fields[1], &metadata->matched_contexts) == 0 &&
        metadata->matched_contexts > 0u && metadata->matched_contexts <= MAX_CONTEXTS);
#undef READ_EVAL_FIELD
    return 0;
}

static int parse_evaluation_row(char *line, evaluation_row_t *row)
{
    char *fields[9];
    size_t count = 0u;
    uint64_t action_count;
    if (split_fields(line, fields, 9u, &count) != 0 || count != 9u ||
        strcmp(fields[0], "row") != 0 || !valid_hash(fields[1]) ||
        (strcmp(fields[2], "holdem") != 0 && strcmp(fields[2], "plo4") != 0 &&
         strcmp(fields[2], "plo5") != 0 && strcmp(fields[2], "plo6") != 0) ||
        parse_u64(fields[3], &action_count) != 0 || action_count == 0u ||
        action_count > PE_POPULATION_MODEL_MAX_ACTIONS ||
        parse_u64(fields[5], &row->train_opportunities) != 0 ||
        parse_u64(fields[7], &row->validation_opportunities) != 0)
        return -1;
    if (copy_field(row->context_hash, sizeof(row->context_hash), fields[1]) != 0 ||
        copy_field(row->variant, sizeof(row->variant), fields[2]) != 0)
        return -1;
    row->action_count = (size_t)action_count;
    if (parse_action_ids(fields[4], row->action_count, row->actions) != 0 ||
        parse_count_list(fields[6], row->action_count, row->train_counts) != 0 ||
        parse_count_list(fields[8], row->action_count, row->validation_counts) != 0)
        return -1;
    return 0;
}

static int add_u64_checked(uint64_t *total, uint64_t value)
{
    if (UINT64_MAX - *total < value) return -1;
    *total += value;
    return 0;
}

static void json_double_or_null(double value, int available)
{
    if (available) printf("%.17g", value);
    else fputs("null", stdout);
}

static int write_evaluation_report(FILE *file)
{
    char *line = (char *)malloc(INPUT_LINE_BYTES);
    evaluation_row_t *row = (evaluation_row_t *)malloc(sizeof(*row));
    evaluation_metadata_t metadata = {0};
    uint64_t total_train_opportunities = 0u, total_train_observed = 0u;
    uint64_t total_validation_opportunities = 0u, total_validation_observed = 0u;
    long double brier_weighted = 0.0L, uniform_brier_weighted = 0.0L;
    long double log_loss_weighted = 0.0L, uniform_log_loss_weighted = 0.0L;
    long double score_weight = 0.0L, log_loss_weight = 0.0L;
    size_t rows = 0u;
    char previous_hash[HASH_BYTES] = {0};
    int status = -1;

    if (!line || !row) goto done;
    if (parse_evaluation_metadata(file, line, &metadata) != 0) goto done;
    printf("{\"schema\":\"pe-population-calibration-evaluation/v1\",\"campaign_id\":");
    json_string(stdout, metadata.campaign_id);
    printf(",\"split_method\":");
    json_string(stdout, metadata.split_method);
    printf(",\"seed\":\"%" PRIu64 "\",\"holdout_fraction\":%.17g,"
           "\"prior_per_action\":%.17g,\"confidence_level\":%.17g,"
           "\"train_contexts\":%" PRIu64 ",\"validation_contexts\":%" PRIu64
           ",\"matched_contexts\":%" PRIu64 ",\"contexts\":[",
           metadata.seed, metadata.holdout_fraction, metadata.prior,
           metadata.confidence, metadata.train_contexts,
           metadata.validation_contexts, metadata.matched_contexts);

    while (1)
    {
        int read_status = read_line(file, line, INPUT_LINE_BYTES);
        if (read_status == 0) break;
        memset(row, 0, sizeof(*row));
        if (read_status < 0 || rows >= MAX_CONTEXTS ||
            parse_evaluation_row(line, row) != 0 ||
            (rows > 0u && strcmp(previous_hash, row->context_hash) >= 0))
            goto done;
        {
            size_t hash_index;
            for (hash_index = 0u; hash_index < HASH_BYTES - 1u;
                 ++hash_index)
                previous_hash[hash_index] = row->context_hash[hash_index];
            previous_hash[HASH_BYTES - 1u] = '\0';
        }

        pe_population_frequency_v1_t train_fit, validation_fit;
        pe_population_predictive_score_v1_t calibrated_score, uniform_score;
        double uniform[PE_POPULATION_MODEL_MAX_ACTIONS];
        if (pe_population_calibrate_frequencies_v1(
                row->train_counts, row->action_count, row->train_opportunities,
                metadata.prior, metadata.confidence, &train_fit) != PE_POPULATION_MODEL_OK ||
            pe_population_calibrate_frequencies_v1(
                row->validation_counts, row->action_count,
                row->validation_opportunities, metadata.prior,
                metadata.confidence, &validation_fit) != PE_POPULATION_MODEL_OK)
            goto done;
        for (size_t action = 0u; action < row->action_count; ++action)
            uniform[action] = 1.0 / (double)row->action_count;
        if (pe_population_score_frequencies_v1(
                train_fit.mean, row->validation_counts, row->action_count,
                row->validation_opportunities, &calibrated_score) !=
                PE_POPULATION_MODEL_OK ||
            pe_population_score_frequencies_v1(
                uniform, row->validation_counts, row->action_count,
                row->validation_opportunities, &uniform_score) !=
                PE_POPULATION_MODEL_OK)
            goto done;

        if (add_u64_checked(&total_train_opportunities, train_fit.opportunities) != 0 ||
            add_u64_checked(&total_train_observed, train_fit.observed) != 0 ||
            add_u64_checked(&total_validation_opportunities,
                            validation_fit.opportunities) != 0 ||
            add_u64_checked(&total_validation_observed, validation_fit.observed) != 0)
            goto done;
        if (calibrated_score.score_available)
        {
            long double weight = (long double)calibrated_score.observed;
            brier_weighted += weight * calibrated_score.brier_score;
            uniform_brier_weighted += weight * uniform_score.brier_score;
            score_weight += weight;
        }
        if (calibrated_score.log_loss_available && uniform_score.log_loss_available)
        {
            long double weight = (long double)calibrated_score.observed;
            log_loss_weighted += weight * calibrated_score.log_loss;
            uniform_log_loss_weighted += weight * uniform_score.log_loss;
            log_loss_weight += weight;
        }

        if (rows++) fputc(',', stdout);
        fputs("{\"context_sha256\":", stdout);
        json_string(stdout, row->context_hash);
        fputs(",\"variant\":", stdout);
        json_string(stdout, row->variant);
        printf(",\"train_opportunities\":%" PRIu64 ",\"train_observed\":%" PRIu64
               ",\"train_coverage\":%.17g,\"validation_opportunities\":%" PRIu64
               ",\"validation_observed\":%" PRIu64 ",\"validation_coverage\":%.17g,"
               "\"brier_score\":",
               train_fit.opportunities, train_fit.observed, train_fit.observation_coverage,
               validation_fit.opportunities, validation_fit.observed,
               validation_fit.observation_coverage);
        json_double_or_null(calibrated_score.brier_score, calibrated_score.score_available);
        fputs(",\"uniform_brier_score\":", stdout);
        json_double_or_null(uniform_score.brier_score, uniform_score.score_available);
        fputs(",\"log_loss\":", stdout);
        json_double_or_null(calibrated_score.log_loss,
                            calibrated_score.log_loss_available);
        fputs(",\"uniform_log_loss\":", stdout);
        json_double_or_null(uniform_score.log_loss, uniform_score.log_loss_available);
        fputs(",\"actions\":[", stdout);
        for (size_t action = 0u; action < row->action_count; ++action)
        {
            uint64_t validation_n = validation_fit.observed;
            if (action) fputc(',', stdout);
            fputs("{\"id\":", stdout);
            json_string(stdout, row->actions[action]);
            printf(",\"train_observed\":%" PRIu64 ",\"predicted_probability\":%.17g,"
                   "\"prediction_lower\":%.17g,\"prediction_upper\":%.17g,"
                   "\"validation_observed\":%" PRIu64 ",\"validation_frequency\":",
                   row->train_counts[action], train_fit.mean[action],
                   train_fit.lower[action], train_fit.upper[action],
                   row->validation_counts[action]);
            if (validation_n > 0u)
                printf("%.17g", (double)row->validation_counts[action] /
                                 (double)validation_n);
            else
                fputs("null", stdout);
            printf(",\"validation_lower\":%.17g,\"validation_upper\":%.17g}",
                   validation_fit.lower[action], validation_fit.upper[action]);
        }
        fputs("]}", stdout);
    }
    if (ferror(file) || rows == 0u || rows != metadata.matched_contexts) goto done;
    fputs("],\"summary\":{\"train_opportunities\":", stdout);
    printf("%" PRIu64 ",\"train_observed\":%" PRIu64
           ",\"validation_opportunities\":%" PRIu64
           ",\"validation_observed\":%" PRIu64 ",\"validation_coverage\":%.17g,"
           "\"brier_score\":",
           total_train_opportunities, total_train_observed,
           total_validation_opportunities, total_validation_observed,
           total_validation_opportunities == 0u ? 0.0 :
               (double)total_validation_observed / (double)total_validation_opportunities);
    json_double_or_null(score_weight > 0.0L ? (double)(brier_weighted / score_weight) : 0.0,
                        score_weight > 0.0L);
    fputs(",\"uniform_brier_score\":", stdout);
    json_double_or_null(score_weight > 0.0L ? (double)(uniform_brier_weighted / score_weight) : 0.0,
                        score_weight > 0.0L);
    fputs(",\"log_loss\":", stdout);
    json_double_or_null(log_loss_weight > 0.0L ? (double)(log_loss_weighted / log_loss_weight) : 0.0,
                        log_loss_weight > 0.0L);
    fputs(",\"uniform_log_loss\":", stdout);
    json_double_or_null(log_loss_weight > 0.0L ? (double)(uniform_log_loss_weighted / log_loss_weight) : 0.0,
                        log_loss_weight > 0.0L);
    fputs("},\"claims\":{\"aggregate_frequency_only\":true,"
          "\"hand_conditional_policy_identified\":false,"
          "\"real_population_validated\":false,\"selection_bias_corrected\":false,"
          "\"ev_benefit_demonstrated\":false,\"universal_exploitability_guarantee\":false}}\n",
          stdout);
    status = 0;
done:
    free(row);
    free(line);
    return status;
}

int main(int argc, char **argv)
{
    FILE *file = NULL;
    char *line = (char *)malloc(INPUT_LINE_BYTES);
    input_row_t *row = (input_row_t *)malloc(sizeof(*row));
    input_metadata_t metadata = {0};
    size_t rows = 0u;
    int exit_status = 2;
    if (argc == 3 && strcmp(argv[1], "--evaluate") == 0)
    {
        file = fopen(argv[2], "rb");
        if (!file)
        {
            fprintf(stderr, "cannot open %s\n", argv[2]);
            goto done;
        }
        if (!line || !row || write_evaluation_report(file) != 0)
        {
            fprintf(stderr, "invalid population evaluation input or report failure\n");
            goto done;
        }
        exit_status = 0;
        goto done;
    }
    if (argc != 2)
    {
        fprintf(stderr, "usage: pe-population-calibrate normalized-input.tsv\n"
                        "       pe-population-calibrate --evaluate campaign-input.tsv\n");
        goto done;
    }
    if (!line || !row)
    {
        fprintf(stderr, "could not allocate bounded population input buffers\n");
        goto done;
    }
    file = fopen(argv[1], "rb");
    if (!file)
    {
        fprintf(stderr, "cannot open %s\n", argv[1]);
        goto done;
    }
    if (read_metadata(file, line, &metadata) != 0)
    {
        fprintf(stderr, "invalid population calibration input header\n");
        goto done;
    }
    while (1)
    {
        int status = read_line(file, line, INPUT_LINE_BYTES);
        if (status == 0) break;
        memset(row, 0, sizeof(*row));
        if (status < 0 || rows >= MAX_CONTEXTS ||
            parse_row(line, &metadata, row) != 0)
        {
            fprintf(stderr, "invalid population calibration row %zu\n", rows + 1u);
            goto done;
        }
        ++rows;
    }
    if (rows == 0u || ferror(file) || write_report(file, &metadata) != 0)
    {
        fprintf(stderr, "could not produce population calibration report\n");
        goto done;
    }
    exit_status = 0;
done:
    if (file) fclose(file);
    free(row);
    free(line);
    return exit_status;
}
