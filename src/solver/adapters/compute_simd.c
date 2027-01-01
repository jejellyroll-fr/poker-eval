/*
 * compute_simd.c - selectable dense SIMD kernels for the solver port (#628).
 *
 * The scalar paths are the deterministic reference.  ISA-specific functions
 * are compiled behind target attributes or compiler ISA flags and are only
 * entered after compile-time, runtime CPU and OS support checks.
 */

#include <poker_eval/solver/pe_compute_simd.h>

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__)) && \
    !defined(_MSC_VER)
#define PE_COMPUTE_X86_MULTIVERSION 1
#define PE_COMPUTE_TARGET_AVX2 __attribute__((target("avx2")))
#define PE_COMPUTE_TARGET_AVX512 __attribute__((target("avx512f")))
#endif

#if defined(__x86_64__) || defined(_M_X64)
#include <immintrin.h>
#endif

#if defined(_MSC_VER) && (defined(__x86_64__) || defined(_M_X64))
#include <intrin.h>
#endif

#if defined(__aarch64__) || defined(__ARM_NEON)
#include <arm_neon.h>
#endif

/* ------------------------------------------------------------------ *
 * Compile-time and run-time ISA detection
 * ------------------------------------------------------------------ */

static int neon_compiled(void)
{
#if defined(__aarch64__)
    return 1;
#else
    return 0;
#endif
}

static int avx2_compiled(void)
{
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX2__)
    return 1;
#else
    return 0;
#endif
}

static int avx512_compiled(void)
{
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX512F__)
    return 1;
#else
    return 0;
#endif
}

static int machine_has_neon(void)
{
#if defined(__aarch64__)
    return 1;
#else
    return 0;
#endif
}

#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__)) && \
    !defined(_MSC_VER)
static void x86_cpuid(uint32_t leaf, uint32_t subleaf, uint32_t *eax,
                      uint32_t *ebx, uint32_t *ecx, uint32_t *edx)
{
    uint32_t a, b, c, d;

    __asm__ volatile("cpuid"
                     : "=a"(a), "=b"(b), "=c"(c), "=d"(d)
                     : "a"(leaf), "c"(subleaf));
    *eax = a;
    *ebx = b;
    *ecx = c;
    *edx = d;
}

static unsigned long long x86_xcr0(void)
{
    uint32_t lo, hi;

    __asm__ volatile("xgetbv" : "=a"(lo), "=d"(hi) : "c"(0u));
    return ((unsigned long long)hi << 32) | (unsigned long long)lo;
}
#endif

static int detect_machine_has_avx2(void)
{
#if (defined(__x86_64__) || defined(_M_X64)) &&                    \
    (defined(__GNUC__) || defined(__clang__)) && !defined(_MSC_VER)
    uint32_t eax, ebx, ecx, edx;

    x86_cpuid(1u, 0u, &eax, &ebx, &ecx, &edx);
    if ((ecx & (1u << 27)) == 0u) /* OSXSAVE */
        return 0;
    if ((x86_xcr0() & 0x6u) != 0x6u) /* XMM and YMM state enabled by OS */
        return 0;
    x86_cpuid(0u, 0u, &eax, &ebx, &ecx, &edx);
    if (eax < 7u)
        return 0;
    x86_cpuid(7u, 0u, &eax, &ebx, &ecx, &edx);
    return (ebx & (1u << 5)) != 0u; /* AVX2 */
#elif defined(_MSC_VER) && (defined(__x86_64__) || defined(_M_X64))
    int regs[4];
    unsigned long long xcr0;

    __cpuid(regs, 1);
    if ((regs[2] & (1 << 27)) == 0) /* OSXSAVE */
        return 0;
    xcr0 = _xgetbv(0);
    if ((xcr0 & 0x6u) != 0x6u) /* XMM and YMM state enabled by OS */
        return 0;
    __cpuidex(regs, 7, 0);
    return (regs[1] & (1 << 5)) != 0; /* AVX2 */
#else
    return 0;
#endif
}

static int machine_has_avx2(void)
{
    static int cached = -1;
    if (cached < 0)
        cached = detect_machine_has_avx2();
    return cached;
}

static int detect_machine_has_avx512(void)
{
#if (defined(__x86_64__) || defined(_M_X64)) &&                    \
    (defined(__GNUC__) || defined(__clang__)) && !defined(_MSC_VER)
    uint32_t eax, ebx, ecx, edx;

    x86_cpuid(1u, 0u, &eax, &ebx, &ecx, &edx);
    if ((ecx & (1u << 27)) == 0u) /* OSXSAVE */
        return 0;
    if ((x86_xcr0() & 0xE6u) != 0xE6u) /* XMM, YMM, opmask, ZMM */
        return 0;
    x86_cpuid(0u, 0u, &eax, &ebx, &ecx, &edx);
    if (eax < 7u)
        return 0;
    x86_cpuid(7u, 0u, &eax, &ebx, &ecx, &edx);
    return (ebx & (1u << 5)) != 0u && (ebx & (1u << 16)) != 0u;
#elif defined(_MSC_VER) && (defined(__x86_64__) || defined(_M_X64))
    int regs[4];
    unsigned long long xcr0;

    __cpuid(regs, 1);
    if ((regs[2] & (1 << 27)) == 0)
        return 0;
    xcr0 = _xgetbv(0);
    if ((xcr0 & 0xE6u) != 0xE6u) /* XMM, YMM, opmask and ZMM state */
        return 0;
    __cpuidex(regs, 7, 0);
    return (regs[1] & (1 << 5)) != 0 && (regs[1] & (1 << 16)) != 0;
#else
    return 0;
#endif
}

