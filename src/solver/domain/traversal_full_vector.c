/*
 * traversal_full_vector.c - Exact vector traversal skeleton (VEC-02)
 *
 * This first lane-A implementation deliberately stops at traversal. It walks
 * every legal action with one reach vector per player and delegates terminal
 * payoff calculation to the rules adapter. VEC-03 adds regret matching and
 * raw per-(action, combo) update production; no regret or averaging policy is
 * hidden in this module.
 */

#include <poker_eval/solver/pe_capabilities.h>
#include <poker_eval/solver/pe_regret.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_traversal.h>

#include "finite_double.h"

#include <float.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#define PE_VECTOR_ARENA_INITIAL_CAPACITY 65536u

typedef struct
{
    unsigned char *memory;
    size_t capacity;
    size_t used;
} pe_vector_arena_block_t;

typedef struct
{
    pe_vector_arena_block_t *blocks;
    size_t block_count;
    size_t block_capacity;
    size_t current_block;
} pe_vector_arena_t;

typedef struct
{
    size_t block_index;
    size_t used;
} pe_vector_arena_mark_t;

static pe_vector_arena_t *vector_arena_create(void)
{
    pe_vector_arena_t *arena = (pe_vector_arena_t *)calloc(1u, sizeof(*arena));
    if (arena != NULL)
        arena->current_block = SIZE_MAX;
    return arena;
}

static void vector_arena_destroy(pe_vector_arena_t *arena)
{
    size_t block_index;

    if (arena == NULL)
        return;
    for (block_index = 0u; block_index < arena->block_count; ++block_index)
        free(arena->blocks[block_index].memory);
    free(arena->blocks);
    free(arena);
}

static void *vector_arena_alloc(pe_vector_arena_t *arena, size_t bytes,
                                int *out_new_block)
{
    size_t block_index;
    size_t aligned_used;

    if (arena == NULL || bytes == 0u || out_new_block == NULL)
        return NULL;
    *out_new_block = 0;
    block_index = arena->current_block;
    if (block_index != SIZE_MAX && block_index < arena->block_count)
    {
        pe_vector_arena_block_t *block = &arena->blocks[block_index];
        if (block->used <= SIZE_MAX - 7u)
        {
            aligned_used = (block->used + 7u) & ~(size_t)7u;
            if (aligned_used <= block->capacity &&
                bytes <= block->capacity - aligned_used)
            {
                void *result = block->memory + aligned_used;
                block->used = aligned_used + bytes;
                return result;
            }
        }
    }

    /* A child may have used a later block before releasing back to its
       parent's mark. Reuse such a reset block before growing the arena; this
       is what keeps repeated sibling visits allocation-free. */
    if (block_index != SIZE_MAX)
        for (block_index += 1u; block_index < arena->block_count;
             ++block_index)
            if (arena->blocks[block_index].used == 0u &&
                arena->blocks[block_index].capacity >= bytes)
            {
                arena->blocks[block_index].used = bytes;
                arena->current_block = block_index;
                return arena->blocks[block_index].memory;
            }

    {
        size_t capacity = PE_VECTOR_ARENA_INITIAL_CAPACITY;
        size_t previous_capacity = 0u;
        pe_vector_arena_block_t *grown;
        unsigned char *memory;

        if (arena->block_count != 0u)
            previous_capacity = arena->blocks[arena->block_count - 1u].capacity;
        if (previous_capacity > capacity)
            capacity = previous_capacity;
        while (capacity < bytes)
        {
            if (capacity > SIZE_MAX / 2u)
            {
                capacity = bytes;
                break;
            }
            capacity *= 2u;
        }
        if (arena->block_count == arena->block_capacity)
        {
            size_t new_capacity;
            if (arena->block_capacity > SIZE_MAX / 2u)
                new_capacity = arena->block_count + 1u;
            else
                new_capacity = arena->block_capacity != 0u
                    ? arena->block_capacity * 2u : 4u;
            if (new_capacity < arena->block_count + 1u ||
                new_capacity > SIZE_MAX / sizeof(*grown))
                new_capacity = arena->block_count + 1u;
            grown = (pe_vector_arena_block_t *)realloc(
                arena->blocks, new_capacity * sizeof(*grown));
            if (grown == NULL)
                return NULL;
            arena->blocks = grown;
            arena->block_capacity = new_capacity;
        }
        memory = (unsigned char *)malloc(capacity);
        if (memory == NULL)
            return NULL;
        block_index = arena->block_count++;
        arena->blocks[block_index].memory = memory;
        arena->blocks[block_index].capacity = capacity;
        arena->blocks[block_index].used = bytes;
        arena->current_block = block_index;
        *out_new_block = 1;
        return memory;
    }
}

static pe_vector_arena_mark_t vector_arena_mark(
    const pe_vector_arena_t *arena)
{
    pe_vector_arena_mark_t mark = {SIZE_MAX, 0u};
    if (arena != NULL && arena->current_block != SIZE_MAX &&
        arena->current_block < arena->block_count)
    {
        mark.block_index = arena->current_block;
        mark.used = arena->blocks[arena->current_block].used;
    }
    return mark;
}

static void vector_arena_release(pe_vector_arena_t *arena,
                                 pe_vector_arena_mark_t mark)
{
    size_t block_index;

    if (arena == NULL)
        return;
    if (mark.block_index == SIZE_MAX)
    {
        for (block_index = 0u; block_index < arena->block_count; ++block_index)
            arena->blocks[block_index].used = 0u;
        arena->current_block = SIZE_MAX;
        return;
    }
    if (mark.block_index >= arena->block_count)
        return;
    arena->blocks[mark.block_index].used = mark.used;
    for (block_index = mark.block_index + 1u;
         block_index < arena->block_count; ++block_index)
        arena->blocks[block_index].used = 0u;
    arena->current_block = mark.block_index;
}

static int vector_arena_owns(const pe_vector_arena_t *arena,
                             const double *memory)
{
    size_t block_index;
    uintptr_t address;

    if (arena == NULL || memory == NULL)
        return 0;
    address = (uintptr_t)memory;
    for (block_index = 0u; block_index < arena->block_count; ++block_index)
    {
        uintptr_t begin = (uintptr_t)arena->blocks[block_index].memory;
        if (address >= begin && address - begin < arena->blocks[block_index].capacity)
            return 1;
    }
    return 0;
}

static int vector_valid(const pe_vector_game_t *game)
{
    return game && game->root && game->player_count > 0 &&
           game->player_count <= PE_TRAVERSAL_MAX_PLAYERS &&
           game->combo_count > 0 &&
           game->combo_count <= PE_COMBO_COUNT_MAX && game->is_terminal &&
           game->acting_player && game->action_count && game->apply_action &&
           (!!game->combo_available == !!game->chance_weight_denominator) &&
           (!game->combo_available ||
            (game->player_count == 2u && game->is_chance &&
             game->chance_outcome_count && game->chance_outcome_weight &&
             game->apply_chance));
}

