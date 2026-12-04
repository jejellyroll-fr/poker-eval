#include <poker_eval/solver/pe_strategy_rules.h>

#include <math.h>
#include <stdlib.h>
#include <string.h>

static unsigned rule_popcount(uint32_t value)
{
    unsigned count = 0u;
    while (value)
    {
        value &= value - 1u;
        count++;
    }
    return count;
}

static int rule_nearly_equal(double left, double right)
{
    return fabs(left - right) <= 1e-12;
}

static int rule_valid_sha256(const char hash[PE_STRATEGY_CONTEXT_HASH_BYTES])
{
    if (strncmp(hash, "sha256:", 7u) != 0 || hash[71] != '\0')
        return 0;
    for (size_t i = 7u; i < 71u; ++i)
        if (!((hash[i] >= '0' && hash[i] <= '9') ||
              (hash[i] >= 'a' && hash[i] <= 'f') ||
              (hash[i] >= 'A' && hash[i] <= 'F')))
            return 0;
    return 1;
}

static int rule_candidate_less(uint32_t dimensions, uint64_t key,
                               const pe_strategy_rule_candidate_v1_t *candidate)
{
    return dimensions < candidate->predicate_dimensions ||
        (dimensions == candidate->predicate_dimensions &&
         key < candidate->predicate_key);
}

static size_t rule_find_candidate(
    const pe_strategy_rule_candidate_v1_t *candidates, size_t count,
    uint32_t dimensions, uint64_t key, int *found)
{
    size_t lo = 0u, hi = count;
    while (lo < hi)
    {
        size_t mid = lo + (hi - lo) / 2u;
        const pe_strategy_rule_candidate_v1_t *candidate = &candidates[mid];
        if (candidate->predicate_dimensions == dimensions &&
            candidate->predicate_key == key)
        {
            *found = 1;
            return mid;
        }
        if (rule_candidate_less(dimensions, key, candidate))
            hi = mid;
        else
            lo = mid + 1u;
    }
    *found = 0;
    return lo;
}

static int rule_valid_options(const pe_strategy_rule_options_v1_t *options,
                              uint32_t dimensions)
{
    return options && options->version == PE_STRATEGY_RULES_VERSION_1 &&
        options->max_criteria > 0u &&
        options->max_criteria <= PE_STRATEGY_RULES_MAX_CRITERIA &&
        options->max_rules > 0u &&
        options->mode >= PE_STRATEGY_RULE_MIXED_DISTRIBUTION &&
        options->mode <= PE_STRATEGY_RULE_DOMINANT_ACTION &&
        dimensions != 0u && (dimensions & ~PE_HF_DIM_ALL) == 0u &&
        isfinite(options->minimum_support_weight) &&
        options->minimum_support_weight >= 0.0 &&
        isfinite(options->minimum_weighted_probability) &&
        options->minimum_weighted_probability >= 0.0 &&
        options->minimum_weighted_probability <= 1.0 &&
        isfinite(options->minimum_dominant_combo_fraction) &&
        options->minimum_dominant_combo_fraction >= 0.0 &&
        options->minimum_dominant_combo_fraction <= 1.0 &&
        isfinite(options->minimum_probability_margin) &&
        options->minimum_probability_margin >= 0.0 &&
        options->minimum_probability_margin <= 1.0;
}

static int rule_candidate_priority(const void *left, const void *right)
{
    const pe_strategy_rule_candidate_v1_t *a =
        (const pe_strategy_rule_candidate_v1_t *)left;
    const pe_strategy_rule_candidate_v1_t *b =
        (const pe_strategy_rule_candidate_v1_t *)right;
    if (a->qualifies != b->qualifies)
        return a->qualifies ? -1 : 1;
    if (a->support_weight > b->support_weight)
        return -1;
    if (a->support_weight < b->support_weight)
        return 1;
    if (a->support_combos != b->support_combos)
        return a->support_combos > b->support_combos ? -1 : 1;
    if (a->predicate_dimensions != b->predicate_dimensions)
        return a->predicate_dimensions < b->predicate_dimensions ? -1 : 1;
    if (a->predicate_key != b->predicate_key)
        return a->predicate_key < b->predicate_key ? -1 : 1;
    return 0;
}

