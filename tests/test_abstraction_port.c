/* ABS-01: strength/texture abstraction port and .pe_sbk round-trip. */

#include <poker_eval/solver/pe_abstraction.h>
#include <poker_eval/solver/pe_best_response.h>
#include <poker_eval/solver/pe_plo4_certification.h>
#include <poker_eval/solver/pe_omaha_deals.h>
#include <poker_eval/engine/solvers/cfr/abstraction_plo4_cert_adapter.h>
#include <poker_eval/engine/solvers/cfr/cfr_core.h>
#include <poker_eval/engine/solvers/cfr/strength_bucketing.h>

#include <math.h>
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

static int test_training_memory_estimate(void)
{
    EvalConfig cfg=eval_config_holdem();
    EvalContext *ctx=eval_context_create(&cfg);
    const pe_abstraction_ops_t *ops=pe_abstraction_ops();
    pe_abstraction_config_t options={0};
    pe_abstraction_training_memory_t estimate={17,19}, previous=estimate;
    mask_t board=card(8,0)|card(9,1)|card(10,2);
    mask_t hands[]={hand(0,0,1,1),hand(2,0,3,1),hand(4,0,5,1),hand(6,0,7,1)};
    int status=1;
    if (!ctx) return 1;
    options.strength.n_buckets=2;
    options.strength.hole_cards=2;
    options.strength.max_iterations=2;
    if (!pe_abstraction_estimate_training(PE_ABSTRACTION_POLICY_NONE,0,&options,&estimate) ||
        memcmp(&estimate,&previous,sizeof(estimate)) ||
        !pe_abstraction_estimate_training(PE_ABSTRACTION_POLICY_COUNT,4,&options,&estimate) ||
        !pe_abstraction_estimate_training(PE_ABSTRACTION_POLICY_NONE,SIZE_MAX,&options,&estimate))
        goto done;
    {
        pe_abstraction_training_memory_t small,large,capped;
        if (pe_abstraction_estimate_training(PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2,
                                             2,&options,&small) ||
            pe_abstraction_estimate_training(PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2,
                                             4,&options,&large))
            goto done;
        options.strength.n_buckets=100;
        if (pe_abstraction_estimate_training(PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2,
                                             2,&options,&capped) ||
            small.peak_requested_bytes_upper!=capped.peak_requested_bytes_upper ||
            small.peak_requested_bytes_upper>=large.peak_requested_bytes_upper)
            goto done;
        options.strength.n_buckets=2;
        {
            pe_abstraction_training_memory_t many;
            if (pe_abstraction_estimate_training(PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2,
                                                 1000,&options,&many) ||
                many.peak_requested_bytes_upper < many.resident_requested_bytes_upper +
                    1000u * (3u * sizeof(double) + sizeof(int)))
                goto done;
        }
        options.texture_filter=PE_TEXTURE_FILTER_MEDIUM;
        if (!pe_abstraction_estimate_training(PE_ABSTRACTION_POLICY_NONE,4,&options,&estimate) ||
            !pe_abstraction_estimate_training(PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2,
                                              4,&options,&estimate))
            goto done;
        options.texture_filter=PE_TEXTURE_FILTER_NONE;
    }
    for (int p=0;p<PE_ABSTRACTION_POLICY_COUNT;++p)
    {
        pe_abstraction_model_t *model=NULL;
        pe_abstraction_model_info_t info;
        if (pe_abstraction_estimate_training((pe_abstraction_policy_id_t)p,4,&options,&estimate) ||
            estimate.peak_requested_bytes_upper<estimate.resident_requested_bytes_upper ||
            pe_abstraction_train_with_policy(&model,ctx,board,hands,4,&options,
                                              (pe_abstraction_policy_id_t)p) ||
            pe_abstraction_model_info(model,&info))
        {
            ops->destroy(model);
            goto done;
        }
        if (info.resident_model_bytes>estimate.resident_requested_bytes_upper || info.cache_bytes)
        {
            ops->destroy(model);
            goto done;
        }
        ops->destroy(model);
    }
    status=0;
done:
    eval_context_destroy(ctx);
    return status;
}

