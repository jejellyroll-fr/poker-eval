/* Bounded weighted Omaha sampling for the Python binding. */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <time.h>
#include <poker_eval/core/game_names.h>
#include <poker_eval/core/low_qualifier.h>
#include <poker_eval/core/pcg_rng.h>
#include <poker_eval/games/eval_omaha.h>
#include <poker_eval/core/enumdefs.h>

PyObject *py_sample_weighted_omaha(PyObject *self, PyObject *args);

typedef struct {
    StdDeck_CardMask *hands;
    double *cumulative;
    Py_ssize_t count;
} weighted_seat_t;

static int valid_mask(StdDeck_CardMask mask)
{
    return (mask.cards_n & ~0x1fff1fff1fff1fffULL) == 0;
}

static int read_mask(PyObject *obj, StdDeck_CardMask *mask)
{
    unsigned long long value = PyLong_AsUnsignedLongLong(obj);
    if (PyErr_Occurred())
        return -1;
    mask->cards_n = value;
    if (!valid_mask(*mask)) {
        PyErr_SetString(PyExc_ValueError, "Invalid standard-deck mask");
        return -1;
    }
    return 0;
}

static double uniform53(pe_rng_t *rng)
{
    uint64_t a = pe_rng_next(rng) >> 5;
    uint64_t b = pe_rng_next(rng) >> 6;
    return ((double)a * 67108864.0 + (double)b) * (1.0 / 9007199254740992.0);
}

static StdDeck_CardMask draw_hand(const weighted_seat_t *seat, pe_rng_t *rng)
{
    double target = uniform53(rng) * seat->cumulative[seat->count - 1];
    Py_ssize_t lo = 0, hi = seat->count - 1;
    while (lo < hi) {
        Py_ssize_t mid = lo + (hi - lo) / 2;
        if (target < seat->cumulative[mid])
            hi = mid;
        else
            lo = mid + 1;
    }
    return seat->hands[lo];
}

static int add_unique(StdDeck_CardMask *used, StdDeck_CardMask hand)
{
    if (StdDeck_CardMask_ANY_SET(*used, hand))
        return 0;
    StdDeck_CardMask_OR(*used, *used, hand);
    return 1;
}

static void free_seats(weighted_seat_t *seats, Py_ssize_t n)
{
    if (!seats)
        return;
    for (Py_ssize_t i = 0; i < n; ++i) {
        free(seats[i].hands);
        free(seats[i].cumulative);
    }
    free(seats);
}

