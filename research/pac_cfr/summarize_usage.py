"""Summarize adaptive controller diagnostics in a certified PLO4 matrix."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path


def summarize(report):
    if report.get("schema") != "pe-plo4-cross-backend-matrix/v1":
        raise ValueError("unexpected matrix schema")
    rows = []
    for cell in report["cells"]:
        if cell["precision"] != "adaptive" or not cell["valid"]:
            continue
        for run in cell["runs"]:
            usage = run.get("adaptive_usage")
            keys = ("fixed16_commits", "f32_commits", "f64_commits",
                    "f64_fallbacks", "controller_bytes")
            if not usage or any(type(usage.get(k)) is not int or usage[k] < 0 for k in keys):
                raise ValueError("missing or invalid adaptive usage")
            total = sum(usage[k] for k in keys[:3])
            if not total or usage["f64_fallbacks"] > usage["f64_commits"]:
                raise ValueError("inconsistent adaptive usage")
            rows.append((usage["f64_commits"] / total, usage["f64_fallbacks"],
                         usage["controller_bytes"]))
    if not rows:
        raise ValueError("no valid adaptive runs")
    return {
        "schema": "pe-pac-cfr-usage-summary/v1",
        "valid_adaptive_runs": len(rows),
        **{name: {"min": min(values), "max": max(values)}
           for name, values in (
               ("f64_commit_fraction", [r[0] for r in rows]),
               ("f64_fallbacks", [r[1] for r in rows]),
               ("controller_bytes", [r[2] for r in rows]),
           )},
        "scope": "successful dirty-span commits; F64 selections include initial selections",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix", type=Path)
    args = parser.parse_args()
    opener = gzip.open if args.matrix.suffix == ".gz" else open
    with opener(args.matrix, "rt", encoding="utf-8") as source:
        print(json.dumps(summarize(json.load(source)), indent=2))


if __name__ == "__main__":
    main()
