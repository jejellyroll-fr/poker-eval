"""Run isolated mutations of the exchange validator. Requires pytest."""
import os
from pathlib import Path
import subprocess  # nosec B404
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "bindings/python/poker_range_exchange.py"
MUTATIONS = {
    "M01-PLO5-split": ('"plo5_hi_lo_8": (5, "hi_lo_8_v1")', '"plo5_hi_lo_8": (5, "high_only_v1")'),
    "M06-short-deck-profile": ('if (v == "short_deck" and profile not in PROFILES)', 'if (False and v == "short_deck" and profile not in PROFILES)'),
    "M07-stale-row": ('if r["generation"] != h["source"]["generation"]:', 'if False and r["generation"] != h["source"]["generation"]:'),
    "M08-double-factor": ('if applied & multiply or (base is not None and applied != {base}):', 'if base is not None and applied != {base}:'),
    "M09-double-reach": ('effective = weight\n', 'effective = weight * weight\n'),
    "M24-stale-generation": ('if expected_generation is not None and src["generation"] != expected_generation:', 'if False and expected_generation is not None and src["generation"] != expected_generation:'),
}


def main():
    source = MODULE.read_text()
    with tempfile.TemporaryDirectory(prefix="range-exchange-mutations-") as directory:
        module = Path(directory) / MODULE.name
        env = dict(os.environ, PYTHONPATH=directory, PYTHONDONTWRITEBYTECODE="1")
        command = [sys.executable, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider",
                   str(ROOT / "tests/test_python_range_exchange.py")]

        def run():
            return subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True)  # nosec B603 # nosemgrep

        module.write_text(source)
        baseline = run()
        if baseline.returncode:
            print("Baseline failed", baseline.stdout, baseline.stderr)
            return 1
        print("Baseline passed")
        failures = 0
        for name, (old, new) in MUTATIONS.items():
            if source.count(old) != 1:
                print(name, "invalid mutation")
                failures += 1
                continue
            module.write_text(source.replace(old, new, 1))
            result = run()
            killed = result.returncode == 1 and "failed" in result.stdout and "ERROR collecting" not in result.stdout
            print(name, "killed" if killed else "survived or failed to run")
            failures += not killed
        return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
