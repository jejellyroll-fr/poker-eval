"""Tests of scripts/ci/python_tests.py, on small throwaway repositories."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import python_tests  # noqa: E402

PASSING = ("import unittest\nclass T(unittest.TestCase):\n"
           "    def test_ok(self):\n        self.assertTrue(True)\n")


class Repository(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        self.manifest([])

    def write(self, path, text):
        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as handle:
            handle.write(text)

    def manifest(self, entries):
        self.write(python_tests.MANIFEST, json.dumps({"entries": entries}))

    def inventory(self):
        tests, problems = python_tests.inventory(self.root)
        return {test["path"]: test for test in tests}, problems

    def quiet(self, function, *arguments):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            status = function(*arguments)
        return status, output.getvalue()


class Discovery(Repository):
    def test_unittest_discovery_does_not_register_patterns_or_flags(self):
        self.write("tests/test_a.py", PASSING)
        self.write("tests/test_b.py", PASSING)
        self.write("tests/helper.py", "VALUE = 1\n")
        self.write("tests/CMakeLists.txt", """
add_test(NAME discovered COMMAND Python3::Interpreter -m unittest discover
    -s ${PROJECT_SOURCE_DIR}/tests -p test_*.py)
add_test(NAME literal_pattern COMMAND Python3::Interpreter -m unittest discover
    -s ${PROJECT_SOURCE_DIR}/tests -p test_missing.py)
add_test(NAME flag COMMAND tool -DOUTPUT=tests/helper.py)
""")
        registered = python_tests.cmake_registrations(self.root)
        self.assertNotIn("tests/test_a.py", registered)
        self.assertNotIn("tests/test_b.py", registered)
        self.assertNotIn("tests/helper.py", registered)
        self.assertNotIn("test_*.py", registered)
        self.assertNotIn("test_missing.py", registered)
        self.assertNotIn("discover.py", registered)

    def test_an_unlisted_new_file_is_run_without_being_registered(self):
        self.write("tests/test_added_by_a_stacked_change.py", PASSING)
        tests, problems = self.inventory()
        self.assertEqual(problems, [])
        self.assertEqual(
            tests["tests/test_added_by_a_stacked_change.py"]["owner"],
            "standalone")

    def test_names_that_count_and_names_that_do_not(self):
        for path in ("tests/test_a.py", "tests/helper.py", "research/x/test_b.py",
                     "tools/c_test.py", "tests/fixtures/maker.py",
                     "research/x/module.py", "tests/__init__.py"):
            self.write(path, PASSING)
        tests, _ = self.inventory()
        self.assertEqual(sorted(tests), [
            "research/x/test_b.py", "tests/helper.py", "tests/test_a.py",
            "tools/c_test.py"])

    def test_build_trees_are_not_scanned(self):
        self.write("tests/test_a.py", PASSING)
        self.write("out/CMakeCache.txt", "")
        self.write("out/copy/test_b.py", PASSING)
        self.assertEqual(sorted(self.inventory()[0]), ["tests/test_a.py"])

    def test_an_empty_selection_is_an_error(self):
        _, problems = self.inventory()
        self.assertIn("no standalone Python test found", problems[0])

    def test_a_file_that_runs_nothing_is_an_error(self):
        self.write("tests/test_a.py", PASSING)
        self.write("tests/test_empty.py", "import os\n\ndef check():\n    pass\n")
        _, problems = self.inventory()
        self.assertEqual(len(problems), 1)
        self.assertIn("nothing in this file executes a test", problems[0])

    def test_a_script_that_forgets_a_test_function_is_an_error(self):
        self.write("tests/test_a.py", PASSING)
        self.write("tests/test_b.py",
                   "def test_one():\n    pass\ndef test_two():\n    pass\n"
                   "if __name__ == '__main__':\n    test_one()\n")
        _, problems = self.inventory()
        self.assertIn("never calls test_two", problems[0])

    def test_functions_without_a_main_guard_are_called(self):
        self.write("tests/test_a.py", "def test_one():\n    pass\n")
        tests, problems = self.inventory()
        self.assertEqual(problems, [])
        self.assertEqual(tests["tests/test_a.py"]["kind"], "cases")
        ok, record = python_tests.run_file(
            self.root, "tests/test_a.py", "cases", "normal")
        self.assertTrue(ok, record["output"])
        self.assertEqual(record["ran"], 1)

    def test_cmake_decides_what_needs_built_artefacts(self):
        for name in ("test_tool", "test_env", "test_pure", "test_module"):
            self.write("tests/%s.py" % name, PASSING)
        self.write("tests/CMakeLists.txt", """
