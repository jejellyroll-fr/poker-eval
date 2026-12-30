/*
 * best_response_ii.c - Vector information-set best response (BR-02)
 */

#include <poker_eval/core/pcg_rng.h>
#include <poker_eval/solver/pe_best_response.h>
#include <poker_eval/solver/pe_traversal.h>

#include "finite_double.h"

#include <float.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define PE_BR_MAX_ACTIONS 32u
#define PE_BR_INITIAL_TABLE 64u

typedef struct
{
    uint64_t group_key;
    pe_combo_id_t combo;
} pe_br_group_item_t;

typedef struct
{
    uint64_t key;
    uint16_t action_count;
    pe_combo_id_t *selected;
    uint64_t *response_groups;
    double *action_values;
    double *fixed_policy;
    int8_t *fixed;
    int fixed_bound;
    int used;
} pe_br_info_t;

typedef struct
{
    const pe_vector_game_t *game;
    uint8_t br_player;
    pe_combo_count_t combo_count;
    pe_br_info_t *table;
    size_t table_capacity;
    size_t count;
    size_t visited_nodes;
    int failed;
    pe_br_fixed_combo_fn fixed;
    void *fixed_user;
} pe_br_ctx_t;

static size_t br_hash(uint64_t key, size_t capacity)
{
    return (size_t)(pe_rng_mix(key) & (uint64_t)(capacity - 1u));
}

static int br_table_grow(pe_br_ctx_t *ctx)
{
    pe_br_info_t *old = ctx->table;
    size_t old_capacity = ctx->table_capacity;
    size_t capacity = old_capacity ? old_capacity * 2u : PE_BR_INITIAL_TABLE;
    pe_br_info_t *grown = (pe_br_info_t *)calloc(capacity, sizeof(*grown));
    size_t i;

    if (!grown)
        return -1;
    ctx->table = grown;
    ctx->table_capacity = capacity;
    ctx->count = 0;
    for (i = 0; i < old_capacity; ++i)
    {
        size_t slot;
        if (!old[i].used)
            continue;
        slot = br_hash(old[i].key, capacity);
        while (grown[slot].used)
            slot = (slot + 1u) & (capacity - 1u);
        grown[slot] = old[i];
        ctx->count++;
    }
    free(old);
    return 0;
}

static void br_info_free(pe_br_info_t *entry)
{
    free(entry->selected);
    free(entry->response_groups);
    free(entry->action_values);
    free(entry->fixed_policy);
    free(entry->fixed);
    entry->selected = NULL;
    entry->response_groups = NULL;
    entry->action_values = NULL;
    entry->fixed_policy = NULL;
    entry->fixed = NULL;
}

static void br_table_free(pe_br_ctx_t *ctx)
{
    size_t i;

    for (i = 0; i < ctx->table_capacity; ++i)
        if (ctx->table[i].used)
            br_info_free(&ctx->table[i]);
    free(ctx->table);
    ctx->table = NULL;
    ctx->table_capacity = 0u;
    ctx->count = 0u;
}

static pe_br_info_t *br_find_info(pe_br_ctx_t *ctx, uint64_t key,
                                  uint16_t action_count, int create)
{
    size_t slot;

    if (!ctx->table_capacity && br_table_grow(ctx) != 0)
        return NULL;
    if (create && (ctx->count + 1u) * 10u >= ctx->table_capacity * 7u)
    {
        if (br_table_grow(ctx) != 0)
            return NULL;
    }
    slot = br_hash(key, ctx->table_capacity);
    for (;;)
    {
        pe_br_info_t *entry = &ctx->table[slot];
        if (!entry->used)
        {
            size_t values_count;
            if (!create)
                return NULL;
            if (action_count == 0u ||
                (size_t)action_count > SIZE_MAX / ctx->combo_count ||
                (size_t)action_count * ctx->combo_count >
                    SIZE_MAX / sizeof(*entry->action_values))
                return NULL;
            memset(entry, 0, sizeof(*entry));
            entry->selected = (pe_combo_id_t *)calloc(
                ctx->combo_count, sizeof(*entry->selected));
            if (ctx->game->response_group)
                entry->response_groups = (uint64_t *)calloc(
                    ctx->combo_count, sizeof(*entry->response_groups));
            values_count = (size_t)action_count * ctx->combo_count;
            entry->action_values = (double *)calloc(
                values_count, sizeof(*entry->action_values));
            if (ctx->fixed)
            {
                entry->fixed = (int8_t *)malloc(ctx->combo_count);
                entry->fixed_policy = (double *)calloc(values_count, sizeof(double));
                if (entry->fixed) memset(entry->fixed, -1, ctx->combo_count);
            }
            if (!entry->selected ||
                (ctx->fixed && (!entry->fixed || !entry->fixed_policy)) ||
                (ctx->game->response_group && !entry->response_groups) ||
                !entry->action_values)
            {
                br_info_free(entry);
                return NULL;
            }
            entry->used = 1;
            entry->key = key;
            entry->action_count = action_count;
            ctx->count++;
            return entry;
        }
        if (entry->key == key)
        {
            if (entry->action_count != action_count)
            {
                ctx->failed = 1;
                return NULL;
            }
            return entry;
        }
        slot = (slot + 1u) & (ctx->table_capacity - 1u);
    }
}

static void br_free_reach(pe_reach_vec_t *reach, uint8_t player_count)
{
    uint8_t player;
    for (player = 0; player < player_count; ++player)
        pe_vec_free(&reach[player]);
}

static int br_public_mask(const pe_vector_game_t *game, const void *state,
                          pe_reach_vec_t *reach)
{
    if (!game->combo_available) return 0;
    for (uint8_t p = 0; p < game->player_count; ++p)
        for (pe_combo_id_t c = 0; c < game->combo_count; ++c)
        {
            int available = game->combo_available(state, p, c, game->user);
            if (available < 0) return -1;
            if (!available) reach[p].v[c] = 0.0;
        }
    return 0;
}

static int br_public_valid(const pe_vector_game_t *game)
{
    return (!!game->combo_available == !!game->chance_weight_denominator) &&
           (!game->combo_available ||
            (game->player_count == 2 && game->is_chance &&
             game->chance_outcome_count && game->chance_outcome_weight &&
             game->apply_chance));
}

/* Root reach: the caller's private-combo priors when the game declares them,
 * and one per combo otherwise. Seeding the reach is what lets a weighted
 * range be measured without teaching the strategy callback about chance. */
