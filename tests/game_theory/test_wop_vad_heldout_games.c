/*
 * Held-out 4-player Kuhn learning curves and paper CFR baselines.
 *
 * This wrapper reuses the exhaustive OpenSpiel-compatible fixtures and
 * best-response checks from test_wop_vad_exhaustive_games.c while keeping
 * the held-out matrix in its own CTest entry, so each test stays inside the
 * CI timeout budget.
 */
#define PE_EXHAUSTIVE_HELDOUT_ONLY 1
#include "test_wop_vad_exhaustive_games.c"
