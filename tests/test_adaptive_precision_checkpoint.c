#include <poker_eval/solver/pe_persist.h>
#include <poker_eval/solver/pe_storage.h>
#include <poker_eval/solver/pe_storage_port.h>

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int failures;

#define CHECK(condition, message) \
    do { if (!(condition)) { fprintf(stderr, "FAIL: %s\n", message); failures++; } } while (0)

static const char *path_for(const char *name)
{
    static char path[512];
    const char *directory = getenv("PE_TEST_TMPDIR");
    int n;
    if (!directory || !*directory)
        directory = ".";
    n = snprintf(path, sizeof(path), "%s/%s", directory, name);
    return n >= 0 && (size_t)n < sizeof(path) ? path : NULL;
}

static int blocks_equal(const pe_adaptive_precision_block_t *a,
                        const pe_adaptive_precision_block_t *b)
{
    return a->precision == b->precision &&
           memcmp(&a->absolute_error_budget, &b->absolute_error_budget,
                  sizeof(double)) == 0 &&
           memcmp(&a->accumulated_error_bound, &b->accumulated_error_bound,
                  sizeof(double)) == 0 &&
           a->updates == b->updates && a->promotions == b->promotions &&
           a->demotions == b->demotions;
}

int main(void)
{
    const pe_storage_ops_t *storage_ops = pe_storage_ram_ops();
    const pe_persist_ops_t *persist = pe_persist_checkpoint_ops();
    pe_solver_config_t config = pe_solver_config_default();
    pe_persist_target_t target = {0};
    pe_persist_source_t source = {0};
    pe_storage_t *before = NULL;
    void *restored = NULL;
    void *f64_restored = NULL;
    pe_infoset_id_t before_id;
    pe_infoset_id_t restored_id;
    pe_adaptive_precision_block_t block;
    pe_adaptive_precision_block_t got;
    pe_adaptive_precision_block_t expected;
    double values_f32[] = {1.25, -2.5, 0.125, 3.0};
    double values_f16[] = {0.5, -1.0, 1.5, -2.0};
    double checkpoint_values_f32[4];
    double scale = 0.5;
    double got_scale = 0.0;
    double expected_scale = 0.0;
    uint64_t iteration = 0u;
    const char *path = path_for("adaptive-precision-checkpoint.bin");
    FILE *file;
    int checkpoint_byte;

    config.execution.precision = PE_PREC_ADAPTIVE;
    config.execution.precision_error_budget = 0.01;
    before = pe_storage_create_adaptive(1u, 0.01);
    CHECK(before != NULL && path != NULL, "could not create fixture storage/path");
    if (!before || !path)
        goto done;
    before_id = pe_storage_resolve(before, 0x355u, 2u, 2u, 3);
    CHECK(before_id != PE_INFOSET_ID_INVALID, "could not resolve fixture infoset");
    if (before_id == PE_INFOSET_ID_INVALID)
        goto done;

    memset(&block, 0, sizeof(block));
    block.precision = PE_PREC_F32;
    block.absolute_error_budget = 0.01;
    block.accumulated_error_bound = 0.001;
    block.updates = 9u;
    block.promotions = 2u;
    block.demotions = 1u;
    CHECK(pe_storage_restore_adaptive_state(before, before_id,
              PE_VALUES_REGRET, values_f32, 4u, &block, 1.0, 0) == 0,
          "could not seed F32 adaptive block");
    block.precision = PE_PREC_FIXED16;
    block.accumulated_error_bound = 0.002;
    block.updates = 12u;
    block.promotions = 2u;
    block.demotions = 3u;
    CHECK(pe_storage_restore_adaptive_state(before, before_id,
              PE_VALUES_AVERAGE, values_f16, 4u, &block, scale, 0) == 0,
          "could not seed fixed16 adaptive block");
    /* A save boundary must flush a live decoded span and resume from the
       canonical committed representation. */
    CHECK(storage_ops->values(before, before_id, PE_VALUES_REGRET, NULL) != NULL &&
              storage_ops->values(before, before_id, PE_VALUES_AVERAGE, NULL) != NULL,
          "could not materialize adaptive staging spans");
    CHECK(storage_ops->adaptive_snapshot(before, before_id, PE_VALUES_REGRET,
              checkpoint_values_f32, 4u, &block, &scale, &checkpoint_byte) == 0,
          "could not snapshot expected F32 checkpoint values");

    target.path = path;
    target.game_hash = 0x355u;
    target.tree_hash = 0xabcdu;
    CHECK(persist->save(NULL, &target, &config, storage_ops, before, 17u) == 0,
          "adaptive v5 checkpoint save failed");
    {
        pe_storage_ops_t unsupported = *storage_ops;
        unsupported.adaptive_snapshot = NULL;
        CHECK(persist->save(NULL, &target, &config, &unsupported, before,
                            17u) != 0,
              "adaptive checkpoint save accepted an adapter without snapshots");
    }
    CHECK(storage_ops->create_configured(&restored, 1u, PE_PREC_ADAPTIVE,
              config.execution.precision_error_budget) == 0,
          "could not create adaptive restore adapter");
    if (!restored)
        goto done;
    source.path = path;
    source.game_hash = target.game_hash;
    source.tree_hash = target.tree_hash;
    CHECK(persist->load(NULL, &source, &config, storage_ops, restored,
                        &iteration) == 0 && iteration == 17u,
          "adaptive v5 checkpoint load failed");
    restored_id = storage_ops->find(restored, 0x355u);
    CHECK(restored_id != PE_INFOSET_ID_INVALID,
          "restored infoset was not present");
    if (restored_id != PE_INFOSET_ID_INVALID)
    {
        CHECK(pe_storage_adaptive_state(before, before_id, PE_VALUES_REGRET,
                  &expected, &got_scale) == 0,
              "could not read source F32 controller state");
        int state_status = storage_ops->adaptive_state(restored, restored_id,
                  PE_VALUES_REGRET, &got, &got_scale);
        CHECK(state_status == 0 &&
                  got.precision == expected.precision &&
                  got.updates == expected.updates &&
                  got.promotions == expected.promotions &&
                  got.demotions == expected.demotions &&
                  memcmp(&got.absolute_error_budget,
                         &expected.absolute_error_budget, sizeof(double)) == 0 &&
                  memcmp(&got.accumulated_error_bound,
                         &expected.accumulated_error_bound, sizeof(double)) == 0,
              "F32 controller state did not round-trip");
        CHECK(pe_storage_adaptive_state(before, before_id, PE_VALUES_AVERAGE,
                  &expected, &got_scale) == 0,
              "could not read source fixed16 controller state");
        expected_scale = got_scale;
        state_status = storage_ops->adaptive_state(restored, restored_id,
                  PE_VALUES_AVERAGE, &got, &got_scale);
        CHECK(state_status == 0 &&
                  got.precision == expected.precision &&
                  got.updates == expected.updates &&
                  got.promotions == expected.promotions &&
                  got.demotions == expected.demotions &&
                  memcmp(&got.accumulated_error_bound,
                         &expected.accumulated_error_bound, sizeof(double)) == 0 &&
                  fabs(got_scale - expected_scale) < 1e-15,
              "fixed16 controller state or scale did not round-trip");
        {
            const double *regret = storage_ops->values_const(
                restored, restored_id, PE_VALUES_REGRET, NULL);
            const double *average = storage_ops->values_const(
                restored, restored_id, PE_VALUES_AVERAGE, NULL);
            const double *source_regret = storage_ops->values_const(
                before, before_id, PE_VALUES_REGRET, NULL);
            const double *source_average = storage_ops->values_const(
                before, before_id, PE_VALUES_AVERAGE, NULL);
            CHECK(regret && average && source_regret && source_average &&
                      memcmp(regret, source_regret, sizeof(values_f32)) == 0 &&
                      memcmp(average, source_average, sizeof(values_f16)) == 0,
                  "decoded adaptive values changed across checkpoint");
        }
        /* Continue both copies through the same next storage update and
           compare the resulting controller trajectory and resident values. */
        for (size_t which = 0u; which < 2u; ++which)
        {
            double source_values[4];
            double restored_values[4];
            double source_scale = 0.0;
            double restored_scale = 0.0;
            int source_dirty = 0;
            int restored_dirty = 0;
            pe_adaptive_precision_block_t source_block;
            pe_adaptive_precision_block_t restored_block;
            double *source_span = storage_ops->values(before, before_id,
                (pe_value_array_t)which, NULL);
            double *restored_span = storage_ops->values(restored, restored_id,
                (pe_value_array_t)which, NULL);
            CHECK(source_span && restored_span,
                  "could not continue adaptive storage after checkpoint");
            if (!source_span || !restored_span)
                continue;
            source_span[0] += 0.125;
            restored_span[0] += 0.125;
            CHECK(storage_ops->adaptive_snapshot(before, before_id,
                      (pe_value_array_t)which, source_values, 4u,
                      &source_block, &source_scale, &source_dirty) == 0 &&
                  storage_ops->adaptive_snapshot(restored, restored_id,
                      (pe_value_array_t)which, restored_values, 4u,
                      &restored_block, &restored_scale, &restored_dirty) == 0 &&
                  blocks_equal(&source_block, &restored_block) &&
                  memcmp(source_values, restored_values,
                         sizeof(source_values)) == 0 &&
                  memcmp(&source_scale, &restored_scale, sizeof(double)) == 0 &&
                  !source_dirty &&
                  !restored_dirty,
                  "adaptive controller continuation diverged after resume");
        }
    }

    {
        pe_solver_config_t f64_config = config;
        pe_infoset_id_t f64_id;
        const double *f64_regret;
        f64_config.execution.precision = PE_PREC_F64;
        CHECK(storage_ops->create_configured(&f64_restored, 1u, PE_PREC_F64,
                  f64_config.execution.precision_error_budget) == 0,
              "could not create F64 resume adapter");
        if (f64_restored)
        {
            CHECK(persist->load(NULL, &source, &f64_config, storage_ops,
                      f64_restored, &iteration) == 0 && iteration == 17u,
                  "adaptive v5 checkpoint could not resume at F64 precision");
            f64_id = storage_ops->find(f64_restored, 0x355u);
            f64_regret = f64_id == PE_INFOSET_ID_INVALID ? NULL :
                storage_ops->values_const(f64_restored, f64_id,
                                          PE_VALUES_REGRET, NULL);
            CHECK(f64_regret && memcmp(f64_regret, checkpoint_values_f32,
                                       sizeof(checkpoint_values_f32)) == 0,
                  "F64 resume changed decoded adaptive values");
        }
    }

    /* A corrupted footer/checksum must fail before applying any loaded state. */
    file = fopen(path, "r+b");
    CHECK(file != NULL, "could not open checkpoint for corruption check");
    if (file)
    {
        CHECK(fseek(file, -1L, SEEK_END) == 0, "could not seek checkpoint footer");
        checkpoint_byte = fgetc(file);
        CHECK(checkpoint_byte != EOF && fseek(file, -1L, SEEK_CUR) == 0 &&
                  fputc(checkpoint_byte ^ 0x01, file) != EOF,
              "could not corrupt checkpoint checksum");
        fclose(file);
        CHECK(persist->load(NULL, &source, &config, storage_ops, restored,
                            NULL) != 0,
              "corrupted adaptive checkpoint was accepted");
    }

done:
    if (f64_restored)
        storage_ops->destroy(f64_restored);
    if (restored)
        storage_ops->destroy(restored);
    pe_storage_destroy(before);
    if (path)
        remove(path);
    if (failures)
        fprintf(stderr, "%d adaptive checkpoint assertion(s) failed\n", failures);
    else
        puts("adaptive precision checkpoint state round-trip passed");
    return failures ? EXIT_FAILURE : EXIT_SUCCESS;
}