static pe_solver_status_t vector_alloc(pe_traversal_ctx_t *ctx,
                                       pe_vec_t *out, size_t count)
{
    pe_vector_arena_t *arena;
    size_t bytes;
    int new_block = 0;

    if (out == NULL || count == 0u || count > SIZE_MAX / sizeof(double))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    arena = ctx != NULL ? (pe_vector_arena_t *)ctx->arena : NULL;
    bytes = count * sizeof(double);
    if (arena != NULL)
    {
        double *memory = (double *)vector_arena_alloc(
            arena, bytes, &new_block);
        if (memory != NULL)
        {
            *out = pe_vec_wrap(memory, count);
            memset(memory, 0, bytes);
            if (ctx != NULL && new_block)
                ctx->counters.vec_allocs++;
            return PE_SOLVER_OK;
        }
    }
    if (pe_vec_alloc(out, count) != PE_SOLVER_OK)
        return PE_SOLVER_ERR_OUT_OF_MEMORY;
    if (ctx != NULL)
        ctx->counters.vec_allocs++;
    return PE_SOLVER_OK;
}

static void vector_free(pe_traversal_ctx_t *ctx, pe_vec_t *vector)
{
    pe_vector_arena_t *arena;

    if (vector == NULL)
        return;
    arena = ctx != NULL ? (pe_vector_arena_t *)ctx->arena : NULL;
    if (vector_arena_owns(arena, vector->v))
    {
        vector->v = NULL;
        vector->n = 0u;
        return;
    }
    pe_vec_free(vector);
}

/* Existing cleanup calls below all operate on vectors belonging to `ctx`.
   Heap vectors remain supported through vector_free's fallback. */
#define pe_vec_free(vector) vector_free(ctx, (vector))

static int vector_visit(pe_traversal_ctx_t *ctx, const void *state,
                        const pe_reach_vec_t *reach,
                        pe_value_vec_t *out_values,
                        pe_update_batch_t *out_batch,
                        double chance_reach);

static int vector_combo_is_compatible(const pe_vector_game_t *game,
                                      const void *state, uint8_t player,
                                      pe_combo_id_t player_combo,
                                      uint8_t opponent,
                                      pe_combo_id_t opponent_combo)
{
    int compatible;

    if (!game->combo_compatible)
        return 1;
    compatible = game->combo_compatible(state, player, player_combo,
                                        opponent, opponent_combo, game->user);
    return compatible < 0 ? -1 : compatible != 0;
}

static int vector_action_weight_for_combo(
    const pe_vector_game_t *game, const void *state,
    const pe_reach_vec_t *reach, uint8_t acting, const double *strategy,
    uint8_t player, pe_combo_id_t combo, double *out_weight)
{
    double compatible_reach = 0.0;
    double action_reach = 0.0;
    pe_combo_id_t acting_combo;

    if (!game || !reach || !strategy || !out_weight ||
        acting >= game->player_count || player >= game->player_count ||
        combo >= game->combo_count)
        return -1;
    if (player == acting)
    {
        *out_weight = strategy[combo];
        return pe_finite_double(*out_weight) && *out_weight >= 0.0 ? 0 : -1;
    }
    for (acting_combo = 0u; acting_combo < game->combo_count;
         ++acting_combo)
    {
        int compatible = vector_combo_is_compatible(
            game, state, acting, acting_combo, player, combo);
        double reach_weight;
        double strategy_weight;
        if (compatible < 0)
            return -1;
        if (!compatible)
            continue;
        reach_weight = reach[acting].v[acting_combo];
        strategy_weight = strategy[acting_combo];
        if (!pe_finite_double(reach_weight) || reach_weight < 0.0 ||
            !pe_finite_double(strategy_weight) || strategy_weight < 0.0)
            return -1;
        compatible_reach += reach_weight;
        action_reach += reach_weight * strategy_weight;
        if (!pe_finite_double(compatible_reach) ||
            !pe_finite_double(action_reach))
            return -1;
    }
    *out_weight = compatible_reach > 0.0
        ? action_reach / compatible_reach : 0.0;
    return pe_finite_double(*out_weight) && *out_weight >= 0.0 ? 0 : -1;
}

static int vector_joint_opponent_reach(
    const pe_vector_game_t *game, const void *state,
    const pe_reach_vec_t *reach, uint8_t acting,
    const uint8_t *opponents, uint8_t opponent_count, uint8_t depth,
    pe_combo_id_t own_combo, pe_combo_id_t *selected, double partial,
    double *out)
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
        int compatible;
        uint8_t previous;

        if (!pe_finite_double(reach_weight) || reach_weight < 0.0)
            return -1;
        if (!(reach_weight > 0.0))
            continue;
        compatible = vector_combo_is_compatible(
            game, state, acting, own_combo, opponents[depth],
            opponent_combo);
        if (compatible < 0)
            return -1;
        if (!compatible)
            continue;
        for (previous = 0u; previous < depth; ++previous)
        {
            compatible = vector_combo_is_compatible(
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
        if (vector_joint_opponent_reach(
                game, state, reach, acting, opponents, opponent_count,
                (uint8_t)(depth + 1u), own_combo, selected,
                partial * reach_weight, out) != 0)
            return -1;
    }
    return 0;
}

int pe_traversal_ctx_init(pe_traversal_ctx_t *ctx,
                          const pe_vector_game_t *game)
{
    unsigned p;

    if (!ctx || !vector_valid(game))
        return -1;
    memset(ctx, 0, sizeof(*ctx));
    ctx->game = game;
    ctx->update_player = -1;
    ctx->arena = vector_arena_create();
    for (p = 0; p < game->player_count; ++p)
    {
        if (vector_alloc(ctx, &ctx->reach[p], game->combo_count) != PE_SOLVER_OK)
        {
            pe_traversal_ctx_destroy(ctx);
            return -1;
        }
        pe_vec_fill(&ctx->reach[p], 1.0);
    }
    ctx->initialized = 1;
    return 0;
}

int pe_traversal_ctx_set_storage(pe_traversal_ctx_t *ctx,
                                 const pe_storage_ops_t *storage,
                                 void *storage_self)
{
    if (!ctx || !ctx->initialized || !storage || !storage_self ||
        !storage->resolve || !storage->values ||
        (pe_storage_serves(storage, PE_VALUES_LOCKED) &&
         (!storage->get_flags || !storage->values_const)))
        return -1;
    if (ctx->game == NULL ||
        ctx->game->combo_count > PE_COMBO_COUNT_MAX)
        return -1;
    ctx->storage = storage;
    ctx->storage_self = storage_self;
    return 0;
}

