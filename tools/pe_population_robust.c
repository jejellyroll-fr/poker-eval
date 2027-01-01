#include <poker_eval/solver/pe_population_model.h>

#include <errno.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define INPUT_LINE_BYTES 65536u
#define MAX_SCENARIOS 10000u
#define HASH_BYTES PE_POPULATION_MODEL_HASH_BYTES
#define ACTION_ID_BYTES 97u

typedef struct {
    char scenario_hash[HASH_BYTES];
    char model_hash[HASH_BYTES];
    double weight;
    double action_ev[PE_POPULATION_MODEL_MAX_ACTIONS];
    double action_ev_standard_error[PE_POPULATION_MODEL_MAX_ACTIONS];
    double baseline_root_reach;
    double candidate_root_reach;
    double opportunity_mass;
    int has_standard_errors;
} input_scenario_t;

typedef struct {
    char context_hash[HASH_BYTES];
    char legal_actions_hash[HASH_BYTES];
    double uncertainty_multiplier;
    size_t action_count;
    char action_ids[PE_POPULATION_MODEL_MAX_ACTIONS][ACTION_ID_BYTES];
    size_t scenario_count;
    input_scenario_t *scenario_rows;
    pe_population_ev_scenario_v1_t *scenarios;
    double baseline_policy[PE_POPULATION_MODEL_MAX_ACTIONS];
    double candidate_policy[PE_POPULATION_MODEL_MAX_ACTIONS];
    double *baseline_root_reach;
    double *candidate_root_reach;
    double *opportunity_mass;
    int root_impact;
} input_t;

static size_t bounded_length(const char *text, size_t capacity)
{
    size_t length = 0u;
    if (!text) return 0u;
    while (length < capacity && text[length] != '\0') ++length;
    return length;
}

static int copy_bounded_string(char *destination, size_t capacity,
                               const char *source)
{
    size_t length;
    if (!destination || !source || capacity == 0u)
        return -1;
    length = bounded_length(source, capacity);
    if (length >= capacity)
        return -1;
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

static int read_key(FILE *file, char *line, size_t capacity,
                    const char *expected, char **out_value)
{
    char *fields[2];
    size_t count = 0u;
    if (read_line(file, line, capacity) != 1 ||
        split_fields(line, fields, 2u, &count) != 0 || count != 2u ||
        strcmp(fields[0], expected) != 0 || !fields[1][0])
        return -1;
    *out_value = fields[1];
    return 0;
}

static int valid_action_id(const char *text)
{
    size_t length;
    if (!text) return 0;
    length = bounded_length(text, ACTION_ID_BYTES);
    if (length == 0u || length >= ACTION_ID_BYTES) return 0;
    for (size_t i = 0u; i < length; ++i)
    {
        const unsigned char c = (unsigned char)text[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '_' || c == '-' || c == '.' ||
              c == ':' ))
            return 0;
    }
    return 1;
}

static int parse_action_ids(char *text, input_t *input)
{
    size_t count = 0u;
    char *cursor = text;
    while (1)
    {
        char *separator = strchr(cursor, '|');
        if (separator) *separator = '\0';
        if (count >= PE_POPULATION_MODEL_MAX_ACTIONS ||
            !valid_action_id(cursor))
            return -1;
        for (size_t i = 0u; i < count; ++i)
            if (strcmp(input->action_ids[i], cursor) == 0) return -1;
        if (copy_bounded_string(input->action_ids[count],
                                sizeof(input->action_ids[count]), cursor) != 0)
            return -1;
        ++count;
        if (!separator) break;
        cursor = separator + 1;
    }
    input->action_count = count;
    return count > 0u ? 0 : -1;
}

static int parse_values(char *text, size_t expected, double *values,
                        int nonnegative)
{
    size_t index = 0u;
    char *cursor = text;
    while (1)
    {
        char *separator = strchr(cursor, '|');
        if (separator) *separator = '\0';
        if (index >= expected || parse_double(cursor, &values[index]) != 0 ||
            (nonnegative && values[index] < 0.0))
            return -1;
        ++index;
        if (!separator) break;
        cursor = separator + 1;
    }
    return index == expected ? 0 : -1;
}

