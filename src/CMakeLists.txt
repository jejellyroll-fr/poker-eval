# Main src CMakeLists.txt for modular structure
cmake_minimum_required(VERSION 3.16)
project(poker_eval_modular VERSION 1.0.0 LANGUAGES C)

# Add subdirectories in dependency order
add_subdirectory(core)
add_subdirectory(benchmarks)
add_subdirectory(utils)
add_subdirectory(games)
add_subdirectory(distributions)
add_subdirectory(range)
add_subdirectory(equity)
add_subdirectory(economics)
add_subdirectory(gpu)
add_subdirectory(examples)
add_subdirectory(ofc)

# Resolve the optional compression dependency before configuring the engine.
# The engine target uses this result to expose zstd-backed .pe_sol snapshots.
if(ENABLE_ZSTD)
    list(APPEND CMAKE_MODULE_PATH "${CMAKE_SOURCE_DIR}/cmake")
    find_package(ZSTD QUIET MODULE)
    if(ZSTD_FOUND AND TARGET ZSTD::ZSTD)
        set(POKER_EVAL_WITH_ZSTD ON)
        message(STATUS "zstd found, enabling compressed .pe_sol snapshots")
    else()
        set(POKER_EVAL_WITH_ZSTD OFF)
        message(STATUS "zstd not found, compressed .pe_sol snapshots disabled")
    endif()
else()
    set(POKER_EVAL_WITH_ZSTD OFF)
endif()
set(POKER_EVAL_WITH_ZSTD "${POKER_EVAL_WITH_ZSTD}" PARENT_SCOPE)

add_subdirectory(engine)

