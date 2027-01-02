/*
 * pe_solver_config.h - Orthogonal configuration axes (architecture v3, CTR-03)
 *
 * Copyright (C) 2026 poker-eval contributors
 *
 * The v2 solver configured itself with a pile of booleans — enable_dcfr,
 * enable_ecfr, enable_linear_avg, enable_mccfvfp — which made illegal
 * combinations expressible and legal ones hard to read. v3 replaces them with
 * independent axes: how the tree is walked, how regret accumulates, how the
 * policy is derived, how the average is weighted, what is pruned, and at what
 * precision. Presets sit on top as the user-facing surface and resolve to
 * explicit axis values (CTR-06).
 *
 * Nothing here decides anything. This header is vocabulary: the registry
 * validates a combination, and the execution plan records what was resolved.
 *
 * Enumerator values cross the public ABI. New values are appended; existing
 * ones never move.
 */

#ifndef POKER_EVAL_PE_SOLVER_CONFIG_H
#define POKER_EVAL_PE_SOLVER_CONFIG_H

#include <poker_eval/solver/pe_regret_dcfr.h>
#include <poker_eval/solver/pe_sampling_policy.h>
#include <poker_eval/solver/pe_storage_port.h>
#include <poker_eval/solver/pe_br_sampling.h>
#include <poker_eval/solver/pe_solver.h>
#include <poker_eval/solver/pe_storage_policy.h>
#include <poker_eval/solver/pe_compute_simd.h>
#include <poker_eval/solver/pe_work_priority.h>

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ------------------------------------------------------------------ *
 * Presets — the user-facing surface
 * ------------------------------------------------------------------ */

/*
 * A preset is a name for a combination of axes, not a mode of its own. The
 * registry expands it into explicit axis values and then validates those; a
 * preset never bypasses validation.
 *
 * PE_PRESET_CUSTOM means "the axes below are authoritative, expand nothing".
 * It is zero, so a configuration that sets its axes by hand needs no preset.
 */
typedef enum {
    PE_PRESET_CUSTOM = 0,
    PE_PRESET_CFR,               /* FULL_SCALAR + VANILLA + RM + UNIFORM     */
    PE_PRESET_CFR_VECTOR,        /* lane A reference                          */
    PE_PRESET_CFR_PLUS,          /* lane A, RM+ and delayed linear averaging  */
    PE_PRESET_DCFR,              /* lane A, discounted regret                 */
    PE_PRESET_CFR_PLUS_CHANCE,   /* lane A, sampled chance                    */
    PE_PRESET_EXTERNAL_MCCFR,    /* lane B                                    */
    PE_PRESET_EXTERNAL_DCFR,     /* lane B, only after External is validated  */
    PE_PRESET_OUTCOME_MCCFR,     /* lane B                                    */
    PE_PRESET_ECFR,              /* experimental, preserves v2 behaviour      */
    PE_PRESET_EXTERNAL_ECFR,     /* lane B, exponential opponent sampling     */
    PE_PRESET_LCFR,              /* Linear CFR, CPU F64 reference lane        */
    PE_PRESET_PCFR_PLUS,         /* Predictive RM+, CPU F64 reference lane    */
    PE_PRESET_HS_PCFR_PLUS_15,   /* HS-PCFR+(15), horizon from configuration  */
    PE_PRESET_HS_PCFR_PLUS_30,   /* HS-PCFR+(30), horizon from configuration  */
    PE_PRESET_PDCFR_PLUS,        /* weighted predictive RM+, CPU F64 lane    */
    PE_PRESET_WOP_CFR,           /* warm-started optimistic predictive CFR    */
    PE_PRESET_VAD_CFR,           /* volatility-adaptive discounted CFR       */
    PE_PRESET_COUNT
} pe_algorithm_preset_t;

/* Explicit research-only ablations for the experimental VAD/WOP policies.
   A selected ablation changes exactly one named mechanism and is recorded in
   the execution plan and checkpoints. */
