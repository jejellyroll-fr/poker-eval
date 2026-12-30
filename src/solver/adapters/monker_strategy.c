/*
 * monker_strategy.c - join a saved strategy to its tree
 */

#include <poker_eval/solver/pe_monker_strategy.h>
#include <poker_eval/engine/solvers/cfr/mpf_tree.h>

#include <math.h>
#include <stdlib.h>
#include <string.h>

#define PE_MONKER_VECTOR_MAX_ACTIONS 32u

struct pe_monker_strategy_t
{
    const mpf_tree_def_t *tree;
    const pe_monker_mkr_strategy_t *stored;
    const pe_monker_classes_t *classes;
    /* Which slot holds the strategy for each node, or -1. Only the byte slots
       are indexed: the int slots run parallel and are not a strategy. */
    int32_t *slot_of_node;
    uint32_t class_count;
};

pe_monker_status_t pe_monker_strategy_open(
    const mpf_tree_def_t *tree,
    const pe_monker_mkr_strategy_t *stored,
    const pe_monker_classes_t *classes,
    pe_monker_strategy_t **out)
{
    pe_monker_strategy_t *view;
    int32_t *map = NULL;
    uint32_t slot;
    int node;
    uint32_t class_count = 0u;

    if (tree == NULL || stored == NULL || classes == NULL || out == NULL)
        return PE_MONKER_ERR_NULL_ARGUMENT;
    *out = NULL;
    if (tree->node_count <= 0 || tree->nodes == NULL)
        return PE_MONKER_ERR_INVALID_TOPOLOGY;

    if (pe_monker_mkr_strategy_class_count(tree, stored, &class_count) !=
        PE_MONKER_MKR_OK)
        return PE_MONKER_ERR_INVALID_HEADER;

    map = (int32_t *)malloc((size_t)stored->slot_count * sizeof(*map));
    if (map == NULL)
        return PE_MONKER_ERR_IO;
    if (pe_monker_mkr_bind_strategy(tree, stored, map, stored->slot_count) !=
        PE_MONKER_MKR_OK)
    {
        free(map);
        return PE_MONKER_ERR_INVALID_TOPOLOGY;
    }

    view = (pe_monker_strategy_t *)calloc(1u, sizeof(*view));
    if (view == NULL)
    {
        free(map);
        return PE_MONKER_ERR_IO;
    }
    view->slot_of_node = (int32_t *)malloc((size_t)tree->node_count *
                                           sizeof(*view->slot_of_node));
    if (view->slot_of_node == NULL)
    {
        free(map);
        free(view);
        return PE_MONKER_ERR_IO;
    }
    for (node = 0; node < tree->node_count; ++node)
        view->slot_of_node[node] = -1;
    for (slot = 0u; slot < stored->slot_count; ++slot)
    {
        if (stored->slots[slot].kind != PE_MONKER_SLOT_BYTES)
            continue;
        /* An entry holds the strategy once per node; a second byte slot for
           the same node would mean the halves are not what they are taken to
           be, so it is refused rather than quietly overwritten. */
        if (view->slot_of_node[map[slot]] >= 0)
        {
            free(map);
            pe_monker_strategy_close(view);
            return PE_MONKER_ERR_INVALID_TOPOLOGY;
        }
        view->slot_of_node[map[slot]] = (int32_t)slot;
    }
    free(map);

    /* Every node that decides must have one, or the view would answer some
       questions and silently not others. */
    for (node = 0; node < tree->node_count; ++node)
        if ((tree->nodes[node].action_count > 0) !=
            (view->slot_of_node[node] >= 0))
        {
            pe_monker_strategy_close(view);
            return PE_MONKER_ERR_INVALID_TOPOLOGY;
        }

    view->tree = tree;
    view->stored = stored;
    view->classes = classes;
    view->class_count = class_count;
    *out = view;
    return PE_MONKER_OK;
}

void pe_monker_strategy_close(pe_monker_strategy_t *view)
{
    if (view == NULL)
        return;
    free(view->slot_of_node);
    free(view);
}

uint32_t pe_monker_strategy_decoder_version(void)
{
    return PE_MONKER_STRATEGY_DECODER_VERSION;
}