# Solver module (architecture v3). The hexagon's domain is declared here rather
# than through add_subdirectory: its sources are declared explicitly so the
# dependency direction remains reviewable. The domain links no engine,
# evaluator, or GPU backend; those arrive through driven ports.
add_library(poker_solver
    solver/domain/actions.c
    solver/domain/betting_state.c
    solver/domain/betting_vector.c
    solver/domain/holdem_river.c
    solver/domain/holdem_chance.c
    solver/domain/holdem_deals.c
    solver/domain/holdem_streets.c
    solver/domain/holdem_round.c
    solver/domain/variant.c
    solver/domain/variant_terminal.c
    solver/domain/omaha_deals.c
    solver/domain/preflop_deal_sampler.c
    solver/domain/preflop_betting.c
    solver/domain/preflop_allin_game.c
    solver/domain/cfr_external_adapter.c
    solver/domain/cluster.c
    solver/domain/runout_report.c
    solver/domain/omaha_river.c
    solver/domain/omaha_turn.c
    solver/domain/plo4_river_tree.c
    solver/domain/plo4_tree_profile.c
    solver/domain/plo4_certification.c
    solver/domain/plo4_flop_call_ev.c
    solver/domain/plo4_mass_index.c
    solver/adapters/plo4_strategy_analysis.c
    solver/domain/hand_features.c
    solver/domain/strategy_analysis.c
    solver/domain/strategy_conditional_mass.c
    solver/domain/strategy_transferability.c
    solver/domain/strategy_rules.c
    solver/domain/strategy_scorecard.c
    solver/adapters/strategy_rules_vector_adapter.c
    solver/adapters/plo4_cert_strategy_rules_adapter.c
    solver/adapters/plo4_cert_strategy_scorecard_adapter.c
    solver/domain/strategy_rule_comparison.c
    solver/domain/population_model.c
    solver/domain/strategy_practice.c
    solver/domain/pots.c
    solver/domain/solver.c
    solver/domain/registry.c
    solver/domain/config.c
    solver/domain/rng.c
    solver/domain/sampling_policy.c
    solver/domain/online_stats.c
    solver/domain/br_sampling.c
    solver/domain/storage_policy.c
    solver/domain/plan.c
    solver/domain/runtime.c
    solver/domain/work_unit.c
    solver/domain/work_scheduler.c
    solver/domain/work_priority.c
    solver/domain/cd_cfr_scheduler.c
    solver/domain/portfolio_experts.c
    solver/domain/dsas.c
    solver/domain/cgar_refinement.c
    solver/domain/work_protocol.c
    solver/domain/work_coordinator.c
    solver/domain/work_reducer.c
    solver/domain/work_executor.c
    solver/domain/safe_boundary.c
    solver/domain/mr_mccfr.c
    solver/domain/storage_v2.c
    solver/domain/adaptive_precision.c
    solver/domain/range.c
    solver/domain/reach.c
    solver/domain/blockers.c
    solver/domain/chance.c
    solver/domain/combinations.c
    solver/domain/telemetry.c
    solver/domain/traversal_full_vector.c
    solver/domain/batch.c
    solver/domain/regret_vanilla.c
    solver/domain/regret_plus.c
    solver/domain/regret_dcfr.c
    solver/domain/regret_vad.c
    solver/domain/regret_legacy_exp.c
    solver/domain/average.c
    solver/domain/pruning_rbp.c
    solver/domain/showdown_vector.c
    solver/domain/showdown_delta.c
    solver/domain/traversal_chance_vector.c
    solver/domain/traversal_external.c
    solver/domain/external_best_response.c
    solver/domain/traversal_outcome.c
    solver/domain/compute_layout.c
    solver/domain/best_response_ii.c
    solver/adapters/storage_ram.c
    solver/adapters/persist_checkpoint.c
    solver/adapters/compute_cpu_ref.c
    solver/adapters/compute_cpu_par.c
    solver/adapters/compute_simd.c
    solver/adapters/compute_gpu_updates.c
    solver/adapters/compute_cuda.c
    solver/adapters/compute_opencl.c
    solver/adapters/compute_hip.c
    solver/adapters/compute_metal.c
    solver/adapters/evaluator_equity.c
    solver/adapters/evaluator_gpu.c
    solver/adapters/monker_classes.c
    solver/adapters/monker_key.c
    solver/adapters/monker_strategy.c
    solver/adapters/multiboard_hu.c
    solver/domain/multiboard_joint.c
    solver/domain/multiboard_settlement.c
    solver/domain/multiboard_cards.c
    solver/adapters/multiboard_multiway.c
    solver/adapters/monker_tree_vector.c
    solver/adapters/monker_omaha_tree.c
    solver/adapters/monker_tree_reader.c
    solver/adapters/monker_mkr_reader.c
    solver/adapters/monker_filters.c
    solver/adapters/range_ppt.c
    solver/adapters/range_parser.c
    solver/adapters/telemetry_null.c
    solver/adapters/telemetry_stream.c
    solver/adapters/telemetry_callback.c
)

target_include_directories(poker_solver PRIVATE
    ${CMAKE_SOURCE_DIR}/include
    ${CMAKE_BINARY_DIR}/include
)

# The only link dependency of the domain, and it is a leaf: PCG32 lives in
# poker_core, which itself links nothing but libm. No engine, no evaluator, no
# GPU backend — those arrive through the driven ports.
# The range parser adapter needs the range engine. The edge is acyclic:
# poker-eval-range reaches poker_core, poker_equity and poker_distributions,
# and none of those links poker_solver.
target_link_libraries(poker_solver PUBLIC poker_core poker-eval-range poker_equity)

if(POKER_EVAL_WITH_ZLIB)
    target_compile_definitions(poker_solver PRIVATE PE_HAVE_ZLIB=1)
    target_link_libraries(poker_solver PRIVATE ZLIB::ZLIB)
endif()

if(POKER_EVAL_WITH_OPENMP)
    target_link_libraries(poker_solver PUBLIC OpenMP::OpenMP_C)
endif()

if(WIN32)
    target_link_libraries(poker_solver PRIVATE ws2_32)
endif()

# The adapter itself is always present, but only the CUDA build gets access to
# the existing batched GPU library and its CUDA headers/runtime.
if(TARGET poker_cuda_batch AND TARGET poker_gpu_unified)
    target_compile_definitions(poker_solver PRIVATE PE_COMPUTE_CUDA_AVAILABLE=1)
    target_compile_definitions(poker_solver PRIVATE PE_RUNTIME_CUDA_COMPILED=1)
    target_link_libraries(poker_solver PRIVATE poker_gpu_unified)
