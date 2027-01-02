"""Exercise isolated mutations of the range importer."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess  # nosec B404
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MUTATIONS = [
    ("M01", "at least two", "range(2, min(4, width) + 1)", "range(3, min(4, width) + 1)"),
    ("M02", "exactly two", "(2,) if pair_mode", "(3,) if pair_mode"),
    ("M03", "suited hands", 'suffix == "s" and ca[1] != cb[1]', 'suffix == "s" and ca[1] == cb[1]'),
    ("M04", "offsuit hands", 'suffix == "o" and ca[1] == cb[1]', 'suffix == "o" and ca[1] != cb[1]'),
    ("M05", "percent units", "value / 100 if percent else value", "value if percent else value"),
    ("M06", "overlap mass", "max(weight, unique[hand])", "weight + unique[hand]"),
    ("M07", "blocked hands", "if not blocked_set.intersection(h)", "if True"),
    ("M08", "expansion limit", "if expanded > budget:", "if False and expanded > budget:"),
    ("M09", "invalid suffix", 're.fullmatch(r"([2-9TJQKA])([2-9TJQKA])([so]?)", token)',
     're.match(r"([2-9TJQKA])([2-9TJQKA])([so]?)", token)'),
    ("M23", "reject aliases", 'if overlap == "reject":', 'if False and overlap == "reject":'),
    ("M24", "legacy wildcard ranks", 'count, generate = _rank_pattern(key.replace("x", ""), width, deck)',
     'count, generate = _rank_pattern("A", width, deck, pair_mode="at_least_two")'),
    ("M25", "frequency bounds", "if weight > 1:", "if False and weight > 1:"),
    ("M26", "native frequency guard", 'if result.weight_kind == "action_frequency":', 'if False:'),
    ("M27", "match count opt-in", 'if result.weight_kind == "match_count" and interpret_match_counts_as_mass is not True:',
     'if False and result.weight_kind == "match_count" and interpret_match_counts_as_mass is not True:'),
    ("M28", "blocker context", "if blocked != set(result.blocked):", "if False:"),
    ("M29", "suit orbit opt-in", "if expand_monker_suits is not True:", "if False:"),
]


def run_tests(tree, env):
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=short",  # nosec B603 # nosemgrep
                           str(ROOT / "tests/test_python_range_import.py")],
                          cwd=tree, env=env, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()  # nosec B603 B607 # nosemgrep
    report = {"revision": revision, "mutants": []}
    with tempfile.TemporaryDirectory(prefix="range-import-mutations-") as directory:
        tree = Path(directory)
        for file in ("poker_range_import.py", "poker_range_exchange.py"):
            shutil.copyfile(ROOT / "bindings/python" / file, tree / file)
        env = dict(os.environ, PYTHONPATH=str(tree), PYTHONDONTWRITEBYTECODE="1")
        target = tree / "poker_range_import.py"
        original = target.read_text()
        baseline = run_tests(tree, env)
        report["baseline"] = {"returncode": baseline.returncode, "output": baseline.stdout[-2000:]}
        if baseline.returncode:
            raise RuntimeError("Baseline failed: " + baseline.stdout[-2000:])
        try:
            for ident, description, before, after in MUTATIONS:
                entry = {"id": ident, "description": description}
                if original.count(before) != 1:
                    entry["outcome"] = "harness_error"
                else:
                    target.write_text(original.replace(before, after))
                    result = run_tests(tree, env)
                    failures = [line for line in result.stdout.splitlines() if line.startswith("FAILED ")]
                    if result.returncode == 0:
                        entry["outcome"] = "survivor"
                    elif result.returncode == 1 and failures:
                        entry.update(outcome="killed", failures=failures[:5])
                    else:
                        entry.update(outcome="harness_error", output=result.stdout[-2000:])
                report["mutants"].append(entry)
                print(ident, entry["outcome"], flush=True)
        finally:
            target.write_text(original)
    outcomes = ("killed", "survivor", "equivalent", "build_failure", "harness_error")
    report["summary"] = {outcome: sum(m["outcome"] == outcome for m in report["mutants"]) for outcome in outcomes}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    return int(any(report["summary"][outcome] for outcome in ("survivor", "build_failure", "harness_error")))


if __name__ == "__main__":
    sys.exit(main())