int pe_traversal_set_lock_and_reset(pe_traversal_ctx_t *ctx, uint64_t key,
                                     const double *policy, size_t length)
{
    const pe_storage_ops_t *store;
    pe_infoset_id_t target;
    pe_combo_count_t combos;
    uint16_t actions;
    double *copy = NULL, *locked = NULL;
    size_t slots, count;
    int result = -1;
    /* A lock changes the value of every ancestor. Without a dependency
       graph, restarting all stored history is the conservative boundary. */
    const pe_value_array_t history[] = {
        PE_VALUES_REGRET, PE_VALUES_AVERAGE, PE_VALUES_CURRENT,
        PE_VALUES_PREDICTION, PE_VALUES_ALGORITHM_STATE
    };
    if (!ctx || !ctx->initialized || !ctx->storage || !ctx->storage_self)
        return -1;
    store = ctx->storage;
    if (!store->find || !store->shape || !store->count || !store->values ||
        !store->values_const || !store->set_flags || !store->get_flags ||
        !pe_storage_serves(store, PE_VALUES_LOCKED))
        return -1;
    target = store->find(ctx->storage_self, key);
    if (target == PE_INFOSET_ID_INVALID ||
        store->shape(ctx->storage_self, target, &actions, &combos, NULL) ||
        !actions || !combos || (size_t)actions > SIZE_MAX / (size_t)combos)
        return -1;
    slots = (size_t)actions * combos;
    if ((!policy && length) || (policy && length != slots) ||
        slots > SIZE_MAX / sizeof(double))
        return -1;
    if (policy)
    {
        for (pe_combo_id_t c = 0; c < combos; ++c)
        {
            double sum = 0.0;
            for (uint16_t a = 0; a < actions; ++a)
            {
                double p = policy[(size_t)a * combos + c];
                if (!pe_finite_double(p) || p < 0.0 || p > 1.0)
                    return -1;
                sum += p;
            }
            if (fabs(sum - 1.0) > 1e-9)
                return -1;
        }
        /* The caller may have supplied a span from this storage. */
        copy = (double *)malloc(slots * sizeof(*copy));
        if (!copy)
            return -1;
        for (size_t i = 0; i < slots; ++i)
            copy[i] = policy[i];
        {
            size_t actual = 0;
            locked = store->values(ctx->storage_self, target, PE_VALUES_LOCKED, &actual);
            if (!locked || actual != slots)
                goto fail;
        }
    }

    count = store->count(ctx->storage_self);
    if (count > UINT32_MAX)
        goto fail;
    /* Materialize and validate all existing spans before changing history.
       No resolve calls occur, so port spans remain valid. */
    for (size_t i = 0; i < count; ++i)
        for (size_t j = 0; j < sizeof(history) / sizeof(history[0]); ++j)
        {
            size_t n = 0;
            if (pe_storage_serves(store, history[j]) &&
                store->values_const(ctx->storage_self, (pe_infoset_id_t)i, history[j], &n) &&
                !store->values(ctx->storage_self, (pe_infoset_id_t)i, history[j], &n))
                goto fail;
        }
    if (store->set_flags(ctx->storage_self, target,
                         (uint8_t)(policy ? PE_INFOSET_LOCKED : 0u),
                         (uint8_t)(policy ? 0u : PE_INFOSET_LOCKED)))
        goto fail;
    if (copy)
        for (size_t i = 0; i < slots; ++i)
            locked[i] = copy[i];
    for (size_t i = 0; i < count; ++i)
        for (size_t j = 0; j < sizeof(history) / sizeof(history[0]); ++j)
        {
            size_t n = 0;
            if (pe_storage_serves(store, history[j]) &&
                store->values_const(ctx->storage_self, (pe_infoset_id_t)i, history[j], &n))
            {
                double *span = store->values(ctx->storage_self, (pe_infoset_id_t)i, history[j], &n);
                memset(span, 0, n * sizeof(*span));
            }
        }
    ctx->iteration = 0;
    result = 0;
fail:
    free(copy);
    return result;
}

int pe_traversal_set_lock_and_reset_checked(
    pe_traversal_ctx_t *ctx, uint64_t key, const double *policy, size_t length,
    pe_lock_action_legal_fn legal, void *user)
{
    const pe_storage_ops_t *store;
    pe_infoset_id_t id;
    pe_combo_count_t combos;
    uint16_t actions;
    if (!ctx || !ctx->initialized || !ctx->storage || !ctx->storage_self)
        return -1;
    if (!policy)
        return length == 0u ? pe_traversal_set_lock_and_reset(ctx, key, NULL, 0u) : -1;
    store = ctx->storage;
    if (!ctx->game || !legal || !store->find || !store->shape)
        return -1;
    id = store->find(ctx->storage_self, key);
    if (id == PE_INFOSET_ID_INVALID ||
        store->shape(ctx->storage_self, id, &actions, &combos, NULL) ||
        !actions || !combos || combos != ctx->game->combo_count ||
        (size_t)actions > SIZE_MAX / (size_t)combos ||
        length != (size_t)actions * combos)
        return -1;
    /* Check the complete proposal before the reset can mutate any state. */
    for (uint16_t a = 0u; a < actions; ++a)
        for (pe_combo_id_t c = 0u; c < combos; ++c)
        {
            double p = policy[(size_t)a * combos + c];
            if (!pe_finite_double(p) || p < 0.0 || p > 1.0 ||
                (p > 0.0 && legal(key, a, c, user) != 1))
                return -1;
        }
    return pe_traversal_set_lock_and_reset(ctx, key, policy, length);
}

void pe_traversal_ctx_destroy(pe_traversal_ctx_t *ctx)
{
    unsigned p;

    if (!ctx)
        return;
    for (p = 0; p < PE_TRAVERSAL_MAX_PLAYERS; ++p)
        pe_vec_free(&ctx->reach[p]);
    vector_arena_destroy((pe_vector_arena_t *)ctx->arena);
    memset(ctx, 0, sizeof(*ctx));
}

static int vector_mask_reach(const pe_vector_game_t *game, const void *state,
                             pe_reach_vec_t *reach)
{
    for (uint8_t p = 0; p < game->player_count; ++p)
        for (pe_combo_id_t c = 0; c < game->combo_count; ++c)
        {
            int available = game->combo_available(state, p, c, game->user);
            if (available < 0) return -1;
            if (!available) reach[p].v[c] = 0.0;
        }
    return 0;
}

/* Compatible opponent mass for each own combo in a heads-up public state. */
static int vector_public_mass(const pe_vector_game_t *game, const void *state,
                              const pe_reach_vec_t *reach, uint8_t player,
                              pe_value_vec_t *mass)
{
    uint8_t other = (uint8_t)(1u - player);
    if (game->combo_mass)
    {
        if (game->combo_mass(state, reach, player, mass, game->user))
            return -1;
    }
    else
        for (pe_combo_id_t c = 0; c < game->combo_count; ++c)
        {
            pe_combo_id_t selected[PE_TRAVERSAL_MAX_PLAYERS];
            mass->v[c] = 0.0;
            if (vector_joint_opponent_reach(game, state, reach, player,
                    &other, 1u, 0u, c, selected, 1.0, &mass->v[c]))
                return -1;
        }
    for (pe_combo_id_t c = 0; c < game->combo_count; ++c)
    {
        int available = game->combo_available(state, player, c, game->user);
        if (available < 0 || !pe_finite_double(mass->v[c])) return -1;
        if (!available || mass->v[c] < 0.0) mass->v[c] = 0.0;
    }
    return 0;
}

/* Public cards change the posterior mass as well as the legal combos. The
   scalar chance reach prices regret updates, while conditional value vectors
   require the child-to-parent opponent mass ratio. */
