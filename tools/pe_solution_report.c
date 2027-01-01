/* pe_solution_report - aggregate a .pe_sol by optional spot metadata. */

#include <poker_eval/engine/solvers/cfr/mpf_compact_storage.h>
#include <poker_eval/engine/solvers/cfr/pe_sol_strategy_external_game.h>
#include <poker_eval/solver/pe_external_best_response.h>
#include <poker_eval/solver/pe_monker.h>
#include <poker_eval/solver/pe_monker_key.h>
#include <poker_eval/solver/pe_monker_strategy.h>
#include <poker_eval/solver/pe_strategy_analysis.h>
#include <poker_eval/solver/pe_strategy_rules.h>

#include "pe_trainer_ev_evidence.h"
#include "pe_sha256.h"
#include "pe_external_game_manifest.h"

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
#define PE_REPORT_CONTEXT_ARTIFACT_ROLE_COUNT 13u
#define PE_REPORT_MAX_ARTIFACT_PATH_BYTES 4096u
#define PE_REPORT_MAX_CONTEXT_ARTIFACT_ROWS \
    (PE_REPORT_MAX_CONTEXTS * PE_REPORT_CONTEXT_ARTIFACT_ROLE_COUNT)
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
    uint64_t hand_mask;
    int has_hand_mask;
    char *action_spec;
    size_t action_spec_size;
} metadata_row_t;

typedef struct {
    pe_strategy_context_v1_t value;
} context_row_t;

