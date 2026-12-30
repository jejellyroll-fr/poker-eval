#include <poker_eval/solver/pe_multiboard_hu.h>
#include <math.h>
#include <string.h>
#include "../domain/finite_double.h"

enum { OPEN, AFTER_CHECK, FACING_OPEN, FACING_DELAYED, CHECKED, CALLED,
       FOLD_OPEN, FOLD_DELAYED, CHANCE };

static int terminal(const void *state, void *user)
{
    (void)user;
    unsigned stage = ((const pe_multiboard_hu_node_t *)state)->stage;
    return stage >= CHECKED && stage < CHANCE;
}

static int actor(const void *state, void *user)
{
    (void)user;
    switch (((const pe_multiboard_hu_node_t *)state)->stage) {
    case OPEN: case FACING_DELAYED: return 0;
    case AFTER_CHECK: case FACING_OPEN: return 1;
    default: return -1;
    }
}

static uint16_t actions(const void *state, void *user)
{
    const pe_multiboard_hu_node_t *node = state;
    const pe_multiboard_hu_t *ctx = user;
    if (actor(state, user) < 0) return 0u;
    if (node->stage == OPEN || node->stage == AFTER_CHECK) {
        double remaining = ctx->rules.starting_stack - ctx->rules.ante;
        if ((ctx->rules.limit == PE_MB_HU_PL && remaining > 2.0 * ctx->rules.ante) ||
            (ctx->rules.limit == PE_MB_HU_FL && remaining > ctx->rules.fixed_raise))
            return 1u;
    }
    return 2u;
}

static uint64_t key(const void *state, void *user)
{
    const pe_multiboard_hu_node_t *node = state;
    const pe_multiboard_hu_t *ctx = user;
    int player = actor(state, user);
    if (player < 0) return 0;
    return 1u + (uint64_t)player * PE_MULTIBOARD_HU_MAX_TYPES * 2u +
           (uint64_t)ctx->deals[node->deal].type[player] * 2u + (node->stage >= FACING_OPEN);
}

static const void *action_child(const void *state, uint16_t action, void *user)
{
    const pe_multiboard_hu_node_t *node = state;
    const unsigned next[][2] = {{AFTER_CHECK, FACING_OPEN}, {CHECKED, FACING_DELAYED},
                                {FOLD_OPEN, CALLED}, {FOLD_DELAYED, CALLED}};
    pe_multiboard_hu_t *ctx = user;
    if (node->stage >= CHECKED || action >= actions(state, user)) return NULL;
    return &ctx->nodes[node->deal][next[node->stage][action]];
}

static double probability(const void *state, uint64_t infoset, uint16_t action, void *user)
{
    const pe_multiboard_hu_node_t *node = state;
    pe_multiboard_hu_t *ctx = user;
    int player = actor(state, user);
    (void)infoset;
    if (player < 0 || action >= actions(state, user)) return 0.0;
    if (actions(state, user) == 1u) return 1.0;
    double p = ctx->probability[player][ctx->deals[node->deal].type[player]][node->stage >= FACING_OPEN];
    return action ? p : 1.0 - p;
}

static double value(const void *state, int player, void *user)
{
    const pe_multiboard_hu_node_t *node = state;
    const pe_multiboard_hu_t *ctx = user;
    double v;
    switch (node->stage) {
    case CHECKED: v = ctx->deals[node->deal].checked; break;
    case CALLED: v = ctx->deals[node->deal].called; break;
    case FOLD_OPEN: v = ctx->rules.ante; break;
    case FOLD_DELAYED: v = -ctx->rules.ante; break;
    default: return 0.0;
    }
    return player == 0 ? v : -v;
}

static uint32_t chance_count(const void *state, void *user)
{
    const pe_multiboard_hu_t *ctx = user;
    return state == &ctx->root ? ctx->outcome_count : 0u;
}

static const void *chance_child(const void *state, int outcome, void *user)
{
    pe_multiboard_hu_t *ctx = user;
    if (state != &ctx->root || outcome < 0 || (uint32_t)outcome >= ctx->outcome_count) return NULL;
    return &ctx->nodes[ctx->outcomes[outcome]][OPEN];
}

