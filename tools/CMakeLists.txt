cmake_minimum_required(VERSION 3.16)

if(NOT TARGET poker_eval_modular)
    message(FATAL_ERROR "tools/ expects poker_eval_modular target to be available")
endif()

set(TOOLS_COMMON_INCLUDES
    ${CMAKE_SOURCE_DIR}/include
    ${CMAKE_BINARY_DIR}/include
)

add_executable(mpf_run_with_metrics mpf_run_with_metrics.c)
target_include_directories(mpf_run_with_metrics PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(mpf_run_with_metrics PRIVATE poker_eval_modular m)

add_executable(mpf_dump_results mpf_dump_results.c)
target_include_directories(mpf_dump_results PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(mpf_dump_results PRIVATE poker_eval_modular m)

add_executable(poker-eval-trainer gto_trainer.c pe_trainer_ev_evidence.c pe_sha256.c)
target_include_directories(poker-eval-trainer PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(poker-eval-trainer PRIVATE poker_eval_modular m)

add_executable(pe-solution-report
    pe_solution_report.c pe_external_game_manifest.c
    pe_trainer_ev_evidence.c pe_sha256.c)
target_include_directories(pe-solution-report PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-solution-report PRIVATE poker_eval_modular m)

add_executable(pe-population-calibrate pe_population_calibrate.c)
target_include_directories(pe-population-calibrate PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-population-calibrate PRIVATE poker_eval_modular m)

# JSON and file handling stay in this CLI adapter; transfer metrics remain in
# the solver-domain pe_strategy_transfer_assess_v1 contract.
add_executable(pe-strategy-transfer-report
    pe_strategy_transfer_report.c
    ${CMAKE_SOURCE_DIR}/src/engine/solvers/cfr/jsmn.c)
target_include_directories(pe-strategy-transfer-report PRIVATE
    ${TOOLS_COMMON_INCLUDES}
    ${CMAKE_SOURCE_DIR}/src/engine/solvers/cfr)
target_link_libraries(pe-strategy-transfer-report PRIVATE poker_eval_modular m)

add_executable(pe-population-robust pe_population_robust.c)
target_include_directories(pe-population-robust PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-population-robust PRIVATE poker_eval_modular m)

add_executable(pe-population-root-rows pe_population_root_rows.c)
target_include_directories(pe-population-root-rows PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-population-root-rows PRIVATE poker_eval_modular m)

add_executable(pe-population-observed-rows pe_population_observed_rows.c)
target_include_directories(pe-population-observed-rows PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-population-observed-rows PRIVATE poker_eval_modular m)

add_executable(pe-strategy-rules pe_strategy_rules_report.c pe_sha256.c)
target_include_directories(pe-strategy-rules PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-strategy-rules PRIVATE poker_eval_modular m)

add_executable(pe-plo4-flop-call-ev pe_plo4_flop_call_ev.c)
target_include_directories(pe-plo4-flop-call-ev PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-plo4-flop-call-ev PRIVATE poker_eval_modular m)

add_executable(pe-runout-report pe_runout_report.c)
target_include_directories(pe-runout-report PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-runout-report PRIVATE poker_eval_modular m)

add_executable(pe-monker-validate pe_monker_validate.c)
target_include_directories(pe-monker-validate PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-monker-validate PRIVATE poker_eval_modular m)

add_executable(pe-studio-lock-demo pe_studio_lock_demo.c)
target_include_directories(pe-studio-lock-demo PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-studio-lock-demo PRIVATE poker_eval_modular m)

add_executable(pe-vector-sim pe_vector_sim.c)
target_include_directories(pe-vector-sim PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-vector-sim PRIVATE poker_eval_modular m)

add_executable(pe-plo4-river-bench pe_plo4_river_bench.c)
add_executable(pe-river-preflight pe_river_preflight.c)
target_include_directories(pe-river-preflight PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-river-preflight PRIVATE poker_eval_modular m)
target_include_directories(pe-plo4-river-bench PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-plo4-river-bench PRIVATE poker_eval_modular m)

add_executable(pe-plo4-mass-bench pe_plo4_mass_bench.c)
target_include_directories(pe-plo4-mass-bench PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-plo4-mass-bench PRIVATE poker_eval_modular m)

if(TARGET poker_metal_regret)
    add_executable(pe-metal-cfr-bench pe_metal_cfr_bench.c)
    target_include_directories(pe-metal-cfr-bench PRIVATE
        ${TOOLS_COMMON_INCLUDES})
    target_link_libraries(pe-metal-cfr-bench PRIVATE poker_eval_modular m)
endif()

add_executable(pe-cuda-cfr-bench pe_cuda_cfr_bench.c)
target_include_directories(pe-cuda-cfr-bench PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-cuda-cfr-bench PRIVATE poker_eval_modular m)

add_executable(pe-omaha-turn-bench pe_omaha_turn_bench.c)
target_include_directories(pe-omaha-turn-bench PRIVATE ${TOOLS_COMMON_INCLUDES})
# --threads fans the candidate rivers out over pthreads. glibc and macOS keep
# pthread_create in libc, but FreeBSD's is in libthr, so it needs this to link.
target_link_libraries(pe-omaha-turn-bench PRIVATE poker_eval_modular Threads::Threads m)

add_executable(pe-plo4-certify
    pe_plo4_certify.c
    ${CMAKE_SOURCE_DIR}/src/engine/solvers/cfr/jsmn.c)
target_include_directories(pe-plo4-certify PRIVATE
    ${TOOLS_COMMON_INCLUDES}
    ${CMAKE_SOURCE_DIR}/src/engine/solvers/cfr)
target_link_libraries(pe-plo4-certify PRIVATE poker_eval_modular m)

add_executable(pe-plo4-lock-solve pe_plo4_lock_solve.c)
target_include_directories(pe-plo4-lock-solve PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-plo4-lock-solve PRIVATE poker_eval_modular m)

# Deterministic quality/memory comparison for the versioned abstraction port.
add_executable(pe-abstraction-policy-tradeoff pe_abstraction_policy_tradeoff.c)
target_include_directories(pe-abstraction-policy-tradeoff PRIVATE
    ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-abstraction-policy-tradeoff PRIVATE
    poker_eval_modular m)
if(BUILD_TESTS)
    add_test(NAME test_abstraction_wide_mapping
        COMMAND pe-abstraction-policy-tradeoff --wide-mapping)
    add_test(NAME test_abstraction_multiboard_mixed
        COMMAND pe-abstraction-policy-tradeoff --sweep --board mixed)
endif()

add_executable(pe-plo4-lane-a pe_plo4_lane_a.c)
target_include_directories(pe-plo4-lane-a PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-plo4-lane-a PRIVATE poker_eval_modular m)

add_executable(pe-hand-history-import pe_hand_history_import.c)
target_include_directories(pe-hand-history-import PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-hand-history-import PRIVATE poker_eval_modular m)

add_executable(pe-push-fold pe_push_fold.c)
target_include_directories(pe-push-fold PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-push-fold PRIVATE poker_eval_modular m)

add_executable(pe-push-fold-multiway pe_push_fold_multiway.c)
target_include_directories(pe-push-fold-multiway PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-push-fold-multiway PRIVATE poker_eval_modular m)

add_executable(pe-icm pe_icm.c)
target_include_directories(pe-icm PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-icm PRIVATE poker_eval_modular m)

add_executable(pe-fgs pe_fgs.c)
target_include_directories(pe-fgs PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-fgs PRIVATE poker_eval_modular m)

add_executable(pe-fgs-future pe_fgs_future.c)
target_include_directories(pe-fgs-future PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-fgs-future PRIVATE poker_eval_modular m)

add_executable(pe-multiboard-sample pe_multiboard_sample.c
    ${CMAKE_SOURCE_DIR}/src/engine/solvers/cfr/jsmn.c)
target_include_directories(pe-multiboard-sample PRIVATE ${TOOLS_COMMON_INCLUDES}
    ${CMAKE_SOURCE_DIR}/src/engine/solvers/cfr)
target_link_libraries(pe-multiboard-sample PRIVATE poker_eval_modular m)
if(BUILD_TESTS)
    find_package(Python3 COMPONENTS Interpreter QUIET)
    if(Python3_Interpreter_FOUND)
        add_test(NAME test_native_multiboard_sample_cli
            COMMAND ${CMAKE_COMMAND} -E env
                PE_MULTIBOARD_SAMPLE_BIN=$<TARGET_FILE:pe-multiboard-sample>
                ${Python3_EXECUTABLE} -m unittest discover
                -s ${CMAKE_SOURCE_DIR}/research/multiboard -p test_native_sample_cli.py)
    endif()
endif()

add_executable(pe-hrc-import pe_hrc_import.c)
target_include_directories(pe-hrc-import PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-hrc-import PRIVATE poker_eval_modular m)

add_executable(pe-preflop-tree pe_preflop_tree.c)
target_include_directories(pe-preflop-tree PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-preflop-tree PRIVATE poker_eval_modular m)

add_executable(pe-preflop-solve pe_preflop_solve.c)
target_include_directories(pe-preflop-solve PRIVATE ${TOOLS_COMMON_INCLUDES})
# It starts its own stop-watcher thread. glibc and macOS keep pthread_create in
# libc, but FreeBSD's is in libthr, so the link fails there without this.
target_link_libraries(pe-preflop-solve PRIVATE poker_eval_modular Threads::Threads m)

# Emits the resolver's actual accept/reject/fallback matrix for documented
# solver configurations. This is diagnostic tooling, not part of the runtime
# solver API or test suite.
add_executable(pe-solver-matrix pe_solver_matrix.c)
target_include_directories(pe-solver-matrix PRIVATE ${TOOLS_COMMON_INCLUDES})
target_link_libraries(pe-solver-matrix PRIVATE poker_eval_modular m)

set(PE_SDL2_ROOT "" CACHE PATH
    "SDL2 installation root used by the portable desktop GUI")
set(PE_SDL2_PREFIXES)
if(PE_SDL2_ROOT)
    list(APPEND PE_SDL2_PREFIXES "${PE_SDL2_ROOT}")
endif()
if(CMAKE_PREFIX_PATH)
    list(APPEND PE_SDL2_PREFIXES ${CMAKE_PREFIX_PATH})
endif()
if(DEFINED ENV{CMAKE_PREFIX_PATH} AND NOT "$ENV{CMAKE_PREFIX_PATH}" STREQUAL "")
    list(APPEND PE_SDL2_PREFIXES "$ENV{CMAKE_PREFIX_PATH}")
endif()
if(WIN32)
    set(PE_SDL2_HEADER SDL.h)
else()
    set(PE_SDL2_HEADER SDL2/SDL.h)
endif()
find_path(PE_SDL2_INCLUDE_DIR ${PE_SDL2_HEADER}
    HINTS ${PE_SDL2_PREFIXES}
    PATH_SUFFIXES include)
find_library(PE_SDL2_LIBRARY NAMES SDL2
    HINTS ${PE_SDL2_PREFIXES}
    PATH_SUFFIXES lib lib/x64 lib/x86)
if(PE_SDL2_INCLUDE_DIR AND PE_SDL2_LIBRARY)
    add_executable(poker-eval-trainer-gui poker_eval_trainer_gui.c)
    target_include_directories(poker-eval-trainer-gui PRIVATE
        ${PE_SDL2_INCLUDE_DIR}
        ${TOOLS_COMMON_INCLUDES})
    target_compile_definitions(poker-eval-trainer-gui PRIVATE SDL_MAIN_HANDLED)
    if(NOT MSVC)
        target_compile_options(poker-eval-trainer-gui PRIVATE
            -Wno-error -Wno-documentation-unknown-command)
    endif()
    target_link_libraries(poker-eval-trainer-gui PRIVATE
        poker_eval_modular ${PE_SDL2_LIBRARY})
    if(UNIX)
        target_link_libraries(poker-eval-trainer-gui PRIVATE m)
    endif()
    if(WIN32)
        target_link_libraries(poker-eval-trainer-gui PRIVATE shell32)
    endif()
else()
    message(WARNING "SDL2 not found: poker-eval-trainer-gui will not be built. Install SDL2 for the portable desktop GUI.")
endif()

# Preferred native desktop shell. NAppGUI is deliberately an external,
# configurable dependency: distributors can package it, while a normal build
# remains independent of any GUI toolkit. Configure with
# -DPE_NAPPGUI_ROOT=/path/to/nappgui_src.
set(PE_NAPPGUI_ROOT "" CACHE PATH
    "NAppGUI source tree used to build the native poker-eval Studio GUI")
if(PE_NAPPGUI_ROOT AND EXISTS "${PE_NAPPGUI_ROOT}/CMakeLists.txt")
    set(NAPPGUI_DEMO OFF CACHE BOOL "" FORCE)
    set(NAPPGUI_WEB OFF CACHE BOOL "" FORCE)
    if(NOT TARGET nappgui::gui)
        # The parent project enables -Wundef/-Werror globally; NAppGUI is an
        # external C90 project and intentionally tests some undefined vendor
        # macros. Keep the warning policy local to this sub-build.
        set(PE_SAVED_CMAKE_C_FLAGS "${CMAKE_C_FLAGS}")
        set(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -Wno-undef -Wno-error")
        add_subdirectory("${PE_NAPPGUI_ROOT}"
                         "${CMAKE_BINARY_DIR}/nappgui" EXCLUDE_FROM_ALL)
        set(CMAKE_C_FLAGS "${PE_SAVED_CMAKE_C_FLAGS}")
        foreach(PE_NAPPGUI_TARGET sewer osbs core geom2d draw2d osgui gui osapp encode inet ogl3d nrc)
            if(TARGET ${PE_NAPPGUI_TARGET})
                target_compile_options(${PE_NAPPGUI_TARGET} PRIVATE
                    -Wno-undef -Wno-error)
            endif()
        endforeach()
    endif()
    if(TARGET nappgui::gui AND TARGET nappgui::osapp)
        set(PE_NAPPGUI_LIBS
            nappgui::osapp nappgui::gui nappgui::osgui nappgui::draw2d
            nappgui::geom2d nappgui::core nappgui::osbs nappgui::sewer)
    elseif(TARGET gui AND TARGET osapp)
        # A source checkout exposes plain targets; an installed package uses
        # the nappgui:: namespace.
        set(PE_NAPPGUI_LIBS osapp gui osgui draw2d geom2d core osbs sewer)
    endif()
    if(PE_NAPPGUI_LIBS)
        add_executable(poker-eval-studio
            poker_eval_studio.c
            pe_tree_editor_model.c
            pe_tree_outline.c
            pe_analysis_model.c)
        # Studio launches the command-line runners for Solve.  Make the
        # native target self-contained so building only poker-eval-studio
        # also places both runners beside it.
        add_dependencies(poker-eval-studio pe-preflop-solve pe-vector-sim pe-studio-lock-demo)
        target_include_directories(poker-eval-studio PRIVATE
            ${TOOLS_COMMON_INCLUDES}
            ${PE_NAPPGUI_ROOT}/src)
        target_compile_definitions(poker-eval-studio PRIVATE
            PE_STUDIO_LOCK_SCRIPT="${CMAKE_CURRENT_SOURCE_DIR}/studio_strategy_locks.py"
            PE_STUDIO_PLO4_SCRIPT="${CMAKE_CURRENT_SOURCE_DIR}/studio_plo4_locks.py"
            PE_STUDIO_LOCK_SOLVER="$<TARGET_FILE:pe-studio-lock-demo>"
            PE_STUDIO_BOARD_SCRIPT="${CMAKE_CURRENT_SOURCE_DIR}/studio_board_studies.py")
        target_compile_options(poker-eval-studio PRIVATE
            -Wno-error -Wno-cast-qual -Wno-undef)
        target_link_libraries(poker-eval-studio PRIVATE
            poker_eval_modular
            ${PE_NAPPGUI_LIBS})
        if(WIN32)
            target_link_libraries(poker-eval-studio PRIVATE
                shell32 ws2_32 gdiplus shlwapi comctl32 uxtheme)
        elseif(APPLE)
            target_link_libraries(poker-eval-studio PRIVATE
                "-framework Cocoa"
                "-framework WebKit"
                "-framework UniformTypeIdentifiers")
        elseif(UNIX)
            find_package(Threads REQUIRED)
            target_link_libraries(poker-eval-studio PRIVATE
                Threads::Threads ${CMAKE_DL_LIBS} m)
            find_package(PkgConfig REQUIRED)
            pkg_check_modules(PE_GTK3 REQUIRED gtk+-3.0)
            target_include_directories(poker-eval-studio PRIVATE ${PE_GTK3_INCLUDE_DIRS})
            target_link_directories(poker-eval-studio PRIVATE ${PE_GTK3_LIBRARY_DIRS})
            target_link_libraries(poker-eval-studio PRIVATE ${PE_GTK3_LIBRARIES})
        endif()
        # Opt-in regression executable using the same parser as the native UI.
        add_executable(pe-studio-report-test EXCLUDE_FROM_ALL
            ../tests/test_studio_report.c pe_tree_editor_model.c
            pe_tree_outline.c pe_analysis_model.c)
        target_include_directories(pe-studio-report-test PRIVATE
            $<TARGET_PROPERTY:poker-eval-studio,INCLUDE_DIRECTORIES>)
        target_compile_definitions(pe-studio-report-test PRIVATE
            $<TARGET_PROPERTY:poker-eval-studio,COMPILE_DEFINITIONS>)
        if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
            target_compile_options(pe-studio-report-test PRIVATE -Wno-error)
        endif()
        target_link_directories(pe-studio-report-test PRIVATE
            $<TARGET_PROPERTY:poker-eval-studio,LINK_DIRECTORIES>)
        target_link_libraries(pe-studio-report-test PRIVATE
            $<TARGET_PROPERTY:poker-eval-studio,LINK_LIBRARIES>)
    else()
        message(WARNING "PE_NAPPGUI_ROOT does not expose the expected NAppGUI targets; poker-eval-studio will not be built.")
    endif()
else()
    message(STATUS "NAppGUI not configured: poker-eval-studio is disabled (set PE_NAPPGUI_ROOT to enable it).")
endif()
