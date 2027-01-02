#include <poker_eval/solver/pe_multiboard_multiway.h>
#include <poker_eval/solver/pe_external_best_response.h>
#include <poker_eval/solver/pe_storage.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed %d: %s\n", __LINE__, #x); return 1; } } while (0)
typedef struct { size_t deal; unsigned folded; int64_t contributions[6]; double awards[6]; } payoff_row_t;
#include "multiboard_multiway_fixture.h"
typedef struct { const payoff_row_t *rows; size_t count; int players; } fixture_t;

static int settle(size_t deal, const int64_t *contributions, uint32_t folded,
                  double *awards, void *user)
{
    fixture_t *f = user;
    for (size_t i = 0; i < f->count; ++i) {
        const payoff_row_t *r = &f->rows[i];
        if (r->deal == deal && r->folded == folded &&
            !memcmp(r->contributions, contributions, (size_t)f->players * sizeof(*contributions))) {
            memcpy(awards, r->awards, (size_t)f->players * sizeof(*awards));
            return 0;
        }
    }
    return -1;
}
static double invalid_policy(int p, uint8_t t, uint64_t h, void *u)
{ (void)p; (void)t; (void)h; (void)u; return NAN; }
static double quarter_policy(int p, uint8_t t, uint64_t h, void *u)
{ (void)p; (void)t; (void)h; (void)u; return 0.25; }

static int count_settlements(size_t deal, const int64_t *contributions, uint32_t folded,
                             double *awards, void *user)
{
    unsigned *calls=user;
    if (deal>=64 || folded || ++calls[deal]!=1) return -1;
    awards[0]=(double)(contributions[0]+contributions[1]+contributions[2]);
    return 0;
}

static int check_single_settlement(void)
{
    pe_mb_multi_rules_t rules={3,0,2,{2,2,2},0,PE_MB_MULTI_NL};
    pe_mb_multi_deal_t deals[64]={0};
    unsigned calls[64]={0};
    for (int d=0;d<64;++d) deals[d].weight=1;
    pe_mb_multi_context_t *ctx=pe_mb_multi_create(&rules,deals,64,count_settlements,calls,NULL,NULL);
    CHECK(ctx);
    for (int d=0;d<64;++d) CHECK(calls[d]==1);
    pe_mb_multi_destroy(ctx);
    return 0;
}

static int check_ranked_settlement(void)
{
    pe_mb_multi_rules_t rules = {3, 0, 2, {12, 7, 12}, 0, PE_MB_MULTI_NL};
    pe_mb_multi_deal_t deals[2] = {{{0, 0, 0}, 1}, {{0, 0, 0}, 2}};
    pe_mb_multi_ranks_t ranks[2] = {0};
    ranks[0].high[0][0] = 5; ranks[0].high[0][1] = 4; ranks[0].high[0][2] = 1;
    ranks[0].high[1][0] = 1; ranks[0].high[1][1] = 4; ranks[0].high[1][2] = 5;
    ranks[0].low_qualified[0] = 4; ranks[0].low[0][2] = 1;
    ranks[0].low_qualified[1] = 2; ranks[0].low[1][1] = 1;
    ranks[1] = ranks[0];
    ranks[1].high[0][0] = 1; ranks[1].high[0][2] = 5;
    ranks[1].high[1][0] = 5; ranks[1].high[1][2] = 1;
    CHECK(!pe_mb_multi_create_ranked(&rules, deals, ranks, 2, 1, 1, NULL, NULL));
    CHECK(!pe_mb_multi_create_ranked(&rules, deals, ranks, 2, 2, 0, NULL, NULL));
    ranks[1].low_qualified[0] = 8;
    CHECK(!pe_mb_multi_create_ranked(&rules, deals, ranks, 2, 2, 1, NULL, NULL));
    ranks[1].low_qualified[0] = 4;
    pe_mb_multi_context_t *ctx = pe_mb_multi_create_ranked(&rules, deals, ranks, 2, 2, 1, NULL, NULL);
    CHECK(ctx);
    /* The caller can release or modify the rank data after creation. */
    memset(ranks, 0, sizeof(ranks));
    const pe_external_game_t *g = pe_mb_multi_game(ctx);
    for (int outcome = 0; outcome < 3; ++outcome) {
        const void *s = g->apply_chance(g->root, outcome, g->user);
        CHECK(g->acting_player(s, g->user) == 1);
        s = g->apply_action(s, 0, g->user); /* Seat 1 checks. */
        CHECK(g->acting_player(s, g->user) == 2);
        s = g->apply_action(s, 1, g->user); /* Seat 2 jams. */
        s = g->apply_action(s, 1, g->user); /* Seat 0 calls. */
        s = g->apply_action(s, 1, g->user); /* Seat 1 calls short. */
        CHECK(g->is_terminal(s, g->user));
        /* Main pot 21 and side pot 10. The first deal awards 9, 5, 17.
           The second awards 10, 5, 16. */
        CHECK(fabs(g->terminal_value(s, 0, g->user) - (outcome == 0 ? -3 : -2)) < 1e-12);
        CHECK(fabs(g->terminal_value(s, 1, g->user) + 2) < 1e-12);
        CHECK(fabs(g->terminal_value(s, 2, g->user) - (outcome == 0 ? 5 : 4)) < 1e-12);
    }
    pe_mb_multi_destroy(ctx);
    return 0;
}

