"""Probe production CPU SIMD dot, positive sum and regret matching."""
import argparse
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import platform
import re
import struct
# Process execution is limited to explicit argument lists without a shell.
# nosemgrep
import subprocess  # nosec B404
import tempfile

from .numerical_budget import F32, F64, Interval, power_of_two, within_tolerance

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(__file__).with_name("cpu_numeric_probe.c")
KERNEL = ROOT / "src/solver/adapters/compute_simd.c"
PRECISION_PATH = "cpu-f64-dot/f32-regret/f64-update"
TIMING_WORKLOAD = "dot-positive-match-four-updates/v1"
BUDGETS = {"f64_dot": ["1e-12", "1e-12"], "f64_updates": ["1e-12", "1e-12"],
           "f32_normalization": ["1e-6", "1e-5"]}
CASES = {
    "positive": ([0.25, 0.5, 0.75], [2., 1., 0.5]),
    "cancellation": ([2.**53, 1., -(2.**53)], [1., 1., 1.]),
    "mixed_tail": ([(-1. if i % 3 == 0 else 1.) * (i + 1) / 32 for i in range(35)],
                   [(i % 7 + 1) / 16 for i in range(35)]),
    "thin_mass": ([2.**-140, 2.**-139, -(2.**-140), 0.], [1., 1., 1., 1.]),
    "zero_positive": ([-2., -1., 0.], [1., 1., 1.]),
    "near_tie": ([1., 1. + 2.**-23, -0.5, 1.], [1., 1., 1., 1.]),
    "update_boundaries": ([-2., -1., 0., 1., 2., 4., -4., 0.5, -0.5],
                          [0.5, 0.5, -0.25, -1., -1.5, -2., 2., 0., 0.25]),
}


def input_digest(left, right):
    """Hash the exact binary64 pairs supplied to the native probe."""
    data = struct.pack(">Q", len(left)) + b"".join(
        struct.pack(">dd", a, b) for a, b in zip(left, right, strict=True))
    return hashlib.sha256(data).hexdigest()


def f32(value):
    try:
        result = struct.unpack("f", struct.pack("f", value))[0]
    except (OverflowError, struct.error) as exc:
        raise ValueError("input cannot be represented as finite binary32") from exc
    if not math.isfinite(result):
        raise ValueError("input cannot be represented as finite binary32")
    return result