uint32_t pe_monker_strategy_class_count(const pe_monker_strategy_t *view)
{
    return view == NULL ? 0u : view->class_count;
}

static pe_monker_status_t strategy_probs_impl(
    const pe_monker_strategy_t *view,
    int node,
    const int *cards,
    double *out_probs,
    size_t capacity,
    uint16_t *out_action_count,
    int *out_specified,
    pe_monker_strategy_row_provenance_v1_t *out_provenance)
{
    uint32_t hand_class = 0u;
    int32_t slot;
    int actions;
    uint32_t base;
    uint64_t stored_byte_sum = 0u;
    uint64_t stored_step_sum = 0u;
    int a;

    if (view == NULL || cards == NULL || out_probs == NULL ||
        out_action_count == NULL)
        return PE_MONKER_ERR_NULL_ARGUMENT;
    if (node < 0 || node >= view->tree->node_count)
        return PE_MONKER_ERR_INVALID_TOPOLOGY;
    actions = view->tree->nodes[node].action_count;
    if (actions <= 0)
        return PE_MONKER_ERR_INVALID_TOPOLOGY;
    if (capacity < (size_t)actions)
        return PE_MONKER_ERR_INVALID_HEADER;
    slot = view->slot_of_node[node];
    if (slot < 0)
        return PE_MONKER_ERR_INVALID_TOPOLOGY;
    if (pe_monker_class_of(view->classes, cards, &hand_class) != PE_MONKER_OK)
        return PE_MONKER_ERR_INVALID_HEADER;
    if (hand_class >= view->class_count)
        return PE_MONKER_ERR_INVALID_HEADER;

    base = hand_class * (uint32_t)actions;
    if (base + (uint32_t)actions > view->stored->slots[slot].count)
        return PE_MONKER_ERR_TRUNCATED;
    /* Stored rows are in the solver's action order, the reverse of the
       tree's child order. A stored byte is signed; adding 100 gives the
       half-point step, from 0 (never) to 200 (always). */
    for (a = 0; a < actions; ++a)
    {
        unsigned char raw = view->stored->slots[slot].bytes[
            base + (uint32_t)(actions - 1 - a)];
        int steps = (raw > 127u ? (int)raw - 256 : (int)raw) + 100;
        stored_byte_sum += raw;
        if (steps < 0 || steps > 200)
            return PE_MONKER_ERR_INVALID_HEADER;
        stored_step_sum += (uint64_t)steps;
        out_probs[a] = (double)steps / 200.0;
    }
    *out_action_count = (uint16_t)actions;
    if (stored_step_sum == 0u)
    {
        for (a = 0; a < actions; ++a)
            out_probs[a] = 1.0 / (double)actions;
        if (out_specified != NULL)
            *out_specified = 0;
        if (out_provenance != NULL)
        {
            pe_monker_strategy_row_provenance_v1_t provenance = {
                PE_MONKER_STRATEGY_ROW_UNSPECIFIED, (uint16_t)actions,
                stored_byte_sum, 0u};
            *out_provenance = provenance;
        }
        return PE_MONKER_OK;
    }
    /* Each action is rounded independently, so the row's steps land within
       action_count // 2 of 200; anything further away is not a strategy. */
    if (stored_step_sum + (uint64_t)(actions / 2) < 200u ||
        stored_step_sum > 200u + (uint64_t)(actions / 2))
        return PE_MONKER_ERR_INVALID_HEADER;
    /* Renormalise because each action is rounded to its own half-point: the
       row's steps land near 200, not always on it. The normalisation moves
       each probability by at most about 0.5 percentage point. */
    for (a = 0; a < actions; ++a)
        out_probs[a] = out_probs[a] * 200.0 / (double)stored_step_sum;
    if (out_specified != NULL)
        *out_specified = 1;
    if (out_provenance != NULL)
    {
        pe_monker_strategy_row_provenance_v1_t provenance = {
            PE_MONKER_STRATEGY_ROW_BYTE_QUANTIZED, (uint16_t)actions,
            stored_byte_sum, stored_step_sum};
        *out_provenance = provenance;
    }
    return PE_MONKER_OK;
}