static void rule_finalize_candidate(
    pe_strategy_rule_candidate_v1_t *candidate,
    const pe_strategy_rule_options_v1_t *options, uint32_t action_count)
{
    double best = -1.0, second = -1.0;
    int32_t dominant = -1;
    int tie = 0;
    for (uint32_t action = 0u; action < action_count; ++action)
    {
        if (candidate->support_weight > 0.0)
            candidate->mean_action_probability[action] =
                candidate->weighted_action_mass[action] /
                candidate->support_weight;
        if (candidate->conditional_ev_weight > 0.0)
            candidate->mean_conditional_action_ev[action] =
                candidate->mean_conditional_action_ev[action] /
                candidate->conditional_ev_weight;
        candidate->dominant_combo_fraction[action] =
            candidate->support_combos > 0u
                ? candidate->dominant_combo_fraction[action] /
                      (double)candidate->support_combos
                : 0.0;
        if (candidate->mean_action_probability[action] > best)
        {
            second = best;
            best = candidate->mean_action_probability[action];
            dominant = (int32_t)action;
            tie = 0;
        }
        else if (rule_nearly_equal(
                     candidate->mean_action_probability[action], best))
            tie = 1;
        else if (candidate->mean_action_probability[action] > second)
            second = candidate->mean_action_probability[action];
    }
    candidate->dominant_action = tie ? -1 : dominant;
    candidate->dominant_probability_margin =
        dominant >= 0 ? best - (second < 0.0 ? 0.0 : second) : 0.0;
    candidate->qualifies =
        candidate->support_combos >= options->minimum_support_combos &&
        candidate->support_weight >= options->minimum_support_weight;
    if (candidate->qualifies &&
        options->mode == PE_STRATEGY_RULE_DOMINANT_ACTION)
    {
        candidate->qualifies = dominant >= 0 &&
            best >= options->minimum_weighted_probability &&
            candidate->dominant_combo_fraction[dominant] >=
                options->minimum_dominant_combo_fraction &&
            candidate->dominant_probability_margin >=
                options->minimum_probability_margin;
    }
}

