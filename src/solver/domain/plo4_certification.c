/*
 * plo4_certification.c - heads-up PLO4 turn/river exploitability certificate
 *
 * Issue #283.  See pe_plo4_certification.h for the game contract and for the
 * definition of every reported number. Ranges scale to the full legal
 * four-card-combo width because both terminal values and best-response
 * weighting use the showdown sweep's compatible mass instead of pair
 * enumeration.
 *
 * The module never samples: the declared one-street tree is traversed
 * completely, turn runouts are enumerated, and every private-combo pair is
 * either counted by the showdown kernel's compatible mass or removed by a
 * card blocker. The fixed strategy is the caller's callback, so an
 * abstraction-expanded strategy is measured exactly as declared.
 */

#include <poker_eval/solver/pe_plo4_certification.h>
#include <poker_eval/solver/pe_showdown_delta.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_solver_plan.h>
#include <poker_eval/solver/pe_storage_port.h>

#include <poker_eval/deck/deck_std.h>
#include <poker_eval/core/time_compat.h>
#include <poker_eval/games/eval_omaha.h>
#include <poker_eval/solver/pe_betting_vector.h>
#include <poker_eval/solver/pe_plo4_mass_index.h>

#include "finite_double.h"

#include <float.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#define PE_PLO4_CERT_TURN_BOARD_CARDS 4u
#define PE_PLO4_CERT_RIVER_BOARD_CARDS 5u
#define PE_PLO4_CERT_HOLE_CARDS 4u
#define PE_PLO4_CERT_SUM_EPSILON 1e-9
#define PE_PLO4_CERT_CALL_EPSILON 1e-9
#define PE_PLO4_CERT_DELTA_POT_SLOTS 2u

typedef struct
{
    pe_showdown_delta_t *operator;
    double pot;
    int used;
    uint64_t access_order;
} plo4_cert_delta_slot_t;

typedef struct
{
    const pe_plo4_cert_spec_t *spec;
    const pe_plo4_river_tree_t *tree;
    const pe_plo4_tree_profile_t *profile;
    pe_combo_count_t combo_count;
    size_t live_combos[PE_PLO4_CERT_PLAYERS];
    /* Player-major arrays: index player * combo_count + combo. */
    mask_t *masks;
    int64_t *strength;
    double *prior;
    /* Scratch owned by the terminal: both are combo_count doubles. */
    double *shares;
    double *mass;
    /* A turn terminal is the exact expectation over each legal river card. */
    int runout_cards[MODERN_DECK_SIZE];
    size_t runout_count;
    int64_t *runout_strength;
    double *runout_shares;
    double *runout_mass;
    uint64_t terminal_value_batches;
    uint64_t terminal_value_slots;
    uint64_t terminal_showdown_batches;
    int use_delta_sweep;
    pe_solver_t *average_solver;
    pe_plo4_mass_index_t *mass_index;
    uint64_t delta_access_order;
    plo4_cert_delta_slot_t delta[PE_PLO4_CERT_PLAYERS]
                                      [PE_PLO4_CERT_DELTA_POT_SLOTS];
} plo4_cert_ctx_t;

static int finite_nonnegative(double value)
{
    return value >= 0.0 && value <= DBL_MAX;
}

static int finite_positive(double value)
{
    return value > 0.0 && value <= DBL_MAX;
}

static StdDeck_CardMask to_std_mask(mask_t cards)
{
    StdDeck_CardMask result;

    StdDeck_CardMask_RESET(result);
    MASK_FOR_EACH_SET_BIT(cards, card)
        StdDeck_CardMask_SET(result, card);
    return result;
}

static int64_t omaha_high_strength(mask_t hole, StdDeck_CardMask board)
{
    HandVal value = HandVal_NOTHING;

    if (StdDeck_OmahaHi_EVAL(to_std_mask(hole), board, &value) != 0)
        return 0;
    return (int64_t)value;
}

/* Four board cards, used only to pad a shorter range with hands the dead-card
 * mask removes.  Keeping four cards on the padding keeps the range width
 * classifier on the four-card path. */
static mask_t board_padding(mask_t board)
{
    mask_t padding = MASK_EMPTY;
    int taken = 0;

    MASK_FOR_EACH_SET_BIT(board, card)
    {
        padding = mask_set(padding, card);
        if (++taken == (int)PE_PLO4_CERT_HOLE_CARDS)
            break;
    }
    return padding;
}

static int valid_spec(const pe_plo4_cert_spec_t *spec, int require_strategy)
{
    uint8_t player;

    if (!spec || !spec->ranges || spec->first_to_act > 1u ||
        (require_strategy && !spec->strategy))
        return 0;
    if (spec->blocker_mass_mode != PE_PLO4_BLOCKER_MASS_CACHED &&
        spec->blocker_mass_mode != PE_PLO4_BLOCKER_MASS_LEGACY)
        return 0;
    if (!mask_is_valid(spec->board) ||
        (mask_popcount(spec->board) != (int)PE_PLO4_CERT_TURN_BOARD_CARDS &&
         mask_popcount(spec->board) != (int)PE_PLO4_CERT_RIVER_BOARD_CARDS))
        return 0;
    if (!finite_positive(spec->pot) || !finite_positive(spec->big_blind))
        return 0;
    if (spec->tree)
    {
        const pe_plo4_river_tree_t *tree = spec->tree;
        if (tree->version != PE_PLO4_RIVER_TREE_VERSION ||
            tree->node_count == 0u || !tree->nodes ||
            mask_popcount(spec->board) !=
                (int)PE_PLO4_CERT_RIVER_BOARD_CARDS ||
            fabs(tree->config.pot - spec->pot) > 1e-12 ||
            fabs(tree->config.invested[0] - spec->invested[0]) > 1e-12 ||
            fabs(tree->config.invested[1] - spec->invested[1]) > 1e-12 ||
            fabs(tree->config.stacks[0] - spec->stacks[0]) > 1e-12 ||
            fabs(tree->config.stacks[1] - spec->stacks[1]) > 1e-12 ||
            tree->config.first_to_act != spec->first_to_act)
            return 0;
    }
    else if (!finite_positive(spec->bet_size))
        return 0;
    for (player = 0u; player < PE_PLO4_CERT_PLAYERS; ++player)
    {
        const pe_omaha_range_t *range = &spec->ranges[player];
        size_t index;

        if (!finite_nonnegative(spec->invested[player]) ||
            !finite_positive(spec->stacks[player]) || range->count == 0u ||
            range->count > (size_t)PE_COMBO_COUNT_MAX || !range->combos)
            return 0;
        if (!spec->tree && !(spec->bet_size <= spec->stacks[player]))
            return 0;
        for (index = 0u; index < range->count; ++index)
        {
            mask_t hole = range->combos[index].cards;
            double weight = range->combos[index].weight;

            if (!mask_is_valid(hole) ||
                mask_popcount(hole) != (int)PE_PLO4_CERT_HOLE_CARDS ||
                (hole & spec->board) != 0u || !finite_nonnegative(weight))
                return 0;
        }
    }
    return 1;
}

static pe_solver_status_t check_strategy_row(
    plo4_cert_ctx_t *ctx, uint16_t infoset, uint16_t action_count,
    pe_vec_t *row, pe_vec_t *column)
{
    uint16_t action;
    pe_combo_id_t combo;

    pe_vec_fill(row, 0.0);
    for (action = 0u; action < action_count; ++action)
    {
        pe_vec_fill(column, 0.0);
        if (ctx->spec->strategy(ctx->spec->strategy_user, infoset, action,
                                column) != 0)
            return PE_SOLVER_ERR_INVALID_CONFIG;
        for (combo = 0u; combo < ctx->combo_count; ++combo)
        {
            double probability = column->v[combo];
            if (!(probability >= 0.0) || !(probability <= 1.0))
                return PE_SOLVER_ERR_INVALID_CONFIG;
            row->v[combo] += probability;
        }
    }
    for (combo = 0u; combo < ctx->combo_count; ++combo)
        if (fabs(row->v[combo] - 1.0) > PE_PLO4_CERT_SUM_EPSILON)
            return PE_SOLVER_ERR_INVALID_CONFIG;
    return PE_SOLVER_OK;
}

static pe_solver_status_t strategy_is_normalized(plo4_cert_ctx_t *ctx)
{
    pe_vec_t row = {0};
    pe_vec_t column = {0};
    pe_solver_status_t status = PE_SOLVER_OK;
    uint16_t infoset;

    if (pe_vec_alloc(&row, ctx->combo_count) != PE_SOLVER_OK)
        return PE_SOLVER_ERR_OUT_OF_MEMORY;
    if (pe_vec_alloc(&column, ctx->combo_count) != PE_SOLVER_OK)
    {
        pe_vec_free(&row);
        return PE_SOLVER_ERR_OUT_OF_MEMORY;
    }
    if (ctx->tree)
    {
        size_t node;
        for (node = 0u; node < ctx->tree->node_count &&
                        status == PE_SOLVER_OK;
             ++node)
        {
            const pe_plo4_river_tree_node_t *entry =
                &ctx->tree->nodes[node];
            if (entry->terminal)
                continue;
            status = check_strategy_row(ctx, (uint16_t)entry->id,
                                        entry->action_count, &row, &column);
        }
    }
    else
    {
        for (infoset = 0u;
             infoset < PE_PLO4_CERT_INFOSET_COUNT && status == PE_SOLVER_OK;
             ++infoset)
            status = check_strategy_row(ctx, infoset,
                                        PE_PLO4_CERT_ACTION_COUNT, &row,
                                        &column);
    }
    pe_vec_free(&column);
    pe_vec_free(&row);
    return status;
}

static pe_solver_status_t build_ranges(plo4_cert_ctx_t *ctx)
{
    const pe_plo4_cert_spec_t *spec = ctx->spec;
    StdDeck_CardMask board = to_std_mask(spec->board);
    int turn = mask_popcount(spec->board) ==
               (int)PE_PLO4_CERT_TURN_BOARD_CARDS;
    mask_t padding = board_padding(spec->board);
    size_t width = 0u;
    uint8_t player;

    for (player = 0u; player < PE_PLO4_CERT_PLAYERS; ++player)
        if (spec->ranges[player].count > width)
            width = spec->ranges[player].count;
    if (width == 0u)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    ctx->combo_count = (pe_combo_count_t)width;
    ctx->masks = (mask_t *)calloc((size_t)PE_PLO4_CERT_PLAYERS * width,
                                  sizeof(*ctx->masks));
    ctx->strength = (int64_t *)calloc((size_t)PE_PLO4_CERT_PLAYERS * width,
                                      sizeof(*ctx->strength));
    ctx->prior = (double *)calloc((size_t)PE_PLO4_CERT_PLAYERS * width,
                                  sizeof(*ctx->prior));
    ctx->shares = (double *)calloc(width, sizeof(*ctx->shares));
    ctx->mass = (double *)calloc(width, sizeof(*ctx->mass));
    if (!ctx->masks || !ctx->strength || !ctx->prior || !ctx->shares ||
        !ctx->mass)
        return PE_SOLVER_ERR_OUT_OF_MEMORY;

    if (turn)
    {
        size_t runout_slots;
        int card;

        for (card = 0; card < MODERN_DECK_SIZE; ++card)
            if (!mask_is_set(spec->board, card))
                ctx->runout_cards[ctx->runout_count++] = card;
        if (ctx->runout_count == 0u ||
            width > SIZE_MAX / PE_PLO4_CERT_PLAYERS / ctx->runout_count)
            return PE_SOLVER_ERR_OUT_OF_MEMORY;
        runout_slots = (size_t)PE_PLO4_CERT_PLAYERS * ctx->runout_count * width;
        ctx->runout_strength = (int64_t *)calloc(
            runout_slots, sizeof(*ctx->runout_strength));
        ctx->runout_shares = (double *)calloc(width,
                                              sizeof(*ctx->runout_shares));
        ctx->runout_mass = (double *)calloc(width,
                                            sizeof(*ctx->runout_mass));
        if (!ctx->runout_strength || !ctx->runout_shares || !ctx->runout_mass)
            return PE_SOLVER_ERR_OUT_OF_MEMORY;
    }

    for (player = 0u; player < PE_PLO4_CERT_PLAYERS; ++player)
    {
        const pe_omaha_range_t *range = &spec->ranges[player];
        size_t base = (size_t)player * width;
        size_t index;

        ctx->live_combos[player] = 0u;
        for (index = 0u; index < range->count; ++index)
        {
            mask_t hole = range->combos[index].cards;
            double weight = range->combos[index].weight;

            ctx->masks[base + index] = hole;
            ctx->strength[base + index] =
                turn ? 0 : omaha_high_strength(hole, board);
            ctx->prior[base + index] = weight;
            if (weight > 0.0)
                ctx->live_combos[player]++;
        }
        /* A four-card mask the board blocks: the showdown kernel gives it
         * zero compatible mass, so the padding cannot leak into a value.  Its
         * strength and prior stay at the calloc zero. */
        for (; index < width; ++index)
            ctx->masks[base + index] = padding;
        if (ctx->live_combos[player] == 0u)
            return PE_SOLVER_ERR_INVALID_CONFIG;
    }
    if (ctx->spec->blocker_mass_mode == PE_PLO4_BLOCKER_MASS_CACHED &&
        width >= (size_t)PE_SHOWDOWN_PLO4_MIN_OPPONENTS)
    {
        pe_solver_status_t status = pe_plo4_mass_index_create(
            &ctx->mass_index, ctx->masks, ctx->masks + width, width,
            ctx->spec->board);

        if (status != PE_SOLVER_OK)
            return status;
    }
    if (turn)
    {
        size_t runout;

        for (runout = 0u; runout < ctx->runout_count; ++runout)
        {
            StdDeck_CardMask river_board = to_std_mask(
                mask_set(spec->board, ctx->runout_cards[runout]));

            for (player = 0u; player < PE_PLO4_CERT_PLAYERS; ++player)
            {
                const pe_omaha_range_t *range = &spec->ranges[player];
                size_t base = ((size_t)player * ctx->runout_count + runout) *
                              width;
                size_t index;

                for (index = 0u; index < range->count; ++index)
                    ctx->runout_strength[base + index] =
                        omaha_high_strength(range->combos[index].cards,
                                            river_board);
            }
        }
    }
    return PE_SOLVER_OK;
}

