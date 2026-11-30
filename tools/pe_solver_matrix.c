/*
 * Emit the plan resolver's compatibility matrix for registered methods and
 * execution axes. Capabilities are deliberately supplied as PE_CAP_ALL so
 * this reports logical plan compatibility, not the host's detected hardware.
 */

#include <poker_eval/solver/pe_capabilities.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_solver_plan.h>
#include <poker_eval/solver/pe_storage_policy.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PE_MATRIX_MAX_METHODS (PE_PRESET_COUNT + 2)

typedef struct {
    const char *name;
    pe_algorithm_preset_t preset;
    pe_dcfr_schedule_t dcfr_schedule;
    int custom_hs_dcfr;
} pe_matrix_method_t;

static void json_string(FILE *out, const char *text)
{
    const unsigned char *p = (const unsigned char *)(text ? text : "");
    fputc('"', out);
    while (*p) {
        if (*p == '"' || *p == '\\') {
            fputc('\\', out);
            fputc(*p, out);
        } else if (*p == '\n') {
            fputs("\\n", out);
        } else if (*p == '\r') {
            fputs("\\r", out);
        } else if (*p == '\t') {
            fputs("\\t", out);
        } else if (*p < 0x20) {
            fprintf(out, "\\u%04x", (unsigned int)*p);
        } else {
            fputc(*p, out);
        }
        ++p;
    }
    fputc('"', out);
}

static void remember_diagnostic(char examples[PE_DIAG_MAX][PE_DIAG_MESSAGE_MAX],
                                 size_t *count, const char *message)
{
    size_t i;
    size_t length;
    size_t compare;
    if (message == NULL || *message == '\0')
        return;
    for (i = 0; i < *count; ++i) {
        for (compare = 0; compare < PE_DIAG_MESSAGE_MAX - 1u; ++compare) {
            if (examples[i][compare] != message[compare])
                break;
            if (message[compare] == '\0')
                return;
        }
        if (compare == PE_DIAG_MESSAGE_MAX - 1u)
            return;
    }
    if (*count >= PE_DIAG_MAX)
        return;
    length = 0;
    while (length < PE_DIAG_MESSAGE_MAX - 1u && message[length] != '\0') {
        examples[*count][length] = message[length];
        ++length;
    }
    examples[*count][length] = '\0';
    ++(*count);
}

static size_t build_methods(pe_matrix_method_t *methods, size_t capacity)
{
    size_t count = 0;
    int preset;
    if (capacity < (size_t)PE_MATRIX_MAX_METHODS)
        return 0;
    for (preset = 0; preset < PE_PRESET_COUNT; ++preset) {
        methods[count].name = pe_preset_name((pe_algorithm_preset_t)preset);
        methods[count].preset = (pe_algorithm_preset_t)preset;
        methods[count].dcfr_schedule = PE_DCFR_SCHEDULE_FIXED;
        methods[count].custom_hs_dcfr = 0;
        ++count;
    }
    methods[count++] = (pe_matrix_method_t){"hs-dcfr-15", PE_PRESET_CUSTOM,
                                            PE_DCFR_SCHEDULE_HS15, 1};
    methods[count++] = (pe_matrix_method_t){"hs-dcfr-30", PE_PRESET_CUSTOM,
                                            PE_DCFR_SCHEDULE_HS30, 1};
    return count;
}

static void configure_method(pe_solver_config_t *cfg,
                             const pe_matrix_method_t *method)
{
    cfg->algorithm.preset = method->preset;
    if (method->custom_hs_dcfr) {
        cfg->algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        cfg->algorithm.regret = PE_REGRET_DCFR;
        cfg->algorithm.policy = PE_POLICY_REGRET_MATCHING;
        cfg->algorithm.averaging = PE_AVG_POWER;
        cfg->algorithm.dcfr_schedule = method->dcfr_schedule;
        cfg->algorithm.dcfr_schedule_horizon = 1000u;
    }
    else if (pe_preset_expand(method->preset, &cfg->algorithm) != 0) {
        /* build_methods only creates public presets and fixed custom variants. */
        cfg->algorithm.traversal = PE_TRAVERSAL_COUNT;
    }
}

