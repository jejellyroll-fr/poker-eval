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
    if(NOT report MATCHES "\\\"schema\\\":\\\"pe-trainer-session/v3\\\"")
        message(FATAL_ERROR "${mode} session schema is not v3: ${report}")
    endif()
endforeach()

# Verified evidence is tied to both the exact frozen solution bytes and a
# complete external context/action identity. The trainer must use its EVs.
file(SHA256 "${solution}" solution_hash)
set(evidence "${WORK_DIR}/trainer_ev_evidence.tsv")
set(ev_source "${WORK_DIR}/trainer_ev_source.json")
set(action_labels "${WORK_DIR}/trainer_action_labels.csv")
file(WRITE "${ev_source}" "{\"schema\":\"trainer-test-source/v1\",\"fixture\":\"frozen\"}\n")
file(SHA256 "${ev_source}" ev_source_hash)
file(WRITE "${action_labels}"
    "key,street,board,action,label,next_key,decision_context_hash\n"
    "0x1234,preflop,AsKdQc,0,call,0,sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n"
    "0x1234,preflop,AsKdQc,1,raise_to:2bb,0,sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n")
file(WRITE "${evidence}"
    "pe-trainer-ev-evidence/v1\n"
    "solution_sha256\tsha256:${solution_hash}\n"
    "units\tbb\n"
    "ev_provenance_sha256\tsha256:${ev_source_hash}\n"
    "ev_tolerance\t0.01\n"
    "uncertainty_multiplier\t1.96\n"
    "columns\trow\tinfoset_key\tdecision_context_hash\tfrozen_policy_hash\tlegal_actions_hash\taction_descriptors\tconditional_action_ev\taction_ev_standard_error\n"
    "row\t0x1234\tsha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\tsha256:${solution_hash}\tsha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\tcall|raise_to:2bb\t0.125|0.125\t0.001|0.001\n")
set(evidence_session "${WORK_DIR}/trainer_economic_evidence.json")
set(evidence_answers "${WORK_DIR}/trainer_evidence_answers.txt")
file(WRITE "${evidence_answers}" "1\n")
execute_process(
    COMMAND "${TRAINER}"
        --solution "${solution}"
        --rounds 1
        --seed 123
        --scoring-mode economic
        --labels "${action_labels}"
        --ev-evidence "${evidence}"
        --ev-source "${ev_source}"
        --session-json "${evidence_session}"
    INPUT_FILE "${evidence_answers}"
    RESULT_VARIABLE evidence_result
    OUTPUT_VARIABLE evidence_output
    ERROR_VARIABLE evidence_error)
if(NOT evidence_result EQUAL 0)
    message(FATAL_ERROR
        "Trainer rejected valid EV evidence (${evidence_result}): ${evidence_error}${evidence_output}")
endif()

# A .pe_sol stores action probabilities by index, so the EV sidecar alone
# cannot verify which semantic action each index means. Economic scoring must
# have an explicit per-infoset action map before it consumes those EVs.
execute_process(
    COMMAND "${TRAINER}"
        --solution "${solution}"
        --rounds 1
        --scoring-mode economic
        --ev-evidence "${evidence}"
        --ev-source "${ev_source}"
    RESULT_VARIABLE no_labels_result
    OUTPUT_QUIET
    ERROR_VARIABLE no_labels_error)
if(no_labels_result EQUAL 0 OR
   NOT no_labels_error MATCHES "--ev-evidence requires --labels")
    message(FATAL_ERROR
        "Trainer accepted EV evidence without an action map: ${no_labels_error}")
endif()

# Action labels are not enough if they describe a different decision context.
file(WRITE "${WORK_DIR}/trainer_context_mismatch_labels.csv"
    "key,street,board,action,label,next_key,decision_context_hash\n"
    "0x1234,preflop,AsKdQc,0,call,0,sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc\n"
    "0x1234,preflop,AsKdQc,1,raise_to:2bb,0,sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc\n")