static int test_checked_model_load(void)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    EvalConfig cfg = eval_config_holdem(), other_cfg = eval_config_holdem();
    EvalContext *ctx = eval_context_create(&cfg), *other = NULL;
    pe_abstraction_model_t *model = NULL, *loaded = NULL;
    pe_abstraction_model_info_t info;
    pe_abstraction_policy_plan_t plan = {PE_ABSTRACTION_PLAN_VERSION,
        PE_ABSTRACTION_CARDS_IDENTITY, PE_ABSTRACTION_BOARD_EXACT,
        PE_ABSTRACTION_ACTION_EXACT, PE_TEXTURE_FILTER_NONE};
    pe_abstraction_policy_plan_t wrong = plan;
    mask_t board = card(8, 0) | card(9, 1) | card(10, 2);
    mask_t hands[] = {hand(0, 0, 1, 1), hand(2, 0, 3, 1)};
    char path[512] = {0};
    uint64_t bad_fingerprint;
    int status = 1;
    other_cfg.deck_type = EVAL_DECK_SHORT;
    other = eval_context_create(&other_cfg);
    if (!ops || !ctx || !other || test_tmp_path(path, sizeof(path), "poker_checked_abs.pe_abs")) goto done;
    if (pe_abstraction_train_plan(&model,ctx,board,hands,2,NULL,&plan) ||
        pe_abstraction_model_info(model,&info) || ops->save(model,path)) goto done;
    bad_fingerprint = info.fingerprint_fnv1a64 ^ UINT64_C(1);
    wrong.cards = PE_ABSTRACTION_CARDS_SUIT_ORBITS;
    if (pe_abstraction_model_matches(model,ctx,board,2,&plan,&info.fingerprint_fnv1a64) ||
        !pe_abstraction_model_matches(model,ctx,board,4,&plan,NULL) ||
        !pe_abstraction_model_matches(model,other,board,2,&plan,NULL) ||
        !pe_abstraction_model_matches(model,ctx,board | card(11, 0),2,&plan,NULL) ||
        !pe_abstraction_model_matches(model,ctx,board,2,&wrong,NULL) ||
        !pe_abstraction_load_checked(&loaded,path,ctx,board,2,&plan,&bad_fingerprint) || loaded ||
        !pe_abstraction_load_checked(&loaded,path,ctx,board,2,&wrong,NULL) || loaded) goto done;
    if (pe_abstraction_load_checked(&loaded,path,ctx,board,2,&plan,&info.fingerprint_fnv1a64) ||
        pe_abstraction_model_matches(loaded,ctx,board,2,&plan,&info.fingerprint_fnv1a64)) goto done;
    status = 0;
done:
    if (ops) { ops->destroy(loaded); ops->destroy(model); }
    eval_context_destroy(other);
    eval_context_destroy(ctx);
    if (*path) remove(path);
    return status;
}

static int test_checked_hand_multisets(void)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    EvalConfig cfg = eval_config_holdem();
    EvalContext *ctx = eval_context_create(&cfg);
    pe_abstraction_model_t *model = NULL, *loaded = NULL;
    pe_abstraction_policy_plan_t plan = {PE_ABSTRACTION_PLAN_VERSION,
        PE_ABSTRACTION_CARDS_IDENTITY, PE_ABSTRACTION_BOARD_EXACT,
        PE_ABSTRACTION_ACTION_EXACT, PE_TEXTURE_FILTER_NONE};
    mask_t board = card(8, 0) | card(9, 0) | card(10, 0);
    mask_t a = hand(0, 1, 1, 1), equivalent = hand(0, 2, 1, 2);
    mask_t b = hand(2, 0, 3, 0), c = hand(4, 0, 5, 0);
    mask_t identity[] = {a, b}, reordered[] = {b, a}, changed[] = {a, c};
    mask_t suit[] = {a, a, b}, same_orbits[] = {b, equivalent, a};
    mask_t wrong_counts[] = {a, b, b};
    char path[512] = {0};
    int status = 1;
    if (!ops || !ctx || test_tmp_path(path, sizeof(path), "poker_hand_support.pe_abs")) goto done;
    if (pe_abstraction_train_plan(&model, ctx, board, identity, 2, NULL, &plan) ||
        pe_abstraction_model_matches_hands(model, ctx, reordered, 2) ||
        !pe_abstraction_model_matches_hands(model, ctx, changed, 2) ||
        !pe_abstraction_model_matches_hands(model, ctx, suit, 3)) goto done;
    ops->destroy(model); model = NULL;
    plan.cards = PE_ABSTRACTION_CARDS_SUIT_ORBITS;
    if (pe_abstraction_train_plan(&model, ctx, board, suit, 3, NULL, &plan) ||
        pe_abstraction_model_matches_hands(model, ctx, same_orbits, 3) ||
        !pe_abstraction_model_matches_hands(model, ctx, wrong_counts, 3) ||
        ops->save(model, path) || ops->load(&loaded, path) ||
        pe_abstraction_model_matches_hands(loaded, ctx, same_orbits, 3)) goto done;
    status = 0;
done:
    if (ops) { ops->destroy(loaded); ops->destroy(model); }
    eval_context_destroy(ctx);
    if (*path) remove(path);
    return status;
}