static void free_ctx(plo4_cert_ctx_t *ctx)
{
    uint8_t player;

    for (player = 0u; player < PE_PLO4_CERT_PLAYERS; ++player)
        for (size_t slot = 0u; slot < PE_PLO4_CERT_DELTA_POT_SLOTS; ++slot)
            pe_showdown_delta_destroy(ctx->delta[player][slot].operator);
    pe_plo4_mass_index_destroy(ctx->mass_index);
    free(ctx->mass);
    free(ctx->shares);
    free(ctx->runout_mass);
    free(ctx->runout_shares);
    free(ctx->runout_strength);
    free(ctx->prior);
    free(ctx->strength);
    free(ctx->masks);
    memset(ctx, 0, sizeof(*ctx));
}

static pe_solver_status_t delta_showdown_values(
    plo4_cert_ctx_t *ctx, uint8_t hero, const pe_reach_vec_t *opp_reach,
    double pot, double invested, pe_value_vec_t *out)
{
    size_t width = (size_t)ctx->combo_count;
    size_t base = (size_t)hero * width;
    size_t opponent_base = (size_t)(1u - hero) * width;
    plo4_cert_delta_slot_t *slot = NULL;
    pe_showdown_delta_metrics_t metrics;
    pe_solver_status_t status;
    size_t candidate;

    if (opp_reach->n != width || out->n != width || out->v == NULL)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    for (candidate = 0u; candidate < PE_PLO4_CERT_DELTA_POT_SLOTS; ++candidate)
    {
        plo4_cert_delta_slot_t *current = &ctx->delta[hero][candidate];
        if (!current->used)
        {
            if (slot == NULL)
                slot = current;
            continue;
        }
        if (!(current->pot > pot || current->pot < pot))
        {
            slot = current;
            break;
        }
    }
    if (slot == NULL)
        return PE_SOLVER_ERR_INVALID_STATE;
    if (!slot->used)
    {
        pe_showdown_delta_config_t config = pe_showdown_delta_config_default();
        status = pe_showdown_delta_create(
            &slot->operator, ctx->masks + base, ctx->strength + base, width,
            ctx->masks + opponent_base, ctx->strength + opponent_base, width,
            opp_reach->v, ctx->spec->board, pot, PE_PLO4_CERT_HOLE_CARDS,
            &config);
        if (status != PE_SOLVER_OK)
            return status;
        slot->pot = pot;
        slot->used = 1;
    }
    else
    {
        status = pe_showdown_delta_update(slot->operator, opp_reach->v);
        if (status != PE_SOLVER_OK)
            return status;
    }
    status = pe_showdown_delta_snapshot(
        slot->operator, ctx->shares, width, ctx->mass, width, &metrics);
    if (status != PE_SOLVER_OK)
        return status;
    slot->access_order = ++ctx->delta_access_order;
    for (pe_combo_id_t combo = 0u; combo < ctx->combo_count; ++combo)
    {
        double mass = ctx->mass[combo];
        out->v[combo] =
            mass > 0.0 ? (ctx->shares[combo] - invested * mass) / mass : 0.0;
    }
    return PE_SOLVER_OK;
}

/* Conditional-on-own-combo showdown value, net of `invested`, for one player.
 * `opp_reach` carries the opponent's prior times its behavior reach, exactly
 * what the vector lane accumulates. */
static pe_solver_status_t showdown_values(plo4_cert_ctx_t *ctx, uint8_t hero,
                                          const pe_reach_vec_t *opp_reach,
                                          double pot, double invested,
                                          pe_value_vec_t *out)
{
    size_t width = (size_t)ctx->combo_count;
    size_t base = (size_t)hero * width;
    size_t opponent_base = (size_t)(1u - hero) * width;
    pe_value_vec_t shares = pe_vec_wrap(ctx->shares, width);
    pe_solver_status_t status;
    pe_combo_id_t combo;

    if (opp_reach->n != width || out->n != width)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    if (ctx->runout_count > 0u)
    {
        size_t runout;

        memset(ctx->runout_shares, 0, width * sizeof(*ctx->runout_shares));
        memset(ctx->runout_mass, 0, width * sizeof(*ctx->runout_mass));
        for (runout = 0u; runout < ctx->runout_count; ++runout)
        {
            size_t hero_strength_base =
                ((size_t)hero * ctx->runout_count + runout) * width;
            size_t opponent_strength_base =
                ((size_t)(1u - hero) * ctx->runout_count + runout) * width;
            mask_t dead = mask_set(ctx->spec->board,
                                   ctx->runout_cards[runout]);

            status = pe_showdown_vector_mass(
                ctx->masks + base, ctx->runout_strength + hero_strength_base,
                width, ctx->masks + opponent_base,
                ctx->runout_strength + opponent_strength_base,
                opp_reach->v, width, dead, pot, &shares, ctx->mass, NULL);
            if (status != PE_SOLVER_OK)
                return status;
            for (combo = 0u; combo < ctx->combo_count; ++combo)
            {
                ctx->runout_shares[combo] += ctx->shares[combo];
                ctx->runout_mass[combo] += ctx->mass[combo];
            }
        }
        for (combo = 0u; combo < ctx->combo_count; ++combo)
        {
            double mass = ctx->runout_mass[combo];

            out->v[combo] = mass > 0.0
                                ? (ctx->runout_shares[combo] - invested * mass) /
                                      mass
                                : 0.0;
        }
        return PE_SOLVER_OK;
    }
    if (ctx->use_delta_sweep)
        return delta_showdown_values(ctx, hero, opp_reach, pot, invested, out);
    status = pe_showdown_vector_mass(
        ctx->masks + base, ctx->strength + base, width, ctx->masks + opponent_base,
        ctx->strength + opponent_base, opp_reach->v, width,
        ctx->spec->board, pot, &shares, ctx->mass, NULL);
    if (status != PE_SOLVER_OK)
        return status;
    for (combo = 0u; combo < ctx->combo_count; ++combo)
    {
        double mass = ctx->mass[combo];

        /* A combo whose every opponent is blocked has no conditional payoff;
         * zero is the contribution such a branch carries. */
        out->v[combo] =
            mass > 0.0 ? (shares.v[combo] - invested * mass) / mass : 0.0;
    }
    return PE_SOLVER_OK;
}

static int plo4_terminal_values(const pe_betting_state_t *state,
                                const pe_reach_vec_t *reach,
                                pe_value_vec_t *out_values,
                                uint8_t player_count, void *user)
{
    plo4_cert_ctx_t *ctx = (plo4_cert_ctx_t *)user;
    uint8_t player;

    if (!ctx || !state || !reach || !out_values ||
        player_count != PE_PLO4_CERT_PLAYERS)
        return -1;
    if (state->winner >= 0)
    {
        for (player = 0u; player < PE_PLO4_CERT_PLAYERS; ++player)
        {
            double value = state->winner == (int)player
                               ? state->pot - state->invested[player]
                               : -state->invested[player];
            pe_vec_fill(&out_values[player], value);
        }
        goto count_terminal_batch;
    }
    {
        double pot = state->pot;
        if (ctx->tree && ctx->tree->config.rake_fraction > 0.0)
        {
            double rake = ctx->tree->config.rake_fraction * pot;
            if (ctx->tree->config.rake_cap > 0.0 &&
                rake > ctx->tree->config.rake_cap)
                rake = ctx->tree->config.rake_cap;
            if (rake > pot)
                rake = pot;
            pot -= rake;
        }
        for (player = 0u; player < PE_PLO4_CERT_PLAYERS; ++player)
        {
            uint8_t opponent = (uint8_t)(1u - player);

            if (showdown_values(ctx, player, &reach[opponent], pot,
                                state->invested[player],
                                &out_values[player]) != PE_SOLVER_OK)
                return -1;
            if (ctx->terminal_showdown_batches == UINT64_MAX)
                return -1;
            ++ctx->terminal_showdown_batches;
        }
    }
count_terminal_batch:
    if (ctx->terminal_value_batches == UINT64_MAX ||
        (uint64_t)ctx->combo_count >
            (UINT64_MAX - ctx->terminal_value_slots) /
                PE_PLO4_CERT_PLAYERS)
        return -1;
    ++ctx->terminal_value_batches;
    ctx->terminal_value_slots +=
        (uint64_t)ctx->combo_count * PE_PLO4_CERT_PLAYERS;
    return 0;
}

/* Compatible opponent reach per hero combo, taken from the same showdown
 * sweep the terminal values use.  The generic best-response lane would
 * otherwise run one compatibility callback per (hero, opponent) pair, which
 * is quadratic and cannot finish a full river range. */
static int plo4_combo_mass(const pe_betting_state_t *state,
                           const pe_reach_vec_t *reach, uint8_t player,
                           pe_value_vec_t *out_mass, void *user)
{
    plo4_cert_ctx_t *ctx = (plo4_cert_ctx_t *)user;
    size_t width;
    size_t base;
    size_t opponent_base;
    pe_value_vec_t scratch;

    (void)state;
    if (!ctx || !reach || !out_mass || player >= PE_PLO4_CERT_PLAYERS)
        return -1;
    width = (size_t)ctx->combo_count;
    if (out_mass->n != width || reach[1u - player].n != width)
        return -1;
    base = (size_t)player * width;
    opponent_base = (size_t)(1u - player) * width;
    if (ctx->mass_index != NULL)
        return pe_plo4_mass_index_query(ctx->mass_index, player,
                                        reach[1u - player].v, out_mass->v,
                                        NULL) == PE_SOLVER_OK
                   ? 0
                   : -1;
    scratch = pe_vec_wrap(ctx->shares, width);
    if (pe_showdown_vector_mass(
            ctx->masks + base, ctx->strength + base, width,
            ctx->masks + opponent_base, ctx->strength + opponent_base,
            reach[1u - player].v, width, ctx->spec->board, 1.0, &scratch,
            out_mass->v, NULL) != PE_SOLVER_OK)
        return -1;
    return 0;
}

static int plo4_combo_compatible(const void *state, uint8_t player,
                                 pe_combo_id_t player_combo, uint8_t opponent,
                                 pe_combo_id_t opponent_combo, void *user)
{
    plo4_cert_ctx_t *ctx = (plo4_cert_ctx_t *)user;
    mask_t left;
    mask_t right;

    (void)state;
    if (!ctx || player >= PE_PLO4_CERT_PLAYERS ||
        opponent >= PE_PLO4_CERT_PLAYERS ||
        player_combo >= ctx->combo_count ||
        opponent_combo >= ctx->combo_count)
        return -1;
    left = ctx->masks[(size_t)player * ctx->combo_count + player_combo];
    right = ctx->masks[(size_t)opponent * ctx->combo_count + opponent_combo];
    if ((left & ctx->spec->board) != 0u ||
        (right & ctx->spec->board) != 0u)
        return 0;
    return (left & right) == 0u ? 1 : 0;
}

/* The vector lane calls this callback with the betting adapter as its user;
 * the adapter keeps this module's context in its own `user` field. */
static int plo4_combo_prior(uint8_t player, pe_combo_id_t combo, double *out,
                            void *user)
{
    const pe_betting_vector_game_t *game =
        (const pe_betting_vector_game_t *)user;
    const plo4_cert_ctx_t *ctx;

    if (!game || !out)
        return -1;
    ctx = (const plo4_cert_ctx_t *)game->user;
    if (!ctx || player >= PE_PLO4_CERT_PLAYERS ||
        combo >= ctx->combo_count)
        return -1;
    *out = ctx->prior[(size_t)player * ctx->combo_count + combo];
    return 0;
}

static uint16_t plo4_action_count(const pe_betting_state_t *state, void *user)
{
    plo4_cert_ctx_t *ctx = (plo4_cert_ctx_t *)user;
    if (ctx && ctx->tree)
    {
        const pe_plo4_river_tree_node_t *node =
            pe_plo4_river_tree_find_node(ctx->tree, state);
        return node ? node->action_count : 0u;
    }
    (void)user;
    return state ? (uint16_t)PE_PLO4_CERT_ACTION_COUNT : 0u;
}

static pe_action_status_t plo4_action_at(const pe_betting_state_t *state,
                                         uint16_t action, pe_action_t *out,
                                         void *user)
{
    plo4_cert_ctx_t *ctx = (plo4_cert_ctx_t *)user;

    if (ctx && ctx->tree)
    {
        const pe_plo4_river_tree_node_t *node =
            pe_plo4_river_tree_find_node(ctx->tree, state);
        if (!node || !out || action >= node->action_count)
            return PE_ACTION_ERR_OUT_OF_RANGE;
        *out = node->actions[action].semantic;
        return PE_ACTION_OK;
    }
    if (!ctx || !state || !out || action >= PE_PLO4_CERT_ACTION_COUNT)
        return PE_ACTION_ERR_OUT_OF_RANGE;
    *out = pe_action_invalid();
    if (state->to_call <= PE_PLO4_CERT_CALL_EPSILON)
    {
        if (action == 0u)
        {
            out->kind = PE_ACTION_CHECK;
            out->amount_kind = PE_AMOUNT_NONE;
        }
        else
        {
            out->kind = PE_ACTION_BET;
            out->amount_kind = PE_AMOUNT_CHIPS;
            out->amount = ctx->spec->bet_size;
        }
    }
    else if (action == 0u)
        out->kind = PE_ACTION_FOLD;
    else
        out->kind = PE_ACTION_CALL;
    return PE_ACTION_OK;
}

static uint64_t plo4_infoset_key(const pe_betting_state_t *state, void *user)
{
    plo4_cert_ctx_t *ctx = (plo4_cert_ctx_t *)user;
    uint64_t facing;

    if (ctx && ctx->tree)
    {
        const pe_plo4_river_tree_node_t *node =
            pe_plo4_river_tree_find_node(ctx->tree, state);
        return node ? (uint64_t)node->id : UINT64_MAX;
    }
    if (!state || state->to_act < 0)
        return 0u;
    facing = state->to_call > PE_PLO4_CERT_CALL_EPSILON ? 1u : 0u;
    return ((uint64_t)(uint8_t)state->to_act << 1) | facing;
}

static int plo4_strategy(const pe_betting_state_t *state, uint64_t infoset_key,
                         uint16_t action, pe_value_vec_t *out, void *user)
{
    plo4_cert_ctx_t *ctx = (plo4_cert_ctx_t *)user;

    if (ctx && ctx->tree)
    {
        const pe_plo4_river_tree_node_t *node =
            pe_plo4_river_tree_find_node(ctx->tree, state);
        if (!node || node->id != (uint32_t)infoset_key || !out ||
            action >= node->action_count)
            return -1;
        return ctx->spec->strategy(ctx->spec->strategy_user,
                                   (uint16_t)node->id, action, out);
    }
    (void)state;
    if (!ctx || !out || action >= PE_PLO4_CERT_ACTION_COUNT ||
        infoset_key >= (uint64_t)PE_PLO4_CERT_INFOSET_COUNT)
        return -1;
    return ctx->spec->strategy(ctx->spec->strategy_user,
                               (uint16_t)infoset_key, action, out);
}