pe_strategy_rule_status_v1_t pe_strategy_rules_extract_v1(
    const pe_strategy_rule_source_v1_t *source,
    const pe_strategy_rule_options_v1_t *options,
    pe_strategy_rule_candidate_v1_t *candidate_storage,
    size_t candidate_capacity,
    pe_strategy_rule_result_v1_t *out_result)
{
    pe_hf_board_t board;
    pe_strategy_rule_result_v1_t result;
    pe_strategy_rule_row_v1_t *batch = NULL;
    double action_mass[PE_HF_MAX_ACTIONS] = {0.0};
    uint64_t offset = 0u;
    pe_strategy_rule_status_v1_t status = PE_STRATEGY_RULE_OK;

    if (!source || !options || !out_result ||
        (candidate_capacity && !candidate_storage))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    memset(&result, 0, sizeof(result));
    *out_result = result;
    if (source->version != PE_STRATEGY_RULES_VERSION_1 ||
        !source->context || !source->read_batch ||
        !pe_strategy_context_v1_is_complete(source->context) ||
        source->row_count > PE_STRATEGY_ANALYSIS_MAX_ROWS ||
        source->batch_rows == 0u ||
        source->batch_rows > PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS ||
        source->action_count == 0u ||
        source->action_count > PE_HF_MAX_ACTIONS ||
        source->context->legal_action_count != source->action_count ||
        source->ev_kind > PE_STRATEGY_EV_BEST_RESPONSE ||
        (source->ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION &&
         !rule_valid_sha256(source->ev_provenance_hash)) ||
        source->hand_card_count < PE_HF_MIN_HOLE ||
        source->hand_card_count > PE_HF_MAX_HOLE ||
        !rule_valid_options(options, source->feature_dimensions))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    if (pe_hf_board_prepare((mask_t)source->context->board_mask, &board) !=
        PE_SOLVER_OK)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    result.version = PE_STRATEGY_RULES_VERSION_1;
    result.mode = options->mode;
    result.context = *source->context;
    result.action_count = source->action_count;
    result.feature_dimensions = source->feature_dimensions;
    result.ev_kind = source->ev_kind;
    for (size_t i = 0u; i < sizeof(result.ev_provenance_hash); ++i)
        result.ev_provenance_hash[i] = source->ev_provenance_hash[i];
    result.rows_expected = source->row_count;
    result.candidate_capacity = candidate_capacity;
    result.candidates = candidate_storage;
    if (source->batch_rows > SIZE_MAX / sizeof(*batch))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    batch = (pe_strategy_rule_row_v1_t *)malloc(
        source->batch_rows * sizeof(*batch));
    if (!batch)
        return PE_STRATEGY_RULE_ERR_BUDGET;
    if (candidate_capacity)
        memset(candidate_storage, 0,
               candidate_capacity * sizeof(*candidate_storage));

    while (offset < source->row_count)
    {
        size_t count = 0u;
        if (source->read_batch(source->user_data, offset, batch,
                               source->batch_rows, &count) != 0 ||
            count == 0u || count > source->batch_rows ||
            count > source->row_count - offset)
        {
            status = PE_STRATEGY_RULE_ERR_READ;
            break;
        }
        for (size_t r = 0u; r < count; ++r)
        {
            pe_hand_features_t features;
            double probability_sum = 0.0;
            double row_best = -1.0;
            int32_t row_dominant = -1;
            int row_tie = 0;
            if (!batch[r].action_probabilities ||
                !isfinite(batch[r].reach_weight) ||
                (batch[r].conditional_action_ev &&
                 source->ev_kind != PE_STRATEGY_EV_CONDITIONAL_ACTION) ||
                batch[r].reach_weight < 0.0 ||
                pe_hand_features_compute(&board, batch[r].hand, &features) !=
                    PE_SOLVER_OK ||
                features.hole_count != source->hand_card_count)
            {
                status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                break;
            }
            for (uint32_t a = 0u; a < source->action_count; ++a)
            {
                double probability = batch[r].action_probabilities[a];
                if (!isfinite(probability) || probability < 0.0 ||
                    probability > 1.0)
                {
                    status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                    break;
                }
                probability_sum += probability;
                if (probability > row_best)
                {
                    row_best = probability;
                    row_dominant = (int32_t)a;
                    row_tie = 0;
                }
                else if (rule_nearly_equal(probability, row_best))
                    row_tie = 1;
                if (batch[r].conditional_action_ev &&
                    !isfinite(batch[r].conditional_action_ev[a]))
                {
                    status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                    break;
                }
            }
            if (status != PE_STRATEGY_RULE_OK)
                break;
            if (!isfinite(probability_sum) || fabs(probability_sum - 1.0) >
                1e-8)
            {
                status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                break;
            }
            result.rows_read++;
            if (batch[r].conditional_action_ev)
            {
                result.rows_with_conditional_ev++;
                result.conditional_ev_reach_weight += batch[r].reach_weight;
                if (!isfinite(result.conditional_ev_reach_weight))
                {
                    status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                    break;
                }
            }
            for (uint32_t a = 0u; a < source->action_count; ++a)
            {
                action_mass[a] += batch[r].reach_weight *
                    batch[r].action_probabilities[a];
                if (!isfinite(action_mass[a]))
                {
                    status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                    break;
                }
            }
            if (status != PE_STRATEGY_RULE_OK)
                break;

            for (uint32_t dims = 1u; dims <= source->feature_dimensions;
                 ++dims)
            {
                unsigned specificity = rule_popcount(dims);
                uint64_t key;
                size_t index;
                int found;
                pe_strategy_rule_candidate_v1_t *candidate;
                if ((dims & ~source->feature_dimensions) != 0u ||
                    specificity > options->max_criteria)
                    continue;
                key = pe_hf_key(&features, dims);
                index = rule_find_candidate(candidate_storage,
                    result.candidate_count, dims, key, &found);
                if (!found)
                {
                    if (result.candidate_count == candidate_capacity)
                    {
                        result.budget_exhausted = 1u;
                        status = PE_STRATEGY_RULE_ERR_BUDGET;
                        break;
                    }
                    memmove(&candidate_storage[index + 1u],
                            &candidate_storage[index],
                            (result.candidate_count - index) *
                                sizeof(*candidate_storage));
                    candidate = &candidate_storage[index];
                    memset(candidate, 0, sizeof(*candidate));
                    candidate->predicate_dimensions = dims;
                    candidate->predicate_key = key;
                    candidate->dominant_action = -1;
                    result.candidate_count++;
                }
                else
                    candidate = &candidate_storage[index];
                candidate->support_combos++;
                candidate->support_weight += batch[r].reach_weight;
                if (!isfinite(candidate->support_weight))
                {
                    status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                    break;
                }
                if (batch[r].reach_weight > 0.0)
                    candidate->positive_reach_combos++;
                for (uint32_t a = 0u; a < source->action_count; ++a)
                {
                    candidate->weighted_action_mass[a] +=
                        batch[r].reach_weight *
                        batch[r].action_probabilities[a];
                    if (!isfinite(candidate->weighted_action_mass[a]))
                    {
                        status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                        break;
                    }
                }
                if (status != PE_STRATEGY_RULE_OK)
                    break;
                if (batch[r].conditional_action_ev)
                {
                    candidate->conditional_ev_combos++;
                    candidate->conditional_ev_weight +=
                        batch[r].reach_weight;
                    for (uint32_t a = 0u; a < source->action_count; ++a)
                    {
                        candidate->mean_conditional_action_ev[a] +=
                            batch[r].reach_weight *
                            batch[r].conditional_action_ev[a];
                        if (!isfinite(
                                candidate->mean_conditional_action_ev[a]))
                        {
                            status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                            break;
                        }
                    }
                    if (!isfinite(candidate->conditional_ev_weight))
                    {
                        status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                        break;
                    }
                }
                if (status != PE_STRATEGY_RULE_OK)
                    break;
                if (!row_tie && row_dominant >= 0)
                    candidate->dominant_combo_fraction[row_dominant] += 1.0;
            }
            if (status != PE_STRATEGY_RULE_OK)
                break;
        }
        if (status != PE_STRATEGY_RULE_OK)
            break;
        offset += count;
    }
    free(batch);

    for (size_t i = 0u; i < result.candidate_count; ++i)
        rule_finalize_candidate(&candidate_storage[i], options,
                                source->action_count);
    if (result.candidate_count > 1u)
        qsort(candidate_storage, result.candidate_count,
              sizeof(*candidate_storage), rule_candidate_priority);
    {
        size_t selected_rules = 0u;
        for (size_t i = 0u; i < result.candidate_count; ++i)
            if (candidate_storage[i].qualifies)
            {
                if (selected_rules == options->max_rules)
                {
                    candidate_storage[i].qualifies = 0u;
                    result.rules_limited = 1u;
                }
                else
                    selected_rules++;
            }
    }
    for (uint32_t action = 0u; action < source->action_count; ++action)
        result.source_action_mass[action] = action_mass[action];
    result.complete = (uint8_t)(status == PE_STRATEGY_RULE_OK &&
                                result.rows_read == source->row_count);
    for (uint32_t action = 0u; action < source->action_count; ++action)
    {
        uint32_t reasons = 0u;
        int any_candidate = 0, any_qualified = 0;
        int support_failure = 0, threshold_failure = 0;
        if (action_mass[action] <= 0.0)
            reasons |= PE_STRATEGY_RULE_ABSENCE_NO_SOURCE_MASS;
        for (size_t i = 0u; i < result.candidate_count; ++i)
        {
            const pe_strategy_rule_candidate_v1_t *candidate =
                &candidate_storage[i];
            if (candidate->weighted_action_mass[action] > 0.0)
            {
                any_candidate = 1;
                if (candidate->qualifies &&
                    candidate->mean_action_probability[action] > 0.0)
                    any_qualified = 1;
                else if (candidate->support_combos <
                             options->minimum_support_combos ||
                         candidate->support_weight <
                             options->minimum_support_weight)
                    support_failure = 1;
                else
                    threshold_failure = 1;
            }
        }
        if (!any_candidate && action_mass[action] > 0.0)
            reasons |= PE_STRATEGY_RULE_ABSENCE_NO_CANDIDATE;
        if (support_failure && !any_qualified)
            reasons |= PE_STRATEGY_RULE_ABSENCE_SUPPORT;
        if (threshold_failure && !any_qualified)
            reasons |= PE_STRATEGY_RULE_ABSENCE_THRESHOLD;
        if (action_mass[action] > 0.0 && !any_qualified &&
            options->max_criteria <
                rule_popcount(source->feature_dimensions))
            reasons |= PE_STRATEGY_RULE_ABSENCE_COMPLEXITY;
        if (result.budget_exhausted || result.rules_limited)
            reasons |= PE_STRATEGY_RULE_ABSENCE_BUDGET;
        if (!result.complete)
            reasons |= PE_STRATEGY_RULE_ABSENCE_DATA_UNAVAILABLE;
        result.action_absence_reasons[action] = reasons;
    }
    *out_result = result;
    return status;
}

