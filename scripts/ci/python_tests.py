#!/usr/bin/env python3
"""Inventory and validation of the Python tests of the repository.

A Python test file is found by its name, not by a list, so a file added by a
later change is run, or fails with the reason, without anybody remembering to
register it:

* named `test*.py`, `*_test.py`, `pytest_*.py`, `unitary_test*.py`, or any
  `.py` under a `tests/` directory (fixtures excluded);
* registered in a CMakeLists.txt with a target or a generator expression: it
  needs native artefacts and CTest owns it.  With --build-dir it is replayed
  here under -O and -OO with the arguments and environment CTest uses;
* listed in .github/ci/python-tests.json: run elsewhere, excluded, or known
  to be broken, with a reason.  Broken files are named by every run;
* otherwise: run here, normally and under -O and -OO.

Commands:
  check   static: every file has a way to run, every exception is still true
  run     check, prove that each mode can go red, then run the tests
  list    print the inventory

Files that import pytest, take fixtures or use plain `Test*` classes run under
pytest; everything else needs only the standard library.  The test-only
dependencies are locked, with hashes, in
.github/ci/python-tests-requirements.txt.
"""
import argparse
import ast
import concurrent.futures
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
CHILD = os.path.join(HERE, "python_tests_child.py")
DEFAULT_ROOT = os.path.dirname(os.path.dirname(HERE))
MANIFEST = ".github/ci/python-tests.json"
REQUIREMENTS = ".github/ci/python-tests-requirements.txt"
TEST_NAME = re.compile(
    r"^(test[^/]*|[^/]*_test|pytest_[^/]*|unitary_test[^/]*)\.py$")
NOT_A_TEST = ("__init__.py", "conftest.py")
MODES = {"normal": 0, "O": 1, "OO": 2}
OWNERS = ("standalone", "ctest", "workflow", "excluded", "broken")
TIMEOUT = 600


class InventoryError(Exception):
    pass


# -- inventory ---------------------------------------------------------------

def git(root, *arguments):
    return subprocess.run(
        ["git", "-C", root] + list(arguments), check=True,
        stdout=subprocess.PIPE).stdout.decode("utf-8", "surrogateescape")


def git_files(root, pattern):
    """Tracked files and new files git does not ignore."""
    output = git(root, "ls-files", "-z", "--cached", "--others",
                 "--exclude-standard", "--", pattern)
    built = {}

    def in_build_tree(name):
        directory = os.path.dirname(name)
        if not directory:
            return False
        if directory not in built:
            built[directory] = os.path.isfile(
                os.path.join(root, directory, "CMakeCache.txt")) \
                or in_build_tree(directory)
        return built[directory]

    return sorted({
        name for name in output.split("\0")
        if name and os.path.isfile(os.path.join(root, name))
        and not in_build_tree(name)
    })


def is_test_file(path):
    parts = path.split("/")
    if parts[-1] in NOT_A_TEST or "fixtures" in parts[:-1]:
        return False
    return bool(TEST_NAME.match(parts[-1])) or "tests" in parts[:-1]


def read(root, path):
    with open(os.path.join(root, path), encoding="utf-8", errors="replace") as handle:
        return handle.read()


