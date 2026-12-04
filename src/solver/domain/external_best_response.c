#include <poker_eval/solver/pe_external_best_response.h>
#include <poker_eval/core/time_compat.h>

#include "finite_double.h"

#include <math.h>
#include <string.h>
#include <stdlib.h>
#include <time.h>

/* Every decision the evaluator accepts must fit the confidence-guided
   resolver, or enabling it would fail games that work without it. */
typedef char pe_br_sampling_action_limit_check[
    (PE_BR_SAMPLING_MAX_ACTIONS >= PE_EXTERNAL_MAX_ACTIONS) ? 1 : -1];

/* Issue #271: what one infoset's last decision measured. The priority layer
   wants a leader-versus-runner-up gap and the two actions' standard errors,
   which it combines in quadrature; the resolver reports all three. Its
   gap_half_width is not a substitute: it is z times the *sum* of the two
   standard errors, and the bucket boundaries are absolute, so a factor of z
   (or of an L1 against an L2 combination) moves decisions across them. */
typedef struct {
    uint64_t key;
    double gap;
    double best_stderr;
    double runner_stderr;
    uint32_t actions;
    uint64_t visits;
    uint64_t last_served;
    int used;
} br_priority_record_t;

#define BR_PRIORITY_INITIAL_SLOTS 256u

typedef struct {
    br_priority_record_t *slots;
    size_t capacity; /* power of two; 0 until the first allocation */
    size_t count;
} br_priority_table_t;

typedef struct {
    const pe_external_game_t *game;
    pe_rng_t rng;
    uint8_t br_player;
    uint16_t max_depth;
    /* Issue #257: resolved adaptive settings (max_samples 0 = off) and the
       totals they feed. */
    pe_br_sampling_config_t sampling;
    pe_br_sampling_stats_t *stats;
    uint64_t terminal_evaluations;
    /* Issue #271: resolved priority settings, whether they apply (a FIFO
       policy, or sampling off, leaves the historical path untouched), the
       per-infoset record the allocation reads, and the caller's service
       counter - which is the epoch aging measures a wait against. */
    pe_work_priority_config_t priority;
    int priority_on;
    br_priority_table_t tracked;
    uint64_t epoch;
} br_context_t;

static int sample_action(br_context_t *ctx, const void *state, uint16_t actions)
{
    double probabilities[PE_EXTERNAL_MAX_ACTIONS];
    double sum = 0.0;
    double target;
    if (actions == 0u || actions > PE_EXTERNAL_MAX_ACTIONS) return -1;
    for (uint16_t a = 0u; a < actions; ++a)
    {
        double p = ctx->game->action_probability
            ? ctx->game->action_probability(state,
                ctx->game->infoset_key ? ctx->game->infoset_key(state, ctx->game->user) : 0u,
                a, ctx->game->user) : 1.0 / (double)actions;
        if (!pe_finite_double(p) || p < 0.0) return -1;
        probabilities[a] = p;
        sum += p;
    }
    if (!(sum > 0.0) || !pe_finite_double(sum)) return -1;
    target = pe_rng_uniform01(&ctx->rng) * sum;
    sum = 0.0;
    for (uint16_t a = 0u; a < actions; ++a)
    {
        sum += probabilities[a];
        if (target <= sum || a + 1u == actions) return (int)a;
    }
    return -1;
}

static const void *sample_chance(br_context_t *ctx, const void *state)
{
    pe_chance_sample_t sample;
    memset(&sample, 0, sizeof(sample));
    if (ctx->game->sample_chance_child && ctx->game->acting_player(state, ctx->game->user) < 0)
        return ctx->game->sample_chance_child(state, &ctx->rng, &sample, ctx->game->user);
    if ((ctx->game->sample_chance || ctx->game->sample_chance_with_user) &&
        ctx->game->apply_chance)
    {
        int result = ctx->game->sample_chance_with_user
            ? ctx->game->sample_chance_with_user(state, &ctx->rng, &sample, ctx->game->user)
            : ctx->game->sample_chance(state, &ctx->rng, &sample);
        if (result == 0 && sample.outcome >= 0)
            return ctx->game->apply_chance(state, sample.outcome, ctx->game->user);
    }
    return NULL;
}

static double policy_rollout(br_context_t *ctx, const void *state, uint16_t depth)
{
    const void *child;
    double value;
    if (!state || depth >= ctx->max_depth) return NAN;
    if (ctx->game->is_terminal(state, ctx->game->user))
    {
        ctx->terminal_evaluations++;
        return ctx->game->terminal_value(state, ctx->br_player, ctx->game->user);
    }
    if (ctx->game->acting_player(state, ctx->game->user) < 0)
    {
        child = sample_chance(ctx, state);
        value = policy_rollout(ctx, child, (uint16_t)(depth + 1u));
        if (child && ctx->game->release_state)
            ctx->game->release_state(child, ctx->game->user);
        return value;
    }
    uint16_t actions = ctx->game->action_count(state, ctx->game->user);
    int action = sample_action(ctx, state, actions);
    if (action < 0) return NAN;
    child = ctx->game->apply_action(state, (uint16_t)action, ctx->game->user);
    value = policy_rollout(ctx, child, (uint16_t)(depth + 1u));
    if (child && ctx->game->release_state)
        ctx->game->release_state(child, ctx->game->user);
    return value;
}

static double br_rollout(br_context_t *ctx, const void *state, uint16_t depth);

static double br_action_value(br_context_t *ctx, const void *state, uint16_t action,
                              uint16_t depth)
{
    const void *child = ctx->game->apply_action(state, action, ctx->game->user);
    double value = policy_rollout(ctx, child, (uint16_t)(depth + 1u));
    if (child && ctx->game->release_state)
        ctx->game->release_state(child, ctx->game->user);
    return value;
}

pe_external_action_ev_config_t pe_external_action_ev_config_default(void)
{
    pe_external_action_ev_config_t config;
    config.samples_per_action = 256u;
    config.max_depth = 256u;
    config.seed = 1u;
    return config;
}

