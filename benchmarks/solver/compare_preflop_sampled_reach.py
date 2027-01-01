"""Compare sampled and exact #459 campaigns with matched frozen inputs."""
import argparse
import hashlib
import json
from pathlib import Path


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
    counts = dict(reach_compared=0, reach_covered=0, metrics_compared=0, metrics_covered=0)
    violations = []
    for key, row in left.items():
        reference = right[key]
        if not row.get("frozen_inputs") or row["frozen_inputs"] != reference.get("frozen_inputs"):
            raise ValueError(f"frozen case inputs differ: {key}")
        if row["decision_row_coverage"] != reference["decision_row_coverage"]:
            raise ValueError("decision coverage differs")
        estimate = row.get("sampled_reach_estimate", {})
        value = reference.get("history_reach_probability")
        if value is not None and "history_reach_interval" in estimate:
            lo, hi = estimate["history_reach_interval"]
            counts["reach_compared"] += 1
            counts["reach_covered"] += lo <= value <= hi
            if not lo <= value <= hi:
                violations.append({"case": key, "metric": "history_reach_probability", "value": value})
        for name, metric in estimate.get("local_metrics", {}).get("metrics", {}).items():
            value = reference.get("weighted_metrics", {}).get(name)
            if metric is None or value is None:
                continue
            lo, hi = metric["interval"]
            counts["metrics_compared"] += 1
            covered = lo - 1e-12 <= value <= hi + 1e-12
            counts["metrics_covered"] += covered
            if not covered:
                violations.append({"case": key, "metric": name, "value": value})
    return {"schema": "pe-preflop-sampled-comparison/v1", "cases": len(left), "counts": counts,
            "violations": violations, "scope": "observed interval coverage on matched frozen cases"}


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
    return 2 if report["violations"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
