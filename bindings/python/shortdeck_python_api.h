/* Explicit Short Deck Python adapter. SPDX-License-Identifier: GPL-3.0-or-later */
#include <poker_eval/games/shortdeck_profiles.h>
#include "wave2_cards.h"

static PyObject *py_shortdeck_rank(PyObject *self, PyObject *args)
{
  int profile;
  StdDeck_CardMask cards, selected;
  HandVal value;
  PyObject *input, *chosen;
  (void)self;
  if (!PyArg_ParseTuple(args, "iO", &profile, &input)) return NULL;
  if (wave2_card_mask(input, &cards) < 0) return NULL;
  if (pe_shortdeck_evaluate_best(cards, StdDeck_numCards(cards),
                                 (shortdeck_profile_t)profile, &value, &selected)) {
    PyErr_SetString(PyExc_ValueError, "invalid Short Deck profile or cards");
    return NULL;
  }
  chosen = wave2_mask_cards(selected);
  if (!chosen) return NULL;
  return Py_BuildValue("(I N)", value, chosen);
}

/* Fully known two-card pockets; board may contain zero through five cards.
 * Count exact pot shares in units divisible by every possible tie size. */
static PyObject *py_shortdeck_equity(PyObject *self, PyObject *args)
{
  int profile, samples, i, j, status, count;
  uint64_t seed, sample_count;
  PyObject *players, *board_input, *dead_input, *samples_input, *seed_input, *shares;
  StdDeck_CardMask pockets[ENUM_MAXPLAYERS], board, dead, used, next;
  enum_result_t result;
  uint64_t denominator;
  (void)self;
  if (!PyArg_ParseTuple(args, "iOOOOO", &profile, &players, &board_input,
                        &dead_input, &samples_input, &seed_input)) return NULL;
  if (wave2_uint64(samples_input, &sample_count) < 0 ||
      wave2_uint64(seed_input, &seed) < 0) return NULL;
  if (sample_count > 10000000u) {
    PyErr_SetString(PyExc_ValueError, "invalid sample count");
    return NULL;
  }
  samples = (int)sample_count;
  if (profile != PE_SD_TRIPS_FIRST_V1 && profile != PE_SD_STRAIGHT_FIRST_V1) {
    PyErr_SetString(PyExc_ValueError, "unknown Short Deck profile");
    return NULL;
  }
  if (!PyList_Check(players)) {
    PyErr_SetString(PyExc_TypeError, "players must be a list");
    return NULL;
  }
  count = (int)PyList_GET_SIZE(players);
  if (count < 2 || count > ENUM_MAXPLAYERS || samples < 0 || samples > 10000000) {
    PyErr_SetString(PyExc_ValueError, "invalid player or sample count");
    return NULL;
  }
  if (wave2_card_mask(board_input, &board) < 0 ||
      wave2_card_mask(dead_input, &dead) < 0) return NULL;
  if (StdDeck_numCards(board) > 5 || pe_shortdeck_validate_cards(board) ||
      pe_shortdeck_validate_cards(dead) || StdDeck_CardMask_ANY_SET(board, dead)) {
    PyErr_SetString(PyExc_ValueError, "invalid Short Deck board or dead cards");
    return NULL;
  }
  StdDeck_CardMask_OR(used, board, dead);
  for (i = 0; i < count; ++i) {
    if (wave2_card_mask(PyList_GET_ITEM(players, i), &pockets[i]) < 0) return NULL;
    if (StdDeck_numCards(pockets[i]) != 2 || pe_shortdeck_validate_cards(pockets[i]) ||
        StdDeck_CardMask_ANY_SET(used, pockets[i])) {
      PyErr_SetString(PyExc_ValueError, "invalid or overlapping Short Deck pocket");
      return NULL;
    }
    StdDeck_CardMask_OR(next, used, pockets[i]);
    used = next;
  }
  if (36 - StdDeck_numCards(used) < 5 - StdDeck_numCards(board)) {
    PyErr_SetString(PyExc_ValueError, "not enough cards for board");
    return NULL;
  }
  memset(&result, 0, sizeof(result));
  if (samples) {
    pe_rng_seed_current((uint64_t)seed);
    status = enumSample(profile == PE_SD_TRIPS_FIRST_V1 ? game_sdholdem :
                        game_sdholdem_straight_first, pockets, board, dead,
                        count, StdDeck_numCards(board), samples, 0, &result);
  } else {
    status = enumExhaustive(profile == PE_SD_TRIPS_FIRST_V1 ? game_sdholdem :
                           game_sdholdem_straight_first, pockets, board, dead,
                           count, StdDeck_numCards(board), 0, &result);
  }
  if (status || !result.nsamples) {
    PyErr_Format(PyExc_RuntimeError, "Short Deck equity failed (%d)", status);
    return NULL;
  }
  denominator = (uint64_t)result.nsamples * 2520u;
  shares = PyList_New(0);
  if (!shares) return NULL;
  for (i = 0; i < count; ++i) {
    uint64_t units = 0;
    PyObject *share;
    for (j = 1; j <= count; ++j)
      units += (uint64_t)result.nsharehi[i][j] * (2520u / (unsigned)j);
    share = Py_BuildValue("(KK)", (unsigned long long)units,
                          (unsigned long long)denominator);
    if (!share || PyList_Append(shares, share) < 0) {
      Py_XDECREF(share);
      Py_DECREF(shares);
      return NULL;
    }
    Py_DECREF(share);
  }
  return Py_BuildValue("{s:i,s:I,s:N}", "exact", !samples,
                       "deals", result.nsamples, "shares", shares);
}
