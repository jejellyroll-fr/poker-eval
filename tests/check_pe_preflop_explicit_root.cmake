if(NOT DEFINED PE_SOLVE OR NOT DEFINED PE_TREE OR NOT DEFINED WORK_DIR)
    message(FATAL_ERROR "PE_SOLVE, PE_TREE, and WORK_DIR are required")
endif()

file(MAKE_DIRECTORY "${WORK_DIR}/pe-preflop-explicit-root")
set(tree "${WORK_DIR}/pe-preflop-explicit-root/tree.json")
set(report "${WORK_DIR}/pe-preflop-explicit-root/report.json")

execute_process(
    COMMAND "${PE_TREE}"
        --game holdem --players 2 --stack 20 --stack 20
        --first-to-act 0 --pot 2.5 --to-call 1 --raises 2.5
        --output "${tree}"
    RESULT_VARIABLE tree_result
    OUTPUT_VARIABLE tree_stdout
    ERROR_VARIABLE tree_stderr)
if(NOT tree_result EQUAL 0)
    message(FATAL_ERROR "tree builder failed: ${tree_stdout}${tree_stderr}")
endif()

execute_process(
    COMMAND "${PE_SOLVE}"
        --game holdem --players 2 --iterations 1 --samples 1
        --br-samples 1 --ev-samples 2 --algorithm external-mccfr
        --backend cpu_ref --precision f64 --threads 1 --target-mbb 0
        --seed 123 --max-ram 512 --desc-limit 64 --report-rows 0
        --sb 0.5 --bb 1 --range0 AsAh --range1 KcKd
        --stack 20 --tree "${tree}" --root-posts 0,1
        --root-dead-money 1.5 --output "${report}"
    RESULT_VARIABLE solve_result
    OUTPUT_VARIABLE solve_stdout
    ERROR_VARIABLE solve_stderr)
if(NOT solve_result EQUAL 0)
    message(FATAL_ERROR "solver failed: ${solve_stdout}${solve_stderr}")
endif()

file(READ "${report}" report_json)
string(JSON root_source GET "${report_json}" root source)
string(JSON root_pot GET "${report_json}" root pot)
string(JSON dead_money GET "${report_json}" root dead_money)
string(JSON actor GET "${report_json}" root first_to_act)
string(JSON post0 GET "${report_json}" root posts 0)
string(JSON post1 GET "${report_json}" root posts 1)
string(JSON stack0 GET "${report_json}" root stacks 0)
string(JSON stack1 GET "${report_json}" root stacks 1)
if(NOT root_source STREQUAL "explicit-posts" OR
   NOT root_pot STREQUAL "2.5" OR NOT dead_money STREQUAL "1.5" OR
   NOT actor STREQUAL "0" OR NOT post0 STREQUAL "0" OR
   NOT post1 STREQUAL "1" OR NOT stack0 STREQUAL "20" OR
   NOT stack1 STREQUAL "20")
    message(FATAL_ERROR "solver report has wrong explicit root: ${report_json}")
endif()

execute_process(
    COMMAND "${PE_SOLVE}"
        --game holdem --players 2 --iterations 1 --samples 1
        --tree "${tree}" --root-posts 0,1
    RESULT_VARIABLE incomplete_root_result
    OUTPUT_QUIET ERROR_QUIET)
if(incomplete_root_result EQUAL 0)
    message(FATAL_ERROR "solver accepted root posts without dead money")
endif()