static pe_solver_status_t br_seed_root_reach(const pe_vector_game_t *game,
                                             pe_reach_vec_t *reach)
{
    uint8_t player;

    memset(reach, 0, PE_TRAVERSAL_MAX_PLAYERS * sizeof(*reach));
    for (player = 0; player < game->player_count; ++player)
    {
        pe_combo_id_t combo;

        if (pe_vec_alloc(&reach[player], game->combo_count) != PE_SOLVER_OK)
        {
            br_free_reach(reach, player);
            return PE_SOLVER_ERR_OUT_OF_MEMORY;
        }
        if (!game->combo_prior)
        {
            pe_vec_fill(&reach[player], 1.0);
            continue;
        }
        for (combo = 0u; combo < game->combo_count; ++combo)
        {
            double weight = 0.0;
            if (game->combo_prior(player, combo, &weight, game->user) != 0 ||
                !pe_finite_double(weight) || weight < 0.0)
            {
                br_free_reach(reach, (uint8_t)(player + 1u));
                return PE_SOLVER_ERR_INVALID_CONFIG;
            }
            reach[player].v[combo] = weight;
        }
    }
    if (br_public_mask(game, game->root, reach))
    {
        br_free_reach(reach, game->player_count);
        return PE_SOLVER_ERR_INVALID_CONFIG;
    }
    return PE_SOLVER_OK;
}

static void br_release_child(const pe_vector_game_t *game,
                             const void *child)
{
    if (game->release_state && child)
        game->release_state(child, game->user);
}

static int br_copy_reach(const pe_reach_vec_t *source,
                         pe_reach_vec_t *destination,
                         uint8_t player_count, pe_combo_count_t combo_count)
{
    uint8_t player;
    memset(destination, 0, PE_TRAVERSAL_MAX_PLAYERS * sizeof(*destination));
    for (player = 0; player < player_count; ++player)
    {
        if (pe_vec_alloc(&destination[player], combo_count) != PE_SOLVER_OK)
        {
            br_free_reach(destination, player);
            return -1;
        }
        pe_vec_copy(&destination[player], &source[player]);
    }
    return 0;
}

static int br_combo_is_compatible(const pe_vector_game_t *game,
                                  const void *state, uint8_t player,
                                  pe_combo_id_t player_combo, uint8_t opponent,
                                  pe_combo_id_t opponent_combo)
{
    int compatible;

    if (!game->combo_compatible)
        return 1;
    compatible = game->combo_compatible(state, player, player_combo,
                                        opponent, opponent_combo, game->user);
    return compatible < 0 ? -1 : compatible != 0;
}

static int br_joint_opponent_reach(
    const pe_vector_game_t *game, const void *state,
    const pe_reach_vec_t *reach, uint8_t acting, const uint8_t *opponents,
    uint8_t opponent_count, uint8_t depth, pe_combo_id_t own_combo,
    pe_combo_id_t *selected, double partial, double *out)
{
    pe_combo_id_t opponent_combo;

    if (depth == opponent_count)
    {
        *out += partial;
        return pe_finite_double(*out) ? 0 : -1;
    }
    for (opponent_combo = 0u; opponent_combo < game->combo_count;
         ++opponent_combo)
    {
        double reach_weight = reach[opponents[depth]].v[opponent_combo];
        uint8_t previous;
        int compatible;

        if (!pe_finite_double(reach_weight) || reach_weight < 0.0)
            return -1;
        if (!(reach_weight > 0.0))
            continue;
        compatible = br_combo_is_compatible(
            game, state, acting, own_combo, opponents[depth], opponent_combo);
        if (compatible < 0)
            return -1;
        if (!compatible)
            continue;
        for (previous = 0u; previous < depth; ++previous)
        {
            compatible = br_combo_is_compatible(
                game, state, opponents[depth], opponent_combo,
                opponents[previous], selected[previous]);
            if (compatible < 0)
                return -1;
            if (!compatible)
                break;
        }
        if (previous != depth)
            continue;
        selected[depth] = opponent_combo;
        if (partial > 0.0 && reach_weight > DBL_MAX / partial)
            return -1;
        if (br_joint_opponent_reach(
                game, state, reach, acting, opponents, opponent_count,
                (uint8_t)(depth + 1u), own_combo, selected,
                partial * reach_weight, out) != 0)
            return -1;
    }
    return 0;
}

static int br_aggregate_opponent_reach(const pe_vector_game_t *game,
                                       const void *state,
                                       const pe_reach_vec_t *reach,
                                       uint8_t acting, pe_combo_id_t own_combo,
                                       double *out)
{
    uint8_t opponents[PE_TRAVERSAL_MAX_PLAYERS] = {0};
    pe_combo_id_t selected[PE_TRAVERSAL_MAX_PLAYERS] = {0};
    uint8_t opponent_count = 0u;
    uint8_t player;

    *out = 0.0;
    for (player = 0u; player < game->player_count; ++player)
        if (player != acting)
            opponents[opponent_count++] = player;
    return br_joint_opponent_reach(
        game, state, reach, acting, opponents, opponent_count, 0u, own_combo,
        selected, 1.0, out);
}

/* Per-combo compatible mass for `acting`, prefilled into `out`.  The aggregate
 * callback turns the pair enumeration into one pass over the range, which is
 * what lets a full PLO4 river range finish; games without it keep the exact
 * pairwise fallback. */
static int br_compatible_mass(const pe_vector_game_t *game, const void *state,
                              const pe_reach_vec_t *reach, uint8_t acting,
                              pe_vec_t *out)
{
    pe_combo_id_t combo;

    if (game->combo_mass)
        return game->combo_mass(state, reach, acting, out, game->user);
    for (combo = 0u; combo < game->combo_count; ++combo)
        if (br_aggregate_opponent_reach(game, state, reach, acting, combo,
                                        &out->v[combo]) != 0)
            return -1;
    return 0;
}

/* An overweight outcome is harmless only when no compatible pair can reach
   it. Check counterfactual mass as well as the public availability mask. */
static int br_public_excess(const pe_vector_game_t *game, const void *state,
                            const pe_reach_vec_t *reach)
{
    pe_vec_t mass = {0};
    int result = 1;
    if (pe_vec_alloc(&mass, game->combo_count) != PE_SOLVER_OK) return -1;
    for (uint8_t p = 0; p < 2; ++p)
    {
        if (br_compatible_mass(game, state, reach, p, &mass)) { result = -1; break; }
        for (pe_combo_id_t c = 0; c < game->combo_count; ++c)
        {
            int available = game->combo_available(state, p, c, game->user);
            if (available < 0 || !pe_finite_double(mass.v[c]) ||
                (available && mass.v[c] > 0.0)) { result = -1; break; }
        }
        if (result < 0) break;
    }
    pe_vec_free(&mass);
    return result;
}

