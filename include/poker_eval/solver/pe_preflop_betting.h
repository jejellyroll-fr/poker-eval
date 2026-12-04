/* pe_preflop_betting.h - sampled deals plus callback-driven betting streets. */

#ifndef PE_PREFLOP_BETTING_H
#define PE_PREFLOP_BETTING_H

#include <poker_eval/solver/pe_actions.h>
#include <poker_eval/solver/pe_betting_state.h>
#include <poker_eval/solver/pe_external_traversal.h>
#include <poker_eval/solver/pe_holdem_streets.h>
#include <poker_eval/solver/pe_preflop_deal_sampler.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct pe_preflop_betting_state_t
{
    int is_chance;
    pe_betting_state_t betting;
    mask_t holes[PE_PREFLOP_MAX_PLAYERS];
    mask_t board;
    mask_t dead_cards;
    pe_holdem_street_t street;
    /* Optional imported Monker preflop node.  -1 means that the generated
       betting rules are active (the historical behaviour). */
    int tree_node_index;
    /* Set once a decision is applied on a postflop street.  A showdown that
       no such decision depended on saw only a random board, so its payoff is
       the exact multi-board expectation rather than a single-board sample. */
    int postflop_decision;
} pe_preflop_betting_state_t;

typedef struct
{
    uint16_t (*action_count)(const pe_preflop_betting_state_t *state,
                             void *user);
    pe_action_status_t (*action_at)(const pe_preflop_betting_state_t *state,
                                    uint16_t action, pe_action_t *out,
                                    void *user);
    uint64_t (*infoset_key)(const pe_preflop_betting_state_t *state,
                            void *user);
    double (*terminal_value)(const pe_preflop_betting_state_t *state,
                             int player, void *user);
    int (*is_terminal)(const pe_preflop_betting_state_t *state, void *user);
    int (*after_action)(const pe_preflop_betting_state_t *source,
                        const pe_action_t *action,
                        pe_preflop_betting_state_t *child, void *user);
    int (*chance_child)(const pe_preflop_betting_state_t *source,
                        pe_rng_t *rng, pe_chance_sample_t *sample,
                        pe_preflop_betting_state_t *child, void *user);
    /* Optional deterministic chance port for exact traversals. Both callbacks
       must be supplied together. Outcomes are stable in [0, count) and
       apply_chance must construct the same child on every call, and outcomes
       must represent equiprobable elementary events for exact solver lanes.
       The weighted realization-reach API may supply explicit probabilities;
       this does not change exact best-response chance semantics. */
    uint32_t (*chance_outcome_count)(
        const pe_preflop_betting_state_t *state, void *user);
    int (*apply_chance)(const pe_preflop_betting_state_t *source,
                        uint32_t outcome,
                        pe_preflop_betting_state_t *child, void *user);
    /* Optional frozen behavioral policy used by exact reach analysis. */
    double (*action_probability)(
        const pe_preflop_betting_state_t *state, uint64_t infoset_key,
        uint16_t action, void *user);
} pe_preflop_betting_ops_t;

typedef struct
{
    pe_external_game_t game;
    pe_preflop_deal_sampler_t sampler;
    pe_betting_rules_t rules;
    pe_preflop_betting_state_t root;
    pe_preflop_betting_ops_t ops;
    void *user;
    pe_preflop_betting_state_t **owned_states;
    size_t owned_count;
    size_t owned_capacity;
} pe_preflop_betting_game_t;

int pe_preflop_betting_game_init(
    pe_preflop_betting_game_t *out,
    const pe_preflop_deal_sampler_t *sampler,
    const pe_betting_rules_t *rules,
    const pe_preflop_betting_state_t *root_betting,
    const pe_preflop_betting_ops_t *ops,
    void *user);

void pe_preflop_betting_game_destroy(pe_preflop_betting_game_t *game);

const pe_external_game_t *pe_preflop_betting_external(
    const pe_preflop_betting_game_t *game);

#ifdef __cplusplus
}
#endif

#endif /* PE_PREFLOP_BETTING_H */
