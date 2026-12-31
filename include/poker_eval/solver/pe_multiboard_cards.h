/* Evaluate complete shared-deck boards for the bounded multiway solver. */
#ifndef POKER_EVAL_SOLVER_PE_MULTIBOARD_CARDS_H
#define POKER_EVAL_SOLVER_PE_MULTIBOARD_CARDS_H
#include <poker_eval/solver/pe_multiboard_multiway.h>
#include <poker_eval/solver/pe_multiboard_joint.h>

#ifdef __cplusplus
extern "C" {
#endif
typedef enum { PE_MB_CARDS_NLHE, PE_MB_CARDS_PLO4, PE_MB_CARDS_PLO4_HILO8 } pe_mb_cards_variant_t;
typedef struct {
    pe_mb_cards_variant_t variant;
    int players, boards, dead_count;
    /* StdDeck_MAKE_CARD IDs. NLHE reads two private cards per seat,
       PLO4 reads four. Every board must contain five cards. */
    uint8_t private_cards[PE_MB_MULTI_MAX_PLAYERS][4];
    uint8_t board_cards[PE_MB_SETTLE_BOARDS][PE_MB_JOINT_BOARD_SIZE];
    uint8_t dead[PE_MB_JOINT_CARDS];
} pe_mb_cards_t;

/* All dealt seats, including folded seats, and dead cards must be disjoint.
   Output is unchanged on invalid input. Ranks can be passed directly to
   pe_mb_multi_create_ranked. Low ranks qualify eight-or-better in PLO4 HiLo. */
int pe_mb_multi_rank_cards(const pe_mb_cards_t *cards, pe_mb_multi_ranks_t *ranks);

/* Build a bounded flop game from complete joint deals. All deals must share
   the same variant, board flops and exposed dead cards. Private types are
   assigned per seat in first-seen order, ignoring private-card order.
   If non-NULL, derived receives count entries on success. Future board cards
   remain hidden from the policy. Weights follow the ranked constructor limits. */
pe_mb_multi_context_t *pe_mb_multi_create_cards(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    pe_mb_multi_deal_t *derived, pe_mb_multi_policy_fn policy, void *policy_user);
#ifdef __cplusplus
}
#endif
#endif