static int test_checked_strength_options(void)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    EvalConfig cfg = eval_config_holdem();
    EvalContext *ctx = eval_context_create(&cfg);
    pe_abstraction_model_t *model = NULL, *loaded = NULL;
    pe_abstraction_policy_plan_t plan = {PE_ABSTRACTION_PLAN_VERSION,
        PE_ABSTRACTION_CARDS_EHS_EHS2, PE_ABSTRACTION_BOARD_EXACT,
        PE_ABSTRACTION_ACTION_EXACT, PE_TEXTURE_FILTER_NONE};
    pe_strength_cluster_opts_t options = {0}, wrong;
    mask_t board = card(8, 0) | card(9, 1) | card(10, 2) | card(11, 3) | card(12, 0);
    mask_t hands[] = {hand(0, 0, 1, 1), hand(2, 0, 3, 1)};
    char path[512] = {0};
    int status = 1;
    options.n_buckets = 5; /* The effective count is capped at two hands. */
    options.hole_cards = 2;
    options.seed = 123;
    options.max_iterations = 3;
    options.max_samples = 2;
    options.opp_samples = PE_SBK_MAX_OPP_SAMPLES + 1;
    if (!ops || !ctx || test_tmp_path(path, sizeof(path), "poker_strength_options.pe_abs")) goto done;
    if (pe_abstraction_train_plan(&model, ctx, board, hands, 2, &options, &plan) ||
        pe_abstraction_model_matches_options(model, ctx, board, 2, &plan, &options, NULL) ||
        !pe_abstraction_model_matches_hands(model, ctx, hands, 2) ||
        ops->save(model, path)) goto done;
    wrong = options;
    wrong.opp_samples = PE_SBK_MAX_OPP_SAMPLES;
    if (pe_abstraction_model_matches_options(model, ctx, board, 2, &plan, &wrong, NULL)) goto done;
    wrong = options;
    wrong.seed++;
    if (!pe_abstraction_model_matches_options(model, ctx, board, 2, &plan, &wrong, NULL) ||
        !pe_abstraction_load_options_checked(&loaded, path, ctx, board, 2, &plan, &wrong, NULL) || loaded)
        goto done;
    wrong = options; wrong.opp_samples = 17;
    if (!pe_abstraction_model_matches_options(model, ctx, board, 2, &plan, &wrong, NULL)) goto done;
    wrong = options; wrong.n_buckets = 1;
    if (!pe_abstraction_model_matches_options(model, ctx, board, 2, &plan, &wrong, NULL)) goto done;
    wrong = options; wrong.max_iterations = -1;
    if (!pe_abstraction_model_matches_options(model, ctx, board, 2, &plan, &wrong, NULL) ||
        pe_abstraction_load_options_checked(&loaded, path, ctx, board, 2, &plan, &options, NULL) ||
        pe_abstraction_model_matches_options(loaded, ctx, board, 2, &plan, &options, NULL)) goto done;
    status = 0;
done:
    if (ops) { ops->destroy(loaded); ops->destroy(model); }
    eval_context_destroy(ctx);
    if (*path) remove(path);
    return status;
}

