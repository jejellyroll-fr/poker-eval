get_filename_component(_native_test_compiler_bin "${CMAKE_C_COMPILER}" DIRECTORY)

# Ensure OpenMP flag is honored for test gating
add_executable(test_cuda_residency_probe_mock test_cuda_residency_probe_mock.cpp)
target_include_directories(test_cuda_residency_probe_mock PRIVATE ${PROJECT_SOURCE_DIR}/include)
add_test(NAME test_cuda_residency_probe_mock COMMAND test_cuda_residency_probe_mock)

if(NOT ENABLE_OPENMP)
    set(OpenMP_FOUND FALSE)
endif()

# Keep assert() live in test binaries whatever the build type.
#
# Release configures -DNDEBUG (both from CMAKE_C_FLAGS_RELEASE and from the
# top-level add_compile_options), which expands assert() to nothing. The
# "Release Build & Tests" CI job runs the whole suite in that configuration, so
# every assertion-based test silently degraded into a no-op that always passed
# regardless of what the code did (see issue #211).
#
# This is a directory-level option, so it applies to every target defined in
# tests/ and lands after the inherited -DNDEBUG on the command line, where the
# last -D/-U wins. The library itself is untouched and still ships with
# assertions disabled in Release.
if(MSVC)
    add_compile_options(/UNDEBUG)
else()
    add_compile_options(-UNDEBUG)
endif()

# Some OpenMP runtimes fall back to /tmp for temp files and warn if it is not writable.
set(PE_TEST_TMPDIR "${CMAKE_BINARY_DIR}/tmp")
file(MAKE_DIRECTORY "${PE_TEST_TMPDIR}")



# Unity framework setup
# Check if Unity is available, if not download it
if(NOT EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/unity/src/unity.c")
    message(STATUS "Unity not found, downloading...")
    find_package(Git REQUIRED)
    execute_process(
        COMMAND ${GIT_EXECUTABLE} clone https://github.com/ThrowTheSwitch/Unity.git unity
        WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
        RESULT_VARIABLE git_result
        OUTPUT_QUIET
        ERROR_QUIET
    )
    if(NOT git_result EQUAL "0")
        message(FATAL_ERROR "Failed to download Unity framework")
    endif()
    message(STATUS "Unity downloaded successfully")
endif()

add_library(unity STATIC unity/src/unity.c)
target_include_directories(unity PUBLIC unity/src)
if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
    # Unity is vendored third-party code; keep project warnings visible without
    # making compiler-version-specific diagnostics fatal.
    target_compile_options(unity PRIVATE -Wno-error -Wno-float-equal)
endif()
# UNITY_SUPPORT_64 is auto-detected only when long or pointers are 64-bit, so a
# 32-bit target such as the armhf cross-build loses it. There the 64-bit
# assertion macros expand to an unconditional "64-bit support not available"
# failure that references neither of its arguments, which both breaks the build
# under -Werror=unused-variable and would fail every such test at runtime.
# Unity handles 64-bit on a 32-bit target through long long, and this library's
# card masks are 64-bit throughout, so ask for it explicitly. PUBLIC because the
# macros live in the header the tests include.
target_compile_definitions(unity PUBLIC UNITY_INCLUDE_DOUBLE UNITY_SUPPORT_64)

# Helper function to add Unity tests
function(add_unity_test test_name source_file)
    add_executable(${test_name} ${source_file})
    target_include_directories(${test_name} PRIVATE
        unity/src
        ${CMAKE_SOURCE_DIR}/include
        ${CMAKE_SOURCE_DIR}/include/inlines
        ${CMAKE_BINARY_DIR}/include
    )
    # -Wno-stack-usage is GCC-specific, Clang doesn't support it
    if(CMAKE_C_COMPILER_ID STREQUAL "GNU")
        target_compile_options(${test_name} PRIVATE -Wno-error -Wno-stack-usage)
    elseif(CMAKE_C_COMPILER_ID MATCHES "Clang")
        target_compile_options(${test_name} PRIVATE -Wno-error)
    endif()
    target_link_libraries(${test_name} PRIVATE unity)
    if(TARGET poker_eval_modular)
        target_link_libraries(${test_name} PRIVATE poker_eval_modular)
    elseif(TARGET poker-eval)
        target_link_libraries(${test_name} PRIVATE poker-eval)
    else()
        target_link_libraries(${test_name} PRIVATE poker-eval-static)
    endif()
    if(NOT APPLE)
        target_link_libraries(${test_name} PRIVATE m)
    endif()
    add_test(NAME ${test_name} COMMAND ${test_name})
    if("${test_name}" STREQUAL "test_montecarlo_convergence_unity")
        set_tests_properties(${test_name} PROPERTIES TIMEOUT 600)
    elseif("${test_name}" STREQUAL "test_mpf_stack_index")
        # Includes a 6-player asym/sym memory-ratio benchmark that is slow under ASan/UBSan.
        set_tests_properties(${test_name} PROPERTIES TIMEOUT 300)
    else()
        set_tests_properties(${test_name} PROPERTIES TIMEOUT 30)
    endif()

    # Auto-label tests by name for easier filtering
    string(TOLOWER "${test_name}" _lname)
    set(_labels "")
    # range/equity detection
    string(FIND "${_lname}" "range_equity" _has_req)
    string(FIND "${_lname}" "equity" _has_eq)
    string(FIND "${_lname}" "enumerate" _has_enum)
    string(FIND "${_lname}" "range_parser" _has_rp)
    if(NOT _has_req EQUAL -1 OR NOT _has_eq EQUAL -1)
        list(APPEND _labels "equity")
    endif()
    if(NOT _has_enum EQUAL -1 OR NOT _has_rp EQUAL -1)
        list(APPEND _labels "range")
    endif()
    # engine detection
    string(FIND "${_lname}" "engine" _has_engine)
    string(FIND "${_lname}" "game_engine" _has_game_engine)
    if(NOT _has_engine EQUAL -1 OR NOT _has_game_engine EQUAL -1)
        list(APPEND _labels "engine")
    endif()
    # betting detection (conservative)
    string(FIND "${_lname}" "betting" _has_betting)
    string(FIND "${_lname}" "side_pot" _has_sidepot)
    if(NOT _has_betting EQUAL -1 OR NOT _has_sidepot EQUAL -1)
        list(APPEND _labels "betting")
    endif()
    # core detection
    string(FIND "${_lname}" "card" _has_card)
    string(FIND "${_lname}" "deck" _has_deck)
    string(FIND "${_lname}" "handval" _has_handval)
    string(FIND "${_lname}" "hand_evaluation" _has_handeval)
    string(FIND "${_lname}" "mask" _has_mask)
    string(FIND "${_lname}" "eval_cache" _has_evalcache)
    string(FIND "${_lname}" "eval_context" _has_evalctx)
    string(FIND "${_lname}" "wrapper" _has_wrapper)
    string(FIND "${_lname}" "rules" _has_rules)
    if(NOT _has_card EQUAL -1 OR NOT _has_deck EQUAL -1 OR NOT _has_handval EQUAL -1 OR
       NOT _has_handeval EQUAL -1 OR NOT _has_mask EQUAL -1 OR NOT _has_evalcache EQUAL -1 OR
       NOT _has_evalctx EQUAL -1 OR NOT _has_wrapper EQUAL -1 OR NOT _has_rules EQUAL -1)
        list(APPEND _labels "core")
    endif()
    if(_labels)
        list(JOIN _labels ";" _labels_joined)
        set_tests_properties(${test_name} PROPERTIES LABELS "${_labels_joined}")
    endif()
endfunction()

# Unity-based unit tests
add_unity_test(test_card_unity test_card_unity.c)

# Unity-based integration tests
add_unity_test(test_integration_example unity_tests/test_integration_example.c)

# Unity-based benchmark tests
add_unity_test(test_benchmark_example unity_tests/test_benchmark_example.c)

# Use the corrected versions (now in original files)
add_unity_test(test_pineapple_unity unity_tests/test_pineapple_unity.c)
add_unity_test(test_pineapple8_unity unity_tests/test_pineapple8_unity.c)
add_unity_test(test_pineapple_variants_unity unity_tests/test_pineapple_variants_unity.c)
add_unity_test(test_pineapple_batched_unity unity_tests/test_pineapple_batched_unity.c)
set_tests_properties(test_pineapple_batched_unity PROPERTIES TIMEOUT 300)
add_unity_test(test_montecarlo_convergence_unity unity_tests/test_montecarlo_convergence_unity.c)
add_unity_test(test_drawmaha_unity unity_tests/test_drawmaha_unity.c)
add_unity_test(test_draw_optimizer test_draw_optimizer.c)
add_unity_test(test_draw_optimizer_fn test_draw_optimizer_fn.c)
add_unity_test(test_video_poker_strategy test_video_poker_strategy.c)

# New extended Unity tests for 80% coverage
add_unity_test(test_range_equity_per_matchup_budget unity_tests/test_range_equity_per_matchup_budget.c)
add_unity_test(test_enumerate_unity unity_tests/test_enumerate_unity.c)
add_unity_test(test_enumerate_comprehensive unity_tests/test_enumerate_comprehensive.c)
add_unity_test(test_enumerate_games_coverage unity_tests/test_enumerate_games_coverage.c)
add_unity_test(test_enumerate_extended unity_tests/test_enumerate_extended.c)
add_unity_test(test_range_equity_games_coverage unity_tests/test_range_equity_games_coverage.c)
add_unity_test(test_stud_draw_games unity_tests/test_stud_draw_games.c)
add_unity_test(test_lowball_eval unity_tests/test_lowball_eval.c)
add_unity_test(test_card_converter unity_tests/test_card_converter.c)
add_unity_test(test_universal_deck unity_tests/test_universal_deck.c)
add_unity_test(test_generalized_deck unity_tests/test_generalized_deck.c)
add_unity_test(test_modern_combinations unity_tests/test_modern_combinations.c)
add_unity_test(test_deck_unity unity_tests/test_deck_unity.c)
add_unity_test(test_handval_unity unity_tests/test_handval_unity.c)
# ISSUE-04 (#160): configurable hand ranking rules
add_unity_test(test_configurable_ranking test_configurable_ranking.c)
# ISSUE #316: Sökö (Canadian Stud) as a public game
add_unity_test(test_soko_game test_soko_game.c)
set_tests_properties(test_soko_game PROPERTIES
    LABELS "equity;enumerate;soko" TIMEOUT 120)
# ISSUE #316 follow-ups: shared game names, exhaustive oracle, boardless
# equity matrix, street-aware equity.
add_unity_test(test_game_names test_game_names.c)
set_tests_properties(test_game_names PROPERTIES LABELS "core;soko" TIMEOUT 60)
add_unity_test(test_soko_oracle test_soko_oracle.c)
set_tests_properties(test_soko_oracle PROPERTIES
    LABELS "distributions;soko" TIMEOUT 120)
add_unity_test(test_equity_no_board_games test_equity_no_board_games.c)
set_tests_properties(test_equity_no_board_games PROPERTIES
    LABELS "equity;soko" TIMEOUT 120)
add_unity_test(test_soko_street test_soko_street.c)
set_tests_properties(test_soko_street PROPERTIES
    LABELS "equity;soko" TIMEOUT 120)
add_unity_test(test_soko_order test_soko_order.c)
set_tests_properties(test_soko_order PROPERTIES
    LABELS "ranking;soko" TIMEOUT 120)
add_unity_test(test_range_equity_interval test_range_equity_interval.c)
set_tests_properties(test_range_equity_interval PROPERTIES
    LABELS "equity" TIMEOUT 180)
# ISSUE-02 (#158): automated hand distribution & combinatorial probability engine
add_unity_test(test_hand_distribution test_hand_distribution.c)
add_unity_test(test_transition_distribution test_transition_distribution.c)
# ISSUE-05 (#161): generalized wildcard policy
add_unity_test(test_wildcard_policy test_wildcard_policy.c)
# This Unity test relies on MT auto-selection symbols; skip when OpenMP is disabled
if(ENABLE_OPENMP)
    add_unity_test(test_range_equity_unity unity_tests/test_range_equity_unity.c)
    set_tests_properties(test_range_equity_unity PROPERTIES TIMEOUT 180)
    set_property(TEST test_range_equity_unity APPEND PROPERTY LABELS "slow")

    # Additional comprehensive range equity tests
    add_unity_test(test_range_equity_comprehensive unity_tests/test_range_equity_comprehensive.c)
    set_tests_properties(test_range_equity_comprehensive PROPERTIES TIMEOUT 180)
    set_property(TEST test_range_equity_comprehensive APPEND PROPERTY LABELS "slow")
    
    # Edge case tests for RangeEquity.c
    add_unity_test(test_range_equity_edge_cases unity_tests/test_range_equity_edge_cases.c)
else()
    message(WARNING "Skipping test_range_equity_unity: OpenMP not enabled")
endif()
add_unity_test(test_omaha_unity unity_tests/test_omaha_unity.c)

# Comprehensive tests for distributions and game variants
add_unity_test(test_distributions_comprehensive unity_tests/test_distributions_comprehensive.c)
add_unity_test(test_game_variants_coverage unity_tests/test_game_variants_coverage.c)

# Section 7.2: Pre-flop/Flop equity tests
add_unity_test(test_preflop_equity test_preflop_equity.c)
add_unity_test(test_short_deck_trips test_short_deck_trips.c)
set(_preflop_timeout 180)
if(MSVC)
    set(_preflop_timeout 300)
endif()
set_tests_properties(test_preflop_equity PROPERTIES TIMEOUT ${_preflop_timeout})

# Pre-flop table validation (standalone executable)
add_executable(validate_preflop_table validate_preflop_table.c)
target_include_directories(validate_preflop_table PRIVATE
    ${CMAKE_SOURCE_DIR}/include
    ${CMAKE_BINARY_DIR}/include
)
target_link_libraries(validate_preflop_table PRIVATE
    poker_equity
    poker_core
    poker_utils
    poker_distributions
)
if(NOT APPLE)
    target_link_libraries(validate_preflop_table PRIVATE m)
endif()
set_target_properties(validate_preflop_table PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}
)

# Test programs
set(TEST_SOURCES
    # Core functionality tests
    test_card.c
    test_cardconverter.c
    test_deck_operations.c
    test_hand_evaluation_high.c
    test_lowball.c
    test_handagnostichand.c
    test_cfr_metrics.c
    test_mpf_export.c
    test_mpf_perf_stats.c

    # Distribution tests
    omaha_distribution_test.c
    stud_distribution_test.c

    # Equity tests
    test_simple_equity.c
    test_range_equity_mt.c
    test_range_equity_seed_determinism.c
    test_range_equity_aavs_kk.c
    test_multiway_equity.c
    test_range_equity_weighted.c
    test_low_eval.c
    test_low_qualifiers.c
    test_low_7card_best5.c
    test_flop_texture.c

    # Optimization tests
    test_eval_cache.c
    test_eval_cache_realistic.c
    test_simd_operations.c
    test_batched_montecarlo.c
    test_micro_optimizations.c
    test_aligned_tables.c

    # Game-specific tests
    test_omaha_simple.c
    test_omaha_dynamic_allocation.c
    test_PLONomenclature.c
    test_scoop_count.c

    # Joker tests
    test_joker_support.c
    test_joker_conversion.c
    test_joker_enum.c
    test_joker_games.c
    test_joker_hands.c
    test_joker_macro.c
    test_joker_mask_ops.c
    test_joker_multiplayer.c
    test_pokenum_joker.c
    joker_eval_test.c
    joktest1.c

    # Enumeration tests
    enumtest1.c
    enumtest2.c
    enumtest3.c
    enumtest5.c
    enumtest7.c
    test_enum_basic.c

    # Other tests
    razz.c
    shortdecktest.c
    test_short_deck_simple.c
    test_badugi.c
    test_cardmask_layout.c
    test_cache_demo.c
    simple_alignment_test.c
    test_mpf_tree_parser.c
    test_tree_editor_model.c
    test_pe_analysis_model.c
    # Registered here because scripts/check_test_registration.sh found no entry
    # for it; PR #601 adds the same two hunks on its own branch.
    test_pe_tree_outline.c
    test_pe_population_policy.c
    test_pe_population_model.c

    # Tests that sat in tests/ with no CMake entry until now.
    test_canonical_simple.c
    test_plo5_6_enum.c
    test_simple_range.c
    test_fusion_basic.c
    test_hilo_property_validation.c
    test_cardmask_compat.c
    test_cardmask_simple.c
    test_pineapple_basic.c
    test_short_deck_rules_verification.c
    test_stud_advanced_features.c
    test_7to5_performance.c
    test_hilo_optimization.c

    # Betting API tests
    test_betting_api.c

    # Modern API tests
    test_modern_api.c

    # Drawmaha tests
    test_drawmaha_basic.c
    test_drawmaha_enum.c
    test_drawmaha_ties.c

    test_mixed_game.c

    # Open Face Chinese Poker tests
    test_ofc_basic.c
    test_ofc_scoring.c
    test_ofc_comprehensive.c
    test_ofc_final.c
    test_ofc_foul_risk.c
    test_ismcts_basic.c

    # Range parser tests
    test_advanced_range_parser.c
    test_omaha_range_parser.c
    test_stud_range_parser.c
    test_range_cache.c
    test_range_utils.c
    test_range_integration.c
    test_spot_filter.c

    # FEAT-10 (#146): sparse stack-config indexer + compact reach map
    test_mpf_stack_index.c

    # ICM Calculator tests
    test_icm_calculator.c

    # Section 7.3: Run It Twice tests
    test_run_it_twice.c

    # New Implementation tests
    test_omaha5.c
    test_omaha6.c
    test_courchevel.c
    test_rake.c
    test_icm.c
    test_icm_asymmetric.c
    test_pko.c
    test_pko_ranges.c
    test_pko_showdown.c
    test_hrc_import.c
    test_hrc.c
    test_fgs_tree.c
    test_bounty_transition.c
    test_fgs_future.c
    test_fgs_generate.c
    test_nn_depth_value.c
    test_push_fold.c
    test_push_fold_multiway.c
    test_draw_chance.c
    test_draw_multiplayer_chance.c
    test_draw_game_adapter.c
    test_a5_triple_draw.c
    test_paytable_ev.c
)

# Narrow parser harness for the outcome-blind v2.1 action-tree fixture.
# It is built explicitly by the research preflight and is not an EV test.
add_executable(validate_v21_native_action_preflight
    validate_v21_native_action_preflight.c
)
target_include_directories(validate_v21_native_action_preflight PRIVATE
    ${CMAKE_SOURCE_DIR}/include
    ${CMAKE_SOURCE_DIR}/include/inlines
    ${CMAKE_BINARY_DIR}/include
)
if(TARGET poker_eval_modular)
    target_link_libraries(validate_v21_native_action_preflight PRIVATE poker_eval_modular)
elseif(TARGET poker-eval)
    target_link_libraries(validate_v21_native_action_preflight PRIVATE poker-eval)
else()
    target_link_libraries(validate_v21_native_action_preflight PRIVATE poker-eval-static)
endif()
if(NOT APPLE)
    target_link_libraries(validate_v21_native_action_preflight PRIVATE m)
endif()
# The harness compares the exact zero the parser stores in snapshot.to_call. Its
# source is pinned by SHA-256 in the v2.1 parser attestation, so relax the
# warning here instead of editing the file.
if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(validate_v21_native_action_preflight PRIVATE -Wno-float-equal)
endif()


# Five sources of this directory are compiled by another module's
# CMakeLists.txt, because their target needs a library that this directory
# cannot see yet: the root CMakeLists.txt adds tests/ before bindings/.
#
#   test_c_api_best_five.c
#   test_c_api_solver.c
#   test_c_api_cfr_callbacks.c   -> bindings/c/CMakeLists.txt (poker_eval_api)
#   test_cfr_parallel.c
#   test_legacy_vector_adapter.c -> src/engine/CMakeLists.txt (poker_engine)
#
# Each owner declares the target and the ctest entry when BUILD_TESTS is on;
# the three C API tests also need BUILD_BINDINGS and BUILD_C_API. Do not list
# them in TEST_SOURCES: the target names would then exist twice.

# Helper function to add a test
function(add_poker_test name)
    if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/${name}.c")
        # Names that need OpenMP: the multithreaded cases, every range_equity
        # case and the benchmarks. "mt" must match as a word, not anywhere in
        # the name: a plain substring search also caught enumtest1..7, which
        # then got no target at all whenever OpenMP was off.
        set(_needs_omp FALSE)
        if("${name}" MATCHES "(^|_)mt(_|$)" OR
           "${name}" MATCHES "range_equity" OR
           "${name}" MATCHES "benchmark")
            set(_needs_omp TRUE)
        endif()

        # The one deliberate skip: a test that needs OpenMP cannot be built
        # without it. Anything else that stops add_poker_test() from creating a
        # target is a mistake and stops the configure below.
        if(NOT OpenMP_FOUND AND _needs_omp)
            message(WARNING "Skipping ${name}: OpenMP not available on this platform")
            return()
        endif()
        add_executable(${name} ${name}.c)
        # -Wno-stack-usage is GCC-specific, Clang doesn't support it
        if(CMAKE_C_COMPILER_ID STREQUAL "GNU")
            target_compile_options(${name} PRIVATE -Wno-stack-usage)
        endif()
        # Tests are not shipped code; do not hold them to -Werror (consistent with add_unity_test).
        if(CMAKE_C_COMPILER_ID STREQUAL "GNU")
            target_compile_options(${name} PRIVATE -Wno-error)
        elseif(CMAKE_C_COMPILER_ID MATCHES "Clang")
            target_compile_options(${name} PRIVATE -Wno-error)
        endif()
        target_include_directories(${name} PRIVATE
            ${CMAKE_SOURCE_DIR}/include
            ${CMAKE_SOURCE_DIR}/include/inlines
            ${CMAKE_BINARY_DIR}/include
        )
        # Link with appropriate library
        if(TARGET poker_eval_modular)
            target_link_libraries(${name} PRIVATE poker_eval_modular)
        elseif(TARGET poker-eval)
            target_link_libraries(${name} PRIVATE poker-eval)
        else()
            target_link_libraries(${name} PRIVATE poker_equity poker-eval-range poker_core poker_distributions poker_utils poker_games)
            # Some environments might try to link non-existent aliased names if passed indirectly,
            # but here we explicitly list the target names defined in src/*/CMakeLists.txt.
            # The error 'cannot find -lpoker-eval-core' suggests that something is trying to link the *alias* or *output name*
            # but failing to find the file because it expects a library file named libpoker-eval-core.a
            # whereas the target output name might be libpoker_core.a.
            # However, CMake usually handles target names correctly.
            # If the user environment has issues, we might need to check how they are exported.
            # But the error message '/usr/bin/ld: cannot find -lpoker-eval-core' implies a linker flag -lpoker-eval-core was passed.
            # Check if any imported targets or variables are used incorrectly.
            # We are using direct target names: poker_core, poker_distributions.

            # Wait, the error is strange if we use target names.
            # Perhaps `poker-eval-static` logic elsewhere affects this?
            # Let's try to stick to the exact target names found in the src directories.
        endif()

        # Add math library
        if(NOT APPLE)
            target_link_libraries(${name} PRIVATE m)
        endif()

        # Add OpenMP for the cases that use it
        if(OpenMP_FOUND AND _needs_omp)
            target_link_libraries(${name} PRIVATE OpenMP::OpenMP_C)
        endif()

        # Special compiler flags for specific tests
        if("${name}" STREQUAL "test_range_equity_mt")
            if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
                target_compile_options(${name} PRIVATE -Wno-redundant-decls)
            endif()
        elseif("${name}" STREQUAL "test_joker_hands")
            if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
                target_compile_options(${name} PRIVATE -Wno-conversion -Wno-inline)
            endif()
        elseif("${name}" STREQUAL "test_joker_macro")
            # -Wno-maybe-uninitialized is GCC-specific
            if(CMAKE_C_COMPILER_ID STREQUAL "GNU")
                target_compile_options(${name} PRIVATE -Wno-maybe-uninitialized)
            endif()
        elseif("${name}" STREQUAL "joktest1")
            if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
                target_compile_options(${name} PRIVATE -Wno-conversion)
            endif()
        elseif("${name}" STREQUAL "enumtest5")
            if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
                target_compile_options(${name} PRIVATE -Wno-inline)
            endif()
        endif()

        # Set output directory
        set_target_properties(${name} PROPERTIES
            RUNTIME_OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}
        )

        # Add as CTest. The legacy enumeration sweeps print one line per hand
        # (33 MB for enumtest5, 29 MB for enumtest7) so that tests/run.in can
        # checksum the whole sweep; through ctest's output capture that costs
        # far more than the sweep itself and trips the 30 s default timeout.
        # They take --quiet here and keep printing when run without arguments,
        # which is what run.in does.
        set(_test_command ${name} ${ARGN})
        if("${name}" STREQUAL "enumtest5" OR "${name}" STREQUAL "enumtest7")
            list(APPEND _test_command --quiet)
        endif()
        add_test(NAME ${name} COMMAND ${_test_command})

        # Set test properties with appropriate timeout based on test type
        # Slow equity tests need longer timeouts
        set(_timeout 30)
        string(FIND "${name}" "range_equity" _has_range_equity)
        string(FIND "${name}" "modern_api" _has_modern_api)
        string(FIND "${name}" "preflop_equity" _has_preflop)
        if(NOT _has_range_equity EQUAL -1 OR NOT _has_modern_api EQUAL -1 OR NOT _has_preflop EQUAL -1)
            set(_timeout 120)
        endif()

        # The legacy Razz regression is a backend correctness check.
        if("${name}" STREQUAL "razz")
            set(_timeout 120)
        elseif("${name}" STREQUAL "test_montecarlo_convergence_unity" OR
               "${name}" STREQUAL "test_omaha_range_parser")
            set(_timeout 600)
        endif()

        set(_test_environment "MALLOC_CHECK_=3")

        set_tests_properties(${name} PROPERTIES
            TIMEOUT ${_timeout}
            ENVIRONMENT "${_test_environment}"
        )

        # Auto-label tests by name for easier filtering
        string(TOLOWER "${name}" _lname)
        set(_labels "")
        # range/equity detection
        string(FIND "${_lname}" "range_equity" _has_req)
        string(FIND "${_lname}" "equity" _has_eq)
        string(FIND "${_lname}" "enumerate" _has_enum)
        string(FIND "${_lname}" "range_parser" _has_rp)
        string(FIND "${_lname}" "omaha_range_parser" _has_orp)
        string(FIND "${_lname}" "advanced_range_parser" _has_arp)
        if(NOT _has_req EQUAL -1 OR NOT _has_eq EQUAL -1)
            list(APPEND _labels "equity")
        endif()
        if(NOT _has_enum EQUAL -1 OR NOT _has_rp EQUAL -1 OR NOT _has_orp EQUAL -1 OR NOT _has_arp EQUAL -1)
            list(APPEND _labels "range")
        endif()
        # engine detection
        string(FIND "${_lname}" "engine" _has_engine)
        string(FIND "${_lname}" "game_engine" _has_game_engine)
        if(NOT _has_engine EQUAL -1 OR NOT _has_game_engine EQUAL -1)
            list(APPEND _labels "engine")
        endif()
        # betting detection (conservative)
        string(FIND "${_lname}" "betting" _has_betting)
        string(FIND "${_lname}" "side_pot" _has_sidepot)
        if(NOT _has_betting EQUAL -1 OR NOT _has_sidepot EQUAL -1)
            list(APPEND _labels "betting")
        endif()
        # core detection
        string(FIND "${_lname}" "card" _has_card)
        string(FIND "${_lname}" "deck" _has_deck)
        string(FIND "${_lname}" "handval" _has_handval)
        string(FIND "${_lname}" "hand_evaluation" _has_handeval)
        string(FIND "${_lname}" "mask" _has_mask)
        string(FIND "${_lname}" "eval_cache" _has_evalcache)
        string(FIND "${_lname}" "eval_context" _has_evalctx)
        string(FIND "${_lname}" "wrapper" _has_wrapper)
        string(FIND "${_lname}" "rules" _has_rules)
        if(NOT _has_card EQUAL -1 OR NOT _has_deck EQUAL -1 OR NOT _has_handval EQUAL -1 OR
           NOT _has_handeval EQUAL -1 OR NOT _has_mask EQUAL -1 OR NOT _has_evalcache EQUAL -1 OR
           NOT _has_evalctx EQUAL -1 OR NOT _has_wrapper EQUAL -1 OR NOT _has_rules EQUAL -1)
            list(APPEND _labels "core")
        endif()
        if(_labels)
            list(JOIN _labels ";" _labels_joined)
            set_tests_properties(${name} PROPERTIES LABELS "${_labels_joined}")
        endif()
    else()
        # A listed source with no file is a stale entry: no build compiles it and
        # no ctest run reaches it. Say so here, where it is still cheap to fix.
        message(FATAL_ERROR
            "add_poker_test(${name}): no ${CMAKE_CURRENT_SOURCE_DIR}/${name}.c. "
            "Remove the entry from tests/CMakeLists.txt, or restore the file.")
    endif()
