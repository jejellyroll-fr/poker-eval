"""Tests for cmake/CompilerCache.cmake and scripts/ci/measure_ccache.py."""

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MODULE = ROOT / "cmake" / "CompilerCache.cmake"

GCC_LINE = (
    " /usr/libexec/gcc/x86_64-linux-gnu/13/cc1 -E -quiet -v -imultiarch x86_64-linux-gnu "
    "/dev/null -march=znver3 -mavx2 -mno-avx512f --param \"l2-cache-size=512\""
)
CLANG_LINE = (
    ' "/usr/lib/llvm-18/bin/clang" "-cc1" "-triple" "x86_64-pc-linux-gnu" "-E" '
    '"-fdebug-compilation-dir=/some/where" "-target-cpu" "znver4" '
    '"-target-feature" "+avx512f"'
)

needs_cmake = pytest.mark.skipif(shutil.which("cmake") is None, reason="cmake not installed")
needs_posix_cc = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("cmake") is None or shutil.which("cc") is None,
    reason="needs cmake and a POSIX C compiler",
)

spec = importlib.util.spec_from_file_location(
    "measure_ccache", ROOT / "scripts" / "ci" / "measure_ccache.py"
)
measure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(measure)


def fingerprint(tmp_path, output):
    (tmp_path / "output.txt").write_text(output)
    script = tmp_path / "check.cmake"
    script.write_text(
        "cmake_minimum_required(VERSION 3.16)\n"
        f'include("{MODULE}")\n'
        f'file(READ "{tmp_path / "output.txt"}" text)\n'
        'pe_native_fingerprint_from_output("${text}" line)\n'
        'message("[${line}]")\n'
    )
    done = subprocess.run(
        ["cmake", "-P", str(script)], check=True, capture_output=True, text=True
    )
    return done.stderr.strip()[1:-1]


@needs_cmake
def test_gcc_frontend_line_is_extracted(tmp_path):
    line = fingerprint(tmp_path, f"gcc version 13.3.0\n{GCC_LINE}\nEnd of search list.\n")
    assert "-march=znver3" in line and "-mno-avx512f" in line


@needs_cmake
def test_clang_line_is_extracted_without_working_directory(tmp_path):
    line = fingerprint(tmp_path, f"clang version 18.1.3\n{CLANG_LINE}\n")
    assert "znver4" in line and "+avx512f" in line
    assert "compilation-dir" not in line


@needs_cmake
def test_unrecognized_output_gives_no_fingerprint(tmp_path):
    assert fingerprint(tmp_path, "cc: error: unrecognized option\n") == ""


@needs_cmake
def test_an_unexpanded_native_line_gives_no_fingerprint(tmp_path):
    line = " /usr/libexec/gcc/cc1 -E -quiet /dev/null -march=native"
    assert fingerprint(tmp_path, f"{line}\n") == ""


@pytest.fixture
def project(tmp_path):
    """A one-file project including the module, with a stand-in for ccache."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.c").write_text("int a(void) { return 1; }\n")
    (src / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.17)\n"
        "project(p C CXX)\n"
        f'include("{MODULE}")\n'
        "add_library(a STATIC a.c)\n"
    )
    shim = tmp_path / "bin" / "ccache"
    shim.parent.mkdir()
    shim.write_text('#!/bin/sh\necho "${CCACHE_EXTRAFILES:-none} $*" >> "$SHIM_LOG"\nexec "$@"\n')
    shim.chmod(0o755)
    return tmp_path


def build(project, *cmake_args, launcher=True):
    env = dict(os.environ, SHIM_LOG=str(project / "shim.log"))
    env.pop("CCACHE_EXTRAFILES", None)
    env.pop("CMAKE_C_COMPILER_LAUNCHER", None)
    env.pop("CMAKE_CXX_COMPILER_LAUNCHER", None)
    if launcher:
        env["CMAKE_C_COMPILER_LAUNCHER"] = str(project / "bin" / "ccache")
    out = project / "build"
    configure = subprocess.run(
        ["cmake", "-S", str(project / "src"), "-B", str(out), *cmake_args],
        env=env, check=True, capture_output=True, text=True,
    )
    subprocess.run(["cmake", "--build", str(out)], env=env, check=True, capture_output=True)
    # CMake's own compiler probes go through the launcher too: keep only the
    # project's translation unit and report the variable it was compiled with.
    log = project / "shim.log"
    lines = log.read_text().splitlines() if log.exists() else []
    return configure, [line.split(" ", 1)[0] for line in lines if line.endswith("/src/a.c")]


def has_mcpu_native():
    done = subprocess.run(
        ["cc", "-mcpu=native", "-E", "-x", "c", os.devnull], check=False, capture_output=True
    )
    return done.returncode == 0


@needs_posix_cc
def test_portable_build_is_not_tied_to_the_cpu(project):
    _, seen = build(project)
    assert seen == ["none"]


@needs_posix_cc
def test_native_build_hashes_the_expanded_cpu(project):
    flag = "-mcpu=native" if has_mcpu_native() else "-march=native"
    _, seen = build(project, f"-DCMAKE_C_FLAGS={flag}")
    assert len(seen) == 1
    assert seen[0].endswith("ccache-native-C.txt")
    assert Path(seen[0]).read_text().strip()


@needs_posix_cc
def test_a_failed_probe_disables_a_masquerading_compiler(project):
    """The compiler itself is a link to ccache and "native" cannot be expanded."""
    shim = project / "bin" / "ccache"
    real = shutil.which("cc")
    shim.write_text(
        "#!/bin/sh\n"
        'case " $* " in *" -### "*) exit 1 ;; esac\n'
        'echo "${CCACHE_DISABLE:-enabled} $*" >> "$SHIM_LOG"\n'
        f'exec "{real}" "$@"\n'
    )
    masquerade = project / "bin" / "cc"
    masquerade.symlink_to(shim)
    flag = "-mcpu=native" if has_mcpu_native() else "-march=native"

    configure, seen = build(
        project,
        f"-DCMAKE_C_COMPILER={masquerade}",
        f"-DCMAKE_C_FLAGS={flag}",
        launcher=False,
    )

    # CMake wraps long warnings: compare without the line breaks.
    assert "compiler cache disabled for C" in " ".join(configure.stderr.split())
    assert seen == ["1"]


@needs_posix_cc
def test_without_a_launcher_nothing_changes(project):
    _, seen = build(project, "-DCMAKE_C_FLAGS=-O1", launcher=False)
    assert seen == []
    assert not (project / "build" / "ccache-native-C.txt").exists()


def test_stats_are_summarized():
    counters = measure.parse_stats("direct_cache_hit\t3\npreprocessed_cache_hit\t1\ncache_miss\t4\n")
    assert measure.summarize(counters) == {"hits": 4, "misses": 4, "hit_rate_percent": 50.0}
    assert measure.summarize({})["hit_rate_percent"] is None


def test_header_edit_stays_inside_the_include_guard(tmp_path):
    header = tmp_path / "h.h"
    header.write_text("#ifndef H\n#define H\n#endif\n")
    measure.insert_before_endif(header, "extern int x;")
    assert header.read_text() == "#ifndef H\n#define H\nextern int x;\n#endif\n"
