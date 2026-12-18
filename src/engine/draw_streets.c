/*
 * Draw streets: the three draw rounds of Badugi, 2-7 triple draw and A-5 triple
 * draw, the single draw round of 2-7 single draw and 5-card draw high, and the
 * fixed-limit betting between them. Issue #534.
 *
 * The rules are written once, in draw_streets.h. This file only applies them.
 */
#include <poker_eval/engine/draw_streets.h>

#include <assert.h>
#include <string.h>

static const char *const step_names[PE_DRAW_STEP_COUNT] = {
    "deal", "bet1", "draw1", "bet2", "draw2", "bet3", "draw3", "bet4",
    "showdown"
};

pe_draw_betting_rules_t PeDraw_DefaultBettingRules(void)
{
    pe_draw_betting_rules_t rules;

    rules.small_blind = PE_DRAW_DEFAULT_SMALL_BLIND;
    rules.big_blind = PE_DRAW_DEFAULT_BIG_BLIND;
    rules.small_bet = PE_DRAW_DEFAULT_SMALL_BET;
    rules.big_bet = PE_DRAW_DEFAULT_BIG_BET;
    rules.raise_cap = PE_DRAW_DEFAULT_RAISE_CAP;
    return rules;
}

bool PeDraw_BettingRulesValid(const pe_draw_betting_rules_t *rules)
{
    if (rules == NULL) return false;
    if (rules->small_bet <= 0) return false;
    if (rules->big_bet < rules->small_bet) return false;
    if (rules->small_blind <= 0) return false;
    if (rules->big_blind < rules->small_blind) return false;
    /* A big blind above the small bet would already be a full bet. */
    if (rules->big_blind > rules->small_bet) return false;
    if (rules->raise_cap < 0) return false;
    return true;
}

int PeDraw_HandCards(pe_draw_variant_t variant)
{
    switch (variant)
    {
    case PE_DRAW_BADUGI: return 4;
    case PE_DRAW_TRIPLE_DRAW_27:
    case PE_DRAW_SINGLE_DRAW_27:
    case PE_DRAW_SINGLE_DRAW_HIGH:
    case PE_DRAW_TRIPLE_DRAW_A5: return 5;
    default: return 0;
    }
}

const char *PeDraw_StepName(pe_draw_step_t step)
{
    if (step < 0 || step >= PE_DRAW_STEP_COUNT) return "invalid";
    return step_names[step];
}

bool PeDraw_StepIsBet(pe_draw_step_t step)
{
    switch (step)
    {
    case PE_DRAW_STEP_BET1:
    case PE_DRAW_STEP_BET2:
    case PE_DRAW_STEP_BET3:
    case PE_DRAW_STEP_BET4: return true;
    case PE_DRAW_STEP_DEAL:
    case PE_DRAW_STEP_DRAW1:
    case PE_DRAW_STEP_DRAW2:
    case PE_DRAW_STEP_DRAW3:
    case PE_DRAW_STEP_SHOWDOWN:
    case PE_DRAW_STEP_COUNT:
    default: return false;
    }
}

bool PeDraw_StepIsDraw(pe_draw_step_t step)
{
    switch (step)
    {
    case PE_DRAW_STEP_DRAW1:
    case PE_DRAW_STEP_DRAW2:
    case PE_DRAW_STEP_DRAW3: return true;
    case PE_DRAW_STEP_DEAL:
    case PE_DRAW_STEP_BET1:
    case PE_DRAW_STEP_BET2:
    case PE_DRAW_STEP_BET3:
    case PE_DRAW_STEP_BET4:
    case PE_DRAW_STEP_SHOWDOWN:
    case PE_DRAW_STEP_COUNT:
    default: return false;
    }
}

