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

static int test_tmp_path(char *path, size_t capacity, const char *name)
{
    const char *directory = getenv("PE_TEST_TMPDIR");
    int written;
    if (!directory || !*directory)
        directory = ".";
    if (path == NULL || capacity == 0u || name == NULL)
        return -1;
    written = snprintf(path, capacity, "%s/%s", directory, name);
    if (written < 0 || (size_t)written >= capacity)
        return -1;
    return 0;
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

static int test_policy_plans(void)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    EvalConfig eval_cfg = eval_config_omaha();
    EvalContext *ctx = eval_context_create(&eval_cfg);
    pe_abstraction_policy_plan_t plans[] = {
        {PE_ABSTRACTION_PLAN_VERSION, PE_ABSTRACTION_CARDS_IDENTITY,
         PE_ABSTRACTION_BOARD_EXACT, PE_ABSTRACTION_ACTION_EXACT, PE_TEXTURE_FILTER_NONE},
        {PE_ABSTRACTION_PLAN_VERSION, PE_ABSTRACTION_CARDS_SUIT_ORBITS,
         PE_ABSTRACTION_BOARD_EXACT, PE_ABSTRACTION_ACTION_EXACT, PE_TEXTURE_FILTER_NONE},
        {PE_ABSTRACTION_PLAN_VERSION, PE_ABSTRACTION_CARDS_EHS_EHS2,
         PE_ABSTRACTION_BOARD_EXACT, PE_ABSTRACTION_ACTION_EXACT, PE_TEXTURE_FILTER_NONE},
        {PE_ABSTRACTION_PLAN_VERSION, PE_ABSTRACTION_CARDS_EHS_EHS2,
         PE_ABSTRACTION_BOARD_TEXTURE, PE_ABSTRACTION_ACTION_EXACT, PE_TEXTURE_FILTER_MEDIUM}
    };
    const pe_abstraction_policy_id_t expected[] = {
        PE_ABSTRACTION_POLICY_NONE, PE_ABSTRACTION_POLICY_LOSSLESS_SUIT,
        PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2, PE_ABSTRACTION_POLICY_STRENGTH_TEXTURE
    };
    pe_strength_cluster_opts_t strength = {0};
    pe_abstraction_model_t *model = NULL;
    pe_abstraction_model_t *loaded = NULL;
    pe_abstraction_model_t *retrained = NULL;
    pe_abstraction_policy_id_t id = PE_ABSTRACTION_POLICY_NONE;
    pe_abstraction_policy_plan_t recovered;
    pe_abstraction_model_info_t before, after;
    pe_abstraction_model_info_t repeated;
    mask_t board = card(8, 0) | card(9, 1) | card(10, 2) |
                   card(11, 3) | card(12, 0);
    mask_t hands[] = {hand4(0, 0, 1, 1, 2, 2, 3, 3),
                      hand4(4, 0, 5, 1, 6, 2, 7, 3)};
    char path[512] = {0};
    size_t i;
    int status = 1;
    if (ops == NULL || ctx == NULL ||
        test_tmp_path(path, sizeof(path), "poker_eval_abs_plan.pe_sbk") != 0)
        goto cleanup;
    strength.n_buckets = 2;
    strength.hole_cards = 4;
    strength.max_samples = 2;
    strength.opp_samples = 4;
    strength.max_iterations = 4;
    strength.seed = 349u;
    for (i = 0u; i < sizeof(plans) / sizeof(plans[0]); ++i)
    {
        int original_bucket;
        int loaded_bucket;
        if (pe_abstraction_resolve_plan(&plans[i], &id) != 0 || id != expected[i] ||
            pe_abstraction_train_plan(&model, ctx, board, hands, 2u,
                                      &strength, &plans[i]) != 0 ||
            pe_abstraction_model_info(model, &before) != 0 ||
            ops->save(model, path) != 0 || ops->load(&loaded, path) != 0 ||
            pe_abstraction_model_info(loaded, &after) != 0 ||
            pe_abstraction_model_plan(loaded, &recovered) != 0 ||
            pe_abstraction_resolve_plan(&recovered, &id) != 0 || id != expected[i] ||
            before.fingerprint_fnv1a64 != after.fingerprint_fnv1a64 ||
            before.lossy != (i >= 2u) ||
            pe_abstraction_train_plan(&retrained, ctx, board, hands, 2u,
                                      &strength, &plans[i]) != 0 ||
            pe_abstraction_model_info(retrained, &repeated) != 0 ||
            before.fingerprint_fnv1a64 != repeated.fingerprint_fnv1a64)
            goto cleanup;
        original_bucket = ops->bucket_of(model, ctx, hands[0], board, CFR_STREET_RIVER);
        loaded_bucket = ops->bucket_of(loaded, ctx, hands[0], board, CFR_STREET_RIVER);
        if (original_bucket < 0 || original_bucket != loaded_bucket)
            goto cleanup;
        ops->destroy(model);
        ops->destroy(loaded);
        ops->destroy(retrained);
        model = NULL;
        loaded = NULL;
        retrained = NULL;
    }
    plans[0].board = PE_ABSTRACTION_BOARD_TEXTURE;
    plans[0].texture_filter = PE_TEXTURE_FILTER_MEDIUM;
    id = PE_ABSTRACTION_POLICY_LOSSLESS_SUIT;
    if (pe_abstraction_resolve_plan(&plans[0], &id) == 0 ||
        id != PE_ABSTRACTION_POLICY_LOSSLESS_SUIT)
        goto cleanup;
    plans[2].actions = (pe_abstraction_action_policy_t)99;
    if (pe_abstraction_train_plan(&model, ctx, board, hands, 2u,
                                  &strength, &plans[2]) == 0 || model != NULL)
        goto cleanup;
    plans[3].version = 99u;
    if (pe_abstraction_resolve_plan(&plans[3], &id) == 0)
        goto cleanup;
    status = 0;
cleanup:
    if (ops != NULL)
    {
        ops->destroy(model);
        ops->destroy(loaded);
        ops->destroy(retrained);
    }
    eval_context_destroy(ctx);
    if (path[0] != '\0')
        remove(path);
    return status;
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

static int test_lossless_suit_policy_is_deterministic(void)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    const pe_abstraction_policy_descriptor_t *descriptor =
        pe_abstraction_policy_descriptor(PE_ABSTRACTION_POLICY_LOSSLESS_SUIT);
    char path_buffer[512] = {0};
    const char *path = path_buffer;
    EvalConfig eval_cfg = eval_config_holdem();
    EvalContext *ctx = eval_context_create(&eval_cfg);
    pe_abstraction_model_t *first = NULL;
    pe_abstraction_model_t *reversed = NULL;
    pe_abstraction_model_t *loaded = NULL;
    pe_abstraction_model_info_t first_info;
    pe_abstraction_model_info_t reversed_info;
    pe_abstraction_model_info_t loaded_info;
    mask_t board = MASK_EMPTY;
    mask_t hands[] = {hand(0, 1, 1, 3), hand(0, 2, 1, 3)};
    mask_t reversed_hands[] = {hand(0, 2, 1, 3), hand(0, 1, 1, 3)};
    uint32_t distribution[2] = {0u, 0u};
    size_t required = 0u;
    int bucket_a;
    int bucket_b;
    int result = 1;

    if (ops == NULL || descriptor == NULL || ctx == NULL ||
        test_tmp_path(path_buffer, sizeof(path_buffer),
                      "poker_eval_abs_lossless.pe_sbk") != 0)
        goto cleanup;
    board = mask_set(board, MODERN_MAKE_CARD(8, 0));
    board = mask_set(board, MODERN_MAKE_CARD(9, 0));
    board = mask_set(board, MODERN_MAKE_CARD(10, 0));
    board = mask_set(board, MODERN_MAKE_CARD(11, 0));
    board = mask_set(board, MODERN_MAKE_CARD(12, 0));

    /* Swapping suits 1 and 2 preserves this board and must preserve the
       lossless suit-orbit bucket. */
    if (descriptor->id != PE_ABSTRACTION_POLICY_LOSSLESS_SUIT ||
        descriptor->lossy != 0 ||
        (descriptor->street_mask & PE_ABSTRACTION_STREET_RIVER) == 0u ||
        pe_abstraction_train_with_policy(
            &first, ctx, board, hands, 2u, NULL,
            PE_ABSTRACTION_POLICY_LOSSLESS_SUIT) != 0 ||
        pe_abstraction_train_with_policy(
            &reversed, ctx, board, reversed_hands, 2u, NULL,
            PE_ABSTRACTION_POLICY_LOSSLESS_SUIT) != 0 ||
        pe_abstraction_model_info(first, &first_info) != 0 ||
        pe_abstraction_model_info(reversed, &reversed_info) != 0 ||
        first_info.bucket_count != 1u ||
        first_info.fingerprint_fnv1a64 != reversed_info.fingerprint_fnv1a64 ||
        pe_abstraction_bucket_distribution(first, distribution, 2u,
                                           &required) != 0 ||
        required != 1u || distribution[0] != 2u)
        goto cleanup;

    bucket_a = ops->bucket_of(first, ctx, hands[0], board, CFR_STREET_RIVER);
    bucket_b = ops->bucket_of(first, ctx, hands[1], board, CFR_STREET_RIVER);
    if (bucket_a < 0 || bucket_a != bucket_b || ops->save(first, path) != 0 ||
        ops->load(&loaded, path) != 0 ||
        pe_abstraction_model_info(loaded, &loaded_info) != 0 ||
        loaded_info.fingerprint_fnv1a64 != first_info.fingerprint_fnv1a64 ||
        ops->bucket_of(loaded, ctx, hands[0], board, CFR_STREET_RIVER) !=
            bucket_a ||
        ops->bucket_of(loaded, ctx, hands[1], board, CFR_STREET_RIVER) !=
            bucket_b)
        goto cleanup;
    result = 0;

cleanup:
    if (ops != NULL)
    {
        ops->destroy(first);
        ops->destroy(reversed);
        ops->destroy(loaded);
    }
    eval_context_destroy(ctx);
    if (path_buffer[0] != '\0')
        remove(path);
    return result;
}

