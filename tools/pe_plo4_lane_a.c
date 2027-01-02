/*
 * pe-plo4-lane-a - solve the heads-up PLO4 river spot with the v3 vector lane.
 *
 * Issue #284 needs time-to-target numbers for DCFR schedules, but the sampled
 * preflop driver applies one update rule regardless of the preset. This tool
 * drives the lane A solver instead: the river game declared by issue #283 is
 * handed to pe_plo4_cert_solve(), the engine's regret updates run, and every
 * convergence measurement is the exact best response of the vector lane.
 *
 * The game is the same as pe-plo4-certify: one fixed bet size, no rake,
 * deterministic ranges over the legal four-card hands. A full range is
 * enumerated, a partial one is sampled without replacement, so runs are
 * reproducible without a range file.
 */

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/solver/pe_batch.h>
#include <poker_eval/solver/pe_plo4_tree_profile.h>
#include <poker_eval/solver/pe_external_best_response.h>
#include <poker_eval/solver/pe_omaha_deals.h>
#include <poker_eval/solver/pe_plo4_certification.h>
#include <poker_eval/solver/pe_plo4_mass_index.h>
#include <poker_eval/solver/pe_river_preflight.h>
#include <poker_eval/solver/pe_runtime.h>
#include <poker_eval/solver/pe_showdown.h>
#include <poker_eval/solver/pe_solver_plan.h>

#include <float.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if defined(_WIN32)
#include <fcntl.h>
#include <io.h>
#include <process.h>
#include <sys/stat.h>
#include <windows.h>
#define lane_getpid _getpid
#else
#include <fcntl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>
#define lane_getpid getpid
#endif

#define PE_LANE_A_MAX_COMBOS 194580u
#define PE_LANE_A_MAX_FRACTIONS PE_PLO4_RIVER_TREE_MAX_SIZES
#define PE_LANE_A_MAX_OUTPUT_PATH_BYTES 4096u

typedef struct
{
    uint64_t iteration;
    double elapsed_seconds;
    double solve_seconds;
    double br_seconds;
    /* Exponents the requested schedule resolved at this iteration, so the
       report carries the parameter trajectory and not only its name. */
    double alpha;
    double beta;
    double gamma;
    double exploitability_raw;
    double br_gap[2];
    uint64_t terminal_value_batches;
    uint64_t terminal_value_slots;
    uint64_t terminal_showdown_batches;
    size_t storage_bytes;
    uint64_t adaptive_fixed16_blocks;
    uint64_t adaptive_f32_blocks;
    uint64_t adaptive_f64_blocks;
} lane_checkpoint_t;

typedef struct
{
    lane_checkpoint_t *items;
    size_t count;
    size_t capacity;
    pe_dcfr_schedule_t schedule;
    uint64_t horizon;
    int failed;
} lane_history_t;

static void lane_history_add(const pe_plo4_cert_checkpoint_t *checkpoint,
                             void *user)
{
    lane_history_t *history = (lane_history_t *)user;
    lane_checkpoint_t *grown;
    size_t capacity;

    if (!history || !checkpoint)
        return;
    if (history->count == history->capacity)
    {
        capacity = history->capacity ? history->capacity * 2u : 16u;
        grown = (lane_checkpoint_t *)realloc(
            history->items, capacity * sizeof(*grown));
        if (!grown)
        {
            history->failed = 1;
            return;
        }
        history->items = grown;
        history->capacity = capacity;
    }
    history->items[history->count].iteration = checkpoint->iteration;
    history->items[history->count].elapsed_seconds =
        checkpoint->elapsed_seconds;
    history->items[history->count].solve_seconds =
        checkpoint->solve_seconds;
    history->items[history->count].br_seconds = checkpoint->br_seconds;
    {
        pe_dcfr_params_t fixed = pe_dcfr_params_default();
        pe_dcfr_params_t params;
        uint64_t iteration =
            checkpoint->iteration == 0u ? 1u : checkpoint->iteration;

        if (pe_dcfr_params_resolve(
                history->schedule == PE_DCFR_SCHEDULE_FIXED ? &fixed : NULL,
                history->schedule, history->horizon, iteration,
                &params) != 0)
        {
            history->failed = 1;
            return;
        }
        history->items[history->count].alpha = params.alpha;
        history->items[history->count].beta = params.beta;
        history->items[history->count].gamma = params.gamma;
    }
    history->items[history->count].exploitability_raw =
        checkpoint->metrics.exploitability_raw;
    history->items[history->count].br_gap[0] = checkpoint->metrics.br_gap[0];
    history->items[history->count].br_gap[1] = checkpoint->metrics.br_gap[1];
    history->items[history->count].terminal_value_batches =
        checkpoint->terminal_value_batches;
    history->items[history->count].terminal_value_slots =
        checkpoint->terminal_value_slots;
    history->items[history->count].terminal_showdown_batches =
        checkpoint->terminal_showdown_batches;
    history->items[history->count].storage_bytes =
        checkpoint->metrics.storage_memory.storage_bytes;
    history->items[history->count].adaptive_fixed16_blocks =
        checkpoint->metrics.storage_memory.adaptive_fixed16_blocks;
    history->items[history->count].adaptive_f32_blocks =
        checkpoint->metrics.storage_memory.adaptive_f32_blocks;
    history->items[history->count].adaptive_f64_blocks =
        checkpoint->metrics.storage_memory.adaptive_f64_blocks;
    ++history->count;
}

typedef struct
{
    const char *board_text;
    const char *output;
    const char *reach_trace_output;
    const char *turn_policy_export;
    double pot;
    double invested[2];
    double stacks[2];
    double bet_size;
    double big_blind;
    double target_mbb;
    size_t combos;
    uint64_t iterations;
    uint64_t interval;
    uint64_t seed;
    pe_algorithm_preset_t algorithm;
    pe_experimental_ablation_t ablation;
    pe_dcfr_schedule_t schedule;
    uint64_t horizon;
    pe_precision_mode_t precision;
    double precision_error_budget;
    pe_simd_kernel_t simd_kernel;
    int update_cuda;
    int legacy_unweighted_training;
    pe_plo4_blocker_mass_mode_t blocker_mass_mode;
    int range_enumerated;
    int first_to_act;
    const char *range_text[2];
    const char *manifest_output;
    const char *frozen_output;
    int tree_mode;
    double bet_fractions[PE_LANE_A_MAX_FRACTIONS];
    size_t bet_fraction_count;
    double raise_fractions[PE_LANE_A_MAX_FRACTIONS];
    size_t raise_fraction_count;
    int raise_fractions_set;
    double min_raise;
    double rounding_chip;
    double rake_fraction;
    double rake_cap;
    uint32_t raise_cap;
    int all_in_action;
    int short_all_in;
    int preflight_only;
    int preflight_profile;
    uint64_t preflight_host_bytes;
    int preflight_budget_set;
} options_t;

typedef struct
{
    FILE *file;
    const char *board_text;
    const char *algorithm_name;
    const char *schedule_name;
    size_t combo_count;
    uint64_t seed;
    uint64_t horizon;
    uint64_t current_iteration;
    uint64_t terminal_ordinal;
    int metadata_written;
    int failed;
} reach_trace_writer_t;

typedef struct
{
    FILE *file;
    int first_row;
    int failed;
    /* Maps canonical manifest combo indices back to the solver's declared
       range indices. The strategy callback itself remains in solver order. */
    const size_t *combo_source_index[2];
} turn_policy_writer_t;

static char *lane_turn_policy_temp_path(const char *path)
{
    size_t length;
    char *temporary;
    int written;

    if (!path)
        return NULL;
    length = strnlen(path, PE_LANE_A_MAX_OUTPUT_PATH_BYTES + 1u);
    if (length > PE_LANE_A_MAX_OUTPUT_PATH_BYTES || length > SIZE_MAX - 48u)
        return NULL;
    temporary = (char *)malloc(length + 48u);
    if (!temporary)
        return NULL;
    written = snprintf(temporary, length + 48u, "%s.tmp.%lu", path,
                       (unsigned long)lane_getpid());
    if (written < 0 || (size_t)written >= length + 48u)
    {
        free(temporary);
        return NULL;
    }
    return temporary;
}

/* Never follow or remove a pre-existing temporary path. A stale file or
 * symlink must cause a failure without modifying its target. */
static FILE *lane_open_turn_policy_temp(const char *path)
{
    int fd;
    FILE *file;
#if defined(_WIN32)
    fd = _open(path, _O_WRONLY | _O_CREAT | _O_EXCL | _O_BINARY,
               _S_IREAD | _S_IWRITE);
    if (fd < 0)
        return NULL;
    file = _fdopen(fd, "w");
    if (!file)
    {
        _close(fd);
        (void)remove(path);
    }
#else
    fd = open(path, O_WRONLY | O_CREAT | O_EXCL, S_IRUSR | S_IWUSR);
    if (fd < 0)
        return NULL;
    file = fdopen(fd, "w");
    if (!file)
    {
        close(fd);
        (void)remove(path);
    }
#endif
    return file;
}

static int lane_publish_turn_policy(const char *temporary, const char *path)
{
#if defined(_WIN32)
    return MoveFileExA(temporary, path,
                       MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)
               ? 0
               : -1;
#else
    return rename(temporary, path);
#endif
}

