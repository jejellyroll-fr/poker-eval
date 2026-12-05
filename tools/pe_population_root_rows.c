#include <poker_eval/solver/pe_population_model.h>

#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define LINE_BYTES 65536u
#define MAX_SCENARIOS 10000u
#define MAX_ROWS 100000u
#define MAX_ROW_ACTION_CELLS 2000000u
#define HASH_BYTES PE_POPULATION_MODEL_HASH_BYTES
#define ID_BYTES 97u

typedef struct {
    char id[ID_BYTES];
    double range_weight;
    double baseline_reach;
    double candidate_reach;
    double *baseline_policy;
    double *candidate_policy;
    double *action_ev;
    double *standard_error;
    int has_standard_error;
} input_row_t;

typedef struct {
    char scenario_hash[HASH_BYTES];
    char model_hash[HASH_BYTES];
    double weight;
    double opportunity_mass;
    size_t row_count;
    input_row_t *rows;
    pe_population_root_policy_row_v1_t *domain_rows;
} input_scenario_t;

typedef struct {
    char context_hash[HASH_BYTES];
    char actions_hash[HASH_BYTES];
    double uncertainty_multiplier;
    char **actions;
    size_t action_count;
    input_scenario_t *scenarios;
    size_t scenario_count;
    size_t total_rows;
} input_t;

static size_t bounded_length(const char *text, size_t capacity)
{
    size_t length = 0u;
    if (!text) return 0u;
    while (length < capacity && text[length] != '\0') ++length;
    return length;
}

static int copy_text(char *destination, size_t capacity, const char *source)
{
    size_t length;
    if (!destination || !source || capacity == 0u) return -1;
    length = bounded_length(source, capacity);
    if (length >= capacity) return -1;
    for (size_t index = 0u; index < length; ++index)
        destination[index] = source[index];
    destination[length] = '\0';
    return 0;
}

static int valid_hash(const char *text)
{
    if (!text || bounded_length(text, HASH_BYTES) != HASH_BYTES - 1u ||
        memcmp(text, "sha256:", 7u) != 0)
        return 0;
    for (size_t i = 7u; i < HASH_BYTES - 1u; ++i)
        if (!((text[i] >= '0' && text[i] <= '9') ||
              (text[i] >= 'a' && text[i] <= 'f')))
            return 0;
    return 1;
}

static int parse_number(const char *text, double *out)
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

static int parse_vector(char *text, size_t expected, double *values,
                        int nonnegative, double maximum)
{
    size_t count = 0u;
    char *cursor = text;
    while (cursor)
    {
        char *separator = strchr(cursor, '|');
        if (separator) *separator = '\0';
        if (count >= expected || parse_number(cursor, &values[count]) != 0 ||
            (nonnegative && values[count] < 0.0) ||
            (maximum >= 0.0 && values[count] > maximum))
            return -1;
        ++count;
        cursor = separator ? separator + 1 : NULL;
    }
    return count == expected ? 0 : -1;
}

static void release_input(input_t *input)
{
    if (!input) return;
    for (size_t scenario = 0u; scenario < input->scenario_count; ++scenario)
    {
        input_scenario_t *entry = &input->scenarios[scenario];
        for (size_t row = 0u; row < entry->row_count; ++row)
        {
            free(entry->rows[row].baseline_policy);
            free(entry->rows[row].candidate_policy);
            free(entry->rows[row].action_ev);
            free(entry->rows[row].standard_error);
        }
        free(entry->rows);
        free(entry->domain_rows);
    }
    for (size_t action = 0u; action < input->action_count; ++action)
        free(input->actions[action]);
    free(input->actions);
    free(input->scenarios);
    memset(input, 0, sizeof(*input));
}

static int read_key(FILE *file, char *line, const char *key, char **value)
{
    char *fields[2];
    int status = read_line(file, line);
    size_t count;
    if (status != 1) return -1;
    count = split(line, fields, 2u);
    if (count != 2u || strcmp(fields[0], key) != 0 || !fields[1][0])
        return -1;
    *value = fields[1];
    return 0;
}