static int test_street_plans(void)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    EvalConfig config = eval_config_omaha();
    EvalContext *ctx = eval_context_create(&config);
    pe_abstraction_street_spec_t specs[3] = {0};
    pe_abstraction_model_t *models[3] = {NULL, NULL, NULL};
    pe_abstraction_model_t *repeat[3] = {NULL, NULL, NULL};
    pe_abstraction_model_t *loaded = NULL;
    char path[512] = {0};
    mask_t hands[] = {hand4(0, 0, 1, 1, 2, 2, 3, 3),
                      hand4(4, 0, 5, 1, 6, 2, 7, 3)};
    mask_t bad_hand = hand4(0, 0, 1, 1, 2, 2, 8, 0);
    mask_t mixed_hands[] = {hands[0], card(0, 0)};
    mask_t duplicate_hands[] = {hands[0], hands[0]};
    mask_t board = card(8, 0) | card(9, 1) | card(10, 2);
    const pe_abstraction_card_policy_t cards[] = {
        PE_ABSTRACTION_CARDS_IDENTITY, PE_ABSTRACTION_CARDS_SUIT_ORBITS,
        PE_ABSTRACTION_CARDS_EHS_EHS2};
    const pe_abstraction_policy_id_t ids[] = {
        PE_ABSTRACTION_POLICY_NONE, PE_ABSTRACTION_POLICY_LOSSLESS_SUIT,
        PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2};
    int status = 1;
    if (!ops || !ctx || test_tmp_path(path, sizeof(path), "poker_eval_street_plans.pe_abs"))
        goto cleanup;
    for (size_t i = 0u; i < 3u; ++i)
    {
        specs[i].board = board;
        specs[i].hands = hands;
        specs[i].hand_count = 2u;
        specs[i].plan.version = PE_ABSTRACTION_PLAN_VERSION;
        specs[i].plan.cards = cards[i];
        specs[i].plan.board = PE_ABSTRACTION_BOARD_EXACT;
        specs[i].plan.actions = PE_ABSTRACTION_ACTION_EXACT;
        specs[i].plan.texture_filter = PE_TEXTURE_FILTER_NONE;
        specs[i].strength.n_buckets = 2;
        specs[i].strength.hole_cards = 4;
        specs[i].strength.max_samples = 2;
        specs[i].strength.opp_samples = 4;
        specs[i].strength.max_iterations = 4;
        specs[i].strength.seed = 349u;
        if (i < 2u) board |= card(11 + (int)i, 3);
    }
    if (pe_abstraction_train_streets(ctx, PE_ABSTRACTION_STREET_POSTFLOP,
                                       specs, models) ||
        pe_abstraction_train_streets(ctx, PE_ABSTRACTION_STREET_POSTFLOP,
                                       specs, repeat))
        goto cleanup;
    for (size_t i = 0u; i < 3u; ++i)
    {
        pe_abstraction_model_info_t a, b, c;
        if (pe_abstraction_model_info(models[i], &a) ||
            pe_abstraction_model_info(repeat[i], &b) ||
            a.policy_id != ids[i] || a.street_mask != (1u << i) ||
            a.fingerprint_fnv1a64 != b.fingerprint_fnv1a64 ||
            ops->bucket_of(models[i], ctx, hands[0], specs[i].board, (int)i + CFR_STREET_FLOP) < 0 ||
            ops->bucket_of(models[i], ctx, hands[0], specs[i].board, (int)i + CFR_STREET_FLOP) !=
            ops->bucket_of(repeat[i], ctx, hands[0], specs[i].board, (int)i + CFR_STREET_FLOP) ||
            ops->save(models[i], path) || ops->load(&loaded, path) ||
            pe_abstraction_model_info(loaded, &c) ||
            c.fingerprint_fnv1a64 != a.fingerprint_fnv1a64 ||
            ops->bucket_of(loaded, ctx, hands[0], specs[i].board, (int)i + CFR_STREET_FLOP) !=
            ops->bucket_of(models[i], ctx, hands[0], specs[i].board, (int)i + CFR_STREET_FLOP))
            goto cleanup;
        ops->destroy(loaded); loaded = NULL;
    }
    for (size_t i = 0u; i < 3u; ++i) {
        ops->destroy(models[i]); models[i] = NULL;
        ops->destroy(repeat[i]); repeat[i] = NULL;
    }
    if (pe_abstraction_train_streets(ctx, PE_ABSTRACTION_STREET_TURN, specs, models) ||
        models[0] || !models[1] || models[2])
        goto cleanup;
    ops->destroy(models[1]); models[1] = NULL;
    /* Reject a nonnested board before training. */
    specs[1].board = card(0, 0) | card(9, 1) | card(10, 2) | card(11, 3);
    if (!pe_abstraction_train_streets(ctx, PE_ABSTRACTION_STREET_POSTFLOP,
                                      specs, models) ||
        models[0] || models[1] || models[2])
        goto cleanup;
    specs[1].board = specs[0].board | card(11, 3);
    /* Check every hand before training, including later rows of a range. */
    specs[2].hands = mixed_hands;
    specs[2].hand_count = 2u;
    if (!pe_abstraction_train_streets(ctx, PE_ABSTRACTION_STREET_POSTFLOP,
                                      specs, models) ||
        models[0] || models[1] || models[2])
        goto cleanup;
    specs[2].hands = &bad_hand;
    specs[2].hand_count = 1u;
    specs[2].plan.cards = PE_ABSTRACTION_CARDS_IDENTITY;
    if (!pe_abstraction_train_streets(ctx, PE_ABSTRACTION_STREET_POSTFLOP,
                                      specs, models) ||
        models[0] || models[1] || models[2])
        goto cleanup;
    /* Duplicate identity rows fail in the underlying trainer after earlier
       street models have been created. */
    specs[2].hands = duplicate_hands;
    specs[2].hand_count = 2u;
    if (!pe_abstraction_train_streets(ctx, PE_ABSTRACTION_STREET_POSTFLOP,
                                      specs, models) ||
        models[0] || models[1] || models[2])
        goto cleanup;
    status = 0;
cleanup:
    if (ops) {
        ops->destroy(loaded);
        for (size_t i = 0u; i < 3u; ++i) {
            ops->destroy(models[i]); ops->destroy(repeat[i]);
        }
    }
    if (path[0]) remove(path);
    eval_context_destroy(ctx);
    return status;
}

/* A reach-weighted lift merges two source rows into one suit orbit.
   An unmapped target bucket must remain empty. */