int pe_external_evaluate_action_values(
    const pe_external_game_t *game, const void *state, uint8_t player,
    const pe_external_action_ev_config_t *config,
    pe_external_action_ev_result_t *out)
{
    br_context_t ctx;
    pe_online_stats_t action_stats[PE_EXTERNAL_MAX_ACTIONS];
    pe_external_action_ev_config_t resolved;
    int actor;
    uint16_t actions;
    uint64_t infoset_key = 0u;

    if (!game || !state || !config || !out || !game->is_terminal ||
        !game->acting_player || !game->action_count || !game->apply_action ||
        !game->terminal_value || player >= game->player_count)
        return PE_BR_ERR_INVALID;
    resolved = *config;
    if (resolved.samples_per_action < 2u ||
        resolved.max_depth == 0u ||
        resolved.max_depth > PE_EXTERNAL_ACTION_EV_MAX_DEPTH)
        return PE_BR_ERR_INVALID;
    if (game->is_terminal(state, game->user))
        return PE_BR_ERR_INVALID;
    actor = game->acting_player(state, game->user);
    if (actor < 0 || actor != (int)player)
        return PE_BR_ERR_INVALID;
    actions = game->action_count(state, game->user);
    if (actions == 0u || actions > PE_EXTERNAL_MAX_ACTIONS)
        return PE_BR_ERR_INVALID;
    if (resolved.samples_per_action >
        PE_EXTERNAL_ACTION_EV_MAX_SAMPLES / actions)
        return PE_BR_ERR_INVALID;
    if (game->infoset_key)
        infoset_key = game->infoset_key(state, game->user);

    memset(out, 0, sizeof(*out));
    memset(&ctx, 0, sizeof(ctx));
    ctx.game = game;
    ctx.br_player = player;
    ctx.max_depth = resolved.max_depth;
    out->infoset_key = infoset_key;
    out->action_count = actions;
    for (uint16_t action = 0u; action < actions; ++action)
        pe_online_stats_reset(&action_stats[action]);

    const uint64_t decision_seed = pe_rng_derive(resolved.seed, infoset_key);
    for (uint16_t action = 0u; action < actions; ++action)
    {
        const void *child = game->apply_action(state, action, game->user);
        if (!child)
            return PE_BR_ERR_TRAVERSAL;
        for (uint32_t sample = 0u; sample < resolved.samples_per_action; ++sample)
        {
            /* Independent deterministic streams keep the per-action standard
             * errors suitable for the scorer's quadrature combination. */
            const uint64_t sample_key = ((uint64_t)action << 32) | sample;
            pe_rng_seed(&ctx.rng, pe_rng_derive(decision_seed, sample_key));
            double value = policy_rollout(&ctx, child, 0u);
            if (!isfinite(value))
            {
                if (game->release_state)
                    game->release_state(child, game->user);
                return PE_BR_ERR_TRAVERSAL;
            }
            pe_online_stats_add(&action_stats[action], value);
        }
        if (game->release_state)
            game->release_state(child, game->user);
    }

    out->terminal_evaluations = ctx.terminal_evaluations;
    for (uint16_t action = 0u; action < actions; ++action)
    {
        out->actions[action].samples = action_stats[action].n;
        out->actions[action].mean = action_stats[action].mean;
        out->actions[action].standard_error =
            pe_online_stats_std_error(&action_stats[action]);
    }
    return PE_BR_OK;
}

/* Issue #257: one draw of a BR action's value, for pe_br_resolve_decision. */
typedef struct {
    br_context_t *ctx;
    const void *state;
    uint16_t depth;
} br_action_sampler_t;

static double br_action_sample(void *user, uint16_t action)
{
    br_action_sampler_t *s = (br_action_sampler_t *)user;
    return br_action_value(s->ctx, s->state, action, s->depth);
}

/* ------------------------------------------------------------------ *
 * Issue #271: a decision's priority, and the sample cap it buys
 * ------------------------------------------------------------------ */

static size_t br_priority_slot(uint64_t key, size_t capacity)
{
    return (size_t)(pe_rng_mix(key) & (uint64_t)(capacity - 1u));
}

static int br_priority_grow(br_priority_table_t *table)
{
    br_priority_record_t *grown;
    size_t capacity = table->capacity ? table->capacity * 2u
                                      : BR_PRIORITY_INITIAL_SLOTS;
    size_t i;

    grown = (br_priority_record_t *)calloc(capacity, sizeof(*grown));
    if (!grown)
        return -1;
    for (i = 0u; i < table->capacity; ++i)
    {
        size_t slot;
        if (!table->slots[i].used)
            continue;
        slot = br_priority_slot(table->slots[i].key, capacity);
        while (grown[slot].used)
            slot = (slot + 1u) & (capacity - 1u);
        grown[slot] = table->slots[i];
    }
    free(table->slots);
    table->slots = grown;
    table->capacity = capacity;
    return 0;
}

/* The record for `key`, created at zero when `create`. A NULL return means
   the decision is not tracked - which the allocation reads the same way as
   "never measured", so a table that cannot grow leaves the historical
   behaviour in place instead of failing the measurement. */
static br_priority_record_t *br_priority_find(br_priority_table_t *table,
                                              uint64_t key, int create)
{
    size_t slot;

    if (!table->capacity && br_priority_grow(table) != 0)
        return NULL;
    if (create && (table->count + 1u) * 10u >= table->capacity * 7u)
    {
        if (br_priority_grow(table) != 0)
            return NULL;
    }
    slot = br_priority_slot(key, table->capacity);
    for (;;)
    {
        br_priority_record_t *record = &table->slots[slot];
        if (!record->used)
        {
            if (!create)
                return NULL;
            memset(record, 0, sizeof(*record));
            record->used = 1;
            record->key = key;
            table->count++;
            return record;
        }
        if (record->key == key)
            return record;
        slot = (slot + 1u) & (table->capacity - 1u);
    }
}

static void br_priority_table_free(br_priority_table_t *table)
{
    free(table->slots);
    table->slots = NULL;
    table->capacity = 0u;
    table->count = 0u;
}

/* The per-decision cap: the sampling config's own minimum for a decision in
   the lowest bucket, its maximum for one in the highest, interpolated
   between. The scale is the bucket index, so each step up the geometric
   score ladder buys the same share of the extra budget. A decision with no
   measurement behind it carries a zero gap, which the layer scores as
   unresolved and ranks in the top bucket - the cap is then the configured
   maximum, which is the historical behaviour. */
static uint32_t br_priority_cap(const pe_work_priority_config_t *resolved,
                                const pe_work_priority_item_t *item,
                                uint64_t epoch, uint32_t min_samples,
                                uint32_t max_samples)
{
    uint32_t bucket, top;

    if (max_samples <= min_samples)
        return max_samples;
    /* No clamp on the bucket: pe_work_priority_resolve refuses fewer than two
       of them, and pe_work_priority_bucket promises a result below `buckets`,
       so it is in [0, top] by contract rather than by luck. */
    top = resolved->buckets - 1u;
    bucket = pe_work_priority_bucket(resolved, item, epoch);
    return min_samples + (uint32_t)(((uint64_t)(max_samples - min_samples) *
                                     (uint64_t)bucket) / (uint64_t)top);
}

/* The layer's own statistics over the tracked infosets. This call site does
   not act on the ordering - it acts on the bucket, one decision at a time -
   so the snapshot is of the workload, taken through the layer's own routine
   so that its formatter and its percentiles mean what its guide says. */
static void br_priority_snapshot(const pe_work_priority_config_t *resolved,
                                 const br_priority_table_t *table,
                                 uint64_t epoch,
                                 pe_work_priority_stats_t *stats)
{
    pe_work_priority_item_t *items;
    size_t *order;
    size_t i, count = 0u;

    if (!stats || table->count == 0u)
        return;
    items = (pe_work_priority_item_t *)calloc(table->count, sizeof(*items));
    order = (size_t *)calloc(table->count, sizeof(*order));
    if (!items || !order)
    {
        free(items);
        free(order);
        return;
    }
    for (i = 0u; i < table->capacity; ++i)
    {
        const br_priority_record_t *record = &table->slots[i];
        pe_work_priority_item_t *item;
        if (!record->used)
            continue;
        item = &items[count++];
        item->best = record->gap;
        item->second_best = 0.0;
        item->best_stderr = record->best_stderr;
        item->second_stderr = record->runner_stderr;
        item->visits = record->visits;
        item->last_served = record->last_served;
        item->actions = record->actions;
    }
    (void)pe_work_priority_order(resolved, items, count, epoch, order, count,
                                 stats);
    free(order);
    free(items);
}

