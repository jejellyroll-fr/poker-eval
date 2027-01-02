/* Bounded future-game evaluation with an explicit matched-blind policy. */
#ifndef POKER_EVAL_ECONOMICS_FGS_FUTURE_H
#define POKER_EVAL_ECONOMICS_FGS_FUTURE_H
#include <poker_eval/economics/bounty.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PE_FUTURE_MAX_PLAYERS 6
#define PE_FUTURE_MAX_HANDS 8
#define PE_FUTURE_MAX_JOINT_DISTRIBUTIONS 16384

typedef struct {
    int players, payouts, hands, button;
    double stacks[PE_FUTURE_MAX_PLAYERS];
    double prize[PE_FUTURE_MAX_PLAYERS];
    double bounty[PE_FUTURE_MAX_PLAYERS];
    /* mode 0 means no bounty. Otherwise use pe_bounty_mode_t. */
    int bounty_mode;
    double cash_fraction;
    double small_blind[PE_FUTURE_MAX_HANDS];
    double big_blind[PE_FUTURE_MAX_HANDS];
    double ante[PE_FUTURE_MAX_HANDS];
    /* Positive winner weights by clockwise position from the button.
       All active players match one big blind plus ante, capped at the
       smallest active stack. No discretionary betting is modelled. */
    double winner_weight[PE_FUTURE_MAX_PLAYERS];
} pe_future_config_t;

typedef struct {
    double prize_ev[PE_FUTURE_MAX_PLAYERS];
    double bounty_ev[PE_FUTURE_MAX_PLAYERS];
    double total_ev[PE_FUTURE_MAX_PLAYERS];
    double standard_error[PE_FUTURE_MAX_PLAYERS]; /* total EV, MC only */
    uint64_t nodes, samples, seed;
} pe_future_result_t;

/* A read-only snapshot of the state before a future hand. Amounts use the
   config's chip/currency units. Inactive seats have zero stacks. */
typedef struct {
    int hand, players, button;
    uint32_t active_mask;
    double stacks[PE_FUTURE_MAX_PLAYERS], bounty[PE_FUTURE_MAX_PLAYERS];
    double small_blind, big_blind, ante;
} pe_future_policy_view_t;

/* Supply nonnegative winner weights in absolute seat order. Inactive seats
   must have weight zero and at least one active weight must be positive.
   Weights are normalized after scaling by the largest weight. A positive
   weight whose probability underflows to zero is rejected.
   Return zero on success. The callback must be deterministic and depend only
   on the view and immutable user data for reproducible exact and MC runs. */
typedef int (*pe_future_policy_fn)(const pe_future_policy_view_t *view,
                                   double *weights, void *user);

/* Terminal value is static ICM plus cash bounties earned within the horizon.
   Remaining bounty balances have no terminal value. max_nodes bounds all
   visited evaluation states in either mode. Mystery validation has its own
   limit of max_nodes. Exact mode uses samples=0; MC requires >=2.
   Returns -1 on invalid input or exhausted budget, leaving result unchanged. */
int pe_future_evaluate(const pe_future_config_t *config, uint64_t samples,
                       uint64_t seed, uint64_t max_nodes, pe_future_result_t *result);

/* State-dependent winner policy. config->winner_weight is ignored. Supports
   no bounty, fixed bounty and progressive bounty. Failures leave result intact. */
int pe_future_evaluate_policy(const pe_future_config_t *config,
    pe_future_policy_fn policy, void *user, uint64_t samples, uint64_t seed,
    uint64_t max_nodes, pe_future_result_t *result);

/* Joint weights for participation masks and winners in absolute seat order.
   weights[mask][winner] is relative mass for that outcome. Only nonempty
   subsets of active_mask and winners in the subset may have positive mass.
   Folded players pay their ante and positional blind. Participants match
   big blind plus ante, capped at the smallest active stack. A player forced
   all-in cannot fold. The callback must be deterministic and initialize
   only the entries it uses, as the table is zeroed before each call. */
typedef int (*pe_future_decision_fn)(const pe_future_policy_view_t *view,
    double weights[1u << PE_FUTURE_MAX_PLAYERS][PE_FUTURE_MAX_PLAYERS], void *user);

/* Explicit fold/participate model for prize and fixed/progressive bounty EV.
   The config's winner_weight is ignored. No raises, ties or side pots are
   modeled. Exact and sampled modes share the same settlement and limits as
   pe_future_evaluate. Failure leaves result unchanged. */
int pe_future_evaluate_decisions(const pe_future_config_t *config,
    pe_future_decision_fn policy, void *user, uint64_t samples, uint64_t seed,
    uint64_t max_nodes, pe_future_result_t *result);

/* Probability of earning one of qualification_seats identical satellite seats.
   Prize fields in config are ignored. Bounties must be disabled and balances
   zero. Stop when at most that many players remain; simultaneous eliminations
   split the remaining places equally. prize_ev and total_ev are probabilities.
   The policy variant ignores winner_weight and requires a callback. */
int pe_future_evaluate_qualification(const pe_future_config_t *config,
    int qualification_seats, uint64_t samples, uint64_t seed,
    uint64_t max_nodes, pe_future_result_t *result);
int pe_future_evaluate_qualification_policy(const pe_future_config_t *config,
    int qualification_seats, pe_future_policy_fn policy, void *user,
    uint64_t samples, uint64_t seed, uint64_t max_nodes, pe_future_result_t *result);

/* Stable key for one future hand, active-seat mask, winner and eliminated
   victim. Returns UINT64_MAX for invalid arguments. */
