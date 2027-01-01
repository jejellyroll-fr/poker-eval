/* API-04: portable checkpoint round-trip over the storage port. */

#include <poker_eval/solver/pe_persist.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_storage.h>
#include <poker_eval/solver/pe_traversal.h>

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int failures;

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

static int terminal_game(const void *state, void *user)
{
    (void)state;
    (void)user;
    return 1;
}

static int acting_game(const void *state, void *user)
{
    (void)state;
    (void)user;
    return 0;
}

static uint16_t actions_game(const void *state, void *user)
{
    (void)state;
    (void)user;
    return 0u;
}

static const void *apply_game(const void *state, uint16_t action, void *user)
{
    (void)state;
    (void)action;
    (void)user;
    return NULL;
}

/* One-step stub for the deep round-trip: P0 acts once with two actions and
 * pays 0.0 versus 1.0, so the traversal trains asymmetric regrets. */
static int deep_terminal(const void *state, void *user)
{
    return state != user;
}

static uint16_t deep_actions(const void *state, void *user)
{
    return state == user ? 2u : 0u;
}

static uint64_t deep_key(const void *state, void *user)
{
    (void)state;
    (void)user;
    return 0x1234u;
}

static const void *deep_apply(const void *state, uint16_t action, void *user)
{
    return state == user
        ? (const void *)((const char *)user + 1 + action)
        : NULL;
}

static int deep_values(const void *state, const pe_reach_vec_t *reach,
                       pe_value_vec_t *out_values, uint8_t players, void *user)
{
    size_t combo;
    double value;
    (void)reach;
    (void)user;
    if (!state || !out_values || players != 2u)
        return -1;
    value = state == (const void *)((const char *)user + 1) ? 0.0 : 1.0;
    for (combo = 0u; combo < out_values[0].n; ++combo)
    {
        out_values[0].v[combo] = value;
        out_values[1].v[combo] = -value;
    }
    return 0;
}

#define CHECK(condition, ...)                                      \
    do                                                             \
    {                                                              \
        if (!(condition))                                          \
        {                                                          \
            fprintf(stderr, "FAILED %s:%d: ", __FILE__, __LINE__); \
            fprintf(stderr, __VA_ARGS__);                          \
            fputc('\n', stderr);                                   \
            failures++;                                             \
        }                                                          \
    } while (0)

