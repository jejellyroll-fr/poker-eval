/*
 * pe_regret_metal.m - the whole Objective-C surface of the Metal backend.
 *
 * Everything above this file is C and sees only pe_regret_metal.h. The point
 * of keeping this bridge this small is that the solver never learns what a
 * MTLDevice is.
 *
 * Unified memory is the reason this backend is worth having on Apple silicon
 * rather than treating the GPU as a PCIe device. Buffers are created with
 * newBufferWithBytesNoCopy: over the caller's own pages where alignment
 * allows, so the regret arrays are not copied to a device and back -- the GPU
 * reads and writes the host allocation directly. Where the pointer is not page
 * aligned, which the C allocator gives no way to require, a shared-storage
 * buffer is used instead and the copy is a memcpy within one memory system,
 * not a transfer across a bus.
 *
 * The optional persistent-buffer mode keeps those input and copied state
 * allocations in the context between dispatches. The mapped no-copy path
 * never allocates persistent storage, so it stays free of double counting.
 */

#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

#include <poker_eval/gpu/pe_regret_metal.h>
#include "pe_regret_metal_source.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define PE_METAL_STATE_CACHE_COUNT 3u
#define PE_METAL_INPUT_CACHE_COUNT 6u
#define PE_METAL_STATE_REGRET 0u
#define PE_METAL_STATE_AVERAGE 1u
#define PE_METAL_STATE_STRATEGY 2u
#define PE_METAL_INPUT_STRATEGY_REGRETS 0u
#define PE_METAL_INPUT_STRATEGY_OFFSETS 1u
#define PE_METAL_INPUT_STRATEGY_ACTIONS 2u
#define PE_METAL_INPUT_UPDATE_SLOTS 3u
#define PE_METAL_INPUT_UPDATE_REGRETS 4u
#define PE_METAL_INPUT_UPDATE_AVERAGES 5u

/* Held as CFTypeRef, which is what CFBridgingRetain returns and what
   CFRelease takes, so the ownership transfer needs no cast in either
   direction. The struct is opaque to every caller. */
typedef struct
{
    CFTypeRef buffer; /* retained id<MTLBuffer>, or NULL */
    const void *host;
    size_t capacity;
    size_t mapped_length; /* nonzero only for a no-copy mapped state slot */
    int owned;            /* 1 when the allocation belongs to this cache slot */
} pe_metal_cache_slot_t;

struct pe_regret_metal_context_t
{
    CFTypeRef device;   /* id<MTLDevice>                */
    CFTypeRef queue;    /* id<MTLCommandQueue>          */
    CFTypeRef strategy; /* id<MTLComputePipelineState>  */
    CFTypeRef update;   /* id<MTLComputePipelineState>  */
    CFTypeRef cfr;      /* id<MTLComputePipelineState>  */
    pe_metal_cache_slot_t states[PE_METAL_STATE_CACHE_COUNT];
    pe_metal_cache_slot_t inputs[PE_METAL_INPUT_CACHE_COUNT];
    size_t page_size;
    size_t owned_persistent_bytes;
    size_t mapped_persistent_bytes;
    int reuse_buffers;
    pe_regret_metal_info_t info;
    pe_regret_metal_metrics_t metrics;
};

/* A buffer over caller memory when the pointer is page aligned, a shared copy
   otherwise. `owned` says which, so the result knows whether to copy back. */
typedef struct
{
    id<MTLBuffer> buffer;
    int owned;
    void *host;
    size_t length;
} pe_metal_span_t;

