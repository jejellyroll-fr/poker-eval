execute_process(
    COMMAND "${PROGRAM}" --solve --probe-metrics --combos 4 --max-iterations 2 --update-backend cpu
    RESULT_VARIABLE status OUTPUT_VARIABLE output ERROR_VARIABLE errors)
if(NOT status STREQUAL "0")
    message(FATAL_ERROR "CPU solve failed (${status}): ${errors}")
endif()
if(NOT output MATCHES "cpu_ref")
    message(FATAL_ERROR "CPU backend missing from solve output: ${output}")
endif()