endfunction()

# Add all tests
foreach(test_source ${TEST_SOURCES})
    string(REPLACE ".c" "" test_name ${test_source})
    add_poker_test(${test_name})
endforeach()

# PLO5/PLO6 combination counts, written with Unity.
add_unity_test(test_omaha5_6 test_omaha5_6.c)

if(TARGET test_tree_editor_model)
    target_sources(test_tree_editor_model PRIVATE
        ${CMAKE_SOURCE_DIR}/tools/pe_tree_editor_model.c)
endif()

# The Studio's analysis model is GUI-free on purpose so that it can be tested
# here; the panel is a shell over it.
if(TARGET test_pe_analysis_model)
    target_sources(test_pe_analysis_model PRIVATE
        ${CMAKE_SOURCE_DIR}/tools/pe_analysis_model.c)
    target_include_directories(test_pe_analysis_model PRIVATE
        ${CMAKE_SOURCE_DIR}/tools)
endif()

# The Studio's tree outline is GUI-free in the same way: it builds rows and
# text from an editor, so the outline can be checked without a window.
if(TARGET test_pe_tree_outline)
    target_sources(test_pe_tree_outline PRIVATE
        ${CMAKE_SOURCE_DIR}/tools/pe_tree_outline.c
        ${CMAKE_SOURCE_DIR}/tools/pe_tree_editor_model.c)
    target_include_directories(test_pe_tree_outline PRIVATE
        ${CMAKE_SOURCE_DIR}/tools)
endif()

# Quick smoke tests for ctest -L fast
get_property(_all_tests DIRECTORY PROPERTY TESTS)
set(_fast_tests
    test_card_unity
    test_deck_unity
    test_handval_unity
    test_card
    test_cardconverter
    test_deck_operations
    test_hand_evaluation_high
)
foreach(_fast_test IN LISTS _fast_tests)
    list(FIND _all_tests "${_fast_test}" _fast_index)
    if(NOT _fast_index EQUAL -1)
        set_property(TEST ${_fast_test} APPEND PROPERTY LABELS "fast")
    endif()
endforeach()
unset(_all_tests)
unset(_fast_tests)
unset(_fast_index)

# Section 7.1: PLO5/PLO6 tests
add_poker_test(test_plo5_basic)
add_poker_test(test_plo6_basic)
set_tests_properties(test_plo5_basic PROPERTIES LABELS "games;plo;section7")
set_tests_properties(test_plo6_basic PROPERTIES LABELS "games;plo;section7")

if(OpenMP_FOUND)
    set_tests_properties(test_range_equity_mt PROPERTIES TIMEOUT 180)
    set_property(TEST test_range_equity_mt APPEND PROPERTY LABELS "slow")
    set_tests_properties(test_range_equity_seed_determinism PROPERTIES TIMEOUT 180)
    set_property(TEST test_range_equity_seed_determinism APPEND PROPERTY LABELS "slow")
endif()

# Section 5.5: Economics tests
set_tests_properties(test_rake PROPERTIES LABELS "economics")
set_tests_properties(test_icm PROPERTIES LABELS "economics")
set_tests_properties(test_icm_asymmetric PROPERTIES LABELS "economics;tournament")
set_tests_properties(test_pko PROPERTIES LABELS "economics;tournament;pko")
set_tests_properties(test_pko_ranges PROPERTIES LABELS "economics;tournament;pko;range")
set_tests_properties(test_pko_showdown PROPERTIES LABELS "economics;tournament;pko;range")
set_tests_properties(test_hrc_import PROPERTIES LABELS "economics;tournament;hrc;pko;range;betting")
set_tests_properties(test_hrc PROPERTIES LABELS "economics;tournament;hrc;range")
set_tests_properties(test_fgs_tree PROPERTIES LABELS "economics;tournament;fgs")
set_tests_properties(test_bounty_transition PROPERTIES LABELS "economics;tournament;bounty;issue533")
set_tests_properties(test_fgs_future PROPERTIES LABELS "economics;tournament;fgs;issue533")
if(TARGET pe-fgs-future)
    find_package(Python3 COMPONENTS Interpreter QUIET)
    if(Python3_Interpreter_FOUND)
        add_test(NAME future_game_oracle
            COMMAND Python3::Interpreter ${CMAKE_CURRENT_SOURCE_DIR}/test_future_game_oracle.py
                $<TARGET_FILE:pe-fgs-future>)
        set_tests_properties(future_game_oracle PROPERTIES
            LABELS "economics;tournament;fgs;issue533" TIMEOUT 120)
        if(BUILD_SHARED_LIBS)
            add_test(NAME future_pool_oracle
                COMMAND ${CMAKE_COMMAND} -E env
                    "PE_FUTURE_SOLVER_LIB=$<TARGET_FILE:poker_economics>"
                    "POKER_EVAL_DLL_ROOT=${PROJECT_BINARY_DIR}"
            "POKER_EVAL_COMPILER_BIN=${_native_test_compiler_bin}"
                    "${Python3_EXECUTABLE}" -m unittest tests.test_future_pool_oracle)
            set_tests_properties(future_pool_oracle PROPERTIES
                WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}"
                LABELS "economics;tournament;fgs;issue533" TIMEOUT 120)
        endif()
    endif()
endif()
set_tests_properties(test_fgs_generate PROPERTIES LABELS "economics;tournament;fgs")
set_tests_properties(test_nn_depth_value PROPERTIES LABELS "engine;cfr;neural")
set_tests_properties(test_push_fold PROPERTIES LABELS "economics;tournament")
set_tests_properties(test_push_fold_multiway PROPERTIES LABELS "economics;tournament;multiway")
set_tests_properties(test_draw_chance PROPERTIES LABELS "games;draw;engine")
set_tests_properties(test_draw_multiplayer_chance PROPERTIES
    LABELS "games;draw;chance;validation;issue534")
set_tests_properties(test_draw_game_adapter PROPERTIES LABELS "games;draw;engine;cfr")
set_tests_properties(test_paytable_ev PROPERTIES LABELS "economics;paytable")
set_tests_properties(test_draw_optimizer_fn PROPERTIES LABELS "economics;paytable")
set_tests_properties(test_video_poker_strategy PROPERTIES LABELS "economics;paytable;fast")

# ISSUE-07 step 3 (#214): the full optimal-strategy derivation takes minutes
# with OpenMP and hours without it, so it is only registered when OpenMP is
# available and carries the "slow" label.
if(OpenMP_FOUND)
    add_poker_test(test_video_poker_derivation)
    set_tests_properties(test_video_poker_derivation PROPERTIES TIMEOUT 3600)
    set_tests_properties(test_video_poker_derivation PROPERTIES
        LABELS "economics;paytable;slow")
else()
    message(WARNING "Skipping test_video_poker_derivation: OpenMP not enabled")
endif()

set_tests_properties(test_a5_triple_draw PROPERTIES LABELS "games;draw")

# Keeps the OpenCL low evaluator in step with the CPU one. The kernel is
# compiled for the host, so this needs neither a GPU nor an OpenCL runtime and
# runs everywhere.
add_poker_test(test_opencl_low_parity)
if(TARGET test_opencl_low_parity)
    target_sources(test_opencl_low_parity PRIVATE opencl_low_kernel_host.c)
    set_tests_properties(test_opencl_low_parity PROPERTIES LABELS "core;gpu")
endif()

# The kernel files duplicate their shared macro blocks behind one #ifndef each,
# so a macro added to a single copy disappears from the combined program. This
# reads the sources, no GPU or OpenCL compiler involved.
add_poker_test(test_opencl_kernel_guards)
if(TARGET test_opencl_kernel_guards)
    target_compile_definitions(test_opencl_kernel_guards PRIVATE
        OPENCL_KERNEL_DIR="${CMAKE_SOURCE_DIR}/src/gpu/opencl")
    set_tests_properties(test_opencl_kernel_guards PROPERTIES LABELS "core;gpu")
endif()

# Additional modern tests (non-Unity)
add_poker_test(test_canonical_regression)
add_poker_test(test_canonical_invariants)
add_poker_test(test_omaha_invariants)
add_poker_test(test_stud_exhaustive_multi)
add_poker_test(test_doubleflop_mc_small)
add_poker_test(test_27_triple_draw)
add_poker_test(test_stud_draw_street_gates)
# The test reads the generated fixture from tests/fixtures/ (issue #534).
target_include_directories(test_stud_draw_street_gates PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
set_tests_properties(test_stud_draw_street_gates PROPERTIES LABELS "games;stud;draw;validation")

# Issue #534: the fixture header is generated from the JSON. A change to one
# side without the other must fail the suite instead of passing silently.
find_package(Python3 COMPONENTS Interpreter QUIET)
if(Python3_Interpreter_FOUND)
    add_test(NAME mr_mccfr_frozen
        COMMAND Python3::Interpreter -m unittest research.mr_mccfr.test_estimator)
    set_tests_properties(mr_mccfr_frozen PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}")
    add_test(NAME studio_plo4_locks
        COMMAND Python3::Interpreter -m unittest tests.test_studio_plo4_locks)
    set_tests_properties(studio_plo4_locks PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}"
        LABELS "studio;plo4;node-lock" TIMEOUT 120)
    # Issue #796: the installed candidate evidence must name every required module.
    add_test(NAME candidate_evidence_collector
        COMMAND Python3::Interpreter -m unittest tests.test_collect_installed_candidate_evidence)
    set_tests_properties(candidate_evidence_collector PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}"
        LABELS "release;candidate;issue796" TIMEOUT 60)
    if(TARGET pe-plo4-lock-solve)
        add_test(NAME studio_plo4_native
            COMMAND ${CMAKE_COMMAND} -E env
                "PE_PLO4_LOCK_SOLVE=$<TARGET_FILE:pe-plo4-lock-solve>"
                ${Python3_EXECUTABLE} -m unittest tests.test_studio_plo4_native)
        set_tests_properties(studio_plo4_native PROPERTIES
            WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}"
            LABELS "studio;plo4;node-lock" TIMEOUT 120)
    endif()
    if(TARGET pe-studio-lock-demo)
        add_test(NAME studio_strategy_locks
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/test_studio_strategy_locks.py
                $<TARGET_FILE:pe-studio-lock-demo>)
    endif()
    add_test(NAME dsas_disjoint_mass
        COMMAND Python3::Interpreter -m unittest research.dsas.test_operator)
    set_tests_properties(dsas_disjoint_mass PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}")
    add_test(NAME portfolio_cfr_kuhn
        COMMAND Python3::Interpreter -m unittest research.portfolio_cfr.test_kuhn)
    set_tests_properties(portfolio_cfr_kuhn PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}")
    add_test(NAME pe_runout_joint_chance
        COMMAND Python3::Interpreter -m unittest tests.test_runout_joint_chance)
    set_tests_properties(pe_runout_joint_chance PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}" LABELS "solver;research;issue786" TIMEOUT 60)
    add_test(NAME pe_runout_path_reach
        COMMAND Python3::Interpreter -m unittest tests.test_runout_path_reach)
    set_tests_properties(pe_runout_path_reach PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}" LABELS "solver;research;issue786" TIMEOUT 60)
    add_test(NAME test_runout_native_projection
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/test_runout_native_projection.py"
                "$<TARGET_FILE:test_plo4_river_tree>")
    set_tests_properties(test_runout_native_projection PROPERTIES
        LABELS "solver;plo4;node-lock;iss790" TIMEOUT 120)
    add_test(NAME pe_pac_cfr_local_regret_bound
        COMMAND Python3::Interpreter ${PROJECT_SOURCE_DIR}/research/pac_cfr/test_local_regret_bound.py)
    add_test(NAME pe_pac_cfr_numerical_budget
        COMMAND Python3::Interpreter -m unittest research.pac_cfr.test_numerical_budget)
    set_tests_properties(pe_pac_cfr_numerical_budget PROPERTIES
        WORKING_DIRECTORY ${PROJECT_SOURCE_DIR} LABELS "solver;research;iss355")
    set_tests_properties(pe_pac_cfr_local_regret_bound PROPERTIES
        LABELS "solver;precision;issue355" TIMEOUT 30)

    add_test(NAME pe_plo_original_local_gaps
        COMMAND Python3::Interpreter -m unittest research.abstraction_eval.test_plo_local_gaps)
    set_tests_properties(pe_plo_original_local_gaps PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}" LABELS "solver;research;issue346" TIMEOUT 60)
    add_test(NAME pe_frozen_turn_policy_audit
        COMMAND Python3::Interpreter -m unittest research.abstraction_eval.test_frozen_turn_audit)
    set_tests_properties(pe_frozen_turn_policy_audit PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}" LABELS "solver;research;issue346" TIMEOUT 120)

    add_test(NAME pe_selective_plo_replay
        COMMAND Python3::Interpreter -m unittest research.cd_cfr.test_replay_selective_plo)
    set_tests_properties(pe_selective_plo_replay PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}" LABELS "solver;research;issue356" TIMEOUT 60)
    add_test(NAME pe_uncertainty_plo_replay
        COMMAND Python3::Interpreter -m unittest research.cd_cfr.test_replay_uncertainty_plo)
    set_tests_properties(pe_uncertainty_plo_replay PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}" LABELS "solver;research;issue356" TIMEOUT 180)
    add_test(NAME pe_neural_cfr_paired_quality
        COMMAND Python3::Interpreter -m unittest research.discounted_deep_cfr.test_paired_quality)
    set_tests_properties(pe_neural_cfr_paired_quality PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}" LABELS "solver;research;issue343" TIMEOUT 60)

    add_test(NAME pe_compare_uncertainty_plo
        COMMAND Python3::Interpreter -m unittest research.cd_cfr.test_compare_uncertainty_plo)
    set_tests_properties(pe_compare_uncertainty_plo PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}" LABELS "solver;research;issue356" TIMEOUT 180)
    if(TARGET poker_solver)
        get_target_property(_solver_type poker_solver TYPE)
        if(_solver_type STREQUAL "SHARED_LIBRARY")
            get_filename_component(_uncertainty_compiler_bin "${CMAKE_CXX_COMPILER}" DIRECTORY)
            set_tests_properties(pe_compare_uncertainty_plo PROPERTIES
                ENVIRONMENT "PE_CD_CFR_LIBRARY=$<TARGET_FILE:poker_solver>;POKER_EVAL_DLL_ROOT=${PROJECT_BINARY_DIR}/src;POKER_EVAL_COMPILER_BIN=${_uncertainty_compiler_bin}")
        endif()
    endif()

    add_test(NAME pe_multiboard_reference
        COMMAND Python3::Interpreter ${PROJECT_SOURCE_DIR}/research/multiboard/test_settlement.py)
    set_tests_properties(pe_multiboard_reference PROPERTIES
        LABELS "solver;multiboard;issue532" TIMEOUT 30)
    add_test(NAME pe_multiboard_showdown
        COMMAND Python3::Interpreter -m unittest discover
            -s ${PROJECT_SOURCE_DIR}/research/multiboard -p test_*.py)
    set_tests_properties(pe_multiboard_showdown PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}"
        LABELS "solver;multiboard;issue532" TIMEOUT 30)
    add_test(NAME pe_cuda_frozen_targets_report
        COMMAND Python3::Interpreter -m unittest discover
            -s ${PROJECT_SOURCE_DIR}/tests -p test_cuda_frozen_targets.py)
    set_tests_properties(pe_cuda_frozen_targets_report PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}"
        LABELS "solver;cuda;issue239" TIMEOUT 60)
    add_test(NAME pe_hybrid_attribution_certificate
        COMMAND Python3::Interpreter -m unittest discover
            -s ${PROJECT_SOURCE_DIR}/tests/game_theory -p test_hybrid_attribution_certificate.py)
    set_tests_properties(pe_hybrid_attribution_certificate PROPERTIES
        LABELS "solver;hybrid;issue724" TIMEOUT 60)
    add_test(NAME pe_safety_frontier_certificate
        COMMAND Python3::Interpreter -m unittest discover
            -s ${PROJECT_SOURCE_DIR}/tests/game_theory -p test_safety_frontier_certificate.py)
    set_tests_properties(pe_safety_frontier_certificate PROPERTIES
        LABELS "solver;safety;issue721" TIMEOUT 60)
    add_test(NAME pe_stud_draw_street_gates_fixture
        COMMAND Python3::Interpreter
            ${CMAKE_SOURCE_DIR}/scripts/research/generate_stud_draw_street_gates.py
            --check)
    set_tests_properties(pe_stud_draw_street_gates_fixture PROPERTIES
        LABELS "games;stud;draw;validation;issue534"
        TIMEOUT 60)
    # Issue #534: the variant and lane capability matrix is generated from its
    # metadata, the gate JSON and the game parameter table. A drift, missing
    # evidence file or unregistered test fails the suite.
    add_test(NAME pe_stud_draw_capability_matrix
        COMMAND Python3::Interpreter
            ${CMAKE_SOURCE_DIR}/scripts/research/generate_stud_draw_capability_matrix.py
            --check)
    set_tests_properties(pe_stud_draw_capability_matrix PROPERTIES
        LABELS "games;stud;draw;validation;issue534"
        TIMEOUT 60)
else()
    # Do not drop this check without a trace: the CI jobs install Python 3 on
    # purpose, so a configure log without the test is a bug, not a hosts quirk.
    message(WARNING "Python 3 not found: the street gate fixture check "
                    "(issue #534) is not registered")
endif()

# Issue #534: exact HU oracles for the Stud river adapters (7-card Stud high,
# Stud Hi/Lo 8-or-better and Razz) and the one-draw adapter. Each test carries
# an independent reference built from the rules.
add_poker_test(test_stud_exact_hu_oracle)
set_tests_properties(test_stud_exact_hu_oracle PROPERTIES
    LABELS "games;stud;razz;oracle;validation;issue534"
    TIMEOUT 180)
add_poker_test(test_draw_exact_hu_oracle)
if(TARGET test_draw_exact_hu_oracle)
    target_sources(test_draw_exact_hu_oracle PRIVATE
        game_theory/analytical_oracles.c)
endif()
set_tests_properties(test_draw_exact_hu_oracle PROPERTIES
    LABELS "games;draw;oracle;validation;issue534"
    TIMEOUT 240)

# Issue #534: the Stud street state machine, the bring-in and the action order.
# The test reads the same generated fixture as the gate test above.
add_poker_test(test_stud_street_state_machine)
target_include_directories(test_stud_street_state_machine PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
set_tests_properties(test_stud_street_state_machine PROPERTIES
    LABELS "games;stud;validation;issue534")

# Issue #534: fixed-limit Stud betting, the open-pair big bet and the raise cap.
add_poker_test(test_stud_betting)
set_tests_properties(test_stud_betting PROPERTIES
    LABELS "games;stud;validation;issue534")

# Issue #534: the betting round driver that closes a round once every live
# seat with chips has acted and matched. Covers stacks and all-ins.
add_poker_test(test_stud_bet_driver)
set_tests_properties(test_stud_bet_driver PROPERTIES
    LABELS "games;stud;validation;issue534")

# Issue #534: the whole-hand Stud driver. It walks every street on the same
# stacks, gets every live seat its cards, and pays side pots at the showdown.
add_poker_test(test_stud_hand)
target_include_directories(test_stud_hand PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
set_tests_properties(test_stud_hand PROPERTIES
    LABELS "games;stud;validation;issue534")

# Issue #534: the draw street machine. It walks the three draw rounds of
# Badugi and 2-7 triple draw and the four betting rounds between them. The
# test reads the shared fixture, so the document and the machine must agree.
add_poker_test(test_draw_street_state_machine)
target_include_directories(test_draw_street_state_machine PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR})
set_tests_properties(test_draw_street_state_machine PROPERTIES
    LABELS "games;draw;validation;issue534")
add_poker_test(test_triple_draw_exhaustive_multi)
add_poker_test(test_5draw_exhaustive_multi)
set_tests_properties(test_5draw_exhaustive_multi PROPERTIES TIMEOUT 300)
add_poker_test(test_5draw_mc_small)
add_poker_test(test_lowball_mc_small)
add_poker_test(test_5draw8_exhaustive_multi)
set_tests_properties(test_5draw8_exhaustive_multi PROPERTIES TIMEOUT 300)
add_poker_test(test_5drawnsq_exhaustive_multi)
set_tests_properties(test_5drawnsq_exhaustive_multi PROPERTIES TIMEOUT 300)
add_poker_test(test_5draw8_mc_small)
add_poker_test(test_5drawnsq_mc_small)

# Phase 4.1 advanced engine tests (Unity-based)
add_unity_test(test_game_engine_advanced test_game_engine_advanced.c)
# Link engine and betting libraries for test_game_engine_advanced
if(TARGET poker_engine)
    target_link_libraries(test_game_engine_advanced PRIVATE poker_engine)
endif()
if(TARGET poker_betting)
    target_link_libraries(test_game_engine_advanced PRIVATE poker_betting)
endif()
set_tests_properties(test_game_engine_advanced PROPERTIES LABELS "engine;phase4")

# Engine Hi/Lo side pots test (non-Unity)
add_poker_test(test_engine_sidepots_hilo)
set_tests_properties(test_engine_sidepots_hilo PROPERTIES LABELS "engine;betting")

# Omaha8 Hi/Lo side pots (non-Unity)
add_poker_test(test_engine_omaha8_hilo)
set_tests_properties(test_engine_omaha8_hilo PROPERTIES LABELS "engine;betting;equity")

add_poker_test(test_cfr_hilo_adapters)
set_tests_properties(test_cfr_hilo_adapters PROPERTIES LABELS "engine;cfr;hilo")
add_poker_test(test_cfr_checkpoint)
set_tests_properties(test_cfr_checkpoint PROPERTIES LABELS "engine;cfr;checkpoint")
add_poker_test(test_cfr_storage_grow)
set_tests_properties(test_cfr_storage_grow PROPERTIES LABELS "engine;cfr;storage")
add_poker_test(test_cfr_storage_entry_grow)
set_tests_properties(test_cfr_storage_entry_grow PROPERTIES LABELS "engine;cfr;storage")
add_poker_test(test_cfr_selective_memory)
set_tests_properties(test_cfr_selective_memory PROPERTIES LABELS "engine;cfr;storage")
add_poker_test(test_cfr_state_release)
set_tests_properties(test_cfr_state_release PROPERTIES LABELS "engine;cfr;leak")
add_poker_test(test_cfr_checkpoint_cap)
set_tests_properties(test_cfr_checkpoint_cap PROPERTIES LABELS "engine;cfr;checkpoint;bug04")
add_poker_test(test_cfr_checkpoint_header)
set_tests_properties(test_cfr_checkpoint_header PROPERTIES LABELS "engine;cfr;checkpoint;bug05")
add_poker_test(test_cfr_depth_guard)
set_tests_properties(test_cfr_depth_guard PROPERTIES LABELS "engine;cfr;bug08")
add_poker_test(test_cfr_multiway)
add_poker_test(test_cfr_icm_utility)
add_poker_test(test_cfr_tournament_utility)
set_tests_properties(test_cfr_tournament_utility PROPERTIES LABELS "engine;cfr;economics;issue533")
add_poker_test(test_cfr_future_utility)
set_tests_properties(test_cfr_future_utility PROPERTIES LABELS "engine;cfr;economics;issue533")
add_poker_test(test_multiboard_hu_port)
set_tests_properties(test_multiboard_hu_port PROPERTIES LABELS "solver;multiboard;issue532")
add_poker_test(test_multiboard_joint)
set_tests_properties(test_multiboard_joint PROPERTIES LABELS "solver;multiboard;issue532")
add_poker_test(test_multiboard_cards)
set_tests_properties(test_multiboard_cards PROPERTIES LABELS "solver;multiboard;issue532")
add_poker_test(test_multiboard_settlement)
set_tests_properties(test_multiboard_settlement PROPERTIES LABELS "solver;multiboard;issue532")
if(BUILD_SHARED_LIBS AND Python3_Interpreter_FOUND)
    add_test(NAME test_multiboard_native_betting_parity
        COMMAND ${CMAKE_COMMAND} -E env
            "PE_MULTIBOARD_SOLVER_LIB=$<TARGET_FILE:poker_solver>"
            "POKER_EVAL_DLL_ROOT=${PROJECT_BINARY_DIR}"
            "POKER_EVAL_COMPILER_BIN=${_native_test_compiler_bin}"
            "PYTHONPATH=${PROJECT_SOURCE_DIR}"
            "${Python3_EXECUTABLE}" ${PROJECT_SOURCE_DIR}/research/multiboard/test_native_betting_parity.py)
    set_tests_properties(test_multiboard_native_betting_parity PROPERTIES
        LABELS "solver;multiboard;issue532" TIMEOUT 60)
    add_test(NAME test_multiboard_weighted_python_oracle
        COMMAND ${CMAKE_COMMAND} -E env
            "PE_MULTIBOARD_SOLVER_LIB=$<TARGET_FILE:poker_solver>"
            "POKER_EVAL_DLL_ROOT=${PROJECT_BINARY_DIR}"
            "POKER_EVAL_COMPILER_BIN=${_native_test_compiler_bin}"
            "PYTHONPATH=${PROJECT_SOURCE_DIR}"
            "${Python3_EXECUTABLE}" -m unittest research.multiboard.test_native_weighted_settlement)
    set_tests_properties(test_multiboard_weighted_python_oracle PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}"
        LABELS "solver;multiboard;issue532" TIMEOUT 60)
