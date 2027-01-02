"""Combine wheel-bound installed tests, probe, FPDB trial and baseline evidence."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET  # nosec B405 # nosemgrep

REQUIRED_MODULES = (
    "test_explicit_ranking_oracles", "test_multiway_equity", "test_python_draw_oracles",
    "test_python_low27_routing", "test_python_shortdeck_profiles", "test_python_split_draw",
    "test_range_equity",
)
MIN_TEST_CASES = 55
BASELINE_SHA = "e2ac55be773486728185649839ade7d296b48d24"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def junit_cases(path):
    raw = path.read_bytes()
    # Restrict the input to UTF-8 XML without declarations of entities or DTDs.
    if len(raw) > 16 * 1024 * 1024:
        raise ValueError("JUnit file too large")
    xml = raw.decode("utf-8-sig")
    if "<!DOCTYPE" in xml.upper() or "<!ENTITY" in xml.upper() or "\x00" in xml:
        raise ValueError("JUnit DTD and entities are forbidden")
    root = ET.fromstring(xml)  # nosec B314 # nosemgrep
    suites = list(root.iter("testsuite"))
    if not suites or any(int(s.get(k, 0)) for s in suites for k in ("errors", "failures")):
        raise ValueError("JUnit contains failures or has no suites")
    cases = {}
    for case in root.iter("testcase"):
        cls, name = case.get("classname", ""), case.get("name", "")
        if not cls or not name or (cls, name) in cases:
            raise ValueError("invalid or duplicate JUnit case")
        if case.find("error") is not None or case.find("failure") is not None:
            raise ValueError("JUnit case failed")
        skip = case.find("skipped")
        cases[(cls, name)] = "skipped" if skip is not None else "passed"
    modules = {module: sum(cls.split(".")[0] == module for cls, _ in cases)
               for module in REQUIRED_MODULES}
    if len(cases) < MIN_TEST_CASES or not all(modules.values()):
        raise ValueError("JUnit is missing required modules or cases")
    suite_count = sum(int(s.get("tests", 0)) for s in suites)
    if suite_count < len(cases):
        raise ValueError("JUnit suite count is below its case count")
    return cases, modules, suite_count


def validate_trial(trial, probe, wheel):
    if digest(wheel) != trial["wheel_sha256"]:
        raise ValueError("wheel hash differs from trial")
    if probe["wrapper"] != trial["wrapper_path"] or probe["extension"] != trial["extension_path"]:
        raise ValueError("probe and trial loaded different installations")
    if digest(Path(trial["extension_path"])) != trial["extension_sha256"]:
        raise ValueError("installed extension hash differs from trial")
    if digest(Path(trial["wrapper_path"])) != trial["wrapper_sha256"]:
        raise ValueError("installed wrapper hash differs from trial")
    expected = {"holdem": [1., 0.], "omaha": [0., 1.],
                "lowball27": [1., 0.], "27_triple_draw": [1., 0.]}
    if trial["exact"] != expected:
        raise ValueError("unexpected FPDB exact results")
    if "extended_exact" in trial and trial["extended_exact"] != {
            "omaha5": [0., 1.], "omaha6": [0., 1.], "omaha5_8": [.5, .5]}:
        raise ValueError("unexpected FPDB extended exact results")
    unsupported = "ValueError" if "extended_exact" in trial else "RuntimeError"
    if trial.get("refusals") != {"unsupported_game": unsupported,
                                  "unknown_game": "ValueError",
                                  "duplicate_card": "ValueError"}:
        raise ValueError("FPDB refusal checks missing or unexpected")
    reference = trial["weighted_reference"]
    expected_reference = [599 / 2664, 319 / 592, 1259 / 5328]
    if (len(reference) != 3 or any(not math.isfinite(x) for x in reference) or
            any(abs(x - y) > 1e-12 for x, y in zip(reference, expected_reference)) or
            abs(sum(reference) - 1) > 1e-10):
        raise ValueError("invalid weighted reference")
    tolerance = trial["sample_absolute_tolerance"]
    if not 0 < tolerance <= .015 or set(trial["weighted_samples"]) != {"89", "190", "291"}:
        raise ValueError("invalid FPDB sampling contract")
    checks = {}
    for seed, sample in trial["weighted_samples"].items():
        if len(sample) != 3 or any(not math.isfinite(x) or x < 0 for x in sample):
            raise ValueError("invalid weighted sample")
        mass = sum(sample)
        # FPDB reports rounded equities. Preserve raw mass and check the
        # normalized vector against the independent reference.
        if mass <= 0 or abs(mass - 1) > .0031:
            raise ValueError("weighted sample mass outside rounding tolerance")
        normalized = [x / mass for x in sample]
        if any(abs(x - y) > tolerance for x, y in zip(normalized, reference)):
            raise ValueError("weighted sample differs from reference")
        checks[seed] = {"raw_mass": mass, "normalized": normalized}
    return checks


def collect(trial_path, probe_path, junit_path, wheel, binding_path, baseline_path):
    trial, probe, binding, baseline = (json.loads(p.read_text()) for p in
                                      (trial_path, probe_path, binding_path, baseline_path))
    weighted = validate_trial(trial, probe, wheel)
    cases, modules, suite_count = junit_cases(junit_path)
    for key, expected in {
        "candidate_sha": trial["candidate_sha"], "wheel_sha256": digest(wheel),
        "extension_sha256": trial["extension_sha256"], "extension_path": trial["extension_path"],
        "wrapper_path": trial["wrapper_path"], "wrapper_sha256": trial["wrapper_sha256"],
        "junit_sha256": digest(junit_path),
        "pytest_exit_code": 0,
    }.items():
        if binding.get(key) != expected:
            raise ValueError("installed test binding mismatch: " + key)
    if (baseline.get("schema") != "pe-installed-baseline/v1" or
            baseline.get("candidate_sha") != BASELINE_SHA or
            baseline["identity"].get("candidate_sha") != BASELINE_SHA):
        raise ValueError("unexpected baseline revision")
    prior = {(x["class"], x["name"]): x["verdict"] for x in baseline["cases"]}
    if set(prior) != set(cases):
        raise ValueError("baseline and candidate test cases differ")
    comparison = [{"class": c, "name": n, "baseline": prior[c, n], "candidate": cases[c, n]}
                  for c, n in sorted(cases)]
    return {"schema": "pe-installed-candidate-evidence/v2",
            "candidate_sha": trial["candidate_sha"], "trial": trial, "probe": probe,
            "junit": {"test_cases": len(cases), "modules": modules,
                      "skipped": [{"class": c, "name": n} for (c, n), v in cases.items()
                                  if v == "skipped"],
                      "suite_test_count": suite_count, "subtest_count": suite_count - len(cases),
                      "errors": 0, "failures": 0,
                      "sha256": digest(junit_path), "binding": binding},
            "fpdb_weighted_checks": weighted,
            "baseline_comparison": {"identity": baseline["identity"], "cases": comparison,
                                    "probe": baseline["probe"], "fpdb": baseline["fpdb"]},
            "scope": "local installed wheel and isolated FPDB equity adapter"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("trial", "probe", "junit", "wheel", "binding", "baseline", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    result = collect(args.trial, args.probe, args.junit, args.wheel, args.binding, args.baseline)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
