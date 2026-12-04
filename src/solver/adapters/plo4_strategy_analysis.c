#include <poker_eval/solver/pe_plo4_strategy_analysis.h>

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int valid_hash(const char *hash)
{
    size_t i;
    if (!hash || strncmp(hash, "sha256:", 7u) != 0 ||
        strnlen(hash, PE_STRATEGY_CONTEXT_HASH_BYTES) != 71u)
        return 0;
    for (i = 7u; i < 71u; ++i)
        if (!((hash[i] >= '0' && hash[i] <= '9') ||
              (hash[i] >= 'a' && hash[i] <= 'f') ||
              (hash[i] >= 'A' && hash[i] <= 'F')))
            return 0;
    return 1;
}

static int copy_hash(char destination[PE_STRATEGY_CONTEXT_HASH_BYTES],
                     const char *source, int required)
{
    if (!source || !source[0])
    {
        destination[0] = '\0';
        return required ? -1 : 0;
    }
    if (!valid_hash(source))
        return -1;
    snprintf(destination, PE_STRATEGY_CONTEXT_HASH_BYTES, "%s", source);
    return 0;
}

static unsigned bit_count(mask_t value)
{
    unsigned count = 0u;
    while (value != 0u)
    {
        value &= value - 1u;
        ++count;
    }
    return count;
}

int pe_plo4_strategy_analysis_init_v1(
    pe_plo4_strategy_analysis_adapter_v1_t *adapter,
    const pe_plo4_strategy_analysis_options_v1_t *options)
{
    size_t context;
    if (!adapter)
        return -1;
    memset(adapter, 0, sizeof(*adapter));
    if (!options || options->version != PE_PLO4_STRATEGY_ANALYSIS_VERSION_1 ||
        !options->contexts || !options->consume ||
        options->max_batch_rows == 0u ||
        options->max_batch_rows > PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS ||
        (options->ev_kind != PE_STRATEGY_EV_UNKNOWN &&
         options->ev_kind != PE_STRATEGY_EV_CONDITIONAL_ACTION) ||
        copy_hash(adapter->hand_mapping_hash,
                  options->hand_mapping_hash, 1) != 0 ||
        copy_hash(adapter->weight_provenance_hash,
                  options->weight_provenance_hash, 1) != 0 ||
        copy_hash(adapter->ev_provenance_hash,
                  options->ev_provenance_hash,
                  options->ev_kind != PE_STRATEGY_EV_UNKNOWN) != 0 ||
        copy_hash(adapter->uncertainty_provenance_hash,
                  options->uncertainty_provenance_hash, 0) != 0)
        return -1;
    if (options->uncertainty_provenance_hash &&
        !options->uncertainty_provenance_hash[0])
        adapter->uncertainty_provenance_hash[0] = '\0';
    for (context = 0u; context < PE_PLO4_CERT_INFOSET_COUNT; ++context)
    {
        const pe_strategy_context_v1_t *expected = &options->contexts[context];
        if (!pe_strategy_context_v1_is_complete(expected) ||
            expected->variant_id == 0u || expected->seat_count != 2u ||
            expected->deck_card_count != 52u ||
            expected->board_card_count < 4u ||
            expected->board_card_count > 5u ||
            expected->acting_seat != context / 2u ||
            expected->legal_action_count != PE_PLO4_CERT_ACTION_COUNT ||
            expected->board_mask == 0u ||
            (context > 0u &&
             strcmp(options->contexts[0].decision_context_hash,
                    expected->decision_context_hash) == 0))
            return -1;
        adapter->contexts[context] = *expected;
    }
    adapter->version = PE_PLO4_STRATEGY_ANALYSIS_VERSION_1;
    adapter->ev_kind = options->ev_kind;
    adapter->max_batch_rows = options->max_batch_rows;
    adapter->consume = options->consume;
    adapter->user = options->user;
    return 0;
}

