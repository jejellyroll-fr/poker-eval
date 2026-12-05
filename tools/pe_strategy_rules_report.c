/* pe_strategy_rules_report - CSV adapter and JSON artifact for rule extraction. */

#include <poker_eval/solver/pe_hand_features.h>
#include <poker_eval/solver/pe_strategy_analysis.h>
#include <poker_eval/solver/pe_strategy_rules.h>
#include <poker_eval/solver/pe_strategy_scorecard.h>
#include "pe_sha256.h"

#include <errno.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if defined(_WIN32) && defined(_MSC_VER)
#define strtok_r strtok_s
#endif

#define RULES_TOOL_MAX_ROWS PE_STRATEGY_ANALYSIS_MAX_ROWS
#define RULES_TOOL_MAX_CANDIDATES 100000u
#define RULES_TOOL_MAX_LINE 4096u
#define RULES_TOOL_BATCH_ROWS 256u
#define RULES_TOOL_MAX_SWEEP_POINTS 32u

typedef struct rule_rows_t
{
    FILE *file;
    uint64_t row_count;
    uint64_t next_offset;
    uint32_t action_count;
    size_t line_number;
    mask_t hands[RULES_TOOL_BATCH_ROWS];
    double weights[RULES_TOOL_BATCH_ROWS];
    double probabilities[RULES_TOOL_BATCH_ROWS * PE_HF_MAX_ACTIONS];
    double conditional_evs[RULES_TOOL_BATCH_ROWS * PE_HF_MAX_ACTIONS];
    pe_strategy_rule_row_v1_t batch[RULES_TOOL_BATCH_ROWS];
} rule_rows_t;

typedef struct rule_cli_options_t
{
    const char *context_path;
    const char *rows_path;
    const char *heldout_context_path;
    const char *heldout_rows_path;
    const char *heldout_split_id;
    const char *json_path;
    const char *policy_rows_jsonl_path;
    const char *ev_provenance_hash;
    uint32_t hand_card_count;
    uint32_t feature_dimensions;
    size_t max_candidates;
    pe_strategy_rule_options_v1_t extraction;
    double sweep_baseline_fraction;
    double sweep_coverage_tolerance;
    double sweep_ev_loss_tolerance;
    double sweep_weight_ev_loss;
    double sweep_weight_uncovered;
    double sweep_weight_frequency_tv;
    double sweep_weight_complexity;
    double sweep_min_coverage;
    double sweep_max_total_variation;
    double sweep_max_ev_loss;
    size_t sweep_max_rules;
    uint64_t sweep_max_rule_complexity;
    uint64_t scorecard_keys[PE_STRATEGY_SCORECARD_MAX_PREDICATES];
    pe_strategy_scorecard_options_v1_t scorecard;
    int scorecard_mode;
    int scorecard_max_predicates_set;
    int scorecard_max_point_magnitude_set;
    int sweep_has_max_ev_loss;
    double sweep_fractions[RULES_TOOL_MAX_SWEEP_POINTS];
    size_t sweep_count;
} rule_cli_options_t;

typedef struct sweep_point_t
{
    double dominance_fraction;
    double covered_reach_fraction;
    double covered_weighted_total_variation;
    double conditional_ev_loss;
    double conditional_ev_source_delta;
    double conditional_ev_coverage;
    double objective;
    size_t qualifying_rules;
    uint64_t predicate_dimensions;
    uint64_t training_rows_read;
    uint64_t evaluation_rows_read;
    uint8_t total_variation_defined;
    uint8_t conditional_ev_defined;
    uint8_t conditional_ev_source_delta_defined;
    uint8_t feasible;
    uint8_t pareto_optimal;
    uint8_t comparison_defined;
    pe_strategy_rule_comparison_v1_t comparison;
} sweep_point_t;

typedef pe_strategy_rule_evaluation_v1_t rule_application_summary_t;

static int reset_rule_rows(rule_rows_t *rows);

static void usage(const char *program)
{
    fprintf(stderr,
        "Usage: %s --context-csv FILE --rows-csv FILE [--json FILE]\n"
        "       [--mode mixed|dominant] [--hand-card-count N]\n"
        "       [--feature-dimensions MASK] [--max-criteria N]\n"
        "       [--max-candidates N] [--max-rules N]\n"
        "       [--minimum-support-combos N] [--minimum-support-weight N]\n"
        "       [--minimum-weighted-probability N]\n"
        "       [--minimum-dominant-combo-fraction N]\n"
        "       [--minimum-probability-margin N]\n"
        "       [--sweep-dominance-fractions N,N,...]\n"
        "       [--sweep-baseline-dominance-fraction N]\n"
        "       [--sweep-coverage-tolerance N] [--sweep-ev-loss-tolerance N]\n"
        "       [--heldout-context-csv FILE --heldout-rows-csv FILE\n"
        "        --heldout-split-id LABEL]\n"
        "       [--sweep-weight-ev-loss N] [--sweep-weight-uncovered N]\n"
        "       [--sweep-weight-frequency-tv N] [--sweep-weight-complexity N]\n"
        "       [--sweep-min-coverage N] [--sweep-max-total-variation N]\n"
        "       [--sweep-max-ev-loss N] [--sweep-max-rules N]\n"
        "       [--sweep-max-rule-complexity N]\n"
        "       [--scorecard --scorecard-predicates KEY,...]\n"
        "       [--scorecard-max-predicates N] [--scorecard-max-abs-points N]\n"
        "       [--scorecard-max-total-point-magnitude N]\n"
        "       [--scorecard-min-ev-support-combos N]\n"
        "       [--scorecard-min-ev-support-weight N]\n"
        "       [--scorecard-threshold-min N] [--scorecard-threshold-max N]\n"
        "       [--scorecard-low-action N] [--scorecard-high-action N]\n"
        "       [--scorecard-tie-action N|abstain]\n"
        "       [--scorecard-min-ev-coverage N] [--scorecard-max-states N]\n"
        "       [--policy-rows-jsonl FILE]\n"
        "       [--conditional-ev-provenance sha256:HEX]\n"
        "Context CSV: pe-strategy-context/v1 sidecar emitted by pe-solution-report.\n"
        "Rows CSV: pe-strategy-rule-rows/v1; row columns are\n"
        "hand_mask,reach_weight,action_probabilities,conditional_action_ev\n"
        "Vectors use | separators and legal action order from the context.\n",
        program);
}

static int parse_fraction_list(const char *text, double *values,
                               size_t capacity, size_t *out_count)
{
    const char *cursor = text;
    size_t count = 0u;
    if (!text || !values || !out_count || capacity == 0u)
        return -1;
    while (*cursor)
    {
        char *end = NULL;
        double value;
        if (count == capacity)
            return -1;
        errno = 0;
        value = strtod(cursor, &end);
        if (end == cursor || errno == ERANGE || !isfinite(value) ||
            value < 0.0 || value > 1.0)
            return -1;
        values[count++] = value;
        if (*end == '\0')
            break;
        if (*end != ',' || end[1] == '\0')
            return -1;
        cursor = end + 1;
    }
    if (count == 0u)
        return -1;
    *out_count = count;
    return 0;
}

static int trim(char *text, size_t capacity)
{
    size_t length = 0u;
    size_t begin = 0u;
    while (length < capacity && text[length] != '\0')
        ++length;
    if (length == capacity)
        return -1;
    while (begin < length &&
           (text[begin] == ' ' || text[begin] == '\t' ||
            text[begin] == '\r' || text[begin] == '\n'))
        ++begin;
    while (length > begin &&
           (text[length - 1u] == ' ' || text[length - 1u] == '\t' ||
            text[length - 1u] == '\r' || text[length - 1u] == '\n'))
        --length;
    if (begin != 0u)
        memmove(text, text + begin, length - begin);
    text[length - begin] = '\0';
    return 0;
}

static int split_csv(char *line, size_t capacity, char **fields,
                     size_t expected)
{
    size_t count = 1u;
    fields[0] = line;
    for (size_t offset = 0u; offset < capacity && line[offset] != '\0';
         ++offset)
    {
        char *cursor = line + offset;
        if (*cursor == ',')
        {
            *cursor = '\0';
            if (count >= expected)
                return -1;
            fields[count++] = cursor + 1;
        }
    }
    if (count != expected)
        return -1;
    for (size_t i = 0u; i < count; ++i)
    {
        size_t offset = (size_t)(fields[i] - line);
        if (offset >= capacity || trim(fields[i], capacity - offset) != 0)
            return -1;
    }
    return 0;
}

static int parse_u64(const char *text, uint64_t *out)
{
    char *end = NULL;
    unsigned long long value;
    if (!text || !*text || !out || text[0] == '-')
        return -1;
    errno = 0;
    value = strtoull(text, &end, 0);
    if (errno || end == text || *end != '\0')
        return -1;
    *out = (uint64_t)value;
    return 0;
}

static int parse_size(const char *text, size_t *out)
{
    uint64_t value;
    if (parse_u64(text, &value) != 0 || value > (uint64_t)SIZE_MAX)
        return -1;
    *out = (size_t)value;
    return 0;
}

static int parse_u32(const char *text, uint32_t *out)
{
    uint64_t value;
    if (parse_u64(text, &value) != 0 || value > UINT32_MAX)
        return -1;
    *out = (uint32_t)value;
    return 0;
}

static int parse_i32(const char *text, int32_t *out)
{
    char *end = NULL;
    long value;
    if (!text || !*text || !out)
        return -1;
    errno = 0;
    value = strtol(text, &end, 10);
    if (errno || end == text || *end != '\0' ||
        value < INT32_MIN || value > INT32_MAX)
        return -1;
    *out = (int32_t)value;
    return 0;
}

static int parse_scorecard_keys(
    const char *text,
    uint64_t keys[PE_STRATEGY_SCORECARD_MAX_PREDICATES], size_t *out_count)
{
    char copy[1024];
    char *save = NULL;
    char *token;
    size_t count = 0u;
    if (!text || !*text || strlen(text) >= sizeof(copy) || !keys || !out_count)
        return -1;
    memcpy(copy, text, strlen(text) + 1u);
    token = strtok_r(copy, ",", &save);
    while (token)
    {
        if (count == PE_STRATEGY_SCORECARD_MAX_PREDICATES ||
            parse_u64(token, &keys[count]) != 0)
            return -1;
        ++count;
        token = strtok_r(NULL, ",", &save);
    }
    if (count == 0u)
        return -1;
    *out_count = count;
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
    if (errno || end == text || *end != '\0' || !isfinite(value))
        return -1;
    *out = value;
    return 0;
}

static int parse_vector(char *text, uint32_t action_count, double *out,
                        size_t capacity, int allow_empty)
{
    char *cursor = text;
    size_t count = 0u;
    if (allow_empty && text[0] == '\0')
        return 0;
    for (;;)
    {
        size_t length = 0u;
        while (length < capacity && cursor[length] != '\0' &&
               cursor[length] != '|')
            ++length;
        if (length == capacity)
            return -1;
        char *token_end = cursor + length;
        char *separator = *token_end == '|' ? token_end : NULL;
        char saved = *token_end;
        *token_end = '\0';
        if (count >= action_count)
            return -1;
        if (trim(cursor, length + 1u) != 0)
            return -1;
        if (parse_double(cursor, &out[count]) != 0)
            return -1;
        ++count;
        *token_end = saved;
        if (!separator)
            break;
        cursor = separator + 1;
        if (*cursor == '\0')
            return -1;
    }
    return count == action_count ? 1 : -1;
}

static int parse_hash(const char *text, char out[PE_STRATEGY_CONTEXT_HASH_BYTES])
{
    if (!text || strncmp(text, "sha256:", 7u) != 0)
        return -1;
    for (size_t i = 7u; i < PE_STRATEGY_CONTEXT_HASH_BYTES - 1u; ++i)
    {
        char value = text[i];
        if (!value || !((value >= '0' && value <= '9') ||
                        (value >= 'a' && value <= 'f') ||
                        (value >= 'A' && value <= 'F')))
            return -1;
        out[i] = value;
    }
    if (text[PE_STRATEGY_CONTEXT_HASH_BYTES - 1u] != '\0')
        return -1;
    for (size_t i = 0u; i < 7u; ++i)
        out[i] = text[i];
    out[PE_STRATEGY_CONTEXT_HASH_BYTES - 1u] = '\0';
    return 0;
}

