/*
 * pe_storage_port.h - Where regrets and averages live (v3, STO-03)
 *
 * Copyright (C) 2026 poker-eval contributors
 *
 * The driven port for storage. The domain resolves infoset keys to ids and
 * reads and writes value spans; whether those spans sit in the heap, in a
 * memory-mapped file, quantised to 16 bits or resident on a device is the
 * adapter's business.
 *
 * This header carries the vocabulary — the id type, the value arrays, the
 * flags — so that code written against the port needs nothing else. Including
 * pe_storage.h to use the port would mean the port is not one.
 *
 * No iterator
 * -----------
 * There is none, deliberately. Ids are dense and monotonic, so iterating is a
 * loop from 0 to count(): an adapter that needed a callback-based iterator
 * would be one whose ids are not dense, and losing that property costs the
 * deterministic merge and the portable checkpoint that depend on it. The
 * absence of an iterate() here is the port asserting the invariant.
 */

#ifndef POKER_EVAL_PE_STORAGE_PORT_H
#define POKER_EVAL_PE_STORAGE_PORT_H

#include <poker_eval/solver/pe_storage_policy.h>

struct pe_adaptive_precision_block_t;

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ------------------------------------------------------------------ *
 * Vocabulary
 * ------------------------------------------------------------------ */

typedef uint32_t pe_infoset_id_t;

/**
 * Private-combo identity and range width (VEC-02).
 *
 * A heads-up PLO4 river range holds C(47,4) = 178,365 combos, which does not
 * fit in 16 bits. Combo ids and counts are 32 bits from the batch and storage
 * records down to the traversal: wide enough for every Omaha river range,
 * narrow enough that a per-combo table stays compact. Action ids, chance
 * outcome ids and player indices keep their narrow types.
 *
 * PE_COMBO_COUNT_MAX is the largest count an init, storage or best-response
 * entry point accepts. It is a checked bound, not a promise that the
 * allocation succeeds: beyond it the API returns a documented error instead
 * of overflowing an index or silently truncating one.
 */
typedef uint32_t pe_combo_id_t;
typedef uint32_t pe_combo_count_t;
#define PE_COMBO_COUNT_MAX 16777216u

/** Returned when an infoset is absent, or when resolving one fails. */
#define PE_INFOSET_ID_INVALID ((pe_infoset_id_t)0xFFFFFFFFu)

/** Street is optional; this says "not known". */
#define PE_STREET_UNKNOWN ((int8_t)-1)

/**
 * The infoset policy is fixed. A consumer that enforces this flag reads
 * PE_VALUES_LOCKED as a complete [action][combo] distribution; each combo's
 * action probabilities must be finite, in [0, 1], and sum to one. Partial
 * action-frequency constraints must be completed by the adapter before they
 * are stored. A flag without a valid locked array is an invalid infoset for a
 * consumer that supports locks.
 */
#define PE_INFOSET_LOCKED     ((uint8_t)(1u << 0))
#define PE_INFOSET_ABSTRACTED ((uint8_t)(1u << 1))
#define PE_INFOSET_PRUNED     ((uint8_t)(1u << 2))
/* A combo with -1 in every locked action remains free. Other columns must
 * be complete distributions. Only vector traversal supports this flag. */
#define PE_INFOSET_PARTIAL_LOCKED ((uint8_t)(1u << 3))

/** Value arrays an infoset can carry. */
typedef enum {
    PE_VALUES_REGRET = 0,
    PE_VALUES_AVERAGE,
    /** Optional: current strategy scratch; PCFR+ persists the last policy. */
    PE_VALUES_CURRENT,
    /** Optional, and only when something is locked. */
    PE_VALUES_LOCKED,
    /** Optional: previous loss-prediction vector used by PCFR+. */
    PE_VALUES_PREDICTION,
    /** Optional algorithm-global state, stored by the consumer in a reserved slot. */
    PE_VALUES_ALGORITHM_STATE,
    PE_VALUES_COUNT
} pe_value_array_t;

/** Numeric storage representations offered to configured storage adapters. */
typedef enum {
    PE_PREC_F64 = 0,
    PE_PREC_F32,
    PE_PREC_MIXED,
    PE_PREC_FIXED16,
    PE_PREC_ADAPTIVE,
    PE_PREC_COUNT
} pe_precision_mode_t;

#define PE_STORAGE_PRECISION_BIT(mode) \
    ((uint32_t)1u << (uint32_t)(mode))

/**
 * Index of slot (action, combo) inside a span.
 *
 * An infoset owns action_count * combo_count slots laid out [action][combo].
 * The vector lane carries one value per combo; the others pass combo_count 1
 * and the slab degenerates to one value per action. This is the one place that
 * knows the rule.
 */