static void print_algorithm_tuple(FILE *out, const pe_matrix_method_t *method)
{
    pe_solver_config_t cfg = pe_solver_config_default();
    configure_method(&cfg, method);
    fputs("\"algorithm_tuple\":{\"traversal\":", out);
    json_string(out, pe_traversal_name(cfg.algorithm.traversal));
    fputs(",\"regret\":", out);
    json_string(out, pe_regret_name(cfg.algorithm.regret));
    fputs(",\"policy\":", out);
    json_string(out, pe_policy_name(cfg.algorithm.policy));
    fputs(",\"averaging\":", out);
    json_string(out, pe_averaging_name(cfg.algorithm.averaging));
    fputs(",\"dcfr_schedule\":", out);
    json_string(out, pe_dcfr_schedule_name(cfg.algorithm.dcfr_schedule));
    fprintf(out, ",\"dcfr_schedule_horizon\":%lu,\"pcfr_schedule\":",
            (unsigned long)cfg.algorithm.dcfr_schedule_horizon);
    json_string(out, pe_pcfr_schedule_name(cfg.algorithm.pcfr_schedule));
    fprintf(out, ",\"pcfr_schedule_horizon\":%lu}",
            (unsigned long)cfg.algorithm.pcfr_schedule_horizon);
}

static void print_names(FILE *out)
{
    int i;
    fputs("{\"precision\":[", out);
    for (i = 0; i < PE_PREC_COUNT; ++i) {
        if (i) fputc(',', out);
        json_string(out, pe_precision_name((pe_precision_mode_t)i));
    }
    fputs("],\"storage_policy\":[", out);
    for (i = 0; i < PE_STORAGE_POLICY_COUNT; ++i) {
        if (i) fputc(',', out);
        json_string(out, pe_storage_policy_name((pe_storage_policy_t)i));
    }
    fputs("],\"stage_backend\":[", out);
    for (i = 0; i < PE_COMPUTE_COUNT; ++i) {
        if (i) fputc(',', out);
        json_string(out, pe_compute_kind_name((pe_compute_kind_t)i));
    }
    fputs("],\"deterministic\":[false,true],\"pruning\":[\"none\",\"rbp\"]}", out);
}

