#include <poker_eval/economics/bounty.h>
#include <poker_eval/economics/icm.h>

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
    input.knockout_share[3][0] = 0.75; input.knockout_share[3][3] = 0.25;
    CHECK(pe_bounty_apply(&input, &result) == -1);
    CHECK(pe_bounty_apply_with_rule(&input, PE_BOUNTY_SELF_CASH, &result) == 0);
    CHECK(close_to(result.cash_reward[0], 22.5) && close_to(result.cash_reward[1], 7.5));
    CHECK(close_to(result.cash_reward[3], 10) && close_to(result.bounty_after[3], 0));
    CHECK(close_to(result.bounty_after[0], 32.5) && close_to(result.bounty_after[1], 27.5));
    double bounty_total = 0;
    for (int p = 0; p < input.num_players; ++p) bounty_total += result.cash_reward[p] + result.bounty_after[p];
    CHECK(close_to(bounty_total, 100));
    input.knockout_share[3][0] = 0; input.knockout_share[3][2] = 1;
    input.knockout_share[3][3] = 0;
    CHECK(pe_bounty_apply_with_rule(&input, PE_BOUNTY_SELF_CASH, &result) == -1);
    input.knockout_share[3][2] = 0; input.knockout_share[3][0] = 1;
    CHECK(pe_bounty_apply_with_rule(&input, (pe_bounty_self_rule_t)99, &result) == -1);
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
    {
        const pe_bounty_outcome_t early[] = {{10, 0.75}, {50, 0.25}};
        const pe_bounty_outcome_t late[] = {{100, 1.0}};
        pe_bounty_conditional_distribution_t table[] = {
            {7, 3, 0, early, 2}, {8, 5, 0, late, 1}, {7, 3, 1, late, 1}
        };
        double mean = -1, variance = -1;
        CHECK(pe_bounty_mystery_conditional(table, 3, 7, 3, 3, 0, &mean, &variance) == 0);
        CHECK(close_to(mean, 20) && close_to(variance, 300));
        CHECK(pe_bounty_mystery_conditional(table, 3, 8, 5, 3, 0, &mean, &variance) == 0);
        CHECK(close_to(mean, 100) && close_to(variance, 0));
        CHECK(pe_bounty_mystery_conditional(table, 3, 7, 3, 3, 2, &mean, &variance) == -1);
        CHECK(pe_bounty_mystery_conditional(table, 3, 7, 5, 3, 0, &mean, &variance) == -1);
        CHECK(pe_bounty_mystery_conditional(table, 3, 9, 3, 3, 0, &mean, &variance) == -1);
        table[2].eligible_mask = 5;
        CHECK(pe_bounty_mystery_conditional(table, 3, 7, 3, 3, 0, &mean, &variance) == -1);
        table[2] = table[0];
        CHECK(pe_bounty_mystery_conditional(table, 3, 7, 3, 3, 0, &mean, &variance) == -1);
        CHECK(close_to(mean, 100) && close_to(variance, 0));
    }
    {
        double large[23], large_prob[23];
        for (int i = 0; i < 23; ++i) { large[i] = 1; large_prob[i] = -1; }
        CHECK(pe_icm_satellite_qualification(large, 23, 22, large_prob) == -1);
        CHECK(large_prob[0] == -1);
        CHECK(pe_icm_satellite_qualification(large, 23, 23, large_prob) == 0);
        CHECK(large_prob[22] == 1);
        const double stacks[] = {50, 30, 20};
        double qualification[] = {-1, -1, -1};
        CHECK(pe_icm_satellite_qualification(stacks, 3, 2, qualification) == 0);
        CHECK(close_to(qualification[0], 47.0 / 56.0));
        CHECK(close_to(qualification[1], 27.0 / 40.0));
        CHECK(close_to(qualification[2], 17.0 / 35.0));
        CHECK(close_to(qualification[0] + qualification[1] + qualification[2], 2));
        CHECK(pe_icm_satellite_qualification(stacks, 3, 1, qualification) == 0);
        CHECK(close_to(qualification[0], 0.5));
        CHECK(pe_icm_satellite_qualification(stacks, 3, 4, qualification) == -1);
        CHECK(close_to(qualification[0], 0.5));
        CHECK(pe_icm_satellite_qualification(stacks, 3, 3, qualification) == 0);
        CHECK(close_to(qualification[0], 1) && close_to(qualification[2], 1));
        {
            const double invalid[] = {50, 0, 20};
            CHECK(pe_icm_satellite_qualification(invalid, 3, 3, qualification) == -1);
            CHECK(close_to(qualification[0], 1));
        }
    }
    puts("Bounty transition tests passed");
    return 0;
}
