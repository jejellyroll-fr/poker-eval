/*
 * test_plo4_flop_call_ev.c - issue #659.
 *
 * Exact PLO4 high flop closing call/fold reference: per-deal and normalized
 * outcome counts, folded-range marginalisation, collision rejection, rake,
 * EV in chips and BB, controls and rejection reasons. The independent Python
 * oracle (research/plo4_flop_call_ev/oracle.py) checks the same fixture and
 * rational goldens in tests/test_plo4_flop_call_ev.py.
 */

#include <poker_eval/solver/pe_plo4_flop_call_ev.h>

#include <math.h>
#include <stdio.h>
#include <string.h>

static int failures;

#define CHECK(condition, ...)                                           \
    do                                                                  \
    {                                                                   \
        if (!(condition))                                               \
        {                                                               \
            fprintf(stderr, "FAIL %s:%d: ", __FILE__, __LINE__);        \
            fprintf(stderr, __VA_ARGS__);                               \
            fputc('\n', stderr);                                        \
            failures++;                                                 \
        }                                                               \
    } while (0)

#define CLOSE(a, b) (fabs((a) - (b)) <= 1e-12)

static mask_t mask_from_text(const char *text)
{
    static const char ranks[] = "23456789TJQKA";
    static const char suits[] = "cdhs";
    mask_t mask = MASK_EMPTY;
    size_t i;

    for (i = 0u; text[i] != '\0' && text[i + 1u] != '\0'; i += 2u)
    {
        const char *rank = strchr(ranks, text[i]);
        const char *suit = strchr(suits, text[i + 1u]);
        CHECK(rank != NULL && suit != NULL, "bad card text %s", text);
        if (rank != NULL && suit != NULL)
            mask = mask_set(mask, (int)(rank - ranks) + 13 * (int)(suit - suits));
    }
    return mask;
}

static mask_t rotate_suits(mask_t mask, int shift)
{
    mask_t result = MASK_EMPTY;
    int card;

    for (card = 0; card < MODERN_DECK_SIZE; ++card)
    {
        if (!mask_is_set(mask, card))
            continue;
        {
            int rank = card % 13;
            int suit = (card / 13 + shift) % 4;
            result = mask_set(result, rank + 13 * suit);
        }
    }
    return result;
}

static const char *const CALL_FOLD[] = {"call", "fold"};
static const char *const FOLD_CALL[] = {"fold", "call"};
static const char *const CALL_FOLD_RAISE[] = {"call", "fold", "raise_to:46.5bb"};

static void base_request(pe_plo4_flop_call_ev_request_t *request)
{
    memset(request, 0, sizeof(*request));
    request->version = PE_PLO4_FLOP_CALL_EV_VERSION_1;
    request->input_mode = PE_PLO4_FLOP_CALL_EV_INPUT_FACTORISED;
    request->conditioning =
        PE_PLO4_FLOP_CALL_EV_CONDITIONING_AT_NODE_POSTERIOR;
    request->payoff = PE_PLO4_FLOP_CALL_EV_PAYOFF_HIGH_ONLY;
    request->live_seat_count = 2u;
    request->actor = 0u;
    request->has_folded_seat = 1u;
    request->further_action = 0u;
    request->board = mask_from_text("Ks9d6d");
    request->dead = MASK_EMPTY;
    request->big_blind = 1.0;
    request->pot = 109.6;
    request->contributions[0] = 26.3;
    request->contributions[1] = 46.5;
    request->contributions[2] = 26.3;
    request->rake_fraction = 0.05;
    request->rake_cap = 1.0;
    request->legal_actions = CALL_FOLD;
    request->legal_action_count = 2u;
}

typedef struct
{
    pe_plo4_flop_call_ev_combo_t btn[1];
    pe_plo4_flop_call_ev_combo_t sb[1];
    pe_plo4_flop_call_ev_combo_t bb[1];
    pe_plo4_flop_call_ev_combo_t folded[3];
    pe_plo4_flop_call_ev_range_t ranges[3];
} ranges_fixture_t;