uint64_t pe_future_mystery_event(int hand, uint32_t active, int winner, int victim);
/* Evaluate cash-only mystery rewards using event-specific distributions.
   config must have bounty_mode=0 and zero bounty balances. Each distribution
   uses the event key above, recipient=winner and eligible_mask=1<<winner.
   Missing or invalid events fail. Rewards are integrated by their means.
   MC standard errors cover sampled policy paths, excluding reward variance.
   Sampling first validates every reachable event, bounded separately by
   max_nodes. An incomplete table or exhausted validation budget fails. */
int pe_future_evaluate_mystery(const pe_future_config_t *config,
    const pe_bounty_conditional_distribution_t *distributions, size_t count,
    uint64_t samples, uint64_t seed, uint64_t max_nodes, pe_future_result_t *result);

/* Moments under conditionally independent cash mystery draws. The existing
 * result retains its policy-path-only standard_error. The additional
 * standard error includes reward variance through the law of total variance.
 * Exact mode reports population variances and zero standard errors. */
typedef struct {
    pe_future_result_t result;
    double path_variance[PE_FUTURE_MAX_PLAYERS];
    double reward_variance[PE_FUTURE_MAX_PLAYERS];
    double total_variance[PE_FUTURE_MAX_PLAYERS];
    double total_standard_error[PE_FUTURE_MAX_PLAYERS];
} pe_future_mystery_moments_t;

int pe_future_evaluate_mystery_moments(const pe_future_config_t *config,
    const pe_bounty_conditional_distribution_t *distributions, size_t count,
    uint64_t samples, uint64_t seed, uint64_t max_nodes,
    pe_future_mystery_moments_t *result);

/* State-dependent policy with the same conditional mystery rewards and
   moment semantics. winner_weight is ignored. Callback failures leave the
   result unchanged. */
int pe_future_evaluate_mystery_moments_policy(const pe_future_config_t *config,
    pe_future_policy_fn policy, void *user,
    const pe_bounty_conditional_distribution_t *distributions, size_t count,
    uint64_t samples, uint64_t seed, uint64_t max_nodes,
    pe_future_mystery_moments_t *result);

/* A joint cash reward distribution for one hand. Each outcome is the total
 * paid to the winner for all victims in victims_mask. This permits correlated
 * simultaneous knockout rewards. Different hands remain conditionally
 * independent given the policy path. */
typedef struct {
    int hand, winner;
    uint32_t active_mask, victims_mask;
    const pe_bounty_outcome_t *outcomes;
    size_t count;
} pe_future_joint_mystery_distribution_t;

/* Cash-only, with bounty_mode=0 and zero bounty balances. Supply exactly one
 * distribution for every reachable elimination event. Outputs are unchanged
 * on failure. The policy variant uses the same callback contract as above.
 * Sampling first validates all reachable paths, bounded separately by
 * max_nodes; it fails if that validation cannot finish within the bound. */
int pe_future_evaluate_joint_mystery_moments(const pe_future_config_t *config,
    const pe_future_joint_mystery_distribution_t *distributions, size_t count,
    uint64_t samples, uint64_t seed, uint64_t max_nodes, pe_future_mystery_moments_t *result);
int pe_future_evaluate_joint_mystery_moments_policy(const pe_future_config_t *config,
    pe_future_policy_fn policy, void *user,
    const pe_future_joint_mystery_distribution_t *distributions, size_t count,
    uint64_t samples, uint64_t seed, uint64_t max_nodes, pe_future_mystery_moments_t *result);

/* A shared finite pool of equally likely cash tickets, sampled without
   replacement, one ticket per eliminated player. All tickets go to the
   winner of that hand. Rewards do not affect future policy or stacks.
   Marginal moments account for depletion and correlations among a seat's
   draws. Pool size is 1..4096; insufficient reachable draws fail. Cash-only
   with zero bounty balances. Inputs and failure semantics match the other
   mystery moment APIs. */
int pe_future_evaluate_mystery_pool_moments(const pe_future_config_t *config,
    const double *tickets, size_t count, uint64_t samples, uint64_t seed,
    uint64_t max_nodes, pe_future_mystery_moments_t *result);
int pe_future_evaluate_mystery_pool_moments_policy(const pe_future_config_t *config,
    pe_future_policy_fn policy, void *user, const double *tickets, size_t count,
    uint64_t samples, uint64_t seed, uint64_t max_nodes, pe_future_mystery_moments_t *result);

/* Cross-seat covariance of total utility. The diagonal agrees with the
   marginal moments API. In sampled mode path covariance uses the unbiased
   sample estimator and reward covariance averages conditional pool covariance.
   Only the first config->players rows and columns are populated. */
typedef struct {
    pe_future_mystery_moments_t moments;
    double path_covariance[PE_FUTURE_MAX_PLAYERS][PE_FUTURE_MAX_PLAYERS];
    double reward_covariance[PE_FUTURE_MAX_PLAYERS][PE_FUTURE_MAX_PLAYERS];
    double total_covariance[PE_FUTURE_MAX_PLAYERS][PE_FUTURE_MAX_PLAYERS];
} pe_future_pool_covariance_t;

int pe_future_evaluate_mystery_pool_covariance(const pe_future_config_t *config,
    const double *tickets, size_t count, uint64_t samples, uint64_t seed,
    uint64_t max_nodes, pe_future_pool_covariance_t *result);
int pe_future_evaluate_mystery_pool_covariance_policy(const pe_future_config_t *config,
    pe_future_policy_fn policy, void *user, const double *tickets, size_t count,
    uint64_t samples, uint64_t seed, uint64_t max_nodes, pe_future_pool_covariance_t *result);

#ifdef __cplusplus
}
#endif
#endif
