/*
 * pe_plo4_tree_profile.h - frozen strategy profile for versioned PLO4 river
 * trees (issue 632).
 *
 * A profile binds one behavioral strategy to the canonical tree and weighted
 * ranges declared by issue 629.  Every decision node has exactly one row,
 * ordered by the node's legal actions, and every row stores normalized
 * probabilities for all declared combos plus the padded combo width.  The
 * canonical profile hash covers the tree hash, both range hashes, the board,
 * averaging/quantization labels, every decision identity and action order,
 * and every probability bit.
 */

#ifndef POKER_EVAL_PE_PLO4_TREE_PROFILE_H
#define POKER_EVAL_PE_PLO4_TREE_PROFILE_H

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/solver/pe_plo4_river_tree.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_PLO4_TREE_PROFILE_SCHEMA "pe-plo4-frozen-strategy/v1"
#define PE_PLO4_TREE_PROFILE_AVERAGING_MAX 32u
#define PE_PLO4_TREE_PROFILE_QUANTIZATION_MAX 16u

typedef struct
{
    uint32_t node_id;
    int8_t player;
    uint16_t action_count;
    char path[192];
    char action_ids[PE_PLO4_RIVER_TREE_MAX_ACTIONS][32];
    /* Action-major: action * combo_width + combo. */
    double *probabilities;
} pe_plo4_tree_profile_row_t;

typedef struct
{
    mask_t board;
    char tree_hash[72];
    char range_hash[2][72];
    size_t combo_width;
    size_t decision_count;
    char averaging[PE_PLO4_TREE_PROFILE_AVERAGING_MAX];
    char quantization[PE_PLO4_TREE_PROFILE_QUANTIZATION_MAX];
    char hash[72];
    pe_plo4_tree_profile_row_t *rows;
} pe_plo4_tree_profile_t;

/*
 * Allocate an empty profile for a tree and canonical weighted ranges.
 * Ranges must be sorted by card mask (the canonical order produced by
 * pe_plo4_weighted_range_parse) and use a five-card river board.  Rows start
 * at zero; use pe_plo4_tree_profile_probabilities() to fill them and
 * pe_plo4_tree_profile_seal() before evaluating or writing.
 */
int pe_plo4_tree_profile_init(const pe_plo4_river_tree_t *tree,
                              const pe_plo4_weighted_range_t ranges[2],
                              mask_t board, const char *averaging,
                              pe_plo4_tree_profile_t *out_profile);
void pe_plo4_tree_profile_free(pe_plo4_tree_profile_t *profile);

const pe_plo4_tree_profile_row_t *pe_plo4_tree_profile_row_at(
    const pe_plo4_tree_profile_t *profile, size_t index);
const pe_plo4_tree_profile_row_t *pe_plo4_tree_profile_find_row(
    const pe_plo4_tree_profile_t *profile, uint32_t node_id);
double *pe_plo4_tree_profile_probabilities(pe_plo4_tree_profile_t *profile,
                                           uint32_t node_id, uint16_t action);

/* Compute the canonical strategy hash after rows are filled. */
int pe_plo4_tree_profile_seal(pe_plo4_tree_profile_t *profile);

/*
 * Validate hashes, board, combo width, full decision coverage, no off-tree or
 * duplicate rows, seat/action identity and order, and normalized probabilities
 * over the full combo width (including zero-reach rows and padded combos).
 * Returns 0 on success, -1 on any mismatch.
 */
int pe_plo4_tree_profile_validate(const pe_plo4_tree_profile_t *profile,
                                  const pe_plo4_river_tree_t *tree,
                                  const pe_plo4_weighted_range_t ranges[2],
                                  mask_t board);

/* Write the canonical JSON profile (schema pe-plo4-frozen-strategy/v1). */
int pe_plo4_tree_profile_write(FILE *out,
                               const pe_plo4_tree_profile_t *profile);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_PLO4_TREE_PROFILE_H */
