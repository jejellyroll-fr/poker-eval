#include <poker_eval/solver/pe_betting_state.h>

#include <math.h>
#include <stdio.h>
#include <string.h>

static int failures;

#define CHECK(condition, message)                                      \
    do                                                                 \
    {                                                                  \
        if (!(condition))                                              \
        {                                                              \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__,  \
                    message);                                         \
            failures++;                                                \
        }                                                              \
    } while (0)

static pe_action_t action(pe_action_kind_t kind, pe_amount_kind_t amount_kind,
                          double amount)
{
    pe_action_t out = pe_action_invalid();
    out.kind = kind;
    out.amount_kind = amount_kind;
    out.amount = amount;
    return out;
}

static void setup(pe_betting_state_t *state, pe_betting_rules_t *rules,
                  double first_stack, double second_stack)
{
    const double stacks[] = {first_stack, second_stack};
    pe_betting_rules_default(rules, 2u);
    rules->min_raise = 25.0;
    CHECK(pe_betting_state_init(state, rules, stacks, 2u, 0, 0.0, 0.0) ==
              PE_BETTING_OK,
          "state setup");
}

static void test_bet_call_and_round_end(void)
{
    pe_betting_rules_t rules;
    pe_betting_state_t state;
    pe_betting_state_t next;
    pe_action_t bet = action(PE_ACTION_BET, PE_AMOUNT_CHIPS, 25.0);
    pe_action_t call = action(PE_ACTION_CALL, PE_AMOUNT_NONE, 0.0);
    pe_action_t check = action(PE_ACTION_CHECK, PE_AMOUNT_NONE, 0.0);

    setup(&state, &rules, 100.0, 100.0);
    CHECK(pe_betting_apply_action(&state, &rules, &bet, &next) ==
              PE_BETTING_OK && next.to_act == 1 &&
              fabs(next.to_call - 25.0) < 1e-12 &&
              fabs(next.stack[0] - 75.0) < 1e-12,
          "bet transition");
    CHECK(pe_betting_apply_action(&next, &rules, &call, &state) ==
              PE_BETTING_OK && state.round_complete && state.to_act == -1 &&
              fabs(state.stack[1] - 75.0) < 1e-12 &&
              fabs(state.pot - 50.0) < 1e-12,
          "call closes a matched round");

    setup(&state, &rules, 100.0, 100.0);
    state.to_act = 1;
    state.to_call = 25.0;
    state.current_bet = 25.0;
    state.round_contrib[1] = 25.0;
    state.invested[1] = 25.0;
    state.pot = 25.0;
    CHECK(pe_betting_action_is_legal(&state, &rules, &check) ==
              PE_BETTING_OK,
          "check is legal when the actor already matched the target");

    {
        pe_action_t raise = action(PE_ACTION_RAISE, PE_AMOUNT_CHIPS, 25.0);
        setup(&state, &rules, 100.0, 100.0);
        CHECK(pe_betting_apply_action(&state, &rules, &bet, &next) ==
                  PE_BETTING_OK &&
                  pe_betting_apply_action(&next, &rules, &raise, &state) ==
                  PE_BETTING_OK && fabs(state.round_contrib[1] - 50.0) <
                  1e-12,
              "raise reaches the requested total contribution");
        CHECK(pe_betting_apply_action(&state, &rules, &call, &next) ==
                  PE_BETTING_OK && next.round_complete &&
                  fabs(next.round_contrib[0] - 50.0) < 1e-12 &&
                  fabs(next.stack[0] - 50.0) < 1e-12 &&
                  fabs(next.pot - 100.0) < 1e-12,
              "call charges only the outstanding contribution");

        setup(&state, &rules, 100.0, 100.0);
        CHECK(pe_betting_apply_action(&state, &rules, &bet, &next) ==
                  PE_BETTING_OK &&
                  pe_betting_apply_action(&next, &rules, &raise, &state) ==
                  PE_BETTING_OK &&
                  pe_betting_apply_action(&state, &rules, &raise, &next) ==
                  PE_BETTING_OK && !next.all_in[0] &&
                  fabs(next.round_contrib[0] - 75.0) < 1e-12 &&
                  fabs(next.stack[0] - 25.0) < 1e-12 &&
                  fabs(next.to_call - 75.0) < 1e-12,
              "re-raise charges only the outstanding contribution");
    }
}

