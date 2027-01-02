#include <poker_eval/solver/pe_multiboard_multiway.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "../domain/finite_double.h"

#define MAX_NODES PE_MB_MULTI_MAX_NODES
#define STREET_MAX_NODES PE_MB_MULTI_STREET_MAX_NODES
#define STREET_MAX_BYTES PE_MB_MULTI_STREET_MAX_BYTES
#define MAX_CHIPS INT64_C(1000000000000)
typedef struct {
    int64_t contribution[PE_MB_MULTI_MAX_PLAYERS], target;
    int64_t base[PE_MB_MULTI_MAX_PLAYERS];
    unsigned folded, pending;
    int last, street;
    uint64_t history;
} betting_t;
typedef struct {
    int actor, actions, child[2], street;
    uint64_t history;
    double probability[PE_MB_MULTI_MAX_TYPES];
    double *street_probability;
    double *values;
} node_t;
typedef struct { uint16_t deal, node; } cursor_t;
struct pe_mb_multi_context {
    pe_external_game_t game;
    pe_mb_multi_rules_t rules;
    pe_mb_multi_deal_t deals[PE_MB_MULTI_EXT_MAX_DEALS];
    size_t count;
    uint32_t outcome_count;
    uint16_t outcomes[PE_MB_MULTI_MAX_WEIGHT];
    int nodes, tree_capacity, terminals;
    int streets;
    unsigned restrictions;
    size_t allocated;
    pe_mb_multi_boards_runout_t runouts[PE_MB_MULTI_EXT_MAX_DEALS];
    int boards;
    uint16_t observation[PE_MB_MULTI_EXT_MAX_DEALS][3];
    pe_mb_multi_street_policy_fn street_policy;
    pe_mb_multi_boards_policy_fn boards_policy;
    void *street_policy_user;
    node_t *tree;
    cursor_t root, *cursors;
};

static int bits(unsigned mask)
{
    int n = 0;
    while (mask) { mask &= mask - 1u; ++n; }
    return n;
}
static int next_actor(unsigned mask, int last, int n)
{
    for (int d = 1; d <= n; ++d) {
        int p = (last + d) % n;
        if (mask & (1u << p)) return p;
    }
    return -1;
}