execute_process(
    COMMAND "${TRAINER}"
        --solution "${solution}"
        --rounds 1
        --scoring-mode economic
        --labels "${WORK_DIR}/trainer_context_mismatch_labels.csv"
        --ev-evidence "${evidence}"
        --ev-source "${ev_source}"
    INPUT_FILE "${evidence_answers}"
    RESULT_VARIABLE context_mismatch_result
    OUTPUT_QUIET
    ERROR_QUIET)
if(context_mismatch_result EQUAL 0)
    message(FATAL_ERROR "Trainer accepted EV evidence with a mismatched decision context")
endif()

# An evidence map must contain exactly one label for every legal action. A
# duplicate index or an out-of-range extra row makes the source order
# ambiguous and must not be resolved by taking the first matching row.
foreach(invalid_map IN ITEMS duplicate extra)
    set(invalid_labels "${WORK_DIR}/trainer_${invalid_map}_labels.csv")
    file(WRITE "${invalid_labels}"
        "key,street,board,action,label,next_key,decision_context_hash\n")
    file(APPEND "${invalid_labels}"
        "0x1234,preflop,AsKdQc,0,call,0,sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n")
    if(invalid_map STREQUAL "duplicate")
        file(APPEND "${invalid_labels}"
            "0x1234,preflop,AsKdQc,0,call,0,sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n")
    endif()
    file(APPEND "${invalid_labels}"
        "0x1234,preflop,AsKdQc,1,raise_to:2bb,0,sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n")
    if(invalid_map STREQUAL "extra")
        file(APPEND "${invalid_labels}"
            "0x1234,preflop,AsKdQc,2,fold,0,sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n")
    endif()
    execute_process(
        COMMAND "${TRAINER}"
            --solution "${solution}"
            --rounds 1
            --scoring-mode economic
            --labels "${invalid_labels}"
            --ev-evidence "${evidence}"
            --ev-source "${ev_source}"
        INPUT_FILE "${evidence_answers}"
        RESULT_VARIABLE invalid_map_result
        OUTPUT_QUIET
        ERROR_QUIET)
    if(invalid_map_result EQUAL 0)
        message(FATAL_ERROR "Trainer accepted ${invalid_map} action map rows")
    endif()
endforeach()

file(WRITE "${WORK_DIR}/trainer_malformed_action_labels.csv"
    "key,street,board,action,label,next_key,decision_context_hash\n"
    "0x1234,preflop,AsKdQc,not-an-index,call,0,sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n"
    "0x1234,preflop,AsKdQc,1,raise_to:2bb,0,sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n")
execute_process(
    COMMAND "${TRAINER}"
        --solution "${solution}"
        --rounds 1
        --scoring-mode economic
        --labels "${WORK_DIR}/trainer_malformed_action_labels.csv"
        --ev-evidence "${evidence}"
        --ev-source "${ev_source}"
    INPUT_FILE "${evidence_answers}"
    RESULT_VARIABLE malformed_map_result
    OUTPUT_QUIET
    ERROR_QUIET)
if(malformed_map_result EQUAL 0)
    message(FATAL_ERROR "Trainer accepted a malformed action index")
endif()

file(READ "${evidence_session}" evidence_report)
foreach(expected IN ITEMS
        "\\\"schema\\\":\\\"pe-trainer-ev-evidence/v1\\\""
        "\\\"units\\\":\\\"bb\\\""
        "\\\"conditional_ev_decisions\\\":1"
        "\\\"within_tolerance\\\":1"
        "\\\"estimated_ev_loss_sum\\\":0"
        "\\\"decision_context_hash\\\":\\\"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\\\"")
    if(NOT evidence_report MATCHES "${expected}")
        message(FATAL_ERROR "Evidence session missing ${expected}: ${evidence_report}")
    endif()
endforeach()