static void setup_row1(pe_plo4_flop_call_ev_request_t *request,
                       ranges_fixture_t *fixture)
{
    base_request(request);
    memset(fixture, 0, sizeof(*fixture));
    fixture->btn[0].cards = mask_from_text("6c6s7s8c");
    fixture->btn[0].weight = 1.0;
    fixture->sb[0].cards = mask_from_text("KdKhQcJd");
    fixture->sb[0].weight = 1.0;
    fixture->folded[0].cards = mask_from_text("7cJc8sAs");
    fixture->folded[0].weight = 0.5;
    fixture->folded[1].cards = mask_from_text("QdAd5c9c");
    fixture->folded[1].weight = 0.5;
    fixture->ranges[0].combos = fixture->btn;
    fixture->ranges[0].count = 1u;
    fixture->ranges[1].combos = fixture->sb;
    fixture->ranges[1].count = 1u;
    fixture->ranges[2].combos = fixture->folded;
    fixture->ranges[2].count = 2u;
    request->ranges = fixture->ranges;
}

static void setup_row2(pe_plo4_flop_call_ev_request_t *request,
                       ranges_fixture_t *fixture)
{
    setup_row1(request, fixture);
    fixture->folded[0].cards = mask_from_text("QdAd9cJc");
    fixture->folded[1].cards = mask_from_text("5c7c8sAs");
}

static void setup_three_live(pe_plo4_flop_call_ev_request_t *request,
                             ranges_fixture_t *fixture)
{
    base_request(request);
    memset(fixture, 0, sizeof(*fixture));
    fixture->btn[0].cards = mask_from_text("6c6s7s8c");
    fixture->btn[0].weight = 1.0;
    fixture->sb[0].cards = mask_from_text("KdKhQcJd");
    fixture->sb[0].weight = 1.0;
    fixture->bb[0].cards = mask_from_text("7cJc8sAs");
    fixture->bb[0].weight = 1.0;
    fixture->ranges[0].combos = fixture->btn;
    fixture->ranges[0].count = 1u;
    fixture->ranges[1].combos = fixture->sb;
    fixture->ranges[1].count = 1u;
    fixture->ranges[2].combos = fixture->bb;
    fixture->ranges[2].count = 1u;
    request->live_seat_count = 3u;
    request->has_folded_seat = 0u;
    request->pot = 129.8;
    request->contributions[0] = 26.3;
    request->contributions[1] = 46.5;
    request->contributions[2] = 46.5;
    request->ranges = fixture->ranges;
}

static void check_row1_result(const pe_plo4_flop_call_ev_result_t *result)
{
    CHECK(result->status == PE_PLO4_FLOP_CALL_EV_OK, "row1 status");
    CHECK(result->conditioning ==
              PE_PLO4_FLOP_CALL_EV_CONDITIONING_AT_NODE_POSTERIOR,
          "row1 conditioning recorded");
    CHECK(result->payoff == PE_PLO4_FLOP_CALL_EV_PAYOFF_HIGH_ONLY,
          "row1 payoff recorded");
    CHECK(result->ev_kind == PE_STRATEGY_EV_CONDITIONAL_ACTION,
          "row1 EV kind is conditional action");
    CHECK(result->actor == 0u && result->live_seat_count == 2u &&
              result->has_folded_seat == 1u,
          "row1 actor/seats recorded");
    CHECK(result->folded_seat_index == 2u, "row1 folded seat index");
    CHECK(result->board == mask_from_text("Ks9d6d"), "row1 board recorded");
    CHECK(result->dead == MASK_EMPTY, "row1 dead cards recorded");
    CHECK(CLOSE(result->big_blind, 1.0) && CLOSE(result->pot, 109.6) &&
              CLOSE(result->contributions[0], 26.3) &&
              CLOSE(result->contributions[1], 46.5) &&
              CLOSE(result->contributions[2], 26.3),
          "row1 units, pot and contributions recorded");
    CHECK(result->actions.count == 2u &&
              strcmp(result->actions.descriptors[0], "call") == 0 &&
              strcmp(result->actions.descriptors[1], "fold") == 0,
          "row1 canonical legal actions recorded");
    CHECK(CLOSE(result->rake_fraction, 0.05) && CLOSE(result->rake_cap, 1.0),
          "row1 rake inputs recorded");
    CHECK(result->legal_joint_deals == 2u, "row1 legal joint deals");
    CHECK(result->boards_per_deal == 666u, "row1 boards per deal");
    CHECK(result->boards_enumerated == 1332u, "row1 boards enumerated");
    CHECK(result->coverage_complete == 1u, "row1 coverage complete");
    CHECK(CLOSE(result->compatible_mass, 1.0), "row1 compatible mass");
    CHECK(result->deal_result_count == 2u, "row1 per-deal results");
    CHECK(result->deal_results[0].outcome_counts[1] == 102u &&
              result->deal_results[0].outcome_counts[2] == 564u &&
              result->deal_results[0].boards == 666u,
          "row1 deal 0 exact counts");
    CHECK(result->deal_results[1].outcome_counts[1] == 106u &&
              result->deal_results[1].outcome_counts[2] == 560u &&
              result->deal_results[1].boards == 666u,
          "row1 deal 1 exact counts");
    CHECK(CLOSE(result->actor_equity, 52.0 / 333.0), "row1 BTN equity");
    CHECK(CLOSE(result->seat_equity[0], 52.0 / 333.0) &&
              CLOSE(result->seat_equity[1], 281.0 / 333.0),
          "row1 seat equities");
    CHECK(CLOSE(result->call_price, 20.2), "row1 call price");
    CHECK(CLOSE(result->gross_pot_after_call, 129.8), "row1 gross pot");
    CHECK(CLOSE(result->rake_applied, 1.0), "row1 capped rake");
    CHECK(CLOSE(result->net_pot_after_call, 128.8), "row1 net pot");
    CHECK(CLOSE(result->break_even_equity, 101.0 / 644.0),
          "row1 break-even equity");
    CHECK(CLOSE(result->call_ev_chips, -29.0 / 333.0), "row1 EV chips");
    CHECK(CLOSE(result->call_ev_bb, -29.0 / 333.0), "row1 EV BB");
    CHECK(CLOSE(result->conditional_action_ev_chips[0], -29.0 / 333.0) &&
              CLOSE(result->conditional_action_ev_chips[1], 0.0),
          "row1 aligned action EV chips");
    CHECK(CLOSE(result->conditional_action_ev_bb[0], -29.0 / 333.0) &&
              CLOSE(result->conditional_action_ev_bb[1], 0.0),
          "row1 aligned action EV BB");
}

