/*
 * storage_ram.c - RAM adapter for the storage port (STO-03)
 *
 * Copyright (C) 2026 poker-eval contributors
 *
 * Binds the dense-ID storage to pe_storage_ops_t. Thin on purpose: the port
 * was shaped around what that storage already does, so most of this file is
 * one call per operation.
 *
 * The two places it is not thin are the ones worth reading. values() has to
 * report the span length, which the concrete storage exposes through the
 * metadata rather than the accessor; and find() and the const accessors take a
 * const void *, so the casts back are gathered here instead of being scattered
 * through the domain.
 */

#include <poker_eval/solver/pe_storage.h>
#include <poker_eval/solver/pe_storage_port.h>

#include "storage_ram.h"

#include <stddef.h>

static int ram_create(void **self, size_t expected_infosets)
{
    pe_storage_t *s;

    if (!self)
        return -1;

    s = pe_storage_create(expected_infosets);
    if (!s)
        return -1;

    *self = s;
    return 0;
}

static int ram_create_configured(void **self, size_t expected_infosets,
                                pe_precision_mode_t precision,
                                double absolute_error_budget)
{
    pe_storage_t *storage;
    if (!self)
        return -1;
    if (precision == PE_PREC_ADAPTIVE)
        storage = pe_storage_create_adaptive(expected_infosets,
                                             absolute_error_budget);
    else if (precision == PE_PREC_F64 || precision == PE_PREC_F32 ||
             precision == PE_PREC_FIXED16)
        storage = pe_storage_create_with_precision(expected_infosets, precision);
    else
        return -1;
    if (!storage)
        return -1;
    *self = storage;
    return 0;
}

pe_storage_t *pe_storage_ram_create_with_precision(
    size_t expected_infosets, pe_precision_mode_t precision)
{
    return pe_storage_create_with_precision(expected_infosets, precision);
}

pe_storage_t *pe_storage_ram_create_with_tier(
    size_t expected_infosets, pe_precision_mode_t precision,
    pe_storage_policy_t tier)
{
    return pe_storage_create_with_tier(expected_infosets, precision, tier);
}

pe_storage_t *pe_storage_ram_create_adaptive_with_tier(
    size_t expected_infosets, double absolute_error_budget,
    pe_storage_policy_t tier)
{
    return pe_storage_create_adaptive_with_tier(expected_infosets,
                                                absolute_error_budget, tier);
}

static void ram_destroy(void *self)
{
    pe_storage_destroy((pe_storage_t *)self);
}

static pe_infoset_id_t ram_resolve(void *self, uint64_t key,
                                   uint16_t action_count, pe_combo_count_t combo_count,
                                   int8_t street)
{
    return pe_storage_resolve((pe_storage_t *)self, key, action_count,
                              combo_count, street);
}

static pe_infoset_id_t ram_find(const void *self, uint64_t key)
{
    return pe_storage_find((const pe_storage_t *)self, key);
}

static int ram_shape(const void *self, pe_infoset_id_t id,
                     uint16_t *out_actions, pe_combo_count_t *out_combos,
                     int8_t *out_street)
{
    const pe_infoset_meta_t *meta =
        pe_storage_meta((const pe_storage_t *)self, id);

    if (!meta)
        return -1;

    if (out_actions)
        *out_actions = meta->action_count;
    if (out_combos)
        *out_combos = meta->combo_count;
    if (out_street)
        *out_street = meta->street;
    return 0;
}

static double *ram_values(void *self, pe_infoset_id_t id,
                          pe_value_array_t which, size_t *out_len)
{
    pe_storage_t *s = (pe_storage_t *)self;
    const pe_infoset_meta_t *meta = pe_storage_meta(s, id);
    double *span;

    if (!meta)
        return NULL;

    span = pe_storage_values(s, id, which);
    if (!span)
        return NULL;

    if (out_len)
        *out_len = pe_storage_slab_size(meta);
    return span;
}

