#include <poker_eval/solver/pe_strategy_conditional_mass.h>

#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

static const char *const RANKS = "23456789TJQKA";
static const char *const SUITS = "cdhs";

static int rank_index(char c)
{
    for (int i = 0; i < 13; ++i)
        if (RANKS[i] == c)
            return i;
    return -1;
}

static int suit_index(char c)
{
    for (int i = 0; i < 4; ++i)
        if (SUITS[i] == c)
            return i;
    return -1;
}

static mask_t parse_cards(const char *text)
{
    mask_t mask = 0u;
    while (text[0] != '\0')
    {
        int rank = rank_index(text[0]);
        int suit = suit_index(text[1]);
        assert(rank >= 0 && suit >= 0 && text[1] != '\0');
        mask |= UINT64_C(1) << (rank + 13 * suit);
        text += 2;
    }
    return mask;
}

static void set_hash(char out[PE_STRATEGY_CONTEXT_HASH_BYTES], unsigned value)
{
    (void)snprintf(out, PE_STRATEGY_CONTEXT_HASH_BYTES,
                   "sha256:%064x", value);
}

static void make_context(pe_strategy_context_v1_t *context, mask_t board)
{
    memset(context, 0, sizeof(*context));
    context->version = PE_STRATEGY_CONTEXT_VERSION_1;
    context->game_id = 1u;
    context->variant_id = 2u;
    context->deck_card_count = 52u;
    context->street_id = PE_STRATEGY_CONDITIONAL_MASS_RIVER_STREET_ID;
    context->acting_seat = 0u;
    context->seat_count = 2u;
    context->board_card_count = PE_STRATEGY_CONDITIONAL_MASS_BOARD_CARDS;
    context->board_mask = board;
    context->legal_action_count = 2u;
    set_hash(context->decision_context_hash, 13u);
    set_hash(context->canonical_game_hash, 14u);
    set_hash(context->game_tree_hash, 1u);
    set_hash(context->frozen_policy_hash, 2u);
    set_hash(context->ordered_history_hash, 3u);
    set_hash(context->seat_state_hash, 4u);
    set_hash(context->pot_commitments_stacks_hash, 5u);
    set_hash(context->rules_hash, 6u);
    set_hash(context->payoff_hash, 7u);
    set_hash(context->rake_hash, 8u);
    set_hash(context->antes_hash, 9u);
    set_hash(context->legal_actions_hash, 10u);
    set_hash(context->range_provenance_hash, 11u);
    set_hash(context->chance_provenance_hash, 12u);
}

static void assert_close(double actual, double expected)
{
    assert(fabs(actual - expected) < 1e-12);
}

static int find_action(const pe_strategy_action_vocabulary_t *actions,
                       const char *descriptor)
{
    for (uint32_t i = 0u; i < actions->count; ++i)
        if (strcmp(actions->descriptors[i], descriptor) == 0)
            return (int)i;
    assert(0);
    return -1;
}

static pe_strategy_conditional_mass_request_t base_request(
    pe_strategy_context_v1_t *context, const char *board_text)
{
    pe_strategy_conditional_mass_request_t request;
    memset(&request, 0, sizeof(request));
    request.version = PE_STRATEGY_CONDITIONAL_MASS_VERSION_1;
    request.board = parse_cards(board_text);
    make_context(context, request.board);
    request.hand_card_count = 4u;
    request.context = context;
    request.ev_units = "bb";
    request.weight_measure = "range_prior_reach";
    static char payoff_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    set_hash(payoff_hash, 99u);
    request.payoff_provenance_hash = payoff_hash;
    return request;
}