static int action_descriptor(const pe_action_t *action,
                             char descriptor[PE_STRATEGY_ACTION_DESCRIPTOR_BYTES])
{
    const char *name;
    if (!action || !descriptor)
        return -1;
    name = pe_action_kind_string(action->kind);
    if (!name)
        return -1;
    if (action->kind == PE_ACTION_BET || action->kind == PE_ACTION_RAISE)
    {
        if (action->amount_kind != PE_AMOUNT_CHIPS ||
            !isfinite(action->amount) || action->amount <= 0.0 ||
            snprintf(descriptor, PE_STRATEGY_ACTION_DESCRIPTOR_BYTES,
                     "%s:%.17gchips", name, action->amount) < 0)
            return -1;
    }
    else
    {
        if (action->amount_kind != PE_AMOUNT_NONE ||
            (action->kind != PE_ACTION_FOLD &&
             action->kind != PE_ACTION_CHECK &&
             action->kind != PE_ACTION_CALL) ||
            snprintf(descriptor, PE_STRATEGY_ACTION_DESCRIPTOR_BYTES,
                     "%s", name) < 0)
            return -1;
    }
    return 0;
}

int pe_plo4_strategy_analysis_on_rows_v1(
    const pe_plo4_cert_strategy_rows_v1_t *source, void *user)
{
    pe_plo4_strategy_analysis_adapter_v1_t *adapter =
        (pe_plo4_strategy_analysis_adapter_v1_t *)user;
    pe_strategy_action_vocabulary_t actions;
    pe_strategy_analysis_row_v1_t *output = NULL;
    double (*probabilities)[PE_PLO4_CERT_ACTION_COUNT] = NULL;
    double (*action_ev)[PE_PLO4_CERT_ACTION_COUNT] = NULL;
    const char *descriptors[PE_PLO4_CERT_ACTION_COUNT];
    char descriptor_storage[PE_PLO4_CERT_ACTION_COUNT]
                           [PE_STRATEGY_ACTION_DESCRIPTOR_BYTES];
    uint16_t source_to_canonical[PE_PLO4_CERT_ACTION_COUNT];
    uint64_t key;
    size_t row_index;
    size_t action;
    int status;

    if (!source || !adapter ||
        adapter->version != PE_PLO4_STRATEGY_ANALYSIS_VERSION_1 ||
        !adapter->consume || source->infoset_key >= PE_PLO4_CERT_INFOSET_COUNT ||
        source->acting_player != source->infoset_key / 2u ||
        source->action_count != PE_PLO4_CERT_ACTION_COUNT ||
        source->combo_count == 0u ||
        source->combo_count > adapter->max_batch_rows ||
        source->combo_offset != adapter->next_ordinal[source->infoset_key] ||
        !source->combo_masks || !source->reach_weights ||
        !source->action_probabilities ||
        source->board != adapter->contexts[source->infoset_key].board_mask ||
        !pe_strategy_context_v1_is_complete(&source->context) ||
        pe_strategy_context_v1_compare(
            &adapter->contexts[source->infoset_key], &source->context,
            NULL) != PE_STRATEGY_CONTEXT_EXACT_MATCH ||
        source->conditional_action_ev_kind !=
            (adapter->ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION
             ? PE_PLO4_CERT_ACTION_EV_EXACT_FROZEN_CONTINUATION
                 : PE_PLO4_CERT_ACTION_EV_UNAVAILABLE) ||
        (adapter->ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION &&
         (!source->conditional_action_ev ||
          !source->conditional_action_ev_available)) ||
        source->combo_count > UINT64_MAX -
                                  adapter->next_ordinal[source->infoset_key])
        return -1;

    for (action = 0u; action < PE_PLO4_CERT_ACTION_COUNT; ++action)
    {
        if (action_descriptor(&source->actions[action],
                              descriptor_storage[action]) != 0)
            return -1;
        if ((source->infoset_key % 2u == 0u &&
             ((action == 0u && source->actions[action].kind != PE_ACTION_CHECK) ||
              (action == 1u &&
               (source->actions[action].kind != PE_ACTION_BET ||
                fabs(source->actions[action].amount - source->bet_size) >
                    1e-12 * fmax(1.0, source->bet_size))))) ||
            (source->infoset_key % 2u == 1u &&
             ((action == 0u && source->actions[action].kind != PE_ACTION_FOLD) ||
              (action == 1u && source->actions[action].kind != PE_ACTION_CALL))))
            return -1;
        descriptors[action] = descriptor_storage[action];
    }
    memset(&actions, 0, sizeof(actions));
    if (pe_strategy_action_vocabulary_canonicalize(
            descriptors, PE_PLO4_CERT_ACTION_COUNT, &actions) !=
        PE_STRATEGY_ACTION_OK)
        return -1;
    for (action = 0u; action < PE_PLO4_CERT_ACTION_COUNT; ++action)
        source_to_canonical[action] = actions.source_to_canonical[action];

    output = (pe_strategy_analysis_row_v1_t *)calloc(
        source->combo_count, sizeof(*output));
    probabilities = (double (*)[PE_PLO4_CERT_ACTION_COUNT])calloc(
        source->combo_count, sizeof(*probabilities));
    if (adapter->ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION)
        action_ev = (double (*)[PE_PLO4_CERT_ACTION_COUNT])calloc(
            source->combo_count, sizeof(*action_ev));
    if (!output || !probabilities ||
        (adapter->ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION && !action_ev))
    {
        status = -1;
        goto cleanup;
    }

    key = source->infoset_key;
    for (row_index = 0u; row_index < source->combo_count; ++row_index)
    {
        double probability_sum = 0.0;
        int row_has_all_ev = adapter->ev_kind ==
                             PE_STRATEGY_EV_CONDITIONAL_ACTION;
        if (!source->combo_masks[row_index] ||
            (source->combo_masks[row_index] & source->board) != 0u ||
            bit_count(source->combo_masks[row_index]) != 4u ||
            (source->combo_masks[row_index] >> 52u) != 0u ||
            !isfinite(source->reach_weights[row_index]) ||
            source->reach_weights[row_index] < 0.0)
        {
            status = -1;
            goto cleanup;
        }
        output[row_index].ordinal =
            adapter->next_ordinal[key] + row_index;
        output[row_index].hand_id = source->combo_masks[row_index];
        output[row_index].reach_weight = source->reach_weights[row_index];
        output[row_index].action_probabilities = probabilities[row_index];
        output[row_index].conditional_action_ev = NULL;
        output[row_index].action_ev_standard_error = NULL;
        for (action = 0u; action < PE_PLO4_CERT_ACTION_COUNT; ++action)
        {
            const double probability = source->action_probabilities[
                action * source->combo_count + row_index];
            if (!isfinite(probability) || probability < 0.0 || probability > 1.0)
            {
                status = -1;
                goto cleanup;
            }
            probabilities[row_index][source_to_canonical[action]] = probability;
            probability_sum += probability;
            if (adapter->ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION)
            {
                const size_t slot = action * source->combo_count + row_index;
                if (!source->conditional_action_ev_available[slot])
                    row_has_all_ev = 0;
                else
                {
                    const double ev = source->conditional_action_ev[slot];
                    if (!isfinite(ev))
                    {
                        status = -1;
                        goto cleanup;
                    }
                    action_ev[row_index][source_to_canonical[action]] = ev;
                }
            }
        }
        if (!isfinite(probability_sum) || fabs(probability_sum - 1.0) > 1e-6)
        {
            status = -1;
            goto cleanup;
        }
        if (row_has_all_ev)
            output[row_index].conditional_action_ev = action_ev[row_index];
    }
    status = adapter->consume(
        adapter->user, &source->context, &actions,
        PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK,
        PE_STRATEGY_WEIGHT_REALIZATION_REACH, adapter->ev_kind,
        adapter->hand_mapping_hash, adapter->weight_provenance_hash,
        adapter->ev_kind == PE_STRATEGY_EV_UNKNOWN
            ? NULL : adapter->ev_provenance_hash,
        adapter->uncertainty_provenance_hash[0]
            ? adapter->uncertainty_provenance_hash : NULL,
        output, source->combo_count);
    if (status != 0)
        status = -1;
    else
        adapter->next_ordinal[key] += source->combo_count;

cleanup:
    free(action_ev);
    free(probabilities);
    free(output);
    return status;
}