/* Read the completed solver's average policy through the public strategy
 * query port. This is used only for the independent post-solve measurement;
 * the traversal itself has no fixed strategy callback. */
static int plo4_solver_average_strategy(
    const void *state, uint64_t infoset_key, uint16_t action,
    pe_value_vec_t *out, void *user)
{
    const pe_betting_vector_game_t *game =
        (const pe_betting_vector_game_t *)user;
    plo4_cert_ctx_t *ctx;
    pe_strategy_query_t query;
    pe_strategy_view_t view;
    size_t width;
    uint32_t infoset;
    int found = 0;

    (void)state;
    if (!game || !out || !out->v)
        return -1;
    ctx = (plo4_cert_ctx_t *)game->user;
    if (!ctx || !ctx->average_solver)
        return -1;
    if (!ctx->tree && action >= PE_PLO4_CERT_ACTION_COUNT)
        return -1;
    width = (size_t)ctx->combo_count;
    if (out->n != width)
        return -1;
    for (infoset = 0u; infoset < pe_solver_strategy_count(ctx->average_solver);
         ++infoset)
    {
        uint64_t key;
        if (pe_solver_strategy_key_at(ctx->average_solver, infoset, &key) !=
            PE_SOLVER_OK)
            return -1;
        if (key == infoset_key)
        {
            found = 1;
            break;
        }
    }
    if (!found)
        return -1;
    query.infoset = infoset;
    if (pe_solver_strategy(ctx->average_solver, &query, &view) != PE_SOLVER_OK ||
        view.values == NULL || view.combo_count != ctx->combo_count ||
        action >= view.action_count)
        return -1;
    if (ctx->tree)
    {
        const pe_plo4_river_tree_node_t *node = NULL;
        size_t index;
        for (index = 0u; index < ctx->tree->node_count; ++index)
            if ((uint64_t)ctx->tree->nodes[index].id == infoset_key)
            {
                node = &ctx->tree->nodes[index];
                break;
            }
        if (!node || node->terminal || view.action_count < node->action_count)
            return -1;
    }
    else if (view.action_count != PE_PLO4_CERT_ACTION_COUNT)
        return -1;
    for (pe_combo_id_t combo = 0u; combo < ctx->combo_count; ++combo)
        out->v[combo] = view.values[
            pe_storage_slot_at(view.combo_count, action, combo)];
    return 0;
}

/* Root compatible mass: player 0's prior times the mass of legal player 1
 * hands, so the pair normaliser costs one showdown sweep rather than n0*n1
 * pair visits. */
static pe_solver_status_t root_joint_mass(plo4_cert_ctx_t *ctx,
                                          double *out_mass,
                                          pe_showdown_path_t *out_path)
{
    size_t width = (size_t)ctx->combo_count;
    pe_value_vec_t shares = pe_vec_wrap(ctx->shares, width);
    pe_solver_status_t status;
    pe_combo_id_t combo;
    double total = 0.0;

    status = pe_showdown_vector_mass(
        ctx->masks, ctx->strength, width, ctx->masks + width,
        ctx->strength + width, ctx->prior + width, width, ctx->spec->board,
        1.0, &shares, ctx->mass, out_path);
    if (status != PE_SOLVER_OK)
        return status;
    for (combo = 0u; combo < ctx->combo_count; ++combo)
        total += ctx->prior[combo] * ctx->mass[combo];
    *out_mass = total;
    return total > 0.0 && pe_finite_double(total) ? PE_SOLVER_OK
                                                  : PE_SOLVER_ERR_INVALID_CONFIG;
}

static void set_verdict(pe_plo4_cert_result_t *result,
                        pe_plo4_cert_verdict_t verdict,
                        pe_plo4_cert_reason_t reason)
{
    int certified = verdict == PE_PLO4_CERT_VERDICT_CERTIFIED;

    result->verdict = verdict;
    result->reason = reason;
    result->mode = certified ? "exact" : "not_certified";
    result->guarantee = certified ? "nash" : "none";
}

/* Betting adapter over the declared tree.  The rules and the root stay owned
 * by the caller for the duration of the measurement. */
static pe_solver_status_t init_game(plo4_cert_ctx_t *ctx,
                                    pe_betting_rules_t *rules,
                                    pe_betting_state_t *root,
                                    pe_betting_vector_game_t *game)
{
    const pe_plo4_cert_spec_t *spec = ctx->spec;
    pe_betting_vector_ops_t ops;

    if (ctx->tree)
    {
        *rules = ctx->tree->rules;
        *root = ctx->tree->root;
    }
    else
    {
        pe_betting_rules_default(rules, PE_PLO4_CERT_PLAYERS);
        rules->min_raise = spec->bet_size;
        if (pe_betting_state_init(root, rules, spec->stacks,
                                  PE_PLO4_CERT_PLAYERS, spec->first_to_act,
                                  spec->pot, 0.0) != PE_BETTING_OK)
            return PE_SOLVER_ERR_INVALID_CONFIG;
        root->invested[0] = spec->invested[0];
        root->invested[1] = spec->invested[1];
    }

    memset(&ops, 0, sizeof(ops));
    ops.action_count = plo4_action_count;
    ops.action_at = plo4_action_at;
    ops.infoset_key = plo4_infoset_key;
    ops.strategy = plo4_strategy;
    ops.terminal_values = plo4_terminal_values;
    ops.combo_compatible = plo4_combo_compatible;
    ops.combo_mass = plo4_combo_mass;
    if (pe_betting_vector_game_init(game, rules, root, ctx->combo_count, &ops,
                                    ctx) != PE_BETTING_OK)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    game->vector.combo_prior = plo4_combo_prior;
    return PE_SOLVER_OK;
}

static void collect_delta_metrics(
    plo4_cert_ctx_t *ctx, int *out_used,
    pe_plo4_cert_delta_metrics_t summaries[PE_PLO4_CERT_PLAYERS])
{
    uint8_t player;

    if (out_used)
        *out_used = ctx->use_delta_sweep;
    if (!ctx->use_delta_sweep)
        return;
    if (!summaries)
        return;
    for (player = 0u; player < PE_PLO4_CERT_PLAYERS; ++player)
    {
        size_t slot_index;
        uint64_t newest_access = 0u;
        pe_plo4_cert_delta_metrics_t *summary = &summaries[player];

        for (slot_index = 0u; slot_index < PE_PLO4_CERT_DELTA_POT_SLOTS;
             ++slot_index)
        {
            plo4_cert_delta_slot_t *slot = &ctx->delta[player][slot_index];
            pe_showdown_delta_metrics_t metrics;
            if (!slot->used)
                continue;
            if (pe_showdown_delta_snapshot(
                    slot->operator, ctx->shares, ctx->combo_count, ctx->mass,
                    ctx->combo_count, &metrics) != PE_SOLVER_OK)
                continue;
            summary->update_count += metrics.update_count;
            summary->rebuild_count += metrics.rebuild_count;
            if (UINT64_MAX - summary->changed_opponents_total >=
                metrics.changed_opponents_total)
                summary->changed_opponents_total +=
                    metrics.changed_opponents_total;
            else
                summary->changed_opponents_total = UINT64_MAX;
            if (UINT64_MAX - summary->compatible_pairs_total >=
                metrics.compatible_pairs_total)
                summary->compatible_pairs_total +=
                    metrics.compatible_pairs_total;
            else
                summary->compatible_pairs_total = UINT64_MAX;
            if (metrics.resident_bytes <=
                SIZE_MAX - summary->resident_bytes)
                summary->resident_bytes += metrics.resident_bytes;
            else
                summary->resident_bytes = SIZE_MAX;
            if (metrics.peak_transient_bytes > summary->peak_transient_bytes)
                summary->peak_transient_bytes = metrics.peak_transient_bytes;
            if (metrics.max_share_error_bound >
                summary->max_share_error_bound)
                summary->max_share_error_bound =
                    metrics.max_share_error_bound;
            if (metrics.max_mass_error_bound >
                summary->max_mass_error_bound)
                summary->max_mass_error_bound =
                    metrics.max_mass_error_bound;
            if (slot->access_order >= newest_access)
            {
                newest_access = slot->access_order;
                summary->changed_opponents_last_update =
                    metrics.changed_opponents_last_update;
                summary->compatible_pairs_last_update =
                    metrics.compatible_pairs_last_update;
                summary->changed_fraction_last_update =
                    metrics.changed_fraction_last_update;
                summary->incremental_fraction_threshold =
                    metrics.incremental_fraction_threshold;
            }
        }
    }
}

typedef struct
{
    const pe_plo4_tree_profile_t *profile;
} cert_profile_view_t;

static int cert_tree_profile_strategy(void *user, uint16_t infoset,
                                      uint16_t action,
                                      pe_value_vec_t *out)
{
    const cert_profile_view_t *view = (const cert_profile_view_t *)user;
    const pe_plo4_tree_profile_t *profile = view ? view->profile : NULL;
    const pe_plo4_tree_profile_row_t *row;
    size_t width;

    if (!profile || !out || !out->v || out->n == 0u)
        return -1;
    row = pe_plo4_tree_profile_find_row(profile, infoset);
    width = profile->combo_width;
    if (!row || !row->probabilities || action >= row->action_count ||
        out->n != (pe_combo_id_t)width)
        return -1;
    memcpy(out->v, row->probabilities + (size_t)action * width,
           width * sizeof(*out->v));
    return 0;
}

static pe_solver_status_t cert_capture_average_profile(
    plo4_cert_ctx_t *ctx, pe_solver_t *solver,
    pe_betting_vector_game_t *game, pe_plo4_tree_profile_t *profile)
{
    const pe_plo4_river_tree_t *tree = ctx->tree;
    size_t index;
    int captured = 0;

    if (!tree || !profile || !solver)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    ctx->average_solver = solver;
    for (index = 0u; index < tree->node_count; ++index)
    {
        const pe_plo4_river_tree_node_t *node = &tree->nodes[index];
        uint16_t action;

        if (node->terminal)
            continue;
        if (!pe_plo4_tree_profile_find_row(profile, node->id))
            return PE_SOLVER_ERR_EXECUTION;
        for (action = 0u; action < node->action_count; ++action)
        {
            double *slot = pe_plo4_tree_profile_probabilities(
                profile, node->id, action);
            pe_value_vec_t values;

            if (!slot)
                return PE_SOLVER_ERR_EXECUTION;
            values = pe_vec_wrap(slot, ctx->combo_count);
            if (plo4_solver_average_strategy(&node->state, node->id, action,
                                             &values, game) != 0)
                return PE_SOLVER_ERR_EXECUTION;
            ++captured;
        }
    }
    ctx->average_solver = NULL;
    return captured > 0u ? PE_SOLVER_OK : PE_SOLVER_ERR_EXECUTION;
}

static pe_solver_status_t cert_emit_average_strategy(
    const pe_plo4_cert_spec_t *spec, pe_solver_t *solver,
    pe_plo4_cert_average_strategy_fn callback, void *user)
{
    size_t index;
    size_t emitted = 0u;

    if (!spec || !solver || !callback || spec->tree)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    if (pe_solver_strategy_count(solver) != PE_PLO4_CERT_INFOSET_COUNT)
        return PE_SOLVER_ERR_EXECUTION;
    for (index = 0u; index < pe_solver_strategy_count(solver); ++index)
    {
        pe_strategy_query_t query;
        pe_strategy_view_t view;
        pe_plo4_cert_average_strategy_row_t row;
        uint64_t key;
        double *probabilities;
        uint8_t *combo_present;
        size_t combo;
        uint16_t action;
        int actor;
        int facing;
        const pe_storage_ops_t *store = pe_solver_get_storage(solver);
        void *storage = pe_solver_get_storage_instance(solver);
        const double *locked = NULL;
        size_t locked_length = 0u;

        if (pe_solver_strategy_key_at(solver, (uint32_t)index, &key) !=
                PE_SOLVER_OK || key > 3u)
            return PE_SOLVER_ERR_EXECUTION;
        if (store && store->find && store->get_flags && storage)
        {
            uint8_t flags = 0u;
            pe_infoset_id_t id = store->find(storage, key);
            if (id == PE_INFOSET_ID_INVALID || store->get_flags(storage, id, &flags))
                return PE_SOLVER_ERR_EXECUTION;
            if (flags & PE_INFOSET_LOCKED)
            {
                locked = store->values_const(storage, id, PE_VALUES_LOCKED,
                                              &locked_length);
                if (!locked) return PE_SOLVER_ERR_EXECUTION;
            }
        }
        actor = (int)(key >> 1);
        facing = (int)(key & 1u);
        query.infoset = (uint32_t)index;
        memset(&view, 0, sizeof(view));
        if (pe_solver_strategy(solver, &query, &view) != PE_SOLVER_OK ||
            !view.values || view.action_count != 2u ||
            view.combo_count == 0u ||
            view.combo_count < spec->ranges[actor].count ||
            (locked && locked_length != 2u * (size_t)view.combo_count))
            return PE_SOLVER_ERR_EXECUTION;
        combo_present = (uint8_t *)calloc(view.combo_count,
                                          sizeof(*combo_present));
        if (!combo_present)
            return PE_SOLVER_ERR_OUT_OF_MEMORY;
        if (pe_solver_strategy_with_presence(
                solver, &query, &view, combo_present,
                view.combo_count) != PE_SOLVER_OK ||
            !view.values || view.action_count != 2u ||
            view.combo_count == 0u ||
            view.combo_count < spec->ranges[actor].count)
        {
            free(combo_present);
            return PE_SOLVER_ERR_EXECUTION;
        }
        if (spec->ranges[actor].count > SIZE_MAX / view.action_count ||
            spec->ranges[actor].count * view.action_count >
                SIZE_MAX / sizeof(*probabilities))
        {
            free(combo_present);
            return PE_SOLVER_ERR_OUT_OF_MEMORY;
        }
        probabilities = (double *)malloc(
            spec->ranges[actor].count * view.action_count *
            sizeof(*probabilities));
        if (!probabilities)
        {
            free(combo_present);
            return PE_SOLVER_ERR_OUT_OF_MEMORY;
        }
        for (action = 0u; action < view.action_count; ++action)
            for (combo = 0u; combo < spec->ranges[actor].count; ++combo)
                probabilities[(size_t)action * spec->ranges[actor].count + combo] =
                    (locked ? locked : view.values)[pe_storage_slot_at(
                        view.combo_count, action, (pe_combo_id_t)combo)];
        row.infoset_key = key;
        row.actor = (uint8_t)actor;
        row.facing_bet = (uint8_t)facing;
        row.action_count = view.action_count;
        row.combo_count = spec->ranges[actor].count;
        row.action_probabilities = probabilities;
        row.combo_present = combo_present;
        if (callback(&row, user) != 0)
        {
            free(probabilities);
            free(combo_present);
            return PE_SOLVER_ERR_EXECUTION;
        }
        free(probabilities);
        free(combo_present);
        ++emitted;
    }
    return emitted == PE_PLO4_CERT_INFOSET_COUNT
               ? PE_SOLVER_OK : PE_SOLVER_ERR_EXECUTION;
}

