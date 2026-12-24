#!/usr/bin/env python3
"""Run one Python test file and report how much of it really ran.

Started by scripts/ci/python_tests.py, one process per file, because several
test directories hold modules with the same name (`run`, `solve`, `fixture`).

Under `-O` and `-OO` the interpreter removes `assert` statements, so a test
written with them passes whatever the code does.  Test modules are therefore
compiled here with optimize=0, as pytest keeps the assertions of the modules it
rewrites, while the code under test is compiled at the level of the
interpreter, which is what an `-O` run is meant to exercise.
"""
import argparse
import importlib.abc
import importlib.machinery
import importlib.util
import inspect
import json
import os
import re
import sys
import types
import unittest

TEST_MODULE_NAME = re.compile(
    r"^(test[^/]*|[^/]*_test|pytest_[^/]*|unitary_test[^/]*)\.py$")
SKIP_EXIT_CODE = 77


def is_test_source(path):
    """True for a file whose assertions are part of the test."""
    parts = os.path.normpath(path).split(os.sep)
    return bool(TEST_MODULE_NAME.match(parts[-1])) or "tests" in parts[:-1]


def compile_keeping_asserts(path):
    with open(path, "rb") as handle:
        return compile(handle.read(), path, "exec", dont_inherit=True, optimize=0)


class KeepAssertsLoader(importlib.machinery.SourceFileLoader):
    def get_code(self, fullname):
        # No bytecode cache: the .pyc of an optimised level must not be reused.
        return compile_keeping_asserts(self.get_filename(fullname))


class KeepAssertsFinder(importlib.abc.MetaPathFinder):
    """Give test modules imported by another test the same treatment."""

    def __init__(self, root):
        self.root = os.path.realpath(root) + os.sep

    def find_spec(self, name, path=None, target=None):
        spec = importlib.machinery.PathFinder.find_spec(name, path, target)
        if spec is None or not spec.origin or not spec.origin.endswith(".py"):
            return None
        origin = os.path.realpath(spec.origin)
        if not origin.startswith(self.root):
            return None
        if not is_test_source(origin[len(self.root):]):
            return None
        spec.loader = KeepAssertsLoader(spec.name, spec.origin)
        spec.cached = None
        return spec


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def function_cases(module):
    """Wrap the top-level `test_*` functions of a module, pytest style."""
    for name, value in sorted(vars(module).items()):
        if not name.startswith("test_") or not inspect.isfunction(value):
            continue
        if value.__module__ != module.__name__:
            continue
        required = [
            parameter.name
            for parameter in inspect.signature(value).parameters.values()
            if parameter.default is parameter.empty
            and parameter.kind not in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD)
        ]
        if required:
            raise SystemExit(
                "%s takes %s: this runner has no fixtures; run the file with "
                "pytest from a job of its own and list it in "
                ".github/ci/python-tests.json" % (name, ", ".join(required)))
        yield unittest.FunctionTestCase(value, description=name)


def reject_never_run(suite):
    """Calling an `async def` or a generator runs none of its body, and the
    case would pass.  IsolatedAsyncioTestCase awaits its coroutines itself."""
    for case in suite:
        if isinstance(case, unittest.FunctionTestCase):
            body = case._testFunc
        else:
            body = getattr(case, case._testMethodName, None)
        if inspect.isgeneratorfunction(body) or inspect.isasyncgenfunction(body) \
                or (inspect.iscoroutinefunction(body) and not isinstance(
                    case, unittest.IsolatedAsyncioTestCase)):
            raise SystemExit("%s: its body would never run" % case.id())


def run_cases(path, root):
    name = os.path.splitext(os.path.relpath(path, root))[0].replace(os.sep, ".")
    if not all(part.isidentifier() for part in name.split(".")):
        name = os.path.splitext(os.path.basename(path))[0]
    loader = KeepAssertsLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader, origin=path)
    module = importlib.util.module_from_spec(spec)
    module.__file__ = path
    sys.modules[name] = module
    loader.exec_module(module)

    suite = unittest.TestSuite()
    suite.addTests(flatten(unittest.defaultTestLoader.loadTestsFromModule(module)))
    suite.addTests(function_cases(module))
    reject_never_run(suite)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    skipped = ["%s: %s" % (case.id(), reason) for case, reason in result.skipped]
    status = 0 if result.wasSuccessful() else 1
    return status, result.testsRun, skipped