static int br_validate(const pe_vector_game_t *game, uint8_t br_player,
                       const pe_best_response_vector_config_t *config)
{
    return game && br_public_valid(game) && game->root && game->player_count > 0 &&
           game->player_count <= PE_TRAVERSAL_MAX_PLAYERS &&
           br_player < game->player_count && game->combo_count > 0 &&
           game->combo_count <= PE_COMBO_COUNT_MAX &&
           game->is_terminal && game->acting_player && game->action_count &&
           game->infoset_key && game->apply_action && game->terminal_values &&
           config && config->max_iterations > 0 && config->tie_tolerance >= 0.0 &&
           pe_finite_double(config->tie_tolerance);
}

static int br_strategy(const pe_br_ctx_t *ctx, const void *state,
                       uint64_t key, uint16_t action, pe_vec_t *out)
{
    const pe_vector_game_t *game = ctx->game;
    uint16_t action_count = game->action_count(state, game->user);

    if (action_count == 0 || action_count > PE_BR_MAX_ACTIONS)
        return -1;
    if (game->strategy)
        return game->strategy(state, key, action, out, game->user);
    pe_vec_fill(out, 1.0 / (double)action_count);
    return 0;
}

/* Bind the fixed policy to the infoset. Repeated occurrences must agree
 * about both the fixed mask and its probabilities. */
static int br_bind_fixed(pe_br_ctx_t *ctx, pe_br_info_t *entry,
                         const void *state, uint8_t player)
{
    pe_vec_t strategy = {0};
    int any_fixed = 0;
    int result = -1;
    if (!ctx->fixed) return 0;
    for (pe_combo_id_t c = 0; c < ctx->combo_count; ++c)
    {
        int fixed = ctx->fixed(entry->key, player, c, ctx->fixed_user);
        if (fixed < 0 || fixed > 1 ||
            (entry->fixed[c] != -1 && entry->fixed[c] != fixed))
            return -1;
        entry->fixed[c] = (int8_t)fixed;
        any_fixed |= fixed;
    }
    if (!any_fixed) { entry->fixed_bound = 1; return 0; }
    /* Without combo callbacks the native response chooses one shared action.
       A per-combo fixed policy cannot be represented by that action. */
    if (!ctx->game->combo_compatible && !ctx->game->combo_available)
        return -1;
    if (pe_vec_alloc(&strategy, ctx->combo_count) != PE_SOLVER_OK) return -1;
    double *sums = (double *)calloc(ctx->combo_count, sizeof(double));
    if (!sums) { pe_vec_free(&strategy); return -1; }
    for (uint16_t a = 0; a < entry->action_count; ++a)
    {
        /* A callback that fails to fill a fixed combo must not reuse the
           preceding action's probabilities. */
        pe_vec_fill(&strategy, NAN);
        if (br_strategy(ctx, state, entry->key, a, &strategy)) goto done;
        for (pe_combo_id_t c = 0; c < ctx->combo_count; ++c)
        {
            if (!entry->fixed[c]) continue;
            double p = strategy.v[c];
            size_t slot = (size_t)a * ctx->combo_count + c;
            /* A repeated key must describe the same fixed distribution. */
            if (!pe_finite_double(p) || p < 0.0 || p > 1.0 ||
                (entry->fixed_bound && fabs(entry->fixed_policy[slot] - p) > 1e-9))
                goto done;
            entry->fixed_policy[slot] = p;
            sums[c] += p;
        }
    }
    for (pe_combo_id_t c = 0; c < ctx->combo_count; ++c)
        if (entry->fixed[c] && fabs(sums[c] - 1.0) > 1e-9) goto done;
    entry->fixed_bound = 1;
    result = 0;
done:
    free(sums);
    pe_vec_free(&strategy);
    return result;
}

static double br_chance_weight(const pe_vector_game_t *game,
                               const void *state, uint16_t outcome);
static int br_chance_node(const pe_vector_game_t *game, const void *state,
                          uint16_t *outcomes, double *total_weight);

typedef struct
{
    const pe_vector_game_t *game;
    pe_combo_count_t combo_count;
    size_t visited_nodes;
} pe_policy_ctx_t;

static int policy_copy_reach(const pe_reach_vec_t *source,
                             pe_reach_vec_t *destination,
                             uint8_t player_count, pe_combo_count_t combo_count)
{
    uint8_t player;

    memset(destination, 0, PE_TRAVERSAL_MAX_PLAYERS * sizeof(*destination));
    for (player = 0; player < player_count; ++player)
    {
        if (pe_vec_alloc(&destination[player], combo_count) != PE_SOLVER_OK)
        {
            br_free_reach(destination, player);
            return -1;
        }
        pe_vec_copy(&destination[player], &source[player]);
    }
    return 0;
}

