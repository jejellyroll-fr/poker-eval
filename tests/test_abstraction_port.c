/* ABS-01: strength/texture abstraction port and .pe_sbk round-trip. */

#include <poker_eval/solver/pe_abstraction.h>
#include <poker_eval/solver/pe_best_response.h>
#include <poker_eval/solver/pe_plo4_certification.h>
#include <poker_eval/solver/pe_omaha_deals.h>
#include <poker_eval/engine/solvers/cfr/abstraction_plo4_cert_adapter.h>
#include <poker_eval/engine/solvers/cfr/cfr_core.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *test_tmp_path(const char *name)
{
    static char path[512];
    const char *directory = getenv("PE_TEST_TMPDIR");
    int written;
    if (!directory || !*directory)
        directory = ".";
    written = snprintf(path, sizeof(path), "%s/%s", directory, name);
    if (written < 0 || (size_t)written >= sizeof(path))
        return NULL;
    return path;
}

static mask_t card(int rank, int suit)
{
    return mask_set(MASK_EMPTY, MODERN_MAKE_CARD(rank, suit));
}

static mask_t hand(int r0, int s0, int r1, int s1)
{
    return mask_set(card(r0, s0), MODERN_MAKE_CARD(r1, s1));
}

static mask_t hand4(int r0, int s0, int r1, int s1,
                    int r2, int s2, int r3, int s3)
{
    mask_t result = hand(r0, s0, r1, s1);
    result = mask_set(result, MODERN_MAKE_CARD(r2, s2));
    return mask_set(result, MODERN_MAKE_CARD(r3, s3));
}

static int test_plo4_cert_rejects_omaha8(void)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    EvalConfig eval_cfg = eval_config_omaha();
    EvalContext *ctx = NULL;
    pe_abstraction_model_t *model = NULL;
    pe_abstraction_config_t abstraction_cfg = {0};
    pe_omaha_range_t ranges[2] = {{0}};
    pe_plo4_cert_spec_t spec = {0};
    pe_best_response_vector_config_t br_cfg =
        pe_best_response_vector_config_default();
    pe_plo4_cert_result_t result;
    double strategy[2u * PE_PLO4_CERT_INFOSET_COUNT *
                    PE_PLO4_CERT_ACTION_COUNT] = {0};
    mask_t board = MASK_EMPTY;
    mask_t hands[] = {
        hand4(0, 0, 1, 1, 2, 2, 3, 3),
        hand4(4, 0, 5, 1, 6, 2, 7, 3)
    };
    int status;

    board = mask_set(board, MODERN_MAKE_CARD(8, 0));
    board = mask_set(board, MODERN_MAKE_CARD(9, 1));
    board = mask_set(board, MODERN_MAKE_CARD(10, 2));
    board = mask_set(board, MODERN_MAKE_CARD(11, 3));
    board = mask_set(board, MODERN_MAKE_CARD(12, 0));
    eval_cfg.rules = EVAL_RULES_OMAHA8;
    ctx = eval_context_create(&eval_cfg);
    if (ctx == NULL || pe_abstraction_train_with_policy(
            &model, ctx, board, hands, sizeof(hands) / sizeof(hands[0]),
            &abstraction_cfg, PE_ABSTRACTION_POLICY_NONE) != 0 || model == NULL)
        goto fail;

    spec.board = board;
    spec.ranges = ranges;
    spec.pot = 10.0;
    spec.invested[0] = 5.0;
    spec.invested[1] = 5.0;
    spec.stacks[0] = 5.0;
    spec.stacks[1] = 5.0;
    spec.bet_size = 5.0;
    spec.big_blind = 1.0;
    status = pe_abstraction_plo4_river_certify(
        ctx, model, &spec, strategy, NULL, &br_cfg, &result);
    if (ops != NULL)
        ops->destroy(model);
    eval_context_destroy(ctx);
    return status == PE_SOLVER_ERR_INVALID_CONFIG ? 0 : 1;

fail:
    if (ops != NULL)
        ops->destroy(model);
    eval_context_destroy(ctx);
    return 1;
}

int main(void)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    const char *path = test_tmp_path("poker_eval_abs01.pe_sbk");
    EvalConfig eval_cfg = eval_config_holdem();
    EvalContext *ctx = eval_context_create(&eval_cfg);
    pe_abstraction_config_t config = {0};
    pe_abstraction_model_t *model = NULL;
    pe_abstraction_model_t *loaded = NULL;
    mask_t board = card(1, 0);
    mask_t board2 = mask_set(mask_set(board, MODERN_MAKE_CARD(2, 1)),
                             MODERN_MAKE_CARD(12, 2));
    mask_t hands[] = {
        hand(0, 0, 0, 1), hand(3, 0, 3, 1), hand(4, 0, 4, 1),
        hand(5, 0, 5, 1), hand(6, 0, 6, 1), hand(7, 0, 7, 1),
        hand(8, 0, 8, 1), hand(9, 0, 9, 1)
    };
    size_t i;

    if (path == NULL || ops == NULL || ctx == NULL)
        return 1;
    if (test_plo4_cert_rejects_omaha8() != 0) {
        fprintf(stderr, "PLO4 certification accepted an Omaha8 model\n");
        eval_context_destroy(ctx);
        return 1;
    }
    config.strength.n_buckets = 4;
    config.strength.max_iterations = 10;
    config.texture_filter = PE_TEXTURE_FILTER_MEDIUM;
    if (ops->train(&model, ctx, board2, hands,
                   sizeof(hands) / sizeof(hands[0]), &config) != 0 ||
        model == NULL || ops->save(model, path) != 0 ||
        ops->load(&loaded, path) != 0 || loaded == NULL) {
        fprintf(stderr, "abstraction train/save/load failed\n");
        ops->destroy(model);
        ops->destroy(loaded);
        eval_context_destroy(ctx);
        return 1;
    }

    /* Exercise repeated lookups through the table cache, as the solver hot
       path does, and require exact bucket identity after reload. */
    for (i = 0u; i < 10000u; ++i) {
        size_t index = i % (sizeof(hands) / sizeof(hands[0]));
        int before = ops->bucket_of(model, ctx, hands[index], board2,
                                    CFR_STREET_FLOP);
        int after = ops->bucket_of(loaded, ctx, hands[index], board2,
                                   CFR_STREET_FLOP);
        if (before < 0 || before != after) {
            fprintf(stderr, "bucket round-trip mismatch at %zu\n", i);
            ops->destroy(model);
            ops->destroy(loaded);
            eval_context_destroy(ctx);
            return 1;
        }
    }
    if (ops->texture_of(model, board2, CFR_STREET_FLOP) !=
        pe_board_texture_id(board2, PE_TEXTURE_FILTER_MEDIUM)) {
        fprintf(stderr, "texture adapter mismatch\n");
        ops->destroy(model);
        ops->destroy(loaded);
        eval_context_destroy(ctx);
        return 1;
    }

    ops->destroy(model);
    ops->destroy(loaded);
    eval_context_destroy(ctx);
    remove(path);
    puts("test_abstraction_port: strength/texture round-trip passed");
    return 0;
}
