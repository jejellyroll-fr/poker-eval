/* Lane B integration: correlated private deals enter a real betting state. */

#include <poker_eval/solver/pe_preflop_betting.h>
#include <poker_eval/solver/pe_external_best_response.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_solver_config.h>

#include <stdio.h>

static uint16_t action_count(const pe_preflop_betting_state_t *state,
                             void *user)
{
    (void)state;
    (void)user;
    return 2u;
}

static pe_action_status_t action_at(const pe_preflop_betting_state_t *state,
                                    uint16_t action, pe_action_t *out,
                                    void *user)
{
    (void)user;
    if (!out || action > 1u)
        return PE_ACTION_ERR_NULL_ARGUMENT;
    *out = (pe_action_t){0};
    if (state->betting.to_call > 0.0)
        out->kind = action == 0u ? PE_ACTION_FOLD : PE_ACTION_CALL;
    else
    {
        out->kind = action == 0u ? PE_ACTION_CHECK : PE_ACTION_BET;
        out->amount_kind = action == 0u ? PE_AMOUNT_NONE : PE_AMOUNT_CHIPS;
        out->amount = action == 0u ? 0.0 : 1.0;
    }
    return PE_ACTION_OK;
}

static uint64_t infoset_key(const pe_preflop_betting_state_t *state,
                            void *user)
{
    (void)user;
    return (uint64_t)(unsigned)state->betting.to_act |
           ((uint64_t)(state->betting.to_call > 0.0) << 8) |
           ((uint64_t)state->betting.raises_made << 16) |
           (state->holes[0] << 24);
}

static double terminal_value(const pe_preflop_betting_state_t *state,
                             int player, void *user)
{
    (void)state;
    (void)player;
    (void)user;
    return 0.0;
}

static uint32_t exact_chance_count(const pe_preflop_betting_state_t *state,
                                   void *user)
{
    (void)user;
    return state->is_chance ? 2u : 0u;
}

static int apply_exact_chance(const pe_preflop_betting_state_t *source,
                              uint32_t outcome,
                              pe_preflop_betting_state_t *child, void *user)
{
    (void)user;
    if (!source || !source->is_chance || !child || outcome >= 2u)
        return -1;
    child->betting = source->betting;
    child->board = source->board;
    child->dead_cards = source->dead_cards;
    child->street = source->street;
    child->postflop_decision = source->postflop_decision;
    child->holes[0] = mask_set(mask_set(MASK_EMPTY, (int)outcome),
                               (int)outcome + 13);
    child->holes[1] = mask_set(mask_set(MASK_EMPTY, (int)outcome + 1),
                               (int)outcome + 14);
    return 0;
}

static double frozen_action_probability(
    const pe_preflop_betting_state_t *state, uint64_t key,
    uint16_t action, void *user)
{
    (void)state;
    (void)key;
    (void)user;
    return action < 2u ? 0.5 : 0.0;
}

static int terminal_after_action(const pe_preflop_betting_state_t *state,
                                 void *user)
{
    (void)user;
    return state->betting.terminal;
}

static int end_after_one_action(const pe_preflop_betting_state_t *source,
                                const pe_action_t *action,
                                pe_preflop_betting_state_t *child, void *user)
{
    (void)source;
    (void)action;
    (void)user;
    child->betting.terminal = 1u;
    return 0;
}

static double weighted_deal_probability(const void *state, uint32_t outcome,
                                        void *user)
{
    (void)state;
    (void)user;
    return outcome == 0u ? 0.25 : outcome == 1u ? 0.75 : 0.0;
}

typedef struct
{
    uint64_t keys[4];
    double reaches[4];
    size_t count;
} observed_reaches_t;

static int observe_preflop_reach(uint64_t key, uint8_t actor,
                                uint16_t actions, double reach, void *user)
{
    observed_reaches_t *observed = user;
    if (!observed || actor != 0u || actions != 2u || observed->count >= 4u)
        return -1;
    observed->keys[observed->count] = key;
    observed->reaches[observed->count] = reach;
    ++observed->count;
    return 0;
}

