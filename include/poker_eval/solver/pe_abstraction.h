/*
 * pe_abstraction.h - Backend-independent strength/texture abstraction port
 * (ABS-01)
 */

#ifndef POKER_EVAL_PE_ABSTRACTION_H
#define POKER_EVAL_PE_ABSTRACTION_H

#include <poker_eval/core/eval_context.h>
#include <poker_eval/engine/solvers/cfr/board_texture.h>
#include <poker_eval/engine/solvers/cfr/strength_bucketing.h>

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/** Stable abstraction-policy IDs. Existing value 0 retains the original port. */
typedef enum
{
    PE_ABSTRACTION_POLICY_STRENGTH_TEXTURE = 0,
    PE_ABSTRACTION_POLICY_NONE = 1,
    PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2 = 2,
    PE_ABSTRACTION_POLICY_LOSSLESS_SUIT = 3,
    PE_ABSTRACTION_POLICY_COUNT = 4
} pe_abstraction_policy_id_t;

enum
{
    PE_ABSTRACTION_STREET_FLOP = 1u << 0,
    PE_ABSTRACTION_STREET_TURN = 1u << 1,
    PE_ABSTRACTION_STREET_RIVER = 1u << 2,
    PE_ABSTRACTION_STREET_POSTFLOP =
        PE_ABSTRACTION_STREET_FLOP |
        PE_ABSTRACTION_STREET_TURN |
        PE_ABSTRACTION_STREET_RIVER
};

typedef struct
{
    pe_abstraction_policy_id_t id;
    const char *name;
    uint32_t schema_version;
    uint32_t street_mask;
    uint32_t deck_mask;
    uint32_t rules_mask;
    uint32_t hole_cards_mask;
    int implemented;
    int lossy;
    int supports_multistreet_mapping;
    /* Exact hand crosswalk across rules when deck/hole-card count match. */
    int supports_cross_variant_mapping;
} pe_abstraction_policy_descriptor_t;

#define PE_ABSTRACTION_HOLE_CARDS_BIT(count) (1u << (count))

/** Return a stable policy descriptor, or NULL for an unknown ID. */
const pe_abstraction_policy_descriptor_t *pe_abstraction_policy_descriptor(
    pe_abstraction_policy_id_t id);

/** Explicit dimensions supported by the existing abstraction port. */
typedef enum
{
    PE_ABSTRACTION_CARDS_IDENTITY = 0,
    PE_ABSTRACTION_CARDS_SUIT_ORBITS = 1,
    PE_ABSTRACTION_CARDS_EHS_EHS2 = 2
} pe_abstraction_card_policy_t;

typedef enum
{
    PE_ABSTRACTION_BOARD_EXACT = 0,
    PE_ABSTRACTION_BOARD_TEXTURE = 1
} pe_abstraction_board_policy_t;

typedef enum
{
    PE_ABSTRACTION_ACTION_EXACT = 0
} pe_abstraction_action_policy_t;

#define PE_ABSTRACTION_PLAN_VERSION 1u

typedef struct
{
    uint32_t version;
    pe_abstraction_card_policy_t cards;
    pe_abstraction_board_policy_t board;
    pe_abstraction_action_policy_t actions;
    pe_texture_filter_level_t texture_filter;
} pe_abstraction_policy_plan_t;

/**
 * Resolve a plan to an existing policy ID. Unsupported combinations fail
 * without changing the output. Exact actions preserve the caller's game tree.
 */
int pe_abstraction_resolve_plan(const pe_abstraction_policy_plan_t *plan,
                                pe_abstraction_policy_id_t *out_id);

typedef struct
{
    pe_strength_cluster_opts_t strength;
    pe_texture_filter_level_t texture_filter;
} pe_abstraction_config_t;

typedef struct pe_abstraction_model_t pe_abstraction_model_t;

typedef struct
{
    uint64_t peak_requested_bytes_upper;
    uint64_t resident_requested_bytes_upper;
} pe_abstraction_training_memory_t;

/** Estimate owned heap payload before training explicit hands. Bounds assume
 * valid inputs and exclude allocator overhead, stack, evaluator and C library internals,
 * caller-owned hands and the later lookup cache. No model is allocated.
 * Returns -1 on invalid shape or policy, leaving output unchanged. */
int pe_abstraction_estimate_training(pe_abstraction_policy_id_t policy,
    size_t hand_count, const pe_abstraction_config_t *config,
    pe_abstraction_training_memory_t *out);