pe_strategy_rule_status_v1_t pe_strategy_rules_apply_v1(
    const pe_strategy_rule_result_v1_t *rules,
    const pe_strategy_context_v1_t *context,
    const pe_hand_features_t *features,
    double *out_action_probabilities,
    size_t action_capacity,
    int32_t *out_action,
    size_t *out_overlaps,
    uint8_t *out_conflict)
{
    const pe_strategy_rule_candidate_v1_t *best = NULL;
    const pe_strategy_rule_candidate_v1_t *first = NULL;
    size_t overlaps = 0u;
    int32_t first_dominant = -1;
    uint8_t conflict = 0u;
    if (!rules || !context || !features || !out_action_probabilities ||
        !out_action || (rules->candidate_count && !rules->candidates) ||
        !rules->complete ||
        rules->version != PE_STRATEGY_RULES_VERSION_1 ||
        action_capacity < rules->action_count ||
        pe_strategy_context_v1_compare(&rules->context, context, NULL) !=
            PE_STRATEGY_CONTEXT_EXACT_MATCH)
        return PE_STRATEGY_RULE_ERR_CONTEXT;
    memset(out_action_probabilities, 0,
           rules->action_count * sizeof(*out_action_probabilities));
    *out_action = -1;
    for (size_t i = 0u; i < rules->candidate_count; ++i)
    {
        const pe_strategy_rule_candidate_v1_t *candidate =
            &rules->candidates[i];
        if (!candidate->qualifies ||
            !pe_hf_key_matches(features, candidate->predicate_key))
            continue;
        if (best)
        {
            overlaps++;
            if (first)
                for (uint32_t action = 0u; action < rules->action_count;
                     ++action)
                    if (fabs(candidate->mean_action_probability[action] -
                             first->mean_action_probability[action]) > 1e-12)
                        conflict = 1u;
        }
        else
            first = candidate;
        if (!best || rule_popcount(candidate->predicate_dimensions) >
                         rule_popcount(best->predicate_dimensions))
            best = candidate;
        if (candidate->dominant_action >= 0)
        {
            if (first_dominant < 0)
                first_dominant = candidate->dominant_action;
            else if (candidate->dominant_action != first_dominant)
                conflict = 1u;
        }
    }
    if (out_overlaps)
        *out_overlaps = overlaps;
    if (out_conflict)
        *out_conflict = conflict;
    if (!best)
        return PE_STRATEGY_RULE_OK;
    if (rules->mode == PE_STRATEGY_RULE_DOMINANT_ACTION)
    {
        if (best->dominant_action >= 0)
        {
            *out_action = best->dominant_action;
            out_action_probabilities[best->dominant_action] = 1.0;
        }
    }
    else if (best->support_weight > 0.0)
        for (uint32_t action_index = 0u;
             action_index < rules->action_count; ++action_index)
            out_action_probabilities[action_index] =
                best->mean_action_probability[action_index];
    return PE_STRATEGY_RULE_OK;
}

