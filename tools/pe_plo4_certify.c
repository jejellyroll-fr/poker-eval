/*
 * pe-plo4-certify - heads-up PLO4 river exploitability certificate (issue 283).
 *
 * Builds the declared river tree, measures a deterministic fixed strategy
 * through pe_plo4_cert_evaluate(), and prints one JSON document on stdout
 * (schema pe-plo4-certification/v1).  Nothing is sampled: the tool either
 * publishes an exact certificate or labels the measurement not_certified with
 * the reason.
 *
 * Ranges are generated deterministically.  A full range (C(47,4) = 178,365
 * hands) is enumerated in lexicographic card order; a partial one is sampled
 * without replacement, weighted uniformly unless --weighted is given.
 * The strategy is uniform or a deterministic per-combo mix, so a run of the
 * tool is reproducible without a strategy file.
 */

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/core/time_compat.h>
#include <poker_eval/solver/pe_omaha_deals.h>
#include <poker_eval/solver/pe_plo4_certification.h>
#include <poker_eval/solver/pe_plo4_tree_profile.h>
#include <poker_eval/solver/pe_solver_plan.h>
#include <poker_eval/solver/pe_runtime.h>

#include "plo4_profile_json.h"

#include <float.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if !defined(_WIN32)
#include <sys/resource.h>
#endif

#define PE_CERTIFY_DEFAULT_COMBOS 64u
/* C(47, 4): every legal four-card hand on a five-card river board. */
#define PE_CERTIFY_MAX_COMBOS 178365u
#define PE_CERTIFY_DEFAULT_ITERATIONS 64u

static void print_json_string(FILE *out, const char *text)
{
    const unsigned char *cursor = (const unsigned char *)text;

    if (!cursor)
        return;
    for (; *cursor; ++cursor)
    {
        switch (*cursor)
        {
        case '"': fputs("\\\"", out); break;
        case '\\': fputs("\\\\", out); break;
        case '\b': fputs("\\b", out); break;
        case '\f': fputs("\\f", out); break;
        case '\n': fputs("\\n", out); break;
        case '\r': fputs("\\r", out); break;
        case '\t': fputs("\\t", out); break;
        default:
            if (*cursor < 0x20u)
                fprintf(out, "\\u%04x", (unsigned)*cursor);
            else
                fputc((int)*cursor, out);
            break;
        }
    }
}

typedef struct
{
    const char *board_text;
    double pot;
    double invested[2];
    double stacks[2];
    double bet_size;
    double big_blind;
    size_t combos;
    uint32_t max_iterations;
    int weighted;
    int mixed_strategy;
    int delta_sweep;
    int solve;
    int solve_delta_sweep;
    int probe_metrics;
    int independent_br;
    int include_frozen_policy;
    int board_given;
    int update_cuda;
    int update_backend_given;
    const char *tree_manifest;
    const char *strategy_path;
    const char *range_text[2];
    pe_algorithm_preset_t preset;
} options_t;

