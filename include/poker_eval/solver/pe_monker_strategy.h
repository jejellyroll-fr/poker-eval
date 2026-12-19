/*
 * pe_monker_strategy.h - a saved strategy indexed by hand
 *
 * The pieces are all in place separately: a .tree gives the topology, a .mkr
 * gives one array per decision node, pe_monker_mkr_bind_strategy says which
 * node an array belongs to, and pe_monker_classes gives the hand class an
 * array is indexed by. This joins them, so that a question a solver can use —
 * "how often does this player take this action at this node holding these four
 * cards?" — has an answer.
 *
 * Frequencies are signed bytes in half-points: the stored byte q is a signed
 * value, and the frequency step is q + 100, from 0 (never) to 200 (always).
 * The bytes of a hand row are stored in the solver's action order, which is
 * the reverse of the tree's child order, so they are reversed on the way out.
 * Each action is rounded independently, so a present row's steps sum to 200
 * within action_count // 2 half-points and are renormalised over that sum on
 * the way out. A row whose steps all equal zero is absent (unspecified); the
 * compatibility API returns a uniform distribution for it and the strict APIs
 * reject it.
 *
 * The strategy view itself does not measure quality. Turning an imported
 * strategy into an exploitability figure needs the game the tree describes,
 * and a .tree carries no board: format 33487 stores topology, pot-fraction
 * sizings, dead money and starting stacks, and the board is applied when the
 * solve is launched. A showdown terminal cannot be valued without it.
 */

#ifndef POKER_EVAL_PE_MONKER_STRATEGY_H
#define POKER_EVAL_PE_MONKER_STRATEGY_H

#include <poker_eval/solver/pe_monker.h>
#include <poker_eval/solver/pe_monker_classes.h>
#include <poker_eval/solver/pe_external_traversal.h>
#include <poker_eval/solver/pe_traversal.h>

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct pe_monker_strategy_t pe_monker_strategy_t;

/** How a Monker strategy row was represented in its source archive. */
typedef enum
{
    PE_MONKER_STRATEGY_ROW_UNSPECIFIED = 0,
    PE_MONKER_STRATEGY_ROW_BYTE_QUANTIZED = 1
} pe_monker_strategy_row_encoding_t;

/** Source metadata for one decoded Monker hand/action row. */
/* Decoder identity for storedstrategyN rows. Version 2 decodes signed
 * half-points in reverse child order. Strict analysis and certification must
 * reject artifacts produced by a stale or unknown decoder version. */
#define PE_MONKER_STRATEGY_DECODER_VERSION 2u

typedef struct
{
    pe_monker_strategy_row_encoding_t encoding;
    uint16_t action_count;
    /* Raw unsigned sum of the stored bytes, kept for archive diagnostics. */
    uint64_t stored_byte_sum;
    /* Decoded half-point sum: 0 for an absent row, near 200 for a present
       row (within action_count // 2, each step in 0..200). */
    uint64_t stored_step_sum;
} pe_monker_strategy_row_provenance_v1_t;

/** Map one vector-lane combo in a game state to a tree node and four cards. */
typedef int (*pe_monker_combo_decoder_fn)(const void *state,
                                          pe_combo_id_t combo,
                                          int *out_node,
                                          int out_cards[4],
                                          void *user);

/** A borrowed vector-game view whose strategy callback reads Monker bytes. */
typedef struct
{
    pe_vector_game_t game;
    const pe_vector_game_t *base;
    const pe_monker_strategy_t *strategy;
    pe_monker_combo_decoder_fn decode_combo;
    void *decode_user;
} pe_monker_strategy_game_t;

/** Decode the source node and concrete Omaha hand carried by an external
 * game state. The external game must preserve the same ordered action
 * vocabulary as the Monker tree at the decoded node. */
typedef int (*pe_monker_external_state_decoder_fn)(const void *state,
                                                   int *out_node,
                                                   int out_cards[4],
                                                   void *user);

/** Borrowed external-game view that supplies strict Monker action rows. */
typedef struct
{
    pe_external_game_t game;
    const pe_external_game_t *base;
    const pe_monker_strategy_t *strategy;
    pe_monker_external_state_decoder_fn decode_state;
    void *decode_user;
} pe_monker_strategy_external_game_t;

/**
 * Join a stored strategy to its tree and to the hand-class numbering.
 *
 * Borrows all three: none may be freed while the view is open. Fails if the
 * stored slots do not bind to the tree, so a view that opens is one whose
 * every array is known to belong to the node it is read against.
 */
