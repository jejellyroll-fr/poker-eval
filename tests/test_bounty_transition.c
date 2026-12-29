#include <poker_eval/economics/bounty.h>

#include <math.h>
#include <stdio.h>
#include <string.h>

#define CHECK(condition) do { if (!(condition)) { \
    fprintf(stderr, "check failed at line %d: %s\n", __LINE__, #condition); return 1; \
} } while (0)

static int close_to(double a, double b) { return fabs(a - b) < 1e-9; }

int main(void)
{
    pe_bounty_input_t input = {0};
    pe_bounty_result_t result, unchanged;
    input.num_players = 4;
    input.mode = PE_BOUNTY_PROGRESSIVE;
    input.cash_fraction = 0.5;
    input.stacks_before[0] = 100; input.stacks_before[1] = 80;
    input.stacks_before[2] = 50; input.stacks_before[3] = 50;
    input.stacks_after[0] = 180; input.stacks_after[1] = 100;
    input.bounty_before[0] = 10; input.bounty_before[1] = 20;
    input.bounty_before[2] = 30; input.bounty_before[3] = 40;
    /* Explicit settlement attribution for two simultaneous knockouts. */
    input.knockout_share[2][0] = 0.5; input.knockout_share[2][1] = 0.5;
    input.knockout_share[3][0] = 1.0;
    CHECK(pe_bounty_apply(&input, &result) == 0);
    CHECK(result.eliminated[2] && result.eliminated[3]);
    CHECK(close_to(result.cash_reward[0], 27.5));
    CHECK(close_to(result.cash_reward[1], 7.5));
    CHECK(close_to(result.bounty_after[0], 37.5));
    CHECK(close_to(result.bounty_after[1], 27.5));
    CHECK(close_to(result.bounty_after[2], 0) && close_to(result.bounty_after[3], 0));
    input.mode = PE_BOUNTY_FIXED; input.cash_fraction = 1;
    CHECK(pe_bounty_apply(&input, &result) == 0);
    CHECK(close_to(result.cash_reward[0], 55));
    CHECK(close_to(result.cash_reward[1], 15));
    CHECK(close_to(result.bounty_after[0], 10));
    CHECK(close_to(result.bounty_after[1], 20));

    memset(&unchanged, 0x5a, sizeof(unchanged));
    result = unchanged;
    input.knockout_share[3][0] = 0.5;
    CHECK(pe_bounty_apply(&input, &result) == -1);
    CHECK(memcmp(&result, &unchanged, sizeof(result)) == 0);
    input.knockout_share[3][0] = 0; input.knockout_share[3][3] = 1;
    CHECK(pe_bounty_apply(&input, &result) == -1);
    input.knockout_share[3][3] = 0; input.knockout_share[3][0] = 1;
    input.stacks_after[0] = 181;
    CHECK(pe_bounty_apply(&input, &result) == -1);
    input.stacks_after[0] = 180; input.bounty_before[0] = NAN;
    CHECK(pe_bounty_apply(&input, &result) == -1);
    CHECK(pe_bounty_apply(NULL, &result) == -1);
    {
        pe_bounty_outcome_t outcomes[] = {{10, 0.75}, {50, 0.25}};
        double mean = 0, variance = 0;
        CHECK(pe_bounty_mystery_moments(outcomes, 2, &mean, &variance) == 0);
        CHECK(close_to(mean, 20) && close_to(variance, 300));
        outcomes[0].probability = 0.5;
        CHECK(pe_bounty_mystery_moments(outcomes, 2, &mean, &variance) == -1);
        CHECK(close_to(mean, 20) && close_to(variance, 300));
    }
    puts("Bounty transition tests passed");
    return 0;
}