static void test_fold_terminal(void)
{
    pe_betting_rules_t rules;
    pe_betting_state_t state;
    pe_betting_state_t next;
    pe_action_t fold = action(PE_ACTION_FOLD, PE_AMOUNT_NONE, 0.0);

    setup(&state, &rules, 100.0, 100.0);
    CHECK(pe_betting_apply_action(&state, &rules, &fold, &next) ==
              PE_BETTING_OK && next.terminal && next.winner == 1 &&
              next.to_act == -1,
          "fold terminal");
    CHECK(pe_betting_apply_action(&next, &rules, &fold, &state) ==
              PE_BETTING_ERR_TERMINAL,
          "terminal state rejects another action");
}

static void test_all_in_and_reopen_rule(void)
{
    pe_betting_rules_t rules;
    pe_betting_state_t state;
    pe_betting_state_t next;
    pe_action_t all_in = action(PE_ACTION_ALL_IN, PE_AMOUNT_NONE, 0.0);

    setup(&state, &rules, 35.0, 100.0);
    state.to_call = 25.0;
    state.current_bet = 25.0;
    state.min_raise = 25.0;
    state.round_contrib[1] = 25.0;
    state.invested[1] = 25.0;
    state.pot = 25.0;
    state.acted[1] = 1;
    CHECK(pe_betting_state_validate(&state, &rules) == PE_BETTING_OK,
          "short all-in setup");
    CHECK(pe_betting_apply_action(&state, &rules, &all_in, &next) ==
              PE_BETTING_OK && next.all_in[0] &&
              fabs(next.to_call - 35.0) < 1e-12 && !next.round_complete &&
              next.to_act == 1,
          "unmatched all-in leaves the covering player a decision");
    {
        pe_action_t call = action(PE_ACTION_CALL, PE_AMOUNT_NONE, 0.0);
        pe_action_t raise = action(PE_ACTION_RAISE, PE_AMOUNT_CHIPS, 50.0);
        CHECK(pe_betting_action_is_legal(&next, &rules, &raise) ==
                  PE_BETTING_ERR_ILLEGAL_ACTION,
              "short all-in does not reopen a raise for an acted player");
        CHECK(pe_betting_apply_action(&next, &rules, &call, &state) ==
                  PE_BETTING_OK && state.round_complete && state.to_act == -1 &&
                  fabs(state.stack[1] - 90.0) < 1e-12 &&
                  fabs(state.pot - 70.0) < 1e-12,
              "covering player pays only the unmatched all-in amount");
    }

    setup(&state, &rules, 60.0, 100.0);
    state.to_call = 25.0;
    state.current_bet = 25.0;
    state.min_raise = 25.0;
    state.round_contrib[1] = 25.0;
    state.invested[1] = 25.0;
    state.pot = 25.0;
    state.acted[1] = 1;
    CHECK(pe_betting_apply_action(&state, &rules, &all_in, &next) ==
              PE_BETTING_OK && next.all_in[0] && next.acted[1] == 0 &&
              fabs(next.min_raise - 35.0) < 1e-12,
          "full all-in raise reopens action and updates minimum");
}

static void test_short_stack_call_is_not_an_all_in_call(void)
{
    pe_betting_rules_t rules;
    pe_betting_state_t state;
    pe_action_t call = action(PE_ACTION_CALL, PE_AMOUNT_NONE, 0.0);

    setup(&state, &rules, 5.0, 100.0);
    state.to_call = 10.0;
    state.current_bet = 10.0;
    state.round_contrib[1] = 10.0;
    state.invested[1] = 10.0;
    state.pot = 10.0;
    state.acted[1] = 1;
    CHECK(pe_betting_state_validate(&state, &rules) == PE_BETTING_OK,
          "short stack call setup");
    CHECK(pe_betting_action_is_legal(&state, &rules, &call) ==
              PE_BETTING_ERR_ILLEGAL_ACTION,
          "ordinary call cannot exceed the remaining stack");
}

/* ---- Pot-limit legality at a root carrying an external splash ---- */

static int raise_legal(const pe_betting_state_t *state,
                       const pe_betting_rules_t *rules, double increment)
{
    pe_action_t raise = action(PE_ACTION_RAISE, PE_AMOUNT_CHIPS, increment);
    return pe_betting_action_is_legal(state, rules, &raise) == PE_BETTING_OK;
}

