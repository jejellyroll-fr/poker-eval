/*
 * pe_traversal.h - Traversal lane port (architecture v3, VEC-02)
 *
 * The vector traversal owns the descent and the per-combo reach vectors. It
 * emits raw regret deltas into a batch; regret rules, averaging and discount
 * are deliberately outside this port.
 */

#ifndef POKER_EVAL_PE_TRAVERSAL_H
#define POKER_EVAL_PE_TRAVERSAL_H

#include <poker_eval/solver/pe_storage_port.h>
#include <poker_eval/solver/pe_batch.h>
#include <poker_eval/solver/pe_game_rules.h>
#include <poker_eval/solver/pe_vector.h>
#include <poker_eval/solver/pe_telemetry.h>

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_TRAVERSAL_MAX_PLAYERS 8u

typedef struct pe_traversal_ctx_t pe_traversal_ctx_t;

typedef const void *(*pe_vector_apply_chance_fn)(const void *state,
                                                  int outcome,
                                                  void *user);

/* Optional passive observation of a terminal's live per-combo reaches. The
 * state and reach vectors are borrowed for the duration of the callback.
 * Returning non-zero aborts the traversal. */
typedef int (*pe_traversal_terminal_reach_observer_fn)(
    const void *state, const pe_reach_vec_t *reach, uint8_t player_count,
    double chance_reach, uint64_t iteration, void *user);

/* Return non-zero when two private-combo entries can coexist in `state`.
 * A missing callback means that the combo dimensions are independent and all
 * entries are considered compatible. Combo ids are pe_combo_id_t (VEC-02), so
 * the full 178,365-combo PLO4 river range arrives without truncation. */
typedef int (*pe_vector_combo_compatible_fn)(const void *state,
                                             uint8_t player,
                                             pe_combo_id_t player_combo,
                                             uint8_t opponent,
                                             pe_combo_id_t opponent_combo,
                                             void *user);

/* Optional perfect-recall response partition within an information set.
 * Combos with the same key must share one best-response action. This supports
 * measuring a restricted (e.g. bucket-level) response without changing the
 * policy or terminal game. */
typedef uint64_t (*pe_vector_response_group_fn)(const void *state,
                                                uint64_t infoset_key,
                                                uint8_t player,
                                                pe_combo_id_t combo,
                                                void *user);

/*
 * The rules adapter used by the VEC-02 skeleton. States are borrowed and may
 * be static; apply_action returns another borrowed state. Later tickets will
 * replace this compact surface with pe_game_rules_t without changing the
 * traversal port.
 */