static int machine_has_avx512(void)
{
    static int cached = -1;
    if (cached < 0)
        cached = detect_machine_has_avx512();
    return cached;
}

static void set_reason(char *reason, size_t capacity, const char *text)
{
    if (reason != NULL && capacity > 0u)
        (void)snprintf(reason, capacity, "%s", text != NULL ? text : "");
}

static int equals_ci(const char *left, const char *right)
{
    if (left == NULL || right == NULL)
        return 0;
    while (*left != '\0' && *right != '\0') {
        char a = *left++;
        char b = *right++;
        if (a >= 'A' && a <= 'Z')
            a = (char)(a - 'A' + 'a');
        if (b >= 'A' && b <= 'Z')
            b = (char)(b - 'A' + 'a');
        if (a != b)
            return 0;
    }
    return *left == *right;
}

const char *pe_simd_kernel_name(pe_simd_kernel_t kernel)
{
    switch (kernel) {
    case PE_SIMD_KERNEL_AUTO:
        return "auto";
    case PE_SIMD_KERNEL_SCALAR:
        return "scalar";
    case PE_SIMD_KERNEL_NEON:
        return "neon";
    case PE_SIMD_KERNEL_AVX2:
        return "avx2";
    case PE_SIMD_KERNEL_AVX512:
        return "avx512";
    case PE_SIMD_KERNEL_COUNT:
    default:
        return "unknown";
    }
}

int pe_simd_kernel_parse(const char *text, pe_simd_kernel_t *out)
{
    pe_simd_kernel_t value;

    if (text == NULL || out == NULL)
        return -1;
    if (equals_ci(text, "auto"))
        value = PE_SIMD_KERNEL_AUTO;
    else if (equals_ci(text, "scalar") || equals_ci(text, "none"))
        value = PE_SIMD_KERNEL_SCALAR;
    else if (equals_ci(text, "neon"))
        value = PE_SIMD_KERNEL_NEON;
    else if (equals_ci(text, "avx2"))
        value = PE_SIMD_KERNEL_AVX2;
    else if (equals_ci(text, "avx512") || equals_ci(text, "avx-512"))
        value = PE_SIMD_KERNEL_AVX512;
    else
        return -1;
    *out = value;
    return 0;
}

const char *pe_simd_kernel_precision(pe_simd_kernel_t kernel)
{
    if (kernel < PE_SIMD_KERNEL_AUTO || kernel >= PE_SIMD_KERNEL_COUNT)
        return "unknown";
    return "f32-strategy+f64-updates";
}

static int kernel_available_internal(pe_simd_kernel_t kernel, char *reason,
                                     size_t capacity)
{
    const char *why = NULL;

    switch (kernel) {
    case PE_SIMD_KERNEL_SCALAR:
        set_reason(reason, capacity, "");
        return 1;
    case PE_SIMD_KERNEL_NEON:
        if (!neon_compiled())
            why = "NEON is not compiled for this target (requires AArch64)";
        else if (!machine_has_neon())
            why = "host CPU/OS does not support NEON";
        break;
    case PE_SIMD_KERNEL_AVX2:
        if (!avx2_compiled())
            why = "AVX2 is not compiled in this build";
        else if (!machine_has_avx2())
            why = "host CPU/OS does not support AVX2";
        break;
    case PE_SIMD_KERNEL_AVX512:
        if (!avx512_compiled())
            why = "AVX-512 is not compiled in this build";
        else if (!machine_has_avx512())
            why = "host CPU/OS does not support AVX-512";
        break;
    case PE_SIMD_KERNEL_AUTO:
        why = "auto is a selection mode; resolve it to a concrete kernel";
        break;
    case PE_SIMD_KERNEL_COUNT:
    default:
        why = "unknown SIMD kernel";
        break;
    }
    if (why == NULL) {
        set_reason(reason, capacity, "");
        return 1;
    }
    set_reason(reason, capacity, why);
    return 0;
}

int pe_simd_kernel_available(pe_simd_kernel_t kernel, char *reason,
                             size_t capacity)
{
    return kernel_available_internal(kernel, reason, capacity);
}

int pe_simd_kernel_resolve(pe_simd_kernel_t requested,
                           pe_simd_kernel_t *selected, char *reason,
                           size_t capacity)
{
    if (selected == NULL ||
        requested < PE_SIMD_KERNEL_AUTO ||
        requested >= PE_SIMD_KERNEL_COUNT) {
        set_reason(reason, capacity, "invalid SIMD kernel selection");
        return -1;
    }
    if (requested == PE_SIMD_KERNEL_AUTO) {
        if (kernel_available_internal(PE_SIMD_KERNEL_AVX512, NULL, 0u))
            *selected = PE_SIMD_KERNEL_AVX512;
        else if (kernel_available_internal(PE_SIMD_KERNEL_AVX2, NULL, 0u))
            *selected = PE_SIMD_KERNEL_AVX2;
        else if (kernel_available_internal(PE_SIMD_KERNEL_NEON, NULL, 0u))
            *selected = PE_SIMD_KERNEL_NEON;
        else
            *selected = PE_SIMD_KERNEL_SCALAR;
        set_reason(reason, capacity, "");
        return 0;
    }
    if (!kernel_available_internal(requested, reason, capacity))
        return -1;
    *selected = requested;
    set_reason(reason, capacity, "");
    return 0;
}