typedef enum {
    PE_EXPERIMENTAL_ABLATION_NONE = 0,
    PE_EXPERIMENTAL_ABLATION_NO_WARMUP,
    PE_EXPERIMENTAL_ABLATION_NO_PREDICTION,
    PE_EXPERIMENTAL_ABLATION_NO_DISCOUNT,
    PE_EXPERIMENTAL_ABLATION_COUNT
} pe_experimental_ablation_t;

/* ------------------------------------------------------------------ *
 * Axis: how the tree is walked
 * ------------------------------------------------------------------ */

typedef enum {
    /* Lane A — values carried per combo. */
    PE_TRAVERSAL_FULL_VECTOR = 0,   /* every action, every chance outcome    */
    PE_TRAVERSAL_CHANCE_VECTOR,     /* every action, sampled chance          */

    /* Reference oracle — one value per state. Correct, slow, and the yardstick
       every other traversal is measured against. */
    PE_TRAVERSAL_FULL_SCALAR,

    /* Lane B — sampled. */
    PE_TRAVERSAL_EXTERNAL_SAMPLING, /* chance and opponents sampled          */
    PE_TRAVERSAL_OUTCOME_SAMPLING,  /* a single trajectory                   */

    PE_TRAVERSAL_COUNT
} pe_traversal_mode_t;

/* ------------------------------------------------------------------ *
 * Axis: how regret accumulates
 * ------------------------------------------------------------------ */

typedef enum {
    PE_REGRET_VANILLA = 0,   /* plain accumulation                            */
    PE_REGRET_PLUS,          /* CFR+: regret matching+ and clamp at zero      */
    PE_REGRET_DCFR,          /* discounted, alpha/beta/gamma below            */
    PE_REGRET_LEGACY_EXP,    /* preserves the v2 ECFR behaviour as-is         */
    PE_REGRET_LINEAR,        /* LCFR: iteration-weighted regret increments   */
    PE_REGRET_PREDICTIVE_PLUS, /* PCFR+: predictive RM+ with clipped regrets */
    PE_REGRET_PREDICTIVE_DISCOUNTED_PLUS, /* PDCFR+: weighted predictive RM+ */
    PE_REGRET_WOP,               /* WOP-CFR: discounted, optimistic, powered */
    PE_REGRET_VAD,               /* VAD-CFR: adaptive asymmetric regret */
    PE_REGRET_COUNT
} pe_regret_mode_t;

/* ------------------------------------------------------------------ *
 * Axis: how the policy is derived from regret
 * ------------------------------------------------------------------ */

typedef enum {
    PE_POLICY_REGRET_MATCHING = 0,
    PE_POLICY_EXPONENTIAL,          /* softmax over regret, temperature below */
    PE_POLICY_COUNT
} pe_policy_mode_t;

/* ------------------------------------------------------------------ *
 * Axis: how the average strategy is weighted
 * ------------------------------------------------------------------ */

typedef enum {
    PE_AVG_UNIFORM = 0,
    PE_AVG_LINEAR,           /* weight t                                      */
    PE_AVG_POWER,            /* weight (t/(t+1))^gamma, DCFR's companion      */
    PE_AVG_DELAYED_LINEAR,   /* skip the first averaging_delay iterations     */
    PE_AVG_IMPORTANCE,       /* inverse sampling-probability correction       */
    PE_AVG_QUADRATIC,        /* PCFR+: iteration-squared policy weights      */
    PE_AVG_COUNT
} pe_averaging_mode_t;

/** Training-free HS gamma schedules for HS-PCFR+. */
typedef enum {
    PE_PCFR_SCHEDULE_FIXED = 0,
    PE_PCFR_SCHEDULE_HS15,
    PE_PCFR_SCHEDULE_HS30,
    PE_PCFR_SCHEDULE_COUNT
} pe_pcfr_schedule_t;

/* ------------------------------------------------------------------ *
 * Axis: pruning
 * ------------------------------------------------------------------ */

typedef enum {
    PE_PRUNE_NONE = 0,
    PE_PRUNE_RBP,            /* regret-based pruning                          */
    PE_PRUNE_COUNT
} pe_pruning_mode_t;