static int parse_scenario(char *line, input_t *input, size_t index)
{
    char *fields[9];
    size_t count = 0u;
    input_scenario_t *row = &input->scenario_rows[index];
    const size_t expected_fields = input->root_impact ? 9u : 6u;
    if (split_fields(line, fields, 9u, &count) != 0 || count != expected_fields ||
        strcmp(fields[0], "scenario") != 0 || !valid_hash(fields[1]) ||
        !valid_hash(fields[2]) || parse_double(fields[3], &row->weight) != 0 ||
        row->weight < 0.0)
        return -1;
    for (size_t i = 0u; i < index; ++i)
        if (strcmp(input->scenario_rows[i].scenario_hash, fields[1]) == 0)
            return -1;
    if (copy_bounded_string(row->scenario_hash, sizeof(row->scenario_hash),
                            fields[1]) != 0 ||
        copy_bounded_string(row->model_hash, sizeof(row->model_hash),
                            fields[2]) != 0)
        return -1;
    if (parse_values(fields[4], input->action_count, row->action_ev, 0) != 0)
        return -1;
    if (strcmp(fields[5], "none") == 0)
        row->has_standard_errors = 0;
    else
    {
        if (parse_values(fields[5], input->action_count,
                         row->action_ev_standard_error, 1) != 0)
            return -1;
        row->has_standard_errors = 1;
    }
    if (input->root_impact)
    {
        double values[1];
        if (parse_values(fields[6], 1u, values, 1) != 0 || values[0] > 1.0)
            return -1;
        row->baseline_root_reach = values[0];
        if (parse_values(fields[7], 1u, values, 1) != 0 || values[0] > 1.0)
            return -1;
        row->candidate_root_reach = values[0];
        if (parse_values(fields[8], 1u, values, 1) != 0)
            return -1;
        row->opportunity_mass = values[0];
        input->baseline_root_reach[index] = row->baseline_root_reach;
        input->candidate_root_reach[index] = row->candidate_root_reach;
        input->opportunity_mass[index] = row->opportunity_mass;
    }
    input->scenarios[index].context_hash = input->context_hash;
    input->scenarios[index].legal_actions_hash = input->legal_actions_hash;
    input->scenarios[index].scenario_hash = row->scenario_hash;
    input->scenarios[index].weight = row->weight;
    input->scenarios[index].action_ev = row->action_ev;
    input->scenarios[index].action_ev_standard_error =
        row->has_standard_errors ? row->action_ev_standard_error : NULL;
    return 0;
}

static int read_input(FILE *file, char *line, input_t *input)
{
    char *value = NULL;
    if (read_line(file, line, INPUT_LINE_BYTES) != 1)
        return -1;
    if (strcmp(line, "pe-population-root-impact-input/v1") == 0)
        input->root_impact = 1;
    else if (strcmp(line, "pe-population-robust-input/v1") != 0)
        return -1;
    if (
        read_key(file, line, INPUT_LINE_BYTES, "context_sha256", &value) != 0 ||
        !valid_hash(value))
        return -1;
    if (copy_bounded_string(input->context_hash, sizeof(input->context_hash),
                            value) != 0)
        return -1;
    if (read_key(file, line, INPUT_LINE_BYTES, "legal_actions_sha256", &value) != 0 ||
        !valid_hash(value))
        return -1;
    if (copy_bounded_string(input->legal_actions_hash,
                            sizeof(input->legal_actions_hash), value) != 0)
        return -1;
    if (read_key(file, line, INPUT_LINE_BYTES, "uncertainty_multiplier", &value) != 0 ||
        parse_double(value, &input->uncertainty_multiplier) != 0 ||
        input->uncertainty_multiplier < 0.0 || input->uncertainty_multiplier > 100.0)
        return -1;
    if (read_key(file, line, INPUT_LINE_BYTES, "action_ids", &value) != 0 ||
        parse_action_ids(value, input) != 0)
        return -1;
    if (input->root_impact)
    {
        if (read_key(file, line, INPUT_LINE_BYTES, "baseline_policy", &value) != 0 ||
            parse_values(value, input->action_count, input->baseline_policy, 1) != 0 ||
            read_key(file, line, INPUT_LINE_BYTES, "candidate_policy", &value) != 0 ||
            parse_values(value, input->action_count, input->candidate_policy, 1) != 0)
            return -1;
        input->baseline_root_reach = (double *)calloc(
            MAX_SCENARIOS, sizeof(*input->baseline_root_reach));
        input->candidate_root_reach = (double *)calloc(
            MAX_SCENARIOS, sizeof(*input->candidate_root_reach));
        input->opportunity_mass = (double *)calloc(
            MAX_SCENARIOS, sizeof(*input->opportunity_mass));
        if (!input->baseline_root_reach || !input->candidate_root_reach ||
            !input->opportunity_mass)
            return -1;
    }
    input->scenario_rows = (input_scenario_t *)calloc(
        MAX_SCENARIOS, sizeof(*input->scenario_rows));
    input->scenarios = (pe_population_ev_scenario_v1_t *)calloc(
        MAX_SCENARIOS, sizeof(*input->scenarios));
    if (!input->scenario_rows || !input->scenarios) return -1;
    while (1)
    {
        int status = read_line(file, line, INPUT_LINE_BYTES);
        if (status == 0) break;
        if (status < 0 || input->scenario_count >= MAX_SCENARIOS ||
            parse_scenario(line, input, input->scenario_count) != 0)
            return -1;
        ++input->scenario_count;
    }
    return !ferror(file) && input->scenario_count > 0u ? 0 : -1;
}