static int read_context(const char *path, pe_strategy_context_v1_t *out)
{
    static const char schema[] = "schema,pe-strategy-context/v1";
    static const char columns[] =
        "decision_context_hash,game_id,variant_id,deck_card_count,street_id,"
        "acting_seat,seat_count,board_card_count,board_mask,legal_action_count,"
        "canonical_game_hash,game_tree_hash,frozen_policy_hash,"
        "ordered_history_hash,seat_state_hash,pot_commitments_stacks_hash,"
        "rules_hash,payoff_hash,rake_hash,antes_hash,legal_actions_hash,"
        "range_provenance_hash,chance_provenance_hash";
    FILE *file = fopen(path, "r");
    char line[RULES_TOOL_MAX_LINE];
    char *fields[23];
    size_t line_number = 0u;
    int data_rows = 0;
    if (!file || !out)
    {
        if (file) fclose(file);
        return -1;
    }
    memset(out, 0, sizeof(*out));
    while (fgets(line, sizeof(line), file))
    {
        ++line_number;
        if (!strchr(line, '\n') && !feof(file))
            goto fail;
        if (trim(line, sizeof(line)) != 0)
            goto fail;
        if (!line[0] || line[0] == '#')
            continue;
        if (line_number == 1u)
        {
            if (strcmp(line, schema) != 0)
                goto fail;
            continue;
        }
        if (line_number == 2u)
        {
            if (strcmp(line, columns) != 0)
                goto fail;
            continue;
        }
        if (++data_rows != 1 ||
            split_csv(line, sizeof(line), fields, 23u) != 0)
            goto fail;
        out->version = PE_STRATEGY_CONTEXT_VERSION_1;
        if (parse_u32(fields[1], &out->game_id) != 0 ||
            parse_u32(fields[2], &out->variant_id) != 0 ||
            parse_u32(fields[3], &out->deck_card_count) != 0 ||
            parse_u32(fields[4], &out->street_id) != 0 ||
            parse_u32(fields[5], &out->acting_seat) != 0 ||
            parse_u32(fields[6], &out->seat_count) != 0 ||
            parse_u32(fields[7], &out->board_card_count) != 0 ||
            parse_u64(fields[8], &out->board_mask) != 0 ||
            parse_u32(fields[9], &out->legal_action_count) != 0)
            goto fail;
        {
            char *hashes[] = {
                out->decision_context_hash, out->canonical_game_hash,
                out->game_tree_hash, out->frozen_policy_hash,
                out->ordered_history_hash, out->seat_state_hash,
                out->pot_commitments_stacks_hash, out->rules_hash,
                out->payoff_hash, out->rake_hash, out->antes_hash,
                out->legal_actions_hash, out->range_provenance_hash,
                out->chance_provenance_hash};
            const size_t indices[] = {0u, 10u, 11u, 12u, 13u, 14u, 15u,
                                      16u, 17u, 18u, 19u, 20u, 21u, 22u};
            for (size_t i = 0u; i < sizeof(indices) / sizeof(indices[0]); ++i)
                if (parse_hash(fields[indices[i]], hashes[i]) != 0)
                    goto fail;
        }
        if (!pe_strategy_context_v1_is_complete(out))
            goto fail;
    }
    if (ferror(file) || line_number < 3u || data_rows != 1)
        goto fail;
    fclose(file);
    return 0;
fail:
    fprintf(stderr, "Invalid strategy context sidecar near line %zu\n",
            line_number);
    fclose(file);
    return -1;
}

static int rule_row_line(char *line, size_t capacity, char **fields)
{
    return split_csv(line, capacity, fields, 4u);
}

static int count_rows(FILE *file, uint64_t *out_count)
{
    static const char schema[] = "schema,pe-strategy-rule-rows/v1";
    static const char columns[] =
        "hand_mask,reach_weight,action_probabilities,conditional_action_ev";
    char line[RULES_TOOL_MAX_LINE];
    size_t line_number = 0u;
    uint64_t rows = 0u;
    if (rewind(file), ferror(file))
        return -1;
    while (fgets(line, sizeof(line), file))
    {
        ++line_number;
        if (!strchr(line, '\n') && !feof(file))
            return -1;
        if (trim(line, sizeof(line)) != 0)
            return -1;
        if (!line[0] || line[0] == '#')
            continue;
        if (line_number == 1u)
        {
            if (strcmp(line, schema) != 0) return -1;
            continue;
        }
        if (line_number == 2u)
        {
            if (strcmp(line, columns) != 0) return -1;
            continue;
        }
        if (++rows > RULES_TOOL_MAX_ROWS)
        {
            errno = E2BIG;
            return -1;
        }
        if (strchr(line, ',') == NULL)
            return -1;
    }
    if (ferror(file) || line_number < 3u || rows == 0u)
        return -1;
    rewind(file);
    *out_count = rows;
    return 0;
}

static rule_rows_t *open_rule_rows(const char *path, uint32_t action_count)
{
    rule_rows_t *rows;
    char line[RULES_TOOL_MAX_LINE];
    if (!path || action_count == 0u || action_count > PE_HF_MAX_ACTIONS)
        return NULL;
    rows = (rule_rows_t *)calloc(1u, sizeof(*rows));
    if (!rows)
        return NULL;
    rows->file = fopen(path, "r");
    rows->action_count = action_count;
    if (!rows->file || count_rows(rows->file, &rows->row_count) != 0 ||
        !fgets(line, sizeof(line), rows->file) ||
        !fgets(line, sizeof(line), rows->file))
    {
        if (rows->file) fclose(rows->file);
        free(rows);
        return NULL;
    }
    rows->line_number = 2u;
    return rows;
}

static void close_rule_rows(rule_rows_t *rows)
{
    if (!rows) return;
    if (rows->file) fclose(rows->file);
    free(rows);
}

static int read_rows_batch(void *user_data, uint64_t offset,
                           pe_strategy_rule_row_v1_t *rows, size_t capacity,
                           size_t *out_count)
{
    rule_rows_t *source = (rule_rows_t *)user_data;
    size_t count = 0u;
    char line[RULES_TOOL_MAX_LINE];
    char *fields[4];
    if (!source || !rows || !out_count || capacity > RULES_TOOL_BATCH_ROWS ||
        (offset != source->next_offset &&
         !(offset == 0u && reset_rule_rows(source) == 0)))
        return -1;
    while (count < capacity && source->next_offset < source->row_count)
    {
        mask_t hand = 0u;
        double weight = 0.0;
        int has_ev;
        if (!fgets(line, sizeof(line), source->file))
            return -1;
        source->line_number++;
        if (!strchr(line, '\n') && !feof(source->file))
            return -1;
        if (trim(line, sizeof(line)) != 0)
            return -1;
        if (!line[0] || line[0] == '#')
            continue;
        if (source->next_offset == 0u)
        {
            /* The callback starts immediately after the two version rows. */
        }
        if (rule_row_line(line, sizeof(line), fields) != 0 ||
            parse_u64(fields[0], &hand) != 0 ||
            parse_double(fields[1], &weight) != 0 || weight < 0.0)
            return -1;
        {
            size_t slot = count;
            double *probabilities = &source->probabilities[
                slot * PE_HF_MAX_ACTIONS];
            double *evs = &source->conditional_evs[slot * PE_HF_MAX_ACTIONS];
            size_t probabilities_capacity = sizeof(line) -
                (size_t)(fields[2] - line);
            size_t ev_capacity = sizeof(line) -
                (size_t)(fields[3] - line);
            int parsed = parse_vector(fields[2], source->action_count,
                                      probabilities, probabilities_capacity, 0);
            if (parsed != 1)
                return -1;
            has_ev = parse_vector(fields[3], source->action_count, evs,
                                  ev_capacity, 1);
            if (has_ev < 0)
                return -1;
            source->hands[slot] = hand;
            source->weights[slot] = weight;
            source->batch[slot].hand = hand;
            source->batch[slot].reach_weight = weight;
            source->batch[slot].action_probabilities = probabilities;
            source->batch[slot].conditional_action_ev =
                has_ev ? evs : NULL;
            rows[count] = source->batch[slot];
        }
        ++count;
        ++source->next_offset;
    }
    *out_count = count;
    return count > 0u ? 0 : -1;
}

static const char *mode_name(pe_strategy_rule_mode_v1_t mode)
{
    return mode == PE_STRATEGY_RULE_DOMINANT_ACTION
        ? "dominant_action" : "mixed_distribution";
}

static void write_json_string(FILE *out, const char *text)
{
    fputc('"', out);
    for (; *text; ++text)
    {
        unsigned char byte = (unsigned char)*text;
        if (*text == '"' || *text == '\\') fputc('\\', out);
        if (byte < 0x20u) fprintf(out, "\\u%04x", (unsigned)byte);
        else fputc((int)byte, out);
    }
    fputc('"', out);
}

static void write_json_bool(FILE *out, int value)
{
    fputs(value ? "true" : "false", out);
}

static void write_json_vector(FILE *out, const double *values, uint32_t count)
{
    fputc('[', out);
    for (uint32_t i = 0u; i < count; ++i)
    {
        if (i) fputc(',', out);
        fprintf(out, "%.17g", values[i]);
    }
    fputc(']', out);
}

static void write_absence_reasons(FILE *out, uint32_t reasons)
{
    struct reason_name_t { uint32_t bit; const char *name; };
    static const struct reason_name_t names[] = {
        {PE_STRATEGY_RULE_ABSENCE_NO_SOURCE_MASS, "no_source_mass"},
        {PE_STRATEGY_RULE_ABSENCE_NO_CANDIDATE, "no_candidate"},
        {PE_STRATEGY_RULE_ABSENCE_SUPPORT, "support"},
        {PE_STRATEGY_RULE_ABSENCE_THRESHOLD, "threshold"},
        {PE_STRATEGY_RULE_ABSENCE_COMPLEXITY, "complexity"},
        {PE_STRATEGY_RULE_ABSENCE_BUDGET, "budget"},
        {PE_STRATEGY_RULE_ABSENCE_DATA_UNAVAILABLE, "data_unavailable"}};
    int first = 1;
    fputc('[', out);
    for (size_t i = 0u; i < sizeof(names) / sizeof(names[0]); ++i)
        if ((reasons & names[i].bit) != 0u)
        {
            if (!first) fputc(',', out);
            write_json_string(out, names[i].name);
            first = 0;
        }
    fputc(']', out);
}

static void write_candidate(FILE *out,
                            const pe_strategy_rule_candidate_v1_t *candidate,
                            uint32_t action_count)
{
    char predicate[512];
    (void)pe_hf_key_format(candidate->predicate_key, predicate,
                           sizeof(predicate));
    fprintf(out, "{\"predicate_dimensions\":%u,\"predicate_key\":\"0x%016llx\","
                 "\"predicate\":",
            candidate->predicate_dimensions,
            (unsigned long long)candidate->predicate_key);
    write_json_string(out, predicate);
    fprintf(out, ",\"support_combos\":%zu,\"positive_reach_combos\":%zu,"
                 "\"support_weight\":%.17g,\"weighted_action_mass\":",
            candidate->support_combos, candidate->positive_reach_combos,
            candidate->support_weight);
    write_json_vector(out, candidate->weighted_action_mass, action_count);
    fputs(",\"mean_action_probability\":", out);
    write_json_vector(out, candidate->mean_action_probability, action_count);
    fputs(",\"dominant_combo_fraction\":", out);
    write_json_vector(out, candidate->dominant_combo_fraction, action_count);
    fputs(",\"dominant_action\":", out);
    if (candidate->dominant_action < 0) fputs("null", out);
    else fprintf(out, "%d", candidate->dominant_action);
    fprintf(out, ",\"dominant_probability_margin\":%.17g,"
                 "\"qualifies\":",
            candidate->dominant_probability_margin);
    write_json_bool(out, candidate->qualifies != 0u);
    fprintf(out, ",\"conditional_ev_combos\":%zu,"
                 "\"conditional_ev_weight\":%.17g,"
                 "\"mean_conditional_action_ev\":",
            candidate->conditional_ev_combos, candidate->conditional_ev_weight);
    if (candidate->conditional_ev_weight > 0.0)
        write_json_vector(out, candidate->mean_conditional_action_ev,
                          action_count);
    else
    {
        fputc('[', out);
        for (uint32_t action = 0u; action < action_count; ++action)
        {
            if (action) fputc(',', out);
            fputs("null", out);
        }
        fputc(']', out);
    }
    fputc('}', out);
}

