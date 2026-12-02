/* Error-budgeted per-block precision selection for issue #355. */

#include <poker_eval/solver/pe_adaptive_precision.h>

#include <float.h>
#include <math.h>
#include <stdint.h>

static double upper_add(double left, double right)
{
    double sum = left + right;
    return nextafter(sum, INFINITY);
}

static double upper_mul(double left, double right)
{
    return nextafter(left * right, INFINITY);
}

static int finite_nonnegative(double value)
{
    return isfinite(value) && value >= 0.0;
}

static int precision_rank(pe_precision_mode_t precision)
{
    switch (precision)
    {
    case PE_PREC_FIXED16: return 0;
    case PE_PREC_F32: return 1;
    case PE_PREC_F64: return 2;
    case PE_PREC_ADAPTIVE: return -1;
    case PE_PREC_MIXED:
    case PE_PREC_COUNT: return -1;
    default: return -1;
    }
}

static double f32_error_bound(const double *values, size_t count)
{
    double bound = 0.0;
    for (size_t i = 0u; i < count; ++i)
    {
        float encoded = (float)values[i];
        double decoded;
        double error;
        if (!isfinite(values[i]) || !isfinite(encoded))
            return INFINITY;
        decoded = (double)encoded;
        error = fabs(values[i] - decoded);
        error = upper_add(error, upper_mul(DBL_EPSILON,
                                           upper_add(fabs(values[i]),
                                                    fabs(decoded))));
        if (error > bound)
            bound = error;
    }
    return bound;
}

static double fixed16_error_bound(const double *values, size_t count)
{
    double max_abs = 0.0;
    double bound = 0.0;
    float scale;

    for (size_t i = 0u; i < count; ++i)
    {
        if (!isfinite(values[i]))
            return INFINITY;
        if (fabs(values[i]) > max_abs)
            max_abs = fabs(values[i]);
    }
    if (max_abs <= 0.0)
        return 0.0;
    scale = (float)(max_abs / 32767.0);
    if (!(scale > 0.0f) || !isfinite(scale))
        return INFINITY;

    for (size_t i = 0u; i < count; ++i)
    {
        double scaled = values[i] / (double)scale;
        long quantized;
        double decoded;
        double product_error;
        double error;
        if (!isfinite(scaled) || scaled > 32767.5 || scaled < -32767.5)
            return INFINITY;
        quantized = lround(scaled);
        if (quantized > 32767L || quantized < -32767L)
            return INFINITY;
        decoded = (double)(int16_t)quantized * (double)scale;
        product_error = upper_mul(DBL_EPSILON,
                                  fabs((double)quantized * (double)scale));
        error = upper_add(fabs(values[i] - decoded), product_error);
        if (error > bound)
            bound = error;
    }
    return bound;
}

static int ordering_is_robust(const double *values,
                              size_t action_count,
                              size_t combo_count,
                              double error_bound)
{
    if (action_count < 2u)
        return 1;
    for (size_t combo = 0u; combo < combo_count; ++combo)
    {
        double best = -INFINITY;
        double second = -INFINITY;
        for (size_t action = 0u; action < action_count; ++action)
        {
            double value = values[action * combo_count + combo];
            if (!isfinite(value))
                return 0;
            if (value > best)
            {
                second = best;
                best = value;
            }
            else if (value > second)
                second = value;
        }
        if (best - second <= upper_mul(2.0, error_bound))
            return 0;
    }
    return 1;
}

pe_adaptive_precision_config_t pe_adaptive_precision_config_default(void)
{
    pe_adaptive_precision_config_t config;
    config.demotion_hysteresis = 0.5;
    return config;
}

int pe_adaptive_precision_block_init(pe_adaptive_precision_block_t *block,
                                     double absolute_error_budget)
{
    if (!block || !finite_nonnegative(absolute_error_budget) ||
        !(absolute_error_budget > 0.0))
        return -1;
    block->precision = PE_PREC_F64;
    block->absolute_error_budget = absolute_error_budget;
    block->accumulated_error_bound = 0.0;
    block->updates = 0u;
    block->promotions = 0u;
    block->demotions = 0u;
    return 0;
}

