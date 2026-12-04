#include <poker_eval/solver/pe_strategy_transferability.h>

#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

static void set_hash(char out[PE_STRATEGY_CONTEXT_HASH_BYTES], unsigned seed)
{
    static const char digits[] = "0123456789abcdef";
    memcpy(out, "sha256:", 7u);
    for (size_t i = 0u; i < 64u; ++i)
        out[7u + i] = digits[(seed + (unsigned)i) & 15u];
    out[71] = '\0';
}

static void make_context(pe_strategy_context_v1_t *context,
                         uint32_t legal_actions, unsigned seed)
{
    char *fields[14];
    memset(context, 0, sizeof(*context));
    context->version = PE_STRATEGY_CONTEXT_VERSION_1;
    context->game_id = 1u;
    context->variant_id = 2u; /* Hold'em */
    context->deck_card_count = 52u;
    context->street_id = 0u;
    context->acting_seat = 5u; /* Same BTN actor in every fixture. */
    context->seat_count = 6u;
    context->legal_action_count = legal_actions;
    fields[0] = context->decision_context_hash;
    fields[1] = context->canonical_game_hash;
    fields[2] = context->game_tree_hash;
    fields[3] = context->frozen_policy_hash;
    fields[4] = context->ordered_history_hash;
    fields[5] = context->seat_state_hash;
    fields[6] = context->pot_commitments_stacks_hash;
    fields[7] = context->rules_hash;
    fields[8] = context->payoff_hash;
    fields[9] = context->rake_hash;
    fields[10] = context->antes_hash;
    fields[11] = context->legal_actions_hash;
    fields[12] = context->range_provenance_hash;
    fields[13] = context->chance_provenance_hash;
    for (unsigned i = 0u; i < 14u; ++i) set_hash(fields[i], seed + i);
}

static void test_rfi_transfer_to_one_and_two_limpers(void)
{
    pe_strategy_context_v1_t source_context, target_context;
    const char *source_actions[] = {"fold", "raise_to:2bb"};
    const char *target_actions[] = {"fold", "call", "raise_to:2bb"};
    const double source_policy[] = {0.8, 0.2};
    const double target_policy[] = {0.2, 0.5, 0.3};
    const int16_t mapping[] = {0, 2};
    const double ev[] = {0.0, 0.2, 0.5};
    const double ev_standard_error[] = {0.01, 0.02, 0.03};
    char mapping_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    set_hash(mapping_hash, 13u);
    make_context(&source_context, 2u, 1u);

    for (uint32_t limpers = 1u; limpers <= 2u; ++limpers)
    {
        pe_strategy_transfer_input_v1_t input;
        pe_strategy_transfer_result_v1_t result;
        make_context(&target_context, 3u, 30u + limpers);
        target_context.acting_seat = source_context.acting_seat;
        memset(&input, 0, sizeof(input));
        input.version = PE_STRATEGY_TRANSFER_VERSION_1;
        input.source_limper_count = 0u;
        input.target_limper_count = limpers;
        input.source_context = &source_context;
        input.target_context = &target_context;
        input.source_action_descriptors = source_actions;
        input.source_action_count = 2u;
        input.target_action_descriptors = target_actions;
        input.target_action_count = 3u;
        input.source_policy = source_policy;
        input.target_native_policy = target_policy;
        input.source_to_target_action = mapping;
        input.validated_mapping_hash = mapping_hash;
        input.target_conditional_action_ev = ev;
        input.target_action_ev_standard_error = ev_standard_error;
        input.uncertainty_multiplier = 1.96;

        assert(pe_strategy_transfer_assess_v1(&input, &result) ==
               PE_STRATEGY_TRANSFER_OK);
        assert(result.target_limper_count == limpers);
        assert(result.ev_available && result.uncertainty_available);
        assert(fabs(result.source_raise_frequency - 0.2) < 1e-12);
        assert(fabs(result.source_continue_frequency - 0.2) < 1e-12);
        assert(fabs(result.transferred_raise_frequency - 0.2) < 1e-12);
        assert(fabs(result.transferred_continue_frequency - 0.2) < 1e-12);
        assert(fabs(result.target_native_raise_frequency - 0.3) < 1e-12);
        assert(fabs(result.target_native_continue_frequency - 0.8) < 1e-12);
        assert(fabs(result.transferred_target_value - 0.1) < 1e-12);
        assert(fabs(result.target_native_value - 0.25) < 1e-12);
        assert(fabs(result.target_native_minus_transferred_value - 0.15) < 1e-12);
        assert(fabs(result.transferred_best_action_regret - 0.4) < 1e-12);
        assert(fabs(result.native_minus_transferred_uncertainty - 0.03724) < 1e-12);
        assert(fabs(result.transferred_best_action_regret_upper_bound -
                    0.48624) < 1e-12);
    }
}