static int lane_turn_policy_row(
    const pe_plo4_cert_average_strategy_row_t *row, void *user)
{
    turn_policy_writer_t *writer = (turn_policy_writer_t *)user;
    size_t combo;
    uint16_t action;
    const char *actions[2];

    if (!writer || !writer->file || !row || row->actor > 1u ||
        row->facing_bet > 1u || row->action_count != 2u ||
        row->combo_count == 0u || !row->action_probabilities ||
        !row->combo_present)
        return -1;
    if (row->facing_bet)
    {
        actions[0] = "fold";
        actions[1] = "call";
    }
    else
    {
        actions[0] = "check";
        actions[1] = "bet";
    }
    if (!writer->first_row)
        fputc(',', writer->file);
    writer->first_row = 0;
    fprintf(writer->file,
            "{\"infoset_key\":%llu,\"actor\":%u,\"facing_bet\":%s,"
            "\"ordered_actions\":[\"%s\",\"%s\"],\"combo_policy_rows\":[",
            (unsigned long long)row->infoset_key, (unsigned)row->actor,
            row->facing_bet ? "true" : "false", actions[0], actions[1]);
    for (combo = 0u; combo < row->combo_count; ++combo)
    {
        size_t source_combo;

        if (!writer->combo_source_index[row->actor])
        {
            writer->failed = 1;
            return -1;
        }
        source_combo = writer->combo_source_index[row->actor][combo];
        if (source_combo >= row->combo_count)
        {
            writer->failed = 1;
            return -1;
        }
        if (combo != 0u)
            fputc(',', writer->file);
        fprintf(writer->file,
                "{\"combo_index\":%zu,\"present\":%s,"
                "\"action_probabilities\":[",
                combo, row->combo_present[source_combo] ? "true" : "false");
        for (action = 0u; action < row->action_count; ++action)
            fprintf(writer->file, "%s%.17g", action ? "," : "",
                    row->action_probabilities[(size_t)action *
                                               row->combo_count +
                                               source_combo]);
        fputs("]}", writer->file);
    }
    fputs("]}", writer->file);
    if (ferror(writer->file))
    {
        writer->failed = 1;
        return -1;
    }
    return 0;
}

static int lane_reach_trace(const pe_plo4_cert_reach_trace_t *trace,
                            void *user)
{
    reach_trace_writer_t *writer = (reach_trace_writer_t *)user;
    size_t combo;
    unsigned player;

    if (!writer || !writer->file || !writer->algorithm_name ||
        !writer->schedule_name || !trace || !trace->reach ||
        !trace->masks || !trace->strength || !trace->prior ||
        !trace->invested || trace->combo_count != writer->combo_count ||
        trace->reach[0].n != trace->combo_count ||
        trace->reach[1].n != trace->combo_count)
        return -1;

    if (!writer->metadata_written)
    {
        fprintf(writer->file,
                "{\"kind\":\"meta\",\"schema\":\"pe-plo4-cfr-reaches/v1\","
                "\"board\":\"%s\",\"algorithm\":\"%s\","
                "\"dcfr_schedule\":\"%s\",\"dcfr_horizon\":%llu,"
                "\"combos\":%zu,\"seed\":%llu,\"players\":[",
                writer->board_text, writer->algorithm_name,
                writer->schedule_name, (unsigned long long)writer->horizon,
                writer->combo_count, (unsigned long long)writer->seed);
        for (player = 0u; player < 2u; ++player)
        {
            if (player != 0u)
                fputc(',', writer->file);
            fprintf(writer->file, "{\"masks\":[");
            for (combo = 0u; combo < trace->combo_count; ++combo)
            {
                size_t index = (size_t)player * trace->combo_count + combo;
                if (combo != 0u)
                    fputc(',', writer->file);
                fprintf(writer->file, "%llu",
                        (unsigned long long)trace->masks[index]);
            }
            fprintf(writer->file, "],\"strength\":[");
            for (combo = 0u; combo < trace->combo_count; ++combo)
            {
                size_t index = (size_t)player * trace->combo_count + combo;
                if (combo != 0u)
                    fputc(',', writer->file);
                fprintf(writer->file, "%lld",
                        (long long)trace->strength[index]);
            }
            fprintf(writer->file, "],\"prior\":[");
            for (combo = 0u; combo < trace->combo_count; ++combo)
            {
                size_t index = (size_t)player * trace->combo_count + combo;
                if (combo != 0u)
                    fputc(',', writer->file);
                fprintf(writer->file, "%.17g", trace->prior[index]);
            }
            fputc(']', writer->file);
            fputc('}', writer->file);
        }
        fprintf(writer->file, "]}\n");
        writer->metadata_written = 1;
    }

    if (trace->iteration != writer->current_iteration)
    {
        writer->current_iteration = trace->iteration;
        writer->terminal_ordinal = 0u;
    }
    fprintf(writer->file,
            "{\"kind\":\"terminal\",\"iteration\":%llu,"
            "\"terminal_ordinal\":%llu,\"chance_reach\":%.17g,"
            "\"pot\":%.17g,\"invested\":[%.17g,%.17g],\"reach\":[",
            (unsigned long long)trace->iteration,
            (unsigned long long)writer->terminal_ordinal,
            trace->chance_reach, trace->pot, trace->invested[0],
            trace->invested[1]);
    for (player = 0u; player < 2u; ++player)
    {
        if (player != 0u)
            fputc(',', writer->file);
        fputc('[', writer->file);
        for (combo = 0u; combo < trace->combo_count; ++combo)
        {
            if (combo != 0u)
                fputc(',', writer->file);
            fprintf(writer->file, "%.17g", trace->reach[player].v[combo]);
        }
        fputc(']', writer->file);
    }
    fprintf(writer->file, "]}\n");
    ++writer->terminal_ordinal;
    writer->failed = ferror(writer->file) != 0;
    return writer->failed ? -1 : 0;
}

static int card_value(char rank, char suit)
{
    const char *ranks = "23456789TJQKA";
    const char *suits = "cdhs";
    const char *r = strchr(ranks, rank);
    const char *s = strchr(suits, suit);

    return r && s ? (int)(r - ranks) + 13 * (int)(s - suits) : -1;
}

static int parse_cards(const char *text, mask_t *out)
{
    size_t length = 0u;
    mask_t cards = MASK_EMPTY;
    size_t i = 0u;

    if (!text || !out)
        return -1;
    while (length < 64u && text[length] != '\0')
        ++length;
    if (length == 64u)
        return -1;
    while (i < length)
    {
        int card;

        while (i < length && (text[i] == ',' || text[i] == ' ' ||
                              text[i] == '\t'))
            ++i;
        if (i + 1u >= length)
            return -1;
        card = card_value(text[i], text[i + 1u]);
        if (card < 0 || mask_is_set(cards, card))
            return -1;
        cards = mask_set(cards, card);
        i += 2u;
    }
    *out = cards;
    return 0;
}

static uint64_t next_random(uint64_t *state)
{
    *state = *state * 6364136223846793005ULL + 1442695040888963407ULL;
    return *state >> 33;
}

static size_t live_cards(mask_t board, int *live)
{
    size_t live_count = 0u;
    int card;

    for (card = 0; card < MODERN_DECK_SIZE; ++card)
        if (!mask_is_set(board, card))
            live[live_count++] = card;
    return live_count;
}

static void enumerate_all_hands(const int *live, size_t live_count,
                                pe_omaha_combo_t *out)
{
    size_t produced = 0u;
    size_t a, b, c, d;

    for (a = 0u; a < live_count; ++a)
        for (b = a + 1u; b < live_count; ++b)
            for (c = b + 1u; c < live_count; ++c)
                for (d = c + 1u; d < live_count; ++d)
                {
                    mask_t hand = mask_set(MASK_EMPTY, live[a]);
                    hand = mask_set(hand, live[b]);
                    hand = mask_set(hand, live[c]);
                    hand = mask_set(hand, live[d]);
                    out[produced].cards = hand;
                    out[produced].weight = 1.0;
                    ++produced;
                }
}

static int sample_hands(mask_t board, size_t count, uint64_t seed,
                        pe_omaha_combo_t *out)
{
    int live[MODERN_DECK_SIZE];
    size_t live_count = live_cards(board, live);
    size_t capacity = 16u;
    size_t produced = 0u;
    /* The stream is derived from --seed so repeated-seed campaigns really do
       draw different ranges. Multiplying by an odd constant is a bijection
       modulo 2^64, so distinct seeds start from distinct states. */
    uint64_t state = 0x5eed2026u ^ (seed * 0x9e3779b97f4a7c15ULL);
    mask_t *seen;

    while (capacity < count * 2u)
        capacity <<= 1u;
    seen = (mask_t *)calloc(capacity, sizeof(*seen));
    if (!seen)
        return -1;
    while (produced < count)
    {
        mask_t hand = MASK_EMPTY;
        size_t slot;

        while (mask_popcount(hand) < 4)
        {
            size_t pick = (size_t)(next_random(&state) %
                                   (uint64_t)live_count);
            hand = mask_set(hand, live[pick]);
        }
        slot = (size_t)(hand ^ (hand >> 32)) & (capacity - 1u);
        slot = (slot * 2654435761u) & (capacity - 1u);
        while (seen[slot] != MASK_EMPTY && seen[slot] != hand)
            slot = (slot + 1u) & (capacity - 1u);
        if (seen[slot] == hand)
            continue;
        seen[slot] = hand;
        out[produced].cards = hand;
        out[produced].weight = 1.0;
        ++produced;
    }
    free(seen);
    return 0;
}

static int enumerate_hands(mask_t board, size_t count, uint64_t seed,
                           pe_omaha_combo_t *out)
{
    int live[MODERN_DECK_SIZE];
    size_t live_count = live_cards(board, live);

    if (count == pe_omaha_combo_count(board, 4u))
    {
        enumerate_all_hands(live, live_count, out);
        return 0;
    }
    return sample_hands(board, count, seed, out);
}

static int parse_double(const char *text, double *out)
{
    char *end = NULL;
    double value;
    if (!text || !out)
        return -1;
    value = strtod(text, &end);
    /* Bounds reject NaN and both infinities without a float comparison;
       MinGW routes isfinite(double) through a float overload. */
    if (end == text || *end != '\0' ||
        !(value <= DBL_MAX && value >= -DBL_MAX))
        return -1;
    *out = value;
    return 0;
}

static int parse_u64(const char *text, uint64_t *out)
{
    char *end = NULL;
    unsigned long long value;
    if (!text || !out)
        return -1;
    value = strtoull(text, &end, 10);
    if (end == text || *end != '\0')
        return -1;
    *out = (uint64_t)value;
    return 0;
}

