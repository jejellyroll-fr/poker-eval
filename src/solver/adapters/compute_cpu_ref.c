/*
 * compute_cpu_ref.c - Stable one-thread F64 compute oracle (GPU-01)
 */

#include <poker_eval/solver/pe_compute.h>
#include <poker_eval/solver/pe_regret_dcfr.h>
#include <poker_eval/solver/pe_regret_vad.h>
#include <poker_eval/solver/pe_regret.h>
#include <poker_eval/core/eval.h>
#include <poker_eval/games/eval_omaha.h>

#include "compute_simd.h"
#include "../domain/finite_double.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

typedef struct
{
    pe_compute_config_t config;
} pe_cpu_ref_t;

static uint64_t cpu_ref_capabilities(void *self)
{
    (void)self;
    return PE_CAP_DETERMINISTIC;
}

static int cpu_ref_create(void **self, const pe_compute_config_t *cfg)
{
    pe_cpu_ref_t *backend;
    pe_simd_kernel_t selected;
    char reason[PE_SIMD_KERNEL_REASON_MAX];

    if (self == NULL || cfg == NULL || cfg->cpu_threads < 0 ||
        cfg->cpu_threads > 1 || cfg->deterministic != 1 ||
        ((cfg->storage == NULL) != (cfg->storage_self == NULL)))
        return -1;
    if (pe_simd_kernel_resolve(cfg->simd_kernel, &selected, reason,
                               sizeof(reason)) != 0)
        return -1;
    backend = (pe_cpu_ref_t *)calloc(1u, sizeof(*backend));
    if (backend == NULL)
        return -1;
    backend->config = *cfg;
    backend->config.simd_kernel = selected;
    *self = backend;
    return 0;
}

static void cpu_ref_destroy(void *self)
{
    free(self);
}

static int cpu_ref_update_values(const pe_compute_config_t *config,
                                 const pe_update_batch_t *batch,
                                 const pe_update_t *update,
                                 double old_regret, double old_average,
                                 double *out_regret, double *out_average)
{
    double regret = old_regret;
    double average_delta;
    double new_average = old_average;
    pe_dcfr_params_t fixed;
    pe_dcfr_params_t params;

    if (!config || !batch || !update || !out_regret || !out_average ||
        !pe_finite_double(old_regret) || !pe_finite_double(old_average))
        return -1;
    fixed.alpha = config->dcfr_alpha;
    fixed.beta = config->dcfr_beta;
    fixed.gamma = config->dcfr_gamma;
    average_delta = update->average_delta;
    /* Iteration zero is only reached by non-DCFR modes; resolving at t=1 keeps
       the FIXED control exact and the schedules defined. */
    if (pe_dcfr_params_resolve(&fixed, config->dcfr_schedule,
                               config->dcfr_schedule_horizon,
                               batch->iteration ? batch->iteration : 1u,
                               &params) != 0)
        return -1;

    if (config->regret_mode == PE_REGRET_DCFR) {
        if (pe_dcfr_discount_regrets(&regret, 1u, batch->iteration,
                                     &params) != 0)
            return -1;
    }
    if (config->regret_mode == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS)
    {
        double factor;
        if (batch->iteration == 0u ||
            pe_pdcfr_discount_factor(config->pdcfr_alpha,
                                     batch->iteration - 1u, &factor) != 0)
            return -1;
        regret *= factor;
    }
    if (config->regret_mode == PE_REGRET_WOP &&
        pe_wop_regret_update_ablation(
            old_regret, update->delta, batch->iteration,
            config->experimental_ablation, &regret) != 0)
        return -1;
    if (config->regret_mode == PE_REGRET_LINEAR) {
        if (batch->iteration == 0u)
            return -1;
        regret += update->delta * (double)batch->iteration;
    } else if (config->regret_mode != PE_REGRET_WOP) {
        regret += update->delta;
    }
    if ((config->regret_mode == PE_REGRET_PLUS ||
         config->regret_mode == PE_REGRET_PREDICTIVE_PLUS ||
         config->regret_mode == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS) &&
        regret < 0.0)
        regret = 0.0;

    switch (config->averaging_mode) {
    case PE_AVG_LINEAR:
        if (batch->iteration == 0u)
            return -1;
        average_delta *= (double)batch->iteration;
        break;
    case PE_AVG_QUADRATIC:
        if (batch->iteration == 0u)
            return -1;
        if (config->regret_mode == PE_REGRET_WOP &&
            config->experimental_ablation !=
                PE_EXPERIMENTAL_ABLATION_NO_WARMUP &&
            batch->iteration <= config->wop_warmup_iterations)
            average_delta = 0.0;
        else
            average_delta *= (double)batch->iteration *
                             (double)batch->iteration;
        break;
    case PE_AVG_POWER: {
        double weight;
        double gamma = params.gamma;
        if (config->regret_mode == PE_REGRET_PREDICTIVE_PLUS &&
            pe_pcfr_gamma_resolve(config->pcfr_schedule,
                                  config->pcfr_schedule_horizon,
                                  batch->iteration, &gamma) != 0)
            return -1;
        if (config->regret_mode == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS)
        {
            double t = (double)batch->iteration;
            double prior_weight;
            if (batch->iteration == 0u ||
                !pe_finite_double(config->pdcfr_gamma) ||
                config->pdcfr_gamma < 0.0)
                return -1;
            prior_weight = pow((t - 1.0) / t, config->pdcfr_gamma);
            if (!pe_finite_double(prior_weight))
                return -1;
            new_average = old_average * prior_weight + average_delta;
        }
        else if (pe_dcfr_average_weight(batch->iteration, gamma, &weight) != 0)
            return -1;
        else if (config->regret_mode == PE_REGRET_PREDICTIVE_PLUS)
            new_average = old_average * weight + average_delta;
        else
            average_delta *= weight;
        break;
    }
    case PE_AVG_DELAYED_LINEAR:
        if (batch->iteration <= (uint64_t)(config->averaging_delay < 0
                                             ? 0 : config->averaging_delay))
            average_delta = 0.0;
        else
            average_delta *= (double)(batch->iteration -
                                      (uint64_t)config->averaging_delay);
        break;
    case PE_AVG_UNIFORM:
    case PE_AVG_IMPORTANCE:
    case PE_AVG_COUNT:
    default:
        break;
    }
    if (config->averaging_mode != PE_AVG_POWER ||
        (config->regret_mode != PE_REGRET_PREDICTIVE_PLUS &&
         config->regret_mode != PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS))
        new_average = old_average + average_delta;
    if (!pe_finite_double(regret) || !pe_finite_double(new_average))
        return -1;
    *out_regret = regret;
    *out_average = new_average;
    return 0;
}

