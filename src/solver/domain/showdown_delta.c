/* Incremental fixed-board reach updates for issue #354. */

#include <poker_eval/solver/pe_showdown_delta.h>

#include <float.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

struct pe_showdown_delta_t
{
    mask_t *hero_masks;
    int64_t *hero_strength;
    size_t hero_count;
    mask_t *opponent_masks;
    int64_t *opponent_strength;
    size_t opponent_count;
    double *opponent_reach;
    double *share;
    double *mass;
    double *share_error;
    double *mass_error;
    mask_t dead;
    double pot;
    double max_incremental_fraction;
    unsigned hole_cards;
    pe_showdown_delta_metrics_t metrics;
};

static int finite_nonnegative(double value)
{
    return value >= 0.0 && value <= DBL_MAX;
}

static double upper_sum(double left, double right)
{
    double sum = left + right;
    return nextafter(sum, INFINITY);
}

static double upper_product(double left, double right)
{
    return nextafter(left * right, INFINITY);
}

static double roundoff_bound(double left, double right)
{
    double scale = upper_sum(fabs(left), fabs(right));
    double bound = DBL_EPSILON * scale / (1.0 - DBL_EPSILON) + DBL_MIN;
    return nextafter(bound, INFINITY);
}

static uint64_t saturating_add_u64(uint64_t left, uint64_t right)
{
    return UINT64_MAX - left < right ? UINT64_MAX : left + right;
}

static int add_array_bytes(size_t *total, size_t count, size_t element_size)
{
    size_t bytes;
    if (count != 0u && element_size > SIZE_MAX / count)
        return -1;
    bytes = count * element_size;
    if (bytes > SIZE_MAX - *total)
        return -1;
    *total += bytes;
    return 0;
}

static double default_incremental_fraction(size_t hero_count,
                                           size_t opponent_count,
                                           unsigned hole_cards)
{
    double heroes = (double)hero_count;
    double opponents = (double)opponent_count;
    double largest = heroes > opponents ? heroes : opponents;
    double subsets = (double)(((uint64_t)1u << hole_cards) - 1u);
    double rebuild_work = (heroes + opponents) * (subsets + log2(largest) + 1.0);
    double incremental_budget = 0.5 * rebuild_work - opponents;
    double delta_work = heroes * opponents;
    double fraction;

    if (!(incremental_budget > 0.0))
        return DBL_MIN;
    fraction = incremental_budget / delta_work;

    if (!(fraction > 0.0))
        return DBL_MIN;
    return fraction < 1.0 ? fraction : 1.0;
}

static int validate_buffers(const mask_t *hero_masks,
                            const int64_t *hero_strength, size_t hero_count,
                            const mask_t *opponent_masks,
                            const int64_t *opponent_strength,
                            size_t opponent_count, const double *reach,
                            mask_t dead, double pot, unsigned hole_cards)
{
    size_t index;

    if (!hero_masks || !hero_strength || hero_count == 0u || !opponent_masks ||
        !opponent_strength || opponent_count == 0u || !reach ||
        !mask_is_valid(dead) || !finite_nonnegative(pot) || pot < DBL_MIN ||
        hole_cards < 4u || hole_cards > 6u ||
        hero_count > SIZE_MAX / sizeof(mask_t) ||
        hero_count > SIZE_MAX / sizeof(int64_t) ||
        opponent_count > SIZE_MAX / sizeof(mask_t) ||
        opponent_count > SIZE_MAX / sizeof(int64_t) ||
        opponent_count > SIZE_MAX / sizeof(double))
        return 0;
    for (index = 0u; index < hero_count; ++index)
        if (!mask_is_valid(hero_masks[index]) ||
            mask_popcount(hero_masks[index]) != (int)hole_cards)
            return 0;
    for (index = 0u; index < opponent_count; ++index)
        if (!mask_is_valid(opponent_masks[index]) ||
            mask_popcount(opponent_masks[index]) != (int)hole_cards ||
            !finite_nonnegative(reach[index]))
            return 0;
    return 1;
}