static int summarize_application(
    const pe_strategy_rule_source_v1_t *source,
    const pe_strategy_rule_result_v1_t *rules,
    rule_rows_t *rows,
    rule_application_summary_t *summary)
{
    if (!source || !rules || !rows || !summary || !rules->complete)
        return -1;
    rewind(rows->file);
    {
        char line[RULES_TOOL_MAX_LINE];
        if (!fgets(line, sizeof(line), rows->file) ||
            !fgets(line, sizeof(line), rows->file))
            return -1;
    }
    rows->next_offset = 0u;
    rows->line_number = 2u;
    return pe_strategy_rules_evaluate_source_v1(source, rules, summary) ==
            PE_STRATEGY_RULE_OK && summary->complete
        ? 0 : -1;
}

static void write_application(FILE *out,
                              const rule_application_summary_t *summary,
                              uint32_t action_count)
{
    pe_strategy_rule_fallback_summary_v1_t fallback_summary;
    fputs("{\"status\":\"complete\",\"rows_total\":", out);
    fprintf(out, "%llu,\"rows_covered\":%llu,"
                 "\"rows_uncovered\":%llu,\"rows_positive_reach\":%llu,"
                 "\"rows_positive_reach_covered\":%llu,"
                 "\"rows_overlapping\":%llu,\"overlap_matches\":%llu,"
                 "\"rows_conflicting\":%llu,\"reach_weight_total\":%.17g,"
                 "\"reach_weight_covered\":%.17g,"
                 "\"source_action_mass_covered\":",
            (unsigned long long)summary->rows_read,
            (unsigned long long)summary->rows_covered,
            (unsigned long long)summary->rows_abstained,
            (unsigned long long)summary->rows_positive_reach,
            (unsigned long long)summary->rows_positive_reach_covered,
            (unsigned long long)summary->rows_with_overlap,
            (unsigned long long)summary->overlap_matches,
            (unsigned long long)summary->rows_with_conflict,
            summary->total_reach_weight, summary->covered_reach_weight);
    write_json_vector(out, summary->source_action_mass_covered, action_count);
    fputs(",\"source_action_mass_omitted\":", out);
    {
        double omitted[PE_HF_MAX_ACTIONS] = {0.0};
        for (uint32_t a = 0u; a < action_count; ++a)
            omitted[a] = summary->actions[a].uncovered_source_action_mass;
        write_json_vector(out, omitted, action_count);
    }
    fputs(",\"predicted_action_mass_covered\":", out);
    {
        double predicted[PE_HF_MAX_ACTIONS] = {0.0};
        double matched[PE_HF_MAX_ACTIONS] = {0.0};
        double omitted[PE_HF_MAX_ACTIONS] = {0.0};
        for (uint32_t a = 0u; a < action_count; ++a)
        {
            predicted[a] = summary->actions[a].predicted_action_mass;
            matched[a] = summary->actions[a].matched_action_mass;
            omitted[a] = summary->actions[a].omitted_source_mass;
        }
        write_json_vector(out, predicted, action_count);
        fputs(",\"matched_action_mass\":", out);
        write_json_vector(out, matched, action_count);
        fputs(",\"omitted_source_mass\":", out);
        write_json_vector(out, omitted, action_count);
    }
    fputs(",\"action_precision\":[", out);
    for (uint32_t a = 0u; a < action_count; ++a)
    {
        if (a) fputc(',', out);
        if (summary->actions[a].precision_defined)
            fprintf(out, "%.17g", summary->actions[a].precision);
        else
            fputs("null", out);
    }
    fputs("],\"action_recall\":[", out);
    for (uint32_t a = 0u; a < action_count; ++a)
    {
        if (a) fputc(',', out);
        if (summary->actions[a].recall_defined)
            fprintf(out, "%.17g", summary->actions[a].recall);
        else
            fputs("null", out);
    }
    fputs("],\"covered_total_variation\":", out);
    if (summary->total_variation_defined)
        fprintf(out, "%.17g", summary->covered_weighted_total_variation);
    else
        fputs("null", out);
    fprintf(out, ",\"conditional_ev_rule_rows\":%llu,"
                 "\"conditional_ev_rule_reach_weight\":%.17g,"
                 "\"conditional_ev_rule_loss_weighted\":",
            (unsigned long long)summary->conditional_ev_rule_rows,
            summary->conditional_ev_rule_reach_weight);
    if (summary->conditional_ev_rule_metrics_defined)
        fprintf(out, "%.17g", summary->conditional_ev_rule_loss_weighted);
    else
        fputs("null", out);
    fputs(",\"conditional_ev_source_delta_weighted\":", out);
    if (summary->conditional_ev_rule_metrics_defined)
        fprintf(out, "%.17g", summary->conditional_ev_source_delta_weighted);
    else
        fputs("null", out);
    fprintf(out, ",\"conditional_ev_rule_metrics_defined\":%s",
            summary->conditional_ev_rule_metrics_defined ? "true" : "false");
    fputs(",\"source_policy_fallback_profile\":{"
          "\"scope\":\"frozen_source_rows\",\"complete\":", out);
    if (pe_strategy_rules_summarize_fallback_v1(
            summary, PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY,
            &fallback_summary) == PE_STRATEGY_RULE_OK)
    {
        fprintf(out, "%s,\"rows_resolved\":%llu,\"rows_fallback\":%llu,"
                     "\"reach_weight_resolved\":%.17g,"
                     "\"reach_weight_fallback\":%.17g,"
                     "\"total_variation\":",
                fallback_summary.complete ? "true" : "false",
                (unsigned long long)fallback_summary.rows_resolved,
                (unsigned long long)fallback_summary.rows_fallback,
                fallback_summary.resolved_reach_weight,
                fallback_summary.fallback_reach_weight);
        if (fallback_summary.total_variation_defined)
            fprintf(out, "%.17g",
                    fallback_summary.resolved_weighted_total_variation);
        else
            fputs("null", out);
    }
    else
        fputs("false,\"rows_resolved\":0,\"rows_fallback\":0,"
              "\"reach_weight_resolved\":0,\"reach_weight_fallback\":0,"
              "\"total_variation\":null", out);
    fputc('}', out);
    fputc('}', out);
}

static void write_report(FILE *out, const pe_strategy_rule_result_v1_t *result,
                         uint64_t row_count, const char *ev_hash,
                         const char *source_rows_sha256,
                         size_t candidate_capacity,
                         const rule_application_summary_t *application,
                         const pe_strategy_rule_options_v1_t *options)
{
    size_t qualifying = 0u;
    fputs("{\"schema\":\"pe-strategy-rules/v1\",\"status\":", out);
    write_json_string(out, result->complete ? "complete" :
                      result->budget_exhausted ? "budget_exhausted" : "incomplete");
    fputs(",\"mode\":", out);
    write_json_string(out, mode_name(result->mode));
    fputs(",\"source_rows_sha256\":", out);
    if (source_rows_sha256)
        write_json_string(out, source_rows_sha256);
    else
        fputs("null", out);
    fprintf(out, ",\"complete\":%s,\"budget_exhausted\":%s,"
                 "\"rules_limited\":%s,\"rows_expected\":%llu,"
                 "\"rows_read\":%llu,\"candidate_count\":%zu,"
                 "\"qualifying_rules\":",
            result->complete ? "true" : "false",
            result->budget_exhausted ? "true" : "false",
            result->rules_limited ? "true" : "false",
            (unsigned long long)row_count, (unsigned long long)result->rows_read,
            result->candidate_count);
    for (size_t i = 0u; i < result->candidate_count; ++i)
        if (result->candidates[i].qualifies) ++qualifying;
    fprintf(out, "%zu,\"settings\":{\"max_criteria\":%u,"
                 "\"max_candidates\":%zu,\"max_rules\":%zu,"
                 "\"minimum_support_combos\":%zu,"
                 "\"minimum_support_weight\":%.17g,"
                 "\"minimum_weighted_probability\":%.17g,"
                 "\"minimum_dominant_combo_fraction\":%.17g,"
                 "\"minimum_probability_margin\":%.17g},"
                 "\"context\":{\"decision_context_hash\":",
            qualifying, options->max_criteria, candidate_capacity,
            options->max_rules, options->minimum_support_combos,
            options->minimum_support_weight,
            options->minimum_weighted_probability,
            options->minimum_dominant_combo_fraction,
            options->minimum_probability_margin);
    write_json_string(out, result->context.decision_context_hash);
    fputs(",\"ordered_history_hash\":", out);
    write_json_string(out, result->context.ordered_history_hash);
    fprintf(out, ",\"acting_seat\":%u,\"board_mask\":\"0x%016llx\","
                 "\"legal_action_count\":%u,\"feature_dimensions\":%u},"
                 "\"conditional_ev\":{\"kind\":",
            result->context.acting_seat,
            (unsigned long long)result->context.board_mask,
            result->action_count, result->feature_dimensions);
    write_json_string(out, result->ev_kind ==
        PE_STRATEGY_EV_CONDITIONAL_ACTION ? "conditional_action" : "unavailable");
    fputs(",\"provenance_hash\":", out);
    if (ev_hash) write_json_string(out, ev_hash);
    else fputs("null", out);
    fprintf(out, ",\"rows_with_conditional_ev\":%llu,"
                 "\"conditional_ev_reach_weight\":%.17g},\"source_action_mass\":",
            (unsigned long long)result->rows_with_conditional_ev,
            result->conditional_ev_reach_weight);
    write_json_vector(out, result->source_action_mass, result->action_count);
    fputs(",\"application\":", out);
    if (application)
        write_application(out, application, result->action_count);
    else
        fputs("{\"status\":\"not_run_incomplete\"}", out);
    fputs(",\"action_absence_reasons\":[", out);
    for (uint32_t action = 0u; action < result->action_count; ++action)
    {
        if (action) fputc(',', out);
        fprintf(out, "{\"action\":%u,\"reasons\":", action);
        write_absence_reasons(out, result->action_absence_reasons[action]);
        fputc('}', out);
    }
    fputs("],\"candidates\":[", out);
    for (size_t i = 0u; i < result->candidate_count; ++i)
    {
        if (i) fputc(',', out);
        write_candidate(out, &result->candidates[i], result->action_count);
    }
    fputs("]}\n", out);
}

