/* pe_strategy_rules_report - CSV adapter and JSON artifact for rule extraction. */

#include <poker_eval/solver/pe_hand_features.h>
#include <poker_eval/solver/pe_strategy_analysis.h>
#include <poker_eval/solver/pe_strategy_rules.h>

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
    const char *json_path;
    const char *ev_provenance_hash;
    uint32_t hand_card_count;
    uint32_t feature_dimensions;
    size_t max_candidates;
    pe_strategy_rule_options_v1_t extraction;
} rule_cli_options_t;

typedef struct rule_application_summary_t
{
    uint64_t rows_total;
    uint64_t rows_covered;
    uint64_t rows_positive_reach;
    uint64_t rows_positive_reach_covered;
    uint64_t rows_uncovered;
    uint64_t rows_overlapping;
    uint64_t overlap_matches;
    uint64_t rows_conflicting;
    double reach_weight_total;
    double reach_weight_covered;
    double source_action_mass_covered[PE_HF_MAX_ACTIONS];
    double predicted_action_mass_covered[PE_HF_MAX_ACTIONS];
} rule_application_summary_t;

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
        "       [--conditional-ev-provenance sha256:HEX]\n"
        "Context CSV: pe-strategy-context/v1 sidecar emitted by pe-solution-report.\n"
        "Rows CSV: pe-strategy-rule-rows/v1; row columns are\n"
        "hand_mask,reach_weight,action_probabilities,conditional_action_ev\n"
        "Vectors use | separators and legal action order from the context.\n",
        program);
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

static int read_rows_batch(void *user_data, uint64_t offset,
                           pe_strategy_rule_row_v1_t *rows, size_t capacity,
                           size_t *out_count)
{
    rule_rows_t *source = (rule_rows_t *)user_data;
    size_t count = 0u;
    char line[RULES_TOOL_MAX_LINE];
    char *fields[4];
    if (!source || !rows || !out_count || capacity > RULES_TOOL_BATCH_ROWS ||
        offset != source->next_offset)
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
    pe_hf_board_t board;
    pe_strategy_rule_row_v1_t batch[RULES_TOOL_BATCH_ROWS];
    double predicted[PE_HF_MAX_ACTIONS];
    if (!source || !rules || !rows || !summary ||
        !rules->complete ||
        pe_hf_board_prepare((mask_t)source->context->board_mask, &board) !=
            PE_SOLVER_OK)
        return -1;
    memset(summary, 0, sizeof(*summary));
    rewind(rows->file);
    {
        char line[RULES_TOOL_MAX_LINE];
        if (!fgets(line, sizeof(line), rows->file) ||
            !fgets(line, sizeof(line), rows->file))
            return -1;
    }
    rows->next_offset = 0u;
    rows->line_number = 2u;
    while (rows->next_offset < rows->row_count)
    {
        size_t count = 0u;
        if (source->read_batch(source->user_data, rows->next_offset, batch,
                               RULES_TOOL_BATCH_ROWS, &count) != 0 ||
            count == 0u || count > RULES_TOOL_BATCH_ROWS)
            return -1;
        for (size_t i = 0u; i < count; ++i)
        {
            pe_hand_features_t features;
            int32_t action = -1;
            size_t overlaps = 0u;
            uint8_t conflict = 0u;
            double probability_sum = 0.0;
            if (pe_hand_features_compute(&board, batch[i].hand, &features) !=
                    PE_SOLVER_OK ||
                pe_strategy_rules_apply_v1(
                    rules, source->context, &features, predicted,
                    PE_HF_MAX_ACTIONS, &action, &overlaps, &conflict) !=
                    PE_STRATEGY_RULE_OK)
                return -1;
            for (uint32_t a = 0u; a < source->action_count; ++a)
                probability_sum += predicted[a];
            summary->rows_total++;
            summary->reach_weight_total += batch[i].reach_weight;
            if (!isfinite(summary->reach_weight_total))
                return -1;
            if (batch[i].reach_weight > 0.0)
                summary->rows_positive_reach++;
            if (overlaps > 0u)
            {
                summary->rows_overlapping++;
                if (overlaps > UINT64_MAX - summary->overlap_matches)
                    return -1;
                summary->overlap_matches += overlaps;
            }
            if (conflict)
                summary->rows_conflicting++;
            if (probability_sum <= 0.0)
            {
                summary->rows_uncovered++;
                continue;
            }
            summary->rows_covered++;
            if (batch[i].reach_weight > 0.0)
                summary->rows_positive_reach_covered++;
            summary->reach_weight_covered += batch[i].reach_weight;
            if (!isfinite(summary->reach_weight_covered))
                return -1;
            for (uint32_t a = 0u; a < source->action_count; ++a)
            {
                summary->source_action_mass_covered[a] +=
                    batch[i].reach_weight * batch[i].action_probabilities[a];
                summary->predicted_action_mass_covered[a] +=
                    batch[i].reach_weight * predicted[a];
                if (!isfinite(summary->source_action_mass_covered[a]) ||
                    !isfinite(summary->predicted_action_mass_covered[a]))
                    return -1;
            }
        }
    }
    return summary->rows_total == rows->row_count ? 0 : -1;
}

