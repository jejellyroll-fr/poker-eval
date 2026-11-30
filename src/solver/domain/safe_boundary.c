/* Conservative boundary-CFV comparison for safe resolving research (#352). */

#include <poker_eval/solver/pe_safe_boundary.h>

#include <math.h>
#include <string.h>

static int finite_nonnegative(double value)
{
    return isfinite(value) && value >= 0.0;
}

static int finite_value(double value)
{
    return isfinite(value);
}

pe_safe_boundary_status_t pe_safe_boundary_compare(
    const pe_safe_boundary_entry_t *entries,
    size_t entry_count,
    size_t expected_boundary_count,
    double tolerance,
    int supported_game_scope,
    pe_safe_boundary_report_t *out_report)
{
    pe_safe_boundary_report_t report;
    int any_violation = 0;
    int any_inconclusive = 0;

    if (!out_report || !entries || entry_count == 0u ||
        expected_boundary_count == 0u || entry_count != expected_boundary_count ||
        !finite_nonnegative(tolerance))
        return PE_SAFE_BOUNDARY_INVALID;
    if (supported_game_scope != 1)
        return PE_SAFE_BOUNDARY_UNSUPPORTED;

    memset(&report, 0, sizeof(report));
    report.status = PE_SAFE_BOUNDARY_WITHIN_MARGIN;
    report.worst_upper_excess = -INFINITY;
    report.checked_count = entry_count;

    for (size_t index = 0u; index < entry_count; ++index)
    {
        const pe_safe_boundary_entry_t *entry = &entries[index];
        double blueprint_lower;
        double blueprint_upper;
        double resolved_lower;
        double resolved_upper;
        double upper_excess;
        double lower_excess;

        if ((index > 0u && entries[index - 1u].infoset_key >= entry->infoset_key) ||
            !finite_value(entry->blueprint_cfv) ||
            !finite_nonnegative(entry->blueprint_abs_error) ||
            !finite_value(entry->resolved_cfv) ||
            !finite_nonnegative(entry->resolved_abs_error))
            return PE_SAFE_BOUNDARY_INVALID;

        blueprint_lower = entry->blueprint_cfv - entry->blueprint_abs_error;
        blueprint_upper = entry->blueprint_cfv + entry->blueprint_abs_error;
        resolved_lower = entry->resolved_cfv - entry->resolved_abs_error;
        resolved_upper = entry->resolved_cfv + entry->resolved_abs_error;
        if (!finite_value(blueprint_lower) || !finite_value(blueprint_upper) ||
            !finite_value(resolved_lower) || !finite_value(resolved_upper))
            return PE_SAFE_BOUNDARY_INVALID;

        upper_excess = resolved_upper - blueprint_lower - tolerance;
        lower_excess = resolved_lower - blueprint_upper - tolerance;
        if (!finite_value(upper_excess) || !finite_value(lower_excess))
            return PE_SAFE_BOUNDARY_INVALID;
        if (upper_excess > report.worst_upper_excess)
            report.worst_upper_excess = upper_excess;

        if (lower_excess > 0.0)
        {
            if (!any_violation)
                report.first_noncompliant_infoset = entry->infoset_key;
            any_violation = 1;
        }
        else if (upper_excess > 0.0)
        {
            if (!any_violation && !any_inconclusive)
                report.first_noncompliant_infoset = entry->infoset_key;
            any_inconclusive = 1;
        }
    }

    if (any_violation)
        report.status = PE_SAFE_BOUNDARY_VIOLATION;
    else if (any_inconclusive)
        report.status = PE_SAFE_BOUNDARY_INCONCLUSIVE;
    *out_report = report;
    return report.status;
}