static int build(pe_mb_multi_context_t *ctx, betting_t state,
                 pe_mb_multi_settle_fn settle, void *settle_user,
                 pe_mb_multi_policy_fn policy, void *policy_user)
{
    int n = ctx->rules.players;
    if (ctx->streets && (!state.pending || n - bits(state.folded) == 1)) {
        /* Refund unmatched street chips before advancing or settling. */
        int64_t largest = 0, second = 0;
        int leader = -1;
        for (int p = 0; p < n; ++p) {
            int64_t paid = state.contribution[p] - state.base[p];
            if (paid > largest) { second = largest; largest = paid; leader = p; }
            else if (paid > second) second = paid;
        }
        if (leader >= 0) state.contribution[leader] -= largest - second;
        unsigned active = 0;
        for (int p = 0; p < n; ++p)
            if (!(state.folded & (1u << p)) && state.contribution[p] < ctx->rules.stacks[p])
                active |= 1u << p;
        if (n - bits(state.folded) > 1 && bits(active) >= 2 && state.street < 2) {
            ++state.street;
            state.pending = active;
            state.last = ctx->rules.button;
            state.target = 0;
            for (int p = 0; p < n; ++p) state.base[p] = state.contribution[p];
        } else state.pending = 0;
    }
    int max_nodes = ctx->streets ? STREET_MAX_NODES : MAX_NODES;
    if (ctx->nodes >= max_nodes) return -1;
    if (ctx->nodes == ctx->tree_capacity) {
        int capacity=ctx->tree_capacity ? ctx->tree_capacity*2 : 1;
        if (capacity>max_nodes) capacity=max_nodes;
        if (ctx->streets && ctx->allocated + (size_t)capacity*sizeof(*ctx->tree) > STREET_MAX_BYTES)
            return -1;
        node_t *tree=realloc(ctx->tree,(size_t)capacity*sizeof(*tree));
        if (!tree) return -1;
        memset(tree+ctx->tree_capacity,0,(size_t)(capacity-ctx->tree_capacity)*sizeof(*tree));
        ctx->tree=tree; ctx->tree_capacity=capacity;
    }
    int index = ctx->nodes++;
    node_t *node = &ctx->tree[index];
    node->history = state.history;
    node->street = state.street;
    node->actor = -1;
    if (!state.pending || n - bits(state.folded) == 1) {
        int64_t pot = 0;
        size_t bytes = ctx->count*(size_t)n*sizeof(*node->values);
        if (ctx->streets && ctx->allocated + bytes + (size_t)ctx->tree_capacity*sizeof(*ctx->tree) > STREET_MAX_BYTES)
            return -1;
        node->values=calloc(ctx->count*(size_t)n,sizeof(*node->values));
        if (!node->values) return -1;
        ctx->allocated += bytes;
        ++ctx->terminals;
        for (int p = 0; p < n; ++p) pot += state.contribution[p];
        for (size_t d = 0; d < ctx->count; ++d) {
            double awards[PE_MB_MULTI_MAX_PLAYERS] = {0}, sum = 0;
            if (settle(d, state.contribution, state.folded, awards, settle_user)) return -1;
            for (int p = 0; p < n; ++p) {
                if (!pe_finite_double(awards[p]) || awards[p] < 0 ||
                    ((state.folded & (1u << p)) && awards[p] > 0)) return -1;
                sum += awards[p];
                node->values[d*(size_t)n+(size_t)p] = awards[p] - (double)state.contribution[p];
            }
            if (!pe_finite_double(sum) || fabs(sum - (double)pot) > 1e-7 + 1e-12 * (double)pot)
                return -1;
        }
        return index;
    }
    int actor = next_actor(state.pending, state.last, n);
    if (actor < 0) return -1;
    int64_t pot = 0, remaining = ctx->rules.stacks[actor] - state.contribution[actor];
    for (int p = 0; p < n; ++p) pot += state.contribution[p];
    node->actor = actor;
    node->actions = 2;
    if (state.target && (ctx->restrictions & PE_MB_RESTRICT_FOLD_OR_ALLIN)) {
        int64_t owed = state.target - (state.contribution[actor] -
            (ctx->streets ? state.base[actor] : ctx->rules.ante));
        if (remaining > owed) node->actions = 1;
    }
    if (!state.target && ((ctx->rules.limit == PE_MB_MULTI_PL && remaining > pot) ||
        (ctx->rules.limit == PE_MB_MULTI_FL && remaining > ctx->rules.fixed_raise)))
        node->actions = 1;
    for (int t = 0; t < PE_MB_MULTI_MAX_TYPES; ++t) node->probability[t] = -1;
    if (node->actions == 2 && ctx->streets && (ctx->street_policy || ctx->boards_policy)) {
        size_t bytes = ctx->count * sizeof(double);
        if (ctx->allocated + bytes + (size_t)ctx->tree_capacity*sizeof(*ctx->tree) > STREET_MAX_BYTES)
            return -1;
        node->street_probability = malloc(bytes);
        if (!node->street_probability) return -1;
        ctx->allocated += bytes;
        for (size_t d = 0; d < ctx->count; ++d) {
            size_t prior = 0;
            for (; prior < d; ++prior)
                if (ctx->observation[prior][state.street] == ctx->observation[d][state.street] &&
                    ctx->deals[prior].type[actor] == ctx->deals[d].type[actor]) break;
            if (prior < d) node->street_probability[d] = node->street_probability[prior];
            else {
                uint8_t visible[8] = {255,255,255,255,255,255,255,255};
                for (int b = 0; b < ctx->boards; ++b) {
                    if (state.street >= 1) visible[b] = ctx->runouts[d].turn[b];
                    if (state.street >= 2) visible[b + (ctx->boards_policy ? 4 : 2)] = ctx->runouts[d].river[b];
                }
                double p = ctx->boards_policy
                    ? ctx->boards_policy(actor, ctx->deals[d].type[actor], state.history,
                                         state.street, visible, ctx->street_policy_user)
                    : ctx->street_policy(actor, ctx->deals[d].type[actor], state.history,
                                         state.street, visible, ctx->street_policy_user);
                if (!pe_finite_double(p) || p < 0 || p > 1) return -1;
                node->street_probability[d] = p;
            }
        }
    } else if (node->actions == 2) for (size_t d = 0; d < ctx->count; ++d) {
        uint8_t t = ctx->deals[d].type[actor];
        if (node->probability[t] < 0) {
            double p = policy ? policy(actor, t, state.history, policy_user) : 0.5;
            if (!pe_finite_double(p) || p < 0 || p > 1) return -1;
            node->probability[t] = p;
        }
    }
    int action_count=node->actions;
    for (int a = 0; a < action_count; ++a) {
        betting_t next = state;
        next.pending &= ~(1u << actor);
        next.last = actor;
        next.history = (state.history << 1) | (unsigned)a;
        if (state.target) {
            if (!a) next.folded |= 1u << actor;
            else {
                int64_t owed = state.target - (state.contribution[actor] -
                    (ctx->streets ? state.base[actor] : ctx->rules.ante));
                next.contribution[actor] += owed < remaining ? owed : remaining;
            }
        } else if (a) {
            next.contribution[actor] += remaining;
            next.target = remaining;
            next.pending = 0;
            for (int p = 0; p < n; ++p)
                if (p != actor && !(next.folded & (1u << p)) &&
                    next.contribution[p] < ctx->rules.stacks[p] &&
                    next.contribution[p] - (ctx->streets ? next.base[p] : ctx->rules.ante) < next.target)
                    next.pending |= 1u << p;
        }
        int child = build(ctx, next, settle, settle_user, policy, policy_user);
        if (child < 0) return -1;
        /* Recursive construction can grow and relocate the tree. */
        ctx->tree[index].child[a] = child;
    }
    return index;
}