static void fail(const char *message)
{
    fprintf(stderr, "pe-plo4-certify: %s\n", message);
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

static void board_text(mask_t board, char out[16])
{
    static const char ranks[] = "23456789TJQKA";
    static const char suits[] = "cdhs";
    size_t at = 0u;
    int rank;
    int suit;

    for (rank = 0; rank < 13; ++rank)
        for (suit = 0; suit < 4; ++suit)
        {
            int card = MODERN_MAKE_CARD(rank, suit);

            if (mask_is_set(board, card))
            {
                out[at++] = ranks[rank];
                out[at++] = suits[suit];
            }
        }
    out[at] = '\0';
}

static int parse_double(const char *text, double *out)
{
    char *end = NULL;
    double value;

    if (!text || !out)
        return -1;
    value = strtod(text, &end);
    if (*end != '\0' || !(value <= DBL_MAX && value >= -DBL_MAX))
        return -1;
    *out = value;
    return 0;
}

static int parse_size(const char *text, size_t *out)
{
    char *end = NULL;
    unsigned long value;

    if (!text || !out)
        return -1;
    value = strtoul(text, &end, 10);
    if (*end != '\0' || value == 0ul)
        return -1;
    *out = (size_t)value;
    return 0;
}

static int parse_iterations(const char *text, uint32_t *out)
{
    size_t value;

    if (parse_size(text, &value) != 0 || value > 100000u)
        return -1;
    *out = (uint32_t)value;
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

/* Every legal four-card hand, in lexicographic card order.  Only valid when
 * `count` is the whole C(live, 4) space, which is the full-range case. */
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

/* Deterministic sample of distinct four-card hands off the board.  A
 * lexicographic prefix would put nearly all combos on the same low cards and
 * leave the ranges with no legal pair at all, so a partial range samples
 * instead.  The open-addressing set keeps the duplicate check linear per
 * draw; scanning the hands produced so far would be quadratic and unusable
 * for ranges in the hundreds of thousands. */
static int sample_hands(mask_t board, size_t count, pe_omaha_combo_t *out)
{
    int live[MODERN_DECK_SIZE];
    size_t live_count = live_cards(board, live);
    size_t capacity = 16u;
    size_t produced = 0u;
    uint64_t state = 0x5eed2026u;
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
        /* Hash the hand rather than drawing again: the sampled sequence stays
           the one the documented example was produced with. */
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

static int enumerate_hands(mask_t board, size_t count, pe_omaha_combo_t *out)
{
    int live[MODERN_DECK_SIZE];
    size_t live_count = live_cards(board, live);

    if (count == pe_omaha_combo_count(board, 4u))
    {
        enumerate_all_hands(live, live_count, out);
        return 0;
    }
    return sample_hands(board, count, out);
}

static int cert_strategy(void *user, uint16_t infoset, uint16_t action,
                         pe_value_vec_t *out)
{
    const int *mixed = (const int *)user;
    size_t combo;

    if (!mixed || !out || action >= PE_PLO4_CERT_ACTION_COUNT)
        return -1;
    for (combo = 0u; combo < out->n; ++combo)
    {
        double open =
            *mixed
                ? 0.15 + 0.7 * (double)((infoset * 13u + combo * 5u) % 7u) / 6.0
                : 0.5;
        out->v[combo] = action == 0u ? open : 1.0 - open;
    }
    return 0;
}

typedef struct
{
    double *probabilities;
    size_t width;
    unsigned seen;
} frozen_policy_t;

static int capture_frozen_policy(const pe_plo4_cert_average_strategy_row_t *row,
                                 void *user)
{
    frozen_policy_t *policy = (frozen_policy_t *)user;
    size_t key, combo;
    if (!row || !policy || !policy->probabilities || row->infoset_key >= 4u ||
        row->action_count != 2u || row->combo_count != policy->width ||
        !row->action_probabilities || !row->combo_present)
        return -1;
    key = (size_t)row->infoset_key;
    if (policy->seen & (1u << key)) return -1;
    for (combo = 0u; combo < policy->width; ++combo)
    {
        double a = row->action_probabilities[combo];
        double b = row->action_probabilities[policy->width + combo];
        /* Missing storage rows have no learned policy. Match the solver's
           uniform fallback and retain that behavior in the frozen profile. */
        if (!row->combo_present[combo]) a = b = 0.5;
        if (!(a >= 0.0 && b >= 0.0 && a <= 1.0 && b <= 1.0) ||
            a + b < 1.0 - 1e-8 || a + b > 1.0 + 1e-8)
            return -1;
        policy->probabilities[(2u*key)*policy->width + combo] = a;
        policy->probabilities[(2u*key+1u)*policy->width + combo] = b;
    }
    policy->seen |= 1u << key;
    return 0;
}

static int frozen_strategy(void *user, uint16_t key, uint16_t action,
                           pe_value_vec_t *out)
{
    const frozen_policy_t *policy = (const frozen_policy_t *)user;
    size_t combo;
    if (!policy || !policy->probabilities || policy->seen != 15u ||
        key >= 4u || action >= 2u || !out || !out->v ||
        out->n != policy->width) return -1;
    for (combo = 0u; combo < out->n; ++combo)
        out->v[combo] = policy->probabilities[(2u*key+action)*policy->width + combo];
    return 0;
}

static double monotonic_seconds(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return -1.0;
    return (double)now.tv_sec + (double)now.tv_nsec / 1e9;
}

static const char *path_name(pe_showdown_path_t path)
{
    switch (path)
    {
    case PE_SHOWDOWN_PATH_SORTED: return "sorted";
    case PE_SHOWDOWN_PATH_PAIRWISE: return "pairwise";
    case PE_SHOWDOWN_PATH_MULTIWAY: return "multiway";
    case PE_SHOWDOWN_PATH_PLO4: return "plo4";
    case PE_SHOWDOWN_PATH_PLO_WIDE: return "plo_wide";
    case PE_SHOWDOWN_PATH_NONE:
    default: return "enumeration";
    }
}

static void print_value(const char *name, const double values[2],
                        double big_blind)
{
    printf("  \"%s\": {\"chips\": [%.17g, %.17g], "
           "\"bb\": [%.17g, %.17g], \"mbb_per_game\": [%.17g, %.17g]},\n",
           name, values[0], values[1], values[0] / big_blind,
           values[1] / big_blind, values[0] / big_blind * 1000.0,
           values[1] / big_blind * 1000.0);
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
            "  --board TEXT         five-card board, e.g. Ks9d4c2hTs\n"
            "  --pot CHIPS          pot at the root (default 63)\n"
            "  --invested CHIPS     both players' prior investment (default 31.5)\n"
            "  --stack CHIPS        remaining stack per player (default 40)\n"
            "  --bet-size CHIPS     the single bet size (default: the stack)\n"
            "  --big-blind CHIPS    unit for bb/mbb (default 2)\n"
            "  --combos N           combos per range up to 178365 (default 64)\n"
            "  --max-iterations N   BR convergence budget (default 64)\n"
            "  --strategy MODE      uniform or mixed (default uniform)\n"
            "  --tree-manifest PATH  certify a frozen multi-size tree profile\n"
            "  --frozen-strategy PATH  frozen pe-plo4-frozen-strategy/v1 profile\n"
            "  --range0 TEXT|@PATH explicit weighted range, or a text file\n"
            "  --range1 TEXT|@PATH explicit weighted range for player 1\n"
            "  --delta-sweep        use the non-certified incremental reach path\n"
            "  --probe-metrics      include runtime fields for issue probes\n"
            "  --update-backend cpu|cuda  select the solve update backend (default cpu)\n"
            "  --solve              run the configured CFR solver instead of BR\n"
            "  --solve-delta-sweep  solve with incremental terminal updates\n"
            "  --independent-br     freeze a solve and evaluate with the PLO4 certifier\n"
            "  --include-frozen-policy  include bounded policy and cards in JSON (requires --independent-br)\n"
            "  --preset NAME        cfr_plus, dcfr, or hs_pcfr_plus_30\n"
            "  --weighted           give the generated range a deterministic\n"
            "                       weight pattern instead of uniform weight\n"
            "  --help\n"
            "\n"
            "Prints pe-plo4-certification/v1 JSON, or a solver-trace schema "
            "for --solve / --solve-delta-sweep.\n"
            "Schema reference: docs/cfr/guides/plo4_river_certification.md\n",
            program);
}

static int usage_error(const char *program)
{
    usage(program);
    return 2;
}

/* Peak resident set in bytes, or zero when the platform does not expose it. */
static uint64_t peak_rss_bytes(void)
{
#if defined(_WIN32)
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

static int supported_preset(pe_algorithm_preset_t preset)
{
    return preset == PE_PRESET_CFR_PLUS || preset == PE_PRESET_DCFR ||
           preset == PE_PRESET_HS_PCFR_PLUS_30;
}

static void print_delta_sweep_json(
    const pe_plo4_cert_delta_metrics_t metrics[2], uint32_t combo_count)
{
    uint8_t player;

    printf("  \"delta_sweep\": [\n");
    for (player = 0u; player < 2u; ++player)
    {
        const pe_plo4_cert_delta_metrics_t *entry = &metrics[player];
        double mean_changed_fraction =
            combo_count > 0u && entry->update_count > 0u
                ? (double)entry->changed_opponents_total /
                      ((double)combo_count * (double)entry->update_count)
                : 0.0;

        printf("    {\"player\": %u, \"updates\": %llu, "
               "\"rebuilds\": %llu, \"changed_opponents_total\": %llu, "
               "\"mean_changed_fraction\": %.17g, "
               "\"compatible_pairs_total\": %llu, "
               "\"changed_opponents_last_update\": %llu, "
               "\"compatible_pairs_last_update\": %llu, "
               "\"incremental_fraction_threshold\": %.17g, "
               "\"resident_bytes\": %llu, "
               "\"peak_transient_bytes\": %llu, "
               "\"max_share_error_bound\": %.17g, "
               "\"max_mass_error_bound\": %.17g}%s\n",
               (unsigned)player, (unsigned long long)entry->update_count,
               (unsigned long long)entry->rebuild_count,
               (unsigned long long)entry->changed_opponents_total,
               mean_changed_fraction,
               (unsigned long long)entry->compatible_pairs_total,
               (unsigned long long)entry->changed_opponents_last_update,
               (unsigned long long)entry->compatible_pairs_last_update,
               entry->incremental_fraction_threshold,
               (unsigned long long)entry->resident_bytes,
               (unsigned long long)entry->peak_transient_bytes,
               entry->max_share_error_bound, entry->max_mass_error_bound,
               player == 0u ? "," : "");
    }
    printf("  ],\n");
}

static int run_tree_certification_mode(const options_t *options)
{
    plo4_loaded_tree_t loaded;
    pe_plo4_weighted_range_t weighted[2];
    pe_plo4_tree_profile_t profile;
    pe_plo4_cert_result_t result;
    pe_best_response_vector_config_t config;
    pe_solver_status_t status;
    mask_t board;
    char board_buffer[16];
    size_t i;

    memset(&loaded, 0, sizeof(loaded));
    memset(weighted, 0, sizeof(weighted));
    memset(&profile, 0, sizeof(profile));
    if (!options->tree_manifest || !options->strategy_path ||
        !options->range_text[0] || !options->range_text[1])
    {
        fail("tree certification requires --tree-manifest,\n"
             "--frozen-strategy, --range0 and --range1");
        return 2;
    }
    if (options->solve || options->delta_sweep || options->solve_delta_sweep ||
        options->weighted)
    {
        fail("tree certification does not combine with generated-range "
             "or solve options");
        return 2;
    }
    if (!plo4_json_load_tree_manifest(options->tree_manifest, &loaded))
    {
        fail("invalid or incompatible tree manifest");
        return 2;
    }
    board = loaded.board;
    if (options->board_given)
    {
        mask_t explicit_board = MASK_EMPTY;
        if (parse_cards(options->board_text, &explicit_board) != 0 ||
            mask_popcount(explicit_board) != 5 ||
            explicit_board != board)
        {
            fail("board does not match the tree manifest");
            plo4_loaded_tree_release(&loaded);
            return 2;
        }
    }
    for (i = 0u; i < 2u; ++i)
    {
        if (pe_plo4_weighted_range_parse(options->range_text[i], board,
                                         &weighted[i]) != 0)
        {
            fail("invalid explicit range for tree certification");
            goto invalid;
        }
        if (strcmp(weighted[i].hash, loaded.range_hash[i]) != 0 ||
            weighted[i].count != loaded.declared_combos[i] ||
            weighted[i].live_count != loaded.live_combos[i] ||
            !plo4_json_close(weighted[i].declared_weight_sum,
                             loaded.declared_weight_sum[i]) ||
            !plo4_json_close(weighted[i].positive_weight_sum,
                             loaded.positive_weight_sum[i]))
        {
            fail("ranges do not match the tree manifest");
            goto invalid;
        }
    }
    if (!plo4_json_load_profile(options->strategy_path, &loaded.tree,
                                weighted, board, &profile))
    {
        fail("invalid or incompatible frozen strategy profile");
        goto invalid;
    }

    config = pe_best_response_vector_config_default();
    config.max_iterations = options->max_iterations;
    status = pe_plo4_cert_evaluate_tree_profile(
        &loaded.tree, weighted, board, &profile, &config, &result);
    if (status != PE_SOLVER_OK)
    {
        fprintf(stderr,
                "pe-plo4-certify: tree profile evaluation failed with status %d\n",
                (int)status);
        pe_plo4_tree_profile_free(&profile);
        goto invalid;
    }

    board_text(board, board_buffer);
    printf("{\n");
    printf("  \"schema\": \"pe-plo4-tree-certification/v1\",\n");
    printf("  \"generated_by\": \"pe-plo4-certify\",\n");
    printf("  \"issue\": 632,\n");
    printf("  \"tree_hash\": \"%s\",\n", loaded.tree.hash);
    printf("  \"strategy_hash\": \"%s\",\n", profile.hash);
    printf("  \"range_hashes\": [\"%s\", \"%s\"],\n",
           weighted[0].hash, weighted[1].hash);
    printf("  \"board\": \"%s\",\n", board_buffer);
    printf("  \"game_scope\": \"%s\",\n", result.game_scope);
    printf("  \"mode\": \"%s\",\n", result.mode);
    printf("  \"guarantee\": \"%s\",\n", result.guarantee);
    printf("  \"verdict\": \"%s\",\n",
           pe_plo4_cert_verdict_name(result.verdict));
    printf("  \"reason\": \"%s\",\n",
           pe_plo4_cert_reason_name(result.reason));
    printf("  \"converged\": %s,\n", result.converged ? "true" : "false");
    printf("  \"averaging\": \"%s\",\n", profile.averaging);
    printf("  \"quantization\": \"%s\",\n", profile.quantization);
    printf("  \"combo_width\": %zu,\n", profile.combo_width);
    printf("  \"combos\": {\"declared\": [%zu, %zu], \"width\": %u, "
           "\"live\": [%zu, %zu], \"joint_mass\": %.17g},\n",
           weighted[0].count, weighted[1].count,
           (unsigned)result.combo_count, result.live_combos[0],
           result.live_combos[1], result.joint_mass);
    printf("  \"br_iterations\": [%u, %u],\n",
           result.br_iterations[0], result.br_iterations[1]);
    print_value("policy_value", result.policy_value, result.big_blind);
    print_value("br_value", result.br_value, result.big_blind);
    print_value("br_gap", result.br_gap, result.big_blind);
    printf("  \"nashconv\": {\"chips\": %.17g, \"bb\": %.17g, "
           "\"mbb_per_game\": %.17g},\n",
           result.nashconv, result.nashconv / result.big_blind,
           result.nashconv / result.big_blind * 1000.0);
    printf("  \"exploitability\": {\"chips\": %.17g, \"bb\": %.17g, "
           "\"mbb_per_game\": %.17g, \"percent_of_reference_pot\": %.17g},\n",
           result.exploitability, result.exploitability / result.big_blind,
           result.exploitability_mbb_per_game,
           result.exploitability_pct_of_pot);
    printf("  \"normalization\": {\"unit\": \"chips per hand under the "
           "declared joint range prior\", \"initial_pot_reference\": %.17g, "
           "\"nashconv\": \"unilateral gap 0 + unilateral gap 1\", "
           "\"exploitability\": \"NashConv / 2 for two-player zero-sum\"},\n",
           result.pot_reference);
    printf("  \"exactness_scope\": {\"kind\": \"exact_exhaustive_declared_tree"
           "_and_legal_deals\", \"br_mode\": \"exact_best_response\", "
           "\"all_legal_deviations\": true, \"zero_reach_rows_required\": "
           "true, \"certification_cost\": {\"br_iterations\": [%u, %u], "
           "\"decision_nodes\": %zu, \"terminal_nodes\": %zu, "
           "\"combo_width\": %zu}},\n",
           result.br_iterations[0], result.br_iterations[1],
           loaded.tree.decision_count, loaded.tree.terminal_count,
           profile.combo_width);
    fputs("  \"input\": {\"tree_manifest\": \"", stdout);
    print_json_string(stdout, options->tree_manifest);
    fputs("\", \"frozen_strategy\": \"", stdout);
    print_json_string(stdout, options->strategy_path);
    printf("\", \"max_iterations\": %u}\n", options->max_iterations);
    printf("}\n");
    pe_plo4_tree_profile_free(&profile);
    plo4_loaded_tree_release(&loaded);
    pe_plo4_weighted_range_free(&weighted[0]);
    pe_plo4_weighted_range_free(&weighted[1]);
    return result.verdict == PE_PLO4_CERT_VERDICT_CERTIFIED ? 0 : 1;

invalid:
    plo4_loaded_tree_release(&loaded);
    pe_plo4_weighted_range_free(&weighted[0]);
    pe_plo4_weighted_range_free(&weighted[1]);
    return 2;
}

int main(int argc, char **argv)
{
    options_t options;
    pe_omaha_combo_t *combos = NULL;
    pe_omaha_range_t ranges[2];
    pe_plo4_cert_spec_t spec;
    pe_plo4_cert_result_t result;
    pe_plo4_cert_solve_result_t solve_result;
    pe_plo4_cert_delta_solve_result_t delta_solve_result;
    pe_best_response_vector_config_t config;
    pe_solver_config_t solver_config;
    pe_solver_status_t status;
    mask_t board = MASK_EMPTY;
    size_t index;
    int arg;
    int exit_code = 1;
    char board_buffer[16];
    uint64_t peak_rss = 0u;

    memset(&options, 0, sizeof(options));
    options.board_text = "Ks9d4c2hTs";
    options.pot = 63.0;
    options.invested[0] = 31.5;
    options.invested[1] = 31.5;
    options.stacks[0] = 40.0;
    options.stacks[1] = 40.0;
    options.bet_size = 0.0;
    options.big_blind = 2.0;
    options.combos = PE_CERTIFY_DEFAULT_COMBOS;
    options.max_iterations = PE_CERTIFY_DEFAULT_ITERATIONS;
    options.preset = PE_PRESET_CFR_PLUS;

    for (arg = 1; arg < argc; ++arg)
    {
        const char *name = argv[arg];
        const char *value = arg + 1 < argc ? argv[arg + 1] : NULL;

        if (strcmp(name, "--help") == 0 || strcmp(name, "-h") == 0)
        {
            usage(argv[0]);
            return 0;
        }
        if (strcmp(name, "--weighted") == 0)
        {
            options.weighted = 1;
            continue;
        }
        if (strcmp(name, "--delta-sweep") == 0)
        {
            options.delta_sweep = 1;
            continue;
        }
        if (strcmp(name, "--probe-metrics") == 0)
        {
            options.probe_metrics = 1;
            continue;
        }
        if (strcmp(name, "--independent-br") == 0)
        {
            options.independent_br = 1;
            continue;
        }
        if (strcmp(name, "--include-frozen-policy") == 0)
        {
            options.include_frozen_policy = 1;
            continue;
        }
        if (strcmp(name, "--solve") == 0)
        {
            options.solve = 1;
            continue;
        }
        if (strcmp(name, "--solve-delta-sweep") == 0)
        {
            options.solve = 1;
            options.solve_delta_sweep = 1;
            continue;
        }
        if (!value)
            return usage_error(argv[0]);
        if (strcmp(name, "--board") == 0)
        {
            options.board_text = value;
            options.board_given = 1;
        }
        else if (strcmp(name, "--tree-manifest") == 0)
            options.tree_manifest = value;
        else if (strcmp(name, "--frozen-strategy") == 0)
            options.strategy_path = value;
        else if (strcmp(name, "--range0") == 0)
            options.range_text[0] = value;
        else if (strcmp(name, "--range1") == 0)
            options.range_text[1] = value;
        else if (strcmp(name, "--pot") == 0)
        {
            if (parse_double(value, &options.pot) != 0)
                return usage_error(argv[0]);
        }
        else if (strcmp(name, "--invested") == 0)
        {
            if (parse_double(value, &options.invested[0]) != 0)
                return usage_error(argv[0]);
            options.invested[1] = options.invested[0];
        }
        else if (strcmp(name, "--stack") == 0)
        {
            if (parse_double(value, &options.stacks[0]) != 0)
                return usage_error(argv[0]);
            options.stacks[1] = options.stacks[0];
        }
        else if (strcmp(name, "--bet-size") == 0)
        {
            if (parse_double(value, &options.bet_size) != 0)
                return usage_error(argv[0]);
        }
        else if (strcmp(name, "--big-blind") == 0)
        {
            if (parse_double(value, &options.big_blind) != 0)
                return usage_error(argv[0]);
        }
        else if (strcmp(name, "--combos") == 0)
        {
            if (parse_size(value, &options.combos) != 0 ||
                options.combos > PE_CERTIFY_MAX_COMBOS)
                return usage_error(argv[0]);
        }
        else if (strcmp(name, "--max-iterations") == 0)
        {
            if (parse_iterations(value, &options.max_iterations) != 0)
                return usage_error(argv[0]);
        }
        else if (strcmp(name, "--strategy") == 0)
        {
            if (strcmp(value, "uniform") == 0)
                options.mixed_strategy = 0;
            else if (strcmp(value, "mixed") == 0)
                options.mixed_strategy = 1;
            else
                return usage_error(argv[0]);
        }
        else if (strcmp(name, "--update-backend") == 0)
        {
            options.update_backend_given = 1;
            if (strcmp(value, "cpu") == 0)
                options.update_cuda = 0;
            else if (strcmp(value, "cuda") == 0)
                options.update_cuda = 1;
            else
                return usage_error(argv[0]);
        }
        else if (strcmp(name, "--preset") == 0)
        {
            options.preset = pe_preset_from_name(value);
            if (!supported_preset(options.preset))
                return usage_error(argv[0]);
        }
        else
            return usage_error(argv[0]);
        ++arg;
    }

    if (options.update_backend_given && !options.solve)
    {
        fail("--update-backend requires --solve");
        return 2;
    }
    if (options.independent_br && (!options.solve || options.tree_manifest ||
        options.strategy_path || options.range_text[0] || options.range_text[1]))
        return usage_error(argv[0]);
    if (options.include_frozen_policy && (!options.independent_br || options.combos > 128u))
    {
        fail("--include-frozen-policy requires --independent-br and at most 128 combos");
        return 2;
    }

    if (options.tree_manifest || options.strategy_path ||
        options.range_text[0] || options.range_text[1])
    {
        char *loaded_ranges[2] = {NULL, NULL};
        int tree_exit;
        size_t range_index;

        for (range_index = 0u; range_index < 2u; ++range_index)
        {
            if (options.range_text[range_index] &&
                options.range_text[range_index][0] == '@')
            {
                loaded_ranges[range_index] = read_text_arg(
                    options.range_text[range_index] + 1);
                if (!loaded_ranges[range_index])
                {
                    fail("cannot read explicit range file");
                    free(loaded_ranges[0]);
                    return 2;
                }
                options.range_text[range_index] =
                    loaded_ranges[range_index];
            }
        }
        tree_exit = run_tree_certification_mode(&options);
        free(loaded_ranges[0]);
        free(loaded_ranges[1]);
        return tree_exit;
    }

    if (parse_cards(options.board_text, &board) != 0 ||
        mask_popcount(board) != 5)
    {
        fail("board must hold five distinct cards");
        return 2;
    }
    if (options.bet_size < 0.0)
    {
        fail("--bet-size must not be negative");
        return 2;
    }
    if (!(options.bet_size > 0.0))
        options.bet_size = options.stacks[0] < options.stacks[1]
                               ? options.stacks[0]
                               : options.stacks[1];

    if (options.combos > pe_omaha_combo_count(board, 4u))
    {
        fail("--combos exceeds the number of legal four-card hands");
        return 2;
    }
    combos = (pe_omaha_combo_t *)calloc(options.combos, sizeof(*combos));
    if (!combos)
    {
        fail("allocation failed");
        return 1;
    }
    if (enumerate_hands(board, options.combos, combos) != 0)
    {
        fail("allocation failed");
        free(combos);
        return 1;
    }
    if (options.weighted)
        for (index = 3u; index < options.combos; index += 5u)
            combos[index].weight = 0.25;

    ranges[0].combos = combos;
    ranges[0].count = options.combos;
    ranges[1].combos = combos;
    ranges[1].count = options.combos;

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
    spec.strategy = cert_strategy;
    spec.strategy_user = &options.mixed_strategy;

    if (options.solve)
    {
        const pe_plo4_cert_solve_result_t *measured;
        const pe_plo4_cert_delta_metrics_t *delta_metrics = NULL;
        pe_plo4_cert_solve_timing_t timing = {0};
        int delta_used = 0;
        frozen_policy_t frozen = {NULL, 0u, 0u};
        pe_plo4_cert_result_t independent;
        double independent_seconds = 0.0;

        if (options.update_cuda)
        {
            pe_runtime_capabilities_t runtime;
            if (options.preset == PE_PRESET_PCFR_PLUS ||
                options.preset == PE_PRESET_HS_PCFR_PLUS_15 ||
                options.preset == PE_PRESET_HS_PCFR_PLUS_30 ||
                options.preset == PE_PRESET_PDCFR_PLUS)
            {
                fail("CUDA update backend does not support predictive regret presets");
                goto cleanup;
            }
            if (pe_runtime_probe(&runtime) != 0 ||
                !runtime.backends[PE_COMPUTE_CUDA].validated ||
                !(runtime.backends[PE_COMPUTE_CUDA].capabilities & PE_CAP_GPU_REGRET_UPDATE))
            {
                fail("CUDA update backend unavailable or parity validation failed");
                goto cleanup;
            }
        }
        solver_config = pe_solver_config_default();
        solver_config.execution.stages.update = options.update_cuda ? PE_COMPUTE_CUDA : PE_COMPUTE_CPU_REF;
        solver_config.algorithm.preset = options.preset;
        solver_config.max_iterations = options.max_iterations;
        solver_config.execution.big_blind = spec.big_blind;
        solver_config.br_mode = PE_BR_EXACT;
        solver_config.exploitability_interval = options.max_iterations;
        if (options.independent_br)
        {
            double started;
            frozen.width = options.combos;
            frozen.probabilities = (double *)calloc(8u * frozen.width, sizeof(double));
            if (!frozen.probabilities) { fail("policy allocation failed"); goto cleanup; }
            status = pe_plo4_cert_solve_timed_export(&spec, &solver_config,
                options.solve_delta_sweep, capture_frozen_policy, &frozen,
                &delta_solve_result, &timing);
            measured = &delta_solve_result.solve;
            delta_used = delta_solve_result.delta_sweep_used;
            if (delta_used) delta_metrics = delta_solve_result.delta_sweep;
            if (status == PE_SOLVER_OK && frozen.seen == 15u)
            {
                spec.strategy = frozen_strategy;
                spec.strategy_user = &frozen;
                started = monotonic_seconds();
                status = pe_plo4_cert_evaluate(&spec, NULL, &independent);
                independent_seconds = monotonic_seconds() - started;
                if (started < 0.0 || independent_seconds < 0.0)
                    status = PE_SOLVER_ERR_EXECUTION;
            }
            else if (status == PE_SOLVER_OK) status = PE_SOLVER_ERR_EXECUTION;
        }
        else if (options.probe_metrics)
        {
            status = pe_plo4_cert_solve_timed(&spec, &solver_config,
                options.solve_delta_sweep, &delta_solve_result, &timing);
            measured = &delta_solve_result.solve;
            delta_used = delta_solve_result.delta_sweep_used;
            if (delta_used)
                delta_metrics = delta_solve_result.delta_sweep;
        }
        else if (options.solve_delta_sweep)
        {
            status = pe_plo4_cert_solve_with_delta_sweep(
                &spec, &solver_config, &delta_solve_result);
            measured = &delta_solve_result.solve;
            delta_used = delta_solve_result.delta_sweep_used;
            delta_metrics = delta_solve_result.delta_sweep;
        }
        else
        {
            status = pe_plo4_cert_solve(&spec, &solver_config,
                                        &solve_result);
            measured = &solve_result;
        }
        if (status != PE_SOLVER_OK)
        {
            free(frozen.probabilities);
            fprintf(stderr, "pe-plo4-certify: CFR solve failed with status %d\n",
                    (int)status);
            goto cleanup;
        }

        board_text(board, board_buffer);
        peak_rss = options.probe_metrics ? peak_rss_bytes() : 0u;
        printf("{\n");
        printf("  \"schema\": \"pe-plo4-certification-cfr%s/v1\",\n",
               options.solve_delta_sweep ? "-delta" : "");
        printf("  \"issue\": 354,\n");
        printf("  \"reach_trace_source\": \"configured CFR solver terminal opponent reaches\",\n");
        printf("  \"update_backend\": \"%s\",\n", options.update_cuda ? "cuda" : "cpu_ref");
        printf("  \"algorithm_preset\": \"%s\",\n",
               pe_preset_name(options.preset));
        printf("  \"board\": \"%s\",\n", board_buffer);
        printf("  \"combos_per_range\": %zu,\n", options.combos);
        printf("  \"iterations\": %llu,\n",
               (unsigned long long)measured->iterations);
        printf("  \"complete\": %s,\n",
               measured->complete ? "true" : "false");
        printf("  \"target_reached\": %s,\n",
               measured->target_reached ? "true" : "false");
        printf("  \"exploitability_mbb_per_game\": %.17g,\n",
               measured->exploitability_mbb_per_game);
        printf("  \"terminal_value_batches\": %llu,\n",
               (unsigned long long)measured->terminal_value_batches);
        printf("  \"terminal_showdown_batches\": %llu,\n",
               (unsigned long long)measured->terminal_showdown_batches);
        if (options.probe_metrics)
        {
            printf("  \"solve_seconds\": %.17g,\n", timing.solve_seconds);
            printf("  \"best_response_seconds\": %.17g,\n", timing.best_response_seconds);
            printf("  \"seed\": null,\n");
            printf("  \"precision\": \"%s\",\n",
                   options.update_cuda ? "cpu-f64/cuda-update-f32" : "float64");
            printf("  \"public_infosets\": %u,\n", (unsigned)PE_PLO4_CERT_INFOSET_COUNT);
            printf("  \"stopping_reason\": \"%s\",\n",
                   measured->target_reached ? "target_reached" :
                   measured->iterations == options.max_iterations ? "iteration_limit" :
                   "solver_stopped");
            if (peak_rss != 0u)
                printf("  \"peak_rss_bytes\": %llu,\n",
                       (unsigned long long)peak_rss);
            else
                printf("  \"peak_rss_bytes\": null,\n");
        }
        printf("  \"delta_sweep_used\": %s,\n",
               delta_used ? "true" : "false");
        if (delta_used)
            print_delta_sweep_json(delta_metrics,
                                   (uint32_t)measured->combo_count);
        printf("  \"solver_path\": \"%s\",\n",
               delta_used ? "delta_sweep_experimental" : "exact_sweep");
        printf("  \"exploitability_measurement\": \"exact_post_solve_best_response\",\n");
        if (options.independent_br)
            printf("  \"independent_br\": {\"verdict\": \"%s\", "
                   "\"converged\": %s, \"exploitability_mbb_per_game\": %.17g, "
                   "\"seconds\": %.17g},\n",
                   pe_plo4_cert_verdict_name(independent.verdict),
                   independent.converged ? "true" : "false",
                   independent.exploitability_mbb_per_game, independent_seconds);
        if (options.include_frozen_policy)
        {
            printf("  \"frozen_policy\": {\"schema\": \"pe-fixed-bet-policy/v1\", "
                   "\"pot\": %.17g, \"bet\": %.17g, \"big_blind\": %.17g, \"hands\": [",
                   spec.pot, spec.bet_size, spec.big_blind);
            for (index = 0u; index < options.combos; ++index)
                printf("%s{\"mask\": %llu, \"weight\": %.17g}", index ? "," : "",
                       (unsigned long long)combos[index].cards, combos[index].weight);
            printf("], \"action1_by_infoset\": [");
            for (size_t key = 0u; key < 4u; ++key)
            {
                printf("%s[", key ? "," : "");
                for (index = 0u; index < options.combos; ++index)
                    printf("%s%.17g", index ? "," : "",
                           frozen.probabilities[(2u*key+1u)*frozen.width+index]);
                printf("]");
            }
            printf("]},\n");
        }
        free(frozen.probabilities);
        printf("  \"certification\": \"not_claimed\"\n");
        printf("}\n");
        exit_code = 0;
        goto cleanup;
    }

    config = pe_best_response_vector_config_default();
    config.max_iterations = options.max_iterations;
    status = options.delta_sweep
                 ? pe_plo4_cert_evaluate_with_delta_sweep(
                       &spec, &config, &result)
                 : pe_plo4_cert_evaluate(&spec, &config, &result);
    if (status != PE_SOLVER_OK)
    {
        fprintf(stderr, "pe-plo4-certify: evaluation failed with status %d\n",
                (int)status);
        goto cleanup;
    }

    board_text(board, board_buffer);
    if (options.probe_metrics)
        peak_rss = peak_rss_bytes();
    printf("{\n");
    printf("  \"schema\": \"%s\",\n",
           options.delta_sweep ? "pe-plo4-certification-delta/v1"
                               : "pe-plo4-certification/v1");
    printf("  \"generated_by\": \"pe-plo4-certify\",\n");
    printf("  \"issue\": 283,\n");
    if (options.delta_sweep)
    {
        printf("  \"related_issues\": [354],\n");
        printf("  \"reach_trace_source\": \"best-response fixed-point "
               "opponent reaches; not a CFR+ / DCFR / HS30 solve\",\n");
    }
    printf("  \"board\": \"%s\",\n", board_buffer);
    printf("  \"game_scope\": \"%s\",\n", result.game_scope);
    printf("  \"mode\": \"%s\",\n", result.mode);
    printf("  \"guarantee\": \"%s\",\n", result.guarantee);
    printf("  \"verdict\": \"%s\",\n",
           pe_plo4_cert_verdict_name(result.verdict));
    printf("  \"reason\": \"%s\",\n",
           pe_plo4_cert_reason_name(result.reason));
    printf("  \"converged\": %s,\n", result.converged ? "true" : "false");
    if (options.probe_metrics)
    {
        if (peak_rss != 0u)
            printf("  \"peak_rss_bytes\": %llu,\n",
                   (unsigned long long)peak_rss);
        else
            printf("  \"peak_rss_bytes\": null,\n");
    }
    printf("  \"sampled\": false,\n");
    printf("  \"showdown_path\": \"%s\",\n",
           path_name(result.showdown_path));
    printf("  \"rake\": 0,\n");
    printf("  \"pot_reference\": %.17g,\n", result.pot_reference);
    printf("  \"big_blind\": %.17g,\n", result.big_blind);
    printf("  \"combos\": {\"declared\": [%zu, %zu], \"width\": %u, "
           "\"live\": [%zu, %zu], \"joint_mass\": %.17g},\n",
           ranges[0].count, ranges[1].count, (unsigned)result.combo_count,
           result.live_combos[0], result.live_combos[1],
           result.joint_mass);
    printf("  \"br_iterations\": [%u, %u],\n",
           result.br_iterations[0], result.br_iterations[1]);
    if (options.probe_metrics || options.delta_sweep)
        printf("  \"delta_sweep_used\": %s,\n",
               result.delta_sweep_used ? "true" : "false");
    if (result.delta_sweep_used)
    {
        uint8_t player;

        printf("  \"delta_sweep\": [\n");
        for (player = 0u; player < 2u; ++player)
        {
            const pe_plo4_cert_delta_metrics_t *metrics =
                &result.delta_sweep[player];
            double mean_changed_fraction =
                result.combo_count > 0u && metrics->update_count > 0u
                    ? (double)metrics->changed_opponents_total /
                          ((double)result.combo_count *
                           (double)metrics->update_count)
                    : 0.0;

            printf("    {\"player\": %u, \"updates\": %llu, "
                   "\"rebuilds\": %llu, \"changed_opponents_total\": %llu, "
                   "\"mean_changed_fraction\": %.17g, "
                   "\"compatible_pairs_total\": %llu, "
                   "\"changed_opponents_last_update\": %llu, "
                   "\"compatible_pairs_last_update\": %llu, "
                   "\"incremental_fraction_threshold\": %.17g, "
                   "\"resident_bytes\": %llu, "
                   "\"peak_transient_bytes\": %llu, "
                   "\"max_share_error_bound\": %.17g, "
                   "\"max_mass_error_bound\": %.17g}%s\n",
                   (unsigned)player,
                   (unsigned long long)metrics->update_count,
                   (unsigned long long)metrics->rebuild_count,
                   (unsigned long long)metrics->changed_opponents_total,
                   mean_changed_fraction,
                   (unsigned long long)metrics->compatible_pairs_total,
                   (unsigned long long)metrics->changed_opponents_last_update,
                   (unsigned long long)metrics->compatible_pairs_last_update,
                   metrics->incremental_fraction_threshold,
                   (unsigned long long)metrics->resident_bytes,
                   (unsigned long long)metrics->peak_transient_bytes,
                   metrics->max_share_error_bound,
                   metrics->max_mass_error_bound,
                   player + 1u < 2u ? "," : "");
        }
        printf("  ],\n");
    }
    print_value("policy_value", result.policy_value, result.big_blind);
    print_value("br_value", result.br_value, result.big_blind);
    print_value("br_gap", result.br_gap, result.big_blind);
    printf("  \"nashconv\": {\"chips\": %.17g, \"bb\": %.17g, "
           "\"mbb_per_game\": %.17g},\n",
           result.nashconv, result.nashconv / result.big_blind,
           result.nashconv / result.big_blind * 1000.0);
    printf("  \"exploitability\": {\"chips\": %.17g, \"bb\": %.17g, "
           "\"mbb_per_game\": %.17g, \"percent_of_reference_pot\": %.17g},\n",
           result.exploitability, result.exploitability / result.big_blind,
           result.exploitability_mbb_per_game,
           result.exploitability_pct_of_pot);
    printf("  \"input\": {\"pot\": %.17g, \"invested\": [%.17g, %.17g], "
           "\"stacks\": [%.17g, %.17g], \"bet_size\": %.17g, "
           "\"strategy\": \"%s\", \"weighted\": %s, "
           "\"max_iterations\": %u}\n",
           options.pot, options.invested[0], options.invested[1],
           options.stacks[0], options.stacks[1], options.bet_size,
           options.mixed_strategy ? "mixed" : "uniform",
           options.weighted ? "true" : "false", options.max_iterations);
    printf("}\n");
    exit_code = 0;

cleanup:
    free(combos);
    return exit_code;
}
