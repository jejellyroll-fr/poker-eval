/*
 * pe_storage.h - Dense-ID infoset storage (architecture v3, STO-01/STO-02)
 *
 * Copyright (C) 2026 poker-eval contributors
 *
 * The v2 storage is a hash of entries, each owning its own malloc'd regret and
 * average arrays. Convenient for a dynamic CPU solver and wrong for everything
 * that comes next: a pointer per infoset cannot be uploaded to a device, cannot
 * be walked by SIMD, and cannot be checkpointed without chasing every pointer.
 *
 * This replaces it with two levels. A hash maps an infoset key to a dense id,
 * and the values live in flat arrays indexed by that id. Ids are handed out in
 * order and never reused, so they are also a stable iteration order — which is
 * what makes a deterministic parallel merge and a portable checkpoint possible.
 *
 * One layout for both lanes
 * -------------------------
 * An infoset owns a contiguous slab of action_count * combo_count slots,
 * indexed [action][combo]. The vector lane (A) carries one value per combo; the
 * scalar and abstracted lanes (B) set combo_count to 1 and the slab degenerates
 * to one value per action. Nothing in the layout, the accessors or the growth
 * path distinguishes them, which is the point: the two lanes share a storage
 * rather than each getting one.
 *
 * Two deviations from architecture v3 §6, both deliberate:
 *
 *   - the sketch carries an action_offset and a combo_offset. With a
 *     contiguous slab a single base is enough, and two bases invite them to
 *     disagree. There is one, value_offset.
 *   - it types the offset as uint32_t. A turn solve with 1326 combos per
 *     infoset passes four billion slots well before it runs out of anything
 *     else, so the offset is 64-bit. Ids stay 32-bit: they count infosets, not
 *     slots.
 */

#ifndef POKER_EVAL_PE_STORAGE_H
#define POKER_EVAL_PE_STORAGE_H

#include <poker_eval/solver/pe_storage_port.h>
#include <poker_eval/solver/pe_solver_config.h>
#include <poker_eval/solver/pe_adaptive_precision.h>

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ------------------------------------------------------------------ *
 * Identity
 *
 * The id type, the flags and the value arrays live in pe_storage_port.h: code
 * written against the port must not need this header, which is what makes it
 * a port rather than a typedef over one implementation.
 * ------------------------------------------------------------------ */

typedef struct
{
    /** The hashed infoset key the game model produced. */
    uint64_t key;

    /** Base of this infoset's slab in every value array. */
    uint64_t value_offset;

    uint16_t action_count;

    /** 1 outside the vector lane. Never 0: an infoset with no value is not
        stored at all. */
    pe_combo_count_t combo_count;

    int8_t street;
    uint8_t flags;
    uint8_t reserved[2];
} pe_infoset_meta_t;

/* ------------------------------------------------------------------ *
 * The storage
 * ------------------------------------------------------------------ */

typedef struct pe_storage_t pe_storage_t;

/**
 * Create an empty storage.
 *
 * @param expected_infosets  Hint used to size the map and the metadata up
 *                           front. 0 picks a small default; a wrong hint costs
 *                           a few rehashes, never correctness.
 * @return The storage, or NULL on allocation failure.
 */
pe_storage_t *pe_storage_create(size_t expected_infosets);

/** Create storage with an explicit numeric representation. F64 preserves the
 * historical implementation; F32 stores resident values as float and
 * FIXED16 stores them as int16_t with a separately tracked scale for every
 * infoset and value array. Both compact forms use stable decoded spans at the
 * double-valued port boundary. */
pe_storage_t *pe_storage_create_with_precision(size_t expected_infosets,
                                               pe_precision_mode_t precision);

/** Create experimental per-infoset adaptive storage with an explicit absolute
 * error budget per value block. The policy starts each block in F64 and may
 * demote it to F32 or scaled int16 when its bound and action-order guard allow.
 * Unsupported representations remain resident in F64. */