static void test_reference_scenarios(void)
{
    pe_plo4_flop_call_ev_request_t request;
    pe_plo4_flop_call_ev_result_t result;
    ranges_fixture_t fixture;
    pe_plo4_flop_call_ev_status_t status;

    /* Folded BB row 1: -29/333 BB. */
    setup_row1(&request, &fixture);
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK, "row1 evaluates");
    CHECK(result.input_mode == PE_PLO4_FLOP_CALL_EV_INPUT_FACTORISED,
          "row1 factorised mode recorded");
    check_row1_result(&result);

    /* Folded BB row 2: +338/1665 BB, same per-card marginals. */
    setup_row2(&request, &fixture);
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK, "row2 evaluates");
    CHECK(CLOSE(result.actor_equity, 211.0 / 1332.0), "row2 BTN equity");
    CHECK(CLOSE(result.seat_equity[0], 211.0 / 1332.0) &&
              CLOSE(result.seat_equity[1], 1121.0 / 1332.0),
          "row2 seat equities");
    CHECK(result.deal_results[0].outcome_counts[1] == 124u &&
              result.deal_results[0].outcome_counts[2] == 542u &&
              result.deal_results[1].outcome_counts[1] == 87u &&
              result.deal_results[1].outcome_counts[2] == 579u,
          "row2 exact per-deal counts");
    CHECK(CLOSE(result.call_ev_bb, 338.0 / 1665.0), "row2 EV BB");
    CHECK(result.call_ev_bb > 0.0, "row2 call is profitable");

    /* Three live seats: BB calls, BTN share 29/333. */
    setup_three_live(&request, &fixture);
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK, "three live evaluates");
    CHECK(result.legal_joint_deals == 1u &&
              result.boards_per_deal == 666u &&
              result.boards_enumerated == 666u,
          "three live enumeration coverage");
    CHECK(result.deal_results[0].outcome_counts[1] == 35u &&
              result.deal_results[0].outcome_counts[2] == 559u &&
              result.deal_results[0].outcome_counts[3] == 0u &&
              result.deal_results[0].outcome_counts[4] == 26u &&
              result.deal_results[0].outcome_counts[5] == 46u,
          "three live exact outcome counts");
    CHECK(CLOSE(result.seat_equity[0], 29.0 / 333.0) &&
              CLOSE(result.seat_equity[1], 559.0 / 666.0) &&
              CLOSE(result.seat_equity[2], 49.0 / 666.0),
          "three live seat equities");
    CHECK(CLOSE(result.seat_equity[0] + result.seat_equity[1] +
                    result.seat_equity[2],
                1.0),
          "three live seat conservation");
    CHECK(CLOSE(result.call_price, 20.2) &&
              CLOSE(result.gross_pot_after_call, 150.0) &&
              CLOSE(result.rake_applied, 1.0) &&
              CLOSE(result.net_pot_after_call, 149.0),
          "three live price and rake");
    CHECK(CLOSE(result.call_ev_chips, -12028.0 / 1665.0),
          "three live EV");

    /* Two active pockets only: C(41,2)=820, 131 wins, 0 ties. */
    setup_row1(&request, &fixture);
    request.has_folded_seat = 0u;
    request.pot = 83.3;
    request.contributions[0] = 26.3;
    request.contributions[1] = 46.5;
    fixture.ranges[0].count = 1u;
    fixture.ranges[1].count = 1u;
    request.ranges = fixture.ranges;
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK, "two live control evaluates");
    CHECK(result.boards_per_deal == 820u &&
              result.boards_enumerated == 820u,
          "two live control uses C(41,2)=820");
    CHECK(result.deal_results[0].outcome_counts[1] == 131u &&
              result.deal_results[0].outcome_counts[2] == 689u,
          "two live control counts 131 wins and 0 ties");
    CHECK(CLOSE(result.actor_equity, 131.0 / 820.0),
          "two live control equity");
    CHECK(CLOSE(result.call_ev_bb, -153.0 / 40.0),
          "two live control EV");
}