static int rule_valid_probability_vector(const double *probabilities,
                                         uint32_t action_count)
{
    double sum = 0.0;
    if (!probabilities || action_count == 0u ||
        action_count > PE_HF_MAX_ACTIONS)
        return 0;
    for (uint32_t action = 0u; action < action_count; ++action)
    {
        if (!isfinite(probabilities[action]) ||
            probabilities[action] < 0.0 || probabilities[action] > 1.0)
            return 0;
        sum += probabilities[action];
    }
    return isfinite(sum) && fabs(sum - 1.0) <= 1e-8;
}

pe_strategy_rule_status_v1_t pe_strategy_rules_resolve_policy_v1(
    const pe_strategy_rule_result_v1_t *rules,
    const pe_strategy_context_v1_t *context,
    const pe_hand_features_t *features,
    const double *source_action_probabilities,
    pe_strategy_rule_fallback_v1_t fallback,
    double *out_action_probabilities,
    size_t action_capacity,
    uint8_t *out_rule_applied,
    size_t *out_overlaps,
    uint8_t *out_conflict)
{
    double resolved[PE_HF_MAX_ACTIONS] = {0.0};
    int32_t action = -1;
    size_t overlaps = 0u;
    uint8_t conflict = 0u;
    uint8_t rule_applied = 0u;
    pe_strategy_rule_status_v1_t status;

    if (!rules || !context || !features || !out_action_probabilities ||
        fallback < PE_STRATEGY_RULE_FALLBACK_ABSTAIN ||
        fallback > PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY ||
        rules->action_count == 0u ||
        rules->action_count > PE_HF_MAX_ACTIONS ||
        (rules->mode != PE_STRATEGY_RULE_MIXED_DISTRIBUTION &&
         rules->mode != PE_STRATEGY_RULE_DOMINANT_ACTION) ||
        rules->candidate_count > rules->candidate_capacity ||
        (rules->candidate_count && !rules->candidates) ||
        action_capacity < rules->action_count)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;

    status = pe_strategy_rules_apply_v1(
        rules, context, features, resolved, PE_HF_MAX_ACTIONS, &action,
        &overlaps, &conflict);
    if (status != PE_STRATEGY_RULE_OK)
        return status;

    for (size_t i = 0u; i < rules->candidate_count; ++i)
        if (rules->candidates[i].qualifies &&
            pe_hf_key_matches(features,
                              rules->candidates[i].predicate_key))
        {
            rule_applied = 1u;
            break;
        }
    if (rule_applied)
    {
        if (!rule_valid_probability_vector(resolved, rules->action_count))
            return PE_STRATEGY_RULE_ERR_INVALID_ROW;
    }
    else if (fallback == PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY)
    {
        if (!rule_valid_probability_vector(source_action_probabilities,
                                           rules->action_count))
            return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
        for (uint32_t i = 0u; i < rules->action_count; ++i)
            resolved[i] = source_action_probabilities[i];
    }
    else
        return PE_STRATEGY_RULE_ERR_UNRESOLVED;

    for (uint32_t i = 0u; i < rules->action_count; ++i)
        out_action_probabilities[i] = resolved[i];
    if (out_rule_applied)
        *out_rule_applied = rule_applied;
    if (out_overlaps)
        *out_overlaps = overlaps;
    if (out_conflict)
        *out_conflict = conflict;
    return PE_STRATEGY_RULE_OK;
}

