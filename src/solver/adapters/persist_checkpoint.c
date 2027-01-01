/*
 * persist_checkpoint.c - Portable v2 checkpoint adapter (API-04)
 */

#include <poker_eval/solver/pe_persist.h>
#include <poker_eval/solver/pe_rng.h>
#include <poker_eval/solver/pe_solver_plan.h>
#include <poker_eval/solver/pe_adaptive_precision.h>

#include <stdio.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "../domain/finite_double.h"

/* Version 3 appends a length-prefixed sampler-state section after the
   entries (issue #256); version 2 files, which have none, still load.

   Version 4 (issue #281) widens the stored combo count from 16 to 32 bits so
   a full PLO4 river range of 178,365 combos round-trips intact. Version 3
   keeps its 16-bit combo field. The magic is unchanged because the version
   field, not the magic, selects the record layout. Version 5 appends
   per-array adaptive controller state to each entry. Version 6 records the
   root reach mode explicitly after the fixed header. */
#define PE_CHECKPOINT_VERSION 6u
#define PE_CHECKPOINT_MAX_SAMPLER_STATE (1u << 20)
#define PE_CHECKPOINT_ENDIAN  0x01020304u
#define PE_CHECKPOINT_MAX_ENTRIES 10000000u
#define PE_CHECKPOINT_MAGIC "PECHKPT2"
#define PE_CHECKPOINT_END "PEENDV2!"
#define PE_CHECKPOINT_HEADER_BYTES 64L

typedef struct
{
    uint64_t key;
    uint16_t actions;
    pe_combo_count_t combos;
    int8_t street;
    uint8_t flags;
    uint8_t present;
    size_t slots;
    double *values[PE_VALUES_COUNT];
    pe_adaptive_precision_block_t adaptive[PE_VALUES_COUNT];
    double fixed16_scale[PE_VALUES_COUNT];
    uint8_t staging_dirty[PE_VALUES_COUNT];
    uint8_t adaptive_present;
} checkpoint_entry_t;

static int write_bytes(FILE *file, const void *data, size_t count)
{
    return fwrite(data, 1u, count, file) == count ? 0 : -1;
}

static int read_bytes(FILE *file, void *data, size_t count)
{
    return fread(data, 1u, count, file) == count ? 0 : -1;
}

static int write_u16(FILE *file, uint16_t value)
{
    unsigned char bytes[2] = {(unsigned char)value,
                              (unsigned char)(value >> 8)};
    return write_bytes(file, bytes, sizeof(bytes));
}

static int write_u32(FILE *file, uint32_t value)
{
    unsigned char bytes[4] = {(unsigned char)value,
                              (unsigned char)(value >> 8),
                              (unsigned char)(value >> 16),
                              (unsigned char)(value >> 24)};
    return write_bytes(file, bytes, sizeof(bytes));
}

static int write_u64(FILE *file, uint64_t value)
{
    unsigned char bytes[8];
    unsigned i;
    for (i = 0u; i < 8u; ++i)
        bytes[i] = (unsigned char)(value >> (i * 8u));
    return write_bytes(file, bytes, sizeof(bytes));
}

static int read_u16(FILE *file, uint16_t *out)
{
    unsigned char bytes[2];
    if (!out || read_bytes(file, bytes, sizeof(bytes)) != 0)
        return -1;
    *out = (uint16_t)((uint16_t)bytes[0] |
                      (uint16_t)((uint16_t)bytes[1] << 8));
    return 0;
}

static int read_u32(FILE *file, uint32_t *out);

/* Combo counts are 32-bit from version 4 on; earlier files stored 16. */
static int read_combo_count(FILE *file, uint32_t version,
                            pe_combo_count_t *out)
{
    uint16_t narrow;
    if (!out)
        return -1;
    if (version >= 4u)
        return read_u32(file, out);
    if (read_u16(file, &narrow) != 0)
        return -1;
    *out = (pe_combo_count_t)narrow;
    return 0;
}

static int read_u32(FILE *file, uint32_t *out)
{
    unsigned char bytes[4];
    if (!out || read_bytes(file, bytes, sizeof(bytes)) != 0)
        return -1;
    *out = (uint32_t)bytes[0] | ((uint32_t)bytes[1] << 8) |
           ((uint32_t)bytes[2] << 16) | ((uint32_t)bytes[3] << 24);
    return 0;
}

static int read_u64(FILE *file, uint64_t *out)
{
    unsigned char bytes[8];
    uint64_t value = 0u;
    unsigned i;
    if (!out || read_bytes(file, bytes, sizeof(bytes)) != 0)
        return -1;
    for (i = 0u; i < 8u; ++i)
        value |= (uint64_t)bytes[i] << (i * 8u);
    *out = value;
    return 0;
}

static int write_double(FILE *file, double value)
{
    union { double real; uint64_t bits; } value_bits;
    value_bits.real = value;
    return write_u64(file, value_bits.bits);
}

static int read_double(FILE *file, double *out)
{
    uint64_t bits;
    if (!out || read_u64(file, &bits) != 0)
        return -1;
    {
        union { uint64_t bits; double real; } value_bits;
        value_bits.bits = bits;
        *out = value_bits.real;
    }
    return 0;
}