int64_t PeDraw_StepBet(pe_draw_step_t step,
                       const pe_draw_betting_rules_t *rules)
{
    if (!PeDraw_BettingRulesValid(rules)) return 0;
    switch (step)
    {
    case PE_DRAW_STEP_BET1:
    case PE_DRAW_STEP_BET2: return rules->small_bet;
    case PE_DRAW_STEP_BET3:
    case PE_DRAW_STEP_BET4: return rules->big_bet;
    case PE_DRAW_STEP_DEAL:
    case PE_DRAW_STEP_DRAW1:
    case PE_DRAW_STEP_DRAW2:
    case PE_DRAW_STEP_DRAW3:
    case PE_DRAW_STEP_SHOWDOWN:
    case PE_DRAW_STEP_COUNT:
    default: return 0;
    }
}

/* True for the single draw games: one draw round and two betting rounds. */
static bool is_single_draw(pe_draw_variant_t variant)
{
    return variant == PE_DRAW_SINGLE_DRAW_27 ||
           variant == PE_DRAW_SINGLE_DRAW_HIGH;
}

int64_t PeDraw_StepBetForVariant(pe_draw_step_t step,
                                 pe_draw_variant_t variant,
                                 const pe_draw_betting_rules_t *rules)
{
    if (!PeDraw_BettingRulesValid(rules)) return 0;
    if (is_single_draw(variant) && step == PE_DRAW_STEP_BET2)
        return rules->big_bet;
    return PeDraw_StepBet(step, rules);
}

/* The next step in play order. Single draw stops after its second betting
 * round and goes to the showdown. */
static pe_draw_step_t next_step(pe_draw_variant_t variant, pe_draw_step_t step)
{
    if (is_single_draw(variant) && step == PE_DRAW_STEP_BET2)
        return PE_DRAW_STEP_SHOWDOWN;
    switch (step)
    {
    case PE_DRAW_STEP_DEAL: return PE_DRAW_STEP_BET1;
    case PE_DRAW_STEP_BET1: return PE_DRAW_STEP_DRAW1;
    case PE_DRAW_STEP_DRAW1: return PE_DRAW_STEP_BET2;
    case PE_DRAW_STEP_BET2: return PE_DRAW_STEP_DRAW2;
    case PE_DRAW_STEP_DRAW2: return PE_DRAW_STEP_BET3;
    case PE_DRAW_STEP_BET3: return PE_DRAW_STEP_DRAW3;
    case PE_DRAW_STEP_DRAW3: return PE_DRAW_STEP_BET4;
    case PE_DRAW_STEP_BET4:
    case PE_DRAW_STEP_SHOWDOWN:
    case PE_DRAW_STEP_COUNT:
    default: return PE_DRAW_STEP_SHOWDOWN;
    }
}

/* True when the seat has no chips left: a blind or a call took its stack. */
static bool all_in(const pe_draw_hand_t *hand, int seat)
{
    return hand->stack[seat] <= 0;
}

/* Seats that count, so the seats that still have a hand to play. With
 * `needs_chips` the all-in seats are left out, because they do not act. */
static int count_seats(const pe_draw_hand_t *hand, bool needs_chips)
{
    int seat, live = 0;

    for (seat = 0; seat < hand->seats; seat++)
        if (!hand->folded[seat] && (!needs_chips || !all_in(hand, seat))) live++;
    return live;
}

/* The first counting seat clockwise after a seat, or -1 when fewer than two
 * count: one seat has nobody to act or draw against. */
static int first_after(const pe_draw_hand_t *hand, int from, bool needs_chips)
{
    int step, seat;

    if (count_seats(hand, needs_chips) < 2) return -1;
    for (step = 1; step <= hand->seats; step++)
    {
        seat = (from + step) % hand->seats;
        if (hand->folded[seat]) continue;
        if (needs_chips && all_in(hand, seat)) continue;
        return seat;
    }
    return -1;
}

/* Put `amount` in from a seat, as far as its stack goes. The seat is all-in
 * when its stack runs out. */
static void pay(pe_draw_hand_t *hand, int seat, int64_t amount)
{
    int64_t paid = (amount < hand->stack[seat]) ? amount : hand->stack[seat];

    hand->committed[seat] += paid;
    hand->put_in[seat] += paid;
    hand->stack[seat] -= paid;
    hand->pot += paid;
}

/* The blind seats. Heads-up the button is the small blind, because it acts
 * first before the draw. */
