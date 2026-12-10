/* preflop_allin_game.c - production preflop game over sampled deals (Lane B)
 *
 * Model: one complete preflop betting street over sampled private deals.
 * Hold'em and Omaha 4/5/6 are supported for two to six players. Terminals
 * are fold-outs or called pots resolved as an all-in showdown with boards
 * sampled deterministically per deal, so MCCFR iterations see a stable value
 * for a given deal.
 */

#include <poker_eval/solver/pe_preflop_allin_game.h>
#include <poker_eval/engine/solvers/cfr/board_canonical.h>
#include <poker_eval/engine/solvers/cfr/board_texture.h>

#include <poker_eval/engine/solvers/cfr/mpf_tree.h>

#include <poker_eval/core/cardmask_compat.h>
#include <poker_eval/core/eval_context.h>
#include <poker_eval/core/pcg_rng.h>
#include <poker_eval/games/eval_omaha.h>
#include <poker_eval/solver/pe_holdem_round.h>
#include <poker_eval/solver/pe_range.h>

#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PREFLOP_FNV_OFFSET 0xcbf29ce484222325ULL
#define PREFLOP_FNV_PRIME 0x100000001b3ULL
#define PREFLOP_EPSILON 1e-6
#define PREFLOP_MAX_ACTIONS 16
#define PREFLOP_DESC_TEXT 192

/* A description holds only what cannot be recomputed.  The context line, the
 * hand string and the action labels used to be stored here as well, 1216 of
 * the record's 1728 bytes, and every one of them is a formatting of `state`
 * that preflop_desc_format below reproduces on demand.  An uncapped run
 * materialises tens of millions of these, so the strings were most of the
 * solver's memory -- paid on every infoset the solve ever sees, to serve the
 * handful of rows a report actually prints. */
typedef struct
{
    uint64_t key;
    pe_preflop_betting_state_t state;
} preflop_infodesc_t;

typedef struct
{
    uint64_t key;
    uint32_t index; /* desc_count + 1; 0 marks the slot empty */
} preflop_desc_slot_t;

