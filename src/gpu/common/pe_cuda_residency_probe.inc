/* CUDA-only benchmark support. Both modes use the production update launcher.
 * Include after pe_regret_kernels.inc in kernels_regret_cuda.cu. */
#include <cstdlib>
#include <cstring>
#include <cmath>

static int probe_copy(void *dst, const void *src, size_t bytes, cudaMemcpyKind kind,
                      cudaStream_t stream, cudaEvent_t begin, cudaEvent_t end, double *ms)
{
    float elapsed;
    if (cudaEventRecord(begin, stream) != cudaSuccess ||
        cudaMemcpyAsync(dst, src, bytes, kind, stream) != cudaSuccess ||
        cudaEventRecord(end, stream) != cudaSuccess ||
        cudaEventSynchronize(end) != cudaSuccess ||
        cudaEventElapsedTime(&elapsed, begin, end) != cudaSuccess)
        return -1;
    *ms += elapsed;
    return 0;
}

static int probe_mode(size_t count, uint32_t iterations, bool resident,
                      const uint32_t *slots, const float *rd, const float *ad,
                      float *regrets, float *averages, pe_cuda_residency_mode_t *out)
{
    float *dr = nullptr, *da = nullptr, *drd = nullptr, *dad = nullptr;
    uint32_t *ds = nullptr;
    cudaStream_t stream = nullptr;
    cudaEvent_t begin = nullptr, end = nullptr;
    size_t bytes = count * sizeof(float), slot_bytes = count * sizeof(uint32_t);
    int status = -1;
    float elapsed;
    std::memset(out, 0, sizeof(*out));
    if (cudaStreamCreate(&stream) != cudaSuccess || cudaEventCreate(&begin) != cudaSuccess ||
        cudaEventCreate(&end) != cudaSuccess || cudaMalloc((void **)&dr, bytes) != cudaSuccess ||
        cudaMalloc((void **)&da, bytes) != cudaSuccess || cudaMalloc((void **)&ds, slot_bytes) != cudaSuccess ||
        cudaMalloc((void **)&drd, bytes) != cudaSuccess || cudaMalloc((void **)&dad, bytes) != cudaSuccess)
        goto cleanup;
    out->peak_device_bytes = 4u * (uint64_t)bytes + slot_bytes;
    if (resident) {
        if (probe_copy(dr, regrets, bytes, cudaMemcpyHostToDevice, stream, begin, end, &out->host_to_device_ms) ||
            probe_copy(da, averages, bytes, cudaMemcpyHostToDevice, stream, begin, end, &out->host_to_device_ms))
            goto cleanup;
        out->host_to_device_bytes += 2u * bytes;
    }
    for (uint32_t i = 0; i < iterations; ++i) {
        if (!resident) {
            if (probe_copy(dr, regrets, bytes, cudaMemcpyHostToDevice, stream, begin, end, &out->host_to_device_ms) ||
                probe_copy(da, averages, bytes, cudaMemcpyHostToDevice, stream, begin, end, &out->host_to_device_ms))
                goto cleanup;
            out->host_to_device_bytes += 2u * bytes;
        }
        if (probe_copy(ds, slots, slot_bytes, cudaMemcpyHostToDevice, stream, begin, end, &out->host_to_device_ms) ||
            probe_copy(drd, rd, bytes, cudaMemcpyHostToDevice, stream, begin, end, &out->host_to_device_ms) ||
            probe_copy(dad, ad, bytes, cudaMemcpyHostToDevice, stream, begin, end, &out->host_to_device_ms))
            goto cleanup;
        out->host_to_device_bytes += slot_bytes + 2u * bytes;
        if (cudaEventRecord(begin, stream) != cudaSuccess) goto cleanup;
        pe_cuda_launch_apply_update_batch(dr, da, ds, drd, dad, (uint32_t)count, stream);
        if (cudaGetLastError() != cudaSuccess || cudaEventRecord(end, stream) != cudaSuccess ||
            cudaEventSynchronize(end) != cudaSuccess || cudaEventElapsedTime(&elapsed, begin, end) != cudaSuccess)
            goto cleanup;
        out->kernel_ms += elapsed;
        if (!resident || i + 1u == iterations) {
            if (probe_copy(regrets, dr, bytes, cudaMemcpyDeviceToHost, stream, begin, end, &out->device_to_host_ms) ||
                probe_copy(averages, da, bytes, cudaMemcpyDeviceToHost, stream, begin, end, &out->device_to_host_ms))
                goto cleanup;
            out->device_to_host_bytes += 2u * bytes;
        }
    }
    status = 0;
cleanup:
    if (dad) cudaFree(dad);
    if (drd) cudaFree(drd);
    if (ds) cudaFree(ds);
    if (da) cudaFree(da);
    if (dr) cudaFree(dr);
    if (end) cudaEventDestroy(end);
    if (begin) cudaEventDestroy(begin);
    if (stream) cudaStreamDestroy(stream);
    return status;
}

extern "C" int pe_regret_cuda_residency_probe(size_t count, uint32_t iterations,
                                              pe_cuda_residency_probe_t *out)
{
    uint32_t *slots = nullptr;
    float *rd = nullptr, *ad = nullptr, *regrets = nullptr, *averages = nullptr;
    int status = -1;
    if (!out || !count || !iterations || count > UINT32_MAX - 255u || count > SIZE_MAX / sizeof(float))
        return -1;
    std::memset(out, 0, sizeof(*out));
    slots = (uint32_t *)std::malloc(count * sizeof(*slots));
    rd = (float *)std::malloc(count * sizeof(*rd));
    ad = (float *)std::malloc(count * sizeof(*ad));
    regrets = (float *)std::malloc(count * sizeof(*regrets));
    averages = (float *)std::malloc(count * sizeof(*averages));
    if (!slots || !rd || !ad || !regrets || !averages) goto cleanup;
    for (int mode = 0; mode < 2; ++mode) {
        pe_cuda_residency_mode_t *result = mode ? &out->resident : &out->per_call;
        for (size_t j = 0; j < count; ++j) {
            slots[j] = (uint32_t)j;
            regrets[j] = (float)((int)(j % 13u) - 6) * 0.125f;
            averages[j] = 0.25f;
            rd[j] = (float)((int)(j % 7u) - 3) * 0.03125f;
            ad[j] = 0.015625f;
        }
        if (probe_mode(count, iterations, mode != 0, slots, rd, ad, regrets, averages, result)) goto cleanup;
        for (size_t j = 0; j < count; ++j) {
            float r = (float)((int)(j % 13u) - 6) * 0.125f, a = 0.25f;
            for (uint32_t i = 0; i < iterations; ++i) { r += rd[j]; a += ad[j]; }
            double error = std::fmax(std::fabs((double)regrets[j] - r), std::fabs((double)averages[j] - a));
            if (!std::isfinite(regrets[j]) || !std::isfinite(averages[j])) goto cleanup;
            result->max_reference_error = std::fmax(result->max_reference_error, error);
        }
    }
    status = 0;
cleanup:
    std::free(averages); std::free(regrets); std::free(ad); std::free(rd); std::free(slots);
    return status;
}