pe_storage_t *pe_storage_create_adaptive(size_t expected_infosets,
                                         double absolute_error_budget);
pe_storage_t *pe_storage_create_adaptive_with_tier(
    size_t expected_infosets, double absolute_error_budget,
    pe_storage_policy_t tier);

/** Create storage with an explicit numeric representation and storage tier.
 * The tier only bites under a compact representation: F64 has no derived
 * decoded layer, so any tier answers the historical behaviour exactly. */
pe_storage_t *pe_storage_create_with_tier(size_t expected_infosets,
                                          pe_precision_mode_t precision,
                                          pe_storage_policy_t tier);

/** Short alias for pe_storage_create_with_precision(). */
pe_storage_t *pe_storage_create_precision(size_t expected_infosets,
                                          pe_precision_mode_t precision);

/** Numeric representation selected at creation time. */
pe_precision_mode_t pe_storage_precision(const pe_storage_t *storage);

/** Read adaptive diagnostics without flushing spans. Returns -1 for a
 * non-adaptive storage or invalid arguments. */
int pe_storage_adaptive_usage(const pe_storage_t *storage,
                              pe_storage_adaptive_usage_t *out);

/** Read or restore one adaptive controller block. Restore requires decoded
 * values and the fixed16 scale used to produce them, and preserves both the
 * exact representation tier and its error certificate. */
int pe_storage_adaptive_state(const pe_storage_t *storage,
                              pe_infoset_id_t id,
                              pe_value_array_t which,
                              pe_adaptive_precision_block_t *out_block,
                              double *out_fixed16_scale);
int pe_storage_adaptive_snapshot(const pe_storage_t *storage,
                                 pe_infoset_id_t id,
                                 pe_value_array_t which,
                                 double *out_values, size_t count,
                                 pe_adaptive_precision_block_t *out_block,
                                 double *out_fixed16_scale,
                                 int *out_staging_dirty);
int pe_storage_restore_adaptive_state(
    pe_storage_t *storage, pe_infoset_id_t id, pe_value_array_t which,
    const double *decoded_values, size_t count,
    const pe_adaptive_precision_block_t *block, double fixed16_scale,
    int staging_dirty);

/** Storage tier selected at creation time. */
pe_storage_policy_t pe_storage_tier(const pe_storage_t *storage);

/**
 * Drop the recomputable decoded spans of infosets acting at or beyond
 * `min_street` (streets tagged unknown always pass), flushing them
 * byte-exact into the resident compact arrays first. Only honoured under a
 * compact representation; an F64 storage answers success and drops nothing
 * because it has nothing to drop.
 *
 * @return 0 on success, -1 otherwise.
 */
int pe_storage_drop_recomputable(pe_storage_t *storage, int min_street);

/** Number of infosets currently holding a decoded span for `which`.
 * Diagnostics and telemetry; 0 for storage without spans. */
size_t pe_storage_staging_span_count(const pe_storage_t *storage,
                                     pe_value_array_t which);

/** Number of fixed16 rescalings performed after a value exceeded its prior
 * representable range. A non-zero count is diagnostic, not silent truncation. */
size_t pe_storage_fixed16_rescales(const pe_storage_t *storage);

void pe_storage_destroy(pe_storage_t *storage);

/**
 * Id of an existing infoset.
 *
 * @return Its id, or PE_INFOSET_ID_INVALID when the key is unknown.
 */
pe_infoset_id_t pe_storage_find(const pe_storage_t *storage, uint64_t key);

/**
 * Id of an infoset, creating it if needed.
 *
 * Ids are dense and monotonic: the first infoset gets 0, the next 1, and so on
 * with no gaps, so the set of live ids is always exactly [0, count).
 *
 * Resolving an existing key ignores `action_count`, `combo_count` and `street`
 * — the slab is already sized and moving it would invalidate every span handed
 * out so far. A caller that resolves the same key with a different shape gets
 * the original shape back, which pe_storage_shape_conflicts() reports.
 *
 * @return The id, or PE_INFOSET_ID_INVALID when either count is 0 or an
 *         allocation fails.
 */
