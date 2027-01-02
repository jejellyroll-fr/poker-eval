/* Exercise the CUDA host-side probe with a synchronous in-memory runtime. */
#include <poker_eval/gpu/pe_regret_cuda.h>
#include <cstdlib>
#include <cstring>

using cudaStream_t = void *;
struct MockEvent { float time; };
using cudaEvent_t = MockEvent *;
enum cudaMemcpyKind { cudaMemcpyHostToDevice, cudaMemcpyDeviceToHost };
static constexpr int cudaSuccess = 0;
static int allocations, copies, fail_copy;
static float clock_ms;
static int cudaStreamCreate(cudaStream_t *s) { *s = &clock_ms; return 0; }
static int cudaStreamDestroy(cudaStream_t) { return 0; }
static int cudaEventCreate(cudaEvent_t *e) { *e = new MockEvent{}; return 0; }
static int cudaEventDestroy(cudaEvent_t e) { delete e; return 0; }
static int cudaEventRecord(cudaEvent_t e, cudaStream_t) { e->time = ++clock_ms; return 0; }
static int cudaEventSynchronize(cudaEvent_t) { return 0; }
static int cudaEventElapsedTime(float *ms, cudaEvent_t a, cudaEvent_t b) { *ms = b->time - a->time; return 0; }
static int cudaMalloc(void **p, size_t n) { *p = std::malloc(n); if (!*p) return -1; ++allocations; return 0; }
static int cudaFree(void *p) { std::free(p); --allocations; return 0; }
static int cudaMemcpyAsync(void *d, const void *s, size_t n, cudaMemcpyKind, cudaStream_t)
{
    if (++copies == fail_copy) return -1;
    std::memcpy(d, s, n);
    return 0;
}
static int cudaGetLastError() { return 0; }
static void pe_cuda_launch_apply_update_batch(float *r, float *a, const uint32_t *slots,
                                               const float *rd, const float *ad, uint32_t n, cudaStream_t)
{
    for (uint32_t i = 0; i < n; ++i) { r[slots[i]] += rd[i]; a[slots[i]] += ad[i]; }
}

#include "../src/gpu/common/pe_cuda_residency_probe.inc"

#define CHECK(condition) do { if (!(condition)) return __LINE__; } while (0)

int main()
{
    pe_cuda_residency_probe_t p{};
    CHECK(pe_regret_cuda_residency_probe(0, 3, &p) != 0);
    CHECK(pe_regret_cuda_residency_probe(17, 0, &p) != 0);
    CHECK(pe_regret_cuda_residency_probe(17, 3, &p) == 0);
    CHECK(p.per_call.host_to_device_bytes == 17 * 20 * 3);
    CHECK(p.per_call.device_to_host_bytes == 17 * 8 * 3);
    CHECK(p.resident.host_to_device_bytes == 17 * (8 + 12 * 3));
    CHECK(p.resident.device_to_host_bytes == 17 * 8);
    CHECK(p.per_call.peak_device_bytes == 17 * 20 && p.resident.peak_device_bytes == 17 * 20);
    CHECK(p.per_call.max_reference_error < 1e-12 && p.resident.max_reference_error < 1e-12);
    CHECK(p.per_call.host_to_device_ms > 0 && p.resident.kernel_ms > 0 && allocations == 0);
    fail_copy = copies + 2;
    CHECK(pe_regret_cuda_residency_probe(17, 3, &p) != 0 && allocations == 0);
    return 0;
}
