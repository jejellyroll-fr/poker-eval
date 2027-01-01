#include <poker_eval/solver/pe_multiboard_hu.h>
#include <poker_eval/solver/pe_external_best_response.h>
#include <poker_eval/solver/pe_storage.h>
#include <math.h>
#include <stdio.h>
#include "multiboard_hu_fixture.h"
#include "multiboard_hu_hilo_fixture.h"

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "check failed at %d: %s\n", __LINE__, #x); return 1; } } while (0)

static double evaluate(const pe_multiboard_hu_deal_t *deals, int count,
                       double policy[2][2][2], double ante)
{
    double sum = 0, weight = 0;
    for (int i = 0; i < count; ++i) {
        const pe_multiboard_hu_deal_t *d = &deals[i];
        double open = policy[0][d->type[0]][0], call0 = policy[0][d->type[0]][1];
        double delayed = policy[1][d->type[1]][0], call1 = policy[1][d->type[1]][1];
        sum += d->weight * (open * (call1 * d->called + (1 - call1) * ante) +
            (1 - open) * (delayed * (call0 * d->called - (1 - call0) * ante) +
                          (1 - delayed) * d->checked));
        weight += d->weight;
    }
    return sum / weight;
}

static int test_fixture(const pe_multiboard_hu_deal_t *deals)
{
    double policy[2][2][2] = {{{0.2, 0.8}, {0.6, 0.3}}, {{0.7, 0.4}, {0.1, 0.9}}};
    pe_multiboard_hu_t ctx;
    pe_multiboard_hu_rules_t rules = {PE_MB_HU_NL, 1, 6, 0};
    pe_external_br_config_t config = pe_external_br_config_default();
    pe_external_br_result_t result;
    CHECK(pe_multiboard_hu_init(&ctx, deals, 4, &rules) == 0);
    CHECK(ctx.outcome_count == 10);
    for (int p = 0; p < 2; ++p)
        for (int t = 0; t < 2; ++t)
            for (int f = 0; f < 2; ++f)
                CHECK(pe_multiboard_hu_set_probability(&ctx, p, t, f, policy[p][t][f]) == 0);
    /* The same private type must share an information set across hidden deals. */
    CHECK(ctx.game.infoset_key(&ctx.nodes[0][0], &ctx) == ctx.game.infoset_key(&ctx.nodes[1][0], &ctx));
    CHECK(ctx.game.infoset_key(&ctx.nodes[0][1], &ctx) == ctx.game.infoset_key(&ctx.nodes[2][1], &ctx));
    for (int p = 0; p < 2; ++p) {
        double baseline = evaluate(deals, 4, policy, 1), best = -1e30;
        for (int bits = 0; bits < 16; ++bits) {
            double candidate[2][2][2];
            for (int a = 0; a < 2; ++a)
                for (int t = 0; t < 2; ++t)
                    for (int f = 0; f < 2; ++f) candidate[a][t][f] = policy[a][t][f];
            for (int t = 0; t < 2; ++t)
                for (int f = 0; f < 2; ++f) candidate[p][t][f] = (bits >> (2*t+f)) & 1;
            double v = evaluate(deals, 4, candidate, 1) * (p ? -1 : 1);
            if (v > best) best = v;
        }
        CHECK(pe_external_best_response_exact(&ctx.game, (uint8_t)p, &config, &result) == PE_BR_OK);
        CHECK(fabs(result.policy_value - baseline * (p ? -1 : 1)) < 1e-9);
        CHECK(fabs(result.br_value - best) < 1e-9);
        CHECK(fabs(result.br_gap - (best - baseline * (p ? -1 : 1))) < 1e-9);
        printf("HU exact seat %d policy %.9f gap %.9f (declared two-player flop only)\n",
               p, result.policy_value, result.br_gap);
    }
    {
        pe_storage_t *storage = pe_storage_create(16u);
        pe_external_sampling_ctx_t traversal;
        pe_update_batch_t batch = {0};
        CHECK(storage != NULL);
        CHECK(pe_external_sampling_ctx_init(&traversal, &ctx.game,
              pe_storage_ram_ops(), storage, 0, 123u) == 0);
        CHECK(pe_external_sampling_run(&traversal, &batch) == 0);
        CHECK(traversal.sampled_chance_nodes == 1u && batch.count > 0);
        printf("HU empirical samples %u batch updates %zu (no convergence claim)\n",
               (unsigned)traversal.sampled_chance_nodes, batch.count);
        pe_update_batch_destroy(&batch);
        pe_external_sampling_ctx_destroy(&traversal);
        pe_storage_destroy(storage);
    }
    CHECK(pe_multiboard_hu_init(&ctx, ctx.deals, 4, &ctx.rules) == 0);
    CHECK(ctx.deals[1].type[1] == 1 && ctx.deals[1].called == deals[1].called);
    rules.limit = PE_MB_HU_PL;
    CHECK(pe_multiboard_hu_init(&ctx, deals, 4, &rules) == 0);
    CHECK(ctx.game.action_count(&ctx.nodes[0][0], &ctx) == 1u);
    CHECK(ctx.game.apply_action(&ctx.nodes[0][0], 1u, &ctx) == NULL);
    CHECK(ctx.game.action_probability(&ctx.nodes[0][0], 0, 0, &ctx) == 1.0);
    CHECK(ctx.game.action_probability(&ctx.nodes[0][0], 0, 1, &ctx) == 0.0);
    CHECK(pe_external_best_response_exact(&ctx.game, 0, &config, &result) == PE_BR_OK);
    rules.limit = PE_MB_HU_FL; rules.fixed_raise = 5;
    CHECK(pe_multiboard_hu_init(&ctx, deals, 4, &rules) == 0);
    CHECK(ctx.game.action_count(&ctx.nodes[0][0], &ctx) == 2u);
    rules.fixed_raise = 4;
    CHECK(pe_multiboard_hu_init(&ctx, deals, 4, &rules) == 0);
    CHECK(ctx.game.action_count(&ctx.nodes[0][1], &ctx) == 1u);
    CHECK(pe_multiboard_hu_set_probability(&ctx, 0, 0, 0, NAN) != 0);
    CHECK(pe_multiboard_hu_init(&ctx, deals, 0, &rules) != 0);
    return 0;
}

int main(void)
{
    CHECK(test_fixture(oracle_deals) == 0);
    CHECK(test_fixture(hilo_oracle_deals) == 0);
    puts("Multi-board HU solver port passed");
    return 0;
}