static int policy_value(pe_policy_ctx_t *ctx, const void *state,
                        const pe_reach_vec_t *reach,
                        double *out_values)
{
    const pe_vector_game_t *game = ctx->game;
    uint16_t action_count;
    uint16_t outcome;
    uint16_t outcomes;
    double total_weight;
    int chance;
    int player;
    uint64_t key;
    uint8_t p;

    if (!state || !out_values)
        return -1;
    ctx->visited_nodes++;
    for (p = 0u; p < game->player_count; ++p)
        out_values[p] = 0.0;

    if (game->is_terminal(state, game->user))
    {
        pe_value_vec_t terminal[PE_TRAVERSAL_MAX_PLAYERS] = {{0}};
        for (p = 0u; p < game->player_count; ++p)
        {
            if (pe_vec_alloc(&terminal[p], ctx->combo_count) !=
                PE_SOLVER_OK)
            {
                while (p > 0u)
                    pe_vec_free(&terminal[--p]);
                return -1;
            }
        }
        if (!game->terminal_values || game->terminal_values(
                state, reach, terminal, game->player_count, game->user) != 0)
        {
            for (p = 0u; p < game->player_count; ++p)
                pe_vec_free(&terminal[p]);
            return -1;
        }
        for (p = 0u; p < game->player_count; ++p)
        {
            pe_combo_id_t combo;
            if (game->combo_mass || game->combo_compatible || game->combo_available)
            {
                pe_vec_t mass = {0};
                if (pe_vec_alloc(&mass, ctx->combo_count) != PE_SOLVER_OK ||
                    br_compatible_mass(game, state, reach, p, &mass) != 0)
                {
                    uint8_t opponent;
                    for (opponent = 0u; opponent < game->player_count;
                         ++opponent)
                        pe_vec_free(&terminal[opponent]);
                    pe_vec_free(&mass);
                    return -1;
                }
                for (combo = 0u; combo < ctx->combo_count; ++combo)
                    out_values[p] += terminal[p].v[combo] * reach[p].v[combo] *
                                     mass.v[combo];
                pe_vec_free(&mass);
            }
            else
                for (combo = 0u; combo < ctx->combo_count; ++combo)
                {
                    double weight = reach[p].v[combo];
                    uint8_t opponent;
                    for (opponent = 0u; opponent < game->player_count;
                         ++opponent)
                        if (opponent != p)
                            weight *= reach[opponent].v[combo];
                    out_values[p] += terminal[p].v[combo] * weight;
                }
            out_values[p] /= (double)ctx->combo_count;
            pe_vec_free(&terminal[p]);
        }
        return 0;
    }

    chance = br_chance_node(game, state, &outcomes, &total_weight);
    if (chance < 0)
        return -1;
    if (chance > 0)
    {
        for (outcome = 0u; outcome < outcomes; ++outcome)
        {
            const void *child;
            if (!(br_chance_weight(game, state, outcome) > 0.0)) continue;
            child = game->apply_chance(state, (int)outcome, game->user);
            double child_values[PE_TRAVERSAL_MAX_PLAYERS];
            double weight = br_chance_weight(game, state, outcome) /
                            total_weight;
            pe_reach_vec_t masked[PE_TRAVERSAL_MAX_PLAYERS] = {{0}};
            const pe_reach_vec_t *child_reach = reach;
            if (game->combo_available && child)
            {
                if (br_copy_reach(reach, masked, game->player_count, ctx->combo_count) ||
                    br_public_mask(game, child, masked))
                {
                    br_free_reach(masked, game->player_count);
                    br_release_child(game, child);
                    return -1;
                }
                child_reach = masked;
                if (weight > 1.0)
                {
                    int excess = br_public_excess(game, child, child_reach);
                    br_free_reach(masked, game->player_count);
                    br_release_child(game, child);
                    if (excess < 0) return -1;
                    continue;
                }
            }
            if (!child || policy_value(ctx, child, child_reach, child_values) != 0)
            {
                br_free_reach(masked, game->player_count);
                br_release_child(game, child);
                return -1;
            }
            for (p = 0u; p < game->player_count; ++p)
                out_values[p] += weight * child_values[p];
            br_free_reach(masked, game->player_count);
            br_release_child(game, child);
        }
        return 0;
    }

    player = game->acting_player(state, game->user);
    action_count = game->action_count(state, game->user);
    if (player < 0 || player >= (int)game->player_count ||
        action_count == 0 || action_count > PE_BR_MAX_ACTIONS)
        return -1;
    key = game->infoset_key ? game->infoset_key(state, game->user) : 0u;
    for (outcome = 0u; outcome < action_count; ++outcome)
    {
        pe_reach_vec_t child_reach[PE_TRAVERSAL_MAX_PLAYERS];
        pe_vec_t strategy = {0};
        double child_values[PE_TRAVERSAL_MAX_PLAYERS];
        const void *child;
        int rc;

        if (policy_copy_reach(reach, child_reach, game->player_count,
                              ctx->combo_count) != 0)
            return -1;
        if (pe_vec_alloc(&strategy, ctx->combo_count) != PE_SOLVER_OK)
        {
            br_free_reach(child_reach, game->player_count);
            return -1;
        }
        if (game->strategy)
            rc = game->strategy(state, key, outcome, &strategy, game->user);
        else
        {
            pe_vec_fill(&strategy, 1.0 / (double)action_count);
            rc = 0;
        }
        if (rc == 0)
            pe_vec_mul(&child_reach[player], &strategy);
        child = game->apply_action(state, outcome, game->user);
        if (rc == 0 && (!child || policy_value(ctx, child, child_reach,
                                                child_values) != 0))
            rc = -1;
        if (rc == 0)
            for (p = 0u; p < game->player_count; ++p)
                out_values[p] += child_values[p];
        pe_vec_free(&strategy);
        br_free_reach(child_reach, game->player_count);
        br_release_child(game, child);
        if (rc != 0)
            return -1;
    }
    return 0;
}

static double br_chance_weight(const pe_vector_game_t *game,
                               const void *state, uint16_t outcome)
{
    double weight = game->chance_outcome_weight
        ? game->chance_outcome_weight(state, outcome, game->user)
        : 1.0;
    return weight > 0.0 && pe_finite_double(weight) ? weight : 0.0;
}

static int br_chance_node(const pe_vector_game_t *game, const void *state,
                          uint16_t *outcomes, double *total_weight)
{
    uint16_t outcome;

    if (!game->is_chance || !game->is_chance(state, game->user))
        return 0;
    if (!game->chance_outcome_count || !game->apply_chance)
        return -1;
    *outcomes = game->chance_outcome_count(state, game->user);
    if (*outcomes == 0)
        return -1;
    if (game->chance_weight_denominator)
    {
        *total_weight = game->chance_weight_denominator(state, game->user);
        if (!pe_finite_double(*total_weight) || *total_weight <= 0.0)
            return -1;
        for (outcome = 0; outcome < *outcomes; ++outcome)
        {
            double w = game->chance_outcome_weight(state, outcome, game->user);
            if (!pe_finite_double(w) || w < 0.0)
                return -1;
        }
        return 1;
    }
    *total_weight = 0.0;
    for (outcome = 0; outcome < *outcomes; ++outcome)
        *total_weight += br_chance_weight(game, state, outcome);
    return *total_weight > 0.0 && pe_finite_double(*total_weight) ? 1 : -1;
}