static int vector_public_chance(pe_traversal_ctx_t *ctx, const void *state,
                                 const pe_reach_vec_t *reach,
                                 pe_value_vec_t *out_values,
                                 pe_update_batch_t *batch, double chance_reach)
{
    const pe_vector_game_t *game = ctx->game;
    pe_value_vec_t parent_mass[2] = {{0}};
    pe_reach_vec_t child_reach[2] = {{0}};
    pe_value_vec_t child_values[2] = {{0}}, mass = {0};
    double denominator = game->chance_weight_denominator(state, game->user);
    uint16_t outcomes = game->chance_outcome_count(state, game->user);
    int result = -1;
    if (!pe_finite_double(denominator) || denominator <= 0.0 || !outcomes)
        return -1;
    for (uint8_t p = 0; p < 2; ++p)
    {
        if (vector_alloc(ctx, &parent_mass[p], game->combo_count) != PE_SOLVER_OK ||
            vector_public_mass(game, state, reach, p, &parent_mass[p]) ||
            vector_alloc(ctx, &child_reach[p], game->combo_count) != PE_SOLVER_OK ||
            vector_alloc(ctx, &child_values[p], game->combo_count) != PE_SOLVER_OK)
            goto done;
        pe_vec_fill(&out_values[p], 0.0);
    }
    if (vector_alloc(ctx, &mass, game->combo_count) != PE_SOLVER_OK) goto done;
    for (uint16_t o = 0; o < outcomes; ++o)
    {
        const void *child = NULL;
        double weight = game->chance_outcome_weight(state, o, game->user);
        int ok = 0;
        if (!pe_finite_double(weight) || weight < 0.0)
            goto done;
        if (!(weight > 0.0)) continue;
        weight /= denominator;
        child = game->apply_chance(state, o, game->user);
        if (!child) goto child_done;
        for (uint8_t p = 0; p < 2; ++p)
        {
            pe_vec_copy(&child_reach[p], &reach[p]);
            pe_vec_fill(&child_values[p], 0.0);
        }
        if (vector_mask_reach(game, child, child_reach)) goto child_done;
        if (weight > 1.0)
        {
            int reachable = 0;
            for (uint8_t p = 0; p < 2; ++p)
            {
                if (vector_public_mass(game, child, child_reach, p, &mass))
                    goto child_done;
                for (pe_combo_id_t c = 0; c < game->combo_count; ++c)
                    reachable |= mass.v[c] > 0.0;
            }
            if (reachable) goto child_done;
            ok = 1;
            goto child_done;
        }
        if (vector_visit(ctx, child, child_reach, child_values, batch,
                         chance_reach * weight))
            goto child_done;
        for (uint8_t p = 0; p < 2; ++p)
        {
            if (vector_public_mass(game, child, child_reach, p, &mass))
                goto child_done;
            for (pe_combo_id_t c = 0; c < game->combo_count; ++c)
                if (parent_mass[p].v[c] > 0.0)
                {
                    out_values[p].v[c] += weight *
                        (mass.v[c] / parent_mass[p].v[c]) * child_values[p].v[c];
                    if (!pe_finite_double(out_values[p].v[c])) goto child_done;
                }
        }
        ok = 1;
child_done:
        if (child && game->release_state) game->release_state(child, game->user);
        if (!ok) goto done;
    }
    result = 0;
done:
    pe_vec_free(&mass);
    for (uint8_t p = 0; p < 2; ++p)
    {
        pe_vec_free(&parent_mass[p]);
        pe_vec_free(&child_reach[p]);
        pe_vec_free(&child_values[p]);
    }
    return result;
}

