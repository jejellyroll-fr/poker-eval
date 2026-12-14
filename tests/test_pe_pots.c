#include <poker_eval/solver/pe_pots.h>

#include <math.h>
#include <stdio.h>

static int failures;
#define CHECK(cond, ...) do { if (!(cond)) { fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__); fprintf(stderr, __VA_ARGS__); fputc('\n', stderr); ++failures; } } while (0)

static void test_three_way_side_pots(void)
{
    pe_betting_state_t state = {0};
    pe_pot_slice_t slices[3] = {{0}};
    uint8_t winners[] = {0x01u, 0x02u, 0x06u};
    double awards[3];
    uint8_t count = 0u;
    state.player_count = 3u;
    state.active[0] = state.active[1] = state.active[2] = 1;
    state.invested[0] = 10.0;
    state.invested[1] = 20.0;
    state.invested[2] = 30.0;
    state.pot = 60.0;
    CHECK(pe_pot_slices_build(&state, slices, 3u, &count) == 0 && count == 3u,
          "three-way side pots were not built");
    CHECK(fabs(slices[0].amount - 30.0) < 1e-12 &&
              fabs(slices[1].amount - 20.0) < 1e-12 &&
              fabs(slices[2].amount - 10.0) < 1e-12,
          "unexpected side-pot amounts: %.17g %.17g %.17g", slices[0].amount,
          slices[1].amount, slices[2].amount);
    CHECK(slices[0].eligible_mask == 0x07u && slices[1].eligible_mask == 0x06u &&
              slices[2].eligible_mask == 0x04u,
          "unexpected eligibility masks: %u %u %u", slices[0].eligible_mask,
          slices[1].eligible_mask, slices[2].eligible_mask);
    CHECK(pe_pot_distribute(slices, count, winners, 3u, awards) == 0,
          "side-pot distribution failed");
    CHECK(fabs(awards[0] - 30.0) < 1e-12 && fabs(awards[1] - 20.0) < 1e-12 &&
              fabs(awards[2] - 10.0) < 1e-12,
          "unexpected awards: %.17g %.17g %.17g", awards[0], awards[1],
          awards[2]);
}

static void test_folded_dead_money(void)
{
    pe_betting_state_t state = {0};
    pe_pot_slice_t slices[2] = {{0}};
    uint8_t winners[] = {0x04u, 0x04u};
    double awards[3];
    uint8_t count = 0u;
    state.player_count = 3u;
    state.active[0] = 0;
    state.active[1] = state.active[2] = 1;
    state.invested[0] = 10.0;
    state.invested[1] = 10.0;
    state.invested[2] = 20.0;
    state.pot = 40.0;
    CHECK(pe_pot_slices_build(&state, slices, 2u, &count) == 0 && count == 2u,
          "folded-player side pots were not built");
    CHECK(slices[0].eligible_mask == 0x06u && slices[1].eligible_mask == 0x04u,
          "folded dead money eligibility is wrong");
    CHECK(pe_pot_distribute(slices, count, winners, 3u, awards) == 0 &&
              fabs(awards[2] - 40.0) < 1e-12,
          "folded dead money was not awarded to the live winner");
}

static void test_existing_pot_without_contributions(void)
{
    pe_betting_state_t state = {0};
    pe_pot_slice_t slices[1] = {{0}};
    uint8_t winners[] = {0x02u};
    double awards[3];
    uint8_t count = 0u;
    state.player_count = 3u;
    state.active[0] = state.active[1] = state.active[2] = 1;
    state.pot = 12.0;
    CHECK(pe_pot_slices_build(&state, slices, 1u, &count) == 0 &&
              count == 1u && slices[0].eligible_mask == 0x07u,
          "existing pot was not made eligible for active players");
    CHECK(pe_pot_distribute(slices, count, winners, 3u, awards) == 0 &&
              fabs(awards[1] - 12.0) < 1e-12,
          "existing pot was not distributed to the active winner");
}

static void test_large_distinct_levels(void)
{
    pe_betting_state_t state = {0};
    pe_pot_slice_t slices[2] = {{0}};
    uint8_t count = 0u;
    const double base = 1000000000000.0;

    state.player_count = 2u;
    state.active[0] = state.active[1] = 1;
    state.invested[0] = base;
    state.invested[1] = base + 500.0;
    state.pot = state.invested[0] + state.invested[1];
    CHECK(pe_pot_slices_build(&state, slices, 2u, &count) == 0 &&
              count == 2u,
          "large distinct contribution levels were collapsed");
    CHECK(fabs(slices[0].amount - 2.0 * base) < 1e-3 &&
              fabs(slices[1].amount - 500.0) < 1e-9,
          "large contribution levels produced wrong slices: %.17g %.17g",
          slices[0].amount, slices[1].amount);
}

/* ---- Externally funded splash at a multiway all-in (#586) ---- */