int main(void)
{
    const int hand0[] = {0, 13};
    const int hand1[] = {1, 14};
    pe_holdem_combo_t combo0 = {MASK_EMPTY, 1.0};
    pe_holdem_combo_t combo1 = {MASK_EMPTY, 1.0};
    pe_holdem_range_t ranges[2];
    pe_preflop_deal_sampler_t sampler;
    pe_betting_rules_t rules;
    pe_preflop_betting_state_t root;
    /* The three optional callbacks below must be NULL, not stack garbage:
       preflop_betting.c calls them whenever the pointer is non-NULL. */
    pe_preflop_betting_ops_t ops = {0};
    pe_preflop_betting_game_t game;
    pe_solver_config_t cfg = pe_solver_config_default();
    pe_solver_deps_t deps = pe_solver_deps_default();
    pe_solver_t *solver;
    pe_solver_status_t status;
    double stacks[] = {10.0, 10.0};

    combo0.cards = mask_set(mask_set(MASK_EMPTY, hand0[0]), hand0[1]);
    combo1.cards = mask_set(mask_set(MASK_EMPTY, hand1[0]), hand1[1]);
    ranges[0] = (pe_holdem_range_t){&combo0, 1u};
    ranges[1] = (pe_holdem_range_t){&combo1, 1u};
    if (pe_preflop_deal_sampler_init_holdem(&sampler, MASK_EMPTY, ranges, 2u) != 0)
        return 1;
    pe_betting_rules_default(&rules, 2u);
    if (pe_betting_state_init(&root.betting, &rules, stacks, 2u, 0, 0.0, 0.0) !=
            PE_BETTING_OK)
        return 1;
    root.is_chance = 0;
    root.holes[0] = MASK_EMPTY;
    root.holes[1] = MASK_EMPTY;
    ops.action_count = action_count;
    ops.action_at = action_at;
    ops.infoset_key = infoset_key;
    ops.terminal_value = terminal_value;
    if (pe_preflop_betting_game_init(&game, &sampler, &rules, &root, &ops, NULL) != 0)
        return 1;

    cfg.algorithm.preset = PE_PRESET_EXTERNAL_MCCFR;
    cfg.max_iterations = 64u;
    cfg.problem.expected_infosets = 8u;
    cfg.problem.expected_actions = 2u;
    cfg.problem.expected_combos = 1u;
    cfg.seed = 0x5501u;
    deps.external_game = pe_preflop_betting_external(&game);
    solver = pe_solver_create(&cfg, &deps);
    status = solver ? pe_solver_run(solver) : PE_SOLVER_ERR_NULL_ARGUMENT;
    if (!solver || status != PE_SOLVER_OK)
    {
        fprintf(stderr, "test_pe_preflop_betting: betting adapter failed (%d)\n",
                (int)status);
        pe_solver_destroy(solver);
        pe_preflop_betting_game_destroy(&game);
        return 1;
    }
    pe_solver_destroy(solver);
    pe_preflop_betting_game_destroy(&game);

    /* An explicit enumerator is exposed through the exact external-game port,
       while the sampled chance path remains available to CFR. */
    ops.chance_outcome_count = exact_chance_count;
    ops.apply_chance = apply_exact_chance;
    ops.action_probability = frozen_action_probability;
    ops.is_terminal = terminal_after_action;
    ops.after_action = end_after_one_action;
    if (pe_preflop_betting_game_init(&game, &sampler, &rules, &root,
                                     &ops, NULL) != 0)
        return 1;
    {
        const pe_external_game_t *external =
            pe_preflop_betting_external(&game);
        const pe_preflop_betting_state_t *first;
        const pe_preflop_betting_state_t *second;
        pe_external_br_config_t reach_cfg = pe_external_br_config_default();
        pe_external_reach_result_t reach_result;
        observed_reaches_t observed = {0};
        if (!external || !external->chance_outcome_count ||
            !external->apply_chance || !external->action_probability ||
            external->chance_outcome_count(external->root, external->user) != 2u)
            return 1;
        first = external->apply_chance(external->root, 0, external->user);
        second = external->apply_chance(external->root, 1, external->user);
        if (!first || !second || first->is_chance || second->is_chance ||
            first->holes[0] == second->holes[0] ||
            external->action_probability(first,
                external->infoset_key(first, external->user), 0u,
                external->user) != 0.5)
            return 1;
        reach_cfg.max_br_nodes = 32u;
        if (pe_external_realization_reach_by_infoset_weighted_exact(
                external, &reach_cfg, weighted_deal_probability, NULL,
                observe_preflop_reach, &observed, &reach_result) != PE_BR_OK ||
            observed.count != 2u || observed.keys[0] >= observed.keys[1] ||
            observed.reaches[0] != 0.25 || observed.reaches[1] != 0.75)
        {
            fprintf(stderr, "test_pe_preflop_betting: weighted exact reach bridge failed\n");
            pe_preflop_betting_game_destroy(&game);
            return 1;
        }
    }
    pe_preflop_betting_game_destroy(&game);

    /* The same bounded adapter must also carry a three-way PLO5 deal. */
    {
        pe_omaha_combo_t plo_combos[3];
        pe_omaha_range_t plo_ranges[3];
        pe_preflop_deal_sampler_t plo_sampler;
        pe_betting_rules_t plo_rules;
        pe_preflop_betting_state_t plo_root;
        pe_preflop_betting_game_t plo_game;
        double plo_stacks[] = {10.0, 10.0, 10.0};
        for (int player = 0; player < 3; ++player)
        {
            mask_t hand = MASK_EMPTY;
            for (int card = 0; card < 5; ++card)
                hand = mask_set(hand, player * 6 + card);
            plo_combos[player] = (pe_omaha_combo_t){hand, 1.0};
            plo_ranges[player] = (pe_omaha_range_t){&plo_combos[player], 1u};
        }
        if (pe_preflop_deal_sampler_init_omaha(
                &plo_sampler, MASK_EMPTY, plo_ranges, 3u, 5u) != 0)
            return 1;
        pe_betting_rules_default(&plo_rules, 3u);
        if (pe_betting_state_init(&plo_root.betting, &plo_rules, plo_stacks,
                                  3u, 0, 0.0, 0.0) != PE_BETTING_OK)
            return 1;
        plo_root.is_chance = 0;
        plo_root.holes[0] = plo_root.holes[1] = plo_root.holes[2] = MASK_EMPTY;
        if (pe_preflop_betting_game_init(&plo_game, &plo_sampler, &plo_rules,
                                         &plo_root, &ops, NULL) != 0)
            return 1;
        cfg.max_iterations = 16u;
        cfg.problem.expected_infosets = 16u;
        deps.external_game = pe_preflop_betting_external(&plo_game);
        solver = pe_solver_create(&cfg, &deps);
        status = solver ? pe_solver_run(solver) : PE_SOLVER_ERR_NULL_ARGUMENT;
        if (!solver || status != PE_SOLVER_OK)
        {
            fprintf(stderr, "test_pe_preflop_betting: PLO5 multiway failed (%d)\n",
                    (int)status);
            pe_solver_destroy(solver);
            pe_preflop_betting_game_destroy(&plo_game);
            return 1;
        }
        pe_solver_destroy(solver);
        pe_preflop_betting_game_destroy(&plo_game);
    }
    puts("test_pe_preflop_betting: private deals enter betting tree");
    return 0;
}