# The 30% action is still economically acceptable when both actions have the
# same EV. A real EV gap is penalized, and overlapping uncertainty is explicit.
file(READ "${evidence}" evidence_template)
string(REPLACE "0.125|0.125" "0.25|0.1" loss_evidence "${evidence_template}")
set(loss_path "${WORK_DIR}/trainer_ev_loss.tsv")
file(WRITE "${loss_path}" "${loss_evidence}")
set(loss_session "${WORK_DIR}/trainer_economic_loss.json")
execute_process(
    COMMAND "${TRAINER}" --solution "${solution}" --rounds 1 --seed 123
        --scoring-mode economic --labels "${action_labels}"
        --ev-evidence "${loss_path}" --ev-source "${ev_source}"
        --session-json "${loss_session}"
    INPUT_FILE "${evidence_answers}"
    RESULT_VARIABLE loss_result OUTPUT_QUIET ERROR_VARIABLE loss_error)
if(NOT loss_result EQUAL 0)
    message(FATAL_ERROR "Trainer rejected valid EV loss evidence: ${loss_error}")
endif()
file(READ "${loss_session}" loss_report)
foreach(expected IN ITEMS
        "\\\"materially_worse\\\":1"
        "\\\"estimated_ev_loss_sum\\\":0\\.149")
    if(NOT loss_report MATCHES "${expected}")
        message(FATAL_ERROR "Economic loss report missing ${expected}: ${loss_report}")
    endif()
endforeach()

string(REPLACE "0.001|0.001" "0.2|0.2" uncertain_evidence "${loss_evidence}")
set(uncertain_path "${WORK_DIR}/trainer_ev_uncertain.tsv")
file(WRITE "${uncertain_path}" "${uncertain_evidence}")
set(uncertain_session "${WORK_DIR}/trainer_economic_uncertain.json")
execute_process(
    COMMAND "${TRAINER}" --solution "${solution}" --rounds 1 --seed 123
        --scoring-mode economic --labels "${action_labels}"
        --ev-evidence "${uncertain_path}" --ev-source "${ev_source}"
        --session-json "${uncertain_session}"
    INPUT_FILE "${evidence_answers}"
    RESULT_VARIABLE uncertain_result OUTPUT_QUIET ERROR_VARIABLE uncertain_error)
if(NOT uncertain_result EQUAL 0)
    message(FATAL_ERROR "Trainer rejected valid uncertain EV evidence: ${uncertain_error}")
endif()
file(READ "${uncertain_session}" uncertain_report)
if(NOT uncertain_report MATCHES "\\\"uncertain\\\":1")
    message(FATAL_ERROR "Uncertain EV classification was not reported: ${uncertain_report}")
endif()

# A sidecar copied from another solution is rejected before the drill starts.
file(WRITE "${WORK_DIR}/trainer_mismatch.tsv"
    "pe-trainer-ev-evidence/v1\n"
    "solution_sha256\tsha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd\n")
execute_process(
    COMMAND "${TRAINER}" --solution "${solution}" --rounds 1
        --scoring-mode economic --labels "${action_labels}"
        --ev-evidence "${WORK_DIR}/trainer_mismatch.tsv"
        --ev-source "${ev_source}"
    RESULT_VARIABLE mismatch_result
    OUTPUT_QUIET ERROR_QUIET)
if(mismatch_result EQUAL 0)
    message(FATAL_ERROR "Trainer accepted EV evidence for a different .pe_sol")
endif()

string(REPLACE "call|raise_to:2bb" "raise_to:2bb|call"
    wrong_actions_evidence "${evidence_template}")
set(wrong_actions_path "${WORK_DIR}/trainer_ev_wrong_actions.tsv")
file(WRITE "${wrong_actions_path}" "${wrong_actions_evidence}")
execute_process(
    COMMAND "${TRAINER}" --solution "${solution}" --rounds 1 --seed 123
        --scoring-mode economic --labels "${action_labels}"
        --ev-evidence "${wrong_actions_path}" --ev-source "${ev_source}"
    INPUT_FILE "${evidence_answers}"
    RESULT_VARIABLE wrong_actions_result OUTPUT_QUIET ERROR_QUIET)