endif()

if(TARGET poker_opencl AND TARGET poker_gpu_unified)
    target_compile_definitions(poker_solver PRIVATE PE_COMPUTE_OPENCL_AVAILABLE=1)
    target_compile_definitions(poker_solver PRIVATE PE_RUNTIME_OPENCL_COMPILED=1)
    target_link_libraries(poker_solver PRIVATE poker_gpu_unified)
endif()

# HIP and Metal carry regret kernels only; neither has a batched terminal
# evaluator yet, so they do not depend on poker_gpu_unified.
if(TARGET poker_hip_regret)
    target_compile_definitions(poker_solver PRIVATE PE_COMPUTE_HIP_AVAILABLE=1)
    target_compile_definitions(poker_solver PRIVATE PE_RUNTIME_HIP_COMPILED=1)
    target_link_libraries(poker_solver PRIVATE poker_hip_regret)
endif()

if(TARGET poker_metal_regret)
    target_compile_definitions(poker_solver PRIVATE PE_COMPUTE_METAL_AVAILABLE=1)
    target_compile_definitions(poker_solver PRIVATE PE_RUNTIME_METAL_COMPILED=1)
    target_link_libraries(poker_solver PRIVATE poker_metal_regret)
endif()

install(TARGETS poker_solver
        EXPORT poker-eval-targets
    ARCHIVE DESTINATION lib
    LIBRARY DESTINATION lib
    RUNTIME DESTINATION bin)

# The modular libraries above are declared without an explicit type, so they
# follow BUILD_SHARED_LIBS. Apply the properties a shared build needs in one
# place rather than in each module.
set(POKER_EVAL_MODULES
    poker_core
    poker_utils
    poker_games
    poker_distributions
    poker_equity
    poker-eval-range
    poker_engine
    poker_betting
    poker_economics
    poker_ofc
    poker_solver
)

foreach(module IN LISTS POKER_EVAL_MODULES)
    set_target_properties(${module} PROPERTIES
        POSITION_INDEPENDENT_CODE ON
        # The C sources carry no dllexport annotations, so without this a
        # Windows shared build would produce DLLs exporting nothing.
        WINDOWS_EXPORT_ALL_SYMBOLS ON)
    if(BUILD_SHARED_LIBS)
        set_target_properties(${module} PROPERTIES
            VERSION ${PROJECT_VERSION}
            SOVERSION ${PROJECT_VERSION_MAJOR})
    endif()
endforeach()