static void write_application(FILE *out,
                              const rule_application_summary_t *summary,
                              const double *source_action_mass,
                              uint32_t action_count)
{
    double variation = 0.0;
    fputs("{\"status\":\"complete\",\"rows_total\":", out);
    fprintf(out, "%llu,\"rows_covered\":%llu,"
                 "\"rows_uncovered\":%llu,\"rows_positive_reach\":%llu,"
                 "\"rows_positive_reach_covered\":%llu,"
                 "\"rows_overlapping\":%llu,\"overlap_matches\":%llu,"
                 "\"rows_conflicting\":%llu,\"reach_weight_total\":%.17g,"
                 "\"reach_weight_covered\":%.17g,"
                 "\"source_action_mass_covered\":",
            (unsigned long long)summary->rows_total,
            (unsigned long long)summary->rows_covered,
            (unsigned long long)summary->rows_uncovered,
            (unsigned long long)summary->rows_positive_reach,
            (unsigned long long)summary->rows_positive_reach_covered,
            (unsigned long long)summary->rows_overlapping,
            (unsigned long long)summary->overlap_matches,
            (unsigned long long)summary->rows_conflicting,
            summary->reach_weight_total, summary->reach_weight_covered);
    write_json_vector(out, summary->source_action_mass_covered, action_count);
    fputs(",\"source_action_mass_omitted\":", out);
    {
        double omitted[PE_HF_MAX_ACTIONS];
        for (uint32_t a = 0u; a < action_count; ++a)
        {
            omitted[a] = source_action_mass[a] -
                         summary->source_action_mass_covered[a];
            if (omitted[a] < 0.0 && omitted[a] > -1e-10)
                omitted[a] = 0.0;
        }
        write_json_vector(out, omitted, action_count);
    }
    fputs(",\"predicted_action_mass_covered\":", out);
    write_json_vector(out, summary->predicted_action_mass_covered, action_count);
    fputs(",\"covered_total_variation\":", out);
    if (summary->reach_weight_covered > 0.0)
    {
        for (uint32_t a = 0u; a < action_count; ++a)
            variation += fabs(summary->source_action_mass_covered[a] -
                              summary->predicted_action_mass_covered[a]);
        fprintf(out, "%.17g", 0.5 * variation /
                    summary->reach_weight_covered);
    }
    else
        fputs("null", out);
    fputc('}', out);
}

static void write_report(FILE *out, const pe_strategy_rule_result_v1_t *result,
                         uint64_t row_count, const char *ev_hash,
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
        write_application(out, application, result->source_action_mass,
                          result->action_count);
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
    for (int i = 1; i < argc; ++i)
    {
        const char *value = NULL;
        if (strcmp(argv[i], "--context-csv") == 0 && i + 1 < argc)
            options->context_path = argv[++i];
        else if (strcmp(argv[i], "--rows-csv") == 0 && i + 1 < argc)
            options->rows_path = argv[++i];
        else if (strcmp(argv[i], "--json") == 0 && i + 1 < argc)
            options->json_path = argv[++i];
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
        else if (strcmp(argv[i], "--conditional-ev-provenance") == 0 && i + 1 < argc)
            options->ev_provenance_hash = argv[++i];
        else
            return 0;
    }
    return options->context_path && options->rows_path &&
        options->max_candidates > 0u &&
        options->max_candidates <= RULES_TOOL_MAX_CANDIDATES &&
        options->extraction.max_rules <= options->max_candidates &&
        options->extraction.max_rules > 0u;
}

int main(int argc, char **argv)
{
    rule_cli_options_t cli;
    pe_strategy_context_v1_t context;
    char checked_ev_provenance[PE_STRATEGY_CONTEXT_HASH_BYTES] = {0};
    rule_rows_t *rows;
    pe_strategy_rule_source_v1_t source;
    pe_strategy_rule_candidate_v1_t *candidates;
    pe_strategy_rule_result_v1_t result;
    rule_application_summary_t application;
    rule_application_summary_t *application_ptr = NULL;
    FILE *output = stdout;
    pe_strategy_rule_status_v1_t status;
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
    rows = (rule_rows_t *)calloc(1u, sizeof(*rows));
    if (!rows)
        return 1;
    rows->file = fopen(cli.rows_path, "r");
    rows->action_count = context.legal_action_count;
    if (!rows->file || count_rows(rows->file, &rows->row_count) != 0)
    {
        fprintf(stderr, "Unable to read the versioned strategy rows CSV.\n");
        if (rows->file) fclose(rows->file);
        free(rows);
        return 1;
    }
    /* Position the streaming reader after the version and column headers. */
    {
        char line[RULES_TOOL_MAX_LINE];
        if (!fgets(line, sizeof(line), rows->file) ||
            !fgets(line, sizeof(line), rows->file))
        {
            fclose(rows->file);
            free(rows);
            return 1;
        }
        rows->line_number = 2u;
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
    candidates = (pe_strategy_rule_candidate_v1_t *)calloc(
        cli.max_candidates, sizeof(*candidates));
    if (!candidates)
    {
        if (output_owned) fclose(output);
        fclose(rows->file);
        free(rows);
        return 1;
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
        write_report(output, &result, rows->row_count, cli.ev_provenance_hash,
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
