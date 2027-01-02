/* Synthetic river preflight. Does not create a solver or write a checkpoint. */
#include <poker_eval/solver/pe_river_preflight.h>
#include <errno.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int parse_u64(const char *s, uint64_t *out)
{
    char *end;
    const char *p;
    unsigned long long value;
    if (!s || !*s || *s == '-') return -1;
    for (p = s; *p; ++p)
        if (*p < '0' || *p > '9') return -1;
    errno = 0;
    value = strtoull(s, &end, 10);
    if (errno || *end) return -1;
    *out = (uint64_t)value;
    return 0;
}

static int usage(const char *name)
{
    fprintf(stderr, "Usage: %s [--model nlhe|plo4] [--combos N] [--host-bytes N]\n"
            "  [--seat0-combos N] [--seat1-combos N] [--precision f64|f32|mixed|fixed16|adaptive]\n"
            "  [--traversal full|sampled] [--device cpu|metal|cuda|hip|opencl]\n"
            "  [--device-available 0|1] [--unified 0|1] [--device-bytes N]\n"
            "  [--device-extra-bytes N] [--shared-bytes N]\n"
            "  [--max-nodes N] [--bet F ...] [--raise F ...]\n"
            "  [--thread-bytes N] [--locked-bytes N] [--terminal-bytes N] [--checkpoint-bytes N]\n"
            "  [--checkpoint-budget-bytes N]\n"
            "  [--lane-a 0|1] [--cached-blockers 0|1] [--frozen-profile 0|1]\n"
            "  Synthetic fixture; additional allocations default to zero.\n", name);
    return 1;
}

