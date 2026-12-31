# Ensure OpenMP flag is honored for test gating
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
    add_test(NAME studio_plo4_locks
        COMMAND Python3::Interpreter -m unittest tests.test_studio_plo4_locks)
    set_tests_properties(studio_plo4_locks PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}"
        LABELS "studio;plo4;node-lock" TIMEOUT 120)
    if(TARGET pe-studio-lock-demo)
        add_test(NAME studio_strategy_locks
            COMMAND Python3::Interpreter
                ${CMAKE_CURRENT_SOURCE_DIR}/test_studio_strategy_locks.py
                $<TARGET_FILE:pe-studio-lock-demo>)
    endif()
    add_test(NAME portfolio_cfr_kuhn
        COMMAND Python3::Interpreter -m unittest research.portfolio_cfr.test_kuhn)
    set_tests_properties(portfolio_cfr_kuhn PROPERTIES
        WORKING_DIRECTORY "${PROJECT_SOURCE_DIR}")
