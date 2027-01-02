/* Integer side-pot settlement for simultaneous boards. */
#ifndef POKER_EVAL_SOLVER_PE_MULTIBOARD_SETTLEMENT_H
#define POKER_EVAL_SOLVER_PE_MULTIBOARD_SETTLEMENT_H
#include <stdint.h>
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif
#define PE_MB_SETTLE_PLAYERS 8
#define PE_MB_SETTLE_BOARDS 4
typedef struct {
    int players, boards, button, hilo;
    uint32_t folded;
    int64_t contributions[PE_MB_SETTLE_PLAYERS];
    /* Higher high rank wins. Lower qualifying low rank wins. */
    uint64_t high[PE_MB_SETTLE_BOARDS][PE_MB_SETTLE_PLAYERS];
    uint64_t low[PE_MB_SETTLE_BOARDS][PE_MB_SETTLE_PLAYERS];
    uint32_t low_qualified[PE_MB_SETTLE_BOARDS];
} pe_mb_settle_input_t;
typedef struct {
    int64_t awards[PE_MB_SETTLE_PLAYERS]; /* Includes refunds. */
    int64_t refunds[PE_MB_SETTLE_PLAYERS];
    int pots;
} pe_mb_settle_result_t;
/* Contributions include uncalled bets. Board order receives odd board chips;
   high receives the odd high/low chip. Ties are paid clockwise from button.
   The caller supplies evaluated ranks for each board and seat. Returns -1 on
   invalid input, leaving the result unchanged. */
int pe_mb_settle(const pe_mb_settle_input_t *input, pe_mb_settle_result_t *result);

/* Optional integer weights per settled pot, in ascending contribution-level
 * order after merging identical eligibility. Refunds are not weighted. Each
 * row must have a positive sum, weights <= 10^15, and zero unused boards.
 * Largest remainders receive leftover chips, ties in board order. The row
 * count must equal the number of settled pots. Failure leaves result intact. */
typedef struct { uint64_t board[PE_MB_SETTLE_BOARDS]; } pe_mb_board_weights_t;
/* Validate a prefix of allocation rows for the given board and pot limits. */
int pe_mb_board_weights_valid(const pe_mb_board_weights_t *weights, size_t rows,
                              size_t max_pots, int boards);
int pe_mb_settle_weighted(const pe_mb_settle_input_t *input,
    const pe_mb_board_weights_t *weights, size_t pot_count,
    pe_mb_settle_result_t *result);
#ifdef __cplusplus
}
#endif
#endif
