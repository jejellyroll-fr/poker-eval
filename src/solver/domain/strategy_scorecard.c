#include <poker_eval/solver/pe_strategy_scorecard.h>

#include <math.h>
#include <stdlib.h>
#include <string.h>

#define SCORECARD_MAX_POINTS 1000
#define SCORECARD_MAX_THRESHOLD_SPAN 20001

typedef struct scorecard_search_t {
    const pe_strategy_rule_source_v1_t *source;
    const pe_strategy_scorecard_options_v1_t *options;
    uint64_t keys[PE_STRATEGY_SCORECARD_MAX_PREDICATES];
    int32_t points[PE_STRATEGY_SCORECARD_MAX_PREDICATES];
    pe_strategy_rule_row_v1_t *batch;
    pe_hf_board_t board;
    pe_strategy_scorecard_v1_t best;
    uint64_t states;
    uint8_t have_best;
    uint8_t budget_exhausted;
    pe_strategy_rule_status_v1_t status;
} scorecard_search_t;

static int scorecard_hex(char value)
{
    return (value >= '0' && value <= '9') ||
           (value >= 'a' && value <= 'f') ||
           (value >= 'A' && value <= 'F');
}

static int scorecard_hash_valid(const char hash[PE_STRATEGY_CONTEXT_HASH_BYTES])
{
    if (!hash || memcmp(hash, "sha256:", 7u) != 0 || hash[71] != '\0')
        return 0;
    for (size_t i = 7u; i < 71u; ++i)
        if (!scorecard_hex(hash[i]))
            return 0;
    return 1;
}

static int scorecard_predicate_order(const void *left, const void *right)
{
    const uint64_t a = *(const uint64_t *)left;
    const uint64_t b = *(const uint64_t *)right;
    return a < b ? -1 : a > b ? 1 : 0;
}

static int scorecard_validate(
    const pe_strategy_rule_source_v1_t *source,
    const pe_strategy_scorecard_options_v1_t *options)
{
    if (!source || !options ||
        options->version != PE_STRATEGY_SCORECARD_VERSION_1 ||
        source->version != PE_STRATEGY_RULES_VERSION_1 ||
        !source->context || !source->read_batch ||
        !pe_strategy_context_v1_is_complete(source->context) ||
        source->row_count == 0u ||
        source->row_count > PE_STRATEGY_ANALYSIS_MAX_ROWS ||
        source->batch_rows == 0u ||
        source->batch_rows > PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS ||
        source->hand_card_count != PE_HF_MIN_HOLE ||
        source->context->board_card_count < 3u ||
        source->context->board_card_count > 5u ||
        source->action_count != 2u ||
        source->context->legal_action_count != 2u ||
        (source->feature_dimensions & ~PE_HF_DIM_ALL) != 0u ||
        source->ev_kind != PE_STRATEGY_EV_CONDITIONAL_ACTION ||
        !scorecard_hash_valid(source->ev_provenance_hash) ||
        options->predicate_count > PE_STRATEGY_SCORECARD_MAX_PREDICATES ||
        (options->predicate_count && !options->predicate_keys) ||
        options->max_predicates > options->predicate_count ||
        options->max_abs_points <= 0 ||
        options->max_abs_points > SCORECARD_MAX_POINTS ||
        options->max_total_point_magnitude >
            (uint64_t)options->max_predicates *
                (uint64_t)options->max_abs_points ||
        options->threshold_min > options->threshold_max ||
        (int64_t)options->threshold_max - options->threshold_min + 1 >
            SCORECARD_MAX_THRESHOLD_SPAN ||
        options->low_score_action > 1u ||
        options->high_score_action > 1u ||
        options->low_score_action == options->high_score_action ||
        options->tie_action < -1 || options->tie_action > 1 ||
        options->minimum_ev_support_combos == 0u ||
        !isfinite(options->minimum_ev_support_weight) ||
        options->minimum_ev_support_weight < 0.0 ||
        !isfinite(options->minimum_ev_coverage) ||
        options->minimum_ev_coverage <= 0.0 ||
        options->minimum_ev_coverage > 1.0 ||
        options->max_search_states == 0u ||
        source->batch_rows > SIZE_MAX / sizeof(pe_strategy_rule_row_v1_t))
        return 0;

    {
        pe_hf_board_t board;
        if (pe_hf_board_prepare((mask_t)source->context->board_mask, &board) !=
                PE_SOLVER_OK ||
            board.card_count != source->context->board_card_count)
            return 0;
    }
    return 1;
}