/* ------------------------------------------------------------------ *
 * Axis: numeric precision
 * ------------------------------------------------------------------ */

/* Precision types are part of the storage-port vocabulary. */

/* ------------------------------------------------------------------ *
 * Axis: which backend runs which stage
 * ------------------------------------------------------------------ */

typedef enum {
    PE_COMPUTE_AUTO = 0,     /* let the resolver choose, per stage            */
    PE_COMPUTE_CPU_REF,      /* one thread, F64, batch of 1, stable order     */
    PE_COMPUTE_CPU_PAR,
    PE_COMPUTE_CUDA,
    PE_COMPUTE_OPENCL,
    PE_COMPUTE_HIP,          /* AMD ROCm; same kernels as CUDA                */
    PE_COMPUTE_METAL,        /* Apple GPU, unified memory                     */
    PE_COMPUTE_COUNT
} pe_compute_kind_t;

/*
 * True for every backend that runs on a device rather than the host.
 *
 * This exists so that adding a backend is one enum entry plus one line here,
 * instead of an edit to every `kind == CUDA || kind == OPENCL` test scattered
 * across the plan, the runtime probe, the solver and the work distribution --
 * the shape a missed site takes is a GPU that silently skips parity gating.
 */
static inline int pe_compute_kind_is_gpu(pe_compute_kind_t kind)
{
    return kind == PE_COMPUTE_CUDA || kind == PE_COMPUTE_OPENCL ||
           kind == PE_COMPUTE_HIP || kind == PE_COMPUTE_METAL;
}

/*
 * Backends are chosen per stage, so terminal evaluation can run on a GPU long
 * before the traversal does. A stage left at PE_COMPUTE_AUTO follows
 * pe_execution_config_t::backend, and AUTO there means the resolver decides.
 */
typedef struct {
    pe_compute_kind_t traversal;
    pe_compute_kind_t update;
    pe_compute_kind_t terminal_eval;
} pe_stage_backends_t;

/* ------------------------------------------------------------------ *
 * Algorithm configuration
 * ------------------------------------------------------------------ */

typedef struct {
    pe_algorithm_preset_t preset;   /* CUSTOM = the axes below are used as-is */

    pe_traversal_mode_t   traversal;
    pe_regret_mode_t      regret;
    pe_policy_mode_t      policy;
    pe_averaging_mode_t   averaging;
    pe_pruning_mode_t     pruning;

    /* Discounted CFR. Canonical defaults from Brown & Sandholm: positive
       regrets are scaled by t^alpha/(t^alpha+1), negative ones by
       t^beta/(t^beta+1), and the average contribution by (t/(t+1))^gamma.
       Read only when regret is PE_REGRET_DCFR (alpha, beta) or averaging is
       PE_AVG_POWER (gamma). */
    double dcfr_alpha;
    double dcfr_beta;
    double dcfr_gamma;

    /* Temperature of PE_POLICY_EXPONENTIAL. */
    double exponential_lambda;

    /* Iterations skipped by PE_AVG_DELAYED_LINEAR. */
    int averaging_delay;

    /* Exploration of PE_TRAVERSAL_OUTCOME_SAMPLING, in [0, 1]. */
    double outcome_epsilon;

    /* Lane B, external sampling only: how chance draws distribute traversal
     * work across streets (ISS-232). STANDARD keeps one draw per chance
     * visit. STREET_BALANCED draws a chance node street_replicates[] times
     * per visit and returns their mean — the unbiasedness correction — so
     * deep streets receive that factor more useful updates per iteration.
     * Read by PE_TRAVERSAL_EXTERNAL_SAMPLING; ignored elsewhere. */
    pe_sampling_policy_t sampling_policy;
    /* Per-street replicate table (pe_holdem_street_t indexing). 0 means 1;
       only meaningful when sampling_policy is PE_SAMPLING_STREET_BALANCED. */
    uint16_t street_replicates[PE_SAMPLING_STREET_COUNT];
    /* Issue #256: settings of PE_SAMPLING_ADAPTIVE_VARIANCE. All-zero selects
       the defaults; read only when sampling_policy selects it. */
    pe_adaptive_sampling_t adaptive;

    /* Issue #284: how the DCFR exponents change over iterations. FIXED keeps
       dcfr_alpha/beta/gamma for the whole solve and is the control; HS15 and
       HS30 are the training-free hyperparameter schedules, where the horizon
       is n in the schedule equations (1000 in the paper's experiments). Read
       only when regret is PE_REGRET_DCFR; the averaging weight uses the
       scheduled gamma when averaging is PE_AVG_POWER. */
    pe_dcfr_schedule_t dcfr_schedule;
    uint64_t dcfr_schedule_horizon;

    /* Issue #339: HS-PCFR+ changes only gamma in the recursive quadratic
       averaging rule. The horizon is n in gamma(t)=G-5*min(t,n)/n. */
    pe_pcfr_schedule_t pcfr_schedule;
    uint64_t pcfr_schedule_horizon;

    /* Issue #340: PDCFR+ uses alpha to discount cumulative regrets and gamma
       to recursively weight the average strategy. Defaults match the paper's
       reported PDCFR+ experiments (2.3 and 5). */
    double pdcfr_alpha;
    double pdcfr_gamma;

    /* WOP-CFR skips average-policy accumulation for this many iterations. */
    uint64_t wop_warmup_iterations;

    /* VAD-CFR hard warm-start for average-policy accumulation. */
    uint64_t vad_warmup_iterations;

    /* Research-only one-factor ablation. Valid only for WOP-CFR and VAD-CFR. */
    pe_experimental_ablation_t experimental_ablation;
} pe_algorithm_config_t;

