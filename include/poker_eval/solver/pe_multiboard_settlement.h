/* Integer side-pot settlement for simultaneous boards. */
#ifndef POKER_EVAL_SOLVER_PE_MULTIBOARD_SETTLEMENT_H
#define POKER_EVAL_SOLVER_PE_MULTIBOARD_SETTLEMENT_H
#include <stdint.h>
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
#ifdef __cplusplus
}
#endif
#endif
