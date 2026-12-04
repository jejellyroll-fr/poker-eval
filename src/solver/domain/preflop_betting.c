/* preflop_betting.c - sampled private deals plus callback-driven streets. */

#include <poker_eval/solver/pe_preflop_betting.h>

#include <limits.h>
#include <stdlib.h>
#include <string.h>

static int is_terminal(const void *state, void *user)
{
    pe_preflop_betting_game_t *game = user;
    const pe_preflop_betting_state_t *current = state;
    if (current->is_chance)
        return 0;
    return game->ops.is_terminal
        ? game->ops.is_terminal(current, game->user)
        : (current->betting.terminal || current->betting.round_complete);
}

static int acting_player(const void *state, void *user)
{
    const pe_preflop_betting_state_t *current = state;
    (void)user;
    return current->is_chance ? -1 : current->betting.to_act;
}

static uint16_t action_count(const void *state, void *user)
{
    pe_preflop_betting_game_t *game = user;
    const pe_preflop_betting_state_t *current = state;
    if (current->is_chance || is_terminal(state, user)) return 0u;
    return game->ops.action_count(current, game->user);
}

static uint64_t infoset_key(const void *state, void *user)
{
    pe_preflop_betting_game_t *game = user;
    return game->ops.infoset_key(state, game->user);
}

static double action_probability(const void *state, uint64_t key,
                                uint16_t action, void *user)
{
    pe_preflop_betting_game_t *game = user;
    if (!game || !game->ops.action_probability)
        return 0.0;
    return game->ops.action_probability(state, key, action, game->user);
}

static int own_state(pe_preflop_betting_game_t *game,
                     pe_preflop_betting_state_t *state)
{
    if (game->owned_count == game->owned_capacity)
    {
        size_t capacity = game->owned_capacity ? game->owned_capacity * 2u : 16u;
        pe_preflop_betting_state_t **grown = realloc(
            game->owned_states, capacity * sizeof(*grown));
        if (!grown) return -1;
        game->owned_states = grown;
        game->owned_capacity = capacity;
    }
    game->owned_states[game->owned_count++] = state;
    return 0;
}

static const void *apply_action(const void *state, uint16_t action, void *user)
{
    pe_preflop_betting_game_t *game = user;
    const pe_preflop_betting_state_t *source = state;
    pe_preflop_betting_state_t *child;
    pe_action_t semantic;
    if (source->is_chance || action >= action_count(state, user) ||
        game->ops.action_at(source, action, &semantic, game->user) != PE_ACTION_OK)
        return NULL;
    child = calloc(1u, sizeof(*child));
    if (!child || pe_betting_apply_action(&source->betting, &game->rules,
                                          &semantic, &child->betting) !=
                    PE_BETTING_OK || own_state(game, child) != 0)
    {
        free(child);
        return NULL;
    }
        for (int p = 0; p < PE_BETTING_MAX_PLAYERS; ++p)
            child->holes[p] = source->holes[p];
    child->board = source->board;
    child->dead_cards = source->dead_cards;
    child->street = source->street;
    child->postflop_decision = source->postflop_decision;
    if (game->ops.after_action &&
        game->ops.after_action(source, &semantic, child, game->user) != 0)
    {
        game->owned_count--;
        free(child);
        return NULL;
    }
    return child;
}

static double terminal_value(const void *state, int player, void *user)
{
    pe_preflop_betting_game_t *game = user;
    return game->ops.terminal_value(state, player, game->user);
}

static const void *sample_chance_child(const void *state, pe_rng_t *rng,
                                       pe_chance_sample_t *out, void *user)
{
    pe_preflop_betting_game_t *game = user;
    pe_chance_sample_t sample;
    pe_preflop_deal_sample_t deal;
    pe_preflop_betting_state_t *child;
    const pe_preflop_betting_state_t *source = state;
    pe_preflop_betting_state_t snapshot;
    if (!source->is_chance)
        return NULL;
    snapshot = *source;
    child = calloc(1u, sizeof(*child));
    if (!child || own_state(game, child) != 0)
    {
        free(child);
        return NULL;
    }
    if (game->ops.chance_child)
    {
        if (game->ops.chance_child(&snapshot, rng, &sample, child,
                                   game->user) != 0)
        {
            game->owned_count--;
            free(child);
            return NULL;
        }
    }
    else
    {
        if (pe_preflop_deal_sampler_sample(&game->sampler, rng, &deal) != 0)
        {
            game->owned_count--;
            free(child);
            return NULL;
        }
        child->betting = snapshot.betting;
        child->is_chance = 0;
        for (int p = 0; p < PE_BETTING_MAX_PLAYERS; ++p)
            child->holes[p] = deal.holes[p];
        child->board = snapshot.board;
        child->dead_cards = snapshot.dead_cards;
        child->street = snapshot.street;
        child->postflop_decision = snapshot.postflop_decision;
        sample.outcome = 0;
        sample.importance_ratio = deal.importance_ratio;
    }
    *out = sample;
    /* Tag the street the deal moved the game into: the sampled traversal's
     * per-street work policy (ISS-232) steers on this, and the per-street
     * statistics key on it.  Every path through chance_child leaves child
     * carrying the post-deal street. */
    out->street = (int8_t)child->street;
    return child;
}