static int scorecard_model_better(const pe_strategy_scorecard_v1_t *candidate,
                                  const pe_strategy_scorecard_v1_t *best)
{
    double scale = fmax(fabs(candidate->mean_local_ev_loss),
                        fabs(best->mean_local_ev_loss));
    double tolerance = 1e-12 * fmax(scale, 1.0);
    if (candidate->mean_local_ev_loss < best->mean_local_ev_loss - tolerance)
        return 1;
    if (candidate->mean_local_ev_loss > best->mean_local_ev_loss + tolerance)
        return 0;
    {
        double coverage_difference = candidate->covered_ev_reach_weight -
                                     best->covered_ev_reach_weight;
        double coverage_tolerance = 1e-12 * fmax(
            fmax(fabs(candidate->covered_ev_reach_weight),
                 fabs(best->covered_ev_reach_weight)), 1.0);
        if (coverage_difference > coverage_tolerance)
            return 1;
        if (coverage_difference < -coverage_tolerance)
            return 0;
    }
    if (candidate->predicate_count != best->predicate_count)
        return candidate->predicate_count < best->predicate_count;
    {
        int64_t candidate_magnitude = 0, best_magnitude = 0;
        for (uint32_t i = 0u; i < candidate->predicate_count; ++i)
            candidate_magnitude += llabs(candidate->predicates[i].points);
        for (uint32_t i = 0u; i < best->predicate_count; ++i)
            best_magnitude += llabs(best->predicates[i].points);
        if (candidate_magnitude != best_magnitude)
            return candidate_magnitude < best_magnitude;
    }
    if (candidate->threshold != best->threshold)
        return candidate->threshold < best->threshold;
    for (uint32_t i = 0u; i < candidate->predicate_count; ++i)
    {
        if (candidate->predicates[i].feature_key !=
            best->predicates[i].feature_key)
            return candidate->predicates[i].feature_key <
                   best->predicates[i].feature_key;
        if (candidate->predicates[i].points != best->predicates[i].points)
            return candidate->predicates[i].points <
                   best->predicates[i].points;
    }
    return 0;
}

static int scorecard_predict(const pe_strategy_scorecard_v1_t *model,
                             const pe_hand_features_t *features)
{
    int64_t score = 0;
    for (uint32_t i = 0u; i < model->predicate_count; ++i)
        if (pe_hf_key_matches(features, model->predicates[i].feature_key))
            score += model->predicates[i].points;
    if (score > model->threshold)
        return (int)model->high_score_action;
    if (score < model->threshold)
        return (int)model->low_score_action;
    return model->tie_action;
}

