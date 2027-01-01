#include <poker_eval/economics/tournament_utility.h>
#include "../solver/domain/finite_double.h"

int pe_tournament_terminal_evaluate(const pe_tournament_terminal_t *terminal,
                                    const double *payouts, int num_payouts,
                                    pe_tournament_utility_t *out)
{
    pe_tournament_utility_t result = {0};
    icm_input_t input = {0};
    icm_result_t icm = {0};
    int active[ICM_MAX_PLAYERS], seen[ICM_MAX_PLAYERS + 1] = {0};
    int n, count = 0;
    if (!terminal || !payouts || !out) return -1;
    n = terminal->num_players;
    if (n < 2 || n > ICM_MAX_PLAYERS || num_payouts < 1 || num_payouts > n) return -1;
    for (int i = 0; i < num_payouts; ++i)
        if (!pe_finite_double(payouts[i]) || payouts[i] < 0.0 ||
            (i && payouts[i] > payouts[i-1])) return -1;
    for (int p = 0; p < n; ++p) {
        if (terminal->stacks[p] < 0 || !pe_finite_double(terminal->cash_reward[p]) ||
            terminal->cash_reward[p] < 0.0) return -1;
        if (terminal->stacks[p] > 0) {
            if (terminal->finish_position[p] != 0) return -1;
            active[count++] = p;
        }
    }
    /* Factorial ICM is bounded before invoking the recursive calculator. */
    if (!count || count > 8) return -1;
    for (int p = 0; p < n; ++p) {
        int place = terminal->finish_position[p];
        if (!terminal->stacks[p]) {
            if (place <= count || place > n || seen[place]) return -1;
            seen[place] = 1;
            if (place <= num_payouts) result.prize_ev[p] = payouts[place - 1];
        }
        result.bounty_ev[p] = terminal->cash_reward[p];
    }
    input.num_players = count;
    input.num_payouts = count < num_payouts ? count : num_payouts;
    /* The existing ICM recursion supports at most 21 finish positions. */
    if (input.num_payouts > 21) return -1;
    for (int i = 0; i < count; ++i) input.stacks[i] = terminal->stacks[active[i]];
    for (int i = 0; i < input.num_payouts; ++i) input.payouts[i] = payouts[i];
    if (pe_icm_calculate(&input, &icm)) return -1;
    for (int i = 0; i < count; ++i) result.prize_ev[active[i]] = icm.icm_ev[i];
    for (int p = 0; p < n; ++p) {
        result.total[p] = result.prize_ev[p] + result.bounty_ev[p];
        if (!pe_finite_double(result.total[p])) return -1;
    }
    *out = result;
    return 0;
}