/* Return utility weighted by every non-BR player's reach. */
static int br_value(pe_br_ctx_t *ctx, const void *state,
                    const pe_reach_vec_t *reach, pe_value_vec_t *out)
{
    const pe_vector_game_t *game = ctx->game;
    uint16_t action_count;
    int player;
    uint64_t key;
    size_t combo;

    ctx->visited_nodes++;
    if (game->is_terminal(state, game->user))
    {
        pe_value_vec_t terminal[PE_TRAVERSAL_MAX_PLAYERS] = {{0}};
        if (pe_vec_alloc(out, ctx->combo_count) != PE_SOLVER_OK)
            return -1;
        for (player = 0; player < game->player_count; ++player)
            if (pe_vec_alloc(&terminal[player], ctx->combo_count) !=
                PE_SOLVER_OK)
            {
                while (player > 0)
                    pe_vec_free(&terminal[--player]);
                pe_vec_free(out);
                return -1;
            }
        if (game->terminal_values(state, reach, terminal,
                                  game->player_count, game->user) != 0)
        {
            for (player = 0; player < game->player_count; ++player)
                pe_vec_free(&terminal[player]);
            pe_vec_free(out);
            return -1;
        }
        if (game->combo_mass || game->combo_compatible || game->combo_available)
        {
            pe_vec_t mass = {0};
            if (pe_vec_alloc(&mass, ctx->combo_count) != PE_SOLVER_OK ||
                br_compatible_mass(game, state, reach, ctx->br_player, &mass) !=
                    0)
            {
                for (player = 0; player < game->player_count; ++player)
                    pe_vec_free(&terminal[player]);
                pe_vec_free(&mass);
                pe_vec_free(out);
                return -1;
            }
            for (combo = 0; combo < ctx->combo_count; ++combo)
                /* The BR player's own reach never shrinks along the
                 * counterfactual tree, so it is exactly its prior mass:
                 * weighting the value by it puts the best-response value on
                 * the same range prior as the policy value. */
                out->v[combo] = terminal[ctx->br_player].v[combo] *
                                mass.v[combo] * reach[ctx->br_player].v[combo];
            pe_vec_free(&mass);
        }
        else
            for (combo = 0; combo < ctx->combo_count; ++combo)
            {
                double weight = 1.0;
                for (player = 0; player < game->player_count; ++player)
                    if (player != (int)ctx->br_player)
                        weight *= reach[player].v[combo];
                out->v[combo] = terminal[ctx->br_player].v[combo] * weight *
                                reach[ctx->br_player].v[combo];
            }
        for (player = 0; player < game->player_count; ++player)
            pe_vec_free(&terminal[player]);
        return 0;
    }

    {
        uint16_t outcomes;
        double total_weight;
        int chance = br_chance_node(game, state, &outcomes, &total_weight);
        if (chance < 0)
            return -1;
        if (chance > 0)
        {
            if (pe_vec_alloc(out, ctx->combo_count) != PE_SOLVER_OK)
                return -1;
            pe_vec_fill(out, 0.0);
            for (action_count = 0; action_count < outcomes; ++action_count)
            {
                const void *child;
                if (!(br_chance_weight(game, state, action_count) > 0.0)) continue;
                child = game->apply_chance(state, (int)action_count, game->user);
                pe_value_vec_t child_value = {0};
                pe_reach_vec_t masked[PE_TRAVERSAL_MAX_PLAYERS] = {{0}};
                const pe_reach_vec_t *child_reach = reach;
                if (game->combo_available && child)
                {
                    if (br_copy_reach(reach, masked, game->player_count, ctx->combo_count) ||
                        br_public_mask(game, child, masked))
                    {
                        br_free_reach(masked, game->player_count);
                        br_release_child(game, child);
                        pe_vec_free(out);
                        return -1;
                    }
                    child_reach = masked;
                    if (br_chance_weight(game, state, action_count) / total_weight > 1.0)
                    {
                        int excess = br_public_excess(game, child, child_reach);
                        br_free_reach(masked, game->player_count);
                        br_release_child(game, child);
                        if (excess < 0) { pe_vec_free(out); return -1; }
                        continue;
                    }
                }
                if (!child || br_value(ctx, child, child_reach, &child_value) != 0)
                {
                    br_free_reach(masked, game->player_count);
                    br_release_child(game, child);
                    pe_vec_free(out);
                    pe_vec_free(&child_value);
                    return -1;
                }
                pe_vec_axpy(out, br_chance_weight(game, state, action_count) /
                                  total_weight, &child_value);
                br_free_reach(masked, game->player_count);
                pe_vec_free(&child_value);
                br_release_child(game, child);
            }
            return 0;
        }
    }

    player = game->acting_player(state, game->user);
    action_count = game->action_count(state, game->user);
    if (player < 0 || player >= (int)game->player_count ||
        action_count == 0 || action_count > PE_BR_MAX_ACTIONS)
        return -1;
    key = game->infoset_key(state, game->user);
    if (pe_vec_alloc(out, ctx->combo_count) != PE_SOLVER_OK)
        return -1;
    pe_vec_fill(out, 0.0);

    {
        pe_br_info_t *entry = player == (int)ctx->br_player
            ? br_find_info(ctx, key, action_count, 1) : NULL;
        uint16_t action;
        if (player == (int)ctx->br_player &&
            (!entry || br_bind_fixed(ctx, entry, state, (uint8_t)player)))
        {
            pe_vec_free(out);
            return -1;
        }
        for (action = 0; action < action_count; ++action)
        {
            pe_reach_vec_t child_reach[PE_TRAVERSAL_MAX_PLAYERS];
            pe_vec_t child_value = {0};
            int rc;
            if (br_copy_reach(reach, child_reach, game->player_count,
                              ctx->combo_count) != 0)
            {
                pe_vec_free(out);
                return -1;
            }
            if (player != (int)ctx->br_player)
            {
                pe_vec_t strategy = {0};
                if (pe_vec_alloc(&strategy, ctx->combo_count) !=
                    PE_SOLVER_OK || br_strategy(ctx, state, key, action,
                                                &strategy) != 0)
                {
                    pe_vec_free(&strategy);
                    br_free_reach(child_reach, game->player_count);
                    pe_vec_free(out);
                    return -1;
                }
                pe_vec_mul(&child_reach[player], &strategy);
                pe_vec_free(&strategy);
            }
            {
                const void *child = game->apply_action(state, action,
                                                       game->user);
                if (!child)
                    rc = -1;
                else
                {
                    rc = br_value(ctx, child, child_reach, &child_value);
                    if (rc == 0 && player == (int)ctx->br_player)
                    {
                        /* The recursive call may grow the infoset table and
                         * invalidate the entry pointer. */
                        entry = br_find_info(ctx, key, action_count, 0);
                        if (!entry)
                            rc = -1;
                    }
                    br_release_child(game, child);
                }
            }
            br_free_reach(child_reach, game->player_count);
            if (rc != 0)
            {
                pe_vec_free(out);
                return -1;
            }
            if (player == (int)ctx->br_player)
            {
                pe_combo_id_t combo;
                for (combo = 0u; combo < ctx->combo_count; ++combo)
                    if (ctx->fixed && entry->fixed[combo])
                        out->v[combo] += entry->fixed_policy[
                            (size_t)action * ctx->combo_count + combo] * child_value.v[combo];
                    else if (entry->selected[combo] == action)
                        out->v[combo] += child_value.v[combo];
            }
            else
                pe_vec_axpy(out, 1.0, &child_value);
            pe_vec_free(&child_value);
        }
    }
    return 0;
}