static int parse_actions(char *text, input_t *input)
{
    size_t count = 0u;
    char *cursor = text;
    input->actions = (char **)calloc(PE_POPULATION_MODEL_MAX_ACTIONS,
                                      sizeof(*input->actions));
    if (!input->actions) return -1;
    while (cursor)
    {
        char *separator = strchr(cursor, '|');
        size_t length;
        if (separator) *separator = '\0';
        length = bounded_length(cursor, 97u);
        if (length == 0u || length > 96u ||
            count >= PE_POPULATION_MODEL_MAX_ACTIONS)
            return -1;
        for (size_t character = 0u; character < length; ++character)
        {
            const char ch = cursor[character];
            if (!((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') ||
                  (ch >= '0' && ch <= '9') || ch == '_' || ch == '-' ||
                  ch == '.' || ch == ':'))
                return -1;
        }
        for (size_t previous = 0u; previous < count; ++previous)
            if (strcmp(input->actions[previous], cursor) == 0) return -1;
        input->actions[count] = (char *)malloc(length + 1u);
        if (!input->actions[count]) return -1;
        if (copy_text(input->actions[count], length + 1u, cursor) != 0)
            return -1;
        ++count;
        cursor = separator ? separator + 1 : NULL;
    }
    input->action_count = count;
    return count > 0u ? 0 : -1;
}

static int read_campaign(FILE *file, char *line, input_t *input)
{
    char *value = NULL;
    if (read_line(file, line) != 1 ||
        strcmp(line, "pe-population-root-impact-rows-input/v1") != 0 ||
        read_key(file, line, "context_sha256", &value) != 0 ||
        !valid_hash(value))
        return -1;
    if (copy_text(input->context_hash, sizeof(input->context_hash), value) != 0)
        return -1;
    if (read_key(file, line, "legal_actions_sha256", &value) != 0 ||
        !valid_hash(value))
        return -1;
    if (copy_text(input->actions_hash, sizeof(input->actions_hash), value) != 0)
        return -1;
    if (read_key(file, line, "uncertainty_multiplier", &value) != 0 ||
        parse_number(value, &input->uncertainty_multiplier) != 0 ||
        input->uncertainty_multiplier < 0.0 ||
        input->uncertainty_multiplier > 100.0)
        return -1;
    if (read_key(file, line, "action_ids", &value) != 0 ||
        parse_actions(value, input) != 0)
        return -1;
    input->scenarios = (input_scenario_t *)calloc(MAX_SCENARIOS,
                                                   sizeof(*input->scenarios));
    if (!input->scenarios) return -1;
    while (1)
    {
        char *fields[6];
        size_t count;
        int status = read_line(file, line);
        input_scenario_t *scenario;
        size_t row_count;
        if (status == 0) break;
        if (status < 0 || input->scenario_count >= MAX_SCENARIOS) return -1;
        count = split(line, fields, 6u);
        if (count != 6u || strcmp(fields[0], "scenario") != 0 ||
            !valid_hash(fields[1]) || !valid_hash(fields[2]))
            return -1;
        scenario = &input->scenarios[input->scenario_count];
        if (parse_number(fields[3], &scenario->weight) != 0 ||
            scenario->weight < 0.0 ||
            parse_number(fields[4], &scenario->opportunity_mass) != 0 ||
            scenario->opportunity_mass < 0.0)
            return -1;
        {
            char *end = NULL;
            unsigned long long parsed;
            errno = 0;
            parsed = strtoull(fields[5], &end, 10);
            if (errno || end == fields[5] || *end != '\0' || parsed == 0u ||
                parsed > MAX_ROWS || parsed > SIZE_MAX - input->total_rows)
                return -1;
            row_count = (size_t)parsed;
        }
        if (input->total_rows + row_count > MAX_ROWS ||
            input->action_count > MAX_ROW_ACTION_CELLS /
                                      (input->total_rows + row_count))
            return -1;
        if (copy_text(scenario->scenario_hash,
                      sizeof(scenario->scenario_hash), fields[1]) != 0 ||
            copy_text(scenario->model_hash,
                      sizeof(scenario->model_hash), fields[2]) != 0)
            return -1;
        for (size_t previous = 0u; previous < input->scenario_count; ++previous)
            if (strcmp(input->scenarios[previous].scenario_hash,
                       scenario->scenario_hash) == 0 ||
                strcmp(input->scenarios[previous].model_hash,
                       scenario->model_hash) == 0)
                return -1;
        scenario->row_count = row_count;
        scenario->rows = (input_row_t *)calloc(row_count,
                                                sizeof(*scenario->rows));
        scenario->domain_rows = (pe_population_root_policy_row_v1_t *)calloc(
            row_count, sizeof(*scenario->domain_rows));
        if (!scenario->rows || !scenario->domain_rows) return -1;
        input->total_rows += row_count;
        for (size_t row_index = 0u; row_index < row_count; ++row_index)
        {
            char *row_fields[9];
            input_row_t *row = &scenario->rows[row_index];
            pe_population_root_policy_row_v1_t *domain_row =
                &scenario->domain_rows[row_index];
            if (read_line(file, line) != 1 || split(line, row_fields, 9u) != 9u ||
                strcmp(row_fields[0], "row") != 0 || !row_fields[1][0] ||
                bounded_length(row_fields[1], ID_BYTES) >= ID_BYTES)
                return -1;
            if (copy_text(row->id, sizeof(row->id), row_fields[1]) != 0)
                return -1;
            for (size_t previous = 0u; previous < row_index; ++previous)
                if (strcmp(scenario->rows[previous].id, row->id) == 0)
                    return -1;
            if (parse_number(row_fields[2], &row->range_weight) != 0 ||
                row->range_weight < 0.0 ||
                parse_number(row_fields[3], &row->baseline_reach) != 0 ||
                row->baseline_reach < 0.0 || row->baseline_reach > 1.0 ||
                parse_number(row_fields[4], &row->candidate_reach) != 0 ||
                row->candidate_reach < 0.0 || row->candidate_reach > 1.0)
                return -1;
            row->baseline_policy = (double *)calloc(input->action_count,
                                                     sizeof(double));
            row->candidate_policy = (double *)calloc(input->action_count,
                                                      sizeof(double));
            row->action_ev = (double *)calloc(input->action_count, sizeof(double));
            row->standard_error = (double *)calloc(input->action_count,
                                                    sizeof(double));
            if (!row->baseline_policy || !row->candidate_policy ||
                !row->action_ev || !row->standard_error ||
                parse_vector(row_fields[5], input->action_count,
                             row->baseline_policy, 1, 1.0) != 0 ||
                parse_vector(row_fields[6], input->action_count,
                             row->candidate_policy, 1, 1.0) != 0 ||
                parse_vector(row_fields[7], input->action_count,
                             row->action_ev, 0, -1.0) != 0)
                return -1;
            if (strcmp(row_fields[8], "none") == 0)
                row->has_standard_error = 0;
            else if (parse_vector(row_fields[8], input->action_count,
                                  row->standard_error, 1, -1.0) == 0)
                row->has_standard_error = 1;
            else
                return -1;
            domain_row->row_id = row->id;
            domain_row->range_weight = row->range_weight;
            domain_row->baseline_root_reach = row->baseline_reach;
            domain_row->candidate_root_reach = row->candidate_reach;
            domain_row->baseline_policy = row->baseline_policy;
            domain_row->candidate_policy = row->candidate_policy;
            domain_row->action_ev = row->action_ev;
            domain_row->action_ev_standard_error = row->has_standard_error
                ? row->standard_error : NULL;
        }
        ++input->scenario_count;
    }
    return input->scenario_count > 0u && !ferror(file) ? 0 : -1;
}

static int write_report(const input_t *input,
                        const pe_population_root_policy_comparison_v1_t *result)
{
    printf("{\"schema\":\"pe-population-root-impact-rows-result/v1\","
           "\"context_sha256\":\"%s\",\"legal_actions_sha256\":\"%s\","
           "\"uncertainty_multiplier\":%.17g,"
           "\"scenario_count\":%u,\"row_count\":%zu,"
           "\"normalized_weight_sum\":%.17g,"
           "\"baseline_nominal_root_ev\":%.17g,"
           "\"baseline_worst_case_lower_root_ev\":%.17g,"
           "\"baseline_weighted_q10_lower_root_ev\":%.17g,"
           "\"baseline_root_opportunity_mass\":%.17g,"
           "\"candidate_nominal_root_ev\":%.17g,"
           "\"candidate_worst_case_lower_root_ev\":%.17g,"
           "\"candidate_weighted_q10_lower_root_ev\":%.17g,"
           "\"candidate_root_opportunity_mass\":%.17g,"
           "\"nominal_delta_root_ev\":%.17g,"
           "\"worst_case_delta_root_ev\":%.17g,"
           "\"weighted_q10_delta_root_ev\":%.17g,"
           "\"scenarios\":[",
           input->context_hash, input->actions_hash,
           input->uncertainty_multiplier, result->scenario_count,
           input->total_rows, result->normalized_weight_sum,
           result->baseline.nominal_root_ev,
           result->baseline.worst_case_lower_root_ev,
           result->baseline.weighted_q10_lower_root_ev,
           result->baseline.root_opportunity_mass,
           result->candidate.nominal_root_ev,
           result->candidate.worst_case_lower_root_ev,
           result->candidate.weighted_q10_lower_root_ev,
           result->candidate.root_opportunity_mass,
           result->nominal_delta_root_ev, result->worst_case_delta_root_ev,
           result->weighted_q10_delta_root_ev);
    for (size_t index = 0u; index < input->scenario_count; ++index)
    {
        const input_scenario_t *scenario = &input->scenarios[index];
        if (index) putchar(',');
        printf("{\"scenario_sha256\":\"%s\",\"model_sha256\":\"%s\","
               "\"weight\":%.17g,\"row_count\":%zu,"
               "\"opportunity_mass\":%.17g}",
               scenario->scenario_hash, scenario->model_hash,
               scenario->weight, scenario->row_count,
               scenario->opportunity_mass);
    }
    puts("]}");
    return ferror(stdout) ? -1 : 0;
}

int main(int argc, char **argv)
{
    FILE *file = NULL;
    char *line = (char *)malloc(LINE_BYTES);
    input_t input = {0};
    pe_population_root_policy_rows_scenario_v1_t *scenarios = NULL;
    pe_population_root_policy_comparison_v1_t result;
    int status = 2;
    if (argc != 2 || !line) goto done;
    file = fopen(argv[1], "rb");
    if (!file || read_campaign(file, line, &input) != 0) goto done;
    scenarios = (pe_population_root_policy_rows_scenario_v1_t *)calloc(
        input.scenario_count, sizeof(*scenarios));
    if (!scenarios) goto done;
    for (size_t index = 0u; index < input.scenario_count; ++index)
    {
        input_scenario_t *source = &input.scenarios[index];
        scenarios[index].context_hash = input.context_hash;
        scenarios[index].legal_actions_hash = input.actions_hash;
        scenarios[index].model_hash = source->model_hash;
        scenarios[index].scenario_hash = source->scenario_hash;
        scenarios[index].weight = source->weight;
        scenarios[index].opportunity_mass = source->opportunity_mass;
        scenarios[index].rows = source->domain_rows;
        scenarios[index].row_count = source->row_count;
    }
    if (pe_population_compare_root_policy_rows_v1(
            scenarios, input.scenario_count, input.action_count,
            input.uncertainty_multiplier, &result) != PE_POPULATION_MODEL_OK ||
        write_report(&input, &result) != 0)
        goto done;
    status = 0;
done:
    if (file) fclose(file);
    free(scenarios);
    release_input(&input);
    free(line);
    if (status != 0)
        fprintf(stderr, "invalid or unsupported hand-conditional root-impact input\n");
    return status;
}