/** Stable, read-only provenance for one trained or loaded model. */
typedef struct
{
    uint32_t schema_version;
    pe_abstraction_policy_id_t policy_id;
    eval_deck_type_t deck_type;
    eval_rules_t rules;
    mask_t training_board;
    uint32_t training_hand_count;
    uint32_t bucket_count;
    uint32_t street_mask;
    uint32_t texture_filter;
    uint64_t fingerprint_fnv1a64;
    uint32_t seed;
    uint64_t resident_model_bytes;
    uint64_t serialized_model_bytes;
    uint64_t preprocessing_nanoseconds;
    uint64_t cache_bytes;
    uint64_t cache_entries;
    uint64_t cache_capacity;
    int preprocessing_timing_available;
    int lossy;
    int provenance_available;
    pe_strength_cluster_opts_t strength_options;
    uint32_t hole_cards;
} pe_abstraction_model_info_t;

/** Read model provenance without transferring ownership. */
int pe_abstraction_model_info(const pe_abstraction_model_t *model,
                              pe_abstraction_model_info_t *out_info);

/** Train a selected policy through the same domain adapter as the port. */
int pe_abstraction_train_with_policy(pe_abstraction_model_t **out,
                                     const EvalContext *ctx,
                                     mask_t board,
                                     const mask_t *hands,
                                     size_t hand_count,
                                     const pe_abstraction_config_t *config,
                                     pe_abstraction_policy_id_t policy_id);

/** Train through the existing port using a validated plan and strength options. */
int pe_abstraction_train_plan(pe_abstraction_model_t **out,
                              const EvalContext *ctx, mask_t board,
                              const mask_t *hands, size_t hand_count,
                              const pe_strength_cluster_opts_t *strength,
                              const pe_abstraction_policy_plan_t *plan);

/** Inputs for one street, using the existing plan and training port. */
typedef struct
{
    mask_t board;
    const mask_t *hands;
    size_t hand_count;
    pe_strength_cluster_opts_t strength;
    pe_abstraction_policy_plan_t plan;
} pe_abstraction_street_spec_t;

/**
 * Train independently configured models for selected postflop streets.
 * Array indices 0, 1, 2 denote flop, turn, river. selected_streets is a
 * nonempty combination of PE_ABSTRACTION_STREET_* bits. Selected boards must
 * form a nested sequence with the corresponding card counts. Selected
 * ranges must use the same hole-card count. Unselected specs are ignored.
 *
 * out_models must contain three empty slots. On failure all slots are NULL
 * and any models created during the call are destroyed. On success each
 * selected model is owned by the caller and uses the existing port's
 * save/load/destroy, provenance and mapping operations. No game tree or
 * action policy is changed.
 */
int pe_abstraction_train_streets(
    const EvalContext *ctx, uint32_t selected_streets,
    const pe_abstraction_street_spec_t specs[3],
    pe_abstraction_model_t *out_models[3]);

/** Recover the resolved plan of a versioned model. */
int pe_abstraction_model_plan(const pe_abstraction_model_t *model,
                              pe_abstraction_policy_plan_t *out_plan);

/* Require a provenance-bearing model for the exact board, evaluator rules,
   hole-card count and resolved plan. An optional fingerprint pins the mapping.
   Legacy models without provenance cannot pass this check. */
int pe_abstraction_model_matches(const pe_abstraction_model_t *model,
    const EvalContext *ctx, mask_t board, uint32_t hole_cards,
    const pe_abstraction_policy_plan_t *plan, const uint64_t *fingerprint);

/**
 * Match the training hand multiset for identity or suit-orbit models.
 * Suit models compare canonical orbit multiplicities. Strength models do not
 * retain the training hands and cannot pass this check. Input order is ignored.
 * The caller should also check the plan with pe_abstraction_model_matches.
 */
int pe_abstraction_model_matches_hands(const pe_abstraction_model_t *model,
    const EvalContext *ctx, const mask_t *hands, size_t hand_count);

/* Load through the existing port and publish only a matching model.
   *out must be NULL. On failure it remains NULL. */
int pe_abstraction_load_checked(pe_abstraction_model_t **out, const char *path,
    const EvalContext *ctx, mask_t board, uint32_t hole_cards,
    const pe_abstraction_policy_plan_t *plan, const uint64_t *fingerprint);

/* Also check the effective strength training options. Zero fields select the
   training defaults. Bucket count is capped by the number of training hands.
   For identity and suit policies, strength must be NULL. */
int pe_abstraction_model_matches_options(const pe_abstraction_model_t *model,
    const EvalContext *ctx, mask_t board, uint32_t hole_cards,
    const pe_abstraction_policy_plan_t *plan,
    const pe_strength_cluster_opts_t *strength, const uint64_t *fingerprint);

/* Publish a loaded model only if its policy and effective options match. */
int pe_abstraction_load_options_checked(pe_abstraction_model_t **out, const char *path,
    const EvalContext *ctx, mask_t board, uint32_t hole_cards,
    const pe_abstraction_policy_plan_t *plan,
    const pe_strength_cluster_opts_t *strength, const uint64_t *fingerprint);

/** Copy the per-bucket training distribution; pass NULL/0 to query its size. */
int pe_abstraction_bucket_distribution(const pe_abstraction_model_t *model,
                                       uint32_t *counts,
                                       size_t capacity,
                                       size_t *out_required);