static inline size_t pe_storage_slot_at(pe_combo_count_t combo_count,
                                        uint16_t action,
                                        pe_combo_id_t combo)
{
    return (size_t)action * (size_t)combo_count + (size_t)combo;
}

/* ------------------------------------------------------------------ *
 * Memory accounting (issue #235, phase 1)
 * ------------------------------------------------------------------ */

/**
 * Subsystem memory breakdown of one storage instance.
 *
 * Memory is a first-class performance metric for large sampled solves, so a
 * storage can attribute every byte it holds to the subsystem that owns it.
 * The categories follow issue #235: the infoset hash/index, the per-infoset
 * metadata, the value arrays (regret, average strategy, others), the decoded
 * staging spans a compact representation needs at the double-valued port
 * boundary, and a documented estimate of allocator overhead.
 *
 * storage_bytes is the total and always equals what bytes() reports.
 * bytes_per_infoset and bytes_per_strategy_slot are the derived first-class
 * figures; both are 0 when nothing is stored.
 */
/** Optional diagnostics for the RAM adaptive controller. Counts cover
 * successful dirty-span commits since this storage instance was created.
 * Restoring a checkpoint does not restore these diagnostic counters. */
typedef struct pe_storage_adaptive_usage_t
{
    uint64_t fixed16_commits;
    uint64_t f32_commits;
    uint64_t f64_commits;
    /* Successful transitions from a reduced tier back to F64. Initial F64
     * selections are included in f64_commits but excluded here. */
    uint64_t f64_fallbacks;
    /* Allocated controller block arrays, including unused capacity.
     * Excludes allocator overhead, value arrays and pointer indices. */
    size_t controller_bytes;
} pe_storage_adaptive_usage_t;

typedef struct pe_storage_memory_report_t
{
    /** Number of infosets the storage holds. */
    size_t total_infosets;

    /** Value slots across every infoset (the bytes_per_strategy_slot
     *  denominator). */
    uint64_t total_slots;

    /** The key -> id map (the open-addressed slot table). */
    size_t hash_index_bytes;

    /** Per-infoset metadata: shape, offsets, flags, and for FIXED16 the
     *  per-infoset scale vectors. */
    size_t metadata_bytes;

    /** Resident regret values, in whatever representation is selected. */
    size_t regret_bytes;

    /** Resident average-strategy values. */
    size_t average_bytes;

    /** Resident CURRENT / LOCKED arrays. */
    size_t other_values_bytes;

    /** Decoded double spans held for a compact representation at the port
     *  boundary, including the per-infoset span index arrays. */
    size_t staging_bytes;

    /** Estimated allocator overhead: one documented per-block constant for
     *  every heap block the storage owns (PE_STORAGE_ALLOC_OVERHEAD_BYTES).
     *  An estimate, not a measurement; rounding inside the allocator is not
     *  accounted for. */
    size_t allocator_overhead_bytes;

    /** The total: the sum of every category above. */
    size_t storage_bytes;

    /** storage_bytes / total_infosets; 0 when the storage is empty. */
    double bytes_per_infoset;

    /** storage_bytes / total_slots; 0 when no slot exists. */
    double bytes_per_strategy_slot;

    /* ISS-235 (phase 6): retained vs recomputable, separately.
     *
     * retained_strategy_bytes is the convergence-critical layer: hash index,
     * metadata, resident regret and strategy sums, FIXED16 scales. Dropped
     * only with the storage itself.
     *
     * recomputable_strategy_bytes is the derived layer: decoded double
     * staging spans a compact representation keeps beside the compact
     * arrays. Re-decoding is byte-exact, so a solver pass may drop it at an
     * iteration boundary without changing any result.
     */
    size_t retained_strategy_bytes;
    size_t recomputable_strategy_bytes;

    /* Solver-driven drop accounting (solver passes, ISS-235 phase 6).
     *
     * evict_calls     Solver passes that dropped recomputable state.
     * evicted_bytes   Recomputable bytes dropped across those passes
     *                 (cumulative; a span evicted twice counts twice).
     * remat_calls     Re-materialisations of spans a previous pass dropped.
     * remat_time_ms   Wall clock spent re-materialising and re-decoding,
     *                 measured in the drop accessors. The measurable CPU
     *                 cost of the trade; includes no busy time.
     */
    uint64_t evict_calls;
    uint64_t evicted_bytes;
    uint64_t remat_calls;
    double remat_time_ms;

    /* Adaptive precision state, zero for non-adaptive storage. Tier counts
     * describe the current block distribution; transition counts are
     * cumulative for the lifetime of this storage instance. */
    uint64_t adaptive_fixed16_blocks;
    uint64_t adaptive_f32_blocks;
    uint64_t adaptive_f64_blocks;
    uint64_t adaptive_promotions;
    uint64_t adaptive_demotions;
    double adaptive_max_accumulated_error_bound;
} pe_storage_memory_report_t;

