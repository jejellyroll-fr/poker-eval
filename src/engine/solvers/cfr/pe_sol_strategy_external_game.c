#include <poker_eval/engine/solvers/cfr/pe_sol_strategy_external_game.h>

#include <math.h>
#include <stdlib.h>
#include <string.h>

#define PE_SOL_STRATEGY_MAX_ACTIONS 4096

typedef struct
{
    uint64_t key;
    size_t index;
} pe_sol_strategy_key_entry_t;

static pe_sol_strategy_external_game_t *strategy_adapter(void *user)
{
    return (pe_sol_strategy_external_game_t *)user;
}

static int compare_key_entries(const void *left, const void *right)
{
    const pe_sol_strategy_key_entry_t *a =
        (const pe_sol_strategy_key_entry_t *)left;
    const pe_sol_strategy_key_entry_t *b =
        (const pe_sol_strategy_key_entry_t *)right;
    if (a->key < b->key)
        return -1;
    if (a->key > b->key)
        return 1;
    return 0;
}

static const pe_sol_strategy_key_entry_t *find_key_entry(
    const pe_sol_strategy_external_game_t *adapter, uint64_t key)
{
    const pe_sol_strategy_key_entry_t *entries =
        (const pe_sol_strategy_key_entry_t *)adapter->key_index;
    size_t low = 0u;
    size_t high = adapter->key_count;

    while (low < high)
    {
        size_t mid = low + (high - low) / 2u;
        if (entries[mid].key < key)
            low = mid + 1u;
        else
            high = mid;
    }
    return low < adapter->key_count && entries[low].key == key
        ? &entries[low] : NULL;
}

static int external_is_terminal(const void *state, void *user)
{
    pe_sol_strategy_external_game_t *adapter = strategy_adapter(user);
    return adapter->base->is_terminal(state, adapter->base->user);
}

static int external_acting_player(const void *state, void *user)
{
    pe_sol_strategy_external_game_t *adapter = strategy_adapter(user);
    return adapter->base->acting_player(state, adapter->base->user);
}

static uint16_t external_action_count(const void *state, void *user)
{
    pe_sol_strategy_external_game_t *adapter = strategy_adapter(user);
    return adapter->base->action_count(state, adapter->base->user);
}

static uint64_t external_infoset_key(const void *state, void *user)
{
    pe_sol_strategy_external_game_t *adapter = strategy_adapter(user);
    return adapter->base->infoset_key(state, adapter->base->user);
}

static const void *external_apply_action(const void *state, uint16_t action,
                                         void *user)
{
    pe_sol_strategy_external_game_t *adapter = strategy_adapter(user);
    return adapter->base->apply_action(state, action, adapter->base->user);
}

static double external_action_probability(const void *state, uint64_t key,
                                          uint16_t action, void *user)
{
    pe_sol_strategy_external_game_t *adapter = strategy_adapter(user);
    const pe_sol_strategy_key_entry_t *entry;
    double probabilities[PE_SOL_STRATEGY_MAX_ACTIONS];
    uint64_t source_key = 0u;
    uint16_t action_count;
    int source_action_count = 0;
    int present = 0;

    if (!adapter || !state || action >= PE_SOL_STRATEGY_MAX_ACTIONS)
        return NAN;
    action_count = adapter->base->action_count(state, adapter->base->user);
    if (action_count == 0u || action_count > PE_SOL_STRATEGY_MAX_ACTIONS ||
        action >= action_count ||
        adapter->base->infoset_key(state, adapter->base->user) != key ||
        adapter->validate_context(state, key, action_count,
                                  adapter->validate_user) != 0)
        return NAN;
    entry = find_key_entry(adapter, key);
    if (!entry || pe_sol_mmap_get_strategy_with_presence(
                      adapter->solution, entry->index, &source_key,
                      PE_SOL_STRATEGY_MAX_ACTIONS, probabilities,
                      &source_action_count, &present) != 0 ||
        !present || source_key != key || source_action_count != action_count ||
        action >= (uint16_t)source_action_count ||
        !isfinite(probabilities[action]) || probabilities[action] < 0.0 ||
        probabilities[action] > 1.0)
        return NAN;
    return probabilities[action];
}

static double external_terminal_value(const void *state, int player,
                                      void *user)
{
    pe_sol_strategy_external_game_t *adapter = strategy_adapter(user);
    return adapter->base->terminal_value(state, player, adapter->base->user);
}

static int external_sample_chance_with_user(
    const void *state, pe_rng_t *rng, pe_chance_sample_t *out, void *user)
{
    pe_sol_strategy_external_game_t *adapter = strategy_adapter(user);
    return adapter->base->sample_chance_with_user(
        state, rng, out, adapter->base->user);
}

static const void *external_sample_chance_child(
    const void *state, pe_rng_t *rng, pe_chance_sample_t *out, void *user)
{
    pe_sol_strategy_external_game_t *adapter = strategy_adapter(user);
    return adapter->base->sample_chance_child(
        state, rng, out, adapter->base->user);
}

static const void *external_apply_chance(const void *state, int outcome,
                                         void *user)
{
    pe_sol_strategy_external_game_t *adapter = strategy_adapter(user);
    return adapter->base->apply_chance(state, outcome, adapter->base->user);
}