pe_infoset_id_t pe_storage_resolve(pe_storage_t *storage,
                                   uint64_t key,
                                   uint16_t action_count,
                                   pe_combo_count_t combo_count,
                                   int8_t street);

/**
 * Whether a key was ever resolved with a shape other than the one stored.
 *
 * A silently ignored shape change means a caller is writing into a slab it
 * mis-measured, so the storage counts those rather than failing the call: the
 * traversal cannot usefully react mid-descent, but a solve that ends with a
 * non-zero count here has a bug worth failing on.
 */
size_t pe_storage_shape_conflicts(const pe_storage_t *storage);

/** Number of infosets, and therefore the exclusive upper bound of every id. */
size_t pe_storage_count(const pe_storage_t *storage);

/** Metadata of an infoset, or NULL when `id` is out of range. */
const pe_infoset_meta_t *pe_storage_meta(const pe_storage_t *storage,
                                         pe_infoset_id_t id);

/** Total slots across every infoset — the length of each value array. */
uint64_t pe_storage_slot_count(const pe_storage_t *storage);

/** Bytes currently held, metadata and map included. */
size_t pe_storage_bytes(const pe_storage_t *storage);

/* Estimate reserved dense storage capacity without allocating value arrays.
   Returns -1 on overflow or invalid arguments. Adaptive promotion is bounded
   conservatively. Decoded spans are
   accounted separately by the execution plan. */
int pe_storage_reserved_estimate(uint64_t infosets, uint64_t slots,
                                 pe_precision_mode_t precision, uint32_t arrays,
                                 uint64_t *out_bytes);

/**
 * Subsystem memory breakdown (issue #235, phase 1).
 *
 * Attributes every byte the storage holds to the subsystem that owns it and
 * derives the first-class bytes_per_infoset / bytes_per_strategy_slot
 * figures. storage_bytes always equals pe_storage_bytes(); the breakdown is
 * computed live, so it reflects the storage as it stands at call time.
 *
 * Does nothing when `out` is NULL; a NULL storage zeroes the report.
 */
void pe_storage_memory_report(const pe_storage_t *storage,
                              pe_storage_memory_report_t *out);

/* ------------------------------------------------------------------ *
 * Values
 * ------------------------------------------------------------------ */

/**
 * The slab of an infoset in one value array.
 *
 * The span is action_count * combo_count long and laid out [action][combo], so
 * slot (a, c) is at index a * combo_count + c. Use pe_storage_slot_at() from
 * the port header and let it be the one place that knows.
 *
 * PE_VALUES_CURRENT and PE_VALUES_LOCKED are allocated on first request, so
 * the arrays a solve never touches cost nothing.
 *
 * The pointer is invalidated by any later pe_storage_resolve() that grows the
 * arrays. Read or write it before resolving anything else.
 *
 * @return The span, or NULL when `id` is out of range, `which` is invalid, or
 *         a lazy allocation fails.
 */
double *pe_storage_values(pe_storage_t *storage,
                          pe_infoset_id_t id,
                          pe_value_array_t which);

/** Const form; never allocates, so it returns NULL for an absent array. */
const double *pe_storage_values_const(const pe_storage_t *storage,
                                      pe_infoset_id_t id,
                                      pe_value_array_t which);

/** Slots one infoset occupies in each value array. */
static inline size_t pe_storage_slab_size(const pe_infoset_meta_t *meta)
{
    return (size_t)meta->action_count * (size_t)meta->combo_count;
}

/* ------------------------------------------------------------------ *
 * Flags
 * ------------------------------------------------------------------ */

/** Set or clear flags on an infoset. Returns 0, or -1 when `id` is invalid. */
int pe_storage_set_flags(pe_storage_t *storage, pe_infoset_id_t id,
                         uint8_t set, uint8_t clear);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_STORAGE_H */
