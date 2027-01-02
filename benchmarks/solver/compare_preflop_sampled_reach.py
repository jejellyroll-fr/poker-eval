"""Compare sampled and exact #459 campaigns with matched frozen inputs."""
import argparse
import hashlib
import json
import math
from pathlib import Path

from preflop_transfer_sampled_reach import METRIC_NAMES
from preflop_transfer_active_multiway import hand_card_mask


def compare(sampled, exact):
    if sampled["schema"] != exact["schema"] or sampled["solver"] != exact["solver"]:
        raise ValueError("campaign solver identity differs")

    def index(rows, fields):
        result = {}
        for row in rows:
            key = tuple(row[f] for f in fields)
            if key in result:
                raise ValueError("duplicate campaign row")
            result[key] = row
        return result

    keys = ("variant", "case_id", "stack_bb", "hand")
    left, right = index(sampled["results"], keys), index(exact["results"], keys)
    if left.keys() != right.keys():
        raise ValueError("campaign decision rows differ")
    for key in left:
        for field in ("source_tree_sha256", "target_tree_sha256", "source_action_ev_sha256",
                      "target_action_ev_sha256", "mapping_hash", "range_profile_provenance"):
            if left[key][field] != right[key][field]:
                raise ValueError(f"frozen input differs: {key} {field}")
    keys = ("variant", "case_id", "stack_bb")
    left = index(sampled["range_weighted_summaries"], keys)
    right = index(exact["range_weighted_summaries"], keys)
    if left.keys() != right.keys():
        raise ValueError("campaign case coverage differs")
    counts = dict(reach_compared=0, reach_covered=0, metrics_compared=0, metrics_covered=0,
                  combos_compared=0, combos_covered=0)
    violations, unavailable = [], []

    result_counts, result_hands = {}, set()
    for result_key in index(sampled["results"], (*keys, "hand")):
        case = result_key[:-1]
        if case not in left:
            raise ValueError(f"decision row has no case summary: {case}")
        hand_key = (*case, hand_card_mask(result_key[-1]))
        if hand_key in result_hands:
            raise ValueError(f"duplicate decision hand: {case}")
        result_hands.add(hand_key)
        result_counts[case] = result_counts.get(case, 0) + 1

    def check(key, name, interval, value, count_prefix):
        if interval is not None and (not isinstance(interval, (list, tuple)) or len(interval) != 2 or
                any(type(x) not in (int, float) or not math.isfinite(x) for x in interval) or
                interval[0] > interval[1]):
            raise ValueError(f"invalid interval or reference: {key} {name}")
        if interval is None or value is None:
            unavailable.append({"case": key, "metric": name, "reason": "missing_evidence"})
            return
        if (not isinstance(interval, (list, tuple)) or len(interval) != 2 or
                any(type(x) not in (int, float) or not math.isfinite(x) for x in (*interval, value)) or
                interval[0] > interval[1]):
            raise ValueError(f"invalid interval or reference: {key} {name}")
        lo, hi = interval
        counts[count_prefix + "_compared"] += 1
        covered = (lo <= value <= hi or math.isclose(value, lo, rel_tol=1e-12, abs_tol=0.)
                   or math.isclose(value, hi, rel_tol=1e-12, abs_tol=0.))
        counts[count_prefix + "_covered"] += covered
        if not covered:
            violations.append({"case": key, "metric": name, "value": value})

    for key, row in left.items():
        reference = right[key]
        if not row.get("frozen_inputs") or row["frozen_inputs"] != reference.get("frozen_inputs"):
            raise ValueError(f"frozen case inputs differ: {key}")
        if row["decision_row_coverage"] != reference["decision_row_coverage"]:
            raise ValueError("decision coverage differs")
        coverage = row["decision_row_coverage"]
        expected, comparable, errors = (coverage[field] for field in
            ("expected_combo_count", "comparable_rows", "assessment_error_count"))
        if (any(type(n) is not int for n in (expected, comparable, errors)) or
                not 0 <= errors <= comparable <= expected or
                result_counts.get(key, 0) + errors != comparable):
            raise ValueError(f"inconsistent decision row counts: {key}")
        if not expected or result_counts.get(key, 0) != expected:
            unavailable.append({"case": key, "metric": "decision_rows", "reason": "incomplete_decision_coverage"})
        estimate = row.get("sampled_reach_estimate", {})
        value = reference.get("history_reach_probability")
        check(key, "history_reach_probability", estimate.get("history_reach_interval"), value, "reach")
        metrics = estimate.get("local_metrics", {}).get("metrics", {})
        for name in METRIC_NAMES:
            metric = metrics.get(name)
            check(key, name, metric.get("interval") if metric is not None else None,
                  reference.get("weighted_metrics", {}).get(name), "metrics")
        changes = estimate.get("local_metrics", {}).get("paired_frequency_changes", {})
        if not isinstance(changes, dict) or set(changes) - {"raise", "continue"}:
            raise ValueError("unknown paired frequency")
        for action in ("raise", "continue"):
            change = changes.get(action)
            if change is not None and not isinstance(change, dict):
                raise ValueError(f"invalid paired frequency: {key} {action}")
            exact_metrics = reference.get("weighted_metrics", {})
            native = exact_metrics.get(f"target_native_{action}_frequency")
            transferred = exact_metrics.get(f"transferred_{action}_frequency")
            value = native - transferred if native is not None and transferred is not None else None
            check(key, f"paired_{action}_frequency_change", change.get("interval") if change else None,
                  value, "metrics")
            if change and change.get("interval") is not None:
                bounds = change["interval"]
                if bounds[0] < -1 or bounds[1] > 1:
                    raise ValueError(f"invalid paired frequency bounds: {key} {action}")
                reach = estimate.get("reached_probability_interval")
                direction = change.get("direction")
                if direction is None:
                    unavailable.append({"case": key, "metric": f"paired_{action}_direction",
                                        "reason": "missing_evidence"})
                elif reach is None:
                    unavailable.append({"case": key, "metric": f"paired_{action}_direction",
                                        "reason": "missing_reach_evidence"})
                else:
                    if (not isinstance(reach, (list, tuple)) or len(reach) != 2 or
                            any(type(x) not in (int, float) or not math.isfinite(x) for x in reach) or
                            not 0 <= reach[0] <= reach[1] <= 1):
                        raise ValueError(f"invalid reach interval: {key}")
                    expected_direction = ("inconclusive" if reach[0] <= 0 else
                                          "decrease" if bounds[1] < 0 else
                                          "increase" if bounds[0] > 0 else "inconclusive")
                    if direction != expected_direction:
                        raise ValueError(f"inconsistent paired direction: {key} {action}")
        def combo_index(rows):
            result = {}
            for combo in rows:
                mask = hand_card_mask(combo["hand"])
                if mask in result:
                    raise ValueError(f"duplicate combo reach: {key}")
                result[mask] = combo
            return result

        observed = combo_index(estimate.get("combo_reaches", []))
        control = combo_index(reference.get("combo_reaches", []))
        if not control:
            unavailable.append({"case": key, "metric": "combo_reaches", "reason": "missing_exact_combos"})
        for mask in sorted(observed.keys() | control.keys()):
            interval = observed.get(mask, {}).get("history_conditioned_interval")
            value = control.get(mask, {}).get("history_conditioned_weight")
            check(key, f"history_conditioned_weight:{mask:x}", interval, value, "combos")
    status = "violations" if violations else "inconclusive" if unavailable or not left else "consistent"
    return {"schema": "pe-preflop-sampled-comparison/v4", "status": status,
            "cases": len(left), "counts": counts, "violations": violations,
            "unavailable": unavailable, "scope": "observed interval coverage on matched frozen cases"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sampled", type=Path)
    parser.add_argument("exact", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = [path.read_bytes() for path in (args.sampled, args.exact)]
    report = compare(*(json.loads(data) for data in raw))
    report["campaign_sha256"] = [hashlib.sha256(data).hexdigest() for data in raw]
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, sort_keys=True)
        output.write("\n")
    return 2 if report["status"] == "violations" else 3 if report["status"] == "inconclusive" else 0


if __name__ == "__main__":
    raise SystemExit(main())