int main(int argc, char **argv)
{
    pe_river_preflight_config_t cfg = {0};
    pe_river_preflight_report_t report;
    pe_solver_config_t solver = pe_solver_config_default();
    pe_execution_plan_t plan;
    pe_diagnostics_t diagnostics;
    pe_precision_mode_t precision = PE_PREC_F64;
    pe_traversal_mode_t traversal = PE_TRAVERSAL_FULL_VECTOR;
    pe_compute_kind_t update = PE_COMPUTE_CPU_REF;
    const char *precision_name = "f64", *traversal_name = "full", *device_name = "cpu";
    int i, bets = 0, raises = 0, lane_a = 0, cached = 1, frozen = 0;
    int lane_options = 0, generic_options = 0;
    uint64_t value;
    pe_plo4_river_tree_config_default(&cfg.betting);
    cfg.model = PE_RIVER_NLHE;
    cfg.betting.pot_limit = 0;
    cfg.betting.bet_fraction_count = 1;
    cfg.betting.bet_fractions[0] = 0.5;
    cfg.betting.raise_fraction_count = 0;
    cfg.betting.all_in_action = 0;
    cfg.combos[0] = cfg.combos[1] = 100;
    cfg.max_nodes = PE_PLO4_RIVER_TREE_MAX_NODES;
    for (i = 1; i < argc; ++i)
    {
        const char *key = argv[i], *arg;
        if (++i >= argc) return usage(argv[0]);
        arg = argv[i];
        /* Lane A computes its own allocation allowances. Reject declarations
           that its API cannot represent instead of silently ignoring them. */
        if (!strcmp(key, "--cached-blockers") || !strcmp(key, "--frozen-profile"))
            lane_options = 1;
        else if (strcmp(key, "--lane-a") && strcmp(key, "--model") && strcmp(key, "--combos") &&
                 strcmp(key, "--seat0-combos") && strcmp(key, "--seat1-combos") &&
                 strcmp(key, "--precision") && strcmp(key, "--traversal") &&
                 strcmp(key, "--device") && strcmp(key, "--device-available") &&
                 strcmp(key, "--host-bytes") && strcmp(key, "--bet") && strcmp(key, "--raise"))
            generic_options = 1;
        if (!strcmp(key, "--model"))
        {
            if (!strcmp(arg, "nlhe")) cfg.model = PE_RIVER_NLHE;
            else if (!strcmp(arg, "plo4")) cfg.model = PE_RIVER_PLO4;
            else return usage(argv[0]);
            cfg.betting.pot_limit = cfg.model == PE_RIVER_PLO4;
        }
        else if (!strcmp(key, "--bet") || !strcmp(key, "--raise"))
        {
            char *end;
            double fraction;
            size_t *count = !strcmp(key, "--bet") ? &cfg.betting.bet_fraction_count : &cfg.betting.raise_fraction_count;
            double *sizes = !strcmp(key, "--bet") ? cfg.betting.bet_fractions : cfg.betting.raise_fractions;
            int *seen = !strcmp(key, "--bet") ? &bets : &raises;
            errno = 0;
            fraction = strtod(arg, &end);
            if (errno || *end || !isfinite(fraction) || fraction <= 0) return usage(argv[0]);
            if (!*seen) { *count = 0; *seen = 1; }
            if (*count >= PE_PLO4_RIVER_TREE_MAX_SIZES) return usage(argv[0]);
            sizes[(*count)++] = fraction;
        }
        else if (!strcmp(key, "--precision"))
        {
            if (!strcmp(arg, "f64")) precision = PE_PREC_F64;
            else if (!strcmp(arg, "f32")) precision = PE_PREC_F32;
            else if (!strcmp(arg, "mixed")) precision = PE_PREC_MIXED;
            else if (!strcmp(arg, "fixed16")) precision = PE_PREC_FIXED16;
            else if (!strcmp(arg, "adaptive")) precision = PE_PREC_ADAPTIVE;
            else return usage(argv[0]);
            precision_name = arg;
        }
        else if (!strcmp(key, "--traversal"))
        {
            if (!strcmp(arg, "full")) traversal = PE_TRAVERSAL_FULL_VECTOR;
            else if (!strcmp(arg, "sampled")) traversal = PE_TRAVERSAL_EXTERNAL_SAMPLING;
            else return usage(argv[0]);
            traversal_name = arg;
        }
        else if (!strcmp(key, "--device"))
        {
            if (!strcmp(arg, "cpu")) update = PE_COMPUTE_CPU_REF;
            else if (!strcmp(arg, "metal")) update = PE_COMPUTE_METAL;
            else if (!strcmp(arg, "cuda")) update = PE_COMPUTE_CUDA;
            else if (!strcmp(arg, "hip")) update = PE_COMPUTE_HIP;
            else if (!strcmp(arg, "opencl")) update = PE_COMPUTE_OPENCL;
            else return usage(argv[0]);
            device_name = arg;
        }
        else
        {
            if (parse_u64(arg, &value)) return usage(argv[0]);
            if (!strcmp(key, "--combos") && value <= UINT32_MAX) cfg.combos[0] = cfg.combos[1] = (uint32_t)value;
            else if (!strcmp(key, "--lane-a") && value <= 1) lane_a = (int)value;
            else if (!strcmp(key, "--cached-blockers") && value <= 1) cached = (int)value;
            else if (!strcmp(key, "--frozen-profile") && value <= 1) frozen = (int)value;
            else if (!strcmp(key, "--seat0-combos") && value <= UINT32_MAX) cfg.combos[0] = (uint32_t)value;
            else if (!strcmp(key, "--seat1-combos") && value <= UINT32_MAX) cfg.combos[1] = (uint32_t)value;
            else if (!strcmp(key, "--max-nodes") && value <= PE_PLO4_RIVER_TREE_MAX_NODES) cfg.max_nodes = (size_t)value;
            else if (!strcmp(key, "--host-bytes")) cfg.host_budget_bytes = value;
            else if (!strcmp(key, "--device-bytes")) cfg.device_budget_bytes = value;
            else if (!strcmp(key, "--device-extra-bytes")) cfg.device_extra_bytes = value;
            else if (!strcmp(key, "--shared-bytes")) cfg.shared_bytes = value;
            else if (!strcmp(key, "--device-available") && value <= 1) cfg.device_available = (int)value;
            else if (!strcmp(key, "--unified") && value <= 1) cfg.unified_memory = (int)value;
            else if (!strcmp(key, "--thread-bytes")) cfg.thread_scratch_bytes = value;
            else if (!strcmp(key, "--locked-bytes")) cfg.locked_bytes = value;
            else if (!strcmp(key, "--terminal-bytes")) cfg.terminal_bytes = value;
            else if (!strcmp(key, "--checkpoint-bytes")) cfg.checkpoint_bytes = value;
            else if (!strcmp(key, "--checkpoint-budget-bytes")) cfg.checkpoint_budget_bytes = value;
            else return usage(argv[0]);
        }
    }
    if ((lane_options && !lane_a) ||
        (lane_a && (cfg.model != PE_RIVER_PLO4 || generic_options)))
        return usage(argv[0]);
    if (!cfg.combos[0] || !cfg.combos[1] || !cfg.max_nodes ||
        cfg.combos[0] > (cfg.model == PE_RIVER_NLHE ? 1326u : PE_PLO4_RIVER_RANGE_MAX_COMBOS) ||
        cfg.combos[1] > (cfg.model == PE_RIVER_NLHE ? 1326u : PE_PLO4_RIVER_RANGE_MAX_COMBOS))
        return usage(argv[0]);
    for (size_t j = 0; j < cfg.betting.bet_fraction_count; ++j)
        if (cfg.betting.bet_fractions[j] > (cfg.model == PE_RIVER_PLO4 ? 1.0 : 1000.0)) return usage(argv[0]);
    for (size_t j = 0; j < cfg.betting.raise_fraction_count; ++j)
        if (cfg.betting.raise_fractions[j] > (cfg.model == PE_RIVER_PLO4 ? 1.0 : 1000.0)) return usage(argv[0]);
    /* Validate the requested axes together before using the resolved plan.
       Device availability remains a caller declaration for this dry run. */
    solver.algorithm.traversal = traversal;
    if (traversal == PE_TRAVERSAL_EXTERNAL_SAMPLING)
        solver.algorithm.preset = PE_PRESET_EXTERNAL_MCCFR;
    solver.execution.precision = precision;
    solver.execution.stages.update = update;
    pe_diagnostics_clear(&diagnostics);
    if (pe_plan_resolve(&solver, PE_CAP_ALL, &plan, &diagnostics) == PE_VALID_ERROR) {
        fprintf(stderr, "unsupported execution configuration\n");
        return 1;
    }
    if (lane_a)
    {
        pe_plo4_river_tree_t tree = {0};
        int result;
        if (pe_plo4_river_tree_build(&cfg.betting, &tree))
        {
            memset(&report, 0, sizeof(report));
            report.verdict = PE_PREFLIGHT_INDETERMINATE;
            report.reason = "invalid betting configuration or tree exceeds node/depth limit";
        }
        else
        {
            result = pe_plo4_lane_river_preflight(&tree, cfg.combos, &plan,
                cfg.host_budget_bytes, cached, frozen, cfg.device_available, &report);
            pe_plo4_river_tree_free(&tree);
            if (result) return 1;
        }
    }
    else if (pe_river_preflight(&cfg, &plan, &report)) return 1;
    int counts_complete = report.decisions > 0 &&
        report.seat_decisions[0] + report.seat_decisions[1] == report.decisions;
    printf("{\"scope\":\"synthetic river\",\"allocation_model\":\"%s\",\"model\":\"%s\",\"street\":\"river\","
           "\"verdict\":\"%s\",\"reason\":\"%s\",\"tree_hash\":\"%s\","
           "\"estimate_hash\":\"%s\","
           "\"precision\":\"%s\",\"traversal\":\"%s\",\"update_device\":\"%s\","
           "\"combos\":[%u,%u],\"unified\":%d,\"shared_bytes\":%llu,\"budgeted_host_bytes\":%llu,"
           "\"nodes\":%zu,\"decisions\":%zu,\"terminals\":%zu",
           lane_a ? "plo4-lane-a" : "rectangular",
           cfg.model == PE_RIVER_NLHE ? "nlhe" : "plo4",
           report.verdict == PE_PREFLIGHT_FITS ? "fits" : report.verdict == PE_PREFLIGHT_EXCEEDS ? "exceeds" : "indeterminate",
           report.reason, report.tree_hash, report.estimate_hash, precision_name, traversal_name, device_name,
           cfg.combos[0], cfg.combos[1], cfg.unified_memory,
           (unsigned long long)report.shared_bytes, (unsigned long long)report.budgeted_host_bytes,
           report.nodes, report.decisions, report.terminals);
    if (counts_complete)
        printf(",\"actions\":%llu,\"slots\":%llu",
               (unsigned long long)report.actions, (unsigned long long)report.slots);
    else
        printf(",\"actions\":null,\"slots\":null");
    printf(",\"bytes_per_slot\":%u,\"value_arrays\":%u,\"tree_bytes\":%llu,\"storage_bytes\":%llu,"
           "\"tree_build_peak_bytes\":%llu,\"solve_host_bytes\":%llu,"
           "\"scratch_bytes\":%llu,\"thread_bytes\":%llu,\"locked_bytes\":%llu,"
           "\"terminal_bytes\":%llu,\"host_bytes\":%llu,\"device_bytes\":%llu,"
           "\"checkpoint_bytes\":%llu,\"checkpoint_budget_bytes\":%llu",
           report.plan.bytes_per_slot, report.plan.value_arrays,
           (unsigned long long)report.tree_bytes,
           (unsigned long long)report.plan.storage_bytes,
           (unsigned long long)report.tree_build_peak_bytes, (unsigned long long)report.solve_host_bytes,
           (unsigned long long)report.plan.scratch_bytes,
           (unsigned long long)report.thread_scratch_bytes, (unsigned long long)report.locked_bytes,
           (unsigned long long)report.terminal_bytes, (unsigned long long)report.host_peak_bytes,
           (unsigned long long)report.device_peak_bytes, (unsigned long long)report.checkpoint_bytes,
           (unsigned long long)cfg.checkpoint_budget_bytes);
    {
        uint64_t span_peak = 0;
        if (lane_a)
            printf(",\"cached_blockers\":%d,\"frozen_profile\":%d", cached, frozen);
        if (report.plan.host_bytes >= report.plan.storage_bytes &&
            report.plan.host_bytes - report.plan.storage_bytes >= report.plan.scratch_bytes)
            span_peak = report.plan.host_bytes - report.plan.storage_bytes - report.plan.scratch_bytes;
        if (counts_complete)
            printf(",\"seat_decisions\":[%llu,%llu],\"seat_infosets\":[%llu,%llu],\"seat_slots\":[%llu,%llu]",
               (unsigned long long)report.seat_decisions[0], (unsigned long long)report.seat_decisions[1],
               (unsigned long long)report.seat_infosets[0], (unsigned long long)report.seat_infosets[1],
                   (unsigned long long)report.seat_slots[0], (unsigned long long)report.seat_slots[1]);
        else
            printf(",\"seat_decisions\":null,\"seat_infosets\":null,\"seat_slots\":null");
        printf(",\"span_peak_bytes\":%llu,\"span_retained_bytes\":%llu,"
               "\"rectangular_slots\":%llu,\"host_budget_bytes\":%llu,\"device_budget_bytes\":%llu,"
               "\"max_nodes\":%zu,\"raise_cap\":%u,\"bet_fractions\":[",
               (unsigned long long)span_peak, (unsigned long long)report.plan.span_bytes,
               (unsigned long long)report.plan.slots, (unsigned long long)cfg.host_budget_bytes,
               (unsigned long long)cfg.device_budget_bytes, cfg.max_nodes, cfg.betting.raise_cap);
        for (size_t j=0; j<cfg.betting.bet_fraction_count; ++j)
            printf("%s%.17g", j ? "," : "", cfg.betting.bet_fractions[j]);
        printf("],\"pot\":%.17g,\"stacks\":[%.17g,%.17g],\"big_blind\":%.17g,"
               "\"min_raise\":%.17g,\"raise_fractions\":[",
               cfg.betting.pot, cfg.betting.stacks[0], cfg.betting.stacks[1],
               cfg.betting.big_blind, cfg.betting.min_raise);
        for (size_t j=0; j<cfg.betting.raise_fraction_count; ++j)
            printf("%s%.17g", j ? "," : "", cfg.betting.raise_fractions[j]);
        printf("],\"units\":\"bytes\",\"counts\":\"%s\","
               "\"allocation_basis\":\"%s\","
               "\"excluded\":[\"process RSS\",\"undeclared external allocations\","
               "\"device driver overhead\",\"filesystem overhead\"],"
               "\"supported_streets\":[\"river\"],"
               "\"count_basis\":{\"public_tree\":\"%s\","
               "\"infosets_and_slots\":\"%s\","
               "\"blocker_reachability\":\"not enumerated\"},"
               "\"estimate_kind\":\"%s\",\"device_availability_source\":\"caller declaration\","
               "\"estimated_memory_bytes\":",
               counts_complete ? "exact bounded tree" : "unavailable",
               report.estimate_hash[0] ? "rectangular estimate plus declared allocations" : "incomplete",
               report.nodes ? "exact bounded tree" : "unavailable",
               counts_complete ? "upper bounds from declared range widths" : "unavailable",
               report.estimate_hash[0] ? "allocation estimate; not an RSS bound" : "unknown");
        if (report.estimate_hash[0])
            printf("{\"host\":%llu,\"device\":%llu,\"budgeted_host\":%llu}",
                   (unsigned long long)report.host_peak_bytes,
                   (unsigned long long)report.device_peak_bytes,
                   (unsigned long long)report.budgeted_host_bytes);
        else
            printf("null");
        printf(",\"checkpoint_disk_bytes\":");
        if (cfg.checkpoint_bytes == UINT64_MAX) printf("null");
        else printf("%llu", (unsigned long long)cfg.checkpoint_bytes);
        printf("}\n");
    }
    return report.verdict == PE_PREFLIGHT_FITS ? 0 : report.verdict == PE_PREFLIGHT_EXCEEDS ? 2 : 3;
}
