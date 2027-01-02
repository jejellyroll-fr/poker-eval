#include <poker_eval/solver/pe_river_preflight.h>
#include <poker_eval/solver/pe_storage.h>
#include <poker_eval/solver/pe_plo4_mass_index.h>
#include <poker_eval/solver/pe_ports.h>
#include <poker_eval/solver/pe_traversal.h>
#include <poker_eval/solver/pe_external_traversal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(__unix__) || defined(__APPLE__)
#include <sys/resource.h>
#endif

#define CHECK(c) do { if (!(c)) { fprintf(stderr, "failed line %d: %s\n", __LINE__, #c); return 1; } } while (0)

/* A wide exact game deliberately larger than the declared shape. */
typedef struct { unsigned kind, id; } wide_node;
static wide_node wide_root={0,0}, wide_decisions[1024], wide_terminals[2]={{2,0},{2,1}};
static int wide_chance(const void *s,void *u) { (void)u; return ((const wide_node *)s)->kind==0; }
static uint16_t wide_count(const void *s,void *u) { (void)s;(void)u;return 1024; }
static double wide_weight(const void *s,uint16_t a,void *u) { (void)s;(void)a;(void)u;return 1.; }
static const void *wide_deal(const void *s,int a,void *u)
{ (void)s;(void)u;return a>=0 && a<1024 ? &wide_decisions[a] : NULL; }
static int wide_terminal(const void *s,void *u) { (void)u;return ((const wide_node *)s)->kind==2; }
static int wide_actor(const void *s,void *u) { (void)s;(void)u;return 0; }
static uint16_t wide_actions(const void *s,void *u) { (void)s;(void)u;return 2; }
static uint64_t wide_key(const void *s,void *u) { (void)u;return ((const wide_node *)s)->id+1; }
static const void *wide_step(const void *s,uint16_t a,void *u)
{ (void)s;(void)u;return a<2 ? &wide_terminals[a] : NULL; }
static int wide_values(const void *s,const pe_reach_vec_t *r,pe_value_vec_t *v,uint8_t n,void *u)
{
    (void)r;(void)u;
    if (n!=2) return -1;
    v[0].v[0]=((const wide_node *)s)->id ? 1. : -1.;
    v[1].v[0]=-v[0].v[0];
    return 0;
}
#if SIZE_MAX == UINT64_MAX
static size_t wide_footprint(void *user) { (void)user; return SIZE_MAX; }
#endif
static int check_runtime_budget(void)
{
    pe_vector_game_t game={0};
    pe_solver_config_t cfg=pe_solver_config_default();
    pe_solver_deps_t deps=pe_solver_deps_default();
    pe_estimate_t estimate;
    pe_progress_t progress={0};
    pe_solver_t *solver;
    for (unsigned i=0;i<1024;++i) { wide_decisions[i].kind=1; wide_decisions[i].id=i; }
    game.root=&wide_root; game.player_count=2; game.combo_count=1;
    game.is_chance=wide_chance; game.chance_outcome_count=wide_count;
    game.chance_outcome_weight=wide_weight; game.apply_chance=wide_deal;
    game.is_terminal=wide_terminal; game.acting_player=wide_actor;
    game.action_count=wide_actions; game.infoset_key=wide_key;
    game.apply_action=wide_step; game.terminal_values=wide_values;
    deps.vector_game=&game;
    cfg.algorithm.traversal=PE_TRAVERSAL_FULL_VECTOR;
    cfg.problem.expected_infosets=1; cfg.problem.expected_actions=2;
    cfg.problem.expected_combos=1; cfg.max_iterations=3;
    solver=pe_solver_create(&cfg,&deps);
    CHECK(solver && pe_solver_estimate(solver,&estimate)==PE_SOLVER_OK);
    pe_solver_destroy(solver);
    cfg.execution.max_ram_bytes=estimate.host_bytes;
    solver=pe_solver_create(&cfg,&deps);
    CHECK(solver && pe_solver_validate(solver,NULL)==PE_SOLVER_OK);
    CHECK(pe_solver_run(solver)==PE_SOLVER_OK);
    CHECK(pe_solver_progress(solver,&progress)==PE_SOLVER_OK && !progress.complete &&
          progress.stop_cause==PE_STOP_MEMORY_BUDGET && progress.iteration==1 &&
          progress.memory_bytes>cfg.execution.max_ram_bytes);
    pe_solver_destroy(solver);
#if SIZE_MAX == UINT64_MAX
    {
        pe_external_game_t external={0};
        external.footprint_bytes=wide_footprint;
        deps.external_game=&external;
        cfg.execution.max_ram_bytes=UINT64_MAX-1u;
        solver=pe_solver_create(&cfg,&deps);
        CHECK(solver && pe_solver_run(solver)==PE_SOLVER_OK);
        CHECK(pe_solver_progress(solver,&progress)==PE_SOLVER_OK &&
              progress.stop_cause==PE_STOP_MEMORY_BUDGET && progress.iteration==1 &&
              progress.memory_bytes==UINT64_MAX);
        pe_solver_destroy(solver);
    }
#endif
    return 0;
}