static const double *ram_values_const(const void *self, pe_infoset_id_t id,
                                      pe_value_array_t which, size_t *out_len)
{
    const pe_storage_t *s = (const pe_storage_t *)self;
    const pe_infoset_meta_t *meta = pe_storage_meta(s, id);
    const double *span;

    if (!meta)
        return NULL;

    span = pe_storage_values_const(s, id, which);
    if (!span)
        return NULL;

    if (out_len)
        *out_len = pe_storage_slab_size(meta);
    return span;
}

static size_t ram_count(const void *self)
{
    return pe_storage_count((const pe_storage_t *)self);
}

static int ram_key_at(const void *self, pe_infoset_id_t id, uint64_t *out_key)
{
    const pe_infoset_meta_t *meta =
        pe_storage_meta((const pe_storage_t *)self, id);
    if (!meta || !out_key)
        return -1;
    *out_key = meta->key;
    return 0;
}

static uint64_t ram_slot_count(const void *self)
{
    return pe_storage_slot_count((const pe_storage_t *)self);
}

static size_t ram_bytes(const void *self)
{
    return pe_storage_bytes((const pe_storage_t *)self);
}

static int ram_memory_report(const void *self, pe_storage_memory_report_t *out)
{
    pe_storage_memory_report((const pe_storage_t *)self, out);
    return out ? 0 : -1;
}

static int ram_drop_recomputable(void *self, int min_street)
{
    return pe_storage_drop_recomputable((pe_storage_t *)self, min_street);
}

static int ram_set_flags(void *self, pe_infoset_id_t id, uint8_t set, uint8_t clear)
{
    return pe_storage_set_flags((pe_storage_t *)self, id, set, clear);
}

static int ram_get_flags(const void *self, pe_infoset_id_t id, uint8_t *out)
{
    const pe_infoset_meta_t *meta =
        pe_storage_meta((const pe_storage_t *)self, id);

    if (!meta)
        return -1;
    if (out)
        *out = meta->flags;
    return 0;
}

static int ram_adaptive_state(const void *self, pe_infoset_id_t id,
                              pe_value_array_t which,
                              pe_adaptive_precision_block_t *out_block,
                              double *out_fixed16_scale)
{
    return pe_storage_adaptive_state((const pe_storage_t *)self, id, which,
                                     out_block, out_fixed16_scale);
}

static int ram_adaptive_snapshot(
    const void *self, pe_infoset_id_t id, pe_value_array_t which,
    double *out_values, size_t count,
    pe_adaptive_precision_block_t *out_block, double *out_fixed16_scale,
    int *out_staging_dirty)
{
    return pe_storage_adaptive_snapshot((const pe_storage_t *)self, id, which,
                                        out_values, count, out_block,
                                        out_fixed16_scale, out_staging_dirty);
}

static int ram_restore_adaptive_state(
    void *self, pe_infoset_id_t id, pe_value_array_t which,
    const double *decoded_values, size_t count,
    const pe_adaptive_precision_block_t *block, double fixed16_scale,
    int staging_dirty)
{
    return pe_storage_restore_adaptive_state((pe_storage_t *)self, id, which,
                                             decoded_values, count, block,
                                             fixed16_scale, staging_dirty);
}

static const pe_storage_ops_t k_ram_ops = {
    "ram",
    0,                  /* no width limit: this is the vector lane's storage */
    PE_VALUES_ALL,
    ram_create,
    ram_destroy,
    ram_resolve,
    ram_find,
    ram_shape,
    ram_values,
    ram_values_const,
    ram_count,
    ram_slot_count,
    ram_bytes,
    ram_set_flags,
    ram_get_flags,
    ram_key_at,
    ram_memory_report,
    ram_drop_recomputable,
    ram_create_configured,
    PE_STORAGE_PRECISION_BIT(PE_PREC_F64) |
        PE_STORAGE_PRECISION_BIT(PE_PREC_F32) |
        PE_STORAGE_PRECISION_BIT(PE_PREC_FIXED16) |
        PE_STORAGE_PRECISION_BIT(PE_PREC_ADAPTIVE),
    ram_adaptive_state,
    ram_adaptive_snapshot,
    ram_restore_adaptive_state
};

const pe_storage_ops_t *pe_storage_ram_ops(void)
{
    return &k_ram_ops;
}