/*
 * Every group is computed into a staging buffer seeded with the values the
 * storage currently holds, and the staging buffer is copied back only once
 * the whole batch has succeeded. A refused batch therefore leaves storage
 * byte-identical, which the AoS path gets for free from its target array and
 * which the caller is entitled to on the reference backend above all: it is
 * the oracle every other backend is compared against.
 */
static int cpu_ref_apply_soa(const pe_cpu_ref_t *backend,
                             const pe_update_batch_t *batch)
{
    size_t group_index;
    double *scratch_regrets = NULL;
    double *scratch_average = NULL;
    double *scratch_prediction = NULL;
    double *scratch_current = NULL;
    double **dest_regrets = NULL;
    double **dest_average = NULL;
    double **dest_prediction = NULL;
    double **dest_current = NULL;
    double vad_ewma = 0.0;
    const double *vad_state_read = NULL;
    double *vad_state_write = NULL;
    int status = -1;

    if (backend->config.storage == NULL || backend->config.storage_self == NULL)
        return 0;
    if (!backend->config.storage->shape || !backend->config.storage->values ||
        !pe_storage_serves(backend->config.storage, PE_VALUES_REGRET) ||
        !pe_storage_serves(backend->config.storage, PE_VALUES_AVERAGE))
        return -1;
    if ((backend->config.regret_mode == PE_REGRET_PREDICTIVE_PLUS ||
         backend->config.regret_mode == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS) &&
        (!pe_storage_serves(backend->config.storage, PE_VALUES_PREDICTION) ||
         !pe_storage_serves(backend->config.storage, PE_VALUES_CURRENT)))
        return -1;
    if (backend->config.regret_mode == PE_REGRET_WOP &&
        !pe_storage_serves(backend->config.storage, PE_VALUES_CURRENT))
        return -1;
    if (backend->config.regret_mode == PE_REGRET_VAD &&
        (!pe_storage_serves(backend->config.storage, PE_VALUES_CURRENT) ||
         !pe_storage_serves(backend->config.storage, PE_VALUES_ALGORITHM_STATE) ||
         batch->iteration == 0u || !backend->config.storage->count ||
         !backend->config.storage->values_const))
        return -1;
    if (backend->config.regret_mode == PE_REGRET_VAD &&
        backend->config.storage->count(backend->config.storage_self) != 0u)
    {
        size_t state_length = 0u;
        vad_state_read = backend->config.storage->values_const(
            backend->config.storage_self, 0u, PE_VALUES_ALGORITHM_STATE,
            &state_length);
        if (vad_state_read != NULL)
        {
            if (state_length == 0u || !pe_finite_double(vad_state_read[0]) ||
                vad_state_read[0] < 0.0)
                return -1;
            vad_ewma = vad_state_read[0];
        }
    }
    if (batch->soa.value_count > SIZE_MAX / sizeof(double) ||
        batch->soa.group_count > SIZE_MAX / sizeof(double *))
        return -1;
    scratch_regrets = (double *)malloc(
        batch->soa.value_count * sizeof(double));
    scratch_average = (double *)malloc(
        batch->soa.value_count * sizeof(double));
    if (backend->config.regret_mode == PE_REGRET_PREDICTIVE_PLUS ||
        backend->config.regret_mode == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS)
    {
        scratch_prediction = (double *)malloc(
            batch->soa.value_count * sizeof(double));
        scratch_current = (double *)malloc(
            batch->soa.value_count * sizeof(double));
    }
    else if (backend->config.regret_mode == PE_REGRET_WOP ||
             backend->config.regret_mode == PE_REGRET_VAD)
        scratch_current = (double *)malloc(batch->soa.value_count * sizeof(double));
    dest_regrets = (double **)malloc(
        batch->soa.group_count * sizeof(double *));
    dest_average = (double **)malloc(
        batch->soa.group_count * sizeof(double *));
    if (backend->config.regret_mode == PE_REGRET_PREDICTIVE_PLUS ||
        backend->config.regret_mode == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS)
    {
        dest_prediction = (double **)malloc(
            batch->soa.group_count * sizeof(double *));
        dest_current = (double **)malloc(
            batch->soa.group_count * sizeof(double *));
    }
    else if (backend->config.regret_mode == PE_REGRET_WOP ||
             backend->config.regret_mode == PE_REGRET_VAD)
        dest_current = (double **)malloc(batch->soa.group_count * sizeof(double *));
    if (scratch_regrets == NULL || scratch_average == NULL ||
        dest_regrets == NULL || dest_average == NULL ||
        ((backend->config.regret_mode == PE_REGRET_PREDICTIVE_PLUS ||
          backend->config.regret_mode == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS) &&
         (scratch_prediction == NULL || scratch_current == NULL ||
          dest_prediction == NULL || dest_current == NULL)) ||
        ((backend->config.regret_mode == PE_REGRET_WOP ||
          backend->config.regret_mode == PE_REGRET_VAD) &&
         (scratch_current == NULL || dest_current == NULL)))
        goto done;

    for (group_index = 0u; group_index < batch->soa.group_count; ++group_index)
    {
        const pe_update_group_t *group = &batch->soa.groups[group_index];
        uint16_t actions;
        pe_combo_count_t combos;
        size_t regret_length;
        size_t average_length;
        double *regrets;
        double *average;
        double *prediction = NULL;
        double *current = NULL;
        size_t value_index;

        if (group->actions == 0u || group->combos == 0u ||
            group->offset > batch->soa.value_count ||
            (size_t)group->actions > SIZE_MAX / (size_t)group->combos ||
            (size_t)group->actions * (size_t)group->combos >
                batch->soa.value_count - group->offset)
            goto done;
        if (backend->config.storage->shape(
                backend->config.storage_self, group->infoset,
                &actions, &combos, NULL) != 0 || actions != group->actions ||
            combos != group->combos)
            goto done;
        regrets = backend->config.storage->values(
            backend->config.storage_self, group->infoset,
            PE_VALUES_REGRET, &regret_length);
        average = backend->config.storage->values(
            backend->config.storage_self, group->infoset,
            PE_VALUES_AVERAGE, &average_length);
        if (regrets == NULL || average == NULL ||
            regret_length < (size_t)actions * combos ||
            average_length < (size_t)actions * combos)
            goto done;
        if (backend->config.regret_mode == PE_REGRET_PREDICTIVE_PLUS ||
            backend->config.regret_mode == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS)
        {
            size_t prediction_length;
            size_t current_length;
            prediction = backend->config.storage->values(
                backend->config.storage_self, group->infoset,
                PE_VALUES_PREDICTION, &prediction_length);
            current = backend->config.storage->values(
                backend->config.storage_self, group->infoset,
                PE_VALUES_CURRENT, &current_length);
            if (!prediction || !current ||
                prediction_length < (size_t)actions * combos ||
                current_length < (size_t)actions * combos)
                goto done;
            dest_prediction[group_index] = prediction;
            dest_current[group_index] = current;
        }
        else if (backend->config.regret_mode == PE_REGRET_WOP ||
                 backend->config.regret_mode == PE_REGRET_VAD)
        {
            size_t current_length;
            current = backend->config.storage->values(
                backend->config.storage_self, group->infoset,
                PE_VALUES_CURRENT, &current_length);
            if (!current || current_length < (size_t)actions * combos)
                goto done;
            dest_current[group_index] = current;
        }
        /* From here on the group works on its staging span, seeded with what
           storage holds today, so the kernels and the scalar path below need
           no change to become fail-before-write. */
        dest_regrets[group_index] = regrets;
        dest_average[group_index] = average;
        {
            size_t value_count = (size_t)actions * (size_t)combos;
            size_t value_index;
            for (value_index = 0u; value_index < value_count; ++value_index)
            {
                scratch_regrets[group->offset + value_index] = regrets[value_index];
                scratch_average[group->offset + value_index] = average[value_index];
                if (backend->config.regret_mode == PE_REGRET_PREDICTIVE_PLUS ||
                    backend->config.regret_mode == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS)
                {
                    scratch_prediction[group->offset + value_index] =
                        prediction[value_index];
                    scratch_current[group->offset + value_index] =
                        current[value_index];
                }
                else if (backend->config.regret_mode == PE_REGRET_WOP ||
                         backend->config.regret_mode == PE_REGRET_VAD)
                    scratch_current[group->offset + value_index] = current[value_index];
            }
        }
        regrets = scratch_regrets + group->offset;
        average = scratch_average + group->offset;
        if (backend->config.regret_mode == PE_REGRET_PREDICTIVE_PLUS)
        {
            prediction = scratch_prediction + group->offset;
            current = scratch_current + group->offset;
            if (pe_regret_predictive_plus_vector(
                    regrets, prediction, current, current, actions, combos) != 0)
                goto done;
        }
        else if (backend->config.regret_mode == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS)
        {
            prediction = scratch_prediction + group->offset;
            current = scratch_current + group->offset;
            if (pe_regret_predictive_discounted_plus_vector(
                    regrets, prediction, current, backend->config.pdcfr_alpha,
                    batch->iteration > 0u ? batch->iteration - 1u : 0u,
                    current, actions, combos) != 0)
                goto done;
        }
        else if (backend->config.regret_mode == PE_REGRET_VAD)
        {
            size_t combo;
            current = scratch_current + group->offset;
            for (combo = 0u; combo < combos; ++combo)
            {
                double magnitude = 0.0;
                double average_weight = 0.0;
                pe_vad_params_t params;
                size_t action;

                for (action = 0u; action < actions; ++action)
                {
                    size_t slot = group->offset + action * combos + combo;
                    double delta = batch->soa.deltas[slot];
                    if (!pe_finite_double(delta))
                        goto done;
                    if (fabs(delta) > magnitude)
                        magnitude = fabs(delta);
                }
                if (pe_vad_adaptive_params((size_t)batch->iteration - 1u,
                                           magnitude, vad_ewma, &params) != 0)
                    goto done;
                vad_ewma = params.ewma_magnitude;
                if (pe_vad_policy_vector_combo_ablation(
                        regrets, batch->soa.deltas + group->offset, actions,
                        combos, combo, (size_t)batch->iteration - 1u,
                        &params, backend->config.experimental_ablation,
                        current) != 0)
                    goto done;
                if ((backend->config.experimental_ablation ==
                         PE_EXPERIMENTAL_ABLATION_NO_WARMUP ||
                     batch->iteration > backend->config.vad_warmup_iterations) &&
                    pe_vad_average_weight((size_t)batch->iteration - 1u,
                                          magnitude, &average_weight) != 0)
                    goto done;
                for (action = 0u; action < actions; ++action)
                {
                    size_t slot = action * combos + combo;
                    double new_regret;
                    double average_delta;
                    if (!pe_finite_double(
                            batch->soa.average_deltas[group->offset + slot]) ||
                        pe_vad_regret_update_ablation(
                            regrets[slot],
                            batch->soa.deltas[group->offset + slot],
                            &params, backend->config.experimental_ablation,
                            &new_regret) != 0)
                        goto done;
                    average_delta =
                        (backend->config.experimental_ablation ==
                             PE_EXPERIMENTAL_ABLATION_NO_WARMUP ||
                         batch->iteration >
                             backend->config.vad_warmup_iterations)
                        ? batch->soa.average_deltas[group->offset + slot] *
                            average_weight : 0.0;
                    if (!pe_finite_double(average_delta) ||
                        !pe_finite_double(average[slot] + average_delta))
                        goto done;
                    regrets[slot] = new_regret;
                    average[slot] += average_delta;
                }
            }
            continue;
        }
        {
            size_t values = (size_t)actions * (size_t)combos;
            double positive_factor = 1.0;
            double negative_factor = 1.0;
            double average_scale = 1.0;
            double fast_gamma = backend->config.dcfr_gamma;
            int weighted_mode =
                backend->config.regret_mode == PE_REGRET_VANILLA ||
                backend->config.regret_mode == PE_REGRET_PLUS ||
                backend->config.regret_mode == PE_REGRET_DCFR;
            int weighted_update =
                backend->config.regret_mode == PE_REGRET_DCFR ||
                backend->config.averaging_mode == PE_AVG_LINEAR ||
                backend->config.averaging_mode == PE_AVG_QUADRATIC ||
                backend->config.averaging_mode == PE_AVG_POWER ||
                backend->config.averaging_mode == PE_AVG_DELAYED_LINEAR;
            int fast_safe = weighted_mode;
            size_t check_index;

            {
                pe_dcfr_params_t fixed = {
                    backend->config.dcfr_alpha,
                    backend->config.dcfr_beta,
                    backend->config.dcfr_gamma
                };
                pe_dcfr_params_t params;
                double factors[2] = {1.0, -1.0};

                if (pe_dcfr_params_resolve(
                        &fixed, backend->config.dcfr_schedule,
                        backend->config.dcfr_schedule_horizon,
                        batch->iteration ? batch->iteration : 1u,
                        &params) != 0)
                    fast_safe = 0;
                else if (backend->config.regret_mode == PE_REGRET_DCFR &&
                         pe_dcfr_discount_regrets(
                             factors, 2u, batch->iteration, &params) != 0)
                    fast_safe = 0;
                else if (backend->config.regret_mode == PE_REGRET_DCFR)
                {
                    positive_factor = factors[0];
                    negative_factor = -factors[1];
                }
                if (backend->config.averaging_mode == PE_AVG_POWER)
                    fast_gamma = params.gamma;
            }

            switch (backend->config.averaging_mode)
            {
            case PE_AVG_LINEAR:
                if (batch->iteration == 0u)
                    fast_safe = 0;
                else
                    average_scale = (double)batch->iteration;
                break;
            case PE_AVG_QUADRATIC:
                if (batch->iteration == 0u)
                    fast_safe = 0;
                else
                    average_scale = (double)batch->iteration *
                                    (double)batch->iteration;
                break;
            case PE_AVG_POWER:
                if (pe_dcfr_average_weight(
                        batch->iteration, fast_gamma,
                        &average_scale) != 0)
                    fast_safe = 0;
                break;
            case PE_AVG_DELAYED_LINEAR:
                if (batch->iteration <= (uint64_t)(
                        backend->config.averaging_delay < 0
                            ? 0 : backend->config.averaging_delay))
                    average_scale = 0.0;
                else
                    average_scale = (double)(batch->iteration -
                                             (uint64_t)backend->config.averaging_delay);
                break;
            case PE_AVG_UNIFORM:
            case PE_AVG_IMPORTANCE:
            case PE_AVG_COUNT:
            default:
                break;
            }

            /* Validate before entering the SIMD kernel. This preserves the
               scalar API's fail-before-write behavior and excludes negative
               zero, whose sign is not preserved by max(+0, -0). */
            for (check_index = 0u; check_index < values; ++check_index)
            {
                double old_regret = regrets[check_index];
                double delta = batch->soa.deltas[group->offset + check_index];
                double old_average = average[check_index];
                double average_delta =
                    batch->soa.average_deltas[group->offset + check_index];
                if (!pe_finite_double(old_regret) || !pe_finite_double(delta) ||
                    !pe_finite_double(old_average) || !pe_finite_double(average_delta))
                    goto done;
                {
                    double summed_regret = old_regret + delta;
                    if ((backend->config.regret_mode == PE_REGRET_PLUS ||
                         backend->config.regret_mode == PE_REGRET_PREDICTIVE_PLUS ||
                         backend->config.regret_mode == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS) &&
                        pe_signbit_double(summed_regret) &&
                        !(summed_regret > 0.0) &&
                        !(summed_regret < 0.0))
                        fast_safe = 0;
                }
            }
            if (fast_safe && (weighted_update
                    ? pe_compute_simd_apply_weighted(
                          backend->config.simd_kernel, regrets, average,
                          batch->soa.deltas + group->offset,
                          batch->soa.average_deltas + group->offset,
                          values, positive_factor, negative_factor,
                          average_scale,
                          backend->config.regret_mode == PE_REGRET_PLUS)
                    : pe_compute_simd_apply_uniform(
                          backend->config.simd_kernel, regrets, average,
                          batch->soa.deltas + group->offset,
                          batch->soa.average_deltas + group->offset,
                          values,
                          backend->config.regret_mode == PE_REGRET_PLUS)))
            {
                for (check_index = 0u; check_index < values; ++check_index)
                    if (!pe_finite_double(regrets[check_index]) ||
                        !pe_finite_double(average[check_index]))
                        goto done;
                continue;
            }
        }

        for (value_index = 0u;
             value_index < (size_t)actions * (size_t)combos; ++value_index)
        {
            pe_update_t update = {
                group->infoset,
                (uint16_t)(value_index / combos),
                (pe_combo_id_t)(value_index % combos),
                batch->soa.deltas[group->offset + value_index],
                batch->soa.average_deltas[group->offset + value_index]
            };
            double new_regret;
            double new_average;
            size_t slot = pe_storage_slot_at(combos, update.action,
                                              update.combo);
            if (!pe_finite_double(update.delta) || !pe_finite_double(update.average_delta) ||
                slot >= regret_length || slot >= average_length ||
                cpu_ref_update_values(&backend->config, batch, &update,
                                      regrets[slot], average[slot],
                                      &new_regret, &new_average) != 0)
                goto done;
            regrets[slot] = new_regret;
            average[slot] = new_average;
            if (backend->config.regret_mode == PE_REGRET_PREDICTIVE_PLUS ||
                backend->config.regret_mode == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS)
            {
                if (!pe_finite_double(update.delta))
                    goto done;
                /* Predictive RM+ consumes a loss vector. Traversal deltas
                   are utility advantages, so invert their sign here. */
                prediction[slot] = -update.delta;
            }
        }
        if (backend->config.regret_mode == PE_REGRET_WOP)
        {
            current = scratch_current + group->offset;
            if (pe_wop_policy_vector_ablation(
                    regrets, batch->soa.deltas + group->offset,
                    batch->iteration, current, actions, combos,
                    backend->config.experimental_ablation) != 0)
                goto done;
        }
    }

    if (backend->config.regret_mode == PE_REGRET_VAD &&
        backend->config.storage->count(backend->config.storage_self) != 0u)
    {
        size_t state_length = 0u;
        vad_state_write = backend->config.storage->values(
            backend->config.storage_self, 0u, PE_VALUES_ALGORITHM_STATE,
            &state_length);
        if (!vad_state_write || state_length == 0u ||
            !pe_finite_double(vad_ewma))
            goto done;
    }

    for (group_index = 0u; group_index < batch->soa.group_count; ++group_index)
    {
        const pe_update_group_t *group = &batch->soa.groups[group_index];
        size_t values = (size_t)group->actions * (size_t)group->combos;
        for (size_t value_index = 0u; value_index < values; ++value_index)
        {
            dest_regrets[group_index][value_index] =
                scratch_regrets[group->offset + value_index];
            dest_average[group_index][value_index] =
                scratch_average[group->offset + value_index];
            if (backend->config.regret_mode == PE_REGRET_PREDICTIVE_PLUS ||
                backend->config.regret_mode == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS)
            {
                dest_prediction[group_index][value_index] =
                    scratch_prediction[group->offset + value_index];
                dest_current[group_index][value_index] =
                    scratch_current[group->offset + value_index];
            }
            else if (backend->config.regret_mode == PE_REGRET_WOP)
                dest_current[group_index][value_index] =
                    scratch_current[group->offset + value_index];
            else if (backend->config.regret_mode == PE_REGRET_VAD)
                dest_current[group_index][value_index] =
                    scratch_current[group->offset + value_index];
        }
    }
    if (backend->config.regret_mode == PE_REGRET_VAD && vad_state_write)
        vad_state_write[0] = vad_ewma;
    status = 0;

done:
    free(scratch_regrets);
    free(scratch_average);
    free(scratch_prediction);
    free(scratch_current);
    free(dest_regrets);
    free(dest_average);
    free(dest_prediction);
    free(dest_current);
    return status;
}