static void test_joint_deals_and_weights(void)
{
    pe_plo4_flop_call_ev_request_t request;
    pe_plo4_flop_call_ev_result_t result;
    ranges_fixture_t fixture;
    pe_plo4_flop_call_ev_joint_deal_t joints[2];
    pe_plo4_flop_call_ev_status_t status;
    size_t i;

    /* Explicit weighted joint deals reproduce the factorised row 1. */
    setup_row1(&request, &fixture);
    memset(joints, 0, sizeof(joints));
    for (i = 0u; i < 2u; ++i)
    {
        joints[i].live_cards[0] = mask_from_text("6c6s7s8c");
        joints[i].live_cards[1] = mask_from_text("KdKhQcJd");
        joints[i].folded_cards = i == 0u ? mask_from_text("7cJc8sAs")
                                         : mask_from_text("QdAd5c9c");
        joints[i].weight = 0.5;
    }
    request.input_mode = PE_PLO4_FLOP_CALL_EV_INPUT_JOINT_DEALS;
    request.joint_deals = joints;
    request.joint_deal_count = 2u;
    request.ranges = NULL;
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK, "explicit joint deals evaluate");
    CHECK(result.input_mode == PE_PLO4_FLOP_CALL_EV_INPUT_JOINT_DEALS,
          "explicit joint deals mode recorded");
    check_row1_result(&result);

    /* A joint deal with colliding known hands is rejected. */
    joints[1].live_cards[1] = mask_from_text("6cKhQcJd");
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_ERR_RANGE_CONFLICT,
          "colliding joint deal rejected");

    /* A folded combo sharing a card with a live hand is skipped before the
     * single global normalisation. */
    setup_row1(&request, &fixture);
    fixture.folded[2].cards = mask_from_text("6c2c3d4h");
    fixture.folded[2].weight = 1.0;
    fixture.folded[0].weight = 1.0;
    fixture.folded[1].weight = 1.0;
    fixture.ranges[2].count = 3u;
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK, "blocked folded combo evaluates");
    CHECK(result.legal_joint_deals == 2u, "blocked combo not a legal deal");
    CHECK(CLOSE(result.compatible_mass, 2.0), "legal mass after collision");
    CHECK(CLOSE(result.actor_equity, 52.0 / 333.0) &&
              CLOSE(result.call_ev_bb, -29.0 / 333.0),
          "blocked combo preserves normalised result");

    /* Rescaling every weight preserves the normalised answer. */
    setup_row1(&request, &fixture);
    fixture.btn[0].weight = 2.0;
    fixture.sb[0].weight = 2.0;
    fixture.folded[0].weight = 1.0;
    fixture.folded[1].weight = 1.0;
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK, "rescaled weights evaluate");
    CHECK(CLOSE(result.compatible_mass, 8.0), "rescaled compatible mass");
    CHECK(CLOSE(result.actor_equity, 52.0 / 333.0) &&
              CLOSE(result.call_ev_bb, -29.0 / 333.0),
          "rescaled weights preserve normalised EV");

    /* Zero weight combos are disabled, not counted in the support. */
    setup_row1(&request, &fixture);
    fixture.folded[2].cards = mask_from_text("2c3c4d5d");
    fixture.folded[2].weight = 0.0;
    fixture.ranges[2].count = 3u;
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK &&
              result.legal_joint_deals == 2u &&
              CLOSE(result.compatible_mass, 1.0),
          "zero-weight combo disabled");
}

