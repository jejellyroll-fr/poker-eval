"""Gates that once passed without checking anything must now fail.

Each test runs the real `run:` script of a workflow step on a small fake tree,
once healthy and once broken. It needs the standard library, PyYAML, bash and
grep/find/tar:

    python3 -m unittest scripts/ci/tests/test_validation_gates.py
"""

import os
import re
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[3] / ".github" / "workflows"


def load(name):
    document = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    document["on"] = document.pop(True, document.get("on"))  # YAML 1.1 `on:`
    return document


def step_script(workflow, job, step):
    for candidate in load(workflow)["jobs"][job]["steps"]:
        if candidate.get("name") == step:
            return candidate["run"]
    raise AssertionError(f"{workflow}: no step {step!r} in job {job!r}")


def write(path, text="", executable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if executable:
        path.chmod(0o755)


def bash(script, cwd, **env):
    return subprocess.run(
        ["bash", "-e", "-c", script], cwd=cwd, capture_output=True, text=True,
        env={**os.environ, **env}, check=False,
    )


@unittest.skipIf(os.name == "nt", "the steps under test are POSIX shell")
class IsaLeakCheck(unittest.TestCase):
    def run_check(self, database):
        script = step_script("ci.yml", "test-portable-dispatch",
                             "Verify no ISA flag leaked into global compile flags")
        with tempfile.TemporaryDirectory() as tmp:
            if database is not None:
                write(Path(tmp, "build-portable", "compile_commands.json"), database)
            return bash(script, tmp)

    def test_clean_build_and_allowed_file_pass(self):
        self.assertEqual(self.run_check('"cc -O2 -c src/core/a.c"\n').returncode, 0)
        self.assertEqual(
            self.run_check('"cc -mavx2 -c src/core/eval_7c_simd.c"\n').returncode, 0)

    def test_leaked_flag_fails(self):
        for flag in ("-mavx2", "-mavx512f", "-march=native"):
            with self.subTest(flag=flag):
                result = self.run_check(f'"cc {flag} -c src/core/a.c"\n')
                self.assertNotEqual(result.returncode, 0)

    def test_missing_compile_database_fails(self):
        self.assertNotEqual(self.run_check(None).returncode, 0)


class PortableBuildProof(unittest.TestCase):
    """The portable job builds two targets on push and pull_request; the
    Valgrind job is what still proves that everything compiles there."""

    def test_a_targeted_build_keeps_the_full_one_on_the_same_events(self):
        narrowed = step_script("ci.yml", "test-portable-dispatch",
                               "Build portable build")
        self.assertIn("--target", narrowed)
        sanitizers = load("infra-sanitizers.yml")

        def options(workflow, job, step):
            return dict(re.findall(r"-D(\w+)=(\w+)",
                                   step_script(workflow, job, step)))

        portable = options("ci.yml", "test-portable-dispatch",
                           "Configure portable build")
        valgrind = options("infra-sanitizers.yml", "valgrind",
                           "Configure (Release)")
        portable.pop("CMAKE_EXPORT_COMPILE_COMMANDS")
        # EXAMPLES only adds targets; every other option must be the same, or
        # the Valgrind build no longer covers what the portable job skips.
        self.assertEqual(portable.pop("BUILD_EXAMPLES"), "OFF")
        self.assertEqual(valgrind.pop("BUILD_EXAMPLES"), "ON")
        self.assertEqual(valgrind, portable)
        self.assertNotIn("--target",
                         step_script("infra-sanitizers.yml", "valgrind", "Build"))
        self.assertNotIn("if", sanitizers["jobs"]["valgrind"])
        ci = load("ci.yml")
        for event in ("push", "pull_request"):
            with self.subTest(event=event):
                self.assertIn(event, sanitizers["on"])
                self.assertEqual(sanitizers["on"][event], ci["on"][event])


@unittest.skipIf(os.name == "nt", "the steps under test are POSIX shell")
class ValgrindGate(unittest.TestCase):
    def run_gate(self, errors, exit_code):
        script = step_script("infra-sanitizers.yml", "valgrind",
                             "Run short solve under Valgrind")
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp, "build-vg", "bench_cfr_omaha_river"), "#!/bin/sh\n", True)
            write(Path(tmp, "bin", "valgrind"), (
                "#!/bin/sh\n"
                'for a in "$@"; do case "$a" in --log-file=*) f="${a#--log-file=}";;'
                " esac; done\n"
                f"echo '==1== ERROR SUMMARY: {errors} errors from 0 contexts' > \"$f\"\n"
                f"exit {exit_code}\n"), True)
            return bash(script, tmp, PATH=f"{tmp}/bin{os.pathsep}{os.environ['PATH']}")

    def test_clean_run_passes(self):
        result = self.run_gate(0, 0)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_memory_errors_fail(self):
        self.assertNotEqual(self.run_gate(7, 42).returncode, 0)


