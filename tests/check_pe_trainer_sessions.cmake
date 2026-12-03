set(solution "${WORK_DIR}/trainer_strategy.pe_sol")
set(answers "${WORK_DIR}/trainer_answers.txt")
file(WRITE "${answers}" "0\n")

execute_process(
    COMMAND "${FIXTURE_WRITER}" "${solution}"
    RESULT_VARIABLE fixture_result
    ERROR_VARIABLE fixture_error)
if(NOT fixture_result EQUAL 0)
    message(FATAL_ERROR "Unable to create trainer fixture: ${fixture_error}")
endif()

foreach(mode IN ITEMS frequency economic mix-practice)
    set(session "${WORK_DIR}/trainer_${mode}.json")
    execute_process(
        COMMAND "${TRAINER}"
            --solution "${solution}"
            --rounds 1
            --seed 123
            --scoring-mode "${mode}"
            --session-json "${session}"
        INPUT_FILE "${answers}"
        RESULT_VARIABLE trainer_result
        OUTPUT_VARIABLE trainer_output
        ERROR_VARIABLE trainer_error)
    if(NOT trainer_result EQUAL 0)
        message(FATAL_ERROR
            "Trainer failed in ${mode} mode (${trainer_result}): ${trainer_error}${trainer_output}")
    endif()
    file(READ "${session}" report)
    if(NOT report MATCHES "\\\"schema\\\":\\\"pe-trainer-session/v2\\\"")
        message(FATAL_ERROR "${mode} session schema is not v2: ${report}")
    endif()
endforeach()

file(READ "${WORK_DIR}/trainer_frequency.json" frequency_report)
foreach(expected IN ITEMS
        "\\\"contexts\\\":1"
        "\\\"single_sample_contexts\\\":1"
        "\\\"observed_contexts\\\":1"
        "\\\"coverage_rate\\\":1"
        "\\\"mean_total_variation\\\":0\\.30")
    if(NOT frequency_report MATCHES "${expected}")
        message(FATAL_ERROR "Frequency report missing ${expected}: ${frequency_report}")
    endif()
endforeach()

file(READ "${WORK_DIR}/trainer_economic.json" economic_report)
foreach(expected IN ITEMS
        "\\\"enabled\\\":true"
        "\\\"answered_decisions\\\":1"
        "\\\"conditional_ev_decisions\\\":0"
        "\\\"unknown_ev_rows\\\":1"
        "\\\"ev_coverage_rate\\\":0"
        "\\\"estimated_ev_loss_sum\\\":null"
        "\\\"mean_ev_loss_per_scored_decision\\\":null"
        "\\\"economic_classification\\\":\\\"ev_unavailable\\\""
        "\\\"estimated_ev_loss\\\":null")
    if(NOT economic_report MATCHES "${expected}")
        message(FATAL_ERROR "Economic report missing ${expected}: ${economic_report}")
    endif()
endforeach()

file(READ "${WORK_DIR}/trainer_mix-practice.json" mix_report)
foreach(expected IN ITEMS
        "\\\"sampled_target_actions\\\":1"
        "\\\"economic_classification\\\":\\\"not_requested\\\"")
    if(NOT mix_report MATCHES "${expected}")
        message(FATAL_ERROR "Mix report missing ${expected}: ${mix_report}")
    endif()
endforeach()

file(REMOVE "${solution}" "${answers}"
    "${WORK_DIR}/trainer_frequency.json"
    "${WORK_DIR}/trainer_economic.json"
    "${WORK_DIR}/trainer_mix-practice.json")
