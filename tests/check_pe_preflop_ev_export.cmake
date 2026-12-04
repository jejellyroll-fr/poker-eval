if(NOT DEFINED PE_SOLVE OR NOT DEFINED WORK_DIR)
    message(FATAL_ERROR "PE_SOLVE and WORK_DIR are required")
endif()

set(export_path "${WORK_DIR}/pe-preflop-action-ev-test.jsonl")
file(REMOVE "${export_path}")
execute_process(
    COMMAND "${PE_SOLVE}" --game holdem --range0 AsAh --range1 KcKd
        --iterations 2 --samples 2 --ev-samples 2 --report-rows 0
        --sb 1 --bb 2
        --ev-output "${export_path}"
    RESULT_VARIABLE solve_result
    OUTPUT_VARIABLE solve_output
    ERROR_VARIABLE solve_error)
if(NOT solve_result EQUAL 0)
    message(FATAL_ERROR "EV export solve failed: ${solve_error}${solve_output}")
endif()
if(NOT EXISTS "${export_path}")
    message(FATAL_ERROR "EV export did not create its JSONL output")
endif()

file(STRINGS "${export_path}" records)
set(decision_count 0)
set(decision_keys)
set(manifest_found FALSE)
set(summary_found FALSE)
set(fold_seen FALSE)
foreach(record IN LISTS records)
    string(JSON record_type ERROR_VARIABLE json_error GET "${record}" record)
    if(json_error)
        message(FATAL_ERROR "Invalid JSONL record: ${json_error}: ${record}")
    endif()
    if(record_type STREQUAL "manifest")
        set(manifest_found TRUE)
        string(JSON schema GET "${record}" schema)
        string(JSON compatible GET "${record}" trainer_compatible)
        string(JSON context_complete GET "${record}" context_identity_complete)
        string(JSON untrained_policy GET "${record}" untrained_infoset_policy)
        string(JSON units GET "${record}" units)
        if(NOT schema STREQUAL "pe-preflop-action-ev/v1" OR compatible OR
           context_complete OR NOT untrained_policy STREQUAL "uniform" OR
           NOT units STREQUAL "big_blinds")
            message(FATAL_ERROR "EV manifest misstates its schema or provenance: ${record}")
        endif()
    elseif(record_type STREQUAL "decision")
        math(EXPR decision_count "${decision_count} + 1")
        string(JSON decision_key GET "${record}" infoset_key)
        list(FIND decision_keys "${decision_key}" duplicate_index)
        if(NOT duplicate_index EQUAL -1)
            message(FATAL_ERROR "EV export duplicated infoset ${decision_key}")
        endif()
        list(APPEND decision_keys "${decision_key}")
        string(JSON action_count LENGTH "${record}" actions)
        if(action_count LESS 1)
            message(FATAL_ERROR "EV decision has no legal actions: ${record}")
        endif()
        string(JSON first_ev GET "${record}" actions 0 ev_bb)
        string(JSON first_stderr GET "${record}" actions 0 standard_error_bb)
        string(JSON first_samples GET "${record}" actions 0 samples)
        if(first_ev STREQUAL "null" OR first_stderr STREQUAL "null" OR
           first_samples LESS 2)
            message(FATAL_ERROR "EV decision is missing estimates or uncertainty: ${record}")
        endif()
        string(JSON pot_bb GET "${record}" pot_bb)
        string(JSON to_call_bb GET "${record}" to_call_bb)
        if((NOT pot_bb EQUAL 1.5 AND NOT pot_bb EQUAL 51) OR
           (NOT to_call_bb EQUAL 1.0 AND NOT to_call_bb EQUAL 50))
            message(FATAL_ERROR "Money fields are not normalized by the configured big blind: ${record}")
        endif()
        string(JSON action_count LENGTH "${record}" actions)
        math(EXPR last_action "${action_count} - 1")
        foreach(action_index RANGE 0 ${last_action})
            string(JSON descriptor GET "${record}" actions ${action_index} descriptor)
            string(TOLOWER "${descriptor}" descriptor_lower)
            if(descriptor_lower STREQUAL "fold")
                string(JSON fold_ev GET "${record}" actions ${action_index} ev_bb)
                if(NOT fold_ev EQUAL -0.5 AND NOT fold_ev EQUAL -1)
                    message(FATAL_ERROR "Fold EV is not normalized by the configured big blind: ${record}")
                endif()
                set(fold_seen TRUE)
            endif()
        endforeach()
    elseif(record_type STREQUAL "summary")
        set(summary_found TRUE)
        string(JSON complete GET "${record}" scope_complete)
        if(NOT complete)
            message(FATAL_ERROR "Uncapped test export should declare its scope complete")
        endif()
    endif()
