/*
 * pe_monker_classes.h - Four-card hand-class index
 *
 * A stored strategy is indexed by hand class. This interface exposes the
 * deterministic numbering used by the compatible four-card strategy format.
 *
 * The numbering is the solver's own, not an enumeration of the deck. A class
 * is the multiset of rank sets its suits hold, and the solver numbers those
 * multisets block by block, one block per suit pattern (largest suit first):
 *
 *   - 1111 (rainbow): classes 0..1819 (1820 classes)
 *   - 211:            classes 1820..8917 (7098 classes)
 *   - 22:             classes 8918..11998 (3081 classes)
 *   - 31:             classes 11999..15716 (3718 classes)
 *   - 4 (monotone):   classes 15717..16431 (715 classes)
 *
 * Inside a block, the rank sets of the largest size vary slowest. The rank
 * sets of one size are a multiset of the k-rank combinations in lexicographic
 * order, 2 through A. The deck is still suit-major (card i has suit i / 13 and
 * rank i % 13; suits s, h, c, d; ranks 2..A), but it only names cards and
 * canonical forms; it does not order classes.
 *
 * An earlier lexicographic first-appearance enumeration produced a different
 * bijection onto the same 16432 classes and read every hand under another
 * hand's stored strategy. Anchor hands of the solver numbering are 2s2h2c2d =
 * 0, AsAhAcAd = 1819, AhKs4h3s = 10357 and JQKA monotone = 16431.
 *
 * There is no arithmetic shortcut: the numbering is defined by the solver
 * blocks, so the enumeration is run once into a table the caller owns.
 */

#ifndef POKER_EVAL_PE_MONKER_CLASSES_H
#define POKER_EVAL_PE_MONKER_CLASSES_H

#include <poker_eval/solver/pe_monker.h>

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/** Four-card hands up to suit isomorphism. */
#define PE_MONKER_CLASS_COUNT 16432u

/** Four-card hands. */
#define PE_MONKER_COMBO_COUNT 270725u

typedef struct pe_monker_classes_t pe_monker_classes_t;

/**
 * Build the table. Roughly half a megabyte, and a few milliseconds of
 * enumeration; there is no global state and no lazy initialisation, so a
 * caller that wants one shared table owns it and its lifetime.
 */
pe_monker_status_t pe_monker_classes_create(pe_monker_classes_t **out);

void pe_monker_classes_destroy(pe_monker_classes_t *classes);

/**
 * The class index of a four-card hand. `cards` holds four distinct card
 * indices in [0, 52) in any order.
 */
pe_monker_status_t pe_monker_class_of(const pe_monker_classes_t *classes,
                                      const int *cards,
                                      uint32_t *out_class);

/**
 * Return a stable representative four-card hand for a class.
 *
 * The representative is only a decoding aid: every hand in the same class
 * has the same Monker strategy entry. `out_cards` receives four distinct
 * suit-major card indices in [0,52).
 */
pe_monker_status_t pe_monker_class_representative(
    const pe_monker_classes_t *classes,
    uint32_t class_index,
    int out_cards[4]);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_MONKER_CLASSES_H */