endif()
add_poker_test(test_multiboard_multiway_port)
set_tests_properties(test_multiboard_multiway_port PROPERTIES LABELS "solver;multiboard;issue532")
add_poker_test(test_multiboard_streets)
set_tests_properties(test_multiboard_streets PROPERTIES LABELS "solver;multiboard;issue532" TIMEOUT 60)
set_tests_properties(test_cfr_icm_utility PROPERTIES LABELS "engine;cfr;icm;feat17")
add_poker_test(test_board_canonical)
set_tests_properties(test_board_canonical PROPERTIES LABELS "engine;cfr;canonicalize")
add_poker_test(test_pe_isomorphism)
set_tests_properties(test_pe_isomorphism PROPERTIES LABELS "engine;cfr;canonicalize;iso01")
add_poker_test(test_hand_clustering)
set_tests_properties(test_hand_clustering PROPERTIES LABELS "engine;cfr;cluster" TIMEOUT 180)
add_poker_test(test_board_texture)
set_tests_properties(test_board_texture PROPERTIES LABELS "engine;cfr;texture;feat13" TIMEOUT 120)
add_poker_test(test_strength_bucketing)
set_tests_properties(test_strength_bucketing PROPERTIES LABELS "engine;cfr;bucketing;feat13" TIMEOUT 180)
add_poker_test(test_draw_abstraction)
set_tests_properties(test_draw_abstraction PROPERTIES LABELS "engine;cfr;draw;abstraction;feat15")
add_poker_test(test_cfr_chance_nodes)
set_tests_properties(test_cfr_chance_nodes PROPERTIES LABELS "engine;cfr;chance;slow" TIMEOUT 180)
add_poker_test(test_cfr_bunching)
set_tests_properties(test_cfr_bunching PROPERTIES LABELS "engine;cfr;bunching;feat14" TIMEOUT 180)
add_poker_test(test_cfr_compact_storage)
set_tests_properties(test_cfr_compact_storage PROPERTIES LABELS "engine;cfr;compact")
set_tests_properties(test_cfr_multiway PROPERTIES LABELS "engine;cfr;multiway")
add_poker_test(test_cfr_strategy_mode)
add_poker_test(test_cfr_telemetry)
add_poker_test(test_cfr_dcfr_discount)
add_poker_test(test_cfr_dcfr_schedule)
set_tests_properties(test_cfr_dcfr_schedule PROPERTIES
    LABELS "solver;solver-v3;dcfr;schedule;iss284")
add_poker_test(test_pe_dcfr_schedule)
set_tests_properties(test_pe_dcfr_schedule PROPERTIES
    LABELS "solver;solver-v3;dcfr;schedule;iss284;integration")
add_poker_test(test_cfr_legacy_plan)
set_tests_properties(test_cfr_legacy_plan PROPERTIES LABELS "engine;cfr;api02")
set_tests_properties(test_cfr_dcfr_discount PROPERTIES LABELS "engine;cfr;dcfr;ext07")
set_tests_properties(test_cfr_telemetry PROPERTIES LABELS "engine;cfr;telemetry;ext03")
set_tests_properties(test_cfr_strategy_mode PROPERTIES LABELS "engine;cfr;strategy-mode;ext01")
add_poker_test(test_cfr_get_actions_clamp)
set_tests_properties(test_cfr_get_actions_clamp PROPERTIES LABELS "engine;cfr;bug07")
add_poker_test(test_cfr_node_lock)
set_tests_properties(test_cfr_node_lock PROPERTIES LABELS "engine;cfr;lock")
add_poker_test(test_cfr_opponent_model)
set_tests_properties(test_cfr_opponent_model PROPERTIES LABELS "engine;cfr;lock;feat12")
add_poker_test(test_cfr_periodic_relock)
set_tests_properties(test_cfr_periodic_relock PROPERTIES LABELS "engine;cfr;lock;feat11")
add_poker_test(test_cfr_periodic_relock_multiway)
add_poker_test(test_cfr_relock_ev_loss)
set_tests_properties(test_cfr_relock_ev_loss PROPERTIES LABELS "engine;cfr;lock;feat11;ext08")
set_tests_properties(test_cfr_periodic_relock_multiway PROPERTIES LABELS "engine;cfr;lock;feat11;multiway")
add_poker_test(test_cfr_subgame_resolve)
set_tests_properties(test_cfr_subgame_resolve PROPERTIES LABELS "engine;cfr;resolve;feat05" TIMEOUT 180)
add_poker_test(test_cfr_resolve_weighted_boundary)
set_tests_properties(test_cfr_resolve_weighted_boundary PROPERTIES LABELS "engine;cfr;resolve;feat05" TIMEOUT 60)
add_poker_test(test_cfr_weighted_shared_infoset)
set_tests_properties(test_cfr_weighted_shared_infoset PROPERTIES LABELS "engine;cfr;chance" TIMEOUT 60)
add_poker_test(test_cfr_nested_resolve_oracle)
set_tests_properties(test_cfr_nested_resolve_oracle PROPERTIES LABELS "engine;cfr;resolve;feat05" TIMEOUT 60)

# ISSUE-14 (#170): generic multi-utility guardrail of terminal payoffs through
# pe_utility_fn / pe_cfr_set_utility_function (non-linear, non-zero-sum).
add_poker_test(test_cfr_issue170_utility)
set_tests_properties(test_cfr_issue170_utility PROPERTIES LABELS "engine;cfr;utility;issue170" TIMEOUT 120)
add_poker_test(test_mpf_sidepots)
set_tests_properties(test_mpf_sidepots PROPERTIES LABELS "engine;cfr;multiway;sidepot")
add_poker_test(test_mpf_rake)
set_tests_properties(test_mpf_rake PROPERTIES LABELS "engine;cfr;rake")
# Omaha Hi/Lo 8-or-better showdowns for PLO4/5/6 (issue #237): hand-worked
# splits, random deals against an independent oracle, and a river solve.
add_poker_test(test_mpf_hilo8)
# Six river solves plus random-deal checks: 10.91 s on ubuntu-24.04-arm,
# 2-4 s on Linux/Windows, but the 30 s default timed out on the slow
# macos-15-intel runner (run 50022697945). Same budget as the other CFR tests.
set_tests_properties(test_mpf_hilo8 PROPERTIES LABELS "engine;cfr;multiway;hilo" TIMEOUT 180)
# PLO4/5/6 hand features and strategy buckets (issue #238): fixtures, random
# deals against brute force, bucket keys and strategy aggregation.
# Issue #256: running statistics and the adaptive-variance sampling policy.
add_poker_test(test_pe_online_stats)
set_tests_properties(test_pe_online_stats PROPERTIES LABELS "solver;sampling")
# Issue #257: confidence-guided best-response decisions.
add_poker_test(test_br_sampling)
set_tests_properties(test_br_sampling PROPERTIES LABELS "solver;sampling;best-response")
# Issue #274: the default sampled BR must not overstate the exploitability.
# On Kuhn poker, whose exact gap is 3/8, the historical one-rollout estimator
# stays far above it however many trajectories it is given, while the default
# confidence-guided configuration tracks it.
add_poker_test(test_lcfr_kuhn_reference)
set_tests_properties(test_lcfr_kuhn_reference PROPERTIES LABELS "solver;research;issue350" TIMEOUT 60)
add_poker_test(test_br_default_bias)
set_tests_properties(test_br_default_bias PROPERTIES LABELS "solver;sampling;best-response;iss274" TIMEOUT 60)
# Issue #271: the priority layer driving the sampled BR's per-decision cap.
# It asserts the invariant the design rests on (the cap never rises above the
# configured maximum), the case where it is deliberately inert, and the case
# where it bites, against the exact value of a one-decision toy game.
add_poker_test(test_br_priority)
set_tests_properties(test_br_priority PROPERTIES LABELS "solver;sampling;best-response;priority" TIMEOUT 60)
add_poker_test(test_adaptive_variance_sampling)
set_tests_properties(test_adaptive_variance_sampling PROPERTIES LABELS "solver;sampling;lane-b")
add_poker_test(test_pe_hand_features)
set_tests_properties(test_pe_hand_features PROPERTIES LABELS "solver;analysis;omaha")

add_poker_test(test_pe_strategy_analysis)
set_tests_properties(test_pe_strategy_analysis PROPERTIES LABELS "solver;analysis;strategy;issue455;issue456")
add_poker_test(test_pe_strategy_conditional_mass)
set_tests_properties(test_pe_strategy_conditional_mass PROPERTIES LABELS "solver;analysis;strategy;issue455")

add_poker_test(test_pe_strategy_transferability)
set_tests_properties(test_pe_strategy_transferability PROPERTIES LABELS "solver;analysis;preflop;issue459")
add_test(
    NAME pe_preflop_transfer_report_contract
    COMMAND ${CMAKE_COMMAND}
        -DPE_TRANSFER_REPORT=$<TARGET_FILE:pe-strategy-transfer-report>
        -DWORK_DIR=${CMAKE_CURRENT_BINARY_DIR}/issue459-transfer-report
        -P ${CMAKE_CURRENT_SOURCE_DIR}/check_pe_strategy_transfer_report.cmake)
set_tests_properties(pe_preflop_transfer_report_contract PROPERTIES
    LABELS "solver;analysis;preflop;issue459")

add_poker_test(test_pe_population_predictive_score)
set_tests_properties(test_pe_population_predictive_score PROPERTIES LABELS "solver;population;issue460")

add_poker_test(test_pe_strategy_rules)
set_tests_properties(test_pe_strategy_rules PROPERTIES LABELS "solver;analysis;strategy;issue457;issue458")

add_poker_test(test_pe_strategy_scorecard)
set_tests_properties(test_pe_strategy_scorecard PROPERTIES LABELS "solver;analysis;strategy;issue554")

add_poker_test(test_pe_strategy_rule_comparison)
set_tests_properties(test_pe_strategy_rule_comparison PROPERTIES LABELS "solver;analysis;strategy;issue458")

add_poker_test(test_pe_strategy_practice)
set_tests_properties(test_pe_strategy_practice PROPERTIES LABELS "solver;analysis;strategy;issue456")

find_package(Python3 COMPONENTS Interpreter QUIET)
if(Python3_Interpreter_FOUND)
    add_test(NAME pe_preflop_transfer_continuation_oracle
        COMMAND Python3::Interpreter
            ${PROJECT_SOURCE_DIR}/benchmarks/solver/test_preflop_transfer_continuation.py)
    set_tests_properties(pe_preflop_transfer_continuation_oracle PROPERTIES
        LABELS "solver;analysis;preflop;issue459" TIMEOUT 30)
    add_test(NAME pe_solver_batch_orchestrator
        COMMAND Python3::Interpreter
            ${PROJECT_SOURCE_DIR}/benchmarks/solver/test_batch_orchestrator.py)
    set_tests_properties(pe_solver_batch_orchestrator PROPERTIES
        LABELS "benchmark;orchestrator;issue536" TIMEOUT 120)
    if(TARGET pe-plo4-lane-a)
        set_tests_properties(pe_solver_batch_orchestrator PROPERTIES
            ENVIRONMENT "PE_PLO4_LANE_A=$<TARGET_FILE:pe-plo4-lane-a>")
    endif()
    add_test(NAME pe_population_calibration_heldout_splits
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_population_calibration_splits.py)
    set_tests_properties(pe_population_calibration_heldout_splits PROPERTIES
        LABELS "research;population;issue460"
        RUN_SERIAL TRUE
        TIMEOUT 180)
    add_test(NAME pe_population_calibration_evaluation
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_population_calibration_evaluation.py
            $<TARGET_FILE:pe-population-calibrate>)
    set_tests_properties(pe_population_calibration_evaluation PROPERTIES
        LABELS "research;population;issue460"
        RUN_SERIAL TRUE
        TIMEOUT 180)
    add_test(NAME pe_population_robust_campaign
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_population_robust_campaign.py
            $<TARGET_FILE:pe-population-robust>)
    set_tests_properties(pe_population_robust_campaign PROPERTIES
        LABELS "research;population;issue460" TIMEOUT 60)
    add_test(NAME pe_population_root_impact_campaign
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_population_root_impact_campaign.py
            $<TARGET_FILE:pe-population-robust>)
    set_tests_properties(pe_population_root_impact_campaign PROPERTIES
        LABELS "research;population;issue558" TIMEOUT 60)
    add_test(NAME pe_population_root_policy_rows
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_population_root_policy_rows.py
            $<TARGET_FILE:pe-population-root-rows>)
    set_tests_properties(pe_population_root_policy_rows PROPERTIES
        LABELS "research;population;issue558" TIMEOUT 60)
    add_test(NAME pe_population_observed_policy_rows
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_population_observed_policy_rows.py
            $<TARGET_FILE:pe-population-observed-rows>)
    set_tests_properties(pe_population_observed_policy_rows PROPERTIES
        LABELS "research;population;issue558" TIMEOUT 60)
    add_test(NAME pe_population_robust_exploitation
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_population_robust_exploitation.py)
    set_tests_properties(pe_population_robust_exploitation PROPERTIES
        LABELS "research;population;issue558" TIMEOUT 60)
    add_test(NAME pe_population_prestack_fold_reconstruction
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_population_prestack_fold_reconstruction.py
            $<TARGET_FILE:pe-population-root-rows>)
    set_tests_properties(pe_population_prestack_fold_reconstruction PROPERTIES
        LABELS "research;population;issue558" TIMEOUT 60)
    add_test(NAME pe_population_plo4_blocker_sensitivity
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_population_plo4_blocker_sensitivity.py)
    set_tests_properties(pe_population_plo4_blocker_sensitivity PROPERTIES
        LABELS "research;population;issue558" TIMEOUT 60)
    add_test(NAME pe_ordered_river_manifest
        COMMAND Python3::Interpreter ${CMAKE_CURRENT_SOURCE_DIR}/test_wave2_runout_manifest.py)
    set_tests_properties(pe_ordered_river_manifest PROPERTIES
        LABELS "research;solver;ordered-river;issue790" TIMEOUT 60
        ENVIRONMENT "PYTHONPATH=${PROJECT_SOURCE_DIR}"
        WORKING_DIRECTORY ${PROJECT_SOURCE_DIR})
    if(TARGET poker_solver)
        get_target_property(wave2_solver_type poker_solver TYPE)
        if(wave2_solver_type STREQUAL "SHARED_LIBRARY")
            get_filename_component(wave2_compiler_bin "${CMAKE_CXX_COMPILER}" DIRECTORY)
            add_test(NAME pe_cd_cfr_kuhn_oracle
                COMMAND Python3::Interpreter ${PROJECT_SOURCE_DIR}/tests/test_cd_cfr_kuhn_oracle.py
                    $<TARGET_FILE:poker_solver>)
            set_tests_properties(pe_cd_cfr_kuhn_oracle PROPERTIES
                ENVIRONMENT "PYTHONPATH=${PROJECT_SOURCE_DIR};POKER_EVAL_DLL_ROOT=${PROJECT_BINARY_DIR}/src;POKER_EVAL_COMPILER_BIN=${wave2_compiler_bin}"
                LABELS "solver;certificate;issue356" TIMEOUT 60)
            add_test(NAME pe_cd_cfr_kuhn_campaign
                COMMAND Python3::Interpreter -m unittest research.cd_cfr.test_kuhn_campaign)
            set_tests_properties(pe_cd_cfr_kuhn_campaign PROPERTIES
                WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
                ENVIRONMENT "PYTHONPATH=${PROJECT_SOURCE_DIR};PE_CD_CFR_LIBRARY=$<TARGET_FILE:poker_solver>;POKER_EVAL_DLL_ROOT=${PROJECT_BINARY_DIR}/src;POKER_EVAL_COMPILER_BIN=${wave2_compiler_bin}"
                LABELS "solver;certificate;issue356" TIMEOUT 60)
            if(UNIX)
                add_test(NAME pe_delta_sweep_rational_audit
                    COMMAND Python3::Interpreter ${PROJECT_SOURCE_DIR}/tests/test_delta_sweep_rational.py
                        $<TARGET_FILE:poker_solver>)
                set_tests_properties(pe_delta_sweep_rational_audit PROPERTIES
                    LABELS "solver;showdown;issue354" TIMEOUT 60)
            endif()
            add_test(NAME pe_ordered_river_native
                COMMAND Python3::Interpreter ${CMAKE_CURRENT_SOURCE_DIR}/test_wave2_runout_native.py)
            set_tests_properties(pe_ordered_river_native PROPERTIES
                LABELS "research;solver;ordered-river;issue790" TIMEOUT 60
                ENVIRONMENT "PYTHONPATH=${PROJECT_SOURCE_DIR};POKER_EVAL_SOLVER_LIBRARY=$<TARGET_FILE:poker_solver>;POKER_EVAL_DLL_DIRECTORIES=$<TARGET_FILE_DIR:poker_core>;POKER_EVAL_DLL_ROOT=${PROJECT_BINARY_DIR}/src;POKER_EVAL_COMPILER_BIN=${wave2_compiler_bin}"
                WORKING_DIRECTORY ${PROJECT_SOURCE_DIR})
            if(ENABLE_SANITIZERS AND CMAKE_SYSTEM_NAME STREQUAL "Linux")
                if(CMAKE_C_COMPILER_ID MATCHES "Clang")
                    execute_process(COMMAND ${CMAKE_C_COMPILER} -print-file-name=libclang_rt.asan-${CMAKE_SYSTEM_PROCESSOR}.so
                        OUTPUT_VARIABLE wave2_asan OUTPUT_STRIP_TRAILING_WHITESPACE)
                else()
                    execute_process(COMMAND ${CMAKE_C_COMPILER} -print-file-name=libasan.so
                        OUTPUT_VARIABLE wave2_asan OUTPUT_STRIP_TRAILING_WHITESPACE)
                endif()
                if(NOT EXISTS "${wave2_asan}")
                    message(FATAL_ERROR "Cannot locate ASan runtime for Python native solver tests")
                endif()
                set_property(TEST pe_ordered_river_native APPEND PROPERTY
                    ENVIRONMENT "LD_PRELOAD=${wave2_asan}" "ASAN_OPTIONS=detect_leaks=0")
                set_property(TEST pe_cd_cfr_kuhn_oracle APPEND PROPERTY
                    ENVIRONMENT "LD_PRELOAD=${wave2_asan}" "ASAN_OPTIONS=detect_leaks=0")
                set_property(TEST pe_cd_cfr_kuhn_campaign APPEND PROPERTY
                    ENVIRONMENT "LD_PRELOAD=${wave2_asan}" "ASAN_OPTIONS=detect_leaks=0")
                if(TEST pe_delta_sweep_rational_audit)
                    set_property(TEST pe_delta_sweep_rational_audit APPEND PROPERTY
                        ENVIRONMENT "LD_PRELOAD=${wave2_asan}" "ASAN_OPTIONS=detect_leaks=0")
                endif()
                # These Python tests dlopen instrumented libraries. Preload the
                # runtime before Python starts. Native test processes retain LSan.
                foreach(_pe_ctypes_test future_pool_oracle pe_compare_uncertainty_plo
                        test_multiboard_native_betting_parity test_multiboard_weighted_python_oracle)
                    if(TEST ${_pe_ctypes_test})
                        set_property(TEST ${_pe_ctypes_test} APPEND PROPERTY ENVIRONMENT
                            "LD_PRELOAD=${wave2_asan}" "ASAN_OPTIONS=halt_on_error=1:detect_leaks=0")
                    endif()
                endforeach()
            endif()
        endif()
    endif()
    execute_process(COMMAND ${Python3_EXECUTABLE} -c "import pytest"
        RESULT_VARIABLE wave2_has_pytest OUTPUT_QUIET ERROR_QUIET)
    if(wave2_has_pytest EQUAL 0)
        # Each file needs its own CTest entry for the Python inventory and
        # optimized-mode replay. Use absolute paths so CTest exposes them.
        add_test(NAME pe_ordered_river_pytest
            COMMAND Python3::Interpreter -m pytest -q -p no:cacheprovider
                ${CMAKE_CURRENT_SOURCE_DIR}/test_wave2_runout_selector.py)
        add_test(NAME pe_ordered_river_pytest_blockers
            COMMAND Python3::Interpreter -m pytest -q -p no:cacheprovider
                ${CMAKE_CURRENT_SOURCE_DIR}/test_wave2_runout_blockers.py)
        add_test(NAME pe_ordered_river_pytest_locks
            COMMAND Python3::Interpreter -m pytest -q -p no:cacheprovider
                ${CMAKE_CURRENT_SOURCE_DIR}/test_wave2_runout_locks.py)
        set_tests_properties(pe_ordered_river_pytest pe_ordered_river_pytest_blockers
            pe_ordered_river_pytest_locks PROPERTIES
            LABELS "research;solver;ordered-river;issue790" TIMEOUT 120
            ENVIRONMENT "PYTHONPATH=${PROJECT_SOURCE_DIR}" WORKING_DIRECTORY ${PROJECT_SOURCE_DIR})
        if(TARGET poker_solver AND wave2_solver_type STREQUAL "SHARED_LIBRARY" AND NOT ENABLE_SANITIZERS)
            # Keep target expressions on the test properties so the Python
            # inventory recognizes these tests as requiring native artifacts.
            set_tests_properties(pe_ordered_river_pytest pe_ordered_river_pytest_blockers
                pe_ordered_river_pytest_locks PROPERTIES
                ENVIRONMENT "PYTHONPATH=${PROJECT_SOURCE_DIR};POKER_EVAL_SOLVER_LIBRARY=$<TARGET_FILE:poker_solver>;POKER_EVAL_DLL_DIRECTORIES=$<TARGET_FILE_DIR:poker_core>;POKER_EVAL_DLL_ROOT=${PROJECT_BINARY_DIR}/src;POKER_EVAL_COMPILER_BIN=${wave2_compiler_bin};PE_WAVE2_LIBRARY=$<TARGET_FILE:poker_solver>")
        endif()
    endif()
    add_test(NAME pe_persistent_side_games
        COMMAND Python3::Interpreter -m unittest tests.test_persistent_side_games)
    set_tests_properties(pe_persistent_side_games PROPERTIES
        LABELS "research;solver;issue535" TIMEOUT 60
        WORKING_DIRECTORY ${PROJECT_SOURCE_DIR})
    add_test(NAME pe_strategic_constraints_contract
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_strategic_constraints.py)
    set_tests_properties(pe_strategic_constraints_contract PROPERTIES
        LABELS "research;solver;strategic-constraints;issue531" TIMEOUT 60)
    add_test(NAME pe_strategic_constraints_bridge
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_strategic_constraints_bridge.py)
    set_tests_properties(pe_strategic_constraints_bridge PROPERTIES
        LABELS "research;solver;strategic-constraints;issue531;analysis;issue455"
        TIMEOUT 120)
    add_test(NAME pe_strategic_constraints_nlhe_example
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_strategic_constraints_nlhe_example.py)
    set_tests_properties(pe_strategic_constraints_nlhe_example PROPERTIES
        LABELS "research;solver;strategic-constraints;issue531;nlhe"
        TIMEOUT 60)
    add_test(NAME pe_strategy_practice_contracts
        COMMAND Python3::Interpreter -m unittest tests.test_strategy_practice
        WORKING_DIRECTORY ${PROJECT_SOURCE_DIR})
    set_tests_properties(pe_strategy_practice_contracts PROPERTIES
        LABELS "research;strategy;issue456;issue611"
        WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
        TIMEOUT 60)
    add_test(NAME pe_strategy_protocol_contracts
        COMMAND Python3::Interpreter -m unittest tests.test_strategy_protocols
        WORKING_DIRECTORY ${PROJECT_SOURCE_DIR})
    set_tests_properties(pe_strategy_protocol_contracts PROPERTIES
        LABELS "research;strategy;issue610"
        WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
        TIMEOUT 60)
    add_test(NAME pe_research_artifact_generation_contract
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_artifact_generation_contract.py)
    set_tests_properties(pe_research_artifact_generation_contract PROPERTIES
        LABELS "research;strategy;issue555;artifact-provenance"
        RUN_SERIAL TRUE
        TIMEOUT 60)
    add_test(NAME pe_strategy_generalization_grouped_splits
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_strategy_generalization_splits.py)
    set_tests_properties(pe_strategy_generalization_grouped_splits PROPERTIES
        LABELS "research;strategy;issue555"
        RUN_SERIAL TRUE
        TIMEOUT 60)
    add_test(NAME pe_strategy_generalization_river_blocker_ablation
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_strategy_river_blocker_ablation.py)
    set_tests_properties(pe_strategy_generalization_river_blocker_ablation PROPERTIES
        LABELS "research;strategy;issue555"
        TIMEOUT 120)
    add_test(NAME pe_strategy_generalization_cross_context_transfer
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_strategy_cross_context_transfer.py)
    set_tests_properties(pe_strategy_generalization_cross_context_transfer PROPERTIES
        LABELS "research;strategy;issue555"
        RUN_SERIAL TRUE
        TIMEOUT 60)
    if(TARGET pe-plo4-lane-a AND TARGET pe-plo4-certify)
        add_test(NAME pe_strategy_generalization_llm_candidate_replay
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/test_strategy_llm_candidate_replay.py)
        set_tests_properties(pe_strategy_generalization_llm_candidate_replay PROPERTIES
            LABELS "research;strategy;issue555"
            RUN_SERIAL TRUE
            TIMEOUT 60)
        add_test(NAME pe_strategy_native_turn_policy_export
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/test_native_turn_policy_export.py)
        set_tests_properties(pe_strategy_native_turn_policy_export PROPERTIES
            ENVIRONMENT "PE_PLO4_LANE_A=$<TARGET_FILE:pe-plo4-lane-a>"
            LABELS "research;strategy;issue555"
            RUN_SERIAL TRUE
            TIMEOUT 120)
        add_test(NAME pe_strategy_generalization_solver_plo4_profiles
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/test_strategy_solver_profiles.py)
        set_tests_properties(pe_strategy_generalization_solver_plo4_profiles PROPERTIES
            ENVIRONMENT "PE_PLO4_LANE_A=$<TARGET_FILE:pe-plo4-lane-a>;PE_PLO4_CERTIFY=$<TARGET_FILE:pe-plo4-certify>"
            LABELS "research;strategy;issue555"
            RUN_SERIAL TRUE
            TIMEOUT 120)
        add_test(NAME pe_strategy_generalization_solver_plo4_profile_rows
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/test_strategy_solver_profile_rows.py)
        set_tests_properties(pe_strategy_generalization_solver_plo4_profile_rows PROPERTIES
            ENVIRONMENT "PE_PLO4_LANE_A=$<TARGET_FILE:pe-plo4-lane-a>;PE_PLO4_CERTIFY=$<TARGET_FILE:pe-plo4-certify>;PE_STRATEGY_RULES=$<TARGET_FILE:pe-strategy-rules>"
            LABELS "research;strategy;issue555"
            RUN_SERIAL TRUE
            TIMEOUT 180)
        add_test(NAME pe_strategy_generalization_solver_policy_certification
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/test_strategy_solver_policy_certification.py)
        set_tests_properties(pe_strategy_generalization_solver_policy_certification PROPERTIES
            ENVIRONMENT "PE_PLO4_LANE_A=$<TARGET_FILE:pe-plo4-lane-a>;PE_PLO4_CERTIFY=$<TARGET_FILE:pe-plo4-certify>;PE_STRATEGY_RULES=$<TARGET_FILE:pe-strategy-rules>"
            LABELS "research;strategy;issue555"
            RUN_SERIAL TRUE
            TIMEOUT 180)
        add_test(NAME pe_strategy_generalization_solver_profile_transfer
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/test_strategy_solver_profile_transfer.py)
        set_tests_properties(pe_strategy_generalization_solver_profile_transfer PROPERTIES
            ENVIRONMENT "PE_PLO4_LANE_A=$<TARGET_FILE:pe-plo4-lane-a>;PE_PLO4_CERTIFY=$<TARGET_FILE:pe-plo4-certify>;PE_STRATEGY_RULES=$<TARGET_FILE:pe-strategy-rules>"
            LABELS "research;strategy;issue555"
            RUN_SERIAL TRUE
            TIMEOUT 180)
        add_test(NAME pe_strategy_generalization_solver_complete_policy_transfer
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/test_strategy_solver_complete_policy_transfer.py)
        set_tests_properties(pe_strategy_generalization_solver_complete_policy_transfer PROPERTIES
            ENVIRONMENT "PE_PLO4_LANE_A=$<TARGET_FILE:pe-plo4-lane-a>;PE_PLO4_CERTIFY=$<TARGET_FILE:pe-plo4-certify>"
            LABELS "research;strategy;issue555"
            RUN_SERIAL TRUE
            TIMEOUT 180)
    endif()
    add_test(NAME pe_strategy_scorecard_matched_comparison
        COMMAND Python3::Interpreter
            ${PROJECT_SOURCE_DIR}/research/strategy_generalization/compare_scorecard_fixture.py
            --tool $<TARGET_FILE:pe-strategy-rules>
            --root ${PROJECT_SOURCE_DIR}
            --output ${CMAKE_CURRENT_BINARY_DIR}/issue554-scorecard-comparison.json)
    set_tests_properties(pe_strategy_scorecard_matched_comparison PROPERTIES
        LABELS "research;strategy;issue554"
        RUN_SERIAL TRUE
        TIMEOUT 90)
    foreach(profile RANGE 0 2)
        add_test(NAME pe_strategy_generalization_plo4_br_${profile}
            COMMAND test_pe_strategy_scorecard)
        set_tests_properties(pe_strategy_generalization_plo4_br_${profile} PROPERTIES
            ENVIRONMENT "PE_STRATEGY_GENERALIZATION_BR_REPORT=${CMAKE_CURRENT_BINARY_DIR}/issue555-plo4-br-${profile}.json;PE_STRATEGY_GENERALIZATION_PROFILE=${profile}"
            FIXTURES_SETUP pe_strategy_generalization_br_report
            LABELS "research;strategy;issue555"
            RUN_SERIAL TRUE
            TIMEOUT 90)
    endforeach()
    add_test(NAME pe_strategy_generalization_bounded_study
        COMMAND Python3::Interpreter
            ${PROJECT_SOURCE_DIR}/research/strategy_generalization/run_bounded_study.py
            --tool $<TARGET_FILE:pe-strategy-rules>
            --br-report
                ${CMAKE_CURRENT_BINARY_DIR}/issue555-plo4-br-0.json
                ${CMAKE_CURRENT_BINARY_DIR}/issue555-plo4-br-1.json
                ${CMAKE_CURRENT_BINARY_DIR}/issue555-plo4-br-2.json
            --root ${PROJECT_SOURCE_DIR}
            --output ${CMAKE_CURRENT_BINARY_DIR}/issue555-bounded-study.json)
    set_tests_properties(pe_strategy_generalization_bounded_study PROPERTIES
        LABELS "research;strategy;issue555"
        FIXTURES_REQUIRED pe_strategy_generalization_br_report
        RUN_SERIAL TRUE
        TIMEOUT 180)
    add_test(NAME pe_plo4_flop_call_ev_oracle
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/test_plo4_flop_call_ev.py
            $<TARGET_FILE:pe-plo4-flop-call-ev>
            ${CMAKE_CURRENT_SOURCE_DIR}/fixtures/plo4_flop_call_ev_v1.json
            ${CMAKE_CURRENT_SOURCE_DIR}/fixtures/plo4_flop_call_ev_v1.sha256)
    set_tests_properties(pe_plo4_flop_call_ev_oracle PROPERTIES
        LABELS "solver;plo4;flop;call-ev;oracle;iss659"
        RUN_SERIAL TRUE
        TIMEOUT 120)