endforeach()
if(NOT manifest_found OR NOT summary_found OR decision_count EQUAL 0 OR NOT fold_seen)
    message(FATAL_ERROR "EV JSONL is missing its manifest, rows, or summary")
endif()

set(capped_path "${WORK_DIR}/pe-preflop-action-ev-capped-test.jsonl")
execute_process(
    COMMAND "${PE_SOLVE}" --game holdem --range0 AsAh --range1 KcKd
        --iterations 2 --samples 2 --ev-samples 2 --report-rows 1
        --ev-output "${capped_path}"
    RESULT_VARIABLE capped_result
    OUTPUT_VARIABLE capped_output
    ERROR_VARIABLE capped_error)
if(NOT capped_result EQUAL 0)
    message(FATAL_ERROR "Capped EV export failed: ${capped_error}${capped_output}")
endif()
file(STRINGS "${capped_path}" capped_records)
foreach(record IN LISTS capped_records)
    string(JSON record_type GET "${record}" record)
    if(record_type STREQUAL "summary")
        string(JSON complete GET "${record}" scope_complete)
        string(JSON rows GET "${record}" emitted_rows)
        if(complete OR NOT rows EQUAL 1)
            message(FATAL_ERROR "Capped EV export has incorrect coverage metadata: ${record}")
        endif()
    endif()
endforeach()

set(unknown_path "${WORK_DIR}/pe-preflop-action-ev-unknown-scope-test.jsonl")
execute_process(
    COMMAND "${PE_SOLVE}" --game holdem --range0 100% --range1 100%
        --street flop --board AsKd2c --pot 4 --to-act 0
        --iterations 3000 --samples 2
        --ev-samples 2 --report-rows 0 --desc-limit 1
        --query-board AsKd2c --ev-output "${unknown_path}"
    RESULT_VARIABLE unknown_result
    OUTPUT_VARIABLE unknown_output
    ERROR_VARIABLE unknown_error)
if(NOT unknown_result EQUAL 0)
    message(FATAL_ERROR "Bounded-description board query failed: ${unknown_error}${unknown_output}")
endif()
file(STRINGS "${unknown_path}" unknown_records)
set(unknown_summary_found FALSE)
foreach(record IN LISTS unknown_records)
    string(JSON record_type GET "${record}" record)
    if(record_type STREQUAL "summary")
        set(unknown_summary_found TRUE)
        string(JSON complete GET "${record}" scope_complete)
        if(complete)
            message(FATAL_ERROR "Board query claimed completeness with missing descriptions: ${record}")
        endif()
    endif()
endforeach()
if(NOT unknown_summary_found)
    message(FATAL_ERROR "Bounded-description query is missing its summary")
endif()

execute_process(
    COMMAND "${PE_SOLVE}" --game holdem --range0 AsAh --range1 KcKd
        --iterations 1 --ev-samples 0 --ev-output "${export_path}"
    RESULT_VARIABLE disabled_result
    OUTPUT_QUIET ERROR_QUIET)
if(disabled_result EQUAL 0)
    message(FATAL_ERROR "EV output must reject disabled action-value sampling")
endif()
