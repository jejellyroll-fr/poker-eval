#include <poker_eval/solver/pe_strategy_analysis.h>

#include <assert.h>
#include <stdio.h>
#include <string.h>

static void set_hash(char out[PE_STRATEGY_CONTEXT_HASH_BYTES], unsigned value)
{
    (void)snprintf(out, PE_STRATEGY_CONTEXT_HASH_BYTES,
                   "sha256:%064x", value);
}

static void make_context(pe_strategy_context_v1_t *context)
{
    memset(context, 0, sizeof(*context));
    context->version = PE_STRATEGY_CONTEXT_VERSION_1;
    context->game_id = 1u;
    context->variant_id = 2u;
    context->deck_card_count = 52u;
    context->street_id = 1u;
    context->acting_seat = 0u;
    context->seat_count = 2u;
    context->board_card_count = 3u;
    context->board_mask = UINT64_C(0x7);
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

int main(void)
{
    pe_strategy_context_v1_t base;
    pe_strategy_context_v1_t other;
    pe_strategy_action_vocabulary_t vocabulary;
    const char *permuted[] = {"raise_to:6bb", "fold", "call"};
    const char *underspecified[] = {"fold", "bet"};
    const char *all_in_actions[] = {"all_in_raise_to:100bb:no_reopen", "all_in_call"};
    const char *incomplete_all_in[] = {"all_in_raise_to:100bb"};
    char mapping_hash[PE_STRATEGY_CONTEXT_HASH_BYTES];

    make_context(&base);
    other = base;
    assert(pe_strategy_context_v1_is_complete(&base));
    assert(pe_strategy_context_v1_compare(&base, &other, NULL) ==
           PE_STRATEGY_CONTEXT_EXACT_MATCH);

    other = base;
    other.acting_seat = 1u;
    assert(pe_strategy_context_v1_compare(&base, &other, NULL) ==
           PE_STRATEGY_CONTEXT_INCOMPATIBLE);
    assert(pe_strategy_context_v1_compare(&base, &other, "sha256:invalid") ==
           PE_STRATEGY_CONTEXT_INCOMPATIBLE);

    set_hash(mapping_hash, 99u);
    assert(pe_strategy_context_v1_compare(&base, &other, mapping_hash) ==
           PE_STRATEGY_CONTEXT_VALIDATED_MAPPING);

    other = base;
    set_hash(other.ordered_history_hash, 33u);
    assert(pe_strategy_context_v1_compare(&base, &other, NULL) ==
           PE_STRATEGY_CONTEXT_INCOMPATIBLE);
    other = base;
    set_hash(other.pot_commitments_stacks_hash, 55u);
    assert(pe_strategy_context_v1_compare(&base, &other, NULL) ==
           PE_STRATEGY_CONTEXT_INCOMPATIBLE);
    other = base;
    set_hash(other.rake_hash, 88u);
    assert(pe_strategy_context_v1_compare(&base, &other, NULL) ==
           PE_STRATEGY_CONTEXT_INCOMPATIBLE);
    other = base;
    other.variant_id++;
    assert(pe_strategy_context_v1_compare(&base, &other, NULL) ==
           PE_STRATEGY_CONTEXT_INCOMPATIBLE);

    other = base;
    other.chance_provenance_hash[0] = '\0';
    assert(!pe_strategy_context_v1_is_complete(&other));
    assert(pe_strategy_context_v1_compare(&base, &other, NULL) ==
           PE_STRATEGY_CONTEXT_UNKNOWN);
    other = base;
    other.board_card_count++;
    assert(!pe_strategy_context_v1_is_complete(&other));
    other = base;
    other.acting_seat = other.seat_count;
    assert(!pe_strategy_context_v1_is_complete(&other));
    assert(pe_strategy_action_vocabulary_canonicalize(
               permuted, 3u, &vocabulary) == PE_STRATEGY_ACTION_OK);
    assert(strcmp(vocabulary.descriptors[0], "call") == 0);
    assert(strcmp(vocabulary.descriptors[1], "fold") == 0);
    assert(strcmp(vocabulary.descriptors[2], "raise_to:6bb") == 0);
    assert(vocabulary.source_to_canonical[0] == 2u);
    assert(vocabulary.source_to_canonical[1] == 1u);
    assert(vocabulary.source_to_canonical[2] == 0u);
    assert(pe_strategy_action_vocabulary_canonicalize(
               underspecified, 2u, &vocabulary) == PE_STRATEGY_ACTION_ERR_INVALID);
    assert(pe_strategy_action_vocabulary_canonicalize(
               all_in_actions, 2u, &vocabulary) == PE_STRATEGY_ACTION_OK);
    assert(strcmp(vocabulary.descriptors[0], "all_in_call") == 0);
    assert(strcmp(vocabulary.descriptors[1], "all_in_raise_to:100bb:no_reopen") == 0);
    assert(pe_strategy_action_vocabulary_canonicalize(
               incomplete_all_in, 1u, &vocabulary) == PE_STRATEGY_ACTION_ERR_INVALID);
    puts("test_pe_strategy_analysis: OK");
    return 0;
}