static int vector_visit_impl(pe_traversal_ctx_t *ctx, const void *state,
                        const pe_reach_vec_t *reach,
                        pe_value_vec_t *out_values,
                        pe_update_batch_t *out_batch,
                        double chance_reach)
{
    const pe_vector_game_t *game = ctx->game;
    uint16_t actions;
    int player;
    uint64_t key = 0;
    pe_infoset_id_t infoset = PE_INFOSET_ID_INVALID;
    uint8_t p;
    uint8_t infoset_flags = 0u;
    int strategy_locked = 0;
    const double *partial_locked = NULL;
    int update_result = 0;

    if (!state || !out_values)
        return -1;
    ctx->visited_nodes++;
    if (game->is_terminal(state, game->user))
    {
        if (ctx->on_terminal_reach && ctx->on_terminal_reach(
                state, reach, game->player_count, chance_reach,
                ctx->iteration, ctx->terminal_reach_user) != 0)
            return -1;
        if (game->terminal_values && game->terminal_values(
                state, reach, out_values, game->player_count, game->user) != 0)
            return -1;
        if (game->combo_available)
            for (uint8_t q = 0; q < game->player_count; ++q)
                for (pe_combo_id_t c = 0; c < game->combo_count; ++c)
                {
                    int available = game->combo_available(state, q, c, game->user);
                    if (available < 0) return -1;
                    if (!available) out_values[q].v[c] = 0.0;
                }
        ctx->terminal_nodes++;
        return 0;
    }

    if (game->is_chance && game->is_chance(state, game->user))
    {
        if (game->combo_available)
            return vector_public_chance(ctx, state, reach, out_values, out_batch,
                                        chance_reach);
        uint16_t outcomes;
        double total_weight = 0.0;
        pe_value_vec_t *child_values;
        double *outcome_weights;
        uint16_t outcome;

        if (!game->chance_outcome_count || !game->apply_chance ||
            !game->chance_outcome_weight)
            return -1;
        outcomes = game->chance_outcome_count(state, game->user);
        if (outcomes == 0u)
            return -1;
        child_values = (pe_value_vec_t *)calloc(
            (size_t)outcomes * game->player_count, sizeof(*child_values));
        outcome_weights = (double *)calloc(outcomes, sizeof(*outcome_weights));
        if (!child_values || !outcome_weights)
        {
            free(child_values);
            free(outcome_weights);
            return -1;
        }
        for (outcome = 0u; outcome < outcomes; ++outcome)
        {
            double weight = game->chance_outcome_weight(
                state, outcome, game->user);
            if (weight < 0.0 || !pe_finite_double(weight))
            {
                free(child_values);
                free(outcome_weights);
                return -1;
            }
            outcome_weights[outcome] = weight;
            total_weight += weight;
        }
        if (!(total_weight > 0.0) || !pe_finite_double(total_weight))
        {
            free(child_values);
            free(outcome_weights);
            return -1;
        }
        for (outcome = 0u; outcome < outcomes; ++outcome)
        {
            for (uint8_t p = 0u; p < game->player_count; ++p)
                if (vector_alloc(ctx, &child_values[(size_t)outcome *
                                                game->player_count + p],
                                 game->combo_count) != PE_SOLVER_OK)
                {
                    for (uint16_t o = 0u; o <= outcome; ++o)
                        for (uint8_t q = 0u; q < game->player_count; ++q)
                            pe_vec_free(&child_values[(size_t)o *
                                                      game->player_count + q]);
                    free(child_values);
                    free(outcome_weights);
                    return -1;
                }
        }
        for (outcome = 0u; outcome < outcomes; ++outcome)
        {
            const void *child = game->apply_chance(state, outcome, game->user);
            double weight = outcome_weights[outcome] / total_weight;
            int rc = child ? vector_visit(
                                  ctx, child, reach,
                                  &child_values[(size_t)outcome * game->player_count],
                                  out_batch, chance_reach * weight)
                           : -1;
            if (child && game->release_state)
                game->release_state(child, game->user);
            if (rc != 0)
            {
                for (uint16_t o = 0u; o <= outcome; ++o)
                    for (uint8_t q = 0u; q < game->player_count; ++q)
                        pe_vec_free(&child_values[(size_t)o *
                                                  game->player_count + q]);
                free(child_values);
                free(outcome_weights);
                return -1;
            }
        }
        for (uint8_t p = 0u; p < game->player_count; ++p)
            pe_vec_fill(&out_values[p], 0.0);
        for (outcome = 0u; outcome < outcomes; ++outcome)
        {
            double weight = outcome_weights[outcome] / total_weight;
            for (uint8_t p = 0u; p < game->player_count; ++p)
            {
                pe_value_vec_t *child = &child_values[
                    (size_t)outcome * game->player_count + p];
                for (pe_combo_id_t combo = 0u; combo < game->combo_count;
                     ++combo)
                    out_values[p].v[combo] += weight * child->v[combo];
            }
        }
        for (outcome = 0u; outcome < outcomes; ++outcome)
            for (uint8_t p = 0u; p < game->player_count; ++p)
                pe_vec_free(&child_values[(size_t)outcome *
                                          game->player_count + p]);
        free(outcome_weights);
        free(child_values);
        return 0;
    }

    player = game->acting_player(state, game->user);
    actions = game->action_count(state, game->user);
    if (player < 0 || player >= (int)game->player_count || actions == 0)
        return -1;
    if (game->infoset_key)
        key = game->infoset_key(state, game->user);
    if (ctx->storage != NULL)
    {
        infoset = ctx->storage->resolve(ctx->storage_self, key, actions,
                                        game->combo_count,
                                        PE_STREET_UNKNOWN);
        if (infoset == PE_INFOSET_ID_INVALID)
            return -1;
        /* Allocate the average slab on first sight. The update/averaging
           tranche will fill it; until then, the zero slab means uniform. */
        if (ctx->storage->values(ctx->storage_self, infoset,
                                 PE_VALUES_AVERAGE, NULL) == NULL)
            return -1;
        if (ctx->storage->get_flags != NULL &&
            ctx->storage->get_flags(ctx->storage_self, infoset,
                                    &infoset_flags) != 0)
            return -1;
        strategy_locked = (infoset_flags & PE_INFOSET_LOCKED) != 0u;
    }

    /* Heads-up games with an aggregate mass callback price the opponent's
       compatible reach in one pass over the range instead of one
       compatibility check per (combo, opponent combo) pair. Two per-combo
       quantities below, the non-acting player's action weights and the
       acting player's counterfactual opponent reach, are quadratic in the
       range width without it. With more than two players the callback's
       product does not enforce opponent-versus-opponent compatibility, so
       those games keep the exact pairwise walk. */
    const int mass_fast = game->combo_mass != NULL &&
                          game->player_count == 2u;
    const uint8_t other = (uint8_t)(1u - (uint8_t)player);
    const size_t slab = (size_t)actions * game->combo_count;

    if (2u * (size_t)actions + 1u >
        SIZE_MAX / sizeof(double) / (size_t)game->combo_count)
        return -1;
    /* The fast path's per-action masses and their per-combo total share the
       strategy allocation, so every exit that frees `strategies` frees them. */
    double *strategies = (double *)calloc(
        mass_fast ? 2u * slab + game->combo_count : slab,
        sizeof(*strategies));
    double *action_mass = mass_fast && strategies ? strategies + slab : NULL;
    double *mass_total = action_mass ? action_mass + slab : NULL;
    pe_value_vec_t *child_values = (pe_value_vec_t *)calloc(
        (size_t)actions * game->player_count, sizeof(*child_values));
    if (!strategies || !child_values)
    {
        free(strategies);
        free(child_values);
        return -1;
    }

    if (strategy_locked)
    {
        size_t locked_len = 0u;
        /* A flag from an adapter that cannot serve a locked policy is
           invalid. Never fall back to a callback or regret matching. */
        const double *locked =
            pe_storage_serves(ctx->storage, PE_VALUES_LOCKED) &&
                ctx->storage->values_const
            ? ctx->storage->values_const(ctx->storage_self, infoset,
                                         PE_VALUES_LOCKED, &locked_len)
            : NULL;
        double *column_sums = (double *)calloc(
            game->combo_count, sizeof(*column_sums));
        if (!locked || locked_len != (size_t)actions * game->combo_count ||
            !column_sums)
        {
            free(column_sums);
            free(strategies);
            free(child_values);
            return -1;
        }
        for (uint16_t action = 0u; action < actions; ++action)
            for (pe_combo_id_t combo = 0u; combo < game->combo_count; ++combo)
            {
                size_t slot = (size_t)action * game->combo_count + combo;
                double probability = locked[slot];
                if (!pe_finite_double(probability) || probability < 0.0 ||
                    probability > 1.0 ||
                    (probability > 0.0 && game->locked_action_legal &&
                     game->locked_action_legal(state, (uint8_t)player, action,
                                               combo, game->user) != 1))
                {
                    free(column_sums);
                    free(strategies);
                    free(child_values);
                    return -1;
                }
                strategies[slot] = probability;
                column_sums[combo] += probability;
            }
        for (pe_combo_id_t combo = 0u; combo < game->combo_count; ++combo)
        {
            /* Compact storage can round each probability independently.
               Accept only a bounded quantization residual, then normalize
               the working policy so reach remains a probability. */
            double tolerance = fmin(1e-3, 1e-9 + (double)actions * 2e-5);
            if (!pe_finite_double(column_sums[combo]) || column_sums[combo] <= 0.0 ||
                fabs(column_sums[combo] - 1.0) > tolerance)
            {
                free(column_sums);
                free(strategies);
                free(child_values);
                return -1;
            }
            for (uint16_t action = 0u; action < actions; ++action)
                strategies[(size_t)action * game->combo_count + combo] /= column_sums[combo];
        }
        free(column_sums);
    }

    if (!strategy_locked && game->strategy == NULL && ctx->storage != NULL)
    {
        double *regrets = ctx->storage->values(
            ctx->storage_self, infoset, PE_VALUES_REGRET, NULL);
        int policy_rc;
        if (ctx->regret_mode == PE_REGRET_PREDICTIVE_PLUS)
        {
            double *prediction = ctx->storage->values(
                ctx->storage_self, infoset, PE_VALUES_PREDICTION, NULL);
            double *previous = ctx->storage->values(
                ctx->storage_self, infoset, PE_VALUES_CURRENT, NULL);
            policy_rc = regrets && prediction && previous
                ? pe_regret_predictive_plus_vector(
                    regrets, prediction, previous, strategies, actions,
                    game->combo_count) : -1;
        }
        else if (ctx->regret_mode == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS)
        {
            uint64_t policy_iteration =
                ctx->iteration > 0u ? ctx->iteration - 1u : 0u;
            if (ctx->update_player >= 0 && player < ctx->update_player)
                policy_iteration = ctx->iteration;
            policy_rc = regrets
                ? pe_regret_predictive_discounted_plus_vector(
                      regrets,
                      ctx->storage->values(ctx->storage_self, infoset,
                                           PE_VALUES_PREDICTION, NULL),
                      ctx->storage->values(ctx->storage_self, infoset,
                                           PE_VALUES_CURRENT, NULL),
                      ctx->pdcfr_alpha, policy_iteration,
                      strategies, actions, game->combo_count)
                : -1;
        }
        else if (ctx->regret_mode == PE_REGRET_WOP ||
                 ctx->regret_mode == PE_REGRET_VAD)
        {
            const double *stored_policy = ctx->storage->values(
                ctx->storage_self, infoset, PE_VALUES_CURRENT, NULL);
            policy_rc = stored_policy ? 0 : -1;
            if (stored_policy)
            {
                pe_combo_id_t combo;
                uint16_t action_index;
                for (combo = 0u; combo < game->combo_count; ++combo)
                {
                    double total = 0.0;
                    for (action_index = 0u; action_index < actions; ++action_index)
                        total += stored_policy[(size_t)action_index * game->combo_count + combo];
                    for (action_index = 0u; action_index < actions; ++action_index)
                        strategies[(size_t)action_index * game->combo_count + combo] =
                            total > 0.0
                                ? stored_policy[(size_t)action_index * game->combo_count + combo] / total
                                : 1.0 / (double)actions;
                }
            }
        }
        else
            policy_rc = regrets ? pe_regret_match_vector(
                regrets, strategies, actions, game->combo_count) : -1;
        if (policy_rc != 0)
        {
            free(strategies);
            free(child_values);
            return -1;
        }
    }

    if (infoset_flags & PE_INFOSET_PARTIAL_LOCKED)
    {
        size_t length = 0u;
        if (strategy_locked || game->strategy || !ctx->storage ||
            !pe_storage_serves(ctx->storage, PE_VALUES_LOCKED) ||
            !ctx->storage->values_const ||
            !(partial_locked = ctx->storage->values_const(ctx->storage_self,
                infoset, PE_VALUES_LOCKED, &length)) ||
            length != (size_t)actions * game->combo_count)
        {
            free(strategies);
            free(child_values);
            return -1;
        }
        for (pe_combo_id_t c = 0u; c < game->combo_count; ++c)
        {
            double sum = 0.0;
            int free_column = partial_locked[c] < 0.0;
            for (uint16_t a = 0u; a < actions; ++a)
            {
                size_t slot = (size_t)a * game->combo_count + c;
                double p = partial_locked[slot];
                if (!pe_finite_double(p) || (free_column ? (p < -1.0 || p > -1.0) :
                    (p < 0.0 || p > 1.0 || (p > 0.0 && game->locked_action_legal &&
                     game->locked_action_legal(state, (uint8_t)player, a, c, game->user) != 1))))
                {
                    free(strategies);
                    free(child_values);
                    return -1;
                }
                if (!free_column) sum += p;
            }
            if (!free_column)
            {
                if (fabs(sum - 1.0) > 1e-9)
                {
                    free(strategies);
                    free(child_values);
                    return -1;
                }
                for (uint16_t a = 0u; a < actions; ++a)
                    strategies[(size_t)a * game->combo_count + c] =
                        partial_locked[(size_t)a * game->combo_count + c] / sum;
            }
        }
    }

    for (uint16_t action = 0u; action < actions; ++action)
    {
        pe_value_vec_t strategy = pe_vec_wrap(
            strategies + (size_t)action * game->combo_count,
            game->combo_count);
        pe_reach_vec_t child_reach[PE_TRAVERSAL_MAX_PLAYERS] = {{0}};
        const void *child;
        int rc;

        if (strategy_locked)
            rc = 0;
        else if (game->strategy != NULL)
            rc = game->strategy(state, key, action, &strategy, game->user);
        else if (ctx->storage == NULL)
        {
            pe_vec_fill(&strategy, 1.0 / (double)actions);
            rc = 0;
        }
        else
            rc = 0;
        if (rc != 0)
        {
            free(strategies);
            free(child_values);
            return -1;
        }

        for (p = 0u; p < game->player_count; ++p)
        {
            if (vector_alloc(ctx, &child_reach[p], game->combo_count) != PE_SOLVER_OK)
            {
                while (p > 0u)
                    pe_vec_free(&child_reach[--p]);
                free(strategies);
                free(child_values);
                return -1;
            }
            pe_vec_copy(&child_reach[p], &reach[p]);
        }
        pe_vec_mul(&child_reach[player], &strategy);
        if (mass_fast && strategies != NULL)
        {
            /* Compatible mass of the acting player's reach through this
               action, per combo of the other player: the numerator of that
               player's action weight below. Read it now, while the child
               reach exists; the callback's scratch is free between visits. */
            pe_value_vec_t mass = pe_vec_wrap(
                action_mass + (size_t)action * game->combo_count,
                game->combo_count);
            if (game->combo_mass(state, child_reach, other, &mass,
                                 game->user) != 0)
            {
                for (uint8_t q = 0u; q < game->player_count; ++q)
                    pe_vec_free(&child_reach[q]);
                for (uint16_t a = 0u; a < action; ++a)
                    for (uint8_t q = 0u; q < game->player_count; ++q)
                        pe_vec_free(&child_values[(size_t)a *
                                                  game->player_count + q]);
                free(strategies);
                free(child_values);
                return -1;
            }
        }
        child = game->apply_action(state, action, game->user);
        for (p = 0u; p < game->player_count; ++p)
        {
            if (vector_alloc(ctx, &child_values[(size_t)action * game->player_count + p],
                             game->combo_count) != PE_SOLVER_OK)
            {
                if (child && game->release_state)
                    game->release_state(child, game->user);
                for (uint8_t q = 0u; q < game->player_count; ++q)
                    pe_vec_free(&child_reach[q]);
                for (uint16_t a = 0u; a < action; ++a)
                    for (uint8_t q = 0u; q < game->player_count; ++q)
                        pe_vec_free(&child_values[(size_t)a * game->player_count + q]);
                free(strategies);
                free(child_values);
                return -1;
            }
        }
        rc = child ? vector_visit(ctx, child, child_reach,
                                  &child_values[(size_t)action * game->player_count],
                                  out_batch, chance_reach) : -1;
        if (child && game->release_state)
            game->release_state(child, game->user);
        for (p = 0u; p < game->player_count; ++p)
            pe_vec_free(&child_reach[p]);
        if (rc != 0)
        {
            for (uint16_t a = 0u; a <= action; ++a)
                for (uint8_t q = 0u; q < game->player_count; ++q)
                    pe_vec_free(&child_values[(size_t)a * game->player_count + q]);
            free(strategies);
            free(child_values);
            return -1;
        }
    }

    if (partial_locked)
    {
        size_t length = 0u;
        /* Recursive visits may resolve new infosets and move storage spans. */
        partial_locked = ctx->storage->values_const(ctx->storage_self, infoset,
                                                    PE_VALUES_LOCKED, &length);
        if (!partial_locked || length != (size_t)actions * game->combo_count)
        {
            for (uint16_t a = 0u; a < actions; ++a)
                for (uint8_t q = 0u; q < game->player_count; ++q)
                    pe_vec_free(&child_values[(size_t)a * game->player_count + q]);
            free(strategies);
            free(child_values);
            return -1;
        }
    }

    if (mass_fast)
    {
        /* The sweep behind combo_mass is inclusion-exclusion: exact in real
           arithmetic, but a mass that is truly zero can come back as a tiny
           residual of either sign. Clamp each action's mass at zero and
           normalize by their sum, so the weights stay in [0, 1] and sum to
           one, as the pairwise ratio below does. */
        memset(mass_total, 0, (size_t)game->combo_count * sizeof(*mass_total));
        for (size_t slot = 0u; slot < slab; ++slot)
        {
            double mass = action_mass[slot];
            if (!pe_finite_double(mass))
            {
                for (uint16_t a = 0u; a < actions; ++a)
                    for (uint8_t q = 0u; q < game->player_count; ++q)
                        pe_vec_free(&child_values[(size_t)a *
                                                  game->player_count + q]);
                free(strategies);
                free(child_values);
                return -1;
            }
            if (mass < 0.0)
                action_mass[slot] = mass = 0.0;
            mass_total[slot % game->combo_count] += mass;
        }
    }

    for (p = 0u; p < game->player_count; ++p)
        pe_vec_fill(&out_values[p], 0.0);
    for (uint16_t action = 0u; action < actions; ++action)
    {
        for (p = 0u; p < game->player_count; ++p)
        {
            pe_value_vec_t *child = &child_values[
                (size_t)action * game->player_count + p];
            if (mass_fast && p == other)
            {
                const double *mass =
                    action_mass + (size_t)action * game->combo_count;
                for (pe_combo_id_t combo = 0u; combo < game->combo_count;
                     ++combo)
                {
                    double total = mass_total[combo];
                    if (total > 0.0)
                        out_values[p].v[combo] +=
                            mass[combo] / total * child->v[combo];
                }
                continue;
            }
            for (pe_combo_id_t combo = 0u; combo < game->combo_count;
                 ++combo)
            {
                /* terminal_values returns a value conditional on the
                   player's own combo. Weight every value by the action
                   probability conditional on that combo; for the acting
                   player this is already directly available, while for an
                   opponent it must be averaged over compatible acting hands. */
                double weight;
                if (vector_action_weight_for_combo(
                        game, state, reach, (uint8_t)player,
                        strategies + (size_t)action * game->combo_count,
                        p, combo, &weight) != 0)
                {
                    for (uint16_t a = 0u; a < actions; ++a)
                        for (uint8_t q = 0u; q < game->player_count; ++q)
                            pe_vec_free(&child_values[(size_t)a *
                                                      game->player_count + q]);
                    free(strategies);
                    free(child_values);
                    return -1;
                }
                out_values[p].v[combo] += weight * child->v[combo];
            }
        }
    }

    if (out_batch != NULL && ctx->storage != NULL &&
        (ctx->update_player < 0 || ctx->update_player == player))
    {
        pe_vec_t opponent = {NULL, 0u};
        double *opponent_reach;
        double *deltas;
        double *average_deltas;

        /* The opponent product is independent of the action.  Computing it
           once per combo removes a player-count loop from the action loop.
           It comes from the same arena as every other per-node vector, so a
           node costs no allocation once the arena has grown. */
        if (vector_alloc(ctx, &opponent,
                         (size_t)game->combo_count) != PE_SOLVER_OK)
        {
            for (uint16_t a = 0u; a < actions; ++a)
                for (uint8_t q = 0u; q < game->player_count; ++q)
                    pe_vec_free(&child_values[(size_t)a * game->player_count + q]);
            free(strategies);
            free(child_values);
            return -1;
        }
        opponent_reach = opponent.v;
        if (mass_fast)
        {
            /* One aggregate pass replaces the per-combo pairwise walk. */
            int mass_rc = game->combo_mass(state, reach, (uint8_t)player,
                                           &opponent, game->user);
            for (pe_combo_id_t combo = 0u;
                 mass_rc == 0 && combo < game->combo_count; ++combo)
            {
                if (!pe_finite_double(opponent_reach[combo]))
                    mass_rc = -1;
                else if (opponent_reach[combo] < 0.0)
                    opponent_reach[combo] = 0.0;
            }
            if (mass_rc != 0)
            {
                pe_vec_free(&opponent);
                for (uint16_t a = 0u; a < actions; ++a)
                    for (uint8_t q = 0u; q < game->player_count; ++q)
                        pe_vec_free(&child_values[(size_t)a *
                                                  game->player_count + q]);
                free(strategies);
                free(child_values);
                return -1;
            }
        }
        else if (!game->combo_compatible)
        {
            /* Without a compatibility rule every opponent combo counts, so
               the product is the same for every own combo. */
            double product = 1.0;
            for (p = 0u; p < game->player_count; ++p)
                if (p != (uint8_t)player)
                {
                    double compatible_reach = 0.0;
                    pe_combo_id_t opponent_combo;
                    for (opponent_combo = 0u;
                         opponent_combo < game->combo_count; ++opponent_combo)
                        compatible_reach += reach[p].v[opponent_combo];
                    product *= compatible_reach;
                }
            for (pe_combo_id_t combo = 0u; combo < game->combo_count; ++combo)
                opponent_reach[combo] = product;
        }
        else
            for (pe_combo_id_t combo = 0u; combo < game->combo_count;
                 ++combo)
            {
                uint8_t opponents[PE_TRAVERSAL_MAX_PLAYERS];
                pe_combo_id_t selected[PE_TRAVERSAL_MAX_PLAYERS];
                uint8_t opponent_count = 0u;

                for (p = 0u; p < game->player_count; ++p)
                    if (p != (uint8_t)player)
                        opponents[opponent_count++] = p;
                opponent_reach[combo] = 0.0;
                if (vector_joint_opponent_reach(
                        game, state, reach, (uint8_t)player, opponents,
                        opponent_count, 0u, combo, selected, 1.0,
                        &opponent_reach[combo]) != 0)
                {
                    pe_vec_free(&opponent);
                    for (uint16_t a = 0u; a < actions; ++a)
                        for (uint8_t q = 0u; q < game->player_count; ++q)
                            pe_vec_free(&child_values[(size_t)a *
                                                      game->player_count + q]);
                    free(strategies);
                    free(child_values);
                    return -1;
                }
            }
        if (pe_update_batch_soa_begin_group(
                out_batch, infoset, actions, game->combo_count,
                &deltas, &average_deltas) != 0)
        {
            pe_vec_free(&opponent);
            for (uint16_t a = 0u; a < actions; ++a)
                for (uint8_t q = 0u; q < game->player_count; ++q)
                    pe_vec_free(&child_values[(size_t)a * game->player_count + q]);
            free(strategies);
            free(child_values);
            return -1;
        }
        ctx->counters.updates_emitted +=
            (uint64_t)actions * (uint64_t)game->combo_count;
        {
            uint64_t bytes = (uint64_t)out_batch->soa.group_count *
                (uint64_t)sizeof(pe_update_group_t) +
                (uint64_t)out_batch->soa.value_count * 2u *
                (uint64_t)sizeof(double);
            if (bytes > ctx->counters.batch_peak_bytes)
                ctx->counters.batch_peak_bytes = bytes;
        }
        for (uint16_t action = 0u; action < actions; ++action)
        {
            pe_value_vec_t *action_values = &child_values[
                (size_t)action * game->player_count + player];
            for (pe_combo_id_t combo = 0u; combo < game->combo_count;
                 ++combo)
            {
                size_t slot = (size_t)action * game->combo_count + combo;
                if (game->combo_available)
                {
                    int available = game->combo_available(
                        state, (uint8_t)player, combo, game->user);
                    if (available < 0)
                    {
                        pe_vec_free(&opponent);
                        goto invalid_update;
                    }
                    if (!available) continue;
                }
                if (!strategy_locked && (!partial_locked || partial_locked[combo] < 0.0))
                    deltas[slot] += chance_reach * opponent_reach[combo] *
                        (action_values->v[combo] - out_values[player].v[combo]);
                average_deltas[slot] += chance_reach * reach[player].v[combo] *
                    strategies[slot];
                if (!pe_finite_double(deltas[slot]) ||
                    !pe_finite_double(average_deltas[slot]))
                {
                    pe_vec_free(&opponent);
                    goto invalid_update;
                }
            }
        }
        pe_vec_free(&opponent);
    }

    goto cleanup_update;
invalid_update:
    update_result = -1;
cleanup_update:
    for (uint16_t action = 0u; action < actions; ++action)
        for (uint8_t q = 0u; q < game->player_count; ++q)
            pe_vec_free(&child_values[(size_t)action * game->player_count + q]);
    free(strategies);
    free(child_values);
    return update_result;
}