static void test_controls_and_permutations(void)
{
    pe_plo4_flop_call_ev_request_t request;
    pe_plo4_flop_call_ev_result_t result;
    ranges_fixture_t fixture;
    pe_plo4_flop_call_ev_status_t status;
    double old_seat1;
    double old_seat2;

    /* Known dead card: C(36,2)=630 boards, exact counts and equity. */
    setup_row1(&request, &fixture);
    request.dead = mask_from_text("2s");
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK, "known dead control evaluates");
    CHECK(result.boards_per_deal == 630u &&
              result.boards_enumerated == 1260u &&
              result.deal_results[0].outcome_counts[1] == 93u &&
              result.deal_results[0].outcome_counts[2] == 537u &&
              result.deal_results[1].outcome_counts[1] == 96u &&
              result.deal_results[1].outcome_counts[2] == 534u,
          "known dead control exact counts");
    CHECK(CLOSE(result.actor_equity, 3.0 / 20.0) &&
              CLOSE(result.call_ev_bb, -22.0 / 25.0),
          "known dead control equity and EV");

    /* Suit relabelling preserves the result. */
    setup_row1(&request, &fixture);
    request.board = rotate_suits(request.board, 1);
    fixture.btn[0].cards = rotate_suits(fixture.btn[0].cards, 1);
    fixture.sb[0].cards = rotate_suits(fixture.sb[0].cards, 1);
    fixture.folded[0].cards = rotate_suits(fixture.folded[0].cards, 1);
    fixture.folded[1].cards = rotate_suits(fixture.folded[1].cards, 1);
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK, "suit rotation evaluates");
    CHECK(CLOSE(result.actor_equity, 52.0 / 333.0) &&
              CLOSE(result.call_ev_bb, -29.0 / 333.0) &&
              result.deal_results[0].outcome_counts[1] == 102u,
          "suit rotation preserves counts and EV");

    /* Board card order and hand card order are masks, so they do not matter. */
    setup_row1(&request, &fixture);
    request.board = mask_from_text("6dKs9d");
    fixture.btn[0].cards = mask_from_text("8c7s6s6c");
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK &&
              CLOSE(result.actor_equity, 52.0 / 333.0),
          "ordered vs unordered card text preserves result");

    /* Seat permutation of the two non-actor live seats. */
    setup_three_live(&request, &fixture);
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK, "three live pre-permutation");
    old_seat1 = result.seat_equity[1];
    old_seat2 = result.seat_equity[2];
    {
        pe_plo4_flop_call_ev_combo_t swap[1];
        swap[0] = fixture.sb[0];
        fixture.sb[0] = fixture.bb[0];
        fixture.bb[0] = swap[0];
    }
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK, "seat permutation evaluates");
    CHECK(CLOSE(result.actor_equity, 29.0 / 333.0) &&
              CLOSE(result.seat_equity[1], old_seat2) &&
              CLOSE(result.seat_equity[2], old_seat1),
          "seat permutation swaps opponent equities");
    CHECK(result.deal_results[0].outcome_counts[1] == 35u &&
              result.deal_results[0].outcome_counts[2] == 26u &&
              result.deal_results[0].outcome_counts[3] == 46u &&
              result.deal_results[0].outcome_counts[4] == 559u,
          "seat permutation moves winner masks");

    /* One unknown card left: no two-card board exists, so abstain safely. */
    setup_row1(&request, &fixture);
    fixture.ranges[2].count = 1u;
    {
        uint64_t all_cards = (UINT64_C(1) << MODERN_DECK_SIZE) - 1u;
        mask_t used = request.board | fixture.btn[0].cards |
                      fixture.sb[0].cards | fixture.folded[0].cards;
        request.dead = (all_cards ^ used) & ~mask_set(MASK_EMPTY, 51);
    }
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE,
          "one remaining card abstains");
}