static pe_solver_status_t cert_validate_weighted_ranges(
    const pe_plo4_cert_spec_t *spec,
    const pe_plo4_weighted_range_t ranges[2], mask_t board)
{
    uint8_t seat;

    if (!spec || !spec->tree || !ranges || mask_popcount(board) != 5 ||
        !mask_is_valid(board))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    for (seat = 0u; seat < 2u; ++seat)
    {
        size_t index;
        if (ranges[seat].count != spec->ranges[seat].count ||
            !ranges[seat].combos)
            return PE_SOLVER_ERR_INVALID_CONFIG;
        for (index = 0u; index < ranges[seat].count; ++index)
            if (ranges[seat].combos[index].cards !=
                    spec->ranges[seat].combos[index].cards ||
                memcmp(&ranges[seat].combos[index].weight,
                       &spec->ranges[seat].combos[index].weight,
                       sizeof(double)) != 0)
                return PE_SOLVER_ERR_INVALID_CONFIG;
    }
    return PE_SOLVER_OK;
}

typedef struct
{
    const double *values;
    size_t combo_count;
} cert_policy_snapshot_t;

static int cert_snapshot_strategy(void *user, uint16_t infoset,
                                  uint16_t action,
                                  pe_value_vec_t *probabilities)
{
    const cert_policy_snapshot_t *snapshot =
        (const cert_policy_snapshot_t *)user;
    size_t width;

    if (!snapshot || !snapshot->values || !probabilities ||
        !probabilities->v ||
        infoset >= PE_PLO4_CERT_INFOSET_COUNT ||
        action >= PE_PLO4_CERT_ACTION_COUNT)
        return -1;
    width = snapshot->combo_count;
    if (probabilities->n != width)
        return -1;
    for (size_t combo = 0u; combo < probabilities->n; ++combo)
        probabilities->v[combo] =
            snapshot->values[
                ((size_t)infoset * PE_PLO4_CERT_ACTION_COUNT + action) *
                    width + combo];
    return 0;
}

static pe_solver_status_t cert_freeze_strategy(
    const pe_plo4_cert_spec_t *spec, pe_combo_count_t combo_count,
    size_t max_policy_bytes, pe_plo4_cert_spec_t *out_frozen_spec,
    cert_policy_snapshot_t *out_snapshot_context,
    double **out_snapshot)
{
    size_t width = (size_t)combo_count;
    size_t values;
    size_t bytes;
    double *snapshot;
    uint16_t infoset;
    uint16_t action;

    if (!spec || !out_frozen_spec || !out_snapshot_context || !out_snapshot ||
        !spec->strategy ||
        max_policy_bytes == 0u ||
        width > SIZE_MAX /
            (PE_PLO4_CERT_INFOSET_COUNT * PE_PLO4_CERT_ACTION_COUNT) ||
        width * PE_PLO4_CERT_INFOSET_COUNT * PE_PLO4_CERT_ACTION_COUNT >
            SIZE_MAX / sizeof(*snapshot))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    values = width * PE_PLO4_CERT_INFOSET_COUNT * PE_PLO4_CERT_ACTION_COUNT;
    bytes = values * sizeof(*snapshot);
    if (bytes > max_policy_bytes)
        return PE_SOLVER_ERR_BUDGET_EXCEEDED;
    snapshot = (double *)malloc(bytes);
    if (!snapshot)
        return PE_SOLVER_ERR_OUT_OF_MEMORY;

    for (infoset = 0u; infoset < PE_PLO4_CERT_INFOSET_COUNT; ++infoset)
    {
        double sum;
        pe_value_vec_t probabilities;
        for (action = 0u; action < PE_PLO4_CERT_ACTION_COUNT; ++action)
        {
            double *values_at = snapshot +
                ((size_t)infoset * PE_PLO4_CERT_ACTION_COUNT + action) *
                    width;
            probabilities = pe_vec_wrap(values_at, width);
            if (spec->strategy(spec->strategy_user, infoset, action,
                               &probabilities) != 0)
            {
                free(snapshot);
                return PE_SOLVER_ERR_EXECUTION;
            }
        }
        for (pe_combo_id_t combo = 0u; combo < combo_count; ++combo)
        {
            sum = 0.0;
            for (action = 0u; action < PE_PLO4_CERT_ACTION_COUNT; ++action)
            {
                double value = snapshot[
                    ((size_t)infoset * PE_PLO4_CERT_ACTION_COUNT + action) *
                        width + combo];
                if (!finite_nonnegative(value) || value > 1.0)
                {
                    free(snapshot);
                    return PE_SOLVER_ERR_INVALID_CONFIG;
                }
                sum += value;
            }
            if (!pe_finite_double(sum) ||
                fabs(sum - 1.0) > PE_PLO4_CERT_SUM_EPSILON)
            {
                free(snapshot);
                return PE_SOLVER_ERR_INVALID_CONFIG;
            }
        }
    }

    *out_frozen_spec = *spec;
    out_frozen_spec->strategy = cert_snapshot_strategy;
    out_snapshot_context->values = snapshot;
    out_snapshot_context->combo_count = width;
    out_frozen_spec->strategy_user = out_snapshot_context;
    *out_snapshot = snapshot;
    return PE_SOLVER_OK;
}

static int cert_hash_equal(const char left[PE_STRATEGY_CONTEXT_HASH_BYTES],
                           const char right[PE_STRATEGY_CONTEXT_HASH_BYTES])
{
    return strcmp(left, right) == 0;
}

static pe_solver_status_t cert_validate_row_contexts(
    const pe_plo4_cert_spec_t *spec,
    const pe_plo4_cert_strategy_rows_options_v1_t *options)
{
    const pe_strategy_context_v1_t *contexts;
    const pe_strategy_context_v1_t *base;
    size_t board_cards;
    size_t key;

    if (!spec || !options || !options->contexts)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    contexts = options->contexts;
    board_cards = (size_t)mask_popcount(spec->board);
    base = &contexts[0];
    for (key = 0u; key < PE_PLO4_CERT_INFOSET_COUNT; ++key)
    {
        const pe_strategy_context_v1_t *context = &contexts[key];
        if (!pe_strategy_context_v1_is_complete(context) ||
            context->version != PE_STRATEGY_CONTEXT_VERSION_1 ||
            context->acting_seat != (uint32_t)(key >> 1) ||
            context->legal_action_count != PE_PLO4_CERT_ACTION_COUNT ||
            context->seat_count != PE_PLO4_CERT_PLAYERS ||
            context->board_card_count != board_cards ||
            context->board_mask != (uint64_t)spec->board ||
            context->game_id != base->game_id ||
            context->variant_id != base->variant_id ||
            context->deck_card_count != base->deck_card_count ||
            context->street_id != base->street_id ||
            context->seat_count != base->seat_count ||
            context->board_card_count != base->board_card_count ||
            context->board_mask != base->board_mask ||
            !cert_hash_equal(context->canonical_game_hash,
                             base->canonical_game_hash) ||
            !cert_hash_equal(context->game_tree_hash, base->game_tree_hash) ||
            !cert_hash_equal(context->frozen_policy_hash,
                             base->frozen_policy_hash) ||
            !cert_hash_equal(context->rules_hash, base->rules_hash) ||
            !cert_hash_equal(context->payoff_hash, base->payoff_hash) ||
            !cert_hash_equal(context->rake_hash, base->rake_hash) ||
            !cert_hash_equal(context->antes_hash, base->antes_hash) ||
            !cert_hash_equal(context->range_provenance_hash,
                             base->range_provenance_hash) ||
            !cert_hash_equal(context->chance_provenance_hash,
                             base->chance_provenance_hash))
            return PE_SOLVER_ERR_INVALID_CONFIG;
        for (size_t earlier = 0u; earlier < key; ++earlier)
            if (cert_hash_equal(context->decision_context_hash,
                                contexts[earlier].decision_context_hash))
                return PE_SOLVER_ERR_INVALID_CONFIG;
    }
    if (!cert_hash_equal(contexts[0].legal_actions_hash,
                         contexts[2].legal_actions_hash) ||
        !cert_hash_equal(contexts[1].legal_actions_hash,
                         contexts[3].legal_actions_hash))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    return PE_SOLVER_OK;
}

static pe_solver_status_t cert_validate_action_ev_budget(
    size_t width, size_t max_batch_combos, size_t budget_bytes)
{
    size_t batch = max_batch_combos;
    size_t required;
    size_t availability;
    size_t batch_values;
    size_t batch_availability;

    if (budget_bytes == 0u)
        return PE_SOLVER_OK;
    if (batch > width)
        batch = width;
    if (width > SIZE_MAX / 6u / sizeof(double) || width > SIZE_MAX / 2u ||
        batch > SIZE_MAX / PE_PLO4_CERT_ACTION_COUNT / sizeof(double) ||
        batch > SIZE_MAX / PE_PLO4_CERT_ACTION_COUNT)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    required = width * 6u * sizeof(double);
    availability = width * 2u;
    if (availability > SIZE_MAX - required)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    required += availability;
    batch_values = batch * PE_PLO4_CERT_ACTION_COUNT * sizeof(double);
    batch_availability = batch * PE_PLO4_CERT_ACTION_COUNT;
    if (batch_values > SIZE_MAX - required)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    required += batch_values;
    if (batch_availability > SIZE_MAX - required)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    required += batch_availability;
    return required <= budget_bytes ? PE_SOLVER_OK
                                    : PE_SOLVER_ERR_INVALID_CONFIG;
}

static pe_solver_status_t cert_action_opponent_mass(
    plo4_cert_ctx_t *ctx, uint8_t player, const double *opponent_weights,
    double *out_mass)
{
    size_t width = (size_t)ctx->combo_count;
    size_t hero_base = (size_t)player * width;
    size_t opponent_base = (size_t)(1u - player) * width;
    pe_value_vec_t shares = pe_vec_wrap(ctx->shares, width);
    pe_showdown_path_t path = PE_SHOWDOWN_PATH_NONE;
    pe_solver_status_t status;

    status = pe_showdown_vector_mass(
        ctx->masks + hero_base, ctx->strength + hero_base, width,
        ctx->masks + opponent_base, ctx->strength + opponent_base,
        opponent_weights, width, ctx->spec->board, 1.0, &shares, ctx->mass,
        &path);
    if (status != PE_SOLVER_OK)
        return status;
    for (pe_combo_id_t combo = 0u; combo < ctx->combo_count; ++combo)
        out_mass[combo] = ctx->mass[combo];
    return PE_SOLVER_OK;
}

static pe_solver_status_t cert_action_showdown(
    plo4_cert_ctx_t *ctx, uint8_t player, double *opponent_weights,
    double pot, double invested, double *out_values, double *out_mass)
{
    pe_reach_vec_t opponent_reach;
    pe_value_vec_t values;
    pe_solver_status_t status;
    size_t width = (size_t)ctx->combo_count;

    opponent_reach = pe_vec_wrap(opponent_weights, width);
    values = pe_vec_wrap(out_values, width);
    status = showdown_values(ctx, player, &opponent_reach, pot, invested,
                             &values);
    if (status != PE_SOLVER_OK)
        return status;
    return cert_action_opponent_mass(ctx, player, opponent_weights, out_mass);
}

/* Compute action EVs against the frozen continuation policy. Values are
 * conditional on each hero combo and normalized over the legal opponent
 * mass at this decision context. */
