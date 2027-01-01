if(NOT DEFINED PE_SOLVE OR NOT DEFINED PE_TREE OR NOT DEFINED WORK_DIR)
    message(FATAL_ERROR "PE_SOLVE, PE_TREE, and WORK_DIR are required")
endif()

set(dir "${WORK_DIR}/pe-sampled-preflight")
file(MAKE_DIRECTORY "${dir}")
set(report "${dir}/solve.json")
set(tree "${dir}/tree.json")
file(REMOVE "${report}")
execute_process(COMMAND "${PE_TREE}" --game holdem --players 2 --stack 20 --stack 20
    --first-to-act 0 --pot 2.5 --to-call 1 --raises 2.5 --output "${tree}"
    RESULT_VARIABLE result OUTPUT_VARIABLE out ERROR_VARIABLE err)
if(NOT result EQUAL 0)
    message(FATAL_ERROR "tree builder failed: ${out}${err}")
endif()

foreach(mode IN ITEMS generated imported)
    set(extra)
    if(mode STREQUAL imported)
        set(extra --tree "${tree}" --root-posts 0,1 --root-dead-money 1.5 --interactive)
    endif()
    execute_process(COMMAND "${PE_SOLVE}" --game holdem --players 2
        --range0 AsAh --range1 KcKd --stack 20 --iterations 2 --samples 8
        --max-ram 512 --output "${report}" --preflight-only ${extra}
        RESULT_VARIABLE result OUTPUT_VARIABLE out ERROR_VARIABLE err)
    if(NOT result EQUAL 3 OR EXISTS "${report}")
        message(FATAL_ERROR "preflight ran or wrote a solve: ${result} ${out} ${err}")
    endif()
    string(REGEX MATCH "preflight=([^\r\n]+)" line "${out}")
    if(NOT line)
        message(FATAL_ERROR "missing preflight report: ${out} ${err}")
    endif()
    set(json "${CMAKE_MATCH_1}")
    string(JSON verdict GET "${json}" verdict)
    string(JSON training GET "${json}" training_started)
    string(JSON budget GET "${json}" host_budget_bytes)
    string(JSON combos GET "${json}" range_combos 0)
    string(JSON tree_type TYPE "${json}" imported_tree)
    string(JSON peak_type TYPE "${json}" peak_host_bytes)
    string(JSON observed GET "${json}" probe observed_infosets)
    string(JSON probe_failed GET "${json}" probe failed)
    string(JSON storage_type TYPE "${json}" probe observed_storage_estimate_bytes)
    if(NOT verdict STREQUAL indeterminate OR training OR NOT budget STREQUAL "536870912"
       OR NOT combos STREQUAL "1" OR NOT peak_type STREQUAL NULL OR observed LESS 1
       OR probe_failed OR NOT storage_type STREQUAL NUMBER)
        message(FATAL_ERROR "incorrect preflight: ${json}")
    endif()
    if(mode STREQUAL imported)
        string(JSON nodes GET "${json}" imported_tree nodes)
        string(JSON decisions GET "${json}" imported_tree decision_nodes)
        if(NOT tree_type STREQUAL OBJECT OR nodes LESS 1 OR decisions LESS 1)
            message(FATAL_ERROR "missing imported tree census: ${json}")
        endif()
    elseif(NOT tree_type STREQUAL NULL)
        message(FATAL_ERROR "generated tree must not claim an imported census: ${json}")
    endif()
endforeach()

# A wider tree must stop at the probe budget without starting training.
execute_process(COMMAND "${PE_SOLVE}" --game holdem --players 3
    --range0 AsAh --range1 KcKd --range2 QcQd --stack 100 --iterations 2
    --samples 8 --raise 2.5,4,8 --seed 123 --preflight-only
    RESULT_VARIABLE result OUTPUT_VARIABLE out ERROR_VARIABLE err)
string(REGEX MATCH "preflight=([^\r\n]+)" line "${out}")
if(NOT result EQUAL 3 OR NOT line)
    message(FATAL_ERROR "bounded probe failed: ${result} ${out} ${err}")
endif()
set(json "${CMAKE_MATCH_1}")
string(JSON limited GET "${json}" probe limited)
string(JSON visited GET "${json}" probe nodes_visited)
string(JSON limit GET "${json}" probe node_limit)
if(NOT limited OR NOT visited EQUAL limit)
    message(FATAL_ERROR "probe did not respect its node budget: ${json}")
endif()

execute_process(COMMAND "${PE_SOLVE}" --game holdem --range0 AsAh --range1 KcKd
    --preflight-only --resume "${dir}/missing.ckpt"
    RESULT_VARIABLE result OUTPUT_VARIABLE out ERROR_VARIABLE err)
if(result EQUAL 0 OR result EQUAL 3 OR NOT err MATCHES "resume is not supported")
    message(FATAL_ERROR "resume must be rejected: ${result} ${out} ${err}")
endif()

# Complete ranges are sampled without allocating a range object.
foreach(mode IN ITEMS default mixed)
    set(extra)
    if(mode STREQUAL mixed)
        set(extra --range0 random --range1 KcKd)
    endif()
    execute_process(COMMAND "${PE_SOLVE}" --game holdem --players 2 --iterations 2
        --samples 8 --preflight-only ${extra}
        RESULT_VARIABLE result OUTPUT_VARIABLE out ERROR_VARIABLE err)
    string(REGEX MATCH "preflight=([^\r\n]+)" line "${out}")
    if(NOT result EQUAL 3 OR NOT line)
        message(FATAL_ERROR "complete range preflight failed: ${result} ${out} ${err}")
    endif()
    set(json "${CMAKE_MATCH_1}")
    string(JSON first TYPE "${json}" range_combos 0)
    string(JSON second TYPE "${json}" range_combos 1)
    if(NOT first STREQUAL NULL OR (mode STREQUAL default AND NOT second STREQUAL NULL)
       OR (mode STREQUAL mixed AND NOT second STREQUAL NUMBER))
        message(FATAL_ERROR "incorrect complete range census: ${json}")
    endif()
endforeach()