/* ------------------------------------------------------------------ *
 * Execution configuration
 * ------------------------------------------------------------------ */

typedef struct {
    /* Backend for every stage left at PE_COMPUTE_AUTO in `stages`. */
    pe_compute_kind_t   backend;
    pe_stage_backends_t stages;

    pe_precision_mode_t precision;
    /* Per-block absolute storage-error budget for PE_PREC_ADAPTIVE. */
    double precision_error_budget;

    /* ISS-235 (phase 6): explicit storage tier. The selected mode decides
     * which streets keep derived decoded state and which re-materialise it
     * on demand; it never changes strategy results. Visible in the execution
     * plan, the CLI/Studio diagnostics and the metrics. */
    pe_storage_policy_t storage_policy;

    /* Device index for a GPU backend; -1 selects any available device. */
    int device_id;

    /* Threads for PE_COMPUTE_CPU_PAR. 0 asks the backend to decide. */
    int cpu_threads;

    /* Require bit-identical results across runs with the same seed. Refuses
       any backend that cannot promise it rather than quietly relaxing. */
    int deterministic;

    /* Batch sizes crossing the compute port. 0 lets the resolved plan pick a
       size from the backend's capabilities. Batching is what keeps the port
       cheap: it is crossed once per batch, never once per node. */
    size_t sample_batch_size;
    size_t terminal_batch_size;
    size_t update_batch_size;

    /*
     * Host memory the solve may use, in bytes. 0 means no budget.
     *
     * Memory is an input here, not a consequence discovered when the machine
     * starts swapping: pe_solver_validate() refuses a configuration whose
     * estimate exceeds it, before anything is allocated.
     */
    uint64_t max_ram_bytes;

    /* Currency conversion used by exploitability stopping. */
    double big_blind;

    /* Selectable SIMD kernel for CPU strategies/updates/reductions. AUTO picks
       the widest kernel compiled and supported on this host; an explicit ISA
       that is not available is refused before execution. Appended to keep
       positional initializers source compatible. */
    pe_simd_kernel_t simd_kernel;
} pe_execution_config_t;