static void write_scorecard_report(
    FILE *out, const pe_strategy_context_v1_t *context,
    const pe_strategy_scorecard_options_v1_t *options,
    const pe_strategy_scorecard_v1_t *scorecard,
    uint64_t rows_expected,
    pe_strategy_rule_status_v1_t search_status,
    const char *training_hash, const char *heldout_split_id,
    const char *heldout_hash,
    const pe_strategy_scorecard_validation_v1_t *heldout_validation,
    pe_strategy_rule_status_v1_t validation_status)
{
    uint64_t point_magnitude = 0u;
    int has_model = scorecard->version == PE_STRATEGY_SCORECARD_VERSION_1;
    const char *status = search_status == PE_STRATEGY_RULE_OK
        ? "complete" : search_status == PE_STRATEGY_RULE_ERR_BUDGET
        ? "search_incomplete" : "no_feasible_scorecard";
    fputs("{\"schema\":\"pe-strategy-scorecard/v1\",\"status\":", out);
    write_json_string(out, status);
    fprintf(out, ",\"complete\":%s,\"optimality\":",
            has_model && scorecard->complete ? "true" : "false");
    write_json_string(out, has_model && scorecard->complete
        ? "exhaustive_over_declared_integer_space" : "not_proven");
    fprintf(out, ",\"rows_expected\":%llu,\"source\":{"
                 "\"context_hash\":",
            (unsigned long long)rows_expected);
    write_json_string(out, context->decision_context_hash);
    fputs(",\"policy_hash\":", out);
    write_json_string(out, context->frozen_policy_hash);
    fputs(",\"legal_actions_hash\":", out);
    write_json_string(out, context->legal_actions_hash);
    fprintf(out, ",\"board_mask\":\"0x%016llx\","
                 "\"board_card_count\":%u,\"feature_dimensions\":%u},"
                 "\"conditional_ev_provenance\":",
            (unsigned long long)context->board_mask,
            context->board_card_count,
            has_model ? scorecard->feature_dimensions : 0u);
    if (has_model)
        write_json_string(out, scorecard->ev_provenance_hash);
    else
        fputs("null", out);
    fputs(",\"search_budget\":{\"max_states\":", out);
    fprintf(out, "%llu,\"states_examined\":%llu,\"exhausted\":%s},",
            (unsigned long long)options->max_search_states,
            (unsigned long long)scorecard->search_states_examined,
            scorecard->budget_exhausted ? "true" : "false");
    fputs("\"constraints\":{\"candidate_predicates\":[", out);
    for (size_t i = 0u; i < options->predicate_count; ++i)
    {
        char predicate[512];
        if (i) fputc(',', out);
        (void)pe_hf_key_format(options->predicate_keys[i], predicate,
                               sizeof(predicate));
        fprintf(out, "{\"key\":\"0x%016llx\",\"predicate\":",
                (unsigned long long)options->predicate_keys[i]);
        write_json_string(out, predicate);
        fputc('}', out);
    }
    fprintf(out, "],\"max_predicates\":%u,\"max_abs_points\":%d,"
                 "\"max_total_point_magnitude\":%llu,"
                 "\"minimum_ev_support_combos\":%llu,"
                 "\"minimum_ev_support_weight\":%.17g,"
                 "\"threshold_min\":%d,\"threshold_max\":%d,"
                 "\"minimum_ev_coverage\":%.17g},\"actions\":{"
                 "\"low_score\":%u,\"high_score\":%u,\"tie\":",
            options->max_predicates, options->max_abs_points,
            (unsigned long long)options->max_total_point_magnitude,
            (unsigned long long)options->minimum_ev_support_combos,
            options->minimum_ev_support_weight,
            options->threshold_min, options->threshold_max,
            options->minimum_ev_coverage,
            options->low_score_action, options->high_score_action);
    if (options->tie_action < 0)
        write_json_string(out, "abstain");
    else
        fprintf(out, "%d", options->tie_action);
    fputs("},\"scorecard\":", out);
    if (!has_model)
        fputs("null", out);
    else
    {
        fprintf(out, "{\"version\":%u,\"feature_revision\":%u,"
                     "\"threshold\":%d,\"threshold_min\":%d,"
                     "\"threshold_max\":%d,\"priority\":%u,"
                     "\"exception_count\":%u,\"validation_status\":%s,"
                     "\"predicates\":[",
                scorecard->version, scorecard->feature_revision,
                scorecard->threshold, scorecard->threshold_min,
                scorecard->threshold_max, scorecard->priority,
                scorecard->exception_count,
                scorecard->validation_status ? "\"validated\"" : "\"incomplete\"");
        for (uint32_t i = 0u; i < scorecard->predicate_count; ++i)
        {
            char predicate[512];
            if (i) fputc(',', out);
            (void)pe_hf_key_format(scorecard->predicates[i].feature_key,
                                   predicate, sizeof(predicate));
            fprintf(out, "{\"key\":\"0x%016llx\",\"predicate\":",
                    (unsigned long long)scorecard->predicates[i].feature_key);
            write_json_string(out, predicate);
            fprintf(out, ",\"points\":%d}",
                    scorecard->predicates[i].points);
            point_magnitude += (uint64_t)abs(scorecard->predicates[i].points);
        }
        fprintf(out, "],\"complexity\":{\"predicate_count\":%u,"
                     "\"point_magnitude\":%llu,\"exceptions\":%u,"
                     "\"priority\":%u}},\"metrics\":{"
                     "\"ev_coverage\":%.17g,\"mean_local_ev_loss\":%.17g,"
                     "\"signed_scorecard_minus_source\":%.17g,"
                     "\"uncertainty\":\"not_provided_by_source\","
                     "\"known_ev_reach\":%.17g,\"covered_ev_reach\":%.17g,"
                     "\"rows_with_ev\":%llu,\"rows_without_ev\":%llu}",
                scorecard->predicate_count,
                (unsigned long long)point_magnitude,
                scorecard->exception_count, scorecard->priority,
                scorecard->ev_coverage, scorecard->mean_local_ev_loss,
                scorecard->signed_source_delta,
                scorecard->total_ev_reach_weight,
                scorecard->covered_ev_reach_weight,
                (unsigned long long)scorecard->rows_with_ev,
                (unsigned long long)scorecard->rows_without_ev);
    }
    fputs(",\"game_certificate\":{\"status\":\"not_evaluated\","
          "\"global_exploitability\":null},\"training_rows_sha256\":", out);
    if (training_hash)
        write_json_string(out, training_hash);
    else
        fputs("null", out);
    fputs(",\"evaluation_split\":{\"kind\":", out);
    write_json_string(out, heldout_hash ? "held_out" : "not_run");
    fputs(",\"id\":", out);
    if (heldout_split_id)
        write_json_string(out, heldout_split_id);
    else
        fputs("null", out);
    fputs(",\"membership\":", out);
    write_json_string(out, heldout_hash ? "caller_declared" : "not_applicable");
    fputs(",\"rows_sha256\":", out);
    if (heldout_hash)
        write_json_string(out, heldout_hash);
    else
        fputs("null", out);
    fputs("},\"heldout_validation\":", out);
    if (!heldout_validation)
        fputs("{\"status\":\"not_run\"}", out);
    else
    {
        const char *validation_name =
            validation_status == PE_STRATEGY_RULE_OK ? "complete" :
            validation_status == PE_STRATEGY_RULE_ERR_UNRESOLVED
                ? "no_positive_ev_support" : "incomplete";
        fputs("{\"status\":", out);
        write_json_string(out, validation_name);
        fprintf(out,
                ",\"complete\":%s,\"rows_expected\":%llu,"
                "\"rows_evaluated\":%llu,\"rows_with_ev\":%llu,"
                "\"rows_without_ev\":%llu,\"rows_resolved\":%llu,"
                "\"rows_abstained\":%llu,\"zero_reach_rows\":%llu,"
                "\"total_reach_weight\":%.17g,"
                "\"resolved_reach_weight\":%.17g,"
                "\"has_reach_evidence\":%s,\"policy_coverage\":%.17g,"
                "\"known_ev_reach_weight\":%.17g,"
                "\"covered_ev_reach_weight\":%.17g,\"ev_coverage\":",
                heldout_validation->complete ? "true" : "false",
                (unsigned long long)heldout_validation->rows_expected,
                (unsigned long long)heldout_validation->rows_evaluated,
                (unsigned long long)heldout_validation->rows_with_ev,
                (unsigned long long)heldout_validation->rows_without_ev,
                (unsigned long long)heldout_validation->rows_resolved,
                (unsigned long long)heldout_validation->rows_abstained,
                (unsigned long long)heldout_validation->zero_reach_rows,
                heldout_validation->total_reach_weight,
                heldout_validation->resolved_reach_weight,
                heldout_validation->has_total_reach_weight ? "true" : "false",
                heldout_validation->policy_coverage,
                heldout_validation->known_ev_reach_weight,
                heldout_validation->covered_ev_reach_weight);
        if (heldout_validation->has_known_ev_reach)
            fprintf(out, "%.17g", heldout_validation->ev_coverage);
        else
            fputs("null", out);
        fputs(",\"mean_local_ev_loss_when_covered\":", out);
        if (heldout_validation->has_covered_ev_reach)
            fprintf(out, "%.17g",
                    heldout_validation->mean_local_ev_loss_when_covered);
        else
            fputs("null", out);
        fputs(",\"signed_scorecard_minus_source_when_covered\":", out);
        if (heldout_validation->has_covered_ev_reach)
            fprintf(out, "%.17g",
                    heldout_validation->signed_scorecard_minus_source_when_covered);
        else
            fputs("null", out);
        fputs(",\"frequency_total_variation_when_covered\":", out);
        if (heldout_validation->has_covered_ev_reach)
            fprintf(out, "%.17g",
                    heldout_validation->mean_frequency_total_variation_when_covered);
        else
            fputs("null", out);
        fputs(",\"frequency_total_variation_when_resolved\":", out);
        if (heldout_validation->has_frequency_reach)
            fprintf(out, "%.17g",
                    heldout_validation->mean_frequency_total_variation_when_resolved);
        else
            fputs("null", out);
        fputs("}", out);
    }
    fputs("}\n", out);
}