static double br_rollout(br_context_t *ctx, const void *state, uint16_t depth)
{
    const void *child;
    double value;
    if (!state || depth >= ctx->max_depth) return NAN;
    if (ctx->game->is_terminal(state, ctx->game->user))
    {
        ctx->terminal_evaluations++;
        return ctx->game->terminal_value(state, ctx->br_player, ctx->game->user);
    }
    if (ctx->game->acting_player(state, ctx->game->user) < 0)
    {
        child = sample_chance(ctx, state);
        value = br_rollout(ctx, child, (uint16_t)(depth + 1u));
        if (child && ctx->game->release_state)
            ctx->game->release_state(child, ctx->game->user);
        return value;
    }
    uint16_t actions = ctx->game->action_count(state, ctx->game->user);
    int actor = ctx->game->acting_player(state, ctx->game->user);
    if (actions == 0u || actions > PE_EXTERNAL_MAX_ACTIONS) return NAN;
    if (actor == (int)ctx->br_player && pe_br_sampling_enabled(&ctx->sampling))
    {
        br_action_sampler_t sampler;
        pe_br_decision_t decision;
        const pe_br_sampling_config_t *sampling = &ctx->sampling;
        pe_br_sampling_config_t scaled;
        br_priority_record_t *record = NULL;
        sampler.ctx = ctx;
        sampler.state = state;
        sampler.depth = depth;
        /* Issue #271: a decision the policy can rank samples up to its
           bucket's cap; one it cannot rank - never measured, or the record
           table could not grow - carries a zero gap, which the layer scores
           as unresolved and ranks in the top bucket, so it keeps the
           configured maximum. A FIFO policy never reaches this. */
        if (ctx->priority_on)
        {
            pe_work_priority_item_t item;
            uint64_t key = ctx->game->infoset_key(state, ctx->game->user);
            record = br_priority_find(&ctx->tracked, key, 1);
            memset(&item, 0, sizeof(item));
            if (record)
            {
                item.best = record->gap;
                item.second_best = 0.0;
                item.best_stderr = record->best_stderr;
                item.second_stderr = record->runner_stderr;
                item.visits = record->visits;
                item.last_served = record->last_served;
            }
            item.actions = actions;
            scaled = ctx->sampling;
            scaled.max_samples = br_priority_cap(
                &ctx->priority, &item, ctx->epoch,
                ctx->sampling.min_samples, ctx->sampling.max_samples);
            sampling = &scaled;
        }
        if (pe_br_resolve_decision(actions, br_action_sample, &sampler,
                                   sampling, &decision, ctx->stats) != 0)
            return NAN;
        if (record)
        {
            record->gap = decision.gap;
            record->best_stderr = decision.best_stderr;
            record->runner_stderr = decision.runner_stderr;
            record->actions = actions;
            record->visits++;
            record->last_served = ctx->epoch;
        }
        return decision.value;
    }
    if (actor == (int)ctx->br_player)
    {
        double best = -INFINITY;
        for (uint16_t a = 0u; a < actions; ++a)
        {
            double value = br_action_value(ctx, state, a, depth);
            if (!pe_finite_double(value)) return NAN;
            if (value > best) best = value;
        }
        return best;
    }
    int action = sample_action(ctx, state, actions);
    if (action < 0) return NAN;
    child = ctx->game->apply_action(state, (uint16_t)action, ctx->game->user);
    value = br_rollout(ctx, child, (uint16_t)(depth + 1u));
    if (child && ctx->game->release_state)
        ctx->game->release_state(child, ctx->game->user);
    return value;
}

pe_external_br_config_t pe_external_br_config_default(void)
{
    pe_external_br_config_t config;
    memset(&config, 0, sizeof(config));
    config.samples = 256u;
    config.max_depth = 128u;
    config.seed = 1u;
    config.mode = PE_BR_AUTO;
    /* Issue #274: the confidence-guided evaluation is the default, so that a
       bare sampled measurement does not report the upward-biased maximum of
       one draw per action. max_samples 0 is the explicit opt-out. */
    config.sampling.max_samples = PE_BR_SAMPLING_DEFAULT_MAX_SAMPLES;
    /* max_br_nodes and max_br_time_ms stay zero. */
    return config;
}

/* ------------------------------------------------------------------ *
 * Issue #233: exact best response
 * ------------------------------------------------------------------ */

/* AUTO budgets when the caller configures none: conservative on purpose, so
   an accidental AUTO on a huge game degrades to sampling instead of hanging
   an exhaustive traversal in front of a desktop user. */
#define PE_BR_AUTO_MAX_NODES_DEFAULT 1000000ull
#define PE_BR_AUTO_TIME_MS_DEFAULT 5000ull

/* Wall-time checks are a syscall; do them once per this many states. */
#define PE_BR_TIME_CHECK_INTERVAL 64u

typedef struct {
    const pe_external_game_t *game;
    uint8_t br_player;
    uint16_t max_depth;
    int validate_infoset_depth;
    uint64_t max_nodes;
    uint64_t max_time_ms;
    uint64_t nodes;
    long long deadline_ms; /* absolute monotonic deadline, ms; <0 = none */
    int budget_exceeded;
    int chance_not_enumerable;
    int next_time_check;
} exact_context_t;

static long long now_ms(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return -1;
    return (long long)ts.tv_sec * 1000ll + ts.tv_nsec / 1000000ll;
}

static int exact_check_time(exact_context_t *ctx, int force)
{
    if (ctx->deadline_ms < 0) return 0;
    if (!force && ++ctx->next_time_check < (int)PE_BR_TIME_CHECK_INTERVAL)
        return 0;
    ctx->next_time_check = 0;
    if (now_ms() > ctx->deadline_ms)
    {
        ctx->budget_exceeded = 1;
        return 1;
    }
    return 0;
}

/* Returns non-zero when the traversal must abort with PE_BR_ERR_BUDGET. */
static int exact_charge(exact_context_t *ctx)
{
    if (ctx->budget_exceeded) return 1;
    ++ctx->nodes;
    if (ctx->max_nodes && ctx->nodes > ctx->max_nodes)
    {
        ctx->budget_exceeded = 1;
        return 1;
    }
    if (exact_check_time(ctx, 0)) return 1;
    return 0;
}

typedef struct {
    const void *state;
    uint16_t depth;
    int actor;
    uint16_t actions;
    uint32_t child_count;
    uint32_t *children;
    const void **child_states;
    uint64_t infoset_key;
    int terminal;
} exact_node_t;

typedef struct {
    exact_node_t *nodes;
    size_t count;
    size_t capacity;
    uint16_t max_depth;
    struct exact_infoset_depth *infoset_depths;
    size_t infoset_depth_capacity;
    size_t infoset_depth_count;
    int infoset_depth_error;
} exact_tree_t;

typedef struct exact_infoset_depth {
    uint64_t key;
    uint16_t min_depth;
    uint16_t max_depth;
    unsigned char used;
} exact_infoset_depth_t;

static size_t exact_infoset_hash(uint64_t key)
{
    key ^= key >> 30;
    key *= UINT64_C(0xbf58476d1ce4e5b9);
    key ^= key >> 27;
    key *= UINT64_C(0x94d049bb133111eb);
    return (size_t)(key ^ (key >> 31));
}