static pe_strategy_rule_status_v1_t scorecard_evaluate_candidate(
    scorecard_search_t *search, int32_t threshold)
{
    const pe_strategy_rule_source_v1_t *source = search->source;
    pe_strategy_scorecard_v1_t candidate;
    uint64_t offset = 0u;
    double ev_reach = 0.0, covered_reach = 0.0;
    double loss_weighted = 0.0, delta_weighted = 0.0;
    uint64_t rows_with_ev = 0u, rows_without_ev = 0u;
    uint32_t predicate_count = 0u;

    if (search->states >= search->options->max_search_states)
    {
        search->budget_exhausted = 1u;
        return PE_STRATEGY_RULE_ERR_BUDGET;
    }
    search->states++;
    memset(&candidate, 0, sizeof(candidate));
    candidate.version = PE_STRATEGY_SCORECARD_VERSION_1;
    candidate.feature_revision = PE_STRATEGY_SCORECARD_FEATURE_REVISION_1;
    candidate.context = *source->context;
    candidate.feature_dimensions = source->feature_dimensions;
    candidate.action_count = 2u;
    memcpy(candidate.ev_provenance_hash, source->ev_provenance_hash,
           sizeof(candidate.ev_provenance_hash));
    candidate.low_score_action = search->options->low_score_action;
    candidate.high_score_action = search->options->high_score_action;
    candidate.tie_action = search->options->tie_action;
    candidate.threshold = threshold;
    candidate.threshold_min = search->options->threshold_min;
    candidate.threshold_max = search->options->threshold_max;
    candidate.priority = 0u;
    candidate.exception_count = 0u;
    candidate.max_predicates = search->options->max_predicates;
    candidate.max_abs_points = search->options->max_abs_points;
    candidate.max_total_point_magnitude =
        search->options->max_total_point_magnitude;
    candidate.max_search_states = search->options->max_search_states;
    candidate.minimum_ev_support_combos =
        search->options->minimum_ev_support_combos;
    candidate.minimum_ev_support_weight =
        search->options->minimum_ev_support_weight;
    candidate.minimum_ev_coverage = search->options->minimum_ev_coverage;
    candidate.search_states_examined = search->states;

    for (size_t i = 0u; i < search->options->predicate_count; ++i)
    {
        if (search->points[i] == 0)
            continue;
        candidate.predicates[predicate_count].feature_key = search->keys[i];
        candidate.predicates[predicate_count].points = search->points[i];
        predicate_count++;
    }
    candidate.predicate_count = predicate_count;

    while (offset < source->row_count)
    {
        size_t count = 0u;
        if (source->read_batch(source->user_data, offset, search->batch,
                               source->batch_rows, &count) != 0 ||
            count == 0u || count > source->batch_rows ||
            count > source->row_count - offset)
            return PE_STRATEGY_RULE_ERR_READ;
        for (size_t row = 0u; row < count; ++row)
        {
            pe_hand_features_t features;
            const pe_strategy_rule_row_v1_t *item = &search->batch[row];
            if (!item->action_probabilities || !isfinite(item->reach_weight) ||
                item->reach_weight < 0.0 ||
                pe_hand_features_compute(&search->board, item->hand,
                                         &features) != PE_SOLVER_OK ||
                features.hole_count != source->hand_card_count)
                return PE_STRATEGY_RULE_ERR_INVALID_ROW;
            if (!item->conditional_action_ev)
            {
                rows_without_ev++;
                continue;
            }
            {
                double probability_sum = 0.0;
                double best_ev;
                double predicted_ev;
                double source_ev;
                int predicted;
                for (uint32_t action = 0u; action < 2u; ++action)
                {
                    if (!isfinite(item->action_probabilities[action]) ||
                        item->action_probabilities[action] < 0.0 ||
                        item->action_probabilities[action] > 1.0 ||
                        !isfinite(item->conditional_action_ev[action]))
                        return PE_STRATEGY_RULE_ERR_INVALID_ROW;
                    probability_sum += item->action_probabilities[action];
                }
                if (fabs(probability_sum - 1.0) > 1e-8)
                    return PE_STRATEGY_RULE_ERR_INVALID_ROW;
                predicted = scorecard_predict(&candidate, &features);
                ev_reach += item->reach_weight;
                rows_with_ev++;
                if (!isfinite(ev_reach))
                    return PE_STRATEGY_RULE_ERR_INVALID_ROW;
                if (predicted < 0)
                    continue;
                best_ev = fmax(item->conditional_action_ev[0],
                               item->conditional_action_ev[1]);
                predicted_ev = item->conditional_action_ev[predicted];
                source_ev = item->action_probabilities[0] *
                                item->conditional_action_ev[0] +
                            item->action_probabilities[1] *
                                item->conditional_action_ev[1];
                covered_reach += item->reach_weight;
                loss_weighted += item->reach_weight *
                                 (best_ev - predicted_ev);
                delta_weighted += item->reach_weight *
                                  (predicted_ev - source_ev);
                if (!isfinite(covered_reach) || !isfinite(loss_weighted) ||
                    !isfinite(delta_weighted))
                    return PE_STRATEGY_RULE_ERR_INVALID_ROW;
            }
        }
        offset += count;
    }

    candidate.total_ev_reach_weight = ev_reach;
    candidate.covered_ev_reach_weight = covered_reach;
    candidate.rows_with_ev = rows_with_ev;
    candidate.rows_without_ev = rows_without_ev;
    candidate.ev_coverage = ev_reach > 0.0 ? covered_reach / ev_reach : 0.0;
    candidate.mean_local_ev_loss = ev_reach > 0.0
        ? loss_weighted / ev_reach : 0.0;
    candidate.signed_source_delta = ev_reach > 0.0
        ? delta_weighted / ev_reach : 0.0;
    if (rows_with_ev < candidate.minimum_ev_support_combos ||
        ev_reach < candidate.minimum_ev_support_weight ||
        !isfinite(candidate.ev_coverage) ||
        candidate.ev_coverage + 1e-12 < candidate.minimum_ev_coverage)
        return PE_STRATEGY_RULE_OK;

    candidate.complete = 1u;
    candidate.validation_status = 1u;
    if (!search->have_best ||
        scorecard_model_better(&candidate, &search->best))
    {
        search->best = candidate;
        search->have_best = 1u;
    }
    return PE_STRATEGY_RULE_OK;
}