# Issue #234 (Codex review): the solver's public structs pe_solver_config_t
# and pe_metrics_t grew (named convergence aggregates, sampling metadata),
# which changes the layout a caller compiled against poker_solver SOVERSION
# 1 expects; pe_solver_config_default() would write past the old caller's
# buffer and pe_solver_metrics() would overflow its output struct. Bump the
# solver's SOVERSION so the loader refuses that mix instead of corrupting
# memory. The solver ABI now versions independently of the package version.
# Issue #235: pe_metrics_t grew again (subsystem storage memory report and
# adapter_bytes), so the same reasoning bumps the solver ABI once more.
# Issue #235 (phase 6): pe_solver_config_t and pe_metrics_t grew again
# (storage_policy axis, tier and drop accounting on the metrics); the solver
# ABI bumps to SOVERSION 4 so an application built against the old headers
# fails at load time instead of corrupting memory.
# Issue #236: pe_preflop_allin_rules_t grew a complete_mask field for mixed
# complete/explicit PLO5/PLO6 ranges.  Bump the solver ABI again so callers
# built against the previous rules layout cannot be passed to this library.
# Issue #256: pe_solver_config_t (adaptive settings), pe_persist_target_t /
# pe_persist_source_t (sampler state) and pe_external_sampling_ctx_t
# (adaptive state) all grew; SOVERSION 6 keeps callers built against the
# SOVERSION 5 layouts from being handed this library.
# Issue #257: pe_solver_config_t (br_sampling), pe_external_br_config_t and
# pe_external_br_result_t (confidence-guided BR settings and totals) grew:
# SOVERSION 7.
# Issue #271: the same three structs grew again - br_priority on the solver
# config, the priority settings on the BR config and the priority snapshot on
# the BR result - so the solver ABI bumps once more: SOVERSION 8.  Same
# reasoning as #257: pe_solver_config_default() writes the whole struct, so a
# caller compiled against the smaller layout would have its buffer overrun.
# Issue #276: pe_preflop_betting_state_t grew a postflop_decision field, and
# pe_preflop_betting_game_t embeds that state by value as its root, so both
# grew (440 -> 448 and 752 -> 760 bytes on arm64).  pe_preflop_betting_game_init
# memsets the whole game struct in the caller's allocation, so an application
# built against the smaller layout would have its buffer overrun.  The solver
# ABI bumps once more: SOVERSION 9.
# Issue #354: pe_showdown_delta_metrics_t and
# pe_plo4_cert_delta_metrics_t grew cumulative update and memory fields. The
# snapshot APIs write these complete public structs, so callers built against
# the prior layouts must not load this library.
# Issue #354 follow-up: the solver dependency, traversal context and PLO4
# observer grew optional live terminal-reach trace callbacks. The solver ABI
# moves to 11 so older callers cannot pass undersized public structs.
# Version 12 extends persistence structs with the reach mode. Version 13
# extends the caller-owned vector game with public-card callbacks.
if(BUILD_SHARED_LIBS)
    set_target_properties(poker_solver PROPERTIES
        VERSION 13.0.0
        SOVERSION 13)

    # Issue #236: mpf_config_t and mpf_tree_range_profile_t gained public
    # complete-range fields.  Keep old applications from passing their
    # smaller struct layouts to the new engine ABI.
    # Issue #237: mpf_config_t and mpf_state_t gained the showdown field
    # (Omaha Hi/Lo) without a bump; SOVERSION 3 closes that gap.
    set_target_properties(poker_engine PROPERTIES
        VERSION 3.0.0
        SOVERSION 3)
endif()

# Create a combined interface library that includes all modules
add_library(poker_eval_modular INTERFACE)

# Link all modules
# Note: There is a circular dependency between poker_equity and poker_distributions:
# - plo_integration.c (distributions) calls CalculateEquityForRanges (equity)
# - AdvancedRangeParser.c (equity) uses symbols from distributions
# Shared libraries resolve this at load time, so the linker workarounds below are
# only needed for static archives.
if(BUILD_SHARED_LIBS)
    target_link_libraries(poker_eval_modular INTERFACE ${POKER_EVAL_MODULES})
elseif(UNIX AND NOT APPLE)
    # GNU ld supports --start-group/--end-group for circular dependencies
    target_link_libraries(poker_eval_modular INTERFACE
        -Wl,--start-group
        poker_core
        poker_utils
        poker_games
        poker_distributions
        poker_equity
        poker-eval-range
        poker_engine
        poker_betting
        poker_economics
        poker_ofc
        poker_solver
        -Wl,--end-group
    )
else()
    # macOS/Apple ld doesn't support --start-group, but handles circular deps differently
    # List libraries with circular dependencies multiple times if needed
    target_link_libraries(poker_eval_modular INTERFACE
        poker_core
        poker_utils
        poker_games
        poker_distributions
        poker_equity
        poker-eval-range
        poker_distributions
        poker_equity
        poker_engine
        poker_betting
        poker_economics
        poker_ofc
        poker_solver
    )
endif()

# Set include directories for the combined library
target_include_directories(poker_eval_modular INTERFACE
    $<BUILD_INTERFACE:${CMAKE_SOURCE_DIR}/include>
    $<BUILD_INTERFACE:${CMAKE_BINARY_DIR}/include>
    $<INSTALL_INTERFACE:include>
)

# Install the combined library
install(TARGETS poker_eval_modular
        EXPORT poker-eval-targets)

set_target_properties(poker_eval_modular PROPERTIES
    EXPORT_NAME poker-eval)

# Create an alias for backward compatibility
add_library(poker_eval ALIAS poker_eval_modular)