static int br_collect(pe_br_ctx_t *ctx, const void *state,
                      const pe_reach_vec_t *reach, double chance_reach)
{
    const pe_vector_game_t *game = ctx->game;
    uint16_t action_count;
    int player;
    uint64_t key;
    uint16_t action;

    ctx->visited_nodes++;
    if (game->is_terminal(state, game->user))
        return 0;

    {
        uint16_t outcomes;
        double total_weight;
        int chance = br_chance_node(game, state, &outcomes, &total_weight);
        uint16_t outcome;
        (void)total_weight;
        if (chance < 0)
            return -1;
        if (chance > 0)
        {
            for (outcome = 0; outcome < outcomes; ++outcome)
            {
                const void *child;
                if (!(br_chance_weight(game, state, outcome) > 0.0)) continue;
                child = game->apply_chance(state, (int)outcome, game->user);
                double weight = br_chance_weight(game, state, outcome) /
                                total_weight;
                pe_reach_vec_t masked[PE_TRAVERSAL_MAX_PLAYERS] = {{0}};
                const pe_reach_vec_t *child_reach = reach;
                if (game->combo_available && child)
                {
                    if (br_copy_reach(reach, masked, game->player_count, ctx->combo_count) ||
                        br_public_mask(game, child, masked))
                    {
                        br_free_reach(masked, game->player_count);
                        br_release_child(game, child);
                        return -1;
                    }
                    child_reach = masked;
                    if (weight > 1.0)
                    {
                        int excess = br_public_excess(game, child, child_reach);
                        br_free_reach(masked, game->player_count);
                        br_release_child(game, child);
                        if (excess < 0) return -1;
                        continue;
                    }
                }
                if (!child || br_collect(ctx, child, child_reach,
                                         chance_reach * weight) != 0)
                {
                    br_free_reach(masked, game->player_count);
                    br_release_child(game, child);
                    return -1;
                }
                br_free_reach(masked, game->player_count);
                br_release_child(game, child);
            }
            return 0;
        }
    }

    player = game->acting_player(state, game->user);
    action_count = game->action_count(state, game->user);
    if (player < 0 || player >= (int)game->player_count ||
        action_count == 0 || action_count > PE_BR_MAX_ACTIONS)
        return -1;
    key = game->infoset_key(state, game->user);
    if (player == (int)ctx->br_player && ctx->fixed)
    {
        pe_br_info_t *entry = br_find_info(ctx, key, action_count, 1);
        if (!entry || br_bind_fixed(ctx, entry, state, (uint8_t)player)) return -1;
    }

    for (action = 0; action < action_count; ++action)
    {
        pe_reach_vec_t child_reach[PE_TRAVERSAL_MAX_PLAYERS];
        const void *child = game->apply_action(state, action, game->user);
        if (!child || br_copy_reach(reach, child_reach, game->player_count,
                                    ctx->combo_count) != 0)
        {
            br_release_child(game, child);
            return -1;
        }
        if (player == (int)ctx->br_player)
        {
            pe_br_info_t *entry = br_find_info(ctx, key, action_count, 1);
            pe_vec_t action_value = {0};
            if (!entry || br_value(ctx, child, child_reach, &action_value) != 0)
            {
                br_free_reach(child_reach, game->player_count);
                pe_vec_free(&action_value);
                br_release_child(game, child);
                return -1;
            }
            /* br_value may discover a descendant infoset and grow the hash
             * table, so reacquire the entry before writing the aggregate. */
            entry = br_find_info(ctx, key, action_count, 0);
            if (!entry)
            {
                br_free_reach(child_reach, game->player_count);
                pe_vec_free(&action_value);
                br_release_child(game, child);
                return -1;
            }
            {
                pe_combo_id_t combo;
                for (combo = 0u; combo < ctx->combo_count; ++combo)
                {
                    if (game->response_group)
                        entry->response_groups[combo] = game->response_group(
                            state, key, (uint8_t)player, combo,
                            game->response_group_user);
                    entry->action_values[(size_t)action * ctx->combo_count +
                                         combo] +=
                        chance_reach * action_value.v[combo];
                }
            }
            pe_vec_free(&action_value);
        }
        if (player != (int)ctx->br_player)
        {
            pe_vec_t strategy = {0};
            if (pe_vec_alloc(&strategy, ctx->combo_count) != PE_SOLVER_OK ||
                br_strategy(ctx, state, key, action, &strategy) != 0)
            {
                pe_vec_free(&strategy);
                br_free_reach(child_reach, game->player_count);
                br_release_child(game, child);
                return -1;
            }
            pe_vec_mul(&child_reach[player], &strategy);
            pe_vec_free(&strategy);
        }
        if (br_collect(ctx, child, child_reach, chance_reach) != 0)
        {
            br_free_reach(child_reach, game->player_count);
            br_release_child(game, child);
            return -1;
        }
        br_free_reach(child_reach, game->player_count);
        br_release_child(game, child);
    }
    return 0;
}

static int br_group_item_compare(const void *left, const void *right)
{
    const pe_br_group_item_t *a = (const pe_br_group_item_t *)left;
    const pe_br_group_item_t *b = (const pe_br_group_item_t *)right;

    if (a->group_key < b->group_key)
        return -1;
    if (a->group_key > b->group_key)
        return 1;
    return a->combo < b->combo ? -1 : a->combo > b->combo;
}

static int br_select_grouped(pe_br_info_t *entry, pe_combo_count_t combo_count,
                             double tie_tolerance, int *changed)
{
    pe_br_group_item_t *ordered;
    pe_combo_id_t combo;
    size_t begin;

    ordered = (pe_br_group_item_t *)malloc(
        (size_t)combo_count * sizeof(*ordered));
    if (!ordered)
        return -1;
    for (combo = 0u; combo < combo_count; ++combo)
    {
        ordered[combo].group_key = entry->response_groups[combo];
        ordered[combo].combo = combo;
    }
    qsort(ordered, combo_count, sizeof(*ordered), br_group_item_compare);
    for (begin = 0u; begin < combo_count;)
    {
        size_t end = begin + 1u;
        uint16_t best = 0u;
        uint16_t action;
        double best_value = 0.0;
        while (end < combo_count &&
               ordered[end].group_key == ordered[begin].group_key)
            ++end;
        for (size_t index = begin; index < end; ++index)
            best_value += entry->action_values[ordered[index].combo];
        for (action = 1u; action < entry->action_count; ++action)
        {
            double candidate = 0.0;
            for (size_t index = begin; index < end; ++index)
                candidate += entry->action_values[
                    (size_t)action * combo_count + ordered[index].combo];
            if (candidate > best_value + tie_tolerance)
            {
                best = action;
                best_value = candidate;
            }
        }
        for (size_t index = begin; index < end; ++index)
        {
            combo = ordered[index].combo;
            if (best != entry->selected[combo])
            {
                entry->selected[combo] = best;
                *changed = 1;
            }
        }
        begin = end;
    }
    free(ordered);
    return 0;
}