static uint64_t hash_bytes(uint64_t hash, const void *data, size_t count)
{
    const unsigned char *bytes = (const unsigned char *)data;
    while (count-- != 0u)
    {
        hash ^= *bytes++;
        hash *= 1099511628211ull;
    }
    return hash;
}

static int checksum_payload(FILE *file, long start, long end, uint64_t *out)
{
    unsigned char buffer[4096];
    uint64_t hash = 1469598103934665603ull;
    size_t count;
    long position;

    if (!file || !out || fseek(file, start, SEEK_SET) != 0)
        return -1;
    position = start;
    while (end < 0L || position < end)
    {
        size_t wanted = sizeof(buffer);
        if (end >= 0L && end - position < (long)wanted)
            wanted = (size_t)(end - position);
        count = fread(buffer, 1u, wanted, file);
        if (count == 0u)
            break;
        hash = hash_bytes(hash, buffer, count);
        position += (long)count;
    }
    if (ferror(file))
        return -1;
    if (end >= 0L && position != end)
        return -1;
    *out = hash;
    return 0;
}

/* Issue #274: whether the sampled best-response settings can reach the
   numbers a checkpoint records. Only the sampled lane measures through
   them: pe_solver_run_vector -- which handles every traversal the sampled
   lane does not -- measures with pe_best_response_vector_config_default()
   and records PE_BR_EXACT, so a full-tree run never reads them, and an
   explicit PE_BR_EXACT measures exactly and ignores them too. The traversal
   that runs is the one the preset expands to, not the configured field:
   every preset but CUSTOM stamps its own over it (pe_preset_expand), and
   the library default is a full-tree one. Hashing an inert field would
   refuse a checkpoint over settings the resume never reads; skipping a live
   one would let a resume change the recorded numbers in silence. */
static int config_runs_sampled_br(const pe_solver_config_t *config)
{
    pe_algorithm_config_t algo = config->algorithm;

    if (pe_preset_expand(algo.preset, &algo) != 0)
        algo = config->algorithm; /* the plan refuses this anyway */
    if (algo.traversal != PE_TRAVERSAL_EXTERNAL_SAMPLING &&
        algo.traversal != PE_TRAVERSAL_OUTCOME_SAMPLING)
        return 0;
    return config->br_mode != PE_BR_EXACT &&
           pe_br_sampling_enabled(&config->br_sampling);
}