typedef struct pe_vector_game_t
{
    const void *root;
    void *user;
    uint8_t player_count;
    pe_combo_count_t combo_count;

    /* Exact chance enumeration is optional. A game with these callbacks
     * unset has no chance nodes; outcome weights are normalized per state. */
    int (*is_chance)(const void *state, void *user);
    uint16_t (*chance_outcome_count)(const void *state, void *user);
    double (*chance_outcome_weight)(const void *state, uint16_t outcome,
                                    void *user);
    pe_vector_apply_chance_fn apply_chance;

    int (*is_terminal)(const void *state, void *user);
    int (*acting_player)(const void *state, void *user);
    uint16_t (*action_count)(const void *state, void *user);
    uint64_t (*infoset_key)(const void *state, void *user);

    /* Fill one action's probability vector. NULL means uniform strategy. */
    int (*strategy)(const void *state, uint64_t infoset_key,
                    uint16_t action, pe_value_vec_t *out, void *user);
    const void *(*apply_action)(const void *state, uint16_t action, void *user);

    /* Optional terminal callback. Each output vector is conditional on that
       player's own combo; `reach` carries the current range of every player.
       This lets a rules adapter apply blockers and evolving reaches once. */
    int (*terminal_values)(const void *state,
                           const pe_reach_vec_t *reach,
                           pe_value_vec_t *out_values, uint8_t player_count,
                           void *user);
    /* Optional lifetime hook for a child returned by apply_action.  The
       traversal calls it after the child has been fully consumed. */
    void (*release_state)(const void *state, void *user);
    /* Optional private-combo compatibility callback used for counterfactual
       opponent reach. It is deliberately separate from terminal_values so
       the traversal can weight regrets without guessing from combo indexes. */
    pe_vector_combo_compatible_fn combo_compatible;
    /* Optional per-combo compatible opponent mass, the same quantity the
       compatibility callback defines by enumeration. `player` is the combo
       owner; out_mass->v[combo] must receive the product of every other
       player's reach over the combos compatible with it. When set, the best
       response and policy value use one call per terminal instead of one
       compatibility check per (own combo, opponent combo) pair, which is what
       keeps a full 178,365-combo PLO4 range tractable. In a heads-up game
       the CFR vector traversal also uses it, per decision node, for the
       opponent's action weights and the counterfactual opponent reach of the
       regret update; with more players it keeps the pairwise walk. A
       non-zero return fails the measurement or the iteration. */
    int (*combo_mass)(const void *state, const pe_reach_vec_t *reach,
                      uint8_t player, pe_value_vec_t *out_mass, void *user);
    /* Optional private-combo prior mass (issue #283). Returning a weight per
       combo lets a range carry non-uniform weights: the best-response and
       exploitability entry points seed their root reach with it instead of
       starting every combo at 1. It must be finite and non-negative; a
       non-zero return fails the measurement. Unset means uniform, so every
       existing adapter is unaffected. Full-vector training uses these weights
       only after opting in through pe_solver_set_weighted_priors or calling
       pe_traversal_set_root_priors after begin_iteration. */
    int (*combo_prior)(uint8_t player, pe_combo_id_t combo,
                       double *out_weight, void *user);
    /* Optional response grouping. Unset preserves the game's native BR
       semantics; when set, the solver constrains each response infoset by the
       returned per-combo group key. */
    pe_vector_response_group_fn response_group;
    void *response_group_user;
    /* Optional heads-up public-card enumeration. A combo is available when it
       contains no public card in state. Return a negative value on error.
       Supply both callbacks together. The denominator is the sum of outcome
       weights legal for EACH compatible private pair, before any restriction
       to a subset of outcomes. Thus a restricted tree can carry less than
       unit chance mass. Existing chance games retain per-state normalization.
       Terminal values must be conditional on the compatible opponent reach,
       as for ordinary vector traversal. Best-response and exploitability
       measurement use the same public-card masks and denominator. Sampled
       vector traversal rejects this mode. */
    int (*combo_available)(const void *state, uint8_t player,
                           pe_combo_id_t combo, void *user);
    double (*chance_weight_denominator)(const void *state, void *user);
    /* Optional validation of stored locks on every full-vector visit, including
     * after checkpoint reload or a low-level storage write. Return 1 only
     * when the action is legal for this actor and private combo at this state.
     * Zero and negative results reject any positive probability. The callback
     * must handle unavailable combos explicitly if the game stores placeholders.
     * Unset preserves the existing unrestricted lock contract. */
    int (*locked_action_legal)(const void *state, uint8_t player,
                               uint16_t action, pe_combo_id_t combo, void *user);
} pe_vector_game_t;

struct pe_traversal_ctx_t
{
    const pe_vector_game_t *game;
    const pe_storage_ops_t *storage;
    void *storage_self;
    pe_reach_vec_t reach[PE_TRAVERSAL_MAX_PLAYERS];
    size_t visited_nodes;
    size_t terminal_nodes;
    pe_telemetry_counters_t counters;
    /* Private, thread-local scratch arena owned by the full vector lane. */
    void *arena;
    uint64_t iteration;
    pe_traversal_terminal_reach_observer_fn on_terminal_reach;
    void *terminal_reach_user;
    int regret_mode;
    double pdcfr_alpha;
    /* -1 updates every acting player; PCFR+ sets one player per pass. */
    int update_player;
    int initialized;
};

typedef struct
{
    const char *name;
    uint64_t required_caps;
    int (*begin_iteration)(pe_traversal_ctx_t *ctx, uint64_t iteration);
    int (*run_iteration)(pe_traversal_ctx_t *ctx, pe_update_batch_t *out_batch);
    int (*end_iteration)(pe_traversal_ctx_t *ctx, uint64_t iteration);
} pe_traversal_ops_t;

