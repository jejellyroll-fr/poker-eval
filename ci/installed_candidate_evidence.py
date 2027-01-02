"""Check an installed wheel against copied tests and record artifact identity."""
import argparse
import hashlib
import importlib.metadata
import io
import json
from pathlib import Path
import platform
import re
import sys
import unittest
import zipfile

TEST_MODULES = (
    "test_multiway_equity", "test_range_equity", "test_python_low27_routing",
    "test_explicit_ranking_oracles", "test_python_draw_oracles",
    "test_python_shortdeck_profiles", "test_python_multiway_oracle",
    "test_python_range_interval", "multiway_share_oracle", "multiway_extended_fixture", "plo4_blocked_oracle",
)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class EvidenceResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.subtests = 0

    def addSubTest(self, test, subtest, outcome):
        self.subtests += 1
        super().addSubTest(test, subtest, outcome)


def collect(wheel, tests, revision):
    import pokereval
    import pypokereval

    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("a full source revision is required")
    modules = (pokereval, pypokereval)
    loaded = {}
    with zipfile.ZipFile(wheel) as archive:
        for module in modules:
            path = Path(module.__file__).resolve()
            if not path.is_relative_to(Path(sys.prefix).resolve()):
                raise ValueError("module loaded outside the isolated environment")
            matches = [name for name in archive.namelist() if Path(name).name == path.name]
            if len(matches) != 1 or archive.read(matches[0]) != path.read_bytes():
                raise ValueError("loaded module differs from wheel")
            loaded[module.__name__] = {"path": str(path), "sha256": sha256(path.read_bytes())}
    files = [tests / (name + ".py") for name in TEST_MODULES]
    files.append(tests / "fixtures/wave1-ranking-v1.json")
    hashes = {str(path.relative_to(tests)): sha256(path.read_bytes()) for path in files}
    sys.path.insert(0, str(tests.resolve()))
    names = [name for name in TEST_MODULES if name.startswith("test_")]
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    output = io.StringIO()
    result = unittest.TextTestRunner(stream=output, verbosity=2, resultclass=EvidenceResult).run(suite)
    report = {"schema": "pe-installed-candidate-evidence/v1", "source_revision": revision,
              "version": importlib.metadata.version("pypoker-eval"), "python": sys.version,
              "platform": platform.platform(), "wheel": wheel.name,
              "wheel_sha256": sha256(wheel.read_bytes()), "loaded_modules": loaded,
              "test_sha256": hashes, "tests_run": result.testsRun, "subtests": result.subtests,
              "failures": [(str(t), e) for t, e in result.failures],
              "errors": [(str(t), e) for t, e in result.errors],
              "skipped": [(str(t), reason) for t, reason in result.skipped],
              "passed": result.wasSuccessful()}
    return report, output.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--tests", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report, log = collect(args.wheel, args.tests, args.revision)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write("\n")
    print(log, file=sys.stderr)
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