static uint64_t hash_config(const pe_solver_config_t *config)
{
    uint64_t hash = 1469598103934665603ull;
#define HASH_FIELD(field) hash = hash_bytes(hash, &(field), sizeof(field))
    /* Checkpoints contain mathematical solver state. Backend selection,
       precision, batching, resource limits and the run limit are execution
       policy, so they may change when a checkpoint is resumed. */
    HASH_FIELD(config->algorithm.preset);
    HASH_FIELD(config->algorithm.traversal);
    HASH_FIELD(config->algorithm.regret);
    HASH_FIELD(config->algorithm.policy);
    HASH_FIELD(config->algorithm.averaging);
    HASH_FIELD(config->algorithm.pruning);
    HASH_FIELD(config->algorithm.dcfr_alpha);
    HASH_FIELD(config->algorithm.dcfr_beta);
    HASH_FIELD(config->algorithm.dcfr_gamma);
    /* The schedule changes the discount trajectory itself, so a checkpoint
       must not resume under a different one (issue #284). */
    HASH_FIELD(config->algorithm.dcfr_schedule);
    HASH_FIELD(config->algorithm.dcfr_schedule_horizon);
    if (config->algorithm.regret == PE_REGRET_PREDICTIVE_PLUS ||
        config->algorithm.preset == PE_PRESET_PCFR_PLUS ||
        config->algorithm.preset == PE_PRESET_HS_PCFR_PLUS_15 ||
        config->algorithm.preset == PE_PRESET_HS_PCFR_PLUS_30)
    {
        HASH_FIELD(config->algorithm.pcfr_schedule);
        HASH_FIELD(config->algorithm.pcfr_schedule_horizon);
    }
    if (config->algorithm.regret == PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS ||
        config->algorithm.preset == PE_PRESET_PDCFR_PLUS)
    {
        HASH_FIELD(config->algorithm.pdcfr_alpha);
        HASH_FIELD(config->algorithm.pdcfr_gamma);
    }
    if (config->algorithm.regret == PE_REGRET_WOP ||
        config->algorithm.preset == PE_PRESET_WOP_CFR)
        HASH_FIELD(config->algorithm.wop_warmup_iterations);
    if (config->algorithm.regret == PE_REGRET_VAD ||
        config->algorithm.preset == PE_PRESET_VAD_CFR)
        HASH_FIELD(config->algorithm.vad_warmup_iterations);
    if ((config->algorithm.regret == PE_REGRET_WOP ||
         config->algorithm.preset == PE_PRESET_WOP_CFR ||
         config->algorithm.regret == PE_REGRET_VAD ||
         config->algorithm.preset == PE_PRESET_VAD_CFR) &&
        config->algorithm.experimental_ablation !=
            PE_EXPERIMENTAL_ABLATION_NONE)
        HASH_FIELD(config->algorithm.experimental_ablation);
    HASH_FIELD(config->algorithm.exponential_lambda);
    HASH_FIELD(config->algorithm.averaging_delay);
    HASH_FIELD(config->algorithm.outcome_epsilon);
    /* The sampling policy changes the update distribution itself, so it is
       mathematical state, not execution policy: a standard-sampled checkpoint
       must refuse to resume under street-balanced sampling (ISS-232). */
    HASH_FIELD(config->algorithm.sampling_policy);
    HASH_FIELD(config->algorithm.street_replicates);
    /* Issue #256: the adaptive settings shape the update distribution too,
       but only under the adaptive policy; hashing them otherwise would change
       every existing checkpoint's hash for fields it never read. */
    if (config->algorithm.sampling_policy == PE_SAMPLING_ADAPTIVE_VARIANCE)
    {
        /* Field by field: the struct has padding, whose bytes are not
           state. */
        HASH_FIELD(config->algorithm.adaptive.min_samples);
        HASH_FIELD(config->algorithm.adaptive.max_samples);
        HASH_FIELD(config->algorithm.adaptive.check_interval);
        HASH_FIELD(config->algorithm.adaptive.confidence_level);
        HASH_FIELD(config->algorithm.adaptive.absolute_tolerance);
        HASH_FIELD(config->algorithm.adaptive.relative_tolerance);
    }
    HASH_FIELD(config->problem.expected_infosets);
    HASH_FIELD(config->problem.expected_actions);
    HASH_FIELD(config->problem.expected_combos);
    HASH_FIELD(config->seed);
    HASH_FIELD(config->target_exploitability_mbb);
    HASH_FIELD(config->exploitability_interval);
    HASH_FIELD(config->br_samples);
    /* Issue #257: hashed like br_samples, field by field, and only when the
       evaluation is in effect, so a checkpoint made without it keeps its
       hash. The *resolved* settings are hashed rather than the raw ones:
       writing a default out explicitly (--br-min-samples 4 for the implicit
       4) is the same configuration and must resume, where the raw fields
       would hash differently for the same behaviour. Issue #274 raised the
       default to a non-zero max_samples, which made "on" the common case and
       retired "max_samples != 0" as a proxy for "in effect": the predicate is
       now the one the solver actually applies (see config_runs_sampled_br),
       because a full-tree traversal and an explicit PE_BR_EXACT both leave
       these fields unread, and hashing them there would refuse checkpoints
       written before the default changed. */
    if (config_runs_sampled_br(config))
    {
        pe_br_sampling_config_t resolved;
        if (pe_br_sampling_resolve(&config->br_sampling, &resolved) != 0)
            resolved = config->br_sampling; /* the plan refuses this anyway */
        HASH_FIELD(resolved.min_samples);
        HASH_FIELD(resolved.max_samples);
        HASH_FIELD(resolved.check_interval);
        HASH_FIELD(resolved.confidence);
        HASH_FIELD(resolved.absolute_tolerance);
        HASH_FIELD(resolved.relative_tolerance);
    }
    /* Issue #271: hashed like br_sampling, and again only when the feature is
       in effect - a non-FIFO policy over a sampled evaluation that is on and
       that the traversal can reach - so a checkpoint made under the default
       keeps its hash, and so does one that only adds a policy nothing reads.
       The policy changes how many draws each BR decision spends, so resuming
       under a different one would not reproduce the numbers this checkpoint
       recorded. The allocation lives inside the sampled best response, so
       "in effect" is a strict subset of config_runs_sampled_br(). */
    if (config_runs_sampled_br(config) &&
        config->br_priority.policy != PE_WORK_SCHED_FIFO)
    {
        pe_work_priority_config_t resolved;
        if (pe_work_priority_resolve(&config->br_priority, &resolved) != 0)
            resolved = config->br_priority; /* the plan refuses this anyway */
        HASH_FIELD(resolved.policy);
        HASH_FIELD(resolved.min_visits);
        HASH_FIELD(resolved.epsilon);
        HASH_FIELD(resolved.buckets);
        HASH_FIELD(resolved.bucket_ratio);
        HASH_FIELD(resolved.aging_interval);
        HASH_FIELD(resolved.assumed_stderr);
    }
#undef HASH_FIELD
    return hash;
}

static void free_entries(checkpoint_entry_t *entries, size_t count)
{
    size_t i;
    if (!entries)
        return;
    for (i = 0u; i < count; ++i)
    {
        unsigned which;
        for (which = 0u; which < PE_VALUES_COUNT; ++which)
            free(entries[i].values[which]);
    }
    free(entries);
}