static int parse_cli(int argc, char **argv, rule_cli_options_t *options)
{
    memset(options, 0, sizeof(*options));
    options->hand_card_count = 4u;
    options->feature_dimensions = PE_HF_BUCKET_STRUCTURE;
    options->max_candidates = 4096u;
    options->extraction.version = PE_STRATEGY_RULES_VERSION_1;
    options->extraction.max_criteria = 2u;
    options->extraction.max_rules = 256u;
    options->extraction.minimum_support_combos = 2u;
    options->extraction.minimum_support_weight = 0.0;
    options->extraction.minimum_weighted_probability = 0.70;
    options->extraction.minimum_dominant_combo_fraction = 0.70;
    options->extraction.minimum_probability_margin = 0.10;
    options->extraction.mode = PE_STRATEGY_RULE_MIXED_DISTRIBUTION;
    options->scorecard.version = PE_STRATEGY_SCORECARD_VERSION_1;
    options->scorecard.predicate_keys = options->scorecard_keys;
    options->scorecard.max_predicates = 0u;
    options->scorecard.max_abs_points = 2;
    options->scorecard.minimum_ev_support_combos = 1u;
    options->scorecard.threshold_min = -8;
    options->scorecard.threshold_max = 8;
    options->scorecard.low_score_action = 0u;
    options->scorecard.high_score_action = 1u;
    options->scorecard.tie_action = 0;
    options->scorecard.minimum_ev_coverage = 1.0;
    options->scorecard.max_search_states = 100000u;
    options->sweep_baseline_fraction = 0.70;
    options->sweep_coverage_tolerance = 0.02;
    options->sweep_ev_loss_tolerance = 0.01;
    options->sweep_weight_ev_loss = 0.0;
    options->sweep_weight_uncovered = 1.0;
    options->sweep_weight_frequency_tv = 1.0;
    options->sweep_weight_complexity = 0.01;
    options->sweep_min_coverage = 0.0;
    options->sweep_max_total_variation = 1.0;
    options->sweep_max_ev_loss = 0.0;
    options->sweep_max_rules = SIZE_MAX;
    options->sweep_max_rule_complexity = UINT64_MAX;
    for (int i = 1; i < argc; ++i)
    {
        const char *value = NULL;
        if (strcmp(argv[i], "--context-csv") == 0 && i + 1 < argc)
            options->context_path = argv[++i];
        else if (strcmp(argv[i], "--rows-csv") == 0 && i + 1 < argc)
            options->rows_path = argv[++i];
        else if (strcmp(argv[i], "--json") == 0 && i + 1 < argc)
            options->json_path = argv[++i];
        else if (strcmp(argv[i], "--policy-rows-jsonl") == 0 && i + 1 < argc)
            options->policy_rows_jsonl_path = argv[++i];
        else if (strcmp(argv[i], "--mode") == 0 && i + 1 < argc)
        {
            value = argv[++i];
            if (strcmp(value, "mixed") == 0)
                options->extraction.mode = PE_STRATEGY_RULE_MIXED_DISTRIBUTION;
            else if (strcmp(value, "dominant") == 0)
                options->extraction.mode = PE_STRATEGY_RULE_DOMINANT_ACTION;
            else return 0;
        }
        else if (strcmp(argv[i], "--hand-card-count") == 0 && i + 1 < argc)
        {
            if (parse_u32(argv[++i], &options->hand_card_count) != 0) return 0;
        }
        else if (strcmp(argv[i], "--feature-dimensions") == 0 && i + 1 < argc)
        {
            if (parse_u32(argv[++i], &options->feature_dimensions) != 0) return 0;
        }
        else if (strcmp(argv[i], "--max-criteria") == 0 && i + 1 < argc)
        {
            if (parse_u32(argv[++i], &options->extraction.max_criteria) != 0) return 0;
        }
        else if (strcmp(argv[i], "--max-candidates") == 0 && i + 1 < argc)
        {
            if (parse_size(argv[++i], &options->max_candidates) != 0) return 0;
        }
        else if (strcmp(argv[i], "--max-rules") == 0 && i + 1 < argc)
        {
            if (parse_size(argv[++i], &options->extraction.max_rules) != 0) return 0;
        }
        else if (strcmp(argv[i], "--minimum-support-combos") == 0 && i + 1 < argc)
        {
            if (parse_size(argv[++i], &options->extraction.minimum_support_combos) != 0) return 0;
        }
        else if (strcmp(argv[i], "--minimum-support-weight") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->extraction.minimum_support_weight) != 0) return 0;
        }
        else if (strcmp(argv[i], "--minimum-weighted-probability") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->extraction.minimum_weighted_probability) != 0) return 0;
        }
        else if (strcmp(argv[i], "--minimum-dominant-combo-fraction") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->extraction.minimum_dominant_combo_fraction) != 0) return 0;
        }
        else if (strcmp(argv[i], "--minimum-probability-margin") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->extraction.minimum_probability_margin) != 0) return 0;
        }
        else if (strcmp(argv[i], "--sweep-dominance-fractions") == 0 && i + 1 < argc)
        {
            if (parse_fraction_list(argv[++i], options->sweep_fractions,
                                    RULES_TOOL_MAX_SWEEP_POINTS,
                                    &options->sweep_count) != 0) return 0;
        }
        else if (strcmp(argv[i], "--sweep-baseline-dominance-fraction") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->sweep_baseline_fraction) != 0 ||
                options->sweep_baseline_fraction < 0.0 ||
                options->sweep_baseline_fraction > 1.0) return 0;
        }
        else if (strcmp(argv[i], "--sweep-coverage-tolerance") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->sweep_coverage_tolerance) != 0 ||
                options->sweep_coverage_tolerance < 0.0) return 0;
        }
        else if (strcmp(argv[i], "--sweep-ev-loss-tolerance") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->sweep_ev_loss_tolerance) != 0 ||
                options->sweep_ev_loss_tolerance < 0.0) return 0;
        }
        else if (strcmp(argv[i], "--sweep-weight-ev-loss") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->sweep_weight_ev_loss) != 0 ||
                options->sweep_weight_ev_loss < 0.0) return 0;
        }
        else if (strcmp(argv[i], "--sweep-weight-uncovered") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->sweep_weight_uncovered) != 0 ||
                options->sweep_weight_uncovered < 0.0) return 0;
        }
        else if (strcmp(argv[i], "--sweep-weight-frequency-tv") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->sweep_weight_frequency_tv) != 0 ||
                options->sweep_weight_frequency_tv < 0.0) return 0;
        }
        else if (strcmp(argv[i], "--sweep-weight-complexity") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->sweep_weight_complexity) != 0 ||
                options->sweep_weight_complexity < 0.0) return 0;
        }
        else if (strcmp(argv[i], "--sweep-min-coverage") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->sweep_min_coverage) != 0 ||
                options->sweep_min_coverage < 0.0 ||
                options->sweep_min_coverage > 1.0) return 0;
        }
        else if (strcmp(argv[i], "--sweep-max-total-variation") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->sweep_max_total_variation) != 0 ||
                options->sweep_max_total_variation < 0.0 ||
                options->sweep_max_total_variation > 1.0) return 0;
        }
        else if (strcmp(argv[i], "--sweep-max-ev-loss") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->sweep_max_ev_loss) != 0 ||
                options->sweep_max_ev_loss < 0.0) return 0;
            options->sweep_has_max_ev_loss = 1;
        }
        else if (strcmp(argv[i], "--sweep-max-rules") == 0 && i + 1 < argc)
        {
            if (parse_size(argv[++i], &options->sweep_max_rules) != 0) return 0;
        }
        else if (strcmp(argv[i], "--sweep-max-rule-complexity") == 0 && i + 1 < argc)
        {
            size_t value;
            if (parse_size(argv[++i], &value) != 0) return 0;
            options->sweep_max_rule_complexity = (uint64_t)value;
        }
        else if (strcmp(argv[i], "--heldout-rows-csv") == 0 && i + 1 < argc)
            options->heldout_rows_path = argv[++i];
        else if (strcmp(argv[i], "--heldout-context-csv") == 0 && i + 1 < argc)
            options->heldout_context_path = argv[++i];
        else if (strcmp(argv[i], "--heldout-split-id") == 0 && i + 1 < argc)
            options->heldout_split_id = argv[++i];
        else if (strcmp(argv[i], "--conditional-ev-provenance") == 0 && i + 1 < argc)
            options->ev_provenance_hash = argv[++i];
        else if (strcmp(argv[i], "--scorecard") == 0)
            options->scorecard_mode = 1;
        else if (strcmp(argv[i], "--scorecard-predicates") == 0 && i + 1 < argc)
        {
            if (parse_scorecard_keys(argv[++i], options->scorecard_keys,
                                     &options->scorecard.predicate_count) != 0)
                return 0;
        }
        else if (strcmp(argv[i], "--scorecard-max-predicates") == 0 && i + 1 < argc)
        {
            if (parse_u32(argv[++i], &options->scorecard.max_predicates) != 0)
                return 0;
            options->scorecard_max_predicates_set = 1;
        }
        else if (strcmp(argv[i], "--scorecard-max-abs-points") == 0 && i + 1 < argc)
        {
            if (parse_i32(argv[++i], &options->scorecard.max_abs_points) != 0)
                return 0;
        }
        else if (strcmp(argv[i], "--scorecard-max-total-point-magnitude") == 0 && i + 1 < argc)
        {
            if (parse_u64(argv[++i],
                          &options->scorecard.max_total_point_magnitude) != 0)
                return 0;
            options->scorecard_max_point_magnitude_set = 1;
        }
        else if (strcmp(argv[i], "--scorecard-min-ev-support-combos") == 0 && i + 1 < argc)
        {
            if (parse_u64(argv[++i],
                          &options->scorecard.minimum_ev_support_combos) != 0)
                return 0;
        }
        else if (strcmp(argv[i], "--scorecard-min-ev-support-weight") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i],
                             &options->scorecard.minimum_ev_support_weight) != 0)
                return 0;
        }
        else if (strcmp(argv[i], "--scorecard-threshold-min") == 0 && i + 1 < argc)
        {
            if (parse_i32(argv[++i], &options->scorecard.threshold_min) != 0)
                return 0;
        }
        else if (strcmp(argv[i], "--scorecard-threshold-max") == 0 && i + 1 < argc)
        {
            if (parse_i32(argv[++i], &options->scorecard.threshold_max) != 0)
                return 0;
        }
        else if (strcmp(argv[i], "--scorecard-low-action") == 0 && i + 1 < argc)
        {
            if (parse_u32(argv[++i], &options->scorecard.low_score_action) != 0)
                return 0;
        }
        else if (strcmp(argv[i], "--scorecard-high-action") == 0 && i + 1 < argc)
        {
            if (parse_u32(argv[++i], &options->scorecard.high_score_action) != 0)
                return 0;
        }
        else if (strcmp(argv[i], "--scorecard-tie-action") == 0 && i + 1 < argc)
        {
            const char *tie = argv[++i];
            if (strcmp(tie, "abstain") == 0)
                options->scorecard.tie_action = -1;
            else if (parse_i32(tie, &options->scorecard.tie_action) != 0)
                return 0;
        }
        else if (strcmp(argv[i], "--scorecard-min-ev-coverage") == 0 && i + 1 < argc)
        {
            if (parse_double(argv[++i], &options->scorecard.minimum_ev_coverage) != 0)
                return 0;
        }
        else if (strcmp(argv[i], "--scorecard-max-states") == 0 && i + 1 < argc)
        {
            if (parse_u64(argv[++i], &options->scorecard.max_search_states) != 0)
                return 0;
        }
        else
            return 0;
    }
    options->scorecard.predicate_keys = options->scorecard_keys;
    if (!options->scorecard_max_predicates_set)
        options->scorecard.max_predicates =
            (uint32_t)options->scorecard.predicate_count;
    if (!options->scorecard_max_point_magnitude_set)
        options->scorecard.max_total_point_magnitude =
            (uint64_t)options->scorecard.max_predicates *
            (uint64_t)options->scorecard.max_abs_points;
    return options->context_path && options->rows_path &&
        options->max_candidates > 0u &&
        options->max_candidates <= RULES_TOOL_MAX_CANDIDATES &&
        options->extraction.max_rules <= options->max_candidates &&
        options->extraction.max_rules > 0u &&
        ((!options->heldout_context_path && !options->heldout_rows_path &&
          !options->heldout_split_id) ||
         (options->heldout_rows_path && options->heldout_split_id &&
          options->heldout_split_id[0] != '\0' &&
          ((options->sweep_count > 0u && !options->scorecard_mode &&
            !options->heldout_context_path) ||
           (options->scorecard_mode && options->heldout_context_path)))) &&
        (!options->scorecard_mode ||
         (options->ev_provenance_hash && options->sweep_count == 0u &&
          (!options->heldout_rows_path || options->heldout_context_path))) &&
        (!options->policy_rows_jsonl_path ||
         (!options->scorecard_mode && options->sweep_count == 0u &&
          strcmp(options->policy_rows_jsonl_path, options->rows_path) != 0 &&
          strcmp(options->policy_rows_jsonl_path, options->context_path) != 0 &&
          (!options->json_path || strcmp(options->policy_rows_jsonl_path,
                                         options->json_path) != 0))) &&
        (options->sweep_count == 0u ||
         (options->extraction.mode == PE_STRATEGY_RULE_DOMINANT_ACTION &&
          options->max_candidates <= 20000u &&
          (options->sweep_weight_ev_loss +
           options->sweep_weight_uncovered +
           options->sweep_weight_frequency_tv +
           options->sweep_weight_complexity > 0.0)));
}

static int reset_rule_rows(rule_rows_t *rows)
{
    char line[RULES_TOOL_MAX_LINE];
    if (!rows || !rows->file)
        return -1;
    rewind(rows->file);
    if (!fgets(line, sizeof(line), rows->file) ||
        !fgets(line, sizeof(line), rows->file))
        return -1;
    rows->next_offset = 0u;
    rows->line_number = 2u;
    return 0;
}

static size_t qualifying_rule_count(const pe_strategy_rule_result_v1_t *rules)
{
    size_t count = 0u;
    for (size_t i = 0u; i < rules->candidate_count; ++i)
        if (rules->candidates[i].qualifies) ++count;
    return count;
}

static uint64_t qualifying_predicate_dimensions(
    const pe_strategy_rule_result_v1_t *rules)
{
    uint64_t dimensions = 0u;
    for (size_t i = 0u; i < rules->candidate_count; ++i)
    {
        uint64_t mask;
        if (!rules->candidates[i].qualifies) continue;
        mask = rules->candidates[i].predicate_dimensions;
        while (mask != 0u)
        {
            mask &= mask - 1u;
            if (dimensions == UINT64_MAX) return UINT64_MAX;
            ++dimensions;
        }
    }
    return dimensions;
}

static int point_dominates(const sweep_point_t *left,
                           const sweep_point_t *right, int use_ev)
{
    int strictly_better = 0;
    double left_axes[4] = {1.0 - left->covered_reach_fraction,
                           left->covered_weighted_total_variation,
                           (double)left->qualifying_rules +
                               (double)left->predicate_dimensions,
                           left->conditional_ev_loss};
    double right_axes[4] = {1.0 - right->covered_reach_fraction,
                            right->covered_weighted_total_variation,
                            (double)right->qualifying_rules +
                                (double)right->predicate_dimensions,
                            right->conditional_ev_loss};
    size_t axes = use_ev ? 4u : 3u;
    for (size_t axis = 0u; axis < axes; ++axis)
    {
        if (left_axes[axis] > right_axes[axis] + 1e-12) return 0;
        if (left_axes[axis] + 1e-12 < right_axes[axis])
            strictly_better = 1;
    }
    return strictly_better;
}