static pe_solver_status_t cert_compute_action_evs(
    plo4_cert_ctx_t *ctx, uint8_t player, uint64_t infoset_key,
    double *opponent_weights, const double *policy_snapshot,
    double *base_mass, double *branch_weights, double *branch_values,
    double *branch_mass, double *action_evs, uint8_t *action_ev_available)
{
    size_t width = (size_t)ctx->combo_count;
    uint64_t opponent_open = (uint64_t)(1u - player) << 1;
    uint64_t opponent_facing = opponent_open + 1u;
    uint64_t own_facing = ((uint64_t)player << 1) + 1u;
    const double *opponent_open_policy =
        policy_snapshot + (size_t)opponent_open *
                              PE_PLO4_CERT_ACTION_COUNT * width;
    const double *opponent_facing_policy =
        policy_snapshot + (size_t)opponent_facing *
                              PE_PLO4_CERT_ACTION_COUNT * width;
    const double *own_facing_policy =
        policy_snapshot + (size_t)own_facing *
                              PE_PLO4_CERT_ACTION_COUNT * width;
    pe_solver_status_t status;
    size_t combo;
    uint16_t action;
    double bet = ctx->spec->bet_size;
    double root_pot = ctx->spec->pot;
    double root_invested = ctx->spec->invested[player];

    status = cert_action_opponent_mass(ctx, player, opponent_weights,
                                       base_mass);
    if (status != PE_SOLVER_OK)
        return status;
    memset(action_evs, 0,
           (size_t)PE_PLO4_CERT_ACTION_COUNT * width * sizeof(*action_evs));
    memset(action_ev_available, 0,
           (size_t)PE_PLO4_CERT_ACTION_COUNT * width *
               sizeof(*action_ev_available));

    if (infoset_key & 1u)
    {
        status = cert_action_showdown(ctx, player, opponent_weights,
                                      root_pot + 2.0 * bet,
                                      root_invested + bet, branch_values,
                                      branch_mass);
        if (status != PE_SOLVER_OK)
            return status;
        for (combo = 0u; combo < width; ++combo)
        {
            double denominator = base_mass[combo];
            if (!(denominator > 0.0))
                continue;
            action_evs[combo] = -root_invested;
            action_ev_available[combo] = 1u;
            if (branch_mass[combo] > 0.0)
            {
                action_evs[width + combo] =
                    branch_values[combo] * branch_mass[combo] / denominator;
                action_ev_available[width + combo] = 1u;
            }
        }
        return PE_SOLVER_OK;
    }

    /* A bet is followed by the opponent's fold/call policy. */
    for (combo = 0u; combo < width; ++combo)
        branch_weights[combo] = opponent_weights[combo] *
                                opponent_facing_policy[combo];
    status = cert_action_opponent_mass(ctx, player, branch_weights,
                                       branch_mass);
    if (status != PE_SOLVER_OK)
        return status;
    for (combo = 0u; combo < width; ++combo)
        branch_values[combo] = root_pot - root_invested;
    for (combo = 0u; combo < width; ++combo)
    {
        double denominator = base_mass[combo];
        if (denominator > 0.0)
            action_evs[width + combo] =
                branch_values[combo] * branch_mass[combo] / denominator;
    }
    for (combo = 0u; combo < width; ++combo)
        branch_weights[combo] = opponent_weights[combo] *
                                opponent_facing_policy[width + combo];
    status = cert_action_showdown(ctx, player, branch_weights,
                                  root_pot + 2.0 * bet,
                                  root_invested + bet, branch_values,
                                  branch_mass);
    if (status != PE_SOLVER_OK)
        return status;
    for (combo = 0u; combo < width; ++combo)
    {
        double denominator = base_mass[combo];
        if (denominator > 0.0)
        {
            action_evs[width + combo] +=
                branch_values[combo] * branch_mass[combo] / denominator;
            action_ev_available[width + combo] = 1u;
        }
    }

    /* A check is a showdown when the acting player is second. When first to
     * act, the opponent may check to showdown or bet before our facing policy
     * supplies the fold/call continuation. */
    if (player != ctx->spec->first_to_act)
    {
        status = cert_action_showdown(ctx, player, opponent_weights,
                                      root_pot, root_invested, branch_values,
                                      branch_mass);
        if (status != PE_SOLVER_OK)
            return status;
        for (combo = 0u; combo < width; ++combo)
        {
            double denominator = base_mass[combo];
            if (denominator > 0.0 && branch_mass[combo] > 0.0)
            {
                action_evs[combo] =
                    branch_values[combo] * branch_mass[combo] / denominator;
                action_ev_available[combo] = 1u;
            }
        }
    }
    else
    {
        /* Opponent checks after our check. */
        for (combo = 0u; combo < width; ++combo)
            branch_weights[combo] = opponent_weights[combo] *
                                    opponent_open_policy[combo];
        status = cert_action_showdown(ctx, player, branch_weights, root_pot,
                                      root_invested, branch_values,
                                      branch_mass);
        if (status != PE_SOLVER_OK)
            return status;
        for (combo = 0u; combo < width; ++combo)
        {
            double denominator = base_mass[combo];
            if (denominator > 0.0)
                action_evs[combo] += branch_values[combo] *
                                     branch_mass[combo] / denominator;
        }

        /* Opponent bets; our frozen facing policy then folds or calls. */
        for (combo = 0u; combo < width; ++combo)
            branch_weights[combo] = opponent_weights[combo] *
                                    opponent_open_policy[width + combo];
        status = cert_action_opponent_mass(ctx, player, branch_weights,
                                           branch_mass);
        if (status != PE_SOLVER_OK)
            return status;
        for (combo = 0u; combo < width; ++combo)
        {
            double denominator = base_mass[combo];
            if (denominator > 0.0)
                action_evs[combo] +=
                    (-root_invested) * branch_mass[combo] /
                    denominator * own_facing_policy[combo];
        }
        status = cert_action_showdown(ctx, player, branch_weights,
                                      root_pot + 2.0 * bet,
                                      root_invested + bet, branch_values,
                                      branch_mass);
        if (status != PE_SOLVER_OK)
            return status;
        for (combo = 0u; combo < width; ++combo)
        {
            double denominator = base_mass[combo];
            if (denominator > 0.0)
            {
                action_evs[combo] += branch_values[combo] *
                    branch_mass[combo] / denominator *
                    own_facing_policy[width + combo];
                action_ev_available[combo] = 1u;
            }
        }
    }

    for (action = 0u; action < PE_PLO4_CERT_ACTION_COUNT; ++action)
        for (combo = 0u; combo < width; ++combo)
            if (base_mass[combo] > 0.0 &&
                pe_finite_double(action_evs[(size_t)action * width + combo]))
                action_ev_available[(size_t)action * width + combo] = 1u;
    return PE_SOLVER_OK;
}

static pe_solver_status_t cert_emit_strategy_context(
    plo4_cert_ctx_t *ctx,
    const pe_plo4_cert_strategy_rows_options_v1_t *options,
    double joint_mass, const double *policy_snapshot,
    double *opponent_weights, double *reach_batch,
    double *policy_batch, uint8_t player, uint64_t infoset_key,
    const double *own_action_factor, double *action_workspace,
    uint8_t *action_ev_available, double *action_ev_batch,
    uint8_t *action_ev_available_batch)
{
    size_t width = (size_t)ctx->combo_count;
    size_t declared_count = ctx->spec->ranges[player].count;
    size_t batch_capacity = options->max_batch_combos;
    size_t policy_base =
        (size_t)infoset_key * PE_PLO4_CERT_ACTION_COUNT * width;
    size_t opponent_base = (size_t)(1u - player) * width;
    pe_value_vec_t shares = pe_vec_wrap(ctx->shares, width);
    pe_showdown_path_t path = PE_SHOWDOWN_PATH_NONE;
    pe_solver_status_t status;
    pe_plo4_cert_strategy_rows_v1_t rows;
    pe_betting_state_t state;
    size_t offset;
    uint16_t action;
    size_t ev_base;
    size_t ev_branch_weights;
    size_t ev_branch_values;
    size_t ev_branch_mass;
    size_t ev_values = 0u;

    if (options->max_action_ev_bytes > 0u)
    {
        if (!action_workspace || !action_ev_available || !action_ev_batch ||
            !action_ev_available_batch)
            return PE_SOLVER_ERR_INVALID_CONFIG;
        ev_base = 0u;
        ev_branch_weights = width;
        ev_branch_values = width * 2u;
        ev_branch_mass = width * 3u;
        ev_values = width * 4u;
        status = cert_compute_action_evs(
            ctx, player, infoset_key, opponent_weights, policy_snapshot,
            action_workspace + ev_base,
            action_workspace + ev_branch_weights,
            action_workspace + ev_branch_values,
            action_workspace + ev_branch_mass,
            action_workspace + ev_values, action_ev_available);
        if (status != PE_SOLVER_OK)
            return status;
    }

    status = pe_showdown_vector_mass(
        ctx->masks + (size_t)player * width,
        ctx->strength + (size_t)player * width, width,
        ctx->masks + opponent_base, ctx->strength + opponent_base,
        opponent_weights, width, ctx->spec->board, 1.0, &shares, ctx->mass,
        &path);
    if (status != PE_SOLVER_OK)
        return status;

    memset(&rows, 0, sizeof(rows));
    rows.infoset_key = infoset_key;
    rows.context = options->contexts[infoset_key];
    rows.acting_player = player;
    rows.first_to_act = ctx->spec->first_to_act;
    rows.action_count = PE_PLO4_CERT_ACTION_COUNT;
    rows.board = ctx->spec->board;
    rows.pot = ctx->spec->pot;
    rows.invested[0] = ctx->spec->invested[0];
    rows.invested[1] = ctx->spec->invested[1];
    rows.stacks[0] = ctx->spec->stacks[0];
    rows.stacks[1] = ctx->spec->stacks[1];
    if (infoset_key & 1u)
    {
        uint8_t bettor = (uint8_t)(1u - player);
        rows.pot += ctx->spec->bet_size;
        rows.invested[bettor] += ctx->spec->bet_size;
        rows.stacks[bettor] -= ctx->spec->bet_size;
    }
    rows.bet_size = ctx->spec->bet_size;
    rows.big_blind = ctx->spec->big_blind;
    rows.combo_masks = ctx->masks + (size_t)player * width;
    memset(&state, 0, sizeof(state));
    state.to_act = (int8_t)player;
    state.to_call = (infoset_key & 1u) ? 1.0 : 0.0;
    for (action = 0u; action < PE_PLO4_CERT_ACTION_COUNT; ++action)
        if (plo4_action_at(&state, action, &rows.actions[action], ctx) !=
            PE_ACTION_OK)
            return PE_SOLVER_ERR_INVALID_CONFIG;

    for (offset = 0u; offset < declared_count;)
    {
        size_t count = declared_count - offset;
        size_t combo;
        if (count > batch_capacity)
            count = batch_capacity;
        for (combo = 0u; combo < count; ++combo)
        {
            size_t index = offset + combo;
            double own_factor = own_action_factor
                ? own_action_factor[index] : 1.0;
            double reach = ctx->prior[(size_t)player * width + index] *
                           ctx->mass[index] * own_factor / joint_mass;
            if (!pe_finite_double(reach) || reach < 0.0)
                return PE_SOLVER_ERR_EXECUTION;
            reach_batch[combo] = reach;
            for (action = 0u; action < PE_PLO4_CERT_ACTION_COUNT; ++action)
                policy_batch[(size_t)action * count + combo] =
                    policy_snapshot[policy_base +
                                    (size_t)action * width + index];
        }
        rows.combo_offset = (uint32_t)offset;
        rows.combo_count = count;
        rows.combo_masks = ctx->masks + (size_t)player * width + offset;
        rows.reach_weights = reach_batch;
        rows.action_probabilities = policy_batch;
        rows.conditional_action_ev = NULL;
        rows.conditional_action_ev_available = NULL;
        rows.conditional_action_ev_kind =
            PE_PLO4_CERT_ACTION_EV_UNAVAILABLE;
        if (options->max_action_ev_bytes > 0u)
        {
            for (action = 0u; action < PE_PLO4_CERT_ACTION_COUNT; ++action)
                for (combo = 0u; combo < count; ++combo)
                {
                    size_t index = offset + combo;
                    action_ev_batch[(size_t)action * count + combo] =
                        action_workspace[ev_values +
                                         (size_t)action * width + index];
                    action_ev_available_batch[(size_t)action * count + combo] =
                        action_ev_available[(size_t)action * width + index];
                }
            rows.conditional_action_ev = action_ev_batch;
            rows.conditional_action_ev_available =
                action_ev_available_batch;
            rows.conditional_action_ev_kind =
                PE_PLO4_CERT_ACTION_EV_EXACT_FROZEN_CONTINUATION;
        }
        if (options->on_rows(&rows, options->user) != 0)
            return PE_SOLVER_ERR_EXECUTION;
        offset += count;
    }
    return PE_SOLVER_OK;
}

static pe_solver_status_t cert_emit_strategy_rows(
    plo4_cert_ctx_t *ctx, double joint_mass,
    const pe_plo4_cert_strategy_rows_options_v1_t *options,
    const double *policy_snapshot)
{
    size_t width = (size_t)ctx->combo_count;
    size_t scratch_bytes;
    double *scratch;
    double *opponent_weights;
    double *reach_batch;
    double *policy_batch;
    double *action_workspace = NULL;
    uint8_t *action_ev_available = NULL;
    double *action_ev_batch = NULL;
    uint8_t *action_ev_available_batch = NULL;
    uint8_t first;
    uint8_t second;
    uint64_t first_open;
    uint64_t second_open;
    pe_solver_status_t status;
    pe_plo4_cert_strategy_rows_options_v1_t bounded_options;
    size_t scratch_slots_per_combo;
    size_t action_workspace_bytes = 0u;
    size_t action_ev_bytes = 0u;

    if (!ctx || !options || !options->on_rows || !policy_snapshot ||
        options->max_batch_combos == 0u || ctx->combo_count > UINT32_MAX ||
        options->max_batch_combos > SIZE_MAX /
            (1u + PE_PLO4_CERT_ACTION_COUNT *
                      (options->max_action_ev_bytes > 0u ? 2u : 1u)) ||
        options->max_batch_combos *
                (1u + PE_PLO4_CERT_ACTION_COUNT *
                          (options->max_action_ev_bytes > 0u ? 2u : 1u)) >
            SIZE_MAX / sizeof(*scratch))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    bounded_options = *options;
    if (bounded_options.max_batch_combos > (size_t)ctx->combo_count)
        bounded_options.max_batch_combos = (size_t)ctx->combo_count;
    scratch_slots_per_combo =
        1u + PE_PLO4_CERT_ACTION_COUNT *
                 (bounded_options.max_action_ev_bytes > 0u ? 2u : 1u);
    scratch_bytes = bounded_options.max_batch_combos *
                    scratch_slots_per_combo * sizeof(*scratch);
    scratch = (double *)malloc(scratch_bytes);
    if (!scratch)
        return PE_SOLVER_ERR_OUT_OF_MEMORY;
    opponent_weights = (double *)malloc(width * sizeof(*opponent_weights));
    if (!opponent_weights)
    {
        free(scratch);
        return PE_SOLVER_ERR_OUT_OF_MEMORY;
    }
    reach_batch = scratch;
    policy_batch = scratch + bounded_options.max_batch_combos;
    if (bounded_options.max_action_ev_bytes > 0u)
    {
        size_t workspace_slots;
        size_t availability_bytes;
        size_t batch_ev_bytes;
        size_t batch_availability_bytes;

        if (width > SIZE_MAX / 6u / sizeof(*action_workspace) ||
            width > SIZE_MAX / 2u)
        {
            free(opponent_weights);
            free(scratch);
            return PE_SOLVER_ERR_INVALID_CONFIG;
        }
        workspace_slots = width * 6u;
        action_workspace_bytes = workspace_slots * sizeof(*action_workspace);
        availability_bytes = width * 2u;
        if (bounded_options.max_batch_combos >
                SIZE_MAX / PE_PLO4_CERT_ACTION_COUNT / sizeof(*action_ev_batch) ||
            bounded_options.max_batch_combos >
                SIZE_MAX / PE_PLO4_CERT_ACTION_COUNT)
        {
            free(opponent_weights);
            free(scratch);
            return PE_SOLVER_ERR_INVALID_CONFIG;
        }
        batch_ev_bytes = bounded_options.max_batch_combos *
                         PE_PLO4_CERT_ACTION_COUNT *
                         sizeof(*action_ev_batch);
        batch_availability_bytes = bounded_options.max_batch_combos *
                                   PE_PLO4_CERT_ACTION_COUNT;
        action_ev_bytes = action_workspace_bytes;
        if (availability_bytes > SIZE_MAX - action_ev_bytes)
            action_ev_bytes = SIZE_MAX;
        else
            action_ev_bytes += availability_bytes;
        if (batch_ev_bytes > SIZE_MAX - action_ev_bytes)
            action_ev_bytes = SIZE_MAX;
        else
            action_ev_bytes += batch_ev_bytes;
        if (batch_availability_bytes > SIZE_MAX - action_ev_bytes)
            action_ev_bytes = SIZE_MAX;
        else
            action_ev_bytes += batch_availability_bytes;
        if (action_ev_bytes > bounded_options.max_action_ev_bytes)
        {
            free(opponent_weights);
            free(scratch);
            return PE_SOLVER_ERR_INVALID_CONFIG;
        }
        action_workspace = (double *)calloc(workspace_slots,
                                             sizeof(*action_workspace));
        action_ev_available = (uint8_t *)calloc(availability_bytes, 1u);
        action_ev_available_batch = (uint8_t *)calloc(
            batch_availability_bytes, 1u);
        if (!action_workspace || !action_ev_available ||
            !action_ev_available_batch)
        {
            free(action_workspace);
            free(action_ev_available);
            free(action_ev_available_batch);
            free(opponent_weights);
            free(scratch);
            return PE_SOLVER_ERR_OUT_OF_MEMORY;
        }
        action_ev_batch = scratch +
                          bounded_options.max_batch_combos *
                              (1u + PE_PLO4_CERT_ACTION_COUNT);
    }
    first = ctx->spec->first_to_act;
    second = (uint8_t)(1u - first);
    first_open = (uint64_t)first << 1;
    second_open = (uint64_t)second << 1;

    for (pe_combo_id_t combo = 0u; combo < ctx->combo_count; ++combo)
        opponent_weights[combo] = ctx->prior[(size_t)second * width + combo];
    status = cert_emit_strategy_context(
        ctx, &bounded_options, joint_mass, policy_snapshot, opponent_weights,
        reach_batch, policy_batch, first, first_open, NULL, action_workspace,
        action_ev_available, action_ev_batch, action_ev_available_batch);

    if (status == PE_SOLVER_OK)
    {
        const double *first_open_policy =
            policy_snapshot + (size_t)first_open *
                                  PE_PLO4_CERT_ACTION_COUNT * width;
        for (pe_combo_id_t combo = 0u; combo < ctx->combo_count; ++combo)
            opponent_weights[combo] =
                ctx->prior[(size_t)first * width + combo] *
                first_open_policy[combo];
        status = cert_emit_strategy_context(
            ctx, &bounded_options, joint_mass, policy_snapshot, opponent_weights,
            reach_batch, policy_batch, second, second_open, NULL,
            action_workspace, action_ev_available, action_ev_batch,
            action_ev_available_batch);
        if (status == PE_SOLVER_OK)
        {
            for (pe_combo_id_t combo = 0u; combo < ctx->combo_count; ++combo)
                opponent_weights[combo] =
                    ctx->prior[(size_t)first * width + combo] *
                    first_open_policy[width + combo];
            status = cert_emit_strategy_context(
                ctx, &bounded_options, joint_mass, policy_snapshot, opponent_weights,
                reach_batch, policy_batch, second, second_open + 1u, NULL,
                action_workspace, action_ev_available, action_ev_batch,
                action_ev_available_batch);
        }
    }
    if (status == PE_SOLVER_OK)
    {
        const double *second_open_policy =
            policy_snapshot + (size_t)second_open *
                                  PE_PLO4_CERT_ACTION_COUNT * width;
        const double *first_open_policy =
            policy_snapshot + (size_t)first_open *
                                  PE_PLO4_CERT_ACTION_COUNT * width;
        for (pe_combo_id_t combo = 0u; combo < ctx->combo_count; ++combo)
            opponent_weights[combo] =
                ctx->prior[(size_t)second * width + combo] *
                second_open_policy[width + combo];
        status = cert_emit_strategy_context(
            ctx, &bounded_options, joint_mass, policy_snapshot, opponent_weights,
            reach_batch, policy_batch, first, first_open + 1u,
            first_open_policy, action_workspace, action_ev_available,
            action_ev_batch, action_ev_available_batch);
    }
    free(action_workspace);
    free(action_ev_available);
    free(action_ev_available_batch);
    free(opponent_weights);
    free(scratch);
    return status;
}

