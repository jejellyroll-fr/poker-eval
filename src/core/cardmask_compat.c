/*
 * cardmask_compat.c - Out-of-line functions of the CardMask compatibility layer
 *
 * cardmask_compat.h declares these next to the inline converters. Only the
 * declarations lived in the tree, so any caller failed at link time.
 */

#include <poker_eval/core/cardmask_compat.h>
#include <poker_eval/core/modern_cardmask.h>

const char *cardmask_to_string(const StdDeck_CardMask cardmask, char *buffer,
                               size_t bufsize)
{
    return mask_to_string(cardmask_to_mask_t(cardmask), buffer, bufsize);
}

bool string_to_cardmask(const char *str, StdDeck_CardMask *cardmask)
{
    if (!str || !cardmask)
        return false;

    /* string_to_mask() skips text it does not know, so an input without a
       single valid card gives an empty mask. Report that as a failure. */
    mask_t mask = string_to_mask(str);
    if (mask == MASK_EMPTY)
        return false;

    *cardmask = mask_t_to_cardmask(mask);
    return true;
}
