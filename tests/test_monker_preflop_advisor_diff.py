#!/usr/bin/env python3
"""Optional differential test: C Monker decoder against PreflopAdvisor.

The test needs a real MonkerSolver storage pair supplied by environment
variables; no private file is stored in this repository:

  POKER_MONKER_TREE       path to the real .tree file
  POKER_MONKER_MKR        path to the real .mkr storage save
  PREFLOP_ADVISOR_ROOT    checkout containing the preflop_advisor package

The test skips (exit code 77 for CTest, or unittest skip when run directly)
when any variable is unset or a named path is absent. It compares every
present storage row of the tree's street, in child order, after normalising
PreflopAdvisor's decoded half-point frequencies by their own sum. It also
converts the C probabilities back to half-points and requires exact equality
with PreflopAdvisor's raw steps, which catches class, action-order, sign and
row-presence differences.
"""

from __future__ import annotations

import argparse
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

DUMP_MAGIC = b"PEMKDIFF"
DUMP_FORMAT_VERSION = 1
DECODER_VERSION = 2
PROBABILITY_TOLERANCE = 1e-12

DUMP_TOOL: Path | None = None


def _environment_inputs() -> tuple[Path, Path, Path] | None:
    names = ("POKER_MONKER_TREE", "POKER_MONKER_MKR", "PREFLOP_ADVISOR_ROOT")
    values = {name: os.environ.get(name, "").strip() for name in names}
    missing = [name for name, value in values.items() if not value]
    if missing:
        print(
            "SKIPPED: set POKER_MONKER_TREE, POKER_MONKER_MKR and "
            f"PREFLOP_ADVISOR_ROOT (absent: {', '.join(missing)})",
            file=sys.stderr,
        )
        return None
    tree = Path(values["POKER_MONKER_TREE"]).expanduser()
    mkr = Path(values["POKER_MONKER_MKR"]).expanduser()
    advisor_root = Path(values["PREFLOP_ADVISOR_ROOT"]).expanduser()
    missing_paths = [
        str(path)
        for path in (tree, mkr)
        if not path.is_file()
    ]
    if not (advisor_root / "preflop_advisor").is_dir():
        missing_paths.append(str(advisor_root / "preflop_advisor"))
    if missing_paths:
        print(
            "SKIPPED: required paths are absent: " + ", ".join(missing_paths),
            file=sys.stderr,
        )
        return None
    return tree, mkr, advisor_root


class _DumpReader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.offset = 0

    def take(self, count: int) -> bytes:
        end = self.offset + count
        if end > len(self.data):
            raise AssertionError(
                f"dump ended at {len(self.data)} bytes, expected more data"
            )
        chunk = self.data[self.offset:end]
        self.offset = end
        return chunk

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def f64(self) -> float:
        return struct.unpack("<d", self.take(8))[0]

    def exhausted(self) -> bool:
        return self.offset == len(self.data)


