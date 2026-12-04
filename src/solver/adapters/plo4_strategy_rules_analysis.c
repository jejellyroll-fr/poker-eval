/* PLO4 streamed profile adapter for independent heuristic-rule evaluation. */

#include <poker_eval/solver/pe_plo4_strategy_rules_analysis.h>

#include <math.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    const pe_strategy_rule_row_v1_t *rows;
    size_t count;
} one_batch_source_t;

static int read_one_batch(void *user, uint64_t offset,
                          pe_strategy_rule_row_v1_t *rows, size_t capacity,
                          size_t *out_count)
{
    const one_batch_source_t *source = (const one_batch_source_t *)user;
    if (!source || !rows || !out_count || offset != 0u ||
        capacity < source->count ||
        (source->count > 0u && !source->rows))
        return -1;
    for (size_t i = 0u; i < source->count; ++i)
        rows[i] = source->rows[i];
    *out_count = source->count;
    return 0;
}

static int add_u64(uint64_t *total, uint64_t value)
{
    if (UINT64_MAX - *total < value)
        return -1;
    *total += value;
    return 0;
}

static int add_finite(double *total, double value)
{
    double next = *total + value;
    if (!isfinite(value) || !isfinite(next))
        return -1;
    *total = next;
    return 0;
}

static int valid_sha256_reference(const char *text)
{
    static const char prefix[] = "sha256:";
    if (!text || strnlen(text, PE_STRATEGY_CONTEXT_HASH_BYTES) != 71u ||
        memcmp(text, prefix, sizeof(prefix) - 1u) != 0)
        return 0;
    for (size_t i = sizeof(prefix) - 1u; i < 71u; ++i)
    {
        char ch = text[i];
        if (!((ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f') ||
              (ch >= 'A' && ch <= 'F')))
            return 0;
    }
    return text[71] == '\0';
}

static int copy_sha256_reference(char *destination, size_t destination_size,
                                 const char *source)
{
    size_t length = 0u;
    if (!destination || destination_size == 0u ||
        !valid_sha256_reference(source))
        return -1;
    while (length < PE_STRATEGY_CONTEXT_HASH_BYTES && source[length] != '\0')
        ++length;
    if (length >= destination_size)
        return -1;
    for (size_t i = 0u; i <= length; ++i)
        destination[i] = source[i];
    return 0;
}

static int valid_rule_result(const pe_strategy_rule_result_v1_t *rules,
                             uint64_t rows_expected)
{
    return rules && rules->version == PE_STRATEGY_RULES_VERSION_1 &&
           rules->complete && !rules->budget_exhausted &&
           (!rules->candidate_count || rules->candidates) &&
           rules->candidate_count <= rules->candidate_capacity &&
           rules->action_count > 0u &&
           rules->action_count <= PE_HF_MAX_ACTIONS &&
           rules->rows_expected == rows_expected &&
           rows_expected > 0u &&
           rows_expected <= PE_STRATEGY_ANALYSIS_MAX_ROWS &&
           pe_strategy_context_v1_is_complete(&rules->context);
}

pe_strategy_rule_status_v1_t pe_plo4_strategy_rules_analysis_init_v1(
    pe_plo4_strategy_rules_analysis_adapter_v1_t *adapter,
    const pe_plo4_strategy_rules_analysis_options_v1_t *options)
{
    if (!adapter || !options ||
        options->version != PE_PLO4_STRATEGY_RULES_ANALYSIS_VERSION_1)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    memset(adapter, 0, sizeof(*adapter));
    for (uint32_t key = 0u; key < PE_PLO4_CERT_INFOSET_COUNT; ++key)
    {
        const pe_strategy_rule_result_v1_t *rules = options->rules[key];
        uint64_t expected = options->rows_expected[key];
        if (!valid_rule_result(rules, expected) ||
            rules->action_count != rules->context.legal_action_count ||
            (rules->ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION &&
             !valid_sha256_reference(rules->ev_provenance_hash)))
        {
            memset(adapter, 0, sizeof(*adapter));
            return expected > PE_STRATEGY_ANALYSIS_MAX_ROWS
                ? PE_STRATEGY_RULE_ERR_BUDGET
                : PE_STRATEGY_RULE_ERR_INVALID_INPUT;
        }
        for (uint32_t previous = 0u; previous < key; ++previous)
            if (pe_strategy_context_v1_compare(
                    &adapter->rules[previous]->context, &rules->context,
                    NULL) == PE_STRATEGY_CONTEXT_EXACT_MATCH)
            {
                memset(adapter, 0, sizeof(*adapter));
                return PE_STRATEGY_RULE_ERR_CONTEXT;
            }
        adapter->rules[key] = rules;
        adapter->rows_expected[key] = expected;
        adapter->evaluations[key].version = PE_STRATEGY_RULES_VERSION_1;
        adapter->evaluations[key].action_count = rules->action_count;
        adapter->evaluations[key].rows_expected = expected;
    }
    adapter->version = PE_PLO4_STRATEGY_RULES_ANALYSIS_VERSION_1;
    return PE_STRATEGY_RULE_OK;
}

static int merge_evaluation(
    pe_strategy_rule_evaluation_v1_t *target, double *target_tv_weighted,
    const pe_strategy_rule_evaluation_v1_t *part, uint32_t action_count)
{
    pe_strategy_rule_evaluation_v1_t next = *target;
    double tv_weighted = *target_tv_weighted;
    double part_tv_weighted = part->covered_weighted_total_variation *
                              part->covered_reach_weight;
    if (!isfinite(part_tv_weighted) ||
        add_u64(&next.rows_read, part->rows_read) != 0 ||
        add_u64(&next.rows_covered, part->rows_covered) != 0 ||
        add_u64(&next.rows_abstained, part->rows_abstained) != 0 ||
        add_u64(&next.rows_positive_reach, part->rows_positive_reach) != 0 ||
        add_u64(&next.rows_positive_reach_covered,
                part->rows_positive_reach_covered) != 0 ||
        add_u64(&next.rows_with_overlap, part->rows_with_overlap) != 0 ||
        add_u64(&next.overlap_matches, part->overlap_matches) != 0 ||
        add_u64(&next.rows_with_conflict, part->rows_with_conflict) != 0 ||
        add_u64(&next.rows_with_conditional_ev,
                part->rows_with_conditional_ev) != 0 ||
        add_u64(&next.conditional_ev_rule_rows,
                part->conditional_ev_rule_rows) != 0 ||
        add_finite(&next.total_reach_weight, part->total_reach_weight) != 0 ||
        add_finite(&next.covered_reach_weight,
                   part->covered_reach_weight) != 0 ||
        add_finite(&next.abstained_reach_weight,
                   part->abstained_reach_weight) != 0 ||
        add_finite(&next.conditional_ev_reach_weight,
                   part->conditional_ev_reach_weight) != 0 ||
        add_finite(&next.conditional_ev_rule_reach_weight,
                   part->conditional_ev_rule_reach_weight) != 0 ||
        add_finite(&next.conditional_ev_rule_loss_weighted,
                   part->conditional_ev_rule_loss_weighted) != 0 ||
        add_finite(&next.conditional_ev_source_delta_weighted,
                   part->conditional_ev_source_delta_weighted) != 0 ||
        add_finite(&tv_weighted, part_tv_weighted) != 0)
        return -1;
    for (uint32_t action = 0u; action < action_count; ++action)
    {
        pe_strategy_rule_action_metrics_v1_t *dst = &next.actions[action];
        const pe_strategy_rule_action_metrics_v1_t *src =
            &part->actions[action];
        if (add_finite(&next.source_action_mass_covered[action],
                       part->source_action_mass_covered[action]) != 0 ||
            add_finite(&dst->source_action_mass, src->source_action_mass) != 0 ||
            add_finite(&dst->predicted_action_mass,
                       src->predicted_action_mass) != 0 ||
            add_finite(&dst->matched_action_mass,
                       src->matched_action_mass) != 0 ||
            add_finite(&dst->omitted_source_mass, src->omitted_source_mass) != 0 ||
            add_finite(&dst->uncovered_source_action_mass,
                       src->uncovered_source_action_mass) != 0 ||
            add_finite(&dst->covered_source_action_mass,
                       src->covered_source_action_mass) != 0)
            return -1;
    }
    next.conditional_ev_rule_metrics_defined =
        (uint8_t)(next.conditional_ev_rule_reach_weight > 0.0);
    next.total_variation_defined = (uint8_t)(next.covered_reach_weight > 0.0);
    next.covered_weighted_total_variation =
        next.total_variation_defined
            ? tv_weighted / next.covered_reach_weight
            : 0.0;
    next.complete = 0u;
    if (!isfinite(next.covered_weighted_total_variation))
        return -1;
    *target = next;
    *target_tv_weighted = tv_weighted;
    return 0;
}

int pe_plo4_strategy_rules_analysis_on_batch_v1(
    void *user, const pe_strategy_context_v1_t *context,
    const pe_strategy_action_vocabulary_t *actions,
    pe_strategy_hand_mapping_v1_t hand_mapping,
    pe_strategy_weight_kind_v1_t weight_kind,
    pe_strategy_ev_kind_v1_t ev_kind,
    const char *hand_mapping_hash,
    const char *weight_provenance_hash,
    const char *ev_provenance_hash,
    const char *uncertainty_provenance_hash,
    const pe_strategy_analysis_row_v1_t *rows, size_t row_count)
{
    pe_plo4_strategy_rules_analysis_adapter_v1_t *adapter =
        (pe_plo4_strategy_rules_analysis_adapter_v1_t *)user;
    pe_strategy_rule_evaluation_v1_t *current;
    const pe_strategy_rule_result_v1_t *rules;
    pe_strategy_rule_row_v1_t *rule_rows = NULL;
    pe_strategy_rule_evaluation_v1_t *partial = NULL;
    pe_strategy_rule_source_v1_t source;
    one_batch_source_t batch;
    char hand_mapping_hash_copy[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char weight_provenance_hash_copy[PE_STRATEGY_CONTEXT_HASH_BYTES];
    char uncertainty_provenance_hash_copy[PE_STRATEGY_CONTEXT_HASH_BYTES];
    size_t key;
    int status = -1;

    (void)uncertainty_provenance_hash;
    if (!adapter || adapter->version !=
                        PE_PLO4_STRATEGY_RULES_ANALYSIS_VERSION_1 ||
        !context || !actions || !rows || row_count == 0u ||
        row_count > PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS ||
        hand_mapping != PE_STRATEGY_HAND_MAPPING_CONCRETE_MASK ||
        weight_kind != PE_STRATEGY_WEIGHT_REALIZATION_REACH ||
        !valid_sha256_reference(hand_mapping_hash) ||
        !valid_sha256_reference(weight_provenance_hash) ||
        (uncertainty_provenance_hash && uncertainty_provenance_hash[0] &&
         !valid_sha256_reference(uncertainty_provenance_hash)) ||
        (ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION &&
         !valid_sha256_reference(ev_provenance_hash)) ||
        ev_kind < PE_STRATEGY_EV_UNKNOWN ||
        ev_kind > PE_STRATEGY_EV_BEST_RESPONSE)
        return -1;

    for (key = 0u; key < PE_PLO4_CERT_INFOSET_COUNT; ++key)
        if (pe_strategy_context_v1_compare(
                &adapter->rules[key]->context, context, NULL) ==
            PE_STRATEGY_CONTEXT_EXACT_MATCH)
            break;
    if (key == PE_PLO4_CERT_INFOSET_COUNT)
        return -1;

    rules = adapter->rules[key];
    current = &adapter->evaluations[key];
    if (actions->count != rules->action_count || ev_kind != rules->ev_kind ||
        adapter->next_ordinal[key] > adapter->rows_expected[key] ||
        row_count > adapter->rows_expected[key] -
                        adapter->next_ordinal[key] ||
        current->rows_read != adapter->next_ordinal[key] ||
        (ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION &&
         strcmp(ev_provenance_hash, rules->ev_provenance_hash) != 0) ||
        (ev_kind != PE_STRATEGY_EV_CONDITIONAL_ACTION && ev_provenance_hash &&
         ev_provenance_hash[0]))
        return -1;
    if (adapter->provenance_bound &&
        (strcmp(adapter->hand_mapping_hash, hand_mapping_hash) != 0 ||
         strcmp(adapter->weight_provenance_hash,
                weight_provenance_hash) != 0 ||
         strcmp(adapter->uncertainty_provenance_hash,
                uncertainty_provenance_hash &&
                        uncertainty_provenance_hash[0]
                    ? uncertainty_provenance_hash : "") != 0))
        return -1;
    if (!adapter->provenance_bound)
    {
        if (copy_sha256_reference(hand_mapping_hash_copy,
                                  sizeof(hand_mapping_hash_copy),
                                  hand_mapping_hash) != 0 ||
            copy_sha256_reference(weight_provenance_hash_copy,
                                  sizeof(weight_provenance_hash_copy),
                                  weight_provenance_hash) != 0)
            return -1;
        uncertainty_provenance_hash_copy[0] = '\0';
        if (uncertainty_provenance_hash && uncertainty_provenance_hash[0] &&
            copy_sha256_reference(
                uncertainty_provenance_hash_copy,
                sizeof(uncertainty_provenance_hash_copy),
                uncertainty_provenance_hash) != 0)
            return -1;
    }

    rule_rows = (pe_strategy_rule_row_v1_t *)calloc(row_count,
                                                     sizeof(*rule_rows));
    partial = (pe_strategy_rule_evaluation_v1_t *)calloc(1u,
                                                         sizeof(*partial));
    if (!rule_rows || !partial)
        goto cleanup;
    for (size_t i = 0u; i < row_count; ++i)
    {
        if (rows[i].ordinal != adapter->next_ordinal[key] + i ||
            rows[i].hand_id == 0u || rows[i].action_ev_standard_error)
            goto cleanup;
        rule_rows[i].hand = (mask_t)rows[i].hand_id;
        rule_rows[i].reach_weight = rows[i].reach_weight;
        rule_rows[i].action_probabilities = rows[i].action_probabilities;
        rule_rows[i].conditional_action_ev = rows[i].conditional_action_ev;
    }

    memset(&source, 0, sizeof(source));
    source.version = PE_STRATEGY_RULES_VERSION_1;
    source.context = context;
    source.hand_card_count = 4u;
    source.action_count = actions->count;
    source.feature_dimensions = rules->feature_dimensions;
    source.ev_kind = ev_kind;
    if (ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION)
    {
        if (copy_sha256_reference(source.ev_provenance_hash,
                                  sizeof(source.ev_provenance_hash),
                                  rules->ev_provenance_hash) != 0)
            goto cleanup;
    }
    source.row_count = row_count;
    source.batch_rows = row_count;
    source.read_batch = read_one_batch;
    batch.rows = rule_rows;
    batch.count = row_count;
    source.user_data = &batch;

    if (pe_strategy_rules_evaluate_source_v1(&source, rules, partial) !=
            PE_STRATEGY_RULE_OK ||
        !partial->complete || partial->rows_read != row_count ||
        merge_evaluation(current, &adapter->covered_tv_reach_weighted_sum[key],
                         partial, actions->count) != 0)
        goto cleanup;
    adapter->next_ordinal[key] += row_count;
    if (!adapter->provenance_bound)
    {
        for (size_t i = 0u; i < sizeof(adapter->hand_mapping_hash); ++i)
        {
            adapter->hand_mapping_hash[i] = hand_mapping_hash_copy[i];
            adapter->weight_provenance_hash[i] =
                weight_provenance_hash_copy[i];
            adapter->uncertainty_provenance_hash[i] =
                uncertainty_provenance_hash_copy[i];
        }
        adapter->provenance_bound = 1u;
    }
    status = 0;

cleanup:
    free(partial);
    free(rule_rows);
    return status;
}

pe_strategy_rule_status_v1_t pe_plo4_strategy_rules_analysis_finish_v1(
    const pe_plo4_strategy_rules_analysis_adapter_v1_t *adapter,
    pe_strategy_rule_evaluation_v1_t out_evaluations[
        PE_PLO4_CERT_INFOSET_COUNT])
{
    if (!out_evaluations)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    memset(out_evaluations, 0,
           PE_PLO4_CERT_INFOSET_COUNT * sizeof(*out_evaluations));
    if (!adapter || adapter->version !=
                        PE_PLO4_STRATEGY_RULES_ANALYSIS_VERSION_1)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    for (size_t key = 0u; key < PE_PLO4_CERT_INFOSET_COUNT; ++key)
    {
        const pe_strategy_rule_evaluation_v1_t *current =
            &adapter->evaluations[key];
        if (adapter->next_ordinal[key] != adapter->rows_expected[key] ||
            current->rows_read != adapter->rows_expected[key])
            return PE_STRATEGY_RULE_ERR_UNRESOLVED;
    }

    for (size_t key = 0u; key < PE_PLO4_CERT_INFOSET_COUNT; ++key)
    {
        pe_strategy_rule_evaluation_v1_t result = adapter->evaluations[key];
        for (uint32_t action = 0u; action < result.action_count; ++action)
        {
            pe_strategy_rule_action_metrics_v1_t *metrics =
                &result.actions[action];
            metrics->omitted_source_mass = metrics->source_action_mass -
                                           metrics->matched_action_mass;
            if (metrics->omitted_source_mass < 0.0 &&
                metrics->omitted_source_mass > -1e-12)
                metrics->omitted_source_mass = 0.0;
            if (!isfinite(metrics->omitted_source_mass))
                return PE_STRATEGY_RULE_ERR_INVALID_ROW;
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
        result.complete = 1u;
        out_evaluations[key] = result;
    }
    return PE_STRATEGY_RULE_OK;
}