static int write_report(const input_t *input,
                        const pe_population_robust_result_v1_t *result)
{
    printf("{\"schema\":\"pe-population-robust-result/v1\",\"context_sha256\":\"%s\","
           "\"legal_actions_sha256\":\"%s\",\"uncertainty_multiplier\":%.17g,"
           "\"scenario_count\":%u,\"action_count\":%u,\"normalized_weight_sum\":%.17g,"
           "\"robust_action_index\":%u,\"actions\":[",
           input->context_hash, input->legal_actions_hash,
           input->uncertainty_multiplier, result->scenario_count,
           result->action_count, result->normalized_weight_sum,
           result->robust_action);
    for (size_t action = 0u; action < input->action_count; ++action)
    {
        if (action) putchar(',');
        printf("{\"id\":\"%s\",\"nominal_ev\":%.17g,"
               "\"worst_case_lower_ev\":%.17g,\"is_robust_choice\":%s}",
               input->action_ids[action], result->nominal_ev[action],
               result->worst_case_lower_ev[action],
               action == result->robust_action ? "true" : "false");
    }
    printf("],\"scenarios\":[");
    for (size_t index = 0u; index < input->scenario_count; ++index)
    {
        if (index) putchar(',');
        printf("{\"scenario_sha256\":\"%s\",\"model_sha256\":\"%s\","
               "\"weight\":%.17g,"
               "\"has_standard_errors\":%s}",
               input->scenario_rows[index].scenario_hash,
               input->scenario_rows[index].model_hash,
               input->scenario_rows[index].weight,
               input->scenario_rows[index].has_standard_errors ? "true" : "false");
    }
    puts("]}");
    return ferror(stdout) ? -1 : 0;
}