# add_test(NAME commented COMMAND python test_pure.py $<TARGET_FILE:x>)
add_test(NAME a COMMAND Python3::Interpreter
    ${CMAKE_CURRENT_SOURCE_DIR}/test_tool.py $<TARGET_FILE:tool>)
add_test(NAME b COMMAND Python3::Interpreter
    ${CMAKE_SOURCE_DIR}/tests/test_env.py)
set_tests_properties(b PROPERTIES ENVIRONMENT "TOOL=$<TARGET_FILE:tool>")
add_test(NAME c COMMAND Python3::Interpreter
    ${CMAKE_CURRENT_SOURCE_DIR}/test_pure.py)
add_test(NAME d COMMAND Python3::Interpreter -m unittest tests.test_module)
""")
        tests, problems = self.inventory()
        self.assertEqual(problems, [])
        self.assertEqual(
            {path[6:-3]: (t["owner"], t["registered"]) for path, t in tests.items()},
            {"test_tool": ("ctest", True), "test_env": ("ctest", True),
             "test_pure": ("standalone", True),
             "test_module": ("standalone", True)})

    def test_stale_or_unexplained_manifest_entries_fail(self):
        self.write("tests/test_a.py", PASSING)
        self.write("tests/test_b.py", PASSING)
        self.write(".github/workflows/other.yml", "run: nothing\n")
        self.manifest([
            {"path": "tests/test_gone.py", "owner": "excluded", "reason": "r"},
            {"path": "tests/test_b.py", "owner": "workflow", "reason": "r",
             "workflow": ".github/workflows/other.yml"},
        ])
        _, problems = self.inventory()
        self.assertIn("there is no such test file", problems[0])
        self.assertIn("no longer mentions 'test_b.py'", problems[1])
        self.manifest([{"path": "tests/test_a.py", "owner": "excluded"}])
        with self.assertRaisesRegex(python_tests.InventoryError, "needs a reason"):
            self.inventory()

    def test_skips_per_platform_and_entries_for_files_to_come(self):
        entry = {"allow_skips": {"linux": 5}}
        self.assertEqual(python_tests.allowed_skips(entry, "linux"), 5)
        self.assertEqual(python_tests.allowed_skips(entry, "darwin"), 0)
        self.assertEqual(python_tests.allowed_skips({"allow_skips": 1}, "x"), 1)
        self.write("tests/test_a.py", PASSING)
        self.manifest([{"path": "tests/test_later.py", "owner": "standalone",
                        "pending": True, "reason": "r"}])
        self.assertEqual(self.inventory()[1], [])

    def test_sha256_sidecars(self):
        self.write("fixtures/data.json", "{}")
        self.write("fixtures/data.sha256",
                   hashlib.sha256(b"{}").hexdigest() + "  data.json\n")
        self.assertEqual(python_tests.check_sidecars(self.root), (1, []))
        self.write("fixtures/data.json", "{ }")
        self.assertIn("sealed as", python_tests.check_sidecars(self.root)[1][0])
        os.remove(os.path.join(self.root, "fixtures/data.json"))
        self.assertIn("missing", python_tests.check_sidecars(self.root)[1][0])


@unittest.skipUnless(python_tests.has_pytest(), "pytest is not installed")
class Pytest(Repository):
    SOURCE = """