static pe_solver_status_t rebuild_outputs(const pe_showdown_delta_t *state,
                                          const double *reach,
                                          double *share, double *mass)
{
    pe_value_vec_t values = pe_vec_wrap(share, state->hero_count);

    pe_solver_status_t status = pe_showdown_wide_mass(
        state->hero_masks, state->hero_strength, state->hero_count,
        state->opponent_masks, state->opponent_strength, reach,
        state->opponent_count, state->dead, state->pot, state->hole_cards,
        &values, mass, NULL);
    if (status != PE_SOLVER_OK)
        return status;
    for (size_t index = 0u; index < state->hero_count; ++index)
        if (!isfinite(share[index]) || !isfinite(mass[index]))
            return PE_SOLVER_ERR_INVALID_STATE;
    return PE_SOLVER_OK;
}

static pe_solver_status_t rebuild_error_bounds(
    const pe_showdown_delta_t *state, const double *reach,
    double *share_error, double *mass_error)
{
    double reach_sum = 0.0;
    double mass_bound;
    double share_bound;
    size_t index;
    double subset_count = (double)((uint64_t)1u << state->hole_cards);
    double operations = (double)state->opponent_count + subset_count + 4.0;
    double unit_error = upper_product(operations, DBL_EPSILON);
    double gamma;

    for (index = 0u; index < state->opponent_count; ++index)
        if ((state->opponent_masks[index] & state->dead) == 0u)
            reach_sum = upper_sum(reach_sum, reach[index]);
    if (!(unit_error < 0.5))
        return PE_SOLVER_ERR_INVALID_STATE;
    gamma = nextafter(unit_error / (1.0 - unit_error), INFINITY);
    /* Each subset sum contains at most opponent_count additions. The
       inclusion-exclusion query combines at most subset_count terms, each
       bounded in magnitude by the total reach. gamma bounds rounding along
       either path. The unit floor also covers subnormal additions. Clamping
       a negative result to zero cannot increase error for a nonnegative mass.
       Wins and ties are separate queries; the factor two covers their
       weighted combination and the final pot multiplication. */
    mass_bound = upper_product(gamma,
        upper_product(subset_count, upper_sum(1.0, reach_sum)));
    share_bound = upper_sum(DBL_MIN, upper_product(2.0,
        upper_product(state->pot, mass_bound)));
    if (!isfinite(mass_bound) || !isfinite(share_bound) ||
        !isfinite(nextafter(mass_bound, INFINITY)) ||
        !isfinite(nextafter(share_bound, INFINITY)))
        return PE_SOLVER_ERR_INVALID_STATE;
    for (index = 0u; index < state->hero_count; ++index)
    {
        mass_error[index] = nextafter(mass_bound, INFINITY);
        share_error[index] = nextafter(share_bound, INFINITY);
    }
    return PE_SOLVER_OK;
}

static void refresh_error_metrics(pe_showdown_delta_t *state)
{
    size_t index;
    double max_share = 0.0;
    double max_mass = 0.0;

    for (index = 0u; index < state->hero_count; ++index)
    {
        if (state->share_error[index] > max_share)
            max_share = state->share_error[index];
        if (state->mass_error[index] > max_mass)
            max_mass = state->mass_error[index];
    }
    state->metrics.max_share_error_bound = max_share;
    state->metrics.max_mass_error_bound = max_mass;
}

pe_showdown_delta_config_t pe_showdown_delta_config_default(void)
{
    pe_showdown_delta_config_t config;
    config.max_incremental_fraction = 0.0;
    return config;
}