static void blind_seats(const pe_draw_hand_t *hand, int *small, int *big)
{
    if (hand->seats == 2)
    {
        *small = hand->button;
        *big = (hand->button + 1) % hand->seats;
        return;
    }
    *small = (hand->button + 1) % hand->seats;
    *big = (hand->button + 2) % hand->seats;
}

/* Start a betting round. `blinds` is true for bet1 only: it posts the blinds,
 * where the big blind is the opening bet, and starts after the big blind
 * instead of after the button. */
static void start_round(pe_draw_hand_t *hand, bool blinds)
{
    int seat, from = hand->button;

    hand->unit = PeDraw_StepBetForVariant(hand->step, hand->variant,
                                          &hand->rules);
    hand->bet = 0;
    hand->increment = 0;
    hand->raises = 0;
    for (seat = 0; seat < hand->seats; seat++)
    {
        hand->committed[seat] = 0;
        hand->acted[seat] = false;
    }
    if (blinds)
    {
        int small, big;

        blind_seats(hand, &small, &big);
        pay(hand, small, hand->rules.small_blind);
        pay(hand, big, hand->rules.big_blind);
        /* The big blind is the opening bet, so a plain bet is refused here. A
         * short blind does not lower it. */
        hand->bet = hand->rules.big_blind;
        hand->increment = hand->rules.big_blind;
        from = big;
    }
    hand->to_act = first_after(hand, from, true);
}

static void start_draw(pe_draw_hand_t *hand)
{
    int seat;

    for (seat = 0; seat < hand->seats; seat++)
    {
        hand->discarded[seat] = MASK_EMPTY;
        hand->drew[seat] = false;
        hand->round_draws[seat] = 0;
    }
    hand->to_act = -1;
    hand->draw_seat = first_after(hand, hand->button, false);
}

bool PeDraw_HandInit(pe_draw_hand_t *hand,
                     pe_draw_variant_t variant,
                     int seats,
                     int button,
                     const pe_draw_betting_rules_t *rules,
                     const int64_t *stacks)
{
    int seat;

    if (hand == NULL) return false;
    memset(hand, 0, sizeof *hand);
    if (PeDraw_HandCards(variant) <= 0) return false;
    if (!PeDraw_BettingRulesValid(rules)) return false;
    if (seats < 2 || seats > PE_DRAW_MAX_SEATS) return false;

    hand->variant = variant;
    hand->rules = *rules;
    hand->seats = seats;
    hand->button = ((button % seats) + seats) % seats;
    hand->hand_size = PeDraw_HandCards(variant);
    hand->step = PE_DRAW_STEP_DEAL;
    hand->deal_seat = (hand->button + 1) % seats;
    hand->draw_seat = -1;
    hand->to_act = -1;
    for (seat = 0; seat < seats; seat++)
    {
        int64_t stack = (stacks == NULL) ? PE_DRAW_STACK_UNLIMITED : stacks[seat];

        if (stack < 0) return false;
        hand->stack[seat] = stack;
    }
    return true;
}

int PeDraw_HandDealSeat(const pe_draw_hand_t *hand)
{
    if (hand == NULL || hand->step != PE_DRAW_STEP_DEAL) return -1;
    return hand->deal_seat;
}

/* True when any seat holds the card: a card in play cannot be dealt twice or
 * come back as a replacement. */
static bool card_in_play(const pe_draw_hand_t *hand, int card)
{
    int seat;

    for (seat = 0; seat < hand->seats; seat++)
        if (mask_is_set(hand->hand[seat], card)) return true;
    return false;
}

/* Next seat that still needs cards, clockwise after `from`; -1 when every seat
 * holds its whole hand. */
static int next_deal_seat(const pe_draw_hand_t *hand, int from)
{
    int step, seat;

    for (step = 1; step <= hand->seats; step++)
    {
        seat = (from + step) % hand->seats;
        if (mask_popcount(hand->hand[seat]) < hand->hand_size) return seat;
    }
    return -1;
}