int pe_simd_kernel_probe(pe_simd_kernel_probe_t *out)
{
    if (out == NULL)
        return -1;
    memset(out, 0, sizeof(*out));
    out->requested = PE_SIMD_KERNEL_AUTO;
    out->scalar_available =
        kernel_available_internal(PE_SIMD_KERNEL_SCALAR, NULL, 0u);
    out->neon_available =
        kernel_available_internal(PE_SIMD_KERNEL_NEON, NULL, 0u);
    out->avx2_available =
        kernel_available_internal(PE_SIMD_KERNEL_AVX2, NULL, 0u);
    out->avx512_available =
        kernel_available_internal(PE_SIMD_KERNEL_AVX512, NULL, 0u);
    if (pe_simd_kernel_resolve(PE_SIMD_KERNEL_AUTO, &out->selected, NULL,
                               0u) != 0)
        return -1;
    out->precision = pe_simd_kernel_precision(out->selected);
    return 0;
}

/* ------------------------------------------------------------------ *
 * Scalar oracle
 * ------------------------------------------------------------------ */

static float scalar_positive_sum(const float *values, size_t count)
{
    float sum = 0.0f;
    size_t i;

    for (i = 0u; i < count; ++i)
        if (values[i] > 0.0f)
            sum += values[i];
    return sum;
}

static void scalar_regret_match(const float *regrets, float *strategies,
                                size_t count, float positive)
{
    size_t i;

    for (i = 0u; i < count; ++i)
        strategies[i] = regrets[i] > 0.0f ? regrets[i] / positive : 0.0f;
}

static void scalar_apply_uniform(double *regrets, double *averages,
                                 const double *deltas,
                                 const double *average_deltas, size_t count,
                                 int clamp_regret)
{
    size_t i;

    for (i = 0u; i < count; ++i) {
        double regret = regrets[i] + deltas[i];
        regrets[i] = clamp_regret && regret < 0.0 ? 0.0 : regret;
        averages[i] += average_deltas[i];
    }
}

static void scalar_apply_weighted(double *regrets, double *averages,
                                  const double *deltas,
                                  const double *average_deltas, size_t count,
                                  double positive_factor,
                                  double negative_factor,
                                  double average_scale, int clamp_regret)
{
    size_t i;

    for (i = 0u; i < count; ++i) {
        double old_regret = regrets[i];
        double factor =
            old_regret >= 0.0 ? positive_factor : negative_factor;
        double regret = old_regret * factor + deltas[i];
        regrets[i] = clamp_regret && regret < 0.0 ? 0.0 : regret;
        averages[i] += average_deltas[i] * average_scale;
    }
}

static double scalar_sum(const double *values, size_t count)
{
    double sum = 0.0;
    size_t i;

    for (i = 0u; i < count; ++i)
        sum += values[i];
    return sum;
}

static double scalar_dot(const double *left, const double *right,
                         size_t count)
{
    double sum = 0.0;
    size_t i;

    for (i = 0u; i < count; ++i)
        sum += left[i] * right[i];
    return sum;
}

static void scalar_axpy(double *destination, const double *source,
                        double scale, size_t count)
{
    size_t i;

    for (i = 0u; i < count; ++i)
        destination[i] += source[i] * scale;
}

/* ------------------------------------------------------------------ *
 * Positive sum (F32)
 * ------------------------------------------------------------------ */

#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX2__)
static PE_COMPUTE_TARGET_AVX2 float avx2_positive_sum(const float *values,
                                                       size_t count)
{
    size_t i = 0u;
    __m256 zero = _mm256_setzero_ps();
    __m256 accumulator = zero;
    float lanes[8];
    float sum = 0.0f;
    size_t lane;

    for (; i + 8u <= count; i += 8u) {
        __m256 value = _mm256_loadu_ps(values + i);
        accumulator = _mm256_add_ps(accumulator, _mm256_max_ps(value, zero));
    }
    _mm256_storeu_ps(lanes, accumulator);
    for (lane = 0u; lane < 8u; ++lane)
        sum += lanes[lane];
    for (; i < count; ++i)
        if (values[i] > 0.0f)
            sum += values[i];
    return sum;
}
#endif

#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX512F__)
static PE_COMPUTE_TARGET_AVX512 float avx512_positive_sum(const float *values,
                                                           size_t count)
{
    size_t i = 0u;
    __m512 zero = _mm512_setzero_ps();
    __m512 accumulator = zero;
    float lanes[16];
    float sum = 0.0f;
    size_t lane;

    for (; i + 16u <= count; i += 16u) {
        __m512 value = _mm512_loadu_ps(values + i);
        accumulator = _mm512_add_ps(accumulator, _mm512_max_ps(value, zero));
    }
    _mm512_storeu_ps(lanes, accumulator);
    for (lane = 0u; lane < 16u; ++lane)
        sum += lanes[lane];
    for (; i < count; ++i)
        if (values[i] > 0.0f)
            sum += values[i];
    return sum;
}
#endif