static void test_rfi_baseline_at_zero_limpers(void)
{
    pe_strategy_context_v1_t context;
    const char *actions[] = {"fold", "raise_to:2bb"};
    const double source_policy[] = {0.8, 0.2};
    const double target_policy[] = {0.6, 0.4};
    const int16_t mapping[] = {0, 1};
    const double ev[] = {0.0, 0.5};
    const double ev_standard_error[] = {0.01, 0.02};
    pe_strategy_transfer_input_v1_t input;
    pe_strategy_transfer_result_v1_t result;

    make_context(&context, 2u, 50u);
    memset(&input, 0, sizeof(input));
    input.version = PE_STRATEGY_TRANSFER_VERSION_1;
    input.source_limper_count = 0u;
    input.target_limper_count = 0u;
    input.source_context = &context;
    input.target_context = &context;
    input.source_action_descriptors = actions;
    input.source_action_count = 2u;
    input.target_action_descriptors = actions;
    input.target_action_count = 2u;
    input.source_policy = source_policy;
    input.target_native_policy = target_policy;
    input.source_to_target_action = mapping;
    input.target_conditional_action_ev = ev;
    input.target_action_ev_standard_error = ev_standard_error;
    input.uncertainty_multiplier = 1.96;

    assert(pe_strategy_transfer_assess_v1(&input, &result) ==
           PE_STRATEGY_TRANSFER_OK);
    assert(result.source_limper_count == 0u && result.target_limper_count == 0u);
    assert(fabs(result.source_raise_frequency - 0.2) < 1e-12);
    assert(fabs(result.transferred_raise_frequency - 0.2) < 1e-12);
    assert(fabs(result.target_native_raise_frequency - 0.4) < 1e-12);
    assert(fabs(result.transferred_target_value - 0.1) < 1e-12);
    assert(fabs(result.target_native_value - 0.2) < 1e-12);
    assert(fabs(result.target_native_minus_transferred_value - 0.1) < 1e-12);
    assert(result.ev_available && result.uncertainty_available);
}

static void test_validated_many_to_one_raise_mapping(void)
{
    pe_strategy_context_v1_t source_context, target_context;
    const char *source_actions[] = {
        "fold", "raise_to:2bb", "raise_to:4bb"};
    const char *target_actions[] = {"fold", "raise_to:3bb"};
    const double source_policy[] = {0.5, 0.2, 0.3};
    const double target_policy[] = {0.4, 0.6};
    const int16_t mapping[] = {0, 1, 1};
    const double ev[] = {0.0, 0.5};
    char mapping_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    pe_strategy_transfer_input_v1_t input;
    pe_strategy_transfer_result_v1_t result;

    make_context(&source_context, 3u, 70u);
    make_context(&target_context, 2u, 90u);
    target_context.acting_seat = source_context.acting_seat;
    set_hash(mapping_hash, 101u);
    memset(&input, 0, sizeof(input));
    input.version = PE_STRATEGY_TRANSFER_VERSION_1;
    input.source_context = &source_context;
    input.target_context = &target_context;
    input.source_action_descriptors = source_actions;
    input.source_action_count = 3u;
    input.target_action_descriptors = target_actions;
    input.target_action_count = 2u;
    input.source_policy = source_policy;
    input.target_native_policy = target_policy;
    input.source_to_target_action = mapping;
    input.validated_mapping_hash = mapping_hash;
    input.target_conditional_action_ev = ev;
    input.uncertainty_multiplier = 1.96;

    assert(pe_strategy_transfer_assess_v1(&input, &result) ==
           PE_STRATEGY_TRANSFER_OK);
    assert(fabs(result.source_raise_frequency - 0.5) < 1e-12);
    assert(fabs(result.transferred_raise_frequency - 0.5) < 1e-12);
    assert(fabs(result.transferred_continue_frequency - 0.5) < 1e-12);
    assert(fabs(result.transferred_target_value - 0.25) < 1e-12);
}

static void test_rejects_unproven_or_illegal_transfer(void)
{
    pe_strategy_context_v1_t source_context, target_context;
    const char *source_actions[] = {"fold", "raise_to:2bb"};
    const char *target_actions[] = {"fold", "call", "raise_to:2bb"};
    const double source_policy[] = {0.8, 0.2};
    const double target_policy[] = {0.2, 0.5, 0.3};
    const int16_t mapping[] = {0, 2};
    char mapping_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];
    pe_strategy_transfer_input_v1_t input;
    pe_strategy_transfer_result_v1_t result;
    make_context(&source_context, 2u, 1u);
    make_context(&target_context, 3u, 30u);
    set_hash(mapping_hash, 13u);
    memset(&input, 0, sizeof(input));
    input.version = PE_STRATEGY_TRANSFER_VERSION_1;
    input.source_context = &source_context;
    input.target_context = &target_context;
    input.source_action_descriptors = source_actions;
    input.source_action_count = 2u;
    input.target_action_descriptors = target_actions;
    input.target_action_count = 3u;
    input.source_policy = source_policy;
    input.target_native_policy = target_policy;
    input.source_to_target_action = mapping;
    input.uncertainty_multiplier = 1.96;

    assert(pe_strategy_transfer_assess_v1(&input, &result) ==
           PE_STRATEGY_TRANSFER_ERR_CONTEXT);
    input.validated_mapping_hash = mapping_hash;
    input.source_to_target_action = (const int16_t[]){0, 3};
    assert(pe_strategy_transfer_assess_v1(&input, &result) ==
           PE_STRATEGY_TRANSFER_ERR_ACTION_MAPPING);
    input.source_to_target_action = (const int16_t[]){0, -1};
    assert(pe_strategy_transfer_assess_v1(&input, &result) ==
           PE_STRATEGY_TRANSFER_NOT_TRANSFERABLE);
    input.source_to_target_action = mapping;
    target_context.acting_seat++;
    assert(pe_strategy_transfer_assess_v1(&input, &result) ==
           PE_STRATEGY_TRANSFER_ERR_CONTEXT);
}

int main(void)
{
    test_rfi_baseline_at_zero_limpers();
    test_rfi_transfer_to_one_and_two_limpers();
    test_validated_many_to_one_raise_mapping();
    test_rejects_unproven_or_illegal_transfer();
    puts("test_pe_strategy_transferability: OK");
    return 0;
}