static int is_terminal(const void *s, void *u)
{
    pe_mb_multi_context_t *c = u;
    return s != &c->root && c->tree[((const cursor_t *)s)->node].actor < 0;
}
static int actor(const void *s, void *u)
{
    pe_mb_multi_context_t *c = u;
    return s == &c->root ? -1 : c->tree[((const cursor_t *)s)->node].actor;
}
static uint16_t actions(const void *s, void *u)
{
    pe_mb_multi_context_t *c = u;
    return s == &c->root ? 0u : (uint16_t)c->tree[((const cursor_t *)s)->node].actions;
}
static uint64_t infoset(const void *s, void *u)
{
    pe_mb_multi_context_t *c = u;
    const cursor_t *v = s;
    int p = actor(s, u);
    if (p >= 0 && c->streets) {
        int street = c->tree[v->node].street;
        uint64_t observation = c->observation[v->deal][street];
        /* Preserve the original keys for the first 256 observations. */
        return ((uint64_t)(v->node + 1) << 16) |
            ((observation & 255u) << 8) | ((observation >> 8) << 48) |
            ((uint64_t)p << 4) | c->deals[v->deal].type[p];
    }
    return p < 0 ? 0 : (c->tree[v->node].history << 8) | ((uint64_t)p << 4) | c->deals[v->deal].type[p];
}
static const void *apply(const void *s, uint16_t a, void *u)
{
    pe_mb_multi_context_t *c = u;
    const cursor_t *v = s;
    if (s == &c->root || a >= actions(s, u)) return NULL;
    return &c->cursors[(size_t)v->deal*c->nodes+c->tree[v->node].child[a]];
}
static double probability(const void *s, uint64_t key, uint16_t a, void *u)
{
    pe_mb_multi_context_t *c = u;
    const cursor_t *v = s;
    int p = actor(s, u);
    (void)key;
    if (p < 0 || a >= actions(s, u)) return 0;
    if (actions(s, u) == 1) return 1;
    double q = c->tree[v->node].street_probability
        ? c->tree[v->node].street_probability[v->deal]
        : c->tree[v->node].probability[c->deals[v->deal].type[p]];
    return a ? q : 1 - q;
}
static double value(const void *s, int p, void *u)
{
    pe_mb_multi_context_t *c = u;
    const cursor_t *v = s;
    return c->tree[v->node].values[(size_t)v->deal*c->rules.players+p];
}
static uint32_t chance_count(const void *s, void *u)
{
    pe_mb_multi_context_t *c = u;
    return s == &c->root ? c->outcome_count : 0;
}
static const void *chance_child(const void *s, int i, void *u)
{
    pe_mb_multi_context_t *c = u;
    if (s != &c->root || i < 0 || (uint32_t)i >= c->outcome_count) return NULL;
    return &c->cursors[(size_t)c->outcomes[i]*c->nodes];
}
static int sample(const void *s, pe_rng_t *rng, pe_chance_sample_t *out, void *u)
{
    pe_mb_multi_context_t *c = u;
    if (!rng || !out) return -1;
    if (s != &c->root) return 1;
    out->outcome = (int)pe_rng_below(rng, c->outcome_count);
    out->importance_ratio = 1;
    return 0;
}
static size_t footprint(void *u)
{
    const pe_mb_multi_context_t *c=u;
    return sizeof(*c)+(size_t)c->tree_capacity*sizeof(*c->tree)
        +c->count*(size_t)c->nodes*sizeof(*c->cursors)
        +c->allocated;
}