static int vector_visit(pe_traversal_ctx_t *ctx, const void *state,
                        const pe_reach_vec_t *reach,
                        pe_value_vec_t *out_values,
                        pe_update_batch_t *out_batch,
                        double chance_reach)
{
    pe_vector_arena_t *arena = ctx != NULL
        ? (pe_vector_arena_t *)ctx->arena : NULL;
    pe_vector_arena_mark_t mark = vector_arena_mark(arena);
    int rc = vector_visit_impl(ctx, state, reach, out_values, out_batch,
                               chance_reach);
    vector_arena_release(arena, mark);
    return rc;
}

static int vector_begin(pe_traversal_ctx_t *ctx, uint64_t iteration)
{
    unsigned p;
    if (!ctx || !ctx->initialized)
        return -1;
    ctx->iteration = iteration;
    ctx->visited_nodes = 0;
    ctx->terminal_nodes = 0;
    memset(&ctx->counters, 0, sizeof(ctx->counters));
    for (p = 0; p < ctx->game->player_count; ++p)
        pe_vec_fill(&ctx->reach[p], 1.0);
    return 0;
}

int pe_traversal_set_root_priors(pe_traversal_ctx_t *ctx)
{
    const pe_vector_game_t *game;
    double *weights;
    double joint_bound = 1.0;
    int result = 0;
    size_t count;
    if (!ctx || !ctx->initialized || !(game = ctx->game) || !game->combo_prior ||
        !game->combo_count || !game->player_count ||
        game->player_count > PE_TRAVERSAL_MAX_PLAYERS ||
        (size_t)game->combo_count > SIZE_MAX / sizeof(double) / game->player_count)
        return -1;
    count = (size_t)game->combo_count * game->player_count;
    weights = (double *)malloc(count * sizeof(*weights));
    if (!weights) return -1;
    for (uint8_t p = 0; p < game->player_count; ++p)
    {
        double mass = 0.0;
        if (!ctx->reach[p].v) goto fail;
        for (pe_combo_id_t i = 0; i < game->combo_count; ++i)
        {
            double *weight = &weights[(size_t)p * game->combo_count + i];
            *weight = -1.0;
            if (game->combo_prior(p, i, weight, game->user) ||
                !pe_finite_double(*weight) || *weight < 0.0)
                goto fail;
            if (*weight > DBL_MAX - mass)
                goto fail;
            mass += *weight;
            if (!pe_finite_double(mass))
                goto fail;
        }
        if (!(mass > 0.0) ||
            joint_bound > DBL_MAX / (mass > 1.0 ? mass : 1.0))
            goto fail;
        joint_bound *= mass > 1.0 ? mass : 1.0;
        if (!pe_finite_double(joint_bound)) goto fail;
    }
    for (uint8_t p = 0; p < game->player_count; ++p)
        for (pe_combo_id_t i = 0; i < game->combo_count; ++i)
            ctx->reach[p].v[i] = weights[(size_t)p * game->combo_count + i];
    goto cleanup_weights;
fail:
    result = -1;
cleanup_weights:
    free(weights);
    return result;
}