endif()
add_test(NAME pe_strategy_rules_reference_smoke
    COMMAND pe-strategy-rules
        --context-csv ${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_rules_context.csv
        --rows-csv ${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_rules_rows.csv
        --feature-dimensions 0x700
        --max-criteria 2
        --max-candidates 1000
        --max-rules 16
        --mode dominant)
set_tests_properties(pe_strategy_rules_reference_smoke PROPERTIES
    LABELS "solver;analysis;strategy;issue457"
    PASS_REGULAR_EXPRESSION "\"schema\":\"pe-strategy-rules/v1\".*\"source_rows_sha256\":\"sha256:.*\"status\":\"complete\""
    TIMEOUT 30)
add_test(NAME pe_strategy_policy_rows_export
    COMMAND Python3::Interpreter
        ${CMAKE_CURRENT_SOURCE_DIR}/test_strategy_policy_rows_export.py
        $<TARGET_FILE:pe-strategy-rules>
        ${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_rules_context.csv
        ${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_rules_rows_ev.csv)
set_tests_properties(pe_strategy_policy_rows_export PROPERTIES
    LABELS "solver;analysis;strategy;issue558"
    TIMEOUT 30)
add_test(NAME pe_strategy_scorecard_report_smoke
    COMMAND pe-strategy-rules
        --context-csv ${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_scorecard_context.csv
        --rows-csv ${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_scorecard_rows.csv
        --conditional-ev-provenance sha256:0000000000000000000000000000000000000000000000000000000000000014
        --feature-dimensions 0x400
        --scorecard --scorecard-predicates 0x0400000400000000
        --scorecard-max-predicates 1 --scorecard-max-abs-points 1
        --scorecard-max-total-point-magnitude 1
        --scorecard-min-ev-support-combos 1 --scorecard-min-ev-support-weight 1
        --scorecard-threshold-min -1 --scorecard-threshold-max 1
        --scorecard-tie-action 0 --scorecard-min-ev-coverage 1
        --scorecard-max-states 100)
set_tests_properties(pe_strategy_scorecard_report_smoke PROPERTIES
    LABELS "solver;analysis;strategy;issue554"
    PASS_REGULAR_EXPRESSION "\"schema\":\"pe-strategy-scorecard/v1\".*\"status\":\"complete\".*\"global_exploitability\":null"
    TIMEOUT 30)
add_test(NAME pe_strategy_scorecard_heldout_report_smoke
    COMMAND pe-strategy-rules
        --context-csv ${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_scorecard_context.csv
        --rows-csv ${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_scorecard_rows.csv
        --heldout-context-csv ${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_scorecard_context.csv
        --heldout-rows-csv ${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_scorecard_heldout_rows.csv
        --heldout-split-id disjoint-combo-fixture-v1
        --conditional-ev-provenance sha256:0000000000000000000000000000000000000000000000000000000000000014
        --feature-dimensions 0x400
        --scorecard --scorecard-predicates 0x0400000400000000
        --scorecard-max-predicates 1 --scorecard-max-abs-points 1
        --scorecard-max-total-point-magnitude 1
        --scorecard-min-ev-support-combos 1 --scorecard-min-ev-support-weight 1
        --scorecard-threshold-min -1 --scorecard-threshold-max 1
        --scorecard-tie-action 0 --scorecard-min-ev-coverage 1
        --scorecard-max-states 100)
set_tests_properties(pe_strategy_scorecard_heldout_report_smoke PROPERTIES
    LABELS "solver;analysis;strategy;issue554"
    PASS_REGULAR_EXPRESSION "\"evaluation_split\":\{\"kind\":\"held_out\".*\"heldout_validation\":\{\"status\":\"complete\".*\"ev_coverage\":1"
    TIMEOUT 30)
add_test(NAME pe_strategy_rules_cost_sensitive_sweep
    COMMAND ${CMAKE_COMMAND}
        -DTOOL=$<TARGET_FILE:pe-strategy-rules>
        -DCONTEXT_CSV=${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_rules_context.csv
        -DTRAINING_ROWS=${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_rules_rows.csv
        -DEVALUATION_ROWS_EV=${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_rules_rows_ev.csv
        -P ${CMAKE_CURRENT_SOURCE_DIR}/check_strategy_rules_cost_sweep.cmake)
set_tests_properties(pe_strategy_rules_cost_sensitive_sweep PROPERTIES
    LABELS "solver;analysis;strategy;issue458"
    TIMEOUT 30)
add_test(NAME pe_strategy_rules_budget_smoke
    COMMAND ${CMAKE_COMMAND}
        -DTOOL=$<TARGET_FILE:pe-strategy-rules>
        -DCONTEXT_CSV=${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_rules_context.csv
        -DROWS_CSV=${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_rules_rows.csv
        -P ${CMAKE_CURRENT_SOURCE_DIR}/check_strategy_rules_budget.cmake)
set_tests_properties(pe_strategy_rules_budget_smoke PROPERTIES
    LABELS "solver;analysis;strategy;issue457"
    TIMEOUT 30)
add_test(NAME pe_strategy_rules_rejects_malformed_vector
    COMMAND ${CMAKE_COMMAND}
        -DTOOL=$<TARGET_FILE:pe-strategy-rules>
        -DCONTEXT_CSV=${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_rules_context.csv
        -DROWS_CSV=${CMAKE_CURRENT_SOURCE_DIR}/fixtures/strategy_rules_rows.csv
        -DWORK_DIR=${CMAKE_CURRENT_BINARY_DIR}
        -P ${CMAKE_CURRENT_SOURCE_DIR}/check_strategy_rules_malformed.cmake)
set_tests_properties(pe_strategy_rules_rejects_malformed_vector PROPERTIES
    LABELS "solver;analysis;strategy;issue457"
    TIMEOUT 30)
# This executable is a fixture generator for the integration test below, so it
# must not be registered as a standalone CTest case (it requires an output path).
add_executable(test_pe_trainer_fixture_writer test_pe_trainer_fixture_writer.c)
target_include_directories(test_pe_trainer_fixture_writer PRIVATE
    ${CMAKE_SOURCE_DIR}/include
    ${CMAKE_SOURCE_DIR}/include/inlines
    ${CMAKE_BINARY_DIR}/include)
if(TARGET poker_eval_modular)
    target_link_libraries(test_pe_trainer_fixture_writer PRIVATE poker_eval_modular)
elseif(TARGET poker-eval)
    target_link_libraries(test_pe_trainer_fixture_writer PRIVATE poker-eval)
else()
    target_link_libraries(test_pe_trainer_fixture_writer PRIVATE
        poker_engine poker_solver poker_economics poker_equity poker_games
        poker_utils poker_core)
endif()
if(NOT APPLE)
    target_link_libraries(test_pe_trainer_fixture_writer PRIVATE m)
endif()
add_test(NAME pe_trainer_session_scoring_modes
    COMMAND ${CMAKE_COMMAND}
        -DTRAINER=$<TARGET_FILE:poker-eval-trainer>
        -DFIXTURE_WRITER=$<TARGET_FILE:test_pe_trainer_fixture_writer>
        -DWORK_DIR=${CMAKE_CURRENT_BINARY_DIR}
        -P ${CMAKE_CURRENT_SOURCE_DIR}/check_pe_trainer_sessions.cmake)
set_tests_properties(pe_trainer_session_scoring_modes PROPERTIES
    LABELS "solver;analysis;strategy;issue456"
    TIMEOUT 30)
if(TARGET bench_plo_hand_features)
    # Throughput smoke: small enough for CI, and every call must succeed.
    add_test(NAME bench_plo_hand_features_smoke
        COMMAND $<TARGET_FILE:bench_plo_hand_features> 500 2)
    set_tests_properties(bench_plo_hand_features_smoke PROPERTIES
        LABELS "solver;analysis;omaha;benchmark"
        PASS_REGULAR_EXPRESSION "PLO6 +river"
        TIMEOUT 120)
endif()
add_poker_test(test_mpf_tree)
set_tests_properties(test_mpf_tree PROPERTIES LABELS "engine;cfr;multiway;feat06" TIMEOUT 180)
add_poker_test(test_bet_sizing)
set_tests_properties(test_bet_sizing PROPERTIES LABELS "engine;cfr;bet-sizing;issue166")
# Architecture v3 solver (docs/project/SOLVER_ARCHITECTURE_V3.md). These tests
# exercise the hexagon's domain and its ports; they are labelled "solver-v3" so
# the whole layer can be run on its own as it grows.
add_poker_test(test_pe_capabilities)
set_tests_properties(test_pe_capabilities PROPERTIES LABELS "solver;solver-v3;ctr02")
add_poker_test(test_pe_actions)
set_tests_properties(test_pe_actions PROPERTIES LABELS "solver;solver-v3;rules;ugs01")
add_poker_test(test_pe_betting_state)
set_tests_properties(test_pe_betting_state PROPERTIES LABELS "solver;solver-v3;rules;ugs02")
add_poker_test(test_pe_betting_vector)
set_tests_properties(test_pe_betting_vector PROPERTIES LABELS "solver;solver-v3;rules;vector;ugs03")
add_poker_test(test_pe_holdem_river)
set_tests_properties(test_pe_holdem_river PROPERTIES LABELS "solver;solver-v3;holdem;vector;ugs04")
add_poker_test(test_pe_holdem_chance)
set_tests_properties(test_pe_holdem_chance PROPERTIES LABELS "solver;solver-v3;holdem;chance;ugs06")
add_poker_test(test_pe_holdem_deals)
set_tests_properties(test_pe_holdem_deals PROPERTIES LABELS "solver;solver-v3;holdem;ranges;card-removal;ugs04b")
add_poker_test(test_pe_holdem_streets)
set_tests_properties(test_pe_holdem_streets PROPERTIES LABELS "solver;solver-v3;holdem;chance;streets;ugs07")
add_poker_test(test_pe_omaha_deals)
set_tests_properties(test_pe_omaha_deals PROPERTIES LABELS "solver;solver-v3;omaha;plo5;plo6;card-removal;ugs08")
add_poker_test(test_omaha_hilo_river)
set_tests_properties(test_omaha_hilo_river PROPERTIES LABELS "solver;solver-v3;omaha;hilo;plo4;plo5;plo6;iss237" TIMEOUT 60)
add_poker_test(test_pe_pots)
set_tests_properties(test_pe_pots PROPERTIES LABELS "solver;solver-v3;multiway;sidepots;ugs05")
add_poker_test(test_pe_solver_config)
set_tests_properties(test_pe_solver_config PROPERTIES LABELS "solver;solver-v3;ctr03")
add_poker_test(test_pe_ports)
set_tests_properties(test_pe_ports PROPERTIES LABELS "solver;solver-v3;ctr04")
add_poker_test(test_pe_rng)
set_tests_properties(test_pe_rng PROPERTIES LABELS "solver;solver-v3;ctr05")
add_poker_test(test_pe_registry)
set_tests_properties(test_pe_registry PROPERTIES LABELS "solver;solver-v3;ctr06")
add_poker_test(test_pe_runtime)
set_tests_properties(test_pe_runtime PROPERTIES LABELS "solver;solver-v3;runtime")
add_poker_test(test_pe_work_unit)
set_tests_properties(test_pe_work_unit PROPERTIES LABELS "solver;solver-v3;distributed")
add_poker_test(test_pe_work_scheduler)
set_tests_properties(test_pe_work_scheduler PROPERTIES LABELS "solver;solver-v3;distributed;dist03")
add_poker_test(test_pe_cgar_refinement)
set_tests_properties(test_pe_cgar_refinement PROPERTIES LABELS "solver;solver-v3;cgar")
add_poker_test(test_pe_dsas)
set_tests_properties(test_pe_dsas PROPERTIES LABELS "solver;solver-v3;dsas;oracle")

option(PE_DSAS_EXPERIMENTAL_RANK_GROUPING
    "Enable experimental DSAS rank grouping; disabled in production builds" OFF)
if(PE_DSAS_EXPERIMENTAL_RANK_GROUPING)
    target_compile_definitions(poker_solver PRIVATE
        PE_DSAS_ENABLE_EXPERIMENTAL_RANK_GROUPING=1)
endif()

option(PE_BUILD_DSAS_MICROBENCHMARK
    "Build the issue #358 DSAS payoff crossover probe" OFF)
if(PE_BUILD_DSAS_MICROBENCHMARK)
    add_executable(pe_dsas_microbenchmark
        ${CMAKE_SOURCE_DIR}/benchmarks/solver/dsas_microbenchmark.c)
    if(PE_DSAS_EXPERIMENTAL_RANK_GROUPING)
        target_compile_definitions(pe_dsas_microbenchmark PRIVATE
            PE_DSAS_ENABLE_EXPERIMENTAL_RANK_GROUPING=1)
    endif()
    target_include_directories(pe_dsas_microbenchmark PRIVATE
        ${CMAKE_SOURCE_DIR}/include
        ${CMAKE_BINARY_DIR}/include)
    target_link_libraries(pe_dsas_microbenchmark PRIVATE poker_solver)
    if(NOT APPLE)
        target_link_libraries(pe_dsas_microbenchmark PRIVATE m)
    endif()
endif()

# Issue #258: uncertainty-aware work prioritisation. The suite brute-forces
# the ordering against an independent oracle, so it stays cheap but it is not
# a smoke test: 4,000 randomised batches, each compared against all n! orders.
add_poker_test(test_work_priority)
set_tests_properties(test_work_priority PROPERTIES LABELS "solver;sampling;solver-v3;priority" TIMEOUT 120)
# Issue #258: pins that the priority header stays self-contained and pulls in
# no backend header, which is what keeps the layer backend-independent.
add_poker_test(test_work_priority_headers)
set_tests_properties(test_work_priority_headers PROPERTIES LABELS "solver;solver-v3;priority" TIMEOUT 30)
add_poker_test(test_pe_work_protocol)
set_tests_properties(test_pe_work_protocol PROPERTIES LABELS "solver;solver-v3;distributed;dist03;protocol")
add_poker_test(test_pe_work_coordinator)
set_tests_properties(test_pe_work_coordinator PROPERTIES LABELS "solver;solver-v3;distributed;dist03;coordinator")
add_poker_test(test_pe_work_reducer)
set_tests_properties(test_pe_work_reducer PROPERTIES LABELS "solver;solver-v3;distributed;dist03;reducer")
add_poker_test(test_pe_work_executor)
set_tests_properties(test_pe_work_executor PROPERTIES LABELS "solver;solver-v3;distributed;dist03;worker")
add_poker_test(test_pe_work_cfr)
set_tests_properties(test_pe_work_cfr PROPERTIES LABELS "solver;solver-v3;distributed;dist02;dist03;cfr")
add_poker_test(test_pe_regret_legacy_exp)
set_tests_properties(test_pe_regret_legacy_exp PROPERTIES LABELS "solver;solver-v3;alg05")
add_poker_test(test_pcfr_plus)
set_tests_properties(test_pcfr_plus PROPERTIES LABELS "solver;solver-v3;pcfr-plus;iss339")
add_poker_test(test_predictive_kuhn_oracle)
set_tests_properties(test_predictive_kuhn_oracle PROPERTIES
    LABELS "solver;solver-v3;pcfr-plus;iss339;iss340")
add_poker_test(test_pe_batch)
set_tests_properties(test_pe_batch PROPERTIES LABELS "solver;solver-v3;par01")
add_poker_test(test_pe_compute_cpu_par)
set_tests_properties(test_pe_compute_cpu_par PROPERTIES LABELS "solver;solver-v3;par03" SKIP_RETURN_CODE 77)
if(NOT OpenMP_FOUND)
    add_test(NAME test_pe_compute_cpu_par_refusal
        COMMAND test_pe_compute_cpu_par --refusal-only)
    set_tests_properties(test_pe_compute_cpu_par_refusal PROPERTIES LABELS "solver;solver-v3;par03")
endif()
add_poker_test(test_compute_cpu_ref)
set_tests_properties(test_compute_cpu_ref PROPERTIES LABELS "solver;solver-v3;gpu01")
add_poker_test(test_pe_compute_simd)
set_tests_properties(test_pe_compute_simd PROPERTIES
    LABELS "solver;solver-v3;simd;iss628")
add_poker_test(test_pe_compute_gpu_updates)
target_include_directories(test_pe_compute_gpu_updates PRIVATE
    ${CMAKE_SOURCE_DIR}/src/solver/adapters)
set_tests_properties(test_pe_compute_gpu_updates PROPERTIES LABELS "solver;solver-v3;gpu06")
add_poker_test(test_pe_compute_layout)
set_tests_properties(test_pe_compute_layout PROPERTIES LABELS "solver;solver-v3;gpu06")
add_poker_test(test_compute_cuda)
set_tests_properties(test_compute_cuda PROPERTIES LABELS "solver;solver-v3;gpu03")
if(TARGET pe-cuda-cfr-bench)
    add_test(NAME test_cuda_cfr_bench_smoke COMMAND pe-cuda-cfr-bench --quick)
    set_tests_properties(test_cuda_cfr_bench_smoke PROPERTIES
        LABELS "solver;solver-v3;gpu;iss239")
    if(TARGET pe-plo4-certify)
        add_test(NAME test_cuda_plo4_cpu_selection COMMAND ${CMAKE_COMMAND}
            -DPROGRAM=$<TARGET_FILE:pe-plo4-certify>
            -P ${CMAKE_CURRENT_SOURCE_DIR}/check_cuda_plo4_cpu_selection.cmake)
        set_tests_properties(test_cuda_plo4_cpu_selection PROPERTIES
            LABELS "solver;gpu;iss239")
        add_test(NAME test_cuda_plo4_invalid_selection COMMAND pe-plo4-certify
            --solve --update-backend invalid)
        set_tests_properties(test_cuda_plo4_invalid_selection PROPERTIES
            LABELS "solver;gpu;iss239" WILL_FAIL TRUE)
    endif()
endif()
add_poker_test(test_compute_opencl)
set_tests_properties(test_compute_opencl PROPERTIES LABELS "solver;solver-v3;gpu04")

add_poker_test(test_compute_regret_gpu)
set_tests_properties(test_compute_regret_gpu PROPERTIES
    LABELS "solver;solver-v3;gpu;parity"
    SKIP_RETURN_CODE 77)
add_poker_test(test_compute_metal_contract)
set_tests_properties(test_compute_metal_contract PROPERTIES
    LABELS "solver;solver-v3;gpu;metal;iss631")
add_poker_test(test_solver_gpu_parity)
set_tests_properties(test_solver_gpu_parity PROPERTIES
    LABELS "solver;solver-v3;gpu05"
    SKIP_RETURN_CODE 77)
add_poker_test(test_rbp)
set_tests_properties(test_rbp PROPERTIES LABELS "solver;solver-v3;rbp01")
add_poker_test(test_pe_solver_api)
set_tests_properties(test_pe_solver_api PROPERTIES LABELS "solver;solver-v3;api01")
add_poker_test(test_pe_checkpoint_v2)
set_tests_properties(test_pe_checkpoint_v2 PROPERTIES LABELS "solver;solver-v3;api04")
add_poker_test(test_adaptive_precision_checkpoint)
set_tests_properties(test_adaptive_precision_checkpoint PROPERTIES LABELS "solver;precision;checkpoint;issue355")
add_poker_test(test_pe_checkpoint_legacy_v2)
set_tests_properties(test_pe_checkpoint_legacy_v2 PROPERTIES LABELS "solver;solver-v3;api04" TIMEOUT 60)
add_poker_test(test_pe_checkpoint_legacy_compact)
set_tests_properties(test_pe_checkpoint_legacy_compact PROPERTIES LABELS "solver;solver-v3;api04" TIMEOUT 60)
add_poker_test(test_abstraction_port)
set_tests_properties(test_abstraction_port PROPERTIES LABELS "solver;solver-v3;abs01")
add_poker_test(test_mpf_abstraction)
set_tests_properties(test_mpf_abstraction PROPERTIES LABELS "engine;cfr;multiway;solver-v3;abs02;abs03" TIMEOUT 180)
add_poker_test(test_pe_storage_precision)
set_tests_properties(test_pe_storage_precision PROPERTIES LABELS "solver;solver-v3;abs04;storage" TIMEOUT 120)
add_poker_test(test_pe_storage_memory_report)
set_tests_properties(test_pe_storage_memory_report PROPERTIES LABELS "solver;solver-v3;sto01;storage;iss235" TIMEOUT 120)
add_poker_test(test_storage_tiers_solve)
set_tests_properties(test_storage_tiers_solve PROPERTIES LABELS "solver;solver-v3;sto02;storage;iss235" TIMEOUT 120)
add_poker_test(test_storage_commit_sweep)
set_tests_properties(test_storage_commit_sweep PROPERTIES LABELS "solver;solver-v3;storage;iss250" TIMEOUT 120)
add_poker_test(test_external_mccfr)
set_tests_properties(test_external_mccfr PROPERTIES LABELS "solver;solver-v3;lnb01;mccfr" TIMEOUT 120)
add_poker_test(test_street_balanced_sampling)
set_tests_properties(test_street_balanced_sampling PROPERTIES LABELS "solver;solver-v3;lane-b;iss232" TIMEOUT 120)
add_poker_test(test_pe_solver_sampled)
set_tests_properties(test_pe_solver_sampled PROPERTIES LABELS "solver;solver-v3;lane-b;preflop" TIMEOUT 30)
add_poker_test(test_pe_cfr_external_adapter)
set_tests_properties(test_pe_cfr_external_adapter PROPERTIES LABELS "solver;solver-v3;lane-b;legacy-bridge" TIMEOUT 30)
add_poker_test(test_pe_preflop_sampler)
set_tests_properties(test_pe_preflop_sampler PROPERTIES LABELS "solver;solver-v3;preflop;holdem;plo4;plo5;plo6;card-removal" TIMEOUT 30)
add_poker_test(test_pe_conditional_card_removal)
set_tests_properties(test_pe_conditional_card_removal PROPERTIES LABELS "solver;solver-v3;preflop;holdem;plo4;plo5;plo6;card-removal;posterior;iss259" TIMEOUT 120)
add_poker_test(test_pe_preflop_betting)
set_tests_properties(test_pe_preflop_betting PROPERTIES LABELS "solver;solver-v3;lane-b;preflop;betting" TIMEOUT 30)
add_poker_test(test_preflop_allin_game)
set_tests_properties(test_preflop_allin_game PROPERTIES LABELS "solver;solver-v3;lane-b;preflop;holdem;plo5;multiway;showdown" TIMEOUT 60)
add_poker_test(test_plo_rank_patterns)
set_tests_properties(test_plo_rank_patterns PROPERTIES LABELS "range;omaha;plo5;plo6;ppt" TIMEOUT 60)
add_poker_test(test_plo_suit_shapes)
set_tests_properties(test_plo_suit_shapes PROPERTIES LABELS "range;omaha;plo5;plo6;suits;iss236" TIMEOUT 120)
add_poker_test(test_plo_mixed_ranges)
set_tests_properties(test_plo_mixed_ranges PROPERTIES LABELS "solver;solver-v3;range;preflop;omaha;plo5;plo6;mixed" TIMEOUT 120)
add_poker_test(test_preflop_postflop_root)
set_tests_properties(test_preflop_postflop_root PROPERTIES LABELS "solver;solver-v3;lane-b;postflop;flop;holdem;tree" TIMEOUT 60)
add_poker_test(test_preflop_river_exact_br)
set_tests_properties(test_preflop_river_exact_br PROPERTIES LABELS "solver;solver-v3;lane-b;postflop;river;holdem;tree;exact-br;iss579" TIMEOUT 60)
add_poker_test(test_preflop_monker_multiway)
set_tests_properties(test_preflop_monker_multiway PROPERTIES LABELS "solver;solver-v3;lane-b;preflop;holdem;multiway;monker;tree;iss273" TIMEOUT 60)
add_poker_test(test_pe_runout_report)
set_tests_properties(test_pe_runout_report PROPERTIES LABELS "solver;solver-v3;runout;holdem" TIMEOUT 30)

add_poker_test(test_outcome_mccfr)
set_tests_properties(test_outcome_mccfr PROPERTIES LABELS "solver;solver-v3;out01;mccfr" TIMEOUT 120)
add_poker_test(test_evaluator_port)
set_tests_properties(test_evaluator_port PROPERTIES LABELS "solver;solver-v3;gpu02")
add_poker_test(test_backend_parity)
set_tests_properties(test_backend_parity PROPERTIES LABELS "solver;solver-v3;par04" SKIP_RETURN_CODE 77)
add_poker_test(test_monker_tree)
set_tests_properties(test_monker_tree PROPERTIES LABELS "solver;solver-v3;monker;mkr01")
add_poker_test(test_monker_layout)
set_tests_properties(test_monker_layout PROPERTIES LABELS "solver;solver-v3;monker;holdem;plo5;plo6;mkr02")

if(TARGET pe-vector-sim)
    add_test(NAME pe_vector_sim_holdem
        COMMAND $<TARGET_FILE:pe-vector-sim>
            --game holdem
            --board "2c 7d Th Js Qc"
            --range0 AsKs
            --range1 9c8c)
    set_tests_properties(pe_vector_sim_holdem PROPERTIES LABELS "solver;cli;vector;holdem")
    add_test(NAME pe_vector_sim_plo5
        COMMAND $<TARGET_FILE:pe-vector-sim>
            --game plo5
            --board "2c 7d Th Js Qc"
            --range0 AsKsQd3c3d
            --range1 9c8d5c6c7c)
    set_tests_properties(pe_vector_sim_plo5 PROPERTIES LABELS "solver;cli;vector;plo5")
    add_test(NAME pe_vector_sim_plo6
        COMMAND $<TARGET_FILE:pe-vector-sim>
            --game plo6
            --board "2c 7d Th Js Qc"
            --range0 AsKsQd3c3d2d
            --range1 9c8d5c6c7c8c)
    set_tests_properties(pe_vector_sim_plo6 PROPERTIES LABELS "solver;cli;vector;plo6")
endif()
if(TARGET pe-plo4-lane-a)
    # Issue #284: the lane A driver must solve through the v3 preset and label
    # the measurement as the exact vector-lane best response.
    add_test(NAME pe_plo4_lane_a_cli
        COMMAND $<TARGET_FILE:pe-plo4-lane-a>
            --combos 32
            --iterations 2
            --exploitability-interval 2
            --dcfr-schedule hs30)
    set_tests_properties(pe_plo4_lane_a_cli PROPERTIES
        LABELS "solver;cli;plo4;river;lane-a;dcfr;iss284"
        PASS_REGULAR_EXPRESSION "\"br_mode\":\"exact\".*\"guarantee\":\"nash\""
        TIMEOUT 120)
    # Issue #284: the driver must report checkpoint history and its timing
    # decomposition, not only the final measurement.
    add_test(NAME pe_plo4_lane_a_checkpoints
        COMMAND $<TARGET_FILE:pe-plo4-lane-a>
            --combos 32
            --iterations 20
            --exploitability-interval 5
            --target-mbb 1000)
    set_tests_properties(pe_plo4_lane_a_checkpoints PROPERTIES
        LABELS "solver;cli;plo4;river;lane-a;dcfr;iss284"
        PASS_REGULAR_EXPRESSION "\"timing\":\\{.*\"checkpoints\":\\[\\{.*\"solve_seconds\".*\"br_seconds\""
        TIMEOUT 120)
    find_package(Python3 COMPONENTS Interpreter QUIET)
    if(Python3_Interpreter_FOUND)
        add_test(NAME pe_plo4_lane_a_preflight
            COMMAND Python3::Interpreter
                ${CMAKE_SOURCE_DIR}/tests/test_plo4_lane_preflight.py
                $<TARGET_FILE:pe-plo4-lane-a>)
        set_tests_properties(pe_plo4_lane_a_preflight PROPERTIES
            LABELS "solver;cli;plo4;river;preflight;iss784"
            TIMEOUT 120)
        # Issue #284: fixed and hs30 must produce different measurements.
        add_test(NAME pe_plo4_lane_a_schedules
            COMMAND Python3::Interpreter
                ${CMAKE_SOURCE_DIR}/benchmarks/solver/check_lane_a_schedules.py
                --solver $<TARGET_FILE:pe-plo4-lane-a>)
        set_tests_properties(pe_plo4_lane_a_schedules PROPERTIES
            LABELS "solver;cli;plo4;river;lane-a;dcfr;iss284"
            TIMEOUT 120)
    endif()
endif()
if(TARGET pe-plo4-certify)
    find_package(Python3 COMPONENTS Interpreter QUIET)
    if(Python3_Interpreter_FOUND)
        # Issue #629: the multi-size weighted tree must solve through lane A
        # and emit its canonical manifest.
        add_test(NAME pe_plo4_lane_a_multi_size_tree
            COMMAND Python3::Interpreter
                ${CMAKE_SOURCE_DIR}/benchmarks/solver/check_lane_a_multi_size.py
                --solver $<TARGET_FILE:pe-plo4-lane-a>)
        set_tests_properties(pe_plo4_lane_a_multi_size_tree PROPERTIES
            LABELS "solver;cli;plo4;river;lane-a;tree;ranges;iss629"
            TIMEOUT 120)
    endif()
    # Issue #632: certify frozen profiles and reject incompatible inputs.
    if(Python3_Interpreter_FOUND)
        add_test(NAME pe_plo4_tree_certification_cli
            COMMAND Python3::Interpreter
                ${CMAKE_SOURCE_DIR}/benchmarks/solver/check_plo4_tree_certification.py
                --certify $<TARGET_FILE:pe-plo4-certify>
                --lane-a $<TARGET_FILE:pe-plo4-lane-a>
                --repo ${CMAKE_SOURCE_DIR})
        set_tests_properties(pe_plo4_tree_certification_cli PROPERTIES
            LABELS "solver;cli;plo4;river;certification;tree;profile;iss632"
            TIMEOUT 120)
    endif()
    # Issue #628: scalar and selected SIMD profiles must agree and be
    # independently certified; unsupported forced ISAs fail before solving.
    if(Python3_Interpreter_FOUND AND TARGET pe-plo4-lane-a AND
       TARGET mpf_run_with_metrics)
        add_test(NAME pe_plo4_compute_simd_parity
            COMMAND Python3::Interpreter
                ${CMAKE_SOURCE_DIR}/benchmarks/solver/check_compute_simd.py
                --lane-a $<TARGET_FILE:pe-plo4-lane-a>
                --certify $<TARGET_FILE:pe-plo4-certify>
                --mpf $<TARGET_FILE:mpf_run_with_metrics>
                --repo ${CMAKE_SOURCE_DIR})
        set_tests_properties(pe_plo4_compute_simd_parity PROPERTIES
            LABELS "solver;cli;plo4;river;certification;simd;iss628"
            TIMEOUT 120)
    endif()
    # Issue #627: CPU-only contract tests for the cross-backend matrix cover
    # unsupported devices, forced fallback, parity failure and missed targets;
    # noisy timings stay outside blocking CI.
    if(Python3_Interpreter_FOUND AND TARGET pe-plo4-lane-a)
        add_test(NAME pe_plo4_cross_backend_matrix_contract
            COMMAND Python3::Interpreter
                ${CMAKE_SOURCE_DIR}/benchmarks/solver/test_plo4_cross_backend_matrix.py)
        set_tests_properties(pe_plo4_cross_backend_matrix_contract PROPERTIES
            LABELS "solver;plo4;river;matrix;contract;iss627"
            TIMEOUT 60)
        add_test(NAME pe_plo4_cross_backend_matrix_cli
            COMMAND Python3::Interpreter
                ${CMAKE_SOURCE_DIR}/benchmarks/solver/check_plo4_cross_backend_matrix.py
                --lane-a $<TARGET_FILE:pe-plo4-lane-a>
                --certify $<TARGET_FILE:pe-plo4-certify>
                --repo ${CMAKE_SOURCE_DIR})
        set_tests_properties(pe_plo4_cross_backend_matrix_cli PROPERTIES
            LABELS "solver;cli;plo4;river;matrix;iss627"
            TIMEOUT 120)
    endif()
    # Issue #631: Metal CFR+/DCFR fused updates and frozen policies must pass
    # the CPU parity, explicit-refusal and memory-accounting contract checks.
    if(Python3_Interpreter_FOUND AND TARGET pe-metal-cfr-bench)
        add_test(NAME pe_metal_cfr_parity
            COMMAND Python3::Interpreter
                ${CMAKE_SOURCE_DIR}/benchmarks/solver/bench_metal_cfr.py
                --bench $<TARGET_FILE:pe-metal-cfr-bench>
                --check)
        set_tests_properties(pe_metal_cfr_parity PROPERTIES
            LABELS "solver;cli;metal;gpu;iss631"
            SKIP_RETURN_CODE 77
            TIMEOUT 180)
    endif()
    # Issue #633: cached PLO4 compatible-mass index must pass the mass budget,
    # zero-support/stale-reach guards, frozen-strategy BR and lane A parity.
    if(Python3_Interpreter_FOUND AND TARGET pe-plo4-lane-a AND
       TARGET pe-plo4-mass-bench)
        add_test(NAME pe_plo4_blocker_mass_parity
            COMMAND Python3::Interpreter
                ${CMAKE_SOURCE_DIR}/benchmarks/solver/plo4_blocker_mass_probe.py
                --bench $<TARGET_FILE:pe-plo4-mass-bench>
                --solver $<TARGET_FILE:pe-plo4-lane-a>
                --certify $<TARGET_FILE:pe-plo4-certify>
                --check)
        set_tests_properties(pe_plo4_blocker_mass_parity PROPERTIES
            LABELS "solver;cli;plo4;river;mass;blocker;iss633"
            TIMEOUT 120)
    endif()
    # Issue #283: the CLI must emit a certified exact certificate for the
    # deterministic ranges and strategy it generates itself.
    add_test(NAME pe_plo4_certify_cli
        COMMAND $<TARGET_FILE:pe-plo4-certify>
            --combos 32
            --strategy mixed)
    set_tests_properties(pe_plo4_certify_cli PROPERTIES
        LABELS "solver;cli;plo4;river;certification;iss283"
        PASS_REGULAR_EXPRESSION "\"verdict\": \"certified\""
        FAIL_REGULAR_EXPRESSION "\"reason\": \"not_converged\""
        TIMEOUT 120)
    # Issue #283: the certified example in the guide must stay the real CLI
    # output, so documentation cannot drift from the tool.  Floating-point
    # fields are compared with a tolerance since the showdown kernel sums in a
    # platform-dependent order.
    find_package(Python3 COMPONENTS Interpreter QUIET)
    if(Python3_Interpreter_FOUND)
        add_test(NAME plo4_certify_docs_example
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/plo4_certify_docs_example.py
                $<TARGET_FILE:pe-plo4-certify>
                ${CMAKE_CURRENT_SOURCE_DIR}/../docs/cfr/guides/plo4_river_certification.md)
        set_tests_properties(plo4_certify_docs_example PROPERTIES
            LABELS "solver;cli;plo4;river;certification;docs;iss283"
            TIMEOUT 120)
        # Issue #283, full-combo tranche: the certificate must cover the whole
        # C(47,4) = 178,365-combo river range, not only a prefix of it. The
        # run takes seconds unsanitized; instrumented trees are quarantined
        # like the other full-range case.
        add_test(NAME plo4_certify_full_range
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/plo4_certify_full_range.py
                $<TARGET_FILE:pe-plo4-certify>)
        set_tests_properties(plo4_certify_full_range PROPERTIES
            LABELS "solver;cli;plo4;river;certification;full-range;iss283;sanitizer-skip;slow"
            TIMEOUT 300)
    else()
        message(STATUS
            "Skipping plo4_certify_docs_example: Python 3 interpreter not found")
    endif()
endif()
if(POKER_EVAL_WITH_ZLIB)
    add_poker_test(test_monker_mkr)
    target_link_libraries(test_monker_mkr PRIVATE ZLIB::ZLIB)
    set_tests_properties(test_monker_mkr PROPERTIES LABELS "solver;solver-v3;monker;mkr04;mkr05")
endif()
add_poker_test(test_monker_filters)
set_tests_properties(test_monker_filters PROPERTIES LABELS "solver;solver-v3;monker;mkr06")
add_poker_test(test_range_ppt)
set_tests_properties(test_range_ppt PROPERTIES LABELS "solver;solver-v3;monker;mkr07")
add_poker_test(test_pe_storage_ids)
add_poker_test(test_pe_traversal_vector)
add_poker_test(test_multistreet_lock_vector)
add_poker_test(test_vector_weighted_priors)
add_poker_test(test_vector_public_card_reaches)
add_poker_test(test_plo4_public_card_reaches)
add_poker_test(test_plo4_blocked_flop_lock)
add_poker_test(test_plo4_weighted_native_full)
add_poker_test(test_plo4_weighted_native_solve)
set_tests_properties(test_plo4_weighted_native_solve PROPERTIES
    LABELS "solver;solver-v3;plo4;node-lock;iss789" TIMEOUT 180)
set_tests_properties(test_plo4_weighted_native_full PROPERTIES
    LABELS "solver;solver-v3;plo4;node-lock;iss789" TIMEOUT 180)
add_test(NAME test_plo4_weighted_native_response COMMAND test_plo4_weighted_native_full --response-check)
set_tests_properties(test_plo4_weighted_native_response PROPERTIES
    LABELS "solver;solver-v3;plo4;node-lock;iss789" TIMEOUT 180)
add_test(NAME test_plo4_weighted_native_lifecycle COMMAND test_plo4_weighted_native_full --lifecycle)
add_test(NAME test_plo4_weighted_native_combo_legality COMMAND test_plo4_weighted_native_full --combo-legality)
add_test(NAME test_plo4_weighted_native_river_raise COMMAND test_plo4_weighted_native_full --river-raise-smoke)
add_test(NAME test_plo4_weighted_native_all_street_raises COMMAND test_plo4_weighted_native_full --all-street-raise-smoke)
set_tests_properties(test_plo4_weighted_native_all_street_raises PROPERTIES
    LABELS "solver;solver-v3;plo4;node-lock;iss789" TIMEOUT 120)
set_tests_properties(test_plo4_weighted_native_river_raise PROPERTIES
    LABELS "solver;solver-v3;plo4;node-lock;iss789" TIMEOUT 120)
set_tests_properties(test_plo4_weighted_native_combo_legality PROPERTIES
    LABELS "solver;solver-v3;plo4;node-lock;iss789" TIMEOUT 120)
set_tests_properties(test_plo4_weighted_native_lifecycle PROPERTIES
    LABELS "solver;solver-v3;plo4;node-lock;iss789" TIMEOUT 180)
add_test(NAME test_plo4_blocked_flop_solve COMMAND test_plo4_blocked_flop_lock --solve)
set_tests_properties(test_plo4_blocked_flop_solve PROPERTIES LABELS "solver;solver-v3;plo4;node-lock;iss789" TIMEOUT 180)
find_package(Python3 COMPONENTS Interpreter QUIET)
if(Python3_Interpreter_FOUND)
    add_test(NAME test_plo4_weighted_recorded_evidence
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/test_plo4_weighted_evidence.py")
    set_tests_properties(test_plo4_weighted_recorded_evidence PROPERTIES
        LABELS "solver;solver-v3;plo4;node-lock;iss789" TIMEOUT 30)
    add_test(NAME test_plo4_weighted_raised_compare
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/test_plo4_weighted_raised_compare.py"
                "$<TARGET_FILE:test_plo4_weighted_native_full>")
    set_tests_properties(test_plo4_weighted_raised_compare PROPERTIES
        LABELS "solver;solver-v3;plo4;node-lock;iss789" TIMEOUT 300)
    add_test(NAME test_plo4_weighted_native_oracle
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/plo4_weighted_native_oracle.py"
                --check "${CMAKE_CURRENT_SOURCE_DIR}/plo4_weighted_native_expected.h")
    set_tests_properties(test_plo4_weighted_native_oracle PROPERTIES LABELS "solver;plo4;iss789")
    add_test(NAME test_plo4_blocked_oracle
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/plo4_blocked_oracle.py"
                --check "${CMAKE_CURRENT_SOURCE_DIR}/plo4_blocked_oracle_values.h")
    set_tests_properties(test_plo4_blocked_oracle PROPERTIES LABELS "solver;plo4;iss789")
endif()
add_poker_test(test_plo4_multistreet_vector)
add_poker_test(test_plo4_multistreet_solve)
add_poker_test(test_plo4_multistreet_abc)
add_poker_test(test_plo4_river_raise_native)
add_test(NAME test_plo4_native_betting_legality
    COMMAND test_plo4_river_raise_native --betting-legality)
set_tests_properties(test_plo4_native_betting_legality PROPERTIES
    LABELS "solver;plo4;betting;iss789" TIMEOUT 30)
add_poker_test(test_vector_combo_wide)
add_poker_test(test_pe_vector_cfr)
add_poker_test(test_pe_storage_port)
add_poker_test(test_pe_estimate)
add_poker_test(test_river_preflight)
set_tests_properties(test_river_preflight PROPERTIES LABELS "solver;memory")
find_package(Python3 COMPONENTS Interpreter QUIET)
if(Python3_Interpreter_FOUND)
    add_test(NAME bench_cuda_frozen_plo4_campaign
        COMMAND Python3::Interpreter ${CMAKE_SOURCE_DIR}/tests/test_bench_cuda_frozen_plo4.py)
    set_tests_properties(bench_cuda_frozen_plo4_campaign PROPERTIES
        LABELS "solver;cuda;benchmark" TIMEOUT 60)
    add_test(NAME plo4_frozen_oracle
        COMMAND Python3::Interpreter ${CMAKE_SOURCE_DIR}/tests/test_plo4_frozen_oracle.py)
    set_tests_properties(plo4_frozen_oracle PROPERTIES
        LABELS "solver;cuda;benchmark" TIMEOUT 60)
endif()
if(TARGET pe-river-preflight)
    find_package(Python3 COMPONENTS Interpreter QUIET)
    if(Python3_Interpreter_FOUND)
        add_test(NAME pe_river_preflight_cli
            COMMAND Python3::Interpreter
                ${CMAKE_SOURCE_DIR}/tests/test_river_preflight_cli.py
                $<TARGET_FILE:pe-river-preflight>)
        set_tests_properties(pe_river_preflight_cli PROPERTIES
            LABELS "solver;cli;memory;preflight;iss784" TIMEOUT 120)
    endif()
endif()
add_poker_test(test_pe_solver_cluster)
add_poker_test(test_pe_range)
add_poker_test(test_mpf_ranges)
add_poker_test(test_pe_vector)
add_poker_test(test_pe_blockers)
add_poker_test(test_pe_showdown_plo4_scale)
# A full river range on both sides (178,365 x 178,365) plus its 16 MiB subset
# table: correct under instrumentation, but far slower, and the ASan shadow and
# quarantine dwarf the RSS growth the test asserts on. Quarantined like the
# other slow sanitizer cases; it keeps running in the unsanitized suite.
set_tests_properties(test_pe_showdown_plo4_scale PROPERTIES
    LABELS "solver;solver-v3;perf;sanitizer-skip" TIMEOUT 120)
add_poker_test(test_pe_showdown)
add_poker_test(test_pe_showdown_delta)
set_tests_properties(test_pe_showdown_delta PROPERTIES
    LABELS "solver;solver-v3;delta;oracle")
add_poker_test(test_pe_holdem_river_ranges)
add_poker_test(test_plo4_river_oracle)
add_poker_test(test_plo4_turn_oracle)
add_poker_test(test_omaha_river_hoisted)
# Kept in the sanitizer lane on purpose: its 2,000-combo cases fill the subset
# table to half its capacity, the deepest probe any test builds under
# instrumentation, and the whole file stays a few seconds instrumented.
add_poker_test(test_wide_sweep)
add_poker_test(test_wide_blockers)
set_tests_properties(test_wide_blockers PROPERTIES
    LABELS "solver;solver-v3;omaha;blockers;oracle" TIMEOUT 120)
# Property-based differential fuzzing of the same entry point. Fixed seed,
# bounded duration; runs in the sanitizer lane so a shape nobody thought of
# still has to agree with the oracle under instrumentation.
add_poker_test(test_wide_sweep_fuzz --duration 5)
set_tests_properties(test_wide_sweep_fuzz PROPERTIES
    TIMEOUT 60
    LABELS "solver;solver-v3;sweep;fuzz")
add_poker_test(test_plo4_certification)
add_poker_test(test_plo4_mass_index)
add_poker_test(test_plo4_river_tree)
add_poker_test(test_plo4_tree_certification)
add_poker_test(test_plo4_flop_call_ev)
add_poker_test(test_pe_holdem_round)
add_poker_test(test_pe_variant)
add_poker_test(test_pe_variant_terminal)
add_poker_test(test_pe_combinations)
add_poker_test(test_mpf_flop_chance)
add_poker_test(test_monker_classes)
if(POKER_EVAL_WITH_ZLIB)
    add_poker_test(test_monker_strategy)
    target_link_libraries(test_monker_strategy PRIVATE ZLIB::ZLIB)
    set_tests_properties(test_monker_strategy PROPERTIES LABELS "solver;monker;strategy" TIMEOUT 300)

    # Optional real-file differential harness: the helper decodes a caller's
    # pair and the Python test compares it with PreflopAdvisor.  No private
    # file is in the repository; the test skips (exit 77) when the env vars
    # naming the pair and the PreflopAdvisor checkout are absent.
    find_package(Python3 COMPONENTS Interpreter QUIET)
    if(Python3_Interpreter_FOUND)
        add_executable(test_monker_differential_dump monker_differential_dump.c)
        target_include_directories(test_monker_differential_dump PRIVATE
            ${CMAKE_SOURCE_DIR}/include
            ${CMAKE_SOURCE_DIR}/include/inlines
            ${CMAKE_BINARY_DIR}/include
        )
        if(CMAKE_C_COMPILER_ID STREQUAL "GNU")
            target_compile_options(test_monker_differential_dump PRIVATE
                -Wno-stack-usage -Wno-error)
        elseif(CMAKE_C_COMPILER_ID MATCHES "Clang")
            target_compile_options(test_monker_differential_dump PRIVATE
                -Wno-error)
        endif()
        if(TARGET poker_eval_modular)
            target_link_libraries(test_monker_differential_dump PRIVATE poker_eval_modular)
        elseif(TARGET poker-eval)
            target_link_libraries(test_monker_differential_dump PRIVATE poker-eval)
        else()
            target_link_libraries(test_monker_differential_dump PRIVATE poker_equity poker-eval-range poker_core poker_distributions poker_utils poker_games)
        endif()
        target_link_libraries(test_monker_differential_dump PRIVATE ZLIB::ZLIB)
        if(NOT APPLE)
            target_link_libraries(test_monker_differential_dump PRIVATE m)
        endif()
        set_target_properties(test_monker_differential_dump PROPERTIES
            RUNTIME_OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR})
        add_test(NAME pe_monker_preflop_advisor_differential
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/test_monker_preflop_advisor_diff.py
                --dump-tool $<TARGET_FILE:test_monker_differential_dump>)
        set_tests_properties(pe_monker_preflop_advisor_differential PROPERTIES
            LABELS "solver;monker;differential;optional"
            SKIP_RETURN_CODE 77
            TIMEOUT 300)
    endif()
endif()
add_poker_test(test_pe_monker_key)
add_poker_test(test_mpf_infoset_privacy)
set_tests_properties(test_pe_combinations PROPERTIES LABELS "solver;solver-v3;chn02")
set_tests_properties(test_mpf_flop_chance PROPERTIES LABELS "engine;cfr;multiway;chance;chn02" TIMEOUT 300)
set_tests_properties(test_monker_classes PROPERTIES LABELS "solver;monker;classes" TIMEOUT 300)
set_tests_properties(test_pe_monker_key PROPERTIES LABELS "solver;solver-v3;monker;key" TIMEOUT 30)
set_tests_properties(test_mpf_infoset_privacy PROPERTIES LABELS "engine;cfr;multiway;infoset;inf01")
set_tests_properties(test_pe_blockers PROPERTIES LABELS "solver;solver-v3;rng05")
set_tests_properties(test_pe_vector PROPERTIES LABELS "solver;solver-v3;rng04")
set_tests_properties(test_mpf_ranges PROPERTIES LABELS "engine;cfr;multiway;ranges;rng02" TIMEOUT 120)
set_tests_properties(test_pe_range PROPERTIES LABELS "solver;solver-v3;rng01")
set_tests_properties(test_pe_estimate PROPERTIES LABELS "solver;solver-v3;sto05" TIMEOUT 120)
set_tests_properties(test_pe_storage_port PROPERTIES LABELS "solver;solver-v3;sto03")
set_tests_properties(test_pe_storage_ids PROPERTIES LABELS "solver;solver-v3;sto01" TIMEOUT 120)
set_tests_properties(test_pe_showdown PROPERTIES LABELS "solver;solver-v3;vec06")
set_tests_properties(test_pe_holdem_river_ranges PROPERTIES LABELS "solver;solver-v3;vec10")
set_tests_properties(test_plo4_river_oracle PROPERTIES LABELS "solver;solver-v3;plo4;river;oracle;showdown;iss280" TIMEOUT 120)
set_tests_properties(test_plo4_certification PROPERTIES LABELS "solver;solver-v3;plo4;river;certification;iss283" TIMEOUT 120)
set_tests_properties(test_plo4_mass_index PROPERTIES LABELS "solver;solver-v3;plo4;river;mass;iss633" TIMEOUT 120)
set_tests_properties(test_plo4_river_tree PROPERTIES LABELS "solver;solver-v3;plo4;river;tree;ranges;iss629" TIMEOUT 120)
set_tests_properties(test_plo4_flop_call_ev PROPERTIES LABELS "solver;solver-v3;plo4;flop;call-ev;oracle;iss659" TIMEOUT 120)
set_tests_properties(test_plo4_tree_certification PROPERTIES LABELS "solver;solver-v3;plo4;river;certification;tree;profile;oracle;iss632" TIMEOUT 120)
set_tests_properties(test_plo4_turn_oracle PROPERTIES LABELS "solver;solver-v3;plo4;turn;chance;oracle;iss285" TIMEOUT 120)
set_tests_properties(test_omaha_river_hoisted PROPERTIES LABELS "solver;solver-v3;omaha;river;hoisted;hilo;iss332;issue558" TIMEOUT 120)
set_tests_properties(test_wide_sweep PROPERTIES LABELS "solver;solver-v3;omaha;blockers;sweep;iss332" TIMEOUT 120)
find_package(Python3 COMPONENTS Interpreter QUIET)
if(Python3_Interpreter_FOUND AND TARGET pe-omaha-turn-bench)
    # Issue #332: the four-card turn at 512 combos is the one reference
    # configuration the sweep's missing tail moved, so it is locked end to end
    # through the turn terminal rather than only at the sweep's API.
    add_test(NAME plo4_turn_tail_fingerprint
        COMMAND Python3::Interpreter
            ${CMAKE_CURRENT_SOURCE_DIR}/plo4_turn_tail_fingerprint.py
            $<TARGET_FILE:pe-omaha-turn-bench>)
    set_tests_properties(plo4_turn_tail_fingerprint PROPERTIES
        LABELS "solver;cli;plo4;turn;sweep;iss332" TIMEOUT 120)
endif()
set_tests_properties(test_pe_traversal_vector PROPERTIES LABELS "solver;solver-v3;vec02")
set_tests_properties(test_multistreet_lock_vector PROPERTIES LABELS "solver;solver-v3;node-lock;iss789")
set_tests_properties(test_vector_weighted_priors PROPERTIES LABELS "solver;solver-v3;node-lock;iss789")
set_tests_properties(test_vector_public_card_reaches PROPERTIES LABELS "solver;solver-v3;node-lock;iss789")
set_tests_properties(test_plo4_public_card_reaches PROPERTIES LABELS "solver;solver-v3;plo4;node-lock;iss789")
set_tests_properties(test_plo4_blocked_flop_lock PROPERTIES LABELS "solver;solver-v3;plo4;node-lock;iss789")
set_tests_properties(test_plo4_multistreet_vector PROPERTIES LABELS "solver;solver-v3;plo4;node-lock;iss789")
set_tests_properties(test_plo4_multistreet_solve PROPERTIES LABELS "solver;solver-v3;plo4;node-lock;iss789" TIMEOUT 180)
set_tests_properties(test_plo4_multistreet_abc PROPERTIES LABELS "solver;solver-v3;plo4;node-lock;iss789" TIMEOUT 180)
set_tests_properties(test_plo4_river_raise_native PROPERTIES LABELS "solver;solver-v3;plo4;node-lock;iss789" TIMEOUT 180)
if(Python3_Interpreter_FOUND)
    add_test(NAME test_multistreet_exhaustive_control
        COMMAND ${CMAKE_COMMAND} -E env
            "PE_789_CONTROL_NATIVE=$<TARGET_FILE:test_multistreet_lock_vector>"
            "${Python3_EXECUTABLE}" -m unittest tests.test_multistreet_exhaustive_control)
    set_tests_properties(test_multistreet_exhaustive_control PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}"
        LABELS "solver;node-lock;iss789" TIMEOUT 180)
    add_test(NAME test_plo4_native_report
        COMMAND ${CMAKE_COMMAND} -E env
            "PE_789_NATIVE=$<TARGET_FILE:test_plo4_multistreet_abc>"
            "${Python3_EXECUTABLE}" -m unittest tests.test_plo4_native_report)
    set_tests_properties(test_plo4_native_report PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}"
        LABELS "solver;plo4;node-lock;iss789" TIMEOUT 180)
endif()
set_tests_properties(test_vector_combo_wide PROPERTIES LABELS "solver;solver-v3;vec02;combo-width" TIMEOUT 120)
set_tests_properties(test_pe_vector_cfr PROPERTIES LABELS "solver;solver-v3;vec03;vec08")

add_poker_test(test_ismcts_poker)
set_tests_properties(test_ismcts_poker PROPERTIES LABELS "engine;ismcts;solver")
add_poker_test(test_ismcts_pool_cap)
set_tests_properties(test_ismcts_pool_cap PROPERTIES LABELS "engine;ismcts;solver;bug11")
add_poker_test(test_ismcts_pool_leak)
set_tests_properties(test_ismcts_pool_leak PROPERTIES LABELS "engine;ismcts;solver;bug09")
add_poker_test(test_ismcts_children_leak)
set_tests_properties(test_ismcts_children_leak PROPERTIES LABELS "engine;ismcts;solver;bug10")

if(TARGET multiway_equity_cli)
    add_test(NAME multiway_equity_cli_basic
        COMMAND $<TARGET_FILE:multiway_equity_cli>
            --range AA
            --range KK
            --range QQ
            --invested 120,80,60
            --method mc
            --iterations 5000)
    set_tests_properties(multiway_equity_cli_basic PROPERTIES
        LABELS "equity;cli"
        TIMEOUT 180
        PASS_REGULAR_EXPRESSION "#1")
    set_property(TEST multiway_equity_cli_basic APPEND PROPERTY LABELS "fast")
endif()

if(TARGET bench_cfr_holdem_multi)
    add_test(NAME bench_cfr_holdem_multi_smoke
        COMMAND $<TARGET_FILE:bench_cfr_holdem_multi>
            --players 3
            --iters 1
            --street river
            --board AhKs7d2c5s
            --bet-sizes 1.5
            --progress 0)
    set_tests_properties(bench_cfr_holdem_multi_smoke PROPERTIES
        LABELS "engine;cfr;multiway"
        TIMEOUT 120)
    set_property(TEST bench_cfr_holdem_multi_smoke APPEND PROPERTY LABELS "fast")

    add_test(NAME bench_cfr_holdem_multi_plo4_smoke
        COMMAND $<TARGET_FILE:bench_cfr_holdem_multi>
            --game plo4
            --players 3
            --iters 1
            --street river
            --board AhKs7d2c5s
            --seed 42
            --progress 0)
    set_tests_properties(bench_cfr_holdem_multi_plo4_smoke PROPERTIES
        LABELS "engine;cfr;multiway"
        TIMEOUT 120)
    set_property(TEST bench_cfr_holdem_multi_plo4_smoke APPEND PROPERTY LABELS "fast")
endif()

# Copy regression corpus into build tree for runtime
file(COPY ${CMAKE_CURRENT_SOURCE_DIR}/data/canonical_regression.txt
     DESTINATION ${CMAKE_CURRENT_BINARY_DIR}/data)

# The only benchmark in this directory that is built. It is not a ctest case:
# it runs for minutes, and the CI jobs that want it call the target.
# The old BENCHMARK_TESTS list and the foreach over the undefined BENCH_TESTS
# are gone: six of the seven files they named were not on disk, and nothing
# read either list, so they claimed a build that did not exist.
if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/benchmark_plo_preflop.c")
    add_executable(benchmark_plo_preflop benchmark_plo_preflop.c)

    target_include_directories(benchmark_plo_preflop PRIVATE
        ${CMAKE_BINARY_DIR}/include
        ${CMAKE_SOURCE_DIR}/include)

    if(TARGET poker_eval_modular)
        target_link_libraries(benchmark_plo_preflop PRIVATE poker_eval_modular)
    elseif(TARGET poker-eval)
        target_link_libraries(benchmark_plo_preflop PRIVATE poker-eval)
    else()
        target_link_libraries(benchmark_plo_preflop PRIVATE poker-eval-static)
    endif()

    target_link_libraries(benchmark_plo_preflop PRIVATE m)

    if(OpenMP_FOUND)
        target_link_libraries(benchmark_plo_preflop PRIVATE OpenMP::OpenMP_C)
    endif()

    set_target_properties(benchmark_plo_preflop PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/benchmarks)
endif()

# GPU tests (if GPU support is enabled)
if(BUILD_GPU AND TARGET poker_gpu)
    option(POKER_FORCE_GPU_TESTS "Force GPU tests even if hardware detection fails" OFF)
    set(GPU_HARDWARE_AVAILABLE FALSE)
    if(EXISTS "${CMAKE_SOURCE_DIR}/cmake/DetectGPU.cmake")
        include(${CMAKE_SOURCE_DIR}/cmake/DetectGPU.cmake)
        detect_gpu_hardware(GPU_HARDWARE_AVAILABLE)
    endif()
    if(POKER_FORCE_GPU_TESTS)
        set(GPU_HARDWARE_AVAILABLE TRUE)
    endif()
    if(GPU_HARDWARE_AVAILABLE)
        message(STATUS "GPU hardware detected - enabling GPU tests")
    else()
        message(STATUS "No GPU hardware detected - GPU tests will be skipped")
    endif()

    set(GPU_SKIP_RETURN_CODE 77)

    add_poker_test(test_gpu_acceleration)
    target_link_libraries(test_gpu_acceleration PRIVATE poker_gpu)
    target_compile_definitions(test_gpu_acceleration PRIVATE HAVE_CUDA)

    set_tests_properties(test_gpu_acceleration PROPERTIES
        SKIP_RETURN_CODE ${GPU_SKIP_RETURN_CODE})
    set_property(TEST test_gpu_acceleration APPEND PROPERTY LABELS "gpu;optional")
    if(NOT GPU_HARDWARE_AVAILABLE)
        set_tests_properties(test_gpu_acceleration PROPERTIES DISABLED ON)
    endif()

    add_poker_test(test_gpu_cfr_converter)
    target_link_libraries(test_gpu_cfr_converter PRIVATE poker_gpu)
    set_tests_properties(test_gpu_cfr_converter PROPERTIES
        LABELS "gpu;cfr"
        SKIP_RETURN_CODE ${GPU_SKIP_RETURN_CODE})
    set_property(TEST test_gpu_cfr_converter APPEND PROPERTY LABELS "optional")
    if(NOT GPU_HARDWARE_AVAILABLE)
        set_tests_properties(test_gpu_cfr_converter PROPERTIES DISABLED ON)
    endif()

    # GPU multi-game tests (requires CUDA, uses gpu_eval_init_game)
    if(TARGET poker_cuda)
        add_poker_test(test_gpu_omaha)
        target_link_libraries(test_gpu_omaha PRIVATE poker_gpu)
        target_compile_definitions(test_gpu_omaha PRIVATE HAVE_CUDA)
        set_tests_properties(test_gpu_omaha PROPERTIES
            LABELS "gpu;multi-game;omaha"
            SKIP_RETURN_CODE ${GPU_SKIP_RETURN_CODE})
        set_property(TEST test_gpu_omaha APPEND PROPERTY LABELS "optional")
        if(NOT GPU_HARDWARE_AVAILABLE)
            set_tests_properties(test_gpu_omaha PROPERTIES DISABLED ON)
        endif()
        add_custom_target(run_gpu_multi_game_validation
            COMMAND ${CMAKE_SOURCE_DIR}/scripts/run_gpu_multigame_validation.sh
            WORKING_DIRECTORY ${CMAKE_SOURCE_DIR})
        add_dependencies(run_gpu_multi_game_validation test_gpu_omaha)

        # CPU/GPU backend parity harness for Hold'em, Hold'em Hi/Lo and Omaha.
        add_poker_test(test_cpu_gpu_backend_parity)
        target_link_libraries(test_cpu_gpu_backend_parity PRIVATE poker_gpu)
        target_compile_definitions(test_cpu_gpu_backend_parity PRIVATE HAVE_CUDA)
        set_tests_properties(test_cpu_gpu_backend_parity PROPERTIES
            LABELS "gpu;parity"
            SKIP_RETURN_CODE ${GPU_SKIP_RETURN_CODE})
        if(NOT GPU_HARDWARE_AVAILABLE)
            set_tests_properties(test_cpu_gpu_backend_parity PROPERTIES DISABLED ON)
        endif()

        # Equity comparison framework (CPU/SIMD/GPU)
        add_poker_test(test_equity_comparison_framework)
        target_link_libraries(test_equity_comparison_framework PRIVATE poker_gpu)
        target_compile_definitions(test_equity_comparison_framework PRIVATE HAVE_CUDA)
        if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
            target_compile_options(test_equity_comparison_framework PRIVATE -Wno-switch-enum)
        endif()
        set_tests_properties(test_equity_comparison_framework PROPERTIES
            LABELS "gpu;equity;comparison"
            SKIP_RETURN_CODE ${GPU_SKIP_RETURN_CODE})
        set_property(TEST test_equity_comparison_framework APPEND PROPERTY LABELS "optional")
        if(NOT GPU_HARDWARE_AVAILABLE)
            set_tests_properties(test_equity_comparison_framework PROPERTIES DISABLED ON)
        endif()
    else()
        message(STATUS "CUDA target not built - skipping test_gpu_omaha and test_equity_comparison_framework (require CUDA-specific functions)")
    endif()

    # OpenCL multi-game validation test (CPU vs OpenCL)
    if(TARGET poker_opencl)
        add_poker_test(test_opencl_equity_counters)
        target_link_libraries(test_opencl_equity_counters PRIVATE poker_gpu)
        set_tests_properties(test_opencl_equity_counters PROPERTIES
            LABELS "gpu;opencl;optional" TIMEOUT 180 SKIP_RETURN_CODE 77
            WORKING_DIRECTORY ${CMAKE_SOURCE_DIR})
        add_poker_test(test_opencl_vs_cpu)
        target_link_libraries(test_opencl_vs_cpu PRIVATE poker_gpu)
        target_compile_definitions(test_opencl_vs_cpu PRIVATE HAVE_OPENCL)
        target_include_directories(test_opencl_vs_cpu PRIVATE ${CMAKE_SOURCE_DIR}/src/gpu)
        set_tests_properties(test_opencl_vs_cpu PROPERTIES
            LABELS "gpu;opencl;validation"
            TIMEOUT 180
            SKIP_RETURN_CODE ${GPU_SKIP_RETURN_CODE})
        set_property(TEST test_opencl_vs_cpu APPEND PROPERTY LABELS "optional")
        if(NOT GPU_HARDWARE_AVAILABLE)
            set_tests_properties(test_opencl_vs_cpu PROPERTIES DISABLED ON)
        endif()
        message(STATUS "OpenCL backend available - adding test_opencl_vs_cpu validation test")

        # Regression test for BUG-13 (OpenCL hilo eval overflow/alloc guards)
        add_poker_test(test_gpu_opencl_alloc_guards)
        target_link_libraries(test_gpu_opencl_alloc_guards PRIVATE poker_gpu)
        target_compile_definitions(test_gpu_opencl_alloc_guards PRIVATE HAVE_OPENCL)
        target_include_directories(test_gpu_opencl_alloc_guards PRIVATE ${CMAKE_SOURCE_DIR}/src/gpu)
        set_tests_properties(test_gpu_opencl_alloc_guards PROPERTIES
            LABELS "gpu;opencl"
            TIMEOUT 180
            SKIP_RETURN_CODE ${GPU_SKIP_RETURN_CODE})
        set_property(TEST test_gpu_opencl_alloc_guards APPEND PROPERTY LABELS "optional")
        if(NOT GPU_HARDWARE_AVAILABLE)
            set_tests_properties(test_gpu_opencl_alloc_guards PROPERTIES DISABLED ON)
        endif()
        message(STATUS "OpenCL backend available - adding test_gpu_opencl_alloc_guards regression test")
    endif()

    # GPU multi-game batch evaluation tests (Stud/Razz/HiLo/Omaha8)
    add_unity_test(test_gpu_multigame test_gpu_multigame.c)
    target_link_libraries(test_gpu_multigame PRIVATE poker_gpu)
    target_include_directories(test_gpu_multigame PRIVATE ${CMAKE_SOURCE_DIR}/src/gpu)
    set_tests_properties(test_gpu_multigame PROPERTIES
        LABELS "gpu;multigame;phase5"
        TIMEOUT 120
        SKIP_RETURN_CODE ${GPU_SKIP_RETURN_CODE})
    set_property(TEST test_gpu_multigame APPEND PROPERTY LABELS "optional")
    if(NOT GPU_HARDWARE_AVAILABLE)
        set_tests_properties(test_gpu_multigame PROPERTIES DISABLED ON)
    endif()

    # GPU-CFR OpenCL backend test
    if(TARGET poker_gpu_cfr_opencl)
        add_executable(test_gpu_cfr_opencl test_gpu_cfr_opencl.c)
        target_include_directories(test_gpu_cfr_opencl PRIVATE
            ${CMAKE_CURRENT_SOURCE_DIR}/unity/src
            ${CMAKE_SOURCE_DIR}/include
            ${CMAKE_SOURCE_DIR}/src/gpu
        )
        target_link_libraries(test_gpu_cfr_opencl PRIVATE
            unity
            poker_gpu_cfr_opencl
            poker_gpu_cfr_base
            poker_core
        )
        target_compile_definitions(test_gpu_cfr_opencl PRIVATE HAVE_OPENCL)
        add_test(NAME test_gpu_cfr_opencl COMMAND test_gpu_cfr_opencl)
        set_tests_properties(test_gpu_cfr_opencl PROPERTIES
            LABELS "gpu;opencl;cfr"
            TIMEOUT 120
            SKIP_RETURN_CODE ${GPU_SKIP_RETURN_CODE})
        set_property(TEST test_gpu_cfr_opencl APPEND PROPERTY LABELS "optional")
        if(NOT GPU_HARDWARE_AVAILABLE)
            set_tests_properties(test_gpu_cfr_opencl PROPERTIES DISABLED ON)
        endif()
        message(STATUS "GPU-CFR OpenCL backend available - adding test_gpu_cfr_opencl")
    endif()
    add_executable(test_ofc_gpu_basic test_ofc_gpu_basic.c)
    # Disable stack-usage warnings for GPU tests (large test arrays) - GCC only
    if(CMAKE_C_COMPILER_ID STREQUAL "GNU")
        set_source_files_properties(test_ofc_gpu_basic.c PROPERTIES
            COMPILE_FLAGS "-Wno-stack-usage")
    endif()
    target_link_libraries(test_ofc_gpu_basic
        poker_eval_modular
        poker_gpu
        poker_ofc_gpu
        ${CMAKE_THREAD_LIBS_INIT}
    )
    add_test(NAME OFC_GPU_Basic COMMAND test_ofc_gpu_basic)
    set_tests_properties(OFC_GPU_Basic PROPERTIES
        SKIP_RETURN_CODE ${GPU_SKIP_RETURN_CODE})
    set_property(TEST OFC_GPU_Basic APPEND PROPERTY LABELS "gpu;ofc;optional")
    if(NOT GPU_HARDWARE_AVAILABLE)
        set_tests_properties(OFC_GPU_Basic PROPERTIES DISABLED ON)
    endif()

    # Comprehensive GPU test suite
    add_executable(test_ofc_gpu_comprehensive test_ofc_gpu_comprehensive.c)
    # Disable stack-usage and stringop warnings for GPU tests (large test arrays) - GCC only
    if(CMAKE_C_COMPILER_ID STREQUAL "GNU")
        set_source_files_properties(test_ofc_gpu_comprehensive.c PROPERTIES
            COMPILE_FLAGS "-Wno-stack-usage -Wno-stringop-truncation")
    endif()
    target_link_libraries(test_ofc_gpu_comprehensive
        poker_eval_modular
        poker_gpu
        poker_ofc_gpu
        ${CMAKE_THREAD_LIBS_INIT}
    )
    if(NOT APPLE)
        target_link_libraries(test_ofc_gpu_comprehensive m)
    endif()
    add_test(NAME OFC_GPU_Comprehensive COMMAND test_ofc_gpu_comprehensive)
    set_tests_properties(OFC_GPU_Comprehensive PROPERTIES
        LABELS "gpu;ofc;comprehensive"
        TIMEOUT 300
        SKIP_RETURN_CODE ${GPU_SKIP_RETURN_CODE})
    set_property(TEST OFC_GPU_Comprehensive APPEND PROPERTY LABELS "optional")
    if(NOT GPU_HARDWARE_AVAILABLE)
        set_tests_properties(OFC_GPU_Comprehensive PROPERTIES DISABLED ON)
    endif()
endif()

# Special test executables that might need different handling
if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/poker_wrapper.c")
    add_executable(test_poker_wrapper poker_wrapper.c)

    # Add include directories
    target_include_directories(test_poker_wrapper PRIVATE
        ${CMAKE_BINARY_DIR}/include
        ${CMAKE_SOURCE_DIR}/include)

    if(TARGET poker_eval_modular)
        target_link_libraries(test_poker_wrapper PRIVATE poker_eval_modular)
    elseif(TARGET poker-eval)
        target_link_libraries(test_poker_wrapper PRIVATE poker-eval)
    else()
        target_link_libraries(test_poker_wrapper PRIVATE poker-eval-static)
    endif()
    add_test(NAME test_poker_wrapper COMMAND test_poker_wrapper)
endif()

# Bounded *_toString_n variants
add_executable(test_handval_tostring_bounds test_handval_tostring_bounds.c)
target_include_directories(test_handval_tostring_bounds PRIVATE
    ${CMAKE_BINARY_DIR}/include
    ${CMAKE_SOURCE_DIR}/include)
if(TARGET poker_eval_modular)
    target_link_libraries(test_handval_tostring_bounds PRIVATE poker_eval_modular)
else()
    target_link_libraries(test_handval_tostring_bounds PRIVATE poker_games poker_core)
endif()
add_test(NAME test_handval_tostring_bounds COMMAND test_handval_tostring_bounds)

# Custom test targets
add_custom_target(test-quick
    COMMAND ${CMAKE_CTEST_COMMAND} -R "test_card|test_deck|test_hand_evaluation" --output-on-failure
    COMMENT "Running quick tests..."
)

add_custom_target(test-all
    COMMAND ${CMAKE_CTEST_COMMAND} --output-on-failure
    COMMENT "Running all tests..."
)

add_custom_target(test-verbose
    COMMAND ${CMAKE_CTEST_COMMAND} -V
    COMMENT "Running all tests with verbose output..."
)

# Memory check target (if valgrind is available)
find_program(VALGRIND_EXECUTABLE valgrind)
if(VALGRIND_EXECUTABLE)
    add_custom_target(test-memcheck
        COMMAND ${CMAKE_CTEST_COMMAND} -T memcheck
        COMMENT "Running tests with memory checking..."
    )
endif()

# Test scripts
configure_file(
    ${CMAKE_CURRENT_SOURCE_DIR}/run.in
    ${CMAKE_CURRENT_BINARY_DIR}/run_tests.sh
    @ONLY
)

# Make test scripts executable
if(CMAKE_VERSION VERSION_GREATER_EQUAL "3.19")
    file(CHMOD ${CMAKE_CURRENT_BINARY_DIR}/run_tests.sh
        PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE GROUP_READ GROUP_EXECUTE WORLD_READ WORLD_EXECUTE
    )
else()
    execute_process(COMMAND chmod +x ${CMAKE_CURRENT_BINARY_DIR}/run_tests.sh ERROR_QUIET)
endif()

# Copy any test data files
file(GLOB TEST_DATA_FILES "${CMAKE_CURRENT_SOURCE_DIR}/*.txt" "${CMAKE_CURRENT_SOURCE_DIR}/*.dat")
foreach(data_file ${TEST_DATA_FILES})
    configure_file(${data_file} ${CMAKE_CURRENT_BINARY_DIR} COPYONLY)
endforeach()

# Add deterministic benchmarking test
add_executable(test_deterministic_benchmarks
    test_deterministic_benchmarks.c
)
target_include_directories(test_deterministic_benchmarks PRIVATE
    ${CMAKE_SOURCE_DIR}/include
    ${CMAKE_CURRENT_SOURCE_DIR}
    unity/src
)
target_link_libraries(test_deterministic_benchmarks PRIVATE unity)
target_compile_definitions(test_deterministic_benchmarks PRIVATE UNITY_INCLUDE_DOUBLE)
if(POKER_EVAL_WITH_OPENMP)
    target_link_libraries(test_deterministic_benchmarks PRIVATE OpenMP::OpenMP_C)
endif()
if(UNIX)
    target_link_libraries(test_deterministic_benchmarks PRIVATE m)
endif()

add_test(NAME test_deterministic_benchmarks COMMAND test_deterministic_benchmarks)

# Add Phase 3 integration test
add_executable(test_phase3_integration
    test_phase3_integration.c
)
target_include_directories(test_phase3_integration PRIVATE
    ${CMAKE_SOURCE_DIR}/include
    ${CMAKE_CURRENT_SOURCE_DIR}
    unity/src
)
target_link_libraries(test_phase3_integration PRIVATE unity)
target_compile_definitions(test_phase3_integration PRIVATE UNITY_INCLUDE_DOUBLE)
if(TARGET poker_eval_modular)
    target_link_libraries(test_phase3_integration PRIVATE poker_eval_modular)
elseif(TARGET poker-eval)
    target_link_libraries(test_phase3_integration PRIVATE poker-eval)
else()
    target_link_libraries(test_phase3_integration PRIVATE poker-eval-static)
endif()
if(UNIX)
    target_link_libraries(test_phase3_integration PRIVATE m)
endif()

add_test(NAME test_phase3_integration COMMAND test_phase3_integration)


# Add performance regression test
add_executable(test_performance_regression
    test_performance_regression.c
)
target_include_directories(test_performance_regression PRIVATE
    ${CMAKE_SOURCE_DIR}/include
    ${CMAKE_CURRENT_SOURCE_DIR}
    unity/src
)
target_link_libraries(test_performance_regression PRIVATE unity)
target_compile_definitions(test_performance_regression PRIVATE UNITY_INCLUDE_DOUBLE)
if(TARGET poker_eval_modular)
    target_link_libraries(test_performance_regression PRIVATE poker_eval_modular)
elseif(TARGET poker-eval)
    target_link_libraries(test_performance_regression PRIVATE poker-eval)
else()
    target_link_libraries(test_performance_regression PRIVATE poker-eval-static)
endif()
if(UNIX)
    target_link_libraries(test_performance_regression PRIVATE m)
endif()

add_test(NAME test_performance_regression COMMAND test_performance_regression)

# Add modern/legacy compatibility test
add_executable(test_modern_legacy_compatibility
    test_modern_legacy_compatibility.c
)
target_include_directories(test_modern_legacy_compatibility PRIVATE
    ${CMAKE_SOURCE_DIR}/include
    ${CMAKE_CURRENT_SOURCE_DIR}
    unity/src
)
target_link_libraries(test_modern_legacy_compatibility PRIVATE unity)
target_compile_definitions(test_modern_legacy_compatibility PRIVATE UNITY_INCLUDE_DOUBLE)
if(TARGET poker_eval_modular)
    target_link_libraries(test_modern_legacy_compatibility PRIVATE poker_eval_modular)
elseif(TARGET poker-eval)
    target_link_libraries(test_modern_legacy_compatibility PRIVATE poker-eval)
else()
    target_link_libraries(test_modern_legacy_compatibility PRIVATE poker-eval-static)
endif()
if(UNIX)
    target_link_libraries(test_modern_legacy_compatibility PRIVATE m)
endif()

add_test(NAME test_modern_legacy_compatibility COMMAND test_modern_legacy_compatibility)

# Add modern equity API test (only meaningful when experimental API is enabled)
if(POKER_EVAL_EXPERIMENTAL)
    add_executable(test_modern_equity
        test_modern_equity.c
    )
    target_include_directories(test_modern_equity PRIVATE
        ${CMAKE_SOURCE_DIR}/include
        ${CMAKE_CURRENT_SOURCE_DIR}
    )
    if(TARGET poker_eval_modular)
        target_link_libraries(test_modern_equity PRIVATE poker_eval_modular)
    elseif(TARGET poker-eval)
        target_link_libraries(test_modern_equity PRIVATE poker-eval)
    else()
        target_link_libraries(test_modern_equity PRIVATE poker-eval-static)
    endif()
    if(UNIX)
        target_link_libraries(test_modern_equity PRIVATE m)
    endif()

    add_test(NAME test_modern_equity COMMAND test_modern_equity)
endif()

# Create a summary of test results
add_custom_target(test-summary
    COMMAND ${CMAKE_COMMAND} -E echo "Running test summary..."
    COMMAND ${CMAKE_CTEST_COMMAND} --output-on-failure | grep -E "Test|tests passed"
    COMMENT "Generating test summary..."
)
add_poker_test(test_canonicalize_extensions)
set_tests_properties(test_canonicalize_extensions PROPERTIES LABELS "core;canonicalize")

add_poker_test(test_plo6_integration)
add_poker_test(test_plo5_integration)
add_unity_test(test_flop_equity_full test_flop_equity_full.c)
add_unity_test(test_flop_equity test_flop_equity.c)

# Section 5.5: Economics tests
add_unity_test(test_tournament test_tournament.c)
set_tests_properties(test_tournament PROPERTIES LABELS "economics;tournament")
add_unity_test(test_rake_extended test_rake_extended.c)
set_tests_properties(test_rake_extended PROPERTIES LABELS "economics;rake")
add_poker_test(test_bankroll)
set_tests_properties(test_bankroll PROPERTIES LABELS "economics;bankroll;issue169")

# Phase 4 Range Equity Tests
add_poker_test(test_range_equity)
if(OpenMP_FOUND)
    set_tests_properties(test_range_equity PROPERTIES LABELS "equity;phase4" TIMEOUT 180)
endif()

# Phase 1: New Range Parser Tests
add_poker_test(test_pe_range_holdem)
add_poker_test(test_range_bayesian)
set_tests_properties(test_range_bayesian PROPERTIES LABELS "range;bayesian;issue167")
set_tests_properties(test_pe_range_holdem PROPERTIES LABELS "range;phase1")

# Phase 2: Range Ops Tests
add_poker_test(test_pe_range_ops)
set_tests_properties(test_pe_range_ops PROPERTIES LABELS "range;phase2")

# Phase 3: Equity Engine Tests
add_poker_test(test_pe_equity_engine)
set_tests_properties(test_pe_equity_engine PROPERTIES LABELS "equity;phase3")

# Phase 4: Stud Range Parser Tests
set_tests_properties(test_stud_range_parser PROPERTIES LABELS "range;stud;phase4")

# Phase 4: Integration Tests (range + equity cross-game)
set_tests_properties(test_range_integration PROPERTIES LABELS "range;equity;integration;phase4" TIMEOUT 180)

# Phase 5: Code Coverage Tests
add_unity_test(test_enumerate_multigame test_enumerate_multigame.c)
add_unity_test(test_short_deck_profiles_oracle test_short_deck_profiles_oracle.c)
add_test(NAME test_short_deck_exhaustive_seven COMMAND test_short_deck_profiles_oracle)
set_tests_properties(test_short_deck_exhaustive_seven PROPERTIES
    ENVIRONMENT "PE_SHORTDECK_EXHAUSTIVE_SEVEN=1"
    LABELS "equity;oracle;short-deck" TIMEOUT 900)
set_tests_properties(test_enumerate_multigame PROPERTIES
    LABELS "equity;coverage;phase5" TIMEOUT 120)

add_unity_test(test_enumerate_dispatch test_enumerate_dispatch.c)
add_poker_test(test_missing_game_variants)
set_tests_properties(test_enumerate_dispatch PROPERTIES
    LABELS "equity;coverage;phase5" TIMEOUT 60)

add_unity_test(test_range_equity_multigame test_range_equity_multigame.c)
set_tests_properties(test_range_equity_multigame PROPERTIES
    LABELS "equity;coverage;phase5" TIMEOUT 180)

add_unity_test(test_pe_equity_coverage test_pe_equity_coverage.c)
set_tests_properties(test_pe_equity_coverage PROPERTIES
    LABELS "equity;coverage;phase5" TIMEOUT 120)

add_unity_test(test_distributions_coverage test_distributions_coverage.c)
set_tests_properties(test_distributions_coverage PROPERTIES
    LABELS "range;coverage;phase5" TIMEOUT 60)

add_unity_test(test_pokenum_integration test_pokenum_integration.c)
set_tests_properties(test_pokenum_integration PROPERTIES
    LABELS "equity;integration;coverage;phase5" TIMEOUT 120)

# pokenum must print joker hands as typed, with the joker as "Xx": twice a mask
# conversion made it print (and evaluate) cards that were never entered.
if(TARGET pokenum)
    find_package(Python3 COMPONENTS Interpreter QUIET)
    if(Python3_Interpreter_FOUND)
        add_test(NAME pokenum_joker_display
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/pokenum_joker_display.py
                $<TARGET_FILE:pokenum>)
        set_tests_properties(pokenum_joker_display PROPERTIES
            LABELS "equity;integration;joker;pokenum" TIMEOUT 60)
    endif()
endif()

add_unity_test(test_enumerate_edge_cases test_enumerate_edge_cases.c)
set_tests_properties(test_enumerate_edge_cases PROPERTIES
    LABELS "enumerate;coverage;phase5" TIMEOUT 120)

# Fusion equity deals future hole cards and evaluates Omaha Hi (issue #295).
add_poker_test(test_fusion_equity)
set_tests_properties(test_fusion_equity PROPERTIES
    LABELS "equity;games;fusion" TIMEOUT 120)

add_unity_test(test_range_equity_coverage test_range_equity_coverage.c)
set_tests_properties(test_range_equity_coverage PROPERTIES
    LABELS "equity;coverage;phase5" TIMEOUT 120)

# Ensure tests have a writable temp dir to avoid OpenMP /tmp warnings in sandboxed runs.
get_property(_pe_all_tests DIRECTORY PROPERTY TESTS)
foreach(_pe_test ${_pe_all_tests})
    set_property(TEST ${_pe_test} APPEND PROPERTY ENVIRONMENT "TMPDIR=${PE_TEST_TMPDIR}")
    set_property(TEST ${_pe_test} APPEND PROPERTY ENVIRONMENT "OMP_TMPDIR=${PE_TEST_TMPDIR}")
    set_property(TEST ${_pe_test} APPEND PROPERTY ENVIRONMENT "KMP_TMPDIR=${PE_TEST_TMPDIR}")
endforeach()

# These tests are correct but too slow under ASan/UBSan instrumentation to
# finish inside the sanitizer job's per-test timeout (INFRA-01 #97 follow-up).
# They remain in the normal (unsanitized) suite; the sanitizer workflow filters
# them out of the main pass with -LE sanitizer-skip. The weekly quarantine
# job runs them separately with a longer timeout.
foreach(_slow_san_test
        test_montecarlo_convergence_unity
        test_omaha_range_parser
        test_cfr_chance_nodes
        test_mpf_stack_index
        # PLO4 full-range comparisons exceed the main sanitizer timeouts.
        test_plo4_weighted_raised_compare
        test_plo4_river_raise_native)
    if(TARGET ${_slow_san_test} OR TEST ${_slow_san_test})
        set_property(TEST ${_slow_san_test} APPEND PROPERTY LABELS "sanitizer-skip")
    endif()
endforeach()

# ============================================================================
# ISSUE-09 (#165): Analytical Game Benchmark Suite & External Oracles
# Solver qualification layer. Tests live in tests/game_theory/ and exercise
# the CFR core against Chen & Ankenman closed-form equilibria, an independent
# brute-force tree enumeration oracle, and a self-contained sequence-form LP
# (Gambit-style) exact solver.
# ============================================================================
function(add_game_theory_test test_name source_file)
    if(NOT EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/game_theory/${source_file}")
        message(STATUS "Skipping ${test_name}: game_theory/${source_file} not found")
        return()
    endif()
    add_executable(${test_name} game_theory/${source_file} game_theory/analytical_oracles.c)
    if(CMAKE_C_COMPILER_ID STREQUAL "GNU")
        target_compile_options(${test_name} PRIVATE -Wno-error -Wno-stack-usage)
    elseif(CMAKE_C_COMPILER_ID MATCHES "Clang")
        target_compile_options(${test_name} PRIVATE -Wno-error)
    endif()
    target_include_directories(${test_name} PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR}/game_theory
        ${CMAKE_SOURCE_DIR}/include
        ${CMAKE_SOURCE_DIR}/include/inlines
        ${CMAKE_BINARY_DIR}/include
    )
    if(TARGET poker_eval_modular)
        target_link_libraries(${test_name} PRIVATE poker_eval_modular)
    elseif(TARGET poker-eval)
        target_link_libraries(${test_name} PRIVATE poker-eval)
    else()
        target_link_libraries(${test_name} PRIVATE poker-eval-static)
    endif()
    if(NOT APPLE)
        target_link_libraries(${test_name} PRIVATE m)
    endif()
    set_target_properties(${test_name} PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR})
    add_test(NAME ${test_name} COMMAND ${test_name})
    set_tests_properties(${test_name} PROPERTIES
        TIMEOUT 180
        LABELS "engine;cfr;game_theory;feat09"
        ENVIRONMENT "MALLOC_CHECK_=3")
    if(TEST ${test_name})
        set_property(TEST ${test_name} APPEND PROPERTY LABELS "sanitizer-skip")
    endif()
endfunction()

add_game_theory_test(test_akq_game          test_akq_game.c)
# About 65 s on the 3-4 vCPU arm64 runners, which makes it the floor of a pull
# request suite once the two heaviest cases are gone; the Linux legs still run it
# on every pull request, and pushes and the nightly keep it on arm64 too.
if(TEST test_akq_game)
    set_property(TEST test_akq_game APPEND PROPERTY LABELS "slow")
endif()
add_game_theory_test(test_kuhn_openspiel    test_kuhn_openspiel.c)
add_game_theory_test(test_kuhn_multiway_openspiel
                     test_kuhn_multiway_openspiel.c)
add_game_theory_test(test_leduc_openspiel   test_leduc_openspiel.c)
add_game_theory_test(test_vector_vs_scalar  test_vector_vs_scalar.c)
add_game_theory_test(test_best_response_ii  test_best_response_ii.c)
add_game_theory_test(test_solver_cross_algorithm_oracle
                     test_solver_cross_algorithm_oracle.c)
add_game_theory_test(test_wop_vad_exhaustive_games
                     test_wop_vad_exhaustive_games.c)
if(TEST test_wop_vad_exhaustive_games)
    target_compile_definitions(test_wop_vad_exhaustive_games PRIVATE
        PE_EXHAUSTIVE_TRAINING_ONLY)
    set_tests_properties(test_wop_vad_exhaustive_games PROPERTIES
        # This exhaustive research matrix is useful in the normal suite but
        # exceeds the sanitizer job timeout under ASan/UBSan instrumentation.
        # Keep its correctness coverage unsanitized; the focused solver tests
        # remain in the sanitizer suite.
        LABELS "solver;solver-v3;game_theory;research-341;sanitizer-skip"
        TIMEOUT 180)
endif()
add_game_theory_test(test_wop_vad_heldout_games
                     test_wop_vad_heldout_games.c)
if(TEST test_wop_vad_heldout_games)
    set_tests_properties(test_wop_vad_heldout_games PROPERTIES
        # Same research-341 sanitizer-skip rationale as the training matrix.
        LABELS "solver;solver-v3;game_theory;research-341;sanitizer-skip"
        # Held-out work exceeded 180s on the macOS Intel full-suite runner;
        # align with the native job's 300s per-test limit.
        TIMEOUT 300)
endif()
add_game_theory_test(test_weighted_poker_br_oracles
                     test_weighted_poker_br_oracles.c)
add_game_theory_test(test_external_br_exact test_external_br_exact.c)
add_game_theory_test(test_sampled_solver_br_oracle
                     test_sampled_solver_br_oracle.c)
add_game_theory_test(test_best_response_ii_multiway
                     test_best_response_ii_multiway.c)
add_game_theory_test(test_best_response_ii_leduc
                     test_best_response_ii_leduc.c)
add_game_theory_test(test_cfr_plus test_cfr_plus.c)
if(TEST test_cfr_plus)
    set_tests_properties(test_cfr_plus PROPERTIES
        LABELS "solver;solver-v3;game_theory;alg01"
        TIMEOUT 180)
endif()
add_game_theory_test(test_cfr_dcfr test_cfr_dcfr.c)
if(TEST test_cfr_dcfr)
    set_tests_properties(test_cfr_dcfr PROPERTIES
        LABELS "solver;solver-v3;game_theory;alg03"
        TIMEOUT 180)
endif()
add_game_theory_test(test_gambit_exact_lp   test_gambit_exact_lp.c)
add_game_theory_test(test_extended_analytical_games
                     test_extended_analytical_games.c)

# ISSUE-12 (#168): Best-Response & Exploitability engine audit. Validates
# cfr_best_response_value/cfr_exploitability (and the multiway variants)
# against independent recursive oracles, deliberately exploitable policies,
# and an exact Gambit-LP perfect-information equilibrium (e ~ 0).
add_game_theory_test(test_best_response_exploitability
                     test_best_response_exploitability.c)
if(TEST test_best_response_exploitability)
    set_tests_properties(test_best_response_exploitability PROPERTIES
        LABELS "engine;cfr;game_theory;feat09;feat12"
        TIMEOUT 300)
endif()

if(TEST test_vector_vs_scalar)
    set_tests_properties(test_vector_vs_scalar PROPERTIES
        LABELS "solver;solver-v3;game_theory;vec09"
        TIMEOUT 180)
endif()

if(TEST test_best_response_ii)
    set_tests_properties(test_best_response_ii PROPERTIES
        LABELS "solver;solver-v3;game_theory;br02"
        TIMEOUT 180)
endif()
if(TEST test_best_response_ii_multiway)
    set_tests_properties(test_best_response_ii_multiway PROPERTIES
        LABELS "solver;solver-v3;game_theory;br02"
        TIMEOUT 180)
endif()
if(TEST test_best_response_ii_leduc)
    set_tests_properties(test_best_response_ii_leduc PROPERTIES
        LABELS "solver;solver-v3;game_theory;br02"
        TIMEOUT 180)
endif()

add_poker_test(test_hand_history_parse)
if(TARGET test_hand_history_parse)
    set_tests_properties(test_hand_history_parse PROPERTIES LABELS "product;import")
endif()

add_poker_test(test_pe_sol_format)

if(TARGET pe-solution-report)
    find_package(Python3 COMPONENTS Interpreter QUIET)
    if(Python3_Interpreter_FOUND)
        set(PE_SOLUTION_REPORT_TEST_ARGS
            --tool $<TARGET_FILE:pe-solution-report>
            --monker-archive-supported ${POKER_EVAL_WITH_ZLIB})
        if(TARGET poker-eval-trainer)
            list(APPEND PE_SOLUTION_REPORT_TEST_ARGS
                --trainer $<TARGET_FILE:poker-eval-trainer>)
        endif()
        add_test(NAME pe_solution_report_semantic_actions
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/test_pe_solution_report.py
                ${PE_SOLUTION_REPORT_TEST_ARGS})
        set_tests_properties(pe_solution_report_semantic_actions PROPERTIES
            LABELS "analysis;issue455;solution-report")
        add_test(NAME pe_strategy_knowledge_contracts
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/test_strategy_knowledge.py)
        set_tests_properties(pe_strategy_knowledge_contracts PROPERTIES
            LABELS "research;strategy;issue455;issue556"
            WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
            TIMEOUT 60)
        add_test(NAME pe_strategy_analysis_eligibility_examples
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/test_strategy_analysis_eligibility.py)
        set_tests_properties(pe_strategy_analysis_eligibility_examples PROPERTIES
            LABELS "analysis;strategy;issue455"
            WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
            TIMEOUT 30)
        add_test(NAME pe_strategy_conditional_mass_examples
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/test_strategy_conditional_mass.py)
        set_tests_properties(pe_strategy_conditional_mass_examples PROPERTIES
            LABELS "analysis;strategy;issue455"
            WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
            TIMEOUT 30)
        if(TARGET pe-strategy-rules AND TARGET pe-population-root-rows AND
           TARGET pe-population-observed-rows)
            add_test(NAME pe_solution_report_to_strategy_knowledge
                COMMAND Python3::Interpreter
                    ${CMAKE_CURRENT_SOURCE_DIR}/test_strategy_knowledge_pipeline.py
                    --solution-report $<TARGET_FILE:pe-solution-report>
                    --rules-tool $<TARGET_FILE:pe-strategy-rules>
                    --population-evaluator $<TARGET_FILE:pe-population-root-rows>
                    --frequency-evaluator $<TARGET_FILE:pe-population-observed-rows>
                    --repo-root ${PROJECT_SOURCE_DIR})
            set_tests_properties(pe_solution_report_to_strategy_knowledge PROPERTIES
                LABELS "research;analysis;issue455;issue556;issue558"
                WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
                TIMEOUT 90)
        endif()
    endif()
endif()
if(TARGET test_pe_sol_format)
    set_tests_properties(test_pe_sol_format PROPERTIES LABELS "product;import")
endif()

add_poker_test(test_pe_tree_json)
if(TARGET test_pe_tree_json)
    target_compile_definitions(test_pe_tree_json PRIVATE
        PE_TREE_JSON_SAMPLE="${CMAKE_SOURCE_DIR}/examples/heads_up_river/tree.json")
    set_tests_properties(test_pe_tree_json PROPERTIES LABELS "product;import")
endif()

add_poker_test(test_pe_tree_layout)
if(TARGET test_pe_tree_layout)
    set_tests_properties(test_pe_tree_layout PROPERTIES LABELS "product;import")
endif()

if(TARGET pe-hand-history-import)
    add_test(NAME pe_hand_history_import_smoke
        COMMAND pe-hand-history-import
            --input ${CMAKE_SOURCE_DIR}/tests/fixtures/sample_pokerstars_hand.txt
            --format json
            --output ${CMAKE_BINARY_DIR}/pe-hand-history-smoke.json)
    set_tests_properties(pe_hand_history_import_smoke PROPERTIES LABELS "product;import")

    # Content-level regressions for the importer. ctest passes
    # PASS_REGULAR_EXPRESSION when ANY listed pattern matches, so each check
    # gets its own test. The tool writes JSON to stdout when --output is
    # omitted. The fixture amounts are multi-digit on purpose: the old parser
    # read "bets $10" as 0 and "raises $12 to $37" as 7.
    add_test(NAME pe_hand_history_import_multi_digit_amount
        COMMAND pe-hand-history-import
            --input ${CMAKE_SOURCE_DIR}/tests/fixtures/sample_pokerstars_hand.txt
            --format json)
    set_tests_properties(pe_hand_history_import_multi_digit_amount PROPERTIES
        LABELS "product;import"
        PASS_REGULAR_EXPRESSION "\"amount\":37\\.00")

    add_test(NAME pe_hand_history_import_clean_hand_id
        COMMAND pe-hand-history-import
            --input ${CMAKE_SOURCE_DIR}/tests/fixtures/sample_pokerstars_hand.txt
            --format json)
    set_tests_properties(pe_hand_history_import_clean_hand_id PROPERTIES
        LABELS "product;import"
        PASS_REGULAR_EXPRESSION "\"hand_id\":\"987654321\"")

    add_test(NAME pe_hand_history_import_clean_player_names
        COMMAND pe-hand-history-import
            --input ${CMAKE_SOURCE_DIR}/tests/fixtures/sample_pokerstars_hand.txt
            --format json)
    set_tests_properties(pe_hand_history_import_clean_player_names PROPERTIES
        LABELS "product;import"
        PASS_REGULAR_EXPRESSION "\"player\":\"Villain\"")
endif()

if(TARGET pe-preflop-tree)
    add_test(NAME pe_preflop_tree_smoke
        COMMAND pe-preflop-tree
            --players 2 --stack 100 --stack 100 --raises 2,4,8
            --range 0 "22+,AKs" --range 1 "random"
            --output ${CMAKE_BINARY_DIR}/pe-preflop-tree-smoke.json)
    set_tests_properties(pe_preflop_tree_smoke PROPERTIES LABELS "product;solver")
endif()

if(TARGET pe-preflop-tree AND TARGET mpf_run_with_metrics)
    # The generated tree is mpf_tree schema now: the solver must take it
    # directly, ranges included (player 1's profile is marked complete, and
    # no --range overrides it -- the tree drives its own ranges).
    add_test(NAME pe_preflop_tree_resolves_with_mpf
        COMMAND mpf_run_with_metrics
            --rules holdem
            --tree ${CMAKE_BINARY_DIR}/pe-preflop-tree-smoke.json
            --iterations 1)
    set_tests_properties(pe_preflop_tree_resolves_with_mpf PROPERTIES
        LABELS "product;solver;preflop"
        PASS_REGULAR_EXPRESSION "Finished 1 iterations"
        DEPENDS pe_preflop_tree_smoke
        TIMEOUT 120)
endif()

if(TARGET pe-preflop-tree)
    # Postflop roots: --street/--board pin the board into every snapshot, the
    # root starts from --pot with no blind posting, and the range pattern is
    # expanded with the board cards dead.
    add_test(NAME pe_preflop_tree_flop_smoke
        COMMAND pe-preflop-tree
            --players 2 --stack 96.5 --stack 96.5
            --street flop --board Ks9d4c --pot 7 --raises 7
            --range 0 "100%" --range 1 "AAxxx"
            --output ${CMAKE_BINARY_DIR}/pe-preflop-tree-flop-smoke.json)
    set_tests_properties(pe_preflop_tree_flop_smoke PROPERTIES LABELS "product;solver")
endif()

if(TARGET pe-preflop-tree AND TARGET mpf_run_with_metrics)
    # Omaha Hi/Lo 8-or-better (#237): a PLO5 flop root solved by the sampled
    # Lane B traversal. The flop carries three low ranks (7-4-2), so the low
    # half is live at every showdown and the split, not just the high, is
    # exercised. --game plo5 makes the tree's profiles five-card hands (the
    # generator defaults to Hold'em and would read AAxxx as AA).
    add_test(NAME pe_preflop_tree_hilo8_flop_smoke
        COMMAND pe-preflop-tree
            --game plo5
            --players 2 --stack 96.5 --stack 96.5
            --street flop --board 7d4c2s --pot 7 --raises 7
            --range 0 "100%" --range 1 "AAxxx"
            --output ${CMAKE_BINARY_DIR}/pe-preflop-tree-hilo8-flop-smoke.json)
    set_tests_properties(pe_preflop_tree_hilo8_flop_smoke PROPERTIES
        LABELS "product;solver;hilo")
    # The runner takes a tree's complete profiles but not its combo lists, so
    # player 1's range is passed explicitly; without it player 1 would be
    # dealt no hand at all. Player 0's "100%" profile is complete.
    add_test(NAME mpf_hilo8_sampled_flop_resolves
        COMMAND mpf_run_with_metrics
            --rules plo5-hilo8
            --tree ${CMAKE_BINARY_DIR}/pe-preflop-tree-hilo8-flop-smoke.json
            --range1 AAxxx
            --lane-b
            --iterations 200)
    set_tests_properties(mpf_hilo8_sampled_flop_resolves PROPERTIES
        LABELS "product;solver;lane-b;hilo"
        PASS_REGULAR_EXPRESSION "iterations=200 status=0"
        DEPENDS pe_preflop_tree_hilo8_flop_smoke
        TIMEOUT 120)
    # Hi/Lo is an Omaha payoff: the CLI must not read "holdem-hilo8" as
    # high-only Hold'em.
    add_test(NAME mpf_hilo8_rejects_holdem
        COMMAND mpf_run_with_metrics
            --rules holdem-hilo8
            --tree ${CMAKE_BINARY_DIR}/pe-preflop-tree-hilo8-flop-smoke.json
            --iterations 1)
    # Issue #256: adaptive-variance sampling on a PLO5 flop root whose turn
    # and river are dealt by chance, reporting its groups and terminal
    # evaluations.
    add_test(NAME mpf_adaptive_sampling_flop_smoke
        COMMAND mpf_run_with_metrics
            --rules plo5
            --tree ${CMAKE_BINARY_DIR}/pe-preflop-tree-hilo8-flop-smoke.json
            --range1 AAxxx
            --lane-b
            --iterations 40
            --sampling-policy adaptive-variance
            --adaptive-max-samples 4)
    # Issue #257: --br-* asks for a best response, which Lane B measures only
    # on its exploitability schedule; the tool schedules one at the end.
    add_test(NAME mpf_br_sampling_flop_smoke
        COMMAND mpf_run_with_metrics
            --rules plo5
            --tree ${CMAKE_BINARY_DIR}/pe-preflop-tree-hilo8-flop-smoke.json
            --range1 AAxxx
            --lane-b
            --iterations 40
            --br-max-samples 8)
    set_tests_properties(mpf_br_sampling_flop_smoke PROPERTIES
        LABELS "product;solver;lane-b;best-response"
        PASS_REGULAR_EXPRESSION "br_decisions decisions=[1-9][0-9]* samples=[1-9]"
        DEPENDS pe_preflop_tree_hilo8_flop_smoke
        TIMEOUT 120)
    # Issue #257: the settings only mean something on Lane B's sampled solver,
    # so the tool refuses them elsewhere instead of accepting and ignoring.
    add_test(NAME mpf_br_settings_need_lane_b
        COMMAND mpf_run_with_metrics
            --rules plo5
            --iterations 1
            --br-max-samples 8)
    set_tests_properties(mpf_br_settings_need_lane_b PROPERTIES
        LABELS "product;solver;lane-b;best-response"
        PASS_REGULAR_EXPRESSION "--br-\\* settings need --lane-b"
        TIMEOUT 60)
    # street-balanced would run as standard on this adapter (no street
    # tags), so the tool refuses it rather than mislabel the run.
    add_test(NAME mpf_rejects_street_balanced
        COMMAND mpf_run_with_metrics
            --rules plo5
            --tree ${CMAKE_BINARY_DIR}/pe-preflop-tree-hilo8-flop-smoke.json
            --lane-b
            --iterations 1
            --sampling-policy street-balanced)
    set_tests_properties(mpf_rejects_street_balanced PROPERTIES
        LABELS "product;solver;lane-b;sampling"
        PASS_REGULAR_EXPRESSION "street-balanced has no effect here"
        DEPENDS pe_preflop_tree_hilo8_flop_smoke
        TIMEOUT 60)
    set_tests_properties(mpf_adaptive_sampling_flop_smoke PROPERTIES
        LABELS "product;solver;lane-b;sampling"
        PASS_REGULAR_EXPRESSION "adaptive_stats group=chance-depth:1 .*sampling_totals policy=adaptive-variance terminal_evaluations=[1-9]"
        DEPENDS pe_preflop_tree_hilo8_flop_smoke
        TIMEOUT 120)
    set_tests_properties(mpf_hilo8_rejects_holdem PROPERTIES
        LABELS "product;solver;hilo"
        PASS_REGULAR_EXPRESSION "Unknown rules kind: holdem-hilo8"
        DEPENDS pe_preflop_tree_hilo8_flop_smoke
        TIMEOUT 60)
endif()

if(TARGET pe-preflop-tree AND TARGET mpf_run_with_metrics)
    # Same deal postflop: the tree's own street/board/profiles drive the spot,
    # so the solve needs no --board/--pot/--range of its own.
    #
    # The PLO5 flop root puts player 0 on a complete range, so one iteration
    # walks a large tree: measured at 201 s in a Debug build configured exactly
    # like the native CI job (-DENABLE_OPENMP=OFF -DENABLE_NATIVE_ARCH=OFF) on
    # a 10-core machine, against 71 s for the optimized build. The CI runners
    # are 3-4 vCPU and slower per core, and the previous 240 s budget was below
    # the real cost on all three jobs that ran it. 900 s leaves room for the
    # slower runners while keeping the job inside its 30-minute budget.
    add_test(NAME pe_preflop_tree_flop_resolves_with_mpf
        COMMAND mpf_run_with_metrics
            --rules plo5
            --tree ${CMAKE_BINARY_DIR}/pe-preflop-tree-flop-smoke.json
            --iterations 1)
    set_tests_properties(pe_preflop_tree_flop_resolves_with_mpf PROPERTIES
        LABELS "product;solver;preflop;slow"
        PASS_REGULAR_EXPRESSION "Finished 1 iterations"
        DEPENDS pe_preflop_tree_flop_smoke
        TIMEOUT 900)
    # Instrumented runs are far past any budget worth granting this one: it is
    # correct, just slow, so it is quarantined from the sanitizer job the same
    # way the tests listed at `_slow_san_test` are. It stays in the normal
    # (unsanitized) suite.
    set_property(TEST pe_preflop_tree_flop_resolves_with_mpf
                 APPEND PROPERTY LABELS "sanitizer-skip")
endif()

if(TARGET pe-preflop-solve)
    add_test(NAME pe_preflop_solve_smoke
        COMMAND pe-preflop-solve
            --game holdem
            --range0 AsAh
            --range1 KcKd
            --iterations 2
            --samples 8
            --raise 2.5
            --output ${CMAKE_BINARY_DIR}/pe-preflop-solve-smoke.json)
    set_tests_properties(pe_preflop_solve_smoke PROPERTIES
        LABELS "product;solver;lane-b;preflop"
        PASS_REGULAR_EXPRESSION "STRATEGY REPORT;HAND TABLE;frequencies"
        TIMEOUT 60)
    add_test(NAME pe_preflop_solve_memory_options
        COMMAND ${CMAKE_COMMAND}
            -DPE_SOLVE=$<TARGET_FILE:pe-preflop-solve>
            -P ${CMAKE_CURRENT_SOURCE_DIR}/check_pe_preflop_memory_options.cmake)
    set_tests_properties(pe_preflop_solve_memory_options PROPERTIES
        LABELS "product;solver;lane-b;memory"
        TIMEOUT 30)
    add_test(NAME pe_preflop_solve_ev_jsonl_export
        COMMAND ${CMAKE_COMMAND}
            -DPE_SOLVE=$<TARGET_FILE:pe-preflop-solve>
            -DWORK_DIR=${CMAKE_CURRENT_BINARY_DIR}
            -P ${CMAKE_CURRENT_SOURCE_DIR}/check_pe_preflop_ev_export.cmake)
    set_tests_properties(pe_preflop_solve_ev_jsonl_export PROPERTIES
        LABELS "product;solver;lane-b;preflop;ev"
        TIMEOUT 60)
    if(TARGET pe-preflop-tree)
        add_test(NAME pe_preflop_solve_sampled_preflight
            COMMAND ${CMAKE_COMMAND}
                -DPE_SOLVE=$<TARGET_FILE:pe-preflop-solve>
                -DPE_TREE=$<TARGET_FILE:pe-preflop-tree>
                -DWORK_DIR=${CMAKE_CURRENT_BINARY_DIR}
                -P ${CMAKE_CURRENT_SOURCE_DIR}/check_pe_preflop_sampled_preflight.cmake)
        set_tests_properties(pe_preflop_solve_sampled_preflight PROPERTIES
            LABELS "product;solver;lane-b;preflight;issue784" TIMEOUT 60)
        add_test(NAME pe_preflop_solve_explicit_root
            COMMAND ${CMAKE_COMMAND}
                -DPE_SOLVE=$<TARGET_FILE:pe-preflop-solve>
                -DPE_TREE=$<TARGET_FILE:pe-preflop-tree>
                -DWORK_DIR=${CMAKE_CURRENT_BINARY_DIR}
                -P ${CMAKE_CURRENT_SOURCE_DIR}/check_pe_preflop_explicit_root.cmake)
        set_tests_properties(pe_preflop_solve_explicit_root PROPERTIES
            LABELS "product;solver;lane-b;preflop;root"
            TIMEOUT 60)
    endif()
    add_test(NAME pe_preflop_solve_splash_root
        COMMAND ${CMAKE_COMMAND}
            -DPE_SOLVE=$<TARGET_FILE:pe-preflop-solve>
            -DWORK_DIR=${CMAKE_CURRENT_BINARY_DIR}
            -P ${CMAKE_CURRENT_SOURCE_DIR}/check_pe_preflop_splash_root.cmake)
    set_tests_properties(pe_preflop_solve_splash_root PROPERTIES
        LABELS "product;solver;lane-b;preflop;root"
        TIMEOUT 60)
    # Issue #586: a native Monker tree is seated from its header, so the
    # header's posts and dead money are part of the game identity.  The same
    # header imported again must name the same game; a changed post or dead
    # money must name another.  needs Python3 to write the .tree fixtures.
    if(Python3_Interpreter_FOUND)
        add_test(NAME pe_preflop_solve_monker_identity
            COMMAND ${CMAKE_COMMAND}
                -DPE_SOLVE=$<TARGET_FILE:pe-preflop-solve>
                -DWORK_DIR=${CMAKE_CURRENT_BINARY_DIR}
                -DPYTHON3=${Python3_EXECUTABLE}
                -DMONKER_MAKER=${CMAKE_CURRENT_SOURCE_DIR}/fixtures/monker_tree.py
                -P ${CMAKE_CURRENT_SOURCE_DIR}/check_pe_preflop_monker_identity.cmake)
        set_tests_properties(pe_preflop_solve_monker_identity PROPERTIES
            LABELS "product;solver;lane-b;preflop;monker;identity;root"
            TIMEOUT 120)
    endif()
    # Issue #586: a checkpoint or report from one splash game must not be
    # reused for another.  The identity covers the root, so a changed splash,
    # stack or range is refused instead of silently resumed.
    add_test(NAME pe_preflop_solve_checkpoint_identity
        COMMAND ${CMAKE_COMMAND}
            -DPE_SOLVE=$<TARGET_FILE:pe-preflop-solve>
            -DWORK_DIR=${CMAKE_CURRENT_BINARY_DIR}
            -P ${CMAKE_CURRENT_SOURCE_DIR}/check_pe_preflop_checkpoint_identity.cmake)
    set_tests_properties(pe_preflop_solve_checkpoint_identity PROPERTIES
        LABELS "product;solver;lane-b;preflop;root;checkpoint"
        TIMEOUT 120)
    add_test(NAME pe_preflop_solve_external_dcfr_smoke
        COMMAND pe-preflop-solve
            --game holdem
            --range0 AsAh
            --range1 KcKd
            --iterations 2
            --samples 1
            --algorithm external-dcfr
            --alpha 2.25
            --beta 0.5
            --gamma 1.75
            --br-samples 1
            --exploitability-interval 1)
    set_tests_properties(pe_preflop_solve_external_dcfr_smoke PROPERTIES
        LABELS "product;solver;lane-b;preflop;dcfr"
        PASS_REGULAR_EXPRESSION "regret=dcfr"
        TIMEOUT 60)
    add_test(NAME pe_preflop_solve_reports_execution_axes
        COMMAND pe-preflop-solve
            --game holdem
            --range0 AsAh
            --range1 KcKd
            --iterations 1
            --samples 1
            --backend cpu_ref
            --br-samples 1
            --exploitability-interval 1)
    set_tests_properties(pe_preflop_solve_reports_execution_axes PROPERTIES
        LABELS "product;solver;lane-b;preflop;runtime"
        PASS_REGULAR_EXPRESSION "backend=cpu_ref backend_validated=1;simd_cfr=not-integrated"
        TIMEOUT 60)
    add_test(NAME mpf_lane_b_reports_runtime_metadata
        COMMAND mpf_run_with_metrics
            --tree ${PROJECT_SOURCE_DIR}/examples/heads_up_river/tree.json
            --lane-b
            --iterations 1
            --benchmark-json ${CMAKE_CURRENT_BINARY_DIR}/mpf-lane-b-runtime.json)
    set_tests_properties(mpf_lane_b_reports_runtime_metadata PROPERTIES
        LABELS "product;solver;lane-b;runtime"
        PASS_REGULAR_EXPRESSION "lane_b_runtime=backend_validated=1;simd_cfr=not-integrated"
        TIMEOUT 60)
    # Issue #274: a bare --lane-b run measures once at the end with the
    # configured estimator, and the line carrying the number names it. Before
    # this, the value was printed with no indication of which estimator
    # produced it, so a reader could not tell the bounded-bias default from
    # the historical one-rollout maximum without knowing the configuration.
    add_test(NAME mpf_lane_b_names_the_confidence_guided_estimator
        COMMAND mpf_run_with_metrics
            --tree ${PROJECT_SOURCE_DIR}/examples/heads_up_river/tree.json
            --lane-b
            --iterations 1)
    set_tests_properties(mpf_lane_b_names_the_confidence_guided_estimator
        PROPERTIES
        LABELS "product;solver;lane-b;best-response"
        PASS_REGULAR_EXPRESSION "lane_b_br_guarantee=[0-9]+ .*br_estimator=confidence-guided"
        TIMEOUT 60)
    # The explicit opt-out must be named as such, not left to the default.
    add_test(NAME mpf_lane_b_names_the_one_rollout_estimator
        COMMAND mpf_run_with_metrics
            --tree ${PROJECT_SOURCE_DIR}/examples/heads_up_river/tree.json
            --lane-b
            --iterations 1
            --br-max-samples 0)
    set_tests_properties(mpf_lane_b_names_the_one_rollout_estimator PROPERTIES
        LABELS "product;solver;lane-b;best-response"
        PASS_REGULAR_EXPRESSION "lane_b_br_guarantee=[0-9]+ .*br_estimator=one-rollout"
        TIMEOUT 60)
    add_test(NAME pe_preflop_solve_rejects_full_tree_preset
        COMMAND ${CMAKE_COMMAND} -DPROGRAM=$<TARGET_FILE:pe-preflop-solve>
            -P ${CMAKE_CURRENT_SOURCE_DIR}/check_preflop_refusal.cmake)
    set_tests_properties(pe_preflop_solve_rejects_full_tree_preset PROPERTIES
        LABELS "product;solver;lane-b;validation"
        TIMEOUT 60)
    add_test(NAME pe_preflop_solve_postflop_smoke
        COMMAND pe-preflop-solve
            --game holdem
            --range0 AsAh
            --range1 KcKd
            --iterations 1
            --samples 1
            --raise 2.5
            --br-samples 1
            --postflop)
    set_tests_properties(pe_preflop_solve_postflop_smoke PROPERTIES
        LABELS "product;solver;lane-b;postflop;holdem"
        TIMEOUT 60)
    add_test(NAME pe_preflop_solve_plo5_multiway_smoke
        COMMAND pe-preflop-solve
            --game plo5
            --players 3
            --range0 AsKsQd3c9h
            --range1 AhKhJdTc8s
            --range2 AdKdQh2s3h
            --iterations 2
            --samples 8
            --raise 2.5
            --br-samples 8)
    set_tests_properties(pe_preflop_solve_plo5_multiway_smoke PROPERTIES
        LABELS "product;solver;lane-b;preflop;plo5;multiway;card-removal"
        TIMEOUT 60)
    add_test(NAME pe_preflop_solve_plo6_smoke
        COMMAND pe-preflop-solve
            --game plo6
            --players 2
            --range0 AsKsQd3c9h5h
            --range1 AhKhJdTc8s4s
            --iterations 1
            --samples 4
            --raise 2.5
            --br-samples 4)
    set_tests_properties(pe_preflop_solve_plo6_smoke PROPERTIES
        LABELS "product;solver;lane-b;preflop;plo6;card-removal"
        TIMEOUT 60)
    # Issue #256: the adaptive-variance policy end to end on a Hold'em spot.
    # The preflop game tags its chance draws with their street, so the budget
    # is reported for the street:preflop group.
    add_test(NAME pe_preflop_solve_adaptive_sampling_smoke
        COMMAND pe-preflop-solve
            --game holdem
            --range0 AA,KK,AK
            --range1 QQ,JJ,AQ
            --algorithm external-mccfr
            --sampling-policy adaptive-variance
            --adaptive-max-samples 4
            --adaptive-check-interval 8
            --iterations 64
            --samples 1
            --br-samples 1)
    set_tests_properties(pe_preflop_solve_adaptive_sampling_smoke PROPERTIES
        LABELS "product;solver;lane-b;preflop;sampling"
        PASS_REGULAR_EXPRESSION "adaptive_stats group=street:preflop estimates=[1-9]"
        TIMEOUT 60)
    # Issue #257: confidence-guided BR decisions end to end, reporting how
    # the measurement's decisions stopped.
    add_test(NAME pe_preflop_solve_br_sampling_smoke
        COMMAND pe-preflop-solve
            --game plo4
            --algorithm external-mccfr
            --iterations 32
            --samples 2
            --br-samples 64
            --exploitability-interval 32
            --br-max-samples 16)
    set_tests_properties(pe_preflop_solve_br_sampling_smoke PROPERTIES
        LABELS "product;solver;lane-b;preflop;best-response"
        PASS_REGULAR_EXPRESSION "br_decisions decisions=[1-9][0-9]* samples=[1-9]"
        TIMEOUT 60)
    # Issue #257: a confidence whose union-bound level rounds to 1 is refused
    # by the plan before any measurement runs, rather than failing every
    # decision at runtime. Status 5 is PE_SOLVER_ERR_INVALID_CONFIG; the
    # measurement must not have started.
    add_test(NAME pe_preflop_solve_br_sampling_rejects_bad_confidence
        COMMAND pe-preflop-solve
            --game holdem
            --algorithm external-mccfr
            --iterations 4
            --br-samples 16
            --br-max-samples 16
            --br-confidence 0.9999999999999999)
    set_tests_properties(pe_preflop_solve_br_sampling_rejects_bad_confidence
        PROPERTIES
        LABELS "product;solver;lane-b;preflop;best-response"
        PASS_REGULAR_EXPRESSION "preflop solve failed: status=5"
        FAIL_REGULAR_EXPRESSION "br_decisions"
        TIMEOUT 60)
    # Issue #271: the priority policy driving the sampled BR's per-decision
    # sample cap, end to end, reporting what the cap was spent on.
    add_test(NAME pe_preflop_solve_br_priority_smoke
        COMMAND pe-preflop-solve
            --game plo4
            --algorithm external-mccfr
            --iterations 32
            --samples 2
            --br-samples 64
            --exploitability-interval 32
            --br-min-samples 4
            --br-max-samples 16
            --br-priority-policy uncertainty-aware)
    set_tests_properties(pe_preflop_solve_br_priority_smoke PROPERTIES
        LABELS "product;solver;lane-b;preflop;best-response;priority"
        PASS_REGULAR_EXPRESSION "work_priority items=[1-9][0-9]*"
        TIMEOUT 60)
    # Issue #271: a bucket count the layer refuses is caught by the plan,
    # before any measurement runs, rather than failing every decision at
    # runtime. Status 5 is PE_SOLVER_ERR_INVALID_CONFIG.
    add_test(NAME pe_preflop_solve_br_priority_rejects_bad_buckets
        COMMAND pe-preflop-solve
            --game holdem
            --algorithm external-mccfr
            --iterations 4
            --br-samples 16
            --br-max-samples 16
            --br-priority-policy uncertainty-aware
            --br-priority-buckets 1)
    set_tests_properties(pe_preflop_solve_br_priority_rejects_bad_buckets
        PROPERTIES
        LABELS "product;solver;lane-b;preflop;best-response;priority"
        PASS_REGULAR_EXPRESSION "preflop solve failed: status=5"
        FAIL_REGULAR_EXPRESSION "br_decisions"
        TIMEOUT 60)
    add_test(NAME pe_preflop_solve_adaptive_settings_need_policy
        COMMAND pe-preflop-solve
            --game holdem
            --algorithm external-mccfr
            --adaptive-max-samples 4
            --iterations 1)
    set_tests_properties(pe_preflop_solve_adaptive_settings_need_policy PROPERTIES
        LABELS "product;solver;sampling"
        PASS_REGULAR_EXPRESSION "need --sampling-policy adaptive-variance"
        TIMEOUT 60)
endif()

# Independent Badacey/Badeucey subset and lowball oracle (#765).
add_unity_test(test_split_draw_oracle test_split_draw_oracle.c)
set_tests_properties(test_split_draw_oracle PROPERTIES LABELS "core;equity;split" TIMEOUT 600)

# ---------------------------------------------------------------------------
# Scheduling under `ctest --parallel` (see docs/ci.md). Nothing below adds,
# removes or relabels a test; a sequential run is unaffected apart from order.
# Keep this block last: it refers to tests registered above.
# ---------------------------------------------------------------------------

# Both suites write and remove poker_eval_checkpoint_v2_test.bin in the same
# working directory.
set_tests_properties(test_pe_checkpoint_v2 test_pe_checkpoint_legacy_v2
    PROPERTIES RESOURCE_LOCK checkpoint_v2_file)

# Wall-clock ratios and throughput floors: measure them on an otherwise idle
# runner.
foreach(_pe_timed_test
        test_deterministic_benchmarks
        test_performance_regression
        test_benchmark_example)
    if(TEST ${_pe_timed_test})
        set_tests_properties(${_pe_timed_test} PROPERTIES RUN_SERIAL TRUE)
    endif()
endforeach()

# Cases that keep several cores busy through OpenMP reserve them, so ctest
# does not stack other cases on top. ctest caps the value at the --parallel
# level, and the thread count the test itself uses is unchanged.
if(OpenMP_FOUND)
    foreach(_pe_processors
            test_video_poker_derivation:4
            test_enumerate_dispatch:4)
        string(REPLACE ":" ";" _pe_processors "${_pe_processors}")
        list(GET _pe_processors 0 _pe_name)
        list(GET _pe_processors 1 _pe_count)
        if(TEST ${_pe_name})
            set_tests_properties(${_pe_name} PROPERTIES PROCESSORS ${_pe_count})
        endif()
    endforeach()
endif()

# Hang guards for cases that reach a third or more of their limit on the slower
# hosted runners when run alone, so neighbours on the same CPUs cannot turn
# them into timeouts. The two WOP matrices take about twice as long under
# --parallel on macOS Intel (held-out: 534 s measured), hence 900.
foreach(_pe_budget
        pe_preflop_tree_flop_resolves_with_mpf:1800
        plo4_certify_full_range:900
        test_akq_game:600
        test_cfr_chance_nodes:600
        test_wop_vad_heldout_games:900
        test_wop_vad_exhaustive_games:900
        test_extended_analytical_games:600
        test_draw_exact_hu_oracle:600
        test_joker_macro:90
        test_draw_optimizer:90
        test_pe_hand_features:90
        test_pineapple_variants_unity:90)
    string(REPLACE ":" ";" _pe_budget "${_pe_budget}")
    list(GET _pe_budget 0 _pe_name)
    list(GET _pe_budget 1 _pe_seconds)
    if(TEST ${_pe_name})
        set_tests_properties(${_pe_name} PROPERTIES TIMEOUT ${_pe_seconds})
    endif()
endforeach()

# Start the long cases first. A fresh CI runner has no CTestCostData.txt, so
# without COST a test lasting minutes can start last and run alone. Values are
# approximate seconds on ubuntu-24.04-arm (Debug); only their order matters.
foreach(_pe_cost
        pe_preflop_tree_flop_resolves_with_mpf:610
        test_wop_vad_heldout_games:150
        test_wop_vad_exhaustive_games:93
        plo4_certify_full_range:62
        test_cfr_chance_nodes:55
        test_draw_exact_hu_oracle:48
        test_omaha_range_parser:40
        test_extended_analytical_games:40
        test_akq_game:36
        test_video_poker_derivation:36
        test_montecarlo_convergence_unity:13
        test_stud_exact_hu_oracle:12
        test_leduc_openspiel:11
        test_mpf_hilo8:11
        test_gambit_exact_lp:10
        test_hand_clustering:8
        test_kuhn_multiway_openspiel:8)
    string(REPLACE ":" ";" _pe_cost "${_pe_cost}")
    list(GET _pe_cost 0 _pe_name)
    list(GET _pe_cost 1 _pe_seconds)
    if(TEST ${_pe_name})
        set_tests_properties(${_pe_name} PROPERTIES COST ${_pe_seconds})
    endif()
endforeach()

# CTest's --timeout only supplies a default. The weekly sanitizer run needs
# to override the existing per-test limits for this label as well.
if(DEFINED PE_WEEKLY_SANITIZER_TIMEOUT)
    if(NOT ENABLE_SANITIZERS OR NOT PE_WEEKLY_SANITIZER_TIMEOUT MATCHES "^[1-9][0-9]*$")
        message(FATAL_ERROR "PE_WEEKLY_SANITIZER_TIMEOUT requires sanitizers and a positive number of seconds")
    endif()
    # The quarantined solve reads the tree generated by this smoke test.
    if(TEST pe_preflop_tree_flop_resolves_with_mpf AND TEST pe_preflop_tree_flop_smoke)
        set_property(TEST pe_preflop_tree_flop_smoke APPEND PROPERTY LABELS "sanitizer-skip")
    endif()
    get_property(_pe_weekly_tests DIRECTORY PROPERTY TESTS)
    foreach(_pe_test ${_pe_weekly_tests})
        get_property(_pe_labels TEST ${_pe_test} PROPERTY LABELS)
        if("sanitizer-skip" IN_LIST _pe_labels)
            set_property(TEST ${_pe_test} PROPERTY TIMEOUT ${PE_WEEKLY_SANITIZER_TIMEOUT})
        endif()
    endforeach()
    # The instrumented PLO5 flop solve exceeded 3600 seconds in a local
    # ASan/UBSan run. This test gets twice PE_WEEKLY_SANITIZER_TIMEOUT,
    # including when the cache value is overridden.
    if(TEST pe_preflop_tree_flop_resolves_with_mpf)
        math(EXPR _pe_preflop_timeout "${PE_WEEKLY_SANITIZER_TIMEOUT} * 2")
        set_property(TEST pe_preflop_tree_flop_resolves_with_mpf
            PROPERTY TIMEOUT ${_pe_preflop_timeout})
    endif()
endif()

if(Python3_Interpreter_FOUND)
    add_test(NAME cgar_kuhn
        COMMAND Python3::Interpreter -m unittest research.cgar.test_kuhn)
    set_tests_properties(cgar_kuhn PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}")
endif()