/* The wrapper passes masks and weights. All input is checked here as well. */
PyObject *py_sample_weighted_omaha(PyObject *self, PyObject *args)
{
    const char *name;
    PyObject *ranges, *board_obj, *dead_obj, *seed_obj, *answer = NULL;
    int samples, max_attempts, hole_count, hilo, profile = 0;
    enum_game_t game;
    StdDeck_CardMask board, dead, initial;
    weighted_seat_t *seats = NULL;
    Py_ssize_t n = 0;
    double sums[ENUM_MAXPLAYERS] = {0}, squares[ENUM_MAXPLAYERS] = {0};
    unsigned long long seed;
    int accepted = 0, attempts = 0;
    pe_rng_t rng;
    clock_t stage_start = 0;
    double validation_time = 0., draw_time = 0., board_time = 0.;
    double evaluation_time = 0., aggregation_time = 0.;
    (void)self;
    if (!PyArg_ParseTuple(args, "sOOOiiO|p", &name, &ranges, &board_obj, &dead_obj,
                          &samples, &max_attempts, &seed_obj, &profile))
        return NULL;
    if (profile)
        stage_start = clock();
    if (pe_game_from_name(name, &game) != 0 ||
        (game != game_omaha && game != game_omaha8 && game != game_omaha5 &&
         game != game_omaha6 && game != game_omaha85 && game != game_omaha86)) {
        PyErr_SetString(PyExc_ValueError, "Expected an Omaha high or eight-or-better game");
        return NULL;
    }
    hole_count = game == game_omaha5 || game == game_omaha85 ? 5 :
                 game == game_omaha6 || game == game_omaha86 ? 6 : 4;
    hilo = game == game_omaha8 || game == game_omaha85 || game == game_omaha86;
    if (samples < 1 || max_attempts < samples) {
        PyErr_SetString(PyExc_ValueError, "Require 1 <= samples <= max_attempts");
        return NULL;
    }
    seed = PyLong_AsUnsignedLongLong(seed_obj);
    if (PyErr_Occurred() || read_mask(board_obj, &board) < 0 || read_mask(dead_obj, &dead) < 0)
        return NULL;
    if (StdDeck_numCards(board) > 5 || StdDeck_CardMask_ANY_SET(board, dead)) {
        PyErr_SetString(PyExc_ValueError, "Invalid or overlapping board and dead cards");
        return NULL;
    }
    if (!PyList_Check(ranges) || (n = PyList_Size(ranges)) < 2 || n > ENUM_MAXPLAYERS) {
        PyErr_SetString(PyExc_ValueError, "Expected a supported number of player ranges");
        return NULL;
    }
    StdDeck_CardMask_OR(initial, board, dead);
    if (52 - StdDeck_numCards(initial) - n * hole_count < 5 - StdDeck_numCards(board)) {
        PyErr_SetString(PyExc_ValueError, "Not enough cards to complete the deal");
        return NULL;
    }
    seats = calloc((size_t)n, sizeof(*seats));
    if (!seats)
        return PyErr_NoMemory();
    for (Py_ssize_t p = 0; p < n; ++p) {
        PyObject *entries = PyList_GetItem(ranges, p);
        double total = 0;
        if (!PyList_Check(entries) || (seats[p].count = PyList_Size(entries)) < 1) {
            PyErr_SetString(PyExc_ValueError, "Each range must be a nonempty list of (mask, weight)");
            goto done;
        }
        size_t count = (size_t)seats[p].count;
        size_t element_size = sizeof(StdDeck_CardMask) > sizeof(double)
            ? sizeof(StdDeck_CardMask) : sizeof(double);
        if (count > SIZE_MAX / element_size) {
            PyErr_NoMemory();
            goto done;
        }
        seats[p].hands = malloc(count * sizeof(StdDeck_CardMask));
        seats[p].cumulative = malloc(count * sizeof(double));
        if (!seats[p].hands || !seats[p].cumulative) {
            PyErr_NoMemory();
            goto done;
        }
        for (Py_ssize_t h = 0; h < seats[p].count; ++h) {
            PyObject *entry = PyList_GetItem(entries, h);
            double weight, next;
            if (!PyTuple_Check(entry) || PyTuple_Size(entry) != 2) {
                PyErr_SetString(PyExc_ValueError, "Expected (mask, weight) tuples");
                goto done;
            }
            if (read_mask(PyTuple_GetItem(entry, 0), &seats[p].hands[h]) < 0)
                goto done;
            if (StdDeck_numCards(seats[p].hands[h]) != hole_count) {
                PyErr_SetString(PyExc_ValueError, "Pocket size does not match Omaha variant");
                goto done;
            }
            weight = PyFloat_AsDouble(PyTuple_GetItem(entry, 1));
            if (PyErr_Occurred())
                goto done;
            next = total + weight;
            if (!isfinite(weight) || weight <= 0 || !isfinite(next) || next <= total) {
                PyErr_SetString(PyExc_ValueError, "Weights must be positive, finite and representable");
                goto done;
            }
            seats[p].cumulative[h] = total = next;
        }
    }
    if (profile)
        validation_time = (double)(clock() - stage_start) / CLOCKS_PER_SEC;
    pe_rng_seed(&rng, seed);
    while (accepted < samples && attempts < max_attempts) {
        int stop = max_attempts - attempts > 1024 ? attempts + 1024 : max_attempts;
        int eval_error = 0;
        if (PyErr_CheckSignals() < 0)
            goto done;
        /* Bound the time between signal checks and let other Python threads run. */
        Py_BEGIN_ALLOW_THREADS
        while (accepted < samples && attempts < stop) {
            StdDeck_CardMask used = initial, hands[ENUM_MAXPLAYERS], full_board = board;
            HandVal high[ENUM_MAXPLAYERS], best_high = HandVal_NOTHING;
            LowHandVal low[ENUM_MAXPLAYERS], best_low = LowHandVal_NOTHING;
            int available[52], navail = 0, nhigh = 0, nlow = 0, legal = 1;
            ++attempts;
            if (profile)
                stage_start = clock();
            for (Py_ssize_t p = 0; p < n; ++p) {
                hands[p] = draw_hand(&seats[p], &rng);
                if (!add_unique(&used, hands[p])) {
                    legal = 0;
                    break;
                }
            }
            if (profile)
                draw_time += (double)(clock() - stage_start) / CLOCKS_PER_SEC;
            if (!legal)
                continue;
            if (profile)
                stage_start = clock();
            for (int c = 0; c < 52; ++c)
                if (!StdDeck_CardMask_CARD_IS_SET(used, c))
                    available[navail++] = c;
            for (int c = StdDeck_numCards(board); c < 5; ++c) {
                int pick = (int)pe_rng_below(&rng, (uint32_t)navail);
                StdDeck_CardMask_SET(full_board, available[pick]);
                available[pick] = available[--navail];
            }
            if (profile) {
                board_time += (double)(clock() - stage_start) / CLOCKS_PER_SEC;
                stage_start = clock();
            }
            for (Py_ssize_t p = 0; p < n; ++p) {
                if (StdDeck_OmahaHiLow8_EVAL(hands[p], full_board, &high[p], hilo ? &low[p] : NULL)) {
                    eval_error = 1;
                    break;
                }
                if (p == 0 || high[p] > best_high)
                    best_high = high[p];
                if (!hilo || !pe_low_qualify5(low[p], LOW_QUALIFIER_8))
                    low[p] = LowHandVal_NOTHING;
                else if (best_low == LowHandVal_NOTHING || low[p] < best_low)
                    best_low = low[p];
            }
            if (eval_error)
                break;
            if (profile) {
                evaluation_time += (double)(clock() - stage_start) / CLOCKS_PER_SEC;
                stage_start = clock();
            }
            for (Py_ssize_t p = 0; p < n; ++p) {
                nhigh += high[p] == best_high;
                nlow += best_low != LowHandVal_NOTHING && low[p] == best_low;
            }
            for (Py_ssize_t p = 0; p < n; ++p) {
                double share = high[p] == best_high ? (nlow ? .5 : 1.) / nhigh : 0.;
                if (nlow && low[p] == best_low)
                    share += .5 / nlow;
                sums[p] += share;
                squares[p] += share * share;
            }
            if (profile)
                aggregation_time += (double)(clock() - stage_start) / CLOCKS_PER_SEC;
            ++accepted;
        }
        Py_END_ALLOW_THREADS
        if (eval_error) {
            PyErr_SetString(PyExc_RuntimeError, "Omaha evaluation failed");
            goto done;
        }
    }
    {
        PyObject *equity = PyList_New(n), *stderr_list = PyList_New(n);
        if (!equity || !stderr_list) {
            Py_XDECREF(equity);
            Py_XDECREF(stderr_list);
            goto done;
        }
        for (Py_ssize_t p = 0; p < n; ++p) {
            PyObject *mean = accepted ? PyFloat_FromDouble(sums[p] / accepted) : Py_NewRef(Py_None);
            double variance = accepted > 1 ?
                (squares[p] - sums[p] * sums[p] / accepted) / (accepted - 1) / accepted : 0.;
            PyObject *error = accepted > 1 ? PyFloat_FromDouble(sqrt(fmax(0., variance))) : Py_NewRef(Py_None);
            if (!mean || !error) {
                Py_XDECREF(mean);
                Py_XDECREF(error);
                Py_DECREF(equity);
                Py_DECREF(stderr_list);
                goto done;
            }
            PyList_SET_ITEM(equity, p, mean);
            PyList_SET_ITEM(stderr_list, p, error);
        }
        answer = Py_BuildValue("{s:s,s:i,s:i,s:i,s:O,s:O}",
                               "status", accepted == samples ? "complete" : "attempt_limit",
                               "samples", accepted, "attempts", attempts,
                               "rejected", attempts - accepted,
                               "equity", equity, "stderr", stderr_list);
        if (answer && profile) {
            PyObject *timings = Py_BuildValue("{s:d,s:d,s:d,s:d,s:d}",
                "validation", validation_time, "pocket_draw_and_collision", draw_time,
                "board_draw", board_time, "evaluation", evaluation_time,
                "aggregation", aggregation_time);
            if (!timings || PyDict_SetItemString(answer, "profile_seconds", timings) < 0) {
                Py_XDECREF(timings);
                Py_CLEAR(answer);
            } else {
                Py_DECREF(timings);
            }
        }
        Py_DECREF(equity);
        Py_DECREF(stderr_list);
    }
done:
    free_seats(seats, n);
    return answer;
}
