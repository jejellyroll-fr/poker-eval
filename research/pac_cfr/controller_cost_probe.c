/* Isolated cost of the production precision controller. No storage writes. */
#define _POSIX_C_SOURCE 200809L
#include <poker_eval/solver/pe_adaptive_precision.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define MAX_COMBOS 128
#define BANKS 8
#define ACTIONS 3

/* Volatile reads keep the validation-only baseline from being hoisted. */
static int validate_values(const volatile double *values, size_t count)
{
    for (size_t i = 0; i < count; ++i)
        if (!isfinite(values[i])) return -1;
    return 0;
}

int main(int argc, char **argv)
{
    double values[BANKS][ACTIONS * MAX_COMBOS];
    pe_adaptive_precision_block_t initial;
    struct timespec start, end;
    char *tail;
    unsigned long combos, iterations;
    unsigned long long counts[3] = {0, 0, 0};
    unsigned long long elapsed;
    double budget;
    int scenario, controller;

    if (argc != 5) return 2;
    scenario = !strcmp(argv[1], "reduced") ? 0 :
               !strcmp(argv[1], "float") ? 1 :
               !strcmp(argv[1], "tie") ? 2 : -1;
    controller = !strcmp(argv[2], "controller") ? 1 :
                 !strcmp(argv[2], "validate") ? 0 : -1;
    combos = strtoul(argv[3], &tail, 10);
    if (*tail || !combos || combos > MAX_COMBOS) return 2;
    iterations = strtoul(argv[4], &tail, 10);
    if (*tail || !iterations || iterations > 10000000UL ||
        scenario < 0 || controller < 0) return 2;
    budget = scenario == 0 ? 0.01 : 0.000001;
    if (pe_adaptive_precision_block_init(&initial, budget)) return 1;
    for (size_t bank = 0; bank < BANKS; ++bank)
        for (size_t action = 0; action < ACTIONS; ++action)
            for (size_t combo = 0; combo < combos; ++combo)
            {
                double rank = scenario == 2 && action == 2 ? 1.0 : (double)action;
                values[bank][action * combos + combo] =
                    (rank + 1.0) * 1.23456789 + (double)(combo + bank) * 0.00123;
            }

    if (clock_gettime(CLOCK_MONOTONIC, &start)) return 1;
    for (unsigned long n = 0; n < iterations; ++n)
    {
        const double *input = values[n % BANKS];
        if (controller)
        {
            /* Independent first updates keep accumulated error fixed across
               iterations. Each iteration includes planning and committing. */
            pe_adaptive_precision_block_t block = initial;
            pe_adaptive_precision_result_t result;
            if (pe_adaptive_precision_block_plan(&block, NULL, input, ACTIONS, combos, &result) ||
                pe_adaptive_precision_block_commit(&block, &result)) return 1;
            if (block.precision == PE_PREC_FIXED16) counts[0]++;
            else if (block.precision == PE_PREC_F32) counts[1]++;
            else if (block.precision == PE_PREC_F64) counts[2]++;
            else return 1;
        }
        else
        {
            if (validate_values(input, ACTIONS * combos)) return 1;
        }
    }
    if (clock_gettime(CLOCK_MONOTONIC, &end)) return 1;
    long long ns = (end.tv_sec - start.tv_sec) * 1000000000LL + end.tv_nsec - start.tv_nsec;
    if (ns <= 0) return 1;
    elapsed = (unsigned long long)ns;
    printf("{\"elapsed_ns\":%llu,\"block_bytes\":%zu,\"counts\":[%llu,%llu,%llu]}\n",
           elapsed, sizeof(initial), counts[0], counts[1], counts[2]);
    return 0;
}
