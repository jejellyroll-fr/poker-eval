if(NOT DEFINED PE_SOLVE OR NOT DEFINED WORK_DIR)
    message(FATAL_ERROR "PE_SOLVE and WORK_DIR are required")
endif()

file(MAKE_DIRECTORY "${WORK_DIR}/pe-preflop-splash-root")
set(report "${WORK_DIR}/pe-preflop-splash-root/report.json")

# SB 0.5, BB 1 and a room-funded 10 BB splash: no seat post, no tree.
execute_process(
    COMMAND "${PE_SOLVE}"
        --game holdem --players 2 --iterations 1 --samples 1
        --br-samples 1 --ev-samples 2 --algorithm external-mccfr
        --backend cpu_ref --precision f64 --threads 1 --target-mbb 0
        --seed 123 --max-ram 512 --desc-limit 64 --report-rows 0
        --sb 0.5 --bb 1 --range0 AsAh --range1 KcKd
        --stack 100 --stack 100 --root-dead-money 10 --output "${report}"
    RESULT_VARIABLE solve_result
    OUTPUT_VARIABLE solve_stdout
    ERROR_VARIABLE solve_stderr)
if(NOT solve_result EQUAL 0)
    message(FATAL_ERROR "splash solve failed: ${solve_stdout}${solve_stderr}")
endif()

file(READ "${report}" report_json)
string(JSON root_source GET "${report_json}" root source)
string(JSON root_pot GET "${report_json}" root pot)
string(JSON dead_money GET "${report_json}" root dead_money)
string(JSON min_raise GET "${report_json}" root min_raise)
string(JSON actor GET "${report_json}" root first_to_act)
string(JSON post0 GET "${report_json}" root posts 0)
string(JSON post1 GET "${report_json}" root posts 1)
string(JSON stack0 GET "${report_json}" root stacks 0)
string(JSON stack1 GET "${report_json}" root stacks 1)
if(NOT root_source STREQUAL "blinds" OR NOT root_pot STREQUAL "11.5" OR
   NOT dead_money STREQUAL "10" OR NOT min_raise STREQUAL "1" OR
   NOT actor STREQUAL "0" OR NOT post0 STREQUAL "0.5" OR
   NOT post1 STREQUAL "1" OR NOT stack0 STREQUAL "100" OR
   NOT stack1 STREQUAL "100")
    message(FATAL_ERROR "splash root is not SB 0.5 + BB 1 + 10: ${report_json}")
endif()

# A negative amount is not a splash.
execute_process(
    COMMAND "${PE_SOLVE}" --game holdem --players 2 --iterations 1
        --range0 AsAh --range1 KcKd --root-dead-money -5
    RESULT_VARIABLE negative_result
    OUTPUT_QUIET ERROR_QUIET)
if(negative_result EQUAL 0)
    message(FATAL_ERROR "solver accepted a negative splash")
endif()

# An exact best response can never measure a splash root.  Only a river root
# enumerates its deals, and a postflop root refuses a splash, so a splash root
# always deals by sampling.  The tool must fail and write no report rather
# than measure something else.  The zero-splash case fails for the same
# reason, which shows the refusal comes from the preflop lane, not the splash.
foreach(splash 0 10)
    set(exact_report "${WORK_DIR}/pe-preflop-splash-root/exact-${splash}.json")
    execute_process(
        COMMAND "${PE_SOLVE}" --game holdem --players 2 --iterations 1
            --samples 1 --br-samples 1 --ev-samples 2
            --algorithm external-mccfr --backend cpu_ref --precision f64
            --threads 1 --target-mbb 0 --seed 123 --max-ram 512
            --desc-limit 64 --report-rows 0 --sb 0.5 --bb 1
            --range0 AsAh --range1 KcKd --stack 100 --stack 100
            --root-dead-money ${splash} --br-mode exact
            --output "${exact_report}"
        RESULT_VARIABLE exact_result
        OUTPUT_VARIABLE exact_stdout
        ERROR_VARIABLE exact_stderr)
    if(exact_result EQUAL 0)
        message(FATAL_ERROR
            "--br-mode exact finished on a splash ${splash} root: ${exact_stdout}")
    endif()
    if(NOT exact_stderr MATCHES "cannot enumerate the deals of this root")
        message(FATAL_ERROR
            "the refused exact run did not say the deals cannot be enumerated: ${exact_stderr}")
    endif()
    if(NOT exact_stderr MATCHES "Use --br-mode sampled or --br-mode auto")
        message(FATAL_ERROR
            "the refused exact run did not name the alternative modes: ${exact_stderr}")
    endif()
    if(EXISTS "${exact_report}")
        message(FATAL_ERROR
            "--br-mode exact wrote a report for a splash ${splash} root")
    endif()
endforeach()

# The same guard must not block a root whose deals CAN be enumerated.  A
# river root over equal-weight Hold'em ranges still measures exactly, and the
# report must say br_mode=exact.
set(river_report "${WORK_DIR}/pe-preflop-splash-root/river-exact.json")
execute_process(
    COMMAND "${PE_SOLVE}" --game holdem --players 2 --street river
        --board AhKs7d2c5s --pot 10 --stack 90 --stack 90
        --range0 QcQd --range1 JcJd --iterations 1 --samples 1
        --br-samples 1 --ev-samples 2 --algorithm external-mccfr
        --backend cpu_ref --precision f64 --threads 1 --target-mbb 0
        --seed 1 --max-ram 512 --desc-limit 64 --report-rows 0
        --br-mode exact --output "${river_report}"
    RESULT_VARIABLE river_result
    OUTPUT_VARIABLE river_stdout
    ERROR_VARIABLE river_stderr)
if(NOT river_result EQUAL 0)
    message(FATAL_ERROR
        "an enumerable river root refused --br-mode exact: ${river_stderr}")
endif()
if(NOT EXISTS "${river_report}")
    message(FATAL_ERROR "the exact river run wrote no report")
endif()
file(READ "${river_report}" river_json)
string(JSON river_br_mode ERROR_VARIABLE river_error GET
    "${river_json}" metrics br_mode)
if(river_error OR NOT river_br_mode STREQUAL "exact")
    message(FATAL_ERROR
        "the exact river run did not report br_mode=exact: ${river_json}")
endif()

# A postflop root posts nothing, so it cannot take an external splash.
execute_process(
    COMMAND "${PE_SOLVE}" --game holdem --players 2 --iterations 1
        --range0 AsAh --range1 KcKd --street flop --root-dead-money 5
    RESULT_VARIABLE postflop_result
    OUTPUT_QUIET ERROR_QUIET)
if(postflop_result EQUAL 0)
    message(FATAL_ERROR "solver accepted a splash on a postflop root")
endif()