static pe_strategy_rule_status_v1_t scorecard_visit_thresholds(
    scorecard_search_t *search)
{
    for (int64_t threshold = search->options->threshold_min;
         threshold <= search->options->threshold_max; ++threshold)
    {
        pe_strategy_rule_status_v1_t status = scorecard_evaluate_candidate(
            search, (int32_t)threshold);
        if (status != PE_STRATEGY_RULE_OK)
            return status;
    }
    return PE_STRATEGY_RULE_OK;
}

static pe_strategy_rule_status_v1_t scorecard_visit_points(
    scorecard_search_t *search, size_t index, uint32_t used,
    uint64_t magnitude)
{
    int32_t point;
    if (index == search->options->predicate_count)
        return scorecard_visit_thresholds(search);
    for (point = -search->options->max_abs_points;
         point <= search->options->max_abs_points; ++point)
    {
        pe_strategy_rule_status_v1_t status;
        if (point != 0 && used == search->options->max_predicates)
            continue;
        if ((uint64_t)abs(point) >
            search->options->max_total_point_magnitude - magnitude)
            continue;
        search->points[index] = point;
        status = scorecard_visit_points(search, index + 1u,
                                        used + (point != 0),
                                        magnitude + (uint64_t)abs(point));
        if (status != PE_STRATEGY_RULE_OK)
            return status;
    }
    search->points[index] = 0;
    return PE_STRATEGY_RULE_OK;
}