def observed_number(value):
    """Decode a probe's hexadecimal binary64 result without accepting NaN/Inf."""
    try:
        result = float.fromhex(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("invalid probe number") from exc
    if not math.isfinite(result):
        raise ValueError("non-finite probe number")
    return Fraction.from_float(result)


def reduction_interval(terms, fmt, operations):
    """Order-independent roundoff envelope for finite +/-/* reductions.

    The operation count bounds every rounding along a path. Each operation
    has relative error at most u and absolute underflow error at most eta.
    """
    terms = list(terms)
    u = power_of_two(-fmt.precision)
    eta = power_of_two(fmt.min_exponent - fmt.precision)
    ku = operations * u
    if operations < 1 or ku >= 1:
        raise ValueError("invalid operation bound")
    magnitude = sum(map(abs, terms), Fraction(0))
    error = (ku * magnitude + operations * eta) / (1 - ku)
    if magnitude + error > fmt.max_finite:
        raise ValueError("overflow cannot be excluded")
    exact = sum(terms, Fraction(0))
    return Interval(exact - error, exact + error)


def evaluate_updates(left, right, updates):
    """Audit the production F64 update and clipping kernels against exact inputs."""
    expected_modes = {(weighted, clamp) for weighted in (False, True) for clamp in (False, True)}
    seen = set()
    rows = []
    if not left or len(left) != len(right) or not all(math.isfinite(x) for x in (*left, *right)):
        raise ValueError("invalid update inputs")
    for update in updates:
        weighted, clamp = update["weighted"], update["clamp"]
        if type(weighted) is not bool or type(clamp) is not bool or (weighted, clamp) in seen:
            raise ValueError("invalid or duplicate update mode")
        seen.add((weighted, clamp))
        regrets = list(map(observed_number, update["regrets"]))
        averages = list(map(observed_number, update["averages"]))
        if len(regrets) != len(left) or len(averages) != len(left):
            raise ValueError("update result length mismatch")
        errors, observed_pass, bound_pass = [], True, True
        for old, delta, regret, average in zip(left, right, regrets, averages, strict=True):
            old, delta = Fraction.from_float(old), Fraction.from_float(delta)
            factor = Fraction(3, 4) if old >= 0 else Fraction(1, 2)
            if weighted:
                regret_ref = old * factor + delta
                regret_bound = Interval.point(old * factor).rounded(F64).add(Interval.point(delta)).rounded(F64)
                average_ref = delta + old / 4
                average_bound = Interval.point(old / 4).rounded(F64).add(Interval.point(delta)).rounded(F64)
            else:
                regret_ref = old + delta
                regret_bound = Interval.point(regret_ref).rounded(F64)
                average_ref = delta + old
                average_bound = Interval.point(average_ref).rounded(F64)
            if clamp:
                regret_ref = max(Fraction(0), regret_ref)
                regret_bound = regret_bound.clip_nonnegative()
            for actual, reference, bound in ((regret, regret_ref, regret_bound),
                                             (average, average_ref, average_bound)):
                if not bound.contains(actual):
                    raise ValueError("update observation outside rounding bound")
                errors.append(abs(actual - reference))
                observed_pass &= within_tolerance(Interval.point(actual), reference,
                                                  absolute="1e-12", relative="1e-12")
                bound_pass &= within_tolerance(bound, reference, absolute="1e-12", relative="1e-12")
        rows.append({"weighted": weighted, "clamp": clamp, "max_observed_error": float(max(errors)),
                     "observed_budget_pass": observed_pass, "bound_budget_pass": bound_pass})
    if seen != expected_modes:
        raise ValueError("missing update mode")
    return rows


def evaluate(left, right, observed):
    left, right = list(left), list(right)
    if not left or len(left) != len(right) or not all(
            math.isfinite(x) for x in (*left, *right)):
        raise ValueError("expected equally sized nonempty finite input vectors")
    if (not observed["round_nearest"] or not observed["gradual_f32"] or
            not observed["gradual_f64"] or observed["flt_eval_method"] != 0):
        return {"status": "unsupported_arithmetic_mode", "kernels": []}
    names = [k["kernel"] for k in observed["kernels"]]
    if "scalar" not in names or len(names) != len(set(names)):
        raise ValueError("missing scalar reference or duplicate kernels")
    a, b = [list(map(Fraction.from_float, values)) for values in (left, right)]
    positive = [max(Fraction(0), Fraction.from_float(f32(x))) for x in left]
    operations = 4 * len(left) + 64
    dot_reference = sum((x * y for x, y in zip(a, b)), Fraction(0))
    dot_bound = reduction_interval((x * y for x, y in zip(a, b)), F64, operations)
    sum_reference = sum(positive, Fraction(0))
    sum_bound = reduction_interval(positive, F32, operations).clip_nonnegative()
    rows = []
    for kernel in observed["kernels"]:
        dot = observed_number(kernel["dot"])
        mass = observed_number(kernel["positive_sum"])
        if not isinstance(kernel["normalized"], bool):
            raise ValueError("invalid normalization status")
        policy = [observed_number(value) for value in kernel["policy"]]
        if len(policy) != (len(left) if kernel["normalized"] else 0):
            raise ValueError("policy length differs from normalization status")
        if any(value < 0 for value in policy):
            raise ValueError("negative policy probability")
        if not dot_bound.contains(dot) or not sum_bound.contains(mass):
            raise ValueError(f"{kernel['kernel']} observation outside reduction bound")
        if kernel["normalized"] != (mass > 0):
            raise ValueError("normalization status differs from positive mass")
        if (sum_reference == 0) != (mass == 0):
            raise ValueError("positive mass differs from exact zero support")
        normalization = []
        if kernel["normalized"]:
            for weight, actual in zip(positive, policy, strict=True):
                reference = weight / sum_reference
                if sum_bound.low <= 0:
                    normalization.append({"status": "unverified_thin_mass"})
                    continue
                bound = Interval.point(weight).divide_positive(sum_bound).rounded(F32)
                if not bound.contains(actual):
                    raise ValueError("normalization observation outside bound")
                normalization.append({"status": "bounded",
                    "observed_error": float(abs(actual - reference)),
                    "observed_budget_pass": within_tolerance(Interval.point(actual), reference,
                                                           absolute="1e-6", relative="1e-5"),
                    "budget_pass": within_tolerance(bound, reference, absolute="0.000001",
                                                    relative="0.00001")})
        rows.append({"kernel": kernel["kernel"], "dot_observed": float(dot),
                     "dot_reference": str(dot_reference), "dot_observed_error": float(abs(dot - dot_reference)),
                     "dot_observed_budget_pass": within_tolerance(Interval.point(dot), dot_reference,
                                                                 absolute="1e-12", relative="1e-12"),
                     "dot_budget_pass": within_tolerance(dot_bound, dot_reference,
                                                         absolute="1e-12", relative="1e-12"),
                     "positive_sum_observed": float(mass), "positive_sum_reference": str(sum_reference),
                     "positive_sum_observed_error": float(abs(mass - sum_reference)),
                     "positive_sum_observed_budget_pass": within_tolerance(
                         Interval.point(mass), sum_reference, absolute="1e-6", relative="1e-5"),
                     "positive_sum_budget_pass": within_tolerance(sum_bound, sum_reference,
                                                                  absolute="1e-6", relative="1e-5"),
                     "normalization": normalization,
                     "normalization_status": "evaluated" if kernel["normalized"] else "zero_mass_refused"})
    return {"status": "evaluated", "operation_bound": operations, "kernels": rows}


def replay_case(case, evidence):
    """Recompute derived numerical results from the native hexadecimal observations."""
    if case not in CASES or evidence.get("input_sha256") != input_digest(*CASES[case]):
        raise ValueError("input identity mismatch")
    observed = evidence["raw_observation"]
    left, right = CASES[case]
    result = evaluate(left, right, observed)
    if result["status"] == "evaluated":
        for raw, row in zip(observed["kernels"], result["kernels"], strict=True):
            row["updates"] = evaluate_updates(left, right, raw["updates"])
            if "timing" in raw:
                row["timing"] = raw["timing"]
    expected = {k: v for k, v in evidence.items()
                if k not in ("input_sha256", "arithmetic", "raw_observation")}
    arithmetic = {k: v for k, v in observed.items() if k != "kernels"}
    if evidence["arithmetic"] != arithmetic or expected != result:
        raise ValueError("derived numerical evidence differs from raw observation")
    return result


def validate_report_identity(report):
    """Validate the declared contract and provenance fields of a v3 report."""
    if report.get("schema") != "pac-cpu-numeric-probe/v3":
        raise ValueError("a v3 report is required")
    if report.get("precision_path") != PRECISION_PATH or report.get("budgets") != BUDGETS:
        raise ValueError("precision path or numerical budgets differ from the probe contract")
    if report.get("timing_workload") not in (None, TIMING_WORKLOAD):
        raise ValueError("unknown timing workload")
    if report.get("flags") != ["-std=c11", "-O2", "-ffp-contract=off", "-fno-fast-math"]:
        raise ValueError("unsupported probe compiler flags")
    for field in ("binary_sha256", "probe_sha256", "kernel_sha256", "evaluator_sha256"):
        if not isinstance(report.get(field), str) or not re.fullmatch(r"[0-9a-f]{64}", report[field]):
            raise ValueError(f"invalid {field}")


def audit_report(report):
    """Replay every declared case without compiling or executing native code."""
    if report.get("schema") != "pac-cpu-numeric-probe/v3" or set(report["cases"]) != set(CASES):
        raise ValueError("a complete v3 report is required for raw replay")
    validate_report_identity(report)
    return {case: replay_case(case, report["cases"][case])["status"] for case in CASES}


def build_and_run(compiler="cc", iterations=0):
    if type(iterations) is not int or not 0 <= iterations <= 10000000:
        raise ValueError("iterations must be between 0 and 10000000")
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    with tempfile.TemporaryDirectory(prefix="pac-cpu-") as directory:
        binary = Path(directory) / "probe"
        flags = ["-std=c11", "-O2", "-ffp-contract=off", "-fno-fast-math"]
        # The compiler is explicitly selected by the local caller.
        # nosemgrep
        subprocess.run([compiler, *flags, "-I", str(ROOT / "include"), str(SOURCE), str(KERNEL), "-lm", "-o", str(binary)], check=True)  # nosec B603  # nosemgrep
        cases = {}
        for name, (left, right) in CASES.items():
            data = str(len(left)) + "\n" + "\n".join(
                f"{a.hex()} {b.hex()}" for a, b in zip(left, right, strict=True)) + "\n"
            # Execute only the probe built in the private temporary directory.
            # nosemgrep
            command = [str(binary)] + ([str(iterations)] if iterations else [])
            output = subprocess.run(command, input=data, text=True, capture_output=True, check=True)  # nosec B603  # nosemgrep
            observed = json.loads(output.stdout)
            result = evaluate(left, right, observed)
            if result["status"] == "evaluated":
                for kernel, row in zip(observed["kernels"], result["kernels"], strict=True):
                    row["updates"] = evaluate_updates(left, right, kernel["updates"])
                    if iterations:
                        row["timing"] = dict(kernel["timing"])
            cases[name] = {"input_sha256": input_digest(left, right),
                           "arithmetic": {k: v for k, v in observed.items() if k != "kernels"},
                           "raw_observation": observed,
                           **result}
        # Query the explicitly selected local compiler without a shell.
        # nosemgrep
        version = subprocess.check_output([compiler, "--version"], text=True).splitlines()[0]  # nosec B603  # nosemgrep
        return {"schema": "pac-cpu-numeric-probe/v3", "precision_path": PRECISION_PATH,
                "platform": platform.platform(),
                "compiler": version, "flags": flags, "binary_sha256": digest(binary),
                "probe_sha256": digest(SOURCE), "kernel_sha256": digest(KERNEL),
                "evaluator_sha256": digest(Path(__file__)),
                "timing_workload": TIMING_WORKLOAD if iterations else None,
                "scope": "standalone build of production CPU kernels; no GPU or solver convergence claim",
                "budgets": {name: list(bounds) for name, bounds in BUDGETS.items()},
                "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", default="cc")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path)
    action.add_argument("--audit", type=Path, help="replay an existing v3 report")
    parser.add_argument("--iterations", type=int, default=0, help="time the verified workload per kernel")
    args = parser.parse_args()
    if args.audit:
        print(json.dumps(audit_report(json.loads(args.audit.read_text())), indent=2))
        return
    report = build_and_run(args.compiler, args.iterations)
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