pe_monker_status_t pe_monker_strategy_probs(
    const pe_monker_strategy_t *view,
    int node,
    const int *cards,
    double *out_probs,
    size_t capacity,
    uint16_t *out_action_count,
    int *out_specified)
{
    return strategy_probs_impl(view, node, cards, out_probs, capacity,
                               out_action_count, out_specified, NULL);
}

pe_monker_status_t pe_monker_strategy_probs_with_provenance_v1(
    const pe_monker_strategy_t *view,
    int node,
    const int *cards,
    double *out_probs,
    size_t capacity,
    pe_monker_strategy_row_provenance_v1_t *out_provenance)
{
    uint16_t action_count;

    if (out_provenance == NULL)
        return PE_MONKER_ERR_NULL_ARGUMENT;
    return strategy_probs_impl(view, node, cards, out_probs, capacity,
                               &action_count, NULL, out_provenance);
}

static pe_monker_strategy_game_t *strategy_game(void *user)
{
    return (pe_monker_strategy_game_t *)user;
}

static int game_is_chance(const void *state, void *user)
{
    pe_monker_strategy_game_t *adapter = strategy_game(user);
    return adapter->base->is_chance(state, adapter->base->user);
}

static uint16_t game_chance_count(const void *state, void *user)
{
    pe_monker_strategy_game_t *adapter = strategy_game(user);
    return adapter->base->chance_outcome_count(state, adapter->base->user);
}

static double game_chance_weight(const void *state, uint16_t outcome,
                                 void *user)
{
    pe_monker_strategy_game_t *adapter = strategy_game(user);
    return adapter->base->chance_outcome_weight(
        state, outcome, adapter->base->user);
}

static const void *game_apply_chance(const void *state, int outcome, void *user)
{
    pe_monker_strategy_game_t *adapter = strategy_game(user);
    return adapter->base->apply_chance(state, outcome, adapter->base->user);
}

static int game_is_terminal(const void *state, void *user)
{
    pe_monker_strategy_game_t *adapter = strategy_game(user);
    return adapter->base->is_terminal(state, adapter->base->user);
}

static int game_acting_player(const void *state, void *user)
{
    pe_monker_strategy_game_t *adapter = strategy_game(user);
    return adapter->base->acting_player(state, adapter->base->user);
}

static uint16_t game_action_count(const void *state, void *user)
{
    pe_monker_strategy_game_t *adapter = strategy_game(user);
    return adapter->base->action_count(state, adapter->base->user);
}

static uint64_t game_infoset_key(const void *state, void *user)
{
    pe_monker_strategy_game_t *adapter = strategy_game(user);
    return adapter->base->infoset_key(state, adapter->base->user);
}

static const void *game_apply_action(const void *state, uint16_t action,
                                     void *user)
{
    pe_monker_strategy_game_t *adapter = strategy_game(user);
    return adapter->base->apply_action(state, action, adapter->base->user);
}

static int game_terminal_values(const void *state,
                                const pe_reach_vec_t *reach,
                                pe_value_vec_t *out_values,
                                uint8_t player_count, void *user)
{
    pe_monker_strategy_game_t *adapter = strategy_game(user);
    return adapter->base->terminal_values(
        state, reach, out_values, player_count, adapter->base->user);
}

static int game_combo_compatible(const void *state, uint8_t player,
                                 pe_combo_id_t player_combo,
                                 uint8_t opponent,
                                 pe_combo_id_t opponent_combo,
                                 void *user)
{
    pe_monker_strategy_game_t *adapter = strategy_game(user);
    return adapter->base->combo_compatible(
        state, player, player_combo, opponent, opponent_combo,
        adapter->base->user);
}

static int game_combo_mass(const void *state, const pe_reach_vec_t *reach,
                           uint8_t player, pe_value_vec_t *mass, void *user)
{
    pe_monker_strategy_game_t *a = strategy_game(user);
    return a->base->combo_mass(state, reach, player, mass, a->base->user);
}

