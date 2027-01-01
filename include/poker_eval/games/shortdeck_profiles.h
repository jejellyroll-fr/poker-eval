#ifndef POKER_EVAL_SHORTDECK_PROFILES_H
#define POKER_EVAL_SHORTDECK_PROFILES_H

#include <poker_eval/core/poker_defs.h>
#include <poker_eval/core/handval.h>
#include <poker_eval/core/pokereval_export.h>
#include <poker_eval/deck/deck_short.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Stable profile identifiers. Scores are comparable only within one profile.
 * Both profiles use A-6-7-8-9 as the lowest straight and rank flush above
 * full house. The category fields for straight and trips are exchanged in
 * the straight-first profile. The historical game_sdholdem is trips-first. */
typedef enum {
  PE_SD_TRIPS_FIRST_V1 = 1,
  PE_SD_STRAIGHT_FIRST_V1 = 2
} shortdeck_profile_t;

/* Return 0 on success and -1 for invalid arguments. Cards must contain
 * exactly n_cards distinct cards from ranks 6 through ace, with 5 <= n <= 7.
 * No output is written on failure. */
extern POKEREVAL_EXPORT int pe_shortdeck_evaluate(
    ShortDeck_CardMask cards, int n_cards, shortdeck_profile_t profile,
    HandVal *out);

/* Also return one best five-card subset. Equal subsets are selected in
 * standard-deck card-index order for reproducible results. */
extern POKEREVAL_EXPORT int pe_shortdeck_evaluate_best(
    ShortDeck_CardMask cards, int n_cards, shortdeck_profile_t profile,
    HandVal *out, ShortDeck_CardMask *selected);

/* Validate the mask itself (including unused bits); empty masks are valid. */
extern POKEREVAL_EXPORT int pe_shortdeck_validate_cards(ShortDeck_CardMask cards);

#ifdef __cplusplus
}
#endif
#endif