pe_solver_status_t pe_showdown_delta_create(
    pe_showdown_delta_t **out_state,
    const mask_t *hero_masks,
    const int64_t *hero_strength,
    size_t hero_count,
    const mask_t *opponent_masks,
    const int64_t *opponent_strength,
    size_t opponent_count,
    const double *opponent_reach,
    mask_t dead,
    double pot,
    unsigned hole_cards,
    const pe_showdown_delta_config_t *config)
{
    pe_showdown_delta_config_t defaults;
    pe_showdown_delta_t *state;
    pe_solver_status_t status;
    size_t wide_workspace_bytes;
    double fraction;
    size_t resident_bytes = sizeof(*state);
    size_t transient_bytes = 0u;

    if (!out_state)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    *out_state = NULL;
    if (!validate_buffers(hero_masks, hero_strength, hero_count,
                          opponent_masks, opponent_strength, opponent_count,
                          opponent_reach, dead, pot, hole_cards))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    if (!config)
    {
        defaults = pe_showdown_delta_config_default();
        config = &defaults;
    }
    if (config->max_incremental_fraction < 0.0 ||
        !isfinite(config->max_incremental_fraction))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    fraction = config->max_incremental_fraction > 0.0
                   ? config->max_incremental_fraction
                   : default_incremental_fraction(hero_count, opponent_count,
                                                  hole_cards);
    if (!(fraction > 0.0) || fraction > 1.0 || !isfinite(fraction))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    if (add_array_bytes(&resident_bytes, hero_count,
                        sizeof(mask_t) + sizeof(int64_t) + 4u * sizeof(double)) !=
            0 ||
        add_array_bytes(&resident_bytes, opponent_count,
                        sizeof(mask_t) + sizeof(int64_t) + sizeof(double)) !=
            0 ||
        add_array_bytes(&transient_bytes, hero_count,
                        4u * sizeof(double)) != 0 ||
        add_array_bytes(&transient_bytes, opponent_count,
                        sizeof(double) + sizeof(size_t)) != 0)
        return PE_SOLVER_ERR_OUT_OF_MEMORY;
    status = pe_showdown_wide_workspace_bytes(hero_count, opponent_count,
                                              hole_cards,
                                              &wide_workspace_bytes);
    if (status != PE_SOLVER_OK)
        return status;
    if (wide_workspace_bytes > SIZE_MAX - transient_bytes)
        return PE_SOLVER_ERR_OUT_OF_MEMORY;
    transient_bytes += wide_workspace_bytes;

    state = (pe_showdown_delta_t *)calloc(1u, sizeof(*state));
    if (!state)
        return PE_SOLVER_ERR_OUT_OF_MEMORY;
    state->hero_count = hero_count;
    state->opponent_count = opponent_count;
    state->dead = dead;
    state->pot = pot;
    state->hole_cards = hole_cards;
    state->max_incremental_fraction = fraction;
    state->metrics.incremental_fraction_threshold = fraction;
    state->hero_masks = (mask_t *)malloc(hero_count * sizeof(mask_t));
    state->hero_strength = (int64_t *)malloc(hero_count * sizeof(int64_t));
    state->opponent_masks = (mask_t *)malloc(opponent_count * sizeof(mask_t));
    state->opponent_strength =
        (int64_t *)malloc(opponent_count * sizeof(int64_t));
    state->opponent_reach = (double *)malloc(opponent_count * sizeof(double));
    state->share = (double *)calloc(hero_count, sizeof(double));
    state->mass = (double *)calloc(hero_count, sizeof(double));
    state->share_error = (double *)calloc(hero_count, sizeof(double));
    state->mass_error = (double *)calloc(hero_count, sizeof(double));
    if (!state->hero_masks || !state->hero_strength ||
        !state->opponent_masks || !state->opponent_strength ||
        !state->opponent_reach || !state->share || !state->mass ||
        !state->share_error || !state->mass_error)
    {
        pe_showdown_delta_destroy(state);
        return PE_SOLVER_ERR_OUT_OF_MEMORY;
    }
    for (size_t index = 0u; index < hero_count; ++index)
    {
        state->hero_masks[index] = hero_masks[index];
        state->hero_strength[index] = hero_strength[index];
    }
    for (size_t index = 0u; index < opponent_count; ++index)
    {
        state->opponent_masks[index] = opponent_masks[index];
        state->opponent_strength[index] = opponent_strength[index];
        state->opponent_reach[index] = opponent_reach[index];
    }
    status = rebuild_outputs(state, state->opponent_reach, state->share,
                             state->mass);
    if (status != PE_SOLVER_OK)
    {
        pe_showdown_delta_destroy(state);
        return status;
    }
    status = rebuild_error_bounds(state, state->opponent_reach,
                                  state->share_error, state->mass_error);
    if (status != PE_SOLVER_OK)
    {
        pe_showdown_delta_destroy(state);
        return status;
    }
    state->metrics.rebuild_count = 1u;
    state->metrics.resident_bytes = resident_bytes;
    state->metrics.peak_transient_bytes = transient_bytes;
    refresh_error_metrics(state);
    *out_state = state;
    return PE_SOLVER_OK;
}

