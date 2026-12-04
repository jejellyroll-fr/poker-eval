/* gto_trainer.c - lightweight interactive trainer for a compact .pe_sol */
#include <poker_eval/engine/solvers/cfr/mpf_compact_storage.h>
#include <poker_eval/solver/pe_strategy_analysis.h>
#include <poker_eval/solver/pe_strategy_practice.h>
#include "pe_trainer_ev_evidence.h"
#include "pe_sha256.h"

#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <math.h>

typedef struct trainer_label_t
{
    uint64_t key;
    int action;
    char label[96];
    char street[24];
    char board[64];
    char runout[64];
    char position[32];
    char decision_context_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    int source_column_count;
    double pot;
    int has_pot;
    uint64_t next_key;
    int has_next;
} trainer_label_t;

typedef struct
{
    uint64_t key;
    size_t infoset_index;
    int action_count;
    int selected;
    int best;
    int target_sampled_action;
    pe_strategy_decision_classification_v1_t economic_classification;
    double selected_probability;
    double best_probability;
    double estimated_ev_loss;
    char decision_context_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char legal_actions_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
} trainer_event_t;

typedef enum
{
    DRILL_PROGRESSIVE = 0,
    DRILL_BALANCED,
    DRILL_REVIEW
} drill_mode_t;

typedef enum
{
    SCORE_FREQUENCY = 0,
    SCORE_ECONOMIC,
    SCORE_MIX_PRACTICE
} scoring_mode_t;

typedef struct trainer_session_metrics_t
{
    size_t frequency_contexts;
    size_t frequency_unavailable_contexts;
    size_t frequency_repeated_contexts;
    size_t frequency_single_sample_contexts;
    double frequency_total_variation_sum;
    size_t conditional_ev_decisions;
    size_t ev_unavailable_decisions;
    size_t within_tolerance_decisions;
    size_t materially_worse_decisions;
    size_t uncertain_decisions;
    double estimated_ev_loss_sum;
    size_t mix_sampled_actions;
    size_t mix_matched_actions;
    size_t observed_mix_ev_contexts;
    size_t observed_mix_ev_unavailable_contexts;
    size_t observed_mix_ev_within_tolerance;
    size_t observed_mix_ev_materially_worse;
    size_t observed_mix_ev_uncertain;
    double observed_mix_ev_loss_sum;
} trainer_session_metrics_t;

static void usage(const char *program)
{
    fprintf(stderr, "Usage: %s --solution FILE [--labels CSV] [--rounds N] [--seed N]"
                    " [--drill-mode progressive|balanced|review] [--session-json FILE]"
                    " [--scoring-mode frequency|economic|mix-practice]"
                    " [--ev-evidence FILE --labels CSV [--ev-source FILE]]"
                    " [--resume-session FILE] [--export-html FILE]\n"
                    "       labels CSV: key,action,label or key,street,board,action,label,next_key[,decision_context_hash]\n"
                    "       rich labels: key,street,board,runout,position,pot,action,label,next_key[,decision_context_hash]\n",
            program);
}

static int valid_session_counter(double value)
{
    double integral = floor(value);
    return value >= 0.0 && value <= (double)INT_MAX &&
           value - integral <= 0.0;
}

/* Read the small scalar summary without depending on a JSON library.  The
 * session writer owns the schema and emits these fields as JSON numbers, so a
 * bounded field lookup is sufficient and keeps the trainer portable. */
static int load_session_summary(const char *path, int *answered,
                                int *best_answers, double *probability_loss)
{
    FILE *file;
    long size;
    char *data;
    const char *fields[] = {"\"answered\":", "\"best_answers\":",
                            "\"probability_loss\":"};
    double parsed[3];
    if (!path || !answered || !best_answers || !probability_loss)
        return -1;
    file = fopen(path, "rb");
    if (!file || fseek(file, 0, SEEK_END) != 0)
    {
        if (file) fclose(file);
        return -1;
    }
    size = ftell(file);
    if (size < 0 || size > 16 * 1024 * 1024)
    {
        fclose(file);
        return -1;
    }
    rewind(file);
    data = (char *)malloc((size_t)size + 1u);
    if (!data || fread(data, 1u, (size_t)size, file) != (size_t)size)
    {
        free(data); fclose(file); return -1;
    }
    fclose(file);
    data[size] = '\0';
    for (size_t i = 0u; i < 3u; ++i)
    {
        const char *at = strstr(data, fields[i]);
        const size_t field_length = i == 0u ? sizeof("\"answered\":") - 1u
            : i == 1u ? sizeof("\"best_answers\":") - 1u
            : sizeof("\"probability_loss\":") - 1u;
        char *end = NULL;
        if (!at) { free(data); return -1; }
        parsed[i] = strtod(at + field_length, &end);
        if (end == at + field_length) { free(data); return -1; }
    }
    if (!valid_session_counter(parsed[0]) ||
        !valid_session_counter(parsed[1]))
    {
        free(data);
        return -1;
    }
    *answered = (int)parsed[0];
    *best_answers = (int)parsed[1];
    *probability_loss = parsed[2] >= 0.0 ? parsed[2] : 0.0;
    free(data);
    return 0;
}

static void json_string(FILE *file, const char *value)
{
    const unsigned char *p = (const unsigned char *)value;
    fputc('"', file);
    while (*p != 0u)
    {
        if (*p == '"' || *p == '\\') { fputc('\\', file); fputc((int)*p, file); }
        else if (*p == '\n') fputs("\\n", file);
        else if (*p == '\r') fputs("\\r", file);
        else if (*p == '\t') fputs("\\t", file);
        else if (*p < 32u) fputc(' ', file);
        else fputc((int)*p, file);
        ++p;
    }
    fputc('"', file);
}

static int parse_action_index(const char *text, int *out_action)
{
    char *end = NULL;
    long value;
    if (!text || !text[0] || !out_action)
        return -1;
    errno = 0;
    value = strtol(text, &end, 10);
    if (errno != 0 || end == text || *end != '\0' || value < 0 ||
        value >= PE_STRATEGY_ANALYSIS_MAX_ACTIONS)
        return -1;
    *out_action = (int)value;
    return 0;
}

