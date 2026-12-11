if(NOT DEFINED PE_SOLVE OR NOT DEFINED WORK_DIR)
    message(FATAL_ERROR "PE_SOLVE and WORK_DIR are required")
endif()

# Issue #586: a report or checkpoint built for one splash game must not be
# reused for another.  A room-funded splash changes only the root dead money,
# so every command-line option stays the same; the game identity has to carry
# the root, or a zero-splash policy would be accepted for a splash run.
set(dir "${WORK_DIR}/pe-preflop-checkpoint-identity")
file(MAKE_DIRECTORY "${dir}")

set(common
    --game holdem --players 2 --iterations 5 --samples 1
    --br-samples 1 --ev-samples 2 --algorithm external-mccfr
    --backend cpu_ref --precision f64 --threads 1 --target-mbb 0
    --seed 7 --max-ram 512 --desc-limit 64 --report-rows 0
    --sb 0.5 --bb 1 --range0 AsAh --range1 KcKd --stack 100 --stack 100)

function(run_solve output)
    execute_process(COMMAND "${PE_SOLVE}" ${common} ${ARGN} --output "${output}"
        RESULT_VARIABLE result
        OUTPUT_VARIABLE solve_stdout
        ERROR_VARIABLE solve_stderr)
    set(RUN_RESULT "${result}" PARENT_SCOPE)
    set(RUN_STDOUT "${solve_stdout}" PARENT_SCOPE)
    set(RUN_STDERR "${solve_stderr}" PARENT_SCOPE)
endfunction()

function(read_fingerprint report output)
    file(READ "${report}" report_json)
    string(JSON fingerprint ERROR_VARIABLE error GET "${report_json}" game_fingerprint)
    if(error)
        message(FATAL_ERROR "report has no game_fingerprint: ${report_json}")
    endif()
    set(${output} "${fingerprint}" PARENT_SCOPE)
endfunction()

# 1. The zero-splash game publishes an identity and can be checkpointed.
run_solve("${dir}/zero.json" --checkpoint "${dir}/zero.ckpt")
if(NOT RUN_RESULT EQUAL 0)
    message(FATAL_ERROR "zero-splash solve failed: ${RUN_STDOUT}${RUN_STDERR}")
endif()
read_fingerprint("${dir}/zero.json" zero_fp)
file(READ "${dir}/zero.json" zero_json)
string(JSON zero_dead GET "${zero_json}" root dead_money)
string(JSON zero_pot GET "${zero_json}" root pot)
if(NOT zero_dead STREQUAL "0" OR NOT zero_pot STREQUAL "1.5")
    message(FATAL_ERROR "zero-splash report does not name its own root: ${zero_json}")
endif()

# 2. The same game gives the same identity on a second run.
run_solve("${dir}/zero-repeat.json" --checkpoint "${dir}/zero-repeat.ckpt")
if(NOT RUN_RESULT EQUAL 0)
    message(FATAL_ERROR "repeated zero-splash solve failed: ${RUN_STDERR}")
endif()
read_fingerprint("${dir}/zero-repeat.json" zero_repeat_fp)
if(NOT zero_fp STREQUAL zero_repeat_fp)
    message(FATAL_ERROR "the same game produced two identities: ${zero_fp} and ${zero_repeat_fp}")
endif()

# 3. The 10 BB splash is a different game, so its identity must differ.
run_solve("${dir}/splash.json" --root-dead-money 10 --checkpoint "${dir}/splash.ckpt")
if(NOT RUN_RESULT EQUAL 0)
    message(FATAL_ERROR "splash solve failed: ${RUN_STDOUT}${RUN_STDERR}")
endif()
read_fingerprint("${dir}/splash.json" splash_fp)
file(READ "${dir}/splash.json" splash_json)
string(JSON splash_dead GET "${splash_json}" root dead_money)
if(NOT splash_dead STREQUAL "10")
    message(FATAL_ERROR "splash report does not name its 10 BB dead money: ${splash_json}")
endif()
if(zero_fp STREQUAL splash_fp)
    message(FATAL_ERROR "zero-splash and 10 BB reports share the identity ${zero_fp}")
endif()

# 4. The zero-splash checkpoint resumes the same game.
run_solve("${dir}/zero-resumed.json" --resume "${dir}/zero.ckpt")
if(NOT RUN_RESULT EQUAL 0)
    message(FATAL_ERROR "the same game did not resume: ${RUN_STDOUT}${RUN_STDERR}")
endif()
if(NOT RUN_STDOUT MATCHES "resumed_checkpoint=1")
    message(FATAL_ERROR "resume did not report resumed_checkpoint=1: ${RUN_STDOUT}")