static int cpu_ref_strategy_batch(void *self, const pe_infoset_batch_t *in,
                                  pe_strategy_batch_t *out)
{
    const pe_cpu_ref_t *backend = (const pe_cpu_ref_t *)self;
    size_t infoset;

    if (!backend || !in || !out || (in->count != 0u &&
                       (!in->offsets || !in->action_counts || !in->regrets)) ||
        (out->capacity != 0u && !out->strategies) ||
        out->capacity < (in->count != 0u ? in->offsets[in->count] : 0u))
        return -1;
    if (backend->config.policy_mode == PE_POLICY_EXPONENTIAL &&
        (!pe_finite_double(backend->config.exponential_lambda) ||
         backend->config.exponential_lambda <= 0.0))
        return -1;
    if (in->count == 0u)
    {
        out->count = 0u;
        out->offsets = in->offsets;
        return 0;
    }
    if (!out->strategies)
        return -1;
    if (!out->offsets)
        out->offsets = in->offsets;
    for (infoset = 0u; infoset < in->count; ++infoset)
    {
        uint32_t begin = in->offsets[infoset];
        uint32_t end = in->offsets[infoset + 1u];
        uint16_t actions = in->action_counts[infoset];
        float positive = 0.0f;
        uint16_t action;

        if (end < begin || actions == 0u ||
            (uint32_t)actions > end - begin)
            return -1;
        if (backend->config.policy_mode == PE_POLICY_EXPONENTIAL)
        {
            float maximum = -INFINITY;
            double total = 0.0;

            for (action = 0u; action < actions; ++action)
            {
                float regret = in->regrets[begin + action];
                if (!pe_finite_double(regret))
                    return -1;
                if (regret > maximum)
                    maximum = regret;
            }
            for (action = 0u; action < actions; ++action)
            {
                double weight = exp(backend->config.exponential_lambda *
                                    ((double)in->regrets[begin + action] -
                                     (double)maximum));
                if (!pe_finite_double(weight))
                    return -1;
                total += weight;
            }
            if (!pe_finite_double(total) || total <= 0.0)
                return -1;
            for (action = 0u; action < actions; ++action)
            {
                double weight = exp(backend->config.exponential_lambda *
                                    ((double)in->regrets[begin + action] -
                                     (double)maximum));
                out->strategies[begin + action] = (float)(weight / total);
            }
            for (uint32_t slot = begin + actions; slot < end; ++slot)
                out->strategies[slot] = 0.0f;
            continue;
        }
        for (action = 0u; action < actions; ++action)
            if (!pe_finite_double(in->regrets[begin + action]))
                return -1;
        positive = pe_compute_simd_positive_sum(
            backend->config.simd_kernel, in->regrets + begin, actions);
        if (!pe_finite_double(positive))
            return -1;
        if (positive > 0.0f && pe_compute_simd_regret_match(
                backend->config.simd_kernel, in->regrets + begin,
                out->strategies + begin, actions, positive))
        {
            for (uint32_t slot = begin + actions; slot < end; ++slot)
                out->strategies[slot] = 0.0f;
            continue;
        }
        for (action = 0u; action < actions; ++action)
        {
            float regret = in->regrets[begin + action];
            out->strategies[begin + action] = positive > 0.0f
                ? (regret > 0.0f ? regret / positive : 0.0f)
                : 1.0f / (float)actions;
        }
        for (uint32_t slot = begin + actions; slot < end; ++slot)
            out->strategies[slot] = 0.0f;
    }
    out->count = in->count;
    return 0;
}