static int game_combo_prior(uint8_t player, pe_combo_id_t combo, double *weight,
                            void *user)
{
    pe_monker_strategy_game_t *a = strategy_game(user);
    return a->base->combo_prior(player, combo, weight, a->base->user);
}

static int game_combo_available(const void *state, uint8_t player,
                                pe_combo_id_t combo, void *user)
{
    pe_monker_strategy_game_t *a = strategy_game(user);
    return a->base->combo_available(state, player, combo, a->base->user);
}

static double game_chance_denominator(const void *state, void *user)
{
    pe_monker_strategy_game_t *a = strategy_game(user);
    return a->base->chance_weight_denominator(state, a->base->user);
}

static int game_strategy_impl(const void *state, uint64_t infoset_key,
                              uint16_t action, pe_value_vec_t *out,
                              void *user, int require_specified)
{
    pe_monker_strategy_game_t *adapter = strategy_game(user);
    pe_combo_id_t combo;
    (void)infoset_key;

    if (!out || out->n != adapter->game.combo_count ||
        action >= PE_MONKER_VECTOR_MAX_ACTIONS)
        return -1;
    for (combo = 0u; combo < adapter->game.combo_count; ++combo)
    {
        int node;
        int cards[4];
        double probs[PE_MONKER_VECTOR_MAX_ACTIONS];
        uint16_t action_count = 0u;
        int specified = 0;
        if (adapter->decode_combo(state, combo, &node, cards,
                                  adapter->decode_user) != 0 ||
            pe_monker_strategy_probs(adapter->strategy, node, cards, probs,
                                     PE_MONKER_VECTOR_MAX_ACTIONS,
                                     &action_count,
                                     require_specified
                                         ? &specified : NULL) != PE_MONKER_OK ||
            (require_specified && !specified) ||
            action >= action_count)
            return -1;
        out->v[combo] = probs[action];
    }
    return 0;
}

static int game_strategy(const void *state, uint64_t infoset_key,
                         uint16_t action, pe_value_vec_t *out, void *user)
{
    return game_strategy_impl(state, infoset_key, action, out, user, 0);
}

static int game_strategy_strict(const void *state, uint64_t infoset_key,
                                uint16_t action, pe_value_vec_t *out,
                                void *user)
{
    return game_strategy_impl(state, infoset_key, action, out, user, 1);
}

static pe_monker_status_t strategy_vector_game_init(
    pe_monker_strategy_game_t *adapter,
    const pe_vector_game_t *base,
    const pe_monker_strategy_t *strategy,
    pe_monker_combo_decoder_fn decode_combo,
    void *decode_user,
    int require_specified)
{
    uint32_t class_count;

    if (!adapter || !base || !strategy || !decode_combo)
        return PE_MONKER_ERR_NULL_ARGUMENT;
    class_count = pe_monker_strategy_class_count(strategy);
    if (class_count == 0u || class_count != base->combo_count)
        return PE_MONKER_ERR_INVALID_HEADER;
    if (!base->root || !base->is_terminal || !base->acting_player ||
        !base->action_count || !base->infoset_key || !base->apply_action ||
        !base->terminal_values)
        return PE_MONKER_ERR_INVALID_TOPOLOGY;
    if (base->is_chance && (!base->chance_outcome_count ||
                            !base->apply_chance))
        return PE_MONKER_ERR_INVALID_TOPOLOGY;

    memset(adapter, 0, sizeof(*adapter));
    adapter->base = base;
    adapter->strategy = strategy;
    adapter->decode_combo = decode_combo;
    adapter->decode_user = decode_user;
    adapter->game = *base;
    adapter->game.user = adapter;
    adapter->game.strategy = require_specified ? game_strategy_strict
                                               : game_strategy;
    adapter->game.is_terminal = game_is_terminal;
    adapter->game.acting_player = game_acting_player;
    adapter->game.action_count = game_action_count;
    adapter->game.infoset_key = game_infoset_key;
    adapter->game.apply_action = game_apply_action;
    adapter->game.terminal_values = game_terminal_values;
    adapter->game.combo_compatible = base->combo_compatible
        ? game_combo_compatible : NULL;
    adapter->game.combo_mass = base->combo_mass ? game_combo_mass : NULL;
    adapter->game.combo_prior = base->combo_prior ? game_combo_prior : NULL;
    adapter->game.combo_available = base->combo_available ? game_combo_available : NULL;
    adapter->game.chance_weight_denominator = base->chance_weight_denominator
        ? game_chance_denominator : NULL;
    if (base->is_chance)
    {
        adapter->game.is_chance = game_is_chance;
        adapter->game.chance_outcome_count = game_chance_count;
        adapter->game.chance_outcome_weight = base->chance_outcome_weight
            ? game_chance_weight : NULL;
        adapter->game.apply_chance = game_apply_chance;
    }
    return PE_MONKER_OK;
}