static int exact_infoset_depth_reserve(exact_tree_t *tree, size_t needed)
{
    size_t old_capacity = tree->infoset_depth_capacity;
    size_t capacity = old_capacity ? old_capacity : 256u;
    exact_infoset_depth_t *entries;
    size_t i;

    while (needed * 10u >= capacity * 7u)
    {
        if (capacity > SIZE_MAX / 2u) return -1;
        capacity *= 2u;
    }
    if (capacity == old_capacity) return 0;
    entries = (exact_infoset_depth_t *)calloc(capacity, sizeof(*entries));
    if (!entries) return -1;
    for (i = 0u; i < old_capacity; ++i)
        if (tree->infoset_depths[i].used)
        {
            size_t slot = exact_infoset_hash(
                tree->infoset_depths[i].key) & (capacity - 1u);
            while (entries[slot].used)
                slot = (slot + 1u) & (capacity - 1u);
            entries[slot] = tree->infoset_depths[i];
        }
    free(tree->infoset_depths);
    tree->infoset_depths = entries;
    tree->infoset_depth_capacity = capacity;
    return 0;
}

static int exact_record_infoset_depth(exact_tree_t *tree, uint64_t key,
                                      uint16_t depth)
{
    size_t slot;
    if (exact_infoset_depth_reserve(tree, tree->infoset_depth_count + 1u) != 0)
        return -1;
    slot = exact_infoset_hash(key) & (tree->infoset_depth_capacity - 1u);
    while (tree->infoset_depths[slot].used)
    {
        exact_infoset_depth_t *entry = &tree->infoset_depths[slot];
        if (entry->key == key)
        {
            if (entry->min_depth != depth || entry->max_depth != depth)
                tree->infoset_depth_error = 1;
            if (depth < entry->min_depth) entry->min_depth = depth;
            if (depth > entry->max_depth) entry->max_depth = depth;
            return 0;
        }
        slot = (slot + 1u) & (tree->infoset_depth_capacity - 1u);
    }
    tree->infoset_depths[slot].used = 1u;
    tree->infoset_depths[slot].key = key;
    tree->infoset_depths[slot].min_depth = depth;
    tree->infoset_depths[slot].max_depth = depth;
    ++tree->infoset_depth_count;
    return 0;
}

/* Behavioral probability of one action at an opponent (or policy) state. */
static int exact_action_probability(exact_context_t *ctx, const void *state,
                                    uint16_t actions, uint16_t action,
                                    double *out_p)
{
    double p;
    uint64_t key = 0u;
    if (!ctx->game->action_probability)
    {
        *out_p = 1.0 / (double)actions;
        return 0;
    }
    if (ctx->game->infoset_key)
        key = ctx->game->infoset_key(state, ctx->game->user);
    p = ctx->game->action_probability(state, key, action, ctx->game->user);
    if (!pe_finite_double(p) || p < 0.0) return -1;
    *out_p = p;
    return 0;
}

static void exact_tree_destroy(exact_tree_t *tree, const pe_external_game_t *game)
{
    size_t i;
    if (!tree) return;
    for (i = 0u; i < tree->count; ++i)
    {
        exact_node_t *node = &tree->nodes[i];
        uint32_t c;
        if (game->release_state && node->child_states)
            for (c = 0u; c < node->child_count; ++c)
                if (node->child_states[c])
                    game->release_state(node->child_states[c], game->user);
        free(node->children);
        free((void *)node->child_states);
    }
    free(tree->nodes);
    free(tree->infoset_depths);
    memset(tree, 0, sizeof(*tree));
}

static int exact_tree_reserve(exact_tree_t *tree, size_t needed)
{
    size_t capacity;
    exact_node_t *nodes;
    if (needed <= tree->capacity) return 0;
    capacity = tree->capacity ? tree->capacity * 2u : 256u;
    while (capacity < needed)
    {
        if (capacity > SIZE_MAX / 2u) return -1;
        capacity *= 2u;
    }
    nodes = (exact_node_t *)realloc(tree->nodes,
                                    capacity * sizeof(*tree->nodes));
    if (!nodes) return -1;
    memset(nodes + tree->capacity, 0,
           (capacity - tree->capacity) * sizeof(*tree->nodes));
    tree->nodes = nodes;
    tree->capacity = capacity;
    return 0;
}

static int exact_tree_build(exact_context_t *ctx, exact_tree_t *tree,
                            const void *state, uint16_t depth,
                            uint32_t *out_index)
{
    exact_node_t *node;
    uint32_t index;
    uint32_t c;

    if (!state || depth >= ctx->max_depth || exact_charge(ctx)) return -1;
    if (tree->count >= UINT32_MAX ||
        exact_tree_reserve(tree, tree->count + 1u) != 0)
        return -1;
    index = (uint32_t)tree->count++;
    node = &tree->nodes[index];
    node->state = state;
    node->depth = depth;
    if (depth > tree->max_depth) tree->max_depth = depth;
    node->terminal = ctx->game->is_terminal(state, ctx->game->user);
    if (node->terminal)
    {
        *out_index = index;
        return 0;
    }
    node->actor = ctx->game->acting_player(state, ctx->game->user);
    if (node->actor < -1 || node->actor >= (int)ctx->game->player_count)
        return -1;
    if (node->actor < 0)
    {
        uint32_t outcomes;
        uint32_t child_count;
        uint32_t *children;
        const void **child_states;
        if (!ctx->game->chance_outcome_count || !ctx->game->apply_chance)
        {
            ctx->chance_not_enumerable = 1;
            return -1;
        }
        outcomes = ctx->game->chance_outcome_count(state, ctx->game->user);
        if (outcomes == 0u)
            return -1;
        if (ctx->max_nodes &&
            (uint64_t)outcomes > ctx->max_nodes - ctx->nodes)
        {
            ctx->budget_exceeded = 1;
            return -1;
        }
        node->child_count = outcomes;
        child_count = node->child_count;
        node->children = (uint32_t *)calloc(outcomes, sizeof(uint32_t));
        node->child_states = (const void **)calloc(outcomes,
                                                   sizeof(const void *));
        if (!node->children || !node->child_states) return -1;
        children = node->children;
        child_states = node->child_states;
        for (c = 0u; c < child_count; ++c)
        {
            child_states[c] = ctx->game->apply_chance(
                state, (int)c, ctx->game->user);
            if (!child_states[c] || exact_tree_build(
                    ctx, tree, child_states[c], (uint16_t)(depth + 1u),
                    &children[c]) != 0)
                return -1;
        }
    }
    else
    {
        uint32_t *children;
        const void **child_states;
        uint32_t child_count;
        node->actions = ctx->game->action_count(state, ctx->game->user);
        if (node->actions == 0u || node->actions > PE_EXTERNAL_MAX_ACTIONS)
            return -1;
        node->child_count = node->actions;
        child_count = node->child_count;
        if (ctx->max_nodes &&
            (uint64_t)child_count > ctx->max_nodes - ctx->nodes)
        {
            ctx->budget_exceeded = 1;
            return -1;
        }
        node->children = (uint32_t *)calloc(node->child_count,
                                            sizeof(uint32_t));
        node->child_states = (const void **)calloc(node->child_count,
                                                   sizeof(const void *));
        if (!node->children || !node->child_states) return -1;
        children = node->children;
        child_states = node->child_states;
        if (ctx->game->infoset_key)
            node->infoset_key = ctx->game->infoset_key(state,
                                                       ctx->game->user);
        if (ctx->validate_infoset_depth && ctx->game->infoset_key &&
            node->actor == (int)ctx->br_player &&
            exact_record_infoset_depth(tree, node->infoset_key, depth) != 0)
            return -1;
        for (c = 0u; c < child_count; ++c)
        {
            child_states[c] = ctx->game->apply_action(
                state, (uint16_t)c, ctx->game->user);
            if (!child_states[c] || exact_tree_build(
                    ctx, tree, child_states[c], (uint16_t)(depth + 1u),
                    &children[c]) != 0)
                return -1;
        }
    }
    *out_index = index;
    return 0;
}