pe_strategy_rule_status_v1_t pe_strategy_rules_evaluate_source_v1(
    const pe_strategy_rule_source_v1_t *source,
    const pe_strategy_rule_result_v1_t *rules,
    pe_strategy_rule_evaluation_v1_t *out_evaluation)
{
    pe_strategy_rule_evaluation_v1_t evaluation;
    pe_strategy_rule_row_v1_t *batch = NULL;
    pe_hf_board_t board;
    uint64_t offset = 0u;
    pe_strategy_rule_status_v1_t status = PE_STRATEGY_RULE_OK;

    if (!out_evaluation)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    memset(&evaluation, 0, sizeof(evaluation));
    *out_evaluation = evaluation;
    if (!source || !rules || source->version != PE_STRATEGY_RULES_VERSION_1 ||
        rules->version != PE_STRATEGY_RULES_VERSION_1 || !rules->complete ||
        (rules->candidate_count && !rules->candidates) ||
        rules->candidate_count > rules->candidate_capacity ||
        rules->action_count == 0u ||
        rules->action_count > PE_HF_MAX_ACTIONS ||
        rules->mode < PE_STRATEGY_RULE_MIXED_DISTRIBUTION ||
        rules->mode > PE_STRATEGY_RULE_DOMINANT_ACTION ||
        !source->context || !source->read_batch ||
        !pe_strategy_context_v1_is_complete(source->context) ||
        source->row_count > PE_STRATEGY_ANALYSIS_MAX_ROWS ||
        source->batch_rows == 0u ||
        source->batch_rows > PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS ||
        source->action_count == 0u ||
        source->action_count > PE_HF_MAX_ACTIONS ||
        source->action_count != rules->action_count ||
        source->context->legal_action_count != source->action_count ||
        source->hand_card_count < PE_HF_MIN_HOLE ||
        source->hand_card_count > PE_HF_MAX_HOLE ||
        pe_strategy_context_v1_compare(&rules->context, source->context,
                                       NULL) !=
            PE_STRATEGY_CONTEXT_EXACT_MATCH)
        return PE_STRATEGY_RULE_ERR_CONTEXT;
    if (source->ev_kind > PE_STRATEGY_EV_BEST_RESPONSE ||
        (source->ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION &&
         !rule_valid_sha256(source->ev_provenance_hash)))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    if (pe_hf_board_prepare((mask_t)source->context->board_mask, &board) !=
        PE_SOLVER_OK)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    if (source->batch_rows > SIZE_MAX / sizeof(*batch))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;

    evaluation.version = PE_STRATEGY_RULES_VERSION_1;
    evaluation.action_count = source->action_count;
    evaluation.rows_expected = source->row_count;
    batch = (pe_strategy_rule_row_v1_t *)malloc(
        source->batch_rows * sizeof(*batch));
    if (!batch)
        return PE_STRATEGY_RULE_ERR_BUDGET;

    while (offset < source->row_count)
    {
        size_t count = 0u;
        if (source->read_batch(source->user_data, offset, batch,
                               source->batch_rows, &count) != 0 ||
            count == 0u || count > source->batch_rows ||
            count > source->row_count - offset)
        {
            status = PE_STRATEGY_RULE_ERR_READ;
            break;
        }
        for (size_t r = 0u; r < count; ++r)
        {
            pe_hand_features_t features;
            double predicted[PE_HF_MAX_ACTIONS] = {0.0};
            double probability_sum = 0.0, predicted_sum = 0.0;
            double row_tv = 0.0;
            double row_best_ev = -INFINITY, row_rule_ev = 0.0;
            double row_source_ev = 0.0;
            int32_t action = -1;
            size_t overlaps = 0u;
            uint8_t conflict = 0u;
            if (!batch[r].action_probabilities ||
                !isfinite(batch[r].reach_weight) ||
                batch[r].reach_weight < 0.0 ||
                (batch[r].conditional_action_ev &&
                 source->ev_kind != PE_STRATEGY_EV_CONDITIONAL_ACTION) ||
                pe_hand_features_compute(&board, batch[r].hand, &features) !=
                    PE_SOLVER_OK ||
                features.hole_count != source->hand_card_count)
            {
                status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                break;
            }
            for (uint32_t a = 0u; a < source->action_count; ++a)
            {
                double probability = batch[r].action_probabilities[a];
                if (!isfinite(probability) || probability < 0.0 ||
                    probability > 1.0 ||
                    (batch[r].conditional_action_ev &&
                     !isfinite(batch[r].conditional_action_ev[a])))
                {
                    status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                    break;
                }
                probability_sum += probability;
            }
            if (status != PE_STRATEGY_RULE_OK)
                break;
            if (!isfinite(probability_sum) ||
                fabs(probability_sum - 1.0) > 1e-8)
            {
                status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                break;
            }
            status = pe_strategy_rules_apply_v1(
                rules, source->context, &features, predicted,
                PE_HF_MAX_ACTIONS, &action, &overlaps, &conflict);
            if (status != PE_STRATEGY_RULE_OK)
                break;
            for (uint32_t a = 0u; a < source->action_count; ++a)
            {
                if (!isfinite(predicted[a]) || predicted[a] < 0.0 ||
                    predicted[a] > 1.0)
                {
                    status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                    break;
                }
                predicted_sum += predicted[a];
                row_tv += fabs(batch[r].action_probabilities[a] -
                               predicted[a]);
            }
            if (status != PE_STRATEGY_RULE_OK)
                break;
            if (!isfinite(predicted_sum) ||
                (predicted_sum > 1e-12 && fabs(predicted_sum - 1.0) > 1e-8))
            {
                status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                break;
            }
            if (batch[r].conditional_action_ev && predicted_sum > 1e-12)
            {
                for (uint32_t a = 0u; a < source->action_count; ++a)
                {
                    double ev = batch[r].conditional_action_ev[a];
                    if (ev > row_best_ev)
                        row_best_ev = ev;
                    row_rule_ev += predicted[a] * ev;
                    row_source_ev += batch[r].action_probabilities[a] * ev;
                }
                if (!isfinite(row_best_ev) || !isfinite(row_rule_ev) ||
                    !isfinite(row_source_ev))
                {
                    status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                    break;
                }
                if (row_rule_ev > row_best_ev + 1e-10)
                {
                    status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                    break;
                }
                evaluation.conditional_ev_rule_rows++;
                evaluation.conditional_ev_rule_reach_weight +=
                    batch[r].reach_weight;
                evaluation.conditional_ev_rule_loss_weighted +=
                    batch[r].reach_weight * (row_best_ev - row_rule_ev);
                evaluation.conditional_ev_source_delta_weighted +=
                    batch[r].reach_weight * (row_rule_ev - row_source_ev);
                if (!isfinite(evaluation.conditional_ev_rule_reach_weight) ||
                    !isfinite(evaluation.conditional_ev_rule_loss_weighted) ||
                    !isfinite(evaluation.conditional_ev_source_delta_weighted))
                {
                    status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                    break;
                }
            }

            evaluation.rows_read++;
            evaluation.total_reach_weight += batch[r].reach_weight;
            if (batch[r].conditional_action_ev)
            {
                evaluation.rows_with_conditional_ev++;
                evaluation.conditional_ev_reach_weight +=
                    batch[r].reach_weight;
            }
            if (overlaps > 0u)
            {
                evaluation.rows_with_overlap++;
                if (overlaps > UINT64_MAX - evaluation.overlap_matches)
                {
                    status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                    break;
                }
                evaluation.overlap_matches += overlaps;
            }
            if (status != PE_STRATEGY_RULE_OK)
                break;
            if (batch[r].reach_weight > 0.0)
                evaluation.rows_positive_reach++;
            if (conflict)
                evaluation.rows_with_conflict++;
            if (predicted_sum <= 1e-12)
            {
                evaluation.rows_abstained++;
                evaluation.abstained_reach_weight += batch[r].reach_weight;
            }
            else
            {
                evaluation.rows_covered++;
                if (batch[r].reach_weight > 0.0)
                    evaluation.rows_positive_reach_covered++;
                evaluation.covered_reach_weight += batch[r].reach_weight;
                for (uint32_t a = 0u; a < source->action_count; ++a)
                {
                    evaluation.actions[a].covered_source_action_mass +=
                        batch[r].reach_weight *
                        batch[r].action_probabilities[a];
                    evaluation.actions[a].predicted_action_mass +=
                        batch[r].reach_weight * predicted[a];
                    evaluation.actions[a].matched_action_mass +=
                        batch[r].reach_weight *
                        fmin(batch[r].action_probabilities[a], predicted[a]);
                }
                row_tv *= 0.5;
                evaluation.covered_weighted_total_variation +=
                    batch[r].reach_weight * row_tv;
            }
            for (uint32_t a = 0u; a < source->action_count; ++a)
            {
                evaluation.actions[a].source_action_mass +=
                    batch[r].reach_weight * batch[r].action_probabilities[a];
                if (predicted_sum <= 1e-12)
                    evaluation.actions[a].uncovered_source_action_mass +=
                        batch[r].reach_weight *
                        batch[r].action_probabilities[a];
                evaluation.source_action_mass_covered[a] =
                    evaluation.actions[a].covered_source_action_mass;
                if (!isfinite(evaluation.actions[a].source_action_mass) ||
                    !isfinite(evaluation.actions[a].predicted_action_mass) ||
                    !isfinite(evaluation.actions[a].matched_action_mass) ||
                    !isfinite(
                        evaluation.actions[a].covered_source_action_mass) ||
                    !isfinite(
                        evaluation.actions[a].uncovered_source_action_mass))
                {
                    status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                    break;
                }
            }
            if (status != PE_STRATEGY_RULE_OK)
                break;

            if (!isfinite(evaluation.total_reach_weight) ||
                !isfinite(evaluation.covered_reach_weight) ||
                !isfinite(evaluation.abstained_reach_weight) ||
                !isfinite(evaluation.conditional_ev_reach_weight) ||
            !isfinite(evaluation.conditional_ev_rule_reach_weight) ||
                !isfinite(evaluation.covered_weighted_total_variation))
            {
                status = PE_STRATEGY_RULE_ERR_INVALID_ROW;
                break;
            }
        }
        if (status != PE_STRATEGY_RULE_OK)
            break;
        offset += count;
    }
    free(batch);

    for (uint32_t a = 0u; a < source->action_count; ++a)
    {
        pe_strategy_rule_action_metrics_v1_t *metrics =
            &evaluation.actions[a];
        metrics->omitted_source_mass = metrics->source_action_mass -
                                       metrics->matched_action_mass;
        if (metrics->omitted_source_mass < 0.0 &&
            metrics->omitted_source_mass > -1e-12)
            metrics->omitted_source_mass = 0.0;
        if (metrics->predicted_action_mass > 0.0)
        {
            metrics->precision = metrics->matched_action_mass /
                                 metrics->predicted_action_mass;
            metrics->precision_defined = 1u;
        }
        if (metrics->source_action_mass > 0.0)
        {
            metrics->recall = metrics->matched_action_mass /
                              metrics->source_action_mass;
            metrics->recall_defined = 1u;
        }
    }
    if (evaluation.covered_reach_weight > 0.0)
    {
        evaluation.covered_weighted_total_variation /=
            evaluation.covered_reach_weight;
        evaluation.total_variation_defined = 1u;
    }
    evaluation.conditional_ev_rule_metrics_defined =
        (uint8_t)(evaluation.conditional_ev_rule_reach_weight > 0.0);
    evaluation.complete = (uint8_t)(status == PE_STRATEGY_RULE_OK &&
                                    evaluation.rows_read == source->row_count);
    *out_evaluation = evaluation;
    return status;
}