static int test_plo56_suit_orbits(void)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    const pe_abstraction_policy_descriptor_t *descriptor =
        pe_abstraction_policy_descriptor(PE_ABSTRACTION_POLICY_LOSSLESS_SUIT);
    EvalConfig config = eval_config_omaha();
    EvalContext *ctx = eval_context_create(&config);
    char path[512] = {0};
    int result = 1;

    if (!ops || !descriptor || !ctx ||
        test_tmp_path(path, sizeof(path), "poker_eval_abs_plo56_suit.pe_sbk") != 0)
        goto cleanup;
    if ((descriptor->hole_cards_mask & (PE_ABSTRACTION_HOLE_CARDS_BIT(5) |
                                       PE_ABSTRACTION_HOLE_CARDS_BIT(6))) !=
        (PE_ABSTRACTION_HOLE_CARDS_BIT(5) | PE_ABSTRACTION_HOLE_CARDS_BIT(6)))
        goto cleanup;

    for (int cards = 5; cards <= 6; ++cards)
        for (int street = CFR_STREET_FLOP; street <= CFR_STREET_RIVER; ++street)
        {
            int board_count = street == CFR_STREET_FLOP ? 3 :
                              street == CFR_STREET_TURN ? 4 : 5;
            mask_t board = MASK_EMPTY, hands[3] = {MASK_EMPTY, MASK_EMPTY, MASK_EMPTY};
            pe_abstraction_model_t *model = NULL, *loaded = NULL;
            pe_abstraction_model_info_t info, loaded_info;
            int a, b, c;
            for (int i = 0; i < board_count; ++i)
                board = mask_set(board, MODERN_MAKE_CARD(8 + i, 0));
            for (int i = 0; i < cards; ++i)
            {
                int suit = i < 2 ? 1 : i == 2 ? 3 : 0;
                int swapped = suit == 1 ? 2 : suit == 2 ? 1 : suit;
                hands[0] = mask_set(hands[0], MODERN_MAKE_CARD(i, suit));
                hands[1] = mask_set(hands[1], MODERN_MAKE_CARD(i, swapped));
                hands[2] = mask_set(hands[2], MODERN_MAKE_CARD(i == 3 ? 6 : i, suit));
            }
            if (pe_abstraction_train_with_policy(&model, ctx, board, hands, 3u, NULL,
                                                 PE_ABSTRACTION_POLICY_LOSSLESS_SUIT) != 0)
                goto cleanup;
            a = ops->bucket_of(model, ctx, hands[0], board, street);
            b = ops->bucket_of(model, ctx, hands[1], board, street);
            c = ops->bucket_of(model, ctx, hands[2], board, street);
            if (a < 0 || a != b || c < 0 || c == a ||
                pe_abstraction_model_info(model, &info) != 0 || info.bucket_count != 2u ||
                ops->save(model, path) != 0 || ops->load(&loaded, path) != 0 ||
                pe_abstraction_model_info(loaded, &loaded_info) != 0 ||
                info.fingerprint_fnv1a64 != loaded_info.fingerprint_fnv1a64 ||
                ops->bucket_of(loaded, ctx, hands[1], board, street) != a ||
                ops->bucket_of(loaded, ctx, hands[2], board, street) != c)
            {
                ops->destroy(model);
                ops->destroy(loaded);
                goto cleanup;
            }
            ops->destroy(model);
            ops->destroy(loaded);
        }
    result = 0;
cleanup:
    eval_context_destroy(ctx);
    if (path[0])
        remove(path);
    return result;
}

int main(void)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    char path_buffer[512] = {0};
    const char *path = path_buffer;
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

    if (ops == NULL || ctx == NULL ||
        test_tmp_path(path_buffer, sizeof(path_buffer),
                      "poker_eval_abs01.pe_sbk") != 0)
        return 1;
    if (test_plo4_cert_rejects_omaha8() != 0) {
        fprintf(stderr, "PLO4 certification accepted an Omaha8 model\n");
        eval_context_destroy(ctx);
        return 1;
    }
    if (test_lossless_suit_policy_is_deterministic() != 0) {
        fprintf(stderr, "lossless suit policy lost its exact mapping identity\n");
        eval_context_destroy(ctx);
        return 1;
    }
    if (test_plo56_suit_orbits() != 0) {
        fprintf(stderr, "PLO5/6 suit orbit mapping or round trip failed\n");
        eval_context_destroy(ctx);
        return 1;
    }
    if (test_policy_plans() != 0) {
        fprintf(stderr, "versioned abstraction policy plan failed\n");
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
