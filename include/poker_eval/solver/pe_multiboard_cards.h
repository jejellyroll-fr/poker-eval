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

/* Card-validated flop game with per-pot board allocations. Rows follow
   pe_mb_multi_create_ranked_weighted. Outputs are unchanged on failure. */
pe_mb_multi_context_t *pe_mb_multi_create_cards_weighted(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    const pe_mb_board_weights_t *board_weights, size_t pot_rows, pe_mb_multi_deal_t *derived,
    pe_mb_multi_policy_fn policy, void *policy_user);
/* Apply response restrictions to the flop-only weighted game. */
pe_mb_multi_context_t *pe_mb_multi_create_cards_weighted_restricted(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    const pe_mb_board_weights_t *board_weights, size_t pot_rows, pe_mb_multi_deal_t *derived,
    pe_mb_multi_policy_fn policy, void *policy_user, unsigned restrictions);

/* Three-street version for two boards. Complete joint deals are validated
   against all private, public and dead cards. Flops are fixed across deals;
   turn and river order is preserved. Optional derived output is written
   only on success. */
pe_mb_multi_context_t *pe_mb_multi_create_street_cards(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    pe_mb_multi_deal_t *derived, pe_mb_multi_street_policy_fn policy, void *policy_user);

/* Card-validated three-street game with optional response restrictions. */
pe_mb_multi_context_t *pe_mb_multi_create_street_cards_restricted(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    pe_mb_multi_deal_t *derived, pe_mb_multi_street_policy_fn policy,
    void *policy_user, unsigned restrictions);

/* Two-board three-street game with the same per-pot allocation contract. */
pe_mb_multi_context_t *pe_mb_multi_create_street_cards_weighted_restricted(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *cards, const uint32_t *weights, size_t count,
    const pe_mb_board_weights_t *board_weights, size_t pot_rows, pe_mb_multi_deal_t *derived,
    pe_mb_multi_street_policy_fn policy, void *policy_user, unsigned restrictions);

/* Card-validated two- through four-board street game. Optional board weights
   use the ranked-boards per-pot contract. Derived output is written on success. */
pe_mb_multi_context_t *pe_mb_multi_create_street_cards_boards_restricted(
    const pe_mb_multi_rules_t *rules, const pe_mb_cards_t *cards, const uint32_t *weights,
    size_t count, const pe_mb_board_weights_t *board_weights, size_t pot_rows,
    pe_mb_multi_deal_t *derived, pe_mb_multi_boards_policy_fn policy,
    void *policy_user, unsigned restrictions);

typedef struct {
    pe_mb_cards_t cards;
    uint32_t weight;
} pe_mb_scheduled_deal_t;

/* Generate a joint game with explicit per-pot board allocations. sampled=0
   enumerates up to budget ordered deals; sampled=1 draws budget samples using
   seed. streets=1 preserves turn/river order and requires two boards. Set
   street_policy only for streets and policy only for flop games. Restrictions
   apply to both game types.
   capacity bounds both optional output arrays. Outputs are unchanged on failure.
   ordered_count receives the enumerated or sampled outcome count if non-NULL. */
typedef struct {
    int sampled, streets;
    uint64_t budget, seed;
    size_t capacity;
    const pe_mb_board_weights_t *board_weights;
    size_t pot_rows;
    unsigned restrictions;
} pe_mb_joint_game_options_t;
pe_mb_multi_context_t *pe_mb_multi_create_joint_weighted(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *flops, const uint8_t *deck, size_t deck_count,
    const uint8_t *schedule, size_t schedule_count, const pe_mb_joint_game_options_t *options,
    pe_mb_scheduled_deal_t *deals_out, pe_mb_multi_deal_t *derived, size_t *count_out,
    uint64_t *ordered_count, pe_mb_multi_policy_fn policy,
    pe_mb_multi_street_policy_fn street_policy, void *policy_user);

/* Enumerate or sample a two- through four-board street game from one shared
   deck. options.streets must be 1. Board weights are optional; NULL requires
   zero pot_rows. All other budgets, outputs and restrictions follow the
   joint-weighted contract. The generalized policy sees turns at 0..3 and
   rivers at 4..7, with hidden or unused cards set to 255. */
