/* Bounded two-board HU flop check/jam game for the external solver port. */
#ifndef POKER_EVAL_SOLVER_PE_MULTIBOARD_HU_H
#define POKER_EVAL_SOLVER_PE_MULTIBOARD_HU_H

#include <poker_eval/solver/pe_external_traversal.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_MULTIBOARD_HU_MAX_TYPES 16
#define PE_MULTIBOARD_HU_MAX_DEALS 256
#define PE_MULTIBOARD_HU_MAX_WEIGHT 4096

typedef struct {
    uint8_t type[2];
    uint32_t weight;
    /* Conditional player-zero net chips after both check or a jam is called.
       These values must already include the joint board and pot settlement. */
    double checked;
    double called;
} pe_multiboard_hu_deal_t;

typedef enum { PE_MB_HU_NL, PE_MB_HU_PL, PE_MB_HU_FL } pe_multiboard_hu_limit_t;
typedef struct {
    pe_multiboard_hu_limit_t limit;
    double ante, starting_stack, fixed_raise;
} pe_multiboard_hu_rules_t;

typedef struct { uint16_t deal; uint8_t stage; } pe_multiboard_hu_node_t;

typedef struct {
    pe_external_game_t game;
    pe_multiboard_hu_deal_t deals[PE_MULTIBOARD_HU_MAX_DEALS];
    pe_multiboard_hu_node_t root, nodes[PE_MULTIBOARD_HU_MAX_DEALS][8];
    uint16_t outcomes[PE_MULTIBOARD_HU_MAX_WEIGHT];
    uint32_t outcome_count;
    pe_multiboard_hu_rules_t rules;
    /* Probability of action 1 at opening/after-check (0) or facing a jam (1). */
    double probability[2][PE_MULTIBOARD_HU_MAX_TYPES][2];
} pe_multiboard_hu_t;

/* Initialize in place. The context must not move or be copied while its game
 * is in use. Each row represents one compatible private-type pair. Integer
 * weights define the joint chance distribution. No hidden cards enter keys. */
int pe_multiboard_hu_init(pe_multiboard_hu_t *context,
                          const pe_multiboard_hu_deal_t *deals,
                          size_t count, const pe_multiboard_hu_rules_t *rules);
int pe_multiboard_hu_set_probability(pe_multiboard_hu_t *context, int player,
                                     int type, int facing, double probability);

#ifdef __cplusplus
}
#endif
#endif