static pe_solver_status_t pe_plo4_cert_evaluate_impl(
    const pe_plo4_cert_spec_t *spec,
    const pe_best_response_vector_config_t *config,
    int use_delta_sweep,
    pe_vector_response_group_fn response_group,
    void *response_group_user,
    const pe_plo4_cert_strategy_rows_options_v1_t *rows_options,
    pe_plo4_cert_result_t *out_result)
{
    pe_best_response_vector_config_t defaults;
    pe_betting_rules_t rules;
    pe_betting_state_t root;
    pe_betting_vector_game_t game;
    pe_exploitability_vector_result_t measured;
    plo4_cert_ctx_t ctx;
    pe_plo4_cert_spec_t frozen_spec;
    cert_policy_snapshot_t snapshot_context;
    double *policy_snapshot = NULL;
    pe_solver_status_t status;
    double joint_mass = 0.0;
    double scale;
    pe_showdown_path_t path = PE_SHOWDOWN_PATH_NONE;
    uint8_t player;

    if (!out_result)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    memset(out_result, 0, sizeof(*out_result));
    set_verdict(out_result, PE_PLO4_CERT_VERDICT_NOT_EVALUATED,
                PE_PLO4_CERT_REASON_INVALID_GAME);
    if (!valid_spec(spec, 1))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    out_result->game_scope = spec->tree
        ? "heads-up PLO4 river, declared versioned tree, declared weighted ranges and rake"
        : (mask_popcount(spec->board) ==
                   (int)PE_PLO4_CERT_TURN_BOARD_CARDS
               ? "heads-up PLO4 turn, one fixed bet size, no rake, declared private ranges"
               : "heads-up PLO4 river, one fixed bet size, no rake, declared private ranges");
    if (spec->tree && (rows_options != NULL || use_delta_sweep))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    if (!config)
    {
        defaults = pe_best_response_vector_config_default();
        config = &defaults;
    }
    if (config->max_iterations == 0u)
        return PE_SOLVER_ERR_INVALID_CONFIG;

    memset(&ctx, 0, sizeof(ctx));
    memset(&snapshot_context, 0, sizeof(snapshot_context));
    ctx.spec = spec;
    ctx.tree = spec->tree;
    ctx.profile = NULL;
    ctx.use_delta_sweep = use_delta_sweep;
    status = build_ranges(&ctx);
    if (status == PE_SOLVER_OK && rows_options != NULL)
    {
        if (!rows_options->on_rows || rows_options->max_batch_combos == 0u ||
            rows_options->max_policy_bytes == 0u)
            status = PE_SOLVER_ERR_INVALID_CONFIG;
        else
        {
            status = cert_validate_action_ev_budget(
                (size_t)ctx.combo_count, rows_options->max_batch_combos,
                rows_options->max_action_ev_bytes);
            if (status == PE_SOLVER_OK)
                status = cert_validate_row_contexts(spec, rows_options);
            if (status == PE_SOLVER_OK)
                status = cert_freeze_strategy(
                spec, ctx.combo_count, rows_options->max_policy_bytes,
                &frozen_spec, &snapshot_context, &policy_snapshot);
            if (status == PE_SOLVER_OK)
                ctx.spec = &frozen_spec;
        }
    }
    if (status == PE_SOLVER_OK)
        status = strategy_is_normalized(&ctx);
    if (status == PE_SOLVER_OK)
        status = root_joint_mass(&ctx, &joint_mass, &path);
    if (status == PE_SOLVER_OK)
        status = init_game(&ctx, &rules, &root, &game);
    if (status != PE_SOLVER_OK)
    {
        free(policy_snapshot);
        free_ctx(&ctx);
        return status;
    }

    game.vector.response_group = response_group;
    game.vector.response_group_user = response_group_user;

    status = pe_exploitability_vector(&game.vector, config, &measured);
    pe_betting_vector_game_destroy(&game);
    if (status != PE_SOLVER_OK)
    {
        free(policy_snapshot);
        free_ctx(&ctx);
        return status;
    }

    /* The vector lane averages over the combo width; the declared game is
     * normalised over legal pairs instead, so one factor turns its sums into
     * chips per hand under the joint range distribution. */
    scale = (double)ctx.combo_count / joint_mass;
    out_result->converged = measured.converged;
    out_result->showdown_path = path;
    out_result->combo_count = ctx.combo_count;
    out_result->live_combos[0] = ctx.live_combos[0];
    out_result->live_combos[1] = ctx.live_combos[1];
    out_result->joint_mass = joint_mass;
    for (player = 0u; player < PE_PLO4_CERT_PLAYERS; ++player)
    {
        out_result->policy_value[player] =
            measured.policy_value[player] * scale;
        out_result->br_value[player] = measured.br_value[player] * scale;
        out_result->br_gap[player] = measured.br_gap[player] * scale;
        out_result->br_iterations[player] = measured.br_iterations[player];
        out_result->nashconv += out_result->br_gap[player];
    }
    out_result->exploitability = out_result->nashconv * 0.5;
    out_result->pot_reference = spec->pot;
    out_result->big_blind = spec->big_blind;
    out_result->exploitability_mbb_per_game =
        out_result->exploitability / spec->big_blind * 1000.0;
    out_result->exploitability_pct_of_pot =
        out_result->exploitability / spec->pot * 100.0;
    collect_delta_metrics(&ctx, &out_result->delta_sweep_used,
                          out_result->delta_sweep);

    if (!pe_finite_double(out_result->policy_value[0]) ||
        !pe_finite_double(out_result->policy_value[1]) ||
        !pe_finite_double(out_result->br_value[0]) ||
        !pe_finite_double(out_result->br_value[1]) ||
        !pe_finite_double(out_result->nashconv))
    {
        set_verdict(out_result, PE_PLO4_CERT_VERDICT_NOT_CERTIFIED,
                    PE_PLO4_CERT_REASON_INCOMPLETE);
        if (rows_options != NULL)
            status = cert_emit_strategy_rows(&ctx, joint_mass, rows_options,
                                            policy_snapshot);
        free(policy_snapshot);
        free_ctx(&ctx);
        return status;
    }
    if (rows_options != NULL)
    {
        status = cert_emit_strategy_rows(&ctx, joint_mass, rows_options,
                                         policy_snapshot);
        if (status != PE_SOLVER_OK)
        {
            free(policy_snapshot);
            free_ctx(&ctx);
            return status;
        }
    }
    if (use_delta_sweep)
        set_verdict(out_result, PE_PLO4_CERT_VERDICT_NOT_CERTIFIED,
                    PE_PLO4_CERT_REASON_DELTA_APPROXIMATION);
    else
        set_verdict(out_result,
                    out_result->converged ? PE_PLO4_CERT_VERDICT_CERTIFIED
                                          : PE_PLO4_CERT_VERDICT_NOT_CERTIFIED,
                    out_result->converged ? PE_PLO4_CERT_REASON_NONE
                                          : PE_PLO4_CERT_REASON_NOT_CONVERGED);
    free(policy_snapshot);
    free_ctx(&ctx);
    return PE_SOLVER_OK;
}

pe_solver_status_t pe_plo4_cert_evaluate(
    const pe_plo4_cert_spec_t *spec,
    const pe_best_response_vector_config_t *config,
    pe_plo4_cert_result_t *out_result)
{
    return pe_plo4_cert_evaluate_impl(spec, config, 0, NULL, NULL, NULL,
                                      out_result);
}

pe_solver_status_t pe_plo4_cert_evaluate_tree_profile(
    const pe_plo4_river_tree_t *tree,
    const pe_plo4_weighted_range_t ranges[2],
    mask_t board,
    const pe_plo4_tree_profile_t *profile,
    const pe_best_response_vector_config_t *config,
    pe_plo4_cert_result_t *out_result)
{
    pe_plo4_cert_spec_t spec;
    pe_omaha_range_t omaha_ranges[2];
    cert_profile_view_t view;

    if (!out_result)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (!tree || !ranges || !profile ||
        pe_plo4_tree_profile_validate(profile, tree, ranges, board) != 0)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    view.profile = profile;
    omaha_ranges[0].combos = ranges[0].combos;
    omaha_ranges[0].count = ranges[0].count;
    omaha_ranges[1].combos = ranges[1].combos;
    omaha_ranges[1].count = ranges[1].count;
    memset(&spec, 0, sizeof(spec));
    spec.board = board;
    spec.ranges = omaha_ranges;
    spec.pot = tree->config.pot;
    spec.invested[0] = tree->config.invested[0];
    spec.invested[1] = tree->config.invested[1];
    spec.stacks[0] = tree->config.stacks[0];
    spec.stacks[1] = tree->config.stacks[1];
    spec.bet_size = tree->config.pot;
    spec.big_blind = tree->config.big_blind;
    spec.first_to_act = tree->config.first_to_act;
    spec.strategy = cert_tree_profile_strategy;
    spec.strategy_user = &view;
    spec.tree = tree;
    return pe_plo4_cert_evaluate(&spec, config, out_result);
}

pe_solver_status_t pe_plo4_cert_evaluate_profile_rows_v1(
    const pe_plo4_cert_spec_t *spec,
    const pe_best_response_vector_config_t *config,
    const pe_plo4_cert_strategy_rows_options_v1_t *rows_options,
    pe_plo4_cert_result_t *out_result)
{
    if (!rows_options)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    return pe_plo4_cert_evaluate_impl(spec, config, 0, NULL, NULL,
                                      rows_options, out_result);
}

pe_solver_status_t pe_plo4_cert_evaluate_with_delta_sweep(
    const pe_plo4_cert_spec_t *spec,
    const pe_best_response_vector_config_t *config,
    pe_plo4_cert_result_t *out_result)
{
    return pe_plo4_cert_evaluate_impl(spec, config, 1, NULL, NULL, NULL,
                                      out_result);
}

pe_solver_status_t pe_plo4_cert_evaluate_grouped(
    const pe_plo4_cert_spec_t *spec,
    const pe_best_response_vector_config_t *config,
    pe_vector_response_group_fn response_group,
    void *response_group_user,
    pe_plo4_cert_result_t *out_result)
{
    pe_solver_status_t status;

    if (!response_group)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    status = pe_plo4_cert_evaluate_impl(spec, config, 0, response_group,
                                        response_group_user, NULL, out_result);
    if (status == PE_SOLVER_OK && out_result != NULL)
        set_verdict(out_result, PE_PLO4_CERT_VERDICT_NOT_CERTIFIED,
                    PE_PLO4_CERT_REASON_RESTRICTED_RESPONSE);
    return status;
}

typedef struct
{
    const pe_plo4_cert_observer_t *observer;
    plo4_cert_ctx_t *ctx;
    pe_plo4_cert_solve_timing_t *timing;
} pe_plo4_cert_observer_context_t;

static double cert_now_seconds(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0)
        return 0.;
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1000000000.;
}

