/*
 * Stud betting: fixed-limit small and big bets, the open-pair big bet and the
 * raise cap. Issue #534.
 *
 * The rules are written once, in stud_betting.h. This file only applies them.
 */
#include <poker_eval/engine/stud_betting.h>

#include <string.h>

pe_stud_betting_rules_t PeStud_DefaultBettingRules(void)
{
    pe_stud_betting_rules_t rules;

    rules.small_bet = PE_STUD_DEFAULT_SMALL_BET;
    rules.big_bet = PE_STUD_DEFAULT_BIG_BET;
    rules.raise_cap = PE_STUD_DEFAULT_RAISE_CAP;
    return rules;
}

bool PeStud_BettingRulesValid(const pe_stud_betting_rules_t *rules)
{
    if (rules == NULL) return false;
    if (rules->small_bet <= 0) return false;
    if (rules->big_bet < rules->small_bet) return false;
    if (rules->raise_cap < 0) return false;
    return true;
}

int64_t PeStud_StreetBet(const pe_stud_street_state_t *state,
                         const pe_stud_betting_rules_t *rules)
{
    if (state == NULL || !PeStud_BettingRulesValid(rules)) return 0;
    switch (state->street)
    {
    case PE_STUD_STREET_THIRD:
    case PE_STUD_STREET_FOURTH: return rules->small_bet;
    case PE_STUD_STREET_FIFTH:
    case PE_STUD_STREET_SIXTH:
    case PE_STUD_STREET_SEVENTH: return rules->big_bet;
    case PE_STUD_STREET_SHOWDOWN:
    case PE_STUD_STREET_COUNT:
    default: return 0;
    }
}

bool PeStud_OpenPair(const pe_stud_street_state_t *state)
{
    int seat;

    if (state == NULL) return false;
    /* The option is a fourth-street rule. Third street shows one card only, and
     * from fifth street on the big bet is the only size anyway. */
    if (state->street != PE_STUD_STREET_FOURTH) return false;

    for (seat = 0; seat < state->seats; seat++)
    {
        if (state->folded[seat]) continue;
        if (state->n_up[seat] != 2) continue;
        if (MODERN_GET_RANK(state->up[seat][0]) == MODERN_GET_RANK(state->up[seat][1]))
            return true;
    }
    return false;
}

int PeStud_AllowedBets(const pe_stud_street_state_t *state,
                       const pe_stud_betting_rules_t *rules, int64_t out[2])
{
    int64_t unit;

    if (out == NULL) return 0;
    unit = PeStud_StreetBet(state, rules);
    if (unit <= 0) return 0;

    out[0] = unit;
    out[1] = unit;
    if (!PeStud_OpenPair(state)) return 1;

    out[0] = rules->small_bet;
    out[1] = rules->big_bet;
    return (rules->big_bet > rules->small_bet) ? 2 : 1;
}

bool PeStud_BetRoundInit(pe_stud_bet_round_t *round,
                         const pe_stud_street_state_t *state,
                         const pe_stud_betting_rules_t *rules)
{
    if (round == NULL) return false;
    memset(round, 0, sizeof *round);
    if (!PeStud_BettingRulesValid(rules)) return false;
    if (PeStud_StreetBet(state, rules) <= 0) return false;

    round->street = state->street;
    round->small_bet = rules->small_bet;
    round->big_bet = rules->big_bet;
    round->big_option = PeStud_OpenPair(state) && rules->big_bet > rules->small_bet;
    return true;
}

int64_t PeStud_BetRoundCall(const pe_stud_bet_round_t *round, int64_t committed)
{
    int64_t need;

    if (round == NULL || !round->opened) return 0;
    need = round->bet - committed;
    return (need > 0) ? need : 0;
}

bool PeStud_BetRoundCanRaise(const pe_stud_bet_round_t *round,
                             const pe_stud_betting_rules_t *rules)
{
    if (round == NULL || !round->opened) return false;
    if (!PeStud_BettingRulesValid(rules)) return false;
    return round->raises < rules->raise_cap;
}

bool PeStud_BetRoundOpen(pe_stud_bet_round_t *round, int64_t amount)
{
    if (round == NULL || round->opened) return false;
    if (amount != round->small_bet && amount != round->big_bet) return false;
    if (round->street == PE_STUD_STREET_SHOWDOWN) return false;
    /* The big amount needs the open pair; the small amount never does. */
    if (amount == round->big_bet && !round->big_option &&
        round->small_bet != round->big_bet)
        return false;

    round->bet = amount;
    round->increment = amount;
    round->opened = true;
    /* Once the big amount is on the table, the round grows by that amount. */
    if (amount == round->big_bet) round->big_option = false;
    return true;
}

bool PeStud_BetRoundRaise(pe_stud_bet_round_t *round,
                          const pe_stud_betting_rules_t *rules, int64_t increment)
{
    if (!PeStud_BetRoundCanRaise(round, rules)) return false;
    if (increment != round->increment)
    {
        /* The open pair lets a small round become a big one, once. */
        if (!round->big_option || increment != round->big_bet ||
            round->increment >= round->big_bet)
            return false;
    }

    round->bet += increment;
    round->increment = increment;
    round->raises++;
    if (increment == round->big_bet) round->big_option = false;
    return true;
}