static int8_t street_of(const void *s, void *u)
{
    pe_mb_multi_context_t *c = u;
    return s == &c->root ? -1 : (int8_t)(1 + c->tree[((const cursor_t *)s)->node].street);
}

static pe_mb_multi_context_t *create_internal(const pe_mb_multi_rules_t *r,
    const pe_mb_multi_deal_t *deals, size_t count, pe_mb_multi_settle_fn settle,
    void *settle_user, pe_mb_multi_policy_fn policy, void *policy_user,
    const pe_mb_multi_runout_t *runouts, pe_mb_multi_street_policy_fn street_policy,
    void *street_user, unsigned restrictions,
    const pe_mb_multi_boards_runout_t *board_runouts, int boards,
    pe_mb_multi_boards_policy_fn boards_policy)
{
    if ((restrictions & ~PE_MB_RESTRICT_FOLD_OR_ALLIN) ||
        !r || !deals || !settle || !count || count > PE_MB_MULTI_EXT_MAX_DEALS ||
        r->players < ((runouts || board_runouts) ? 2 : 3) || r->players > PE_MB_MULTI_MAX_PLAYERS || r->button < 0 ||
        r->button >= r->players || r->ante <= 0 || r->ante > MAX_CHIPS ||
        r->limit < PE_MB_MULTI_NL || r->limit > PE_MB_MULTI_FL ||
        (r->limit == PE_MB_MULTI_FL ? r->fixed_raise <= 0 || r->fixed_raise > MAX_CHIPS : r->fixed_raise != 0)) return NULL;
    betting_t initial = {0};
    initial.last = r->button; initial.history = 1;
    for (int p = 0; p < r->players; ++p) {
        if (r->stacks[p] <= 0 || r->stacks[p] > MAX_CHIPS) return NULL;
        initial.contribution[p] = r->stacks[p] < r->ante ? r->stacks[p] : r->ante;
        if (r->stacks[p] > r->ante) initial.pending |= 1u << p;
    }
    if (bits(initial.pending) < 2) initial.pending = 0;
    uint32_t total = 0;
    for (size_t d = 0; d < count; ++d) {
        if (!deals[d].weight || deals[d].weight > PE_MB_MULTI_MAX_WEIGHT - total) return NULL;
        total += deals[d].weight;
        for (int p = 0; p < r->players; ++p) if (deals[d].type[p] >= PE_MB_MULTI_MAX_TYPES) return NULL;
    }
    pe_mb_multi_context_t *c = calloc(1, sizeof(*c));
    if (!c) return NULL;
    c->rules = *r; c->count = count; c->outcome_count = total;
    c->streets = runouts != NULL || board_runouts != NULL;
    c->boards = board_runouts ? boards : 2;
    c->restrictions = restrictions;
    c->street_policy = street_policy;
    c->boards_policy = boards_policy;
    c->street_policy_user = street_user;
    for (size_t d = 0; d < count; ++d) {
        c->deals[d] = deals[d];
        if (runouts || board_runouts) {
            for (int b = 0; b < c->boards; ++b) {
                c->runouts[d].turn[b] = board_runouts ? board_runouts[d].turn[b] : runouts[d].turn[b];
                c->runouts[d].river[b] = board_runouts ? board_runouts[d].river[b] : runouts[d].river[b];
            }
            for (int k = 0; k < 2 * c->boards; ++k) {
                unsigned card = k < c->boards ? c->runouts[d].turn[k] : c->runouts[d].river[k-c->boards];
                /* Check uniqueness within the public runout. The caller
                   validates it against private cards and the fixed flop. */
                if (card >= 52) { pe_mb_multi_destroy(c); return NULL; }
                for (int j = 0; j < k; ++j) {
                    unsigned previous = j < c->boards ? c->runouts[d].turn[j] : c->runouts[d].river[j-c->boards];
                    if (card == previous) { pe_mb_multi_destroy(c); return NULL; }
                }
            }
            for (int street = 1; street <= 2; ++street) {
                size_t first = 0;
                for (; first < d; ++first)
                    if (!memcmp(c->runouts[first].turn, c->runouts[d].turn, (size_t)c->boards) &&
                        (street == 1 || !memcmp(c->runouts[first].river, c->runouts[d].river, (size_t)c->boards))) break;
                c->observation[d][street] = (uint16_t)first;
            }
        }
    }
    if (c->streets) for (int p = 0; p < r->players; ++p) initial.base[p] = initial.contribution[p];
    if (build(c, initial, settle, settle_user, policy, policy_user) != 0) {
        pe_mb_multi_destroy(c); return NULL;
    }
    size_t cursor_bytes = count*(size_t)c->nodes*sizeof(*c->cursors);
    if (c->streets && sizeof(*c) + c->allocated + (size_t)c->tree_capacity*sizeof(*c->tree)
        + cursor_bytes > STREET_MAX_BYTES) { pe_mb_multi_destroy(c); return NULL; }
    c->cursors=calloc(count*(size_t)c->nodes,sizeof(*c->cursors));
    if (!c->cursors) { pe_mb_multi_destroy(c); return NULL; }
    uint32_t k = 0;
    for (size_t d = 0; d < count; ++d) {
        for (int i = 0; i < c->nodes; ++i) {
            cursor_t *cursor=&c->cursors[d*(size_t)c->nodes+i];
            cursor->deal=(uint16_t)d; cursor->node=(uint16_t)i;
        }
        for (uint32_t w = 0; w < deals[d].weight; ++w) c->outcomes[k++] = (uint16_t)d;
    }
    c->game.root = &c->root; c->game.user = c; c->game.player_count = (uint8_t)r->players;
    c->game.is_terminal = is_terminal; c->game.acting_player = actor;
    c->game.action_count = actions; c->game.infoset_key = infoset; c->game.apply_action = apply;
    c->game.action_probability = probability; c->game.terminal_value = value;
    c->game.sample_chance_with_user = sample; c->game.apply_chance = chance_child;
    c->game.chance_outcome_count = chance_count;
    c->game.footprint_bytes = footprint;
    if (c->streets) c->game.street_of = street_of;
    return c;
}