static int emit_method(FILE *out, const pe_matrix_method_t *method, int comma)
{
    const size_t combination_count =
        (size_t)PE_PREC_COUNT * (size_t)PE_STORAGE_POLICY_COUNT *
        (size_t)PE_COMPUTE_COUNT * (size_t)PE_COMPUTE_COUNT *
        (size_t)PE_COMPUTE_COUNT * 2u * (size_t)PE_PRUNE_COUNT;
    char *statuses = (char *)malloc(combination_count + 1u);
    size_t severity_counts[4] = {0, 0, 0, 0};
    char examples[PE_DIAG_MAX][PE_DIAG_MESSAGE_MAX];
    size_t example_count = 0;
    size_t index = 0;
    int precision, storage, traversal, update, terminal, deterministic, pruning;
    if (statuses == NULL)
        return -1;
    memset(examples, 0, sizeof(examples));

    for (precision = 0; precision < PE_PREC_COUNT; ++precision)
    for (storage = 0; storage < PE_STORAGE_POLICY_COUNT; ++storage)
    for (traversal = 0; traversal < PE_COMPUTE_COUNT; ++traversal)
    for (update = 0; update < PE_COMPUTE_COUNT; ++update)
    for (terminal = 0; terminal < PE_COMPUTE_COUNT; ++terminal)
    for (deterministic = 0; deterministic <= 1; ++deterministic)
    for (pruning = 0; pruning < PE_PRUNE_COUNT; ++pruning) {
        pe_solver_config_t cfg = pe_solver_config_default();
        pe_execution_plan_t plan;
        pe_diagnostics_t diag;
        pe_valid_severity_t severity;
        size_t d;

        configure_method(&cfg, method);
        cfg.algorithm.pruning = (pe_pruning_mode_t)pruning;
        cfg.execution.precision = (pe_precision_mode_t)precision;
        cfg.execution.storage_policy = (pe_storage_policy_t)storage;
        cfg.execution.backend = PE_COMPUTE_AUTO;
        cfg.execution.stages.traversal = (pe_compute_kind_t)traversal;
        cfg.execution.stages.update = (pe_compute_kind_t)update;
        cfg.execution.stages.terminal_eval = (pe_compute_kind_t)terminal;
        cfg.execution.deterministic = deterministic;
        severity = pe_plan_resolve(&cfg, PE_CAP_ALL, &plan, &diag);
        if ((unsigned int)severity > PE_VALID_ERROR) {
            free(statuses);
            return -1;
        }
        if (severity != PE_VALID_ERROR && !plan.valid) {
            severity = PE_VALID_ERROR;
            remember_diagnostic(examples, &example_count,
                                "resolver returned a non-error status without a valid plan");
        } else if (severity == PE_VALID_ERROR && plan.valid) {
            remember_diagnostic(examples, &example_count,
                                "resolver returned an error status with a valid plan");
        }
        statuses[index++] = (char)('0' + (unsigned int)severity);
        severity_counts[(unsigned int)severity]++;
        for (d = 0; d < diag.count; ++d)
            remember_diagnostic(examples, &example_count, diag.items[d].message);
    }
    statuses[index] = '\0';

    if (comma) fputc(',', out);
    fputs("{\"method\":", out);
    json_string(out, method->name);
    fputs(",\"kind\":", out);
    json_string(out, method->custom_hs_dcfr ? "custom-schedule-variant" : "registered-preset");
    fputc(',', out);
    print_algorithm_tuple(out, method);
    fputs(",\"combination_order\":[\"precision\",\"storage_policy\","
          "\"traversal_stage_backend\",\"update_stage_backend\","
          "\"terminal_eval_stage_backend\",\"deterministic\",\"pruning\"],", out);
    fprintf(out, "\"combination_count\":%lu,\"severity_counts\":{",
            (unsigned long)combination_count);
    json_string(out, pe_valid_severity_name(PE_VALID_OK));
    fprintf(out, ":%lu,", (unsigned long)severity_counts[PE_VALID_OK]);
    json_string(out, pe_valid_severity_name(PE_VALID_WARNING));
    fprintf(out, ":%lu,", (unsigned long)severity_counts[PE_VALID_WARNING]);
    json_string(out, pe_valid_severity_name(PE_VALID_FALLBACK));
    fprintf(out, ":%lu,", (unsigned long)severity_counts[PE_VALID_FALLBACK]);
    json_string(out, pe_valid_severity_name(PE_VALID_ERROR));
    fprintf(out, ":%lu},\"status_encoding\":\"one ASCII digit per combination: 0=ok, 1=warning, 2=fallback, 3=error\","
                 "\"statuses\":", (unsigned long)severity_counts[PE_VALID_ERROR]);
    json_string(out, statuses);
    fputs(",\"diagnostic_examples\":[", out);
    for (index = 0; index < example_count; ++index) {
        if (index) fputc(',', out);
        json_string(out, examples[index]);
    }
    fputs("]}", out);
    free(statuses);
    return ferror(out) ? -1 : 0;
}

int main(int argc, char **argv)
{
    pe_matrix_method_t methods[PE_MATRIX_MAX_METHODS];
    size_t method_count, i;
    FILE *out = stdout;
    const char *output_path = NULL;
    int write_error;
    if (argc == 3 && strcmp(argv[1], "--output") == 0)
        output_path = argv[2];
    else if (argc != 1) {
        fprintf(stderr, "usage: %s [--output PATH]\n", argv[0]);
        return 2;
    }
    if (output_path != NULL) {
        out = fopen(output_path, "w");
        if (out == NULL) {
            perror(output_path);
            return 1;
        }
    }
    method_count = build_methods(methods, PE_MATRIX_MAX_METHODS);
    if (method_count == 0) {
        if (out != stdout) fclose(out);
        return 1;
    }
    fputs("{\"schema_version\":1,\"resolver\":\"pe_plan_resolve\","
          "\"provided_capabilities\":\"PE_CAP_ALL (logical compatibility only)\","
          "\"runtime_backend_availability\":\"not_probed\",\"axes\":", out);
    print_names(out);
    fputs(",\"methods\":[", out);
    for (i = 0; i < method_count; ++i)
        if (emit_method(out, &methods[i], i != 0) != 0) {
            fprintf(stderr, "failed to enumerate resolver matrix for %s\n", methods[i].name);
            if (out != stdout) fclose(out);
            return 1;
        }
    fputs("]}\n", out);
    write_error = ferror(out);
    if (out != stdout && fclose(out) != 0) {
        perror(output_path);
        write_error = 1;
    }
    return write_error ? 1 : 0;
}
