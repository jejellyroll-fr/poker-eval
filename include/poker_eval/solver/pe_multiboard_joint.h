/* Ordered simultaneous board draws from one shared standard deck. */
#ifndef POKER_EVAL_SOLVER_PE_MULTIBOARD_JOINT_H
#define POKER_EVAL_SOLVER_PE_MULTIBOARD_JOINT_H
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif
#define PE_MB_JOINT_CARDS 52
#define PE_MB_JOINT_BOARDS 4
#define PE_MB_JOINT_BOARD_SIZE 5
#define PE_MB_JOINT_MAX_DEALS UINT64_C(1000000)

/* Card IDs use StdDeck_MAKE_CARD. Private cards include all dealt seats,
   including folded seats. The deck may be a reduced deck in caller order. */
typedef struct {
    uint8_t deck_count, private_count, dead_count, board_count;
    uint8_t deck[PE_MB_JOINT_CARDS], private_cards[PE_MB_JOINT_CARDS], dead[PE_MB_JOINT_CARDS];
    uint8_t prefix_count[PE_MB_JOINT_BOARDS], draw_count[PE_MB_JOINT_BOARDS];
    uint8_t prefix[PE_MB_JOINT_BOARDS][PE_MB_JOINT_BOARD_SIZE];
} pe_mb_joint_config_t;
typedef struct {
    uint8_t board_count, count[PE_MB_JOINT_BOARDS];
    uint8_t cards[PE_MB_JOINT_BOARDS][PE_MB_JOINT_BOARD_SIZE];
} pe_mb_joint_boards_t;
typedef int (*pe_mb_joint_visit_fn)(const pe_mb_joint_boards_t *boards, void *user);

enum { PE_MB_JOINT_OK = 0, PE_MB_JOINT_INVALID = -1,
       PE_MB_JOINT_BUDGET = -2, PE_MB_JOINT_CANCELLED = -3 };
/* Draw slots are grouped by board and ordered within each board. A NULL
   visitor counts only. Invalid inputs and budget refusal never call the
   visitor. The board pointer is valid only during the callback. out_count
   is written only on success. A nonzero visitor return cancels traversal. */
int pe_mb_joint_enumerate(const pe_mb_joint_config_t *config, uint64_t max_deals,
                          pe_mb_joint_visit_fn visit, void *user, uint64_t *out_count);
/* Schedule contains one board index per draw, in dealing order. Each board
   must occur exactly draw_count[board] times. Cards append to that board in
   order. The schedule changes traversal order, not the set of joint deals.
   A NULL schedule is valid only when schedule_count is zero. Invalid schedules
   are rejected before invoking the visitor or writing out_count. */
int pe_mb_joint_enumerate_scheduled(const pe_mb_joint_config_t *config,
    const uint8_t *schedule, size_t schedule_count, uint64_t max_deals,
    pe_mb_joint_visit_fn visit, void *user, uint64_t *out_count);
/* Uniform independent joint draws with replacement across samples and
   without replacement within each deal. Uses seeded SplitMix64 and unbiased
   bounded integers. The schedule has the same meaning as in enumeration.
   sample_count must be 1..PE_MB_JOINT_MAX_DEALS. Invalid inputs never visit;
   cancellation leaves out_count unchanged. A NULL visitor validates only. */
int pe_mb_joint_sample_scheduled(const pe_mb_joint_config_t *config,
    const uint8_t *schedule, size_t schedule_count, uint64_t sample_count, uint64_t seed,
    pe_mb_joint_visit_fn visit, void *user, uint64_t *out_count);
#ifdef __cplusplus
}
#endif
#endif
