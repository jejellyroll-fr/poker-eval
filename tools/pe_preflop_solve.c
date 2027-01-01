/* pe_preflop_solve.c - product-facing Lane B preflop solver driver.
 *
 * This is the first complete vertical slice of the scalable preflop lane:
 * ranges are parsed once, private hands are sampled with card removal, the
 * sampled deal enters a real betting state, and called terminals are settled
 * by deterministic Monte-Carlo showdown.  Hold'em and PLO4/PLO5/PLO6 are
 * supported for two to six players.
 */

#include <poker_eval/core/enumdefs.h>
#include <poker_eval/core/pthread_compat.h>
#include <poker_eval/range.h>
#include <poker_eval/engine/solvers/cfr/mpf_tree.h>
#include <poker_eval/solver/pe_preflop_allin_game.h>
#include <poker_eval/solver/pe_external_best_response.h>
#include <poker_eval/solver/pe_monker.h>
#include <poker_eval/solver/pe_range.h>
#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_solver_plan.h>
#include <poker_eval/solver/pe_runtime.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_persist.h>
#include <poker_eval/solver/pe_rng.h>
#include <poker_eval/solver/pe_storage.h>
#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/engine/solvers/cfr/board_canonical.h>
#include <poker_eval/engine/solvers/cfr/board_texture.h>

#include <errno.h>
#include <ctype.h>
#include <inttypes.h>
#include <limits.h>
#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if !defined(_WIN32)
#include <time.h>
#include <unistd.h>
#endif

#include "../src/solver/domain/finite_double.h"

#define DEFAULT_ITERATIONS 10000u
#define DEFAULT_SHOWDOWN_SAMPLES 128
/* Tree nodes the per-node row quota tracks; anything beyond shares the last
 * bucket, which only costs those nodes a fair share between them. */
#define PE_REPORT_MAX_NODES 512u
#define DEFAULT_STACK 100.0
#define DEFAULT_REPORT_ROWS 2000u
#define DEFAULT_SMALL_BLIND 0.5
#define DEFAULT_BIG_BLIND 1.0
#define DEFAULT_MIN_RAISE 1.0

