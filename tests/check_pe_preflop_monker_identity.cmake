if(NOT DEFINED PE_SOLVE OR NOT DEFINED WORK_DIR OR NOT DEFINED PYTHON3 OR
   NOT DEFINED MONKER_MAKER)
    message(FATAL_ERROR
        "PE_SOLVE, WORK_DIR, PYTHON3 and MONKER_MAKER are required")
endif()

# Issue #586: a native Monker tree is seated from its own header, so the
# header's posts and dead money are part of the game.  Importing the same
# header again must name the same game, and changing either field must name a
# different one.  Without this a strategy solved from one header could be
# reused for another table.
set(dir "${WORK_DIR}/pe-preflop-monker-identity")
file(MAKE_DIRECTORY "${dir}")

function(make_tree output committed dead_money stack)
    execute_process(
        COMMAND "${PYTHON3}" "${MONKER_MAKER}"
            --output "${output}" --players 2 --committed "${committed}"
            --dead-money "${dead_money}" --stack "${stack}"
        RESULT_VARIABLE result
        OUTPUT_VARIABLE stdout
        ERROR_VARIABLE stderr)
    if(NOT result EQUAL 0 OR NOT EXISTS "${output}")
        message(FATAL_ERROR "could not write ${output}: ${stdout}${stderr}")
    endif()
endfunction()

function(solve_tree tree report)
    execute_process(
        COMMAND "${PE_SOLVE}" --game holdem --players 2
            --tree "${tree}" --range0 AA --range1 KK
            --iterations 1 --samples 1 --br-samples 1 --ev-samples 2
            --algorithm external-mccfr --backend cpu_ref --precision f64
            --threads 1 --target-mbb 0 --seed 7 --max-ram 512
            --desc-limit 64 --report-rows 0 --output "${report}"
        RESULT_VARIABLE result
        OUTPUT_VARIABLE stdout
        ERROR_VARIABLE stderr)
    if(NOT result EQUAL 0)
        message(FATAL_ERROR "the solve of ${tree} failed: ${stdout}${stderr}")
    endif()
endfunction()

function(read_report report prefix)
    file(READ "${report}" json)
    string(JSON fingerprint ERROR_VARIABLE error GET "${json}" game_fingerprint)
    if(error OR NOT fingerprint)
        message(FATAL_ERROR "no game_fingerprint in ${report}: ${json}")
    endif()
    string(JSON post0 GET "${json}" root posts 0)
    string(JSON post1 GET "${json}" root posts 1)
    string(JSON dead GET "${json}" root dead_money)
    string(JSON stack0 GET "${json}" root stacks 0)
    set(${prefix}_fingerprint "${fingerprint}" PARENT_SCOPE)
    set(${prefix}_post0 "${post0}" PARENT_SCOPE)
    set(${prefix}_post1 "${post1}" PARENT_SCOPE)
    set(${prefix}_dead "${dead}" PARENT_SCOPE)
    set(${prefix}_stack0 "${stack0}" PARENT_SCOPE)
endfunction()

make_tree("${dir}/base.tree" "1000,2000" 0 10000)
# A second file with the same bytes: the identity must follow the header, not
# the path it was imported from.
make_tree("${dir}/imported-again.tree" "1000,2000" 0 10000)
# Same big-blind gap, larger posts: 0.6 / 1.1 instead of 0.5 / 1.
make_tree("${dir}/posts.tree" "1200,2200" 0 10000)
# Same posts, 1 BB of dead money in the header.
make_tree("${dir}/dead.tree" "1000,2000" 2000 10000)
# Same posts and dead money, twice the header stack: 10 BB instead of 5.
make_tree("${dir}/stacks.tree" "1000,2000" 0 20000)
# A negative dead-money field is not a splash of zero.
make_tree("${dir}/negative.tree" "1000,2000" -2000 10000)

solve_tree("${dir}/base.tree" "${dir}/base.json")
solve_tree("${dir}/imported-again.tree" "${dir}/imported-again.json")
solve_tree("${dir}/posts.tree" "${dir}/posts.json")
solve_tree("${dir}/dead.tree" "${dir}/dead.json")
solve_tree("${dir}/stacks.tree" "${dir}/stacks.json")