pe_strategy_rule_status_v1_t pe_strategy_scorecard_learn_v1(
    const pe_strategy_rule_source_v1_t *source,
    const pe_strategy_scorecard_options_v1_t *options,
    pe_strategy_scorecard_v1_t *out_scorecard)
{
    scorecard_search_t search;
    pe_strategy_rule_status_v1_t status;
    if (!out_scorecard)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    memset(out_scorecard, 0, sizeof(*out_scorecard));
    if (!scorecard_validate(source, options))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;

    memset(&search, 0, sizeof(search));
    search.source = source;
    search.options = options;
    search.status = PE_STRATEGY_RULE_OK;
    if (options->predicate_count)
    {
        memcpy(search.keys, options->predicate_keys,
               options->predicate_count * sizeof(search.keys[0]));
        qsort(search.keys, options->predicate_count, sizeof(search.keys[0]),
              scorecard_predicate_order);
    }
    for (size_t i = 0u; i < options->predicate_count; ++i)
    {
        uint32_t dims = pe_hf_key_dims(search.keys[i]);
        if (((search.keys[i] >> 48u) & ~((uint64_t)PE_HF_DIM_ALL)) != 0u ||
            dims == 0u || (dims & (dims - 1u)) != 0u ||
            (dims & ~source->feature_dimensions) != 0u ||
            (i > 0u && search.keys[i] == search.keys[i - 1u]))
            return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    }
    if (source->batch_rows > SIZE_MAX / sizeof(*search.batch))
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    search.batch = malloc(source->batch_rows * sizeof(*search.batch));
    if (!search.batch)
        return PE_STRATEGY_RULE_ERR_BUDGET;
    if (pe_hf_board_prepare((mask_t)source->context->board_mask,
                            &search.board) != PE_SOLVER_OK)
    {
        free(search.batch);
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    }

    status = scorecard_visit_points(&search, 0u, 0u, 0u);
    free(search.batch);
    out_scorecard->search_states_examined = search.states;
    out_scorecard->budget_exhausted = search.budget_exhausted;
    if (search.have_best)
    {
        *out_scorecard = search.best;
        out_scorecard->search_states_examined = search.states;
        out_scorecard->budget_exhausted = search.budget_exhausted;
    }
    if (status == PE_STRATEGY_RULE_ERR_BUDGET || search.budget_exhausted)
    {
        if (out_scorecard->version == PE_STRATEGY_SCORECARD_VERSION_1)
        {
            out_scorecard->complete = 0u;
            out_scorecard->validation_status = 0u;
            out_scorecard->budget_exhausted = 1u;
        }
        return PE_STRATEGY_RULE_ERR_BUDGET;
    }
    if (status != PE_STRATEGY_RULE_OK)
        return status;
    if (!search.have_best)
        return PE_STRATEGY_RULE_ERR_UNRESOLVED;
    return PE_STRATEGY_RULE_OK;
}