static void write_sweep_point(FILE *out, const sweep_point_t *point,
                              int selected,
                              const pe_strategy_rule_comparison_v1_t *comparison)
{
    fprintf(out,
            "{\"minimum_dominant_combo_fraction\":%.17g,"
            "\"complete\":true,\"feasible\":%s,\"pareto_optimal\":%s,"
            "\"selected\":%s,\"training_rows_read\":%llu,"
            "\"evaluation_rows_read\":%llu,\"qualifying_rules\":%zu,"
            "\"predicate_dimensions\":%llu,\"covered_reach_fraction\":%.17g,"
            "\"covered_weighted_total_variation\":",
            point->dominance_fraction, point->feasible ? "true" : "false",
            point->pareto_optimal ? "true" : "false",
            selected ? "true" : "false",
            (unsigned long long)point->training_rows_read,
            (unsigned long long)point->evaluation_rows_read,
            point->qualifying_rules,
            (unsigned long long)point->predicate_dimensions,
            point->covered_reach_fraction);
    if (point->total_variation_defined)
        fprintf(out, "%.17g", point->covered_weighted_total_variation);
    else fputs("null", out);
    fputs(",\"conditional_ev_coverage\":", out);
    if (point->conditional_ev_defined)
        fprintf(out, "%.17g", point->conditional_ev_coverage);
    else fputs("null", out);
    fputs(",\"conditional_ev_rule_loss_per_reach\":", out);
    if (point->conditional_ev_defined)
        fprintf(out, "%.17g", point->conditional_ev_loss);
    else fputs("null", out);
    fputs(",\"conditional_ev_source_delta_per_reach\":", out);
    if (point->conditional_ev_source_delta_defined)
        fprintf(out, "%.17g", point->conditional_ev_source_delta);
    else fputs("null", out);
    fputs(",\"objective_score\":", out);
    if (isfinite(point->objective)) fprintf(out, "%.17g", point->objective);
    else fputs("null", out);
    fputs(",\"comparison_to_baseline\":", out);
    if (comparison)
    {
        fprintf(out, "{\"matched_coverage\":%s,\"matched_complexity\":%s,"
                     "\"economic_metrics_defined\":%s,"
                     "\"matched_tradeoff_comparable\":%s,"
                     "\"coverage_difference\":%.17g,"
                     "\"complexer_minus_simpler_ev_loss\":",
                comparison->matched_coverage ? "true" : "false",
                comparison->matched_complexity ? "true" : "false",
                comparison->economic_metrics_defined ? "true" : "false",
                comparison->matched_tradeoff_comparable ? "true" : "false",
                comparison->coverage_difference);
        if (comparison->economic_metrics_defined)
            fprintf(out, "%.17g", comparison->complexer_minus_simpler_ev_loss);
        else fputs("null", out);
        fprintf(out, ",\"simpler_economic_advantage\":%d}",
                comparison->simpler_economic_advantage);
    }
    else fputs("null", out);
    fputc('}', out);
}

static void write_pareto_point(FILE *out,
                               const pe_strategy_rule_tradeoff_point_v1_t *point,
                               int is_baseline, size_t sweep_index,
                               double dominance_fraction)
{
    if (is_baseline)
        fputs("{\"kind\":\"baseline\"", out);
    else
        fprintf(out, "{\"kind\":\"sweep\",\"index\":%zu,"
                     "\"dominance_fraction\":%.17g",
                sweep_index, dominance_fraction);
    fprintf(out, ",\"covered_reach_fraction\":%.17g,"
                 "\"qualifying_rule_count\":%llu,"
                 "\"conditional_ev_rule_loss_per_reach\":",
            point->covered_reach_weight / point->total_reach_weight,
            (unsigned long long)point->rule_count);
    if (point->conditional_ev_loss_defined)
        fprintf(out, "%.17g", point->conditional_ev_loss_per_reach);
    else
        fputs("null", out);
    fputc('}', out);
}

static int run_rule_point(const pe_strategy_rule_source_v1_t *training_source,
                          rule_rows_t *training_rows,
                          const pe_strategy_rule_source_v1_t *evaluation_source,
                          rule_rows_t *evaluation_rows,
                          pe_strategy_rule_options_v1_t *options,
                          pe_strategy_rule_candidate_v1_t *candidates,
                          size_t capacity,
                          pe_strategy_rule_result_v1_t *result,
                          pe_strategy_rule_evaluation_v1_t *evaluation)
{
    pe_strategy_rule_status_v1_t status;
    if (reset_rule_rows(training_rows) != 0)
        return PE_STRATEGY_RULE_ERR_READ;
    status = pe_strategy_rules_extract_v1(training_source, options, candidates,
                                           capacity, result);
    if (status != PE_STRATEGY_RULE_OK)
        return status;
    if (reset_rule_rows(evaluation_rows) != 0)
        return PE_STRATEGY_RULE_ERR_READ;
    status = pe_strategy_rules_evaluate_source_v1(
        evaluation_source, result, evaluation);
    if (status != PE_STRATEGY_RULE_OK || !evaluation->complete)
        return status == PE_STRATEGY_RULE_OK ? PE_STRATEGY_RULE_ERR_READ : status;
    return PE_STRATEGY_RULE_OK;
}

