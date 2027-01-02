/* GPU-03: the CUDA adapter is linkable and gated in a no-CUDA build. */

#include <poker_eval/solver/pe_compute.h>

#include <stdio.h>
#include <string.h>

int main(void)
{
    const pe_compute_ops_t *ops = pe_compute_cuda_ops();
    pe_compute_config_t cfg = {0};
    void *backend = (void *)1;
    char reason[160];
    pe_cuda_update_profile_t profile = {0};

    if (pe_compute_cuda_profile_enable(NULL) == 0 ||
        pe_compute_cuda_profile_read(NULL, &profile) == 0)
    {
        fprintf(stderr, "CUDA profiling accepted a NULL context\n");
        return 1;
    }
    cfg.terminal_batch_size = 100000u;
    if (ops == NULL || ops->name == NULL || ops->create == NULL ||
        ops->terminal_eval_batch == NULL) {
        fprintf(stderr, "CUDA compute port is incomplete\n");
        return 1;
    }
    if ((ops->capabilities(NULL) & PE_CAP_GPU_TERMINAL_EVAL) != 0u) {
        fprintf(stderr, "CUDA capability bypassed the GPU-05 parity gate\n");
        return 1;
    }
    if (!pe_compute_cuda_support(&cfg, reason, sizeof(reason)) ||
        pe_compute_cuda_support(NULL, reason, sizeof(reason)) ||
        reason[0] == '\0') {
        fprintf(stderr, "CUDA configuration support check failed\n");
        return 1;
    }
    cfg.policy_mode = PE_POLICY_EXPONENTIAL;
    if (pe_compute_cuda_support(&cfg, reason, sizeof(reason)) ||
        strstr(reason, "policy") == NULL ||
        ops->create(&backend, &cfg) == 0 || backend != NULL) {
        fprintf(stderr, "CUDA accepted an unsupported policy\n");
        return 1;
    }
    cfg.policy_mode = PE_POLICY_REGRET_MATCHING;
    cfg.regret_mode = PE_REGRET_PREDICTIVE_PLUS;
    if (pe_compute_cuda_support(&cfg, reason, sizeof(reason)) ||
        strstr(reason, "regret") == NULL) {
        fprintf(stderr, "CUDA accepted unsupported predictive regret\n");
        return 1;
    }
    cfg.regret_mode = PE_REGRET_DCFR;
    cfg.averaging_mode = PE_AVG_IMPORTANCE;
    if (pe_compute_cuda_support(&cfg, reason, sizeof(reason)) ||
        strstr(reason, "averaging") == NULL) {
        fprintf(stderr, "CUDA accepted unsupported averaging\n");
        return 1;
    }
    cfg.averaging_mode = PE_AVG_POWER;
    if (!pe_compute_cuda_support(&cfg, reason, sizeof(reason)) ||
        reason[0] != '\0') {
        fprintf(stderr, "CUDA refused DCFR power averaging\n");
        return 1;
    }
    if (ops->create(&backend, &cfg) == 0) {
        if (pe_compute_cuda_profile_read(backend, &profile) == 0 ||
            pe_compute_cuda_profile_enable(backend) != 0 ||
            pe_compute_cuda_profile_read(backend, &profile) != 0 ||
            profile.updates != 0u || profile.peak_device_bytes != 0u)
        {
            fprintf(stderr, "CUDA profiling initialization failed\n");
            ops->destroy(backend);
            return 1;
        }
        ops->destroy(backend);
    } else if (backend != NULL) {
        fprintf(stderr, "CUDA create failed but returned a backend\n");
        return 1;
    }
    puts("test_compute_cuda: conditional CUDA port and gate passed");
    return 0;
}