static int apply_entries(const checkpoint_entry_t *entries, size_t count,
                         const pe_storage_ops_t *storage, void *storage_self)
{
    size_t i;
    for (i = 0u; i < count; ++i)
    {
        pe_infoset_id_t id = storage->resolve(
            storage_self, entries[i].key, entries[i].actions,
            entries[i].combos, entries[i].street);
        uint16_t stored_actions;
        pe_combo_count_t stored_combos;
        uint8_t which;
        if (id == PE_INFOSET_ID_INVALID ||
            storage->shape(storage_self, id, &stored_actions,
                           &stored_combos, NULL) != 0 ||
            stored_actions != entries[i].actions ||
            stored_combos != entries[i].combos ||
            storage->set_flags(storage_self, id, entries[i].flags, 0u) != 0)
            return -1;
        for (which = 0u; which < PE_VALUES_COUNT; ++which)
        {
            double *values;
            if ((entries[i].present & (uint8_t)(1u << which)) == 0u)
                continue;
            values = storage->values(storage_self, id,
                                     (pe_value_array_t)which, NULL);
            if (!values)
                return -1;
            for (size_t slot = 0u; slot < entries[i].slots; ++slot)
                values[slot] = entries[i].values[which][slot];
        }
    }
    return 0;
}

static int checkpoint_load_legacy(FILE *file,
                                  const pe_solver_config_t *config,
                                  const pe_storage_ops_t *storage,
                                  void *storage_self,
                                  uint64_t *out_iteration)
{
    uint32_t version;
    uint32_t reserved;
    uint64_t capacity;
    uint64_t count64;
    uint64_t iteration;
    checkpoint_entry_t *entries = NULL;
    size_t count = 0u;
    size_t i;
    (void)config;

    if (read_bytes(file, &version, sizeof(version)) != 0 ||
        read_bytes(file, &reserved, sizeof(reserved)) != 0 ||
        read_bytes(file, &capacity, sizeof(capacity)) != 0 ||
        read_bytes(file, &count64, sizeof(count64)) != 0 ||
        read_bytes(file, &iteration, sizeof(iteration)) != 0 ||
        (version < 1u || version > 3u) ||
        capacity == 0u || (capacity & (capacity - 1u)) != 0u ||
        capacity > ((uint64_t)1u << 26) || count64 > capacity ||
        count64 > PE_CHECKPOINT_MAX_ENTRIES || count64 > SIZE_MAX)
        goto fail;
    (void)reserved;
    count = (size_t)count64;
    entries = (checkpoint_entry_t *)calloc(count, sizeof(*entries));
    if (count != 0u && !entries)
        goto fail;
    for (i = 0u; i < count; ++i)
    {
        uint32_t slots32;
        double ev_sum;
        double ev_sq_sum;
        uint64_t ev_count;
        size_t slot;
        if (read_bytes(file, &entries[i].key, sizeof(entries[i].key)) != 0 ||
            read_bytes(file, &slots32, sizeof(slots32)) != 0 ||
            read_bytes(file, &ev_sum, sizeof(ev_sum)) != 0 ||
            (version >= 2u && read_bytes(file, &ev_sq_sum,
                                         sizeof(ev_sq_sum)) != 0) ||
            read_bytes(file, &ev_count, sizeof(ev_count)) != 0 ||
            slots32 == 0u || slots32 > UINT16_MAX)
            goto fail;
        (void)ev_sum;
        (void)ev_sq_sum;
        (void)ev_count;
        entries[i].actions = (uint16_t)slots32;
        entries[i].combos = 1u;
        entries[i].street = -1;
        entries[i].present = (uint8_t)((1u << PE_VALUES_REGRET) |
                                       (1u << PE_VALUES_AVERAGE));
        if (version >= 3u)
            entries[i].present |= (uint8_t)(1u << PE_VALUES_LOCKED);
        entries[i].slots = slots32;
        entries[i].values[PE_VALUES_REGRET] = (double *)malloc(
            entries[i].slots * sizeof(double));
        entries[i].values[PE_VALUES_AVERAGE] = (double *)malloc(
            entries[i].slots * sizeof(double));
        if (!entries[i].values[PE_VALUES_REGRET] ||
            !entries[i].values[PE_VALUES_AVERAGE] ||
            read_bytes(file, entries[i].values[PE_VALUES_REGRET],
                       entries[i].slots * sizeof(double)) != 0 ||
            read_bytes(file, entries[i].values[PE_VALUES_AVERAGE],
                       entries[i].slots * sizeof(double)) != 0)
            goto fail;
        if (version >= 3u)
        {
            entries[i].values[PE_VALUES_LOCKED] = (double *)malloc(
                entries[i].slots * sizeof(double));
            if (!entries[i].values[PE_VALUES_LOCKED] ||
                read_bytes(file, entries[i].values[PE_VALUES_LOCKED],
                           entries[i].slots * sizeof(double)) != 0)
                goto fail;
        }
        for (slot = 0u; slot < entries[i].slots; ++slot)
        {
            unsigned which;
            for (which = PE_VALUES_REGRET; which <= PE_VALUES_LOCKED; ++which)
                if ((entries[i].present & (uint8_t)(1u << which)) != 0u &&
                    !pe_finite_double(entries[i].values[which][slot]))
                    goto fail;
        }
    }
    if (apply_entries(entries, count, storage, storage_self) != 0)
        goto fail;
    if (fclose(file) != 0)
    {
        file = NULL;
        goto fail;
    }
    free_entries(entries, count);
    if (out_iteration)
        *out_iteration = iteration;
    return 0;
fail:
    fclose(file);
    free_entries(entries, count);
    return -1;
}

/* Version 3 and later share the flat entry layout; version 4 widens the combo
   count to 32 bits, so the writer refuses a v3 file it cannot represent. */