static void pe_plo4_cert_forward_checkpoint(
    uint64_t iteration, double elapsed_seconds, double solve_seconds,
    double br_seconds, const pe_metrics_t *metrics, void *user)
{
    pe_plo4_cert_observer_context_t *observer_context =
        (pe_plo4_cert_observer_context_t *)user;
    const pe_plo4_cert_observer_t *observer =
        observer_context ? observer_context->observer : NULL;
    pe_plo4_cert_checkpoint_t checkpoint;

    if (observer_context && observer_context->timing)
        observer_context->timing->best_response_seconds += br_seconds;
    if (!observer || !observer->on_checkpoint || !metrics)
        return;
    checkpoint.iteration = iteration;
    checkpoint.elapsed_seconds = elapsed_seconds;
    checkpoint.solve_seconds = solve_seconds;
    checkpoint.br_seconds = br_seconds;
    checkpoint.metrics = *metrics;
    checkpoint.terminal_value_batches =
        observer_context->ctx->terminal_value_batches;
    checkpoint.terminal_value_slots =
        observer_context->ctx->terminal_value_slots;
    checkpoint.terminal_showdown_batches =
        observer_context->ctx->terminal_showdown_batches;
    observer->on_checkpoint(&checkpoint, observer->user);
}

static int pe_plo4_cert_forward_showdown_reach(
    const void *raw_state, const pe_reach_vec_t *reach,
    uint8_t player_count, double chance_reach, uint64_t iteration,
    void *user)
{
    const pe_betting_state_t *state = (const pe_betting_state_t *)raw_state;
    const pe_plo4_cert_observer_context_t *observer_context =
        (const pe_plo4_cert_observer_context_t *)user;
    const pe_plo4_cert_observer_t *observer =
        observer_context ? observer_context->observer : NULL;
    const plo4_cert_ctx_t *ctx = observer_context ? observer_context->ctx : NULL;
    pe_plo4_cert_reach_trace_t trace;

    if (!state || !reach || player_count != PE_PLO4_CERT_PLAYERS ||
        !observer_context || !observer || !ctx)
        return -1;
    if (!observer->on_showdown_reach || state->winner >= 0)
        return 0;
    if (reach[0].n != ctx->combo_count ||
        reach[1].n != ctx->combo_count)
        return -1;
    trace.iteration = iteration;
    trace.chance_reach = chance_reach;
    trace.pot = state->pot;
    trace.invested = state->invested;
    trace.reach = reach;
    trace.masks = ctx->masks;
    trace.strength = ctx->strength;
    trace.prior = ctx->prior;
    trace.combo_count = ctx->combo_count;
    return observer->on_showdown_reach(
        &trace, observer->showdown_reach_user
                   ? observer->showdown_reach_user : observer->user);
}

/* Seed a fresh solver's RAM store before its first traversal. The fixed-bet
 * river adapter has exactly two legal actions at each of its four keys. */
static pe_solver_status_t cert_seed_range_locks(
    const pe_plo4_cert_spec_t *spec, const plo4_cert_ctx_t *ctx,
    pe_solver_t *solver, const pe_plo4_cert_range_lock_t *locks, size_t count)
{
    const pe_storage_ops_t *store = pe_solver_get_storage(solver);
    void *storage = pe_solver_get_storage_instance(solver);
    unsigned seen = 0u;
    if (!store || !storage || !store->resolve || !store->values || !store->values_const ||
        !store->set_flags || !pe_storage_serves(store, PE_VALUES_LOCKED) ||
        count > PE_PLO4_CERT_INFOSET_COUNT)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    for (size_t i = 0u; i < count; ++i)
    {
        uint64_t key = locks[i].infoset_key;
        size_t width;
        if (key >= PE_PLO4_CERT_INFOSET_COUNT || (seen & (1u << key)))
            return PE_SOLVER_ERR_INVALID_CONFIG;
        seen |= 1u << key;
        width = spec->ranges[key >> 1].count;
        if (!locks[i].probabilities || width > SIZE_MAX / 2u ||
            locks[i].probability_count != 2u * width)
            return PE_SOLVER_ERR_INVALID_CONFIG;
        int selected = 0;
        for (size_t c = 0u; c < width; ++c)
        {
            double a = locks[i].probabilities[c];
            double b = locks[i].probabilities[width + c];
            if (a >= -1.0 && a <= -1.0 && b >= -1.0 && b <= -1.0) continue;
            selected = 1;
            if (!finite_nonnegative(a) || !finite_nonnegative(b) ||
                a > 1.0 || b > 1.0 || fabs(a + b - 1.0) > 1e-9)
                return PE_SOLVER_ERR_INVALID_CONFIG;
        }
        if (!selected) return PE_SOLVER_ERR_INVALID_CONFIG;
    }
    for (size_t i = 0u; i < count; ++i)
    {
        uint64_t key = locks[i].infoset_key;
        size_t width = spec->ranges[key >> 1].count, length = 0u;
        pe_infoset_id_t id = store->resolve(storage, key, 2u, ctx->combo_count,
                                            PE_STREET_UNKNOWN);
        double *values;
        if (id == PE_INFOSET_ID_INVALID ||
            !(values = store->values(storage, id, PE_VALUES_LOCKED, &length)) ||
            length != 2u * (size_t)ctx->combo_count)
            return PE_SOLVER_ERR_EXECUTION;
        int partial = 0;
        for (size_t c = 0u; c < width; ++c)
            if (locks[i].probabilities[c] < 0.0) partial = 1;
        for (size_t c = 0u; c < ctx->combo_count; ++c)
            for (size_t a = 0u; a < 2u; ++a)
                values[a * ctx->combo_count + c] = c < width
                    ? locks[i].probabilities[a * width + c] : partial ? -1.0 : 0.5;
        if (store->set_flags(storage, id, partial ? PE_INFOSET_PARTIAL_LOCKED : PE_INFOSET_LOCKED, 0u))
            return PE_SOLVER_ERR_EXECUTION;
    }
    return PE_SOLVER_OK;
}

static pe_solver_status_t pe_plo4_cert_solve_impl(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    const pe_plo4_cert_observer_t *observer,
    int use_delta_sweep, pe_plo4_cert_solve_result_t *out_result,
    int *out_delta_sweep_used,
    pe_plo4_cert_delta_metrics_t out_delta_sweep[PE_PLO4_CERT_PLAYERS],
    const pe_plo4_weighted_range_t *profile_ranges, mask_t profile_board,
    pe_plo4_tree_profile_t *out_profile,
    pe_plo4_cert_average_strategy_fn strategy_callback, void *strategy_user,
    pe_plo4_cert_solve_timing_t *timing, pe_storage_adaptive_usage_t *usage,
    const pe_plo4_cert_range_lock_t *locks, size_t lock_count, int legacy_unweighted)
{
    plo4_cert_ctx_t ctx;
    pe_betting_rules_t rules;
    pe_betting_state_t root;
    pe_betting_vector_game_t game;
    pe_solver_config_t cfg;
    pe_solver_deps_t deps;
    pe_plo4_cert_observer_context_t observer_context;
    pe_solver_t *solver = NULL;
    pe_progress_t progress = {0};
    pe_metrics_t metrics;
    pe_exploitability_vector_result_t final_measurement;
    pe_best_response_vector_config_t final_br_config;
    pe_showdown_path_t path = PE_SHOWDOWN_PATH_NONE;
    pe_solver_status_t status;
    double joint_mass = 0.0;
    double requested_target;
    double scale;
    uint8_t player;
    int weighted_priors = 0;

    if (!out_result)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    memset(out_result, 0, sizeof(*out_result));
    if (!valid_spec(spec, 0) || (spec->tree && use_delta_sweep) ||
        (use_delta_sweep &&
         mask_popcount(spec->board) != (int)PE_PLO4_CERT_RIVER_BOARD_CARDS))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    if (strategy_callback && (spec->tree || out_profile))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    if (lock_count && (!locks || spec->tree || use_delta_sweep ||
                       mask_popcount(spec->board) != (int)PE_PLO4_CERT_RIVER_BOARD_CARDS))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    if (out_profile)
    {
        if (!spec->tree || !profile_ranges ||
            cert_validate_weighted_ranges(spec, profile_ranges,
                                          profile_board) != PE_SOLVER_OK ||
            pe_plo4_tree_profile_init(spec->tree, profile_ranges,
                                      profile_board, "average_policy",
                                      out_profile) != 0)
            return PE_SOLVER_ERR_INVALID_CONFIG;
    }
    cfg = config ? *config : pe_solver_config_default();
    for (player = 0u; player < PE_PLO4_CERT_PLAYERS; ++player)
        for (size_t i = 0u; i < spec->ranges[player].count; ++i)
            if (!(spec->ranges[player].combos[i].weight >= 1.0 &&
                  spec->ranges[player].combos[i].weight <= 1.0))
                weighted_priors = 1;
    if (legacy_unweighted) weighted_priors = 0;
    /* Root weights must participate in training as well as BR measurement. */
    if (weighted_priors)
    {
        /* The scalar CFR preset expands to a scalar traversal. Its vector
         * counterpart has the same regret and averaging rules. */
        if (cfg.algorithm.preset == PE_PRESET_CFR)
            cfg.algorithm.preset = PE_PRESET_CFR_VECTOR;
        else if (cfg.algorithm.preset == PE_PRESET_ECFR)
        {
            /* ECFR has no vector preset. Preserve its expanded axes while
               selecting the weighted full-vector traversal. */
            if (pe_preset_expand(cfg.algorithm.preset, &cfg.algorithm))
                return PE_SOLVER_ERR_INVALID_CONFIG;
            cfg.algorithm.preset = PE_PRESET_CUSTOM;
        }
        cfg.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
    }
    if (lock_count && cfg.execution.precision != PE_PREC_F64)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    if (use_delta_sweep)
    {
        /* Periodic in-loop best-response checks traverse terminal reaches too;
         * they are not CFR iterates and would contaminate the reach-density
         * trace. Run only the declared CFR iteration budget, then measure the
         * completed average policy separately through the exact operator. */
        if (cfg.max_iterations == 0u || cfg.target_exploitability_mbb > 0.0 ||
            cfg.target_nash_conv_mbb > 0.0 ||
            cfg.target_max_br_gap_mbb > 0.0)
            return PE_SOLVER_ERR_INVALID_CONFIG;
        cfg.exploitability_interval = 0u;
    }

    memset(&ctx, 0, sizeof(ctx));
    ctx.spec = spec;
    ctx.tree = spec->tree;
    ctx.profile = NULL;
    ctx.use_delta_sweep = use_delta_sweep;
    status = build_ranges(&ctx);
    if (status == PE_SOLVER_OK)
        status = root_joint_mass(&ctx, &joint_mass, &path);
    if (status == PE_SOLVER_OK)
        status = init_game(&ctx, &rules, &root, &game);
    if (status != PE_SOLVER_OK)
    {
        if (out_profile)
            pe_plo4_tree_profile_free(out_profile);
        free_ctx(&ctx);
        return status;
    }

    /* The solver owns the regrets: it must not read the fixed-strategy
       callback the measurement path installs. */
    game.vector.strategy = NULL;
    cfg.problem.expected_infosets = ctx.tree
        ? ctx.tree->decision_count
        : (size_t)PE_PLO4_CERT_INFOSET_COUNT;
    cfg.problem.expected_actions = ctx.tree
        ? ctx.tree->max_action_count
        : (uint16_t)PE_PLO4_CERT_ACTION_COUNT;
    cfg.problem.expected_combos = ctx.combo_count;
    cfg.execution.big_blind = spec->big_blind;

    /* The target arrives in chips-per-hand mbb, while the solver compares the
       vector lane's per-combo gap sum. One fixed factor converts the two. */
    requested_target = cfg.target_exploitability_mbb;
    if (requested_target > 0.0)
        cfg.target_exploitability_mbb =
            requested_target * 2.0 * joint_mass / (double)ctx.combo_count;

    deps = pe_solver_deps_default();
    deps.vector_game = &game.vector;
    if (timing || (observer && (observer->on_checkpoint || observer->on_showdown_reach)))
    {
        observer_context.observer = observer;
        observer_context.ctx = &ctx;
        observer_context.timing = timing;
        if (timing || observer->on_checkpoint)
        {
            deps.on_measurement = pe_plo4_cert_forward_checkpoint;
            deps.measurement_user = &observer_context;
        }
        if (observer && observer->on_showdown_reach)
        {
            deps.on_terminal_reach = pe_plo4_cert_forward_showdown_reach;
            deps.terminal_reach_user = &observer_context;
        }
    }
    solver = pe_solver_create(&cfg, &deps);
    if (!solver)
    {
        if (out_profile)
            pe_plo4_tree_profile_free(out_profile);
        pe_betting_vector_game_destroy(&game);
        free_ctx(&ctx);
        return PE_SOLVER_ERR_INVALID_CONFIG;
    }
    if (weighted_priors && pe_solver_set_weighted_priors(solver, 1) != PE_SOLVER_OK)
    {
        pe_solver_destroy(solver);
        if (out_profile) pe_plo4_tree_profile_free(out_profile);
        pe_betting_vector_game_destroy(&game);
        free_ctx(&ctx);
        return PE_SOLVER_ERR_INVALID_CONFIG;
    }
    if (lock_count)
    {
        status = cert_seed_range_locks(spec, &ctx, solver, locks, lock_count);
        if (status != PE_SOLVER_OK)
        {
            pe_solver_destroy(solver);
            pe_betting_vector_game_destroy(&game);
            free_ctx(&ctx);
            return status;
        }
    }
    {
        double started = timing ? cert_now_seconds() : 0.;
        status = pe_solver_run(solver);
        if (timing)
            timing->solve_seconds = fmax(0., cert_now_seconds() - started -
                                             timing->best_response_seconds);
    }
    if (status == PE_SOLVER_OK)
        status = pe_solver_progress(solver, &progress);
    if (status == PE_SOLVER_OK)
    {
        status = pe_solver_metrics(solver, &metrics);
        if (use_delta_sweep && status == PE_SOLVER_ERR_INVALID_STATE)
            status = PE_SOLVER_OK;
    }
    if (status == PE_SOLVER_OK && out_profile)
        status = cert_capture_average_profile(&ctx, solver, &game, out_profile);
    if (status == PE_SOLVER_OK && out_profile)
    {
        if (pe_plo4_tree_profile_seal(out_profile) != 0 ||
            pe_plo4_tree_profile_validate(out_profile, spec->tree,
                                          profile_ranges,
                                          profile_board) != 0)
            status = PE_SOLVER_ERR_EXECUTION;
    }
    if (status != PE_SOLVER_OK)
    {
        if (out_profile)
            pe_plo4_tree_profile_free(out_profile);
        pe_solver_destroy(solver);
        pe_betting_vector_game_destroy(&game);
        free_ctx(&ctx);
        return status;
    }

    scale = (double)ctx.combo_count / joint_mass;
    out_result->metrics = metrics;
    out_result->metrics.exploitability_raw = metrics.exploitability_raw * scale;
    out_result->metrics.nash_conv = out_result->metrics.exploitability_raw;
    out_result->metrics.nash_conv_bb_per_game =
        out_result->metrics.exploitability_raw / spec->big_blind;
    out_result->metrics.nash_conv_mbb_per_game =
        out_result->metrics.nash_conv_bb_per_game * 1000.0;
    out_result->nash_conv = out_result->metrics.exploitability_raw;
    for (player = 0u; player < PE_PLO4_CERT_PLAYERS; ++player)
        out_result->metrics.br_gap[player] = metrics.br_gap[player] * scale;
    out_result->exploitability = out_result->nash_conv * 0.5;
    out_result->exploitability_mbb_per_game =
        out_result->exploitability / spec->big_blind * 1000.0;
    out_result->exploitability_pct_of_pot =
        out_result->exploitability / spec->pot * 100.0;
    out_result->iterations = progress.iteration;
    out_result->complete = progress.complete;
    out_result->target_reached =
        requested_target > 0.0 &&
        out_result->exploitability_mbb_per_game <= requested_target;
    out_result->combo_count = ctx.combo_count;
    out_result->joint_mass = joint_mass;
    out_result->terminal_value_batches = ctx.terminal_value_batches;
    out_result->terminal_value_slots = ctx.terminal_value_slots;
    out_result->terminal_showdown_batches = ctx.terminal_showdown_batches;
    collect_delta_metrics(&ctx, out_delta_sweep_used, out_delta_sweep);

    if (use_delta_sweep)
    {
        /* Do not fold the independent best-response traversal into the delta
         * counters: the reach trace above now contains solver traversals only. */
        ctx.use_delta_sweep = 0;
        ctx.average_solver = solver;
        game.vector.strategy = plo4_solver_average_strategy;
        final_br_config = pe_best_response_vector_config_default();
        {
            double started = timing ? cert_now_seconds() : 0.;
            status = pe_exploitability_vector(&game.vector, &final_br_config,
                                              &final_measurement);
            if (timing)
                timing->best_response_seconds += fmax(0., cert_now_seconds() - started);
        }
        if (status != PE_SOLVER_OK)
        {
            if (out_profile)
                pe_plo4_tree_profile_free(out_profile);
            pe_solver_destroy(solver);
            pe_betting_vector_game_destroy(&game);
            free_ctx(&ctx);
            return status;
        }
        out_result->nash_conv = 0.0;
        for (player = 0u; player < PE_PLO4_CERT_PLAYERS; ++player)
        {
            out_result->metrics.br_gap[player] =
                final_measurement.br_gap[player] * scale;
            out_result->nash_conv += out_result->metrics.br_gap[player];
        }
        out_result->metrics.exploitability_raw = out_result->nash_conv;
        out_result->metrics.nash_conv = out_result->nash_conv;
        out_result->metrics.nash_conv_bb_per_game =
            out_result->nash_conv / spec->big_blind;
        out_result->metrics.nash_conv_mbb_per_game =
            out_result->metrics.nash_conv_bb_per_game * 1000.0;
        out_result->metrics.br_mode = PE_BR_EXACT;
        out_result->metrics.measurement_iteration = progress.iteration;
        out_result->exploitability = out_result->nash_conv * 0.5;
        out_result->exploitability_mbb_per_game =
            out_result->exploitability / spec->big_blind * 1000.0;
        out_result->exploitability_pct_of_pot =
            out_result->exploitability / spec->pot * 100.0;
    }

    if (strategy_callback)
    {
        status = cert_emit_average_strategy(
            spec, solver, strategy_callback, strategy_user);
        if (status != PE_SOLVER_OK)
        {
            if (out_profile)
                pe_plo4_tree_profile_free(out_profile);
            pe_solver_destroy(solver);
            pe_betting_vector_game_destroy(&game);
            free_ctx(&ctx);
            return status;
        }
    }

    if (usage)
    {
        status = pe_solver_adaptive_usage(solver, usage);
        if (status != PE_SOLVER_OK)
        {
            if (out_profile)
                pe_plo4_tree_profile_free(out_profile);
            pe_solver_destroy(solver);
            pe_betting_vector_game_destroy(&game);
            free_ctx(&ctx);
            return status;
        }
    }
    pe_solver_destroy(solver);
    pe_betting_vector_game_destroy(&game);
    free_ctx(&ctx);
    return PE_SOLVER_OK;
}