static int cpu_ref_apply_update_batch(void *self,
                                      const pe_update_batch_t *batch)
{
    const pe_cpu_ref_t *backend = (const pe_cpu_ref_t *)self;
    size_t index;

    if (backend == NULL || batch == NULL ||
        (batch->count != 0u && batch->items == NULL) ||
        (batch->soa.group_count != 0u &&
         (batch->soa.groups == NULL || batch->soa.deltas == NULL ||
          batch->soa.average_deltas == NULL)))
        return -1;
    if (backend->config.regret_mode == PE_REGRET_VAD &&
        batch->soa.group_count == 0u && batch->count != 0u)
        return -1;
    if (batch->soa.group_count != 0u)
        return cpu_ref_apply_soa(backend, batch);
    for (index = 0u; index < batch->count; ++index) {
        const pe_update_t *update = &batch->items[index];
        if (!pe_finite_double(update->delta) || !pe_finite_double(update->average_delta))
            return -1;
        if (backend->config.storage != NULL) {
            uint16_t actions;
            pe_combo_count_t combos;
            size_t regret_length;
            size_t average_length;
            size_t slot;
            double *regrets;
            double *average;

            if (!backend->config.storage->shape ||
                !backend->config.storage->values ||
                !pe_storage_serves(backend->config.storage, PE_VALUES_REGRET) ||
                !pe_storage_serves(backend->config.storage, PE_VALUES_AVERAGE) ||
                backend->config.storage->shape(backend->config.storage_self,
                                               update->infoset, &actions, &combos,
                                               NULL) != 0 ||
                update->action >= actions || update->combo >= combos)
                return -1;
            slot = pe_storage_slot_at(combos, update->action, update->combo);
            regrets = backend->config.storage->values(
                backend->config.storage_self, update->infoset,
                PE_VALUES_REGRET, &regret_length);
            average = backend->config.storage->values(
                backend->config.storage_self, update->infoset,
                PE_VALUES_AVERAGE, &average_length);
            if (regrets == NULL || average == NULL || slot >= regret_length ||
                slot >= average_length)
                return -1;
            {
                double new_regret;
                double new_average;
                if (cpu_ref_update_values(&backend->config, batch, update,
                                          regrets[slot], average[slot],
                                          &new_regret, &new_average) != 0)
                    return -1;
                regrets[slot] = new_regret;
                average[slot] = new_average;
            }
        }
    }
    return 0;
}