bool PeDraw_HandDeal(pe_draw_hand_t *hand, int card)
{
    int seat;

    if (hand == NULL || hand->step != PE_DRAW_STEP_DEAL) return false;
    if (hand->deal_seat < 0) return false;
    if (card < 0 || card >= MODERN_DECK_SIZE) return false;
    if (card_in_play(hand, card)) return false;

    seat = hand->deal_seat;
    hand->hand[seat] = mask_set(hand->hand[seat], card);
    hand->deal_seat = next_deal_seat(hand, seat);
    if (hand->deal_seat < 0)
    {
        hand->step = next_step(hand->variant, hand->step);
        start_round(hand, true);
    }
    return true;
}

int PeDraw_LiveSeats(const pe_draw_hand_t *hand)
{
    return (hand == NULL) ? 0 : count_seats(hand, false);
}

int PeDraw_HandToAct(const pe_draw_hand_t *hand)
{
    return (hand == NULL) ? -1 : hand->to_act;
}

bool PeDraw_HandRoundClosed(const pe_draw_hand_t *hand)
{
    return hand != NULL && PeDraw_StepIsBet(hand->step) && hand->to_act < 0;
}

int64_t PeDraw_HandOwed(const pe_draw_hand_t *hand)
{
    int64_t need;

    if (hand == NULL || hand->to_act < 0) return 0;
    if (!PeDraw_StepIsBet(hand->step)) return 0;
    need = hand->bet - hand->committed[hand->to_act];
    if (need > hand->stack[hand->to_act]) need = hand->stack[hand->to_act];
    return (need > 0) ? need : 0;
}

/* Move the action to the next seat that can act and still owes an action or
 * money. -1 closes the round; one seat left with chips closes it too, because
 * it can only be the seat that acted last. */
static void pass_action(pe_draw_hand_t *hand)
{
    int step, seat;

    if (count_seats(hand, true) < 2)
    {
        hand->to_act = -1;
        return;
    }
    for (step = 1; step <= hand->seats; step++)
    {
        seat = (hand->to_act + step) % hand->seats;
        if (hand->folded[seat] || all_in(hand, seat)) continue;
        if (!hand->acted[seat] || hand->committed[seat] < hand->bet)
        {
            hand->to_act = seat;
            return;
        }
    }
    hand->to_act = -1;
}

/* Every other live seat must act again after a bet or a raise. */
static void reopen_action(pe_draw_hand_t *hand, int actor)
{
    int seat;

    for (seat = 0; seat < hand->seats; seat++)
        if (!hand->folded[seat] && seat != actor) hand->acted[seat] = false;
    hand->acted[actor] = true;
}

bool PeDraw_HandCheck(pe_draw_hand_t *hand)
{
    if (hand == NULL || hand->to_act < 0) return false;
    if (PeDraw_HandOwed(hand) != 0) return false;
    hand->acted[hand->to_act] = true;
    pass_action(hand);
    return true;
}

bool PeDraw_HandCall(pe_draw_hand_t *hand)
{
    int64_t owed;

    if (hand == NULL || hand->to_act < 0) return false;
    owed = PeDraw_HandOwed(hand);
    if (owed <= 0) return false;
    pay(hand, hand->to_act, owed); /* the whole stack when it does not cover */
    hand->acted[hand->to_act] = true;
    pass_action(hand);
    return true;
}

bool PeDraw_HandBet(pe_draw_hand_t *hand)
{
    int seat;

    if (hand == NULL || hand->to_act < 0) return false;
    if (!PeDraw_StepIsBet(hand->step) || hand->increment > 0) return false;

    seat = hand->to_act;
    if (hand->stack[seat] < hand->unit) return false; /* a bet is a full bet */
    hand->bet = hand->unit;
    hand->increment = hand->unit;
    pay(hand, seat, hand->unit); /* committed[seat] was 0: the round had no bet */
    reopen_action(hand, seat);
    pass_action(hand);
    return true;
}

