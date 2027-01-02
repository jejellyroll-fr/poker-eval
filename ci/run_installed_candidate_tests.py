"""Run installed tests and bind their output to the loaded wheel and revision."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess  # nosec B404  # nosemgrep
import sys
import sysconfig
import zipfile


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(wheel, revision):
    import pokereval
    import pypokereval
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("revision must be a full Git SHA")
    extension = Path(pypokereval.__file__)
    wrapper = Path(pokereval.__file__)
    with zipfile.ZipFile(wheel) as archive:
        wrappers = [x for x in archive.namelist() if Path(x).name == "pokereval.py"]
        if len(wrappers) != 1 or hashlib.sha256(archive.read(wrappers[0])).hexdigest() != sha(wrapper):
            raise ValueError("loaded wrapper differs from wheel")
        members = [x for x in archive.namelist() if x.split("/")[-1] in
                   ("pypokereval.so", "pypokereval.pyd")]
        if len(members) != 1 or hashlib.sha256(archive.read(members[0])).hexdigest() != sha(extension):
            raise ValueError("loaded extension differs from wheel")
    return {"candidate_sha": revision, "wheel": wheel.name, "wheel_sha256": sha(wheel),
            "extension_path": str(extension), "extension_sha256": sha(extension),
            "wrapper_path": str(wrapper), "wrapper_sha256": sha(wrapper), "python": sys.version,
            "platform": platform.platform(), "architecture": platform.machine(),
            "abi": sysconfig.get_config_var("SOABI")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("wheel", "tests", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--junit", type=Path)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--probe-script", type=Path)
    parser.add_argument("--trial-script", type=Path)
    parser.add_argument("--fpdb-equity", type=Path)
    args = parser.parse_args()
    ident = identity(args.wheel.resolve(), args.revision)
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"

    def run(command):
        # Commands invoke this Python interpreter with explicitly supplied local
        # test scripts. No shell is used.
        return subprocess.run(command, cwd=args.tests, env=env, capture_output=True, text=True)  # nosec B603  # nosemgrep

    pytest = [sys.executable, "-m", "pytest", "-q"]
    if args.baseline:
        if not all((args.probe_script, args.trial_script, args.fpdb_equity)):
            parser.error("baseline requires probe, trial and FPDB paths")
        collected = run(pytest + ["--collect-only"])
        if collected.returncode:
            raise RuntimeError(collected.stdout + collected.stderr)
        nodes = [x for x in collected.stdout.splitlines() if "::" in x and not x.startswith(" ")]
        cases = []
        for node in nodes:
            parts = node.split("::")
            cls = ".".join([Path(parts[0]).stem] + parts[1:-1])
            result = run(pytest + ["--tb=no", node])
            verdict = ("crash" if result.returncode < 0 else "failed" if result.returncode
                       else "skipped" if "1 skipped" in result.stdout else "passed")
            cases.append({"class": cls, "name": parts[-1], "verdict": verdict})
        def outcome(command):
            result = run(command)
            errors = [line.strip() for line in result.stderr.splitlines() if line.strip()]
            return {"exit_code": result.returncode,
                    "verdict": "passed" if result.returncode == 0 else
                               "crash" if result.returncode < 0 else "failed",
                    "diagnostic": errors[-1][:300] if errors else ""}
        report = {"schema": "pe-installed-baseline/v1", "candidate_sha": args.revision,
                  "identity": ident, "cases": cases,
                  "probe": outcome([sys.executable, str(args.probe_script.resolve())]),
                  "fpdb": outcome([sys.executable, str(args.trial_script.resolve()),
                                   "--fpdb-equity", str(args.fpdb_equity.resolve()),
                                   "--wheel", str(args.wheel.resolve()),
                                   "--candidate-sha", args.revision])}
    else:
        if not args.junit:
            parser.error("--junit is required")
        junit = args.junit.resolve()
        result = run(pytest + ["--junitxml=" + str(junit)])
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        report = {**ident, "junit_sha256": sha(junit), "pytest_exit_code": result.returncode}
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