static int cpu_ref_terminal_eval_batch(void *self,
                                       const pe_terminal_batch_t *in,
                                       pe_value_batch_t *out)
{
    size_t index;

    (void)self;
    if (in == NULL || out == NULL || in->count == 0u || out->values == NULL ||
        out->capacity < in->count)
        return -1;

    for (index = 0u; index < in->count; ++index) {
        StdDeck_CardMask cards;
        size_t card_index;

        StdDeck_CardMask_RESET(cards);
        if (in->game == game_holdem || in->game == game_7stud) {
            if (in->cards == NULL)
                return -1;
            for (card_index = 0u; card_index < 7u; ++card_index) {
                const uint8_t card = in->cards[index * 7u + card_index];
                if (card >= StdDeck_N_CARDS ||
                    StdDeck_CardMask_CARD_IS_SET(cards, card))
                    return -1;
                StdDeck_CardMask_SET(cards, card);
            }
            out->values[index] = (uint32_t)StdDeck_StdRules_EVAL_N(cards, 7);
        } else if (in->game == game_omaha || in->game == game_omaha8 ||
                   in->game == game_omaha5 || in->game == game_omaha6) {
            StdDeck_CardMask hole;
            StdDeck_CardMask board;
            HandVal value = HandVal_NOTHING;
            size_t hole_cards = 4u;
            size_t hole_index;

            if (in->hole == NULL || in->board == NULL)
                return -1;
            if (in->game == game_omaha5)
                hole_cards = 5u;
            else if (in->game == game_omaha6)
                hole_cards = 6u;
            StdDeck_CardMask_RESET(hole);
            StdDeck_CardMask_RESET(board);
            for (hole_index = 0u; hole_index < hole_cards; ++hole_index) {
                const uint8_t card = in->hole[index * hole_cards + hole_index];
                if (card >= StdDeck_N_CARDS ||
                    StdDeck_CardMask_CARD_IS_SET(hole, card))
                    return -1;
                StdDeck_CardMask_SET(hole, card);
            }
            for (card_index = 0u; card_index < 5u; ++card_index) {
                const uint8_t card = in->board[index * 5u + card_index];
                if (card >= StdDeck_N_CARDS ||
                    StdDeck_CardMask_CARD_IS_SET(hole, card) ||
                    StdDeck_CardMask_CARD_IS_SET(board, card))
                    return -1;
                StdDeck_CardMask_SET(board, card);
            }
            if (StdDeck_OmahaHi_EVAL(hole, board, &value) != 0)
                return -1;
            out->values[index] = (uint32_t)value;
        } else {
            return -1;
        }
    }
    out->count = in->count;
    return 0;
}

static int cpu_ref_vector_showdown(void *self, const pe_showdown_job_t *job,
                                   pe_value_vec_t *out)
{
    (void)self;
    (void)job;
    (void)out;
    return -1;
}

static int cpu_ref_sync(void *self)
{
    return self == NULL ? -1 : 0;
}

const pe_compute_ops_t *pe_compute_cpu_ref_ops(void)
{
    static const pe_compute_ops_t ops = {
        "cpu_ref",
        cpu_ref_capabilities,
        cpu_ref_create,
        cpu_ref_destroy,
        cpu_ref_strategy_batch,
        cpu_ref_apply_update_batch,
        cpu_ref_terminal_eval_batch,
        cpu_ref_vector_showdown,
        cpu_ref_sync
    };
    return &ops;
}