class PreflopAdvisorDifferentialTest(unittest.TestCase):
    def test_c_decoder_matches_preflop_advisor_frequencies(self) -> None:
        inputs = _environment_inputs()
        if inputs is None:
            self.skipTest("real Monker pair or PreflopAdvisor checkout absent")
        if DUMP_TOOL is None or not DUMP_TOOL.is_file():
            self.fail(f"C dump helper is not built: {DUMP_TOOL}")
        tree_path, mkr_path, advisor_root = inputs

        sys.path.insert(0, str(advisor_root))
        try:
            from preflop_advisor.mkr_format import read_structure
        except Exception as error:  # pragma: no cover - depends on checkout
            self.fail(
                "cannot import preflop_advisor.mkr_format from "
                f"{advisor_root}: {error}"
            )
        structure = read_structure(str(mkr_path))
        if structure.mode != "storage":
            self.skipTest(
                "the .mkr is a calculation save; this harness compares "
                "storedstrategy rows"
            )

        with tempfile.TemporaryDirectory() as temp_dir:
            dump_path = Path(temp_dir) / "monker-c-dump.bin"
            result = subprocess.run(
                [str(DUMP_TOOL), str(tree_path), str(mkr_path), str(dump_path)],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                result.returncode,
                0,
                f"C dump helper failed: {result.stderr}",
            )
            data = dump_path.read_bytes()

        reader = _DumpReader(data)
        self.assertEqual(reader.take(8), DUMP_MAGIC, "wrong C dump magic")
        format_version = reader.u32()
        decoder_version = reader.u32()
        class_count = reader.u32()
        node_count = reader.u32()
        decision_count = reader.u32()
        root_index = reader.u32()
        street = reader.u32()
        self.assertEqual(format_version, DUMP_FORMAT_VERSION)
        self.assertEqual(decoder_version, DECODER_VERSION)
        self.assertEqual(decoder_version, 2, "stale C decoder in this build")
        self.assertEqual(root_index, 0, "C tree root is not zero")
        self.assertEqual(
            structure.class_count,
            class_count,
            "C and PreflopAdvisor use different hand-class counts",
        )
        self.assertEqual(
            len(structure.tree.nodes),
            node_count,
            "C and PreflopAdvisor parsed different tree node counts",
        )
        self.assertEqual(
            structure.tree.street,
            street,
            "C and PreflopAdvisor parsed different tree streets",
        )

        pa_tree = structure.tree
        expected_decisions = list(pa_tree.decisions)
        self.assertEqual(
            len(expected_decisions),
            decision_count,
            "C and PreflopAdvisor disagree on the decision count",
        )

        compared = 0
        absent_rows = 0
        max_difference = 0.0
        for position in range(decision_count):
            node = reader.u32()
            actions = reader.u32()
            self.assertLess(position, len(expected_decisions))
            expected_node = expected_decisions[position]
            self.assertEqual(
                node,
                expected_node,
                f"decision {position} is node {expected_node} in "
                f"PreflopAdvisor but node {node} in C",
            )
            expected_actions = len(pa_tree.nodes[node].children)
            self.assertEqual(
                actions,
                expected_actions,
                f"node {node} has {expected_actions} children in "
                f"PreflopAdvisor but {actions} actions in C",
            )
            for hand_class in range(class_count):
                specified = reader.u32()
                step_sum = reader.u32()
                probabilities = [reader.f64() for _ in range(actions)]
                raw = structure.raw(node, hand_class)
                frequencies = structure.frequencies(node, hand_class)
                if not raw:
                    self.fail(
                        f"PreflopAdvisor has no strategy array at decision "
                        f"node {node}, class {hand_class}"
                    )
                total = sum(raw)
                if frequencies is None or total == 0:
                    self.assertIsNone(
                        frequencies,
                        f"PreflopAdvisor total is zero but frequencies exist "
                        f"at node {node}, class {hand_class}",
                    )
                    self.assertEqual(
                        specified,
                        0,
                        f"C reports a present row where PreflopAdvisor "
                        f"reports an absent row at node {node}, "
                        f"class {hand_class}",
                    )
                    self.assertEqual(
                        step_sum,
                        0,
                        f"C reports non-zero steps for an absent row at "
                        f"node {node}, class {hand_class}",
                    )
                    absent_rows += 1
                    continue

                self.assertEqual(
                    specified,
                    1,
                    f"C reports an absent row where PreflopAdvisor reports "
                    f"a present row at node {node}, class {hand_class}",
                )
                self.assertEqual(
                    step_sum,
                    total,
                    f"step sum differs at node {node}, class {hand_class}: "
                    f"C={step_sum}, PreflopAdvisor={total}",
                )
                recovered_steps = tuple(
                    int(round(probability * step_sum))
                    for probability in probabilities
                )
                self.assertEqual(
                    recovered_steps,
                    tuple(raw),
                    f"decoded half-point steps differ at node {node}, "
                    f"class {hand_class}: C={recovered_steps}, "
                    f"PreflopAdvisor={tuple(raw)}",
                )
                frequency_total = sum(frequencies)
                expected_probabilities = [
                    frequency / frequency_total for frequency in frequencies
                ]
                for action, (got, expected) in enumerate(
                    zip(probabilities, expected_probabilities)
                ):
                    difference = abs(got - expected)
                    if difference > max_difference:
                        max_difference = difference
                    self.assertLessEqual(
                        difference,
                        PROBABILITY_TOLERANCE,
                        f"probability differs at node {node}, "
                        f"class {hand_class}, action {action}: "
                        f"C={got:.17g}, PreflopAdvisor={expected:.17g}",
                    )
                compared += actions

        self.assertTrue(
            reader.exhausted(),
            "C dump has trailing bytes after the last decision row",
        )
        self.assertGreater(compared, 0, "no frequency was compared")
        print(
            "preflop-advisor differential passed: "
            f"{decision_count} decision nodes, {class_count} classes, "
            f"{compared} frequencies compared, {absent_rows} absent rows, "
            f"max |difference| {max_difference:.3g}"
        )


def main() -> int:
    global DUMP_TOOL

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dump-tool",
        required=True,
        type=Path,
        help="path to the built test_monker_differential_dump helper",
    )
    args = parser.parse_args()
    DUMP_TOOL = args.dump_tool
    if _environment_inputs() is None:
        return 77
    result = unittest.main(argv=[sys.argv[0]], verbosity=2, exit=False)
    return 0 if result.result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
