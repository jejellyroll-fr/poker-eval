execute_process(
    COMMAND "${TOOL}"
        --context-csv "${CONTEXT_CSV}"
        --rows-csv "${ROWS_CSV}"
        --feature-dimensions 0x700
        --max-criteria 2
        --max-candidates 1
        --max-rules 1
        --mode dominant
    RESULT_VARIABLE result
    OUTPUT_VARIABLE report
    ERROR_VARIABLE error_output)

if(NOT result EQUAL 3)
    message(FATAL_ERROR
        "Expected budget exit 3, got '${result}': ${error_output}")
endif()
if(NOT report MATCHES "\"status\":\"budget_exhausted\"")
    message(FATAL_ERROR "Budget exhaustion missing from JSON report: ${report}")
endif()
if(NOT report MATCHES "\"complete\":false")
    message(FATAL_ERROR "Incomplete result was not marked in JSON: ${report}")
endif()
if(NOT report MATCHES "not_run_incomplete")
    message(FATAL_ERROR "Incomplete rules were applied: ${report}")
endif()