endif()

# 5. It must refuse the 10 BB splash game.
run_solve("${dir}/splash-resume.json" --root-dead-money 10
    --resume "${dir}/zero.ckpt")
if(RUN_RESULT EQUAL 0)
    message(FATAL_ERROR "a zero-splash checkpoint was reused for a 10 BB splash")
endif()
if(NOT RUN_STDERR MATCHES "different game")
    message(FATAL_ERROR "the refused resume did not say why: ${RUN_STDERR}")
endif()
if(EXISTS "${dir}/splash-resume.json")
    message(FATAL_ERROR "a refused resume still wrote a report")
endif()

# 6. It must refuse any other splash amount too.
run_solve("${dir}/small-splash-resume.json" --root-dead-money 0.5
    --resume "${dir}/zero.ckpt")
if(RUN_RESULT EQUAL 0)
    message(FATAL_ERROR "a zero-splash checkpoint was reused for a 0.5 BB splash")
endif()

# 7. The splash checkpoint must not come back to the zero-splash game.
run_solve("${dir}/zero-from-splash.json" --resume "${dir}/splash.ckpt")
if(RUN_RESULT EQUAL 0)
    message(FATAL_ERROR "a 10 BB splash checkpoint was reused for the zero-splash game")
endif()

# 8. The rest of the root is part of the identity as well: a changed stack
#    or range is a different game even at the same splash.
run_solve("${dir}/stack.json" --stack 50 --stack 50 --resume "${dir}/zero.ckpt")
if(RUN_RESULT EQUAL 0)
    message(FATAL_ERROR "a checkpoint was reused for a different stack")
endif()
run_solve("${dir}/range.json" --range0 KsKh --resume "${dir}/zero.ckpt")
if(RUN_RESULT EQUAL 0)
    message(FATAL_ERROR "a checkpoint was reused for different ranges")
endif()

# 9. The EV export carries the same fingerprint as its report, and a different
#    splash game gets a different one.  The sweep refuses a report and an EV
#    export that name different games (see test_splash_sensitivity.py).
function(read_ev_identity export output)
    file(STRINGS "${export}" records)
    set(found FALSE)
    foreach(record IN LISTS records)
        string(JSON record_type ERROR_VARIABLE error GET "${record}" record)
        if(error)
            message(FATAL_ERROR "invalid EV JSONL record: ${record}")
        endif()
        if(record_type STREQUAL "manifest")
            if(found)
                message(FATAL_ERROR "EV export has more than one manifest")
            endif()
            set(found TRUE)
            string(JSON identity GET "${record}" context_identity)
            string(JSON kind GET "${record}" context_identity_kind)
            if(NOT kind STREQUAL "game_fingerprint")
                message(FATAL_ERROR "EV manifest identity is not a game fingerprint: ${record}")
            endif()
            set(${output} "${identity}" PARENT_SCOPE)
        endif()
    endforeach()
    if(NOT found)
        message(FATAL_ERROR "EV export has no manifest: ${export}")
    endif()
endfunction()

run_solve("${dir}/ev-zero.json" --ev-output "${dir}/ev-zero.jsonl")
if(NOT RUN_RESULT EQUAL 0)
    message(FATAL_ERROR "zero-splash EV solve failed: ${RUN_STDOUT}${RUN_STDERR}")
endif()
read_fingerprint("${dir}/ev-zero.json" ev_zero_fp)
read_ev_identity("${dir}/ev-zero.jsonl" ev_zero_identity)
if(NOT ev_zero_identity STREQUAL ev_zero_fp)
    message(FATAL_ERROR "EV export names ${ev_zero_identity}, report names ${ev_zero_fp}")
endif()

run_solve("${dir}/ev-splash.json" --root-dead-money 10
    --ev-output "${dir}/ev-splash.jsonl")
if(NOT RUN_RESULT EQUAL 0)
    message(FATAL_ERROR "10 BB EV solve failed: ${RUN_STDOUT}${RUN_STDERR}")
endif()
read_fingerprint("${dir}/ev-splash.json" ev_splash_fp)
read_ev_identity("${dir}/ev-splash.jsonl" ev_splash_identity)
if(NOT ev_splash_identity STREQUAL ev_splash_fp)
    message(FATAL_ERROR "EV export names ${ev_splash_identity}, report names ${ev_splash_fp}")
endif()
if(ev_zero_identity STREQUAL ev_splash_identity)
    message(FATAL_ERROR "the zero-splash and 10 BB EV exports share the identity ${ev_zero_identity}")
endif()

message(STATUS "checkpoint identity: zero=${zero_fp} splash=${splash_fp}")