pe_strategy_rule_status_v1_t pe_strategy_scorecard_apply_v1(
    const pe_strategy_scorecard_v1_t *scorecard,
    const pe_strategy_context_v1_t *context,
    uint32_t feature_revision,
    const pe_hand_features_t *features,
    double *out_action_probabilities,
    size_t action_capacity,
    int32_t *out_action)
{
    int action;
    if (!scorecard || !context || !features || !out_action_probabilities ||
        !out_action || scorecard->version != PE_STRATEGY_SCORECARD_VERSION_1 ||
        !scorecard->complete || !scorecard->validation_status ||
        scorecard->budget_exhausted ||
        feature_revision != scorecard->feature_revision ||
        scorecard->feature_revision !=
            PE_STRATEGY_SCORECARD_FEATURE_REVISION_1 ||
        scorecard->action_count != 2u || action_capacity < 2u ||
        (scorecard->feature_dimensions & ~PE_HF_DIM_ALL) != 0u ||
        scorecard->predicate_count > PE_STRATEGY_SCORECARD_MAX_PREDICATES ||
        scorecard->max_predicates > PE_STRATEGY_SCORECARD_MAX_PREDICATES ||
        scorecard->predicate_count > scorecard->max_predicates ||
        scorecard->max_abs_points <= 0 ||
        scorecard->max_abs_points > SCORECARD_MAX_POINTS ||
        scorecard->max_total_point_magnitude >
            (uint64_t)scorecard->max_predicates *
                (uint64_t)scorecard->max_abs_points ||
        scorecard->minimum_ev_support_combos == 0u ||
        !isfinite(scorecard->minimum_ev_support_weight) ||
        scorecard->minimum_ev_support_weight < 0.0 ||
        !isfinite(scorecard->ev_coverage) ||
        scorecard->ev_coverage + 1e-12 <
            scorecard->minimum_ev_coverage ||
        scorecard->ev_coverage > 1.0 ||
        !isfinite(scorecard->total_ev_reach_weight) ||
        scorecard->total_ev_reach_weight <
            scorecard->minimum_ev_support_weight ||
        scorecard->rows_with_ev < scorecard->minimum_ev_support_combos ||
        !isfinite(scorecard->mean_local_ev_loss) ||
        scorecard->mean_local_ev_loss < -1e-10 ||
        !isfinite(scorecard->signed_source_delta) ||
        !scorecard_hash_valid(scorecard->ev_provenance_hash) ||
        !isfinite(scorecard->minimum_ev_coverage) ||
        scorecard->minimum_ev_coverage <= 0.0 ||
        scorecard->minimum_ev_coverage > 1.0 ||
        scorecard->low_score_action > 1u ||
        scorecard->high_score_action > 1u ||
        scorecard->low_score_action == scorecard->high_score_action ||
        scorecard->tie_action < -1 || scorecard->tie_action > 1 ||
        scorecard->threshold_min > scorecard->threshold_max ||
        scorecard->threshold < scorecard->threshold_min ||
        scorecard->threshold > scorecard->threshold_max ||
        scorecard->priority != 0u || scorecard->exception_count != 0u ||
        pe_strategy_context_v1_compare(&scorecard->context, context, NULL) !=
            PE_STRATEGY_CONTEXT_EXACT_MATCH)
        return PE_STRATEGY_RULE_ERR_CONTEXT;
    for (uint32_t i = 0u; i < scorecard->predicate_count; ++i)
    {
        uint32_t dims = pe_hf_key_dims(scorecard->predicates[i].feature_key);
        if (((scorecard->predicates[i].feature_key >> 48u) &
             ~((uint64_t)PE_HF_DIM_ALL)) != 0u)
            return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
        uint64_t magnitude = 0u;
        for (uint32_t j = 0u; j <= i; ++j)
            magnitude += (uint64_t)abs(scorecard->predicates[j].points);
        if (dims == 0u || (dims & (dims - 1u)) != 0u ||
            (dims & ~scorecard->feature_dimensions) != 0u ||
            scorecard->predicates[i].points == 0 ||
            scorecard->predicates[i].points > scorecard->max_abs_points ||
            scorecard->predicates[i].points < -scorecard->max_abs_points ||
            magnitude > scorecard->max_total_point_magnitude ||
            (i > 0u && scorecard->predicates[i - 1u].feature_key >=
                         scorecard->predicates[i].feature_key) ||
            (features->evaluated == 0u &&
             (dims & (PE_HF_DIM_MADE | PE_HF_DIM_DETAIL | PE_HF_DIM_NUTS |
                      PE_HF_DIM_FLUSH_DRAW | PE_HF_DIM_STRAIGHT_DRAW |
                      PE_HF_DIM_COMBO_DRAW | PE_HF_DIM_REDRAW |
                      PE_HF_DIM_BLOCKERS)) != 0u))
            return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    }
    memset(out_action_probabilities, 0, 2u * sizeof(double));
    action = scorecard_predict(scorecard, features);
    *out_action = action;
    if (action >= 0)
        out_action_probabilities[action] = 1.0;
    return PE_STRATEGY_RULE_OK;
}

