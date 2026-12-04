if(NOT DEFINED PE_TRANSFER_REPORT OR NOT DEFINED WORK_DIR)
    message(FATAL_ERROR "PE_TRANSFER_REPORT and WORK_DIR are required")
endif()

file(MAKE_DIRECTORY "${WORK_DIR}")
set(input_path "${WORK_DIR}/input.json")
set(hash "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef")
set(context_common "\"version\":1,\"game_id\":1,\"variant_id\":1,\"deck_card_count\":52,\"street_id\":0,\"acting_seat\":0,\"seat_count\":2,\"board_card_count\":0,\"board_mask\":0")
set(context_hashes "\"decision_context_hash\":\"${hash}\",\"canonical_game_hash\":\"${hash}\",\"game_tree_hash\":\"${hash}\",\"frozen_policy_hash\":\"${hash}\",\"ordered_history_hash\":\"${hash}\",\"seat_state_hash\":\"${hash}\",\"pot_commitments_stacks_hash\":\"${hash}\",\"rules_hash\":\"${hash}\",\"payoff_hash\":\"${hash}\",\"rake_hash\":\"${hash}\",\"antes_hash\":\"${hash}\",\"legal_actions_hash\":\"${hash}\",\"range_provenance_hash\":\"${hash}\",\"chance_provenance_hash\":\"${hash}\"")
file(WRITE "${input_path}"
    "{\"schema\":\"pe-preflop-transfer-input/v1\",\"source_limper_count\":0,\"target_limper_count\":1,\"mapping_hash\":\"${hash}\",\"uncertainty_multiplier\":1.96,"
    "\"source_context\":{${context_common},\"legal_action_count\":2,${context_hashes}},"
    "\"target_context\":{${context_common},\"legal_action_count\":3,${context_hashes}},"
    "\"source_actions\":[{\"descriptor\":\"fold\",\"probability\":0.5},{\"descriptor\":\"raise_to:3.5bb\",\"probability\":0.5}],"
    "\"target_actions\":[{\"descriptor\":\"fold\",\"probability\":0.2,\"ev_bb\":-1,\"standard_error_bb\":0.1},{\"descriptor\":\"call\",\"probability\":0.3,\"ev_bb\":0,\"standard_error_bb\":0.1},{\"descriptor\":\"raise_to:4bb\",\"probability\":0.5,\"ev_bb\":1,\"standard_error_bb\":0.1}],"
    "\"source_to_target_action\":[0,2]}\n")

execute_process(
    COMMAND "${PE_TRANSFER_REPORT}" --input "${input_path}"
    RESULT_VARIABLE report_result
    OUTPUT_VARIABLE report_output
    ERROR_VARIABLE report_error)
if(NOT report_result EQUAL 0)
    message(FATAL_ERROR "transfer report failed: ${report_error}")
endif()
string(JSON schema GET "${report_output}" schema)
string(JSON scope GET "${report_output}" scope)
string(JSON reach_type TYPE "${report_output}" reach_weight)
string(JSON delta GET "${report_output}" target_native_minus_transferred_value_bb)
string(JSON regret GET "${report_output}" transferred_best_action_regret_bb)
string(JSON limpers GET "${report_output}" target_limper_count)
if(NOT schema STREQUAL "pe-preflop-transfer-result/v1" OR
   NOT scope STREQUAL "one_decision_combo_conditional" OR
   NOT reach_type STREQUAL "NULL" OR NOT limpers EQUAL 1 OR
   delta LESS 0.29 OR delta GREATER 0.31 OR
   regret LESS 0.99 OR regret GREATER 1.01)
    message(FATAL_ERROR "transfer report has incorrect scope or values: ${report_output}")
endif()

set(invalid_path "${WORK_DIR}/invalid-input.json")
file(WRITE "${invalid_path}" "{\"schema\":\"pe-preflop-transfer-input/v2\"}\n")
execute_process(
    COMMAND "${PE_TRANSFER_REPORT}" --input "${invalid_path}"
    RESULT_VARIABLE invalid_result
    OUTPUT_QUIET ERROR_QUIET)
if(invalid_result EQUAL 0)
    message(FATAL_ERROR "transfer report accepted an unsupported input schema")
endif()