static size_t external_footprint_bytes(void *user)
{
    pe_sol_strategy_external_game_t *adapter = strategy_adapter(user);
    size_t base_bytes = adapter->base->footprint_bytes
        ? adapter->base->footprint_bytes(adapter->base->user) : 0u;
    return base_bytes > SIZE_MAX - adapter->key_index_bytes
        ? SIZE_MAX : base_bytes + adapter->key_index_bytes;
}

static int8_t external_street_of(const void *state, void *user)
{
    pe_sol_strategy_external_game_t *adapter = strategy_adapter(user);
    return adapter->base->street_of
        ? adapter->base->street_of(state, adapter->base->user) : -1;
}

static void external_release_state(const void *state, void *user)
{
    pe_sol_strategy_external_game_t *adapter = strategy_adapter(user);
    if (adapter->base->release_state)
        adapter->base->release_state(state, adapter->base->user);
}

static uint32_t external_chance_outcome_count(const void *state, void *user)
{
    pe_sol_strategy_external_game_t *adapter = strategy_adapter(user);
    return adapter->base->chance_outcome_count(
        state, adapter->base->user);
}

pe_sol_strategy_status_t pe_sol_strategy_external_game_init_strict(
    pe_sol_strategy_external_game_t *adapter,
    const pe_external_game_t *base,
    const pe_sol_mmap_t *solution,
    size_t max_index_bytes,
    pe_sol_strategy_context_validator_fn validate_context,
    void *validate_user)
{
    pe_sol_strategy_external_game_t value;
    pe_sol_strategy_key_entry_t *entries;
    size_t count;
    double probabilities[PE_SOL_STRATEGY_MAX_ACTIONS];

    if (!adapter || !base || !solution || !validate_context ||
        max_index_bytes == 0u)
        return PE_SOL_STRATEGY_ERR_ARGUMENT;
    if (!base->root || base->player_count < 2u || !base->is_terminal ||
        !base->acting_player || !base->action_count || !base->infoset_key ||
        !base->apply_action || !base->terminal_value ||
        ((base->chance_outcome_count == NULL) !=
         (base->apply_chance == NULL)))
        return PE_SOL_STRATEGY_ERR_TOPOLOGY;

    count = pe_sol_mmap_infoset_count(solution);
    if (count == 0u)
        return PE_SOL_STRATEGY_ERR_ARGUMENT;
    if (count > SIZE_MAX / sizeof(*entries) ||
        count * sizeof(*entries) > max_index_bytes)
        return PE_SOL_STRATEGY_ERR_BUDGET;
    entries = (pe_sol_strategy_key_entry_t *)malloc(count * sizeof(*entries));
    if (!entries)
        return PE_SOL_STRATEGY_ERR_MEMORY;
    for (size_t index = 0u; index < count; ++index)
    {
        uint64_t key = 0u;
        int action_count = 0;
        int present = 0;
        if (pe_sol_mmap_get_strategy_with_presence(
                solution, index, &key, PE_SOL_STRATEGY_MAX_ACTIONS,
                probabilities, &action_count, &present) != 0 ||
            action_count <= 0 || action_count > PE_SOL_STRATEGY_MAX_ACTIONS)
        {
            free(entries);
            return PE_SOL_STRATEGY_ERR_SOURCE;
        }
        entries[index].key = key;
        entries[index].index = index;
    }
    qsort(entries, count, sizeof(*entries), compare_key_entries);
    for (size_t index = 1u; index < count; ++index)
    {
        if (entries[index - 1u].key == entries[index].key)
        {
            free(entries);
            return PE_SOL_STRATEGY_ERR_SOURCE;
        }
    }

    memset(&value, 0, sizeof(value));
    value.base = base;
    value.solution = solution;
    value.key_index = entries;
    value.key_count = count;
    value.key_index_bytes = count * sizeof(*entries);
    value.validate_context = validate_context;
    value.validate_user = validate_user;
    value.game = *base;
    value.game.user = adapter;
    value.game.is_terminal = external_is_terminal;
    value.game.acting_player = external_acting_player;
    value.game.action_count = external_action_count;
    value.game.infoset_key = external_infoset_key;
    value.game.apply_action = external_apply_action;
    value.game.action_probability = external_action_probability;
    value.game.terminal_value = external_terminal_value;
    if (base->sample_chance_with_user)
        value.game.sample_chance_with_user =
            external_sample_chance_with_user;
    if (base->sample_chance_child)
        value.game.sample_chance_child = external_sample_chance_child;
    if (base->apply_chance)
        value.game.apply_chance = external_apply_chance;
    value.game.footprint_bytes = external_footprint_bytes;
    if (base->street_of)
        value.game.street_of = external_street_of;
    if (base->release_state)
        value.game.release_state = external_release_state;
    if (base->chance_outcome_count)
        value.game.chance_outcome_count = external_chance_outcome_count;
    *adapter = value;
    return PE_SOL_STRATEGY_OK;
}

void pe_sol_strategy_external_game_close(
    pe_sol_strategy_external_game_t *adapter)
{
    if (!adapter)
        return;
    free(adapter->key_index);
    memset(adapter, 0, sizeof(*adapter));
}