pe_strategy_rule_status_v1_t pe_strategy_scorecard_validate_v1(
    const pe_strategy_scorecard_v1_t *scorecard,
    const pe_strategy_rule_source_v1_t *heldout_source,
    pe_strategy_scorecard_validation_v1_t *out_validation)
{
    pe_strategy_scorecard_validation_v1_t result;
    pe_strategy_rule_row_v1_t *batch;
    pe_hf_board_t board;
    uint64_t offset = 0u;
    double loss_weighted = 0.0;
    double delta_weighted = 0.0;
    double tv_ev_weighted = 0.0;
    double tv_resolved_weighted = 0.0;

    if (!out_validation)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    memset(out_validation, 0, sizeof(*out_validation));
    if (!scorecard || !heldout_source || !heldout_source->context ||
        !heldout_source->read_batch ||
        heldout_source->version != PE_STRATEGY_RULES_VERSION_1 ||
        heldout_source->row_count == 0u ||
        heldout_source->row_count > PE_STRATEGY_ANALYSIS_MAX_ROWS ||
        heldout_source->batch_rows == 0u ||
        heldout_source->batch_rows > PE_STRATEGY_ANALYSIS_MAX_BATCH_ROWS ||
        heldout_source->hand_card_count != PE_HF_MIN_HOLE ||
        heldout_source->action_count != 2u ||
        heldout_source->context->legal_action_count != 2u ||
        heldout_source->ev_kind != PE_STRATEGY_EV_CONDITIONAL_ACTION ||
        (heldout_source->feature_dimensions & ~PE_HF_DIM_ALL) != 0u ||
        !scorecard_hash_valid(heldout_source->ev_provenance_hash) ||
        strcmp(scorecard->ev_provenance_hash,
               heldout_source->ev_provenance_hash) != 0)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;
    if (pe_strategy_context_v1_compare(&scorecard->context,
                                       heldout_source->context, NULL) !=
        PE_STRATEGY_CONTEXT_EXACT_MATCH)
        return PE_STRATEGY_RULE_ERR_CONTEXT;
    if ((scorecard->feature_dimensions &
         ~heldout_source->feature_dimensions) != 0u)
        return PE_STRATEGY_RULE_ERR_CONTEXT;
    if (pe_hf_board_prepare((mask_t)heldout_source->context->board_mask,
                            &board) != PE_SOLVER_OK ||
        board.card_count != heldout_source->context->board_card_count)
        return PE_STRATEGY_RULE_ERR_CONTEXT;
    batch = (pe_strategy_rule_row_v1_t *)calloc(
        heldout_source->batch_rows, sizeof(*batch));
    if (!batch)
        return PE_STRATEGY_RULE_ERR_INVALID_INPUT;

    memset(&result, 0, sizeof(result));
    result.version = PE_STRATEGY_SCORECARD_VERSION_1;
    result.rows_expected = heldout_source->row_count;
    while (offset < heldout_source->row_count)
    {
        size_t count = 0u;
        if (heldout_source->read_batch(heldout_source->user_data, offset,
                                       batch, heldout_source->batch_rows,
                                       &count) != 0 || count == 0u ||
            count > heldout_source->batch_rows ||
            count > heldout_source->row_count - offset)
        {
            free(batch);
            return PE_STRATEGY_RULE_ERR_READ;
        }
        for (size_t i = 0u; i < count; ++i)
        {
            const pe_strategy_rule_row_v1_t *row = &batch[i];
            pe_hand_features_t features;
            double predicted[2];
            double probability_sum = 0.0;
            int32_t action = -1;
            pe_strategy_rule_status_v1_t apply_status;

            if (!row->action_probabilities || !isfinite(row->reach_weight) ||
                row->reach_weight < 0.0 ||
                pe_hand_features_compute(&board, row->hand, &features) !=
                    PE_SOLVER_OK ||
                features.hole_count != heldout_source->hand_card_count)
            {
                free(batch);
                return PE_STRATEGY_RULE_ERR_INVALID_ROW;
            }
            for (size_t a = 0u; a < 2u; ++a)
            {
                if (!isfinite(row->action_probabilities[a]) ||
                    row->action_probabilities[a] < 0.0 ||
                    row->action_probabilities[a] > 1.0)
                {
                    free(batch);
                    return PE_STRATEGY_RULE_ERR_INVALID_ROW;
                }
                probability_sum += row->action_probabilities[a];
            }
            if (fabs(probability_sum - 1.0) > 1e-8)
            {
                free(batch);
                return PE_STRATEGY_RULE_ERR_INVALID_ROW;
            }
            result.rows_evaluated++;
            result.total_reach_weight += row->reach_weight;
            if (!(row->reach_weight > 0.0))
                result.zero_reach_rows++;
            if (!isfinite(result.total_reach_weight))
            {
                free(batch);
                return PE_STRATEGY_RULE_ERR_INVALID_ROW;
            }
            apply_status = pe_strategy_scorecard_apply_v1(
                scorecard, heldout_source->context,
                PE_STRATEGY_SCORECARD_FEATURE_REVISION_1, &features,
                predicted, 2u, &action);
            if (apply_status != PE_STRATEGY_RULE_OK)
            {
                free(batch);
                return apply_status;
            }
            else if (action < 0)
                result.rows_abstained++;
            else
            {
                result.rows_resolved++;
                result.resolved_reach_weight += row->reach_weight;
                tv_resolved_weighted += row->reach_weight *
                    0.5 * (fabs(predicted[0] - row->action_probabilities[0]) +
                           fabs(predicted[1] - row->action_probabilities[1]));
            }
            if (!isfinite(result.resolved_reach_weight) ||
                !isfinite(tv_resolved_weighted))
            {
                free(batch);
                return PE_STRATEGY_RULE_ERR_INVALID_ROW;
            }

            if (!row->conditional_action_ev)
            {
                result.rows_without_ev++;
                continue;
            }
            for (size_t a = 0u; a < 2u; ++a)
                if (!isfinite(row->conditional_action_ev[a]))
                {
                    free(batch);
                    return PE_STRATEGY_RULE_ERR_INVALID_ROW;
                }
            result.rows_with_ev++;
            result.known_ev_reach_weight += row->reach_weight;
            if (!isfinite(result.known_ev_reach_weight))
            {
                free(batch);
                return PE_STRATEGY_RULE_ERR_INVALID_ROW;
            }
            if (action < 0)
                continue;

            result.covered_ev_reach_weight += row->reach_weight;
            loss_weighted += row->reach_weight *
                (fmax(row->conditional_action_ev[0],
                      row->conditional_action_ev[1]) -
                 row->conditional_action_ev[action]);
            delta_weighted += row->reach_weight *
                (row->conditional_action_ev[action] -
                 row->action_probabilities[0] *
                     row->conditional_action_ev[0] -
                 row->action_probabilities[1] *
                     row->conditional_action_ev[1]);
            tv_ev_weighted += row->reach_weight *
                0.5 * (fabs(predicted[0] - row->action_probabilities[0]) +
                       fabs(predicted[1] - row->action_probabilities[1]));
            if (!isfinite(result.covered_ev_reach_weight) ||
                !isfinite(loss_weighted) || !isfinite(delta_weighted) ||
                !isfinite(tv_ev_weighted))
            {
                free(batch);
                return PE_STRATEGY_RULE_ERR_INVALID_ROW;
            }
        }
        offset += count;
    }
    free(batch);

    result.has_total_reach_weight = result.total_reach_weight > 0.0;
    result.has_resolved_reach_weight = result.resolved_reach_weight > 0.0;
    result.has_frequency_reach = result.has_resolved_reach_weight;
    result.policy_coverage = result.has_total_reach_weight
        ? result.resolved_reach_weight / result.total_reach_weight : 0.0;
    if (result.has_frequency_reach)
        result.mean_frequency_total_variation_when_resolved =
            tv_resolved_weighted / result.resolved_reach_weight;
    result.has_known_ev_reach = result.known_ev_reach_weight > 0.0;
    result.has_covered_ev_reach = result.covered_ev_reach_weight > 0.0;
    result.ev_coverage = result.has_known_ev_reach
        ? result.covered_ev_reach_weight / result.known_ev_reach_weight : 0.0;
    if (result.has_covered_ev_reach)
    {
        result.mean_local_ev_loss_when_covered =
            loss_weighted / result.covered_ev_reach_weight;
        result.signed_scorecard_minus_source_when_covered =
            delta_weighted / result.covered_ev_reach_weight;
        result.mean_frequency_total_variation_when_covered =
            tv_ev_weighted / result.covered_ev_reach_weight;
    }
    if (!isfinite(result.ev_coverage) ||
        !isfinite(result.mean_local_ev_loss_when_covered) ||
        !isfinite(result.signed_scorecard_minus_source_when_covered) ||
        !isfinite(result.mean_frequency_total_variation_when_covered) ||
        !isfinite(result.policy_coverage) ||
        !isfinite(result.mean_frequency_total_variation_when_resolved))
        return PE_STRATEGY_RULE_ERR_INVALID_ROW;
    result.complete = 1u;
    *out_validation = result;
    if (result.rows_with_ev == 0u || !result.has_known_ev_reach)
        return PE_STRATEGY_RULE_ERR_UNRESOLVED;
    return PE_STRATEGY_RULE_OK;
}
