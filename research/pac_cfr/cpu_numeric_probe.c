/* Probe the existing CPU SIMD implementation under round-to-nearest. */
#include <poker_eval/solver/pe_compute_simd.h>
#include <fenv.h>
#include <float.h>
#include <math.h>
#include <stdio.h>

static int print_updates(pe_simd_kernel_t kernel, const double *left,
                         const double *right, size_t count)
{
    double regrets[128], averages[128];
    int emitted = 0;
    printf(",\"updates\":[");
    for (int weighted = 0; weighted <= 1; ++weighted) {
        for (int clamp = 0; clamp <= 1; ++clamp) {
            for (size_t i = 0; i < count; ++i) {
                regrets[i] = left[i];
                averages[i] = right[i];
            }
            int ok = weighted
                ? pe_compute_simd_apply_weighted(kernel, regrets, averages, right, left,
                                                 count, 0.75, 0.5, 0.25, clamp)
                : pe_compute_simd_apply_uniform(kernel, regrets, averages, right, left, count, clamp);
            if (!ok) return 1;
            printf("%s{\"weighted\":%s,\"clamp\":%s,\"regrets\":[",
                   emitted++ ? "," : "", weighted ? "true" : "false", clamp ? "true" : "false");
            for (size_t i = 0; i < count; ++i) {
                if (!isfinite(regrets[i]) || !isfinite(averages[i])) return 1;
                printf("%s\"%a\"", i ? "," : "", regrets[i]);
            }
            printf("],\"averages\":[");
            for (size_t i = 0; i < count; ++i)
                printf("%s\"%a\"", i ? "," : "", averages[i]);
            printf("]}");
        }
    }
    printf("]}");
    return 0;
}

int main(void)
{
    double left[128], right[128];
    float regrets[128], policy[128];
    volatile float fmin = FLT_MIN, fhalf = 0.5f;
    volatile double dmin = DBL_MIN, dhalf = 0.5;
    size_t count;
    if (scanf("%zu", &count) != 1 || !count || count > 128) return 1;
    for (size_t i = 0; i < count; ++i) {
        if (scanf("%la %la", &left[i], &right[i]) != 2 ||
            !isfinite(left[i]) || !isfinite(right[i])) return 1;
        regrets[i] = (float)left[i];
        if (!isfinite(regrets[i])) return 1;
    }
    printf("{\"round_nearest\":%s,\"gradual_f32\":%s,\"gradual_f64\":%s,"
           "\"flt_eval_method\":%d,\"kernels\":[",
           fegetround() == FE_TONEAREST ? "true" : "false",
           fmin * fhalf > 0.0f ? "true" : "false",
           dmin * dhalf > 0.0 ? "true" : "false", FLT_EVAL_METHOD);
    int emitted = 0;
    for (int k = PE_SIMD_KERNEL_SCALAR; k < PE_SIMD_KERNEL_COUNT; ++k) {
        pe_simd_kernel_t kernel = (pe_simd_kernel_t)k;
        if (!pe_simd_kernel_available(kernel, NULL, 0)) continue;
        double dot = pe_compute_simd_dot(kernel, left, right, count);
        float positive = pe_compute_simd_positive_sum(kernel, regrets, count);
        int normalized = pe_compute_simd_regret_match(kernel, regrets, policy, count, positive);
        if (!isfinite(dot) || !isfinite(positive)) return 1;
        printf("%s{\"kernel\":\"%s\",\"dot\":\"%a\",\"positive_sum\":\"%a\","
               "\"normalized\":%s,\"policy\":[", emitted++ ? "," : "",
               pe_simd_kernel_name(kernel), dot, (double)positive,
               normalized ? "true" : "false");
        if (normalized) {
            for (size_t i = 0; i < count; ++i) {
                if (!isfinite(policy[i])) return 1;
                printf("%s\"%a\"", i ? "," : "", (double)policy[i]);
            }
        }
        printf("]");
        if (print_updates(kernel, left, right, count)) return 1;
    }
    puts("]}");
    return 0;
}