#if defined(__aarch64__)
static float neon_positive_sum(const float *values, size_t count)
{
    size_t i = 0u;
    float32x4_t zero = vdupq_n_f32(0.0f);
    float32x4_t accumulator = zero;
    float lanes[4];
    float sum = 0.0f;

    for (; i + 4u <= count; i += 4u) {
        float32x4_t value = vld1q_f32(values + i);
        accumulator =
            vaddq_f32(accumulator, vmaxq_f32(value, zero));
    }
    vst1q_f32(lanes, accumulator);
    sum = lanes[0] + lanes[1] + lanes[2] + lanes[3];
    for (; i < count; ++i)
        if (values[i] > 0.0f)
            sum += values[i];
    return sum;
}
#endif

float pe_compute_simd_positive_sum(pe_simd_kernel_t kernel,
                                   const float *values, size_t count)
{
    pe_simd_kernel_t selected;

    if (values == NULL || count == 0u)
        return 0.0f;
    if (pe_simd_kernel_resolve(kernel, &selected, NULL, 0u) != 0)
        return 0.0f;
    switch (selected) {
    case PE_SIMD_KERNEL_AVX512:
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX512F__)
        if (count < 16u)
            return scalar_positive_sum(values, count);
        return avx512_positive_sum(values, count);
#endif
        break;
    case PE_SIMD_KERNEL_AVX2:
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX2__)
        if (count < 8u)
            return scalar_positive_sum(values, count);
        return avx2_positive_sum(values, count);
#endif
        break;
    case PE_SIMD_KERNEL_NEON:
#if defined(__aarch64__)
        if (count < 4u)
            return scalar_positive_sum(values, count);
        return neon_positive_sum(values, count);
#endif
        break;
    case PE_SIMD_KERNEL_AUTO:
    case PE_SIMD_KERNEL_COUNT:
    case PE_SIMD_KERNEL_SCALAR:
    default:
        break;
    }
    return scalar_positive_sum(values, count);
}

/* ------------------------------------------------------------------ *
 * Regret matching (F32)
 * ------------------------------------------------------------------ */

#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX2__)
static PE_COMPUTE_TARGET_AVX2 void avx2_regret_match(
    const float *regrets, float *strategies, size_t count, float positive)
{
    size_t i = 0u;
    __m256 denominator = _mm256_set1_ps(positive);
    __m256 zero = _mm256_setzero_ps();

    for (; i + 8u <= count; i += 8u) {
        __m256 regret = _mm256_max_ps(_mm256_loadu_ps(regrets + i), zero);
        _mm256_storeu_ps(strategies + i, _mm256_div_ps(regret, denominator));
    }
    for (; i < count; ++i)
        strategies[i] = regrets[i] > 0.0f ? regrets[i] / positive : 0.0f;
}
#endif

#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX512F__)
static PE_COMPUTE_TARGET_AVX512 void avx512_regret_match(
    const float *regrets, float *strategies, size_t count, float positive)
{
    size_t i = 0u;
    __m512 denominator = _mm512_set1_ps(positive);
    __m512 zero = _mm512_setzero_ps();

    for (; i + 16u <= count; i += 16u) {
        __m512 regret = _mm512_max_ps(_mm512_loadu_ps(regrets + i), zero);
        _mm512_storeu_ps(strategies + i, _mm512_div_ps(regret, denominator));
    }
    for (; i < count; ++i)
        strategies[i] = regrets[i] > 0.0f ? regrets[i] / positive : 0.0f;
}
#endif

#if defined(__aarch64__)
static void neon_regret_match(const float *regrets, float *strategies,
                              size_t count, float positive)
{
    size_t i = 0u;
    float32x4_t denominator = vdupq_n_f32(positive);
    float32x4_t zero = vdupq_n_f32(0.0f);

    for (; i + 4u <= count; i += 4u) {
        float32x4_t regret = vmaxq_f32(vld1q_f32(regrets + i), zero);
        vst1q_f32(strategies + i, vdivq_f32(regret, denominator));
    }
    for (; i < count; ++i)
        strategies[i] = regrets[i] > 0.0f ? regrets[i] / positive : 0.0f;
}
#endif

int pe_compute_simd_regret_match(pe_simd_kernel_t kernel,
                                 const float *regrets, float *strategies,
                                 size_t count, float positive)
{
    pe_simd_kernel_t selected;

    if (regrets == NULL || strategies == NULL || count == 0u ||
        !isfinite((double)positive) || positive <= 0.0f)
        return 0;
    if (pe_simd_kernel_resolve(kernel, &selected, NULL, 0u) != 0)
        return 0;
    switch (selected) {
    case PE_SIMD_KERNEL_AVX512:
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX512F__)
        avx512_regret_match(regrets, strategies, count, positive);
        return 1;
#endif
        break;
    case PE_SIMD_KERNEL_AVX2:
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX2__)
        avx2_regret_match(regrets, strategies, count, positive);
        return 1;
#endif
        break;
    case PE_SIMD_KERNEL_NEON:
#if defined(__aarch64__)
        neon_regret_match(regrets, strategies, count, positive);
        return 1;
#endif
        break;
    case PE_SIMD_KERNEL_AUTO:
    case PE_SIMD_KERNEL_COUNT:
    case PE_SIMD_KERNEL_SCALAR:
    default:
        break;
    }
    scalar_regret_match(regrets, strategies, count, positive);
    return 1;
}

/* ------------------------------------------------------------------ *
 * Uniform CFR+ update and average accumulation (F64)
 * ------------------------------------------------------------------ */