static int load_labels(const char *path, trainer_label_t **out, size_t *count)
{
    FILE *file;
    trainer_label_t *labels = NULL;
    size_t used = 0u, capacity = 0u;
    char line[256];
    *out = NULL; *count = 0u;
    if (!path) return 0;
    file = fopen(path, "r");
    if (!file) return -1;
    while (fgets(line, sizeof(line), file))
    {
        char *fields[10] = {0};
        size_t line_length = 0u;
        int field_count = 1;
        fields[0] = line;
        while (line_length < sizeof(line) && line[line_length] != '\0')
            ++line_length;
        if (line_length == sizeof(line) ||
            (!memchr(line, '\n', line_length) && !feof(file)))
        {
            free(labels);
            fclose(file);
            return -1;
        }
        while (line_length > 0u &&
               (line[line_length - 1u] == '\n' ||
                line[line_length - 1u] == '\r'))
            line[--line_length] = '\0';
        /* Rich label rows may have empty runout or next-key columns. Keep
         * their positions so the decision-context hash cannot shift. */
        for (char *cursor = line; *cursor; ++cursor)
            if (*cursor == ',')
            {
                if (field_count == (int)(sizeof(fields) / sizeof(fields[0])))
                {
                    free(labels);
                    fclose(file);
                    return -1;
                }
                *cursor = '\0';
                fields[field_count++] = cursor + 1;
            }
        if (line_length == 0u)
            continue;
        if (strcmp(fields[0], "key") == 0)
            continue;
        if (field_count < 3 ||
            (field_count != 3 && field_count != 5 && field_count != 6 &&
             field_count != 7 && field_count != 9 && field_count != 10))
        {
            free(labels);
            fclose(file);
            return -1;
        }
        if (used == capacity)
        {
            size_t next = capacity ? capacity * 2u : 32u;
            trainer_label_t *grown = (trainer_label_t *)realloc(labels, next * sizeof(*labels));
            if (!grown) { free(labels); fclose(file); return -1; }
            labels = grown; capacity = next;
        }
        memset(&labels[used], 0, sizeof(labels[used]));
        labels[used].source_column_count = field_count;
        {
            char *end = NULL;
            errno = 0;
            labels[used].key = strtoull(fields[0], &end, 0);
            if (errno == ERANGE || end == fields[0] || *end != '\0' ||
                fields[0][0] == '-')
            {
                free(labels);
                fclose(file);
                return -1;
            }
        }
        if (field_count >= 5)
        {
            if (field_count >= 9)
            {
                snprintf(labels[used].street, sizeof(labels[used].street), "%s", fields[1]);
                snprintf(labels[used].board, sizeof(labels[used].board), "%s", fields[2]);
                snprintf(labels[used].runout, sizeof(labels[used].runout), "%s", fields[3]);
                snprintf(labels[used].position, sizeof(labels[used].position), "%s", fields[4]);
                labels[used].pot = strtod(fields[5], NULL);
                labels[used].has_pot = 1;
                if (parse_action_index(fields[6], &labels[used].action) != 0)
                {
                    free(labels);
                    fclose(file);
                    return -1;
                }
                snprintf(labels[used].label, sizeof(labels[used].label), "%s", fields[7]);
                if (fields[8][0] && strcmp(fields[8], "-") != 0)
                {
                    labels[used].next_key = strtoull(fields[8], NULL, 0);
                    labels[used].has_next = 1;
                }
                if (field_count >= 10)
                    snprintf(labels[used].decision_context_hash,
                             sizeof(labels[used].decision_context_hash),
                             "%s", fields[9]);
            }
            else
            {
                snprintf(labels[used].street, sizeof(labels[used].street), "%s", fields[1]);
                snprintf(labels[used].board, sizeof(labels[used].board), "%s", fields[2]);
                if (parse_action_index(fields[3], &labels[used].action) != 0)
                {
                    free(labels);
                    fclose(file);
                    return -1;
                }
                snprintf(labels[used].label, sizeof(labels[used].label), "%s", fields[4]);
                if (field_count >= 6 && fields[5][0] &&
                    strcmp(fields[5], "-") != 0)
                {
                    labels[used].next_key = strtoull(fields[5], NULL, 0);
                    labels[used].has_next = 1;
                }
                if (field_count >= 7)
                    snprintf(labels[used].decision_context_hash,
                             sizeof(labels[used].decision_context_hash),
                             "%s", fields[6]);
            }
        }
        else
        {
            if (parse_action_index(fields[1], &labels[used].action) != 0)
            {
                free(labels);
                fclose(file);
                return -1;
            }
            snprintf(labels[used].label, sizeof(labels[used].label), "%s", fields[2]);
        }
        ++used;
    }
    fclose(file);
    *out = labels; *count = used;
    return 0;
}

static const char *label_for(const trainer_label_t *labels, size_t count,
                             uint64_t key, int action)
{
    for (size_t i = 0u; i < count; ++i)
        if (labels[i].key == key && labels[i].action == action)
            return labels[i].label;
    return NULL;
}

static int hash_reference_equal(const char *left, const char *right)
{
    if (!left || !right ||
        strnlen(left, PE_STRATEGY_CONTEXT_HASH_BYTES) != 71u ||
        strnlen(right, PE_STRATEGY_CONTEXT_HASH_BYTES) != 71u)
        return 0;
    for (size_t i = 0u; i < 71u; ++i)
    {
        char a = left[i];
        char b = right[i];
        if (a >= 'A' && a <= 'F') a = (char)(a - 'A' + 'a');
        if (b >= 'A' && b <= 'F') b = (char)(b - 'A' + 'a');
        if (a != b) return 0;
    }
    return 1;
}

