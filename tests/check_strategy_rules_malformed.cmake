file(READ "${ROWS_CSV}" rows)
string(REPLACE "0.8|0.2" "0.8||0.2" malformed_rows "${rows}")
if(malformed_rows STREQUAL rows)
    message(FATAL_ERROR "Expected fixture vector was not found")
endif()
set(malformed_path "${WORK_DIR}/strategy_rules_malformed_rows.csv")
file(WRITE "${malformed_path}" "${malformed_rows}")

execute_process(
    COMMAND "${TOOL}"
        --context-csv "${CONTEXT_CSV}"
        --rows-csv "${malformed_path}"
        --feature-dimensions 0x700
        --max-criteria 2
        --max-candidates 1000
        --max-rules 16
        --mode dominant
    RESULT_VARIABLE result
    OUTPUT_VARIABLE report
    ERROR_VARIABLE error_output)
file(REMOVE "${malformed_path}")

if(NOT result EQUAL 1)
    message(FATAL_ERROR
        "Expected malformed vector exit 1, got '${result}': ${error_output}${report}")
endif()