/* Splash 10 on a 2/2/5/5 ladder: main pot 2 chips from each seat plus the
 * splash, and a 6-chip side pot (3 from each deep seat). */
static void test_splash_main_pot_multiway(void)
{
    pe_betting_state_t state = {0};
    pe_pot_slice_t slices[4] = {{0}};
    uint8_t winners[2];
    double awards[4];
    uint8_t count = 0u;
    uint8_t mask;

    state.player_count = 4u;
    for (uint8_t p = 0u; p < 4u; ++p)
        state.active[p] = 1;
    state.invested[0] = 2.0;
    state.invested[1] = 2.0;
    state.invested[2] = 5.0;
    state.invested[3] = 5.0;
    state.pot = 14.0 + 10.0;
    CHECK(pe_pot_slices_build(&state, slices, 4u, &count) == 0 && count == 2u,
          "splash all-in ladder was not built as two slices");
    CHECK(fabs(slices[0].amount - 18.0) < 1e-12 &&
              fabs(slices[1].amount - 6.0) < 1e-12,
          "splash ladder is %.17g and %.17g, want 18 and 6",
          slices[0].amount, slices[1].amount);
    CHECK(slices[0].eligible_mask == 0x0Fu &&
              slices[1].eligible_mask == 0x0Cu,
          "splash eligibility is 0x%x and 0x%x, want 0xf and 0xc",
          slices[0].eligible_mask, slices[1].eligible_mask);

    /* A short seat with the best hand takes the main pot, splash included. */
    winners[0] = 0x02u;
    winners[1] = 0x04u;
    CHECK(pe_pot_distribute(slices, count, winners, 4u, awards) == 0 &&
              fabs(awards[0]) < 1e-12 && fabs(awards[1] - 18.0) < 1e-12 &&
              fabs(awards[2] - 6.0) < 1e-12 && fabs(awards[3]) < 1e-12,
          "short seat paid %g + %g + %g + %g, want 0, 18, 6, 0",
          awards[0], awards[1], awards[2], awards[3]);

    /* Every valid winner choice pays the whole 24 exactly once. */
    for (mask = 1u; mask < 16u; ++mask)
    {
        static const uint8_t side_winners[] = {0x04u, 0x08u, 0x0Cu};
        for (size_t side = 0u;
             side < sizeof(side_winners) / sizeof(side_winners[0]); ++side)
        {
            double total;
            winners[0] = mask;
            winners[1] = side_winners[side];
            CHECK(pe_pot_distribute(slices, count, winners, 4u, awards) == 0,
                  "distribution failed for winners 0x%x and 0x%x",
                  winners[0], winners[1]);
            total = awards[0] + awards[1] + awards[2] + awards[3];
            CHECK(fabs(total - 24.0) < 1e-12,
                  "winners 0x%x/0x%x paid %g, want the whole 24",
                  winners[0], winners[1], total);
        }
    }
}

/* A splash never goes to a folded seat. */
static void test_splash_not_paid_to_folded(void)
{
    pe_betting_state_t state = {0};
    pe_pot_slice_t slices[4] = {{0}};
    uint8_t winners[2] = {0x08u, 0x08u};
    double awards[4];
    uint8_t count = 0u;

    state.player_count = 4u;
    state.active[1] = state.active[2] = state.active[3] = 1;
    state.invested[0] = 2.0; /* folded in the main pot's level */
    state.invested[1] = 2.0;
    state.invested[2] = 5.0;
    state.invested[3] = 5.0;
    state.pot = 14.0 + 10.0;
    CHECK(pe_pot_slices_build(&state, slices, 4u, &count) == 0 && count == 2u,
          "folded splash ladder was not built");
    CHECK(slices[0].eligible_mask == 0x0Eu &&
              fabs(slices[0].amount - 18.0) < 1e-12,
          "folded seat leaked into the splash main pot: 0x%x, %g",
          slices[0].eligible_mask, slices[0].amount);
    CHECK(pe_pot_distribute(slices, count, winners, 4u, awards) == 0 &&
              fabs(awards[0]) < 1e-12 && fabs(awards[3] - 24.0) < 1e-12,
          "folded seat paid %g, live winner paid %g, want 0 and 24",
          awards[0], awards[3]);
}

/* A seat all in from an earlier street invested nothing here.  The carried
 * pot (50 plus a 10 splash) is the main pot it can still win; the 40 each
 * live seat wagered now is a side pot it cannot win. */