static pe_solver_status_t update_reach(
    pe_showdown_delta_t *state, const double *new_opponent_reach, int force_rebuild)
{
    double *next_share = NULL;
    double *next_mass = NULL;
    double *next_share_error = NULL;
    double *next_mass_error = NULL;
    double *delta = NULL;
    size_t *changed_indices = NULL;
    size_t changed_count = 0u;
    size_t total_changed_count;
    size_t update_transient_bytes = 0u;
    size_t wide_workspace_bytes = 0u;
    size_t index;
    size_t hero;
    uint64_t compatible_pairs = 0u;
    int rebuild;

    if (!state || !new_opponent_reach)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    for (index = 0u; index < state->opponent_count; ++index)
    {
        if (!finite_nonnegative(new_opponent_reach[index]))
            return PE_SOLVER_ERR_INVALID_CONFIG;
        if (new_opponent_reach[index] > state->opponent_reach[index] ||
            new_opponent_reach[index] < state->opponent_reach[index])
            ++changed_count;
    }
    total_changed_count = changed_count;
    rebuild = force_rebuild ||
              (double)changed_count / (double)state->opponent_count >
                  state->max_incremental_fraction;
    if (add_array_bytes(&update_transient_bytes, state->hero_count,
                        4u * sizeof(double)) != 0 ||
        add_array_bytes(&update_transient_bytes, state->opponent_count,
                        sizeof(double)) != 0 ||
        (!rebuild && add_array_bytes(&update_transient_bytes, changed_count,
                                     sizeof(size_t)) != 0))
        return PE_SOLVER_ERR_OUT_OF_MEMORY;
    if (rebuild)
    {
        pe_solver_status_t workspace_status = pe_showdown_wide_workspace_bytes(
            state->hero_count, state->opponent_count, state->hole_cards,
            &wide_workspace_bytes);
        if (workspace_status != PE_SOLVER_OK)
            return workspace_status;
        if (wide_workspace_bytes > SIZE_MAX - update_transient_bytes)
            return PE_SOLVER_ERR_OUT_OF_MEMORY;
        update_transient_bytes += wide_workspace_bytes;
    }
    next_share = (double *)malloc(state->hero_count * sizeof(double));
    next_mass = (double *)malloc(state->hero_count * sizeof(double));
    next_share_error = (double *)malloc(state->hero_count * sizeof(double));
    next_mass_error = (double *)malloc(state->hero_count * sizeof(double));
    delta = (double *)malloc(state->opponent_count * sizeof(double));
    if (!rebuild && changed_count != 0u)
        changed_indices = (size_t *)malloc(changed_count * sizeof(size_t));
    if (!next_share || !next_mass || !next_share_error || !next_mass_error ||
        !delta || (!rebuild && changed_count != 0u && !changed_indices))
    {
        free(changed_indices);
        free(delta);
        free(next_mass_error);
        free(next_share_error);
        free(next_mass);
        free(next_share);
        return PE_SOLVER_ERR_OUT_OF_MEMORY;
    }
    changed_count = 0u;
    for (index = 0u; index < state->opponent_count; ++index)
    {
        delta[index] = new_opponent_reach[index] - state->opponent_reach[index];
        if (!rebuild && (delta[index] > 0.0 || delta[index] < 0.0))
            changed_indices[changed_count++] = index;
    }

    if (rebuild)
    {
        pe_solver_status_t status = rebuild_outputs(
            state, new_opponent_reach, next_share, next_mass);
        if (status == PE_SOLVER_OK)
            status = rebuild_error_bounds(state, new_opponent_reach,
                                          next_share_error, next_mass_error);
        if (status != PE_SOLVER_OK)
        {
            free(changed_indices);
            free(delta);
            free(next_mass_error);
            free(next_share_error);
            free(next_mass);
            free(next_share);
            return status;
        }
        for (hero = 0u; hero < state->hero_count; ++hero)
        {
            state->share[hero] = next_share[hero];
            state->mass[hero] = next_mass[hero];
            state->share_error[hero] = next_share_error[hero];
            state->mass_error[hero] = next_mass_error[hero];
        }
        for (index = 0u; index < state->opponent_count; ++index)
            state->opponent_reach[index] = new_opponent_reach[index];
        ++state->metrics.rebuild_count;
    }
    else
    {
        for (hero = 0u; hero < state->hero_count; ++hero)
        {
            next_share[hero] = state->share[hero];
            next_mass[hero] = state->mass[hero];
            next_share_error[hero] = state->share_error[hero];
            next_mass_error[hero] = state->mass_error[hero];
        }
        for (hero = 0u; hero < state->hero_count; ++hero)
        {
            if ((state->hero_masks[hero] & state->dead) != 0u)
                continue;
            for (size_t changed = 0u; changed < changed_count; ++changed)
            {
                index = changed_indices[changed];
                double change = delta[index];
                double old_reach = state->opponent_reach[index];
                double new_reach = new_opponent_reach[index];
                double share_factor;
                double share_term;
                double mass_term;
                double difference_error;
                double factor_error = 0.0;
                double share_error;
                double mass_error;

                if (!(change > 0.0 || change < 0.0) ||
                    (state->opponent_masks[index] & state->dead) != 0u ||
                    (state->opponent_masks[index] & state->hero_masks[hero]) != 0u)
                    continue;
                ++compatible_pairs;
                mass_term = change;
                if (state->hero_strength[hero] >
                    state->opponent_strength[index])
                    share_factor = state->pot;
                else if (state->hero_strength[hero] ==
                         state->opponent_strength[index])
                {
                    share_factor = state->pot * 0.5;
                    /* Halving a normal pot can round in the subnormal range. */
                    if (state->pot < 2.0 * DBL_MIN)
                        factor_error = nextafter(0.0, INFINITY);
                }
                else
                    share_factor = 0.0;
                share_term = change * share_factor;
                if (!isfinite(share_term) ||
                    !isfinite(next_mass[hero] + mass_term) ||
                    !isfinite(next_share[hero] + share_term))
                {
                    free(changed_indices);
                    free(delta);
                    free(next_mass_error);
                    free(next_share_error);
                    free(next_mass);
                    free(next_share);
                    return PE_SOLVER_ERR_INVALID_STATE;
                }
                difference_error = roundoff_bound(new_reach, old_reach);
                mass_error = upper_sum(
                    difference_error,
                    roundoff_bound(next_mass[hero], mass_term));
                share_error = upper_sum(
                    upper_product(fabs(share_factor), difference_error),
                    upper_sum(
                        upper_product(factor_error,
                                      upper_sum(fabs(change), difference_error)),
                        upper_sum(roundoff_bound(share_term, 0.0),
                                  roundoff_bound(next_share[hero], share_term))));
                next_mass[hero] += mass_term;
                next_share[hero] += share_term;
                next_mass_error[hero] =
                    upper_sum(next_mass_error[hero], mass_error);
                next_share_error[hero] =
                    upper_sum(next_share_error[hero], share_error);
                if (!isfinite(next_mass_error[hero]) ||
                    !isfinite(next_share_error[hero]))
                {
                    free(changed_indices);
                    free(delta);
                    free(next_mass_error);
                    free(next_share_error);
                    free(next_mass);
                    free(next_share);
                    return PE_SOLVER_ERR_INVALID_STATE;
                }
            }
        }
        for (hero = 0u; hero < state->hero_count; ++hero)
        {
            state->share[hero] = next_share[hero];
            state->mass[hero] = next_mass[hero];
            state->share_error[hero] = next_share_error[hero];
            state->mass_error[hero] = next_mass_error[hero];
        }
        for (index = 0u; index < state->opponent_count; ++index)
            state->opponent_reach[index] = new_opponent_reach[index];
    }
    ++state->metrics.update_count;
    state->metrics.changed_opponents_total = saturating_add_u64(
        state->metrics.changed_opponents_total, (uint64_t)total_changed_count);
    state->metrics.compatible_pairs_total = saturating_add_u64(
        state->metrics.compatible_pairs_total, compatible_pairs);
    state->metrics.changed_opponents_last_update = total_changed_count;
    state->metrics.compatible_pairs_last_update = compatible_pairs;
    state->metrics.rebuilt_last_update = rebuild;
    state->metrics.changed_fraction_last_update =
        (double)total_changed_count / (double)state->opponent_count;
    if (update_transient_bytes > state->metrics.peak_transient_bytes)
        state->metrics.peak_transient_bytes = update_transient_bytes;
    refresh_error_metrics(state);
    free(changed_indices);
    free(delta);
    free(next_mass_error);
    free(next_share_error);
    free(next_mass);
    free(next_share);
    return PE_SOLVER_OK;
}