#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX2__)
static PE_COMPUTE_TARGET_AVX2 void avx2_apply_uniform(
    double *regrets, double *averages, const double *deltas,
    const double *average_deltas, size_t count, int clamp_regret)
{
    size_t i = 0u;
    __m256d zero = _mm256_setzero_pd();

    for (; i + 4u <= count; i += 4u) {
        __m256d regret = _mm256_add_pd(_mm256_loadu_pd(regrets + i),
                                       _mm256_loadu_pd(deltas + i));
        if (clamp_regret) {
            __m256d negative =
                _mm256_cmp_pd(regret, zero, _CMP_LT_OQ);
            regret = _mm256_blendv_pd(regret, zero, negative);
        }
        _mm256_storeu_pd(regrets + i, regret);
        _mm256_storeu_pd(averages + i,
                         _mm256_add_pd(_mm256_loadu_pd(averages + i),
                                       _mm256_loadu_pd(average_deltas + i)));
    }
    for (; i < count; ++i) {
        double regret = regrets[i] + deltas[i];
        regrets[i] = clamp_regret && regret < 0.0 ? 0.0 : regret;
        averages[i] += average_deltas[i];
    }
}
#endif

#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX512F__)
static PE_COMPUTE_TARGET_AVX512 void avx512_apply_uniform(
    double *regrets, double *averages, const double *deltas,
    const double *average_deltas, size_t count, int clamp_regret)
{
    size_t i = 0u;
    __m512d zero = _mm512_setzero_pd();

    for (; i + 8u <= count; i += 8u) {
        __m512d regret = _mm512_add_pd(_mm512_loadu_pd(regrets + i),
                                       _mm512_loadu_pd(deltas + i));
        if (clamp_regret) {
            __mmask8 negative =
                _mm512_cmp_pd_mask(regret, zero, _CMP_LT_OQ);
            regret = _mm512_mask_blend_pd(negative, regret, zero);
        }
        _mm512_storeu_pd(regrets + i, regret);
        _mm512_storeu_pd(averages + i,
                         _mm512_add_pd(_mm512_loadu_pd(averages + i),
                                       _mm512_loadu_pd(average_deltas + i)));
    }
    for (; i < count; ++i) {
        double regret = regrets[i] + deltas[i];
        regrets[i] = clamp_regret && regret < 0.0 ? 0.0 : regret;
        averages[i] += average_deltas[i];
    }
}
#endif

#if defined(__aarch64__)
static void neon_apply_uniform(double *regrets, double *averages,
                               const double *deltas,
                               const double *average_deltas, size_t count,
                               int clamp_regret)
{
    size_t i = 0u;
    float64x2_t zero = vdupq_n_f64(0.0);

    for (; i + 2u <= count; i += 2u) {
        float64x2_t regret = vaddq_f64(vld1q_f64(regrets + i),
                                       vld1q_f64(deltas + i));
        if (clamp_regret) {
            uint64x2_t negative = vcltq_f64(regret, zero);
            regret = vbslq_f64(negative, zero, regret);
        }
        vst1q_f64(regrets + i, regret);
        vst1q_f64(averages + i,
                  vaddq_f64(vld1q_f64(averages + i),
                            vld1q_f64(average_deltas + i)));
    }
    for (; i < count; ++i) {
        double regret = regrets[i] + deltas[i];
        regrets[i] = clamp_regret && regret < 0.0 ? 0.0 : regret;
        averages[i] += average_deltas[i];
    }
}
#endif

int pe_compute_simd_apply_uniform(pe_simd_kernel_t kernel, double *regrets,
                                  double *averages, const double *deltas,
                                  const double *average_deltas, size_t count,
                                  int clamp_regret)
{
    pe_simd_kernel_t selected;

    if (regrets == NULL || averages == NULL || deltas == NULL ||
        average_deltas == NULL || count == 0u)
        return 0;
    if (pe_simd_kernel_resolve(kernel, &selected, NULL, 0u) != 0)
        return 0;
    switch (selected) {
    case PE_SIMD_KERNEL_AVX512:
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX512F__)
        avx512_apply_uniform(regrets, averages, deltas, average_deltas, count,
                             clamp_regret);
        return 1;
#endif
        break;
    case PE_SIMD_KERNEL_AVX2:
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX2__)
        avx2_apply_uniform(regrets, averages, deltas, average_deltas, count,
                           clamp_regret);
        return 1;
#endif
        break;
    case PE_SIMD_KERNEL_NEON:
#if defined(__aarch64__)
        neon_apply_uniform(regrets, averages, deltas, average_deltas, count,
                           clamp_regret);
        return 1;
#endif
        break;
    case PE_SIMD_KERNEL_AUTO:
    case PE_SIMD_KERNEL_COUNT:
    case PE_SIMD_KERNEL_SCALAR:
    default:
        break;
    }
    scalar_apply_uniform(regrets, averages, deltas, average_deltas, count,
                         clamp_regret);
    return 1;
}

/* ------------------------------------------------------------------ *
 * Weighted DCFR update and average accumulation (F64)
 * ------------------------------------------------------------------ */