read_report("${dir}/base.json" base)
read_report("${dir}/imported-again.json" again)
read_report("${dir}/posts.json" posts)
read_report("${dir}/dead.json" dead)
read_report("${dir}/stacks.json" stacks)

# 0. The header's file units convert to big blinds.  1000/2000 posts are
#    0.5/1 BB, 2000 dead money is 1 BB and a 10000 stack is 5 BB, so a dead
#    money scaled apart from the posts or the stacks cannot pass.
if(NOT base_post0 STREQUAL "0.5" OR NOT base_post1 STREQUAL "1" OR
   NOT base_dead STREQUAL "0" OR NOT base_stack0 STREQUAL "5")
    message(FATAL_ERROR
        "base header read as posts ${base_post0}/${base_post1} dead ${base_dead} stack ${base_stack0}; want 0.5/1, dead 0, stack 5")
endif()
if(NOT dead_post0 STREQUAL "0.5" OR NOT dead_post1 STREQUAL "1" OR
   NOT dead_dead STREQUAL "1" OR NOT dead_stack0 STREQUAL "5")
    message(FATAL_ERROR
        "dead-money header read as posts ${dead_post0}/${dead_post1} dead ${dead_dead} stack ${dead_stack0}; want 0.5/1, dead 1, stack 5")
endif()

# 1. The same header, imported again, names the same game.
if(NOT base_fingerprint STREQUAL again_fingerprint)
    message(FATAL_ERROR
        "the same header imported twice named two games: ${base_fingerprint} and ${again_fingerprint}")
endif()

# 2. A changed post is a different game, and the change reached the root.
if(NOT posts_post0 GREATER base_post0 OR NOT posts_post1 GREATER base_post1)
    message(FATAL_ERROR
        "the posts header did not reach the root: base ${base_post0}/${base_post1}, posts ${posts_post0}/${posts_post1}")
endif()
if(base_fingerprint STREQUAL posts_fingerprint)
    message(FATAL_ERROR
        "a changed header post kept the identity ${base_fingerprint}")
endif()

# 3. Changed dead money is a different game, and it reached the root.
if(NOT dead_dead GREATER base_dead)
    message(FATAL_ERROR
        "the dead-money header did not reach the root: base ${base_dead}, dead ${dead_dead}")
endif()
if(base_fingerprint STREQUAL dead_fingerprint)
    message(FATAL_ERROR
        "a changed header dead money kept the identity ${base_fingerprint}")
endif()

# 4. A changed stack is a different game, and it reached the root.
if(NOT stacks_stack0 GREATER base_stack0)
    message(FATAL_ERROR
        "the stack header did not reach the root: base ${base_stack0}, stacks ${stacks_stack0}")
endif()
if(base_fingerprint STREQUAL stacks_fingerprint)
    message(FATAL_ERROR
        "a changed header stack kept the identity ${base_fingerprint}")
endif()

# 5. A negative dead-money field fails closed, with no report.
execute_process(
    COMMAND "${PE_SOLVE}" --game holdem --players 2
        --tree "${dir}/negative.tree" --range0 AA --range1 KK
        --iterations 1 --samples 1 --br-samples 1 --ev-samples 2
        --algorithm external-mccfr --backend cpu_ref --precision f64
        --threads 1 --target-mbb 0 --seed 7 --max-ram 512
        --desc-limit 64 --report-rows 0 --output "${dir}/negative.json"
    RESULT_VARIABLE negative_result
    OUTPUT_VARIABLE negative_stdout
    ERROR_VARIABLE negative_stderr)
if(negative_result EQUAL 0)
    message(FATAL_ERROR
        "a Monker header with negative dead money was seated: ${negative_stdout}")
endif()
if(NOT negative_stderr MATCHES "dead money")
    message(FATAL_ERROR
        "the negative dead money refusal did not name it: ${negative_stderr}")
endif()
if(EXISTS "${dir}/negative.json")
    message(FATAL_ERROR
        "a refused negative-dead-money tree still wrote a report")
endif()

message(STATUS
    "monker identity: base=${base_fingerprint} posts=${posts_fingerprint} dead=${dead_fingerprint} stacks=${stacks_fingerprint}")
