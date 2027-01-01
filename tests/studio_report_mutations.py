"""Compile targeted mutants against the native Studio report regression test.

Requires the Unix Makefiles build directory used to build pe-studio-report-test.
All modified sources and binaries are temporary.
"""
import argparse
from pathlib import Path
import shlex
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MUTATIONS = {
    "action association": ("hand->evs[a] = value;",
                           "hand->evs[(a + 1u) % row->action_count] = value;"),
    "uncertainty suffix": (" || strncmp(tail, \"+/-\", 3u) == 0", ""),
    "hand identity": ("strcmp(row->hand, hand) != 0 || ", ""),
    "truncation flag": ("app->strategy_capture_truncated = 1;",
                        "app->strategy_capture_truncated = 0;"),
    "latest report": ("marker_at = i;", "marker_at = i; break;"),
    "unmeasured EV": ("hand->evs[a] = NAN;", "hand->evs[a] = 0.0;"),
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, default=ROOT / "build-studio")
    opts = parser.parse_args()
    build = opts.build.resolve() / "tools"
    files = build / "CMakeFiles/pe-studio-report-test.dir"
    flags = (files / "flags.make").read_text().splitlines()
    def values(key):
        return shlex.split(next(s.split(" = ", 1)[1] for s in flags if s.startswith(key + " = ")))
    compile_flags = values("C_DEFINES") + values("C_INCLUDES")
    link = shlex.split((files / "link.txt").read_text())
    source = (ROOT / "tools/poker_eval_studio.c").read_text()
    subprocess.run([str(build / "pe-studio-report-test")], check=True)
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        (tmp / "tools").mkdir()
        (tmp / "src").symlink_to(ROOT / "src", target_is_directory=True)
        for label, (old, new) in MUTATIONS.items():
            assert old in source, f"Mutation no longer applies: {label}"
            mutated = tmp / "tools/poker_eval_studio.c"
            mutated.write_text(source.replace(old, new))
            obj = tmp / "test.o"
            exe = tmp / "test"
            subprocess.run(["/usr/bin/cc", "-std=gnu99", "-O0", "-Wno-everything",
                            *compile_flags, "-I" + str(ROOT / "tools"),
                            f'-DPE_STUDIO_SOURCE="{mutated}"', "-c",
                            str(ROOT / "tests/test_studio_report.c"), "-o", str(obj)], check=True)
            command = link.copy()
            command[next(i for i, x in enumerate(command) if x.endswith("test_studio_report.c.o"))] = str(obj)
            command[command.index("-o") + 1] = str(exe)
            subprocess.run(command, cwd=build, check=True)
            result = subprocess.run([str(exe)], capture_output=True, text=True)
            assert result.returncode != 0, f"Surviving mutation: {label}"
            print(f"{label}: detected ({result.stderr.strip().splitlines()[-1]})")


if __name__ == "__main__":
    main()