import pytest

@pytest.mark.parametrize("value", [1, 2])
def test_values(value, tmp_path):
    assert value == 1
"""

    def test_fixtures_and_plain_classes_are_given_to_pytest(self):
        self.write("tests/test_fixture.py", "def test_a(tmp_path):\n    pass\n")
        self.write("tests/test_class.py",
                   "class TestA:\n    def test_a(self):\n        pass\n")
        self.write("tests/test_import.py", self.SOURCE)
        tests, problems = self.inventory()
        self.assertEqual(problems, [])
        self.assertEqual({t["kind"] for t in tests.values()}, {"pytest"})

    def test_a_failing_case_is_red_in_every_mode(self):
        self.write("tests/test_import.py", self.SOURCE)
        for mode in ("normal", "O", "OO"):
            ok, record = python_tests.run_file(
                self.root, "tests/test_import.py", "pytest", mode)
            self.assertFalse(ok)
            self.assertEqual((record["reason"], record["ran"]), ("exit 1", 2),
                             record["output"])


class Modes(Repository):
    modes = ("normal", "O", "OO")

    def test_every_deliberate_failure_is_red_in_every_mode(self):
        status, _ = self.quiet(python_tests.prove_modes_go_red, self.modes)
        self.assertEqual(status, [])

    def test_the_code_under_test_is_optimised_and_the_test_is_not(self):
        self.write("tests/prod.py",
                   '"""doc"""\ndef guard():\n    assert False\n')
        self.write("tests_of_prod/check.py", "")
        self.write("lib/prod_code.py",
                   '"""doc"""\ndef guard():\n    assert False\n')
        self.write("spec/test_prod.py", """
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import prod_code

class T(unittest.TestCase):
    def test_levels(self):
        level = sys.flags.optimize
        if level:
            prod_code.guard()          # stripped with the production code
        else:
            with self.assertRaises(AssertionError):
                prod_code.guard()
        self.assertEqual(prod_code.__doc__ is None, level == 2)
        self.assertEqual(os.environ.get("PYTHONOPTIMIZE", "0"), str(level))
""")
        for mode in self.modes:
            ok, record = python_tests.run_file(
                self.root, "spec/test_prod.py", "cases", mode)
            self.assertTrue(ok, record["output"])

    def test_a_skip_fails_unless_it_is_declared(self):
        self.write("tests/test_skip.py",
                   "import unittest\nclass T(unittest.TestCase):\n"
                   "    def test_a(self):\n        self.skipTest('no tool')\n")
        self.write("tests/test_skip_script.py", "raise SystemExit(77)\n")
        for path, kind in (("tests/test_skip.py", "cases"),
                           ("tests/test_skip_script.py", "script")):
            ok, record = python_tests.run_file(self.root, path, kind, "normal")
            self.assertFalse(ok)
            self.assertIn("1 skipped, 0 allowed", record["reason"])
            ok, _ = python_tests.run_file(
                self.root, path, kind, "normal", allow_skips=1)
            self.assertTrue(ok)

    def test_a_replayed_unittest_file_keeps_its_entry_point(self):
        path = "tests/test_entry.py"
        self.write(path, """\
import sys
import unittest
TOOL = None
class T(unittest.TestCase):
    def test_tool(self):
        self.assertEqual(TOOL, "helper")
def main():
    global TOOL
    TOOL = sys.argv[2]
    result = unittest.main(argv=[sys.argv[0]], exit=False)
    return 0 if result.result.wasSuccessful() else 1
if __name__ == "__main__":
    raise SystemExit(main())
