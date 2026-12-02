/*
 * pe_strategy_analysis.h - consumer-neutral frozen strategy context contract
 *
 * Contexts are values supplied by a solver snapshot adapter. Hashes identify
 * canonical source artifacts and the decision inputs that are not represented
 * by the scalar fields. This module performs no file I/O and depends on no
 * report, UI, or solver backend.
 */

#ifndef POKER_EVAL_PE_STRATEGY_ANALYSIS_H
#define POKER_EVAL_PE_STRATEGY_ANALYSIS_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_STRATEGY_CONTEXT_VERSION_1 1u
#define PE_STRATEGY_CONTEXT_HASH_BYTES 72u
#define PE_STRATEGY_ANALYSIS_MAX_ACTIONS 256u
#define PE_STRATEGY_ACTION_DESCRIPTOR_BYTES 64u

typedef enum pe_strategy_context_compatibility_t {
    PE_STRATEGY_CONTEXT_UNKNOWN = 0,
    PE_STRATEGY_CONTEXT_EXACT_MATCH,
    PE_STRATEGY_CONTEXT_VALIDATED_MAPPING,
    PE_STRATEGY_CONTEXT_INCOMPATIBLE
} pe_strategy_context_compatibility_t;

/**
 * Immutable identity for one frozen strategy decision context.
 *
 * Hash strings must be `sha256:` followed by 64 hexadecimal digits. The
 * caller computes each hash from its canonical serialization; this contract
 * validates its shape and compares it, but does not claim to verify a source
 * artifact it cannot read. `ordered_history_hash` includes every public
 * action in order (including folds, limps and raises). The opaque state hashes
 * cover seat state, commitments/pot/stacks, rules, payoff, rake, antes, legal
 * actions and range/chance provenance respectively.
 */
typedef struct pe_strategy_context_v1_t {
    uint32_t version;
    uint32_t game_id;
    uint32_t variant_id;
    uint32_t deck_card_count;
    uint32_t street_id;
    uint32_t acting_seat;
    uint32_t seat_count;
    uint32_t board_card_count;
    uint64_t board_mask;
    uint32_t legal_action_count;
    char decision_context_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char canonical_game_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char game_tree_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char frozen_policy_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char ordered_history_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char seat_state_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char pot_commitments_stacks_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char rules_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char payoff_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char rake_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char antes_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char legal_actions_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char range_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char chance_provenance_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
} pe_strategy_context_v1_t;

/** Return 1 only when every required field and SHA-256 reference is present. */
int pe_strategy_context_v1_is_complete(const pe_strategy_context_v1_t *context);

/**
 * Compare contexts for reuse or roll-up.
 *
 * A non-empty validated_mapping_hash is an explicit caller assertion that a
 * separately verified mapping connects the two contexts. Exact equality is
 * always preferred. Incomplete or unsupported versions return UNKNOWN;
 * complete contexts that differ return INCOMPATIBLE unless that mapping proof
 * is supplied.
 */
pe_strategy_context_compatibility_t pe_strategy_context_v1_compare(
    const pe_strategy_context_v1_t *left,
    const pe_strategy_context_v1_t *right,
    const char *validated_mapping_hash);

typedef enum pe_strategy_action_status_t {
    PE_STRATEGY_ACTION_OK = 0,
    PE_STRATEGY_ACTION_ERR_INVALID
} pe_strategy_action_status_t;

/** Canonical action vocabulary and a mapping from source positions. */
typedef struct pe_strategy_action_vocabulary_t {
    uint32_t count;
    char descriptors[PE_STRATEGY_ANALYSIS_MAX_ACTIONS]
                    [PE_STRATEGY_ACTION_DESCRIPTOR_BYTES];
    uint16_t source_to_canonical[PE_STRATEGY_ANALYSIS_MAX_ACTIONS];
} pe_strategy_action_vocabulary_t;

/**
 * Validate and lexically canonicalize one ordered legal-action vocabulary.
 *
 * Supported descriptors are fold, check, call, all_in_call, and sized
 * bet/raise actions such as `bet:0.5pot`, `raise_to:6bb`, or
 * `raise_by:100chips`. All-in bets and raises include the concrete size and
 * `reopens` / `no_reopen` semantics, e.g. `all_in_raise_to:100bb:no_reopen`.
 * Sized actions require a positive concrete size and an explicit chips, bb,
 * pot, or percent-of-pot unit. This operation only aligns actions within a
 * verified shared decision context; it does not assert that two sizes are
 * equivalent.
 */
pe_strategy_action_status_t pe_strategy_action_vocabulary_canonicalize(
    const char *const *source_descriptors,
    size_t count,
    pe_strategy_action_vocabulary_t *out);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_STRATEGY_ANALYSIS_H */
