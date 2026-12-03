#include <poker_eval/solver/pe_strategy_practice.h>

#include <assert.h>
#include <math.h>
#include <stdio.h>

int main(void)
{
    const double target[] = {0.7, 0.3};
    const size_t matched[] = {70u, 30u};
    const size_t all_first[] = {100u, 0u};
    const size_t no_trials[] = {0u, 0u};
    size_t trials = 0u;
    size_t action = SIZE_MAX;
    double distance = -1.0;

    assert(pe_strategy_frequency_fidelity_v1(target, matched, 2u, &distance,
                                              &trials) ==
           PE_STRATEGY_PRACTICE_OK);
    assert(trials == 100u && fabs(distance) < 1e-12);
    assert(pe_strategy_frequency_fidelity_v1(target, all_first, 2u, &distance,
                                              &trials) ==
           PE_STRATEGY_PRACTICE_OK);
    assert(fabs(distance - 0.3) < 1e-12);
    assert(pe_strategy_frequency_fidelity_v1(target, no_trials, 2u, &distance,
                                              &trials) ==
           PE_STRATEGY_PRACTICE_ERR_INVALID_INPUT);

    assert(pe_strategy_mix_sample_v1(target, 2u, 0.0, &action) ==
           PE_STRATEGY_PRACTICE_OK && action == 0u);
    assert(pe_strategy_mix_sample_v1(target, 2u, 0.699999, &action) ==
           PE_STRATEGY_PRACTICE_OK && action == 0u);
    assert(pe_strategy_mix_sample_v1(target, 2u, 0.7, &action) ==
           PE_STRATEGY_PRACTICE_OK && action == 1u);
    assert(pe_strategy_mix_sample_v1(target, 2u, 1.0, &action) ==
           PE_STRATEGY_PRACTICE_ERR_INVALID_INPUT);

    puts("test_pe_strategy_practice: OK");
    return 0;
}