static int compare_storage(const pe_river_preflight_report_t *report,
                           const uint16_t *actions, const unsigned *players)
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
    printf(", estimated host peak=%llu bytes", (unsigned long long)report->host_peak_bytes);
#if defined(__unix__) || defined(__APPLE__)
    {
        struct rusage measured;
        if (getrusage(RUSAGE_SELF, &measured) == 0)
        {
#ifdef __APPLE__
            double rss_bytes = (double)measured.ru_maxrss;
#else
            double rss_bytes = (double)measured.ru_maxrss * 1024.0;
#endif
            printf(", process RSS minus estimate=%.0f bytes", rss_bytes - (double)report->host_peak_bytes);
        }
    }
#endif
    puts("");
    pe_storage_destroy(storage);
    return 0;
}

/* Isolated measurement mode. The driver starts a fresh process for each case
   so the RSS high-water mark cannot leak from another precision or width. */
static int probe_peak_rss(uint64_t *out)
{
#if defined(__linux__)
    FILE *status = fopen("/proc/self/status", "r");
    char line[256];
    unsigned long long kib;
    if (!status) return -1;
    while (fgets(line, sizeof(line), status)) {
        if (sscanf(line, "VmHWM: %llu kB", &kib) == 1) {
            fclose(status);
            if (kib > UINT64_MAX / 1024u) return -1;
            *out = (uint64_t)kib * 1024u;
            return 0;
        }
    }
    fclose(status);
    return -1;
#elif defined(__APPLE__)
    struct rusage usage;
    if (getrusage(RUSAGE_SELF, &usage) != 0 || usage.ru_maxrss <= 0) return -1;
    *out = (uint64_t)usage.ru_maxrss;
    return 0;
#else
    (void)out;
    return -1;
#endif
}