static int sample_chance(const void *state, pe_rng_t *rng, pe_chance_sample_t *sample, void *user)
{
    pe_multiboard_hu_t *ctx = user;
    if (!rng || !sample) return -1;
    if (state != &ctx->root) return 1;
    sample->outcome = (int)pe_rng_below(rng, ctx->outcome_count);
    sample->importance_ratio = 1.0;
    return 0;
}

int pe_multiboard_hu_init(pe_multiboard_hu_t *ctx, const pe_multiboard_hu_deal_t *deals,
                          size_t count, const pe_multiboard_hu_rules_t *rules)
{
    pe_multiboard_hu_deal_t saved[PE_MULTIBOARD_HU_MAX_DEALS];
    pe_multiboard_hu_rules_t declared;
    if (!ctx || !deals || !rules || !count || count > PE_MULTIBOARD_HU_MAX_DEALS)
        return -1;
    declared = *rules;
    if (declared.limit < PE_MB_HU_NL || declared.limit > PE_MB_HU_FL ||
        !pe_finite_double(declared.ante) || !pe_finite_double(declared.starting_stack) ||
        !pe_finite_double(declared.fixed_raise) || !(declared.ante > 0.0) ||
        !(declared.starting_stack > declared.ante) ||
        (declared.limit == PE_MB_HU_FL ? !(declared.fixed_raise > 0.0) : fabs(declared.fixed_raise) > 0.0))
        return -1;
    uint32_t total = 0;
    for (size_t i = 0; i < count; ++i) {
        if (deals[i].type[0] >= PE_MULTIBOARD_HU_MAX_TYPES ||
            deals[i].type[1] >= PE_MULTIBOARD_HU_MAX_TYPES || !deals[i].weight ||
            deals[i].weight > PE_MULTIBOARD_HU_MAX_WEIGHT - total ||
            !pe_finite_double(deals[i].checked) || !pe_finite_double(deals[i].called) ||
            deals[i].checked < -declared.ante || deals[i].checked > declared.ante ||
            deals[i].called < -declared.starting_stack || deals[i].called > declared.starting_stack) return -1;
        for (size_t j = 0; j < i; ++j)
            if (deals[i].type[0] == deals[j].type[0] && deals[i].type[1] == deals[j].type[1]) return -1;
        total += deals[i].weight;
    }
    for (size_t i = 0; i < count; ++i) saved[i] = deals[i];
    memset(ctx, 0, sizeof(*ctx));
    deals = saved;
    ctx->root.stage = CHANCE;
    ctx->rules = declared;
    ctx->outcome_count = total;
    uint32_t k = 0;
    for (size_t i = 0; i < count; ++i) {
        ctx->deals[i] = deals[i];
        for (unsigned s = 0; s < 8; ++s) {
            ctx->nodes[i][s].deal = (uint16_t)i;
            ctx->nodes[i][s].stage = (uint8_t)s;
        }
        for (uint32_t w = 0; w < deals[i].weight; ++w) ctx->outcomes[k++] = (uint16_t)i;
    }
    for (int p = 0; p < 2; ++p)
        for (int t = 0; t < PE_MULTIBOARD_HU_MAX_TYPES; ++t)
            for (int f = 0; f < 2; ++f) ctx->probability[p][t][f] = 0.5;
    ctx->game.root = &ctx->root;
    ctx->game.user = ctx;
    ctx->game.player_count = 2;
    ctx->game.is_terminal = terminal;
    ctx->game.acting_player = actor;
    ctx->game.action_count = actions;
    ctx->game.infoset_key = key;
    ctx->game.apply_action = action_child;
    ctx->game.action_probability = probability;
    ctx->game.terminal_value = value;
    ctx->game.sample_chance_with_user = sample_chance;
    ctx->game.apply_chance = chance_child;
    ctx->game.chance_outcome_count = chance_count;
    return 0;
}

int pe_multiboard_hu_set_probability(pe_multiboard_hu_t *ctx, int player,
                                     int type, int facing, double p)
{
    if (!ctx || player < 0 || player > 1 || type < 0 || type >= PE_MULTIBOARD_HU_MAX_TYPES ||
        facing < 0 || facing > 1 || !pe_finite_double(p) || p < 0.0 || p > 1.0) return -1;
    ctx->probability[player][type][facing] = p;
    return 0;
}