static int check_weighted_settlement(void)
{
    pe_mb_multi_rules_t rules = {3, 0, 2, {12, 7, 12}, 0, PE_MB_MULTI_NL};
    pe_mb_multi_deal_t deal = {{0, 0, 0}, 1};
    pe_mb_multi_ranks_t ranks = {0};
    pe_mb_board_weights_t weights[2] = {{{3, 1, 0, 0}}, {{0, 1, 0, 0}}};
    ranks.high[0][0] = 5; ranks.high[0][1] = 4; ranks.high[0][2] = 1;
    ranks.high[1][0] = 1; ranks.high[1][1] = 4; ranks.high[1][2] = 5;
    CHECK(!pe_mb_multi_create_ranked_weighted(&rules, &deal, &ranks, 1, 2, 0,
                                               weights, 1, NULL, NULL));
    weights[1].board[2] = 1;
    CHECK(!pe_mb_multi_create_ranked_weighted(&rules, &deal, &ranks, 1, 2, 0,
                                               weights, 2, NULL, NULL));
    weights[1].board[2] = 0;
    pe_mb_multi_context_t *ctx = pe_mb_multi_create_ranked_weighted(
        &rules, &deal, &ranks, 1, 2, 0, weights, 2, NULL, NULL);
    CHECK(ctx);
    memset(weights, 0, sizeof(weights));
    const pe_external_game_t *g = pe_mb_multi_game(ctx);
    const void *s = g->apply_chance(g->root, 0, g->user);
    s = g->apply_action(s, 0, g->user);
    for (int i = 0; i < 3; ++i) s = g->apply_action(s, 1, g->user);
    CHECK(g->is_terminal(s, g->user));
    /* Main pot 21 splits 16/5; side pot 10 goes entirely to seat 2. */
    CHECK(fabs(g->terminal_value(s, 0, g->user) - 4) < 1e-12);
    CHECK(fabs(g->terminal_value(s, 1, g->user) + 7) < 1e-12);
    CHECK(fabs(g->terminal_value(s, 2, g->user) - 3) < 1e-12);
    pe_mb_multi_destroy(ctx);
    return 0;
}

/* A simple independent settlement for rule-boundary tests. Each contribution
   layer goes to the first eligible seat, or back to its sole contributor. */