static int parse_fraction_list(const char *text, double *out,
                               size_t *out_count)
{
    const char *cursor;
    size_t count = 0u;

    if (!text || !out || !out_count || !*text)
        return -1;
    cursor = text;
    while (*cursor != '\0')
    {
        char *end = NULL;
        double value;

        while (*cursor == ',' || *cursor == ' ' || *cursor == '\t')
            ++cursor;
        if (*cursor == '\0')
            break;
        if (count >= PE_LANE_A_MAX_FRACTIONS)
            return -1;
        value = strtod(cursor, &end);
        if (end == cursor || !(value > 0.0) || !(value <= DBL_MAX))
            return -1;
        if (*end != ',' && *end != '\0' && *end != ' ' && *end != '\t')
            return -1;
        out[count++] = value;
        cursor = end;
    }
    if (count == 0u)
        return -1;
    *out_count = count;
    return 0;
}

static uint64_t lane_mask_key(mask_t mask)
{
    uint64_t key = 0u;
    int card;

    for (card = 0; card < MODERN_DECK_SIZE; ++card)
        if (mask_is_set(mask, card))
            key |= UINT64_C(1) << (unsigned)card;
    return key;
}

static int lane_combo_order(const void *left, const void *right)
{
    const pe_omaha_combo_t *a = (const pe_omaha_combo_t *)left;
    const pe_omaha_combo_t *b = (const pe_omaha_combo_t *)right;
    uint64_t ka = lane_mask_key(a->cards);
    uint64_t kb = lane_mask_key(b->cards);
    if (ka < kb)
        return -1;
    return ka > kb ? 1 : 0;
}

typedef struct
{
    pe_omaha_combo_t combo;
    size_t source_index;
} lane_ordered_combo_t;

static int lane_ordered_combo_compare(const void *left, const void *right)
{
    const lane_ordered_combo_t *a = (const lane_ordered_combo_t *)left;
    const lane_ordered_combo_t *b = (const lane_ordered_combo_t *)right;
    int comparison = lane_combo_order(&a->combo, &b->combo);

    if (comparison != 0)
        return comparison;
    return a->source_index < b->source_index ? -1 :
           a->source_index > b->source_index ? 1 : 0;
}

static int lane_range_view(const pe_omaha_range_t *source,
                           pe_plo4_weighted_range_t *out,
                           size_t **out_source_index)
{
    size_t i;
    double declared = 0.0;
    double positive = 0.0;
    size_t live = 0u;
    lane_ordered_combo_t *ordered;

    if (!source || !out || !source->combos || source->count == 0u ||
        source->count > SIZE_MAX / sizeof(*ordered) ||
        (out_source_index &&
         source->count > SIZE_MAX / sizeof(**out_source_index)))
        return -1;
    if (out_source_index)
        *out_source_index = NULL;
    memset(out, 0, sizeof(*out));
    ordered = (lane_ordered_combo_t *)calloc(source->count,
                                              sizeof(*ordered));
    out->combos = (pe_omaha_combo_t *)calloc(source->count,
                                             sizeof(*out->combos));
    if (out_source_index)
        *out_source_index = (size_t *)malloc(
            source->count * sizeof(**out_source_index));
    if (!ordered || !out->combos ||
        (out_source_index && !*out_source_index))
    {
        free(ordered);
        if (out_source_index)
        {
            free(*out_source_index);
            *out_source_index = NULL;
        }
        pe_plo4_weighted_range_free(out);
        return -1;
    }
    for (i = 0u; i < source->count; ++i)
    {
        ordered[i].combo = source->combos[i];
        ordered[i].source_index = i;
    }
    qsort(ordered, source->count, sizeof(*ordered),
          lane_ordered_combo_compare);
    for (i = 0u; i < source->count; ++i)
    {
        out->combos[i] = ordered[i].combo;
        if (out_source_index)
            (*out_source_index)[i] = ordered[i].source_index;
        declared += out->combos[i].weight;
        if (out->combos[i].weight > 0.0)
        {
            positive += out->combos[i].weight;
            ++live;
        }
    }
    out->count = source->count;
    out->live_count = live;
    out->declared_weight_sum = declared;
    out->positive_weight_sum = positive;
    free(ordered);
    if (pe_plo4_weighted_range_hash(out, out->hash) != 0)
    {
        if (out_source_index)
        {
            free(*out_source_index);
            *out_source_index = NULL;
        }
        pe_plo4_weighted_range_free(out);
        return -1;
    }
    return 0;
}

static char *read_text_arg(const char *path)
{
    FILE *file;
    long length;
    char *buffer;

    if (!path || !path[0])
        return NULL;
    file = fopen(path, "rb");
    if (!file)
        return NULL;
    if (fseek(file, 0L, SEEK_END) != 0)
    {
        fclose(file);
        return NULL;
    }
    length = ftell(file);
    if (length < 0L || length > 64L * 1024L * 1024L)
    {
        fclose(file);
        return NULL;
    }
    rewind(file);
    buffer = (char *)malloc((size_t)length + 1u);
    if (!buffer)
    {
        fclose(file);
        return NULL;
    }
    if (fread(buffer, 1u, (size_t)length, file) != (size_t)length)
    {
        free(buffer);
        fclose(file);
        return NULL;
    }
    buffer[length] = '\0';
    fclose(file);
    return buffer;
}

static void usage(const char *program)
{
    fprintf(stderr,
            "Usage: %s [options]\n"
            "  --board TEXT          four-card turn or five-card river board\n"
            "                        (default Ks9d4c2hTs)\n"
            "  --pot CHIPS           pot at the root (default 63)\n"
            "  --invested CHIPS      both players' prior investment (default 0)\n"
            "  --stack CHIPS         remaining stack per player (default 68.5)\n"
            "  --bet-size CHIPS      the single bet size (default 63)\n"
            "  --range0 TEXT|@PATH  explicit weighted combos, or a text file\n"
            "  --range1 TEXT|@PATH  explicit weighted combos for player 1\n"
            "  --bet-fractions LIST  pot fractions, e.g. 0.5,1 (enables the\n"
            "                        versioned multi-size tree; default none)\n"
            "  --raise-fractions LIST  pot fractions for raises, or 'none'\n"
            "  --min-raise CHIPS     minimum raise increment (default big blind)\n"
            "  --rounding CHIP       round sized bets/raises down to this chip\n"
            "  --rake-fraction X     showdown rake fraction (default 0)\n"
            "  --rake-cap CHIPS      rake cap (0 = uncapped)\n"
            "  --raise-cap N         full-raise cap (0 = unlimited)\n"
            "  --all-in              add an explicit all-in action\n"
            "  --no-short-all-in     drop capped raises below min_raise\n"
            "  --tree-version N      tree schema version (must be 1)\n"
            "  --tree-manifest PATH  write the canonical tree/range manifest\n"
            "  --preflight-only      report bounded river memory without solving\n"
            "  --preflight-profile   include a frozen strategy in a dry-run estimate\n"
            "  --preflight-host-bytes N  check the estimate before solving and\n"
            "                        enforce the host budget at runtime\n"
            "  --frozen-strategy PATH  write the solved average profile bound to\n"
            "                        the tree and explicit range hashes\n"
            "  --turn-policy-export PATH  export native fixed-bet turn average rows\n"
            "  --update-backend cpu|cuda  select regret update backend (default cpu)\n"
            "  --big-blind CHIPS     unit for bb/mbb (default 2)\n"
            "  --combos N            combos per range up to 178365 (default 512)\n"
            "  --first-to-act SEAT   seat acting first at the root (default 1)\n"
            "  --iterations N        iteration cap (default 200)\n"
            "  --exploitability-interval N   exact-BR measurement period (default 20)\n"
            "  --target-mbb N        stop at N mbb/game, chips per hand (0 = off)\n"
            "  --algorithm NAME      v3 preset (default dcfr)\n"
            "  --ablation NAME       none, no-warmup, no-prediction or no-discount\n"
            "  --dcfr-schedule NAME  fixed, hs15 or hs30 (default fixed)\n"
            "  --dcfr-horizon N      n in the schedule equations (default 1000)\n"
            "  --precision NAME      f64, f32, mixed, fixed16 or adaptive\n"
            "  --precision-error-budget N  adaptive error budget (default 1e-6)\n"
            "  --simd-kernel NAME    auto, scalar, neon, avx2 or avx512\n"
            "  --list-simd-kernels  report per-ISA solver kernel availability\n"
            "  --training-priors MODE weighted (default) or legacy-unweighted for historical profiles\n"
            "  --blocker-mass MODE   cached (default) or legacy compatible mass\n"
            "  --seed N              solver and range-sample seed (default 1)\n"
            "  --output PATH         JSON destination (default stdout)\n"
            "  --reach-trace PATH   JSONL live CFR showdown reaches (river only)\n"
            "  --help\n",
            program);
}

static void write_checkpoints(FILE *file, const lane_history_t *history,
                              double scale, double big_blind, double pot)
{
    size_t index;

    fputc('[', file);
    for (index = 0u; index < history->count; ++index)
    {
        const lane_checkpoint_t *checkpoint = &history->items[index];
        double nash_conv = checkpoint->exploitability_raw * scale;
        double exploitability = nash_conv * 0.5;

        if (index > 0u)
            fputc(',', file);
        fprintf(file,
                "{\"iteration\":%llu,\"elapsed_seconds\":%.17g,"
                "\"solve_seconds\":%.17g,\"br_seconds\":%.17g,"
                "\"alpha\":%.17g,\"beta\":%.17g,\"gamma\":%.17g,"
                "\"nash_conv\":%.17g,\"exploitability\":%.17g,"
                "\"exploitability_mbb_per_game\":%.17g,"
                "\"exploitability_pct_of_pot\":%.17g,"
                "\"terminal_value_batches\":%llu,"
                "\"terminal_value_slots\":%llu,"
                "\"terminal_showdown_batches\":%llu,"
                "\"storage_bytes\":%llu,"
                "\"adaptive_tier_blocks\":{\"fixed16\":%llu,\"f32\":%llu,\"f64\":%llu},"
                "\"br_gap\":[%.17g,%.17g]}",
                (unsigned long long)checkpoint->iteration,
                checkpoint->elapsed_seconds, checkpoint->solve_seconds,
                checkpoint->br_seconds, checkpoint->alpha, checkpoint->beta,
                checkpoint->gamma, nash_conv, exploitability,
                exploitability / big_blind * 1000.0,
                exploitability / pot * 100.0,
                (unsigned long long)checkpoint->terminal_value_batches,
                (unsigned long long)checkpoint->terminal_value_slots,
                (unsigned long long)checkpoint->terminal_showdown_batches,
                (unsigned long long)checkpoint->storage_bytes,
                (unsigned long long)checkpoint->adaptive_fixed16_blocks,
                (unsigned long long)checkpoint->adaptive_f32_blocks,
                (unsigned long long)checkpoint->adaptive_f64_blocks,
                checkpoint->br_gap[0] * scale,
                checkpoint->br_gap[1] * scale);
    }
    fputc(']', file);
}