static int write_sweep_report(
    FILE *out, const rule_cli_options_t *cli,
    const pe_strategy_rule_source_v1_t *training_source,
    rule_rows_t *training_rows,
    const pe_strategy_rule_source_v1_t *evaluation_source,
    rule_rows_t *evaluation_rows,
    const char training_hash[72], const char evaluation_hash[72],
    pe_strategy_rule_candidate_v1_t *candidates,
    pe_strategy_rule_candidate_v1_t *baseline_candidates)
{
    pe_strategy_rule_options_v1_t options = cli->extraction;
    pe_strategy_rule_result_v1_t baseline_rules = {0};
    pe_strategy_rule_evaluation_v1_t baseline_eval = {0};
    pe_strategy_rule_result_v1_t result = {0};
    pe_strategy_rule_evaluation_v1_t evaluation = {0};
    pe_strategy_rule_comparison_input_v1_t compare_input = {0};
    pe_strategy_rule_comparison_v1_t comparison;
    pe_strategy_rule_tradeoff_point_v1_t tradeoff_points[
        RULES_TOOL_MAX_SWEEP_POINTS + 1u] = {{0}};
    uint8_t pareto_front[RULES_TOOL_MAX_SWEEP_POINTS + 1u] = {0};
    sweep_point_t points[RULES_TOOL_MAX_SWEEP_POINTS] = {{0}};
    uint32_t pareto_objectives = 0u;
    size_t selected_index = SIZE_MAX;
    size_t feasible_pareto_count = 0u;
    int use_ev = cli->sweep_weight_ev_loss > 0.0 ||
                 cli->sweep_has_max_ev_loss;
    int status;

    if (use_ev && evaluation_source->ev_kind !=
                      PE_STRATEGY_EV_CONDITIONAL_ACTION)
    {
        fprintf(stderr,
                "Economic sweep objectives require conditional-action EVs; "
                "disable EV scoring for a frequency-only sweep.\n");
        return 2;
    }

    options.minimum_dominant_combo_fraction = cli->sweep_baseline_fraction;
    status = run_rule_point(training_source, training_rows, evaluation_source,
                            evaluation_rows, &options, baseline_candidates,
                            cli->max_candidates, &baseline_rules,
                            &baseline_eval);
    if (status != PE_STRATEGY_RULE_OK)
    {
        fprintf(stderr, "Sweep baseline failed with status %d.\n", status);
        return status == PE_STRATEGY_RULE_ERR_BUDGET ? 3 : 1;
    }
    baseline_rules.candidates = baseline_candidates;
    tradeoff_points[0].version = PE_STRATEGY_RULES_VERSION_1;
    tradeoff_points[0].rule_count = qualifying_rule_count(&baseline_rules);
    tradeoff_points[0].covered_reach_weight = baseline_eval.covered_reach_weight;
    tradeoff_points[0].total_reach_weight = baseline_eval.total_reach_weight;
    tradeoff_points[0].conditional_ev_reach_weight =
        baseline_eval.conditional_ev_rule_reach_weight;
    if (baseline_eval.conditional_ev_rule_metrics_defined &&
        baseline_eval.conditional_ev_rule_reach_weight > 0.0)
    {
        tradeoff_points[0].conditional_ev_loss_per_reach =
            baseline_eval.conditional_ev_rule_loss_weighted /
            baseline_eval.conditional_ev_rule_reach_weight;
        tradeoff_points[0].conditional_ev_loss_defined = 1u;
    }
    fprintf(out, "{\"schema\":\"pe-strategy-rule-sweep/v2\","
                 "\"status\":\"complete\",\"scope\":\"frozen_source_rows\","
                 "\"mode\":\"dominant_action\","
                 "\"baseline_dominance_fraction\":%.17g,"
                 "\"coverage_tolerance\":%.17g,\"ev_loss_tolerance\":%.17g,"
                 "\"decision_context_hash\":",
            cli->sweep_baseline_fraction,
            cli->sweep_coverage_tolerance, cli->sweep_ev_loss_tolerance);
    write_json_string(out, training_source->context->decision_context_hash);
    fputs(",\"training_rows_sha256\":", out);
    write_json_string(out, training_hash);
    fputs(",\"evaluation_split\":{\"kind\":", out);
    write_json_string(out, cli->heldout_rows_path ? "held_out" : "in_sample");
    fputs(",\"id\":", out);
    write_json_string(out, cli->heldout_rows_path
        ? cli->heldout_split_id : "in_sample");
    fprintf(out, ",\"rows\":%llu,\"rows_sha256\":",
            (unsigned long long)evaluation_source->row_count);
    write_json_string(out, evaluation_hash);
    fputs("}", out);
    fprintf(out,
            ",\"objective_scope\":\"%s\","
            "\"objective_weights\":{\"ev_loss\":%.17g,"
            "\"uncovered_reach\":%.17g,"
            "\"frequency_total_variation\":%.17g,"
            "\"rule_complexity\":%.17g},"
            "\"constraints\":{\"minimum_coverage\":%.17g,"
            "\"maximum_total_variation\":%.17g,\"maximum_ev_loss\":",
            use_ev ? "economic_and_frequency" : "frequency_only",
            cli->sweep_weight_ev_loss, cli->sweep_weight_uncovered,
            cli->sweep_weight_frequency_tv, cli->sweep_weight_complexity,
            cli->sweep_min_coverage, cli->sweep_max_total_variation);
    if (cli->sweep_has_max_ev_loss)
        fprintf(out, "%.17g", cli->sweep_max_ev_loss);
    else fputs("null", out);
    fprintf(out,
            ",\"maximum_rules\":%zu,\"maximum_rule_complexity\":%llu},"
            "\"baseline_rule_count\":%zu,\"sweep_point_count\":%zu",
            cli->sweep_max_rules,
            (unsigned long long)cli->sweep_max_rule_complexity,
            qualifying_rule_count(&baseline_rules), cli->sweep_count);
    for (size_t i = 0u; i < cli->sweep_count; ++i)
    {
        pe_strategy_rule_status_v1_t comparison_status;
        options.minimum_dominant_combo_fraction = cli->sweep_fractions[i];
        status = run_rule_point(training_source, training_rows,
                                evaluation_source, evaluation_rows,
                                &options, candidates,
                                cli->max_candidates, &result, &evaluation);
        if (status != PE_STRATEGY_RULE_OK)
        {
            fprintf(stderr, "Sweep point %zu failed with status %d.\n", i, status);
            return status == PE_STRATEGY_RULE_ERR_BUDGET ? 3 : 1;
        }
        result.candidates = candidates;
        tradeoff_points[i + 1u].version = PE_STRATEGY_RULES_VERSION_1;
        tradeoff_points[i + 1u].rule_count = qualifying_rule_count(&result);
        tradeoff_points[i + 1u].covered_reach_weight =
            evaluation.covered_reach_weight;
        tradeoff_points[i + 1u].total_reach_weight =
            evaluation.total_reach_weight;
        tradeoff_points[i + 1u].conditional_ev_reach_weight =
            evaluation.conditional_ev_rule_reach_weight;
        if (evaluation.conditional_ev_rule_metrics_defined &&
            evaluation.conditional_ev_rule_reach_weight > 0.0)
        {
            tradeoff_points[i + 1u].conditional_ev_loss_per_reach =
                evaluation.conditional_ev_rule_loss_weighted /
                evaluation.conditional_ev_rule_reach_weight;
            tradeoff_points[i + 1u].conditional_ev_loss_defined = 1u;
        }
        compare_input.version = PE_STRATEGY_RULES_VERSION_1;
        if (qualifying_rule_count(&baseline_rules) <=
            qualifying_rule_count(&result))
        {
            compare_input.simpler_rules = &baseline_rules;
            compare_input.simpler_evaluation = &baseline_eval;
            compare_input.complexer_rules = &result;
            compare_input.complexer_evaluation = &evaluation;
        }
        else
        {
            compare_input.simpler_rules = &result;
            compare_input.simpler_evaluation = &evaluation;
            compare_input.complexer_rules = &baseline_rules;
            compare_input.complexer_evaluation = &baseline_eval;
        }
        compare_input.coverage_tolerance = cli->sweep_coverage_tolerance;
        compare_input.ev_loss_tolerance = cli->sweep_ev_loss_tolerance;
        comparison_status = pe_strategy_rules_compare_v1(&compare_input,
                                                          &comparison);
        if (comparison_status != PE_STRATEGY_RULE_OK)
            return 1;

        sweep_point_t *point = &points[i];
        point->dominance_fraction = cli->sweep_fractions[i];
        point->training_rows_read = result.rows_read;
        point->evaluation_rows_read = evaluation.rows_read;
        point->qualifying_rules = qualifying_rule_count(&result);
        point->predicate_dimensions = qualifying_predicate_dimensions(&result);
        point->covered_reach_fraction = evaluation.total_reach_weight > 0.0
            ? evaluation.covered_reach_weight / evaluation.total_reach_weight
            : 0.0;
        point->total_variation_defined = evaluation.total_variation_defined;
        point->covered_weighted_total_variation =
            evaluation.total_variation_defined
                ? evaluation.covered_weighted_total_variation : 1.0;
        point->conditional_ev_defined =
            evaluation.conditional_ev_rule_metrics_defined &&
            evaluation.conditional_ev_rule_reach_weight > 0.0;
        if (point->conditional_ev_defined)
        {
            point->conditional_ev_loss =
                evaluation.conditional_ev_rule_loss_weighted /
                evaluation.conditional_ev_rule_reach_weight;
            point->conditional_ev_coverage = evaluation.total_reach_weight > 0.0
                ? evaluation.conditional_ev_reach_weight /
                      evaluation.total_reach_weight
                : 0.0;
            point->conditional_ev_source_delta =
                evaluation.conditional_ev_source_delta_weighted /
                evaluation.conditional_ev_rule_reach_weight;
            point->conditional_ev_source_delta_defined = 1u;
        }
        point->feasible = evaluation.total_reach_weight > 0.0 &&
            point->total_variation_defined &&
            point->covered_reach_fraction + 1e-12 >= cli->sweep_min_coverage &&
            point->covered_weighted_total_variation <=
                cli->sweep_max_total_variation + 1e-12 &&
            point->qualifying_rules <= cli->sweep_max_rules &&
            point->predicate_dimensions <= cli->sweep_max_rule_complexity;
        if (cli->sweep_has_max_ev_loss)
            point->feasible = (uint8_t)(point->feasible &&
                point->conditional_ev_defined &&
                point->conditional_ev_loss <= cli->sweep_max_ev_loss + 1e-12);
        if (use_ev &&
            (evaluation.rows_with_conditional_ev != evaluation.rows_read ||
             evaluation.rows_abstained != 0u || !point->conditional_ev_defined))
            point->feasible = 0u;
        if (point->feasible)
        {
            double ev_term = use_ev ? cli->sweep_weight_ev_loss *
                                      point->conditional_ev_loss : 0.0;
            point->objective = ev_term + cli->sweep_weight_uncovered *
                (1.0 - point->covered_reach_fraction) +
                cli->sweep_weight_frequency_tv *
                    point->covered_weighted_total_variation +
                cli->sweep_weight_complexity *
                    ((double)point->qualifying_rules +
                     (double)point->predicate_dimensions);
            if (!isfinite(point->objective))
            {
                point->feasible = 0u;
                point->objective = NAN;
            }
            else if (selected_index == SIZE_MAX ||
                point->objective < points[selected_index].objective - 1e-12 ||
                (fabs(point->objective - points[selected_index].objective) <= 1e-12 &&
                 point->dominance_fraction <
                     points[selected_index].dominance_fraction))
                selected_index = i;
        }
        else point->objective = NAN;
        point->pareto_optimal = point->feasible;
        point->comparison = comparison;
        point->comparison_defined = 1u;

        tradeoff_points[i + 1u].version = PE_STRATEGY_RULES_VERSION_1;
        tradeoff_points[i + 1u].rule_count = point->qualifying_rules;
        tradeoff_points[i + 1u].covered_reach_weight =
            evaluation.covered_reach_weight;
        tradeoff_points[i + 1u].total_reach_weight =
            evaluation.total_reach_weight;
        tradeoff_points[i + 1u].conditional_ev_reach_weight =
            evaluation.conditional_ev_rule_reach_weight;
        if (point->conditional_ev_defined)
        {
            tradeoff_points[i + 1u].conditional_ev_loss_per_reach =
                point->conditional_ev_loss;
            tradeoff_points[i + 1u].conditional_ev_loss_defined = 1u;
        }
    }
    for (size_t i = 0u; i < cli->sweep_count; ++i)
        if (points[i].feasible)
            for (size_t j = 0u; j < cli->sweep_count; ++j)
                if (i != j && points[j].feasible &&
                    point_dominates(&points[j], &points[i], use_ev))
                {
                    points[i].pareto_optimal = 0u;
                    break;
                }
    for (size_t i = 0u; i < cli->sweep_count; ++i)
        if (points[i].pareto_optimal) ++feasible_pareto_count;
    fputs(",\"best_point_index\":", out);
    if (selected_index == SIZE_MAX) fputs("null", out);
    else fprintf(out, "%zu", selected_index);
    fprintf(out, ",\"feasible_pareto_point_count\":%zu,"
                 "\"feasible_pareto_points\":[", feasible_pareto_count);
    {
        int first = 1;
        for (size_t i = 0u; i < cli->sweep_count; ++i)
            if (points[i].pareto_optimal)
            {
                if (!first) fputc(',', out);
                fprintf(out, "%zu", i);
                first = 0;
            }
    }
    fputs("],\"points\":[", out);
    for (size_t i = 0u; i < cli->sweep_count; ++i)
    {
        if (i) fputc(',', out);
        write_sweep_point(out, &points[i], i == selected_index,
                          points[i].comparison_defined
                              ? &points[i].comparison : NULL);
    }
    if (pe_strategy_rules_pareto_front_v1(tradeoff_points,
            cli->sweep_count + 1u, pareto_front, &pareto_objectives) !=
        PE_STRATEGY_RULE_OK)
        return 1;
    fputs("],\"pareto_front\":{\"objectives\":[", out);
    if (pareto_objectives & PE_STRATEGY_RULE_PARETO_COVERAGE)
        write_json_string(out, "covered_reach_fraction");
    if (pareto_objectives & PE_STRATEGY_RULE_PARETO_COMPLEXITY)
    {
        if (pareto_objectives & PE_STRATEGY_RULE_PARETO_COVERAGE) fputc(',', out);
        write_json_string(out, "qualifying_rule_count");
    }
    if (pareto_objectives & PE_STRATEGY_RULE_PARETO_CONDITIONAL_EV)
    {
        if (pareto_objectives & (PE_STRATEGY_RULE_PARETO_COVERAGE |
                                 PE_STRATEGY_RULE_PARETO_COMPLEXITY))
            fputc(',', out);
        write_json_string(out, "conditional_ev_rule_loss_per_reach");
    }
    fputs("],\"points\":[", out);
    {
        int first = 1;
        for (size_t i = 0u; i <= cli->sweep_count; ++i)
        {
            if (!pareto_front[i]) continue;
            if (!first) fputc(',', out);
            first = 0;
            write_pareto_point(out, &tradeoff_points[i], i == 0u,
                i == 0u ? 0u : i - 1u,
                i == 0u ? cli->sweep_baseline_fraction :
                          cli->sweep_fractions[i - 1u]);
        }
    }
    fputs("]}}\n", out);
    return ferror(out) ? 1 : 0;
}

static int write_policy_rows_jsonl(
    const char *path, const pe_strategy_rule_source_v1_t *source,
    const pe_strategy_rule_result_v1_t *rules, rule_rows_t *rows,
    const char source_rows_sha256[72])
{
    FILE *out = NULL;
    pe_hf_board_t board;
    pe_strategy_rule_row_v1_t batch[RULES_TOOL_BATCH_ROWS];
    uint64_t offset = 0u;
    int status = -1;
    if (!path || !source || !source->context || !rules || !rules->complete ||
        !rows || !source_rows_sha256 ||
        pe_hf_board_prepare((mask_t)source->context->board_mask, &board) !=
            PE_SOLVER_OK || reset_rule_rows(rows) != 0)
        return -1;
    out = fopen(path, "w");
    if (!out) return -1;
    fprintf(out,
            "{\"schema\":\"pe-strategy-policy-rows/v1\","
            "\"decision_context_hash\":\"%s\","
            "\"source_policy_sha256\":\"%s\","
            "\"source_rows_sha256\":\"%s\","
            "\"hand_card_count\":%u,\"action_count\":%u,"
            "\"row_count\":%llu,\"fallback\":\"source_policy\"}\n",
            source->context->decision_context_hash,
            source->context->frozen_policy_hash, source_rows_sha256,
            source->hand_card_count, source->action_count,
            (unsigned long long)source->row_count);
    while (offset < source->row_count)
    {
        size_t count = 0u;
        if (read_rows_batch(rows, offset, batch, RULES_TOOL_BATCH_ROWS,
                            &count) != 0 || count == 0u ||
            count > RULES_TOOL_BATCH_ROWS || count > source->row_count - offset)
            goto cleanup;
        for (size_t index = 0u; index < count; ++index)
        {
            pe_hand_features_t features;
            double candidate[PE_HF_MAX_ACTIONS] = {0.0};
            size_t overlaps = 0u;
            uint8_t applied = 0u;
            uint8_t conflict = 0u;
            pe_strategy_rule_status_v1_t resolve_status;
            if (!batch[index].action_probabilities ||
                pe_hand_features_compute(&board, batch[index].hand,
                                         &features) != PE_SOLVER_OK ||
                features.hole_count != source->hand_card_count)
                goto cleanup;
            resolve_status = pe_strategy_rules_resolve_policy_v1(
                rules, source->context, &features,
                batch[index].action_probabilities,
                PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY, candidate,
                PE_HF_MAX_ACTIONS, &applied, &overlaps, &conflict);
            if (resolve_status != PE_STRATEGY_RULE_OK)
                goto cleanup;
            fprintf(out,
                    "{\"schema\":\"pe-strategy-policy-row/v1\","
                    "\"decision_context_hash\":\"%s\","
                    "\"source_policy_sha256\":\"%s\","
                    "\"source_rows_sha256\":\"%s\","
                    "\"ordinal\":%llu,\"hand_id\":\"0x%016llx\","
                    "\"reach_weight\":%.17g,\"rule_applied\":%s,"
                    "\"overlap_count\":%zu,\"conflict\":%s,"
                    "\"source_action_probabilities\":",
                    source->context->decision_context_hash,
                    source->context->frozen_policy_hash, source_rows_sha256,
                    (unsigned long long)(offset + index),
                    (unsigned long long)batch[index].hand,
                    batch[index].reach_weight, applied ? "true" : "false",
                    overlaps, conflict ? "true" : "false");
            write_json_vector(out, batch[index].action_probabilities,
                              source->action_count);
            fputs(",\"candidate_action_probabilities\":", out);
            write_json_vector(out, candidate, source->action_count);
            fputs(",\"conditional_action_ev\":", out);
            if (batch[index].conditional_action_ev)
                write_json_vector(out, batch[index].conditional_action_ev,
                                  source->action_count);
            else
                fputs("null", out);
            fputs("}\n", out);
            if (ferror(out)) goto cleanup;
        }
        offset += count;
    }
    status = 0;
cleanup:
    if (fclose(out) != 0) status = -1;
    return status;
}