static int exact_policy_values(exact_context_t *ctx, const exact_tree_t *tree,
                               double *values)
{
    size_t i;
    for (i = tree->count; i-- > 0u;)
    {
        if (exact_check_time(ctx, 0)) return -1;
        const exact_node_t *node = &tree->nodes[i];
        double total = 0.0;
        uint32_t c;
        if (node->terminal)
            values[i] = ctx->game->terminal_value(node->state,
                                                   ctx->br_player,
                                                   ctx->game->user);
        else if (node->actor < 0)
        {
            for (c = 0u; c < node->child_count; ++c)
            {
                if (exact_check_time(ctx, 0)) return -1;
                total += values[node->children[c]];
            }
            values[i] = total / (double)node->child_count;
        }
        else
        {
            for (c = 0u; c < node->child_count; ++c)
            {
                if (exact_check_time(ctx, 0)) return -1;
                double p;
                if (exact_action_probability(ctx, node->state, node->actions,
                                              (uint16_t)c, &p) != 0)
                    return -1;
                total += p * values[node->children[c]];
            }
            values[i] = total;
        }
    }
    if (exact_check_time(ctx, 1)) return -1;
    return pe_finite_double(values[0]) ? 0 : -1;
}

static int exact_reach_values(exact_context_t *ctx, const exact_tree_t *tree,
                              double *reach)
{
    size_t i;
    reach[0] = 1.0;
    for (i = 0u; i < tree->count; ++i)
    {
        if (exact_check_time(ctx, 0)) return -1;
        const exact_node_t *node = &tree->nodes[i];
        uint32_t c;
        if (node->terminal) continue;
        if (node->actor < 0)
        {
            double p = 1.0 / (double)node->child_count;
            for (c = 0u; c < node->child_count; ++c)
            {
                if (exact_check_time(ctx, 0)) return -1;
                reach[node->children[c]] = reach[i] * p;
            }
        }
        else
        {
            for (c = 0u; c < node->child_count; ++c)
            {
                if (exact_check_time(ctx, 0)) return -1;
                double p = 1.0;
                if (node->actor != (int)ctx->br_player &&
                    exact_action_probability(ctx, node->state, node->actions,
                                              (uint16_t)c, &p) != 0)
                    return -1;
                reach[node->children[c]] = reach[i] * p;
            }
        }
    }
    return 0;
}

static int exact_realization_reach_values(
    exact_context_t *ctx, const exact_tree_t *tree, uint32_t root_index,
    pe_external_chance_probability_fn chance_probability, void *chance_user,
    pe_external_reach_observer_fn observer, void *observer_user,
    double *reach, pe_external_reach_result_t *out)
{
    const double probability_tolerance = 1e-9;
    size_t i;

    reach[root_index] = 1.0;
    for (i = 0u; i < tree->count; ++i)
    {
        const exact_node_t *node = &tree->nodes[i];
        uint32_t child;
        if (exact_check_time(ctx, 0))
            return PE_BR_ERR_BUDGET;
        if (node->terminal)
            continue;
        if (node->actor < 0)
        {
            double probability_sum = 0.0;
            double *probabilities = (double *)calloc(
                node->child_count, sizeof(*probabilities));
            if (!probabilities)
                return PE_BR_ERR_TRAVERSAL;
            for (child = 0u; child < node->child_count; ++child)
            {
                if (exact_check_time(ctx, 0))
                {
                    free(probabilities);
                    return PE_BR_ERR_BUDGET;
                }
                probabilities[child] = chance_probability
                    ? chance_probability(node->state, child, chance_user)
                    : 1.0 / (double)node->child_count;
                if (!pe_finite_double(probabilities[child]) ||
                    probabilities[child] < 0.0)
                {
                    free(probabilities);
                    return PE_BR_ERR_TRAVERSAL;
                }
                probability_sum += probabilities[child];
            }
            if (!pe_finite_double(probability_sum) ||
                fabs(probability_sum - 1.0) > probability_tolerance)
            {
                free(probabilities);
                return PE_BR_ERR_TRAVERSAL;
            }
            for (child = 0u; child < node->child_count; ++child)
            {
                if (exact_check_time(ctx, 0))
                {
                    free(probabilities);
                    return PE_BR_ERR_BUDGET;
                }
                double child_reach = reach[i] * probabilities[child];
                if (!pe_finite_double(child_reach) || child_reach < 0.0)
                {
                    free(probabilities);
                    return PE_BR_ERR_TRAVERSAL;
                }
                reach[node->children[child]] = child_reach;
            }
            free(probabilities);
            continue;
        }

        {
            double probabilities[PE_EXTERNAL_MAX_ACTIONS];
            double probability_sum = 0.0;
            for (child = 0u; child < node->child_count; ++child)
            {
                if (exact_action_probability(
                        ctx, node->state, node->actions, (uint16_t)child,
                        &probabilities[child]) != 0 ||
                    probabilities[child] > 1.0)
                    return PE_BR_ERR_TRAVERSAL;
                probability_sum += probabilities[child];
            }
            if (!pe_finite_double(probability_sum) ||
                fabs(probability_sum - 1.0) > probability_tolerance)
                return PE_BR_ERR_TRAVERSAL;

            ++out->decision_nodes;
            if (!(reach[i] > 0.0))
                ++out->zero_reach_decision_nodes;
            if (observer && observer(
                    node->state, node->infoset_key, (uint8_t)node->actor,
                    node->actions, probabilities, reach[i], observer_user) != 0)
                return PE_BR_ERR_OBSERVER;

            for (child = 0u; child < node->child_count; ++child)
            {
                double child_reach = reach[i] * probabilities[child];
                if (!pe_finite_double(child_reach) || child_reach < 0.0)
                    return PE_BR_ERR_TRAVERSAL;
                reach[node->children[child]] = child_reach;
            }
        }
    }
    if (exact_check_time(ctx, 1))
        return PE_BR_ERR_BUDGET;
    return PE_BR_OK;
}

/* Solve information sets from the leaves upward.  Maximising independently
   at each history would allow the BR player to see hidden information, so
   all occurrences of an information set vote on one action using their
   counterfactual reach. */