#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX2__)
static PE_COMPUTE_TARGET_AVX2 void avx2_apply_weighted(
    double *regrets, double *averages, const double *deltas,
    const double *average_deltas, size_t count, double positive_factor,
    double negative_factor, double average_scale, int clamp_regret)
{
    size_t i = 0u;
    __m256d zero = _mm256_setzero_pd();
    __m256d positive = _mm256_set1_pd(positive_factor);
    __m256d negative = _mm256_set1_pd(negative_factor);
    __m256d average_multiplier = _mm256_set1_pd(average_scale);

    for (; i + 4u <= count; i += 4u) {
        __m256d old_regret = _mm256_loadu_pd(regrets + i);
        __m256d nonnegative =
            _mm256_cmp_pd(old_regret, zero, _CMP_GE_OQ);
        __m256d factor =
            _mm256_blendv_pd(negative, positive, nonnegative);
        __m256d regret =
            _mm256_add_pd(_mm256_mul_pd(old_regret, factor),
                          _mm256_loadu_pd(deltas + i));
        if (clamp_regret) {
            __m256d below = _mm256_cmp_pd(regret, zero, _CMP_LT_OQ);
            regret = _mm256_blendv_pd(regret, zero, below);
        }
        _mm256_storeu_pd(regrets + i, regret);
        _mm256_storeu_pd(
            averages + i,
            _mm256_add_pd(_mm256_loadu_pd(averages + i),
                          _mm256_mul_pd(_mm256_loadu_pd(average_deltas + i),
                                        average_multiplier)));
    }
    for (; i < count; ++i) {
        double old_regret = regrets[i];
        double factor =
            old_regret >= 0.0 ? positive_factor : negative_factor;
        double regret = old_regret * factor + deltas[i];
        regrets[i] = clamp_regret && regret < 0.0 ? 0.0 : regret;
        averages[i] += average_deltas[i] * average_scale;
    }
}
#endif

#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX512F__)
static PE_COMPUTE_TARGET_AVX512 void avx512_apply_weighted(
    double *regrets, double *averages, const double *deltas,
    const double *average_deltas, size_t count, double positive_factor,
    double negative_factor, double average_scale, int clamp_regret)
{
    size_t i = 0u;
    __m512d zero = _mm512_setzero_pd();
    __m512d positive = _mm512_set1_pd(positive_factor);
    __m512d negative = _mm512_set1_pd(negative_factor);
    __m512d average_multiplier = _mm512_set1_pd(average_scale);

    for (; i + 8u <= count; i += 8u) {
        __m512d old_regret = _mm512_loadu_pd(regrets + i);
        __mmask8 nonnegative =
            _mm512_cmp_pd_mask(old_regret, zero, _CMP_GE_OQ);
        __m512d factor =
            _mm512_mask_blend_pd(nonnegative, negative, positive);
        __m512d regret =
            _mm512_add_pd(_mm512_mul_pd(old_regret, factor),
                          _mm512_loadu_pd(deltas + i));
        if (clamp_regret) {
            __mmask8 below =
                _mm512_cmp_pd_mask(regret, zero, _CMP_LT_OQ);
            regret = _mm512_mask_blend_pd(below, regret, zero);
        }
        _mm512_storeu_pd(regrets + i, regret);
        _mm512_storeu_pd(
            averages + i,
            _mm512_add_pd(_mm512_loadu_pd(averages + i),
                          _mm512_mul_pd(_mm512_loadu_pd(average_deltas + i),
                                        average_multiplier)));
    }
    for (; i < count; ++i) {
        double old_regret = regrets[i];
        double factor =
            old_regret >= 0.0 ? positive_factor : negative_factor;
        double regret = old_regret * factor + deltas[i];
        regrets[i] = clamp_regret && regret < 0.0 ? 0.0 : regret;
        averages[i] += average_deltas[i] * average_scale;
    }
}
#endif

#if defined(__aarch64__)
static void neon_apply_weighted(double *regrets, double *averages,
                                const double *deltas,
                                const double *average_deltas, size_t count,
                                double positive_factor, double negative_factor,
                                double average_scale, int clamp_regret)
{
    size_t i = 0u;
    float64x2_t zero = vdupq_n_f64(0.0);
    float64x2_t positive = vdupq_n_f64(positive_factor);
    float64x2_t negative = vdupq_n_f64(negative_factor);
    float64x2_t average_multiplier = vdupq_n_f64(average_scale);

    for (; i + 2u <= count; i += 2u) {
        float64x2_t old_regret = vld1q_f64(regrets + i);
        uint64x2_t nonnegative = vcgeq_f64(old_regret, zero);
        float64x2_t factor = vbslq_f64(nonnegative, positive, negative);
        float64x2_t regret =
            vaddq_f64(vmulq_f64(old_regret, factor),
                      vld1q_f64(deltas + i));
        if (clamp_regret) {
            uint64x2_t below = vcltq_f64(regret, zero);
            regret = vbslq_f64(below, zero, regret);
        }
        vst1q_f64(regrets + i, regret);
        vst1q_f64(
            averages + i,
            vaddq_f64(vld1q_f64(averages + i),
                      vmulq_f64(vld1q_f64(average_deltas + i),
                                average_multiplier)));
    }
    for (; i < count; ++i) {
        double old_regret = regrets[i];
        double factor =
            old_regret >= 0.0 ? positive_factor : negative_factor;
        double regret = old_regret * factor + deltas[i];
        regrets[i] = clamp_regret && regret < 0.0 ? 0.0 : regret;
        averages[i] += average_deltas[i] * average_scale;
    }
}
#endif

