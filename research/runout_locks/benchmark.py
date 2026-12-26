"""Reproducible synthetic selection benchmark, without campaign datasets.

Run from the repository root with python -m research.runout_locks.benchmark.
Times include tracemalloc instrumentation. No solver traversal is benchmarked.
"""
from __future__ import annotations

import argparse
import json
import tracemalloc
from dataclasses import asdict, replace
from itertools import permutations
from pathlib import Path
from time import perf_counter

from research.strategic_constraints.analysis_contract import canonical_digest

from .manifest import audit_manifest
from .selector import (
    DECK,
    Action,
    Combo,
    Decision,
    NativeTextures,
    Selection,
    Snapshot,
    resolve,
)

FLOP = ("Ks", "9d", "6d")
HISTORY = (
    Action("BB", "flop", "check", "check"),
    Action("BTN", "flop", "check", "check"),
    Action("BB", "turn", "check", "check"),
    Action("BTN", "turn", "check", "check"),
    Action("BB", "river", "check", "check"),
    Action("BTN", "river", "bet:1pot", "bet", 100, 100),
)
ACTIONS = (
    Action("BB", "river", "fold", "fold"),
    Action("BB", "river", "call", "call"),
    Action("BB", "river", "raise_to:300chips", "raise", 300, 200, to_call=100),
)
DIGESTS = tuple("sha256:" + digit * 64 for digit in "123")


def fixture(limit: int | None = None) -> tuple[Snapshot, Selection]:
    # Two asymmetric alternative private holdings, each with its own weight.
    # Each holding has 45*44 legal ordered runouts from this flop.
    combos = (
        Combo("a", ("Ac", "Ad", "Qc", "Qd"), .6 / (45 * 44)),
        Combo("b", ("2c", "3c", "4c", "5c"), .4 / (45 * 44)),
    )
    boards = permutations((c for c in DECK if c not in FLOP), 2)
    decisions = []
    for turn, river in boards:
        compatible = tuple(c for c in combos if not set(c.cards) & {turn, river})
        if compatible:
            decisions.append(Decision(turn, river, HISTORY, "BB", f"river:{turn}:{river}",
                                      ACTIONS, compatible))
        if limit is not None and len(decisions) >= limit:
            break
    snapshot = Snapshot(FLOP, tuple(decisions), *DIGESTS[:2], 1, DIGESTS[2],
                        weight_definition="synthetic joint reach: 0.6/1980 or 0.4/1980")
    return snapshot, Selection("BB", HISTORY, *DIGESTS[:2], 1, DIGESTS[2])


def manual_keys(snapshot: Snapshot, selection: Selection, texture=None) -> set[tuple]:
    """Independent direct filter for comparison with the production resolver."""
    blocked = set(selection.dead).union(*(set(h) for h in selection.known_hands))
    actor_hand = set(selection.actor_known_hand)
    result = set()
    for d in snapshot.decisions:
        pair = (d.turn, d.river)
        if set(pair) & blocked or d.actor != selection.actor or d.history != selection.history:
            continue
        if selection.mode in ("single", "list") and pair not in selection.runouts:
            continue
        if selection.mode == "texture" and texture(snapshot.flop + pair) not in selection.textures:
            continue
        for c in d.combos:
            if (not set(c.cards) & (blocked - actor_hand)
                    and (not actor_hand or set(c.cards) == actor_hand)
                    and (not selection.combo_ids or c.id in selection.combo_ids)):
                result.add((*pair, d.infoset, c.id))
    return result


def row_keys(result: dict) -> set[tuple]:
    return {(r["turn"], r["river"], r["infoset"], r["combo"]) for r in result["rows"]}


def measure(operation):
    tracemalloc.start()
    start = perf_counter()
    try:
        value = operation()
        elapsed = perf_counter() - start
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return value, {"seconds": elapsed, "peak_python_bytes": peak}


def fixture_digest(snapshot: Snapshot, selection: Selection) -> str:
    return canonical_digest({"snapshot": asdict(snapshot), "selection": asdict(selection)})


def run(library: str | None = None, include_timings: bool = False) -> dict:
    small, sel = fixture(16)
    pairs = tuple((d.turn, d.river) for d in small.decisions[:8])
    batch = replace(sel, mode="list", runouts=pairs)
    timings = {}
    manual, timings["manual"] = measure(lambda: manual_keys(small, batch))
    def serial():
        return set().union(*(row_keys(resolve(small, replace(sel, mode="single", runouts=(p,))))
                             for p in pairs))
    serial_rows, timings["serial"] = measure(serial)
    result, timings["batch"] = measure(lambda: resolve(small, batch))
    if not manual == serial_rows == row_keys(result):
        raise AssertionError("manual, serial and batch selections differ")
    if result["counts"]["applied_locks"] != 0:
        raise AssertionError("selection unexpectedly applied locks")
    audit = audit_manifest(result)
    timings["batch"]["manifest_bytes"] = len(json.dumps(audit, sort_keys=True).encode())
    timings["batch"]["resolved_rows_bytes"] = len(json.dumps(result["rows"], sort_keys=True).encode())
    large, all_sel = fixture()
    cases = {
        "one_runout": replace(all_sel, mode="single", runouts=(pairs[0],)),
        "all_legal": all_sel,
        "blocker": replace(all_sel, dead=("7c",)),
        "asymmetric_range": replace(all_sel, combo_ids=("b",)),
    }
    texture = NativeTextures(library) if library else None
    if texture:
        texture_ids = tuple(sorted({texture(large.flop + (d.turn, d.river)) for d in large.decisions}))
        cases["texture_family"] = replace(all_sel, mode="texture", textures=texture_ids[:1])
    else:
        texture_ids = []
    outputs = {}
    for name, request in cases.items():
        resolved, metrics = measure(lambda request=request: resolve(large, request, texture))
        expected = manual_keys(large, request, texture)
        if row_keys(resolved) != expected:
            raise AssertionError(f"{name} differs from the manual selection")
        metrics.update({"selected_rows": len(resolved["rows"]),
                        "rows_per_second": len(resolved["rows"]) / metrics["seconds"],
                        "manifest_bytes": len(json.dumps(audit_manifest(resolved), sort_keys=True).encode()),
                        "resolved_digest": resolved["resolved_digest"], "mass": resolved["mass"]})
        if not include_timings:
            metrics.pop("seconds")
            metrics.pop("peak_python_bytes")
            metrics.pop("rows_per_second")
        outputs[name] = metrics
    a = replace(sel, mode="list", runouts=pairs[:5])
    b = replace(sel, mode="list", runouts=pairs[3:])
    first, second = row_keys(resolve(small, a)), row_keys(resolve(small, b))
    if not first & second:
        raise AssertionError("expected overlapping selections")
    result = {"schema": "pe-ordered-river-benchmark/v1",
            "scope": "synthetic detached selection; Python allocation peaks only; no native traversal",
            "small_tree_decisions": len(small.decisions), "comparison_rows": len(manual),
            "scenarios": outputs,
            "overlap": {"first": len(first), "second": len(second), "shared": len(first & second)},
            "texture_provider": getattr(texture, "identity", None),
            "parallel": "unavailable; no scheduler implemented",
            "fixture_digest": fixture_digest(large, all_sel)}
    if include_timings:
        result["comparison_timings"] = timings
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", help="Path to the built poker-eval shared library for textures")
    parser.add_argument("--output", type=Path, help="Optional JSON output path")
    parser.add_argument("--timings", action="store_true", help="Include non-reproducible timing and memory measurements")
    args = parser.parse_args()
    text = json.dumps(run(args.library, args.timings), sort_keys=True, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.write_text(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