""")
        for mode in ("normal", "O", "OO"):
            with self.subTest(mode=mode):
                ok, record = python_tests.run_file(
                    self.root, path, "cases", mode, ("--tool", "helper"))
                self.assertTrue(ok, record["output"])
                self.assertEqual(record["ran"], 1)
                ok, _ = python_tests.run_file(
                    self.root, path, "cases", mode, ("--tool", "other"))
                self.assertFalse(ok)

    def test_a_skip_other_than_the_declared_one_fails(self):
        path = "tests/test_skip.py"
        self.write(path,
                          "import unittest\nclass T(unittest.TestCase):\n"
                          "    def test_a(self):\n        self.skipTest('no tool')\n")
        kind = "cases"
        for match, expected in ((["no tool"], True), (["set ORACLE"], False)):
            ok, record = python_tests.run_file(
                self.root, path, kind, "normal", allow_skips=1,
                skip_match=match)
            self.assertEqual(ok, expected, record["reason"])

    def test_a_body_that_would_never_run_is_red(self):
        header = "import unittest\n"
        sources = {
            "tests/test_async.py": "async def test_a():\n    assert False\n",
            "tests/test_generator.py": "def test_a():\n    assert False\n    yield\n",
            "tests/test_method.py": header + "class T(unittest.TestCase):\n"
            "    async def test_a(self):\n        self.fail()\n",
        }
        for path, source in sources.items():
            with self.subTest(path=path):
                self.write(path, source)
                ok, record = python_tests.run_file(self.root, path, "cases", "normal")
                self.assertFalse(ok)
                self.assertIn("never run", record["output"])
        path = "tests/test_isolated.py"
        self.write(path, header + "class T(unittest.IsolatedAsyncioTestCase):\n"
                   "    async def test_a(self):\n        pass\n")
        ok, record = python_tests.run_file(self.root, path, "cases", "normal")
        self.assertTrue(ok, record["output"])

    def test_zero_cases_is_red(self):
        self.write("tests/test_none.py",
                   "import unittest\nclass T(unittest.TestCase):\n    pass\n")
        ok, record = python_tests.run_file(
            self.root, "tests/test_none.py", "cases", "normal")
        self.assertFalse(ok)
        self.assertEqual(record["reason"], "no test ran")


class Collection(Repository):
    def document(self):
        return {"tests": [
            {"name": "a", "command": ["/py", self.root + "/tests/test_a.py",
                                      "/bin/tool"],
             "properties": [{"name": "ENVIRONMENT", "value": ["K=v=w"]}]},
            {"name": "b", "command": ["/py", "-m", "unittest", "tests.test_b"]},
            {"name": "c", "command": ["/bin/binary"]},
        ]}

    def test_what_ctest_collects(self):
        collected = python_tests.parse_ctest(self.root, self.document())
        self.assertEqual([c["path"] for c in collected],
                         ["tests/test_a.py", "tests/test_b.py"])
        self.assertEqual(collected[0]["arguments"], ["/bin/tool"])
        self.assertEqual(collected[0]["environment"], {"K": "v=w"})

    def test_an_excluded_label_is_not_replayed(self):
        document = self.document()
        document["tests"][0]["properties"].append(
            {"name": "LABELS", "value": ["solver", "slow"]})
        collected = python_tests.parse_ctest(self.root, document)
        kept, left_out = python_tests.split_by_label(collected, ["slow"])
        self.assertEqual([c["name"] for c in kept], ["b"])
        self.assertEqual([c["name"] for c in left_out], ["a"])
        self.assertEqual(python_tests.split_by_label(collected, [])[1], [])

    def test_a_registration_that_was_not_collected_is_reported(self):
        collected = python_tests.parse_ctest(self.root, self.document())
        tests = [
            {"path": "tests/test_gone.py", "registered": True,
             "optional": False, "binding": False},
            {"path": "tests/test_binding.py", "registered": True,
             "optional": False, "binding": True},
            {"path": "tests/test_optional.py", "registered": True,
             "optional": True, "binding": False},
        ]
        self.assertEqual(
            python_tests.missing_from_ctest(tests, collected, False),
            ["tests/test_gone.py"])
        self.assertEqual(
            python_tests.missing_from_ctest(tests, collected, True),
            ["tests/test_gone.py", "tests/test_binding.py"])


if __name__ == "__main__":
    unittest.main()
