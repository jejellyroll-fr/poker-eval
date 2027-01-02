find_package(Python3 REQUIRED COMPONENTS Interpreter Development.Module)
execute_process(COMMAND ${Python3_EXECUTABLE} -m cython --version
    RESULT_VARIABLE cython_status OUTPUT_QUIET ERROR_QUIET)
if(NOT cython_status EQUAL 0)
    message(FATAL_ERROR "BUILD_FPDB_CYTHON requires Cython in the selected Python")
endif()
set(generated "${CMAKE_CURRENT_BINARY_DIR}/fpdb3_cython.c")
add_custom_command(OUTPUT "${generated}"
    COMMAND ${Python3_EXECUTABLE} -m cython -3 --output-file "${generated}"
            "${CMAKE_CURRENT_SOURCE_DIR}/fpdb3_cython.pyx"
    DEPENDS fpdb3_cython.pyx fpdb3_exact.h VERBATIM)
Python3_add_library(fpdb3_cython MODULE "${generated}")
target_include_directories(fpdb3_cython PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(fpdb3_cython PRIVATE poker_eval_modular)
# Generated C is controlled by Cython and may use interpreter-specific
# initializers that trigger the project's warning-as-error settings.
target_compile_options(fpdb3_cython PRIVATE
    $<$<C_COMPILER_ID:GNU,Clang,AppleClang>:-Wno-error>)
set_target_properties(fpdb3_cython PROPERTIES C_STANDARD 11 C_STANDARD_REQUIRED ON)
install(TARGETS fpdb3_cython LIBRARY DESTINATION "${CMAKE_INSTALL_LIBDIR}/python${Python3_VERSION_MAJOR}.${Python3_VERSION_MINOR}/site-packages"
    RUNTIME DESTINATION "${CMAKE_INSTALL_LIBDIR}/python${Python3_VERSION_MAJOR}.${Python3_VERSION_MINOR}/site-packages")
if(BUILD_TESTS)
    add_test(NAME test_fpdb3_cython COMMAND ${Python3_EXECUTABLE}
        "${CMAKE_CURRENT_SOURCE_DIR}/test_fpdb3_cython.py")
    set_tests_properties(test_fpdb3_cython PROPERTIES
        ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:fpdb3_cython>")
endif()
