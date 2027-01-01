set(common_args
    --context-csv "${CONTEXT_CSV}"
    --rows-csv "${TRAINING_ROWS}"
    --feature-dimensions 0x700
    --max-criteria 2
    --max-candidates 1000
    --max-rules 16
    --mode dominant
    --sweep-dominance-fractions 0.5,0.9
    --sweep-weight-ev-loss 1
    --sweep-weight-uncovered 1
    --sweep-weight-complexity 0.01
    --conditional-ev-provenance sha256:0000000000000000000000000000000000000000000000000000000000000001)

execute_process(
    COMMAND "${TOOL}" ${common_args}
        --heldout-rows-csv "${EVALUATION_ROWS_EV}"
        --heldout-split-id issue458-cost-sweep-fixture
    RESULT_VARIABLE valid_result
    OUTPUT_VARIABLE valid_report
    ERROR_VARIABLE valid_error)
if(NOT valid_result EQUAL 0)
    message(FATAL_ERROR "Complete EV sweep failed (${valid_result}): ${valid_error}")
endif()
foreach(expected IN ITEMS
        "\"schema\":\"pe-strategy-rule-sweep/v2\""
        "\"objective_scope\":\"economic_and_frequency\""
        "\"kind\":\"held_out\""
        "\"id\":\"issue458-cost-sweep-fixture\""
        "\"conditional_ev_coverage\":1"
        "\"selected\":true")
    string(FIND "${valid_report}" "${expected}" found)
    if(found EQUAL -1)
        message(FATAL_ERROR "Complete EV sweep omitted '${expected}': ${valid_report}")
    endif()
endforeach()

execute_process(
    COMMAND "${TOOL}" ${common_args}
        --heldout-rows-csv "${TRAINING_ROWS}"
        --heldout-split-id issue458-missing-ev-fixture
    RESULT_VARIABLE missing_ev_result
    OUTPUT_VARIABLE missing_ev_report
    ERROR_VARIABLE missing_ev_error)
if(NOT missing_ev_result EQUAL 0)
    message(FATAL_ERROR "Missing-EV sweep should report infeasible points, not fail: ${missing_ev_error}")
endif()
foreach(expected IN ITEMS
        "\"best_point_index\":null"
        "\"feasible\":false"
        "\"conditional_ev_coverage\":null")
    string(FIND "${missing_ev_report}" "${expected}" found)
    if(found EQUAL -1)
        message(FATAL_ERROR "Missing EV was not kept unavailable ('${expected}'): ${missing_ev_report}")
    endif()
endforeach()