int pe_adaptive_precision_block_plan(
    const pe_adaptive_precision_block_t *block,
    const pe_adaptive_precision_config_t *config,
    const double *values,
    size_t action_count,
    size_t combo_count,
    pe_adaptive_precision_result_t *out_result)
{
    pe_adaptive_precision_config_t defaults;
    double f16_local;
    double f32_local;
    double selected_local = 0.0;
    double candidate_bound;
    double lower_budget;
    int old_rank;
    int ordering_robust;
    pe_precision_mode_t selected = PE_PREC_F64;
    size_t count;

    if (!block || !values || !out_result || action_count == 0u ||
        combo_count == 0u || action_count > SIZE_MAX / combo_count ||
        !finite_nonnegative(block->accumulated_error_bound) ||
        !(block->accumulated_error_bound >= 0.0) ||
        block->updates == UINT64_MAX)
        return -1;
    if (!config)
    {
        defaults = pe_adaptive_precision_config_default();
        config = &defaults;
    }
    if (!finite_nonnegative(block->absolute_error_budget) ||
        !(block->absolute_error_budget > 0.0) ||
        !isfinite(config->demotion_hysteresis) ||
        config->demotion_hysteresis <= 0.0 ||
        config->demotion_hysteresis >= 1.0 ||
        block->accumulated_error_bound > block->absolute_error_budget)
        return -1;
    old_rank = precision_rank(block->precision);
    if (old_rank < 0)
        return -1;
    count = action_count * combo_count;
    for (size_t i = 0u; i < count; ++i)
        if (!isfinite(values[i]))
            return -1;
    f16_local = fixed16_error_bound(values, count);
    f32_local = f32_error_bound(values, count);

    /* Per-value storage error can perturb the regret difference between two
       actions by at most twice the block's L-infinity error bound. */
    candidate_bound = upper_add(block->accumulated_error_bound, f16_local);
    ordering_robust = ordering_is_robust(values, action_count, combo_count,
                                         candidate_bound);
    lower_budget = upper_mul(block->absolute_error_budget,
                             config->demotion_hysteresis);
    if (isfinite(f16_local) && candidate_bound <= block->absolute_error_budget &&
        ordering_robust && (old_rank == 0 || candidate_bound <= lower_budget))
    {
        selected = PE_PREC_FIXED16;
        selected_local = f16_local;
    }
    else
    {
        candidate_bound = upper_add(block->accumulated_error_bound, f32_local);
        ordering_robust = ordering_is_robust(values, action_count, combo_count,
                                             candidate_bound);
        if (isfinite(f32_local) &&
            candidate_bound <= block->absolute_error_budget && ordering_robust &&
            (old_rank <= 1 || candidate_bound <= lower_budget))
        {
            selected = PE_PREC_F32;
            selected_local = f32_local;
        }
        else
        {
            selected = PE_PREC_F64;
            selected_local = 0.0;
            ordering_robust = 1;
        }
    }

    candidate_bound = upper_add(block->accumulated_error_bound, selected_local);
    if (selected == PE_PREC_F64)
        candidate_bound = block->accumulated_error_bound;
    if (candidate_bound > block->absolute_error_budget)
        return -1;

    out_result->selected_precision = selected;
    out_result->local_error_bound = selected_local;
    out_result->accumulated_error_bound = candidate_bound;
    out_result->action_ordering_robust = ordering_robust;
    out_result->expected_precision = block->precision;
    out_result->expected_updates = block->updates;
    return 0;
}

int pe_adaptive_precision_block_commit(
    pe_adaptive_precision_block_t *block,
    const pe_adaptive_precision_result_t *result)
{
    int old_rank;
    int new_rank;
    double expected_bound;
    if (!block || !result ||
        !finite_nonnegative(result->local_error_bound) ||
        !finite_nonnegative(result->accumulated_error_bound) ||
        result->expected_precision != block->precision ||
        result->expected_updates != block->updates ||
        result->accumulated_error_bound > block->absolute_error_budget ||
        result->accumulated_error_bound < block->accumulated_error_bound ||
        (result->selected_precision != PE_PREC_F64 &&
         !result->action_ordering_robust))
        return -1;
    old_rank = precision_rank(block->precision);
    new_rank = precision_rank(result->selected_precision);
    expected_bound = result->selected_precision == PE_PREC_F64
                         ? block->accumulated_error_bound
                         : upper_add(block->accumulated_error_bound,
                                     result->local_error_bound);
    if (old_rank < 0 || new_rank < 0 ||
        result->accumulated_error_bound < expected_bound)
        return -1;
    if (block->updates == UINT64_MAX ||
        (new_rank > old_rank && block->promotions == UINT64_MAX) ||
        (new_rank < old_rank && block->demotions == UINT64_MAX))
        return -1;
    if (new_rank > old_rank)
        block->promotions++;
    else if (new_rank < old_rank)
        block->demotions++;
    block->precision = result->selected_precision;
    block->accumulated_error_bound = result->accumulated_error_bound;
    block->updates++;
    return 0;
}

int pe_adaptive_precision_block_validate(
    const pe_adaptive_precision_block_t *block)
{
    if (!block || precision_rank(block->precision) < 0 ||
        !finite_nonnegative(block->absolute_error_budget) ||
        !(block->absolute_error_budget > 0.0) ||
        !finite_nonnegative(block->accumulated_error_bound) ||
        block->accumulated_error_bound > block->absolute_error_budget ||
        block->demotions > block->updates ||
        block->promotions > block->updates - block->demotions)
        return -1;
    return 0;
}