static int exact_best_response_values(exact_context_t *ctx,
                                      const exact_tree_t *tree,
                                      double *values)
{
    double *reach = (double *)calloc(tree->count, sizeof(*reach));
    unsigned char *processed = (unsigned char *)calloc(tree->count, 1u);
    int depth;
    size_t i;
    if (!reach || !processed)
    {
        free(reach);
        free(processed);
        return -1;
    }
    if (exact_reach_values(ctx, tree, reach) != 0)
    {
        free(reach);
        free(processed);
        return -1;
    }
    for (i = 0u; i < tree->count; ++i)
    {
        if (exact_check_time(ctx, 0))
        {
            free(reach);
            free(processed);
            return -1;
        }
        if (tree->nodes[i].terminal)
            values[i] = ctx->game->terminal_value(tree->nodes[i].state,
                                                   ctx->br_player,
                                                   ctx->game->user);
    }

    for (depth = (int)tree->max_depth; depth >= 0; --depth)
    {
        for (i = 0u; i < tree->count; ++i)
        {
            if (exact_check_time(ctx, 0))
            {
                free(reach);
                free(processed);
                return -1;
            }
            const exact_node_t *node = &tree->nodes[i];
            double total = 0.0;
            uint32_t c;
            if ((int)node->depth != depth || node->terminal ||
                node->actor == (int)ctx->br_player)
                continue;
            if (node->actor < 0)
            {
                for (c = 0u; c < node->child_count; ++c)
                {
                    if (exact_check_time(ctx, 0))
                    {
                        free(reach);
                        free(processed);
                        return -1;
                    }
                    total += values[node->children[c]];
                }
                values[i] = total / (double)node->child_count;
            }
            else
            {
                for (c = 0u; c < node->child_count; ++c)
                {
                    if (exact_check_time(ctx, 0))
                    {
                        free(reach);
                        free(processed);
                        return -1;
                    }
                    double p;
                    if (exact_action_probability(ctx, node->state,
                                                  node->actions,
                                                  (uint16_t)c, &p) != 0)
                    {
                        free(reach);
                        free(processed);
                        return -1;
                    }
                    total += p * values[node->children[c]];
                }
                values[i] = total;
            }
        }

        for (i = 0u; i < tree->count; ++i)
        {
            if (exact_check_time(ctx, 0))
            {
                free(reach);
                free(processed);
                return -1;
            }
            const exact_node_t *node = &tree->nodes[i];
            double scores[PE_EXTERNAL_MAX_ACTIONS] = {0.0};
            uint64_t key;
            uint16_t actions;
            uint16_t best = 0u;
            size_t j;
            uint32_t c;
            if ((int)node->depth != depth || node->terminal ||
                node->actor != (int)ctx->br_player || processed[i])
                continue;
            key = ctx->game->infoset_key ? node->infoset_key : (uint64_t)i;
            actions = node->actions;
            for (j = i; j < tree->count; ++j)
            {
                if (exact_check_time(ctx, 0))
                {
                    free(reach);
                    free(processed);
                    return -1;
                }
                const exact_node_t *member = &tree->nodes[j];
                uint64_t member_key = ctx->game->infoset_key
                    ? member->infoset_key : (uint64_t)j;
                if ((int)member->depth != depth || member->terminal ||
                    member->actor != (int)ctx->br_player ||
                    member_key != key)
                    continue;
                if (member->actions != actions)
                {
                    free(reach);
                    free(processed);
                    return -1;
                }
                processed[j] = 1u;
                for (c = 0u; c < actions; ++c)
                {
                    if (exact_check_time(ctx, 0))
                    {
                        free(reach);
                        free(processed);
                        return -1;
                    }
                    scores[c] += reach[j] * values[member->children[c]];
                }
            }
            for (c = 1u; c < actions; ++c)
                if (scores[c] > scores[best]) best = (uint16_t)c;
            for (j = i; j < tree->count; ++j)
            {
                if (exact_check_time(ctx, 0))
                {
                    free(reach);
                    free(processed);
                    return -1;
                }
                const exact_node_t *member = &tree->nodes[j];
                uint64_t member_key = ctx->game->infoset_key
                    ? member->infoset_key : (uint64_t)j;
                if ((int)member->depth == depth && !member->terminal &&
                    member->actor == (int)ctx->br_player &&
                    member_key == key)
                    values[j] = values[member->children[best]];
            }
        }
        for (i = 0u; i < tree->count; ++i)
        {
            if (exact_check_time(ctx, 0))
            {
                free(reach);
                free(processed);
                return -1;
            }
            if ((int)tree->nodes[i].depth == depth &&
                !pe_finite_double(values[i]))
            {
                free(reach);
                free(processed);
                return -1;
            }
        }
    }
    if (exact_check_time(ctx, 1))
    {
        free(reach);
        free(processed);
        return -1;
    }
    free(reach);
    free(processed);
    return pe_finite_double(values[0]) ? 0 : -1;
}

int pe_external_best_response_exact(const pe_external_game_t *game,
                                    uint8_t br_player,
                                    const pe_external_br_config_t *config,
                                    pe_external_br_result_t *out)
{
    exact_context_t ctx;
    exact_tree_t tree;
    double *policy_values;
    double *br_values;
    long long start;
    double policy;
    double br;
    uint32_t root_index;
    int rc;

    if (!game || !out || !game->root || !game->is_terminal ||
        !game->acting_player || !game->action_count || !game->apply_action ||
        !game->terminal_value || br_player >= game->player_count)
        return PE_BR_ERR_INVALID;
    if (!config) return PE_BR_ERR_INVALID;
    if (config->max_depth == 0u) return PE_BR_ERR_INVALID;
    memset(out, 0, sizeof(*out));
    memset(&ctx, 0, sizeof(ctx));
    memset(&tree, 0, sizeof(tree));
    ctx.game = game;
    ctx.br_player = br_player;
    ctx.validate_infoset_depth = 1;
    ctx.max_depth = config->max_depth;
    ctx.max_nodes = config->max_br_nodes;
    ctx.max_time_ms = config->max_br_time_ms;
    if (ctx.max_time_ms)
    {
        start = now_ms();
        if (start < 0) return PE_BR_ERR_INVALID;
        ctx.deadline_ms = start + (long long)ctx.max_time_ms;
    }
    else
    {
        ctx.deadline_ms = -1;
    }

    rc = exact_tree_build(&ctx, &tree, game->root, 0u, &root_index);
    if (rc != 0)
    {
        int infoset_depth_error = tree.infoset_depth_error;
        exact_tree_destroy(&tree, game);
        return infoset_depth_error ? PE_BR_ERR_INFOSET_DEPTH
             : ctx.budget_exceeded ? PE_BR_ERR_BUDGET
             : ctx.chance_not_enumerable ? PE_BR_ERR_CHANCE_NOT_ENUMERABLE
             : PE_BR_ERR_TRAVERSAL;
    }
    (void)root_index;
    if (tree.infoset_depth_error)
    {
        exact_tree_destroy(&tree, game);
        return PE_BR_ERR_INFOSET_DEPTH;
    }
    policy_values = (double *)calloc(tree.count, sizeof(*policy_values));
    br_values = (double *)calloc(tree.count, sizeof(*br_values));
    if (!policy_values || !br_values)
    {
        free(policy_values);
        free(br_values);
        exact_tree_destroy(&tree, game);
        return PE_BR_ERR_TRAVERSAL;
    }
    if (exact_policy_values(&ctx, &tree, policy_values) != 0 ||
        exact_best_response_values(&ctx, &tree, br_values) != 0)
    {
        free(policy_values);
        free(br_values);
        exact_tree_destroy(&tree, game);
        return ctx.budget_exceeded ? PE_BR_ERR_BUDGET : PE_BR_ERR_TRAVERSAL;
    }
    policy = policy_values[0];
    br = br_values[0];

    out->policy_value = policy;
    out->br_value = br;
    out->br_gap = br - policy;
    if (out->br_gap < 0.0) out->br_gap = 0.0;
    out->nodes_visited = tree.count;
    out->mode = PE_BR_EXACT;
    out->guarantee = game->player_count == 2u
        ? PE_GUARANTEE_NASH
        : PE_GUARANTEE_NO_REGRET_ONLY;
    free(policy_values);
    free(br_values);
    exact_tree_destroy(&tree, game);
    return PE_BR_OK;
}

