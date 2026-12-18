/*
 * pe_compute_simd.h - selectable SIMD kernels for dense solver operations
 * (issue 628).
 *
 * The scalar kernel is the deterministic reference.  NEON, AVX2 and AVX-512
 * kernels implement the same dense operations over contiguous buffers and
 * fall back to the scalar tail for counts that are not a multiple of the
 * vector width.  ISA-specific code is compiled with per-function target
 * attributes where the toolchain supports them; generic builds still run the
 * scalar path.
 *
 * Selection is explicit or automatic.  An explicit request for an ISA that
 * is not compiled, not supported by the host CPU, or not enabled by the OS
 * returns unavailable before any kernel executes.  Automatic mode chooses the
 * widest available kernel and falls back to scalar.
 */

#ifndef POKER_EVAL_PE_COMPUTE_SIMD_H
#define POKER_EVAL_PE_COMPUTE_SIMD_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    PE_SIMD_KERNEL_AUTO = 0,
    PE_SIMD_KERNEL_SCALAR,
    PE_SIMD_KERNEL_NEON,
    PE_SIMD_KERNEL_AVX2,
    PE_SIMD_KERNEL_AVX512,
    PE_SIMD_KERNEL_COUNT
} pe_simd_kernel_t;

#define PE_SIMD_KERNEL_REASON_MAX 192

typedef struct pe_simd_kernel_probe_t
{
    pe_simd_kernel_t requested;
    pe_simd_kernel_t selected;
    int scalar_available;
    int neon_available;
    int avx2_available;
    int avx512_available;
    const char *precision;
} pe_simd_kernel_probe_t;

/** Stable lower-case name: auto, scalar, neon, avx2 or avx512. */
const char *pe_simd_kernel_name(pe_simd_kernel_t kernel);

/** Parse auto/scalar/neon/avx2/avx512 (avx-512 accepted). Returns 0/-1. */
int pe_simd_kernel_parse(const char *text, pe_simd_kernel_t *out);

/**
 * Numeric contract of the solver kernels.  Strategy matching consumes the
 * compute port's F32 rows; regret, average, value and reduction kernels run
 * in F64.  The scalar kernel is the deterministic oracle for both.
 */
const char *pe_simd_kernel_precision(pe_simd_kernel_t kernel);

/**
 * Check whether one explicit kernel can execute on this process.  AUTO is a
 * selection mode, not an executable kernel.  `reason` receives a short
 * explanation when the answer is 0; it is optional.
 */
int pe_simd_kernel_available(pe_simd_kernel_t kernel, char *reason,
                             size_t capacity);

/**
 * Resolve a requested kernel to an executable one.  AUTO resolves to the
 * widest compiled and supported kernel, or SCALAR when none is available.
 * An unavailable explicit request returns -1 and writes no selected kernel.
 */
int pe_simd_kernel_resolve(pe_simd_kernel_t requested,
                           pe_simd_kernel_t *selected, char *reason,
                           size_t capacity);

/** Report per-ISA availability and the automatic selection. Returns 0/-1. */
int pe_simd_kernel_probe(pe_simd_kernel_probe_t *out);

/*
 * Dense operations.  Every operation accepts an explicit kernel or AUTO.
 * An unavailable or invalid kernel returns 0 (or 0.0) and leaves outputs
 * untouched.  Inputs are expected to be finite; callers validate before
 * calling.  Tails, unaligned buffers and counts below one vector are valid.
 */

/** Sum the positive entries. Reduction order is ISA-specific. */
float pe_compute_simd_positive_sum(pe_simd_kernel_t kernel,
                                   const float *values, size_t count);

/**
 * Apply regret matching to one contiguous action span, storing positive
 * regret divided by `positive` and zero for non-positive regrets.  Returns 1
 * when the selected kernel ran and 0 on invalid arguments/unavailable ISA.
 */
int pe_compute_simd_regret_match(pe_simd_kernel_t kernel,
                                 const float *regrets, float *strategies,
                                 size_t count, float positive);

/**
 * Uniform regret update with optional CFR+ clipping and average accumulation:
 *   regrets[i] += deltas[i]; clamp strictly negative values to zero;
 *   averages[i] += average_deltas[i].
 * Returns 1 when the selected kernel ran and 0 otherwise.
 */
int pe_compute_simd_apply_uniform(pe_simd_kernel_t kernel, double *regrets,
                                  double *averages, const double *deltas,
                                  const double *average_deltas, size_t count,
                                  int clamp_regret);

/**
 * Discounted regret update with weighted average accumulation:
 *   factor = old_regret >= 0 ? positive_factor : negative_factor;
 *   regrets[i] = old_regret * factor + deltas[i]; clamp strictly negative
 *   values to zero when requested;
 *   averages[i] += average_deltas[i] * average_scale.
 * Returns 1 when the selected kernel ran and 0 otherwise.
 */
int pe_compute_simd_apply_weighted(pe_simd_kernel_t kernel, double *regrets,
                                   double *averages, const double *deltas,
                                   const double *average_deltas, size_t count,
                                   double positive_factor,
                                   double negative_factor,
                                   double average_scale,
                                   int clamp_regret);

/** Sum a double span, left-to-right for scalar and ISA-ordered otherwise. */
double pe_compute_simd_sum(pe_simd_kernel_t kernel, const double *values,
                           size_t count);

/** Dot product of two double spans. */
double pe_compute_simd_dot(pe_simd_kernel_t kernel, const double *left,
                           const double *right, size_t count);

/** destination[i] += source[i] * scale. Returns 1 when the kernel ran. */
int pe_compute_simd_axpy(pe_simd_kernel_t kernel, double *destination,
                         const double *source, double scale, size_t count);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_COMPUTE_SIMD_H */