static pe_mb_multi_context_t *create(const pe_mb_multi_rules_t *r,
    const pe_mb_multi_deal_t *deals, size_t count, pe_mb_multi_settle_fn settle,
    void *settle_user, pe_mb_multi_policy_fn policy, void *policy_user,
    const pe_mb_multi_runout_t *runouts, pe_mb_multi_street_policy_fn street_policy,
    void *street_user, unsigned restrictions)
{
    return create_internal(r, deals, count, settle, settle_user, policy, policy_user,
        runouts, street_policy, street_user, restrictions, NULL, 2, NULL);
}

pe_mb_multi_context_t *pe_mb_multi_create(const pe_mb_multi_rules_t *r,
    const pe_mb_multi_deal_t *deals, size_t count, pe_mb_multi_settle_fn settle,
    void *settle_user, pe_mb_multi_policy_fn policy, void *policy_user)
{
    return create(r, deals, count, settle, settle_user, policy, policy_user, NULL, NULL, NULL, 0u);
}

pe_mb_multi_context_t *pe_mb_multi_create_streets(const pe_mb_multi_rules_t *r,
    const pe_mb_multi_deal_t *deals, const pe_mb_multi_runout_t *runouts,
    size_t count, pe_mb_multi_settle_fn settle, void *settle_user,
    pe_mb_multi_street_policy_fn policy, void *policy_user)
{
    if (!runouts) return NULL;
    return create(r, deals, count, settle, settle_user, NULL, NULL, runouts, policy, policy_user, 0u);
}