static int layer_settle(size_t deal, const int64_t *c, uint32_t folded, double *awards, void *user)
{
    int n = *(const int *)user;
    int64_t previous = 0;
    (void)deal;
    for (int p = 0; p < n; ++p) awards[p] = 0;
    for (;;) {
        int64_t level = INT64_MAX;
        int count = 0, winner = -1;
        for (int p = 0; p < n; ++p) if (c[p] > previous && c[p] < level) level = c[p];
        if (level == INT64_MAX) break;
        for (int p = 0; p < n; ++p) if (c[p] >= level) {
            ++count;
            if (!(folded & (1u << p)) && winner < 0) winner = p;
        }
        if (winner < 0) return -1;
        awards[winner] += (double)((level - previous) * count);
        previous = level;
    }
    return 0;
}
static int check_rules(void)
{
    int n = 3;
    pe_mb_multi_deal_t deal = {{0}, 1};
    pe_mb_multi_rules_t r = {3, 0, 1, {100, 100, 100}, 0, PE_MB_MULTI_PL};
    pe_mb_multi_context_t *ctx = pe_mb_multi_create(&r, &deal, 1, layer_settle, &n, quarter_policy, NULL);
    CHECK(ctx);
    const pe_external_game_t *g = pe_mb_multi_game(ctx);
    const void *root = g->apply_chance(g->root, 0, g->user);
    CHECK(g->action_count(root, g->user) == 1);
    CHECK(g->apply_action(root, 1, g->user) == NULL);
    pe_mb_multi_destroy(ctx);
    r.limit = PE_MB_MULTI_FL; r.fixed_raise = 2;
    ctx = pe_mb_multi_create(&r, &deal, 1, layer_settle, &n, quarter_policy, NULL);
    CHECK(ctx); g = pe_mb_multi_game(ctx); root = g->apply_chance(g->root, 0, g->user);
    CHECK(g->action_count(root, g->user) == 1);
    pe_mb_multi_destroy(ctx);
    r.limit = PE_MB_MULTI_NL; r.fixed_raise = 0;
    r.stacks[0] = 2; r.stacks[1] = 4; r.stacks[2] = 10;
    ctx = pe_mb_multi_create(&r, &deal, 1, layer_settle, &n, quarter_policy, NULL);
    CHECK(ctx); g = pe_mb_multi_game(ctx); root = g->apply_chance(g->root, 0, g->user);
    CHECK(g->acting_player(root, g->user) == 1);
    CHECK(fabs(g->action_probability(root, g->infoset_key(root, g->user), 1, g->user) - 0.25) < 1e-12);
    const void *facing = g->apply_action(root, 1, g->user);
    CHECK(g->acting_player(facing, g->user) == 2);
    const void *short_call = g->apply_action(facing, 1, g->user);
    CHECK(g->acting_player(short_call, g->user) == 0);
    const void *end = g->apply_action(short_call, 1, g->user);
    CHECK(g->is_terminal(end, g->user));
    double sum = 0;
    for (int p = 0; p < n; ++p) sum += g->terminal_value(end, p, g->user);
    CHECK(fabs(sum) < 1e-12);
    pe_mb_multi_destroy(ctx);
    deal.weight = PE_MB_MULTI_MAX_WEIGHT + 1u;
    CHECK(!pe_mb_multi_create(&r, &deal, 1, layer_settle, &n, NULL, NULL));
    return 0;
}
static int check_fixture(pe_mb_multi_rules_t rules, const pe_mb_multi_deal_t *deals,
                         size_t count, fixture_t *f, const double *ev, const double *gaps)
{
    pe_mb_multi_context_t *ctx = pe_mb_multi_create(&rules, deals, count, settle, f, NULL, NULL);
    CHECK(ctx);
    const pe_external_game_t *game = pe_mb_multi_game(ctx);
    pe_external_br_config_t config = pe_external_br_config_default();
    config.max_br_nodes = 1000000;
    for (int p = 0; p < rules.players; ++p) {
        pe_external_br_result_t result;
        CHECK(pe_external_best_response_exact(game, (uint8_t)p, &config, &result) == PE_BR_OK);
        CHECK(fabs(result.policy_value - ev[p]) < 1e-8);
        CHECK(fabs(result.br_gap - gaps[p]) < 1e-8);
        printf("seat %d policy %.8f gap %.8f (bounded flop)\n", p, result.policy_value, result.br_gap);
    }
    pe_storage_t *storage = pe_storage_create(256);
    pe_external_sampling_ctx_t traversal;
    pe_update_batch_t batch = {0};
    int updater = 0;
    while (updater < rules.players && rules.stacks[updater] <= rules.ante) ++updater;
    CHECK(updater < rules.players);
    CHECK(storage);
    CHECK(pe_external_sampling_ctx_init(&traversal, game, pe_storage_ram_ops(), storage, updater, 123) == 0);
    CHECK(pe_external_sampling_run(&traversal, &batch) == 0);
    CHECK(traversal.sampled_chance_nodes == 1 && batch.count > 0);
    pe_update_batch_destroy(&batch);
    pe_external_sampling_ctx_destroy(&traversal);
    pe_storage_destroy(storage);
    pe_mb_multi_destroy(ctx);
    CHECK(!pe_mb_multi_create(&rules, deals, count, settle, f, invalid_policy, NULL));
    return 0;
}
int main(void)
{
    pe_mb_multi_rules_t r = {3, 0, 2, {12, 12, 12}, 0, PE_MB_MULTI_NL};
    fixture_t f0 = {rows_0, sizeof(rows_0)/sizeof(rows_0[0]), 3};
    fixture_t f1 = {rows_1, sizeof(rows_1)/sizeof(rows_1[0]), 5};
    fixture_t f2 = {rows_2, sizeof(rows_2)/sizeof(rows_2[0]), 6};
    CHECK(!check_ranked_settlement());
    CHECK(!check_weighted_settlement());
    CHECK(!check_single_settlement());
    CHECK(!check_rules());
    {
        pe_mb_multi_context_t *ctx = pe_mb_multi_create(&r, deals_0, 3, settle, &f0, quarter_policy, NULL);
        CHECK(ctx);
        const pe_external_game_t *g = pe_mb_multi_game(ctx);
        const void *a = g->apply_chance(g->root, 0, g->user);
        const void *b = g->apply_chance(g->root, 2, g->user);
        const void *c = g->apply_chance(g->root, 3, g->user);
        CHECK(g->infoset_key(a, g->user) == g->infoset_key(b, g->user));
        CHECK(g->infoset_key(a, g->user) != g->infoset_key(c, g->user));
        CHECK(fabs(g->action_probability(a, g->infoset_key(a, g->user), 1, g->user) - 0.25) < 1e-12);
        pe_mb_multi_destroy(ctx);
    }
    CHECK(!check_fixture(r, deals_0, 3, &f0, profile_ev_0, unilateral_gaps_0));
    r.players = 5; r.stacks[0] = r.stacks[1] = 2;
    r.stacks[3] = r.stacks[4] = 12;
    CHECK(!check_fixture(r, deals_1, 1, &f1, profile_ev_1, unilateral_gaps_1));
    r.players = 6; r.limit = PE_MB_MULTI_PL;
    r.stacks[2] = r.stacks[3] = 2; r.stacks[5] = 12;
    CHECK(!check_fixture(r, deals_2, 1, &f2, profile_ev_2, unilateral_gaps_2));
    r.fixed_raise = 1;
    CHECK(!pe_mb_multi_create(&r, deals_2, 1, settle, &f2, NULL, NULL));
    r.fixed_raise = 0; r.stacks[0] = -1;
    CHECK(!pe_mb_multi_create(&r, deals_2, 1, settle, &f2, NULL, NULL));
    return 0;
}
