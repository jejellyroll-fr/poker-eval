"""Gate CPU timing results on the numerical probe for the same case and kernel.

This consumes probe evidence, not arbitrary solver quality certificates. Callers
must run the probe with the same build and arithmetic settings as the timing.
"""
import math

from .cpu_numeric_budget import CASES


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
    if report.get("schema") != "pac-cpu-numeric-probe/v2" or not _finite_tree(report):
        return ["invalid_report"]
    if case not in CASES:
        return ["unknown_case"]
    try:
        evidence = report["cases"][case]
        arithmetic = evidence["arithmetic"]
        if (evidence["status"] != "evaluated" or
                any(arithmetic[k] is not True for k in ("round_nearest", "gradual_f32", "gradual_f64"))
                or arithmetic["flt_eval_method"] != 0):
            return ["unsupported_arithmetic"]
        matches = [row for row in evidence["kernels"] if row["kernel"] == kernel]
        if len(matches) != 1:
            return ["missing_or_duplicate_kernel"]
        row = matches[0]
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
    except (KeyError, TypeError, AttributeError):
        reasons.append("incomplete_evidence")
    return reasons


def rank(reports, measurements):
    """Rank only eligible timings within each case; retain precision paths and failures.

    Each measurement declares case, kernel, precision_path, binary_sha256 and
    elapsed_ns. Reports are keyed by precision path and must identify the same
    binary. Escalations therefore need their own evidence (e.g. f32->f64).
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
            elif (not reports[path].get("binary_sha256") or
                  measurement["binary_sha256"] != reports[path]["binary_sha256"]):
                reasons = ["binary_mismatch"]
            else:
                reasons = assess(reports[path], case, kernel)
        except (KeyError, TypeError):
            reasons = ["invalid_measurement"]
        if reasons:
            rejected.append({"measurement": measurement, "reasons": reasons})
        else:
            accepted.setdefault(case, []).append(measurement)
    for rows in accepted.values():
        rows.sort(key=lambda row: row["elapsed_ns"])
    return {"rankings": accepted, "rejected": rejected}