/**
 * Build a per-hand bucket correspondence from an earlier board to a later
 * board. Models must share deck and hole-card count; normally rules must match.
 * Exact-identity models also support cross-rule hand mapping because their
 * bucket assignment is rule-independent. Source board must be a strict subset
 * of target board. This does not map strategies or assert payoff equivalence.
 * Output buffers must each hold hand_count elements and must be disjoint.
 * Outputs are committed only on success.
 */
int pe_abstraction_lift_hands(const pe_abstraction_model_t *source,
                              const pe_abstraction_model_t *target,
                              const EvalContext *ctx,
                              const mask_t *hands,
                              size_t hand_count,
                              int source_street,
                              int target_street,
                              uint32_t *out_source_buckets,
                              size_t out_source_capacity,
                              uint32_t *out_target_buckets,
                              size_t out_target_capacity);

typedef struct {
    uint32_t source_bucket;
    uint32_t target_bucket;
    uint32_t hand_count;
    double weight;
} pe_abstraction_crosswalk_entry_t;

/* Summarize the same hand correspondence as lift_hands, by bucket pair.
   Entries are sorted by source then target bucket. Duplicate hands count
   separately, including zero-weight hands. Weights must be finite and nonnegative.
   Pass NULL/0 to query the required entry count. On insufficient capacity or
   invalid input, no output is changed. The caller owns the output buffer. */
int pe_abstraction_crosswalk(const pe_abstraction_model_t *source,
                            const pe_abstraction_model_t *target,
                            const EvalContext *ctx, const mask_t *hands,
                            const double *weights, size_t hand_count,
                            int source_street, int target_street,
                            pe_abstraction_crosswalk_entry_t *out,
                            size_t capacity, size_t *out_required);

/**
 * Lift a dense source-bucket strategy onto target buckets using per-hand
 * reach weights. Strategies are row-major with one row per source bucket and
 * the same ordered action set for every mapped hand. A non-NULL row-present
 * array has one byte per source bucket; a positive-weight hand mapped to a
 * missing row is rejected. Target buckets with no positive reach are returned
 * as zero rows with zero out_target_weight (no uniform fallback). Output
 * capacities are measured in elements and must cover the target bucket count
 * (or target bucket count times action_count for the strategy).
 */
int pe_abstraction_lift_strategy(const pe_abstraction_model_t *source,
                                 const pe_abstraction_model_t *target,
                                 const EvalContext *ctx,
                                 const mask_t *hands,
                                 const double *hand_weights,
                                 size_t hand_count,
                                 int source_street,
                                 int target_street,
                                 const double *source_strategy,
                                 const uint8_t *source_row_present,
                                 size_t action_count,
                                 double *out_target_strategy,
                                 size_t out_target_strategy_capacity,
                                 double *out_target_weight,
                                 size_t out_target_weight_capacity,
                                 uint32_t *out_target_hand_count,
                                 size_t out_target_hand_count_capacity);

/**
 * Checked strategy lift for models with the same deck and evaluation rules.
 * Each action identity must encode its full meaning, including size and
 * convention, in the caller's game. Both arrays contain action_count unique
 * IDs in strategy-column order. Different orders or rules are rejected
 * before any output is written. This does not certify tree equivalence.
 */
int pe_abstraction_lift_strategy_checked(
    const pe_abstraction_model_t *source, const pe_abstraction_model_t *target,
    const EvalContext *ctx, const mask_t *hands, const double *hand_weights,
    size_t hand_count, int source_street, int target_street,
    const double *source_strategy, const uint8_t *source_row_present,
    const uint64_t *source_action_ids, const uint64_t *target_action_ids,
    size_t action_count, double *out_target_strategy,
    size_t out_target_strategy_capacity, double *out_target_weight,
    size_t out_target_weight_capacity, uint32_t *out_target_hand_count,
    size_t out_target_hand_count_capacity);

typedef struct
{
    const char *name;
    int (*train)(pe_abstraction_model_t **out,
                 const EvalContext *ctx,
                 mask_t board,
                 const mask_t *hands,
                 size_t hand_count,
                 const pe_abstraction_config_t *config);
    int (*save)(const pe_abstraction_model_t *model, const char *path);
    int (*load)(pe_abstraction_model_t **out, const char *path);
    void (*destroy)(pe_abstraction_model_t *model);
    int (*bucket_of)(const pe_abstraction_model_t *model,
                     const EvalContext *ctx,
                     mask_t hole,
                     mask_t board,
                     int street);
    uint64_t (*texture_of)(const pe_abstraction_model_t *model,
                           mask_t board,
                           int street);
} pe_abstraction_ops_t;

/** Strength-bucket plus board-texture adapter backed by the existing engine. */
const pe_abstraction_ops_t *pe_abstraction_ops(void);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_ABSTRACTION_H */