static int test_reach_weighted_strategy_lift(void)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    EvalConfig config = eval_config_omaha();
    EvalContext *ctx = eval_context_create(&config);
    pe_abstraction_model_t *source = NULL, *target = NULL;
    pe_abstraction_model_info_t info;
    mask_t board = card(8, 0) | card(9, 0) | card(10, 0);
    mask_t next = board | card(11, 0);
    mask_t hands[] = {hand4(12, 1, 11, 2, 0, 1, 1, 2),
                      hand4(12, 2, 11, 1, 0, 2, 1, 1),
                      hand4(3, 0, 4, 1, 5, 2, 6, 3)};
    uint32_t from[2], to[2], counts[3] = {0};
    double strategy[6] = {0}, output[6] = {0}, mass[3] = {0};
    const double weights[] = {1., 3.};
    uint8_t present[] = {1u, 1u, 1u};
    int status = 1;
    if (!ops || !ctx ||
        pe_abstraction_train_with_policy(&source, ctx, board, hands, 3u, NULL,
                                         PE_ABSTRACTION_POLICY_NONE) ||
        pe_abstraction_train_with_policy(&target, ctx, next, hands, 3u, NULL,
                                         PE_ABSTRACTION_POLICY_LOSSLESS_SUIT) ||
        pe_abstraction_model_info(target, &info) || info.bucket_count != 2u ||
        pe_abstraction_lift_hands(source, target, ctx, hands, 2u,
            CFR_STREET_FLOP, CFR_STREET_TURN, from, 2u, to, 2u) ||
        from[0] == from[1] || to[0] != to[1] || from[0] >= 3u ||
        from[1] >= 3u || to[0] >= 2u)
        goto cleanup;
    {
        pe_abstraction_crosswalk_entry_t rows[2];
        size_t count = 0u;
        if (pe_abstraction_crosswalk(source, target, ctx, hands, weights, 2u,
                CFR_STREET_FLOP, CFR_STREET_TURN, rows, 2u, &count) || count != 2u ||
            rows[0].source_bucket >= rows[1].source_bucket ||
            rows[0].target_bucket != to[0] || rows[1].target_bucket != to[0] ||
            rows[0].hand_count != 1u || rows[1].hand_count != 1u ||
            rows[0].weight + rows[1].weight != 4.) goto cleanup;
    }
    strategy[2u * from[0]] = .2; strategy[2u * from[0] + 1u] = .8;
    strategy[2u * from[1]] = .8; strategy[2u * from[1] + 1u] = .2;
    if (pe_abstraction_lift_strategy(source, target, ctx, hands, weights, 2u,
            CFR_STREET_FLOP, CFR_STREET_TURN, strategy, present, 2u,
            output, 6u, mass, 3u, counts, 3u))
        goto cleanup;
    {
        size_t used = to[0], empty = 1u - used;
        if (fabs(output[2u * used] - .65) > 1e-10 ||
            fabs(output[2u * used + 1u] - .35) > 1e-10 ||
            fabs(mass[used] - 4.) > 1e-10 || counts[used] != 2u ||
            fabs(mass[empty]) > 1e-10 || counts[empty] != 0u ||
            fabs(output[2u * empty]) > 1e-10 ||
            fabs(output[2u * empty + 1u]) > 1e-10)
            goto cleanup;
    }
    {
        const uint64_t actions[] = {11u, 22u};
        const uint64_t reversed[] = {22u, 11u};
        const uint64_t duplicate[] = {11u, 11u};
        double saved_output[6], saved_mass[3];
        uint32_t saved_counts[3];
        memcpy(saved_output, output, sizeof(output));
        memcpy(saved_mass, mass, sizeof(mass));
        memcpy(saved_counts, counts, sizeof(counts));
        if (!pe_abstraction_lift_strategy_checked(source, target, ctx, hands, weights, 2u,
                CFR_STREET_FLOP, CFR_STREET_TURN, strategy, present, actions, reversed, 2u,
                output, 6u, mass, 3u, counts, 3u) ||
            !pe_abstraction_lift_strategy_checked(source, target, ctx, hands, weights, 2u,
                CFR_STREET_FLOP, CFR_STREET_TURN, strategy, present, duplicate, duplicate, 2u,
                output, 6u, mass, 3u, counts, 3u) ||
            memcmp(saved_output, output, sizeof(output)) || memcmp(saved_mass, mass, sizeof(mass)) ||
            memcmp(saved_counts, counts, sizeof(counts)) ||
            pe_abstraction_lift_strategy_checked(source, target, ctx, hands, weights, 2u,
                CFR_STREET_FLOP, CFR_STREET_TURN, strategy, present, actions, actions, 2u,
                output, 6u, mass, 3u, counts, 3u) ||
            memcmp(saved_output, output, sizeof(output)) || memcmp(saved_mass, mass, sizeof(mass)) ||
            memcmp(saved_counts, counts, sizeof(counts)))
            goto cleanup;
    }
    {
        /* The weighted products would underflow before normalization. */
        double tiny = nextafter(0.0, 1.0);
        const double tiny_weights[] = {tiny, 3.0 * tiny};
        size_t used = to[0];
        if (!(tiny > 0.0) ||
            pe_abstraction_lift_strategy(source, target, ctx, hands, tiny_weights, 2u,
                CFR_STREET_FLOP, CFR_STREET_TURN, strategy, present, 2u,
                output, 6u, mass, 3u, counts, 3u) ||
            fabs(output[2u * used] - .65) > 1e-10 ||
            fabs(output[2u * used + 1u] - .35) > 1e-10 ||
            !(fabs(mass[used] - 4.0 * tiny) <= 0.0))
            goto cleanup;
    }
    {
        /* Equal subnormal probabilities must survive averaging at normal reach. */
        double tiny = nextafter(0.0, 1.0);
        const double equal_weights[] = {1., 1.};
        size_t used = to[0];
        strategy[2u * from[0]] = strategy[2u * from[1]] = tiny;
        strategy[2u * from[0] + 1u] = strategy[2u * from[1] + 1u] = 1.;
        if (!(tiny > 0.0) ||
            pe_abstraction_lift_strategy(source, target, ctx, hands, equal_weights, 2u,
                CFR_STREET_FLOP, CFR_STREET_TURN, strategy, present, 2u,
                output, 6u, mass, 3u, counts, 3u) ||
            !(fabs(output[2u * used] - tiny) <= 0.0))
            goto cleanup;
        strategy[2u * from[0]] = .2; strategy[2u * from[0] + 1u] = .8;
        strategy[2u * from[1]] = .8; strategy[2u * from[1] + 1u] = .2;
    }
    present[from[0]] = 0u;
    {
        double saved_output[6], saved_mass[3];
        uint32_t saved_counts[3];
        for (size_t i = 0; i < 6; ++i) output[i] = -7. - (double)i;
        for (size_t i = 0; i < 3; ++i) { mass[i] = -9. - (double)i; counts[i] = 77u + (uint32_t)i; }
        memcpy(saved_output, output, sizeof(output)); memcpy(saved_mass, mass, sizeof(mass));
        memcpy(saved_counts, counts, sizeof(counts));
        if (!pe_abstraction_lift_strategy(source, target, ctx, hands, weights, 2u,
                CFR_STREET_FLOP, CFR_STREET_TURN, strategy, present, 2u,
                output, 6u, mass, 3u, counts, 3u) ||
            memcmp(saved_output, output, sizeof(output)) || memcmp(saved_mass, mass, sizeof(mass)) ||
            memcmp(saved_counts, counts, sizeof(counts))) goto cleanup;
    }
    status = 0;