pe_solver_status_t pe_plo4_cert_solve(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    pe_plo4_cert_solve_result_t *out_result)
{
    return pe_plo4_cert_solve_impl(spec, config, NULL, 0, out_result, NULL,
                                   NULL, NULL, 0u, NULL, NULL, NULL, NULL, NULL, NULL, 0u, 0);
}

pe_solver_status_t pe_plo4_cert_solve_locked_ranges(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    const pe_plo4_cert_range_lock_t *locks, size_t lock_count,
    pe_plo4_cert_average_strategy_fn on_average_strategy_row, void *user,
    pe_plo4_cert_solve_result_t *out_result)
{
    if (!spec || !spec->ranges || !locks || !lock_count ||
        lock_count > PE_PLO4_CERT_INFOSET_COUNT)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    for (size_t i = 0u; i < lock_count; ++i)
    {
        uint64_t key = locks[i].infoset_key;
        size_t width;
        if (key >= PE_PLO4_CERT_INFOSET_COUNT || !locks[i].probabilities)
            return PE_SOLVER_ERR_INVALID_CONFIG;
        width = spec->ranges[key >> 1].count;
        if (width > SIZE_MAX / 2u || locks[i].probability_count != 2u * width)
            return PE_SOLVER_ERR_INVALID_CONFIG;
        for (size_t j = 0u; j < locks[i].probability_count; ++j)
            if (locks[i].probabilities[j] < 0.0) return PE_SOLVER_ERR_INVALID_CONFIG;
    }
    return pe_plo4_cert_solve_impl(spec, config, NULL, 0, out_result,
        NULL, NULL, NULL, 0u, NULL, on_average_strategy_row, user,
        NULL, NULL, locks, lock_count, 0);
}

pe_solver_status_t pe_plo4_cert_solve_locked_combos(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    const pe_plo4_cert_range_lock_t *locks, size_t lock_count,
    pe_plo4_cert_average_strategy_fn on_average_strategy_row, void *user,
    pe_plo4_cert_solve_result_t *out_result)
{
    if (!locks || !lock_count || lock_count > PE_PLO4_CERT_INFOSET_COUNT)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    return pe_plo4_cert_solve_impl(spec, config, NULL, 0, out_result,
        NULL, NULL, NULL, 0u, NULL, on_average_strategy_row, user,
        NULL, NULL, locks, lock_count, 0);
}

pe_solver_status_t pe_plo4_cert_solve_export(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    pe_plo4_cert_average_strategy_fn on_average_strategy_row, void *user,
    pe_plo4_cert_solve_result_t *out_result)
{
    if (!on_average_strategy_row) return PE_SOLVER_ERR_NULL_ARGUMENT;
    return pe_plo4_cert_solve_impl(spec, config, NULL, 0, out_result,
        NULL, NULL, NULL, 0u, NULL, on_average_strategy_row, user,
        NULL, NULL, NULL, 0u, 0);
}

pe_solver_status_t pe_plo4_cert_solve_observed(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    const pe_plo4_cert_observer_t *observer,
    pe_plo4_cert_solve_result_t *out_result)
{
    return pe_plo4_cert_solve_impl(spec, config, observer, 0, out_result,
                                   NULL, NULL, NULL, 0u, NULL, NULL, NULL, NULL, NULL, NULL, 0u, 0);
}

pe_solver_status_t pe_plo4_cert_solve_observed_turn_strategy(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    const pe_plo4_cert_observer_t *observer,
    pe_plo4_cert_average_strategy_fn on_average_strategy_row,
    void *average_strategy_user, pe_plo4_cert_solve_result_t *out_result)
{
    if (!on_average_strategy_row)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (!spec || mask_popcount(spec->board) != (int)PE_PLO4_CERT_TURN_BOARD_CARDS)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    return pe_plo4_cert_solve_impl(
        spec, config, observer, 0, out_result, NULL, NULL, NULL, 0u, NULL,
        on_average_strategy_row, average_strategy_user, NULL, NULL, NULL, 0u, 0);
}

pe_solver_status_t pe_plo4_cert_solve_tree_profile(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    const pe_plo4_weighted_range_t ranges[2], mask_t board,
    pe_plo4_tree_profile_t *out_profile,
    pe_plo4_cert_solve_result_t *out_result)
{
    if (!out_profile || !out_result)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    memset(out_profile, 0, sizeof(*out_profile));
    return pe_plo4_cert_solve_impl(spec, config, NULL, 0, out_result, NULL,
                                   NULL, ranges, board, out_profile, NULL, NULL, NULL, NULL, NULL, 0u, 0);
}

pe_solver_status_t pe_plo4_cert_solve_observed_tree_profile(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    const pe_plo4_cert_observer_t *observer,
    const pe_plo4_weighted_range_t ranges[2], mask_t board,
    pe_plo4_tree_profile_t *out_profile,
    pe_plo4_cert_solve_result_t *out_result)
{
    if (!out_profile || !out_result)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    memset(out_profile, 0, sizeof(*out_profile));
    return pe_plo4_cert_solve_impl(spec, config, observer, 0, out_result,
                                   NULL, NULL, ranges, board, out_profile, NULL, NULL, NULL, NULL, NULL, 0u, 0);
}

/* Reproduce historical profiles trained without root priors. Certification
 * and exported range weights still use the declared weighted ranges. */
pe_solver_status_t pe_plo4_cert_solve_observed_tree_profile_legacy_unweighted(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    const pe_plo4_cert_observer_t *observer,
    const pe_plo4_weighted_range_t ranges[2], mask_t board,
    pe_plo4_tree_profile_t *out_profile,
    pe_plo4_cert_solve_result_t *out_result)
{
    if (!out_profile || !out_result)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    memset(out_profile, 0, sizeof(*out_profile));
    return pe_plo4_cert_solve_impl(spec, config, observer, 0, out_result,
        NULL, NULL, ranges, board, out_profile, NULL, NULL, NULL, NULL, NULL, 0u, 1);
}

pe_solver_status_t pe_plo4_cert_solve_observed_tree_profile_usage(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    const pe_plo4_cert_observer_t *observer,
    const pe_plo4_weighted_range_t ranges[2], mask_t board,
    pe_plo4_tree_profile_t *out_profile,
    pe_plo4_cert_solve_result_t *out_result, pe_storage_adaptive_usage_t *usage)
{
    if (!out_profile || !out_result || !usage)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    memset(out_profile, 0, sizeof(*out_profile));
    memset(usage, 0, sizeof(*usage));
    if (!config || config->execution.precision != PE_PREC_ADAPTIVE)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    return pe_plo4_cert_solve_impl(spec, config, observer, 0, out_result,
                                   NULL, NULL, ranges, board, out_profile,
                                   NULL, NULL, NULL, usage, NULL, 0u, 0);
}

pe_solver_status_t pe_plo4_cert_solve_with_delta_sweep(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    pe_plo4_cert_delta_solve_result_t *out_result)
{
    if (!out_result)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    memset(out_result, 0, sizeof(*out_result));
    return pe_plo4_cert_solve_impl(
        spec, config, NULL, 1, &out_result->solve,
        &out_result->delta_sweep_used, out_result->delta_sweep,
        NULL, 0u, NULL, NULL, NULL, NULL, NULL, NULL, 0u, 0);
}

pe_solver_status_t pe_plo4_cert_solve_timed(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    int use_delta_sweep, pe_plo4_cert_delta_solve_result_t *out_result,
    pe_plo4_cert_solve_timing_t *timing)
{
    if (!out_result || !timing)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    memset(out_result, 0, sizeof(*out_result));
    memset(timing, 0, sizeof(*timing));
    return pe_plo4_cert_solve_impl(
        spec, config, NULL, use_delta_sweep, &out_result->solve,
        &out_result->delta_sweep_used, out_result->delta_sweep,
        NULL, 0u, NULL, NULL, NULL, timing, NULL, NULL, 0u, 0);
}

pe_solver_status_t pe_plo4_cert_solve_timed_export(
    const pe_plo4_cert_spec_t *spec, const pe_solver_config_t *config,
    int use_delta_sweep, pe_plo4_cert_average_strategy_fn on_average_strategy_row,
    void *user, pe_plo4_cert_delta_solve_result_t *out_result,
    pe_plo4_cert_solve_timing_t *timing)
{
    if (!spec || !on_average_strategy_row || !out_result || !timing)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (spec->tree || mask_popcount(spec->board) != 5 ||
        (use_delta_sweep != 0 && use_delta_sweep != 1))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    memset(out_result, 0, sizeof(*out_result));
    memset(timing, 0, sizeof(*timing));
    return pe_plo4_cert_solve_impl(spec, config, NULL, use_delta_sweep,
        &out_result->solve, &out_result->delta_sweep_used, out_result->delta_sweep,
        NULL, 0u, NULL, on_average_strategy_row, user, timing, NULL, NULL, 0u, 0);
}

const char *pe_plo4_cert_verdict_name(pe_plo4_cert_verdict_t verdict)
{
    switch (verdict)
    {
    case PE_PLO4_CERT_VERDICT_CERTIFIED: return "certified";
    case PE_PLO4_CERT_VERDICT_NOT_CERTIFIED: return "not_certified";
    case PE_PLO4_CERT_VERDICT_NOT_EVALUATED:
    default: return "not_evaluated";
    }
}

const char *pe_plo4_cert_reason_name(pe_plo4_cert_reason_t reason)
{
    switch (reason)
    {
    case PE_PLO4_CERT_REASON_INVALID_GAME: return "invalid_game";
    case PE_PLO4_CERT_REASON_NOT_CONVERGED: return "not_converged";
    case PE_PLO4_CERT_REASON_INCOMPLETE: return "incomplete";
    case PE_PLO4_CERT_REASON_SAMPLED: return "sampled";
    case PE_PLO4_CERT_REASON_DELTA_APPROXIMATION:
        return "delta_approximation";
    case PE_PLO4_CERT_REASON_RESTRICTED_RESPONSE:
        return "restricted_response";
    case PE_PLO4_CERT_REASON_NONE:
    default: return "none";
    }
}
