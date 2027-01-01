#ifndef POKEREVAL_WAVE2_CARDS_H
#define POKEREVAL_WAVE2_CARDS_H
/* Validated numeric card lists for the explicit Wave 2 APIs.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
static int wave2_card_mask(PyObject *list, StdDeck_CardMask *mask)
{
  Py_ssize_t i;
  if (!PyList_Check(list)) {
    PyErr_SetString(PyExc_TypeError, "expected a list of numeric cards");
    return -1;
  }
  StdDeck_CardMask_RESET(*mask);
  for (i = 0; i < PyList_GET_SIZE(list); ++i) {
    PyObject *item = PyList_GET_ITEM(list, i);
    long card;
    if (!PyLong_Check(item) || PyBool_Check(item)) {
      PyErr_SetString(PyExc_TypeError, "expected an integer card");
      return -1;
    }
    card = PyLong_AsLong(item);
    if (PyErr_Occurred()) return -1;
    if (card < 0 || card >= StdDeck_N_CARDS ||
        StdDeck_CardMask_CARD_IS_SET(*mask, card)) {
      PyErr_SetString(PyExc_ValueError, "invalid or duplicate card");
      return -1;
    }
    StdDeck_CardMask_SET(*mask, card);
  }
  return 0;
}
static PyObject *wave2_mask_cards(StdDeck_CardMask mask)
{
  PyObject *result = PyList_New(0);
  int i;
  if (!result) return NULL;
  for (i = 0; i < StdDeck_N_CARDS; ++i) {
    if (StdDeck_CardMask_CARD_IS_SET(mask, i)) {
      PyObject *card = PyLong_FromLong(i);
      if (!card || PyList_Append(result, card) < 0) {
        Py_XDECREF(card);
        Py_DECREF(result);
        return NULL;
      }
      Py_DECREF(card);
    }
  }
  return result;
}

/* Parse without the modulo conversion performed by PyArg_ParseTuple's K. */
static int wave2_uint64(PyObject *object, uint64_t *value)
{
  if (!PyLong_Check(object) || PyBool_Check(object)) {
    PyErr_SetString(PyExc_TypeError, "expected an unsigned integer");
    return -1;
  }
  *value = (uint64_t)PyLong_AsUnsignedLongLong(object);
  return PyErr_Occurred() ? -1 : 0;
}

#endif