@unittest.skipIf(os.name == "nt", "the steps under test are POSIX shell")
class ReleasePackaging(unittest.TestCase):
    STEPS = (("build-native", "Package (Unix)"),
             ("build-linux-arm64", "Package Linux ARM64"))

    def package(self, job, step, built, fail_copy=False):
        script = step_script("release.yml", job, step).replace(
            "${{ matrix.asset_suffix }}", "test.tar.gz")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in ("include/poker_eval/a.h", "LICENSE", "LICENCE",
                         "THIRD_PARTY_NOTICES.md", "docs/governance/licensing.md",
                         "docs/governance/license-matrix.md",
                         "docs/governance/downstream-guide.md"):
                write(root / path)
            (root / "build").mkdir()
            for path, executable in built:
                write(root / path, "x", executable)
            env = {"RELEASE_TAG": "v0", "GITHUB_ENV": str(root / "env")}
            if fail_copy:
                fake = root / "fake-bin" / "cp"
                write(fake, '#!/bin/sh\ncase "$*" in *release_pkg/lib/*) for last do :; done; /bin/cp "$2" "$last"; exit 1;; esac\nexec /bin/cp "$@"\n', True)
                env["PATH"] = str(fake.parent) + os.pathsep + os.environ["PATH"]
            result = bash(script, tmp, **env)
            members = []
            for archive in root.glob("*.tar.gz"):
                with tarfile.open(archive) as opened:
                    members = [m.name.removeprefix("./") for m in opened]
            return result, members

    def test_archive_holds_the_binaries_and_libraries(self):
        for job, step in self.STEPS:
            with self.subTest(job=job):
                result, members = self.package(
                    job, step, [("build/tools/pe_tool", True), ("build/lib/liba.a", False)])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("bin/pe_tool", members)
                self.assertIn("lib/liba.a", members)

    def test_cmake_probe_binaries_are_neither_shipped_nor_enough(self):
        probe = ("build/CMakeFiles/3.31/CompilerIdC/a.out", True)
        library = ("build/lib/liba.a", False)
        for job, step in self.STEPS:
            with self.subTest(job=job):
                result, _ = self.package(job, step, [probe, library])
                self.assertNotEqual(result.returncode, 0)
                result, members = self.package(
                    job, step, [probe, library, ("build/tools/pe_tool", True)])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("bin/a.out", members)

    def test_partial_copy_failure_fails_packaging(self):
        for job, step in self.STEPS:
            with self.subTest(job=job):
                result, members = self.package(job, step, [
                    ("build/tools/pe_tool", True), ("build/lib/liba.a", False),
                    ("build/lib/libb.a", False)], fail_copy=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(members, [])

    def test_missing_binaries_or_libraries_fail(self):
        for job, step in self.STEPS:
            for built in ([("build/lib/liba.a", False)], [("build/tools/pe_tool", True)]):
                with self.subTest(job=job, built=built[0][0]):
                    result, _ = self.package(job, step, built)
                    self.assertNotEqual(result.returncode, 0)


class TokenPermissions(unittest.TestCase):
    def test_every_pull_request_workflow_limits_its_token(self):
        for path in sorted(WORKFLOWS.glob("*.yml")):
            document = load(path.name)
            triggers = document["on"]
            if "pull_request" not in triggers:
                continue
            with self.subTest(workflow=path.name):
                self.assertEqual(document.get("permissions"), {"contents": "read"})


if __name__ == "__main__":
    unittest.main()