/**
 * Documented per-heap-block overhead used by allocator_overhead_bytes.
 *
 * Typical 64-bit malloc implementations charge 16 bytes of header plus size
 * rounding per block. The real figure is allocator-dependent; the estimate
 * exists so a report that ignores it cannot flatter the layout.
 */
#define PE_STORAGE_ALLOC_OVERHEAD_BYTES ((size_t)16)

/* ------------------------------------------------------------------ *
 * The port
 * ------------------------------------------------------------------ */

typedef struct pe_storage_ops_t
{
    /** Short name of the adapter, for the execution plan. Never NULL. */
    const char *name;

    /*
     * What this adapter can hold.
     *
     * Not every backend can serve every shape, and pretending otherwise is
     * how a caller ends up writing into a slab that was silently truncated.
     * The legacy hash storage, for one, holds a single value per action and
     * has no place to put a writable locked strategy — its entries only grow a
     * lock array when something is actually locked, so handing one out would
     * change the entry's meaning.
     *
     * max_combo_count  Largest combo_count accepted. 1 means scalar only;
     *                  0 means no limit. resolve() refuses anything wider.
     * value_arrays     Bit set of the pe_value_array_t values served, as
     *                  1u << PE_VALUES_x. An array outside it always reads
     *                  NULL, which pe_storage_serves() is the readable way to
     *                  ask about.
     */
    pe_combo_count_t max_combo_count;
    uint8_t value_arrays;

    /**
     * Allocate an instance. `expected_infosets` is a sizing hint; 0 means
     * unknown and must remain valid.
     * @return 0 on success, -1 otherwise. *self is untouched on failure.
     */
    int (*create)(void **self, size_t expected_infosets);

    /** Release an instance. Safe on NULL. */
    void (*destroy)(void *self);

    /**
     * Id of an infoset, creating it if needed. Ids are dense and monotonic:
     * the live set is always exactly [0, count).
     * @return The id, or PE_INFOSET_ID_INVALID on refusal or failure.
     */
    pe_infoset_id_t (*resolve)(void *self, uint64_t key,
                               uint16_t action_count,
                               pe_combo_count_t combo_count,
                               int8_t street);

    /** Id of an existing infoset, or PE_INFOSET_ID_INVALID. Creates nothing. */
    pe_infoset_id_t (*find)(const void *self, uint64_t key);

    /**
     * Shape of an infoset. Any out pointer may be NULL.
     * @return 0 on success, -1 when the id is out of range.
     */
    int (*shape)(const void *self, pe_infoset_id_t id,
                 uint16_t *out_actions, pe_combo_count_t *out_combos,
                 int8_t *out_street);

    /**
     * Writable span of one value array, and its length in slots.
     *
     * Optional arrays are allocated on first request. The pointer is
     * invalidated by any later resolve() that grows the storage, so read or
     * write it before resolving anything else.
     *
     * @return The span, or NULL. `out_len` may be NULL.
     */
    double *(*values)(void *self, pe_infoset_id_t id, pe_value_array_t which,
                      size_t *out_len);

    /** Read-only form. Never allocates, so an untouched array reads NULL. */
    const double *(*values_const)(const void *self, pe_infoset_id_t id,
                                  pe_value_array_t which, size_t *out_len);

    /** Number of infosets, and the exclusive upper bound of every id. */
    size_t (*count)(const void *self);

    /** Total slots across every infoset — the length of each value array. */
    uint64_t (*slot_count)(const void *self);

    /** Bytes currently held, metadata included. */
    size_t (*bytes)(const void *self);

    /** Set and clear flags. @return 0, or -1 when the id is out of range. */
    int (*set_flags)(void *self, pe_infoset_id_t id, uint8_t set, uint8_t clear);

    /** Read flags. @return 0, or -1 when the id is out of range. */
    int (*get_flags)(const void *self, pe_infoset_id_t id, uint8_t *out);

    /** Read the stable game key of an infoset id without creating anything. */
    int (*key_at)(const void *self, pe_infoset_id_t id, uint64_t *out_key);

    /**
     * Optional subsystem memory breakdown (issue #235).
     *
     * NULL when the adapter cannot attribute its memory; metrics that query
     * through the port then carry zeros beyond what bytes() alone implies.
     * Fills *out and returns 0 on success, -1 otherwise.
     */
    int (*memory_report)(const void *self, pe_storage_memory_report_t *out);

    /**
     * Optional recomputable-state drop (issue #235, phase 6).
     *
     * A solver pass that has just applied an iteration may drop the derived
     * double staging spans of infosets acting at or beyond `min_street`
     * (streets tagged unknown always pass), after flushing them byte-exact
     * into the resident compact arrays. Dropped spans re-materialise on the
     * next access.
     *
     * Convergence-critical data is never touched, and a span a caller still
     * holds a pointer to is never dropped: pass = when no pointer is held,
     * which an iteration boundary guarantees.
     *
     * NULL when the adapter holds no derived layer (or will not honour the
     * policy); the policy is then a documented no-op for that adapter.
     * Returns 0 on success, -1 otherwise.
     */
    int (*drop_recomputable)(void *self, int min_street);

    /** Optional configured factory. A NULL callback means creation through
     * `create` supports only the adapter's historical default. */
    int (*create_configured)(void **self, size_t expected_infosets,
                             pe_precision_mode_t precision,
                             double absolute_error_budget);

    /** Bit set of precision modes accepted by create_configured(). */
    uint32_t precision_modes;

    /** Optional adaptive controller checkpoint boundary. Both callbacks are
     * required to persist PE_PREC_ADAPTIVE safely; an adapter that omits
     * either one cannot save or resume that mode. */
    int (*adaptive_state)(const void *self, pe_infoset_id_t id,
                          pe_value_array_t which,
                          struct pe_adaptive_precision_block_t *out_block,
                          double *out_fixed16_scale);
    /** Snapshot returns 0 when an array is present, 1 when absent, -1 on
     * failure. It flushes pending values without dirtying a read cache. */
    int (*adaptive_snapshot)(const void *self, pe_infoset_id_t id,
                             pe_value_array_t which, double *out_values,
                             size_t count,
                             struct pe_adaptive_precision_block_t *out_block,
                             double *out_fixed16_scale,
                             int *out_staging_dirty);
    int (*restore_adaptive_state)(void *self, pe_infoset_id_t id,
                                  pe_value_array_t which,
                                  const double *decoded_values, size_t count,
                                  const struct pe_adaptive_precision_block_t *block,
                                  double fixed16_scale, int staging_dirty);
} pe_storage_ops_t;

