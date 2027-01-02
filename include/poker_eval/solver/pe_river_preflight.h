/* Bounded, heads-up river memory planning. No solver or checkpoint is created. */
#ifndef POKER_EVAL_PE_RIVER_PREFLIGHT_H
#define POKER_EVAL_PE_RIVER_PREFLIGHT_H

#include <poker_eval/solver/pe_plo4_river_tree.h>
#include <poker_eval/solver/pe_solver_plan.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum { PE_RIVER_NLHE, PE_RIVER_PLO4 } pe_river_model_t;
typedef enum {
    PE_PREFLIGHT_FITS, PE_PREFLIGHT_EXCEEDS, PE_PREFLIGHT_INDETERMINATE
} pe_preflight_verdict_t;

typedef struct {
    pe_river_model_t model;
    /* Same betting parameters for both games. pot_limit must match model. */
    pe_plo4_river_tree_config_t betting;
    uint32_t combos[2];
    size_t max_nodes; /* 1..PE_PLO4_RIVER_TREE_MAX_NODES */
    uint64_t host_budget_bytes, device_budget_bytes; /* 0 means unlimited */
    /* Additional peak allocations, in bytes. UINT64_MAX means unknown.
       Thread scratch is the total beyond the plan's baseline scratch. */
    uint64_t thread_scratch_bytes, locked_bytes, terminal_bytes, checkpoint_bytes;
    uint64_t device_extra_bytes;
    /* Shared host/device allocation already included in both estimates.
       Set to zero for separate memory. UINT64_MAX means unknown. */
    uint64_t shared_bytes;
    int device_available, unified_memory;
    /* Separate disk budget for the declared checkpoint bytes, including any
       temporary copies the caller needs. 0 means unlimited. These bytes are
       not charged to host memory. */
    uint64_t checkpoint_budget_bytes;
} pe_river_preflight_config_t;

typedef struct {
    pe_preflight_verdict_t verdict;
    const char *reason; /* static string */
    char tree_hash[72];
    size_t nodes, decisions, terminals;
    uint64_t actions, slots; /* exact for the bounded betting tree */
    /* Public decisions and private-range upper bounds per seat. Counts use
       the declared range widths; blockers can reduce reachable infosets. */
    uint64_t seat_decisions[2], seat_infosets[2], seat_slots[2];
    pe_estimate_t plan; /* rectangular storage/scratch estimate, not an RSS bound */
    /* Requested allocation payloads, excluding allocator overhead. The build
       peak allows realloc to retain the old array while allocating the new one.
       Solve allocations are assumed to start after tree construction. */
    uint64_t tree_bytes, tree_build_peak_bytes, solve_host_bytes;
    uint64_t host_peak_bytes, device_peak_bytes, shared_bytes, checkpoint_bytes;
    uint64_t thread_scratch_bytes, locked_bytes, terminal_bytes;
    uint64_t budgeted_host_bytes; /* union of allocations on unified memory */
    /* SHA-256 of the versioned estimate inputs, including the tree identity,
       range widths, resolved plan, budgets and declared extra allocations.
       Empty if no valid bounded tree could be identified. */
    char estimate_hash[72];
} pe_river_preflight_report_t;

/* Returns 0 for a report, -1 for invalid pointers. Incomplete trees, unknown
   allocations, sampled growth and unavailable devices yield INDETERMINATE.
   A FITS verdict is an estimate using the declared additional allocations. */
int pe_river_preflight(const pe_river_preflight_config_t *config,
                       const pe_execution_plan_t *plan,
                       pe_river_preflight_report_t *out);

/* Account for the PLO4 lane A vector traversal, optional blocker cache and
   optional frozen profile. The tree must be an unmodified result of the
   river tree builder. It is borrowed for the call and remains owned by the
   caller. Invalid or modified trees return -1. This shares the lane's
   allocation model with dry-run callers. */
int pe_plo4_lane_river_preflight(const pe_plo4_river_tree_t *tree,
    const uint32_t combos[2], const pe_execution_plan_t *plan,
    uint64_t host_budget_bytes, int cached_blockers, int frozen_profile, int device_available,
    pe_river_preflight_report_t *out);

#ifdef __cplusplus
}
#endif
#endif
