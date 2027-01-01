/*
 * pe_plo4_river_tree.h - weighted PLO4 river ranges and versioned tree (issue 629)
 *
 * The legacy pe_plo4_certification game has one fixed bet size and no raise.
 * This module adds the declarative pieces needed for a general heads-up PLO4
 * river game:
 *
 * - explicit per-seat four-card combinations with weights;
 * - a versioned pot-limit tree with half-pot/pot bets, raises to all-in,
 *   minimum raises, stack caps, optional chip rounding and reopening rules;
 * - canonical range and tree hashes plus a JSON manifest for independent
 *   certification.
 *
 * The tree is built on top of pe_betting_state so chip accounting, short
 * all-in reopening and stack caps use the same rules kernel as the rest of
 * the solver.
 */

#ifndef POKER_EVAL_PE_PLO4_RIVER_TREE_H
#define POKER_EVAL_PE_PLO4_RIVER_TREE_H

#include <stdint.h>
#include <stdio.h>

#include <poker_eval/core/modern_cardmask.h>
#include <poker_eval/solver/pe_actions.h>
#include <poker_eval/solver/pe_betting_state.h>
#include <poker_eval/solver/pe_omaha_deals.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_PLO4_RIVER_TREE_VERSION 1u
#define PE_PLO4_RIVER_TREE_MAX_SIZES 4u
#define PE_PLO4_RIVER_TREE_MAX_ACTIONS 8u
#define PE_PLO4_RIVER_TREE_MAX_NODES 256u
#define PE_PLO4_RIVER_TREE_MAX_DEPTH 32u
#define PE_PLO4_RIVER_RANGE_MAX_COMBOS 178365u

typedef struct
{
    pe_omaha_combo_t *combos;
    size_t count;
    size_t live_count;
    double positive_weight_sum;
    double declared_weight_sum;
    char hash[72];
} pe_plo4_weighted_range_t;

/*
 * Parse a comma-separated list of explicit four-card hands:
 *
 *   AsKdQcJh:0.5, KsQsJsTs:2
 *
 * Card order inside a hand is free; the canonical mask and the stored combo
 * list are sorted by card mask.  A missing weight means 1.0.  Weights must be
 * finite and non-negative; zero weights are retained as disabled combos.
 * Duplicate hands in the same list, duplicate cards and board conflicts are
 * rejected.  The empty list and a list with no positive weight are rejected.
 */
int pe_plo4_weighted_range_parse(const char *text, mask_t board,
                                 pe_plo4_weighted_range_t *out_range);
void pe_plo4_weighted_range_free(pe_plo4_weighted_range_t *range);

/* Canonical SHA-256 over sorted (four card indices, weight bits). */
int pe_plo4_weighted_range_hash(const pe_plo4_weighted_range_t *range,
                                char out_hash[72]);

typedef struct
{
    uint32_t version;
    double pot;
    double invested[2];
    double stacks[2];
    double big_blind;
    uint8_t first_to_act;
    double rake_fraction;
    double rake_cap;
    double bet_fractions[PE_PLO4_RIVER_TREE_MAX_SIZES];
    size_t bet_fraction_count;
    double raise_fractions[PE_PLO4_RIVER_TREE_MAX_SIZES];
    size_t raise_fraction_count;
    double min_raise;
    int pot_limit;
    double rounding_chip;
    uint8_t all_in_action;
    uint8_t short_all_in;
    uint32_t raise_cap;
} pe_plo4_river_tree_config_t;

typedef struct
{
    uint8_t kind;
    uint8_t is_all_in;
    int16_t size_index;
    double fraction;
    double commitment;
    double to;
    pe_action_t semantic;
    uint32_t child;
    char id[32];
} pe_plo4_tree_action_t;

typedef struct
{
    uint32_t id;
    char path[192];
    int8_t player;
    uint8_t terminal;
    uint8_t showdown;
    int8_t winner;
    pe_betting_state_t state;
    pe_action_t semantic[PE_PLO4_RIVER_TREE_MAX_ACTIONS];
    uint16_t action_count;
    pe_plo4_tree_action_t actions[PE_PLO4_RIVER_TREE_MAX_ACTIONS];
    double terminal_pot;
    double terminal_invested[2];
    double rake;
    double payoff[2];
} pe_plo4_river_tree_node_t;

typedef struct
{
    uint32_t version;
    pe_plo4_river_tree_config_t config;
    pe_betting_rules_t rules;
    pe_betting_state_t root;
    pe_plo4_river_tree_node_t *nodes;
    size_t node_count;
    size_t decision_count;
    size_t terminal_count;
    uint16_t max_action_count;
    char hash[72];
} pe_plo4_river_tree_t;

void pe_plo4_river_tree_config_default(
    pe_plo4_river_tree_config_t *out_config);

int pe_plo4_river_tree_build(const pe_plo4_river_tree_config_t *config,
                             pe_plo4_river_tree_t *out_tree);
void pe_plo4_river_tree_free(pe_plo4_river_tree_t *tree);

/* Return the node matching a betting state, or NULL. */
const pe_plo4_river_tree_node_t *pe_plo4_river_tree_find_node(
    const pe_plo4_river_tree_t *tree, const pe_betting_state_t *state);

/* Stable identifier of one action, e.g. "check", "bet:0.5", "all-in". */
const char *pe_plo4_river_tree_action_id_name(const pe_plo4_tree_action_t *a);

/* Write the canonical JSON manifest (schema pe-plo4-river-tree/v1). */
int pe_plo4_river_tree_manifest_write(
    FILE *out, const pe_plo4_river_tree_t *tree,
    const pe_plo4_weighted_range_t *ranges, mask_t board);

/* SHA-256 helper shared by the frozen-strategy identity (issue 632). */
int pe_plo4_river_tree_sha256_hex(const char *data, size_t size,
                                  char out_hash[72]);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_PLO4_RIVER_TREE_H */