static int resolve_params(const options_t *options, uint64_t iteration,
                          pe_dcfr_params_t *out)
{
    pe_dcfr_params_t fixed = pe_dcfr_params_default();

    return pe_dcfr_params_resolve(
        options->schedule == PE_DCFR_SCHEDULE_FIXED ? &fixed : NULL,
        options->schedule, options->horizon,
        iteration == 0u ? 1u : iteration, out);
}

/* Peak resident set size in bytes, or 0 when unavailable. Linux VmHWM
 * excludes the launcher's pre-exec high-water mark. macOS ru_maxrss is bytes. */
static uint64_t peak_rss_bytes(void)
{
#if defined(_WIN32)
    return 0u;
#elif defined(__linux__)
    FILE *status = fopen("/proc/self/status", "r");
    char line[256];
    if (!status) return 0u;
    while (fgets(line, sizeof(line), status))
    {
        if (strncmp(line, "VmHWM:", 6) == 0)
        {
            const char *cursor = line + 6;
            uint64_t kib = 0u;
            fclose(status);
            cursor += strspn(cursor, " \t");
            if (*cursor < '0' || *cursor > '9') return 0u;
            while (*cursor >= '0' && *cursor <= '9')
            {
                uint64_t digit = (uint64_t)(*cursor++ - '0');
                if (kib > (UINT64_MAX - digit) / 10u) return 0u;
                kib = kib * 10u + digit;
            }
            cursor += strspn(cursor, " \t");
            if (strncmp(cursor, "kB", 2) != 0 ||
                (cursor[2] != '\n' && cursor[2] != '\0')) return 0u;
            return kib <= UINT64_MAX / 1024u ? kib * 1024u : 0u;
        }
    }
    fclose(status);
    return 0u;
#else
    struct rusage usage;

    if (getrusage(RUSAGE_SELF, &usage) != 0)
        return 0u;
#if defined(__APPLE__)
    return (uint64_t)usage.ru_maxrss;
#else
    return (uint64_t)usage.ru_maxrss * 1024u;
#endif
#endif
}

static int write_report(const char *path, const options_t *options,
                        const char *board_text, const lane_history_t *history,
                        const pe_plo4_cert_solve_result_t *result,
                        const pe_plo4_river_tree_t *tree,
                        const pe_plo4_weighted_range_t ranges[2],
                        const pe_storage_adaptive_usage_t *usage)
{
    FILE *file = path ? fopen(path, "w") : stdout;
    const pe_metrics_t *metrics = &result->metrics;
    double total_br_seconds = 0.0;
    double last_elapsed_seconds = 0.0;
    double last_solve_seconds = 0.0;
    pe_dcfr_params_t params;
    pe_simd_kernel_t simd_selected;
    char simd_reason[PE_SIMD_KERNEL_REASON_MAX];
    uint64_t params_iteration = 1u;
    uint64_t peak_rss;
    size_t sampled_peak_storage = metrics->storage_memory.storage_bytes;
    char peak_rss_text[32];
    char usage_text[320];
    mask_t report_board = MASK_EMPTY;
    int turn_board;
    size_t index;

    if (!file)
    {
        fprintf(stderr, "pe-plo4-lane-a: cannot write %s\n", path);
        return -1;
    }
    if (usage)
        snprintf(usage_text, sizeof(usage_text),
                 "{\"fixed16_commits\":%llu,\"f32_commits\":%llu,"
                 "\"f64_commits\":%llu,\"f64_fallbacks\":%llu,"
                 "\"controller_bytes\":%llu}",
                 (unsigned long long)usage->fixed16_commits,
                 (unsigned long long)usage->f32_commits,
                 (unsigned long long)usage->f64_commits,
                 (unsigned long long)usage->f64_fallbacks,
                 (unsigned long long)usage->controller_bytes);
    else
        snprintf(usage_text, sizeof(usage_text), "null");
    turn_board = parse_cards(board_text, &report_board) == 0 &&
                 mask_popcount(report_board) == 4;
    for (index = 0u; index < history->count; ++index)
        if (history->items[index].storage_bytes > sampled_peak_storage)
            sampled_peak_storage = history->items[index].storage_bytes;
    if (history->count > 0u)
        params_iteration = history->items[history->count - 1u].iteration;
    else if (result->iterations > 0u)
        params_iteration = result->iterations;
    if (resolve_params(options, params_iteration, &params) != 0)
    {
        fprintf(stderr, "pe-plo4-lane-a: cannot resolve the DCFR parameters\n");
        if (path)
            fclose(file);
        return -1;
    }
    if (pe_simd_kernel_resolve(options->simd_kernel, &simd_selected,
                               simd_reason, sizeof(simd_reason)) != 0)
    {
        fprintf(stderr,
                "pe-plo4-lane-a: SIMD kernel %s unavailable: %s\n",
                pe_simd_kernel_name(options->simd_kernel), simd_reason);
        if (path)
            fclose(file);
        return -1;
    }
    peak_rss = peak_rss_bytes();
    if (peak_rss != 0u)
        snprintf(peak_rss_text, sizeof(peak_rss_text), "%llu",
                 (unsigned long long)peak_rss);
    else
        snprintf(peak_rss_text, sizeof(peak_rss_text), "null");
    for (index = 0u; index < history->count; ++index)
    {
        total_br_seconds += history->items[index].br_seconds;
        last_elapsed_seconds = history->items[index].elapsed_seconds;
        last_solve_seconds = history->items[index].solve_seconds;
    }
    fprintf(file,
            "{\"schema\":\"pe-plo4-lane-a/v6\",\"game\":\"plo4\","
            "\"update_backend\":\"%s\","
            "\"board\":\"%s\",\"pot\":%.17g,\"stack\":%.17g,"
            "\"bet_size\":%.17g,\"big_blind\":%.17g,\"combos\":%zu,"
            "\"first_to_act\":%d,"
            "\"algorithm\":\"%s\",\"algorithm_ablation\":\"%s\","
            "\"dcfr_schedule\":\"%s\","
            "\"dcfr_horizon\":%llu,\"dcfr_params\":{\"iteration\":%llu,"
            "\"alpha\":%.17g,\"beta\":%.17g,\"gamma\":%.17g},"
            "\"precision\":\"%s\",\"precision_error_budget\":%.17g,"
            "\"solver_kernel\":\"%s\",\"solver_precision\":\"%s\","
            "\"cpu_threads\":%d,"
            "\"range_mode\":\"%s\","
            "\"chance\":{\"mode\":\"%s\",\"candidate_outcomes\":%zu,"
            "\"weight_per_candidate\":%.17g,"
            "\"legal_outcomes_per_combo_pair\":%zu,"
            "\"weighting\":\"%s\"},"
            "\"seed\":%llu,\"target_mbb\":%.17g,"
            "\"progress\":{\"iteration\":%llu,\"complete\":%s,"
            "\"target_reached\":%s},"
            "\"metrics\":{\"exploitability_mbb_per_game\":%.17g,"
            "\"exploitability_chips\":%.17g,\"nash_conv\":%.17g,"
            "\"br_mode\":\"%s\",\"guarantee\":\"%s\","
            "\"br_gap\":[%.17g,%.17g],\"measurement_iteration\":%llu,"
            "\"sample_count\":%llu,\"storage_bytes\":%llu,"
            "\"bytes_per_infoset\":%.17g,"
            "\"sampled_peak_storage_bytes\":%llu,"
            "\"storage_peak_scope\":\"exact_br_checkpoints_and_final\","
            "\"full_vector_update_passes\":%llu,"
            "\"full_vector_update_passes_available\":%s,"
            "\"storage_memory\":{\"metadata_bytes\":%llu,"
            "\"staging_bytes\":%llu,\"retained_strategy_bytes\":%llu,"
            "\"allocator_overhead_bytes\":%llu,"
            "\"adaptive_tier_blocks\":{\"fixed16\":%llu,"
            "\"f32\":%llu,\"f64\":%llu},"
            "\"adaptive_promotions\":%llu,\"adaptive_demotions\":%llu,"
            "\"adaptive_usage\":%s,"
            "\"adaptive_max_accumulated_error_bound\":%.17g},"
            "\"infosets\":%llu,\"terminal_value_batches\":%llu,"
            "\"terminal_value_slots\":%llu,"
            "\"terminal_showdown_batches\":%llu},"
            "\"timing\":{\"elapsed_seconds\":%.17g,"
            "\"solve_seconds\":%.17g,\"br_seconds\":%.17g,"
            "\"checkpoints\":%zu},\"peak_rss_bytes\":%s,"
            "\"checkpoints\":",
            options->update_cuda ? "cuda" : "cpu_ref",
            board_text, options->pot, options->stacks[0], options->bet_size,
            options->big_blind, options->combos, options->first_to_act,
            pe_preset_name(options->algorithm),
            pe_experimental_ablation_name(options->ablation),
            pe_dcfr_schedule_name(options->schedule),
            (unsigned long long)options->horizon,
            (unsigned long long)params_iteration,
            params.alpha, params.beta, params.gamma,
            pe_precision_name(options->precision),
            options->precision_error_budget,
            pe_simd_kernel_name(simd_selected),
            pe_simd_kernel_precision(simd_selected),
            1,
            options->range_text[0] ? "explicit"
                                   : (options->range_enumerated ? "enumerated"
                                                                : "sampled"),
            turn_board ? "enumerated" : "not_applicable",
            turn_board ? (size_t)(MODERN_DECK_SIZE - 4u) : 0u,
            turn_board
                ? 1.0 / (double)(MODERN_DECK_SIZE - 4u) : 0.0,
            turn_board ? (size_t)(MODERN_DECK_SIZE - 12u) : 0u,
            turn_board
                ? "uniform over unseen rivers; hole-card overlaps have zero mass and legal runouts are normalized"
                : "no runout on a river board",
            (unsigned long long)options->seed,
            options->target_mbb,
            (unsigned long long)result->iterations,
            result->complete ? "true" : "false",
            result->target_reached ? "true" : "false",
            result->exploitability_mbb_per_game, result->exploitability,
            result->nash_conv, pe_br_mode_name(metrics->br_mode),
            metrics->guarantee == PE_GUARANTEE_NASH ? "nash" : "empirical",
            metrics->br_gap[0], metrics->br_gap[1],
            (unsigned long long)metrics->measurement_iteration,
            (unsigned long long)metrics->sample_count,
            (unsigned long long)metrics->storage_memory.storage_bytes,
            metrics->storage_memory.bytes_per_infoset,
            (unsigned long long)sampled_peak_storage,
            (unsigned long long)metrics->full_vector_update_passes,
            metrics->full_vector_update_passes_available ? "true" : "false",
            (unsigned long long)metrics->storage_memory.metadata_bytes,
            (unsigned long long)metrics->storage_memory.staging_bytes,
            (unsigned long long)metrics->storage_memory.retained_strategy_bytes,
            (unsigned long long)metrics->storage_memory.allocator_overhead_bytes,
            (unsigned long long)metrics->storage_memory.adaptive_fixed16_blocks,
            (unsigned long long)metrics->storage_memory.adaptive_f32_blocks,
            (unsigned long long)metrics->storage_memory.adaptive_f64_blocks,
            (unsigned long long)metrics->storage_memory.adaptive_promotions,
            (unsigned long long)metrics->storage_memory.adaptive_demotions,
            usage_text,
            metrics->storage_memory.adaptive_max_accumulated_error_bound,
            (unsigned long long)metrics->storage_memory.total_infosets,
            (unsigned long long)result->terminal_value_batches,
            (unsigned long long)result->terminal_value_slots,
            (unsigned long long)result->terminal_showdown_batches,
            last_elapsed_seconds, last_solve_seconds, total_br_seconds,
            history->count, peak_rss_text);
    {
        double scale = (double)result->combo_count / result->joint_mass;

        write_checkpoints(file, history, scale, options->big_blind,
                          options->pot);
    }
    fprintf(file, ",\"update_precision\":\"%s\",\"cuda_update_profile\":",
            options->update_cuda ? "float32" : "configured_storage");
    if (metrics->cuda_update_profile_available)
    {
        const pe_cuda_update_profile_t *p = &metrics->cuda_update_profile;
        fprintf(file, "{\"updates\":%llu,\"host_to_device_bytes\":%llu,"
                "\"device_to_host_bytes\":%llu,\"peak_device_bytes\":%llu,"
                "\"host_to_device_ms\":%.17g,\"kernel_ms\":%.17g,"
                "\"device_to_host_ms\":%.17g}",
                (unsigned long long)p->updates, (unsigned long long)p->host_to_device_bytes,
                (unsigned long long)p->device_to_host_bytes, (unsigned long long)p->peak_device_bytes,
                p->host_to_device_ms, p->kernel_ms, p->device_to_host_ms);
    }
    else
        fputs("null", file);
    fprintf(file, ",\"range_hashes\":[\"%s\",\"%s\"]",
            ranges[0].hash, ranges[1].hash);
    if (tree)
    {
        size_t i;
        fprintf(file,
                ",\"tree\":{\"version\":%u,\"hash\":\"%s\","
                "\"nodes\":%zu,\"decisions\":%zu,\"terminals\":%zu,"
                "\"max_actions\":%u,\"bet_fractions\":[",
                (unsigned)tree->version, tree->hash, tree->node_count,
                tree->decision_count, tree->terminal_count,
                (unsigned)tree->max_action_count);
        for (i = 0u; i < tree->config.bet_fraction_count; ++i)
            fprintf(file, "%s%.17g", i ? "," : "",
                    tree->config.bet_fractions[i]);
        fputs("],\"raise_fractions\":[", file);
        for (i = 0u; i < tree->config.raise_fraction_count; ++i)
            fprintf(file, "%s%.17g", i ? "," : "",
                    tree->config.raise_fractions[i]);
        fprintf(file,
                "],\"min_raise\":%.17g,\"rounding_chip\":%.17g,"
                "\"rake_fraction\":%.17g,\"rake_cap\":%.17g,"
                "\"short_all_in\":%s,\"all_in_action\":%s,"
                "\"raise_cap\":%u}",
                tree->config.min_raise, tree->config.rounding_chip,
                tree->config.rake_fraction, tree->config.rake_cap,
                tree->config.short_all_in ? "true" : "false",
                tree->config.all_in_action ? "true" : "false",
                (unsigned)tree->config.raise_cap);
    }
    fputs("}\n", file);
    if (path)
        fclose(file);
    return 0;
}