static int vector_run_impl(pe_traversal_ctx_t *ctx,
                           pe_update_batch_t *out_batch)
{
    pe_value_vec_t values[PE_TRAVERSAL_MAX_PLAYERS] = {{0}};
    uint8_t p;

    if (!ctx || !ctx->initialized)
        return -1;
    if (ctx->game->combo_available &&
        vector_mask_reach(ctx->game, ctx->game->root, ctx->reach))
        return -1;
    if (out_batch)
        pe_update_batch_clear(out_batch);
    for (p = 0u; p < ctx->game->player_count; ++p)
        if (vector_alloc(ctx, &values[p], ctx->game->combo_count) != PE_SOLVER_OK)
        {
            while (p > 0u)
                pe_vec_free(&values[--p]);
            return -1;
        }
    int rc = vector_visit(ctx, ctx->game->root, ctx->reach, values, out_batch,
                          1.0);
    for (p = 0u; p < ctx->game->player_count; ++p)
        pe_vec_free(&values[p]);
    return rc;
}

static int vector_run(pe_traversal_ctx_t *ctx, pe_update_batch_t *out_batch)
{
    pe_vector_arena_t *arena = ctx != NULL
        ? (pe_vector_arena_t *)ctx->arena : NULL;
    pe_vector_arena_mark_t mark = vector_arena_mark(arena);
    int rc = vector_run_impl(ctx, out_batch);
    vector_arena_release(arena, mark);
    return rc;
}

static int vector_end(pe_traversal_ctx_t *ctx, uint64_t iteration)
{
    if (!ctx || !ctx->initialized || ctx->iteration != iteration)
        return -1;
    return 0;
}

const pe_traversal_ops_t *pe_traversal_full_vector_ops(void)
{
    static const pe_traversal_ops_t ops = {
        "full_vector",
        PE_CAP_VECTOR_FORM | PE_CAP_ENUMERATED_CHANCE,
        vector_begin,
        vector_run,
        vector_end
    };
    return &ops;
}