/** Whether an adapter advertises a precision mode. */
static inline int pe_storage_supports_precision(const pe_storage_ops_t *ops,
                                                pe_precision_mode_t precision)
{
    if (ops == NULL || (int)precision < 0 || precision >= PE_PREC_COUNT)
        return 0;
    return (ops->precision_modes & PE_STORAGE_PRECISION_BIT(precision)) != 0u;
}

/** Instantiate a storage adapter through the port. Older adapters retain only
 * their standard F64 create path; they never receive silent precision changes. */
static inline int pe_storage_create_configured(const pe_storage_ops_t *ops,
                                               void **out_self,
                                               size_t expected_infosets,
                                               pe_precision_mode_t precision,
                                               double absolute_error_budget)
{
    if (ops == NULL || out_self == NULL ||
        !pe_storage_supports_precision(ops, precision))
        return -1;
    if (ops->create_configured != NULL)
        return ops->create_configured(out_self, expected_infosets, precision,
                                      absolute_error_budget);
    if (precision == PE_PREC_F64 && ops->create != NULL)
        return ops->create(out_self, expected_infosets);
    return -1;
}

/** Whether an adapter serves a value array. */
static inline int pe_storage_serves(const pe_storage_ops_t *ops, pe_value_array_t which)
{
    if (ops == NULL || (int)which < 0 || which >= PE_VALUES_COUNT)
        return 0;
    return (ops->value_arrays & (uint8_t)(1u << (unsigned)which)) != 0;
}

/** Whether an adapter accepts an infoset this wide. */
static inline int pe_storage_accepts_width(const pe_storage_ops_t *ops,
                                           pe_combo_count_t combo_count)
{
    if (ops == NULL || combo_count == 0)
        return 0;
    return ops->max_combo_count == 0 || combo_count <= ops->max_combo_count;
}

/** Every value array, for an adapter with no restriction. */
#define PE_VALUES_ALL ((uint8_t)((1u << PE_VALUES_REGRET) | (1u << PE_VALUES_AVERAGE) \
                                 | (1u << PE_VALUES_CURRENT) | (1u << PE_VALUES_LOCKED) \
                                 | (1u << PE_VALUES_PREDICTION) \
                                 | (1u << PE_VALUES_ALGORITHM_STATE)))

/* ------------------------------------------------------------------ *
 * Adapter: RAM
 * ------------------------------------------------------------------ */

/**
 * The dense-ID storage held in the heap. The default, and the reference the
 * others are checked against.
 *
 * Shared, immutable, always valid.
 */
const pe_storage_ops_t *pe_storage_ram_ops(void);


#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_STORAGE_PORT_H */
