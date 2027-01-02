/* Uniform physical-hand distribution chunks using the existing evaluators.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include <poker_eval/games/eval_omaha.h>
#include <poker_eval/games/shortdeck_profiles.h>

/* Variant IDs are private to the v1 Python adapter. */
static uint64_t rd_choose(int n, int k)
{
  uint64_t result = 1;
  if (k < 0 || n < k) return 0;
  if (k > n - k) k = n - k;
  for (int i = 1; i <= k; ++i) result = result * (uint64_t)(n - k + i) / (uint64_t)i;
  return result;
}

static PyObject *py_range_distribution_version(PyObject *self, PyObject *unused)
{
  (void)self; (void)unused;
  return PyLong_FromLong(1);
}

static PyObject *rd_counts(const uint64_t *counts, int size)
{
  PyObject *list = PyList_New(size);
  if (!list) return NULL;
  for (int i = 0; i < size; ++i) {
    PyObject *n = PyLong_FromUnsignedLongLong(counts[i]);
    if (!n) { Py_DECREF(list); return NULL; }
    PyList_SET_ITEM(list, i, n);
  }
  return list;
}

/* Return a bounded lexicographic chunk. The board and excluded cards are
 * numeric StdDeck card lists. Excluded cards must be disjoint from the board.
 * Pair values are prepared once per chunk, using the same five-card rules as
 * Omaha evaluation. High and low are maximized independently.
 */