pe_monker_status_t pe_monker_strategy_vector_game_init(
    pe_monker_strategy_game_t *adapter,
    const pe_vector_game_t *base,
    const pe_monker_strategy_t *strategy,
    pe_monker_combo_decoder_fn decode_combo,
    void *decode_user)
{
    return strategy_vector_game_init(adapter, base, strategy, decode_combo,
                                     decode_user, 0);
}

pe_monker_status_t pe_monker_strategy_vector_game_init_strict(
    pe_monker_strategy_game_t *adapter,
    const pe_vector_game_t *base,
    const pe_monker_strategy_t *strategy,
    pe_monker_combo_decoder_fn decode_combo,
    void *decode_user)
{
    return strategy_vector_game_init(adapter, base, strategy, decode_combo,
                                     decode_user, 1);
}

static pe_monker_strategy_external_game_t *external_strategy_game(void *user)
{
    return (pe_monker_strategy_external_game_t *)user;
}

static int external_strategy_is_terminal(const void *state, void *user)
{
    pe_monker_strategy_external_game_t *adapter =
        external_strategy_game(user);
    return adapter->base->is_terminal(state, adapter->base->user);
}

static int external_strategy_acting_player(const void *state, void *user)
{
    pe_monker_strategy_external_game_t *adapter =
        external_strategy_game(user);
    return adapter->base->acting_player(state, adapter->base->user);
}

static uint16_t external_strategy_action_count(const void *state, void *user)
{
    pe_monker_strategy_external_game_t *adapter =
        external_strategy_game(user);
    return adapter->base->action_count(state, adapter->base->user);
}

static uint64_t external_strategy_infoset_key(const void *state, void *user)
{
    pe_monker_strategy_external_game_t *adapter =
        external_strategy_game(user);
    return adapter->base->infoset_key
        ? adapter->base->infoset_key(state, adapter->base->user) : 0u;
}

static const void *external_strategy_apply_action(const void *state,
                                                  uint16_t action,
                                                  void *user)
{
    pe_monker_strategy_external_game_t *adapter =
        external_strategy_game(user);
    return adapter->base->apply_action(state, action, adapter->base->user);
}

static double external_strategy_action_probability(const void *state,
                                                   uint64_t infoset_key,
                                                   uint16_t action,
                                                   void *user)
{
    pe_monker_strategy_external_game_t *adapter =
        external_strategy_game(user);
    double probs[PE_MONKER_VECTOR_MAX_ACTIONS];
    uint16_t action_count = 0u;
    int node;
    int cards[4];
    int specified = 0;
    (void)infoset_key;

    if (!adapter || !state || action >= PE_MONKER_VECTOR_MAX_ACTIONS ||
        !adapter->decode_state ||
        adapter->decode_state(state, &node, cards, adapter->decode_user) != 0 ||
        pe_monker_strategy_probs(adapter->strategy, node, cards, probs,
                                 PE_MONKER_VECTOR_MAX_ACTIONS, &action_count,
                                 &specified) != PE_MONKER_OK ||
        !specified || action >= action_count ||
        action_count != adapter->base->action_count(
                            state, adapter->base->user))
        return NAN;
    return probs[action];
}

static double external_strategy_terminal_value(const void *state, int player,
                                               void *user)
{
    pe_monker_strategy_external_game_t *adapter =
        external_strategy_game(user);
    return adapter->base->terminal_value(state, player, adapter->base->user);
}

