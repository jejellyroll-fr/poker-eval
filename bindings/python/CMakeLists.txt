# Python binding
find_package(Python3 COMPONENTS Interpreter Development.Module)

if(Python3_FOUND)
    message(STATUS "Python ${Python3_VERSION} found")

    # Create Python module
    Python3_add_library(pypokereval MODULE pypokereval.c weighted_omaha_sample.c)

    # Link with poker-eval library
    if(TARGET poker_eval_modular)
        target_link_libraries(pypokereval PRIVATE poker_eval_modular)
    elseif(TARGET poker-eval)
        target_link_libraries(pypokereval PRIVATE poker-eval)
    else()
        target_link_libraries(pypokereval PRIVATE poker-eval-static)
    endif()

    # Include directories
    target_include_directories(pypokereval PRIVATE
        ${CMAKE_SOURCE_DIR}/include
        ${CMAKE_SOURCE_DIR}/include/inlines
        ${Python3_INCLUDE_DIRS}
    )

    # Set properties for Python module.  Python 3.15 headers use C11 features
    # such as _Generic, so the extension follows the interpreter's language
    # level instead of the project-wide C99 default; clang rejects those
    # headers under -Werror otherwise.
    set_target_properties(pypokereval PROPERTIES
        PREFIX ""
        OUTPUT_NAME "pypokereval"
        C_STANDARD 11
        C_STANDARD_REQUIRED ON
    )

    # Keep the Python wrapper beside the extension in single- and multi-config builds.
    add_custom_command(TARGET pypokereval POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            ${CMAKE_CURRENT_SOURCE_DIR}/pokereval.py $<TARGET_FILE_DIR:pypokereval>/pokereval.py
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            ${CMAKE_CURRENT_SOURCE_DIR}/poker_range_exchange.py $<TARGET_FILE_DIR:pypokereval>/poker_range_exchange.py
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            ${CMAKE_CURRENT_SOURCE_DIR}/poker_range_exchange_v1.schema.json $<TARGET_FILE_DIR:pypokereval>/poker_range_exchange_v1.schema.json
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            ${CMAKE_CURRENT_SOURCE_DIR}/poker_range_distribution.py $<TARGET_FILE_DIR:pypokereval>/poker_range_distribution.py
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            ${CMAKE_CURRENT_SOURCE_DIR}/poker_range_import.py $<TARGET_FILE_DIR:pypokereval>/poker_range_import.py)

    # Platform-specific settings
    if(WIN32)
        set_target_properties(pypokereval PROPERTIES SUFFIX ".pyd")
    endif()

    # Keep the extension and its compatibility wrapper together. scikit-build-core
    # provides an absolute staging directory while regular CMake installs use a
    # prefix-relative site-packages path.
    if(SKBUILD)
        set(_python_install_dir "${SKBUILD_PLATLIB_DIR}")
    elseif(DEFINED PYTHON_INSTALL_DIR AND NOT PYTHON_INSTALL_DIR STREQUAL "")
        set(_python_install_dir "${PYTHON_INSTALL_DIR}")
    else()
        set(_python_install_dir
            "lib/python${Python3_VERSION_MAJOR}.${Python3_VERSION_MINOR}/site-packages"
        )
    endif()

    install(TARGETS pypokereval
        LIBRARY DESTINATION "${_python_install_dir}"
        COMPONENT python
        RUNTIME DESTINATION "${_python_install_dir}"
        COMPONENT python
    )

    install(FILES pokereval.py poker_range_exchange.py poker_range_exchange_v1.schema.json
                  poker_range_distribution.py poker_range_import.py
        DESTINATION "${_python_install_dir}"
        COMPONENT python
    )

    # Add test for Python binding
    if(BUILD_TESTS)
        add_test(NAME test_python_range_distribution
            COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/tests/test_python_range_distribution.py)
        set_tests_properties(test_python_range_distribution PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>" TIMEOUT 300)
        add_test(NAME test_python_range_exchange
            COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/tests/test_python_range_exchange.py)
        add_test(NAME test_python_omaha_width
            COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/tests/test_python_omaha_width.py)
        set_tests_properties(test_python_range_exchange test_python_omaha_width PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>" TIMEOUT 180)
        add_test(NAME test_python_bounded_omaha
            COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/tests/test_python_bounded_omaha.py)
        add_test(NAME test_python_multiway_oracle
            COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/tests/test_python_multiway_oracle.py)
        add_test(NAME test_python_omaha56_routes
            COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/tests/test_python_omaha56_routes.py)
        set_tests_properties(test_python_bounded_omaha test_python_multiway_oracle test_python_omaha56_routes PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>" TIMEOUT 180)

        add_test(NAME test_python_binding
            COMMAND ${Python3_EXECUTABLE} -c
                    "import pypokereval; from pokereval import PokerEval; print('Python binding loaded successfully', PokerEval)"
            WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
        )

        set_tests_properties(test_python_binding PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>"
        )

        add_test(NAME test_python_split_draw
            COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/tests/test_python_split_draw.py)
        set_tests_properties(test_python_split_draw PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>;WAVE2_SOURCE_WRAPPER=${CMAKE_CURRENT_SOURCE_DIR}"
            TIMEOUT 180
        )

        add_test(NAME test_python_shortdeck_profiles
            COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/tests/test_python_shortdeck_profiles.py)
        set_tests_properties(test_python_shortdeck_profiles PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>;WAVE2_SOURCE_WRAPPER=${CMAKE_CURRENT_SOURCE_DIR}"
            TIMEOUT 180
        )

        add_test(NAME test_python_solver_v3
            COMMAND ${Python3_EXECUTABLE}
                    ${CMAKE_SOURCE_DIR}/tests/test_python_solver_v3.py)
        set_tests_properties(test_python_solver_v3 PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>"
        )

        add_test(NAME test_python_persistent_side_games
            COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/tests/test_python_persistent_side_games.py)
        set_tests_properties(test_python_persistent_side_games PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>" TIMEOUT 60)

        add_test(NAME test_python_strategic_constraints
            COMMAND ${Python3_EXECUTABLE}
                    ${CMAKE_SOURCE_DIR}/tests/test_python_strategic_constraints.py)
        set_tests_properties(test_python_strategic_constraints PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>"
        )

        add_test(NAME test_python_rng_seed
            COMMAND ${Python3_EXECUTABLE}
                    ${CMAKE_SOURCE_DIR}/tests/test_python_rng_seed.py)
        set_tests_properties(test_python_rng_seed PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>"
        )

        add_test(NAME test_python_pineapple
            COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/tests/test_python_pineapple.py)
        set_tests_properties(test_python_pineapple PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>;POKER_PYTHON_WRAPPER=${CMAKE_CURRENT_SOURCE_DIR}")

        add_test(NAME test_python_draw_games
            COMMAND ${Python3_EXECUTABLE}
                    ${CMAKE_SOURCE_DIR}/tests/test_python_draw_games.py)
        set_tests_properties(test_python_draw_games PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>"
        )

        add_test(NAME test_python_range_interval
            COMMAND ${Python3_EXECUTABLE}
                    ${CMAKE_SOURCE_DIR}/tests/test_python_range_interval.py)
        set_tests_properties(test_python_range_interval PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>"
        )

        add_test(NAME test_python_hand_features
            COMMAND ${Python3_EXECUTABLE}
                    ${CMAKE_SOURCE_DIR}/tests/test_python_hand_features.py)
        set_tests_properties(test_python_hand_features PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>"
        )

        add_test(NAME test_python_card_string_leak
            COMMAND ${Python3_EXECUTABLE}
                    ${CMAKE_SOURCE_DIR}/tests/test_python_card_string_leak.py)
        set_tests_properties(test_python_card_string_leak PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>"
        )

        add_test(NAME test_python_soko
            COMMAND ${Python3_EXECUTABLE}
                    ${CMAKE_SOURCE_DIR}/tests/test_python_soko.py)
        set_tests_properties(test_python_soko PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>"
        )

        add_test(NAME test_python_draw_oracles
            COMMAND ${Python3_EXECUTABLE}
                    ${CMAKE_SOURCE_DIR}/tests/test_python_draw_oracles.py)
        set_tests_properties(test_python_draw_oracles PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>"
        )
        add_test(NAME test_python_low27_routing
            COMMAND ${Python3_EXECUTABLE}
                    ${CMAKE_SOURCE_DIR}/tests/test_python_low27_routing.py)
        set_tests_properties(test_python_low27_routing PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>"
        )
        add_test(NAME test_explicit_ranking_oracles
            COMMAND ${Python3_EXECUTABLE}
                    ${CMAKE_SOURCE_DIR}/tests/test_explicit_ranking_oracles.py)
        # Exhaustive reference rankings: 34-51 s on the hosted runners run
        # alone, 141 s on macOS Intel under `ctest --parallel`.
        set_tests_properties(test_explicit_ranking_oracles PROPERTIES
            ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:pypokereval>"
            TIMEOUT 600
        )
    endif()
else()
    message(WARNING "Python 3 not found, Python binding will not be built")
endif()
