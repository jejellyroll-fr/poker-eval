#include <poker_eval/economics/bounty.h>

#include <math.h>
#include <string.h>

#include "../solver/domain/finite_double.h"

int pe_bounty_apply_with_rule(const pe_bounty_input_t *input,
                             pe_bounty_self_rule_t self_rule, pe_bounty_result_t *result)
{
    pe_bounty_result_t next;
    double before = 0.0, after = 0.0, fraction;
    int n;
    if (!input || !result || input->num_players < 2 || input->num_players > ICM_MAX_PLAYERS ||
        (self_rule != PE_BOUNTY_SELF_REJECT && self_rule != PE_BOUNTY_SELF_CASH))
        return -1;
    n = input->num_players;
    if (input->mode == PE_BOUNTY_FIXED) {
        if (!pe_finite_double(input->cash_fraction) ||
            input->cash_fraction < 1.0 || input->cash_fraction > 1.0)
            return -1;
        fraction = 1.0;
    } else if (input->mode == PE_BOUNTY_PROGRESSIVE) {
        fraction = input->cash_fraction;
        if (!pe_finite_double(fraction) || fraction < 0.0 || fraction > 1.0)
            return -1;
    } else {
        return -1;
    }
    memset(&next, 0, sizeof(next));
    for (int p = 0; p < n; ++p) {
        double a = input->stacks_before[p], b = input->stacks_after[p];
        double bounty = input->bounty_before[p];
        if (!pe_finite_double(a) || !pe_finite_double(b) || !pe_finite_double(bounty) ||
            a < 0.0 || b < 0.0 || bounty < 0.0 || (a <= 0.0 && (b > 0.0 || bounty > 0.0)))
            return -1;
        before += a;
        after += b;
        next.eliminated[p] = a > 0.0 && b <= 0.0;
        next.bounty_after[p] = next.eliminated[p] ? 0.0 : bounty;
    }
    if (!pe_finite_double(before) || !pe_finite_double(after) || before <= 0.0 ||
        fabs(before - after) > 1e-9 * before)
        return -1;

    for (int victim = 0; victim < n; ++victim) {
        double sum = 0.0;
        for (int recipient = 0; recipient < n; ++recipient) {
            double share = input->knockout_share[victim][recipient];
            if (!pe_finite_double(share) || share < 0.0 || share > 1.0 ||
                (share > 0.0 && (!next.eliminated[victim] ||
                    (victim == recipient ? self_rule != PE_BOUNTY_SELF_CASH :
                     input->stacks_after[recipient] <= 0.0))))
                return -1;
            sum += share;
        }
        if (next.eliminated[victim] ? fabs(sum - 1.0) > 1e-9 : sum > 0.0)
            return -1;
        for (int recipient = 0; recipient < n; ++recipient) {
            double reward = input->bounty_before[victim] * input->knockout_share[victim][recipient];
            if (victim == recipient && self_rule == PE_BOUNTY_SELF_CASH)
                next.cash_reward[recipient] += reward;
            else {
                next.cash_reward[recipient] += reward * fraction;
                next.bounty_after[recipient] += reward * (1.0 - fraction);
            }
            if (!pe_finite_double(next.cash_reward[recipient]) ||
                !pe_finite_double(next.bounty_after[recipient]))
                return -1;
        }
    }
    *result = next;
    return 0;
}

int pe_bounty_apply(const pe_bounty_input_t *input, pe_bounty_result_t *result)
{
    return pe_bounty_apply_with_rule(input, PE_BOUNTY_SELF_REJECT, result);
}

int pe_bounty_mystery_moments(const pe_bounty_outcome_t *outcomes, size_t count,
                             double *mean, double *variance)
{
    double probability = 0.0, expected = 0.0, spread = 0.0;
    if (!outcomes || !count || count > 1000000 || !mean || !variance || mean == variance)
        return -1;
    for (size_t i = 0; i < count; ++i) {
        double reward = outcomes[i].reward, p = outcomes[i].probability;
        if (!pe_finite_double(reward) || !pe_finite_double(p) || reward < 0.0 || p < 0.0 || p > 1.0)
            return -1;
        probability += p;
        expected += p * reward;
    }
    if (!pe_finite_double(expected) || fabs(probability - 1.0) > 1e-9)
        return -1;
    expected /= probability;
    for (size_t i = 0; i < count; ++i) {
        double delta = outcomes[i].reward - expected;
        if (outcomes[i].probability > 0.0)
            spread += outcomes[i].probability * delta * delta;
    }
    spread /= probability;
    if (!pe_finite_double(spread))
        return -1;
    *mean = expected;
    *variance = spread;
    return 0;
}

int pe_bounty_mystery_conditional(
    const pe_bounty_conditional_distribution_t *distributions, size_t count,
    uint64_t event_state, uint32_t eligible_mask, int num_players, int recipient,
    double *mean, double *variance)
{
    const pe_bounty_conditional_distribution_t *match = NULL;
    uint32_t valid_mask;
    if (!distributions || !count || num_players < 2 || num_players > ICM_MAX_PLAYERS || num_players > 31 ||
        recipient < 0 || recipient >= num_players || !mean || !variance || mean == variance)
        return -1;
    valid_mask = (UINT32_C(1) << num_players) - UINT32_C(1);
    if ((eligible_mask & ~valid_mask) || !(eligible_mask & (UINT32_C(1) << recipient)))
        return -1;
    for (size_t i = 0; i < count; ++i) {
        const pe_bounty_conditional_distribution_t *entry = &distributions[i];
        if (entry->event_state != event_state)
            continue;
        if (entry->eligible_mask != eligible_mask)
            return -1;
        if (entry->recipient != recipient)
            continue;
        if (match)
            return -1;
        match = entry;
    }
    if (!match)
        return -1;
    return pe_bounty_mystery_moments(match->outcomes, match->count, mean, variance);
}