/* Estimate the same tree and rectangular width passed to the vector solver.
   The cached blocker index has a separate, data-dependent allocation. */
static int lane_preflight(const pe_plo4_river_tree_t *tree,
                          const pe_omaha_range_t ranges[2],
                          const pe_solver_config_t *solver,
                          pe_plo4_blocker_mass_mode_t mass_mode, uint64_t budget, int frozen, int device_available,
                          pe_river_preflight_report_t *report)
{
    pe_execution_plan_t plan;
    uint32_t combos[2];
    if (!tree || ranges[0].count > PE_PLO4_RIVER_RANGE_MAX_COMBOS ||
        ranges[1].count > PE_PLO4_RIVER_RANGE_MAX_COMBOS ||
        pe_plan_resolve(solver, PE_CAP_ALL, &plan, NULL) == PE_VALID_ERROR)
        return -1;
    combos[0] = (uint32_t)ranges[0].count;
    combos[1] = (uint32_t)ranges[1].count;
    return pe_plo4_lane_river_preflight(tree, combos, &plan, budget,
        mass_mode == PE_PLO4_BLOCKER_MASS_CACHED, frozen, device_available, report);
}

static void lane_preflight_print(const pe_river_preflight_report_t *r)
{
    uint64_t span_peak = 0u;
    if (r->plan.host_bytes >= r->plan.storage_bytes &&
        r->plan.host_bytes - r->plan.storage_bytes >= r->plan.scratch_bytes)
        span_peak = r->plan.host_bytes - r->plan.storage_bytes - r->plan.scratch_bytes;
    printf("{\"schema\":\"pe-plo4-lane-a-preflight/v1\",\"model\":\"plo4\","
           "\"street\":\"river\",\"verdict\":\"%s\",\"reason\":\"%s\","
           "\"tree_hash\":\"%s\",\"estimate_hash\":\"%s\",\"nodes\":%zu,\"decisions\":%zu,"
           "\"actions\":%llu,\"slots\":%llu,\"bytes_per_slot\":%u,"
           "\"tree_bytes\":%llu,\"storage_bytes\":%llu,\"scratch_bytes\":%llu,"
           "\"span_peak_bytes\":%llu,"
           "\"thread_scratch_bytes\":%llu,\"profile_bytes\":%llu,"
           "\"terminal_bytes\":%llu,\"host_peak_bytes\":%llu,"
           "\"device_peak_bytes\":%llu,\"checkpoint_bytes\":%llu}\n",
           r->verdict == PE_PREFLIGHT_FITS ? "fits" :
           r->verdict == PE_PREFLIGHT_EXCEEDS ? "exceeds" : "indeterminate",
           r->reason, r->tree_hash, r->estimate_hash, r->nodes, r->decisions,
           (unsigned long long)r->actions, (unsigned long long)r->slots,
           r->plan.bytes_per_slot, (unsigned long long)r->nodes * sizeof(pe_plo4_river_tree_node_t),
           (unsigned long long)r->plan.storage_bytes,
           (unsigned long long)r->plan.scratch_bytes,
           (unsigned long long)span_peak,
           (unsigned long long)r->thread_scratch_bytes,
           (unsigned long long)r->locked_bytes,
           (unsigned long long)r->terminal_bytes,
           (unsigned long long)r->host_peak_bytes,
           (unsigned long long)r->device_peak_bytes,
           (unsigned long long)r->checkpoint_bytes);
}