def classify(source, path):
    """Return how a file executes: "cases", "pytest" or "script".

    A file that would exit 0 without running anything is an error.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(source, path)
    except SyntaxError as error:
        raise InventoryError("%s: does not parse: %s" % (path, error))
    cases = set()
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for base in node.bases:
                name = base.attr if isinstance(base, ast.Attribute) else \
                    getattr(base, "id", "")
                if name.endswith("TestCase") or name in cases:
                    cases.add(node.name)
    functions = [
        node.name for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    ]
    plain_classes = any(
        isinstance(node, ast.ClassDef) and node.name.startswith("Test")
        and node.name not in cases and not node.bases
        and any(getattr(item, "name", "").startswith("test_") for item in node.body)
        for node in tree.body)
    fixtures = any(
        len(node.args.args) > len(node.args.defaults)
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"))
    imports_pytest = any(
        (isinstance(node, ast.Import)
         and any(alias.name.split(".")[0] == "pytest" for alias in node.names))
        or (isinstance(node, ast.ImportFrom)
            and (node.module or "").split(".")[0] == "pytest")
        for node in ast.walk(tree))
    if plain_classes or fixtures \
            or (imports_pytest and (cases or functions)):
        return "pytest"
    if cases:
        return "cases"
    main_guard = any(
        isinstance(node, ast.If) and "__name__" in ast.dump(node.test)
        for node in tree.body)
    if main_guard:
        used = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
        forgotten = [name for name in functions if name not in used]
        if forgotten:
            raise InventoryError(
                "%s: runs as a script but never calls %s"
                % (path, ", ".join(forgotten)))
        return "script"
    if functions:
        return "cases"
    executable = (ast.Assert, ast.For, ast.While, ast.With, ast.Try, ast.Raise,
                  ast.If)
    for node in tree.body:
        if isinstance(node, executable):
            return "script"
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            return "script"
    raise InventoryError("%s: nothing in this file executes a test" % path)


def cmake_calls(text, command):
    """Yield the argument text of each `command(...)` call, comments removed."""
    text = re.sub(r"(?m)#.*$", "", text)
    for match in re.finditer(r"(?<![\w])%s\s*\(" % command, text):
        depth, index, quoted = 1, match.end(), False
        while index < len(text) and depth:
            character = text[index]
            if character == "\\":
                index += 1
            elif character == '"':
                quoted = not quoted
            elif not quoted and character in "()":
                depth += 1 if character == "(" else -1
            index += 1
        yield text[match.end():index - 1]


def cmake_registrations(root):
    """Map each Python file named by an add_test() to (native, directory)."""
    found = {}
    for path in git_files(root, "*CMakeLists.txt"):
        text = read(root, path)
        directory = os.path.dirname(path)
        native_names = set()
        for block in cmake_calls(text, "set_tests_properties"):
            if "$<" in block:
                native_names.update(block.split("PROPERTIES")[0].split())
        for block in cmake_calls(text, "add_test"):
            words = [word.strip('"') for word in block.split()]
            name = words[words.index("NAME") + 1] if "NAME" in words else words[0]
            native = "$<" in block or name in native_names \
                or "${PE_" in block
            for index, word in enumerate(words):
                files = []
                # Values of unittest discovery options are patterns or
                # directories, even when they happen to end in ".py".
                if index and words[index - 1] in (
                        "-p", "--pattern", "-s", "--start-directory",
                        "-t", "--top-level-directory"):
                    continue
                # Options and discovery patterns do not name individual files.
                if word.endswith(".py") and not word.startswith("-") and not any(
                        character in word for character in "*?["):
                    word = word.replace("${CMAKE_CURRENT_SOURCE_DIR}",
                                        directory or ".")
                    for variable in ("${CMAKE_SOURCE_DIR}", "${PROJECT_SOURCE_DIR}"):
                        word = word.replace(variable, ".")
                    files.append(os.path.normpath(word).replace(os.sep, "/"))
                elif index >= 2 and words[index - 2:index] == ["-m", "unittest"] and word != "discover":
                    files.append(word.replace(".", "/") + ".py")
                for name_of_file in files:
                    before = found.get(name_of_file, (False, directory))
                    found[name_of_file] = (before[0] or native, before[1])
    return found


def load_manifest(root):
    path = os.path.join(root, MANIFEST)
    if not os.path.isfile(path):
        raise InventoryError("missing %s" % MANIFEST)
    with open(path, encoding="utf-8") as handle:
        document = json.load(handle)
    entries = {}
    for entry in document.get("entries", []):
        name = entry.get("path", "")
        if name in entries:
            raise InventoryError("%s: listed twice in %s" % (name, MANIFEST))
        if entry.get("owner") not in OWNERS:
            raise InventoryError("%s: owner must be one of %s"
                                 % (name, ", ".join(OWNERS)))
        if not entry.get("reason"):
            raise InventoryError("%s: every entry of %s needs a reason"
                                 % (name, MANIFEST))
        entries[name] = entry
    return entries


def allowed_skips(entry, platform=sys.platform):
    """A number, or a number per sys.platform (0 on a platform not named)."""
    allowed = entry.get("allow_skips", 0)
    return allowed.get(platform, 0) if isinstance(allowed, dict) else allowed


def inventory(root):
    """Return (tests, problems): one record per Python test file."""
    manifest = load_manifest(root)
    registered = cmake_registrations(root)
    paths = [path for path in git_files(root, "*.py") if is_test_file(path)]
    tests, problems = [], []
    for path in sorted(set(manifest) - set(paths)):
        # "pending": declared ahead of a change that is not merged yet.
        if manifest[path].get("pending"):
            continue
        problems.append("%s: listed in %s but there is no such test file; "
                        "delete the entry" % (path, MANIFEST))
    for path in paths:
        entry = manifest.get(path, {})
        owner = entry.get("owner")
        if owner is None:
            owner = "ctest" if registered.get(path, (False,))[0] \
                else "standalone"
        record = {
            "path": path, "owner": owner, "registered": path in registered,
            "allow_skips": allowed_skips(entry), "kind": None,
            "skip_match": entry.get("skip_match"),
            "reason": entry.get("reason", ""),
            "binding": registered.get(path, (False, ""))[1].startswith("bindings"),
            "optional": bool(entry.get("configuration_dependent")),
        }
        if owner == "ctest" and path not in registered:
            problems.append("%s: marked as a CTest test but no add_test() names "
                            "it" % path)
        if owner == "workflow":
            workflow = entry.get("workflow", "")
            mentions = entry.get("mentions", os.path.basename(path))
            if not os.path.isfile(os.path.join(root, workflow)):
                problems.append("%s: workflow %r does not exist" % (path, workflow))
            elif mentions not in read(root, workflow):
                problems.append("%s: %s no longer mentions %r"
                                % (path, workflow, mentions))
        if owner in ("standalone", "ctest"):
            try:
                record["kind"] = classify(read(root, path), path)
            except InventoryError as error:
                problems.append(str(error))
        tests.append(record)
    for path in sorted(registered):
        if is_test_file(path) and not os.path.isfile(os.path.join(root, path)):
            problems.append("%s: named by add_test() but missing" % path)
    if not any(test["owner"] == "standalone" for test in tests):
        problems.append("no standalone Python test found: the discovery is "
                        "broken or the tree is empty")
    return tests, problems


def check_sidecars(root):
    """Compare every tracked *.sha256 sidecar with the file it seals."""
    problems, count = [], 0
    for path in git_files(root, "*.sha256"):
        base = path[:-len(".sha256")]
        fields = read(root, path).split()
        if not fields or not re.fullmatch(r"[0-9a-f]{64}", fields[0]):
            problems.append("%s: not a SHA-256 sidecar" % path)
            continue
        candidates = [base, base + ".json"]
        if len(fields) > 1:
            candidates.insert(0, os.path.join(os.path.dirname(path),
                                              fields[1].lstrip("*")))
        for candidate in candidates:
            if os.path.isfile(os.path.join(root, candidate)):
                with open(os.path.join(root, candidate), "rb") as handle:
                    digest = hashlib.sha256(handle.read()).hexdigest()
                if digest != fields[0]:
                    problems.append("%s: %s has SHA-256 %s, sealed as %s"
                                    % (path, candidate, digest, fields[0]))
                count += 1
                break
        else:
            problems.append("%s: the sealed file is missing" % path)
    return count, problems


# -- execution ---------------------------------------------------------------

def child_environment(level, extra=None):
    environment = {
        key: value for key, value in os.environ.items()
        if not key.startswith("PE_") and key not in ("PYTHONOPTIMIZE", "PYTHONPATH")
    }
    # A different hash seed per mode: a result that depends on set or dict
    # order of strings shows up as a mode that fails on its own.
    environment["PYTHONHASHSEED"] = str(level)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    # Only the pinned pytest, without whatever plugins the host has.
    environment["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    environment.pop("PYTEST_ADDOPTS", None)
    if level:
        # The variable, not only the flag, so that child interpreters started
        # by a test run optimised too.
        environment["PYTHONOPTIMIZE"] = str(level)
    environment.update(extra or {})
    return environment


def run_file(root, path, kind, mode, arguments=(), extra=None, cwd=None,
             allow_skips=0, python=None, timeout=TIMEOUT, skip_match=None):
    """Run one file in one mode.  Return (ok, record)."""
    level = MODES[mode]
    with tempfile.TemporaryDirectory() as directory:
        result = os.path.join(directory, "result.json")
        command = [python or sys.executable]
        if level:
            command.append("-" + "O" * level)
        command += [CHILD, "--result", result, "--root", root, "--kind", kind,
                    "--optimize", str(level), os.path.join(root, path)]
        command += list(arguments)
        start = time.monotonic()
        try:
            process = subprocess.run(
                command, cwd=cwd or root, env=child_environment(level, extra),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=timeout)
            status = process.returncode
            output = process.stdout.decode("utf-8", "replace")
        except subprocess.TimeoutExpired as error:
            status = -1
            output = (error.output or b"").decode("utf-8", "replace") \
                + "\ntimed out after %s s" % timeout
        report = {"ran": None, "skipped": []}
        reason = ""
        if os.path.isfile(result):
            with open(result, encoding="utf-8") as handle:
                report = json.load(handle)
        elif status == 0:
            reason = "the process exited before reporting"
        if status:
            reason = "exit %d" % status
        elif not reason and kind != "script" and not report["ran"]:
            reason = "no test ran"
        elif not reason and len(report["skipped"]) > allow_skips:
            reason = "%d skipped, %d allowed: %s" % (
                len(report["skipped"]), allow_skips,
                "; ".join(report["skipped"]))
        elif not reason and skip_match:
            unexpected = [skip for skip in report["skipped"]
                          if not any(text in skip for text in skip_match)]
            if unexpected:
                reason = "skip not declared in skip_match: %s" % (
                    "; ".join(unexpected))
    return not reason, {
        "path": path, "mode": mode, "reason": reason, "output": output,
        "ran": report["ran"], "skipped": len(report["skipped"]),
        "seconds": time.monotonic() - start,
    }


CANARIES = {
    # name: (kind, source).  All fail for a reason `-O` could hide.
    "test_canary_unittest.py": (
        "cases", "import unittest\nclass T(unittest.TestCase):\n"
        "    def test_red(self):\n        self.assertEqual(1, 2)\n"),
    "test_canary_method_assert.py": (
        "cases", "import unittest\nclass T(unittest.TestCase):\n"
        "    def test_red(self):\n        assert 1 == 2\n"),
    "test_canary_function.py": (
        "cases", "def test_red():\n    assert 1 == 2\n"),
    "test_canary_script.py": (
        "script", "def main():\n    assert 1 == 2\n"
        "if __name__ == '__main__':\n    main()\n"),
    "test_canary_imported.py": (
        "script", "import test_canary_helper\ntest_canary_helper.check()\n"),
    "test_canary_exit.py": (
        "script", "raise SystemExit(1)\n"),
    "test_canary_silent_exit.py": (
        "cases", "import os, unittest\nos._exit(0)\n"),
    "test_canary_skip.py": (
        "cases", "import unittest\nclass T(unittest.TestCase):\n"
        "    @unittest.skip('canary')\n    def test_skip(self):\n        pass\n"),
}


PYTEST_CANARIES = {
    "test_canary_fixture.py": (
        "pytest", "def test_red(tmp_path):\n    assert 1 == 2\n"),
    "test_canary_class.py": (
        "pytest", "class TestRed:\n    def test_red(self):\n"
        "        assert 1 == 2\n"),
    "test_canary_pytest_import.py": (
        "pytest", "import pytest, test_canary_helper\n"
        "def test_red():\n    test_canary_helper.check()\n"),
    "test_canary_pytest_skip.py": (
        "pytest", "import pytest\ndef test_skip():\n    pytest.skip('canary')\n"),
}


def has_pytest():
    return importlib.util.find_spec("pytest") is not None


def prove_modes_go_red(modes, verbose=True):
    """Run deliberately failing files through the runner in every mode."""
    green = []
    with tempfile.TemporaryDirectory() as directory:
        root = os.path.realpath(directory)
        helper = os.path.join(root, "test_canary_helper.py")
        with open(helper, "w", encoding="utf-8") as handle:
            handle.write("def check():\n    assert 1 == 2\n")
        canaries = dict(CANARIES)
        if has_pytest():
            canaries.update(PYTEST_CANARIES)
        for name, (kind, source) in canaries.items():
            with open(os.path.join(root, name), "w", encoding="utf-8") as handle:
                handle.write(source)
            for mode in modes:
                ok, _ = run_file(root, name, kind, mode)
                if ok:
                    green.append("%s [%s]" % (name, mode))
    if verbose:
        print("canaries: %d failing files x %d modes, %d went red%s"
              % (len(canaries), len(modes),
                 len(canaries) * len(modes) - len(green),
                 "" if has_pytest() else " (pytest absent: its canaries not run)"))
    return green


# -- CTest collection ----------------------------------------------------------

def ctest_tests(root, build_dir, ctest="ctest"):
    output = subprocess.run(
        [ctest, "--test-dir", build_dir, "--show-only=json-v1"], check=True,
        stdout=subprocess.PIPE).stdout
    return parse_ctest(root, json.loads(output.decode("utf-8")))


def parse_ctest(root, document):
    """Return the CTest tests that run a Python file of the source tree."""
    root = os.path.realpath(root)
    collected = []
    for test in document.get("tests", []):
        command = test.get("command", [])
        properties = {item["name"]: item["value"]
                      for item in test.get("properties", [])}
        for index, word in enumerate(command[1:], 1):
            path = None
            if word.endswith(".py") and os.path.isabs(word):
                relative = os.path.relpath(os.path.realpath(word), root)
                if not relative.startswith(".."):
                    path = relative.replace(os.sep, "/")
            elif command[index - 2:index] == ["-m", "unittest"]:
                path = word.replace(".", "/") + ".py"
            if path:
                environment = dict(
                    item.split("=", 1)
                    for item in properties.get("ENVIRONMENT", []))
                collected.append({
                    "name": test["name"], "path": path, "python": command[0],
                    "arguments": command[index + 1:], "environment": environment,
                    "cwd": properties.get("WORKING_DIRECTORY"),
                    "timeout": float(properties.get("TIMEOUT", TIMEOUT)),
                    "labels": properties.get("LABELS", []),
                })
                break
    return collected


def split_by_label(collected, excluded):
    """Separate the tests carrying an excluded CTest label from the others."""
    kept, left_out = [], []
    for item in collected:
        (left_out if set(item["labels"]) & set(excluded) else kept).append(item)
    return kept, left_out


def missing_from_ctest(tests, collected, require_bindings):
    """Registered tests that this configured build does not collect."""
    present = {item["path"] for item in collected}
    missing = []
    for test in tests:
        if not test["registered"] or test["optional"] or test["path"] in present:
            continue
        if test["binding"] and not require_bindings:
            continue
        missing.append(test["path"])
    return missing


# -- commands ----------------------------------------------------------------

def report_problems(problems):
    for problem in problems:
        print("error: %s" % problem)
    if problems:
        print("\n%d problem(s).  A new test file runs by itself when it needs "
              "nothing built; one that needs a tool or a library is registered "
              "with add_test(); any other case gets an entry in %s."
              % (len(problems), MANIFEST))


def command_check(root):
    tests, problems = inventory(root)
    sidecars, sidecar_problems = check_sidecars(root)
    problems += sidecar_problems
    report_problems(problems)
    if problems:
        return 1
    counts = {owner: sum(t["owner"] == owner for t in tests) for owner in OWNERS}
    print("ok: %d Python test files (%s), %d SHA-256 sidecar(s) match"
          % (len(tests),
             ", ".join("%s %d" % item for item in counts.items()), sidecars))
    return 0


def command_list(root):
    tests, problems = inventory(root)
    for test in tests:
        print("%s\t%s\t%s\t%s" % (
            test["owner"], test["kind"] or "-",
            "cmake" if test["registered"] else "-", test["path"]))
    report_problems(problems)
    return 1 if problems else 0


def execute(jobs, parallel):
    """Run (arguments, keywords) pairs; print one line each; return records."""
    records = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=parallel) as pool:
        futures = [pool.submit(run_file, *args, **kwargs) for args, kwargs in jobs]
        for future in futures:
            ok, record = future.result()
            records.append(record)
            print("%-4s %-6s %6.2fs %s %s%s" % (
                "ok" if ok else "FAIL", record["mode"], record["seconds"],
                "%4d tests" % record["ran"] if record["ran"] is not None
                else "         -", record["path"],
                "" if ok else "  <- " + record["reason"]))
            if not ok:
                print(record["output"][-6000:])
            sys.stdout.flush()
    return records


def command_run(root, modes, build_dir, require_bindings, parallel, only_ctest,
                exclude_labels=()):
    if command_check(root):
        return 1
    tests, _ = inventory(root)
    for test in tests:
        if test["owner"] == "broken":
            print("%sNOT RUN, broken: %s: %s" % (
                "::warning::" if os.environ.get("GITHUB_ACTIONS") else "",
                test["path"], test["reason"]))
    green = prove_modes_go_red(modes)
    if green:
        print("error: these failing files passed, the run proves nothing: %s"
              % ", ".join(green))
        return 1
    needs_pytest = [t["path"] for t in tests if t["kind"] == "pytest"
                    and t["owner"] in ("standalone", "ctest")]
    if needs_pytest and not has_pytest():
        print("error: %d file(s) need pytest, which %s does not have: %s\n"
              "install with: python3 -m pip install --require-hashes -r %s"
              % (len(needs_pytest), sys.executable, ", ".join(needs_pytest),
                 REQUIREMENTS))
        return 1
    before = git(root, "status", "--porcelain")
    by_path = {test["path"]: test for test in tests}
    jobs = []
    if not only_ctest:
        for test in tests:
            if test["owner"] != "standalone":
                continue
            for mode in modes:
                jobs.append(((root, test["path"], test["kind"], mode),
                             {"allow_skips": test["allow_skips"],
                              "skip_match": test["skip_match"]}))
        if not jobs:
            print("error: the selection is empty")
            return 1
    replayed = []
    if build_dir:
        collected = ctest_tests(root, build_dir)
        missing = missing_from_ctest(tests, collected, require_bindings)
        if missing:
            print("error: registered in CMake but not collected by CTest in %s: "
                  "%s" % (build_dir, ", ".join(missing)))
            return 1
        # Only the replay: collection was checked on the whole list above.
        collected, left_out = split_by_label(collected, exclude_labels)
        for item in left_out:
            print("not replayed, label %s: %s" % (
                ",".join(sorted(set(item["labels"]) & set(exclude_labels))),
                item["path"]))
        for item in collected:
            test = by_path.get(item["path"])
            if not test or test["owner"] != "ctest":
                continue
            # CTest has run the normal mode already.
            for mode in [m for m in modes if m != "normal"] or modes:
                replayed.append(((root, item["path"], test["kind"], mode), {
                    "arguments": item["arguments"],
                    "extra": item["environment"], "cwd": item["cwd"],
                    "allow_skips": test["allow_skips"],
                    "skip_match": test["skip_match"],
                    "python": item["python"], "timeout": item["timeout"],
                }))
        if not replayed:
            print("error: %s collects no Python test that needs native "
                  "artefacts" % build_dir)
            return 1

    start = time.monotonic()
    records = execute(jobs, parallel)
    if replayed:
        print("-- tests needing native artefacts, as registered in CTest")
        # One at a time: these are RUN_SERIAL in CMake.
        records += execute(replayed, 1)

    failed = [r for r in records if r["reason"]]
    for mode in modes:
        selected = [r for r in records if r["mode"] == mode]
        print("%-6s %3d file runs, %4d test cases, %d skipped, "
              "%d failed, %.0fs cpu-wall" % (
                  mode, len(selected), sum(r["ran"] or 0 for r in selected),
                  sum(r["skipped"] for r in selected),
                  sum(bool(r["reason"]) for r in selected),
                  sum(r["seconds"] for r in selected)))
    print("elapsed %.0fs" % (time.monotonic() - start))
    after = git(root, "status", "--porcelain")
    if after != before:
        print("error: the tests changed the source tree:\n%s" % after)
        return 1
    if failed:
        print("error: %d failed run(s): %s" % (len(failed), ", ".join(
            "%s [%s]" % (r["path"], r["mode"]) for r in failed)))
        return 1
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Inventory and run the Python tests.")
    parser.add_argument("command", choices=("check", "list", "run"))
    parser.add_argument("--root", default=DEFAULT_ROOT)
    parser.add_argument("--modes", default="normal,O,OO",
                        help="comma separated: normal, O, OO")
    parser.add_argument("--build-dir", help="configured and built CMake tree: "
                        "check what CTest collects and replay native tests")
    parser.add_argument("--require-bindings", action="store_true",
                        help="the build tree has the Python binding")
    parser.add_argument("--only-ctest", action="store_true",
                        help="with --build-dir, skip the standalone tests")
    parser.add_argument("--exclude-label", action="append", default=[],
                        help="CTest label not to replay, as `ctest -LE`")
    parser.add_argument("--jobs", type=int, default=1)
    options = parser.parse_args(argv)
    root = os.path.realpath(options.root)
    modes = [mode for mode in options.modes.split(",") if mode]
    if not modes or set(modes) - set(MODES):
        parser.error("--modes takes a subset of %s" % ", ".join(MODES))
    if options.only_ctest and not options.build_dir:
        parser.error("--only-ctest needs --build-dir")
    try:
        if options.command == "check":
            return command_check(root)
        if options.command == "list":
            return command_list(root)
        build_dir = options.build_dir and os.path.abspath(options.build_dir)
        return command_run(root, modes, build_dir, options.require_bindings,
                           max(1, options.jobs), options.only_ctest,
                           options.exclude_label)
    except InventoryError as error:
        print("error: %s" % error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