bool PeDraw_HandRaise(pe_draw_hand_t *hand)
{
    int seat;
    int64_t add;

    if (hand == NULL || hand->to_act < 0) return false;
    if (!PeDraw_StepIsBet(hand->step) || hand->increment <= 0) return false;
    if (hand->raises >= hand->rules.raise_cap) return false;

    seat = hand->to_act;
    add = hand->bet - hand->committed[seat] + hand->unit;
    if (add > hand->stack[seat]) return false; /* a raise is a full raise */
    hand->bet += hand->unit;
    hand->increment = hand->unit;
    hand->raises++;
    pay(hand, seat, add); /* committed[seat] becomes the new bet */
    reopen_action(hand, seat);
    pass_action(hand);
    return true;
}

bool PeDraw_HandFold(pe_draw_hand_t *hand)
{
    int seat;

    if (hand == NULL || hand->to_act < 0) return false;
    if (!PeDraw_StepIsBet(hand->step)) return false;

    seat = hand->to_act;
    hand->folded[seat] = true;
    hand->acted[seat] = true;
    pass_action(hand);
    return true;
}

int PeDraw_HandDrawSeat(const pe_draw_hand_t *hand)
{
    if (hand == NULL || !PeDraw_StepIsDraw(hand->step)) return -1;
    return hand->draw_seat;
}

mask_t PeDraw_HandPendingDiscard(const pe_draw_hand_t *hand)
{
    if (hand == NULL || hand->draw_seat < 0) return MASK_EMPTY;
    return hand->discarded[hand->draw_seat];
}

/* True once the first draw round has started. The step order is the play
 * order, so the deal and the first betting round come before it. */
static bool draw_round_started(pe_draw_step_t step)
{
    return step >= PE_DRAW_STEP_DRAW1 && step < PE_DRAW_STEP_COUNT;
}

int PeDraw_HandRoundDraws(const pe_draw_hand_t *hand, int seat)
{
    if (hand == NULL || seat < 0 || seat >= hand->seats) return -1;
    if (!draw_round_started(hand->step)) return -1;
    /* On a draw round, a seat still to draw has no count yet. */
    if (PeDraw_StepIsDraw(hand->step) && !hand->drew[seat]) return -1;
    return hand->round_draws[seat];
}

/* Next live seat that has not drawn yet, clockwise after `from`. */
static int next_draw_seat(const pe_draw_hand_t *hand, int from)
{
    int step, seat;

    for (step = 1; step <= hand->seats; step++)
    {
        seat = (from + step) % hand->seats;
        if (hand->folded[seat] || hand->drew[seat]) continue;
        return seat;
    }
    return -1;
}

bool PeDraw_HandDiscard(pe_draw_hand_t *hand, mask_t discard)
{
    int seat;

    if (hand == NULL || !PeDraw_StepIsDraw(hand->step)) return false;
    if (hand->draw_seat < 0) return false;
    if (!mask_is_valid(discard)) return false;

    seat = hand->draw_seat;
    if (!mask_is_subset(discard, hand->hand[seat])) return false;

    if (discard == MASK_EMPTY)
    {
        hand->drew[seat] = true;
        hand->draw_seat = next_draw_seat(hand, seat);
        return true;
    }
    if (hand->discarded[seat] != MASK_EMPTY) return false;
    hand->discarded[seat] = discard;
    return true;
}

bool PeDraw_HandReplace(pe_draw_hand_t *hand, mask_t replacement)
{
    int seat, other;
    mask_t discard, kept, next;
    int count;

    if (hand == NULL || !PeDraw_StepIsDraw(hand->step)) return false;
    if (hand->draw_seat < 0) return false;
    if (!mask_is_valid(replacement)) return false;

    seat = hand->draw_seat;
    discard = hand->discarded[seat];
    if (discard == MASK_EMPTY) return false;
    count = mask_popcount(discard);
    if (mask_popcount(replacement) != count) return false;

    kept = hand->hand[seat] & ~discard;
    /* The drawing seat no longer holds its discard, so that card can come
     * back; every other card in play stays out. */
    for (other = 0; other < hand->seats; other++)
    {
        mask_t held = (other == seat) ? kept : hand->hand[other];
        if (mask_intersects(replacement, held)) return false;
    }

    next = kept | replacement;
    if (mask_popcount(next) != hand->hand_size) return false;

    hand->hand[seat] = next;
    hand->draws[seat] += count;
    hand->round_draws[seat] = count;
    hand->discarded[seat] = MASK_EMPTY;
    hand->drew[seat] = true;
    hand->draw_seat = next_draw_seat(hand, seat);
    return true;
}

