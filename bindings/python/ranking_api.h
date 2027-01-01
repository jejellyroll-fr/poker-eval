/* Internal Python binding adapter for explicit low ranking.
 * Copyright (C) 2026 Poker-eval contributors
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include <poker_eval/games/badugi_eval.h>

/* Input is a list of validated numeric card IDs. Return the native value
 * and the cards used. Lower values are better for every rule here. */
static PyObject *py_rank_low_native(PyObject *self, PyObject *args)
{
  const char *rule;
  PyObject *input, *selected = NULL;
  StdDeck_CardMask cards, best;
  int ids[7], n, i, a, b, c, d, e, is_badugi, is_a5;
  uint32_t value = UINT32_MAX;
  (void)self;
  if (!PyArg_ParseTuple(args, "sO", &rule, &input)) return NULL;
  is_badugi = strcmp(rule, "badugi") == 0;
  is_a5 = strcmp(rule, "a5") == 0;
  if (!is_badugi && !is_a5 && strcmp(rule, "low_27") != 0) {
    PyErr_SetString(PyExc_ValueError, "unknown native low rule");
    return NULL;
  }
  if (!PyList_Check(input)) {
    PyErr_SetString(PyExc_TypeError, "expected a list of card IDs");
    return NULL;
  }
  n = (int)PyList_GET_SIZE(input);
  if ((is_badugi && n != 4) || (!is_badugi && (n < 5 || n > 7))) {
    PyErr_SetString(PyExc_ValueError, "invalid number of cards");
    return NULL;
  }
  StdDeck_CardMask_RESET(cards);
  StdDeck_CardMask_RESET(best);
  for (i = 0; i < n; ++i) {
    PyObject *item = PyList_GET_ITEM(input, i);
    long card;
    if (!PyLong_Check(item)) {
      PyErr_SetString(PyExc_TypeError, "expected numeric card IDs");
      return NULL;
    }
    card = PyLong_AsLong(item);
    if (PyErr_Occurred()) return NULL;
    if (card < 0 || card >= StdDeck_N_CARDS ||
        StdDeck_CardMask_CARD_IS_SET(cards, card)) {
      PyErr_SetString(PyExc_ValueError, "invalid or duplicate card ID");
      return NULL;
    }
    ids[i] = (int)card;
    StdDeck_CardMask_SET(cards, card);
  }
  if (is_badugi) {
    int size;
    BadugiHandVal hv = StdDeck_BadugiRules_EVAL_N(cards, n);
    BadugiEval_GetBestBadugi(cards, n, &best, &size);
    /* Native Badugi values increase with strength. */
    value = 0x40000000u - (uint32_t)hv;
  } else {
    for (a = 0; a < n-4; ++a)
      for (b = a+1; b < n-3; ++b)
        for (c = b+1; c < n-2; ++c)
          for (d = c+1; d < n-1; ++d)
            for (e = d+1; e < n; ++e) {
              StdDeck_CardMask five;
              uint32_t v;
              StdDeck_CardMask_RESET(five);
              StdDeck_CardMask_SET(five, ids[a]);
              StdDeck_CardMask_SET(five, ids[b]);
              StdDeck_CardMask_SET(five, ids[c]);
              StdDeck_CardMask_SET(five, ids[d]);
              StdDeck_CardMask_SET(five, ids[e]);
              v = is_a5 ? pe_eval_low_a5(five) : pe_eval_low_27(five);
              if (v < value) { value = v; best = five; }
            }
  }
  selected = PyList_New(0);
  if (!selected) return NULL;
  for (i = 0; i < StdDeck_N_CARDS; ++i) {
    if (StdDeck_CardMask_CARD_IS_SET(best, i)) {
      PyObject *item = PyLong_FromLong(i);
      if (!item || PyList_Append(selected, item) < 0) {
        Py_XDECREF(item);
        Py_DECREF(selected);
        return NULL;
      }
      Py_DECREF(item);
    }
  }
  return Py_BuildValue("(I N)", value, selected);
}