cleanup:
    if (ops) { ops->destroy(source); ops->destroy(target); }
    eval_context_destroy(ctx);
    return status;
}

/* Cross-rule identity mapping preserves hand IDs only. It cannot certify
   equivalent payoffs between high and hi/lo games. */
static int test_cross_rule_identity_lift(void)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    EvalConfig high_config = eval_config_omaha();
    EvalConfig split_config = eval_config_omaha();
    EvalContext *high = NULL, *split = NULL;
    pe_abstraction_model_t *flop = NULL, *turn = NULL, *suit = NULL;
    mask_t board = card(8, 0) | card(9, 1) | card(10, 2);
    mask_t next = board | card(11, 3);
    mask_t hands[] = {hand4(0, 0, 1, 1, 2, 2, 3, 3),
                      hand4(4, 0, 5, 1, 6, 2, 7, 3)};
    uint32_t source[2] = {UINT32_MAX, UINT32_MAX};
    uint32_t target[2] = {UINT32_MAX, UINT32_MAX};
    int status = 1;
    split_config.rules = EVAL_RULES_OMAHA8;
    high = eval_context_create(&high_config);
    split = eval_context_create(&split_config);
    if (!ops || !high || !split ||
        pe_abstraction_train_with_policy(&flop, high, board, hands, 2u, NULL,
                                         PE_ABSTRACTION_POLICY_NONE) ||
        pe_abstraction_train_with_policy(&turn, split, next, hands, 2u, NULL,
                                         PE_ABSTRACTION_POLICY_NONE) ||
        pe_abstraction_train_with_policy(&suit, high, board, hands, 2u, NULL,
                                         PE_ABSTRACTION_POLICY_LOSSLESS_SUIT))
        goto cleanup;
    if (pe_abstraction_lift_hands(flop, turn, high, hands, 2u,
            CFR_STREET_FLOP, CFR_STREET_TURN, source, 2u, target, 2u))
        goto cleanup;
    {
        const mask_t repeated[] = {hands[1], hands[0], hands[1]};
        const mask_t reordered[] = {hands[1], hands[1], hands[0]};
        const double weights[] = {2., 0., 3.};
        const double reordered_weights[] = {3., 2., 0.};
        const double invalid[] = {2., -1., 3.};
        pe_abstraction_crosswalk_entry_t rows[3], again[3];
        size_t required = 99u, count = 0u;
        if (pe_abstraction_crosswalk(flop, turn, high, repeated, weights, 3u,
                CFR_STREET_FLOP, CFR_STREET_TURN, NULL, 0u, &required) || required != 2u ||
            pe_abstraction_crosswalk(flop, turn, high, repeated, weights, 3u,
                CFR_STREET_FLOP, CFR_STREET_TURN, rows, 3u, &count) || count != required ||
            pe_abstraction_crosswalk(flop, turn, high, reordered, reordered_weights, 3u,
                CFR_STREET_FLOP, CFR_STREET_TURN, again, 3u, &count)) goto cleanup;
        for (size_t i = 0u; i < count; ++i)
            if (rows[i].source_bucket != again[i].source_bucket ||
                rows[i].target_bucket != again[i].target_bucket ||
                rows[i].hand_count != again[i].hand_count || rows[i].weight != again[i].weight ||
                (i && rows[i-1].source_bucket >= rows[i].source_bucket)) goto cleanup;
        if (rows[0].hand_count + rows[1].hand_count != 3u ||
            rows[0].weight + rows[1].weight != 5.) goto cleanup;
        rows[0].weight = -1.;
        count = 99u;
        if (!pe_abstraction_crosswalk(flop, turn, high, repeated, weights, 3u,
                CFR_STREET_FLOP, CFR_STREET_TURN, rows, 1u, &count) ||
            !pe_abstraction_crosswalk(flop, turn, high, repeated, invalid, 3u,
                CFR_STREET_FLOP, CFR_STREET_TURN, rows, 3u, &count) ||
            rows[0].weight != -1. || count != 99u) goto cleanup;
    }
    {
        const uint64_t actions[] = {1u, 2u};
        const double weights[] = {1., 1.};
        const double strategy[] = {1., 0., 0., 1.};
        double output[] = {-1., -1., -1., -1.}, mass[] = {-1., -1.};
        uint32_t counts[] = {99u, 99u};
        if (!pe_abstraction_lift_strategy_checked(flop, turn, high, hands, weights, 2u,
                CFR_STREET_FLOP, CFR_STREET_TURN, strategy, NULL, actions, actions, 2u,
                output, 4u, mass, 2u, counts, 2u) ||
            output[0] != -1. || output[3] != -1. || mass[0] != -1. || mass[1] != -1. ||
            counts[0] != 99u || counts[1] != 99u)
            goto cleanup;
    }
    for (size_t i = 0u; i < 2u; ++i)
        if ((int)source[i] != ops->bucket_of(flop, high, hands[i], board, CFR_STREET_FLOP) ||
            (int)target[i] != ops->bucket_of(turn, split, hands[i], next, CFR_STREET_TURN))
            goto cleanup;
    /* A suit model cannot cross rules, even if its buckets happen to match. */
    source[0] = source[1] = target[0] = target[1] = UINT32_MAX;
    if (!pe_abstraction_lift_hands(suit, turn, high, hands, 2u,
            CFR_STREET_FLOP, CFR_STREET_TURN, source, 2u, target, 2u) ||
        source[0] != UINT32_MAX || source[1] != UINT32_MAX ||
        target[0] != UINT32_MAX || target[1] != UINT32_MAX)
        goto cleanup;
    status = 0;