static void test_pot_limit_splash_raises(void)
{
    /* Blinds 0.5/1 plus a 10 room splash: pot 11.5, seats 0 (SB) and 1 (BB)
       posted, seat 2 opens.  Each maximum below is computed by hand as
       "call the bet, then raise the pot after the call", so the splash can
       only enter the pot once: it is 10 in the root, not 10 per raise. */
    const double cases[][4] = {
        {2.0, 11.5, 1.0, 12.5},   /* call 1 -> pot 12.5, raise 12.5 */
        {3.0, 25.0, 13.5, 38.5},  /* call 13.5 -> pot 38.5, raise 38.5 */
        {0.0, 77.0, 52.0, 128.5}, /* call 51.5 -> pot 128.5, raise 128.5 */
        {1.0, 257.0, 180.5, 436.5} /* call 179.5 -> pot 436.5, raise 436.5 */
    };
    const double stacks[] = {10000.0, 10000.0, 10000.0, 10000.0};
    pe_betting_rules_t rules;
    pe_betting_state_t state;
    pe_betting_state_t next;

    pe_betting_rules_default(&rules, 4u);
    rules.min_raise = 1.0;
    rules.pot_limit = 1;
    CHECK(pe_betting_state_init(&state, &rules, stacks, 4u, 2, 11.5, 1.0) ==
              PE_BETTING_OK,
          "pot-limit splash root");
    state.round_contrib[0] = 0.5;
    state.round_contrib[1] = 1.0;
    state.invested[0] = 0.5;
    state.invested[1] = 1.0;
    CHECK(pe_betting_state_validate(&state, &rules) == PE_BETTING_OK,
          "pot-limit splash root state");

    /* A one-pot fraction is the largest a pot-fraction action can reach at
       this root; above it the splash would be counted more than once. */
    {
        pe_action_t fraction = action(PE_ACTION_RAISE, PE_AMOUNT_POT_FRACTION,
                                      1.0);
        CHECK(pe_betting_action_is_legal(&state, &rules, &fraction) ==
                  PE_BETTING_OK,
              "one pot fraction is legal at the splash root");
        fraction.amount = 1.1;
        CHECK(pe_betting_action_is_legal(&state, &rules, &fraction) ==
                  PE_BETTING_ERR_ILLEGAL_ACTION,
              "more than one pot is refused at the splash root");
    }

    for (size_t i = 0u; i < sizeof(cases) / sizeof(cases[0]); ++i)
    {
        const int actor = (int)cases[i][0];
        const double own = state.round_contrib[actor];
        const double call = state.to_call - own;
        const double max_increment = cases[i][3];

        CHECK(state.to_act == actor && fabs(state.pot - cases[i][1]) < 1e-12 &&
                  fabs(state.to_call - cases[i][2]) < 1e-12,
              "splash pot and bet carried into the next raise");
        CHECK(raise_legal(&state, &rules, max_increment),
              "maximum pot raise accepted");
        CHECK(!raise_legal(&state, &rules, max_increment + 0.01),
              "raise above the maximum refused");
        {
            pe_action_t raise = action(PE_ACTION_RAISE, PE_AMOUNT_CHIPS,
                                       max_increment);
            CHECK(pe_betting_apply_action(&state, &rules, &raise, &next) ==
                      PE_BETTING_OK &&
                      fabs(next.pot - (state.pot + call + max_increment)) <
                          1e-12 &&
                      fabs(next.min_raise - max_increment) < 1e-12,
                  "pot grows by the call plus the raise, splash once");
            state = next;
        }
    }
}