static int evidence_actions_match_labels(
    const pe_trainer_ev_evidence_row_t *evidence,
    const trainer_label_t *labels, size_t label_count)
{
    const char *evidence_descriptors[PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
    const char *label_descriptors[PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
    pe_strategy_action_vocabulary_t evidence_vocabulary;
    pe_strategy_action_vocabulary_t label_vocabulary;
    unsigned char seen[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0u};
    size_t mapping_count = 0u;
    if (!evidence || evidence->action_count == 0u ||
        evidence->action_count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS)
        return 0;
    for (size_t row = 0u; row < label_count; ++row)
    {
        if (labels[row].key != evidence->infoset_key)
            continue;
        if ((labels[row].source_column_count != 7 &&
             labels[row].source_column_count != 10) ||
            labels[row].action < 0 ||
            (uint32_t)labels[row].action >= evidence->action_count ||
            seen[labels[row].action] || !labels[row].label[0] ||
            !hash_reference_equal(evidence->decision_context_hash,
                                  labels[row].decision_context_hash))
            return 0;
        seen[labels[row].action] = 1u;
        ++mapping_count;
    }
    if (mapping_count != evidence->action_count)
        return 0;
    for (uint32_t action = 0u; action < evidence->action_count; ++action)
    {
        const trainer_label_t *mapping = NULL;
        for (size_t row = 0u; row < label_count; ++row)
            if (labels[row].key == evidence->infoset_key &&
                labels[row].action == (int)action)
            {
                mapping = &labels[row];
                break;
            }
        if (!mapping || !mapping->label[0])
            return 0;
        evidence_descriptors[action] = evidence->action_descriptors[action];
        label_descriptors[action] = mapping->label;
    }
    if (pe_strategy_action_vocabulary_canonicalize(
            evidence_descriptors, evidence->action_count,
            &evidence_vocabulary) != PE_STRATEGY_ACTION_OK ||
        pe_strategy_action_vocabulary_canonicalize(
            label_descriptors, evidence->action_count,
            &label_vocabulary) != PE_STRATEGY_ACTION_OK)
        return 0;
    /* EV vectors are indexed in source order. Matching only the action set
     * would silently apply a value to the wrong action when the order differs. */
    for (uint32_t action = 0u; action < evidence->action_count; ++action)
        if (evidence_vocabulary.source_to_canonical[action] !=
            label_vocabulary.source_to_canonical[action])
            return 0;
    return 1;
}

static const trainer_label_t *spot_for(const trainer_label_t *labels,
                                       size_t count, uint64_t key)
{
    for (size_t i = 0u; i < count; ++i)
        if (labels[i].key == key) return &labels[i];
    return NULL;
}

static const trainer_label_t *transition_for(const trainer_label_t *labels,
                                             size_t count, uint64_t key,
                                             int action)
{
    for (size_t i = 0u; i < count; ++i)
        if (labels[i].key == key && labels[i].action == action && labels[i].has_next)
            return &labels[i];
    return NULL;
}

static unsigned next_random(unsigned *state)
{
    *state = *state * 1664525u + 1013904223u;
    return *state;
}

static const char *drill_mode_name(drill_mode_t mode)
{
    switch (mode) {
    case DRILL_BALANCED: return "balanced";
    case DRILL_REVIEW: return "review";
    case DRILL_PROGRESSIVE:
    default: return "progressive";
    }
}

static int parse_drill_mode(const char *text, drill_mode_t *out)
{
    if (!text || !out) return 0;
    if (strcmp(text, "progressive") == 0) *out = DRILL_PROGRESSIVE;
    else if (strcmp(text, "balanced") == 0) *out = DRILL_BALANCED;
    else if (strcmp(text, "review") == 0) *out = DRILL_REVIEW;
    else return 0;
    return 1;
}

static const char *scoring_mode_name(scoring_mode_t mode)
{
    switch (mode) {
    case SCORE_ECONOMIC: return "economic";
    case SCORE_MIX_PRACTICE: return "mix-practice";
    case SCORE_FREQUENCY:
    default: return "frequency";
    }
}

static const char *economic_classification_name(
    pe_strategy_decision_classification_v1_t classification)
{
    switch (classification) {
    case PE_STRATEGY_DECISION_WITHIN_TOLERANCE: return "within_tolerance";
    case PE_STRATEGY_DECISION_MATERIALLY_WORSE: return "materially_worse";
    case PE_STRATEGY_DECISION_UNCERTAIN: return "uncertain";
    case PE_STRATEGY_DECISION_EV_UNAVAILABLE: return "ev_unavailable";
    default: return "invalid";
    }
}

static int parse_scoring_mode(const char *text, scoring_mode_t *out)
{
    if (!text || !out) return 0;
    if (strcmp(text, "frequency") == 0) *out = SCORE_FREQUENCY;
    else if (strcmp(text, "economic") == 0) *out = SCORE_ECONOMIC;
    else if (strcmp(text, "mix-practice") == 0) *out = SCORE_MIX_PRACTICE;
    else return 0;
    return 1;
}

static int spot_difficulty(const double *probabilities, int actions)
{
    double entropy = 0.0;
    if (!probabilities || actions <= 0) return 1;
    for (int i = 0; i < actions; ++i)
        if (probabilities[i] > 1e-12)
            entropy -= probabilities[i] * (log(probabilities[i]) / log(2.0));
    if (entropy < 0.5) return 1;
    if (entropy < 1.0) return 2;
    if (entropy < 1.5) return 3;
    if (entropy < 2.0) return 4;
    return 5;
}

static size_t choose_spot(pe_sol_mmap_t *view, size_t count,
                          drill_mode_t mode, int difficulty,
                          size_t review_index, unsigned *random_state)
{
    size_t selected = SIZE_MAX;
    size_t seen = 0u;
    if (mode == DRILL_REVIEW && review_index != SIZE_MAX && review_index < count)
        return review_index;
    for (size_t index = 0u; index < count; ++index) {
        uint64_t key = 0u;
        double probabilities[256];
        int actions = 0;
        int level;
        if (pe_sol_mmap_get_strategy(view, index, &key, 256,
                                     probabilities, &actions) != 0)
            continue;
        level = spot_difficulty(probabilities, actions);
        if (mode == DRILL_PROGRESSIVE && level > difficulty) continue;
        if (mode == DRILL_REVIEW && level > difficulty + 1) continue;
        ++seen;
        if ((next_random(random_state) % (unsigned)seen) == 0u)
            selected = index;
    }
    if (selected != SIZE_MAX) return selected;
    return count ? (size_t)(next_random(random_state) % (unsigned)count) : SIZE_MAX;
}

static int compare_event_key(const void *left, const void *right)
{
    const trainer_event_t *a = *(const trainer_event_t *const *)left;
    const trainer_event_t *b = *(const trainer_event_t *const *)right;
    if (a->key < b->key) return -1;
    if (a->key > b->key) return 1;
    return 0;
}

static int frequency_fidelity_summary(
    pe_sol_mmap_t *view, const trainer_event_t *events, size_t event_count,
    size_t *out_contexts, size_t *out_single_sample_contexts,
    size_t *out_repeated_contexts, size_t *out_unavailable,
    double *out_tv_sum)
{
    const trainer_event_t **ordered = NULL;
    *out_contexts = 0u;
    *out_single_sample_contexts = 0u;
    *out_repeated_contexts = 0u;
    *out_unavailable = 0u;
    *out_tv_sum = 0.0;
    if (event_count == 0u) return 0;
    if (event_count > SIZE_MAX / sizeof(*ordered)) return -1;
    ordered = (const trainer_event_t **)malloc(event_count * sizeof(*ordered));
    if (!ordered) return -1;
    for (size_t i = 0u; i < event_count; ++i)
        ordered[i] = &events[i];
    qsort(ordered, event_count, sizeof(*ordered), compare_event_key);
    for (size_t begin = 0u; begin < event_count;)
    {
        size_t end = begin + 1u;
        while (end < event_count && ordered[end]->key == ordered[begin]->key)
            ++end;
        double target[PE_STRATEGY_PRACTICE_MAX_ACTIONS];
        size_t observed[PE_STRATEGY_PRACTICE_MAX_ACTIONS] = {0u};
        uint64_t key = 0u;
        int actions = 0;
        const trainer_event_t *first = ordered[begin];
        int valid = first->action_count > 0 &&
            first->action_count <= (int)PE_STRATEGY_PRACTICE_MAX_ACTIONS &&
            pe_sol_mmap_get_strategy(view, first->infoset_index, &key,
                                     PE_STRATEGY_PRACTICE_MAX_ACTIONS,
                                     target, &actions) == 0 &&
            key == first->key && actions == first->action_count;
        if (valid)
        {
            for (size_t i = begin; i < end; ++i)
            {
                if (ordered[i]->action_count != actions ||
                    ordered[i]->selected < 0 || ordered[i]->selected >= actions)
                {
                    valid = 0;
                    break;
                }
                observed[ordered[i]->selected]++;
            }
        }
        if (valid)
        {
            double distance = 0.0;
            size_t trials = 0u;
            if (pe_strategy_frequency_fidelity_v1(target, observed,
                    (size_t)actions, &distance, &trials) ==
                PE_STRATEGY_PRACTICE_OK && trials > 0u)
            {
                *out_tv_sum += distance;
                (*out_contexts)++;
                if (trials == 1u)
                    (*out_single_sample_contexts)++;
                else
                    (*out_repeated_contexts)++;
            }
            else
                (*out_unavailable)++;
        }
        else
            (*out_unavailable)++;
        begin = end;
    }
    free(ordered);
    return 0;
}

/* Score the learner's observed distribution only after it has made repeated
 * choices at the same infoset. This is descriptive session data: it is not a
 * sample of the target population and it is separate from target-frequency
 * fidelity and single-action economic grades. */
static int observed_mix_economics_summary(
    pe_sol_mmap_t *view, const trainer_event_t *events, size_t event_count,
    const pe_trainer_ev_evidence_t *evidence,
    trainer_session_metrics_t *metrics)
{
    const trainer_event_t **ordered = NULL;
    if (!view || !metrics || (event_count > 0u && !events)) return -1;
    if (event_count == 0u) return 0;
    if (event_count > SIZE_MAX / sizeof(*ordered)) return -1;
    ordered = (const trainer_event_t **)malloc(event_count * sizeof(*ordered));
    if (!ordered) return -1;
    for (size_t i = 0u; i < event_count; ++i) ordered[i] = &events[i];
    qsort(ordered, event_count, sizeof(*ordered), compare_event_key);
    for (size_t begin = 0u; begin < event_count;)
    {
        size_t end = begin + 1u;
        while (end < event_count && ordered[end]->key == ordered[begin]->key)
            ++end;
        const trainer_event_t *first = ordered[begin];
        const size_t action_count = first->action_count > 0
            ? (size_t)first->action_count : 0u;
        if (end - begin >= 2u && action_count > 0u &&
            action_count <= PE_STRATEGY_ANALYSIS_MAX_ACTIONS)
        {
            size_t observed[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0u};
            double probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0.0};
            double target[PE_STRATEGY_ANALYSIS_MAX_ACTIONS] = {0.0};
            uint64_t stored_key = 0u;
            int stored_actions = 0;
            int valid = 1;
            for (size_t i = begin; i < end; ++i)
            {
                if (ordered[i]->action_count != first->action_count ||
                    ordered[i]->selected < 0 ||
                    (size_t)ordered[i]->selected >= action_count)
                {
                    valid = 0;
                    break;
                }
                ++observed[ordered[i]->selected];
            }
            if (valid &&
                pe_sol_mmap_get_strategy(view, first->infoset_index,
                    &stored_key, PE_STRATEGY_ANALYSIS_MAX_ACTIONS,
                    target, &stored_actions) == 0 &&
                stored_key == first->key &&
                stored_actions == first->action_count)
            {
                const pe_trainer_ev_evidence_row_t *row = evidence
                    ? pe_trainer_ev_evidence_find(evidence, first->key) : NULL;
                for (size_t action = 0u; action < action_count; ++action)
                    probabilities[action] =
                        (double)observed[action] / (double)(end - begin);
                if (!row || row->action_count != action_count)
                    ++metrics->observed_mix_ev_unavailable_contexts;
                else
                {
                    pe_strategy_mixed_decision_score_v1_t score;
                    if (pe_strategy_mixed_decision_score_v1(
                            probabilities, row->action_ev,
                            row->has_standard_errors
                                ? row->action_ev_standard_error : NULL,
                            action_count, evidence->ev_tolerance,
                            evidence->uncertainty_multiplier, &score) !=
                        PE_STRATEGY_DECISION_SCORE_OK)
                    {
                        free(ordered);
                        return -1;
                    }
                    if (score.classification ==
                        PE_STRATEGY_DECISION_EV_UNAVAILABLE)
                        ++metrics->observed_mix_ev_unavailable_contexts;
                    else
                    {
                        metrics->observed_mix_ev_loss_sum +=
                            score.estimated_ev_loss;
                        if (!isfinite(metrics->observed_mix_ev_loss_sum))
                        {
                            free(ordered);
                            return -1;
                        }
                        ++metrics->observed_mix_ev_contexts;
                        if (score.classification ==
                            PE_STRATEGY_DECISION_WITHIN_TOLERANCE)
                            ++metrics->observed_mix_ev_within_tolerance;
                        else if (score.classification ==
                                 PE_STRATEGY_DECISION_MATERIALLY_WORSE)
                            ++metrics->observed_mix_ev_materially_worse;
                        else
                            ++metrics->observed_mix_ev_uncertain;
                    }
                }
            }
            else
                ++metrics->observed_mix_ev_unavailable_contexts;
        }
        begin = end;
    }
    free(ordered);
    return 0;
}

static void adapt_progressive_difficulty(
    pe_sol_mmap_t *view, const trainer_event_t *events, size_t event_count,
    uint64_t key, int *difficulty)
{
    size_t observed[PE_STRATEGY_PRACTICE_MAX_ACTIONS] = {0u};
    double target[PE_STRATEGY_PRACTICE_MAX_ACTIONS];
    size_t trials = 0u;
    uint64_t stored_key = 0u;
    int actions = 0;
    if (!difficulty || event_count < 10u ||
        pe_sol_mmap_get_strategy(view, events[event_count - 1u].infoset_index,
                                 &stored_key,
                                 PE_STRATEGY_PRACTICE_MAX_ACTIONS,
                                 target, &actions) != 0 ||
        stored_key != key || actions <= 0 ||
        actions > (int)PE_STRATEGY_PRACTICE_MAX_ACTIONS)
        return;
    for (size_t i = 0u; i < event_count; ++i)
    {
        if (events[i].key != key) continue;
        if (events[i].action_count != actions || events[i].selected < 0 ||
            events[i].selected >= actions)
            return;
        observed[events[i].selected]++;
        trials++;
    }
    if (trials < 10u || trials % 10u != 0u) return;
    double distance = 0.0;
    size_t validated_trials = 0u;
    if (pe_strategy_frequency_fidelity_v1(
            target, observed, (size_t)actions, &distance, &validated_trials) !=
            PE_STRATEGY_PRACTICE_OK ||
        validated_trials != trials)
        return;
    if (distance <= 0.15 && *difficulty < 5)
        ++*difficulty;
    else if (distance >= 0.40 && *difficulty > 1)
        --*difficulty;
}

static int write_session(const char *path, const char *solution,
                         unsigned seed, int rounds, int answered, int correct,
                         double probability_loss, int difficulty,
                         drill_mode_t drill_mode,
                         scoring_mode_t scoring_mode,
                         const char *resumed_from,
                         const trainer_event_t *events, size_t event_count,
                         const trainer_session_metrics_t *metrics,
                         const pe_trainer_ev_evidence_t *evidence,
                         const char *solution_hash)
{
    FILE *file = fopen(path, "w");
    if (!file || !metrics)
    {
        if (file) fclose(file);
        return -1;
    }
    fputs("{\"schema\":\"pe-trainer-session/v3\",\"solution\":", file);
    json_string(file, solution);
    fputs(",\"solution_sha256\":", file);
    json_string(file, solution_hash ? solution_hash : "");
    fputs(",\"ev_evidence\":", file);
    if (evidence)
    {
        fputs("{\"schema\":\"pe-trainer-ev-evidence/v1\",\"source_sha256\":", file);
        json_string(file, evidence->solution_hash);
        fputs(",\"ev_provenance_sha256\":", file);
        json_string(file, evidence->ev_provenance_hash);
        fprintf(file, ",\"ev_source_digest_verified\":%s",
                evidence->ev_source_digest_verified ? "true" : "false");
        fputs(",\"units\":", file);
        json_string(file, evidence->units);
        fprintf(file, ",\"tolerance\":%.17g,\"uncertainty_multiplier\":%.17g,"
                      "\"rows_loaded\":%zu}", evidence->ev_tolerance,
                evidence->uncertainty_multiplier, evidence->row_count);
    }
    else
        fputs("null", file);
    fprintf(file, ",\"seed\":%u,\"rounds\":%d,\"answered\":%d,"
                  "\"best_answers\":%d,\"probability_loss\":%.17g,"
                  "\"legacy_probability_loss\":%.17g,"
                  "\"difficulty\":%d,\"drill_mode\":",
            seed, rounds, answered, correct, probability_loss, probability_loss,
            difficulty);
    json_string(file, drill_mode_name(drill_mode));
    fputs(",\"scoring_mode\":", file);
    json_string(file, scoring_mode_name(scoring_mode));
    fputs(",\"resumed_from\":", file);
    json_string(file, resumed_from ? resumed_from : "");
    fprintf(file,
            ",\"frequency_fidelity\":{\"contexts\":%zu,"
            "\"single_sample_contexts\":%zu,\"repeated_contexts\":%zu,"
            "\"unavailable_contexts\":%zu,\"observed_contexts\":%zu,"
            "\"coverage_rate\":",
            metrics->frequency_contexts,
            metrics->frequency_single_sample_contexts,
            metrics->frequency_repeated_contexts,
            metrics->frequency_unavailable_contexts,
            metrics->frequency_contexts +
                metrics->frequency_unavailable_contexts);
    if (metrics->frequency_contexts +
            metrics->frequency_unavailable_contexts > 0u)
        fprintf(file, "%.17g", (double)metrics->frequency_contexts /
                    (double)(metrics->frequency_contexts +
                             metrics->frequency_unavailable_contexts));
    else
        fputs("null", file);
    fputs(",\"mean_total_variation\":", file);
    if (metrics->frequency_contexts > 0u)
        fprintf(file, "%.17g", metrics->frequency_total_variation_sum /
                    (double)metrics->frequency_contexts);
    else
        fputs("null", file);
    fputs(",\"scope\":\"this_invocation\"},", file);
    fprintf(file,
            "\"economic_scoring\":{\"enabled\":%s,"
            "\"conditional_ev_decisions\":%zu,\"ev_unavailable_decisions\":%zu,"
            "\"within_tolerance\":%zu,\"materially_worse\":%zu,"
            "\"uncertain\":%zu,\"answered_decisions\":%d,"
            "\"ev_coverage_rate\":",
            scoring_mode == SCORE_ECONOMIC ? "true" : "false",
            metrics->conditional_ev_decisions,
            metrics->ev_unavailable_decisions,
            metrics->within_tolerance_decisions,
            metrics->materially_worse_decisions,
            metrics->uncertain_decisions,
            answered);
    if (metrics->conditional_ev_decisions +
            metrics->ev_unavailable_decisions > 0u)
        fprintf(file, "%.17g", (double)metrics->conditional_ev_decisions /
                    (double)(metrics->conditional_ev_decisions +
                             metrics->ev_unavailable_decisions));
    else
        fputs("null", file);
    fputs(",\"unknown_ev_rows\":", file);
    fprintf(file, "%zu,\"estimated_ev_loss_sum\":",
            metrics->ev_unavailable_decisions);
    if (metrics->conditional_ev_decisions > 0u)
        fprintf(file, "%.17g", metrics->estimated_ev_loss_sum);
    else
        fputs("null", file);
    fputs(",\"mean_ev_loss_per_scored_decision\":", file);
    if (metrics->conditional_ev_decisions > 0u)
        fprintf(file, "%.17g", metrics->estimated_ev_loss_sum /
                    (double)metrics->conditional_ev_decisions);
    else
        fputs("null", file);
    fprintf(file,
            ",\"scope\":\"this_invocation\"},"
            "\"mix_practice\":{\"sampled_target_actions\":%zu,"
            "\"matched_sampled_actions\":%zu,\"scope\":\"this_invocation\"},"
            "\"observed_mix_economics\":{\"enabled\":%s,"
            "\"repeated_contexts_scored\":%zu,"
            "\"repeated_contexts_ev_unavailable\":%zu,"
            "\"within_tolerance\":%zu,\"materially_worse\":%zu,"
            "\"uncertain\":%zu,"
            "\"mean_estimated_ev_loss\":",
            metrics->mix_sampled_actions, metrics->mix_matched_actions,
            scoring_mode == SCORE_MIX_PRACTICE && evidence ? "true" : "false",
            metrics->observed_mix_ev_contexts,
            metrics->observed_mix_ev_unavailable_contexts,
            metrics->observed_mix_ev_within_tolerance,
            metrics->observed_mix_ev_materially_worse,
            metrics->observed_mix_ev_uncertain);
    /* A repeated empirical action distribution is descriptive. It has no
     * inferred population or equilibrium guarantee. */
    if (metrics->observed_mix_ev_contexts > 0u)
        fprintf(file, "%.17g", metrics->observed_mix_ev_loss_sum /
                    (double)metrics->observed_mix_ev_contexts);
    else
        fputs("null", file);
    fprintf(file, ",\"estimated_ev_loss_sum\":");
    if (metrics->observed_mix_ev_contexts > 0u)
        fprintf(file, "%.17g", metrics->observed_mix_ev_loss_sum);
    else
        fputs("null", file);
    fputs(",\"scope\":\"descriptive_repeated_contexts_this_invocation\"}", file);
    fputs(",\"events\":[", file);
    for (size_t i = 0u; i < event_count; ++i)
    {
        if (i) fputc(',', file);
                fprintf(file, "{\"key\":\"0x%016llx\",\"selected\":%d,\"best\":%d,"
                      "\"action_count\":%d,\"target_sampled_action\":%d,"
                              "\"economic_classification\":",
                (unsigned long long)events[i].key, events[i].selected,
                events[i].best, events[i].action_count,
                events[i].target_sampled_action);
        json_string(file, scoring_mode == SCORE_ECONOMIC
            ? economic_classification_name(events[i].economic_classification)
            : "not_requested");
        fputs(",\"decision_context_hash\":", file);
        if (events[i].decision_context_hash[0])
            json_string(file, events[i].decision_context_hash);
        else
            fputs("null", file);
        fputs(",\"legal_actions_hash\":", file);
        if (events[i].legal_actions_hash[0])
            json_string(file, events[i].legal_actions_hash);
        else
            fputs("null", file);
        fputs(",\"estimated_ev_loss\":", file);
        if (scoring_mode == SCORE_ECONOMIC &&
            events[i].economic_classification !=
                PE_STRATEGY_DECISION_EV_UNAVAILABLE)
            fprintf(file, "%.17g", events[i].estimated_ev_loss);
        else
            fputs("null", file);
        fprintf(file,
                ",\"selected_probability\":%.17g,\"best_probability\":%.17g}",
                events[i].selected_probability, events[i].best_probability);
    }
    fputs("]}\n", file);
    return fclose(file) == 0 ? 0 : -1;
}

/* Generates a self-contained local browser trainer.  It is intentionally
 * static: opening the file never uploads solution data or needs a server. */
static int write_html_app(const char *path, pe_sol_mmap_t *view,
                          const trainer_label_t *labels, size_t label_count)
{
    FILE *file = fopen(path, "w");
    const size_t count = pe_sol_mmap_infoset_count(view);
    size_t emitted_spots = 0u;
    if (!file) return -1;
    fputs("<!doctype html><html><head><meta charset='utf-8'><title>poker-eval trainer</title>"
          "<style>body{font:16px system-ui;max-width:900px;margin:2rem auto;padding:0 1rem;"
          "background:#10131a;color:#eef}button{margin:.35rem;padding:.7rem 1rem;border:0;"
          "border-radius:.4rem;background:#385b9b;color:white;cursor:pointer}.card{background:#191e29;"
          "padding:1rem;border-radius:.6rem;margin:1rem 0}.muted{color:#9aa}</style></head><body>"
          "<h1>poker-eval trainer</h1><p class='muted'>Local mixed-strategy frequency practice</p>"
          "<div class='card'><div id='spot'></div><div id='actions'></div><div id='feedback'></div></div>"
          "<p>Choices recorded: <span id='seen'>0</span> · Context total variation: "
          "<span id='fidelity'>—</span> (lower is closer)</p><button onclick='nextSpot()'>Next spot</button>"
          "<script>const spots=[", file);
    for (size_t i = 0u; i < count; ++i)
    {
        uint64_t key = 0u;
        double probabilities[256];
        int actions = 0;
        if (pe_sol_mmap_get_strategy(view, i, &key, 256, probabilities, &actions) != 0) continue;
        if (emitted_spots != 0u) fputc(',', file);
        emitted_spots++;
        fprintf(file, "{key:\"0x%016llx\",actions:[", (unsigned long long)key);
        for (int action = 0; action < actions; ++action)
        {
            const trainer_label_t *label = NULL;
            for (size_t j = 0u; j < label_count; ++j)
                if (labels[j].key == key && labels[j].action == action) { label = &labels[j]; break; }
            if (action != 0) fputc(',', file);
            fprintf(file, "{n:%d,p:%g,label:", action, probabilities[action]);
            json_string(file, label && label->label[0] ? label->label : "action");
            fputs(",next:", file);
            if (label && label->has_next) fprintf(file, "\"0x%016llx\"", (unsigned long long)label->next_key);
            else fputs("null", file);
            fputc('}', file);
        }
        fputs("]", file);
        const trainer_label_t *spot = spot_for(labels, label_count, key);
        if (spot)
        {
            fputs(",street:", file); json_string(file, spot->street);
            fputs(",board:", file); json_string(file, spot->board);
            fputs(",runout:", file); json_string(file, spot->runout);
            fputs(",position:", file); json_string(file, spot->position);
        }
        fputc('}', file);
    }
    fputs("];let current=null,seen=0,samples=Object.create(null);"
          "function choose(){return spots[Math.floor(Math.random()*spots.length)];}"
          "function nextSpot(){current=choose();render();}function render(){if(!current)return;"
          "let m=[current.street,current.board,current.runout,current.position].filter(Boolean).join(' · ');"
          "document.getElementById('spot').innerHTML='<b>'+current.key+'</b> '+m;let box=document.getElementById('actions');"
          "box.innerHTML='';current.actions.forEach(a=>{let b=document.createElement('button');b.textContent=a.label+' ('+(100*a.p).toFixed(1)+'%)';"
          "b.onclick=()=>answer(a);box.appendChild(b);});document.getElementById('feedback').textContent='Choose your action.';}"
          "function answer(a){seen++;let s=samples[current.key];if(!s){s={counts:current.actions.map(()=>0),"
          "probabilities:current.actions.map(x=>x.p),trials:0};samples[current.key]=s;}"
          "s.counts[a.n]++;s.trials++;let tv=0;s.counts.forEach((n,i)=>{tv+=Math.abs(n/s.trials-s.probabilities[i]);});tv/=2;"
          "document.getElementById('feedback').textContent='Recorded. Repeated choices in this context have total variation '+tv.toFixed(3)+'.';"
          "document.getElementById('seen').textContent=seen;document.getElementById('fidelity').textContent=tv.toFixed(3);"
          "setTimeout(nextSpot,700);}nextSpot();</script></body></html>\n", file);
    return fclose(file) == 0 ? 0 : -1;
}

int main(int argc, char **argv)
{
    const char *solution = NULL;
    const char *labels_path = NULL;
    trainer_label_t *labels = NULL;
    size_t label_count = 0u;
    int rounds = 10;
    unsigned seed = 1u;
    const char *session_path = NULL;
    const char *resume_path = NULL;
    const char *export_html = NULL;
    const char *ev_evidence_path = NULL;
    const char *ev_source_path = NULL;
    drill_mode_t drill_mode = DRILL_PROGRESSIVE;
    scoring_mode_t scoring_mode = SCORE_FREQUENCY;
    for (int i = 1; i < argc; ++i)
    {
        if (strcmp(argv[i], "--solution") == 0 && i + 1 < argc)
            solution = argv[++i];
        else if (strcmp(argv[i], "--labels") == 0 && i + 1 < argc)
            labels_path = argv[++i];
        else if (strcmp(argv[i], "--rounds") == 0 && i + 1 < argc)
            rounds = atoi(argv[++i]);
        else if (strcmp(argv[i], "--seed") == 0 && i + 1 < argc)
            seed = (unsigned)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "--drill-mode") == 0 && i + 1 < argc)
        {
            if (!parse_drill_mode(argv[++i], &drill_mode)) {
                usage(argv[0]);
                return 2;
            }
        }
        else if (strcmp(argv[i], "--scoring-mode") == 0 && i + 1 < argc)
        {
            if (!parse_scoring_mode(argv[++i], &scoring_mode)) {
                usage(argv[0]);
                return 2;
            }
        }
        else if (strcmp(argv[i], "--ev-evidence") == 0 && i + 1 < argc)
            ev_evidence_path = argv[++i];
        else if (strcmp(argv[i], "--ev-source") == 0 && i + 1 < argc)
            ev_source_path = argv[++i];
        else if (strcmp(argv[i], "--session-json") == 0 && i + 1 < argc)
            session_path = argv[++i];
        else if (strcmp(argv[i], "--resume-session") == 0 && i + 1 < argc)
            resume_path = argv[++i];
        else if (strcmp(argv[i], "--export-html") == 0 && i + 1 < argc)
            export_html = argv[++i];
        else
        {
            usage(argv[0]);
            return 2;
        }
    }
    if (!solution || rounds <= 0 || rounds > 10000)
    {
        usage(argv[0]);
        return 2;
    }
    if (ev_evidence_path && !labels_path)
    {
        fprintf(stderr,
                "--ev-evidence requires --labels to verify the action order for each infoset\n");
        return 2;
    }
    if ((ev_source_path && !ev_evidence_path) ||
        (ev_evidence_path && scoring_mode != SCORE_ECONOMIC &&
         scoring_mode != SCORE_MIX_PRACTICE))
    {
        fprintf(stderr, "--ev-evidence requires --scoring-mode economic or mix-practice; --ev-source requires --ev-evidence\n");
        return 2;
    }
    if (load_labels(labels_path, &labels, &label_count) != 0)
    {
        fprintf(stderr, "Unable to open labels file\n");
        return 1;
    }

    int answered = 0;
    int correct = 0;
    int difficulty = 1;
    double probability_loss = 0.0;
    trainer_session_metrics_t session_metrics = {0};
    if (resume_path && load_session_summary(resume_path, &answered, &correct,
                                            &probability_loss) != 0)
    {
        fprintf(stderr, "Unable to read trainer session %s\n", resume_path);
        free(labels);
        return 1;
    }
    if (answered > 0)
    {
        double accuracy = (double)correct / (double)answered;
        difficulty = accuracy >= 0.80 ? 3 : accuracy >= 0.60 ? 2 : 1;
    }

    pe_sol_mmap_t *view = NULL;
    if (pe_sol_open_mmap(solution, &view) != 0)
    {
        fprintf(stderr, "Unable to open %s: %s\n", solution, strerror(errno));
        free(labels);
        return 1;
    }
    size_t count = pe_sol_mmap_infoset_count(view);
    if (count == 0)
    {
        fprintf(stderr, "Solution contains no infosets\n");
        pe_sol_close_mmap(view);
        return 1;
    }

    char solution_hash[PE_STRATEGY_CONTEXT_HASH_BYTES] = {0};
    pe_trainer_ev_evidence_t ev_evidence = {0};
    if (pe_sha256_file(solution, solution_hash) != 0)
    {
        fprintf(stderr, "Unable to hash solution artifact %s\n", solution);
        pe_sol_close_mmap(view);
        free(labels);
        return 1;
    }
    if (ev_evidence_path &&
        pe_trainer_ev_evidence_load(ev_evidence_path, solution,
                                    ev_source_path,
                                    &ev_evidence) != 0)
    {
        if (ev_source_path)
            fprintf(stderr,
                    "Invalid EV evidence or source digest mismatch (solution %s, EV source %s)\n",
                    solution, ev_source_path);
        else
            fprintf(stderr,
                    "Invalid EV evidence or solution digest mismatch (%s)\n",
                    solution);
        pe_sol_close_mmap(view);
        free(labels);
        return 1;
    }
    if (ev_evidence_path && !labels_path)
    {
        fprintf(stderr,
                "--ev-evidence requires --labels to verify the action vocabulary\n");
        pe_sol_close_mmap(view);
        pe_trainer_ev_evidence_destroy(&ev_evidence);
        free(labels);
        return 2;
    }

    if (export_html)
    {
        if (scoring_mode != SCORE_FREQUENCY)
        {
            fprintf(stderr, "--export-html currently supports only frequency practice.\n");
            pe_sol_close_mmap(view);
            pe_trainer_ev_evidence_destroy(&ev_evidence);
            free(labels);
            return 2;
        }
        const int result = write_html_app(export_html, view, labels, label_count);
        pe_sol_close_mmap(view);
        pe_trainer_ev_evidence_destroy(&ev_evidence);
        free(labels);
        if (result != 0) fprintf(stderr, "Unable to write trainer GUI %s\n", export_html);
        else printf("Wrote local trainer GUI: %s\n", export_html);
        return result == 0 ? 0 : 1;
    }

    printf("GTO trainer: %zu infosets, %d rounds (drill: %s, scoring: %s)\n",
           count, rounds, drill_mode_name(drill_mode),
           scoring_mode_name(scoring_mode));
    printf("Action labels: %s\n", label_count ? "loaded from metadata" : "numeric fallback");
    if (ev_evidence_path)
    {
        if (ev_evidence.ev_source_digest_verified)
            printf("Conditional EV evidence: %zu rows (%s); source digest matched %s\n",
                   ev_evidence.row_count, ev_evidence.units, ev_source_path);
        else
            printf("Conditional EV evidence: %zu rows (%s); EV source digest not independently checked\n",
                   ev_evidence.row_count, ev_evidence.units);
    }
    printf("Enter an action number, or q to stop.\n\n");

    trainer_event_t *events = NULL;
    size_t event_count = 0u;
    size_t event_capacity = 0u;
    unsigned random_state = seed;
    uint64_t path_key = 0u;
    size_t review_index = SIZE_MAX;
    for (int round = 0; round < rounds; ++round)
    {
        size_t index = SIZE_MAX;
        if (path_key != 0u &&
            !(drill_mode == DRILL_REVIEW && review_index != SIZE_MAX))
            for (size_t candidate = 0u; candidate < count; ++candidate)
            {
                uint64_t candidate_key = 0u;
                double ignored[256];
                int ignored_actions = 0;
                if (pe_sol_mmap_get_strategy(view, candidate, &candidate_key, 256,
                                             ignored, &ignored_actions) != 0)
                    continue;
                if (candidate_key == path_key) { index = candidate; break; }
            }
        if (index == SIZE_MAX)
            index = choose_spot(view, count, drill_mode, difficulty,
                                review_index, &random_state);
        if (index == SIZE_MAX) break;
        double probabilities[256];
        uint64_t key = 0;
        int actions = 0;
        if (pe_sol_mmap_get_strategy(view, index, &key, 256,
                                     probabilities, &actions) != 0 ||
            actions <= 0 || actions > 256)
        {
            fprintf(stderr, "Unable to read infoset %zu\n", index);
            pe_sol_close_mmap(view);
            return 1;
        }
        int best = 0;
        for (int action = 1; action < actions; ++action)
            if (probabilities[action] > probabilities[best])
                best = action;

        const pe_trainer_ev_evidence_row_t *evidence_row =
            (scoring_mode == SCORE_ECONOMIC ||
             scoring_mode == SCORE_MIX_PRACTICE)
                ? pe_trainer_ev_evidence_find(&ev_evidence, key) : NULL;
        if (evidence_row && evidence_row->action_count != (uint32_t)actions)
        {
            fprintf(stderr, "EV evidence action count mismatch for infoset 0x%016llx\n",
                    (unsigned long long)key);
            pe_sol_close_mmap(view);
            pe_trainer_ev_evidence_destroy(&ev_evidence);
            free(labels);
            free(events);
            return 1;
        }
        if (evidence_row && labels_path &&
            !evidence_actions_match_labels(evidence_row, labels, label_count))
        {
            fprintf(stderr,
                    "EV evidence action/context mapping does not match labels for infoset 0x%016llx\n",
                    (unsigned long long)key);
            pe_sol_close_mmap(view);
            pe_trainer_ev_evidence_destroy(&ev_evidence);
            free(labels);
            free(events);
            return 1;
        }
        const trainer_label_t *spot = spot_for(labels, label_count, key);
        const int level = spot_difficulty(probabilities, actions);
        printf("Spot %d/%d  infoset=0x%016llx", round + 1, rounds,
               (unsigned long long)key);
        if (spot && (spot->street[0] || spot->board[0]))
            printf("  street=%s board=%s", spot->street[0] ? spot->street : "?",
                   spot->board[0] ? spot->board : "?");
        if (spot && spot->runout[0]) printf(" runout=%s", spot->runout);
        if (spot && spot->position[0]) printf(" position=%s", spot->position);
        if (spot && spot->has_pot) printf(" pot=%.2f", spot->pot);
        if (evidence_row)
            printf(" context=%s", evidence_row->decision_context_hash);
        printf(" difficulty=%d/5", level);
        putchar('\n');
        printf("Available actions:");
        for (int action = 0; action < actions; ++action)
        {
            const char *label = label_for(labels, label_count, key, action);
            if (evidence_row)
                printf(" %d=%s", action,
                       evidence_row->action_descriptors[action]);
            else if (label) printf(" %d=%s", action, label);
            else printf(" %d", action);
        }
        printf("\nYour action: ");
        fflush(stdout);
        char answer[32];
        if (!fgets(answer, sizeof(answer), stdin) || answer[0] == 'q' || answer[0] == 'Q')
            break;
        char *end = NULL;
        long selected = strtol(answer, &end, 10);
        if (end == answer || selected < 0 || selected >= actions)
        {
            printf("Invalid action.\n\n");
            --round;
            continue;
        }
        ++answered;
        const int frequency_best = probabilities[selected] >= probabilities[best];
        int target_sampled_action = -1;
        pe_strategy_decision_score_v1_t economic_score;
        memset(&economic_score, 0, sizeof(economic_score));
        economic_score.classification = PE_STRATEGY_DECISION_EV_UNAVAILABLE;
        if (scoring_mode == SCORE_ECONOMIC)
        {
            if (pe_strategy_decision_score_v1(
                    evidence_row ? evidence_row->action_ev : NULL,
                    evidence_row && evidence_row->has_standard_errors
                        ? evidence_row->action_ev_standard_error : NULL,
                    (size_t)actions, (size_t)selected,
                    ev_evidence_path ? ev_evidence.ev_tolerance : 0.0,
                    ev_evidence_path ? ev_evidence.uncertainty_multiplier : 1.96,
                    &economic_score) !=
                PE_STRATEGY_DECISION_SCORE_OK)
            {
                fprintf(stderr, "Unable to score decision %zu\n", index);
                pe_sol_close_mmap(view);
                pe_trainer_ev_evidence_destroy(&ev_evidence);
                free(labels);
                free(events);
                return 1;
            }
            switch (economic_score.classification)
            {
            case PE_STRATEGY_DECISION_EV_UNAVAILABLE:
                session_metrics.ev_unavailable_decisions++;
                break;
            case PE_STRATEGY_DECISION_WITHIN_TOLERANCE:
                session_metrics.conditional_ev_decisions++;
                session_metrics.within_tolerance_decisions++;
                break;
            case PE_STRATEGY_DECISION_MATERIALLY_WORSE:
                session_metrics.conditional_ev_decisions++;
                session_metrics.materially_worse_decisions++;
                break;
            case PE_STRATEGY_DECISION_UNCERTAIN:
                session_metrics.conditional_ev_decisions++;
                session_metrics.uncertain_decisions++;
                break;
            default:
                fprintf(stderr, "Invalid economic score classification\n");
                pe_sol_close_mmap(view);
                free(labels);
                free(events);
                return 1;
            }
            if (economic_score.classification !=
                PE_STRATEGY_DECISION_EV_UNAVAILABLE)
            {
                session_metrics.estimated_ev_loss_sum +=
                    economic_score.estimated_ev_loss;
                if (!isfinite(session_metrics.estimated_ev_loss_sum))
                {
                    fprintf(stderr, "Economic session metric overflow\n");
                    pe_sol_close_mmap(view);
                    free(labels);
                    free(events);
                    return 1;
                }
            }
        }
        else if (scoring_mode == SCORE_MIX_PRACTICE)
        {
            unsigned random_value = next_random(&random_state);
            double draw = (double)random_value /
                          ((double)UINT_MAX + 1.0);
            size_t sampled = 0u;
            if (pe_strategy_mix_sample_v1(probabilities, (size_t)actions,
                                           draw, &sampled) !=
                PE_STRATEGY_PRACTICE_OK)
            {
                fprintf(stderr, "Invalid strategy distribution at infoset %zu\n", index);
                pe_sol_close_mmap(view);
                free(labels);
                free(events);
                return 1;
            }
            target_sampled_action = (int)sampled;
            session_metrics.mix_sampled_actions++;
            if (target_sampled_action == (int)selected)
                session_metrics.mix_matched_actions++;
        }
        if (frequency_best)
            ++correct;
        else
            probability_loss += probabilities[best] - probabilities[selected];
        if (event_count == event_capacity)
        {
            size_t next = event_capacity ? event_capacity * 2u : 16u;
            trainer_event_t *grown = realloc(events, next * sizeof(*events));
            if (!grown)
            {
                fprintf(stderr, "Unable to record trainer session\n");
                free(events);
                pe_sol_close_mmap(view);
                free(labels);
                return 1;
            }
            events = grown;
            event_capacity = next;
        }
        memset(&events[event_count], 0, sizeof(events[event_count]));
        events[event_count].key = key;
        events[event_count].infoset_index = index;
        events[event_count].action_count = actions;
        events[event_count].selected = (int)selected;
        events[event_count].best = best;
        events[event_count].target_sampled_action = target_sampled_action;
        events[event_count].economic_classification =
            economic_score.classification;
        events[event_count].selected_probability = probabilities[selected];
        events[event_count].best_probability = probabilities[best];
        events[event_count].estimated_ev_loss = economic_score.estimated_ev_loss;
        if (evidence_row)
        {
            (void)snprintf(events[event_count].decision_context_hash,
                           sizeof(events[event_count].decision_context_hash),
                           "%s", evidence_row->decision_context_hash);
            (void)snprintf(events[event_count].legal_actions_hash,
                           sizeof(events[event_count].legal_actions_hash),
                           "%s", evidence_row->legal_actions_hash);
        }
        ++event_count;
        if (scoring_mode == SCORE_FREQUENCY &&
            drill_mode == DRILL_PROGRESSIVE)
            adapt_progressive_difficulty(view, events, event_count, key,
                                         &difficulty);
        printf("Solved strategy:\n");
        for (int action = 0; action < actions; ++action)
        {
            const char *label = label_for(labels, label_count, key, action);
            printf("  action %d%s%s%s: %.1f%%\n", action, label ? " (" : "",
                   label ? label : "", label ? ")" : "", probabilities[action] * 100.0);
        }
        if (scoring_mode == SCORE_FREQUENCY)
        {
            printf("Frequency practice: recorded action %ld at target frequency %.1f%%; "
                   "evaluate repeated choices by distribution fidelity, not as a single-hand EV grade.\n\n",
                   selected, probabilities[selected] * 100.0);
        }
        else if (scoring_mode == SCORE_ECONOMIC)
        {
            if (economic_score.classification ==
                PE_STRATEGY_DECISION_EV_UNAVAILABLE)
                printf("Economic grade unavailable: no verified conditional action EV evidence for this .pe_sol row.\n"
                       "No EV loss inferred from frequency. Chosen frequency %.1f%%; highest frequency action %d (%.1f%%).\n\n",
                       probabilities[selected] * 100.0, best,
                       probabilities[best] * 100.0);
            else
                printf("Economic grade: %s; estimated EV loss %.6g %s (context %s).\n\n",
                       economic_classification_name(economic_score.classification),
                       economic_score.estimated_ev_loss, ev_evidence.units,
                       evidence_row->decision_context_hash);
        }
        else
        {
            printf("Mix practice target: action %d from the solved distribution. ",
                   target_sampled_action);
            if (target_sampled_action == (int)selected)
                printf("Your action %ld matched this draw. This is not an EV grade.\n\n",
                       selected);
            else
                printf("Your action %ld did not match this draw. This is not an EV grade.\n\n",
                       selected);
        }
        {
            const trainer_label_t *transition = transition_for(
                labels, label_count, key, (int)selected);
            path_key = transition ? transition->next_key : 0u;
        }
        if (drill_mode == DRILL_REVIEW)
            review_index = index;
    }
    printf("Session: %zu choices recorded in this invocation.\n", event_count);
    if (scoring_mode == SCORE_MIX_PRACTICE)
        printf("Mix practice: %zu/%zu sampled target actions matched.\n",
               session_metrics.mix_matched_actions,
               session_metrics.mix_sampled_actions);
    printf("Legacy highest-frequency picks: %d/%d; legacy strategy-probability loss: %.4f\n",
           correct, answered, probability_loss);
    if (frequency_fidelity_summary(view, events, event_count,
            &session_metrics.frequency_contexts,
            &session_metrics.frequency_single_sample_contexts,
            &session_metrics.frequency_repeated_contexts,
            &session_metrics.frequency_unavailable_contexts,
            &session_metrics.frequency_total_variation_sum) != 0)
        fprintf(stderr, "Unable to summarize frequency fidelity\n");
    if (scoring_mode == SCORE_MIX_PRACTICE &&
        observed_mix_economics_summary(
            view, events, event_count,
            ev_evidence_path ? &ev_evidence : NULL,
            &session_metrics) != 0)
    {
        fprintf(stderr, "Unable to summarize observed mix economics\n");
        pe_sol_close_mmap(view);
        pe_trainer_ev_evidence_destroy(&ev_evidence);
        free(labels);
        free(events);
        return 1;
    }
    if (session_metrics.frequency_contexts > 0u)
        printf("Frequency fidelity: mean per-context total variation %.4f across %zu/%zu eligible spots.\n",
               session_metrics.frequency_total_variation_sum /
                   (double)session_metrics.frequency_contexts,
               session_metrics.frequency_contexts,
               session_metrics.frequency_contexts +
                   session_metrics.frequency_unavailable_contexts);
    if (scoring_mode == SCORE_ECONOMIC)
    {
        const size_t scored = session_metrics.conditional_ev_decisions;
        const size_t unavailable = session_metrics.ev_unavailable_decisions;
        const size_t total = scored + unavailable;
        printf("Economic scoring: EV coverage %zu/%zu; %zu decisions have unavailable EV. No loss is inferred for unknown rows.\n",
               scored, total, unavailable);
    }
    if (scoring_mode == SCORE_MIX_PRACTICE && ev_evidence_path)
    {
        printf("Observed mix EV: %zu repeated contexts scored (%zu within tolerance, %zu materially worse, %zu uncertain), %zu unavailable; ",
               session_metrics.observed_mix_ev_contexts,
               session_metrics.observed_mix_ev_within_tolerance,
               session_metrics.observed_mix_ev_materially_worse,
               session_metrics.observed_mix_ev_uncertain,
               session_metrics.observed_mix_ev_unavailable_contexts);
        if (session_metrics.observed_mix_ev_contexts > 0u)
            printf("mean point-estimate loss %.6g %s. ",
                   session_metrics.observed_mix_ev_loss_sum /
                       (double)session_metrics.observed_mix_ev_contexts,
                   ev_evidence.units[0] ? ev_evidence.units : "unknown units");
        printf("Descriptive only, with no population or exploitability claim.\n");
    }
    if (session_path && write_session(session_path, solution, seed, rounds,
                                      answered, correct, probability_loss,
                                      difficulty, drill_mode, scoring_mode,
                                      resume_path, events, event_count,
                                      &session_metrics,
                                      ev_evidence_path ? &ev_evidence : NULL,
                                      solution_hash) != 0)
        fprintf(stderr, "Unable to write trainer session %s\n", session_path);
    pe_sol_close_mmap(view);
    pe_trainer_ev_evidence_destroy(&ev_evidence);
    free(labels);
    free(events);
    return 0;
}