cleanup:
    if (ops) {
        ops->destroy(flop); ops->destroy(turn); ops->destroy(suit);
    }
    eval_context_destroy(high); eval_context_destroy(split);
    return status;
}

static int test_plo56_identity_streets(void)
{
    const pe_abstraction_ops_t *ops = pe_abstraction_ops();
    EvalConfig config = eval_config_omaha();
    EvalContext *ctx = eval_context_create(&config);
    pe_abstraction_model_t *models[3] = {NULL, NULL, NULL};
    pe_abstraction_street_spec_t specs[3] = {0};
    mask_t hands[2], boards[3];
    uint32_t source[2], target[2];
    int status = 1;
    if (!ops || !ctx) goto cleanup;
    boards[0] = card(8, 0) | card(9, 1) | card(10, 2);
    boards[1] = boards[0] | card(11, 3);
    boards[2] = boards[1] | card(12, 3);
    /* Positive controls use the same street trainer with four-card hands. */
    {
        mask_t control_hands[] = {hand4(0, 0, 1, 1, 2, 2, 3, 3),
                                  hand4(4, 0, 5, 1, 6, 2, 7, 3)};
        const pe_abstraction_card_policy_t policies[] = {
            PE_ABSTRACTION_CARDS_SUIT_ORBITS, PE_ABSTRACTION_CARDS_EHS_EHS2};
        const pe_abstraction_policy_id_t ids[] = {
            PE_ABSTRACTION_POLICY_LOSSLESS_SUIT, PE_ABSTRACTION_POLICY_STRENGTH_EHS_EHS2};
        pe_abstraction_street_spec_t control[3] = {0};
        control[0].board = boards[0];
        control[0].hands = control_hands;
        control[0].hand_count = 2;
        control[0].plan.version = PE_ABSTRACTION_PLAN_VERSION;
        control[0].plan.board = PE_ABSTRACTION_BOARD_EXACT;
        control[0].plan.actions = PE_ABSTRACTION_ACTION_EXACT;
        control[0].strength.n_buckets = 2;
        control[0].strength.hole_cards = 4;
        control[0].strength.max_samples = 2;
        control[0].strength.opp_samples = 4;
        control[0].strength.max_iterations = 4;
        control[0].strength.seed = 349;
        for (size_t i = 0; i < 2; ++i)
        {
            pe_abstraction_model_info_t info;
            control[0].plan.cards = policies[i];
            if (pe_abstraction_train_streets(ctx, PE_ABSTRACTION_STREET_FLOP,
                                            control, models) ||
                !models[0] || pe_abstraction_model_info(models[0], &info) ||
                info.policy_id != ids[i])
                goto cleanup;
            ops->destroy(models[0]); models[0] = NULL;
        }
    }
    for (int cards = 5; cards <= 6; ++cards)
    {
        hands[0] = hand4(0, 0, 1, 1, 2, 2, 3, 3) | card(12, 0);
        hands[1] = hand4(4, 0, 5, 1, 6, 2, 7, 3) | card(12, 1);
        if (cards == 6) {
            hands[0] |= card(12, 2);
            hands[1] |= card(11, 2);
        }
        for (size_t i = 0; i < 3; ++i)
        {
            specs[i].board = boards[i];
            specs[i].hands = hands;
            specs[i].hand_count = 2;
            specs[i].plan.version = PE_ABSTRACTION_PLAN_VERSION;
            specs[i].plan.cards = PE_ABSTRACTION_CARDS_IDENTITY;
            specs[i].plan.board = PE_ABSTRACTION_BOARD_EXACT;
            specs[i].plan.actions = PE_ABSTRACTION_ACTION_EXACT;
        }
        if (pe_abstraction_train_streets(ctx, PE_ABSTRACTION_STREET_POSTFLOP,
                                         specs, models) ||
            pe_abstraction_lift_hands(models[0], models[2], ctx, hands, 2,
                CFR_STREET_FLOP, CFR_STREET_RIVER, source, 2, target, 2))
            goto cleanup;
        for (size_t i = 0; i < 2; ++i)
            if ((int)source[i] != ops->bucket_of(models[0], ctx, hands[i],
                    boards[0], CFR_STREET_FLOP) ||
                (int)target[i] != ops->bucket_of(models[2], ctx, hands[i],
                    boards[2], CFR_STREET_RIVER))
                goto cleanup;
        for (size_t i = 0; i < 3; ++i) {
            ops->destroy(models[i]); models[i] = NULL;
        }
        /* Suit orbits support these widths on every street. */
        for (size_t i = 0; i < 3; ++i)
            specs[i].plan.cards = PE_ABSTRACTION_CARDS_SUIT_ORBITS;
        if (pe_abstraction_train_streets(ctx, PE_ABSTRACTION_STREET_POSTFLOP,
                                         specs, models) ||
            pe_abstraction_lift_hands(models[0], models[2], ctx, hands, 2,
                CFR_STREET_FLOP, CFR_STREET_RIVER, source, 2, target, 2))
            goto cleanup;
        for (size_t i = 0; i < 2; ++i)
            if ((int)source[i] != ops->bucket_of(models[0], ctx, hands[i],
                    boards[0], CFR_STREET_FLOP) ||
                (int)target[i] != ops->bucket_of(models[2], ctx, hands[i],
                    boards[2], CFR_STREET_RIVER))
                goto cleanup;
        for (size_t i = 0; i < 3; ++i) {
            ops->destroy(models[i]); models[i] = NULL;
        }
        /* Strength clustering remains limited to two or four cards. */
        specs[0].plan.cards = PE_ABSTRACTION_CARDS_EHS_EHS2;
        specs[0].strength.hole_cards = cards;
        if (!pe_abstraction_train_streets(ctx, PE_ABSTRACTION_STREET_FLOP,
                                         specs, models) || models[0])
            goto cleanup;
    }
    status = 0;
cleanup:
    if (ops) for (size_t i = 0; i < 3; ++i) ops->destroy(models[i]);
    eval_context_destroy(ctx);
    return status;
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
    if (test_training_memory_estimate() != 0) {
        fprintf(stderr, "abstraction training memory estimate failed\n");
        return 1;
    }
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
    if (test_checked_strength_options() != 0) {
        fprintf(stderr, "checked strength options failed\n");
        return 1;
    }
    if (test_checked_hand_multisets() != 0) {
        fprintf(stderr, "FAIL: checked training hand multisets\n");
        return 1;
    }
    if (test_checked_model_load() != 0) {
        fprintf(stderr, "checked abstraction model load failed\n");
        eval_context_destroy(ctx);
        return 1;
    }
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
    if (test_street_plans() != 0) {
        fprintf(stderr, "per-street abstraction plans failed\n");
        eval_context_destroy(ctx);
        return 1;
    }
    if (test_reach_weighted_strategy_lift() != 0) {
        fprintf(stderr, "reach-weighted strategy lift failed\n");
        eval_context_destroy(ctx);
        return 1;
    }
    if (test_cross_rule_identity_lift() != 0) {
        fprintf(stderr, "cross-rule identity mapping failed\n");
        eval_context_destroy(ctx);
        return 1;
    }
    if (test_plo56_identity_streets() != 0) {
        fprintf(stderr, "PLO5/6 identity street mappings failed\n");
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