struct pe_preflop_allin_game_t
{
    pe_preflop_allin_rules_t rules;
    pe_range_t *const *ranges;
    pe_holdem_combo_t *holdem_combo_owned[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    pe_omaha_combo_t *omaha_combo_owned[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    pe_holdem_range_t holdem_ranges[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    pe_omaha_range_t omaha_ranges[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    pe_preflop_deal_sampler_t sampler;
    /* Every legal root deal, player_count masks per deal, when the root deal
     * is the game's only chance event and all deals are equally likely
     * (preflop_root_deals_build).  NULL leaves the game sampled only.  It is
     * what lets the exact best response (#233) walk a river-root game: the
     * sampled one decides from a dealt history and sees the opponents' cards
     * (#579). */
    mask_t *root_deals;
    size_t root_deal_count;
    pe_betting_rules_t betting_rules;
    pe_preflop_betting_state_t root_betting;
    pe_preflop_betting_ops_t ops;
    pe_preflop_betting_game_t betting_game;
    pe_external_game_t external;
    pe_storage_t *storage;
    int average_policy;
    int average_policy_uniform_fallback;
    EvalContext *eval_ctx;
    /* Descriptions live in fixed-size chunks rather than one array.  A
     * description is ~1.3 KB and a long solve materialises millions of them,
     * so doubling a single block meant repeatedly copying gigabytes; the
     * chunks never move. */
    preflop_infodesc_t **desc_chunks;
    size_t desc_chunk_count;
    size_t desc_count;
    /* Open-addressed key -> desc_index+1 map (slot == 0 means empty).
     * Without it preflop_record_desc scanned every description already
     * recorded on every infoset visit, which is quadratic in the number of
     * infosets and was the dominant cost of a long solve.
     *
     * The slot carries its own copy of the key.  Probing through the
     * descriptions instead would read one 1.3 KB record per probe, scattered
     * over gigabytes: a cache and TLB miss each time, which cost more than
     * the scan it replaced once the table stopped fitting in cache. */
    preflop_desc_slot_t *desc_index;
    size_t desc_index_mask;
    size_t desc_limit_bytes;   /* 0 = unbounded */
    int desc_limited;          /* set once the bound stopped a recording */
    /* Seat each tree node acts for, replayed through the betting engine
     * (rules.tree_actors_from_betting); NULL keeps the tree's own labels. */
    int *tree_actor;
};

#define PREFLOP_DESC_CHUNK 1024u

static preflop_infodesc_t *preflop_desc_at(const pe_preflop_allin_game_t *game,
                                           size_t index)
{
    return &game->desc_chunks[index / PREFLOP_DESC_CHUNK]
                             [index % PREFLOP_DESC_CHUNK];
}

/* Make room for description `index`, allocating a chunk when it starts one. */
static int preflop_desc_reserve(pe_preflop_allin_game_t *game, size_t index)
{
    size_t chunk = index / PREFLOP_DESC_CHUNK;
    if (chunk < game->desc_chunk_count && game->desc_chunks[chunk])
        return 0;
    if (chunk >= game->desc_chunk_count)
    {
        size_t capacity = game->desc_chunk_count ? game->desc_chunk_count * 2u
                                                 : 16u;
        preflop_infodesc_t **grown;
        while (capacity <= chunk)
            capacity *= 2u;
        grown = (preflop_infodesc_t **)realloc(
            game->desc_chunks, capacity * sizeof(*grown));
        if (!grown)
            return -1;
        game->desc_chunks = grown;
        for (size_t i = game->desc_chunk_count; i < capacity; ++i)
            game->desc_chunks[i] = NULL;
        game->desc_chunk_count = capacity;
    }
    if (!game->desc_chunks[chunk])
    {
        game->desc_chunks[chunk] = (preflop_infodesc_t *)calloc(
            PREFLOP_DESC_CHUNK, sizeof(preflop_infodesc_t));
        if (!game->desc_chunks[chunk])
            return -1;
    }
    return 0;
}

/* Descriptions plus the map that indexes them.  This counts what the game
 * asked for, not what the allocator took: measured against a real solve it
 * lands ~15% under RSS, the difference being allocator overhead and the fixed
 * cost of the tree and eval contexts.  A budget set against it should leave
 * headroom, which is why the default is a fraction of RAM and not all of it. */
static size_t preflop_footprint_total(const pe_preflop_allin_game_t *game)
{
    size_t total;
    if (!game)
        return 0u;
    total = game->desc_count * sizeof(preflop_infodesc_t);
    total += game->desc_chunk_count * sizeof(preflop_infodesc_t *);
    if (game->desc_index)
        total += (game->desc_index_mask + 1u) * sizeof(preflop_desc_slot_t);
    return total;
}

static size_t preflop_footprint_bytes(void *user)
{
    /* The external game's `user` is the betting game (that is what
     * pe_preflop_betting_game_init puts there); the allin game is one hop
     * further, in its `user`.  Every other callback here arrives through the
     * betting ops and is handed the allin game directly, which is why this
     * one looks different. */
    const pe_preflop_betting_game_t *betting_game = user;
    return preflop_footprint_total(betting_game ? betting_game->user : NULL);
}

static int tree_action_to_semantic(const mpf_tree_node_t *node, int index,
                                   pe_action_t *out)
{
    const mpf_tree_action_t *source;
    if (!node || !out || index < 0 || index >= node->action_count)
        return -1;
    source = &node->actions[index];
    memset(out, 0, sizeof(*out));
    switch (source->type)
    {
    case MPF_TREE_ACTION_FOLD:
        out->kind = PE_ACTION_FOLD;
        return 0;
    case MPF_TREE_ACTION_CALL:
        out->kind = PE_ACTION_CALL;
        return 0;
    case MPF_TREE_ACTION_RAISE:
        if (source->size_index < 0 || source->size_index >= node->bet_size_count)
            return -1;
        if (fabs(node->bet_sizes[source->size_index] - (-1.0)) < PREFLOP_EPSILON)
        {
            out->kind = PE_ACTION_ALL_IN;
            return 0;
        }
        out->kind = PE_ACTION_RAISE;
        out->size_index = source->size_index;
        if (fabs(node->bet_sizes[source->size_index] - (-2.0)) < PREFLOP_EPSILON)
        {
            out->amount_kind = PE_AMOUNT_MINIMUM;
            out->amount = 0.0;
        }
        else if (node->use_pot_sizing)
        {
            out->amount_kind = PE_AMOUNT_POT_FRACTION;
            out->amount = node->bet_sizes[source->size_index];
        }
        else
        {
            out->amount_kind = PE_AMOUNT_CHIPS;
            out->amount = node->bet_sizes[source->size_index];
        }
        return 0;
    case MPF_TREE_ACTION_CHANCE:
    case MPF_TREE_ACTION_TERMINAL:
        return -1;
    default:
        return -1;
    }
}

/* Tree action semantics depend on the betting state it is played in.
 *
 * Monker-style trees name the aggressive edge "raise" and the passive one
 * "call" on every street, but the betting state machine distinguishes
 * bet/check (nothing outstanding) from raise/call (a live bet).  Preflop
 * the big blind always leaves something to call, so only CALL -> CHECK ever
 * fired; a flop/turn/river root opens with to_call == 0, where an unmapped
 * "raise" is rejected as illegal and the node collapses to a single check.
 * Translate both edges here so the tree means the same thing on any street.
 *
 * Note the two conversions read different quantities, matching what
 * pe_betting_action_is_legal() checks: CHECK is about this player's own
 * outstanding amount, BET about whether anyone has bet this round at all. */
static int tree_action_to_semantic_in_state(const mpf_tree_node_t *node,
                                            int index,
                                            const pe_betting_state_t *betting,
                                            pe_action_t *out)
{
    int actor;
    double contribution;
    double outstanding;

    if (tree_action_to_semantic(node, index, out) != 0)
        return -1;
    if (!betting)
        return 0;
    actor = betting->to_act;
    contribution = actor >= 0 ? betting->round_contrib[actor] : 0.0;
    outstanding = betting->to_call > contribution
                      ? betting->to_call - contribution : 0.0;
    if (out->kind == PE_ACTION_CALL && outstanding <= PREFLOP_EPSILON)
        out->kind = PE_ACTION_CHECK;
    /* A tree "call" by a seat the wager covers puts in what it has left.
     * The engine refuses a CALL it cannot pay in full, so without this a
     * short stack facing a bigger shove could only fold; an all-in below
     * the bet is the engine's short call and reopens nothing. */
    else if (out->kind == PE_ACTION_CALL && actor >= 0 &&
             outstanding > betting->stack[actor] + PREFLOP_EPSILON)
        out->kind = PE_ACTION_ALL_IN;
    else if (out->kind == PE_ACTION_RAISE && betting->to_call <= PREFLOP_EPSILON)
    {
        out->kind = PE_ACTION_BET;
    }
    return 0;
}

static const mpf_tree_node_t *preflop_tree_node(
    const pe_preflop_allin_game_t *game,
    const pe_preflop_betting_state_t *state)
{
    if (!game || !state || !game->rules.tree || state->tree_node_index < 0 ||
        state->tree_node_index >= game->rules.tree->node_count)
        return NULL;
    return &game->rules.tree->nodes[state->tree_node_index];
}

/* The seat a tree node acts for: the replayed one when the game derived it,
 * else the label the tree carries. */
static int preflop_tree_actor(const pe_preflop_allin_game_t *game,
                              int node_index)
{
    if (game->tree_actor)
        return game->tree_actor[node_index];
    return game->rules.tree->nodes[node_index].acting_player;
}

/* Replay the tree from `betting` through the betting engine, recording at
 * each decision node the seat the engine hands the action to.  A tree whose
 * file stores no actor (Monker) can only label a node "the next seat", which
 * is wrong as soon as the action wraps past a folded or all-in player; the
 * engine skips those seats, so its answer is the one play will meet.  The
 * walk stays on the node's street: a street change is dealt by the game. */
static void preflop_replay_tree_actors(pe_preflop_allin_game_t *game,
                                       int node_index,
                                       const pe_betting_state_t *betting,
                                       int street, int depth)
{
    const mpf_tree_def_t *tree = game->rules.tree;
    const mpf_tree_node_t *node;

    if (node_index < 0 || node_index >= tree->node_count ||
        depth > tree->node_count)
        return;
    node = &tree->nodes[node_index];
    if (node->type != MPF_TREE_NODE_PLAYER || (int)node->street != street ||
        betting->terminal || betting->round_complete || betting->to_act < 0)
        return;
    game->tree_actor[node_index] = betting->to_act;
    for (int i = 0; i < node->action_count; ++i)
    {
        pe_action_t action;
        pe_betting_state_t child;
        if (tree_action_to_semantic_in_state(node, i, betting, &action) != 0 ||
            pe_betting_apply_action(betting, &game->betting_rules, &action,
                                    &child) != PE_BETTING_OK)
            continue;
        preflop_replay_tree_actors(game, node->actions[i].next_index, &child,
                                   street, depth + 1);
    }
}

/* ------------------------------------------------------------------ *
 * Hashing helpers
 * ------------------------------------------------------------------ */

static uint64_t preflop_mix_u64(uint64_t hash, uint64_t value)
{
    hash ^= value;
    hash *= PREFLOP_FNV_PRIME;
    return hash;
}

static uint64_t preflop_quantize(double chips)
{
    return (uint64_t)llround(chips * 2.0);
}

static unsigned preflop_card_count(StdDeck_CardMask hand)
{
    unsigned count = 0u;
    for (int card = 0; card < StdDeck_N_CARDS; ++card)
        if (StdDeck_CardMask_CARD_IS_SET(hand, card))
            ++count;
    return count;
}

/* ------------------------------------------------------------------ *
 * Action enumeration
 * ------------------------------------------------------------------ */

static int preflop_call_is_allin(const pe_preflop_allin_game_t *game,
                                 const pe_preflop_betting_state_t *state)
{
    const pe_betting_state_t *betting = &state->betting;
    int actor = betting->to_act;
    (void)game;
    if (actor < 0)
        return 0;
    {
        double contribution = betting->round_contrib[actor];
        double outstanding = betting->to_call > contribution
                                 ? betting->to_call - contribution
                                 : 0.0;
        return betting->stack[actor] <= outstanding + PREFLOP_EPSILON;
    }
}

static uint16_t preflop_enumerate(const pe_preflop_allin_game_t *game,
                                  const pe_preflop_betting_state_t *state,
                                  pe_action_t *out, uint16_t max_actions)
{
    const pe_betting_state_t *betting = &state->betting;
    int actor = betting->to_act;
    double contribution = actor >= 0 ? betting->round_contrib[actor] : 0.0;
    double outstanding = betting->to_call > contribution
                             ? betting->to_call - contribution : 0.0;
    pe_action_t candidates[PREFLOP_MAX_ACTIONS];
    double commitments[PREFLOP_MAX_ACTIONS];
    uint16_t count = 0u;
    uint16_t i;
    int index;

    /* Tree-bound enumeration.  The tree is followed on whatever street
     * its nodes declare (single-street Monker files carry one street;
     * JSON trees may carry several): a node only constrains states on
     * its own street.  Preflop mismatch keeps the legacy empty action
     * set; off-tree postflop states fall through to generic betting. */
    if (game->rules.tree && state->tree_node_index >= 0)
    {
        const mpf_tree_node_t *node = preflop_tree_node(game, state);
        if (node && node->type == MPF_TREE_NODE_PLAYER &&
            preflop_tree_actor(game, state->tree_node_index) ==
                betting->to_act &&
            (int)node->street == (int)state->street)
        {
            uint16_t kept = 0u;
            for (index = 0; index < node->action_count && kept < max_actions; ++index)
            {
                pe_action_t candidate;
                if (tree_action_to_semantic_in_state(node, index, betting,
                                                     &candidate) != 0)
                    continue;
                if (pe_betting_action_is_legal(betting, &game->betting_rules,
                                               &candidate) == PE_BETTING_OK)
                {
                    if (out)
                        out[kept] = candidate;
                    ++kept;
                }
            }
            return kept;
        }
        if ((int)state->street == (int)PE_HOLDEM_PREFLOP)
            return 0u;
    }

    if (betting->terminal || betting->round_complete || betting->to_act < 0)
        return 0u;

    if (outstanding > PREFLOP_EPSILON)
    {
        pe_action_t fold;
        memset(&fold, 0, sizeof(fold));
        fold.kind = PE_ACTION_FOLD;
        if (pe_betting_action_is_legal(betting, &game->betting_rules, &fold) ==
            PE_BETTING_OK)
            candidates[count++] = fold;
    }
    else
    {
        pe_action_t check;
        memset(&check, 0, sizeof(check));
        check.kind = PE_ACTION_CHECK;
        if (pe_betting_action_is_legal(betting, &game->betting_rules, &check) ==
            PE_BETTING_OK)
            candidates[count++] = check;
    }

    if (outstanding > PREFLOP_EPSILON)
    {
        pe_action_t call;
        memset(&call, 0, sizeof(call));
        call.kind = PE_ACTION_CALL;
        if (pe_betting_action_is_legal(betting, &game->betting_rules, &call) ==
                PE_BETTING_OK &&
            (game->rules.allow_nonallin_call ||
             preflop_call_is_allin(game, state)))
            candidates[count++] = call;
    }

    for (index = 0; index < game->rules.raise_count && count < PREFLOP_MAX_ACTIONS;
         ++index)
    {
        pe_action_t raise;
        memset(&raise, 0, sizeof(raise));
        raise.kind = PE_ACTION_RAISE;
        raise.amount_kind = PE_AMOUNT_CHIPS;
        raise.amount = game->rules.raise_sizes[index];
        raise.size_index = index;
        if (pe_betting_action_is_legal(betting, &game->betting_rules, &raise) ==
            PE_BETTING_OK)
            candidates[count++] = raise;
    }

    {
        pe_action_t all_in;
        memset(&all_in, 0, sizeof(all_in));
        all_in.kind = PE_ACTION_ALL_IN;
        if (pe_betting_action_is_legal(betting, &game->betting_rules, &all_in) ==
            PE_BETTING_OK)
            candidates[count++] = all_in;
    }

    /* Drop duplicates: two actions that commit the same chips produce the
       same child, and double-counting them would skew the strategy. */
    count = count < max_actions ? count : max_actions;
    for (i = 0u; i < count; ++i)
    {
        double commitment = 0.0;
        int actor = betting->to_act;
        double contribution = actor >= 0 ? betting->round_contrib[actor] : 0.0;
        double outstanding = betting->to_call > contribution
                                 ? betting->to_call - contribution
                                 : 0.0;
        if (pe_action_commitment(&candidates[i], outstanding,
                                 actor >= 0 ? betting->stack[actor] : 0.0,
                                 betting->pot, betting->min_raise,
                                 game->betting_rules.pot_limit,
                                 &commitment) != PE_ACTION_OK)
            commitment = -1.0;
        commitments[i] = commitment;
    }
    {
        uint16_t kept = 0u;
        for (i = 0u; i < count; ++i)
        {
            uint16_t j;
            int duplicate = 0;
            for (j = 0u; j < kept; ++j)
                if (fabs(commitments[j] - commitments[i]) < PREFLOP_EPSILON)
                {
                    duplicate = 1;
                    break;
                }
            if (duplicate)
                continue;
            if (out != NULL)
                out[kept] = candidates[i];
            commitments[kept] = commitments[i];
            ++kept;
        }
        return kept;
    }
}

static uint16_t preflop_op_action_count(const pe_preflop_betting_state_t *state,
                                        void *user)
{
    const pe_preflop_allin_game_t *game = user;
    return preflop_enumerate(game, state, NULL, PREFLOP_MAX_ACTIONS);
}

static pe_action_status_t preflop_op_action_at(
    const pe_preflop_betting_state_t *state, uint16_t action, pe_action_t *out,
    void *user)
{
    const pe_preflop_allin_game_t *game = user;
    pe_action_t actions[PREFLOP_MAX_ACTIONS];
    uint16_t count = preflop_enumerate(game, state, actions, PREFLOP_MAX_ACTIONS);
    if (!out || action >= count)
        return PE_ACTION_ERR_OUT_OF_RANGE;
    *out = actions[action];
    return PE_ACTION_OK;
}

static int tree_action_matches(const pe_action_t *wanted,
                               const pe_action_t *candidate)
{
    if (!wanted || !candidate || wanted->kind != candidate->kind)
        return 0;
    if (wanted->kind != PE_ACTION_RAISE)
        return 1;
    return wanted->amount_kind == candidate->amount_kind &&
           fabs(wanted->amount - candidate->amount) < PREFLOP_EPSILON;
}

/* ------------------------------------------------------------------ *
 * Infset identity and descriptions
 * ------------------------------------------------------------------ */

/* The description table is keyed by the same 64-bit infoset key the storage
 * uses, so a plain open-addressed map over it is enough: the key is already
 * well mixed and needs no further hashing beyond the mask. */
static size_t preflop_desc_slot(const pe_preflop_allin_game_t *game,
                                uint64_t key)
{
    size_t slot = (size_t)key & game->desc_index_mask;
    while (game->desc_index[slot].index != 0u &&
           game->desc_index[slot].key != key)
        slot = (slot + 1u) & game->desc_index_mask;
    return slot;
}

/* Rebuild the map at `slots` entries.  Returns -1 and leaves the old map in
 * place on allocation failure; the caller then keeps the descriptions it has
 * rather than losing them. */
static int preflop_desc_index_rebuild(pe_preflop_allin_game_t *game,
                                      size_t slots)
{
    preflop_desc_slot_t *table =
        (preflop_desc_slot_t *)calloc(slots, sizeof(*table));
    preflop_desc_slot_t *old = game->desc_index;
    size_t old_slots = old ? game->desc_index_mask + 1u : 0u;
    if (!table)
        return -1;
    game->desc_index = table;
    game->desc_index_mask = slots - 1u;
    for (size_t i = 0u; i < old_slots; ++i)
    {
        size_t slot;
        if (old[i].index == 0u)
            continue;
        slot = (size_t)old[i].key & game->desc_index_mask;
        while (game->desc_index[slot].index != 0u)
            slot = (slot + 1u) & game->desc_index_mask;
        game->desc_index[slot] = old[i];
    }
    free(old);
    return 0;
}

static void preflop_record_desc(pe_preflop_allin_game_t *game, uint64_t key,
                                const pe_preflop_betting_state_t *state)
{
    preflop_infodesc_t *desc;
    size_t slot;
    /* The slot stores the position as a uint32_t.  Nothing can reach four
     * billion descriptions, but stop recording rather than wrap. */
    if (game->desc_count >= UINT32_MAX - 1u)
        return;
    /* Past the bound the solve keeps going at full accuracy; it just stops
     * paying 448 bytes an infoset to describe rows no report will print. */
    if (game->desc_limit_bytes > 0u &&
        preflop_footprint_total(game) >= game->desc_limit_bytes)
    {
        game->desc_limited = 1;
        return;
    }
    if (!game->desc_index && preflop_desc_index_rebuild(game, 256u) != 0)
        return;
    slot = preflop_desc_slot(game, key);
    if (game->desc_index[slot].index != 0u)
        return;
    if (preflop_desc_reserve(game, game->desc_count) != 0)
        return;
    /* Keep the map under a 70% load factor, matching the storage table.  The
     * rebuild invalidates `slot`, so take it again afterwards. */
    if ((game->desc_count + 1u) * 10u > (game->desc_index_mask + 1u) * 7u)
    {
        if (preflop_desc_index_rebuild(game,
                                       (game->desc_index_mask + 1u) * 2u) != 0)
            return;
        slot = preflop_desc_slot(game, key);
    }
    game->desc_index[slot].key = key;
    game->desc_index[slot].index = (uint32_t)(game->desc_count + 1u);
    desc = preflop_desc_at(game, game->desc_count);
    desc->key = key;
    desc->state = *state;
    ++game->desc_count;
}

/* Suit isomorphism for the infoset key.
 *
 * The key used to carry the raw 52-bit board, so Ks7d2c and Kh7s2d were two
 * unrelated infosets even though they are the same game up to a renaming of
 * the suits.  A sampled run then only ever had a strategy for the exact
 * runouts it happened to deal, and asking for any other board returned
 * nothing -- which is not how a solved tree is supposed to read.
 *
 * Canonicalising collapses the 22100 flops onto 1755 classes (and, preflop,
 * the 1326 hole combos onto 169), so one sampled board answers for its whole
 * isomorphism class.  This is an exact symmetry, not an abstraction: no
 * strategic information is lost.
 *
 * Board and hole are canonicalised TOGETHER -- a hole card's suit matters
 * only in relation to the board -- but hashed separately afterwards, because
 * hashing the union alone would collide different splits of the same cards
 * (board Ks7d2c + hole AhQh against board AhQhKs + hole 7d2c). */
static void preflop_canonical_view(mask_t board, mask_t hole,
                                   mask_t *out_board, mask_t *out_hole)
{
    mask_t all = board | hole;
    mask_t canon = MASK_EMPTY;
    int suit_perm[4];
    int label_of[4];
    int suit;
    int card;

    *out_board = board;
    *out_hole = hole;
    if (all == MASK_EMPTY ||
        pe_board_canonicalize(all, (int)mask_popcount(all), &canon,
                              suit_perm) != 0)
        return;
    for (suit = 0; suit < 4; ++suit)
        label_of[suit] = -1;
    /* suit_perm[label] = original suit; invert it. */
    for (suit = 0; suit < 4; ++suit)
        if (suit_perm[suit] >= 0 && suit_perm[suit] < 4)
            label_of[suit_perm[suit]] = suit;

    *out_board = MASK_EMPTY;
    *out_hole = MASK_EMPTY;
    for (card = 0; card < 52; ++card)
    {
        int rank = card % 13;
        int relabelled;
        suit = card / 13;
        if (label_of[suit] < 0)
            continue;   /* suit absent from board|hole, nothing to map */
        relabelled = MODERN_MAKE_CARD(rank, label_of[suit]);
        if (mask_is_set(board, card))
            *out_board = mask_set(*out_board, relabelled);
        if (mask_is_set(hole, card))
            *out_hole = mask_set(*out_hole, relabelled);
    }
}

static uint64_t preflop_op_infoset_key(const pe_preflop_betting_state_t *state,
                                       void *user)
{
    pe_preflop_allin_game_t *game = user;
    const pe_betting_state_t *betting = &state->betting;
    uint64_t hash = PREFLOP_FNV_OFFSET;
    int actor = betting->to_act;
    uint64_t masks = 0u;
    int player;

    const int abstracted = game->rules.board_texture_level > 0;
    mask_t canon_board = MASK_EMPTY;
    mask_t canon_hole = MASK_EMPTY;

    /* Canonicalising searches all 24 suit permutations, and it was the single
     * most expensive thing in a solve.  It is only needed when the board is
     * exact: every field pe_board_texture_id reads (texture class, suit
     * count, ranks, gaps) is already invariant under a suit permutation, so
     * an abstracted key gets the same id from the raw board.  Below, the
     * hole is canonicalised on its own instead. */
    if (!abstracted)
        preflop_canonical_view(state->board,
                               actor >= 0 ? state->holes[actor] : MASK_EMPTY,
                               &canon_board, &canon_hole);

    hash = preflop_mix_u64(hash, (uint64_t)actor);
    hash = preflop_mix_u64(hash, (uint64_t)state->street);
    /* With an abstraction level set, boards the level cannot tell apart share
     * a key, so a sampled board answers for its whole texture class.  At
     * level 0 the id is the canonical mask itself and nothing is merged. */
    hash = preflop_mix_u64(
        hash,
        abstracted
            ? pe_board_texture_id(state->board,
                                  (pe_texture_filter_level_t)
                                      game->rules.board_texture_level)
            : (uint64_t)canon_board);
    hash = preflop_mix_u64(hash, (uint64_t)betting->raises_made);
    for (player = 0; player < PE_PREFLOP_ALLIN_MAX_PLAYERS; ++player)
    {
        if (betting->active[player])
            masks |= UINT64_C(1) << player;
        if (betting->all_in[player])
            masks |= UINT64_C(1) << (player + PE_PREFLOP_ALLIN_MAX_PLAYERS);
    }
    hash = preflop_mix_u64(hash, masks);
    hash = preflop_mix_u64(hash, preflop_quantize(betting->pot));
    hash = preflop_mix_u64(hash, preflop_quantize(betting->to_call));
    hash = preflop_mix_u64(hash, preflop_quantize(betting->current_bet));
    for (player = 0; player < betting->player_count; ++player)
        hash = preflop_mix_u64(
            hash, preflop_quantize(betting->round_contrib[player]));
    if (actor >= 0)
    {
        /* With a board abstraction on, the hole must be canonicalised on its
         * OWN, not jointly with the board.  Joint canonicalisation ties the
         * hand's suit labels to the concrete board, so two boards the
         * abstraction has merged still produced different keys for the same
         * hand and the merge barely happened: DETAILED classes are 32x larger
         * than an isomorphism class yet cut infosets by only 11%.  Merging
         * boards while refusing to merge the hands that sit on them is not a
         * coherent abstraction. */
        mask_t hole_key = canon_hole;
        if (abstracted)
        {
            mask_t hole_only_board;
            preflop_canonical_view(state->board, state->holes[actor],
                                   &hole_only_board, &hole_key);
            (void)hole_only_board;
        }
        hash = preflop_mix_u64(hash, (uint64_t)hole_key);
    }
    preflop_record_desc(game, hash, state);
    return hash;
}

/* ------------------------------------------------------------------ *
 * Terminals
 * ------------------------------------------------------------------ */

static int preflop_evaluate_board(const pe_preflop_allin_game_t *game,
                                  mask_t holes, mask_t board, eval_t *out)
{
    if (!game || !out || mask_popcount(board) != 5 ||
        (holes & board) != MASK_EMPTY)
        return -1;
    if (game->rules.variant == PE_PREFLOP_HOLDEM)
    {
        *out = pe_eval_7c(game->eval_ctx, holes | board);
        return 0;
    }
    {
        HandVal value = HandVal_NOTHING;
        if (StdDeck_OmahaHi_EVAL(mask_t_to_cardmask(holes),
                                 mask_t_to_cardmask(board), &value) != 0)
            return -1;
        *out = (eval_t)value;
    }
    return 0;
}

static int preflop_showdown_equity_for_players(
    const pe_preflop_allin_game_t *game, const mask_t *holes,
    const uint8_t *eligible, double *out_equity)
{
    pe_rng_t rng;
    uint64_t seed;
    mask_t dead = MASK_EMPTY;
    int players;
    int sample;

    if (!game || !holes || !out_equity)
        return -1;
    players = game->rules.player_count;
    if (players < 1 || players > PE_PREFLOP_ALLIN_MAX_PLAYERS)
        return -1;
    seed = game->rules.showdown_seed;
    for (int player = 0; player < players; ++player)
    {
        uint8_t required_hole_cards = game->rules.variant == PE_PREFLOP_HOLDEM
            ? 2u
            : game->rules.variant == PE_PREFLOP_PLO4
                ? 4u
                : game->rules.variant == PE_PREFLOP_PLO5 ? 5u : 6u;
        if (mask_popcount(holes[player]) != required_hole_cards)
            return -1;
        if (dead & holes[player])
            return -1;
        dead |= holes[player];
        seed = pe_rng_mix(seed ^ (uint64_t)holes[player]);
    }
    {
        int eligible_count = 0;
        for (int player = 0; player < players; ++player)
            eligible_count += eligible[player] != 0u;
        if (eligible_count == 0)
            return -1;
    }
    pe_rng_seed(&rng, seed);
    for (int player = 0; player < players; ++player)
        out_equity[player] = 0.0;

    for (sample = 0; sample < game->rules.showdown_samples; ++sample)
    {
        mask_t board = MASK_EMPTY;
        mask_t used = dead;
        eval_t values[PE_PREFLOP_ALLIN_MAX_PLAYERS];
        eval_t best = EVAL_INVALID;
        int cards = 0;
        int winners = 0;
        int player;

        while (cards < 5)
        {
            int card = (int)pe_rng_below(&rng, 52u);
            mask_t bit = ((mask_t)1) << card;
            if (used & bit)
                continue;
            board |= bit;
            used |= bit;
            ++cards;
        }
        for (player = 0; player < players; ++player)
        {
            if (!eligible[player])
                continue;
            if (preflop_evaluate_board(game, holes[player], board,
                                       &values[player]) != 0)
                return -1;
            if (values[player] > best)
                best = values[player];
        }
        for (player = 0; player < players; ++player)
            if (eligible[player] && values[player] == best)
                ++winners;
        if (winners > 0)
            for (player = 0; player < players; ++player)
                if (eligible[player] && values[player] == best)
                    out_equity[player] += 1.0 / (double)winners;
    }
    for (int player = 0; player < players; ++player)
        out_equity[player] /= (double)game->rules.showdown_samples;
    return 0;
}

int pe_preflop_allin_showdown_equity(const pe_preflop_allin_game_t *game,
                                     const mask_t *holes, double *out_equity)
{
    uint8_t eligible[PE_PREFLOP_ALLIN_MAX_PLAYERS] = {0u};
    if (!game)
        return -1;
    for (int player = 0; player < game->rules.player_count; ++player)
        eligible[player] = 1u;
    return preflop_showdown_equity_for_players(game, holes, eligible,
                                               out_equity);
}

static int preflop_has_actionable_player(const pe_betting_state_t *betting)
{
    if (!betting)
        return 0;
    for (int player = 0; player < betting->player_count; ++player)
        if (betting->active[player] && !betting->all_in[player])
            return 1;
    return 0;
}

static int preflop_first_actionable_player(const pe_betting_state_t *betting)
{
    if (!betting)
        return -1;
    for (int player = 0; player < betting->player_count; ++player)
        if (betting->active[player] && !betting->all_in[player])
            return player;
    return -1;
}

static double preflop_known_board_value(const pe_preflop_allin_game_t *game,
                                        const pe_preflop_betting_state_t *state,
                                        int player)
{
    const pe_betting_state_t *betting = &state->betting;
    double levels[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    double payout[PE_PREFLOP_ALLIN_MAX_PLAYERS] = {0.0};
    eval_t values[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    int level_count = 0;
    int players = betting->player_count;
    double initial_pot = betting->pot;
    int active_count = 0;

    for (int p = 0; p < players; ++p)
    {
        if (preflop_evaluate_board(game, state->holes[p], state->board,
                                   &values[p]) != 0)
            return 0.0;
        initial_pot -= betting->invested[p];
        if (betting->active[p])
            ++active_count;
        if (betting->invested[p] > 0.0)
            levels[level_count++] = betting->invested[p];
    }
    for (int i = 0; i < level_count; ++i)
        for (int j = i + 1; j < level_count; ++j)
            if (levels[j] < levels[i]) {
                double temp = levels[i]; levels[i] = levels[j]; levels[j] = temp;
            }

    int unique = 0;
    for (int i = 0; i < level_count; ++i) {
        double level = levels[i];
        double previous = unique > 0 ? levels[unique - 1] : 0.0;
        if (unique > 0 && level <= previous + PREFLOP_EPSILON)
            continue;
        levels[unique++] = level;
        double layer = level - previous;
        double pot = 0.0;
        eval_t best = EVAL_INVALID;
        int winners = 0;
        for (int p = 0; p < players; ++p)
            if (betting->invested[p] + PREFLOP_EPSILON >= level)
                pot += layer;
        for (int p = 0; p < players; ++p)
            if (betting->active[p] && betting->invested[p] + PREFLOP_EPSILON >= level) {
                if (values[p] > best) { best = values[p]; winners = 1; }
                else if (values[p] == best) ++winners;
            }
        if (winners > 0)
            for (int p = 0; p < players; ++p)
                if (betting->active[p] && betting->invested[p] + PREFLOP_EPSILON >= level &&
                    values[p] == best)
                    payout[p] += pot / (double)winners;
    }
    /* A postflop root carries money from earlier streets in betting.pot, but
     * deliberately has zero invested[] entries: those contributions are not
     * attributable to the current street.  Keep that main pot in the
     * showdown rather than silently dropping it from every player's payoff. */
    if (initial_pot > PREFLOP_EPSILON && active_count > 0)
    {
        int winners = 0;
        eval_t best = EVAL_INVALID;
        for (int p = 0; p < players; ++p)
            if (betting->active[p]) {
                if (values[p] > best) { best = values[p]; winners = 1; }
                else if (values[p] == best) ++winners;
            }
        for (int p = 0; p < players; ++p)
            if (betting->active[p] && values[p] == best && winners > 0)
                payout[p] += initial_pot / (double)winners;
    }
    return payout[player] - betting->invested[player];
}

static double preflop_sampled_sidepot_value(
    const pe_preflop_allin_game_t *game,
    const pe_preflop_betting_state_t *state, int player)
{
    const pe_betting_state_t *betting = &state->betting;
    double levels[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    double payout[PE_PREFLOP_ALLIN_MAX_PLAYERS] = {0.0};
    int level_count = 0;
    int players = betting->player_count;
    double initial_pot = betting->pot;
    int active_count = 0;

    if (players < 1 || players > PE_PREFLOP_ALLIN_MAX_PLAYERS)
        return 0.0;

    for (int p = 0; p < players; ++p) {
        initial_pot -= betting->invested[p];
        if (betting->active[p])
            ++active_count;
        if (betting->invested[p] > PREFLOP_EPSILON)
            levels[level_count++] = betting->invested[p];
    }
    for (int i = 0; i < level_count; ++i)
        for (int j = i + 1; j < level_count; ++j)
            if (levels[j] < levels[i]) {
                double temp = levels[i]; levels[i] = levels[j]; levels[j] = temp;
            }

    int unique = 0;
    for (int i = 0; i < level_count; ++i) {
        double level = levels[i];
        double previous = unique > 0 ? levels[unique - 1] : 0.0;
        uint8_t eligible[PE_PREFLOP_ALLIN_MAX_PLAYERS] = {0u};
        double equity[PE_PREFLOP_ALLIN_MAX_PLAYERS] = {0.0};
        double layer;
        double pot = 0.0;
        int eligible_count = 0;
        if (unique > 0 && level <= previous + PREFLOP_EPSILON)
            continue;
        levels[unique++] = level;
        layer = level - previous;
        for (int p = 0; p < players; ++p) {
            if (betting->invested[p] + PREFLOP_EPSILON >= level)
                pot += layer;
            if (betting->active[p] &&
                betting->invested[p] + PREFLOP_EPSILON >= level) {
                eligible[p] = 1u;
                ++eligible_count;
            }
        }
        if (eligible_count == 1) {
            for (int p = 0; p < players; ++p)
                if (eligible[p])
                    payout[p] += pot;
        } else if (eligible_count > 1 &&
                   preflop_showdown_equity_for_players(
                       game, state->holes, eligible, equity) == 0) {
            for (int p = 0; p < players; ++p)
                payout[p] += pot * equity[p];
        } else if (eligible_count > 1) {
            return 0.0;
        }
    }
    /* Money nobody invested this street (dead money, a postflop root's pot)
     * is a main pot every live player contests: it goes by showdown equity,
     * not in equal shares whatever the hands. */
    if (initial_pot > PREFLOP_EPSILON && active_count > 0)
    {
        uint8_t eligible[PE_PREFLOP_ALLIN_MAX_PLAYERS] = {0u};
        double equity[PE_PREFLOP_ALLIN_MAX_PLAYERS] = {0.0};
        for (int p = 0; p < players; ++p)
            eligible[p] = betting->active[p] ? 1u : 0u;
        if (active_count == 1)
        {
            for (int p = 0; p < players; ++p)
                if (eligible[p])
                    payout[p] += initial_pot;
        }
        else if (preflop_showdown_equity_for_players(game, state->holes,
                                                     eligible, equity) == 0)
        {
            for (int p = 0; p < players; ++p)
                payout[p] += initial_pot * equity[p];
        }
        else
            return 0.0;
    }
    return payout[player] - betting->invested[player];
}

static double preflop_op_terminal_value(const pe_preflop_betting_state_t *state,
                                        int player, void *user)
{
    const pe_preflop_allin_game_t *game = user;
    const pe_betting_state_t *betting = &state->betting;

    if ((game->rules.postflop_streets || game->rules.tree_showdown) &&
        state->betting.terminal &&
        state->street == PE_HOLDEM_RIVER)
    {
        /* A river terminal a tree rollout reached with no postflop decision
         * behind it (everyone all in preflop, or a preflop-only tree) saw
         * one random board only.  Its single-board payoff is a noisy, and
         * through the best response's max-over-actions a biased, estimate of
         * the same showdown the generated game resolves with showdown_samples
         * boards.  Use that exact multi-board expectation, so a tree solve
         * and the equivalent generated game measure the same exploitability.
         * A postflop root or a board a strategy actually acted on keeps its
         * known-board payoff. */
        if (game->rules.root_street == (int)PE_HOLDEM_PREFLOP &&
            !state->postflop_decision)
            return preflop_sampled_sidepot_value(game, state, player);
        return preflop_known_board_value(game, state, player);
    }
    if (betting->terminal)
    {
        int winner = betting->winner;
        if (winner < 0)
            return 0.0; /* unreachable fold-out without a winner */
        /* betting.pot includes the pot carried into a postflop root, while
         * invested[] only records money committed on the current street. */
        return player == winner ? betting->pot - betting->invested[player]
                                : -betting->invested[player];
    }
    return preflop_sampled_sidepot_value(game, state, player);
}

static int preflop_is_terminal(const pe_preflop_betting_state_t *state,
                               void *user)
{
    const pe_preflop_allin_game_t *game = user;
    if (!state || !game)
        return 0;
    if (!game->rules.postflop_streets && !game->rules.tree_showdown)
        return state->betting.terminal || state->betting.round_complete;
    return state->betting.terminal;
}

static int preflop_after_action(const pe_preflop_betting_state_t *source,
                                const pe_action_t *action,
                                pe_preflop_betting_state_t *child, void *user)
{
    pe_preflop_allin_game_t *game = user;
    if (!game || !child)
        return 0;
    /* Remember that a decision was taken on a postflop street: from then on
     * the board is not just a random draw, it is information the strategy
     * used, so a showdown must keep that board's payoff.  A showdown reached
     * without any postflop decision (a preflop all-in, a tree that ends
     * before the flop) may instead use the exact multi-board expectation. */
    child->postflop_decision = source->postflop_decision ||
                               source->street != PE_HOLDEM_PREFLOP;
    /* Tree-bound transitions on any street the tree declares.  A node
     * only constrains states on its own street: anything else behaves
     * exactly like an unmapped node (legacy path below), which is what
     * turns a tree-terminal preflop node into an automatic
     * flop/turn/river rollout. */
    if (game->rules.tree && source->tree_node_index >= 0)
    {
        const mpf_tree_node_t *node = preflop_tree_node(game, source);
        int next_index = -1;
        if (node && (int)node->street != (int)source->street)
            node = NULL;
        if (node)
        {
            for (int i = 0; i < node->action_count; ++i)
            {
                pe_action_t candidate;
                if (tree_action_to_semantic_in_state(node, i, &source->betting,
                                                     &candidate) != 0)
                    continue;
                if (tree_action_matches(action, &candidate))
                {
                    next_index = node->actions[i].next_index;
                    break;
                }
            }
        }
        child->tree_node_index = (node != NULL) ? next_index : -1;
        if (node != NULL && game->rules.tree_showdown && !child->betting.terminal &&
            (next_index < 0 || next_index >= game->rules.tree->node_count ||
             game->rules.tree->nodes[next_index].type == MPF_TREE_NODE_TERMINAL))
        {
            child->betting.round_complete = 1;
            child->betting.to_act = -1;
            child->tree_node_index = -1;
            /* Off the river there is a street left to deal, so the tree
             * terminal becomes a chance node that rolls out.  On the river
             * the board is already complete: it is the showdown itself, and
             * marking it a chance node sent preflop_chance_child looking for
             * a sixth board card, which fails the whole traversal. */
            if (source->street == PE_HOLDEM_RIVER)
            {
                child->betting.terminal = 1;
                child->is_chance = 0;
            }
            else
            {
                child->is_chance = 1;
            }
            return 0;
        }
    }
    if (!game->rules.postflop_streets && !game->rules.tree_showdown)
        return 0;
    if (game->rules.tree_showdown && child->is_chance)
        return 0;
    if (child->betting.terminal)
        return 0;
    if (!child->betting.round_complete)
        return 0;
    if (child->street == PE_HOLDEM_RIVER) {
        child->betting.terminal = 1;
        child->betting.to_act = -1;
        return 0;
    }
    child->is_chance = 1;
    return 0;
}

static int preflop_draw_public_cards(const pe_preflop_betting_state_t *source,
                                     pe_rng_t *rng, mask_t *out_board)
{
    int available[52];
    int count = 0;
    uint8_t added;
    mask_t used;

    if (!source || !rng || !out_board || source->street == PE_HOLDEM_SHOWDOWN)
        return -1;
    added = pe_holdem_next_public_count(source->street);
    used = source->board | source->dead_cards;
    for (int card = 0; card < 52; ++card) {
        mask_t bit = ((mask_t)1) << card;
        if (!(used & bit))
            available[count++] = card;
    }
    if (count < added || added == 0u)
        return -1;
    *out_board = source->board;
    for (uint8_t i = 0u; i < added; ++i) {
        uint32_t index = pe_rng_below(rng, (uint32_t)(count - (int)i));
        int card = available[index];
        *out_board |= ((mask_t)1) << card;
        available[index] = available[count - 1 - (int)i];
    }
    return 0;
}

/* Seat a root deal: hole cards in, board and betting carried over.  Shared by
 * the sampled chance node and the enumerated one, so both build the same
 * child from the same holes. */
static void preflop_place_root_deal(const pe_preflop_allin_game_t *game,
                                    const pe_preflop_betting_state_t *source,
                                    const mask_t *holes,
                                    pe_preflop_betting_state_t *child)
{
    child->betting = source->betting;
    child->is_chance = 0;
    /* The child is a fresh allocation: carry the tree position, or a
     * tree whose root is not its first node restarts at node 0. */
    child->tree_node_index = source->tree_node_index;
    for (int p = 0; p < game->rules.player_count; ++p)
        child->holes[p] = holes[p];
    child->board = source->board;
    child->dead_cards = source->dead_cards;
    child->postflop_decision = source->postflop_decision;
    for (int p = 0; p < game->rules.player_count; ++p)
        child->dead_cards |= holes[p];
    child->street = source->street;
    /* A root whose round is already over (every seat all in from its
     * post, or the only live seat already matched) has no decision:
     * go on to the board, or end on the river. */
    if (child->betting.round_complete && !child->betting.terminal &&
        (game->rules.postflop_streets || game->rules.tree_showdown))
    {
        child->tree_node_index = -1;
        if (child->street == PE_HOLDEM_RIVER)
            child->betting.terminal = 1;
        else
            child->is_chance = 1;
    }
}

static int preflop_chance_child(const pe_preflop_betting_state_t *source,
                                pe_rng_t *rng, pe_chance_sample_t *sample,
                                pe_preflop_betting_state_t *child, void *user)
{
    pe_preflop_allin_game_t *game = user;
    if (!source || !rng || !sample || !child || !game)
        return -1;
    /* Root deal FIRST, on any street: hole cards are empty exactly until
     * the first deal.  The board-dealing branch below assumes dealt holes
     * (it advances a finished round to the next street); reaching it with
     * empty holes used to deal a turn card over an undealt flop root, so
     * postflop roots played out empty-handed with zero decisions. */
    {
        int holes_empty = 1;
        for (int p = 0; p < game->rules.player_count; ++p)
        {
            if (source->holes[p] != MASK_EMPTY)
            {
                holes_empty = 0;
                break;
            }
        }
        if (holes_empty)
        {
            pe_preflop_deal_sample_t deal;
            if (pe_preflop_deal_sampler_sample(&game->sampler, rng, &deal) != 0)
                return -1;
            preflop_place_root_deal(game, source, deal.holes, child);
            sample->outcome = 0;
            sample->importance_ratio = deal.importance_ratio;
            return 0;
        }
    }
    /* Does the tree carry on into the next street?  A single Monker-style
     * tree spanning preflop..river wires the round-closing action of one
     * street straight to a player node on the next one.  When it does, the
     * chance node deals that street and betting resumes AT THAT NODE,
     * instead of the rollout below.  Without this the tree was abandoned at
     * the end of its root street and everything past it was dealt out to
     * showdown, which is why a multi-street tree only ever solved its first
     * street. */
    const mpf_tree_node_t *tree_next = preflop_tree_node(game, source);
    if (tree_next && (tree_next->type != MPF_TREE_NODE_PLAYER ||
                      (int)tree_next->street != (int)source->street + 1))
        tree_next = NULL;

    if (!tree_next && game->rules.tree_showdown &&
        ((source->street != PE_HOLDEM_PREFLOP &&
          source->street != PE_HOLDEM_RIVER) ||
         (source->street == PE_HOLDEM_PREFLOP &&
          source->dead_cards != MASK_EMPTY)))
    {
        mask_t next_board;
        pe_holdem_street_t next_street;
        if (preflop_draw_public_cards(source, rng, &next_board) != 0 ||
            pe_holdem_street_from_board(next_board, &next_street) != 0)
            return -1;
        *child = *source;
        child->board = next_board;
        child->street = next_street;
        child->is_chance = next_street != PE_HOLDEM_RIVER;
        child->betting.to_act = -1;
        child->betting.round_complete = 1;
        child->betting.terminal = next_street == PE_HOLDEM_RIVER;
        sample->outcome = 0;
        sample->importance_ratio = 1.0;
        return 0;
    }
    /* Generic round advance (holes already dealt): draw the next board. */
    {
        mask_t next_board;
        pe_holdem_round_state_t round;
        pe_holdem_round_state_t next;
        pe_holdem_street_t next_street;
        int first_to_act;
        if (preflop_draw_public_cards(source, rng, &next_board) != 0 ||
            pe_holdem_street_from_board(next_board, &next_street) != 0)
            return -1;
        memset(&round, 0, sizeof(round));
        round.board = source->board;
        round.dead_cards = source->dead_cards;
        round.street = source->street;
        round.betting = source->betting;
        /* The tree names who is first on the new street; only fall back to
         * the seating rule when it does not. */
        first_to_act = tree_next
            ? preflop_tree_actor(game, source->tree_node_index)
            : preflop_first_actionable_player(&source->betting);
        if (first_to_act < 0)
            first_to_act = 0;
        if (pe_holdem_round_advance(&round, &game->betting_rules, next_board,
                                    first_to_act, &next) != PE_HOLDEM_ROUND_OK)
            return -1;
        *child = *source;
        child->betting = next.betting;
        child->board = next_board;
        child->street = next_street;
        child->is_chance = 0;
        if (next_street == PE_HOLDEM_RIVER &&
            !preflop_has_actionable_player(&child->betting))
            child->betting.terminal = 1;
        else if (!preflop_has_actionable_player(&child->betting))
        {
            child->betting.round_complete = 1;
            child->is_chance = 1;
        }
        sample->outcome = 0;
        sample->importance_ratio = 1.0;
        return 0;
    }
}

/* ------------------------------------------------------------------ *
 * Enumerated root deal (exact best response)
 * ------------------------------------------------------------------ */

/* Above this many joint deals the list is not built and the game stays
 * sampled: 2^20 two-player deals is 16 MB of masks, and an exact best
 * response over more would not fit its node budget anyway. */
#define PREFLOP_ROOT_DEAL_LIMIT ((size_t)1u << 20)

typedef struct
{
    mask_t *deals;
    size_t count;
    size_t capacity;
    double weight;
    int failed; /* unequal weights, too many deals or out of memory */
} preflop_root_deal_list_t;

static int preflop_root_deal_visit(const mask_t *holes, uint8_t player_count,
                                   double weight, void *user)
{
    preflop_root_deal_list_t *list = user;
    /* Exact chance outcomes are equiprobable (pe_preflop_betting_ops_t), so
     * the range product must be the same for every legal deal.  Weighted
     * ranges would need explicit outcome probabilities. */
    if (list->count == 0u)
        list->weight = weight;
    else if (fabs(weight - list->weight) > 1e-12 * fabs(list->weight))
    {
        list->failed = 1;
        return 1;
    }
    if (list->count >= PREFLOP_ROOT_DEAL_LIMIT)
    {
        list->failed = 1;
        return 1;
    }
    if (list->count == list->capacity)
    {
        size_t capacity = list->capacity ? list->capacity * 2u : 256u;
        mask_t *grown = realloc(list->deals,
                                capacity * player_count * sizeof(*grown));
        if (!grown)
        {
            list->failed = 1;
            return 1;
        }
        list->deals = grown;
        list->capacity = capacity;
    }
    memcpy(&list->deals[list->count * player_count], holes,
           player_count * sizeof(*holes));
    list->count++;
    return 0;
}

/* List every root deal when the deal is the game's only chance event and all
 * deals are equally likely: a river root (no board left to deal) over
 * explicit Hold'em ranges whose weights make every joint deal the same mass.
 * Anything else leaves root_deals NULL, and the exact best response reports
 * PE_BR_ERR_CHANCE_NOT_ENUMERABLE as before.  Returns -1 on a bad argument
 * only: a game that cannot be enumerated is not an error. */
static int preflop_root_deals_build(pe_preflop_allin_game_t *game)
{
    preflop_root_deal_list_t list;
    size_t deal_count = 0u;
    double weight_sum = 0.0;
    int status;
    if (!game)
        return -1;
    if (game->rules.variant != PE_PREFLOP_HOLDEM ||
        game->rules.root_street != (int)PE_HOLDEM_RIVER ||
        game->rules.complete_ranges || game->sampler.complete_mask != 0u)
        return 0;
    memset(&list, 0, sizeof(list));
    status = pe_holdem_deals_enumerate(
        (mask_t)game->rules.root_board, game->holdem_ranges,
        (uint8_t)game->rules.player_count, preflop_root_deal_visit, &list,
        &deal_count, &weight_sum);
    if (status != 0 || list.failed || list.count == 0u ||
        list.count > (size_t)UINT32_MAX)
    {
        free(list.deals);
        return 0;
    }
    game->root_deals = list.deals;
    game->root_deal_count = list.count;
    return 0;
}

static int preflop_holes_empty(const pe_preflop_allin_game_t *game,
                               const pe_preflop_betting_state_t *state)
{
    for (int p = 0; p < game->rules.player_count; ++p)
        if (state->holes[p] != MASK_EMPTY)
            return 0;
    return 1;
}

static uint32_t preflop_chance_outcome_count(
    const pe_preflop_betting_state_t *state, void *user)
{
    const pe_preflop_allin_game_t *game = user;
    if (!game || !state || !game->root_deals ||
        !preflop_holes_empty(game, state))
        return 0u;
    return (uint32_t)game->root_deal_count;
}

static int preflop_apply_chance(const pe_preflop_betting_state_t *source,
                                uint32_t outcome,
                                pe_preflop_betting_state_t *child, void *user)
{
    const pe_preflop_allin_game_t *game = user;
    if (!game || !source || !child || !game->root_deals ||
        outcome >= game->root_deal_count ||
        !preflop_holes_empty(game, source))
        return -1;
    preflop_place_root_deal(
        game, source,
        &game->root_deals[(size_t)outcome * (size_t)game->rules.player_count],
        child);
    return 0;
}

/* ------------------------------------------------------------------ *
 * Policy for opponent sampling
 * ------------------------------------------------------------------ */

static double preflop_action_probability(const void *state, uint64_t key,
                                         uint16_t action, void *user)
{
    const pe_preflop_betting_game_t *wrapper = user;
    pe_preflop_allin_game_t *game = wrapper->user;
    const pe_preflop_betting_state_t *preflop_state = state;
    uint16_t count = preflop_enumerate(game, preflop_state, NULL,
                                       PREFLOP_MAX_ACTIONS);

    if (count == 0u || action >= count)
        return 0.0;
    if (!game->storage)
        return game->average_policy && !game->average_policy_uniform_fallback
            ? NAN : 1.0 / (double)count;
    {
        pe_infoset_id_t id = pe_storage_find(game->storage, key);
        const double *values;
        double mass = 0.0;
        if (id == PE_INFOSET_ID_INVALID)
            return game->average_policy && !game->average_policy_uniform_fallback
                ? NAN : 1.0 / (double)count;
        values = pe_storage_values_const(
            game->storage, id, game->average_policy ? PE_VALUES_AVERAGE
                                                    : PE_VALUES_REGRET);
        if (!values)
            return game->average_policy && !game->average_policy_uniform_fallback
                ? NAN : 1.0 / (double)count;
        for (uint16_t i = 0u; i < count; ++i)
        {
            const double value = game->average_policy
                ? values[i] : (values[i] > 0.0 ? values[i] : 0.0);
            if (value > 0.0)
                mass += value;
        }
        if (mass <= 0.0)
            return game->average_policy && !game->average_policy_uniform_fallback
                ? NAN : 1.0 / (double)count;
        return values[action] > 0.0 ? values[action] / mass : 0.0;
    }
}

/* ------------------------------------------------------------------ *
 * Lifecycle
 * ------------------------------------------------------------------ */

pe_preflop_allin_game_t *pe_preflop_allin_game_create(
    const pe_preflop_allin_rules_t *rules, pe_range_t *const *ranges)
{
    pe_preflop_allin_game_t *game;
    double stacks_after[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    double posts[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    int player;
    uint8_t complete_mask;

    if (!rules || rules->player_count < 2 ||
        rules->player_count > PE_PREFLOP_ALLIN_MAX_PLAYERS ||
        rules->variant < PE_PREFLOP_HOLDEM ||
        rules->variant > PE_PREFLOP_PLO6 ||
        rules->showdown_samples <= 0 ||
        rules->root_street < 0 || rules->root_street > (int)PE_HOLDEM_RIVER ||
        rules->raise_count < 0 || rules->raise_count > PE_PREFLOP_ALLIN_MAX_RAISE_SIZES ||
        !(rules->min_raise > 0.0))
        return NULL;
    /* Forced bets are only meaningful at a preflop root: a flop/turn/river
     * root posts nothing and takes its pot from rules->root_pot, so a caller
     * rooting there must not be made to invent blind values it ignores. */
    if (rules->root_street == 0 && rules->has_root_posts)
    {
        /* Seat-by-seat posts: someone must be in for a positive amount (the
         * bet to call), and the first actor must be a real seat. */
        double largest = 0.0;
        for (player = 0; player < rules->player_count; ++player)
        {
            if (!(rules->root_posts[player] >= 0.0) ||
                rules->root_posts[player] > DBL_MAX)
                return NULL;
            if (rules->root_posts[player] > largest)
                largest = rules->root_posts[player];
        }
        if (!(largest > 0.0) || !(rules->root_dead_money >= 0.0) ||
            rules->root_dead_money > DBL_MAX ||
            !(rules->root_ante >= 0.0) || !(rules->root_ante < largest) ||
            rules->root_to_act < 0 ||
            rules->root_to_act >= rules->player_count)
            return NULL;
    }
    else if (rules->root_street == 0)
    {
        /* The classic blind root takes an external splash: it enters the pot
         * and leaves every post, the bet to call and the minimum raise where
         * the blinds put them. */
        if (!(rules->small_blind > 0.0) || !(rules->big_blind > 0.0) ||
            rules->big_blind < rules->small_blind ||
            !(rules->ante >= 0.0) || rules->ante > DBL_MAX ||
            rules->ante >= rules->big_blind ||
            !(rules->root_dead_money >= 0.0) ||
            rules->root_dead_money > DBL_MAX)
            return NULL;
    }
    else if (!(rules->root_pot > 0.0) ||
             fabs(rules->root_dead_money) > 0.0 ||
             mask_popcount((mask_t)rules->root_board) !=
                 (rules->root_street == (int)PE_HOLDEM_FLOP ? 3u :
                  rules->root_street == (int)PE_HOLDEM_TURN ? 4u : 5u))
    {
        /* A postflop root without a pot, or with a board that does not match
         * its street, would silently solve a different spot than asked. */
        return NULL;
    }
    /* complete_ranges is the all-players case; complete_mask names the
       complete players of a mixed spot (one restricted, one any-hand). */
    complete_mask = rules->complete_ranges
        ? (uint8_t)((1u << rules->player_count) - 1u)
        : rules->complete_mask;
    for (player = 0; player < rules->player_count; ++player)
    {
        if (!(rules->stacks[player] > 0.0))
            return NULL;
        /* Complete ranges carry no combo list to validate. */
        if (complete_mask & (uint8_t)(1u << player))
            continue;
        if (!ranges || !ranges[player] || !ranges[player]->combos ||
            ranges[player]->count == 0)
            return NULL;
    }

    game = calloc(1u, sizeof(*game));
    if (!game)
        return NULL;
    game->rules = *rules;
    game->ranges = ranges;

    /* Convert prepared ranges to mask-based combos for the deal sampler.
     * Skipped for complete players: there is no list to build. */
    for (player = 0; player < rules->player_count; ++player)
    {
        if (complete_mask & (uint8_t)(1u << player))
            continue;
        pe_range_view_t view = pe_solver_range_view(ranges[player]);
        unsigned required_cards = rules->variant == PE_PREFLOP_HOLDEM ? 2u :
            rules->variant == PE_PREFLOP_PLO4 ? 4u :
            rules->variant == PE_PREFLOP_PLO5 ? 5u : 6u;
        for (size_t i = 0u; i < view.count; ++i) {
            if (preflop_card_count(view.combos[i].hand) != required_cards) {
                pe_preflop_allin_game_destroy(game);
                return NULL;
            }
        }
        if (rules->variant == PE_PREFLOP_HOLDEM)
        {
            pe_holdem_combo_t *combos = calloc(view.count, sizeof(*combos));
            if (!combos)
            {
                pe_preflop_allin_game_destroy(game);
                return NULL;
            }
            for (size_t i = 0u; i < view.count; ++i)
            {
                combos[i].cards = cardmask_to_mask_t(view.combos[i].hand);
                combos[i].weight = view.combos[i].weight;
            }
            game->holdem_combo_owned[player] = combos;
            game->holdem_ranges[player].combos = combos;
            game->holdem_ranges[player].count = view.count;
        }
        else
        {
            pe_omaha_combo_t *combos = calloc(view.count, sizeof(*combos));
            if (!combos)
            {
                pe_preflop_allin_game_destroy(game);
                return NULL;
            }
            for (size_t i = 0u; i < view.count; ++i)
            {
                combos[i].cards = cardmask_to_mask_t(view.combos[i].hand);
                combos[i].weight = view.combos[i].weight;
            }
            game->omaha_combo_owned[player] = combos;
            game->omaha_ranges[player].combos = combos;
            game->omaha_ranges[player].count = view.count;
        }
    }

    /* NULL ranges tell the sampler every player holds any hand. */
    if ((rules->variant == PE_PREFLOP_HOLDEM &&
         pe_preflop_deal_sampler_init_holdem(
             &game->sampler, (mask_t)rules->root_board,
             rules->complete_ranges ? NULL : game->holdem_ranges,
             (uint8_t)rules->player_count) != 0) ||
        (rules->variant != PE_PREFLOP_HOLDEM &&
         pe_preflop_deal_sampler_init_omaha(
             &game->sampler, (mask_t)rules->root_board,
             rules->complete_ranges ? NULL : game->omaha_ranges,
             (uint8_t)rules->player_count,
             rules->variant == PE_PREFLOP_PLO4 ? 4u :
             rules->variant == PE_PREFLOP_PLO5 ? 5u : 6u) != 0))
    {
        pe_preflop_allin_game_destroy(game);
        return NULL;
    }
    /* Mixed spot: name the complete players to the sampler.  They draw from
       the live deck, ordered after the list-driven players. */
    if (!rules->complete_ranges && complete_mask)
    {
        for (player = 0; player < rules->player_count; ++player)
            if ((complete_mask & (uint8_t)(1u << player)) &&
                pe_preflop_deal_sampler_set_complete(
                    &game->sampler, (uint8_t)player) != 0)
            {
                pe_preflop_allin_game_destroy(game);
                return NULL;
            }
    }

    /* Forced bets: blinds plus an optional ante for every later seat, or the
     * seat-by-seat posts when the rules carry them. */
    posts[0] = rules->small_blind;
    posts[1] = rules->big_blind;
    for (player = 0; player < rules->player_count; ++player)
    {
        if (player >= 2)
            posts[player] = rules->ante;
        if (rules->root_street == 0 && rules->has_root_posts)
            posts[player] = rules->root_posts[player];
        /* A seat-by-seat post may cover the whole stack: that seat starts
         * all in, which pe_betting_state_init cannot express (it wants chips
         * behind every seat), so it is seated with a placeholder and put all
         * in once the state exists.  The classic blinds keep refusing it. */
        if (rules->root_street == 0 && rules->has_root_posts &&
            posts[player] <= rules->stacks[player] &&
            posts[player] + PREFLOP_EPSILON >= rules->stacks[player])
        {
            posts[player] = rules->stacks[player];
            stacks_after[player] = 1.0;
            continue;
        }
        if (posts[player] >= rules->stacks[player])
        {
            pe_preflop_allin_game_destroy(game);
            return NULL;
        }
        stacks_after[player] = rules->stacks[player] - posts[player];
    }

    pe_betting_rules_default(&game->betting_rules, (uint8_t)rules->player_count);
    game->betting_rules.epsilon = PREFLOP_EPSILON;
    game->betting_rules.min_raise = rules->min_raise;
    game->betting_rules.pot_limit = 0;
    game->betting_rules.raise_cap = rules->raise_cap;

    memset(&game->root_betting, 0, sizeof(game->root_betting));
    game->root_betting.tree_node_index = rules->tree
        ? rules->tree->root_index : -1;
    /* Heads-up starts at the small blind. Multiway starts at the first player
       after the blinds/antes, which is the preflop UTG abstraction.  Seat-by-
       seat posts name their own first actor and face the largest post. */
    {
        int first_to_act = rules->player_count > 2 ? 2 : 0;
        double to_call = rules->big_blind;
        double min_raise = 0.0;
        int seated = rules->root_street == 0 && rules->has_root_posts;
        if (seated)
        {
            first_to_act = rules->root_to_act;
            to_call = 0.0;
            for (player = 0; player < rules->player_count; ++player)
                if (posts[player] > to_call)
                    to_call = posts[player];
            /* The largest post is the live bet a raise must beat by its own
             * size: over a straddle of 2 the minimum raise goes to 4, not to
             * straddle + one big blind.  The ante is in every post and is not
             * part of that bet. */
            min_raise = to_call - rules->root_ante;
        }
        if (pe_betting_state_init(&game->root_betting.betting,
                                  &game->betting_rules, stacks_after,
                                  (uint8_t)rules->player_count, first_to_act,
                                  posts[0] + posts[1],
                                  to_call) != PE_BETTING_OK)
        {
            pe_preflop_allin_game_destroy(game);
            return NULL;
        }
        game->root_betting.betting.current_bet = to_call;
        if (min_raise > game->root_betting.betting.min_raise)
            game->root_betting.betting.min_raise = min_raise;
        if (seated)
        {
            pe_betting_state_t *betting = &game->root_betting.betting;
            int actionable = 0;
            /* Seats whose post took their whole stack: all in, nothing
             * behind, and never the one to act. */
            for (player = 0; player < rules->player_count; ++player)
                if (posts[player] >= rules->stacks[player])
                {
                    betting->stack[player] = 0.0;
                    betting->all_in[player] = 1;
                }
            for (int step = 0; step < rules->player_count; ++step)
            {
                int seat = (first_to_act + step) % rules->player_count;
                if (!betting->all_in[seat])
                {
                    betting->to_act = (int8_t)seat;
                    break;
                }
            }
            for (player = 0; player < rules->player_count; ++player)
                actionable += !betting->all_in[player];
            /* Nobody left with a decision: every seat is all in from its
             * post, or the one seat that is not has already matched the
             * largest post (nobody behind it can raise).  The round is over
             * before it starts; the deal goes straight to the board rollout
             * or the showdown, as a Monker tree with a terminal root says. */
            if (actionable == 0 ||
                (actionable == 1 &&
                 posts[betting->to_act] + PREFLOP_EPSILON >= to_call))
            {
                betting->round_complete = 1;
                betting->to_act = -1;
            }
        }
    }
    for (player = 0; player < rules->player_count; ++player)
    {
        game->root_betting.betting.round_contrib[player] = posts[player];
        game->root_betting.betting.invested[player] = posts[player];
    }
    game->root_betting.betting.pot = 0.0;
    for (player = 0; player < rules->player_count; ++player)
        game->root_betting.betting.pot += posts[player];
    /* Dead money is in the pot but nobody's investment: pot-sized actions
     * count it and the payoffs hand it to the winner as a carried pot.  It
     * sits outside every seat's invested amount, so with or without
     * postflop play the sum of the terminal utilities is the splash. */
    if (rules->root_street == 0)
        game->root_betting.betting.pot += rules->root_dead_money;

    if (rules->root_street != 0)
    {
        /* Postflop root (Lane B street trees): throw away the blind-posted
         * root above — no blinds here, stacks as-is (remaining), fixed
         * board dead from the start, given pot and first actor. */
        int to_act = rules->root_to_act >= 0 &&
                     rules->root_to_act < rules->player_count
                         ? rules->root_to_act : 0;
        for (player = 0; player < rules->player_count; ++player)
            stacks_after[player] = rules->stacks[player];
        if (pe_betting_state_init(&game->root_betting.betting,
                                  &game->betting_rules,
                                  stacks_after, (uint8_t)rules->player_count,
                                  to_act, rules->root_pot,
                                  0.0) != PE_BETTING_OK)
        {
            pe_preflop_allin_game_destroy(game);
            return NULL;
        }
        game->root_betting.street = (pe_holdem_street_t)rules->root_street;
        game->root_betting.board = (mask_t)rules->root_board;
        /* dead_cards holds what is dead OFF the board -- the hole cards once
         * they are dealt.  The board must NOT be in it: pe_holdem_round_advance
         * rejects any transition whose board intersects dead_cards, which would
         * make a tree that continues into the next street unplayable.  The deal
         * sampler already has the board dead through its own init. */
        game->root_betting.dead_cards = MASK_EMPTY;
    }

    if (rules->tree && rules->tree_actors_from_betting &&
        rules->tree->node_count > 0)
    {
        game->tree_actor = malloc((size_t)rules->tree->node_count *
                                  sizeof(*game->tree_actor));
        if (!game->tree_actor)
        {
            pe_preflop_allin_game_destroy(game);
            return NULL;
        }
        for (int node = 0; node < rules->tree->node_count; ++node)
            game->tree_actor[node] = rules->tree->nodes[node].acting_player;
        preflop_replay_tree_actors(game, rules->tree->root_index,
                                   &game->root_betting.betting,
                                   (int)game->root_betting.street, 0);
    }

    game->ops.action_count = preflop_op_action_count;
    game->ops.action_at = preflop_op_action_at;
    game->ops.infoset_key = preflop_op_infoset_key;
    game->ops.terminal_value = preflop_op_terminal_value;
    game->ops.is_terminal = preflop_is_terminal;
    game->ops.after_action = preflop_after_action;
    game->ops.chance_child = preflop_chance_child;
    if (preflop_root_deals_build(game) != 0)
    {
        pe_preflop_allin_game_destroy(game);
        return NULL;
    }
    if (game->root_deals)
    {
        game->ops.chance_outcome_count = preflop_chance_outcome_count;
        game->ops.apply_chance = preflop_apply_chance;
    }

    if (pe_preflop_betting_game_init(&game->betting_game, &game->sampler,
                                     &game->betting_rules, &game->root_betting,
                                     &game->ops, game) != 0)
    {
        pe_preflop_allin_game_destroy(game);
        return NULL;
    }

    game->external = *pe_preflop_betting_external(&game->betting_game);
    game->external.action_probability = preflop_action_probability;
    game->external.footprint_bytes = preflop_footprint_bytes;

    {
        EvalConfig config = rules->variant == PE_PREFLOP_HOLDEM
            ? eval_config_holdem() : eval_config_omaha();
        game->eval_ctx = eval_context_create(&config);
        if (!game->eval_ctx)
        {
            pe_preflop_allin_game_destroy(game);
            return NULL;
        }
    }
    return game;
}

void pe_preflop_allin_game_destroy(pe_preflop_allin_game_t *game)
{
    int player;
    if (!game)
        return;
    pe_preflop_betting_game_destroy(&game->betting_game);
    if (game->eval_ctx)
        eval_context_destroy(game->eval_ctx);
    for (player = 0; player < PE_PREFLOP_ALLIN_MAX_PLAYERS; ++player)
    {
        free(game->holdem_combo_owned[player]);
        free(game->omaha_combo_owned[player]);
    }
    for (size_t chunk = 0u; chunk < game->desc_chunk_count; ++chunk)
        free(game->desc_chunks[chunk]);
    free(game->desc_chunks);
    free(game->desc_index);
    free(game->root_deals);
    free(game->tree_actor);
    free(game);
}

const pe_external_game_t *pe_preflop_allin_external(
    const pe_preflop_allin_game_t *game)
{
    return game ? &game->external : NULL;
}

int pe_preflop_allin_player_count(const pe_preflop_allin_game_t *game)
{
    return game ? game->rules.player_count : 0;
}

int pe_preflop_allin_root_view(const pe_preflop_allin_game_t *game,
                               pe_preflop_root_view_t *out)
{
    const pe_betting_state_t *betting;
    if (!game || !out)
        return -1;
    betting = &game->root_betting.betting;
    memset(out, 0, sizeof(*out));
    out->street = (int)game->root_betting.street;
    out->first_to_act = betting->to_act;
    out->pot = betting->pot;
    out->dead_money = game->rules.root_street == 0
                          ? game->rules.root_dead_money : 0.0;
    out->min_raise = betting->min_raise;
    for (int player = 0; player < game->rules.player_count; ++player)
    {
        out->posts[player] = betting->invested[player];
        out->behind[player] = betting->stack[player];
    }
    return 0;
}

int pe_preflop_allin_tree_actor(const pe_preflop_allin_game_t *game,
                                int node_index)
{
    if (!game || !game->rules.tree || node_index < 0 ||
        node_index >= game->rules.tree->node_count)
        return -1;
    return preflop_tree_actor(game, node_index);
}

void pe_preflop_allin_game_set_storage(pe_preflop_allin_game_t *game,
                                       pe_storage_t *storage)
{
    if (game)
        game->storage = storage;
}

void pe_preflop_allin_game_set_average_policy(pe_preflop_allin_game_t *game,
                                              int enabled)
{
    if (game)
        game->average_policy = enabled != 0;
}

void pe_preflop_allin_game_set_average_policy_uniform_fallback(
    pe_preflop_allin_game_t *game, int enabled)
{
    if (game)
        game->average_policy_uniform_fallback = enabled != 0;
}

void pe_preflop_allin_game_set_desc_limit(pe_preflop_allin_game_t *game,
                                          size_t max_bytes)
{
    if (game)
        game->desc_limit_bytes = max_bytes;
}

size_t pe_preflop_allin_infodesc_bytes(const pe_preflop_allin_game_t *game)
{
    return preflop_footprint_total(game);
}

int pe_preflop_allin_infodesc_limited(const pe_preflop_allin_game_t *game)
{
    return game ? game->desc_limited : 0;
}

size_t pe_preflop_allin_infodesc_count(const pe_preflop_allin_game_t *game)
{
    return game ? game->desc_count : 0u;
}

/* Rebuild the human-readable form of one description.  This is the other half
 * of preflop_record_desc: it stores the state, this formats it.  Doing it here
 * costs one call per row a report prints instead of 1.2 KB per infoset the
 * solve ever visits. */
static void preflop_desc_format(const pe_preflop_allin_game_t *game,
                                const preflop_infodesc_t *desc,
                                pe_preflop_infodesc_view_t *out)
{
    const pe_betting_state_t *betting = &desc->state.betting;
    pe_action_t actions[PE_PREFLOP_ALLIN_MAX_DESC_ACTIONS];
    uint16_t action_count;
    size_t used;

    memset(out, 0, sizeof(*out));
    out->key = desc->key;
    out->actor = betting->to_act;
    out->tree_node_index = desc->state.tree_node_index;
    out->pot = betting->pot;
    out->to_call = betting->to_call;

    if (betting->to_act >= 0 && betting->to_act < betting->player_count)
    {
        const mask_t hand = desc->state.holes[betting->to_act];
        const char suit_chars[] = "cdhs";
        used = 0u;
        for (int card = 0; card < 52 && used + 2u < sizeof(out->hand); ++card)
        {
            if (!mask_is_set(hand, card))
                continue;
            out->hand[used++] = StdDeck_rankChars[MODERN_GET_RANK(card)];
            out->hand[used++] = suit_chars[MODERN_GET_SUIT(card)];
        }
        out->hand[used] = '\0';
    }

    action_count = preflop_enumerate(game, &desc->state, actions,
                                     PE_PREFLOP_ALLIN_MAX_DESC_ACTIONS);
    out->action_count = action_count;
    for (uint16_t action = 0u; action < action_count; ++action)
    {
        const pe_action_t *a = &actions[action];
        char *label = out->actions[action];
        if (a->kind == PE_ACTION_RAISE)
        {
            if (a->amount_kind == PE_AMOUNT_POT_FRACTION)
                snprintf(label, PE_PREFLOP_ALLIN_MAX_ACTION_LABEL,
                         "RAISE %.0f%% POT", a->amount * 100.0);
            else if (a->amount_kind == PE_AMOUNT_MINIMUM)
                snprintf(label, PE_PREFLOP_ALLIN_MAX_ACTION_LABEL, "MIN-RAISE");
            else
                snprintf(label, PE_PREFLOP_ALLIN_MAX_ACTION_LABEL,
                         "RAISE %.2f", a->amount);
        }
        else
            snprintf(label, PE_PREFLOP_ALLIN_MAX_ACTION_LABEL, "%s",
                     pe_action_kind_string(a->kind));
    }

    snprintf(out->context, sizeof(out->context),
             "P%d hand=%s node=%d pot=%.1f tocall=%.1f bet=%.1f raises=%d actions=",
             betting->to_act, out->hand, desc->state.tree_node_index,
             betting->pot, betting->to_call, betting->current_bet,
             (int)betting->raises_made);
    used = strnlen(out->context, sizeof(out->context));
    for (uint16_t action = 0u;
         action < action_count && used + 2u < sizeof(out->context); ++action)
    {
        int written = snprintf(out->context + used,
                               sizeof(out->context) - used, "%s%s",
                               action ? "|" : "", out->actions[action]);
        if (written < 0 || (size_t)written >= sizeof(out->context) - used)
            break;
        used += (size_t)written;
    }
}

int pe_preflop_allin_infodesc_at(const pe_preflop_allin_game_t *game,
                                 size_t index, uint64_t *out_key, char *out_text,
                                 size_t text_capacity)
{
    pe_preflop_infodesc_view_t view;
    if (!game || index >= game->desc_count || !out_key || !out_text ||
        text_capacity == 0u)
        return -1;
    preflop_desc_format(game, preflop_desc_at(game, index), &view);
    *out_key = view.key;
    snprintf(out_text, text_capacity, "%s", view.context);
    return 0;
}

int pe_preflop_allin_infodesc_find(const pe_preflop_allin_game_t *game,
                                   uint64_t key, size_t *out_index)
{
    size_t slot;
    if (!game || !out_index || !game->desc_index)
        return -1;
    slot = preflop_desc_slot(game, key);
    if (game->desc_index[slot].index == 0u)
        return -1;
    *out_index = (size_t)game->desc_index[slot].index - 1u;
    return 0;
}

int pe_preflop_allin_infodesc_view_at(
    const pe_preflop_allin_game_t *game, size_t index,
    pe_preflop_infodesc_view_t *out)
{
    if (!game || !out || index >= game->desc_count)
        return -1;
    preflop_desc_format(game, preflop_desc_at(game, index), out);
    if (out->action_count > PE_PREFLOP_ALLIN_MAX_DESC_ACTIONS)
        out->action_count = PE_PREFLOP_ALLIN_MAX_DESC_ACTIONS;
    return 0;
}

int pe_preflop_allin_infodesc_state_at(
    const pe_preflop_allin_game_t *game, size_t index,
    pe_preflop_betting_state_t *out)
{
    if (!game || !out || index >= game->desc_count)
        return -1;
    *out = preflop_desc_at(game, index)->state;
    return 0;
}
