#!/usr/bin/env python3
"""Measure what ccache is worth on this project, on the machine running it.

Scenarios, in order, sharing one cache directory:

  no-ccache       fresh build without a launcher (baseline and overhead)
  cold            fresh build, empty cache
  warm            fresh build of the same sources
  one-source      fresh build after changing one .c file
  common-header   fresh build after changing a widely included header
  cmake-option    fresh build with a different CMake option
  compiler        fresh build with a second compiler (needs --alt-cc)

Every build uses the same source and build paths, like a hosted runner does.
The sources are copied to a work directory first: the checkout is never edited.
Cache save/restore is approximated by packing and unpacking the cache with
tar; network transfer is not included, read it from the job's step timings.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DEFAULT_CMAKE_ARGS = [
    "-DCMAKE_BUILD_TYPE=Release",
    "-DBUILD_TESTS=ON",
    "-DBUILD_EXAMPLES=ON",
    "-DBUILD_BINDINGS=OFF",
    "-DBUILD_GPU=OFF",
    "-DENABLE_OPENMP=OFF",
]


def log(message):
    print(message, flush=True)


def run(command, env=None, cwd=None, logfile=None):
    """Run a command and return its wall time in seconds; exit on failure."""
    start = time.monotonic()
    if logfile is None:
        completed = subprocess.run(command, check=False, env=env, cwd=cwd)
    else:
        with open(logfile, "wb") as handle:
            completed = subprocess.run(
                command, check=False, env=env, cwd=cwd,
                stdout=handle, stderr=subprocess.STDOUT,
            )
    elapsed = time.monotonic() - start
    if completed.returncode != 0:
        if logfile is not None:
            sys.stderr.write(Path(logfile).read_text(errors="replace")[-6000:])
        sys.exit(f"command failed ({completed.returncode}): {' '.join(map(str, command))}")
    return elapsed


def copy_sources(source, destination):
    """Copy the tracked files (submodules included) of a git checkout."""
    listing = subprocess.run(
        ["git", "-C", str(source), "ls-files", "-z", "--recurse-submodules"],
        check=True,
        stdout=subprocess.PIPE,
    ).stdout.decode()
    for name in filter(None, listing.split("\0")):
        origin = source / name
        if not origin.is_file():
            continue
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(origin, target)


def parse_stats(text):
    counters = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and parts[1].strip().isdigit():
            counters[parts[0]] = int(parts[1])
    return counters


def summarize(counters):
    hits = counters.get("direct_cache_hit", 0) + counters.get("preprocessed_cache_hit", 0)
    misses = counters.get("cache_miss", 0)
    total = hits + misses
    return {
        "hits": hits,
        "misses": misses,
        "hit_rate_percent": round(100.0 * hits / total, 1) if total else None,
    }


def tree_size(path):
    return sum(f.stat().st_size for f in Path(path).rglob("*") if f.is_file())


def insert_before_endif(header, line):
    """Add a line inside the include guard, so it reaches every includer."""
    text = header.read_text()
    index = text.rfind("#endif")
    if index < 0:
        sys.exit(f"{header} has no include guard to edit")
    header.write_text(text[:index] + line + "\n" + text[index:])


class Bench:
    def __init__(self, args, work):
        self.args = args
        self.work = work
        self.src = work / "src"
        self.build = work / "build"
        self.cache = work / "cache"
        self.results = []

    def environment(self, cc, cxx, use_ccache):
        env = dict(os.environ)
        for name in ("CMAKE_C_COMPILER_LAUNCHER", "CMAKE_CXX_COMPILER_LAUNCHER",
                     "CCACHE_DISABLE", "CCACHE_RECACHE", "CCACHE_EXTRAFILES"):
            env.pop(name, None)
        env["CC"] = cc
        env["CXX"] = cxx
        env["CCACHE_DIR"] = str(self.cache)
        env["CCACHE_MAXSIZE"] = "2G"
        if use_ccache:
            env["CMAKE_C_COMPILER_LAUNCHER"] = self.args.ccache
            env["CMAKE_CXX_COMPILER_LAUNCHER"] = self.args.ccache
        return env

    def scenario(self, name, cc=None, cxx=None, extra=(), use_ccache=True):
        cc = cc or self.args.cc
        cxx = cxx or self.args.cxx
        env = self.environment(cc, cxx, use_ccache)
        shutil.rmtree(self.build, ignore_errors=True)
        if use_ccache:
            run([self.args.ccache, "--zero-stats"], env=env, logfile=self.work / "zero.log")
        cmake = ["cmake", "-S", str(self.src), "-B", str(self.build), "-G", self.args.generator]
        cmake += DEFAULT_CMAKE_ARGS + self.args.cmake_arg + list(extra)
        configure = run(cmake, env=env, logfile=self.work / f"{name}-configure.log")
        build = run(
            ["cmake", "--build", str(self.build), "--parallel", str(self.args.jobs)],
            env=env,
            logfile=self.work / f"{name}-build.log",
        )
        row = {
            "scenario": name,
            "compiler": cc,
            "configure_seconds": round(configure, 1),
            "build_seconds": round(build, 1),
        }
        if use_ccache:
            stats = subprocess.run(
                [self.args.ccache, "--print-stats"],
                env=env, check=True, stdout=subprocess.PIPE,
            ).stdout.decode()
            row.update(summarize(parse_stats(stats)))
            row["cache_mib"] = round(tree_size(self.cache) / 2**20, 1)
        self.results.append(row)
        log(json.dumps(row))

    def transport(self):
        """Pack and unpack the cache, as a lower bound for save and restore."""
        archive = self.work / "cache.tar.gz"
        unpacked = self.work / "unpacked"
        unpacked.mkdir()
        pack = run(["tar", "-czf", str(archive), "-C", str(self.cache), "."])
        unpack = run(["tar", "-xzf", str(archive), "-C", str(unpacked)])
        return {
            "archive_mib": round(archive.stat().st_size / 2**20, 1),
            "pack_seconds": round(pack, 1),
            "unpack_seconds": round(unpack, 1),
        }


def markdown(report):
    lines = [
        f"### ccache measurement ({report['host']})",
        "",
        report["ccache_version"],
        "",
        "| Scenario | Configure (s) | Build (s) | Hits | Misses | Hit rate | Cache (MiB) |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in report["scenarios"]:
        rate = row.get("hit_rate_percent")
        lines.append(
            "| {} | {} | {} | {} | {} | {} | {} |".format(
                row["scenario"], row["configure_seconds"], row["build_seconds"],
                row.get("hits", "-"), row.get("misses", "-"),
                "-" if rate is None else f"{rate} %", row.get("cache_mib", "-"),
            )
        )
    transport = report["transport"]
    lines += [
        "",
        "Cache archive {archive_mib} MiB, pack {pack_seconds} s, "
        "unpack {unpack_seconds} s (no network).".format(**transport),
        "",
        "One repetition per scenario: read differences of a few seconds as noise.",
        "",
    ]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    root = Path(__file__).resolve().parents[2]
    parser.add_argument("--source", type=Path, default=root)
    parser.add_argument("--workdir", type=Path, help="kept afterwards; default: temporary")
    parser.add_argument("--cc", default=os.environ.get("CC", "cc"))
    parser.add_argument("--cxx", default=os.environ.get("CXX", "c++"))
    parser.add_argument("--alt-cc")
    parser.add_argument("--alt-cxx")
    parser.add_argument("--ccache", default="ccache")
    parser.add_argument("--generator", default="Ninja")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--cmake-arg", action="append", default=[])
    parser.add_argument("--option-change", default="-DPOKER_EVAL_EXPERIMENTAL=ON")
    parser.add_argument("--source-file", default="src/core/low_eval.c")
    parser.add_argument("--header", default="include/poker_eval/core/poker_defs.h")
    parser.add_argument("--json", type=Path)
    parser.add_argument("--markdown", type=Path)
    args = parser.parse_args(argv)

    ccache = shutil.which(args.ccache)
    if ccache is None:
        sys.exit("ccache is not installed; nothing was measured")
    args.ccache = ccache
    if bool(args.alt_cc) != bool(args.alt_cxx):
        parser.error("--alt-cc and --alt-cxx go together")

    temporary = None
    if args.workdir is None:
        temporary = tempfile.TemporaryDirectory(prefix="pe-ccache-")
        work = Path(temporary.name).resolve()
    else:
        work = args.workdir.resolve()
        if work.exists() and any(work.iterdir()):
            parser.error("--workdir must be empty or absent")
        work.mkdir(parents=True, exist_ok=True)

    bench = Bench(args, work)
    source = args.source.resolve()
    copy_sources(source, bench.src)
    source_file = bench.src / args.source_file
    header = bench.src / args.header
    for path in (source_file, header):
        if not path.is_file():
            sys.exit(f"{path.relative_to(bench.src)} is not a file of the source tree")

    bench.scenario("no-ccache", use_ccache=False)
    bench.scenario("cold")
    bench.scenario("warm")

    original = source_file.read_text()
    source_file.write_text(original + "\nint pe_ccache_probe_source(void);\n"
                           "int pe_ccache_probe_source(void) { return 1; }\n")
    bench.scenario("one-source")
    source_file.write_text(original)

    # A declaration, not a comment or a macro: it must survive preprocessing.
    original = header.read_text()
    insert_before_endif(header, "extern int pe_ccache_probe_header;")
    bench.scenario("common-header")
    header.write_text(original)

    bench.scenario("cmake-option", extra=[args.option_change])
    if args.alt_cc:
        bench.scenario("compiler", cc=args.alt_cc, cxx=args.alt_cxx)

    version = subprocess.run(
        [ccache, "--version"], check=True, stdout=subprocess.PIPE
    ).stdout.decode().splitlines()[0]
    uname = os.uname() if hasattr(os, "uname") else None
    report = {
        "host": f"{uname.sysname} {uname.machine}, {os.cpu_count()} CPUs, -j{args.jobs}"
        if uname else f"{sys.platform}, {os.cpu_count()} CPUs, -j{args.jobs}",
        "ccache_version": version,
        "cmake_args": DEFAULT_CMAKE_ARGS + args.cmake_arg,
        "scenarios": bench.results,
        "transport": bench.transport(),
    }
    text = markdown(report)
    log(text)
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n")
    if args.markdown:
        args.markdown.write_text(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(text)
    if temporary is not None:
        temporary.cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main())
