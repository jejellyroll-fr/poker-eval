/* pe_preflop_allin_game.h - production preflop game over sampled deals (Lane B)
 *
 * One configurable betting street in front of sampled private deals. With
 * postflop_streets enabled, completed betting rounds continue through public
 * flop, turn, and river chance nodes before the showdown. Fold-outs and
 * called pots are evaluated with the same deterministic sampled-deal model;
 * known river boards use exact high-hand and side-pot resolution.
 */

#ifndef POKER_EVAL_PE_PREFLOP_ALLIN_GAME_H
#define POKER_EVAL_PE_PREFLOP_ALLIN_GAME_H

#include <poker_eval/range.h>
#include <poker_eval/solver/pe_external_traversal.h>
#include <poker_eval/solver/pe_preflop_betting.h>
#include <poker_eval/solver/pe_storage.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_PREFLOP_ALLIN_MAX_PLAYERS 6
#define PE_PREFLOP_ALLIN_MAX_RAISE_SIZES 6
#define PE_PREFLOP_ALLIN_MAX_ACTION_LABEL 64
#define PE_PREFLOP_ALLIN_MAX_DESC_ACTIONS 16

struct mpf_tree_def_t;

typedef struct
{
    /* Hold'em or PLO4/PLO5/PLO6. */
    pe_preflop_variant_t variant;
    int player_count;
    /* Chip stacks before forced bets. */
    double stacks[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    /* Forced bets: player 0 posts small_blind, player 1 posts big_blind,
       every later player posts ante (0 disables). Heads-up player 0 acts
       first; multiway games start at player 2 (UTG abstraction).
       has_root_posts below replaces this seating. */
    double small_blind;
    double big_blind;
    double ante;
    /* Betting structure. */
    double min_raise;
    int raise_cap; /* 0 = unlimited */
    /* Raise increments above the call (chips) offered at every decision.
       Sizes illegal in a state are filtered out per state. */
    double raise_sizes[PE_PREFLOP_ALLIN_MAX_RAISE_SIZES];
    int raise_count;
    /* When zero, plain calls are only legal when they put the caller all in;
       this yields all-in-or-fold style trees. */
    int allow_nonallin_call;
    /* When set, a completed preflop round advances through flop, turn and
       river chance nodes before the terminal showdown. */
    int postflop_streets;
    /* Optional imported Monker preflop tree.  Its terminal betting nodes are
       followed by automatic flop/turn/river dealing and showdown when
       tree_showdown is set.  A showdown that no postflop decision depended
       on - a preflop all-in, or a tree that ends before the flop - is priced
       with the same showdown_samples-board expectation the generated game
       uses, so the single dealt board never biases the sampled best
       response. */
    const struct mpf_tree_def_t *tree;
    int tree_showdown;
    /* Showdown resolution. */
    int showdown_samples; /* sampled boards per called terminal */
    uint64_t showdown_seed;
    /* Postflop root (Lane B street trees).  root_street == 0 (preflop)
     * preserves the classic blind-posted root.  A nonzero street (flop /
     * turn / river) roots the game there with the fixed board, pot and
     * first actor below: blinds are ignored, stacks are taken as-is
     * (remaining stacks), and hole cards are sampled per iteration with
     * the board dead.  Tree decisions are followed on every street the
     * tree declares; later streets roll out to showdown. */
    int root_street;
    uint64_t root_board; /* card mask of the fixed flop/turn/river board */
    double root_pot;
    int root_to_act; /* seating index to act first, -1 = seat 0 */
    /* Seat-by-seat forced bets at a preflop root (root_street == 0).  When
     * has_root_posts is set, root_posts[p] is what player p has in front of
     * them before the first decision, replacing small_blind / big_blind /
     * ante, the largest post is the bet to call, and root_to_act names the
     * first actor.  This plays a tree in its own seat numbering: a native
     * Monker multiway tree posts the SB on seat 1 and the BB on seat 2 and
     * opens on the last seat, which the classic root (SB = 0, BB = 1,
     * multiway opens on 2) cannot express. */
    int has_root_posts;
    double root_posts[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    /* An externally funded splash: money already in the pot that belongs to
     * nobody (a room's contribution, a Monker header's dead money).  It goes
     * in the root pot and is nobody's investment, so it raises neither a
     * seat's post, nor the bet to call, nor the minimum raise.  A preflop
     * root takes it with or without has_root_posts.  A postflop root refuses
     * it: there root_pot is already the whole pot. */
    double root_dead_money;
    /* The ante every seat's root_posts include (0 without one).  It is not
     * part of the live bet: the root minimum raise is the largest post less
     * it, so over a straddle of 2 a minimum raise goes to 4.  Read only
     * with has_root_posts. */
    double root_ante;
    /* The tree's actor labels are a guess, not data: replay the tree through
     * the betting engine at creation and let each node act for the seat the
     * engine hands the action to.  A Monker .tree stores no actor, and its
     * reader's "next seat" label is wrong once the action wraps past a
     * folded or all-in player.  Leave unset for trees that name their
     * players (JSON), so a mislabelled node still fails loudly. */
    int tree_actors_from_betting;
    /* Every player holds the complete range ("any hand").  The `ranges`
     * argument to pe_preflop_allin_game_create is then ignored and may be
     * NULL: deals are drawn straight from the live deck.
     *
     * This is what makes 5- and 6-card Omaha solvable.  A full PLO6 range is
     * C(52,6) = 20,358,520 combos -- 326 MB per player to store, and the
     * enumerated proposal walks that list once per player per drawn deal.
     * The complete-range draw is O(hole_cards) and yields the same
     * distribution and the same importance weight. */
    int complete_ranges;
    /* Bit p set: player p holds the complete range while the others keep an
     * explicit range (a mixed spot).  Ignored when complete_ranges is set,
     * which then reads as every bit set.  This is what makes a restricted
     * range mixed with "100%" usable on a 5- or 6-card game: the complete
     * player is drawn from the live deck instead of from a combo list that
     * cannot be materialised. */
    uint8_t complete_mask;
    /* Board abstraction folded into the infoset key
     * (pe_texture_filter_level_t).  0 = none: boards are told apart exactly,
     * up to the suit isomorphism that is always applied.
     *
     * Above zero, boards that a level cannot tell apart share a strategy, so
     * one sampled board answers for every board in its texture class -- the
     * standard way a sampled solver covers a board space it cannot enumerate.
     * Unlike the suit isomorphism this is an APPROXIMATION: two boards of the
     * same class are not the same game, and the strategy they share is an
     * average of both.  Off by default for that reason. */
    int board_texture_level;
} pe_preflop_allin_rules_t;

typedef struct pe_preflop_allin_game_t pe_preflop_allin_game_t;

/* Human-readable snapshot of one sampled decision infoset. The solve is
 * sampled, so a row is an observed exact deal/context, not a claim that all
 * combinations have been enumerated. */
typedef struct
{
    uint64_t key;
    int actor;
    int tree_node_index;
    double pot;
    double to_call;
    char hand[32];
    uint16_t action_count;
    char actions[PE_PREFLOP_ALLIN_MAX_DESC_ACTIONS]
                 [PE_PREFLOP_ALLIN_MAX_ACTION_LABEL];
    char context[192];
} pe_preflop_infodesc_view_t;

/* Create the game from rules and one prepared (deduplicated, normalised)
 * pe_range_t per player. The ranges are borrowed; the caller keeps them
 * alive until destroy. Returns NULL on invalid input. */
pe_preflop_allin_game_t *pe_preflop_allin_game_create(
    const pe_preflop_allin_rules_t *rules, pe_range_t *const *ranges);

void pe_preflop_allin_game_destroy(pe_preflop_allin_game_t *game);

/* External-sampling representation, owned by the game. */
const pe_external_game_t *pe_preflop_allin_external(
    const pe_preflop_allin_game_t *game);

int pe_preflop_allin_player_count(const pe_preflop_allin_game_t *game);

/* The root the game actually plays, before any card is dealt: what each seat
 * has posted and has behind (0 for a seat all in from its post), the pot
 * (posts plus dead money, or the given postflop pot), the minimum raise and
 * who acts first.  It reflects every source that shaped
 * the root -- blinds, seat-by-seat posts, a postflop root -- so a caller
 * reporting the solved game describes this rather than its own inputs. */
typedef struct
{
    int street;
    int first_to_act;
    double pot;
    double dead_money; /* externally funded part of pot, 0 when none */
    double min_raise; /* smallest legal raise increment at the root */
    double posts[PE_PREFLOP_ALLIN_MAX_PLAYERS];
    double behind[PE_PREFLOP_ALLIN_MAX_PLAYERS];
} pe_preflop_root_view_t;

/* 0 on success, -1 on a NULL argument. */
int pe_preflop_allin_root_view(const pe_preflop_allin_game_t *game,
                               pe_preflop_root_view_t *out);

/* Seat the tree node at node_index acts for, as play binds it: replayed
 * through the betting engine under rules.tree_actors_from_betting, the
 * tree's own label otherwise.  -1 without a tree or out of range. */
int pe_preflop_allin_tree_actor(const pe_preflop_allin_game_t *game,
                                int node_index);

/* Attach the storage the solve loop updates. While set, the game answers
 * action_probability with the current regret-matching strategy so opponents
 * are sampled by policy instead of uniformly. */
void pe_preflop_allin_game_set_storage(pe_preflop_allin_game_t *game,
                                       pe_storage_t *storage);

/* Select the policy exposed by action_probability after a solve.  The
 * default is regret matching for traversal sampling.  Reports that evaluate
 * the exported average strategy set this before running frozen-policy
 * rollouts. In this mode, a missing infoset or an average row with no mass
 * returns a non-finite probability unless the explicit uniform fallback
 * below is enabled. */
void pe_preflop_allin_game_set_average_policy(pe_preflop_allin_game_t *game,
                                              int enabled);

/* Complete an average policy at infosets with no accumulated average mass
 * using a uniform distribution. This is opt-in because it defines behavior
 * the solve did not learn. It is intended for conditional rollouts and must
 * be recorded as part of their policy provenance. */
void pe_preflop_allin_game_set_average_policy_uniform_fallback(
    pe_preflop_allin_game_t *game, int enabled);

/* Bound the description table to `max_bytes` (0 = unbounded, the default).
 *
 * Descriptions exist only so a report can print human-readable rows, and a
 * report prints a few thousand of them.  A sampled multi-street solve
 * materialises tens of millions of infosets, and at 448 bytes each the table
 * was three quarters of the solve's memory -- the run hit its memory budget
 * paying for rows nobody would ever read.  Past the bound, recording stops
 * and the solve carries on at full accuracy; the descriptions kept are the
 * earliest, which are also the most-visited and so the ones worth reporting.
 */
void pe_preflop_allin_game_set_desc_limit(pe_preflop_allin_game_t *game,
                                          size_t max_bytes);

/* Bytes the description table holds, and whether the bound above stopped it
 * from recording more. */
size_t pe_preflop_allin_infodesc_bytes(const pe_preflop_allin_game_t *game);
int pe_preflop_allin_infodesc_limited(const pe_preflop_allin_game_t *game);

/* Betting-context description recorded the first time an infoset key is
 * produced, for human-readable exports. Stable until destroy. */
size_t pe_preflop_allin_infodesc_count(const pe_preflop_allin_game_t *game);
int pe_preflop_allin_infodesc_at(const pe_preflop_allin_game_t *game,
                                 size_t index, uint64_t *out_key,
                                 char *out_text, size_t text_capacity);

/* Index of the description recorded for `key`, or -1 when the key was never
 * seen.  The game already maintains the key -> index map that recording needs,
 * so a reader has no reason to scan the descriptions itself: a report that did
 * was quadratic in the number of infosets, which on a long solve is millions. */
int pe_preflop_allin_infodesc_find(const pe_preflop_allin_game_t *game,
                                   uint64_t key, size_t *out_index);

int pe_preflop_allin_infodesc_view_at(
    const pe_preflop_allin_game_t *game, size_t index,
    pe_preflop_infodesc_view_t *out);

/* Copy the complete sampled state behind a decision description. This is used
 * by result evaluators for per-hand EV rollouts. */
int pe_preflop_allin_infodesc_state_at(
    const pe_preflop_allin_game_t *game, size_t index,
    pe_preflop_betting_state_t *out);

/* Terminal-value oracles, exposed for tests. showdown_equity fills
 * out_equity[0..player_count-1] for the given hole masks. */
int pe_preflop_allin_showdown_equity(const pe_preflop_allin_game_t *game,
                                     const mask_t *holes, double *out_equity);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_PREFLOP_ALLIN_GAME_H */