static int write_root_impact_report(
    const input_t *input,
    const pe_population_root_policy_comparison_v1_t *result)
{
    printf("{\"schema\":\"pe-population-root-impact-result/v1\","
           "\"context_sha256\":\"%s\",\"legal_actions_sha256\":\"%s\","
           "\"uncertainty_multiplier\":%.17g,\"scenario_count\":%u,"
           "\"normalized_weight_sum\":%.17g,\"scope\":{"
           "\"opponent_model_set\":\"declared finite scenarios only\","
           "\"global_strategy_improvement\":false,"
           "\"source_hashes_are_attestations\":false},"
           "\"baseline\":{\"nominal_root_ev\":%.17g,"
           "\"worst_case_lower_root_ev\":%.17g,"
           "\"weighted_q10_lower_root_ev\":%.17g,"
           "\"root_opportunity_mass\":%.17g},"
           "\"candidate\":{\"nominal_root_ev\":%.17g,"
           "\"worst_case_lower_root_ev\":%.17g,"
           "\"weighted_q10_lower_root_ev\":%.17g,"
           "\"root_opportunity_mass\":%.17g},"
           "\"nominal_delta_root_ev\":%.17g,"
           "\"worst_case_delta_root_ev\":%.17g,"
           "\"weighted_q10_delta_root_ev\":%.17g,\"scenarios\":[",
           input->context_hash, input->legal_actions_hash,
           input->uncertainty_multiplier, result->scenario_count,
           result->normalized_weight_sum,
           result->baseline.nominal_root_ev,
           result->baseline.worst_case_lower_root_ev,
           result->baseline.weighted_q10_lower_root_ev,
           result->baseline.root_opportunity_mass,
           result->candidate.nominal_root_ev,
           result->candidate.worst_case_lower_root_ev,
           result->candidate.weighted_q10_lower_root_ev,
           result->candidate.root_opportunity_mass,
           result->nominal_delta_root_ev,
           result->worst_case_delta_root_ev,
           result->weighted_q10_delta_root_ev);
    for (size_t index = 0u; index < input->scenario_count; ++index)
    {
        if (index) putchar(',');
        printf("{\"scenario_sha256\":\"%s\",\"model_sha256\":\"%s\","
               "\"weight\":%.17g,\"baseline_root_reach\":%.17g,"
               "\"candidate_root_reach\":%.17g,\"opportunity_mass\":%.17g,"
               "\"has_standard_errors\":%s}",
               input->scenario_rows[index].scenario_hash,
               input->scenario_rows[index].model_hash,
               input->scenario_rows[index].weight,
               input->scenario_rows[index].baseline_root_reach,
               input->scenario_rows[index].candidate_root_reach,
               input->scenario_rows[index].opportunity_mass,
               input->scenario_rows[index].has_standard_errors ? "true" : "false");
    }
    puts("]}");
    return ferror(stdout) ? -1 : 0;
}

int main(int argc, char **argv)
{
    FILE *file = NULL;
    char *line = (char *)malloc(INPUT_LINE_BYTES);
    input_t input = {0};
    pe_population_robust_result_v1_t result;
    pe_population_root_policy_comparison_v1_t root_result;
    int exit_status = 2;
    if (argc != 2)
    {
        fprintf(stderr, "usage: pe-population-robust normalized-input.tsv\n");
        goto done;
    }
    if (!line)
    {
        fprintf(stderr, "could not allocate bounded population input buffer\n");
        goto done;
    }
    file = fopen(argv[1], "rb");
    if (!file)
    {
        fprintf(stderr, "cannot open %s\n", argv[1]);
        goto done;
    }
    if (read_input(file, line, &input) != 0)
    {
        fprintf(stderr, "invalid population robust-evaluation input\n");
        goto done;
    }
    if (input.root_impact)
    {
        if (pe_population_compare_root_policies_v1(
                input.scenarios, input.scenario_count, input.action_count,
                input.uncertainty_multiplier, input.baseline_policy,
                input.candidate_policy, input.baseline_root_reach,
                input.candidate_root_reach, input.opportunity_mass,
                &root_result) != PE_POPULATION_MODEL_OK)
        {
            fprintf(stderr, "population root-impact comparison rejected the scenario set\n");
            goto done;
        }
        if (write_root_impact_report(&input, &root_result) != 0)
        {
            fprintf(stderr, "could not write population root-impact report\n");
            goto done;
        }
    }
    else if (pe_population_robust_evaluate_v1(
                 input.scenarios, input.scenario_count, input.action_count,
                 input.uncertainty_multiplier, &result) != PE_POPULATION_MODEL_OK)
    {
        fprintf(stderr, "population robust evaluation rejected the scenario set\n");
        goto done;
    }
    else if (write_report(&input, &result) != 0)
    {
        fprintf(stderr, "could not write population robust-evaluation report\n");
        goto done;
    }
    exit_status = 0;
done:
    if (file) fclose(file);
    free(input.scenarios);
    free(input.scenario_rows);
    free(input.baseline_root_reach);
    free(input.candidate_root_reach);
    free(input.opportunity_mass);
    free(line);
    return exit_status;
}
