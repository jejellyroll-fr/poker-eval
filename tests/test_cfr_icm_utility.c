#include <assert.h>
#include <math.h>
#include <stdio.h>

#include <poker_eval/engine/solvers/cfr/icm_utility.h>

int main(void)
{
    const double payouts[] = {65.0, 35.0};
    pe_cfr_icm_context_t context;
    assert(pe_cfr_icm_context_init(&context, payouts, 2) == 0);

    const int32_t stacks[] = {1000, 1000};
    assert(fabs(pe_cfr_icm_utility(stacks, 2, 0, &context) - 50.0) < 1e-9);
    assert(fabs(pe_cfr_icm_utility(stacks, 2, 1, &context) - 50.0) < 1e-9);

    const int32_t asymmetric[] = {1500, 500};
    double strong = pe_cfr_icm_utility(asymmetric, 2, 0, &context);
    double short_stack = pe_cfr_icm_utility(asymmetric, 2, 1, &context);
    assert(strong > short_stack);
    assert(fabs(strong + short_stack - 100.0) < 1e-9);

    const int32_t busted[] = {2000, 0};
    assert(fabs(pe_cfr_icm_utility(busted, 2, 0, &context) - 65.0) < 1e-9);
    assert(fabs(pe_cfr_icm_utility(busted, 2, 1, &context) - 35.0) < 1e-9);

    assert(pe_cfr_icm_context_init(&context, payouts, 0) != 0);
    assert(pe_cfr_icm_utility(NULL, 2, 0, &context) == 0.0);
    {
        const int32_t satellite[] = {50, 30, 20};
        const double expected[] = {47.0 / 56.0, 27.0 / 40.0, 17.0 / 35.0};
        if (pe_cfr_satellite_context_init(&context, 2) != 0)
            return 1;
        for (int p = 0; p < 3; ++p)
            if (fabs(pe_cfr_icm_utility(satellite, 3, p, &context) - expected[p]) > 1e-9)
                return 1;
        if (pe_cfr_satellite_context_init(&context, 0) == 0)
            return 1;
    }
    puts("CFR ICM utility tests passed");
    return 0;
}
