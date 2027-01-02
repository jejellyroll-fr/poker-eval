"""Gate CPU timing results on the numerical probe for the same case and kernel.

This consumes probe evidence, not arbitrary solver quality certificates. Timings
must be emitted by the same native probe invocation as the numerical evidence.
"""
import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path

from .cpu_numeric_budget import (CASES, TIMING_WORKLOAD, input_digest, replay_case,
                                 validate_report_identity)
from .policy_value_budget import policy_value


def _finite_tree(value):
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(_finite_tree(v) for v in value.values())
    if isinstance(value, list):
        return all(_finite_tree(v) for v in value)
    return True


def assess(report, case, kernel):
    """Return rejection reasons. An empty list means the probe passed."""
    reasons = []
    if report.get("schema") not in ("pac-cpu-numeric-probe/v2", "pac-cpu-numeric-probe/v3") or not _finite_tree(report):
        return ["invalid_report"]
    if case not in CASES:
        return ["unknown_case"]
    try:
        evidence = report["cases"][case]
        if report["schema"] == "pac-cpu-numeric-probe/v3":
            validate_report_identity(report)
            replay_case(case, evidence)
        arithmetic = evidence["arithmetic"]
        if (evidence["status"] != "evaluated" or
                any(arithmetic[k] is not True for k in ("round_nearest", "gradual_f32", "gradual_f64"))
                or arithmetic["flt_eval_method"] != 0):
            return ["unsupported_arithmetic"]
        matches = [row for row in evidence["kernels"] if row["kernel"] == kernel]
        if len(matches) != 1:
            return ["missing_or_duplicate_kernel"]
        row = matches[0]
        if report["schema"] == "pac-cpu-numeric-probe/v3":
            raw = [item for item in evidence["raw_observation"]["kernels"] if item["kernel"] == kernel]
            if len(raw) != 1:
                return ["missing_or_duplicate_kernel"]
            projection = policy_value(*CASES[case], raw[0])
            if projection["status"] == "bounded":
                if not projection["observed_budget_pass"] or not projection["budget_pass"]:
                    reasons.append("policy_value_budget")
            elif projection["status"] != "zero_mass_refused":
                reasons.append("policy_value_unverified")
        for operation in ("dot", "positive_sum"):
            if (row[f"{operation}_observed_budget_pass"] is not True or
                    row[f"{operation}_budget_pass"] is not True):
                reasons.append(f"{operation}_budget")
        normalization = row["normalization"]
        if row["normalization_status"] == "zero_mass_refused":
            if normalization or row["positive_sum_reference"] != "0":
                reasons.append("invalid_zero_mass")
        elif row["normalization_status"] == "evaluated":
            if len(normalization) != len(CASES[case][0]):
                reasons.append("normalization_shape")
            for item in normalization:
                if (item.get("status") != "bounded" or item.get("observed_budget_pass") is not True
                        or item.get("budget_pass") is not True):
                    reasons.append("normalization_budget")
                    break
        else:
            reasons.append("normalization_status")
        updates = row["updates"]
        modes = {(u["weighted"], u["clamp"]) for u in updates}
        if (len(updates) != 4 or modes != {(False, False), (False, True), (True, False), (True, True)}
                or any(type(u["weighted"]) is not bool or type(u["clamp"]) is not bool for u in updates)):
            reasons.append("update_modes")
        if any(u.get("observed_budget_pass") is not True or u.get("bound_budget_pass") is not True
               for u in updates):
            reasons.append("update_budget")
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
        reasons.append("incomplete_evidence")
    return reasons


def measurements_from_report(report):
    """Extract native timings without inventing evidence for historical reports."""
    rows = []
    for case, evidence in report.get("cases", {}).items():
        for kernel in evidence.get("kernels", []):
            if "timing" in kernel:
                rows.append({"case": case, "kernel": kernel["kernel"],
                             "precision_path": report["precision_path"],
                             "binary_sha256": report["binary_sha256"],
                             "input_sha256": evidence["input_sha256"],
                             "workload": report["timing_workload"], **kernel["timing"]})
    return rows


def rank(reports, measurements, *, require_replay=True):
    """Rank only eligible timings within each case; retain precision paths and failures.

    Measurements must match the input, workload and timing in the native report.
    Reports are keyed by precision path. Escalations need their own evidence.
    """
    accepted, rejected = {}, []
    for measurement in measurements:
        try:
            case, kernel = measurement["case"], measurement["kernel"]
            path, elapsed = measurement["precision_path"], measurement["elapsed_ns"]
            if not isinstance(path, str) or not path.strip() or type(elapsed) is not int or elapsed <= 0:
                reasons = ["invalid_measurement"]
            elif path not in reports:
                reasons = ["missing_precision_path"]
            elif reports[path].get("precision_path") != path:
                reasons = ["precision_path_mismatch"]
            elif require_replay and reports[path].get("schema") != "pac-cpu-numeric-probe/v3":
                reasons = ["raw_observation_required"]
            elif require_replay and (not isinstance(reports[path].get("binary_sha256"), str) or
                    not re.fullmatch(r"[0-9a-f]{64}", reports[path]["binary_sha256"])):
                reasons = ["invalid_binary_identity"]
            elif (not reports[path].get("binary_sha256") or
                  measurement["binary_sha256"] != reports[path]["binary_sha256"]):
                reasons = ["binary_mismatch"]
            elif case not in CASES:
                reasons = ["unknown_case"]
            else:
                report = reports[path]
                evidence = report["cases"][case]
                matches = [row for row in evidence["kernels"] if row["kernel"] == kernel]
                if (measurement.get("input_sha256") != input_digest(*CASES[case]) or
                        evidence.get("input_sha256") != measurement.get("input_sha256")):
                    reasons = ["input_mismatch"]
                elif (report.get("timing_workload") != TIMING_WORKLOAD or
                      measurement.get("workload") != TIMING_WORKLOAD):
                    reasons = ["workload_mismatch"]
                elif (len(matches) != 1 or type(measurement.get("iterations")) is not int or
                      not 1 <= measurement["iterations"] <= 10000000 or
                      matches[0].get("timing") != {"iterations": measurement["iterations"],
                                                   "elapsed_ns": elapsed}):
                    reasons = ["timing_mismatch"]
                else:
                    reasons = assess(report, case, kernel)
        except (KeyError, TypeError, AttributeError):
            reasons = ["invalid_measurement"]
        if reasons:
            rejected.append({"measurement": measurement, "reasons": reasons})
        else:
            accepted.setdefault(case, []).append(measurement)
    for case, rows in list(accepted.items()):
        counts = Counter((row["precision_path"], row["kernel"]) for row in rows)
        unique = []
        for row in rows:
            if counts[row["precision_path"], row["kernel"]] > 1:
                rejected.append({"measurement": row, "reasons": ["duplicate_measurement"]})
            else:
                unique.append(row)
        rows = unique
        if not rows:
            del accepted[case]
            continue
        accepted[case] = rows
        if len({row["iterations"] for row in rows}) != 1:
            rejected.extend({"measurement": row, "reasons": ["iteration_count_mismatch"]} for row in rows)
            del accepted[case]
            continue
        rows.sort(key=lambda row: row["elapsed_ns"])
    return {"rankings": accepted, "rejected": rejected}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="native probe report with timings")
    parser.add_argument("--allow-legacy", action="store_true", help="allow v2 reports without raw replay")
    args = parser.parse_args()
    report = json.loads(args.report.read_text())
    result = rank({report["precision_path"]: report}, measurements_from_report(report),
                  require_replay=not args.allow_legacy)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