pe_solver_status_t pe_showdown_delta_update(
    pe_showdown_delta_t *state, const double *new_opponent_reach)
{
    return update_reach(state, new_opponent_reach, 0);
}

pe_solver_status_t pe_showdown_delta_rebuild(pe_showdown_delta_t *state)
{
    if (!state)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    return update_reach(state, state->opponent_reach, 1);
}

static int output_overlap(const void *a, size_t na, const void *b, size_t nb);

pe_solver_status_t pe_showdown_delta_snapshot(
    const pe_showdown_delta_t *state,
    double *out_share,
    size_t share_capacity,
    double *out_mass,
    size_t mass_capacity,
    pe_showdown_delta_metrics_t *out_metrics)
{
    if (!state || !out_share || !out_mass || !out_metrics)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (share_capacity < state->hero_count || mass_capacity < state->hero_count)
        return PE_SOLVER_ERR_INVALID_CONFIG;
    size_t bytes = state->hero_count * sizeof(double);
    if (output_overlap(out_share, bytes, out_mass, bytes) ||
        output_overlap(out_share, bytes, out_metrics, sizeof(*out_metrics)) ||
        output_overlap(out_mass, bytes, out_metrics, sizeof(*out_metrics)))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    for (size_t index = 0u; index < state->hero_count; ++index)
        if ((state->mass[index] < 0.0 &&
             -state->mass[index] > state->mass_error[index]) ||
            (state->share[index] < 0.0 &&
             -state->share[index] > state->share_error[index]))
            return PE_SOLVER_ERR_INVALID_STATE;
    for (size_t index = 0u; index < state->hero_count; ++index)
    {
        double share = state->share[index];
        if (share < 0.0)
            share = 0.0;
        out_share[index] = share;
    }
    for (size_t index = 0u; index < state->hero_count; ++index)
    {
        double mass = state->mass[index];
        if (mass < 0.0 && -mass <= state->mass_error[index])
            mass = 0.0;
        out_mass[index] = mass;
    }
    *out_metrics = state->metrics;
    return PE_SOLVER_OK;
}

