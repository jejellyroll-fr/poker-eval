"""Check the v3 solve log against the independent sequence-form LP.
AI-assisted. Run after exporting A with PE_WAVE1_POLICY_OUT.
"""
import json
import re
import sys
from .plo4_vector_modes import run

def check(log, lp):
    pattern = (r"mode ([ABC]) iterations (\d+) root ([\d.-]+) constrained gaps "
               r"([\d.-]+) ([\d.-]+) unrestricted gaps ([\d.-]+) ([\d.-]+)")
    matches = re.findall(pattern, log)
    assert len(matches) == 3 and {m[0] for m in matches} == set("ABC"), "missing or duplicate mode results"
    results = {}
    for mode, iterations, root, g0, g1, u0, u1 in matches:
        root, g0, g1 = map(float, (root, g0, g1))
        ref = lp["modes"][mode]
        delta = abs(root - ref["root_oop_ev_bb"])
        assert min(g0, g1) >= -1e-8 and max(g0, g1) <= .05 + 1e-8
        assert abs(ref["lp_gap_bb"]) < 1e-8
        assert delta <= max(g0, g1) + 2e-8, (mode, delta, g0, g1)
        results[mode] = {"root_difference_bb": delta, "iterations": int(iterations),
                         "constrained_gaps_bb": [g0, g1]}
    return results

if __name__ == "__main__":
    lp = run(sys.argv[1])
    with open(sys.argv[2], encoding="utf-8") as f:
        print(json.dumps(check(f.read(), lp), indent=2))
