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

# Match the main Python binding's install destination, including wheel staging.
if(SKBUILD)
    set(_fpdb_python_dir "${SKBUILD_PLATLIB_DIR}")
elseif(DEFINED PYTHON_INSTALL_DIR AND NOT PYTHON_INSTALL_DIR STREQUAL "")
    set(_fpdb_python_dir "${PYTHON_INSTALL_DIR}")
else()
    set(_fpdb_python_dir "lib/python${Python3_VERSION_MAJOR}.${Python3_VERSION_MINOR}/site-packages")
endif()
if(BUILD_SHARED_LIBS)
    get_filename_component(_fpdb_python_absolute "${_fpdb_python_dir}" ABSOLUTE BASE_DIR "${CMAKE_INSTALL_PREFIX}")
    file(RELATIVE_PATH _fpdb_to_lib "${_fpdb_python_absolute}" "${CMAKE_INSTALL_PREFIX}/lib")
    if(APPLE)
        set(_fpdb_loader "@loader_path")
    elseif(UNIX)
        set(_fpdb_loader "$ORIGIN")
    endif()
    if(DEFINED _fpdb_loader)
        set_target_properties(fpdb3_cython PROPERTIES INSTALL_RPATH "${_fpdb_loader}/${_fpdb_to_lib}")
    endif()
    get_target_property(_fpdb_modules poker_eval_modular INTERFACE_LINK_LIBRARIES)
    foreach(_module IN LISTS _fpdb_modules)
        if(DEFINED _fpdb_loader)
            set_target_properties(${_module} PROPERTIES INSTALL_RPATH "${_fpdb_loader}")
        endif()
    endforeach()
    # Wheel builds install only the python component. On Windows the DLLs must
    # sit beside the extension for Python's restricted DLL search path.
    install(TARGETS ${_fpdb_modules}
        LIBRARY DESTINATION lib COMPONENT python
        RUNTIME DESTINATION "${_fpdb_python_dir}" COMPONENT python)
endif()
install(TARGETS fpdb3_cython
    LIBRARY DESTINATION "${_fpdb_python_dir}" COMPONENT python
    RUNTIME DESTINATION "${_fpdb_python_dir}" COMPONENT python)
if(BUILD_TESTS)
    add_test(NAME test_fpdb3_cython COMMAND ${Python3_EXECUTABLE}
        "${CMAKE_CURRENT_SOURCE_DIR}/test_fpdb3_cython.py")
    set(_fpdb_test_dll_dirs "")
    if(WIN32 AND BUILD_SHARED_LIBS)
        foreach(_module IN LISTS _fpdb_modules)
            list(APPEND _fpdb_test_dll_dirs "$<TARGET_FILE_DIR:${_module}>")
        endforeach()
    endif()
    list(JOIN _fpdb_test_dll_dirs "|" _fpdb_test_dll_path)
    set_tests_properties(test_fpdb3_cython PROPERTIES
        ENVIRONMENT "PYTHONPATH=$<TARGET_FILE_DIR:fpdb3_cython>;PE_FPDB_DLL_DIRS=${_fpdb_test_dll_path}")
endif()