static double pe_metal_now(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static void pe_metal_copy_text(char *dst, size_t cap, const char *src)
{
    size_t length;

    if (dst == NULL || cap == 0u)
        return;
    memset(dst, 0, cap);
    if (src == NULL)
        return;
    length = strlen(src);
    if (length >= cap)
        length = cap - 1u;
    memcpy(dst, src, length);
}

static void pe_metal_cache_release(pe_metal_cache_slot_t *slot)
{
    if (slot->buffer != NULL)
        CFRelease(slot->buffer);
    slot->buffer = NULL;
    slot->host = NULL;
    slot->capacity = 0u;
    slot->mapped_length = 0u;
    slot->owned = 0;
}

static void pe_metal_sync_memory_metrics(pe_regret_metal_context_t *ctx)
{
    ctx->metrics.owned_buffer_bytes = (uint64_t)ctx->owned_persistent_bytes;
    ctx->metrics.peak_owned_buffer_bytes =
        ctx->metrics.peak_owned_buffer_bytes >
                (uint64_t)ctx->owned_persistent_bytes
            ? ctx->metrics.peak_owned_buffer_bytes
            : (uint64_t)ctx->owned_persistent_bytes;
    ctx->metrics.mapped_bytes = (uint64_t)ctx->mapped_persistent_bytes;
    ctx->metrics.unique_resident_bytes =
        (uint64_t)sizeof(*ctx) + (uint64_t)ctx->owned_persistent_bytes;
}

static void pe_metal_note_transient(pe_regret_metal_context_t *ctx,
                                    size_t transient_bytes,
                                    size_t transient_mapped_bytes)
{
    uint64_t active_owned =
        (uint64_t)ctx->owned_persistent_bytes + (uint64_t)transient_bytes;
    if (active_owned > ctx->metrics.peak_owned_buffer_bytes)
        ctx->metrics.peak_owned_buffer_bytes = active_owned;
    if ((uint64_t)transient_bytes > ctx->metrics.peak_transient_buffer_bytes)
        ctx->metrics.peak_transient_buffer_bytes = (uint64_t)transient_bytes;
    if ((uint64_t)transient_mapped_bytes >
        ctx->metrics.peak_transient_mapped_bytes)
        ctx->metrics.peak_transient_mapped_bytes =
            (uint64_t)transient_mapped_bytes;
}

static id<MTLBuffer> pe_metal_input(pe_regret_metal_context_t *ctx,
                                    id<MTLDevice> device, size_t cache_index,
                                    const void *host, size_t length,
                                    size_t *transient_bytes)
{
    id<MTLBuffer> buffer;
    pe_metal_cache_slot_t *slot;

    if (length == 0u)
        return nil;
    if (!ctx->reuse_buffers)
    {
        buffer = [device newBufferWithBytes:host
                                     length:length
                                    options:MTLResourceStorageModeShared];
        if (buffer != nil)
        {
            *transient_bytes += length;
            ctx->metrics.host_to_device_bytes += length;
        }
        return buffer;
    }
    slot = &ctx->inputs[cache_index];
    if (slot->buffer != NULL && slot->owned && slot->capacity >= length)
    {
        buffer = (__bridge id<MTLBuffer>)slot->buffer;
        memcpy([buffer contents], host, length);
        ctx->metrics.host_to_device_bytes += length;
        return buffer;
    }
    if (slot->owned)
        ctx->owned_persistent_bytes -= slot->capacity;
    pe_metal_cache_release(slot);
    buffer = [device newBufferWithBytes:host
                                 length:length
                                options:MTLResourceStorageModeShared];
    if (buffer == nil)
        return nil;
    slot->buffer = CFBridgingRetain(buffer);
    slot->capacity = length;
    slot->owned = 1;
    ctx->owned_persistent_bytes += length;
    ctx->metrics.host_to_device_bytes += length;
    pe_metal_sync_memory_metrics(ctx);
    return buffer;
}

static pe_metal_span_t pe_metal_state_span(pe_regret_metal_context_t *ctx,
                                           id<MTLDevice> device,
                                           size_t cache_index, void *host,
                                           size_t length,
                                           size_t *transient_bytes,
                                           size_t *transient_mapped_bytes)
{
    pe_metal_span_t span = {nil, 0, host, length};
    pe_metal_cache_slot_t *slot;

    if (length == 0u)
        return span;
    if (ctx->reuse_buffers)
    {
        slot = &ctx->states[cache_index];
        if (slot->buffer != NULL && slot->mapped_length != 0u &&
            slot->host == host && slot->capacity >= length)
        {
            span.buffer = (__bridge id<MTLBuffer>)slot->buffer;
            return span;
        }
        if (slot->buffer != NULL && slot->owned &&
            slot->mapped_length == 0u && slot->capacity >= length)
        {
            span.buffer = (__bridge id<MTLBuffer>)slot->buffer;
            memcpy([span.buffer contents], host, length);
            span.owned = 1;
            ctx->metrics.host_to_device_bytes += length;
            return span;
        }
    }
    if (((uintptr_t)host % ctx->page_size) == 0u)
    {
        size_t rounded =
            ((length + ctx->page_size - 1u) / ctx->page_size) * ctx->page_size;
        id<MTLBuffer> mapped = [device
            newBufferWithBytesNoCopy:host
                              length:rounded
                             options:MTLResourceStorageModeShared
                         deallocator:nil];
        if (mapped != nil)
        {
            if (ctx->reuse_buffers)
            {
                slot = &ctx->states[cache_index];
                if (slot->owned)
                    ctx->owned_persistent_bytes -= slot->capacity;
                if (slot->mapped_length != 0u)
                    ctx->mapped_persistent_bytes -= slot->mapped_length;
                pe_metal_cache_release(slot);
                slot->buffer = CFBridgingRetain(mapped);
                slot->host = host;
                slot->capacity = rounded;
                slot->mapped_length = length;
                slot->owned = 0;
                ctx->mapped_persistent_bytes += length;
                pe_metal_sync_memory_metrics(ctx);
            }
            else
            {
                *transient_mapped_bytes += length;
            }
            span.buffer = mapped;
            return span;
        }
    }
    span.buffer = [device newBufferWithBytes:host
                                      length:length
                                     options:MTLResourceStorageModeShared];
    span.owned = 1;
    if (span.buffer == nil)
        return span;
    ctx->metrics.host_to_device_bytes += length;
    if (ctx->reuse_buffers)
    {
        slot = &ctx->states[cache_index];
        if (slot->owned)
            ctx->owned_persistent_bytes -= slot->capacity;
        if (slot->mapped_length != 0u)
            ctx->mapped_persistent_bytes -= slot->mapped_length;
        pe_metal_cache_release(slot);
        slot->buffer = CFBridgingRetain(span.buffer);
        slot->capacity = length;
        slot->owned = 1;
        ctx->owned_persistent_bytes += length;
        pe_metal_sync_memory_metrics(ctx);
    }
    else
    {
        *transient_bytes += length;
    }
    return span;
}

static void pe_metal_writeback(pe_regret_metal_context_t *ctx,
                               pe_metal_span_t *span)
{
    if (span->owned && span->buffer != nil && span->length != 0u)
    {
        memcpy(span->host, [span->buffer contents], span->length);
        ctx->metrics.device_to_host_bytes += span->length;
    }
}

pe_regret_metal_context_t *pe_regret_metal_create(void)
{
    pe_regret_metal_options_t options = {1};

    return pe_regret_metal_create_with_options(&options);
}

pe_regret_metal_context_t *pe_regret_metal_create_with_options(
    const pe_regret_metal_options_t *options)
{
    pe_regret_metal_context_t *ctx;
    @autoreleasepool
    {
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        id<MTLCommandQueue> queue;
        id<MTLLibrary> library;
        NSError *error = nil;
        id<MTLComputePipelineState> strategy;
        id<MTLComputePipelineState> update;
        id<MTLComputePipelineState> cfr;
        double compile_start;

        if (device == nil)
            return NULL;
        queue = [device newCommandQueue];
        if (queue == nil)
            return NULL;
        compile_start = pe_metal_now();
        library = [device
            newLibraryWithSource:[NSString stringWithUTF8String:
                                      kPeRegretMetalSource]
                         options:nil
                           error:&error];
        if (library == nil)
            return NULL;
        strategy = [device newComputePipelineStateWithFunction:
            [library newFunctionWithName:@"pe_strategy_batch_kernel"]
                                                         error:&error];
        update = [device newComputePipelineStateWithFunction:
            [library newFunctionWithName:@"pe_apply_update_batch_kernel"]
                                                       error:&error];
        cfr = [device newComputePipelineStateWithFunction:
            [library newFunctionWithName:@"pe_apply_cfr_update_kernel"]
                                                     error:&error];
        if (strategy == nil || update == nil || cfr == nil)
            return NULL;
        ctx = (pe_regret_metal_context_t *)calloc(1u, sizeof(*ctx));
        if (ctx == NULL)
            return NULL;
        /* Each retain here is balanced by a CFRelease in destroy. */
        ctx->device = CFBridgingRetain(device);
        ctx->queue = CFBridgingRetain(queue);
        ctx->strategy = CFBridgingRetain(strategy);
        ctx->update = CFBridgingRetain(update);
        ctx->cfr = CFBridgingRetain(cfr);
        ctx->page_size = (size_t)getpagesize();
        ctx->reuse_buffers = options == NULL || options->reuse_buffers != 0;
        ctx->info.compilation_seconds = pe_metal_now() - compile_start;
        pe_metal_copy_text(ctx->info.name, sizeof(ctx->info.name),
                           [[device name] UTF8String]);
        pe_metal_copy_text(
            ctx->info.os_version, sizeof(ctx->info.os_version),
            [[[NSProcessInfo processInfo] operatingSystemVersionString]
                UTF8String]);
        ctx->info.unified_memory = 0;
        if (@available(macOS 10.15, *))
            ctx->info.unified_memory = [device hasUnifiedMemory] ? 1 : 0;
        ctx->info.storage_precision_bits = 32;
        ctx->info.arithmetic_precision_bits = 32;
        ctx->info.native_fp64_supported = 0;
        ctx->info.page_size = ctx->page_size;
        ctx->metrics.compilation_seconds = ctx->info.compilation_seconds;
        pe_metal_sync_memory_metrics(ctx);
    }
    return ctx;
}

void pe_regret_metal_destroy(pe_regret_metal_context_t *ctx)
{
    size_t i;

    if (ctx == NULL)
        return;
    for (i = 0u; i < PE_METAL_STATE_CACHE_COUNT; ++i)
        pe_metal_cache_release(&ctx->states[i]);
    for (i = 0u; i < PE_METAL_INPUT_CACHE_COUNT; ++i)
        pe_metal_cache_release(&ctx->inputs[i]);
    if (ctx->cfr != NULL)
        CFRelease(ctx->cfr);
    if (ctx->update != NULL)
        CFRelease(ctx->update);
    if (ctx->strategy != NULL)
        CFRelease(ctx->strategy);
    if (ctx->queue != NULL)
        CFRelease(ctx->queue);
    if (ctx->device != NULL)
        CFRelease(ctx->device);
    free(ctx);
}

void pe_regret_metal_get_info(const pe_regret_metal_context_t *ctx,
                              pe_regret_metal_info_t *out_info)
{
    if (ctx == NULL || out_info == NULL)
        return;
    *out_info = ctx->info;
}

void pe_regret_metal_get_metrics(const pe_regret_metal_context_t *ctx,
                                 pe_regret_metal_metrics_t *out_metrics)
{
    if (ctx == NULL || out_metrics == NULL)
        return;
    *out_metrics = ctx->metrics;
}

void pe_regret_metal_reset_metrics(pe_regret_metal_context_t *ctx)
{
    double compilation;

    if (ctx == NULL)
        return;
    compilation = ctx->info.compilation_seconds;
    memset(&ctx->metrics, 0, sizeof(ctx->metrics));
    ctx->metrics.compilation_seconds = compilation;
    pe_metal_sync_memory_metrics(ctx);
}

void pe_regret_metal_record_fallback(pe_regret_metal_context_t *ctx)
{
    if (ctx != NULL)
        ctx->metrics.fallback_dispatches += 1u;
}

/* One dispatch, sized so that a short batch still gets a full grid. */
static void pe_metal_dispatch(id<MTLComputeCommandEncoder> encoder,
                              id<MTLComputePipelineState> pipeline,
                              NSUInteger count)
{
    NSUInteger width = [pipeline maxTotalThreadsPerThreadgroup];
    if (width > count)
        width = count;
    if (width == 0u)
        width = 1u;
    [encoder dispatchThreads:MTLSizeMake(count, 1, 1)
       threadsPerThreadgroup:MTLSizeMake(width, 1, 1)];
}

int pe_regret_metal_strategy_batch(pe_regret_metal_context_t *ctx,
                                   const pe_infoset_batch_t *in,
                                   pe_strategy_batch_t *out)
{
    size_t total;
    int rc = -1;

    if (ctx == NULL || in == NULL || out == NULL ||
        (in->count != 0u &&
         (in->offsets == NULL || in->action_counts == NULL ||
          in->regrets == NULL)) ||
        (out->capacity != 0u && out->strategies == NULL))
        return -1;
    if (in->count == 0u)
    {
        out->count = 0u;
        out->offsets = in->offsets;
        return 0;
    }
    total = in->offsets[in->count];
    if (out->capacity < total || out->strategies == NULL)
        return -1;
    /* Same validation as every other backend, so a batch refused on the CPU
       is refused here too rather than producing a device-specific answer. */
    for (size_t i = 0u; i < in->count; ++i)
    {
        uint32_t begin = in->offsets[i];
        uint32_t end = in->offsets[i + 1u];
        if (end < begin || (uint32_t)in->action_counts[i] > end - begin)
            return -1;
        for (uint16_t action = 0u; action < in->action_counts[i]; ++action)
            if (!isfinite(in->regrets[begin + action]))
                return -1;
    }

    @autoreleasepool
    {
        id<MTLDevice> device = (__bridge id<MTLDevice>)ctx->device;
        id<MTLCommandQueue> queue = (__bridge id<MTLCommandQueue>)ctx->queue;
        id<MTLComputePipelineState> pipeline =
            (__bridge id<MTLComputePipelineState>)ctx->strategy;
        id<MTLBuffer> regrets;
        id<MTLBuffer> offsets;
        id<MTLBuffer> actions;
        pe_metal_span_t strategies;
        uint32_t infoset_count = (uint32_t)in->count;
        id<MTLCommandBuffer> commands;
        id<MTLComputeCommandEncoder> encoder;
        double setup_start = pe_metal_now();
        double dispatch_start;
        double dispatch_end;
        double writeback_end;
        size_t transient_bytes = 0u;
        size_t transient_mapped = 0u;

        regrets = pe_metal_input(ctx, device, PE_METAL_INPUT_STRATEGY_REGRETS,
                                 in->regrets, total * sizeof(float),
                                 &transient_bytes);
        offsets = pe_metal_input(ctx, device, PE_METAL_INPUT_STRATEGY_OFFSETS,
                                 in->offsets,
                                 (in->count + 1u) * sizeof(uint32_t),
                                 &transient_bytes);
        actions = pe_metal_input(ctx, device, PE_METAL_INPUT_STRATEGY_ACTIONS,
                                 in->action_counts,
                                 in->count * sizeof(uint16_t),
                                 &transient_bytes);
        strategies = pe_metal_state_span(ctx, device,
                                         PE_METAL_STATE_STRATEGY,
                                         out->strategies,
                                         total * sizeof(float),
                                         &transient_bytes,
                                         &transient_mapped);
        if (regrets == nil || offsets == nil || actions == nil ||
            strategies.buffer == nil)
        {
            ctx->metrics.failed_dispatches += 1u;
            return -1;
        }
        memset([strategies.buffer contents], 0, total * sizeof(float));
        commands = [queue commandBuffer];
        encoder = [commands computeCommandEncoder];
        [encoder setComputePipelineState:pipeline];
        [encoder setBuffer:regrets offset:0 atIndex:0];
        [encoder setBuffer:offsets offset:0 atIndex:1];
        [encoder setBuffer:actions offset:0 atIndex:2];
        [encoder setBuffer:strategies.buffer offset:0 atIndex:3];
        [encoder setBytes:&infoset_count length:sizeof(infoset_count)
                   atIndex:4];
        pe_metal_dispatch(encoder, pipeline, in->count);
        [encoder endEncoding];
        [commands commit];
        dispatch_start = pe_metal_now();
        [commands waitUntilCompleted];
        dispatch_end = pe_metal_now();
        ctx->metrics.setup_seconds += dispatch_start - setup_start;
        ctx->metrics.dispatch_seconds += dispatch_end - dispatch_start;
        ctx->metrics.dispatches += 1u;
        ctx->metrics.synchronizations += 1u;
        pe_metal_note_transient(ctx, transient_bytes, transient_mapped);
        if ([commands status] == MTLCommandBufferStatusCompleted)
        {
            pe_metal_writeback(ctx, &strategies);
            out->count = in->count;
            out->offsets = in->offsets;
            rc = 0;
        }
        else
        {
            ctx->metrics.failed_dispatches += 1u;
        }
        writeback_end = pe_metal_now();
        ctx->metrics.writeback_seconds += writeback_end - dispatch_end;
        pe_metal_sync_memory_metrics(ctx);
    }
    return rc;
}

static int pe_metal_validate_update(
    const pe_regret_metal_context_t *ctx, const float *regrets,
    const float *averages, size_t value_count,
    const pe_regret_metal_update_batch_t *batch)
{
    if (ctx == NULL || regrets == NULL || averages == NULL ||
        batch == NULL || value_count > UINT32_MAX ||
        (batch->count != 0u &&
         (batch->slots == NULL || batch->regret_deltas == NULL ||
          batch->average_deltas == NULL)) ||
        batch->count > UINT32_MAX)
        return -1;
    for (size_t i = 0u; i < batch->count; ++i)
    {
        uint32_t slot = batch->slots[i];
        if (slot >= value_count || !isfinite(regrets[slot]) ||
            !isfinite(averages[slot]) ||
            !isfinite(batch->regret_deltas[i]) ||
            !isfinite(batch->average_deltas[i]))
            return -1;
    }
    return 0;
}

static int pe_metal_apply_update_impl(
    pe_regret_metal_context_t *ctx, float *regrets, float *averages,
    size_t value_count, const pe_regret_metal_update_batch_t *batch,
    const pe_regret_metal_cfr_params_t *params)
{
    int rc = -1;

    if (pe_metal_validate_update(ctx, regrets, averages, value_count, batch) != 0)
        return -1;
    if (params != NULL)
    {
        if (!isfinite(params->discount_positive) ||
            !isfinite(params->discount_negative) ||
            !isfinite(params->average_scale) ||
            params->discount_positive < 0.0f ||
            params->discount_negative < 0.0f ||
            params->average_scale < 0.0f)
            return -1;
    }
    if (batch->count == 0u)
        return 0;

    @autoreleasepool
    {
        id<MTLDevice> device = (__bridge id<MTLDevice>)ctx->device;
        id<MTLCommandQueue> queue = (__bridge id<MTLCommandQueue>)ctx->queue;
        id<MTLComputePipelineState> pipeline = params == NULL
            ? (__bridge id<MTLComputePipelineState>)ctx->update
            : (__bridge id<MTLComputePipelineState>)ctx->cfr;
        pe_metal_span_t regret_span;
        pe_metal_span_t average_span;
        id<MTLBuffer> slots;
        id<MTLBuffer> regret_deltas;
        id<MTLBuffer> average_deltas;
        uint32_t update_count = (uint32_t)batch->count;
        uint32_t flags = 0u;
        float discount_pos = 1.0f;
        float discount_neg = 1.0f;
        float average_scale = 1.0f;
        id<MTLCommandBuffer> commands;
        id<MTLComputeCommandEncoder> encoder;
        double setup_start = pe_metal_now();
        double dispatch_start;
        double dispatch_end;
        double writeback_end;
        size_t transient_bytes = 0u;
        size_t transient_mapped = 0u;

        regret_span = pe_metal_state_span(ctx, device, PE_METAL_STATE_REGRET,
                                          regrets,
                                          value_count * sizeof(float),
                                          &transient_bytes,
                                          &transient_mapped);
        average_span = pe_metal_state_span(ctx, device, PE_METAL_STATE_AVERAGE,
                                           averages,
                                           value_count * sizeof(float),
                                           &transient_bytes,
                                           &transient_mapped);
        slots = pe_metal_input(ctx, device, PE_METAL_INPUT_UPDATE_SLOTS,
                               batch->slots, batch->count * sizeof(uint32_t),
                               &transient_bytes);
        regret_deltas = pe_metal_input(
            ctx, device, PE_METAL_INPUT_UPDATE_REGRETS, batch->regret_deltas,
            batch->count * sizeof(float), &transient_bytes);
        average_deltas = pe_metal_input(
            ctx, device, PE_METAL_INPUT_UPDATE_AVERAGES, batch->average_deltas,
            batch->count * sizeof(float), &transient_bytes);
        if (regret_span.buffer == nil || average_span.buffer == nil ||
            slots == nil || regret_deltas == nil || average_deltas == nil)
        {
            ctx->metrics.failed_dispatches += 1u;
            return -1;
        }
        if (params != NULL)
        {
            if (params->clip_negative)
                flags |= 1u;
            if (params->discount_mode)
                flags |= 2u;
            discount_pos = params->discount_positive;
            discount_neg = params->discount_negative;
            average_scale = params->average_scale;
        }
        commands = [queue commandBuffer];
        encoder = [commands computeCommandEncoder];
        [encoder setComputePipelineState:pipeline];
        [encoder setBuffer:regret_span.buffer offset:0 atIndex:0];
        [encoder setBuffer:average_span.buffer offset:0 atIndex:1];
        [encoder setBuffer:slots offset:0 atIndex:2];
        [encoder setBuffer:regret_deltas offset:0 atIndex:3];
        [encoder setBuffer:average_deltas offset:0 atIndex:4];
        [encoder setBytes:&update_count length:sizeof(update_count)
                   atIndex:5];
        if (params != NULL)
        {
            [encoder setBytes:&flags length:sizeof(flags) atIndex:6];
            [encoder setBytes:&discount_pos length:sizeof(discount_pos)
                       atIndex:7];
            [encoder setBytes:&discount_neg length:sizeof(discount_neg)
                       atIndex:8];
            [encoder setBytes:&average_scale length:sizeof(average_scale)
                       atIndex:9];
        }
        pe_metal_dispatch(encoder, pipeline, batch->count);
        [encoder endEncoding];
        [commands commit];
        dispatch_start = pe_metal_now();
        [commands waitUntilCompleted];
        dispatch_end = pe_metal_now();
        ctx->metrics.setup_seconds += dispatch_start - setup_start;
        ctx->metrics.dispatch_seconds += dispatch_end - dispatch_start;
        ctx->metrics.dispatches += 1u;
        ctx->metrics.synchronizations += 1u;
        pe_metal_note_transient(ctx, transient_bytes, transient_mapped);
        if ([commands status] == MTLCommandBufferStatusCompleted)
        {
            pe_metal_writeback(ctx, &regret_span);
            pe_metal_writeback(ctx, &average_span);
            rc = 0;
        }
        else
        {
            ctx->metrics.failed_dispatches += 1u;
        }
        writeback_end = pe_metal_now();
        ctx->metrics.writeback_seconds += writeback_end - dispatch_end;
        pe_metal_sync_memory_metrics(ctx);
    }
    return rc;
}

int pe_regret_metal_apply_update_slots(
    pe_regret_metal_context_t *ctx, float *regrets, float *averages,
    size_t value_count, const pe_regret_metal_update_batch_t *batch)
{
    return pe_metal_apply_update_impl(ctx, regrets, averages, value_count,
                                      batch, NULL);
}

int pe_regret_metal_apply_cfr_updates(
    pe_regret_metal_context_t *ctx, float *regrets, float *averages,
    size_t value_count, const pe_regret_metal_update_batch_t *batch,
    const pe_regret_metal_cfr_params_t *params)
{
    if (params == NULL)
        return -1;
    return pe_metal_apply_update_impl(ctx, regrets, averages, value_count,
                                      batch, params);
}

int pe_regret_metal_sync(pe_regret_metal_context_t *ctx)
{
    /* Every dispatch above already waits for its command buffer, so there is
       nothing outstanding to wait for here. */
    double start;
    double end;

    if (ctx == NULL)
        return -1;
    start = pe_metal_now();
    end = pe_metal_now();
    ctx->metrics.sync_calls += 1u;
    ctx->metrics.sync_seconds += end - start;
    return 0;
}