int main(void)
{
    const char *path = test_tmp_path("poker_eval_checkpoint_v2_test.bin");
    const pe_storage_ops_t *ops = pe_storage_ram_ops();
    const pe_persist_ops_t *persist = pe_persist_checkpoint_ops();
    pe_solver_config_t config = pe_solver_config_default();
    pe_persist_target_t target = {path, 0x11112222u, 0x33334444u};
    pe_persist_source_t source = {path, 0x11112222u, 0x33334444u};
    void *left = NULL;
    void *right = NULL;
    pe_infoset_id_t left_id;
    pe_infoset_id_t right_id;
    uint64_t iteration = 0u;
    uint64_t key = 0u;
    uint16_t actions = 0u;
    pe_combo_count_t combos = 0u;
    uint8_t flags = 0u;
    size_t length = 0u;
    double *regret;
    double *average;
    const double *restored_regret;
    const double *restored_average;

    config.problem.expected_infosets = 1u;
    config.problem.expected_actions = 2u;
    config.problem.expected_combos = 2u;
    /* Issue #274: the BR settings are hashed only where the sampled lane
       measures through them, so the fixtures that exercise that hashing have
       to sit on the sampled lane. The library default is the opposite case
       (CUSTOM + FULL_SCALAR, the vector lane) and is asserted separately. */
    config.algorithm.traversal = PE_TRAVERSAL_EXTERNAL_SAMPLING;
    CHECK(path != NULL && ops != NULL && persist != NULL,
          "checkpoint dependencies unavailable");
    if (!path)
        return 1;
    CHECK(ops->create(&left, 1u) == 0 && ops->create(&right, 1u) == 0,
          "storage creation failed");
    if (!left || !right)
        goto done;

    left_id = ops->resolve(left, 0xfeedu, 2u, 2u, 3);
    CHECK(left_id != PE_INFOSET_ID_INVALID, "infoset resolution failed");
    if (left_id == PE_INFOSET_ID_INVALID)
        goto done;
    regret = ops->values(left, left_id, PE_VALUES_REGRET, &length);
    CHECK(regret != NULL && length == 4u, "regret slab shape is incorrect");
    if (!regret)
        goto done;
    regret[0] = 1.0;
    regret[1] = -2.0;
    regret[2] = 3.5;
    regret[3] = 4.25;
    average = ops->values(left, left_id, PE_VALUES_AVERAGE, &length);
    CHECK(average != NULL && length == 4u, "average slab shape is incorrect");
    if (!average)
        goto done;
    average[0] = 0.25;
    average[1] = 0.75;
    average[2] = 0.6;
    average[3] = 0.4;
    CHECK(ops->set_flags(left, left_id, 0x05u, 0u) == 0,
          "setting infoset flags failed");
    CHECK(persist->save(NULL, &target, &config, ops, left, 500u) == 0,
          "checkpoint save failed");
    CHECK(persist->load(NULL, &source, &config, ops, right, &iteration) == 0,
          "checkpoint load failed");
    CHECK(iteration == 500u, "restored iteration is %llu",
          (unsigned long long)iteration);

    right_id = ops->find(right, 0xfeedu);
    CHECK(right_id != PE_INFOSET_ID_INVALID, "restored infoset was not indexed");
    if (right_id == PE_INFOSET_ID_INVALID)
        goto done;
    CHECK(ops->key_at(right, right_id, &key) == 0 && key == 0xfeedu,
          "restored key is incorrect");
    CHECK(ops->shape(right, right_id, &actions, &combos, NULL) == 0 &&
              actions == 2u && combos == 2u,
          "restored shape is incorrect");
    CHECK(ops->get_flags(right, right_id, &flags) == 0 && flags == 0x05u,
          "restored flags are incorrect");
    restored_regret = ops->values_const(right, right_id, PE_VALUES_REGRET,
                                        &length);
    restored_average = ops->values_const(right, right_id, PE_VALUES_AVERAGE,
                                         NULL);
    CHECK(restored_regret != NULL && restored_average != NULL && length == 4u,
          "restored value slabs are unavailable");
    if (restored_regret && restored_average)
    {
        CHECK(fabs(restored_regret[2] - 3.5) < 1e-15 &&
                  fabs(restored_average[1] - 0.75) < 1e-15,
              "restored values changed during round-trip");
    }
    {
        void *mismatch = NULL;
        pe_persist_source_t wrong_tree = source;
        wrong_tree.tree_hash ^= 1u;
        CHECK(ops->create(&mismatch, 1u) == 0,
              "mismatch destination creation failed");
        if (mismatch)
        {
            CHECK(persist->load(NULL, &wrong_tree, &config, ops, mismatch,
                                &iteration) != 0,
                  "checkpoint with a different tree hash was accepted");
            ops->destroy(mismatch);
        }
    }
    /* Issue #271: the BR priority policy is hashed only where it is in
       effect. Over a disabled BR evaluation it is inert, so adding it must
       not refuse the resume; over an enabled one it changes the draws, so
       changing it must. */
    {
        pe_solver_config_t inert = config;
        pe_solver_config_t disabled = config;
        pe_solver_config_t sampled = config;
        pe_solver_config_t prioritised;
        void *probe = NULL;
        /* Issue #274: the default configuration enables the confidence-guided
           evaluation, so "disabled" has to say so explicitly. It saves its
           own checkpoint, because the compatibility hash of a disabled
           evaluation differs from the default's. */
        disabled.br_sampling.max_samples = 0u;
        CHECK(persist->save(NULL, &target, &disabled, ops, left, 500u) == 0,
              "disabled-evaluation checkpoint save failed");
        inert.br_sampling.max_samples = 0u;
        inert.br_priority.policy = PE_WORK_SCHED_UNCERTAINTY_AWARE;
        CHECK(ops->create(&probe, 1u) == 0, "priority probe creation failed");
        if (probe)
        {
            CHECK(persist->load(NULL, &source, &inert, ops, probe,
                                &iteration) == 0,
                  "an inert BR priority policy refused the resume");
            ops->destroy(probe);
            probe = NULL;
        }
        sampled.br_sampling.max_samples = 64u;
        prioritised = sampled;
        prioritised.br_priority.policy = PE_WORK_SCHED_UNCERTAINTY_AWARE;
        /* EXACT never runs the sampled BR: the policy is inert there too. */
        {
            pe_solver_config_t exact = sampled;
            pe_solver_config_t exact_prioritised;
            exact.br_mode = PE_BR_EXACT;
            exact_prioritised = exact;
            exact_prioritised.br_priority.policy =
                PE_WORK_SCHED_UNCERTAINTY_AWARE;
            CHECK(persist->save(NULL, &target, &exact, ops, left, 500u) == 0,
                  "exact checkpoint save failed");
            CHECK(ops->create(&probe, 1u) == 0,
                  "priority probe creation failed");
            if (probe)
            {
                CHECK(persist->load(NULL, &source, &exact_prioritised, ops,
                                    probe, &iteration) == 0,
                      "a BR priority policy under exact BR refused the "
                      "resume");
                ops->destroy(probe);
                probe = NULL;
            }
            /* Issue #274: the sampling config is inert under EXACT for the
               same reason. An exact checkpoint written under the new default
               (max_samples = 64) must resume under an exact config carrying
               the historical opt-out (max_samples = 0), or every exact
               checkpoint made before the default changed would be refused
               over fields EXACT never reads. */
            {
                pe_solver_config_t exact_sampling_off = exact;
                exact_sampling_off.br_sampling.max_samples = 0u;
                CHECK(ops->create(&probe, 1u) == 0,
                      "sampling probe creation failed");
                if (probe)
                {
                    CHECK(persist->load(NULL, &source, &exact_sampling_off,
                                        ops, probe, &iteration) == 0,
                          "an inert BR sampling config under exact BR refused "
                          "the resume");
                    ops->destroy(probe);
                    probe = NULL;
                }
            }
        }
        CHECK(persist->save(NULL, &target, &sampled, ops, left, 500u) == 0,
              "sampled checkpoint save failed");
        CHECK(ops->create(&probe, 1u) == 0, "priority probe creation failed");
        if (probe)
        {
            CHECK(persist->load(NULL, &source, &prioritised, ops, probe,
                                &iteration) != 0,
                  "a BR priority policy in effect was not hashed");
            ops->destroy(probe);
            probe = NULL;
        }
        /* Converse of the exact case: over an enabled sampled evaluation the
           sampling config does shape the draws, so the historical opt-out
           must refuse a checkpoint that hashed the default. */
        CHECK(ops->create(&probe, 1u) == 0, "sampling probe creation failed");
        if (probe)
        {
            pe_solver_config_t sampled_off = sampled;
            sampled_off.br_sampling.max_samples = 0u;
            CHECK(persist->load(NULL, &source, &sampled_off, ops, probe,
                                &iteration) != 0,
                  "the historical opt-out was not hashed under a sampled BR");
            ops->destroy(probe);
        }
        CHECK(persist->save(NULL, &target, &config, ops, left, 500u) == 0,
              "checkpoint re-save failed");
    }
    /* Issue #274: a full-tree traversal never runs the sampled best response
       at all -- pe_solver_run_vector measures with
       pe_best_response_vector_config_default() and records PE_BR_EXACT -- so
       both the sampling settings and the priority policy are inert there.
       The library default is exactly this case, which is why neither field
       may be hashed on the vector lane: an otherwise identical full-tree
       checkpoint written before the default moved would otherwise be refused
       over settings the resume never reads. */
    {
        pe_solver_config_t full_tree = config;
        pe_solver_config_t full_tree_tuned;
        void *probe = NULL;

        full_tree.algorithm.traversal = PE_TRAVERSAL_FULL_SCALAR;
        full_tree.br_sampling.max_samples = PE_BR_SAMPLING_DEFAULT_MAX_SAMPLES;
        CHECK(persist->save(NULL, &target, &full_tree, ops, left, 500u) == 0,
              "full-tree checkpoint save failed");
        full_tree_tuned = full_tree;
        full_tree_tuned.br_sampling.max_samples = 0u;
        full_tree_tuned.br_priority.policy = PE_WORK_SCHED_UNCERTAINTY_AWARE;
        CHECK(ops->create(&probe, 1u) == 0, "full-tree probe creation failed");
        if (probe)
        {
            CHECK(persist->load(NULL, &source, &full_tree_tuned, ops, probe,
                                &iteration) == 0,
                  "an inert BR configuration under a full-tree traversal "
                  "refused the resume");
            ops->destroy(probe);
        }
        CHECK(persist->save(NULL, &target, &config, ops, left, 500u) == 0,
              "checkpoint re-save failed");
    }
    /* The traversal that runs is the one the preset expands to, not the
       configured field: any preset but CUSTOM stamps its own over it. A
       predicate reading the raw field would call a live sampling config
       inert here and let a resume change the recorded numbers in silence. */
    {
        pe_solver_config_t named = config;
        pe_solver_config_t named_off;
        void *probe = NULL;

        named.algorithm.preset = PE_PRESET_EXTERNAL_MCCFR;
        /* Overridden by the preset; set to the vector lane on purpose. */
        named.algorithm.traversal = PE_TRAVERSAL_FULL_SCALAR;
        named.br_sampling.max_samples = PE_BR_SAMPLING_DEFAULT_MAX_SAMPLES;
        CHECK(persist->save(NULL, &target, &named, ops, left, 500u) == 0,
              "preset checkpoint save failed");
        named_off = named;
        named_off.br_sampling.max_samples = 0u;
        CHECK(ops->create(&probe, 1u) == 0, "preset probe creation failed");
        if (probe)
        {
            CHECK(persist->load(NULL, &source, &named_off, ops, probe,
                                &iteration) != 0,
                  "a live BR sampling config under a preset that expands to a "
                  "sampled traversal was not hashed");
            ops->destroy(probe);
        }
        CHECK(persist->save(NULL, &target, &config, ops, left, 500u) == 0,
              "checkpoint re-save failed");
    }
    {
        FILE *corrupt = fopen(path, "r+b");
        void *corrupt_storage = NULL;
        int corrupt_byte;
        CHECK(corrupt != NULL, "corruption fixture could not be opened");
        if (corrupt)
        {
            CHECK(fseek(corrupt, 64L, SEEK_SET) == 0,
                  "corruption fixture seek failed");
            corrupt_byte = fgetc(corrupt);
            CHECK(corrupt_byte != EOF && fseek(corrupt, 64L, SEEK_SET) == 0,
                  "corruption fixture read failed");
            if (corrupt_byte != EOF)
                fputc(corrupt_byte ^ 1, corrupt);
            fclose(corrupt);
        }
        CHECK(ops->create(&corrupt_storage, 1u) == 0,
              "corruption destination creation failed");
        if (corrupt_storage)
        {
            CHECK(persist->load(NULL, &source, &config, ops, corrupt_storage,
                                &iteration) != 0,
                  "corrupted checkpoint was accepted");
            ops->destroy(corrupt_storage);
        }
    }

    /* API-04 keeps the legacy CFRCHKPT v1 stream readable. Its records are
       scalar, so the compatibility path maps each one to combo_count == 1. */
    ops->destroy(right);
    right = NULL;
    {
        FILE *legacy = fopen(path, "wb");
        const uint32_t version = 1u;
        const uint32_t reserved = 0u;
        const uint64_t capacity = 8u;
        const uint64_t entries = 1u;
        const uint64_t legacy_iteration = 12u;
        const uint64_t legacy_key = 0xbeefu;
        const uint32_t legacy_actions = 2u;
        const double legacy_ev = 0.0;
        const uint64_t legacy_samples = 0u;
        const double legacy_regret[] = {2.0, -1.0};
        const double legacy_average[] = {0.4, 0.6};
        CHECK(legacy != NULL, "legacy checkpoint creation failed");
        if (!legacy)
            goto done;
        fwrite("CFRCHKPT", 8u, 1u, legacy);
        fwrite(&version, sizeof(version), 1u, legacy);
        fwrite(&reserved, sizeof(reserved), 1u, legacy);
        fwrite(&capacity, sizeof(capacity), 1u, legacy);
        fwrite(&entries, sizeof(entries), 1u, legacy);
        fwrite(&legacy_iteration, sizeof(legacy_iteration), 1u, legacy);
        fwrite(&legacy_key, sizeof(legacy_key), 1u, legacy);
        fwrite(&legacy_actions, sizeof(legacy_actions), 1u, legacy);
        fwrite(&legacy_ev, sizeof(legacy_ev), 1u, legacy);
        fwrite(&legacy_samples, sizeof(legacy_samples), 1u, legacy);
        fwrite(legacy_regret, sizeof(legacy_regret), 1u, legacy);
        fwrite(legacy_average, sizeof(legacy_average), 1u, legacy);
        fclose(legacy);
    }
    CHECK(ops->create(&right, 1u) == 0, "legacy destination creation failed");
    if (right)
    {
        right_id = PE_INFOSET_ID_INVALID;
        CHECK(persist->load(NULL, &source, &config, ops, right, &iteration) == 0 &&
                  iteration == 12u,
              "legacy checkpoint load failed");
        right_id = ops->find(right, 0xbeefu);
        CHECK(right_id != PE_INFOSET_ID_INVALID &&
                  ops->shape(right, right_id, &actions, &combos, NULL) == 0 &&
                  actions == 2u && combos == 1u,
                  "legacy checkpoint shape was not adapted to scalar storage");
    }

    {
        static char root;
        pe_solver_config_t solver_config = pe_solver_config_default();
        pe_solver_deps_t deps = pe_solver_deps_default();
        pe_vector_game_t game;
        pe_solver_t *first;
        pe_solver_t *resumed;
        pe_progress_t progress;
        memset(&game, 0, sizeof(game));
        game.root = &root;
        game.user = &root;
        game.player_count = 2u;
        game.combo_count = 1u;
        game.is_terminal = terminal_game;
        game.acting_player = acting_game;
        game.action_count = actions_game;
        game.apply_action = apply_game;
        solver_config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        solver_config.max_iterations = 2u;
        solver_config.problem.expected_infosets = 1u;
        solver_config.problem.expected_actions = 1u;
        solver_config.problem.expected_combos = 1u;
        deps.vector_game = &game;
        deps.persist = persist;
        first = pe_solver_create(&solver_config, &deps);
        CHECK(first != NULL && pe_solver_run(first) == PE_SOLVER_OK,
              "solver checkpoint source did not complete");
        if (first)
        {
            CHECK(pe_solver_save(first, &target) == PE_SOLVER_OK,
                  "solver save API failed");
            pe_solver_destroy(first);
        }
        /* Execution policy and the later run target do not change the
           persisted mathematical state and must remain resume-compatible. */
        solver_config.execution.precision = PE_PREC_F32;
        solver_config.execution.terminal_batch_size = 4u;
        solver_config.max_iterations = 4u;
        resumed = pe_solver_create(&solver_config, &deps);
        CHECK(resumed != NULL, "solver resume creation failed");
        if (resumed)
        {
            pe_solver_status_t load_status = pe_solver_load(resumed, &source);
            pe_solver_status_t run_status = PE_SOLVER_ERR_INVALID_STATE;
            pe_solver_status_t progress_status = PE_SOLVER_ERR_INVALID_STATE;
            CHECK(load_status == PE_SOLVER_OK, "solver load API failed (%d)",
                  (int)load_status);
            if (load_status == PE_SOLVER_OK)
            {
                run_status = pe_solver_run(resumed);
                progress_status = pe_solver_progress(resumed, &progress);
            }
            CHECK(run_status == PE_SOLVER_OK &&
                      progress_status == PE_SOLVER_OK && progress.complete &&
                      progress.iteration == 4u,
                  "loaded solver did not resume to the later configured iteration "
                  "(run=%d progress=%d iteration=%llu complete=%d)",
                  (int)run_status, (int)progress_status,
                  (unsigned long long)progress.iteration, progress.complete);
            pe_solver_destroy(resumed);
        }
    }

    /* Save/load over a RECOMPUTE_DEEP solver (ISS-235). Deep drops the
       recomputable decoded spans at every iteration boundary, flushing them
       byte-exact into the resident compact arrays first, so a checkpoint
       serializes the retained layer. The strategy views a resumed solver
       renders must match the views the deep run rendered, bit for bit. */
    {
        static char deep_root;
        pe_solver_config_t deep_config = pe_solver_config_default();
        pe_solver_deps_t deep_deps = pe_solver_deps_default();
        pe_vector_game_t deep_game;
        pe_solver_t *deep;
        pe_solver_t *resumed;
        pe_strategy_query_t deep_query = {0u};
        pe_strategy_view_t deep_view;
        pe_progress_t restored_progress;
        double rendered[2] = {0.0, 0.0};

        memset(&deep_game, 0, sizeof(deep_game));
        deep_game.root = &deep_root;
        deep_game.user = &deep_root;
        deep_game.player_count = 2u;
        deep_game.combo_count = 1u;
        deep_game.is_terminal = deep_terminal;
        deep_game.acting_player = acting_game;
        deep_game.action_count = deep_actions;
        deep_game.infoset_key = deep_key;
        deep_game.apply_action = deep_apply;
        deep_game.terminal_values = deep_values;
        deep_config.algorithm.traversal = PE_TRAVERSAL_FULL_VECTOR;
        deep_config.execution.precision = PE_PREC_F32;
        deep_config.execution.storage_policy = PE_STORAGE_RECOMPUTE_DEEP;
        deep_config.max_iterations = 2u;
        deep_config.problem.expected_infosets = 1u;
        deep_config.problem.expected_actions = 2u;
        deep_config.problem.expected_combos = 1u;
        deep_deps.vector_game = &deep_game;
        deep_deps.persist = persist;

        deep = pe_solver_create(&deep_config, &deep_deps);
        CHECK(deep != NULL && pe_solver_run(deep) == PE_SOLVER_OK,
              "deep solver did not complete");
        if (deep)
        {
            CHECK(pe_solver_strategy(deep, &deep_query, &deep_view) ==
                      PE_SOLVER_OK &&
                      deep_view.count == 2u && deep_view.values != NULL,
                  "deep run rendered no strategy view");
            if (deep_view.count == 2u && deep_view.values)
            {
                /* The one-step stub trains asymmetric regrets, so the solved
                   view must not have collapsed to the initial uniform policy. */
                rendered[0] = deep_view.values[0];
                rendered[1] = deep_view.values[1];
                CHECK(fabs(rendered[0] - 0.5) > 1e-12 || fabs(rendered[1] - 0.5) > 1e-12,
                      "deep strategy view collapsed to uniform (%.17g/%.17g)",
                      rendered[0], rendered[1]);
            }
            CHECK(pe_solver_save(deep, &target) == PE_SOLVER_OK,
                  "deep solver save API failed");
            pe_solver_destroy(deep);
        }
        resumed = pe_solver_create(&deep_config, &deep_deps);
        CHECK(resumed != NULL, "deep resume creation failed");
        if (resumed)
        {
            pe_solver_status_t load_status = pe_solver_load(resumed, &source);
            CHECK(load_status == PE_SOLVER_OK, "deep solver load API failed (%d)",
                  (int)load_status);
            if (load_status == PE_SOLVER_OK)
            {
                pe_strategy_view_t restored;
                /* Views require a completed iteration count, and the restored
                   count already equals the configured limit, so the resume
                   trains nothing: the rendered view is pure restored state. */
                CHECK(pe_solver_run(resumed) == PE_SOLVER_OK &&
                          pe_solver_progress(resumed, &restored_progress) ==
                              PE_SOLVER_OK &&
                          restored_progress.complete,
                      "resumed deep solver did not complete");
                CHECK(pe_solver_strategy(resumed, &deep_query, &restored) ==
                          PE_SOLVER_OK &&
                          restored.count == 2u && restored.values != NULL,
                      "resumed deep solver rendered no strategy view");
                if (restored.count == 2u && restored.values)
                {
                    CHECK(fabs(restored.values[0] - rendered[0]) < 1e-15 &&
                              fabs(restored.values[1] - rendered[1]) < 1e-15,
                          "restored deep strategy views differ (%.17g/%.17g vs "
                          "%.17g/%.17g)",
                          restored.values[0], restored.values[1],
                          rendered[0], rendered[1]);
                }
            }
            pe_solver_destroy(resumed);
        }
    }

    /* Issue #345: predictive/adaptive algorithm state must survive a real
       solver checkpoint and continue on the same trajectory. Compare a
       four-iteration uninterrupted solve with a two-iteration save/load/
       resume for every newly registered predictive/adaptive preset. */
    {
        static char resume_root;
        static const pe_algorithm_preset_t presets[] = {
            PE_PRESET_PCFR_PLUS,
            PE_PRESET_HS_PCFR_PLUS_15,
            PE_PRESET_HS_PCFR_PLUS_30,
            PE_PRESET_PDCFR_PLUS,
            PE_PRESET_WOP_CFR,
            PE_PRESET_VAD_CFR,
            PE_PRESET_WOP_CFR,
            PE_PRESET_WOP_CFR,
            PE_PRESET_WOP_CFR,
            PE_PRESET_VAD_CFR,
            PE_PRESET_VAD_CFR,
            PE_PRESET_VAD_CFR
        };
        static const char *preset_names[] = {
            "PCFR+", "HS-PCFR+15", "HS-PCFR+30", "PDCFR+",
            "WOP-CFR", "VAD-CFR", "WOP-CFR no-warmup",
            "WOP-CFR no-prediction", "WOP-CFR no-discount",
            "VAD-CFR no-warmup", "VAD-CFR no-prediction",
            "VAD-CFR no-discount"
        };
        static const pe_experimental_ablation_t ablations[] = {
            PE_EXPERIMENTAL_ABLATION_NONE,
            PE_EXPERIMENTAL_ABLATION_NONE,
            PE_EXPERIMENTAL_ABLATION_NONE,
            PE_EXPERIMENTAL_ABLATION_NONE,
            PE_EXPERIMENTAL_ABLATION_NONE,
            PE_EXPERIMENTAL_ABLATION_NONE,
            PE_EXPERIMENTAL_ABLATION_NO_WARMUP,
            PE_EXPERIMENTAL_ABLATION_NO_PREDICTION,
            PE_EXPERIMENTAL_ABLATION_NO_DISCOUNT,
            PE_EXPERIMENTAL_ABLATION_NO_WARMUP,
            PE_EXPERIMENTAL_ABLATION_NO_PREDICTION,
            PE_EXPERIMENTAL_ABLATION_NO_DISCOUNT
        };
        size_t preset_index;

        for (preset_index = 0u;
             preset_index < sizeof(presets) / sizeof(presets[0]);
             ++preset_index)
        {
            pe_solver_config_t full_config = pe_solver_config_default();
            pe_solver_config_t prefix_config;
            pe_solver_config_t resumed_config;
            pe_solver_deps_t deps = pe_solver_deps_default();
            pe_vector_game_t game;
            pe_solver_t *full = NULL;
            pe_solver_t *prefix = NULL;
            pe_solver_t *continued = NULL;
            pe_solver_t *mismatched = NULL;
            pe_strategy_query_t query = {0u};
            pe_strategy_view_t full_view = {0};
            pe_strategy_view_t continued_view = {0};
            pe_progress_t progress;
            const pe_storage_t *full_storage;
            const pe_storage_t *continued_storage;
            pe_infoset_id_t full_infoset;
            pe_infoset_id_t continued_infoset;
            double expected_policy[2] = {0.0, 0.0};
            int have_policy = 0;

            memset(&game, 0, sizeof(game));
            game.root = &resume_root;
            game.user = &resume_root;
            game.player_count = 2u;
            game.combo_count = 1u;
            game.is_terminal = deep_terminal;
            game.acting_player = acting_game;
            game.action_count = deep_actions;
            game.infoset_key = deep_key;
            game.apply_action = deep_apply;
            game.terminal_values = deep_values;
            full_config.algorithm.preset = presets[preset_index];
            full_config.algorithm.experimental_ablation =
                ablations[preset_index];
            full_config.max_iterations = 4u;
            full_config.problem.expected_infosets = 1u;
            full_config.problem.expected_actions = 2u;
            full_config.problem.expected_combos = 1u;
            if (presets[preset_index] == PE_PRESET_HS_PCFR_PLUS_15 ||
                presets[preset_index] == PE_PRESET_HS_PCFR_PLUS_30)
                full_config.algorithm.pcfr_schedule_horizon = 4u;
            if (presets[preset_index] == PE_PRESET_WOP_CFR)
                full_config.algorithm.wop_warmup_iterations = 0u;
            if (presets[preset_index] == PE_PRESET_VAD_CFR)
                full_config.algorithm.vad_warmup_iterations = 0u;
            deps.vector_game = &game;
            deps.persist = persist;

            full = pe_solver_create(&full_config, &deps);
            CHECK(full != NULL && pe_solver_run(full) == PE_SOLVER_OK,
                  "%s uninterrupted reference run failed",
                  preset_names[preset_index]);
            if (full)
            {
                CHECK(pe_solver_strategy(full, &query, &full_view) ==
                          PE_SOLVER_OK && full_view.count == 2u &&
                          full_view.values != NULL,
                      "%s uninterrupted run did not expose a policy",
                      preset_names[preset_index]);
                if (full_view.count == 2u && full_view.values)
                {
                    expected_policy[0] = full_view.values[0];
                    expected_policy[1] = full_view.values[1];
                    have_policy = 1;
                }
            }

            prefix_config = full_config;
            prefix_config.max_iterations = 2u;
            prefix = pe_solver_create(&prefix_config, &deps);
            CHECK(prefix != NULL && pe_solver_run(prefix) == PE_SOLVER_OK,
                  "%s checkpoint prefix run failed",
                  preset_names[preset_index]);
            if (prefix)
            {
                CHECK(pe_solver_save(prefix, &target) == PE_SOLVER_OK,
                      "%s checkpoint save failed",
                      preset_names[preset_index]);
            }

            if (prefix && (presets[preset_index] == PE_PRESET_WOP_CFR ||
                           presets[preset_index] == PE_PRESET_VAD_CFR))
            {
                pe_solver_config_t mismatched_config = prefix_config;
                mismatched_config.algorithm.experimental_ablation =
                    ablations[preset_index] ==
                            PE_EXPERIMENTAL_ABLATION_NO_DISCOUNT
                        ? PE_EXPERIMENTAL_ABLATION_NONE
                        : PE_EXPERIMENTAL_ABLATION_NO_DISCOUNT;
                mismatched = pe_solver_create(&mismatched_config, &deps);
                CHECK(mismatched != NULL &&
                          pe_solver_load(mismatched, &source) != PE_SOLVER_OK,
                      "%s accepted a checkpoint from another ablation",
                      preset_names[preset_index]);
                if (mismatched)
                {
                    pe_solver_destroy(mismatched);
                    mismatched = NULL;
                }
            }

            resumed_config = full_config;
            continued = pe_solver_create(&resumed_config, &deps);
            CHECK(continued != NULL,
                  "%s resumed solver creation failed",
                  preset_names[preset_index]);
            if (continued)
            {
                pe_solver_status_t load_status =
                    pe_solver_load(continued, &source);
                pe_solver_status_t run_status = PE_SOLVER_ERR_INVALID_STATE;
                CHECK(load_status == PE_SOLVER_OK,
                      "%s checkpoint load failed (%d)",
                      preset_names[preset_index], (int)load_status);
                if (load_status == PE_SOLVER_OK)
                {
                    run_status = pe_solver_run(continued);
                    CHECK(run_status == PE_SOLVER_OK &&
                              pe_solver_progress(continued, &progress) ==
                                  PE_SOLVER_OK && progress.complete &&
                              progress.iteration == 4u,
                          "%s checkpoint did not continue to iteration four",
                          preset_names[preset_index]);
                    CHECK(pe_solver_strategy(continued, &query,
                                             &continued_view) == PE_SOLVER_OK &&
                              continued_view.count == 2u &&
                              continued_view.values != NULL && have_policy &&
                              fabs(continued_view.values[0] -
                                   expected_policy[0]) < 1e-12 &&
                              fabs(continued_view.values[1] -
                                   expected_policy[1]) < 1e-12,
                          "%s resumed strategy differs from uninterrupted run",
                          preset_names[preset_index]);

                    full_storage = (const pe_storage_t *)
                        pe_solver_get_storage_instance(full);
                    continued_storage = (const pe_storage_t *)
                        pe_solver_get_storage_instance(continued);
                    CHECK(full_storage != NULL && continued_storage != NULL,
                          "%s checkpoint storage is unavailable",
                          preset_names[preset_index]);
                    if (full_storage && continued_storage)
                    {
                        full_infoset = pe_storage_find(full_storage,
                                                       deep_key(NULL, NULL));
                        continued_infoset = pe_storage_find(
                            continued_storage, deep_key(NULL, NULL));
                        CHECK(full_infoset != PE_INFOSET_ID_INVALID &&
                                  continued_infoset != PE_INFOSET_ID_INVALID,
                              "%s checkpoint lost its infoset",
                              preset_names[preset_index]);
                        if (full_infoset != PE_INFOSET_ID_INVALID &&
                            continued_infoset != PE_INFOSET_ID_INVALID)
                        {
                            pe_value_array_t array;
                            for (array = PE_VALUES_REGRET;
                                 array < PE_VALUES_COUNT;
                                 array = (pe_value_array_t)(array + 1))
                            {
                                const double *expected = pe_storage_values_const(
                                    full_storage, full_infoset, array);
                                const double *actual = pe_storage_values_const(
                                    continued_storage, continued_infoset, array);
                                size_t slot;
                                CHECK((expected == NULL) == (actual == NULL),
                                      "%s checkpoint array %d presence differs",
                                      preset_names[preset_index], (int)array);
                                if (expected && actual)
                                    for (slot = 0u; slot < 2u; ++slot)
                                        CHECK(fabs(expected[slot] - actual[slot]) <
                                                  1e-12,
                                              "%s checkpoint array %d slot %zu "
                                              "differs: %.17g vs %.17g",
                                              preset_names[preset_index],
                                              (int)array, slot, expected[slot],
                                              actual[slot]);
                            }
                        }
                    }
                }
            }
            if (continued)
                pe_solver_destroy(continued);
            if (mismatched)
                pe_solver_destroy(mismatched);
            if (prefix)
                pe_solver_destroy(prefix);
            if (full)
                pe_solver_destroy(full);
        }
    }

done:
    if (left)
        ops->destroy(left);
    if (right)
        ops->destroy(right);
    remove(path);
    return failures != 0;
}