pe_best_response_vector_config_t pe_best_response_vector_config_default(void)
{
    pe_best_response_vector_config_t config = {32u, 0.0};
    return config;
}

static pe_solver_status_t br_run(
    const pe_vector_game_t *game, uint8_t br_player,
    const pe_best_response_vector_config_t *config,
    pe_br_fixed_combo_fn fixed, void *user,
    pe_best_response_vector_result_t *out_result)
{
    pe_br_ctx_t ctx;
    pe_reach_vec_t root_reach[PE_TRAVERSAL_MAX_PLAYERS] = {{0}};
    pe_vec_t root_value = {0};
    uint32_t iteration;
    pe_solver_status_t seed_status;

    if (!out_result)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (!game || !config)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (!br_validate(game, br_player, config) ||
        (fixed && (!game->strategy || game->response_group)))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    memset(out_result, 0, sizeof(*out_result));
    memset(&ctx, 0, sizeof(ctx));
    ctx.game = game;
    ctx.br_player = br_player;
    ctx.combo_count = game->combo_count;
    ctx.fixed = fixed;
    ctx.fixed_user = user;
    seed_status = br_seed_root_reach(game, root_reach);
    if (seed_status != PE_SOLVER_OK)
        return seed_status;

    for (iteration = 0; iteration < config->max_iterations; ++iteration)
    {
        size_t i;
        int changed = 0;
        for (i = 0; i < ctx.table_capacity; ++i)
            if (ctx.table[i].used)
                memset(ctx.table[i].action_values, 0,
                       (size_t)ctx.table[i].action_count * ctx.combo_count *
                           sizeof(*ctx.table[i].action_values));
        if (br_collect(&ctx, game->root, root_reach, 1.0) != 0 ||
            ctx.failed)
        {
            br_free_reach(root_reach, game->player_count);
            br_table_free(&ctx);
            return PE_SOLVER_ERR_INVALID_STATE;
        }
        for (i = 0; i < ctx.table_capacity; ++i)
        {
            pe_br_info_t *entry = &ctx.table[i];
            if (!entry->used)
                continue;
            if (game->response_group)
            {
                if (br_select_grouped(entry, ctx.combo_count,
                                      config->tie_tolerance, &changed) != 0)
                {
                    br_free_reach(root_reach, game->player_count);
                    br_table_free(&ctx);
                    return PE_SOLVER_ERR_OUT_OF_MEMORY;
                }
            }
            else if (!game->combo_compatible && !game->combo_available)
            {
                uint16_t best = 0u;
                uint16_t action;
                double best_value = 0.0;
                for (pe_combo_id_t combo = 0u; combo < ctx.combo_count;
                     ++combo)
                    best_value += entry->action_values[combo];
                for (action = 1u; action < entry->action_count; ++action)
                {
                    pe_combo_id_t combo;
                    double candidate = 0.0;
                    for (combo = 0u; combo < ctx.combo_count; ++combo)
                        candidate += entry->action_values[
                            (size_t)action * ctx.combo_count + combo];
                    if (candidate > best_value + config->tie_tolerance)
                    {
                        best = action;
                        best_value = candidate;
                    }
                }
                for (pe_combo_id_t combo = 0u; combo < ctx.combo_count;
                     ++combo)
                {
                    if (best != entry->selected[combo])
                    {
                        entry->selected[combo] = best;
                        changed = 1;
                    }
                }
            }
            else
            {
                pe_combo_id_t combo;
                for (combo = 0u; combo < ctx.combo_count; ++combo)
                {
                    if (fixed && entry->fixed[combo]) continue;
                    uint16_t best = 0u;
                    uint16_t action;
                    double best_value = entry->action_values[combo];
                    for (action = 1u; action < entry->action_count; ++action)
                    {
                        double candidate = entry->action_values[
                            (size_t)action * ctx.combo_count + combo];
                        if (candidate > best_value + config->tie_tolerance)
                        {
                            best = action;
                            best_value = candidate;
                        }
                    }
                    if (best != entry->selected[combo])
                    {
                        entry->selected[combo] = best;
                        changed = 1;
                    }
                }
            }
        }
        out_result->iterations = iteration + 1u;
        if (!changed && iteration > 0u)
        {
            out_result->converged = 1;
            break;
        }
    }
    if (br_value(&ctx, game->root, root_reach, &root_value) != 0)
    {
        br_free_reach(root_reach, game->player_count);
        br_table_free(&ctx);
        return PE_SOLVER_ERR_INVALID_STATE;
    }
    out_result->value = pe_vec_sum(&root_value) /
                        (double)game->combo_count;
    out_result->infosets = (uint32_t)ctx.count;
    out_result->visited_nodes = ctx.visited_nodes;
    pe_vec_free(&root_value);
    br_free_reach(root_reach, game->player_count);
    br_table_free(&ctx);
    return PE_SOLVER_OK;
}

pe_solver_status_t pe_best_response_vector(
    const pe_vector_game_t *game, uint8_t br_player,
    const pe_best_response_vector_config_t *config,
    pe_best_response_vector_result_t *out_result)
{
    return br_run(game, br_player, config, NULL, NULL, out_result);
}

pe_solver_status_t pe_best_response_vector_fixed(
    const pe_vector_game_t *game, uint8_t br_player,
    const pe_best_response_vector_config_t *config,
    pe_br_fixed_combo_fn fixed, void *user,
    pe_best_response_vector_result_t *out_result)
{
    if (!fixed) return PE_SOLVER_ERR_NULL_ARGUMENT;
    return br_run(game, br_player, config, fixed, user, out_result);
}