static int write_combo_count(FILE *file, uint32_t version,
                             pe_combo_count_t combos)
{
    if (version >= 4u)
        return write_u32(file, combos);
    if (combos > UINT16_MAX)
        return -1;
    return write_u16(file, (uint16_t)combos);
}

static int checkpoint_save_version(void *self,
                                   const pe_persist_target_t *target,
                                   const pe_solver_config_t *config,
                                   const pe_storage_ops_t *storage,
                                   void *storage_self, uint64_t iteration,
                                   uint32_t version)
{
    FILE *file;
    size_t count;
    size_t id;
    uint64_t hash;
    uint64_t checksum;
    pe_rng_t rng;
    double *adaptive_values[PE_VALUES_COUNT] = {NULL};
    (void)self;

    if (!target || !target->path || !*target->path || !config ||
        !storage || !storage_self || !storage->count || !storage->key_at ||
        !storage->shape || !storage->values_const)
        return -1;
    if (target->weighted_priors > 1u ||
        (version < 6u && target->weighted_priors != 0u))
        return -1;
    /* Versions before 5 do not carry the controller state required to resume
       adaptive precision without resetting its error certificate. */
    if (config->execution.precision == PE_PREC_ADAPTIVE &&
        (version < 5u || !storage->adaptive_snapshot ||
         !storage->restore_adaptive_state))
        return -1;
    /* Version 2 is the pre-widening flat layout: the same records with a
       16-bit combo count and no sampler section. Version 4 is the widened
       layout without adaptive state; version 5 adds that state. */
    if (version != 2u && version != 4u && version != PE_CHECKPOINT_VERSION)
        return -1;
    count = storage->count(storage_self);
    if (count > PE_CHECKPOINT_MAX_ENTRIES)
        return -1;
    file = fopen(target->path, "w+b");
    if (!file)
        return -1;
    hash = hash_config(config);
    rng = pe_solver_rng_stream(config->seed, 0u, iteration, 0u, 0u);
    if (write_bytes(file, PE_CHECKPOINT_MAGIC, 8u) != 0 ||
        write_u32(file, version) != 0 ||
        write_u32(file, PE_CHECKPOINT_ENDIAN) != 0 ||
        write_u64(file, iteration) != 0 ||
        write_u64(file, (uint64_t)count) != 0 ||
        write_u64(file, hash) != 0 ||
        write_u64(file, target->game_hash) != 0 ||
        write_u64(file, target->tree_hash) != 0 ||
        write_u64(file, rng.state) != 0 ||
        (version >= 6u && write_u32(file, target->weighted_priors) != 0))
        goto fail;

    for (id = 0u; id < count; ++id)
    {
        uint64_t key;
        uint16_t actions;
        pe_combo_count_t combos;
        int8_t street;
        uint8_t array_mask = 0u;
        uint8_t metadata_flags = 0u;
        uint8_t which;
        size_t slots;
        pe_adaptive_precision_block_t adaptive[PE_VALUES_COUNT];
        double adaptive_scales[PE_VALUES_COUNT] = {0.0};
        uint8_t adaptive_dirty[PE_VALUES_COUNT] = {0u};
        if (storage->key_at(storage_self, (pe_infoset_id_t)id, &key) != 0 ||
            storage->shape(storage_self, (pe_infoset_id_t)id, &actions,
                           &combos, &street) != 0 || actions == 0u || combos == 0u)
            goto fail;
        slots = (size_t)actions * (size_t)combos;
        for (which = 0u; which < PE_VALUES_COUNT; ++which)
        {
            if (config->execution.precision == PE_PREC_ADAPTIVE && version >= 5u)
            {
                int snapshot_status;
                int snapshot_dirty = 0;
                adaptive_values[which] =
                    (double *)malloc(slots * sizeof(double));
                if (!adaptive_values[which])
                    goto fail;
                snapshot_status = storage->adaptive_snapshot(
                    storage_self, (pe_infoset_id_t)id,
                    (pe_value_array_t)which, adaptive_values[which], slots,
                    &adaptive[which], &adaptive_scales[which],
                    &snapshot_dirty);
                if (snapshot_status < 0)
                    goto fail;
                if (snapshot_status == 0)
                {
                    array_mask |= (uint8_t)(1u << which);
                    adaptive_dirty[which] = (uint8_t)snapshot_dirty;
                }
                else
                {
                    free(adaptive_values[which]);
                    adaptive_values[which] = NULL;
                }
            }
            else if (storage->values_const(storage_self,
                         (pe_infoset_id_t)id,
                         (pe_value_array_t)which, NULL) != NULL)
                array_mask |= (uint8_t)(1u << which);
        }
        if (write_u64(file, key) != 0 || write_u16(file, actions) != 0 ||
            write_combo_count(file, version, combos) != 0 ||
            write_bytes(file, &street, 1u) != 0 ||
            write_bytes(file, &array_mask, 1u) != 0 || write_u16(file, 0u) != 0 ||
            write_u64(file, (uint64_t)slots) != 0)
            goto fail;
        if (storage->get_flags &&
            storage->get_flags(storage_self, (pe_infoset_id_t)id,
                               &metadata_flags) != 0)
            goto fail;
        /* The flags byte in the record is written above as an array mask; the
           metadata flags follow it so old readers never confuse the two. */
        if (write_bytes(file, &metadata_flags, 1u) != 0)
            goto fail;
        for (which = 0u; which < PE_VALUES_COUNT; ++which)
        {
            const double *values = adaptive_values[which];
            size_t slot;
            if ((array_mask & (uint8_t)(1u << which)) == 0u)
                continue;
            if (!values)
                values = storage->values_const(storage_self,
                    (pe_infoset_id_t)id, (pe_value_array_t)which, NULL);
            if (!values)
                goto fail;
            for (slot = 0u; slot < slots; ++slot)
                if (!pe_finite_double(values[slot]) || write_double(file, values[slot]) != 0)
                    goto fail;
        }
        if (version >= 5u)
        {
            uint8_t adaptive_mask =
                config->execution.precision == PE_PREC_ADAPTIVE
                    ? array_mask : 0u;
            if (write_bytes(file, &adaptive_mask, 1u) != 0)
                goto fail;
            if (config->execution.precision == PE_PREC_ADAPTIVE)
            {
                for (which = 0u; which < PE_VALUES_COUNT; ++which)
                {
                    if ((array_mask & (uint8_t)(1u << which)) == 0u)
                        continue;
                    if (pe_adaptive_precision_block_validate(
                            &adaptive[which]) != 0 ||
                        !isfinite(adaptive_scales[which]) ||
                        !(adaptive_scales[which] > 0.0))
                        goto fail;
                    if (write_u32(file, (uint32_t)adaptive[which].precision) != 0 ||
                        write_double(file, adaptive[which].absolute_error_budget) != 0 ||
                        write_double(file, adaptive[which].accumulated_error_bound) != 0 ||
                        write_u64(file, adaptive[which].updates) != 0 ||
                        write_u64(file, adaptive[which].promotions) != 0 ||
                        write_u64(file, adaptive[which].demotions) != 0 ||
                        write_double(file, adaptive_scales[which]) != 0 ||
                        write_bytes(file, &adaptive_dirty[which], 1u) != 0)
                        goto fail;
                }
            }
        }
        for (which = 0u; which < PE_VALUES_COUNT; ++which)
        {
            free(adaptive_values[which]);
            adaptive_values[which] = NULL;
        }
    }
    if (version >= 3u)
    {
        /* Sampler state: its length, then its bytes (none is a length of 0).
           Inside the checksummed payload. Version 2 predates the section, and
           its reader stops after the entries. */
        size_t state_size = target->sampler_state ? target->sampler_state_size : 0u;
        if (state_size > PE_CHECKPOINT_MAX_SAMPLER_STATE ||
            write_u64(file, (uint64_t)state_size) != 0 ||
            (state_size && write_bytes(file, target->sampler_state, state_size) != 0))
            goto fail;
    }
    if (fflush(file) != 0 || checksum_payload(file, PE_CHECKPOINT_HEADER_BYTES,
                                               -1L, &checksum) != 0 ||
        fseek(file, 0L, SEEK_END) != 0 ||
        write_bytes(file, PE_CHECKPOINT_END, 8u) != 0 ||
        write_u64(file, checksum) != 0 || fflush(file) != 0)
        goto fail;
    if (fclose(file) != 0)
        return -1;
    return 0;
fail:
    for (id = 0u; id < PE_VALUES_COUNT; ++id)
    {
        free(adaptive_values[id]);
        adaptive_values[id] = NULL;
    }
    fclose(file);
    return -1;
}