typedef int (*pe_vector_chance_sample_fn)(const void *state,
                                          pe_rng_t *rng,
                                          pe_chance_sample_t *out,
                                          void *user);

/** Context for one-vector-per-combo chance sampling (VEC-08). */
typedef struct
{
    const pe_vector_game_t *game;
    pe_vector_chance_sample_fn sample_chance;
    pe_vector_apply_chance_fn apply_chance;
    void *user;
    pe_rng_t rng;
    pe_reach_vec_t reach[PE_TRAVERSAL_MAX_PLAYERS];
    pe_value_vec_t values[PE_TRAVERSAL_MAX_PLAYERS];
    size_t visited_nodes;
    size_t terminal_nodes;
    size_t sampled_chance_nodes;
    double importance_ratio;
    int initialized;
} pe_chance_vector_ctx_t;

/* Both entry points reject a game whose combo_count exceeds
 * PE_COMBO_COUNT_MAX. Beyond that bound the API returns a documented error
 * rather than overflowing an index or truncating one. The update batch,
 * storage records and the v4 checkpoint format all carry 32-bit combo counts,
 * so a full 178,365-combo PLO4 river range fits every lane. */
int pe_traversal_ctx_init(pe_traversal_ctx_t *ctx,
                          const pe_vector_game_t *game);
int pe_traversal_ctx_set_storage(pe_traversal_ctx_t *ctx,
                                 const pe_storage_ops_t *storage,
                                 void *storage_self);

/* After begin_iteration, replace unit root reaches with the game's declared
 * combo priors. All weights must be finite and nonnegative, with positive
 * mass for each player. Failure leaves the existing reaches unchanged.
 * Call once per iteration when using weighted full-vector solving. */
int pe_traversal_set_root_priors(pe_traversal_ctx_t *ctx);

/* Change an existing infoset's lock at an iteration boundary and invalidate
 * the entire stored solve history, including ancestors, current strategies,
 * predictions and algorithm state. A NULL policy with
 * length zero unlocks the infoset. Otherwise policy is a complete
 * [action][combo] distribution. Other locked policies are preserved.
 *
 * Discard pending update batches before calling. On success the caller must
 * restart its iteration schedule at one and solve from the original root.
 * Compact storage may round a saved policy. The traversal normalizes small
 * quantization residuals when reading it. Raw storage flag and value writes
 * remain low-level operations and do not
 * perform this invalidation. Returns -1 for an invalid policy, missing
 * infoset or unsupported storage adapter.
 */
int pe_traversal_set_lock_and_reset(pe_traversal_ctx_t *ctx, uint64_t key,
                                     const double *policy, size_t length);

/* Return 1 for a legal action on this private combo, 0 for illegal, and a
 * negative value when legality cannot be established. The caller supplies
 * the same action ordering as the stored infoset. */
typedef int (*pe_lock_action_legal_fn)(uint64_t key, uint16_t action,
                                       pe_combo_id_t combo, void *user);

/* Validate every positive-probability action before changing any history.
 * A non-NULL policy requires a validator. Unlocking accepts a NULL validator.
 * This checks the proposed lock at write time. Callers must preserve the
 * game/action mapping across checkpoint reloads. */
int pe_traversal_set_lock_and_reset_checked(
    pe_traversal_ctx_t *ctx, uint64_t key, const double *policy, size_t length,
    pe_lock_action_legal_fn legal, void *user);
void pe_traversal_ctx_destroy(pe_traversal_ctx_t *ctx);

const pe_traversal_ops_t *pe_traversal_full_vector_ops(void);

int pe_chance_vector_ctx_init(pe_chance_vector_ctx_t *ctx,
                              const pe_vector_game_t *game,
                              pe_vector_chance_sample_fn sample_chance,
                              pe_vector_apply_chance_fn apply_chance,
                              uint64_t seed);
void pe_chance_vector_ctx_destroy(pe_chance_vector_ctx_t *ctx);
int pe_chance_vector_run(pe_chance_vector_ctx_t *ctx);
const pe_value_vec_t *pe_chance_vector_values(
    const pe_chance_vector_ctx_t *ctx, uint8_t player);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_TRAVERSAL_H */
