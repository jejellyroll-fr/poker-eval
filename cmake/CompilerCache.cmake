# Compiler-cache support. See scripts/ci/measure_ccache.py for measurements.
#
# Nothing changes unless a launcher is in use: either POKER_EVAL_CCACHE=ON, or
# CMAKE_<LANG>_COMPILER_LAUNCHER supplied by the caller (the environment
# variable of the same name works too, CMake >= 3.17).
#
# Include this after the global compile options are set and before the first
# target is created.
#
# Safety rule: an object built with -march/-mcpu/-mtune=native must never be
# served to a different CPU. ccache only expands "native" itself from 4.12 on,
# and Ubuntu 24.04 ships 4.9.1, where the command line (and often the
# preprocessed source) is identical on two different CPUs. When native flags are
# in use we therefore hash what the compiler expands them to on this host
# (CCACHE_EXTRAFILES). If that cannot be determined, the launcher is dropped:
# a slower build is acceptable, a wrong object is not.

option(POKER_EVAL_CCACHE "Use ccache as the compiler launcher when it is installed" OFF)

# Extract, from `<compiler> <native flags> -### -E` output, the frontend command
# line that carries the expanded CPU name and features.
function(pe_native_fingerprint_from_output output result)
    string(REGEX MATCH "[^\n]*(\"-cc1\"|cc1(plus)?(\\.exe)?\"? +-E )[^\n]*" _line "${output}")
    # Clang records the working directory on that line; it is not CPU related.
    string(REGEX REPLACE "\"?-f(debug|coverage)-compilation-dir=[^\" ]*\"?" "" _line "${_line}")
    # A line that still says "native" was not expanded: it is the same on every
    # CPU and would let one CPU's objects be served to another.
    if(_line MATCHES "=native")
        set(_line "")
    endif()
    set(${result} "${_line}" PARENT_SCOPE)
endfunction()

function(_pe_launcher_is_ccache lang result)
    set(_found FALSE)
    set(_candidates ${CMAKE_${lang}_COMPILER_LAUNCHER})
    # Masquerade setups (/usr/lib/ccache/gcc -> ccache) have no launcher at all.
    if(CMAKE_${lang}_COMPILER)
        get_filename_component(_real "${CMAKE_${lang}_COMPILER}" REALPATH)
        list(APPEND _candidates "${_real}")
    endif()
    foreach(_item IN LISTS _candidates)
        get_filename_component(_name "${_item}" NAME)
        if(_name MATCHES "^ccache(\\.exe)?$")
            set(_found TRUE)
        endif()
    endforeach()
    set(${result} ${_found} PARENT_SCOPE)
endfunction()

if(POKER_EVAL_CCACHE)
    find_program(POKER_EVAL_CCACHE_PROGRAM ccache)
    if(POKER_EVAL_CCACHE_PROGRAM)
        foreach(_pe_lang C CXX)
            if(NOT CMAKE_${_pe_lang}_COMPILER_LAUNCHER)
                set(CMAKE_${_pe_lang}_COMPILER_LAUNCHER "${POKER_EVAL_CCACHE_PROGRAM}")
            endif()
        endforeach()
    else()
        message(STATUS "POKER_EVAL_CCACHE=ON but ccache was not found; building without it")
    endif()
endif()

get_directory_property(_pe_dir_options COMPILE_OPTIONS)
set(_pe_all_flags "${_pe_dir_options} ${CMAKE_C_FLAGS} ${CMAKE_CXX_FLAGS}")
foreach(_pe_config DEBUG RELEASE RELWITHDEBINFO MINSIZEREL)
    string(APPEND _pe_all_flags
        " ${CMAKE_C_FLAGS_${_pe_config}} ${CMAKE_CXX_FLAGS_${_pe_config}}")
endforeach()
string(REGEX MATCHALL "-m(arch|cpu|tune)=native" _pe_native_flags "${_pe_all_flags}")

if(_pe_native_flags)
    list(REMOVE_DUPLICATES _pe_native_flags)
    foreach(_pe_lang C CXX)
        _pe_launcher_is_ccache(${_pe_lang} _pe_is_ccache)
        if(NOT _pe_is_ccache)
            if(CMAKE_${_pe_lang}_COMPILER_LAUNCHER)
                message(WARNING
                    "${_pe_native_flags} with a ${_pe_lang} compiler launcher other than ccache: "
                    "make sure it never shares objects between CPU models.")
            endif()
            continue()
        endif()

        set(_pe_x c)
        if(_pe_lang STREQUAL "CXX")
            set(_pe_x c++)
        endif()
        if(CMAKE_HOST_WIN32)
            set(_pe_null NUL)
        else()
            set(_pe_null /dev/null)
        endif()
        separate_arguments(_pe_arg1 UNIX_COMMAND "${CMAKE_${_pe_lang}_COMPILER_ARG1}")
        execute_process(
            COMMAND "${CMAKE_${_pe_lang}_COMPILER}" ${_pe_arg1} ${_pe_native_flags}
                    "-###" -E -x ${_pe_x} ${_pe_null}
            WORKING_DIRECTORY /
            RESULT_VARIABLE _pe_rc
            OUTPUT_VARIABLE _pe_out
            ERROR_VARIABLE _pe_err)
        set(_pe_fingerprint "")
        if(_pe_rc EQUAL 0)
            pe_native_fingerprint_from_output("${_pe_out}\n${_pe_err}" _pe_fingerprint)
        endif()

        if(_pe_fingerprint STREQUAL "")
            message(WARNING
                "Cannot determine what ${_pe_native_flags} expands to for ${_pe_lang}; "
                "compiler cache disabled for ${_pe_lang} to avoid sharing CPU-specific objects.")
            # Dropping the launcher is not enough when the compiler itself is a
            # link to ccache: disable ccache for every compile of this language.
            set(CMAKE_${_pe_lang}_COMPILER_LAUNCHER
                "${CMAKE_COMMAND}" -E env CCACHE_DISABLE=1)
            continue()
        endif()

        set(_pe_file "${CMAKE_BINARY_DIR}/ccache-native-${_pe_lang}.txt")
        file(WRITE "${_pe_file}" "${_pe_fingerprint}\n")
        set(CMAKE_${_pe_lang}_COMPILER_LAUNCHER
            "${CMAKE_COMMAND}" -E env "CCACHE_EXTRAFILES=${_pe_file}"
            ${CMAKE_${_pe_lang}_COMPILER_LAUNCHER})
        # Show what "native" became here, so a log proves it was expanded.
        string(REGEX MATCH "(-march=|-target-cpu\"? +\"?)[A-Za-z0-9._+-]+" _pe_cpu
            "${_pe_fingerprint}")
        string(REPLACE "\"" "" _pe_cpu "${_pe_cpu}")
        message(STATUS "ccache: ${_pe_lang} cache entries are specific to this CPU "
            "(${_pe_native_flags} expands to ${_pe_cpu})")
    endforeach()
endif()