static int checkpoint_load(void *self, const pe_persist_source_t *source,
                           const pe_solver_config_t *config,
                           const pe_storage_ops_t *storage, void *storage_self,
                           uint64_t *out_iteration)
{
    FILE *file;
    char magic[8];
    uint32_t version = 0u;
    uint32_t endian = 0u;
    uint64_t iteration = 0u;
    uint64_t count64 = 0u;
    uint64_t stored_hash = 0u;
    uint64_t stored_game_hash = 0u;
    uint64_t stored_tree_hash = 0u;
    uint64_t stored_rng_state = 0u;
    uint64_t stored_checksum = 0u;
    checkpoint_entry_t *entries = NULL;
    unsigned char *sampler_state = NULL;
    uint64_t sampler_state_size = 0u;
    size_t count = 0u;
    size_t i;
    (void)self;

    if (source && source->sampler_state_size)
        *source->sampler_state_size = 0u;
    if (!source || !source->path || !*source->path || !config ||
        !storage || !storage_self || !storage->resolve || !storage->shape ||
        !storage->values || !storage->set_flags)
        return -1;
    if (source->weighted_priors > 1u)
        return -1;
    /* Adaptive mode needs a v5 record and an adapter that can restore its
       representation and policy state through the storage port. */
    if (config->execution.precision == PE_PREC_ADAPTIVE &&
        (!storage->adaptive_snapshot ||
         !storage->restore_adaptive_state))
        return -1;
    file = fopen(source->path, "rb");
    if (!file)
        return -1;
    if (read_bytes(file, magic, sizeof(magic)) != 0)
        goto fail;
    if (memcmp(magic, "CFRCHKPT", sizeof(magic)) == 0)
    {
        if (config->execution.precision == PE_PREC_ADAPTIVE ||
            source->weighted_priors != 0u)
            goto fail;
        return checkpoint_load_legacy(file, config, storage, storage_self,
                                      out_iteration);
    }
    if (read_u32(file, &version) != 0 || read_u32(file, &endian) != 0 ||
        read_u64(file, &iteration) != 0 || read_u64(file, &count64) != 0 ||
        read_u64(file, &stored_hash) != 0 ||
        read_u64(file, &stored_game_hash) != 0 ||
        read_u64(file, &stored_tree_hash) != 0 ||
        read_u64(file, &stored_rng_state) != 0 ||
        memcmp(magic, PE_CHECKPOINT_MAGIC, sizeof(magic)) != 0 ||
        (version < 2u || version > PE_CHECKPOINT_VERSION) ||
        (config->execution.precision == PE_PREC_ADAPTIVE && version < 5u) ||
        endian != PE_CHECKPOINT_ENDIAN ||
        stored_hash != hash_config(config) ||
        stored_game_hash != source->game_hash ||
        stored_tree_hash != source->tree_hash ||
        count64 > PE_CHECKPOINT_MAX_ENTRIES || count64 > SIZE_MAX)
        goto fail;
    {
        uint32_t weighted_priors = 0u;
        if ((version >= 6u && read_u32(file, &weighted_priors) != 0) ||
            weighted_priors != source->weighted_priors)
            goto fail;
    }
    {
        pe_rng_t expected_rng = pe_solver_rng_stream(
            config->seed, 0u, iteration, 0u, 0u);
        if (stored_rng_state != expected_rng.state)
            goto fail;
    }
    count = (size_t)count64;
    entries = (checkpoint_entry_t *)calloc(count, sizeof(*entries));
    if (count != 0u && !entries)
        goto fail;

    for (i = 0u; i < count; ++i)
    {
        uint16_t reserved16 = 0u;
        uint8_t array_mask = 0u;
        uint8_t metadata_flags = 0u;
        uint8_t which;
        size_t slot;
        if (read_u64(file, &entries[i].key) != 0 ||
            read_u16(file, &entries[i].actions) != 0 ||
            read_combo_count(file, version, &entries[i].combos) != 0 ||
            read_bytes(file, &entries[i].street, 1u) != 0 ||
            read_bytes(file, &array_mask, 1u) != 0 ||
            read_u16(file, &reserved16) != 0 || read_u64(file, &count64) != 0 ||
            read_bytes(file, &metadata_flags, 1u) != 0 ||
            reserved16 != 0u || entries[i].actions == 0u ||
            entries[i].combos == 0u ||
            count64 != (uint64_t)entries[i].actions * entries[i].combos ||
            array_mask == 0u)
            goto fail;
        entries[i].present = array_mask;
        entries[i].flags = metadata_flags;
        entries[i].slots = (size_t)count64;
        for (which = 0u; which < PE_VALUES_COUNT; ++which)
        {
            if ((array_mask & (uint8_t)(1u << which)) == 0u)
                continue;
            entries[i].values[which] = (double *)malloc(
                entries[i].slots * sizeof(double));
            if (!entries[i].values[which])
                goto fail;
            for (slot = 0u; slot < entries[i].slots; ++slot)
                if (read_double(file, &entries[i].values[which][slot]) != 0 ||
                    !pe_finite_double(entries[i].values[which][slot]))
                    goto fail;
        }
        if (version >= 5u)
        {
            uint8_t adaptive_mask = 0u;
            if (read_bytes(file, &adaptive_mask, 1u) != 0 ||
                (adaptive_mask & (uint8_t)~array_mask) != 0u)
                goto fail;
            for (which = 0u; which < PE_VALUES_COUNT; ++which)
            {
                uint32_t precision;
                pe_adaptive_precision_block_t *block =
                    &entries[i].adaptive[which];
                if ((adaptive_mask & (uint8_t)(1u << which)) == 0u)
                    continue;
                if (read_u32(file, &precision) != 0 ||
                    precision >= PE_PREC_COUNT ||
                    read_double(file, &block->absolute_error_budget) != 0 ||
                    read_double(file, &block->accumulated_error_bound) != 0 ||
                    read_u64(file, &block->updates) != 0 ||
                    read_u64(file, &block->promotions) != 0 ||
                    read_u64(file, &block->demotions) != 0 ||
                    read_double(file, &entries[i].fixed16_scale[which]) != 0 ||
                    read_bytes(file, &entries[i].staging_dirty[which], 1u) != 0 ||
                    entries[i].staging_dirty[which] > 1u)
                    goto fail;
                block->precision = (pe_precision_mode_t)precision;
                if (pe_adaptive_precision_block_validate(block) != 0 ||
                    !isfinite(entries[i].fixed16_scale[which]) ||
                    !(entries[i].fixed16_scale[which] > 0.0))
                    goto fail;
            }
            if (config->execution.precision == PE_PREC_ADAPTIVE)
            {
                if (adaptive_mask != array_mask)
                    goto fail;
            }
            entries[i].adaptive_present = adaptive_mask;
        }
    }
    if (version >= 3u)
    {
        if (read_u64(file, &sampler_state_size) != 0 ||
            sampler_state_size > PE_CHECKPOINT_MAX_SAMPLER_STATE)
            goto fail;
        if (sampler_state_size)
        {
            sampler_state = (unsigned char *)malloc((size_t)sampler_state_size);
            if (!sampler_state ||
                read_bytes(file, sampler_state, (size_t)sampler_state_size) != 0)
                goto fail;
        }
    }
    {
        long footer_position = ftell(file);
        char footer[8];
        uint64_t checksum = 0u;
        unsigned char trailing;
        size_t trailing_count;
        if (footer_position < PE_CHECKPOINT_HEADER_BYTES ||
            read_bytes(file, footer, sizeof(footer)) != 0 ||
            read_u64(file, &stored_checksum) != 0 ||
            memcmp(footer, PE_CHECKPOINT_END, sizeof(footer)) != 0 ||
            checksum_payload(file, PE_CHECKPOINT_HEADER_BYTES, footer_position,
                             &checksum) != 0 ||
            checksum != stored_checksum || fseek(file, 0L, SEEK_END) != 0)
            goto fail;
        trailing_count = fread(&trailing, 1u, 1u, file);
        if (trailing_count != 0u || ferror(file))
            goto fail;
    }
    if (fclose(file) != 0)
    {
        file = NULL;
        goto fail;
    }
    /* Verified by the checksum: hand the sampler state back when the caller
       asked for it and it fits; otherwise it is skipped. */
    if (sampler_state && source->sampler_state && source->sampler_state_size &&
        sampler_state_size <= source->sampler_state_capacity)
    {
        unsigned char *dst = (unsigned char *)source->sampler_state;
        for (size_t b = 0u; b < (size_t)sampler_state_size; ++b)
            dst[b] = sampler_state[b];
        *source->sampler_state_size = (size_t)sampler_state_size;
    }
    free(sampler_state);
    sampler_state = NULL;
    for (i = 0u; i < count; ++i)
    {
        pe_infoset_id_t id = storage->resolve(
            storage_self, entries[i].key, entries[i].actions,
            entries[i].combos, entries[i].street);
        uint16_t stored_actions;
        pe_combo_count_t stored_combos;
        uint8_t which;
        if (id == PE_INFOSET_ID_INVALID ||
            storage->shape(storage_self, id, &stored_actions,
                           &stored_combos, NULL) != 0 ||
            stored_actions != entries[i].actions ||
            stored_combos != entries[i].combos ||
            storage->set_flags(storage_self, id, entries[i].flags, 0u) != 0)
            goto apply_fail;
        for (which = 0u; which < PE_VALUES_COUNT; ++which)
        {
            double *values;
            if ((entries[i].present & (uint8_t)(1u << which)) == 0u)
                continue;
            if (config->execution.precision == PE_PREC_ADAPTIVE)
            {
                if (!storage->restore_adaptive_state ||
                    (entries[i].adaptive_present &
                     (uint8_t)(1u << which)) == 0u ||
                    storage->restore_adaptive_state(
                        storage_self, id, (pe_value_array_t)which,
                        entries[i].values[which], entries[i].slots,
                        &entries[i].adaptive[which],
                        entries[i].fixed16_scale[which],
                        (int)entries[i].staging_dirty[which]) != 0)
                    goto apply_fail;
            }
            else
            {
                values = storage->values(storage_self, id,
                                         (pe_value_array_t)which, NULL);
                if (!values)
                    goto apply_fail;
                for (size_t slot = 0u; slot < entries[i].slots; ++slot)
                    values[slot] = entries[i].values[which][slot];
            }
        }
    }
    free_entries(entries, count);
    if (out_iteration)
        *out_iteration = iteration;
    return 0;
apply_fail:
    free_entries(entries, count);
    return -1;
fail:
    if (file)
        fclose(file);
    free(sampler_state);
    free_entries(entries, count);
    return -1;
}

