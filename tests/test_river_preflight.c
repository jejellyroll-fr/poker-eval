#include <poker_eval/solver/pe_river_preflight.h>
#include <poker_eval/solver/pe_storage.h>
#include <stdio.h>
#include <string.h>
#if defined(__unix__) || defined(__APPLE__)
#include <sys/resource.h>
#endif

#define CHECK(c) do { if (!(c)) { fprintf(stderr, "failed line %d: %s\n", __LINE__, #c); return 1; } } while (0)

static int compare_storage(const pe_river_preflight_report_t *report,
                           const unsigned *actions, const unsigned *players)
{
    pe_storage_t *storage = pe_storage_create(report->decisions);
    size_t i, bytes;
    CHECK(storage != NULL);
    for (i = 0; i < report->decisions; ++i)
    {
        pe_infoset_id_t id = pe_storage_resolve(storage, i + 1u, actions[i],
                                                players[i] ? 3u : 2u, PE_STREET_UNKNOWN);
        CHECK(id != PE_INFOSET_ID_INVALID);
        CHECK(pe_storage_values(storage, id, PE_VALUES_REGRET) != NULL);
        CHECK(pe_storage_values(storage, id, PE_VALUES_AVERAGE) != NULL);
    }
    bytes = pe_storage_bytes(storage);
    CHECK(bytes > 0);
    CHECK(report->plan.storage_bytes >= bytes);
    printf("storage estimate=%llu bytes, measured storage=%zu bytes",
           (unsigned long long)report->plan.storage_bytes, bytes);
#if defined(__unix__) || defined(__APPLE__)
    {
        struct rusage usage;
        if (getrusage(RUSAGE_SELF, &usage) == 0)
            printf(", process peak RSS=%ld %s", usage.ru_maxrss,
#ifdef __APPLE__
                   "bytes"
#else
                   "KiB"
#endif
            );
    }
#endif
    puts("");
    pe_storage_destroy(storage);
    return 0;
}

int main(void)
{
    pe_solver_config_t solver = pe_solver_config_default();
    pe_execution_plan_t plan;
    pe_river_preflight_config_t cfg;
    pe_river_preflight_report_t report;
    char plo_hash[72];
    CHECK(pe_plan_resolve(&solver, PE_CAP_ALL, &plan, NULL) != PE_VALID_ERROR);
    memset(&cfg, 0, sizeof(cfg));
    pe_plo4_river_tree_config_default(&cfg.betting);
    cfg.betting.first_to_act = 0;
    cfg.betting.bet_fraction_count = 1;
    cfg.betting.raise_fraction_count = 0;
    cfg.betting.all_in_action = 0;
    cfg.model = PE_RIVER_PLO4;
    cfg.combos[0] = 2; cfg.combos[1] = 3;
    cfg.max_nodes = 256;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0);
    CHECK(report.verdict == PE_PREFLIGHT_FITS);
    CHECK(report.nodes == 9 && report.decisions == 4 && report.terminals == 5);
    CHECK(report.actions == 8 && report.slots == 20 && report.tree_hash[0]);
    {
        const unsigned actions[] = {2, 2, 2, 2};
        const unsigned players[] = {0, 1, 0, 1};
        CHECK(compare_storage(&report, actions, players) == 0);
    }
    memcpy(plo_hash, report.tree_hash, sizeof(plo_hash));
    cfg.betting.bet_fraction_count = 2;
    cfg.betting.bet_fractions[1] = 1.0;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    CHECK(report.nodes == 15 && report.decisions == 6 && report.terminals == 9);
    CHECK(report.actions == 14 && report.slots == 35 && strcmp(plo_hash, report.tree_hash) != 0);
    {
        const unsigned actions[] = {3, 3, 2, 2, 2, 2};
        const unsigned players[] = {0, 1, 1, 1, 0, 0};
        CHECK(compare_storage(&report, actions, players) == 0);
    }
    cfg.betting.bet_fractions[1] = 1.5;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_INDETERMINATE);
    cfg.betting.bet_fractions[1] = 0.5;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_INDETERMINATE);
    cfg.betting.bet_fraction_count = 1;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    cfg.host_budget_bytes = report.host_peak_bytes;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    --cfg.host_budget_bytes;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_EXCEEDS);
    cfg.host_budget_bytes = 0;
    cfg.max_nodes = 8;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_INDETERMINATE);
    cfg.max_nodes = 256;
    cfg.model = PE_RIVER_NLHE; cfg.betting.pot_limit = 0;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    CHECK(strcmp(plo_hash, report.tree_hash) != 0 && report.slots == 20);
    cfg.locked_bytes = UINT64_MAX;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_INDETERMINATE);
    cfg.locked_bytes = UINT64_MAX - 1;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_INDETERMINATE);
    cfg.locked_bytes = 0;
    plan.traversal = PE_TRAVERSAL_EXTERNAL_SAMPLING;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_INDETERMINATE);
    plan.traversal = PE_TRAVERSAL_FULL_VECTOR;
    plan.stages.update = PE_COMPUTE_METAL;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_INDETERMINATE);
    cfg.device_available = 1;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    cfg.shared_bytes = report.device_peak_bytes;
    cfg.host_budget_bytes = report.host_peak_bytes;
    cfg.unified_memory = 1;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    cfg.shared_bytes = 0;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_EXCEEDS);
    cfg.unified_memory = 0;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    /* A 16 GiB unified budget counts a shared 8 GiB allocation once. */
    cfg.unified_memory = 1;
    cfg.host_budget_bytes = UINT64_C(16) << 30;
    cfg.thread_scratch_bytes = UINT64_C(8) << 30;
    cfg.device_extra_bytes = UINT64_C(8) << 30;
    cfg.shared_bytes = UINT64_C(8) << 30;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    cfg.shared_bytes = 0;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_EXCEEDS);
    cfg.thread_scratch_bytes = cfg.device_extra_bytes = 0;
    cfg.host_budget_bytes = 0;
    plan.stages.update = PE_COMPUTE_CPU_REF;
    plan.precision = PE_PREC_F32;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    plan.precision = PE_PREC_ADAPTIVE;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_INDETERMINATE);
    return 0;
}