int pe_compute_simd_apply_weighted(pe_simd_kernel_t kernel, double *regrets,
                                   double *averages, const double *deltas,
                                   const double *average_deltas, size_t count,
                                   double positive_factor,
                                   double negative_factor,
                                   double average_scale, int clamp_regret)
{
    pe_simd_kernel_t selected;

    if (regrets == NULL || averages == NULL || deltas == NULL ||
        average_deltas == NULL || count == 0u ||
        !isfinite(positive_factor) || !isfinite(negative_factor) ||
        !isfinite(average_scale))
        return 0;
    if (pe_simd_kernel_resolve(kernel, &selected, NULL, 0u) != 0)
        return 0;
    switch (selected) {
    case PE_SIMD_KERNEL_AVX512:
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX512F__)
        avx512_apply_weighted(regrets, averages, deltas, average_deltas,
                              count, positive_factor, negative_factor,
                              average_scale, clamp_regret);
        return 1;
#endif
        break;
    case PE_SIMD_KERNEL_AVX2:
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX2__)
        avx2_apply_weighted(regrets, averages, deltas, average_deltas,
                            count, positive_factor, negative_factor,
                            average_scale, clamp_regret);
        return 1;
#endif
        break;
    case PE_SIMD_KERNEL_NEON:
#if defined(__aarch64__)
        neon_apply_weighted(regrets, averages, deltas, average_deltas, count,
                            positive_factor, negative_factor, average_scale,
                            clamp_regret);
        return 1;
#endif
        break;
    case PE_SIMD_KERNEL_AUTO:
    case PE_SIMD_KERNEL_COUNT:
    case PE_SIMD_KERNEL_SCALAR:
    default:
        break;
    }
    scalar_apply_weighted(regrets, averages, deltas, average_deltas, count,
                          positive_factor, negative_factor, average_scale,
                          clamp_regret);
    return 1;
}

/* ------------------------------------------------------------------ *
 * Double sum, dot product and axpy
 * ------------------------------------------------------------------ */

#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX2__)
static PE_COMPUTE_TARGET_AVX2 double avx2_sum(const double *values,
                                               size_t count)
{
    size_t i = 0u;
    __m256d accumulator = _mm256_setzero_pd();
    double lanes[4];
    double sum = 0.0;

    for (; i + 4u <= count; i += 4u)
        accumulator = _mm256_add_pd(accumulator, _mm256_loadu_pd(values + i));
    _mm256_storeu_pd(lanes, accumulator);
    sum = lanes[0] + lanes[1] + lanes[2] + lanes[3];
    for (; i < count; ++i)
        sum += values[i];
    return sum;
}

static PE_COMPUTE_TARGET_AVX2 double avx2_dot(const double *left,
                                               const double *right,
                                               size_t count)
{
    size_t i = 0u;
    __m256d accumulator = _mm256_setzero_pd();
    double lanes[4];
    double sum = 0.0;

    for (; i + 4u <= count; i += 4u)
        accumulator = _mm256_add_pd(
            accumulator,
            _mm256_mul_pd(_mm256_loadu_pd(left + i),
                          _mm256_loadu_pd(right + i)));
    _mm256_storeu_pd(lanes, accumulator);
    sum = lanes[0] + lanes[1] + lanes[2] + lanes[3];
    for (; i < count; ++i)
        sum += left[i] * right[i];
    return sum;
}

static PE_COMPUTE_TARGET_AVX2 void avx2_axpy(double *destination,
                                              const double *source,
                                              double scale, size_t count)
{
    size_t i = 0u;
    __m256d factor = _mm256_set1_pd(scale);

    for (; i + 4u <= count; i += 4u)
        _mm256_storeu_pd(
            destination + i,
            _mm256_add_pd(_mm256_loadu_pd(destination + i),
                          _mm256_mul_pd(_mm256_loadu_pd(source + i), factor)));
    for (; i < count; ++i)
        destination[i] += source[i] * scale;
}
#endif

#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX512F__)
static PE_COMPUTE_TARGET_AVX512 double avx512_sum(const double *values,
                                                   size_t count)
{
    size_t i = 0u;
    __m512d accumulator = _mm512_setzero_pd();
    double lanes[8];
    double sum = 0.0;
    size_t lane;

    for (; i + 8u <= count; i += 8u)
        accumulator = _mm512_add_pd(accumulator, _mm512_loadu_pd(values + i));
    _mm512_storeu_pd(lanes, accumulator);
    for (lane = 0u; lane < 8u; ++lane)
        sum += lanes[lane];
    for (; i < count; ++i)
        sum += values[i];
    return sum;
}

static PE_COMPUTE_TARGET_AVX512 double avx512_dot(const double *left,
                                                   const double *right,
                                                   size_t count)
{
    size_t i = 0u;
    __m512d accumulator = _mm512_setzero_pd();
    double lanes[8];
    double sum = 0.0;
    size_t lane;

    for (; i + 8u <= count; i += 8u)
        accumulator = _mm512_add_pd(
            accumulator,
            _mm512_mul_pd(_mm512_loadu_pd(left + i),
                          _mm512_loadu_pd(right + i)));
    _mm512_storeu_pd(lanes, accumulator);
    for (lane = 0u; lane < 8u; ++lane)
        sum += lanes[lane];
    for (; i < count; ++i)
        sum += left[i] * right[i];
    return sum;
}