static int external_strategy_sample_chance_with_user(
    const void *state, pe_rng_t *rng, pe_chance_sample_t *out, void *user)
{
    pe_monker_strategy_external_game_t *adapter =
        external_strategy_game(user);
    return adapter->base->sample_chance_with_user(
        state, rng, out, adapter->base->user);
}

static const void *external_strategy_sample_chance_child(
    const void *state, pe_rng_t *rng, pe_chance_sample_t *out, void *user)
{
    pe_monker_strategy_external_game_t *adapter =
        external_strategy_game(user);
    return adapter->base->sample_chance_child(
        state, rng, out, adapter->base->user);
}

static const void *external_strategy_apply_chance(const void *state,
                                                  int outcome, void *user)
{
    pe_monker_strategy_external_game_t *adapter =
        external_strategy_game(user);
    return adapter->base->apply_chance(state, outcome, adapter->base->user);
}

static size_t external_strategy_footprint_bytes(void *user)
{
    pe_monker_strategy_external_game_t *adapter =
        external_strategy_game(user);
    return adapter->base->footprint_bytes
        ? adapter->base->footprint_bytes(adapter->base->user) : 0u;
}

static int8_t external_strategy_street_of(const void *state, void *user)
{
    pe_monker_strategy_external_game_t *adapter =
        external_strategy_game(user);
    return adapter->base->street_of
        ? adapter->base->street_of(state, adapter->base->user) : -1;
}

static void external_strategy_release_state(const void *state, void *user)
{
    pe_monker_strategy_external_game_t *adapter =
        external_strategy_game(user);
    if (adapter->base->release_state)
        adapter->base->release_state(state, adapter->base->user);
}

static uint32_t external_strategy_chance_outcome_count(const void *state,
                                                       void *user)
{
    pe_monker_strategy_external_game_t *adapter =
        external_strategy_game(user);
    return adapter->base->chance_outcome_count(state, adapter->base->user);
}

pe_monker_status_t pe_monker_strategy_external_game_init_strict(
    pe_monker_strategy_external_game_t *adapter,
    const pe_external_game_t *base,
    const pe_monker_strategy_t *strategy,
    pe_monker_external_state_decoder_fn decode_state,
    void *decode_user)
{
    if (!adapter || !base || !strategy || !decode_state)
        return PE_MONKER_ERR_NULL_ARGUMENT;
    if (!base->root || base->player_count < 2u ||
        !base->is_terminal || !base->acting_player || !base->action_count ||
        !base->apply_action || !base->terminal_value ||
        ((base->chance_outcome_count == NULL) !=
         (base->apply_chance == NULL)))
        return PE_MONKER_ERR_INVALID_TOPOLOGY;

    memset(adapter, 0, sizeof(*adapter));
    adapter->base = base;
    adapter->strategy = strategy;
    adapter->decode_state = decode_state;
    adapter->decode_user = decode_user;
    adapter->game = *base;
    adapter->game.user = adapter;
    adapter->game.is_terminal = external_strategy_is_terminal;
    adapter->game.acting_player = external_strategy_acting_player;
    adapter->game.action_count = external_strategy_action_count;
    adapter->game.infoset_key = base->infoset_key
        ? external_strategy_infoset_key : NULL;
    adapter->game.apply_action = external_strategy_apply_action;
    adapter->game.action_probability =
        external_strategy_action_probability;
    adapter->game.terminal_value = external_strategy_terminal_value;
    if (base->sample_chance_with_user)
        adapter->game.sample_chance_with_user =
            external_strategy_sample_chance_with_user;
    if (base->sample_chance_child)
        adapter->game.sample_chance_child =
            external_strategy_sample_chance_child;
    if (base->apply_chance)
        adapter->game.apply_chance = external_strategy_apply_chance;
    if (base->footprint_bytes)
        adapter->game.footprint_bytes = external_strategy_footprint_bytes;
    if (base->street_of)
        adapter->game.street_of = external_strategy_street_of;
    if (base->release_state)
        adapter->game.release_state = external_strategy_release_state;
    if (base->chance_outcome_count)
        adapter->game.chance_outcome_count =
            external_strategy_chance_outcome_count;
    return PE_MONKER_OK;
}
