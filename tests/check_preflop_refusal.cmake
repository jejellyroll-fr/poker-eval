execute_process(
    COMMAND "${PROGRAM}" --game holdem --range0 AsAh --range1 KcKd
        --iterations 1 --samples 1 --algorithm dcfr
    RESULT_VARIABLE status OUTPUT_VARIABLE output ERROR_VARIABLE error
    TIMEOUT 50)
if(NOT "${status}" STREQUAL "2" OR
   NOT error MATCHES "full-tree preset and is not silently remapped")
    message(FATAL_ERROR "Expected full-tree preset refusal, got ${status}: ${output} ${error}")
endif()