static int memory_probe(const char *precision_name, const char *width_text)
{
    pe_precision_mode_t precision;
    pe_solver_config_t solver = pe_solver_config_default();
    pe_execution_plan_t plan;
    pe_river_preflight_config_t cfg = {0};
    pe_river_preflight_report_t estimate;
    pe_storage_memory_report_t measured;
    pe_storage_t *storage;
    unsigned long width;
    char *end;
    uint64_t rss = 0;
    const unsigned players[] = {0, 1, 0, 1};

    if (!strcmp(precision_name, "f64")) precision = PE_PREC_F64;
    else if (!strcmp(precision_name, "f32")) precision = PE_PREC_F32;
    else if (!strcmp(precision_name, "fixed16")) precision = PE_PREC_FIXED16;
    else if (!strcmp(precision_name, "adaptive")) precision = PE_PREC_ADAPTIVE;
    else return 1;
    width = strtoul(width_text, &end, 10);
    if (*end || width == 0 || width > 8192) return 1;
    CHECK(pe_plan_resolve(&solver, PE_CAP_ALL, &plan, NULL) != PE_VALID_ERROR);
    plan.precision = precision;
    pe_plo4_river_tree_config_default(&cfg.betting);
    cfg.betting.first_to_act = 0;
    cfg.betting.bet_fraction_count = 1;
    cfg.betting.raise_fraction_count = 0;
    cfg.betting.all_in_action = 0;
    cfg.model = PE_RIVER_PLO4;
    cfg.combos[0] = cfg.combos[1] = (uint32_t)width;
    cfg.max_nodes = 256;
    CHECK(pe_river_preflight(&cfg, &plan, &estimate) == 0 &&
          estimate.verdict == PE_PREFLIGHT_FITS && estimate.decisions == 4);
    storage = pe_storage_create_with_precision(4, precision);
    CHECK(storage != NULL);
    for (unsigned i = 0; i < 4; ++i)
    {
        pe_infoset_id_t id = pe_storage_resolve(storage, i + 1u, 2,
                                               (pe_combo_count_t)width, PE_STREET_UNKNOWN);
        CHECK(id != PE_INFOSET_ID_INVALID);
        for (int array = PE_VALUES_REGRET; array <= PE_VALUES_AVERAGE; ++array)
        {
            double *values = pe_storage_values(storage, id, (pe_value_array_t)array);
            CHECK(values != NULL);
            for (size_t j = 0; j < 2u * width; ++j)
                values[j] = (double)(1u + (j + i + players[i]) % 17u) / 17.0;
        }
    }
    pe_storage_memory_report(storage, &measured);
    CHECK(measured.total_infosets == estimate.decisions && measured.total_slots == estimate.slots);
    CHECK(estimate.host_peak_bytes >= estimate.plan.storage_bytes + estimate.plan.scratch_bytes);
    CHECK(measured.storage_bytes <= estimate.host_peak_bytes - estimate.plan.scratch_bytes);
    CHECK(measured.storage_bytes <= estimate.host_peak_bytes);
    CHECK(probe_peak_rss(&rss) == 0 && rss > 0);
    printf("{\"precision\":\"%s\",\"combos\":%lu,\"slots\":%llu,"
           "\"estimated_storage_bytes\":%llu,\"estimated_scratch_bytes\":%llu,"
           "\"estimated_staging_bytes\":%llu,"
           "\"estimated_host_bytes\":%llu,\"measured_storage_bytes\":%zu,"
           "\"map_bytes\":%zu,\"metadata_bytes\":%zu,\"regret_bytes\":%zu,"
           "\"average_bytes\":%zu,\"staging_bytes\":%zu,\"allocator_overhead_bytes\":%zu,"
           "\"process_peak_rss_bytes\":%llu}\n", precision_name, width,
           (unsigned long long)estimate.slots, (unsigned long long)estimate.plan.storage_bytes,
           (unsigned long long)estimate.plan.scratch_bytes,
           (unsigned long long)(estimate.host_peak_bytes - estimate.plan.storage_bytes - estimate.plan.scratch_bytes),
           (unsigned long long)estimate.host_peak_bytes,
           measured.storage_bytes, measured.hash_index_bytes, measured.metadata_bytes,
           measured.regret_bytes, measured.average_bytes, measured.staging_bytes,
           measured.allocator_overhead_bytes, (unsigned long long)rss);
    pe_storage_destroy(storage);
    return 0;
}

