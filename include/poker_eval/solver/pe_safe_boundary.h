/*
 * pe_safe_boundary.h - conservative boundary-CFV comparison (#352)
 *
 * This domain helper evaluates the numeric boundary condition supplied by a
 * caller. It does not itself certify that a subgame replacement is safe.
 */

#ifndef POKER_EVAL_PE_SAFE_BOUNDARY_H
#define POKER_EVAL_PE_SAFE_BOUNDARY_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct pe_safe_boundary_entry_t {
    uint64_t infoset_key;
    double blueprint_cfv;
    double blueprint_abs_error;
    double resolved_cfv;
    double resolved_abs_error;
} pe_safe_boundary_entry_t;

typedef enum pe_safe_boundary_status_t {
    PE_SAFE_BOUNDARY_WITHIN_MARGIN = 0,
    PE_SAFE_BOUNDARY_VIOLATION = 1,
    PE_SAFE_BOUNDARY_INCONCLUSIVE = 2,
    PE_SAFE_BOUNDARY_INVALID = -1,
    PE_SAFE_BOUNDARY_UNSUPPORTED = -2
} pe_safe_boundary_status_t;

typedef struct pe_safe_boundary_report_t {
    pe_safe_boundary_status_t status;
    uint64_t first_noncompliant_infoset;
    double worst_upper_excess;
    size_t checked_count;
} pe_safe_boundary_report_t;

/*
 * Compare resolved opponent CFVs with blueprint CFVs at a caller-declared
 * complete boundary. Entries must be sorted by strictly increasing infoset
 * key, and entry_count must equal expected_boundary_count. A caller must set
 * supported_game_scope only for a finite, two-player, zero-sum game with a
 * complete information-set boundary and common CFV normalization.
 *
 * A row is within its margin only if
 *
 *   resolved_cfv + resolved_abs_error
 *     <= blueprint_cfv - blueprint_abs_error + tolerance.
 *
 * An interval-proven excess returns VIOLATION; overlapping intervals return
 * INCONCLUSIVE. This reports the boundary comparison only: satisfying it is
 * not by itself a whole-game safe-resolving certificate. `out_report` is
 * unchanged on INVALID or UNSUPPORTED input.
 */
pe_safe_boundary_status_t pe_safe_boundary_compare(
    const pe_safe_boundary_entry_t *entries,
    size_t entry_count,
    size_t expected_boundary_count,
    double tolerance,
    int supported_game_scope,
    pe_safe_boundary_report_t *out_report);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_SAFE_BOUNDARY_H */