static void check_rejected(const char *label,
                           const pe_plo4_flop_call_ev_request_t *request,
                           pe_plo4_flop_call_ev_status_t expected)
{
    pe_plo4_flop_call_ev_result_t result;
    pe_plo4_flop_call_ev_status_t status =
        pe_plo4_flop_call_ev_evaluate(request, &result);

    CHECK(status == expected, "%s: status %d, expected %d", label,
          (int)status, (int)expected);
    CHECK(result.status == (uint32_t)expected, "%s: result status", label);
    CHECK(strcmp(pe_plo4_flop_call_ev_status_reason(expected),
                 pe_plo4_flop_call_ev_status_reason(status)) == 0,
          "%s: reason text", label);
    CHECK(result.legal_joint_deals == 0u && result.actor_equity == 0.0,
          "%s: rejected result must be empty", label);
}

static void set_hash(char out[PE_STRATEGY_CONTEXT_HASH_BYTES], unsigned value)
{
    (void)snprintf(out, PE_STRATEGY_CONTEXT_HASH_BYTES, "sha256:%064x", value);
}

static void make_context(pe_strategy_context_v1_t *context, mask_t board,
                         unsigned actor)
{
    memset(context, 0, sizeof(*context));
    context->version = PE_STRATEGY_CONTEXT_VERSION_1;
    context->game_id = 1u;
    context->variant_id = 1u;
    context->deck_card_count = 52u;
    context->street_id = 2u;
    context->acting_seat = actor;
    context->seat_count = 3u;
    context->board_card_count = 3u;
    context->board_mask = board;
    context->legal_action_count = 2u;
    set_hash(context->decision_context_hash, 1u);
    set_hash(context->canonical_game_hash, 2u);
    set_hash(context->game_tree_hash, 3u);
    set_hash(context->frozen_policy_hash, 4u);
    set_hash(context->ordered_history_hash, 5u);
    set_hash(context->seat_state_hash, 6u);
    set_hash(context->pot_commitments_stacks_hash, 7u);
    set_hash(context->rules_hash, 8u);
    set_hash(context->payoff_hash, 9u);
    set_hash(context->rake_hash, 10u);
    set_hash(context->antes_hash, 11u);
    set_hash(context->legal_actions_hash, 12u);
    set_hash(context->range_provenance_hash, 13u);
    set_hash(context->chance_provenance_hash, 14u);
}

