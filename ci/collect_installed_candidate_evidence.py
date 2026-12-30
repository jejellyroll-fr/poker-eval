"""Combine installed-wheel test, probe and FPDB trial evidence for #796."""
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET


def collect(trial_path, probe_path, junit_path, wheel):
    trial = json.loads(trial_path.read_text())
    probe = json.loads(probe_path.read_text())
    if hashlib.sha256(wheel.read_bytes()).hexdigest() != trial["wheel_sha256"]:
        raise ValueError("wheel hash differs from trial")
    if probe["wrapper"] != trial["wrapper_path"] or probe["extension"] != trial["extension_path"]:
        raise ValueError("probe and trial loaded different installations")
    root = ET.parse(junit_path)
    suites = list(root.iter("testsuite"))
    if not suites or any(int(s.get(k, 0)) for s in suites for k in ("errors", "failures")):
        raise ValueError("JUnit contains failures or has no suites")
    cases = list(root.iter("testcase"))
    skipped = [{"class": c.get("classname"), "name": c.get("name"),
                "reason": c.find("skipped").get("message")}
               for c in cases if c.find("skipped") is not None]
    return {"schema": "pe-installed-candidate-evidence/v1",
            "candidate_sha": trial["candidate_sha"], "trial": trial, "probe": probe,
            "junit": {"test_cases": len(cases), "skipped": skipped,
                      "suite_test_count": sum(int(s.get("tests", 0)) for s in suites),
                      "errors": 0, "failures": 0,
                      "sha256": hashlib.sha256(junit_path.read_bytes()).hexdigest()},
            "scope": "local installed wheel and isolated FPDB equity adapter"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("trial", "probe", "junit", "wheel", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    result = collect(args.trial, args.probe, args.junit, args.wheel)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