int pe_external_realization_reach_weighted_exact(
    const pe_external_game_t *game, const pe_external_br_config_t *config,
    pe_external_chance_probability_fn chance_probability, void *chance_user,
    pe_external_reach_observer_fn observer, void *observer_user,
    pe_external_reach_result_t *out)
{
    exact_context_t ctx;
    exact_tree_t tree;
    pe_external_reach_result_t result = {0};
    double *reach;
    long long start;
    uint32_t root_index;
    int rc;

    if (!game || !out || !config || !game->root || game->player_count == 0u ||
        !game->is_terminal || !game->acting_player || !game->action_count ||
        !game->apply_action || config->max_depth == 0u)
        return PE_BR_ERR_INVALID;
    memset(out, 0, sizeof(*out));
    if (!game->action_probability)
        return PE_BR_ERR_POLICY_NOT_PROVIDED;
    memset(&ctx, 0, sizeof(ctx));
    memset(&tree, 0, sizeof(tree));
    ctx.game = game;
    ctx.br_player = UINT8_MAX;
    ctx.max_depth = config->max_depth;
    ctx.max_nodes = config->max_br_nodes;
    ctx.max_time_ms = config->max_br_time_ms;
    if (ctx.max_time_ms)
    {
        start = now_ms();
        if (start < 0) return PE_BR_ERR_INVALID;
        ctx.deadline_ms = start + (long long)ctx.max_time_ms;
    }
    else
        ctx.deadline_ms = -1;

    rc = exact_tree_build(&ctx, &tree, game->root, 0u, &root_index);
    if (rc != 0)
    {
        int status = ctx.chance_not_enumerable
            ? PE_BR_ERR_CHANCE_NOT_ENUMERABLE
            : ctx.budget_exceeded ? PE_BR_ERR_BUDGET : PE_BR_ERR_TRAVERSAL;
        exact_tree_destroy(&tree, game);
        return status;
    }
    if (tree.count > SIZE_MAX / sizeof(*reach))
    {
        exact_tree_destroy(&tree, game);
        return PE_BR_ERR_TRAVERSAL;
    }
    reach = (double *)calloc(tree.count, sizeof(*reach));
    if (!reach)
    {
        exact_tree_destroy(&tree, game);
        return PE_BR_ERR_TRAVERSAL;
    }
    rc = exact_realization_reach_values(
        &ctx, &tree, root_index, chance_probability, chance_user, observer,
        observer_user, reach, &result);
    free(reach);
    if (rc == PE_BR_OK)
    {
        result.nodes_visited = tree.count;
        *out = result;
    }
    exact_tree_destroy(&tree, game);
    return rc;
}

int pe_external_realization_reach_exact(
    const pe_external_game_t *game, const pe_external_br_config_t *config,
    pe_external_reach_observer_fn observer, void *observer_user,
    pe_external_reach_result_t *out)
{
    return pe_external_realization_reach_weighted_exact(
        game, config, NULL, NULL, observer, observer_user, out);
}

typedef struct {
    uint64_t key;
    double reach;
    uint8_t actor;
    uint16_t action_count;
    int used;
} realization_reach_entry_t;

typedef struct {
    realization_reach_entry_t *entries;
    size_t capacity;
    size_t count;
    size_t max_entries;
    int error;
} realization_reach_map_t;

static size_t realization_reach_hash(uint64_t key)
{
    key ^= key >> 30;
    key *= UINT64_C(0xbf58476d1ce4e5b9);
    key ^= key >> 27;
    key *= UINT64_C(0x94d049bb133111eb);
    key ^= key >> 31;
    return (size_t)key;
}

static int realization_reach_map_grow(realization_reach_map_t *map)
{
    realization_reach_entry_t *old_entries = map->entries;
    size_t old_capacity = map->capacity;
    size_t capacity = old_capacity ? old_capacity * 2u : 16u;
    realization_reach_entry_t *entries;

    if (capacity < old_capacity || capacity > SIZE_MAX / sizeof(*entries))
        return -1;
    entries = (realization_reach_entry_t *)calloc(capacity, sizeof(*entries));
    if (!entries)
        return -1;
    map->entries = entries;
    map->capacity = capacity;
    for (size_t i = 0u; i < old_capacity; ++i)
    {
        size_t slot;
        if (!old_entries[i].used)
            continue;
        slot = realization_reach_hash(old_entries[i].key) & (capacity - 1u);
        while (entries[slot].used)
            slot = (slot + 1u) & (capacity - 1u);
        entries[slot] = old_entries[i];
    }
    free(old_entries);
    return 0;
}

static int collect_realization_reach_by_infoset(
    const void *state, uint64_t key, uint8_t actor, uint16_t action_count,
    const double *action_probabilities, double reach, void *user)
{
    realization_reach_map_t *map = (realization_reach_map_t *)user;
    size_t slot;
    (void)state;
    (void)action_probabilities;

    if (!map || action_count == 0u || !isfinite(reach) || reach < 0.0)
    {
        if (map) map->error = PE_BR_ERR_TRAVERSAL;
        return -1;
    }
    if (map->capacity == 0u && realization_reach_map_grow(map) != 0)
    {
        map->error = PE_BR_ERR_TRAVERSAL;
        return -1;
    }

    slot = realization_reach_hash(key) & (map->capacity - 1u);
    while (map->entries[slot].used)
    {
        realization_reach_entry_t *entry = &map->entries[slot];
        if (entry->key == key)
        {
            if (entry->actor != actor || entry->action_count != action_count ||
                !isfinite(entry->reach + reach))
            {
                map->error = PE_BR_ERR_TRAVERSAL;
                return -1;
            }
            entry->reach += reach;
            return 0;
        }
        slot = (slot + 1u) & (map->capacity - 1u);
    }
    if (map->count >= map->max_entries)
    {
        map->error = PE_BR_ERR_BUDGET;
        return -1;
    }
    if (map->count + 1u >= map->capacity - map->capacity / 3u)
    {
        if (realization_reach_map_grow(map) != 0)
        {
            map->error = PE_BR_ERR_TRAVERSAL;
            return -1;
        }
        slot = realization_reach_hash(key) & (map->capacity - 1u);
    }
    while (map->entries[slot].used)
    {
        slot = (slot + 1u) & (map->capacity - 1u);
    }
    map->entries[slot].key = key;
    map->entries[slot].actor = actor;
    map->entries[slot].action_count = action_count;
    map->entries[slot].reach = reach;
    map->entries[slot].used = 1;
    ++map->count;
    return 0;
}

static int compare_realization_reach_entries(const void *left, const void *right)
{
    const realization_reach_entry_t *a =
        (const realization_reach_entry_t *)left;
    const realization_reach_entry_t *b =
        (const realization_reach_entry_t *)right;
    if (a->used != b->used)
        return a->used ? -1 : 1;
    if (!a->used || a->key == b->key)
        return 0;
    return a->key < b->key ? -1 : 1;
}

