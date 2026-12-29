/* Check portable OpenCL equity counters and the configured batch capacity. */
#include <poker_eval/gpu/eval_batched_gpu.h>
#include <stdio.h>

int main(void)
{
    gpu_eval_config_t config = gpu_eval_default_config();
    config.preferred_backend = GPU_BACKEND_OPENCL;
    config.max_batch_size = 3;
    gpu_eval_context_t *ctx = gpu_eval_init_batched(&config);
    if (!ctx) {
        fprintf(stderr, "OpenCL device unavailable\n");
        return 77;
    }
    const uint8_t hero[] = {12, 25};
    const uint8_t villain[] = {11, 24};
    const uint8_t boards[] = {
        0, 2, 4, 18, 32,       /* aces win */
        37, 0, 2, 18, 32,      /* kings win */
        47, 48, 49, 50, 51,    /* board royal flush */
        0, 2, 4, 18, 32        /* extra board for capacity check */
    };
    uint64_t wins = 0, ties = 0, losses = 0;
    int result = gpu_eval_equity_holdem(ctx, hero, villain, boards, 3,
                                       &wins, &ties, &losses);
    int too_large = gpu_eval_equity_holdem(ctx, hero, villain, boards, 4,
                                          &wins, &ties, &losses);
    gpu_eval_free(ctx);
    if (result != 0 || wins != 1 || ties != 1 || losses != 1 || too_large == 0) {
        fprintf(stderr, "OpenCL equity counters or capacity check failed: result=%d "
                "wins=%llu ties=%llu losses=%llu capacity=%d\n", result,
                (unsigned long long)wins, (unsigned long long)ties,
                (unsigned long long)losses, too_large);
        return 1;
    }
    puts("OpenCL equity counters matched");
    return 0;
}