class PytestCounter:
    """pytest plugin: how many tests were reached, and which were skipped."""

    def __init__(self):
        self.ran = 0
        self.skipped = []

    def pytest_runtest_logreport(self, report):
        # An xfail is reported as skipped: it has to be declared as well.
        if report.skipped:
            self.skipped.append(report.nodeid)
        if report.skipped or report.when == "call":
            self.ran += 1

    def pytest_collectreport(self, report):
        if report.skipped:
            self.skipped.append(report.nodeid or str(report.fspath))


def run_pytest(path, root):
    """pytest rewrites the asserts of test modules, so they survive `-O`."""
    import pytest

    counter = PytestCounter()
    status = pytest.main(
        [path, "-q", "-p", "no:cacheprovider", "--rootdir", root],
        plugins=[counter])
    return int(status), counter.ran, counter.skipped


def run_script(path, arguments):
    module = types.ModuleType("__main__")
    module.__file__ = path
    sys.modules["__main__"] = module
    sys.argv = [path] + list(arguments)
    code = compile_keeping_asserts(path)
    status = 0
    try:
        exec(code, module.__dict__)
    except SystemExit as error:
        if error.code is None:
            status = 0
        elif isinstance(error.code, int):
            status = error.code
        else:
            print(error.code, file=sys.stderr)
            status = 1
    skipped = []
    if status == SKIP_EXIT_CODE:
        status, skipped = 0, ["%s: exit %d" % (path, SKIP_EXIT_CODE)]
    return status, None, skipped


def run_entry_point(path, arguments):
    """A `unittest` file given arguments reads them in its own `main()`:
    importing its cases would leave that setup out.  Run it as a script and
    record what its runner did."""
    results = []
    run = unittest.TextTestRunner.run

    def recording_run(runner, test):
        results.append(run(runner, test))
        return results[-1]

    unittest.TextTestRunner.run = recording_run
    try:
        status, _, skipped = run_script(path, arguments)
    finally:
        unittest.TextTestRunner.run = run
    if not results:
        # Exit 77 before any case ran is one skip; anything else ran nothing.
        return status, len(skipped), skipped
    skipped = ["%s: %s" % (case.id(), reason)
               for result in results for case, reason in result.skipped]
    if status == 0 and not all(result.wasSuccessful() for result in results):
        status = 1
    return status, sum(result.testsRun for result in results), skipped


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run one Python test file.")
    parser.add_argument("--result", required=True, help="JSON report to write")
    parser.add_argument("--root", required=True)
    parser.add_argument("--kind", required=True, choices=("cases", "pytest", "script"))
    parser.add_argument("--optimize", required=True, type=int, choices=(0, 1, 2))
    parser.add_argument("path")
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    options = parser.parse_args(argv)

    if sys.flags.optimize != options.optimize:
        print("asked for optimisation level %d, the interpreter runs at %d"
              % (options.optimize, sys.flags.optimize), file=sys.stderr)
        return 3

    root = os.path.realpath(options.root)
    path = os.path.realpath(options.path)
    sys.meta_path.insert(0, KeepAssertsFinder(root))
    # What `python file.py` puts first, then what `python -m unittest` adds.
    sys.path[0] = os.path.dirname(path)
    if options.kind == "cases":
        sys.path.insert(1, root)
        if options.arguments:
            status, ran, skipped = run_entry_point(path, options.arguments)
        else:
            status, ran, skipped = run_cases(path, root)
    elif options.kind == "pytest":
        sys.path.insert(1, root)
        status, ran, skipped = run_pytest(path, root)
    else:
        status, ran, skipped = run_script(path, options.arguments)

    with open(options.result, "w", encoding="utf-8") as handle:
        json.dump({"status": status, "ran": ran, "skipped": skipped}, handle)
    sys.stdout.flush()
    sys.stderr.flush()
    return status


if __name__ == "__main__":
    sys.exit(main())