pe_mb_multi_context_t *pe_mb_multi_create_joint_street_boards(
    const pe_mb_multi_rules_t *rules, const pe_mb_cards_t *flops,
    const uint8_t *deck, size_t deck_count, const uint8_t *schedule, size_t schedule_count,
    const pe_mb_joint_game_options_t *options, pe_mb_scheduled_deal_t *deals_out,
    pe_mb_multi_deal_t *derived, size_t *count_out, uint64_t *ordered_count,
    pe_mb_multi_boards_policy_fn policy, void *policy_user);

/* Build a bounded flop game from one fixed private deal and visible flops.
   Only the first three board cards are read. The deck includes all private,
   dead and flop cards. Each schedule entry draws one card for that board.
   Turn/river order is marginalized within each board because this game
   forces check-through after the flop. Each distinct board assignment is
   weighted by its number of ordered deals. No future cards enter infosets.
   max_ordered must be 1..PE_MB_MULTI_MAX_WEIGHT; the compressed result must
   fit PE_MB_MULTI_MAX_DEALS. On failure returns NULL and leaves outputs
   unchanged. Optional output arrays have capacity PE_MB_MULTI_MAX_DEALS. */
pe_mb_multi_context_t *pe_mb_multi_create_scheduled(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *flops, const uint8_t *deck, size_t deck_count,
    const uint8_t *schedule, size_t schedule_count, uint64_t max_ordered,
    pe_mb_scheduled_deal_t *deals_out, pe_mb_multi_deal_t *derived,
    size_t *count_out, uint64_t *ordered_count, pe_mb_multi_policy_fn policy, void *policy_user);

/* Seeded empirical joint-deal game for larger decks. Samples are drawn
   independently with replacement across deals, without replacement within
   a deal. The same eight distinct-deal and 4,096 total-weight limits apply.
   Returned weights are sample frequencies, not exact probabilities.
   deals_out and derived are optional arrays, each with capacity
   PE_MB_MULTI_MAX_DEALS. count_out is required and receives the distinct
   deal count on success. Outputs are unchanged on failure. */
pe_mb_multi_context_t *pe_mb_multi_create_sampled(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *flops, const uint8_t *deck, size_t deck_count,
    const uint8_t *schedule, size_t schedule_count, uint64_t samples, uint64_t seed,
    pe_mb_scheduled_deal_t *deals_out, pe_mb_multi_deal_t *derived,
    size_t *count_out, pe_mb_multi_policy_fn policy, void *policy_user);

/* Extended empirical game. capacity bounds distinct deals and the length
   of each non-NULL output array, up to PE_MB_MULTI_EXT_MAX_DEALS. Sampling
   fails without writing outputs if that capacity is exceeded. The existing
   total-weight limit still applies. */
pe_mb_multi_context_t *pe_mb_multi_create_sampled_extended(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *flops, const uint8_t *deck, size_t deck_count,
    const uint8_t *schedule, size_t schedule_count, uint64_t samples, uint64_t seed,
    size_t capacity, pe_mb_scheduled_deal_t *deals_out, pe_mb_multi_deal_t *derived,
    size_t *count_out, pe_mb_multi_policy_fn policy, void *policy_user);

/* Sample a two-board game with betting on all three streets. Unlike the
   flop-only sampler, turn and river order is preserved in each deal. The
   output arrays have capacity entries and are unchanged on failure. */
pe_mb_multi_context_t *pe_mb_multi_create_sampled_streets(const pe_mb_multi_rules_t *rules,
    const pe_mb_cards_t *flops, const uint8_t *deck, size_t deck_count,
    const uint8_t *schedule, size_t schedule_count, uint64_t samples, uint64_t seed,
    size_t capacity, pe_mb_scheduled_deal_t *deals_out, pe_mb_multi_deal_t *derived,
    size_t *count_out, pe_mb_multi_street_policy_fn policy, void *policy_user);
#ifdef __cplusplus
}
#endif
#endif