pe_solver_status_t pe_exploitability_vector(
    const pe_vector_game_t *game,
    const pe_best_response_vector_config_t *config,
    pe_exploitability_vector_result_t *out_result)
{
    pe_policy_ctx_t policy;
    pe_exploitability_vector_result_t result = {0};
    pe_reach_vec_t root_reach[PE_TRAVERSAL_MAX_PLAYERS] = {{0}};
    double policy_values[PE_SOLVER_MAX_PLAYERS] = {0.0};
    uint8_t player;
    int all_converged = 1;

    if (!out_result || !game || !config)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (!br_public_valid(game) || game->player_count == 0u ||
        game->player_count > PE_SOLVER_MAX_PLAYERS)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    memset(&policy, 0, sizeof(policy));
    policy.game = game;
    policy.combo_count = game->combo_count;
    if (!game->root || game->combo_count == 0u || !game->is_terminal ||
        !game->acting_player || !game->action_count || !game->infoset_key ||
        !game->apply_action || !game->terminal_values ||
        config->max_iterations == 0u || config->tie_tolerance < 0.0 ||
        !pe_finite_double(config->tie_tolerance))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    {
        pe_solver_status_t seed_status = br_seed_root_reach(game, root_reach);
        if (seed_status != PE_SOLVER_OK)
            return seed_status;
    }
    if (policy_value(&policy, game->root, root_reach, policy_values) != 0)
    {
        br_free_reach(root_reach, game->player_count);
        return PE_SOLVER_ERR_INVALID_STATE;
    }
    br_free_reach(root_reach, game->player_count);
    for (player = 0u; player < game->player_count; ++player)
    {
        pe_best_response_vector_result_t br = {0};
        double gap;
        pe_solver_status_t status = pe_best_response_vector(
            game, player, config, &br);
        if (status != PE_SOLVER_OK)
            return status;
        result.policy_value[player] = policy_values[player];
        result.br_value[player] = br.value;
        result.br_iterations[player] = br.iterations;
        if (!br.converged)
            all_converged = 0;
        gap = br.value - policy_values[player];
        /* A finite best-response iteration can lose only round-off against
           the policy it is replacing. Keep the public metric non-negative. */
        result.br_gap[player] = gap > 0.0 ? gap : 0.0;
        result.exploitability_raw += result.br_gap[player];
    }
    result.converged = all_converged;
    *out_result = result;
    return PE_SOLVER_OK;
}

pe_solver_status_t pe_best_response_metrics_from_raw(
    double raw_value, double big_blind, pe_metrics_t *out_metrics)
{
    if (!out_metrics)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (!pe_finite_double(raw_value) || raw_value < 0.0 ||
        !pe_finite_double(big_blind) || big_blind <= 0.0)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    memset(out_metrics, 0, sizeof(*out_metrics));
    out_metrics->exploitability_raw = raw_value;
    out_metrics->exploitability_mbb_per_game = raw_value / big_blind * 1000.0;
    out_metrics->big_blind = big_blind;
    /* Issue #234: the same aggregate under its public name, in chips/game. */
    out_metrics->nash_conv = raw_value;
    out_metrics->nash_conv_unit = PE_METRIC_UNIT_CHIPS_PER_GAME;
    out_metrics->nash_conv_bb_per_game = raw_value / big_blind;
    out_metrics->nash_conv_mbb_per_game = raw_value / big_blind * 1000.0;
    /* A single scalar measurement has no per-player decomposition: max and
       mean stay 0 rather than pretending a decomposition exists. */
    return PE_SOLVER_OK;
}

const char *pe_metric_unit_name(pe_metric_unit_t unit)
{
    switch (unit)
    {
    case PE_METRIC_UNIT_CHIPS_PER_GAME: return "chips/game";
    case PE_METRIC_UNIT_BB_PER_GAME:    return "bb/game";
    case PE_METRIC_UNIT_MBB_PER_GAME:   return "mbb/game";
    default:                            return "chips/game";
    }
}

pe_solver_status_t pe_best_response_guarantee_for_game(
    uint8_t num_players, int is_zero_sum, pe_guarantee_t *out_guarantee)
{
    if (!out_guarantee)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (num_players == 0 || num_players > PE_SOLVER_MAX_PLAYERS ||
        (is_zero_sum != 0 && is_zero_sum != 1))
        return PE_SOLVER_ERR_INVALID_CONFIG;

    if (!is_zero_sum)
        *out_guarantee = PE_GUARANTEE_EMPIRICAL;
    else if (num_players == 2)
        *out_guarantee = PE_GUARANTEE_NASH;
    else
        *out_guarantee = PE_GUARANTEE_NO_REGRET_ONLY;
    return PE_SOLVER_OK;
}

pe_solver_status_t pe_best_response_metrics_from_multiway(
    uint8_t num_players, int is_zero_sum, const double *br_gaps,
    double cce_gap, double utility_imbalance, double big_blind,
    pe_metrics_t *out_metrics)
{
    pe_guarantee_t guarantee;
    double total = 0.0;
    double maximum = 0.0;
    uint8_t player;

    if (!out_metrics || !br_gaps)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (pe_best_response_guarantee_for_game(num_players, is_zero_sum,
                                            &guarantee) != PE_SOLVER_OK ||
        !pe_finite_double(cce_gap) || cce_gap < 0.0 ||
        !pe_finite_double(utility_imbalance) || utility_imbalance < 0.0 ||
        !pe_finite_double(big_blind) || big_blind <= 0.0)
        return PE_SOLVER_ERR_INVALID_CONFIG;

    for (player = 0; player < num_players; ++player)
    {
        if (!pe_finite_double(br_gaps[player]) || br_gaps[player] < 0.0)
            return PE_SOLVER_ERR_INVALID_CONFIG;
        total += br_gaps[player];
        if (br_gaps[player] > maximum)
            maximum = br_gaps[player];
    if (!pe_finite_double(total))
            return PE_SOLVER_ERR_INVALID_CONFIG;
    }

    memset(out_metrics, 0, sizeof(*out_metrics));
    out_metrics->exploitability_raw = total;
    out_metrics->exploitability_mbb_per_game = total / big_blind * 1000.0;
    out_metrics->big_blind = big_blind;
    out_metrics->guarantee = guarantee;
    out_metrics->num_players = num_players;
    for (player = 0; player < num_players; ++player)
        out_metrics->br_gap[player] = br_gaps[player];
    out_metrics->cce_gap = cce_gap;
    out_metrics->utility_imbalance = utility_imbalance;
    /* Issue #234: named aggregates. nash_conv is the multiway NashConv (the
       sum of unilateral BR gains); max/mean keep a single exploitable
       player from hiding inside the sum. */
    out_metrics->nash_conv = total;
    out_metrics->nash_conv_unit = PE_METRIC_UNIT_CHIPS_PER_GAME;
    out_metrics->nash_conv_bb_per_game = total / big_blind;
    out_metrics->nash_conv_mbb_per_game = total / big_blind * 1000.0;
    out_metrics->max_br_gap = maximum;
    out_metrics->mean_br_gap = num_players > 0u
        ? total / (double)num_players : 0.0;
    return PE_SOLVER_OK;
}

pe_solver_status_t pe_best_response_target_reached(
    double measured_mbb, double target_mbb, int *out_reached)
{
    if (!out_reached)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (!pe_finite_double(measured_mbb) || measured_mbb < 0.0 ||
        !pe_finite_double(target_mbb) || target_mbb < 0.0)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    *out_reached = target_mbb > 0.0 && measured_mbb <= target_mbb;
    return PE_SOLVER_OK;
}
