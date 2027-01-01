#include <poker_eval/games/shortdeck_profiles.h>
#include <poker_eval/games/eval_short.h>

int pe_shortdeck_validate_cards(ShortDeck_CardMask cards)
{
  ShortDeck_CardMask valid, invalid, complement;
  StdDeck_CardMask_RESET(valid);
  for (int suit = StdDeck_Suit_FIRST; suit <= StdDeck_Suit_LAST; ++suit)
    for (int rank = ShortDeck_Rank_FIRST; rank <= ShortDeck_Rank_LAST; ++rank)
      StdDeck_CardMask_SET(valid, StdDeck_MAKE_CARD(rank, suit));
  StdDeck_CardMask_NOT(complement, valid);
  StdDeck_CardMask_AND(invalid, cards, complement);
  return StdDeck_CardMask_IS_EMPTY(invalid) ? 0 : -1;
}

int pe_shortdeck_evaluate(ShortDeck_CardMask cards, int n_cards,
                         shortdeck_profile_t profile, HandVal *out)
{
  if (!out || n_cards < 5 || n_cards > 7 ||
      (profile != PE_SD_TRIPS_FIRST_V1 && profile != PE_SD_STRAIGHT_FIRST_V1) ||
      pe_shortdeck_validate_cards(cards) || StdDeck_numCards(cards) != n_cards)
    return -1;
  *out = profile == PE_SD_TRIPS_FIRST_V1
      ? ShortDeck_ShortRules_EVAL_N(cards, n_cards)
      : ShortDeck_StraightFirst_EVAL_N(cards, n_cards);
  return 0;
}

int pe_shortdeck_evaluate_best(ShortDeck_CardMask cards, int n_cards,
                              shortdeck_profile_t profile, HandVal *out,
                              ShortDeck_CardMask *selected)
{
  HandVal value, best = 0;
  int indices[7], count = 0;
  ShortDeck_CardMask best_cards;
  if (!selected || !out || pe_shortdeck_evaluate(cards, n_cards, profile, &value))
    return -1;
  for (int i = 0; i < StdDeck_N_CARDS; ++i)
    if (StdDeck_CardMask_CARD_IS_SET(cards, i))
      indices[count++] = i;
  StdDeck_CardMask_RESET(best_cards);
  for (int a = 0; a < count - 4; ++a)
    for (int b = a + 1; b < count - 3; ++b)
      for (int c = b + 1; c < count - 2; ++c)
        for (int d = c + 1; d < count - 1; ++d)
          for (int e = d + 1; e < count; ++e)
          {
            ShortDeck_CardMask five;
            HandVal candidate;
            StdDeck_CardMask_RESET(five);
            StdDeck_CardMask_SET(five, indices[a]);
            StdDeck_CardMask_SET(five, indices[b]);
            StdDeck_CardMask_SET(five, indices[c]);
            StdDeck_CardMask_SET(five, indices[d]);
            StdDeck_CardMask_SET(five, indices[e]);
            candidate = profile == PE_SD_TRIPS_FIRST_V1
                ? ShortDeck_ShortRules_EVAL_N(five, 5)
                : ShortDeck_StraightFirst_EVAL_N(five, 5);
            if (candidate > best || StdDeck_CardMask_IS_EMPTY(best_cards))
            {
              best = candidate;
              best_cards = five;
            }
          }
  *out = value;
  *selected = best_cards;
  return 0;
}