static PyObject *py_range_distribution_chunk(PyObject *self, PyObject *args)
{
  int variant, limit, width, n = 0, nb = 0, available[52], board_cards[5], pos[6];
  int short_profile = 0, hilo = 0, invalid = 0;
  uint64_t offset, total, processed, high_counts[9] = {0}, low_counts[5] = {0};
  PyObject *pyboard, *pydead, *pyoffset, *result, *hi, *lo;
  StdDeck_CardMask board, dead;
  HandVal pair_high[52][52];
  LowHandVal pair_low[52][52];
  (void)self;
  if (!PyArg_ParseTuple(args, "iOOOi:range_distribution_chunk",
                        &variant, &pyboard, &pydead, &pyoffset, &limit)) return NULL;
  if (wave2_uint64(pyoffset, &offset) < 0 ||
      wave2_card_mask(pyboard, &board) < 0 || wave2_card_mask(pydead, &dead) < 0) return NULL;
  switch (variant) {
    case 0: width = 2; break;
    case 1: width = 2; short_profile = PE_SD_TRIPS_FIRST_V1; break;
    case 2: width = 2; short_profile = PE_SD_STRAIGHT_FIRST_V1; break;
    case 3: width = 4; break;
    case 4: width = 4; hilo = 1; break;
    case 5: width = 5; break;
    case 6: width = 5; hilo = 1; break;
    case 7: width = 6; break;
    default: PyErr_SetString(PyExc_ValueError, "unsupported distribution variant"); return NULL;
  }
  if (limit < 1 || limit > 262144 || StdDeck_numCards(board) < 3 ||
      StdDeck_numCards(board) > 5 || StdDeck_CardMask_ANY_SET(board, dead) ||
      (short_profile && (pe_shortdeck_validate_cards(board) || pe_shortdeck_validate_cards(dead)))) {
    PyErr_SetString(PyExc_ValueError, "invalid board, exclusions or chunk limit");
    return NULL;
  }
  for (int i = 0; i < 52; ++i) {
    if (StdDeck_CardMask_CARD_IS_SET(board, i)) board_cards[nb++] = i;
    else if (!StdDeck_CardMask_CARD_IS_SET(dead, i) && (!short_profile || i % 13 >= 4))
      available[n++] = i;
  }
  total = rd_choose(n, width);
  if (offset > total) { PyErr_SetString(PyExc_ValueError, "offset exceeds range"); return NULL; }
  processed = total - offset < (uint64_t)limit ? total - offset : (uint64_t)limit;
  if (processed) {
    uint64_t remainder = offset;
    int start = 0;
    for (int i = 0; i < width; ++i) {
      for (int x = start; x < n; ++x) {
        uint64_t suffix = rd_choose(n - x - 1, width - i - 1);
        if (remainder < suffix) { pos[i] = x; start = x + 1; break; }
        remainder -= suffix;
      }
    }
    Py_BEGIN_ALLOW_THREADS
    if (width > 2) {
      for (int a = 0; a < n; ++a) for (int b = a + 1; b < n; ++b) {
        HandVal best = HandVal_NOTHING;
        LowHandVal low = LowHandVal_NOTHING;
        StdDeck_CardMask two;
        StdDeck_CardMask_RESET(two);
        StdDeck_CardMask_SET(two, available[a]);
        StdDeck_CardMask_SET(two, available[b]);
        for (int i = 0; i < nb - 2; ++i)
          for (int j = i + 1; j < nb - 1; ++j)
            for (int k = j + 1; k < nb; ++k) {
              StdDeck_CardMask five = two;
              HandVal high;
              StdDeck_CardMask_SET(five, board_cards[i]);
              StdDeck_CardMask_SET(five, board_cards[j]);
              StdDeck_CardMask_SET(five, board_cards[k]);
              high = StdDeck_StdRules_EVAL_N(five, 5);
              if (high > best) best = high;
              if (hilo) {
                LowHandVal candidate = StdDeck_Lowball8_EVAL(five, 5);
                if (candidate < low) low = candidate;
              }
            }
        pair_high[a][b] = best;
        pair_low[a][b] = low;
      }
    }
    for (uint64_t ordinal = 0; ordinal < processed; ++ordinal) {
      int category;
      LowHandVal low = LowHandVal_NOTHING;
      if (width == 2) {
        StdDeck_CardMask hand = board;
        HandVal high;
        StdDeck_CardMask_SET(hand, available[pos[0]]);
        StdDeck_CardMask_SET(hand, available[pos[1]]);
        if (short_profile) {
          if (pe_shortdeck_evaluate(hand, nb + 2, (shortdeck_profile_t)short_profile, &high)) {
            invalid = 1; break;
          }
          category = (int)HandVal_HANDTYPE(high);
          /* Translate profile-specific ordering to the common category IDs. */
          if (category == 3) category = short_profile == PE_SD_TRIPS_FIRST_V1 ? 4 : 3;
          else if (category == 4) category = short_profile == PE_SD_TRIPS_FIRST_V1 ? 3 : 4;
          else if (category == 5) category = 6;
          else if (category == 6) category = 5;
        } else {
          high = StdDeck_StdRules_EVAL_N(hand, nb + 2);
          category = (int)HandVal_HANDTYPE(high);
        }
      } else {
        HandVal high = HandVal_NOTHING;
        for (int i = 0; i < width - 1; ++i)
          for (int j = i + 1; j < width; ++j) {
            HandVal v = pair_high[pos[i]][pos[j]];
            if (v > high) high = v;
            if (hilo && pair_low[pos[i]][pos[j]] < low) low = pair_low[pos[i]][pos[j]];
          }
        category = (int)HandVal_HANDTYPE(high);
      }
      if (category < 0 || category >= 9) { invalid = 1; break; }
      ++high_counts[category];
      if (hilo) {
        int top = low == LowHandVal_NOTHING ? -1 : (int)LowHandVal_TOP_CARD(low);
        ++low_counts[top >= 4 && top <= 7 ? top - 4 : 4];
      }
      if (ordinal + 1 < processed) {
        int i = width - 1;
        while (i >= 0 && pos[i] == n - width + i) --i;
        if (i < 0) { invalid = 1; break; }
        ++pos[i];
        for (int j = i + 1; j < width; ++j) pos[j] = pos[j - 1] + 1;
      }
    }
    Py_END_ALLOW_THREADS
  }
  if (invalid) { PyErr_SetString(PyExc_RuntimeError, "distribution evaluation failed"); return NULL; }
  hi = rd_counts(high_counts, 9);
  if (!hi) return NULL;
  if (hilo) lo = rd_counts(low_counts, 5);
  else { lo = Py_None; Py_INCREF(lo); }
  if (!lo) { Py_DECREF(hi); return NULL; }
  result = Py_BuildValue("{s:N,s:N,s:K,s:K,s:K}", "high_counts", hi, "low_counts", lo,
                         "total", (unsigned long long)total,
                         "processed", (unsigned long long)processed,
                         "next_offset", (unsigned long long)(offset + processed));
  return result;
}