static int checkpoint_save(void *self, const pe_persist_target_t *target,
                           const pe_solver_config_t *config,
                           const pe_storage_ops_t *storage, void *storage_self,
                           uint64_t iteration)
{
    return checkpoint_save_version(self, target, config, storage,
                                   storage_self, iteration,
                                   PE_CHECKPOINT_VERSION);
}

static int checkpoint_save_v2(void *self, const pe_persist_target_t *target,
                              const pe_solver_config_t *config,
                              const pe_storage_ops_t *storage,
                              void *storage_self, uint64_t iteration)
{
    return checkpoint_save_version(self, target, config, storage,
                                   storage_self, iteration, 2u);
}

const pe_persist_ops_t *pe_persist_checkpoint_ops(void)
{
    static const pe_persist_ops_t ops = {
        "checkpoint-v2",
        checkpoint_save,
        checkpoint_load
    };
    return &ops;
}

const pe_persist_ops_t *pe_persist_checkpoint_ops_versioned(uint32_t version)
{
    static const pe_persist_ops_t v2 = {
        "checkpoint-v2-writer",
        checkpoint_save_v2,
        checkpoint_load
    };
    if (version == PE_CHECKPOINT_VERSION)
        return pe_persist_checkpoint_ops();
    if (version == 2u)
        return &v2;
    return NULL;
}