/*
 * How big the problem is expected to be.
 *
 * Supplied by the caller for now. Once the game port exists the game will fill
 * it — a game knows its own tree — but the estimate has to work before that,
 * because deciding whether a solve fits is exactly the question one asks
 * before committing to it.
 *
 * The counts are averages: an estimate is a budget check, not an inventory.
 */
typedef struct {
    uint64_t expected_infosets;
    uint16_t expected_actions;
    /** 1 outside the vector lane. */
    pe_combo_count_t expected_combos;
} pe_problem_config_t;

/* ------------------------------------------------------------------ *
 * Solver configuration
 * ------------------------------------------------------------------ */

/* Completes the tag forward-declared in pe_solver.h. */
struct pe_solver_config_t {
    pe_algorithm_config_t algorithm;
    pe_execution_config_t execution;
    pe_problem_config_t problem;

    /* Seed of the solver's root RNG stream. Every derived stream is a
       reproducible function of it, so the same seed replays the same run. */
    uint64_t seed;

    /* Stop after this many iterations. 0 means no iteration limit, in which
       case another stop condition must apply or the solve never ends. */
    uint64_t max_iterations;

    /* BR-04: zero disables the exploitability stop condition. */
    double target_exploitability_mbb;
    /* Issue #234: additional multiplayer stopping criteria, in mbb/game.
       Zero disables each. A stop fires when every enabled (non-zero) target
       is satisfied by the last BR measurement. When the measurement is
       sampled (br_mode PE_BR_SAMPLED) reaching a target is an empirical
       observation, never a guarantee of equilibrium. Requires
       execution.big_blind > 0. */
    double target_nash_conv_mbb;
    double target_max_br_gap_mbb;
    uint64_t exploitability_interval;

    /* Number of sampled trajectories used by each empirical BR check. Zero
       keeps the adapter default. This is deliberately separate from
       exploitability_interval: the latter controls *when* a check runs, not
       how expensive the check is. */
    uint32_t br_samples;

    /* Issue #233: how each BR check is measured. PE_BR_SAMPLED (the default)
       estimates from trajectories. PE_BR_EXACT traverses the tree
       deterministically and requires the external adapter to enumerate
       chance; when it cannot, the check fails with PE_SOLVER_ERR_EXECUTION
       instead of silently sampling. PE_BR_AUTO tries exact first and falls
       back to sampled, with the mode actually used reported on the metrics. */
    pe_br_mode_t br_mode;

    /* Issue #257: confidence-guided evaluation of each sampled BR decision
       (see pe_br_sampling.h). All-zero (max_samples 0) keeps one rollout per
       action. It only changes how exploitability is measured, never the CFR
       updates. */
    pe_br_sampling_config_t br_sampling;

    /* Issue #271: how the sampled BR's per-decision sample cap is spread over
       the decisions (see pe_work_priority.h). All-zero is FIFO, which leaves
       every decision at br_sampling's max_samples - the historical path. It
       needs br_sampling on; on its own it does nothing. Like br_sampling it
       only changes how exploitability is measured, never the CFR updates. */
    pe_work_priority_config_t br_priority;
    /* Opt-in CUDA stream events for full-vector updates. */
    int profile_cuda_updates;
};

/* ------------------------------------------------------------------ *
 * Defaults
 * ------------------------------------------------------------------ */

/**
 * The reference configuration: exhaustive scalar traversal, vanilla regret,
 * regret matching, uniform averaging, no pruning, F64, on the single-threaded
 * reference backend. It is the slowest and the most trustworthy combination —
 * the one every other plan is checked against — which is why it is the default.
 *
 * NOTE: a zero-initialised pe_solver_config_t is NOT this configuration. The
 * axes are ordered for reading (lane A first, then the oracle, then lane B),
 * so zero means PE_TRAVERSAL_FULL_VECTOR on an AUTO backend. Always start from
 * this function rather than from `{0}`; test_pe_solver_config pins the
 * difference so it cannot be forgotten.
 */
pe_solver_config_t pe_solver_config_default(void);

#ifdef __cplusplus
}
#endif

#endif /* POKER_EVAL_PE_SOLVER_CONFIG_H */