int main(int argc, char **argv)
{
    options_t options;
    pe_plo4_cert_spec_t spec;
    pe_solver_config_t config = pe_solver_config_default();
    pe_plo4_cert_solve_result_t result;
    pe_storage_adaptive_usage_t adaptive_usage = {0};
    int adaptive_usage_available = 0;
    lane_history_t history = {0};
    pe_plo4_cert_observer_t observer;
    reach_trace_writer_t trace_writer = {0};
    turn_policy_writer_t turn_policy_writer = {0};
    pe_omaha_range_t ranges[2];
    pe_plo4_weighted_range_t weighted[2];
    pe_plo4_weighted_range_t manifest_ranges[2];
    size_t *manifest_source_indices[2] = {NULL, NULL};
    pe_plo4_river_tree_t tree;
    pe_plo4_tree_profile_t profile;
    pe_omaha_combo_t *combos = NULL;
    char *loaded_ranges[2] = {NULL, NULL};
    FILE *trace_file = NULL;
    FILE *turn_policy_file = NULL;
    char *turn_policy_temp_path = NULL;
    int turn_policy_temp_created = 0;
    mask_t board = MASK_EMPTY;
    int tree_built = 0;
    int profile_built = 0;
    int exit_code = 1;
    int arg;

    memset(&options, 0, sizeof(options));
    options.board_text = "Ks9d4c2hTs";
    options.pot = 63.0;
    options.stacks[0] = options.stacks[1] = 68.5;
    options.bet_size = 63.0;
    options.big_blind = 2.0;
    options.combos = 512u;
    options.iterations = 200u;
    options.interval = 20u;
    options.seed = 1u;
    options.algorithm = PE_PRESET_DCFR;
    options.schedule = PE_DCFR_SCHEDULE_FIXED;
    options.horizon = 1000u;
    options.first_to_act = 1;
    options.precision = config.execution.precision;
    options.precision_error_budget = config.execution.precision_error_budget;
    options.simd_kernel = config.execution.simd_kernel;
    options.short_all_in = 1;
    memset(weighted, 0, sizeof(weighted));
    memset(&profile, 0, sizeof(profile));
    memset(&profile, 0, sizeof(profile));
    memset(manifest_ranges, 0, sizeof(manifest_ranges));
    memset(&tree, 0, sizeof(tree));

    arg = 1;
    while (arg < argc)
    {
        const char *name = argv[arg];
        const char *value = arg + 1 < argc ? argv[arg + 1] : NULL;

        if (strcmp(name, "--help") == 0 || strcmp(name, "-h") == 0)
        {
            usage(argv[0]);
            return 0;
        }
        if (strcmp(name, "--list-simd-kernels") == 0)
        {
            pe_simd_kernel_probe_t probe;
            pe_simd_kernel_t kernels[3] =
                {PE_SIMD_KERNEL_NEON, PE_SIMD_KERNEL_AVX2,
                 PE_SIMD_KERNEL_AVX512};
            size_t index;
            if (pe_simd_kernel_probe(&probe) != 0)
                return 1;
            printf("{\"selected\":\"%s\",\"precision\":\"%s\","
                   "\"kernels\":{\"scalar\":{\"available\":true,"
                   "\"reason\":\"\"}",
                   pe_simd_kernel_name(probe.selected), probe.precision);
            for (index = 0u; index < 3u; ++index)
            {
                char reason[PE_SIMD_KERNEL_REASON_MAX] = "";
                int available = pe_simd_kernel_available(
                    kernels[index], reason, sizeof(reason));
                printf(",\"%s\":{\"available\":%s,\"reason\":\"%s\"}",
                       pe_simd_kernel_name(kernels[index]),
                       available ? "true" : "false", reason);
            }
            printf("}}\n");
            return 0;
        }
        if (strcmp(name, "--all-in") == 0)
        {
            options.all_in_action = 1;
            ++arg;
            continue;
        }
        if (strcmp(name, "--preflight-only") == 0)
        {
            options.preflight_only = 1;
            ++arg;
            continue;
        }
        if (strcmp(name, "--preflight-profile") == 0)
        {
            options.preflight_profile = 1;
            ++arg;
            continue;
        }
        if (strcmp(name, "--no-short-all-in") == 0)
        {
            options.short_all_in = 0;
            ++arg;
            continue;
        }
        if (strcmp(name, "--board") == 0 && value)
            options.board_text = value;
        else if (strcmp(name, "--output") == 0 && value)
            options.output = value;
        else if (strcmp(name, "--reach-trace") == 0 && value)
            options.reach_trace_output = value;
        else if (strcmp(name, "--turn-policy-export") == 0 && value)
            options.turn_policy_export = value;
        else if (strcmp(name, "--pot") == 0 && value)
        {
            if (parse_double(value, &options.pot) != 0)
                return 2;
        }
        else if (strcmp(name, "--invested") == 0 && value)
        {
            if (parse_double(value, &options.invested[0]) != 0)
                return 2;
            options.invested[1] = options.invested[0];
        }
        else if (strcmp(name, "--stack") == 0 && value)
        {
            if (parse_double(value, &options.stacks[0]) != 0)
                return 2;
            options.stacks[1] = options.stacks[0];
        }
        else if (strcmp(name, "--bet-size") == 0 && value)
        {
            if (parse_double(value, &options.bet_size) != 0)
                return 2;
        }
        else if (strcmp(name, "--big-blind") == 0 && value)
        {
            if (parse_double(value, &options.big_blind) != 0)
                return 2;
        }
        else if (strcmp(name, "--target-mbb") == 0 && value)
        {
            if (parse_double(value, &options.target_mbb) != 0)
                return 2;
        }
        else if (strcmp(name, "--combos") == 0 && value)
        {
            uint64_t combos_value;
            if (parse_u64(value, &combos_value) != 0 ||
                combos_value == 0u || combos_value > PE_LANE_A_MAX_COMBOS)
                return 2;
            options.combos = (size_t)combos_value;
        }
        else if (strcmp(name, "--iterations") == 0 && value)
        {
            if (parse_u64(value, &options.iterations) != 0)
                return 2;
        }
        else if (strcmp(name, "--exploitability-interval") == 0 && value)
        {
            if (parse_u64(value, &options.interval) != 0)
                return 2;
        }
        else if (strcmp(name, "--seed") == 0 && value)
        {
            if (parse_u64(value, &options.seed) != 0)
                return 2;
        }
        else if (strcmp(name, "--dcfr-horizon") == 0 && value)
        {
            if (parse_u64(value, &options.horizon) != 0 ||
                options.horizon == 0u)
                return 2;
        }
        else if (strcmp(name, "--first-to-act") == 0 && value)
        {
            uint64_t seat;
            if (parse_u64(value, &seat) != 0 || seat > 1u)
                return 2;
            options.first_to_act = (int)seat;
        }
        else if (strcmp(name, "--dcfr-schedule") == 0 && value)
        {
            if (pe_dcfr_schedule_parse(value, &options.schedule) != 0)
                return 2;
        }
        else if (strcmp(name, "--algorithm") == 0 && value)
        {
            options.algorithm = pe_preset_from_name(value);
            if (options.algorithm == PE_PRESET_COUNT)
                return 2;
        }
        else if (strcmp(name, "--precision") == 0 && value)
        {
            options.precision = pe_precision_from_name(value);
            if (options.precision == PE_PREC_COUNT)
                return 2;
        }
        else if (strcmp(name, "--update-backend") == 0 && value)
        {
            if (strcmp(value, "cpu") == 0)
                options.update_cuda = 0;
            else if (strcmp(value, "cuda") == 0)
                options.update_cuda = 1;
            else
                return 2;
        }
        else if (strcmp(name, "--precision-error-budget") == 0 && value)
        {
            if (parse_double(value, &options.precision_error_budget) != 0 ||
                !(options.precision_error_budget > 0.0))
                return 2;
        }
        else if (strcmp(name, "--simd-kernel") == 0 && value)
        {
            if (pe_simd_kernel_parse(value, &options.simd_kernel) != 0)
                return 2;
        }
        else if (strcmp(name, "--training-priors") == 0 && value)
        {
            if (strcmp(value, "weighted") == 0) options.legacy_unweighted_training = 0;
            else if (strcmp(value, "legacy-unweighted") == 0) options.legacy_unweighted_training = 1;
            else return 2;
        }
        else if (strcmp(name, "--blocker-mass") == 0 && value)
        {
            if (strcmp(value, "cached") == 0)
                options.blocker_mass_mode = PE_PLO4_BLOCKER_MASS_CACHED;
            else if (strcmp(value, "legacy") == 0)
                options.blocker_mass_mode = PE_PLO4_BLOCKER_MASS_LEGACY;
            else
                return 2;
        }
        else if (strcmp(name, "--ablation") == 0 && value)
        {
            options.ablation = pe_experimental_ablation_from_name(value);
            if (options.ablation == PE_EXPERIMENTAL_ABLATION_COUNT)
                return 2;
        }
        else if (strcmp(name, "--range0") == 0 && value)
            options.range_text[0] = value;
        else if (strcmp(name, "--range1") == 0 && value)
            options.range_text[1] = value;
        else if (strcmp(name, "--tree-manifest") == 0 && value)
            options.manifest_output = value;
        else if (strcmp(name, "--preflight-host-bytes") == 0 && value)
        {
            if (parse_u64(value, &options.preflight_host_bytes) != 0 ||
                options.preflight_host_bytes == 0u)
                return 2;
            options.preflight_budget_set = 1;
        }
        else if (strcmp(name, "--frozen-strategy") == 0 && value)
            options.frozen_output = value;
        else if (strcmp(name, "--bet-fractions") == 0 && value)
        {
            if (parse_fraction_list(value, options.bet_fractions,
                                    &options.bet_fraction_count) != 0)
                return 2;
            options.tree_mode = 1;
        }
        else if (strcmp(name, "--raise-fractions") == 0 && value)
        {
            if (strcmp(value, "none") == 0)
                options.raise_fraction_count = 0u;
            else if (parse_fraction_list(value, options.raise_fractions,
                                         &options.raise_fraction_count) != 0)
                return 2;
            options.raise_fractions_set = 1;
            options.tree_mode = 1;
        }
        else if (strcmp(name, "--min-raise") == 0 && value)
        {
            if (parse_double(value, &options.min_raise) != 0 ||
                !(options.min_raise > 0.0))
                return 2;
        }
        else if (strcmp(name, "--rounding") == 0 && value)
        {
            if (parse_double(value, &options.rounding_chip) != 0 ||
                !(options.rounding_chip >= 0.0))
                return 2;
        }
        else if (strcmp(name, "--rake-fraction") == 0 && value)
        {
            if (parse_double(value, &options.rake_fraction) != 0 ||
                !(options.rake_fraction >= 0.0) ||
                options.rake_fraction > 1.0)
                return 2;
        }
        else if (strcmp(name, "--rake-cap") == 0 && value)
        {
            if (parse_double(value, &options.rake_cap) != 0 ||
                !(options.rake_cap >= 0.0))
                return 2;
        }
        else if (strcmp(name, "--raise-cap") == 0 && value)
        {
            uint64_t cap;
            if (parse_u64(value, &cap) != 0 || cap > 10000u)
                return 2;
            options.raise_cap = (uint32_t)cap;
        }
        else if (strcmp(name, "--tree-version") == 0 && value)
        {
            uint64_t version;
            if (parse_u64(value, &version) != 0 ||
                version != PE_PLO4_RIVER_TREE_VERSION)
                return 2;
        }
        else
        {
            usage(argv[0]);
            return 2;
        }
        /* Every accepted option takes one value. */
        arg += 2;
    }

    {
        pe_simd_kernel_t selected;
        char reason[PE_SIMD_KERNEL_REASON_MAX];
        if (pe_simd_kernel_resolve(options.simd_kernel, &selected, reason,
                                   sizeof(reason)) != 0)
        {
            fprintf(stderr,
                    "pe-plo4-lane-a: SIMD kernel %s unavailable: %s\n",
                    pe_simd_kernel_name(options.simd_kernel), reason);
            return 2;
        }
    }

    if ((options.range_text[0] != NULL) != (options.range_text[1] != NULL))
    {
        fprintf(stderr,
                "pe-plo4-lane-a: --range0 and --range1 must be given together\n");
        return 2;
    }
    if (options.tree_mode && !options.raise_fractions_set)
    {
        size_t i;
        options.raise_fraction_count = options.bet_fraction_count;
        for (i = 0u; i < options.raise_fraction_count; ++i)
            options.raise_fractions[i] = options.bet_fractions[i];
    }
    if (options.manifest_output && !options.tree_mode)
    {
        fprintf(stderr,
                "pe-plo4-lane-a: --tree-manifest requires --bet-fractions\n");
        return 2;
    }
    if (options.frozen_output && !options.tree_mode)
    {
        fprintf(stderr,
                "pe-plo4-lane-a: --frozen-strategy requires --bet-fractions\n");
        return 2;
    }
    if (options.frozen_output && !options.range_text[0])
    {
        fprintf(stderr,
                "pe-plo4-lane-a: --frozen-strategy requires explicit\n"
                "--range0 and --range1 declarations\n");
        return 2;
    }
    if (parse_cards(options.board_text, &board) != 0 ||
        (mask_popcount(board) != 4 && mask_popcount(board) != 5))
    {
        fprintf(stderr,
                "pe-plo4-lane-a: board must hold four turn or five river cards\n");
        return 2;
    }
    if (options.tree_mode && mask_popcount(board) != 5)
    {
        fprintf(stderr,
                "pe-plo4-lane-a: the multi-size tree requires a river board\n");
        return 2;
    }
    if (options.preflight_profile && !options.preflight_only)
    {
        fprintf(stderr, "pe-plo4-lane-a: --preflight-profile requires --preflight-only\n");
        return 2;
    }
    if ((options.preflight_only || options.preflight_budget_set) && !options.tree_mode)
    {
        fprintf(stderr, "pe-plo4-lane-a: preflight requires a versioned river tree\n");
        return 2;
    }
    if (options.preflight_only && (options.output || options.manifest_output ||
        options.turn_policy_export || options.reach_trace_output))
    {
        fprintf(stderr, "pe-plo4-lane-a: preflight-only cannot write solve artifacts\n");
        return 2;
    }
    if (options.turn_policy_export && mask_popcount(board) != 4)
    {
        fprintf(stderr,
                "pe-plo4-lane-a: --turn-policy-export requires a four-card turn board\n");
        return 2;
    }
    if (options.turn_policy_export && options.tree_mode)
    {
        fprintf(stderr,
                "pe-plo4-lane-a: --turn-policy-export supports only the fixed-bet turn game\n");
        return 2;
    }
    if (options.reach_trace_output && mask_popcount(board) != 5)
    {
        fprintf(stderr,
                "pe-plo4-lane-a: --reach-trace requires a five-card river board\n");
        return 2;
    }
    /* Allocated after the argument checks that return directly. */
    if (options.turn_policy_export)
    {
        turn_policy_temp_path = lane_turn_policy_temp_path(
            options.turn_policy_export);
        if (!turn_policy_temp_path)
        {
            fprintf(stderr, "pe-plo4-lane-a: cannot allocate turn policy path\n");
            return 1;
        }
        if ((options.output && strcmp(options.output, options.turn_policy_export) == 0) ||
            (options.manifest_output && strcmp(options.manifest_output, options.turn_policy_export) == 0) ||
            (options.frozen_output && strcmp(options.frozen_output, options.turn_policy_export) == 0) ||
            (options.reach_trace_output && strcmp(options.reach_trace_output, options.turn_policy_export) == 0) ||
            (options.output && strcmp(options.output, turn_policy_temp_path) == 0))
        {
            fprintf(stderr, "pe-plo4-lane-a: turn policy output paths must be distinct\n");
            free(turn_policy_temp_path);
            return 2;
        }
    }

    if (options.range_text[0])
    {
        size_t i;
        for (i = 0u; i < 2u; ++i)
        {
            if (options.range_text[i] &&
                options.range_text[i][0] == '@')
            {
                loaded_ranges[i] = read_text_arg(options.range_text[i] + 1);
                if (!loaded_ranges[i])
                {
                    fprintf(stderr,
                            "pe-plo4-lane-a: cannot read range file %s\n",
                            options.range_text[i] + 1);
                    exit_code = 2;
                    goto cleanup;
                }
                options.range_text[i] = loaded_ranges[i];
            }
            if (pe_plo4_weighted_range_parse(options.range_text[i], board,
                                             &weighted[i]) != 0)
            {
                fprintf(stderr,
                        "pe-plo4-lane-a: invalid --range%zu explicit range\n",
                        i);
                exit_code = 2;
                goto cleanup;
            }
            ranges[i].combos = weighted[i].combos;
            ranges[i].count = weighted[i].count;
        }
        options.combos = ranges[0].count > ranges[1].count
                             ? ranges[0].count
                             : ranges[1].count;
        options.range_enumerated = 0;
    }
    else
    {
        if (options.combos > pe_omaha_combo_count(board, 4u))
        {
            fprintf(stderr, "pe-plo4-lane-a: --combos exceeds the legal hands\n");
            exit_code = 2;
            goto cleanup;
        }
        options.range_enumerated =
            options.combos == pe_omaha_combo_count(board, 4u);
        combos = (pe_omaha_combo_t *)calloc(options.combos, sizeof(*combos));
        if (!combos || enumerate_hands(board, options.combos, options.seed,
                                       combos) != 0)
        {
            fprintf(stderr, "pe-plo4-lane-a: range generation failed\n");
            exit_code = 1;
            goto cleanup;
        }
        ranges[0].combos = combos;
        ranges[0].count = options.combos;
        ranges[1].combos = combos;
        ranges[1].count = options.combos;
    }
    {
        size_t i;
        for (i = 0u; i < 2u; ++i)
        {
            if (lane_range_view(
                    &ranges[i], &manifest_ranges[i],
                    options.turn_policy_export ? &manifest_source_indices[i]
                                               : NULL) != 0)
            {
                fprintf(stderr, "pe-plo4-lane-a: range summary failed\n");
                exit_code = 1;
                goto cleanup;
            }
        }
    }

    if (options.turn_policy_export)
    {
        turn_policy_file = lane_open_turn_policy_temp(turn_policy_temp_path);
        if (!turn_policy_file)
        {
            fprintf(stderr, "pe-plo4-lane-a: cannot write turn policy %s\n",
                    options.turn_policy_export);
            exit_code = 1;
            goto cleanup;
        }
        turn_policy_temp_created = 1;
        fprintf(turn_policy_file,
                "{\"schema\":\"pe-plo4-turn-average-policy-rows/v1\","
                "\"producer_status\":\"native_solver_export\","
                "\"combo_order_contract\":\"canonical_numeric_mask_index/v1\","
                "\"scope\":\"fixed_bet_turn_state_check_bet_fold_call\","
                "\"board\":\"");
        /* parse_cards() accepts separators, including a tab that a JSON
           string cannot hold: emit the card characters only. */
        for (const char *c = options.board_text; *c != '\0'; ++c)
            if (*c != ' ' && *c != ',' && *c != '\t')
                fputc(*c, turn_policy_file);
        fprintf(turn_policy_file,
                "\",\"pot\":%.17g,\"bet_size\":%.17g,"
                "\"invested\":[%.17g,%.17g],\"stacks\":[%.17g,%.17g],"
                "\"big_blind\":%.17g,\"first_to_act\":%d,"
                "\"chance_semantics\":\"uniform_legal_river_per_compatible_hand_pair\","
                "\"algorithm\":\"%s\","
                "\"solver_seed\":%llu,\"iteration_budget\":%llu,"
                "\"ranges\":[",
                options.pot, options.bet_size,
                options.invested[0], options.invested[1], options.stacks[0],
                options.stacks[1], options.big_blind, options.first_to_act,
                pe_preset_name(options.algorithm),
                (unsigned long long)options.seed,
                (unsigned long long)options.iterations);
        for (size_t seat = 0u; seat < 2u; ++seat)
        {
            if (seat != 0u)
                fputc(',', turn_policy_file);
            fprintf(turn_policy_file,
                    "{\"seat\":%zu,\"hash\":\"%s\",\"combos\":[",
                    seat, manifest_ranges[seat].hash);
            for (size_t combo = 0u; combo < manifest_ranges[seat].count;
                 ++combo)
            {
                if (combo != 0u)
                    fputc(',', turn_policy_file);
                fprintf(turn_policy_file,
                        "{\"cards_mask\":\"0x%016llx\",\"weight\":%.17g}",
                        (unsigned long long)manifest_ranges[seat].combos[combo].cards,
                        manifest_ranges[seat].combos[combo].weight);
            }
            fputs("]}", turn_policy_file);
        }
        fputs("],\"rows\":[", turn_policy_file);
        turn_policy_writer.file = turn_policy_file;
        turn_policy_writer.first_row = 1;
        turn_policy_writer.combo_source_index[0] = manifest_source_indices[0];
        turn_policy_writer.combo_source_index[1] = manifest_source_indices[1];
    }

    memset(&spec, 0, sizeof(spec));
    spec.board = board;
    spec.ranges = ranges;
    spec.pot = options.pot;
    spec.invested[0] = options.invested[0];
    spec.invested[1] = options.invested[1];
    spec.stacks[0] = options.stacks[0];
    spec.stacks[1] = options.stacks[1];
    spec.bet_size = options.bet_size;
    spec.big_blind = options.big_blind;
    spec.first_to_act = (uint8_t)options.first_to_act;
    spec.blocker_mass_mode = options.blocker_mass_mode;

    config.algorithm.preset = options.algorithm;
    config.algorithm.experimental_ablation = options.ablation;
    config.algorithm.dcfr_schedule = options.schedule;
    config.algorithm.dcfr_schedule_horizon = options.horizon;
    config.max_iterations = options.iterations;
    config.exploitability_interval = options.interval;
    config.target_exploitability_mbb = options.target_mbb;
    config.seed = options.seed;
    config.execution.precision = options.precision;
    config.execution.precision_error_budget = options.precision_error_budget;
    config.execution.simd_kernel = options.simd_kernel;
    if (options.update_cuda)
    {
        pe_runtime_capabilities_t runtime;
        if (pe_runtime_probe(&runtime) != 0 ||
            !runtime.backends[PE_COMPUTE_CUDA].validated ||
            !(runtime.backends[PE_COMPUTE_CUDA].capabilities & PE_CAP_GPU_REGRET_UPDATE))
        {
            fprintf(stderr, "pe-plo4-lane-a: CUDA update backend unavailable or parity validation failed\n");
            goto cleanup;
        }
        config.execution.stages.update = PE_COMPUTE_CUDA;
        config.profile_cuda_updates = 1;
    }
    if (options.preflight_budget_set)
        config.execution.max_ram_bytes = options.preflight_host_bytes;

    if (options.tree_mode)
    {
        pe_plo4_river_tree_config_t tree_config;
        size_t i;

        pe_plo4_river_tree_config_default(&tree_config);
        tree_config.version = PE_PLO4_RIVER_TREE_VERSION;
        tree_config.pot = options.pot;
        tree_config.invested[0] = options.invested[0];
        tree_config.invested[1] = options.invested[1];
        tree_config.stacks[0] = options.stacks[0];
        tree_config.stacks[1] = options.stacks[1];
        tree_config.big_blind = options.big_blind;
        tree_config.first_to_act = (uint8_t)options.first_to_act;
        tree_config.rake_fraction = options.rake_fraction;
        tree_config.rake_cap = options.rake_cap;
        tree_config.bet_fraction_count = options.bet_fraction_count;
        for (i = 0u; i < options.bet_fraction_count; ++i)
            tree_config.bet_fractions[i] = options.bet_fractions[i];
        tree_config.raise_fraction_count = options.raise_fraction_count;
        for (i = 0u; i < options.raise_fraction_count; ++i)
            tree_config.raise_fractions[i] = options.raise_fractions[i];
        tree_config.min_raise = options.min_raise > 0.0
                                    ? options.min_raise
                                    : options.big_blind;
        tree_config.pot_limit = 1;
        tree_config.rounding_chip = options.rounding_chip;
        tree_config.all_in_action = (uint8_t)options.all_in_action;
        tree_config.short_all_in = (uint8_t)options.short_all_in;
        tree_config.raise_cap = options.raise_cap;
        if (pe_plo4_river_tree_build(&tree_config, &tree) != 0)
        {
            fprintf(stderr,
                    "pe-plo4-lane-a: invalid or unsupported tree declaration\n");
            exit_code = 2;
            goto cleanup;
        }
        tree_built = 1;
        spec.tree = &tree;
        if (options.preflight_only || options.preflight_budget_set)
        {
            pe_river_preflight_report_t report;
            if (lane_preflight(&tree, ranges, &config, options.blocker_mass_mode,
                               options.preflight_host_bytes,
                               options.frozen_output != NULL || options.preflight_profile, options.update_cuda, &report) != 0)
            {
                fprintf(stderr, "pe-plo4-lane-a: cannot resolve preflight plan\n");
                exit_code = 3;
                goto cleanup;
            }
            if (options.preflight_only)
                lane_preflight_print(&report);
            if (report.verdict != PE_PREFLIGHT_FITS)
            {
                if (!options.preflight_only)
                    fprintf(stderr, "pe-plo4-lane-a: preflight refused: %s\n", report.reason);
                exit_code = report.verdict == PE_PREFLIGHT_EXCEEDS ? 2 : 3;
                goto cleanup;
            }
            if (options.preflight_only)
            {
                exit_code = 0;
                goto cleanup;
            }
        }
    }

    if (options.manifest_output)
    {
        FILE *manifest = fopen(options.manifest_output, "w");
        int manifest_status;
        if (!manifest)
        {
            fprintf(stderr, "pe-plo4-lane-a: cannot write manifest %s\n",
                    options.manifest_output);
            exit_code = 1;
            goto cleanup;
        }
        manifest_status = pe_plo4_river_tree_manifest_write(
            manifest, &tree, manifest_ranges, board);
        if (fclose(manifest) != 0)
            manifest_status = -1;
        if (manifest_status != 0)
        {
            fprintf(stderr, "pe-plo4-lane-a: tree manifest write failed\n");
            exit_code = 1;
            goto cleanup;
        }
    }

    history.schedule = options.schedule;
    history.horizon = options.horizon;
    memset(&observer, 0, sizeof(observer));
    observer.on_checkpoint = lane_history_add;
    observer.user = &history;
    if (options.reach_trace_output)
    {
        trace_file = fopen(options.reach_trace_output, "w");
        if (!trace_file)
        {
            fprintf(stderr, "pe-plo4-lane-a: cannot write reach trace %s\n",
                    options.reach_trace_output);
            exit_code = 1;
            goto cleanup;
        }
        trace_writer.file = trace_file;
        trace_writer.board_text = options.board_text;
        trace_writer.algorithm_name = pe_preset_name(options.algorithm);
        trace_writer.schedule_name = pe_dcfr_schedule_name(options.schedule);
        trace_writer.combo_count = options.combos;
        trace_writer.seed = options.seed;
        trace_writer.horizon = options.horizon;
        observer.on_showdown_reach = lane_reach_trace;
        observer.showdown_reach_user = &trace_writer;
    }
    if (options.legacy_unweighted_training &&
        (!options.frozen_output || options.precision == PE_PREC_ADAPTIVE))
    {
        fprintf(stderr, "Legacy unweighted training requires a non-adaptive frozen profile export\n");
        exit_code = 2;
        goto cleanup;
    }
    if (options.frozen_output)
    {
        pe_solver_status_t solve_status;
        if (options.legacy_unweighted_training)
            solve_status = pe_plo4_cert_solve_observed_tree_profile_legacy_unweighted(
                &spec, &config, &observer, &weighted[0], board, &profile, &result);
        else if (options.precision == PE_PREC_ADAPTIVE)
        {
            solve_status = pe_plo4_cert_solve_observed_tree_profile_usage(
                &spec, &config, &observer, &weighted[0], board, &profile,
                &result, &adaptive_usage);
            adaptive_usage_available = solve_status == PE_SOLVER_OK;
        }
        else
            solve_status = pe_plo4_cert_solve_observed_tree_profile(
                &spec, &config, &observer, &weighted[0], board, &profile, &result);
        if (solve_status != PE_SOLVER_OK)
        {
            fprintf(stderr,
                    "pe-plo4-lane-a: solve or frozen profile failed\n");
            exit_code = 1;
            goto cleanup;
        }
        profile_built = 1;
    }
    else if ((turn_policy_file
                  ? pe_plo4_cert_solve_observed_turn_strategy(
                        &spec, &config, &observer, lane_turn_policy_row,
                        &turn_policy_writer, &result)
                  : pe_plo4_cert_solve_observed(
                        &spec, &config, &observer, &result)) != PE_SOLVER_OK)
    {
        fprintf(stderr, "pe-plo4-lane-a: solve failed\n");
        exit_code = 1;
        goto cleanup;
    }
    if (turn_policy_file)
    {
        fprintf(turn_policy_file,
                "],\"solver_progress\":{\"iterations\":%llu,"
                "\"complete\":%s,\"target_reached\":%s}}\n",
                (unsigned long long)result.iterations,
                result.complete ? "true" : "false",
                result.target_reached ? "true" : "false");
        /* fclose() can succeed after an earlier write failed. */
        int stream_failed = ferror(turn_policy_file);

        if (fclose(turn_policy_file) != 0 || stream_failed ||
            turn_policy_writer.failed)
        {
            turn_policy_file = NULL;
            fprintf(stderr, "pe-plo4-lane-a: turn policy export failed\n");
            exit_code = 1;
            goto cleanup;
        }
        turn_policy_file = NULL;
    }
    if (trace_file)
    {
        if (fclose(trace_file) != 0)
            trace_writer.failed = 1;
        trace_file = NULL;
    }
    if (trace_writer.failed)
    {
        fprintf(stderr, "pe-plo4-lane-a: reach trace write failed\n");
        exit_code = 1;
        goto cleanup;
    }
    if (history.failed)
    {
        fprintf(stderr, "pe-plo4-lane-a: checkpoint allocation failed\n");
        exit_code = 1;
        goto cleanup;
    }
    if (options.frozen_output)
    {
        FILE *frozen = fopen(options.frozen_output, "w");
        int frozen_status = -1;
        if (frozen)
        {
            frozen_status = pe_plo4_tree_profile_write(frozen, &profile);
            if (fclose(frozen) != 0)
                frozen_status = -1;
        }
        if (frozen_status != 0)
        {
            fprintf(stderr,
                    "pe-plo4-lane-a: frozen strategy write failed\n");
            exit_code = 1;
            goto cleanup;
        }
    }
    if (write_report(options.output, &options, options.board_text, &history,
                     &result, tree_built ? &tree : NULL,
                     manifest_ranges, adaptive_usage_available ? &adaptive_usage : NULL) != 0)
    {
        exit_code = 1;
        goto cleanup;
    }
    if (turn_policy_temp_path &&
        lane_publish_turn_policy(turn_policy_temp_path,
                                 options.turn_policy_export) != 0)
    {
        fprintf(stderr, "pe-plo4-lane-a: turn policy publication failed\n");
        exit_code = 1;
        goto cleanup;
    }
    exit_code = 0;

cleanup:
    if (trace_file)
        fclose(trace_file);
    if (turn_policy_file)
        fclose(turn_policy_file);
    if (turn_policy_temp_created && exit_code != 0)
        (void)remove(turn_policy_temp_path);
    free(turn_policy_temp_path);
    free(history.items);
    free(combos);
    free(loaded_ranges[0]);
    free(loaded_ranges[1]);
    pe_plo4_weighted_range_free(&weighted[0]);
    pe_plo4_weighted_range_free(&weighted[1]);
    pe_plo4_weighted_range_free(&manifest_ranges[0]);
    pe_plo4_weighted_range_free(&manifest_ranges[1]);
    free(manifest_source_indices[0]);
    free(manifest_source_indices[1]);
    if (profile_built)
        pe_plo4_tree_profile_free(&profile);
    if (tree_built)
        pe_plo4_river_tree_free(&tree);
    return exit_code;
}