pe_strategy_rule_status_v1_t pe_strategy_rules_summarize_fallback_v1(
    const pe_strategy_rule_evaluation_v1_t *rule_evaluation,
    pe_strategy_rule_fallback_v1_t fallback,
    pe_strategy_rule_fallback_summary_v1_t *out_summary)
{
    pe_strategy_rule_fallback_summary_v1_t summary;
    uint64_t expected_rows;
    double expected_weight;
    double tv_weighted_sum = 0.0;

    if (!out_summary)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    memset(&summary, 0, sizeof(summary));
    *out_summary = summary;
    if (!rule_evaluation || !rule_evaluation->complete ||
        rule_evaluation->version != PE_STRATEGY_RULES_VERSION_1 ||
        (fallback != PE_STRATEGY_RULE_FALLBACK_ABSTAIN &&
         fallback != PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY) ||
        rule_evaluation->rows_covered > UINT64_MAX -
                                             rule_evaluation->rows_abstained ||
        !isfinite(rule_evaluation->total_reach_weight) ||
        !isfinite(rule_evaluation->covered_reach_weight) ||
        !isfinite(rule_evaluation->abstained_reach_weight) ||
        rule_evaluation->total_reach_weight < 0.0 ||
        rule_evaluation->covered_reach_weight < 0.0 ||
        rule_evaluation->abstained_reach_weight < 0.0 ||
        (rule_evaluation->covered_reach_weight > 0.0 &&
         !rule_evaluation->total_variation_defined) ||
        !isfinite(rule_evaluation->covered_weighted_total_variation) ||
        rule_evaluation->covered_weighted_total_variation < 0.0)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;

    expected_rows = rule_evaluation->rows_covered +
                    rule_evaluation->rows_abstained;
    expected_weight = rule_evaluation->covered_reach_weight +
                      rule_evaluation->abstained_reach_weight;
    if (expected_rows != rule_evaluation->rows_read ||
        rule_evaluation->rows_read != rule_evaluation->rows_expected ||
        !isfinite(expected_weight) ||
        fabs(expected_weight - rule_evaluation->total_reach_weight) >
            1e-9 * fmax(1.0, rule_evaluation->total_reach_weight))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;

    summary.version = PE_STRATEGY_RULES_VERSION_1;
    summary.fallback = fallback;
    summary.rows_fallback = fallback ==
            PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY
        ? rule_evaluation->rows_abstained : 0u;
    summary.fallback_reach_weight = fallback ==
            PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY
        ? rule_evaluation->abstained_reach_weight : 0.0;
    summary.rows_resolved = rule_evaluation->rows_covered +
                            summary.rows_fallback;
    summary.resolved_reach_weight = rule_evaluation->covered_reach_weight +
                                    summary.fallback_reach_weight;
    summary.complete = (uint8_t)(fallback ==
            PE_STRATEGY_RULE_FALLBACK_SOURCE_POLICY ||
        rule_evaluation->rows_abstained == 0u);

    if (rule_evaluation->covered_reach_weight > 0.0)
        tv_weighted_sum =
            rule_evaluation->covered_weighted_total_variation *
            rule_evaluation->covered_reach_weight;
    if (!isfinite(tv_weighted_sum))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    if (summary.resolved_reach_weight > 0.0)
    {
        summary.resolved_weighted_total_variation =
            tv_weighted_sum / summary.resolved_reach_weight;
        summary.total_variation_defined = 1u;
    }
    *out_summary = summary;
    return PE_STRATEGY_RULE_OK;
}