static void test_splash_carried_pot_reaches_earlier_all_in(void)
{
    pe_betting_state_t state = {0};
    pe_pot_slice_t slices[3] = {{0}};
    uint8_t winners[2] = {0x01u, 0x02u};
    double awards[3];
    uint8_t count = 0u;

    state.player_count = 3u;
    state.active[0] = state.active[1] = state.active[2] = 1;
    state.all_in[0] = 1;
    state.invested[0] = 0.0;
    state.invested[1] = 40.0;
    state.invested[2] = 40.0;
    state.pot = (50.0 + 10.0) + 80.0;
    CHECK(pe_pot_slices_build(&state, slices, 3u, &count) == 0 && count == 2u,
          "carried splash pot was not split from the side pot");
    CHECK(fabs(slices[0].amount - 60.0) < 1e-12 &&
              slices[0].eligible_mask == 0x07u &&
              fabs(slices[1].amount - 80.0) < 1e-12 &&
              slices[1].eligible_mask == 0x06u,
          "carried pot is %g (0x%x) and %g (0x%x), want 60 (0x7) and 80 (0x6)",
          slices[0].amount, slices[0].eligible_mask, slices[1].amount,
          slices[1].eligible_mask);
    CHECK(pe_pot_distribute(slices, count, winners, 3u, awards) == 0 &&
              fabs(awards[0] - 60.0) < 1e-12 &&
              fabs(awards[1] - 80.0) < 1e-12,
          "earlier all-in seat paid %g, want the 60 main pot", awards[0]);
    CHECK(fabs(awards[0] + awards[1] + awards[2] - 140.0) < 1e-12,
          "carried pot paid %g, want the whole 140",
          awards[0] + awards[1] + awards[2]);
}

/* Two short seats tie for the best hand: the splash main pot splits
 * between them, and the deep seat still takes the side pot it alone
 * contests.  A tie must not hand the carried money to one winner. */
static void test_splash_tied_main_pot(void)
{
    pe_betting_state_t state = {0};
    pe_pot_slice_t slices[4] = {{0}};
    uint8_t winners[2] = {0x03u, 0x08u};
    double awards[4];
    uint8_t count = 0u;

    state.player_count = 4u;
    for (uint8_t p = 0u; p < 4u; ++p)
        state.active[p] = 1;
    state.invested[0] = 2.0;
    state.invested[1] = 2.0;
    state.invested[2] = 5.0;
    state.invested[3] = 5.0;
    state.pot = 14.0 + 10.0;
    CHECK(pe_pot_slices_build(&state, slices, 4u, &count) == 0 && count == 2u,
          "tied splash ladder was not built");
    CHECK(pe_pot_distribute(slices, count, winners, 4u, awards) == 0,
          "tied splash distribution failed");
    CHECK(fabs(awards[0] - 9.0) < 1e-12 && fabs(awards[1] - 9.0) < 1e-12 &&
              fabs(awards[2]) < 1e-12 && fabs(awards[3] - 6.0) < 1e-12,
          "tied main pot paid %g, %g, %g, %g, want 9, 9, 0, 6", awards[0],
          awards[1], awards[2], awards[3]);
}

/* Every live seat matched the lowest level, so the carried 50 joins the
 * level-0 slice and the ladder still needs exactly three slices.  A fourth
 * slice would overflow a caller that passes capacity = player_count. */
static void test_carried_money_capacity(void)
{
    pe_betting_state_t state = {0};
    pe_pot_slice_t slices[3] = {{0}};
    uint8_t winners[3] = {0x07u, 0x06u, 0x04u};
    double awards[3];
    uint8_t count = 0u;

    state.player_count = 3u;
    state.active[0] = state.active[1] = state.active[2] = 1;
    state.invested[0] = 10.0;
    state.invested[1] = 20.0;
    state.invested[2] = 40.0;
    state.pot = 70.0 + 50.0;
    CHECK(pe_pot_slices_build(&state, slices, 3u, &count) == 0 && count == 3u,
          "carried money split the full ladder: count %u, want 3", count);
    CHECK(fabs(slices[0].amount - 80.0) < 1e-12 &&
              slices[0].eligible_mask == 0x07u &&
              fabs(slices[1].amount - 20.0) < 1e-12 &&
              fabs(slices[2].amount - 20.0) < 1e-12,
          "ladder is %g (0x%x), %g, %g, want 80 (0x7), 20, 20",
          slices[0].amount, slices[0].eligible_mask, slices[1].amount,
          slices[2].amount);
    CHECK(pe_pot_distribute(slices, count, winners, 3u, awards) == 0 &&
              fabs(awards[0] + awards[1] + awards[2] - 120.0) < 1e-12,
          "ladder paid %g, want the whole 120",
          awards[0] + awards[1] + awards[2]);
}

int main(void)
{
    test_three_way_side_pots();
    test_folded_dead_money();
    test_existing_pot_without_contributions();
    test_large_distinct_levels();
    test_splash_main_pot_multiway();
    test_splash_not_paid_to_folded();
    test_splash_carried_pot_reaches_earlier_all_in();
    test_splash_tied_main_pot();
    test_carried_money_capacity();
    if (failures)
        return 1;
    puts("test_pe_pots: multiway side-pot construction passed");
    return 0;
}