pe_mb_multi_context_t *pe_mb_multi_create_streets_restricted(
    const pe_mb_multi_rules_t *rules, const pe_mb_multi_deal_t *deals,
    const pe_mb_multi_runout_t *runouts, size_t count,
    pe_mb_multi_settle_fn settle, void *settle_user,
    pe_mb_multi_street_policy_fn policy, void *policy_user, unsigned restrictions)
{
    if (!runouts) return NULL;
    return create(rules, deals, count, settle, settle_user, NULL, NULL,
                  runouts, policy, policy_user, restrictions);
}
const pe_external_game_t *pe_mb_multi_game(pe_mb_multi_context_t *c) { return c ? &c->game : NULL; }
void pe_mb_multi_destroy(pe_mb_multi_context_t *c)
{
    if (c) {
        for (int i=0;i<c->nodes;++i) {
            free(c->tree[i].values);
            free(c->tree[i].street_probability);
        }
        free(c->tree); free(c->cursors); free(c);
    }
}

typedef struct {
    const pe_mb_multi_rules_t *rules;
    const pe_mb_multi_ranks_t *ranks;
    int boards, hilo;
    const pe_mb_board_weights_t *weights;
    size_t pot_rows;
} ranked_settlement_t;

static int valid_board_weights(const pe_mb_board_weights_t *weights, size_t rows,
                               int players, int boards)
{
    return players >= 2 && rows > 0 && pe_mb_board_weights_valid(
        weights, rows, (size_t)players - 1u, boards);
}

static int settle_ranked(size_t deal, const int64_t *contributions, uint32_t folded,
                         double *awards, void *user)
{
    const ranked_settlement_t *s = user;
    pe_mb_settle_input_t input = {0};
    pe_mb_settle_result_t result;
    input.players = s->rules->players;
    input.button = s->rules->button;
    input.boards = s->boards;
    input.hilo = s->hilo;
    input.folded = folded;
    for (int p = 0; p < input.players; ++p) input.contributions[p] = contributions[p];
    for (int b = 0; b < input.boards; ++b) {
        input.low_qualified[b] = s->ranks[deal].low_qualified[b];
        for (int p = 0; p < input.players; ++p) {
            input.high[b][p] = s->ranks[deal].high[b][p];
            input.low[b][p] = s->ranks[deal].low[b][p];
        }
    }
    if (pe_mb_settle(&input, &result)) return -1;
    if (s->weights && ((size_t)result.pots > s->pot_rows ||
        pe_mb_settle_weighted(&input, s->weights, (size_t)result.pots, &result))) return -1;
    for (int p = 0; p < input.players; ++p) awards[p] = (double)result.awards[p];
    return 0;
}

