/* Explicit split draw Python adapter. SPDX-License-Identifier: GPL-3.0-or-later */
#include <poker_eval/games/split_draw.h>
#include "wave2_cards.h"

static PyObject *py_split_rank(PyObject *self, PyObject *args)
{
  int rule;
  StdDeck_CardMask cards;
  pe_split_draw_rank_t rank;
  pe_split_draw_status_t status;
  PyObject *input, *badugi, *low;
  (void)self;
  if (!PyArg_ParseTuple(args, "iO", &rule, &input)) return NULL;
  if (wave2_card_mask(input, &cards) < 0) return NULL;
  status = pe_split_draw_rank((pe_split_draw_rule_t)rule, cards, &rank);
  if (status != PE_SPLIT_OK) {
    PyErr_Format(PyExc_ValueError, "invalid split rule or cards (%d)", status);
    return NULL;
  }
  badugi = wave2_mask_cards(rank.badugi_cards);
  if (!badugi) return NULL;
  low = wave2_mask_cards(rank.low_cards);
  if (!low) { Py_DECREF(badugi); return NULL; }
  return Py_BuildValue("(I N I N)", rank.badugi_value, badugi, rank.low_value, low);
}

static PyObject *py_split_equity(PyObject *self, PyObject *args)
{
  int rule, i, count;
  uint64_t samples, seed;
  StdDeck_CardMask pockets[PE_SPLIT_MAX_PLAYERS], dead;
  pe_split_draw_equity_t result;
  pe_split_draw_status_t status;
  PyObject *players, *dead_input, *samples_input, *seed_input, *shares, *badugi, *low;
  (void)self;
  if (!PyArg_ParseTuple(args, "iOOOO", &rule, &players, &dead_input,
                        &samples_input, &seed_input)) return NULL;
  if (wave2_uint64(samples_input, &samples) < 0 ||
      wave2_uint64(seed_input, &seed) < 0) return NULL;
  if (samples > PE_SPLIT_MAX_SAMPLES) {
    PyErr_SetString(PyExc_ValueError, "invalid sample count");
    return NULL;
  }
  if (!PyList_Check(players)) {
    PyErr_SetString(PyExc_TypeError, "players must be a list");
    return NULL;
  }
  count = (int)PyList_GET_SIZE(players);
  if (count < 2 || count > PE_SPLIT_MAX_PLAYERS) {
    PyErr_SetString(PyExc_ValueError, "invalid number of players");
    return NULL;
  }
  if (wave2_card_mask(dead_input, &dead) < 0) return NULL;
  for (i = 0; i < count; ++i)
    if (wave2_card_mask(PyList_GET_ITEM(players, i), &pockets[i]) < 0) return NULL;
  status = pe_split_draw_equity((pe_split_draw_rule_t)rule, pockets, count,
                               dead, (uint32_t)samples, seed, &result);
  if (status != PE_SPLIT_OK) {
    if (status == PE_SPLIT_LIMIT)
      PyErr_SetString(PyExc_NotImplementedError, "split equity exceeds supported limit");
    else
      PyErr_Format(PyExc_ValueError, "invalid split equity input (%d)", status);
    return NULL;
  }
  shares = PyList_New(count);
  badugi = PyList_New(count);
  low = PyList_New(count);
  if (!shares || !badugi || !low) {
    Py_XDECREF(shares); Py_XDECREF(badugi); Py_XDECREF(low);
    return NULL;
  }
  for (i = 0; i < count; ++i) {
    PyObject *a = PyLong_FromUnsignedLongLong(result.share_units[i]);
    PyObject *b = PyLong_FromUnsignedLongLong(result.badugi_units[i]);
    PyObject *c = PyLong_FromUnsignedLongLong(result.low_units[i]);
    if (!a || !b || !c) {
      Py_XDECREF(a); Py_XDECREF(b); Py_XDECREF(c);
      Py_DECREF(shares); Py_DECREF(badugi); Py_DECREF(low);
      return NULL;
    }
    PyList_SET_ITEM(shares, i, a);
    PyList_SET_ITEM(badugi, i, b);
    PyList_SET_ITEM(low, i, c);
  }
  return Py_BuildValue("{s:i,s:K,s:K,s:N,s:N,s:N}",
                       "exact", samples == 0,
                       "deals", (unsigned long long)result.deals,
                       "denominator", (unsigned long long)result.denominator,
                       "share_units", shares, "badugi_units", badugi, "low_units", low);
}