static int output_overlap(const void *a, size_t na, const void *b, size_t nb)
{
    uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
    if (x > UINTPTR_MAX - na || y > UINTPTR_MAX - nb)
        return 1;
    return x < y + nb && y < x + na;
}

pe_solver_status_t pe_showdown_delta_conditional_bounds(
    const pe_showdown_delta_t *state,
    double *out_lower, size_t lower_capacity,
    double *out_upper, size_t upper_capacity,
    uint8_t *out_defined, size_t defined_capacity)
{
    size_t i, bytes;
    if (!state || !out_lower || !out_upper || !out_defined)
        return PE_SOLVER_ERR_NULL_ARGUMENT;
    if (lower_capacity < state->hero_count || upper_capacity < state->hero_count ||
        defined_capacity < state->hero_count ||
        state->hero_count > SIZE_MAX / sizeof(double))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    bytes = state->hero_count * sizeof(double);
    if (output_overlap(out_lower, bytes, out_upper, bytes) ||
        output_overlap(out_lower, bytes, out_defined, state->hero_count) ||
        output_overlap(out_upper, bytes, out_defined, state->hero_count))
        return PE_SOLVER_ERR_INVALID_CONFIG;
    for (i = 0u; i < state->hero_count; ++i)
    {
        double mass_low = nextafter(state->mass[i] - state->mass_error[i], -INFINITY);
        double mass_high = nextafter(state->mass[i] + state->mass_error[i], INFINITY);
        double share_low = nextafter(state->share[i] - state->share_error[i], -INFINITY);
        double share_high = nextafter(state->share[i] + state->share_error[i], INFINITY);
        double lower = 0.0, upper = state->pot;
        out_defined[i] = mass_low > 0.0 ? 1u : 0u;
        if (out_defined[i])
        {
            if (share_low > 0.0)
                lower = nextafter(share_low / mass_high, -INFINITY);
            upper = nextafter(share_high / mass_low, INFINITY);
            if (lower < 0.0) lower = 0.0;
            if (upper < 0.0) upper = 0.0;
            if (lower > state->pot) lower = state->pot;
            if (upper > state->pot) upper = state->pot;
        }
        out_lower[i] = lower;
        out_upper[i] = upper;
    }
    return PE_SOLVER_OK;
}

void pe_showdown_delta_destroy(pe_showdown_delta_t *state)
{
    if (!state)
        return;
    free(state->mass_error);
    free(state->share_error);
    free(state->mass);
    free(state->share);
    free(state->opponent_reach);
    free(state->opponent_strength);
    free(state->opponent_masks);
    free(state->hero_strength);
    free(state->hero_masks);
    free(state);
}