static void test_plo4_mixed_blocker_ablation(void)
{
    static const char *const response_actions[] = {
        "raise_to:6bb", "fold", "call"
    };
    static const char *const continuation_actions[] = {
        "bet:0.5pot", "check", "call"
    };
    const char *opponent_cards[] = {
        "AcKcQcJc", "AsTcTdTh", "8s8c8h8d",
        "QdJdTd9d", "KsKhKdKc", "6s6c6h6d"
    };
    const double weights[] = {1.0, 2.0, 1.0, 0.5, 0.25, 0.0};
    const uint8_t policy_present[] = {1u, 1u, 1u, 1u, 1u, 0u};
    /* Action-major source order: raise_to, fold, call. */
    const double policy[] = {
        0.2, 0.5, 0.0, 0.5, 0.0, 0.0,
        0.3, 0.5, 1.0, 0.0, 0.25, 0.0,
        0.5, 0.0, 0.0, 0.5, 0.75, 0.0
    };
    /* Action-major source order: bet, check, call. */
    const double ev[] = {
        2.0, 10.0, 1.0, 0.0, 4.0, 0.0,
        1.0, 10.0, 1.0, 2.0, 0.0, 0.0,
        -1.0, 10.0, 0.0, -2.0, 4.0, 0.0
    };
    const double hero_policy[] = {0.25, 0.25, 0.5};
    pe_strategy_context_v1_t context;
    pe_strategy_conditional_mass_request_t request =
        base_request(&context, "2c3d4h5s9c");
    pe_strategy_conditional_mass_result_t result;
    mask_t masks[6];
    int call_index, fold_index, raise_index;
    int bet_index, continuation_call_index, check_index;

    for (int i = 0; i < 6; ++i)
        masks[i] = parse_cards(opponent_cards[i]);
    request.dead = parse_cards("7d");
    request.hero_mask = parse_cards("AsKsQsJs");
    request.response_action_descriptors = response_actions;
    request.response_action_count = 3u;
    request.continuation_action_descriptors = continuation_actions;
    request.continuation_action_count = 3u;
    request.opponent_masks = masks;
    request.opponent_reach_weights = weights;
    request.opponent_combo_count = 6u;
    request.policy_present = policy_present;
    request.opponent_policy_probabilities = policy;
    request.continuation_action_ev = ev;
    request.hero_policy_probabilities = hero_policy;

    assert(pe_strategy_conditional_mass_evaluate_v1(&request, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_OK);
    assert(result.status == PE_STRATEGY_CONDITIONAL_MASS_OK);
    assert(result.classification ==
           PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_OK);
    assert(result.unknown_reasons == 0u);
    assert(result.ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION);
    assert(result.response_data_available == 1u);
    assert(result.continuation_ev_estimated == 0u);
    assert(result.response_actions.count == 3u);
    assert(strcmp(result.response_actions.descriptors[0], "call") == 0);
    assert(strcmp(result.response_actions.descriptors[1], "fold") == 0);
    assert(strcmp(result.response_actions.descriptors[2],
                  "raise_to:6bb") == 0);
    assert(strcmp(result.continuation_actions.descriptors[0],
                  "bet:0.5pot") == 0);
    assert(strcmp(result.continuation_actions.descriptors[1], "call") == 0);
    assert(strcmp(result.continuation_actions.descriptors[2], "check") == 0);
    assert(result.opponent_combo_count == 6u);
    assert(result.reference_combo_count == 5u);
    assert(result.compatible_combo_count == 3u);
    assert(result.blocked_reference_combo_count == 2u);
    assert(result.structural_blocker_flags ==
           PE_STRATEGY_CONDITIONAL_MASS_STRUCTURAL_INTERSECTS_RANGE);
    assert(result.hero_card_count == 4u);
    assert(result.hero_cards[0] == 48u && result.hero_cards[1] == 49u &&
           result.hero_cards[2] == 50u && result.hero_cards[3] == 51u);
    assert(result.hero_card_blocked_combos[0] == 0u);
    assert(result.hero_card_blocked_combos[1] == 0u);
    assert(result.hero_card_blocked_combos[2] == 1u);
    assert(result.hero_card_blocked_combos[3] == 1u);
    assert_close(result.preconditioning_mass, 4.75);
    assert_close(result.reference_mass, 4.75);
    assert_close(result.compatible_mass, 2.5);
    assert(strcmp(result.ev_units, "bb") == 0);
    assert(strcmp(result.weight_measure, "range_prior_reach") == 0);

    call_index = find_action(&result.response_actions, "call");
    fold_index = find_action(&result.response_actions, "fold");
    raise_index = find_action(&result.response_actions, "raise_to:6bb");
    assert(result.response_action_kinds[call_index] ==
           PE_STRATEGY_CONDITIONAL_ACTION_CALL);
    assert(result.response_action_kinds[fold_index] ==
           PE_STRATEGY_CONDITIONAL_ACTION_FOLD);
    assert(result.response_action_kinds[raise_index] ==
           PE_STRATEGY_CONDITIONAL_ACTION_RAISE);
    assert_close(result.response_mass[call_index], 0.75);
    assert_close(result.response_mass[fold_index], 1.3);
    assert_close(result.response_mass[raise_index], 0.45);
    assert_close(result.response_probability[call_index], 0.3);
    assert_close(result.response_probability[fold_index], 0.52);
    assert_close(result.response_probability[raise_index], 0.18);
    assert_close(result.reference_response_mass[call_index], 15.0 / 16.0);
    assert_close(result.reference_response_mass[fold_index], 189.0 / 80.0);
    assert_close(result.reference_response_mass[raise_index], 29.0 / 20.0);
    assert_close(result.reference_response_probability[call_index],
                 15.0 / 76.0);
    assert_close(result.reference_response_probability[fold_index],
                 189.0 / 380.0);
    assert_close(result.reference_response_probability[raise_index],
                 29.0 / 95.0);
    assert_close(result.blocker_removed_response_mass[call_index],
                 3.0 / 16.0);
    assert_close(result.blocker_removed_response_mass[fold_index],
                 17.0 / 16.0);
    assert_close(result.blocker_removed_response_mass[raise_index], 1.0);
    assert_close(result.fold_mass, 1.3);
    assert_close(result.call_mass, 0.75);
    assert_close(result.raise_mass, 0.45);
    assert_close(result.check_mass, 0.0);
    assert_close(result.reference_fold_mass, 189.0 / 80.0);
    assert_close(result.reference_call_mass, 15.0 / 16.0);
    assert_close(result.reference_raise_mass, 29.0 / 20.0);
    assert_close(result.blocker_removed_fold_mass, 17.0 / 16.0);
    assert_close(result.blocker_removed_call_mass, 3.0 / 16.0);
    assert_close(result.blocker_removed_raise_mass, 1.0);

    bet_index = find_action(&result.continuation_actions, "bet:0.5pot");
    continuation_call_index = find_action(&result.continuation_actions,
                                          "call");
    check_index = find_action(&result.continuation_actions, "check");
    assert(result.continuation_action_kinds[bet_index] ==
           PE_STRATEGY_CONDITIONAL_ACTION_BET);
    assert(result.continuation_action_kinds[continuation_call_index] ==
           PE_STRATEGY_CONDITIONAL_ACTION_CALL);
    assert(result.continuation_action_kinds[check_index] ==
           PE_STRATEGY_CONDITIONAL_ACTION_CHECK);
    assert(result.conditional_action_ev_available[bet_index] == 1u);
    assert(result.conditional_action_ev_available[
               continuation_call_index] == 1u);
    assert(result.conditional_action_ev_available[check_index] == 1u);
    assert(result.conditional_action_se_available[bet_index] == 1u);
    assert_close(result.conditional_action_se[bet_index], 0.0);
    assert_close(result.conditional_action_ev[bet_index], 6.0 / 5.0);
    assert_close(result.conditional_action_ev[continuation_call_index],
                 -4.0 / 5.0);
    assert_close(result.conditional_action_ev[check_index], 6.0 / 5.0);
    assert_close(result.unnormalized_counterfactual_value[bet_index], 3.0);
    assert_close(result.unnormalized_counterfactual_value[
                     continuation_call_index], -2.0);
    assert_close(result.unnormalized_counterfactual_value[check_index], 3.0);
    assert_close(result.reference_conditional_action_ev[bet_index],
                 96.0 / 19.0);
    assert_close(result.reference_conditional_action_ev[
                     continuation_call_index], 4.0);
    assert_close(result.reference_conditional_action_ev[check_index],
                 92.0 / 19.0);
    assert_close(result.blocker_removed_action_ev[bet_index],
                 366.0 / 95.0);
    assert_close(result.blocker_removed_action_ev[
                     continuation_call_index], 24.0 / 5.0);
    assert_close(result.blocker_removed_action_ev[check_index],
                 346.0 / 95.0);
    assert(result.local_regret_available == 1u);
    assert_close(result.hero_policy_probability[bet_index], 0.25);
    assert_close(result.hero_policy_probability[
                     continuation_call_index], 0.5);
    assert_close(result.hero_policy_probability[check_index], 0.25);
    assert_close(result.policy_ev, 0.2);
    assert_close(result.best_action_ev, 1.2);
    assert(result.best_continuation_action == (uint32_t)bet_index);
    assert_close(result.local_regret, 1.0);
    assert(strcmp(pe_strategy_conditional_mass_status_reason(
                      PE_STRATEGY_CONDITIONAL_MASS_OK), "ok") == 0);
    assert(strcmp(pe_strategy_conditional_mass_classification_name(
                      result.classification), "ok") == 0);
    assert(strcmp(pe_strategy_conditional_action_kind_name(
                      PE_STRATEGY_CONDITIONAL_ACTION_RAISE), "raise") == 0);
    assert(strcmp(pe_strategy_conditional_mass_unknown_reason_name(
                      PE_STRATEGY_CONDITIONAL_MASS_UNKNOWN_POLICY_ROW),
                  "policy_row_missing") == 0);
}

static void test_zero_compatible_mass(void)
{
    static const char *const response_actions[] = {"fold", "call"};
    static const char *const continuation_actions[] = {
        "check", "bet:0.5pot"
    };
    const char *opponent_cards[] = {"AsKcQcJc", "KsKhKdKc"};
    const double weights[] = {1.0, 2.0};
    const double policy[] = {0.5, 1.0, 0.5, 0.0};
    const double ev[] = {0.0, 1.0, 0.0, 2.0};
    const double hero_policy[] = {0.5, 0.5};
    pe_strategy_context_v1_t context;
    pe_strategy_conditional_mass_request_t request =
        base_request(&context, "2c3d4h5s9c");
    pe_strategy_conditional_mass_result_t result;
    mask_t masks[2];
    int bet_index, check_index;

    masks[0] = parse_cards(opponent_cards[0]);
    masks[1] = parse_cards(opponent_cards[1]);
    request.dead = parse_cards("7d");
    request.hero_mask = parse_cards("AsKsQsJs");
    request.response_action_descriptors = response_actions;
    request.response_action_count = 2u;
    request.continuation_action_descriptors = continuation_actions;
    request.continuation_action_count = 2u;
    request.opponent_masks = masks;
    request.opponent_reach_weights = weights;
    request.opponent_combo_count = 2u;
    request.opponent_policy_probabilities = policy;
    request.continuation_action_ev = ev;
    request.hero_policy_probabilities = hero_policy;

    assert(pe_strategy_conditional_mass_evaluate_v1(&request, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_OK);
    assert(result.classification ==
           PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_ZERO_COMPATIBLE_MASS);
    assert(result.unknown_reasons == 0u);
    assert(result.reference_mass == 3.0);
    assert(result.compatible_mass == 0.0);
    assert(result.reference_combo_count == 2u);
    assert(result.compatible_combo_count == 0u);
    assert(result.blocked_reference_combo_count == 2u);
    assert(result.structural_blocker_flags ==
           (PE_STRATEGY_CONDITIONAL_MASS_STRUCTURAL_INTERSECTS_RANGE |
            PE_STRATEGY_CONDITIONAL_MASS_STRUCTURAL_REMOVES_ALL_POSITIVE_REACH));
    assert(result.response_data_available == 1u);
    assert_close(result.reference_response_mass[
                     find_action(&result.response_actions, "call")], 0.5);
    assert_close(result.reference_response_mass[
                     find_action(&result.response_actions, "fold")], 2.5);
    assert_close(result.reference_response_probability[
                     find_action(&result.response_actions, "call")], 1.0 / 6.0);
    assert_close(result.reference_response_probability[
                     find_action(&result.response_actions, "fold")], 5.0 / 6.0);
    for (uint32_t action = 0u; action < result.response_actions.count;
         ++action)
    {
        assert_close(result.response_mass[action], 0.0);
        assert_close(result.response_probability[action], 0.0);
        assert_close(result.blocker_removed_response_mass[action], 0.0);
        assert_close(result.blocker_removed_response_probability[action],
                     0.0);
    }
    bet_index = find_action(&result.continuation_actions, "bet:0.5pot");
    check_index = find_action(&result.continuation_actions, "check");
    assert(result.conditional_action_ev_available[bet_index] == 0u);
    assert(result.conditional_action_ev_available[check_index] == 0u);
    assert_close(result.conditional_action_ev[bet_index], 0.0);
    assert_close(result.conditional_action_ev[check_index], 0.0);
    assert(result.reference_action_ev_available[bet_index] == 1u);
    assert(result.reference_action_ev_available[check_index] == 1u);
    assert_close(result.reference_conditional_action_ev[bet_index], 4.0 / 3.0);
    assert_close(result.reference_conditional_action_ev[check_index], 2.0 / 3.0);
    assert(result.blocker_removed_action_ev_available[bet_index] == 0u);
    assert(result.blocker_removed_action_ev_available[check_index] == 0u);
    assert(result.local_regret_available == 0u);
    assert_close(result.local_regret, 0.0);
}

static void test_missing_policy_row(void)
{
    static const char *const response_actions[] = {"fold", "call"};
    static const char *const continuation_actions[] = {
        "check", "bet:0.5pot"
    };
    const char *opponent_cards[] = {"AcKcQcJc", "8s8c8h8d", "QdJdTd9d"};
    const double weights[] = {1.0, 1.0, 1.0};
    const uint8_t policy_present[] = {0u, 1u, 1u};
    const double policy[] = {0.0, 0.5, 0.0, 0.0, 0.5, 1.0};
    const double ev[] = {1.0, 2.0, 3.0, 0.0, 1.0, 2.0};
    pe_strategy_context_v1_t context;
    pe_strategy_conditional_mass_request_t request =
        base_request(&context, "2c3d4h5s9c");
    pe_strategy_conditional_mass_result_t result;
    mask_t masks[3];
    int bet_index, check_index;

    for (int i = 0; i < 3; ++i)
        masks[i] = parse_cards(opponent_cards[i]);
    request.dead = parse_cards("7d");
    request.hero_mask = parse_cards("AsKsQsJs");
    request.response_action_descriptors = response_actions;
    request.response_action_count = 2u;
    request.continuation_action_descriptors = continuation_actions;
    request.continuation_action_count = 2u;
    request.opponent_masks = masks;
    request.opponent_reach_weights = weights;
    request.opponent_combo_count = 3u;
    request.policy_present = policy_present;
    request.opponent_policy_probabilities = policy;
    request.continuation_action_ev = ev;

    assert(pe_strategy_conditional_mass_evaluate_v1(&request, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_OK);
    assert(result.classification ==
           PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_UNKNOWN);
    assert(result.unknown_reasons ==
           PE_STRATEGY_CONDITIONAL_MASS_UNKNOWN_POLICY_ROW);
    assert(result.response_data_available == 0u);
    assert(result.compatible_mass == 3.0);
    assert(result.structural_blocker_flags == 0u);
    for (uint32_t action = 0u; action < result.response_actions.count;
         ++action)
    {
        assert_close(result.response_mass[action], 0.0);
        assert_close(result.reference_response_mass[action], 0.0);
    }
    bet_index = find_action(&result.continuation_actions, "bet:0.5pot");
    check_index = find_action(&result.continuation_actions, "check");
    assert(result.conditional_action_ev_available[bet_index] == 1u);
    assert(result.conditional_action_ev_available[check_index] == 1u);
    assert_close(result.conditional_action_ev[check_index], 2.0);
    assert_close(result.conditional_action_ev[bet_index], 1.0);
    assert_close(result.unnormalized_counterfactual_value[check_index], 6.0);
    assert_close(result.unnormalized_counterfactual_value[bet_index], 3.0);
    assert(result.local_regret_available == 0u);
}

static void test_missing_continuation_ev_row(void)
{
    static const char *const response_actions[] = {"fold", "call"};
    static const char *const continuation_actions[] = {
        "check", "bet:0.5pot"
    };
    const char *opponent_cards[] = {
        "AcKcQcJc", "KsKhKdKc", "8s8c8h8d", "QdJdTd9d"
    };
    const double weights[] = {1.0, 1.0, 1.0, 0.5};
    const double policy[] = {0.5, 0.25, 0.0, 1.0, 0.5, 0.75, 1.0, 0.0};
    const double ev[] = {1.0, 0.0, 3.0, 1.0, 2.0, 2.0, 0.0, 0.0};
    const uint8_t ev_present[] = {1u, 1u, 1u, 1u, 1u, 1u, 0u, 1u};
    const double hero_policy[] = {0.5, 0.5};
    pe_strategy_context_v1_t context;
    pe_strategy_conditional_mass_request_t request =
        base_request(&context, "2c3d4h5s9c");
    pe_strategy_conditional_mass_result_t result;
    mask_t masks[4];
    int bet_index, check_index;

    for (int i = 0; i < 4; ++i)
        masks[i] = parse_cards(opponent_cards[i]);
    request.dead = parse_cards("7d");
    request.hero_mask = parse_cards("AsKsQsJs");
    request.response_action_descriptors = response_actions;
    request.response_action_count = 2u;
    request.continuation_action_descriptors = continuation_actions;
    request.continuation_action_count = 2u;
    request.opponent_masks = masks;
    request.opponent_reach_weights = weights;
    request.opponent_combo_count = 4u;
    request.opponent_policy_probabilities = policy;
    request.continuation_action_ev = ev;
    request.continuation_ev_present = ev_present;
    request.hero_policy_probabilities = hero_policy;

    assert(pe_strategy_conditional_mass_evaluate_v1(&request, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_OK);
    assert(result.classification ==
           PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_UNKNOWN);
    assert(result.unknown_reasons ==
           PE_STRATEGY_CONDITIONAL_MASS_UNKNOWN_CONTINUATION_EV_ROW);
    assert(result.response_data_available == 1u);
    assert_close(result.compatible_mass, 2.5);
    assert_close(result.reference_mass, 3.5);
    bet_index = find_action(&result.continuation_actions, "bet:0.5pot");
    check_index = find_action(&result.continuation_actions, "check");
    assert(result.conditional_action_ev_available[check_index] == 1u);
    assert(result.conditional_action_ev_available[bet_index] == 0u);
    assert_close(result.conditional_action_ev[check_index], 1.8);
    assert_close(result.conditional_action_ev[bet_index], 0.0);
    assert_close(result.unnormalized_counterfactual_value[check_index], 4.5);
    assert(result.reference_action_ev_available[check_index] == 1u);
    assert(result.reference_action_ev_available[bet_index] == 0u);
    assert(result.blocker_removed_action_ev_available[check_index] == 1u);
    assert(result.blocker_removed_action_ev_available[bet_index] == 0u);
    assert_close(result.blocker_removed_action_ev[check_index],
                 -18.0 / 35.0);
    assert(result.local_regret_available == 0u);
    assert_close(result.hero_policy_probability[bet_index], 0.5);
    assert_close(result.hero_policy_probability[check_index], 0.5);
}

static void test_estimated_and_missing_uncertainty(void)
{
    static const char *const response_actions[] = {"fold", "call"};
    static const char *const continuation_actions[] = {
        "check", "bet:0.5pot"
    };
    const char *opponent_cards[] = {"AcKcQcJc", "8s8c8h8d", "QdJdTd9d"};
    const double weights[] = {1.0, 1.0, 0.5};
    const double policy[] = {0.5, 1.0, 0.0, 0.5, 0.0, 1.0};
    const double ev[] = {1.0, 3.0, 2.0, 2.0, 1.0, -1.0};
    const double se[] = {0.0, 0.0, 0.0, 0.5, 0.0, 0.0};
    uint8_t se_present[] = {1u, 1u, 1u, 1u, 1u, 1u};
    const double hero_policy[] = {0.5, 0.5};
    pe_strategy_context_v1_t context;
    pe_strategy_conditional_mass_request_t request =
        base_request(&context, "2c3d4h5s9c");
    pe_strategy_conditional_mass_result_t result;
    mask_t masks[3];
    int bet_index, check_index;

    for (int i = 0; i < 3; ++i)
        masks[i] = parse_cards(opponent_cards[i]);
    request.dead = parse_cards("7d");
    request.hero_mask = parse_cards("AsKsQsJs");
    request.response_action_descriptors = response_actions;
    request.response_action_count = 2u;
    request.continuation_action_descriptors = continuation_actions;
    request.continuation_action_count = 2u;
    request.opponent_masks = masks;
    request.opponent_reach_weights = weights;
    request.opponent_combo_count = 3u;
    request.opponent_policy_probabilities = policy;
    request.continuation_action_ev = ev;
    request.continuation_ev_estimated = 1u;
    request.continuation_se_present = se_present;
    request.continuation_action_se = se;
    request.hero_policy_probabilities = hero_policy;

    assert(pe_strategy_conditional_mass_evaluate_v1(&request, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_OK);
    assert(result.classification ==
           PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_OK);
    assert(result.continuation_ev_estimated == 1u);
    bet_index = find_action(&result.continuation_actions, "bet:0.5pot");
    check_index = find_action(&result.continuation_actions, "check");
    assert(result.conditional_action_ev_available[bet_index] == 1u);
    assert(result.conditional_action_ev_available[check_index] == 1u);
    assert(result.conditional_action_se_available[bet_index] == 1u);
    assert(result.conditional_action_se_available[check_index] == 1u);
    assert_close(result.conditional_action_ev[bet_index], 1.0);
    assert_close(result.conditional_action_ev[check_index], 2.0);
    assert_close(result.conditional_action_se[bet_index], 0.2);
    assert_close(result.conditional_action_se[check_index], 0.0);
    assert_close(result.reference_action_se[bet_index], 0.2);
    assert(result.local_regret_available == 1u);
    assert_close(result.policy_ev, 1.5);
    assert_close(result.best_action_ev, 2.0);
    assert(result.best_continuation_action == (uint32_t)check_index);
    assert_close(result.local_regret, 0.5);

    se_present[3] = 0u;
    assert(pe_strategy_conditional_mass_evaluate_v1(&request, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_OK);
    assert(result.classification ==
           PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_UNKNOWN);
    assert(result.unknown_reasons ==
           PE_STRATEGY_CONDITIONAL_MASS_UNKNOWN_UNCERTAINTY_ROW);
    assert(result.conditional_action_ev_available[bet_index] == 1u);
    assert_close(result.conditional_action_ev[bet_index], 1.0);
    assert(result.conditional_action_se_available[bet_index] == 0u);
    assert_close(result.conditional_action_se[bet_index], 0.0);
    assert(result.conditional_action_se_available[check_index] == 1u);
    assert(result.local_regret_available == 1u);
    assert_close(result.local_regret, 0.5);
}

static void test_plo6_bounded_memory(void)
{
    static const char *const response_actions[] = {"fold", "call"};
    static const char *const continuation_actions[] = {
        "check", "bet:0.5pot"
    };
    const char *opponent_cards[] = {
        "AcKcQcJcTc8c", "AsKcQcJc8c7c", "KhQhJhTh9h5h", "6s6c6h6d5c4c"
    };
    const double weights[] = {1.0, 1.0, 1.0, 0.0};
    const uint8_t policy_present[] = {1u, 1u, 1u, 0u};
    const double policy[] = {0.5, 1.0, 0.0, 0.0, 0.5, 0.0, 1.0, 0.0};
    const double ev[] = {0.0, 0.0, 2.0, 0.0, 1.0, 2.0, 0.0, 0.0};
    const double hero_policy[] = {0.5, 0.5};
    pe_strategy_context_v1_t context;
    pe_strategy_conditional_mass_request_t request =
        base_request(&context, "2c3d4h5s9c");
    pe_strategy_conditional_mass_result_t result;
    mask_t masks[4];
    int bet_index, check_index;

    for (int i = 0; i < 4; ++i)
        masks[i] = parse_cards(opponent_cards[i]);
    request.hand_card_count = 6u;
    request.dead = parse_cards("7d");
    request.hero_mask = parse_cards("AsKsQsJsTs9s");
    request.response_action_descriptors = response_actions;
    request.response_action_count = 2u;
    request.continuation_action_descriptors = continuation_actions;
    request.continuation_action_count = 2u;
    request.opponent_masks = masks;
    request.opponent_reach_weights = weights;
    request.opponent_combo_count = 4u;
    request.policy_present = policy_present;
    request.opponent_policy_probabilities = policy;
    request.continuation_action_ev = ev;
    request.hero_policy_probabilities = hero_policy;

    assert(pe_strategy_conditional_mass_evaluate_v1(&request, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_OK);
    assert(result.classification ==
           PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_OK);
    assert(result.hero_card_count == 6u);
    assert(result.hero_cards[0] == 46u && result.hero_cards[5] == 51u);
    assert(result.hero_card_blocked_combos[5] == 1u);
    assert(result.reference_mass == 3.0);
    assert(result.compatible_mass == 2.0);
    assert(result.blocked_reference_combo_count == 1u);
    assert_close(result.response_mass[
                     find_action(&result.response_actions, "call")], 1.5);
    assert_close(result.response_mass[
                     find_action(&result.response_actions, "fold")], 0.5);
    assert_close(result.response_probability[
                     find_action(&result.response_actions, "call")], 0.75);
    assert_close(result.response_probability[
                     find_action(&result.response_actions, "fold")], 0.25);
    bet_index = find_action(&result.continuation_actions, "bet:0.5pot");
    check_index = find_action(&result.continuation_actions, "check");
    assert_close(result.conditional_action_ev[check_index], 1.0);
    assert_close(result.conditional_action_ev[bet_index], 0.5);
    assert_close(result.reference_conditional_action_ev[check_index],
                 2.0 / 3.0);
    assert_close(result.reference_conditional_action_ev[bet_index], 1.0);
    assert_close(result.blocker_removed_action_ev[check_index], -1.0 / 3.0);
    assert_close(result.blocker_removed_action_ev[bet_index], 0.5);
    assert_close(result.policy_ev, 0.75);
    assert_close(result.local_regret, 0.25);
    assert(result.best_continuation_action == (uint32_t)check_index);
}

static void test_invalid_and_unsupported_inputs(void)
{
    static const char *const response_actions[] = {"fold", "call"};
    static const char *const continuation_actions[] = {"check"};
    const double weights[] = {1.0};
    const double policy[] = {0.5, 0.5};
    const double ev[] = {0.0};
    pe_strategy_context_v1_t context;
    pe_strategy_conditional_mass_request_t request =
        base_request(&context, "2c3d4h5s9c");
    pe_strategy_conditional_mass_result_t result;
    mask_t masks[1];
    mask_t duplicate_masks[2];
    pe_strategy_conditional_mass_request_t invalid;

    masks[0] = parse_cards("AcKcQcJc");
    request.dead = parse_cards("7d");
    request.hero_mask = parse_cards("AsKsQsJs");
    request.response_action_descriptors = response_actions;
    request.response_action_count = 2u;
    request.continuation_action_descriptors = continuation_actions;
    request.continuation_action_count = 1u;
    request.opponent_masks = masks;
    request.opponent_reach_weights = weights;
    request.opponent_combo_count = 1u;
    request.opponent_policy_probabilities = policy;
    request.continuation_action_ev = ev;

    assert(pe_strategy_conditional_mass_evaluate_v1(&request, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_OK);
    assert(result.classification ==
           PE_STRATEGY_CONDITIONAL_MASS_CLASSIFICATION_OK);

    invalid = request;
    assert(pe_strategy_conditional_mass_evaluate_v1(NULL, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ARGUMENT);
    assert(pe_strategy_conditional_mass_evaluate_v1(&request, NULL) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ARGUMENT);
    invalid.version = 2u;
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ARGUMENT);

    invalid = request;
    invalid.context = NULL;
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_CONTEXT);
    invalid = request;
    make_context(&context, request.board);
    context.street_id = 1u;
    invalid.context = &context;
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_UNSUPPORTED);
    make_context(&context, request.board);
    context.seat_count = 3u;
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_UNSUPPORTED);
    make_context(&context, request.board);
    invalid.context = &context;
    invalid.hand_card_count = 7u;
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_UNSUPPORTED);

    invalid = request;
    invalid.board = parse_cards("2c3d4h5s");
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_UNSUPPORTED);
    invalid = request;
    invalid.dead = parse_cards("2c");
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_CARDS);
    invalid = request;
    invalid.hero_mask = parse_cards("AsKsQs2c");
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_CARDS);
    invalid = request;
    duplicate_masks[0] = masks[0];
    duplicate_masks[1] = masks[0];
    invalid.opponent_masks = duplicate_masks;
    invalid.opponent_reach_weights = (const double[]){1.0, 1.0};
    invalid.opponent_combo_count = 2u;
    invalid.opponent_policy_probabilities =
        (const double[]){0.5, 0.5, 0.5, 0.5};
    invalid.continuation_action_ev = (const double[]){0.0, 0.0};
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_CARDS);
    invalid = request;
    invalid.opponent_reach_weights = (const double[]){-1.0};
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_WEIGHT);
    invalid = request;
    invalid.opponent_reach_weights = (const double[]){0.0};
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_WEIGHT);
    invalid = request;
    invalid.payoff_provenance_hash = "not-a-hash";
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ARGUMENT);
    invalid = request;
    invalid.ev_units = "";
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ARGUMENT);
    invalid = request;
    invalid.continuation_action_ev = NULL;
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ARGUMENT);
    invalid = request;
    invalid.response_action_descriptors = NULL;
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_ACTIONS);
    invalid = request;
    invalid.opponent_policy_probabilities =
        (const double[]){0.5, 0.4};
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_POLICY);
    invalid = request;
    invalid.opponent_combo_count =
        PE_STRATEGY_CONDITIONAL_MASS_MAX_COMBOS + 1u;
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_BUDGET);
    invalid = request;
    invalid.continuation_action_ev = (const double[]){NAN};
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_EV);
    invalid = request;
    invalid.continuation_ev_estimated = 1u;
    invalid.continuation_action_se = (const double[]){-0.1};
    assert(pe_strategy_conditional_mass_evaluate_v1(&invalid, &result) ==
           PE_STRATEGY_CONDITIONAL_MASS_ERR_INVALID_EV);
}

int main(void)
{
    test_plo4_mixed_blocker_ablation();
    test_zero_compatible_mass();
    test_missing_policy_row();
    test_missing_continuation_ev_row();
    test_estimated_and_missing_uncertainty();
    test_plo6_bounded_memory();
    test_invalid_and_unsupported_inputs();
    puts("test_strategy_conditional_mass: OK");
    return 0;
}