bool PeDraw_HandShowdown(pe_draw_hand_t *hand, const int *places)
{
    int64_t level = 0;
    int seat;

    if (hand == NULL || hand->step != PE_DRAW_STEP_SHOWDOWN) return false;
    if (hand->pot <= 0 || places == NULL) return false;
    for (seat = 0; seat < hand->seats; seat++)
        if (!hand->folded[seat] && places[seat] < 1) return false;

    /* One layer per contribution level, in turn. The seats that put in at
     * least that much pay it, and the best place among them takes it. */
    for (;;)
    {
        int64_t next = INT64_MAX, layer, share, odd;
        int payers = 0, best = 0, ties = 0, given = 0, offset;

        for (seat = 0; seat < hand->seats; seat++)
            if (hand->put_in[seat] > level && hand->put_in[seat] < next)
                next = hand->put_in[seat];
        if (next == INT64_MAX) break;
        for (seat = 0; seat < hand->seats; seat++)
            if (hand->put_in[seat] >= next) payers++;
        layer = (next - level) * payers;
        level = next;

        /* The best place among the seats that reached the layer, and how many
         * seats hold it, in one pass. */
        for (seat = 0; seat < hand->seats; seat++)
        {
            if (hand->folded[seat] || hand->put_in[seat] < level) continue;
            if (best == 0 || places[seat] < best)
            {
                best = places[seat];
                ties = 1;
            }
            else if (places[seat] == best)
            {
                ties++;
            }
        }
        assert(best > 0); /* the highest total is live, so a seat reached it */

        /* The tied seats share the layer. They take it from the first seat left
         * of the button, so the chips left over by the split go to the first
         * tied seat in that order. */
        share = layer / ties;
        odd = layer % ties;
        for (offset = 1; offset <= hand->seats; offset++)
        {
            int64_t won;

            seat = (hand->button + offset) % hand->seats;
            if (hand->folded[seat] || hand->put_in[seat] < level ||
                places[seat] != best)
                continue;
            won = share + ((given == 0) ? odd : 0);
            given++;
            /* A pile with no limit stays at the top of the stack rather than
             * going over it. */
            if (hand->stack[seat] > INT64_MAX - won)
                hand->stack[seat] = INT64_MAX;
            else
                hand->stack[seat] += won;
        }
    }
    hand->pot = 0;
    return true;
}

bool PeDraw_HandAdvance(pe_draw_hand_t *hand)
{
    if (hand == NULL) return false;

    switch (hand->step)
    {
    case PE_DRAW_STEP_DEAL:
        /* The last dealt card already opened bet1. */
        return false;

    case PE_DRAW_STEP_BET1:
    case PE_DRAW_STEP_BET2:
    case PE_DRAW_STEP_BET3:
    case PE_DRAW_STEP_BET4:
        if (hand->to_act >= 0) return false;
        if (count_seats(hand, false) < 2)
        {
            hand->step = PE_DRAW_STEP_SHOWDOWN;
            return true;
        }
        hand->step = next_step(hand->variant, hand->step);
        if (PeDraw_StepIsDraw(hand->step))
            start_draw(hand);
        else if (PeDraw_StepIsBet(hand->step))
            start_round(hand, false);
        return true;

    case PE_DRAW_STEP_DRAW1:
    case PE_DRAW_STEP_DRAW2:
    case PE_DRAW_STEP_DRAW3:
        if (hand->draw_seat >= 0) return false;
        hand->step = next_step(hand->variant, hand->step);
        start_round(hand, false);
        return true;

    case PE_DRAW_STEP_SHOWDOWN:
    case PE_DRAW_STEP_COUNT:
    default: return false;
    }
}