int pe_external_realization_reach_by_infoset_weighted_exact(
    const pe_external_game_t *game, const pe_external_br_config_t *config,
    pe_external_chance_probability_fn chance_probability, void *chance_user,
    pe_external_infoset_reach_observer_fn observer, void *observer_user,
    pe_external_reach_result_t *out)
{
    realization_reach_map_t map = {0};
    pe_external_reach_result_t result = {0};
    int rc;

    if (!game || !config || !observer || !out || config->max_br_nodes == 0u)
        return PE_BR_ERR_INVALID;
    memset(out, 0, sizeof(*out));
    map.max_entries = config->max_br_nodes;
    rc = pe_external_realization_reach_weighted_exact(
        game, config, chance_probability, chance_user,
        collect_realization_reach_by_infoset, &map, &result);
    if (rc == PE_BR_ERR_OBSERVER && map.error != 0)
        rc = map.error;
    if (rc == PE_BR_OK)
    {
        qsort(map.entries, map.capacity, sizeof(*map.entries),
              compare_realization_reach_entries);
        for (size_t i = 0u; i < map.count; ++i)
        {
            const realization_reach_entry_t *entry = &map.entries[i];
            if (entry->used && observer(entry->key, entry->actor,
                                        entry->action_count, entry->reach,
                                        observer_user) != 0)
            {
                rc = PE_BR_ERR_OBSERVER;
                break;
            }
        }
    }
    free(map.entries);
    if (rc == PE_BR_OK)
        *out = result;
    return rc;
}

int pe_external_realization_reach_by_infoset_exact(
    const pe_external_game_t *game, const pe_external_br_config_t *config,
    pe_external_infoset_reach_observer_fn observer, void *observer_user,
    pe_external_reach_result_t *out)
{
    return pe_external_realization_reach_by_infoset_weighted_exact(
        game, config, NULL, NULL, observer, observer_user, out);
}

/* ------------------------------------------------------------------ *
 * Issue #233: mode dispatch (AUTO / EXACT / SAMPLED)
 * ------------------------------------------------------------------ */

const char *pe_br_mode_name(pe_br_mode_t mode)
{
    switch (mode)
    {
    case PE_BR_EXACT:   return "exact";
    case PE_BR_SAMPLED: return "sampled";
    case PE_BR_AUTO:    return "auto";
    default:            return "auto";
    }
}

int pe_external_best_response(const pe_external_game_t *game,
                              uint8_t br_player,
                              const pe_external_br_config_t *config,
                              pe_external_br_result_t *out)
{
    pe_external_br_config_t defaults = pe_external_br_config_default();
    pe_external_br_config_t effective;
    int exact_status;

    if (!config) config = &defaults;
    switch (config->mode)
    {
    case PE_BR_SAMPLED:
        return pe_external_best_response_sampled(game, br_player, config, out);
    case PE_BR_EXACT:
        return pe_external_best_response_exact(game, br_player, config, out);
    case PE_BR_AUTO:
    default:
        break;
    }

    /* AUTO: try exact under the configured budget, with conservative
       defaults when none was given. */
    effective = *config;
    if (!effective.max_br_nodes)
        effective.max_br_nodes = PE_BR_AUTO_MAX_NODES_DEFAULT;
    if (!effective.max_br_time_ms)
        effective.max_br_time_ms = PE_BR_AUTO_TIME_MS_DEFAULT;
    effective.mode = PE_BR_EXACT;
    exact_status = pe_external_best_response_exact(game, br_player, &effective,
                                                   out);
    if (exact_status == PE_BR_OK) return PE_BR_OK;

    /* AUTO may fall back, but never silently: the result records the sampled
       mode and the empirical guarantee, so nothing downstream can mistake it
       for an exact measurement. Budget refusals and non-enumerable chance are
       the expected reasons; anything else is a hard game error. */
    if (exact_status != PE_BR_ERR_BUDGET &&
        exact_status != PE_BR_ERR_CHANCE_NOT_ENUMERABLE &&
        exact_status != PE_BR_ERR_INFOSET_DEPTH)
        return exact_status;
    {
        int sampled_status;
        pe_external_br_result_t sampled_out;
        effective.mode = PE_BR_SAMPLED;
        sampled_status = pe_external_best_response_sampled(
            game, br_player, &effective, &sampled_out);
        if (sampled_status != PE_BR_OK) return sampled_status;
        if (out) *out = sampled_out;
    }
    return PE_BR_OK;
}

int pe_external_best_response_sampled(const pe_external_game_t *game,
                                      uint8_t br_player,
                                      const pe_external_br_config_t *config,
                                      pe_external_br_result_t *out)
{
    pe_external_br_config_t defaults = pe_external_br_config_default();
    br_context_t ctx;
    double policy = 0.0;
    double br = 0.0;
    uint32_t samples;
    if (!game || !out || !game->root || !game->is_terminal || !game->acting_player ||
        !game->action_count || !game->apply_action || !game->terminal_value ||
        br_player >= game->player_count) return -1;
    if (!game->sample_chance_child &&
        !( (game->sample_chance || game->sample_chance_with_user) && game->apply_chance) &&
        game->acting_player(game->root, game->user) < 0) return -1;
    if (!config) config = &defaults;
    samples = config->samples ? config->samples : defaults.samples;
    if (config->max_depth == 0u) return -1;
    memset(out, 0, sizeof(*out));
    memset(&ctx, 0, sizeof(ctx));
    ctx.game = game; ctx.br_player = br_player; ctx.max_depth = config->max_depth;
    if (pe_br_sampling_resolve(&config->sampling, &ctx.sampling) != 0) return -1;
    if (pe_work_priority_resolve(&config->priority, &ctx.priority) != 0) return -1;
    /* The policy only applies where it can change something: the
       confidence-guided evaluation has to be on, and the policy has to rank
       decisions rather than return them in input order. */
    ctx.priority_on = pe_br_sampling_enabled(&ctx.sampling) &&
                      ctx.priority.policy != PE_WORK_SCHED_FIFO;
    /* The allocation reads each infoset's own previous measurement, so a game
       that cannot name its infosets cannot be prioritised. Refused rather
       than keyed to 0, which would allocate every decision by whichever one
       ran last. */
    if (ctx.priority_on && !game->infoset_key) return -1;
    ctx.stats = &out->sampling;
    pe_rng_seed(&ctx.rng, config->seed);
    for (uint32_t i = 0u; i < samples; ++i)
    {
        double value;
        /* One trajectory per epoch: it is the wait that aging measures. */
        ctx.epoch = i;
        value = policy_rollout(&ctx, game->root, 0u);
        if (pe_finite_double(value)) { policy += value; ++out->policy_samples; }
        value = br_rollout(&ctx, game->root, 0u);
        if (pe_finite_double(value)) { br += value; ++out->br_samples; }
    }
    out->sampling.terminal_evaluations = ctx.terminal_evaluations;
    br_priority_snapshot(&ctx.priority, &ctx.tracked, ctx.epoch, &out->priority);
    br_priority_table_free(&ctx.tracked);
    if (out->policy_samples == 0u || out->br_samples == 0u) return -1;
    out->policy_value = policy / (double)out->policy_samples;
    out->br_value = br / (double)out->br_samples;
    out->br_gap = out->br_value - out->policy_value;
    if (out->br_gap < 0.0) out->br_gap = 0.0;
    out->empirical = 1;
    out->mode = PE_BR_SAMPLED;
    out->guarantee = PE_GUARANTEE_EMPIRICAL;
    return 0;
}