static PE_COMPUTE_TARGET_AVX512 void avx512_axpy(double *destination,
                                                  const double *source,
                                                  double scale, size_t count)
{
    size_t i = 0u;
    __m512d factor = _mm512_set1_pd(scale);

    for (; i + 8u <= count; i += 8u)
        _mm512_storeu_pd(
            destination + i,
            _mm512_add_pd(_mm512_loadu_pd(destination + i),
                          _mm512_mul_pd(_mm512_loadu_pd(source + i), factor)));
    for (; i < count; ++i)
        destination[i] += source[i] * scale;
}
#endif

#if defined(__aarch64__)
static double neon_sum(const double *values, size_t count)
{
    size_t i = 0u;
    float64x2_t accumulator = vdupq_n_f64(0.0);
    double lanes[2];
    double sum;

    for (; i + 2u <= count; i += 2u)
        accumulator = vaddq_f64(accumulator, vld1q_f64(values + i));
    vst1q_f64(lanes, accumulator);
    sum = lanes[0] + lanes[1];
    for (; i < count; ++i)
        sum += values[i];
    return sum;
}

static double neon_dot(const double *left, const double *right, size_t count)
{
    size_t i = 0u;
    float64x2_t accumulator = vdupq_n_f64(0.0);
    double lanes[2];
    double sum;

    for (; i + 2u <= count; i += 2u)
        accumulator = vaddq_f64(
            accumulator,
            vmulq_f64(vld1q_f64(left + i), vld1q_f64(right + i)));
    vst1q_f64(lanes, accumulator);
    sum = lanes[0] + lanes[1];
    for (; i < count; ++i)
        sum += left[i] * right[i];
    return sum;
}

static void neon_axpy(double *destination, const double *source, double scale,
                      size_t count)
{
    size_t i = 0u;
    float64x2_t factor = vdupq_n_f64(scale);

    for (; i + 2u <= count; i += 2u)
        vst1q_f64(
            destination + i,
            vaddq_f64(vld1q_f64(destination + i),
                      vmulq_f64(vld1q_f64(source + i), factor)));
    for (; i < count; ++i)
        destination[i] += source[i] * scale;
}
#endif

double pe_compute_simd_sum(pe_simd_kernel_t kernel, const double *values,
                           size_t count)
{
    pe_simd_kernel_t selected;

    if (values == NULL || count == 0u)
        return 0.0;
    if (pe_simd_kernel_resolve(kernel, &selected, NULL, 0u) != 0)
        return 0.0;
    switch (selected) {
    case PE_SIMD_KERNEL_AVX512:
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX512F__)
        return avx512_sum(values, count);
#endif
        break;
    case PE_SIMD_KERNEL_AVX2:
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX2__)
        return avx2_sum(values, count);
#endif
        break;
    case PE_SIMD_KERNEL_NEON:
#if defined(__aarch64__)
        return neon_sum(values, count);
#endif
        break;
    case PE_SIMD_KERNEL_AUTO:
    case PE_SIMD_KERNEL_COUNT:
    case PE_SIMD_KERNEL_SCALAR:
    default:
        break;
    }
    return scalar_sum(values, count);
}

double pe_compute_simd_dot(pe_simd_kernel_t kernel, const double *left,
                           const double *right, size_t count)
{
    pe_simd_kernel_t selected;

    if (left == NULL || right == NULL || count == 0u)
        return 0.0;
    if (pe_simd_kernel_resolve(kernel, &selected, NULL, 0u) != 0)
        return 0.0;
    switch (selected) {
    case PE_SIMD_KERNEL_AVX512:
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX512F__)
        return avx512_dot(left, right, count);
#endif
        break;
    case PE_SIMD_KERNEL_AVX2:
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX2__)
        return avx2_dot(left, right, count);
#endif
        break;
    case PE_SIMD_KERNEL_NEON:
#if defined(__aarch64__)
        return neon_dot(left, right, count);
#endif
        break;
    case PE_SIMD_KERNEL_AUTO:
    case PE_SIMD_KERNEL_COUNT:
    case PE_SIMD_KERNEL_SCALAR:
    default:
        break;
    }
    return scalar_dot(left, right, count);
}

int pe_compute_simd_axpy(pe_simd_kernel_t kernel, double *destination,
                         const double *source, double scale, size_t count)
{
    pe_simd_kernel_t selected;

    if (destination == NULL || source == NULL || count == 0u ||
        !isfinite(scale))
        return 0;
    if (pe_simd_kernel_resolve(kernel, &selected, NULL, 0u) != 0)
        return 0;
    switch (selected) {
    case PE_SIMD_KERNEL_AVX512:
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX512F__)
        avx512_axpy(destination, source, scale, count);
        return 1;
#endif
        break;
    case PE_SIMD_KERNEL_AVX2:
#if defined(PE_COMPUTE_X86_MULTIVERSION) || defined(__AVX2__)
        avx2_axpy(destination, source, scale, count);
        return 1;
#endif
        break;
    case PE_SIMD_KERNEL_NEON:
#if defined(__aarch64__)
        neon_axpy(destination, source, scale, count);
        return 1;
#endif
        break;
    case PE_SIMD_KERNEL_AUTO:
    case PE_SIMD_KERNEL_COUNT:
    case PE_SIMD_KERNEL_SCALAR:
    default:
        break;
    }
    scalar_axpy(destination, source, scale, count);
    return 1;
}