if(wrong_actions_result EQUAL 0)
    message(FATAL_ERROR "Trainer accepted EV evidence with a mismatched legal action set")
endif()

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

# Repeated practice decisions at the same context are scored from the
# learner's observed distribution, separately from the target-frequency
# metric. Equal-valued actions incur no economic loss.
set(mix_evidence_answers "${WORK_DIR}/trainer_mix_evidence_answers.txt")
file(WRITE "${mix_evidence_answers}" "0\n1\n")
set(mix_evidence_session "${WORK_DIR}/trainer_mix_evidence.json")
execute_process(
    COMMAND "${TRAINER}" --solution "${solution}" --rounds 2 --seed 123
        --scoring-mode mix-practice --labels "${action_labels}"
        --ev-evidence "${evidence}" --ev-source "${ev_source}"
        --session-json "${mix_evidence_session}"
    INPUT_FILE "${mix_evidence_answers}"
    RESULT_VARIABLE mix_evidence_result
    OUTPUT_VARIABLE mix_evidence_output
    ERROR_VARIABLE mix_evidence_error)
if(NOT mix_evidence_result EQUAL 0)
    message(FATAL_ERROR
        "Trainer rejected repeated mix EV evidence (${mix_evidence_result}): ${mix_evidence_error}${mix_evidence_output}")
endif()
file(READ "${mix_evidence_session}" mix_evidence_report)
foreach(expected IN ITEMS
        "\"repeated_contexts_scored\":1"
        "\"within_tolerance\":1"
        "\"estimated_ev_loss_sum\":0")
    if(NOT mix_evidence_report MATCHES "${expected}")
        message(FATAL_ERROR
            "Observed mix EV report missing ${expected}: ${mix_evidence_report}")
    endif()
endforeach()

# A repeated distribution that always chooses the materially worse action is
# reported as economic loss, even when it is a valid mix-practice session.
set(mix_loss_answers "${WORK_DIR}/trainer_mix_loss_answers.txt")
file(WRITE "${mix_loss_answers}" "1\n1\n")
set(mix_loss_session "${WORK_DIR}/trainer_mix_loss.json")
execute_process(
    COMMAND "${TRAINER}" --solution "${solution}" --rounds 2 --seed 123
        --scoring-mode mix-practice --labels "${action_labels}"
        --ev-evidence "${loss_path}" --ev-source "${ev_source}"
        --session-json "${mix_loss_session}"
    INPUT_FILE "${mix_loss_answers}"
    RESULT_VARIABLE mix_loss_result
    OUTPUT_VARIABLE mix_loss_output
    ERROR_VARIABLE mix_loss_error)
if(NOT mix_loss_result EQUAL 0)
    message(FATAL_ERROR
        "Trainer rejected repeated mix loss evidence (${mix_loss_result}): ${mix_loss_error}${mix_loss_output}")
endif()
file(READ "${mix_loss_session}" mix_loss_report)
foreach(expected IN ITEMS
        "\"repeated_contexts_scored\":1"
        "\"materially_worse\":1"
        "\"estimated_ev_loss_sum\":0\.149")
    if(NOT mix_loss_report MATCHES "${expected}")
        message(FATAL_ERROR
            "Observed mix loss report missing ${expected}: ${mix_loss_report}")
    endif()
endforeach()

file(REMOVE "${solution}" "${answers}"
    "${WORK_DIR}/trainer_frequency.json"
    "${WORK_DIR}/trainer_economic.json"
    "${WORK_DIR}/trainer_mix-practice.json"
    "${mix_evidence_answers}" "${mix_evidence_session}"
    "${mix_loss_answers}" "${mix_loss_session}")
file(REMOVE "${evidence}" "${ev_source}" "${evidence_session}" "${evidence_answers}"
    "${action_labels}"
    "${WORK_DIR}/trainer_context_mismatch_labels.csv"
    "${loss_path}" "${loss_session}" "${uncertain_path}" "${uncertain_session}"
    "${WORK_DIR}/trainer_mismatch.tsv" "${wrong_actions_path}")
