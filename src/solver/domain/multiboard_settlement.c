#include <poker_eval/solver/pe_multiboard_settlement.h>
#include <string.h>

typedef struct { int64_t amount; uint32_t eligible; } pot_t;
static int popcount(uint32_t x)
{
    int count = 0;
    while (x) { x &= x - 1u; ++count; }
    return count;
}

int pe_mb_board_weights_valid(const pe_mb_board_weights_t *weights, size_t rows,
                              size_t max_pots, int boards)
{
    if (boards < 2 || boards > PE_MB_SETTLE_BOARDS || rows > max_pots ||
        max_pots >= PE_MB_SETTLE_PLAYERS || (rows && !weights)) return 0;
    for (size_t k = 0; k < rows; ++k) {
        uint64_t total = 0;
        for (int b = 0; b < PE_MB_SETTLE_BOARDS; ++b) {
            uint64_t w = weights[k].board[b];
            if (w > UINT64_C(1000000000000000) || (b >= boards && w)) return 0;
            total += w;
        }
        if (!total) return 0;
    }
    return 1;
}
static void distribute(int64_t amount, uint32_t winners, int n, int button, int64_t *awards)
{
    int count = popcount(winners);
    int64_t each = amount / count, odd = amount % count;
    for (int d = 1; d <= n; ++d) {
        int p = (button + d) % n;
        if (winners & (1u << p)) {
            awards[p] += each + (odd > 0);
            if (odd > 0) --odd;
        }
    }
}

/* Compute floor(amount * weight / total) and its remainder without a
   nonportable wide integer or overflowing the chip product. The validated
   weight sum is at most 4 * 10^15, so the intermediate remainder fits. */
static uint64_t weighted_share(uint64_t amount, uint64_t weight, uint64_t total,
                               uint64_t *remainder)
{
    uint64_t quotient = 0, rem = 0;
    for (int bit = 62; bit >= 0; --bit) {
        rem = 2 * rem + (((amount >> bit) & 1u) ? weight : 0);
        quotient = 2 * quotient + rem / total;
        rem %= total;
    }
    *remainder = rem;
    return quotient;
}

static int settle(const pe_mb_settle_input_t *in, const pe_mb_board_weights_t *weights,
                  size_t pot_count, int weighted, pe_mb_settle_result_t *result)
{
    pe_mb_settle_result_t out = {{0}, {0}, 0};
    pot_t pots[PE_MB_SETTLE_PLAYERS] = {{0}};
    if (!in || !result || in->players < 2 || in->players > PE_MB_SETTLE_PLAYERS ||
        in->boards < 2 || in->boards > PE_MB_SETTLE_BOARDS ||
        in->button < 0 || in->button >= in->players || (in->hilo != 0 && in->hilo != 1)) return -1;
    int n = in->players;
    uint32_t all = (1u << n) - 1u;
    if ((in->folded & ~all) || in->folded == all) return -1;
    for (int b = 0; b < in->boards; ++b)
        if ((in->low_qualified[b] & ~all) || (!in->hilo && in->low_qualified[b])) return -1;
    for (int p = 0; p < n; ++p)
        if (in->contributions[p] < 0 || in->contributions[p] > INT64_C(1000000000000000)) return -1;
    int64_t previous = 0;
    for (;;) {
        int64_t level = INT64_MAX;
        uint32_t contributors = 0;
        for (int p = 0; p < n; ++p)
            if (in->contributions[p] > previous && in->contributions[p] < level)
                level = in->contributions[p];
        if (level == INT64_MAX) break;
        for (int p = 0; p < n; ++p)
            if (in->contributions[p] >= level) contributors |= 1u << p;
        int64_t amount = (level - previous) * popcount(contributors);
        previous = level;
        if (popcount(contributors) == 1) {
            if (contributors & in->folded) return -1;
            for (int p = 0; p < n; ++p) if (contributors & (1u << p)) out.refunds[p] += amount;
            continue;
        }
        uint32_t eligible = contributors & ~in->folded;
        if (!eligible) return -1;
        /* Folded contribution thresholds do not split an otherwise identical pot. */
        if (out.pots && pots[out.pots - 1].eligible == eligible)
            pots[out.pots - 1].amount += amount;
        else {
            pots[out.pots].amount = amount;
            pots[out.pots++].eligible = eligible;
        }
    }
    if (weighted && (pot_count != (size_t)out.pots ||
        !pe_mb_board_weights_valid(weights, pot_count, (size_t)n - 1u, in->boards))) return -1;
    for (int k = 0; k < out.pots; ++k) {
        int64_t shares[PE_MB_SETTLE_BOARDS] = {0};
        if (weighted) {
            uint64_t total = 0, assigned = 0, rem[PE_MB_SETTLE_BOARDS] = {0};
            unsigned used = 0;
            for (int b = 0; b < in->boards; ++b) total += weights[k].board[b];
            for (int b = 0; b < in->boards; ++b) {
                uint64_t share = weighted_share((uint64_t)pots[k].amount, weights[k].board[b], total, &rem[b]);
                shares[b] = (int64_t)share; assigned += share;
            }
            for (uint64_t left = (uint64_t)pots[k].amount - assigned; left; --left) {
                int best = -1;
                for (int b = 0; b < in->boards; ++b)
                    if (!(used & (1u << b)) && (best < 0 || rem[b] > rem[best])) best = b;
                if (best < 0) return -1;
                ++shares[best]; used |= 1u << best;
            }
        } else {
            for (int b = 0; b < in->boards; ++b)
                shares[b] = pots[k].amount / in->boards + (b < pots[k].amount % in->boards);
        }
        for (int b = 0; b < in->boards; ++b) {
            int64_t share = shares[b];
            uint32_t high = 0, low = 0;
            uint64_t best_high = 0, best_low = UINT64_MAX;
            for (int p = 0; p < n; ++p) if (pots[k].eligible & (1u << p)) {
                if (!high || in->high[b][p] > best_high) { best_high = in->high[b][p]; high = 0; }
                if (in->high[b][p] == best_high) high |= 1u << p;
                if (in->hilo && (in->low_qualified[b] & (1u << p))) {
                    if (!low || in->low[b][p] < best_low) { best_low = in->low[b][p]; low = 0; }
                    if (in->low[b][p] == best_low) low |= 1u << p;
                }
            }
            int64_t high_share = low ? share / 2 + share % 2 : share;
            distribute(high_share, high, n, in->button, out.awards);
            if (low) distribute(share - high_share, low, n, in->button, out.awards);
        }
    }
    for (int p = 0; p < n; ++p) out.awards[p] += out.refunds[p];
    *result = out;
    return 0;
}

int pe_mb_settle(const pe_mb_settle_input_t *in, pe_mb_settle_result_t *result)
{
    return settle(in, NULL, 0, 0, result);
}

int pe_mb_settle_weighted(const pe_mb_settle_input_t *in,
                         const pe_mb_board_weights_t *weights, size_t pot_count,
                         pe_mb_settle_result_t *result)
{
    return settle(in, weights, pot_count, 1, result);
}