int main(int argc, char **argv)
{
    rule_cli_options_t cli;
    pe_strategy_context_v1_t context;
    pe_strategy_context_v1_t heldout_context;
    char checked_ev_provenance[PE_STRATEGY_CONTEXT_HASH_BYTES] = {0};
    char training_hash[72];
    char evaluation_hash[72];
    char source_rows_hash[72];
    rule_rows_t *rows;
    rule_rows_t *heldout_rows = NULL;
    pe_strategy_rule_source_v1_t source;
    pe_strategy_rule_source_v1_t evaluation_source;
    rule_rows_t *evaluation_rows;
    pe_strategy_rule_candidate_v1_t *candidates = NULL;
    pe_strategy_rule_result_v1_t result;
    pe_strategy_scorecard_v1_t scorecard;
    pe_strategy_scorecard_validation_v1_t heldout_validation;
    rule_application_summary_t application;
    rule_application_summary_t *application_ptr = NULL;
    FILE *output = stdout;
    pe_strategy_rule_status_v1_t status;
    pe_strategy_rule_status_v1_t validation_status =
        PE_STRATEGY_RULE_ERR_UNRESOLVED;
    int output_owned = 0;
    int exit_code = 0;
    if (!parse_cli(argc, argv, &cli))
    {
        usage(argv[0]);
        return 2;
    }
    if (read_context(cli.context_path, &context) != 0)
    {
        fprintf(stderr, "Unable to read one complete strategy context.\n");
        return 1;
    }
    if (context.legal_action_count == 0u ||
        context.legal_action_count > PE_HF_MAX_ACTIONS ||
        cli.extraction.max_rules > cli.max_candidates)
    {
        fprintf(stderr, "Context action count or candidate limits are unsupported.\n");
        return 2;
    }
    rows = open_rule_rows(cli.rows_path, context.legal_action_count);
    if (!rows)
    {
        fprintf(stderr, "Unable to read the versioned strategy rows CSV.\n");
        return 1;
    }
    if (pe_sha256_file(cli.rows_path, source_rows_hash) != 0)
    {
        fprintf(stderr, "Unable to hash strategy rule source rows.\n");
        fclose(rows->file);
        free(rows);
        return 1;
    }
    if (cli.ev_provenance_hash)
    {
        if (parse_hash(cli.ev_provenance_hash, checked_ev_provenance) != 0)
        {
            fprintf(stderr, "Conditional EV provenance must be a SHA-256 reference.\n");
            fclose(rows->file);
            free(rows);
            return 2;
        }
    }
    if (cli.json_path)
    {
        output = fopen(cli.json_path, "w");
        if (!output)
        {
            fprintf(stderr, "Unable to write JSON report: %s\n", cli.json_path);
            fclose(rows->file);
            free(rows);
            return 1;
        }
        output_owned = 1;
    }
    memset(&source, 0, sizeof(source));
    source.version = PE_STRATEGY_RULES_VERSION_1;
    source.context = &context;
    source.hand_card_count = cli.hand_card_count;
    source.action_count = context.legal_action_count;
    source.feature_dimensions = cli.feature_dimensions;
    source.ev_kind = cli.ev_provenance_hash
        ? PE_STRATEGY_EV_CONDITIONAL_ACTION : PE_STRATEGY_EV_UNKNOWN;
    if (cli.ev_provenance_hash)
        for (size_t i = 0u; i < PE_STRATEGY_CONTEXT_HASH_BYTES; ++i)
            source.ev_provenance_hash[i] = checked_ev_provenance[i];
    source.row_count = rows->row_count;
    source.batch_rows = RULES_TOOL_BATCH_ROWS;
    source.read_batch = read_rows_batch;
    source.user_data = rows;
    if (cli.scorecard_mode)
    {
        const char *training_hash_ptr = NULL;
        const char *heldout_hash_ptr = NULL;
        const pe_strategy_scorecard_validation_v1_t *validation_ptr = NULL;
        cli.scorecard.predicate_keys = cli.scorecard_keys;
        status = pe_strategy_scorecard_learn_v1(&source, &cli.scorecard,
                                                &scorecard);
        if (status != PE_STRATEGY_RULE_OK &&
            status != PE_STRATEGY_RULE_ERR_BUDGET &&
            status != PE_STRATEGY_RULE_ERR_UNRESOLVED)
        {
            fprintf(stderr, "Scorecard learning failed with status %d.\n",
                    (int)status);
            exit_code = 1;
        }
        if (pe_sha256_file(cli.rows_path, training_hash) != 0)
        {
            fprintf(stderr, "Unable to hash scorecard training rows.\n");
            exit_code = 1;
        }
        else
            training_hash_ptr = training_hash;

        if (exit_code == 0 && cli.heldout_rows_path)
        {
            if (read_context(cli.heldout_context_path, &heldout_context) != 0 ||
                pe_strategy_context_v1_compare(&context, &heldout_context,
                                               NULL) !=
                    PE_STRATEGY_CONTEXT_EXACT_MATCH ||
                strcmp(cli.rows_path, cli.heldout_rows_path) == 0)
            {
                fprintf(stderr,
                        "Held-out scorecard rows require a distinct file and "
                        "the exact training decision context.\n");
                exit_code = 2;
            }
            else
            {
                heldout_rows = open_rule_rows(
                    cli.heldout_rows_path, context.legal_action_count);
                if (!heldout_rows ||
                    pe_sha256_file(cli.heldout_rows_path, evaluation_hash) != 0)
                {
                    fprintf(stderr,
                            "Unable to read or hash held-out scorecard rows.\n");
                    exit_code = 1;
                }
                else if (strcmp(training_hash, evaluation_hash) == 0)
                {
                    fprintf(stderr,
                            "Training and held-out row files must have "
                            "different content hashes.\n");
                    exit_code = 2;
                }
                else
                {
                    heldout_hash_ptr = evaluation_hash;
                    if (scorecard.version ==
                            PE_STRATEGY_SCORECARD_VERSION_1 &&
                        scorecard.complete && scorecard.validation_status)
                    {
                        evaluation_source = source;
                        evaluation_source.context = &heldout_context;
                        evaluation_source.row_count = heldout_rows->row_count;
                        evaluation_source.user_data = heldout_rows;
                        validation_status = pe_strategy_scorecard_validate_v1(
                            &scorecard, &evaluation_source,
                            &heldout_validation);
                        if (validation_status != PE_STRATEGY_RULE_OK &&
                            validation_status !=
                                PE_STRATEGY_RULE_ERR_UNRESOLVED)
                        {
                            fprintf(stderr,
                                    "Held-out scorecard validation failed "
                                    "with status %d.\n",
                                    (int)validation_status);
                            exit_code = 1;
                        }
                        else
                        {
                            validation_ptr = &heldout_validation;
                        }
                    }
                }
            }
        }

        if (exit_code == 0)
        {
            write_scorecard_report(output, &context, &cli.scorecard,
                                   &scorecard, rows->row_count, status,
                                   training_hash_ptr, cli.heldout_split_id,
                                   heldout_hash_ptr, validation_ptr,
                                   validation_status);
            if (status == PE_STRATEGY_RULE_ERR_BUDGET)
                exit_code = 3;
            else if (status == PE_STRATEGY_RULE_ERR_UNRESOLVED)
                exit_code = 4;
            if (ferror(output))
                exit_code = 1;
        }
        if (heldout_rows)
        {
            fclose(heldout_rows->file);
            free(heldout_rows);
        }
        fclose(rows->file);
        free(rows);
        if (output_owned && fclose(output) != 0)
            exit_code = 1;
        return exit_code;
    }
    candidates = (pe_strategy_rule_candidate_v1_t *)calloc(
        cli.max_candidates, sizeof(*candidates));
    if (!candidates)
    {
        if (output_owned) fclose(output);
        fclose(rows->file);
        free(rows);
        return 1;
    }
    if (cli.sweep_count > 0u)
    {
        if (pe_sha256_file(cli.rows_path, training_hash) != 0)
        {
            free(candidates);
            if (output_owned) fclose(output);
            fclose(rows->file);
            free(rows);
            return 1;
        }
        evaluation_source = source;
        evaluation_rows = rows;
        if (cli.heldout_rows_path)
        {
            heldout_rows = open_rule_rows(cli.heldout_rows_path,
                                          context.legal_action_count);
            if (!heldout_rows ||
                pe_sha256_file(cli.heldout_rows_path, evaluation_hash) != 0)
            {
                fprintf(stderr, "Unable to read or hash held-out strategy rows.\n");
                free(candidates);
                if (output_owned) fclose(output);
                if (heldout_rows)
                {
                    fclose(heldout_rows->file);
                    free(heldout_rows);
                }
                fclose(rows->file);
                free(rows);
                return 1;
            }
            evaluation_rows = heldout_rows;
            evaluation_source.row_count = heldout_rows->row_count;
            evaluation_source.user_data = heldout_rows;
        }
        else
        {
            for (size_t i = 0u; i < sizeof(evaluation_hash); ++i)
                evaluation_hash[i] = training_hash[i];
        }
        pe_strategy_rule_candidate_v1_t *baseline_candidates =
            (pe_strategy_rule_candidate_v1_t *)calloc(
                cli.max_candidates, sizeof(*baseline_candidates));
        if (!baseline_candidates)
        {
            free(candidates);
            if (output_owned) fclose(output);
            if (heldout_rows)
            {
                fclose(heldout_rows->file);
                free(heldout_rows);
            }
            fclose(rows->file);
            free(rows);
            return 1;
        }
        exit_code = write_sweep_report(
            output, &cli, &source, rows, &evaluation_source, evaluation_rows,
            training_hash, evaluation_hash, candidates, baseline_candidates);
        free(baseline_candidates);
        free(candidates);
        if (heldout_rows)
        {
            fclose(heldout_rows->file);
            free(heldout_rows);
        }
        fclose(rows->file);
        free(rows);
        if (output_owned && fclose(output) != 0)
            exit_code = 1;
        return exit_code;
    }
    status = pe_strategy_rules_extract_v1(
        &source, &cli.extraction, candidates, cli.max_candidates, &result);
    if (status != PE_STRATEGY_RULE_OK &&
        status != PE_STRATEGY_RULE_ERR_BUDGET)
    {
        fprintf(stderr, "Strategy rule extraction failed with status %d.\n",
                (int)status);
        exit_code = 1;
    }
    else
    {
        if (status == PE_STRATEGY_RULE_ERR_BUDGET)
            exit_code = 3;
        if (result.complete)
        {
            if (summarize_application(&source, &result, rows,
                                      &application) != 0)
                exit_code = 1;
            else
                application_ptr = &application;
        }
        if (cli.policy_rows_jsonl_path)
        {
            if (exit_code != 0 || !result.complete ||
                write_policy_rows_jsonl(cli.policy_rows_jsonl_path, &source,
                                        &result, rows, source_rows_hash) != 0)
            {
                fprintf(stderr,
                        "Unable to write complete resolved policy rows: %s\n",
                        cli.policy_rows_jsonl_path);
                exit_code = 1;
            }
        }
        write_report(output, &result, rows->row_count, cli.ev_provenance_hash,
                     source_rows_hash,
                     cli.max_candidates, application_ptr, &cli.extraction);
        if (ferror(output))
            exit_code = 1;
    }
    free(candidates);
    fclose(rows->file);
    free(rows);
    if (output_owned && fclose(output) != 0)
        exit_code = 1;
    return exit_code;
}