typedef struct {
    pe_sol_mmap_t *view;
    const metadata_row_t *metadata;
    size_t metadata_count;
    const context_row_t *contexts;
    size_t context_count;
    const pe_strategy_context_v1_t *context;
    const pe_strategy_action_vocabulary_t *actions;
    pe_strategy_weight_kind_v1_t weight_kind;
    pe_strategy_hand_mapping_v1_t hand_mapping;
    const pe_trainer_ev_evidence_t *ev_evidence;
    uint64_t scan_index;
    uint64_t emitted;
    double probabilities[PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS]
                        [PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
    double conditional_action_evs[PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS]
                                 [PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
    double action_ev_standard_errors[PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS]
                                    [PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
    pe_strategy_analysis_row_v1_t rows[PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS];
} native_analysis_adapter_t;

typedef struct {
    const mpf_tree_def_t *tree;
    const pe_monker_strategy_t *strategy;
    const pe_monker_classes_t *classes;
    const pe_strategy_action_vocabulary_t *actions;
    const pe_strategy_context_v1_t *context;
    const pe_trainer_ev_evidence_t *ev_evidence;
    uint32_t node_index;
    uint32_t class_count;
    uint64_t emitted;
    size_t ev_rows_matched;
    int action_map[PE_REPORT_MAX_ACTIONS];
    char source_action_names[PE_REPORT_MAX_ACTIONS]
                            [PE_REPORT_ACTION_NAME_BYTES];
    double probabilities[PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS]
                        [PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
    double conditional_action_evs[PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS]
                                 [PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
    double action_ev_standard_errors[PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS]
                                    [PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
} monker_analysis_adapter_t;

typedef struct {
    FILE *out;
    const char *source_sha256;
    const char *weight_provenance_sha256;
    pe_strategy_weight_kind_v1_t weight_kind;
    const char *context_artifact_manifest_sha256;
    const pe_trainer_ev_evidence_t *ev_evidence;
    int exact_reach_verified;
    pe_strategy_hand_mapping_v1_t hand_mapping;
    uint32_t hand_card_count;
    const char *source_row_encoding;
    uint32_t decoder_version;
    pe_strategy_analysis_eligibility_v1_t eligibility;
} analysis_writer_t;

typedef struct {
    const char *baseline_action;
    const char *candidate_action;
} retained_action_policy_pair_t;

static const char *analysis_weight_kind_name(
    pe_strategy_weight_kind_v1_t weight_kind)
{
    switch (weight_kind)
    {
    case PE_STRATEGY_WEIGHT_RANGE_PRIOR: return "range_prior";
    case PE_STRATEGY_WEIGHT_REALIZATION_REACH: return "realization_reach";
    case PE_STRATEGY_WEIGHT_COUNTERFACTUAL_REACH:
        return "counterfactual_reach";
    case PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED:
        return "unit_fallback_unverified";
    default: return NULL;
    }
}

static int parse_analysis_weight_kind(const char *text,
                                     pe_strategy_weight_kind_v1_t *out)
{
    if (!text || !out)
        return -1;
    if (strcmp(text, "range_prior") == 0)
        *out = PE_STRATEGY_WEIGHT_RANGE_PRIOR;
    else if (strcmp(text, "realization_reach") == 0)
        *out = PE_STRATEGY_WEIGHT_REALIZATION_REACH;
    else if (strcmp(text, "counterfactual_reach") == 0)
        *out = PE_STRATEGY_WEIGHT_COUNTERFACTUAL_REACH;
    else if (strcmp(text, "unit_fallback_unverified") == 0)
        *out = PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED;
    else
        return -1;
    return 0;
}

static int parse_nonnegative_double_argument(const char *text, double *out)
{
    char *end = NULL;
    double value;
    if (!text || !out)
        return -1;
    errno = 0;
    value = strtod(text, &end);
    if (errno == ERANGE || end == text || *end != '\0' ||
        !isfinite(value) || value < 0.0)
        return -1;
    *out = value;
    return 0;
}

static int retained_action_policy(
    const char *selected_action,
    const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions,
    double out_action_probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS])
{
    uint32_t selected = UINT32_MAX;

    (void)context;
    if (!selected_action || !actions || !out_action_probabilities ||
        actions->count == 0u ||
        actions->count > PE_STRATEGY_ANALYSIS_MAX_ACTIONS)
        return -1;
    for (uint32_t action = 0u; action < actions->count; ++action)
        if (strcmp(actions->descriptors[action], selected_action) == 0)
        {
            selected = action;
            break;
        }
    if (selected == UINT32_MAX)
        return 1;
    for (uint32_t action = 0u; action < actions->count; ++action)
        out_action_probabilities[action] = action == selected ? 1.0 : 0.0;
    return 0;
}

static int retained_baseline_policy(
    void *user_data, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions, uint64_t hand_id,
    double out_action_probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS])
{
    const retained_action_policy_pair_t *policies = user_data;
    (void)hand_id;
    return retained_action_policy(
        policies ? policies->baseline_action : NULL, context, actions,
        out_action_probabilities);
}

static int retained_candidate_policy(
    void *user_data, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions, uint64_t hand_id,
    double out_action_probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS])
{
    const retained_action_policy_pair_t *policies = user_data;
    (void)hand_id;
    return retained_action_policy(
        policies ? policies->candidate_action : NULL, context, actions,
        out_action_probabilities);
}

static int retained_identity_hash(const char *kind,
                                  const pe_strategy_context_v1_t *context,
                                  const char *action, char out_hash[72])
{
    char identity[PE_STRATEGY_CONTEXT_HASH_BYTES +
                  PE_STRATEGY_ACTION_DESCRIPTOR_BYTES + 96u];
    int length;

    if (!kind || !context || !action || !out_hash)
        return -1;
    length = snprintf(identity, sizeof(identity),
                      "pe-strategy-retained-%s/v1\ncontext=%s\naction=%s\n",
                      kind, context->decision_context_hash, action);
    if (length < 0 || (size_t)length >= sizeof(identity))
        return -1;
    return pe_sha256_bytes(identity, (size_t)length, out_hash);
}

static int retained_actions_are_legal(
    const pe_strategy_action_vocabulary_t *actions,
    const char *baseline_action, const char *candidate_action)
{
    int baseline_found = 0;
    int candidate_found = 0;
    if (!actions || !baseline_action || !candidate_action)
        return 0;
    for (uint32_t action = 0u; action < actions->count; ++action)
    {
        baseline_found |= strcmp(actions->descriptors[action],
                                 baseline_action) == 0;
        candidate_found |= strcmp(actions->descriptors[action],
                                  candidate_action) == 0;
    }
    return baseline_found && candidate_found;
}

static int parse_size_argument(const char *text, size_t *out)
{
    char *end = NULL;
    unsigned long long value;
    if (!text || !*text || !out || *text == '-')
        return -1;
    errno = 0;
    value = strtoull(text, &end, 10);
    if (errno == ERANGE || end == text || *end != '\0' ||
        value == 0u || value > SIZE_MAX)
        return -1;
    *out = (size_t)value;
    return 0;
}

static int parse_u64_argument(const char *text, uint64_t *out)
{
    size_t value;
    if (parse_size_argument(text, &value) != 0)
        return -1;
    *out = (uint64_t)value;
    return 0;
}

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
    int context_artifacts_verified;
    pe_strategy_context_v1_t context;
    /* 0: supplied metadata, 1: unverified unit fallback, 2: Monker class count. */
    int weight_source;
    size_t missing_strategy_rows;
    size_t monker_byte_quantized_rows;
    size_t monker_unspecified_rows;
    uint64_t monker_stored_step_sum_min;
    uint64_t monker_stored_step_sum_max;
    uint64_t monker_stored_step_sum_total;
    int monker_row_provenance_available;
    char monker_source_action_labels[PE_REPORT_ACTION_SPEC_BYTES];
    int monker_source_action_labels_available;
    size_t rows_with_conditional_ev;
    size_t rows_with_ev_uncertainty;
    double local_policy_ev_sum;
    double best_action_ev_sum;
    double local_policy_regret_sum;
} report_group_t;

static void usage(const char *program)
{
    fprintf(stderr,
            "Usage: %s --solution FILE [--metadata CSV] [--contexts CSV] [--ev-evidence TSV] [--source-sha256 HASH] [--json FILE] [--html FILE] [--trainer-labels CSV]\n"
            "       %s --solution FILE --metadata CSV --contexts CSV --context-artifacts TSV\n"
            "       %s --monker-tree TREE --monker-mkr MKR [--tree-sha256 HASH --mkr-sha256 HASH] [--entry NAME]\n"
            "       %s --decode-key HEX [--packed-board-shift N --packed-board-cards N]\n"
            "       %s --solution FILE --metadata CSV --contexts CSV --analysis-context HASH --analysis-jsonl FILE\n"
            "Exact joint reach: add --reach-game pe-external-game/v1.tsv|v2.tsv --context-artifacts TSV\n"
            "Reach budgets: --reach-max-bytes N --reach-max-nodes N --reach-max-index-bytes N --reach-max-time-ms N\n"
            "Metadata CSV columns: key,street,board,weight[,flop,runout,actions,context_id,policy_hash,tree_hash]\n"
            "Versioned decision contexts: --contexts FILE (pe-strategy-context/v1)\n"
            "Optional conditional action EV evidence: --ev-evidence FILE (native v1 or typed-source v2)\n"
            "For Monker analysis JSONL, v2 evidence must bind source_kind=monker_mkr.\n"
            "Optional --ev-source FILE verifies the evidence provenance SHA-256 against source bytes.\n"
            "Optional source files for every context hash: --context-artifacts TSV\n"
            "Trainer labels require a native solution, metadata, complete contexts, and verified context artifacts.\n"
            "Use canonical action descriptors separated by | (e.g. fold|call|raise_to:6bb).\n"
            "Use context_id only for an immutable full decision-context identity.\n"
            "Optional --analysis-weight-kind KIND uses metadata weights as caller-declared range_prior, realization_reach, or counterfactual_reach; default is an unverified unit fallback.\n"
            "Optional retained-value JSON fields require native conditional EV evidence and explicit weights: --retained-value-baseline-action ACTION --retained-value-candidate-action ACTION [--retained-value-denominator-tolerance TOL].\n"
            "Retained-value actions must be canonical action descriptors; local frozen-continuation metrics do not replace global BR/NashConv.\n"
            "--reach-game traverses an explicit host-supplied tree; it does not infer ranges, boards, payoffs, or tree semantics from .pe_sol. Reach weights are exact and bound to the solution, context sidecar, action order, and context artifacts.\n"
            "Without context_id, native infosets are reported separately by key.\n"
            "Source SHA-256 values are computed from the input files; optional hash flags assert expected values.\n"
            "Aggregation: --aggregate board|flop|runout (default board)\n",
            program, program, program, program, program);
}

static int write_trainer_labels(FILE *file, uint64_t key,
                                const metadata_row_t *meta,
                                const pe_strategy_context_v1_t *context,
                                int action_count,
                                char action_names[PE_REPORT_MAX_ACTIONS]
                                                [PE_REPORT_ACTION_NAME_BYTES])
{
    if (!file || !meta || !context || !meta->street[0] || !meta->board[0] ||
        !context->decision_context_hash[0] ||
        action_count <= 0 || action_count > PE_REPORT_MAX_ACTIONS)
        return -1;
    for (int action = 0; action < action_count; ++action)
    {
        const char *label = action_names[action];
        /* The trainer currently accepts an unquoted CSV subset. Reject fields
         * outside that subset instead of emitting a lossy action map. */
        if (!label[0] || strpbrk(label, ",\r\n\"\t")) return -1;
        if (fprintf(file, "0x%016" PRIx64 ",%s,%s,%d,%s,-,%s\n",
                    key, meta->street, meta->board, action, label,
                    context->decision_context_hash) < 0)
            return -1;
    }
    return 0;
}

static int valid_source_hash(const char *hash)
{
    size_t length = 0u;
    if (!hash || strncmp(hash, "sha256:", 7u) != 0)
        return 0;
    while (length < 72u && hash[length] != '\0')
        ++length;
    if (length != 71u)
        return 0;
    for (size_t i = 7u; i < 71u; ++i)
        if (!((hash[i] >= '0' && hash[i] <= '9') ||
              (hash[i] >= 'a' && hash[i] <= 'f') ||
              (hash[i] >= 'A' && hash[i] <= 'F')))
            return 0;
    return 1;
}

static int source_hash_matches(const char *expected, const char *actual)
{
    for (size_t i = 0u; i < 72u; ++i)
    {
        char value = expected[i];
        if (value >= 'A' && value <= 'F')
            value = (char)(value - 'A' + 'a');
        if (value != actual[i])
            return 0;
    }
    return 1;
}

static size_t bounded_text_length(const char *text, size_t capacity)
{
    size_t length = 0u;
    while (length < capacity && text[length] != '\0')
        ++length;
    return length;
}

static int copy_text(char *destination, size_t destination_capacity,
                     const char *source, size_t source_capacity)
{
    size_t length;
    if (!destination || !source || destination_capacity == 0u)
        return -1;
    length = bounded_text_length(source, source_capacity);
    if (length >= destination_capacity || length == source_capacity)
        return -1;
    for (size_t i = 0u; i <= length; ++i)
        destination[i] = source[i];
    return 0;
}

static int append_text(char *destination, size_t destination_capacity,
                       size_t *written, const char *source,
                       size_t source_capacity)
{
    size_t length = bounded_text_length(source, source_capacity);
    if (length == source_capacity || *written >= destination_capacity ||
        length >= destination_capacity - *written)
        return -1;
    for (size_t i = 0u; i < length; ++i)
        destination[(*written)++] = source[i];
    destination[*written] = '\0';
    return 0;
}

static int append_hex64(char *destination, size_t destination_capacity,
                        size_t *written, uint64_t value)
{
    static const char digits[] = "0123456789abcdef";
    if (*written > destination_capacity ||
        16u >= destination_capacity - *written)
        return -1;
    for (size_t i = 0u; i < 16u; ++i)
    {
        unsigned shift = (unsigned)((15u - i) * 4u);
        destination[*written + i] = digits[(value >> shift) & 0x0fu];
    }
    *written += 16u;
    destination[*written] = '\0';
    return 0;
}

static void write_u32_json(FILE *out, uint32_t value)
{
    char digits[10];
    size_t count = 0u;
    do
    {
        digits[count++] = (char)('0' + value % 10u);
        value /= 10u;
    } while (value != 0u);
    while (count != 0u)
        fputc(digits[--count], out);
}

static void write_u64_json(FILE *out, uint64_t value)
{
    char digits[20];
    size_t count = 0u;
    do
    {
        digits[count++] = (char)('0' + value % 10u);
        value /= 10u;
    } while (value != 0u);
    while (count != 0u)
        fputc(digits[--count], out);
}

static void write_hex64_json(FILE *out, uint64_t value)
{
    static const char digits[] = "0123456789abcdef";
    for (size_t i = 0u; i < 16u; ++i)
    {
        unsigned shift = (unsigned)((15u - i) * 4u);
        fputc(digits[(value >> shift) & 0x0fu], out);
    }
}

static void write_u64_decimal(FILE *out, uint64_t value)
{
    char digits[20];
    size_t count = 0u;
    do
    {
        digits[count++] = (char)('0' + value % 10u);
        value /= 10u;
    } while (value != 0u);
    while (count > 0u)
        fputc(digits[--count], out);
}

static void trim(char *text, size_t capacity)
{
    size_t length = bounded_text_length(text, capacity);
    size_t start = 0u;
    size_t end = length;
    while (start < length && (text[start] == ' ' || text[start] == '\t' ||
                              text[start] == '\r' || text[start] == '\n'))
        ++start;
    while (end > start && (text[end - 1u] == ' ' || text[end - 1u] == '\t' ||
                           text[end - 1u] == '\r' || text[end - 1u] == '\n'))
        --end;
    for (size_t i = 0u; i < end - start; ++i)
        text[i] = text[start + i];
    text[end - start] = '\0';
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
        trim(line, sizeof(line));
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
        if (copy_text(rows[used].street, sizeof(rows[used].street), fields[1],
                      sizeof(line) - (size_t)(fields[1] - line)) != 0 ||
            copy_text(rows[used].board, sizeof(rows[used].board), fields[2],
                      sizeof(line) - (size_t)(fields[2] - line)) != 0 ||
            (n >= 5 && copy_text(rows[used].flop, sizeof(rows[used].flop),
                                 fields[4], sizeof(line) -
                                 (size_t)(fields[4] - line)) != 0) ||
            (n >= 6 && copy_text(rows[used].runout, sizeof(rows[used].runout),
                                 fields[5], sizeof(line) -
                                 (size_t)(fields[5] - line)) != 0))
        {
            for (size_t i = 0u; i < used; ++i)
                free(rows[i].action_spec);
            free(rows);
            fclose(file);
            return -1;
        }
        if (n >= 7 && fields[6][0])
        {
            size_t field_capacity = sizeof(line) -
                                    (size_t)(fields[6] - line);
            size_t action_spec_size = bounded_text_length(fields[6],
                                                           field_capacity);
            if (action_spec_size == field_capacity ||
                action_spec_size >= PE_REPORT_ACTION_SPEC_BYTES)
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
            for (size_t i = 0u; i <= action_spec_size; ++i)
                rows[used].action_spec[i] = fields[6][i];
            rows[used].action_spec_size = action_spec_size;
        }
        if ((n >= 8 && copy_text(rows[used].context_id,
                                 sizeof(rows[used].context_id), fields[7],
                                 sizeof(line) - (size_t)(fields[7] - line)) != 0) ||
            (n >= 9 && copy_text(rows[used].policy_hash,
                                 sizeof(rows[used].policy_hash), fields[8],
                                 sizeof(line) - (size_t)(fields[8] - line)) != 0) ||
            (n >= 10 && copy_text(rows[used].tree_hash,
                                  sizeof(rows[used].tree_hash), fields[9],
                                  sizeof(line) - (size_t)(fields[9] - line)) != 0))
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
                             const char *source, size_t source_capacity)
{
    return copy_text(destination, PE_STRATEGY_CONTEXT_HASH_BYTES,
                     source, source_capacity);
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
        trim(line, sizeof(line));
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
                if (copy_context_hash(
                        hashes[h], fields[field_index[h]],
                        sizeof(line) -
                            (size_t)(fields[field_index[h]] - line)) != 0)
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

static int find_context_index(const context_row_t *rows, size_t count,
                              const char *decision_context_hash,
                              size_t *out_index)
{
    size_t lo = 0u, hi = count;
    if (!rows || !decision_context_hash || !out_index)
        return -1;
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
    if (lo >= count || strcmp(rows[lo].value.decision_context_hash,
                              decision_context_hash) != 0)
        return -1;
    *out_index = lo;
    return 0;
}

static const char *context_artifact_hash(
    const pe_strategy_context_v1_t *context, const char *role)
{
    if (strcmp(role, "canonical_game") == 0) return context->canonical_game_hash;
    if (strcmp(role, "game_tree") == 0) return context->game_tree_hash;
    if (strcmp(role, "frozen_policy") == 0) return context->frozen_policy_hash;
    if (strcmp(role, "ordered_history") == 0) return context->ordered_history_hash;
    if (strcmp(role, "seat_state") == 0) return context->seat_state_hash;
    if (strcmp(role, "pot_commitments_stacks") == 0)
        return context->pot_commitments_stacks_hash;
    if (strcmp(role, "rules") == 0) return context->rules_hash;
    if (strcmp(role, "payoff") == 0) return context->payoff_hash;
    if (strcmp(role, "rake") == 0) return context->rake_hash;
    if (strcmp(role, "antes") == 0) return context->antes_hash;
    if (strcmp(role, "legal_actions") == 0) return context->legal_actions_hash;
    if (strcmp(role, "range_provenance") == 0)
        return context->range_provenance_hash;
    if (strcmp(role, "chance_provenance") == 0)
        return context->chance_provenance_hash;
    return NULL;
}

static int verify_context_artifacts(const char *path,
                                    const context_row_t *contexts,
                                    size_t context_count,
                                    char manifest_sha256[72],
                                    size_t *out_verified_files)
{
    static const char schema[] =
        "schema\tpe-strategy-context-artifacts/v1";
    static const char columns[] =
        "decision_context_hash\trole\tartifact_path";
    const uint16_t complete_mask =
        (uint16_t)((1u << PE_REPORT_CONTEXT_ARTIFACT_ROLE_COUNT) - 1u);
    uint16_t *seen = NULL;
    FILE *file = NULL;
    char line[PE_REPORT_MAX_ARTIFACT_PATH_BYTES + 256u];
    size_t verified_files = 0u;
    int header_state = 0;
    int status = -1;
    if (!path || !contexts || context_count == 0u || !manifest_sha256 ||
        !out_verified_files ||
        context_count > SIZE_MAX / PE_REPORT_CONTEXT_ARTIFACT_ROLE_COUNT ||
        pe_sha256_file(path, manifest_sha256) != 0)
        return -1;
    seen = (uint16_t *)calloc(context_count, sizeof(*seen));
    file = fopen(path, "rb");
    if (!seen || !file) goto done;
    while (fgets(line, sizeof(line), file))
    {
        char *first, *second;
        size_t context_index = 0u;
        size_t role_index = PE_REPORT_CONTEXT_ARTIFACT_ROLE_COUNT;
        const char *expected_hash;
        char computed_hash[72];
        if (!strchr(line, '\n') && !feof(file)) goto done;
        trim(line, sizeof(line));
        if (!line[0] || line[0] == '#') continue;
        if (header_state == 0)
        {
            if (strcmp(line, schema) != 0) goto done;
            header_state = 1;
            continue;
        }
        if (header_state == 1)
        {
            if (strcmp(line, columns) != 0) goto done;
            header_state = 2;
            continue;
        }
        if (++verified_files > PE_REPORT_MAX_CONTEXT_ARTIFACT_ROWS)
            goto done;
        first = strchr(line, '\t');
        if (!first) goto done;
        *first++ = '\0';
        second = strchr(first, '\t');
        if (!second) goto done;
        *second++ = '\0';
        if (strchr(second, '\t') || !valid_source_hash(line) ||
            !first[0] || !second[0] ||
            bounded_text_length(second, PE_REPORT_MAX_ARTIFACT_PATH_BYTES) >=
                PE_REPORT_MAX_ARTIFACT_PATH_BYTES ||
            find_context_index(contexts, context_count, line,
                               &context_index) != 0)
            goto done;
        expected_hash = context_artifact_hash(&contexts[context_index].value,
                                              first);
        if (!expected_hash) goto done;
        if (strcmp(first, "canonical_game") == 0) role_index = 0u;
        else if (strcmp(first, "game_tree") == 0) role_index = 1u;
        else if (strcmp(first, "frozen_policy") == 0) role_index = 2u;
        else if (strcmp(first, "ordered_history") == 0) role_index = 3u;
        else if (strcmp(first, "seat_state") == 0) role_index = 4u;
        else if (strcmp(first, "pot_commitments_stacks") == 0) role_index = 5u;
        else if (strcmp(first, "rules") == 0) role_index = 6u;
        else if (strcmp(first, "payoff") == 0) role_index = 7u;
        else if (strcmp(first, "rake") == 0) role_index = 8u;
        else if (strcmp(first, "antes") == 0) role_index = 9u;
        else if (strcmp(first, "legal_actions") == 0) role_index = 10u;
        else if (strcmp(first, "range_provenance") == 0) role_index = 11u;
        else if (strcmp(first, "chance_provenance") == 0) role_index = 12u;
        if (role_index >= PE_REPORT_CONTEXT_ARTIFACT_ROLE_COUNT ||
            (seen[context_index] & (uint16_t)(1u << role_index)) != 0u ||
            pe_sha256_file(second, computed_hash) != 0 ||
            !source_hash_matches(expected_hash, computed_hash))
            goto done;
        seen[context_index] |= (uint16_t)(1u << role_index);
    }
    if (ferror(file) || header_state != 2 ||
        verified_files != context_count * PE_REPORT_CONTEXT_ARTIFACT_ROLE_COUNT)
        goto done;
    for (size_t i = 0u; i < context_count; ++i)
        if (seen[i] != complete_mask) goto done;
    *out_verified_files = verified_files;
    status = 0;
done:
    if (file) fclose(file);
    free(seen);
    return status;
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
static int canonicalize_action_spec(const char *spec, size_t spec_size,
                                    int action_count,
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

    if (!spec || spec_size == 0u ||
        spec_size >= PE_REPORT_ACTION_SPEC_BYTES || action_count <= 0 ||
        action_count > PE_REPORT_MAX_ACTIONS)
        return -1;
    if (spec[0] == '|' || spec[spec_size - 1u] == '|')
        return -1;
    for (size_t i = 1u; i < spec_size; ++i)
        if (spec[i] == '|' && spec[i - 1u] == '|')
            return -1;
    if (copy_text(copy, sizeof(copy), spec, spec_size + 1u) != 0)
        return -1;
    token = strtok_r(copy, "|", &save);
    while (token)
    {
        size_t token_size = bounded_text_length(token,
                                                 PE_REPORT_ACTION_NAME_BYTES);
        if (count >= (size_t)action_count ||
            token_size >= PE_REPORT_ACTION_NAME_BYTES ||
            copy_text(names[count], PE_REPORT_ACTION_NAME_BYTES, token,
                      token_size + 1u) != 0)
            return -1;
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
        size_t length = bounded_text_length(
            vocabulary.descriptors[i], PE_STRATEGY_ACTION_DESCRIPTOR_BYTES);
        if (length >= PE_STRATEGY_ACTION_DESCRIPTOR_BYTES)
            return -1;
        if (i != 0)
        {
            if (written + 1u >= PE_REPORT_ACTION_SPEC_BYTES)
                return -1;
            canonical[written++] = '|';
        }
        if (length >= PE_REPORT_ACTION_SPEC_BYTES - written)
            return -1;
        for (size_t j = 0u; j < length; ++j)
            canonical[written + j] = vocabulary.descriptors[i][j];
        written += length;
        canonical[written] = '\0';
    }
    for (size_t i = 0u; i < count; ++i)
        out_index[i] = (int)vocabulary.source_to_canonical[i];
    return 0;
}

static int ev_evidence_matches_context(
    const pe_trainer_ev_evidence_row_t *evidence,
    const pe_strategy_context_v1_t *context,
    char action_names[PE_REPORT_MAX_ACTIONS]
                     [PE_REPORT_ACTION_NAME_BYTES],
    int action_count)
{
    const char *evidence_descriptors[PE_REPORT_MAX_ACTIONS];
    const char *context_descriptors[PE_REPORT_MAX_ACTIONS];
    pe_strategy_action_vocabulary_t evidence_vocabulary;
    pe_strategy_action_vocabulary_t context_vocabulary;
    if (!evidence || !context || action_count <= 0 ||
        evidence->action_count != (uint32_t)action_count ||
        strcmp(evidence->decision_context_hash,
               context->decision_context_hash) != 0 ||
        strcmp(evidence->frozen_policy_hash,
               context->frozen_policy_hash) != 0 ||
        strcmp(evidence->legal_actions_hash,
               context->legal_actions_hash) != 0)
        return 0;
    for (int action = 0; action < action_count; ++action)
    {
        evidence_descriptors[action] = evidence->action_descriptors[action];
        context_descriptors[action] = action_names[action];
    }
    if (pe_strategy_action_vocabulary_canonicalize(
            evidence_descriptors, (size_t)action_count,
            &evidence_vocabulary) != PE_STRATEGY_ACTION_OK ||
        pe_strategy_action_vocabulary_canonicalize(
            context_descriptors, (size_t)action_count,
            &context_vocabulary) != PE_STRATEGY_ACTION_OK)
        return 0;
    /* EV vectors follow source action order. Compare canonical descriptors at
     * each source index; set equality alone could attach an EV to the wrong
     * action, while raw spelling equality rejects equivalent descriptors. */
    for (int action = 0; action < action_count; ++action)
        if (strcmp(
                evidence_vocabulary.descriptors[
                    evidence_vocabulary.source_to_canonical[action]],
                context_vocabulary.descriptors[
                    context_vocabulary.source_to_canonical[action]]) != 0)
            return 0;
    return 1;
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

static metadata_row_t *find_mutable_metadata(metadata_row_t *rows,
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

typedef struct
{
    uint64_t key;
    double reach;
    uint16_t action_count;
    uint8_t actor;
    uint64_t hand_mask;
    int has_hand_mask;
    int actor_set;
    int seen;
} exact_reach_slot_t;

typedef struct
{
    exact_reach_slot_t *slots;
    size_t count;
} exact_reach_join_t;

static int compare_exact_reach_slots(const void *left, const void *right)
{
    const exact_reach_slot_t *a = (const exact_reach_slot_t *)left;
    const exact_reach_slot_t *b = (const exact_reach_slot_t *)right;
    return a->key < b->key ? -1 : (a->key > b->key ? 1 : 0);
}

static exact_reach_slot_t *find_exact_reach_slot(exact_reach_join_t *join,
                                                  uint64_t key)
{
    size_t lo = 0u, hi;
    if (!join || !join->slots)
        return NULL;
    hi = join->count;
    while (lo < hi)
    {
        size_t mid = lo + (hi - lo) / 2u;
        if (join->slots[mid].key < key)
            lo = mid + 1u;
        else
            hi = mid;
    }
    return lo < join->count && join->slots[lo].key == key
        ? &join->slots[lo] : NULL;
}

static int observe_exact_reach(uint64_t key, uint8_t actor,
                               uint16_t action_count, double reach,
                               void *user)
{
    exact_reach_join_t *join = (exact_reach_join_t *)user;
    exact_reach_slot_t *slot = find_exact_reach_slot(join, key);
    if (!slot || slot->seen || (slot->actor_set && slot->actor != actor) ||
        slot->action_count != action_count || !isfinite(reach) || reach < 0.0)
        return -1;
    slot->actor = actor;
    slot->actor_set = 1;
    slot->reach = reach;
    slot->seen = 1;
    return 0;
}

static int observe_exact_reach_state(
    const void *state, uint64_t key, uint8_t actor, uint16_t action_count,
    const double *action_probabilities, double reach, void *user)
{
    exact_reach_join_t *join = (exact_reach_join_t *)user;
    exact_reach_slot_t *slot = find_exact_reach_slot(join, key);
    uint64_t hand_mask = 0u;
    (void)action_probabilities;
    if (!slot || slot->action_count != action_count ||
        (slot->actor_set && slot->actor != actor) ||
        !isfinite(reach) || reach < 0.0 ||
        pe_external_game_manifest_node_hand_mask(state, &hand_mask) != 0 ||
        (slot->has_hand_mask && slot->hand_mask != hand_mask))
        return -1;
    slot->actor = actor;
    slot->actor_set = 1;
    slot->hand_mask = hand_mask;
    slot->has_hand_mask = 1;
    slot->reach += reach;
    slot->seen = 1;
    return isfinite(slot->reach) ? 0 : -1;
}

typedef struct
{
    const pe_external_game_manifest_t *manifest;
    const metadata_row_t *metadata;
    size_t metadata_count;
    const context_row_t *contexts;
    size_t context_count;
} exact_reach_validator_t;

static int validate_exact_reach_context(const void *state, uint64_t key,
                                        uint16_t action_count, void *user)
{
    const exact_reach_validator_t *validator =
        (const exact_reach_validator_t *)user;
    const char *context_id = pe_external_game_manifest_node_context_id(state);
    const char *context_hash = pe_external_game_manifest_node_context_hash(state);
    const metadata_row_t *meta;
    const pe_strategy_context_v1_t *context;
    char source_actions[PE_REPORT_MAX_ACTIONS][PE_REPORT_ACTION_NAME_BYTES];
    char canonical[PE_REPORT_ACTION_SPEC_BYTES];
    int action_map[PE_REPORT_MAX_ACTIONS];

    if (!validator || !context_id || !context_hash || !validator->manifest ||
        action_count == 0u || action_count > PE_EXTERNAL_MAX_ACTIONS)
        return -1;
    meta = find_metadata(validator->metadata, validator->metadata_count, key);
    if (!meta || !meta->context_id[0] || strcmp(meta->context_id, context_id) != 0 ||
        !meta->action_spec ||
        canonicalize_action_spec(meta->action_spec, meta->action_spec_size,
                                 action_count, source_actions, action_map,
                                 canonical) != 0)
        return -1;
    context = find_context(validator->contexts, validator->context_count,
                           context_id);
    if (!context || !pe_strategy_context_v1_is_complete(context) ||
        strcmp(context->decision_context_hash, context_hash) != 0 ||
        context->acting_seat != pe_external_game_manifest_node_actor(state) ||
        context->legal_action_count != action_count ||
        strcmp(meta->tree_hash, context->game_tree_hash) != 0 ||
        strcmp(meta->policy_hash, context->frozen_policy_hash) != 0 ||
        !source_hash_matches(validator->manifest->source_sha256,
                             context->frozen_policy_hash) ||
        !source_hash_matches(validator->manifest->tree_sha256,
                             context->game_tree_hash) ||
        !source_hash_matches(validator->manifest->range_provenance_sha256,
                             context->range_provenance_hash) ||
        !source_hash_matches(validator->manifest->chance_provenance_sha256,
                             context->chance_provenance_hash))
        return -1;
    for (uint16_t action = 0u; action < action_count; ++action)
    {
        const char *manifest_action =
            pe_external_game_manifest_node_action(state, action);
        if (!manifest_action || strcmp(source_actions[action], manifest_action) != 0)
            return -1;
    }
    return 0;
}

static int initialize_exact_reach_slots(pe_sol_mmap_t *view,
                                        exact_reach_join_t *join,
                                        size_t max_nodes)
{
    size_t infosets = pe_sol_mmap_infoset_count(view);
    if (infosets == 0u || infosets > max_nodes)
        return -1;
    join->slots = (exact_reach_slot_t *)calloc(infosets,
                                               sizeof(*join->slots));
    if (!join->slots)
        return -1;
    join->count = infosets;
    for (size_t i = 0u; i < infosets; ++i)
    {
        double probabilities[PE_REPORT_MAX_ACTIONS];
        int action_count = 0;
        int strategy_present = 0;
        if (pe_sol_mmap_get_strategy_with_presence(
                view, i, &join->slots[i].key, PE_REPORT_MAX_ACTIONS,
                probabilities, &action_count, &strategy_present) != 0 ||
            action_count <= 0 || action_count > PE_EXTERNAL_MAX_ACTIONS)
            return -1;
        join->slots[i].action_count = (uint16_t)action_count;
        (void)strategy_present;
    }
    qsort(join->slots, join->count, sizeof(*join->slots),
          compare_exact_reach_slots);
    for (size_t i = 1u; i < join->count; ++i)
        if (join->slots[i - 1u].key == join->slots[i].key)
            return -1;
    return 0;
}

static int apply_exact_reach_manifest(
    const char *path, size_t max_bytes, size_t max_nodes,
    size_t max_index_bytes, uint64_t max_time_ms,
    const char *source_sha256, pe_sol_mmap_t *view,
    metadata_row_t *metadata, size_t metadata_count,
    const context_row_t *contexts, size_t context_count,
    char out_manifest_sha256[72], pe_external_reach_result_t *out_result,
    pe_strategy_hand_mapping_v1_t *out_hand_mapping,
    uint32_t *out_hand_card_count)
{
    pe_external_game_manifest_t manifest = {0};
    pe_sol_strategy_external_game_t policy_game = {0};
    exact_reach_validator_t validator;
    exact_reach_join_t join = {0};
    pe_external_br_config_t config;
    int reach_status = -1;
    int status = -1;

    if (!path || !source_sha256 || !view || !metadata || !contexts ||
        !out_manifest_sha256 || !out_result || !out_hand_mapping ||
        !out_hand_card_count || max_nodes == 0u ||
        max_index_bytes == 0u)
        goto done;
    *out_hand_mapping = PE_STRATEGY_HAND_MAPPING_ABSTRACTION_KEY;
    *out_hand_card_count = 0u;
    if (pe_external_game_manifest_load(path, max_bytes, max_nodes,
                                       &manifest) != 0)
    {
        fprintf(stderr, "Invalid or over-budget external game manifest\n");
        goto done;
    }
    if (!source_hash_matches(manifest.source_sha256, source_sha256) ||
        pe_sha256_file(path, out_manifest_sha256) != 0)
    {
        fprintf(stderr, "Reach manifest source identity does not match the solution\n");
        goto done;
    }
    if (initialize_exact_reach_slots(view, &join, max_nodes) != 0)
        goto done;

    validator.manifest = &manifest;
    validator.metadata = metadata;
    validator.metadata_count = metadata_count;
    validator.contexts = contexts;
    validator.context_count = context_count;
    if (pe_sol_strategy_external_game_init_strict(
            &policy_game, &manifest.game, view, max_index_bytes,
            validate_exact_reach_context, &validator) != PE_SOL_STRATEGY_OK)
    {
        fprintf(stderr, "Unable to bind the frozen solution to the reach game\n");
        goto done;
    }

    config = pe_external_br_config_default();
    config.mode = PE_BR_EXACT;
    config.max_br_nodes = max_nodes;
    config.max_br_time_ms = max_time_ms;
    if (manifest.version >= 2u)
        reach_status = pe_external_realization_reach_weighted_exact(
            &policy_game.game, &config,
            pe_external_game_manifest_chance_probability, &manifest,
            observe_exact_reach_state, &join, out_result);
    else
        reach_status = pe_external_realization_reach_by_infoset_weighted_exact(
            &policy_game.game, &config,
            pe_external_game_manifest_chance_probability, &manifest,
            observe_exact_reach, &join, out_result);
    if (reach_status != PE_BR_OK)
    {
        fprintf(stderr, "Exact reach traversal failed with status %d\n", reach_status);
        goto done;
    }
    for (size_t i = 0u; i < join.count; ++i)
    {
        metadata_row_t *meta;
        if (!join.slots[i].seen ||
            (manifest.version >= 2u && !join.slots[i].has_hand_mask) ||
            !(meta = find_mutable_metadata(
                metadata, metadata_count, join.slots[i].key)))
            goto done;
        meta->weight = join.slots[i].reach;
        if (manifest.version >= 2u)
        {
            meta->hand_mask = join.slots[i].hand_mask;
            meta->has_hand_mask = 1;
        }
    }
    if (manifest.version >= 2u)
    {
        *out_hand_mapping = PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK;
        *out_hand_card_count = manifest.hand_card_count;
    }
    status = 0;
done:
    pe_sol_strategy_external_game_close(&policy_game);
    free(join.slots);
    pe_external_game_manifest_close(&manifest);
    return status;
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
    if (!text)
    {
        fputs("null", out);
        return;
    }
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
    fputs("{\"schema\":\"pe-strategy-context/v1\",\"decision_context_hash\":", out);
    json_string(out, context->decision_context_hash);
    fputs(",\"game_id\":", out); write_u32_json(out, context->game_id);
    fputs(",\"variant_id\":", out); write_u32_json(out, context->variant_id);
    fputs(",\"deck_card_count\":", out); write_u32_json(out, context->deck_card_count);
    fputs(",\"street_id\":", out); write_u32_json(out, context->street_id);
    fputs(",\"acting_seat\":", out); write_u32_json(out, context->acting_seat);
    fputs(",\"seat_count\":", out); write_u32_json(out, context->seat_count);
    fputs(",\"board_card_count\":", out); write_u32_json(out, context->board_card_count);
    fputs(",\"board_mask\":\"0x", out);
    write_hex64_json(out, context->board_mask);
    fputs("\",\"legal_action_count\":", out);
    write_u32_json(out, context->legal_action_count);
    fputs(",\"hashes\":{", out);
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

static int native_analysis_read_batch(void *user_data, uint64_t offset,
                                      pe_strategy_analysis_row_v1_t *rows,
                                      size_t capacity, size_t *out_count)
{
    native_analysis_adapter_t *adapter =
        (native_analysis_adapter_t *)user_data;
    size_t count = 0u;
    if (!adapter || !rows || !out_count || offset != adapter->emitted ||
        capacity > PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS)
        return -1;
    while (count < capacity &&
           adapter->scan_index < pe_sol_mmap_infoset_count(adapter->view))
    {
        uint64_t key = 0u;
        double source_probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
        int source_to_canonical[PE_REPORT_MAX_ACTIONS];
        char action_names[PE_REPORT_MAX_ACTIONS][PE_REPORT_ACTION_NAME_BYTES];
        char canonical_spec[PE_REPORT_ACTION_SPEC_BYTES];
        int action_count = 0;
        int strategy_present = 0;
        const metadata_row_t *meta;
        const pe_strategy_context_v1_t *context;

        if (pe_sol_mmap_get_strategy_with_presence(
                adapter->view, (size_t)adapter->scan_index, &key,
                PE_REPORT_MAX_ACTIONS, source_probabilities, &action_count,
                &strategy_present) != 0)
            return -1;
        ++adapter->scan_index;
        meta = find_metadata(adapter->metadata, adapter->metadata_count, key);
        if (!meta || !meta->context_id[0])
            return -1;
        context = find_context(adapter->contexts, adapter->context_count,
                               meta->context_id);
        if (!context ||
            strcmp(meta->tree_hash, context->game_tree_hash) != 0 ||
            strcmp(meta->policy_hash, context->frozen_policy_hash) != 0)
            return -1;
        if (strcmp(context->decision_context_hash,
                   adapter->context->decision_context_hash) != 0)
            continue;
        if (!strategy_present || !meta->action_spec ||
            canonicalize_action_spec(meta->action_spec,
                                     meta->action_spec_size, action_count,
                                     action_names, source_to_canonical,
                                     canonical_spec) != 0 ||
            (uint32_t)action_count != adapter->actions->count)
            return -1;
        for (int action = 0; action < action_count; ++action)
        {
            int canonical = source_to_canonical[action];
            adapter->probabilities[count][canonical] =
                source_probabilities[action];
        }
        {
            char *save = NULL;
            char *token;
            size_t canonical_index = 0u;
            token = strtok_r(canonical_spec, "|", &save);
            while (token)
            {
                if (canonical_index >= adapter->actions->count ||
                    strcmp(token,
                           adapter->actions->descriptors[canonical_index]) != 0)
                    return -1;
                ++canonical_index;
                token = strtok_r(NULL, "|", &save);
            }
            if (canonical_index != adapter->actions->count)
                return -1;
        }
        memset(&rows[count], 0, sizeof(rows[count]));
        rows[count].ordinal = offset + count;
        if (adapter->hand_mapping == PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK)
        {
            if (!meta->has_hand_mask)
                return -1;
            rows[count].hand_id = meta->hand_mask;
        }
        else
            rows[count].hand_id = key;
        rows[count].reach_weight =
            adapter->weight_kind ==
                    PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED
                ? 1.0 : meta->weight;
        rows[count].action_probabilities = adapter->probabilities[count];
        if (adapter->ev_evidence)
        {
            const pe_trainer_ev_evidence_row_t *ev_row =
                pe_trainer_ev_evidence_find(adapter->ev_evidence, key);
            if (ev_row)
            {
                if (!strategy_present ||
                    !ev_evidence_matches_context(ev_row, context,
                                                 action_names, action_count))
                    return -1;
                for (int action = 0; action < action_count; ++action)
                {
                    int canonical = source_to_canonical[action];
                    adapter->conditional_action_evs[count][canonical] =
                        ev_row->action_ev[action];
                    if (ev_row->has_standard_errors)
                        adapter->action_ev_standard_errors[count][canonical] =
                            ev_row->action_ev_standard_error[action];
                }
                rows[count].conditional_action_ev =
                    adapter->conditional_action_evs[count];
                if (ev_row->has_standard_errors)
                    rows[count].action_ev_standard_error =
                        adapter->action_ev_standard_errors[count];
            }
        }
        ++count;
        ++adapter->emitted;
    }
    *out_count = count;
    return 0;
}

static void write_analysis_eligibility_json(
    FILE *out, const pe_strategy_analysis_eligibility_v1_t *eligibility)
{
    if (!eligibility)
    {
        fputs("null", out);
        return;
    }
    fprintf(out, "{\"schema\":\"pe-strategy-analysis-eligibility/v1\","
                 "\"display\":%s,\"weighted_aggregation\":%s,"
                 "\"economic_grading\":%s,\"full_tree_navigation\":%s,"
                 "\"refusal_reasons\":[",
            (eligibility->capabilities & PE_STRATEGY_CAPABILITY_DISPLAY)
                ? "true" : "false",
            (eligibility->capabilities &
             PE_STRATEGY_CAPABILITY_WEIGHTED_AGGREGATION)
                ? "true" : "false",
            (eligibility->capabilities &
             PE_STRATEGY_CAPABILITY_ECONOMIC_GRADING)
                ? "true" : "false",
            (eligibility->capabilities &
             PE_STRATEGY_CAPABILITY_FULL_TREE_NAVIGATION)
                ? "true" : "false");
    {
        int first = 1;
        for (uint32_t bit = 1u; bit != 0u; bit <<= 1u)
        {
            const char *name = pe_strategy_analysis_refusal_reason_name_v1(bit);
            if (!name || !(eligibility->refusal_reasons & bit))
                continue;
            if (!first) fputc(',', out);
            first = 0;
            json_string(out, name);
        }
    }
    fputs("]}", out);
}

static int write_analysis_batch(
    void *user_data, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions,
    pe_strategy_hand_mapping_v1_t hand_mapping,
    pe_strategy_weight_kind_v1_t weight_kind,
    pe_strategy_ev_kind_v1_t ev_kind,
    const pe_strategy_analysis_row_v1_t *rows, size_t row_count)
{
    analysis_writer_t *writer = (analysis_writer_t *)user_data;
    FILE *out = writer ? writer->out : NULL;
    if (!out || !context || !actions || !rows ||
        (hand_mapping != PE_STRATEGY_HAND_MAPPING_ABSTRACTION_KEY &&
         hand_mapping != PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK) ||
        hand_mapping != writer->hand_mapping ||
        weight_kind != writer->weight_kind ||
        (ev_kind != PE_STRATEGY_EV_UNKNOWN &&
         (ev_kind != PE_STRATEGY_EV_CONDITIONAL_ACTION ||
          !writer->ev_evidence)))
        return -1;
    for (size_t row_index = 0u; row_index < row_count; ++row_index)
    {
        const pe_strategy_analysis_row_v1_t *row = &rows[row_index];
        fputs("{\"schema\":\"pe-strategy-analysis-row/v1\",\"decision_context\":",
              out);
        write_context_json(out, context);
        fputs(",\"context_identity_status\":", out);
        json_string(out, writer->context_artifact_manifest_sha256
                             ? "component_artifacts_verified"
                             : "complete_references_unverified");
        if (writer->context_artifact_manifest_sha256)
        {
            fputs(",\"context_artifact_manifest_sha256\":", out);
            json_string(out, writer->context_artifact_manifest_sha256);
        }
        fputs(",\"source_sha256\":", out);
        json_string(out, writer->source_sha256);
        fputs(",\"hand_mapping_sha256\":", out);
        json_string(out,
                    hand_mapping == PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK
                        ? writer->weight_provenance_sha256
                        : writer->source_sha256);
        fputs(",\"weight_provenance_sha256\":", out);
        json_string(out, writer->weight_provenance_sha256);
        fputs(",\"ordinal\":", out);
        write_u64_decimal(out, row->ordinal);
        fputs(",\"hand_mapping\":", out);
        json_string(out, hand_mapping == PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK
                             ? "concrete_mask" : "abstraction_key");
        if (hand_mapping == PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK)
            fprintf(out, ",\"hand_card_count\":%u", writer->hand_card_count);
        fputs(",\"hand_id\":\"0x", out);
        write_hex64_json(out, row->hand_id);
        fputs("\",\"weight_kind\":", out);
        json_string(out, analysis_weight_kind_name(weight_kind));
        fputs(",\"weight_semantics_status\":", out);
        json_string(out, writer->exact_reach_verified
                         ? "exact_traversal_for_supplied_game_and_context_artifacts_verified"
                         : weight_kind ==
                             PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED
                         ? "synthetic_unverified_fallback"
                         : "caller_declared_unverified");
        if (writer->source_row_encoding)
        {
            fputs(",\"source_row_encoding\":", out);
            json_string(out, writer->source_row_encoding);
        }
        if (writer->decoder_version != 0u)
            fprintf(out, ",\"decoder_version\":%u", writer->decoder_version);
        fprintf(out, ",\"reach_weight\":%.17g,"
                     "\"conditional_action_ev_available\":%s,"
                     "\"conditional_action_ev_status\":\"%s\",",
                row->reach_weight,
                row->conditional_action_ev ? "true" : "false",
                row->conditional_action_ev
                    ? writer->ev_evidence->schema_version >= 2u
                        ? "bound_to_source_context_and_actions"
                        : "bound_to_solution_context_and_actions"
                    : "not_provided_for_row");
        if (row->conditional_action_ev)
        {
            fputs("\"conditional_action_ev_provenance_sha256\":", out);
            json_string(out, writer->ev_evidence->ev_provenance_hash);
            fputs(",\"conditional_action_ev_units\":", out);
            json_string(out, writer->ev_evidence->units);
            fprintf(out, ",\"ev_source_digest_verified\":%s,"
                         "\"action_probabilities\":[",
                    writer->ev_evidence->ev_source_digest_verified
                        ? "true" : "false");
        }
        else
            fputs("\"action_probabilities\":[", out);
        for (size_t action = 0u; action < actions->count; ++action)
        {
            if (action) fputc(',', out);
            fputs("{\"action\":", out);
            json_string(out, actions->descriptors[action]);
            fprintf(out, ",\"probability\":%.17g",
                    row->action_probabilities[action]);
            if (row->conditional_action_ev)
            {
                fprintf(out, ",\"conditional_action_ev\":%.17g",
                        row->conditional_action_ev[action]);
                if (row->action_ev_standard_error)
                    fprintf(out, ",\"standard_error\":%.17g",
                            row->action_ev_standard_error[action]);
            }
            fputc('}', out);
        }
        fputs("],\"eligibility\":", out);
        write_analysis_eligibility_json(out, &writer->eligibility);
        fputs("}\n", out);
    }
    return ferror(out) ? -1 : 0;
}

static int export_native_analysis_rows(
    const char *path, const char *context_hash, const char *source_sha256,
    const char *weight_provenance_sha256,
    pe_strategy_weight_kind_v1_t weight_kind,
    const char *context_artifact_manifest_sha256,
    int exact_reach_verified,
    pe_strategy_hand_mapping_v1_t hand_mapping,
    uint32_t hand_card_count,
    pe_sol_mmap_t *view, const metadata_row_t *metadata, size_t metadata_count,
    const context_row_t *contexts, size_t context_count,
    const pe_trainer_ev_evidence_t *ev_evidence,
    pe_strategy_analysis_summary_v1_t *out_summary,
    pe_strategy_action_vocabulary_t *out_actions,
    const pe_strategy_context_v1_t **out_context,
    pe_strategy_analysis_eligibility_v1_t *out_eligibility,
    const char *retained_baseline_action,
    const char *retained_candidate_action,
    double retained_denominator_tolerance,
    pe_strategy_retained_value_v1_t *out_retained_value)
{
    native_analysis_adapter_t *adapter = NULL;
    pe_strategy_analysis_source_v1_t source;
    pe_strategy_analysis_coverage_v1_t coverage;
    pe_strategy_retained_value_stream_options_v1_t retained_options;
    retained_action_policy_pair_t retained_policies;
    pe_strategy_action_vocabulary_t actions;
    analysis_writer_t writer;
    const pe_strategy_context_v1_t *context;
    size_t selected_rows = 0u;
    size_t selected_metadata_rows = 0u;
    FILE *out = NULL;
    int status = 1;
    memset(&source, 0, sizeof(source));
    memset(&actions, 0, sizeof(actions));
    memset(&retained_options, 0, sizeof(retained_options));
    memset(&retained_policies, 0, sizeof(retained_policies));
    context = find_context(contexts, context_count, context_hash);
    if (!out_summary || !out_actions || !out_context || !out_eligibility ||
        !context ||
        !pe_strategy_context_v1_is_complete(context) ||
        !valid_source_hash(source_sha256) ||
        !valid_source_hash(weight_provenance_sha256) ||
        !analysis_weight_kind_name(weight_kind) ||
        (hand_mapping != PE_STRATEGY_HAND_MAPPING_ABSTRACTION_KEY &&
         hand_mapping != PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK) ||
        (hand_mapping == PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK &&
         (hand_card_count < 2u || hand_card_count > 6u)) ||
        (hand_mapping == PE_STRATEGY_HAND_MAPPING_ABSTRACTION_KEY &&
         hand_card_count != 0u) ||
        ((retained_baseline_action || retained_candidate_action) &&
         (!retained_baseline_action || !retained_candidate_action ||
          !out_retained_value || !ev_evidence ||
          weight_kind == PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED ||
          !isfinite(retained_denominator_tolerance) ||
          retained_denominator_tolerance < 0.0)))
        return 1;
    for (size_t index = 0u; index < metadata_count; ++index)
        if (strcmp(metadata[index].context_id, context_hash) == 0)
            ++selected_metadata_rows;

    /* Preflight all rows before creating the output file. */
    for (size_t index = 0u; index < pe_sol_mmap_infoset_count(view); ++index)
    {
        uint64_t key = 0u;
        double probabilities[PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
        int action_count = 0;
        int strategy_present = 0;
        int action_map[PE_REPORT_MAX_ACTIONS];
        char action_names[PE_REPORT_MAX_ACTIONS][PE_REPORT_ACTION_NAME_BYTES];
        char canonical_spec[PE_REPORT_ACTION_SPEC_BYTES];
        const metadata_row_t *meta;
        const pe_strategy_context_v1_t *row_context;
        if (pe_sol_mmap_get_strategy_with_presence(
                view, index, &key, PE_REPORT_MAX_ACTIONS, probabilities,
                &action_count, &strategy_present) != 0)
            return 1;
        meta = find_metadata(metadata, metadata_count, key);
        if (!meta || !meta->context_id[0])
            return 1;
        row_context = find_context(contexts, context_count, meta->context_id);
        if (!row_context ||
            strcmp(meta->tree_hash, row_context->game_tree_hash) != 0 ||
            strcmp(meta->policy_hash, row_context->frozen_policy_hash) != 0)
            return 1;
        if (strcmp(row_context->decision_context_hash, context_hash) != 0)
            continue;
        if (!strategy_present || !meta->action_spec ||
            canonicalize_action_spec(meta->action_spec,
                                     meta->action_spec_size, action_count,
                                     action_names, action_map,
                                     canonical_spec) != 0)
            return 1;
        if (selected_rows == 0u)
        {
            char *save = NULL;
            char *token = strtok_r(canonical_spec, "|", &save);
            while (token && actions.count < PE_STRATEGY_ANALYSIS_MAX_ACTIONS)
            {
                snprintf(actions.descriptors[actions.count],
                         PE_STRATEGY_ACTION_DESCRIPTOR_BYTES, "%s", token);
                ++actions.count;
                token = strtok_r(NULL, "|", &save);
            }
            if (token || actions.count != (uint32_t)action_count)
                return 1;
        }
        else
        {
            char *save = NULL;
            char *token = strtok_r(canonical_spec, "|", &save);
            size_t action = 0u;
            while (token)
            {
                if (action >= actions.count ||
                    strcmp(token, actions.descriptors[action]) != 0)
                    return 1;
                ++action;
                token = strtok_r(NULL, "|", &save);
            }
            if (action != actions.count)
                return 1;
        }
        ++selected_rows;
    }
    if (selected_rows == 0u || selected_rows != selected_metadata_rows ||
        selected_rows > PE_STRATEGY_ANALYSIS_MAX_ROWS)
        return 1;

    /* Re-canonicalize into separate storage before passing the vocabulary to
     * the domain stream API. Its output argument is cleared before use, so it
     * must never alias the descriptors used as its input. */
    {
        const char *descriptors[PE_REPORT_MAX_ACTIONS];
        pe_strategy_action_vocabulary_t canonical_actions;
        for (size_t action = 0u; action < actions.count; ++action)
            descriptors[action] = actions.descriptors[action];
        if (pe_strategy_action_vocabulary_canonicalize(
                descriptors, actions.count, &canonical_actions) !=
            PE_STRATEGY_ACTION_OK)
            return 1;
        for (size_t action = 0u; action < actions.count; ++action)
            if (canonical_actions.source_to_canonical[action] != action)
                return 1;
        actions = canonical_actions;
    }

    adapter = (native_analysis_adapter_t *)calloc(1u, sizeof(*adapter));
    if (!adapter)
        return 1;
    adapter->view = view;
    adapter->metadata = metadata;
    adapter->metadata_count = metadata_count;
    adapter->contexts = contexts;
    adapter->context_count = context_count;
    adapter->context = context;
    adapter->actions = &actions;
    adapter->weight_kind = weight_kind;
    adapter->ev_evidence = ev_evidence;
    adapter->hand_mapping = hand_mapping;
    source.version = PE_STRATEGY_ANALYSIS_VERSION_1;
    source.context = context;
    source.actions = &actions;
    source.hand_mapping = hand_mapping;
    source.hand_card_count = hand_card_count;
    snprintf(source.hand_mapping_hash, sizeof(source.hand_mapping_hash),
             "%s", hand_mapping == PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK
                        ? weight_provenance_sha256 : source_sha256);
    source.weight_kind = weight_kind;
    snprintf(source.weight_provenance_hash,
             sizeof(source.weight_provenance_hash), "%s",
             weight_provenance_sha256);
    source.ev_kind = ev_evidence ? PE_STRATEGY_EV_CONDITIONAL_ACTION
                                 : PE_STRATEGY_EV_UNKNOWN;
    if (ev_evidence)
    {
        snprintf(source.ev_provenance_hash,
                 sizeof(source.ev_provenance_hash), "%s",
                 ev_evidence->ev_provenance_hash);
        snprintf(source.uncertainty_provenance_hash,
                 sizeof(source.uncertainty_provenance_hash), "%s",
                 ev_evidence->ev_provenance_hash);
    }
    source.row_count = selected_rows;
    source.batch_rows = PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS;
    source.read_batch = native_analysis_read_batch;
    source.user_data = adapter;
    if (pe_strategy_analysis_summarize_v1(&source, out_summary) !=
        PE_STRATEGY_ANALYSIS_OK)
    {
        free(adapter);
        return 1;
    }
    {
        pe_strategy_analysis_eligibility_input_v1_t eligibility_input;
        memset(&eligibility_input, 0, sizeof(eligibility_input));
        eligibility_input.version =
            PE_STRATEGY_ANALYSIS_ELIGIBILITY_VERSION_1;
        eligibility_input.context = context;
        eligibility_input.hand_mapping = hand_mapping;
        eligibility_input.weight_kind = weight_kind;
        eligibility_input.ev_kind = ev_evidence
            ? PE_STRATEGY_EV_CONDITIONAL_ACTION : PE_STRATEGY_EV_UNKNOWN;
        eligibility_input.actions_canonical = 1u;
        eligibility_input.context_artifacts_verified =
            context_artifact_manifest_sha256 != NULL;
        eligibility_input.action_mapping_supported = 1u;
        eligibility_input.monker_source = 0u;
        eligibility_input.monker_decoder_version = 0u;
        eligibility_input.ev_units_present = ev_evidence != NULL;
        eligibility_input.ev_provenance_verified =
            ev_evidence && ev_evidence->ev_source_digest_verified;
        eligibility_input.full_tree_transitions_verified = 0u;
        eligibility_input.rows_expected = out_summary->coverage.rows_expected;
        eligibility_input.rows_read = out_summary->coverage.rows_read;
        eligibility_input.rows_positive_reach =
            out_summary->coverage.rows_positive_reach;
        eligibility_input.rows_with_conditional_ev =
            out_summary->coverage.rows_with_conditional_ev;
        eligibility_input.rows_with_ev_uncertainty =
            out_summary->coverage.rows_with_ev_uncertainty;
        if (pe_strategy_analysis_eligibility_v1(
                &eligibility_input, out_eligibility) !=
            PE_STRATEGY_ANALYSIS_OK)
        {
            free(adapter);
            return 1;
        }
    }
    if (retained_baseline_action && retained_candidate_action)
    {
        char baseline_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
        char candidate_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
        char common_support_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
        char support_identity[PE_STRATEGY_CONTEXT_HASH_BYTES * 4u + 160u];
        size_t support_identity_length;
        int has_uncertainty_estimates = 0;
        int formatted;

        if (!retained_actions_are_legal(&actions, retained_baseline_action,
                                        retained_candidate_action) ||
            retained_identity_hash("baseline", context,
                                   retained_baseline_action,
                                   baseline_policy_hash) != 0 ||
            retained_identity_hash("candidate", context,
                                   retained_candidate_action,
                                   candidate_policy_hash) != 0)
        {
            free(adapter);
            return 1;
        }
        for (size_t row = 0u; row < ev_evidence->row_count; ++row)
            if (strcmp(ev_evidence->rows[row].decision_context_hash,
                       context->decision_context_hash) == 0 &&
                ev_evidence->rows[row].has_standard_errors)
                has_uncertainty_estimates = 1;
        formatted = snprintf(
            support_identity, sizeof(support_identity),
            "pe-strategy-retained-support/v1\nsource=%s\ncontext=%s\n"
            "weight=%s\nev=%s\nrows=%" PRIu64 "\n",
            source_sha256, context->decision_context_hash,
            weight_provenance_sha256, ev_evidence->ev_provenance_hash,
            source.row_count);
        if (formatted < 0 || (size_t)formatted >= sizeof(support_identity))
        {
            free(adapter);
            return 1;
        }
        support_identity_length = (size_t)formatted;
        if (pe_sha256_bytes(support_identity, support_identity_length,
                            common_support_hash) != 0)
        {
            free(adapter);
            return 1;
        }

        retained_policies.baseline_action = retained_baseline_action;
        retained_policies.candidate_action = retained_candidate_action;
        retained_options.version = PE_STRATEGY_RULES_VERSION_1;
        retained_options.source = &source;
        retained_options.scope =
            PE_STRATEGY_RETAINED_VALUE_DECISION_CONDITIONAL;
        retained_options.uncertainty = has_uncertainty_estimates
            ? PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_ESTIMATED
            : PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_UNKNOWN;
        snprintf(retained_options.common_support_hash,
                 sizeof(retained_options.common_support_hash), "%s",
                 common_support_hash);
        snprintf(retained_options.baseline_policy_hash,
                 sizeof(retained_options.baseline_policy_hash), "%s",
                 baseline_policy_hash);
        snprintf(retained_options.reference_policy_hash,
                 sizeof(retained_options.reference_policy_hash), "%s",
                 context->frozen_policy_hash);
        snprintf(retained_options.candidate_policy_hash,
                 sizeof(retained_options.candidate_policy_hash), "%s",
                 candidate_policy_hash);
        snprintf(retained_options.weight_measure,
                 sizeof(retained_options.weight_measure), "%s",
                 analysis_weight_kind_name(weight_kind));
        snprintf(retained_options.ev_units,
                 sizeof(retained_options.ev_units), "%s",
                 ev_evidence->units);
        snprintf(retained_options.baseline_name,
                 sizeof(retained_options.baseline_name),
                 "constant_action_baseline");
        snprintf(retained_options.reference_name,
                 sizeof(retained_options.reference_name),
                 "frozen_source_policy");
        retained_options.denominator_tolerance =
            retained_denominator_tolerance;
        retained_options.uncertainty_multiplier =
            ev_evidence->uncertainty_multiplier;
        retained_options.baseline_policy = retained_baseline_policy;
        retained_options.candidate_policy = retained_candidate_policy;
        retained_options.policy_user_data = &retained_policies;
        /* The preceding summary pass consumed this adapter already. */
        adapter->scan_index = 0u;
        adapter->emitted = 0u;
        {
            pe_strategy_rule_status_v1_t retained_status =
                pe_strategy_retained_value_stream_v1(&retained_options,
                                                      out_retained_value);
            if (retained_status != PE_STRATEGY_RULE_OK)
            {
                free(adapter);
                return 1;
            }
        }
    }
    /* Summary and JSONL export use separate bounded passes over the source. */
    adapter->scan_index = 0u;
    adapter->emitted = 0u;
    out = fopen(path, "w");
    if (!out)
    {
        free(adapter);
        return 1;
    }
    writer.out = out;
    writer.source_sha256 = source_sha256;
    writer.weight_provenance_sha256 = weight_provenance_sha256;
    writer.weight_kind = weight_kind;
    writer.context_artifact_manifest_sha256 =
        context_artifact_manifest_sha256;
    writer.ev_evidence = ev_evidence;
    writer.exact_reach_verified = exact_reach_verified;
    writer.hand_mapping = hand_mapping;
    writer.hand_card_count = hand_card_count;
    writer.source_row_encoding = NULL;
    writer.decoder_version = 0u;
    writer.eligibility = *out_eligibility;
    if (pe_strategy_analysis_stream_v1(&source, write_analysis_batch, &writer,
                                       &coverage) == PE_STRATEGY_ANALYSIS_OK &&
        coverage.rows_read == selected_rows && !ferror(out))
        status = 0;
    if (fclose(out) != 0)
        status = 1;
    if (status == 0)
    {
        *out_actions = actions;
        *out_context = context;
    }
    free(adapter);
    if (status != 0)
        (void)remove(path);
    return status;
}

static int monker_source_action_matches(const mpf_tree_node_t *node,
                                       int action_index,
                                       const char *descriptor)
{
    const mpf_tree_action_t *action;
    size_t size;
    if (!node || !descriptor || action_index < 0 ||
        action_index >= node->action_count || !node->actions)
        return 0;
    action = &node->actions[action_index];
    size = strlen(descriptor);
    switch (action->type)
    {
    case MPF_TREE_ACTION_FOLD:
        return strcmp(descriptor, "fold") == 0;
    case MPF_TREE_ACTION_CALL:
        /* Monker's source action is a call/check slot; the complete context
         * sidecar resolves which legal semantic action applies here. */
        return strcmp(descriptor, "call") == 0 ||
               strcmp(descriptor, "check") == 0 ||
               strcmp(descriptor, "all_in_call") == 0;
    case MPF_TREE_ACTION_RAISE:
        /* Ordinary Monker bet sizes do not state raise-to versus raise-by.
         * Only bind an all-in source action, whose sizing semantics are
         * explicit in the tree, to an equally explicit sidecar descriptor. */
        if (action->size_index < 0 ||
            action->size_index >= node->bet_size_count ||
            !node->bet_sizes ||
            fabs(node->bet_sizes[action->size_index] - (-1.0)) >= 1e-9)
            return 0;
        return (strncmp(descriptor, "all_in_raise_to:", 16u) == 0 ||
                strncmp(descriptor, "all_in_raise_by:", 16u) == 0) &&
               (strstr(descriptor, ":reopens") != NULL ||
                strstr(descriptor, ":no_reopen") != NULL) && size > 16u;
    case MPF_TREE_ACTION_CHANCE:
    case MPF_TREE_ACTION_TERMINAL:
    default:
        return 0;
    }
}

static const char *find_strategy_entry(const pe_monker_mkr_t *archive);

static int monker_analysis_read_batch(void *user_data, uint64_t offset,
                                      pe_strategy_analysis_row_v1_t *rows,
                                      size_t capacity, size_t *out_count)
{
    monker_analysis_adapter_t *adapter =
        (monker_analysis_adapter_t *)user_data;
    size_t count = 0u;
    if (!adapter || !rows || !out_count || offset != adapter->emitted ||
        offset > adapter->class_count ||
        capacity > PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS ||
        capacity > (size_t)adapter->class_count - (size_t)offset)
        return -1;
    while (count < capacity)
    {
        uint32_t class_index = (uint32_t)(offset + count);
        int cards[4];
        double source_probabilities[PE_REPORT_MAX_ACTIONS];
        pe_monker_strategy_row_provenance_v1_t provenance;
        const mpf_tree_node_t *node =
            &adapter->tree->nodes[adapter->node_index];
        if (pe_monker_class_representative(adapter->classes, class_index,
                                           cards) != PE_MONKER_OK ||
            pe_monker_strategy_probs_with_provenance_v1(
                adapter->strategy, (int)adapter->node_index, cards,
                source_probabilities, PE_REPORT_MAX_ACTIONS,
                &provenance) != PE_MONKER_OK ||
            provenance.encoding != PE_MONKER_STRATEGY_ROW_BYTE_QUANTIZED ||
            provenance.stored_step_sum == 0u ||
            provenance.action_count != (uint16_t)node->action_count ||
            node->action_count != (int)adapter->actions->count)
            return -1;
        memset(&rows[count], 0, sizeof(rows[count]));
        rows[count].ordinal = offset + count;
        rows[count].hand_id = class_index;
        rows[count].reach_weight = 1.0;
        for (int action = 0; action < node->action_count; ++action)
            adapter->probabilities[count][adapter->action_map[action]] =
                source_probabilities[action];
        rows[count].action_probabilities = adapter->probabilities[count];
        if (adapter->ev_evidence)
        {
            const pe_trainer_ev_evidence_row_t *ev_row =
                pe_trainer_ev_evidence_find(adapter->ev_evidence,
                                            (uint64_t)class_index);
            if (ev_row)
            {
                if (!ev_evidence_matches_context(
                        ev_row, adapter->context,
                        adapter->source_action_names, node->action_count))
                    return -1;
                for (int action = 0; action < node->action_count; ++action)
                {
                    int canonical = adapter->action_map[action];
                    adapter->conditional_action_evs[count][canonical] =
                        ev_row->action_ev[action];
                    if (ev_row->has_standard_errors)
                        adapter->action_ev_standard_errors[count][canonical] =
                            ev_row->action_ev_standard_error[action];
                }
                rows[count].conditional_action_ev =
                    adapter->conditional_action_evs[count];
                if (ev_row->has_standard_errors)
                    rows[count].action_ev_standard_error =
                        adapter->action_ev_standard_errors[count];
                ++adapter->ev_rows_matched;
            }
        }
        ++count;
    }
    *out_count = count;
    adapter->emitted += count;
    return 0;
}

static int export_monker_analysis_rows(
    const char *path, const char *context_hash,
    const char *tree_sha256, const char *mkr_sha256,
    const char *context_artifact_manifest_sha256,
    const char *tree_path, const char *mkr_path, const char *entry_name,
    const metadata_row_t *metadata, size_t metadata_count,
    const context_row_t *contexts, size_t context_count,
    const pe_trainer_ev_evidence_t *ev_evidence,
    pe_strategy_analysis_summary_v1_t *out_summary,
    pe_strategy_action_vocabulary_t *out_actions,
    const pe_strategy_context_v1_t **out_context,
    pe_strategy_analysis_eligibility_v1_t *out_eligibility)
{
    mpf_tree_def_t *tree = NULL;
    pe_monker_mkr_t archive;
    pe_monker_mkr_strategy_t stored;
    pe_monker_mkr_metadata_t mkr_metadata;
    pe_monker_classes_t *classes = NULL;
    pe_monker_strategy_t *strategy = NULL;
    monker_analysis_adapter_t *adapter = NULL;
    pe_strategy_analysis_source_v1_t source;
    pe_strategy_analysis_coverage_v1_t coverage;
    pe_strategy_action_vocabulary_t actions;
    analysis_writer_t writer;
    const pe_strategy_context_v1_t *context;
    const char *selected_entry = entry_name;
    size_t selected_metadata = 0u;
    uint32_t class_count = 0u;
    int selected_node = -1;
    FILE *out = NULL;
    int status = 1;
    int output_created = 0;

    memset(&archive, 0, sizeof(archive));
    memset(&stored, 0, sizeof(stored));
    memset(&mkr_metadata, 0, sizeof(mkr_metadata));
    memset(&source, 0, sizeof(source));
    memset(&actions, 0, sizeof(actions));
    context = find_context(contexts, context_count, context_hash);
    if (!path || !context || !out_eligibility ||
        !pe_strategy_context_v1_is_complete(context) ||
        !valid_source_hash(tree_sha256) || !valid_source_hash(mkr_sha256) ||
        strcmp(context->game_tree_hash, tree_sha256) != 0 ||
        strcmp(context->frozen_policy_hash, mkr_sha256) != 0)
        return 1;

    if (pe_monker_tree_load(tree_path, &tree) != PE_MONKER_OK || !tree ||
        pe_monker_mkr_read(mkr_path, &archive) != PE_MONKER_MKR_OK)
        goto cleanup;
    if (!selected_entry) selected_entry = find_strategy_entry(&archive);
    if (pe_monker_mkr_read_metadata(&archive, &mkr_metadata) !=
            PE_MONKER_MKR_OK ||
        mkr_metadata.version != PE_MONKER_MKR_SUPPORTED_VERSION)
        goto cleanup;
    if (!selected_entry ||
        pe_monker_mkr_read_strategy(&archive, selected_entry, &stored) !=
            PE_MONKER_MKR_OK ||
        pe_monker_classes_create(&classes) != PE_MONKER_OK || !classes ||
        pe_monker_strategy_open(tree, &stored, classes, &strategy) !=
            PE_MONKER_OK || !strategy)
        goto cleanup;
    class_count = pe_monker_strategy_class_count(strategy);
    if (class_count == 0u ||
        class_count > PE_STRATEGY_ANALYSIS_MAX_ROWS)
        goto cleanup;

    for (size_t i = 0u; i < metadata_count; ++i)
    {
        const metadata_row_t *meta = &metadata[i];
        if (strcmp(meta->context_id, context_hash) != 0)
            continue;
        ++selected_metadata;
        if (!meta->action_spec || meta->key >= class_count ||
            strcmp(meta->tree_hash, tree_sha256) != 0 ||
            strcmp(meta->policy_hash, mkr_sha256) != 0)
            goto cleanup;
        if (actions.count == 0u)
        {
            char action_names[PE_REPORT_MAX_ACTIONS]
                             [PE_REPORT_ACTION_NAME_BYTES];
            char canonical_spec[PE_REPORT_ACTION_SPEC_BYTES];
            if (canonicalize_action_spec(
                    meta->action_spec, meta->action_spec_size,
                    (int)context->legal_action_count, action_names,
                    adapter ? adapter->action_map :
                        (int[PE_REPORT_MAX_ACTIONS]){0},
                    canonical_spec) != 0)
                goto cleanup;
            {
                char *save = NULL;
                char *token = strtok_r(canonical_spec, "|", &save);
                while (token && actions.count < PE_STRATEGY_ANALYSIS_MAX_ACTIONS)
                {
                    snprintf(actions.descriptors[actions.count],
                             PE_STRATEGY_ACTION_DESCRIPTOR_BYTES, "%s", token);
                    ++actions.count;
                    token = strtok_r(NULL, "|", &save);
                }
                if (token || actions.count != context->legal_action_count)
                    goto cleanup;
            }
        }
    }
    if (selected_metadata != class_count || actions.count == 0u)
        goto cleanup;
    for (uint32_t class_index = 0u; class_index < class_count; ++class_index)
    {
        const metadata_row_t *meta = find_metadata(metadata, metadata_count,
                                                   (uint64_t)class_index);
        if (!meta || strcmp(meta->context_id, context_hash) != 0)
            goto cleanup;
    }

    adapter = (monker_analysis_adapter_t *)calloc(1u, sizeof(*adapter));
    if (!adapter)
        goto cleanup;
    adapter->tree = tree;
    adapter->strategy = strategy;
    adapter->classes = classes;
    adapter->class_count = class_count;
    adapter->context = context;
    adapter->ev_evidence = ev_evidence;

    /* Select exactly one source node whose action kinds can be reconciled
     * with the frozen sidecar vocabulary. Normal Monker bet sizes remain
     * unsupported until raise-to/raise-by semantics can be proven. */
    {
        const metadata_row_t *first = find_metadata(metadata, metadata_count, 0u);
        char expected_names[PE_REPORT_MAX_ACTIONS]
                           [PE_REPORT_ACTION_NAME_BYTES];
        char expected_spec[PE_REPORT_ACTION_SPEC_BYTES];
        int ignored_map[PE_REPORT_MAX_ACTIONS];
        memset(expected_names, 0, sizeof(expected_names));
        if (!first || canonicalize_action_spec(
                first->action_spec, first->action_spec_size,
                (int)context->legal_action_count, expected_names,
                ignored_map, expected_spec) != 0)
            goto cleanup;
        memcpy(adapter->source_action_names, expected_names,
               sizeof(adapter->source_action_names));
        for (int node_index = 0; node_index < tree->node_count; ++node_index)
        {
            mpf_tree_node_t *node = &tree->nodes[node_index];
            int matches = node->action_count == (int)context->legal_action_count;
            for (int action = 0; matches && action < node->action_count; ++action)
                if (!monker_source_action_matches(node, action,
                                                  expected_names[action]))
                    matches = 0;
            if (matches)
            {
                if (selected_node >= 0)
                    goto cleanup;
                selected_node = node_index;
            }
        }
        if (selected_node < 0)
            goto cleanup;
        for (size_t i = 0u; i < metadata_count; ++i)
        {
            const metadata_row_t *meta = &metadata[i];
            char names[PE_REPORT_MAX_ACTIONS]
                      [PE_REPORT_ACTION_NAME_BYTES];
            char canonical[PE_REPORT_ACTION_SPEC_BYTES];
            int map[PE_REPORT_MAX_ACTIONS] = {0};
            if (strcmp(meta->context_id, context_hash) != 0)
                continue;
            if (canonicalize_action_spec(meta->action_spec,
                                         meta->action_spec_size,
                                         (int)context->legal_action_count,
                                         names, map, canonical) != 0 ||
                strcmp(canonical, expected_spec) != 0)
                goto cleanup;
            for (uint32_t action = 0u;
                 action < context->legal_action_count; ++action)
                if (strcmp(names[action], expected_names[action]) != 0)
                    goto cleanup;
            if (meta->key == 0u)
                for (uint32_t action = 0u;
                     action < context->legal_action_count; ++action)
                    adapter->action_map[action] = map[action];
        }
        adapter->node_index = (uint32_t)selected_node;
        adapter->actions = &actions;
        {
            const char *descriptors[PE_REPORT_MAX_ACTIONS];
            pe_strategy_action_vocabulary_t canonical_actions;
            for (size_t action = 0u; action < actions.count; ++action)
                descriptors[action] = actions.descriptors[action];
            if (pe_strategy_action_vocabulary_canonicalize(
                    descriptors, actions.count, &canonical_actions) !=
                PE_STRATEGY_ACTION_OK)
                goto cleanup;
            actions = canonical_actions;
            adapter->actions = &actions;
        }
    }

    source.version = PE_STRATEGY_ANALYSIS_VERSION_1;
    source.context = context;
    source.actions = &actions;
    source.hand_mapping = PE_STRATEGY_HAND_MAPPING_ABSTRACTION_KEY;
    snprintf(source.hand_mapping_hash, sizeof(source.hand_mapping_hash),
             "%s", mkr_sha256);
    source.weight_kind = PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED;
    snprintf(source.weight_provenance_hash,
             sizeof(source.weight_provenance_hash), "%s", mkr_sha256);
    source.ev_kind = ev_evidence ? PE_STRATEGY_EV_CONDITIONAL_ACTION
                                 : PE_STRATEGY_EV_UNKNOWN;
    if (ev_evidence)
    {
        snprintf(source.ev_provenance_hash,
                 sizeof(source.ev_provenance_hash), "%s",
                 ev_evidence->ev_provenance_hash);
        snprintf(source.uncertainty_provenance_hash,
                 sizeof(source.uncertainty_provenance_hash), "%s",
                 ev_evidence->ev_provenance_hash);
    }
    source.row_count = class_count;
    source.batch_rows = PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS;
    source.read_batch = monker_analysis_read_batch;
    source.user_data = adapter;
    if (pe_strategy_analysis_summarize_v1(&source, out_summary) !=
            PE_STRATEGY_ANALYSIS_OK ||
        (ev_evidence && adapter->ev_rows_matched != ev_evidence->row_count))
        goto cleanup;
    {
        pe_strategy_analysis_eligibility_input_v1_t eligibility_input;
        memset(&eligibility_input, 0, sizeof(eligibility_input));
        eligibility_input.version =
            PE_STRATEGY_ANALYSIS_ELIGIBILITY_VERSION_1;
        eligibility_input.context = context;
        eligibility_input.hand_mapping =
            PE_STRATEGY_HAND_MAPPING_ABSTRACTION_KEY;
        eligibility_input.weight_kind =
            PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED;
        eligibility_input.ev_kind = ev_evidence
            ? PE_STRATEGY_EV_CONDITIONAL_ACTION : PE_STRATEGY_EV_UNKNOWN;
        eligibility_input.actions_canonical = 1u;
        eligibility_input.context_artifacts_verified =
            context_artifact_manifest_sha256 != NULL;
        eligibility_input.action_mapping_supported = 1u;
        eligibility_input.monker_source = 1u;
        eligibility_input.monker_decoder_version =
            PE_MONKER_STRATEGY_DECODER_VERSION;
        eligibility_input.ev_units_present = ev_evidence != NULL;
        eligibility_input.ev_provenance_verified =
            ev_evidence && ev_evidence->ev_source_digest_verified;
        eligibility_input.full_tree_transitions_verified = 0u;
        eligibility_input.rows_expected = out_summary->coverage.rows_expected;
        eligibility_input.rows_read = out_summary->coverage.rows_read;
        eligibility_input.rows_positive_reach =
            out_summary->coverage.rows_positive_reach;
        eligibility_input.rows_with_conditional_ev =
            out_summary->coverage.rows_with_conditional_ev;
        eligibility_input.rows_with_ev_uncertainty =
            out_summary->coverage.rows_with_ev_uncertainty;
        if (pe_strategy_analysis_eligibility_v1(
                &eligibility_input, out_eligibility) !=
            PE_STRATEGY_ANALYSIS_OK)
            goto cleanup;
    }

    adapter->emitted = 0u;
    adapter->ev_rows_matched = 0u;
    out = fopen(path, "w");
    if (!out)
        goto cleanup;
    output_created = 1;
    writer.out = out;
    writer.source_sha256 = mkr_sha256;
    writer.weight_provenance_sha256 = mkr_sha256;
    writer.weight_kind = PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED;
    writer.context_artifact_manifest_sha256 =
        context_artifact_manifest_sha256;
    writer.ev_evidence = ev_evidence;
    writer.exact_reach_verified = 0;
    writer.hand_mapping = PE_STRATEGY_HAND_MAPPING_ABSTRACTION_KEY;
    writer.hand_card_count = 0u;
    writer.source_row_encoding = "byte_quantized";
    writer.decoder_version = PE_MONKER_STRATEGY_DECODER_VERSION;
    writer.eligibility = *out_eligibility;
    if (pe_strategy_analysis_stream_v1(&source, write_analysis_batch, &writer,
                                       &coverage) != PE_STRATEGY_ANALYSIS_OK ||
        coverage.rows_read != class_count || ferror(out) ||
        (ev_evidence && adapter->ev_rows_matched != ev_evidence->row_count))
        goto cleanup;
    if (fclose(out) != 0)
    {
        out = NULL;
        goto cleanup;
    }
    out = NULL;
    *out_actions = actions;
    *out_context = context;
    status = 0;

cleanup:
    if (out && fclose(out) != 0)
        status = 1;
    if (status != 0 && output_created)
        (void)remove(path);
    free(adapter);
    pe_monker_strategy_close(strategy);
    pe_monker_classes_destroy(classes);
    pe_monker_mkr_strategy_free(&stored);
    pe_monker_mkr_metadata_free(&mkr_metadata);
    pe_monker_mkr_free(&archive);
    mpf_tree_free(tree);
    return status;
}

static void write_analysis_summary_json(
    FILE *out, const pe_strategy_analysis_summary_v1_t *summary,
    const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions,
    const char *source_sha256,
    uint32_t decoder_version,
    pe_strategy_weight_kind_v1_t weight_kind,
    const char *weight_provenance_sha256,
    const pe_trainer_ev_evidence_t *ev_evidence,
    const pe_strategy_analysis_eligibility_v1_t *eligibility,
    int exact_reach_verified)
{
    if (!out || !summary || !context || !actions ||
        summary->action_count != actions->count)
        return;
    fputs(",\"strategy_analysis\":{\"schema\":"
          "\"pe-strategy-analysis-summary/v1\",\"decision_context_hash\":",
          out);
    json_string(out, context->decision_context_hash);
    fputs(",\"source_sha256\":", out);
    json_string(out, source_sha256);
    if (decoder_version != 0u)
        fprintf(out, ",\"decoder_version\":%u", decoder_version);
    fputs(",\"weight_kind\":", out);
    json_string(out, analysis_weight_kind_name(weight_kind));
    fputs(",\"weight_provenance_sha256\":", out);
    json_string(out, weight_provenance_sha256);
    fputs(",\"weight_semantics_status\":", out);
    json_string(out, exact_reach_verified
                         ? "exact_traversal_for_supplied_game_and_context_artifacts_verified"
                         : weight_kind == PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED
                         ? "synthetic_unverified_fallback"
                         : "caller_declared_unverified");
    fputs(",\"coverage\":{\"rows_expected\":", out);
    write_u64_json(out, summary->coverage.rows_expected);
    fputs(",\"rows_read\":", out);
    write_u64_json(out, summary->coverage.rows_read);
    fputs(",\"rows_positive_reach\":", out);
    write_u64_json(out, summary->coverage.rows_positive_reach);
    fputs(",\"rows_zero_reach\":", out);
    write_u64_json(out, summary->coverage.rows_zero_reach);
    fputs(",\"reach_weight_sum\":", out);
    fprintf(out, "%.17g", summary->coverage.reach_weight_sum);
    fputs(",\"conditional_ev\":{\"rows_with_ev\":", out);
    write_u64_json(out, summary->coverage.rows_with_conditional_ev);
    fputs(",\"rows_with_uncertainty\":", out);
    write_u64_json(out, summary->coverage.rows_with_ev_uncertainty);
    fputs(",\"values\":", out);
    write_u64_json(out, summary->coverage.conditional_ev_values);
    fputs(",\"reach_weight_sum\":", out);
    fprintf(out, "%.17g", summary->coverage.conditional_ev_weight_sum);
    fputs(",\"status\":", out);
    json_string(out, !ev_evidence ? "not_provided_by_source" :
                (summary->coverage.rows_with_conditional_ev ==
                         summary->coverage.rows_expected
                     ? "complete_source_coverage" : "partial_source_coverage"));
    fputs("},\"rows_without_ev\":", out);
    write_u64_json(out, summary->coverage.rows_expected -
                             summary->coverage.rows_with_conditional_ev);
    fputs(",\"conditional_ev_coverage_rate\":", out);
    if (summary->coverage.rows_expected > 0u)
        fprintf(out, "%.17g",
                (double)summary->coverage.rows_with_conditional_ev /
                    (double)summary->coverage.rows_expected);
    else
        fputs("null", out);
    fputs("},\"actions\":[", out);
    for (size_t action = 0u; action < actions->count; ++action)
    {
        double mass = summary->action_probability_reach_mass[action];
        double ev_weight = summary->action_ev_reach_weight[action];
        if (action) fputc(',', out);
        fputs("{\"action\":", out);
        json_string(out, actions->descriptors[action]);
        fprintf(out, ",\"probability_reach_mass\":%.17g,"
                    "\"weighted_probability\":",
                mass);
        if (summary->coverage.reach_weight_sum > 0.0)
            fprintf(out, "%.17g",
                    mass / summary->coverage.reach_weight_sum);
        else
            fputs("null", out);
        fprintf(out, ",\"conditional_ev_reach_weight\":%.17g,"
                    "\"conditional_ev_reach_weighted_sum\":%.17g,"
                    "\"mean_conditional_ev\":",
                ev_weight,
                summary->action_ev_reach_weighted_sum[action]);
        if (ev_weight > 0.0)
            fprintf(out, "%.17g",
                    summary->action_ev_reach_weighted_sum[action] / ev_weight);
        else
            fputs("null", out);
        fputc('}', out);
    }
    fputs("],\"complete_ev\":{\"reach_weight\":", out);
    fprintf(out, "%.17g,\"policy_value_reach_weighted_sum\":%.17g,"
                 "\"best_action_value_reach_weighted_sum\":%.17g,"
                 "\"regret_reach_weighted_sum\":%.17g,"
                 "\"mean_policy_value\":",
            summary->complete_ev_reach_weight,
            summary->policy_value_reach_weighted_sum,
            summary->best_action_value_reach_weighted_sum,
            summary->regret_reach_weighted_sum);
    if (summary->complete_ev_reach_weight > 0.0)
        fprintf(out, "%.17g",
                summary->policy_value_reach_weighted_sum /
                    summary->complete_ev_reach_weight);
    else
        fputs("null", out);
    fputs(",\"mean_best_action_value\":", out);
    if (summary->complete_ev_reach_weight > 0.0)
        fprintf(out, "%.17g",
                summary->best_action_value_reach_weighted_sum /
                    summary->complete_ev_reach_weight);
    else
        fputs("null", out);
    fputs(",\"mean_regret\":", out);
    if (summary->complete_ev_reach_weight > 0.0)
        fprintf(out, "%.17g",
                summary->regret_reach_weighted_sum /
                    summary->complete_ev_reach_weight);
    else
        fputs("null", out);
    fputc('}', out);
    if (ev_evidence)
    {
        fputs(",\"conditional_ev_provenance_sha256\":", out);
        json_string(out, ev_evidence->ev_provenance_hash);
        fputs(",\"conditional_ev_units\":", out);
        json_string(out, ev_evidence->units);
        fprintf(out, ",\"ev_source_digest_verified\":%s",
                ev_evidence->ev_source_digest_verified ? "true" : "false");
    }
    fputs(",\"eligibility\":", out);
    write_analysis_eligibility_json(out, eligibility);
    fputc('}', out);
}

static const char *retained_ratio_status_name(
    pe_strategy_retained_value_ratio_status_v1_t status)
{
    switch (status)
    {
    case PE_STRATEGY_RETAINED_VALUE_RATIO_DEFINED: return "defined";
    case PE_STRATEGY_RETAINED_VALUE_NO_REFERENCE_IMPROVEMENT:
        return "no_reference_improvement";
    case PE_STRATEGY_RETAINED_VALUE_RATIO_INCONCLUSIVE:
        return "inconclusive";
    default: return "unknown";
    }
}

static const char *retained_uncertainty_name(
    pe_strategy_retained_value_uncertainty_v1_t uncertainty)
{
    switch (uncertainty)
    {
    case PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_EXACT: return "exact";
    case PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_ESTIMATED:
        return "estimated";
    case PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_UNKNOWN: return "unknown";
    default: return "unknown";
    }
}

static void write_retained_value_json(
    FILE *out, const pe_strategy_retained_value_v1_t *value,
    const pe_strategy_context_v1_t *context,
    const char *baseline_action, const char *candidate_action,
    double denominator_tolerance, double uncertainty_multiplier)
{
    if (!out || !value || !context || !baseline_action || !candidate_action)
        return;
    fputs(",\"retained_value\":{\"schema\":"
          "\"pe-strategy-retained-value/v1\",\"scope\":"
          "\"decision_conditional\",\"decision_context_hash\":",
          out);
    json_string(out, context->decision_context_hash);
    fputs(",\"weight_measure\":", out);
    json_string(out, value->weight_measure);
    fputs(",\"ev_units\":", out);
    json_string(out, value->ev_units);
    fputs(",\"uncertainty\":{\"status\":", out);
    json_string(out, retained_uncertainty_name(value->uncertainty));
    fprintf(out, ",\"denominator_tolerance\":%.17g,\"multiplier\":",
            denominator_tolerance);
    if (value->uncertainty ==
        PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_ESTIMATED)
        fprintf(out, "%.17g", uncertainty_multiplier);
    else if (value->uncertainty ==
             PE_STRATEGY_RETAINED_VALUE_UNCERTAINTY_EXACT)
        fputs("0", out);
    else
        fputs("null", out);
    fputs("},\"policies\":{\"baseline\":{\"name\":", out);
    json_string(out, value->baseline_name);
    fputs(",\"action\":", out);
    json_string(out, baseline_action);
    fputs(",\"policy_sha256\":", out);
    json_string(out, value->baseline_policy_hash);
    fprintf(out, ",\"value\":%.17g},\"reference\":{\"name\":",
            value->baseline_value);
    json_string(out, value->reference_name);
    fputs(",\"policy_sha256\":", out);
    json_string(out, value->reference_policy_hash);
    fprintf(out, ",\"value\":%.17g},\"candidate\":{\"action\":",
            value->reference_value);
    json_string(out, candidate_action);
    fputs(",\"policy_sha256\":", out);
    json_string(out, value->candidate_policy_hash);
    fprintf(out, ",\"value\":%.17g,\"minus_source\":%.17g}},"
                 "\"frozen_source_value\":%.17g,"
                 "\"local_best_action\":{\"value\":%.17g,"
                 "\"regret\":%.17g},\"recovery\":{\"status\":",
            value->candidate_value, value->candidate_minus_source_value,
            value->frozen_source_value, value->local_best_action_value,
            value->local_best_action_regret);
    json_string(out, retained_ratio_status_name(value->ratio_status));
    fprintf(out, ",\"defined\":%s,\"numerator\":%.17g,"
                 "\"denominator\":%.17g,\"ratio\":",
            value->baseline_relative_recovery_defined ? "true" : "false",
            value->recovery_numerator, value->recovery_denominator);
    if (value->baseline_relative_recovery_defined)
        fprintf(out, "%.17g", value->baseline_relative_recovery);
    else
        fputs("null", out);
    fprintf(out, ",\"residual_value_loss\":%.17g,"
                 "\"numerator_uncertainty_bound\":%.17g,"
                 "\"denominator_uncertainty_bound\":%.17g},"
                 "\"coverage\":{\"rows_expected\":",
            value->residual_value_loss, value->numerator_uncertainty_bound,
            value->denominator_uncertainty_bound);
    write_u64_json(out, value->rows_expected);
    fputs(",\"rows_read\":", out);
    write_u64_json(out, value->rows_read);
    fputs(",\"rows_with_complete_ev\":", out);
    write_u64_json(out, value->rows_with_complete_ev);
    fputs(",\"rows_with_common_support\":", out);
    write_u64_json(out, value->rows_with_common_support);
    fputs(",\"rows_with_zero_reach\":", out);
    write_u64_json(out, value->rows_with_zero_reach);
    fputs(",\"rows_with_missing_policy\":", out);
    write_u64_json(out, value->rows_with_missing_policy);
    fprintf(out, ",\"total_reach_weight\":%.17g,"
                 "\"common_support_reach_weight\":%.17g,"
                 "\"coverage_rate\":%.17g},\"provenance\":{"
                 "\"source_policy_sha256\":",
            value->total_reach_weight, value->common_support_reach_weight,
            value->coverage_rate);
    json_string(out, value->source_policy_hash);
    fputs(",\"weight_sha256\":", out);
    json_string(out, value->weight_provenance_hash);
    fputs(",\"conditional_ev_sha256\":", out);
    json_string(out, value->conditional_ev_provenance_hash);
    fputs(",\"uncertainty_sha256\":", out);
    if (value->uncertainty_provenance_hash[0])
        json_string(out, value->uncertainty_provenance_hash);
    else
        fputs("null", out);
    fputs(",\"common_support_sha256\":", out);
    json_string(out, value->common_support_hash);
    fputs("},\"independent_global_evaluation\":{"
          "\"status\":\"not_evaluated_by_pe-solution-report\","
          "\"policy_ev\":null,\"br_gap\":null,\"nashconv\":null,"
          "\"exploitability\":null}}",
          out);
}

static void write_json(FILE *out, const report_group_t *groups, size_t count,
                       const char *aggregation, const char *source_sha256,
                       const char *analysis_source_sha256,
                       const char *tree_sha256, const char *mkr_sha256,
                       const char *hash_status,
                       const char *context_artifact_manifest_sha256,
                       size_t context_artifacts_verified,
                       size_t contexts_verified,
                       const char *ev_evidence_sha256,
                       const pe_trainer_ev_evidence_t *ev_evidence,
                       const pe_strategy_analysis_summary_v1_t *analysis_summary,
                       const pe_strategy_analysis_eligibility_v1_t
                           *analysis_eligibility,
                       const pe_strategy_context_v1_t *analysis_context,
                       const pe_strategy_action_vocabulary_t *analysis_actions,
                       const char *analysis_context_hash,
                       pe_strategy_weight_kind_v1_t analysis_weight_kind,
                       const char *analysis_weight_provenance_sha256,
                       const char *exact_reach_manifest_sha256,
                       const pe_external_reach_result_t *exact_reach_result,
                       const pe_strategy_retained_value_v1_t *retained_value,
                       const char *retained_baseline_action,
                       const char *retained_candidate_action,
                       double retained_denominator_tolerance,
                       double retained_uncertainty_multiplier)
{
    fprintf(out, "{\"schema\":\"pe-solution-report/v%d\",\"aggregation\":",
            retained_value ? 11 : (exact_reach_result ? 10 :
            (analysis_summary ? 9 : (ev_evidence ? 8 :
            (mkr_sha256 ? 7 : (context_artifact_manifest_sha256 ? 6 : 5))))));
    json_string(out, aggregation);
    fputs(",\"source_artifacts\":{\"solution_sha256\":", out);
    if (source_sha256) json_string(out, source_sha256); else fputs("null", out);
    fputs(",\"monker_tree_sha256\":", out);
    if (tree_sha256) json_string(out, tree_sha256); else fputs("null", out);
    fputs(",\"monker_mkr_sha256\":", out);
    if (mkr_sha256) json_string(out, mkr_sha256); else fputs("null", out);
    if (ev_evidence_sha256)
    {
        fputs(",\"conditional_ev_evidence_sha256\":", out);
        json_string(out, ev_evidence_sha256);
    }
    fputs("},\"source_hash_status\":", out);
    json_string(out, hash_status);
    if (context_artifact_manifest_sha256)
    {
        fputs(",\"context_artifact_verification\":{"
              "\"status\":\"component_artifacts_verified\","
              "\"manifest_sha256\":", out);
        json_string(out, context_artifact_manifest_sha256);
        fprintf(out, ",\"contexts_verified\":%zu,\"files_verified\":%zu}",
                contexts_verified, context_artifacts_verified);
    }
    if (exact_reach_result && exact_reach_manifest_sha256)
    {
        fputs(",\"exact_realization_reach\":{\"schema\":"
              "\"pe-external-game/v1\",\"manifest_sha256\":", out);
        json_string(out, exact_reach_manifest_sha256);
        fprintf(out, ",\"scope\":\"reach_only\","
                    "\"game_semantics\":\"caller_supplied_external_game\","
                    "\"nodes_visited\":%zu,"
                    "\"decision_nodes\":%zu,\"zero_reach_decision_nodes\":%zu}",
                exact_reach_result->nodes_visited,
                exact_reach_result->decision_nodes,
                exact_reach_result->zero_reach_decision_nodes);
    }
    if (analysis_summary && analysis_context &&
        analysis_actions && analysis_context_hash &&
        strcmp(analysis_context_hash,
               analysis_context->decision_context_hash) == 0)
        write_analysis_summary_json(out, analysis_summary, analysis_context,
                                    analysis_actions,
                                    analysis_source_sha256,
                                    mkr_sha256
                                        ? PE_MONKER_STRATEGY_DECODER_VERSION
                                        : 0u,
                                    analysis_weight_kind,
                                    analysis_weight_provenance_sha256,
                                    ev_evidence,
                                    analysis_eligibility,
                                    exact_reach_result != NULL);
    if (retained_value && analysis_context && retained_baseline_action &&
        retained_candidate_action)
        write_retained_value_json(out, retained_value, analysis_context,
                                  retained_baseline_action,
                                  retained_candidate_action,
                                  retained_denominator_tolerance,
                                  retained_uncertainty_multiplier);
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
                     "\"context_identity_status\":\"%s\",\"context_id\":",
                g->infosets, g->strategy_rows_expected,
                g->strategy_rows_available, g->weight, entropy,
                g->action_semantics_known ? "true" : "false",
                g->weight_source == 1 ? "unit_fallback_unverified" :
                    (g->weight_source == 2 ? "monker_hand_class_unit_weight_unverified" :
                     g->weight_source == 3 ? "exact_realization_reach" :
                                             "metadata_weight_unverified"),
                g->missing_strategy_rows,
                g->context_artifacts_verified ? "component_artifacts_verified" :
                g->has_context ? "complete_references_unverified" :
                (g->context_id[0] && g->policy_hash[0] && g->tree_hash[0]
                    ? "external_id_unverified" : "incomplete"));
        if (g->has_context)
            json_string(out, g->context.decision_context_hash);
        else if (g->context_id[0])
            json_string(out, g->context_id);
        else
            fputs("null", out);
        fputs(",\"conditional_action_ev_available\":", out);
        fputs(g->rows_with_conditional_ev > 0u ? "true" : "false", out);
        fputs(",\"conditional_ev_coverage\":{\"strategy_rows_expected\":", out);
        fprintf(out, "%zu,\"strategy_rows_available\":%zu,"
                    "\"rows_with_conditional_ev\":%zu,\"coverage_rate\":",
                g->strategy_rows_expected, g->strategy_rows_available,
                g->rows_with_conditional_ev);
        if (g->strategy_rows_expected > 0u)
            fprintf(out, "%.12g", (double)g->rows_with_conditional_ev /
                    (double)g->strategy_rows_expected);
        else
            fputs("null", out);
        fputs(",\"rows_with_ev_uncertainty\":", out);
        fprintf(out, "%zu", g->rows_with_ev_uncertainty);
        fputs(",\"status\":", out);
        json_string(out, ev_evidence
            ? (g->rows_with_conditional_ev == g->strategy_rows_available &&
               g->strategy_rows_available == g->strategy_rows_expected
                ? "complete_sidecar_coverage" : "partial_sidecar_coverage")
            : "not_provided_by_source");
        fputc('}', out);
        fputs(",\"conditional_action_ev_summary\":", out);
        if (g->rows_with_conditional_ev > 0u && ev_evidence)
        {
            fputs("{\"units\":", out);
            json_string(out, ev_evidence->units);
            fputs(",\"provenance_sha256\":", out);
            json_string(out, ev_evidence->ev_provenance_hash);
            fputs(",\"provenance_status\":", out);
            json_string(out, ev_evidence->ev_source_digest_verified
                ? "source_digest_verified" : "source_digest_unverified");
            fprintf(out, ",\"ev_tolerance\":%.12g,"
                         "\"uncertainty_multiplier\":%.12g,"
                         "\"infosets\":%zu,\"policy_ev_mean\":%.12g,"
                         "\"best_action_ev_mean\":%.12g,"
                         "\"local_policy_regret_mean\":%.12g,"
                         "\"weight_basis\":\"one_per_included_infoset\","
                         "\"scope\":\"local_frozen_policy_decisions\"}",
                    ev_evidence->ev_tolerance,
                    ev_evidence->uncertainty_multiplier,
                    g->rows_with_conditional_ev,
                    g->local_policy_ev_sum / (double)g->rows_with_conditional_ev,
                    g->best_action_ev_sum / (double)g->rows_with_conditional_ev,
                    g->local_policy_regret_sum /
                        (double)g->rows_with_conditional_ev);
        }
        else
            fputs("null", out);
        if (mkr_sha256)
        {
            fputs(",\"row_encoding_provenance\":", out);
            if (g->monker_row_provenance_available)
            {
                fputs("{\"source_encoding\":\"byte_quantized\","
                      "\"decoder_version\":", out);
                write_u32_json(out, PE_MONKER_STRATEGY_DECODER_VERSION);
                fputs(",\"decoding\":\"signed_half_points_reversed_child_order\","
                      "\"byte_quantized_rows\":", out);
                write_u32_json(out, (uint32_t)g->monker_byte_quantized_rows);
                fputs(",\"unspecified_rows\":", out);
                write_u32_json(out, (uint32_t)g->monker_unspecified_rows);
                fputs(",\"decoded_frequency_steps\":{\"unit\":\"half_point\","
                      "\"min\":", out);
                if (g->monker_byte_quantized_rows > 0u)
                    write_u64_json(out, g->monker_stored_step_sum_min);
                else
                    fputs("null", out);
                fputs(",\"max\":", out);
                if (g->monker_byte_quantized_rows > 0u)
                    write_u64_json(out, g->monker_stored_step_sum_max);
                else
                    fputs("null", out);
                fputs(",\"mean\":", out);
                if (g->monker_byte_quantized_rows > 0u)
                    fprintf(out, "%.12g",
                            (double)g->monker_stored_step_sum_total /
                                (double)g->monker_byte_quantized_rows);
                else
                    fputs("null", out);
                fputs("},\"probabilities_normalized_from_decoded_steps\":true,"
                      "\"quantization_error_bound_per_action\":0.0025}", out);
            }
            else
                fputs("null", out);
            fputs(",\"source_action_labels\":", out);
            if (g->monker_source_action_labels_available)
            {
                char labels[PE_REPORT_ACTION_SPEC_BYTES];
                char *save = NULL;
                char *label;
                snprintf(labels, sizeof(labels), "%s",
                         g->monker_source_action_labels);
                fputc('[', out);
                label = strtok_r(labels, "|", &save);
                while (label)
                {
                    if (label != labels)
                        fputc(',', out);
                    json_string(out, label);
                    label = strtok_r(NULL, "|", &save);
                }
                fputc(']', out);
            }
            else
                fputs("null", out);
            fputs(",\"source_action_labels_status\":\"source_encoding_only\"",
                  out);
        }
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

static int monker_source_action_labels(const mpf_tree_node_t *node,
                                       char *out, size_t capacity)
{
    size_t written = 0u;
    if (!node || !out || capacity == 0u || node->action_count <= 0)
        return -1;
    out[0] = '\0';
    for (int action_index = 0; action_index < node->action_count;
         ++action_index)
    {
        const mpf_tree_action_t *action = &node->actions[action_index];
        char label[PE_REPORT_ACTION_NAME_BYTES];
        int length = -1;
        if (action_index != 0 &&
            append_text(out, capacity, &written, "|", 2u) != 0)
            return -1;
        switch (action->type)
        {
        case MPF_TREE_ACTION_FOLD:
            length = snprintf(label, sizeof(label), "fold");
            break;
        case MPF_TREE_ACTION_CALL:
            length = snprintf(label, sizeof(label), "call");
            break;
        case MPF_TREE_ACTION_RAISE:
            if (action->size_index < 0 ||
                action->size_index >= node->bet_size_count ||
                !node->bet_sizes ||
                !isfinite(node->bet_sizes[action->size_index]))
                return -1;
            if (fabs(node->bet_sizes[action->size_index] - (-1.0)) < 1e-9)
                length = snprintf(label, sizeof(label), "all_in");
            else if (fabs(node->bet_sizes[action->size_index] - (-2.0)) < 1e-9)
                length = snprintf(label, sizeof(label), "min_raise");
            else if (node->bet_sizes[action->size_index] > 0.0)
                length = snprintf(label, sizeof(label), "%s:%.17g",
                                  node->use_pot_sizing
                                      ? "raise_pot_fraction"
                                      : "raise_size_chips",
                                  node->bet_sizes[action->size_index]);
            else
                return -1;
            break;
        case MPF_TREE_ACTION_CHANCE:
        case MPF_TREE_ACTION_TERMINAL:
        default:
            return -1;
        }
        if (length < 0 || (size_t)length >= sizeof(label) ||
            append_text(out, capacity, &written, label,
                        (size_t)length + 1u) != 0)
            return -1;
    }
    return 0;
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
    pe_monker_mkr_metadata_t metadata;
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
    memset(&metadata, 0, sizeof(metadata));
    tree_status = pe_monker_tree_load(tree_path, &tree);
    if (tree_status != PE_MONKER_OK || !tree)
        return -1;
    mkr_status = pe_monker_mkr_read(mkr_path, &archive);
    if (mkr_status != PE_MONKER_MKR_OK)
        goto cleanup;
    if (pe_monker_mkr_read_metadata(&archive, &metadata) !=
            PE_MONKER_MKR_OK ||
        metadata.version != PE_MONKER_MKR_SUPPORTED_VERSION)
    {
        errno = EINVAL;
        goto cleanup;
    }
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
     * node/slot coverage and decodes signed half-point rows in child order.
     * Absent rows (all steps zero, bytes all 156) are counted as missing; the
     * adapter's compatibility uniform fallback is never included in the
     * observed-policy aggregate. */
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
        if (monker_source_action_labels(
                node, group->monker_source_action_labels,
                sizeof(group->monker_source_action_labels)) == 0)
            group->monker_source_action_labels_available = 1;
        for (uint32_t class_index = 0u; class_index < class_count; ++class_index)
        {
            int cards[4];
            double probs[PE_REPORT_MAX_ACTIONS];
            pe_monker_strategy_row_provenance_v1_t provenance;
            if (pe_monker_class_representative(classes, class_index, cards) !=
                    PE_MONKER_OK ||
                pe_monker_strategy_probs_with_provenance_v1(
                    view, node_index, cards, probs, PE_REPORT_MAX_ACTIONS,
                    &provenance) != PE_MONKER_OK ||
                provenance.action_count != (uint16_t)node->action_count)
            {
                errno = EINVAL;
                goto cleanup;
            }
            group->monker_row_provenance_available = 1;
            if (provenance.encoding == PE_MONKER_STRATEGY_ROW_UNSPECIFIED)
            {
                group->monker_unspecified_rows++;
                group->missing_strategy_rows++;
                continue;
            }
            if (provenance.encoding != PE_MONKER_STRATEGY_ROW_BYTE_QUANTIZED ||
                provenance.stored_step_sum == 0u)
            {
                errno = EINVAL;
                goto cleanup;
            }
            group->monker_byte_quantized_rows++;
            if (group->monker_byte_quantized_rows == 1u ||
                provenance.stored_step_sum < group->monker_stored_step_sum_min)
                group->monker_stored_step_sum_min = provenance.stored_step_sum;
            if (provenance.stored_step_sum > group->monker_stored_step_sum_max)
                group->monker_stored_step_sum_max = provenance.stored_step_sum;
            group->monker_stored_step_sum_total += provenance.stored_step_sum;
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
    pe_monker_mkr_metadata_free(&metadata);
    pe_monker_mkr_free(&archive);
    mpf_tree_free(tree);
    return result;
}

int main(int argc, char **argv)
{
    const char *solution = NULL, *metadata_path = NULL, *contexts_path = NULL;
    const char *context_artifacts_path = NULL;
    const char *ev_evidence_path = NULL;
    const char *ev_source_path = NULL;
    const char *analysis_context_hash = NULL, *analysis_jsonl_path = NULL;
    const char *retained_baseline_action = NULL;
    const char *retained_candidate_action = NULL;
    double retained_denominator_tolerance = 1e-9;
    int retained_value_requested = 0;
    const char *reach_game_path = NULL;
    size_t reach_max_bytes = 64u * 1024u * 1024u;
    size_t reach_max_nodes = 100000u;
    size_t reach_max_index_bytes = 128u * 1024u * 1024u;
    uint64_t reach_max_time_ms = 30000u;
    pe_strategy_weight_kind_v1_t analysis_weight_kind =
        PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED;
    pe_strategy_hand_mapping_v1_t analysis_hand_mapping =
        PE_STRATEGY_HAND_MAPPING_ABSTRACTION_KEY;
    uint32_t analysis_hand_card_count = 0u;
    int analysis_weight_kind_set = 0;
    const char *trainer_labels_path = NULL;
    const char *json_path = NULL, *html_path = NULL;
    const char *monker_tree = NULL, *monker_mkr = NULL, *monker_entry = NULL;
    const char *source_sha256 = NULL, *tree_sha256 = NULL, *mkr_sha256 = NULL;
    char computed_source_sha256[72] = {0};
    char computed_tree_sha256[72] = {0};
    char computed_mkr_sha256[72] = {0};
    char computed_metadata_sha256[72] = {0};
    char computed_context_artifact_manifest_sha256[72] = {0};
    char computed_ev_evidence_sha256[72] = {0};
    char computed_reach_manifest_sha256[72] = {0};
    pe_external_reach_result_t exact_reach_result = {0};
    int exact_reach_applied = 0;
    const char *analysis_weight_provenance_sha256 = NULL;
    /* This command-line tool is single-shot; keep its bounded analysis
       workspaces out of the stack on platforms with small stack limits. */
    static pe_strategy_analysis_summary_v1_t analysis_summary;
    static pe_strategy_analysis_eligibility_v1_t analysis_eligibility;
    static pe_strategy_action_vocabulary_t analysis_actions;
    static pe_strategy_retained_value_v1_t retained_value;
    /* Context is borrowed from `contexts` until the report summary is written. */
    const pe_strategy_context_v1_t *analysis_context = NULL;
    const char *hash_status = "not_provided";
    const char *decode_key_text = NULL;
    const char *aggregation = "board";
    unsigned packed_shift = 0u, packed_cards = 0u;
    int packed_layout = 0;
    metadata_row_t *metadata = NULL;
    context_row_t *contexts = NULL;
    report_group_t *groups;
    pe_trainer_ev_evidence_t ev_evidence = {0};
    size_t metadata_count = 0u, group_count = 0u;
    size_t context_count = 0u;
    size_t context_artifacts_verified = 0u, contexts_verified = 0u;
    size_t ev_evidence_matched = 0u;
    pe_sol_mmap_t *view = NULL;
    FILE *out;
    for (int i = 1; i < argc; ++i)
    {
        if (strcmp(argv[i], "--solution") == 0 && i + 1 < argc) solution = argv[++i];
        else if (strcmp(argv[i], "--metadata") == 0 && i + 1 < argc) metadata_path = argv[++i];
        else if (strcmp(argv[i], "--contexts") == 0 && i + 1 < argc) contexts_path = argv[++i];
        else if (strcmp(argv[i], "--context-artifacts") == 0 && i + 1 < argc)
            context_artifacts_path = argv[++i];
        else if (strcmp(argv[i], "--ev-evidence") == 0 && i + 1 < argc)
            ev_evidence_path = argv[++i];
        else if (strcmp(argv[i], "--ev-source") == 0 && i + 1 < argc)
            ev_source_path = argv[++i];
        else if (strcmp(argv[i], "--analysis-context") == 0 && i + 1 < argc)
            analysis_context_hash = argv[++i];
        else if (strcmp(argv[i], "--analysis-jsonl") == 0 && i + 1 < argc)
            analysis_jsonl_path = argv[++i];
        else if (strcmp(argv[i], "--retained-value-baseline-action") == 0 &&
                 i + 1 < argc)
            retained_baseline_action = argv[++i];
        else if (strcmp(argv[i], "--retained-value-candidate-action") == 0 &&
                 i + 1 < argc)
            retained_candidate_action = argv[++i];
        else if (strcmp(argv[i], "--retained-value-denominator-tolerance") == 0 &&
                 i + 1 < argc)
        {
            if (parse_nonnegative_double_argument(
                    argv[++i], &retained_denominator_tolerance) != 0)
            {
                fprintf(stderr,
                        "Invalid --retained-value-denominator-tolerance value\n");
                return 2;
            }
        }
        else if (strcmp(argv[i], "--reach-game") == 0 && i + 1 < argc)
            reach_game_path = argv[++i];
        else if (strcmp(argv[i], "--reach-max-bytes") == 0 && i + 1 < argc)
        {
            if (parse_size_argument(argv[++i], &reach_max_bytes) != 0)
            {
                fprintf(stderr, "Invalid --reach-max-bytes value\n");
                return 2;
            }
        }
        else if (strcmp(argv[i], "--reach-max-nodes") == 0 && i + 1 < argc)
        {
            if (parse_size_argument(argv[++i], &reach_max_nodes) != 0)
            {
                fprintf(stderr, "Invalid --reach-max-nodes value\n");
                return 2;
            }
        }
        else if (strcmp(argv[i], "--reach-max-index-bytes") == 0 && i + 1 < argc)
        {
            if (parse_size_argument(argv[++i], &reach_max_index_bytes) != 0)
            {
                fprintf(stderr, "Invalid --reach-max-index-bytes value\n");
                return 2;
            }
        }
        else if (strcmp(argv[i], "--reach-max-time-ms") == 0 && i + 1 < argc)
        {
            if (parse_u64_argument(argv[++i], &reach_max_time_ms) != 0)
            {
                fprintf(stderr, "Invalid --reach-max-time-ms value\n");
                return 2;
            }
        }
        else if (strcmp(argv[i], "--analysis-weight-kind") == 0 &&
                 i + 1 < argc)
        {
            if (parse_analysis_weight_kind(argv[++i],
                                           &analysis_weight_kind) != 0)
            {
                fprintf(stderr, "Invalid --analysis-weight-kind value\n");
                return 2;
            }
            analysis_weight_kind_set = 1;
        }
        else if (strcmp(argv[i], "--trainer-labels") == 0 && i + 1 < argc)
            trainer_labels_path = argv[++i];
        else if (strcmp(argv[i], "--json") == 0 && i + 1 < argc) json_path = argv[++i];
        else if (strcmp(argv[i], "--html") == 0 && i + 1 < argc) html_path = argv[++i];
        else if (strcmp(argv[i], "--monker-tree") == 0 && i + 1 < argc) monker_tree = argv[++i];
        else if (strcmp(argv[i], "--monker-mkr") == 0 && i + 1 < argc) monker_mkr = argv[++i];
        else if (strcmp(argv[i], "--source-sha256") == 0 && i + 1 < argc) source_sha256 = argv[++i];
        else if (strcmp(argv[i], "--tree-sha256") == 0 && i + 1 < argc) tree_sha256 = argv[++i];
        else if (strcmp(argv[i], "--mkr-sha256") == 0 && i + 1 < argc) mkr_sha256 = argv[++i];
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
    retained_value_requested = retained_baseline_action != NULL ||
                               retained_candidate_action != NULL;
    if (strcmp(aggregation, "board") != 0 && strcmp(aggregation, "flop") != 0 &&
        strcmp(aggregation, "runout") != 0)
    {
        usage(argv[0]);
        return 2;
    }
    if ((source_sha256 && !valid_source_hash(source_sha256)) ||
        (tree_sha256 && !valid_source_hash(tree_sha256)) ||
        (mkr_sha256 && !valid_source_hash(mkr_sha256)) ||
        (source_sha256 && (tree_sha256 || mkr_sha256)) ||
        ((tree_sha256 || mkr_sha256) && !(tree_sha256 && mkr_sha256)) ||
        (source_sha256 && !solution) ||
        ((tree_sha256 || mkr_sha256) && (!monker_tree || !monker_mkr)))
    {
        fprintf(stderr, "Source hashes must be sha256-prefixed 64-digit hex values; Monker requires both hashes\n");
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
        (reach_game_path && (!solution || !metadata_path || !contexts_path ||
                             !context_artifacts_path || monker_tree || monker_mkr)) ||
        (reach_game_path &&
         (strcmp(reach_game_path, solution) == 0 ||
          strcmp(reach_game_path, metadata_path) == 0 ||
          strcmp(reach_game_path, contexts_path) == 0 ||
          strcmp(reach_game_path, context_artifacts_path) == 0 ||
          (ev_evidence_path && strcmp(reach_game_path, ev_evidence_path) == 0) ||
          (ev_source_path && strcmp(reach_game_path, ev_source_path) == 0) ||
          (analysis_jsonl_path &&
           strcmp(reach_game_path, analysis_jsonl_path) == 0) ||
          (json_path && strcmp(reach_game_path, json_path) == 0) ||
          (html_path && strcmp(reach_game_path, html_path) == 0))) ||
        (reach_game_path && analysis_weight_kind_set &&
         analysis_weight_kind != PE_STRATEGY_WEIGHT_REALIZATION_REACH) ||
        (trainer_labels_path &&
         (!solution || !metadata_path || !contexts_path ||
          !context_artifacts_path || monker_tree || monker_mkr)) ||
        (contexts_path && (!metadata_path || (!solution && !analysis_jsonl_path))) ||
        (context_artifacts_path &&
         (!contexts_path || !metadata_path ||
          (!solution && !analysis_jsonl_path))) ||
        (ev_evidence_path &&
         (!contexts_path || !metadata_path ||
          (!solution && (!monker_tree || !analysis_jsonl_path)))) ||
        (ev_source_path && !ev_evidence_path) ||
        ((analysis_context_hash || analysis_jsonl_path) &&
         (!analysis_context_hash || !analysis_jsonl_path || !contexts_path ||
          (!solution && !monker_tree) || !metadata_path ||
          !valid_source_hash(analysis_context_hash) ||
          (solution && strcmp(analysis_jsonl_path, solution) == 0) ||
          (monker_tree &&
           (strcmp(analysis_jsonl_path, monker_tree) == 0 ||
            strcmp(analysis_jsonl_path, monker_mkr) == 0)) ||
          strcmp(analysis_jsonl_path, metadata_path) == 0 ||
          strcmp(analysis_jsonl_path, contexts_path) == 0 ||
          (json_path && strcmp(analysis_jsonl_path, json_path) == 0) ||
          (html_path && strcmp(analysis_jsonl_path, html_path) == 0) ||
          (context_artifacts_path &&
           strcmp(analysis_jsonl_path, context_artifacts_path) == 0) ||
          (reach_game_path &&
           strcmp(analysis_jsonl_path, reach_game_path) == 0))) ||
        (monker_tree && analysis_jsonl_path && analysis_weight_kind_set &&
         analysis_weight_kind != PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED) ||
        (analysis_weight_kind_set && !analysis_jsonl_path && !reach_game_path) ||
        ((retained_baseline_action || retained_candidate_action) &&
         (!retained_baseline_action || !retained_candidate_action ||
          !solution || !analysis_jsonl_path || !ev_evidence_path ||
          (!analysis_weight_kind_set && !reach_game_path) ||
          (analysis_weight_kind_set && !reach_game_path &&
           analysis_weight_kind ==
               PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED))) ||
        (metadata_path &&
         load_metadata(metadata_path, &metadata, &metadata_count) != 0))
    {
        fprintf(stderr, "Use --solution FILE or --monker-tree FILE --monker-mkr FILE\n");
        free_metadata(metadata, metadata_count); return 1;
    }
    if (reach_game_path)
    {
        analysis_weight_kind = PE_STRATEGY_WEIGHT_REALIZATION_REACH;
        analysis_weight_kind_set = 1;
    }
    if (solution)
    {
        if (pe_sha256_file(solution, computed_source_sha256) != 0 ||
            (source_sha256 &&
             !source_hash_matches(source_sha256, computed_source_sha256)))
        {
            fprintf(stderr, "Unable to read solution or source SHA-256 mismatch\n");
            free_metadata(metadata, metadata_count);
            return 1;
        }
        hash_status = source_sha256 ? "verified_expected" : "computed";
    }
    else
    {
        if (pe_sha256_file(monker_tree, computed_tree_sha256) != 0 ||
            pe_sha256_file(monker_mkr, computed_mkr_sha256) != 0 ||
            (tree_sha256 &&
             !source_hash_matches(tree_sha256, computed_tree_sha256)) ||
            (mkr_sha256 &&
             !source_hash_matches(mkr_sha256, computed_mkr_sha256)))
        {
            fprintf(stderr, "Unable to read Monker source or SHA-256 mismatch\n");
            free_metadata(metadata, metadata_count);
            return 1;
        }
        hash_status = (tree_sha256 || mkr_sha256)
            ? "verified_expected" : "computed";
    }
    if (contexts_path && load_contexts(contexts_path, &contexts, &context_count) != 0)
    {
        fprintf(stderr, "Invalid or unsupported --contexts sidecar\n");
        free_metadata(metadata, metadata_count);
        return 1;
    }
    if (context_artifacts_path &&
        verify_context_artifacts(context_artifacts_path, contexts, context_count,
                                 computed_context_artifact_manifest_sha256,
                                 &context_artifacts_verified) != 0)
    {
        fprintf(stderr, "Invalid or mismatched --context-artifacts manifest\n");
        free(contexts);
        free_metadata(metadata, metadata_count);
        return 1;
    }
    if (context_artifacts_path)
        contexts_verified = context_count;
    if (ev_evidence_path &&
        (pe_trainer_ev_evidence_load(
             ev_evidence_path, solution ? solution : monker_mkr, ev_source_path,
                                     &ev_evidence) != 0 ||
         (solution && strcmp(ev_evidence.source_kind,
                             "native_solution") != 0) ||
         (!solution &&
          (ev_evidence.schema_version != 2u ||
           strcmp(ev_evidence.source_kind, "monker_mkr") != 0)) ||
         pe_sha256_file(ev_evidence_path, computed_ev_evidence_sha256) != 0))
    {
        fprintf(stderr,
                "Invalid EV evidence or source/provenance SHA-256 mismatch\n");
        free(contexts);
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
            fputs(errno == E2BIG
                      ? "pe-solution-report: group budget exceeded\n"
                      : "Unable to decode Monker tree/strategy\n",
                  stderr);
            free(contexts); free(groups); return 1;
        }
    }
    else if (pe_sol_open_mmap(solution, &view) != 0)
    {
        fprintf(stderr, "Unable to open solution: %s\n", strerror(errno));
        free(contexts); free(groups); free_metadata(metadata, metadata_count); return 1;
    }
    if (reach_game_path)
    {
        if (context_artifacts_verified == 0u || contexts_verified != context_count ||
            apply_exact_reach_manifest(
                reach_game_path, reach_max_bytes, reach_max_nodes,
                reach_max_index_bytes, reach_max_time_ms,
                computed_source_sha256, view, metadata, metadata_count,
                contexts, context_count, computed_reach_manifest_sha256,
                &exact_reach_result, &analysis_hand_mapping,
                &analysis_hand_card_count) != 0)
        {
            fprintf(stderr,
                    "Unable to compute exact reach: manifest, policy, context/action identity, chance weights, or traversal budget is invalid\n");
            pe_sol_close_mmap(view);
            free(contexts);
            free_metadata(metadata, metadata_count);
            free(groups);
            return 1;
        }
        exact_reach_applied = 1;
        analysis_weight_provenance_sha256 = computed_reach_manifest_sha256;
    }
    if (analysis_jsonl_path &&
        (solution
             ? ((analysis_weight_kind !=
                     PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED &&
                 !exact_reach_applied &&
                 pe_sha256_file(metadata_path,
                                computed_metadata_sha256) != 0) ||
                export_native_analysis_rows(
                    analysis_jsonl_path, analysis_context_hash,
                    computed_source_sha256,
                    exact_reach_applied
                        ? computed_reach_manifest_sha256
                        : analysis_weight_kind ==
                            PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED
                        ? computed_source_sha256 : computed_metadata_sha256,
                    analysis_weight_kind,
                    context_artifacts_path
                        ? computed_context_artifact_manifest_sha256 : NULL,
                    exact_reach_applied,
                    analysis_hand_mapping, analysis_hand_card_count,
                    view, metadata, metadata_count,
                    contexts, context_count,
                    ev_evidence_path ? &ev_evidence : NULL,
                    &analysis_summary, &analysis_actions,
                    &analysis_context, &analysis_eligibility,
                    retained_baseline_action,
                    retained_candidate_action,
                    retained_denominator_tolerance,
                    &retained_value) != 0)
             : (analysis_weight_kind !=
                    PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED ||
                export_monker_analysis_rows(
                    analysis_jsonl_path, analysis_context_hash,
                    computed_tree_sha256, computed_mkr_sha256,
                    context_artifacts_path
                        ? computed_context_artifact_manifest_sha256 : NULL,
                    monker_tree, monker_mkr, monker_entry,
                    metadata, metadata_count, contexts, context_count,
                    ev_evidence_path ? &ev_evidence : NULL,
                    &analysis_summary, &analysis_actions,
                    &analysis_context, &analysis_eligibility) != 0)))
    {
        fprintf(stderr,
                "Unable to export analysis rows: context, action vocabulary, strategy presence, or source contract is incomplete\n");
        if (solution) pe_sol_close_mmap(view);
        free(contexts);
        free_metadata(metadata, metadata_count);
        free(groups);
        return 1;
    }
    /* export_native_analysis_rows returns a borrowed pointer into `contexts`.
       Keep the sidecar alive until the report summary has been serialized. */
    if (analysis_jsonl_path)
        analysis_weight_provenance_sha256 = exact_reach_applied
            ? computed_reach_manifest_sha256
            : (solution
                ? (analysis_weight_kind ==
                       PE_STRATEGY_WEIGHT_UNIT_FALLBACK_UNVERIFIED
                   ? computed_source_sha256 : computed_metadata_sha256)
                : computed_mkr_sha256);
    for (size_t i = 0u; solution && i < pe_sol_mmap_infoset_count(view); ++i)
    {
        uint64_t key = 0u;
        double probs[PE_REPORT_MAX_ACTIONS];
        int actions = 0;
        int strategy_present = 0;
        int action_map[PE_REPORT_MAX_ACTIONS];
        char action_names[PE_REPORT_MAX_ACTIONS][PE_REPORT_ACTION_NAME_BYTES];
        char canonical_actions[PE_REPORT_ACTION_SPEC_BYTES];
        int action_semantics_known = 0;
        const metadata_row_t *meta;
        const pe_strategy_context_v1_t *decision_context = NULL;
        const pe_trainer_ev_evidence_row_t *ev_row = NULL;
        double row_policy_ev = 0.0;
        double row_best_action_ev = 0.0;
        char name[PE_REPORT_GROUP_NAME_BYTES];
        char legacy_context[32];
        const char *context_identity;
        report_group_t *group;
        if (pe_sol_mmap_get_strategy_with_presence(
                view, i, &key, PE_REPORT_MAX_ACTIONS,
                probs, &actions, &strategy_present) != 0)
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
            if (canonicalize_action_spec(meta->action_spec,
                                         meta->action_spec_size, actions,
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
        if (ev_evidence_path)
        {
            ev_row = pe_trainer_ev_evidence_find(&ev_evidence, key);
            if (ev_row)
            {
                if (!strategy_present || !action_semantics_known ||
                    !ev_evidence_matches_context(ev_row, decision_context,
                                                 action_names, actions))
                {
                    fprintf(stderr,
                            "EV evidence context/actions mismatch for infoset 0x%016" PRIx64 "\n",
                            key);
                    pe_sol_close_mmap(view);
                    free(contexts);
                    free_metadata(metadata, metadata_count);
                    free(groups);
                    pe_trainer_ev_evidence_destroy(&ev_evidence);
                    return 1;
                }
                ++ev_evidence_matched;
                row_best_action_ev = ev_row->action_ev[0];
                for (int action = 0; action < actions; ++action)
                {
                    row_policy_ev += probs[action] * ev_row->action_ev[action];
                    if (ev_row->action_ev[action] > row_best_action_ev)
                        row_best_action_ev = ev_row->action_ev[action];
                }
                if (!pe_finite_double(row_policy_ev) ||
                    !pe_finite_double(row_best_action_ev))
                {
                    fprintf(stderr,
                            "EV aggregation overflow for infoset 0x%016" PRIx64 "\n",
                            key);
                    pe_sol_close_mmap(view);
                    free(contexts);
                    free_metadata(metadata, metadata_count);
                    free(groups);
                    pe_trainer_ev_evidence_destroy(&ev_evidence);
                    return 1;
                }
            }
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
                size_t written = 0u;
                legacy_context[0] = '\0';
                if (append_text(legacy_context, sizeof(legacy_context),
                                &written, "key-", sizeof("key-")) != 0 ||
                    append_hex64(legacy_context, sizeof(legacy_context),
                                 &written, key) != 0)
                {
                    pe_sol_close_mmap(view);
                    free(contexts);
                    free_metadata(metadata, metadata_count);
                    free(groups);
                    return 1;
                }
                context_identity = legacy_context;
            }
            if (strcmp(aggregation, "flop") == 0 && meta->flop[0])
                dimension = meta->flop;
            else if (strcmp(aggregation, "runout") == 0 && meta->runout[0])
                dimension = meta->runout;
            {
                size_t written = 0u;
                const char *policy = meta->policy_hash[0]
                    ? meta->policy_hash : "unknown";
                const char *tree_hash = meta->tree_hash[0]
                    ? meta->tree_hash : "unknown";
                name[0] = '\0';
                if (append_text(name, sizeof(name), &written, meta->street,
                                sizeof(meta->street)) != 0 ||
                    append_text(name, sizeof(name), &written, "/", 2u) != 0 ||
                    append_text(name, sizeof(name), &written, dimension,
                                sizeof(meta->board)) != 0 ||
                    (action_semantics_known &&
                     (append_text(name, sizeof(name), &written, "/context=", 10u) != 0 ||
                      append_text(name, sizeof(name), &written, context_identity,
                                  PE_STRATEGY_CONTEXT_HASH_BYTES) != 0 ||
                      append_text(name, sizeof(name), &written, "/policy=", 9u) != 0 ||
                      append_text(name, sizeof(name), &written, policy,
                                  sizeof(meta->policy_hash)) != 0 ||
                      append_text(name, sizeof(name), &written, "/tree=", 7u) != 0 ||
                      append_text(name, sizeof(name), &written, tree_hash,
                                  sizeof(meta->tree_hash)) != 0 ||
                      append_text(name, sizeof(name), &written, "/actions=", 10u) != 0 ||
                      append_text(name, sizeof(name), &written, canonical_actions,
                                  sizeof(canonical_actions)) != 0)) ||
                    (!action_semantics_known &&
                     (append_text(name, sizeof(name), &written, "/key=", 6u) != 0 ||
                      append_hex64(name, sizeof(name), &written, key) != 0)))
                {
                    pe_sol_close_mmap(view);
                    free(contexts);
                    free_metadata(metadata, metadata_count);
                    free(groups);
                    return 1;
                }
            }
        }
        else
        {
            size_t written = 0u;
            name[0] = '\0';
            if (append_text(name, sizeof(name), &written,
                            "unknown/unknown/key=", 21u) != 0 ||
                append_hex64(name, sizeof(name), &written, key) != 0)
            {
                pe_sol_close_mmap(view);
                free(contexts);
                free_metadata(metadata, metadata_count);
                free(groups);
                return 1;
            }
        }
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
        group->weight_source = meta == NULL ? 1 :
                               (exact_reach_applied ? 3 : 0);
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
            group->context_artifacts_verified = context_artifacts_path != NULL;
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
        if (!strategy_present)
        {
            group->missing_strategy_rows++;
            continue;
        }
        group->strategy_rows_available++;
        group->weight += meta ? meta->weight : 1.0;
        for (int a = 0; a < actions; ++a)
        {
            int target = action_semantics_known ? action_map[a] : a;
            group->actions[target] += probs[a] * (meta ? meta->weight : 1.0);
        }
        if (ev_row)
        {
            double policy_sum = group->local_policy_ev_sum + row_policy_ev;
            double best_sum = group->best_action_ev_sum + row_best_action_ev;
            double regret_sum = group->local_policy_regret_sum +
                                (row_best_action_ev - row_policy_ev);
            if (!pe_finite_double(policy_sum) || !pe_finite_double(best_sum) ||
                !pe_finite_double(regret_sum))
            {
                fprintf(stderr, "EV report aggregation overflow\n");
                pe_sol_close_mmap(view);
                free(contexts);
                free_metadata(metadata, metadata_count);
                free(groups);
                pe_trainer_ev_evidence_destroy(&ev_evidence);
                return 1;
            }
            ++group->rows_with_conditional_ev;
            if (ev_row->has_standard_errors)
                ++group->rows_with_ev_uncertainty;
            group->local_policy_ev_sum = policy_sum;
            group->best_action_ev_sum = best_sum;
            group->local_policy_regret_sum = regret_sum;
        }
    }
    if (solution && ev_evidence_path &&
        ev_evidence_matched != ev_evidence.row_count)
    {
        fprintf(stderr, "EV evidence contains infoset keys absent from the solution\n");
        pe_sol_close_mmap(view);
        free(contexts);
        free_metadata(metadata, metadata_count);
        free(groups);
        pe_trainer_ev_evidence_destroy(&ev_evidence);
        return 1;
    }
    if (trainer_labels_path)
    {
        size_t path_length = bounded_text_length(
            trainer_labels_path, PE_REPORT_MAX_ARTIFACT_PATH_BYTES);
        if (path_length == 0u ||
            path_length >= PE_REPORT_MAX_ARTIFACT_PATH_BYTES)
        {
            fprintf(stderr, "Invalid trainer labels output path\n");
            if (solution) pe_sol_close_mmap(view);
            free(contexts);
            free_metadata(metadata, metadata_count);
            free(groups);
            return 2;
        }
        char *temporary_path = (char *)malloc(path_length + 5u);
        int labels_status = 0;
        if (!temporary_path)
        {
            if (solution) pe_sol_close_mmap(view);
            free(contexts);
            free_metadata(metadata, metadata_count);
            free(groups);
            return 1;
        }
        (void)snprintf(temporary_path, path_length + 5u, "%s.tmp",
                       trainer_labels_path);
        out = fopen(temporary_path, "w");
        if (!out || fputs("key,street,board,action,label,next_key,decision_context_hash\n",
                          out) == EOF)
            labels_status = -1;
        for (size_t i = 0u; labels_status == 0 &&
             i < pe_sol_mmap_infoset_count(view); ++i)
        {
            uint64_t key = 0u;
            double probabilities[PE_REPORT_MAX_ACTIONS];
            int actions = 0;
            int strategy_present = 0;
            int action_map[PE_REPORT_MAX_ACTIONS];
            char action_names[PE_REPORT_MAX_ACTIONS][PE_REPORT_ACTION_NAME_BYTES];
            char canonical_actions[PE_REPORT_ACTION_SPEC_BYTES];
            const metadata_row_t *meta;
            const pe_strategy_context_v1_t *context;
            if (pe_sol_mmap_get_strategy_with_presence(
                    view, i, &key, PE_REPORT_MAX_ACTIONS, probabilities,
                    &actions, &strategy_present) != 0 || !strategy_present)
            {
                labels_status = -1;
                break;
            }
            meta = find_metadata(metadata, metadata_count, key);
            context = meta ? find_context(contexts, context_count,
                                          meta->context_id) : NULL;
            if (!meta || !context || !meta->action_spec ||
                canonicalize_action_spec(meta->action_spec,
                                         meta->action_spec_size, actions,
                                         action_names, action_map,
                                         canonical_actions) != 0 ||
                context->legal_action_count != (uint32_t)actions ||
                strcmp(meta->tree_hash, context->game_tree_hash) != 0 ||
                strcmp(meta->policy_hash, context->frozen_policy_hash) != 0 ||
                write_trainer_labels(out, key, meta, context, actions,
                                     action_names) != 0)
                labels_status = -1;
        }
        if (out && fclose(out) != 0) labels_status = -1;
        if (labels_status == 0 && rename(temporary_path, trainer_labels_path) != 0)
            labels_status = -1;
        if (labels_status != 0)
        {
            (void)remove(temporary_path);
            fprintf(stderr, "Unable to write verified trainer action/context labels\n");
            free(temporary_path);
            if (solution) pe_sol_close_mmap(view);
            free(contexts);
            free_metadata(metadata, metadata_count);
            free(groups);
            return 1;
        }
        free(temporary_path);
    }
    if (solution) pe_sol_close_mmap(view);
    free_metadata(metadata, metadata_count);
    if (json_path)
    {
        out = fopen(json_path, "w");
        if (!out)
        {
            free(contexts);
            free(groups);
            pe_trainer_ev_evidence_destroy(&ev_evidence);
            return 1;
        }
        write_json(out, groups, group_count, aggregation,
                   solution ? computed_source_sha256 : NULL,
                   solution ? computed_source_sha256
                            : (analysis_jsonl_path ? computed_mkr_sha256 : NULL),
                   monker_tree ? computed_tree_sha256 : NULL,
                   monker_mkr ? computed_mkr_sha256 : NULL,
                   hash_status,
                   context_artifacts_path
                       ? computed_context_artifact_manifest_sha256 : NULL,
                   context_artifacts_verified, contexts_verified,
                   ev_evidence_path ? computed_ev_evidence_sha256 : NULL,
                   ev_evidence_path ? &ev_evidence : NULL,
                   analysis_jsonl_path ? &analysis_summary : NULL,
                   analysis_jsonl_path ? &analysis_eligibility : NULL,
                   analysis_context, &analysis_actions,
                   analysis_context_hash, analysis_weight_kind,
                   analysis_weight_provenance_sha256,
                   exact_reach_applied ? computed_reach_manifest_sha256 : NULL,
                   exact_reach_applied ? &exact_reach_result : NULL,
                   retained_value_requested ? &retained_value : NULL,
                   retained_baseline_action, retained_candidate_action,
                   retained_denominator_tolerance,
                   ev_evidence.uncertainty_multiplier); fclose(out);
    }
    else write_json(stdout, groups, group_count, aggregation,
                    solution ? computed_source_sha256 : NULL,
                    solution ? computed_source_sha256
                             : (analysis_jsonl_path ? computed_mkr_sha256 : NULL),
                    monker_tree ? computed_tree_sha256 : NULL,
                    monker_mkr ? computed_mkr_sha256 : NULL,
                    hash_status,
                    context_artifacts_path
                        ? computed_context_artifact_manifest_sha256 : NULL,
                    context_artifacts_verified, contexts_verified,
                    ev_evidence_path ? computed_ev_evidence_sha256 : NULL,
                    ev_evidence_path ? &ev_evidence : NULL,
                    analysis_jsonl_path ? &analysis_summary : NULL,
                    analysis_jsonl_path ? &analysis_eligibility : NULL,
                    analysis_context, &analysis_actions,
                    analysis_context_hash, analysis_weight_kind,
                    analysis_weight_provenance_sha256,
                    exact_reach_applied ? computed_reach_manifest_sha256 : NULL,
                    exact_reach_applied ? &exact_reach_result : NULL,
                    retained_value_requested ? &retained_value : NULL,
                    retained_baseline_action, retained_candidate_action,
                    retained_denominator_tolerance,
                    ev_evidence.uncertainty_multiplier);
    if (html_path)
    {
        out = fopen(html_path, "w");
        if (!out)
        {
            free(contexts);
            free(groups);
            pe_trainer_ev_evidence_destroy(&ev_evidence);
            return 1;
        }
        write_html(out, groups, group_count, aggregation); fputc('\n', out); fclose(out);
    }
    free(contexts);
    free(groups);
    pe_trainer_ev_evidence_destroy(&ev_evidence);
    return 0;
}