static int check_phase_peaks(const pe_river_preflight_report_t *report)
{
    uint64_t node_bytes = sizeof(pe_plo4_river_tree_node_t);
    uint64_t solve = report->tree_bytes + report->plan.host_bytes +
        report->thread_scratch_bytes + report->locked_bytes + report->terminal_bytes;
    CHECK(report->tree_bytes == report->nodes * node_bytes);
    CHECK(report->tree_build_peak_bytes == (2u * report->nodes - 1u) * node_bytes);
    CHECK(report->solve_host_bytes == solve);
    CHECK(report->host_peak_bytes == (solve > report->tree_build_peak_bytes ?
        solve : report->tree_build_peak_bytes));
    return 0;
}

int main(int argc, char **argv)
{
    pe_solver_config_t solver = pe_solver_config_default();
    pe_execution_plan_t plan;
    pe_river_preflight_config_t cfg;
    pe_river_preflight_report_t report;
    char plo_hash[72], estimate_hash[72];
    if (argc == 4 && !strcmp(argv[1], "--memory-probe"))
        return memory_probe(argv[2], argv[3]);
    if (argc != 1) return 1;
    CHECK(check_runtime_budget()==0);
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
    CHECK(report.seat_decisions[0] == 2 && report.seat_decisions[1] == 2);
    CHECK(report.seat_infosets[0] == 4 && report.seat_infosets[1] == 6);
    CHECK(report.seat_slots[0] == 8 && report.seat_slots[1] == 12 && report.slots == 20);
    CHECK(check_phase_peaks(&report) == 0);
    {
        uint64_t without_tree = report.plan.host_bytes;
        cfg.host_budget_bytes = without_tree;
        CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_EXCEEDS);
        cfg.host_budget_bytes = 0;
        cfg.thread_scratch_bytes = UINT64_MAX - without_tree;
        CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_INDETERMINATE);
        cfg.thread_scratch_bytes = 0;
        CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    }
    CHECK(report.actions == 8 && report.slots == 20 && report.tree_hash[0]);
    {
        const uint16_t actions[] = {2, 2, 2, 2};
        const unsigned players[] = {0, 1, 0, 1};
        CHECK(compare_storage(&report, actions, players) == 0);
    }
    {
        /* The host tree cannot be counted as a shared device allocation. */
        uint64_t host_payload = report.plan.host_bytes;
        CHECK(report.plan.device_bytes == 0);
        cfg.unified_memory = 1;
        cfg.device_available = 1;
        cfg.device_extra_bytes = host_payload + 1u;
        cfg.shared_bytes = host_payload;
        CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 &&
              report.verdict == PE_PREFLIGHT_FITS);
        cfg.shared_bytes = host_payload + 1u;
        CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 &&
              report.verdict == PE_PREFLIGHT_INDETERMINATE && !report.estimate_hash[0]);
        cfg.unified_memory = cfg.device_available = 0;
        cfg.device_extra_bytes = cfg.shared_bytes = 0;
        CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    }
    memcpy(plo_hash, report.tree_hash, sizeof(plo_hash));
    memcpy(estimate_hash, report.estimate_hash, sizeof(estimate_hash));
    CHECK(estimate_hash[0] != 0);
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 &&
          strcmp(estimate_hash, report.estimate_hash) == 0);
    {
        double big_blind = cfg.betting.big_blind;
        cfg.betting.big_blind = big_blind * 2;
        CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 &&
              report.verdict == PE_PREFLIGHT_FITS && strcmp(plo_hash, report.tree_hash) == 0 &&
              strcmp(estimate_hash, report.estimate_hash) != 0);
        cfg.betting.big_blind = big_blind;
    }
    {
        pe_plo4_river_tree_t tree={0};
        pe_river_preflight_report_t plain, cached, frozen, bounded;
        const uint32_t widths[2]={32, 40};
        CHECK(pe_plo4_river_tree_build(&cfg.betting, &tree)==0);
        CHECK(pe_plo4_lane_river_preflight(&tree,widths,&plan,0,0,0,0,&plain)==0 &&
              plain.verdict==PE_PREFLIGHT_FITS && plain.thread_scratch_bytes>0 &&
              plain.terminal_bytes>0);
        CHECK(pe_plo4_lane_river_preflight(&tree,widths,&plan,0,1,0,0,&cached)==0 &&
              cached.terminal_bytes>plain.terminal_bytes && cached.locked_bytes==0);
        CHECK(pe_plo4_lane_river_preflight(&tree,widths,&plan,0,1,1,0,&frozen)==0 &&
              frozen.locked_bytes>0 && frozen.host_peak_bytes>cached.host_peak_bytes &&
              strcmp(frozen.estimate_hash,cached.estimate_hash)!=0);
        CHECK(pe_plo4_lane_river_preflight(&tree,widths,&plan,frozen.budgeted_host_bytes,1,1,0,&bounded)==0 &&
              bounded.verdict==PE_PREFLIGHT_FITS);
        CHECK(pe_plo4_lane_river_preflight(&tree,widths,&plan,frozen.budgeted_host_bytes-1,1,1,0,&bounded)==0 &&
              bounded.verdict==PE_PREFLIGHT_EXCEEDS);
        {
            pe_execution_plan_t gpu_plan = plan;
            gpu_plan.stages.update = PE_COMPUTE_CUDA;
            CHECK(pe_plo4_lane_river_preflight(&tree,widths,&gpu_plan,0,1,1,0,&bounded)==0 &&
                  bounded.verdict==PE_PREFLIGHT_INDETERMINATE);
            CHECK(pe_plo4_lane_river_preflight(&tree,widths,&gpu_plan,0,1,1,1,&bounded)==0 &&
                  bounded.verdict==PE_PREFLIGHT_FITS && bounded.device_peak_bytes>0);
            pe_river_preflight_config_t direct = cfg;
            direct.combos[0] = widths[0]; direct.combos[1] = widths[1];
            direct.max_nodes = PE_PLO4_RIVER_TREE_MAX_NODES;
            CHECK(pe_river_preflight(&direct, &plan, &bounded) == 0 &&
                  strcmp(plain.tree_hash, bounded.tree_hash) == 0 &&
                  plain.nodes == bounded.nodes && plain.slots == bounded.slots);
            CHECK(tree.nodes && tree.nodes[0].action_count > 0);
            tree.nodes[0].actions[0].commitment += 1;
            CHECK(pe_plo4_lane_river_preflight(&tree,widths,&plan,0,0,0,0,&bounded) == -1);
            tree.nodes[0].actions[0].commitment -= 1;
            CHECK(pe_plo4_lane_river_preflight(&tree,widths,&plan,0,0,0,0,&bounded) == 0);

        }
        pe_plo4_river_tree_free(&tree);
    }
    cfg.host_budget_bytes = 123;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 &&
          strcmp(plo_hash, report.tree_hash) == 0 &&
          strcmp(estimate_hash, report.estimate_hash) != 0);
    cfg.host_budget_bytes = 0;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0);
    {
        uint64_t host = report.budgeted_host_bytes;
        char unlimited_hash[72];
        memcpy(unlimited_hash, report.estimate_hash, sizeof(unlimited_hash));
        cfg.checkpoint_bytes = 4096;
        cfg.checkpoint_budget_bytes = 4096;
        CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 &&
              report.verdict == PE_PREFLIGHT_FITS && report.budgeted_host_bytes == host &&
              strcmp(unlimited_hash, report.estimate_hash) != 0);
        cfg.checkpoint_budget_bytes = 4095;
        CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 &&
              report.verdict == PE_PREFLIGHT_EXCEEDS && report.budgeted_host_bytes == host);
        cfg.checkpoint_bytes = UINT64_MAX;
        CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 &&
              report.verdict == PE_PREFLIGHT_INDETERMINATE);
        cfg.checkpoint_bytes = cfg.checkpoint_budget_bytes = 0;
    }
    plan.precision = PE_PREC_F32;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 &&
          strcmp(plo_hash, report.tree_hash) == 0 &&
          strcmp(estimate_hash, report.estimate_hash) != 0);
    plan.precision = PE_PREC_F64;
    cfg.betting.bet_fraction_count = 2;
    cfg.betting.bet_fractions[1] = 1.0;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    CHECK(report.nodes == 15 && report.decisions == 6 && report.terminals == 9);
    CHECK(check_phase_peaks(&report) == 0);
    CHECK(report.actions == 14 && report.slots == 35 && strcmp(plo_hash, report.tree_hash) != 0);
    {
        const uint16_t actions[] = {3, 3, 2, 2, 2, 2};
        const unsigned players[] = {0, 1, 1, 1, 0, 0};
        CHECK(compare_storage(&report, actions, players) == 0);
    }
    cfg.betting.bet_fractions[1] = 1.5;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_INDETERMINATE);
    cfg.betting.bet_fractions[1] = 0.5;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_INDETERMINATE);
    cfg.betting.bet_fraction_count = 1;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    cfg.thread_scratch_bytes = 12; cfg.locked_bytes = 34; cfg.terminal_bytes = 56;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 &&
          report.thread_scratch_bytes == 12 && report.locked_bytes == 34 && report.terminal_bytes == 56);
    cfg.thread_scratch_bytes = cfg.locked_bytes = cfg.terminal_bytes = 0;
    cfg.betting.stacks[0] = cfg.betting.stacks[1] = 30;
    cfg.betting.raise_fraction_count = 2;
    cfg.betting.raise_fractions[0] = 0.5; cfg.betting.raise_fractions[1] = 1.0;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_INDETERMINATE);
    cfg.betting.raise_fraction_count = 0;
    cfg.betting.stacks[0] = cfg.betting.stacks[1] = 80;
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
    plan.stages.update = PE_COMPUTE_CUDA;
    cfg.device_available = 1;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 &&
          report.verdict == PE_PREFLIGHT_FITS &&
          report.device_peak_bytes >= report.plan.slots * (2u * sizeof(float) + sizeof(uint32_t)));
    cfg.device_budget_bytes = report.device_peak_bytes - 1u;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_EXCEEDS);
    cfg.device_budget_bytes = 0;
    cfg.device_available = 0;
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
    plan.stages.terminal_eval = PE_COMPUTE_METAL;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 &&
          report.verdict == PE_PREFLIGHT_INDETERMINATE);
    cfg.device_extra_bytes = 4096;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 &&
          report.verdict == PE_PREFLIGHT_FITS && report.device_peak_bytes == 4096);
    plan.stages.terminal_eval = PE_COMPUTE_CPU_REF;
    cfg.device_available = 0;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 &&
          report.verdict == PE_PREFLIGHT_INDETERMINATE);
    cfg.device_extra_bytes = 0;
    plan.precision = PE_PREC_F32;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    plan.precision = PE_PREC_MIXED;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_INDETERMINATE);
    plan.precision = PE_PREC_ADAPTIVE;
    CHECK(pe_river_preflight(&cfg, &plan, &report) == 0 && report.verdict == PE_PREFLIGHT_FITS);
    {
        uint64_t small, large;
        CHECK(pe_storage_reserved_estimate(8, 32, PE_PREC_F64, 2, &small) == 0);
        CHECK(pe_storage_reserved_estimate(8, 32, PE_PREC_ADAPTIVE, 2, &large) == 0 && large > small);
        CHECK(pe_storage_reserved_estimate(UINT64_MAX, 32, PE_PREC_ADAPTIVE, 2, &large) != 0);
        CHECK(pe_plo4_mass_index_estimate(1, &small) == 0);
        CHECK(pe_plo4_mass_index_estimate(32, &large) == 0 && large > small);
        CHECK(pe_plo4_mass_index_estimate(SIZE_MAX, &large) != 0);
        CHECK(pe_plo4_mass_index_estimate(0, &large) != 0);
    }
    return 0;
}