static uint32_t chance_outcome_count(const void *state, void *user)
{
    pe_preflop_betting_game_t *game = user;
    const pe_preflop_betting_state_t *current = state;
    if (!game || !current || !current->is_chance ||
        !game->ops.chance_outcome_count || !game->ops.apply_chance)
        return 0u;
    {
        uint32_t count =
            game->ops.chance_outcome_count(current, game->user);
        /* pe_external_game_t::apply_chance takes a signed int index. */
        return count <= (uint32_t)INT_MAX ? count : 0u;
    }
}

static const void *apply_chance(const void *state, int outcome, void *user)
{
    pe_preflop_betting_game_t *game = user;
    const pe_preflop_betting_state_t *source = state;
    pe_preflop_betting_state_t snapshot;
    pe_preflop_betting_state_t *child;
    uint32_t count;
    if (!game || !source || outcome < 0 || !source->is_chance ||
        !game->ops.chance_outcome_count || !game->ops.apply_chance)
        return NULL;
    count = chance_outcome_count(source, game);
    if ((uint32_t)outcome >= count)
        return NULL;
    snapshot = *source;
    child = calloc(1u, sizeof(*child));
    if (!child || own_state(game, child) != 0)
    {
        free(child);
        return NULL;
    }
    if (game->ops.apply_chance(&snapshot, (uint32_t)outcome, child,
                               game->user) != 0)
    {
        game->owned_count--;
        free(child);
        return NULL;
    }
    child->is_chance = 0;
    return child;
}

static int8_t street_of(const void *state, void *user)
{
    const pe_preflop_betting_state_t *current = state;
    (void)user;
    return current ? (int8_t)current->street : (int8_t)PE_STREET_UNKNOWN;
}

static void release_state(const void *state, void *user)
{
    pe_preflop_betting_game_t *game = user;
    if (!game || !state)
        return;
    for (size_t i = 0u; i < game->owned_count; ++i)
    {
        if (game->owned_states[i] == state)
        {
            free(game->owned_states[i]);
            game->owned_states[i] =
                game->owned_states[game->owned_count - 1u];
            --game->owned_count;
            return;
        }
    }
}

int pe_preflop_betting_game_init(
    pe_preflop_betting_game_t *out,
    const pe_preflop_deal_sampler_t *sampler,
    const pe_betting_rules_t *rules,
    const pe_preflop_betting_state_t *root_betting,
    const pe_preflop_betting_ops_t *ops,
    void *user)
{
    if (!out || !sampler || !rules || !root_betting || !ops ||
        !ops->action_count || !ops->action_at || !ops->infoset_key ||
        !ops->terminal_value ||
        (!!ops->chance_outcome_count != !!ops->apply_chance) ||
        sampler->player_count != root_betting->betting.player_count ||
        pe_betting_state_validate(&root_betting->betting, rules) != PE_BETTING_OK)
        return -1;
    memset(out, 0, sizeof(*out));
    out->sampler = *sampler;
    out->rules = *rules;
    out->root = *root_betting;
    out->root.is_chance = 1;
    out->ops = *ops;
    out->user = user;
    out->game.root = &out->root;
    out->game.user = out;
    out->game.player_count = root_betting->betting.player_count;
    out->game.is_terminal = is_terminal;
    out->game.acting_player = acting_player;
    out->game.action_count = action_count;
    out->game.infoset_key = infoset_key;
    if (ops->action_probability)
        out->game.action_probability = action_probability;
    out->game.apply_action = apply_action;
    out->game.terminal_value = terminal_value;
    out->game.sample_chance_child = sample_chance_child;
    if (ops->chance_outcome_count)
    {
        out->game.chance_outcome_count = chance_outcome_count;
        out->game.apply_chance = apply_chance;
    }
    out->game.street_of = street_of;
    out->game.release_state = release_state;
    return 0;
}

void pe_preflop_betting_game_destroy(pe_preflop_betting_game_t *game)
{
    if (!game) return;
    for (size_t i = 0u; i < game->owned_count; ++i)
        free(game->owned_states[i]);
    free(game->owned_states);
    memset(game, 0, sizeof(*game));
}

const pe_external_game_t *pe_preflop_betting_external(
    const pe_preflop_betting_game_t *game)
{
    return game ? &game->game : NULL;
}