pe_mb_multi_context_t *pe_mb_multi_create_streets_ranked(const pe_mb_multi_rules_t *rules,
    const pe_mb_multi_deal_t *deals, const pe_mb_multi_runout_t *runouts,
    const pe_mb_multi_ranks_t *ranks, size_t count, int hilo,
    pe_mb_multi_street_policy_fn policy, void *policy_user)
{
    return pe_mb_multi_create_streets_ranked_restricted(rules, deals, runouts, ranks,
        count, hilo, policy, policy_user, 0u);
}

pe_mb_multi_context_t *pe_mb_multi_create_streets_ranked_restricted(
    const pe_mb_multi_rules_t *rules, const pe_mb_multi_deal_t *deals,
    const pe_mb_multi_runout_t *runouts, const pe_mb_multi_ranks_t *ranks,
    size_t count, int hilo, pe_mb_multi_street_policy_fn policy,
    void *policy_user, unsigned restrictions)
{
    if (!rules || !deals || !runouts || !ranks || !count || count > PE_MB_MULTI_EXT_MAX_DEALS ||
        rules->players < 2 || rules->players > PE_MB_MULTI_MAX_PLAYERS ||
        (hilo != 0 && hilo != 1)) return NULL;
    uint32_t seats = (1u << rules->players) - 1u;
    for (size_t d = 0; d < count; ++d)
        for (int b = 0; b < 2; ++b)
            if ((ranks[d].low_qualified[b] & ~seats) || (!hilo && ranks[d].low_qualified[b]))
                return NULL;
    ranked_settlement_t settlement = {rules, ranks, 2, hilo, NULL, 0};
    return pe_mb_multi_create_streets_restricted(rules, deals, runouts, count, settle_ranked,
                                       &settlement, policy, policy_user, restrictions);
}

pe_mb_multi_context_t *pe_mb_multi_create_ranked(const pe_mb_multi_rules_t *rules,
    const pe_mb_multi_deal_t *deals, const pe_mb_multi_ranks_t *ranks, size_t count,
    int boards, int hilo, pe_mb_multi_policy_fn policy, void *policy_user)
{
    if (!rules || !deals || !ranks || !count || count > PE_MB_MULTI_EXT_MAX_DEALS ||
        rules->players < 3 || rules->players > PE_MB_MULTI_MAX_PLAYERS ||
        boards < 2 || boards > PE_MB_SETTLE_BOARDS || (hilo != 0 && hilo != 1)) return NULL;
    uint32_t seats = (1u << rules->players) - 1u;
    for (size_t d = 0; d < count; ++d)
        for (int b = 0; b < boards; ++b)
            if ((ranks[d].low_qualified[b] & ~seats) || (!hilo && ranks[d].low_qualified[b]))
                return NULL;
    ranked_settlement_t settlement = {rules, ranks, boards, hilo, NULL, 0};
    return pe_mb_multi_create(rules, deals, count, settle_ranked, &settlement, policy, policy_user);
}

pe_mb_multi_context_t *pe_mb_multi_create_ranked_weighted(const pe_mb_multi_rules_t *rules,
    const pe_mb_multi_deal_t *deals, const pe_mb_multi_ranks_t *ranks, size_t count,
    int boards, int hilo, const pe_mb_board_weights_t *weights, size_t pot_rows,
    pe_mb_multi_policy_fn policy, void *policy_user)
{
    return pe_mb_multi_create_ranked_weighted_restricted(rules, deals, ranks, count,
        boards, hilo, weights, pot_rows, policy, policy_user, 0u);
}