pe_monker_status_t pe_monker_strategy_open(
    const struct mpf_tree_def_t *tree,
    const pe_monker_mkr_strategy_t *stored,
    const pe_monker_classes_t *classes,
    pe_monker_strategy_t **out);

void pe_monker_strategy_close(pe_monker_strategy_t *view);

/** Decoder identity of storedstrategyN rows in this build. Strict analysis and
 * certification must reject artifacts whose recorded decoder_version differs. */
uint32_t pe_monker_strategy_decoder_version(void);

/** The hand classes the view is indexed by, and the tree it is bound to. */
uint32_t pe_monker_strategy_class_count(const pe_monker_strategy_t *view);

/**
 * The action probabilities at `node` for the hand `cards` (four distinct card
 * indices, any order).
 *
 * `out_probs` receives one probability per action, in the tree's child order.
 * The decoded half-point steps are renormalised over their own sum, because
 * each action carries its own rounding (the raw tolerance is action_count // 2
 * half-points). When the archive holds an absent row for that hand (every
 * step is zero, stored bytes all 156),
 * stored bytes all 156), the actions come back uniform and `out_specified` is
 * set to 0. Invalid bytes or a malformed step sum fail with
 * PE_MONKER_ERR_INVALID_HEADER instead of falling back. Passing NULL for
 * `out_specified` is allowed; the difference between "plays uniformly" and
 * "was never given a strategy" is then silently lost, which is the caller's
 * choice to make.
 */
pe_monker_status_t pe_monker_strategy_probs(
    const pe_monker_strategy_t *view,
    int node,
    const int *cards,
    double *out_probs,
    size_t capacity,
    uint16_t *out_action_count,
    int *out_specified);

/**
 * Read a strategy row and preserve its source encoding metadata.
 *
 * The probabilities have the same decoded values and missing-row uniform
 * fallback as pe_monker_strategy_probs(). `out_provenance` distinguishes an
 * absent/unspecified row from decoded half-point row data and records both the
 * raw byte sum and the decoded step sum. Each action's rounding error against
 * the pre-quantized frequency is at most 0.5 half-point = 1/400.
 */
pe_monker_status_t pe_monker_strategy_probs_with_provenance_v1(
    const pe_monker_strategy_t *view,
    int node,
    const int *cards,
    double *out_probs,
    size_t capacity,
    pe_monker_strategy_row_provenance_v1_t *out_provenance);

/**
 * Wrap a vector game with the imported Monker strategy.
 *
 * The base game supplies topology, chance and terminal values. The decoder
 * supplies the corresponding Monker tree node and canonical four-card hand
 * for each combo in a state. The returned game borrows every input and is
 * valid while `adapter` and those inputs remain alive.
 */
pe_monker_status_t pe_monker_strategy_vector_game_init(
    pe_monker_strategy_game_t *adapter,
    const pe_vector_game_t *base,
    const pe_monker_strategy_t *strategy,
    pe_monker_combo_decoder_fn decode_combo,
    void *decode_user);

/**
 * Initialize the same borrowed vector-game view in fail-closed mode.
 *
 * Unlike the compatibility initializer above, this adapter returns a
 * strategy callback error when any queried combo/node row was not specified
 * in the archive. This is required for imported-strategy certification:
 * `pe_monker_strategy_probs` still exposes its documented uniform fallback,
 * but the certification path must not mistake that fallback for imported
 * data. Use `pe_exploitability_vector` (or a best-response API) on the
 * returned game to obtain the independent measurement.
 */
pe_monker_status_t pe_monker_strategy_vector_game_init_strict(
    pe_monker_strategy_game_t *adapter,
    const pe_vector_game_t *base,
    const pe_monker_strategy_t *strategy,
    pe_monker_combo_decoder_fn decode_combo,
    void *decode_user);

/**
 * Wrap an enumerable external game with a strictly specified Monker policy.
 *
 * The game adapter owns topology, chance, and terminal payoffs. `decode_state`
 * maps each player state to the corresponding node in the imported Monker
 * tree and its concrete four-card hand. A missing source row, decode failure,
 * or action-count mismatch yields a non-finite policy probability; exact
 * realization-reach and best-response domain APIs reject that policy instead
 * of silently substituting the compatibility uniform fallback. All inputs
 * are borrowed and must outlive the returned view.
 */
pe_monker_status_t pe_monker_strategy_external_game_init_strict(
    pe_monker_strategy_external_game_t *adapter,
    const pe_external_game_t *base,
    const pe_monker_strategy_t *strategy,
    pe_monker_external_state_decoder_fn decode_state,
    void *decode_user);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_MONKER_STRATEGY_H */