typedef struct {
    const char *game;
    const char *range[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    int players;
    uint64_t iterations;
    int verbose;
    uint32_t ev_samples;
    const char *ev_output;
    uint64_t max_ram_bytes;
    uint64_t desc_limit_bytes;
    int desc_limit_set;
    int showdown_samples;
    double stack;
    double small_blind;
    double big_blind;
    double ante;
    double min_raise;
    double raise_sizes[PE_PREFLOP_ALLIN_MAX_RAISE_SIZES];
    int raise_count;
    int allow_nonallin_call;
    int postflop_streets;
    uint64_t br_samples;
    pe_br_mode_t br_mode;
    uint64_t exploitability_interval;
    double target_mbb;
    double target_nash_conv_mbb;
    double target_max_br_gap_mbb;
    uint64_t seed;
    const char *output;
    const char *tree;
    const char *checkpoint_path;
    const char *resume_path;
    uint64_t checkpoint_interval;
    /* Postflop root (Lane B street trees).  street names preflop (default,
     * classic blind-posted root) or flop/turn/river (root at that street
     * with the fixed --board, --pot and first actor). */
    const char *street;
    const char *board;
    /* Hand rows printed in the report.  0 means every sampled infoset.  This
     * used to be a hardcoded 180 shared across every node, so a tree with a
     * couple of dozen decisions showed a handful of hands each. */
    size_t report_rows;
    const char *board_abstraction;
    /* Board to interrogate the SOLVER for, rather than sampling the report.
     * The report prints at most --report-rows sampled infosets; a query walks
     * every infoset the solve holds and emits the ones whose board matches,
     * uncapped, so a chosen board comes back with its whole hand table. */
    const char *query_board;
    /* Stay alive after the report and answer board queries on stdin, instead
     * of exiting and forcing a fresh process (and a fresh solve) per board.
     * The solve's infoset descriptions only exist in the process that played
     * them -- the checkpoint stores strategies, not descriptions -- so a
     * query is only complete while that process is still up. */
    int interactive;
    /* Resolved --board-abstraction, so the report and the query read the
     * solve with the same rule the solve was keyed with. */
    int board_texture_level;
    double pot;
    int have_pot;
    double root_posts[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    int root_post_count;
    int have_root_posts;
    double root_dead_money;
    int have_root_dead_money;
    int to_act;
    int have_to_act;
    pe_algorithm_preset_t algorithm;
    pe_policy_mode_t policy;
    pe_sampling_policy_t sampling_policy;
    uint16_t street_replicates[PE_SAMPLING_STREET_COUNT];
    pe_adaptive_sampling_t adaptive; /* issue #256 */
    int have_adaptive;
    pe_br_sampling_config_t br_sampling; /* issue #257 */
    pe_work_priority_config_t br_priority; /* issue #271 */
    double exponential_lambda;
    double dcfr_alpha;
    double dcfr_beta;
    double dcfr_gamma;
    int have_dcfr_alpha;
    int have_dcfr_beta;
    int have_dcfr_gamma;
    pe_dcfr_schedule_t dcfr_schedule;
    uint64_t dcfr_schedule_horizon;
    pe_compute_kind_t backend;
    pe_precision_mode_t precision;
    pe_storage_policy_t memory_policy;
    int cpu_threads;
    int show_capabilities;
    int preflight_only;
} options_t;



static int report_rank_index(char rank)
{
    const char *ranks = "23456789TJQKA";
    const char *found = strchr(ranks, rank);
    return found ? (int)(found - ranks) : -1;
}

static int tree_path_is_json(const char *path)
{
    size_t length;
    if (!path)
        return 0;
    length = strnlen(path, 4096u);
    return length >= 5u && strcmp(path + length - 5u, ".json") == 0;
}

static int infer_json_tree_header(const mpf_tree_def_t *tree,
                                  pe_monker_tree_header_t *header)
{
    int players = 2;
    int street;
    int first_to_act;
    if (!tree || !header || !tree->nodes || tree->root_index < 0 ||
        tree->root_index >= tree->node_count)
        return 0;
    for (int node = 0; node < tree->node_count; ++node)
    {
        const mpf_tree_node_t *entry = &tree->nodes[node];
        if (entry->acting_player >= 0 && entry->acting_player + 1 > players)
            players = entry->acting_player + 1;
        if (entry->has_snapshot && entry->snapshot.has_num_players &&
            entry->snapshot.num_players >= 2 && entry->snapshot.num_players <= 8)
            players = entry->snapshot.num_players;
    }
    street = tree->nodes[tree->root_index].street;
    first_to_act = tree->nodes[tree->root_index].acting_player;
    if (street < MPF_STREET_PREFLOP || street > MPF_STREET_RIVER ||
        players < 2 || players > 8)
        return 0;
    memset(header, 0, sizeof(*header));
    header->player_count = (uint32_t)players;
    header->street = (uint32_t)street;
    header->first_to_act = first_to_act >= 0 ? first_to_act : 0;
    return 1;
}

static void report_tree_action_label(const mpf_tree_node_t *node, int index,
                                     char *out, size_t capacity)
{
    const mpf_tree_action_t *action;
    if (!node || !out || capacity == 0u || index < 0 || index >= node->action_count)
        return;
    action = &node->actions[index];
    if (action->type == MPF_TREE_ACTION_FOLD)
        snprintf(out, capacity, "FOLD");
    else if (action->type == MPF_TREE_ACTION_CALL)
        snprintf(out, capacity, "CALL/CHECK");
    else if (action->type == MPF_TREE_ACTION_RAISE &&
             action->size_index >= 0 && action->size_index < node->bet_size_count)
    {
        double size = node->bet_sizes[action->size_index];
        if (fabs(size + 1.0) < 1e-9) snprintf(out, capacity, "ALL-IN");
        else if (node->use_pot_sizing) snprintf(out, capacity, "RAISE %.0f%% POT", size * 100.0);
        else snprintf(out, capacity, "RAISE %.2f", size);
    }
    else
        snprintf(out, capacity, "ACTION");
}

/* Do two boards name the same spot, under the rule this run keyed its
 * infosets with?  Exact suit isomorphism normally; the texture id when a
 * board abstraction is on, so a query reads the solve the same way the solve
 * wrote it. */
/* Does this infoset carry a strategy, or is it still the uniform one regret
 * matching starts from?  A sampled solve materialises an infoset the first
 * time it is reached, so "exists" and "has data" are not the same thing. */
static int strategy_has_data(const pe_strategy_view_t *strategy)
{
    double uniform;
    if (!strategy || strategy->action_count == 0u)
        return 0;
    uniform = 1.0 / (double)strategy->action_count;
    for (uint16_t a = 0u; a < strategy->action_count; ++a)
        if (fabs(strategy->values[a * strategy->combo_count] - uniform) > 1e-6)
            return 1;
    return 0;
}

static void write_json_string(FILE *file, const char *value)
{
    fputc('"', file);
    for (const unsigned char *p = (const unsigned char *)value; *p; ++p)
    {
        if (*p == '"' || *p == '\\')
            fprintf(file, "\\%c", *p);
        else if (*p < 0x20u)
            fprintf(file, "\\u%04x", (unsigned)*p);
        else
            fputc(*p, file);
    }
    fputc('"', file);
}

static void i_format_hex64(char *out, uint64_t value);

static void write_ev_manifest(FILE *file, const options_t *options,
                              uint64_t game_fingerprint,
                              size_t solver_count, int querying)
{
    /* The export names the game it measured, with the same fingerprint the
     * report publishes and the checkpoint stores.  Without it two splash
     * games produced interchangeable EV files.  The identity is the game, not
     * the full per-decision context, so context_identity_complete stays false. */
    char fingerprint_hex[19];
    i_format_hex64(fingerprint_hex, game_fingerprint);
    fprintf(file, "{\"record\":\"manifest\",\"schema\":"
                  "\"pe-preflop-action-ev/v1\",\"source_kind\":"
                  "\"in-memory-pe-preflop-solve\",\"trainer_compatible\":false,"
                  "\"context_identity\":\"%s\","
                  "\"context_identity_kind\":\"game_fingerprint\","
                  "\"context_identity_complete\":false,"
                  "\"untrained_infoset_policy\":",
            fingerprint_hex);
    write_json_string(file, options->ev_samples > 0u ? "uniform" : "unavailable");
    fputs(",\"frozen_policy_scope\":"
          "\"average strategy held fixed during report evaluation\","
          "\"ev_kind\":\"empirical conditional action value\","
          "\"units\":\"big_blinds\",\"game\":", file);
    write_json_string(file, options->game);
    fprintf(file,
            ",\"players\":%d,\"algorithm\":\"%s\",\"policy\":\"%s\","
            "\"seed\":\"%" PRIu64 "\",\"iteration_limit\":\"%" PRIu64 "\","
            "\"samples_per_action\":%u,\"solver_infosets\":%zu,"
            "\"scope\":\"%s\",\"report_row_limit\":%zu}\n",
            options->players, pe_preset_name(options->algorithm),
            "average_strategy", options->seed, options->iterations,
            options->ev_samples, solver_count,
            querying ? "complete-board-query" : "strategy-report",
            options->report_rows);
}

static void write_ev_row(FILE *file, uint64_t key,
                         const pe_preflop_infodesc_view_t *view,
                         const pe_preflop_betting_state_t *state,
                         const pe_strategy_view_t *strategy,
                         const pe_external_action_ev_result_t *result,
                         int ev_status, double big_blind)
{
    char board_text[32] = {0};
    char compact_board[32] = {0};
    size_t board_length = 0u;
    if (mask_popcount(state->board) > 0)
        (void)mask_to_string(state->board, board_text, sizeof(board_text));
    for (size_t i = 0u; board_text[i] && board_length + 1u < sizeof(compact_board); ++i)
        if (board_text[i] != ' ')
            compact_board[board_length++] = board_text[i];
    compact_board[board_length] = '\0';

    fprintf(file, "{\"record\":\"decision\",\"infoset_key\":\"0x%016" PRIx64
                  "\",\"hand\":", key);
    write_json_string(file, view->hand);
    fprintf(file, ",\"tree_node_index\":%d,\"actor\":%u,\"board\":",
            view->tree_node_index, (unsigned)view->actor);
    if (board_length)
        write_json_string(file, compact_board);
    else
        fputs("null", file);
    fprintf(file, ",\"pot_bb\":%.17g,\"to_call_bb\":%.17g,\"actions\":[",
            view->pot / big_blind, view->to_call / big_blind);
    for (uint16_t a = 0u; a < view->action_count; ++a)
    {
        if (a) fputc(',', file);
        fputs("{\"descriptor\":", file);
        write_json_string(file, view->actions[a]);
        fprintf(file, ",\"probability\":%.17g,\"ev_bb\":",
                a < strategy->action_count
                    ? strategy->values[(size_t)a * strategy->combo_count]
                    : 0.0);
        if (ev_status == PE_BR_OK && result->action_count == strategy->action_count &&
            strategy->action_count == view->action_count && a < result->action_count)
            fprintf(file, "%.17g,\"standard_error_bb\":%.17g,\"samples\":%llu}",
                    result->actions[a].mean / big_blind,
                    result->actions[a].standard_error / big_blind,
                    (unsigned long long)result->actions[a].samples);
        else
            fputs("null,\"standard_error_bb\":null,\"samples\":0}", file);
    }
    fputs("],\"context_identity\":null,\"status\":", file);
    write_json_string(file, ev_status == PE_BR_OK &&
                      result->action_count == strategy->action_count
                      && strategy->action_count == view->action_count
                          ? "estimated" : "unavailable");
    fputs("}\n", file);
}

static int query_board_matches(mask_t a, mask_t b, int level)
{
    int na = (int)mask_popcount(a);
    int nb = (int)mask_popcount(b);
    char ka[32];
    char kb[32];
    if (na != nb || na == 0)
        return 0;
    if (level > 0)
        return pe_board_texture_id(a, (pe_texture_filter_level_t)level) ==
               pe_board_texture_id(b, (pe_texture_filter_level_t)level);
    return pe_board_canonical_key(a, na, ka, sizeof(ka)) == 0 &&
           pe_board_canonical_key(b, nb, kb, sizeof(kb)) == 0 &&
           strcmp(ka, kb) == 0;
}

static int print_strategy_report(const options_t *options,
                                  pe_preflop_allin_game_t *game,
                                  pe_solver_t *solver,
                                  const mpf_tree_def_t *tree,
                                  uint64_t game_fingerprint)
{
    size_t desc_count = pe_preflop_allin_infodesc_count(game);
    size_t solver_count = pe_solver_strategy_count(solver);
    const pe_external_game_t *external = pe_preflop_allin_external(game);
    size_t report_rows = options->report_rows;
    size_t emitted = 0u;
    size_t unknown_scope_rows = 0u;
    FILE *ev_file = NULL;
    char grid[13][13][8];
    for (int row = 0; row < 13; ++row)
        for (int col = 0; col < 13; ++col)
            snprintf(grid[row][col], sizeof(grid[row][col]), "--");
    printf("report_phase=starting rows=%zu infosets=%zu\n", solver_count, desc_count);
    printf("STRATEGY REPORT variant=%s rows=%zu/%zu ev=",
           options->game, solver_count, desc_count);
    if (options->ev_samples > 0u)
        printf("frozen-policy-conditional samples=%u\n", options->ev_samples);
    else
        printf("unavailable (disabled by --ev-samples 0)\n");
    fflush(stdout);
    if (desc_count == 0u || solver_count == 0u)
    {
        printf("No sampled decision infosets were materialised.\n");
        if (options->ev_output)
        {
            ev_file = fopen(options->ev_output, "w");
            if (!ev_file)
            {
                fprintf(stderr, "cannot write %s: %s\n", options->ev_output,
                        strerror(errno));
                return -1;
            }
            write_ev_manifest(ev_file, options, game_fingerprint, solver_count,
                              options->query_board != NULL);
            fprintf(ev_file,
                    "{\"record\":\"summary\",\"emitted_rows\":0,"
                    "\"scope_complete\":%s,\"completeness_reason\":\"%s\"}\n",
                    solver_count == 0u ? "true" : "false",
                    solver_count == 0u
                        ? "no sampled decision infosets were materialised"
                        : "solver infosets exist but no descriptions are available; board membership is unknown");
            if (fclose(ev_file) != 0)
            {
                fprintf(stderr, "cannot finish EV output %s: %s\n",
                        options->ev_output, strerror(errno));
                return -1;
            }
        }
        return 0;
    }
    printf("DECISION STEPS (tree branches)\n");
    if (tree)
    {
        int shown = 0;
        for (int node_index = 0; node_index < tree->node_count && shown < 64; ++node_index)
        {
            const mpf_tree_node_t *node = &tree->nodes[node_index];
            if (node->type != MPF_TREE_NODE_PLAYER)
                continue;
            printf("tree_step node=%d id=%s actor=P%d branches=", node_index,
                   node->id ? node->id : "?",
                   pe_preflop_allin_tree_actor(game, node_index) + 1);
            for (int action = 0; action < node->action_count; ++action)
            {
                char label[80] = {0};
                report_tree_action_label(node, action, label, sizeof(label));
                printf("%s%s->%d", action ? "|" : "", label,
                       node->actions[action].next_index);
            }
            putchar('\n');
            ++shown;
        }
    }
    else
        printf("tree_step node=generated actor=sampled branches=from sampled decisions\n");
    fflush(stdout);
    printf("OBSERVED DECISIONS\n");
    /* Deduplicate on (tree node, actor), keeping first-occurrence order.
     * NOTE: this used to rescan all previous infosets per row (O(n^2)
     * view_at calls); on long runs (n = 77594) that is ~3e9 calls and the
     * report never finishes — the Studio waits forever on Stop.  A small
     * seen-list (at most 64 entries are ever emitted) makes it O(64n)
     * with byte-identical output. */
    {
        struct {
            int node;
            int actor;
        } seen[64];
        size_t seen_count = 0u;
        for (size_t i = 0u; i < desc_count && emitted < 64u; ++i)
        {
            int duplicate = 0;
            pe_preflop_infodesc_view_t view;
            if (pe_preflop_allin_infodesc_view_at(game, i, &view) != 0)
                continue;
            for (size_t k = 0u; k < seen_count; ++k)
            {
                if (seen[k].node == view.tree_node_index &&
                    seen[k].actor == (int)view.actor)
                {
                    duplicate = 1;
                    break;
                }
            }
            if (duplicate) continue;
            if (seen_count < 64u)
            {
                seen[seen_count].node = view.tree_node_index;
                seen[seen_count].actor = (int)view.actor;
                ++seen_count;
            }
            printf("step node=%d actor=P%d hand=%s pot=%.2f to_call=%.2f actions=",
                   view.tree_node_index, view.actor + 1, view.hand,
                   view.pot, view.to_call);
            for (uint16_t a = 0u; a < view.action_count; ++a)
                printf("%s%s", a ? "|" : "", view.actions[a]);
            putchar('\n');
            ++emitted;
        }
    }
    fflush(stdout);
    fflush(stdout);
    /* The step summary above has its own 64-row cap.  Start a fresh count for
     * the hand table so report-row limits and export summaries count only
     * decision rows. */
    emitted = 0u;
    printf("HAND TABLE\nhand\tnode\tactor\tfrequencies\tEV by action\n");
    /* A query walks every infoset and keeps only the matching boards, so the
     * row cap does not apply: the point is to return a board's COMPLETE hand
     * table, which the sampled report structurally cannot. */
    mask_t query_mask = MASK_EMPTY;
    int querying = 0;
    if (options->query_board && *options->query_board)
    {
        query_mask = string_to_mask(options->query_board);
        querying = mask_popcount(query_mask) > 0;
        printf("BOARD QUERY board=%s abstraction=%s\n",
               options->query_board,
               options->board_abstraction ? options->board_abstraction : "none");
        fflush(stdout);
    }
    /* The displayed policy comes from PE_VALUES_AVERAGE.  Make continuation
     * rollouts use that same frozen policy instead of the traversal's current
     * regret-matching policy. */
    pe_preflop_allin_game_set_average_policy(game, 1);
    /* Conditional action values may visit infosets the sampled solve never
     * materialised. Define those continuation decisions explicitly as
     * uniform; the EV manifest records this completion rule. */
    pe_preflop_allin_game_set_average_policy_uniform_fallback(
        game, options->ev_samples > 0u);
    if (options->ev_output)
    {
        ev_file = fopen(options->ev_output, "w");
        if (!ev_file)
        {
            fprintf(stderr, "cannot write %s: %s\n", options->ev_output,
                    strerror(errno));
            return -1;
        }
        write_ev_manifest(ev_file, options, game_fingerprint, solver_count,
                          querying);
        if (ferror(ev_file))
        {
            fprintf(stderr, "cannot write EV manifest to %s\n", options->ev_output);
            fclose(ev_file);
            return -1;
        }
    }
    /* Share the row budget between the tree's decision nodes instead of
     * handing it out first-come-first-served.
     *
     * A multi-street solve at an exact board abstraction has millions of
     * infosets, nearly all of them postflop -- one per board it ever sampled.
     * Walking them in id order spent the whole budget on a handful of
     * postflop nodes: on nlhe_hu_full at 100k iterations node 19 took 525 of
     * the 4000 rows while the PREFLOP node, which has only 169 infosets in
     * total, got 117 of them.  The Studio's preflop grid was therefore always
     * missing a third of its hands, however long the solve ran.
     *
     * Each node gets an equal share, capped at what it actually has; whatever
     * that leaves over is redistributed to the nodes that wanted more.  A
     * small node is thus always emitted whole. */
    int node_quota[PE_REPORT_MAX_NODES];
    size_t node_emitted[PE_REPORT_MAX_NODES];
    if (!querying && report_rows > 0u)
    {
        size_t node_have[PE_REPORT_MAX_NODES];
        size_t nodes_present = 0u;
        size_t budget = report_rows;
        for (size_t n = 0u; n < PE_REPORT_MAX_NODES; ++n)
        {
            node_have[n] = 0u;
            node_quota[n] = 0;
            node_emitted[n] = 0u;
        }
        for (size_t id = 0u; id < solver_count; ++id)
        {
            uint64_t key = 0u;
            size_t desc_index;
            pe_preflop_betting_state_t state;
            int node;
            if (pe_solver_strategy_key_at(solver, (uint32_t)id, &key) != PE_SOLVER_OK)
                continue;
            if (pe_preflop_allin_infodesc_find(game, key, &desc_index) != 0 ||
                pe_preflop_allin_infodesc_state_at(game, desc_index, &state) != 0)
                continue;
            node = state.tree_node_index;
            if (node < 0 || node >= (int)PE_REPORT_MAX_NODES)
                node = (int)PE_REPORT_MAX_NODES - 1;
            if (node_have[node] == 0u)
                ++nodes_present;
            ++node_have[node];
        }
        /* Repeated equal shares: each round gives every still-hungry node the
         * same slice, so nodes smaller than their share are satisfied whole
         * and release the remainder to the others. */
        while (budget > 0u && nodes_present > 0u)
        {
            size_t hungry = 0u;
            size_t share;
            for (size_t n = 0u; n < PE_REPORT_MAX_NODES; ++n)
                if (node_have[n] > (size_t)node_quota[n])
                    ++hungry;
            if (hungry == 0u)
                break;
            share = budget / hungry;
            if (share == 0u)
                share = 1u;
            for (size_t n = 0u; n < PE_REPORT_MAX_NODES && budget > 0u; ++n)
            {
                size_t want = node_have[n] - (size_t)node_quota[n];
                size_t give;
                if (node_have[n] <= (size_t)node_quota[n])
                    continue;
                give = want < share ? want : share;
                if (give > budget)
                    give = budget;
                node_quota[n] += (int)give;
                budget -= give;
            }
        }
    }
    /* Two sweeps: rows that carry a strategy first, the untouched ones after.
     *
     * A postflop node in a multi-street solve has hundreds of thousands of
     * infosets and a quota of a few hundred, and most of those infosets were
     * visited once or not at all -- their strategy is still the uniform one
     * regret matching starts from.  Taking the first N by id filled the grid
     * with 50/50 cells that say nothing: at node 7, 165 of 338 rows.  Rows
     * with data are what a reader wants; the rest only fill leftover quota. */
    for (int sweep = 0; sweep < (querying || report_rows == 0u ? 1 : 2) &&
                                      (querying || report_rows == 0u ||
                                      emitted < report_rows); ++sweep)
    for (size_t id = 0u; id < solver_count &&
                        (querying || report_rows == 0u || emitted < report_rows); ++id)
    {
        uint64_t key = 0u;
        pe_strategy_query_t query;
        pe_strategy_view_t strategy;
        pe_preflop_infodesc_view_t view;
        size_t desc_index;
        pe_preflop_betting_state_t state;
        int row_node;
        if (pe_solver_strategy_key_at(solver, (uint32_t)id, &key) != PE_SOLVER_OK)
        {
            ++unknown_scope_rows;
            continue;
        }
        if (pe_preflop_allin_infodesc_find(game, key, &desc_index) != 0 ||
            pe_preflop_allin_infodesc_state_at(game, desc_index, &state) != 0)
        {
            ++unknown_scope_rows;
            continue;
        }
        row_node = state.tree_node_index;
        if (row_node < 0 || row_node >= (int)PE_REPORT_MAX_NODES)
            row_node = (int)PE_REPORT_MAX_NODES - 1;
        if (!querying && report_rows > 0u &&
            node_emitted[row_node] >= (size_t)node_quota[row_node])
            continue;
        /* Filter on the board BEFORE building the view: the view formats the
         * context line and every action label, and a query discards nearly
         * every row it is handed. */
        if (querying &&
            !query_board_matches(state.board, query_mask,
                                 options->board_texture_level))
            continue;
        if (pe_preflop_allin_infodesc_view_at(game, desc_index, &view) != 0)
        {
            ++unknown_scope_rows;
            continue;
        }
        query.infoset = (uint32_t)id;
        if (pe_solver_strategy(solver, &query, &strategy) != PE_SOLVER_OK)
        {
            ++unknown_scope_rows;
            continue;
        }
        /* An infoset nobody reached still holds the uniform strategy.  Sweep 0
         * takes everything else, sweep 1 takes these. */
        if (!querying && report_rows > 0u &&
            strategy_has_data(&strategy) != (sweep == 0))
            continue;
        ++node_emitted[row_node];
        printf("%s\t%d\tP%d\t", view.hand, view.tree_node_index,
               view.actor + 1);
        /* The board of THIS sampled deal is appended below as a sixth
         * column.  Without it a per-board filter has nothing to match on:
         * every row of a preflop-rooted run looks board-less even though
         * each was played out on its own runout. */
        for (uint16_t a = 0u; a < strategy.action_count; ++a)
            printf("%s%s=%.1f%%", a ? "," : "",
                   a < view.action_count ? view.actions[a] : "action",
                   strategy.values[a * strategy.combo_count] * 100.0);
        printf("\t");
        /* Publish the row before doing any rollout.  This makes the strategy
         * grid useful while the optional EV estimates are still being
         * materialised. */
        for (uint16_t a = 0u; a < strategy.action_count; ++a)
            printf("%s%s=pending", a ? "," : "",
                   a < view.action_count ? view.actions[a] : "action");
        {
            /* Compact, so the column matches the spelling --board takes and
             * the Studio's board filter can compare them directly. */
            char board_text[32];
            char compact[32];
            size_t out = 0u;
            board_text[0] = '\0';
            if (mask_popcount(state.board) > 0)
                (void)mask_to_string(state.board, board_text, sizeof(board_text));
            for (size_t i = 0u; board_text[i] && out + 1u < sizeof(compact); ++i)
                if (board_text[i] != ' ')
                    compact[out++] = board_text[i];
            compact[out] = '\0';
            printf("\t%s", out ? compact : "-");
        }
        putchar('\n');
        fflush(stdout);
        printf("ev_update\t%s\t%d\tP%d\t", view.hand,
               view.tree_node_index, view.actor + 1);
        pe_external_action_ev_config_t ev_config =
            pe_external_action_ev_config_default();
        pe_external_action_ev_result_t ev_result;
        ev_config.samples_per_action = options->ev_samples;
        ev_config.seed = options->seed;
        int ev_status = options->ev_samples > 0u
            ? pe_external_evaluate_action_values(
                  external, &state, (uint8_t)view.actor, &ev_config, &ev_result)
            : PE_BR_ERR_INVALID;
        for (uint16_t a = 0u; a < strategy.action_count; ++a)
        {
            printf("%s%s=", a ? "," : "",
                   a < view.action_count ? view.actions[a] : "action");
            if (ev_status == PE_BR_OK && ev_result.action_count == strategy.action_count)
                printf("%.3f+/-%.3f[n=%llu]", ev_result.actions[a].mean,
                       ev_result.actions[a].standard_error,
                       (unsigned long long)ev_result.actions[a].samples);
            else
                printf("unavailable");
        }
        putchar('\n');
        fflush(stdout);
        if (ev_file)
        {
            write_ev_row(ev_file, key, &view, &state, &strategy,
                         &ev_result, ev_status, options->big_blind);
            if (ferror(ev_file))
            {
                fprintf(stderr, "cannot write EV rows to %s\n", options->ev_output);
                fclose(ev_file);
                return -1;
            }
        }
        if (strcmp(options->game, "holdem") == 0 &&
            strnlen(view.hand, sizeof(view.hand)) >= 4u)
        {
            int r0 = report_rank_index(view.hand[0]);
            int r1 = report_rank_index(view.hand[2]);
            int row = r0 >= r1 ? 12 - r0 : 12 - r1;
            int col = r0 >= r1 ? 12 - r1 : 12 - r0;
            int best = 0;
            for (uint16_t a = 1u; a < strategy.action_count; ++a)
                if (strategy.values[a * strategy.combo_count] >
                    strategy.values[best * strategy.combo_count])
                    best = a;
            if (r0 >= 0 && r1 >= 0 && row >= 0 && row < 13 && col >= 0 && col < 13)
                snprintf(grid[row][col], sizeof(grid[row][col]), "%c",
                         best < view.action_count && view.actions[best][0]
                             ? (char)toupper((unsigned char)view.actions[best][0])
                             : '?');
        }
        ++emitted;
    }
    if (strcmp(options->game, "holdem") == 0)
    {
        const char *ranks = "AKQJT98765432";
        printf("RANGE GRID (highest-frequency action; F=fold C=call R=raise)\n   ");
        for (int col = 0; col < 13; ++col) printf("%c ", ranks[col]);
        putchar('\n');
        for (int row = 0; row < 13; ++row)
        {
            printf("%c  ", ranks[row]);
            for (int col = 0; col < 13; ++col)
                printf("%s ", grid[row][col]);
            putchar('\n');
        }
    }
    if (querying)
        printf("board_query_rows=%zu\n", emitted);
    if (!querying && report_rows != 0u && emitted >= report_rows)
        printf("... report capped at %zu visible rows (--report-rows); the solve "
               "storage still contains all %zu infosets.\n",
               report_rows, solver_count);
    printf("report_phase=complete rows=%zu\n", emitted);
    fflush(stdout);
    if (ev_file)
    {
        fprintf(ev_file,
                "{\"record\":\"summary\",\"emitted_rows\":%zu,"
                "\"scope_complete\":%s,\"completeness_reason\":\"%s\"}\n",
                emitted,
                (querying ? unknown_scope_rows == 0u
                          : emitted == solver_count && unknown_scope_rows == 0u)
                    ? "true" : "false",
                querying && unknown_scope_rows > 0u
                    ? "some infosets lack descriptions or readable strategy; board membership is unknown"
                    : querying ? "all rows matching the requested board were visited"
                    : emitted == solver_count && unknown_scope_rows == 0u
                             ? "all solver infosets fit the report scope"
                             : "report row cap may omit solver infosets");
        int close_status = fclose(ev_file);
        if (close_status != 0)
        {
            fprintf(stderr, "cannot finish EV output %s: %s\n",
                    options->ev_output, strerror(errno));
            return -1;
        }
    }
    return 0;
}

static void usage(FILE *stream)
{
    fprintf(stream,
        "Usage: pe-preflop-solve [options]\n"
        "  --game holdem|plo4|plo5|plo6  preflop game variant\n"
        "  --players N                  2 to 6 players (default 2)\n"
        "  --rangeN TEXT                private range for player N (default 100%%)\n"
        "  --iterations N               MCCFR iterations (default %u)\n"
        "  --samples N                  showdown boards per called terminal\n"
        "  --stack BB                   effective stack for both players\n"
        "  --sb BB --bb BB --ante BB   forced bets\n"
        "  --min-raise BB               minimum raise increment\n"
        "  --raise AMOUNT[,AMOUNT...]   raise increments above the call\n"
        "  --allow-calls                allow calls before all-in\n"
        "  --postflop                   continue through flop, turn and river\n"
        "  --tree FILE                 import a Monker preflop tree and run it to showdown\n"
        "  --root-posts CSV --root-dead-money BB\n"
        "                              explicit preflop JSON-tree commitments\n"
        "  --root-dead-money BB         externally funded splash on the blinds root\n"
        "                              (with --root-posts: the tree's dead money)\n"
        "  --interactive               after the report, keep running and answer\n"
        "                              \"query <cards>\" lines on stdin with that board\'s\n"
        "                              hand table; \"quit\" or EOF ends the process.\n"
        "  --query-board CARDS         emit the hand table of every infoset whose board\n"
        "                              matches CARDS, walking the whole solve instead of\n"
        "                              the sampled report. Ignores --report-rows and uses\n"
        "                              the run\'s own board matching (suit isomorphism, or\n"
        "                              the texture id when --board-abstraction is set).\n"
        "  --report-rows N             hand rows printed in the report (default 2000,\n"
        "                              0 = every sampled infoset)\n"
        "  --ev-samples N              continuation samples per action (default 8,\n"
        "                              0 disables these estimates)\n"
        "  --ev-output FILE            write conditional action EV estimates as JSONL\n"
        "                               (not trainer evidence; context is incomplete)\n"
        "  --street NAME               root street: preflop (default), flop, turn or river.\n"
        "                              With a tree, the tree decisions are followed on every\n"
        "                              street the tree declares; other streets roll out.\n"
        "  --board CARDS               fixed board for a flop/turn/river root (e.g. AsKdQc)\n"
        "  --pot BB                    pot at a flop/turn/river root (required there)\n"
        "  --to-act SEAT               seat to act first at a postflop root\n"
        "                              (default: tree header first_to_act, else 0)\n"
        "  --algorithm NAME             Lane B: external-mccfr, external-dcfr,\n"
        "                               outcome-mccfr or external-ecfr\n"
        "                               (full-tree cfr/cfr+/dcfr presets are\n"
        "                               rejected by this sampled driver)\n"
        "  --policy NAME                regret-matching or exponential\n"
        "  --dcfr-schedule NAME         fixed (default), hs15 or hs30: fixed DCFR\n"
        "                               exponents, or the training-free\n"
        "                               hyperparameter schedules (issue #284)\n"
        "  --dcfr-horizon N             n in the schedule equations (default 1000)\n"
        "  --sampling-policy NAME       standard (default), street-balanced or\n"
        "                               adaptive-variance\n"
        "  --street-replicates A,B,C,D  chance draws per visit, preflop..river\n"
        "                               (street-balanced only; 0 keeps 1)\n"
        "  --adaptive-KEY VALUE         adaptive-variance setting: min-samples,\n"
        "                               max-samples, check-interval, confidence,\n"
        "                               absolute-tolerance, relative-tolerance\n"
        "  --br-KEY VALUE               confidence-guided BR decisions, same keys;\n"
        "                               on by default (issue #274), --br-max-samples 0\n"
        "                               selects the historical one-rollout estimator\n"
        , DEFAULT_ITERATIONS);
    /* Split in two: one literal may not exceed the 4095 characters every C99
       compiler must accept. */
    fprintf(stream,
        "  --lambda X                   exponential policy temperature (> 0)\n"
        "  --alpha X                   DCFR positive-regret discount exponent (>= 0)\n"
        "  --beta X                    DCFR negative-regret discount exponent (>= 0)\n"
        "  --gamma X                   DCFR average-strategy exponent (>= 0)\n"
        "  --backend NAME               auto, cpu_ref, cpu_par, cuda, opencl\n"
        "  --precision NAME             f64, f32, mixed, fixed16\n"
        "  --memory-policy NAME         full, compact, recompute-deep\n"
        "  --threads N                  worker threads for cpu_par\n"
        "  --show-capabilities          print detected CPU/SIMD/backend capabilities\n"
        "  --preflight-only             inspect the sampled root without starting a solve;\n"
        "                              exit 3 when peak memory is indeterminate\n"
        "  --br-samples N               sampled unilateral BR rollouts\n"
        "  --br-mode NAME               sampled (default), exact or auto: how the\n"
        "                               exploitability is measured.  exact walks the\n"
        "                               whole game and fails when its chance cannot\n"
        "                               be enumerated (only a river root over equal-\n"
        "                               weight Hold'em ranges can be today); auto\n"
        "                               tries exact, then falls back to sampled and\n"
        "                               reports br_mode=sampled.  The sampled BR\n"
        "                               decides from the dealt history, so it sees\n"
        "                               the opponents' cards (issue #579): use exact\n"
        "                               on any game small enough to enumerate.\n"
        "  --br-priority-KEY VALUE      how the BR sample cap is spread over the\n"
        "                               decisions (issue #271): policy, min-visits,\n"
        "                               epsilon, buckets, bucket-ratio,\n"
        "                               aging-interval, assumed-stderr.  Needs the\n"
        "                               confidence-guided BR on, which is the default\n"
        "                               (issue #274); --br-max-samples 0 turns it off.\n"
        "  --target-mbb N               stop/report when empirical BR <= N mBB\n"
        "  --target-nash-conv-mbb N     stop when NashConv <= N mBB/game\n"
        "  --target-max-br-gap-mbb N    stop when the worst player's BR gap\n"
        "                               <= N mBB/game\n"
        "  --exploitability-interval N  measure/print convergence every N iterations\n"
        "  --max-ram MB                 stop cleanly when storage plus the game\n"
        "                               adapter exceed MB (default: 70%% of RAM,\n"
        "                               0 disables).  A run with no iteration cap\n"
        "                               grows until something stops it.\n");
    fputs(
        "  --desc-limit MB              cap the human-readable description table\n"
        "                               (default: a quarter of --max-ram).  It is\n"
        "                               only used to print report rows, and at 448\n"
        "                               bytes an infoset it was three quarters of a\n"
        "                               long solve's memory.  0 = unbounded.\n"
        "  --verbose                    emit the per-iteration debug counters\n"
"  --seed N                     deterministic RNG seed\n"
        "  --output FILE                write a JSON run report\n"
"  --checkpoint FILE            save a v2 checkpoint (at completion and every --checkpoint-interval)\n"
        "  --resume FILE               load a v2 checkpoint and continue the solve; refused when\n"
        "                              the game fingerprint differs (splash, posts, stacks, ranges)\n"
        "                              or when the file predates the root fingerprint, which the\n"
        "                              old hash could not tell apart by splash: restart the solve\n"
        "                              without --resume\n"
        "  --checkpoint-interval N     save a checkpoint every N iterations (0=off)\n"
        "  --help                       show this help\n", stream);
    /* Split out: the single usage literal was over the 4095-char limit C99
     * guarantees, which -Woverlength-strings rejects. */
    fputs(
        "  --board-abstraction LEVEL   merge boards a level cannot tell apart:\n"
        "                              none (default, exact), small, medium, large,\n"
        "                              detailed.\n"
        "                              One sampled board then answers for its whole\n"
        "                              class, at the cost of averaging every board in it.\n"
        "                              small/medium/large ignore board RANKS (2, 3 and 7\n"
        "                              classes for all 22100 flops); detailed keeps them\n"
        "                              (366 flop classes) and is the one to use when the\n"
        "                              board has to be played.\n", stream);
}
/* A sampled run without an iteration cap grows its footprint for as long as
 * it runs, so it needs a budget it did not ask for: without one the kernel
 * ends the run, and everything the solve had is lost.  70% of physical RAM
 * leaves room for the rest of the desktop; --max-ram overrides it and
 * --max-ram 0 turns it off. */
static uint64_t default_ram_budget_bytes(void)
{
#if defined(_WIN32)
    MEMORYSTATUSEX memory = {0};
    memory.dwLength = sizeof(memory);
    if (GlobalMemoryStatusEx(&memory))
        return (uint64_t)memory.ullTotalPhys / 10u * 7u;
    return UINT64_C(4) * 1024u * 1024u * 1024u;
#else
    long pages = sysconf(_SC_PHYS_PAGES);
    long page_size = sysconf(_SC_PAGE_SIZE);
    if (pages <= 0 || page_size <= 0)
        return UINT64_C(4) * 1024u * 1024u * 1024u;
    return (uint64_t)pages * (uint64_t)page_size / 10u * 7u;
#endif
}

static void i_sleep_ms(unsigned milliseconds)
{
#if defined(_WIN32)
    Sleep((DWORD)milliseconds);
#else
    struct timespec delay;
    delay.tv_sec = (time_t)(milliseconds / 1000u);
    delay.tv_nsec = (long)(milliseconds % 1000u) * 1000000L;
    while (nanosleep(&delay, &delay) != 0 && errno == EINTR)
        ;
#endif
}

static pe_solver_t *g_solver = NULL;
static volatile sig_atomic_t g_stop_requested = 0;
static pthread_t g_stop_watcher;

typedef struct {
    pe_solver_t *solver;
    pe_solver_status_t status;
    int done;
    pthread_mutex_t lock;
} solver_runner_t;

static uint64_t spot_hash(const pe_preflop_allin_rules_t *rules,
                          const options_t *options,
                          const mpf_tree_def_t *tree);

/* A stop requested by SIGINT/SIGTERM only sets this flag (async-signal-safe) ;
 * a dedicated watcher thread calls pe_solver_stop() fromits own stack so the
 * solve thread never re-locks the lifecycle mutex from insidea signal handler(:, */
static void i_on_signal(int signo)
{
    (void)signo;
    g_stop_requested = 1;
}

static void *i_stop_watcher(void *opaque)
{
    (void)opaque;
    /* Poll a stop request; call pe_solver_stop from a thread distinct from
     * the solving thread.  Short sleep keeps the latency around one iteration. */
    while (g_stop_requested == 0)
        i_sleep_ms(50u);
    if (g_solver)
        pe_solver_stop(g_solver);
    return NULL;
}

static void *i_solver_runner(void *opaque)
{
    solver_runner_t *runner = opaque;
    runner->status = pe_solver_run(runner->solver);
    pthread_mutex_lock(&runner->lock);
    runner->done = 1;
    pthread_mutex_unlock(&runner->lock);
    return NULL;
}

static int i_solver_runner_done(solver_runner_t *runner)
{
    int done;
    pthread_mutex_lock(&runner->lock);
    done = runner->done;
    pthread_mutex_unlock(&runner->lock);
    return done;
}

static int i_save_checkpoint(pe_solver_t *solver, const options_t *options,
                             uint64_t game_fingerprint)
{
    pe_persist_target_t target;
    pe_progress_t progress;

    if (!solver || !options || !options->checkpoint_path)
        return 0;
    memset(&target, 0, sizeof(target));
    target.path = options->checkpoint_path;
    /* The v2 header stores two hashes and the loader compares both.  The game
     * fingerprint already covers the tree content, so one value serves for
     * both; a second hash would only repeat it. */
    target.game_hash = game_fingerprint;
    target.tree_hash = target.game_hash;
    if (pe_solver_save(solver, &target) != PE_SOLVER_OK)
    {
        fprintf(stderr, "checkpoint save failed\n");
        return -1;
    }
    pe_solver_progress(solver, &progress);
    printf("checkpoint_saved=1 path=%s iteration=%" PRIu64 "\n",
           options->checkpoint_path, progress.iteration);
    fflush(stdout);
    return 1;
}
static void i_hash_byte(uint64_t *hash, unsigned char byte)
{
    *hash ^= byte;
    *hash *= UINT64_C(0x100000001b3);
}

static void i_hash_str(uint64_t *hash, const char *text)
{
    if (!text)
        return;
    for (const unsigned char *p = (const unsigned char *)text; *p; ++p)
        i_hash_byte(hash, *p);
}

static void i_hash_u64(uint64_t *hash, uint64_t value)
{
    for (unsigned i = 0; i < 8u; ++i)
        i_hash_byte(hash, (unsigned char)((value >> (8u * i)) & 0xFFu));
}

static void i_hash_i32(uint64_t *hash, int value)
{
    i_hash_u64(hash, (uint64_t)(int64_t)value);
}

/* Doubles enter the hash as their bit pattern.  No comparison is made, so a
 * 0.0 and a -0.0 stay distinguishable and no float equality is needed.  The
 * union puns the representation in one place; no buffer size is involved. */
static void i_hash_double(uint64_t *hash, double value)
{
    union { double number; uint64_t bits; } pun;
    pun.number = value;
    i_hash_u64(hash, pun.bits);
}

/* Lower-case 0x-prefixed hex, built by hand so no format string carries the
 * value.  19 bytes including the terminator. */
static void i_format_hex64(char *out, uint64_t value)
{
    static const char digits[] = "0123456789abcdef";
    out[0] = '0';
    out[1] = 'x';
    for (unsigned i = 0u; i < 16u; ++i)
        out[2u + i] = digits[(value >> (4u * (15u - i))) & 0xFu];
    out[18] = '\0';
}

/* Board abstraction levels, in the vocabulary board_texture.h already uses.
 * "none" keeps boards exact (the suit isomorphism still applies); the coarser
 * levels merge boards a level cannot tell apart, so a sampled board answers
 * for its whole class.  That is an approximation, hence opt-in. */
static int parse_board_abstraction(const char *text)
{
    if (!text || !*text || strcmp(text, "none") == 0)
        return PE_TEXTURE_FILTER_NONE;
    if (strcmp(text, "small") == 0)   return PE_TEXTURE_FILTER_SMALL;
    if (strcmp(text, "medium") == 0)  return PE_TEXTURE_FILTER_MEDIUM;
    if (strcmp(text, "large") == 0)   return PE_TEXTURE_FILTER_LARGE;
    if (strcmp(text, "detailed") == 0) return PE_TEXTURE_FILTER_DETAILED;
    if (strcmp(text, "perfect") == 0) return PE_TEXTURE_FILTER_PERFECT;
    return -1;
}

/* Root street names for Lane B street trees: preflop keeps the classic
 * blind-posted root; flop/turn/river root the game at that street with
 * the fixed --board, --pot and first actor.  Returns 0..3 or -1. */
static int parse_street_name(const char *text)
{
    if (!text || !*text || strcmp(text, "preflop") == 0)
        return 0;
    if (strcmp(text, "flop") == 0)
        return 1;
    if (strcmp(text, "turn") == 0)
        return 2;
    if (strcmp(text, "river") == 0)
        return 3;
    return -1;
}

static int street_board_cards(int street)
{
    return street == 1 ? 3 : street == 2 ? 4 : street == 3 ? 5 : 0;
}

/* A range spec that means "any hand".  Recognised before parsing so the
 * solver can use its complete-range draw instead of materialising the combo
 * list: full PLO5/PLO6 ranges are 2.6M / 20.4M hands, which is neither
 * storable nor walkable per deal, and the 5- and 6-card parser deliberately
 * refuses percentages it has no ranked table for. */
static int range_is_complete(const char *text)
{
    if (!text || !*text)
        return 1;   /* the drivers default an empty range to 100% */
    while (*text == ' ' || *text == '\t')
        ++text;
    /* "100%" is what this repo's tools and the Studio already emit for a full
     * range; "random" is ProPokerTools' spelling for the same thing.  Nothing
     * else is treated as complete -- an unrecognised spelling must reach the
     * parser and be judged there, not silently become "any hand". */
    return strcmp(text, "100%") == 0 || strcmp(text, "random") == 0;
}

/* Deterministic fingerprint of the solved game.  The checkpoint adapter stores
 * it so it can refuse to resume a checkpoint saved on a different spot, and
 * the report publishes it so a consumer can tell which game a result belongs
 * to.
 *
 * The ROOT is part of the identity, not just the command line.  A room's
 * externally funded splash only changes the root dead money (and pot), while
 * every option stays the same, so without these fields a checkpoint trained
 * on a zero-splash game was accepted for a splash run and silently resumed. */
static uint64_t spot_hash(const pe_preflop_allin_rules_t *rules,
                          const options_t *options,
                          const mpf_tree_def_t *tree)
{
    uint64_t h = UINT64_C(0x50455f5052464c42);
    /* The game, street, board and abstraction enter in parsed form through
     * `rules` below, so "" and "preflop" -- the same game -- hash the same.
     * The tree's PATH is not hashed either; its content is, so two copies of
     * one tree name one game.  Only the ranges have no parsed form here. */
    if (!rules)
        i_hash_str(&h, options->game);
    for (int player = 0; player < options->players &&
                            player < PE_PREFLOP_ALLIN_MAX_PLAYERS; ++player)
        i_hash_str(&h, options->range[player]);
    if (rules)
    {
        i_hash_i32(&h, (int)rules->variant);
        i_hash_i32(&h, rules->player_count);
        i_hash_i32(&h, rules->postflop_streets);
        i_hash_i32(&h, rules->raise_cap);
        i_hash_i32(&h, rules->raise_count);
        i_hash_i32(&h, rules->allow_nonallin_call);
        i_hash_i32(&h, rules->root_street);
        i_hash_i32(&h, rules->root_to_act);
        i_hash_i32(&h, rules->has_root_posts);
        i_hash_i32(&h, rules->tree_actors_from_betting);
        i_hash_i32(&h, rules->board_texture_level);
        i_hash_u64(&h, rules->root_board);
        i_hash_double(&h, rules->small_blind);
        i_hash_double(&h, rules->big_blind);
        i_hash_double(&h, rules->ante);
        i_hash_double(&h, rules->min_raise);
        i_hash_double(&h, rules->root_ante);
        /* The splash lives here: an externally funded dead-money root is a
         * different game even when every other option is identical. */
        i_hash_double(&h, rules->root_dead_money);
        i_hash_double(&h, rules->root_pot);
        if (rules->player_count > 0 &&
            rules->player_count <= PE_PREFLOP_ALLIN_MAX_PLAYERS)
        {
            for (int player = 0; player < rules->player_count; ++player)
            {
                i_hash_double(&h, rules->root_posts[player]);
                i_hash_double(&h, rules->stacks[player]);
            }
        }
        for (size_t i = 0u;
             i < sizeof(rules->raise_sizes) / sizeof(rules->raise_sizes[0]);
             ++i)
            i_hash_double(&h, rules->raise_sizes[i]);
    }
    /* Stopping targets are not gameplay, but a resume must not swap one
     * run's stopping rule for another's.  The postflop root pot is already
     * hashed with the rest of the root. */
    i_hash_double(&h, options->target_mbb);
    i_hash_double(&h, options->target_nash_conv_mbb);
    i_hash_double(&h, options->target_max_br_gap_mbb);
    /* The tree's CONTENT, not just its path.  Editing a tree in place --
     * changing a bet size, rewiring an action -- leaves the path identical,
     * so without this a checkpoint full of regrets for the old betting was
     * accepted for the new one and silently resumed onto a different spot. */
    if (tree && tree->nodes)
    {
        i_hash_byte(&h, (unsigned char)(tree->node_count & 0xFF));
        i_hash_byte(&h, (unsigned char)((tree->node_count >> 8) & 0xFF));
        for (int n = 0; n < tree->node_count; ++n)
        {
            const mpf_tree_node_t *node = &tree->nodes[n];
            i_hash_byte(&h, (unsigned char)node->type);
            i_hash_byte(&h, (unsigned char)node->street);
            i_hash_byte(&h, (unsigned char)(node->acting_player + 1));
            i_hash_byte(&h, (unsigned char)node->use_pot_sizing);
            i_hash_byte(&h, (unsigned char)node->action_count);
            for (int a = 0; a < node->action_count; ++a)
            {
                i_hash_byte(&h, (unsigned char)node->actions[a].type);
                i_hash_byte(&h, (unsigned char)(node->actions[a].size_index + 1));
                i_hash_byte(&h, (unsigned char)(node->actions[a].next_index & 0xFF));
                i_hash_byte(&h, (unsigned char)((node->actions[a].next_index >> 8) & 0xFF));
            }
            for (int b = 0; b < node->bet_size_count; ++b)
            {
                double size = node->bet_sizes[b];
                for (unsigned i = 0; i < sizeof(size); ++i)
                    i_hash_byte(&h, ((const unsigned char *)&size)[i]);
            }
        }
    }
    return h;
}


/* Parse an unsigned decimal MiB budget while checking the byte conversion. */
static int parse_mib_bytes(const char *text, uint64_t *out)
{
    const uint64_t limit = UINT64_MAX / (UINT64_C(1024) * 1024u);
    uint64_t value = 0u;
    if (!text || !*text || !out) return -1;
    for (const char *p = text; *p; ++p)
    {
        unsigned digit;
        if (*p < '0' || *p > '9') return -1;
        digit = (unsigned)(*p - '0');
        if (value > (limit - digit) / 10u) return -1;
        value = value * 10u + digit;
    }
    *out = value * UINT64_C(1024) * 1024u;
    return 0;
}

/* Like parse_u64 but 0 is a meaningful value (--report-rows 0 = no cap). */
static int parse_u64_allow_zero(const char *text, uint64_t *out)
{
    char *end = NULL;
    unsigned long long value;
    if (!text || !out || !*text)
        return -1;
    errno = 0;
    value = strtoull(text, &end, 10);
    if (errno || end == text || *end != '\0')
        return -1;
    *out = (uint64_t)value;
    return 0;
}

static int parse_u64(const char *text, uint64_t *out)
{
    char *end = NULL;
unsigned long long value;
    if (!text || !out || !*text)
        return -1;
    errno = 0;
    value = strtoull(text, &end, 10);
    if (errno || end == text || *end != '\0')
        return -1;
    *out = (uint64_t)value;
    return 0;
}

static int parse_positive_double(const char *text, double *out)
{
    char *end = NULL;
    double value;
    if (!text || !out || !*text)
        return -1;
    errno = 0;
    value = strtod(text, &end);
    if (errno || end == text || *end != '\0' || !(value > 0.0))
        return -1;
    *out = value;
    return 0;
}

static int parse_nonnegative_double(const char *text, double *out)
{
    char *end = NULL;
    double value;
    if (!text || !out || !*text)
        return -1;
    errno = 0;
    value = strtod(text, &end);
    if (errno || end == text || *end != '\0' || !pe_finite_double(value) || value < 0.0)
        return -1;
    *out = value;
    return 0;
}

static int range_option_index(const char *arg)
{
    if (!arg || strncmp(arg, "--range", 7) != 0 ||
        arg[7] < '0' || arg[7] > '5' || arg[8] != '\0')
        return -1;
    return arg[7] - '0';
}

static pe_preflop_variant_t parse_variant(const char *name)
{
    if (name && strcmp(name, "plo4") == 0) return PE_PREFLOP_PLO4;
    if (name && strcmp(name, "plo5") == 0) return PE_PREFLOP_PLO5;
    if (name && strcmp(name, "plo6") == 0) return PE_PREFLOP_PLO6;
    return name && strcmp(name, "holdem") == 0
        ? PE_PREFLOP_HOLDEM : (pe_preflop_variant_t)-1;
}

static int preflop_algorithm_supported(pe_algorithm_preset_t algorithm)
{
    /* Lane B samples chance and opponent actions. The full-tree presets are
     * valid solver algorithms elsewhere, but this driver must not silently
     * reinterpret them as sampled CFR. */
    return algorithm == PE_PRESET_EXTERNAL_MCCFR ||
           algorithm == PE_PRESET_EXTERNAL_DCFR ||
           algorithm == PE_PRESET_OUTCOME_MCCFR ||
           algorithm == PE_PRESET_EXTERNAL_ECFR;
}

static int parse_raise_sizes(const char *text, options_t *options)
{
    char buffer[512];
    char *token;
    if (!text || !options || strnlen(text, sizeof(buffer)) >= sizeof(buffer))
        return -1;
    snprintf(buffer, sizeof(buffer), "%s", text);
    token = strtok(buffer, ",");
    while (token != NULL) {
        double amount;
        if (options->raise_count >= PE_PREFLOP_ALLIN_MAX_RAISE_SIZES ||
            parse_positive_double(token, &amount) != 0)
            return -1;
        options->raise_sizes[options->raise_count++] = amount;
        token = strtok(NULL, ",");
    }
    return options->raise_count > 0 ? 0 : -1;
}

static int parse_options(int argc, char **argv, options_t *options)
{
    memset(options, 0, sizeof(*options));
    options->game = "holdem";
    for (int player = 0; player < PE_PREFLOP_ALLIN_MAX_PLAYERS; ++player)
        options->range[player] = "100%";
    options->players = 2;
    options->iterations = DEFAULT_ITERATIONS;
    options->verbose = 0;
    options->ev_samples = 8u;
    options->max_ram_bytes = default_ram_budget_bytes();
    options->desc_limit_bytes = 0u;
    options->desc_limit_set = 0;
    options->showdown_samples = DEFAULT_SHOWDOWN_SAMPLES;
    options->stack = DEFAULT_STACK;
    options->report_rows = DEFAULT_REPORT_ROWS;
    options->small_blind = DEFAULT_SMALL_BLIND;
    options->big_blind = DEFAULT_BIG_BLIND;
    options->ante = 0.0;
    options->min_raise = DEFAULT_MIN_RAISE;
    options->br_samples = 256u;
    options->br_mode = PE_BR_SAMPLED;
    /* Issue #274: the default measurement is the confidence-guided one,
       whose bias is bounded; --br-max-samples 0 selects the historical
       one-rollout estimator explicitly. */
    options->br_sampling.max_samples = PE_BR_SAMPLING_DEFAULT_MAX_SAMPLES;
    options->exploitability_interval = 256u;
options->checkpoint_interval =0u;
    options->target_mbb = 1.0;
    options->target_nash_conv_mbb = 0.0;
    options->target_max_br_gap_mbb = 0.0;
    options->seed = UINT64_C(0x50455f5052464c42);
    options->algorithm = PE_PRESET_EXTERNAL_MCCFR;
    options->policy = PE_POLICY_COUNT;
    options->sampling_policy = PE_SAMPLING_STANDARD;
    for (int street = 0; street < PE_SAMPLING_STREET_COUNT; ++street)
        options->street_replicates[street] = 0u;
    options->exponential_lambda = 1.0;
    options->dcfr_alpha = 1.5;
    options->dcfr_beta = 0.0;
    options->dcfr_gamma = 2.0;
    options->dcfr_schedule = PE_DCFR_SCHEDULE_FIXED;
    options->dcfr_schedule_horizon = 1000u;
    options->backend = PE_COMPUTE_AUTO;
    options->precision = PE_PREC_F64;
    options->memory_policy = PE_STORAGE_FULL;
    options->cpu_threads = 0;
    for (int i = 1; i < argc; ++i) {
        const char *arg = argv[i];
        const char *value = NULL;
        if (strcmp(arg, "--help") == 0 || strcmp(arg, "-h") == 0) {
            usage(stdout);
            return 1;
        }
        if (i + 1 < argc)
            value = argv[i + 1];
        if ((strcmp(arg, "--game") == 0 || range_option_index(arg) >= 0 ||
             strcmp(arg, "--iterations") == 0 || strcmp(arg, "--players") == 0 ||
             strcmp(arg, "--max-ram") == 0 ||
             strcmp(arg, "--desc-limit") == 0 ||
             strcmp(arg, "--samples") == 0 || strcmp(arg, "--stack") == 0 ||
             strcmp(arg, "--sb") == 0 || strcmp(arg, "--bb") == 0 ||
             strcmp(arg, "--ante") == 0 || strcmp(arg, "--br-samples") == 0 ||
             strncmp(arg, "--br-", 5) == 0 ||
             strcmp(arg, "--min-raise") == 0 || strcmp(arg, "--raise") == 0 ||
             strcmp(arg, "--seed") == 0 || strcmp(arg, "--output") == 0 ||
             strcmp(arg, "--tree") == 0 ||
             strcmp(arg, "--algorithm") == 0 ||
             strcmp(arg, "--policy") == 0 ||
             strcmp(arg, "--sampling-policy") == 0 ||
             strcmp(arg, "--street-replicates") == 0 ||
             strncmp(arg, "--adaptive-", 11) == 0 ||
             strcmp(arg, "--lambda") == 0 ||
             strcmp(arg, "--alpha") == 0 ||
             strcmp(arg, "--beta") == 0 ||
             strcmp(arg, "--gamma") == 0 ||
             strcmp(arg, "--backend") == 0 ||
             strcmp(arg, "--precision") == 0 ||
             strcmp(arg, "--memory-policy") == 0 ||
             strcmp(arg, "--threads") == 0 ||
             strcmp(arg, "--target-mbb") == 0 ||
             strcmp(arg, "--target-nash-conv-mbb") == 0 ||
             strcmp(arg, "--target-max-br-gap-mbb") == 0 ||
             strcmp(arg, "--exploitability-interval") == 0 ||
             strcmp(arg, "--checkpoint") == 0 ||
             strcmp(arg, "--resume") == 0 ||
             strcmp(arg, "--street") == 0 ||
             strcmp(arg, "--board") == 0 ||
             strcmp(arg, "--pot") == 0 ||
             strcmp(arg, "--root-posts") == 0 ||
             strcmp(arg, "--root-dead-money") == 0 ||
             strcmp(arg, "--to-act") == 0 ||
             strcmp(arg, "--report-rows") == 0 ||
             strcmp(arg, "--ev-samples") == 0 ||
             strcmp(arg, "--ev-output") == 0 ||
             strcmp(arg, "--board-abstraction") == 0 ||
             strcmp(arg, "--query-board") == 0 ||
             strcmp(arg, "--checkpoint-interval") == 0) &&
            (!value || value[0] == '-')) {
            fprintf(stderr, "missing value for %s\n", arg);
            return -1;
        }
        if (strcmp(arg, "--game") == 0) options->game = value;
        else if (range_option_index(arg) >= 0)
            options->range[range_option_index(arg)] = value;
        else if (strcmp(arg, "--iterations") == 0) {
            if (parse_u64(value, &options->iterations) != 0 || options->iterations == 0u)
                return -1;
        } else if (strcmp(arg, "--players") == 0) {
            uint64_t players;
            if (parse_u64(value, &players) != 0 || players < 2u ||
                players > PE_PREFLOP_ALLIN_MAX_PLAYERS) return -1;
            options->players = (int)players;
        } else if (strcmp(arg, "--samples") == 0) {
            uint64_t samples;
            if (parse_u64(value, &samples) != 0 || samples == 0u || samples > 1000000u)
                return -1;
            options->showdown_samples = (int)samples;
        } else if (strcmp(arg, "--stack") == 0) {
            if (parse_positive_double(value, &options->stack) != 0) return -1;
        } else if (strcmp(arg, "--sb") == 0) {
            if (parse_positive_double(value, &options->small_blind) != 0) return -1;
        } else if (strcmp(arg, "--bb") == 0) {
            if (parse_positive_double(value, &options->big_blind) != 0) return -1;
        } else if (strcmp(arg, "--ante") == 0) {
            if (strcmp(value, "0") == 0) options->ante = 0.0;
            else if (parse_positive_double(value, &options->ante) != 0) return -1;
        } else if (strcmp(arg, "--min-raise") == 0) {
            if (parse_positive_double(value, &options->min_raise) != 0) return -1;
        } else if (strcmp(arg, "--raise") == 0) {
            if (parse_raise_sizes(value, options) != 0) return -1;
        } else if (strcmp(arg, "--allow-calls") == 0) {
            options->allow_nonallin_call = 1;
            continue;
        } else if (strcmp(arg, "--postflop") == 0) {
            options->postflop_streets = 1;
            continue;
        } else if (strcmp(arg, "--verbose") == 0) {
            options->verbose = 1;
            continue;
        } else if (strcmp(arg, "--preflight-only") == 0) {
            options->preflight_only = 1;
            continue;
        } else if (strcmp(arg, "--max-ram") == 0) {
            if (parse_mib_bytes(value, &options->max_ram_bytes) != 0)
                return -1;
        } else if (strcmp(arg, "--desc-limit") == 0) {
            if (parse_mib_bytes(value, &options->desc_limit_bytes) != 0)
                return -1;
            options->desc_limit_set = 1;
        } else if (strcmp(arg, "--br-samples") == 0) {
            if (parse_u64(value, &options->br_samples) != 0 ||
                options->br_samples == 0u || options->br_samples > UINT32_MAX)
                return -1;
        } else if (strcmp(arg, "--br-mode") == 0) {
            /* Tested before the --br- branch below, which would otherwise
               claim the prefix. */
            if (strcmp(value, "sampled") == 0)
                options->br_mode = PE_BR_SAMPLED;
            else if (strcmp(value, "exact") == 0)
                options->br_mode = PE_BR_EXACT;
            else if (strcmp(value, "auto") == 0)
                options->br_mode = PE_BR_AUTO;
            else {
                fprintf(stderr, "invalid --br-mode value: %s "
                                "(sampled, exact or auto)\n", value);
                return -1;
            }
        } else if (strncmp(arg, "--br-priority-", 14) == 0) {
            /* Issue #271: --br-priority-policy, --br-priority-min-visits,
               --br-priority-epsilon, --br-priority-buckets,
               --br-priority-bucket-ratio, --br-priority-aging-interval,
               --br-priority-assumed-stderr.  Tested before the --br- branch
               below, which would otherwise claim the prefix. */
            if (pe_work_priority_parse_option(&options->br_priority, arg + 14,
                                              value) != 0) {
                fprintf(stderr, "invalid %s value: %s\n", arg, value);
                return -1;
            }
        } else if (strncmp(arg, "--br-", 5) == 0) {
            /* Issue #257: --br-min-samples, --br-max-samples,
               --br-check-interval, --br-confidence, --br-absolute-tolerance,
               --br-relative-tolerance. */
            if (pe_br_sampling_parse_option(&options->br_sampling, arg + 5,
                                            value) != 0) {
                fprintf(stderr, "invalid %s value: %s\n", arg, value);
                return -1;
            }
        } else if (strcmp(arg, "--target-mbb") == 0) {
            char *end = NULL;
            double target;
            errno = 0;
            target = strtod(value, &end);
            if (errno || end == value || *end != '\0' || target < 0.0)
                return -1;
            options->target_mbb = target;
        } else if (strcmp(arg, "--target-nash-conv-mbb") == 0 ||
                   strcmp(arg, "--target-max-br-gap-mbb") == 0) {
            char *end = NULL;
            double target;
            errno = 0;
            target = strtod(value, &end);
            if (errno || end == value || *end != '\0' || target < 0.0)
                return -1;
            if (arg[9] == 'n')
                options->target_nash_conv_mbb = target;
            else
                options->target_max_br_gap_mbb = target;
        } else if (strcmp(arg, "--exploitability-interval") == 0) {
            if (parse_u64(value, &options->exploitability_interval) != 0 ||
                options->exploitability_interval == 0u)
                return -1;
} else if (strcmp(arg, "--checkpoint") == 0) {
            options->checkpoint_path = value;
        } else if (strcmp(arg, "--resume") == 0) {
            options->resume_path = value;
        } else if (strcmp(arg, "--checkpoint-interval") == 0) {
            if (parse_u64(value,&options->checkpoint_interval) != 0)
                return -1;
        } else if (strcmp(arg, "--seed") == 0) {
            if (parse_u64(value, &options->seed) != 0) return -1;
        } else if (strcmp(arg, "--interactive") == 0) {
            options->interactive = 1;
            continue;
        } else if (strcmp(arg, "--query-board") == 0) {
            options->query_board = value;
        } else if (strcmp(arg, "--board-abstraction") == 0) {
            options->board_abstraction = value;
        } else if (strcmp(arg, "--report-rows") == 0) {
            uint64_t rows;
            if (parse_u64_allow_zero(value, &rows) != 0) return -1;
            options->report_rows = (size_t)rows;
        } else if (strcmp(arg, "--ev-samples") == 0) {
            uint64_t samples;
            if (parse_u64(value, &samples) != 0 ||
                (samples > 0u && samples < 2u) ||
                samples > PE_EXTERNAL_ACTION_EV_MAX_SAMPLES)
                return -1;
            options->ev_samples = (uint32_t)samples;
        } else if (strcmp(arg, "--ev-output") == 0) {
            options->ev_output = value;
        } else if (strcmp(arg, "--street") == 0) {
            options->street = value;
        } else if (strcmp(arg, "--board") == 0) {
            options->board = value;
        } else if (strcmp(arg, "--pot") == 0) {
            if (parse_positive_double(value, &options->pot) != 0) return -1;
            options->have_pot = 1;
        } else if (strcmp(arg, "--root-posts") == 0) {
            const char *cursor = value;
            options->root_post_count = 0;
            while (*cursor) {
                size_t length = 0u;
                char number[64];
                while (cursor[length] != '\0' && cursor[length] != ',') {
                    if (length + 1u >= sizeof(number))
                        return -1;
                    number[length] = cursor[length];
                    ++length;
                }
                if (length == 0u ||
                    options->root_post_count >= PE_PREFLOP_ALLIN_MAX_PLAYERS)
                    return -1;
                number[length] = '\0';
                if (parse_nonnegative_double(
                        number,
                        &options->root_posts[options->root_post_count]) != 0)
                    return -1;
                ++options->root_post_count;
                if (cursor[length] == '\0')
                    break;
                if (cursor[length + 1u] == '\0')
                    return -1;
                cursor += length + 1u;
            }
            options->have_root_posts = options->root_post_count > 0;
        } else if (strcmp(arg, "--root-dead-money") == 0) {
            if (parse_nonnegative_double(value, &options->root_dead_money) != 0)
                return -1;
            options->have_root_dead_money = 1;
        } else if (strcmp(arg, "--to-act") == 0) {
            uint64_t seat;
            if (parse_u64(value, &seat) != 0) return -1;
            options->to_act = (int)seat;
            options->have_to_act = 1;
        } else if (strcmp(arg, "--output") == 0) options->output = value;
        else if (strcmp(arg, "--tree") == 0) options->tree = value;
        else if (strcmp(arg, "--algorithm") == 0) {
            options->algorithm = pe_preset_from_name(value);
            if (options->algorithm == PE_PRESET_COUNT) return -1;
        } else if (strcmp(arg, "--policy") == 0) {
            options->policy = pe_policy_from_name(value);
            if (options->policy == PE_POLICY_COUNT) return -1;
        } else if (strcmp(arg, "--sampling-policy") == 0) {
            if (pe_sampling_policy_parse(value, &options->sampling_policy) != 0) {
                fprintf(stderr, "unknown sampling policy: %s\n", value);
                return -1;
            }
        } else if (strcmp(arg, "--street-replicates") == 0) {
            /* "1,2,4,8": chance draws per visit, preflop..river. A street left
               at 0 (or the table truncated) keeps the standard single draw. */
            int street = 0;
            const char *cursor = value;
            while (street < PE_SAMPLING_STREET_COUNT && *cursor) {
                char *end = NULL;
                long parsed = strtol(cursor, &end, 10);
                if (end == cursor || parsed < 0 || parsed > UINT16_MAX)
                    return -1;
                options->street_replicates[street++] = (uint16_t)parsed;
                cursor = *end == ',' ? end + 1 : end;
            }
            if (*cursor || street == 0) {
                fprintf(stderr, "invalid street replicate table: %s\n", value);
                return -1;
            }
        } else if (strncmp(arg, "--adaptive-", 11) == 0) {
            if (pe_adaptive_sampling_parse_option(&options->adaptive, arg + 11,
                                                  value) != 0) {
                fprintf(stderr, "invalid %s value: %s\n", arg, value);
                return -1;
            }
            options->have_adaptive = 1;
        } else if (strcmp(arg, "--lambda") == 0) {
            if (parse_positive_double(value, &options->exponential_lambda) != 0)
                return -1;
        } else if (strcmp(arg, "--alpha") == 0) {
            if (parse_nonnegative_double(value, &options->dcfr_alpha) != 0)
                return -1;
            options->have_dcfr_alpha = 1;
        } else if (strcmp(arg, "--beta") == 0) {
            if (parse_nonnegative_double(value, &options->dcfr_beta) != 0)
                return -1;
            options->have_dcfr_beta = 1;
        } else if (strcmp(arg, "--gamma") == 0) {
            if (parse_nonnegative_double(value, &options->dcfr_gamma) != 0)
                return -1;
            options->have_dcfr_gamma = 1;
        } else if (strcmp(arg, "--dcfr-schedule") == 0) {
            if (pe_dcfr_schedule_parse(value, &options->dcfr_schedule) != 0) {
                fprintf(stderr, "unknown DCFR schedule: %s\n", value);
                return -1;
            }
        } else if (strcmp(arg, "--dcfr-horizon") == 0) {
            if (parse_u64(value, &options->dcfr_schedule_horizon) != 0 ||
                options->dcfr_schedule_horizon == 0u)
                return -1;
        } else if (strcmp(arg, "--backend") == 0) {
            options->backend = pe_compute_kind_from_name(value);
            if (options->backend == PE_COMPUTE_COUNT) return -1;
        } else if (strcmp(arg, "--precision") == 0) {
            options->precision = pe_precision_from_name(value);
            if (options->precision == PE_PREC_COUNT) return -1;
        } else if (strcmp(arg, "--memory-policy") == 0) {
            options->memory_policy = pe_storage_policy_from_name(value);
            if (options->memory_policy == PE_STORAGE_POLICY_COUNT) return -1;
        } else if (strcmp(arg, "--threads") == 0) {
            uint64_t threads;
            if (parse_u64(value, &threads) != 0 || threads > INT_MAX) return -1;
            options->cpu_threads = (int)threads;
        } else if (strcmp(arg, "--show-capabilities") == 0) {
            options->show_capabilities = 1;
            continue;
        }
        else {
            fprintf(stderr, "unknown option: %s\n", arg);
            return -1;
        }
        ++i;
    }
    if (options->ev_output && options->ev_samples == 0u)
    {
        fprintf(stderr, "--ev-output requires --ev-samples greater than zero\n");
        return -1;
    }
    if (options->ev_output && options->output &&
        strcmp(options->ev_output, options->output) == 0)
    {
        fprintf(stderr, "--ev-output and --output must use different files\n");
        return -1;
    }
    if (parse_variant(options->game) == (pe_preflop_variant_t)-1 ||
        options->players < 2 || options->players > PE_PREFLOP_ALLIN_MAX_PLAYERS ||
        options->big_blind < options->small_blind ||
        options->ante < 0.0 || options->ante >= options->big_blind ||
        options->stack <= options->big_blind || options->cpu_threads < 0)
        return -1;
    if (!preflop_algorithm_supported(options->algorithm)) {
        fprintf(stderr,
                "preflop Lane B requires a sampled preset: external-mccfr, "
                "external-dcfr, outcome-mccfr or external-ecfr; '%s' is a "
                "full-tree preset and is not silently remapped\n",
                pe_preset_name(options->algorithm));
        return -1;
    }
    return 0;
}

static const char *guarantee_name(pe_guarantee_t guarantee)
{
    switch (guarantee) {
    case PE_GUARANTEE_UNSPECIFIED: return "unspecified";
    case PE_GUARANTEE_NASH: return "nash";
    case PE_GUARANTEE_NO_REGRET_ONLY: return "no-regret-only";
    case PE_GUARANTEE_EMPIRICAL: return "empirical";
    default: return "unspecified";
    }
}

/* The solved root, as the game plays it.  stack/small_blind/big_blind/ante
 * above are the command line; a Monker header (seats, posts, stacks, dead
 * money) or a postflop root replaces them, and only this object says so. */
static void write_report_root(FILE *file, const options_t *options,
                              const pe_preflop_allin_rules_t *rules,
                              const pe_preflop_allin_game_t *game)
{
    pe_preflop_root_view_t root;
    const char *source = rules->has_root_posts ? "explicit-posts"
                       : rules->root_street != 0 ? "postflop"
                       : "blinds";
    if (pe_preflop_allin_root_view(game, &root) != 0)
        return;
    fprintf(file,
            "\"root\":{\"source\":\"%s\",\"street\":%d,\"first_to_act\":%d,"
            "\"pot\":%.17g,\"dead_money\":%.17g,\"min_raise\":%.17g,"
            "\"posts\":[",
            source, root.street, root.first_to_act, root.pot,
            root.dead_money, root.min_raise);
    for (int player = 0; player < options->players; ++player)
        fprintf(file, "%s%.17g", player ? "," : "", root.posts[player]);
    fprintf(file, "],\"stacks\":[");
    for (int player = 0; player < options->players; ++player)
        fprintf(file, "%s%.17g", player ? "," : "",
                root.posts[player] + root.behind[player]);
    fprintf(file, "]},");
}

static void write_report(const char *path, const options_t *options,
                         const pe_preflop_allin_rules_t *rules,
                         const pe_preflop_allin_game_t *game,
                         uint64_t game_fingerprint,
                         const pe_metrics_t *metrics, pe_progress_t *progress,
                         size_t infosets, simd_capability_t detected_simd,
                         int metrics_measured)
{
    FILE *file = fopen(path, "w");
    if (!file)
    {
        fprintf(stderr, "cannot write %s: %s\n", path, strerror(errno));
        return;
    }
    /* The same value the checkpoint stores as its game hash.  A report can
     * name another splash game, but it cannot pretend to be this one. */
    char fingerprint_hex[19];
    i_format_hex64(fingerprint_hex, game_fingerprint);
    fprintf(file, "{\"schema\":\"pe-preflop-solve/v1\","
                  "\"game_fingerprint\":\"%s\",", fingerprint_hex);
    write_report_root(file, options, rules, game);
    fprintf(file,
        "\"game\":\"%s\",\"players\":%d,"
        "\"algorithm\":\"%s\",\"dcfr_schedule\":\"%s\","
        "\"dcfr_horizon\":%" PRIu64 ",\"backend\":\"%s\","
        "\"backend_validated\":true,\"precision\":\"%s\","
        "\"memory_policy\":\"%s\","
        "\"simd_detected\":\"%s\",\"simd_cfr_integrated\":false,"
        "\"iterations\":%" PRIu64 ",\"showdown_samples\":%d,"
        "\"stack\":%.17g,\"small_blind\":%.17g,\"big_blind\":%.17g,\"ante\":%.17g,"
        "\"allow_nonallin_call\":%s,\"postflop_streets\":%s,\"br_samples\":%" PRIu64 ",\"infosets\":%zu,"
        "\"progress\":{\"iteration\":%" PRIu64 ",\"complete\":%s},"
        "\"metrics\":{\"guarantee\":\"%s\",\"exploitability_raw\":%.17g,"
        "\"exploitability_mbb_per_game\":%.17g,\"big_blind\":%.17g,"
        "\"br_mode\":\"%s\","
        "\"br_estimator\":\"%s\","
        "\"nash_conv\":%.17g,\"nash_conv_unit\":\"%s\","
        "\"nash_conv_mbb_per_game\":%.17g,"
        "\"max_br_gap\":%.17g,\"mean_br_gap\":%.17g,"
        "\"sample_count\":%" PRIu64 ",\"seed\":%" PRIu64
        ",\"measurement_iteration\":%" PRIu64
        ",\"metrics_available\":%s},"
        "\"memory\":{\"total_infosets\":%zu,"
        "\"storage_bytes\":%llu,\"adapter_bytes\":%llu,"
        "\"hash_index_bytes\":%llu,\"metadata_bytes\":%llu,"
        "\"regret_bytes\":%llu,\"average_bytes\":%llu,"
        "\"other_values_bytes\":%llu,\"staging_bytes\":%llu,"
        "\"allocator_overhead_bytes\":%llu,"
        "\"retained_strategy_bytes\":%llu,\"recomputable_strategy_bytes\":%llu,"
        "\"recompute_calls\":%llu,\"bytes_saved_vs_full\":%llu,"
        "\"bytes_per_infoset\":%.17g,"
        "\"bytes_per_strategy_slot\":%.17g}}\n",
        options->game, options->players, pe_preset_name(options->algorithm),
        pe_dcfr_schedule_name(options->dcfr_schedule),
        options->dcfr_schedule_horizon,
        pe_compute_kind_name(options->backend),
        pe_precision_name(options->precision),
        pe_storage_policy_name(metrics->storage_memory_policy),
        pe_runtime_simd_name(detected_simd),
        options->iterations,
        options->showdown_samples, options->stack,
        options->small_blind, options->big_blind, options->ante,
        options->allow_nonallin_call ? "true" : "false",
        options->postflop_streets ? "true" : "false", options->br_samples,
        infosets,
        progress->iteration, progress->complete ? "true" : "false",
        guarantee_name(metrics->guarantee), metrics->exploitability_raw,
        metrics->exploitability_mbb_per_game, options->big_blind,
        pe_br_mode_name(metrics->br_mode),
        /* Issue #274: the archived report names the estimator behind the
           exploitability, exactly as the stdout line does, so a JSON report
           produced under the confidence-guided default is distinguishable
           from one produced with --br-max-samples 0 without knowing the
           configuration that wrote it. */
        pe_br_sampling_enabled(&options->br_sampling)
            ? "confidence-guided" : "one-rollout",
        metrics->nash_conv, pe_metric_unit_name(metrics->nash_conv_unit),
        metrics->nash_conv_mbb_per_game,
        metrics->max_br_gap, metrics->mean_br_gap,
        metrics->sample_count, metrics->seed, metrics->measurement_iteration,
        metrics_measured ? "true" : "false",
        metrics->storage_memory.total_infosets,
        (unsigned long long)metrics->storage_memory.storage_bytes,
        (unsigned long long)metrics->adapter_bytes,
        (unsigned long long)metrics->storage_memory.hash_index_bytes,
        (unsigned long long)metrics->storage_memory.metadata_bytes,
        (unsigned long long)metrics->storage_memory.regret_bytes,
        (unsigned long long)metrics->storage_memory.average_bytes,
        (unsigned long long)metrics->storage_memory.other_values_bytes,
        (unsigned long long)metrics->storage_memory.staging_bytes,
        (unsigned long long)metrics->storage_memory.allocator_overhead_bytes,
        (unsigned long long)metrics->storage_memory.retained_strategy_bytes,
        (unsigned long long)metrics->storage_memory.recomputable_strategy_bytes,
        (unsigned long long)metrics->recompute_calls,
        (unsigned long long)metrics->bytes_saved_vs_full,
        metrics->storage_memory.bytes_per_infoset,
        metrics->storage_memory.bytes_per_strategy_slot);
    fclose(file);
}

/* A bounded, read-only walk. No terminal values, policy updates or solver
 * storage are requested. The observed shape is not a bound on future visits. */
#define PREFLIGHT_NODE_LIMIT 4096u
#define PREFLIGHT_ROOT_DRAWS 4u
#define PREFLIGHT_DEPTH_LIMIT 128u
typedef struct { uint64_t key; uint16_t actions; } preflight_row_t;
typedef struct {
    preflight_row_t *rows;
    size_t count, visited, roots;
    int limited, failed;
    pe_rng_t rng;
} preflight_probe_t;

static int preflight_visit(const pe_external_game_t *game, const void *state,
                           unsigned depth, preflight_probe_t *probe)
{
    if (!state) { probe->failed = 1; return 0; }
    if (depth >= PREFLIGHT_DEPTH_LIMIT || probe->visited >= PREFLIGHT_NODE_LIMIT)
    { probe->limited = 1; return 0; }
    ++probe->visited;
    if (game->is_terminal(state, game->user)) return 1;
    if (game->acting_player(state, game->user) < 0)
    {
        pe_chance_sample_t sample;
        const void *child;
        memset(&sample, 0, sizeof(sample));
        if (!game->sample_chance_child) { probe->failed = 1; return 0; }
        child = game->sample_chance_child(state, &probe->rng, &sample, game->user);
        int ok = preflight_visit(game, child, depth + 1u, probe);
        if (child && game->release_state) game->release_state(child, game->user);
        return ok;
    }
    uint16_t actions = game->action_count(state, game->user);
    if (!actions || !game->infoset_key) { probe->failed = 1; return 0; }
    probe->rows[probe->count].key = game->infoset_key(state, game->user);
    probe->rows[probe->count++].actions = actions;
    for (uint16_t a = 0; a < actions; ++a)
    {
        const void *child = game->apply_action(state, a, game->user);
        int ok = preflight_visit(game, child, depth + 1u, probe);
        if (child && game->release_state) game->release_state(child, game->user);
        if (!ok) return 0;
    }
    return 1;
}

static int preflight_row_compare(const void *left, const void *right)
{
    uint64_t a = ((const preflight_row_t *)left)->key;
    uint64_t b = ((const preflight_row_t *)right)->key;
    return (a > b) - (a < b);
}

/* A sampled game grows its infoset store during traversal. The imported
 * tree's node count alone cannot bound the number of private/public keys. */
static int write_sampled_preflight(const options_t *options,
                                   const pe_preflop_allin_rules_t *rules,
                                   pe_preflop_allin_game_t *game,
                                   const mpf_tree_def_t *tree,
                                   pe_range_t *const *ranges, uint64_t fingerprint)
{
    const pe_external_game_t *external = pe_preflop_allin_external(game);
    size_t adapter_bytes;
    size_t decisions = 0u, actions = 0u;
    size_t unique = 0u;
    uint64_t slots = 0u, observed_bytes = 0u;
    preflight_probe_t probe = {0};
    int estimated = 0;
    char identity[19];
    if (!external || options->resume_path != NULL)
    {
        fprintf(stderr, "preflight requires a fresh sampled game; resume is not supported\n");
        return 1;
    }
    if (tree)
        for (int i = 0; i < tree->node_count; ++i)
            if (tree->nodes[i].type == MPF_TREE_NODE_PLAYER)
            {
                ++decisions;
                actions += (size_t)tree->nodes[i].action_count;
            }
    probe.rows = calloc(PREFLIGHT_NODE_LIMIT, sizeof(*probe.rows));
    if (!probe.rows) return 1;
    pe_rng_seed(&probe.rng, options->seed);
    /* Descriptions are unnecessary for this inspection. The adapter can
       record one entry before its limit is reached. */
    pe_preflop_allin_game_set_desc_limit(game, 1u);
    while (probe.roots < PREFLIGHT_ROOT_DRAWS && !probe.failed && !probe.limited)
    {
        if (!preflight_visit(external, external->root, 0u, &probe)) break;
        ++probe.roots;
    }
    qsort(probe.rows, probe.count, sizeof(*probe.rows), preflight_row_compare);
    for (size_t i = 0; i < probe.count; ++i)
    {
        if (i && probe.rows[i].key == probe.rows[i-1u].key)
        {
            if (probe.rows[i].actions != probe.rows[i-1u].actions) probe.failed = 1;
            continue;
        }
        ++unique;
        slots += probe.rows[i].actions;
    }
    if (!probe.failed && unique && slots &&
        pe_storage_reserved_estimate(unique, slots, options->precision, 2u, &observed_bytes) == 0)
        estimated = 1;
    free(probe.rows);
    adapter_bytes = external->footprint_bytes ? external->footprint_bytes(external->user) : 0u;
    i_format_hex64(identity, fingerprint);
    printf("preflight={\"schema\":\"pe-sampled-preflight/v1\",\"game_fingerprint\":\"%s\","
           "\"verdict\":\"indeterminate\",\"reason\":\"sampled infoset growth is unknown\","
           "\"precision\":\"%s\",\"memory_policy\":\"%s\",\"iterations\":%llu,"
           "\"host_budget_bytes\":%llu,\"adapter_recorded_bytes\":%zu,"
           "\"peak_host_bytes\":null,\"infosets\":null,\"slots\":null,"
           "\"checkpoint_bytes\":null,\"imported_tree\":",
           identity, pe_precision_name(options->precision),
           pe_storage_policy_name(options->memory_policy), (unsigned long long)options->iterations,
           (unsigned long long)options->max_ram_bytes, adapter_bytes);
    if (tree)
        printf("{\"nodes\":%d,\"decision_nodes\":%zu,\"action_edges\":%zu}",
               tree->node_count, decisions, actions);
    else
        printf("null");
    printf(",\"range_combos\":[");
    for (int p = 0; p < options->players; ++p)
    {
        if (p) putchar(',');
        /* Complete ranges are sampled directly and have no materialized range. */
        if (ranges[p]) printf("%zu", ranges[p]->count);
        else printf("null");
    }
    printf("],\"probe\":{\"root_draws_completed\":%zu,\"nodes_visited\":%zu,"
           "\"node_limit\":%u,\"depth_limit\":%u,\"limited\":%s,\"failed\":%s,"
           "\"observed_infosets\":%zu,\"observed_slots\":%llu,"
           "\"storage_arrays\":2,\"observed_storage_estimate_bytes\":",
           probe.roots, probe.visited, PREFLIGHT_NODE_LIMIT, PREFLIGHT_DEPTH_LIMIT,
           probe.limited ? "true" : "false", probe.failed ? "true" : "false", unique, (unsigned long long)slots);
    if (estimated) printf("%llu", (unsigned long long)observed_bytes); else printf("null");
    printf("},");
    write_report_root(stdout, options, rules, game);
    printf("\"training_started\":false,\"units\":\"bytes\"}\n");
    return 3;
}

int main(int argc, char **argv)
{
    options_t options;
    pe_range_t *ranges[PE_PREFLOP_ALLIN_MAX_PLAYERS] = {NULL};
    pe_preflop_allin_rules_t rules;
    pe_preflop_allin_game_t *game = NULL;
    /* Assigned once the root rules are final.  Declared here, not at the
     * assignment, because main has goto fail cleanups after that point and a
     * jump may not skip a variable's initialization. */
    uint64_t game_fingerprint = 0u;
    pe_solver_config_t config;
    pe_solver_deps_t deps;
    pe_telemetry_ops_t telemetry_sink;
    pe_solver_t *solver = NULL;
    pe_solver_status_t status;
    pe_progress_t progress = {0};
    pe_metrics_t metrics = {0};
    /* Issue #249: pe_solver_metrics() fills the whole struct and reports a
       missing convergence measurement through its status. Keeping the status
       is what lets the guarantee line say the block was never measured,
       instead of printing a zero that reads as a measurement. */
    pe_solver_status_t metrics_status = PE_SOLVER_ERR_NULL_ARGUMENT;
    int metrics_measured = 0;
    StdDeck_CardMask dead;
    pe_preflop_variant_t variant;
    mpf_tree_def_t *tree = NULL;
    pe_monker_tree_header_t tree_header;
    simd_capability_t detected_simd = SIMD_NONE;

    /* MSVC's UCRT rejects a zero-sized line buffer.  The CLI flushes its
     * progress output explicitly, so unbuffered output is portable here. */
    setvbuf(stdout, NULL, _IONBF, 0);
    setvbuf(stderr, NULL, _IONBF, 0);

    {
        int option_status = parse_options(argc, argv, &options);
        if (option_status == 1)
            return 0;
        if (option_status != 0) {
        usage(stderr);
            return 2;
        }
    }
    /* A dead money amount can stand alone: the classic blind root plus a
     * room-funded splash needs no per-seat post.  Seat-by-seat posts still
     * need their matching amount and a preflop JSON tree. */
    if (options.have_root_posts &&
        (!options.have_root_dead_money || !options.tree ||
         !tree_path_is_json(options.tree) ||
         options.root_post_count != options.players ||
         (options.street && strcmp(options.street, "preflop") != 0)))
    {
        fprintf(stderr,
                "explicit root posts require matching --root-posts and "
                "--root-dead-money with a preflop JSON tree\n");
        return 2;
    }
    if (!options.have_root_posts && options.have_root_dead_money &&
        options.street && strcmp(options.street, "preflop") != 0)
    {
        fprintf(stderr,
                "--root-dead-money without --root-posts roots the preflop "
                "from the blinds; --street %s posts nothing\n",
                options.street);
        return 2;
    }
    if (options.show_capabilities)
    {
        pe_runtime_capabilities_t runtime;
        if (pe_runtime_probe(&runtime) != 0)
            return 1;
        printf("runtime cpus=%u openmp=%s simd=%s\n",
               runtime.logical_cpus, runtime.openmp_available ? "yes" : "no",
               pe_runtime_simd_name(runtime.simd));
        printf("simd_solver_path=not-integrated (SIMD is used by equity/terminal adapters; "
               "CFR regret traversal remains scalar)\n");
        printf("lane_b_algorithms=external-mccfr,external-dcfr,outcome-mccfr,external-ecfr\n");
        printf("lane_a_algorithms=cfr,cfr+,dcfr,mccfr (full-tree adapter pending)\n");
        for (int i = 0; i < PE_COMPUTE_COUNT; ++i)
        {
            char line[256];
            pe_runtime_backend_status(&runtime.backends[i], line, sizeof(line));
            printf("%s\n", line);
        }
        return 0;
    }
    {
        pe_runtime_capabilities_t runtime;
        const pe_runtime_backend_info_t *backend;
        if (pe_runtime_probe(&runtime) != 0)
            return 1;
        detected_simd = runtime.simd;
        if (options.backend == PE_COMPUTE_AUTO)
        {
            options.backend = pe_runtime_recommended_backend(&runtime);
            if (options.backend == PE_COMPUTE_AUTO)
            {
                fprintf(stderr, "no validated runtime solver backend is available\n");
                return 2;
            }
            printf("backend_auto_resolved=%s\n",
                   pe_compute_kind_name(options.backend));
        }
        backend = &runtime.backends[options.backend];
        if (!backend->runtime_available || !backend->validated)
        {
            fprintf(stderr, "backend refused: %s (%s)\n",
                    pe_compute_kind_name(options.backend), backend->reason);
            return 2;
        }
    }
    variant = parse_variant(options.game);
    memset(&tree_header, 0, sizeof(tree_header));
    int root_street = parse_street_name(options.street);
    mask_t board_mask = 0u;
    int complete_ranges = 1;
    uint8_t complete_mask = 0u;
    int interrupted = 0;
    if (root_street < 0)
    {
        fprintf(stderr, "unknown --street '%s' (want preflop, flop, turn or river)\n",
                options.street ? options.street : "(null)");
        goto fail;
    }
    if (root_street == 0 && options.board)
    {
        fprintf(stderr, "--board needs a flop, turn or river --street\n");
        goto fail;
    }
    if (root_street != 0)
    {
        int need;
        if (!options.board)
        {
            fprintf(stderr, "--street %s needs --board CARDS\n",
                    options.street);
            goto fail;
        }
        board_mask = string_to_mask(options.board);
        need = street_board_cards(root_street);
        if (mask_popcount(board_mask) != (uint32_t)need)
        {
            fprintf(stderr, "--board must hold exactly %d cards for %s\n",
                    need, options.street);
            goto fail;
        }
        if (!options.have_pot)
        {
            fprintf(stderr, "--street %s needs --pot BB\n", options.street);
            goto fail;
        }
    }
    if (options.tree)
    {
        if (tree_path_is_json(options.tree))
        {
            mpf_tree_error_t json_error = {0};
            tree = mpf_tree_load_json_file(options.tree, &json_error);
            if (!tree || !infer_json_tree_header(tree, &tree_header))
            {
                fprintf(stderr, "could not load tree JSON %s: %s\n",
                        options.tree,
                        json_error.message[0] ? json_error.message
                                              : "invalid JSON tree header");
                goto fail;
            }
        }
        else
        {
            pe_monker_status_t tree_status = pe_monker_tree_read_header(
                options.tree, &tree_header);
            if (tree_status == PE_MONKER_OK)
                tree_status = pe_monker_tree_load(options.tree, &tree);
            if (tree_status != PE_MONKER_OK || !tree)
            {
                fprintf(stderr, "could not load Monker tree %s: %s\n",
                        options.tree, pe_monker_status_string(tree_status));
                goto fail;
            }
        }
        if (tree_header.street != (uint32_t)root_street ||
            tree_header.player_count != (uint32_t)options.players)
        {
            fprintf(stderr,
                    "tree street must match --street %s and contain %d players (got street=%u players=%u)\n",
                    options.street ? options.street : "preflop",
                    options.players, tree_header.street, tree_header.player_count);
            goto fail;
        }
        if (options.have_root_posts &&
            (root_street != 0 || !tree_path_is_json(options.tree) ||
             !options.have_root_dead_money ||
             options.root_post_count != options.players))
        {
            fprintf(stderr,
                    "--root-posts and --root-dead-money require a preflop "
                    "JSON tree and one post per player\n");
            goto fail;
        }
        /* A tree may span several streets: when the round-closing action of
         * one street wires into a player node on the next, the board is dealt
         * and the tree carries on there.  Later-street nodes are therefore
         * fine.  Nodes on a street EARLIER than the root are the unreachable
         * ones -- play never walks backwards. */
        {
            uint32_t unreachable_nodes = 0u;
            char census[160];
            size_t census_used = 0u;
            uint32_t street_nodes[5] = {0u, 0u, 0u, 0u, 0u};
            static const char *names[5] = {"PRE", "FLOP", "TURN", "RIVER", "SHOWDOWN"};
            if (tree && tree->nodes && tree->node_count > 0)
            {
                for (int ni = 0; ni < tree->node_count; ++ni)
                {
                    if (tree->nodes[ni].type == MPF_TREE_NODE_PLAYER &&
                        (int)tree->nodes[ni].street < root_street)
                        ++unreachable_nodes;
                    if (tree->nodes[ni].type == MPF_TREE_NODE_PLAYER &&
                        (int)tree->nodes[ni].street >= 0 &&
                        (int)tree->nodes[ni].street < 5)
                        ++street_nodes[(int)tree->nodes[ni].street];
                }
            }
            census[0] = '\0';
            for (int street = 0; street < 5; ++street)
            {
                if (street_nodes[street] == 0u)
                    continue;
                census_used += (size_t)snprintf(census + census_used,
                                                sizeof(census) - census_used,
                                                "%s%s=%u", census_used ? " " : "",
                                                names[street], street_nodes[street]);
                if (census_used + 1u >= sizeof(census))
                    break;
            }
            printf("tree_streets=%s\n",
                   census[0] ? census : "none");
            {
                int streets_with_nodes = 0;
                for (int street = 0; street < 5; ++street)
                    streets_with_nodes += street_nodes[street] > 0u;
                /* An exact board key on a multi-street tree has no bound:
                 * every runout the solve has not seen yet becomes a new
                 * infoset, for as long as the run lasts.  Measured on
                 * nlhe_hu_full: "none" grows ~25 infosets per iteration and
                 * never settles, while "large" reaches 75 801 infosets by
                 * 500k iterations and 77 210 by 2M -- 1.9% more for four
                 * times the work, i.e. the whole space, at constant memory.
                 * Say so before the run rather than when it runs out. */
                if (streets_with_nodes > 1 &&
                    parse_board_abstraction(options.board_abstraction) == 0)
                    printf("warning=unbounded_state_space streets=%d"
                           " abstraction=none  A multi-street tree with an"
                           " exact board key adds infosets for as long as it"
                           " runs and can only end on the memory budget."
                           "  --board-abstraction large bounds it (~77k"
                           " infosets on this tree, reached by 500k"
                           " iterations); detailed keeps ranks and bounds it"
                           " far higher.\n", streets_with_nodes);
            }
            fflush(stdout);
            if (unreachable_nodes > 0u)
            {
                fprintf(stderr,
                        "warning: tree holds %u decision node(s) on a street "
                        "before the %s root; play never walks backwards, so "
                        "those are unreachable.\n",
                        unreachable_nodes,
                        options.street ? options.street : "preflop");
            }
        }
    }
    StdDeck_CardMask_RESET(dead);
    /* A player whose range is "100%"/"random" holds any hand and has no
     * combo list to parse -- which is exactly what makes the 5- and 6-card
     * games solvable.  Such a player is compatible with the rest of the
     * table holding an explicit range: the deal sampler draws the complete
     * players from the live deck after the explicit ones, at the same
     * importance weight, so a mixed spot no longer needs the full range
     * materialised. */
    for (int player = 0; player < options.players; ++player)
        if (range_is_complete(options.range[player]))
            complete_mask |= (uint8_t)(1u << player);
    complete_ranges =
        (complete_mask == (uint8_t)((1u << options.players) - 1u));
    for (int player = 0; player < options.players; ++player) {
        enum_game_t range_game = variant == PE_PREFLOP_HOLDEM ? game_holdem
            : variant == PE_PREFLOP_PLO4 ? game_omaha
            : variant == PE_PREFLOP_PLO5 ? game_omaha5 : game_omaha6;
        if (complete_mask & (uint8_t)(1u << player))
            continue;   /* any hand: nothing to parse or materialise */
        if (pe_solver_range_parse(range_game, options.range[player], dead,
                                  &ranges[player]) != PE_SOLVER_OK ||
            !ranges[player]) {
            fprintf(stderr, "invalid %s range%d: %s\n", options.game, player,
                    options.range[player]);
            if (variant == PE_PREFLOP_PLO5 || variant == PE_PREFLOP_PLO6)
            {
                int n = variant == PE_PREFLOP_PLO5 ? 5 : 6;
                fprintf(stderr,
                        "note: %s ranges accept\n"
                        "  - a complete hand: %s\n"
                        "  - a ProPokerTools rank pattern, 'x' for any rank: %s\n"
                        "  - a rank pattern with a suit shape: %s\n"
                        "  - the full range: 100%%\n"
                        "A pattern is refused when it expands past %u combos "
                        "(AAxxxx alone is 1.4M); narrow it, e.g. AAKxxx "
                        "instead of AAxxxx.\n"
                        "Suit suffixes (ds/ss/ts/qs/r) are 4-card notation and "
                        "are not accepted for %d-card hands.  Write the suit "
                        "structure instead, as the sizes of the non-empty "
                        "suit groups largest first: %s.\n",
                        options.game,
                        n == 5 ? "AsKsQd3c9h" : "AsKsQd3c9h8d",
                        n == 5 ? "AAxxx, AKQxx, AAKKx" : "AKQJxx, AAKKxx",
                        n == 5 ? "AAxxx[suits=2-2-1], AAKKx[suits=2-2-1]"
                               : "AAKKxx[suits=2-2-2], AKQJxx[suits=2-2-1-1]",
                        (unsigned)500000, n,
                        n == 5 ? "AAxxx[suits=2-2-1] is two suits of two and a "
                                 "singleton"
                               : "AAKKxx[suits=2-2-2] is three suits of two");
            }
            goto fail;
        }
    }

    memset(&rules, 0, sizeof(rules));
    rules.variant = variant;
    rules.player_count = options.players;
    for (int player = 0; player < options.players; ++player)
        rules.stacks[player] = options.stack;
    /* Postflop roots use remaining stacks: prefer the tree header's when
     * present, else the --stack value. */
    if (root_street != 0 && tree)
    {
        for (int player = 0; player < options.players; ++player)
            if (tree_header.stacks[player] > 0.0)
                rules.stacks[player] = tree_header.stacks[player];
    }
    rules.small_blind = options.small_blind;
    rules.big_blind = options.big_blind;
    rules.ante = options.ante;
    rules.min_raise = options.min_raise;
    rules.raise_cap = 0;
    rules.raise_count = options.raise_count;
    rules.allow_nonallin_call = options.allow_nonallin_call;
    rules.postflop_streets = options.postflop_streets;
    rules.tree = tree;
    rules.tree_showdown = tree != NULL ? 1 : 0;
    rules.showdown_samples = options.showdown_samples;
    rules.showdown_seed = options.seed;
    rules.complete_ranges = complete_ranges;
    rules.complete_mask = complete_mask;
    {
        int level = parse_board_abstraction(options.board_abstraction);
        if (level < 0)
        {
            fprintf(stderr,
                    "unknown --board-abstraction '%s' (want none, small, "
                    "medium, large, detailed or perfect)\n",
                    options.board_abstraction);
            goto fail;
        }
        rules.board_texture_level = level;
        options.board_texture_level = level;
    }
    rules.root_street = root_street;
    rules.root_board = (uint64_t)board_mask;
    rules.root_pot = options.have_pot ? options.pot : 0.0;
    if (options.have_to_act)
    {
        if (options.to_act >= options.players)
        {
            fprintf(stderr, "--to-act seat %d out of range for %d players\n",
                    options.to_act, options.players);
            goto fail;
        }
        rules.root_to_act = options.to_act;
    }
    else if (tree && tree_header.first_to_act >= 0)
        rules.root_to_act = tree_header.first_to_act;
    else
        rules.root_to_act = 0;
    if (options.have_root_posts)
    {
        rules.has_root_posts = 1;
        rules.root_dead_money = options.root_dead_money;
        rules.root_ante = options.ante;
        for (int player = 0; player < options.players; ++player)
            rules.root_posts[player] = options.root_posts[player];
    }
    else if (options.have_root_dead_money)
        /* Blinds root plus a room-funded splash: no seat is debited. */
        rules.root_dead_money = options.root_dead_money;
    /* A Monker .tree stores no actor per node; the reader labels each one
     * "the next seat", which misses folded and all-in seats.  Let the game
     * replay the tree through the betting engine instead.  JSON trees name
     * their players and keep them. */
    if (tree && !tree_path_is_json(options.tree))
        rules.tree_actors_from_betting = 1;
    /* A native Monker preflop tree is played in Monker's own seat numbering:
     * the header's committed[] posts the blinds on the seats the tree acts
     * for (SB = 1 and BB = 2 past two players, opener = first_to_act), and
     * its dead money goes in the pot.  The classic root would post SB = 0,
     * BB = 1 and open on seat 2, which no multiway node of the tree acts
     * for.  JSON trees keep the classic root. */
    if (root_street == 0 && tree && !tree_path_is_json(options.tree))
    {
        double posts[PE_MONKER_MAX_PLAYERS];
        double stacks[PE_MONKER_MAX_PLAYERS];
        double dead_money = 0.0;
        double ante = 0.0;
        if (pe_monker_tree_preflop_posts(&tree_header, options.small_blind,
                                         options.big_blind, posts, stacks,
                                         &dead_money, &ante) == PE_MONKER_OK)
        {
            rules.has_root_posts = 1;
            rules.root_dead_money = dead_money;
            rules.root_ante = ante;
            printf("tree_seats=monker first_to_act=%d posts=", rules.root_to_act);
            for (int player = 0; player < options.players; ++player)
            {
                rules.root_posts[player] = posts[player];
                if (stacks[player] > 0.0)
                    rules.stacks[player] = stacks[player];
                printf("%s%g", player ? "," : "", posts[player]);
            }
            printf(" stacks=");
            for (int player = 0; player < options.players; ++player)
                printf("%s%g", player ? "," : "", rules.stacks[player]);
            printf(" dead_money=%g ante=%g\n", dead_money, ante);
        }
        else
        {
            /* Falling back to the command-line root would solve a game the
             * header does not describe: its posts, stacks and dead money
             * would be silently dropped. */
            if (!(tree_header.dead_money >= 0.0))
                fprintf(stderr,
                        "could not seat Monker tree %s: its header's dead "
                        "money is negative or non-finite (%g)\n",
                        options.tree, tree_header.dead_money);
            else
                fprintf(stderr,
                        "could not seat Monker tree %s: its header's posts "
                        "give no big blind to anchor on (the big blind seat "
                        "-- seat %d -- is all in from its post, or no seat "
                        "shows the ante and the blind posts do not fit "
                        "--sb/--bb)\n",
                        options.tree, options.players == 2 ? 1 : 2);
            goto fail;
        }
    }
    for (size_t i = 0u; i < sizeof(rules.raise_sizes) / sizeof(rules.raise_sizes[0]); ++i)
        rules.raise_sizes[i] = options.raise_sizes[i];
    /* One fingerprint for the whole run: it keys the checkpoint and it is
     * published in the report, so the two cannot name different games. */
    game_fingerprint = spot_hash(&rules, &options, tree);
    game = pe_preflop_allin_game_create(&rules, ranges);
    if (game)
    {
        /* Give the description table a quarter of the budget by default.  It
         * serves the report only, and a report prints a few thousand rows;
         * the solve's own regrets and average strategy should have the rest.
         * Without the bound the table was 75% of a long solve's memory and
         * the run hit the budget paying to describe rows nobody reads. */
        uint64_t limit = options.desc_limit_set
            ? options.desc_limit_bytes
            : options.max_ram_bytes / 4u;
        pe_preflop_allin_game_set_desc_limit(game, (size_t)limit);
    }
    if (!game) {
        fprintf(stderr, "could not create preflop game\n");
        goto fail;
    }
    /* An exact best response needs chance it can enumerate.  Only a river
     * root over equal-weight Hold'em ranges enumerates today, so a preflop
     * root -- with or without a splash -- always deals by sampling.  Refuse
     * it here with a plain reason: the solver's own failure carries only a
     * status number, which tells a caller nothing it can act on. */
    if (options.br_mode == PE_BR_EXACT)
    {
        const pe_external_game_t *external = pe_preflop_allin_external(game);
        if (!external || !external->chance_outcome_count)
        {
            fprintf(stderr,
                    "The exact best response cannot enumerate the deals of "
                    "this root: only a river root over equal-weight Hold'em "
                    "ranges can be enumerated.  Use --br-mode sampled or "
                    "--br-mode auto.\n");
            goto fail;
        }
    }

    config = pe_solver_config_default();
    config.algorithm.preset = options.algorithm;
    /* The solver skips the policy for outcome sampling (it owns the whole
       trajectory), so accepting the flag there would archive a run whose
       metadata claims an effect it does not have. Restrict to the external
       presets where pe_external_sampling_set_policy actually runs. */
    if (options.sampling_policy != PE_SAMPLING_STANDARD &&
        options.algorithm != PE_PRESET_EXTERNAL_MCCFR &&
        options.algorithm != PE_PRESET_EXTERNAL_DCFR &&
        options.algorithm != PE_PRESET_EXTERNAL_ECFR) {
        fprintf(stderr,
                "--sampling-policy applies only to external-sampling "
                "algorithms (external-mccfr, external-dcfr, external-ecfr)\n");
        goto fail;
    }
    config.algorithm.sampling_policy = options.sampling_policy;
    for (int street = 0; street < PE_SAMPLING_STREET_COUNT; ++street)
        config.algorithm.street_replicates[street] =
            options.street_replicates[street];
    /* Adaptive settings mean nothing to another policy; refuse them rather
       than archive a run whose metadata claims an effect it never had. */
    if (options.have_adaptive &&
        options.sampling_policy != PE_SAMPLING_ADAPTIVE_VARIANCE) {
        fprintf(stderr,
                "--adaptive-* settings need --sampling-policy "
                "adaptive-variance\n");
        goto fail;
    }
    config.algorithm.adaptive = options.adaptive;
    if (options.policy != PE_POLICY_COUNT ||
        fabs(options.exponential_lambda - 1.0) > 1e-15 ||
        options.have_dcfr_alpha || options.have_dcfr_beta || options.have_dcfr_gamma) {
        if (pe_preset_expand(options.algorithm, &config.algorithm) != 0)
            goto fail;
        config.algorithm.preset = PE_PRESET_CUSTOM;
        if (options.policy != PE_POLICY_COUNT) {
            config.algorithm.policy = options.policy;
            if (options.policy == PE_POLICY_EXPONENTIAL)
                config.algorithm.regret = PE_REGRET_LEGACY_EXP;
        }
    }
    config.algorithm.exponential_lambda = options.exponential_lambda;
    if (options.have_dcfr_alpha)
        config.algorithm.dcfr_alpha = options.dcfr_alpha;
    if (options.have_dcfr_beta)
        config.algorithm.dcfr_beta = options.dcfr_beta;
    if (options.have_dcfr_gamma)
        config.algorithm.dcfr_gamma = options.dcfr_gamma;
    config.algorithm.dcfr_schedule = options.dcfr_schedule;
    config.algorithm.dcfr_schedule_horizon = options.dcfr_schedule_horizon;
    config.execution.backend = options.backend;
    config.execution.stages.traversal = options.backend;
    config.execution.stages.update = options.backend;
    config.execution.stages.terminal_eval = options.backend;
    config.execution.precision = options.precision;
    config.execution.storage_policy = options.memory_policy;
    config.execution.cpu_threads = options.cpu_threads;
    config.execution.deterministic = 1;
    config.execution.sample_batch_size = 1u;
    config.problem.expected_infosets = 4096u;
    config.problem.expected_actions = 8u;
    config.problem.expected_combos = 1u;
    config.max_iterations = options.iterations;
    config.execution.big_blind = options.big_blind;
    config.execution.max_ram_bytes = options.max_ram_bytes;
    config.target_exploitability_mbb = options.target_mbb;
    config.target_nash_conv_mbb = options.target_nash_conv_mbb;
    config.target_max_br_gap_mbb = options.target_max_br_gap_mbb;
    config.exploitability_interval = options.exploitability_interval;
    config.br_samples = (uint32_t)options.br_samples;
    config.br_mode = options.br_mode;
    config.br_sampling = options.br_sampling;
    config.br_priority = options.br_priority;
    config.seed = options.seed;
    if (options.preflight_only)
    {
        int result = write_sampled_preflight(&options, &rules, game, tree, ranges,
                                             game_fingerprint);
        pe_preflop_allin_game_destroy(game);
        mpf_tree_free(tree);
        for (int player = 0; player < options.players; ++player)
            pe_range_free(ranges[player]);
        return result;
    }
    deps = pe_solver_deps_default();
    deps.external_game = pe_preflop_allin_external(game);
    /* The stdout sink accepts every level, and the sampled loop emits a DEBUG
     * counter line per iteration: a million-iteration run wrote a million
     * lines nobody reads, through a pipe when the Studio is the reader.  Cap
     * the sink at INFO unless --verbose asks for the rest. */
    telemetry_sink = *pe_telemetry_stdout();
    if (!options.verbose)
        telemetry_sink.max_level = PE_LOG_INFO;
    deps.telemetry = &telemetry_sink;
    deps.persist = (const pe_persist_ops_t *)pe_persist_checkpoint_ops();
    solver = pe_solver_create(&config, &deps);
        status = solver ? PE_SOLVER_OK : PE_SOLVER_ERR_OUT_OF_MEMORY;
    g_solver = solver;
    if (options.resume_path && solver) {
        pe_persist_source_t src;
        memset(&src, 0, sizeof(src));
        src.path = options.resume_path;
        src.game_hash = game_fingerprint;
        src.tree_hash = src.game_hash;
        if (pe_solver_load(solver, &src) != PE_SOLVER_OK) {
            char fingerprint_hex[19];
            i_format_hex64(fingerprint_hex, game_fingerprint);
            fprintf(stderr,
                    "could not resume checkpoint %s: it belongs to a "
                    "different game or configuration (a changed splash/dead "
                    "money, root posts, blinds, stacks, ranges, board, tree "
                    "or stopping target).  This run is %s\n",
                    options.resume_path, fingerprint_hex);
            status = PE_SOLVER_ERR_EXECUTION;
        } else {
            pe_progress_t p;
            pe_solver_progress(solver, &p);
            printf("resumed_checkpoint=1 path=%s continuation_iteration=%" PRIu64 "\n", options.resume_path, p.iteration);
        }
    }
    if (status == PE_SOLVER_OK) {
        signal(SIGINT, i_on_signal);
        signal(SIGTERM, i_on_signal);
        g_stop_requested = 0;
        int stop_watcher_started = pthread_create(
            &g_stop_watcher, NULL, i_stop_watcher, NULL) == 0;
        if (g_stop_requested && g_solver)
            pe_solver_stop(g_solver);
        solver_runner_t runner;
        memset(&runner, 0, sizeof(runner));
        runner.solver = solver;
        runner.status = PE_SOLVER_ERR_EXECUTION;
        int runner_lock_initialized = pthread_mutex_init(&runner.lock, NULL) == 0;
        pthread_t solver_thread;
        int solver_thread_started = runner_lock_initialized && pthread_create(
            &solver_thread, NULL, i_solver_runner, &runner) == 0;
        if (solver_thread_started)
        {
            uint64_t next_checkpoint = options.checkpoint_interval;
            while (!i_solver_runner_done(&runner))
            {
                pe_progress_t p = {0};
                (void)pe_solver_progress(solver, &p);
                if (options.checkpoint_path &&
                    options.checkpoint_interval > 0u &&
                    p.running && p.iteration >= next_checkpoint)
                {
                    /* pe_solver_pause returns only after the run loop has
                       reached a safe iteration boundary, so persistence never
                       races a storage update. */
                    if (pe_solver_pause(solver) == PE_SOLVER_OK)
                    {
                        pe_progress_t checkpoint_progress;
                        (void)pe_solver_progress(solver, &checkpoint_progress);
                        (void)i_save_checkpoint(solver, &options,
                                                game_fingerprint);
                        next_checkpoint = checkpoint_progress.iteration +
                                          options.checkpoint_interval;
                        if (!i_solver_runner_done(&runner) && !g_stop_requested)
                            (void)pe_solver_resume(solver);
                    }
                    else
                        next_checkpoint = p.iteration +
                                          options.checkpoint_interval;
                }
                /* Checkpoint cadence is iteration-based; keep the monitor
                   responsive enough to observe fast solves while they remain
                   active. */
                i_sleep_ms(1u);
            }
            pthread_join(solver_thread, NULL);
            status = runner.status;
        }
        else
        {
            /* Preserve the original blocking fallback if the process cannot
               create its monitor thread. Periodic checkpoints are best effort
               in that unusual case, while the final checkpoint still works. */
            status = pe_solver_run(solver);
        }
        if (runner_lock_initialized)
            pthread_mutex_destroy(&runner.lock);
        /* Capture the interrupt BEFORE the flag is reused below to stop the
         * watcher thread.  An interrupted solve must not go on to serve
         * queries: the user asked for the run to end. */
        interrupted = g_stop_requested != 0;
        g_stop_requested = 1;
        if (stop_watcher_started)
            pthread_join(g_stop_watcher,NULL);
        (void)i_save_checkpoint(solver, &options, game_fingerprint);
        g_solver = NULL;
    }
    if (solver)
        (void)pe_solver_progress(solver, &progress);
    /* Issue #249: the status is load-bearing now, not discardable. Every
       field of `metrics` is filled either way; the status separates "the
       convergence block was measured" from "it never was". */
    if (solver)
        metrics_status = pe_solver_metrics(solver, &metrics);
    metrics_measured = metrics_status == PE_SOLVER_OK;
    if (status != PE_SOLVER_OK) {
        fprintf(stderr, "preflop solve failed: status=%d\n", (int)status);
        goto fail;
    }
    {
        pe_preflop_allin_game_set_storage(
            game, (pe_storage_t *)pe_solver_get_storage_instance(solver));
        size_t infosets = pe_preflop_allin_infodesc_count(game);
        printf("preflop_solver=lane-b algorithm=%s traversal=%s regret=%s policy=%s "
               "backend=%s backend_validated=1 cpu_threads=%d precision=%s simd_detected=%s "
               "simd_cfr=not-integrated dcfr_alpha=%.6g dcfr_beta=%.6g "
               "dcfr_gamma=%.6g lambda=%.6g game=%s players=%d postflop=%d tree=%s street=%s board=%s board_abstraction=%s\n",
               config.algorithm.preset == PE_PRESET_CUSTOM
                   ? "custom" : pe_preset_name(options.algorithm),
               pe_traversal_name(config.algorithm.traversal),
               pe_regret_name(config.algorithm.regret),
               pe_policy_name(config.algorithm.policy),
               pe_compute_kind_name(options.backend),
               options.cpu_threads,
               pe_precision_name(options.precision),
               pe_runtime_simd_name(detected_simd),
               config.algorithm.dcfr_alpha, config.algorithm.dcfr_beta,
               config.algorithm.dcfr_gamma, config.algorithm.exponential_lambda,
               options.game, options.players, options.postflop_streets,
               tree ? options.tree : "none",
               options.street ? options.street : "preflop",
               options.board ? options.board : "none",
               options.board_abstraction ? options.board_abstraction : "none");
        printf("sampling_policy=%s street_replicates=%u,%u,%u,%u\n",
               pe_sampling_policy_name(config.algorithm.sampling_policy),
               config.algorithm.street_replicates[0],
               config.algorithm.street_replicates[1],
               config.algorithm.street_replicates[2],
               config.algorithm.street_replicates[3]);
        printf("iterations=%" PRIu64 " complete=%d infosets=%zu\n",
               progress.iteration, progress.complete, infosets);
        double desc_bytes = (double)(uint64_t)
            pe_preflop_allin_infodesc_bytes(game);
        /* The solver names the cause; "stopped" used to cover a caller stop,
         * a signal and a budget alike, which is no use to anyone watching a
         * run end on its own.  interrupted distinguishes a signal we received
         * from a stop the solver decided on. */
        printf("solver_phase=complete stop_reason=%s report=starting\n",
               progress.stop_cause == PE_STOP_REQUESTED && interrupted
                   ? "interrupted"
                   : pe_stop_cause_name(progress.stop_cause));
        printf("stop_detail cause=%s interrupted=%d iteration=%" PRIu64
               " held_mb=%.1f budget_mb=%.1f descriptions_mb=%.1f"
               " descriptions_capped=%d\n",
               pe_stop_cause_name(progress.stop_cause), interrupted,
               progress.iteration,
               (double)progress.memory_bytes / (1024.0 * 1024.0),
               (double)options.max_ram_bytes / (1024.0 * 1024.0),
               desc_bytes / (1024.0 * 1024.0),
               pe_preflop_allin_infodesc_limited(game));
        fflush(stdout);
        /* Issue #234: the trailing fields extend, never reorder, the
           "guarantee=" line: the Studio parses the fixed prefix. The
           format is pure string-literal concatenation -- no PRIu64 macro
           inside the literal -- so static scanners cannot mistake it for
           a caller-controlled format string (Codacy security check). */
        printf("guarantee=%s exploitability_raw=%.6f exploitability_mbb=%.6f br_samples=%llu br_mode=%s"
               " nash_conv_raw=%.6f nash_conv_mbb=%.6f max_br_gap_mbb=%.6f mean_br_gap_mbb=%.6f"
               " unit=%s measurement_iteration=%llu sample_count=%llu"
               " metrics_available=%d br_estimator=%s\n",
               guarantee_name(metrics.guarantee), metrics.exploitability_raw,
               metrics.exploitability_mbb_per_game,
               (unsigned long long)options.br_samples,
               pe_br_mode_name(metrics.br_mode),
               metrics.nash_conv, metrics.nash_conv_mbb_per_game,
               metrics.big_blind > 0.0
                   ? metrics.max_br_gap / metrics.big_blind * 1000.0 : 0.0,
               metrics.big_blind > 0.0
                   ? metrics.mean_br_gap / metrics.big_blind * 1000.0 : 0.0,
               pe_metric_unit_name(metrics.nash_conv_unit),
               (unsigned long long)metrics.measurement_iteration,
               (unsigned long long)metrics.sample_count,
               metrics_measured,
               /* Issue #274: name the estimator behind the number, so the
                  overshoot of the one-rollout maximum is visible rather
                  than implicit. */
               pe_br_sampling_enabled(&options.br_sampling)
                   ? "confidence-guided" : "one-rollout");
        /* Issue #235: memory as a first-class diagnostic, separate from the
           convergence line so the Studio's fixed-prefix parse of
           "guarantee=" is untouched. bytes_per_infoset is the metric the
           issue defines; adapter_bytes are the game descriptions and
           samplers held on top of the solver's storage. Phase 6 appends the
           resolved tier and its measured trade: retained vs recomputable,
           and what the drop passes removed across the run. */
        printf("memory infosets=%zu storage_bytes=%llu adapter_bytes=%llu"
               " bytes_per_infoset=%.1f bytes_per_strategy_slot=%.2f"
               " memory_policy=%s retained_bytes=%llu recomputable_bytes=%llu"
               " recompute_calls=%llu bytes_saved_vs_full=%llu\n",
               metrics.storage_memory.total_infosets,
               (unsigned long long)metrics.storage_memory.storage_bytes,
               (unsigned long long)metrics.adapter_bytes,
               metrics.storage_memory.bytes_per_infoset,
               metrics.storage_memory.bytes_per_strategy_slot,
               pe_storage_policy_name(metrics.storage_memory_policy),
               (unsigned long long)metrics.storage_memory.retained_strategy_bytes,
               (unsigned long long)metrics.storage_memory.recomputable_strategy_bytes,
               (unsigned long long)metrics.recompute_calls,
               (unsigned long long)metrics.bytes_saved_vs_full);
        if (print_strategy_report(&options, game, solver, tree,
                                  game_fingerprint) != 0)
            goto fail;
        /* Serve after an interrupt too.  Stopping a run is the normal way to
         * say "that is enough, let me look at it" -- and with an iteration
         * cap disabled it is the ONLY way a run ever ends, so refusing to
         * serve then made board queries unreachable.  This was safe to
         * refuse only while an orphaned solver could outlive its shell; that
         * is fixed at the launch site, and "quit" ends the process cleanly. */
        if (options.interactive)
        {
            /* The game and solver stay in memory, so every query sees the
             * complete set of infosets the solve visited -- descriptions
             * included -- which a resumed process cannot reconstruct. */
            char line[256];
            printf("interactive=1 ready interrupted=%d\n", interrupted);
            fflush(stdout);
            while (fgets(line, sizeof(line), stdin))
            {
                for (size_t i = 0u; i < sizeof(line); ++i)
                {
                    if (line[i] == '\0')
                        break;
                    if (line[i] == '\n' || line[i] == '\r')
                    {
                        line[i] = '\0';
                        break;
                    }
                }
                if (strcmp(line, "quit") == 0)
                    break;
                if (strncmp(line, "query ", 6u) == 0 && line[6])
                {
                    options_t query_options = options;
                    query_options.query_board = line + 6;
                    query_options.ev_output = NULL;
                    if (print_strategy_report(&query_options, game, solver,
                                              tree, game_fingerprint) != 0)
                        break;
                }
                printf("query_done\n");
                fflush(stdout);
            }
        }
        if (options.output)
            write_report(options.output, &options, &rules, game,
                         game_fingerprint, &metrics,
                         &progress, infosets, detected_simd, metrics_measured);
    }
    pe_solver_destroy(solver);
    pe_preflop_allin_game_destroy(game);
    mpf_tree_free(tree);
    for (int player = 0; player < options.players; ++player)
        pe_range_free(ranges[player]);
    return 0;

fail:
    pe_solver_destroy(solver);
    pe_preflop_allin_game_destroy(game);
    mpf_tree_free(tree);
    for (int player = 0; player < options.players; ++player)
        pe_range_free(ranges[player]);
    return 1;
}
