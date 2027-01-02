"""Run isolated production-source mutants and report each outcome.

Requires a C/C++ toolchain, CMake, pytest and the Python development headers.
The checkout must be committed so the isolated worktree contains the tests.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess  # nosec B404
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
EX = "bindings/python/poker_range_exchange.py"
PY = "bindings/python/poker_range_distribution.py"
C = "bindings/python/range_distribution_api.h"

# Each replacement changes one production decision. These are production
# equivalents of the historical mutation themes, plus binding regressions.
MUTATIONS = [
    ("M01", "private width", EX, 'h["private_width"] != width', 'h["private_width"] != h["private_width"]'),
    ("M02", "duplicate card", EX, 'if c in result:', 'if False and c in result:'),
    ("M03", "short deck floor", EX, 'c[0] not in "6789TJQKA"', 'c[0] not in RANKS'),
    ("M04", "public blockers", EX, 'blocked = set(board) | set(dead)', 'blocked = set(board)'),
    ("M05", "hero blockers", PY, 'elif set(row.cards) & hero_set:', 'elif False and set(row.cards) & hero_set:'),
    ("M06", "zero mass", EX, 'else "zero" if effective == 0 else "known"', 'else "known" if effective == 0 else "known"'),
    ("M07", "weighted high", PY, 'self.high_weights[high].add(weight)', 'self.high_weights[high].add(count)'),
    ("M08", "share denominator", PY, 'v / mass for k, v in values.items()', 'v / self.eligible for k, v in values.items()'),
    ("M09", "independent low", PY, 'p.rank("low_8", hand, board)', 'p.rank("high", hand, board)'),
    ("M10", "holdem board", PY, 'p.rank("high", hand + board)', 'p.rank("high", hand + board[:3])'),
    ("M11", "stale generation", EX, 'if expected_generation is not None and src["generation"] != expected_generation:', 'if False and expected_generation is not None and src["generation"] != expected_generation:'),
    ("M12", "verified evidence", EX, 'verify_evidence(name, evidence[name], deepcopy(src), deepcopy(ctx)) is not True', 'False'),
    ("M13", "double factors", EX, 'if applied & multiply or (base is not None and applied != {base}):', 'if base is not None and applied != {base}:'),
    ("M14", "manual max", EX, 'if previous.weight >= row.weight:', 'if previous.weight <= row.weight:'),
    ("M15", "short trips profile", PY, 'category = 4 if profile == "short_deck_trips_first_v1" else 3', 'category = 3'),
    ("M16", "cancelled shares", PY, 'if status == "complete" and mass > 0 else None', 'if mass > 0 else None'),
    ("M17", "low weight", PY, 'self.low_weights[low].add(weight)', 'self.low_weights[low].add(count)'),
    ("M18", "Omaha board triples", C, 'for (int i = 0; i < nb - 2; ++i)', 'for (int i = 0; i < 1; ++i)'),
    ("M19", "Omaha final hole card", C, 'j < width; ++j) {\n            HandVal v', 'j < width - 1; ++j) {\n            HandVal v'),
    ("M20", "Omaha high maximum", C, 'if (v > high) high = v;', 'if (v < high) high = v;'),
    ("M21", "Omaha low minimum", C, 'pair_low[pos[i]][pos[j]] < low', 'pair_low[pos[i]][pos[j]] > low'),
    ("M22", "eight qualifier", C, 'top <= 7 ? top - 4 : 4', 'top <= 6 ? top - 4 : 4'),
    ("M23", "short trips ordering", C, 'category = short_profile == PE_SD_TRIPS_FIRST_V1 ? 4 : 3;', 'category = 3;'),
    ("M24", "short flush ordering", C, 'else if (category == 5) category = 6;', 'else if (category == 5) category = 5;'),
    ("M25", "end offset boundary", C, 'if (offset > total)', 'if (offset >= total)'),
    ("M26", "suit translation", PY, '"hdcs".index(card[1])', '"cdhs".index(card[1])'),
    ("M27", "typed capabilities", PY, 'raise DistributionError("capability", "poker-eval distribution v1 is unavailable")', 'raise ValueError("poker-eval distribution v1 is unavailable")'),
    ("M28", "stale native batch", PY, 'chunk["next_offset"] != offset + chunk["processed"]', 'False'),
    ("M29", "high low output", PY, '"high": series(self.high_counts, self.high_weights)', '"high": series(self.low_counts, self.low_weights)'),
]


def run(args, cwd, env=None):
    return subprocess.run(args, cwd=cwd, env=env, text=True, stdout=subprocess.PIPE,  # nosec B603 # nosemgrep
                          stderr=subprocess.STDOUT)


def checked(args, cwd):
    result = run(args, cwd)
    if result.returncode:
        raise RuntimeError(result.stdout)
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    report = {"revision": checked(["git", "rev-parse", "HEAD"], ROOT), "mutants": []}
    with tempfile.TemporaryDirectory(prefix="range-mutations-") as temp:
        temp = Path(temp)
        tree, build = temp / "source", temp / "build"
        checked(["git", "worktree", "add", "--detach", str(tree), "HEAD"], ROOT)
        try:
            flags = ["-DBUILD_TESTS=OFF", "-DBUILD_BINDINGS=ON", "-DBUILD_PYTHON_BINDING=ON",
                     "-DBUILD_EXAMPLES=OFF", "-DENABLE_OPENMP=OFF", "-DENABLE_ZSTD=OFF",
                     "-DENABLE_NATIVE_ARCH=OFF", "-DCMAKE_BUILD_TYPE=Release",
                     "-DPython3_EXECUTABLE=" + sys.executable]
            report["build_flags"] = flags
            checked(["cmake", "-S", str(tree), "-B", str(build), *flags], tree)
            build_command = ["cmake", "--build", str(build), "--target", "pypokereval", "-j", str(args.jobs)]
            checked(build_command, tree)
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
                       PYTHONPATH=os.pathsep.join((str(tree / "bindings/python"),
                                                   str(build / "bindings/python"))))
            test_command = [sys.executable, "-m", "pytest", "-q", "--tb=short",
                            "tests/test_python_range_exchange.py",
                            "tests/test_python_range_distribution.py",
                            "tests/test_range_distribution_oracle.py",
                            "-k", "not historical_32_histograms and not full_counts_and_removal"]
            baseline = run(test_command, tree, env)
            report["baseline"] = {"returncode": baseline.returncode, "output": baseline.stdout[-3000:]}
            if baseline.returncode:
                raise RuntimeError("Baseline failed: " + baseline.stdout[-3000:])
            for ident, description, file, before, after in MUTATIONS:
                path = tree / file
                original = path.read_text()
                entry = {"id": ident, "description": description, "file": file}
                start = time.perf_counter()
                try:
                    if original.count(before) != 1:
                        entry["outcome"] = "harness_error"
                    else:
                        path.write_text(original.replace(before, after))
                        compiled = run(build_command, tree) if file == C else None
                        if compiled and compiled.returncode:
                            entry.update(outcome="build_failure", output=compiled.stdout[-2000:])
                        else:
                            result = run(test_command, tree, env)
                            failures = [line for line in result.stdout.splitlines() if line.startswith(("FAILED ", "SUBFAILED("))]
                            if result.returncode == 0:
                                entry["outcome"] = "survivor"
                            elif result.returncode == 1 and failures:
                                entry.update(outcome="killed", failures=failures[:10])
                            else:
                                entry.update(outcome="harness_error", output=result.stdout[-2000:])
                finally:
                    path.write_text(original)
                    if file == C:
                        restored = run(build_command, tree)
                        if restored.returncode:
                            raise RuntimeError("Failed to restore native extension: " + restored.stdout[-2000:])
                entry["seconds"] = time.perf_counter() - start
                report["mutants"].append(entry)
                print(ident, entry["outcome"], flush=True)
        finally:
            checked(["git", "worktree", "remove", "--force", str(tree)], ROOT)
    outcomes = ("killed", "survivor", "equivalent", "build_failure", "harness_error")
    report["summary"] = {outcome: sum(m["outcome"] == outcome for m in report["mutants"]) for outcome in outcomes}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    return int(any(report["summary"][outcome] for outcome in ("survivor", "build_failure", "harness_error")))


if __name__ == "__main__":
    sys.exit(main())