static void test_pot_limit_splash_short_all_in(void)
{
    /* Pot 11.5 (blinds plus a 10 splash), BB facing 12.5 with 1 posted.
       Seat 2 is all in for 15: a raise of 2.5, short of the 11.5 minimum, so
       it puts money in but does not reopen betting for seats 0 and 1. */
    const double stacks[] = {500.0, 500.0, 15.0, 500.0};
    pe_betting_rules_t rules;
    pe_betting_state_t state;
    pe_betting_state_t next;
    pe_action_t call = action(PE_ACTION_CALL, PE_AMOUNT_NONE, 0.0);
    pe_action_t all_in = action(PE_ACTION_ALL_IN, PE_AMOUNT_NONE, 0.0);

    pe_betting_rules_default(&rules, 4u);
    rules.min_raise = 11.5;
    rules.pot_limit = 1;
    CHECK(pe_betting_state_init(&state, &rules, stacks, 4u, 1, 11.5, 12.5) ==
              PE_BETTING_OK,
          "short all-in pot-limit splash setup");
    state.round_contrib[0] = 0.5;
    state.round_contrib[1] = 1.0;
    state.invested[0] = 0.5;
    state.invested[1] = 1.0;
    state.acted[0] = 1;
    state.raises_made = 1;
    CHECK(pe_betting_state_validate(&state, &rules) == PE_BETTING_OK,
          "short all-in splash state");

    CHECK(pe_betting_apply_action(&state, &rules, &call, &state) ==
              PE_BETTING_OK && fabs(state.pot - 23.0) < 1e-12 &&
              state.to_act == 2,
          "BB calls the 11.5, pot carries the splash once");
    CHECK(pe_betting_apply_action(&state, &rules, &all_in, &next) ==
              PE_BETTING_OK &&
              next.all_in[2] && fabs(next.pot - 38.0) < 1e-12 &&
              fabs(next.to_call - 15.0) < 1e-12 &&
              fabs(next.min_raise - 11.5) < 1e-12 &&
              next.raises_made == 1 && next.acted[0] == 1 &&
              next.acted[1] == 1,
          "short all-in raises the bet without reopening it");
    state = next;

    /* Seat 3 has not acted, so it still gets the whole pot-limit ladder:
       call 15 -> pot 53, raise 53. */
    CHECK(raise_legal(&state, &rules, 53.0),
          "unacted seat keeps its pot-limit maximum after a short all-in");
    CHECK(!raise_legal(&state, &rules, 53.01),
          "short all-in does not inflate the pot-limit maximum");
    CHECK(pe_betting_apply_action(&state, &rules, &call, &state) ==
              PE_BETTING_OK && fabs(state.pot - 53.0) < 1e-12 &&
              state.to_act == 0,
          "seat 3 calls the short raise");

    CHECK(!raise_legal(&state, &rules, 14.0),
          "seat 0 cannot re-raise over a short all-in");
    CHECK(pe_betting_apply_action(&state, &rules, &call, &state) ==
              PE_BETTING_OK && fabs(state.pot - 67.5) < 1e-12 &&
              state.to_act == 1,
          "seat 0 calls only the extra 14.5");
    CHECK(!raise_legal(&state, &rules, 2.0),
          "seat 1 cannot re-raise over a short all-in");
    /* The BB already holds 12.5 of the 15 target, so it adds 2.5. */
    CHECK(pe_betting_apply_action(&state, &rules, &call, &state) ==
              PE_BETTING_OK && state.round_complete &&
              fabs(state.pot - 70.0) < 1e-12,
          "pot closes at the splash plus 15 chips from each seat, once");
}

static void test_short_all_in_call(void)
{
    pe_betting_rules_t rules;
    pe_betting_state_t state;
    pe_betting_state_t next;
    pe_action_t all_in = action(PE_ACTION_ALL_IN, PE_AMOUNT_NONE, 0.0);

    setup(&state, &rules, 5.0, 100.0);
    state.to_call = 10.0;
    state.current_bet = 10.0;
    state.round_contrib[1] = 10.0;
    state.invested[1] = 10.0;
    state.pot = 10.0;
    state.acted[0] = 1;
    CHECK(pe_betting_state_validate(&state, &rules) == PE_BETTING_OK,
          "short all-in call setup");
    CHECK(pe_betting_action_is_legal(&state, &rules, &all_in) ==
              PE_BETTING_OK,
          "short all-in call is legal after an earlier action");
    CHECK(pe_betting_apply_action(&state, &rules, &all_in, &next) ==
              PE_BETTING_OK && next.all_in[0] &&
              fabs(next.stack[0]) < 1e-12 &&
              fabs(next.round_contrib[0] - 5.0) < 1e-12 &&
              next.to_act == 1,
          "short all-in call commits the remaining stack");
}

int main(void)
{
    test_bet_call_and_round_end();
    test_fold_terminal();
    test_all_in_and_reopen_rule();
    test_short_stack_call_is_not_an_all_in_call();
    test_short_all_in_call();
    test_pot_limit_splash_raises();
    test_pot_limit_splash_short_all_in();
    if (failures)
        fprintf(stderr, "test_pe_betting_state: %d failure(s)\n", failures);
    else
        puts("test_pe_betting_state: generic betting state passed");
    return failures ? 1 : 0;
}