static void test_rejections(void)
{
    pe_plo4_flop_call_ev_request_t request;
    pe_plo4_flop_call_ev_result_t result;
    ranges_fixture_t fixture;
    pe_strategy_context_v1_t context;
    pe_plo4_flop_call_ev_status_t status;

    setup_row1(&request, &fixture);
    request.payoff = PE_PLO4_FLOP_CALL_EV_PAYOFF_UNKNOWN;
    check_rejected("unknown payoff", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_UNKNOWN_PAYOFF);

    setup_row1(&request, &fixture);
    request.conditioning = PE_PLO4_FLOP_CALL_EV_CONDITIONING_UNKNOWN;
    check_rejected("unknown conditioning", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_UNKNOWN_CONDITIONING);

    setup_row1(&request, &fixture);
    request.further_action = 1u;
    check_rejected("further action flag", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_FURTHER_ACTION);

    setup_row1(&request, &fixture);
    request.legal_actions = CALL_FOLD_RAISE;
    request.legal_action_count = 3u;
    check_rejected("extra legal action", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_FURTHER_ACTION);

    setup_row1(&request, &fixture);
    request.legal_actions = (const char *const[]){"fold"};
    request.legal_action_count = 1u;
    check_rejected("missing call action", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_FURTHER_ACTION);

    setup_three_live(&request, &fixture);
    request.contributions[2] = 40.0;
    request.pot = 123.3;
    check_rejected("side pot", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_SIDE_POT);

    setup_row1(&request, &fixture);
    request.contributions[2] = 50.0;
    request.pot = 133.3;
    check_rejected("folded excess contribution", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_SIDE_POT);

    setup_row1(&request, &fixture);
    fixture.folded[0].weight = -0.5;
    check_rejected("negative weight", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_NEGATIVE_WEIGHT);

    setup_row1(&request, &fixture);
    fixture.folded[0].weight = NAN;
    check_rejected("NaN weight", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_NON_FINITE_WEIGHT);

    setup_row1(&request, &fixture);
    fixture.folded[0].weight = INFINITY;
    check_rejected("infinite weight", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_NON_FINITE_WEIGHT);

    setup_row1(&request, &fixture);
    fixture.folded[0].weight = 0.0;
    fixture.folded[1].weight = 0.0;
    check_rejected("zero mass from weights", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_ZERO_MASS);

    setup_row1(&request, &fixture);
    fixture.folded[0].cards = mask_from_text("6c2c3d4h");
    fixture.folded[1].cards = mask_from_text("6s2d3c4d");
    check_rejected("zero compatible mass", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_ZERO_MASS);

    setup_row1(&request, &fixture);
    fixture.folded[0].cards = mask_from_text("Ks7c8sAs");
    check_rejected("range board conflict", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_RANGE_CONFLICT);

    setup_row1(&request, &fixture);
    request.dead = mask_from_text("2s");
    fixture.folded[0].cards = mask_from_text("2s7c8sAs");
    check_rejected("range dead conflict", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_RANGE_CONFLICT);

    setup_row1(&request, &fixture);
    request.dead = mask_from_text("Ks");
    check_rejected("dead board conflict", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_KNOWN_CONFLICT);

    setup_row1(&request, &fixture);
    request.board = mask_from_text("Ks9d");
    check_rejected("two-card board", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_INVALID_BOARD);

    setup_row1(&request, &fixture);
    request.board = mask_from_text("Ks9d6d2c");
    check_rejected("four-card board", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_INVALID_BOARD);

    setup_row1(&request, &fixture);
    request.pot = 50.0;
    check_rejected("pot below contributions", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE);

    setup_row1(&request, &fixture);
    request.contributions[0] = 46.5;
    check_rejected("zero call price", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_INCONSISTENT_STATE);

    setup_row1(&request, &fixture);
    request.version = 0u;
    check_rejected("bad version", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT);

    setup_row1(&request, &fixture);
    request.live_seat_count = 1u;
    check_rejected("one live seat", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT);

    /* The canonical action vocabulary accepts reversed input order. */
    setup_row1(&request, &fixture);
    request.legal_actions = FOLD_CALL;
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK &&
              strcmp(result.actions.descriptors[0], "call") == 0 &&
              strcmp(result.actions.descriptors[1], "fold") == 0 &&
              CLOSE(result.conditional_action_ev_bb[0], -29.0 / 333.0) &&
              CLOSE(result.conditional_action_ev_bb[1], 0.0),
          "reversed legal action order canonicalised");

    /* Explicit control conditioning remains visibly labelled. */
    setup_row1(&request, &fixture);
    request.conditioning =
        PE_PLO4_FLOP_CALL_EV_CONDITIONING_EXPLICIT_UNIFORM_CONTROL;
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK &&
              result.conditioning ==
                  PE_PLO4_FLOP_CALL_EV_CONDITIONING_EXPLICIT_UNIFORM_CONTROL,
          "explicit uniform control is visibly labelled");

    /* Optional #455 context is validated and copied. */
    setup_row1(&request, &fixture);
    make_context(&context, request.board, request.actor);
    request.context = &context;
    status = pe_plo4_flop_call_ev_evaluate(&request, &result);
    CHECK(status == PE_PLO4_FLOP_CALL_EV_OK && result.context_present == 1u &&
              result.context.board_mask == request.board &&
              result.context.acting_seat == request.actor,
          "complete compatible context is copied");
    context.acting_seat = 1u;
    check_rejected("mismatched context actor", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT);
    make_context(&context, request.board, request.actor);
    context.frozen_policy_hash[0] = '\0';
    check_rejected("incomplete context", &request,
                   PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT);

    setup_row1(&request, &fixture);
    CHECK(pe_plo4_flop_call_ev_evaluate(NULL, &result) ==
              PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT,
          "NULL request rejected");
    CHECK(pe_plo4_flop_call_ev_evaluate(&request, NULL) ==
              PE_PLO4_FLOP_CALL_EV_ERR_INVALID_ARGUMENT,
          "NULL result rejected");
}

int main(void)
{
    test_reference_scenarios();
    test_joint_deals_and_weights();
    test_controls_and_permutations();
    test_rejections();
    if (failures != 0)
    {
        fprintf(stderr, "test_plo4_flop_call_ev: %d failure(s)\n", failures);
        return 1;
    }
    puts("test_plo4_flop_call_ev: exact folded-range call EV matches goldens");
    return 0;
}