pe_mb_multi_context_t *pe_mb_multi_create_ranked_weighted_restricted(const pe_mb_multi_rules_t *rules,
    const pe_mb_multi_deal_t *deals, const pe_mb_multi_ranks_t *ranks, size_t count,
    int boards, int hilo, const pe_mb_board_weights_t *weights, size_t pot_rows,
    pe_mb_multi_policy_fn policy, void *policy_user, unsigned restrictions)
{
    if (!rules || !deals || !ranks || !count || count > PE_MB_MULTI_EXT_MAX_DEALS ||
        rules->players < 3 || rules->players > PE_MB_MULTI_MAX_PLAYERS ||
        boards < 2 || boards > PE_MB_SETTLE_BOARDS || (hilo != 0 && hilo != 1) ||
        !valid_board_weights(weights, pot_rows, rules->players, boards)) return NULL;
    uint32_t seats = (1u << rules->players) - 1u;
    for (size_t d = 0; d < count; ++d)
        for (int b = 0; b < boards; ++b)
            if ((ranks[d].low_qualified[b] & ~seats) || (!hilo && ranks[d].low_qualified[b]))
                return NULL;
    ranked_settlement_t settlement = {rules, ranks, boards, hilo, weights, pot_rows};
    return create(rules, deals, count, settle_ranked, &settlement, policy, policy_user,
                  NULL, NULL, NULL, restrictions);
}

pe_mb_multi_context_t *pe_mb_multi_create_streets_ranked_weighted_restricted(
    const pe_mb_multi_rules_t *rules, const pe_mb_multi_deal_t *deals,
    const pe_mb_multi_runout_t *runouts, const pe_mb_multi_ranks_t *ranks,
    size_t count, int hilo, const pe_mb_board_weights_t *weights, size_t pot_rows,
    pe_mb_multi_street_policy_fn policy, void *policy_user, unsigned restrictions)
{
    if (!rules || !deals || !runouts || !ranks || !count || count > PE_MB_MULTI_EXT_MAX_DEALS ||
        rules->players < 2 || rules->players > PE_MB_MULTI_MAX_PLAYERS || (hilo != 0 && hilo != 1) ||
        !valid_board_weights(weights, pot_rows, rules->players, 2)) return NULL;
    uint32_t seats = (1u << rules->players) - 1u;
    for (size_t d = 0; d < count; ++d)
        for (int b = 0; b < 2; ++b)
            if ((ranks[d].low_qualified[b] & ~seats) || (!hilo && ranks[d].low_qualified[b]))
                return NULL;
    ranked_settlement_t settlement = {rules, ranks, 2, hilo, weights, pot_rows};
    return pe_mb_multi_create_streets_restricted(rules, deals, runouts, count, settle_ranked,
                                       &settlement, policy, policy_user, restrictions);
}

pe_mb_multi_context_t *pe_mb_multi_create_streets_ranked_boards_restricted(
    const pe_mb_multi_rules_t *rules, const pe_mb_multi_deal_t *deals,
    const pe_mb_multi_boards_runout_t *runouts, const pe_mb_multi_ranks_t *ranks,
    size_t count, int boards, int hilo, const pe_mb_board_weights_t *weights,
    size_t pot_rows, pe_mb_multi_boards_policy_fn policy, void *policy_user,
    unsigned restrictions)
{
    if (!rules || !deals || !runouts || !ranks || !count || count > PE_MB_MULTI_EXT_MAX_DEALS ||
        rules->players < 2 || rules->players > PE_MB_MULTI_MAX_PLAYERS ||
        boards < 2 || boards > PE_MB_SETTLE_BOARDS || (hilo != 0 && hilo != 1) ||
        (weights ? (!pot_rows || !valid_board_weights(weights, pot_rows, rules->players, boards))
                 : pot_rows != 0)) return NULL;
    uint32_t seats = (1u << rules->players) - 1u;
    for (size_t d = 0; d < count; ++d)
        for (int b = 0; b < boards; ++b)
            if ((ranks[d].low_qualified[b] & ~seats) || (!hilo && ranks[d].low_qualified[b]))
                return NULL;
    ranked_settlement_t settlement = {rules, ranks, boards, hilo, weights, pot_rows};
    return create_internal(rules, deals, count, settle_ranked, &settlement, NULL, NULL,
        NULL, NULL, policy_user, restrictions, runouts, boards, policy);
}
